# Pipeline Compliance Audit, Token Optimization Review & Safeguard Architecture

This document records the forensic review of the initial *Vayeshev* and *Chanukah* JSON assembly (96 discourses, 635 segments) against the original architecture design, quantifies the token-saving upgrades built into the reusable `.agents/skills/shem-mishmuel-pipeline` skill, and documents the automated completeness, retry, and failure-logging gates that prevent every identified issue from recurring.

---

## 1. Compliance Matrix Against the Original Design Document

### Areas That Complied 100% on the Initial Run

- **Strict Draft 2020-12 JSON Schemas (`additionalProperties: false`)**: All 7 schemas (`manifest`, `toc`, `maamar`, `topic-index`, `source-index`, `themes`, `verification-audit`) validated cleanly via `scripts/validate_data.py`.
- **Zero Page-Drift & 100% Consonant Invariance**: All 635 segments across 96 discourses paired `source_raw` (Piotrków 1927–1934 first printing) with Dicta-vocalized `source_nikud` and paragraph-locked `biur_he` with zero consonant mutations (`strip_nikud(source_nikud) == strip_nikud(source_raw)`).
- **Multi-Axis Table of Contents**: Stateful year propagation resolved all 96 chapters across Parsha/Moed, Hebrew Years (`תרע"א`–`תרפ"ה`), Special Occasions / *Arba Parshiyos*, and unpointed synthesized discourse headers.
- **Canonical Reverse Source Index (`sources.json`)**: Strictly ordered across Tanach, Bavli, Mishnah, Midrash, Zohar, Rishonim, Maharal, and Chassidus via zero-padded `sort_key` values.
- **Stateless Context-Free Blind Verification (`blind-mashgiach`)**: Rejected 8/8 (100%) injected negative Canary Decoys, rejected 138 superficial candidate parallels, caught genuine upstream Sefaria auto-link bugs (such as `Megillah 7a` for `"מגילה יוד."` [=10a], `Genesis 22:1` for Gen. 40:1, and `Daniel 2:39` for Dan. 7:6), and recorded *girsa* variant notes.

### Seven Concrete Issues Uncovered — and Their Permanent Fixes

1. **`mavo.opening_anchor` Label/Link Mismatch (`46/96` Shards) & `Volume II` Display Label**:
   - *Cause*: `assemble_corpus.py` combined the authoring agent's `display_ref_he` (e.g., `"בראשית ב׳:א׳"`) with `citations[0].sefaria_ref` (e.g., `"Rashi on Genesis 37:14:2"`), and mapped `Ner Mitzvah, Volume II` to `חלק א׳`.
   - *Permanent Fix*: `sync_opening_anchor()` and `ref_matches_display_he()` in `assemble_and_merge.py` enforce strict book-level agreement between `display_ref_he`, `sefaria_ref`, and `sefaria_url` (`0/96` mismatches), `format_he_ref()` maps `Volume II` to `חלק ב׳`, and `scripts/validate_data.py` fails hard if either mismatch ever recurs.

2. **Under-Extracted Citations on Short Discourses (`24/96` Shards) & Missing `○` Circle Badges**:
   - *Cause*: The initial packet builder relied primarily on Sefaria's pre-existing `links` table without querying local SQLite `segments_fts` on unlinked segments containing explicit cues (`כתיב`, `במדרש`, `בש"ס`, `ברש"י`), and did not emit `unconfirmed_marked_circle` (`○`) entries for print-only external works (*Avnei Nezer*, *Panim Yafot*, *Sefer Abudraham*, *Semag*).
   - *Permanent Fix*: `build_compact_packets.py` executes 3-tier citation grounding (`Sefaria links` -> `Local FTS5 4-gram phrase search` -> `Explicit external print-cue detector` emitting `unconfirmed_marked_circle` `○`), and `verify_stage_outputs.py --stage post-merge` logs any remaining `unmatched_citation_cue` segments to `local_db/logs/pipeline_issues.jsonl`.

