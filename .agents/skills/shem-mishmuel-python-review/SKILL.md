---
name: shem-mishmuel-python-review
description: Lightweight fresh-subagent code reviewer for Python changes under `scripts/`, `.agents/skills/*/scripts/`, and `tests/python/`. Audits diffs for Debate #1/#2 reliability, cache-epoch invalidation, blind-gate isolation, `smlib` reuse, O(N*M)/memory scalability, silent exceptions, `-O` safety, test isolation, and general code quality. Invoke in a fresh read-only `research` subagent after any non-trivial Python edit.
---

# Shem MiShmuel Python Code Review Checklist

Run this review in a **fresh read-only `research` subagent** (`invoke_subagent`) after every non-trivial Python change before final verification and commit. Inspect the actual diff (`git diff <base>..HEAD` or unstaged `git diff` plus newly added files) rather than relying on memory or summaries.

## Review Rubric (Check Every Applicable Item)

1. **Single Source of Truth (`scripts/smlib/`) & Zero Duplication**
   - No new `def strip_nikud`, `def http_get_json`, `def http_post_json`, `def safe_slug`, or `def _effective_learning_path` outside `scripts/smlib/`.
   - No raw `.replace("ה'", "יהוה")` or ad-hoc `[\u0591-\u05C7]` regexes; use `smlib.hebrew_norm.expand_divine_name()` and `smlib.hebrew_text.strip_diacritics()` / `norm_search_consonants()`.
   - Corpus index/manifest/graph/shard commits go through `smlib.corpus_commit.rebuild_and_commit_corpus_indexes`; learning keys use `make_core_pair_key` (`=>`), `make_witness_upgrade_key`, and `resolve_learning_path`.
   - New or updated `smlib` helpers stay stdlib-only and stay synchronized with `.agents/skills/shem-mishmuel-python-dev/references/smlib-api.md`.

2. **Cache Integrity, Epoch Invalidation & Network Safety**
   - Any persistent cache backed by `sefaria.sqlite` (IDF stats, typo/classical vocabulary, embedding matrices, Zohar bounds) keys on `get_sqlite_corpus_epoch(...)` + row/schema hashes and skips shared production cache files when operating on non-default/temp DBs.
   - Any script or helper that inserts, updates, or deletes rows in `segments`, `external_segments`, or `shem_mishmuel_corpus` calls `bump_sqlite_corpus_epoch(conn)` before `commit()`.
   - No transient network/HTTP errors (`429`/`5xx`/timeouts/`status=0`) are negative-cached.
   - Shared JSON stores written concurrently or across retries use `smlib.io.file_lock` + `atomic_write_json`.

3. **Blind-Gate, Canary & Identity Isolation**
   - Two-stage blind workflows isolate Stage 1 and Stage 2 verdict/internal-key filenames so earlier verdicts are never overwritten or treated as Stage 2 judges.
   - Destructive cleanups (such as deleting obsolete unresolved entries or stale cache keys) are deferred until after every merge/validation gate succeeds.
   - Iterative `topic_id` / `maamar_id` allocation preserves valid pre-existing IDs without allowing newly added items to collide with reserved IDs.
   - Self-reference and intra-sefer retrieval exclude self-loops (`uref == own_ref`) and preserve `forbid_window` / `seg_raw_sha256` invalidation checks.

4. **Scalability & Memory Bound Discipline (9-Volume Headroom)**
   - No `O(N * M)` or `O(C^2)` inner linear substring/prefix loops over SQLite refs or topic clusters when prefix sets, SQLite B-tree range seeks, or inverted token/stem buckets achieve exact parity.
   - Bulk shard rewrites are content/hash-gated; multi-shard validators release full shard text payloads (`segments`, `source_nikud`) once per-shard checks complete.
   - Dense embedding caches use bounded LRU eviction and `float16` chunked matrix products; stream centroids exclude `shem_mishmuel_corpus` / `self` streams.

5. **Error Handling, `-O` Safety & Test Isolation**
   - No raw `assert` statements or raw `sqlite3.connect()` calls in production scripts; gates use `smlib.blind.gate` / `enforce_canary_gate`.
   - No silent single-statement `except Exception: pass` / `continue` swallowing errors without explicit exception tuples and logging (`log.debug` / `log.warning` / `SkipCounter`).
   - File globbing and verdict merges iterate deterministically (`sorted(...)` before retry overrides).
   - Tests run completely offline inside `TemporaryDirectory`, isolate `SM_ISSUES_LOG_PATH`, `learning_path`, `idf_cache_path`, and `sqlite_path`, and leave `data/`, tracked `local_db/`, and unrelated workspace files clean under `git status`.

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
