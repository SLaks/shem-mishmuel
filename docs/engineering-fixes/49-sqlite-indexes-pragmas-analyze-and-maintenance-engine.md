# 49 — SQLite Partial/Covering Indexes, Connection PRAGMAs, Full `ANALYZE`, FTS5 Compaction & Maintenance CLI

## Summary

Upgrades `local_db/sefaria.sqlite` (`14.2 GB`, `728,827` `segments`, `2,801,133` `cocitations`, `535,490` `external_segments`, `318,938` `external_segments_meta`, `203,330` `citation_embeddings_fast`) and the shared SQLite layer ([io.py](../../scripts/smlib/io.py), [optimize_sqlite.py](../../scripts/optimize_sqlite.py)) with `11` new targeted/partial/covering indexes (`18` total in `ensure_sefaria_indexes()`), removal of `6` redundant or planner-misleading indexes, tuned connection PRAGMAs (`mmap_size = 256 MB`, WAL mode, `synchronous = NORMAL`, optional `PRAGMA optimize` on close), full `ANALYZE` statistics (`sqlite_stat1`, previously absent), single-segment FTS5 compaction (`segments_fts` `12 -> 1`, `external_segments_fts` `10 -> 1`, `shem_mishmuel_corpus_fts` `7 -> 1`), and B-tree/covering rewrites of hot full-scan queries—cutting `parallel_retriever.py` calendar-anchor `siman_header_he` lookups from `12,056.5 ms` to `41.4 ms` (`~291x` faster), `cocitations` prefix lookups from `129.9 ms` to `2.0 ms` (`~64x` faster), `passage_embeddings` `LIKE` prefix lookups from `99.7 ms` to `0.16 ms` (`~623x` faster), and `segments` `book_he` catalog scans from `2,721.6 ms` to `658.0 ms` (`4.1x` faster), with `14/14` canonical `EXPLAIN QUERY PLAN` checks passing and `corpus_epoch` preserved unchanged (`15`).

## Details

### Diagnosed Bottlenecks on `local_db/sefaria.sqlite`

1. **Missing Partial & Covering Indexes + Stale Planner Stats (`sqlite_stat1` Absent)**:
   - `parallel_retriever._score_calendar_anchor_channel()` joined `external_segments` (`535K` rows) to `external_segments_meta` (`319K` rows) on `COALESCE(m.is_duplicate, 0) = 0`, driving a full `535K`-row `word_count` scan (`12,056.48 ms`).
   - `idx_ext_meta_dup(is_duplicate, canonical_work_key)` was never queried by `canonical_work_key`, yet under bounded `PRAGMA analysis_limit = 1000` its low-cardinality `is_duplicate` prefix recorded `1001` in `sqlite_stat1` and hijacked the SQLite planner away from smaller partial covering indexes (`idx_ext_meta_siman_active` and `idx_ext_meta_is_dup_ref`).
   - `build_external_cocitations.py` scanned the multi-GB `segments` table (`2,721.61 ms`) for `(book_he, sefaria_ref, word_count)`, while `semantic_embeddings.py` scanned `citation_rerank_cache` (`PK(model_name, source_table, ref_key, chunk_idx)` without `source_table` in `WHERE`) and `passage_embeddings` / `passage_embeddings_chunks` (`LIKE` prefix without `COLLATE NOCASE`).
   - `5` explicit indexes duplicated composite primary keys (`idx_cocite_anchor`, `idx_ext_cocite_anchor`, `idx_cite_fast_ref`, `idx_emb_chunks_tbl_ref`, `idx_topic_refs_slug`), adding write and storage overhead without extra selectivity.
2. **Full-Scan `LIKE` & Redundant Startup Scans**:
   - `fetch_vague_sefaria_candidates.py` queried `cocitations` and `external_cocitations` with `WHERE c.anchor_ref LIKE ?` using bound parameters (`129.88 ms` and `22.08 ms`), preventing SQLite from using `PK(anchor_ref, ...)` range seeks.
   - `hebrew_ref_resolver._load_sqlite_he_refs()` scanned both `seg_he_refs` (`728,827` rows) and the full `segments` table (`2.71s`) even when `seg_he_refs` already matched `100%` of rows.
3. **Fragmented FTS5 Indexes & Default Connection PRAGMAs**:
   - `segments_fts` (`12` B-tree segments, `87,090` `idx` rows), `external_segments_fts` (`10` segments, `65,048` rows), and `shem_mishmuel_corpus_fts` (`7` segments, `3,738` rows) were uncompacted, and `open_sqlite()` left `mmap_size = 0` and did not configure WAL / `synchronous = NORMAL` uniformly.

### Implemented Architecture & Query Changes

