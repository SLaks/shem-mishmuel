"""Regression tests for the 26-item Vayigash systemic fixes.

Covers:
1. Hebrew gematria thousands formatting (`int_to_hebrew_gematria` >= 1000, no repeated `תתת...`).
2. Unbalanced bracket/parenthesis span clipping in `close_citation_spans`.
3. Quote-only parallel rejection (`is_quote_only_parallel`).
4. Tanach commentary shadowing uncued direct Tanach quote (`SUPERCOMMENTARY_OVER_BASE`).
5. Declarative consonant-locked Rabbinic nikud rules in `local_db/rabbinic_nikud_rules.json`.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib import citation_matcher as cm
from smlib import citation_scorer as cs
from smlib import hebrew_norm as hn
from smlib.hebrew_text import strip_diacritics


class TestVayigash26SystemicFixes(unittest.TestCase):
    def test_int_to_hebrew_gematria_thousands(self) -> None:
        self.assertEqual(hn.int_to_hebrew_gematria(1000), "א׳")
        self.assertEqual(hn.int_to_hebrew_gematria(2115), "ב׳קט״ו")
        self.assertEqual(hn.int_to_hebrew_gematria(4206), "ד׳ר״ו")
        self.assertNotIn("תתת", hn.int_to_hebrew_gematria(2115))
        self.assertNotIn("תתת", hn.int_to_hebrew_gematria(4206))
        self.assertEqual(hn.int_to_hebrew_gematria(10000), "10000")

    def test_close_citation_spans_clips_unbalanced_brackets(self) -> None:
        raw = 'אפשר דבר שנצטער בו אותו צדיק [פירש"י לעבד נמכר יוסף ע"י קנאת אחיו] יכשל בו זרעו'
        start = raw.index("לעבד")
        end = raw.index(" בו זרעו")
        cits = [
            {
                "citation_id": "cit-test-rashi",
                "seg_index": 4,
                "sefaria_ref": "Rashi on Megillah 16a:24:1",
                "display_ref_he": 'רש"י על מגילה ט״ז ע״א:כ״ד:א׳',
                "source_text_available": True,
                "canonical_excerpt_he": "דבר שנצטער בו אותו צדיק - לעבד נמכר יוסף על ידי קנאת אחיו:",
                "source_anchor": {
                    "char_start": start,
                    "char_end": end,
                    "exact_text": raw[start:end],
                },
            }
        ]
        changed = cm.close_citation_spans(raw, cits, seg_index=4)
        self.assertTrue(changed)
        exact = cits[0]["source_anchor"]["exact_text"]
        self.assertNotIn("]", exact)
        self.assertNotIn("יכשל", exact)
        self.assertTrue(exact.endswith("קנאת אחיו"))

    def test_is_quote_only_parallel_rejects_verbatim_midrash_quote_only(self) -> None:
        cited_midrash = (
            "אַבָּא כֹּהֵן בַּרְדְּלָא אָמַר, אוֹי לָנוּ מִיּוֹם הַדִּין אוֹי לָנוּ מִיּוֹם הַתּוֹכֵחָה, "
            "בִּלְעָם חָכָם שֶׁל הָעוֹבְדֵי כּוֹכָבִים לֹא יָכוֹל לַעֲמֹד בְּתוֹכַחְתָּהּ שֶׁל אֲתוֹנוֹ, "
            "הֲדָא הוּא דִכְתִיב ההסכן הסכנתי לעשות לך כה ויאמר לא. יוֹסֵף קְטַנָּן שֶׁל שְׁבָטִים הָיָה "
            'וְלֹא הָיוּ יְכוֹלִים לַעֲמֹד בְּתוֹכַחְתּוֹ, לִכְשֶׁיָּבוֹא הקב"ה וְיוֹכִיחַ כָּל אֶחָד וְאֶחָד '
            "לְפִי מַה שֶּׁהוּא, שֶׁנֶּאֱמַר אוכיחך ואערכה לעיניך על אחת כמה וכמה."
        )
        reshit_quote_only = (
            "עוד אמרו במדרש בראשית רבה (צג, י) אמר רבי שמעון בן אלעזר אוי לנו מיום הדין אוי לנו מיום התוכחה, "
            "בלעם חכם של גוים לא היה יכול לעמוד בתוכחת אתונו שנאמר ההסכן הסכנתי לעשות לך כה ויאמר לא. "
            "יוסף קטנן של שבטים היה, ולא יכלו אחיו לענות אותו כי נבהלו מפניו, לכשיבא הקדוש ברוך הוא "
            "ויוכיח עם כל אחד ואחד לפי מעשיו על אחת כמה וכמה, שנאמר אוכיחך ואערכה לעיניך."
        )
        sefat_emet_additive = (
            "בפסוק ולא יכלו אחיו לענות אותו כי נבהלו מפניו אחז\"ל אוי לנו מיום הדין כו' מיום התוכחה. "
            "ונראה הרמז אפילו לאנשים גדולים שמתקנים מעשיהם לטוב מיום הדין הוא רשעים ומיום התוכחה הוא אפילו לצדיקים, "
            'כי הקב"ה שם באדם נשמה קדושה וטהורה וכמה כחות וניצוצות הנשמה שמתפזרים בגשמיות והבלי עולם '
            "ובבואו לעולם העליון רואה איך נפרדו ממנו כמה ניצוצות שהיה בהם קדושה עליונה ואז נבהל מהם."
        )
        self.assertTrue(cm.is_quote_only_parallel(reshit_quote_only, [cited_midrash]))
        self.assertFalse(cm.is_quote_only_parallel(sefat_emet_additive, [cited_midrash]))

    def test_commentary_over_tanach_without_cue_flags_supercommentary_over_base(self) -> None:
        seg_raw = 'מ"מ ידוע שכל דרך איש ישר בעיניו להנהיג את זולתו בדרך אשר הוא זכה בה'
        ctx = cs.CitationCorpusContext(
            segments_by_ref={
                "Ibn Ezra on Proverbs 21:2:2": {
                    "category": "rishonim",
                    "he_text": "פירוש: כל דרך איש ישר בעיניו רואה השם והוא תוכן לבות לעשות רצונו.",
                },
                "Proverbs 21:2": {
                    "category": "tanach",
                    "he_text": "כׇּֽל־דֶּרֶךְ־אִ֭ישׁ יָשָׁ֣ר בְּעֵינָ֑יו וְתֹכֵ֖ן לִבּ֣וֹת יְהֹוָֽה׃",
                },
            },
            token_df={},
            total_docs=100,
        )
        cit = {
            "citation_id": "cit-test-ibn-ezra",
            "seg_index": 6,
            "sefaria_ref": "Ibn Ezra on Proverbs 21:2:2",
            "display_ref_he": "אבן עזרא על משלי כ״א:ב׳:ב׳",
            "category": "rishonim",
            "citation_mode": "direct_quote",
            "source_text_available": True,
            "canonical_excerpt_he": "פירוש: כל דרך איש ישר בעיניו רואה השם והוא תוכן לבות לעשות רצונו.",
            "source_anchor": {
                "char_start": seg_raw.index("ידוע"),
                "char_end": seg_raw.index(" להנהיג"),
                "exact_text": "ידוע שכל דרך איש ישר בעיניו",
            },
        }
        sc_score, flags = cs._score_work_authority_match(cit, seg_raw, ctx, lexical_fidelity=0.8)
        self.assertIn("SUPERCOMMENTARY_OVER_BASE", flags)
        self.assertLessEqual(sc_score, 0.25)

        # When Ibn Ezra IS explicitly cued, it must NOT be flagged.
        seg_raw_cued = 'כמ"ש אבן עזרא כל דרך איש ישר בעיניו רואה השם'
        cit_cued = dict(cit)
        cit_cued["source_anchor"] = {
            "char_start": seg_raw_cued.index("כל דרך"),
            "char_end": seg_raw_cued.index(" רואה"),
            "exact_text": "כל דרך איש ישר בעיניו",
        }
        _, flags_cued = cs._score_work_authority_match(cit_cued, seg_raw_cued, ctx, lexical_fidelity=0.8)
        self.assertNotIn("SUPERCOMMENTARY_OVER_BASE", flags_cued)

    def test_from_sqlite_preloads_base_tanach_for_commentary_needed_refs(self) -> None:
        import tempfile

        from smlib.io import open_sqlite

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "sefaria.sqlite"
            with open_sqlite(db_path) as conn:
                conn.execute(
                    """CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        category TEXT,
                        he_text TEXT,
                        he_consonants TEXT,
                        he_ref TEXT,
                        chronology_tier INTEGER,
                        era_year INTEGER
                    )"""
                )
                conn.executemany(
                    "INSERT INTO segments VALUES (?,?,?,?,?,?,?)",
                    [
                        (
                            "Ibn Ezra on Proverbs 21:2:2",
                            "rishonim",
                            "פירוש: כל דרך איש ישר בעיניו רואה השם והוא תוכן לבות לעשות רצונו.",
                            "פירוש כל דרך איש ישר בעיניו רואה השם והוא תוכן לבות לעשות רצונו",
                            "אבן עזרא על משלי כ״א:ב׳:ב׳",
                            3,
                            1164,
                        ),
                        (
                            "Proverbs 21:2",
                            "tanach",
                            "כׇּֽל־דֶּרֶךְ־אִ֭ישׁ יָשָׁ֣ר בְּעֵינָ֑יו וְתֹכֵ֖ן לִבּ֣וֹת יְהֹוָֽה׃",
                            "כל דרך איש ישר בעיניו ותכן לבות יהוה",
                            "משלי כ״א:ב׳",
                            1,
                            -500,
                        ),
                    ],
                )
                conn.commit()

            ctx = cs.CitationCorpusContext.from_sqlite(
                sqlite_path=db_path,
                needed_refs={"Ibn Ezra on Proverbs 21:2:2"},
                idf_cache_path=None,
            )
            self.assertIn("Proverbs 21:2", ctx.segments_by_ref)
            seg_raw = 'מ"מ ידוע שכל דרך איש ישר בעיניו להנהיג את זולתו'
            cit = {
                "citation_id": "cit-int-ibn-ezra",
                "seg_index": 6,
                "sefaria_ref": "Ibn Ezra on Proverbs 21:2:2",
                "display_ref_he": "אבן עזרא על משלי כ״א:ב׳:ב׳",
                "category": "rishonim",
                "citation_mode": "direct_quote",
                "source_text_available": True,
                "canonical_excerpt_he": "פירוש: כל דרך איש ישר בעיניו רואה השם והוא תוכן לבות לעשות רצונו.",
                "source_anchor": {
                    "char_start": seg_raw.index("ידוע"),
                    "char_end": seg_raw.index(" להנהיג"),
                    "exact_text": "ידוע שכל דרך איש ישר בעיניו",
                },
            }
            with open_sqlite(db_path, readonly=True) as rconn:
                scored = cs.score_citation(cit, seg_raw, {"citations": [cit]}, ctx, sqlite_conn=rconn)
            self.assertIn("SUPERCOMMENTARY_OVER_BASE", scored["action_flags"])

    def test_rabbinic_nikud_rules_consonant_lock(self) -> None:
        rules_path = ROOT / "local_db" / "rabbinic_nikud_rules.json"
        doc = json.loads(rules_path.read_text(encoding="utf-8"))
        rule_ids = {r["rule_id"] for r in doc["rules"]}
        for expected in (
            "colloc_kochos_defective",
            "colloc_mitaam_patach",
            "colloc_hamoni_adj",
            "colloc_meolam_kamatz",
            "colloc_shehayu_kamatz",
            "colloc_kinu_trans",
            "colloc_matnas_shamayim",
            "colloc_kavod_garbled",
            "colloc_matnas_construct",
            "colloc_mah_before_shin",
            "colloc_chashach_guttural",
            "colloc_kamah_kamatz",
            "colloc_lifnei_rega",
            "colloc_keteva_segol",
            "colloc_meumah_shva",
        ):
            self.assertIn(expected, rule_ids)
        for rule in doc["rules"]:
            self.assertEqual(
                strip_diacritics(rule["target_pointed"]),
                rule["stem"],
                f"Consonant lock broken on rule {rule['rule_id']}",
            )


if __name__ == "__main__":
    unittest.main()
