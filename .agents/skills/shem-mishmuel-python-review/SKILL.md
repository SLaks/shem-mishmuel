---
name: shem-mishmuel-python-review
description: Lightweight fresh-subagent code reviewer for Python changes under `scripts/`, `.agents/skills/*/scripts/`, and `tests/python/`. Audits diffs for Pydantic v2 type safety (`smlib.schemas`), zero optional `=None` dependency parameters, generic registry/adaptive-learning dispatch, cache-epoch invalidation, blind-gate isolation, `smlib` reuse, O(N*M)/memory scalability, silent exceptions, `-O` safety, test isolation, and general code quality. Invoke in a fresh read-only `research` subagent after any non-trivial Python edit.
---

# Shem MiShmuel Python Code Review Checklist

Run this review in a **fresh read-only `research` subagent** (`invoke_subagent`) after every non-trivial Python change before final verification and commit. Inspect the actual diff (`git --no-pager diff <base>..HEAD` or unstaged `git --no-pager diff` plus newly added files) rather than relying on memory or summaries.

## Invocation & Anti-Hang Protocol

1. **Coordinator Watchdog (Mandatory)**: Immediately pair the `invoke_subagent` review call with a one-shot conditional timer `schedule(DurationSeconds=180, TimerCondition=<reviewer_conversation_id>, Prompt="Watchdog: check Post-Change Reviewer progress")` (which auto-cancels the instant the reviewer replies). If the timer fires, run `manage_subagents(Action="list")` + `manage_task(Action="list")`; if the reviewer is stuck (`waiting_for_dependents` or idle without output), immediately `kill` it and respawn a fresh reviewer (preferring `Model: "flash"` if an `inherit` reviewer stalled).
2. **Reviewer Anti-Hang Rules (Include in Every Review Prompt)**:
   - Never invoke interactive pagers: always pass `git --no-pager diff` (never bare `git diff`).
   - Always pass `WaitMsBeforeAsync: 10000` and `NotificationTimeoutSeconds: 60` on shell commands.
   - Never spawn nested subagents or background commands; complete directly and send the review via `send_message`.

## Review Rubric (Check Every Applicable Item)

0. **Type Safety (`smlib.schemas`), Required Dependency Parameters & Generic Registries (BLOCKING)**
   - **Strict `extra="forbid"` & Zero Raw Verdict/Domain Dict Lookups**: BLOCK any diff that reads or mutates blind verdicts, author decisions, citation zones, or girsa payloads via raw dict subscripts or `.get("verdict")` / `.get("accepted")` / `.get("blind_id")` instead of parsing through frozen Pydantic v2 models in `scripts/smlib/schemas.py` (`parse_verdict`, `try_parse_verdict`, `coerce_verdict`, `load_typed_verdicts_map`, `resolve_citation_mode_and_status`). Verify every new concrete `BaseModel` in `smlib.schemas` inherits `_StrictSchemaModel` (`extra="forbid"`), reserving `_ExtensibleSchemaModel` strictly for legacy audit payloads (`InternalBlindKeyEntry`, `AuditRecordEvaluation`, `AuditRecord`).
   - **No Optional `=None` Dependency Parameters & Zero Eager Path Defaults**: BLOCK any function or method signature introducing `=None` defaults on runtime dependencies (`sqlite_cur`, `sqlite_conn`, `con`, `audits_by_id`, `audits_doc`, `lic_resolver`, `resolver`, `confirmed_oral_uids`, `ctx`, `store`, `ctx_overrides`, `shingle_index`, `contextual_overrides`, `idf_cache`, `registry_doc`, `extra_audits`, `matcher`) AND BLOCK any eager module-constant `*_PATH`/`*_DIR` parameter defaults (require `*_path: Path | None = None` resolved at call time).
   - **No Hardcoded Zone Cue Sets or Branch Chains**: BLOCK any diff adding hardcoded `*_CUES` constants or `if z_kind == ...` dispatch chains in `citation_zone_matcher.py` instead of declarative `zone_rule` metadata in `local_db/authority_cues_registry.json`, `ZoneRegistry`, and the `"citation_zone"` `AdaptiveLearningStore` pipeline.

