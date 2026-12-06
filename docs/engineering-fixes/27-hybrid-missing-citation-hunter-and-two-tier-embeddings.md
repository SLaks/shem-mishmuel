# 27 — Hybrid Missing-Citation Hunter & Local Two-Tier Embeddings

## Summary

Diagnosed why `183` citations (`134` non-oral + `49` oral/family traditions) remained unresolved in `data/unresolved_sources.json` even though roughly `85%` of the non-oral citations belong to works already stored locally in `local_db/sefaria.sqlite` (`942,406` local passages across `715,953` Sefaria segments and `226,453` deduplicated external passages). Built a zero-cloud-GPU, five-stage local CPU funnel (`scripts/resolve_unresolved_citations.py`) backed by upgraded structural/graph retrieval (`scripts/external_source_resolver.py`), isolated B1+B2 two-tier local embeddings (`scripts/semantic_embeddings.py`), and Canary-audited Two-Stage `blind-mashgiach` verification (`scripts/validate_batch.py`, `schema/unresolved-sources.schema.json`, `scripts/unresolved_sources_store.py`, `scripts/apply_external_source_fixes.py`).

## Details

### 1. Root Causes Isolated in the Existing Citation Pipeline

1. **Paraphrase Chasm vs. Strict Lexical Promotion (`86.6%` of non-oral misses are `paraphrase`)**: `LocalMultiProviderMatcher.resolve()` required `compute_strict_overlap() >= 0.78` (`0.85` for strict works) with `>= 3` content words, discarding valid paraphrased matches even when `candidate_leads` had already surfaced the target passage (`43` entries stalled in `needs_blind_verification`).
2. **Dense Rescue Starvation & Stale Cosine Threshold**: `passage_embeddings` contained only `6,912` rows (`0.73%` of local passages) for `10`-stream parallel discovery and excluded `external_segments` in `--build-citation-works`, while `search_citation_rescue_dense()` (`0.72`) and `search_book_scoped_dense()` (`0.68`) enforced `e5-small` cosine cutoffs against `2048d` `ai-arie/ein-mishpat-ai-1.7b` vectors (whose empirical sample median cosine is `0.041` and `p90` max cosine is `0.558`).
3. **Cue-Only / Mis-Anchored Spans (`27.6%` have `<= 5` words)**: Post-positioned cues (`כמ"ש מהר"ל`, `כדאיתא ביוסיפון`) often anchored the wrong side of the cue, and Piotrków *geresh* truncations (`הי'`, `שיהי'`, `אפי'`) plus acronym splitting (`מהר"ל` -> `מהר`) degraded search queries.
4. **Unscoped FTS5 & `1,600`-Row Linear Scan Caps**: Global `LIMIT 60` `OR` queries over the first `6` words allowed unrelated works to starve target-work matches, while Step 4(b) capped work scans at `1,600` rows (skipping `85%–95%` of *Zohar*, *Rashi*, *Bavli*, *Maharal*, and *Avnei Nezer*).
5. **Hierarchy & Mega-Blob Alignment**: Deep comma-delimited refs (*Siddur*, *Kitvei HaAri*, *Sefer Mitzvot Gadol*) and malformed refs (`Positive Commandments Commandments`, `Bereshit Rabbah, Vayechi`) missed leaf nodes, while single-row blobs (`Sefer Mitzvot Gadol` at `1.72 MB`, `Esther Rabbah` at `162 KB`) required chunk-offset windowing.

### 2. Implemented Upgrades

- **Structural, Contraction & Graph Retrieval (`scripts/external_source_resolver.py`)**:
  - Added `expand_piotrkow_contractions()`, `strip_hebrew_proclitic_stem()`, `extract_query_terms_for_fts()` (stripping corrupted author cue noise), and `extract_directional_claim_window()` (3-view query extracting preceding clauses for post-positioned cues, following clauses for pre-positioned cues, and `step_summary_he`).
  - Added `repair_malformed_sefaria_refs()`, `_MIDRASH_PARSHA_CHAPTERS`, hierarchical comma/colon `self.sef_prefix_index`, `get_locus_candidates()`, work-scoped IDF-ordered FTS5 + 4-gram search (`scoped_fts_search()`, `build_corpus_stem_idf()`, `select_high_idf_terms()`), `40,000`-row work-specific scan ceiling, `_sefaria_search_filters_for()`, `find_cocitation_candidates()` (triangulating sibling segment refs across `2.87M` local co-citation edges), and `find_intra_sm_citation_memory()`.
- **Local CPU Two-Tier Embeddings (`scripts/semantic_embeddings.py`)**:
  - Added calibrated `citation_min_score` per model profile (`0.72` for `e5-small`, `0.28` for `ein-mishpat-ai-0.6b`/`1.7b`) in `MODEL_PROFILES` and `EmbeddingSearchConfig`.
  - Added isolated B1 `citation_embeddings_fast` + `citation_embedding_meta` (`intfloat/multilingual-e5-small`, `384d` float16, mega-blob stride `180/120` above `1,500` words, covering both `segments` and deduplicated `external_segments` without touching `passage_embeddings`), exposing `cmd_build_citation_fast()`, `search_citation_fast_dense()`, and `slice_text_around_fast_chunk()`.
  - Added isolated B2 `citation_rerank_cache` and `rerank_citation_candidates_ein_mishpat()` (`sources_of_ruling` vs. `document` prompt) encoding only uncached candidate slices on CPU with persistent write-through caching.
- **Hybrid Orchestrator, Oral Schema & Validators (`scripts/resolve_unresolved_citations.py`, `scripts/validate_batch.py`, `schema/unresolved-sources.schema.json`, `scripts/unresolved_sources_store.py`, `scripts/apply_external_source_fixes.py`)**:
  - Implemented explicit-`--run-dir` modes (`harvest`, `prepare-hyde`, `reharvest-hyde`, `rerank`, `prepare-blind-s1`, `prepare-blind-s2`, `commit-overrides`) with frozen `HunterConfig`, weighted RRF fusion, `>= 10%` same-work negative Canary Decoys (`smlib.blind`), `-O`-safe `enforce_canary_gate(..., max_rate=0.03)` checks, and `"confirmed_oral_tradition"` status tracking for verified unprinted *Avnei Nezer* / family oral traditions.
  - Added `--kind hyde_expand` and `--kind unresolved_blind` validators in `scripts/validate_batch.py`.
  - Added offline regression suite `tests/python/test_unresolved_citation_hunter.py` covering directional extraction, scoped FTS5, ref repair, co-citation triangulation, B1/B2 cache isolation, Canary `GateError` enforcement under `-O`, and schema validation.
