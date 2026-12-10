# 36 — Generalized Proclitic Matching, Witness Chronology, Auto-Mined Quote Memory & Adaptive Nikud Learning

## Summary

Replaced hardcoded word/prefix lists, per-shard locality assumptions, static Rishonim allowlists, single-quote regex tuples, and growing imperative Python `if`-chains with general, prefix-free, SQLite-calibrated, and self-improving infrastructure across all 8 pipelines:

1. **Unified Hebrew Proclitic Prefix Engine (`scripts/smlib/hebrew_norm.py`)**: Added grammar-aware 1–3 letter proclitic validation (`is_valid_proclitic_prefix`), shortest-stem-cluster alias deduplication (`deduplicate_proclitic_aliases`), multi-word proclitic matching (`strip_proclitic_prefix`, `matches_with_proclitics`), and consonant-locked algorithmic prefix pointing (`point_proclitic_prefix`), cutting `local_db/authority_cues_registry.json` (`schema_version: 2.0.0`) from 600+ manually prefixed entries to 228 canonical prefix-free aliases across 174 authorities.
2. **Chronological Witness Tiering (`scripts/smlib/chronology.py`) & Comparative Blind Escalation**: Backfilled `chronology_tier` (`1` Tanakh .. `7` Modern/Self) and `era_year` across all `728,180` rows in `local_db/sefaria.sqlite`, eliminating Sefaria SQLite mislabeling of later Acharonim (`Arukh HaShulchan`, `Ohr Sameach`, `Metzudat David`, `Ben Yehoyada`, `Meshekh Chokhmah`) and wiring `comparative_witness_ab` blind metadata plus `core_citation.learned_witness_upgrades`.
3. **Auto-Mined Corpus Citation Memory (`scripts/smlib/corpus_quote_memory.py`)**: Mined `3,325` unambiguous direct-quote entries directly from `data/maamarim/**/*.json` (`0` conflicting refs, with stem-coverage gating) plus `core_citation.learned_quote_witnesses`, automatically refreshed on every `smlib.corpus_commit.rebuild_and_commit_corpus_indexes()` run.
4. **Alignment-First Quote Boundaries, Single-Source Lexicons, Singleton Zohar Upgrade & IDF Recentering**: Unified `CANONICAL_INTRO_STEMS` / `_BOOK_LOCATOR_TOKENS` across `merge_extracted_citations.py`, `validate_data.py`, and `prepare_citation_blind_batches.py`; added Smith-Waterman alignment-first boundary snapping (`citation_highlighter.aligned_anchor_bounds`); added singleton coarse Zohar daf canonicalization via `zohar_daf_to_parsha_refs`; and replaced static generic stopword skips with SQLite FTS5 IDF weights.
5. **Declarative Consonant-Locked Nikud Rules & 8th `AdaptiveLearningStore` Pipeline (`nikud`)**: Migrated all collocation guardrails into `local_db/rabbinic_nikud_rules.json` with load-time consonant-lock enforcement, wired automatic corpus-verified promotion from `nikud_contextual_overrides.json` (`131` promoted bigrams at `>= 95%` corpus agreement) + `suppressed_morph_rules`, and added cross-corpus health telemetry, Dicta cache checks, Global Nikud Consistency Sieve, and 1-edit typo queue routing (`scripts/audit_corpus_health.py`, `validate_data.py --report`, `detect_typos.py` Strategy J).

---

## Details

### 1. Unified Proclitic Prefix Engine & Registry Deduplication
Manual enumeration of Hebrew prefix combinations (`רש"י`, `ברש"י`, `וברש"י`, `כברש"י`, `שברש"י`, or `חיות`..`ומהחיות`) does not scale and silently drops valid combinations like `לכשי...` or `ודב...`.
- `scripts/smlib/hebrew_norm.py` implements positional 1–3 letter proclitic grammar (`_SINGLE_PROCLITICS`, `_DOUBLE_PROCLITICS`, `_TRIPLE_PROCLITICS`) alongside shortest-stem clustering in `deduplicate_proclitic_aliases()` so root-initial letters (`מהר"ל`, `מדרש`, `כלי יקר`) are preserved while prefixed forms collapse cleanly onto canonical stems.
- `point_proclitic_prefix(prefix, pointed_stem)` vocalizes prefixes right-to-left (handling *shuruk* before BUMAP/shva, definite `הַ`/`הָ`/`הֶ` with *dagesh chazak*, prepositional *chirik* before shva, `מֵ` before gutturals, `שֶׁ`, and `דְּ`), verifying strict consonant invariance (`strip_diacritics(out) == prefix + strip_diacritics(pointed_stem)`).
- `scripts/authority_cue_scanner.py` uses `match_authority_alias()` so `local_db/authority_cues_registry.json` (`schema_version: 2.0.0`) remains purely prefix-free (`174` authorities, `228` aliases).

