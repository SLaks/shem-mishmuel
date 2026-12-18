#!/usr/bin/env python3
"""Unit and P0 regression tests for core `smlib` fixes and previously untested CLI modules."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, cast
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import detect_typos as dt
import maamar_splitter as ms
import parallel_retriever as pr
import temporal_selfref_resolver as tsr
import validate_batch as vb
import validate_data as vd
from smlib import blind, io as smio, logging_utils as lu


class TestSkipCounterAndSqliteLifecycle(unittest.TestCase):
    def test_skip_counter_thread_safety_capping_and_flush(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "issues.jsonl"
            sc = lu.SkipCounter("concurrent_test", max_examples=3)

            def _worker(tid: int) -> None:
                for j in range(5):
                    sc.add("bad_row", example=f"w{tid}-{j}")

            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(4)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()

            summary = sc.summary()
            self.assertEqual(summary["total"], 20)
            self.assertEqual(summary["by_reason"], {"bad_row": 20})
            self.assertEqual(len(summary["examples"]["bad_row"]), 3)

            rec = sc.flush(stage="unit_test", log_path=log_file)
            self.assertIsNotNone(rec)
            self.assertTrue(log_file.exists())
            self.assertEqual(sc.total, 0)

    def test_open_sqlite_closes_on_exception_and_enforces_readonly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dbp = Path(tmp) / "sample.sqlite"
            with smio.open_sqlite(dbp) as con:
                con.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
                con.execute("INSERT INTO items VALUES (1, 'ok')")
                con.commit()

            with self.assertRaises(RuntimeError):
                with smio.open_sqlite(dbp) as con:
                    timeout_row = con.execute("PRAGMA busy_timeout").fetchone()
                    self.assertIsNotNone(timeout_row)
                    assert timeout_row is not None
                    self.assertGreaterEqual(timeout_row[0], 1000)
                    raise RuntimeError("boom")

            # Normal subsequent readonly open succeeds cleanly and rejects writes
            with smio.open_sqlite(dbp, readonly=True) as ro:
                rows = ro.execute("SELECT name FROM items").fetchall()
                self.assertEqual(rows, [("ok",)])
                with self.assertRaises(sqlite3.OperationalError):
                    ro.execute("INSERT INTO items VALUES (2, 'denied')")


class TestCanaryMinDecoysGate(unittest.TestCase):
    def test_min_decoys_blocks_zero_decoy_bypass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "issues.jsonl"
            # Explicit min_decoys=0 permits empty decoy pools; omitting min_decoys raises TypeError
            self.assertEqual(blind.enforce_canary_gate(0, 0, min_decoys=0, log_path=log_file), 0.0)
            fn = cast(Any, blind.enforce_canary_gate)
            with self.assertRaises(TypeError):
                fn(0, 0, log_path=log_file)

            # min_decoys > 0 fails loudly when total_decoys is 0
            with self.assertRaises(blind.GateError) as ctx:
                blind.enforce_canary_gate(0, 0, min_decoys=2, log_path=log_file)
            self.assertEqual(ctx.exception.code, "missing_canary_decoys")

            # Passing when decoys >= min_decoys and rate < max_rate
            rate = blind.enforce_canary_gate(10, 0, min_decoys=2, max_rate=0.05, log_path=log_file)
            self.assertEqual(rate, 0.0)


class TestPreviouslyUntestedCliModules(unittest.TestCase):
    def test_validate_data_excerpt_spans(self) -> None:
        errs = vd.ValidationErrorList()
        excerpt = "ויהי מקץ שנתים ימים"
        vd._validate_excerpt_spans([[0, 4], [5, 8]], excerpt, "ctx", "quote_spans", errs)
        self.assertEqual(errs.errors, [])

        bad_errs = vd.ValidationErrorList()
        vd._validate_excerpt_spans([[0, 6], [4, 10], [0, 999]], excerpt, "ctx", "quote_spans", bad_errs)
        self.assertGreaterEqual(len(bad_errs.errors), 2)

    def test_validate_batch_cli_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            in_p = tdir / "cbatch.json"
            out_p = tdir / "authored.json"
            in_p.write_text(json.dumps([{"id": "x1"}]), encoding="utf-8")
            out_p.write_text("{bad json", encoding="utf-8")

            with mock.patch.object(
                sys, "argv", ["validate_batch.py", "--kind", "blind", "--in", str(in_p), "--out", str(out_p)]
            ):
                rc = vb.main()
            self.assertEqual(rc, 1)

    def test_temporal_selfref_helpers_and_catalog(self) -> None:
        cues = tsr.extract_self_ref_cues("כבר בארנו בשבת העבר ובפ' וישב", "miketz")
        self.assertTrue(any(c.kind == "prev_parsha" for c in cues))
        self.assertEqual(tsr.extract_self_ref_cues("כדאיתא במדרש פ' וישב", "miketz"), [])
        self.assertIn("miketz", tsr.MOED_PREDECESSORS)

    def test_maamar_splitter_year_and_cli_help(self) -> None:
        yr, occ = ms.parse_year_and_occasion('שנת תרע"ה שבת חנוכה', ('תרע"א', 5671), "chanukah", "moed")
        self.assertEqual(yr, ('תרע"ה', 5675))
        self.assertIn("shabbos_chanukah", occ["tags"])

        res = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "maamar_splitter.py"), "--help"], capture_output=True, text=True
        )
        self.assertEqual(res.returncode, 0)
        self.assertIn("--run-dir", res.stdout)

    def test_detect_typos_and_parallel_retriever_helpers_and_cli_help(self) -> None:
        res_dt = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "detect_typos.py"), "--help"], capture_output=True, text=True
        )
        self.assertEqual(res_dt.returncode, 0)
        res_pr = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "parallel_retriever.py"), "--help"], capture_output=True, text=True
        )
        self.assertEqual(res_pr.returncode, 0)

        self.assertEqual(dt.trim_token_span('("מילה")', 0, 8)[2], "מילה")
        self.assertEqual(pr.normalize_source_provider("Sefaria"), "sefaria")
        self.assertEqual(pr.normalize_source_provider("Dicta"), "dicta_library")
        self.assertGreater(pr.DEFAULT_RETRIEVAL_CONFIG.max_blind_items_per_batch, 0)


if __name__ == "__main__":
    unittest.main()
