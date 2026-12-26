#!/usr/bin/env python3
"""
Build 'The Dal Matrix' complete distribution suite:
  1. dist/The_Dal_Matrix.html        (Print manuscript HTML)
  2. dist/The_Dal_Matrix.pdf         (Print-ready 6.5" x 9.25" trade PDF via Chrome)
  3. dist/The_Dal_Matrix.epub        (XML-validated EPUB 3 e-book)
  4. docs/                           (Complete GitHub Pages static site:
                                      index.html, book.html, generator.html,
                                      downloads/The_Dal_Matrix.{pdf,epub}, .nojekyll)
"""
from __future__ import annotations

import datetime
import html
import json
import os
import re
import shutil
import subprocess
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHAPTERS_DIR = ROOT / "chapters"
DIST_DIR = ROOT / "dist"
DOCS_DIR = ROOT / "docs"
DOCS_DL_DIR = DOCS_DIR / "downloads"

DIST_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DL_DIR.mkdir(parents=True, exist_ok=True)

BOOK_TITLE = "The Dal Matrix"
BOOK_SUBTITLE = "A Modular Lab Manual for Indian Legume Engineering, Regional Flavor Pairing, and Freezer-to-Microwave Meals"
BOOK_AUTHOR = "Darshan Pandit"
BOOK_TAGLINE = "Bring Your Own Carb. We Engineered the Other Half."
REPO_URL = "https://github.com/darshanpandit/the-dal-matrix"

CHAPTER_ORDER = [
    ("01-manifesto-and-lab-science.md", "Part I: The Manifesto & The Lab Manual", "Core Lab"),
    ("02-legume-texture-engine.md", "Part II: The Legume Texture Engine", "Core Lab"),
    ("03-regional-flavor-engine.md", "Part III: The Regional Flavor Engine & Crunch Vault", "Core Lab"),
    ("04-byoc-lego-playbook.md", "Part IV: The BYOC ('Lego') Carb Playbook", "Core Lab"),
    ("05a-region-mumbai.md", "Part V-A: Mumbai", "Regional Blueprints"),
    ("05b-region-maharashtra.md", "Part V-B: Maharashtra", "Regional Blueprints"),
    ("05c-region-bengaluru.md", "Part V-C: Bengaluru / Karnataka", "Regional Blueprints"),
    ("05d-region-chennai.md", "Part V-D: Chennai / Tamil Nadu", "Regional Blueprints"),
    ("05e-region-delhi.md", "Part V-E: Delhi / North", "Regional Blueprints"),
    ("05f-region-gujarat.md", "Part V-F: Gujarat", "Regional Blueprints"),
    ("05g-region-bengal.md", "Part V-G: Bengal", "Regional Blueprints"),
    ("05h-region-hyderabad-andhra.md", "Part V-H: Hyderabad / Andhra", "Regional Blueprints"),
    ("05i-region-kerala.md", "Part V-I: Kerala", "Regional Blueprints"),
    ("05j-region-northeast.md", "Part V-J: Northeast India", "Regional Blueprints"),
    ("06-peanut-butter-redemption.md", "Part VI: The Peanut Butter Redemption Appendix", "Systems & Execution"),
    ("07-sunday-prep-and-frozen-kit-spec.md", "Part VII: Sunday Prep & Commercial Frozen-Kit Spec", "Systems & Execution"),
]

LINK_MAP = {fname: f"ch{i+1:02d}.xhtml" for i, (fname, _, _) in enumerate(CHAPTER_ORDER)}
FNAME_TO_ID = {fname: f"ch{i+1:02d}" for i, (fname, _, _) in enumerate(CHAPTER_ORDER)}


def clean_math(text: str) -> str:
    """Convert light LaTeX chemistry/equation snippets cleanly to readable HTML/Unicode."""
    def repl_display(m: re.Match[str]) -> str:
        inner = m.group(1).strip()
        inner = re.sub(r"\\mathbf\{([^}]+)\}", r"<strong>\1</strong>", inner)
        inner = re.sub(r"\\text\{([^}]+)\}", r"\1", inner)
        inner = inner.replace(r"\times", "×").replace(r"\,", " ")
        inner = re.sub(r"_([0-9]+)", r"<sub>\1</sub>", inner)
        return f'<div class="math-block">{inner}</div>'

    text = re.sub(r"\$\$(.+?)\$\$", repl_display, text, flags=re.DOTALL)
    return text


def render_inline(text: str, mode: str = "pdf") -> str:
    """Render Markdown inline formatting into strictly valid XHTML."""
    math_tokens: list[str] = []

    def stash_html(val: str) -> str:
        idx = len(math_tokens)
        math_tokens.append(val)
        return f"@@HTML{idx}@@"

    for pat, rep in [
        (r"\$\\text\{Ca\}\^\{2\+\}\$", "Ca<sup>2+</sup>"),
        (r"\$\\text\{Mg\}\^\{2\+\}\$", "Mg<sup>2+</sup>"),
        (r"\$\\text\{Na\}\^\{\+\}\$", "Na<sup>+</sup>"),
        (r"\$\\text\{NaHCO\}_3\$", "NaHCO<sub>3</sub>"),
        (r"\$a_w < 0\.35\$", "<em>a</em><sub>w</sub> &lt; 0.35"),
    ]:
        text = re.sub(pat, lambda _m, r=rep: stash_html(r), text)

    code_tokens: list[str] = []

    def stash_code(m: re.Match[str]) -> str:
        idx = len(code_tokens)
        code_tokens.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"@@CODE{idx}@@"

    text = re.sub(r"`([^`]+)`", stash_code, text)
    text = html.escape(text, quote=False)

    def repl_link(m: re.Match[str]) -> str:
        label = m.group(1)
        href = m.group(2)
        base = os.path.basename(href)
        if base in LINK_MAP:
            if mode == "epub":
                href = LINK_MAP[base]
            elif mode == "web":
                href = f"#{FNAME_TO_ID[base]}"
            else:
                href = f"#{FNAME_TO_ID[base]}"
        return f'<a href="{html.escape(href, quote=True)}">{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)

    # Deterministic stack-based emphasis parser (guarantees strictly balanced <strong>/<em> tags!)
    def parse_emphasis(s: str) -> str:
        out: list[str] = []
        stack: list[str] = []
        i = 0
        L = len(s)
        while i < L:
            if s[i] == "*":
                j = i
                while j < L and s[j] == "*":
                    j += 1
                run = j - i
                # Ignore isolated literal asterisk surrounded by whitespace
                prev_sp = (i == 0 or s[i - 1].isspace())
                next_sp = (j == L or s[j].isspace())
                if run == 1 and prev_sp and next_sp:
                    out.append("*")
                    i = j
                    continue
                rem = run
                while rem > 0:
                    if rem >= 3:
                        if len(stack) >= 2 and set(stack[-2:]) == {"strong", "em"}:
                            out.append(f"</{stack.pop()}></{stack.pop()}>")
                            rem -= 3
                        elif "strong" not in stack and "em" not in stack:
                            out.append("<strong><em>")
                            stack.extend(["strong", "em"])
                            rem -= 3
                        elif stack and stack[-1] == "em":
                            out.append("</em>")
                            stack.pop()
                            rem -= 1
                        elif stack and stack[-1] == "strong":
                            out.append("</strong>")
                            stack.pop()
                            rem -= 2
                        else:
                            out.append("<strong>")
                            stack.append("strong")
                            rem -= 2
                    elif rem == 2:
                        if stack and stack[-1] == "strong":
                            out.append("</strong>")
                            stack.pop()
                        elif "strong" in stack:
                            # Close inner em, close strong, reopen em
                            out.append("</em></strong><em>")
                            stack.remove("strong")
                        else:
                            out.append("<strong>")
                            stack.append("strong")
                        rem -= 2
                    else:  # rem == 1
                        if stack and stack[-1] == "em":
                            out.append("</em>")
                            stack.pop()
                        elif "em" in stack:
                            out.append("</strong></em><strong>")
                            stack.remove("em")
                        else:
                            out.append("<em>")
                            stack.append("em")
                        rem -= 1
                i = j
            else:
                out.append(s[i])
                i += 1
        while stack:
            out.append(f"</{stack.pop()}>")
        return "".join(out)

    text = parse_emphasis(text)

    for idx, val in enumerate(code_tokens):
        text = text.replace(f"@@CODE{idx}@@", val)
    for idx, val in enumerate(math_tokens):
        text = text.replace(f"@@HTML{idx}@@", val)

    return text