1. **Shared SQLite Lifecycle & Index Engine ([scripts/smlib/io.py](../../scripts/smlib/io.py))**:
   - Enhanced `open_sqlite()` (100% backward-compatible) with `mmap_mb: int = 256`, `wal: bool = True`, `synchronous: str | None = "NORMAL"` (validated against `OFF`/`NORMAL`/`FULL`/`EXTRA`), and `optimize_on_close: bool = False`, alongside existing `busy_timeout = 5000`, `cache_size = -65536`, and `temp_store = MEMORY`.
   - Added `sql_prefix_range(prefix)` returning `(lo, hi)` bounds for binary-collation B-tree range seeks (`col >= ? AND col < ?`).
   - Expanded `_SEFARIA_INDEX_SPECS` to `18` indexes (adding `idx_segments_book_wc`, `idx_ext_cocite_ext_ref`, `idx_ext_meta_is_dup_ref`, `idx_ext_meta_siman_active`, `idx_ext_segments_cat_wc`, `idx_ext_segments_provider_work`, `idx_cite_rerank_model_ref`, `idx_emb_ref_key_nocase`, `idx_emb_chunks_tbl_ref_nocase`, `idx_sm_corpus_section_year`, and `idx_sm_corpus_wc`).
   - Added `drop_redundant_sefaria_indexes()` (cleaning `idx_cocite_anchor`, `idx_ext_cocite_anchor`, `idx_ext_meta_dup`, `idx_cite_fast_ref`, `idx_emb_chunks_tbl_ref`, `idx_topic_refs_slug`), `optimize_sqlite()` (default `analysis_limit = 0` exact `ANALYZE` + `PRAGMA optimize`, optional FTS5 `'optimize'`/`'merge'`, `wal_checkpoint(TRUNCATE)`, and opt-in `VACUUM` while preserving `corpus_epoch`), and read-only `sqlite_health_report()`.
2. **Hot-Query Rewrites & DDL Alignment**:
   - [scripts/parallel_retriever.py](../../scripts/parallel_retriever.py): Rewrote `_score_calendar_anchor_channel()` to drive from `external_segments_meta m CROSS JOIN external_segments e` with `m.is_duplicate = 0 AND m.siman_header_he != ''`, engaging partial covering index `idx_ext_meta_siman_active`.
   - [scripts/fetch_vague_sefaria_candidates.py](../../scripts/fetch_vague_sefaria_candidates.py) and [scripts/external_source_resolver.py](../../scripts/external_source_resolver.py): Replaced `anchor_ref LIKE ?` with `sql_prefix_range()` `>= / <` range seeks.
   - [scripts/hebrew_ref_resolver.py](../../scripts/hebrew_ref_resolver.py): Diffs only the compact `segments` PK index in-memory against `_EXACT_HE_REFS` and fetches `he_ref` only for missing refs.
   - [scripts/build_external_cocitations.py](../../scripts/build_external_cocitations.py), [scripts/semantic_embeddings.py](../../scripts/semantic_embeddings.py), [scripts/sefaria_export_ingester.py](../../scripts/sefaria_export_ingester.py), [scripts/fetch_tanach_and_refs.py](../../scripts/fetch_tanach_and_refs.py), [scripts/ingest_otzaria_parallels.py](../../scripts/ingest_otzaria_parallels.py), and [scripts/temporal_selfref_resolver.py](../../scripts/temporal_selfref_resolver.py): Removed redundant `CREATE INDEX` statements, added `idx_qcache_updated_at` on `query_embedding_cache`, and wired `ensure_sefaria_indexes(con)`.
3. **Maintenance & Plan-Regression CLI ([scripts/optimize_sqlite.py](../../scripts/optimize_sqlite.py))**:
   - Provides `--report`, `--apply`, `--optimize-fts` / `--fts-merge-pages`, `--vacuum`, `--check-plans` (`14` canonical `EXPLAIN QUERY PLAN` assertions), `--json`, and an `-O`-safe `--self-test` bridged into [test_selftests_bridge.py](../../tests/python/test_selftests_bridge.py).

### Measured Before/After Results (`local_db/sefaria.sqlite`)

- `ext_meta_siman_cross_join`: `12,056.48 ms` -> `41.42 ms` (`~291x` faster via `idx_ext_meta_siman_active`)
- `passage_embeddings_like`: `99.7 ms` -> `0.16 ms` (`~623x` faster via `idx_emb_ref_key_nocase`)
- `cocit_range_anchor`: `129.88 ms` -> `2.04 ms` (`~64x` faster via `sql_prefix_range` PK seek)
- `ext_cocit_range_anchor`: `22.08 ms` -> `0.70 ms` (`~31x` faster via `sql_prefix_range` PK seek)
- `passage_emb_chunks_like`: `2.6 ms` -> `0.12 ms` (`~21x` faster via `idx_emb_chunks_tbl_ref_nocase`)
- `rerank_cache_lookup`: `1.40 ms` -> `0.18 ms` (`7.8x` faster via `idx_cite_rerank_model_ref`)
- `segments_book_wc_scan` (`728,827` rows): `2,721.61 ms` -> `657.98 ms` (`4.1x` faster via covering `idx_segments_book_wc`)
- `ext_meta_dup1` (`31,171` rows): `53.08 ms` -> `19.53 ms` (`2.7x` faster via partial `idx_ext_meta_is_dup_ref`)
- `segments_fts` `NEAR(...)` queries (`12 -> 1` FTS5 segment): `2.92–3.43 ms` -> `1.49–2.04 ms`; `hrr._load_sqlite_he_refs()` (`728,827` refs): `~3.4s` -> `1.71s`.
- Verified with [test_sqlite_optimization.py](../../tests/python/test_sqlite_optimization.py), `uv run pytest -n auto`, normal & `python -O` `unittest` suites, `ruff`, `ty`, and `verify_docs.py`.
