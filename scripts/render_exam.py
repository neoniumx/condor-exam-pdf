#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pymupdf>=1.24", "latex2mathml>=3.77"]
# ///
"""
Condorlab Official Exam & Descriptive Answer Key PDF Renderer.

Accepts either:
  - Structured UTF-8 JSON (`exam` or `answer_key` mode), OR
  - Rich Markdown answer keys (`solutions.md` + `figures/` directory, with LaTeX math,
    inline PNG/SVG figures, `### بررسی گزینه‌ها`, `### نتیجه‌گیری`, `### از مقاله`,
    and Campbell/tip footers).

Renders a publication-grade RTL Persian A4 PDF using Condorlab's Vazirmatn/Estedad
typography, frameless figures, editorial tables, full-bleed pixel-art covers, vector
running headers, and automatic booklet facing-spread pagination.

Usage:
  uv run scripts/render_exam.py solutions.md output.pdf --proofs ./proofs
  uv run scripts/render_exam.py exam.json output.pdf --mode exam --figs-dir ./figs
"""
from __future__ import annotations

import argparse
import base64
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import latex2mathml.converter
import pymupdf as fitz

SKILL_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
CSS_PATH = ASSETS_DIR / "exam.css"

FA_TRANS = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")
EN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
SAFE_TAG_RE = re.compile(r"</?(?:i|b|strong|em|sub|sup|br|u|code)\s*/?>", re.IGNORECASE)

ORDINAL_ONES = {
    1: "یکمین",
    2: "دومین",
    3: "سومین",
    4: "چهارمین",
    5: "پنجمین",
    6: "ششمین",
    7: "هفتمین",
    8: "هشتمین",
    9: "نهمین",
}
ORDINAL_EXACT = {
    1: "اولین",
    2: "دومین",
    3: "سومین",
    4: "چهارمین",
    5: "پنجمین",
    6: "ششمین",
    7: "هفتمین",
    8: "هشتمین",
    9: "نهمین",
    10: "دهمین",
    11: "یازدهمین",
    12: "دوازدهمین",
    13: "سیزدهمین",
    14: "چهاردهمین",
    15: "پانزدهمین",
    16: "شانزدهمین",
    17: "هفدهمین",
    18: "هجدهمین",
    19: "نوزدهمین",
    20: "بیستمین",
    30: "سی‌امین",
    40: "چهلمین",
}
ORDINAL_TENS = {20: "بیست", 30: "سی", 40: "چهل"}


