# `smlib` API Reference

All modules live under `scripts/smlib/` and stay stdlib-first (plus Pydantic v2 in `smlib.schemas` and optional `orjson`/`httpx` accelerators). Add `scripts/` to `sys.path` before importing (`from smlib import hebrew_text`).

## `smlib.hebrew_text`
Single source of truth for Hebrew diacritic/punctuation sanitization:
- `DIACRITICS_RE`: Regex matching Hebrew cantillation and nikud marks (`\u0591-\u05BD`, `\u05BF`, `\u05C1-\u05C2`, `\u05C4-\u05C5`, `\u05C7`), explicitly **excluding** *maqaf* (`U+05BE`), *paseq* (`U+05C0`), *sof pasuq* (`U+05C3`), and *nun hafukha* (`U+05C6`). Never use `[\u0591-\u05C7]`.
- `PUNCT_SEP_RE`, `HEBREW_LETTER_RE`, `LEGACY_NIKUD_RE`, `HTML_TAG_RE`
- `is_hebrew_combining_mark(ch: str) -> bool` and `build_raw_to_pointed_map(raw: str, pointed: str) -> tuple[int, ...]` (1-to-1 parity with `isHebrewCombiningMark` and `buildRawToPointedMap` in `web/hebrew-text.ts`)
- `enforce_exact_consonants(raw: str, pointed: str | None) -> str`
- `strip_diacritics(s: str | None, *, strip_nun_hafukha: bool = False) -> str`
- `norm_search_consonants(s: str | None) -> str` (turns punctuation/maqaf/paseq/sof-pasuq into spaces, strips diacritics, collapses whitespace)
- `canonicalize_pointed_hebrew_key(s: str | None) -> str` (Unicode NFC combining-mark normalization + `U+05C7` -> `U+05B8` mapping for pointed-Hebrew bigram/drift comparisons)
- `has_diacritics(s: str | None) -> bool`
- `clean_html(s: str | None) -> str`
- `clean_he(s: str | None) -> str` (normalizes HTML, NBSP, zero-width controls while preserving *maqaf* and nikud)
- `trim_word_boundary(text: str | None, max_len: int) -> str` (caps Hebrew/prose strings cleanly at word boundaries without mid-word slicing)
- `is_valid_unpointed_he(text: str | None, *, min_len: int = 4, max_len: int = 140) -> bool` (validates unpointed Hebrew headings/glosses without nikud, Latin, or forbidden markup)
- `strip_outer_punct(tok: str) -> tuple[str, str, str]` and `strip_edge_punct(tok: str) -> str` (token outer-punctuation splitting/stripping)

## `smlib.io`
Crash-safe, fast-serialized JSON, SQLite lifecycle, and Windows lock-tolerant file I/O:
- `ensure_utf8_stdio() -> None`: reconfigures `sys.stdout` / `sys.stderr` `io.TextIOWrapper` streams to UTF-8 (`errors="replace"`) when running on non-UTF-8 consoles such as Windows `cp1252`.
- `atomic_replace_file(src: str | os.PathLike[str], dst: str | os.PathLike[str], *, retries: int = 8, base_delay: float = 0.04) -> None`: retries `os.replace` on Windows `PermissionError` (`winerror in (5, 32)`).
- `atomic_write_text(path, content, *, encoding="utf-8", retries=8) -> Path`: writes temp sibling in destination directory, flushes, swaps via `atomic_replace_file`, cleans temp on error.
- `atomic_write_json(path, obj, *, ensure_ascii=False, indent=2, sort_keys=False, trailing_newline=False, retries=8, pre_serialized=None) -> Path`: uses `orjson` fast compact dumps when `indent is None` and `ensure_ascii=False` (stdlib `json` fallback), serializing in memory before touching disk.
- `fast_loads(raw: str | bytes) -> Any`: parses JSON via `orjson` when installed, falling back cleanly to stdlib `json.loads`.
- `safe_slug(text: str, max_len: int = 80) -> str` and `hashed_slug(text: str, *, max_len: int = 80, empty_prefix: str = "") -> str`: canonical filename sluggers (preserving deterministic SHA-1 cache-key suffixes when `hashed_slug` is used).
- `file_lock(path, *, timeout_s=30.0, stale_after_s=120.0)`: cross-platform advisory lockfile context manager with `(pid, uuid)` owner token, serialized stale-lock reaping, and owner-verified cleanup.
- `get_sqlite_corpus_epoch(db_or_conn) -> int`, `get_process_corpus_epoch_seq() -> int`, and `bump_sqlite_corpus_epoch(conn) -> int`: monotonic SQLite `corpus_meta` epoch counter shared by SQLite mutators and downstream epoch-keyed caches (`get_process_corpus_epoch_seq` enables microsecond in-process invalidation checks without reopening SQLite).
- `open_sqlite(path, ...)`, `open_readonly_or_empty_sqlite(path)`: context managers guaranteeing `.close()` on exit (`open_readonly_or_empty_sqlite` yields a schema-initialized in-memory fallback DB when the SQLite file is absent).
- `sql_prefix_range(prefix: str) -> tuple[str, str]` and `ref_or_descendant_in_segments(cur, ref_candidates) -> bool`: return `(lo, hi)` bounds for binary-collation B-tree prefix range seeks (`col >= ? AND col < ?`) on `PRIMARY KEY` and check whether any Sefaria ref candidate or its `:descendant` exists in `segments`.
- `search_segments_by_prefix(sqlite_cur, prefix, query_terms=(), *, limit=2000)`, `get_segments_schema_meta(sqlite_cur)` (epoch/schema-version cached `(segments_cols, has_seg_he_refs, has_segments_fts)` reflection), `fetch_existing_refs(sqlite_cur, table, key_col, refs, *, chunk_size=400)`, and `fetch_segments_map_by_refs(sqlite_cur, refs, *, chunk_size=400)`: schema-adaptive bounded SQLite prefix/ref batch lookups replacing full-table `segments` slurps.
- `ensure_sefaria_indexes(conn: sqlite3.Connection) -> list[str]`: idempotently creates 18 query/partial/covering indexes across `segments` (`idx_segments_category_wc`, `idx_segments_stream_wc`, `idx_segments_ref_nocase`, `idx_segments_book_wc`), `cocitations` (`idx_cocite_target`, `idx_cocite_anchor_cat`), `external_cocitations` (`idx_ext_cocite_ext_ref`), `external_segments` (`idx_ext_segments_wc`, `idx_ext_segments_cat_wc`, `idx_ext_segments_provider_work`), `external_segments_meta` (`idx_ext_meta_is_dup_ref`, `idx_ext_meta_siman_active`), `citation_rerank_cache` (`idx_cite_rerank_model_ref`), `passage_embeddings` (`idx_emb_ref_key`, `idx_emb_ref_key_nocase`), `passage_embeddings_chunks` (`idx_emb_chunks_tbl_ref_nocase`), and `shem_mishmuel_corpus` (`idx_sm_corpus_section_year`, `idx_sm_corpus_wc`), safely skipping absent tables/columns and returning newly created index names.
- `drop_redundant_sefaria_indexes(conn: sqlite3.Connection) -> list[str]`: drops 6 redundant/superseded indexes (`idx_cocite_anchor`, `idx_ext_cocite_anchor`, `idx_ext_meta_dup`, `idx_cite_fast_ref`, `idx_emb_chunks_tbl_ref`, `idx_topic_refs_slug`) without touching primary-key autoindexes.
- `is_external_content_fts(conn: sqlite3.Connection, fts_table: str) -> bool` and `ensure_external_content_fts_schema(conn: sqlite3.Connection, *, rebuild_if_migrated: bool = True) -> dict[str, list[str]]`: inspect and migrate `segments_fts`, `external_segments_fts`, and `shem_mishmuel_corpus_fts` to trigger-managed external-content FTS5 (`content='<base>', content_rowid='rowid'`) without `shingles_4gram` / `*_fts_content` duplication (`open_sqlite()` sets `PRAGMA recursive_triggers = ON` so `INSERT OR REPLACE` stays synchronized).
- `optimize_sqlite(conn_or_path, *, analysis_limit=0, compact_fts=False, optimize_fts=False, fts_merge_pages=None, vacuum=False) -> dict[str, Any]`: unconditionally runs non-destructive index creation, redundant index cleanup, `ANALYZE` + `PRAGMA optimize`, WAL checkpoint (`TRUNCATE`), optional external-content FTS5 compaction (`compact_fts=True`), FTS5 `'optimize'` / `'merge'`, and opt-in `VACUUM` (rebuilding external-content FTS5 after `VACUUM` so `rowid` order stays exact) without bumping `corpus_epoch`.
- `sqlite_health_report(conn_or_path) -> dict[str, Any]`: returns read-only diagnostics covering file/WAL size, page/freelist stats, PRAGMAs, `corpus_epoch`, `sqlite_stat1` coverage, missing/redundant indexes, FTS5 external-content + segment fragmentation, and actionable recommendations.

