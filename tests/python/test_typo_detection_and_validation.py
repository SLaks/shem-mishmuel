#!/usr/bin/env python3
"""
Offline unit tests for multi-channel typo detection (`detect_typos.py`),
batch validators (`validate_batch.py`), and `maamar.schema.json` / `validate_data.py` invariants.
"""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import detect_typos as dt  # noqa: E402
import validate_batch as vb  # noqa: E402
import validate_data as vd  # noqa: E402
from smlib.blind import GateError  # noqa: E402


def _make_minimal_valid_shard(
    source_raw: str, source_nikud: str, typos: list[dict] | None = None, punct_edits: list[dict] | None = None
) -> dict:
    seg: dict = {
        "seg_index": 1,
        "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:1",
        "discourse_role": "yesod",
        "source_raw": source_raw,
        "source_nikud": source_nikud,
        "rashei_tevos": [],
        "step_he": "ביסוד קדושת החנוכה והארתה בעולם",
    }
    if typos is not None:
        seg["typos"] = typos
    if punct_edits is not None:
        seg["editorial"] = {"punct_edits": punct_edits}
    return {
        "schema_version": "2.0.0",
        "maamar_id": "chanukah-5675-02",
        "volume_id": "moadim",
        "section_id": "chanukah",
        "sequence_in_year": 1,
        "year": {
            "hebrew": 'תרע"ה',
            "numeric": 5675,
            "historical_era": "wwi_refugee_lodz",
            "era_label_he": "גלות פולין במלחמת העולם הראשונה",
        },
        "occasion": {"tags": ["chanukah"], "label_he": "חנוכה"},
        "title": {
            "header_he": "ענין הארת נר חנוכה",
            "dibur_hamatchil_he": "ויש לומר",
        },
        "provenance": {
            "sefaria_ref": "Shem MiShmuel, Chanukah 1:1-2",
            "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Chanukah.1.1-2",
            "source_version_title": "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
        },
        "mavo": {
            "summary_he": "ביאור ענין נר חנוכה והארתו.",
            "opening_anchor": {
                "display_ref_he": "שבת כ״א ע״ב",
                "sefaria_ref": "Shabbat 21b:1",
                "sefaria_url": "https://www.sefaria.org/Shabbat.21b.1",
                "focus_quote_he": "מאי חנוכה",
            },
            "kushyos": [],
            "core_yesod": {
                "statement_he": "אור החנוכה מכניע את כוחות החיצוניות.",
                "intellectual_roots": ['מהר"ל'],
            },
            "avodah_takeaway_he": "להאיר באור התורה.",
        },
        "segments": [seg],
        "citations": [],
        "parallels": [],
        "theme_memberships": [],
    }


def _validate_typos_in_segment(seg: dict, errs: vd.ValidationErrorList) -> None:
    raw = seg["source_raw"]
    prev_tp_end = 0
    typo_span_set: list[tuple[int, int]] = []
    for tp_i, tp in enumerate(seg.get("typos", [])):
        ts, te = tp["char_start"], tp["char_end"]
        if ts < prev_tp_end or te <= ts or te > len(raw):
            errs.add(f"seg.typo[{tp_i}]", f"Invalid or overlapping typo range [{ts}:{te}]")
        prev_tp_end = max(prev_tp_end, te)
        typo_span_set.append((ts, te))
        if raw[ts:te] != tp["original_he"]:
            errs.add(f"seg.typo[{tp_i}]", "Typo slice mismatch")
        sugg_he = (tp.get("suggested_he") or "").strip()
        if not sugg_he or not any("\u05d0" <= ch <= "\u05ea" for ch in sugg_he) or vd.NIKUD_RE.search(sugg_he):
            errs.add(f"seg.typo[{tp_i}]", "suggested_he invalid")
        elif vd.strip_nikud(sugg_he) == vd.strip_nikud(tp["original_he"]):
            errs.add(f"seg.typo[{tp_i}]", "suggested_he identical to original_he")
        note_he = (tp.get("note_he") or "").strip()
        if len(note_he) < 4 or vd.NIKUD_RE.search(note_he) or vd.hrr.ASCII_ALPHA_RE.search(note_he):
            errs.add(f"seg.typo[{tp_i}]", "note_he invalid")
        sugg_nk = tp.get("suggested_nikud")
        if sugg_nk is not None:
            if vd.strip_nikud(sugg_nk) != vd.strip_nikud(tp["suggested_he"]):
                errs.add(f"seg.typo[{tp_i}]", "suggested_nikud drifted")
            for bchar, cmarks in vd.na.cluster_hebrew(sugg_nk):
                if vd.na.HEBREW_LETTER_RE.match(bchar) and len(vd.na.VOWEL_ONLY_RE.findall(cmarks)) > 1:
                    errs.add(f"seg.typo[{tp_i}]", "double vowel in suggested_nikud")
    for pe in (seg.get("editorial") or {}).get("punct_edits", []):
        if (pe.get("replace_len") or 0) > 0:
            rp, rlen = pe["raw_pos"], pe["replace_len"]
            for ts, te in typo_span_set:
                if not (rp + rlen <= ts or rp >= te):
                    errs.add("seg.editorial", "punct_edit collides with typo span")


class TestSchemaAndValidateDataTypos(unittest.TestCase):
    def setUp(self) -> None:
        self.maamar_schema = json.loads((ROOT / "schema" / "maamar.schema.json").read_text(encoding="utf-8"))

    def test_valid_typo_passes_schema_and_invariants(self) -> None:
        raw = "הוא מכון משכן חוצונים וכחות רעות"
        nikud = "הוּא מָכוֹן מִשְׁכַּן חוּצּוּנִים וְכֹחוֹת רָעוֹת"
        idx = raw.index("חוצונים")
        tp = {
            "char_start": idx,
            "char_end": idx + len("חוצונים"),
            "original_he": "חוצונים",
            "suggested_he": "חיצונים",
            "suggested_nikud": "חִיצוֹנִים",
            "kind": "ocr_letter_swap",
            "note_he": "שיבוש דפוס בין יו״ד לווי״ו בתיבת חיצונים",
            "detection_source": "hybrid_verified",
        }
        shard = _make_minimal_valid_shard(raw, nikud, typos=[tp])
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(shard, self.maamar_schema, self.maamar_schema, "maamar", errs)
        self.assertEqual(errs.errors, [])
        _validate_typos_in_segment(shard["segments"][0], errs)
        self.assertEqual(errs.errors, [])

    def test_rejects_bad_spans_noop_pointed_notes_drift_and_punct_collision(self) -> None:
        raw = "הוא מכון משכן חוצונים וכחות רעות"
        nikud = "הוּא מָכוֹן מִשְׁכַּן חוּצּוּנִים וְכֹחוֹת רָעוֹת"
        idx = raw.index("חוצונים")

        # 1. No-op suggested_he + pointed note_he + drifted suggested_nikud + double vowel + punct collision
        bad_typos = [
            {
                "char_start": idx,
                "char_end": idx + len("חוצונים"),
                "original_he": "חוצונים",
                "suggested_he": "חוצונים",
                "suggested_nikud": "חִיצוֹנִים",
                "kind": "ocr_letter_swap",
                "note_he": "הערה מנוקדת חִיצוֹנִים",
            },
            {
                "char_start": idx - 2,
                "char_end": idx + 2,
                "original_he": "כן ח",
                "suggested_he": "כן חח",
                "suggested_nikud": "כֵּן חַ\u05b8ח",
                "kind": "ocr_letter_swap",
                "note_he": "ASCII note invalid",
            },
        ]
        shard = _make_minimal_valid_shard(
            raw,
            nikud,
            typos=bad_typos,
            punct_edits=[{"raw_pos": idx, "replace_len": 2, "text": "."}],
        )
        errs = vd.ValidationErrorList()
        _validate_typos_in_segment(shard["segments"][0], errs)
        self.assertGreaterEqual(len(errs.errors), 5)