def md_to_xhtml(md: str, chapter_id: str, mode: str = "pdf") -> str:
    """Convert chapter Markdown to semantic, strictly valid XHTML."""
    md = clean_math(md)
    lines = md.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    h_count = 0

    def is_table_sep(line: str) -> bool:
        s = line.strip()
        if "|" not in s:
            return False
        parts = [p.strip() for p in s.strip("|").split("|")]
        return bool(parts) and all(re.fullmatch(r":?-{3,}:?", p) for p in parts)

    while i < n:
        start_i = i
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped.startswith('<div class="math-block">'):
            out.append(stripped)
            i += 1
            continue

        if stripped.startswith("```"):
            buf: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(html.escape(lines[i]))
                i += 1
            if i < n:
                i += 1
            out.append('<pre class="schematic"><code>' + "\n".join(buf) + "</code></pre>")
            continue

        if re.fullmatch(r"-{3,}", stripped):
            out.append("<hr />")
            i += 1
            continue

        hm = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            raw_title = hm.group(2).strip()
            h_count += 1
            hid = f"{chapter_id}-h{h_count}"
            cls = ""
            if lvl == 1:
                cls = ' class="chapter-title"'
            elif lvl == 2 and raw_title.startswith("Protocol Card "):
                cls = ' class="protocol-heading"'
            elif lvl == 3 and i > 0 and lines[i - 1].strip().startswith("#"):
                cls = ' class="chapter-subtitle"'
            out.append(f'<h{lvl} id="{hid}"{cls}>{render_inline(raw_title, mode)}</h{lvl}>')
            i += 1
            continue

        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            joined = " ".join(q_lines)
            q_cls = "lab-note" if "Lab Note" in joined or "Safety Note" in joined else "epigraph"
            out.append(f'<blockquote class="{q_cls}"><p>{render_inline(joined, mode)}</p></blockquote>')
            continue

        if "|" in stripped and i + 1 < n and is_table_sep(lines[i + 1]):
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            aligns_raw = [c.strip() for c in lines[i + 1].strip().strip("|").split("|")]
            aligns = []
            for a in aligns_raw:
                if a.startswith(":") and a.endswith(":"):
                    aligns.append("center")
                elif a.endswith(":"):
                    aligns.append("right")
                else:
                    aligns.append("left")
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                while len(row_cells) < len(headers):
                    row_cells.append("")
                rows.append(row_cells[: len(headers)])
                i += 1

            is_spec = len(headers) == 2 and headers[0].lower() == "attribute"
            t_cls = "spec-table" if is_spec else "data-table"
            t_html = [f'<div class="table-wrap"><table class="{t_cls}"><thead><tr>']
            for idx, h in enumerate(headers):
                al = aligns[idx] if idx < len(aligns) else "left"
                t_html.append(f'<th scope="col" class="align-{al}">{render_inline(h, mode)}</th>')
            t_html.append("</tr></thead><tbody>")
            for row in rows:
                t_html.append("<tr>")
                for idx, cell in enumerate(row):
                    al = aligns[idx] if idx < len(aligns) else "left"
                    t_html.append(f'<td class="align-{al}">{render_inline(cell, mode)}</td>')
                t_html.append("</tr>")
            t_html.append("</tbody></table></div>")
            out.append("".join(t_html))
            continue

        # Lists (tracks base_indent so indented lists never stall!)
        if re.match(r"^[-*]\s+", stripped) or re.match(r"^\d+\.\s+", stripped):
            is_ol = bool(re.match(r"^\d+\.\s+", stripped))
            tag = "ol" if is_ol else "ul"
            base_indent = len(line) - len(line.lstrip(" "))
            top_pat = r"^\d+\.\s+(.*)$" if is_ol else r"^[-*]\s+(.*)$"
            out.append(f"<{tag}>")
            while i < n:
                cur = lines[i]
                cur_s = cur.strip()
                if not cur_s:
                    break
                indent = len(cur) - len(cur.lstrip(" "))
                m_top = re.match(top_pat, cur_s)
                if indent <= base_indent + 1 and m_top:
                    li_text = render_inline(m_top.group(1), mode)
                    i += 1
                    sub_items: list[str] = []
                    while i < n:
                        nxt = lines[i]
                        nxt_s = nxt.strip()
                        if not nxt_s:
                            break
                        nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                        m_sub = re.match(r"^[-*]\s+(.*)$", nxt_s)
                        if nxt_indent >= base_indent + 2 and m_sub:
                            sub_items.append(f"<li>{render_inline(m_sub.group(1), mode)}</li>")
                            i += 1
                        else:
                            break
                    if sub_items:
                        out.append(f"<li>{li_text}<ul>{''.join(sub_items)}</ul></li>")
                    else:
                        out.append(f"<li>{li_text}</li>")
                else:
                    break
            out.append(f"</{tag}>")
            if i == start_i:
                out.append(f"<p>{render_inline(stripped, mode)}</p>")
                i += 1
            continue

        # Paragraph
        p_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith("#")
                or nxt.startswith(">")
                or nxt.startswith("```")
                or re.fullmatch(r"-{3,}", nxt)
                or re.match(r"^[-*]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
                or ("|" in nxt and i + 1 < n and is_table_sep(lines[i + 1]))
            ):
                break
            p_lines.append(nxt)
            i += 1
        out.append(f"<p>{render_inline(' '.join(p_lines), mode)}</p>")

        assert i > start_i, f"Parser stalled at line {i}: {line!r}"

    return "\n".join(out)


