---
name: condor-exam-pdf
description: "Build publication-grade Persian RTL Condorlab exam booklets (دفترچهٔ آزمون) and descriptive answer keys (پاسخنامهٔ تشریحی) as A4 PDFs with Vazirmatn/Estedad typography, frameless figures, editorial tables, full-bleed pixel-art covers, vector running headers, and automatic booklet facing-spread pagination."
---

# Condorlab Exam & Descriptive Answer Key PDF Skill

Use this skill to render Persian Biology Olympiad (IrBO) or Condorlab mock **descriptive answer keys (پاسخنامهٔ تشریحی)** and **exam booklets (دفترچهٔ آزمون)** into print-ready A4 PDFs.

## Quick Start

Accepts **either** rich Markdown answer keys (`solutions.md` + `figures/` with LaTeX `$...$` / `$$...$$` math, PNG/SVG diagrams, `### بررسی گزینه‌ها`, `### نتیجه‌گیری`, `### از مقاله`, and Campbell/tip footers) **or** structured JSON (`exam` / `answer_key`).

Render with `uv run` (PEP-723 script auto-installs `pymupdf` and `latex2mathml`; requires `chromium` or `google-chrome` on PATH or macOS `/Applications/Google Chrome.app`):

```bash
# Direct Markdown descriptive answer key (پاسخنامهٔ تشریحی از مارک‌داون)
uv run scripts/render_exam.py solutions.md /tmp/answer-key.pdf \
  --proofs /tmp/proofs

# Structured JSON descriptive answer key (پاسخنامهٔ تشریحی از JSON)
uv run scripts/render_exam.py examples/answer_key_sample.json /tmp/answer-key.pdf \
  --mode answer_key \
  --figs-dir /path/to/figs \
  --proofs /tmp/proofs

# Exam booklet (دفترچهٔ آزمون)
uv run scripts/render_exam.py exam.json /tmp/exam.pdf \
  --mode exam \
  --figs-dir /path/to/figs \
  --proofs /tmp/proofs
```

3. Always inspect rendered PNGs in `--proofs` to verify zero clipped figures, clean facing spreads, and readable typography.

## JSON Schema (`answer_key` and `exam`)

```json
{
  "mode": "answer_key",
  "stage": 1,
  "cohort": 29,
  "year": 1404,
  "questions": [
    {
      "number": 1,
      "title": "عنوان پرسش (اختیاری)",
      "sharedBlocks": [
        {"type": "text", "content": "متن مشترک قبل از اولین پرسش گروه"},
        {"type": "figures", "items": [{"file": "fig1.png", "label": ""}], "caption": "توضیح شکل"}
      ],
      "blocks": [
        {"type": "text", "content": "صورت پرسش قبل از شکل یا جدول..."},
        {"type": "figures", "items": [{"file": "fig2.png", "label": "الف)"}], "caption": "شکل ۱ — ..."},
        {"type": "table", "caption": "جدول ۱", "headers": ["", "ستون ۱", "ستون ۲"], "rows": [["۱", "...", "..."]]},
        {"type": "text", "content": "ادامهٔ صورت پرسش..."}
      ],
      "options": ["گزینهٔ اول", "گزینهٔ دوم", "گزینهٔ سوم", "گزینهٔ چهارم", "گزینهٔ پنجم"],
      "correctOption": 3,
      "topic": "زیست‌شناسی سلولی و مولکولی",
      "source": "کمپبل، فصل ۱۷",
      "difficulty": "متوسط",
      "solution": "پاراگراف اول تحلیل تشریحی...\n\nپاراگراف دوم جمع‌بندی و نتیجه‌گیری.",
      "optionReviews": [
        {"option": 1, "correct": false, "text": "رد گزینهٔ ۱ با استدلال دقیق..."},
        {"option": 3, "correct": true, "text": "دلیل درستی گزینهٔ ۳..."}
      ],
      "tip": "نکتهٔ کلیدی یا تلهٔ رایج آزمون..."
    }
  ]
}
```

### Answer Key Fields (all optional per question)
- `correctOption` (or `answer`):
  - Single answer: `3` → renders green badge `پاسخ صحیح: گزینهٔ ۳`
  - Multi-answer: `[2, 4]` → renders green badge `پاسخ‌های صحیح: گزینه‌های ۲ و ۴`
  - Custom string: `"ص، غ، ص، غ"` → renders `پاسخ صحیح: ص، غ، ص، غ`
- `dropped`: `true` → renders crimson badge `سوال حذف‌شده`
- `topic`, `source`, `difficulty`: rendered inline beside the answer badge (`.ans-meta`)
- `solution`: plain string (paragraphs separated by blank lines `\n\n`, inline `<i>`, `<b>`, `<sub>`, `<sup>` allowed) **or** a list of ordered `blocks` (`text` / `figures` / `table`) when a solution includes explanatory diagrams or summary tables!
- `optionReviews`: list of `{"option": 1, "correct": false, "text": "..."}` — highlights the correct option in sage tint with green border.
- `tip` (optional `tipTitle`, defaults to `نکتهٔ کلیدی:`): warm amber callout box.

### Optional Top-Level Overrides
- `coverTitle` (default: `المپیاد زیست‌شناسی ایران`)
- `coverSubtitle` (default: `پاسخنامهٔ تشریحی آزمون مرحلهٔ اول/دوم` or `آزمون مرحلهٔ اول/دوم`)
- `badgeText` (default: `دورهٔ ۲۹  •  ۱۴۰۴`)
- `metaText` (default: `۳۵ پرسش  •  پاسخ تشریحی کامل`)
- `headerText` (default: `پاسخنامهٔ تشریحی مرحلهٔ اول بیست و نهمین المپیاد زیست‌شناسی ایران`)
- `backUrl` (default: `https://condorlab.ir/exams`)

## Permanent Editorial Rules (Enforced Automatically)
See `references/style.md` for full details:
1. **Booklet Facing-Spread Pagination**: PDF page 1 is the front cover, so facing spreads are `(2, 3)`, `(4, 5)`, `(6, 7)`... The built-in `_auto_spread_optimize()` pass automatically allows clean `EVEN → ODD` facing splits to fill sparse even pages while preventing `ODD → EVEN` page-turn splits.
2. **Frameless Figures**: Never add borders/frames around diagrams. Always preserve original reading order via `blocks`.
3. **Typography & Tone**: `Vazirmatn` body + `Estedad` headings, official Persian ordinal headers without year, scientific names in `<i>...</i>`, Stage 2 true/false statements strictly `صحیح / غلط` (`ص / غ`) — never `درست`.
4. **Full-Bleed Covers**: 0.3% edge extension on front & back covers guarantees 0 white border pixels.
