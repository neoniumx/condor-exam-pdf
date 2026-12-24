# condor-exam-pdf

Official **Condorlab** skill for generating publication-grade Persian RTL **Descriptive Answer Keys (پاسخنامهٔ تشریحی)** and **Exam Booklets (دفترچهٔ آزمون)** as A4 PDFs.

## Install

```bash
bunx skills add neoniumx/condor-exam-pdf
```

## Features

- **Dual Mode (`answer_key` & `exam`)**: Full support for descriptive solutions (`.ans-pill`, multi-answer & dropped-question badges, `.solution-box` with inline figures/tables, `.opt-reviews` per-option breakdown, `.tip-box` Campbell takeaways) as well as verbatim exam booklets.
- **Condorlab Brand System**: Bundled `Vazirmatn` + `Estedad` OFL fonts, full-bleed pixel-art Stage 1/2 & back covers (0 white edge pixels), and vector RTL running headers with the Condor mark.
- **Automatic Facing-Spread Pagination**: Respects physical booklet spreads `(2,3)`, `(4,5)`, `(6,7)` — eliminates half-empty even pages while never splitting a question across a page turn (`ODD → EVEN`).
- **Editorial Tables & Frameless Figures**: Rounded sage headers, zebra striping, automatic `۱..۵` option-table detection, and zero-border diagram rendering.

## Usage

```bash
uv run scripts/render_exam.py examples/answer_key_sample.json output.pdf --mode answer_key --proofs ./proofs
```

Requires `uv` and headless `chromium` / `google-chrome`.
