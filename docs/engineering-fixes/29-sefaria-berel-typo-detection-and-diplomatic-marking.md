# 29 — Multi-Channel Rabbinic Typo Detection (BEREL 3.0 + Live Sefaria Diff) & Diplomatic Marking

## Summary

- **Objective**: Detect genuine Piotrków print and OCR consonantal typos across all `159` discourses (`635` segments) of *Shem MiShmuel* (*Parshas Vayeshev* and *Chanukah*, `76,231` vocalizable words) without mutating the diplomatic `source_raw` base text, surface verified corrections (`צ״ל`) unobtrusively in the Web UI, and repair nikud-only homograph mispointings (`מְכַוֵּן` -> `מָכוֹן`, `שֶׁמִּן` -> `שֶׁמֶן`) encountered alongside print errors.
- **Core Pipeline**: [detect_typos.py](../../scripts/detect_typos.py) combines four complementary channels—`Sefaria/BEREL_3.0-hebrew-error-detector` token classification (`677` raw hits), live Sefaria API jagged-text diffs (`1` upstream correction in `chanukah-5681-01:6`), 68-volume *Shem MiShmuel* + `715K`-segment SQLite hapax/OCR/split-word analysis (`158` hits), and verified citation-anchor / bibliographic cue diffs (`86` hits)—totaling `840` candidates across the corpus.
- **Canary-Gated Outcomes**: Two-stage subagent verification (`31` Stage 1 `flash` triage batches -> `640` false positives, `140` real typo candidates, `60` nikud-only homographs; `8` Stage 2 `inherit` stateless `typo-blind-mashgiach` batches across `141` real candidates incl. supplementary `עירוכין` + `18` clean-word Canary decoys) achieved `0/18` (`0.00%`) Canary false-accepts, rejected `3` non-typos (`ודחיק`, `בנצחית`, `נביאתן`), and verified `138` print/OCR typos across `91` shards (`101` `ocr_letter_swap`, `25` `missing_or_extra_letter`, `8` `wrong_word_print`, `3` `citation_ref_typo`, `1` `joined_or_split_word`) alongside `63` contextual `source_nikud` homograph fixes (`135/138` lexical suggestions vocalized; `3` unpointed gematria/acronym items).
- **Diplomatic UI & Validation**: Adds optional `segments[].typos[]` (`TextTypoNote`) to [maamar.schema.json](../../schema/maamar.schema.json), terracotta wavy `.text-typo` underlines in [web/styles.css](../../web/styles.css) and [web/app.js](../../web/app.js) integrated into the unified hover/tap/keyboard `#rt-popover` (merging nested `.term-gloss` and `.rt-abbr` entries cleanly, even inside `<a>` citation links) plus an opt-in Display Preferences (`⚙`) toggle (`sm_inline_typos`, off by default, pre-paint restored in [index.html](../../index.html)) for traditional inline `[צ״ל ...]` brackets synced with both the `Nikud` and `Quiet Markup` modes.

---

## Details

### 1. Problem Examples & Root Causes

1. **Print / OCR Consonantal Corruptions**:
   - `chanukah-5675-02` seg 3: `מכון משכן חוצונים וכחות רעות` — Piotrków print/OCR swap of vav for yod (`חוצונים` -> `חיצונים`), paired with two context-sensitive nikud homograph errors in the same segment (`מְכַוֵּן` instead of `מָכוֹן`, and `שֶׁמִּן` instead of `שֶׁמֶן`).
   - `vayeshev-5672-01` seg 2: `ובסוף ה' מלאכים` citing *Mishneh Torah, Kings and Wars 12:4* (`מלאכים` -> `מלכים`).
   - `chanukah-5672-08` seg 2: `כבש"ס עירוכין` citing *Eruvin 75b* (`עירוכין` -> `עירובין`; missed by plain frequency filtering because Sefaria itself contains `54` OCR occurrences of `עירוכין`, motivating an explicit Eruvin cue rule in Channel D).
   - `chanukah-5681-01` seg 6: `התעוררת` vs. `התעוררות`, where Sefaria's live crowd-corrected text already repaired an extra/missing vav absent from our older static export.
   - `vayeshev-5675-03` seg 2: `דיעקאע"ה` (`missing_or_extra_letter` + merged word -> `דיעקב אע"ה`); `vayeshev-5677-02` seg 2: `תלעומות` -> `תעלומות`; `chanukah-5674-05` seg 2: `מים איים` -> `חיים`; `chanukah-5679-08` seg 3: `ובייתום` -> `ובייתוס`.
