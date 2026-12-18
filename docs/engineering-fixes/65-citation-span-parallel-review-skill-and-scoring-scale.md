# 65 — Citation, Highlighted-Span & Parallel Review Skill, Reusable 0–4 Scoring Scale & Pre-Rendered Packet Builder

## Summary

Introduces a permanent, reproducible frontier-model audit workflow for evaluating citation relevance, sourcing/authority fidelity, wording and highlighted-span alignment, redundancies, editorial punctuation, expounders, and parallel insightfulness/new angles across imported *Shem MiShmuel* shards:

1. **Reusable Skill & 22-Point Past-Complaint Checklist ([SKILL.md](../../.agents/skills/shem-mishmuel-citation-review/SKILL.md))**: Standardizes a 0–4 scoring scale (`Scale A`: A1 Relevance, A2 Sourcing, A3 Alignment, A4 Completeness/Non-Redundancy; `Scale B`: B1 Insightfulness & New Angle, B2 Annotation Accuracy & Framing; `Scale C`: `P0`–`P3` severity levels and 4 maamar health bands from `3.6–4.0` Publication-Grade to `< 2.3` Systemic Defect) plus a 22-point checklist (`A1`–`C22`) synthesizing every complaint class raised across past review threads.
2. **Pre-Rendered Review Packet Builder & Pydantic v2 Contracts ([prepare_citation_review_packets.py](../../scripts/prepare_citation_review_packets.py), [schemas.py](../../scripts/smlib/schemas.py))**: Generates reproducible stratified random samples (`--seed`, `--per-section`, `--exclude-ids`, `--run-dir`) packed strictly under `<= 44,000` UTF-8 bytes (`40,000` default) so `read_file` never paginates. Pre-renders `punct_edits` curly quotes, `¶[n]` sub-segments, `⟦C1:...⟧` / `⟦S1:...⟧` inline boundaries, `«quote_spans»`, and `⟪diyuk_span⟫` in a single sorted offset sweep, and runs 22 zero-LLM deterministic pre-checks (`--audit-all`).
3. **15-Maamar Stratified Audit Findings & Corpus-Wide Quantification**: Reviewing 15 unseen random maamarim (3 per section across `chanukah`, `miketz`, `vaeschanan`, `vayeshev`, `vayigash`, `seed=20261218`) with 11 parallel `inherit` reviewers and verifying findings programmatically across all 286 shards surfaced high-impact systemic patterns (stale/truncated/copy-pasted `angle_label_he` labels, unlinked `כבר אמרנו`/`במק"א` self-refs, `avail=False` external stubs scored `>= 0.70`, core Sefaria works falling back to `External:*`, `quote_spans` missing or dropping leading negation, `tier5plus_cited_via`, and short-phrase false positives).

## Details

### Architecture & Design Choices
- **Strict Type-Safe Contracts (`scripts/smlib/schemas.py`)**: Added frozen `_StrictSchemaModel` classes (`extra="forbid"`) — `ReviewDeterministicIssue`, `ReviewShardSummary`, `ReviewPacketEntry`, and `ReviewPacketManifest` — matching repository Pydantic v2 conventions enforced by `tests/python/test_watchdog_and_codebase_guards.py`.
- **Single-Sweep Offset Rendering (`prepare_citation_review_packets.py`)**: Reuses `smlib.hebrew_text` (`strip_diacritics`, `trim_word_boundary`), `smlib.citation_matcher` (`is_quote_only_parallel`), `smlib.editorial_sync` (`verify_segment_editorial_parity`), `smlib.chronology` (`TIER_LATE_ACHARONIM`, `classify_witness_chronology`), `smlib.citation_graph` (`is_clean_angle_label_he`), `smlib.year_refs` (`has_hebrew_year`, `is_year_indexed_ref`), and `smlib.blind.gate`. Both `render_source_with_markers()` and `render_excerpt_with_spans()` emit markers in one sorted pass over original character indices, preventing stale-offset drift or Unicode nikud corruption.
- **Schema Alignment Discovered During Programmatic Verification**: Spot-checking the initial 15-maamar review wave revealed three packet-formatter field-name mismatches (`parallels` uses `relationship_type`, `target_work.intellectual_stream`/`author_he`, and `guiding_question_he`/`one_line_note_he`; `cited_via`/`chain_children` use `display_he`; `self_refs` uses `source_anchor` and `display_ref_he`). All three were fixed immediately in `prepare_citation_review_packets.py` with regression coverage in [test_citation_review_packets.py](../../tests/python/test_citation_review_packets.py), and three additional deterministic pre-checks were added: `raw_otzaria_chunk_ref` inside `collective_witnesses`, `quote_span_drops_leading_negation`, and `crossing_quote_diyuk_spans`.

### Initial 286-Shard Zero-LLM Pre-Check Baseline
- `angle_label_has_kivun_prefix`: `3,677` / `4,056` citations
- `renumbered_cit_ids`: `876` citations across `82` shards
- `parallel_excerpt_potential_cutoff`: `583` parallels
- `angle_label_copy_pasted_3plus`: `425` segment clusters
- `unavail_source_high_score_ge_070`: `347` citations
- `missing_quote_spans_12plus_words`: `287` citations
- `angle_label_truncated_dangling`: `250` citations
- `unlinked_explicit_selfref_cue`: `105` occurrences
- `core_sefaria_work_as_external_stub`: `99` citations
- `explicit_work_mismatch_flag`: `76` citations
- `duplicate_expounder_in_maamar`: `60` pairs
- `quote_span_drops_leading_negation`: `59` citations
- `tier5plus_cited_via`: `57` citations
- `parallel_otzaria_sref`: `45` parallels
- `generic_cue_or_glue_anchor`: `16` citations
- `unbalanced_bracket_span`: `15` citations
- `parallel_dh_reused_3plus`: `14` maamarim
- `multi_chapter_torah_span`: `12` citations
- `raw_otzaria_in_collective_witnesses`: `3` citations
- `shards_with_zero_parallels`: `3` shards (`chanukah-5671-03`, `miketz-5680-02`, `vayeshev-5674-05`)
- `crossing_quote_diyuk_spans`: `2` citations (`chanukah-5680-04`, `vayigash-5680-03`)

### Verification
- Offline tests: [tests/python/test_citation_review_packets.py](../../tests/python/test_citation_review_packets.py) (including `-O` `--self-test`, schema-field rendering, byte-cap splitting, deterministic reproducibility, and pre-check assertions).