COVER_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 650 925" width="100%" height="100%" preserveAspectRatio="xMidYMid slice" role="img" aria-label="The Dal Matrix Book Cover">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#1a1410"/>
      <stop offset="55%" stop-color="#281a12"/>
      <stop offset="100%" stop-color="#140f0c"/>
    </linearGradient>
    <linearGradient id="accent" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#e05a1e"/>
      <stop offset="100%" stop-color="#f59e0b"/>
    </linearGradient>
  </defs>
  <rect width="650" height="925" fill="url(#bg)"/>
  <g stroke="#3d2c22" stroke-width="1" opacity="0.55">
    <line x1="65" y1="0" x2="65" y2="925"/><line x1="195" y1="0" x2="195" y2="925"/>
    <line x1="325" y1="0" x2="325" y2="925"/><line x1="455" y1="0" x2="455" y2="925"/>
    <line x1="585" y1="0" x2="585" y2="925"/>
    <line x1="0" y1="120" x2="650" y2="120"/><line x1="0" y1="530" x2="650" y2="530"/>
    <line x1="0" y1="790" x2="650" y2="790"/>
  </g>
  <rect x="65" y="72" width="110" height="6" rx="3" fill="url(#accent)"/>
  <text x="65" y="106" fill="#f59e0b" font-family="Inter, sans-serif" font-size="14" font-weight="700" letter-spacing="3">A CULINARY SYSTEMS MONOGRAPH</text>
  <text x="65" y="215" fill="#faf5ee" font-family="Inter Display, Inter, sans-serif" font-size="76" font-weight="900" letter-spacing="-2">THE DAL</text>
  <text x="65" y="295" fill="#ea580c" font-family="Inter Display, Inter, sans-serif" font-size="76" font-weight="900" letter-spacing="-2">MATRIX</text>
  <text x="65" y="346" fill="#e5d8c8" font-family="Bitstream Charter, Georgia, serif" font-size="21" font-style="italic">Modular Indian Legume Engineering, Regional</text>
  <text x="65" y="376" fill="#e5d8c8" font-family="Bitstream Charter, Georgia, serif" font-size="21" font-style="italic">Flavor Pairing &amp; Freezer-to-Microwave Meals</text>
  <g transform="translate(65, 425)">
    <rect x="0" y="0" width="122" height="82" rx="10" fill="#2f2018" stroke="#ea580c" stroke-width="2"/>
    <text x="14" y="30" fill="#f59e0b" font-family="DejaVu Sans Mono, monospace" font-size="16" font-weight="700">T1</text>
    <text x="14" y="54" fill="#faf5ee" font-family="Inter, sans-serif" font-size="13" font-weight="700">Silky Whip</text>
    <text x="14" y="71" fill="#b7a492" font-family="Inter, sans-serif" font-size="11">Hummus velvet</text>

    <rect x="134" y="0" width="122" height="82" rx="10" fill="#3a2316" stroke="#f59e0b" stroke-width="2"/>
    <text x="148" y="30" fill="#f59e0b" font-family="DejaVu Sans Mono, monospace" font-size="16" font-weight="700">T2</text>
    <text x="148" y="54" fill="#faf5ee" font-family="Inter, sans-serif" font-size="13" font-weight="700">Rustic Smash</text>
    <text x="148" y="71" fill="#b7a492" font-family="Inter, sans-serif" font-size="11">All-purpose MVP</text>

    <rect x="268" y="0" width="122" height="82" rx="10" fill="#2f2018" stroke="#65a30d" stroke-width="2"/>
    <text x="282" y="30" fill="#a3e635" font-family="DejaVu Sans Mono, monospace" font-size="16" font-weight="700">T3</text>
    <text x="282" y="54" fill="#faf5ee" font-family="Inter, sans-serif" font-size="13" font-weight="700">Al-Dente</text>
    <text x="282" y="71" fill="#b7a492" font-family="Inter, sans-serif" font-size="11">Bouncy chaat</text>

    <rect x="402" y="0" width="122" height="82" rx="10" fill="#2f2018" stroke="#d97706" stroke-width="2"/>
    <text x="416" y="30" fill="#fbbf24" font-family="DejaVu Sans Mono, monospace" font-size="16" font-weight="700">T4</text>
    <text x="416" y="54" fill="#faf5ee" font-family="Inter, sans-serif" font-size="13" font-weight="700">Crisp Crumble</text>
    <text x="416" y="71" fill="#b7a492" font-family="Inter, sans-serif" font-size="11">Dry bhuna bite</text>
  </g>
  <rect x="65" y="560" width="520" height="86" rx="10" fill="#231914" stroke="#4d392d" stroke-width="1.5"/>
  <text x="85" y="592" fill="#f59e0b" font-family="DejaVu Sans Mono, monospace" font-size="13" font-weight="700">THE 5-LAYER LEGO ARCHITECTURE</text>
  <text x="85" y="622" fill="#faf5ee" font-family="DejaVu Sans Mono, monospace" font-size="14">BYOC Carb + Barrier + Dal (T1–T4) + Flavor + Crunch</text>
  <text x="65" y="698" fill="#e5d8c8" font-family="Inter, sans-serif" font-size="14.5" font-weight="700">10 INDIAN REGIONS · 30 LEGUME PROTOCOLS · 6 PB BUILDS</text>
  <text x="65" y="726" fill="#b7a492" font-family="Inter, sans-serif" font-size="13">Mumbai · Maharashtra · Bengaluru · Chennai · Delhi</text>
  <text x="65" y="748" fill="#b7a492" font-family="Inter, sans-serif" font-size="13">Gujarat · Bengal · Hyderabad/Andhra · Kerala · Northeast</text>
  <rect x="65" y="815" width="520" height="2" fill="#4d392d"/>
  <text x="65" y="855" fill="#faf5ee" font-family="Inter, sans-serif" font-size="18" font-weight="800" letter-spacing="0.5">Bring Your Own Carb. We Engineered the Other Half.</text>
  <text x="65" y="882" fill="#9c8978" font-family="DejaVu Sans Mono, monospace" font-size="12">DUAL EDITION (INDIA ₹ / ABROAD $) · FREEZER-TO-MICROWAVE SPEC</text>
