# Pipeline Accuracy, Coverage & Workflow Fan-Out Improvements

## Summary

Implements the remaining prioritized process improvements identified in the Parshat Miketz post-mortem across Accuracy, Coverage, and Token Efficiency:

1. **Accuracy — Automatic Homograph & Citation Overlay at Assembly Time**: `.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py` now runs `repair_nikud_and_homographs.apply_post_merge_overlay_to_doc()` automatically during both `compile_run_shards()` and `upgrade_and_rebuild_global_indexes()` (before replaying higher-priority `local_db/nikud_contextual_overrides.json`), eliminating known homograph traps such as `חוֹשֵׂךְ` -> `חוֹשֶׁךְ` immediately on newly ingested parshiyot.
2. **Coverage — Early Pre-Merge Rashei Tevos Audit & Zero-Parallel Fallback**: `scripts/repair_rashei_tevos.py --audit --run-dir <run>` audits raw segments from `split_units.json` or `range_plan.json` + `local_db/sefaria_raw/` right after Step 2 ingest before Step 6 merge. `scripts/parallel_retriever.py` automatically widens `strict_prefilter=False` for any maamar yielding `0` candidates, adds `--scope-to-run` for targeted `--backfill-zero-parallels` recovery, and prints actionable backfill commands in `cmd_merge()` when any shard remains at `0` parallels.
3. **Token Efficiency — Single-Wakeup `run_workflow` Wave Driver**: Adds `.agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py` for homogeneous fan-out stages (`split`, `option_c`, `parallel`, `parallel_blind_s1`, `parallel_blind_s2`, `blind`, `vague_author`, `vague_blind`, `typo_triage`, `typo_blind`, `rtbatch`), reducing coordinator wakeups from once per worker (`122` wakeups in Miketz) to once per wave.

---

## Details

### 1. Assembly-Time Sefaria Overlay & Homograph Guardrails (`repair_nikud_and_homographs.py`, `assemble_and_merge.py`)

- Updated `apply_post_merge_overlay_to_doc(doc, sqlite_cur)` and `_fetch_citation_source_text(cit, sqlite_cur)` in [scripts/repair_nikud_and_homographs.py](../../scripts/repair_nikud_and_homographs.py) to tolerate `sqlite_cur=None` and missing `segments`/`external_segments` tables gracefully in offline or minimal unit-test environments while still running all deterministic collocation/homograph rules (`apply_collocation_guardrails()`).
- Wired `rnh.apply_post_merge_overlay_to_doc()` into both `compile_run_shards()` and `upgrade_and_rebuild_global_indexes()` in [assemble_and_merge.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py) right before `dt.apply_persisted_nikud_overrides_to_shard()`, ensuring deterministic overlays protect newly assembled shards without overriding curated contextual overrides.

### 2. Pre-Merge `--run-dir` Audit (`repair_rashei_tevos.py`)

- Extracted `_scan_units_into_inventory(units)` in [scripts/repair_rashei_tevos.py](../../scripts/repair_rashei_tevos.py) so `collect_corpus_inventory()` and the new `collect_run_inventory(run_dir)` share identical gershayim/geresh classification logic.
- Added `--run-dir <path>` to `repair_rashei_tevos.py --audit`, reading either `<run_dir>/split_units.json` or `<run_dir>/range_plan.json` + HTML-cleaned `local_db/sefaria_raw/shem_mishmuel_<sec>_text.json` chapters.
- Documented the early audit step right after `verify_stage_outputs.py --stage ingest` in [SKILL.md](../../.agents/skills/shem-mishmuel-pipeline/SKILL.md) and [AGENTS.md](../../AGENTS.md).

### 3. Zero-Parallel Coverage Safeguards (`parallel_retriever.py`)

- In `retrieve_candidates_for_units()` inside [scripts/parallel_retriever.py](../../scripts/parallel_retriever.py), when `strict_prefilter=True` filters out every candidate for a maamar (`selected == []` and `pool` non-empty), the loop automatically falls back for that single maamar with `strict_prefilter=False` and `target_k=max(target_k, 10)` and logs a `[prefilter-fallback]` diagnostic.
- Added `--scope-to-run` to `cmd_retrieve()` (using `_load_run_section_ids(run_dir)` from `range_plan.json`) and a post-merge diagnostic in `cmd_merge()` listing any zero-parallel shards and the exact `--backfill-zero-parallels --scope-to-run` backfill command.

### 4. Single-Wakeup `run_workflow` Fan-Out (`run_batch_wave.py`)

- Added [run_batch_wave.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py) with `map_batch_to_out_file()`, `chunk_list()`, and `async def _execute_wave()` compatible with `run_workflow` (`parallel`, `pipeline`, `phase`, `agent`, `log`, top-level `await`).
- Substitutes `{IN_FILE}`, `{OUT_FILE}`, and `{VALIDATE_KIND}` into any golden worker prompt template, skips batches whose non-empty outputs already exist when `skip_existing=True`, and chunks waves at `chunk_size=15` (configurable).

### 5. Verification

- Added unit tests in [tests/python/test_watchdog_and_codebase_guards.py](../../tests/python/test_watchdog_and_codebase_guards.py) covering offline `apply_post_merge_overlay_to_doc()` homograph repair, `repair_rashei_tevos.py --audit --run-dir`, zero-candidate strict-prefilter fallback in `parallel_retriever.py`, `map_batch_to_out_file()` output mapping, and `PyCF_ALLOW_TOP_LEVEL_AWAIT` compilation of `run_batch_wave.py`.
- Verified with `uv run python -m unittest discover -s tests/python`, `uv run python -O -m unittest discover -s tests/python`, and `uv run python scripts/verify_docs.py`.
