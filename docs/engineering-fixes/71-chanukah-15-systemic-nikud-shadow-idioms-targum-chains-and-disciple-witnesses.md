# 71 — Chanukah 15-Item Report: Shadow-Idiom Nikud Hardening, Phonological Laws, Lekach Tov / Targum Zones, Locator Trimming, Non-Quoting `cited_via`, Disciple Witnesses & Core-Stem Quote Memory

## Summary

A 15-item user mistake report on `chanukah-5678-03` exposed six systemic failure modes affecting hundreds of sibling passages across all `286` corpus shards:

1. **Over-Broad Shadow 2-Word Idiom Overlay (`16,995` overwrites)**: `build_shadow_idiom_index()` matched single-occurrence (`total >= 1`) lossy vav/yod + proclitic-stripped bigrams even when one token was a stopword (`הוא`, `את`, `עד`), overwriting Dicta's accurate Option #0 (`הוֹלֵךְ` -> `הַוּלְךָ` from `I Chronicles 29:16` `הוּא וּלְךָ`, `וּמִמַּה` -> `וּמָמָה` from `Ezekiel 32:15` `שְׁמָמָה`, `שֶׁשָּׁלְחוּ` -> `שֶׁשַּׁלְּחוֹ` from `II Samuel 19:32` `לְשַׁלְּחוֹ אֶת`, `מֵיצֵר` -> `מִיֹּצֵר` from `Pirkei Avot 4:22` `הוּא הַיּוֹצֵר`, and leaving orphaned dagesh chazak on `125` non-begadkefat initials like `מִּדֹּת` and `וּמָּסְרוּ`).
2. **Universal Hebrew Phonological Laws & 8 Rabbinic Nikud Rules**: Added `vowel_before_shuruk_vav`, `word_initial_non_bgdkft_dagesh`, `dagesh_after_initial_shuruk_vav`, and `strip_spurious_leading_dagesh()` in [hebrew_norm.py](../../scripts/smlib/hebrew_norm.py); refined `valency_3pl_verb_over_3ms_noun` in [repair_nikud_and_homographs.py](../../scripts/repair_nikud_and_homographs.py); and added `8` prefix-free consonant-locked declarative rules (`מִדַּת`, `מִמָּה`, defective `הִתְעוֹרְרֻת`, `תַּרְדֵּמָתָם`/`תַּרְדֵּמָתָהּ`, `הֵצֵרוּ`, `דָחִיק`, `מֵיצֵר`) in [rabbinic_nikud_rules.json](../../local_db/rabbinic_nikud_rules.json).
3. **`Midrash Lekach Tov` Taxonomy & Explicit `targum` Authority Zone**: Reclassified *Midrash Lekach Tov* (~1108 CE) from `midrash_aggadah` (500 CE) to Tier 4 `rishonim` and its 19th-century supercommentaries (*Beur HaRe'em*, *Notes and Corrections*) to Tier 6 `acharonim_chassidus` in [works_registry.json](../../local_db/works_registry.json) and `sefaria.sqlite`; added an explicit `targum` `zone_rule` (`Onkelos `, `Targum `) in [authority_cues_registry.json](../../local_db/authority_cues_registry.json); and recognized `Avot N:M` in `is_canonical_mishnah_tosefta_ref()` ([hebrew_ref_resolver.py](../../scripts/hebrew_ref_resolver.py)).
4. **Leading Bibliographic Locator & Meta-Bridge Span Trimming**: Upgraded `trim_anchor_token_bounds()` in [editorial_sync.py](../../scripts/smlib/editorial_sync.py) to strip swallowed multi-token locators (`ריש הלכות חנוכה`, `ויקרא פרשה כ"ט`, `פרשה נ"ו`, `יומא`), `תרגום` introducers, and meta-bridges (`דקאי`) when absent from the canonical source text and `>= 2` quote tokens remain.
5. **Liturgy & Non-Quoting Sequential `cited_via` Guards**: Hardened `_are_chained_outer_inner()` in [citation_chain_builder.py](../../scripts/citation_chain_builder.py) to forbid liturgy works (`Siddur`, `Machzor`, `Pesach Haggadah`) from becoming sequential `cited_via` parents and to require either an explicit quoting verb or lexical overlap (`>= 0.42`) when an available outer source precedes an inner primary citation.
6. **Oral-Master Disciple-Witness Bridge & Inflection-Tolerant Core-Stem Quote Memory**: Added pure-`smlib` [disciple_witnesses.py](../../scripts/smlib/disciple_witnesses.py) with strict Pydantic v2 models (`DiscipleWitnessRule`, `DiscipleWitnessMatch`), registry-driven `disciple_witness_rules`, BM25 FTS5 + attribution-marker verification (`Sefat Emet` citing `מאא"ז מו"ר זצלה"ה` for *Chidushei HaRim*), and `AdaptiveLearningStore` persistence (`core_citation.learned_disciple_witnesses`), plus morphological `core_stem_entries` recall in [corpus_quote_memory.py](../../scripts/smlib/corpus_quote_memory.py) catching inflected unattributed Chazal allusions (`והחשיכו עיני ישראל בגזירתם` -> `Bereshit Rabbah 2:4`).

---

## Details

### 1. Root Cause of `shadow_idiom_overlay` Corruptions & Phonological Guardrails

Inspection of `local_db/nakdan_ktivmale_cache/chanukah-5678-03.json` and `local_db/nikud_overlay_provenance.json` showed that Dicta Nakdan's top-ranked Option #0 was already correct for `הוֹלֵךְ`, `וּמִמַּה`, `שֶׁשָּׁלְחוּ`, `מִדַּת`, and `מֵיצֵר`, but `overlay_shadow_idioms()` overwrote all five (alongside `16,995` tokens corpus-wide) by matching single-occurrence (`total >= 1`) lossy skeleton bigrams with stopword partners and uncleaned proclitic dagesh chazak.

Fixes implemented:
- [scripts/smlib/hebrew_norm.py](../../scripts/smlib/hebrew_norm.py): Added `strip_spurious_leading_dagesh()` and three word-agnostic phonological laws to `is_phonologically_impossible_nikud()`: `vowel_before_shuruk_vav`, `word_initial_non_bgdkft_dagesh`, and `dagesh_after_initial_shuruk_vav`.
- [scripts/repair_nikud_and_homographs.py](../../scripts/repair_nikud_and_homographs.py): Rebuilt `build_shadow_idiom_index()` and `overlay_shadow_idioms()` to require neither token to be a stopword/function word, exact consonantal keys (allowing only optional leading `ו` on token 0), `total >= 2` witnesses with `>= 0.85` consensus, dagesh cleanup, and phonological rejection; hardened `valency_3pl_verb_over_3ms_noun` (excluding `ב/ל/כ/מ` verbal nouns and preferring `שֶׁ` options); and wired deterministic dagesh repair into `apply_collocation_guardrails()`.
- [local_db/rabbinic_nikud_rules.json](../../local_db/rabbinic_nikud_rules.json): Added `8` prefix-free consonant-locked rules (`colloc_midat_construct`, `colloc_mimah`, `colloc_hitorerut_defective`, `colloc_tardemat_pl`, `colloc_tardemat_f`, `colloc_hetzeru_dative`, `colloc_dachik`, `colloc_meitzer`).

### 2. Taxonomy, Authority Zones, Anchor Boundaries & `cited_via` Chains

- [local_db/works_registry.json](../../local_db/works_registry.json) & [local_db/authority_cues_registry.json](../../local_db/authority_cues_registry.json): Moved `midrash_lekach_tov` to Tier 4 `rishonim` (`1108`), registered `beur_hareem_lekach_tov` and `notes_corrections_lekach_tov` as Tier 6 supercommentaries (`1880`/`1906`), added an explicit `targum` `zone_rule` (`Onkelos `, `Targum `), and added prefix-free `פרש"י` to `rashi`.
- [scripts/smlib/editorial_sync.py](../../scripts/smlib/editorial_sync.py): Added `תרגום`/`אונקלוס` to `ALWAYS_INTRO_STEMS` and `_match_leading_locator_len()` inside `trim_anchor_token_bounds()` so multi-token leading locators (`ריש הלכות חנוכה`, `ויקרא פרשה כ"ט`, `פרשה נ"ו`, bare tractates like `יומא`, and meta-bridges like `דקאי`) are trimmed whenever absent from `src_stems` and at least `2` quote tokens remain.
- [scripts/citation_chain_builder.py](../../scripts/citation_chain_builder.py): Added `_is_liturgy_ref()` blocking liturgy parents in sequential Rule 3 and required `_CHAIN_QUOTING_VERB_RE` or `asymmetric_word_overlap >= 0.42` before linking an available outer work as `cited_via`.
- [scripts/hebrew_ref_resolver.py](../../scripts/hebrew_ref_resolver.py): Recognized `Avot N:M` inside `is_canonical_mishnah_tosefta_ref()`.

### 3. Oral-Master Disciple-Witness Resolution & Morphological Quote Memory

- [scripts/smlib/schemas.py](../../scripts/smlib/schemas.py) & [scripts/smlib/disciple_witnesses.py](../../scripts/smlib/disciple_witnesses.py): Added `DiscipleWitnessRule`, `DiscipleWitnessMatch`, `find_disciple_witness_matches()`, and `record_disciple_witness_learning()`, backed by `disciple_witness_rules` in `authority_cues_registry.json` (`harim_gur`, `kotzk`, `peshischa`) and `core_citation.learned_disciple_witnesses` in `AdaptiveLearningStore`.
- [scripts/smlib/corpus_quote_memory.py](../../scripts/smlib/corpus_quote_memory.py): Added canonical `Bereishit Rabbah` -> `Bereshit Rabbah` folding and morphological `core_stem_entries` sliding-window recall in `find_memory_quote_matches()`.
- [scripts/ingest_user_report.py](../../scripts/ingest_user_report.py): Added `false_cited_via_link`, `"span too long"`, `liturgy_cited_via`, `lekach_tov_citations`, `stale_source_url_mismatches`, and expanded `nikud_trap_re` diagnostics.

### 4. Verification

Covered by offline regression tests in [tests/python/test_chanukah_15_systemic_fixes.py](../../tests/python/test_chanukah_15_systemic_fixes.py), plus `uv run ruff`, `uv run ty check`, `uv run pytest -n auto`, `unittest` (standard & `-O`), `verify_docs.py`, `--audit-process`, `--verify-canaries`, and `validate_data.py`.
