"""Offline regression tests for all 8 audit-driven systemic pipeline fixes."""

from __future__ import annotations

import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import authority_cue_scanner as acs
import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import citation_highlighter as ch
import citation_zone_matcher as czm
import parallel_retriever as pr
import prepare_citation_review_packets as pcrp
import validate_batch as vb
from smlib import adaptive_learning as al
from smlib import blind as blind_mod
from smlib import citation_graph as cg
from smlib import citation_matcher as cm
from smlib import citation_scorer as cs_mod
from smlib import hebrew_norm as hn
from smlib import hebrew_text as ht
from smlib import quote_worthiness as qw
from smlib.schemas import HardNegativeCanaryRecord, SpanEdgeFeedback


class TestAuditSystemicFixes(unittest.TestCase):
    # ------------------------------------------------------------------
    # Fix 1: Asymmetric setup-to-chiddush excerpt windowing + entailment
    # ------------------------------------------------------------------
    def test_fix1_chiddush_excerpt_windowing_and_entailment(self) -> None:
        shared_setup = "איתא במדרש רבה פרק יז והנה יעקב אבינו שלח מלאכים אל עשו אחיו ושלח לו דברים קשים. " * 3
        tirutz = (
            "ויש לומר דהנה החילוק בין עשו ליעקב הוא בחינת מידת הדין לעומת מידת הרחמים. "
            "ועל כן נרמז כאן סוד המנחה שנשלחה כדי להמתיק את הגבורות בשורשם ולגלות אור הקדושה."
        )
        full_html = f"<h1>כותרת</h1><b>פתיחה</b> {shared_setup}{tirutz}"
        ex = hn.center_chiddush_excerpt(
            full_html,
            "מדרש רבה יעקב אבינו שלח מלאכים עשו",
            cited_excerpts=[shared_setup],
            footnote_he="מבאר החילוק בין מידת הדין ומידת הרחמים להמתיק הגבורות",
            max_len=280,
        )
        self.assertNotIn("<h1>", ex)
        self.assertNotIn("<b>", ex)
        self.assertIn("להמתיק", ex)
        rec, matched, total = hn.check_excerpt_footnote_entailment(
            ex,
            "מבאר החילוק בין מידת הדין ומידת הרחמים להמתיק הגבורות",
        )
        self.assertGreater(total, 0)
        self.assertGreaterEqual(matched, 2)
        self.assertGreaterEqual(rec, 0.5)

    # ------------------------------------------------------------------
    # Fix 2: Cue masking, dispersion guard, anaphora, RT shadow
    # ------------------------------------------------------------------
    def test_fix2_cue_masking_and_dispersion_entropy_guard(self) -> None:
        self.assertTrue(qw.is_generic_cue_or_stock_formula('כמ"ש הרמב"ן'))
        self.assertTrue(qw.is_generic_cue_or_stock_formula("בכמה מקומות"))
        self.assertTrue(qw.is_generic_cue_or_stock_formula("אברהם יצחק ויעקב"))
        self.assertFalse(qw.is_generic_cue_or_stock_formula("לא תגנוב ולא תכחשו"))

        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
            con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(he_consonants, content='')")
            for idx in range(1, 12):
                sref = f"Work{idx} 1:1"
                con.execute("INSERT INTO segments VALUES (?, ?)", (sref, "פתח ביתו לרווחה"))
                con.execute(
                    "INSERT INTO segments_fts(rowid, he_consonants) VALUES (?, ?)",
                    (idx, "פתח ביתו לרווחה"),
                )
            ctx = cs_mod.CitationCorpusContext(
                segments_by_ref={
                    "Work1 1:1": {
                        "sefaria_ref": "Work1 1:1",
                        "category": "bavli",
                        "he_text": "פתח ביתו לרווחה",
                        "he_consonants": "פתח ביתו לרווחה",
                        "he_ref": "חיבור 1",
                    }
                },
                token_df={"פתח": 500, "ביתו": 500},
                total_docs=100_000,
            )
            cit = {
                "citation_id": "c-disp",
                "seg_index": 1,
                "source_anchor": {"char_start": 0, "char_end": 8, "exact_text": "פתח ביתו"},
                "category": "bavli",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Work1 1:1",
                "source_text_available": True,
                "verification": {"status": "verified_paraphrase", "confidence": 0.9},
            }
            sc = cs_mod.score_citation(cit, "פתח ביתו לעניים", {"maamar_id": "m1"}, ctx, sqlite_conn=con)
            self.assertIn("HIGH_DISPERSION_STOCK_IDIOM", sc["action_flags"])
            self.assertLessEqual(sc["dimensions"]["relevance"], 0.55)
            self.assertFalse(cs_mod.should_auto_accept(cit, sc)[0])

            cit_glue = {
                "citation_id": "c-glue",
                "seg_index": 1,
                "source_anchor": {"char_start": 0, "char_end": 12, "exact_text": "בכמה מקומות"},
                "category": "rishonim",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Work1 1:1",
                "source_text_available": True,
                "verification": {"status": "verified_paraphrase", "confidence": 0.9},
            }
            sc_glue = cs_mod.score_citation(
                cit_glue, "וזה מבואר בכמה מקומות", {"maamar_id": "m1"}, ctx, sqlite_conn=con
            )
            self.assertIn("GENERIC_CUE_OR_GLUE_ANCHOR", sc_glue["action_flags"])
            self.assertFalse(cs_mod.should_auto_accept(cit_glue, sc_glue)[0])
        finally:
            con.close()

    def test_fix2_intra_maamar_anaphora_and_rt_shadow(self) -> None:
        prior = [
            {
                "seg_index": 1,
                "category": "midrash_aggadah",
                "sefaria_ref": "Bereshit Rabbah 91:1",
                "source_anchor": {"char_start": 10, "char_end": 30},
            }
        ]
        self.assertEqual(
            czm.resolve_intra_maamar_anaphora(2, 'במ"ר שם', prior),
            "Bereshit Rabbah",
        )
        self.assertIsNone(czm.resolve_intra_maamar_anaphora(2, "דבר אחר", prior))
        shadow = czm.expand_anchor_rt_shadow('כמים פא"פ')
        self.assertIn("פנים", shadow)

    # ------------------------------------------------------------------
    # Fix 3: angle_label_he redesign
    # ------------------------------------------------------------------
    def test_fix3_angle_label_cleanup_and_grounding(self) -> None:
        # Legacy tests must remain valid
        self.assertTrue(cg.is_clean_angle_label_he("כיוון: ע\"כ · ה'"))
        self.assertTrue(cg.is_clean_angle_label_he("כיוון 1"))
        self.assertTrue(cg.is_clean_angle_label_he("תשובה מתוך מאור הפנים"))

        # Dangling mid-clause endings rejected
        self.assertFalse(cg.is_clean_angle_label_he("אור המנורה והביא"))
        self.assertFalse(cg.is_clean_angle_label_he("סוד השבת של"))
        self.assertFalse(cg.is_clean_angle_label_he("הכרת המהות (חלק"))

        cleaned = cg.clean_complete_angle_phrase("כיוון: ענין נר חנוכה והביא")
        self.assertFalse(cleaned.startswith("כיוון:"))
        self.assertEqual(cleaned, "ענין נר חנוכה")

        self.assertTrue(cg.is_angle_label_grounded_in_maamar("סוד אור המנורה", "הנה אור המנורה מאיר בחשך"))
        self.assertFalse(cg.is_angle_label_grounded_in_maamar("רמז חנוכה והנס", "אחוזת גושן ומצרים ויוסף"))

    # ------------------------------------------------------------------
    # Fix 4: Adaptive-learning polarity/edge-particle spans & girsa
    # ------------------------------------------------------------------
    def test_fix4_adaptive_left_edge_particles_mining_and_extension(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = al.AdaptiveLearningStore.load(lp)
            # Base canonical seed contains only לא and אין
            self.assertEqual(store.get_learned_left_edge_particles(), frozenset({"לא", "אין"}))

            # Mine a new particle (`בלי`) dropped before quote_spans across >= 2 distinct maamarim
            shards = [
                {
                    "maamar_id": "m-01",
                    "segments": [{"seg_index": 1, "source_raw": "כי הוא ענין בלי שום ספק כלל"}],
                    "citations": [
                        {
                            "citation_id": "c1",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 16, "char_end": 27, "exact_text": "שום ספק כלל"},
                            "canonical_excerpt_he": "והדבר ברור בלי שום ספק כלל אצל הכל",
                            "quote_spans": [[15, 26]],
                        }
                    ],
                },
                {
                    "maamar_id": "m-02",
                    "segments": [{"seg_index": 1, "source_raw": "וזהו שנאמר ובלי גבול והגבלה"}],
                    "citations": [
                        {
                            "citation_id": "c2",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 16, "char_end": 27, "exact_text": "גבול והגבלה"},
                            "canonical_excerpt_he": "להאיר שם בלי גבול והגבלה לעולם ועד",
                            "quote_spans": [[13, 24]],
                        }
                    ],
                },
            ]
            mined = al.mine_corpus_span_edge_particles(shards, store, run_id="mine-test-1")
            self.assertGreaterEqual(mined, 2)
            self.assertIn("בלי", store.get_learned_left_edge_particles())
            store.save()

            # Verify leftward magnetic extension uses learned `בלי` (with 2-word left seg_raw check!)
            ex = "הקדמה ארוכה מאוד להבין סוד בלי שום ספק כלל להלכה ולמעשה בזה הענין הגדול"
            spans = ch.find_quoted_spans(
                ex,
                "שום ספק כלל",
                seg_raw="והנה הענין בלי שום ספק כלל",
                anchor_start=15,
                learning_path=lp,
            )
            self.assertTrue(spans)
            self.assertIn("בלי", ex[spans[0][0] : spans[0][1]])

            # Verify suppression overrides promotion cleanly
            store.record_span_alignment_feedback(
                "suppress-test-1",
                [
                    SpanEdgeFeedback(maamar_id="m-03", particle_stem="בלי", accepted=False),
                    SpanEdgeFeedback(maamar_id="m-04", particle_stem="בלי", accepted=False),
                ],
            )
            self.assertNotIn("בלי", store.get_learned_left_edge_particles())

            # Base negation seed extends proclitic `שלא` when `לא` is in anchor
            ex_neg = "משנה פרק ב מדליקין פתיחה ארוכה שלא מדליקין בשמן שרפה ביום טוב של פסח וכו"
            spans_neg = ch.find_quoted_spans(
                ex_neg,
                "ולא מדליקין בשמן שרפה",
                seg_raw="אמרו שלא מדליקין בשמן שרפה",
                anchor_start=5,
                learning_path=lp,
            )
            self.assertTrue(spans_neg)
            self.assertIn("שלא", ex_neg[spans_neg[0][0] : spans_neg[0][1]])

    def test_fix4_laminar_spans_and_girsa_sanitizer(self) -> None:
        ex = "וידבר ה אל משה לאמר דבר אל בני ישראל"
        q_out, d_out = ch.enforce_laminar_quote_and_diyuk_spans([[0, 15]], [10, 22], ex)
        self.assertIsNotNone(q_out)
        if d_out is not None:
            qs, qe = q_out[0]
            ds, de = d_out
            self.assertFalse((qs < ds < qe < de) or (ds < qs < de < qe))

        # Source-attribution cue rejected as diyuk_span
        self.assertIsNone(ch.find_diyuk_span('ברש"י כתוב כך', 'ברש"י'))

        # Girsa note sanitizer removes שבספריא and drops contradictory canonical claims
        cleaned = ccb.sanitize_and_verify_girsa_note(
            "שבספריא מופיע כתיב חסר", "ויאמר משה", "ויאמר משה", category="tanach"
        )
        self.assertNotIn("שבספריא", cleaned)
        self.assertIn("בנוסח המקרא", cleaned)

        contra = ccb.sanitize_and_verify_girsa_note('במקור כתוב "חרב ורמח"', "שלום ואמת אהבו", "שלום")
        self.assertEqual(contra, "")

        # Polarity-flip detection
        flip = ccb.detect_polarity_flip_variant("ולא תאכלו", "אלא תאכלו")
        self.assertIsNotNone(flip)

    # ------------------------------------------------------------------
    # Fix 5: Clause-scoped expounders & intra-maamar dedup
    # ------------------------------------------------------------------
    def test_fix5_expounder_dh_scoping_and_dedup(self) -> None:
        self.assertEqual(cep.extract_commentary_dh_lemma("<b>וירא אלהים</b>. פירש שראה כי טוב"), "וירא אלהים")
        base_verse = "בראשית ברא אלהים את השמים ואת הארץ והארץ היתה תהו ובהו"
        self.assertTrue(
            cep.commentary_matches_quoted_clause(
                "<b>בראשית ברא</b>. שברא הכל מאין",
                "בראשית ברא אלהים",
                ["בראשית ברא"],
                base_verse,
            )
        )
        self.assertFalse(
            cep.commentary_matches_quoted_clause(
                "<b>תהו ובהו</b>. פירוש שממה וריקנות",
                "בראשית ברא אלהים",
                ["בראשית ברא"],
                base_verse,
            )
        )
        doc: dict[str, Any] = {
            "maamar_id": "m-exp",
            "citations": [
                {
                    "citation_id": "c1",
                    "sefaria_ref": "Genesis 1:1",
                    "source_anchor": {"exact_text": "בראשית ברא"},
                    "expounding_sources": [
                        {
                            "sefaria_ref": "Rashi on Genesis 1:1",
                            "relationship_tier": "primary_expounder",
                            "one_line_note_he": "בראשית ברא",
                            "excerpt_he": "אמר רבי יצחק לא היה צריך להתחיל התורה אלא מהחודש הזה",
                        },
                        {
                            "sefaria_ref": "Ramban on Genesis 1:1",
                            "relationship_tier": "primary_expounder",
                            "one_line_note_he": "בראשית",
                            "excerpt_he": "אמר רבי יצחק לא היה צריך להתחיל התורה אלא מהחודש הזה",
                        },
                    ],
                },
                {
                    "citation_id": "c2",
                    "sefaria_ref": "Genesis 1:1",
                    "source_anchor": {"exact_text": "בראשית"},
                    "expounding_sources": [
                        {
                            "sefaria_ref": "Rashi on Genesis 1:1",
                            "relationship_tier": "primary_expounder",
                            "one_line_note_he": "בראשית",
                            "excerpt_he": "אמר רבי יצחק לא היה צריך להתחיל התורה אלא מהחודש הזה",
                        }
                    ],
                },
            ],
        }
        self.assertTrue(cep.deduplicate_maamar_expounders(doc))
        self.assertEqual(len(doc["citations"][0]["expounding_sources"]), 1)
        self.assertNotIn("expounding_sources", doc["citations"][1])

    # ------------------------------------------------------------------
    # Fix 6: avail=False score cap, core-Sefaria rescue, cited_via, scrub
    # ------------------------------------------------------------------
    def test_fix6_unavail_cap_rescue_cited_via_and_chunk_scrub(self) -> None:
        self.assertEqual(ht.strip_raw_chunk_suffix("אבני נזר אורח חיים (קטע י״ב)"), "אבני נזר אורח חיים")
        self.assertEqual(ht.strip_raw_chunk_suffix("עבודת ישראל#199"), "עבודת ישראל")

        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, category TEXT, he_text TEXT)")
            con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(he_consonants, content='')")
            con.execute(
                "INSERT INTO segments VALUES (?, ?, ?)",
                ("Bereshit Rabbah 1:1", "midrash_aggadah", "אמון פדגוג אומן התורה"),
            )
            con.execute("INSERT INTO segments_fts(rowid, he_consonants) VALUES (?, ?)", (1, "אמון פדגוג אומן התורה"))
            rescued = acs.rescue_core_sefaria_work_ref(
                "במדרש",
                "אמון פדגוג אומן התורה",
                con.cursor(),
                book_prefixes=("Bereshit Rabbah",),
            )
            self.assertEqual(rescued[0]["sefaria_ref"], "Bereshit Rabbah 1:1")

            ctx = cs_mod.CitationCorpusContext()
            cit_u = {
                "citation_id": "c-u",
                "seg_index": 1,
                "source_anchor": {"char_start": 0, "char_end": 8, "exact_text": "אבני נזר"},
                "category": "acharonim_chassidus",
                "sefaria_ref": "External:אבני נזר",
                "source_text_available": False,
                "verification": {"status": "unconfirmed_marked_circle", "confidence": 0.4},
            }
            sc_u = cs_mod.score_citation(cit_u, "כמובא באבני נזר", {"maamar_id": "m1"}, ctx, sqlite_conn=con)
            self.assertLessEqual(sc_u["dimensions"]["lexical_fidelity"], 0.45)
            self.assertLessEqual(sc_u["dimensions"]["relevance"], 0.45)
            self.assertLessEqual(sc_u["composite_score"], 0.45)
        finally:
            con.close()

        # Unattributed unavailable Tier 5+ parent must NOT wrap primary citation
        seg_unattr = "והנה דבר זה נפלא מאוד והוא על פסוק בראשית ברא אלהים"
        outer_unattr = {
            "citation_id": "out1",
            "seg_index": 1,
            "source_anchor": {"char_start": 0, "char_end": len(seg_unattr), "exact_text": seg_unattr},
            "category": "acharonim_chassidus",
            "sefaria_ref": "External:ספר מאוחר",
            "source_text_available": False,
        }
        inner_p = {
            "citation_id": "in1",
            "seg_index": 1,
            "source_anchor": {
                "char_start": seg_unattr.index("בראשית"),
                "char_end": len(seg_unattr),
                "exact_text": "בראשית ברא אלהים",
            },
            "category": "tanach",
            "sefaria_ref": "Genesis 1:1",
            "source_text_available": True,
        }
        self.assertFalse(
            ccb._are_chained_outer_inner(outer_unattr, inner_p, seg_unattr, seg_cits=[outer_unattr, inner_p])
        )

    # ------------------------------------------------------------------
    # Fix 7: Parallel DH gate, Otzaria heading, Midrash recension ban
    # ------------------------------------------------------------------
    def test_fix7_parallel_dh_otzaria_and_midrash_recension(self) -> None:
        disp = pr.resolve_otzaria_display_ref_he(
            "Otzaria:אבני נזר אורח חיים#4506",
            "אבני נזר אורח חיים",
            "אבני נזר אורח חיים (קטע ת״ה)",
            "<h1>אבני נזר אורח חיים</h1> <h2>סימן שלח חנוכה</h2> גוף התשובה",
        )
        self.assertNotIn("#", disp)
        self.assertNotIn("קטע", disp)
        self.assertIn("סימן שלח חנוכה", disp)

        used: set[str] = set()
        dh1 = pr.derive_segment_anchored_dh("שנת תרעא והנה אור הנר מאיר בתוך החשך הגדול מאוד", "", used)
        self.assertTrue(dh1)
        dh2 = pr.derive_segment_anchored_dh("שנת תרעא והנה אור הנר מאיר בתוך החשך הגדול מאוד", dh1, used)
        self.assertNotEqual(dh1, dh2)

        n_it, errs, _ = vb.validate_parallel(
            [
                {
                    "id": "m1",
                    "segments": [{"seg_index": 1, "source_raw": "אור הנר דולק בלילה"}],
                    "cands": [{"cid": "p1"}, {"cid": "p2"}, {"cid": "p3"}],
                }
            ],
            [
                {
                    "id": "m1",
                    "pars": [
                        {
                            "cid": "p1",
                            "s": 1,
                            "dh": "אור הנר",
                            "tier": "iyun",
                            "rel": "parallel",
                            "gq": "שאלה אחת טובה",
                            "fn": "ביאור ארוך ומעמיק מאוד על הסוגיא",
                        },
                        {
                            "cid": "p2",
                            "s": 1,
                            "dh": "אור הנר",
                            "tier": "iyun",
                            "rel": "parallel",
                            "gq": "שאלה שניה טובה",
                            "fn": "ביאור ארוך ומעמיק מאוד על הענין",
                        },
                        {
                            "cid": "p3",
                            "s": 1,
                            "dh": "אור הנר",
                            "tier": "iyun",
                            "rel": "parallel",
                            "gq": "שאלה שלישית טובה",
                            "fn": "ביאור ארוך ומעמיק מאוד על הדבר",
                        },
                    ],
                }
            ],
        )
        self.assertEqual(n_it, 1)
        self.assertTrue(any("Repeated dh" in e for e in errs))

        self.assertTrue(
            cm.is_quote_only_parallel(
                "אמר רבי יהושע בן לוי ברוך שחלק מחכמתו ליראיו וכל המוסיף גורע בהנהגת העולם",
                ["אמר רבי יהושע בן לוי ברוך שחלק מחכמתו ליראיו וכל המוסיף גורע"],
                target_ref="Yalkut Shimoni on Torah 10",
                target_category="midrash_aggadah",
            )
        )

    # ------------------------------------------------------------------
    # Fix 8: Hard-negative canaries, typo shadows, AuditGateSummary
    # ------------------------------------------------------------------
    def test_fix8_hard_negative_canaries_typo_shadows_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = al.AdaptiveLearningStore.load(lp)
            rec = HardNegativeCanaryRecord(
                maamar_id="m1",
                anchor_text="פתח ביתו",
                bad_sefaria_ref="Shabbat 30a",
                defect_class="rejected",
            )
            store.record_hard_negative_canary(rec, run_id="r1")
            traps = store.get_hard_negative_canaries()
            self.assertEqual(len(traps), 1)
            self.assertEqual(traps[0].bad_sefaria_ref, "Shabbat 30a")

        mixed_sampler = blind_mod.build_hard_negative_canary_sampler(
            lambda _rng, cnt: [f"rand-{i}" for i in range(cnt)],
            ["trap-1", "trap-2"],
            hard_ratio=0.5,
        )
        sampled = mixed_sampler(random.Random(42), 4)
        self.assertEqual(len(sampled), 4)
        self.assertIn("trap-1", sampled)

        self.assertIn('רשב"י', czm.generate_cue_typo_shadows('רשב"א'))
        self.assertIn("עירובין", czm.generate_cue_typo_shadows("עירוכין"))
        self.assertIn("בחנוכה", czm.generate_cue_typo_shadows("בתנוכה"))

        summary = pcrp.summarize_audit_issues([], 3)
        self.assertEqual(summary.shards_checked, 3)
        self.assertEqual(summary.p0_count, 0)

    def test_followups_strict_polarity_mining_brackets_and_same_maamar_selfref(self) -> None:
        # 1. Intra-maamar section-letter self-refs are NOT chapter-index year-work bugs
        self.assertFalse(pcrp._is_bad_year_work_display("Shem MiShmuel, Chanukah 1:9-10:1", "לעיל במאמר זה (אות א׳)"))
        self.assertTrue(pcrp._is_bad_year_work_display("Shem MiShmuel, Chanukah 1:9", "שם משמואל, חנוכה 1:9"))
        self.assertTrue(
            pcrp._is_bad_year_work_display("Shem MiShmuel, Chanukah 1:9", "שם משמואל, חנוכה (במאמר זה) 1:9")
        )

        # 2. Adaptive particle miner must NOT promote stripped STOPWORDS_HE fragments ('וא', 'נה') even at >= 2 maamarim,
        #    while promoting genuine polarity/restrictive particles ('אלא') across >= 2 maamarim.
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = al.AdaptiveLearningStore.load(lp)
            shards = [
                {
                    "maamar_id": "m-sw-1",
                    "segments": [{"seg_index": 1, "source_raw": "הוא ענין גדול מאוד"}],
                    "citations": [
                        {
                            "citation_id": "c1",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 4, "char_end": 18, "exact_text": "ענין גדול מאוד"},
                            "canonical_excerpt_he": "כי הוא ענין גדול מאוד מאוד",
                            "quote_spans": [[7, 21]],
                        }
                    ],
                },
                {
                    "maamar_id": "m-sw-2",
                    "segments": [{"seg_index": 1, "source_raw": "הוא דבר עמוק מאוד"}],
                    "citations": [
                        {
                            "citation_id": "c2",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 4, "char_end": 17, "exact_text": "דבר עמוק מאוד"},
                            "canonical_excerpt_he": "כי הוא דבר עמוק מאוד מאוד",
                            "quote_spans": [[7, 20]],
                        }
                    ],
                },
                {
                    "maamar_id": "m-sw-3",
                    "segments": [{"seg_index": 1, "source_raw": "הנה דבר נפלא הוא"}],
                    "citations": [
                        {
                            "citation_id": "c3",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 4, "char_end": 12, "exact_text": "דבר נפלא"},
                            "canonical_excerpt_he": "אך הנה דבר נפלא הוא מאוד",
                            "quote_spans": [[7, 15]],
                        }
                    ],
                },
                {
                    "maamar_id": "m-sw-4",
                    "segments": [{"seg_index": 1, "source_raw": "הנה ענין חדש כאן"}],
                    "citations": [
                        {
                            "citation_id": "c4",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 4, "char_end": 12, "exact_text": "ענין חדש"},
                            "canonical_excerpt_he": "אך הנה ענין חדש כאן מאוד",
                            "quote_spans": [[7, 15]],
                        }
                    ],
                },
                {
                    "maamar_id": "m-pos-1",
                    "segments": [{"seg_index": 1, "source_raw": "אלא מצוה גדולה היא"}],
                    "citations": [
                        {
                            "citation_id": "c5",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 4, "char_end": 18, "exact_text": "מצוה גדולה היא"},
                            "canonical_excerpt_he": "אין אלא מצוה גדולה היא כאן",
                            "quote_spans": [[8, 22]],
                        }
                    ],
                },
                {
                    "maamar_id": "m-pos-2",
                    "segments": [{"seg_index": 1, "source_raw": "ואלא ברכה שלמה היא"}],
                    "citations": [
                        {
                            "citation_id": "c6",
                            "seg_index": 1,
                            "source_text_available": True,
                            "source_anchor": {"char_start": 5, "char_end": 18, "exact_text": "ברכה שלמה היא"},
                            "canonical_excerpt_he": "אין אלא ברכה שלמה היא כאן",
                            "quote_spans": [[8, 21]],
                        }
                    ],
                },
            ]
            al.mine_corpus_span_edge_particles(shards, store, run_id="mine-sw-test")
            active = store.get_learned_left_edge_particles()
            self.assertNotIn("וא", active)
            self.assertNotIn("נה", active)
            self.assertNotIn("הוא", active)
            self.assertNotIn("הנה", active)
            self.assertIn("אלא", active)

        # 3. Bracket/paren balancer in close_citation_spans fixes all 3 unbalanced patterns & respects seg_subs
        raw_p1 = 'י"ל עפ"י דברי הש"ס סוטה (מ"ט.) רשב"א אומר'
        c_p1 = [
            {
                "citation_id": "cp1",
                "seg_index": 1,
                "sefaria_ref": "Sotah 49a",
                "canonical_excerpt_he": 'תניא רשב"א אומר',
                "source_anchor": {"char_start": 14, "char_end": 28, "exact_text": 'הש"ס סוטה (מ"ט'},
            }
        ]
        self.assertTrue(cm.close_citation_spans(raw_p1, c_p1, seg_index=1))
        self.assertEqual(c_p1[0]["source_anchor"]["exact_text"], 'סוטה (מ"ט.)')

        c_p1_sub = [
            {
                "citation_id": "cp1s",
                "seg_index": 1,
                "sefaria_ref": "Sotah 49a",
                "canonical_excerpt_he": 'תניא רשב"א אומר',
                "source_anchor": {"char_start": 14, "char_end": 28, "exact_text": 'הש"ס סוטה (מ"ט'},
            }
        ]
        seg_subs = [
            {"raw_start": 0, "raw_end": 28},
            {"raw_start": 28, "raw_end": len(raw_p1)},
        ]
        self.assertTrue(cm.close_citation_spans(raw_p1, c_p1_sub, seg_index=1, seg_subs=seg_subs))
        self.assertLessEqual(c_p1_sub[0]["source_anchor"]["char_end"], 28)

        raw_p2 = "למענכם [והובא ברש\"י נתמלא חימה] וגו'"
        c_p2 = [
            {
                "citation_id": "cp2",
                "seg_index": 1,
                "sefaria_ref": "Rashi on Deuteronomy 1:37",
                "canonical_excerpt_he": "נתמלא חימה",
                "source_anchor": {"char_start": 14, "char_end": 31, "exact_text": 'ברש"י נתמלא חימה]'},
            }
        ]
        self.assertTrue(cm.close_citation_spans(raw_p2, c_p2, seg_index=1))
        self.assertEqual(c_p2[0]["source_anchor"]["exact_text"], "נתמלא חימה")

        raw_p3 = 'בזוה"ק (ח"ג ואו,) בפסוק נפלה לא תוסיף קום'
        s3 = raw_p3.index("ואו,)")
        c_p3 = [
            {
                "citation_id": "cp3",
                "seg_index": 1,
                "sefaria_ref": "Zohar 3:17a",
                "canonical_excerpt_he": "נפלה לא תוסיף קום",
                "source_anchor": {"char_start": s3, "char_end": len(raw_p3), "exact_text": raw_p3[s3:]},
            }
        ]
        self.assertTrue(cm.close_citation_spans(raw_p3, c_p3, seg_index=1))
        self.assertEqual(c_p3[0]["source_anchor"]["exact_text"], "בפסוק נפלה לא תוסיף קום")


if __name__ == "__main__":
    unittest.main()