## `smlib.logging_utils`
Structured logging and auditability:
- `DEFAULT_ISSUES_PATH = ROOT / "local_db" / "logs" / "pipeline_issues.jsonl"`
- `get_logger(name: str) -> logging.Logger`: single idempotent stderr handler honoring `SM_LOG_LEVEL`.
- `record_pipeline_issue(stage: str, code: str, message: str, *, log_path=None, **extra) -> dict[str, Any]`: thread-safe JSONL append with UTC timestamp; honors `SM_ISSUES_LOG_PATH` env override when `log_path is None` (used for test isolation).
- `SkipCounter(name: str, *, logger=None, max_examples=5)`: accumulates skipped-item counts (`add(reason, example=..., n=1)`), summarizes with `log_summary()`, and records to JSONL via `flush(stage, code=..., log_path=...)`.

## `smlib.net`
Resilient HTTP client (`httpx.Client` connection pooling in production, auto-falling back to `urllib.request.urlopen` when monkeypatched in tests) and per-host token bucket:
- `HttpResult(status, data, transient, error="", url="")` with `@property ok -> bool` (`200 <= status < 300 and not error`) and `@property definitive_failure -> bool` (`not transient and 400 <= status < 500`).
- `HostRateLimiter(rate_per_sec=2.0, burst=4, per_host=None, clock=time.monotonic, sleep=time.sleep)`: thread-safe `.acquire(url_or_host)`.
- `parse_retry_after(value, *, now=None) -> float | None` and `retry_delay(attempt, *, retry_after=None, backoff_base=0.6, backoff_cap=20.0, max_retry_after=120.0, jitter_fn=None) -> float`
- `http_request(url, *, method="GET", headers=None, data=None, parse="json", timeout=20.0, max_retries=3, allow_statuses=(), rate_limiter=None, opener=None, ...) -> HttpResult`
- `http_get_json(...)`, `http_post_json(url, payload, ...)`, `http_get_json_data(...)`, `http_post_json_data(...)`, `http_get_status_json(...)`, `http_post_status_json(...)`, `http_get_bytes(...)`.
- Never write negative caches when `res.transient` is True (`res.ok` False and `not res.definitive_failure`).

## `smlib.sefaria_client`
Cached Sefaria v1/v3 text, name-canonicalizer, and Linker v3 retrieval (`CACHE_SCHEMA_VERSION = 1`):
- `TextPayload(he, he_ref, license, version_title, requested_ref, raw, ref="")` (`TextPayload.from_v1`, `TextPayload.from_v3`, `.he_text`)
- `TextResult(status, payload=None, error="", transient=False, from_cache=False, url="")`
- `NameCompletion(title, he_title="", key="", type="", is_primary=False)` and `LinkedRefSpan(char_start, char_end, surface_he, refs, link_failed=False)`
- `encode_sefaria_ref(ref)`, `sefaria_web_url(ref)`, `norm_book_family(text)`, `verify_title_match(requested_ref, returned_ref, returned_title="")`, `join_jagged_text(value)`, `default_cache_name(ref)`, `summarize_schema_nodes(node, prefix="")` (flattens `/api/v2/raw/index/<book>` schema trees into leaf descriptors with `ref_prefix`, `en`, `he`, `depth`, `lengths`, and `sectionNames`)
- `SefariaClient(cache_dir, *, base_url=SEFARIA_API, rate_limiter=None, http_get=None, http_post=None, api_version="v1", offline=False, timeout=25.0, max_retries=3, negative_ttl_days=None, cache_name=default_cache_name, now=...)` (always enforces `verify_title_match`) with `.get_text_result(ref, *, use_cache=True)`, `.get_text(ref, *, use_cache=True)`, `.resolve_name(name, *, limit=10, type_filter=None, use_cache=True)`, and `.find_refs(text, *, title="", lang="he", max_poll_s=15.0, poll_interval_s=0.5, sleep_fn=time.sleep, use_cache=True)`.

## `smlib.catalog`
Single source of truth for corpus taxonomy and ordering:
- Constants: `NODE_CATALOG`, `MOED_SECTION_IDS`, `LITURGICAL_CALENDAR_ORDER`, `MOVABLE_SAME_YEAR_NEIGHBORS`, `VIRTUAL_SLICES`, `VOLUME_META`, `SECTION_META_BY_ID`, `SECTION_HOME_ENTITIES`, `SECTION_BOUND_TOKENS`, `SECTION_OPENING_ANCHOR_DEFAULTS` (all 68 sections), `CANONICAL_BOOK_ORDER`, `SORTED_BOOK_PREFIXES`, `BAVLI_BOOK_PREFIXES`, `CORPUS_META`, `HISTORICAL_NOTES_HE`, `CANONICAL_YEAR_HE`, `YEAR_MAP`, `ROLE_HE_MAP`, `VALID_ROLES`, `VALID_RELS`, `STREAM_LABELS_HE`, `STREAM_PREFIX_RULES`, `BOOK_META`, `CHASSIDIC_MAHARAL_CATALOG`, `TOPIC_STOP_PREFIXES`, `CANONICAL_CONCEPT_ROOTS`.
- Functions: `is_moed_section(section_id)`, `section_title_he(section_id)`, `default_opening_anchor_for_section(section_id)`, `build_special_occasions_index(occasion_buckets)`, `is_chronologically_prior_sm(...)`, `era_for_year(yr_num)`, `compute_sort_key(ref)`, `classify_stream(sefaria_ref, book_he="", category="")`, `classify_citation_usage(c_idx, seg_obj, anc_start, anc_text)`.

## `smlib.batching`
- `pack_batches(items, *, target_bytes=40_000, max_bytes=44_800, hard_cap_bytes=46_080, serializer=None, min_tail_items=2, max_lines=None, max_items=None, item_counter=None) -> list[list[T]]`: byte-bounded greedy packer with tail merge/rebalance, hard ceiling strictly `< 46,080` bytes (`read_file` limit), and `item_counter` for nested passage envelopes.
- `derive_run_seed(run_id: str, stage: str = "") -> int`: deterministic SHA-256 seed independent of `PYTHONHASHSEED`.

## `smlib.blind`
Non-`assert` verification gates (enforced even under `python -O`):
- `GateError(RuntimeError)` with `.stage`, `.code`, `.message`, `.details`.
- `gate(condition: bool, stage: str, code: str, message: str, *, log_path=None, **extra) -> None`: logs via `record_pipeline_issue` and raises `GateError` if False.
- `enforce_canary_gate(total_decoys, false_accepts, *, max_rate=0.03, min_decoys=0, stage="blind", log_path=None) -> float`: verifies false-accept rate `< max_rate` and (when `min_decoys > 0`) `total_decoys >= min_decoys` (`missing_canary_decoys` gate error if zero decoys bypass verification).
- `load_verdicts_deterministic(verdict_dir, *, pattern="*.json", dedupe_by_id=True) -> list[dict]`: loads `non_retry` sorted first, then `retry` overrides.
- `load_verdicts_map(verdict_dir, *, pattern="*.json") -> dict[str, dict]`
- `parse_verdict(row, model_cls)`, `try_parse_verdict(row, model_cls)`, `coerce_verdict(row, model_cls, *, fallback_id="", id_field="blind_id")`, and `load_typed_verdicts_map(verdict_dir, model_cls, *, pattern="*.json", id_attr="blind_id")`: Pydantic v2 blind/decision normalization and deterministic typed map loading.
- `inject_canary_decoys(real_items, sampler, *, run_id, stage="blind", ratio=0.06, min_decoys=4) -> tuple[list[T], int]` (always shuffles)
- `clean_for_blind_llm(text, preserve_masora=False) -> str` (strips HTML, nikud/cantillation, and whitespace for blind verification packets)

