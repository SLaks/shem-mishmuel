"""WP3 Unit Tests: Teacher-Student Structural CRF, Three-Span Extraction, Cyclic Re-Entry & Drift Watchdogs."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.structural_crf import (
    annotate_shard_blueprint_moves,
    check_structural_crf_distribution_health,
    compute_3cons_checksum,
    extract_maamar_structural_blueprint,
    mine_crf_boundary_pmi_openers,
    tokenize_segment_words,
)


class TestWP3StructuralCrfAndBlueprint(unittest.TestCase):
    def test_structural_crf_extracts_intra_paragraph_submoves_ring_echo_and_cyclic_reentry(self) -> None:
        seg2_raw = (
            "להבין ענין נר חנוכה הנה בגמרא מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון "
            "ולכאורה קשה מדוע הוצרכו לנס השמן בפך החתום בחותמו של כהן גדול? "
            "ואולם נראה לומר דהנה ידוע דאור החנוכה הוא בחינת אור הגנוז בתורה שבעל פה המאיר מתוך החושך "
            "ושמן זית זך רומז לחכמה עילאה שאינה מקבלת טומאה כלל."
        )
        seg3_raw = (
            "ועוד קשה בענין פך השמן החתום מדוע הדליקו ממנו שמונה ימים דווקא ולא שבעה ימים? "
            "ובזה יובן ענין יומי דחנוכה תמניא אינון ופך השמן החתום בחותמו של כהן גדול שהוא למעלה מן הטבע. "
            "וכן בעבודת האדם צריך להמשיך האור הגנוז בכל יום ויום מתוך מסירות נפש."
        )
        doc: dict[str, object] = {
            "maamar_id": "chanukah-5674-99",
            "section_id": "chanukah",
            "year": {"hebrew": 'תרע"ד', "numeric": 5674},
            "segments": [
                {"seg_index": 1, "discourse_role": "year_header", "source_raw": 'שנת תרע"ד.'},
                {
                    "seg_index": 2,
                    "discourse_role": "kushya",
                    "source_raw": seg2_raw,
                    "editorial": {
                        "sub_segments": [
                            {
                                "sub_index": 1,
                                "raw_start": 0,
                                "raw_end": seg2_raw.index("ואולם"),
                                "step_he": "הקושיא בנס פך השמן",
                            },
                            {
                                "sub_index": 2,
                                "raw_start": seg2_raw.index("ואולם"),
                                "raw_end": len(seg2_raw),
                                "step_he": "יסוד אור הגנוז בשמן זית",
                            },
                        ]
                    },
                },
                {
                    "seg_index": 3,
                    "discourse_role": "tirutz",
                    "source_raw": seg3_raw,
                },
            ],
            "citations": [
                {"citation_id": "c1", "seg_index": 2, "category": "bavli"},
                {"citation_id": "c2", "seg_index": 2, "category": "zohar_kabbalah"},
            ],
        }

        moves = extract_maamar_structural_blueprint(doc, is_moed=True)
        self.assertGreaterEqual(len(moves), 3)
        seg2_moves = [m for m in moves if m.seg_index == 2]
        self.assertEqual(len(seg2_moves), 2)
        self.assertEqual(seg2_moves[0].step_id, "p2-m1")
        self.assertEqual(seg2_moves[0].sub_label_he, "ב.1")
        self.assertEqual(seg2_moves[1].step_id, "p2-m2")
        self.assertEqual(seg2_moves[1].sub_label_he, "ב.2")
        self.assertIsNotNone(seg2_moves[1].hinge_span)
        self.assertIn(seg2_moves[1].stage, ("yesod", "tirutz"))

        # Verify 3-consonant checksums & word indices match segment prose 1:1
        w2 = [w for _, _, w in tokenize_segment_words(seg2_raw)]
        for mv in seg2_moves:
            ps = mv.phrase_span
            self.assertEqual(compute_3cons_checksum(w2[ps.start_word_idx : ps.end_word_idx]), ps.checksum_3cons)
            es = mv.extent_span
            self.assertEqual(compute_3cons_checksum(w2[es.start_word_idx : es.end_word_idx]), es.checksum_3cons)

        # Verify resolution tether links Yesod/Tirutz back to raised Kushya
        self.assertTrue(any(m.resolves_step_id == "p2-m1" for m in moves if m.stage in ("yesod", "tirutz")))

        # Verify idempotent shard annotation + distribution health watchdog
        self.assertTrue(annotate_shard_blueprint_moves(doc, is_moed=True))
        self.assertFalse(annotate_shard_blueprint_moves(doc, is_moed=True))
        self.assertEqual(check_structural_crf_distribution_health({"chanukah-5674-99": doc}), [])

    def test_boundary_pmi_opener_mining_and_drift_watchdog_detects_corrupted_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AdaptiveLearningStore.load(Path(tmp) / "learning.json")
            clauses = [
                ("m1", "kushya", "ויש להבין מדוע נאמר לשון זה"),
                ("m2", "kushya", "ויש להבין האיך אפשר לומר כן"),
                ("m3", "kushya", "ויש להבין קושיית המדרש בזה"),
                ("m1", "yesod", "ונראה לומר דהענין הוא פנימיות"),
                ("m2", "yesod", "ונראה לומר דשורש הדבר למעלה"),
                ("m3", "yesod", "ונראה לומר דכללות ישראל אחד"),
                ("m1", "tirutz", "ובזה יובן פירוש הכתוב היטב"),
                ("m2", "tirutz", "ובזה יובן דברי הגמרא בשבת"),
                ("m3", "tirutz", "ובזה יובן לשון המדרש רבה"),
            ]
            mined = mine_crf_boundary_pmi_openers(clauses, store, min_count=3, min_pmi=0.7)
            self.assertIn("ויש להבין", mined["kushya"])
            self.assertIn("ונראה לומר", mined["yesod"])
            self.assertIn("ובזה יובן", mined["tirutz"])

        bad_doc: dict[str, object] = {
            "segments": [
                {
                    "seg_index": 2,
                    "source_raw": "להבין ענין שבת וחנוכה בפרשת מקץ.",
                    "blueprint_moves": [
                        {
                            "step_id": "p2-m1",
                            "seg_index": 2,
                            "move_index": 1,
                            "sub_label_he": "ב",
                            "stage": "kushya",
                            "summary_he": "להבין",
                            "phrase_span": {"word_range": [0, 3], "checksum_3cons": "שקר"},
                            "extent_span": {"word_range": [0, 5], "checksum_3cons": "להב"},
                        }
                    ],
                }
            ]
        }
        errs = check_structural_crf_distribution_health({"bad-1": bad_doc})
        self.assertEqual(len(errs), 1)
        self.assertIn("checksum mismatch", errs[0])


if __name__ == "__main__":
    unittest.main()
