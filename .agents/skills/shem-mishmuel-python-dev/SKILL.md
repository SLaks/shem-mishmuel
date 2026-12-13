---
name: shem-mishmuel-python-dev
description: Architecture, shared stdlib primitives (`scripts/smlib/`), cache-integrity contracts, `-O`-safe gate conventions, configuration dataclasses, legacy quarantine rules, and `unittest` regression patterns for Python tooling in the Shem MiShmuel repository. Activate whenever adding, refactoring, debugging, or reviewing Python scripts under `scripts/`, `.agents/skills/*/scripts/`, or `tests/python/`.
---

# Shem MiShmuel Python Development Guide

All pipeline and maintenance scripts under `scripts/` and `.agents/skills/shem-mishmuel-pipeline/scripts/` build on the shared stdlib-only `scripts/smlib/` package ([smlib API reference](./references/smlib-api.md)) and automated unit tests under `tests/python/`.

## Non-Negotiable Architecture Rules

1. **Always Reuse `scripts/smlib/` — Zero Duplicated Core Logic**
   - **Hebrew Diacritics & Normalization (`smlib.hebrew_text`, `smlib.hebrew_norm`)**: Always import `DIACRITICS_RE`, `strip_diacritics` (supports `strip_nun_hafukha=True`), `norm_search_consonants`, `clean_he` from `smlib.hebrew_text`, and unified normalization/stemming/acronym/gematria/Divine-Name/excerpt primitives (`expand_divine_name`) from `smlib.hebrew_norm` (backed by [web/matching-lexicon.json](../../../web/matching-lexicon.json)). Never define ad-hoc `[\u0591-\u05C7]` regexes, local `def strip_nikud(...)`, or raw `.replace("ה'", "יהוה")` (enforced by AST guards in `tests/python/test_watchdog_and_codebase_guards.py`).
   - **Sefer, Topic & Citation Matching (`smlib.work_matcher`, `smlib.topic_matcher`, `smlib.citation_matcher`, `smlib.works_registry`)**: Always route Sefer canonical keys/aliases/consistency guards through `smlib.work_matcher`, topic clustering/synonymy/Mashal motifs through `smlib.topic_matcher`, and quote expansion/overlap/calibrated dense thresholds (`calibrated_dense_min_score`) through `smlib.citation_matcher`. Never hardcode stale `e5-small` cosine thresholds (`0.64`–`0.72`) for `ein-mishpat` search paths.
   - **Atomic Writes, Locks, Slugs & SQLite Corpus Epoch (`smlib.io`)**: Use `atomic_write_json`, `atomic_write_text`, `atomic_replace_file`, `fast_loads`, `file_lock`, `safe_slug`, `hashed_slug`, and `open_sqlite(...)` (never call raw `sqlite3.connect` directly or define local `def safe_slug(...)` in production scripts). Every SQLite mutator inserting/updating/deleting `segments`, `external_segments`, or `shem_mishmuel_corpus` must call `bump_sqlite_corpus_epoch(conn)` right before `commit()`, and any cache derived from `sefaria.sqlite` must validate `get_sqlite_corpus_epoch(...)`.
   - **Logging & Issue Tracking (`smlib.logging_utils`)**: Use `get_logger(__name__)`, `SkipCounter`, and `record_pipeline_issue(...)` (honors `SM_ISSUES_LOG_PATH` env override for test isolation) to log recoverable anomalies to `local_db/logs/pipeline_issues.jsonl` instead of silent `except Exception: pass` / `continue` blocks.
   - **Network & Sefaria (`smlib.net`, `smlib.sefaria_client`)**: Use `http_get_json`, `http_post_json`, `http_get_json_data`, `http_post_json_data`, `http_get_status_json`, `http_post_status_json`, `HostRateLimiter`, and `SefariaClient`. Never define local `def http_get_json(...)` / `def http_post_json(...)` wrappers outside `scripts/smlib/`.
   - **Zero Hardcoded Word/Prefix Lists, Automatic Prefix Handling & Single Source of Truth**:
     - Never manually enumerate Hebrew proclitic-prefixed copies (`רש"י`/`ברש"י`/`וברש"י`/`כברש"י`, `חיות`/`וחיות`/`בחיות`, `בגור אריה`...) in JSON registries, collocation rules, or validator/trimming lists. Store strictly canonical prefix-free stems and match dynamically via `smlib.hebrew_norm` (`is_valid_proclitic_prefix`, `strip_proclitic_prefix`, `matches_with_proclitics`, `canonical_prefix_free_stem`, `deduplicate_proclitic_aliases`, and consonant-locked `point_proclitic_prefix`).
     - Never duplicate reference/locator/authority lexicons or era heuristics across scripts: derive book/tractate/commentator stems from `hebrew_ref_data` + `local_db/authority_cues_registry.json`, derive introducer detection from `merge_extracted_citations.is_leading_intro_token`, derive witness chronology (`chronology_tier` / `era_year`) from `smlib.chronology` + `smlib.works_registry`, and use SQLite IDF weighting + `citation_highlighter.aligned_anchor_bounds` for excerpt centering and quote boundary snapping.
     - Store systemic nikud collocation guardrails as consonant-locked declarative entries in `local_db/rabbinic_nikud_rules.json` (never growing imperative `if`-chains in Python), mine recurring unambiguous quotes automatically via `smlib.corpus_quote_memory`, and feed every pipeline's outcomes (including `nikud` bigram promotion and `core_citation` witness upgrades) back into `AdaptiveLearningStore` (`local_db/pipeline_learning.json`).
   - **Catalog, Batching & Commits (`smlib.catalog`, `smlib.batching`, `smlib.corpus_commit`, `smlib.adaptive_learning`)**: Import canonical taxonomy/metadata from `smlib.catalog` and `hebrew_ref_data.py` (via `hebrew_ref_resolver`), pack subagent batches with `pack_batches` (`hard_cap_bytes <= 46_080` so `read_file` never paginates; pass `item_counter` for nested passage envelopes), derive seeds with `derive_run_seed`, write both delta updates and full-range merges (`assemble_and_merge.py`) atomically via `commit_corpus_files` / `rebuild_and_commit_corpus_indexes` (content-gating changed shards and preserving prior `topic_id`s across incremental merges), and record post-Canary self-healing feedback strictly via `smlib.adaptive_learning` (`make_core_pair_key`, `make_witness_upgrade_key`, `resolve_learning_path`, `AdaptiveLearningStore`) without duplicating `_effective_learning_path` or `force_replay=True` bypasses.

