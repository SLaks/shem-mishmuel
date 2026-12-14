"""Offline regression tests for multi-dimensional citation accuracy scoring and bug-class prevention."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
import repair_nikud_and_homographs as rnh  # noqa: E402
from smlib import adaptive_learning as al  # noqa: E402
from smlib import chronology as chron  # noqa: E402
from smlib import citation_matcher as cm  # noqa: E402
from smlib import citation_scorer as cs_mod  # noqa: E402
from smlib.hebrew_text import strip_diacritics  # noqa: E402


def _make_ctx() -> cs_mod.CitationCorpusContext:
    segs = {
        "Zohar, Emor 1:3": {
            "sefaria_ref": "Zohar, Emor 1:3",
            "category": "zohar_kabbalah",
            "he_text": "אמור אל הכהנים בני אהרן ויאמר רבי יהודה מה רב טובך אשר צפנת ליראיך ההוא נהורא עילאה דאקרי טוב וירא אלהים את האור כי טוב",
            "he_consonants": "",
            "he_ref": "זוהר הקדוש, אמור א:ג",
        },
        "Zohar, Ki Teitzei 4:4": {
            "sefaria_ref": "Zohar, Ki Teitzei 4:4",
            "category": "zohar_kabbalah",
            "he_text": "ואית לקבלה מלכות דבריאה ואיהי נערה דמטרוניתא משמשא דילה אני ה' הוא שמי",
            "he_consonants": "",
            "he_ref": "זוהר הקדוש, כי תצא ד:ד",
        },
        "Ohr HaChammah on Zohar 1:113:16": {
            "sefaria_ref": "Ohr HaChammah on Zohar 1:113:16",
            "category": "zohar_kabbalah",
            "he_text": 'כי סאיב מקדשא ר"ל כי יש יכולת בנחש ליכנס אל הקדש לקטרג',
            "he_consonants": "",
            "he_ref": "אור החמה על הזוהר א:קיג:טז",
        },
        "Rashi on Megillah 5b:8:2": {
            "sefaria_ref": "Rashi on Megillah 5b:8:2",
            "category": "rishonim",
            "he_text": "דקא קשיא לך יום טוב שאסור בעשיית מלאכה ההוא קרא דכתיב שמחה ומשתה",
            "he_consonants": "",
            "he_ref": 'רש"י על מגילה ה ע"ב',
        },
        "Tosafot on Chagigah 25a:10:1": {
            "sefaria_ref": "Tosafot on Chagigah 25a:10:1",
            "category": "rishonim",
            "he_text": "מצינו לשון נקבה אנר נר חנוכה כבתה אין זקוק לה",
            "he_consonants": "",
            "he_ref": 'תוספות על חגיגה כה ע"א',
        },
        "Tractate Soferim 20:6": {
            "sefaria_ref": "Tractate Soferim 20:6",
            "category": "bavli",
            "he_text": "ואומר הנרות האלו אנו מדליקין על הישועות ועל הניסים וכל מצות שמונת ימי חנוכה הנרות האלו קודש ואין לנו רשות להשתמש בהן",
            "he_consonants": "",
            "he_ref": "מסכת סופרים כ:ו",
        },
        "Peri Tzadik, Chanukah 9:1": {
            "sefaria_ref": "Peri Tzadik, Chanukah 9:1",
            "category": "acharonim_chassidus",
            "he_text": 'ולא לגוף כלל וביוהכ"פ אין בו מצות שמחה כלל כי השמחה היא במצוה',
            "he_consonants": "",
            "he_ref": "פרי צדיק, חנוכה ט:א",
        },
        "Bereshit Rabbah 91:1": {
            "sefaria_ref": "Bereshit Rabbah 91:1",
            "category": "midrash_aggadah",
            "he_text": "הן יהרוס ולא יבנה משהרס הקדוש ברוך הוא עצתן של שבטים עוד לא נבנה",
            "he_consonants": "",
            "he_ref": "בראשית רבה צא:א",
        },
        "Rashi on Shabbat 21b:10:3": {
            "sefaria_ref": "Rashi on Shabbat 21b:10:3",
            "category": "rishonim",
            "he_text": "עשאום ימים טובים בהלל והודאה לא שאסורין במלאכה שלא נקבעו אלא לקרות הלל ולומר על הנסים",
            "he_consonants": "",
            "he_ref": 'רש"י על שבת כא ע"ב',
        },
        "Mishnah Rosh Hashanah 4:2": {
            "sefaria_ref": "Mishnah Rosh Hashanah 4:2",
            "category": "mishnah_tosefta",
            "he_text": "ועוד זאת היתה ירושלים יתירה על יבנה",
            "he_consonants": "",
            "he_ref": "משנה ראש השנה ד:ב",
        },
    }
    token_df = {
        "טוב": 12000,
        "אור": 9000,
        "חנוכ": 250,
        "נר": 400,
        "סוכ": 300,
        "מלאכ": 3500,
        "קדש": 8000,
        "עצתן": 12,
        "שבט": 600,
        "גופ": 3000,
        "שמח": 3500,
        "מצו": 9000,
        "ירושלמ": 400,
        "יבנ": 120,
    }
    return cs_mod.CitationCorpusContext(
        segments_by_ref=segs,
        token_df=token_df,
        total_docs=100_000,
        zohar_max_chapters={"Ki Teitzei": 30, "Emor": 24},
    )


class CitationScorerAndPreventionTests(unittest.TestCase):
    def test_supercommentary_chronology_tiers_updated(self) -> None:
        t_ohr, y_ohr = chron.classify_witness_chronology("Ohr HaChammah on Zohar 1:113:16", "zohar_kabbalah")
        self.assertGreaterEqual(t_ohr, chron.TIER_EARLY_ACHARONIM)
        self.assertEqual(y_ohr, 1643)
        t_pt, y_pt = chron.classify_witness_chronology("Peri Tzadik, Chanukah 9:1", "acharonim_chassidus")
        self.assertEqual(t_pt, chron.TIER_LATE_ACHARONIM)
        self.assertEqual(y_pt, 1900)

    def test_scorer_flags_all_known_error_classes_and_passes_valid_controls(self) -> None:
        ctx = _make_ctx()
        doc = {"maamar_id": "test-5672-04", "title": {"header_he": "חנוכה"}, "mavo": {"summary_he": "נס חנוכה"}}

        # 1. Off-topic Zohar Emor 1:3 (claims Yom Tov light, target omits Yom Tov)
        raw1 = 'בזוה"ק פרשת אמור משמע דביו"ט מאיר אור הנברא ביום הראשון שנגנז לצדיקים דכתיב בו כי טוב'
        cit1 = {
            "citation_id": "cit-1",
            "seg_index": 2,
            "source_anchor": {"char_start": 0, "char_end": len(raw1), "exact_text": raw1},
            "category": "zohar_kabbalah",
            "citation_mode": "paraphrase",
            "display_ref_he": "זוהר הקדוש, אמור א:ג",
            "sefaria_ref": "Zohar, Emor 1:3",
            "source_text_available": True,
            "verification": {
                "status": "verified_exact",
                "method": "deterministic_ngram",
                "confidence": 0.95,
                "audit_id": "a1",
            },
        }
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as _sc_con:
            s1 = cs_mod.score_citation(cit1, raw1, doc, ctx, seg_cits=[cit1], sqlite_conn=_sc_con)
            self.assertEqual(s1["triage_tier"], "escalate")
            self.assertFalse(cs_mod.should_auto_accept(cit1, s1)[0])

            # 2. Parsha position mismatch (`סוף תצא` -> 4:4 out of 30)
            raw2 = 'ועיין זוה"ק סוף תצא'
            cit2 = {
                "citation_id": "cit-2",
                "seg_index": 2,
                "source_anchor": {"char_start": 6, "char_end": len(raw2), "exact_text": 'זוה"ק סוף תצא'},
                "category": "zohar_kabbalah",
                "citation_mode": "explicit_locus",
                "display_ref_he": "זוהר הקדוש, כי תצא ד:ד",
                "sefaria_ref": "Zohar, Ki Teitzei 4:4",
                "source_text_available": True,
                "verification": {
                    "status": "verified_exact",
                    "method": "deterministic_ngram",
                    "confidence": 0.95,
                    "audit_id": "a2",
                },
            }
            s2 = cs_mod.score_citation(cit2, raw2, doc, ctx, seg_cits=[cit2], sqlite_conn=_sc_con)
            self.assertIn("PARSHA_POSITION_MISMATCH", s2["action_flags"])
            self.assertEqual(s2["triage_tier"], "escalate")

            # 3. Supercommentary over base work (`Ohr HaChammah` when `כבזוה"ק` cued)
            raw3 = "קודש דהוא מלה בגרמי' לבין קדוש שפירושו שנמשך עליו קדושה מקודש כבזוה\"ק"
            cit3 = {
                "citation_id": "cit-3",
                "seg_index": 2,
                "source_anchor": {"char_start": 0, "char_end": len(raw3), "exact_text": raw3},
                "category": "zohar_kabbalah",
                "citation_mode": "paraphrase",
                "display_ref_he": "אור החמה על הזוהר א:קיג:טז",
                "sefaria_ref": "Ohr HaChammah on Zohar 1:113:16",
                "source_text_available": True,
                "verification": {
                    "status": "verified_girsa_variant",
                    "method": "context_free_verifier_agent",
                    "confidence": 0.89,
                    "audit_id": "a3",
                },
            }
            s3 = cs_mod.score_citation(cit3, raw3, doc, ctx, seg_cits=[cit3], sqlite_conn=_sc_con)
            self.assertIn("SUPERCOMMENTARY_OVER_BASE", s3["action_flags"])
            self.assertLess(s3["dimensions"]["work_authority_match"], 0.40)

            # 4. Context tractate conflict (`Rashi on Megillah 5b` immediately after `Shabbat 21b:10`)
            raw4 = 'עשאום ימים טובים בהלל והודאה פירש"י לא שאסור בעשיית מלאכה'
            c_bavli = {
                "citation_id": "cit-b",
                "seg_index": 2,
                "source_anchor": {"char_start": 0, "char_end": 28, "exact_text": "עשאום ימים טובים בהלל והודאה"},
                "category": "bavli",
                "sefaria_ref": "Shabbat 21b:10",
            }
            cit4 = {
                "citation_id": "cit-4",
                "seg_index": 2,
                "source_anchor": {
                    "char_start": 29,
                    "char_end": len(raw4),
                    "exact_text": 'פירש"י לא שאסור בעשיית מלאכה',
                },
                "category": "rishonim",
                "citation_mode": "paraphrase",
                "display_ref_he": 'רש"י על מגילה ה ע"ב',
                "sefaria_ref": "Rashi on Megillah 5b:8:2",
                "source_text_available": True,
                "verification": {
                    "status": "verified_paraphrase",
                    "method": "context_free_verifier_agent",
                    "confidence": 0.9,
                    "audit_id": "a4",
                },
            }
            s4 = cs_mod.score_citation(cit4, raw4, doc, ctx, seg_cits=[c_bavli, cit4], sqlite_conn=_sc_con)
            self.assertIn("CONTEXT_TRACTATE_CONFLICT", s4["action_flags"])
            self.assertLess(s4["dimensions"]["surrounding_context"], 0.35)

            # 5. Liturgical wording conflict (`Tractate Soferim 20:6` with prayer wording divergence)
            raw5 = "וזה שאנו אומרים הנרות הללו קודש הם"
            cit5 = {
                "citation_id": "cit-5",
                "seg_index": 2,
                "source_anchor": {"char_start": 16, "char_end": len(raw5), "exact_text": "הנרות הללו קודש הם"},
                "category": "bavli",
                "citation_mode": "direct_quote",
                "display_ref_he": "מסכת סופרים כ:ו",
                "sefaria_ref": "Tractate Soferim 20:6",
                "source_text_available": True,
                "diyuk_check": {
                    "has_verbal_diyuk": True,
                    "diyuk_phrase_in_sefaria": True,
                    "girsa_variant_note_he": "בשונה מנוסח התפילה",
                },
                "verification": {
                    "status": "verified_girsa_variant",
                    "method": "context_free_verifier_agent",
                    "confidence": 0.89,
                    "audit_id": "a5",
                },
            }
            s5 = cs_mod.score_citation(cit5, raw5, doc, ctx, seg_cits=[cit5], sqlite_conn=_sc_con)
            self.assertIn("LITURGY_VARIANT_CONFLICT", s5["action_flags"])

            # 6. Unattributed late concurrency + clause-crossing span (`Peri Tzadik`)
            raw6 = 'שהיא נעלמה בתוך הגוף, וע"כ אין בו מצות שמחה'
            cit6 = {
                "citation_id": "cit-6",
                "seg_index": 3,
                "source_anchor": {"char_start": 16, "char_end": len(raw6), "exact_text": 'הגוף, וע"כ אין בו מצות שמחה'},
                "category": "acharonim_chassidus",
                "citation_mode": "direct_quote",
                "display_ref_he": "פרי צדיק, חנוכה ט:א",
                "sefaria_ref": "Peri Tzadik, Chanukah 9:1",
                "source_text_available": True,
                "verification": {
                    "status": "verified_exact",
                    "method": "deterministic_ngram",
                    "confidence": 0.85,
                    "audit_id": "a6",
                },
            }
            s6 = cs_mod.score_citation(cit6, raw6, doc, ctx, seg_cits=[cit6], sqlite_conn=_sc_con)
            self.assertIn("UNATTRIBUTED_LATE_CONCURRENCY", s6["action_flags"])
            self.assertIn("CLAUSE_CROSSING_SPAN", s6["action_flags"])
            self.assertLess(s6["dimensions"]["chronological_plausibility"], 0.25)

            # 7. Truncated quote edge (`הקב"ה עצתן של שבטים עוד לא` missing `משהרס` and `נבנית`)
            raw7 = 'במדרש הן יהרוס ולא יבנה משהרס הקב"ה עצתן של שבטים עוד לא נבנית'
            cit7 = {
                "citation_id": "cit-7",
                "seg_index": 2,
                "source_anchor": {"char_start": 30, "char_end": 56, "exact_text": 'הקב"ה עצתן של שבטים עוד לא'},
                "category": "midrash_aggadah",
                "citation_mode": "direct_quote",
                "display_ref_he": "בראשית רבה צא:א",
                "sefaria_ref": "Bereshit Rabbah 91:1",
                "source_text_available": True,
                "verification": {
                    "status": "verified_exact",
                    "method": "deterministic_ngram",
                    "confidence": 0.99,
                    "audit_id": "a7",
                },
            }
            s7 = cs_mod.score_citation(cit7, raw7, doc, ctx, seg_cits=[cit7], sqlite_conn=_sc_con)
            self.assertIn("TRUNCATED_QUOTE_EDGE", s7["action_flags"])
            self.assertIn("DANGLING_PREFIX_TAIL", s7["action_flags"])

            # 8. Valid control citation (`Mishnah Rosh Hashanah 4:2`) clears auto-accept cleanly
            raw8 = 'כבמשנה ריש פ"ד דר"ה ועוד זאת היתה ירושלים יתירה על יבנה'
            q8 = "ועוד זאת היתה ירושלים יתירה על יבנה"
            cit8 = {
                "citation_id": "cit-8",
                "seg_index": 2,
                "source_anchor": {"char_start": raw8.find(q8), "char_end": len(raw8), "exact_text": q8},
                "category": "mishnah_tosefta",
                "citation_mode": "direct_quote",
                "display_ref_he": "משנה ראש השנה ד:ב",
                "sefaria_ref": "Mishnah Rosh Hashanah 4:2",
                "source_text_available": True,
                "quote_spans": [[0, 35]],
                "verification": {
                    "status": "verified_exact",
                    "method": "context_free_verifier_agent",
                    "confidence": 0.96,
                    "audit_id": "a8",
                },
            }
            s8 = cs_mod.score_citation(cit8, raw8, doc, ctx, seg_cits=[cit8], sqlite_conn=_sc_con)
            self.assertEqual(s8["triage_tier"], "high")
            self.assertTrue(cs_mod.should_auto_accept(cit8, s8)[0])

    def test_chain_builder_blocks_bare_dalet_and_container_stealing(self) -> None:
        seg_raw = (
            'דוגמת גזירת יון תבעל לטפסר תחילה, וכענין שהגיד כ"ק אבי אדמו"ר זצלה"ה '
            "בטעם דשריפת בת כהן הי' ע\"י פתילה של אבר והי' השריפה מבפנים שריפת נשמה וגוף קיים עכ\"ד"
        )
        c_rashi = {
            "citation_id": "cit-rashi",
            "seg_index": 2,
            "source_anchor": {"char_start": 16, "char_end": 34, "exact_text": "תבעל לטפסר תחילה"},
            "category": "rishonim",
            "sefaria_ref": "Rashi on Shabbat 23a:2:1",
            "display_ref_he": 'רש"י שבת כג',
            "source_text_available": True,
            "source_provider": "sefaria",
        }
        c_avnei = {
            "citation_id": "cit-avnei",
            "seg_index": 2,
            "source_anchor": {
                "char_start": 47,
                "char_end": len(seg_raw),
                "exact_text": seg_raw[47:],
            },
            "category": "acharonim_chassidus",
            "sefaria_ref": "External:אבני נזר",
            "display_ref_he": "אבני נזר",
            "source_text_available": False,
            "source_provider": "unavailable",
        }
        c_sanh: dict[str, Any] = {
            "citation_id": "cit-sanh",
            "seg_index": 2,
            "source_anchor": {
                "char_start": 79,
                "char_end": 152,
                "exact_text": seg_raw[79:152],
            },
            "category": "bavli",
            "sefaria_ref": "Sanhedrin 52a",
            "display_ref_he": 'סנהדרין נב ע"א',
            "source_text_available": True,
            "source_provider": "sefaria",
        }
        doc = {
            "maamar_id": "test-chain",
            "segments": [{"seg_index": 2, "source_raw": seg_raw}],
            "citations": [c_rashi, c_avnei, c_sanh],
        }
        ccb.link_citation_chains(doc)
        via_items = c_sanh.get("cited_via")
        via_ids = [v["citation_id"] for v in via_items] if isinstance(via_items, list) else []
        self.assertEqual(via_ids, ["cit-avnei"])
        self.assertFalse(c_rashi.get("chain_children"))

    def test_zone_and_citation_matcher_proclitics_and_boundary_expansion(self) -> None:
        raw = 'במדרש משהרס הקב"ה עצתן של שבטים עוד לא נבנית, ויש להבין'
        target = "משהרס הקדוש ברוך הוא עצתן של שבטים עוד לא נבנה"
        res = cm.find_anchor_span_in_segment(raw, target)
        self.assertIsNotNone(res)
        if res is not None:
            _cs, _ce, ex, _sc = res
            self.assertIn("עצתן", ex)
            self.assertIn("נבנית", ex)

        toks = czm.tokenize_raw('וכבש"ס מגילה (ה:) ועיין בריטב"א שם')
        self.assertEqual(czm.classify_cue_at(toks, 0), "bavli")
        self.assertEqual(czm.classify_cue_at(toks, 4), "ritva")

    def test_rabbinic_nikud_rules_and_adaptive_core_feedback(self) -> None:
        rules = rnh.load_rabbinic_nikud_rules()
        raw_words = [
            "דמספר",
            "שבעה",
            "קדושה",
            "מקודש",
            "שנס",
            "חנוכה",
            "העובר",
            "על",
            "המראתו",
            "המראה",
            "כשהוצרכו",
            "ישבו",
        ]
        choices = list(raw_words)
        tags = ["dicta_ktm"] * len(raw_words)
        all_opts = [[] for _ in raw_words]
        rnh.apply_collocation_guardrails(raw_words, all_opts, choices, tags, rules=rules, learned_bigrams=[])
        self.assertEqual(strip_diacritics(choices[0]), "דמספר")
        self.assertEqual(choices[0], "דְּמִסְפַּר")
        self.assertEqual(choices[3], "מִקּוֹדֶשׁ")
        self.assertEqual(choices[4], "שֶׁנֵּס")
        self.assertEqual(choices[6], "הָעוֹבֵר")
        self.assertEqual(choices[9], "הַמְרָאָה")
        self.assertEqual(choices[11], "יָשְׁבוּ")

        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = al.AdaptiveLearningStore.load(lp)
            cnt = store.record_core_citation_feedback(
                "run-test",
                [
                    {
                        "maamar_id": "m1",
                        "sefaria_ref": "Peri Tzadik, Chanukah 9:1",
                        "anchor_text": "הגוף אין בו שמחה",
                        "verdict": "rejected",
                    },
                    {
                        "maamar_id": "m2",
                        "sefaria_ref": "Zohar, Emor 24:13",
                        "anchor_text": "Ohr HaChammah",
                        "old_ref": "Ohr HaChammah on Zohar 1:113:16",
                        "verdict": "witness_upgrade",
                    },
                ],
            )
            self.assertEqual(cnt["rejects"], 1)
            self.assertEqual(cnt["upgrades"], 1)
            store.save()
            loaded = json.loads(lp.read_text(encoding="utf-8"))
            self.assertIn("Peri Tzadik, Chanukah 9:1", loaded["pipelines"]["core_citation"]["rejected_citation_refs"])

    def test_chronology_and_witness_upgrade_authority_guards(self) -> None:
        from smlib import chronology as chron
        from smlib.io import open_sqlite

        tk_tier, tk_yr = chron.classify_witness_chronology("Tosefta Kifshutah on Yevamot 6:8:1", "mishnah_tosefta")
        self.assertEqual(tk_tier, chron.TIER_MODERN_OR_SELF)
        self.assertEqual(tk_yr, 1983)
        mv_tier, mv_yr = chron.classify_witness_chronology(
            "Machzor Vitry, Laws of the Four Species 381:1", "mishnah_tosefta"
        )
        self.assertEqual(mv_tier, chron.TIER_RISHONIM)
        self.assertEqual(mv_yr, 1105)
        self.assertFalse(
            chron.is_chronologically_eligible_upgrade(
                "Ritva on Rosh Hashanah 29b:2",
                "rishonim",
                "Tosefta Kifshutah on Yevamot 6:8:1",
                "mishnah_tosefta",
            )
        )

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.sqlite"
            with open_sqlite(db_path) as conn:
                conn.executescript(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        sefaria_url TEXT,
                        category TEXT,
                        he_text TEXT,
                        he_ref TEXT,
                        word_count INTEGER
                    );
                    CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT);
                    CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants);
                    """
                )
                rows = [
                    (
                        "Zohar, Emor 22:1",
                        "https://www.sefaria.org/Zohar%2C_Emor.22.1",
                        "Kabbalah/Zohar",
                        "תניא דהאי אור קדמאה אתגניז לצדיקיא",
                        "זוהר, אמור כב:א",
                        12,
                    ),
                    (
                        "Tosafot on Chagigah 21a:1:1",
                        "https://www.sefaria.org/Tosafot_on_Chagigah.21a.1.1",
                        "Rishonim",
                        "דאמר רבי אלעזר אור שנברא ביום ראשון מאיר לצדיקים",
                        "תוספות חגיגה כא",
                        15,
                    ),
                    (
                        "Ritva on Rosh Hashanah 29b:2",
                        "https://www.sefaria.org/Ritva_on_Rosh_Hashanah.29b.2",
                        "Rishonim",
                        "בירושלים היו תוקעין בכל גבוליה",
                        "ריטבא ראש השנה כט",
                        10,
                    ),
                    (
                        "Tosefta Kifshutah on Yevamot 6:8:1",
                        "https://www.sefaria.org/Tosefta_Kifshutah_on_Yevamot.6.8.1",
                        "Mishnah/Tosefta",
                        "ועיין בירושלמי דתניא שם",
                        "תוספתא כפשוטה יבמות",
                        8,
                    ),
                ]
                for sref, surl, cat, txt, href, wc in rows:
                    conn.execute("INSERT INTO segments VALUES (?,?,?,?,?,?)", (sref, surl, cat, txt, href, wc))
                    conn.execute("INSERT INTO seg_he_refs VALUES (?,?)", (sref, href))
                    conn.execute("INSERT INTO segments_fts VALUES (?,?)", (sref, txt))
                conn.commit()

                seg_raw_z = 'בזוה"ק פרשת אמור משמע דביו"ט מאיר אור הנברא ביום הראשון לצדיקים ועיין בריטב"א שם'
                c_zohar = {
                    "citation_id": "c-zohar",
                    "seg_index": 2,
                    "category": "zohar_kabbalah",
                    "citation_mode": "paraphrase",
                    "sefaria_ref": "Zohar, Emor 22:1",
                    "display_ref_he": "זוהר, אמור כב:א",
                    "source_provider": "sefaria",
                    "source_anchor": {"char_start": 0, "char_end": 72, "exact_text": seg_raw_z[:72]},
                    "verification": {
                        "status": "verified_paraphrase",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.9,
                    },
                }
                c_ritva = {
                    "citation_id": "c-ritva",
                    "seg_index": 2,
                    "category": "rishonim",
                    "citation_mode": "explicit_locus",
                    "sefaria_ref": "Ritva on Rosh Hashanah 29b:2",
                    "display_ref_he": "ריטבא ראש השנה כט",
                    "source_provider": "sefaria",
                    "source_anchor": {"char_start": 73, "char_end": len(seg_raw_z), "exact_text": seg_raw_z[73:]},
                    "verification": {
                        "status": "verified_paraphrase",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.9,
                    },
                }
                doc = {
                    "maamar_id": "t-witness-guard",
                    "segments": [{"seg_index": 2, "source_raw": seg_raw_z}],
                    "citations": [c_zohar, c_ritva],
                }
                changed = ccb.repair_wrong_witness_citations(doc, conn.cursor(), audits_by_id={}, lic_resolver=None)
                self.assertFalse(changed)
                self.assertEqual(c_zohar["sefaria_ref"], "Zohar, Emor 22:1")
                self.assertEqual(c_ritva["sefaria_ref"], "Ritva on Rosh Hashanah 29b:2")

                # Explicit tractate in anchor/clause (`ובסוכה`) must reject non-tractate Machzor Vitry while accepting Sukkah 46a:9
                seg_mv = "מדמברכין אלולב כל שבעה ובסוכה מייתי עלה הא דמברכין אנר חנוכה והיכן צוני וכו'"
                c_suk_mv = {
                    "citation_id": "c-suk-mv",
                    "seg_index": 2,
                    "category": "bavli",
                    "citation_mode": "paraphrase",
                    "sefaria_ref": "Sukkah 46a:9",
                    "display_ref_he": 'סוכה מו ע"א',
                    "source_provider": "sefaria",
                    "source_anchor": {"char_start": 0, "char_end": len(seg_mv), "exact_text": seg_mv},
                }
                s_ok, f_ok = cs_mod.score_work_authority_for_candidate(
                    c_suk_mv, seg_mv, sefaria_ref="Sukkah 46a:9", category="bavli"
                )
                s_bad, f_bad = cs_mod.score_work_authority_for_candidate(
                    c_suk_mv,
                    seg_mv,
                    sefaria_ref="Machzor Vitry, Laws of the Four Species 381:1",
                    category="mishnah_tosefta",
                )
                self.assertGreaterEqual(s_ok, 0.90)
                self.assertEqual(f_ok, [])
                self.assertLess(s_bad, 0.30)
                self.assertIn("EXPLICIT_WORK_MISMATCH", f_bad)

                # corpus_quote_memory backfill must refuse unattributed TIER_LATE_ACHARONIM works (e.g. Peri Tzadik)
                mem_doc = {
                    "entries": [
                        {
                            "stems": ["מרכבה", "למדת", "צדיק", "יסוד"],
                            "sefaria_ref": "Peri Tzadik, Shushan Purim 2:1",
                            "default_role": "supporting_illustration",
                        }
                    ]
                }
                doc_mem = {
                    "maamar_id": "t-mem-filter",
                    "segments": [{"seg_index": 2, "source_raw": "וכן הוא מרכבה למדת צדיק יסוד עולם"}],
                    "citations": [],
                }
                mem_changed = ccb.backfill_known_distinctive_citations(
                    doc_mem, conn.cursor(), audits_by_id={}, lic_resolver=None, memory_doc=mem_doc
                )
                self.assertFalse(mem_changed)
                self.assertEqual(doc_mem["citations"], [])

    def test_from_sqlite_non_default_db_does_not_overwrite_global_idf_cache(self) -> None:
        from smlib.io import open_sqlite

        before_bytes = cs_mod.DEFAULT_IDF_CACHE_PATH.read_bytes() if cs_mod.DEFAULT_IDF_CACHE_PATH.exists() else None
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            tmp_db = td_p / "tmp_sefaria.sqlite"
            with open_sqlite(tmp_db) as conn:
                conn.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, category TEXT, he_text TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                conn.execute(
                    "INSERT INTO segments VALUES ('Genesis 1:1', 'tanach', 'בְּרֵאשִׁית בָּרָא', 'בראשית ברא', 'בראשית א:א')"
                )
                conn.commit()

            ctx = cs_mod.CitationCorpusContext.from_sqlite(tmp_db, needed_refs={"Genesis 1:1"})
            self.assertEqual(ctx.total_docs, 1)
            self.assertIn("Genesis 1:1", ctx.segments_by_ref)

            after_bytes = cs_mod.DEFAULT_IDF_CACHE_PATH.read_bytes() if cs_mod.DEFAULT_IDF_CACHE_PATH.exists() else None
            self.assertEqual(after_bytes, before_bytes)

            explicit_cache = td_p / "explicit_idf.json"
            cs_mod.CitationCorpusContext.from_sqlite(tmp_db, idf_cache_path=explicit_cache)
            self.assertTrue(explicit_cache.exists())


if __name__ == "__main__":
    unittest.main()
