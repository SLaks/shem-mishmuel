# 47 — Two-Tier Reference Obligation Ledger, Cross-Layer Editorial Sync, Shingle Vocalization & Self-Tuning Citation Actions

## Summary

Investigates `8` user-reported mistakes in `miketz-5671-01` (Parshas Miketz 5671, Segment 3) alongside corpus-wide sibling patterns across `258` shards (`1,030` segments) and eliminates two root defect families:

1. **Unraised Reference & Vocalization Obligations**: `authority_cue_scanner.py` was not wired into the mandated pipeline, ignored `rashei_tevos[].expanded_he`, and suffered from locator-polluted aliases (`יערות דבש חלק ב`), missing inner construct-`ה` folding (`תיקוני הזוהר` vs `תיקוני זוהר`), and missing acronyms (`יש"מ`, `יע"ד`). No detector read `glosses_he` source mentions (`בתי גואי ובתי בראי` naming Gemara Chagigah), and uncited Tanach phrases missed Masoretic nikud overlays (`וַיָּרוֹנּוּ מִטּוֹב לֵב` vs Isaiah 65:14 `וְיָרֹנּוּ מִטּוּב לֵב`, with uncited phrases exhibiting ~16x higher vocalization error rates corpus-wide).
2. **Stale Derived Layers & Unconsumed Scorer Flags**: Pruning/trimming citations without recomputing `punct_edits` or `sub_segments` left orphaned/overshot quote marks (`”הַגּוּף...“`, `אַךְ“`), while left-biased `_align_sub_segments_to_citations` severed quote introducers (`וכלשון שאמרו` | `”יפה שעה...`), `corpus_quote_memory._stem_equiv` lacked final `ם`/`ן` equivalence (`בראשיהם` vs `בראשיהן`, splitting `Berakhot 17a:12`), `makorSegments.ts` classified opening quotes via `prevChar` heuristics rather than glyph identity, and severe `citation_scorer` flags stayed on `verified_exact` citations.

Implements the `P0–P3` prevention architecture while preserving `schema/maamar.schema.json` `additionalProperties: false` and leaving the legacy 257-shard backlog in non-breaking ratchet/warning mode:

- **P0 (`smlib.editorial_sync`, `corpus_quote_memory`, `citation_matcher`, `citation_scorer`, `validate_data`, `makorSegments.ts`)**: Whole-token `compute_quote_core` (placing `”` before proclitic `ש-` with zero mid-word slicing and trimming trailing `, אך`/conjunction overshoots), bidirectional `solve_sub_segment_boundaries` (span + introducer vetoes, minimum displacement, rhetoric cues, `step_he` affinity), in-memory `verify_segment_editorial_parity`, `ם`/`ן` memory folding, `close_citation_spans` (bridging 1–5 word canonical holes and clipping chain children like `Deut 33:16`), `Shem MiShmuel%` self-citation filtering in `build_compact_packets.py`, `SEVERE_ACTION_FLAGS` status lattice, and glyph-based quote classification in `web/src/reader/makorSegments.ts`.
- **P1 (`smlib.obligation_ledger`, `authority_cue_scanner`, `verify_stage_outputs`)**: Two-Tier Reference Obligation Ledger across `rashei_tevos[].expanded_he`, raw aliases, syntactic markers, and `glosses_he` with construct-`ה` folding, locator stripping, intra-maamar anaphora resolution, `register_idiom` df filtering, blind-first locator resolution, and `--require-obligations-discharged`.
- **P2 (`repair_nikud_and_homographs`)**: Offline `hydrate_maamar_nakdan_cache` (covering the `48` Vayigash shards missing `nakdan_ktivmale_cache`), `skeleton_vav_yod` + `ם`/`ן`-folded Tanach shingle overlay, intra-maamar canonical repeat propagation (`וָפַחַד`), pausal-to-contextual cantillation check, and layer provenance tracking.
- **P3 (`smlib.citation_actions`, `ingest_user_report`, `smlib.adaptive_learning`)**: Flag-driven Tier D/R/B repair executor with `citation_actions.jsonl` rollback journal and handler precision auto-degradation, plus `ingest_user_report.py` with sibling sweeps, `detector_recall` tracking, and `8` seeded never-forget recall canaries.

---

## Details

### 1. Cross-Layer Editorial Sync & Quote-Glyph Fixes (`P0`)

- **Shared `smlib.editorial_sync` (`scripts/smlib/editorial_sync.py`)**:
  - `compute_quote_core` snaps strictly to whole whitespace-token bounds (eliminating mid-word `ש”תבעל`), trims leading introducers and trailing meta/post-comma conjunctions (`אך`, `אבל`, `וע"כ`), and places opening `”` before proclitic `ש-` openings (`שהצדיקים יושבין...`).
  - `solve_sub_segment_boundaries` replaces the left-biased mover in `assemble_and_merge.py` (`_align_sub_segments_to_citations`), scoring non-violating boundaries by minimum displacement, punctuation/rhetoric cues, and `step_he` stem overlap while vetoing splits inside protected spans or immediately after quote introducers (`וכלשון שאמרו`).
  - `sync_segment_editorial` / `sync_shard_editorial` recomputes `punct_edits` (even on unsplit segments when `create_if_missing=True`) and guarantees terminal `.`/`?`/`:` at sub-segment ends; `verify_segment_editorial_parity` runs in memory inside `scripts/validate_data.py` (warning mode on legacy corpus; hard error via `--strict-editorial` or `--strict-maamar-ids`).
