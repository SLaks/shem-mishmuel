# 28 — Unified Cross-Language Sefer, Topic, and Citation Matching Architecture

## Summary

Eliminates divergence and redundant matching logic across backend retrieval, citation grounding, corpus indexing, dense embedding search, and client UI search by introducing a single shared cross-language lexicon ([web/matching-lexicon.json](../../web/matching-lexicon.json)), four pure-stdlib Python primitives (`smlib.hebrew_norm`, `smlib.work_matcher`, `smlib.topic_matcher`, `smlib.citation_matcher`), calibrated numpy-only dense search paths in `scripts/semantic_embeddings.py`, and a mirrored frontend ESM engine ([web/search-matcher.js](../../web/search-matcher.js)). Resolves `20/21` fragmented `ext-*` external works in `data/indexes/sources.json` into canonical corpus entries, fixes `Jerusalem Talmud Demai` double-prefixing and `Sifra DeTzniuta` miscategorization, clusters synonymous topics deterministically with anti-overmerge medoid guards (`aliases_he` and surviving `related_topic_ids`), fixes missing `self_refs` and authority-cue dense misses caused by stale `0.64`–`0.66` `e5-small` thresholds against `ein-mishpat-ai-1.7b`, and brings maqaf/acronym/plene/synonym matching to every UI search view.

---

## Details

### 1. Root Causes Isolated Across the Stack

1. **Fragmented Hebrew/Aramaic Normalizers (`7+` Incompatible Copies)**:
   `strip_nikud`, proclitic stripping, Piotrkow contractions (`הי'`, `שיהי'`, `אפי'`), *rashei tevos* expansion, gematria parsing/formatting, and snippet centering were duplicated independently in `citation_zone_matcher.py`, `external_source_resolver.py`, `parallel_retriever.py`, `fetch_tanach_and_refs.py`, `verify_and_resolve_extractions.py`, `build_external_cocitations.py`, `rashei_tevos_resolver.py`, and frontend `web/app.js` (where `stripNikudStr` even stripped Masoretic *maqaf* `U+05BE`, merging words in full-text search).
2. **Fragmented Sefer / Work Resolution & Prefix Bugs**:
   - `21` external sources in `data/indexes/sources.json` fell back to fragmented `ext-<hash>` books (such as `Otzaria:פרי עץ חיים#1355`, `JewishBooks:אבני נזר/אורח חיים/לד#16`, `Wikisource:מדרש רבה על ויקהל#15`, and `Otzaria:חידושי הרן (מיוחס לו) על שבת#182`) with raw `#chunk_id` or truncated `(קטע` labels.
   - Generic Sefaria category rules in `scripts/hebrew_ref_resolver.py` misclassified `Beur HaGra on Sifra DeTzniuta` under `Sifra` (`midrash_halacha` instead of `zohar_kabbalah`) and prepended a duplicate `"תלמוד ירושלמי ירושלמי "` on `Jerusalem Talmud Demai`.
   - Hebrew `X על Y` commentary strings (e.g., `Dicta:אברהם יגל על הרמב"ם`) risked colliding with the base target work (`הרמב"ם` -> `mishneh-torah`), while generic section titles (`אורח חיים`, `יורה דעה`) or 2-letter Hebrew numerals (`ט"ז`, `פרק ב"ח` vs `ב"ח`) needed token-boundary and quote-retention guards.
3. **Ad-Hoc Topic Clustering & Stale Dense Cosine Cutoffs**:
   - Single-pass greedy clustering in `assemble_and_merge.py` was input-order-dependent, lacked synonym group awareness, and risked transitive chaining across unrelated Chanukah, Paroh, and Shabbat angles.
   - `scripts/semantic_embeddings.py` imported `torch` upfront even for numpy-only SQLite search/cache hits, queried only raw `work_key` slugs in `citation_embeddings_fast` (missing multi-volume works like `אבני נזר`), and allowed callers (`authority_cue_scanner.py` `0.66`, `temporal_selfref_resolver.py` `0.64`, `search_shem_mishmuel_dense` `0.65`) to apply stale `e5-small` cosine cutoffs to `2048d` `ein-mishpat-ai-1.7b` vectors whose relevant cosine range starts at `0.28`–`0.40`.

### 2. Unified Architecture & Module Contracts