1. **Single Source of Truth (`scripts/smlib/`), Sibling-Pipeline Parity & Zero Duplication**
   - No new `def strip_nikud`, `def http_get_json`, `def http_post_json`, `def safe_slug`, or `def _effective_learning_path` outside `scripts/smlib/`.
   - No raw `.replace("ה'", "יהוה")`, ad-hoc `[\u0591-\u05C7]` regexes outside `smlib.hebrew_text`, inline proclitic char-set checks (`in "ובהלמשכד"`), or proclitic-enumerated stem sets/dicts; use `smlib.hebrew_norm` (`expand_divine_name`, `strip_proclitics`, `strip_proclitic_prefix`, `matches_with_proclitics`) and `smlib.hebrew_text.strip_diacritics()` / `norm_search_consonants()`. Pointed-Hebrew comparisons normalize combining marks via `smlib.hebrew_text.canonicalize_pointed_hebrew_key()`.
   - **Zero Wildcard Imports & Layering**: BLOCK any `from X import *` and any unexpected upward imports of top-level `scripts/*.py` modules (especially `hebrew_ref_data`) inside `scripts/smlib/`. Import static reference tables from `smlib.hebrew_ref_data` and JSON readers via `smlib.io.fast_loads`.
   - **Sibling-Pipeline Parity (Option C vs. Standalone)**: Verify every Option C script (`prepare_blind_batches.py`, `assemble_and_merge.py`, `build_compact_packets.py`) maintains strict gate parity with standalone citation scripts (`prepare_citation_blind_batches.py`, `merge_extracted_citations.py`): same `citation_scorer.should_auto_accept()` + `score_citation()` gates, same `>= 3` content-word anchor minimum (`extract_content_words`), same `chronology` (`POST_1926` / unattributed `acharonim_chassidus` in `opening`/`discourse` zones) exclusions, same coarse Tanach resolution (`is_coarse_tanach_ref` -> `resolve_coarse_tanach_ref`), and guaranteed `score_maamar_citations()` scoring before commit.
   - Corpus index/manifest/graph/shard commits go through `smlib.corpus_commit.rebuild_and_commit_corpus_indexes`; learning keys use `make_core_pair_key` (`=>`), `make_witness_upgrade_key`, and `resolve_learning_path`.
   - New or updated `smlib` helpers stay stdlib-first (Pydantic v2 in `smlib.schemas` and optional `orjson`/`httpx` in `io`/`net` only) and stay synchronized with `.agents/skills/shem-mishmuel-python-dev/references/smlib-api.md`.

2. **Cache Integrity, Epoch Invalidation, Cache-Path Parity & Network Safety**
   - Any persistent cache backed by `sefaria.sqlite` (IDF stats, typo/classical vocabulary, embedding matrices, Zohar bounds, `citation_rerank_cache`) keys on `get_sqlite_corpus_epoch(...)` + content/row/schema hashes (`RerankSliceKey.text_sha256`, `passage_embeddings_chunks` / `is_duplicate` counts) and skips shared production cache files (`sefaria_idf_stats.json`, `query_embedding_cache.sqlite`) when operating on non-default/temp DBs.
   - Health/audit scripts (`audit_corpus_health.py`) recognize **every** active cache layout produced by ingest/vocalization scripts (e.g., `sefaria_raw/nakdan/` chapter caches alongside legacy `nakdan_ktivmale_cache/`).
   - Every `.commit()` in corpus-writing modules calls `bump_sqlite_corpus_epoch(conn)` in the same function beforehand (matching `test_sqlite_corpus_commits_bump_corpus_epoch`).
   - No transient network/HTTP errors (`429`/`5xx`/timeouts/`status=0`) are negative-cached; HTTP `204 No Content` is handled without JSON decode errors; all `500 <= status < 600` responses retry cleanly.
   - Shared JSON stores written concurrently or across retries use `smlib.io.file_lock` (owner-verified cleanup) / `AdaptiveLearningStore.locked_update` + `atomic_write_json`.

3. **Blind-Gate, Scoping, Canary Parity & Stage-Isolation**
   - **Run-Dir Scoping Default**: Every CLI taking `--run-dir` that operates on `data/maamarim/` (`parallel_retriever.py`, `temporal_selfref_resolver.py`, etc.) defaults to scoping to `<run_dir>/range_plan.json` sections whenever `range_plan.json` exists, requiring explicit `--all-shards` for full-corpus sweeps and warning if 0 shards match (e.g. Step 6A invoked before Step 6 merge).
   - **Strict & Complete by Default (No Optional Strictness/Bypass Flags)**: Reject PRs that add optional strictness, completeness, bypass, or toggle CLI flags or boolean function parameters (`--no-*`, `--skip-*`, `--ignore-learning`, `--require-*`, `use_learning=...`, `use_dense=...`, `log_issues=...`) when the strict/complete/adaptive path should run unconditionally (only stage/mode selectors, `--dry-run`, offline vs. network `--fetch*`, `--run-dir` vs. `--all-shards`, explicit heavy SQLite compaction, or explicit ablation benchmarks warrant dual behavior).
   - **Stage Separation & Artifact Isolation**: Backfill or multi-pass retries archive prior pass artifacts (`parallel_pass_archive/`) without touching sibling stage keys (`blind_internal_key.json`, `authored/`). Two-stage blind workflows isolate Stage 1 and Stage 2 verdict/internal-key filenames. No stage duplicates retrieval/authoring owned by a dedicated downstream stage (`build_compact_packets.py` omits `c_pars` by default in favor of Step 6A `parallel_retriever.py`).
   - **Canary Class Parity & Downstream Verdict Respect**: Negative Canary Decoys match the `cls` / `connection_class` shape of real items in the batch (citation-only blind batches receive `cls: "cit"` decoys), and downstream assemblers (`assemble_and_merge.py`) check `blind_internal_key.json` / `deterministic_audits` instead of re-accepting routed `ov >= 0.85` items that `blind-mashgiach` rejected.
   - Destructive cleanups (such as deleting obsolete unresolved entries or stale cache keys) are deferred until after every merge/validation gate succeeds.
   - Iterative `topic_id` / `maamar_id` allocation preserves valid pre-existing IDs without allowing newly added items to collide with reserved IDs.
   - Self-reference and intra-sefer retrieval exclude self-loops (`uref == own_ref`) and preserve `forbid_window` / `seg_raw_sha256` invalidation checks.

