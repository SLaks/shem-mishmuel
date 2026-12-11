# 38 — Collective Motif Clustering, Multi-Witness Grounding & Adaptive Cue Learning

## Summary

Upgrades Step 6B vague-attribution grounding from a 1-winner-per-occurrence lookup into an adaptive, multi-witness **Collective Motif Clustering** architecture (`scripts/smlib/collective_motifs.py`), backed by an **Option C Dual-Layer** storage model (`collective_witnesses[]` + `motif_id` on shard citations paired with a single global `data/indexes/collective_motifs.json` index), persistent 0-token motif reuse (`local_db/collective_motif_registry.json`), motif-scoped `AdaptiveLearningStore` feedback, and full frontend exposure in both citation drawers and a new `/topics/motifs` study view.

## Details

### 1. Epistemic Guarantee for "Wrong Question" Distractors
A passage quoting a shared base Gemara phrase (such as `לשנה אחרת קבעום` on *Shabbat* 21b) cannot be deterministically classified as "wrong question" by regex alone because single passages frequently raise multiple questions in the same paragraph (e.g., *Yismach Moshe, Vayeshev* 9:5 discusses both the *Beis Yosef*'s 7-vs-8-days question and `דלמה המתינו על שנה אחרת`). The pipeline therefore enforces three invariants:
1. **Soft Retrieval Boost Only**: `question_window_boost()` adds up to `+18.0` when interrogative cues and non-anchor content stems appear within `+-200` characters of the shared locus, and never hard-drops candidates.
2. **Provably-Disjoint Canary Decoys**: `vague_blind` Canary Decoys are never sampled from unverified passages sharing the same anchor phrase; they continue to require zero shared bigrams, `< 0.15` token overlap, and distinct works.
3. **Blind-Verified, Motif-Scoped Learning (`vague.rejected_motif_targets`)**: Rejections from `blind-mashgiach` (strictly post-Canary gate) are recorded under `f"{motif_signature}|{sefaria_ref}"` in `local_db/pipeline_learning.json`, suppressing wrong-question distractors only for that specific motif while leaving the reference eligible for other motifs.

### 2. Shared Clustering, Adaptive Cues & Local-First Multi-Provider Harvesting
- **Prefix-Free Adaptive Cue Compiler (`compile_vague_cue_pattern`)**: Generates the cue regex dynamically from prefix-free Hebrew attribution roots and collective nouns (`ספרים`, `ספה"ק`, `מפרשים`/`מפורשים`, `ראשונים`, `אחרונים`, `פוסקים`, `מקובלים`, `חכמי האמת`) with automatic proclitic prefixes (`(?:[ושדכבלמה]{1,2})?`) and `AdaptiveLearningStore` hooks (`vague.learned_collective_cues`, `vague.suppressed_collective_cues`), plus `discover_candidate_collective_cues()` for organic discovery.
- **Grammar-Driven Multiplicity**: `classify_cue_multiplicity()` routes `collective_plural` cues (`והקשו בספרים`, `ותמהו המפרשים`, `קושית הראשונים`, `והקשו האחרונים`) to `10` work-diverse shortlist slots and `singular` cues (`בכתבי האריז"ל`, `זוה"ק במק"א`) to `5`.
- **Cross-Year Motif Clustering**: `extract_base_locus_ref()` + `compute_motif_signature()` pair the nearest explicit locus in the segment with proclitic-stripped vav/yod content stems so equivalent questions across years (`chanukah-5672-04` and `chanukah-5673-04`) share a single canonical `motif_id` and 1 grouped authoring/verification pass.
- **Local-First Multi-Provider Retrieval & Folding**: `fetch_vague_sefaria_candidates.py` harvests directly from `segments_fts` (`JOIN` on `sefaria_ref`, `word_count <= 2500`), `external_segments_fts` (`JOIN` on `ext_ref`, `word_count <= 2500`—unlocking *Avnei Nezer*, *Otzaria*, *JewishBooks*, *Wikisource*, and *Dicta*), base-locus commentaries, and `cocitations`/`external_cocitations`. `deduplicate_and_fold_candidates()` deduplicates identical passages under `sefaria > jewishbooks > otzaria > wikisource_he > dicta_library`, folds multiple loci in one work into `also_in_refs[]`, enforces `era_year <= 1926`, and annotates inter-source references via `detect_lineage_hints()`.

### 3. Option C Dual-Layer Schema, Atomic Commits, Validation & UI
- **Schemas & Parity**: `schema/maamar.schema.json` adds optional `motif_id` and `collective_witnesses[]` (`$defs/CollectiveWitnessSummary`); `schema/collective-motifs.schema.json` validates `data/indexes/collective_motifs.json` (linked from `manifest.json` `entrypoints.collective_motifs`). `scripts/smlib/corpus_commit.py` regenerates both `collective_motifs.json` and `local_db/collective_motif_registry.json` atomically during corpus commits, and `scripts/validate_data.py` + `verify_stage_outputs.py` enforce 1:1 index parity, `quote_spans` bounds, and 100% cross-year ref consistency across every shard sharing a `motif_id`.
- **Frontend Exposure (`web/app.js`, `web/router.js`, `index.html`, `web/styles.css`)**:
  - **Citation Drawer**: Displays a collective source-count badge, `"Additional Classical Sources"` (`מקורות נוספים בספרים`) cards with relation/era/provider tags and expandable `<details>` highlighted excerpts, and `"Also Discussed in Shem MiShmuel"` (`מופיע גם בשם משמואל`) cross-year navigation chips.
  - **Topics Subtab (`/topics/motifs`)**: Searchable index of all clustered collective motifs with witness breakdowns and clickable cross-year occurrences.

### 4. Verification
- Covered by `tests/python/test_collective_motifs.py` (`uv run ruff check`, `uv run ty check`, `uv run pytest -n auto`, `uv run python -m unittest discover -s tests/python`, `uv run python -O -m unittest discover -s tests/python`, and `uv run python scripts/verify_docs.py`).
