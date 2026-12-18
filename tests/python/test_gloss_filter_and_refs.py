#!/usr/bin/env python3
"""
Unit tests for surgical term gloss guardrails (`gloss_filter.py`) and
zero-token Hebrew reference resolution (`hebrew_ref_resolver.py`).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import gloss_filter as gf
import hebrew_ref_resolver as hrr
import rashei_tevos_resolver as rtr


class TestGlossFilter(unittest.TestCase):
    def test_rt_mirror_partial_overlap_and_echo_rejections(self) -> None:
        raw = 'כך אמר עכתדה"ק ושם כוחות הסט"א שולטים'
        rts = rtr.extract_rashei_tevos(raw, contextual_overrides={})

        # Pure RT mirror + explicit RT label
        gs1 = raw.index('עכתדה"ק')
        r1 = gf.check_gloss_quality(raw, gs1, gs1 + len('עכתדה"ק'), 'עכתדה"ק', "ראשי תיבות עד כאן תורף דבריו", rts)
        self.assertIn("pure_rt_mirror", r1)
        self.assertIn("explicit_rt_label", r1)

        # Partial RT overlap: glossing "סט\"א" when RT span is "הסט\"א"
        gs2 = raw.index('סט"א')
        r2 = gf.check_gloss_quality(raw, gs2, gs2 + len('סט"א'), 'סט"א', "הצד החיצוני והרע", rts)
        self.assertIn("partial_rt_overlap", r2)

        # RT expansion echo + gershayim RT on edge
        raw3 = 'שלחו להו כ"ש אנן דישראל בהדן'
        rts3 = rtr.extract_rashei_tevos(raw3, contextual_overrides={})
        ph3 = 'כ"ש אנן דישראל בהדן'
        gs3 = raw3.index(ph3)
        r3 = gf.check_gloss_quality(raw3, gs3, gs3 + len(ph3), ph3, "כל שכן אנו שישראל עמנו", rts3)
        self.assertTrue(any(x.startswith("rt_expansion_echo") for x in r3))
        self.assertTrue(any(x.startswith("gershayim_rt_on_edge") for x in r3))

    def test_legitimate_glosses_including_non_rt_notarikon(self) -> None:
        raw = "ראשי תיבות חמור שור כלב הם"
        rts = rtr.extract_rashei_tevos(raw, contextual_overrides={})
        ph = "חמור שור כלב"
        gs = raw.index(ph)
        # Contains "ראשי תיבות" in gloss_he, but phrase has NO quotes and NO overlapping RT!
        res = gf.check_gloss_quality(raw, gs, gs + len(ph), ph, "ראשי תיבות של המילה חושך הרומזים לקליפות", rts)
        self.assertEqual(res, [])

    def test_resolve_and_filter_glosses_cap_minlen_overlap_and_dedup(self) -> None:
        raw = "ירחין דעשו שמזיקים ולכן אנן דישראל בהדן וגבולי אלכסון ומהיכי תיתי ועוד מונח חמישי"
        rts = rtr.extract_rashei_tevos(raw, contextual_overrides={})
        seen: set[str] = set()
        gl_in = [
            ["ירחין דעשו", "חודשי החורף המיוחסים לעשו"],
            ["אנן דישראל בהדן", "אנו שישראל עמנו"],
            ["גבולי אלכסון", "אב"],  # too short (< 3 chars), silently ignored
            ["גבולי אלכסון", "שנים עשר קצוות המרחב"],
            ["מהיכי תיתי", "ארמית: מניין יעלה על הדעת"],
            ["מונח חמישי", "לא ייכלל כי יש מגבלת ארבעה פריטים"],  # dropped by [:4] slice
        ]
        kept, dropped = gf.resolve_and_filter_glosses(raw, gl_in, rts, seen_keys=seen)
        self.assertEqual(len(kept), 3)
        self.assertEqual(dropped, [])
        self.assertEqual([k["phrase_he"] for k in kept], ["ירחין דעשו", "אנן דישראל בהדן", "גבולי אלכסון"])

        # Second segment with proclitic-prefixed duplicate "מירחין דעשו"
        raw2 = "חודש טבת מירחין דעשו הוא"
        kept2, dropped2 = gf.resolve_and_filter_glosses(raw2, [["מירחין דעשו", "חודשי החורף"]], [], seen_keys=seen)
        self.assertEqual(kept2, [])
        self.assertEqual(len(dropped2), 1)
        self.assertIn("duplicate_in_maamar", dropped2[0]["reasons"])


class TestHebrewRefResolver(unittest.TestCase):
    def test_int_to_hebrew_gematria_edge_cases(self) -> None:
        self.assertEqual(hrr.int_to_hebrew_gematria(0), "0")
        self.assertEqual(hrr.int_to_hebrew_gematria(-5), "-5")
        self.assertEqual(hrr.int_to_hebrew_gematria(1), "א׳")
        self.assertEqual(hrr.int_to_hebrew_gematria(15), "ט״ו")
        self.assertEqual(hrr.int_to_hebrew_gematria(16), "ט״ז")
        self.assertEqual(hrr.int_to_hebrew_gematria(115), "קט״ו")
        self.assertEqual(hrr.int_to_hebrew_gematria(400), "ת׳")
        self.assertEqual(hrr.int_to_hebrew_gematria(786), "תשפ״ו")

    def test_format_sec_nums_he_ranges_and_dapim(self) -> None:
        self.assertEqual(hrr.format_sec_nums_he(""), "")
        self.assertEqual(hrr.format_sec_nums_he("9:2"), "ט׳:ב׳")
        self.assertEqual(hrr.format_sec_nums_he("1:20-2:28"), "א׳:כ׳–ב׳:כ״ח")
        self.assertEqual(hrr.format_sec_nums_he("21b"), "כ״א ע״ב")
        self.assertEqual(hrr.format_sec_nums_he("22a:4"), "כ״ב ע״א:ד׳")

    def test_is_non_classical_ref_and_external_bypass(self) -> None:
        self.assertFalse(hrr.is_non_classical_ref(""))
        self.assertFalse(hrr.is_non_classical_ref("External:אבני נזר"))
        self.assertTrue(hrr.is_non_classical_ref("Sermons unto My People 1"))
        self.assertTrue(hrr.is_non_classical_ref("Ein Yaakov (Glick Edition) 1"))

    def test_validate_display_ref_completeness_guards(self) -> None:
        self.assertIsNotNone(hrr.validate_display_ref_completeness("Genesis 1:1", ""))
        self.assertIsNotNone(hrr.validate_display_ref_completeness("Genesis 1:1", "Genesis א:א"))
        self.assertIsNotNone(hrr.validate_display_ref_completeness("Genesis 1:1", "בראשית  א׳:א׳"))
        self.assertIsNotNone(hrr.validate_display_ref_completeness("Bereshit Rabbah 1:1", "בראשית א׳:א׳"))
        self.assertIsNotNone(
            hrr.validate_display_ref_completeness("Mishneh Torah, Laws of Repentance 1:1", "רמב״ם, תשובה א׳:א׳")
        )
        self.assertIsNotNone(hrr.validate_display_ref_completeness("Zohar, Bereshit 1a", "זוהר בראשית"))
        self.assertIsNotNone(
            hrr.validate_display_ref_completeness("Sefat Emet, Genesis, Vayeshev 1", "שפת אמת, וישב א׳")
        )
        # Sefat Emet and Shem MiShmuel must use Hebrew year, never Sefaria index
        self.assertIsNotNone(
            hrr.validate_display_ref_completeness("Sefat Emet, Genesis, Vayeshev 1", "שפת אמת, בראשית, וישב א׳")
        )
        self.assertIsNotNone(
            hrr.validate_display_ref_completeness(
                "Sefat Emet, Genesis, For Chanuka 25:6", "שפת אמת, בראשית, לחנוכה כ״ה:ו׳"
            )
        )
        self.assertIsNotNone(
            hrr.validate_display_ref_completeness("Shem MiShmuel, Chanukah 15", "שם משמואל, חנוכה ט״ו")
        )

        # Valid complete refs
        self.assertIsNone(hrr.validate_display_ref_completeness("Bereshit Rabbah 1:1", "בראשית רבה א׳:א׳"))
        self.assertIsNone(
            hrr.validate_display_ref_completeness("Mishneh Torah, Repentance 1:1", "משנה תורה, הלכות תשובה א׳:א׳")
        )
        self.assertIsNone(
            hrr.validate_display_ref_completeness("Sefat Emet, Genesis, Vayeshev 1", 'שפת אמת, בראשית, וישב תרל"א')
        )
        self.assertIsNone(hrr.validate_display_ref_completeness("Shem MiShmuel, Chanukah 15", 'שם משמואל, חנוכה תרע"ג'))

    def test_resolve_hebrew_ref_year_based_sefat_emet_and_shem_mishmuel(self) -> None:
        from smlib.year_refs import normalize_sefat_emet_year_header

        self.assertEqual(
            hrr.resolve_hebrew_ref("Sefat Emet, Genesis, For Chanuka 4:12"), 'שפת אמת, בראשית, לחנוכה תרל"ד'
        )
        self.assertEqual(
            hrr.resolve_hebrew_ref("Sefat Emet, Genesis, For Chanuka 12:11"),
            'שפת אמת, בראשית, לחנוכה תרמ"ב–תרמ"ג',
        )
        self.assertEqual(hrr.resolve_hebrew_ref("Sefat Emet, Deuteronomy, Devarim 18:1"), 'שפת אמת, דברים, דברים תר"נ')
        self.assertEqual(
            hrr.resolve_hebrew_ref("Sefat Emet, Deuteronomy, For the Day of Atonement 5:2"),
            'שפת אמת, דברים, ליום כיפור תרמ"ז–תרמ"ח',
        )
        self.assertEqual(hrr.resolve_hebrew_ref("Shem MiShmuel, Chanukah 15"), 'שם משמואל, חנוכה תרע"ג')
        self.assertEqual(hrr.resolve_hebrew_ref("Shem MiShmuel, Vayeshev 1:6-7"), 'שם משמואל, וישב תרע"א')
        # Header normalization edge cases
        self.assertEqual(normalize_sefat_emet_year_header('<b>תר"ן</b>'), 'תר"נ')
        self.assertEqual(normalize_sefat_emet_year_header('מר"ה דשנת תרמ"ז'), 'תרמ"ז')
        self.assertEqual(normalize_sefat_emet_year_header('תרנ"ד ותרנ"ו'), 'תרנ"ד ותרנ"ו')
        self.assertEqual(normalize_sefat_emet_year_header('תרמ"ב - תרמ"ג'), 'תרמ"ב–תרמ"ג')

    def test_resolve_hebrew_ref_canonical_and_error_cases(self) -> None:
        self.assertEqual(hrr.resolve_hebrew_ref("Genesis 37:4-11"), "בראשית ל״ז:ד׳–י״א")
        self.assertEqual(hrr.resolve_hebrew_ref("Shabbat 21b"), "שבת כ״א ע״ב")
        self.assertEqual(hrr.resolve_hebrew_ref("Zohar 2:85a"), "זוהר הקדוש ח״ב, דף פ״ה ע״א")
        self.assertEqual(hrr.resolve_hebrew_ref("External:אבני נזר, או״ח סי׳ א׳"), "אבני נזר, או״ח סי׳ א׳")
        self.assertEqual(
            hrr.resolve_hebrew_ref(
                "JewishBooks:אבודרהם/סדר תפילות הפסח [bcad88]#39",
                "אבודרהם, סדר תפילות הפסח",
            ),
            "אבודרהם, סדר תפילות הפסח",
        )

        with self.assertRaises(ValueError):
            hrr.resolve_hebrew_ref("")
        with self.assertRaises(ValueError):
            hrr.resolve_hebrew_ref("External:Avnei Nezer 1")
        with self.assertRaises(ValueError):
            hrr.resolve_hebrew_ref("Completely Unknown Modern Book 12:3")

    def test_citation_category_for_ref(self) -> None:
        self.assertEqual(hrr.citation_category_for_ref("Genesis 1:1"), "tanach")
        self.assertEqual(hrr.citation_category_for_ref("Shabbat 21b"), "bavli")
        self.assertEqual(hrr.citation_category_for_ref("Rashi on Genesis 1:1"), "rishonim")
        self.assertEqual(hrr.citation_category_for_ref("Zohar 2:85a"), "zohar_kabbalah")
        self.assertEqual(hrr.citation_category_for_ref("Bereshit Rabbah 1:1"), "midrash_aggadah")


if __name__ == "__main__":
    unittest.main()