2. **Homograph Mispointings (`nikud_only`)**:
   - Alongside true consonantal typos, Rabbinic morphological homographs such as `מְכַוֵּן`/`מָכוֹן`, `שֶׁמִּן`/`שֶׁמֶן`, `הִשְׁפַּעְתָּ`/`הַשְׁפָּעַת` (`chanukah-5672-02:2`), `זְהָבִי`/`זַהָבִי` (`vayeshev-5676-01:3`), `נֶפַח`/`נַפָּח`, `הִתְעוֹרְרוּ`/`הִתְעוֹרְרוֹ` (`vayeshev-5681-01:4`), `שִׁיפַת`/`שֶׁיֶּפֶת` (`chanukah-5679-08:2`), and `וּמִיָּדָן`/`וּמֵידַן` (`vayeshev-5681-01:12`) surfaced in candidate inspection and were repaired directly in `source_nikud` and `local_db/nikud_contextual_overrides.json`.

### 2. Four-Channel Detection Architecture (`scripts/detect_typos.py`)

To avoid single-detector blind spots while keeping unit tests offline-safe:

- **Channel A — `Sefaria/BEREL_3.0-hebrew-error-detector`**: Lazily imports `torch` and `transformers` (`AutoTokenizer`, `AutoModelForTokenClassification`) so stdlib `.venv` environments run offline tests cleanly without ML dependencies. Scores each segment via overlapping sliding windows (`<= 480` subword tokens, stride `240`), max-pooling subword `LABEL_1` ("error") probabilities per surface word token (`BEREL` probability >= `0.78`, relaxed to `>= 0.45` when reinforced by hapax/OCR evidence), and proposes 1-edit / split-word / transposition / biblical-corpus neighbors.
- **Channel B — Live Sefaria API Text Diff**: Fetches `https://www.sefaria.org/api/v3/texts/Shem MiShmuel, Vayeshev` (`15` chapters) and `Chanukah` (`81` chapters) into `--run-dir/sefaria_live/`, aligns tokenized `source_raw` via `difflib.SequenceMatcher`, and flags consonantal divergences while ignoring orthography/punctuation formatting differences.
- **Channel C — 68-Volume *Shem MiShmuel* & `715K`-Segment SQLite Hapax / OCR Sieve**: Compares word frequencies across all `68` *Shem MiShmuel* volumes plus all `715,953` clean SQLite segments, guarding against false flags on valid Aramaic or Chassidic terms with common classical attestation (`meya`, `avira`, Rabbinic apocopated geresh abbreviations like `'הי`, `'בחי`), while detecting known print/OCR confusions (`י/ו`, `ח/ת`, `ב/כ`, `ם/ס`, `ד/ר`, `ג/נ`) and glued/split tokens.
- **Channel D — Verified Citation Anchor & Bibliographic Cue Diff**: Compares words inside `citations[].source_anchor` and `extra_anchors` against verified `canonical_excerpt_he` tokens (`1`-edit mismatches) plus explicit bibliographic cue guards (`ה' מלאכים` on `Kings and Wars` / `Melachim` refs; `עירוכין` on `Eruvin` refs).

### 3. Two-Stage Verification, Canary Gate & Persistence

1. **Stage 1 Triage (`typo-triage`, `Model: "flash"`)**: Grouped `840` candidates into `31` token-packed batches (`<= 36.8 KB` each, strictly `< 46,080` bytes), separating true print typos (`140`), valid Aramaic / Chassidic / ktiv-chaser false positives (`640`), and consonantly valid nikud-only homograph repairs (`60`, exported to `--run-dir/nikud_fixes_proposed.json`).
2. **Stage 2 Blind Mashgiach (`typo-blind-mashgiach`, `Model: "inherit"`)**: `--prepare-blind` strips Stage 1 rationales, injects `>= 10%` clean-word Canary decoys into `typo_blind_key.json`, and emits blind batches (`tbbatch_01..07.json`, later supplemented by `tbbatch_08.json` for `עירוכין` + clean decoy `תעלומות`). Scoped-write blind workers write `tbverdict_01..08.json` validated via `python scripts/validate_batch.py --kind typo_blind` and indexed by `"tid"`/`"bid"` in [blind.py](../../scripts/smlib/blind.py).
3. **Hard `-O`-Safe Apply Gate (`--apply`)**: Calls `enforce_canary_gate()` (`0/18 = 0.00%` false-accepts, well below `< 3%` abort threshold), applies nikud fixes (`nikud_fixes_proposed.json` + curated `nikud_fixes_extra.json`) while maintaining exact `strip_nikud(source_nikud) == strip_nikud(source_raw)` consonant lock (`76,231/76,231`), resolves `suggested_nikud` from corpus/SQLite pointed attestations (with optional Dicta Nakdan fallback via `--vocalize-suggestions`), and persists outputs to:
   - `data/maamarim/**/*.json` (`segments[].typos[]` sorted and non-overlapping) and `data/manifest.json`
   - `local_db/typo_overrides.json` (`138` curated `maamar:seg:start:end:orig` annotations for zero-token future rebuilds)
   - `local_db/nikud_contextual_overrides.json` (`63` Layer 4 `maamar:seg:tok:cons` updates)
   - `local_db/logs/typo_audit_summary.json`

