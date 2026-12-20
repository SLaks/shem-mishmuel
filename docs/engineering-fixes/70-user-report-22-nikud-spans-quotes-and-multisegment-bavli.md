# 70 — 22-Item User Report: Systemic Nikud Collocations, Quote-Core Head Preservation, Span Trimming & Multi-Segment Bavli Expansion

## Summary

Diagnosed and fixed 8 systemic root causes uncovered by a 22-item user mistake report across *Vayeshev*, *Miketz*, and *Vayigash*, repairing `60+` corpus-wide nikud siblings and all 12 citation + 1 parallel defects without one-off band-aids:

- **9 declarative Rabbinic nikud rules** in [rabbinic_nikud_rules.json](../../local_db/rabbinic_nikud_rules.json) (`colloc_pagmu_verb`, `colloc_ach_conj`, `colloc_batalah_noun`, `colloc_misham_lekan`, `colloc_hevin_verb`, `colloc_himatzo_rambam`, `colloc_baad_adnut`, `colloc_keilu_defective`, `colloc_haalama_noun`) plus expanded `nikud_trap_re` tracking in [ingest_user_report.py](../../scripts/ingest_user_report.py).
- **Source-aware quote-core head preservation & unattributed Tanach paraphrase gating** in [editorial_sync.py](../../scripts/smlib/editorial_sync.py): stops `compute_quote_core()` from stripping ambiguous wrapper tokens (`רב`, `אמר`, `על`, `בן`) that actually match the canonical source (`רב כחו של יוסף בני`), and blocks curly quote marks on unattributed Tanach prose allusions starting with non-source subordinators (`עד שמת יוסף...` paraphrasing `וימת יוסף...`).
- **Inner-verse leading-stopword recovery, tail-word excerpt protection, leading-introducer / trailing-commentary anchor trimming, and multi-segment Bavli expansion** in [citation_chain_builder.py](../../scripts/citation_chain_builder.py): recovers leading verse stopwords like `לא` in `לא שלותי ולא שקטתי`, prevents `_center_excerpt_for_anchor()` from chopping the final 1–3 words (`מְעַט:` in Ramban on Genesis 18:6:1), trims swallowed introducers (`בטלה כבמדרש`, `במה שבהגדה`, `מאמרם ז"ל`, `דברי הש"ס ב"ק פרק המניח`) and post-comma commentary tails (`, ותמהו כל המפרשים...`), and expands single-segment Bavli citations across adjacent leaf segments (`Pesachim 50a:18-20`).

## Details

### Root Causes & Fixes

1. **Systemic Nikud Traps (`60+` corpus siblings)**:
   - Dicta Nakdan repeatedly vocalized verb `פגמו` (`שֶׁפְּגָמוֹ` -> `שֶׁפָּגְמוּ`, `16` hits before `ב`/`את`/`עוד`), conjunction `אך` (`אֵךְ` -> `אַךְ`, `15` hits), `של בטלה` (`בְּטָלֶה` -> `בַּטָּלָה`, `12` hits), `כאלו` (`כְּאֵלָו` -> `כְּאִלּוּ`, `7` hits), `מאמיתת המצאו` (`הִמָּצְאוּ` -> `הִמָּצְאוֹ`, `4` hits), `הבין` (`הַבֶּין` -> `הֵבִין`, `3` hits), `משם לכאן`/`משם ... מכאן` (`מִשֵּׁם` -> `מִשָּׁם`, `2` hits while preserving `6` `מִשֵּׁם וָעֵבֶר` hits), `באד'` (`בְּאֵד'` -> `בְּאַד'`, `2` hits), and `לשון העלמה` (`הָעַלְמָה` -> `הַעְלָמָה`, `1` hit).
   - Added strictly prefix-free, consonant-locked declarative entries in [rabbinic_nikud_rules.json](../../local_db/rabbinic_nikud_rules.json) and permanent trap regex coverage in [ingest_user_report.py](../../scripts/ingest_user_report.py).

2. **Editorial Quote-Core & Woven Tanach Paraphrase Marks (`editorial_sync.py`)**:
   - `compute_quote_core()` previously stripped `_EXTRA_WRAPPER_TOKENS` (`רב`, `רבי`, `על`, `בן`, `בר`, `של`, `מעט`, `לשון`) before building `src_stems`, placing the opening quote mark after `רב` in `רב כחו של יוסף בני` (`Bereshit Rabbah 94:3`). Computing `src_stems` first and checking `token_matches_source()` preserves matching quote heads.
   - `_is_eligible_for_curly_quotes()` previously exempted `tanach` citations from the unattributed `ordered_token_coverage < 0.85` check, wrapping woven prose allusions like `עד שמת יוסף וכל אחיו וכל הדור ההוא` (`Exodus 1:6`) in curly quotes. Checking leading-token source alignment + coverage on unattributed Tanach spans eliminates false quote marks.

