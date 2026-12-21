"""Offline unit tests for `/topics` grouping enrichments across index builders."""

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

import build_beit_midrash_graph as bbmg
from smlib.corpus_commit import build_kushya_index
from smlib.phase3_indexes import build_biurei_musagim_index
from smlib.schemas import TopicIndexDocument, TopicIndexEntry, TopicIndexOccurrence
from smlib.topic_matcher import classify_avodah_sub_facet


class TestAvodahSubFacetClassification(unittest.TestCase):
    def test_no_over_stemming_false_positives(self) -> None:
        # Tokens that share short stems with concept words under aggressive stemming must stay general.
        self.assertEqual(classify_avodah_sub_facet("פרה אדומה", "דין פרה באחרית ימים"), "avodah_general")
        self.assertEqual(classify_avodah_sub_facet("אחרית דבר", "שיחה בענין להסיר מונעים"), "avodah_general")

    def test_proclitic_stripping_matches_concepts(self) -> None:
        self.assertEqual(classify_avodah_sub_facet("ובהתשובה", "דרכי הכפרה"), "avodah_teshuvah_tikkun")
        self.assertEqual(classify_avodah_sub_facet("מהאמונה", "יסוד ההשגחה"), "avodah_emunah_bitachon")
        self.assertEqual(classify_avodah_sub_facet("בגלות מצרים", "ציפיה לגאולה"), "avodah_galus_geulah")
        self.assertEqual(classify_avodah_sub_facet("השמחה והענוה", "שלימות הנפש"), "avodah_middot_nefesh")
        self.assertEqual(classify_avodah_sub_facet("התורה והמצוה", "קדושת התפלה"), "avodah_torah_mitzvot")

    def test_ktiv_male_and_chaser_do_not_double_count(self) -> None:
        # "ביטחון" + "בטחון" are variants of ONE concept (1 vote).
        # "גלות" + "גאולה" are TWO distinct concepts (2 votes) and must win.
        res = classify_avodah_sub_facet("ביטחון בטחון", "ענין גלות וגאולה")
        self.assertEqual(res, "avodah_galus_geulah")

        # Repeated singular/plural variants of one concept ("מידות מדות מידה") = 1 vote.
        # Two distinct Torah/mitzvot concepts ("תורה", "תפילה") = 2 votes.
        res2 = classify_avodah_sub_facet("מידות מדות מידה", "תורה תפילה")
        self.assertEqual(res2, "avodah_torah_mitzvot")


class TestHalachaWorkFamilyClassification(unittest.TestCase):
    def test_precedence_and_edge_cases(self) -> None:
        cases = [
            ("Tur, Orach Chaim 1", "טור או״ח א", "lomdus_halacha", "halacha_codes"),
            ("Sefer HaItur, Shofar", "ספר האיטור", "lomdus_halacha", "other_halacha"),
            ("Sefer HaIttur, Gittin", "ספר העיטור", "lomdus_halacha", "other_halacha"),
            ("Rosh Hashanah 16a", "ראש השנה טז", "lomdus_halacha", "talmud_mishnah"),
            ("Shabbat 14a", "שבת יד", "lomdus_halacha", "talmud_mishnah"),
            ("Unknown Ref", "מסכת שבת", "lomdus_halacha", "talmud_mishnah"),
            ("Unknown Ref", "שבת", "lomdus_halacha", "talmud_mishnah"),
            ("Unknown Ref", "בבא קמא יד ע״א", "lomdus_halacha", "talmud_mishnah"),
            ("Unknown Ref", "הטור", "lomdus_halacha", "halacha_codes"),
            ("Mishneh Torah, Sabbath 1:1", 'רמב"ם שבת', "lomdus_halacha", "rambam"),
            ("Avnei Nezer, Orach Chaim 1", "אבני נזר", "sochatchov_avnei_nezer", "avnei_nezer"),
            ("Tosafot on Shabbat 14a", "תוספות שבת", "lomdus_halacha", "rishonim_commentary"),
            ("Genesis 1:1", "בראשית א, א", "lomdus_halacha", "tanach_midrash"),
            ("Custom Halacha Work", "שאגת אריה", "lomdus_halacha", "other_halacha"),
        ]
        for href, work_he, stream, expected in cases:
            with self.subTest(href=href, work_he=work_he, stream=stream):
                self.assertEqual(bbmg._classify_halacha_work_family(href, work_he, stream), expected)


