# 94. Multi-Core Python Parallelism, Cross-Segment MLM Batching, Tight Batch Packing & Token-Efficient Wave Orchestration

## Summary

Introduces a shared Windows-spawn-safe concurrency layer ([scripts/smlib/parallel.py](../../scripts/smlib/parallel.py)) and applies deterministic multi-core parallelism, batched dense embedding pre-warming, cross-segment neural mini-batching, concurrent corpus-index compilation with stage-invariant input-fingerprint skipping, tighter `<= 41.5–42 KB` subagent batch packing, and aligned `/compact`-vs-sub-agent orchestration guidance across the full import pipeline while preserving exact bit-for-bit output determinism.

## Details

### 1. Shared Windows-Spawn-Safe Concurrency Layer (`smlib.parallel`)
- Added [scripts/smlib/parallel.py](../../scripts/smlib/parallel.py) (exported in [scripts/smlib/__init__.py](../../scripts/smlib/__init__.py) and documented in [smlib-api.md](../../.agents/skills/shem-mishmuel-python-dev/references/smlib-api.md)):
  - `resolve_sqlite_file_path(conn)` inspects `PRAGMA database_list` so `:memory:` test databases stay in-process while file-backed SQLite databases safely open per-worker `readonly=True` connections.
  - `resolve_worker_count(item_count, *, cap=8, min_items=4, max_workers=None)` enforces small-workload serial fallback (zero spawn overhead in unit tests and tiny runs), bounds process pools to available CPU cores and `cap`, and honors `SM_MAX_WORKERS` for deterministic serial parity verification.
  - `run_process_map(...)`, `run_thread_map(...)`, and `run_named_tasks(...)` preserve exact input/key ordering, cancel remaining futures cleanly on failure, and never swallow exceptions.

### 2. Nine Deterministic Python Pipeline Speedups
1. **Packet Building ([build_compact_packets.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py))**:
   - Parallelizes uncached `split_units` across `ProcessPoolExecutor` (`cap=8, min_items=4`) with per-worker `readonly=True` `sefaria.sqlite` connections (`_init_packet_worker` + `atexit` cleanup) and parent-process atomic `packet_cache/` writes.
   - Reuses the single `czm.tokenize_raw` + `czm.partition_citation_zones` analysis computed during citation extraction to attach `_seg_tokens_dump`, `_split_hints`, and `_toks_compact`, eliminating the duplicate second tokenization pass in `main()` (while preserving `--repack-only` fallback).
2. **Multi-Channel Parallel Retrieval ([parallel_retriever.py](../../scripts/parallel_retriever.py))**:
   - Retains batched dense query encoding (`encode_queries` + `search_dual_dense_batch`) in the parent process, then fans out per-maamar 8-channel SQLite/CPU scoring, prefiltering, enrichment, and MMR slate selection across `ProcessPoolExecutor` (`cap=8, min_items=4`) with local read-only SQLite connections and per-worker `embedded_keys` / `SourceLicenseResolver` initialization.
3. **Rabbinic Nikud & Homograph Repair ([repair_nikud_and_homographs.py](../../scripts/repair_nikud_and_homographs.py))**:
   - Parallelizes shard-independent Layers 1–3 (`run_layers_1_to_3`) and post-merge citation/shingle/collocation overlays (`cmd_overlay_only`) via `ProcessPoolExecutor` (`cap=8, min_items=4`) with per-worker read-only SQLite + cached Tanach shingle/shadow-idiom indexes; the parent merges `shard_state`, `stats`, and `provenance_out` in sorted shard order and performs all atomic disk writes.
4. **External Source Fetching & Matching ([external_source_resolver.py](../../scripts/external_source_resolver.py))**:
   - Parallelizes `--fetch-only` Sefaria search-wrapper queries (`cap=6`), Dicta ZIP downloads (`cap=6`), Otzaria raw GitHub downloads (`cap=6`), and the 4 distinct open-corpus hosts (`benyehuda`, `opensiddur`, `daat`, `chabadlibrary`) via `ThreadPoolExecutor` sharing `smlib.net.HostRateLimiter`.
   - Batch pre-warms `local_db/query_embedding_cache.sqlite` once before Step 4c in `--apply`, and fans out large unresolved batches (`>= 16` items) across a memory-bounded `ProcessPoolExecutor` (`cap=3`) with per-worker `readonly=True` `LocalMultiProviderMatcher`.
5. **Authority Cue Dense Batch Pre-Warm ([authority_cue_scanner.py](../../scripts/authority_cue_scanner.py))**:
   - Splits `scan_uncovered_cues` into Pass 1 (collect uncovered clauses) -> single batched `se.encode_queries()` pre-warm into `query_embedding_cache.sqlite` -> Pass 2 (deterministic candidate resolution), replacing one-by-one PyTorch forward passes with instant SQLite cache hits.
