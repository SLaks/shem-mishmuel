#!/usr/bin/env python3
"""
Deterministic Unit Test Suite for Topic Matching, Citation Chains,
7-Strata Parallel Retrieval, Temporal Self-References, and Beit Midrash Graph.

100% Python stdlib (`unittest`) so tests run offline in CI and local sandboxes.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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

        bad_comm = {"indexTitle": "Tosafot on Pesachim", "he": ["אומר ר\"י"]}
        good_comm = {"indexTitle": "Tosafot on Shabbat", "he": ["אומר ר\"י"]}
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
            "כמו שכתב אבני נזר וז\"ל והנה ויאמר יצחק אל יעקב גשה נא ואמשך בני. "
            "וזו מובא בזוהר בפה א וגם בסוף הדבור בזוהר בפה א יש לומר בזה דווקא גשה נא."
        )
        i_av = raw_seg.index("אבני נזר")
        i_verse = raw_seg.index("ויאמר יצחק")
        i_z1 = raw_seg.index("בזוהר בפה א")
        i_z2 = raw_seg.rindex("בזוהר בפה א")
        i_diyuk = raw_seg.index("דווקא גשה נא")

        shard = {
            "maamar_id": "test-shard-01",
            "section_id": "chanukah",
            "segments": [{"seg_index": 1, "discourse_role": "body", "source_raw": raw_seg}],
            "citations": [
                {
                    "citation_id": "cit-t-01",
                    "seg_index": 1,
                    "source_anchor": {"char_start": i_av, "char_end": i_verse + len("ויאמר יצחק אל יעקב גשה נא ואמשך בני"), "exact_text": raw_seg[i_av : i_verse + len("ויאמר יצחק אל יעקב גשה נא ואמשך בני")]},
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
                    "source_anchor": {"char_start": i_verse, "char_end": i_verse + len("ויאמר יצחק"), "exact_text": "ויאמר יצחק"},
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
                    "source_anchor": {"char_start": i_z1, "char_end": i_z1 + len("בזוהר בפה א"), "exact_text": "בזוהר בפה א"},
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
                    "source_anchor": {"char_start": i_z2, "char_end": i_z2 + len("בזוהר בפה א"), "exact_text": "בזוהר בפה א"},
                    "category": "zohar_kabbalah",
                    "usage_role": "supporting_illustration",
                    "display_ref_he": "זוהר ח״ב פ״ה ע״א",
                    "sefaria_ref": "Zohar 2:85a",
                    "sefaria_url": "https://www.sefaria.org/Zohar.2.85a",
                    "canonical_excerpt_he": "תא חזי",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                },
            ],
            "parallels": [],
            "mavo": {"core_yesod": {"statement_he": "יסוד"}},
        }
        self.assertGreaterEqual(i_diyuk, 0)
        ccb.process_shard_chains_and_diyuk(shard)
        self.assertEqual(len(shard["citations"]), 3)
        self.assertTrue(any(c.get("usage_role") == "opening_catalyst" for c in shard["citations"]))

        cit_z = next(c for c in shard["citations"] if c["sefaria_ref"] == "Zohar 2:85a")
        self.assertEqual(len(cit_z.get("extra_anchors") or []), 1)

        cit_outer = next(c for c in shard["citations"] if c["citation_id"] == "cit-t-01")
        cit_inner = next(c for c in shard["citations"] if c["citation_id"] == "cit-t-02")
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
        graph_schema = vd.load_json(ROOT / "schema" / "graph.schema.json")
        shards = {
            "m-one": {
                "maamar_id": "m-one",
                "section_id": "vayeshev",
                "title": {"header_he": "מאמר ראשון"},
                "year": {"hebrew_year": 'תרע"א', "hebrew_year_num": 5671},
                "occasion": {"label_he": "שבת וישב"},
                "mavo": {
                    "kushyos": [{"question_he": "למה ביקש יעקב לישב בשלווה?"}],
                    "core_yesod": {"statement_he": "השלווה מתגלה מתוך העבודה."},
                },
                "segments": [
                    {"seg_index": 1, "source_raw": "משל למלך שבנה ארמון לבנו והמתין שייכנס אליו."}
                ],
                "citations": [
                    {
                        "citation_id": "cit-m-one-01",
                        "seg_index": 1,
                        "usage_role": "opening_catalyst",
                        "sefaria_ref": "Genesis 37:1",
                        "display_ref_he": "בראשית ל״ז:א׳",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "משל ל"},
                    },
                    {
                        "citation_id": "cit-m-one-02",
                        "seg_index": 1,
                        "usage_role": "proof_text",
                        "sefaria_ref": "Mishneh Torah, Sabbath 1:1",
                        "display_ref_he": 'רמב"ם, הלכות שבת א׳:א׳',
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "משל ל"},
                    },
                ],
                "parallels": [
                    {
                        "parallel_id": "par-m-one-01",
                        "sefaria_ref": "Netzach Yisrael 1:1",
                        "display_ref_he": "נצח ישראל א׳:א׳",
                        "relationship_type": "lineage_root",
                        "footnote_he": "יסוד המהר\"ל",
                        "seg_index": 1,
                        "shared_anchors": ["Genesis 37:1"],
                        "target_work": {"sefer_he": "נצח ישראל", "author_he": 'מהר"ל מפראג', "intellectual_stream": "maharal"},
                    },
                    {
                        "parallel_id": "par-m-one-02",
                        "sefaria_ref": "Otzaria:אבני נזר א",
                        "display_ref_he": "אבני נזר",
                        "relationship_type": "halachic_bridge",
                        "footnote_he": "סברת האבני נזר",
                        "seg_index": 1,
                        "target_work": {"sefer_he": "אבני נזר", "author_he": "סוכטשוב", "intellectual_stream": "sochatchov_avnei_nezer"},
                    },
                ],
            },
            "m-two": {
                "maamar_id": "m-two",
                "section_id": "chanukah",
                "title": {"header_he": "מאמר שני"},
                "year": {"hebrew_year": 'תרע"ב', "hebrew_year_num": 5672},
                "occasion": {"label_he": "חנוכה"},
                "mavo": {"kushyos": [], "core_yesod": {"statement_he": "אור הנר מאיר בחושך."}},
                "segments": [
                    {"seg_index": 1, "source_raw": "כמשל למלך המדליק נר באפילה ומגלה אורו לבניו."}
                ],
                "citations": [
                    {
                        "citation_id": "cit-m-two-01",
                        "seg_index": 1,
                        "usage_role": "kushya_target",
                        "sefaria_ref": "Genesis 37:1",
                        "display_ref_he": "בראשית ל״ז:א׳",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "כמשל "},
                    },
                    {
                        "citation_id": "cit-m-two-02",
                        "seg_index": 1,
                        "usage_role": "proof_text",
                        "sefaria_ref": "Mishneh Torah, Sabbath 1:1",
                        "display_ref_he": 'רמב"ם, הלכות שבת א׳:א׳',
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "כמשל "},
                    },
                ],
                "parallels": [],
            },
        }
        gdoc = bbmg.build_graph(shards, db_path=Path("/nonexistent.sqlite"), out_path=None)
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(gdoc, graph_schema, graph_schema, "graph", errs)
        self.assertEqual(errs.errors, [])
        self.assertGreaterEqual(gdoc["stats"]["kushya_clusters"], 1)
        self.assertGreaterEqual(gdoc["stats"]["mashal_clusters"], 1)
        self.assertGreaterEqual(gdoc["stats"]["lineage_triads_count"], 1)
        self.assertGreaterEqual(gdoc["stats"]["rare_pair_bridges_count"], 1)
        self.assertGreaterEqual(gdoc["stats"]["halacha_bridges_count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
