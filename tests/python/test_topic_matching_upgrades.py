#!/usr/bin/env python3
"""
Deterministic Unit Test Suite for Topic Matching, Citation Chains,
7-Strata Parallel Retrieval, Temporal Self-References, and Beit Midrash Graph.

100% Python stdlib (`unittest`) so tests run offline in CI and local sandboxes.
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_beit_midrash_graph as bbmg  # noqa: E402
import citation_chain_builder as ccb  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
import external_source_resolver as esr  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import maamar_splitter as ms  # noqa: E402
import temporal_selfref_resolver as tsr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
import validate_data as vd  # noqa: E402


class TestTopicMatchingUpgrades(unittest.TestCase):
    def test_parenthetical_work_parsing(self) -> None:
        work, loc, _auth, _en = uss.parse_work_and_locus("הגדה של פסח (אנוס על פי הדיבור)")
        self.assertEqual(work, "הגדה של פסח")
        self.assertEqual(loc, "אנוס על פי הדיבור")

        w2, l2, _a2, _e2 = uss.parse_work_and_locus('פני יהושע על שבת כ"א ע"ב')
        self.assertEqual(w2, "פני יהושע")
        self.assertEqual(l2, 'על שבת כ"א ע"ב')

    def test_aramaic_and_abbr_matching(self) -> None:
        sc = czm.asymmetric_word_overlap(
            'קוב"ה אסתכל באורייתא',
            "קודשא בריך הוא אסתכל באוריתא וברא עלמא",
        )
        self.assertGreaterEqual(sc, 0.85)

    def test_zohar_fallback_mismatch_guard(self) -> None:
        bad = {"indexTitle": "Tikkunei Zohar", "ref": "Tikkunei Zohar 1a", "he": ["רבי שמעון אזל ליה"]}
        good = {"indexTitle": "Zohar", "ref": "Zohar 2:85a", "he": ["תא חזי רזא דמלה"]}
        self.assertFalse(ftr.verify_fetched_ref_matches_requested("Zohar 2:85a", bad))
        self.assertTrue(ftr.verify_fetched_ref_matches_requested("Zohar 2:85a", good))

        bad_comm = {"indexTitle": "Tosafot on Pesachim", "he": ['אומר ר"י']}
        good_comm = {"indexTitle": "Tosafot on Shabbat", "he": ['אומר ר"י']}
        self.assertFalse(ftr.verify_fetched_ref_matches_requested("Tosafot on Shabbat 22a", bad_comm))
        self.assertTrue(ftr.verify_fetched_ref_matches_requested("Tosafot on Shabbat 22a", good_comm))

    def test_hebrew_ref_resolver_liturgy_and_zohar(self) -> None:
        self.assertEqual(hrr.resolve_hebrew_ref("Zohar 2:85a"), "זוהר הקדוש ח״ב, דף פ״ה ע״א")
        self.assertEqual(hrr.resolve_hebrew_ref("Yosippon 10"), "ספר יוסיפון י׳")
        m_ref = hrr.resolve_hebrew_ref("Mekhilta DeRabbi Shimon bar Yochai 12")
        self.assertIn("מכילתא דרבי שמעון בר יוחאי", m_ref)
        c_ref = hrr.resolve_hebrew_ref("Chiddushei Halachot on Shabbat 21b")
        self.assertIn("שבת כ״א ע״ב", c_ref)

    def test_provider_precedence_prefers_sefaria_over_dicta(self) -> None:
        self.assertLess(esr.PROVIDER_PREFERENCE["sefaria"], esr.PROVIDER_PREFERENCE["otzaria"])
        self.assertLess(esr.PROVIDER_PREFERENCE["otzaria"], esr.PROVIDER_PREFERENCE["dicta_library"])

    def test_chunk_external_text_preserves_word_boundaries(self) -> None:
        sample = ("מלתא דאיתא בגמרא קדישא דבני מערבא " * 40).strip()
        chunks = esr._chunk_external_text(sample, max_len=160)
        self.assertGreater(len(chunks), 1)
        for ch in chunks:
            self.assertFalse(ch.startswith(("א", "ת")) and not sample.startswith(ch[:4]))
            # Every chunk must consist cleanly of whole words present in sample
            for w in ch.split():
                self.assertIn(w, sample.split())

    def test_chronograms_and_multi_section_occasions(self) -> None:
        yr1, _ = ms.parse_year_and_occasion('שנת עת"ר', ('תר"ע', 5670), "devarim", "parsha")
        self.assertEqual(yr1, ('תר"ע', 5670))
        yr2, _ = ms.parse_year_and_occasion('שנת תשרע"ו', ('תרע"א', 5671), "vaetchanan", "parsha")
        self.assertEqual(yr2, ('תרע"ו', 5676))
        yr3, _ = ms.parse_year_and_occasion('שנת תער"ב', ('תרע"א', 5671), "ki-teitzei", "parsha")
        self.assertEqual(yr3, ('תרע"ב', 5672))
        yr4, occ4 = ms.parse_year_and_occasion('שנת עטר"ת ר"ה יום א׳', ('תר"ע', 5670), "rosh-hashanah", "moed")
        self.assertEqual(yr4, ('תרע"ט', 5679))
        self.assertIn("rosh_hashanah_day1", occ4["tags"])
        _, occ_p = ms.parse_year_and_occasion("פסח חול המועד ליל ז' דפסח", ('תרע"א', 5671), "passover", "moed")
        self.assertIn("shevii_shel_pesach", occ_p["tags"])

    def test_citation_chain_builder_dedup_and_unavailable_intermediaries(self) -> None:
        raw_seg = (
            'כמו שכתב אבני נזר וז"ל והנה ויאמר יצחק אל יעקב גשה נא ואמשך בני. '
            "וזו מובא בזוהר בפה א וגם בסוף הדבור בזוהר בפה א יש לומר בזה דווקא גשה נא."
        )
        i_av = raw_seg.index("אבני נזר")
        i_verse = raw_seg.index("ויאמר יצחק")
        i_z1 = raw_seg.index("בזוהר בפה א")
        i_z2 = raw_seg.rindex("בזוהר בפה א")
        i_diyuk = raw_seg.index("דווקא גשה נא")

        shard_cits: list[dict[str, Any]] = [
            {
                "citation_id": "cit-t-01",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": i_av,
                    "char_end": i_verse + len("ויאמר יצחק אל יעקב גשה נא ואמשך בני"),
                    "exact_text": raw_seg[i_av : i_verse + len("ויאמר יצחק אל יעקב גשה נא ואמשך בני")],
                },
                "category": "acharonim_chassidus",
                "usage_role": "proof_text",
                "display_ref_he": "אבני נזר",
                "sefaria_ref": "External:אבני נזר",
                "sefaria_url": "",
                "canonical_excerpt_he": "",
                "source_text_available": False,
                "source_provider": "unavailable",
                "unresolved_source_id": "unres-cit-t-01",
            },
            {
                "citation_id": "cit-t-02",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": i_verse,
                    "char_end": i_verse + len("ויאמר יצחק"),
                    "exact_text": "ויאמר יצחק",
                },
                "category": "tanach",
                "usage_role": "diyuk_wording",
                "display_ref_he": "בראשית כ״ז:כ״א",
                "sefaria_ref": "Genesis 27:21",
                "sefaria_url": "https://www.sefaria.org/Genesis.27.21",
                "canonical_excerpt_he": "ויאמר יצחק אל יעקב גשה נא ואמשך בני",
                "source_text_available": True,
                "source_provider": "sefaria",
            },
            {
                "citation_id": "cit-t-03",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": i_z1,
                    "char_end": i_z1 + len("בזוהר בפה א"),
                    "exact_text": "בזוהר בפה א",
                },
                "category": "zohar_kabbalah",
                "usage_role": "supporting_illustration",
                "display_ref_he": "זוהר ח״ב פ״ה ע״א",
                "sefaria_ref": "Zohar 2:85a",
                "sefaria_url": "https://www.sefaria.org/Zohar.2.85a",
                "canonical_excerpt_he": "תא חזי",
                "source_text_available": True,
                "source_provider": "sefaria",
            },
            {
                "citation_id": "cit-t-04",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": i_z2,
                    "char_end": i_z2 + len("בזוהר בפה א"),
                    "exact_text": "בזוהר בפה א",
                },
                "category": "zohar_kabbalah",
                "usage_role": "supporting_illustration",
                "display_ref_he": "זוהר ח״ב פ״ה ע״א",
                "sefaria_ref": "Zohar 2:85a",
                "sefaria_url": "https://www.sefaria.org/Zohar.2.85a",
                "canonical_excerpt_he": "תא חזי",
                "source_text_available": True,
                "source_provider": "sefaria",
            },
        ]
        shard: dict[str, Any] = {
            "maamar_id": "test-shard-01",
            "section_id": "chanukah",
            "segments": [{"seg_index": 1, "discourse_role": "body", "source_raw": raw_seg}],
            "citations": shard_cits,
            "parallels": [],
            "mavo": {"core_yesod": {"statement_he": "יסוד"}},
        }
        self.assertGreaterEqual(i_diyuk, 0)
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as _con:
            ccb.process_shard_chains_and_diyuk(shard, sqlite_cur=_con.cursor(), audits_by_id={}, lic_resolver=None)
        res_cits: list[dict[str, Any]] = shard["citations"]
        self.assertEqual(len(res_cits), 3)
        self.assertTrue(any(c.get("usage_role") == "opening_catalyst" for c in res_cits))

        cit_z = next(c for c in res_cits if c["sefaria_ref"] == "Zohar 2:85a")
        self.assertEqual(len(cit_z.get("extra_anchors") or []), 1)

        cit_outer = next(c for c in res_cits if c["citation_id"] == "cit-t-01")
        cit_inner = next(c for c in res_cits if c["citation_id"] == "cit-t-02")
        self.assertEqual(cit_outer["chain_children"][0]["citation_id"], "cit-t-02")
        self.assertEqual(cit_inner["cited_via"][0]["citation_id"], "cit-t-01")
        self.assertFalse(cit_inner["cited_via"][0]["source_text_available"])
        self.assertEqual(cit_inner["cited_via"][0]["source_provider"], "unavailable")
        self.assertTrue(cit_inner.get("diyuk_check", {}).get("has_verbal_diyuk"))

    def test_temporal_selfref_resolver_all_sections_and_db(self) -> None:
        cues = tsr.extract_self_ref_cues(
            "כבר אמרנו בשבת העבר ובפ' נח ענין האור הגנוז וכן אשתקד בארנו זה",
            "chanukah",
        )
        kinds = {c.kind for c in cues}
        self.assertTrue({"prev_parsha", "named_section", "prev_year"} <= kinds)
        # Ensure external midrash/zohar parsha cues are rejected cleanly
        ext_only = tsr.extract_self_ref_cues("איתא במדרש פ' נח וכן בזוהר פ' וישב", "chanukah")
        self.assertEqual(ext_only, [])

        with tempfile.TemporaryDirectory() as tmpd:
            dbp = Path(tmpd) / "test.sqlite"
            con = sqlite3.connect(str(dbp))
            con.execute(
                """CREATE TABLE shem_mishmuel_corpus (
                    unit_ref TEXT PRIMARY KEY, section_id TEXT, section_title_he TEXT,
                    volume_id TEXT, chapter INT, start_seg INT, end_seg INT,
                    year_he TEXT, year_num INT, occasion_he TEXT, sefaria_url TEXT,
                    he_text TEXT, he_consonants TEXT, word_count INT, he_ref TEXT
                )"""
            )
            con.execute(
                "INSERT INTO shem_mishmuel_corpus VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "Shem MiShmuel, Noach 1",
                    "noach",
                    "נח",
                    "bereishis",
                    1,
                    1,
                    3,
                    'תרע"ה',
                    5675,
                    "שבת",
                    "https://www.sefaria.org/Shem_MiShmuel,_Noach.1",
                    "תיבת נח הוא סוד הדבקות באור האלהי והצלת הנפש ממבול היצר",
                    "תיבת נח הוא סוד הדבקות באור האלהי והצלת הנפש ממבול היצר",
                    32,
                    "שם משמואל, נח א׳",
                ),
            )
            res = tsr.resolve_self_refs_for_unit(
                con,
                unit_ref="Shem MiShmuel, Lech Lecha 1",
                section_id="lech-lecha",
                year_num=5675,
                chapter=1,
                unit_text="כבר אמרנו בפרשת נח בסוד תיבת נח הדבקות באור האלהי והצלת הנפש ממבול היצר",
            )
            con.close()
            self.assertEqual(len(res), 1)
            self.assertTrue(res[0]["explicit_author_self_ref"])
            self.assertEqual(res[0]["target_ref"], "Shem MiShmuel, Noach 1")

    def test_beit_midrash_graph_conforms_to_schema(self) -> None:
        maamar_schema = vd.load_json(ROOT / "schema" / "maamar.schema.json")
        graph_schema = vd.load_json(ROOT / "schema" / "graph.schema.json")
        shards: dict[str, dict[str, Any]] = {
            "m-one": {
                "schema_version": "1.0.0",
                "maamar_id": "m-one",
                "volume_id": "bereishis",
                "section_id": "vayeshev",
                "sequence_in_year": 1,
                "title": {"header_he": "מאמר ראשון", "dibur_hamatchil_he": "משל למלך"},
                "year": {
                    "hebrew": 'תרע"א',
                    "numeric": 5671,
                    "historical_era": "pre_wwi_sochatchov",
                    "era_label_he": "סוכטשוב",
                },
                "occasion": {"tags": ["shabbos_parsha"], "label_he": "שבת וישב"},
                "provenance": {
                    "sefaria_ref": "Shem MiShmuel, Vayeshev 1",
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel%2C_Vayeshev.1",
                    "source_version_title": "Shem MiShmuel Warsaw",
                },
                "mavo": {
                    "summary_he": "מבוא קצר למאמר",
                    "opening_anchor": {
                        "display_ref_he": "בראשית ל״ז:א׳",
                        "sefaria_ref": "Genesis 37:1",
                        "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                        "focus_quote_he": "וישב יעקב",
                    },
                    "kushyos": [
                        {
                            "kushya_id": "k1",
                            "label_he": "קושיא",
                            "question_he": "למה ביקש יעקב לישב בשלווה?",
                            "raised_in_seg": 1,
                            "resolved_in_segs": [1],
                        }
                    ],
                    "core_yesod": {"statement_he": "השלווה מתגלה מתוך העבודה.", "intellectual_roots": ["סוכטשוב"]},
                    "avodah_takeaway_he": "לעבוד מתוך שמחה.",
                },
                "segments": [
                    {
                        "seg_index": 1,
                        "sefaria_segment_ref": "Shem MiShmuel, Vayeshev 1:1",
                        "discourse_role": "opening_quote",
                        "source_raw": "משל למלך שבנה ארמון לבנו והמתין שייכנס אליו.",
                        "source_nikud": "משל למלך שבנה ארמון לבנו והמתין שייכנס אליו.",
                        "rashei_tevos": [],
                    }
                ],
                "citations": [
                    {
                        "citation_id": "cit-m-one-01",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "משל ל"},
                        "category": "tanach",
                        "citation_mode": "paraphrase",
                        "usage_role": "opening_catalyst",
                        "display_ref_he": "בראשית ל״ז:א׳",
                        "sefaria_ref": "Genesis 37:1",
                        "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                        "canonical_excerpt_he": "וישב יעקב בארץ מגורי אביו",
                        "source_text_available": True,
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": 0.95,
                            "audit_id": "aud-1",
                        },
                    },
                    {
                        "citation_id": "cit-m-one-02",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "משל ל"},
                        "category": "rishonim",
                        "citation_mode": "paraphrase",
                        "usage_role": "proof_text",
                        "display_ref_he": 'רמב"ם, הלכות שבת א׳:א׳',
                        "sefaria_ref": "Mishneh Torah, Sabbath 1:1",
                        "sefaria_url": "https://www.sefaria.org/Mishneh_Torah%2C_Sabbath.1.1",
                        "canonical_excerpt_he": "שביתת עשור מלאכה",
                        "source_text_available": True,
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": 0.95,
                            "audit_id": "aud-2",
                        },
                    },
                ],
                "parallels": [
                    {
                        "parallel_id": "par-m-one-01",
                        "tier": "iyun",
                        "seg_index": 1,
                        "dibur_hamatchil_he": "משל למלך",
                        "target_work": {
                            "sefer_he": "נצח ישראל",
                            "author_he": 'מהר"ל מפראג',
                            "intellectual_stream": "maharal",
                            "stream_label_he": 'מהר"ל',
                        },
                        "display_ref_he": "נצח ישראל א׳:א׳",
                        "sefaria_ref": "Netzach Yisrael 1:1",
                        "sefaria_url": "https://www.sefaria.org/Netzach_Yisrael.1.1",
                        "target_excerpt_he": "ענין הגאולה והשלווה",
                        "relationship_type": "lineage_root",
                        "footnote_he": 'יסוד המהר"ל',
                        "shared_anchors": ["Genesis 37:1"],
                        "verification": {
                            "status": "verified",
                            "audit_id": "aud-p1",
                            "blind_scores": {
                                "shared_anchor": 1,
                                "conceptual_depth": 4,
                                "pedagogical_value": 3,
                                "total": 8,
                            },
                            "blind_target_thesis_he": "ענין השלווה והגאולה",
                        },
                    },
                    {
                        "parallel_id": "par-m-one-02",
                        "tier": "ayen_od",
                        "seg_index": 1,
                        "dibur_hamatchil_he": "משל למלך",
                        "target_work": {
                            "sefer_he": "אבני נזר",
                            "author_he": "סוכטשוב",
                            "intellectual_stream": "sochatchov_avnei_nezer",
                            "stream_label_he": "סוכטשוב",
                        },
                        "display_ref_he": "אבני נזר",
                        "sefaria_ref": "Otzaria:אבני נזר א",
                        "sefaria_url": "",
                        "target_excerpt_he": "דין שבת וחנוכה",
                        "relationship_type": "halachic_bridge",
                        "footnote_he": "סברת האבני נזר",
                        "verification": {
                            "status": "verified",
                            "audit_id": "aud-p2",
                            "blind_scores": {
                                "shared_anchor": 1,
                                "conceptual_depth": 3,
                                "pedagogical_value": 2,
                                "total": 6,
                            },
                            "blind_target_thesis_he": "דין הלכתי בשבת",
                        },
                    },
                ],
                "theme_memberships": [],
            },
            "m-two": {
                "schema_version": "1.0.0",
                "maamar_id": "m-two",
                "volume_id": "moadim",
                "section_id": "chanukah",
                "sequence_in_year": 1,
                "title": {"header_he": "מאמר שני", "dibur_hamatchil_he": "כמשל למלך"},
                "year": {
                    "hebrew": 'תרע"ב',
                    "numeric": 5672,
                    "historical_era": "pre_wwi_sochatchov",
                    "era_label_he": "סוכטשוב",
                },
                "occasion": {"tags": ["chanukah_general"], "label_he": "חנוכה"},
                "provenance": {
                    "sefaria_ref": "Shem MiShmuel, Chanukah 1",
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel%2C_Chanukah.1",
                    "source_version_title": "Shem MiShmuel Warsaw",
                },
                "mavo": {
                    "summary_he": "מבוא קצר למאמר שני",
                    "opening_anchor": {
                        "display_ref_he": "בראשית ל״ז:א׳",
                        "sefaria_ref": "Genesis 37:1",
                        "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                        "focus_quote_he": "וישב יעקב",
                    },
                    "kushyos": [],
                    "core_yesod": {"statement_he": "אור הנר מאיר בחושך.", "intellectual_roots": ["סוכטשוב"]},
                    "avodah_takeaway_he": "להאיר בחושך.",
                },
                "segments": [
                    {
                        "seg_index": 1,
                        "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:1",
                        "discourse_role": "opening_quote",
                        "source_raw": "כמשל למלך המדליק נר באפילה ומגלה אורו לבניו.",
                        "source_nikud": "כמשל למלך המדליק נר באפילה ומגלה אורו לבניו.",
                        "rashei_tevos": [],
                    }
                ],
                "citations": [
                    {
                        "citation_id": "cit-m-two-01",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "כמשל "},
                        "category": "tanach",
                        "citation_mode": "paraphrase",
                        "usage_role": "kushya_target",
                        "display_ref_he": "בראשית ל״ז:א׳",
                        "sefaria_ref": "Genesis 37:1",
                        "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                        "canonical_excerpt_he": "וישב יעקב בארץ מגורי אביו",
                        "source_text_available": True,
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": 0.95,
                            "audit_id": "aud-3",
                        },
                    },
                    {
                        "citation_id": "cit-m-two-02",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "כמשל "},
                        "category": "rishonim",
                        "citation_mode": "paraphrase",
                        "usage_role": "proof_text",
                        "display_ref_he": 'רמב"ם, הלכות שבת א׳:א׳',
                        "sefaria_ref": "Mishneh Torah, Sabbath 1:1",
                        "sefaria_url": "https://www.sefaria.org/Mishneh_Torah%2C_Sabbath.1.1",
                        "canonical_excerpt_he": "שביתת עשור מלאכה",
                        "source_text_available": True,
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": 0.95,
                            "audit_id": "aud-4",
                        },
                    },
                ],
                "parallels": [],
                "theme_memberships": [],
            },
        }
        shard_errs = vd.ValidationErrorList()
        for mid, doc in shards.items():
            vd.validate_against_schema(doc, maamar_schema, maamar_schema, mid, shard_errs)
        self.assertEqual(shard_errs.errors, [])

        gdoc = bbmg.build_graph(shards, db_path=Path("/nonexistent.sqlite"), out_path=None)
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(gdoc, graph_schema, graph_schema, "graph", errs)
        self.assertEqual(errs.errors, [])
        for km in gdoc["kushya_matrix"]:
            for occ in km["occurrences"]:
                self.assertIn(occ["year_he"], {'תרע"א', 'תרע"ב'})
                self.assertIn(occ["year_num"], {5671, 5672})
        for msh in gdoc["mashal_index"]:
            for occ in msh["occurrences"]:
                self.assertIn(occ["year_he"], {'תרע"א', 'תרע"ב'})
        for trd in gdoc["lineage_triads"]:
            self.assertIn(trd["year_he"], {'תרע"א', 'תרע"ב'})
        for br in gdoc["rare_pair_bridges"]:
            for occ in br.get("maamar_occurrences", []):
                self.assertIn(occ["year_he"], {'תרע"א', 'תרע"ב'})
        for hlb in gdoc["halacha_bridge_graph"]:
            for occ in hlb["occurrences"]:
                self.assertIn(occ["year_he"], {'תרע"א', 'תרע"ב'})
        self.assertGreaterEqual(gdoc["stats"]["kushya_clusters"], 1)
        self.assertGreaterEqual(gdoc["stats"]["mashal_clusters"], 1)
        self.assertGreaterEqual(gdoc["stats"]["lineage_triads_count"], 1)
        self.assertGreaterEqual(gdoc["stats"]["rare_pair_bridges_count"], 1)
        self.assertGreaterEqual(gdoc["stats"]["halacha_bridges_count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