class TestMashalNimshalFacetAnnotation(unittest.TestCase):
    def test_annotates_majority_facet_from_typed_topic_doc(self) -> None:
        topics_doc = TopicIndexDocument(
            schema_version="1.0.0",
            facets=(),
            topics=(
                TopicIndexEntry(
                    topic_id="t-1",
                    facet_id="avodas_hashem_and_nefesh",
                    term_he="עבודה",
                    glossary_definition_he="הגדרה",
                    occurrences=(
                        TopicIndexOccurrence(
                            maamar_id="vayeshev-5671-01",
                            seg_indices=(1,),
                            centrality="primary_axis",
                            angle_summary_he="סיכום",
                            audit_id="a-1",
                        ),
                    ),
                ),
                TopicIndexEntry(
                    topic_id="t-2",
                    facet_id="metaphysics_and_briah",
                    term_he="בריאה",
                    glossary_definition_he="הגדרה",
                    occurrences=(
                        TopicIndexOccurrence(
                            maamar_id="vayeshev-5671-01",
                            seg_indices=(2,),
                            centrality="supporting_motif",
                            angle_summary_he="סיכום",
                            audit_id="a-2",
                        ),
                    ),
                ),
                TopicIndexEntry(
                    topic_id="t-3",
                    facet_id="metaphysics_and_briah",
                    term_he="אצילות",
                    glossary_definition_he="הגדרה",
                    occurrences=(
                        TopicIndexOccurrence(
                            maamar_id="miketz-5672-01",
                            seg_indices=(1,),
                            centrality="core_mechanism",
                            angle_summary_he="סיכום",
                            audit_id="a-3",
                        ),
                    ),
                ),
            ),
        )
        mashal_index: list[dict[str, Any]] = [
            {
                "motif_key": "fire",
                "occurrences": [
                    {"maamar_id": "vayeshev-5671-01"},
                    {"maamar_id": "miketz-5672-01"},
                ],
            },
            {
                "motif_key": "unmatched",
                "occurrences": [{"maamar_id": "chanukah-5690-01"}],
            },
        ]
        out = bbmg.annotate_mashal_nimshal_facets(mashal_index, topics_doc)
        self.assertEqual(out[0]["nimshal_facet_id"], "metaphysics_and_briah")
        self.assertNotIn("nimshal_facet_id", out[1])