- **Frontend Glyph Classification (`web/src/reader/makorSegments.ts`)**: Replaced the `prevChar` whitespace heuristic with direct glyph classification (`“`, `‘`, `׳` -> `closeInsertsMap`; `”`, `’` -> `afterSupInsertsMap`), verified in `tests/js/makor-segments.test.ts`.
- **Span Closure & Status Lattice (`corpus_quote_memory.py`, `citation_matcher.py`, `citation_chain_builder.py`, `citation_scorer.py`)**:
  - Added `ם`/`ן` and plural `הנ`/`ינ` folding in `corpus_quote_memory._content_stem` and `_stem_equiv` so `בראשיהם` and `בראשיהן` unify without splitting `Berakhot 17a:12`.
  - `close_citation_spans` bridges 1–5 word canonical-aligned holes between `source_anchor` and `extra_anchors`, trims swallowed introducers/conjunctions, and sequentially clips `cited_via` chain children (`Deut 33:16` `הראש תבואתה...` -> `תבואתה לראש יוסף`).
  - `check_status_lattice` flags `verified_exact` citations carrying `SEVERE_ACTION_FLAGS` without post-flag blind re-verification (`--strict-status-lattice` in `validate_data.py`), supported in `schema/verification-audit.schema.json` via optional `blind_reverified_after_flags` / `reverified_after_flags` booleans; `_score_span_boundary_integrity` scopes left/right `TRUNCATED_QUOTE_EDGE` checks directionally (`[w0-3:w0]` / `[w1:w1+3]`) so preceded parent tokens sharing downstream stems (e.g. `הראש` before `תבואתה לראש יוסף`) never trigger false truncation flags.

### 2. Two-Tier Reference Obligation Ledger (`P1`)

- **`scripts/smlib/obligation_ledger.py` & `scripts/authority_cue_scanner.py`**:
  - Extracts Tier 1 obligations (bibliographic frames, syntactic markers like `וגו'`/`עכ"ל`, specific-book `glosses_he`) and Tier 2 obligations (bare aliases, stratum glosses) across `rashei_tevos[].expanded_he`, raw tokens, and glosses, using `fold_construct_he` (`תיקוני הזוהר` <-> `תיקוני זוהר`) and `strip_trailing_locator` (`יערות דבש חלק ב` -> `יערות דבש`).
  - Cleaned locator-polluted `auto_ya_arot_devash_ii` alias in `local_db/authority_cues_registry.json` and added prefix-free `יע"ד` and `יש"מ`.
  - Intra-maamar anaphora discharges Tier 2 repeats after the first citation; `resolve_locator_obligation` searches scoped SQLite rows inside explicit locators with blind-first top-3 escalation; wired into `verify_stage_outputs.py --stage post-merge --require-obligations-discharged`.

### 3. Vocalization Layers (`P2`) & Closed-Loop Self-Healing (`P3`)

- **Vocalization (`scripts/repair_nikud_and_homographs.py`)**: Added `hydrate_maamar_nakdan_cache` (offline hydration from `local_db/sefaria_raw/nakdan/` for Vayigash), `build_tanach_shingle_index` / `overlay_uncited_shingles` (`skeleton_vav_yod` + `ם`/`ן` matching `וַיָּרוֹנּוּ מִטּוֹב לֵב` to `Isaiah 65:14` `וְיָרוֹנּוּ מִטּוּב לֵב`), `propagate_canonical_vocalization_in_maamar` (fixing intra-maamar repeats like `וָפַחַד` independently of citation anaphora), `_pausal_positions_in_raw_source` / `_is_pausal_contextual_shift`, and layer provenance tracking.
- **Self-Tuning Action Executor & Report Loop (`scripts/smlib/citation_actions.py`, `scripts/ingest_user_report.py`, `scripts/smlib/adaptive_learning.py`)**: Executes Tier D/R/B flag repairs with `citation_actions.jsonl` rollback, auto-degrades handlers below `0.70` precision via `AdaptiveLearningStore.should_degrade_handler`, tracks per-class `detector_recall`, and verifies `8/8` seeded `miketz-5671-01` recall canaries in `local_db/never_forget_canaries.json`.

### 4. Verification

- Verified offline tests in `tests/python/test_editorial_sync_and_nikud_layers.py`, `tests/python/test_obligation_ledger_and_citation_actions.py`, `tests/js/makor-segments.test.ts`, `ingest_user_report.py --verify-canaries` (`8/8`), `ruff`, `ty`, `pytest`, `unittest` (standard and `-O`), `verify_docs.py`, and `validate_data.py`.
