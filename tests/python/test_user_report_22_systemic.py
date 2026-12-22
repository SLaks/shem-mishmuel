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

    def test_universal_nikud_valency_laws_without_word_rules(self) -> None:
        # 1. Post-`של` inseparable-preposition `בְּ-` veto (with empty declarative rules)
        raw1 = ["דבר", "של", "בטלה"]
        out1 = ["דָּבָר", "שֶׁל", "בְּטָלֶה"]
        rnh.apply_collocation_guardrails(
            raw_words=raw1,
            all_opts=[[], [], ["בְּטָלֶה", "בַּטָּלָה"]],
            choices=out1,
            layer_tags=["dicta", "dicta", "dicta"],
            rules=[],
            learned_bigrams=[],
            learned_malformed={},
            learned_canonicals={},
        )
        self.assertEqual(out1[2], "בַּטָּלָה")

        # 2. 3pl past verb (`-וּ`) over 3ms possessed noun (`-וֹ`) before `את`
        raw2 = ["סמכו", "את", "ידיהם"]
        out2 = ["סְמָכוֹ", "אֶת", "יְדֵיהֶם"]
        rnh.apply_collocation_guardrails(
            raw_words=raw2,
            all_opts=[["סְמָכוֹ", "סָמְכוּ"], [], []],
            choices=out2,
            layer_tags=["dicta", "dicta", "dicta"],
            rules=[],
            learned_bigrams=[],
            learned_malformed={},
            learned_canonicals={},
        )
        self.assertEqual(out2[0], "סָמְכוּ")

        # 3. Geresh-abbreviation stem guard (`בְּאֵד'` -> `בְּאַד'`)
        raw3 = ["ונקרא", "באד'"]
        out3 = ["וְנִקְרָא", "בְּאֵד'"]
        rnh.apply_collocation_guardrails(
            raw_words=raw3,
            all_opts=[[], []],
            choices=out3,
            layer_tags=["dicta", "dicta"],
            rules=[],
            learned_bigrams=[],
            learned_malformed={},
            learned_canonicals={},
        )
        self.assertEqual(out3[1], "בְּאַד'")

    def test_minority_vocalization_miner_learns_rare_dicta_glitch(self) -> None:
        import json
        import tempfile

        from smlib.adaptive_learning import AdaptiveLearningStore, mine_corpus_nikud_consensus

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            shards_dir = td_p / "shards"
            shards_dir.mkdir()
            # 100 dominant `בִּמְקוֹם` + context-free phonologically impossible `בְּמְקוֹם` across 2 shards
            # plus rare but phonologically legal `כְּאֵלָו` (must NOT auto-promote via corpus_minority)
            for idx in range(5):
                toks = ["בִּמְקוֹם"] * 20 + (["בְּמְקוֹם", "כְּאֵלָו"] if idx < 2 else ["כְּאִלּוּ"] * 20)
                doc = {
                    "maamar_id": f"test-m-{idx}",
                    "segments": [{"seg_index": 1, "source_nikud": " ".join(toks)}],
                }
                (shards_dir / f"test-m-{idx}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            store = AdaptiveLearningStore.load(td_p / "learning.json")
            res = mine_corpus_nikud_consensus(shards_dir, store, excluded_stems=set(), run_id="test_min_run")
            self.assertEqual(res["minority_recorded"], 0)
            self.assertGreaterEqual(res["malformed_promoted"], 1)

    def test_syntactic_indirect_paraphrase_detector(self) -> None:
        from smlib.editorial_sync import is_syntactic_indirect_paraphrase

        self.assertTrue(
            is_syntactic_indirect_paraphrase(
                "עד שמת יוסף וכל אחיו וכל הדור ההוא",
                "וַיָּ֤מׇת יוֹסֵף֙ וְכׇל־אֶחָ֔יו וְכֹ֖ל הַדּ֥וֹר הַהֽוּא׃",
            )
        )
        self.assertFalse(
            is_syntactic_indirect_paraphrase(
                "וימת יוסף וכל אחיו וכל הדור ההוא",
                "וַיָּ֤מׇת יוֹסֵף֙ וְכׇל־אֶחָ֔יו וְכֹ֖ל הַדּ֥וֹר הַהֽוּא׃",
            )
        )

    def test_range_stitching_and_multisegment_tanach_expansion(self) -> None:
        with contextlib.closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
            conn.executemany(
                "INSERT INTO segments (sefaria_ref, he_text) VALUES (?, ?)",
                [
                    ("Exodus 1:6", "וַיָּמׇת יוֹסֵף וְכׇל אֶחָיו וְכֹל הַדּוֹר הַהוּא"),
                    ("Exodus 1:7", "וּבְנֵי יִשְׂרָאֵל פָּרוּ וַיִּשְׁרְצוּ וַיִּרְבּוּ וַיַּעַצְמוּ בִּמְאֹד מְאֹד"),
                ],
            )
            cur = conn.cursor()
            stitched = ccb._fetch_full_source_text({"sefaria_ref": "Exodus 1:6-7"}, cur)
            self.assertIn("וַיָּמׇת יוֹסֵף", stitched)
            self.assertIn("פָּרוּ וַיִּשְׁרְצוּ", stitched)

            doc = {
                "citations": [
                    {
                        "category": "tanach",
                        "sefaria_ref": "Exodus 1:6",
                        "source_anchor": {
                            "exact_text": "וימת יוסף וכל אחיו וכל הדור ההוא ובני ישראל פרו וישרצו וירבו ויעצמו"
                        },
                    }
                ]
            }
            changed = ccb.expand_multisegment_citations(doc, cur)
            self.assertTrue(changed)
            self.assertEqual(doc["citations"][0]["sefaria_ref"], "Exodus 1:6-7")

    def test_intrasegment_verse_reuse_consolidation(self) -> None:
        with contextlib.closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
            conn.execute(
                "INSERT INTO segments (sefaria_ref, he_text) VALUES (?, ?)",
                ("Exodus 10:1", "וַיֹּאמֶר ה' אֶל מֹשֶׁה בֹּא אֶל פַּרְעֹה כִּי אֲנִי הִכְבַּדְתִּי אֶת לִבּוֹ"),
            )
            raw = "בא אל פרעה כי אני הכבדתי את לבו, ואחר כך השיב לו כי אני הכבדתי את לבו וגו'"
            cs1 = raw.index("בא אל פרעה")
            cs2 = raw.rindex("כי אני הכבדתי")
            doc = {
                "segments": [{"seg_index": 1, "source_raw": raw}],
                "citations": [
                    {
                        "citation_id": "c1",
                        "seg_index": 1,
                        "category": "tanach",
                        "sefaria_ref": "Exodus 10:1",
                        "display_ref_he": "שמות י׳:א׳",
                        "source_anchor": {"char_start": cs1, "char_end": cs1 + 31, "exact_text": raw[cs1 : cs1 + 31]},
                        "canonical_excerpt_he": "וַיֹּאמֶר ה' אֶל מֹשֶׁה בֹּא אֶל פַּרְעֹה כִּי אֲנִי הִכְבַּדְתִּי אֶת לִבּוֹ",
                    },
                    {
                        "citation_id": "c2",
                        "seg_index": 1,
                        "category": "midrash_aggadah",
                        "sefaria_ref": "Shemot Rabbah 13:3",
                        "display_ref_he": "שמות רבה י״ג:ג׳",
                        "source_anchor": {"char_start": cs2, "char_end": len(raw), "exact_text": raw[cs2:]},
                        "canonical_excerpt_he": "שנאמר כי אני הכבדתי את לבו",
                    },
                ],
            }
            changed = ccb.consolidate_intrasegment_verse_reuses(doc, conn.cursor())
            self.assertTrue(changed)
            self.assertEqual(doc["citations"][1]["sefaria_ref"], "Exodus 10:1")

    def test_chazal_cue_ceiling_and_verse_masked_context(self) -> None:
        from smlib.citation_scorer import compute_verse_masked_context_score

        raw = 'היתכן שלצדיקים השבטים קדושי עליון שהקב"ה כרת עמם ברית כאמרם ז"ל בפסוק וזכרתי להם ברית ראשונים'
        cs = raw.index("וזכרתי")
        ce = len(raw)
        sifra_txt = "ומנין שהברית כרותה לשבטים שנאמר וזכרתי להם ברית ראשונים מלמד שהברית כרותה לשבטים"
        bahya_txt = "וזכרתי להם ברית ראשונים אחר שהזכיר שלש בריתות בעליונים יזכיר עתה שנים בתחתונים דורות יוצאי מצרים"
        ov_sifra, cnt_s = compute_verse_masked_context_score(raw, cs, ce, sifra_txt)
        ov_bahya, _cnt_b = compute_verse_masked_context_score(raw, cs, ce, bahya_txt)
        self.assertGreaterEqual(cnt_s, 3)
        self.assertGreater(ov_sifra, ov_bahya)
        self.assertEqual(ov_bahya, 0.0)

    def test_parallel_thesis_relevance_gate(self) -> None:
        import tempfile

        from smlib.adaptive_learning import AdaptiveLearningStore
        from smlib.citation_matcher import check_parallel_thesis_relevance

        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "learning.json")
            yesod = "יוסף הוא שטנו של עשו ועמלק המתנגד לאחדות השם ולגילוי שם הויה לעתיד לבוא"
            irrelevant_par = {
                "sefaria_ref": "Siftei Chakhamim, Genesis 46:29:3",
                "relationship_type": "halachic_bridge",
                "footnote_he": "השפתי חכמים מבאר מדוע נפל אחר פסוק ראשון ונפטר משום כיבוד אב",
                "one_line_note_he": "גדר הפסק בקריאת שמע ופטור עוסק במצוה",
            }
            ok, reason = check_parallel_thesis_relevance(
                irrelevant_par, yesod, maamar_id="vayigash-5673-05", store=store
            )
            self.assertFalse(ok)
            self.assertEqual(reason, "anchor_only_supercommentary_detour")

    def test_emit_canaries_from_report_synthesizes_and_verifies(self) -> None:
        import json
        import tempfile

        import ingest_user_report as iur

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            shards_dir = td_p / "maamarim" / "vayeshev"
            shards_dir.mkdir(parents=True)
            shard = {
                "maamar_id": "vayeshev-test-01",
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "אך במה שהוציא מפיו דיבור של בטלה",
                        "source_nikud": "אֵךְ בְּמַה שֶׁהוֹצִיא מִפִּיו דִּיבּוּר שֶׁל בְּטָלֶה",
                    }
                ],
                "citations": [],
                "parallels": [],
            }
            (shards_dir / "vayeshev-test-01.json").write_text(json.dumps(shard, ensure_ascii=False), encoding="utf-8")
            rep = td_p / "report.md"
            rep.write_text(
                "1. **[nikud]** `vayeshev-test-01` · Segment 1 (test)\n   - Selected text: `אֵךְ`\n",
                encoding="utf-8",
            )
            can_p = td_p / "canaries.json"
            out = iur.emit_canaries_from_report(
                rep,
                canaries_path=can_p,
                shards_dir=td_p / "maamarim",
                learning_path=td_p / "learning.json",
                sqlite_path=td_p / "empty.sqlite",
            )
            self.assertEqual(out["added"], 1)
            ver = iur.verify_never_forget_canaries(
                canaries_path=can_p,
                learning_path=td_p / "learning.json",
                sqlite_path=td_p / "empty.sqlite",
            )
            self.assertEqual(ver["passed"], 1)
            self.assertEqual(ver["failed"], [])


if __name__ == "__main__":
    unittest.main()
