# Note 109 — Wave 12 Convergence, Sanity Review #5 & Zero-P1 Generalized Pipeline Fixes

## Summary

Closes all systemic root causes surfaced by the **Wave 12 Disjoint Sample Audit** (`14` fresh maamarim across `26` review packets, `seed=1212`, bringing cumulative manual packet coverage to `181/384` = `47.1%` unique maamarim), **Fresh Generalization Sanity Review #5** (`548edecb..39806b12`), and the **12-Item Residual `P1` (`missing_long_quote_spans`) & 38-Item Digitized-Commentator (`P2`) Root-Cause Audit** across all 68 Parsha & Yom Tov sections with zero shard hardcoding.

## Details

1. **Honorific-Only `quote_spans` Veto & 2-Lemma Compressed `direct_quote` Support (`scripts/citation_highlighter.py`)**:
   - Candidate spans inside `find_quoted_spans()` that reduce solely to a standalone Divine Name or rabbinic honorific (`הקדוש ברוך הוא`, `משה רבינו`, `משה רבינו עליו השלום`, `אמר הקדוש ברוך הוא`, `דוד המלך עליו השלום`) are now masked in `used_ex` and retried via the bounded retry loop (`polarity_retries <= 2`), eliminating `9/9` honorific-only false highlights while allowing real proof clauses in the same witness to align.
   - Added a 2-lemma compressed `direct_quote` matcher for 2–3 word anchors (`האספו הטהרו` in `Bereshit Rabbah 98:2`) where two distinct `>= 4`-letter non-stop lemmas appear monotonically across intervening Midrashic attribution without leading negation.

2. **Post-Highlight Citation Mode/Status Honesty & Non-Stopword Conceptual Paraphrase Detection (`scripts/citation_chain_builder.py`, `scripts/prepare_citation_review_packets.py`, `scripts/shard_finalizer.py`, `scripts/refresh_corpus_audit_fixes.py`)**:
   - Broadened full-SQLite excerpt re-centering in `enforce_primary_source_honesty()` (`max_len` up to `1,150` chars for long verbatim quotes) whenever `quote_spans` is empty on a truncated excerpt and `find_quoted_spans()` succeeds against the centered full SQLite segment (`Zohar, Tazria 18:78-20:87`).
   - Upgraded `sync_shard_citation_invariants()` step 2c (and wired it *after* `score_maamar_citations()` + `annotate_shard_citations()` in both `shard_finalizer.py` and `refresh_corpus_audit_fixes.py`) so unhighlighted long (`>= 27` non-paren words, `anc_wc < int(ex_wc * 0.82)`) citations transition honestly from `direct_quote` / `verified_exact` / `verified_girsa_variant` to `paraphrase` / `verified_paraphrase`.
   - Upgraded `is_conceptual_paraphrase` in `prepare_citation_review_packets.py` to test non-stopword stem overlap and contiguous non-stopword bigram presence instead of raw unstripped stopword intersection.

3. **Meta-Stem-Free Digitized Commentator Content Resolver, Bavli-Daf Commentator Lookup & Primary-Witness Rescues (`scripts/citation_chain_builder.py`, `local_db/supplemental_sefaria_witnesses.json`)**:
   - Fixed `_resolve_structured_external_locus_from_sqlite()` where commentator cue stems (`רשי`, `פירשי`, `רמבן`, `ספורנו`, `תרגום`, `יונתן`, `תוספות`, `רשבא`, `ריטבא`) inside `exact_text` previously poisoned `AND`-joined FTS queries against commentary text, and added Bavli tractate + daf coordinate extraction (`בר"ה כ"ח.`, `תענית ט״ו ע״א`, `שבת כ״א ע״ב`, `מגילה`).
   - Ranked multiple same-work `quoted_in_witnesses` candidates by highest `asymmetric_word_overlap` instead of list order.
   - Added refrain-only `Psalms 136:*` rescue (`Psalms 136:24 -> Psalms 136:25` on `נותן לחם לכל בשר`), Tanach `לאור באור החיים -> Job 33:30` vs. *Or HaChaim* book-title disambiguation, explicit *Ner Mitzvah* book-title honesty, and contiguous-bigram FTS rescue for zero-span Chazal citations (`Nedarim 9b -> Bamidbar Rabbah 15:6`, `Bamidbar Rabbah 18:23 -> Bereshit Rabbah 70:19`, `Bereshit Rabbah 10:5 -> Chagigah 12a:7`).

4. **Chronological & Torah-Portion `self_refs` Hygiene, Contextual `ס"ה` Rashei Tevos, Printer Colophon Stripping & Closed-Loop Adaptive Precision (`scripts/temporal_selfref_resolver.py`, `scripts/rashei_tevos_resolver.py`, `scripts/shard_finalizer.py`, `scripts/smlib/adaptive_learning.py`, `scripts/smlib/corpus_quote_memory.py`)**:
   - `sanitize_shard_self_refs()` now rejects chronologically impossible forward-year `self_refs` (`target_year > source_year`) and bare `בפ' <Parsha>` / `בפרשת <Parsha>` Torah-portion mentions lacking a nearby 1st-person authorial discourse verb.
   - `resolve_gershayim_token()` disambiguates `ס"ה` (`ששים וחמשה` in gematria/`מספר`/`היכל` contexts vs. `סך הכל` in total/count contexts like `דס"ה יש רפ"ח`, excluding `שס"ה`).
   - Added `strip_printer_colophon_segments()` in `shard_finalizer.py` (wired into both future imports and `refresh_corpus_audit_fixes.py`) to strip trailing Piotrkow printer colophons (`מסודר בדפוסו של...`) segmented as `chasima`, and removed the premature pre-honesty `complete_short_canonical_excerpts()` call in `shard_finalizer.py`.
   - Wired `entry_effective_rate()` into `check_channel_precision_red_flags()` and `AdaptiveLearningStore.summary_report()`, cached raw `quote_memory_non_citational_stems_he` by `(learning_path, mtime_ns)`, and added prefix-free entity/quantifier stems (`ארץ`, `מאות`, `מצרים`, `נגד`, `עבודת`, `עד`, `שנה`, `שנים`).

5. **Phonological & Contextual Nikud Hardening (`scripts/smlib/hebrew_norm.py`, `scripts/smlib/nikud_audit.py`, `scripts/repair_nikud_and_homographs.py`, `local_db/rabbinic_nikud_rules.json`)**:
   - Added universal detection and repair of word-final dagesh in `שׁ`/`שׂ` (`word_final_shin_dagesh`: `שֶׁיֵּשּׁ -> שֶׁיֵּשׁ`), widened `Structural 3` (`האדם` vs. Edom/Hufal `דִּכְשֶׁהֻאֲדַם -> דִּכְשֶׁהָאָדָם`) to `0–3` proclitics, guarded plural genitive `-יות` nouns (`עריות`, `בריות`, `זכויות`, `זכיות`, `אחיות`) in Law `N8c`, and added Wave 12 context-guarded declarative homograph rules.

## Verification

- `tests/python/test_agentic_loop_iter12_fixes.py` + full `pytest -n 2` suite, `ruff format --check`, `ruff check`, `ty check` (`linux` & `win32`), `scripts/verify_docs.py`, `scripts/validate_data.py --strict-editorial`, `scripts/ingest_user_report.py --verify-canaries` (`31/31`), `npm run check`, and `npm run test:contract`.
