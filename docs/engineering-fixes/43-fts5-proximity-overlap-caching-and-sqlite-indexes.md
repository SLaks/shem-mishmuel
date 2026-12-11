# 43 — FTS5 Proximity Queries, Target-View Overlap Caching & SQLite Index Hardening

## Summary

Eliminates `12s` per-segment `Self-healing deadline hit` truncations in `scan_fts_candidates_in_segment()` (cutting profiled 227-token segment scan latency from `28.83s` to `0.74s` — a `~39x` speedup) while expanding citation-zone scan coverage and adding 7 query indexes across `local_db/sefaria.sqlite`. Replaces unordered 4-term FTS5 `MATCH` scans with bounded `NEAR(..., 12)` proximity queries, reuses a cross-segment `fts_cache` in `build_compact_packets.py`, caches normalized consonant/skeleton/Aramaic/phonetic target token sets inside `smlib.citation_matcher.asymmetric_word_overlap()`, raises the default SQLite page cache in `smlib.io.open_sqlite()`, and adds idempotent `ensure_sefaria_indexes()` index creation.

## Details

### Root Cause of `12s` Deadline Hits

Profiling `vayigash-5671-01` segment 2 (`227` tokens, `188` sliding-window iterations) during `build_compact_packets.py` identified two primary bottlenecks behind frequent `scan_fts_segment` `12.00s` deadline bailouts:

1. **Unbounded FTS5 Bag-of-Words Posting Scans (`16.56s`, `57%`)**: `scan_fts_candidates_in_segment()` in `scripts/citation_zone_matcher.py` issued unordered 4-term `MATCH` queries across `728,732` rows of `segments_fts` with SQLite's default `-2000` (`2 MB`) page cache. Common Rabbinic/Aramaic words inside long `step = 1` zones generated `> 50 ms` (up to `649 ms`) scans per window and matched unrelated texts where query words appeared dozens of tokens apart, while `fts_cache` was discarded after each segment.
2. **Repeated `20 KB` Target Normalization (`12.25s`, `43%`)**: `asymmetric_word_overlap()` in `scripts/smlib/citation_matcher.py` re-ran regex normalization, `expand_search_abbreviations()`, `skeleton_vav_yod()`, `aramaic_skeleton()`, `_phonetic_norm()`, and `set(t_str.split())` on every candidate row across every sliding window, even when the exact consonant layer already exceeded subsequent layer weights (`0.96`, `0.91`, `0.85`).

### Implemented Fixes

1. **FTS5 `NEAR(..., 12)` Proximity + Shared `fts_cache` (`scripts/citation_zone_matcher.py`, `build_compact_packets.py`)**:
   - `scan_fts_candidates_in_segment()` now formats multi-term FTS5 queries with `NEAR("w1" "w2" ..., 12)` (configurable via `near_distance: int = 12`) so SQLite FTS5 skips non-proximal posting intersections directly inside the inverted index.
   - Added caller-provided `fts_cache` support (capped at `50,000` entries) and wired a shared `fts_scan_cache` across segments in `.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py`.
2. **Bounded Target-View LRU Caching & Layer Short-Circuiting (`scripts/smlib/citation_matcher.py`)**:
   - Added `@functools.lru_cache(maxsize=1024)` target-view builders (`_target_cons_view`, `_target_skel_view`, `_target_aram_view`, `_target_phonetic_view`) returning precomputed `(text, frozenset_words)` tuples consumed via `_word_overlap_core(..., t_words=...)`.
   - Short-circuits skeleton (`< 0.96`), Aramaic (`< 0.91`), and phonetic (`< 0.85`) evaluations whenever `best` already meets or exceeds the layer's maximum possible weighted contribution.
3. **SQLite Page Cache & Missing Query Indexes (`scripts/smlib/io.py`, `build_compact_packets.py`, `scripts/expand_parallel_corpus.py`)**:
   - Updated `open_sqlite(..., cache_kb=65536)` to configure `PRAGMA cache_size = -65536` (`64 MB`) and `PRAGMA temp_store = MEMORY` on both read-write and read-only connections.
   - Added `ensure_sefaria_indexes(conn)` to idempotently create `idx_segments_category_wc`, `idx_segments_stream_wc`, `idx_segments_ref_nocase` (`COLLATE NOCASE` enabling index range seeks on `sefaria_ref LIKE 'Prefix%'`), `idx_cocite_target` (`2.8M`-row reverse joins), `idx_cocite_anchor_cat`, `idx_ext_segments_wc`, and `idx_emb_ref_key`, safely skipping absent tables/columns. Wired into `build_compact_packets.py` and `expand_parallel_corpus.py`.

### Verification

- Unit tests in `tests/python/test_citation_matching_and_chains.py` verify `NEAR` proximity filtering and `fts_cache` reuse, cached `asymmetric_word_overlap` consistency, `open_sqlite` `PRAGMA cache_size` configuration in RW/RO modes, and idempotent `ensure_sefaria_indexes` creation + `EXPLAIN QUERY PLAN` index usage on `LIKE 'Rashi on Genesis%'`.
- Verified via `uv run ruff format --check`, `uv run ruff check`, `uv run ty check`, `uv run pytest -n auto`, `uv run python -m unittest discover -s tests/python` (normal + `-O`), and `uv run python scripts/verify_docs.py`.