class TestBiureiMusagimDifficultyAndKushyaFields(unittest.TestCase):
    def test_difficulty_inference_and_explicit_override(self) -> None:
        base_root = {
            "sefaria_ref": "Genesis 1:1",
            "display_ref_he": "בראשית א, א",
            "work_he": "תורה",
            "work_en": "Torah",
            "note_he": "הערה",
            "note_en": "Note",
        }
        curated = {
            "schema_version": "1.0.0",
            "description": "test seed",
            "musagim": [
                {
                    "musag_id": "intro-one",
                    "term_he": "אור",
                    "term_pointed_he": "אוֹר",
                    "translit_en": "Or",
                    "title_en": "Light",
                    "domain": "chassidus",
                    "plain_intuition_he": "פשוט",
                    "plain_intuition_en": "Simple",
                    "analogy_he": "כאור השמש",
                    "analogy_en": "Like sunlight",
                    "sochatchov_angle_he": "זווית",
                    "sochatchov_angle_en": "Angle",
                    "root_sources": [base_root],
                },
                {
                    "musag_id": "deep-kabbalah",
                    "term_he": "צמצום",
                    "term_pointed_he": "צִמְצוּם",
                    "translit_en": "Tzimtzum",
                    "title_en": "Contraction",
                    "domain": "kabbalah",
                    "plain_intuition_he": "פשוט",
                    "plain_intuition_en": "Simple",
                    "analogy_he": "משל",
                    "analogy_en": "Analogy",
                    "sochatchov_angle_he": "זווית",
                    "sochatchov_angle_en": "Angle",
                    "root_sources": [
                        {
                            **base_root,
                            "sefaria_ref": "Etz Chaim 1:1",
                            "display_ref_he": "עץ חיים א, א",
                            "work_he": "עץ חיים",
                            "work_en": "Etz Chaim",
                        }
                    ],
                },
                {
                    "musag_id": "inter-lomdus",
                    "term_he": "ברירה",
                    "term_pointed_he": "בְּרֵירָה",
                    "translit_en": "Bereirah",
                    "title_en": "Retroactive Clarification",
                    "domain": "lomdus",
                    "plain_intuition_he": "פשוט",
                    "plain_intuition_en": "Simple",
                    "analogy_he": "משל",
                    "analogy_en": "Analogy",
                    "sochatchov_angle_he": "זווית",
                    "sochatchov_angle_en": "Angle",
                    "root_sources": [base_root],
                },
                {
                    "musag_id": "explicit-override",
                    "term_he": "רצון",
                    "term_pointed_he": "רָצוֹן",
                    "translit_en": "Ratzon",
                    "title_en": "Will",
                    "domain": "chassidus",
                    "difficulty": "deep",
                    "plain_intuition_he": "פשוט",
                    "plain_intuition_en": "Simple",
                    "analogy_he": "משל",
                    "analogy_en": "Analogy",
                    "sochatchov_angle_he": "זווית",
                    "sochatchov_angle_en": "Angle",
                    "root_sources": [base_root],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            curated_path = tmp_path / "curated.json"
            curated_path.write_text(json.dumps(curated, ensure_ascii=False), encoding="utf-8")
            doc = build_biurei_musagim_index(
                {},
                curated_path=curated_path,
                sqlite_path=tmp_path / "missing.sqlite",
                generated_at="2026-01-01T00:00:00+00:00",
            )
        by_id = {m.musag_id: m.difficulty for m in doc.musagim}
        self.assertEqual(by_id["intro-one"], "intro")
        self.assertEqual(by_id["deep-kabbalah"], "deep")
        self.assertEqual(by_id["inter-lomdus"], "intermediate")
        self.assertEqual(by_id["explicit-override"], "deep")

    def test_kushya_index_emits_court_id_and_intellectual_stream(self) -> None:
        shards: dict[str, dict[str, Any]] = {
            "vayeshev-5671-01": {
                "maamar_id": "vayeshev-5671-01",
                "section_id": "vayeshev",
                "year": {"hebrew": "תרע״א", "numeric": 5671},
                "title": {"header_he": "מאמר א"},
                "mavo": {
                    "kushyos": [
                        {
                            "kushya_id": "k1",
                            "label_he": "קושיא",
                            "question_he": "מדוע נאמר כך?",
                            "raised_in_seg": 1,
                            "resolved_in_segs": [2],
                        }
                    ]
                },
                "parallels": [
                    {
                        "parallel_id": "p1",
                        "seg_index": 2,
                        "display_ref_he": "שפת אמת וישב",
                        "guiding_question_he": "כיצד מסביר השפת אמת?",
                        "target_work": {
                            "sefer_he": "שפת אמת",
                            "court_id": "gur",
                            "intellectual_stream": "kotzk_gur_peshischa",
                        },
                    }
                ],
            }
        }
        doc = build_kushya_index(shards, kushya_matrix=[], generated_at="2026-01-01T00:00:00+00:00")
        by_kind = {q.kind: q for q in doc.questions}
        self.assertIsNone(by_kind["discourse_kushya"].court_id)
        self.assertIsNone(by_kind["discourse_kushya"].intellectual_stream)
        self.assertEqual(by_kind["parallel_iyun"].court_id, "gur")
        self.assertEqual(by_kind["parallel_iyun"].intellectual_stream, "kotzk_gur_peshischa")


if __name__ == "__main__":
    unittest.main()
