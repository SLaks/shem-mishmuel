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

MAQAF = "\u05be"
PASEQ = "\u05c0"
SOF_PASUQ = "\u05c3"
NUN_HAFUKHA = "\u05c6"

# "בְּנֵי־יִשְׂרָאֵל" (pointed, maqaf-joined)
BNEI_YISRAEL_POINTED = (
    "\u05d1\u05bc\u05b0\u05e0\u05b5\u05d9" + MAQAF + "\u05d9\u05b4\u05e9\u05c2\u05b0\u05e8\u05b8\u05d0\u05b5\u05dc"
)
BNEI = "\u05d1\u05e0\u05d9"
YISRAEL = "\u05d9\u05e9\u05e8\u05d0\u05dc"
# "וַיֹּ֥אמֶר" with tipcha (U+0596) and meteg-like cantillation
VAYOMER_TAAMIM = "\u05d5\u05b7\u05d9\u05bc\u05b9\u0596\u05d0\u05de\u05b6\u05e8"
VAYOMER = "\u05d5\u05d9\u05d0\u05de\u05e8"


class TestStripDiacritics(unittest.TestCase):
    def test_preserves_maqaf_and_strips_points(self) -> None:
        self.assertEqual(ht.strip_diacritics(BNEI_YISRAEL_POINTED), BNEI + MAQAF + YISRAEL)

    def test_strips_cantillation_and_shin_dots(self) -> None:
        self.assertEqual(ht.strip_diacritics(VAYOMER_TAAMIM), VAYOMER)

    def test_preserves_paseq_sof_pasuq_nun_hafukha(self) -> None:
        s = VAYOMER_TAAMIM + " " + PASEQ + " " + YISRAEL + SOF_PASUQ + NUN_HAFUKHA
        self.assertEqual(ht.strip_diacritics(s), VAYOMER + " " + PASEQ + " " + YISRAEL + SOF_PASUQ + NUN_HAFUKHA)

    def test_qamats_qatan_rafe_upper_dot_removed(self) -> None:
        s = "\u05db\u05c7\u05dc" + "\u05bf" + "\u05c4"
        self.assertEqual(ht.strip_diacritics(s), "\u05db\u05dc")

    def test_geresh_gershayim_untouched(self) -> None:
        s = "\u05e8\u05e9\u05f4\u05d9 \u05e4\u05f3"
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
        self.assertTrue(ht.has_diacritics("\u05d0\u0591"))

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
