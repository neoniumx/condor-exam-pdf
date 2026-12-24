# Condorlab Official Exam Re-Typeset Standard (Pilot-Verified on Stage 1 Cohort 29)

All Stage 1 IrBO re-typeset booklets inherit these permanent rules via `exam.css`, `render_exam.py`, and `grok_pipeline.py`:

## Scope
- **Stage 1 only** (per team decision: Stage 2 booklets are excluded from this re-typeset pipeline).
- **Word-for-word preservation**: zero paraphrasing, zero dropped words, exact titles, exact scientific names (`<i>`), `<b>`, `<sub>`/`<sup>`, and exact figure/table captions.

## Visual & Editorial Design (`exam.css` + `render_exam.py`)
- **Covers**: Full-bleed pixel-art Stage 1 front cover (`stage1.png`) and back cover (`back.png`) with `0.3%` bleed (0 white edge pixels).
- **Running header**: Condor bird on the right of «کندرلب» (`direction: rtl`), official ordinal phrasing **without year** (`مرحلهٔ اول بیست و نهمین المپیاد زیست‌شناسی ایران`, generated automatically via `persian_ordinal(cohort)`).
- **Running footer**: Centered Persian page number only.
- **Question headings**: Large, high-hierarchy `Estedad ExtraBold` (`11.2pt` yellow `پرسش X` pill + `12.2pt` green title) with generous **`13.5pt`** vertical gap before the question text.
- **No divider lines** between questions (`border-bottom: none`).
- **Frameless images**: Zero borders, zero padding boxes around figures or option graphs.
- **Modern editorial tables**: Rounded container (`6pt`), soft sage header (`#EDF3F1`) with green `Estedad` headings, subtle zebra rows (`#FAFBF9`), hairline horizontal dividers, no heavy vertical grid lines; 5-row option tables always include the green Persian index column (`۱`..`۵`).
- **Ordered content blocks (`blocks` / `sharedBlocks`)**: Exact original linear order (`text` → `figures` + caption → `text` → next `figures` + caption → `table` → prompt → `options`). Shared context boxes (`.shared-intro`) never split across pages (`break-inside: avoid`) and shared figures are never duplicated inside child questions.
- **Smart option layout**: Auto 5-col / 2-col / 1-col for text options; auto 3-col / 2-col by aspect ratio for figure options; aligned tabular Persian option numbers (`۱)`..`۵)`).

## Pagination & Booklet Spread Rules (`exam.css` + `grok_pipeline.py`)
1. **Keep every question intact on ONE page** (`.question { break-inside: avoid; }`). Bottom whitespace on a page is completely acceptable; never split a normal question across pages.
2. **Facing-spread rule for >1-page questions**: Because **PDF page 1 is the cover**, physical facing spreads are `(PDF 2, 3)`, `(PDF 4, 5)`, `(PDF 6, 7)`, ..., `(2k, 2k+1)`. Only a question that physically exceeds 1 full A4 page gets `allowSplit: true`, and it MUST start on an **even PDF page** (`2k`, e.g. PDF 4 or PDF 16) so its stem + figures sit on the even PDF page and its prompt + options face it on the next **odd PDF page** (`2k+1`, e.g. PDF 5 or PDF 17). Splitting across **odd PDF → even PDF** (e.g. `5 → 6` or `17 → 18`, requiring a page turn) is strictly forbidden.
3. **Vision audit pass**: Every exam runs through `render_exam.py` → per-page spread/fill telemetry → vision layout audit (`layout_patch.json`) → final re-render.
