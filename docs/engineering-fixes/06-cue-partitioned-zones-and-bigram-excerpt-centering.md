# 06 — Cue-Partitioned Citation Zones & Bigram-Centered Excerpt Retrieval

- **Category**: Citation Extraction, Vague Attribution & Stateless Blind Verification
- **Key Files**: [citation_zone_matcher.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/citation_zone_matcher.py), [prepare_citation_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_batches.py), [verify_and_resolve_extractions.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/verify_and_resolve_extractions.py), [prepare_citation_blind_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_blind_batches.py)
- **Primary Commits**: `5072ae1`, `92fcd94`

---

## Summary

Whole-segment FTS5 matching and raw character-offset prompting failed in three ways: identically worded phrases embedded inside Rashi or Rambam got hijacked to *Bereishit Rabbah* ("inner hijacks"), unguided LLM anchors jumped across clause boundaries or miscounted character indices, and a sliding-window bug in `center_excerpt()` cut off the second half of long commentaries (`Rashi on Genesis 37:2:1`) right before the quoted passage (`ביקש יעקב לישב בשלוה...`). We built cue-partitioned zone segmentation (`partition_citation_zones`), integer word-token indexing with deterministic `snap_word_span()` snapping, and a bigram-centered `center_excerpt()` algorithm paired with `950`-char blind excerpts. As a result, all `539` body segments across `96` discourses now resolve exact full-phrase citations (`2,796` total) with zero cross-clause wiring.

---

## Details

### The Problem & Real-World Failure Example

1. **Inner Midrash Hijacks Inside Commentators**: In `vayeshev-5672-01` seg 2, *Shem MiShmuel* quotes Rashi on *Vayeshev* (`ברש"י ביקש יעקב לישב בשלוה קפץ עליו רוגזו של יוסף...`). Because Rashi paraphrases *Bereshit Rabbah* 84:3, an un-zoned global search frequently attached *Bereshit Rabbah 84:3* to Rashi's clause—even though the same segment also quotes *Bereshit Rabbah 84:3* separately 600 characters later with an explicit *girsa* contrast (`יושבים שלוה` vs. `מבקשים לישב בשלוה`).
2. **Piotrkow Misspelling Confusion (`ה' מלאכים`)**: Later in the same segment (`[560:708]`), *Shem MiShmuel* cites `ובסוף ה' מלאכים` ("and at the end of Laws of *Melachim*", misspelled *Malachim* "angels" in Piotrkow!), referring to `Mishneh Torah, Kings and Wars 12:4`. Without treatise keyword normalization and zone locking, searchers associated the passage with `Repentance 9:2` from the previous clause.
3. **LLM Character-Offset Drift**: Asking an LLM extraction worker to compute raw UTF-16/UTF-8 character slices `[char_start, char_end]` over 2,000-character unpunctuated paragraphs yielded off-by-1..5 errors or sliced middle characters out of words.
4. **The `center_excerpt()` Window-Width Offset Bug (`Rashi on Genesis 37:2:1`)**: `Rashi on Genesis 37:2:1` spans `973` characters, with `בִּקֵּשׁ יַעֲקֹב לֵישֵׁב בְּשַׁלְוָה...` appearing around character `380..570`. Previously:
   - `center_excerpt()` scored candidate windows using `txt[max(0, pos_c - max_len // 3) : pos_c + max_len]` (`160 + 480 = 640` chars wide!), found high bag-of-words overlap for common names (`יעקב`, `יוסף`) in the first half, chose `best_pos = 0`, and then returned ONLY `txt[0 : 480]`—slicing Rashi right before `בִּקֵּשׁ יַעֲקֹב לֵישֵׁב בְּשַׁלְוָה`!
   - `prepare_citation_blind_batches.py` further truncated `tgt_he` at `540` chars, causing `blind-mashgiach` to honestly reject a valid Rashi citation because its proof text was clipped off.

### Root Cause

- Missing syntactic zone isolation between consecutive source introducers (`ברש"י`, `וברמב"ם`, `ובמדרש`, `בש"ס`) and discourse transitions (`ויש לתמוה`, `ובזה יובן`), exacerbated by greedy character-offset prompting and mismatched scoring vs. slicing widths in `center_excerpt()`.

### The Clever Fix

