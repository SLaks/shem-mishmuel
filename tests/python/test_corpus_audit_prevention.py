#!/usr/bin/env python3
"""Offline regression tests for corpus-audit prevention fixes and validation hard gates."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import repair_nikud_and_homographs as rnh  # noqa: E402
import validate_data as vd  # noqa: E402
from smlib.citation_scorer import CitationCorpusContext  # noqa: E402
from smlib.editorial_sync import sync_segment_editorial  # noqa: E402
from smlib.hebrew_text import strip_diacritics, trim_word_boundary  # noqa: E402
from smlib.io import open_sqlite  # noqa: E402
from smlib.work_matcher import prefer_author_he  # noqa: E402
from smlib.works_registry import get_works_registry  # noqa: E402


class TestCorpusAuditPrevention(unittest.TestCase):
    def test_normalize_bavli_amud_ref_and_inverse(self) -> None:
        self.assertEqual(hrr.normalize_bavli_amud_ref("Pesachim 111:7"), "Pesachim 56a:7")
        self.assertEqual(hrr.normalize_bavli_amud_ref("Shabbat 202:3"), "Shabbat 101b:3")
        self.assertEqual(hrr.normalize_bavli_amud_ref("Pesachim 226:14"), "Pesachim 113b:14")
        self.assertEqual(hrr.normalize_bavli_amud_ref("Shabbat 21b:10"), "Shabbat 21b:10")
        # Mishnah Tamid (chapters 1..7) must stay untouched; Bavli Tamid (>= 50) converts
        self.assertEqual(hrr.normalize_bavli_amud_ref("Tamid 7:4"), "Tamid 7:4")
        self.assertEqual(hrr.normalize_bavli_amud_ref("Tamid 55:1"), "Tamid 28a:1")

        self.assertEqual(hrr.resolve_hebrew_ref("Pesachim 111:7"), "פסחים נ״ו ע״א")
        self.assertEqual(hrr.resolve_hebrew_ref("Shabbat 202:3"), "שבת ק״א ע״ב")
        self.assertEqual(hrr.daf_to_1indexed_amud_ref("Shabbat 101b:3"), "Shabbat 202:3")
        self.assertEqual(hrr.daf_to_1indexed_amud_ref("Pesachim 56a:7"), "Pesachim 111:7")
        self.assertEqual(hrr.normalize_bavli_amud_ref("Pesachim 237:6"), "Pesachim 119a:6")
        self.assertEqual(hrr.normalize_bavli_amud_ref("Niddah 40:22"), "Niddah 20b:22")

        # Post-backfill citations inserted during ch0b-ch0d must also normalize to canonical <daf>[ab]
        doc = {
            "maamar_id": "m-test",
            "segments": [{"seg_index": 1, "source_raw": "כל כסף וזהב שבעולם יוסף לקטו"}],
            "citations": [],
            "mavo": {},
        }

        def _inject(d: dict[str, Any], *_a: Any, **_kw: Any) -> bool:
            d["citations"].append(
                {
                    "citation_id": "cit-mem-1",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 10, "exact_text": "כל כסף וזהב"},
                    "category": "bavli",
                    "citation_mode": "direct_quote",
                    "usage_role": "proof_text",
                    "sefaria_ref": "Pesachim 237:6",
                    "display_ref_he": "פסחים קי״ט ע״א",
                    "verification": {"status": "verified_exact"},
                }
            )
            return True

        from smlib.io import open_readonly_or_empty_sqlite

        with (
            mock.patch.object(ccb, "backfill_known_distinctive_citations", side_effect=_inject),
            open_readonly_or_empty_sqlite(":memory:") as _con,
        ):
            ccb.process_shard_chains_and_diyuk(doc, sqlite_cur=_con.cursor(), audits_by_id={}, lic_resolver=None)
        self.assertEqual(doc["citations"][0]["sefaria_ref"], "Pesachim 119a:6")

    def test_category_taxonomy_and_siftei_kohen_split(self) -> None:
        self.assertEqual(hrr.citation_category_for_ref("Avot DeRabbi Natan 5:2", "bavli"), "mishnah_tosefta")
        self.assertEqual(hrr.citation_category_for_ref("Tamid 7:4", "bavli"), "mishnah_tosefta")
        self.assertEqual(
            hrr.citation_category_for_ref("Alshekh on Torah, Leviticus 26:3:2", "mishnah_tosefta"),
            "acharonim_chassidus",
        )
        self.assertEqual(
            hrr.citation_category_for_ref("Siftei Chakhamim, Genesis 40:14", "mishnah_tosefta"), "acharonim_chassidus"
        )
        self.assertEqual(
            hrr.citation_category_for_ref("Kli Yakar on Genesis 22:4:1", "rishonim"), "acharonim_chassidus"
        )
        self.assertEqual(
            hrr.citation_category_for_ref("Shulchan Arukh, Orach Chayim 673:1", "rishonim"), "acharonim_chassidus"
        )
        self.assertEqual(
            hrr.citation_category_for_ref('External:פירוש הרמב"ן על שיר השירים', "acharonim_chassidus"), "rishonim"
        )
        # Classical Rishonim inside multi-era umbrella buckets must never inherit post-1520 dates
        self.assertEqual(hrr.citation_category_for_ref("Rashbam on Genesis 1:1", ""), "rishonim")
        self.assertEqual(hrr.citation_category_for_ref("Ibn Ezra on Genesis 1:1", ""), "rishonim")
        self.assertEqual(hrr.citation_category_for_ref("Guide for the Perplexed 1:1", ""), "rishonim")
        self.assertEqual(hrr.citation_category_for_ref("Tosafot on Pesachim 10a", ""), "rishonim")

        reg = get_works_registry()
        sk_torah = reg.lookup_sefaria("Siftei Kohen on Torah, Genesis 1:1")
        self.assertIsNotNone(sk_torah)
        assert sk_torah is not None
        self.assertEqual(sk_torah.work_id, "siftei_kohen_torah")
        self.assertEqual(sk_torah.author_he, "רבי מרדכי הכהן מצפת")

    def test_trim_word_boundary_prefer_author_and_otzaria_chunk_strip(self) -> None:
        s = "אומר הקדוש ברוך הוא למשה רבנו על מצוה זו"
        trimmed = trim_word_boundary(s, 18)
        self.assertEqual(trimmed, "אומר הקדוש ברוך")
        self.assertLessEqual(len(trimmed), 18)
        self.assertEqual(trim_word_boundary("מילה אחת", 40), "מילה אחת")

        self.assertEqual(prefer_author_he("ראשונים / קבלה", "רבי נתן מברסלב", "ליקוטי הלכות"), "רבי נתן מברסלב")
        self.assertEqual(prefer_author_he("נצח ישראל", 'מהר"ל מפראג', "נצח ישראל"), 'מהר"ל מפראג')
        self.assertEqual(prefer_author_he('רש"י', 'רש"י', 'רש"י'), 'רש"י')
        self.assertEqual(hrr.resolve_hebrew_ref("Otzaria:אבני נזר אורח חיים#4520"), "אבני נזר אורח חיים")

    def test_citation_chain_amud_and_paraphrase_girsa_cleanup(self) -> None:
        doc: dict[str, Any] = {
            "citations": [
                {
                    "citation_id": "cit-1",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 10, "exact_text": "יעקב לבניו"},
                    "category": "bavli",
                    "citation_mode": "paraphrase",
                    "display_ref_he": "פסחים קי״א:ז׳",
                    "sefaria_ref": "Pesachim 111:7",
                    "sefaria_url": "https://www.sefaria.org/Pesachim.111.7",
                    "source_provider": "sefaria",
                    "diyuk_check": {"has_verbal_diyuk": False, "girsa_variant_note_he": "נוסח שונה"},
                    "verification": {"status": "verified_girsa_variant", "audit_id": "aud-1"},
                }
            ]
        }
        audits = {"aud-1": {"blind_inputs": {"candidate_sefaria_ref": "Pesachim 111:7"}}}
        self.assertTrue(ccb.normalize_bavli_amud_citations(doc, audits))
        self.assertEqual(doc["citations"][0]["sefaria_ref"], "Pesachim 56a:7")
        self.assertEqual(doc["citations"][0]["display_ref_he"], "פסחים נ״ו ע״א")
        self.assertEqual(audits["aud-1"]["blind_inputs"]["candidate_sefaria_ref"], "Pesachim 56a:7")

        self.assertTrue(ccb.sanitize_paraphrase_girsa_status(doc))
        self.assertEqual(doc["citations"][0]["verification"]["status"], "verified_paraphrase")
        self.assertNotIn("girsa_variant_note_he", doc["citations"][0]["diyuk_check"])

    def test_rashei_tevos_contextual_rules(self) -> None:
        cases = [
            ('עד שיבוא משיח ב"ד במהרה', 'ב"ד', "בן דוד"),
            ('קודם משיח ב"י במלחמה', 'ב"י', "בן יוסף"),
            ('שם הוי\' ב"ה וב"ש תמיד', 'וב"ש', "וברוך שמו"),
            ('מעין חטא משז"ל ר"ל וכדומה', 'ר"ל', "רחמנא ליצלן"),
            ('וכמ"ש האר"י ז"ל בכתבים', 'ז"ל', "זכרונו לברכה"),
            ('ובזוה"ק אמרו שם ת"ח מאי כתיב', 'ת"ח', "תא חזי"),
        ]
        for raw, abbr, expected in cases:
            rts = rtr.extract_rashei_tevos(raw, contextual_overrides={})
            matched = [r for r in rts if r["abbr"] == abbr]
            self.assertTrue(matched, msg=f"Missing {abbr} in {raw!r}")
            self.assertEqual(matched[0]["expanded_he"], expected)

    def test_editorial_sync_snaps_mid_word_quotes(self) -> None:
        raw = "כמו שאמרו הם שתבעל לטפסר תחילה ועיי"
        seg: dict[str, Any] = {
            "seg_index": 1,
            "source_raw": raw,
            "rashei_tevos": [],
            "editorial": {
                "punct_edits": [
                    {"raw_pos": raw.index("תבעל"), "replace_len": 0, "text": "’"},
                    {"raw_pos": raw.index("לטפסר") + len("לטפסר"), "replace_len": 0, "text": "‘"},
                ]
            },
        }
        sync_segment_editorial(seg, [], [])
        for pe in (seg.get("editorial") or {}).get("punct_edits") or []:
            rp = int(pe["raw_pos"])
            if pe["replace_len"] == 0 and pe["text"] in ("”", "“", "’", "‘") and 0 < rp < len(raw):
                self.assertFalse(
                    "\u05d0" <= raw[rp - 1] <= "\u05ea" and "\u05d0" <= raw[rp] <= "\u05ea",
                    msg=f"Mid-word quote remained at {rp} in {seg['editorial']['punct_edits']}",
                )

    def test_new_nikud_collocation_rules(self) -> None:
        rules = rnh._cached_rabbinic_rules(str(rnh.RABBINIC_RULES_PATH))
        self.assertGreaterEqual(len(rules), 35)
        for r in rules:
            self.assertEqual(strip_diacritics(r["target_pointed"]), strip_diacritics(r["stem"]))

        sample_raw = (
            "בשלימת נתמלא עברה פרי החג שבע פרות זמן השפעת גשמי "
            'מה שפעל הרמבן שמה וכענין רש"י חכמות חיצוניות שלימות הנפש '
            "והוציא מלבן וישתו וישכרו לסטר ימינא ומאנין דומיא"
        )
        words: list[str] = list(sample_raw.split())
        choices: list[str] = list(words)
        tags = ["existing" for _ in words]
        opts: list[list[str]] = [[] for _ in words]
        rnh.apply_collocation_guardrails(words, opts, choices, tags, rules=list(rules), learned_bigrams=[])
        joined = " ".join(choices)
        for expected in (
            "בִּשְׁלֵימַת",
            "עֶבְרָה",
            "פָּרֵי",
            "פָּרוֹת",
            "הַשְׁפָּעַת",
            "שֶׁפָּעַל",
            "שָׁמָּה",
            "וּכְעִנְיַן",
            "חִיצוֹנִיּוֹת",
            "שְׁלֵימוּת",
            "מִלִּבָּן",
            "וַיִּשְׁכְּרוּ",
            "יְמִינָא",
            "וּמָאנִין",
            "דּוּמְיָא",
        ):
            self.assertIn(expected, joined, msg=f"Expected {expected!r} in {joined!r}")

    def test_citation_scorer_reverse_bavli_amud_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.sqlite"
            with open_sqlite(db_path) as conn:
                conn.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, category TEXT, he_text TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                conn.execute(
                    "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
                    ("Shabbat 202:3", "bavli", "שפיר קאמרת מטלטלין", "שפיר קאמרת מטלטלין", "שבת ר״ב:ג׳"),
                )
                conn.commit()
            ctx = CitationCorpusContext.from_sqlite(db_path, needed_refs={"Shabbat 101b:3"})
            self.assertIn("Shabbat 101b:3", ctx.segments_by_ref)
            self.assertEqual(ctx.segments_by_ref["Shabbat 101b:3"]["he_text"], "שפיר קאמרת מטלטלין")
            with open_sqlite(db_path, readonly=True) as conn2:
                ctx2 = CitationCorpusContext()
                rec = ctx2.fetch_ref(conn2, "Shabbat 101b:3")
                self.assertIsNotNone(rec)
                assert rec is not None
                self.assertEqual(rec["he_text"], "שפיר קאמרת מטלטלין")

    def test_validate_data_new_hard_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            shards_dir = data_dir / "maamarim" / "chanukah"
            idx_dir = data_dir / "indexes"
            aud_dir = data_dir / "audits"
            shards_dir.mkdir(parents=True)
            idx_dir.mkdir(parents=True)
            aud_dir.mkdir(parents=True)

            seg_raw = "וַיְהִי בִּימֵי אוֹמֵר שֶׁתִּבָּעֵל פֶּה"
            seg_plain = strip_diacritics(seg_raw)
            shard = {
                "schema_version": "2.0.0",
                "maamar_id": "chanukah-5671-01",
                "volume_id": "bereishit",
                "section_id": "chanukah",
                "sequence_in_year": 1,
                "year": {
                    "hebrew": 'תרע"א',
                    "numeric": 5671,
                    "historical_era": "pre_wwi_sochatchov",
                    "era_label_he": "סוכטשוב",
                },
                "occasion": {"tags": ["chanukah"], "label_he": "חנוכה"},
                "title": {"header_he": "חנוכה תרעא", "dibur_hamatchil_he": "בימי מתתיהו"},
                "provenance": {
                    "sefaria_ref": "Shem MiShmuel, Chanukah 1",
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Chanukah.1",
                    "source_version_title": "Test",
                },
                "mavo": {
                    "summary_he": "סיכום קצר לדוגמה.",
                    "opening_anchor": {
                        "display_ref_he": "שבת כ״א ע״ב",
                        "sefaria_ref": "Shabbat 21b:10",
                        "sefaria_url": "https://www.sefaria.org/Shabbat.21b.10",
                        "focus_quote_he": "שתבעל",
                    },
                    "kushyos": [
                        {
                            "kushya_id": "k1",
                            "label_he": "קושיא א",
                            "question_he": "מה קשה כאן.",
                            "raised_in_seg": 1,
                            "resolved_in_segs": [1],
                        }
                    ],
                    "core_yesod": {"statement_he": "יסוד קצר.", "intellectual_roots": ["סוכטשוב"]},
                    "avodah_takeaway_he": "עבודה קצרה.",
                },
                "segments": [
                    {
                        "seg_index": 1,
                        "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:1",
                        "discourse_role": "tirutz",
                        "resolves_kushya_ids": ["k1"],
                        "source_raw": seg_plain,
                        "source_nikud": seg_raw,
                        "rashei_tevos": [],
                        "editorial": {
                            "punct_edits": [{"raw_pos": seg_plain.index("שתבעל"), "replace_len": 0, "text": "”"}]
                        },
                        "step_he": "מהלך קצר לבדיקה.",
                    }
                ],
                "citations": [
                    {
                        "citation_id": "cit-1",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": seg_plain[:5]},
                        "category": "bavli",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "display_ref_he": "שבת כ״א ע״ב",
                        "sefaria_ref": "Shabbat 21b:10",
                        "sefaria_url": "https://www.sefaria.org/Shabbat.21b.10",
                        "canonical_excerpt_he": "מַאי חֲנוּכָּה דְּתָנוּ רַבָּנַן",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "source_license": "Public Domain",
                        "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": 0.95,
                            "audit_id": "aud-1",
                            "accuracy_scores": {
                                "scorer_version": "1.2.0",
                                "composite_score": 0.9,
                                "weakest_dimension": "relevance",
                                "triage_tier": "high",
                                "dimensions": {
                                    "lexical_fidelity": 0.9,
                                    "relevance": 0.9,
                                    "topic_alignment": 0.9,
                                    "surrounding_context": 0.9,
                                    "work_authority_match": 0.9,
                                    "span_boundary_integrity": 1.0,
                                    "chain_coherence": 1.0,
                                    "chronological_plausibility": 1.0,
                                },
                                "action_flags": [],
                                "recommended_action": "none",
                            },
                        },
                    }
                ],
                "parallels": [
                    {
                        "parallel_id": "par-1",
                        "tier": "iyun",
                        "seg_index": 1,
                        "dibur_hamatchil_he": "בימי מתתיהו",
                        "target_work": {
                            "sefer_he": "שפת אמת",
                            "author_he": 'האדמו"ר בעל השפת אמת מגור',
                            "intellectual_stream": "kotzk_gur_peshischa",
                            "stream_label_he": "קוצק וגור",
                        },
                        "display_ref_he": "שפת אמת, בראשית, לחנוכה א׳:א׳",
                        "sefaria_ref": "Sefat Emet, Genesis, For Chanuka 1:1",
                        "sefaria_url": "https://www.sefaria.org/Sefat_Emet,_Genesis,_For_Chanuka.1.1",
                        "source_provider": "sefaria",
                        "source_license": "Public Domain",
                        "target_excerpt_he": "דבר נאה ומתקבל מאוד לחנוכה",
                        "relationship_type": "parallel_synthesis",
                        "footnote_he": "הערה קצרה לבדיקה.",
                        "guiding_question_he": "כיצד מאיר הדבר את היסוד?",
                        "verification": {
                            "status": "verified",
                            "audit_id": "aud-par-1",
                            "blind_target_thesis_he": "תורה שבעל פה ואור חנוכה.",
                            "blind_scores": {
                                "shared_anchor": 2,
                                "conceptual_depth": 4,
                                "pedagogical_value": 3,
                                "total": 9,
                            },
                        },
                    }
                ],
                "theme_memberships": [],
            }

            shard_rel = "data/maamarim/chanukah/chanukah-5671-01.json"
            shard_path = root / shard_rel
            toc = {
                "schema_version": "1.0.0",
                "volumes": [
                    {
                        "volume_id": "bereishit",
                        "category": "moadim",
                        "title_he": "מועדים",
                        "order": 1,
                        "sections": [
                            {
                                "section_id": "chanukah",
                                "title_he": "חנוכה",
                                "order": 1,
                                "section_type": "chag",
                                "sefaria_book_ref": "Shem MiShmuel, Chanukah",
                                "years": [
                                    {
                                        "year_numeric": 5671,
                                        "year_he": 'תרע"א',
                                        "historical_era": "pre_wwi_sochatchov",
                                        "era_label_he": "סוכטשוב",
                                        "maamarim": [
                                            {
                                                "maamar_id": "chanukah-5671-01",
                                                "sequence_in_year": 1,
                                                "occasion_tags": ["chanukah"],
                                                "occasion_label_he": "חנוכה",
                                                "header_he": "חנוכה תרעא",
                                                "dibur_hamatchil_he": "בימי מתתיהו",
                                                "one_line_summary_he": "סיכום קצר.",
                                                "sefaria_ref": "Shem MiShmuel, Chanukah 1",
                                                "shard_path": shard_rel,
                                                "stats": {
                                                    "segment_count": 1,
                                                    "word_count": 5,
                                                    "estimated_minutes": 2,
                                                    "citation_count": 1,
                                                    "parallel_count": 1,
                                                    "iyun_count": 1,
                                                    "ayen_od_count": 0,
                                                },
                                                "theme_ids": [],
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
                "chronological_years": [
                    {
                        "year_numeric": 5671,
                        "year_he": 'תרע"א',
                        "historical_era": "pre_wwi_sochatchov",
                        "historical_note_he": "תקופת סוכטשוב.",
                        "maamar_ids": ["chanukah-5671-01"],
                    }
                ],
                "special_occasions_index": [],
            }
            sources = {
                "schema_version": "1.0.0",
                "corpora": [
                    {
                        "corpus_id": "bavli",
                        "title_he": "תלמוד בבלי",
                        "order": 1,
                        "books": [
                            {
                                "book_slug": "shabbat",
                                "title_he": "שבת",
                                "canonical_order": 1,
                                "loci": [
                                    {
                                        "sefaria_ref": "Shabbat 21b:10",
                                        "sefaria_url": "https://www.sefaria.org/Shabbat.21b.10",
                                        "display_ref_he": "שבת כ״א ע״ב",
                                        "sort_key": "001",
                                        "canonical_snippet_he": "מאי חנוכה",
                                        "appearances": [
                                            {
                                                "maamar_id": "chanukah-5671-01",
                                                "seg_index": 1,
                                                "reference_kind": "citation",
                                                "ref_id": "cit-1",
                                                "role_in_maamar": "proof_text",
                                                "role_label_he": "ראיה",
                                                "year_he": 'תרע"א',
                                                "section_title_he": "חנוכה",
                                                "maamar_header_he": "חנוכה תרעא",
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "corpus_id": "chassidus_acharonim",
                        "title_he": "חסידות ואחרונים",
                        "order": 2,
                        "books": [
                            {
                                "book_slug": "sefat-emet",
                                "title_he": "שפת אמת",
                                "canonical_order": 1,
                                "loci": [
                                    {
                                        "sefaria_ref": "Sefat Emet, Genesis, For Chanuka 1:1",
                                        "sefaria_url": "https://www.sefaria.org/Sefat_Emet,_Genesis,_For_Chanuka.1.1",
                                        "display_ref_he": "שפת אמת, בראשית, לחנוכה א׳:א׳",
                                        "sort_key": "001",
                                        "canonical_snippet_he": "דבר נאה",
                                        "appearances": [
                                            {
                                                "maamar_id": "chanukah-5671-01",
                                                "seg_index": 1,
                                                "reference_kind": "parallel_footnote",
                                                "ref_id": "par-1",
                                                "role_in_maamar": "parallel_synthesis",
                                                "role_label_he": "מוטיב משותף",
                                                "year_he": 'תרע"א',
                                                "section_title_he": "חנוכה",
                                                "maamar_header_he": "חנוכה תרעא",
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                ],
            }
            topics = {
                "schema_version": "1.0.0",
                "facets": [{"facet_id": "avodah", "label_he": "עבודת ה'", "description_he": "עבודה"}],
                "topics": [
                    {
                        "topic_id": "chanukah-light",
                        "facet_id": "avodah",
                        "term_he": "אור חנוכה",
                        "glossary_definition_he": "הארה עליונה.",
                        "related_topic_ids": [],
                        "occurrences": [
                            {
                                "maamar_id": "chanukah-5671-01",
                                "seg_indices": [1],
                                "centrality": "primary_axis",
                                "angle_summary_he": "אור הגנוז.",
                                "audit_id": "aud-thm-1",
                            }
                        ],
                    }
                ],
            }
            themes = {
                "schema_version": "1.0.0",
                "themes": [
                    {
                        "theme_id": "chanukah-inner-light",
                        "title_he": "אור הגנוז בחנוכה",
                        "core_question_he": "מה עניינה של הדלקה?",
                        "executive_synthesis_he": "גילוי האור.",
                        "related_topic_ids": ["chanukah-light"],
                        "shared_canonical_anchors": [
                            {"sefaria_ref": "Shabbat 21b:10", "display_ref_he": "שבת כ״א ע״ב"}
                        ],
                        "study_pathway": [
                            {
                                "step": 1,
                                "maamar_id": "chanukah-5671-01",
                                "section_title_he": "חנוכה",
                                "year_he": 'תרע"א',
                                "pathway_role": "foundational_yesod",
                                "pathway_role_label_he": "יסוד",
                                "distinctive_angle_he": "ראשית הדבר.",
                            },
                            {
                                "step": 2,
                                "maamar_id": "chanukah-5671-01",
                                "section_title_he": "חנוכה",
                                "year_he": 'תרע"א',
                                "pathway_role": "avodah_culmination",
                                "pathway_role_label_he": "סיום",
                                "distinctive_angle_he": "סיכום הדבר.",
                            },
                        ],
                        "verification": {"status": "verified", "coherence_score": 0.9, "audit_id": "aud-thm-1"},
                    }
                ],
            }
            manifest = {
                "schema_version": "1.0.0",
                "dataset_stage": "pilot_sections",
                "generated_at": "2026-12-14T00:00:00Z",
                "work": {
                    "title_he": "שם משמואל",
                    "author_he": 'האדמו"ר רבי שמואל בורנשטיין מסוכטשוב',
                    "dynasty_he": "קוצק – סוכטשוב",
                    "years_active_he": "תרס״ה–תרפ״ו",
                },
                "provenance": {
                    "primary_source": "Sefaria",
                    "sefaria_index_title": "Shem MiShmuel",
                    "nikud_pipeline": "Dicta",
                    "license_note": "CC0",
                    "ai_disclosure_he": "בדיקה.",
                    "source_licenses": [
                        {
                            "provider_id": "sefaria",
                            "name_he": "ספריא",
                            "name_en": "Sefaria",
                            "license_summary_he": "ציבורי",
                            "license_summary_en": "Public Domain",
                            "license_url": "https://www.sefaria.org/terms",
                            "attribution_url": "https://www.sefaria.org",
                            "item_count": 2,
                        }
                    ],
                },
                "verification_summary": {
                    "total_sections": 1,
                    "total_maamarim": 1,
                    "total_segments": 1,
                    "local_db_indexed_segments": 1,
                    "citations_verified_deterministic": 1,
                    "citations_verified_blind_agent": 0,
                    "citations_unconfirmed_marked": 0,
                    "parallels_verified_blind_agent": 1,
                    "parallels_tier1_iyun": 1,
                    "parallels_tier2_ayen_od": 0,
                    "parallels_rejected_by_verifier": 0,
                    "themes_verified_blind_agent": 1,
                },
                "entrypoints": {
                    "toc": "data/toc.json",
                    "topic_index": "data/indexes/topics.json",
                    "source_index": "data/indexes/sources.json",
                    "themes": "data/themes.json",
                    "maamar_shard_pattern": "data/maamarim/{section_id}/{maamar_id}.json",
                    "audits": "data/audits/audits.json",
                    "unresolved_sources": "data/unresolved_sources.json",
                },
            }
            audits_doc = {
                "schema_version": "1.0.0",
                "audits": [
                    {
                        "audit_id": "aud-1",
                        "connection_class": "citation",
                        "target_object_id": "cit-1",
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": "Shem MiShmuel, Chanukah 1:1",
                            "candidate_sefaria_ref": "Shabbat 21b:10",
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": True,
                            "ngram_jaccard_overlap": 0.9,
                        },
                        "verdict": "accepted",
                    },
                    {
                        "audit_id": "aud-par-1",
                        "connection_class": "parallel_footnote",
                        "target_object_id": "par-1",
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": "Shem MiShmuel, Chanukah 1:1",
                            "candidate_sefaria_ref": "Sefat Emet, Genesis, For Chanuka 1:1",
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": True,
                            "ngram_jaccard_overlap": 0.9,
                        },
                        "verdict": "accepted",
                    },
                    {
                        "audit_id": "aud-thm-1",
                        "connection_class": "theme_cluster",
                        "target_object_id": "chanukah-inner-light",
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": "Shem MiShmuel, Chanukah 1",
                            "candidate_sefaria_ref": "Shabbat 21b:10",
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": True,
                            "ngram_jaccard_overlap": 0.9,
                        },
                        "verdict": "accepted",
                    },
                ],
            }
            unresolved_doc = {
                "schema_version": "1.0.0",
                "generated_at": "2026-12-14T00:00:00Z",
                "description": "Test",
                "summary": {
                    "total_unresolved_citations": 0,
                    "unique_sources": 0,
                    "by_category": {},
                    "by_reason": {},
                    "by_resolution_status": {},
                },
                "entries": [],
            }
            (data_dir / "toc.json").write_text(json.dumps(toc, ensure_ascii=False), encoding="utf-8")
            (data_dir / "themes.json").write_text(json.dumps(themes, ensure_ascii=False), encoding="utf-8")
            (data_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            (data_dir / "unresolved_sources.json").write_text(
                json.dumps(unresolved_doc, ensure_ascii=False), encoding="utf-8"
            )
            (idx_dir / "sources.json").write_text(json.dumps(sources, ensure_ascii=False), encoding="utf-8")
            (idx_dir / "topics.json").write_text(json.dumps(topics, ensure_ascii=False), encoding="utf-8")
            (aud_dir / "audits.json").write_text(json.dumps(audits_doc, ensure_ascii=False), encoding="utf-8")

            def run_vd(cur_shard: dict[str, Any]) -> int:
                shard_path.write_text(json.dumps(cur_shard, ensure_ascii=False), encoding="utf-8")
                with (
                    mock.patch.object(vd, "ROOT", root),
                    mock.patch.object(vd, "DATA_DIR", data_dir),
                    mock.patch.object(sys, "argv", ["validate_data.py"]),
                ):
                    return vd.main()

            # Baseline valid shard passes
            self.assertEqual(run_vd(shard), 0)

            # 1. Mid-word quote insertion in punct_edits fails
            bad1 = json.loads(json.dumps(shard))
            bad1["segments"][0]["editorial"]["punct_edits"][0]["raw_pos"] = seg_plain.index("שתבעל") + 1
            self.assertEqual(run_vd(bad1), 1)

            # 2. Kushya/segment desync fails (both directions)
            bad2 = json.loads(json.dumps(shard))
            bad2["segments"][0]["resolves_kushya_ids"] = []
            self.assertEqual(run_vd(bad2), 1)
            bad2b = json.loads(json.dumps(shard))
            bad2b["mavo"]["kushyos"][0]["resolved_in_segs"] = []
            self.assertEqual(run_vd(bad2b), 1)

            # 3. verified_girsa_variant on paraphrase fails
            bad3 = json.loads(json.dumps(shard))
            bad3["citations"][0]["citation_mode"] = "paraphrase"
            bad3["citations"][0]["verification"]["status"] = "verified_girsa_variant"
            self.assertEqual(run_vd(bad3), 1)

            # 4. POST_1926_ANACHRONISM fails
            bad4 = json.loads(json.dumps(shard))
            bad4["citations"][0]["verification"]["accuracy_scores"]["action_flags"] = ["POST_1926_ANACHRONISM"]
            self.assertEqual(run_vd(bad4), 1)

            # 5. Missing accuracy_scores fails
            bad5 = json.loads(json.dumps(shard))
            bad5["citations"][0]["verification"].pop("accuracy_scores")
            self.assertEqual(run_vd(bad5), 1)

            # 6. 1-indexed Bavli amud ref fails
            bad6 = json.loads(json.dumps(shard))
            bad6["citations"][0]["sefaria_ref"] = "Pesachim 111:7"
            self.assertEqual(run_vd(bad6), 1)

            # 7. Raw Otzaria chunk ID in parallel or citation display_ref_he fails
            bad7 = json.loads(json.dumps(shard))
            bad7["parallels"][0]["display_ref_he"] = "אבני נזר#4520"
            self.assertEqual(run_vd(bad7), 1)
            bad7b = json.loads(json.dumps(shard))
            bad7b["citations"][0]["display_ref_he"] = "אבני נזר#4520"
            self.assertEqual(run_vd(bad7b), 1)


if __name__ == "__main__":
    unittest.main()
