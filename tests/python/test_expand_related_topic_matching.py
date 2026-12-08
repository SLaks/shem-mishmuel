#!/usr/bin/env python3
"""Offline regression tests for Works Registry, Chasidus parity retrieval, Audit Sharding, and Phase 1/2 upgrades."""

from __future__ import annotations

import json
import random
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

import build_beit_midrash_graph as bbmg  # noqa: E402
import parallel_retriever as pr  # noqa: E402
import sefaria_export_ingester as sei  # noqa: E402
import semantic_embeddings as se  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import temporal_selfref_resolver as tsr  # noqa: E402
from smlib import audits_store  # noqa: E402
from smlib.works_registry import clear_works_registry_cache, get_works_registry  # noqa: E402


def _make_retrieval_fixture_db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.executescript(
        """
        CREATE TABLE segments (
            sefaria_ref TEXT PRIMARY KEY,
            sefaria_url TEXT,
            book_he TEXT,
            author_he TEXT,
            category TEXT,
            intellectual_stream TEXT,
            stream_label_he TEXT,
            he_text TEXT,
            he_consonants TEXT,
            word_count INTEGER,
            he_ref TEXT
        );
        CREATE VIRTUAL TABLE segments_fts USING fts5(
            sefaria_ref, book_he, category, he_consonants, shingles_4gram
        );
        CREATE TABLE cocitations (
            anchor_ref TEXT,
            target_ref TEXT,
            category TEXT,
            PRIMARY KEY (anchor_ref, target_ref)
        );
        CREATE TABLE external_segments (
            ext_ref TEXT PRIMARY KEY,
            provider TEXT,
            source_url TEXT,
            work_he TEXT,
            author_he TEXT,
            category TEXT,
            he_text TEXT,
            he_consonants TEXT,
            word_count INTEGER,
            he_ref TEXT
        );
        CREATE TABLE external_segments_meta (
            ext_ref TEXT PRIMARY KEY,
            canonical_work_key TEXT,
            siman_header_he TEXT,
            provider_rank INTEGER,
            is_duplicate INTEGER,
            preferred_ext_ref TEXT
        );
        CREATE TABLE external_cocitations (
            anchor_ref TEXT,
            ext_ref TEXT,
            category TEXT,
            PRIMARY KEY (anchor_ref, ext_ref)
        );
        """
    )
    return con


class TestWorksRegistry(unittest.TestCase):
    def test_streams_courts_and_taxonomy_separation(self) -> None:
        clear_works_registry_cache()
        reg = get_works_registry()
        self.assertEqual(len(reg.streams), 10)
        self.assertIn("mussar_machshavah", reg.streams)
        self.assertEqual(len(reg.courts), 11)

        # Maharsha Aggadah (parshanut_aggadah), Maharsha Halachot (lomdus_halacha), vs Maharal (maharal)
        maharsha = reg.lookup_sefaria("Chiddushei Aggadot on Shabbat 21b")
        assert maharsha is not None
        self.assertEqual(maharsha.intellectual_stream, "parshanut_aggadah")

        maharsha_hal = reg.lookup_sefaria("Chiddushei Halachot on Shabbat 21b")
        assert maharsha_hal is not None
        self.assertEqual(maharsha_hal.intellectual_stream, "lomdus_halacha")

        maharal = reg.lookup_sefaria("Chidushei Agadot, Shabbat 21b")
        assert maharal is not None
        self.assertEqual(maharal.intellectual_stream, "maharal")

        derekh = reg.lookup_sefaria("Derekh Chayyim 1:1")
        assert derekh is not None
        self.assertEqual(derekh.intellectual_stream, "maharal")

        shela = reg.lookup_sefaria("Shenei Luchot HaBrit, Torah Shebikhtav, Vayeshev 1")
        assert shela is not None
        self.assertEqual(shela.intellectual_stream, "kabbalah_rishonim")

        nefesh = reg.lookup_sefaria("Nefesh HaChayim 1:1")
        assert nefesh is not None
        self.assertEqual(nefesh.intellectual_stream, "mussar_machshavah")

        torat_emet = reg.lookup_external(
            "otzaria",
            "Otzaria:תורת אמת#1",
            work_he="תורת אמת",
            repo_path="DictaToOtzaria/ערוך/ספרים/אוצריא/חסידות/ספרי חסידות נוספים/תורת אמת.txt",
        )
        assert torat_emet is not None
        self.assertEqual(torat_emet.court_id, "galicia_hungary")
        self.assertEqual(torat_emet.author_death_year, 1825)
        self.assertIsNone(reg.lookup_external("otzaria", "Otzaria:סידור תורת אמת#1", work_he="סידור תורת אמת"))

    def test_copyright_circular_and_pre1926_chronology_rules(self) -> None:
        reg = get_works_registry()
        self.assertTrue(reg.is_post_1926_or_copyrighted("Steinsaltz on Shabbat 21b"))
        self.assertTrue(reg.is_post_1926_or_copyrighted("Ohr LaYesharim on Jerusalem Talmud Taanit 4:5:23"))
        self.assertTrue(reg.is_post_1926_or_copyrighted("Sichot Avodat Levi 95:12"))
        self.assertTrue(reg.is_post_1926_or_copyrighted("Derekh HaMelekh, Torah, Vayeshev 28"))
        self.assertTrue(reg.is_circular("Neot HaDeshe, Vayeshev 1"))

        # Pre-1926 published contemporaries are public domain, though blocked for lineage_root by death_year >= maamar_year_ce
        mb = reg.lookup_sefaria("Mishnah Berurah 670:1")
        assert mb is not None
        self.assertFalse(mb.is_post_1926_or_copyrighted(cutoff_year=1926))
        self.assertEqual(mb.published_year, 1907)
        self.assertGreaterEqual(mb.author_death_year or 0, 1915)


