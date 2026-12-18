#!/usr/bin/env python3
"""
Unit tests for Rabbinic nikud alignment (`nikud_aligner.py`) and
Rashei Tevos / geresh resolution (`rashei_tevos_resolver.py`).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import nikud_aligner as na
import rashei_tevos_resolver as rtr


class TestNikudAligner(unittest.TestCase):
    def test_strip_nikud_and_clean_sefaria_maqaf_boundary(self) -> None:
        # Engineering Fix 03: maqaf (U+05BE), paseq (U+05C0), sof-pasuq (U+05C3)
        # must become spaces BEFORE cantillation stripping so words do not glue together.
        verse = "יָשֶׁת־חֹשֶׁךְ\u05c0סִתְרֽוֹ\u05c3"
        cleaned = na.clean_sefaria_for_alignment(verse)
        self.assertEqual(na.strip_nikud(cleaned), "ישת חשך סתרו")

        # Empty / None-like input
        self.assertEqual(na.clean_sefaria_for_alignment(""), "")
        self.assertEqual(na.clean_dicta_option("בְּ|רֵא|שִׁית\u0591"), "בְּרֵאשִׁית")

    def test_cluster_hebrew_edge_cases(self) -> None:
        self.assertEqual(na.cluster_hebrew(""), [])
        # Leading orphan diacritic is ignored if no base char precedes it
        self.assertEqual(na.cluster_hebrew("\u05b8בָּ"), [("ב", "\u05bc\u05b8")])
        clusters = na.cluster_hebrew('הקב"ה')
        self.assertEqual([c for c, _ in clusters], ["ה", "ק", "ב", '"', "ה"])

    def test_should_skip_token_nikud(self) -> None:
        # Single letters, punctuation, gershayim acronyms, and bibliographic geresh
        self.assertTrue(na.should_skip_token_nikud("א"))
        self.assertTrue(na.should_skip_token_nikud("(א.)"))
        self.assertTrue(na.should_skip_token_nikud("(כג:)"))
        self.assertTrue(na.should_skip_token_nikud('הקב"ה'))
        self.assertTrue(na.should_skip_token_nikud("ה'"))
        self.assertTrue(na.should_skip_token_nikud("וכו'"))
        self.assertTrue(na.should_skip_token_nikud("תוס'"))
        # Proclitic + 1-letter gematria (e.g., לג') must skip
        self.assertTrue(na.should_skip_token_nikud("לג'"))
        # Common 2-letter stems with geresh are NOT skipped
        for tok in ("הי'", "בי'", "לי'", "חי'"):
            self.assertFalse(na.should_skip_token_nikud(tok), f"Expected {tok} not to be skipped")
        # Normal multi-letter word
        self.assertFalse(na.should_skip_token_nikud("בראשית"))

    def test_expand_geresh_for_hint_and_retruncate(self) -> None:
        exp, changed = na.expand_geresh_for_hint("(בחי'")
        self.assertTrue(changed)
        self.assertEqual(exp, "(בחינת")

        exp2, changed2 = na.expand_geresh_for_hint("אפי',")
        self.assertTrue(changed2)
        self.assertEqual(exp2, "אפילו,")

        # Generic 2+ letter stem ending in yod -> stem + ה
        exp3, changed3 = na.expand_geresh_for_hint("שרי'")
        self.assertTrue(changed3)
        self.assertEqual(exp3, "שריה")

        # Retruncate pointed expansion back onto exact raw consonants
        retrunc = na.retruncate_pointed_geresh("בחי'", "בְּחִינַת")
        assert retrunc is not None
        self.assertEqual(na.strip_nikud(retrunc), "בחי'")
        self.assertTrue(na.has_vowel(retrunc))

    def test_project_nikud_exact_plene_and_defective(self) -> None:
        # 1. Exact consonant match
        res_exact = na.project_nikud_onto_raw("בראשית", "בְּרֵאשִׁית")
        self.assertEqual(res_exact, "בְּרֵאשִׁית")

        # 2. Doubled vav in modern hint -> single vav in Piotrkow raw (שלווה -> שלוה)
        res_double = na.project_nikud_onto_raw("שלוה", "שַׁלְוָה")
        assert res_double is not None
        self.assertEqual(na.strip_nikud(res_double), "שלוה")

        res_double_hint = na.project_nikud_onto_raw("שלוה", "שַׁלְווָה")
        assert res_double_hint is not None
        self.assertEqual(na.strip_nikud(res_double_hint), "שלוה")

        # 3. Plene vav in raw omitted in defective pointed token
        res_plene = na.project_nikud_onto_raw("כוחו", "כֹּחוֹ")
        assert res_plene is not None
        self.assertEqual(na.strip_nikud(res_plene), "כוחו")

        # 4. Defective raw vs plene pointed (חורבנו -> חרבנו)
        res_def = na.project_nikud_onto_raw("חרבנו", "חוֹרְבָּנוֹ")
        assert res_def is not None
        self.assertEqual(na.strip_nikud(res_def), "חרבנו")

        # 5. Incompatible consonant skeleton must return None
        self.assertIsNone(na.project_nikud_onto_raw("שלום", "בראשית"))

    def test_sanitize_double_vowels_preserves_rosh_and_fixes_ayim(self) -> None:
        # Masoretic רֹּאשׁ has dagesh (\u05BC) + cholam (\u05B9) — dagesh is non-vowel, must be kept!
        rosh = na.cluster_hebrew("ר\u05bc\u05b9אש\u05c1")
        san_rosh = na._sanitize_double_vowels(rosh)
        self.assertEqual("".join(c + m for c, m in san_rosh), "ר\u05bc\u05b9אש\u05c1")

        # Dual -ayim spelling: לִָים -> לַיִם
        ayim = na.cluster_hebrew("יְרוּשָׁל\u05b8\u05b4ים")
        san_ayim = na._sanitize_double_vowels(ayim)
        out_ayim = "".join(c + m for c, m in san_ayim)
        self.assertEqual(na.strip_nikud(out_ayim), "ירושלים")
        self.assertIn("ל\u05b7י\u05b4", out_ayim)

    def test_matches_printer_vowels_enforces_explicit_marks(self) -> None:
        # If raw already has an explicit vowel mark, candidate must preserve it
        self.assertTrue(na.matches_printer_vowels("בהֵלך", "בְּהֵלֶךְ"))
        self.assertFalse(na.matches_printer_vowels("בהֵלך", "בְּהַלֶךְ"))
        self.assertFalse(na.matches_printer_vowels("שלום", "שלו"))


class TestRasheiTevosResolver(unittest.TestCase):
    def test_hebrew_numeral_value(self) -> None:
        self.assertEqual(rtr.hebrew_numeral_value('ט"ו'), 15)
        self.assertEqual(rtr.hebrew_numeral_value('ט"ז'), 16)
        self.assertEqual(rtr.hebrew_numeral_value('כ"א'), 21)
        self.assertEqual(rtr.hebrew_numeral_value('קי"ב'), 112)
        self.assertEqual(rtr.hebrew_numeral_value('תט"ו'), 415)
        # Missing gershayim or single letter -> None
        self.assertIsNone(rtr.hebrew_numeral_value("כא"))
        self.assertIsNone(rtr.hebrew_numeral_value('א"'))
        # Non-numeral letters -> None
        self.assertIsNone(rtr.hebrew_numeral_value('אב"ג'))

    def test_exempt_gershayim_years_folios_and_verses(self) -> None:
        # Years
        s_yr = 'שנת תרע"ו לפ"ק'
        i_yr = s_yr.index('תרע"ו')
        ex, kind = rtr.is_exempt_gershayim_token(s_yr, i_yr, i_yr + 5, 'תרע"ו')
        self.assertTrue(ex)
        self.assertEqual(kind, "year")

        # Talmud folio in parens
        s_fol = '(שבת כ"א:)'
        i_fol = s_fol.index('כ"א')
        ex_f, kind_f = rtr.is_exempt_gershayim_token(s_fol, i_fol, i_fol + 3, 'כ"א')
        self.assertTrue(ex_f)
        self.assertEqual(kind_f, "folio")

        # נ"א ("נוסחא אחרינא") before :) without leading '(' must NOT be treated as folio
        s_na = 'נ"א:)'
        ex_na, _ = rtr.is_exempt_gershayim_token(s_na, 0, 3, 'נ"א')
        self.assertFalse(ex_na)

        # Verse / parsha numeral
        s_ver = 'פרשה י"ב פסוק ג'
        i_ver = s_ver.index('י"ב')
        ex_v, kind_v = rtr.is_exempt_gershayim_token(s_ver, i_ver, i_ver + 3, 'י"ב')
        self.assertTrue(ex_v)
        self.assertEqual(kind_v, "verse_or_parsha")

    def test_proclitic_and_commentator_disambiguation(self) -> None:
        # Ensure proclitics never produce ungrammatical prefixes
        raw = 'וכתב האר"י ז"ל דלעוה"ז והרמב"ם והקב"ה'
        spans = rtr.extract_rashei_tevos(raw, contextual_overrides={})
        by_abbr = {s["abbr"]: s["expanded_he"] for s in spans}

        self.assertIn('האר"י', by_abbr)
        self.assertNotIn("האמר רבי יוחנן", by_abbr['האר"י'])
        self.assertIn('דלעוה"ז', by_abbr)
        self.assertEqual(by_abbr['דלעוה"ז'], "דלעולם הזה")
        self.assertNotIn("לבעולם", by_abbr['דלעוה"ז'])
        self.assertIn('והרמב"ם', by_abbr)
        self.assertNotIn("הרבי", by_abbr['והרמב"ם'])
        self.assertEqual(by_abbr['והקב"ה'], "והקדוש ברוך הוא")

        # Exact char_start / char_end slicing invariant & sorted non-overlapping
        prev_end = 0
        for s in spans:
            self.assertEqual(raw[s["char_start"] : s["char_end"]], s["abbr"])
            self.assertGreaterEqual(s["char_start"], prev_end)
            prev_end = s["char_end"]

    def test_contextual_override_precedence(self) -> None:
        raw = 'אמר ר"י בשם חז"ל'
        pos = raw.index('ר"י')
        overrides = {f'm1:3:{pos}:ר"י': "רבי יהודה"}
        spans = rtr.extract_rashei_tevos(raw, maamar_id="m1", seg_index=3, contextual_overrides=overrides)
        by_abbr = {s["abbr"]: s["expanded_he"] for s in spans}
        self.assertEqual(by_abbr['ר"י'], "רבי יהודה")

    def test_expand_unambiguous_acronyms_for_search(self) -> None:
        txt = 'אמר הקב"ה יעק"א בעוה"ז'
        expanded = rtr.expand_unambiguous_acronyms_for_search(txt)
        self.assertEqual(expanded, "אמר הקדוש ברוך הוא יעקב אבינו בעולם הזה")

    def test_apply_dicta_response_splits_combined_separator_tokens(self) -> None:
        raw = "נבנית, ויש. (עמוקה, (ועוד - טעם"
        _, recs = na.prepare_dicta_hint(raw)
        tokens = [
            {"word": "נבנית", "sep": False, "options": ["נִבְנֵית"]},
            {"word": ", ", "sep": True},
            {"word": "ויש", "sep": False, "options": ["וְ|יֵשׁ"]},
            {"word": ". (", "sep": True},
            {"word": "עמוקה", "sep": False, "options": ["עֲמֻקָּה"]},
            {"word": ", (", "sep": True},
            {"word": "ועוד", "sep": False, "options": ["וְ|עוֹד"]},
            {"word": " - ", "sep": True},
            {"word": "טעם", "sep": False, "options": ["טַעַם"]},
        ]
        out = na.apply_dicta_response_to_raw(raw, recs, tokens, overrides={})
        self.assertEqual(na.strip_nikud(out), na.strip_nikud(raw))
        for tok in out.split():
            if tok != "-":
                self.assertTrue(na.has_vowel(tok), f"Expected nikud on {tok!r} in {out!r}")

    def test_miketz_acronyms_resolve_deterministically_and_polysemously(self) -> None:
        raw = 'ועי\' ביע"ד יש"מ לחהעוה"ב הול"ל ובג"כ מל"ל בחוה"מ הריב"ש וע"ש וא"א'
        spans = rtr.extract_rashei_tevos(raw, contextual_overrides={})
        by_abbr = {s["abbr"]: s["expanded_he"] for s in spans}
        self.assertEqual(by_abbr['ביע"ד'], "ביערות דבש")
        self.assertEqual(by_abbr['יש"מ'], "ישמח משה")
        self.assertEqual(by_abbr['לחהעוה"ב'], "לחיי העולם הבא")
        self.assertEqual(by_abbr['הול"ל'], "הוה ליה למימר")
        self.assertEqual(by_abbr['ובג"כ'], "ובגין כך")
        self.assertEqual(by_abbr['מל"ל'], "מותר להשתמש לאורה")
        self.assertEqual(by_abbr['בחוה"מ'], "בחול המועד")
        self.assertIn('הריב"ש', by_abbr['הריב"ש'])
        _, opts_osh, status_osh = rtr.resolve_gershayim_token(raw, 0, 3, 'וע"ש')
        self.assertEqual(status_osh, "polysemous")
        self.assertIn("ועיין שם", opts_osh or [])
        _, opts_aa, status_aa = rtr.resolve_gershayim_token(raw, 0, 3, 'וא"א')
        self.assertEqual(status_aa, "polysemous")
        self.assertIn("ואי אפשר", opts_aa or [])

    def test_vayigash_acronyms_proclitics_and_folio_exemptions(self) -> None:
        raw = (
            'כנודע מהאר"י שיוסף תיקן ר"ב נצוצין ובזוה"ק (רט"ז) ובסוטה (יו"ד:) '
            'מבואר לקב"ה והרש"י ופרש"י ובשכמל"ו ודבשכמל"ו מדהשי"ת דכנ"י ואו"א דא"ח ממה"ש ורשבנ"א והבהמ"ק'
        )
        spans = rtr.extract_rashei_tevos(raw, contextual_overrides={})
        by_abbr = {s["abbr"]: s["expanded_he"] for s in spans}
        self.assertEqual(by_abbr['מהאר"י'], 'מהאר"י הקדוש (רבי יצחק לוריא)')
        self.assertEqual(by_abbr['ר"ב'], "מאתיים ושניים")
        self.assertEqual(by_abbr['לקב"ה'], "להקדוש ברוך הוא")
        self.assertEqual(by_abbr['והרש"י'], 'ורש"י (רבי שלמה יצחקי)')
        self.assertEqual(by_abbr['ופרש"י'], 'ופירוש רש"י (רבי שלמה יצחקי)')
        self.assertEqual(by_abbr['ובשכמל"ו'], "וברוך שם כבוד מלכותו לעולם ועד")
        self.assertEqual(by_abbr['ודבשכמל"ו'], "ודברוך שם כבוד מלכותו לעולם ועד")
        self.assertEqual(by_abbr['מדהשי"ת'], "מדהשם יתברך")
        self.assertEqual(by_abbr['דכנ"י'], "דכנסת ישראל")
        self.assertEqual(by_abbr['ואו"א'], "ואלו ואלו")
        self.assertEqual(by_abbr['ממה"ש'], "ממלאכי השרת")
        self.assertEqual(by_abbr['ורשבנ"א'], "ורבי שמואל בר נחמן אמר")
        self.assertEqual(by_abbr['והבהמ"ק'], "ובית המקדש")
        self.assertNotIn('רט"ז', by_abbr)
        self.assertNotIn('יו"ד', by_abbr)
        bare_spans = {
            s["abbr"]: s["expanded_he"]
            for s in rtr.extract_rashei_tevos('הרש"י פרש"י בשכמל"ו דבשכמל"ו הבהמ"ק ר"ב בראשית', contextual_overrides={})
        }
        self.assertEqual(bare_spans['הרש"י'], 'רש"י (רבי שלמה יצחקי)')
        self.assertEqual(bare_spans['פרש"י'], 'פירוש רש"י (רבי שלמה יצחקי)')
        self.assertEqual(bare_spans['בשכמל"ו'], "ברוך שם כבוד מלכותו לעולם ועד")
        self.assertEqual(bare_spans['דבשכמל"ו'], "דברוך שם כבוד מלכותו לעולם ועד")
        self.assertEqual(bare_spans['הבהמ"ק'], "בית המקדש")
        self.assertEqual(bare_spans['ר"ב'], "רבי שמחה בונם מפרשיסחא")

    def test_vaetchanan_acronyms_and_exemptions(self) -> None:
        raw = (
            'שנת תשרע"ו ובזוה"ק ח"ג (צ"ג: וצ"ד.) ובפסוק תהלים ק"ד ל"ה '
            'כנה"ג הש"ץ רבש"ע מע"ב במע"ב בעשי"ת במוצ"ש בע"מ בע"ת דבע"ת לבע"ת '
            'ריה"ג לריה"ג דוהמע"ה שכ"ק לאומ"ה אוה"ח וזשה"כ שאה"כ כמש"ה איה"ש'
        )
        spans = rtr.extract_rashei_tevos(raw, contextual_overrides={})
        by_abbr = {s["abbr"]: s["expanded_he"] for s in spans}
        self.assertNotIn('תשרע"ו', by_abbr)
        self.assertNotIn('וצ"ד', by_abbr)
        self.assertNotIn('ל"ה', by_abbr)
        self.assertEqual(by_abbr['כנה"ג'], "כנסת הגדולה")
        self.assertEqual(by_abbr['הש"ץ'], "השליח ציבור")
        self.assertEqual(by_abbr['רבש"ע'], "ריבונו של עולם")
        self.assertEqual(by_abbr['במע"ב'], "במעשה בראשית")
        self.assertEqual(by_abbr['בעשי"ת'], "בעשרת ימי תשובה")
        self.assertEqual(by_abbr['במוצ"ש'], "במוצאי שבת")
        self.assertEqual(by_abbr['בע"מ'], "בעל מום")
        self.assertEqual(by_abbr['לבע"ת'], "לבעל תשובה")
        self.assertEqual(by_abbr['לריה"ג'], "לרבי יוסי הגלילי")
        self.assertEqual(by_abbr['שכ"ק'], "שכבוד קדושת")
        self.assertEqual(by_abbr['לאומ"ה'], "לאומות העולם")
        self.assertIn("אור החיים", by_abbr['אוה"ח'])
        self.assertEqual(by_abbr['איה"ש'], "אם ירצה השם")


if __name__ == "__main__":
    unittest.main()
