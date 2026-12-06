## 2. Updated Execution Plan (Current Baseline: `0c5513f`)

### Phase 0 — Zero-LLM Registry, Retrieval Parity & Hard-Positive Eval Harness (Code/Docs Commits)

1. **Canonical `local_db/works_registry.json` + Loader in `scripts/smlib/`**:
   - Exact `(provider, repo_path | sefaria_index)` bindings (eliminating Otzaria homonym traps), `10` top-level `intellectual_stream` enums (adding `mussar_machshavah`), `court_id` (`sochatchov`, `kotzk`, `peshischa`, `gur`, `izbica`, `radzin`, `lublin_kozhnitz`, `besht_maggid`, `chabad`, `breslov`, `galicia_hungary`), `author_death_year`, `license_class`, `reliability` (`primary` vs `oral_tradition`), and `register` (`he` / `aramaic` / `halachic`).
   - Rewire [smlib/catalog.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/smlib/catalog.py), [parallel_retriever.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/parallel_retriever.py#L381-L404) (`classify_candidate`), and [semantic_embeddings.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/semantic_embeddings.py#L325-L347) (`_ext_stream_for_work`) onto the single registry.
   - Fix `"Derekh Chayyim"` in [smlib/catalog.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/smlib/catalog.py#L641), add `"steinsaltz"` to `NON_CLASSICAL_BLACKLIST` in [hebrew_ref_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/hebrew_ref_resolver.py), purge the `2,356` Steinsaltz rows via `purge_polluted_sefaria_rows()`, and reclassify SQLite (`expand_parallel_corpus.py --index`) to clean `kabbalah_rishonim` (`41.8k` Mishnah, `29.7k` Bavli, `4.7k` Maharal) and move *Shela* (`5,006`) out of `classic_chassidus`.
2. **Chasidus Retrieval Parity in [parallel_retriever.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/parallel_retriever.py)**:
   - Remove the `L735` anti-Chasidus BM25 filter and `L710–713` 8-work `LIKE` whitelist; use per-stream top-N BM25 quotas.
   - Add **Opening-Anchor** matching (first 150 chars `כתיב`/`במדרש`/`בגמ'` -> `mavo.opening_anchor` + `cited_refs`), **Calendar-Anchored** same-parsha/moed mining (`_SEC_ID_TO_NODE_NAMES`), **`q_halacha`** wired from `mavo.core_yesod.halacha_to_chassidus_bridge` (`relationship_type="halachic_bridge"`, dropping the `has_beit_abba_cue` lock), and **Sefaria Topic-Graph** bridging from `Sefaria-Export` `misc/topic_graph.csv`.
   - Replace global pre-filter cutoffs with per-stream thresholds + cross-register exemption (rare shared anchor `IAF > median` + chunk `dense_cos >= 0.44`, plus `czm.aramaic_stem_norm` applied to both query and target tokens strictly when `register == "aramaic"`).
   - Implement the **Two-Tier Slate**: core `6–8` across buckets + **Chasidus Constellation** (up to `6`, `<= 1` per `court_id`, without anti-Chasidus `rare_stream_bonus`).
3. **`beit_abba_echo` Clustering**: MinHash-cluster the `1,070` `אאמו"ר` spans across `shem_mishmuel_corpus` via [temporal_selfref_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/temporal_selfref_resolver.py) / [build_beit_midrash_graph.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/build_beit_midrash_graph.py) (excluding circular *Neot HaDeshe* / late *AN al HaTorah* compilations).
4. **Hard-Positive Eval Harness (`scripts/eval_parallel_recall.py`)**:
   - Positives: **`71` curated `external_source_overrides.json` citations** + `~100` masked inline `citations[]` (unmasked from `excluded_refs` & co-citation anchors, stratified `>= 10`/stream) + `434` shipped parallels.
   - Hard negatives: existing blind rejections + canary decoys. Metric: per-stream `Recall@50` and `MRR`.
5. **Docs & Tests**: Add `docs/engineering-fixes/25-...md`, update [INDEX.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/docs/engineering-fixes/INDEX.md), and verify all `144+` tests under `python` and `python -O` plus `verify_docs.py`.

### Phase 1 — Bulk Corpus Expansion (`Sefaria-Export` + Open Corpora) & Embedding Upgrade (Data Commits)

6. **Whole-Work `Sefaria-Export` Ingestion**:
   - Replace `TARGET_PARALLEL_WORKS` regex slices in [expand_parallel_corpus.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/expand_parallel_corpus.py) with registry-driven HTTPS pulls from `https://storage.googleapis.com/sefaria-export` (full open-licensed **Chasidut** [`459` entries], **Maharal**, **Musar** [`188`], **Kabbalah** [`319`], and **Rishonim Parshanut** across all 5 Chumashim + Moadim) and bulk-load **`links/links0.csv..links17.csv`** + **`misc/topic_graph.csv`** (also picking up links for the `78` newly resolved `b777247` anchors).
   - Add `local_db/corpus_coverage.json` and `verify_stage_outputs.py --stage corpus-coverage`.
2. **Exact-Path Non-Sefaria Gap Fill (`scripts/ingest_otzaria_parallels.py` + `chabadlibrary`)**:
   - Ingest verified public-domain Otzaria works (*Emet VeEmunah*, *Sefat Emet al HaShas*, *Likkutei Halakhot*, R. Tzadok minor works, *Pri HaAretz*, *Avodat Yisrael*, *Magen Avot*, *Torat Emet*, *Agra DePirka*) + open ChabadLibrary *maamarim* (provider already wired in Note 24) + check Otzaria/Wikisource for the specific missing works flagged by the `88` `locus_not_matched` entries (*Kol Simchah*, *Butzina DiNehora*, Radbaz *Ta'amei HaMitzvot*, Arizal *Likkutei Torah*), deduplicated with `epc.make_shingles`.
3. **Zero-LLM Co-Citation Mining With `Sefaria/berel-linker-ner` (+ Optional `Sefaria/BeRTevot`)**:
   - Extend [build_external_cocitations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/build_external_cocitations.py) with regex + local CPU `Sefaria/berel-linker-ner` over Chasidic/Maharal/Mussar `segments` and external chunks, resolving spans via `hebrew_display_to_sefaria_refs()` (from Note 24).
   - Optionally evaluate `Sefaria/BeRTevot` for context-aware abbreviation expansion during indexing/search.
4. **Upgrade Embeddings & Chunk `external_segments` (Replacing `bge-m3` Plan)**:
   - Remove the `max_chars=540` cap in [semantic_embeddings.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/semantic_embeddings.py), adopt `patot`-style section-bounded segment grouping + singleton splitting, and chunk `external_segments` (currently `0` chunked rows!).
   - Benchmark on `scripts/eval_parallel_recall.py` (`embedding_meta` enforces atomic rebuilds):
     - **Option A (Local CPU, Open-Weights)**: `ai-arie/ein-mishpat-ai-0.6b` (`1024d`, `MRR 0.9006`, native `parallels` / `sources_of_ruling` / `related` prompts).
     - **Option B (Highest Accuracy, Open-Weights)**: `ai-arie/ein-mishpat-ai-1.7b` (`2048d`, `MRR 0.9812`, `KesherBench 0.545`; one-time cloud GPU / overnight CPU corpus encode + `~0.5s/maamar` local CPU queries + optional precomputed vectors from `ai-arie/ein-mishpat-ai-index`).
     - **Option C (Zero-GPU API)**: `gemini/gemini-embedding-001` (`768d`, `MRR 0.9589`).
   - **Bonus pass**: Re-run [authority_cue_scanner.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/authority_cue_scanner.py) with the upgraded embeddings against the `88` remaining `locus_not_matched_in_available_text` citations to close Maharal/Zohar/Midrash/Ari paraphrase gaps in the same sweep.

### Phase 2 — Blind-Gate Context, Chronology Guardrails & Full-Sefer Scaling
 1. **Discourse-Framed Blind Packets & Convergence Controls**:
    - Prepend `150`-char *Shem MiShmuel* catalyst to grouped `sm_txt` (`~+2.1 KB/batch`) and format `tgt_txt` as `140`-char `:1` discourse head + `...` + `680`-char centered locus (`0` net byte growth, keeping `26–30` pairs/batch `< 42 KB` with symmetric canary decoys).
    - Cap `<= 12` candidates/maamar entering blind, enforce structural agreement for dense-only hits, and auto-tighten thresholds if Stage 1 acceptance drops `< 35%`.
 2. **Chronology & Provenance Enforcement ([validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py))**:
    - Exclude copyrighted post-1926 texts and link-only parallels in v1; require `author_death_year < maamar_year_ce` on `lineage_root`; mark oral anthologies as `reliability="oral_tradition"` (never `lineage_root`).
 3. **Sharded Static Data & UI Grouping**:
    - Shard `data/audits/audits.json` into lazy-loaded `data/audits/<section_id>.json` and add court-grouped Tier 1 tabs in [web/app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js) before scaling toward all `2,722` maamarim.

### Phase 3 (Conditional) — Flash *Inyan* Tagging

- Trigger only if Phase 0–2 `eval_parallel_recall.py` still shows under-recall on purely conceptual Chasidus parallels after `Sefaria-Export` + `topic_graph.csv` + `ein-mishpat-ai` embeddings.

---

Let me know if you want to begin **Phase 0** now and which embedding target (**`ein-mishpat-ai-0.6b`**, **`ein-mishpat-ai-1.7b`**, or **`gemini-embedding-001` 768d**) you want to optimize for!
