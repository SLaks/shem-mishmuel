# 48 — Stop-the-Line Red-Flag Pause, Loop Circuit Breakers & Root-Cause Rerun Protocol

## Summary

Adds an automated Stop-the-Line red-flag pause and circuit-breaker framework (`scripts/smlib/red_flags.py`) across ingestion, worker waves, stage verification gates, and agent skills. Whenever multiple similar errors, consecutive failures, high failure/rejection rates, zero-accept outcomes, or Canary decoy leaks occur during an import, the pipeline pauses immediately, writes a structured `<run_dir>/red_flag_pause.json` diagnostic report, exits with `EXIT_RED_FLAG_PAUSE` (`4`), and enforces the four-step Pause -> Investigate -> Fix -> Rerun workflow.

---

## Details

### 1. Problem & Motivation
- Previously, when a systemic bug affected an import (for example, a Dicta Nakdan outage/hint bug across segments, an upstream Sefaria rate-limit/cache defect, a broken worker prompt template causing identical validation errors across batches, or an overly strict filter rejecting an entire blind batch), pipeline scripts either kept looping through every remaining segment/chunk or exited with generic retry code `2`, encouraging repeated blind retries rather than halting to fix the root cause.

### 2. Core Primitives ([red_flags.py](../../scripts/smlib/red_flags.py))
- **`normalize_error_signature(raw_msg)`**: Collapses maamar/blind/self-ref/typo/RT/batch identifiers, long quoted strings, hex hashes, and numeric literals into canonical signatures so identical structural failures across distinct items cluster together.
- **`evaluate_stage_red_flags(...) -> RedFlagReport`**: Analyzes collected stage issues/errors, item counts, blind acceptance/rejection counts, Canary decoy counts, `SkipCounter` summaries, and `ProgressWatchdog` metrics against `RedFlagThresholds` (`similar_error_min_count = 3`, `failure_rate_threshold = 0.20` on `>= 3` items, `high_rejection_rate = 0.85` on `>= 10` decided items, `zero_accept_min_total = 5`, `canary_nonzero_pause = True`, `skip_cluster_min_count = 3`, `timeout_item_min_count = 2`, `slow_item_min_count = 5`).
- **`CircuitBreaker`**: Thread-safe runtime guard for long-running loops that trips immediately upon `consecutive_error_limit = 3` or `similar_error_min_count = 3` normalized errors (`record_success()` resets the consecutive streak).
- **`write_red_flag_pause_report(...)` / `clear_red_flag_pause_report(...)` / `format_red_flag_banner(...)`**: Atomically writes `<run_dir>/red_flag_pause.json`, records a `severity = "red_flag_pause"` entry to `local_db/logs/pipeline_issues.jsonl`, prints the 4-step Pause -> Investigate -> Fix -> Rerun banner, and clears stale pause reports once a rerun passes cleanly.

### 3. Pipeline Integration
- **Ingestion Circuit Breaker ([ingest_range.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py))**: Wraps Nakdan vocalization and threaded co-citation fetches with `CircuitBreaker`. When tripped, breaks early without caching half-completed chapters, cancels pending anchor futures, writes `red_flag_pause.json`, and exits with `4` (`EXIT_RED_FLAG_PAUSE`).
- **Mid-Wave Worker Pause ([run_batch_wave.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py))**: Replaces fire-all `pipeline()` execution with chunk-by-chunk monitoring. Halts before launching remaining chunks whenever a worker reports `status: "red_flag"`, `>= 2` failures occur in one chunk (`fail_pause_threshold`), or `>= 3` cumulative similar failures accumulate, emitting `paused_for_red_flags: true`, `remaining_batches`, and `red_flag_pause.json` (when `run_dir` is provided).
- **Stage Gate Integration ([verify_stage_outputs.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py))**: Routes all 13 stage gates (`ingest`, `author`, `blind`, `vague-author`, `vague-blind`, `selfref-author`, `selfref-blind`, `parallel-author`, `parallel-blind-s1`, `parallel-blind`, `typo-triage`, `typo-blind`, and scoped systemic issues in `post-merge`) through `_finalize_stage_red_flags(...)`. Isolated `1–2` item failures continue returning `2` with targeted retry batches; systemic red flags return `4` (or `3` when Canary false-accepts also breach the Canary gate). Supports `--ack-red-flags` strictly for verified post-investigation overrides.

### 4. Skills, Guidelines & Automated Tests
- Codified the Stop-the-Line Pause -> Investigate -> Fix -> Rerun protocol in [AGENTS.md](../../AGENTS.md), [shem-mishmuel-pipeline SKILL.md](../../.agents/skills/shem-mishmuel-pipeline/SKILL.md), [subagent-prompts.md](../../.agents/skills/shem-mishmuel-pipeline/references/subagent-prompts.md), [shem-mishmuel-python-dev SKILL.md](../../.agents/skills/shem-mishmuel-python-dev/SKILL.md), [smlib-api.md](../../.agents/skills/shem-mishmuel-python-dev/references/smlib-api.md), and [shem-mishmuel-nikud-review SKILL.md](../../.agents/skills/shem-mishmuel-nikud-review/SKILL.md).
- Added offline regression coverage in [test_red_flag_pause.py](../../tests/python/test_red_flag_pause.py) verifying signature clustering, `CircuitBreaker` early stop, `run_batch_wave.py` mid-wave halting, `ingest_range.py` exit code `4`, and `verify_stage_outputs.py` isolated-vs-systemic exit codes (`2` vs. `4`).