</svg>"""


PRINT_CSS = """
@page {
  size: 6.5in 9.25in;
  margin: 0.72in 0.65in 0.75in 0.65in;
  @top-left {
    content: "THE DAL MATRIX";
    font-family: "Inter", sans-serif;
    font-size: 7.5pt;
    font-weight: 700;
    letter-spacing: 0.1em;
    color: #8c7a6b;
  }
  @top-right {
    content: "MODULAR INDIAN LEGUME MANUAL";
    font-family: "Inter", sans-serif;
    font-size: 7.5pt;
    letter-spacing: 0.08em;
    color: #8c7a6b;
  }
  @bottom-center {
    content: counter(page);
    font-family: "Inter", sans-serif;
    font-size: 8.5pt;
    font-weight: 600;
    color: #5c4e43;
  }
}
@page :first {
  margin: 0;
  @top-left { content: none; }
  @top-right { content: none; }
  @bottom-center { content: none; }
}
* { box-sizing: border-box; }
body { margin: 0; font-family: "Bitstream Charter", "DejaVu Serif", Georgia, serif; font-size: 9.6pt; line-height: 1.5; color: #1f1a16; background: #ffffff; }
.cover-page { width: 100vw; height: 100vh; margin: 0; padding: 0; background: #1a1410; page-break-after: always; break-after: page; overflow: hidden; display: block; }
.cover-page svg { display: block; width: 100%; height: 100%; }
.toc-page { page-break-after: always; break-after: page; }
.toc-page h1 { font-family: "Inter Display", "Inter", sans-serif; font-size: 22pt; font-weight: 900; color: #1f1a16; margin: 0 0 0.22in 0; border-bottom: 3px solid #c2410c; padding-bottom: 0.09in; }
.toc-list { list-style: none; padding: 0; margin: 0; }
.toc-list li { display: flex; justify-content: space-between; padding: 5.5pt 0; border-bottom: 1px dotted #d6ccc0; font-family: "Inter", sans-serif; font-size: 9.2pt; }
.toc-list a { color: #1f1a16; text-decoration: none; font-weight: 600; }
.toc-part-num { color: #c2410c; font-family: "DejaVu Sans Mono", monospace; font-size: 8.2pt; font-weight: 700; margin-right: 8pt; }
section.chapter { page-break-before: always; break-before: page; }
h1.chapter-title { font-family: "Inter Display", "Inter", sans-serif; font-size: 19.5pt; font-weight: 900; line-height: 1.15; color: #1a1410; margin: 0 0 6pt 0; padding-bottom: 7pt; border-bottom: 2.5pt solid #c2410c; break-after: avoid; }
h3.chapter-subtitle { font-family: "Bitstream Charter", Georgia, serif; font-size: 11.2pt; font-weight: 400; font-style: italic; color: #6b5c4f; margin: 2pt 0 11pt 0; break-after: avoid; }
h2 { font-family: "Inter", sans-serif; font-size: 12.6pt; font-weight: 800; color: #1f1a16; margin: 15pt 0 5pt 0; break-after: avoid; }
h2.protocol-heading { background: #faf3ec; border-left: 4pt solid #c2410c; padding: 6.5pt 10pt; margin-top: 16pt; border-radius: 0 5pt 5pt 0; color: #9a3412; font-size: 12pt; break-after: avoid; }
h3 { font-family: "Inter", sans-serif; font-size: 10.2pt; font-weight: 700; color: #3d2e24; margin: 10pt 0 4pt 0; break-after: avoid; }
h4 { font-family: "Inter", sans-serif; font-size: 9.5pt; font-weight: 700; color: #c2410c; margin: 8pt 0 3pt 0; break-after: avoid; }
p { margin: 0 0 6.5pt 0; orphans: 3; widows: 3; }
ul, ol { margin: 4pt 0 8pt 0; padding-left: 17pt; }
li { margin-bottom: 2.5pt; }
li > ul { margin-top: 2pt; margin-bottom: 3pt; }
a { color: #b83b0b; text-decoration: none; }
code { font-family: "DejaVu Sans Mono", monospace; font-size: 8.1pt; background: #f4eee7; color: #7c2d12; padding: 1pt 3.5pt; border-radius: 3pt; }
pre.schematic { background: #1d1815; color: #f7efe6; padding: 8.5pt 10.5pt; border-radius: 6pt; font-size: 7.6pt; line-height: 1.45; white-space: pre-wrap; break-inside: avoid; margin: 7pt 0 9pt 0; }
pre.schematic code { background: transparent; color: #f7efe6; padding: 0; font-size: 7.6pt; }
blockquote.epigraph { margin: 6pt 0 11pt 0; padding: 6pt 12pt; border-left: 3pt solid #d97706; color: #57493d; font-style: italic; background: #fdfaf6; break-inside: avoid; }
blockquote.lab-note { margin: 8pt 0 10pt 0; padding: 7.5pt 11pt; border: 1pt solid #e5d5c3; border-left: 3.5pt solid #c2410c; border-radius: 4pt; background: #fff9f2; font-size: 8.8pt; break-inside: avoid; }
blockquote p { margin: 0; }
.math-block { text-align: center; font-family: "Inter", sans-serif; font-size: 10.2pt; font-weight: 700; padding: 6.5pt 10pt; margin: 7pt 0; background: #faf5ef; border: 1pt solid #e5d5c3; border-radius: 5pt; color: #9a3412; break-inside: avoid; }
hr { border: 0; border-top: 1pt solid #e2d8cc; margin: 11pt 0; }
.table-wrap { margin: 7pt 0 9pt 0; break-inside: avoid; }
table { width: 100%; border-collapse: collapse; font-family: "Inter", sans-serif; font-size: 7.8pt; line-height: 1.36; }
table.spec-table { border: 1pt solid #e2d4c5; }
table.spec-table th { background: #2b211b; color: #faf5ee; font-size: 7.4pt; text-transform: uppercase; letter-spacing: 0.05em; }
table.spec-table td:first-child { font-weight: 700; width: 34%; background: #faf5ef; color: #4a372a; }
th, td { padding: 4pt 5pt; border-bottom: 0.6pt solid #e2d8cc; vertical-align: top; }
thead th { background: #f3ebe1; color: #2b211b; font-weight: 700; border-bottom: 1.4pt solid #c2410c; }
tbody tr:nth-child(even) { background: #fcfaf7; }
.align-left { text-align: left; }
.align-center { text-align: center; }
.align-right { text-align: right; }
"""

EPUB_CSS = """
body { font-family: Georgia, "Times New Roman", serif; line-height: 1.55; margin: 0 4%; }
h1, h2, h3, h4 { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.25; }
h1.chapter-title { border-bottom: 2px solid #c2410c; padding-bottom: 0.35em; margin-top: 0.5em; }
h3.chapter-subtitle { font-style: italic; font-weight: normal; opacity: 0.8; margin-top: -0.4em; }
h2.protocol-heading { border-left: 4px solid #c2410c; padding: 0.35em 0.6em; background: rgba(194, 65, 12, 0.08); }
code { font-family: monospace; font-size: 0.9em; padding: 0.1em 0.25em; background: rgba(128,128,128,0.12); border-radius: 3px; }
pre.schematic { font-family: monospace; font-size: 0.82em; padding: 0.7em; border: 1px solid rgba(128,128,128,0.3); white-space: pre-wrap; }
blockquote.epigraph { border-left: 3px solid #d97706; padding-left: 0.9em; font-style: italic; margin: 1em 0; }
blockquote.lab-note { border: 1px solid rgba(194,65,12,0.35); border-left: 4px solid #c2410c; padding: 0.6em 0.85em; margin: 1em 0; font-size: 0.94em; }
.math-block { text-align: center; font-weight: bold; padding: 0.6em; border: 1px solid rgba(128,128,128,0.3); margin: 0.8em 0; }
table { width: 100%; border-collapse: collapse; font-size: 0.86em; margin: 0.8em 0; }
th, td { border-bottom: 1px solid rgba(128,128,128,0.3); padding: 0.35em 0.45em; text-align: left; vertical-align: top; }
thead th { border-bottom: 2px solid #c2410c; font-weight: bold; }
.align-center { text-align: center; }
.align-right { text-align: right; }
hr { border: 0; border-top: 1px solid rgba(128,128,128,0.35); margin: 1.2em 0; }
"""


def build_pdf() -> Path:
    print("1/3 Building Print-Ready HTML & PDF...")
    toc_items = []
    chapters_html = []

    for idx, (fname, label, _group) in enumerate(CHAPTER_ORDER, start=1):
        cid = f"ch{idx:02d}"
        md_text = (CHAPTERS_DIR / fname).read_text(encoding="utf-8")
        body_html = md_to_xhtml(md_text, cid, mode="pdf")
        toc_items.append(
            f'<li><a href="#{cid}"><span class="toc-part-num">{idx:02d}</span>{html.escape(label)}</a></li>'
        )
        chapters_html.append(f'<section class="chapter" id="{cid}">\n{body_html}\n</section>')

    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{BOOK_TITLE}</title>
  <style>{PRINT_CSS}</style>
</head>
<body>
  <div class="cover-page">{COVER_SVG}</div>
  <section class="toc-page">
    <h1>Contents</h1>
    <p style="font-style:italic;color:#6b5c4f;margin-bottom:12pt;">{BOOK_SUBTITLE}</p>
    <ul class="toc-list">
      {''.join(toc_items)}
    </ul>
    <div style="margin-top:16pt;padding:9pt 12pt;background:#faf5ef;border-left:3.5pt solid #c2410c;font-size:8.4pt;font-family:Inter,sans-serif;">
      <strong>Edition Notes:</strong> Dual India (₹) &amp; Abroad ($) Pantry Standards · 800–1000W Microwave Reheat Specs · 8 Core Legumes × 4 Engineered Textures (T1–T4) × 10 Indian Regions (30 Regional Protocols) + 6 Peanut-Butter Redemption Builds.
    </div>
  </section>
  {''.join(chapters_html)}
</body>
</html>"""

    html_path = DIST_DIR / "The_Dal_Matrix.html"
    pdf_path = DIST_DIR / "The_Dal_Matrix.pdf"
    html_path.write_text(full_html, encoding="utf-8")

    chrome_profile = "/tmp/chrome-dal-matrix-pdf"
    shutil.rmtree(chrome_profile, ignore_errors=True)
    cmd = [
        "google-chrome",
        "--headless",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        f"--user-data-dir={chrome_profile}",
        "--no-pdf-header-footer",
        f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=60)
    shutil.rmtree(chrome_profile, ignore_errors=True)
    print(f"    PDF generated: {pdf_path} ({pdf_path.stat().st_size / 1024:.1f} KB)")
    return pdf_path


def build_epub() -> Path:
    print("2/3 Building EPUB 3 Edition...")
    epub_path = DIST_DIR / "The_Dal_Matrix.epub"
    book_uuid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_DNS, 'the-dal-matrix.cookbook.v1')}"
    modified = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    files_to_validate: dict[str, str] = {}

    cover_xhtml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en" xml:lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{BOOK_TITLE} — Cover</title>
  <style>body {{ margin: 0; padding: 0; text-align: center; background: #1a1410; }} svg {{ max-width: 100%; height: auto; }}</style>
</head>
<body>
  <div>{COVER_SVG}</div>
</body>
</html>"""
    files_to_validate["OEBPS/cover.xhtml"] = cover_xhtml

    manifest_items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml" />',
        '<item id="css" href="styles.css" media-type="text/css" />',
        '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml" />',
    ]
    spine_items = ['<itemref idref="cover" />', '<itemref idref="nav" />']
    nav_links = []
    ncx_points = []

    for idx, (fname, label, _group) in enumerate(CHAPTER_ORDER, start=1):
        cid = f"ch{idx:02d}"
        out_name = f"{cid}.xhtml"
        md_text = (CHAPTERS_DIR / fname).read_text(encoding="utf-8")
        body_xhtml = md_to_xhtml(md_text, cid, mode="epub")
        ch_doc = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en" xml:lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(label)}</title>
  <link rel="stylesheet" type="text/css" href="styles.css" />
</head>
<body>
  <section id="{cid}">
{body_xhtml}
  </section>
</body>
</html>"""
        files_to_validate[f"OEBPS/{out_name}"] = ch_doc
        manifest_items.append(f'<item id="{cid}" href="{out_name}" media-type="application/xhtml+xml" />')
        spine_items.append(f'<itemref idref="{cid}" />')
        nav_links.append(f'      <li><a href="{out_name}">{html.escape(label)}</a></li>')
        ncx_points.append(
            f'    <navPoint id="nav-{cid}" playOrder="{idx}"><navLabel><text>{html.escape(label)}</text></navLabel><content src="{out_name}" /></navPoint>'
        )

    nav_xhtml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Table of Contents — {BOOK_TITLE}</title>
  <link rel="stylesheet" type="text/css" href="styles.css" />
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>Table of Contents</h1>
    <ol>
{chr(10).join(nav_links)}
    </ol>
  </nav>
</body>
</html>"""
    files_to_validate["OEBPS/nav.xhtml"] = nav_xhtml

    toc_ncx = f"""<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="{book_uuid}" />
    <meta name="dtb:depth" content="1" />
    <meta name="dtb:totalPageCount" content="0" />
    <meta name="dtb:maxPageNumber" content="0" />
  </head>
  <docTitle><text>{BOOK_TITLE}</text></docTitle>
  <navMap>
{chr(10).join(ncx_points)}
  </navMap>
</ncx>"""
    files_to_validate["OEBPS/toc.ncx"] = toc_ncx

    content_opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId" xml:lang="en">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="BookId">{book_uuid}</dc:identifier>
    <dc:title>{BOOK_TITLE}: {BOOK_SUBTITLE}</dc:title>
    <dc:creator>{BOOK_AUTHOR}</dc:creator>
    <dc:language>en</dc:language>
    <dc:description>{BOOK_TAGLINE}</dc:description>
    <meta property="dcterms:modified">{modified}</meta>
  </metadata>
  <manifest>
    {chr(10).join("    " + m for m in manifest_items)}
  </manifest>
  <spine toc="ncx">
    {chr(10).join("    " + s for s in spine_items)}
  </spine>
</package>"""
    files_to_validate["OEBPS/content.opf"] = content_opf

    container_xml = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml" />
  </rootfiles>
</container>"""
    files_to_validate["META-INF/container.xml"] = container_xml

    for path_key, xml_str in files_to_validate.items():
        try:
            ET.fromstring(xml_str.encode("utf-8"))
        except ET.ParseError as exc:
            raise RuntimeError(f"XML validation failed in {path_key}: {exc}") from exc
    print(f"    XML validation passed across all {len(files_to_validate)} EPUB files!")

    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("OEBPS/styles.css", EPUB_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for path_key, xml_str in files_to_validate.items():
            zf.writestr(path_key, xml_str.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

    print(f"    EPUB generated: {epub_path} ({epub_path.stat().st_size / 1024:.1f} KB)")
    return epub_path


SITE_SHARED_CSS = """
:root {
  color-scheme: light dark;
  --bg: #faf8f4;
  --surface: #ffffff;
  --surface-alt: #f5efe7;
  --border: #e5ded3;
  --fg: #1d1915;
  --muted: #665d53;
  --primary: #c2410c;
  --primary-hover: #9a3412;
  --primary-fg: #ffffff;
  --accent: #d97706;
  --success: #15803d;
  --radius: 12px;
  font-family: "Inter", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #13110f;
    --surface: #1d1916;
    --surface-alt: #26201c;
    --border: #352d27;
    --fg: #f5efe7;
    --muted: #a99d90;
    --primary: #ea580c;
    --primary-hover: #f97316;
    --accent: #fbbf24;
    --success: #4ade80;
  }
}
:root[data-theme="dark"] {
  --bg: #13110f;
  --surface: #1d1916;
  --surface-alt: #26201c;
  --border: #352d27;
  --fg: #f5efe7;
  --muted: #a99d90;
  --primary: #ea580c;
  --primary-hover: #f97316;
  --accent: #fbbf24;
  --success: #4ade80;
}
*, *::before, *::after { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--fg); line-height: 1.6; }
a { color: var(--primary); text-decoration: none; }
a:hover { text-decoration: underline; }
:where(a, button, input, select):focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
.visually-hidden:where(:not(:focus-within, :active)) {
  position: absolute !important; clip-path: inset(50%) !important; overflow: hidden !important;
  width: 1px !important; height: 1px !important; margin: -1px !important; padding: 0 !important;
  border: 0 !important; white-space: nowrap !important;
}
.topbar {
  position: sticky; top: 0; z-index: 40;
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  backdrop-filter: blur(10px);
  border-block-end: 1px solid var(--border);
}
.topbar-inner {
  max-inline-size: 1200px; margin-inline: auto; padding: 0.7rem 1.25rem;
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.75rem;
}
.brand { display: inline-flex; align-items: center; gap: 0.55rem; font-weight: 900; font-size: 1rem; color: var(--fg); letter-spacing: -0.02em; }
.brand:hover { text-decoration: none; }
.brand-dot { inline-size: 10px; block-size: 10px; border-radius: 3px; background: var(--primary); display: inline-block; }
.nav-links { display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; }
.nav-links a, .theme-btn {
  font: inherit; font-size: 0.84rem; font-weight: 600; color: var(--fg);
  padding: 0.45rem 0.75rem; min-block-size: 38px; border-radius: 8px;
  display: inline-flex; align-items: center; gap: 0.35rem;
  border: 1px solid transparent; background: transparent; cursor: pointer;
}
.nav-links a:hover, .theme-btn:hover { background: var(--surface-alt); text-decoration: none; }
.nav-links a[aria-current="page"] { background: color-mix(in srgb, var(--primary) 14%, transparent); color: var(--primary); border-color: color-mix(in srgb, var(--primary) 35%, transparent); }
.theme-btn { border-color: var(--border); }
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 0.45rem;
  padding: 0.65rem 1.1rem; min-block-size: 44px; border-radius: 10px;
  font-size: 0.88rem; font-weight: 700; border: 1px solid var(--border);
  background: var(--surface); color: var(--fg); cursor: pointer; text-decoration: none;
}
.btn:hover { background: var(--surface-alt); text-decoration: none; }
.btn-primary { background: var(--primary); color: var(--primary-fg); border-color: var(--primary); }
.btn-primary:hover { background: var(--primary-hover); }
.container { max-inline-size: 1200px; margin-inline: auto; padding: 1.5rem 1.25rem; }
.site-footer {
  border-block-start: 1px solid var(--border); margin-block-start: 3rem;
  padding: 1.5rem 1.25rem; text-align: center; font-size: 0.82rem; color: var(--muted);
}
"""

THEME_TOGGLE_JS = """
const themeBtn = document.getElementById('theme-toggle');
const savedTheme = localStorage.getItem('dal-matrix-theme');
if (savedTheme) document.documentElement.setAttribute('data-theme', savedTheme);
if (themeBtn) {
  const syncLabel = () => {
    const cur = document.documentElement.getAttribute('data-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    themeBtn.textContent = cur === 'dark' ? '☀ Light' : '☾ Dark';
    themeBtn.setAttribute('aria-pressed', cur === 'dark' ? 'true' : 'false');
  };
  syncLabel();
  themeBtn.addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    const next = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('dal-matrix-theme', next);
    syncLabel();
  });
}
"""


def nav_header(active: str) -> str:
    def cur(key: str) -> str:
        return ' aria-current="page"' if active == key else ""

    return f"""<header class="topbar">
  <div class="topbar-inner">
    <a href="index.html" class="brand"><span class="brand-dot" aria-hidden="true"></span>THE DAL MATRIX</a>
    <nav class="nav-links" aria-label="Primary">
      <a href="index.html"{cur("home")}>Home</a>
      <a href="book.html"{cur("book")}>Read the Book</a>
      <a href="generator.html"{cur("gen")}>Lego Generator</a>
      <a href="downloads/The_Dal_Matrix.pdf" download>PDF</a>
      <a href="downloads/The_Dal_Matrix.epub" download>EPUB</a>
      <button type="button" id="theme-toggle" class="theme-btn" aria-label="Toggle color theme">☾ Dark</button>
    </nav>
  </div>
</header>"""


def build_static_site(pdf_path: Path, epub_path: Path) -> Path:
    print("3/3 Building GitHub Pages Static Website in docs/...")
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")
    shutil.copy2(pdf_path, DOCS_DL_DIR / pdf_path.name)
    shutil.copy2(epub_path, DOCS_DL_DIR / epub_path.name)

    # --- 1. Build docs/index.html (Editorial Landing Page) ---
    groups: dict[str, list[tuple[int, str, str]]] = {}
    for idx, (_fname, label, grp) in enumerate(CHAPTER_ORDER, start=1):
        groups.setdefault(grp, []).append((idx, f"ch{idx:02d}", label))

    toc_cards_html = []
    for grp_name, items in groups.items():
        li_html = "".join(
            f'<li><a href="book.html#{cid}"><span class="num">{idx:02d}</span><span>{html.escape(lbl)}</span></a></li>'
            for idx, cid, lbl in items
        )
        toc_cards_html.append(
            f'<article class="toc-card"><h3>{html.escape(grp_name)}</h3><ul>{li_html}</ul></article>'
        )

    index_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{BOOK_TITLE} — Modular Indian Legume Cookbook &amp; Lego Meal Generator</title>
  <meta name="description" content="{BOOK_SUBTITLE}" />
  <style>
    {SITE_SHARED_CSS}
    .hero {{
      display: grid; grid-template-columns: 1fr; gap: 2rem; align-items: center;
      padding-block: 1.5rem 2.25rem;
    }}
    @media (min-width: 860px) {{ .hero {{ grid-template-columns: 1.35fr 0.85fr; gap: 2.75rem; }} }}
    .eyebrow {{ font-family: ui-monospace, monospace; font-size: 0.78rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.1em; color: var(--primary); margin: 0 0 0.5rem; }}
    .hero h1 {{ font-size: clamp(2.1rem, 4.5vw, 3.25rem); font-weight: 900; line-height: 1.06; letter-spacing: -0.03em; margin: 0 0 0.75rem; }}
    .hero-sub {{ font-size: 1.05rem; color: var(--muted); margin: 0 0 1.25rem; max-inline-size: 58ch; }}
    .cta-row {{ display: flex; flex-wrap: wrap; gap: 0.65rem; margin-block-end: 1.4rem; }}
    .stats-strip {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.65rem; }}
    @media (min-width: 560px) {{ .stats-strip {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }} }}
    .stat {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 0.75rem; }}
    .stat strong {{ display: block; font-family: ui-monospace, monospace; font-size: 1.25rem; color: var(--primary); }}
    .stat span {{ font-size: 0.76rem; color: var(--muted); }}
    .cover-frame {{
      max-inline-size: 360px; margin-inline: auto; border-radius: 14px; overflow: hidden;
      box-shadow: 0 22px 48px -12px rgba(0,0,0,0.35); border: 1px solid var(--border);
      aspect-ratio: 650 / 925;
    }}
    .pillars {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 1rem; margin-block: 1.5rem 2.5rem; }}
    .pillar {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 1.15rem; }}
    .pillar h3 {{ margin: 0 0 0.35rem; font-size: 0.98rem; color: var(--primary); }}
    .pillar p {{ margin: 0; font-size: 0.86rem; color: var(--muted); }}
    .toc-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 1rem; }}
    .toc-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 1.15rem; }}
    .toc-card h3 {{ margin: 0 0 0.7rem; font-size: 0.82rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--primary); border-block-end: 1px solid var(--border); padding-block-end: 0.45rem; }}
    .toc-card ul {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 0.3rem; }}
    .toc-card li a {{ display: flex; gap: 0.55rem; padding: 0.4rem 0.45rem; border-radius: 7px; color: var(--fg); font-size: 0.86rem; font-weight: 500; }}
    .toc-card li a:hover {{ background: var(--surface-alt); text-decoration: none; }}
    .toc-card .num {{ font-family: ui-monospace, monospace; font-size: 0.78rem; color: var(--primary); font-weight: 700; min-inline-size: 1.5rem; }}
  </style>
</head>
<body>
  <a href="#main-content" class="visually-hidden">Skip to content</a>
  {nav_header("home")}
  <main id="main-content" class="container">
    <section class="hero">
      <div>
        <p class="eyebrow">Culinary Systems Monograph · Open Edition</p>
        <h1>Bring Your Own Carb. We Engineered the Other Half.</h1>
        <p class="hero-sub">A witty, food-science-backed lab manual for vegetarian students and busy cooks: 8 Indian legumes engineered into 4 textures, paired with 10 regional flavor engines, designed to go from freezer to hot toast, dosa, paratha, or poha in 90 seconds.</p>
        <div class="cta-row">
          <a href="generator.html" class="btn btn-primary">Launch Lego Meal Generator</a>
          <a href="book.html" class="btn">Read Full Book Online</a>
          <a href="downloads/The_Dal_Matrix.pdf" download class="btn">Download PDF</a>
          <a href="downloads/The_Dal_Matrix.epub" download class="btn">Download EPUB</a>
        </div>
        <div class="stats-strip">
          <div class="stat"><strong>10</strong><span>Indian Regions</span></div>
          <div class="stat"><strong>30 + 6</strong><span>Dal &amp; PB Protocols</span></div>
          <div class="stat"><strong>90 sec</strong><span>Freezer to Plate</span></div>
          <div class="stat"><strong>₹44 / $1.55</strong><span>Per Complete Meal</span></div>
        </div>
      </div>
      <div class="cover-frame">{COVER_SVG}</div>
    </section>

    <section aria-labelledby="pillars-head">
      <h2 id="pillars-head" style="font-size:1.3rem;margin:0 0 0.5rem;">Why The Dal Matrix Works</h2>
      <div class="pillars">
        <article class="pillar">
          <h3>Legumes as the Indian Avocado</h3>
          <p>40–50% more protein per calorie than peanut butter, 5× the fiber, complete amino-acid synergy with bread/rice, and 4 engineered textures (<code>T1</code>–<code>T4</code>).</p>
        </article>
        <article class="pillar">
          <h3>Negative Food Pairing</h3>
          <p>Grounded in computational gastronomy (Jain, Rakhi &amp; Bagler, 2015): clean legume base + creamy bridge + sharp pan-Indian flavor bombs + dry crunch.</p>
        </article>
        <article class="pillar">
          <h3>Freeze–Thaw Engineered</h3>
          <p>Anti-syneresis Trail Test, 1.5 cm rapid-freeze slabs, and post-nuke aromatic stir-ins so toast never gets soggy and aromas never steam off.</p>
        </article>
        <article class="pillar">
          <h3>Cookbook + Commercial Spec</h3>
          <p>Works as a 45-minute Sunday student meal-prep protocol <em>and</em> includes a complete 3-sachet pre-packed frozen CPG kit spec &amp; COGS model.</p>
        </article>
      </div>
    </section>

    <section aria-labelledby="toc-head">
      <h2 id="toc-head" style="font-size:1.3rem;margin:0 0 0.85rem;">Explore All 16 Chapters</h2>
      <div class="toc-grid">
        {''.join(toc_cards_html)}
      </div>
    </section>
  </main>
  <footer class="site-footer">
    <strong>{BOOK_TITLE}</strong> · {BOOK_TAGLINE} · <a href="{REPO_URL}">View Source on GitHub</a>
  </footer>
  <script>{THEME_TOGGLE_JS}</script>
</body>
</html>"""
    (DOCS_DIR / "index.html").write_text(index_html, encoding="utf-8")

    # --- 2. Build docs/book.html (Interactive Searchable Online Book Reader) ---
    chapters_data = []
    sidebar_items = []
    for idx, (fname, label, grp) in enumerate(CHAPTER_ORDER, start=1):
        cid = f"ch{idx:02d}"
        md_text = (CHAPTERS_DIR / fname).read_text(encoding="utf-8")
        body_html = md_to_xhtml(md_text, cid, mode="web")
        plain = re.sub(r"<[^>]+>", " ", body_html)
        plain = re.sub(r"\s+", " ", plain).strip()
        chapters_data.append({
            "id": cid,
            "num": idx,
            "label": label,
            "group": grp,
            "html": body_html,
            "plain": plain.lower(),
        })
        sidebar_items.append(
            f'<li><a href="#{cid}" data-ch="{cid}"><span class="ch-num">{idx:02d}</span><span>{html.escape(label)}</span></a></li>'
        )

    chapters_json = json.dumps(chapters_data).replace("</", "<\\/")

    book_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Read Online — {BOOK_TITLE}</title>
  <style>
    {SITE_SHARED_CSS}
    .reader-layout {{
      max-inline-size: 1240px; margin-inline: auto; padding: 1.25rem;
      display: grid; grid-template-columns: 1fr; gap: 1.5rem; align-items: start;
    }}
    @media (min-width: 960px) {{
      .reader-layout {{ grid-template-columns: 290px minmax(0, 1fr); }}
    }}
    .sidebar {{
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 1rem; display: grid; gap: 0.85rem;
    }}
    @media (min-width: 960px) {{
      .sidebar {{ position: sticky; top: 4.5rem; max-block-size: calc(100dvh - 5.75rem); overflow-y: auto; scrollbar-gutter: stable; overscroll-behavior: contain; }}
    }}
    .search-input {{
      font: inherit; font-size: max(0.88rem, 1em); width: 100%; min-block-size: 42px;
      padding: 0.45rem 0.75rem; border-radius: 8px; border: 1px solid var(--border);
      background: var(--bg); color: var(--fg);
    }}
    .toc-nav {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 0.25rem; }}
    .toc-nav a {{
      display: flex; align-items: baseline; gap: 0.5rem; padding: 0.45rem 0.55rem; border-radius: 7px;
      color: var(--fg); font-size: 0.82rem; font-weight: 500; line-height: 1.35;
    }}
    .toc-nav a:hover {{ background: var(--surface-alt); text-decoration: none; }}
    .toc-nav a.active {{ background: color-mix(in srgb, var(--primary) 15%, transparent); color: var(--primary); font-weight: 700; }}
    .ch-num {{ font-family: ui-monospace, monospace; font-size: 0.74rem; color: var(--primary); font-weight: 700; min-inline-size: 1.4rem; }}
    .reader-paper {{
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: clamp(1.25rem, 3vw, 2.5rem); min-inline-size: 0;
      font-family: "Bitstream Charter", Georgia, serif; font-size: 1.03rem; line-height: 1.68;
    }}
    .reader-paper h1.chapter-title {{ font-family: "Inter", system-ui, sans-serif; font-size: clamp(1.55rem, 3vw, 2.1rem); font-weight: 900; margin: 0 0 0.4rem; padding-block-end: 0.6rem; border-block-end: 3px solid var(--primary); line-height: 1.18; }}
    .reader-paper h3.chapter-subtitle {{ font-style: italic; font-weight: 400; color: var(--muted); font-size: 1.08rem; margin: 0.2rem 0 1.2rem; }}
    .reader-paper h2 {{ font-family: "Inter", system-ui, sans-serif; font-size: 1.3rem; font-weight: 800; margin: 1.8rem 0 0.65rem; }}
    .reader-paper h2.protocol-heading {{ background: var(--surface-alt); border-inline-start: 4px solid var(--primary); padding: 0.6rem 0.9rem; border-radius: 0 8px 8px 0; color: var(--primary); }}
    .reader-paper h3, .reader-paper h4 {{ font-family: "Inter", system-ui, sans-serif; margin: 1.2rem 0 0.45rem; }}
    .reader-paper code {{ font-family: ui-monospace, monospace; font-size: 0.85em; background: var(--surface-alt); color: var(--primary); padding: 0.1rem 0.35rem; border-radius: 4px; }}
    .reader-paper pre.schematic {{ background: #191512; color: #f6eee4; padding: 1rem; border-radius: 9px; overflow-x: auto; font-size: 0.82rem; line-height: 1.5; }}
    .reader-paper pre.schematic code {{ background: transparent; color: inherit; padding: 0; }}
    .reader-paper blockquote.epigraph {{ margin: 0.8rem 0 1.3rem; padding: 0.6rem 1rem; border-inline-start: 3px solid var(--accent); color: var(--muted); font-style: italic; background: var(--surface-alt); border-radius: 0 8px 8px 0; }}
    .reader-paper blockquote.lab-note {{ margin: 1rem 0; padding: 0.85rem 1.05rem; border: 1px solid var(--border); border-inline-start: 4px solid var(--primary); border-radius: 8px; background: color-mix(in srgb, var(--primary) 6%, var(--surface)); font-family: "Inter", system-ui, sans-serif; font-size: 0.9rem; }}
    .reader-paper blockquote p {{ margin: 0; }}
    .reader-paper .math-block {{ text-align: center; font-family: "Inter", sans-serif; font-weight: 700; padding: 0.75rem; margin: 1rem 0; background: var(--surface-alt); border: 1px solid var(--border); border-radius: 8px; color: var(--primary); }}
    .reader-paper .table-wrap {{ overflow-x: auto; margin: 1rem 0; }}
    .reader-paper table {{ width: 100%; border-collapse: collapse; font-family: "Inter", system-ui, sans-serif; font-size: 0.85rem; line-height: 1.45; }}
    .reader-paper th, .reader-paper td {{ padding: 0.55rem 0.65rem; border-block-end: 1px solid var(--border); text-align: left; vertical-align: top; }}
    .reader-paper thead th {{ background: var(--surface-alt); border-block-end: 2px solid var(--primary); font-weight: 700; }}
    .reader-paper table.spec-table td:first-child {{ font-weight: 700; inline-size: 32%; background: var(--surface-alt); }}
    .reader-paper .align-center {{ text-align: center; }}
    .reader-paper .align-right {{ text-align: right; }}
    .reader-paper hr {{ border: 0; border-block-start: 1px solid var(--border); margin: 1.6rem 0; }}
    .pager {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0.75rem; margin-block-start: 2rem; padding-block-start: 1.25rem; border-block-start: 1px solid var(--border); font-family: "Inter", system-ui, sans-serif; }}
    .search-hits {{ font-size: 0.78rem; color: var(--muted); }}
  </style>
</head>
<body>
  <a href="#chapter-article" class="visually-hidden">Skip to chapter text</a>
  {nav_header("book")}
  <div class="reader-layout">
    <aside class="sidebar" aria-label="Book Navigation">
      <search>
        <label for="book-search" class="visually-hidden">Search across all 16 chapters</label>
        <input id="book-search" type="search" class="search-input" placeholder="Search chapters, dals, spices..." autocomplete="off" />
        <p id="search-status" class="search-hits" aria-live="polite" style="margin:0.35rem 0 0;"></p>
      </search>
      <nav aria-label="Chapters">
        <ul id="toc-nav" class="toc-nav">
          {''.join(sidebar_items)}
        </ul>
      </nav>
    </aside>
    <main>
      <article id="chapter-article" tabindex="-1" class="reader-paper"></article>
    </main>
  </div>
  <footer class="site-footer">
    <strong>{BOOK_TITLE}</strong> · <a href="generator.html">Try the Lego Meal Generator</a> · <a href="downloads/The_Dal_Matrix.pdf" download>Download PDF</a> · <a href="downloads/The_Dal_Matrix.epub" download>Download EPUB</a>
  </footer>
  <script>
    {THEME_TOGGLE_JS}
    const CHAPTERS = {chapters_json};
    const article = document.getElementById('chapter-article');
    const tocNav = document.getElementById('toc-nav');
    const searchInput = document.getElementById('book-search');
    const searchStatus = document.getElementById('search-status');

    function renderChapter(id, scrollTop = true) {{
      const idx = Math.max(0, CHAPTERS.findIndex(c => c.id === id));
      const ch = CHAPTERS[idx];
      const prev = CHAPTERS[idx - 1];
      const next = CHAPTERS[idx + 1];

      const pager = `<nav class="pager" aria-label="Chapter pagination">
        ${{prev ? `<a class="btn" href="#${{prev.id}}">← ${{prev.label}}</a>` : '<span></span>'}}
        ${{next ? `<a class="btn btn-primary" href="#${{next.id}}">${{next.label}} →</a>` : `<a class="btn btn-primary" href="generator.html">Launch Lego Generator →</a>`}}
      </nav>`;

      article.innerHTML = ch.html + pager;
      document.title = `${{ch.label}} — {BOOK_TITLE}`;
      tocNav.querySelectorAll('a').forEach(a => a.classList.toggle('active', a.dataset.ch === ch.id));
      if (scrollTop) window.scrollTo({{ top: 0, behavior: 'instant' }});
    }}

    function loadFromHash() {{
      const h = (location.hash || '#ch01').replace('#', '');
      renderChapter(CHAPTERS.some(c => c.id === h) ? h : 'ch01');
    }}

    window.addEventListener('hashchange', loadFromHash);
    searchInput.addEventListener('input', () => {{
      const q = searchInput.value.trim().toLowerCase();
      let matches = 0;
      tocNav.querySelectorAll('li').forEach(li => {{
        const a = li.querySelector('a');
        const ch = CHAPTERS.find(c => c.id === a.dataset.ch);
        const hit = !q || ch.label.toLowerCase().includes(q) || ch.plain.includes(q);
        li.hidden = !hit;
        if (hit) matches++;
      }});
      searchStatus.textContent = q ? `${{matches}} matching chapter${{matches === 1 ? '' : 's'}}` : '';
    }});

    loadFromHash();
  </script>
</body>
</html>"""
    (DOCS_DIR / "book.html").write_text(book_html, encoding="utf-8")

    # --- 3. Build docs/generator.html (Inject site nav bar around our offline Lego Meal Generator) ---
    gen_src = (ROOT / "lego-meal-generator.html").read_text(encoding="utf-8")
    nav_css_inject = """
    .topbar { position: sticky; top: 0; z-index: 40; background: color-mix(in srgb, var(--card) 92%, transparent); backdrop-filter: blur(10px); border-block-end: 1px solid var(--border); }
    .topbar-inner { max-inline-size: 1160px; margin-inline: auto; padding: 0.7rem 1.25rem; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.75rem; }
    .brand { display: inline-flex; align-items: center; gap: 0.55rem; font-weight: 900; font-size: 1rem; color: var(--fg); text-decoration: none; letter-spacing: -0.02em; }
    .brand-dot { inline-size: 10px; block-size: 10px; border-radius: 3px; background: var(--primary); display: inline-block; }
    .nav-links { display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; }
    .nav-links a, .theme-btn { font: inherit; font-size: 0.84rem; font-weight: 600; color: var(--fg); text-decoration: none; padding: 0.45rem 0.75rem; min-block-size: 38px; border-radius: 8px; display: inline-flex; align-items: center; border: 1px solid transparent; background: transparent; cursor: pointer; }
    .nav-links a:hover, .theme-btn:hover { background: color-mix(in srgb, var(--primary) 10%, var(--card)); }
    .nav-links a[aria-current="page"] { background: color-mix(in srgb, var(--primary) 14%, transparent); color: var(--primary); border-color: color-mix(in srgb, var(--primary) 35%, transparent); }
    .theme-btn { border-color: var(--border); }
    :root[data-theme="dark"] { --bg: #141210; --card: #1e1a17; --border: #332c26; --fg: #f5efe7; --muted: #a99d90; --primary: #ea580c; --primary-fg: #ffffff; --success: #4ade80; --warning: #fbbf24; }
    :root[data-theme="light"] { --bg: #faf8f4; --card: #ffffff; --border: #e5ded3; --fg: #1d1915; --muted: #665d53; --primary: #c2410c; --primary-fg: #ffffff; --success: #15803d; --warning: #b45309; }
    """
    gen_site = gen_src.replace("</style>", nav_css_inject + "\n  </style>", 1)
    gen_site = gen_site.replace("<body>", f"<body>\n  {nav_header('gen')}", 1)
    gen_site = gen_site.replace("</body>", f"  <script>{THEME_TOGGLE_JS}</script>\n</body>", 1)
    (DOCS_DIR / "generator.html").write_text(gen_site, encoding="utf-8")

    print(f"    Static site built in {DOCS_DIR}: index.html, book.html, generator.html + PDF/EPUB downloads")
    return DOCS_DIR


if __name__ == "__main__":
    pdf = build_pdf()
    epub = build_epub()
    build_static_site(pdf, epub)
    print("ALL BUILDS COMPLETE!")