class TestAuditsStore(unittest.TestCase):
    def test_section_routing_and_sharded_roundtrip(self) -> None:
        known = {"chanukah", "vayeshev"}
        self.assertEqual(
            audits_store.audit_section_for_record(
                {
                    "audit_id": "aud-cit-cue-chanukah-5671-02-s01-001",
                    "target_object_id": "cit-cue-chanukah-5671-02-s01-001",
                },
                known_sections=known,
            ),
            "chanukah",
        )
        self.assertEqual(
            audits_store.audit_section_for_record(
                {
                    "audit_id": "aud-cit-iv-vayeshev-5673-01-s01-01",
                    "target_object_id": "cit-iv-vayeshev-5673-01-s01-01",
                },
                known_sections=known,
            ),
            "vayeshev",
        )
        self.assertEqual(
            audits_store.audit_section_for_record(
                {
                    "audit_id": "aud-cit-vag-chanukah-5671-01-04-001",
                    "target_object_id": "cit-vag-chanukah-5671-01-04-001",
                },
                known_sections=known,
            ),
            "chanukah",
        )
        self.assertEqual(
            audits_store.audit_section_for_record(
                {
                    "audit_id": "aud-cit-canary-cue-chanukah-5671-01",
                    "target_object_id": "x",
                    "connection_class": "citation",
                },
                known_sections=known,
            ),
            "global",
        )
        self.assertEqual(
            audits_store.audit_section_for_record(
                {"audit_id": "aud-thm-001", "target_object_id": "y", "connection_class": "theme_cluster"},
                known_sections=known,
            ),
            "global",
        )
        self.assertEqual(
            audits_store.audit_section_for_record(
                {"audit_id": "aud-top-0001", "target_object_id": "z", "connection_class": "topic_locus"},
                known_sections=known,
            ),
            "global",
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aud_dir = root / "data" / "audits"
            aud_dir.mkdir(parents=True)
            legacy_p = aud_dir / "audits.json"
            sample_doc = {
                "schema_version": "1.0.0",
                "audits": [
                    {
                        "audit_id": "aud-par-chanukah-5671-01-01",
                        "target_object_id": "par-chanukah-5671-01-01",
                        "connection_class": "parallel_footnote",
                    },
                    {
                        "audit_id": "aud-par-vayeshev-5672-01-02",
                        "target_object_id": "par-vayeshev-5672-01-02",
                        "connection_class": "parallel_footnote",
                    },
                    {"audit_id": "aud-thm-001", "target_object_id": "t1", "connection_class": "theme_cluster"},
                ],
            }
            legacy_p.write_text(json.dumps(sample_doc), encoding="utf-8")
            # Falls back cleanly to monolithic file
            loaded_mono = audits_store.load_audits_doc(aud_dir, root=root)
            self.assertEqual(len(loaded_mono["audits"]), 3)

            idx = audits_store.save_sharded_audits(sample_doc, audits_dir=aud_dir, root=root, known_sections=known)
            self.assertEqual(idx["total_audits"], 3)
            self.assertEqual(idx["shards"], {"chanukah": 1, "global": 1, "vayeshev": 1})
            self.assertFalse(legacy_p.exists())
            reloaded = audits_store.load_audits_doc(aud_dir, root=root)
            self.assertEqual({a["audit_id"] for a in reloaded["audits"]}, {a["audit_id"] for a in sample_doc["audits"]})


class TestParallelRetrieverAndFraming(unittest.TestCase):
    def test_build_unit_profile_handles_dict_halacha_bridge(self) -> None:
        unit = {
            "maamar_id": "chanukah-5675-01",
            "section_id": "chanukah",
            "mavo": {
                "opening_anchor": {"sefaria_ref": "Shabbat 21b"},
                "summary_he": "בביאור מצוות נר חנוכה והארת ימי החנוכה",
                "core_yesod": {
                    "statement_he": "הארת החנוכה מאירה בנפש האדם בלילה",
                    "halacha_to_chassidus_bridge": {
                        "halachic_topic_he": "הלכות חנוכה פרק ד והדלקה מששת עד שקיעה",
                        "source_ref_he": "אורח חיים סימן תרע״ב",
                        "conceptual_translation_he": "הדלקה משתשקע החמה מורה על חיבור החושך אל האור",
                    },
                },
            },
            "segments": [
                {"seg_index": 1, "source_raw": "איתא בשבת כ״א ע״ב מאי חנוכה וגזרו על שמנים דאיהו נהורא עילאה"},
            ],
            "citations": [{"sefaria_ref": "Shabbat 21b"}],
        }
        prof = pr.build_unit_profile(unit)
        self.assertEqual(prof["opening_anchor_ref"], "Shabbat 21b")
        self.assertIn("חנוכה", prof["q_halacha"])
        self.assertTrue(len(prof["aramaic_tokens"]) >= 1)

    def test_framed_target_and_canary_symmetry(self) -> None:
        head = "פתיחת הסעיף בביאור ענין ימי החנוכה ומצוות הנר"
        locus = "וזה הענין עמוק מאד בסוד אור הגנוז לימי החנוכה " * 5
        framed = pr._format_framed_target(head, locus)
        self.assertIn(" ... ", framed)
        self.assertTrue(framed.startswith(head[:30]))

        # When locus overlaps head cleanly, no duplicate ellipsis block is added
        overlap = pr._format_framed_target(head, head + " והמשך קצר מאוד")
        self.assertNotIn(" ... ", overlap)

        groups = {
            ("chanukah", "1"): [
                {
                    "bid": "b1",
                    "unit": "chanukah-5671-01",
                    "cand_ref": "Sefat Emet, Genesis, Vayeshev 5631 1",
                    "sefer_he": "שפת אמת",
                    "src_txt": "מקור",
                    "tgt_txt": "יעד",
                }
            ]
        }
        meta = {("chanukah", "1"): ({"maamar_id": "chanukah-5671-01", "section_id": "chanukah"}, 1)}
        ikey: dict = {}
        con = _make_retrieval_fixture_db()
        con.execute(
            "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "Noam Elimelech, Bereishit, Bereishit 5:1",
                "https://www.sefaria.org/Noam_Elimelech",
                "נועם אלימלך",
                "רבי אלימלך מליז׳נסק",
                "acharonim_chassidus",
                "classic_chassidus",
                "חסידות קלאסית",
                "ראש הפרשה בביאור מעשה בראשית.",
                "ראש הפרשה בביאור מעשה בראשית",
                6,
                "נועם אלימלך א",
            ),
        )
        decoy_body = "מסיח שלילי שאינו עוסק בהדלקת נרות כלל אלא בעניני שופרות וראש השנה " * 4
        con.execute(
            "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "Noam Elimelech, Bereishit, Bereishit 5:5",
                "https://www.sefaria.org/Noam_Elimelech",
                "נועם אלימלך",
                "רבי אלימלך מליז׳נסק",
                "acharonim_chassidus",
                "classic_chassidus",
                "חסידות קלאסית",
                decoy_body,
                decoy_body,
                40,
                "נועם אלימלך ה",
            ),
        )
        with mock.patch.object(
            pr,
            "_load_decoy_pool",
            return_value=[("Noam Elimelech, Bereishit, Bereishit 5:5", "classic_chassidus", decoy_body)],
        ):
            added = pr._inject_grouped_canaries(
                groups,
                meta,
                ikey,
                n_canary=1,
                id_prefix="pb-test",
                stage=2,
                rng=random.Random(7),
                con=con,
            )
        con.close()
        self.assertEqual(added, 1)
        canary_item = groups[("chanukah", "1")][-1]
        self.assertIn(" ... ", canary_item["tgt_txt"])
        self.assertIn("ראש הפרשה", canary_item["tgt_txt"])

    def test_cross_register_exemption_and_post1926_exclusion_in_prefilter(self) -> None:
        con = _make_retrieval_fixture_db()
        # 1. Zohar (Aramaic register) candidate with 0 Hebrew stem overlap, rescued by cross_register_dense_min
        zohar_txt = " ".join(["תא חזי רזא דנהורא עילאה בוצינא דקרדינותא פתח רבי שמעון"] * 4)
        con.execute(
            "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "Zohar, Vayeshev 1:1",
                "https://www.sefaria.org/Zohar",
                "ספר הזהר",
                "רשב״י",
                "zohar_kabbalah",
                "kabbalah_rishonim",
                "קבלה וראשונים",
                zohar_txt,
                zohar_txt,
                28,
                "זוהר וישב א׳",
            ),
        )
        # 2. Disallowed modern work (Ohr LaYesharim)
        modern_txt = " ".join(["הערה בדברי חנוכה והאור הגנוז בנפש האדם בזמן הגלות"] * 4)
        con.execute(
            "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "Ohr LaYesharim on Jerusalem Talmud Taanit 4:5:23",
                "https://www.sefaria.org/Ohr_LaYesharim",
                "אור לישרים",
                "רבי יצחק הוטנר",
                "acharonim_chassidus",
                "classic_chassidus",
                "חסידות",
                modern_txt,
                modern_txt,
                28,
                "אור לישרים",
            ),
        )
        unit = {
            "maamar_id": "vayeshev-5675-01",
            "section_id": "vayeshev",
            "segments": [{"seg_index": 1, "source_raw": "בימי חנוכה מתגלה סוד הגבורה והחסד"}],
        }
        prof = pr.build_unit_profile(unit)
        pool = {
            ("segments", "Zohar, Vayeshev 1:1"): {
                "score": 8.0,
                "channels": {"cocitation", "dense_e5"},
                "dense_cos": 0.46,
                "shared_anchors": ["Genesis 37:1"],
                "max_anchor_iaf": 4.2,
                "explicit_author_self_ref": False,
                "self_ref_cue_he": "",
            },
            ("segments", "Ohr LaYesharim on Jerusalem Talmud Taanit 4:5:23"): {
                "score": 25.0,
                "channels": {"cocitation"},
                "dense_cos": 0.50,
                "shared_anchors": ["Genesis 37:1"],
                "max_anchor_iaf": 10.0,
                "explicit_author_self_ref": False,
                "self_ref_cue_he": "",
            },
        }
        enriched, kept, dropped = pr._apply_prefilter_and_enrich(
            con,
            unit,
            prof,
            pool,
            {"חנוכ": 2.5},
            {},
            slr.SourceLicenseResolver(),
            True,
            True,
            True,
            set(),
            pr.RetrievalConfig(),
        )
        con.close()
        refs = [e["sefaria_ref"] for e in enriched]
        self.assertEqual(refs, ["Zohar, Vayeshev 1:1"])
        self.assertEqual(kept, 1)
        self.assertGreaterEqual(dropped, 1)


