# 30 — Watchdog Hang Detection, Self-Healing Deadlines & Codebase-Wide Sibling Hardening

- **Category**: Token Economics, Pipeline Safeguards & Engineering Workflow
- **Key Files**: [scripts/smlib/watchdog.py](../../scripts/smlib/watchdog.py), [scripts/external_source_resolver.py](../../scripts/external_source_resolver.py), [scripts/citation_zone_matcher.py](../../scripts/citation_zone_matcher.py), [scripts/authority_cue_scanner.py](../../scripts/authority_cue_scanner.py), [scripts/verify_and_resolve_extractions.py](../../scripts/verify_and_resolve_extractions.py), [scripts/parallel_retriever.py](../../scripts/parallel_retriever.py), [.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py), [scripts/repair_rashei_tevos.py](../../scripts/repair_rashei_tevos.py), [scripts/validate_batch.py](../../scripts/validate_batch.py), [tests/python/test_watchdog_and_codebase_guards.py](../../tests/python/test_watchdog_and_codebase_guards.py)

---

## Summary

A post-mortem audit of the end-to-end *Parshat Miketz* pipeline run (`126.7M` total tokens across `1,058` LLM calls; `210` validated shards) isolated five silent-hang and sibling-correctness gaps across the Python codebase: (1) buffered/unmonitored long loops (`external_source_resolver.py`, `fetch_vague_sefaria_candidates.py`, `citation_zone_matcher.py`, `build_compact_packets.py`) without per-item deadlines or periodic progress heartbeats; (2) sibling FTS5 citation queries lacking `word_count <= 2500` mega-blob guards and `shem_mishmuel` self-citation exclusions; (3) assembly-time `sub_segments` splits occasionally crossing citation anchors; (4) `validate_batch.py --kind rtbatch` rejecting dict-wrapped batch files; and (5) `repair_rashei_tevos.py --prepare-batches` re-disambiguating all `670` corpus items instead of reusing persisted contextual overrides incrementally. We introduced `smlib.watchdog.ProgressWatchdog` with self-healing per-item deadlines and flushed heartbeats, fixed all sibling scripts uniformly, and added both behavioral and static codebase regression guards.

---

## Details

### 1. Hang Detection & Self-Healing (`scripts/smlib/watchdog.py`)

- Added pure-stdlib `ProgressWatchdog` and `WatchdogTimeoutError` exported via `smlib.watchdog`:
  - **Flushed Non-TTY Heartbeats**: Emits `flush=True` progress lines (`[stage] done/total | rate it/s | elapsed Ns | ETA Ns`) on the first item, last item, and every `heartbeat_s` seconds (default `15s`) so background Windows command logs never appear silently hung for minutes.
  - **Slow-Item Warnings & Self-Healing Timeouts**: Logs structured warnings when an item exceeds `warn_item_s`, and provides `check_item_deadline()` (returning `True` on `max_item_s` overrun and logging once per item, or raising `WatchdogTimeoutError` if strict) so inner scans bail cleanly with their best-so-far candidate instead of stalling for hours.
- Wired `ProgressWatchdog` and flushed prints into:
  - `citation_zone_matcher.scan_fts_candidates_in_segment()` (`max_segment_seconds=12.0`).
  - `external_source_resolver.LocalMultiProviderMatcher.resolve()` Step 4(b) (`max_resolve_seconds=15.0`) and `run_apply()` (`warn_item_s=10.0`).
  - `fetch_vague_sefaria_candidates.py` Step 3 concurrent text fetching (`heartbeat_s=15.0`, `flush=True`).
  - `build_compact_packets.py` unit assembly loop (`heartbeat_s=10.0`, `warn_item_s=15.0`).
  - `parallel_retriever.py` retrieval summary prints (`flush=True`).

### 2. Sibling FTS5 Guards, Sub-Segment Alignment & Batch Tooling

- **FTS5 Mega-Blob & Self-Citation Parity**: Added `s.word_count <= 2500`, `shem_mishmuel` / `Shem MiShmuel%` self-row exclusions, and `len(he_text) <= 20000` checks consistently across `assemble_and_merge.py` (line ~830), `authority_cue_scanner.py` (lines 633, 638), `verify_and_resolve_extractions.py` (line ~578), and `parallel_retriever.py` (`bm25_hybrid` & `_score_opening_anchor_channel`).
- **Assembly-Time `sub_segments` Citation Alignment**: Added `_align_sub_segments_to_citations()` in `assemble_and_merge.py` (invoked both after `built_citations` in `compile_run_shards()` and before `annotate_shard_citations()` in `upgrade_and_rebuild_global_indexes()`) so any `sub_segments` boundary falling inside a `source_anchor` or `extra_anchors` span shifts cleanly to whitespace outside the citation without dropping text.
- **Worker Self-Check & Incremental Rashei Tevos**:
  - Updated `validate_batch.py` so `--kind rtbatch` unwraps top-level `{"items": [...]}` input batches automatically (`wrapper_key="items"`).
  - Updated `rashei_tevos_resolver.py` (`'דר"ה'` options include `'דרב הונא'`) and made `repair_rashei_tevos.py --prepare-batches` incremental by default (skipping `maamar_id:seg_index:char_start:abbr` keys already saved in `local_db/rashei_tevos_contextual_overrides.json`, with `--rebuild-all` opt-in and additive merge in `run_apply()`).

### 3. Automated Regression & Static Guards

- Added [tests/python/test_watchdog_and_codebase_guards.py](../../tests/python/test_watchdog_and_codebase_guards.py) verifying `ProgressWatchdog`, `validate_batch.py --kind rtbatch`, `_align_sub_segments_to_citations()`, incremental `repair_rashei_tevos`, plus static codebase scans enforcing sanitized canary `audit_id` slugs, FTS5 mega-blob / self-citation guards, and `ExitStack`/`open_sqlite` resource-scope integrity across all active scripts.
- **SQLite / `ExitStack` Lifecycle Hardening**: Extended premature-closing `with ExitStack()` / `open_sqlite()` blocks across `fetch_vague_sefaria_candidates.py`, `merge_vague_citations.py`, `authority_cue_scanner.py` (`prepare_cue_blind` and `merge_cue_rescan`), `ingest_otzaria_parallels.py`, `prepare_citation_batches.py`, `sefaria_export_ingester.py`, and `verify_and_resolve_extractions.py` so connections, cursors, and multi-provider matchers stay open for their full loop lifetime, enforced permanently by `test_no_premature_exitstack_or_sqlite_close_before_use`.
