# Note 110 — Closed-Loop Adaptive Nikud Collocations & End-to-End Adaptive Feature Generalization

## Summary

Upgrades Rabbinic nikud collocation disambiguation and all recent Waves 9–12 feature subsystems from static rules/literals to **closed-loop `AdaptiveLearningStore` + `smlib.adaptive_patterns` readers and feedback writers** across all 68 Parsha & Yom Tov sections.

## Details

1. **First-Class `nikud.learned_collocation_rules` & Closed-Loop Authority-Grounded Homograph Mining (`scripts/smlib/adaptive_learning.py`, `scripts/repair_nikud_and_homographs.py`)**:
   - Added `nikud.learned_collocation_rules` (`RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.92)`) to `PIPELINE_POLICIES["nikud"]` and implemented `mine_authority_grounded_nikud_collocations()`, wired into both `repair_nikud_and_homographs.py --overlay-only` and `shard_finalizer.mine_all_corpus_learning()`.
   - Identifies empirically polysemous homograph stems (`>= 2` distinct valid pointed forms across assembled shards and pointed SQLite `tanach`/`siddur`/`mishnah_tosefta`/`bavli`/`midrash_aggadah` witnesses) and automatically promotes consonant-locked directional neighbor collocations (`prev` / `next` content words, `>= 2` distinct sources at `>= 92%` dominance, zero phonological defects) into `nikud.learned_collocation_rules` and `nikud.learned_bigram_overrides`, while mining phonological repairs into `nikud.learned_malformed_repairs`.
   - Added `load_effective_rabbinic_nikud_rules()` to merge seed `local_db/rabbinic_nikud_rules.json` rules dynamically with active `nikud.learned_collocation_rules` while honoring `nikud.suppressed_morph_rules`, and updated `load_nikud_rule_excluded_stems()` so learned homograph stems are never flattened by unigram consensus.
   - Upgraded `apply_collocation_guardrails()` to project `learned_bigram_overrides` / `homograph_collocations` onto proclitic-prefixed tokens via `strip_proclitic_prefix` + `point_proclitic_prefix`, and unlocked `nikud.learned_unigram_canonicals` (`>= 5`-letter non-homograph consensus forms) proactively on non-protected tokens rather than gating them solely behind `is_phonologically_impossible_nikud()`.

2. **Adaptive Pattern Migration Across Contextual Nikud Laws & Honorific Span Veto (`scripts/smlib/nikud_audit.py`, `scripts/citation_highlighter.py`, `scripts/smlib/adaptive_patterns_seed.json`)**:
   - Replaced static sets/tuples in `smlib.nikud_audit` (`_ELOKEI_GENITIVE_COMPLEMENTS_HE`, `_ACHER_SINGULAR_NOUN_HEADS_HE`, `_NEGATIVE_JUSSIVE_FOLLOWERS_HE`, Law `N8c` plural `-יות` genitive nouns & plural modifiers) with dynamic `smlib.adaptive_patterns` buckets (`nikud_elokei_genitive_complements_he`, `nikud_acher_singular_noun_heads_he`, `nikud_negative_jussive_followers_he`, `nikud_plural_ut_genitive_nouns_he`, `nikud_plural_ut_modifiers_he`).
   - Replaced the inline honorific span tuple in `citation_highlighter.find_quoted_spans()` with `citation_highlight_honorific_only_spans_he` + structural zero-predicative-stem verification via `count_predicative_quote_memory_stems()`.

3. **Closed-Loop Commentator External Resolutions, Universal Chapter-Refrain Learning & Homonymous Title Priors (`scripts/citation_chain_builder.py`, `scripts/shard_finalizer.py`)**:
   - Replaced `_META_COMM_STEMS` and `_META_GLOSS_CONNECTOR_STEMS_HE` with `commentator_meta_cue_stems_he` (augmented dynamically from `WorksRegistry` probe stems) and `meta_gloss_connector_stems_he`.
   - Generalized `Psalms 136` refrain rescue to **any** Tanach `<Book> <Chapter>:<Verse>` chapter by computing chapter-local refrain stems dynamically (`>= 35%` verse frequency in SQLite).
   - Generalized book-title-vs-Tanach-verse collisions (`ולאור באור החיים -> Job 33:30`) to any post-Tanach work title colliding with a verbatim SQLite `tanach` verse when commentary-unique stem overlap is zero, consulting and recording `AdaptiveLearningStore.get_homonymous_title_prior()` / `record_homonymous_title_prior()`.
   - Upgraded `persist_shard_feedback_events()` and `enforce_primary_source_honesty()` to persist and consult phrase-conditioned work-level commentator resolutions (`f"{display_ref_he} || {phrase_sig}"`) in `external_sources.learned_external_resolutions` + `core_citation.paraphrase_to_primary_redirects`.

4. **Closed-Loop `rashei_tevos` (`ס"ה`), `selfref` Discourse Cues & Colophon Pattern Cues (`scripts/rashei_tevos_resolver.py`, `scripts/temporal_selfref_resolver.py`, `scripts/shard_finalizer.py`, `scripts/refresh_corpus_audit_fixes.py`)**:
   - Wired `lookup_rt_context_prior()` + `rt_gematria_number_context_cues_he` into `ס"ה` disambiguation and added `ס"ה`, `ר"ח`, and `ר"ב` to `mine_corpus_nikud_and_rt_consensus()`.
   - Wired `selfref_authorial_discourse_cues_he`, `selfref.non_selfref_phrases`, and `selfref_reject` feedback persistence into `sanitize_shard_self_refs()`, and migrated `_PRINTER_COLOPHON_RE` to `printer_colophon_cues_he`.

## Verification

- `tests/python/test_adaptive_nikud_and_feature_learning.py` + full `pytest -n 2` suite, `ruff format --check`, `ruff check`, `ty check` (`linux` & `win32`), `scripts/verify_docs.py`, `scripts/validate_data.py --strict-editorial`, `scripts/ingest_user_report.py --verify-canaries` (`31/31`), `npm run check`, and `npm run test:contract`.
