# 09 — Reversible Punctuation Overlay, Sub-Segment Splits & 4-Mode DOM Projection

- **Category**: Non-Destructive Editorial Layer & Bidirectional Sefer UI
- **Key Files**: [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json), [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py), [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py), [app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js), [index.html](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/index.html), [styles.css](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/styles.css)
- **Primary Commits**: `075641b`, `5072ae1`, `92fcd94`, `72a4388`

---

## Summary

The Piotrków 1927–1934 first printing uses continuous comma-spliced 2,000-character paragraphs without periods, question marks, or quotation marks—making long reading difficult—yet mutating `source_raw` or `source_nikud` directly would break diplomatic fidelity and invalidate `8,533` stored character-offset annotations (`2,796` citations + `5,737` *rashei tevos*). We engineered a **reversible `segments[].editorial` overlay** storing `7,327` character-indexed punctuation edits and `955` lockstep `sub_segments[]` splits (`228` long segments paired 1:1 with `biur_he`), rendered dynamically by an atomic boundary-sweep DOM builder (`renderAnnotatedMakorHtml`) across all `4` `Nikud x Punctuation` modes, alongside full-phrase nested `.cit-phrase` underlines and explicit `149`-element `dir="ltr"`/`dir="rtl"` bilingual localization.

---

## Details

### The Problem & Real-World Failure Example

1. **Destructive Editing vs. Diplomatic Preservation**: Editing punctuation directly inside `source_raw` or `source_nikud` would violate the corpus's strict Piotrków consonantal invariant (`strip_nikud(source_nikud) == strip_nikud(source_raw)`), shift every downstream `[char_start, char_end]` citation and acronym offset, and prevent scholars from viewing the original unpunctuated print typography.
2. **Broken/Crossed HTML Tags on Overlapping Spans**: A single phrase in `chanukah-5671-01` seg 4 (`[5:150]` *Sha'ar HaPesukim 8-9*) contains an inner verbatim verse (`[21:48]` `עת אשר שלט האדם באדם לרע לו`, `Ecclesiastes 8:9`), a *rashei tevos* abbreviation (`האר"י ז"ל`), `source_nikud` vowel codepoints (shifting string indices relative to `source_raw`), AND typographic quotation marks (`”...“` / `’...‘`). Naive string insertion crosses `<span class="cit-phrase">` and `<span class="rt-abbr">` tags or places closing quotation marks *after* footnote superscripts `[2]`.
3. **BiDi Quote Inversion & Untranslated External Labels in English UI**: Inside an RTL page when switched to English (`עב | EN`), punctuation and quotes in `formatRefUi()` or dynamic modals (e.g. `Chasidus — Avnei Nezer: "..."`) inverted around adjacent Hebrew characters unless wrapped with explicit `dir="ltr"` / `dir="rtl"` and `<bdi>` boundaries; meanwhile, new `External:` Hebrew print labels lacked English keys.

### Root Cause

- Punctuation modernization, paragraph splitting, *nikud*, *rashei tevos*, outer/inner citations, and UI localization all project onto the **same** immutable `source_raw` coordinate system and therefore require an orthogonal offset-preserving architecture.

### The Clever Fix

1. **Reversible `segments[].editorial` Overlay ([maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json), `build_editorial_for_segment()` in [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py))**:
   - `punct_edits[]`: Stores `{raw_pos, replace_len, text}` edits strictly outside `rt_spans` and strictly free of Hebrew letters/nikud (`^[\u05D0-\u05EA\u0591-\u05C7"']`), replacing trailing Piotrkow commas with `.`/`?`/`:` (`replace_len > 0`) or inserting typographic double/single quotes (`”...“` outer, `’...‘` nested) after stripping cue introducers (`_strip_intro_for_quote`).
   - `sub_segments[]`: Splits segments `>= 150` words into `2+` lockstep `raw_start..raw_end` slices paired 1:1 with `biur_he` sentences (`b_sents`), **automatically snapping** split points out of citation interiors and guaranteeing terminal `.` or `?` at every split boundary (`955` sub-segments across `228` segments, leaving all `539` body segments `100%` reconstructible when concatenated).
   - Live UI toggle (`#btn-toggle-punct`, `פיסוק` / `Punctuation`, `state.showPunct = true` by default) flips cleanly between full editorial punctuation + sub-segment paragraphs and raw unpunctuated Piotrków layout on demand.
2. **5-Layer Atomic Boundary Sweep (`renderAnnotatedMakorHtml` in [app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js))**:
   - Builds `rawToPointedStart[0..raw.length]` mapping every `source_raw` index to `source_nikud` (or identity when `!state.showNikud`).
   - Collects all interval boundaries across citations (`normCits`), non-overlapping *rashei tevos* (`rtSpans`), punctuation replacements (`replaceAtStart`), and insertions split into `closeInsertsMap` (closing quotes emitted *before* footnote superscripts) vs. `afterSupInsertsMap` (opening quotes / trailing punctuation emitted *after* superscripts).
   - Iterates sorted atomic slices `[bStart, bEnd]`, emitting `<span class="rt-abbr">` inside `<span class="cit-phrase">` (bound to innermost primary citation plus `data-cit-ids` listing all overlapping citation IDs and multi-line tooltips)—making tag crossing mathematically impossible across nested citations and all `4` `Nikud x Punctuation` modes.
3. **BiDi Containment & Complete `External:` Coverage ([app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js), [styles.css](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/styles.css))**:
   - Every English UI string, button, badge, modal, and dynamic card binds `dir="${uiDir()}"` (`149` bindings across `141` `UI_STRINGS` keys) while isolating embedded Hebrew spans in `<bdi dir="rtl">`.
   - `EXTERNAL_REF_LABELS_EN` provides clean English titles for all `124` non-Sefaria/external labels (`0` missing across all `117` unique `External:` keys in `data/`).

### Key Scripts, Functions & Data Artifacts

- [schema/maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json) — Draft 2020-12 definition of `segments[].editorial` (`punct_edits[]` & `sub_segments[]`).
- [scripts/merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py) — `_strip_intro_for_quote()`, `build_editorial_for_segment()`, and monotonic citation `_num` ordering.
- [web/app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js) — `renderAnnotatedMakorHtml()`, `renderSubBiurHtml()`, `renderSeferSheet()`, `applyStaticUiLanguage()`, `UI_STRINGS`, and `EXTERNAL_REF_LABELS_EN`.

### Verification & Regression Gates

- `verify_cit_underline.py` simulates `renderAnnotatedMakorHtml()` across all `96` shards, `635` segments, all `4` `Nikud x Punctuation` combinations (`2,540` renders), and `2,796` citations, verifying balanced HTML nesting and `100%` exact underlying consonant reconstruction.
- `verify_ltr_i18n.py` audits `141` `UI_STRINGS` keys, `149` `dir` bindings in `app.js`, and every `External:` label across `96` shards (`ALL UI TRANSLATION & DIR=LTR CHECKS PASSED!`).
