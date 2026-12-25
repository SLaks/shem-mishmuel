# 88. Postpositive Attribution Rescue, Inline Ellipsis Span Closure, Unified Multi-Stratum Quote-Cue & Indirect-Witness Harvester & Nikud Valency Laws

## Summary

Systemic root-cause diagnosis and corpus-wide generalization across all 331 *Shem MiShmuel* shards triggered by an 11-item user mistake report on `vayechi-5676-01`:

1. **Inline Ellipsis Bridging, Pre-Complementizer Topic-NP Trimming & 1-2 Token Witness-Verified Left-Edge Particle Recovery**: Upgraded `smlib.citation_matcher.close_citation_spans`, `smlib.editorial_sync.trim_anchor_token_bounds`, `smlib.corpus_quote_memory.find_memory_quote_matches`, and `citation_chain_builder` (`_extend_leading_matched_words`, `align_and_snap_citation_anchor`) to strip inline ellipsis markers (`וכו'`/`וגו'`) when bridging split anchors, stop matrix-clause topic nouns (`בענין גלות [מצרים] | שישראל...`) from crossing `ש-`/`ד-` complementizers without contiguous source bigrams, and recover 1-2 clipped leading polarity/quantifier/deictic particles (`ולא`, `דכל`, `דהא כל`) across both `source_anchor` and `extra_anchors`.
2. **Bidirectional Postpositive Attribution Resolution (`<clause> [ו]כמ"ש <Authority>,`) & Unified Two-Gear Quote-Cue / Indirect-Witness Harvester (`harvest_uncovered_cue_obligations`)**: Added 8 declarative pattern groups to `scripts/smlib/adaptive_patterns_seed.json` (`postpositive_attribution_cues_he`, `tanach_explicit_verse_cues_he`, `rabbinic_explicit_quote_cues_he`, `liturgy_targum_explicit_quote_cues_he`, `tanach_verse_cue_subject_verbs_he`, `verse_quote_gloss_stop_cues_he`, `topic_framing_prepositions_he`, `quote_left_edge_particle_stems_he`), generalized `smlib.hebrew_norm.extract_conceptual_stems` + `parse_hebrew_number_words` (bidirectional `matching-lexicon.json` acronym equivalence + gematria <-> spelled-out Hebrew number-word `num:<N>` unification without hardcoded acronyms or numbers), unified oral-master disciple carriers and alternate-title parallel redactions in `smlib.disciple_witnesses` + `local_db/authority_cues_registry.json` (`arizal_likkutei_torah` and `arizal_kitvei_haari` across all 9 Chaim Vital *Shemoneh She'arim* corpora, `tzavaat_harivash` -> `Ba'al Shem Tov`, plus `harim_gur`, `kotzk`, `peshischa` -> `Sefat Emet` / `Peri Tzadik` with dynamic `attribution_note_he` synthesis), and replaced narrow single-stratum verse-cue and single-book Arizal harvesters with the Two-Gear `harvest_uncovered_cue_obligations` engine (Gear 1 multi-stratum verbatim quote grounding across Tanach, Mishnah, Bavli, Midrash, Zohar, Liturgy, and Targum; Gear 2 registry-driven indirect-witness and Tier 1 named-authority conceptual grounding).
3. **Universal Nikud Valency & Phonological Impossibility Repairs**: Hardened `_rule_matches_token` so `require_prev` / `require_next` never cross clause-closing punctuation (preserving `עַל רֵישִׁין, שֶׁכְּמוֹ` while fixing `עַל שִׁכְמוֹ`), added valency laws for bare relative-clause construct `-ַת` before clause breaks (`אֲשֶׁר טִהַרְתָּ`, `שֶׁטִּהַרְתָּ`) and periphrastic coordinated participles (`מְטָרְדוֹ וּמְסַלֵּק`), and extended `repair_impossible_phonological_nikud` to repair Dicta `-וּתוּ` abstract-noun 3pl hallucinations (`שְׁלֵימוּתוֹ`), `garbled_patach_vav` (`תְּפִלּוֹת`), quote-wrapped leading dagesh (`"זֹאת"`), and non-Masoretic prose `מֶה` -> `מַה`.
4. **Multi-Window SQLite Witness Seeding, Homonymous Book-Title Framing Guards & User-Report Detector Recall (`11/11`)**: Upgraded `bootstrap_local_witness_sqlite.py` to merge distinct multi-window excerpts per `sefaria_ref`, hardened `obligation_ledger.extract_segment_obligations` against unframed homonymous Biblical/liturgical book titles (`כתונת פסים`, `בית יוסף`, `בתוספות כח`, `דתניא`), and upgraded `ingest_user_report.py` signatures, detectors, and `--verify-canaries` (`14/14`).

## Details

### Root Causes Diagnosed

- **Span Closure & Matrix-Complementizer Boundary**: `_gap_words_align_to_canonical` expanded `וכו'` -> `וכולי` and `וגו'` -> `וגומר` without stripping ellipsis tokens, preventing `close_citation_spans` from merging split Zohar/Midrash/Tanach anchors; `_extend_leading_matched_words` extended leftward over content words matching an unordered bag (`src_stems`) across a `ש-`/`ד-` complementizer boundary (`בענין גלות מצרים | שישראל...`); and left-edge particle recovery ignored `extra_anchors`, `verified_exact` `implicit_allusion` citations, 2-token deictic+quantifier sequences (`דהא כל`), and proclitic-prefixed stems (`ולא`, `דכל`).
- **Postpositive Attributions, Multi-Stratum Quote Cues & Indirect Parallel Redactions**: Forward-only clause extraction attached `<clause> כמ"ש הרמב"ן,` to the post-comma clause instead of the pre-comma attributed clause (and clamped `exact_pred_bonus` at `1.0`), while uncovered explicit quote introducers spanned Tanach (`הכתוב`, `שנאמר`, `דכתיב`), Chazal (`כאמרם ז"ל`, `דתניא`), Liturgy (`כמו שאנו אומרים`), and Targum (`בתרגום`), and uncovered indirect citations spanned all 9 Chaim Vital *Shemoneh She'arim* works (`Sha'ar HaPesukim`, `Sha'ar HaGilgulim`, `Pri Etz Chaim`, `Etz Chaim`, `Sefer HaLikkutim`), *Tzava'at HaRivash* (`Ba'al Shem Tov`), and oral Polish Chassidic masters (`Sefat Emet`, `Peri Tzadik`).
- **Nikud Grammar & Phonology**: Dicta's *ktiv-malei* model mis-segmented `שלימותו` as `שֶׁ-` + `לְ-` + 3pl verb (`-וּתוּ`), vocalized `על שכמו` as `*עַל שֶׁכְּמוֹ`, left bare construct `-ַת` forms (`טָהֳרַת`, `שֶׁטַּהֲרַת`) at relative-clause boundaries lacking any nomen rectum, and read `הָיָ' ... מִטְרָדוֹ וּמְסַלֵּק` as `מִ-` + noun due to a 2-token lookback cap.

### Files Updated

- `scripts/smlib/adaptive_patterns_seed.json`
- `scripts/smlib/schemas.py`
- `scripts/smlib/disciple_witnesses.py`
- `scripts/smlib/audits_store.py`
- `scripts/smlib/citation_matcher.py`
- `scripts/smlib/editorial_sync.py`
- `scripts/smlib/corpus_quote_memory.py`
- `scripts/smlib/obligation_ledger.py`
- `scripts/smlib/hebrew_norm.py`
- `scripts/authority_cue_scanner.py`
- `scripts/citation_chain_builder.py`
- `scripts/refresh_corpus_audit_fixes.py`
- `scripts/repair_nikud_and_homographs.py`
- `scripts/ingest_user_report.py`
- `scripts/bootstrap_local_witness_sqlite.py`
- `scripts/fetch_tanach_and_refs.py`
- `tests/python/test_vayechi_11_systemic_fixes.py`
