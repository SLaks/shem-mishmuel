# 07 — Vague-Attribution Grounding Pipeline (`בספרים`, `חכמי האמת`, `האריז"ל`)

- **Category**: Citation Extraction, Vague Attribution & Stateless Blind Verification
- **Key Files**: [extract_vague_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/extract_vague_refs.py), [fetch_vague_sefaria_candidates.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_vague_sefaria_candidates.py), [select_and_prepare_vague_blind.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/select_and_prepare_vague_blind.py), [merge_vague_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_vague_citations.py), [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py)
- **Primary Commits**: `237302e`, `c52ce6a`, `92fcd94`

---

## Summary

Rabbinic discourses routinely cite Kabbalistic, Chassidic, or Rishonim sources using unspecific formulas like `בדברי חכמי האמת`, `כידוע בכתבי האר"י`, `איתא בספרים`, `בספה"ק`, `המקובלים`, or `קושית הראשונים`—almost none of which appear in Sefaria's pre-computed link graph. We built and wired a run-scoped, 4-stage pipeline into every future range assembly: it extracts uncovered vague cues (`extract_vague_refs.py --run-dir`), dynamically builds acronym-expanded Hebrew motif queries and section leaf filters across an expanded catalog of Kabbalah, Rishonim/Mefarshim, Machshavah, Maharal, and Chassidic works (`fetch_vague_sefaria_candidates.py --run-dir`), gates `vague-author` and `vague-blind` (`>= 12%` negative Canaries) via `verify_stage_outputs.py`, and merges verified `cit-vag-*` citations non-destructively (`merge_vague_citations.py --run-dir`), while sharing harvested `vague_sources/texts` segments into the corpus-wide SQLite index (`build_compact_packets.py`) for rich comparative parallels.

---

## Details

### The Problem & Real-World Failure Example

In `vayeshev-5672-01` seg 3 and `chanukah-5671-01` seg 4, the *Shem MiShmuel* writes:
> `ובא הפי' בדברי חכמי האמת ששלט אדם בליעל על אדם דקדושה לרע לו לאדם בליעל שבזה הוא מוציא ממנו כל החיות`

Because the text says only `חכמי האמת` ("Sages of Truth" / Lurianic Kabbalah) rather than naming a book and chapter, neither Sefaria's link table nor exact verse lookup can locate it automatically—even though the exact source is Rabbi Chaim Vital's *Sha'ar HaPesukim, Book of Ecclesiastes 8-9* (on `עת אשר שלט האדם באדם לרע לו`). When scaling the pipeline beyond Vayeshev and Chanukah to arbitrary future *parshiyot* and *mo'adim*, the original Vayeshev/Chanukah script also had three integration blockers: static `MOTIF_SEARCHES`, a 10-column SQLite `segments` insert (failing against the current 11-column `he_ref` schema and unguarded `segments_fts`), and global overwrites instead of `--run-dir` scoping.

### Root Cause

- Sefaria's cross-reference parser only links explicit citation syntax; collective attributions require dynamic doctrinal/thesaurus search across the Arizal (*Kitvei HaAri*), Zohar, *Poskim*, *Mefarshim*, *Maharal*, and Chassidic masters, followed by strict negative-controlled verification to avoid false attributions.
- In addition, newly ingested sections in `local_db/runs/<run_id>` need isolated `--run-dir` artifacts, dynamic section-leaf/motif discovery rather than hardcoded Chanukah terms, and SQLite/FTS synchronization with `build_compact_packets.py` and `ingest_range.py`.

### The Clever Fix

1. **Run-Scoped Clause-Bounded Vague Cue Extractor** ([extract_vague_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/extract_vague_refs.py)):
   - Accepts `--run-dir` (scoping automatically via `deterministic_packets.json` or `range_plan.json`) and `--sections`, emitting `"target_maamar_ids"` alongside uncovered items.
   - `VAGUE_CUE_RE` detects five attribution families (`arizal_lurianic`, `kabbalah_chachmei_haemet`, `seforim_general`, `rishonim_acharonim`, `mefarshim`) via `classify_cue_family()`.
   - `compute_clause_anchor()` handles both forward introducers (`איתא בספרים ד...`) and trailing attributions (`...כידוע בכתבי האריז"ל:`), stopping cleanly at discourse breaks (`STOP_BREAK_RE`) and trimming dangling articles (`DANGLING_ENDS`).
