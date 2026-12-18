# 66 — Audit-Driven Citation, Highlighted-Span & Parallel Systemic Pipeline Fixes

## Summary

Implements all 8 architectural fixes identified in the 15-maamar stratified frontier audit and 286-shard deterministic scan (Note 65), including **adaptive-learning left-edge polarity/clause particle extension** (replacing hardcoded negation lists with corpus-mined, suppression-capable `AdaptiveLearningStore` feedback), **asymmetric setup-to-chiddush parallel excerpt framing**, **cue-masked lexical fidelity and work-dispersion entropy gating**, **complete grounded `angle_label_he` redesign**, **laminar `quote_spans` x `diyuk_span` enforcement and self-verifying `girsa_variant_note_he`**, **clause-scoped expounder matching and deduplication**, **honest `source_text_available=False` score capping (`<= 0.45`) with 2-stage core-Sefaria rescue and strict Tier 5+ `cited_via` rules**, **parallel DH-in-segment verification with Otzaria heading resolution and same-stratum Midrash recension banning**, and **hard-negative Canary recycling with Step 7B post-merge `P0` auto-audit gating**.

## Details

1. **Fix 1 — Asymmetric Setup-to-Chiddush Parallel Excerpt Windowing & Footnote Entailment** (`scripts/smlib/hebrew_norm.py`, `scripts/parallel_retriever.py`):
   - Added `center_chiddush_excerpt()` stripping HTML tags (Otzaria), splitting on safe Hebrew sentence boundaries that preserve Rabbinic abbreviations, masking tokens already present in `cited_excerpts`, weighting `footnote_he` stems 2x over `anchor_query` stems, and framing an asymmetric 20% lead-in / 80% forward window snapped to complete sentence boundaries.
   - Added `check_excerpt_footnote_entailment()` measuring content-stem recall of a parallel footnote against its displayed excerpt.
   - Replaced symmetric `center_excerpt()` calls in `parallel_retriever.py` with `center_chiddush_excerpt()`.

2. **Fix 2 — Claim-vs-Cue Masking, Work-Dispersion Entropy Guard, Intra-Maamar Anaphora & RT Shadow** (`scripts/smlib/quote_worthiness.py`, `scripts/smlib/citation_scorer.py`, `scripts/citation_zone_matcher.py`):
   - Exported a single `strip_cue_and_formula_tokens()` and `is_generic_cue_or_stock_formula()` from `smlib.quote_worthiness` so lexical fidelity and relevance measure the substantive claim rather than introducers (`כמ"ש הרמב"ן`, `בזוה"ק`, `בכמה מקומות`).
   - Added `_anchor_work_dispersion()` using `rowid`-joined `segments_fts` `NEAR(..., 2)` queries (`LIMIT 60`) to block short unattributed stock idioms matching `>= 8` distinct works (`HIGH_DISPERSION_STOCK_IDIOM`, `relevance <= 0.55`). Both `GENERIC_CUE_OR_GLUE_ANCHOR` and `HIGH_DISPERSION_STOCK_IDIOM` are enforced as `hard_flags` blocking `should_auto_accept()`.
   - Added `resolve_intra_maamar_anaphora()` (`במ"ר שם`, `המ"ר`, `בזוה"ק שם`, `ברש"י שם`) and `expand_anchor_rt_shadow()` (expanding Rabbinic acronyms like `פא"פ` as a read-only shadow query).

3. **Fix 3 — Grounded, Complete `angle_label_he` Redesign** (`scripts/smlib/citation_graph.py`, `scripts/citation_expounder_pipeline.py`):
   - Replaced truncated `"כיוון: ..."` labels with `clean_complete_angle_phrase()` (never prepends `"כיוון: "`, trims cleanly at clause punctuation, and pops dangling trailing prepositions/conjunctions/quoting verbs using `_BASE_DANGLING_ANGLE_TAIL_STEMS` unioned with `AdaptiveLearningStore.get_learned_dangling_angle_tails()`).
   - Preserved backward compatibility in `is_clean_angle_label_he()` (including quoted Divine-Name endings like `ה'`) while rejecting mid-clause tails and unbalanced brackets.
   - Added `is_angle_label_grounded_in_maamar()` and a multi-member / expounder gate in `run_stage0()` and `merge_s2()` so singleton citations never receive chopped copies of `seg.step_he` and cross-maamar bleeds are stripped.

4. **Fix 4 — Adaptive-Learning Left-Edge Polarity/Clause Particles, Laminar Spans & Self-Verifying Girsa** (`scripts/smlib/schemas.py`, `scripts/smlib/adaptive_learning.py`, `scripts/citation_highlighter.py`, `scripts/citation_chain_builder.py`, `scripts/validate_data.py`):
   - Added `SpanEdgeFeedback` and the `"span_alignment"` pipeline (`learned_left_edge_particles`, `suppressed_left_edge_particles`, `learned_dangling_angle_tails`) in `AdaptiveLearningStore` seeded minimally with `BASE_LEFT_EDGE_POLARITY_STEMS = {"לא", "אין"}`.
   - Added `mine_corpus_span_edge_particles()` to discover and auto-promote recurring Hebrew/Aramaic polarity/edge particles (`min_count=2`, `min_distinct_sources=2`, `min_rate=0.85`) when dropped right before `quote_spans` and evidenced in `source_anchor.exact_text` or within 2 words left of `source_anchor.char_start` in `source_raw`.
   - Wired `_extend_span_for_leading_edge_particle()` into `find_quoted_spans()` (matching `p_stem` via `matches_with_proclitics`, optionally including multi-word negation introducers like `כיון` before `שלא`), relaxed `min_unhighlighted_words = 2` for 12–20 word partial excerpts (`<= 72%` coverage), added `enforce_laminar_quote_and_diyuk_spans()` (plus a matching `validate_data.py` error check), and blocked bare source cues (`ברש"י`, `בתוס'`, `בזוה"ק`) from `find_diyuk_span()`.
   - Added `sanitize_and_verify_girsa_note()` (replacing `"שבספריא"` with `"בנוסח המקרא"` / `"בנוסח המקור"` and dropping notes contradicting `canonical_excerpt_he`) and `detect_polarity_flip_variant()` (proclitic-aware negation-drop detection).

