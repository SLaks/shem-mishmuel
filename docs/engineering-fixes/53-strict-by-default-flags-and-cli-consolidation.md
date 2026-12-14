# 53 — Strict-by-Default Flags, Unconditional Completeness Gates & CLI Consolidation

## Summary

Eliminates ~35 redundant strictness, completeness, bypass, and toggle CLI flags plus internal boolean opt-out parameters across `scripts/smlib/`, `.agents/skills/shem-mishmuel-pipeline/scripts/`, and `scripts/`, making full verification, editorial sync, adaptive learning, SQLite maintenance, and multi-channel heuristics unconditional. Permanent AST guards in [test_watchdog_and_codebase_guards.py](../../tests/python/test_watchdog_and_codebase_guards.py), `AGENTS.md`, and `.agents/skills/` enforce avoiding optional strictness/bypass flags in future code unless dual behavior is genuinely required.

## Details

### Motivation & Triage Criteria

Over multiple pipeline iterations, safety checks, learning hooks, post-merge gates, and ML enhancers accumulated opt-in (`--require-*`, `--use-*`, `--crop-lines`, `--vocalize-suggestions`, `--scope-to-run`, `--sweep`) or opt-out (`--no-*`, `--skip-*`, `--ignore-learning`, `--force-replay`) toggles whose non-strict defaults risked silent under-verification when omitted. Each candidate CLI flag and boolean parameter was triaged against one rule: remove unless there is a genuine operational need for both behaviors.

Retained dual-behavior controls are strictly limited to:
- **Stage/mode selectors** (`--stage`, `--kind`, `--mode`, `--retrieve` / `--merge`, `--report` / `--apply`, `--prepare-*`).
- **Dry-run & explicit safety acknowledgments** (`--dry-run`, `--apply`, `--force`, `--backfill-zero-parallels`, `--force-reauthor`, `--ack-red-flags`).
- **Offline vs. network boundary separation** (`--fetch*`, `--download-model`, `--offline`).
- **Run-dir auto-scoping vs. full-corpus sweeps** (`--run-dir` auto-scoping from `range_plan.json` unless `--all-shards`).
- **Expensive DB compaction & ablation benchmarks** (`--vacuum`, `--optimize-fts`, `--fts-merge-pages`, `--analysis-limit`, `eval_parallel_recall.py --no-dense`).
- **Legacy `data/` CI compatibility on `validate_data.py`**: `--strict-editorial` and `--strict-status-lattice` stay opt-in only on global `validate_data.py` so `.github/workflows/deploy-pages.yml` passes while existing historical shards are backfilled; `verify_stage_outputs.py --stage post-merge` now enforces both unconditionally on every run's shards.

### Unconditional Guarantees by Subsystem

- **`verify_stage_outputs.py`, `run_batch_wave.py` & `build_compact_packets.py`**:
  - `verify_stage_outputs.py --stage post-merge` unconditionally checks vague pass, typo pass, selfref pass, discharged obligations (`authority_cue_scanner` / `obligation_ledger`), `verify_segment_editorial_parity`, and `check_status_lattice` across run shards (removing `--require-vague-pass`, `--require-typo-pass`, `--require-selfref-pass`, `--require-obligations-discharged`, `--no-log`, and `log_issues`; test isolation uses `SM_ISSUES_LOG_PATH`).
  - `run_batch_wave.py` always verifies output files exist and parses non-empty JSON for `"ok"` workers (`missing_output` status otherwise) and clamps `fail_pause_threshold >= 1`.
  - `build_compact_packets.py` removes `--include-c-pars` and dead `_fallback_tfidf_parallels`.
- **`scripts/smlib/` Core Modules**:
  - `corpus_commit.rebuild_and_commit_corpus_indexes`: unconditionally runs `sync_shard_editorial(doc, create_if_missing=True)` on changed shards and verifies citation audits whenever `audits_doc` is passed.
  - `audits_store`: `load_audits_doc` raises `FileNotFoundError` when missing; sharded writes always drop the legacy monolith.
  - `sefaria_client.SefariaClient`: always enforces `verify_title_match`.
  - `blind.inject_canary_decoys`: always shuffles real + decoy items.
  - `topic_matcher.cluster_topics`: always preserves valid prior `topic_id`s.
  - `adaptive_learning` & `collective_motifs`: always load/update learning when `resolve_learning_path(run_dir, ..., repo_root=ROOT)` resolves inside the repo (automatically isolating outside-repo temp test dirs to `None`) and keep per-run feedback idempotent (`force_replay` removed).
  - `io.optimize_sqlite`: always drops redundant indexes, runs `ANALYZE` + `PRAGMA optimize`, and checkpoints the WAL (`TRUNCATE`).
- **Standalone & Auto-Detected Scanners/Resolvers (`scripts/`)**:
  - `detect_typos.py` unconditionally runs line cropping, BERURIA MLM scan (failing with an actionable `--download-model` error if uncached unless mocked in tests via `mlm_hits_override`), and Dicta Nakdan fallback during `--apply`; `--download-model` downloads both BEREL 3.0 and BERURIA.
  - `authority_cue_scanner.py` and `repair_rashei_tevos.py` automatically activate dense E5 (`semantic_embeddings.has_embeddings`) and cached HF encoders (`sefaria_nlp.is_model_cached`) when available.
  - `parallel_retriever.py` (`--retrieve` always `require_embeddings=True`, `strict_prefilter=True`) and `temporal_selfref_resolver.py` auto-scope via `range_plan.json` unless `--all-shards`; `extract_vague_refs.py`, `external_source_resolver.py`, `resolve_unresolved_citations.py`, `rebuild_matching_indexes.py`, `repair_editorial_punct.py`, `sefaria_export_ingester.py`, `semantic_embeddings.py`, `clean_corpus_glosses.py`, `ingest_user_report.py`, `validate_data.py`, `citation_highlighter.py`, and `repair_nikud_and_homographs.py` enable all completeness and repair channels unconditionally.

### Regression & Static Enforcement

- Updated test suites across `tests/python/` (preserving `eval_parallel_recall.py --no-dense` ablation and adding coverage for `missing_output` detection and unconditional `scan_post_merge` editorial-parity failure).
- Added `TestStaticCodebaseGuards.test_no_forbidden_optional_strictness_or_bypass_cli_flags` in [test_watchdog_and_codebase_guards.py](../../tests/python/test_watchdog_and_codebase_guards.py) to block re-introducing any of the removed CLI flags across `scripts/` and `.agents/skills/*/scripts/`.
- Updated `AGENTS.md`, `shem-mishmuel-python-dev` (`SKILL.md` + `smlib-api.md`), `shem-mishmuel-python-review`, and `shem-mishmuel-pipeline`.