class TestBeitAbbaAndGraph(unittest.TestCase):
    def test_beit_abba_echo_clustering(self) -> None:
        self.assertIsNotNone(tsr.BEIT_ABBA_CUE_RE.search('כמו ששמעתי מאבי אדמו"ר זצלה"ה'))
        with tempfile.TemporaryDirectory() as tmp:
            tmp_db = Path(tmp) / "test.sqlite"
            con = sqlite3.connect(str(tmp_db))
            con.executescript(
                """
                CREATE TABLE shem_mishmuel_corpus (
                    unit_ref TEXT PRIMARY KEY,
                    section_id TEXT,
                    section_title_he TEXT,
                    volume_id TEXT,
                    chapter INTEGER,
                    start_seg INTEGER,
                    end_seg INTEGER,
                    year_he TEXT,
                    year_num INTEGER,
                    occasion_he TEXT,
                    sefaria_url TEXT,
                    he_text TEXT,
                    he_consonants TEXT,
                    word_count INTEGER,
                    he_ref TEXT
                );
                """
            )
            teaching = "שאור החנוכה מאיר לתוך חשכת הלב ומברר את הניצוצות הקדושים שבגלות מצרים ובמלכות יון"
            con.execute(
                "INSERT INTO shem_mishmuel_corpus VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "Shem MiShmuel, Vayeshev 1:1",
                    "vayeshev",
                    "וישב",
                    "bereshit",
                    1,
                    1,
                    1,
                    "תרע״א",
                    5671,
                    "וישב",
                    "https://www.sefaria.org/Shem_MiShmuel,_Vayeshev.1",
                    f'ויען כפי ששמעתי מאבי אדמו"ר זצלה"ה {teaching}',
                    f"ויען כפי ששמעתי מאבי אדמור זצלה {teaching}",
                    20,
                    "שם משמואל וישב תרע״א",
                ),
            )
            con.execute(
                "INSERT INTO shem_mishmuel_corpus VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "Shem MiShmuel, Chanukah 4:2",
                    "chanukah",
                    "חנוכה",
                    "chanukah",
                    4,
                    2,
                    2,
                    "תרע״ד",
                    5674,
                    "חנוכה",
                    "https://www.sefaria.org/Shem_MiShmuel,_Chanukah.4",
                    f'והנה אאמו"ר זצלה"ה אמר בענין זה {teaching}',
                    f"והנה אאמור זצלה אמר בענין זה {teaching}",
                    20,
                    "שם משמואל חנוכה תרע״ד",
                ),
            )
            clusters = tsr.cluster_beit_abba_echoes(con)
            con.commit()
            self.assertGreaterEqual(len(clusters), 1)
            members = con.execute("SELECT unit_ref FROM beit_abba_echo_members").fetchall()
            self.assertEqual(len({m[0] for m in members}), 2)
            con.close()
            built_rows = bbmg._build_beit_abba_echoes({}, tmp_db)
            self.assertGreaterEqual(len(built_rows), 1)


