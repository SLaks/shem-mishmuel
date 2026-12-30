# 103. Agentic Review Loop Wave 7: Sanity #4 Remediation, 54-Parsha Midrash Rabbah Ranges, Explicit Rishonim Honesty & 100% Future-Import Parity

## Summary

Remediates all Sanity & Generalization Review #4 findings while generalizing all systemic root causes surfaced by Disjoint Sample 7 (`14` fresh maamarim across `22` packets in Slices 7A & 7B, `98` unique maamarim audited cumulatively):

1. **Sanity #4 Regression Remediation (`citation_chain_builder.py`, `repair_nikud_and_homographs.py`, `adaptive_patterns_seed.json`, `rabbinic_nikud_overrides.json`)**:
   - Hardens Wave 6 Law 4B FTS rescue by excluding `category == "tanach"`, gating on `old_ov_h < 0.25`, capping witness length at `word_count <= 480`, narrowing the local clause window, and requiring anchor-derived conceptual stem overlap plus `>= 0.25` anchor lexical overlap (preventing any hijack of `Genesis 37:1` or `Bereshit Rabbah 84:5-6`).
   - Restores classic 2–4 word Chazal dicta in `cit-mem-*` (`Bereshit Rabbah 2:4`, `Sukkah 52b:11`, `Pesachim 118a:10`, `Pirkei Avot 4:2`, `Mishnah Sanhedrin 4:5`, `Siddur Al HaNissim`) by removing domain/entity nouns from `formulaic_quote_glue_tokens_he` and preserving contiguous `>= 0.65`-overlap witness substrings while pruning pure reflexive/modal boilerplate (`צריך לקבל על עצמו להיות`) and domain-mismatched `נקרא קודש` matches.
   - Fixes the `{1, 2}` regex quantifier bug in dynamic Tanach+Rashi contradiction detection across all 39 Tanach books (`{{1,2}}`), restricts `"רגש"` proclitic inheritance to non-`ה` prefixes so indefinite Chassidic noun `הֶרְגֵּשׁ` is never overwritten to `הָרֶגֶשׁ`, removes `"מדיוקת"` from `rabbinic_nikud_overrides.json`, generalizes `_OA_STRIP_PREFIX_RE` across all Moed/Parsha sections, and requires work-title matching on `is_enclosed_ghost_ext`.
2. **54-Parsha Midrash Rabbah Chapter-Range Honesty, Explicit Rishonim Cues & Intra-Maamar Unification (`citation_chain_builder.py`, `adaptive_patterns_seed.json`)**:
   - Introduces `MIDRASH_RABBAH_PARSHA_RANGES` across all 54 Torah parshiyos so explicit `במדרש פ' <parsha>` cues promote in-range `quoted_in_witnesses` or FTS matches (`במדרש פ' ויחי` -> `Bereshit Rabbah 100:9` instead of `75:4`) and `extra_anchors` parsha-detachment respects exact Midrash Rabbah chapter ranges.
   - Adds adaptive `explicit_rishonim_work_cues_he` (`כוזרי`, `ספר המורה`/`מורה נבוכים`, `חובות הלבבות`, `ספר העיקרים`, `שערי תשובה`), post-verse `ובמדרש דרשינן על X` rescue (`Tosafot on Arakhin` -> `Bereshit Rabbah 11:1`), `Commentary of <X> on Pesach Haggadah` base promotion (`Pesach Haggadah, Magid, First Fruits Declaration 3`), 3-word distinct Torah idiom rescue (`שאנה ה' לידם` -> `Exodus 21:13`), `External:` `>= 5`-word verbatim Tanach verse rescue (`כי הנער בן מאה שנה ימות` -> `Isaiah 65:20`), holiday-mismatched `source_anchor` vs. `extra_anchors[0]` promotion on *Pri Etz Chaim*, active-segment `cit-mem-*` folding into primary `extra_anchors`, `quoted_in_witnesses` self-echo stripping, and exact-display `unify_intra_maamar_unresolved` (`External:רש"י על בראשית ל״ז:ג׳:ב׳` -> `Rashi on Genesis 37:3:2`).
3. **Contextual `רמ"א`/`ע"ז` Rashei Tevos, Diplomatic Typos, Phonological Repairs & 17 Shadow-Safe Nikud Rules (`rashei_tevos_resolver.py`, `hebrew_norm.py`, `rabbinic_nikud_rules.json`)**:
   - Disambiguates `רמ"א` as `רבי מאיר אומר` in Tannaic Midrash/Mishnah contexts and `ע"ז` as `על זה` after communicative/evidential verbs, and moves `construct_definite_rt_stems_he` into `adaptive_patterns_seed.json`.
   - Adds universal phonological repairs for `אַלְּקוּתוֹ -> אֱלֹקוּתוֹ`, `כְּאִיְּנוּ -> כְּאֵינוֹ`, Nitpael `נִתַּגְּרָה -> נִתְגָּרָה`, and bare word-final chirik `הַעֲבִרִ -> הַעֲבֵר`, typo-aware nominal pointing (`דְּבָרֵנוּ`, `הִשְׁתּוֹקְקֻת`), 5 diplomatic `צ״ל` print typos (`המפורשים`, `מהונו`, `להכנים`, `רצון הי'`, `השתוקקת`), and 17 shadow-safe collocation rules (`314` total).
4. **100% Future-Import Pipeline Parity (`shard_finalizer.py`, `assemble_and_merge.py`, `print_parity_apparatus.py`)**:
   - Consolidates `heal_occasion_year_label` (`שנת תשרע"ו -> שנת תרע"ו`), `complete_short_canonical_excerpts`, `heal_parallel_one_line_notes`, and `sanitize_shard_angle_labels` into `shard_finalizer.py` and wires curated/holiday parallel gating (`Torah Or, Terumah 80a` and non-Chanukah `par-xparsha-*` links) into `assemble_and_merge.py`.

## Details

### Architectural Integration

All Wave 7 rules execute through `scripts/shard_finalizer.py`, `.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py`, `scripts/repair_nikud_and_homographs.py`, and `scripts/refresh_corpus_audit_fixes.py`, backed by `scripts/smlib/adaptive_patterns_seed.json` and `AdaptiveLearningStore`.

### Verification

Covered by [test_agentic_loop_iter7_fixes.py](../../tests/python/test_agentic_loop_iter7_fixes.py) alongside the full Python, TypeScript, documentation, and `--strict-editorial` corpus validation suites.
