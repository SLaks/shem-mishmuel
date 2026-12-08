# 32 — Self-Healing Adaptive Pipeline Learning Across All 7 Verification Pipelines

## Summary

- **Problem**: Repeated blind-verification false positives (`corpus_hapax` legitimate Rabbinic vocabulary, recurring *dittography* reduplications, safe `nikud_homograph` contexts, noisy co-citation/E5 parallel anchors or target refs, non-citational authority cues, non-self-referential idioms, noisy hunter suggestions, and FTS5 citation false hits) recurred across runs unless engineers manually edited hardcoded Python allowlists and denylists. Conversely, naively mutating `.py` source files or learning from unverified outputs risked poisoning recall from transient noise or compromised verification waves.
- **Root Cause**: Verification verdicts stayed write-only per run (`data/audits/`, `local_db/typo_overrides.json`, `local_db/runs/<run>/`) instead of feeding precision statistics and thresholded pattern memory back into candidate filtering and scoring.
- **Fix**: Added stdlib-only [scripts/smlib/adaptive_learning.py](../../scripts/smlib/adaptive_learning.py) (`AdaptiveLearningStore` backed by `local_db/pipeline_learning.json`) and management CLI [scripts/pipeline_learning_cli.py](../../scripts/pipeline_learning_cli.py), wiring read and strictly post-Canary write hooks across all `7` verification pipelines (`typo`, `parallel`, `vague`, `authority_cue`, `selfref`, `unresolved_hunter`, and `core_citation`) with distinct-source hysteresis, auto-demotion, immutable human `pin`/`revoke` overrides, channel-drift alerts, and test-path isolation.

---

## Details

### 1. Adaptive Store Architecture & Safeguards (`smlib.adaptive_learning`)

All self-healing memory lives purely in structured data (`local_db/pipeline_learning.json`) written atomically via `atomic_write_json` — verification scripts never rewrite `.py` source files. Every rule list enforces a typed immutable `RulePolicy` (`mode` in `{"reject", "accept"}`, `min_count`, `min_distinct_sources`, `min_rate`):

- **Strict Post-Canary Barrier & Non-Decoy Invariant**: Write hooks execute only after `enforce_canary_gate(..., max_rate=0.03)` succeeds. Canary decoys (`is_canary=True`, `kind="canary_decoy"`, `tid.startswith("canary")`) and failed Canary waves never enter observation counts or channel metrics.
- **Hysteresis & Auto-Demotion**: Automatic statuses transition dynamically between `observing` and `promoted`. If an auto-promoted denylist/prior entry later receives contradicting verified outcomes that pull its rolling precision below `min_rate`, `_recompute_status()` automatically demotes it back to `observing`.
- **Protected Keys & Human Overrides**: Curated watchlists (e.g., `_GERESH_TYPO_WATCHLIST` for typo-prone Piotrkow apostrophe tokens, `PINNED_REFS` in vague-citation preparation) cannot be auto-suppressed. Human operators can permanently lock or suppress any key using `--pin` (`status="pinned"`) or `--revoke` (`status="revoked"`).
- **Per-Run Idempotency & Channel Drift Monitoring**: `applied_runs[pipeline]` prevents double-counting re-runs unless `--force-replay` is requested, while `detect_channel_drift(min_samples=20, min_precision=0.15)` flags degrading retrieval channels in `pipeline_learning_cli.py --report`.
- **Strict Test Isolation**: Helper entry points accept `learning_path: Path | None` and `use_learning: bool = True`, and default writes/reads to `DEFAULT_LEARNING_PATH` only during real corpus runs (`shards_override is None`, production `DB_PATH`, or `run_dir` inside `ROOT`), keeping `tests/python/` runs isolated in temporary directories.

### 2. Read & Post-Canary Write Wiring Across All 7 Pipelines

| Pipeline | Read Hooks (Candidate Filtering / Scoring) | Post-Canary Write Hooks & Learned Lists |
| --- | --- | --- |
| 1. `typo` (`scripts/detect_typos.py`) | Suppresses `known_good_words`, `known_good_geresh`, `known_good_reduplications`, and `suppressed_homograph_rules` during `--scan`; boosts recurring `learned_ocr_pairs` (`learned_ocr_pair` channel + `learned_ocr_suggested_he`). | `record_typo_run_feedback` inside `apply_verified_typos_and_nikud` (after `enforce_canary_gate`) & `pipeline_learning_cli.py --ingest-typo-run`. |
| 2. `parallel` (`scripts/parallel_retriever.py`) | Drops `rejected_pairs` and `noisy_target_refs`, and applies `0.25x` anchor down-weighting on `noisy_shared_anchors` in `_apply_prefilter_and_enrich` (passed only when non-empty). | `record_parallel_run_feedback` in `cmd_merge` after both Stage-1 and Stage-2 Canary gates pass. |
| 3. `vague` (`select_and_prepare_vague_blind.py`, `merge_vague_citations.py`) | `filter_vague_candidates_with_learning` filters `rejected_vague_refs` and `rejected_cue_targets` (never dropping `PINNED_REFS`) and boosts `learned_cue_work_priors`. | `record_vague_run_feedback` in `merge_vague_citations.main()` after `enforce_canary_gate` and index rebuild. |
| 4. `authority_cue` (`scripts/authority_cue_scanner.py`) | Skips promoted `non_citational_cues` and drops `rejected_cue_refs` during `scan_uncovered_cues`. | `record_cue_rescan_feedback` in `merge_cue_rescan` after `enforce_canary_gate`. |
| 5. `selfref` (`scripts/temporal_selfref_resolver.py`) | Skips promoted `non_selfref_phrases` and drops `rejected_selfref_pairs` in both Signal 0 (`same_maamar`) and Signal 1 candidates. | `record_selfref_feedback` in `merge_selfref_verdicts` after `enforce_canary_gate`. |
| 6. `unresolved_hunter` (`scripts/resolve_unresolved_citations.py`) | Filters `rejected_unresolved_pairs` and `noisy_hunter_refs` during `mode_rerank`. | `record_unresolved_hunter_feedback` in `mode_commit_overrides` after Stage-2 `enforce_canary_gate`. |
| 7. `core_citation` (`assemble_and_merge.py`, `verify_and_resolve_extractions.py`) | Filters `rejected_citation_refs` and `czm.norm_cons`-keyed `rejected_citation_pairs` during FTS5 rescue in `run_resolve_refs`. | `record_core_citation_feedback` in `compile_run_shards` (recording `core_citation` + Option-C `parallel` verdicts) strictly after the `> 3%` Canary check. |

### 3. CLI Inspection & Historical Seeding (`scripts/pipeline_learning_cli.py`)

Operators can inspect status (`python scripts/pipeline_learning_cli.py --report`), ingest historical Canary-verified typo runs (`--ingest-typo-run local_db/runs/typo_pass_01`), or lock/suppress entries (`--pin`, `--revoke`) under separate `AGENTS.md` Rule 2 **data** commits (`local_db/pipeline_learning.json`). Offline regression tests in [tests/python/test_adaptive_learning.py](../../tests/python/test_adaptive_learning.py) validate store policies, hysteresis demotion, Canary aborts, CLI commands, and all `7` pipeline integrations.