4. **Scalability, Memory Bounds & Cross-Stage Model Reuse (9-Volume Headroom)**
   - No `O(N * M)` or `O(C^2)` inner linear substring/prefix loops over SQLite refs or topic clusters, no unchunked dynamic SQL `IN ({placeholders})` queries (always chunk in `<= 500` batches via `fetch_existing_refs` / `fetch_segments_map_by_refs` or `range(0, ..., chunk_sz)`), and no full-table `SELECT ... FROM segments` slurps into RAM when `search_segments_by_prefix`, SQLite B-tree range seeks (`sql_prefix_range`), or cursor iteration achieve exact parity. Use `get_segments_schema_meta(cur)` rather than repeated uncached `PRAGMA table_info(segments)` calls.
   - Heavy ML encoders (`ein-mishpat-ai-1.7b`, BEREL) persist hash-keyed caches across stages (`query_embedding_cache.sqlite`) and reuse prior-stage artifacts instead of cold-loading and re-encoding identical maamarim across disconnected scripts.
   - Bulk shard rewrites are content/hash-gated; multi-shard validators release full shard text payloads (`segments`, `source_nikud`) once per-shard checks complete.
   - Dense embedding caches use bounded LRU eviction and `float16` chunked matrix products; stream centroids exclude `shem_mishmuel_corpus` / `self` streams.

5. **Error Handling, `-O` Safety & Test Isolation**
   - No raw `assert` statements or raw `sqlite3.connect()` calls in production scripts; gates use `smlib.blind.gate` / `enforce_canary_gate`.
   - No silent single-statement `except Exception: pass` / `continue` swallowing errors without explicit exception tuples and logging (`log.debug` / `log.warning` / `SkipCounter`).
   - File globbing and verdict merges iterate deterministically (`sorted(...)` before retry overrides).
   - Tests run completely offline inside `TemporaryDirectory`, isolate `SM_ISSUES_LOG_PATH`, `learning_path`, `idf_cache_path`, and `sqlite_path`, and leave `data/`, tracked `local_db/`, and unrelated workspace files clean under `git status`.

6. **Corpus-Quality, Ref/Span & Post-Merge Invariant Hygiene**
   - Never slice Hebrew prose fields (`dibur_hamatchil_he`, `one_line_note_he`, `focus_quote_he`) with raw `[:40]` / `[:90]` / `[:120]`; always use `smlib.hebrew_text.trim_word_boundary()`.
   - Recompute `citation_highlighter.annotate_shard_citations(doc)` **after** any `citation_chain_builder` or `editorial_sync` pass (`pop("quote_spans", None)` must never leave verified citations unhighlighted), and ensure `score_maamar_citations()` + `POST_1926_ANACHRONISM` pruning/replacement run before commit.
   - Route `author_he` through `smlib.work_matcher.prefer_author_he()` so curated `works_registry` entries override generic SQLite placeholders (`"ראשונים / קבלה"`), guard against title-prefix homonym collisions (`Siftei Kohen on Torah` vs. Shach), strip `#<id>` Otzaria chunk IDs from `display_ref_he`, normalize 1-indexed Bavli amud refs (`normalize_bavli_amud_ref`), gate `verified_girsa_variant` to `direct_quote`/`composite_quote`, enforce bidirectional `mavo.kushyos` <-> `segments[].resolves_kushya_ids` sync, and snap `punct_edits` quotes away from mid-word Hebrew positions.
   - When auditing character offsets (`quote_spans`, `diyuk_span`) in pointed Hebrew, never count Unicode nikud codepoints manually—verify slices programmatically in Python.
   - Verify Laminar citation spans (zero partial crossing overlaps), `citation_graph.sqlite` mutations call `bump_sqlite_corpus_epoch()`, ambiguous-work disambiguation (`WorksRegistry`), and confirm any newly discovered Sefaria/export gaps are recorded in `docs/reports/sefaria-improvement-opportunities.md`.

## Required Output Format

Respond concisely using only directly observed `file:line` references from the diff or read files:

```markdown
Verdict: PASS | PASS WITH NITS | BLOCK

### Blocking Issues (must fix before commit/merge)
- [file:line] Brief description of bug, correctness gap, or invariant violation, plus concrete fix. (Write "None." if Verdict is not BLOCK.)

### Non-Blocking Nits
- [file:line] Minor cleanup, readability, or test-coverage suggestion. (Write "None." if none.)

### Scope Reviewed
- Files/commit range inspected and key invariants checked.
```