## `smlib.corpus_commit`
- `commit_corpus_files(shard_writes, index_writes, manifest_write, *, pre_checks=(), ensure_ascii=False, indent=2, sort_keys=False, trailing_newline=False, stage="corpus_commit", log_path=None) -> dict`
- `rebuild_sources_index(shard_docs, *, match_book_fn=None, resolve_he_ref_fn=None, is_curated_composite_fn=None) -> dict`
- `classify_scite_citation_intent(cit, *, seg=None, maamar_kushya_refs=frozenset()) -> SciteCitationIntent`: deterministic 7-way Scite scholarly citation-intent classifier (`quotes_verbatim_corroboration`, `extracts_verbal_diyuk`, `targets_with_kushya`, `resolves_contradiction_with`, `echoes_without_naming`, `transmits_via_intermediary`, `reinterprets_or_supports`).
- `build_sharded_sources_indexes(sources_doc, *, generated_at=None) -> tuple[SourcesManifestDocument, dict[str, dict]]`: splits monolithic `sources.json` into per-category `sources/<corpus_id>.json` shards (including `liturgy`) + `sources_manifest.json`.
- `build_kushya_index(shard_docs, *, kushya_matrix=None, generated_at=None) -> KushyaIndexDocument`: builds `data/indexes/kushya_index.json` across all sections (`discourse_kushya` + `parallel_iyun` guiding questions) without shard prefetch.
- `build_concordance_terms_index(shard_docs, *, topics_doc=None, max_terms=1600, max_occs_per_term=3, generated_at=None) -> ConcordanceTermsDocument`: builds proclitic-normalized offline self-concordance `data/indexes/concordance_terms.json`.
- `build_cross_year_matrix(shard_docs, *, verified_edges=(), max_groups=240, generated_at=None) -> CrossYearMatrixDocument` (re-exported from `smlib.cross_year`): builds `data/indexes/cross_year_matrix.json` grouping discourses across `5670-5686` and Parsha<->Moed calendar bridges.
- `build_graph_topology(shard_docs, *, topics_doc=None, collective_motifs_doc=None, graph_doc=None, cross_year_matrix=None, citation_graph_path=None, generated_at=None) -> GraphTopologyDocument`: builds integer-indexed `data/indexes/graph_topology.json` (`< 350 KB` gzipped at 68 sections) with IDF-penalized path weights (`1 / log(1 + N / df)`), SQLite `citation_angle_clusters` enrichment (with CI shard fallback), and O(N)-bounded `cross_year_evolution` / `calendar_bridge` edges.
- `build_graph_section_details(shard_docs, *, graph_doc=None, generated_at=None) -> dict[str, GraphSectionDetailsShard]`: builds lazy per-section `data/indexes/graph_details/<section_id>.json` detail packs.
- `rebuild_and_commit_corpus_indexes(*, data_dir, shard_docs, audits_doc, sqlite_path, changed_shard_writes=(), extra_meta_by_cid=None, pre_checks=(), local_db_indexed_segments=None, stage="corpus_index_commit", log_path=None, prebuilt_toc_doc=None, topics_doc=None, themes_doc=None, extra_index_writes=(), build_graph_fn=None, manifest_overrides=None, local_db_dir=None) -> dict`: atomically writes shards -> sharded/monolithic indexes (`sources_manifest.json`, `sources/*.json`, `kushya_index.json`, `concordance_terms.json`, `cross_year_matrix.json`, `graph_topology.json`, `graph_details/*.json`, `audits/*`) -> `manifest.json`, cleans stale category/section shards, and refreshes `corpus_quote_memory.json` and `collective_motif_registry.json`.

## `smlib.cross_year`
Deterministic Cross-Year Chronological Evolution (`5670-5686`) & Calendar-Bridge builder:
- Constants: `HISTORICAL_ERA_BANDS` (`pre_wwi_sochatchov`, `wwi_refugee_lodz`, `post_wwi_poland_otwock`), `CALENDAR_BRIDGE_CLUSTERS` (including `vayeshev <-> chanukah <-> miketz <-> vayigash`).
- Functions: `is_calendar_bridge_pair(sec_a, sec_b) -> bool`, `build_cross_year_matrix(shard_docs, *, verified_edges=(), max_groups=240, generated_at=None) -> CrossYearMatrixDocument`, `extract_topology_cross_year_edges(matrix_doc, *, max_edges_per_maamar=2) -> list[tuple[str, str, str, bool | None]]`.

---

## `smlib/audits_store.py` (Section-Sharded Audit Reader & Writer)

- `audit_section_for_record(audit, known_sections=None) -> str`: maps maamar audits (`aud-cit-*`, `aud-cit-cue-*`, `aud-cit-iv-*`, `aud-cit-vag-*`, `aud-par-*`, `aud-sref-*`) to owning `section_id`, and routes `theme_cluster`, `topic_locus`, and canary records to `"global"`.
- `partition_audits_by_section(audits, *, known_sections=None) -> dict[str, list[dict]]`
- `load_audits_doc(audits_dir=AUDITS_DIR, *, manifest=None, root=None) -> dict`: reads `data/audits/index.json` + all shards when present, falling back cleanly to legacy monolithic `data/audits/audits.json`.
- `build_sharded_audit_writes(audits, *, schema_version="1.0.0", audits_dir=AUDITS_DIR, root=None, known_sections=None) -> dict[Path, dict]`
- `save_sharded_audits(audits_doc, *, audits_dir=AUDITS_DIR, root=None, known_sections=None) -> dict`: writes section shards, `global.json`, and `index.json` atomically via `atomic_write_json` and removes obsolete `audits.json` when present.

---

## `smlib/hebrew_norm.py` (Unified Hebrew/Aramaic Search & Acronym Normalization)

- Loaded from shared lexicon `web/matching-lexicon.json`: `load_matching_lexicon()`, `STOPWORDS_HE`, `STOPWORDS_SKEL`, `ARAMAIC_STOPWORDS_SKEL`, `FINAL_LETTER_TRANS`.
- `norm_quotes(text)`, `expand_divine_name(text, *, include_elokim=True)`, `fold_final_letters(text)`, `expand_piotrkow_contractions(text)`, `expand_search_abbreviations(text, *, include_aramaic=True)`.
- `norm_search_text(text, *, expand_abbr=False, normalize_divine=True, fold_finals=False)` and `norm_cons(text)` (HTML-clean + `norm_search_consonants` + `expand_divine_name`): maqaf-safe consonantal normalization unifying Divine-Name spellings and collapsing punctuation to spaces.
- `skeleton_vav_yod(text)`, `strip_proclitics(word, *, max_strip=2, min_stem_len=3)`, `is_valid_proclitic_prefix(prefix)`, `canonical_prefix_free_stem(token, *, min_core_len=2, known_roots=())`, `strip_proclitic_prefix(token, known_stems, *, allow_leading_he_drop=True)`, `expand_proclitic_stem_map(token, stem_map, *, exceptions=None, allow_leading_he_drop=False)`, `expand_proclitic_options_map(token, options_map, *, exceptions=None, allow_leading_he_drop=False)`, `matches_with_proclitics(token, stems)`, `point_proclitic_prefix(prefix, pointed_stem)`, `deduplicate_proclitic_aliases(aliases, *, known_roots=(), min_core_len=2)`, `core_hebrew_stem(word, *, fold_finals=False)`, `aramaic_stem_norm(word)`, `aramaic_skeleton(text)`, `stem_hebrew_word(word, *, aramaic=False, skeleton=True, fold_finals=False)`, `tokenize_hebrew(...)`.
- `parse_hebrew_gematria(tok, *, max_val=1500)`, `parse_canonical_hebrew_gematria(tok, *, max_val=1500)` (strict hundreds-tens-units order), `int_to_hebrew_gematria(n)`, `center_excerpt(raw_he, query_text, *, max_len=560, anchor_char_pos=None)`, `is_phonologically_impossible_nikud(tok, next_cons="")`, `strip_spurious_leading_dagesh(tok)`, `repair_impossible_phonological_nikud(tok)`, `parse_spelled_hebrew_letter_numeral(tok)`, `norm_client_query(text)`.

---

## `smlib/work_matcher.py` (Unified Sefer, Ref Alias & Consistency Matcher)

- `ZOHAR_DAF_RANGES`, `derive_hilchot_keyword_map()`: canonical Zohar folio ranges and dynamically derived mappings across all `83` Rambam Hilchot treatises.
- `norm_work_title(text, *, skeleton=False)`, `canonical_work_key(work_or_ref, *, provider="", repo_path="", stream="")`, `resolve_external_book_meta(raw_ref, fallback_category="")` (including Hebrew `X על Y` commentator scoping & quote-protected short acronyms).
- `zohar_daf_to_parsha_refs(vol, daf_str)`, `ref_aliases(sref)`, `expand_anchor_refs(cited_refs)`, `hebrew_display_to_sefaria_refs(display_ref_he, requested_refs=None)`, `repair_malformed_sefaria_refs(...)`.
- `is_work_consistent(display_ref_he, requested_refs, cand_ref, cand_work_he, cand_cat, cand_provider)`, `ref_matches_display_he(sref, disp_he)`.
- `GENERIC_AUTHOR_PLACEHOLDERS`, `prefer_author_he(cur_author, resolved_author, sefer_he="")`: ensures curated `works_registry` author identities override generic SQLite/book-title placeholders.