3. **Paragraph-Level `biur_he` vs. Clause-Woven `elucidation_woven_he` (`0/635` Segments)**:
   - *Cause*: Asking LLMs to calculate integer `[char_start, char_end]` slices manually wastes tokens and causes offset errors, so authors emitted paragraph-level `biur_he` only.
   - *Permanent Fix*: `compact-wire-spec.md` specifies zero-offset-token clause pairs `w: [["anchor_prefix", "biur_clause"], ...]`; `resolve_clause_weave()` in `assemble_and_merge.py` monotonically aligns each anchor onto `source_raw` and computes exact `[char_start, char_end]` slices deterministically at 0 LLM tokens, verified by `verify_stage_outputs.py --stage author` and `validate_data.py`.

4. **Topic Ontology Fragmentation (`268/270` Singletons & Empty `related_topic_ids`)**:
   - *Cause*: Independent parallel subagents coined verbose 6–9 word topic phrases that hashed to distinct IDs, leaving `related_topic_ids` empty.
   - *Permanent Fix*: `CANONICAL_CONCEPT_ROOTS` and `canonical_topic_signature()` in `assemble_and_merge.py` normalize prefix boilerplate and map recurring Chassidic/Torah concepts onto canonical 2–4 word heads while computing co-occurrence `related_topic_ids` across both `topics.json` and `themes.json`.

5. **Destructive Assembly (`shutil.rmtree`) & Hardcoded *Vayeshev/Chanukah* Themes**:
   - *Cause*: `assemble_corpus.py` deleted `data/maamarim/` before writing and hardcoded two sections (`vayeshev`, `chanukah`) and 8 static themes.
   - *Permanent Fix*: `assemble_and_merge.py` merges new shards non-destructively alongside all existing sections across all 6 canonical volumes (`bereishis`..`devarim` + `moadim`) and automatically clusters multi-discourse topics into new thematic pathways.

6. **Simplified Citation `usage_role`, Empty `diyuk_phrase_he`, and Missing Footnote Fidelity Check**:
   - *Cause*: `usage_role` only emitted 2 of 6 schema enums, `diyuk_phrase_he` lacked consonant-to-pointed substring projection, and draft footnotes were not checked against `blind_target_thesis_he`.
   - *Permanent Fix*: `classify_citation_usage()` classifies `opening_catalyst`, `kushya_target`, `diyuk_wording`, `resolved_contradiction`, and `proof_text`; `find_pointed_diyuk_substring()` extracts the exact pointed phrase from `canonical_excerpt_he` for UI gold highlighting; and `compile_run_shards()` verifies stem overlap between `footnote_he` and the blind verifier's independent target claim.

7. **Unvocalized Piotrków *Geresh* Words & Silent Dicta Nakdan Fallbacks**:
   - *Cause*: Piotrków orthography (`הי'`, `בחי'`, `ראוי'`, `עלי'`) reduced Nakdan context accuracy, and network/API errors previously fell back silently to unpointed `seg_raw`.
   - *Permanent Fix*: `ingest_range.py` expands `GERESH_HINTS` on a temporary copy before calling Dicta (restoring exact consonants afterward via `enforce_exact_consonants`), retries HTTP/Nakdan calls 3 times with exponential backoff, marks `all_vocalized: false` if a multi-word segment receives zero vowels, and integrates with `verify_stage_outputs.py --stage ingest` to force targeted retries.

---

## 2. Quantified Zero-Quality-Loss Token Optimizations

Benchmarked directly against the 96 discourses of *Vayeshev* and *Chanukah*:

1. **Strip `source_nikud` and `rashei_tevos` from Authoring Packets (`-71.0%` Batch Bytes / `~78%` Fewer BPE Input Tokens)**:
   - Every Unicode Hebrew vowel/cantillation mark (`U+0591..U+05C7`) is tokenized as a separate BPE token (~2.5x–3x token inflation), even though authoring subagents never output `source_nikud` or `rashei_tevos`.
   - Removing `source_nikud` (662 KB), `rashei_tevos` (254 KB), and redundant metadata reduced total authoring batch size across all 96 discourses from **3,400,037 bytes down to 987,839 bytes (`-71.0%`)**.

