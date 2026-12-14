#!/usr/bin/env python3
"""Regression tests for the unified Sefer, Topic, and Citation matching stack (`scripts/smlib/`)."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr  # noqa: E402
import semantic_embeddings as se  # noqa: E402
from smlib import citation_matcher as cm  # noqa: E402
from smlib import hebrew_norm as hn  # noqa: E402
from smlib import topic_matcher as tm  # noqa: E402
from smlib import work_matcher as wm  # noqa: E402
from smlib.hebrew_text import strip_diacritics  # noqa: E402


class TestUnifiedHebrewNorm(unittest.TestCase):
    def test_maqaf_finals_divine_and_acronyms(self) -> None:
        raw = "עַל־כֵּן אֱלֹקִים ה׳ בַּזּוֹהַר לְעוֹה״ז"
        # Display diacritic stripping preserves maqaf U+05BE
        self.assertIn("\u05be", strip_diacritics(raw))
        # Search norm turns maqaf -> spaces, unifies Divine Name, expands acronyms
        normed = hn.norm_search_text(raw, expand_abbr=True, fold_finals=True)
        self.assertEqual(normed, "על כנ אלהימ יהוה בזוהר לעולמ הזה")

    def test_piotrkow_and_gematria_roundtrip(self) -> None:
        exp = hn.expand_search_abbreviations("אפי' בחי' מהר\"ל ורמב\"ם הי'")
        self.assertIn("אפילו", exp)
        self.assertIn("בחינת", exp)
        self.assertIn("היה", exp)
        self.assertEqual(hn.int_to_hebrew_gematria(15), "ט״ו")
        self.assertEqual(hn.int_to_hebrew_gematria(16), "ט״ז")
        self.assertEqual(hn.parse_hebrew_gematria('רמ"ח'), 248)

    def test_feminine_construct_and_plene_stemming(self) -> None:
        self.assertEqual(hn.stem_hebrew_word("סעודה", fold_finals=True), hn.stem_hebrew_word("סעודת", fold_finals=True))
        self.assertEqual(hn.skeleton_vav_yod("זוהר חנוכה"), hn.skeleton_vav_yod("זהר חנכה"))


class TestUnifiedWorkMatcherAndRegistry(unittest.TestCase):
    def test_fragmented_ext_refs_resolve_cleanly(self) -> None:
        cases = {
            "Otzaria:פרי עץ חיים#1355": "pri-etz-chaim",
            "JewishBooks:אבני נזר/אורח חיים/לד#16": "avnei-nezer",
            "Otzaria:אגלי טל#11": "eglei-tal",
            "Otzaria:ספר עשרה מאמרות#291": "asarah-maamarot",
            "Wikisource:מדרש רבה על ויקהל#15": "shemot-rabbah",
            "Otzaria:חידושי הרן (מיוחס לו) על שבת#182": "chiddushei-haran",
            'JewishBooks:שו"ת הרשב"א/ד/קפז#4': "teshuvot-harashba",
            'Otzaria:חידושי אגדות למהר"ל שבת#142': "chidushei-agadot",
            "Wikisource:זוהר חלק כב (קטע מ״ג)": "zohar",
            "Otzaria:הזוהר הקדוש - זוהר חדש (קטע תנ״ז)": "zohar-chadash",
            "Otzaria:[יום ליבשה נהפכו מצולים] (קטע א׳)": "piyut-yom-leyabasha",
        }
        for raw_ref, expected_slug in cases.items():
            res = wm.resolve_external_book_meta(raw_ref)
            self.assertIsNotNone(res, f"Expected canonical resolution for {raw_ref}")
            assert res is not None
            self.assertEqual(res[1], expected_slug, f"Mismatch for {raw_ref}: {res}")

    def test_commentary_lhs_scoping_and_fragment_title_cleanup(self) -> None:
        raw = 'Dicta:אברהם יגל על הרמב"ם (קטע שפ״ה)'
        # Registered commentary resolves to its own canonical entry (`avraham-yagel`), never target `mishneh-torah`
        res = wm.resolve_external_book_meta(raw)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res[1], "avraham-yagel")
        corp, slug, bk_he, _ = hrr.resolve_book_meta(raw)
        self.assertNotEqual(slug, "mishneh-torah")
        self.assertEqual(bk_he, 'אברהם יגל על הרמב"ם')
        self.assertTrue(corp)

        # Unregistered `X על Y` commentator must NOT collapse into target work `Mishneh Torah`
        unreg = 'Dicta:פירוש אלמוני על הרמב"ם (קטע שפ״ה)'
        self.assertIsNone(wm.resolve_external_book_meta(unreg))
        _corp2, slug2, _bk2, _ = hrr.resolve_book_meta(unreg)
        self.assertNotEqual(slug2, "mishneh-torah")

    def test_sifra_detzniuta_yerushalmi_demai_and_homonyms(self) -> None:
        corp_sdt, _, _, _ = hrr.resolve_book_meta("Beur HaGra on Sifra DeTzniuta 1:1")
        self.assertEqual(corp_sdt, "zohar_kabbalah")

        _, _, bk_yer, _ = hrr.resolve_book_meta("Jerusalem Talmud Demai 1:1")
        self.assertEqual(bk_yer, "תלמוד ירושלמי דמאי")
        self.assertNotIn("ירושלמי ירושלמי", bk_yer)

        # Bach vs Rabbeinu Bahya homonym guard
        self.assertFalse(
            wm.is_work_consistent(
                'ב"ח, אורח חיים תר"ע', [], "Rabbeinu Bahya, Bereshit 1:1", "רבינו בחיי", "rishonim", "sefaria"
            )[0]
        )
        self.assertTrue(
            wm.is_work_consistent('ב"ח, אורח חיים תר"ע', [], "Bach, Orach Chayim 670", 'ב"ח', "rishonim", "otzaria")[0]
        )
        # Numeral ט"ז must not trigger ת"ז (Tikkunei Zohar)
        self.assertNotEqual(wm.canonical_work_key('שולחן ערוך אורח חיים פרק ט"ז'), "tikkunei_zohar")

    def test_rambam_hilchot_coverage_and_zohar_aliases(self) -> None:
        hk = wm.derive_hilchot_keyword_map()
        self.assertGreaterEqual(len(hk), 70)
        z_refs = wm.zohar_daf_to_parsha_refs(1, "179b")
        self.assertTrue(any("Vayeshev" in r for r in z_refs))
        self.assertIn("Bereishit Rabbah 1:1", wm.ref_aliases("Bereshit Rabbah 1:1"))
        self.assertIn("Shabbat 21b", wm.expand_anchor_refs({"Shabbat 21b:10"}))


class TestUnifiedTopicMatcher(unittest.TestCase):
    def test_anti_overmerge_order_independence_and_related_links(self) -> None:
        topics = [
            {
                "topic_id": "t1",
                "facet_id": "yosf_and_shvatim",
                "term_he": "ניסיון יוסף ואשת פוטיפר",
                "glossary_definition_he": "עמידת יוסף בניסיון אשת פוטיפר.",
                "occurrences": [
                    {"maamar_id": "m1", "seg_indices": [1], "centrality": "primary_axis", "angle_summary_he": "פוטיפר"}
                ],
            },
            {
                "topic_id": "t2",
                "facet_id": "yosf_and_shvatim",
                "term_he": "נסיון יוסף וקריעת ים סוף",
                "glossary_definition_he": "זכות ניסיון יוסף בקריעת ים סוף.",
                "occurrences": [
                    {"maamar_id": "m2", "seg_indices": [2], "centrality": "primary_axis", "angle_summary_he": "ים סוף"}
                ],
            },
            {
                "topic_id": "t3",
                "facet_id": "shabbos_and_zmanim",
                "term_he": "נר חנוכה מבחוץ ובשמאל",
                "glossary_definition_he": "מצוות נר חנוכה על פתח הבית מבחוץ ובשמאל.",
                "occurrences": [
                    {
                        "maamar_id": "m3",
                        "seg_indices": [1],
                        "centrality": "primary_axis",
                        "angle_summary_he": "פתח מבחוץ",
                    }
                ],
            },
            {
                "topic_id": "t4",
                "facet_id": "shabbos_and_zmanim",
                "term_he": "נר חנוכה בפתח מבחוץ למטה מעשרה ומשמאל",
                "glossary_definition_he": "דין הדלקת נר חנוכה למטה מעשרה ובשמאל.",
                "occurrences": [
                    {
                        "maamar_id": "m4",
                        "seg_indices": [3],
                        "centrality": "primary_axis",
                        "angle_summary_he": "למטה מעשרה",
                    }
                ],
            },
            {
                "topic_id": "t5",
                "facet_id": "avodas_hashem_and_nefesh",
                "term_he": "פגם המוח והלב ביוון",
                "glossary_definition_he": "פגם יוון בשכל וברגש.",
                "occurrences": [
                    {"maamar_id": "m5", "seg_indices": [1], "centrality": "primary_axis", "angle_summary_he": "פגם"}
                ],
            },
            {
                "topic_id": "t6",
                "facet_id": "avodas_hashem_and_nefesh",
                "term_he": "אחדות המוח והלב",
                "glossary_definition_he": "התאחדות המוחין והלב בעבודת ה'.",
                "occurrences": [
                    {"maamar_id": "m6", "seg_indices": [1], "centrality": "primary_axis", "angle_summary_he": "אחדות"}
                ],
            },
        ]
        fwd = tm.cluster_topics(topics)
        rev = tm.cluster_topics(list(reversed(topics)))
        self.assertEqual([t["term_he"] for t in fwd], [t["term_he"] for t in rev])

        terms = {t["term_he"] for t in fwd}
        # Anti-overmerge: Joseph angles and opposite מוח/לב angles stay distinct
        self.assertIn("ניסיון יוסף ואשת פוטיפר", terms)
        self.assertIn("נסיון יוסף וקריעת ים סוף", terms)
        self.assertIn("פגם המוח והלב ביוון", terms)
        self.assertIn("אחדות המוח והלב", terms)
        # Genuine overlap (נר חנוכה מבחוץ ובשמאל) merges and preserves aliases_he
        self.assertEqual(len(fwd), 5)
        surviving_ids = {t["topic_id"] for t in fwd}
        for t in fwd:
            for rid in t["related_topic_ids"]:
                self.assertIn(rid, surviving_ids)

    def test_mashal_motifs(self) -> None:
        hits = tm.match_mashal_motifs("משל לנפח ובנו הזהבי בעבודת כור הברזל")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["motif_id"], "artisan_smith")
        self.assertTrue(hits[0]["title_he"])
        self.assertTrue(hits[0]["keywords_he"])

    def test_dense_embed_merge_guard(self) -> None:
        good_a = tm.extract_topic_signature("נטילת מידת העזות מיוון לקדושה")
        good_b = tm.extract_topic_signature("קידוש מידת העזות ('וממכותיך ארפאך')")
        good_score, good_merge = tm.topic_similarity(good_a, good_b, embed_cos=0.90)
        self.assertTrue(good_merge)
        self.assertGreaterEqual(good_score, 0.40)

        false_pairs = [
            ("הקדמת שבת למילה", "תנחומי התינוק בליל שבת"),
            ("ארבעה בגדי לבן בשבת", "כתונת פסים וארבע צרות"),
            ("מעשה חיצוני לשם שמים", "קיום חלומות יוסף לשם שמים"),
        ]
        for term_a, term_b in false_pairs:
            sig_a = tm.extract_topic_signature(term_a)
            sig_b = tm.extract_topic_signature(term_b)
            score, should_merge = tm.topic_similarity(sig_a, sig_b, embed_cos=0.90)
            self.assertFalse(should_merge, f"Unexpected dense merge for {term_a!r} vs {term_b!r}")
            self.assertGreaterEqual(score, 0.40)


class TestUnifiedCitationMatcherAndDenseSearch(unittest.TestCase):
    def test_aramaic_skeleton_and_calibrated_thresholds(self) -> None:
        ov = cm.asymmetric_word_overlap('איתא בזוה"ק קודשא בריך הוא ואורייתא', "הקדוש ברוך הוא ותורה הקדושה")
        self.assertGreaterEqual(ov, 0.65)
        cfg_ein = se.config_for_profile("ein-mishpat-ai-1.7b")
        cfg_e5 = se.config_for_profile("e5-small")
        self.assertAlmostEqual(cm.calibrated_dense_min_score(cfg_ein, task="selfref"), 0.40)
        self.assertAlmostEqual(cm.calibrated_dense_min_score(cfg_e5, task="selfref"), 0.74)

    def test_numpy_only_selfref_and_multi_volume_fast_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "test.sqlite"
            con = sqlite3.connect(str(db_p))
            try:
                se.ensure_embeddings_table(con)
                se.ensure_citation_fast_tables(con)
                cfg = se.config_for_profile("ein-mishpat-ai-1.7b")
                se.write_embedding_meta(con, config=cfg, detected_dim=cfg.embed_dim)

                # Seed intra_shem_mishmuel vector with similarity 0.48 (passes calibrated 0.40, fails stale 0.65)
                v_sm = np.zeros(cfg.embed_dim, dtype=np.float32)
                v_sm[0] = 1.0
                con.execute(
                    "INSERT INTO passage_embeddings VALUES ('shem_mishmuel_corpus', 'Shem MiShmuel, Bereshit 1:1', 'intra_shem_mishmuel', 'sm_bereshit', ?)",
                    (v_sm.astype(np.float16).tobytes(),),
                )

                q_sm = np.zeros(cfg.embed_dim, dtype=np.float32)
                q_sm[0] = 0.48
                q_sm[1] = float(np.sqrt(1.0 - 0.48 * 0.48))

                # Seed multi-volume Avnei Nezer in fast 384d index
                v_an = np.zeros(384, dtype=np.float32)
                v_an[2] = 1.0
                con.execute(
                    "INSERT INTO citation_embeddings_fast VALUES ('external_segments', 'JewishBooks:אבני נזר/אורח חיים/לד#16', 0, 'אבני_נזר_אורח_חיים', ?)",
                    (v_an.astype(np.float16).tobytes(),),
                )
                con.commit()

                se._SM_EMBED_CACHE = None
                se._FAST_INDEX_CACHE = None
                with mock.patch.object(se, "encode_queries", return_value=np.array([q_sm], dtype=np.float32)):
                    sm_hits = se.search_shem_mishmuel_dense(con, "מאמר עצמי", top_k=5)
                self.assertEqual(len(sm_hits), 1)
                self.assertEqual(sm_hits[0][1], "Shem MiShmuel, Bereshit 1:1")
                self.assertAlmostEqual(sm_hits[0][0], 0.48, places=2)

                with mock.patch.object(se, "encode_queries", return_value=np.array([v_an], dtype=np.float32)):
                    an_hits = se.search_citation_fast_dense(
                        con, ["שאלת אבני נזר"], ext_work_names=["אבני נזר"], top_k=5
                    )
                self.assertEqual(len(an_hits), 1)
                self.assertIn("אבני נזר", an_hits[0][2])

                with mock.patch.object(se, "_import_ml", side_effect=ImportError("no torch")):
                    self.assertIsNone(se.encode_topics_for_matching(["אורות חנוכה"]))
            finally:
                con.close()


if __name__ == "__main__":
    unittest.main()
