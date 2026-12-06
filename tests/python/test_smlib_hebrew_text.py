#!/usr/bin/env python3
"""Golden tests for `scripts/smlib/hebrew_text.py` (maqaf / paseq / sof pasuq semantics)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib import hebrew_text as ht  # noqa: E402

MAQAF = "\u05BE"
PASEQ = "\u05C0"
SOF_PASUQ = "\u05C3"
NUN_HAFUKHA = "\u05C6"

# "בְּנֵי־יִשְׂרָאֵל" (pointed, maqaf-joined)
BNEI_YISRAEL_POINTED = "\u05D1\u05BC\u05B0\u05E0\u05B5\u05D9" + MAQAF + "\u05D9\u05B4\u05E9\u05C2\u05B0\u05E8\u05B8\u05D0\u05B5\u05DC"
BNEI = "\u05D1\u05E0\u05D9"
YISRAEL = "\u05D9\u05E9\u05E8\u05D0\u05DC"
# "וַיֹּ֥אמֶר" with tipcha (U+0596) and meteg-like cantillation
VAYOMER_TAAMIM = "\u05D5\u05B7\u05D9\u05BC\u05B9\u0596\u05D0\u05DE\u05B6\u05E8"
VAYOMER = "\u05D5\u05D9\u05D0\u05DE\u05E8"


class TestStripDiacritics(unittest.TestCase):
    def test_preserves_maqaf_and_strips_points(self) -> None:
        self.assertEqual(ht.strip_diacritics(BNEI_YISRAEL_POINTED), BNEI + MAQAF + YISRAEL)

    def test_strips_cantillation_and_shin_dots(self) -> None:
        self.assertEqual(ht.strip_diacritics(VAYOMER_TAAMIM), VAYOMER)

    def test_preserves_paseq_sof_pasuq_nun_hafukha(self) -> None:
        s = VAYOMER_TAAMIM + " " + PASEQ + " " + YISRAEL + SOF_PASUQ + NUN_HAFUKHA
        self.assertEqual(ht.strip_diacritics(s), VAYOMER + " " + PASEQ + " " + YISRAEL + SOF_PASUQ + NUN_HAFUKHA)

    def test_qamats_qatan_rafe_upper_dot_removed(self) -> None:
        s = "\u05DB\u05C7\u05DC" + "\u05BF" + "\u05C4"
        self.assertEqual(ht.strip_diacritics(s), "\u05DB\u05DC")

    def test_geresh_gershayim_untouched(self) -> None:
        s = "\u05E8\u05E9\u05F4\u05D9 \u05E4\u05F3"
        self.assertEqual(ht.strip_diacritics(s), s)

    def test_none_and_empty(self) -> None:
        self.assertEqual(ht.strip_diacritics(None), "")
        self.assertEqual(ht.strip_diacritics(""), "")

    def test_legacy_regex_documents_the_bug(self) -> None:
        # The old `[\u0591-\u05C7]` class glues maqaf-joined words; the new primitive must not.
        self.assertEqual(ht.LEGACY_NIKUD_RE.sub("", BNEI_YISRAEL_POINTED), BNEI + YISRAEL)
        self.assertNotEqual(ht.strip_diacritics(BNEI_YISRAEL_POINTED), BNEI + YISRAEL)


class TestNormSearchConsonants(unittest.TestCase):
    def test_maqaf_becomes_space(self) -> None:
        self.assertEqual(ht.norm_search_consonants(BNEI_YISRAEL_POINTED), f"{BNEI} {YISRAEL}")

    def test_paseq_and_sof_pasuq_become_spaces_and_collapse(self) -> None:
        s = VAYOMER_TAAMIM + PASEQ + YISRAEL + SOF_PASUQ + "  " + BNEI
        self.assertEqual(ht.norm_search_consonants(s), f"{VAYOMER} {YISRAEL} {BNEI}")

    def test_idempotent(self) -> None:
        once = ht.norm_search_consonants(BNEI_YISRAEL_POINTED + SOF_PASUQ)
        self.assertEqual(ht.norm_search_consonants(once), once)

    def test_tokens_split_on_maqaf(self) -> None:
        self.assertEqual(ht.norm_search_consonants(BNEI_YISRAEL_POINTED).split(), [BNEI, YISRAEL])


class TestHasDiacritics(unittest.TestCase):
    def test_unpointed_with_maqaf_is_not_pointed(self) -> None:
        # Regression: validate_batch rejected valid unpointed text containing a maqaf.
        self.assertFalse(ht.has_diacritics(BNEI + MAQAF + YISRAEL + SOF_PASUQ))

    def test_pointed_detected(self) -> None:
        self.assertTrue(ht.has_diacritics(BNEI_YISRAEL_POINTED))
        self.assertTrue(ht.has_diacritics("\u05D0\u0591"))

    def test_empty(self) -> None:
        self.assertFalse(ht.has_diacritics(""))
        self.assertFalse(ht.has_diacritics(None))


class TestCleanHtmlAndHe(unittest.TestCase):
    def test_br_tags_entities(self) -> None:
        s = "<b>" + BNEI + "</b><br/>" + YISRAEL + "&nbsp;&amp;&thinsp;<i>x</i>"
        self.assertEqual(ht.clean_html(s), f"{BNEI} {YISRAEL} & x")

    def test_clean_he_removes_zero_width_controls(self) -> None:
        s = "\u200f" + BNEI + "\u200d \u200c" + YISRAEL + "\ufeff"
        self.assertEqual(ht.clean_he(s), f"{BNEI} {YISRAEL}")

    def test_clean_he_preserves_maqaf_and_nikud(self) -> None:
        self.assertEqual(ht.clean_he(BNEI_YISRAEL_POINTED), BNEI_YISRAEL_POINTED)

    def test_none(self) -> None:
        self.assertEqual(ht.clean_html(None), "")
        self.assertEqual(ht.clean_he(None), "")


if __name__ == "__main__":
    unittest.main()
