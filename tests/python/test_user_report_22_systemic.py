"""Regression tests for systemic fixes from the 22-item user mistake report."""

from __future__ import annotations

import contextlib
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import repair_nikud_and_homographs as rnh
from smlib.editorial_sync import _is_eligible_for_curly_quotes, compute_quote_core


class TestUserReport22SystemicFixes(unittest.TestCase):
    def test_rabbinic_nikud_rules_cover_all_9_reported_classes(self) -> None:
        cases = [
            ("שפגמו בצדיק", ["שֶׁפְּגָמוֹ", "בְּצַדִּיק"], 0, "שֶׁפָּגְמוּ"),
            ("אך במה", ["אֵךְ", "בְּמַה"], 0, "אַךְ"),
            ("דיבור של בטלה", ["דִּיבּוּר", "שֶׁל", "בְּטָלֶה"], 2, "בַּטָּלָה"),
            ("הדמיון משם לכאן", ["הַדִּמְיוֹן", "מִשֵּׁם", "לְכָאן"], 1, "מִשָּׁם"),
            ("מאין הבין יעקב", ["מֵאַיִן", "הַבֶּין", "יַעֲקֹב"], 1, "הֵבִין"),
            ("מאמיתת המצאו", ["מֵאֲמִיתַּת", "הִמָּצְאוּ"], 1, "הִמָּצְאוֹ"),
            ("ונקרא באד'", ["וְנִקְרָא", "בְּאֵד'"], 1, "בְּאַד'"),
            ("כביכול כאלו הפנים", ["כִּבְיָכוֹל", "כְּאֵלָו", "הַפָּנִים"], 1, "כְּאִלּוּ"),
            ("לשון העלמה", ["לְשׁוֹן", "הָעַלְמָה"], 1, "הַעְלָמָה"),
        ]
        for raw_text, choices, idx, expected in cases:
            raw_words: list[str] = list(raw_text.split())
            out = list(choices)
            rnh.apply_collocation_guardrails(
                raw_words=raw_words,
                all_opts=[[] for _ in raw_words],
                choices=out,
                layer_tags=["dicta"] * len(raw_words),
                learned_bigrams=[],
                learned_malformed={},
                learned_canonicals={},
            )
            self.assertEqual(out[idx], expected, f"Failed for {raw_text}")

    def test_misham_preserves_shem_vaever(self) -> None:
        # Include `ששם` in window so `require_window` matches and `forbid_window` (`match_proclitics`) is exercised.
        raw_words: list[str] = list("ששם למד יעקב משם ועבר".split())
        out = ["שֶׁשָּׁם", "לָמַד", "יַעֲקֹב", "מִשֵּׁם", "וָעֵבֶר"]
        rnh.apply_collocation_guardrails(
            raw_words=raw_words,
            all_opts=[[] for _ in raw_words],
            choices=out,
            layer_tags=["dicta"] * len(raw_words),
            learned_bigrams=[],
            learned_malformed={},
            learned_canonicals={},
        )
        self.assertEqual(out[3], "מִשֵּׁם")

    def test_compute_quote_core_preserves_matching_head_rav(self) -> None:
        raw = 'במד"ר רב כחו של יוסף בני שכמה צרות הגיעוהו'
        cs = raw.index("רב כחו")
        ce = len(raw)
        canonical = "וַיֹּאמֶר יִשְׂרָאֵל רַב, רַב כֹּחוֹ שֶׁל יוֹסֵף בְּנִי שֶׁכַּמָּה צָרוֹת הִגִּיעוּהוּ"
        q_bounds = compute_quote_core(raw, cs, ce, canonical)
        self.assertIsNotNone(q_bounds)
        assert q_bounds is not None
        self.assertEqual(raw[q_bounds[0] : q_bounds[1]], "רב כחו של יוסף בני שכמה צרות הגיעוהו")

    def test_unattributed_woven_tanach_paraphrase_not_eligible_for_curly_quotes(self) -> None:
        raw = "ואף שלא הי' שעבוד גשמי עד שמת יוסף וכל אחיו וכל הדור ההוא, מ\"מ בודאי הי' שעבוד רוחני"
        cs = raw.index("עד שמת")
        ce = raw.index(",")
        cit = {
            "category": "tanach",
            "citation_mode": "direct_quote",
            "sefaria_ref": "Exodus 1:6",
            "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": raw[cs:ce]},
            "canonical_excerpt_he": "וַיָּ֤מׇת יוֹסֵף֙ וְכׇל־אֶחָ֔יו וְכֹ֖ל הַדּ֥וֹר הַהֽוּא׃",
            "verification": {
                "status": "verified_exact",
                "accuracy_scores": {"triage_tier": "high", "action_flags": []},
            },
        }
        self.assertFalse(_is_eligible_for_curly_quotes(cit, raw))

    def test_inner_verse_recovers_leading_stopword_lo(self) -> None:
        raw = 'דרשו רז"ל בפסוק לא שלותי ולא שקטתי ולא נחתי מלבן מעשו ומדינה'
        anc = {"char_start": 0, "char_end": len(raw), "exact_text": raw}
        verse = "לֹ֤א שָׁלַ֨וְתִּי ׀ וְלֹ֖א שָׁקַ֥טְתִּי וְֽלֹא־נָ֗חְתִּי וַיָּ֥בֹא רֹֽגֶז׃"
        res = ccb._find_verse_subspan_in_anchor(raw, anc, verse)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertTrue(res[2].startswith("לא שלותי"), f"Got {res[2]!r}")

    def test_center_excerpt_does_not_chop_final_word(self) -> None:
        full_ramban = (
            "קֶמַח סֹלֶת סֹלֶת לְעֻגוֹת, קֶמַח לַעֲמִילָן שֶׁל טַבָּחִים לְכַסּוֹת אֶת הַקְּדֵרָה לִשְׁאֹב אֶת הַזֻּהֲמָא. "
            + ("אבגדהוז " * 55)
            + "וְהִנֵּה הוֹצִיאָה מִכָּל הַשָּׁלֹשׁ סְאִין סֹלֶת נְקִיָּה מְעַט:"
        )
        ex = ccb._center_excerpt_for_anchor(full_ramban, "שהוציאה מכל שלש סאין סולת נקיה מעט", max_len=550)
        self.assertTrue(ex.endswith("מְעַט:"), f"Tail was chopped: {ex[-40:]!r}")

    def test_trim_leading_introducer_and_trailing_commentary(self) -> None:
        raw1 = 'במה שבהגדה וירד מצרימה אנוס עפ"י הדיבור'
        cit1 = {
            "citation_mode": "direct_quote",
            "source_anchor": {"char_start": 0, "char_end": len(raw1), "exact_text": raw1},
        }
        changed1 = ccb._trim_leading_introducer_from_anchor(cit1, raw1, "וַיֵּרֶד מִצְרַיְמָה – אָנוּס עַל פִּי הַדִּבּוּר.")
        self.assertTrue(changed1)
        self.assertEqual(cit1["source_anchor"]["exact_text"], 'וירד מצרימה אנוס עפ"י הדיבור')

        raw2 = "אשרי הגבר אשר שם ה' מבטחו זה יוסף נתוסף לו שתי שנים, ותמהו כל המפרשים שאדרבה שנראה שיוסף פנה אל רהבים ח\"ו וכבר דברנו מזה"
        cit2 = {
            "citation_mode": "direct_quote",
            "source_anchor": {"char_start": 0, "char_end": len(raw2), "exact_text": raw2},
        }
        changed2 = ccb._trim_non_source_trailing_clause(
            cit2,
            raw2,
            "אַשְׁרֵי הַגֶּבֶר אֲשֶׁר שָׂם ה' מִבְטַחוֹ זֶה יוֹסֵף נִתּוֹסַף לוֹ שְׁתֵּי שָׁנִים.",
        )
        self.assertTrue(changed2)
        self.assertTrue(cit2["source_anchor"]["exact_text"].endswith("שתי שנים"))

        raw3 = "דברי חכמים בנחת נשמעים"
        cit3 = {
            "citation_mode": "direct_quote",
            "source_anchor": {"char_start": 0, "char_end": len(raw3), "exact_text": raw3},
        }
        changed3 = ccb._trim_leading_introducer_from_anchor(cit3, raw3, "דִּבְרֵי חֲכָמִים בְּנַחַת נִשְׁמָעִים")
        self.assertFalse(changed3)

    def test_expand_multisegment_bavli_citation(self) -> None:
        with contextlib.closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
            conn.executemany(
                "INSERT INTO segments (sefaria_ref, he_text) VALUES (?, ?)",
                [
                    ("Pesachim 50a:18", "״וּשְׁמוֹ אֶחָד״. מַאי ״אֶחָד״? אַטּוּ הָאִידָּנָא לָאו שְׁמוֹ אֶחָד הוּא?"),
                    (
                        "Pesachim 50a:19",
                        "אָמַר רַב נַחְמָן בַּר יִצְחָק: לֹא כָּעוֹלָם הַזֶּה הָעוֹלָם הַבָּא. הָעוֹלָם הַזֶּה, נִכְתַּב בְּיוֹד הֵי וְנִקְרָא בְּאָלֶף דָּלֶת.",
                    ),
                    ("Pesachim 50a:20", "סְבַר רָבָא לְמִדְרְשַׁהּ בְּפִירְקָא, אֲמַר לֵיהּ הָהוּא סָבָא: ״לְעַלֵּם״ כְּתִיב."),
                ],
            )
            doc = {
                "citations": [
                    {
                        "category": "bavli",
                        "sefaria_ref": "Pesachim 50a:19",
                        "source_anchor": {
                            "exact_text": (
                                'אטו האידנא לאו שמו אחד אמר רב נחמן בר יצחק לא כעוה"ז עוה"ב '
                                "סבר רבא למדרשה בפירקא אמר לי' האי סבא לעלם כתיב"
                            )
                        },
                    }
                ]
            }
            changed = ccb.expand_multisegment_bavli_citations(doc, conn.cursor())
            self.assertTrue(changed)
            self.assertEqual(doc["citations"][0]["sefaria_ref"], "Pesachim 50a:18-20")
            self.assertIn("סְבַר רָבָא", doc["citations"][0]["canonical_excerpt_he"])
            self.assertIn("אַטּוּ הָאִידָּנָא", doc["citations"][0]["canonical_excerpt_he"])


if __name__ == "__main__":
    unittest.main()
