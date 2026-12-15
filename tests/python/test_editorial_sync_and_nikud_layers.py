#!/usr/bin/env python3
"""Offline, -O-safe tests for P0 editorial_sync, quote_core (D1), split solver, and P2 vocalization layers."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import merge_extracted_citations as mec
import repair_nikud_and_homographs as rnh
import validate_data as vd
from smlib.editorial_sync import (
    compute_quote_core,
    solve_sub_segment_boundaries,
    sync_segment_editorial,
    verify_segment_editorial_parity,
)


class TestEditorialSyncAndQuotes(unittest.TestCase):
    def test_compute_quote_core_d1_places_quote_before_proclitic_and_trims_conjunction(self) -> None:
        raw = 'ומעין עוה"ב שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה, וכלשון שאמרו יפה שעה אחת של קורת רוח בעוה"ב, אך יו"ט הוא'
        ber_ex = "אֶלָּא צַדִּיקִים יוֹשְׁבִין וְעַטְרוֹתֵיהֶם בְּרָאשֵׁיהֶם וְנֶהֱנִים מִזִּיו הַשְּׁכִינָה"
        cs1 = raw.index("שהצדיקים")
        ce1 = raw.index(", וכלשון")
        q1 = compute_quote_core(raw, cs1, ce1, ber_ex)
        self.assertIsNotNone(q1)
        assert_q1 = q1 or (0, 0)
        # D1: opening quote goes before whole token `שהצדיקים`, never mid-word
        self.assertEqual(assert_q1[0], cs1)
        self.assertEqual(raw[assert_q1[0] : assert_q1[1]], "שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה")

        # #6: right-edge conjunction trim stops at בעוה"ב (before `, אך`)
        avot_ex = "וְיָפָה שָׁעָה אַחַת שֶׁל קוֹרַת רוּחַ בָּעוֹלָם הַבָּא"
        cs2 = raw.index("יפה שעה")
        ce2 = raw.index(", אך") + 4  # includes `, אך`
        q2 = compute_quote_core(raw, cs2, ce2, avot_ex)
        self.assertIsNotNone(q2)
        q2_s, q2_e = q2 or (0, 0)
        self.assertEqual(raw[q2_s:q2_e], 'יפה שעה אחת של קורת רוח בעוה"ב')

    def test_no_mid_word_quote_slicing_on_proclitic_anchor(self) -> None:
        raw = "אמרו בגמרא שתבעל לטפסר תחילה ואחרי כן תצא"
        # Simulate an anchor that accidentally started mid-word after ש
        mid_cs = raw.index("תבעל")
        ce = raw.index(" תחילה") + len(" תחילה")
        q = compute_quote_core(raw, mid_cs, ce, "תִּבָּעֵל לַטַּפְסָר תְּחִלָּה")
        self.assertIsNotNone(q)
        q_s, q_e = q or (0, 0)
        self.assertEqual(q_s, raw.index("שתבעל"))
        self.assertEqual(raw[q_s:q_e], "שתבעל לטפסר תחילה")

        toks = [
            {"w": idx, "cs": raw.find(w), "ce": raw.find(w) + len(w), "raw": w} for idx, w in enumerate(raw.split())
        ]
        mec_q = mec._strip_intro_for_quote(toks, mid_cs, ce, "תִּבָּעֵל לַטַּפְסָר תְּחִלָּה", raw)
        self.assertIsNotNone(mec_q)
        self.assertEqual((mec_q or (0, 0))[0], raw.index("שתבעל"))

    def test_bidirectional_split_solver_heals_introducer_split_using_step_he(self) -> None:
        raw = (
            'בשבת הוא מנוחה ורוח קר, וכלשון שאמרו יפה שעה אחת של קורת רוח בעוה"ב, '
            'אך יו"ט הוא מצות שמחה בהתלהבות ובהלל ושירה.'
        )
        intro_end = raw.index(" יפה")
        yom_tov_start = raw.index('אך יו"ט')
        subs = [
            {
                "sub_index": 1,
                "raw_start": 0,
                "raw_end": intro_end,
                "step_he": "שבת כעבודת המוח במנוחה בלא התלהבות",
            },
            {
                "sub_index": 2,
                "raw_start": intro_end + 1,
                "raw_end": len(raw),
                "step_he": "יום טוב כעבודת הלב בשמחה ובהתלהבות",
            },
        ]
        cits = [
            {
                "citation_id": "cit-avot",
                "seg_index": 3,
                "citation_mode": "direct_quote",
                "canonical_excerpt_he": "וְיָפָה שָׁעָה אַחַת שֶׁל קוֹרַת רוּחַ בָּעוֹלָם הַבָּא",
                "source_anchor": {
                    "char_start": raw.index("יפה שעה"),
                    "char_end": raw.index('בעוה"ב') + len('בעוה"ב'),
                    "exact_text": 'יפה שעה אחת של קורת רוח בעוה"ב',
                },
                "verification": {"status": "verified_exact"},
            }
        ]
        solved = solve_sub_segment_boundaries(raw, subs, cits)
        self.assertEqual(solved[1]["raw_start"], yom_tov_start)
        self.assertEqual(raw[solved[0]["raw_end"] - 1], ",")

        seg = {
            "seg_index": 3,
            "source_raw": raw,
            "rashei_tevos": [{"char_start": raw.index('בעוה"ב'), "char_end": raw.index('בעוה"ב') + 6}],
            "editorial": {
                "sub_segments": subs,
                "punct_edits": [
                    {"raw_pos": 6, "replace_len": 0, "text": "”"},
                    {"raw_pos": 15, "replace_len": 0, "text": "“"},
                ],
            },
        }
        changed = sync_segment_editorial(seg, cits)
        self.assertTrue(changed)
        # Orphaned quote pair [6..15] removed, terminal period replaced comma, parity clean
        self.assertEqual(verify_segment_editorial_parity(seg, cits), [])
        pes = seg["editorial"]["punct_edits"]
        self.assertFalse(any(pe["raw_pos"] in (6, 15) for pe in pes))
        self.assertTrue(
            any(
                pe["raw_pos"] == solved[0]["raw_end"] - 1 and pe["replace_len"] == 1 and pe["text"] == "." for pe in pes
            )
        )

    def test_sync_segment_editorial_handles_unsplit_segments_when_create_if_missing(self) -> None:
        raw = 'במדרש הן יהרוס ולא יבנה משהרס הקב"ה עצתן של שבטים עוד לא נבנית'
        seg = {"seg_index": 2, "source_raw": raw}
        cits = [
            {
                "citation_id": "cit-1",
                "seg_index": 2,
                "citation_mode": "direct_quote",
                "canonical_excerpt_he": "הֵן יַהֲרוֹס וְלֹא יִבְנֶה הָרַס הַקָּדוֹשׁ בָּרוּךְ הוּא עֲצָתָן שֶׁל שְׁבָטִים",
                "source_anchor": {
                    "char_start": raw.index("הן יהרוס"),
                    "char_end": raw.index("נבנית") + 5,
                    "exact_text": 'הן יהרוס ולא יבנה משהרס הקב"ה עצתן של שבטים עוד לא נבנית',
                },
                "verification": {"status": "verified_exact"},
            }
        ]
        self.assertTrue(sync_segment_editorial(seg, cits, create_if_missing=True))
        self.assertIn("editorial", seg)
        self.assertEqual(verify_segment_editorial_parity(seg, cits), [])


class TestVocalizationLayersP2(unittest.TestCase):
    def test_hydrate_vayigash_nakdan_cache_from_raw_chapter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            cache_dir = tdir / "cache"
            raw_dir = tdir / "raw_nakdan"
            raw_dir.mkdir(parents=True)
            (raw_dir / "nakdan_vayigash_001.json").write_text(
                json.dumps({"nikud": ['שְׁנַת תרע"א', "וַיִּגַּשׁ אֵלָיו יְהוּדָה"]}, ensure_ascii=False),
                encoding="utf-8",
            )
            doc = {
                "maamar_id": "vayigash-5671-01",
                "section_id": "vayigash",
                "segments": [{"seg_index": 1, "source_raw": "ויגש אליו יהודה", "source_nikud": "וַיִּגַּשׁ אֵלָיו יְהוּדָה"}],
            }
            cpath = rnh.hydrate_maamar_nakdan_cache(
                "vayigash-5671-01", doc, cache_dir=cache_dir, nakdan_raw_dir=raw_dir
            )
            self.assertIsNotNone(cpath)
            assert cpath is not None
            loaded = json.loads(cpath.read_text(encoding="utf-8"))
            self.assertEqual(loaded["segments"]["1"]["raw_toks"], ["ויגש", "אליו", "יהודה"])
            self.assertEqual(loaded["segments"]["1"]["opts"][0][0], "וַיִּגַּשׁ")

    def test_shingle_overlay_repeat_propagation_and_prune_revert(self) -> None:
        con = sqlite3.connect(":memory:")
        con.execute(
            "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, category TEXT, word_count INTEGER, he_text TEXT)"
        )
        con.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?)",
            ("Isaiah 65:14", "tanach", 6, "הִנֵּ֧ה עֲבָדַ֛י יָרֹ֖נּוּ מִטּ֣וּב לֵ֑ב"),
        )
        con.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?)",
            ("Job 25:2", "tanach", 4, "הַמְשֵׁ֣ל וָפַ֣חַד עִמּ֑וֹ"),
        )
        con.commit()
        cur = con.cursor()
        shingle_idx = rnh.build_tanach_shingle_index(cur)

        raw = 'אך יו"ט הוא בשמחה וירונו מטוב לב וגם המשל ופחד עמו ובישמח משה המשל ופחד'
        # Simulate Dicta wrong nikud (וַיָּרוֹנּוּ מִטּוֹב לֵב, וּפַחַד) + an active citation only on the first Job 25:2
        wrong_nk = 'אַךְ יו"ט הוּא בְּשִׂמְחָה וַיָּרוֹנּוּ מִטּוֹב לֵב וְגַם הַמְשֵׁל וָפַחַד עִמּוֹ וּבְיִשְׂמַח מֹשֶׁה הַמְשֵׁל וּפַחַד'
        doc = {
            "maamar_id": "miketz-5671-01",
            "segments": [{"seg_index": 3, "source_raw": raw, "source_nikud": wrong_nk}],
            "citations": [
                {
                    "citation_id": "cit-job",
                    "seg_index": 3,
                    "category": "tanach",
                    "sefaria_ref": "Job 25:2",
                    "canonical_excerpt_he": "הַמְשֵׁל וָפַחַד עִמּוֹ",
                    "source_anchor": {
                        "char_start": raw.index("המשל ופחד עמו"),
                        "char_end": raw.index("המשל ופחד עמו") + len("המשל ופחד עמו"),
                        "exact_text": "המשל ופחד עמו",
                    },
                    "verification": {"status": "verified_exact"},
                }
            ],
        }
        prov: dict[str, dict[str, str]] = {}
        changed = rnh.apply_post_merge_overlay_to_doc(
            doc, cur, ctx_overrides={}, shingle_index=shingle_idx, provenance_out=prov
        )
        self.assertTrue(changed)
        nk_out = doc["segments"][0]["source_nikud"]
        # #2 fixed via skeleton_vav_yod shingle matcher (plene וירונו -> וְיָרוֹנּוּ מִטּוּב לֵב)
        self.assertIn("וְיָרוֹנּוּ מִטּוּב לֵב", nk_out)
        # Second המשל ופחד עמו fixed via intra-maamar canonical repeat propagation (וּפַחַד -> וָפַחַד)
        self.assertEqual(nk_out.count("וָפַחַד"), 2)
        self.assertNotIn("וּפַחַד", nk_out)
        self.assertTrue(any(v["layer"] == "shingle_overlay" for v in prov.values()))
        self.assertTrue(any(v["layer"] == "canonical_repeat_overlay" for v in prov.values()))
        con.close()

    def test_pausal_to_contextual_prefers_contextual_dicta_opt_only_on_pure_pausal_shift(self) -> None:
        self.assertTrue(rnh._is_pausal_contextual_shift("אָרֶץ", "אֶרֶץ"))
        self.assertFalse(rnh._is_pausal_contextual_shift("וְיָרוֹנּוּ", "וַיָּרוֹנּוּ"))

        pausal_flags = rnh._pausal_positions_in_raw_source("בְּאֶרֶץ אָֽרֶץ׃")
        self.assertEqual(pausal_flags, [False, True])

    def test_trailing_meta_q_re_and_compute_quote_core_introducer_parity(self) -> None:
        self.assertIsNone(vd.TRAILING_META_Q_RE.search("אכים נזדווגו"))
        self.assertIsNotNone(vd.TRAILING_META_Q_RE.search("דבריהם וגו"))
        self.assertIsNotNone(vd.TRAILING_META_Q_RE.search('וכן עכ"ל'))

        cases = [
            (
                "ונראה דהנה בפרשת משוח מלחמה כתיב ואמר אליהם שמע ישראל אתם קריבים היום למלחמה על אויביכם",
                "בפרשת משוח מלחמה כתיב ואמר אליהם שמע ישראל אתם קריבים היום למלחמה על אויביכם",
                "וְאָמַר אֲלֵהֶם שְׁמַע יִשְׂרָאֵל אַתֶּם קְרֵבִים הַיּוֹם לַמִּלְחָמָה עַל אֹיְבֵיכֶם",
            ),
            (
                'בירושלמי הובא במת"כ ונוהגים לקרוא הלל ביום טוב',
                'בירושלמי הובא במת"כ ונוהגים לקרוא הלל ביום טוב',
                "הוּבָא בְּמַתָּנַת כְּהֻנָּה וְנוֹהֲגִים לִקְרוֹא הַלֵּל בְּיוֹם טוֹב",
            ),
            (
                "הכתוב ויהי אחר הדברים האלה שהיה נסיון גדול",
                "הכתוב ויהי אחר הדברים האלה",
                "וַיְהִי אַחַר הַדְּבָרִים הָאֵלֶּה",
            ),
            (
                "ששנינו ביבמות אין מקבלים גרים לימות המשיח",
                "ששנינו ביבמות אין מקבלים גרים לימות המשיח",
                "אֵין מְקַבְּלִים גֵּרִים לִימוֹת הַמָּשִׁיחַ",
            ),
        ]
        for raw, anchor, excerpt in cases:
            cs = raw.index(anchor)
            ce = cs + len(anchor)
            qc = compute_quote_core(raw, cs, ce, excerpt)
            self.assertIsNotNone(qc)
            assert qc is not None
            self.assertFalse(vd.has_leading_intro_quote(raw[qc[0] : min(len(raw), qc[0] + 28)].lstrip()))


if __name__ == "__main__":
    unittest.main()
