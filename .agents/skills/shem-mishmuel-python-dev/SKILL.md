---
name: shem-mishmuel-python-dev
description: Architecture, shared stdlib primitives (`scripts/smlib/`), cache-integrity contracts, `-O`-safe gate conventions, configuration dataclasses, legacy quarantine rules, and `unittest` regression patterns for Python tooling in the Shem MiShmuel repository. Activate whenever adding, refactoring, debugging, or reviewing Python scripts under `scripts/`, `.agents/skills/*/scripts/`, or `tests/python/`.
---

# Shem MiShmuel Python Development Guide

All pipeline and maintenance scripts under `scripts/` and `.agents/skills/shem-mishmuel-pipeline/scripts/` build on the shared stdlib-only `scripts/smlib/` package ([smlib API reference](./references/smlib-api.md)) and automated unit tests under `tests/python/`.

## Non-Negotiable Architecture Rules

1. **Always Reuse `scripts/smlib/` — Zero Duplicated Core Logic**
   - **Hebrew Diacritics & Normalization (`smlib.hebrew_text`, `smlib.hebrew_norm`)**: Always import `DIACRITICS_RE`, `strip_diacritics`, `norm_search_consonants`, `clean_he` from `smlib.hebrew_text`, and unified normalization/stemming/acronym/gematria/excerpt primitives from `smlib.hebrew_norm` (backed by [web/matching-lexicon.json](../../../web/matching-lexicon.json)). Never define ad-hoc `[\u0591-\u05C7]` regexes (that range deletes Masoretic *maqaf* `U+05BE`, *paseq* `U+05C0`, *sof pasuq* `U+05C3`, and *nun hafukha* `U+05C6`).
   - **Sefer, Topic & Citation Matching (`smlib.work_matcher`, `smlib.topic_matcher`, `smlib.citation_matcher`, `smlib.works_registry`)**: Always route Sefer canonical keys/aliases/consistency guards through `smlib.work_matcher`, topic clustering/synonymy/Mashal motifs through `smlib.topic_matcher`, and quote expansion/overlap/calibrated dense thresholds (`calibrated_dense_min_score`) through `smlib.citation_matcher`. Never hardcode stale `e5-small` cosine thresholds (`0.64`–`0.72`) for `ein-mishpat` search paths.
   - **Atomic Writes (`smlib.io`)**: Use `atomic_write_json`, `atomic_write_text`, and `atomic_replace_file` instead of raw `Path.write_text` or bare `os.replace` (handles Windows `PermissionError` / `WinError 5` & `32` cleanly and avoids half-written files).
   - **Logging & Issue Tracking (`smlib.logging_utils`)**: Use `get_logger(__name__)`, `SkipCounter`, and `record_pipeline_issue(...)` to log recoverable anomalies to `local_db/logs/pipeline_issues.jsonl` instead of silent `except Exception: continue` blocks.
   - **Network & Sefaria (`smlib.net`, `smlib.sefaria_client`)**: Use `http_get_json` / `http_post_json` / `HostRateLimiter` / `SefariaClient`.
   - **Catalog, Batching & Commits (`smlib.catalog`, `smlib.batching`, `smlib.corpus_commit`, `smlib.adaptive_learning`)**: Import canonical taxonomy/metadata from `smlib.catalog` and `hebrew_ref_data.py` (via `hebrew_ref_resolver`), pack subagent batches with `pack_batches` (`hard_cap_bytes <= 46_080` so `read_file` never paginates; pass `item_counter` for nested passage envelopes), derive seeds with `derive_run_seed`, write corpus updates atomically via `commit_corpus_files` / `rebuild_and_commit_corpus_indexes` (`shards -> indexes -> manifest`), and record post-Canary self-healing feedback strictly via `smlib.adaptive_learning.AdaptiveLearningStore` with explicit `learning_path` / `shards_override` test isolation.

