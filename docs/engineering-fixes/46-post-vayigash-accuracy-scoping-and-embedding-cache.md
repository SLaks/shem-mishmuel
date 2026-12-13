# 46 — Post-Vayigash Citation Gating Parity, Coarse Tanach Verse Resolution, Run Auto-Scoping & Query Embedding Cache

## Summary

A full post-run audit of the *Parshas Vayigash* (`48`-discourse) import surfaced systemic accuracy, reliability, token-efficiency, and CPU-speed gaps between Option C pipeline scripts and standalone corpus tools. This fix restores end-to-end parity across citation verification and scoring, resolves chapter/parsha Tanach container references down to exact verses, eliminates redundant parallel authoring and repeated CPU encodings of `ein-mishpat-ai-1.7b`, makes `--run-dir` CLIs auto-scope safely, fixes health-telemetry false alarms on `nakdan/` caches and Unicode combining-mark drift, and codifies preventive checks in `.agents/skills/shem-mishmuel-python-review`.

---

## Details

### 1. Accuracy & Option-C / Standalone Parity
- **Multi-Dimensional Citation Gate in Option C (`prepare_blind_batches.py`, `assemble_and_merge.py`)**:
  - Previously, `.agents/skills/shem-mishmuel-pipeline/scripts/prepare_blind_batches.py` auto-accepted any candidate with raw `ngram_overlap >= 0.85` without consulting `smlib.citation_scorer`, allowing `111/118` `escalate` citations on *Vayigash* (including `<= 2`-word generic anchors, `POST_1926_ANACHRONISM` works, and unattributed `acharonim_chassidus` citations) to bypass `blind-mashgiach`.
  - Ported `CitationCorpusContext`, `score_citation()`, `should_auto_accept()`, and `len(extract_content_words(exact_text)) >= 3` gating into both `prepare_blind_batches.py` and the FTS backfill loop in `assemble_and_merge.py`.
  - Updated `prepare_blind_batches.py` to emit citation-shaped (`cls: "cit"`, `anchor` included) Canary Decoys when no parallel proposals exist in the batch, and updated `assemble_and_merge.py:compile_run_shards()` to honor blind verdicts in `blind_internal_key.json` / `deterministic_audits` rather than unconditionally auto-accepting routed `ov >= 0.85` citations.
- **FTS Candidate Zone Hardening (`scripts/citation_zone_matcher.py`)**:
  - `scan_fts_candidates_in_segment()` now rejects `POST_1926` candidates (`classify_witness_chronology`), blocks unattributed late works (`acharonim_chassidus` / `tier >= TIER_LATE_ACHARONIM`) in `opening`/`discourse` zones, and requires `>= 3` content words in every emitted anchor.
- **Exact-Verse Resolution for Coarse Tanach Container Refs (`smlib.citation_matcher`, `citation_zone_matcher.py`, `citation_chain_builder.py`, `smlib.citation_scorer`)**:
  - Added generic `parse_coarse_tanach_bounds()` and `is_coarse_tanach_ref()` helpers in `scripts/smlib/citation_matcher.py` (identifying chapter-only refs like `Genesis 44` / `Psalms 118` and multi-chapter or `> 3`-verse ranges like `Genesis 41:1-44:17`).
  - Added `citation_zone_matcher.resolve_coarse_tanach_ref()` and `citation_chain_builder.resolve_coarse_tanach_citations()`, wired into `build_compact_packets.py` (Sefaria link ingestion), `scan_fts_candidates_in_segment()`, and `assemble_and_merge.py`.
  - Wired `is_coarse_tanach_ref()` into `smlib.citation_scorer._score_topic_alignment()` (`MULTI_CHAPTER_SPAN`) so unresolved coarse container refs fail `should_auto_accept()`.
- **100% Post-Merge `accuracy_scores` Coverage (`assemble_and_merge.py`)**:
  - `upgrade_and_rebuild_global_indexes()` now runs `score_maamar_citations()` whenever any shard has citations lacking current `SCORER_VERSION` `accuracy_scores`, preserving content-gated `changed_shard_writes`.
- **Combining-Mark Normalization in Global Nikud Consistency Sieve (`smlib.hebrew_text`, `audit_corpus_health.py`)**:
  - Added `canonicalize_pointed_hebrew_key()` (Unicode `NFC` normalization plus `U+05C7` -> `U+05B8` kamatz-katan folding) and keyed `audit_global_nikud_consistency()` buckets by canonical key while retaining exact token surface forms in telemetry output.