### 4. Schema, Validators & Diplomatic Web UI

- **Schema & Validation**:
  - [maamar.schema.json](../../schema/maamar.schema.json) adds optional `segments[].typos[]` (`$defs.TextTypoNote`, `additionalProperties: false`) requiring `char_start`, `char_end`, `original_he`, `suggested_he`, `kind` (`ocr_letter_swap`, `missing_or_extra_letter`, `joined_or_split_word`, `wrong_word_print`, `citation_ref_typo`, `stray_char`), and unpointed `note_he`, plus optional `suggested_nikud` and `detection_source`.
  - [validate_data.py](../../scripts/validate_data.py) enforces strict `char_start`/`char_end` slicing (`source_raw[ts:te] == original_he`), non-overlapping sort order, consonantal difference (`strip_nikud(suggested_he) != strip_nikud(original_he)`), zero nikud points in `suggested_he` and `note_he`, strict consonant lock / zero double-vowels on `suggested_nikud`, and zero collision against `replace_len > 0` `editorial.punct_edits`.
- **Frontend Diplomatic Rendering ([index.html](../../index.html), [web/styles.css](../../web/styles.css), [web/app.js](../../web/app.js))**:
  - Injects typo spans into the atomic boundary sweep (`renderAnnotatedMakorHtml()`), preventing crossed tags across `.term-gloss`, `.rt-abbr`, and `<a>` citation links.
  - Styles `.text-typo` with a subtle terracotta wavy underline (`--accent-typo` / `--popover-accent-typo` across light, dark, and sepia themes), suppresses competing overlapping dotted underlines when nested inside `.term-gloss` or `.rt-abbr`, and honors `[data-quiet-markup="true"]`.
  - Unifies hover, click/tap, and keyboard activation (`Enter`/`Space`/`Escape`) inside `#rt-popover`, showing `"טעות דפוס · צ״ל: <suggested>"` plus `note_he` alongside any enclosing term gloss or abbreviation row, and intercepts `.text-typo` clicks inside `<a class="cit-phrase">` so footnote drawers are never triggered unintentionally.
  - Adds opt-in Display Preferences (`⚙`) toggle `#pref-inline-typos` (`sm_inline_typos` in `localStorage`, pre-paint restored to `data-inline-typos="true"` in `<head>`) revealing `<span class="typo-inline-corr" aria-hidden="true">[צ״ל ...]</span>`, dynamically respecting the `Nikud` toggle.

### 5. Verification Checks

- Unit tests ([test_typo_detection_and_validation.py](../../tests/python/test_typo_detection_and_validation.py)): Offline coverage for schema/domain checks, `typo_triage`/`typo_blind` validators, mocked BEREL sliding-window probability aggregation, Channel C/D (`מלכים`, `עירוכין`) anomaly detection, `-O`-safe `GateError` Canary abort, and `--apply` persistence (`python -m unittest discover -s tests/python` and `python -O -m unittest discover -s tests/python`, both in `.venv` and system Python).
- Data & docs integrity gates: `python scripts/validate_data.py` (`ALL CHECKS PASSED!`, `138` marked print typos, `76,231/76,231` vocalizable words) and `python scripts/verify_docs.py` (`DOCS CHECK PASSED!`).
- Frontend build & live browser UI tests: `npm run build` (`vite v6.4.6`, clean `dist/`) and Playwright framework-agnostic tests in [inline-annotations.spec.js](../../tests/ui/inline-annotations.spec.js) covering nikud fixes (`מָכוֹן`, `שֶׁמֶן`), resting underline, combined typo + term-gloss `#rt-popover`, Display Prefs `[צ״ל חִיצוֹנִים]` persistence across reload, live `Nikud` and `Quiet Markup` toggles, and nested citation-link typo isolation.