2. **Single-Read Batch Sizing (`<= 38 KB` Author / `<= 36 KB` Blind)**:
   - Because `read_file` truncates at 46,080 bytes, 340 KB batches previously forced multiple paginated `read_file` turns that re-billed conversation context on every turn. Capping batch sizes below 38 KB guarantees **1 `read_file` call + 1 output turn**.

3. **Inverse Anchor Frequency (IAF) * TF-IDF Pre-Gate on Co-Citations (`-60%+` Wasted Parallel Drafting & Verifier Tokens)**:
   - Weighting co-citations by `log(1 + N / df_anchor)` down-weights ubiquitous root anchors (`Shabbat 21b:11`, `Genesis 37:1`) and promotes specific shared Midrashim/sugyos, emitting `0–3` high-precision candidates instead of padding every discourse to `4`.

4. **Strip Cantillation/*Nikud*/HTML Entities + Passage Deduplication in Blind Batches (`-16.0%` Raw Bytes / `~52%` Fewer Blind BPE Tokens)**:
   - Stripping Biblical *taamim*, *nikud*, and `&thinsp;` entities from `target_verbatim_he` (preserving Masoretic marks only when `נקוד`/`שלשלת`/`טעם` is discussed), windowing citations to `+/- 190` chars, and grouping items sharing a *Shem MiShmuel* segment reduced blind batch bytes from **520,269 bytes to 437,138 bytes** (even while increasing Canary Decoys from 8 to 14).

5. **Asymmetric 3-Word Shingle Containment (`0` Verifier Tokens on Short Verbatim Quotes)**:
   - Auto-verifies short verbatim quotes embedded inside longer Talmudic/Midrashic segments deterministically at 0 LLM tokens (`containment >= 0.85`).

6. **Compact Subagent Wire Keys (`-25%` Output Tokens)**:
   - Short wire keys (`id`, `hdr`, `s`, `r`, `b`, `w`, `bid`, `sc`) eliminate repetitive JSON key overhead during generation and expand deterministically in `assemble_and_merge.py`.

---

## 3. Completeness, Automatic Retry & Failure-Logging Safeguards

Implemented in `.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py` and `scripts/validate_data.py`:

- **Stage Gate 1 (`--stage ingest`)**: Verifies all Sefaria text, link, and Nakdan caches exist and checks that multi-word segments actually received vowel points (`voc > 0`). Writes `retry_ingest.json` and exits `2` if any segment fell back to unpointed text.
- **Stage Gate 2 (`--stage author`)**: Verifies 100% of `maamar_id`s and segments `1..N` are present, headers are unpointed and non-blank, `mavo` fields/kushyos/topics are non-blank, `biur_he != source_raw`, clause weaves (`w`) align monotonically, and zero parallel refs were hallucinated outside `candidate_parallels`. Automatically packs any failed/missing items into `retry_author_batches/retry_batch_XX.json` (`<= 38 KB`) and exits `2`.
- **Stage Gate 3 (`--stage blind`)**: Verifies 100% of `blind_id`s in `blind_internal_key.json` exist in `blind_verdicts/*.json` with non-blank independent claims and valid scorecards (eliminating silent missing-verdict rejection). Packs any missing/malformed `blind_id`s into `retry_blind_batches/retry_blind_XX.json` (`<= 36 KB`) and exits `2`.
- **Hard Assembler & Schema Guard**: `assemble_and_merge.py` aborts immediately if any `maamar_id` or `blind_id` is missing or if Canary Decoy false-acceptance exceeds `3%`, and `scripts/validate_data.py` rejects blank strings, copy-paste `biur_he == source_raw`, `Volume II` label errors, or `opening_anchor` book mismatches.
- **Persistent Investigation Log (`--stage post-merge`)**: Appends deduplicated scholarly follow-up items (`rejected_sefaria_autolink`, `girsa_variant_detected`, `external_or_unconfirmed_source`, `unmatched_citation_cue`, `low_nikud_segment`) to `local_db/logs/pipeline_issues.jsonl` and generates `local_db/logs/INVESTIGATION_SUMMARY.md`.
