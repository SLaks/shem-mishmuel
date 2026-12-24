# 88. Postpositive Attribution Rescue, Inline Ellipsis Span Closure, Arizal/Verse-Cue Grounding & Nikud Valency Laws

## Summary

Systemic root-cause diagnosis and corpus-wide remediation across all 331 *Shem MiShmuel* shards triggered by an 11-item user mistake report on `vayechi-5676-01`:

1. **Inline Ellipsis Bridging, Pre-Complementizer Topic-NP Trimming & 1-2 Token Witness-Verified Left-Edge Particle Recovery**: Upgraded `smlib.citation_matcher.close_citation_spans`, `smlib.editorial_sync.trim_anchor_token_bounds`, `smlib.corpus_quote_memory.find_memory_quote_matches`, and `citation_chain_builder` (`_extend_leading_matched_words`, `align_and_snap_citation_anchor`) to strip inline ellipsis markers (`וכו'`/`וגו'`) when bridging split anchors, stop matrix-clause topic nouns (`בענין גלות [מצרים] | שישראל...`) from crossing `ש-`/`ד-` complementizers without contiguous source bigrams, and recover 1-2 clipped leading polarity/quantifier/deictic particles (`ולא`, `דכל`, `דהא כל`) across both `source_anchor` and `extra_anchors` (while blocking non-source prepositional prefixes such as `בלא תתורו`).
2. **Bidirectional Postpositive Attribution Resolution (`<clause> [ו]כמ"ש <Authority>,`), Explicit Scripture Verse-Cue Grounding & Lurianic Parallel-Redaction Grounding**: Added 4 declarative pattern groups to `scripts/smlib/adaptive_patterns_seed.json` (`postpositive_attribution_cues_he`, `tanach_explicit_verse_cues_he`, `topic_framing_prepositions_he`, `quote_left_edge_particle_stems_he`), taught `obligation_ledger` and `authority_cue_scanner` plene/defective title folding (`ליקוטי`<->`לקוטי`), 4-word authority windows, and postpositive clause directionality, and added deterministic passes in `citation_chain_builder` rescuing postpositive misattachments (`Ramban on Genesis 25:34:1`, `Ramban on Genesis 15:13:1`), explicit Scripture cues (`Psalms 51:10`, `Proverbs 31:21`, `Proverbs 22:18`, `Hosea 11:3`, `Ezekiel 20:33`, `Proverbs 31:14`), and uncovered `בלקוטי התורה מהאר"י` teachings (`Sha'ar HaPesukim, Parashat Vayigash 7`).
3. **Universal Nikud Valency & Phonological Impossibility Repairs**: Hardened `_rule_matches_token` so `require_prev` / `require_next` never cross clause-closing punctuation (preserving `עַל רֵישִׁין, שֶׁכְּמוֹ` while fixing `עַל שִׁכְמוֹ`), added valency laws for bare relative-clause construct `-ַת` before clause breaks (`אֲשֶׁר טִהַרְתָּ`, `שֶׁטִּהַרְתָּ`) and periphrastic coordinated participles (`מְטָרְדוֹ וּמְסַלֵּק`), and extended `repair_impossible_phonological_nikud` to repair Dicta `-וּתוּ` abstract-noun 3pl hallucinations (`שְׁלֵימוּתוֹ`, `מִשְּׁלֵימוּתוֹ`, `לִשְׁלֵימוּתוֹ`), `garbled_patach_vav` (`תְּפִלּוֹת`, `דְּמִפּוּרְסַם`), and non-Masoretic prose `מֶה` -> `מַה` while aligning `_QUIESCENT_YOD_DAGESH_RE` on *ktiv-malei* `הַוִּוידּוּי`.
4. **SQLite Schema Migration Parity & User-Report Detector Recall (`11/11`)**: Harmonized `segments.stream_label_he` DDL across `bootstrap_local_witness_sqlite.py` and `fetch_tanach_and_refs.py`, and upgraded `ingest_user_report.py` signatures, detectors, sibling sweeps, and `--audit-process`.

## Details

### Root Causes Diagnosed

- **Span Closure & Matrix-Complementizer Boundary**: `_gap_words_align_to_canonical` expanded `וכו'` -> `וכולי` and `וגו'` -> `וגומר` without stripping ellipsis tokens, preventing `close_citation_spans` from merging split Zohar/Midrash/Tanach anchors; `_extend_leading_matched_words` extended leftward over content words matching an unordered bag (`src_stems`) across a `ש-`/`ד-` complementizer boundary (`בענין גלות מצרים | שישראל...`); and left-edge particle recovery ignored `extra_anchors`, `verified_exact` `implicit_allusion` citations, 2-token deictic+quantifier sequences (`דהא כל`), and proclitic-prefixed stems (`ולא`, `דכל`).
- **Postpositive Attributions, Verse Cues & Lurianic Titles**: Forward-only clause extraction attached `<clause> כמ"ש הרמב"ן,` to the post-comma clause (`ויעקב המובחר...`) instead of the pre-comma attributed clause (`ואברהם ויצחק הי' כמלכים`), while `_is_obligation_covered` treated post-comma anchors (and previous-sentence Zohar anchors) as discharging unrelated obligations.
- **Nikud Grammar & Phonology**: Dicta's *ktiv-malei* model mis-segmented `שלימותו` as `שֶׁ-` + `לְ-` + 3pl verb (`-וּתוּ`), vocalized `על שכמו` as `*עַל שֶׁכְּמוֹ`, left bare construct `-ַת` forms (`טָהֳרַת`, `שֶׁטַּהֲרַת`) at relative-clause boundaries lacking any nomen rectum, and read `הָיָ' ... מִטְרָדוֹ וּמְסַלֵּק` as `מִ-` + noun due to a 2-token lookback cap.

### Files Updated

- `scripts/smlib/adaptive_patterns_seed.json`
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