---

## `smlib/topic_matcher.py` (Unified Topic Clustering & Hybrid Relatedness)

- `TopicMatchConfig` (`merge_jaccard_min=0.60`, `merge_synonym_jaccard_min=0.55`, `merge_embed_cos_min=0.85`), `DEFAULT_TOPIC_CONFIG`, `TopicSignature`.
- `extract_topic_signature(term_he, glossary_he="")`, `topic_similarity(sig_a, sig_b, *, embed_cos=None, config=...)`.
- `cluster_topics(topics_list, *, embed_fn=None, config=...)`: order-independent medoid-guarded topic clustering preserving existing `topic_id`s, writing `aliases_he`, deduplicating occurrences, and recomputing surviving `related_topic_ids`.
- `match_mashal_motifs(text_he)`, `expand_sefaria_topics_for_refs(con, seed_refs, *, exclude_refs=None, limit=35)`.

---

## `smlib/citation_matcher.py` (Unified Citation Overlap, Queries & Thresholds)

- `CitationMatchConfig` (`skeleton_weight=0.96`, `aramaic_weight=0.91`, `phonetic_weight=0.85`, profile-calibrated `ein_mishpat_*` and `e5_*` min thresholds), `DEFAULT_CITATION_CONFIG`.
- `expand_quote_for_matching(exact_text)`, `extract_content_words(text, *, strip_author_cues=False)`, `extract_query_terms_for_fts(text)`, `extract_directional_claim_window(...)`.
- `asymmetric_word_overlap(phrase_text, target_he)`, `compute_strict_overlap(quote_text, candidate_he)`, `find_anchor_span_in_segment(source_raw, quote_text)`, `parse_coarse_tanach_bounds(sref)`, `is_coarse_tanach_ref(sref, *, max_verse_span=3)`, `calibrated_dense_min_score(config_or_name, *, task="citation")`.

---

## `smlib/adaptive_learning.py` (Post-Canary Self-Healing Learning Store)

- `DEFAULT_LEARNING_PATH` (`local_db/pipeline_learning.json`), `RulePolicy(mode, min_count, min_distinct_sources, min_rate)`, `PIPELINE_POLICIES` across all `16` pipelines (`typo`, `parallel`, `vague`, `authority_cue`, `selfref`, `unresolved_hunter`, `core_citation`, `nikud`, `citation_zone`, `span_alignment`, `rashei_tevos`, `external_sources`, `expounder`, plus sub-channel policies).
- `AdaptiveLearningStore.load(path=None)` / `.save()` / `.locked_update(path, updater)`, `.compact_store()` + `get_cached_learning_store(path=None)` / `clear_learning_store_cache()` (`FileBackedCache`-backed mtime-invalidated read cache): atomic, file-locked JSON persistence with corruption recovery, per-run idempotency (`has_applied_run`, `mark_run_applied`), hysteresis promotion/auto-demotion (`record_observation`, `get_active_set`, `get_active_payloads`), immutable human overrides (`pin`, `revoke`), channel precision/drift tracking (`record_channel_metric`, `detect_channel_drift`, `summary_report`), `record_core_citation_feedback(run_id, outcomes, ...)`, `record_zone_feedback(run_id, outcomes)`, `record_rt_context_feedback` / `lookup_rt_context_prior` / `get_learned_geresh_exceptions` / `lookup_learned_geresh_exception` / `is_suppressed_geresh_token`, `record_external_resolution_feedback` / `lookup_learned_external_resolution`, and `record_expounder_feedback` / `is_rejected_expounder`.
- `record_typo_run_feedback(...)`: records Stage 1 + Stage 2 typo/nikud outcomes strictly post-Canary while skipping `is_canary` / `tid.startswith("canary")` decoys and respecting `protected_geresh`.
- `load_nikud_rule_excluded_stems(rules_path=None)`, `sync_contextual_overrides_to_learning(overrides_path, shards_dir, store, ...)`, and `sync_rt_overrides_to_learning(overrides_path, shards_dir, store, ...)`: load homograph consensus exclusions loudly and auto-promote recurring nikud / *rashei tevos* overrides into `nikud.learned_bigram_overrides` and `rashei_tevos.learned_rt_context_priors`.
- `make_core_pair_key(anchor_text, sefaria_ref)`, `make_witness_upgrade_key(old_ref, new_ref)`, `resolve_learning_path(run_dir, learning_path=None, *, repo_root=None)`: canonical key builders and shared run-dir isolation helper (temp directories outside `repo_root` return `None`).

---

## `smlib/chronology.py` (Chronological Witness Tiering & SQLite Migration)

- Canonical tiers: `TIER_TANAKH` (`1`), `TIER_CHAZAL` (`2`), `TIER_GEONIM_ZOHAR` (`3`), `TIER_RISHONIM` (`4`), `TIER_EARLY_ACHARONIM` (`5`), `TIER_LATE_ACHARONIM` (`6`), `TIER_MODERN_OR_SELF` (`7`), `PRIMARY_CLASSICAL_MAX_TIER` (`4`).
- `classify_witness_chronology(sefaria_ref, sql_category="") -> tuple[int, int | None]`, `clear_chronology_cache()`, `is_primary_classical_witness(...)`, `is_chronologically_eligible_upgrade(...)`, and `migrate_sqlite_chronology(db_path=DEFAULT_SQLITE_PATH)`.

---

## `smlib/corpus_quote_memory.py` (Auto-Mined Corpus Citation Memory)

- `DEFAULT_MEMORY_PATH` (`local_db/corpus_quote_memory.json`), `build_corpus_quote_memory(...)`, `load_corpus_quote_memory(memory_path=...)`, `find_memory_quote_matches(raw_text, memory_doc)`.

---

## `smlib/collective_motifs.py` (Collective Motif Clustering & Option C Builders)

- `DEFAULT_REGISTRY_PATH` (`local_db/collective_motif_registry.json`), `DEFAULT_MOTIFS_INDEX_PATH` (`data/indexes/collective_motifs.json`), `EXTERNAL_BMAK_RE`, `PROVIDER_PRECEDENCE`, `VALID_RELATIONS`, `extract_provider_from_ref(ref_str)`.
- `compile_vague_cue_pattern(store=None, *, learning_path=None)` and `discover_candidate_collective_cues(shard_docs, *, min_count=2)`: dynamic prefix-free collective cue compilation with automatic proclitic handling and `AdaptiveLearningStore` integration.
- `classify_cue_family(cue)`, `classify_cue_multiplicity(cue, cue_family=None)`, `target_candidate_count(multiplicity)`.
- `extract_base_locus_ref(...)`, `motif_content_stems(...)`, `compute_motif_signature(...)`, `cluster_vague_items_into_motifs(...)`, `match_item_to_registry(...)`.
- `deduplicate_and_fold_candidates(candidates, *, max_candidates=10)`, `detect_lineage_hints(candidates)`, `is_interrogative_cue(...)`, `question_window_boost(...)`.
- `build_collective_motifs_index(...)` and `build_collective_motif_registry(...)`: Option C dual-layer index and persistent registry builders.

---

## `smlib/citation_scorer.py` (Multi-Dimensional Citation Accuracy Scoring)

- `SCORER_VERSION`, `DIMENSIONS`, `ScoringWeights`, `AccuracyThresholds`, `DEFAULT_WEIGHTS`, `DEFAULT_THRESHOLDS`, `CitationCorpusContext` (`.from_sqlite(...)`, `.fetch_ref(...)`, `.idf(...)`).
- `score_citation(...)`, `score_maamar_citations(...)`, `score_work_authority_for_candidate(...)`, `should_auto_accept(cit, score_obj, ...)`, `audit_segment_completeness(doc)`, `find_cross_maamar_witness_upgrades(docs, ctx)`, `build_remediation_queue(docs, ctx, ...)`.

---

## `smlib.watchdog`
Hang-detection heartbeats, slow-item warnings, and hard stage/item deadlines:
- `WatchdogTimeoutError(RuntimeError)` with `.stage`, `.item_id`, `.elapsed_s`.
- `ProgressWatchdog(stage, total=None, *, heartbeat_s=15.0, warn_item_s=15.0, max_item_s=None, max_stage_s=None, logger=None)`: tracks stage start and per-item timing (`start_item`, `finish_item`, `tick`, `check_stage_deadline`) with non-TTY heartbeat flushes.