2. **Dynamic Multi-Work Sefaria Harvest, 11-Col SQLite Sync & Direct Hit Boost** ([fetch_vague_sefaria_candidates.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_vague_sefaria_candidates.py)):
   - Accepts `--run-dir` and `--offline-only` (returning `0` immediately on `0` unresolved items, or exit code `3` when live Sefaria fetches are blocked in sandbox).
   - Dynamically expands `BOOKS_TO_INDEX` leaf matching using `derive_dynamic_leaf_keywords()` (active `section_id` aliases + cited Tanach/Bavli prefixes from the run's shards) across Ramban, Meshech Chokhmah, Haamek Davar, Panim Yafot, Ramchal (*Mesillat Yesharim*, *Derekh Hashem*, *Da'at Tevunot*), Kuzari, Derashot HaRan, Nefesh HaChayim, Tomer Devorah, Maharal (*Derekh Chayim*, *Netivot Olam*, *Tiferet Yisrael*), and core Chassidus (*Sefat Emet*, *Mei HaShiloach*, *Pri Tzadik*, *Kedushat Levi*, *Bnei Yissaschar*, *Tiferet Shlomo*).
   - `build_dynamic_item_queries()` constructs acronym-expanded (`rashei_tevos_resolver.expand_unambiguous_acronyms_for_search`), cue-stripped Hebrew queries per item against `/api/search-wrapper` (`+14.0` direct-hit bonus in BM25 + *vav*/*yod*-skeleton n-gram ranking).
   - Writes all `11` columns (`he_ref` resolved via `hebrew_ref_resolver.py`) into `local_db/sefaria.sqlite`, enforces duplicate-free `segments_fts` inserts (`existing_fts_refs`), and excludes blacklisted modern works (`is_non_classical_ref`).
3. **Run-Scoped Candidate Selection, Canary Blind Verification & Stage Gates** ([select_and_prepare_vague_blind.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/select_and_prepare_vague_blind.py), [verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py)):
   - Supports deterministic `PINNED_REFS` (`Sha'ar HaPesukim, Book of Ecclesiastes 8-9`), `vauthored_*.json` + `vauthored_retry_*.json` override loading, and compact nikud-free authoring packets (`<= 32 KB`).
   - Wraps every selected candidate into `blind-mashgiach` batches (`<= 35 KB`) alongside `>= 12%` topical negative Canary Decoys sampled across all classical DB categories (with run-namespaced `canary-vag-<slug>-*` and `vblind-<slug>-*` IDs).
   - Enforced by `verify_stage_outputs.py --stage vague-author`, `--stage vague-blind`, and `--stage post-merge --run-dir ... --require-vague-pass`.
4. **Non-Destructive Merge & Pipeline SQLite/Catalog Integration** ([merge_vague_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_vague_citations.py), [build_compact_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py), [ingest_range.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py)):
   - `merge_vague_citations.py --run-dir` accepts both compact and verbose blind verdicts, sorts citations in reading order, replaces `cit-vag-*` entries and audits strictly inside the run's `target_maamar_ids`, and preserves all other sections untouched.
   - `build_compact_packets.py` ingests cached `vague_sources/texts/*.json` into `sefaria.sqlite` on every packet build (`FTS dups == 0`) and expands `CHASSIDIC_MAHARAL_CATALOG` + `ingest_range.py` co-citation categories across Parshanut, Kabbalah, Machshavah, Maharal, and Chassidus with stream-diverse parallel selection and full English labels in [web/app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js).

### Key Scripts, Functions & Data Artifacts

- [scripts/extract_vague_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/extract_vague_refs.py) — `VAGUE_CUE_RE`, `classify_cue_family()`, and `compute_clause_anchor()`.
- [scripts/fetch_vague_sefaria_candidates.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_vague_sefaria_candidates.py) — `BOOKS_TO_INDEX`, Sefaria index/search harvesters, and candidate ranker.
- [scripts/select_and_prepare_vague_blind.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/select_and_prepare_vague_blind.py) — `PINNED_REFS`, `center_excerpt()`, and `>= 12%` Canary blind batch builder.
- [scripts/merge_vague_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_vague_citations.py) — Idempotent merger & reverse-source index rebuilder.
- [data/maamarim/chanukah/chanukah-5671-01.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/maamarim/chanukah/chanukah-5671-01.json) — Seg 4 `cit-vag-chanukah-5671-01-04-001` (`Sha'ar HaPesukim, Book of Ecclesiastes 8-9`) and `cit-vag-chanukah-5671-01-04-003` (`Sefat Emet, Genesis, For Chanuka 6:6`).

### Verification & Regression Gates

- Vague attributions flow through the exact same Draft 2020-12 schema (`attribution_note_he`), `blind-mashgiach` audit trail (`audits.json`), and `validate_data.py` checks (`0` unverified AI guesses; unverified external claims strictly carry `unconfirmed_marked_circle` `○`).