2. **Safe Caching Contracts (Never Poison Local Caches)**
   - **Never negative-cache transient failures**: Only cache HTTP `404`/`400`/`410`, explicit Sefaria/MediaWiki error/missing markers, or complete multi-part responses. Transient HTTP `429`/`5xx`, timeouts, `status == 0`, or omitted MediaWiki `revisions` must leave cache untouched.
   - **Verify completeness on multi-chapter fetches**: Multi-chapter works (e.g., Tanach books in `scripts/fetch_tanach_and_refs.py`) must verify every expected chapter before writing or trusting cache on read (`incomplete_tanach_book`).
   - **No default corrupt fallback values**: Do not invent synthetic defaults (`citation_completeness_96`, partial dummy URLs) when source metadata is missing.

3. **Optimize-Safe (`python -O`) Verification Gates & Strict Validation**
   - **Never use raw `assert` for safety, canary, schema, or data-integrity checks**: `python -O` strips all `assert` statements. Always call `smlib.blind.gate(...)` or `smlib.blind.enforce_canary_gate(...)`, which log to `pipeline_issues.jsonl` and raise `GateError`.
   - **Fail loudly in schema validators**: Keep `validate_data.py`'s strict JSON Schema checks (`validate_against_schema` raises `ValueError` on unsupported keywords, non-string `type`, or sibling constraints alongside `$ref`, and `validate_graph_integrity` checks year parity across all `5` Beit Midrash Graph layers).

4. **CLI Hygiene, Frozen Configs & Legacy Quarantine**
   - **Require explicit `--run-dir` on run-scoped CLIs**: Never add default historical run directories (e.g., old pilot paths). Fail via `argparse` if `--run-dir` is omitted.
   - **Externalize numeric thresholds**: Keep retrieval/embedding hyperparameters in frozen `@dataclass(frozen=True)` configs (`RetrievalConfig`, `EmbeddingSearchConfig`) rather than magic literals scattered in scoring loops. Keep `embedding_meta` synchronized when modifying `local_db/sefaria.sqlite` vectors (`--sync-meta`).
   - **Never import from `scripts/legacy/`**: Legacy pilot scripts (`assemble_corpus.py`, `build_local_db.py`, `enrich_and_repack.py`, `prepare_blind_packets.py`) are quarantined under `scripts/legacy/` (and destructive rebuilds require `--force`).

5. **Virtual Environment (`uv`), Testing & Pre-Commit Verification Gates**
   - ALWAYS manage the `.venv` virtual environment and dependencies (`pyproject.toml` / `uv.lock`) with `uv`, and ALWAYS execute every Python command (including ML/NLP/OCR/test/verification scripts) via `uv run python ...` — NEVER fall back to bare system `python`. `.venv` includes all repository dependencies (`numpy`, CPU `torch`, `transformers`, `sentence-transformers`, `huggingface-hub`, `pillow`, `pypdf`); run `uv sync --locked` if `.venv` is missing or out of sync, and declare any new third-party dependency in `pyproject.toml` followed by `uv sync` to update `uv.lock`.
   - Place all Python unit/regression tests in `tests/python/` and keep them offline and independent of real `data/` mutations (use `tempfile.TemporaryDirectory` + `unittest.mock`).
   - Validate test shard/graph fixtures against real schemas in `schema/*.schema.json` using `validate_data.validate_against_schema`.
   - Keep inline script self-tests (e.g., `--self-test`) runnable via `tests/python/test_selftests_bridge.py` under standard Python so `-O` test runs still verify assertions inside standalone modules.
   - Before every Python/docs commit, run all three checks inside the `uv` environment and confirm zero failures:
     ```powershell
     uv sync --locked
     uv run python -m unittest discover -s tests/python
     uv run python -O -m unittest discover -s tests/python
     uv run python scripts/verify_docs.py
     ```

## Further Reference

- Exact `smlib` exports & signatures: [smlib-api.md](./references/smlib-api.md)
- Historical bug root causes and safeguards: [Engineering Fixes Index](../../../docs/engineering-fixes/INDEX.md)