## `smlib.red_flags`
Stop-the-Line red-flag clustering, thread-safe loop circuit breakers, and pause reporting:
- `EXIT_RED_FLAG_PAUSE` (`4`), `RedFlagPauseError(RuntimeError)`, `RedFlagThresholds`, `DEFAULT_RED_FLAG_THRESHOLDS`, `RedFlagReport`.
- `normalize_error_signature(raw_msg)`: strips maamar/blind/batch IDs, long quoted payloads, hex hashes, and numeric literals so similar failures cluster together.
- `evaluate_stage_red_flags(stage, *, errors=(), total_items=None, accepted_count=None, rejected_count=None, canary_false_accepts=0, canary_total=0, skip_summary=None, watchdog_summary=None, extra_flags=(), thresholds=DEFAULT_RED_FLAG_THRESHOLDS) -> RedFlagReport`.
- `CircuitBreaker(thresholds=...)`: thread-safe `.record_success()`, `.record_error(reason, *, item_id="", detail="")`, `.triggered`, `.tripped_flag`, `.to_report(stage, *, total_items=None)`.
- `write_red_flag_pause_report(report, *, run_dir=None, log_path=None, log_issue=True)`, `clear_red_flag_pause_report(run_dir)`, `format_red_flag_banner(report, *, report_path=None)`.

## `smlib.editorial_sync`

- `ALWAYS_INTRO_STEMS`, `CONTEXT_INTRO_STEMS`, `CANONICAL_INTRO_STEMS`, `is_leading_intro_token(tok)`, `rt_overlaps(...)`, `source_stem_set(source_text_he)`, `token_matches_source(...)`: prefix-free canonical introducer stems and quote-token matching SSOT shared with `merge_extracted_citations.py`.
- `compute_quote_core(raw_full, cs, ce, canonical_excerpt_he="", *, tokens=None)`: computes whole-token `[q_cs, q_ce]` quote boundaries via Smith-Waterman alignment with conjunction/meta-tail trimming and zero mid-word slicing (D1: places `”` before proclitic `ש-`).
- `solve_sub_segment_boundaries(raw, subs, seg_cits, seg_self_refs=None, *, seg=None)`: bidirectional split-constraint solver honoring span/introducer vetoes, minimum displacement, rhetoric cues, and `step_he` lexical affinity.
- `sync_segment_editorial(seg, seg_cits, seg_self_refs=None, *, create_if_missing=True)` / `sync_shard_editorial(doc, *, create_if_missing=True)`: reconciles `sub_segments`, terminal punctuation, and `punct_edits` quote pairs (including unsplit segments).
- `verify_segment_editorial_parity(seg, seg_cits, seg_self_refs=None)`: in-memory cross-layer editorial parity check returning issue strings (zero schema changes).

## `smlib.obligation_ledger`

- `fold_construct_he(phrase)` / `strip_trailing_locator(phrase)`: normalize construct-chain definite articles (`תיקוני הזוהר` <-> `תיקוני זוהר`) and split trailing locators (`יערות דבש חלק ב` -> `יערות דבש`, `חלק ב`).
- `extract_segment_obligations(seg, *, alias_lookup, non_source_aliases=None, store=None, sqlite_cur=None, ner_spans=None)` / `audit_maamar_obligations(doc, ..., ner_spans_by_seg=None)`: harvests Two-Tier Reference Obligations across `rashei_tevos[].expanded_he`, raw aliases, syntactic markers, `glosses_he`, and Layer D `berel-linker-ner` spans, with intra-maamar anaphora resolution and `AdaptiveLearningStore` thresholds.
- `resolve_locator_obligation(clause_raw, book_prefixes, sqlite_cur, *, locator_prefix_override="", low_overlap_locator_policy="blind_first", limit=3)`: scoped SQLite search inside explicit locators with D2 blind-first top-3 escalation.
- `verify_obligations_discharged(docs, ...)` / `check_obligations_ratchet(summary, baseline_path)`: post-merge discharge verification and monotonically non-increasing corpus ratchet.

## `smlib.citation_actions`

- `ACTION_REGISTRY` / `execute_citation_action(doc, cit, *, flag, ctx=None, sqlite_cur=None, store=None, journal_path=None, registry_path=None, run_id="action_exec")`: self-tuning Tier D (span closure, self-citation drop), Tier R (named-work re-retrieval), and Tier B (canary-gated blind packet) flag executor with precision auto-degradation.
- `build_blind_action_packet(doc, cit, candidates, *, canary_decoys=None, seed=0)`: builds stateless `blind-mashgiach` packet hiding current pick and flag.
- `rollback_citation_action(journal_path, action_id, doc)`: restores `cit` from its `citation_actions.jsonl` `before_snapshot`.

---

## `smlib/works_registry.py` (Canonical Works, Authors, Corpora, Streams & Providers SSOT)

- Level-2 loader & projection API over v2.0.0 `local_db/works_registry.json` (`315+` works, `151` authors, `14` providers, `12` corpora including `liturgy`, `10` streams, `11` courts): `CorpusMeta`, `ProviderMeta`, `AuthorEntry`, `HomonymGuards`, `WorkEntry` (incl. `is_circular()`, `is_post_1926_or_copyrighted(cutoff_year=1926)`), `WorksRegistry`, `load_works_registry(path=None)`, `get_works_registry(path=None)`, `clear_works_registry_cache()`, `COURT_LABELS_HE`, `COURT_LABELS_EN`.
- Normalized taxonomy projections: `normalize_corpus_id`, `normalize_citation_category`, `get_corpus_meta`, `get_stream_labels_he`, `get_stream_labels_en`, `get_bucket_for_stream`, `get_court_labels_he`, `get_court_labels_en`, `get_book_order_meta`, `get_canonical_book_order`, `get_external_he_book_meta`, `get_stream_prefix_rules`, `get_chassidic_maharal_catalog`, `get_book_meta`, `get_chronology_prefix_overrides`, `get_known_work_metadata`, `get_authority_cue_seeds`, `get_work_acronym_set`, `get_halachic_work_ids`, `get_multi_volume_work_keys`, `iter_otzaria_targets`, `get_court_id`, `get_register`, `get_reliability`, `is_circular`, `is_post_1926_or_copyrighted`, `is_active_classical_work`.
- Provider, blacklist & homonym guards: `get_external_ref_prefixes`, `get_valid_providers`, `get_provider_precedence`, `get_provider_resolution_ranks`, `get_provider_prefix_map`, `is_external_ref`, `strip_external_ref_prefix`, `extract_provider_from_ref`, `normalize_provider_id`, `is_boundary_prefix_match`, `get_non_classical_blacklist`, `is_non_classical_text`, `get_generic_author_placeholders`, `check_external_homonym_guard`, `is_oral_family_work`.
- Reference lookups & web sync CLI: `lookup_sefaria` (preserving trailing spaces on prefixes like `"Rashi on "`, with separator-boundary guards and non-umbrella priority), `lookup_external(provider, ref_key, work_he="", repo_path="")`, `lookup_any`, `export_web_taxonomy`, `export_web_sefer_aliases`, `sync_web_lexicon` (`python -m smlib.works_registry --sync-web` / `--check-web`).

---

## `smlib/schemas.py` (Pydantic v2 Typed Verdict, Decision, Audit & Domain Schemas)