class TestValidateBatchTypos(unittest.TestCase):
    def test_validate_typo_triage_decisions(self) -> None:
        in_items = [
            {"tid": "typo-0001", "original_he": "חוצונים", "current_nikud": "חוּצּוּנִים"},
            {"tid": "typo-0002", "original_he": "מכון", "current_nikud": "מְכַוֵּן"},
            {"tid": "typo-0003", "original_he": "הי'", "current_nikud": "הָיָ'"},
        ]
        good = [
            {
                "tid": "typo-0001",
                "decision": "confirmed_typo",
                "suggested_he": "חיצונים",
                "suggested_nikud": "חִיצוֹנִים",
                "kind": "ocr_letter_swap",
                "note_he": "טעות דפוס חילוף יו״ד בווי״ו",
            },
            {
                "tid": "typo-0002",
                "decision": "nikud_only",
                "fixed_nikud": "מָכוֹן",
                "note_he": "הניקוד השגוי צריך להיות מכון",
            },
            {
                "tid": "typo-0003",
                "decision": "false_positive",
                "reason_he": "קיצור דפוס תקין של תיבת היה",
            },
        ]
        cnt, errs, warns = vb.validate_typo_triage(in_items, good)
        self.assertEqual(cnt, 3)
        self.assertEqual(errs, [])
        self.assertEqual(warns, [])

        bad = [
            {
                "tid": "typo-0001",
                "decision": "confirmed_typo",
                "suggested_he": "חוצונים",
                "kind": "bad_kind",
                "note_he": "קצר",
            },
            {"tid": "typo-0002", "decision": "nikud_only", "fixed_nikud": "מָכִין"},  # drifted consonants
        ]
        _, errs_bad, _ = vb.validate_typo_triage(in_items, bad)
        self.assertGreaterEqual(len(errs_bad), 3)

    def test_validate_typo_blind_verdicts(self) -> None:
        in_items = [
            {"bid": "tb-0001", "original_he": "חוצונים"},
            {"bid": "tb-0002", "original_he": "תרמוד"},
        ]
        good = [
            {
                "bid": "tb-0001",
                "context_reading_he": "המחבר מתאר מקום אחיזה לכחות החיצוניים",
                "v": "accepted",
                "suggested_he": "חיצונים",
                "kind": "ocr_letter_swap",
                "note_he": "שגיאת דפוס במקום חיצונים",
            },
            {
                "bid": "tb-0002",
                "context_reading_he": "המאמר מזכיר את העיר תרמוד בגמרא",
                "v": "rejected",
                "notes": "תיבת תרמוד נכונה לפי הסוגיא",
            },
        ]
        cnt, errs, _ = vb.validate_typo_blind(in_items, good)
        self.assertEqual(cnt, 2)
        self.assertEqual(errs, [])

        bad = [
            {
                "bid": "tb-0001",
                "context_reading_he": "שׁוֹגֶה",  # pointed + too short
                "v": "accepted",
                "suggested_he": "חוצונים",  # identical to original
                "kind": "ocr_letter_swap",
                "note_he": "א",
            }
        ]
        _, errs_bad, _ = vb.validate_typo_blind(in_items, bad)
        self.assertGreaterEqual(len(errs_bad), 4)


