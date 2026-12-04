# 09 — Reversible Punctuation Overlay, Sub-Segment Splits & 4-Mode DOM Projection

- **Category**: Non-Destructive Editorial Layer & Bidirectional Sefer UI
- **Key Files**: [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json), [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py), [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py), [app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js), [index.html](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/index.html), [styles.css](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/styles.css)
- **Primary Commits**: `075641b`, `5072ae1`, `92fcd94`, `72a4388`

---

## Summary

The Piotrków 1927–1934 first printing uses continuous comma-spliced 2,000-character paragraphs without periods, question marks, or quotation marks—making long reading difficult—yet mutating `source_raw` or `source_nikud` directly would break diplomatic fidelity and invalidate stored character-offset annotations (`2,796` citations + `5,737` *rashei tevos* + `477` non-obvious surgical term glosses after [19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md](./19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md), trimmed from an initial `658`). We engineered a **reversible `segments[].editorial` overlay** storing `7,327` character-indexed punctuation edits and `955` `sub_segments[]` paragraph splits (`228` long segments paired with marginal `step_he` guideposts), rendered dynamically by a 6-layer atomic boundary-sweep DOM builder (`renderAnnotatedMakorHtml`) across all `4` `Nikud x Punctuation` modes alongside full-phrase `.cit-phrase` underlines, `.rt-abbr` gold dotted underlines, `.term-gloss` emerald dotted underlines (`477` glosses across `332` segments in `159` maamarim), a unified `#rt-popover` tooltip/pinning subsystem, and bilingual localization (`193` `UI_STRINGS` keys and `124` `EXTERNAL_REF_LABELS_EN` translations).

---

## Details

### The Problem & Real-World Failure Example