### 2. Reliability & Pipeline Ordering
- **Default Run Scoping & Safe Backfill Archiving (`scripts/parallel_retriever.py`, `scripts/temporal_selfref_resolver.py`, `SKILL.md`, `AGENTS.md`)**:
  - Reordered Step 5B -> Step 6A (after `assemble_and_merge.py`) in `.agents/skills/shem-mishmuel-pipeline/SKILL.md`, made `parallel_retriever.py --retrieve` and `temporal_selfref_resolver.py` CLI entrypoints default to scoping to `<run_dir>/range_plan.json` whenever present (requiring explicit `--all-shards` for full-corpus sweeps), and added `_archive_prior_parallel_pass()` on `--backfill-zero-parallels` so prior `parallel_*` files move cleanly to `parallel_pass_archive/` without disturbing Step 5 `blind_internal_key.json`.
  - Promoted `repair_rashei_tevos.py --audit --run-dir` to a blocking pre-split Step 2 gate and documented Step 6F contextual *rashei tevos* disambiguation (`rtbatch_[0-9]*.json`) before Step 7 validation.
- **Dicta Nakdan Cache-Path Parity (`scripts/audit_corpus_health.py`)**:
  - Updated `run_corpus_health_audit()` via `_has_dicta_cache_for_shard()` to recognize active chapter/section caches under `local_db/sefaria_raw/nakdan/` alongside legacy `local_db/nakdan_ktivmale_cache/<maamar_id>.json`.

### 3. Token Efficiency & CPU Speed
- **Eliminated Double Parallel Authoring/Retrieval (`build_compact_packets.py`)**:
  - `build_compact_packets.py` now omits `c_pars` by default (`--include-c-pars` opt-in for legacy experiments), skipping redundant TF-IDF matrix construction and redundant Step 3 dense retrieval so Step 4 focuses on `mavo`/`tops`/`step`/`gl` and Step 6A `parallel_retriever.py` serves as the single Two-Stage parallel engine.
- **Persistent SHA-256 Query Embedding Cache (`scripts/semantic_embeddings.py`, `.gitignore`)**:
  - Upgraded `encode_queries()` to cache `float16` vectors in `local_db/query_embedding_cache.sqlite` keyed by `(model_name, prompt_kind, embed_dim, sha256(text))`, skipping production cache writes when `DB_PATH` points to a non-default/test database and avoiding cold-loading `ai-arie/ein-mishpat-ai-1.7b` on 100% cache hits.
- **Tighter BEREL-Only Precision Thresholds (`scripts/detect_typos.py`)**:
  - Raised uncorroborated `TypoDetectionConfig` BEREL cutoffs (`berel_triage_threshold = 0.86`, `berel_common_word_threshold = 0.94`, and `berel_attested_threshold = 0.92` for plain tokens attested `>= 25` times in classical SQLite segments) while keeping all corroborated typo channels (`a_corrob`) unchanged.

### 4. Preventive Guards & Skills
- Updated `.agents/skills/shem-mishmuel-python-review/SKILL.md` and `.agents/skills/shem-mishmuel-python-dev/SKILL.md` (+ `smlib-api.md`) to audit Option C vs. standalone parity, run-dir auto-scoping defaults, cache-path parity, Canary class parity, and cross-stage embedding reuse.
- Hardened subagent and tool execution against silent hangs across `AGENTS.md`, all four workspace skills, `subagent-prompts.md`, and `.agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py` (`worker_timeout_s = 420` via `asyncio.wait_for`), mandating one-shot conditional `schedule(..., TimerCondition=...)` watchdogs on `invoke_subagent`/`run_workflow`, `NotificationTimeoutSeconds` on non-daemon `run_command` calls, anti-pager flags (`git --no-pager`), and `manage_subagents`/`manage_task` kill-and-respawn recovery (`waiting_for_dependents` guard).
- Added offline unit tests (`tests/python/test_post_vayigash_fixes.py`) and an AST guard in `tests/python/test_watchdog_and_codebase_guards.py` asserting that Option C `prepare_blind_batches.py` invokes `should_auto_accept`.