### 2. SQLite Chronology Migration & Comparative Witness Ranking
Inspecting `local_db/sefaria.sqlite` showed that raw `segments.category` grouped `Metzudat David`, `Ben Yehoyada`, and `Rashash` under `mishnah_tosefta`, and grouped `Shulchan Arukh` / `Turei Zahav` under `rishonim`.
- `scripts/smlib/chronology.py` computes `chronology_tier` (`1` Tanakh, `2` Chazal, `3` Geonim/Zohar, `4` Rishonim, `5` Early Acharonim `<= 1750`, `6` Late Acharonim/Chassidus `<= 1926`, `7` Modern/Self) using `smlib.works_registry`, `hebrew_ref_resolver.citation_category_for_ref`, Sefaria path prefixes, and targeted prefix overrides, migrating all `728,180` rows in SQLite with index `idx_segments_chronology_tier`.
- `citation_chain_builder.py` and `verify_and_resolve_extractions.py` use `smlib.chronology` to block later Acharon hijackings, honor `AdaptiveLearningStore` `core_citation.learned_witness_upgrades`, and emit `comparative_rival` (`mode: "comparative_witness_ab"`) payloads into `prepare_citation_blind_batches.py`.

### 3. Auto-Mined Corpus Citation Memory, Unified Introducers, Zohar & IDF
- `scripts/smlib/corpus_quote_memory.py` extracts normalized 2–4 word content signatures from `verified_exact` direct quotes across assembled shards (`0` conflicting refs, repeated across `>= 2` maamarim or containing a rare `df < 40` SQLite token), mining `3,325` entries (`local_db/corpus_quote_memory.json`) including `טפסר -> Rashi on Shabbat 23a:2:1` with stem-coverage verification (`>= 0.65`) and automatic refresh in `smlib.corpus_commit`.
- `merge_extracted_citations.py` derives `_BOOK_LOCATOR_TOKENS` dynamically from `hebrew_ref_data` + `authority_cues_registry.json`, exports `is_leading_intro_token()` (shared by `validate_data.py` and `prepare_citation_blind_batches.py`), and snaps edge wrappers via `citation_highlighter.aligned_anchor_bounds()`.
- `citation_chain_builder.py` upgrades even singleton coarse `Zohar \d+:\d+[ab]` citations via `smlib.work_matcher.zohar_daf_to_parsha_refs()` and centers long excerpts by SQLite FTS5 IDF (`log(1 + 728180 / (1 + df))`).

### 4. Declarative Nikud Rules, 8th Learning Pipeline & Health Telemetry
- `local_db/rabbinic_nikud_rules.json` stores prefix-free collocation guardrails validated at load time by `load_rabbinic_nikud_rules()` (`ValueError` on any consonant-lock violation).
- `scripts/smlib/adaptive_learning.py` adds the 8th pipeline (`nikud`: `learned_bigram_overrides`, `suppressed_morph_rules`) and `sync_contextual_overrides_to_learning()`, which cross-checks every positional override bigram across all assembled shards before promoting (`131` promoted bigrams at `>= 95%` corpus agreement, `0` consonant mismatches).
- `scripts/audit_corpus_health.py` (wired into `validate_data.py --report` and `detect_typos.py` Strategy J) provides cross-corpus citation drift telemetry, Global Nikud Consistency Sieve outliers, `nakdan_ktivmale_cache/` coverage warnings in `verify_stage_outputs.py`, and automatic typo-queue routing (`local_db/nikud_routed_typo_candidates.json`) for 1-edit `ו`/`י` print variants.