1. **Cue-Partitioned Zones & Treatise Locking** ([citation_zone_matcher.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/citation_zone_matcher.py)):
   - `partition_citation_zones()` segments each body passage at explicit commentator/work cues (`RASHI_CUES`, `RAMBAN_CUES`, `RAMBAM_CUES`, `MIDRASH_CUES`, `BAVLI_CUES`, `YERUSHALMI_CUES`, `ZOHAR_CUES`, `MAHARAL_CUES`, `POSEK_CUES`, `TANACH_CUES`) and discourse transition phrases (`DISCOURSE_BREAK_PHRASES`), merging adjacent compound cues like `ובמדרש ... א"ר אחא`.
   - `compatible_zone_for_ref()` prevents inner hijacks: inside a `"rashi"` zone, only `Rashi on ...` (or an embedded `tanach` verse with `>= 0.85` verbatim overlap) is permitted; inside `"rambam"`, `HILCHOT_ENGLISH_KEYWORDS` maps both `מלכים` and Piotrkow `מלאכים` strictly to `"Kings and Wars"`.
   - **Container Mega-Blob & Stride Guard (`scan_fts_candidates_in_segment`)**: Whole-book container rows in `local_db/sefaria.sqlite` (`818` rows with `word_count > 2500`, up to `1.73 MB` each) matched almost every 4-word FTS5 sliding window, causing `asymmetric_word_overlap()` to stall for hours during *Parshat Miketz* packet building. `scan_fts_candidates_in_segment()` now filters `s.word_count <= 2500` in SQLite (with a `len(r_he) <= 20000` defensive check), caches `fts_q` results per segment, and steps `opening`/`discourse` zones by `2` words while preserving `step = 1` inside explicit citation zones (`tests/python/test_citation_matching_and_chains.py`).
   - **Self-Citation Exclusion Guard (`scan_fts_candidates_in_segment`)**: Exclude `s.category = 'shem_mishmuel'` and `Shem MiShmuel%` refs in both SQLite FTS5 SQL and the Python candidate loop so segments indexed from *Shem MiShmuel* itself (for intra-sefer parallel discovery) never get emitted as self-citations violating `maamar.schema.json` category enums.
2. **Word-Token Indexing (`w: [w0, w1]`) + Boundary Snapping** ([prepare_citation_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_batches.py), [verify_and_resolve_extractions.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/verify_and_resolve_extractions.py)):
   - `prepare_citation_batches.py` pre-tokenizes every segment into numbered words (`0..W-1`) with pre-computed `zones` and SQLite FTS hints (`scan_fts_candidates_in_segment`). Subagents output `[w0, w1]` plus boundary strings `sw`/`ew`; `snap_word_span()` + `trim_char_span()` reconstructs exact `[cs, ce]` character indices in Python at `0` offset error.
   - Adjacency coalescing merges back-to-back `explicit_locus` + `quote` mentions (within gap `<= 3` words) into one unified full-phrase underline (`וברמב"ם פ"ט מהל' תשובה שכל יעודי התורה...`).
   - `run_check_extract()` checks all `STRICT_EXPLICIT_KINDS` zones `>= 4` words to ensure zero explicit commentator quotes are dropped silently.
3. **Exact-Slice Bigram `center_excerpt()` & Expanded Blind Window**:
   - In `verify_and_resolve_extractions.py`, `center_excerpt(target_he, query_text, max_len=560)` now scores the **exact** slice `txt[cand_start : cand_start + max_len]` (`cand_start = max(0, min(pos_c - 60, len(txt) - max_len))`) weighted by `3 * bi_hits + w_hits` over 2-word `skeleton_vav_yod` bigrams (`q_bi`).
   - In `prepare_citation_blind_batches.py`, blind `tgt_he` allows up to `950` chars using `vre.center_excerpt(..., max_len=920)` so even long Rashi and Midrash passages keep their full cited proof text intact.

### Key Scripts, Functions & Data Artifacts

- [scripts/citation_zone_matcher.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/citation_zone_matcher.py) — `partition_citation_zones()`, `compatible_zone_for_ref()`, `HILCHOT_ENGLISH_KEYWORDS`, `scan_fts_candidates_in_segment()`, and `trim_char_span()`.
- [scripts/prepare_citation_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_batches.py) — Token-indexed, FTS-hinted extraction batch compiler.
- [scripts/verify_and_resolve_extractions.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/verify_and_resolve_extractions.py) — `snap_word_span()`, `center_excerpt()`, `run_check_extract()`, and `run_resolve_refs()`.
- [scripts/prepare_citation_blind_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_blind_batches.py) — Deterministic exact routing + `950`-char blind excerpt generator.

### Verification & Regression Gates

- `verify_and_resolve_extractions.py --stage check-extract` verified `96/96` discourses and `539/539` body segments (`3,156` raw extractions, `0` uncovered strict zones).
- Spot-checks on [vayeshev-5672-01.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/maamarim/vayeshev/vayeshev-5672-01.json) seg 2 confirmed `[44:188]` resolves `Rashi on Genesis 37:2:1` (`verified_exact`) with its full `בִּקֵּשׁ יַעֲקֹב לֵישֵׁב בְּשַׁלְוָה... בָּעוֹלָם הַזֶּה` excerpt intact alongside `Mishneh Torah, Kings and Wars 12:4` and `Bereshit Rabbah 84:3`.