- Frozen Pydantic v2 models (`extra="forbid"` on strict models, `extra="allow"` only on `_ExtensibleSchemaModel` subclasses `InternalBlindKeyEntry`, `AuditRecordEvaluation`, and `AuditRecord`) enforcing canonical schemas across all blind/author stages and domain boundaries: `BlindCitationVerdict`, `ParallelScores`, `ParallelBlindVerdict`, `OptionCBlindVerdict`, `SelfRefBlindVerdict`, `TypoTriageVerdict`, `TypoBlindVerdict`, `ExpounderStage1Verdict`, `ExpounderStage2Verdict`, `VagueAuthorWitness`, `VagueAuthorDecision`, `CueAuthorDecision`, `SelfRefAuthorDecision`, `RTDisambiguationDecision`, `RTContextFeedback`, `LearnedGereshException`, `ExternalResolutionFeedback`, `LearnedExternalResolution`, `ExpounderFeedback`, `HydeExpansionDecision`, `InternalBlindKeyEntry`, `AuditRecordEvaluation`, `AuditRecord`, `ZoneToken`, `ZoneRule`, `CitationZone`, `ZoneCompatibilityOutcome`, `RerankSliceKey`, `CoreCitationOutcome`, `GirsaResolution`, `RangePlanTarget`, `RangePlan`, `RunScope`, `ReviewDeterministicIssue`, `ReviewShardSummary`, `ReviewPacketEntry`, `ReviewPacketManifest`, `SpanEdgeFeedback`, `HardNegativeCanaryRecord`, `AuditGateSummary`.
- Sharded Index, Topology & Concordance models (Phase 1 `2d3e08d`): `SciteCitationIntent` / `SCITE_CITATION_INTENTS`, `GraphNodeKind` / `GRAPH_NODE_KINDS`, `GraphEdgeKind` / `GRAPH_EDGE_KINDS`, `GraphTopologyNode`, `GraphTopologyEdge`, `GraphTopologyStats`, `GraphTopologyDocument`, `GraphDetailMaamarCard`, `GraphDetailHalachaOccurrence`, `GraphDetailHalachaBridge`, `GraphDetailRarePairOccurrence`, `GraphDetailExternalBridge`, `GraphDetailRarePairBridge`, `GraphDetailMashalOccurrence`, `GraphDetailMashalCluster`, `GraphDetailTriadNode`, `GraphDetailLineageTriad`, `GraphDetailExpounderSmOccurrence`, `GraphDetailExternalExpounder`, `GraphDetailAngleGroup`, `GraphDetailCitationExpounder`, `GraphDetailBeitAbbaCorpusRef`, `GraphDetailBeitAbbaOccurrence`, `GraphDetailBeitAbbaEcho`, `GraphSectionDetailsShard`, `KushyaAnchorRef`, `KushyaMatrixOccurrenceModel`, `KushyaMatrixClusterModel`, `KushyaQuestionEntry`, `KushyaIndexStats`, `KushyaIndexDocument`, `SourcesManifestBookSummary`, `SourcesManifestCategory`, `SourcesManifestDocument`, `ConcordanceMaamarEntry`, `ConcordanceOccurrence`, `ConcordanceTermEntry`, `ConcordanceTermsStats`, `ConcordanceTermsDocument`.
- Phase 2 Apparatus, Liturgy, Cross-Year Evolution & Blind-Gate models: `CitationCategory` / `CITATION_CATEGORIES` (incl. `"liturgy"`), `ExpounderStance` / `EXPOUNDER_STANCES`, `GirsaVariantKind` / `GIRSA_VARIANT_KINDS`, `CorrespondenceKind` / `CORRESPONDENCE_KINDS`, `CorrespondencePair`, `CorrespondenceCard`, `ExpoundingSourceEntry`, `DiyukCheckModel`, `HistoricalEraId` / `HISTORICAL_ERA_IDS`, `HistoricalEraBand`, `CrossYearAnchor`, `CrossYearEvolutionKind` / `CROSS_YEAR_EVOLUTION_KINDS`, `CrossYearEdgeProvenance`, `CrossYearEdge`, `CrossYearRow`, `CrossYearGroupBasis`, `CrossYearGroup`, `CrossYearCalendarBridge`, `CrossYearMatrixStats`, `CrossYearMatrixDocument`, `CrossYearBlindKeyEntry`, `CrossYearBlindVerdict`, `ExpounderV2BlindVerdict`, `GirsaWordDiffAnalysis`, `GirsaVariantBlindVerdict`, `ImplicitAllusionBlindVerdict`, `CorrespondenceBlindVerdict`, `Phase2BlindKeyEntry`, `Phase2EnrichmentTaskSummary`, `Phase2EnrichmentReport`.
- Shared run-scope & status-lattice helpers: `load_range_plan(run_dir)`, `extract_run_maamar_ids(run_dir)`, `resolve_run_scope(run_dir, maamarim_dir)` (supporting list/dict `deterministic_packets.json` and `split_units.json`), `load_corpus_shards(maamarim_dir)`, `load_scoped_shards(maamarim_dir, *, run_dir=None, all_shards=False)`, `resolve_citation_mode_and_status(...)`, `extract_raw_verdict_fields(...)`, and `trim_word_boundary`-backed claim normalization.

---

## `smlib/hebrew_norm.py` & `smlib/hebrew_text.py` (Recent Additions)

- `center_chiddush_excerpt(full_text, anchor_query, *, cited_excerpts=(), footnote_he="", max_len=720)`: asymmetric 20%/80% setup-to-chiddush excerpt windowing snapped to Hebrew sentence boundaries (with HTML tag cleanup and quote masking).
- `check_excerpt_footnote_entailment(excerpt_he, footnote_he)`: returns `(recall, matched_stems, total_footnote_stems)` verifying parallel excerpt grounding.
- `strip_raw_chunk_suffix(display_ref_he)`: strips trailing `(קטע ...)` and `#NNN` Otzaria chunk markers.

---

## `smlib/adaptive_learning.py` & `smlib/blind.py` (Recent Additions)

- `"span_alignment"` pipeline (`learned_left_edge_particles`, `suppressed_left_edge_particles`, `learned_dangling_angle_tails`) + `BASE_LEFT_EDGE_POLARITY_STEMS` (`{"לא", "אין"}`), `get_learned_left_edge_particles()`, `get_learned_dangling_angle_tails()`, `record_span_alignment_feedback()`, and `mine_corpus_span_edge_particles()`.
- `"core_citation.hard_negative_canaries"`: `record_hard_negative_canary()`, `get_hard_negative_canaries()`, and `build_hard_negative_canary_sampler(base_sampler, hard_negatives, *, hard_ratio=0.4)` in `smlib.blind`.

---

## `smlib.hebrew_ref_data`

Single source of truth for static Rabbinic Hebrew reference hierarchy, book-ordering, commentary-prefix, Bible/Talmud/Hilchot Rambam tables, and external provider mappings (`TANACH_BOOKS_HE`, `BAVLI_TRACTATES_HE`, `MISHNEH_TORAH_HILCHOT_HE`, `COMMENTATOR_PREFIXES_HE`, `SHEM_MISHMUEL_NODES_HE`, `CANONICAL_PREFIX_HE`, `EXACT_REF_OVERRIDES`, `NON_CLASSICAL_BLACKLIST`, `EXTERNAL_REF_PREFIXES`, `EXTERNAL_HE_BOOK_META`, `BOOK_ORDER_META`, `CORPUS_META`, `SHARED_TITLES_HE`, and sorted tuples); `scripts/hebrew_ref_data.py` is kept strictly as a thin backward-compatible re-export shim.

---

## `smlib/citation_graph.py`
Manages the dedicated local vector+graph SQLite store (`local_db/citation_graph.sqlite`) via `open_citation_graph()` with `citation_graph_nodes`, `citation_graph_edges`, `citation_angle_clusters`, and `paraphrase_bridges`, providing float16 vector encoding, Gram-Schmidt `gram_schmidt_delta()`, `mask_base_quote_tokens()`, `rank_edges_for_context()`, non-destructive online prototype updates (`record_edge_feedback()`), unified *Shem MiShmuel* + external `cluster_angles_for_base_ref()`, and paraphrase bridge persistence.

---

## `smlib/quote_worthiness.py`
Adaptive quote-worthiness gate (`evaluate_citation_worthiness()`, `compute_prose_log_odds()`, `has_local_explicit_cue()`) combining 68-volume *Shem MiShmuel* contrastive prose-vs-canon log-odds, `AdaptiveLearningStore` non-citational phrase/template suppression, Bayesian per-work unattributed precision, automatic homonymous title disambiguation, and substantive concept-allusion retention (`implicit_allusion`).

---

## `smlib/year_refs.py`
Offline canonical Sefaria-chapter -> Hebrew-year mapping for dated *Sefat Emet* (`1,785` chapters) and *Shem MiShmuel* (`838` chapters) sections backed by static `scripts/smlib/year_ref_map.json`: `YEAR_REF_MAP_PATH`, `load_year_ref_map()`, `lookup_year_he()`, `is_year_indexed_ref()`, `has_hebrew_year()`, `normalize_sefat_emet_year_header()`, and `build_year_ref_map()`.

---

## `smlib/disciple_witnesses.py`
Registry- and `AdaptiveLearningStore`-backed oral-master -> printed disciple-witness resolver (`DEFAULT_REGISTRY_PATH`, `clear_disciple_rules_cache()`, `load_disciple_witness_rules()`, `detect_oral_master_rule()`, `is_registered_disciple_witness_for_window()`, `make_disciple_witness_key()`, `find_disciple_witness_matches()`, `record_disciple_witness_learning()`) matching oral Chassidic masters (`harim_gur`, `kotzk`, `peshischa` in `local_db/authority_cues_registry.json`) to printed disciple works (`Sefat Emet`, `Peri Tzadik`, `Tiferet Shlomo`, `Mei HaShiloach`) via BM25 FTS5 + attribution-marker verification + `core_citation.learned_disciple_witnesses`.