5. **Fix 5 — Clause-Scoped Expounders & Intra-Maamar Deduplication** (`scripts/citation_expounder_pipeline.py`, `scripts/shard_finalizer.py`):
   - Added `extract_commentary_dh_lemma()` and `commentary_matches_quoted_clause()` so commentaries on long verses (`>= 8` words) must overlap the quoted clause rather than the unquoted verse half.
   - Added `deduplicate_maamar_expounders()` removing duplicate `(base_ref, expounder_ref)` entries across each maamar and collapsing near-duplicate Rishonim (`>= 0.75` 3-shingle Jaccard on the same citation), wired into both `merge_s2()` and `shard_finalizer.finalize_shard()`.

6. **Fix 6 — Honest `avail=False` Score Cap, Core-Sefaria 2-Stage Rescue, Strict `cited_via` & Chunk Scrubbing** (`scripts/smlib/citation_scorer.py`, `scripts/authority_cue_scanner.py`, `scripts/citation_chain_builder.py`, `scripts/smlib/hebrew_text.py`, `scripts/prepare_citation_review_packets.py`):
   - Capped `source_text_available=False` citations at `0.45` across `lexical_fidelity`, `relevance`, and `composite_score` (replacing the inflated `0.72` constant).
   - Added `_derive_sefaria_hosted_core_works()` (derived from `WorksRegistry`, checking `bool(w.sefaria_prefixes)`) and 2-stage `rescue_core_sefaria_work_ref()` (`rowid`-joined FTS5 `NEAR` then relaxed fallback) in `authority_cue_scanner.py`.
   - Removed `and outer.get("source_text_available", True)` from `_are_chained_outer_inner()` so all Tier >= 5 parents (available or unavailable) require explicit local attribution (`has_local_explicit_cue`), required explicit quoting verbs in Rule 3 sequential gaps, and added Avnei Nezer / Chiddushei HaRim / Kol Simcha / Kotzk cues to `quote_worthiness.py`.
   - Added `strip_raw_chunk_suffix()` in `smlib.hebrew_text` and scrubbed `(קטע ...)` / `#NNN` from `collective_witnesses`.

7. **Fix 7 — Parallel DH-in-Segment Gate, Otzaria Heading Resolver, Same-Recension Midrash Ban & Auto Backfill** (`scripts/parallel_retriever.py`, `scripts/validate_batch.py`, `scripts/smlib/citation_matcher.py`):
   - Added `resolve_otzaria_display_ref_he()` extracting clean HTML/siman headings (`<h1>`–`<h3>`, `<b>`, `סימן`, `פרשת`, `ד"ה`) instead of bare titles or `#NNN` / `(קטע ...)` chunk markers.
   - Added `derive_segment_anchored_dh()` and matching `validate_batch.validate_parallel()` checks ensuring DHs anchor in the target segment and never repeat `>= 3` times in one maamar.
   - Extended `is_quote_only_parallel()` with optional `target_ref` / `target_category` parameters rejecting same-stratum Midrash/Aggadah recensions (`>= 0.55` overlap and `< 12` novel stems).
   - Auto-ran broadened zero-parallel retrieval inside `parallel_retriever.cmd_retrieve()` whenever any in-scope shard returns `0` candidates.

8. **Fix 8 — Hard-Negative Canary Recycling, Typo-Shadow Pre-Lookup & Step 7B Post-Merge Audit Gate** (`scripts/smlib/blind.py`, `scripts/authority_cue_scanner.py`, `scripts/citation_zone_matcher.py`, `scripts/prepare_citation_review_packets.py`, `.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py`):
   - Added `HardNegativeCanaryRecord` and `AuditGateSummary` Pydantic v2 models in `smlib.schemas`, `record_hard_negative_canary()` / `get_hard_negative_canaries()` in `AdaptiveLearningStore`, and `build_hard_negative_canary_sampler()` in `smlib.blind` (wired into `prepare_cue_blind()`).
   - Added non-mutating `generate_cue_typo_shadows()` in `citation_zone_matcher.py` covering single-character Rabbinic print confusables (`רשב"א`↔`רשב"י`, `עירוכין`↔`עירובין`, `בתנוכה`↔`בחנוכה`).
   - Added `summarize_audit_issues()` in `prepare_citation_review_packets.py` and wired Step 7B deterministic `P0 == 0` gating into `verify_stage_outputs.py --stage post-merge`.

## Verification

- Deterministic corpus refresh script: `scripts/refresh_corpus_audit_fixes.py` (`--all-shards` / `--run-dir`, `--dry-run`, never mutating `source_raw`, `source_nikud`, or `citation_id`).
- Offline unit tests: `tests/python/test_audit_systemic_fixes.py`.
- Full Astral/test/doc gates: `uv sync --locked`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check`, `uv run pytest -n auto`, `uv run python -m unittest discover -s tests/python`, `uv run python -O -m unittest discover -s tests/python`, and `uv run python scripts/verify_docs.py`.
