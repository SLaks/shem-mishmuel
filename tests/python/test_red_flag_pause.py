#!/usr/bin/env python3
"""Offline tests for Stop-the-Line red-flag clustering, CircuitBreaker, mid-wave pause, and stage gates."""

from __future__ import annotations

import ast
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ingest_range as ir
import verify_stage_outputs as vso
from smlib.logging_utils import SkipCounter
from smlib.red_flags import (
    EXIT_RED_FLAG_PAUSE,
    CircuitBreaker,
    clear_red_flag_pause_report,
    evaluate_stage_red_flags,
    format_red_flag_banner,
    normalize_error_signature,
    write_red_flag_pause_report,
)


def _drive_coro(coro: Any) -> None:
    try:
        while True:
            coro.send(None)
    except StopIteration:
        return


class TestRedFlagsCore(unittest.TestCase):
    def test_normalize_error_signature_clusters_distinct_ids_and_counts(self) -> None:
        m1 = "vayigash-5678-02:seg2@16 invalid 'לקב\"ה' in batch_01.json: got 0/12 words (line 42, 0x1a2b3c4d)"
        m2 = "chanukah-5671-04:seg9@88 invalid 'ממה\"ש' in batch_09.json: got 1/35 words (line 99, 0x99887766)"
        s1 = normalize_error_signature(m1)
        s2 = normalize_error_signature(m2)
        self.assertEqual(s1, s2)
        self.assertIn("<MAAMAR_ID>", s1)
        self.assertIn("<BATCH>", s1)
        self.assertIn("'<str>'", s1)
        self.assertIn("<N>", s1)

        b1 = normalize_error_signature("pb-0001 and tb-0002 and srb-0003 and typo-0004 and rt_0005")
        b2 = normalize_error_signature("pb-0099 and tb-0088 and srb-0077 and typo-0066 and rt_0055")
        self.assertEqual(b1, b2)

        h1 = normalize_error_signature("lech-lecha-5671-01:seg2 failed")
        h2 = normalize_error_signature("acharei-mos-5672-03:seg7 failed")
        self.assertEqual(h1, h2)
        self.assertEqual(h1, "<MAAMAR_ID> failed")

    def test_evaluate_stage_red_flags_thresholds(self) -> None:
        # 1-2 isolated errors do NOT trigger pause
        isolated = evaluate_stage_red_flags(
            "author",
            errors=[
                {"issue_type": "blank_or_invalid_authored_field", "target_id": "m-1", "detail": "missing_seg_2"},
                {"issue_type": "blank_or_invalid_authored_field", "target_id": "m-2", "detail": "missing_seg_5"},
            ],
            total_items=20,
        )
        self.assertFalse(isolated.triggered)

        # >= 3 similar errors trigger similar_error_cluster
        clustered = evaluate_stage_red_flags(
            "author",
            errors=[
                {"issue_type": "blank_or_invalid_authored_field", "target_id": "m-1", "detail": "missing_seg_2"},
                {"issue_type": "blank_or_invalid_authored_field", "target_id": "m-2", "detail": "missing_seg_4"},
                {"issue_type": "blank_or_invalid_authored_field", "target_id": "m-3", "detail": "missing_seg_7"},
            ],
            total_items=30,
        )
        self.assertTrue(clustered.triggered)
        kinds = {f["kind"] for f in clustered.flags}
        self.assertIn("similar_error_cluster", kinds)

        # High failure rate (>= 20% with >= 3 errors even with varied signatures)
        high_fail = evaluate_stage_red_flags(
            "author",
            errors=["alpha error", "beta error", "gamma error"],
            total_items=5,
        )
        self.assertTrue(high_fail.triggered)
        self.assertIn("high_failure_rate", {f["kind"] for f in high_fail.flags})

        # High rejection rate & zero accepts on blind stage
        blind_rej = evaluate_stage_red_flags(
            "blind",
            accepted_count=0,
            rejected_count=10,
            canary_false_accepts=0,
            canary_total=2,
        )
        self.assertTrue(blind_rej.triggered)
        rej_kinds = {f["kind"] for f in blind_rej.flags}
        self.assertIn("high_rejection_rate", rej_kinds)
        self.assertIn("zero_accepted_items", rej_kinds)

        # Non-zero Canary decoy false accept
        canary_bad = evaluate_stage_red_flags(
            "blind",
            accepted_count=40,
            rejected_count=5,
            canary_false_accepts=1,
            canary_total=50,
        )
        self.assertTrue(canary_bad.triggered)
        self.assertIn("canary_false_accepts", {f["kind"] for f in canary_bad.flags})

        # SkipCounter cluster + ProgressWatchdog timeouts/slow items
        sk = SkipCounter("test_skips")
        for idx in range(3):
            sk.add("nakdan_http_error", example=f"seg-{idx}")
        wd_report = evaluate_stage_red_flags(
            "ingest",
            skip_summary=sk.summary(),
            watchdog_summary={
                "timed_out_items": [("a", 12.1), ("b", 12.3)],
                "slow_items": [("s1", 5.0), ("s2", 5.1), ("s3", 5.2), ("s4", 5.3), ("s5", 5.4)],
            },
        )
        wd_kinds = {f["kind"] for f in wd_report.flags}
        self.assertEqual(wd_kinds, {"skip_cluster", "watchdog_timeouts", "watchdog_slow_items"})

    def test_circuit_breaker_success_reset_and_cluster_trip(self) -> None:
        cb = CircuitBreaker()
        cb.record_error("net_err", item_id="i1", detail="HTTP 503 for seg 1")
        cb.record_error("net_err", item_id="i2", detail="HTTP 503 for seg 2")
        self.assertFalse(cb.triggered)
        cb.record_success()
        # Consecutive count reset, but 3rd similar error still trips similar_error_circuit_breaker
        flag = cb.record_error("net_err", item_id="i3", detail="HTTP 503 for seg 3")
        self.assertTrue(cb.triggered)
        assert flag is not None
        self.assertEqual(flag["kind"], "similar_error_circuit_breaker")

        cb_consec = CircuitBreaker()
        cb_consec.record_error("err_a", item_id="x1", detail="alpha")
        cb_consec.record_error("err_b", item_id="x2", detail="beta")
        flag2 = cb_consec.record_error("err_c", item_id="x3", detail="gamma")
        self.assertTrue(cb_consec.triggered)
        assert flag2 is not None
        self.assertEqual(flag2["kind"], "consecutive_errors_circuit_breaker")
        rep = cb_consec.to_report("ingest_range", total_items=10)
        self.assertTrue(rep.triggered)
        self.assertIn("PAUSE", format_red_flag_banner(rep))

    def test_write_and_clear_pause_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            run_dir = tdir / "run_1"
            issues_p = tdir / "issues.jsonl"
            rep = evaluate_stage_red_flags("author", errors=["err 1", "err 2", "err 3"])
            out_p = write_red_flag_pause_report(rep, run_dir=run_dir, log_path=issues_p, log_issue=True)
            self.assertIsNotNone(out_p)
            assert out_p is not None
            self.assertTrue(out_p.exists())
            loaded = json.loads(out_p.read_text(encoding="utf-8"))
            self.assertTrue(loaded["triggered"])
            self.assertEqual(loaded["stage"], "author")
            self.assertTrue(issues_p.exists())
            issue_row = json.loads(issues_p.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(issue_row["severity"], "red_flag_pause")

            clear_red_flag_pause_report(run_dir)
            self.assertFalse(out_p.exists())


class TestRunBatchWavePause(unittest.TestCase):
    def _load_wave_ns(self) -> dict[str, Any]:
        script_path = PIPELINE_SCRIPTS_DIR / "run_batch_wave.py"
        src = script_path.read_text(encoding="utf-8")
        body = src.rsplit("\nawait _execute_wave()", 1)[0]
        ns: dict[str, Any] = {}
        exec(compile(body, str(script_path), "exec"), ns)
        return ns

    def test_mid_wave_pause_halts_remaining_chunks_on_chunk_failures(self) -> None:
        ns = self._load_wave_ns()
        called_batches: list[str] = []

        async def _fake_agent(prompt: str = "", **_kwargs: Any) -> dict[str, Any]:
            called_batches.append(prompt)
            if "batch_01.json" in prompt or "batch_02.json" in prompt:
                raise RuntimeError("Dicta API 503")
            return {"out_file": "ok.json", "items": 1, "status": "ok"}

        async def _fake_parallel(items: list[Any], fn: Any) -> list[Any]:
            return [await fn(x) for x in items]

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            run_dir = tdir / "run"
            bdir = run_dir / "batches"
            odir = run_dir / "out"
            bdir.mkdir(parents=True)
            for i in range(1, 5):
                (bdir / f"batch_{i:02d}.json").write_text("[]", encoding="utf-8")

            ns["agent"] = _fake_agent
            ns["parallel"] = _fake_parallel
            ns["pipeline"] = lambda chunks, fn: None
            ns["phase"] = lambda _name: None
            ns["log"] = lambda *_a: None
            ns["args"] = {
                "stage": "option_c",
                "run_dir": str(run_dir),
                "batches_dir": str(bdir),
                "out_dir": str(odir),
                "batch_glob": "batch_*.json",
                "out_prefix": "authored",
                "validate_kind": "option_c",
                "prompt_template": "Read {IN_FILE} -> {OUT_FILE}",
                "chunk_size": 2,
                "fail_pause_threshold": 2,
                "worker_timeout_s": 0,
            }

            buf = io.StringIO()
            with redirect_stdout(buf):
                _drive_coro(ns["_execute_wave"]())
            payload = json.loads(buf.getvalue().strip())
            self.assertTrue(payload["paused_for_red_flags"])
            self.assertEqual(payload["completed_chunks"], 1)
            self.assertEqual(payload["total_chunks"], 2)
            self.assertEqual(len(called_batches), 2)
            self.assertEqual(len(payload["remaining_batches"]), 2)
            self.assertTrue((run_dir / "red_flag_pause.json").exists())

    def test_mid_wave_pause_on_worker_reported_red_flag(self) -> None:
        ns = self._load_wave_ns()
        called = 0

        async def _fake_agent(prompt: str = "", **_kwargs: Any) -> dict[str, Any]:
            nonlocal called
            called += 1
            if "batch_01.json" in prompt:
                return {"out_file": "authored_01.json", "items": 0, "status": "red_flag", "error": "Broken schema"}
            (odir / "authored_02.json").write_text('[{"ok": 1}]', encoding="utf-8")
            return {"out_file": "authored_02.json", "items": 1, "status": "ok"}

        async def _fake_parallel(items: list[Any], fn: Any) -> list[Any]:
            return [await fn(x) for x in items]

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            run_dir = tdir / "run"
            bdir = run_dir / "batches"
            odir = run_dir / "out"
            bdir.mkdir(parents=True)
            odir.mkdir(parents=True)
            for i in range(1, 5):
                (bdir / f"batch_{i:02d}.json").write_text("[]", encoding="utf-8")

            ns["agent"] = _fake_agent
            ns["parallel"] = _fake_parallel
            ns["pipeline"] = lambda chunks, fn: None
            ns["phase"] = lambda _name: None
            ns["log"] = lambda *_a: None
            ns["args"] = {
                "stage": "option_c",
                "run_dir": str(run_dir),
                "batches_dir": str(bdir),
                "out_dir": str(odir),
                "batch_glob": "batch_*.json",
                "out_prefix": "authored",
                "validate_kind": "option_c",
                "prompt_template": "Read {IN_FILE} -> {OUT_FILE}",
                "chunk_size": 2,
                "worker_timeout_s": 0,
            }

            buf = io.StringIO()
            with redirect_stdout(buf):
                _drive_coro(ns["_execute_wave"]())
            payload = json.loads(buf.getvalue().strip())
            self.assertTrue(payload["paused_for_red_flags"])
            self.assertEqual(called, 2)
            self.assertEqual(payload["red_flags"][0]["kind"], "worker_reported_red_flag")


class TestIngestAndStageGateRedFlags(unittest.TestCase):
    def test_ingest_range_circuit_breaker_stops_early_and_exits_4(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            run_dir = tdir / "run_ingest"
            run_dir.mkdir()
            raw_dir = tdir / "raw"
            nak_dir = raw_dir / "nakdan"
            cocite_dir = raw_dir / "cocitations"
            corpus_dir = raw_dir / "corpus"
            for d in (raw_dir, nak_dir, cocite_dir, corpus_dir):
                d.mkdir(parents=True)

            (raw_dir / "shem_mishmuel_vayeshev_text.json").write_text(
                json.dumps({"he": [["שלום עליכם", "דבר אחר", "שלישי", "רביעי", "חמישי"]]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (raw_dir / "shem_mishmuel_vayeshev_links.json").write_text("[]", encoding="utf-8")
            plan_p = run_dir / "range_plan.json"
            plan_p.write_text(
                json.dumps(
                    {
                        "targets": [
                            {
                                "section_id": "Vayeshev",
                                "sefaria_book_ref": "Shem MiShmuel, Vayeshev",
                                "sefaria_node": "Vayeshev",
                                "chapter_start": 1,
                                "chapter_end": 1,
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            voc_calls = 0

            def _failing_voc(seg_raw: str, retries: int = 3) -> tuple[str, bool]:
                nonlocal voc_calls
                voc_calls += 1
                return (seg_raw, False)

            sk_fresh = SkipCounter("ingest_range_test")
            issues_p = tdir / "issues.jsonl"
            with (
                mock.patch.object(ir, "RAW_DIR", raw_dir),
                mock.patch.object(ir, "NAKDAN_DIR", nak_dir),
                mock.patch.object(ir, "COCITE_DIR", cocite_dir),
                mock.patch.object(ir, "CORPUS_DIR", corpus_dir),
                mock.patch.object(ir, "SKIPS", sk_fresh),
                mock.patch.object(ir, "vocalize_segment", side_effect=_failing_voc),
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(issues_p)}),
                mock.patch.object(sys, "argv", ["ingest_range.py", "--plan", str(plan_p)]),
                redirect_stdout(io.StringIO()),
            ):
                rc = ir.main()

            self.assertEqual(rc, EXIT_RED_FLAG_PAUSE)
            self.assertEqual(voc_calls, 3)
            self.assertFalse((nak_dir / "nakdan_vayeshev_001.json").exists())
            self.assertTrue((run_dir / "red_flag_pause.json").exists())

    def test_ingest_range_fetches_multichapter_links_per_chapter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            raw_dir = tdir / "raw"
            nak_dir = raw_dir / "nakdan"
            cocite_dir = raw_dir / "cocitations"
            corpus_dir = raw_dir / "corpus"
            for d in (raw_dir, nak_dir, cocite_dir, corpus_dir):
                d.mkdir(parents=True)

            (raw_dir / "shem_mishmuel_shemot_text.json").write_text(
                json.dumps({"he": [["פרק א"], ["פרק ב"]]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (nak_dir / "nakdan_shemot_001.json").write_text(
                json.dumps({"all_vocalized": True, "pointed": ["פֶּרֶק א"]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (nak_dir / "nakdan_shemot_002.json").write_text(
                json.dumps({"all_vocalized": True, "pointed": ["פֶּרֶק ב"]}, ensure_ascii=False),
                encoding="utf-8",
            )

            seen_urls: list[str] = []

            def _fake_get(url: str, **kwargs: object) -> object:
                seen_urls.append(url)
                if "Shemot%201" in url:
                    return ir.smnet.HttpResult(
                        status=200,
                        data=[{"anchorRef": "Shem MiShmuel, Shemot 1:1", "ref": "Genesis 1:1", "category": "Other"}],
                        transient=False,
                    )
                if "Shemot%202" in url:
                    return ir.smnet.HttpResult(
                        status=200,
                        data=[{"anchorRef": "Shem MiShmuel, Shemot 2:1", "ref": "Exodus 1:1", "category": "Other"}],
                        transient=False,
                    )
                return ir.smnet.HttpResult(
                    status=400,
                    data={"error": "with_text=1 supports refs within one section"},
                    transient=False,
                )

            with (
                mock.patch.object(ir, "RAW_DIR", raw_dir),
                mock.patch.object(ir, "NAKDAN_DIR", nak_dir),
                mock.patch.object(ir, "COCITE_DIR", cocite_dir),
                mock.patch.object(ir, "CORPUS_DIR", corpus_dir),
                mock.patch.object(ir.smnet, "http_get_json", side_effect=_fake_get),
            ):
                stats = ir.ingest_node(
                    {
                        "section_id": "shemot",
                        "sefaria_book_ref": "Shem MiShmuel, Shemot",
                        "sefaria_node": "Shemot",
                        "chapter_start": 1,
                        "chapter_end": 2,
                    }
                )

            self.assertEqual(len(seen_urls), 2)
            self.assertIn("Shemot%201?with_text=1", seen_urls[0])
            self.assertIn("Shemot%202?with_text=1", seen_urls[1])
            cached = json.loads((raw_dir / "shem_mishmuel_shemot_links.json").read_text(encoding="utf-8"))
            self.assertEqual(len(cached), 2)
            self.assertEqual(stats["link_sets_fetched"], 2)

    def test_verify_stage_outputs_isolated_vs_systemic_and_high_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            run_dir = tdir / "run_vso"
            run_dir.mkdir()
            issues_p = tdir / "issues.jsonl"

            # 1) Author stage: 1 isolated failure -> exit 2; 3 similar failures -> exit 4
            (run_dir / "authored").mkdir()
            (run_dir / "author_batches").mkdir()
            pkts = [
                {
                    "maamar_id": f"vayeshev-5671-0{i}",
                    "author_mode": "full",
                    "year": {"hebrew": 'תרע"א'},
                    "occasion": {"label_he": "וישב"},
                    "segments": [{"seg_index": 1, "source_raw": "קטע ראשון של המאמר", "is_year_header": False}],
                    "candidate_citations": [],
                    "candidate_parallels": [],
                }
                for i in range(1, 11)
            ]
            (run_dir / "deterministic_packets.json").write_text(json.dumps(pkts, ensure_ascii=False), encoding="utf-8")

            valid_auth = [
                {
                    "id": f"vayeshev-5671-0{i}",
                    "hdr": "כותרת ארוכה ותקינה למאמר",
                    "mavo": {
                        "sum": "סיכום מלא וארוך למאמר העוסק בעניין פרשת וישב ובירור המידות",
                        "yesod": {"st": "יסוד עיקרי של המאמר בעבודת השם ובבירור ניצוצות הקדושה"},
                        "avodah": "עבודת האדם לברר את מדותיו",
                        "k": [],
                    },
                    "segs": [{"s": 1, "r": "opening_quote", "step": "פתיחת המאמר בענין הפרשה"}],
                    "tops": [{"term": "וישב"}],
                    "pars": [],
                }
                for i in range(1, 10)
            ]
            (run_dir / "authored" / "authored_01.json").write_text(
                json.dumps(valid_auth, ensure_ascii=False), encoding="utf-8"
            )
            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(issues_p)}),
                redirect_stdout(io.StringIO()),
            ):
                rc_one = vso.check_author_stage(run_dir)
            self.assertEqual(rc_one, 2)
            self.assertFalse((run_dir / "red_flag_pause.json").exists())

            # Now omit 3 maamarim -> 3 similar missing_authored_maamar errors -> exit 4
            (run_dir / "authored" / "authored_01.json").write_text(
                json.dumps(valid_auth[:7], ensure_ascii=False), encoding="utf-8"
            )
            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(issues_p)}),
                redirect_stdout(io.StringIO()),
            ):
                rc_three = vso.check_author_stage(run_dir)
            self.assertEqual(rc_three, EXIT_RED_FLAG_PAUSE)
            self.assertTrue((run_dir / "red_flag_pause.json").exists())

            # 2) Blind stage: 0/10 accepted -> exit 4; ack_red_flags=True -> exit 0
            (run_dir / "blind_batches").mkdir()
            (run_dir / "blind_verdicts").mkdir()
            items_b = [
                {"bid": f"b-{i:02d}", "cls": "cit", "anchor": "א", "sref": f"Genesis 1:{i}", "tgt_he": "ב"}
                for i in range(1, 11)
            ]
            (run_dir / "blind_batches" / "blind_01.json").write_text(
                json.dumps([{"sm_he": "קטע", "items": items_b}], ensure_ascii=False), encoding="utf-8"
            )
            internal_map = {
                f"b-{i:02d}": {
                    "object_id": f"cit-{i}",
                    "connection_class": "citation",
                    "is_canary": False,
                }
                for i in range(1, 11)
            }
            internal_map["b-11"] = {"object_id": "canary-1", "connection_class": "citation", "is_canary": True}
            (run_dir / "blind_internal_key.json").write_text(
                json.dumps({"internal_mapping": internal_map}, ensure_ascii=False), encoding="utf-8"
            )
            verdicts_b = [
                {
                    "bid": f"b-{i:02d}",
                    "src_claim": "טענה ארוכה ותקינה במקור",
                    "tgt_claim": "טענה ארוכה ותקינה ביעד",
                    "v": "rejected",
                }
                for i in range(1, 12)
            ]
            (run_dir / "blind_verdicts" / "verdicts_01.json").write_text(
                json.dumps(verdicts_b, ensure_ascii=False), encoding="utf-8"
            )
            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(issues_p)}),
                redirect_stdout(io.StringIO()),
            ):
                rc_blind = vso.check_blind_stage(run_dir)
            self.assertEqual(rc_blind, EXIT_RED_FLAG_PAUSE)

            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(issues_p)}),
                redirect_stdout(io.StringIO()),
            ):
                rc_ack = vso.check_blind_stage(run_dir, ack_red_flags=True)
            self.assertEqual(rc_ack, 0)

    def test_verify_stage_outputs_parses_ack_flag_without_assert(self) -> None:
        src = (PIPELINE_SCRIPTS_DIR / "verify_stage_outputs.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        self.assertFalse(any(isinstance(n, ast.Assert) for n in ast.walk(tree)))
        self.assertIn("--ack-red-flags", src)


if __name__ == "__main__":
    unittest.main()
