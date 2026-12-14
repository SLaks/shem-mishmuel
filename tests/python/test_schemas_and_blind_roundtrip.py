#!/usr/bin/env python3
"""Unit tests for Pydantic v2 schemas (`smlib.schemas`) and typed blind roundtrips (`smlib.blind`)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.blind import coerce_verdict, load_typed_verdicts_map, parse_verdict, try_parse_verdict  # noqa: E402
from smlib.schemas import (  # noqa: E402
    BlindCitationVerdict,
    CitationZone,
    CueAuthorDecision,
    GirsaResolution,
    OptionCBlindVerdict,
    ParallelBlindVerdict,
    ParallelScores,
    RerankSliceKey,
    SelfRefBlindVerdict,
    TypoBlindVerdict,
    TypoTriageVerdict,
    VagueAuthorDecision,
    ZoneCompatibilityOutcome,
    ZoneRule,
    ZoneToken,
    resolve_citation_mode_and_status,
)


class TestSchemasAndBlindRoundtrip(unittest.TestCase):
    def test_blind_citation_verdict_aliases_and_trimming(self) -> None:
        long_claim = ("דבר תורה ארוך מאוד בעניין האמונה והביטחון " * 14).strip()
        row = {
            "bid": "pb-001",
            "verdict": "accepted_with_girsa_note",
            "independent_source_claim_he": long_claim,
            "tgt_claim": "דברי רש״י בפרשת וישב בעניין זה",
            "girsa_note": "בנוסח אחר: תיבת זה מיותרת",
            "note": "נבדק ואומת",
        }
        parsed = parse_verdict(row, BlindCitationVerdict)
        self.assertEqual(parsed.blind_id, "pb-001")
        self.assertTrue(parsed.is_accepted)
        self.assertFalse(parsed.is_strictly_accepted)
        self.assertTrue(parsed.is_canary_false_accept)
        self.assertEqual(parsed.girsa_note_he, "בנוסח אחר: תיבת זה מיותרת")
        self.assertLessEqual(len(parsed.src_claim_he), 400)
        self.assertTrue(long_claim.startswith(parsed.src_claim_he))
        self.assertEqual(parsed.notes, "נבדק ואומת")

        # Strict Canary check treats any non-'rejected' verdict as a Canary false-accept
        rejected = BlindCitationVerdict(blind_id="c-1", verdict="rejected")
        self.assertFalse(rejected.is_accepted)
        self.assertFalse(rejected.is_canary_false_accept)
        unconf = BlindCitationVerdict(blind_id="c-2", verdict="marked_unconfirmed")
        self.assertFalse(unconf.is_accepted)
        self.assertTrue(unconf.is_canary_false_accept)

    def test_parallel_and_option_c_verdict_coercion(self) -> None:
        p_row = {
            "id": "par-1",
            "scores": [1, 4, 3],
            "src_claim_he": "ביאר המחבר את עניין האור הגנוז לצדיקים",
            "tgt_claim_he": "בדומה למבואר בדברי השפת אמת בחנוכה",
        }
        pv = coerce_verdict(p_row, ParallelBlindVerdict)
        self.assertIsInstance(pv.scores, ParallelScores)
        self.assertEqual(pv.scores.total, 8)
        self.assertTrue(pv.passes_merge)
        self.assertTrue(pv.triggers_canary)

        with self.assertRaises(ValidationError):
            parse_verdict(
                {
                    "id": "bad",
                    "scores": {"shared_anchor": 1, "conceptual_depth": 2, "pedagogical_value": 2, "total": 9},
                },
                ParallelBlindVerdict,
            )

        ov = coerce_verdict(
            {"cls": "par", "verdict": "accepted", "sc": [1, 3, 2], "notes": "מקביל"},
            OptionCBlindVerdict,
            fallback_id="oc-fallback",
        )
        self.assertEqual(ov.blind_id, "oc-fallback")
        self.assertTrue(ov.passes_parallel_merge())
        self.assertTrue(ov.is_canary_false_accept)
        self.assertFalse(
            coerce_verdict({"blind_id": "oc-2", "verdict": "rejected"}, OptionCBlindVerdict).is_canary_false_accept
        )
        with self.assertRaises(ValidationError):
            parse_verdict({"blind_id": "oc-bad", "cls": "par", "verdict": "accepted"}, OptionCBlindVerdict)

    def test_selfref_typo_vague_cue_and_domain_models(self) -> None:
        sr = parse_verdict(
            {
                "bid": "srb-1",
                "v": "accepted",
                "src_claim": "כמבואר אצלנו בפרשת בראשית",
                "tgt_claim": "כפי שנתבאר במאמר קודם בבראשית",
            },
            SelfRefBlindVerdict,
        )
        self.assertEqual(sr.blind_id, "srb-1")
        self.assertTrue(sr.is_accepted)

        tt = parse_verdict({"id": "typo-7", "decision": "confirmed_typo", "suggested_he": "וישב"}, TypoTriageVerdict)
        self.assertEqual(tt.tid, "typo-7")
        tb = parse_verdict({"bid": "tb-9", "v": "rejected", "notes": "כתיב מקורי תקין"}, TypoBlindVerdict)
        self.assertFalse(tb.is_accepted)

        va = parse_verdict(
            {
                "vague_id": "vag-1",
                "resolution": "sefaria_match",
                "selected_sefaria_ref": "Zohar 1:180b:3",
                "citation_mode": "",
                "additional_witnesses": [
                    {"sefaria_ref": "Genesis 37:1", "relation_to_primary": "originator", "note_he": "מקור"}
                ],
            },
            VagueAuthorDecision,
        )
        self.assertEqual(va.citation_mode, "paraphrase")
        self.assertEqual(va.selected_sefaria_ref, "Zohar 1:180b:3")
        self.assertEqual(va.additional_witnesses[0].sefaria_ref, "Genesis 37:1")

        ca = CueAuthorDecision(
            cue_id="cue-1", resolution="external_print", external_title_he="אבני נזר", w_start=1, w_end=3
        )
        self.assertEqual(ca.resolution, "external_print")

        ok_parsed, err = try_parse_verdict({"blind_id": "", "verdict": "accepted"}, BlindCitationVerdict)
        self.assertIsNone(ok_parsed)
        self.assertIsNotNone(err)

    def test_load_typed_verdicts_map_retry_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vdir = Path(td)
            (vdir / "verdicts_01.json").write_text(
                json.dumps([{"blind_id": "b-1", "verdict": "rejected"}, {"blind_id": "b-2", "verdict": "accepted"}]),
                encoding="utf-8",
            )
            (vdir / "verdicts_retry_01.json").write_text(
                json.dumps({"verdicts": [{"blind_id": "b-1", "verdict": "accepted", "notes": "תוקן בחוזר"}]}),
                encoding="utf-8",
            )
            typed_map = load_typed_verdicts_map(vdir, BlindCitationVerdict, pattern="verdicts_*.json")
            self.assertEqual(set(typed_map.keys()), {"b-1", "b-2"})
            self.assertTrue(typed_map["b-1"].is_accepted)
            self.assertEqual(typed_map["b-1"].notes, "תוקן בחוזר")

    def test_resolve_citation_mode_and_status_and_domain_keys(self) -> None:
        res_par = resolve_citation_mode_and_status(
            citation_mode="paraphrase",
            overlap=0.45,
            verdict="accepted_with_girsa_note",
            girsa_note_he="גי' ישנה",
        )
        self.assertEqual(res_par.citation_mode, "paraphrase")
        self.assertEqual(res_par.verification_status, "verified_paraphrase")
        self.assertIsNone(res_par.girsa_variant_note_he)

        res_quote = resolve_citation_mode_and_status(
            citation_mode="direct_quote",
            overlap=0.92,
            verdict="accepted_with_girsa_note",
            girsa_note_he="גי' ישנה",
        )
        self.assertEqual(res_quote.citation_mode, "direct_quote")
        self.assertEqual(res_quote.verification_status, "verified_girsa_variant")
        self.assertEqual(res_quote.girsa_variant_note_he, "גי' ישנה")

        zr = ZoneRule(
            zone_id="rashi",
            cues=frozenset({'רש"י'}),
            allowed_sefaria_prefixes=("Rashi on ",),
            allowed_categories=frozenset({"commentary"}),
        )
        zt = ZoneToken(w=2, raw='ברש"י', cs=10, ce=15, cons="ברשי")
        cz = CitationZone(
            z_idx=0, start_w=2, end_w=10, cs=10, ce=45, cue_kind="rashi", cue_tok='ברש"י', locus_text="..."
        )
        self.assertEqual(zt.get("cons"), "ברשי")
        self.assertEqual(cz.cue_kind, "rashi")
        self.assertEqual(zr.zone_id, "rashi")

        zout = ZoneCompatibilityOutcome(
            zone_id="rashi", cue_tok='ברש"י', sefaria_ref="Rashi on Genesis 37:1", accepted=True
        )
        self.assertTrue(zout.accepted)

        rk = RerankSliceKey(
            model_name="ein-mishpat-ai",
            source_table="segments",
            ref_key="Genesis 37:1",
            chunk_idx=0,
            text_sha256="abc12345",
        )
        self.assertEqual(rk.text_sha256, "abc12345")

        gr = GirsaResolution(
            citation_mode="direct_quote",
            verification_status="verified_girsa_variant",
            girsa_variant_note_he="גי' ישנה",
        )
        self.assertEqual(gr.verification_status, "verified_girsa_variant")


if __name__ == "__main__":
    unittest.main()
