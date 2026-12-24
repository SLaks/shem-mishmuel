"""WP2 Unit Tests: Hybrid Witness Retrieval, Scoped Priors, Temporal Spiral Self-Refs, Affine Quote Slicing & 5 Adaptive Text Learners."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import shard_finalizer as sf
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.citation_scorer import DEFAULT_WEIGHTS, DIMENSIONS, ScoringWeights, load_calibrated_scoring_weights
from smlib.corpus_quote_memory import find_memory_quote_matches
from smlib.hybrid_witness import (
    EmbeddedClauseVectorIndex,
    build_pruned_skipgram_postings,
    calibrate_monotonic_l2_scorer_weights,
    consonantal_skeleton_token,
    derive_proclitic_tiers_for_tokens,
    extract_skipgram_hashes,
    is_tiered_stopword,
    learn_contextual_homograph_vocalization_priors,
    learn_witness_aligned_rt_expansions,
    learn_witness_ocr_confusions,
    mine_boundary_pmi_delimiters,
    resolve_temporal_spiral_selfref,
    score_sochatchov_bayesian_candidates,
    should_trigger_clause_vector_search,
    slice_quote_affine_smith_waterman,
)


class TestWP2HybridWitnessAndLearners(unittest.TestCase):
    def test_proclitic_tiers_protect_two_letter_prepositions_from_root_collisions(self) -> None:
        safe_full, vs_only, v_only = derive_proclitic_tiers_for_tokens(
            frozenset({"מן", "על", "אל", "של", "אשר", "לא", "את"}),
            True,
        )
        self.assertIn("אשר", safe_full)
        self.assertNotIn("מן", safe_full)
        self.assertNotIn("על", safe_full)
        self.assertIn("לא", vs_only)
        self.assertIn("את", v_only)
        # 3-letter content roots ("שמן", "בעל", "מלא") must NOT be misclassified as proclitic-prefixed stopwords
        self.assertFalse(is_tiered_stopword("שמן"))
        self.assertFalse(is_tiered_stopword("בעל"))
        self.assertFalse(is_tiered_stopword("מלא"))
        self.assertTrue(is_tiered_stopword("ובאשר"))

    def test_skipgram_postings_prune_per_stratum_and_enforce_idf_floor(self) -> None:
        witnesses = {f"Shabbat {i}a:1": ("bavli", "אמר רב יהודה אמר רב כל המקיים שבת כהלכתו") for i in range(2, 10)}
        witnesses["Shabbat 21b:3"] = ("bavli", "מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון")
        witnesses["Zohar, Miketz 198a:2"] = ("zohar_kabbalah", "יומי דחנוכה תמניא אינון דאינון נהורין עילאין")
        postings = build_pruned_skipgram_postings(witnesses, max_hits_per_stratum=5, min_idf_floor=1.2)
        q_stems = [s for w in "יומי דחנוכה תמניא אינון".split() for s in consonantal_skeleton_token(w)]
        q_hashes = [h for h, _k, _a, _b in extract_skipgram_hashes(q_stems)]
        matched_refs = {ref for h in q_hashes for ref in postings.get(h, ())}
        self.assertIn("Shabbat 21b:3", matched_refs)
        self.assertIn("Zohar, Miketz 198a:2", matched_refs)
        # Over-frequent formula ("כל המקיים שבת כהלכתו" repeated 8 times in bavli > 5 cap) is pruned
        overfreq_stems = [s for w in "המקיים שבת כהלכתו".split() for s in consonantal_skeleton_token(w)]
        overfreq_refs = {
            ref for h, _k, _a, _b in extract_skipgram_hashes(overfreq_stems) for ref in postings.get(h, ())
        }
        self.assertEqual(overfreq_refs, set())

    def test_triggered_embedded_clause_vector_index_and_maxsim_reranking(self) -> None:
        clause_18w = (
            'והנה איתא בזוה"ק דאור החנוכה הוא בחינת נהורא עילאה דנחית לתתא להאיר במקום החושך והקליפות עד שמתבטלים לגמרי'
        )
        self.assertTrue(
            should_trigger_clause_vector_search(clause_18w, discourse_role="yesod", has_resolved_citation=False)
        )
        self.assertFalse(
            should_trigger_clause_vector_search("קצר מאד", discourse_role="yesod", has_resolved_citation=False)
        )
        self.assertFalse(
            should_trigger_clause_vector_search(clause_18w, discourse_role="yesod", has_resolved_citation=True)
        )

        idx = EmbeddedClauseVectorIndex.build(
            [
                ("Zohar, Vayeshev 180a:1", "zohar_kabbalah", "נהורא עילאה דנחית לתתא לאנהרא בחשוכא וקליפין"),
                ("Bava Kamma 60b:2", "bavli", "כל המשלם קנס משלם כפל ארבעה וחמשה בשור ושה"),
            ],
            dim=64,
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "clause_vectors.json"
            idx.save_single_file(p)
            reloaded = EmbeddedClauseVectorIndex.load_single_file(p)
            hits = reloaded.query(clause_18w, top_k=2)
            self.assertGreaterEqual(len(hits), 1)
            self.assertEqual(hits[0].sefaria_ref, "Zohar, Vayeshev 180a:1")
            self.assertGreater(hits[0].maxsim_score, 0.25)

    def test_sochatchov_bayesian_priors_boost_dynastic_cues_but_cap_weak_lexical_matches(self) -> None:
        # Strong lexical match + כ"ק אאמו"ר זצלה"ה honorific boosts Avnei Nezer over generic work
        strong = score_sochatchov_bayesian_candidates(
            'וכמו שכתב כ"ק אאמו"ר זצלה"ה בענין שביתת מלאכה בשבת',
            [
                ("Avnei Nezer, Orach Chaim 52:1", "avnei_nezer", 0.72),
                ("Magen Avraham 242:1", "magen_avraham", 0.72),
            ],
            section_id="vayeshev",
        )
        self.assertEqual(strong[0].sefaria_ref, "Avnei Nezer, Orach Chaim 52:1")
        self.assertEqual(strong[0].triage_action, "auto_accept")

        # Anti-hallucination guard: weak lexical match (< 0.42) MUST downgrade to escalate even with strong prior
        weak = score_sochatchov_bayesian_candidates(
            'וכמו שכתב כ"ק אאמו"ר זצלה"ה באבני נזר',
            [("Avnei Nezer, Orach Chaim 52:1", "avnei_nezer", 0.28)],
            section_id="vayeshev",
            canon_freq_by_ref={"Avnei Nezer, Orach Chaim 52:1": 50},
        )
        self.assertEqual(weak[0].triage_action, "escalate")

    def test_temporal_spiral_selfref_enforces_chronology_hebrew_labels_and_abstention(self) -> None:
        candidates = [
            {
                "maamar_id": "chanukah-5673-01",
                "seg_index": 2,
                "section_title_he": "חנוכה",
                "year_he": 'תרע"ג',
                "year_numeric": 5673,
                "section_order": 10,
                "text_he": "ענין נר חנוכה כבתה אין זקוק לה מצד פנימיות האור העליון",
                "witness_refs": ["Shabbat 21b:3", "Zohar, Miketz 198a:2"],
            },
            {
                "maamar_id": "chanukah-5675-01",
                "seg_index": 2,
                "section_title_he": "חנוכה",
                "year_he": 'תרע"ה',
                "year_numeric": 5675,
                "section_order": 10,
                "text_he": "ענין נר חנוכה כבתה אין זקוק לה מצד פנימיות האור העליון",
                "witness_refs": ["Shabbat 21b:3", "Zohar, Miketz 198a:2"],
            },
        ]
        hits = resolve_temporal_spiral_selfref(
            cue_text_he="כמו שנתבאר אצלנו בשנה העברה",
            context_text_he="בענין נר חנוכה כבתה אין זקוק לה ופנימיות האור",
            source_maamar_id="chanukah-5674-01",
            source_year_numeric=5674,
            source_section_order=10,
            source_witness_refs=["Shabbat 21b:3"],
            corpus_candidates=candidates,
            witness_df={"Shabbat 21b:3": 4},
            abstention_floor=0.40,
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].target_maamar_id, "chanukah-5673-01")
        self.assertEqual(hits[0].target_year_he, 'תרע"ג')
        self.assertEqual(hits[0].target_section_he, "חנוכה")

        # Unrelated query falls below abstention floor -> returns []
        abstained = resolve_temporal_spiral_selfref(
            cue_text_he="כמבואר לעיל",
            context_text_he="פרה אדומה ומי חטאת במדבר צין",
            source_maamar_id="chanukah-5674-01",
            source_year_numeric=5674,
            source_section_order=10,
            source_witness_refs=[],
            corpus_candidates=candidates,
            witness_df={},
            abstention_floor=0.45,
        )
        self.assertEqual(abstained, [])

    def test_affine_smith_waterman_splits_inline_authorial_gloss_and_assigns_two_tier_contract(self) -> None:
        seg_raw = "דאיתא בגמרא נר חנוכה מצוה להניחה על פתח ביתו פירוש להמשיך הקדושה גם לחוץ מבחוץ וכמבואר שם."
        anchor_str = "נר חנוכה מצוה להניחה על פתח ביתו פירוש להמשיך הקדושה גם לחוץ מבחוץ"
        cs = seg_raw.index(anchor_str)
        ce = cs + len(anchor_str)
        witness_he = "נר חנוכה מצוה להניחה על פתח ביתו מבחוץ"

        sw = slice_quote_affine_smith_waterman(
            anchor_str,
            witness_he,
            anchor_base_offset=cs,
            citation_mode="direct_quote",
        )
        self.assertEqual(sw.apparatus_tier, "makor")
        self.assertGreaterEqual(len(sw.anchor_spans), 2)
        for s_cs, s_ce, s_txt in sw.anchor_spans:
            self.assertEqual(seg_raw[s_cs:s_ce], s_txt)
            self.assertNotIn("פירוש", s_txt)

        doc: dict[str, object] = {
            "maamar_id": "chanukah-5674-02",
            "segments": [{"seg_index": 2, "source_raw": seg_raw}],
            "citations": [
                {
                    "citation_id": "c1",
                    "seg_index": 2,
                    "citation_mode": "direct_quote",
                    "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": anchor_str},
                    "canonical_excerpt_he": witness_he,
                    "quote_spans": [[0, len(witness_he)]],
                    "verification": {"status": "verified_exact"},
                },
                {
                    "citation_id": "c2",
                    "seg_index": 2,
                    "citation_mode": "paraphrase",
                    "source_anchor": {"char_start": 0, "char_end": 11, "exact_text": seg_raw[:11]},
                    "canonical_excerpt_he": witness_he,
                    "quote_spans": [],
                    "verification": {"status": "verified_paraphrase"},
                },
            ],
        }
        changed, split = sf.assign_two_tier_makor_remez(doc)
        self.assertTrue(changed)
        self.assertTrue(split)
        cits = doc["citations"]
        self.assertIsInstance(cits, list)
        c1, c2 = cits[0], cits[1]
        self.assertEqual(c1["apparatus_tier"], "makor")
        self.assertTrue(bool(c1.get("extra_anchors")))
        self.assertEqual(c2["apparatus_tier"], "remez")

    def test_five_adaptive_text_learners_enforce_minimal_pairs_rt_plausibility_and_simplex_weights(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "pipeline_learning.json"
            store = AdaptiveLearningStore.load(lp)

            # 1. OCR confusion learner protects minimal pairs (ברא/בדא, אחר/אחד) while recording real OCR swaps
            ll = learn_witness_ocr_confusions(
                [
                    ("m1", "ברא", "בדא"),
                    ("m1", "אחר", "אחד"),
                    ("m1", "התכללות", "התבללות"),
                    ("m2", "להתכלל", "להתבלל"),
                ],
                store,
                corpus_word_freq={"ברא": 80, "בדא": 20, "התכללות": 30, "התבללות": 0},
            )
            self.assertNotIn("ר->ד", ll)
            self.assertIn("כ->ב", ll)

            # 2. Contextual +-2-token homograph vocalization priors
            priors = learn_contextual_homograph_vocalization_priors(
                [
                    ("m1", "בְּרֵאשִׁית בָּרָא אֱלֹקִים אֵת הַשָּׁמַיִם"),
                    ("m2", "כַּאֲשֶׁר בָּרָא אֱלֹקִים אָדָם עַל הָאָרֶץ"),
                ],
                store,
            )
            self.assertEqual(priors.get("right:ברא:אלקים"), "בָּרָא")

            # 3. Context-disambiguated RT expansion learner gated by is_plausible_rt_expansion & decoupled from offsets
            for mid in ("m1", "m2", "m3"):
                learned_rt = learn_witness_aligned_rt_expansions(
                    [(mid, 'ובחינת א"א העליון', "ובחינת אריך אנפין העליון")],
                    store,
                    run_id=f"run_{mid}",
                )
            self.assertIn('ובחינת|א"א|העליון', learned_rt)
            resolved_rt = store.lookup_rt_context_prior(
                'א"א',
                prev_tok="ובחינת",
                next_tok="העליון",
                allowed_options=["אברהם אבינו", "אריך אנפין"],
            )
            self.assertEqual(resolved_rt, "אריך אנפין")

            # 4. Boundary-PMI quote introducer & closing-delimiter mining
            s1 = 'כמ"ש ויכלו השמים והארץ עכ"ל ועיין שם.'
            s2 = 'כמ"ש בראשית ברא אלקים עכ"ל ודו"ק.'
            pmi = mine_boundary_pmi_delimiters(
                [
                    ("m1", s1, [(5, 22)]),
                    ("m2", s2, [(5, 21)]),
                ],
                store,
                min_count=2,
                min_pmi=0.8,
            )
            self.assertIn('כמ"ש', pmi["introducers"])
            self.assertIn('עכ"ל', pmi["closing_delimiters"])

            # 5. Monotonic L2-regularized scorer weight calibration on non-negative simplex
            examples = [
                ((0.95, 0.90, 0.85, 0.80, 0.92, 0.90, 0.85, 0.95), 1),
                ((0.88, 0.85, 0.80, 0.78, 0.90, 0.88, 0.82, 0.90), 1),
                ((0.40, 0.35, 0.50, 0.45, 0.20, 0.75, 0.70, 0.60), 0),
                ((0.35, 0.30, 0.45, 0.40, 0.15, 0.80, 0.65, 0.55), 0),
            ]
            cal_w = calibrate_monotonic_l2_scorer_weights(examples)
            self.assertEqual(len(cal_w), len(DIMENSIONS))
            self.assertAlmostEqual(sum(cal_w), 1.0, places=3)
            self.assertTrue(all(x >= 0.03 for x in cal_w))

            payload = dict(zip(DIMENSIONS, cal_w, strict=True))
            for idx_s in range(1, 4):
                store.record_empirical_learner_observation(
                    "calibrated_scorer_weights",
                    "active_simplex_v1",
                    source_id=f"m{idx_s}",
                    run_id=f"cal_{idx_s}",
                    payload=payload,
                )
            store.save()
            loaded_w = load_calibrated_scoring_weights(lp)
            self.assertIsInstance(loaded_w, ScoringWeights)
            self.assertGreater(loaded_w.work_authority_match, 0.03)

    def test_corpus_quote_memory_skipgram_query_parity_and_scorer_weight_guards(self) -> None:
        # Witness with plural ם/ן suffix & 2-char stem ("נר") must match via 3-of-4 skip-gram in find_memory_quote_matches
        sample = "נר חנוכה מצותם להדליקם בפתחיהם"
        postings = build_pruned_skipgram_postings(
            {"Shabbat 21b:5": ("bavli", sample)},
            max_hits_per_stratum=5,
            min_idf_floor=0.1,
        )
        mem_doc = {
            "entries": [],
            "core_stem_entries": [],
            "skipgram_postings": {h: list(refs) for h, refs in postings.items()},
        }
        # Insert 1 extra word ("הקדושים") inside the 4-word window -> 3-of-4 skip-gram still recovers Shabbat 21b:5!
        seg_raw = "והנה נר חנוכה הקדושים מצותם להדליקם בפתחיהם כמבואר."
        matches = find_memory_quote_matches(seg_raw, mem_doc)
        self.assertTrue(any(m[2] == "Shabbat 21b:5" for m in matches))

        # Bool and NaN values in calibrated_scorer_weights payload must reject back to DEFAULT_WEIGHTS
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "bad_weights.json"
            bad_store = AdaptiveLearningStore.load(lp)
            bad_payload: dict[str, object] = {d: 0.125 for d in DIMENSIONS}
            bad_payload["lexical_fidelity"] = True
            for idx_s in (1, 2, 3):
                bad_store.record_empirical_learner_observation(
                    "calibrated_scorer_weights",
                    "active_simplex_v1",
                    source_id=f"m{idx_s}",
                    run_id=f"r{idx_s}",
                    payload=bad_payload,  # type: ignore[arg-type]
                )
            bad_store.save()
            self.assertEqual(load_calibrated_scoring_weights(lp), DEFAULT_WEIGHTS)


if __name__ == "__main__":
    unittest.main()
