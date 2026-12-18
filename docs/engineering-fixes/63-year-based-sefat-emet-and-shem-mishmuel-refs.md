# 63 — Year-Based Hebrew References for *Sefat Emet* and *Shem MiShmuel*

## Summary

- Replaces Sefaria sequential chapter/segment indexes (such as `שפת אמת, בראשית, לחנוכה כ״ה:ו׳` and `שם משמואל, חנוכה ט״ו`) with canonical Hebrew-year citations drawn from the opening of each Sefaria section (`שפת אמת, בראשית, לחנוכה תרנ"ה`, `שם משמואל, חנוכה תרע"ג`) across the reference resolver, validation gates, subagent authoring specs, and existing corpus shards.
- Adds offline-deterministic `scripts/smlib/year_refs.py` + `scripts/smlib/year_ref_map.json` covering all `1,785` dated *Sefat Emet* chapters and `838` dated *Shem MiShmuel* chapters (`2,623` total across `135` prefixes), plus `10` previously missing *Sefat Emet* node titles in `scripts/smlib/hebrew_ref_data.py`.
- Wires year-first resolution and enforcement into `scripts/hebrew_ref_resolver.py`, `scripts/temporal_selfref_resolver.py`, `scripts/validate_data.py`, `local_db/AUTHOR_SPEC.md`, and `.agents/skills/shem-mishmuel-pipeline/references/subagent-prompts.md`.

## Details

### Root Cause

In Sefaria, *Sefat Emet* (on Torah and Moadim) and *Shem MiShmuel* are indexed by arbitrary sequential chapter and paragraph numbers (`Sefat Emet, Genesis, For Chanuka 25:6`, `Shem MiShmuel, Chanukah 15`), while the actual printed-edition locator—the Hebrew year (`תרנ"ה`, `תרמ"ב–תרמ"ג`, `תרע"ג`)—appears at the beginning of each Sefaria section (segment `:1`, or inherited from the preceding chapter header in *Shem MiShmuel*). Previously:

1. `scripts/hebrew_ref_resolver.py` formatted both works via `CANONICAL_PREFIX_HE` / `seg_he_refs` using Hebrew gematria of the Sefaria index (`כ״ה:ו׳`, `ט״ו`).
2. `scripts/temporal_selfref_resolver.py` read raw `shem_mishmuel_corpus.he_ref` directly, bypassing year formatting.
3. Parallel authoring batches passed Sefaria-index `ref_he` strings to LLM workers, causing parallel prose (`footnote_he`, `guiding_question_he`, `one_line_note_he`) to echo meaningless Sefaria indexes such as `במאמר חנוכה טו` or `שם משמואל קרח ב כא`.

### Changes Implemented

1. **Static Offline Year-Ref Map (`scripts/smlib/year_refs.py`, `scripts/smlib/year_ref_map.json`)**:
   - Extracts and normalizes the Hebrew year header from segment `:1` of all `1,785` non-empty *Sefat Emet* chapters in `local_db/sefaria_raw/export/works/Sefat_Emet_6b3abb635f.json` (normalizing `תר"ן` -> `תר"נ`, multi-year ranges to en-dash `תרמ"ב–תרמ"ג`, preserving explicit conjunctions like `תרנ"ד ותרנ"ו`, and stripping prefixes like `מר"ה דשנת` / `משנת` / `וכו'`) and all `838` dated *Shem MiShmuel* chapters from `shem_mishmuel_corpus` (excluding undated `Introduction`).
   - Exposes `lookup_year_he()`, `is_year_indexed_ref()`, `has_hebrew_year()`, `normalize_sefat_emet_year_header()`, and `build_year_ref_map()`.
   - Adds `10` *Sefat Emet* section titles (`Parashat Shekalim`, `Parashat Zachor`, `Parashat Parah`, `Parashat HaChodesh`, `Ha'Azinu`, `For Shabbat HaGadol`, `For the Month of Elul`, `For the Day of Atonement`, `Rosh HaShanah`, `Shabbat Shuva`) to `SHARED_TITLES_HE` in `scripts/smlib/hebrew_ref_data.py` so all `135` prefixes resolve deterministically offline without SQLite or raw Sefaria caches.
   - Removes the two stale Sefaria-index *Sefat Emet* overrides from `scripts/smlib/hebrew_ref_data.py` and `scripts/merge_vague_citations.py`.
2. **Resolver & Validation Gates (`scripts/hebrew_ref_resolver.py`, `scripts/temporal_selfref_resolver.py`, `scripts/validate_data.py`)**:
   - Adds `_try_resolve_year_based_ref()` in `resolve_hebrew_ref()` before `CANONICAL_PREFIX_HE` and SQLite `seg_he_refs` lookups so stale Sefaria `he_ref` strings never shadow year-based citations.
   - Adds a hard validation check in `validate_display_ref_completeness()` rejecting any `display_ref_he` for a dated *Sefat Emet* or *Shem MiShmuel* ref that lacks a Hebrew year token.
   - Routes `temporal_selfref_resolver.py` through `_resolve_sm_display_ref()` (`resolve_hebrew_ref`) and validates non-same-maamar `self_refs[].display_ref_he` in `scripts/validate_data.py`.
3. **Authoring Specs, Corpus Migration & Tests**:
   - Documents the year-only citation rule in `local_db/AUTHOR_SPEC.md` and `.agents/skills/shem-mishmuel-pipeline/references/subagent-prompts.md`.
   - Migrates existing `data/maamarim/**/*.json` shards (`226` shards: `323` parallel `display_ref_he`, `91` cross-maamar `self_refs[].display_ref_he`, and `138` prose fields) and rebuilds `data/indexes/`.
   - Adds regression tests in `tests/python/test_gloss_filter_and_refs.py` and updates fixtures in `tests/python/test_corpus_audit_prevention.py` and `scripts/hebrew_ref_resolver.py --self-test`.
