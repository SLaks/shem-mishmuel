# 61. Va'etchanan Pipeline Accuracy, Reliability, and Zero-Timeout Hardening

## Summary
Post-mortem hardening from the Parshas Va'etchanan (`28`-maamar) import eliminated `100` self-healing deadline hits and cut multi-hour CPU bottlenecks while fixing four accuracy/reliability bugs:
1. **Accuracy**: Blocked generic standalone Hebrew nouns (`פירוש`, `חידושי`, `ספר`, `מדרש`) from entering `local_db/authority_cues_registry.json` during `bootstrap_registry()` (making bootstrap additive-only for `auto_*` entries), added a deterministic `hebrew_ref_resolver` explicit-locator fast-path in `authority_cue_scanner._search_candidates_for_clause()`, added overlap pre-filtering + inner-loop SQL caching in `citation_zone_matcher.scan_fts_segment()`, and popped truncated trailing construct-state nouns (`...שבקריאת`) in `citation_graph._build_natural_angle_label()`.
2. **Reliability**: Scoped `authority_cue_scanner.py --merge` to `touched_mids` with mandatory `score_maamar_citations()` and span-scoped `non_citational` obligation waivers (`<mid>:<seg>:<surface>`), added `split_units.json` loading to `prefetch_missing_sources.py`, fixed duplicate `verifier_tier`/`_verifier_tier` serialization in `parallel_retriever.py`, fixed `target_text_fetched_from_local_db: true` on auto-accepted audits in `prepare_blind_batches.py`, allowed `accuracy_triage_tier` in `schema/verification-audit.schema.json`, and added `--kind expounder_s1` / `expounder_s2` to `validate_batch.py`.
3. **Zero-Timeout Speed**: Batched `Sefaria/BERURIA` Masked-LM forward passes (`batch_size=16`) in `detect_typos.py`, short-circuited `oral_or_family_tradition` and broad non-specific buckets before `ext_step4b` in `external_source_resolver.py`, added `cited_refs_cache_sig` skip-when-unchanged caching in `fetch_tanach_and_refs.py`, and added `--run-dir` scoping to `repair_editorial_punct.py`.

## Details

### Root Causes Observed in the Va'etchanan Import
- **`authority_cue_scanner.py` (`bootstrap_registry` & `--merge`)**: Stripping locators from commentary titles produced generic standalone aliases (`פירוש`, `חידושי`), creating false-positive Tier 1 obligations; meanwhile, `--merge` re-processed all `286` shards without running `score_maamar_citations()`, and `non_citational` adjudications were not persisted as span-scoped obligation waivers.
- **`citation_zone_matcher.scan_fts_segment` (`55` 12s deadline hits)**: Inner-loop `trace_primary_ancestor_from_late_hits()` and `resolve_coarse_tanach_ref()` SQLite FTS queries fired before checking raw `asymmetric_word_overlap`, causing 12s bailouts on 80–160-token segments.
- **`external_source_resolver.py` (`45` 15s `ext_step4b` deadline hits)**: Brute-force linear Python scans ran over up to `200,000` segments even for `oral_or_family_tradition` citations (`אבני נזר (מסורת בית אבא)`) and generic umbrella works already searched by FTS5.
- **`detect_typos.py` (`28m 27s` on `28` shards)**: `score_mlm_logodds_for_segment()` executed single-item (`batch_size=1`) transformer forward passes on CPU for every candidate token.
- **`fetch_tanach_and_refs.py` (`index_cached_cited_refs`) & `repair_editorial_punct.py`**: Unconditionally re-upserted `85,399` `cited_refs` rows on every packet/resolver call and re-processed all `286` shards during post-merge punctuation repair.

### Verification
- Covered by unit regressions in `tests/python/test_vaetchanan_hardening.py` and `tests/python/test_nikud_and_rt.py`.
- All Astral checks (`ruff format --check`, `ruff check`, `ty check`), `pytest -n auto`, `unittest`, `python -O -m unittest`, and `scripts/verify_docs.py` pass with zero errors.