6. **Citation Expounder Stage 0 ([citation_expounder_pipeline.py](../../scripts/citation_expounder_pipeline.py))**:
   - Splits `run_stage0` into parallel per-shard read-only extraction (`ProcessPoolExecutor`, `cap=8, min_items=4`, opening both `sefaria.sqlite` and `citation_graph.sqlite` with `readonly=True`) returning pure node/edge/phrase payloads, followed by a single-writer parent SQLite upsert + angle clustering + epoch-bumped commit.
7. **Corpus Validation ([validate_data.py](../../scripts/validate_data.py))**:
   - Extracts `_validate_single_shard` and runs per-shard JSON Schema + semantic checks across `ProcessPoolExecutor` (`cap=8, min_items=8`), keeping ToC, duplicate-ID, reverse-source, graph, sharded-index, and scale-budget checks in the parent in exact ToC order.
8. **Cross-Segment MLM Mini-Batching ([detect_typos.py](../../scripts/detect_typos.py))**:
   - Refactors `score_mlm_logodds_for_segment` and `_run_mlm_on_shards` onto shared `_collect_mlm_pending_for_segment` + `_score_mlm_pending_items`, pooling candidate targets across all scoped segments, sorting globally by context length, and running `batch_size=32` mini-batches under `torch.inference_mode()` (matching `_run_berel_on_shards`).
9. **Concurrent Corpus Commit & Stage-Invariant Fingerprints ([corpus_commit.py](../../scripts/smlib/corpus_commit.py))**:
   - Executes independent read-only Wave A builders (`sources`, `unresolved`, `audits`, `graph`, `collective_motifs`, `concordance`, `cross_year`, `biurei_musagim`, `era_and_lineage`, `licenses`), Wave B builders (`kushya`, `topology`, `section_details`, `graph_pillars`), and post-commit `local_db/` refreshers concurrently via `run_named_tasks` (`ThreadPoolExecutor`) while assembling `index_writes` in identical canonical order.
   - Persists per-index SHA-256 input fingerprints to gitignored `local_db/index_build_fingerprints.json` (added to [.gitignore](../../.gitignore)) so `parallel_merge` and `rashei_tevos` commits skip rebuilding provably invariant indexes (`concordance_terms`, `biurei_musagim`, `era_and_lineage`, `collective_motifs`, `unresolved_sources`) when inputs are unchanged.

### 3. Tight Batch Packing (`<= 41.5–42 KB`) & Token-Efficient Orchestration Guidance
- Audited and tightened `smlib.batching.pack_batches` limits across 5 batch generators to minimize cold-start subagent initializations while staying strictly `< 46,080` bytes:
  - [select_and_prepare_vague_blind.py](../../scripts/select_and_prepare_vague_blind.py): `MAX_AUTHOR_BATCH_BYTES` `32,000 -> 41,500` (`max_bytes=44,800`, `min_tail_items=3`).
  - [repair_rashei_tevos.py](../../scripts/repair_rashei_tevos.py): switched `rtbatch_*.json` from indented `36,000`-byte JSON to compact JSON (`indent=None`) at `target_bytes=41,500`, `max_bytes=44,800`, `hard_cap_bytes=46,080`, `min_tail_items=3`.
  - [temporal_selfref_resolver.py](../../scripts/temporal_selfref_resolver.py): `max_author_batch_bytes` `36,000 -> 41,500` (`max_bytes=44,800`, `min_tail_items=3`).
  - [detect_typos.py](../../scripts/detect_typos.py): `tbatch_*` (`36,000 -> 41,500`, `max_items 28 -> 36`) and `tbbatch_*` (`36,000 -> 41,500`, `max_items 26 -> 30`, `max_bytes=44,800`).
  - [authority_cue_scanner.py](../../scripts/authority_cue_scanner.py): raised `min_tail_items` `2 -> 3` at `41,500` / `44,800`.
- Updated [AGENTS.md](../../AGENTS.md) Rule 5 and [SKILL.md](../../.agents/skills/shem-mishmuel-pipeline/SKILL.md) with the aligned token-efficiency rules: prefer `/compact` over spawning a new agent at major phase transitions, never spawn sub-agents for 1–3 turn lookups, reserve `research` (`flash`) sub-agents for bulky mid-import diagnostics and diff reviews, overlap disjoint read-only post-merge waves (`Step 6B + 6D + 6E`), and pack batches tightly to `<= 41.5–42 KB`.

### 4. Verification
- Added offline regression & Windows-spawn parity coverage in [tests/python/test_parallel_pipeline_speedups.py](../../tests/python/test_parallel_pipeline_speedups.py) verifying exact serial-vs-parallel parity across `smlib.parallel`, `build_compact_packets`, `parallel_retriever`, `repair_nikud_and_homographs`, `citation_expounder_pipeline`, `validate_data`, `detect_typos` batched MLM, `authority_cue_scanner` dense pre-warm, `corpus_commit` concurrent/fingerprint builds, and tight batch packing.