1. **Single Shared Lexicon ([web/matching-lexicon.json](../../web/matching-lexicon.json))**:
   Stores `final_letters`, `divine_name_tokens`, `piotrkow_contractions`, `search_abbreviations` (`~170` Rabbinic & Aramaic acronyms), `aramaic_hebrew_equivalents`, `stopwords_he`, `intro_strip_phrases`, `sefer_aliases` (tightened to separate *Teshuvot HaRashba* vs *Chiddushei HaRashba*, *Bnei Yissaschar* vs *Agra DeKallah*, *Tanya* vs *Torah Or*, and *Chidushei Agadot Maharal* vs *Maharsha*), `topic_synonym_groups` (`26` Chassidic/lomdus synonym clusters), and `mashal_motifs` (`12` parable motif families).
2. **Pure-Stdlib Python Core Modules (`scripts/smlib/`)**:
   - `scripts/smlib/hebrew_norm.py`: maqaf-safe `norm_search_text`, `expand_piotrkow_contractions`, `expand_search_abbreviations`, `skeleton_vav_yod`, `strip_proclitics`, `core_hebrew_stem`, `aramaic_stem_norm`, `aramaic_skeleton`, `stem_hebrew_word` (including feminine construct `-ת`/`-ה`), `tokenize_hebrew`, `parse_hebrew_gematria`, `int_to_hebrew_gematria`, and `center_excerpt`.
   - `scripts/smlib/work_matcher.py` + `scripts/smlib/works_registry.py`: `norm_work_title`, token-bounded `_match_lexicon_sefer_item` with `X על Y` commentator scoping and <=2-char acronym quote preservation, `canonical_work_key`, `resolve_external_book_meta` (`20/21` `ext-*` resolution), `zohar_daf_to_parsha_refs`, `ref_aliases`, `expand_anchor_refs`, `hebrew_display_to_sefaria_refs`, `repair_malformed_sefaria_refs`, `is_work_consistent`, `ref_matches_display_he`, and `derive_hilchot_keyword_map` (spanning all `83` Rambam treatises).
   - `scripts/smlib/topic_matcher.py`: `TopicMatchConfig`, `extract_topic_signature`, `topic_similarity`, order-independent medoid-guarded `cluster_topics` (`aliases_he`, maamar occurrence dedup, surviving `related_topic_ids`, and the dense-merge anti-overmerge guard requiring `merge_embed_jaccard_min=0.45` and `n_shared >= 2`), `match_mashal_motifs`, and `expand_sefaria_topics_for_refs`.
   - `scripts/smlib/citation_matcher.py`: `CitationMatchConfig`, `expand_quote_for_matching`, `extract_content_words`, `extract_query_terms_for_fts`, `extract_directional_claim_window`, `asymmetric_word_overlap`, `compute_strict_overlap`, `find_anchor_span_in_segment`, and `calibrated_dense_min_score`.
3. **Dense Embeddings & Derived Index Builder**:
   - `scripts/semantic_embeddings.py` separates `_import_numpy()` from `_import_ml()` + `_inference_context()`, adds calibrated `selfref_min_score` (`0.40` vs `0.74`), `topic_merge_min_score` (`0.82` vs `0.88`), and `topic_related_min_score` (`0.55` vs `0.78`), indexes `citation_embeddings_fast` by both raw `work_key` and multi-volume `canonical_work_key`, defaults `search_shem_mishmuel_dense` to calibrated `selfref` threshold, supports `use_fast_index=True` in `search_book_scoped_dense`, and exposes offline-safe `encode_topics_for_matching`.
   - `scripts/rebuild_matching_indexes.py` deterministically regenerates `data/indexes/sources.json`, `data/indexes/topics.json` (optionally with `--use-embeddings`), and `data/indexes/graph.json`.
4. **Frontend Unification ([web/search-matcher.js](../../web/search-matcher.js) & [web/app.js](../../web/app.js))**:
   Mirrors `hebrew_norm`, `sefer_aliases`, and `topic_synonym_groups` from `web/matching-lexicon.json` across `matchesTocQuery`, all `5` subtabs of `renderTopicsView` (including `aliases_he`), `renderSourcesView`, and `openSearchModal` (`findFullTextMatch` score ranking and raw character-offset `<mark>` spans).

### 3. Verification

- Added Python regression suite `tests/python/test_unified_matching.py` and Node ESM test suite `tests/js/search-matcher.test.js`.
- Verified under standard Python (`python`), optimized bytecode (`python -O`), `C:\Python311\python.exe` (with `torch` installed), `scripts/verify_docs.py`, `node --test`, `npm run build`, and `scripts/validate_data.py` after index rebuild.