2. **Safe Caching Contracts & Test Cache Isolation (Never Poison or Clobber Local Caches)**
   - **Never negative-cache transient failures**: Only cache HTTP `404`/`400`/`410`, explicit Sefaria/MediaWiki error/missing markers, or complete multi-part responses. Transient HTTP `429`/`5xx`, timeouts, `status == 0`, or omitted MediaWiki `revisions` must leave cache untouched.
   - **Verify completeness on multi-chapter fetches**: Multi-chapter works (e.g., Tanach books in `scripts/fetch_tanach_and_refs.py`) must verify every expected chapter before writing or trusting cache on read (`incomplete_tanach_book`).
   - **No default corrupt fallback values**: Do not invent synthetic defaults (`citation_completeness_96`, partial dummy URLs) when source metadata is missing.
   - **Never overwrite tracked production caches from non-default/test DBs**: When a loader/context (e.g., `CitationCorpusContext.from_sqlite`) takes a `sqlite_path`, skip reading or writing `DEFAULT_IDF_CACHE_PATH` (`local_db/sefaria_idf_stats.json`) whenever `Path(sqlite_path).resolve() != DEFAULT_SQLITE_PATH.resolve()` unless `idf_cache_path` was explicitly provided. Running tests must leave `git status` completely clean.
   - **Never bind patchable module paths as eager default arguments**: Avoid `def __init__(self, db_path: Path = DB_PATH)` on classes/functions whose module globals tests override via `mock.patch.object(..., "DB_PATH", ...)`. Use `db_path: Path | None = None` and resolve `DB_PATH` at call time, and pass `db_path=SQLITE_PATH` explicitly when calling across modules so Linux CI (where `local_db/sefaria.sqlite` is absent) never falls through to a missing production DB.

3. **Optimize-Safe (`python -O`) Verification Gates & Strict Validation**
   - **Never use raw `assert` in production scripts**: `python -O` strips all `assert` statements (enforced by Ruff `S101` and AST guard tests). Always call `smlib.blind.gate(...)` or `smlib.blind.enforce_canary_gate(..., min_decoys=...)`, which log to `pipeline_issues.jsonl` and raise `GateError`.
   - **Pause & Surface Systemic Red Flags (`smlib.red_flags`)**: Long-running import/processing loops and stage gates must use `CircuitBreaker` and `evaluate_stage_red_flags` (`EXIT_RED_FLAG_PAUSE = 4`, writing `<run_dir>/red_flag_pause.json`) so repeated similar errors or high failure/rejection rates halt execution immediately for root-cause repair instead of churning through broken batches.
   - **Fail loudly in schema validators**: Keep `validate_data.py`'s strict JSON Schema checks (`jsonschema` + `validate_against_schema` checks, `NODE_CATALOG` parity with `schema/toc.schema.json`, and `validate_graph_integrity` year parity across all `5` Beit Midrash Graph layers).

