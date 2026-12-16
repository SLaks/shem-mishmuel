#!/usr/bin/env python3
"""Tests for SQLite taxonomy repair and the dedicated `citation_graph.sqlite` store."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr
import repair_sqlite_taxonomy as rst
from smlib import citation_graph as cg
from smlib import chronology as chron
from smlib.io import open_sqlite


class TestTaxonomyRepair(unittest.TestCase):
    def test_non_tannaitic_works_never_inherit_mishnah_tosefta(self) -> None:
        self.assertTrue(hrr.is_canonical_mishnah_tosefta_ref("Mishnah Shabbat 1:1"))
        self.assertTrue(hrr.is_canonical_mishnah_tosefta_ref("Tosefta Berakhot 1:1"))
        self.assertTrue(hrr.is_canonical_mishnah_tosefta_ref("Pirkei Avot 1:1"))
        self.assertTrue(hrr.is_canonical_mishnah_tosefta_ref("Tamid 7:4"))
        self.assertFalse(hrr.is_canonical_mishnah_tosefta_ref("Tamid 26a:1"))
        self.assertFalse(hrr.is_canonical_mishnah_tosefta_ref("Mishnah Berurah 1:1"))
        self.assertFalse(hrr.is_canonical_mishnah_tosefta_ref("Pele Yoetz 225:1"))
        self.assertFalse(
            hrr.is_canonical_mishnah_tosefta_ref("Mashmia Yeshuah, The Fourteenth Herald (Zechariah) 1:26")
        )
        self.assertFalse(hrr.is_canonical_mishnah_tosefta_ref("Siddur Ashkenaz, Shabbat, Minchah 1"))

        # Even if stale SQL fallback says mishnah_tosefta, non-Tannaitic refs map accurately
        self.assertEqual(hrr.citation_category_for_ref("Pele Yoetz 225:1", "mishnah_tosefta"), "acharonim_chassidus")
        self.assertEqual(
            hrr.citation_category_for_ref("Mashmia Yeshuah, The Fourteenth Herald (Zechariah) 1:26", "mishnah_tosefta"),
            "rishonim",
        )
        self.assertEqual(
            hrr.citation_category_for_ref("Siddur Ashkenaz, Shabbat, Minchah 1", "mishnah_tosefta"), "rishonim"
        )
        self.assertEqual(chron.classify_witness_chronology("Cassuto on Genesis 1:1")[0], chron.TIER_MODERN_OR_SELF)
        self.assertEqual(chron.classify_witness_chronology("Siddur Ashkenaz, Shabbat, Minchah 1")[0], 2)
        import repair_sqlite_taxonomy as rst

        self.assertEqual(rst._map_raw_sql_category("Siddur Ashkenaz, Shabbat 1", "mishnah_tosefta"), "siddur")
        self.assertEqual(rst._map_raw_sql_category("Siddur Sefard, Weekday 1", "rishonim"), "siddur")

    def test_repair_sqlite_taxonomy_fixes_mislabeled_rows_and_splits_rashba_blob(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            with open_sqlite(db_p) as conn:
                conn.execute(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        sefaria_url TEXT NOT NULL,
                        book_he TEXT NOT NULL,
                        author_he TEXT NOT NULL,
                        category TEXT NOT NULL,
                        intellectual_stream TEXT NOT NULL DEFAULT '',
                        stream_label_he TEXT NOT NULL DEFAULT '',
                        he_text TEXT NOT NULL,
                        he_consonants TEXT NOT NULL DEFAULT '',
                        word_count INTEGER NOT NULL DEFAULT 10,
                        he_ref TEXT NOT NULL DEFAULT '',
                        chronology_tier INTEGER,
                        era_year INTEGER
                    )
                    """
                )
                conn.execute(
                    "CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants, shingles_4gram)"
                )
                conn.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT NOT NULL)")
                conn.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
                conn.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")
                rows = [
                    (
                        "Pele Yoetz 225:1",
                        "https://www.sefaria.org/Pele_Yoetz.225.1",
                        "פלא יועץ",
                        "פאפו",
                        "mishnah_tosefta",
                        "דוגמה",
                        12,
                        "פלא יועץ רכ״ה:א׳",
                        2,
                        400,
                    ),
                    (
                        "Mishnah Shabbat 1:1",
                        "https://www.sefaria.org/Mishnah_Shabbat.1.1",
                        "משנה שבת",
                        'חז"ל',
                        "mishnah_tosefta",
                        "יציאות השבת",
                        20,
                        "משנה שבת א׳:א׳",
                        2,
                        400,
                    ),
                    (
                        "Cassuto on Genesis 1:1",
                        "https://www.sefaria.org/Cassuto",
                        "קאסוטו",
                        "קאסוטו",
                        "mishnah_tosefta",
                        "בראשית",
                        10,
                        "קאסוטו",
                        2,
                        400,
                    ),
                ]
                for sref, surl, bhe, ahe, cat, txt, wc, href, tier, yr in rows:
                    conn.execute(
                        "INSERT INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, he_text, word_count, he_ref, chronology_tier, era_year) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (sref, surl, bhe, ahe, cat, txt, wc, href, tier, yr),
                    )
                # Mega-blob Rashba IV simulation (> 5000 words)
                long_txt = ("סימן א " + ("מילה " * 2600)) + ("סימן ב " + ("שילה " * 2600))
                conn.execute(
                    "INSERT INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, he_text, word_count, he_ref, chronology_tier, era_year) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "Teshuvot haRashba part IV",
                        "https://www.sefaria.org/Teshuvot_haRashba_part_IV",
                        'שו"ת הרשב"א',
                        'רשב"א',
                        "rishonim",
                        long_txt,
                        5204,
                        'שו"ת הרשב"א ח"ד',
                        4,
                        1310,
                    ),
                )
                conn.commit()

            res = rst.repair_sqlite_taxonomy(db_p)
            self.assertEqual(res["mishnah_tosefta_fixed"], 2)
            self.assertEqual(res["remaining_non_tannaitic_mishnah"], 0)
            self.assertGreaterEqual(res["blob_segments_added"], 2)

            with open_sqlite(db_p, readonly=True) as conn:
                pele = conn.execute(
                    "SELECT category, chronology_tier FROM segments WHERE sefaria_ref='Pele Yoetz 225:1'"
                ).fetchone()
                self.assertEqual(pele, ("acharonim_chassidus", 6))
                mish = conn.execute(
                    "SELECT category, chronology_tier FROM segments WHERE sefaria_ref='Mishnah Shabbat 1:1'"
                ).fetchone()
                self.assertEqual(mish, ("mishnah_tosefta", 2))
                cas = conn.execute(
                    "SELECT chronology_tier FROM segments WHERE sefaria_ref='Cassuto on Genesis 1:1'"
                ).fetchone()
                self.assertEqual(cas, (7,))
                chunks = conn.execute(
                    "SELECT COUNT(*) FROM segments WHERE sefaria_ref LIKE 'Teshuvot haRashba part IV, Chunk %'"
                ).fetchone()[0]
                self.assertGreaterEqual(chunks, 2)


