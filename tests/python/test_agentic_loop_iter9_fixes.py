#!/usr/bin/env python3
"""Regression tests for Note 106: Reviewer Skill Upgrade, Wave 9 & Code Review Round 3 Generalized Fixes."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_highlighter as ch
import parallel_retriever as pr
import prepare_citation_review_packets as pcrp
import rashei_tevos_resolver as rtr
import shard_finalizer as sf
import source_license_resolver as slr
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.citation_matcher import trim_trailing_dangling_anchor_tail
from smlib.corpus_quote_memory import content_stem_for_word, count_predicative_quote_memory_stems
from smlib.hebrew_text import canonicalize_pointed_hebrew_key, strip_diacritics
from smlib.nikud_audit import repair_contextual_morph_nikud_token
from smlib.quote_worthiness import evaluate_citation_worthiness
from smlib.theme_generalizer import generalize_and_reslug_themes_corpus
from smlib.works_registry import get_works_registry


def _make_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO corpus_meta VALUES ('corpus_epoch', '1');
        CREATE TABLE segments (
            sefaria_ref TEXT PRIMARY KEY,
            book_he TEXT NOT NULL DEFAULT '',
            author_he TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            intellectual_stream TEXT NOT NULL DEFAULT '',
            stream_label_he TEXT NOT NULL DEFAULT '',
            he_text TEXT NOT NULL DEFAULT '',
            he_consonants TEXT NOT NULL DEFAULT '',
            he_ref TEXT NOT NULL DEFAULT '',
            sefaria_url TEXT NOT NULL DEFAULT '',
            word_count INTEGER NOT NULL DEFAULT 0,
            chronology_tier INTEGER NOT NULL DEFAULT 1,
            era_year INTEGER
        );
        CREATE TABLE seg_he_refs (
            sefaria_ref TEXT PRIMARY KEY,
            he_ref TEXT NOT NULL DEFAULT ''
        );
        CREATE VIRTUAL TABLE segments_fts USING fts5(
            sefaria_ref UNINDEXED,
            he_consonants
        );
        """
    )
    return conn


