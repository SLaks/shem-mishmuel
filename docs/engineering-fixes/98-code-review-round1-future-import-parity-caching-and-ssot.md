# Note 98 — Multi-Subagent Code Review & Debate Round 1: Future-Import Parity, O(1) Adaptive Caching & Cross-Language SSOT

## Summary

Following Iterations 1 and 2 of the vocalized review loop (`eb212da3..04dc4026`), three independent specialist review subagents (`smlib` & adaptive learning, pipeline orchestration & future-import parity, and TypeScript web UI & schema parity) plus an adversarial Debate Adjudicator audited the full codebase and live data.

Key findings resolved in this note:

1. **Future-Import Parity & False-Positive Typo Schema Keys (`scripts/detect_typos.py`, `scripts/shard_finalizer.py`, `scripts/refresh_corpus_audit_fixes.py`, `.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py`)**:
   - `refresh_corpus_audit_fixes.py` previously checked `typo_category` and `printed_he` instead of `TextTypoNote`'s canonical `kind` and `original_he`, leaving false-positive `ocr_letter_swap` flags on valid verb `נזכר` unpruned.
   - Deterministic Piotrkow *geresh* OCR swap detection (`apply_known_geresh_ocr_typos_to_shard`), proclitic-swap `alternative_girsa` diff upgrading + `sanitize_and_verify_girsa_note`, `harvest_high_confidence_selfrefs`, `deterministic_idf_selfref` method normalization, curated gloss overrides inside `merge_option_c_existing`, and unified corpus learning mining (`mine_all_corpus_learning`) ran in standalone refresh scripts without all being wired into `finalize_shard()` / `assemble_and_merge.py`.
2. **O(1) Store-Snapshot Adaptive Caching, `mtime_ns` Invalidation & Linux Fork Safety (`scripts/smlib/adaptive_patterns.py`, `nikud_audit.py`, `hebrew_norm.py`, `io.py`)**:
   - `load_effective_pattern_set_from_disk` sorted the full `pattern_registry` bucket on every lookup (`~1.58 ms` per call) and `load_compiled_adaptive_regex_from_disk` bypassed the effective-set cache.
   - `nikud_audit.py` and `hebrew_norm.load_matching_lexicon` lacked `(st_mtime_ns, st_size)` cache keys, and `FileBackedCache` needed `os.register_at_fork` child lock reinitialization.
   - `repair_impossible_phonological_nikud` omitted prefix `מ` on `initial_shva_bgdkft_dagesh` (`מְבַּקֵּשׁ -> מְבַקֵּשׁ`), and `is_talmudic_folio_locator` exempted arbitrary parenthetical words ending in `.` such as `(שם.)`.
3. **Cross-Language `matching-lexicon.json` SSOT, Bidirectional Schema Parity & `showNikud` UI Consistency (`web/`, `schema/maamar.schema.json`)**:
   - `web/src/lib/diyukDiff.ts` hardcoded partial `PIOTRKOW_TOKEN_EXPANSIONS` and `DIVINE_TOKEN_EXPANSIONS` maps (drifting by 38 contractions from `web/matching-lexicon.json`), while `web/matching-lexicon.json` lacked `ברי'` and `דכתי'`.
   - `inferSourceProviderFromUrl` duplicated provider alias/host tables between Python and TypeScript and used URL substring checks (`u.includes("otzaria")`) instead of parsed hostnames.
   - Six UI/snippet call sites accessed `source_nikud ?? source_raw` unconditionally without respecting `showNikud`, focusable `typo`/`rt`/`gloss` spans in `SegmentMakor.tsx` lacked `role` and `aria-label`, `truncateAtWordBoundary` could return bare `"…"` when `maxLen` fell inside cluster 0, and `test_schema_ts_parity_and_dry_run.py` checked one-way schema->TS inclusion without catching unschema'd TS properties.

## Details

1. **100% Future-Import Pipeline Parity & Shared Adaptive Helpers**:
   - Added `"valid_hebrew_non_typo_words_he"`, `"proper_entity_and_moed_stems_he"` (covering all 68 Parsha and Yom Tov sections, including Rosh Hashanah, Yom Kippur, Sukkot, Shemini Atzeret, Simchat Torah, Pesach, Shavuot, Purim, Chanukah, and Arba Parshiyos), and `"explicit_source_cue_markers_he"` to `scripts/smlib/adaptive_patterns_seed.json`.
   - Implemented `prune_false_positive_typos_in_shard` in `scripts/detect_typos.py` (using canonical `kind` and `original_he` + `AdaptiveLearningStore` `known_good_words`), `sync_girsa_variant_and_note` and `mine_all_corpus_learning` in `scripts/shard_finalizer.py`, and `compile_explicit_source_cue_regex` in `scripts/smlib/adaptive_patterns.py`, wiring all passes into `finalize_shard()`, `assemble_and_merge.py`, `verify_stage_outputs.py`, `enrich_corpus_post_import.py`, and `refresh_corpus_audit_fixes.py`.
2. **O(1) Adaptive Snapshot Cache, Phonological Symmetry & Declarative Rule Hygiene**:
   - Replaced per-call bucket sorting in `adaptive_patterns.py` with `_SNAPSHOT_SET_CACHE` / `_SNAPSHOT_TUPLE_CACHE` keyed on store/seed/gold/quarantine signatures, added anti-poisoning validation + `recorded > 0` gating in `record_pattern_feedback`, fixed trim-before-dedup and accept-only payload updates in `AdaptiveLearningStore.record_observation`, added `(st_mtime_ns, st_size)` + precompiled combining-mark-safe trap regexes in `nikud_audit.py`, added `"מ"` to `initial_shva_bgdkft_dagesh` repair, tightened `is_talmudic_folio_locator` to canonical gematria numerals, and registered `os.register_at_fork` lock reset on `FileBackedCache`.
3. **Cross-Language Lexicon Projection, Bidirectional Schema Contract & Accessible UI**:
   - Promoted `ברי'` and `דכתי'` + `provider_id_aliases`, `ref_prefix_providers`, and `provider_host_patterns` into `web/matching-lexicon.json` via `WorksRegistry.sync_web_lexicon()`, deriving `diyukDiff.ts` expansions and hostname-parsed `inferSourceProviderFromUrl` directly from the shared JSON SSOT.
   - Added `getDisplaySegmentText(seg, showNikud)` in `web/hebrew-text.ts`, exported `getCachedRawToPointedMap` across `makorSegments.ts` / `slipHelpers.ts` / `sefariaLookup.ts`, fixed `truncateAtWordBoundary` cluster-0 handling, added `role="note"` + `aria-label` on focusable `SegmentMakor.tsx` spans, aligned `schema/maamar.schema.json` and `web/src/types/corpus.ts`, and enforced bidirectional `defs` field parity in `test_schema_ts_parity_and_dry_run.py`.