1. **Destructive Editing vs. Diplomatic Preservation**: Editing punctuation directly inside `source_raw` or `source_nikud` would violate the corpus's strict Piotrków consonantal invariant (`strip_nikud(source_nikud) == strip_nikud(source_raw)`), shift every downstream `[char_start, char_end]` citation, acronym, and term-gloss offset, and prevent scholars from viewing the original unpunctuated print typography.
2. **Broken/Crossed HTML Tags on Overlapping Spans**: A single phrase in `chanukah-5671-01` seg 4 (`[5:150]` *Sha'ar HaPesukim 8-9*) contains an inner verbatim verse (`[21:48]` `עת אשר שלט האדם באדם לרע לו`, `Ecclesiastes 8:9`), a *rashei tevos* abbreviation (`האר"י ז"ל`), `source_nikud` vowel codepoints (shifting string indices relative to `source_raw`), AND typographic quotation marks (`”...“` / `’...‘`). Across the `159`-discourse corpus, `658` surgical term glosses (`segments[].glosses_he`) also overlap `351` citations (`72` exact, `276` inside citations, `3` containing citations), `58` abbreviations (`19` exact, `35` containing abbreviations, `2` inside abbreviations, `2` partial), `29` triple `citation + gloss + abbreviation` intersections, and `10` punctuation edits inside `7` glosses. Naive string insertion crosses `<a>`/`<span>` tags, places closing quotation marks *after* footnote superscripts `[2]`, paints double dotted underlines, or pops up colliding CSS `::after`, `#rt-popover`, and outer `<a class="cit-phrase" title="...">` browser tooltips.
3. **BiDi Quote Inversion & Untranslated External Labels in English UI**: Inside an RTL page when switched to English (`עב | EN`), punctuation and quotes in `formatRefUi()` or dynamic modals (e.g. `Chasidus — Avnei Nezer: "..."`) inverted around adjacent Hebrew characters unless wrapped with explicit `dir="ltr"` / `dir="rtl"` and `<bdi>` boundaries; meanwhile, new `External:` Hebrew print labels lacked English keys.

### Root Cause

- Punctuation modernization, paragraph splitting, *nikud*, *rashei tevos*, surgical term glosses, outer/inner citations, and UI localization all project onto the **same** immutable `source_raw` coordinate system and therefore require an orthogonal offset-preserving architecture with unified nesting and popover coordination.

### The Clever Fix

1. **Reversible `segments[].editorial` Overlay ([maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json), `build_editorial_for_segment()` in [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py))**:
   - `punct_edits[]`: Stores `{raw_pos, replace_len, text}` edits strictly outside `rt_spans` and strictly free of Hebrew letters/nikud (`^[\u05D0-\u05EA\u0591-\u05C7"']`), replacing trailing Piotrkow commas with `.`/`?`/`:` (`replace_len > 0`) or inserting typographic double/single quotes (`”...“` outer, `’...‘` nested) after stripping cue introducers (`_strip_intro_for_quote`).
   - `sub_segments[]`: Splits segments `>= 150` words into `2+` `raw_start..raw_end` slices paired with per-paragraph marginal `step_he` summaries, **automatically snapping** split points out of citation interiors and guaranteeing terminal `.` or `?` at every split boundary (`955` sub-segments across `228` segments, leaving all segments `100%` reconstructible when concatenated).
   - Live UI toggle (`#btn-toggle-punct`, `פיסוק` / `Punctuation`, `state.showPunct = true` by default) flips cleanly between full editorial punctuation + sub-segment paragraphs and raw unpunctuated Piotrków layout on demand.
2. **6-Layer Atomic Boundary Sweep & Unified Inline Popover ([app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js), [styles.css](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/styles.css))**:
   - Builds `rawToPointedStart[0..raw.length]` mapping every `source_raw` index to `source_nikud` (or identity when `!state.showNikud`).
   - Collects all interval boundaries across citations (`normCits`), non-overlapping *rashei tevos* (`rtSpans`), non-overlapping term glosses (`glossSpans`), punctuation replacements (`replaceAtStart`), and insertions split into `closeInsertsMap` (closing quotes emitted *before* footnote superscripts) vs. `afterSupInsertsMap` (opening quotes / trailing punctuation emitted *after* superscripts).
   - Iterates sorted atomic slices `[bStart, bEnd]`, nesting `<span class="rt-abbr">` inside `<span class="term-gloss">` inside `<a class="cit-phrase">` (bound to innermost primary citation plus `data-cit-ids` listing all overlapping citation IDs and multi-line tooltips)—making tag crossing mathematically impossible across nested citations, abbreviations, term glosses, and all `4` `Nikud x Punctuation` modes.
   - Prevents double-dotted underlines on the `58` overlapping abbreviation–gloss slices by tagging `.term-gloss.term-gloss-has-rt` (`text-decoration: none` so `.rt-abbr` paints a clean gold dotted underline), suppresses colliding native outer-anchor tooltips with `title=""` on `.rt-abbr` and `.term-gloss`, and guarantees exactly one `tabindex="0"` keyboard stop per `.rt-abbr` and at least one reachable `tabindex="0"` stop per `.term-gloss`.
   - Replaces legacy CSS `.rt-abbr:hover::after` tooltips with a single delegated, viewport-clamped `#rt-popover` (`showInlinePopover` / `hideRtPopover`) supporting mouse/pen hover, click/tap pinning, `:focus-visible` + `Enter`/`Space` keyboard activation, combined two-row `Abbr + Term Gloss` rendering when both overlap, `getClientRects()` line-level anchoring on wrapped multi-line phrases, inverted-theme contrast tokens (`--popover-accent-gloss`, `--popover-accent-rt`), and bidirectional hover/click/scroll-pulse synchronization with the segment's bottom `.seg-glosses-strip` chips via shared `data-gloss-id` attributes.
3. **BiDi Containment & Complete `External:` Coverage ([app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js), [styles.css](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/styles.css))**:
   - Every English UI string, button, badge, modal, and dynamic card binds `dir="${uiDir()}"` across `193` `UI_STRINGS` keys while isolating embedded Hebrew spans in `<bdi dir="rtl">`.
   - `EXTERNAL_REF_LABELS_EN` provides clean English titles for all `124` non-Sefaria/external labels across `data/`.
4. **Hebrew-Always Source Names & ToC Year Names in English UI ([app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js))**:
   - `formatRefUi()` and `seferTitleUi()` always return the Hebrew source name/reference (`display_ref_he` / `sefer_he`, e.g. `בראשית ב׳:א׳`, `בראשית רבה`, `שפת אמת`) even when `uiLang === "en"`, never translating or transliterating source names (`Genesis`, `Bereshit`, etc.), with `dir="rtl"` on source-reference spans (`.heara-ref`, `.iyun-card` headers, `.occ-chip`, `#sources-content h3`).
   - `UI_STRINGS.en.tocYearPrefix` and `formatOccasionUi()` in Table of Contents cards (`renderMaamarLinkHtml`) always render the Hebrew year name (e.g. `Year תרע"א`) rather than numeric `5671`.

### Key Scripts, Functions & Data Artifacts

- [schema/maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json) — Draft 2020-12 definition of `segments[].editorial` (`punct_edits[]` & `sub_segments[]`), `step_he`, and `glosses_he[]`.
- [scripts/merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py) — `_strip_intro_for_quote()`, `build_editorial_for_segment()`, and monotonic citation `_num` ordering.
- [web/app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js) — `renderAnnotatedMakorHtml()`, `renderSegGlossesHtml()`, `showInlinePopover()`, `hideRtPopover()`, `renderSeferSheet()`, `applyStaticUiLanguage()`, `UI_STRINGS`, and `EXTERNAL_REF_LABELS_EN`.

### Verification & Regression Gates

- `verify_term_gloss_ui.py` simulates `renderAnnotatedMakorHtml()` across all `159` shards, `635` segments, all `4` `Nikud x Punctuation` combinations (`2,540` renders), `2,796` citations, `5,737` *rashei tevos*, and inline term glosses (initially `658` glosses with `58` RT intersections; subsequently tightened to `477` non-obvious glosses with `1` legitimate overlapping gematria gloss in [Note 19](./19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md)), verifying balanced HTML nesting, zero nested `<a>` tags, zero orphan leading *nikud*, `100%` keyboard `tabindex="0"` reachability, `100%` `.term-gloss-has-rt` coverage, `100%` exact underlying consonant reconstruction, balanced JS/CSS lexical syntax, and identical `193`-key `he`/`en` `UI_STRINGS` parity.
- `python scripts/validate_data.py` (`ALL CHECKS PASSED!`) and `python scripts/verify_docs.py` (`DOCS CHECK PASSED!`).
