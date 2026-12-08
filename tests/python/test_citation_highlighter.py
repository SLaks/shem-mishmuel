#!/usr/bin/env python3
"""Offline unit & schema-validation tests for scripts/citation_highlighter.py and validate_data.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_highlighter as ch  # noqa: E402
import validate_data as vd  # noqa: E402

SCHEMA_PATH = ROOT / "schema" / "maamar.schema.json"


def _minimal_valid_shard(citations: list[dict]) -> dict:
    seg_raw = (
        'פירש"י מעצה עמוקה של אותו צדיק הקבור בחברון וגם '
        'דלבבכם הפירוש שני לבבות יצ"ט ויצה"ר וגם '
        "שאין סומא מוליד סומא ועוד מאמר קצר"
    )
    return {
        "schema_version": "2.0.0",
        "maamar_id": "test-maamar-01",
        "volume_id": "bereishit",
        "section_id": "vayeshev",
        "sequence_in_year": 1,
        "year": {
            "hebrew": 'תרע"א',
            "numeric": 5671,
            "historical_era": "pre_wwi_sochatchov",
            "era_label_he": "סוכטשוב",
        },
        "occasion": {"tags": ["parshas_hashavua"], "label_he": "וישב"},
        "title": {"header_he": "מאמר לדוגמה", "dibur_hamatchil_he": "וישב יעקב"},
        "provenance": {
            "sefaria_ref": "Shem MiShmuel, Vayeshev 1",
            "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Vayeshev.1",
            "source_version_title": "Test",
        },
        "mavo": {
            "summary_he": "סיכום קצר לבדיקה.",
            "opening_anchor": {
                "display_ref_he": "בראשית ל״ז:א׳",
                "sefaria_ref": "Genesis 37:1",
                "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                "focus_quote_he": "וישב יעקב",
            },
            "kushyos": [],
            "core_yesod": {"statement_he": "יסוד קצר.", "intellectual_roots": ["סוכטשוב"]},
            "avodah_takeaway_he": "עבודה קצרה.",
        },
        "segments": [
            {
                "seg_index": 1,
                "sefaria_segment_ref": "Shem MiShmuel, Vayeshev 1:1",
                "discourse_role": "opening_quote",
                "source_raw": seg_raw,
                "source_nikud": seg_raw,
                "rashei_tevos": [
                    {
                        "char_start": seg_raw.index('יצ"ט'),
                        "char_end": seg_raw.index('יצ"ט') + 4,
                        "abbr": 'יצ"ט',
                        "expanded_he": "יצר טוב",
                    },
                    {
                        "char_start": seg_raw.index('ויצה"ר'),
                        "char_end": seg_raw.index('ויצה"ר') + 6,
                        "abbr": 'ויצה"ר',
                        "expanded_he": "ויצר הרע",
                    },
                ],
                "step_he": "ביאור פתיחת המאמר",
            }
        ],
        "citations": citations,
        "parallels": [],
        "theme_memberships": [],
    }


class TestCitationHighlighter(unittest.TestCase):
    def test_find_quoted_spans_gates_and_morphology(self) -> None:
        # Short excerpt skipped
        short_ex = "וַיְכֻלּ֛וּ הַשָּׁמַ֥יִם וְהָאָ֖רֶץ וְכׇל־צְבָאָֽם׃"
        self.assertEqual(ch.find_quoted_spans(short_ex, "ויכלו השמים וגו'", citation_mode="direct_quote"), [])

        # Whole-excerpt quote skipped (>80% coverage)
        sforno_ex = (
            "וַיִּשְׂאוּ בְנֵי יִשְׂרָאֵל. שֶׁהָיוּ צְרִיכִים מִכָּאן וָאֵילָךְ לִהְיוֹתָם עִם בְּנֵי יִשְׂרָאֵל "
            "לְהִשְׂתָּרֵר עִם אֱלֹהִים וְעִם אֲנָשִׁים הַמִּתְקוֹמְמִים בְּלֶכְתָּם עַתָּה אֶל אַדְמַת נֵכָר."
        )
        sforno_anc = (
            "הספורנו בפרשת ויגש מ\"ו פסוק ה' וישאו בני ישראל, שהיו צריכין מכאן ואילך להיותם "
            'עם בני ישראל להשתרר עם אלקים ועם אנשים המתקוממים בלכתם עתה אל אדמת נכר עכ"ל'
        )
        self.assertEqual(ch.find_quoted_spans(sforno_ex, sforno_anc, citation_mode="direct_quote"), [])

        # Jeremiah 2:2 typo (לכחך/לכתך) + maqaf
        jer_ex = (
            "הָלֹ֡ךְ וְֽקָרָ֩אתָ֩ בְאׇזְנֵ֨י יְרוּשָׁלַ֜͏ִם לֵאמֹ֗ר כֹּ֚ה אָמַ֣ר יְהֹוָ֔ה זָכַ֤רְתִּי לָךְ֙ חֶ֣סֶד נְעוּרַ֔יִךְ אַהֲבַ֖ת כְּלוּלֹתָ֑יִךְ לֶכְתֵּ֤ךְ אַֽחֲרַי֙ בַּמִּדְבָּ֔ר בְּאֶ֖רֶץ לֹ֥א זְרוּעָֽה׃"
        )
        jer_sp = ch.find_quoted_spans(
            jer_ex, "זכרתי לך חסד נעוריך אהבת כלילותיך לכחך אחרי במדבר בארץ לא זרועה", citation_mode="direct_quote"
        )
        self.assertEqual(len(jer_sp), 1)
        hit = jer_ex[jer_sp[0][0] : jer_sp[0][1]]
        self.assertTrue(hit.startswith("זָכַ֤רְתִּי"))
        self.assertTrue(hit.endswith("זְרוּעָֽה"))

        # Piotrkow apocopation, parenthetical bridging, Keri/Ketiv brackets
        rashi_ex = "ועשית כל מלאכתך. כְּשֶׁתָּבֹא שַׁבָּת יְהֵא בְעֵינֶיךָ כְּאִלּוּ כָּל מְלַאכְתְּךָ עֲשׂוּיָה, שֶׁלֹּא תְהַרְהֵר אַחַר מְלָאכָה (שם):"
        rashi_sp = ch.find_quoted_spans(rashi_ex, "כל מלאכתך עשוי'", citation_mode="paraphrase")
        self.assertEqual(len(rashi_sp), 1)
        self.assertEqual(rashi_ex[rashi_sp[0][0] : rashi_sp[0][1]], "כָּל מְלַאכְתְּךָ עֲשׂוּיָה")

        ex34 = "נֹצֵ֥ר*(בספרי תימן נֹצֵ֥ר בנו״ן רגילה) חֶ֙סֶד֙ לָאֲלָפִ֔ים נֹשֵׂ֥א עָוֺ֛ן וָפֶ֖שַׁע וְחַטָּאָ֑ה וְנַקֵּה֙ לֹ֣א יְנַקֶּ֔ה פֹּקֵ֣ד ׀ עֲוֺ֣ן אָב֗וֹת עַל־בָּנִים֙"
        ex34_sp = ch.find_quoted_spans(ex34, "נוצר חסד", citation_mode="direct_quote")
        self.assertEqual(len(ex34_sp), 1)
        self.assertTrue(ex34[ex34_sp[0][0] : ex34_sp[0][1]].startswith("נֹצֵ֥ר"))

        esther_ex = "קִיְּמ֣וּ (וקבל) [וְקִבְּל֣וּ] הַיְּהוּדִים֩ ׀ עֲלֵיהֶ֨ם ׀ וְעַל־זַרְעָ֜ם וְעַ֨ל כׇּל־הַנִּלְוִ֤ים עֲלֵיהֶם֙ וְלֹ֣א יַעֲב֔וֹר לִהְי֣וֹת עֹשִׂ֗ים"
        est_sp = ch.find_quoted_spans(esther_ex, "קיימו וקבלו", citation_mode="direct_quote")
        self.assertEqual(len(est_sp), 1)
        self.assertEqual(esther_ex[est_sp[0][0] : est_sp[0][1]], "קִיְּמ֣וּ (וקבל) [וְקִבְּל֣וּ]")

        # Rashei tevos expansion inside activeAnchor offsets
        ber_ex = (
            "חַיָּב אָדָם לְבָרֵךְ עַל הָרָעָה כְּשֵׁם שֶׁהוּא מְבָרֵךְ עַל הַטּוֹבָה, שֶׁנֶּאֱמַר (דברים ו) "
            "וְאָהַבְתָּ אֵת יְיָ אֱלֹהֶיךָ בְּכָל לְבָבְךָ וּבְכָל נַפְשְׁךָ וּבְכָל מְאֹדֶךָ. בְּכָל לְבָבְךָ, "
            "בִּשְׁנֵי יְצָרֶיךָ, בְּיֵצֶר טוֹב וּבְיֵצֶר רָע. וּבְכָל נַפְשְׁךָ, אֲפִלּוּ הוּא נוֹטֵל אֶת נַפְשֶׁךָ."
        )
        rt = [
            {"char_start": 94, "char_end": 98, "abbr": 'יצ"ט', "expanded_he": "יצר טוב"},
            {"char_start": 99, "char_end": 105, "abbr": 'ויצה"ר', "expanded_he": "ויצר הרע"},
        ]
        ber_sp = ch.find_quoted_spans(
            ber_ex,
            'דלבבכם הפירוש שני לבבות יצ"ט ויצה"ר',
            seg_rashei_tevos=rt,
            anchor_start=70,
            anchor_end=105,
            citation_mode="paraphrase",
        )
        self.assertEqual(len(ber_sp), 1)
        self.assertEqual(ber_ex[ber_sp[0][0] : ber_sp[0][1]], "בִּשְׁנֵי יְצָרֶיךָ, בְּיֵצֶר טוֹב וּבְיֵצֶר רָע")

        # Monotonic multi-span Sefer Yetzirah 5:2
        sy_ex = (
            "...ואייר בשנה ויד שמאל בנפש. המליך אות ז' וקשר לו כתר וצר בו תאומים בעולם וסיון בשנה ורגל ימין בנפש. "
            "המליך אות ל' וקשר לו כתר וצר בו מאזנים בעולם ותשרי בשנה וכבד בנפש. "
            "המליך אות ע' וקשר לו כתר וצר בו גדי בעולם וטבת בשנה והמסס בנפש...."
        )
        sy_anc = (
            'בספר יצירה פ"ה מ"י המליך אות ע\' ברוגז וקשר לו כתר וצרפן זה בזה וצר בהם גדי בעולם וטבת בשנה וכבד בנפש זו"נ'
        )
        sy_sp = ch.find_quoted_spans(sy_ex, sy_anc, citation_mode="direct_quote")
        self.assertGreaterEqual(len(sy_sp), 1)
        joined = " ".join(sy_ex[s:e] for s, e in sy_sp)
        self.assertIn("המליך אות ע'", joined)
        self.assertNotIn("מאזנים", joined)

        # False-positive defense & trailing dangling word trimming
        ran_ex = (
            "שתי נרות מזרחיים דולקין מדשן את המזרחי ומניח את המערבי דולק שממנו מדליק את המנורה בין הערבים "
            "מצאו שכבה מדשנו ומדליקו ממזבח העולה, והילכך לעולם נר מערבי דולק להדליק ממנו האחרים."
        )
        self.assertEqual(
            ch.find_quoted_spans(ran_ex, "מדברי הר\"ן הי' דולק והולך לעולם", citation_mode="paraphrase"), []
        )
        shab_ex = (
            "תָּנוּ רַבָּנַן: מִצְוַת חֲנוּכָּה נֵר אִישׁ וּבֵיתוֹ... אָמַר עוּלָּא: פְּלִיגִי בַּהּ תְּרֵי אָמוֹרָאֵי בְּמַעְרְבָא, "
            "חַד אָמַר טַעְמָא דְּבֵית שַׁמַּאי כְּנֶגֶד פָּרֵי הַחַג, וְטַעְמָא דְּבֵית הִלֵּל דְּמַעֲלִין בַּקֹּדֶשׁ וְאֵין"
        )
        shab_sp = ch.find_quoted_spans(
            shab_ex,
            'דטעמא דב"ש כנגד פרי החג, וטעמא דב"ה משום דמעלין בקודש ואין מורידין',
            citation_mode="composite_quote",
        )
        self.assertTrue(shab_sp)
        self.assertFalse(shab_ex[shab_sp[-1][0] : shab_sp[-1][1]].endswith("וְאֵין"))

    def test_find_diyuk_span_upgrades(self) -> None:
        gen_ex = "וַיְכֻלּ֛וּ הַשָּׁמַ֥יִם וְהָאָ֖רֶץ וְכׇל־צְבָאָֽם׃"
        d1 = ch.find_diyuk_span(gen_ex, "ויכלו מלשון התכללות")
        assert d1 is not None
        self.assertEqual(gen_ex[d1[0] : d1[1]], "וַיְכֻלּ֛וּ")

        rashi_ex = "מעמק חברון. וַהֲלֹא חֶבְרוֹן בָּהָר, אֶלָּא מֵעֵצָה עֲמֻקָּה שֶׁל אוֹתוֹ צַדִּיק"
        d2 = ch.find_diyuk_span(rashi_ex, "לשון עצה העמוקה")
        assert d2 is not None
        self.assertEqual(rashi_ex[d2[0] : d2[1]], "מֵעֵצָה עֲמֻקָּה")

        sof_ex = "וכל שמונת ימי חנוכה הנרות האלו קודש ואין לנו רשות להשתמש בהן"
        d3 = ch.find_diyuk_span(sof_ex, "קודש ולא קדושים")
        assert d3 is not None
        self.assertEqual(sof_ex[d3[0] : d3[1]], "קודש")

        sa_ex = 'בכ"ה בכסליו (מתחילים) שמונת ימי חנוכה ואסורים בהספד ותענית'
        d4 = ch.find_diyuk_span(sa_ex, "תוספת תיבת מתחילין")
        assert d4 is not None
        self.assertEqual(sa_ex[d4[0] : d4[1]], "מתחילים")

        # Word boundary must prevent matching 'נס' inside 'נכנס', while catching standalone 'נֵ֔ס' after maqaf
        isa_ex = "נִכְנַס אֶל הָעִיר וְעַל הַר־נִשְׁפֶּה שְֽׂאוּ־נֵ֔ס הָרִ֥ימוּ ק֖וֹל"
        d5 = ch.find_diyuk_span(isa_ex, "נס לשון הגבהה")
        assert d5 is not None
        self.assertEqual(isa_ex[d5[0] : d5[1]], "נֵ֔ס")

        # Proximity preference when diyuk word appears multiple times
        dup_ex = "וְאָמַר לוֹ זֶה נֵס רִאשׁוֹן... וּמִפְּנֵי מָה כָּתַב נֵס שֵׁנִי כְּדֵי לְהוֹדִיעַ עִקַּר הַנֵּס"
        q_sp = [[dup_ex.index("כְּדֵי"), dup_ex.index("הַנֵּס") + 6]]
        d6 = ch.find_diyuk_span(dup_ex, "נס לשון", quote_spans=q_sp)
        assert d6 is not None
        self.assertGreater(d6[0], dup_ex.index("כְּדֵי") - 1)

    def test_overrides_fingerprint_and_validation(self) -> None:
        ex = (
            "הִנֵּה פַּרְשַׁנְתָּא דִקְרָא הָכִי הוּא שֶׁכָּל עִנְיַן הַגָּלוּת הָיָה לְטוֹבַת יִשְׂרָאֵל "
            "כְּדֵי שֶׁיִּזְכּוּ לִמְעַט מִן הָאוֹר הַגָּנוּז בְּתוֹךְ הַחֹשֶׁךְ וְלֹא יִשְׁתַּקְּעוּ שָׁם לְעוֹלָם."
        )
        fp = ch.excerpt_fingerprint(ex)
        sub = "כְּדֵי שֶׁיִּזְכּוּ לִמְעַט מִן הָאוֹר"

        # Valid verbatim substring resolves cleanly
        sp, errs = ch.resolve_substrings_to_spans(ex, [sub])
        self.assertEqual(errs, [])
        self.assertEqual(sp, [[ex.index(sub), ex.index(sub) + len(sub)]])

        # Hallucinated substring rejected
        sp_bad, errs_bad = ch.resolve_substrings_to_spans(ex, ["טקסט שאינו קיים במקור"])
        self.assertEqual(sp_bad, [])
        self.assertTrue(errs_bad)

        # Whole-excerpt LLM override rejected
        sp_all, errs_all = ch.resolve_substrings_to_spans(ex, [ex])
        self.assertEqual(sp_all, [])
        self.assertTrue(any("whole_excerpt_coverage" in e for e in errs_all))

        # Stale fingerprint ignored on annotate_citation; matching fingerprint applied
        diyuk_check: dict[str, Any] = {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False}
        cit: dict[str, Any] = {
            "citation_id": "cit-ov-1",
            "seg_index": 1,
            "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": 'פירש"י מעצה עמוקה'},
            "category": "rishonim",
            "citation_mode": "paraphrase",
            "usage_role": "supporting_illustration",
            "display_ref_he": "רש״י",
            "sefaria_ref": "Rashi on Genesis 37:14:1",
            "sefaria_url": "https://www.sefaria.org/Rashi_on_Genesis.37.14.1",
            "canonical_excerpt_he": ex,
            "source_text_available": True,
            "source_provider": "sefaria",
            "source_license": "Public Domain",
            "diyuk_check": diyuk_check,
            "verification": {
                "status": "verified_paraphrase",
                "method": "context_free_verifier_agent",
                "confidence": 0.9,
                "audit_id": "aud-1",
            },
        }
        stale_ov = {
            "entries": {"test-maamar-01::cit-ov-1::0": {"excerpt_sha256": "000000000000", "quote_substrings": [sub]}}
        }
        ch.annotate_citation(cit, None, maamar_id="test-maamar-01", overrides=stale_ov)
        self.assertNotIn("quote_spans", cit)

        good_ov = {"entries": {"test-maamar-01::cit-ov-1::0": {"excerpt_sha256": fp, "quote_substrings": [sub]}}}
        ch.annotate_citation(cit, None, maamar_id="test-maamar-01", overrides=good_ov)
        self.assertEqual(cit["quote_spans"], sp)

        # Validate annotated shard against real maamar.schema.json + validate_data span helper
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        shard = _minimal_valid_shard([cit])
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(shard, schema, schema, "maamar", errs)
        self.assertEqual(errs.errors, [])

        # Unavailable citation strips stale highlight spans
        cit["source_text_available"] = False
        cit["source_provider"] = "unavailable"
        cit["canonical_excerpt_he"] = ""
        cit["sefaria_url"] = ""
        cit["diyuk_check"]["diyuk_span"] = [0, 3]
        self.assertTrue(ch.annotate_citation(cit, None, maamar_id="test-maamar-01", overrides=good_ov))
        self.assertNotIn("quote_spans", cit)
        self.assertNotIn("diyuk_span", cit["diyuk_check"])

        # validate_data._validate_excerpt_spans flags out-of-bounds and overlapping spans
        bad_errs = vd.ValidationErrorList()
        vd._validate_excerpt_spans([[0, 5], [3, 8], [10, 9999]], ex, "test.cit", "quote_spans", bad_errs)
        self.assertEqual(len(bad_errs.errors), 2)

    def test_prepare_and_merge_llm_batches_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            maamar_dir = tmp_path / "data" / "maamarim" / "vayeshev"
            maamar_dir.mkdir(parents=True)
            run_dir = tmp_path / "run"
            ov_path = tmp_path / "overrides.json"
            issues_path = tmp_path / "issues.jsonl"

            ex_par = (
                "הִנֵּה מְפֹרָשׁ בַּמִּדְרָשׁ רַבָּה שֶׁבְּשָׁעָה שֶׁהַצַּדִּיק מִתְעוֹרֵר לַעֲבוֹדַת הַבּוֹרֵא "
                "בִּמְסִירַת נֶפֶשׁ גְּמוּרָה נִמְשָׁךְ אוֹר עֶלְיוֹן לְכָל הָעוֹלָמוֹת וּמְאִירִים הַדְּרָכִים."
            )
            cit: dict[str, Any] = {
                "citation_id": "cit-p-1",
                "seg_index": 1,
                "source_anchor": {"char_start": 68, "char_end": 91, "exact_text": "שאין סומא מוליד סומא"},
                "category": "midrash_aggadah",
                "citation_mode": "paraphrase",
                "usage_role": "supporting_illustration",
                "display_ref_he": "בראשית רבה",
                "sefaria_ref": "Bereshit Rabbah 1:1",
                "sefaria_url": "https://www.sefaria.org/Bereshit_Rabbah.1.1",
                "canonical_excerpt_he": ex_par,
                "source_text_available": True,
                "source_provider": "sefaria",
                "source_license": "Public Domain",
                "diyuk_check": {
                    "has_verbal_diyuk": True,
                    "diyuk_phrase_he": "ביטוי מיוחד",
                    "diyuk_phrase_in_sefaria": True,
                },
                "verification": {
                    "status": "verified_paraphrase",
                    "method": "context_free_verifier_agent",
                    "confidence": 0.9,
                    "audit_id": "aud-1",
                },
            }
            shard_path = maamar_dir / "test-maamar-01.json"
            shard_path.write_text(json.dumps(_minimal_valid_shard([cit]), ensure_ascii=False), encoding="utf-8")

            prep = ch.prepare_llm_batches(run_dir=run_dir, maamarim_dir=maamar_dir, overrides_path=ov_path)
            self.assertEqual(prep["total_items"], 1)
            self.assertEqual(prep["batch_count"], 1)
            batch_file = run_dir / "hlbatch_001.json"
            self.assertLess(batch_file.stat().st_size, 46_080)
            batch_items = json.loads(batch_file.read_text(encoding="utf-8"))

            out_rows = [
                {
                    "key": batch_items[0]["key"],
                    "excerpt_sha256": batch_items[0]["excerpt_sha256"],
                    "quote_substrings": ["נִמְשָׁךְ אוֹר עֶלְיוֹן לְכָל הָעוֹלָמוֹת"],
                    "diyuk_substring": "בִּמְסִירַת נֶפֶשׁ",
                }
            ]
            (run_dir / "hlout_001.json").write_text(json.dumps(out_rows, ensure_ascii=False), encoding="utf-8")
            merged = ch.merge_llm_batches(
                run_dir=run_dir, maamarim_dir=maamar_dir, overrides_path=ov_path, issues_path=issues_path
            )
            self.assertEqual(merged["accepted_quotes"], 1)
            self.assertEqual(merged["accepted_diyuks"], 1)

            applied = ch.apply_corpus(maamarim_dir=maamar_dir, overrides_path=ov_path)
            self.assertEqual(applied["prim_with_q"], 1)
            self.assertEqual(applied["diyuk_with_span"], 1)

            updated_shard = json.loads(shard_path.read_text(encoding="utf-8"))
            self.assertIn("quote_spans", updated_shard["citations"][0])
            self.assertIn("diyuk_span", updated_shard["citations"][0]["diyuk_check"])


if __name__ == "__main__":
    unittest.main()
