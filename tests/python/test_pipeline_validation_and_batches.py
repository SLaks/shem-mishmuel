#!/usr/bin/env python3
"""
Unit tests for subagent batch validation (`validate_batch.py`),
read-only blind verdict collection (`collect_blind_verdicts.py`),
and temporal self-reference cue extraction (`temporal_selfref_resolver.py`).
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import collect_blind_verdicts as cbv  # noqa: E402
import temporal_selfref_resolver as tsr  # noqa: E402
import validate_batch as vb  # noqa: E402


class TestValidateBatch(unittest.TestCase):
    def test_validate_split_contiguous_gaps_and_tails(self) -> None:
        in_items = [{"k": "chap-1", "body_start": 1, "last_seg": 6}]

        # Valid contiguous groups
        ok_out = [{"k": "chap-1", "groups": [[1, 3], [4, 6]]}]
        cnt, errs, _ = vb.validate_split(in_items, ok_out)
        self.assertEqual(cnt, 1)
        self.assertEqual(errs, [])

        # Gap between groups
        gap_out = [{"k": "chap-1", "groups": [[1, 2], [4, 6]]}]
        _, errs_gap, _ = vb.validate_split(in_items, gap_out)
        self.assertTrue(any("Gap or overlap" in e for e in errs_gap))

        # Incomplete tail
        tail_out = [{"k": "chap-1", "groups": [[1, 3], [4, 5]]}]
        _, errs_tail, _ = vb.validate_split(in_items, tail_out)
        self.assertTrue(any("Incomplete tail" in e for e in errs_tail))

        # Missing & duplicate IDs
        dup_out = [
            {"k": "chap-1", "groups": [[1, 6]]},
            {"k": "chap-1", "groups": [[1, 6]]},
            {"k": "chap-extra", "groups": [[1, 2]]},
        ]
        _, errs_dup, _ = vb.validate_split(in_items, dup_out)
        self.assertTrue(any("Duplicate ID" in e for e in errs_dup))
        self.assertTrue(any("Unexpected 1 extra" in e for e in errs_dup))

    def test_validate_parallel_blind_score_sums_and_claims(self) -> None:
        in_items = [{"items": [{"id": "pb-1"}]}]
        good = [
            {
                "id": "pb-1",
                "src_claim_he": "במאמר זה מבאר המחבר את כח ההתקשרות בשבת",
                "tgt_claim_he": "במאמר המקביל מוסיף טעם נוסף לענין שבת קודש",
                "scores": {"shared_anchor": 2, "conceptual_depth": 4, "pedagogical_value": 2, "total": 8},
                "notes": "השוואה מדויקת",
            }
        ]
        cnt, errs, warns = vb.validate_parallel_blind(in_items, good)
        self.assertEqual(cnt, 1)
        self.assertEqual(errs, [])
        self.assertEqual(warns, [])

        # Bad total != sa + cd + pv and vocalized claim
        bad = [
            {
                "id": "pb-1",
                "src_claim_he": "בְּמַאֲמָר זֶה מְבָאֵר הַמְחַבֵּר",
                "tgt_claim_he": "במאמר המקביל מוסיף טעם נוסף",
                "scores": {"shared_anchor": 2, "conceptual_depth": 4, "pedagogical_value": 2, "total": 9},
                "notes": "English ASCII leaked",
            }
        ]
        _, errs_bad, _ = vb.validate_parallel_blind(in_items, bad)
        self.assertGreaterEqual(len(errs_bad), 3)

    def test_validate_blind_cit_and_parallel_modes(self) -> None:
        in_items = [
            {
                "items": [
                    {"bid": "b-cit", "cls": "cit"},
                    {"bid": "b-par", "cls": "par"},
                ]
            }
        ]
        good = [
            {
                "bid": "b-cit",
                "src_claim": "המחבר מביא את לשון הזוהר במדויק",
                "tgt_claim": "המקור בזוהר עוסק באותו ענין ממש",
                "v": "accepted",
            },
            {
                "bid": "b-par",
                "src_claim": "המאמר הראשון עוסק בענין השבת",
                "tgt_claim": "המאמר השני משלים את הביאור",
                "v": "accepted",
                "sc": [2, 4, 2],
            },
        ]
        cnt, errs, _ = vb.validate_blind(in_items, good)
        self.assertEqual(cnt, 2)
        self.assertEqual(errs, [])

        # Missing parallel score & invalid citation verdict
        bad = [
            {
                "bid": "b-cit",
                "src_claim": "המחבר מביא את לשון הזוהר במדויק",
                "tgt_claim": "המקור בזוהר עוסק באותו ענין ממש",
                "v": "maybe",
            },
            {
                "bid": "b-par",
                "src_claim": "המאמר הראשון עוסק בענין השבת",
                "tgt_claim": "המאמר השני משלים את הביאור",
                "v": "accepted",
            },
        ]
        _, errs_bad, _ = vb.validate_blind(in_items, bad)
        self.assertTrue(any("Invalid citation verdict" in e for e in errs_bad))
        self.assertTrue(any("Missing parallel scores" in e for e in errs_bad))

    def test_validate_nikud_homograph_pick_and_consonant_lock(self) -> None:
        in_items = [
            {"item_id": "nk-1", "raw_tok": "שלוה", "options": ["שַׁלְוָה", "שֶׁלָּוָה"]},
            {"item_id": "nk-2", "raw_tok": "בחי'", "options": ["בְּחִינַת"]},
        ]
        good = [
            {"item_id": "nk-1", "pick": 0},
            {"item_id": "nk-2", "pick": 0},
        ]
        cnt, errs, _ = vb.validate_nikud_homograph(in_items, good)
        self.assertEqual(cnt, 2)
        self.assertEqual(errs, [])

        bad = [
            {"item_id": "nk-1", "pick": 5},  # out of bounds
            {"item_id": "nk-2", "pointed_he": "בְּרֵאשִׁית"},  # consonant mismatch
        ]
        _, errs_bad, _ = vb.validate_nikud_homograph(in_items, bad)
        self.assertEqual(len(errs_bad), 2)


class TestCollectBlindVerdicts(unittest.TestCase):
    def test_extract_verdicts_from_text_mixed_formats(self) -> None:
        text = (
            'Here are the results:\n```json\n'
            '[{"bid": "b1", "v": "accepted"}]\n'
            '```\n'
            'And wrapped:\n'
            '{"verdicts": [{"bid": "b2", "v": "rejected"}]}\n'
            'Malformed {broken json ignored} trailing {"bid": "b3", "v": "marked_unconfirmed"}'
        )
        hits = cbv.extract_verdicts_from_text(text, "blind")
        by_id = {bid: obj["v"] for bid, obj in hits}
        self.assertEqual(by_id, {"b1": "accepted", "b2": "rejected", "b3": "marked_unconfirmed"})

    def test_collect_verdicts_from_transcript_with_full_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            tr_path = tdir / "transcript.jsonl"
            full_path = tdir / "transcript_full.jsonl"
            out_dir = tdir / "verdicts"
            out_dir.mkdir()

            # Step 1 is truncated in transcript.jsonl -> must resolve from transcript_full.jsonl
            tr_lines = [
                json.dumps(
                    {
                        "step_index": 1,
                        "content": "truncated...",
                        "truncated_fields": ["content"],
                    }
                ),
                json.dumps(
                    {
                        "step_index": 2,
                        "content": json.dumps([{"bid": "b2", "v": "rejected"}]),
                    }
                ),
            ]
            full_lines = [
                json.dumps(
                    {
                        "step_index": 1,
                        "content": json.dumps([{"bid": "b1", "v": "accepted"}]),
                    }
                )
            ]
            tr_path.write_text("\n".join(tr_lines), encoding="utf-8")
            full_path.write_text("\n".join(full_lines), encoding="utf-8")

            key_path = tdir / "key.json"
            key_path.write_text(json.dumps({"items": {"b1": {}, "b2": {}}}), encoding="utf-8")

            res = cbv.collect_verdicts(
                transcript_path=tr_path,
                out_dir=out_dir,
                kind="blind",
                key_path=key_path,
            )
            self.assertGreaterEqual(res["collected"], 2)
            self.assertEqual(res["missing_ids"], [])


class TestTemporalSelfRefResolver(unittest.TestCase):
    def test_extract_self_ref_cues_ignores_external_mentions(self) -> None:
        unit_text = "כמו שכבר ביארנו בשבת העבר ובפ' תולדות, וברש\"י בראשית כתב אחרת."
        cues = tsr.extract_self_ref_cues(unit_text, "vayeshev")
        kinds = {c.kind for c in cues}
        targets = {t for c in cues for t in (c.target_sections or [])}
        self.assertIn("prev_parsha", kinds)
        self.assertIn("toldos", targets)
        # "ברש\"י בראשית" is guarded by _EXTERNAL_MENTION_GUARD_RE, so "bereshit" must NOT be flagged
        self.assertNotIn("bereshit", targets)

    def test_predecessor_sections_chronological_mapping(self) -> None:
        self.assertIn("vayeshev", tsr._predecessor_sections("chanukah"))
        self.assertIn("chanukah", tsr._predecessor_sections("miketz"))
        self.assertIn("vayigash", tsr._predecessor_sections("vayechi"))


if __name__ == "__main__":
    unittest.main()