class TestDetectTyposPipeline(unittest.TestCase):
    def test_berel_sliding_window_aggregation_without_truncation(self) -> None:
        words = ["דבר"] * 220
        words[195] = "חוצונים"  # well past window 1 (> 180)

        class _FakeVec:
            def __init__(self, vals):
                self._vals = vals

            def tolist(self):
                return self._vals

        class _FakeTorch:
            @staticmethod
            @contextmanager
            def no_grad():
                yield

            @staticmethod
            def softmax(logits, dim=-1):
                # logits is 3D list [1, seq, 2]
                row = []
                for pair in logits[0]:
                    exps = [math.exp(pair[0]), math.exp(pair[1])]
                    s = sum(exps)
                    row.append([exps[0] / s, exps[1] / s])

                class _Arr:
                    def __init__(self, r):
                        self.r = r

                    def __getitem__(self, item):
                        # slice (0, :, 1)
                        return _FakeVec([p[item[2]] for p in self.r])

                return _Arr(row)

        class _FakeEnc(dict):
            def __init__(self, wids):
                super().__init__(input_ids=wids)
                self._wids = wids

            def word_ids(self, batch_index=0):
                return self._wids

        class _FakeTokenizer:
            def __call__(
                self, win_words, is_split_into_words=True, truncation=True, max_length=256, return_tensors="pt"
            ):
                # [None] + subtokens + [None]; simulate 2 subtokens per word to verify first-subtoken selection
                wids = [None]
                tokens = ["[CLS]"]
                for i, w in enumerate(win_words):
                    if len(wids) + 2 >= max_length:
                        break
                    wids.extend([i, i])
                    tokens.extend([w, "##x"])
                wids.append(None)
                tokens.append("[SEP]")
                enc = _FakeEnc(wids)
                enc["tokens"] = tokens
                return enc

        class _FakeModel:
            def __call__(self, input_ids=None, tokens: list[str] | None = None, **kwargs):
                assert tokens is not None
                logits_seq = []
                for tok in tokens:
                    if tok == "חוצונים":
                        logits_seq.append([0.0, 4.0])  # high P(err) ~ 0.982
                    else:
                        logits_seq.append([4.0, 0.0])  # low P(err) ~ 0.018
                return SimpleNamespace(logits=[logits_seq])

        with mock.patch.dict(sys.modules, {"torch": _FakeTorch}):
            scores = dt.score_berel_windows_for_tokens(
                words,
                _FakeTokenizer(),
                _FakeModel(),
                error_label_id=1,
                window_words=100,
                window_stride=60,
                max_length=160,
            )
        self.assertEqual(len(scores), 220)
        self.assertGreater(scores[195], 0.95)
        self.assertLess(scores[10], 0.05)

    def test_scan_channels_c_and_d_and_prepare_apply_canary_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            shard_p = tdir / "chanukah-5675-02.json"
            raw = (
                "ויש לומר שכל אדם צריך להזהר בדבר זה מאוד, ובסוף ה' מלאכים כתב שצריך ללכת בדרך "
                "הישר ולקבוע מיהא בלבו משכן חוצונים ילהיפוך ולכבד את התורה הקדושה תמיד."
            )
            nikud = " ".join(
                "בְּדָבָר" if w not in ("מלאכים", "חוצונים", "ילהיפוך", "מיהא", "ה'") else w for w in raw.split()
            )
            # Build consonant-matched nikud quickly
            nikud = raw.replace("חוצונים", "חוּצּוּנִים").replace("ילהיפוך", "יִלְּהִיפּוּךְ").replace("מכון", "מְכַוֵּן")
            doc = _make_minimal_valid_shard(raw, nikud)
            idx_m = raw.index("מלאכים")
            doc["citations"] = [
                {
                    "citation_id": "cit-1",
                    "seg_index": 1,
                    "source_anchor": {
                        "char_start": raw.index("ובסוף"),
                        "char_end": idx_m + len("מלאכים"),
                        "exact_text": raw[raw.index("ובסוף") : idx_m + len("מלאכים")],
                    },
                    "category": "rishonim",
                    "citation_mode": "explicit_locus",
                    "usage_role": "proof_text",
                    "display_ref_he": 'רמב"ם הלכות מלכים',
                    "sefaria_ref": "Mishneh Torah, Kings and Wars 1:1",
                    "sefaria_url": "https://www.sefaria.org/Mishneh_Torah,_Kings_and_Wars.1.1",
                    "canonical_excerpt_he": "אין מעמידין מלך אלא על פי בית דין של שבעים ואחד",
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": 0.95,
                        "audit_id": "aud-1",
                    },
                }
            ]
            # Extra valid words across other segments to populate clean Canary pool
            raw2 = ("תורה מצוה שלום עולם חכמה " * 9) + ("תודה שלוה חומה עולת " * 9)
            doc["segments"].append(
                {
                    "seg_index": 2,
                    "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:2",
                    "discourse_role": "yesod",
                    "source_raw": raw2,
                    "source_nikud": raw2,
                    "rashei_tevos": [],
                    "step_he": "עוד ביאור בענין עבודת האדם בתורה",
                }
            )
            shard_p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            sm_counts = Counter(
                {
                    "חיצונים": 250,
                    "ולהיפוך": 180,
                    "מלכים": 120,
                    "תורה": 40,
                    "שלום": 40,
                    "שלוה": 40,
                    "חכמה": 40,
                    "חומה": 40,
                    "עולם": 40,
                    "עולת": 40,
                    "מיהא": 1,
                }
            )
            classical_counts = Counter({"מיהא": 800, "חיצונים": 200, "ולהיפוך": 100})
            for w in raw2.split():
                sm_counts[w] += 20

            run_dir = tdir / "run_01"
            run_dir.mkdir(parents=True, exist_ok=True)
            # Pre-seed parallel_retriever-style candidates.json to verify zero filename collision
            sentinel_parallel = {
                "chanukah-5675-02": [{"cid": "par-cand-1", "sefaria_ref": "Shem MiShmuel, Vayeshev 1:1"}]
            }
            (run_dir / "candidates.json").write_text(
                json.dumps(sentinel_parallel, ensure_ascii=False), encoding="utf-8"
            )

            berel_ovr = {
                ("chanukah-5675-02", 1): [0.05] * len(raw.split()),
                ("chanukah-5675-02", 2): [0.02] * len(raw2.split()),
            }
            scan_res = dt.scan_corpus_candidates(
                run_dir,
                berel_scores_override=berel_ovr,
                shards_override=[(shard_p, doc)],
                sm_counts_override=sm_counts,
                classical_counts_override=classical_counts,
                mlm_hits_override={},
            )
            self.assertGreaterEqual(scan_res["total_candidates"], 3)
            self.assertEqual(
                json.loads((run_dir / "candidates.json").read_text(encoding="utf-8")),
                sentinel_parallel,
            )
            cands = json.loads((run_dir / "typo_candidates.json").read_text(encoding="utf-8"))["candidates"]
            flagged_words = {c["original_he"] for c in cands}
            self.assertIn("חוצונים", flagged_words)
            self.assertIn("ילהיפוך", flagged_words)
            self.assertIn("מלאכים", flagged_words)
            # Valid Aramaic מיהא with classical_count=800 must NOT be flagged
            self.assertNotIn("מיהא", flagged_words)

            # Write triage authored verdicts under typo_triage_authored/
            triage_out = run_dir / "typo_triage_authored"
            triage_out.mkdir(parents=True, exist_ok=True)
            tverdicts = []
            for c in cands:
                if c["original_he"] == "חוצונים":
                    tverdicts.append(
                        {
                            "tid": c["tid"],
                            "decision": "confirmed_typo",
                            "suggested_he": "חיצונים",
                            "suggested_nikud": "חִיצוֹנִים",
                            "kind": "ocr_letter_swap",
                            "note_he": "חילוף אות בדפוס במקום חיצונים",
                        }
                    )
                else:
                    tverdicts.append({"tid": c["tid"], "decision": "false_positive", "reason_he": "דוגמת בדיקה"})
            (triage_out / "tverdict_01.json").write_text(json.dumps(tverdicts, ensure_ascii=False), encoding="utf-8")

            prep_res = dt.prepare_blind_batches(run_dir, shards_override=[(shard_p, doc)])
            self.assertEqual(prep_res["real_count"], 1)
            self.assertGreaterEqual(prep_res["canary_count"], 1)

            key_items = json.loads((run_dir / "typo_blind_key.json").read_text(encoding="utf-8"))["items"]
            bverdicts_dir = run_dir / "typo_blind_verdicts"
            bverdicts_dir.mkdir(parents=True, exist_ok=True)

            # 1. Canary false-accept must trip GateError even under python -O
            bad_verdicts = [
                {
                    "bid": it["bid"],
                    "context_reading_he": "בדיקת הקשר של המילה בתוך המאמר",
                    "v": "accepted",
                    "suggested_he": it["proposed_he"],
                    "kind": "ocr_letter_swap",
                    "note_he": "בדיקת מסיח",
                }
                for it in key_items
            ]
            (bverdicts_dir / "tbverdict_01.json").write_text(
                json.dumps({"verdicts": bad_verdicts}, ensure_ascii=False), encoding="utf-8"
            )
            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(tdir / "issues.jsonl")}),
                self.assertRaises(GateError),
            ):
                dt.apply_verified_typos_and_nikud(
                    run_dir,
                    shards_override=[(shard_p, doc)],
                    sqlite_path=tdir / "missing.sqlite",
                    typo_overrides_path=tdir / "typo_ov.json",
                    contextual_overrides_path=tdir / "ctx_ov.json",
                    manifest_path=tdir / "manifest.json",
                    audit_log_path=tdir / "audit.json",
                )

            # 2. Rejecting decoys and accepting real typo applies cleanly + nikud_only fix
            good_verdicts = []
            for it in key_items:
                if it["is_canary"]:
                    good_verdicts.append(
                        {
                            "bid": it["bid"],
                            "context_reading_he": "בדיקת הקשר של המילה בתוך המאמר",
                            "v": "rejected",
                            "notes": "המילה במקור נכונה לפי ההקשר",
                        }
                    )
                else:
                    good_verdicts.append(
                        {
                            "bid": it["bid"],
                            "context_reading_he": "המאמר מדבר על משכן לכוחות חיצוניים",
                            "v": "accepted",
                            "suggested_he": "חיצונים",
                            "kind": "ocr_letter_swap",
                            "note_he": "שיבוש דפוס במקום חיצונים",
                        }
                    )
            (bverdicts_dir / "tbverdict_01.json").write_text(
                json.dumps({"verdicts": good_verdicts}, ensure_ascii=False), encoding="utf-8"
            )
            # Also verify nikud_only extra fix on another token ("הישר" -> "הַיָּשָׁר")
            hayashar_idx = raw.index("הישר")
            apply_res = dt.apply_verified_typos_and_nikud(
                run_dir,
                shards_override=[(shard_p, doc)],
                sqlite_path=tdir / "missing.sqlite",
                typo_overrides_path=tdir / "typo_ov.json",
                contextual_overrides_path=tdir / "ctx_ov.json",
                manifest_path=tdir / "manifest.json",
                audit_log_path=tdir / "audit.json",
                extra_nikud_fixes=[
                    {
                        "maamar_id": "chanukah-5675-02",
                        "seg_index": 1,
                        "char_start": hayashar_idx,
                        "char_end": hayashar_idx + len("הישר"),
                        "original_he": "הישר",
                        "fixed_nikud": "הַיָּשָׁר",
                    }
                ],
            )
            self.assertEqual(apply_res["accepted_typos"], 1)
            self.assertEqual(apply_res["canary_false_accepts"], 0)
            self.assertEqual(apply_res["applied_nikud_fixes"], 1)
            self.assertTrue((run_dir / "typo_apply_summary.json").exists())

            reloaded = json.loads(shard_p.read_text(encoding="utf-8"))
            seg1 = reloaded["segments"][0]
            self.assertEqual(len(seg1["typos"]), 1)
            self.assertEqual(seg1["typos"][0]["suggested_he"], "חיצונים")
            self.assertEqual(seg1["typos"][0]["suggested_nikud"], "חִיצוֹנִים")
            self.assertEqual(vd.strip_nikud(seg1["source_nikud"]), vd.strip_nikud(seg1["source_raw"]))
            self.assertIn("הַיָּשָׁר", seg1["source_nikud"])

            ctx_ov = json.loads((tdir / "ctx_ov.json").read_text(encoding="utf-8"))
            self.assertIn("הַיָּשָׁר", ctx_ov["overrides"].values())

    def test_citation_anchor_catches_eruvin_ocr_swap(self) -> None:
        raw = 'וכבש"ס עירוכין דף כ"א ע"א מפורש שם'
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in __import__("re").finditer(r"\S+", raw)]
        seg = {"seg_index": 2, "source_raw": raw}
        citations = [
            {
                "seg_index": 2,
                "source_text_available": True,
                "sefaria_ref": "Eruvin 21a:1",
                "display_ref_he": "עירובין כ״א ע״א",
                "canonical_excerpt_he": "דרש רבא מאי דכתיב",
                "source_anchor": {"char_start": 0, "char_end": 18},
            }
        ]
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as _con:
            anomalies = dt.find_citation_anchor_anomalies(
                seg,
                citations,
                tok_spans,
                [0.0] * len(tok_spans),
                {},
                {},
                sqlite_cur=_con.cursor(),
            )
        self.assertTrue(
            any(
                a["original_he"] == "עירוכין" and a["neighbor"] == "עירובין" and a["reason"] == "biblio_ref_mismatch"
                for a in anomalies
            )
        )

    def test_68_section_live_urls_and_1d_introduction_diff(self) -> None:
        self.assertEqual(dt.resolve_section_id("Miketz"), "miketz")
        self.assertEqual(dt.resolve_section_id("V'Zot HaBerachah"), "vezos-haberachah")
        self.assertEqual(dt.resolve_section_id("Introduction"), "introduction")
        self.assertIn("Shem%20MiShmuel%2C%20Miketz", dt.sefaria_live_url_for_section("miketz") or "")
        self.assertIn("V%27Zot%20HaBerachah", dt.sefaria_live_url_for_section("vezos-haberachah") or "")

        live_he = {
            "miketz": [[], [], ["שני שלום", "וזה כנראה התעוררת בלב ישראל"]],
            "vezos-haberachah": [[], ["אשר חלק חוצונים מברכתו"]],
            "introduction": ["הקדמה ראשונה", "דבר זה איני צודק כלל"],
        }
        d_mk = dt.diff_segment_against_live_sefaria(
            {"sefaria_segment_ref": "Shem MiShmuel, Miketz 3:2", "source_raw": "וזה כנראה התעוררות בלב ישראל"},
            live_he,
        )
        self.assertEqual([(d["original_he"], d["api_suggested_he"]) for d in d_mk], [("התעוררות", "התעוררת")])

        d_vz = dt.diff_segment_against_live_sefaria(
            {"sefaria_segment_ref": "Shem MiShmuel, V'Zot HaBerachah 2:1", "source_raw": "אשר חלק חוצונים מברכתו"},
            {"vezos-haberachah": [[], ["אשר חלק חיצונים מברכתו"]]},
        )
        self.assertEqual([(d["original_he"], d["api_suggested_he"]) for d in d_vz], [("חוצונים", "חיצונים")])

        d_intro = dt.diff_segment_against_live_sefaria(
            {"sefaria_segment_ref": "Shem MiShmuel, Introduction 1:2", "source_raw": "דבר זה אינו צודק כלל"},
            live_he,
        )
        self.assertEqual([(d["original_he"], d["api_suggested_he"]) for d in d_intro], [("אינו", "איני")])

        d_intro_1arg = dt.diff_segment_against_live_sefaria(
            {"sefaria_segment_ref": "Shem MiShmuel, Introduction 2", "source_raw": "דבר זה אינו צודק כלל"},
            live_he,
        )
        self.assertEqual([(d["original_he"], d["api_suggested_he"]) for d in d_intro_1arg], [("אינו", "איני")])

    def test_scoped_run_isolation_zero_typo_path_and_override_replay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            p_chan = tdir / "chanukah-5675-02.json"
            existing_typo = {
                "char_start": 0,
                "char_end": 7,
                "original_he": "חוצונים",
                "suggested_he": "חיצונים",
                "kind": "ocr_letter_swap",
                "note_he": "הערה קיימת משמרת",
            }
            doc_chan = _make_minimal_valid_shard("חוצונים במאמר", "חוּצּוּנִים בְּמַאֲמָר", typos=[existing_typo])
            p_chan.write_text(json.dumps(doc_chan, ensure_ascii=False), encoding="utf-8")

            p_mik = tdir / "miketz-5672-01.json"
            raw_mik = "והנה יוסף הצדיק מכון במשכן שלו לעם ישראל תמיד."
            nk_mik = "וְהִנֵּה יוֹסֵף הַצַּדִּיק מְכַוֵּן בְּמִשְׁכָּן שֶׁלּוֹ לְעַם יִשְׂרָאֵל תָּמִיד."
            doc_mik = _make_minimal_valid_shard(raw_mik, nk_mik)
            doc_mik["maamar_id"] = "miketz-5672-01"
            doc_mik["section_id"] = "miketz"
            doc_mik["segments"][0]["sefaria_segment_ref"] = "Shem MiShmuel, Miketz 1:1"
            p_mik.write_text(json.dumps(doc_mik, ensure_ascii=False), encoding="utf-8")

            run_dir = tdir / "run_mik"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "deterministic_packets.json").write_text(
                json.dumps([{"maamar_id": "miketz-5672-01"}], ensure_ascii=False), encoding="utf-8"
            )
            sm_counts: Counter[str] = Counter({str(w): 50 for w in raw_mik.split()})
            sm_counts["והנה"] = 1
            classical_counts: Counter[str] = Counter({"והנה": 1, "מכון": 500})
            berel_ovr = {("miketz-5672-01", 1): [0.95] + [0.02] * (len(raw_mik.split()) - 1)}

            scan_res = dt.scan_corpus_candidates(
                run_dir,
                berel_scores_override=berel_ovr,
                shards_override=[(p_chan, doc_chan), (p_mik, doc_mik)],
                sm_counts_override=sm_counts,
                classical_counts_override=classical_counts,
                mlm_hits_override={},
            )
            self.assertEqual(scan_res["scoped_maamar_ids"], ["miketz-5672-01"])
            cands = json.loads((run_dir / "typo_candidates.json").read_text(encoding="utf-8"))["candidates"]
            self.assertTrue(all(c["maamar_id"] == "miketz-5672-01" for c in cands))

            # Triage classifies every candidate cleanly -> zero real confirmed typos -> 0 blind batches
            triage_dir = run_dir / "typo_triage_authored"
            triage_dir.mkdir(parents=True, exist_ok=True)
            m_pos = raw_mik.index("מכון")
            tverdicts = [
                (
                    {
                        "tid": c["tid"],
                        "decision": "nikud_only",
                        "fixed_nikud": "מָכוֹן",
                        "note_he": "מכון במשמעות מקום ולא מכוון",
                    }
                    if c["original_he"] == "מכון"
                    else {
                        "tid": c["tid"],
                        "decision": "false_positive",
                        "reason_he": "מילת פתיחה תקינה לחלוטין",
                    }
                )
                for c in cands
            ]
            (triage_dir / "tverdict_01.json").write_text(json.dumps(tverdicts, ensure_ascii=False), encoding="utf-8")

            prep_zero = dt.prepare_blind_batches(run_dir, shards_override=[(p_chan, doc_chan), (p_mik, doc_mik)])
            self.assertEqual(prep_zero["real_count"], 0)
            self.assertEqual(prep_zero["batch_count"], 0)
            self.assertEqual(list((run_dir / "typo_blind_batches").glob("tbbatch_*.json")), [])

            apply_zero = dt.apply_verified_typos_and_nikud(
                run_dir,
                shards_override=[(p_chan, doc_chan), (p_mik, doc_mik)],
                sqlite_path=tdir / "missing.sqlite",
                typo_overrides_path=tdir / "typo_ov.json",
                contextual_overrides_path=tdir / "ctx_ov.json",
                manifest_path=tdir / "manifest.json",
                audit_log_path=tdir / "audit.json",
                extra_nikud_fixes=[
                    {
                        "maamar_id": "miketz-5672-01",
                        "seg_index": 1,
                        "char_start": m_pos,
                        "char_end": m_pos + len("מכון"),
                        "original_he": "מכון",
                        "fixed_nikud": "מָכוֹן",
                    }
                ],
            )
            self.assertEqual(apply_zero["applied_nikud_fixes"], 1)
            self.assertEqual(apply_zero["scoped_maamar_ids"], ["miketz-5672-01"])
            # Pre-existing chanukah shard typos untouched!
            self.assertEqual(json.loads(p_chan.read_text(encoding="utf-8"))["segments"][0]["typos"], [existing_typo])

            # Test persistent override replay & collision refusal
            fresh_mik = _make_minimal_valid_shard(raw_mik, nk_mik)
            fresh_mik["maamar_id"] = "miketz-5672-01"
            fresh_mik["section_id"] = "miketz"
            ctx_loaded = dt.load_contextual_nikud_overrides(tdir / "ctx_ov.json")
            self.assertEqual(dt.apply_persisted_nikud_overrides_to_shard(fresh_mik, ctx_loaded), 1)
            self.assertIn("מָכוֹן", fresh_mik["segments"][0]["source_nikud"])

            typo_ov_p = tdir / "typo_replay.json"
            typo_ov_p.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0.0",
                        "overrides": {
                            f"miketz-5672-01:1:{m_pos}:{m_pos + len('מכון')}:מכון": {
                                "char_start": m_pos,
                                "char_end": m_pos + len("מכון"),
                                "original_he": "מכון",
                                "suggested_he": "מוכן",
                                "kind": "wrong_word_print",
                                "note_he": "הערת תיקון לבדיקה",
                            },
                            "miketz-5672-01:1:0:5:דריפט": {
                                "char_start": 0,
                                "char_end": 5,
                                "original_he": "דריפט",
                                "suggested_he": "אחר",
                                "kind": "ocr_letter_swap",
                                "note_he": "לא יוחל על ספאן שונה",
                            },
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            ov_loaded = dt.load_typo_overrides(typo_ov_p)
            self.assertEqual(dt.apply_persisted_typo_overrides_to_shard(fresh_mik, ov_loaded), 1)
            self.assertEqual(len(fresh_mik["segments"][0]["typos"]), 1)

            # Punct collision guard must refuse replaying an overlapping typo
            colliding_mik = _make_minimal_valid_shard(
                raw_mik,
                nk_mik,
                punct_edits=[{"raw_pos": m_pos, "replace_len": 2, "text": "."}],
            )
            colliding_mik["maamar_id"] = "miketz-5672-01"
            self.assertEqual(dt.apply_persisted_typo_overrides_to_shard(colliding_mik, ov_loaded), 0)
            self.assertNotIn("typos", colliding_mik["segments"][0])

    def test_verify_stage_outputs_typo_gates(self) -> None:
        pipe_scripts = str(ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts")
        if pipe_scripts not in sys.path:
            sys.path.insert(0, pipe_scripts)
        import assemble_and_merge as aam  # noqa: E402
        import verify_stage_outputs as vso  # noqa: E402

        self.assertTrue(hasattr(aam.dt, "apply_persisted_typo_overrides_to_shard"))
        self.assertTrue(hasattr(aam.dt, "apply_persisted_nikud_overrides_to_shard"))

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            run_dir = tdir / "run_gate"
            run_dir.mkdir(parents=True, exist_ok=True)
            env_patch = mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir / "issues.jsonl")})
            env_patch.start()
            self.addCleanup(env_patch.stop)
            (run_dir / "deterministic_packets.json").write_text(
                json.dumps([{"maamar_id": "chanukah-5675-02"}], ensure_ascii=False), encoding="utf-8"
            )
            raw = "ויש לומר מכון משכן חוצונים וכחות"
            (run_dir / "typo_candidates.json").write_text(
                json.dumps(
                    {
                        "scoped_maamar_ids": ["chanukah-5675-02"],
                        "total_candidates": 1,
                        "candidates": [
                            {
                                "tid": "typo-0001",
                                "maamar_id": "chanukah-5675-02",
                                "seg_index": 1,
                                "char_start": raw.index("חוצונים"),
                                "char_end": raw.index("חוצונים") + len("חוצונים"),
                                "original_he": "חוצונים",
                                "current_nikud": "חוּצּוּנִים",
                                "context_raw": raw,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            # Missing triage verdicts -> exit 2 + retry batch emitted
            self.assertEqual(vso.check_typo_triage_stage(run_dir), 2)
            self.assertTrue((run_dir / "retry_typo_triage_batches" / "retry_tbatch_01.json").exists())

            (run_dir / "typo_triage_authored").mkdir(parents=True, exist_ok=True)
            (run_dir / "typo_triage_authored" / "tverdict_01.json").write_text(
                json.dumps(
                    {
                        "verdicts": [
                            {
                                "tid": "typo-0001",
                                "decision": "confirmed_typo",
                                "suggested_he": "חיצונים",
                                "kind": "ocr_letter_swap",
                                "note_he": "חילוף אות בדפוס",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(vso.check_typo_triage_stage(run_dir), 0)

            (run_dir / "typo_blind_batches").mkdir(parents=True, exist_ok=True)
            pub_items = [
                {
                    "bid": "tb-0001",
                    "maamar_id": "chanukah-5675-02",
                    "seg_index": 1,
                    "original_he": "חוצונים",
                    "proposed_he": "חיצונים",
                    "context_raw": raw,
                },
                {
                    "bid": "tb-0002",
                    "maamar_id": "chanukah-5675-02",
                    "seg_index": 1,
                    "original_he": "וכחות",
                    "proposed_he": "ומחות",
                    "context_raw": raw,
                },
            ]
            (run_dir / "typo_blind_batches" / "tbbatch_01.json").write_text(
                json.dumps(pub_items, ensure_ascii=False), encoding="utf-8"
            )
            (run_dir / "typo_blind_key.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {**pub_items[0], "is_canary": False},
                            {**pub_items[1], "is_canary": True},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            # Missing blind verdicts -> exit 2 + retry batch
            self.assertEqual(vso.check_typo_blind_stage(run_dir), 2)
            self.assertTrue((run_dir / "retry_typo_blind_batches" / "retry_tbbatch_01.json").exists())

            (run_dir / "typo_blind_verdicts").mkdir(parents=True, exist_ok=True)
            # Canary false accept -> exit 3
            (run_dir / "typo_blind_verdicts" / "tbverdict_01.json").write_text(
                json.dumps(
                    {
                        "verdicts": [
                            {
                                "bid": "tb-0001",
                                "context_reading_he": "תיאור משכן הכוחות החיצוניים במאמר",
                                "v": "accepted",
                                "suggested_he": "חיצונים",
                                "kind": "ocr_letter_swap",
                                "note_he": "חילוף אות בדפוס",
                            },
                            {
                                "bid": "tb-0002",
                                "context_reading_he": "אזכור הכוחות הרעות הנמשכות למשכן",
                                "v": "accepted",
                                "suggested_he": "ומחות",
                                "kind": "ocr_letter_swap",
                                "note_he": "מסיח שהתקבל בטעות",
                            },
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir / "issues.jsonl")}):
                self.assertEqual(vso.check_typo_blind_stage(run_dir), 3)

            # Retry overrides tb-0002 cleanly -> exit 0
            (run_dir / "typo_blind_verdicts" / "tbverdict_retry_01.json").write_text(
                json.dumps(
                    {
                        "verdicts": [
                            {
                                "bid": "tb-0002",
                                "context_reading_he": "אזכור הכוחות הרעות הנמשכות למשכן",
                                "v": "rejected",
                                "notes": "תיבה תקינה לחלוטין",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(vso.check_typo_blind_stage(run_dir), 0)

            fake_data = tdir / "data"
            (fake_data / "audits").mkdir(parents=True, exist_ok=True)
            (fake_data / "maamarim").mkdir(parents=True, exist_ok=True)
            (run_dir / "selfref_candidates.json").write_text(json.dumps({"items": []}), encoding="utf-8")
            (run_dir / "unresolved_self_refs.json").write_text(json.dumps({"items": []}), encoding="utf-8")
            with mock.patch.object(vso, "DATA_DIR", fake_data):
                self.assertEqual(vso.scan_post_merge(run_dir), 2)
                (run_dir / "typo_apply_summary.json").write_text(
                    json.dumps(
                        {
                            "scoped_maamar_ids": ["chanukah-5675-02"],
                            "canary_false_accept_rate": 0.0,
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                self.assertEqual(vso.scan_post_merge(run_dir), 0)

                # Unconditional post-merge check also rejects editorial parity violations on run shards
                bad_shard_dir = fake_data / "maamarim" / "chanukah"
                bad_shard_dir.mkdir(parents=True, exist_ok=True)
                (bad_shard_dir / "chanukah-5675-02.json").write_text(
                    json.dumps(
                        {
                            "maamar_id": "chanukah-5675-02",
                            "section_id": "chanukah",
                            "mavo": {
                                "opening_anchor": {
                                    "sefaria_ref": "Genesis 1:1",
                                    "display_ref_he": "בראשית א׳:א׳",
                                },
                                "kushyos": [],
                                "summary_he": "",
                            },
                            "segments": [
                                {
                                    "seg_index": 1,
                                    "source_raw": "קטע לבדיקה",
                                    "source_nikud": "קֶטַע לִבְדִיקָה",
                                    "editorial": {
                                        "punct_edits": [{"raw_pos": 0, "replace_len": 0, "text": "”"}],
                                        "sub_segments": [],
                                    },
                                }
                            ],
                            "citations": [],
                            "self_refs": [],
                            "parallels": [],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                self.assertEqual(vso.scan_post_merge(run_dir), 2)


class TestUpgradedChannelsAndNewStrategies(unittest.TestCase):
    def setUp(self) -> None:
        self.maamar_schema = json.loads((ROOT / "schema" / "maamar.schema.json").read_text(encoding="utf-8"))

    def test_schema_and_validators_accept_dittography_and_new_sources(self) -> None:
        raw = "מלכות מלכות בית חשמונאי קדושה"
        nikud = "מַלְכוּת מַלְכוּת בֵּית חַשְׁמוֹנַאי קְדוֹשָׁה"
        for src in ("dittography", "sm_collocation", "mlm_logodds", "ocr_witness", "ocr_lattice"):
            tp = {
                "char_start": 0,
                "char_end": len("מלכות מלכות"),
                "original_he": "מלכות מלכות",
                "suggested_he": "מלכות",
                "kind": "dittography",
                "note_he": "כפילות תיבה בדפוס במקום מלכות",
                "detection_source": src,
            }
            shard = _make_minimal_valid_shard(raw, nikud, typos=[tp])
            errs = vd.ValidationErrorList()
            vd.validate_against_schema(shard, self.maamar_schema, self.maamar_schema, "maamar", errs)
            self.assertEqual(errs.errors, [], msg=f"Failed schema for detection_source={src}: {errs.errors}")

        in_t = [{"tid": "typo-0001", "original_he": "מלכות מלכות", "current_nikud": "מַלְכוּת מַלְכוּת"}]
        out_t = [
            {
                "tid": "typo-0001",
                "decision": "confirmed_typo",
                "suggested_he": "מלכות",
                "kind": "dittography",
                "note_he": "כפילות תיבה בשגגת הדפוס",
            }
        ]
        _, errs_t, _ = vb.validate_typo_triage(in_t, out_t)
        self.assertEqual(errs_t, [])

        in_b = [{"bid": "tb-0001", "original_he": "מלכות מלכות"}]
        out_b = [
            {
                "bid": "tb-0001",
                "context_reading_he": "המאמר מדבר על מלכות בית חשמונאי בימי הבית",
                "v": "accepted",
                "suggested_he": "מלכות",
                "kind": "dittography",
                "note_he": "כפילות תיבה בטעות בדפוס",
            }
        ]
        _, errs_b, _ = vb.validate_typo_blind(in_b, out_b)
        self.assertEqual(errs_b, [])

    def test_channel_a_subtoken_maxpool_geresh_and_ocr_acronym(self) -> None:
        class _FakeVec:
            def __init__(self, vals):
                self._vals = vals

            def tolist(self):
                return self._vals

        class _FakeTorch:
            @staticmethod
            @contextmanager
            def no_grad():
                yield

            @staticmethod
            def softmax(logits, dim=-1):
                row = []
                for pair in logits[0]:
                    exps = [math.exp(pair[0]), math.exp(pair[1])]
                    s = sum(exps)
                    row.append([exps[0] / s, exps[1] / s])

                class _Arr:
                    def __init__(self, r):
                        self.r = r

                    def __getitem__(self, item):
                        return _FakeVec([p[item[2]] for p in self.r])

                return _Arr(row)

        class _FakeEnc(dict):
            def __init__(self, wids, tokens):
                super().__init__(input_ids=wids, tokens=tokens)
                self._wids = wids

            def word_ids(self, batch_index=0):
                return self._wids

        class _FakeTokenizer:
            def __call__(self, win_words, **_kw):
                wids = [None]
                tokens = ["[CLS]"]
                for i, w in enumerate(win_words):
                    if w == "בפורוש":
                        wids.extend([i, i])
                        tokens.extend(["בפור", "##וש"])
                    else:
                        wids.append(i)
                        tokens.append(w)
                wids.append(None)
                tokens.append("[SEP]")
                return _FakeEnc(wids, tokens)

        class _FakeModel:
            def __call__(self, input_ids=None, tokens: list[str] | None = None, **_kw):
                assert tokens is not None
                # First subtoken "בפור" gets low error (0.09), suffix "##וש" gets high error (0.92)
                logits_seq = [[0.0, 2.4] if tok == "##וש" else [2.4, 0.0] for tok in tokens]
                return SimpleNamespace(logits=[logits_seq])

        with mock.patch.dict(sys.modules, {"torch": _FakeTorch}):
            scores = dt.score_berel_windows_for_tokens(
                ["דבר", "בפורוש", "גדול"],
                _FakeTokenizer(),
                _FakeModel(),
                error_label_id=1,
            )
        self.assertGreater(scores[1], 0.88)
        self.assertLess(scores[0], 0.15)

        # Verify geresh/proclitic suppression vs watchlist ("אבו'", "בחו'") & OCR-swapped acronym ("יא\"כ" -> "וא\"כ")
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            raw = "הי' כשהי' ועלי' שהי' בחו' אבו' יעק\"א יא\"כ דברי תורה"
            doc = _make_minimal_valid_shard(raw, raw)
            rt_s = raw.index('יעק"א')
            ya_s = raw.index('יא"כ')
            doc["segments"][0]["rashei_tevos"] = [
                {"char_start": rt_s, "char_end": rt_s + len('יעק"א'), "abbr": 'יעק"א', "expanded_he": "יעקב אבינו"},
                {"char_start": ya_s, "char_end": ya_s + len('יא"כ'), "abbr": 'יא"כ', "expanded_he": "אם כן"},
            ]
            # Add corpus frequency shard so rt_freq['וא"כ'] >= 20
            rt_doc = _make_minimal_valid_shard('וא"כ', 'וא"כ')
            rt_doc["maamar_id"] = "chanukah-5675-99"
            rt_doc["segments"][0]["rashei_tevos"] = [
                {"char_start": 0, "char_end": 4, "abbr": 'וא"כ', "expanded_he": "ואם כן"}
            ] * 25
            shard_p = tdir / "chanukah-5675-02.json"
            shard_p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            rt_p = tdir / "chanukah-5675-99.json"
            rt_p.write_text(json.dumps(rt_doc, ensure_ascii=False), encoding="utf-8")

            run_dir = tdir / "run_a"
            berel_ovr = {("chanukah-5675-02", 1): [0.99] * 8 + [0.05, 0.05]}
            sm_counts = Counter({"תורה": 30, "דברי": 30, "בפירוש": 30, "הוא": 50})
            dt.scan_corpus_candidates(
                run_dir,
                berel_scores_override=berel_ovr,
                shards_override=[(shard_p, doc), (rt_p, rt_doc)],
                maamar_ids=["chanukah-5675-02"],
                sm_counts_override=sm_counts,
                classical_counts_override=Counter(),
                mlm_hits_override={},
            )
            cands = json.loads((run_dir / "typo_candidates.json").read_text(encoding="utf-8"))["candidates"]
            flagged = {c["original_he"]: c for c in cands}
            for valid_abbr in ("הי'", "כשהי'", "ועלי'", "שהי'", 'יעק"א'):
                self.assertNotIn(valid_abbr, flagged)
            self.assertIn("בחו'", flagged)
            self.assertIn("אבו'", flagged)
            self.assertIn('יא"כ', flagged)
            self.assertIn('וא"כ', [n["word"] for n in flagged['יא"כ']["signals"]["suggested_neighbors"]])

    def test_channel_c_proclitic_filter_recurring_ocr_ratio_and_edit2_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            raw = "האדם וכשהיה הולך בענין עירוכין של התעיררת מתיתם לעולם"
            doc = _make_minimal_valid_shard(raw, raw)
            sp = tdir / "chanukah-5675-02.json"
            sp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            run_dir = tdir / "run_c"

            sm_counts = Counter(
                {
                    "האדם": 100,
                    "היה": 200,  # stem for וכשהיה -> suppressed by proclitic filter
                    "הולך": 60,
                    "לעולם": 200,
                    "עירוכין": 1,  # cl=54 vs 2626 -> >= 40x recurring OCR rule
                    "עירובין": 35,
                    "התעוררות": 120,  # 2-edit OCR neighbor for התעיררת
                    "מתיחס": 45,  # 2-edit OCR neighbor for מתיתם (ת->ח, ם->ס)
                    "בשהיה": 250,  # proclitic false neighbor check
                }
            )
            classical_counts = Counter(
                {
                    "היה": 3000,
                    "עירוכין": 54,
                    "עירובין": 2626,
                    "התעוררות": 900,
                    "מתיחס": 700,
                }
            )
            berel_ovr = {("chanukah-5675-02", 1): [0.02] * len(raw.split())}
            dt.scan_corpus_candidates(
                run_dir,
                berel_scores_override=berel_ovr,
                shards_override=[(sp, doc)],
                sm_counts_override=sm_counts,
                classical_counts_override=classical_counts,
                mlm_hits_override={},
            )
            cands = json.loads((run_dir / "typo_candidates.json").read_text(encoding="utf-8"))["candidates"]
            by_w = {c["original_he"]: [n["word"] for n in c["signals"]["suggested_neighbors"]] for c in cands}
            self.assertNotIn("וכשהיה", by_w)
            self.assertIn("עירוכין", by_w)
            self.assertIn("עירובין", by_w["עירוכין"])
            self.assertIn("התעיררת", by_w)
            self.assertIn("התעוררות", by_w["התעיררת"])
            self.assertIn("מתיתם", by_w)
            self.assertIn("מתיחס", by_w["מתיתם"])

    def test_channel_d_universal_book_gematria_sqlite_and_ktiv_filter(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "mini.sqlite"
            con = sqlite3.connect(str(db_p))
            con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
            con.execute(
                "INSERT INTO segments VALUES (?, ?)",
                ("Sanhedrin 26a:1", "אמר רב יהודה אמר רב לעולם ישלים אדם פרשיותיו"),
            )
            con.commit()
            con.close()

            raw = 'ובמסכת סנהדרים דף כ"ז ע"א איתא לעולם ישלם אדם חוצונים וגו\''
            tok_spans = [(m.start(), m.end(), m.group(0)) for m in __import__("re").finditer(r"\S+", raw)]
            seg = {"seg_index": 1, "source_raw": raw}
            citations = [
                {
                    "seg_index": 1,
                    "source_text_available": True,
                    "sefaria_ref": "Sanhedrin 26a:1",
                    "display_ref_he": "סנהדרין כ״ו ע״א",
                    "canonical_excerpt_he": "שלא מצינו חיצונים בפרשה",
                    "source_anchor": {
                        "char_start": raw.index("סנהדרים"),
                        "char_end": raw.index("וגו'") + 4,
                    },
                    "verification": {"status": "verified_exact"},
                }
            ]
            con = sqlite3.connect(str(db_p))
            anoms = dt.find_citation_anchor_anomalies(
                seg,
                citations,
                tok_spans,
                [0.0] * len(tok_spans),
                {"ישלם": 40, "חוצונים": 0},
                {},
                sqlite_cur=con.cursor(),
            )
            con.close()
            reasons = {(a["original_he"], a["neighbor"], a["reason"]) for a in anoms}
            # Universal book matcher catches סנהדרים -> סנהדרין
            self.assertIn(("סנהדרים", "סנהדרין", "biblio_ref_mismatch"), reasons)
            # Gematria OCR mismatch catches כ"ז (27) vs כ"ו (26) (ו/ז OCR swap)
            self.assertIn(('כ"ז', "כ״ו", "gematria_ref_mismatch"), reasons)
            # SQLite lookup provides ישלים, ktiv-chaser filter suppresses ישלם (len 4 vs 5, BEREL=0.0)
            self.assertFalse(any(a["original_he"] == "ישלם" for a in anoms))
            # Equal-length vav/yod substitution חוצונים -> חיצונים is NEVER suppressed
            self.assertIn(("חוצונים", "חיצונים", "quote_edit1_in_excerpt"), reasons)

    def test_strategy_e_dittography_and_stray_chars(self) -> None:
        raw = "ונעשה מלכות מלכות בית חשמונאי יום יום קימעא קימעא כבוד, כבוד שלו.ם אבxג וְטָעַם"
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in __import__("re").finditer(r"\S+", raw)]
        anoms = dt.find_dittography_and_stray_anomalies({"seg_index": 1, "source_raw": raw}, tok_spans)
        by_orig = {a["original_he"]: a for a in anoms}
        self.assertIn("מלכות מלכות", by_orig)
        self.assertEqual(by_orig["מלכות מלכות"]["neighbor"], "מלכות")
        self.assertIn("שלו.ם", by_orig)
        self.assertIn("אבxג", by_orig)
        # Valid reduplications, punct-separated repeats, and clean single Piotrków nikud must NOT fire
        self.assertNotIn("יום יום", by_orig)
        self.assertNotIn("קימעא קימעא", by_orig)
        self.assertNotIn("כבוד, כבוד", by_orig)
        self.assertNotIn("וְטָעַם", by_orig)

    def test_strategy_g_mocked_mlm_logodds_and_strategy_h_collocations_and_strategy_i_homographs(self) -> None:
        # Strategy G (mocked MLM log-odds)
        vocab = {"[PAD]": 0, "[MASK]": 1, "חוצונים": 2, "חיצונים": 3, "הוא": 4, "משכן": 5}

        class _FakeMlmTorch:
            @staticmethod
            @contextmanager
            def no_grad():
                yield

            @staticmethod
            def log_softmax(logits, dim=-1):
                class _Row:
                    def __getitem__(self, item):
                        # item = (0, mask_pos) -> return dict-like list
                        pos = item[1]
                        vec = logits[0][pos]
                        m = max(vec)
                        exps = [math.exp(x - m) for x in vec]
                        z = sum(exps)
                        lp = [math.log(e / z) for e in exps]

                        class _LP:
                            def tolist(self):
                                return lp

                        return _LP()

                return _Row()

        class _FakeMlmTok:
            mask_token = "[MASK]"
            mask_token_id = 1
            unk_token_id = 999

            def convert_tokens_to_ids(self, t):
                return vocab.get(t, 999)

            def __call__(self, text, **_kw):
                ids = [vocab.get(w, 0) for w in text.split()]
                return {"input_ids": [ids]}

        class _FakeMlmModel:
            def __call__(self, input_ids: list[list[int]] | None = None, **_kw):
                assert input_ids is not None
                # Force logit(חיצונים)=6.0 vs logit(חוצונים)=0.0 at [MASK] -> log_odds = 6.0 >= 3.5
                seq = []
                for tid in input_ids[0]:
                    row = [0.0] * 6
                    if tid == 1:
                        row[3] = 6.0
                        row[2] = 0.0
                    seq.append(row)
                return SimpleNamespace(logits=[seq])

        with mock.patch.dict(sys.modules, {"torch": _FakeMlmTorch}):
            mlm_hits = dt.score_mlm_logodds_for_segment(
                ["הוא", "משכן", "חוצונים"],
                {"חיצונים": 200},
                {},
                _FakeMlmTok(),
                _FakeMlmModel(),
            )
        self.assertEqual(len(mlm_hits), 1)
        self.assertEqual(mlm_hits[0]["original_he"], "חוצונים")
        self.assertEqual(mlm_hits[0]["neighbor"], "חיצונים")
        self.assertGreaterEqual(mlm_hits[0]["log_odds"], 3.5)

        # Strategy H (68-vol SM bigram collocation OCR sieve)
        raw_h = "משכן חוצונים וכחות של הוא"
        sp_h = [(m.start(), m.end(), m.group(0)) for m in __import__("re").finditer(r"\S+", raw_h)]
        col_hits = dt.find_collocation_ocr_anomalies(
            raw_h,
            sp_h,
            sm_counts={"חוצונים": 1, "חיצונים": 200, "וכחות": 50},
            classical_counts={},
            sm_bigrams={"משכן חיצונים": 8, "משכן חוצונים": 0},
        )
        self.assertEqual(len(col_hits), 1)
        self.assertEqual((col_hits[0]["original_he"], col_hits[0]["neighbor"]), ("חוצונים", "חיצונים"))

        # Strategy I (dedicated Rabbinic nikud homograph rules)
        raw_i = "מכון משכן שמן נר השפעת שפע שהוא אתה ריחם ה' ערב שבת המכון"
        nk_i = "מְכַוֵּן מִשְׁכַּן שֶׁמִּן נֵר הִשְׁפַּעְתָּ שֶׁפַע שֶׁהוּא אַתָּה רֵיחָם ה' עָרֵב שַׁבָּת הַמָּכוֹן"
        sp_i = [(m.start(), m.end(), m.group(0)) for m in __import__("re").finditer(r"\S+", raw_i)]
        nk_tokens: list[str] = [str(w) for w in nk_i.split()]
        nk_hits = dt.find_nikud_homograph_anomalies(
            {"seg_index": 1, "source_raw": raw_i},
            sp_i,
            nk_tokens,
        )
        got_fixes = {h["original_he"]: h["suggested_nikud"] for h in nk_hits}
        self.assertEqual(got_fixes.get("מכון"), "מָכוֹן")
        self.assertEqual(got_fixes.get("שמן"), "שֶׁמֶן")
        self.assertEqual(got_fixes.get("השפעת"), "הַשְׁפָּעַת")
        self.assertEqual(got_fixes.get("אתה"), "אִתָּהּ")
        self.assertEqual(got_fixes.get("ריחם"), "רִיחֵם")
        self.assertEqual(got_fixes.get("ערב"), "עֶרֶב")


if __name__ == "__main__":
    unittest.main()