3. **Citation Span Boundaries, Excerpt Tail Cutoff & Multi-Segment Bavli Expansion (`citation_chain_builder.py`)**:
   - `_find_verse_subspan_in_anchor()` required every start token to be in `v_nonstop`, dropping leading verse stopwords (`לא` in `Job 3:26` `לא שלותי ולא שקטתי ולא נחתי`). Walking leftward over contiguous `v_bi` bigrams recovers leading stopwords while avoiding introducers.
   - `_center_excerpt_for_anchor()` truncated `Ramban on Genesis 18:6:1` one word before the end (`...סֹלֶת נְקִיָּה...` instead of `...סֹלֶת נְקִיָּה מְעַט:`). Extending `slice_t` to the segment end whenever `<= 35` characters remain preserves the final word.
   - Added `_trim_leading_introducer_from_anchor()` (stripping swallowed introducer/locator chains and 1-word pre-introducer bleeds) and generalized `_trim_non_source_trailing_clause()` (trimming unaligned post-comma commentary tails like `, ותמהו כל המפרשים...`).
   - Added `expand_multisegment_bavli_citations()` to detect single-segment Bavli citations (`Pesachim 50a:19`) whose `source_anchor` spans adjacent segments (`50a:18-20`) in `sefaria.sqlite`, expanding `sefaria_ref` and `canonical_excerpt_he` deterministically.

4. **Verification**:
   - Added `15` offline regression tests in [test_user_report_22_systemic.py](../../tests/python/test_user_report_22_systemic.py) covering all 9 nikud rules (plus `מִשֵּׁם וָעֵבֶר` preservation), universal nikud valency laws, corpus minority-vocalization mining, syntactic indirect-speech detection, quote-core head preservation, unattributed Tanach paraphrase gating, inner-verse leading-stopword recovery, quote-first excerpt budgeting, introducer/commentary trimming, range-stitched multi-segment expansion across all corpora, intra-segment verse-reuse consolidation, Chazal-cue chronology ceiling + verse-masked residual context scoring, parallel maamar-thesis gating, and automated `--emit-canaries` synthesis.

### Structural Generalizations & Adaptive Learning Integration

1. **Universal Nikud Valency Laws & Minority-Vocalization Miner**:
   - Added three word-agnostic grammar guards in [repair_nikud_and_homographs.py](../../scripts/repair_nikud_and_homographs.py): post-`של` inseparable-preposition `בְּ-` veto, 3pl past verb (`-וּ`) over 3ms possessed noun (`-וֹ`) before `את`/verbal `ב-`, and geresh-abbreviation (`'`) stem protection.
   - Generalized `mine_corpus_nikud_consensus()` in [adaptive_learning.py](../../scripts/smlib/adaptive_learning.py) to mine rare minority vocalizations (`<= 5` hits, `<= 3%` ratio against `>= 20` dominant hits, including 2-letter stems like `אֵךְ`) directly into `nikud.learned_malformed_repairs`.
2. **Unified Alignment-First Span Snapping & Syntactic Indirect-Speech Detection**:
   - Added `is_syntactic_indirect_paraphrase()` in [editorial_sync.py](../../scripts/smlib/editorial_sync.py) (detecting biblical *vav-consecutive* `וי...` transformed into subordinate `ש...`/`עד ש...`) and `align_and_snap_citation_anchor()` in [citation_chain_builder.py](../../scripts/citation_chain_builder.py) (snapping unaligned introducers/tails inward and learned `span_alignment.learned_left_edge_particles` outward).
3. **All-Corpus Range Stitching & Quote-First Excerpt Budgeting**:
   - Upgraded `_fetch_full_source_text()` to stitch `Base:lo-hi` ranges from SQLite, generalized `expand_multisegment_citations()` across Bavli/Tanach/Midrash/Zohar/Rishonim, and upgraded `_center_excerpt_for_anchor()` to align the quote span first (`+120` char flex budget) before windowing.
4. **Chazal-Cue Ceiling, Verse-Masked Context Scoring & Intra-Segment Verse Reuse**:
   - Added `CHAZAL_CUE_NON_CHAZAL_WITNESS` and `compute_verse_masked_context_score()` (`VERSE_ONLY_CONTEXT_MISMATCH`) in [citation_scorer.py](../../scripts/smlib/citation_scorer.py) plus `consolidate_intrasegment_verse_reuses()` in [citation_chain_builder.py](../../scripts/citation_chain_builder.py).
5. **Parallel Maamar-Thesis Gate & Automated Canary Synthesis**:
   - Added `check_parallel_thesis_relevance()` in [citation_matcher.py](../../scripts/smlib/citation_matcher.py) (wired into [parallel_retriever.py](../../scripts/parallel_retriever.py) with `AdaptiveLearningStore` `parallel.rejected_pairs`/`noisy_target_refs` filtering) and `--emit-canaries` (`emit_canaries_from_report()`) in [ingest_user_report.py](../../scripts/ingest_user_report.py).