class TestWave9ReviewerAndGeneralizedFixes(unittest.TestCase):
    def test_content_stem_two_letter_verbs_and_multiword_acronyms(self) -> None:
        self.assertEqual(content_stem_for_word("מת"), "מת")
        self.assertEqual(content_stem_for_word("חי"), "חי")
        self.assertEqual(content_stem_for_word("רע"), "רע")
        self.assertEqual(count_predicative_quote_memory_stems("לא מת יעקב"), 1)
        self.assertEqual(count_predicative_quote_memory_stems("לא מת אלא חי"), 2)
        self.assertEqual(count_predicative_quote_memory_stems('יעק"א ואברהם ויצחק'), 0)
        self.assertEqual(count_predicative_quote_memory_stems("אברהם יצחק ויעקב"), 0)

    def test_worthiness_prunes_entity_only_tanach_allusion_and_singleton_vague_acharon(self) -> None:
        conn = _make_memory_db()
        store = AdaptiveLearningStore(Path("/tmp/nonexistent_wave9_learning.json"), {})
        reg = get_works_registry()

        tanach_entity_cit = {
            "citation_id": "cit-mem-test-s01-01",
            "seg_index": 1,
            "category": "tanach",
            "citation_mode": "implicit_allusion",
            "sefaria_ref": "Leviticus 26:42",
            "display_ref_he": "ויקרא כ״ו:מ״ב",
            "canonical_excerpt_he": "וְזָכַרְתִּי אֶת בְּרִיתִי יַעֲקוֹב וְאַף אֶת בְּרִיתִי יִצְחָק וְאַף אֶת בְּרִיתִי אַבְרָהָם אֶזְכֹּר",
            "source_text_available": True,
            "source_anchor": {"char_start": 10, "char_end": 27, "exact_text": "אברהם יצחק ויעקב"},
        }
        seg_raw = "והנה אצל אברהם יצחק ויעקב מצינו שלשה עמודים"
        dec_tan = evaluate_citation_worthiness(
            tanach_entity_cit,
            seg_raw,
            seg_citations=[tanach_entity_cit],
            sqlite_cur=conn.cursor(),
            store=store,
            reg=reg,
        )
        self.assertFalse(dec_tan.keep)
        self.assertEqual(dec_tan.reason, "entity_or_quantifier_only_allusion")

        vag_cit = {
            "citation_id": "cit-vag-test-s02-01",
            "seg_index": 2,
            "category": "acharonim_chassidus",
            "citation_mode": "paraphrase",
            "sefaria_ref": "Yismach Moshe, Miketz 2:1",
            "display_ref_he": "ישמח משה, מקץ ב׳:א׳",
            "canonical_excerpt_he": "והנה בענין חלומות פרעה",
            "source_text_available": True,
            "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": "וכבר הקשו המפרשים"},
            "verification": {
                "accuracy_scores": {
                    "action_flags": ["EXPLICIT_WORK_MISMATCH", "UNATTRIBUTED_LATE_CONCURRENCY"],
                }
            },
        }
        dec_vag = evaluate_citation_worthiness(
            vag_cit,
            "וכבר הקשו המפרשים בענין החלומות",
            seg_citations=[vag_cit],
            sqlite_cur=conn.cursor(),
            store=store,
            reg=reg,
        )
        self.assertFalse(dec_vag.keep)
        self.assertEqual(dec_vag.reason, "singleton_vague_late_acharon_mismatch")
        conn.close()

    def test_trim_unattested_trailing_bare_preposition(self) -> None:
        raw = 'ועוד מה חרי האף הגדול הזה על משרע"ה שהיה צועק'
        anchor = "מה חרי האף הגדול הזה על"
        cs = raw.index(anchor)
        ce = cs + len(anchor)
        witness = "וְאָמְרוּ כׇּל הַגּוֹיִם עַל מֶה עָשָׂה ה' כָּכָה לָאָרֶץ הַזֹּאת מֶה חֳרִי הָאַף הַגָּדוֹל הַזֶּה"
        trimmed_ce = trim_trailing_dangling_anchor_tail(raw, cs, ce, witness, citation_mode="paraphrase")
        self.assertEqual(raw[cs:trimmed_ce], "מה חרי האף הגדול הזה")

    def test_repeated_boundary_quote_span_overshoot_detection_and_trim(self) -> None:
        excerpt = "שער החצר הפנימית הפונה קדים יהיה סגור ששת ימי המעשה וביום השבת יפתח וביום החדש יפתח"
        anchor = "וביום השבת יפתח"
        qa = excerpt.index("וביום השבת יפתח")
        qb_overshoot = qa + len("וביום השבת יפתח וביום")
        self.assertTrue(ch.has_repeated_boundary_quote_span_overshoot(excerpt, anchor, qa, qb_overshoot))
        trimmed_qa, trimmed_qb = ch.trim_repeated_boundary_quote_span_overshoot(excerpt, anchor, qa, qb_overshoot)
        self.assertEqual(excerpt[trimmed_qa:trimmed_qb], "וביום השבת יפתח")
        self.assertFalse(ch.has_repeated_boundary_quote_span_overshoot(excerpt, anchor, trimmed_qa, trimmed_qb))

    def test_contextual_nikud_laws_n2b_to_n9(self) -> None:
        cases = [
            (["שֶׁיִּפָּגֵם", "אֶת", "הַבְּרִית"], 0, "שֶׁיִּפְגֹּם"),
            (["אֱלֹקִי", "יִשְׂרָאֵל"], 0, "אֱלֹקֵי"),
            (["מַפְרְנֵס", "אוֹתָם"], 0, "מְפַרְנֵס"),
            (["וּמוֹגְבָּל", "בַּזְּמַן"], 0, "וּמוּגְבָּל"),
            (["הִשְׁפַּעְתָּ", "הַשַּׁבָּת"], 0, "הַשְׁפָּעַת"),
            (["אַחֵר", "חֲצוֹת"], 0, "אַחַר"),
            (["בּוֹ", "קְדוֹשָׁה", "עֶלְיוֹנָה"], 1, "קְדוּשָּׁה"),
            (["וְאֶל", "יֹאבַד", "אֶחָד"], 0, "וְאַל"),
        ]
        for tokens, idx, expected in cases:
            ptok = tokens[idx]
            rtok = strip_diacritics(ptok)
            prev_rtok = strip_diacritics(tokens[idx - 1]) if idx > 0 else ""
            next_rtok = strip_diacritics(tokens[idx + 1]) if idx + 1 < len(tokens) else ""
            repaired = repair_contextual_morph_nikud_token(ptok, rtok, prev_rtok, next_rtok)
            self.assertIsNotNone(repaired, f"Expected repair for {ptok!r} in {tokens}")
            assert repaired is not None
            self.assertEqual(canonicalize_pointed_hebrew_key(repaired[0]), canonicalize_pointed_hebrew_key(expected))

    def test_rashei_tevos_amora_and_divrei_disambiguation(self) -> None:
        raw_papa = 'וכמו שדרש ר"ח בר פפא בש"ס'
        s1 = raw_papa.index('ר"ח')
        exp1, _, _ = rtr.resolve_gershayim_token(raw_papa, s1, s1 + 3, 'ר"ח')
        self.assertEqual(exp1, "רבי חנינא")

        raw_guria = 'אמר ר"ח בר גוריא אמר רב'
        s2 = raw_guria.index('ר"ח')
        exp2, _, _ = rtr.resolve_gershayim_token(raw_guria, s2, s2 + 3, 'ר"ח')
        self.assertEqual(exp2, "רב חמא")

        raw_aba = 'אמר ר"ח בר אבא א"ר יוחנן'
        s3 = raw_aba.index('ר"ח')
        exp3, _, _ = rtr.resolve_gershayim_token(raw_aba, s3, s3 + 3, 'ר"ח')
        self.assertEqual(exp3, "רבי חייא")

        raw_dvr = "ויתר דבר' המדרש הם כחידה סתומה"
        s4 = raw_dvr.index("דבר'")
        exp4, _, _ = rtr.resolve_geresh_token(raw_dvr, s4, s4 + 4, "דבר'")
        self.assertEqual(exp4, "דברי")

    def test_commentator_prefix_circular_filter_and_structured_external_resolution(self) -> None:
        self.assertEqual(ccb.match_commentator_en_prefixes("אבני נזר על שמות"), ())
        self.assertEqual(ccb.match_commentator_en_prefixes("תרגום"), ("Onkelos ", "Targum Jonathan on "))
        self.assertTrue(ccb._has_specific_locus_coord("רמבן על דברים פרשת נצבים פרק ל פסוק ו"))
        self.assertTrue(ccb._has_specific_locus_coord("תלמוד בבלי תענית לא"))
        self.assertFalse(ccb._has_specific_locus_coord("רמב״ן על שמות"))

        conn = _make_memory_db()
        conn.execute(
            "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, he_ref, sefaria_url) VALUES (?, ?, ?, ?, ?, ?)",
            (
                "Ramban on Deuteronomy 30:6:1",
                "rishonim",
                "ומל ה' אלהיך את לבבך – שיהיה לבבם פתוח לאהבה",
                "ומל ה אלהיך את לבבך שיהיה לבבם פתוח לאהבה",
                "רמב״ן על דברים ל׳:ו׳:א׳",
                "https://www.sefaria.org/Ramban_on_Deuteronomy.30.6.1",
            ),
        )
        doc: dict[str, Any] = {
            "maamar_id": "test-5675-01",
            "section_id": "vaeschanan",
            "segments": [{"seg_index": 1, "source_raw": 'וכמו שכתב הרמב"ן בפרשת נצבים שיהיה לבבם פתוח לאהבה'}],
            "citations": [
                {
                    "citation_id": "cit-ext-1",
                    "seg_index": 1,
                    "category": "rishonim",
                    "citation_mode": "paraphrase",
                    "display_ref_he": "רמבן על דברים פרשת נצבים פרק ל פסוק ו",
                    "sefaria_ref": "External:רמבן על דברים פרשת נצבים פרק ל פסוק ו",
                    "sefaria_url": "",
                    "canonical_excerpt_he": "",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                    "source_anchor": {
                        "char_start": 10,
                        "char_end": 50,
                        "exact_text": 'הרמב"ן בפרשת נצבים שיהיה לבבם פתוח לאהבה',
                    },
                    "verification": {"status": "unconfirmed_marked_circle", "audit_id": "aud-1"},
                }
            ],
        }
        audits: dict[str, dict[str, Any]] = {}
        changed = ccb.enforce_primary_source_honesty(doc, conn.cursor(), audits, slr.SourceLicenseResolver())
        self.assertTrue(changed)
        self.assertEqual(doc["citations"][0]["sefaria_ref"], "Ramban on Deuteronomy 30:6:1")
        self.assertTrue(doc["citations"][0]["source_text_available"])
        conn.close()

    def test_self_parallel_filter_and_parallel_hygiene_prechecks(self) -> None:
        self.assertTrue(
            pr._is_own_maamar_unit_ref(
                "Shem MiShmuel, Vayeshev 4:3",
                "Shem MiShmuel, Vayeshev 4:1-7",
            )
        )
        self.assertFalse(
            pr._is_own_maamar_unit_ref(
                "Shem MiShmuel, Vayeshev 4:8",
                "Shem MiShmuel, Vayeshev 4:1-7",
            )
        )

        conn = _make_memory_db()
        doc: dict[str, Any] = {
            "maamar_id": "vayeshev-5673-03",
            "section_id": "vayeshev",
            "mavo": {"kushyos": []},
            "segments": [{"seg_index": 1, "source_raw": "במדרש וישב יעקב", "source_nikud": "בְּמִדְרָשׁ וַיֵּשֶׁב יַעֲקֹב"}],
            "citations": [],
            "self_refs": [],
            "parallels": [
                {
                    "parallel_id": "par-self-1",
                    "seg_index": 1,
                    "tier": "iyun",
                    "target_maamar_id": "vayeshev-5673-03",
                    "display_ref_he": 'שם משמואל, וישב תרע"ג',
                    "sefaria_ref": "Shem MiShmuel, Vayeshev 4:3",
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Vayeshev_4.3",
                    "source_provider": "sefaria",
                    "target_work": {"sefer_he": "שם משמואל", "author_he": "רבי שמואל בורנשטיין מסוכטשוב"},
                    "target_excerpt_he": "במדרש וישב יעקב",
                    "footnote_he": 'במאמר לתרע"ג מבאר היסוד.',
                },
                {
                    "parallel_id": "par-tanya-1",
                    "seg_index": 1,
                    "tier": "ayen_od",
                    "display_ref_he": "ליקוטי אמרים תניא",
                    "sefaria_ref": "Otzaria:ליקוטי אמרים תניא#123",
                    "source_provider": "otzaria",
                    "source_url": "https://github.com/Otzaria/otzaria-library/blob/main/tanya.txt",
                    "target_work": {"sefer_he": "תניא", "author_he": "ליקוטי אמרים תניא"},
                    "target_excerpt_he": "כיתרון האור מן החשך",
                    "footnote_he": 'המדרש כורכת את שני העניינים ובשם הרה"ק הרי"ם מבאר.',
                    "rhetorical_stance": "oral_ur_source",
                },
            ],
        }
        issues_before = pcrp.audit_shard_deterministic(doc)
        classes_before = {i.defect_class for i in issues_before}
        self.assertIn("self_parallel_loop", classes_before)
        self.assertIn("parallel_author_registry_mismatch", classes_before)

        audits: dict[str, dict[str, Any]] = {}
        sf.refresh_shard_parallels_hygiene(doc, conn.cursor(), audits_by_id=audits)
        self.assertEqual(len(doc["parallels"]), 1)
        kept: dict[str, Any] = doc["parallels"][0]
        self.assertEqual(kept["parallel_id"], "par-tanya-1")
        self.assertNotEqual(kept["target_work"]["author_he"], "ליקוטי אמרים תניא")
        self.assertNotEqual(kept["rhetorical_stance"], "oral_ur_source")
        self.assertIn("המדרש כורך", str(kept["footnote_he"]))
        conn.close()

    def test_theme_skeletal_reslug_coordinate_strip_and_supporting_enrollment(self) -> None:
        themes_doc: dict[str, object] = {
            "schema_version": "1.1.0",
            "themes": [
                {
                    "theme_id": "shabbat-shsht-ymy",
                    "title_he": "שבת וששת ימי המעשה: בירור הקדושה",
                    "core_question_he": "מהו היחס בין שבת וששת ימי המעשה?",
                    "executive_synthesis_he": "שבת נותנת כוח לששת ימי המעשה.",
                    "chronological_evolution_note_he": "מתרע״ב עד תר״פ.",
                    "related_topic_ids": [],
                    "shared_canonical_anchors": [
                        {"sefaria_ref": "Zohar, Vayakhel 7:15", "display_ref_he": "זוהר ויקהל ז׳:ט״ו"}
                    ],
                    "study_pathway": [
                        {
                            "step": 1,
                            "maamar_id": "vayeshev-5672-01",
                            "section_title_he": "פרשת וישב",
                            "year_he": 'תרע"ב',
                            "pathway_role": "foundational_yesod",
                            "pathway_role_label_he": "הנחת היסוד",
                            "distinctive_angle_he": "שבת וששת ימי המעשה כמקור הברכה.",
                        }
                    ],
                    "verification": {"status": "verified", "coherence_score": 0.92, "audit_id": "aud-thm-1"},
                },
                {
                    "theme_id": "kabalat-ol-malchut-shamayim-alyba",
                    "title_he": "קבלת עול מלכות שמים: הזיקה בין עקידת יצחק צ׳:א׳:ה׳ לבין תנא דבי אליהו רבה כ״ו:א׳",
                    "core_question_he": "מהו היסוד המשותף הקושר את עקידת יצחק צ׳:א׳:ה׳ ואת תנא דבי אליהו רבה כ״ו:א׳ במהלכי השם משמואל?",
                    "executive_synthesis_he": "קבלת עול מלכות שמים למעלה מן הטעם.",
                    "chronological_evolution_note_he": "מתרע״ו עד תר״פ.",
                    "related_topic_ids": [],
                    "shared_canonical_anchors": [
                        {"sefaria_ref": "Akeidat Yitzchak 90:1:5", "display_ref_he": "עקידת יצחק צ׳:א׳:ה׳"}
                    ],
                    "study_pathway": [
                        {
                            "step": 1,
                            "maamar_id": "vaeschanan-5676-04",
                            "section_title_he": "פרשת ואתחנן",
                            "year_he": 'תרע"ו',
                            "pathway_role": "foundational_yesod",
                            "pathway_role_label_he": "הנחת היסוד",
                            "distinctive_angle_he": "קבלת עול מלכות שמים.",
                        }
                    ],
                    "verification": {"status": "verified", "coherence_score": 0.90, "audit_id": "aud-thm-2"},
                },
            ],
        }
        shard_docs: dict[str, dict[str, object]] = {
            "vayeshev-5672-01": {
                "maamar_id": "vayeshev-5672-01",
                "section_id": "vayeshev",
                "year": {"hebrew": 'תרע"ב', "numeric": 5672},
                "title": {"header_he": "שבת וששת ימי המעשה"},
                "mavo": {"summary_he": "שבת וששת ימי המעשה", "core_yesod": {"statement_he": "שבת וששת ימי המעשה"}},
                "segments": [{"seg_index": 1, "source_raw": "ובזוהר שבת יומא דנשמתא"}],
                "citations": [{"sefaria_ref": "Zohar, Vayakhel 7:15", "display_ref_he": "זוהר ויקהל"}],
                "theme_memberships": [
                    {
                        "theme_id": "shabbat-shsht-ymy",
                        "centrality": "flagship",
                        "distinctive_contribution_he": "שבת וששת ימי המעשה כמקור הברכה.",
                    }
                ],
            },
            "vayechi-5674-04": {
                "maamar_id": "vayechi-5674-04",
                "section_id": "vayechi",
                "year": {"hebrew": 'תרע"ד', "numeric": 5674},
                "title": {"header_he": "חיבור שבת וששת ימי המעשה בברכת הבנים"},
                "mavo": {
                    "summary_he": "השפעת שבת על ששת ימי המעשה",
                    "core_yesod": {"statement_he": "שבת היא יומא דנשמתא המשפיעה על ששת ימי המעשה."},
                },
                "segments": [{"seg_index": 1, "source_raw": "ששבת הוא יומא דנשמתא"}],
                "citations": [{"sefaria_ref": "Zohar, Vayakhel 7:15", "display_ref_he": "זוהר ויקהל"}],
                "theme_memberships": [],
            },
            "vaeschanan-5676-04": {
                "maamar_id": "vaeschanan-5676-04",
                "section_id": "vaeschanan",
                "year": {"hebrew": 'תרע"ו', "numeric": 5676},
                "title": {"header_he": "קבלת עול מלכות שמים"},
                "mavo": {"summary_he": "קבלת עול מלכות שמים", "core_yesod": {"statement_he": "קבלת עול מלכות שמים"}},
                "segments": [{"seg_index": 1, "source_raw": "בעקידת יצחק"}],
                "citations": [{"sefaria_ref": "Akeidat Yitzchak 90:1:5", "display_ref_he": "עקידת יצחק"}],
                "theme_memberships": [],
            },
        }
        slug_map = generalize_and_reslug_themes_corpus(themes_doc, shard_docs)
        self.assertEqual(slug_map["shabbat-shsht-ymy"], "shabbat-sheshet-yemei-hamaaseh")
        self.assertNotIn("alyba", slug_map["kabalat-ol-malchut-shamayim-alyba"])
        themes_after = themes_doc["themes"]
        assert isinstance(themes_after, list)
        t2 = themes_after[1]
        assert isinstance(t2, dict)
        self.assertNotIn("צ׳:א׳:ה׳", str(t2["title_he"]))
        self.assertNotIn("כ״ו:א׳", str(t2["core_question_he"]))
        enrolled_tms = shard_docs["vayechi-5674-04"]["theme_memberships"]
        assert isinstance(enrolled_tms, list)
        self.assertEqual(len(enrolled_tms), 1)
        self.assertEqual(enrolled_tms[0]["theme_id"], "shabbat-sheshet-yemei-hamaaseh")

    def test_keel_acher_havah_guard_post_cue_quote_snap_and_anthology_bigram_rescue(self) -> None:
        # Law N7 must preserve adjective `אַחֵר` after `כְּאֵל` / before Aramaic copula `הֲוָה`, while repairing jussive `וְאֶל יֹאבַד`
        self.assertIsNone(repair_contextual_morph_nikud_token("אַחֵר", "אחר", "כְּאֵל", "הֲוָה"))
        fix_al = repair_contextual_morph_nikud_token("וְאֶל", "ואל", "כָּמוֹהוּ", "יֹאבַד")
        self.assertIsNotNone(fix_al)
        assert fix_al is not None
        self.assertEqual(fix_al[0], "וְאַל")
        self.assertEqual(fix_al[1], "colloc_al_negative_jussive_over_el")

        # Contiguous stem-bigram FTS primary rescue upgrades late anthology when author framing dilutes 3-word longest-token AND
        conn = _make_memory_db()
        conn.execute(
            "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, he_ref, sefaria_url) VALUES (?, ?, ?, ?, ?, ?)",
            (
                "Pirkei Avot 1:12",
                "mishnah_tosefta",
                "הלל אומר הוי מתלמידיו של אהרן אוהב שלום ורודף שלום אוהב את הבריות",
                "הלל אומר הוי מתלמידיו של אהרן אוהב שלום ורודף שלום אוהב את הבריות",
                "פרקי אבות א׳:י״ב",
                "https://www.sefaria.org/Pirkei_Avot.1.12",
            ),
        )
        conn.execute(
            "INSERT INTO segments_fts (rowid, sefaria_ref, he_consonants) SELECT rowid, sefaria_ref, he_consonants FROM segments"
        )
        doc_anth: dict[str, Any] = {
            "maamar_id": "miketz-5673-01",
            "section_id": "miketz",
            "segments": [
                {
                    "seg_index": 2,
                    "source_raw": "הכהנים זרע אהרן אוהב שלום ורודף שלום ומאחד את לבבות ישראל",
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-anth-1",
                    "seg_index": 2,
                    "category": "midrash_aggadah",
                    "citation_mode": "direct_quote",
                    "display_ref_he": "אוצר מדרשים מ״ב",
                    "sefaria_ref": "Otzar Midrashim, Midrash Gadol u'Gedolah 42",
                    "sefaria_url": "https://www.sefaria.org/Otzar_Midrashim",
                    "canonical_excerpt_he": "השלום חביב מכלם שנאמר וישם לך שלום",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_anchor": {
                        "char_start": 7,
                        "char_end": 57,
                        "exact_text": "זרע אהרן אוהב שלום ורודף שלום ומאחד את לבבות ישראל",
                    },
                    "verification": {"status": "verified_quote", "audit_id": "aud-anth-1"},
                }
            ],
        }
        auds: dict[str, dict[str, Any]] = {}
        self.assertTrue(ccb.enforce_primary_source_honesty(doc_anth, conn.cursor(), auds, slr.SourceLicenseResolver()))
        self.assertEqual(doc_anth["citations"][0]["sefaria_ref"], "Pirkei Avot 1:12")

        # Post-cue zero-overlap span snaps onto preceding quoted clause before `כבש"ס תענית`
        raw_snap = (
            'להניחה בחפץ של מצוה, וע"כ מחמשה עשר באב ואילך מאן דלא מוסיף כו\' כבש"ס תענית ל"א כי החפץ הוא התגברות התורה'
        )
        cs_post = raw_snap.index('ל"א כי החפץ')
        doc_snap: dict[str, Any] = {
            "maamar_id": "vaeschanan-5670-06",
            "section_id": "vaeschanan",
            "segments": [{"seg_index": 1, "source_raw": raw_snap}],
            "citations": [
                {
                    "citation_id": "cit-cue-snap-1",
                    "seg_index": 1,
                    "category": "bavli",
                    "citation_mode": "paraphrase",
                    "display_ref_he": "תענית ל״א ע״א",
                    "sefaria_ref": "Taanit 31a:2",
                    "canonical_excerpt_he": "מכאן ואילך דמוסיף יוסיף ודלא מוסיף יאסף",
                    "source_text_available": True,
                    "source_anchor": {
                        "char_start": cs_post,
                        "char_end": len(raw_snap),
                        "exact_text": raw_snap[cs_post:],
                    },
                    "verification": {"status": "verified_paraphrase", "audit_id": "aud-snap-1"},
                }
            ],
        }
        self.assertTrue(ccb.sync_shard_citation_invariants(doc_snap, {}))
        self.assertIn("מאן דלא מוסיף", doc_snap["citations"][0]["source_anchor"]["exact_text"])
        self.assertNotIn("כי החפץ", doc_snap["citations"][0]["source_anchor"]["exact_text"])
        conn.close()


if __name__ == "__main__":
    unittest.main()