---

## `smlib/phase3_indexes.py`
Deterministic Phase 3 index builders (`DEFAULT_BIUREI_MUSAGIM_CURATED_PATH`, `DEFAULT_ERA_AND_LINEAGE_CURATED_PATH`, `build_biurei_musagim_index()`, `build_era_and_lineage_index()`) compiling `data/indexes/biurei_musagim.json` (two-level Kabbalistic/Chassidic/Lomdic concept primers with proclitic-aware section/era-stratified corpus occurrences and SQLite root-source verification) and `data/indexes/era_and_lineage.json` (Sochatchov–WWI `5670–5686` era cards, yearly milestones, Who-is-Who dynastic lineage nodes, and strictly pre-1932 printed `oral_tradition` notes).

---

## `smlib/pipeline_manifest.py`
Declarative import-pipeline stage, out-of-band manual utility, and shared library registry (`PipelineStageSpec`, `PIPELINE_STAGES`, `STAGES_BY_ID`, `get_stage()`, `UtilityTrigger`, `ManualUtilitySpec`, `MANUAL_UTILITIES`, `UTILITIES_BY_ID`, `get_manual_utility()`, `SHARED_LIBRARY_MODULES`, `validate_manifest_dag()`, `validate_script_classification()`, `all_required_verifier_stages()`, `all_required_batch_kinds()`) verified by `scripts/verify_docs.py`, `tests/python/test_watchdog_and_codebase_guards.py`, and `tests/python/test_e2e_mini_pipeline.py`.

---

## `smlib/scale_budgets.py`
Declarative scale budgets and self-triggering sharding playbooks across growing corpus indexes, `local_db/pipeline_learning.json`, and `dist/` frontend outputs: `SCALE_BUDGET_RULES`, `RULES_BY_ID`, `evaluate_scale_budgets(*, repo_root=None, include_build_outputs=True, rules=SCALE_BUDGET_RULES) -> ScaleBudgetReport`, `find_bundled_corpus_chunks_in_dist_assets(dist_assets_dir)`, `format_exceeded_budget_error(res)`, and `format_warn_budget_notice(res)` (backed by `AssetManifestFileEntry`, `AssetManifestDocument`, `ScaleBudgetRule`, `ScaleBudgetCheckResult`, `ScaleBudgetReport`, and `OtzariaTargetPreflightReport` in `smlib.schemas`).

---

## Recent Additions (`smlib/cross_year.py`, `smlib/hebrew_text.py`, `smlib/adaptive_learning.py`)
- `smlib.cross_year`: `DEFAULT_VERIFIED_CROSS_YEAR_EDGES_PATH`, `load_verified_cross_year_edges()`, `save_verified_cross_year_edges()` (loaded automatically by `corpus_commit` and `rebuild_matching_indexes` so blind-verified cross-year edges survive every subsequent commit).
- `smlib.hebrew_text`: `RAW_CHUNK_MARKER_RE`, `has_raw_chunk_marker()`.
- `smlib.adaptive_learning`: `make_parallel_pair_key()`, `make_vague_cue_target_key()`, `make_selfref_pair_key()`, `make_quote_witness_key()`, `backfill_hard_negative_canaries()`, `check_channel_precision_red_flags()`.

---

## `smlib/adaptive_patterns.py`
Seed-registry + `AdaptiveLearningStore` (`pattern_registry`) overlay loader for Hebrew word lists, stop words, framing cues, and compiled regexes backed by `scripts/smlib/adaptive_patterns_seed.json`: `load_pattern_seed_registry()`, `get_effective_pattern_tokens()`, `get_effective_pattern_tuple()`, `get_seed_pattern_set()`, `get_seed_pattern_tuple()`, `load_effective_pattern_set_from_disk()`, `load_effective_pattern_tuple_from_disk()`, `compile_adaptive_regex(..., quote_flexible=True)`, `load_compiled_adaptive_regex_from_disk()`, `record_pattern_feedback()`, and `audit_pattern_registry_stats()`.

---

## `smlib/paths.py`
Canonical repository, `data/`, `local_db/`, SQLite, registry, and seed path constants (`ROOT`, `DATA_DIR`, `SHARDS_DIR`, `INDEXES_DIR`, `LOCAL_DB_DIR`, `DEFAULT_SQLITE_PATH`, `DEFAULT_LEARNING_PATH`, `ADAPTIVE_PATTERNS_SEED_PATH`, etc.) eliminating duplicated path derivations across pipeline scripts.

---

## `smlib.gold_overrides`
Read-only curated split-ledger overlay (`data/gold_overrides.json`) layered over empirical `local_db/pipeline_learning.json`:
- `GOLD_SCHEMA_VERSION`, `DEFAULT_GOLD_OVERRIDES_PATH`
- `resolve_gold_overrides_path(gold_path=None, *, learning_path=None) -> Path | None`
- `load_gold_overrides(gold_path=None, *, learning_path=None) -> GoldOverridesDocument` (`FileBackedCache`)
- `clear_gold_overrides_cache() -> None`, `make_gold_composite_id(pipeline, list_name, key) -> str`
- `overlay_gold_active_set(pipeline, list_name, empirical_set, *, gold_doc) -> set[str]`
- `overlay_gold_active_payloads(pipeline, list_name, empirical_payloads, *, gold_doc) -> dict[str, dict[str, object]]`
- `lookup_gold_entry(pipeline, list_name, key, *, gold_doc) -> GoldOverrideEntry | None`
- `write_gold_overrides_manual(entries, *, gold_path=None) -> Path` (restricted to `MANUAL_UTILITIES`)

## `smlib.offline_adjudication_cache`
Append-only content-addressed offline adjudication cache (`local_db/offline_adjudication_cache.json`):
- `CACHE_SCHEMA_VERSION`, `DEFAULT_ADJUDICATION_CACHE_PATH`, `AdjudicationTaskKind`
- `resolve_adjudication_cache_path(cache_path=None) -> Path` (honors `SM_ADJUDICATION_CACHE_PATH`)
- `compute_consonantal_text_hash(text_he: str) -> str`
- `compute_adjudication_key(text_he, candidate_ids, prompt_schema_version, *, task_kind=None) -> str`
- `load_adjudication_cache(cache_path=None) -> OfflineAdjudicationCacheDoc`
- `lookup_adjudication(*, task_kind, text_he, candidate_ids, prompt_schema_version, cache_path=None) -> OfflineAdjudicationRecord | None`
- `append_adjudication_records(records, *, cache_path=None, dry_run=False) -> dict[str, int]`
- `build_adjudication_record(...) -> OfflineAdjudicationRecord`

## `smlib.hybrid_witness`
WP2 hybrid witness retrieval, Sochatchov Bayesian priors, temporal-spiral self-refs, affine-gap Smith-Waterman quote slicing, and adaptive text learners:
- `derive_proclitic_tiers_for_tokens`, `is_tiered_stopword`, `consonantal_skeleton_token`
- `skipgram_hash128`, `extract_skipgram_hashes`, `build_pruned_skipgram_postings`
- `should_trigger_clause_vector_search`, `EmbeddedClauseVectorIndex`, `EmbeddedClauseHit`
- `score_sochatchov_bayesian_candidates`, `BayesianCandidateResolution`
- `resolve_temporal_spiral_selfref`, `SpiralSelfRefCandidate`
- `slice_quote_affine_smith_waterman`, `QuoteSliceResult`
- `learn_witness_ocr_confusions`, `learn_contextual_homograph_vocalization_priors`, `learn_witness_aligned_rt_expansions`, `mine_boundary_pmi_delimiters`, `calibrate_monotonic_l2_scorer_weights`


## `smlib.structural_crf`

Teacher-Student Structural CRF (`Kushya`, `Yesod`, `Mashal`, `Tirutz`) with length-bucketed Viterbi & Forward-Backward marginals, ring-composition opening-*pasuk* echo, cyclic re-entry, intra-paragraph Three-Span (`hinge_span`, `phrase_span`, `extent_span`) word-index + 3-consonant checksum extraction, boundary-PMI opener mining, and distribution drift watchdogs.


## `smlib.theme_generalizer`

WP4 Parashah-conditioned witness PMI (`-log P(witness | parashah)`), 8 Sochatchov halachic-to-aggadic operator detectors, typological entity posterior masking (`[PERSON]`/`[PLACE]`/`[BASE_PASUK]`) & alpha-blending, 8 dialectical dyads, soft marginal CRF topic gating, contrastive-twin veto (`contrasts_with`), holiday theme generalization (`ExScopeShare` + `exemplars[]` + `search_aliases_he[]`), and deterministic 3-tier semantic slugger replacing `auto-theme-*` IDs.