4. **CLI Hygiene, Run-Dir Auto-Scoping, Option-C/Standalone Parity & Legacy Quarantine**
   - **Require explicit `--run-dir` and default to run scoping**: Never add default historical run directories (e.g., old pilot paths); fail via `argparse` if `--run-dir` is omitted. When a `--run-dir` CLI scans `data/maamarim/` (`parallel_retriever.py`, `temporal_selfref_resolver.py`), default to scoping to `<run_dir>/range_plan.json` sections whenever present, requiring an explicit `--all-shards` flag for full-corpus sweeps.
   - **Preserve Option-C vs. standalone parity**: Keep Option C verification/assembly scripts (`prepare_blind_batches.py`, `assemble_and_merge.py`) strictly aligned with standalone scripts on `citation_scorer.should_auto_accept()`, `score_maamar_citations()`, coarse Tanach verse resolution (`is_coarse_tanach_ref`), and `POST_1926` / `>= 3` content-word guards.
   - **Externalize numeric thresholds**: Keep retrieval/embedding hyperparameters in frozen `@dataclass(frozen=True)` configs (`RetrievalConfig`, `EmbeddingSearchConfig`) rather than magic literals scattered in scoring loops. Keep `embedding_meta` synchronized when modifying `local_db/sefaria.sqlite` vectors (`--sync-meta`).
   - **Never import from `scripts/legacy/`**: Legacy pilot scripts (`assemble_corpus.py`, `build_local_db.py`, `enrich_and_repack.py`, `prepare_blind_packets.py`) are quarantined under `scripts/legacy/` (and destructive rebuilds require `--force`).

5. **Astral Toolchain (`uv`, `ruff`, `ty`), Testing & Pre-Commit Verification Gates**
   - ALWAYS manage `.venv` and dependencies (`pyproject.toml` / `uv.lock`) with `uv`, and ALWAYS execute every Python command via `uv run ...` — NEVER fall back to bare system `python`. Run `uv sync --locked` if `.venv` is missing or out of sync.
   - Place all Python unit/regression/property tests in `tests/python/` and keep them offline and independent of real `data/`, `local_db/sefaria.sqlite`, and `local_db/logs/pipeline_issues.jsonl` (`tests/python/conftest.py` and `tests/python/__init__.py` isolate `SM_ISSUES_LOG_PATH` automatically; use `tempfile.TemporaryDirectory` / `tmp_path` + `unittest.mock`; never call `asyncio.run()` in tests because the Windows sandbox blocks `ProactorEventLoop` `socketpair()`, so step coroutines with `.send(None)` or `mock.patch` instead).
   - Validate test shard/graph fixtures against real schemas in `schema/*.schema.json` using `validate_data.validate_against_schema` and preserve permanent AST/schema guards in `tests/python/test_watchdog_and_codebase_guards.py` and `hypothesis` invariants in `tests/python/test_property_invariants.py`.
   - Keep inline script `--self-test` entrypoints `-O`-safe and runnable via `tests/python/test_selftests_bridge.py`.
   - **Post-Change Fresh-Subagent Review**: After all non-trivial Python edits, launch a fresh read-only `research` subagent following [shem-mishmuel-python-review](../shem-mishmuel-python-review/SKILL.md) paired with a `180s` conditional `schedule(DurationSeconds=180, TimerCondition=<id>, Prompt=...)` watchdog (killing and respawning immediately if stuck in `waiting_for_dependents`) to check diffs before committing.
   - Before every Python/docs commit, run the full Astral + test verification suite inside `uv` with `NotificationTimeoutSeconds` set (`60–120s` lint/typecheck/docs, `300s` pytest/unittest) and confirm zero errors or failures (formatting included, matching `.github/workflows/python-tests.yml`):
     ```powershell
     uv sync --locked
     uv run ruff format --check
     uv run ruff check
     uv run ty check
     uv run pytest -n auto
     uv run python -m unittest discover -s tests/python
     uv run python -O -m unittest discover -s tests/python
     uv run python scripts/verify_docs.py
     ```

## Further Reference

- Exact `smlib` exports & signatures: [smlib-api.md](./references/smlib-api.md)
- Historical bug root causes and safeguards: [Engineering Fixes Index](../../../docs/engineering-fixes/INDEX.md)