def persian_ordinal(n: int) -> str:
    if n in ORDINAL_EXACT:
        return ORDINAL_EXACT[n]
    tens, ones = (n // 10) * 10, n % 10
    if tens in ORDINAL_TENS and ones in ORDINAL_ONES:
        return f"{ORDINAL_TENS[tens]} و {ORDINAL_ONES[ones]}"
    return f"دورهٔ {fa(n)}"


def fa(x: object) -> str:
    return str(x).translate(FA_TRANS)


def en_int(s: str, default: int = 0) -> int:
    m = re.search(r"\d+", s.translate(EN_DIGITS))
    return int(m.group(0)) if m else default


def data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def img_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    if ext == ".svg":
        return "image/svg+xml"
    return "image/png"


def safe_inline(text: str) -> str:
    """Escape HTML while preserving harmless inline formatting tags."""
    parts: list[str] = []
    pos = 0
    for m in SAFE_TAG_RE.finditer(text):
        parts.append(html.escape(text[pos : m.start()], quote=True))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(html.escape(text[pos:], quote=True))
    return "".join(parts)


def tex_to_mathml(expr: str, display: bool = False) -> str:
    try:
        mml = latex2mathml.converter.convert(expr.strip(), display="block" if display else "inline")
        return mml
    except Exception:
        return f"<code>{html.escape(expr.strip())}</code>"


def md_inline(text: str) -> str:
    """Convert inline Markdown (math $...$, code `...`, links [t](u), **bold**, *italic*) to safe HTML."""
    tokens: list[str] = []

    def stash(html_frag: str) -> str:
        idx = len(tokens)
        tokens.append(html_frag)
        return f"\x00TOK{idx}\x00"

    # 1. Inline code `...`
    text = re.sub(r"`([^`]+)`", lambda m: stash(f"<code>{html.escape(m.group(1))}</code>"), text)
    # 2. Inline math $...$ (not $$)
    text = re.sub(
        r"(?<!\$)\$(?!\$)([^\n$]+?)(?<!\$)\$(?!\$)",
        lambda m: stash(f'<span class="math-inline" dir="ltr">{tex_to_mathml(m.group(1), display=False)}</span>'),
        text,
    )
    # 3. Markdown links [label](url)
    text = re.sub(
        r"\[([^\]]+)\]\((https?://[^)]+)\)",
        lambda m: stash(f'<a href="{html.escape(m.group(2), quote=True)}">{html.escape(m.group(1))}</a>'),
        text,
    )
    # 4. Escape remaining raw HTML except safe tags
    text = safe_inline(text)
    # 5. Bold **...** and italic *...*
    text = re.sub(r"\*\*([^*]+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", text)

    # Restore stashed tokens
    for i, frag in enumerate(tokens):
        text = text.replace(f"\x00TOK{i}\x00", frag)
    return text


def _detect_cohort_from_title(title: str) -> int:
    for n in range(49, 0, -1):
        if persian_ordinal(n) in title:
            return n
    m = re.search(r"دوره[‌ٔ]?\s*(\d+)", title.translate(EN_DIGITS))
    if m:
        return int(m.group(1))
    return 29


def _resolve_md_figure(rel: str, md_dir: Path, figs_dir: Path | None) -> Path | None:
    p = Path(rel)
    if p.is_absolute() and p.exists():
        return p
    cand = md_dir / rel
    if cand.exists():
        return cand
    if figs_dir:
        cand2 = figs_dir / p.name
        if cand2.exists():
            return cand2
        cand3 = figs_dir / rel
        if cand3.exists():
            return cand3
    return None


def _render_md_body(lines: list[str], md_dir: Path, figs_dir: Path | None) -> str:
    """Render Markdown paragraphs, pipe tables, $$ math blocks, images, and bullet lists to HTML."""
    out: list[str] = []
    para_buf: list[str] = []
    list_buf: list[str] = []
    tbl_buf: list[str] = []
    math_buf: list[str] | None = None

    def flush_para() -> None:
        if para_buf:
            joined = " ".join(s.strip() for s in para_buf if s.strip())
            if joined:
                out.append(f'<p class="ak-p">{md_inline(joined)}</p>')
            para_buf.clear()

    def flush_list() -> None:
        if list_buf:
            items = "".join(f"<li>{it}</li>" for it in list_buf)
            out.append(f'<ul class="ak-list">{items}</ul>')
            list_buf.clear()

    def flush_table() -> None:
        if not tbl_buf:
            return
        rows_raw = [[c.strip() for c in r.strip().strip("|").split("|")] for r in tbl_buf]
        tbl_buf.clear()
        if not rows_raw:
            return
        # Detect Markdown separator row like |---:|---|
        sep_idx = None
        if len(rows_raw) >= 2 and all(re.fullmatch(r":?-{2,}:?", c) for c in rows_raw[1] if c):
            sep_idx = 1
        headers = rows_raw[0] if sep_idx == 1 else []
        body_rows = rows_raw[2:] if sep_idx == 1 else rows_raw
        thead = (
            "<thead><tr>" + "".join(f"<th>{md_inline(h)}</th>" for h in headers) + "</tr></thead>"
            if headers
            else ""
        )
        tbody = (
            "<tbody>"
            + "".join("<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in r) + "</tr>" for r in body_rows)
            + "</tbody>"
        )
        tbl_cls = "q-table compact-table" if len(body_rows) >= 14 else "q-table"
        wrap_cls = "table-block allow-split" if len(body_rows) >= 18 else "table-block"
        out.append(f'<div class="{wrap_cls}"><table class="{tbl_cls}">{thead}{tbody}</table></div>')

    for raw in lines:
        s = raw.strip()
        if math_buf is not None:
            if s.endswith("$$"):
                tail = s[:-2].strip()
                if tail:
                    math_buf.append(tail)
                expr = "\n".join(math_buf)
                out.append(f'<div class="math-block" dir="ltr">{tex_to_mathml(expr, display=True)}</div>')
                math_buf = None
            else:
                math_buf.append(s)
            continue

        if not s:
            flush_para()
            flush_list()
            flush_table()
            continue

        # Markdown pipe table row
        if s.startswith("|") and s.endswith("|") and "|" in s[1:-1]:
            flush_para()
            flush_list()
            tbl_buf.append(s)
            continue
        flush_table()

        # Single-line display math $$...$$
        if s.startswith("$$") and s.endswith("$$") and len(s) > 4:
            flush_para()
            expr = s[2:-2].strip()
            if list_buf:
                list_buf[-1] += f'<div class="math-block" dir="ltr">{tex_to_mathml(expr, display=True)}</div>'
            else:
                out.append(f'<div class="math-block" dir="ltr">{tex_to_mathml(expr, display=True)}</div>')
            continue

        if s.startswith("$$"):
            flush_para()
            flush_list()
            math_buf = [s[2:].strip()] if s[2:].strip() else []
            continue

        # Image ![caption](path)
        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", s)
        if m_img:
            flush_para()
            flush_list()
            cap, rel = m_img.group(1).strip(), m_img.group(2).strip()
            fp = _resolve_md_figure(rel, md_dir, figs_dir)
            if fp:
                cap_html = f'<div class="fig-caps"><div class="fig-cap">{md_inline(cap)}</div></div>' if cap else ""
                out.append(
                    f'<div class="fig-block"><div class="q-figs"><figure class="q-fig">'
                    f'<img src="{data_uri(fp, img_mime(fp))}" alt=""></figure></div>{cap_html}</div>'
                )
            continue

        # Bullet item (* or -)
        m_li = re.match(r"^[*-]\s+(.*)$", s)
        if m_li:
            flush_para()
            list_buf.append(md_inline(m_li.group(1).strip()))
            continue

        # Indented continuation of a list item (e.g., display math inside bullet)
        if list_buf and raw.startswith(("  ", "\t")):
            list_buf[-1] += " " + md_inline(s)
            continue

        flush_list()
        para_buf.append(s)

    flush_para()
    flush_list()
    flush_table()
    return "".join(out)


def _strip_internal_notes(text: str) -> str:
    """Strip HTML comments (e.g. <!-- REVIEW: ... -->) and internal editorial/audit notes."""
    # 1. Remove all HTML comments (single-line or multi-line)
    text = re.sub(r"<!--[\s\S]*?-->", "", text)
    # 2. Remove internal editorial/audit lines (REVIEW callouts, local file paths, revise tags)
    cleaned: list[str] = []
    for ln in text.splitlines():
        s = ln.strip()
        if re.match(r"^>\s*(?:\*\*)?یادداشت\s+(?:نهایی‌سازی|ممیزی\s+علمی|علمی\s+صادقانه)", s):
            continue
        if re.search(r"`REVIEW`|output/issues\.md|shared/Condorlab-|\.md\b|`revise-\d+`", s, re.IGNORECASE):
            continue
        cleaned.append(ln)
    return "\n".join(cleaned)


def parse_markdown_spec(md_path: Path, figs_dir: Path | None) -> dict:
    """Parse a Condorlab Markdown descriptive answer key into a structured spec."""
    text = _strip_internal_notes(md_path.read_text(encoding="utf-8"))
    md_dir = md_path.parent
    lines = text.splitlines()

    doc_title = ""
    for ln in lines:
        if ln.startswith("# "):
            doc_title = ln[2:].strip()
            break

    stage = 2 if ("مرحلهٔ دوم" in doc_title or "مرحله دوم" in doc_title or "مرحله ۲" in doc_title or "مرحله 2" in doc_title) else 1
    cohort = _detect_cohort_from_title(doc_title)
    m_yr = re.search(r"(13\d\d|14\d\d)", doc_title.translate(EN_DIGITS))
    year = int(m_yr.group(1)) if m_yr else ((1375 + cohort) if stage == 1 else (1376 + cohort))

    # Split into intro sections (before Question 1) and per-question chunks on `## ...`
    intro_sections: list[tuple[str, list[str]]] = []
    chunks: list[tuple[str, list[str]]] = []
    cur_head: str | None = None
    cur_is_q = False
    cur_lines: list[str] = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("## "):
            if cur_head is not None:
                (chunks if cur_is_q else intro_sections).append((cur_head, cur_lines))
            cur_head = s[3:].strip()
            cur_is_q = bool(re.match(r"^(?:پرسش|سوال|سؤال)\b", cur_head))
            cur_lines = []
        elif cur_head is not None:
            if s == "---":
                continue
            cur_lines.append(ln)
    if cur_head is not None:
        (chunks if cur_is_q else intro_sections).append((cur_head, cur_lines))

    intro_html_parts: list[str] = []
    for ihead, ilines in intro_sections:
        intro_html_parts.append(
            f'<section class="question ak-rich"><div class="q-head"><span class="q-num">{html.escape(ihead)}</span></div>'
        )
        sub_title = ""
        sub_lines: list[str] = []
        sub_blocks: list[tuple[str, list[str]]] = []
        for ln in ilines:
            if ln.strip().startswith("### "):
                if sub_title or any(x.strip() for x in sub_lines):
                    sub_blocks.append((sub_title, sub_lines))
                sub_title = ln.strip()[4:].strip()
                sub_lines = []
            else:
                sub_lines.append(ln)
        if sub_title or any(x.strip() for x in sub_lines):
            sub_blocks.append((sub_title, sub_lines))
        for st, sl in sub_blocks:
            if st:
                intro_html_parts.append(f'<div class="sub-h">{html.escape(st)}</div>')
            intro_html_parts.append(f'<div class="ak-sec">{_render_md_body(sl, md_dir, figs_dir)}</div>')
        intro_html_parts.append("</section>")
    if intro_html_parts:
        intro_html_parts.append('<div style="break-after:page;"></div>')

    questions: list[dict] = []
    for head, q_lines in chunks:
        # e.g. "پرسش ۱ — گزینه ۳" or "پرسش ۱: عنوان — گزینه ۳"
        q_num = en_int(head, len(questions) + 1)
        correct_opt: object = None
        dropped = "حذف" in head
        m_opt = re.search(r"گزینه[‌ٔ]?\s*([\d۰-۹]+(?:\s*و\s*[\d۰-۹]+)*)", head)
        if m_opt:
            nums = [int(x) for x in re.findall(r"\d+", m_opt.group(1).translate(EN_DIGITS))]
            correct_opt = nums[0] if len(nums) == 1 else nums

        # Extract footer line (`**فصل کمپبل:** ... · **نکته آموزشی:** ...`)
        campbell = ""
        tip = ""
        body_lines: list[str] = []
        for ln in q_lines:
            if "**فصل کمپبل:**" in ln or "**نکته آموزشی:**" in ln:
                parts = re.split(r"\s*·\s*", ln.strip())
                for pt in parts:
                    if "**فصل کمپبل:**" in pt:
                        campbell = re.sub(r"\*\*فصل کمپبل:\*\*\s*", "", pt).strip()
                    elif "**نکته آموزشی:**" in pt:
                        tip = re.sub(r"\*\*نکته آموزشی:\*\*\s*", "", pt).strip()
            else:
                body_lines.append(ln)

        # Split body into `### Subsection` blocks
        sections: list[tuple[str, list[str]]] = []
        sec_title = ""
        sec_lines: list[str] = []
        for ln in body_lines:
            if ln.strip().startswith("### "):
                if sec_title or any(x.strip() for x in sec_lines):
                    sections.append((sec_title, sec_lines))
                sec_title = ln.strip()[4:].strip()
                sec_lines = []
            else:
                sec_lines.append(ln)
        if sec_title or any(x.strip() for x in sec_lines):
            sections.append((sec_title, sec_lines))

        rich_html_parts: list[str] = []
        opt_reviews: list[dict] = []
        for stitle, slines in sections:
            if "بررسی گزینه‌ها" in stitle or "بررسی گزینه" in stitle:
                # Parse **گزینه ۱ — نادرست:** ...
                corr_set = (
                    set(correct_opt)
                    if isinstance(correct_opt, list)
                    else ({correct_opt} if isinstance(correct_opt, int) else set())
                )
                cur_rev: dict | None = None
                for sl in slines:
                    s = sl.strip()
                    if not s:
                        continue
                    m_r = re.match(r"^\*\*گزینه\s*([\d۰-۹]+)\s*[—–-]\s*([^*:]+?):\*\*\s*(.*)$", s)
                    if m_r:
                        ono = int(m_r.group(1).translate(EN_DIGITS))
                        status = m_r.group(2).strip()
                        if corr_set:
                            is_corr = ono in corr_set
                        else:
                            is_corr = ("درست" in status or "صحیح" in status) and (
                                "نادرست" not in status and "غلط" not in status
                            )
                        cur_rev = {"option": ono, "correct": is_corr, "status": status, "html": md_inline(m_r.group(3).strip())}
                        opt_reviews.append(cur_rev)
                    elif cur_rev is not None:
                        cur_rev["html"] += " " + md_inline(s)
                if opt_reviews:
                    rich_html_parts.append(f'<div class="sub-h">{html.escape(stitle)}</div>')
                    rev_html = []
                    for r in opt_reviews:
                        rcls = "opt-rev correct" if r["correct"] else "opt-rev"
                        tag = f"گزینهٔ {fa(r['option'])} (پاسخ صحیح):" if r["correct"] else f"گزینهٔ {fa(r['option'])}:"
                        rev_html.append(
                            f'<div class="{rcls}"><span class="opt-rev-tag">{tag}</span>'
                            f'<div class="opt-body">{r["html"]}</div></div>'
                        )
                    rich_html_parts.append(f'<div class="opt-reviews">{"".join(rev_html)}</div>')
            elif "نتیجه‌گیری" in stitle:
                inner = _render_md_body(slines, md_dir, figs_dir)
                rich_html_parts.append(
                    f'<div class="conclusion-box"><span class="box-lbl">نتیجه‌گیری:</span>{inner}</div>'
                )
            elif "از مقاله" in stitle:
                inner = _render_md_body(slines, md_dir, figs_dir)
                rich_html_parts.append(
                    f'<div class="paper-box"><span class="box-lbl">از مقالهٔ منبع</span>{inner}</div>'
                )
            else:
                if stitle:
                    rich_html_parts.append(f'<div class="sub-h">{html.escape(stitle)}</div>')
                rich_html_parts.append(f'<div class="ak-sec">{_render_md_body(slines, md_dir, figs_dir)}</div>')

        if campbell:
            rich_html_parts.append(f'<div class="campbell-row"><strong>فصل کمپبل:</strong> {md_inline(campbell)}</div>')
        if tip:
            rich_html_parts.append(f'<div class="tip-box"><strong>نکتهٔ آموزشی:</strong> {md_inline(tip)}</div>')

        questions.append(
            {
                "number": q_num,
                "correctOption": correct_opt,
                "dropped": dropped,
                "richAnswerHtml": "".join(rich_html_parts),
            }
        )

    return {
        "mode": "answer_key",
        "stage": stage,
        "cohort": cohort,
        "year": year,
        "isRichMarkdown": True,
        "introHtml": "".join(intro_html_parts),
        "questions": questions,
    }


def render_blocks(blocks: list[dict], figs_dir: Path, text_cls: str = "q-stem") -> str:
    out: list[str] = []
    for blk in blocks:
        btype = blk.get("type")
        if btype == "text":
            txt = (blk.get("content") or "").strip()
            if txt:
                out.append(f'<div class="{text_cls}">{safe_inline(txt)}</div>')
        elif btype == "figures":
            raw_items = blk.get("items") or []
            fig_items: list[str] = []
            for it in raw_items:
                if isinstance(it, str):
                    fn, lbl = it, ""
                else:
                    fn, lbl = it.get("file", ""), (it.get("label") or "").strip()
                fp = Path(fn) if Path(fn).is_absolute() else (figs_dir / fn)
                if fn and fp.exists():
                    flbl = f'<div class="fig-lbl">{safe_inline(lbl)}</div>' if lbl else ""
                    fig_items.append(f'<figure class="q-fig">{flbl}<img src="{data_uri(fp, img_mime(fp))}" alt=""></figure>')
            if fig_items:
                n_figs = len(fig_items)
                cls = f"q-figs cols-{n_figs}" if n_figs in (2, 3, 4) else "q-figs"
                mh = blk.get("maxHeightPt")
                auto_mh = blk.get("_autoMaxHeightPt")
                eff_mh = (
                    min(float(mh), float(auto_mh))
                    if (mh and auto_mh)
                    else (float(mh) if mh else (float(auto_mh) if auto_mh else None))
                )
                if eff_mh:
                    fig_items = [
                        it.replace("<img ", f'<img style="max-height:{eff_mh:.1f}pt;" ', 1)
                        for it in fig_items
                    ]
                caps_html = ""
                caps = blk.get("captions")
                cap = blk.get("caption")
                if isinstance(caps, list) and caps:
                    inner = "".join(f'<div class="fig-cap">{safe_inline(str(c))}</div>' for c in caps if str(c).strip())
                    if inner:
                        caps_html = f'<div class="fig-caps">{inner}</div>'
                elif isinstance(cap, str) and cap.strip():
                    caps_html = f'<div class="fig-caps"><div class="fig-cap">{safe_inline(cap.strip())}</div></div>'
                out.append(f'<div class="fig-block"><div class="{cls}">{"".join(fig_items)}</div>{caps_html}</div>')
        elif btype == "table":
            headers = blk.get("headers") or []
            rows = blk.get("rows") or []
            tcap = (blk.get("caption") or "").strip()
            cap_html = f'<div class="table-cap">{safe_inline(tcap)}</div>' if tcap else ""
            thead = (
                "<thead><tr>" + "".join(f"<th>{safe_inline(str(h))}</th>" for h in headers) + "</tr></thead>"
                if headers
                else ""
            )
            tbody = (
                "<tbody>"
                + "".join("<tr>" + "".join(f"<td>{safe_inline(str(c))}</td>" for c in r) + "</tr>" for r in rows)
                + "</tbody>"
            )
            is_opt_tbl = len(rows) == 5 and rows and str(rows[0][0]).strip() in ("1", "۱", "1)", "۱)")
            tbl_cls = "q-table opt-table" if is_opt_tbl else "q-table"
            out.append(f'<div class="table-block">{cap_html}<table class="{tbl_cls}">{thead}{tbody}</table></div>')
    return "".join(out)


def _format_answer_pill(q: dict) -> tuple[str, bool]:
    if q.get("dropped"):
        return "سوال حذف‌شده", True
    ans = q.get("correctOption")
    if ans is None:
        ans = q.get("answer")
    if ans is None:
        return "", False
    if isinstance(ans, int):
        return f"پاسخ صحیح: گزینهٔ {fa(ans)}", False
    if isinstance(ans, list) and ans:
        joined = " و ".join(fa(x) for x in ans)
        return f"پاسخ‌های صحیح: گزینه‌های {joined}", False
    s = str(ans).strip()
    if not s:
        return "", False
    is_dropped = "حذف" in s
    if s.isdigit():
        return f"پاسخ صحیح: گزینهٔ {fa(s)}", False
    return (s if s.startswith("پاسخ") or is_dropped else f"پاسخ صحیح: {s}"), is_dropped


def render_answer_section(q: dict, figs_dir: Path) -> str:
    if q.get("richAnswerHtml"):
        return q["richAnswerHtml"]

    parts: list[str] = []
    pill_txt, is_dropped = _format_answer_pill(q)

    meta_items: list[str] = []
    if q.get("topic"):
        meta_items.append(f"مبحث: {q['topic']}")
    if q.get("source"):
        meta_items.append(f"منبع: {q['source']}")
    if q.get("difficulty"):
        meta_items.append(f"سطح: {q['difficulty']}")

    if pill_txt or meta_items:
        pill_cls = "ans-pill dropped" if is_dropped else "ans-pill"
        pill_html = f'<span class="{pill_cls}">{safe_inline(pill_txt)}</span>' if pill_txt else ""
        meta_html = (
            f'<span class="ans-meta">{safe_inline("  •  ".join(meta_items))}</span>' if meta_items else ""
        )
        parts.append(f'<div class="ans-row">{pill_html}{meta_html}</div>')

    sol = q.get("solution")
    sol_blocks = q.get("solutionBlocks") or (sol if isinstance(sol, list) else None)
    if sol_blocks:
        total_len = sum(len(str(b.get("content") or "")) for b in sol_blocks if isinstance(b, dict))
        cls = "solution-box allow-split" if (total_len > 750 or q.get("allowSplit")) else "solution-box"
        parts.append(f'<div class="{cls}">{render_blocks(sol_blocks, figs_dir, text_cls="sol-p")}</div>')
    elif isinstance(sol, str) and sol.strip():
        paras = [p.strip() for p in re.split(r"\n\s*\n", sol.strip()) if p.strip()]
        inner = "".join(f"<p>{safe_inline(p)}</p>" for p in paras)
        cls = "solution-box allow-split" if (len(sol) > 750 or q.get("allowSplit")) else "solution-box"
        parts.append(f'<div class="{cls}">{inner}</div>')

    opt_reviews = q.get("optionReviews") or []
    if opt_reviews:
        corr = q.get("correctOption")
        corr_set = set(corr) if isinstance(corr, list) else ({corr} if isinstance(corr, int) else set())
        rev_items: list[str] = []
        for idx, rev in enumerate(opt_reviews, start=1):
            if isinstance(rev, dict):
                opt_no = rev.get("option", idx)
                is_corr = bool(rev.get("correct")) or (opt_no in corr_set)
                rtxt = (rev.get("text") or "").strip()
            else:
                opt_no = idx
                is_corr = idx in corr_set
                rtxt = str(rev).strip()
            if not rtxt:
                continue
            rcls = "opt-rev correct" if is_corr else "opt-rev"
            tag = f"گزینهٔ {fa(opt_no)} (صحیح):" if is_corr else f"گزینهٔ {fa(opt_no)}:"
            rev_items.append(
                f'<div class="{rcls}"><span class="opt-rev-tag">{tag}</span>'
                f'<div class="opt-body">{safe_inline(rtxt)}</div></div>'
            )
        if rev_items:
            parts.append(f'<div class="opt-reviews">{"".join(rev_items)}</div>')

    tip = (q.get("tip") or "").strip()
    if tip:
        tip_title = (q.get("tipTitle") or "نکتهٔ کلیدی:").strip()
        parts.append(f'<div class="tip-box"><strong>{safe_inline(tip_title)}</strong> {safe_inline(tip)}</div>')

    return "".join(parts)


def resolve_context(spec: dict, mode: str) -> tuple[str, str, str, str, str]:
    stage = int(spec.get("stage", 1))
    cohort = int(spec.get("cohort", 1))
    year_sh = spec.get("year") or ((1375 + cohort) if stage == 1 else (1376 + cohort))
    stage_fa = "مرحلهٔ اول" if stage == 1 else "مرحلهٔ دوم"
    is_ak = mode == "answer_key"

    cover_title = (spec.get("coverTitle") or "المپیاد زیست‌شناسی ایران").strip()
    default_sub = f"پاسخنامهٔ تشریحی آزمون {stage_fa}" if is_ak else f"آزمون {stage_fa}"
    cover_subtitle = (spec.get("coverSubtitle") or default_sub).strip()

    default_badge = f"دورهٔ {fa(cohort)}  •  {fa(year_sh)}"
    badge_text = (spec.get("badgeText") or default_badge).strip()

    prefix = "پاسخنامهٔ تشریحی " if is_ak else ""
    default_header = f"{prefix}{stage_fa} {persian_ordinal(cohort)} المپیاد زیست‌شناسی ایران"
    running_header = (spec.get("headerText") or default_header).strip()

    pdf_title = f"{cover_subtitle} {cover_title} — دورهٔ {fa(cohort)}"
    return cover_title, cover_subtitle, badge_text, running_header, pdf_title


def build_html(spec: dict, figs_dir: Path, mode: str) -> str:
    stage = int(spec.get("stage", 1))
    duration = spec.get("durationMinutes")
    questions = spec["questions"]
    is_ak = mode == "answer_key"

    cover_title, cover_subtitle, badge_text, _, pdf_title = resolve_context(spec, mode)
    front_cover = ASSETS_DIR / (f"stage{stage}.png" if stage in (1, 2) else "stage1.png")
    back_cover = ASSETS_DIR / "back.png"
    bird_uri = data_uri(ASSETS_DIR / "mark.svg", "image/svg+xml")

    fonts_css = "".join(
        f"@font-face{{font-family:{fam};font-weight:{w};src:url({data_uri(FONTS_DIR / fn, 'font/ttf')});}}"
        for fam, w, fn in [
            ("Vazirmatn", 400, "Vazirmatn-Regular.ttf"),
            ("Vazirmatn", 700, "Vazirmatn-Bold.ttf"),
            ("Estedad", 700, "Estedad-Bold.ttf"),
            ("Estedad", 800, "Estedad-ExtraBold.ttf"),
        ]
    )

    if spec.get("metaText"):
        meta_str = str(spec["metaText"]).strip()
    else:
        meta_parts = [f"{fa(len(questions))} پرسش"]
        if duration and not is_ak:
            meta_parts.append(f"{fa(duration)} دقیقه")
        elif is_ak:
            meta_parts.append("پاسخ تشریحی کامل")
        meta_str = "  •  ".join(meta_parts)

    front_html = (
        '<div class="jacket front">'
        f'<span class="logo"><img src="{bird_uri}" alt="">کندرلب</span>'
        f"<h1>{safe_inline(cover_title)}</h1>"
        f'<div class="stage-sub">{safe_inline(cover_subtitle)}</div>'
        f'<div class="badge">{safe_inline(badge_text)}</div>'
        f'<div class="meta">{safe_inline(meta_str)}</div>'
        "</div>"
    )

    q_blocks: list[str] = []
    for q in questions:
        num = q["number"]
        shared = (q.get("sharedIntro") or "").strip()
        shared_blocks = q.get("sharedBlocks") or []
        blocks = q.get("blocks") or []
        stem = (q.get("stem") or "").strip()
        figs = q.get("figures") or []
        table = q.get("table")
        opts = q.get("options") or []
        is_rich_ak = bool(q.get("richAnswerHtml"))

        parts: list[str] = []
        if shared_blocks:
            parts.append(f'<div class="shared-intro">{render_blocks(shared_blocks, figs_dir)}</div>')
        elif shared:
            parts.append(f'<div class="shared-intro">{safe_inline(shared)}</div>')

        has_blocks = bool(blocks)
        q_cls = ""
        if is_rich_ak:
            q_cls += " ak-rich"
        elif q.get("allowSplit"):
            q_cls += " allow-split"
        if q.get("pageBreakBefore"):
            q_cls += " break-before"

        q_title = (q.get("title") or "").strip()
        q_title_html = f'<span class="q-title">{safe_inline(q_title)}</span>' if q_title else ""
        inline_pill = ""
        if is_rich_ak:
            ptxt, is_drp = _format_answer_pill(q)
            if ptxt:
                pcls = "ans-pill dropped" if is_drp else "ans-pill"
                inline_pill = f'<span class="{pcls}">{safe_inline(ptxt)}</span>'

        parts.append(f'<article class="question{q_cls}">')
        parts.append(
            f'<div class="q-head"><span class="q-num">پرسش {fa(num)}</span>{inline_pill}{q_title_html}'
            f'<span dir="ltr" style="font-family:monospace;font-size:2pt;color:#FFFFFF;user-select:none;">[Q{num}]</span></div>'
        )

        has_table_in_blocks = False
        if has_blocks:
            parts.append(render_blocks(blocks, figs_dir))
            has_table_in_blocks = any(b.get("type") == "table" and len(b.get("rows") or []) == 5 for b in blocks)
        else:
            if stem:
                parts.append(f'<div class="q-stem">{safe_inline(stem)}</div>')

            if figs:
                fig_labels = q.get("figureLabels") or []
                fig_caps = q.get("figureCaptions") or []
                fig_items = []
                for fi, fn in enumerate(figs):
                    fp = Path(fn) if Path(fn).is_absolute() else (figs_dir / fn)
                    if fp.exists():
                        flbl = ""
                        if isinstance(fig_labels, list) and fi < len(fig_labels) and fig_labels[fi]:
                            flbl = f'<div class="fig-lbl">{safe_inline(str(fig_labels[fi]))}</div>'
                        elif isinstance(fig_labels, dict) and fig_labels.get(fn):
                            flbl = f'<div class="fig-lbl">{safe_inline(str(fig_labels[fn]))}</div>'
                        fig_items.append(
                            f'<figure class="q-fig">{flbl}<img src="{data_uri(fp, img_mime(fp))}" alt=""></figure>'
                        )
                if fig_items:
                    n_figs = len(fig_items)
                    cls = f"q-figs cols-{n_figs}" if n_figs in (2, 3, 4) else "q-figs"
                    parts.append(f'<div class="{cls}">{"".join(fig_items)}</div>')
                if isinstance(fig_caps, list) and fig_caps:
                    cap_html = "".join(f'<div class="fig-cap">{safe_inline(str(c))}</div>' for c in fig_caps if str(c).strip())
                    if cap_html:
                        parts.append(f'<div class="fig-caps">{cap_html}</div>')
                elif isinstance(fig_caps, str) and fig_caps.strip():
                    parts.append(f'<div class="fig-caps"><div class="fig-cap">{safe_inline(fig_caps.strip())}</div></div>')

            if table and isinstance(table, dict):
                headers = table.get("headers") or []
                rows = table.get("rows") or []
                thead = (
                    "<thead><tr>" + "".join(f"<th>{safe_inline(str(h))}</th>" for h in headers) + "</tr></thead>"
                    if headers
                    else ""
                )
                tbody = (
                    "<tbody>"
                    + "".join("<tr>" + "".join(f"<td>{safe_inline(str(c))}</td>" for c in r) + "</tr>" for r in rows)
                    + "</tbody>"
                )
                parts.append(f'<table class="q-table">{thead}{tbody}</table>')

        table_is_options = (
            (has_table_in_blocks or (isinstance(table, dict) and len(table.get("rows") or []) == 5))
            and opts
            and all(isinstance(o, str) and ("|" in o or "؛" in o) for o in opts)
        )
        if opts and not table_is_options:
            has_fig_opt = any(isinstance(o, dict) and o.get("figure") for o in opts)
            if has_fig_opt:
                ratios = []
                for o in opts:
                    if isinstance(o, dict) and o.get("figure"):
                        fp = Path(o["figure"]) if Path(o["figure"]).is_absolute() else (figs_dir / o["figure"])
                        if fp.exists():
                            pix = fitz.Pixmap(str(fp))
                            if pix.height:
                                ratios.append(pix.width / pix.height)
                avg_ratio = (sum(ratios) / len(ratios)) if ratios else 1.2
                opt_cls = "options fig-opts" if avg_ratio >= 1.65 else "options fig-opts-3"
            else:
                lens = [len(re.sub(r"<[^>]+>", "", str(o))) for o in opts]
                max_len = max(lens) if lens else 0
                if max_len <= 14:
                    opt_cls = "options grid-5"
                elif max_len <= 56:
                    opt_cls = "options grid-2"
                else:
                    opt_cls = "options compact" if sum(lens) <= 340 else "options"
            opt_items = []
            opt_mh = q.get("optionMaxHeightPt")
            opt_img_style = f' style="max-height:{float(opt_mh):.1f}pt;"' if opt_mh else ""
            for idx, opt in enumerate(opts, start=1):
                if isinstance(opt, dict):
                    otxt = safe_inline(str(opt.get("text") or ""))
                    ofig = opt.get("figure")
                    oimg = ""
                    if ofig:
                        ofp = Path(ofig) if Path(ofig).is_absolute() else (figs_dir / ofig)
                        if ofp.exists():
                            oimg = f'<img{opt_img_style} src="{data_uri(ofp, img_mime(ofp))}" alt="">'
                    body = f'<span class="opt-text">{otxt}</span>{oimg}' if otxt else oimg
                else:
                    body = f'<span class="opt-text">{safe_inline(str(opt))}</span>'
                opt_items.append(
                    f'<div class="opt"><span class="opt-idx">{fa(idx)})</span><div class="opt-body">{body}</div></div>'
                )
            parts.append(f'<div class="{opt_cls}">{"".join(opt_items)}</div>')

        if is_ak or any(
            k in q for k in ("correctOption", "answer", "solution", "solutionBlocks", "optionReviews", "tip", "dropped", "richAnswerHtml")
        ):
            parts.append(render_answer_section(q, figs_dir))

        parts.append("</article>")
        q_blocks.append("".join(parts))

    back_url = (spec.get("backUrl") or "https://condorlab.ir/exams").strip()
    back_label = re.sub(r"^https?://", "", back_url).rstrip("/")
    back_html = f'<div class="jacket back"><a href="{html.escape(back_url, quote=True)}">{html.escape(back_label)}</a></div>'

    css = CSS_PATH.read_text(encoding="utf-8")
    cover_css = (
        f".front{{background-image:url({data_uri(front_cover, 'image/png')});}}"
        f".back{{background-image:url({data_uri(back_cover, 'image/png')});}}"
    )
    intro_html = spec.get("introHtml") or ""
    return (
        '<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        f"<title>کندرلب | {html.escape(pdf_title)}</title>"
        f"<style>{fonts_css}\n{css}\n{cover_css}</style>"
        f'</head><body>{front_html}<div class="exam-body">{intro_html}{"".join(q_blocks)}</div>{back_html}</body></html>'
    )


def stamp_chrome_pdf(spec: dict, mode: str, n_interior: int, chrome_pdf: Path, browser: str) -> None:
    _, _, _, context, _ = resolve_context(spec, mode)
    bird_uri = data_uri(ASSETS_DIR / "mark.svg", "image/svg+xml")

    fonts_css = "".join(
        f"@font-face{{font-family:{fam};font-weight:{w};src:url({data_uri(FONTS_DIR / fn, 'font/ttf')});}}"
        for fam, w, fn in [
            ("Vazirmatn", 700, "Vazirmatn-Bold.ttf"),
            ("Estedad", 800, "Estedad-ExtraBold.ttf"),
        ]
    )
    pages = []
    for pno in range(1, n_interior + 1):
        pages.append(
            f"<section><header><span>{html.escape(context)}</span>"
            f'<span class="logo"><img src="{bird_uri}" alt="">کندرلب</span></header>'
            f"<footer><b>{fa(pno)}</b></footer></section>"
        )
    overlay_html = (
        '<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><style>'
        f"{fonts_css}"
        "@page{size:A4;margin:0;}"
        "*{box-sizing:border-box;margin:0;padding:0;}"
        "body{font-family:Vazirmatn,sans-serif;background:transparent;-webkit-print-color-adjust:exact;print-color-adjust:exact;}"
        "section{width:594.96pt;height:841.5pt;padding:34pt 52pt 30pt;display:flex;flex-direction:column;justify-content:space-between;break-after:page;background:transparent;}"
        "section:last-child{break-after:auto;}"
        "header{display:flex;justify-content:space-between;align-items:center;font-size:9pt;font-weight:700;color:#515850;border-bottom:1.2pt solid #1D1A14;padding-bottom:6pt;}"
        ".logo{display:inline-flex;align-items:center;direction:rtl;gap:5pt;font-family:Estedad,Vazirmatn,sans-serif;font-weight:800;font-size:10.5pt;color:#1D1A14;}"
        ".logo img{width:22pt;height:auto;display:block;transform:translateY(-2.5pt);}"
        "footer{display:flex;justify-content:center;border-top:0.75pt solid #D8D6CB;padding-top:6pt;font-size:9pt;color:#1D1A14;}"
        "</style></head><body>"
        + "".join(pages)
        + "</body></html>"
    )
    with tempfile.TemporaryDirectory(prefix="condor-chrome-") as tmp:
        td = Path(tmp)
        hf = td / "overlay.html"
        hf.write_text(overlay_html, encoding="utf-8")
        subprocess.run(
            [
                browser,
                "--headless",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-background-networking",
                "--no-pdf-header-footer",
                f"--user-data-dir={td / 'prof'}",
                f"--print-to-pdf={chrome_pdf}",
                hf.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=90,
        )


def _print_html(browser: str, html_doc: str, out_pdf: Path, td: Path, tag: str = "raw") -> None:
    hf = td / f"{tag}.html"
    hf.write_text(html_doc, encoding="utf-8")
    subprocess.run(
        [
            browser,
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-background-networking",
            "--no-pdf-header-footer",
            f"--user-data-dir={td / ('prof_' + tag)}",
            f"--print-to-pdf={out_pdf}",
            hf.as_uri(),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )


def _auto_spread_optimize(spec: dict, raw_pdf: Path) -> bool:
    doc = fitz.open(raw_pdf)
    n_total = len(doc)
    by_num = {int(q["number"]): q for q in spec["questions"]}
    q_start_page: dict[int, int] = {}
    page_fill: dict[int, float] = {}
    for idx in range(1, n_total - 1):
        pg = doc[idx]
        pdf_p = idx + 1
        max_y = 72.0
        for b in pg.get_text("blocks"):
            if b[1] >= 68 and b[3] <= 786:
                max_y = max(max_y, b[3])
        for img in pg.get_image_info(xrefs=True):
            if img["bbox"][1] >= 68 and img["bbox"][3] <= 786:
                max_y = max(max_y, img["bbox"][3])
        page_fill[pdf_p] = (max_y - 72.0) / 711.0 * 100.0
        txt = pg.get_text("text")
        for m in re.finditer(r"\[Q(\d+)\]", txt):
            qn = int(m.group(1))
            if qn in by_num and qn not in q_start_page:
                q_start_page[qn] = pdf_p
    doc.close()

    changed = False
    nums = sorted(by_num)
    first_q_on_page: dict[int, int] = {}
    for qn in nums:
        p = q_start_page.get(qn)
        if p and p not in first_q_on_page:
            first_q_on_page[p] = qn

    for pdf_p, fill in sorted(page_fill.items()):
        nxt_q = first_q_on_page.get(pdf_p + 1)
        if not nxt_q:
            continue
        if pdf_p % 2 == 0 and fill < 70.0:
            if not by_num[nxt_q].get("allowSplit"):
                by_num[nxt_q]["allowSplit"] = True
                changed = True
                break
        elif pdf_p % 2 == 1 and fill < 64.0:
            cur_qs = [qn for qn in nums if q_start_page.get(qn) == pdf_p]
            scaled_any = False
            for qn in cur_qs + [nxt_q]:
                qobj = by_num[qn]
                for blk in qobj.get("blocks") or []:
                    if blk.get("type") == "figures":
                        cur_mh = float(blk.get("_autoMaxHeightPt") or 165.0)
                        if cur_mh > 118.0:
                            blk["_autoMaxHeightPt"] = round(max(115.0, cur_mh * 0.82), 1)
                            scaled_any = True
                if any(isinstance(o, dict) and o.get("figure") for o in (qobj.get("options") or [])):
                    cur_omh = float(qobj.get("optionMaxHeightPt") or 96.0)
                    if cur_omh > 78.0:
                        qobj["optionMaxHeightPt"] = round(max(76.0, cur_omh * 0.85), 1)
                        scaled_any = True
            if scaled_any:
                changed = True
                break

    if not changed:
        for i, qn in enumerate(nums):
            p = q_start_page.get(qn)
            if not p or p % 2 == 0:
                continue
            if by_num[qn].get("allowSplit"):
                nxt_p = q_start_page.get(nums[i + 1]) if i + 1 < len(nums) else n_total - 1
                if nxt_p and nxt_p > p:
                    by_num[qn]["pageBreakBefore"] = True
                    changed = True
                    break

    return changed


def find_browser() -> str:
    for name in ("chromium", "google-chrome", "google-chrome-stable", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    mac_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if mac_chrome.exists():
        return str(mac_chrome)
    raise SystemExit("Chromium or Google Chrome not found in PATH")


def main() -> int:
    ap = argparse.ArgumentParser(description="Condorlab Exam & Answer Key PDF Renderer (JSON or Markdown)")
    ap.add_argument("input_path", type=Path, help="Input JSON or Markdown (.md) file")
    ap.add_argument("output_pdf", type=Path, help="Output PDF path")
    ap.add_argument("--mode", choices=["exam", "answer_key"], default=None, help="Override spec mode")
    ap.add_argument("--figs-dir", type=Path, default=None, help="Directory containing figure images")
    ap.add_argument("--proofs", type=Path, default=None, help="Optional directory to render PNG proofs")
    ap.add_argument("--no-auto-spread", action="store_true", help="Disable facing-spread pagination pass")
    args = ap.parse_args()

    if args.input_path.suffix.lower() in (".md", ".markdown"):
        figs_dir = args.figs_dir or (args.input_path.parent / "figures")
        spec = parse_markdown_spec(args.input_path, figs_dir)
    else:
        spec = json.loads(args.input_path.read_text(encoding="utf-8"))
        figs_dir = args.figs_dir or (args.input_path.parent / "figs")

    mode = args.mode or spec.get("mode") or "exam"
    browser = find_browser()

    with tempfile.TemporaryDirectory(prefix="condor-exam-") as tmp:
        td = Path(tmp)
        raw_pdf = td / "raw.pdf"
        chrome_pdf = td / "chrome.pdf"

        _print_html(browser, build_html(spec, figs_dir, mode), raw_pdf, td, tag="pass1")
        if not args.no_auto_spread and not spec.get("isRichMarkdown"):
            for pass_idx in range(10):
                if _auto_spread_optimize(spec, raw_pdf):
                    _print_html(browser, build_html(spec, figs_dir, mode), raw_pdf, td, tag=f"pass{pass_idx + 2}")
                else:
                    break

        doc = fitz.open(raw_pdf)
        n_total = len(doc)
        n_interior = max(0, n_total - 2)
        if n_interior > 0:
            stamp_chrome_pdf(spec, mode, n_interior, chrome_pdf, browser)
            ov = fitz.open(chrome_pdf)
            for i in range(n_interior):
                doc[i + 1].show_pdf_page(doc[i + 1].rect, ov, i, overlay=True)
            ov.close()

        # Full-bleed 0.3% edge extension on front & back covers (0 white edge pixels)
        for idx in (0, n_total - 1):
            pg = doc[idx]
            w, h = pg.rect.width, pg.rect.height
            mat = fitz.Matrix(1.006, 0, 0, 1.006, -w * 0.003, -h * 0.003)
            for lnk in pg.get_links():
                r = lnk["from"] * mat
                doc.xref_set_key(lnk["xref"], "Rect", f"[{r.x0:.4f} {h - r.y1:.4f} {r.x1:.4f} {h - r.y0:.4f}]")
            pg.wrap_contents()
            pg.clean_contents()
            xref = pg.get_contents()[0]
            doc.update_stream(
                xref,
                (f"q 1.006 0 0 1.006 {-w * 0.003:.6f} {-h * 0.003:.6f} cm\n").encode("ascii")
                + doc.xref_stream(xref)
                + b"\nQ",
            )

        _, _, _, _, pdf_title = resolve_context(spec, mode)
        doc.set_metadata(
            {
                "title": pdf_title,
                "author": "کندرلب",
                "subject": "پاسخنامهٔ تشریحی کندرلب" if mode == "answer_key" else "دفترچهٔ آزمون رسمی کندرلب",
            }
        )
        args.output_pdf.parent.mkdir(parents=True, exist_ok=True)
        doc.save(args.output_pdf, garbage=2, deflate=True)
        doc.close()

    verified = fitz.open(args.output_pdf)
    if args.proofs:
        args.proofs.mkdir(parents=True, exist_ok=True)
        for old in args.proofs.glob("page-*.png"):
            old.unlink()
        for i, pg in enumerate(verified):
            pg.get_pixmap(dpi=140).save(args.proofs / f"page-{i + 1:02d}.png")
    print(
        json.dumps(
            {
                "pdf": str(args.output_pdf),
                "mode": mode,
                "pages": len(verified),
                "questions": len(spec["questions"]),
                "size_kb": round(args.output_pdf.stat().st_size / 1024, 1),
            },
            ensure_ascii=False,
        )
    )
    verified.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
