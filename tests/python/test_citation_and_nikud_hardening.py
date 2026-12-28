#!/usr/bin/env python3
"""Offline unit tests for citation witness escalation, quote-introducer stripping,
Zohar/kushya-anchor repairs, expanded Layer 4 morph rules, and collocation guardrails.
"""

from __future__ import annotations

import re
import sqlite3
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import merge_extracted_citations as mec
import nikud_aligner as na
import repair_nikud_and_homographs as rnh
import validate_data as vd


def _make_toks(raw: str) -> list[dict[str, Any]]:
    return [
        {"w": idx, "cs": m.start(), "ce": m.end(), "raw": m.group(0)} for idx, m in enumerate(re.finditer(r"\S+", raw))
    ]


def _make_test_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute(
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
        )
        """
    )
    conn.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
    conn.execute("CREATE TABLE external_segments (ext_ref TEXT PRIMARY KEY, he_text TEXT)")
    conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
    return conn


def _insert_seg(
    conn: sqlite3.Connection,
    sefaria_ref: str,
    category: str,
    he_text: str,
    he_ref: str,
) -> None:
    cons = na.strip_nikud(he_text)
    url = "https://www.sefaria.org/" + sefaria_ref.replace(" ", "_").replace(":", ".")
    conn.execute(
        "INSERT INTO segments VALUES (?, ?, '', '', ?, '', '', ?, ?, ?, ?)",
        (sefaria_ref, url, category, he_text, cons, len(cons.split()), he_ref),
    )
    conn.execute("INSERT INTO segments_fts VALUES (?, ?)", (sefaria_ref, cons))


class TestQuoteIntroducerStripping(unittest.TestCase):
    def test_strips_proclitic_introducers_and_book_locators(self) -> None:
        cases = [
            (
                "הוא כענין שכתוב ואני אהי' לה חומת אש סביב שמתייראין",
                "שכתוב ואני אהי' לה חומת אש סביב",
                "וַאֲנִ֤י אֶֽהְיֶה־לָּהּ֙ נְאֻם־יְהֹוָ֔ה ח֥וֹמַת אֵ֖שׁ סָבִ֑יב",
                "ואני אהי' לה חומת אש סביב",
            ),
            (
                "בגזירתם כבמדרש בראשית וחושך זה יון שהחשיכה עיניהם של ישראל בגזירתם",
                "כבמדרש בראשית וחושך זה יון שהחשיכה עיניהם של ישראל בגזירתם",
                "וְחֹשֶׁךְ זֶה מַלְכוּת יָוָן שֶׁהֶחֱשִׁיכָה עֵינֵיהֶם שֶׁל יִשְׂרָאֵל בִּגְזֵרוֹתֵיהֶן",
                "וחושך זה יון שהחשיכה עיניהם של ישראל בגזירתם",
            ),
            (
                "דוגמת יעקב ויוסף עפימ\"ש והי' בית יעקב אש ובית יוסף להבה.",
                "עפימ\"ש והי' בית יעקב אש ובית יוסף להבה",
                "וְהָיָה֩ בֵית־יַעֲקֹ֨ב אֵ֜שׁ וּבֵ֧ית יוֹסֵ֣ף לֶהָבָ֗ה",
                "והי' בית יעקב אש ובית יוסף להבה",
            ),
            (
                "וזה ששנינו ביבמות אין מקבלים גרים מן התרמודים.",
                "ששנינו ביבמות אין מקבלים גרים מן התרמודים",
                "אֵין מְקַבְּלִים גֵּרִים מִן הַתַּרְמוֹדִים",
                "אין מקבלים גרים מן התרמודים",
            ),
            (
                "שאמרו באבות איזהו דרך ישרה שיבור לו האדם",
                "שאמרו באבות איזהו דרך ישרה שיבור לו האדם",
                "אֵיזוֹ הִיא דֶרֶךְ יְשָׁרָה שֶׁיָּבוֹר לוֹ הָאָדָם",
                "איזהו דרך ישרה שיבור לו האדם",
            ),
        ]
        for raw, anchor, src_he, expected_inner in cases:
            cs = raw.index(anchor)
            ce = cs + len(anchor)
            toks = _make_toks(raw)
            res = mec._strip_intro_for_quote(toks, cs, ce, source_text_he=src_he, raw_full=raw)
            self.assertIsNotNone(res, f"Expected quote span for {anchor!r}")
            assert_res = res or (0, 0)
            self.assertEqual(raw[assert_res[0] : assert_res[1]], expected_inner)

    def test_does_not_strip_bereishis_when_part_of_verse(self) -> None:
        raw = "כתיב בראשית ברא אלקים את השמים ואת הארץ"
        toks = _make_toks(raw)
        res = mec._strip_intro_for_quote(
            toks,
            0,
            len(raw),
            source_text_he="בְּרֵאשִׁית בָּרָא אֱלֹהִים אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ",
            raw_full=raw,
        )
        self.assertIsNotNone(res)
        q_cs, q_ce = res or (0, 0)
        self.assertEqual(raw[q_cs:q_ce], "בראשית ברא אלקים את השמים ואת הארץ")

    def test_validate_data_catches_leading_introducer_in_quote(self) -> None:
        self.assertTrue(vd.has_leading_intro_quote("שכתוב ואני אהי' לה חומת אש סביב"))
        self.assertTrue(vd.has_leading_intro_quote("כבמדרש בראשית וחושך זה יון"))
        self.assertTrue(vd.has_leading_intro_quote("עפימ\"ש והי' בית יעקב"))
        self.assertFalse(vd.has_leading_intro_quote("ואני אהי' לה חומת אש סביב"))


class TestCitationWitnessAndChainRefinements(unittest.TestCase):
    def test_repair_wrong_witness_and_backfill_tafsar(self) -> None:
        conn = _make_test_db()
        try:
            _insert_seg(
                conn,
                "Ketubot 3b:4",
                "bavli",
                "אָמַר רַבָּה, דְּאָמְרִי: בְּתוּלָה הַנִּשֵּׂאת בְּיוֹם הָרְבִיעִי תִּיבָּעֵל לַהֶגְמוֹן תְּחִלָּה.",
                "כתובות ג׳ ע״ב",
            )
            _insert_seg(
                conn,
                "Rashi on Shabbat 23a:2:1",
                "rishonim",
                "היו באותו הנס - שגזרו יוונים על כל בתולות הנשואות להיבעל לטפסר תחלה ועל יד אשה נעשה הנס:",
                'רש"י על שבת כ״ג ע״א:ב׳:א׳',
            )
            _insert_seg(
                conn,
                "Rashi on Shabbat 45:2:1",
                "rishonim",
                "היו באותו הנס - שגזרו יוונים על כל בתולות הנשואות להיבעל לטפסר תחלה ועל יד אשה נעשה הנס:",
                'רש"י על שבת מ״ה:ב׳:א׳',
            )
            # Distractor Acharonim/Ralbag must NEVER hijack Rashi on Shabbat 23a:2:1
            _insert_seg(
                conn,
                "Arukh HaShulchan, Orach Chaim 670:8",
                "mishnah_tosefta",
                "וגזירתם תבעל לטפסר תחילה ועל ידי אשה נעשה הנס",
                "ערוך השולחן, אורח חיים תר״ע:ח׳",
            )
            _insert_seg(
                conn,
                "Midrash Pinchas 3:27",
                "acharonim_chassidus",
                "וגזירתם תבעל לטפסר תחילה ועל ידי אשה נעשה הנס",
                "מדרש פנחס ג׳:כ״ז",
            )
            _insert_seg(
                conn,
                "Ohr Sameach on Mishneh Torah, Divorce 11:26:1",
                "mishnah_tosefta",
                "שתבעל לטפסר תחילה ועל ידי אשה נעשה הנס",
                "אור שמח",
            )
            cur = conn.cursor()

            raw1 = 'וג"ע מפורש וגזירתם תבעל לטפסר תחילה ושפ"ד הי\' מדתם'
            cs1 = raw1.index("וגזירתם תבעל לטפסר תחילה")
            ce1 = cs1 + len("וגזירתם תבעל לטפסר תחילה")
            doc1: dict[str, Any] = {
                "maamar_id": "chanukah-5681-04",
                "provenance": {"sefaria_ref": "Shem MiShmuel, Chanukah 66"},
                "segments": [{"seg_index": 3, "source_raw": raw1}],
                "citations": [
                    {
                        "citation_id": "cit-chanukah-5681-04-s03-06",
                        "seg_index": 3,
                        "source_anchor": {"char_start": cs1, "char_end": ce1, "exact_text": "וגזירתם תבעל לטפסר תחילה"},
                        "category": "bavli",
                        "citation_mode": "paraphrase",
                        "usage_role": "proof_text",
                        "display_ref_he": "כתובות ג׳ ע״ב",
                        "sefaria_ref": "Ketubot 3b:4",
                        "sefaria_url": "https://www.sefaria.org/Ketubot_3b.4",
                        "canonical_excerpt_he": "תִּיבָּעֵל לַהֶגְמוֹן תְּחִלָּה",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {
                            "status": "verified_girsa_variant",
                            "method": "context_free_verifier_agent",
                            "confidence": 0.9,
                            "audit_id": "aud-cit-chanukah-5681-04-s03-06",
                        },
                    }
                ],
            }
            audits: dict[str, dict[str, Any]] = {
                "aud-cit-chanukah-5681-04-s03-06": {
                    "audit_id": "aud-cit-chanukah-5681-04-s03-06",
                    "blind_inputs": {"candidate_sefaria_ref": "Ketubot 3b:4"},
                    "verdict": "accepted_with_girsa_note",
                }
            }
            changed = ccb.repair_wrong_witness_citations(doc1, cur, audits_by_id=audits, lic_resolver=None)
            self.assertTrue(changed)
            self.assertEqual(doc1["citations"][0]["sefaria_ref"], "Rashi on Shabbat 23a:2:1")
            self.assertEqual(doc1["citations"][0]["category"], "rishonim")
            self.assertIn("לטפסר", doc1["citations"][0]["canonical_excerpt_he"])
            self.assertEqual(
                audits["aud-cit-chanukah-5681-04-s03-06"]["blind_inputs"]["candidate_sefaria_ref"],
                "Rashi on Shabbat 23a:2:1",
            )

            # Backfill uncited `תבעל לטפסר תחילה`
            raw2 = "דוגמת גזירת יון תבעל לטפסר תחילה ונצחום בני יעקב"
            doc2: dict[str, Any] = {
                "maamar_id": "vayeshev-5679-01",
                "provenance": {"sefaria_ref": "Shem MiShmuel, Vayeshev 40"},
                "segments": [{"seg_index": 5, "source_raw": raw2}],
                "citations": [],
            }
            aud2: dict[str, dict[str, Any]] = {}
            mem_doc: dict[str, Any] = {
                "entries": [
                    {
                        "stems": ["תבעל", "טפסר", "תחלה"],
                        "sefaria_ref": "Rashi on Shabbat 23a:2:1",
                        "default_role": "proof_text",
                        "distinct_maamarim": 5,
                        "min_sqlite_df": 1,
                        "sample_he": "שתבעל לטפסר תחילה",
                    }
                ]
            }
            bf = ccb.backfill_known_distinctive_citations(
                doc2, cur, audits_by_id=aud2, lic_resolver=None, memory_doc=mem_doc
            )
            self.assertTrue(bf)
            self.assertEqual(len(doc2["citations"]), 1)
            self.assertEqual(doc2["citations"][0]["sefaria_ref"], "Rashi on Shabbat 23a:2:1")
            self.assertIn("aud-cit-mem-vayeshev-5679-01-s05-01", aud2)
        finally:
            conn.close()

    def test_canonicalize_zohar_and_recenter_kushya_anchor(self) -> None:
        conn = _make_test_db()
        try:
            _insert_seg(
                conn,
                "Zohar, Yitro 22:2",
                "zohar_kabbalah",
                "דְּתָנֵינָן, אוֹרַיְיתָא מֵחָכְמָה דִּלְעֵילָּא נַפְקַת.",
                "זוהר הקדוש, יתרו כ״ב:ב׳",
            )
            _insert_seg(
                conn,
                "Zohar 2:85a",
                "zohar_kabbalah",
                "סְתִימִין דְּרָזִין דְּחָכְמְתָא עִלָּאָה וְאִתְעֲבִידוּ אַרְצוֹת הַחַיִּים.",
                "זוהר הקדוש ח״ב, דף פ״ה ע״א",
            )
            br_text = (
                "אָמַר רַבִּי חוּנְיָא מָשָׁל לְאֶחָד שֶׁהָיָה מְהַלֵּךְ בַּדֶּרֶךְ וְרָאָה כַּתְּ שֶׁל כְּלָבִים "
                + ("וְנִתְיָרֵא מֵהֶם " * 25)
                + "אָמַר רַבִּי לֵוִי מָשָׁל לְנַפָּח שֶׁהָיָה פָּתוּחַ בְּאֶמְצַע פְּלַטְיָא, וּפֶתַח בְּנוֹ זֶהָבִי פָּתוּחַ כְּנֶגְדוֹ."
            )
            _insert_seg(conn, "Bereshit Rabbah 84:5", "midrash_aggadah", br_text, "בראשית רבה פ״ד:ה׳")
            cur = conn.cursor()

            doc_z: dict[str, Any] = {
                "maamar_id": "chanukah-5671-01",
                "segments": [{"seg_index": 2, "source_raw": "דאורייתא מחכמה עלאה נפקת ... דמחכמה עלאה נפקת"}],
                "citations": [
                    {
                        "citation_id": "c1",
                        "seg_index": 2,
                        "source_anchor": {"char_start": 0, "char_end": 24, "exact_text": "דאורייתא מחכמה עלאה נפקת"},
                        "category": "zohar_kabbalah",
                        "sefaria_ref": "Zohar 2:85a",
                        "sefaria_url": "https://www.sefaria.org/Zohar_2.85a",
                        "display_ref_he": "זוהר הקדוש ח״ב, דף פ״ה ע״א",
                        "canonical_excerpt_he": "סְתִימִין דְּרָזִין דְּחָכְמְתָא עִלָּאָה וְאִתְעֲבִידוּ אַרְצוֹת הַחַיִּים.",
                        "source_provider": "sefaria",
                        "verification": {"audit_id": "a1"},
                    },
                    {
                        "citation_id": "c2",
                        "seg_index": 2,
                        "source_anchor": {"char_start": 29, "char_end": 45, "exact_text": "דמחכמה עלאה נפקת"},
                        "category": "zohar_kabbalah",
                        "sefaria_ref": "Zohar, Yitro 22:2",
                        "sefaria_url": "https://www.sefaria.org/Zohar,_Yitro_22.2",
                        "display_ref_he": "זוהר הקדוש, יתרו כ״ב:ב׳",
                        "canonical_excerpt_he": "דְּתָנֵינָן, אוֹרַיְיתָא מֵחָכְמָה דִּלְעֵילָּא נַפְקַת.",
                        "source_provider": "sefaria",
                        "verification": {"audit_id": "a2"},
                    },
                ],
            }
            self.assertTrue(ccb.canonicalize_zohar_and_repeated_quotes(doc_z, cur, audits_by_id={}, lic_resolver=None))
            self.assertEqual(doc_z["citations"][0]["sefaria_ref"], "Zohar, Yitro 22:2")

            raw_br = (
                "ויש לדקדק דסתם נפח הוא חורש ברזל, ולמה המשיל את יעקב לחורש ברזל שהוא גרוע משל זהבי שהמשיל בו את יוסף"
            )
            cs = raw_br.index("נפח")
            doc_br: dict[str, Any] = {
                "maamar_id": "vayeshev-5676-01",
                "segments": [{"seg_index": 3, "source_raw": raw_br}],
                "citations": [
                    {
                        "citation_id": "c_br",
                        "seg_index": 3,
                        "source_anchor": {
                            "char_start": cs,
                            "char_end": len(raw_br),
                            "exact_text": raw_br[cs:],
                        },
                        "category": "midrash_aggadah",
                        "citation_mode": "paraphrase",
                        "sefaria_ref": "Bereshit Rabbah 84:5",
                        "canonical_excerpt_he": "אָמַר רַבִּי חוּנְיָא מָשָׁל לְאֶחָד שֶׁהָיָה מְהַלֵּךְ בַּדֶּרֶךְ וְרָאָה כַּתְּ שֶׁל כְּלָבִים",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                    }
                ],
            }
            self.assertTrue(ccb.trim_kushya_anchors_and_recenter(doc_br, cur, idf_cache={}))
            self.assertEqual(doc_br["citations"][0]["source_anchor"]["exact_text"], "נפח הוא חורש ברזל")
            self.assertIn("נַפָּח", doc_br["citations"][0]["canonical_excerpt_he"])
            self.assertIn("זֶהָבִי", doc_br["citations"][0]["canonical_excerpt_he"])
        finally:
            conn.close()


class TestNikudCollocationsAndMorphRules(unittest.TestCase):
    def _run_colloc(self, raw_words: list[str], init_choices: list[str]) -> list[str]:
        opts = [[] for _ in raw_words]
        choices = list(init_choices)
        tags = ["dicta_ktm" for _ in raw_words]
        rnh.apply_collocation_guardrails(raw_words, opts, choices, tags)
        return choices

    def test_collocation_guardrails_fix_all_systemic_traps(self) -> None:
        # 1. מקביל / להדחות / הכניעם / חיצוניות / פנימיות
        out = self._run_colloc(
            ["והוא", "מקביל", "לגוף", "שענין", 'נ"ח', "להדחות", "את", "החיצונים", "שבחכמתו", "הכניעם"],
            ["וְהוּא", "מְקַבֵּיל", "לְגוּף", "שֶׁעִנְיַן", 'נ"ח', "לְהִדָּחוֹת", "אֶת", "הַחִיצוֹנִים", "שֶׁבְּחׇכְמָתוֹ", "הֶכְנֵיעָם"],
        )
        self.assertEqual(out[1], "מַקְבִּיל")
        self.assertEqual(out[5], "לְהַדְחוֹת")
        self.assertEqual(out[9], "הִכְנִיעָם")

        # 2. Plural כחות חיצוניות vs abstract בפנימיות
        out2 = self._run_colloc(
            ["כל", "כחות", "חיצוניות", "ובפנימיות"],
            ["כׇּל", "כֹּחוֹת", "חִיצוֹנִיּוּת", "וּבַפְּנִימִיּוֹת"],
        )
        self.assertEqual(out2[2], "חִיצוֹנִיּוֹת")
        self.assertEqual(out2[3], "וּבִפְנִימִיּוּת")

        # 3. קדושי עליון, ברית המעור, שבאשר, העדר, המן, הרשימו, שכלי, ביון, מתאוה זו, שידע, שכפאן
        out3 = self._run_colloc(
            ["קדושי", "עליון", "ברית", "המעור", "שבאשר", "העדר", "הכנה"],
            ["קִדּוּשֵׁי", "עֶלְיוֹן", "בְּרִית", "הַמְעֻוָּר", "שֶׁבְּאָשֵׁר", "הָעֵדֶר", "הֲכָנָה"],
        )
        self.assertEqual(out3[0], "קְדוֹשֵׁי")
        self.assertEqual(out3[3], "הַמָּעוֹר")
        self.assertEqual(out3[4], "שֶׁבַּאֲשֶׁר")
        self.assertEqual(out3[5], "הֶעְדֵּר")

        out4 = self._run_colloc(
            [
                "גזירת",
                "המן",
                "נשאר",
                "הרשימו",
                "ענין",
                "שכלי",
                "יון",
                "הי'",
                "ביון",
                "מתאוה",
                "זו",
                "שידע",
                "וישכיל",
                "שכפאן",
                "למול",
            ],
            [
                "גְּזֵירַת",
                "הַמָּן",
                "נִשְׁאַר",
                "הִרְשִׁימוּ",
                "עִנְיַן",
                "שֶׁכְּלִי",
                "יָוָן",
                "הָיָ'",
                "בִּיוֵן",
                "מִתְאַוֶּה",
                "זוֹ",
                "שֶׁיָּדַע",
                "וְיַשְׂכִּיל",
                "שֶׁכְּפַאן",
                "לִמּוֹל",
            ],
        )
        self.assertEqual(out4[1], "הָמָן")
        self.assertEqual(out4[3], "הָרְשִׁימוּ")
        self.assertEqual(out4[5], "שִׂכְלִי")
        self.assertEqual(out4[8], "בְּיָוָן")
        self.assertEqual(out4[9], "מִתַּאֲוָה")
        self.assertEqual(out4[11], "שֶׁיֵּדַע")
        self.assertEqual(out4[13], "שֶׁכְּפָאָן")
        self.assertEqual(out4[14], "לָמוּל")

    def test_sheesav_vs_plural_sheasoo(self) -> None:
        # Must fix שֶׁעֵשָׂו when subject is Esau
        out_esav = self._run_colloc(
            ["עשו", "הי'", "שעשו", "בחר", "ברע"],
            ["עֵשָׂו", "הָיָ'", "שֶׁעָשׂוּ", "בָּחַר", "בְּרָע"],
        )
        self.assertEqual(out_esav[2], "שֶׁעֵשָׂו")

        # Must NOT touch genuine plural מה שעשו
        out_pl = self._run_colloc(
            ["עשו", "כל", "מה", "שעשו", "הי'", "ברצון"],
            ["עָשׂוּ", "כׇּל", "מַה", "שֶׁעָשׂוּ", "הָיָ'", "בְּרָצוֹן"],
        )
        self.assertEqual(out_pl[3], "שֶׁעָשׂוּ")

    def test_classify_morph_clash_new_rules(self) -> None:
        # Rule 1b: לְהִדָּחוֹת את
        r_tag, _ = rnh.classify_morph_clash(
            "להדחות",
            "לְהִדָּחוֹת",
            ["לְהִדָּחוֹת", "לְהַדְחוֹת"],
            [{"pos": "VERB", "morph": "VERB"}, {"pos": "VERB", "morph": "VERB"}],
            ["להדחות", "את", "החושך"],
            0,
            ["dicta_ktm"],
        )
        self.assertEqual(r_tag, "r1b_nifal_vs_hifil_obj")

        # Rule 10: מְקַבֵּיל vs מַקְבִּיל
        r_tag10, _ = rnh.classify_morph_clash(
            "מקביל",
            "מְקַבֵּיל",
            ["מְקַבֵּיל", "מַקְבִּיל"],
            [{"pos": "VERB,NOUN", "lex": "מְקַבֵּל"}, {"pos": "VERB", "lex": "מַקְבִּיל"}],
            ["והוא", "מקביל", "לגוף"],
            1,
            ["dicta_ktm"],
        )
        self.assertEqual(r_tag10, "r10_tsere_yod_vs_chirik_yod")

        # Rule 11: מִתְאַוֶּה זוֹ
        r_tag11, _ = rnh.classify_morph_clash(
            "מתאוה",
            "מִתְאַוֶּה",
            ["מִתְאַוֶּה", "מִתַּאֲוָה"],
            [{"pos": "VERB", "morph": "VERB"}, {"pos": "NOUN", "morph": "NOUN,PREP"}],
            ["למנוע", "מתאוה", "זו"],
            1,
            ["dicta_ktm"],
        )
        self.assertEqual(r_tag11, "r11_fem_dem_pos_clash")

        # Rule 12: שֶׁיָּדַע וְיַשְׂכִּיל
        r_tag12, _ = rnh.classify_morph_clash(
            "שידע",
            "שֶׁיָּדַע",
            ["שֶׁיָּדַע", "שֶׁיֵּדַע"],
            [{"pos": "VERB", "morph": "VERB"}, {"pos": "VERB", "morph": "VERB"}],
            ["אף", "שידע", "וישכיל"],
            1,
            ["dicta_ktm"],
        )
        self.assertEqual(r_tag12, "r12_tense_parallel_clash")

    def test_proclitic_root_alignment_in_sefaria_overlay(self) -> None:
        tok_spans = [(0, 6, "שכפאן"), (7, 11, "למול")]
        sef_toks = ["כְּפָאָן", "לִמּוֹל"]
        pairs = rnh._align_anchor_to_sefaria([0, 1], tok_spans, sef_toks, is_tanach=False)
        self.assertEqual(pairs, [(0, "כְּפָאָן"), (1, "לִמּוֹל")])
        proj = na.project_proclitic_root_nikud("שכפאן", "כְּפָאָן")
        self.assertEqual(proj, "שֶׁכְּפָאָן")


if __name__ == "__main__":
    unittest.main()