## `smlib.graph_predicates`

WP5 typed scholarly predicates (`resolves_tension`, `builds_on_avnei_nezer`, `extends_maharal`, `transfers_halachic_operator`, `reinterprets_pasuk_via`, `contrasts_with`, `co_develops`), longitudinal `evolves_into` chains with witness/operator deltas, Serrano multiscale disparity backbone filter, and MMR diverse neighborhood selector.


## Note 88 Additions (`smlib.citation_matcher`, `smlib.obligation_ledger`, `smlib.disciple_witnesses`, `smlib.hebrew_norm`)

- `smlib.citation_matcher.recover_leading_witness_particles(raw: str, cs: int, ce: int, witness_he: str, *, min_cs: int = 0, learning_path: Path | None = None, preloaded_stems: set[str] | frozenset[str] | None = None) -> int`: extends `cs` leftward over up to 2 witness-attested leading negation/quantifier/deictic particles (`quote_left_edge_particle_stems_he`) using ordered bigram verification against `witness_he`, returning the updated `char_start`.
- `smlib.obligation_ledger`: `fold_title_plene(phrase: str) -> str`, `is_postpositive_authority_span(raw: str, cs: int, ce: int) -> tuple[bool, int]`, `iter_explicit_quote_cue_windows(raw: str, *, learning_path: Path | None = None) -> list[ExplicitQuoteCueWindow]` (multi-stratum Tanach, Rabbinic, and Liturgical/Targumic quote-cue harvesting, with `iter_explicit_verse_cue_windows` retained as the Tanach slice), homonymous book-title framing guards in `extract_segment_obligations`, and `mine_and_record_note88_pattern_feedback(shard_docs, store, *, run_id: str) -> int`.
- `smlib.disciple_witnesses`: extended `DiscipleWitnessRule` / `DiscipleWitnessMatch` (`rule_kind` in `{"disciple_carrier", "parallel_redaction"}`, `category`, `cited_work_he`, `overlap_ratio`, `attribution_note_he`), `iter_indirect_witness_cue_spans(raw: str, *, registry_path: Path | None = None)`, and `format_indirect_witness_note_he(rule, sefaria_ref, display_ref_he)` unifying oral-master disciple carriers (*Sefat Emet*, *Peri Tzadik*) and parallel manuscript redactions (*Likkutei HaTorah* / *Kitvei HaAri* across Chaim Vital's *Shemoneh She'arim*, *Tzava'at HaRivash* in *Ba'al Shem Tov*).
- `smlib.hebrew_norm`: `parse_hebrew_number_words(text: str | None, *, min_val: int = 7) -> set[int]` (compositional Biblical ascending and Rabbinic descending cardinal number phrases), `extract_conceptual_stems(text: str | None, *, extra_expansions: Sequence[str] = ()) -> set[str]` (bidirectional `matching-lexicon.json` acronym equivalence, gematria <-> number-word `num:<N>` unification, and reflexive binyan folding), and `repair_impossible_phonological_nikud(pointed: str, next_cons: str = "") -> str`.

## Note 89 Additions (`smlib.citation_matcher`, `smlib.adaptive_learning`, `smlib.editorial_sync`, `smlib.sefaria_client`, `smlib.schemas`)

- `smlib.citation_matcher`: `recover_trailing_witness_tokens()`, `trim_trailing_dangling_anchor_tail()`, `refine_matched_span_edges()`, and `compute_localized_ngram_jaccard()` implementing symmetric Three-Plane right-edge witness alignment, inline gloss/conjunction tail clipping, contrapositive negation preservation, and localized n-gram Jaccard scoring.
- `smlib.adaptive_learning`: `BASE_RIGHT_EDGE_PARTICLE_STEMS`, `BASE_ANAPHORIC_SECTION_CUES`, `AdaptiveLearningStore.get_learned_right_edge_particles()`, `get_cocitation_partners()`, `get_boundary_pmi_closers()`, `get_learned_witness_upgrades()`, `record_witness_upgrade()`, `record_coordinated_authority_pair()`, `get_coordinated_pair_partners()`, `record_anaphoric_section_cue()`, `get_learned_anaphoric_section_cues()`, and `mine_corpus_nikud_and_rt_consensus(shard_docs, store, *, run_id)` closing open-loop readers/writers across span boundaries, co-citation tie-breakers, coordinated dual-authority pairs, primary witness upgrades, anaphoric section self-ref cues, nikud canonicals, and contextual *rashei tevos* priors.
- `smlib.editorial_sync`: `propose_long_segment_sub_segments(raw, seg_cits, seg_self_refs, *, threshold_chars=1600)` splitting oversized unsplit paragraphs at depth-0 `long_segment_split_transitions_he` pivots without bisecting anchors, plus `pre_locus_framing_markers_he` Parsha/Book locator trimming in `trim_anchor_token_bounds()`.
- `smlib.schemas`: `EditorialSubSegmentDict`, `TextTypoNoteDict`, `SelfRefAnchorDict`, and `SelfRefEntryDict` strict `TypedDict` payloads.


## `smlib.print_parity_apparatus`
14-category critical-edition apparatus, zero-token residual retrieval & lineage collapse, three-axis parallel taxonomy, Band-2 `biur_notes`, multi-stratum `CompositeSugyaThread` essays, cross-maamar `SugyaDossiersDocument` (`data/indexes/sugya_dossiers.json`), and whole-piece `BlueprintMatchesDocument` (`data/indexes/blueprint_matches.json`):
- `populate_citation_ellipsis_tails(doc, adjacent_verse_lookup)`
- `resolve_intra_maamar_knal_selfrefs(doc)`
- `promote_idiom_glosses_to_citations(doc, audits_list, existing_audit_ids)`
- `annotate_segment_band2_biur_notes(doc, musagim_entries)`
- `extract_quote_masked_residual_stems(text_he, cited_excerpts)`, `subtract_anchor_projection(query_vec, anchor_vecs)`
- `passes_residual_novelty_gate(sm_text_he, target_text_he, cited_excerpts, *, min_shared_stems=2, min_novel_ratio=0.25)`
- `collapse_anthology_and_shingle_duplicates(parallels, cited_excerpts)`
- `classify_parallel_three_axes(par, doc)`, `apply_cross_granularity_subsumption(parallels, citations, self_refs)`
- `backfill_expounder_stances(doc)`, `bind_apparatus_to_blueprint_moves(doc)`
- `discover_curated_multigranularity_parallels(shard_docs, audits_list, existing_audit_ids)`
- `enrich_shard_print_parity(doc, *, adjacent_verse_lookup, musagim_entries, audits_list, existing_audit_ids)`
- `build_sugya_dossiers_and_composite_threads(shard_docs, *, generated_at="") -> SugyaDossiersDocument`
- `build_blueprint_matches_index(shard_docs, *, generated_at="") -> BlueprintMatchesDocument`
- `record_print_parity_pattern_feedback(store, shard_docs, *, run_id="print_parity_apparatus")`

---

## `smlib.parallel`
Windows-spawn-safe `ProcessPoolExecutor` / `ThreadPoolExecutor` deterministic concurrency helpers with small-workload serial fallback and `SM_MAX_WORKERS` override:
- `resolve_sqlite_file_path(conn) -> Path | None`
- `resolve_worker_count(item_count, *, cap=8, min_items=4, max_workers=None) -> int`
- `run_process_map(fn, items, *, cap=8, min_items=4, max_workers=None, initializer=None, initargs=(), chunksize=1, on_result=None) -> list[R]`
- `run_thread_map(fn, items, *, cap=8, min_items=2, max_workers=None, on_result=None) -> list[R]`
- `run_named_tasks(tasks, *, cap=6, max_workers=None) -> dict[str, R]`

---

## `smlib.nikud_audit`
Single source of truth for deterministic `source_nikud` defect auditing shared by `prepare_citation_review_packets.py`, `ingest_user_report.py`, and `validate_data.py`:
- `NikudAuditDefect`, `HOMOGRAPH_TRAP_PATTERNS`, `SYNTACTIC_NIKUD_TRAP_RE`
- `is_talmudic_folio_locator(raw_tok: str) -> bool`
- `load_declarative_homograph_traps(rules_path: Path | None = None) -> tuple[tuple[str, str], ...]`
- `load_learned_malformed_bad_keys(learning_path: Path | None = None) -> frozenset[str]`
- `scan_segment_nikud_defects(seg, seg_citations=(), *, learning_path=None, rules_path=None, preloaded_malformed_bad=None) -> list[NikudAuditDefect]`