class TestEmbeddingsAndExportIngester(unittest.TestCase):
    def test_model_profiles_and_db_auto_detection(self) -> None:
        self.assertIn("ein-mishpat-ai-1.7b", se.MODEL_PROFILES)
        self.assertIn("ein-mishpat-ai-0.6b", se.MODEL_PROFILES)
        self.assertIn("e5-small", se.MODEL_PROFILES)
        cfg_17b = se.config_for_profile("ein-mishpat-ai-1.7b")
        self.assertEqual(cfg_17b.embed_dim, 2048)
        self.assertFalse(cfg_17b.use_e5_prefix)
        cfg_ein = se.config_for_profile("ein-mishpat-ai-0.6b")
        self.assertEqual(cfg_ein.embed_dim, 1024)
        self.assertFalse(cfg_ein.use_e5_prefix)

        # Detect from meta table
        con = sqlite3.connect(":memory:")
        se.ensure_embeddings_table(con)
        se.write_embedding_meta(con, config=cfg_ein)
        det = se.get_db_embedding_config(con)
        self.assertEqual(det.model_name, cfg_ein.model_name)
        self.assertEqual(det.embed_dim, 1024)
        con.close()

        # Legacy DB without embedding_meta containing 384d float16 vectors -> e5-small
        con2 = sqlite3.connect(":memory:")
        con2.execute(
            "CREATE TABLE passage_embeddings (source_table TEXT, ref_key TEXT, stream TEXT, work_key TEXT, vec BLOB, PRIMARY KEY(source_table, ref_key))"
        )
        vec_384 = np.zeros(384, dtype=np.float16).tobytes()
        con2.execute("INSERT INTO passage_embeddings VALUES ('segments', 'x:1', 'maharal', 'wk', ?)", (vec_384,))
        det2 = se.get_db_embedding_config(con2)
        self.assertEqual(det2.embed_dim, 384)
        self.assertTrue(det2.use_e5_prefix)
        con2.close()

    def test_patot_context_and_export_flattening(self) -> None:
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
        con.execute("INSERT INTO segments VALUES ('Sefat Emet, Chanukah 1:1', 'זהו פתיחת המאמר בענין חנוכה')")
        con.execute("INSERT INTO segments VALUES ('Sefat Emet, Chanukah 1:2', 'פתגמא המשך קצר בתוך המאמר')")
        grouped = se._group_section_bounded_passages(
            con, "Sefat Emet, Chanukah 1:1", "זהו פתיחת המאמר בענין חנוכה", max_chars=800, min_self_words=40
        )
        con.close()
        self.assertIn("פתיחת המאמר", grouped)
        self.assertIn("פתגמא המשך", grouped)

        flat = sei.flatten_merged_text(
            {
                "default": ["זהו קטע ראשון ארוך ומפורט בענין אור החנוכה וימי הפלא"],
                "Introduction": ["זו הקדמה לספר הקדוש המבארת את שורש הענין והעבודה בהרחבה"],
            },
            "Kedushat Levi",
            "קדושת לוי",
        )
        self.assertEqual(len(flat), 2)
        self.assertTrue(all(href and "קדושת לוי" in href for _r, href, _t in flat))
        self.assertTrue(
            sei._is_excluded_export_work(
                "json/Chasidut/Pachad Yitzchak/Hebrew/merged.json", "Pachad Yitzchak, Chanukah"
            )
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