class TestCitationGraphStore(unittest.TestCase):
    def test_gram_schmidt_prototypes_angle_clustering_and_paraphrase_bridges(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gp = Path(td) / "citation_graph.sqlite"
            with cg.open_citation_graph(gp) as conn:
                base_v = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
                # Two different expounders sharing the same base vector component but orthogonal residual angles
                ang_a1 = np.array([0.7, 0.7, 0.0, 0.0], dtype=np.float32)
                ang_a2 = np.array([0.7, 0.68, 0.14, 0.0], dtype=np.float32)
                ang_b1 = np.array([0.7, 0.0, 0.0, 0.7], dtype=np.float32)

                d_a1 = cg.gram_schmidt_delta(ang_a1, base_v)
                d_a2 = cg.gram_schmidt_delta(ang_a2, base_v)
                d_b1 = cg.gram_schmidt_delta(ang_b1, base_v)
                self.assertAlmostEqual(float(np.dot(d_a1, base_v)), 0.0, places=4)

                cg.upsert_graph_node(
                    conn,
                    ref_key="I Chronicles 17:21",
                    node_kind="canonical_source",
                    source_table="segments",
                    display_ref_he="דברי הימים א י״ז:כ״א",
                    category="tanach",
                    chronology_tier=1,
                    base_vec=base_v,
                )
                cg.upsert_graph_node(
                    conn,
                    ref_key="vayigash-5675-01#s07",
                    node_kind="shem_mishmuel",
                    source_table="shem_mishmuel_corpus",
                    display_ref_he="ויגש תרע״ה א׳",
                    category="shem_mishmuel",
                    chronology_tier=7,
                    stream="sochatchov_avnei_nezer",
                )
                cg.upsert_graph_node(
                    conn,
                    ref_key="Sefat Emet, Vayigash 1",
                    node_kind="expounder",
                    source_table="segments",
                    display_ref_he="שפת אמת, ויגש א׳",
                    category="acharonim_chassidus",
                    chronology_tier=6,
                    stream="kotzk_gur_peshischa",
                )
                cg.upsert_graph_node(
                    conn,
                    ref_key="Tiferet Shlomo, Zot Chanukah 2",
                    node_kind="expounder",
                    source_table="segments",
                    display_ref_he="תפארת שלמה, לזאת חנוכה ב׳",
                    category="acharonim_chassidus",
                    chronology_tier=6,
                    stream="classic_chassidus",
                )

                cg.upsert_graph_edge(
                    conn,
                    base_ref="I Chronicles 17:21",
                    related_ref="vayigash-5675-01#s07",
                    edge_kind="sm_expounds_primary",
                    residual_vec=d_a1,
                    delta_vec=d_a1,
                    angle_stems=["שבת", "אחדות", "גאולה"],
                )
                cg.upsert_graph_edge(
                    conn,
                    base_ref="I Chronicles 17:21",
                    related_ref="Sefat Emet, Vayigash 1",
                    edge_kind="expounds_primary",
                    residual_vec=d_a2,
                    delta_vec=d_a2,
                    angle_stems=["שבת", "אחדות", "לבבות"],
                )
                cg.upsert_graph_edge(
                    conn,
                    base_ref="I Chronicles 17:21",
                    related_ref="Tiferet Shlomo, Zot Chanukah 2",
                    edge_kind="expounds_primary",
                    residual_vec=d_b1,
                    delta_vec=d_b1,
                    angle_stems=["חנוכה", "אות", "ברית"],
                )

                # Negative feedback on Tiferet Shlomo along d_a1 should demote it for angle A WITHOUT deleting the edge!
                ok_neg = cg.record_edge_feedback(
                    conn,
                    "I Chronicles 17:21",
                    "Tiferet Shlomo, Zot Chanukah 2",
                    "expounds_primary",
                    d_a1,
                    accepted=False,
                )
                self.assertTrue(ok_neg)
                ok_pos = cg.record_edge_feedback(
                    conn,
                    "I Chronicles 17:21",
                    "Sefat Emet, Vayigash 1",
                    "expounds_primary",
                    d_a1,
                    accepted=True,
                )
                self.assertTrue(ok_pos)

                ranked_a = cg.rank_edges_for_context(
                    conn,
                    "I Chronicles 17:21",
                    d_a1,
                    {"שבת", "אחדות"},
                    {"שבת": 2.0, "אחדות": 3.0},
                )
                self.assertEqual(len(ranked_a), 2)
                self.assertEqual(ranked_a[0]["related_ref"], "Sefat Emet, Vayigash 1")
                self.assertGreater(ranked_a[0]["context_score"], ranked_a[1]["context_score"])

                # In a Chanukah context (d_b1), Tiferet Shlomo is still preserved in the graph and wins!
                ranked_b = cg.rank_edges_for_context(
                    conn,
                    "I Chronicles 17:21",
                    d_b1,
                    {"חנוכה", "ברית"},
                    {"חנוכה": 2.5, "ברית": 2.0},
                )
                self.assertEqual(ranked_b[0]["related_ref"], "Tiferet Shlomo, Zot Chanukah 2")

                clusters = cg.cluster_angles_for_base_ref(conn, "I Chronicles 17:21")
                self.assertEqual(len(clusters), 2)
                groups = cg.get_angle_groups_for_base_ref(conn, "I Chronicles 17:21")
                self.assertEqual(len(groups), 2)
                self.assertEqual(groups[0]["sm_count"], 1)
                self.assertEqual(groups[0]["ext_count"], 1)

                # Paraphrase bridge test + token masking test
                masked = cg.mask_base_quote_tokens("גוי אחד בארץ שבת ואחדות", "ומי כעמך ישראל גוי אחד בארץ")
                self.assertNotIn("אחד", masked.split())
                self.assertEqual(masked, "שבת ואחדות")

                cg.upsert_paraphrase_bridge(
                    conn,
                    phrase_text="בתחילה עלה במחשבה לברוא את העולם במדת הדין וראה שאין העולם מתקיים",
                    canonical_ref="Rashi on Genesis 1:1:1",
                    alt_refs=["Bereshit Rabbah 12:15"],
                )
                found = cg.lookup_paraphrase_bridge(
                    conn, "בתחילה עלה במחשבה לברוא העולם במדת הדין וראה שאין העולם מתקיים"
                )
                self.assertIsNotNone(found)
                if found is not None:
                    self.assertEqual(found["canonical_ref"], "Rashi on Genesis 1:1:1")
                    self.assertIn("Bereshit Rabbah 12:15", found["alt_refs"])


if __name__ == "__main__":
    unittest.main()
