#!/usr/bin/env python3
"""Offline unit and regression tests for citation pollution purge, title guards,
Hebrew reverse ref mapping, expanded open corpora, license resolution, and classification."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import external_source_resolver as esr  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
from smlib import sefaria_client as sc  # noqa: E402
from smlib.blind import GateError, gate  # noqa: E402


class TestVerifyTitleMatchExtended(unittest.TestCase):
    def test_rejects_polluting_fallbacks(self) -> None:
        reject_cases = [
            ("Zohar 2:85a", "Zohar, Introduction", "Zohar"),
            ("Zohar 2:85a", "Zohar", "Zohar"),
            ("Chiddushei HaRan on Shabbat 22b", "Shabbat 22b", "Shabbat"),
            ("Ritva on Shabbat 21b", "Shabbat 21b", "Shabbat"),
            ("Derishah, Yoreh Deah 265", "Shulchan Arukh, Yoreh De'ah 265", "Shulchan Arukh, Yoreh De'ah"),
            ("Pesach Haggadah, Magid, Arami Oved Avi 1", "Pesachim", "Pesachim"),
            ("Avot d'Rabbi Natan 31:3", "Pirkei Avot 3:1", "Pirkei Avot"),
            ("Sha'ar HaKavanot, Sermons on Chanukah", "Sha'ar HaKavanot, Sermons on Tzitzit", "Sha'ar HaKavanot"),
            ("Sha'ar HaPesukim, Shemot", "Exodus 1:1", "Exodus"),
            ("Siddur Ashkenaz, Shabbat, Maariv, Zemirot 1", "Shabbat 119a", "Shabbat"),
        ]
        for req, ret_ref, ret_title in reject_cases:
            with self.subTest(req=req, ret_ref=ret_ref, ret_title=ret_title):
                self.assertFalse(sc.verify_title_match(req, ret_ref, ret_title))

    def test_accepts_legitimate_variants_and_liturgy(self) -> None:
        accept_cases = [
            ("Derech Chaim 1:5", "Derekh Chayyim 1:5", "Derekh Chayyim"),
            ("Eichah Rabbah 2:2", "Eikhah Rabbah 2:2", "Eikhah Rabbah"),
            ("Passover Haggadah", "Pesach Haggadah", "Pesach Haggadah"),
            ("Milchamot Hashem on Shabbat 9b", "Milchemet Hashem on Shabbat 11a", "Milchemet Hashem on Shabbat"),
            ("Ma'oz Tzur 4", "Siddur Ashkenaz, Festivals, Chanukah, Candle Lighting, Maoz Tzur 4", "Siddur Ashkenaz"),
            (
                "Siddur Ashkenaz, Weekday, Shacharit, Tachanun",
                "Siddur Sefard, Weekday Shacharit, Tachanun",
                "Siddur Sefard",
            ),
            ("Siddur Ashkenaz, Kabbalat Shabbat, Lekha Dodi", "Kabbalat Shabbat, Lekha Dodi", "Kabbalat Shabbat"),
            ("Yoreh De'ah 265", "Shulchan Arukh, Yoreh De'ah 265", "Shulchan Arukh, Yoreh De'ah"),
            ("Shemot 3:2", "Exodus 3:2", "Exodus"),
            ("Gur Aryeh on Numbers 1:1", "Gur Aryeh on Bamidbar 1:1", "Gur Aryeh on Bamidbar"),
        ]
        for req, ret_ref, ret_title in accept_cases:
            with self.subTest(req=req, ret_ref=ret_ref, ret_title=ret_title):
                self.assertTrue(sc.verify_title_match(req, ret_ref, ret_title))


class TestFetchTanachAndPollutionPurge(unittest.TestCase):
    def test_zohar_daf_to_parsha_and_whole_book_blob_guard(self) -> None:
        self.assertIn("Zohar, Noach", ftr.zohar_daf_to_parsha_refs(1, "59b"))
        self.assertIn("Zohar, Yitro", ftr.zohar_daf_to_parsha_refs(2, "85a"))
        self.assertIn("Zohar, Tazria", ftr.zohar_daf_to_parsha_refs(3, "46b"))
        self.assertIn("Zohar, Yitro", ftr.ref_aliases("Zohar 2:85a"))

        blob = {"indexTitle": "Sha'agat Aryeh", "ref": "Sha'agat Aryeh", "he": ["תשובה " * 25_000]}
        self.assertFalse(ftr.verify_fetched_ref_matches_requested("Sha'agat Aryeh 53", blob))

        normal = {"indexTitle": "Sha'agat Aryeh", "ref": "Sha'agat Aryeh 53", "he": ["אין נר חנוכה אלא בשמן"]}
        self.assertTrue(ftr.verify_fetched_ref_matches_requested("Sha'agat Aryeh 53", normal))

    def test_purge_polluted_sefaria_rows_cleans_all_tables_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cited_dir = Path(tmp) / "cited_refs"
            cited_dir.mkdir(parents=True)
            bad_cache = cited_dir / "Zohar_2_85a.json"
            bad_cache.write_text(
                json.dumps(
                    {
                        "requested_ref": "Zohar 2:85a",
                        "http_status": 200,
                        "data": {"indexTitle": "Zohar", "ref": "Zohar, Introduction", "he": ["רבי חזקיה פתח " * 100]},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            good_cache = cited_dir / "Genesis_1_1.json"
            good_cache.write_text(
                json.dumps(
                    {
                        "requested_ref": "Genesis 1:1",
                        "http_status": 200,
                        "data": {"indexTitle": "Genesis", "ref": "Genesis 1:1", "he": ["בראשית ברא אלהים"]},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            conn = sqlite3.connect(":memory:")
            ftr.ensure_db_schema(conn)
            ftr.upsert_sqlite_segments(
                conn,
                [
                    (
                        "Zohar 2:85a",
                        "רבי חזקיה פתח במאמר דזוהר הקדוש פתיחה",
                        "kabbalah",
                        "זוהר",
                        "זוהר",
                        "זוהר ב׳ פ״ה א׳",
                    ),
                    (
                        "Derishah, Yoreh Deah 265",
                        "סימן רסה מה שכתוב בטור",
                        "halakha",
                        "שולחן ערוך יורה דעה",
                        "שולחן ערוך",
                        "דרישה",
                    ),
                    ("Genesis 1:1", "בְּרֵאשִׁית בָּרָא אֱלֹהִים", "tanach", "בראשית", 'תנ"ך', "בראשית א׳:א׳"),
                ],
            )
            conn.execute(
                "INSERT INTO cocitations (anchor_ref, target_ref, category) VALUES ('Genesis 1:1', 'Zohar 2:85a', 'kabbalah')"
            )
            conn.execute(
                "CREATE TABLE external_cocitations (anchor_ref TEXT NOT NULL, ext_ref TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', PRIMARY KEY (anchor_ref, ext_ref))"
            )
            conn.execute(
                "INSERT INTO external_cocitations (anchor_ref, ext_ref, category) VALUES ('Zohar 2:85a', 'Otzaria:x#1', 'kabbalah')"
            )
            conn.commit()

            with mock.patch.object(ftr, "CITED_REFS_DIR", cited_dir):
                deleted = ftr.purge_polluted_sefaria_rows(conn)

            self.assertEqual(deleted, 2)
            self.assertFalse(bad_cache.exists())
            self.assertTrue(good_cache.exists())
            rem_seg = [r[0] for r in conn.execute("SELECT sefaria_ref FROM segments").fetchall()]
            rem_fts = [r[0] for r in conn.execute("SELECT sefaria_ref FROM segments_fts").fetchall()]
            rem_shr = [r[0] for r in conn.execute("SELECT sefaria_ref FROM seg_he_refs").fetchall()]
            rem_coc = conn.execute("SELECT COUNT(*) FROM cocitations").fetchone()[0]
            rem_ecoc = conn.execute("SELECT COUNT(*) FROM external_cocitations").fetchone()[0]
            self.assertEqual(rem_seg, ["Genesis 1:1"])
            self.assertEqual(rem_fts, ["Genesis 1:1"])
            self.assertEqual(rem_shr, ["Genesis 1:1"])
            self.assertEqual(rem_coc, 0)
            self.assertEqual(rem_ecoc, 0)
            conn.close()

    def test_gate_raises_non_assert_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(GateError):
                gate(False, "test", "forced_failure", "gate failure test", log_path=Path(tmp) / "issues.jsonl")

    def test_smnet_wrappers_pass_max_retries(self) -> None:
        class _DummyResp:
            status = 200

            def read(self) -> bytes:
                return b'{"he": ["\xd7\x90"]}'

            def getcode(self) -> int:
                return 200

            def __enter__(self) -> _DummyResp:
                return self

            def __exit__(self, *args: object) -> None:
                return None

        with mock.patch("urllib.request.urlopen", return_value=_DummyResp()):
            st, data = ftr.http_get_json("https://www.sefaria.org/api/texts/Genesis.1", retries=2, timeout=15)
        self.assertEqual((st, data), (200, {"he": ["א"]}))


class TestExternalSourceResolverUpgrades(unittest.TestCase):
    def test_gematria_and_hebrew_reverse_ref_mapping(self) -> None:
        self.assertEqual(esr.parse_hebrew_gematria('כ"א'), 21)
        self.assertEqual(esr.parse_hebrew_gematria("ל״ד"), 34)
        self.assertEqual(esr.parse_hebrew_gematria("רס״ה"), 265)
        self.assertEqual(esr.parse_hebrew_gematria('ט"ו'), 15)
        self.assertIsNone(esr.parse_hebrew_gematria(""))

        self.assertIn("Avodah Zarah 28b", esr.hebrew_display_to_sefaria_refs('תלמוד בבלי, עבודה זרה כ"ח ע"ב'))
        self.assertIn("Rashi on Exodus 17:8", esr.hebrew_display_to_sefaria_refs('רש"י על שמות י"ז:ח\''))
        self.assertIn("Vayikra Rabbah 34:8", esr.hebrew_display_to_sefaria_refs("ויקרא רבה ל״ד:ח׳"))
        z_refs = esr.hebrew_display_to_sefaria_refs("זוהר הקדוש ח״ב דף פ״ה ע״א")
        self.assertIn("Zohar 2:85a", z_refs)
        self.assertIn("Zohar, Yitro", z_refs)
        self.assertIn(
            "Mikdash Melekh, RaMaZ Commentary on Zohar", esr.hebrew_display_to_sefaria_refs('פירוש הרמ"ז על הזוהר')
        )
        self.assertIn(
            "Ezra ben Solomon on Song of Songs", esr.hebrew_display_to_sefaria_refs('פירוש הרמב"ן על שיר השירים')
        )
        self.assertIn("Mivchar HaPeninim", esr.hebrew_display_to_sefaria_refs("מאמר קדמונים (שאלת חכם חצי תשובה)"))
        self.assertIn("Ner Mitzvah", esr.hebrew_display_to_sefaria_refs('מהר"ל, נר מצוה'))

    def test_clean_wikitext_and_otzaria_quote_matching(self) -> None:
        raw = "<poem>{{שיר|שורה 1=יום ליבשה נהפכו מצולים|שורה 2=שירה חדשה שבחו גאולים}}</poem>{{תבנית ריקה}}"
        cleaned = esr.clean_wikitext(raw)
        self.assertIn("יום ליבשה נהפכו מצולים", cleaned)
        self.assertIn("שירה חדשה שבחו גאולים", cleaned)

        self.assertTrue(esr._title_matches_work("חידושי הרן (מיוחס לו) על שבת", {'חידושי הר"ן'}))
        self.assertTrue(esr._title_matches_work("חידושי הרן על שבת [מיוחס להריטבא]", {'ריטב"א'}))

    def test_is_work_consistent_guards(self) -> None:
        # Block Alter Rebbe Likkutei Torah when Arizal Likkutei Torah is cited
        ok_bad, _ = esr.is_work_consistent(
            'ליקוטי תורה להאריז"ל',
            [],
            "Likkutei Torah, Devarim 1:1",
            'ליקוטי תורה לאדמו"ר הזקן',
            "chassidus",
            "sefaria",
        )
        self.assertFalse(ok_bad)

        ok_good, _ = esr.is_work_consistent(
            'ליקוטי תורה להאריז"ל',
            [],
            'Wikisource:ספר לקוטי תורה (האר"י)',
            'ספר לקוטי תורה (האר"י)',
            "kabbalah",
            "wikisource_he",
        )
        self.assertTrue(ok_good)

        # Bare "ran" substring must not match unrelated English book title
        ok_ran_bad, _ = esr.is_work_consistent(
            'חידושי הר"ן על שבת כ"ב ע"ב', [], "Parashat Derakhim", "פרשת דרכים", "chassidus", "sefaria"
        )
        self.assertFalse(ok_ran_bad)
        ok_ran_good, _ = esr.is_work_consistent(
            'חידושי הר"ן על שבת כ"ב ע"ב', [], "Chiddushei HaRan on Shabbat 22b:1", 'חידושי הר"ן', "rishonim", "sefaria"
        )
        self.assertTrue(ok_ran_good)

        # Compound Ramban / Song of Songs resolves to Ezra ben Solomon via book_he
        ok_song, _ = esr.is_work_consistent(
            'פירוש הרמב"ן על שיר השירים',
            [],
            "Ezra ben Solomon on Song of Songs 2:7:1",
            "עזרא בן שלמה על שיר השירים",
            "tanach",
            "sefaria",
        )
        self.assertTrue(ok_song)

    def test_surrounding_context_assist_only_on_explicit_locus_short_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "test.sqlite"
            conn = sqlite3.connect(str(db_p))
            ftr.ensure_db_schema(conn)
            ftr.upsert_sqlite_segments(
                conn,
                [
                    (
                        "Vayikra Rabbah 34:8",
                        "אם פגע בך עני והיית מפרנסו מעלה אני עליך כאילו החיית נפשו והשביעו לחם תבואות",
                        "midrash",
                        "ויקרא רבה",
                        "מדרש",
                        "ויקרא רבה ל״ד:ח׳",
                    )
                ],
            )
            conn.close()

            with (
                mock.patch.object(esr, "DB_PATH", db_p),
                mock.patch.object(esr, "OVERRIDES_PATH", Path(tmp) / "none.json"),
            ):
                m = esr.LocalMultiProviderMatcher()
                try:
                    # 1-word short anchor alone fails without context
                    r_no_ctx = m.resolve("cid-1", "ויקרא רבה ל״ד:ח׳", "מפרנסו", ["Vayikra Rabbah 34:8"], "midrash")
                    self.assertFalse(r_no_ctx["resolved"])

                    # With explicit locus + surrounding context, resolves deterministically via Step 2
                    r_with_ctx = m.resolve(
                        "cid-1",
                        "ויקרא רבה ל״ד:ח׳",
                        "מפרנסו",
                        ["Vayikra Rabbah 34:8"],
                        "midrash",
                        surrounding_context_he="אם פגע בך עני והיית מפרנסו מעלה אני עליך כאילו החיית נפשו",
                    )
                    self.assertTrue(r_with_ctx["resolved"])
                    self.assertEqual(r_with_ctx["sefaria_ref"], "Vayikra Rabbah 34:8")

                    # Without explicit locus, context assist does NOT activate
                    r_no_loc = m.resolve(
                        "cid-2",
                        "מדרש ויקרא רבה",
                        "מפרנסו",
                        [],
                        "midrash",
                        surrounding_context_he="אם פגע בך עני והיית מפרנסו מעלה אני עליך כאילו החיית נפשו",
                    )
                    self.assertFalse(r_no_loc["resolved"])
                finally:
                    m.close()


class TestLicensesAndUnresolvedStore(unittest.TestCase):
    def test_new_providers_and_otzaria_upstream_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ext_dir = Path(tmp) / "ext"
            cat_dir = ext_dir / "catalogs"
            cat_dir.mkdir(parents=True)
            (cat_dir / "otzaria_catalog.json").write_text(
                json.dumps(
                    [
                        {
                            "title": "ספר מJewishBooks",
                            "path": "wikiJewishBooksToOtzaria/א.txt",
                            "owner": "Otzaria",
                            "branch": "main",
                        },
                        {
                            "title": "ספר ויקי",
                            "path": "wikisourceToOtzaria/ב.txt",
                            "owner": "Otzaria",
                            "branch": "main",
                        },
                        {
                            "title": "יום ליבשה",
                            "path": "Ben-YehudaToOtzaria/ג.txt",
                            "owner": "Otzaria",
                            "branch": "main",
                        },
                        {
                            "title": "ספר תורת אמת",
                            "path": "ToratEmetToOtzaria/ד.txt",
                            "owner": "Otzaria",
                            "branch": "main",
                        },
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.object(slr, "EXT_DIR", ext_dir),
                mock.patch.object(slr, "OTZARIA_DIR", ext_dir / "otzaria_texts"),
                mock.patch.object(slr, "DICTA_DIR", ext_dir / "dicta_texts"),
                mock.patch.object(slr, "DICTA_CATALOG_PATH", cat_dir / "missing.json"),
                mock.patch.object(slr, "SEFARIA_RAW_DIR", Path(tmp) / "missing_sef"),
            ):
                res = slr.SourceLicenseResolver()
                for ref_s, expected_ver in (
                    ("Otzaria:ספר מJewishBooks#1", "JewishBooks"),
                    ("Otzaria:ספר ויקי#1", "Hebrew Wikisource"),
                    ("Otzaria:יום ליבשה#1", "Project Ben-Yehuda"),
                    ("Otzaria:ספר תורת אמת#1", "Torat Emet"),
                ):
                    info = res.resolve("otzaria", ref_s, "")
                    self.assertIn(expected_ver, info["source_version_title"])

                for prov, prefix in (
                    ("chabadlibrary", "ChabadLibrary:אור תורה"),
                    ("daat", "Daat:ספר יוסיפון"),
                    ("benyehuda", "BenYehuda:יום ליבשה"),
                    ("opensiddur", "OpenSiddur:מעוז צור"),
                    ("tashma", "Tashma:ספר"),
                ):
                    info_p = res.resolve(prov, prefix, "https://example.org/x")
                    self.assertTrue(info_p.get("source_license"))
                    self.assertTrue(info_p.get("source_license_url", "").startswith("https://"))

    def test_classification_and_display_ref_en(self) -> None:
        r_oral = uss.classify_unavailability("אבני נזר", 'שמעתי מכ"ק אבי אדומו"ר', [], [], [])[0]
        self.assertEqual(r_oral, "oral_or_family_tradition")

        r_gen = uss.classify_unavailability("תלמוד בבלי", "דאמרי אינשי", ["תלמוד בבלי"], [], [])[0]
        self.assertEqual(r_gen, "general_unspecified_reference")

        r_loc = uss.classify_unavailability("ויקרא רבה ל״ד:ח׳", "מפרנסו", ["Vayikra Rabbah 34:8"], [], [])[0]
        self.assertEqual(r_loc, "locus_not_matched_in_available_text")

        r_hal_an = uss.classify_unavailability("אבני נזר יורה דעה", "ערלות שלא בזמנה", [], [], [])[0]
        self.assertEqual(r_hal_an, "locus_not_matched_in_available_text")

        r_abs = uss.classify_unavailability('טעמי המצות להרדב"ז', "טעם מצוה זו", [], [], [])[0]
        self.assertEqual(r_abs, "not_in_sefaria_or_open_corpora")

        _, _, _, en_out = uss.parse_work_and_locus("ויקרא רבה ל״ד:ח׳", ["ויקרא רבה ל״ד:ח׳", "External:ויקרא רבה"])
        self.assertEqual(en_out, "Vayikra Rabbah")


if __name__ == "__main__":
    unittest.main()
