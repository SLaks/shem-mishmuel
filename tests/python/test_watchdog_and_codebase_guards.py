#!/usr/bin/env python3
"""Tests for smlib.watchdog hang detection, sibling pipeline fixes, and static codebase guards."""

from __future__ import annotations

import io
import json
import logging
import re
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import assemble_and_merge as aam  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import repair_rashei_tevos as rrt  # noqa: E402
from smlib.watchdog import ProgressWatchdog, WatchdogTimeoutError  # noqa: E402


class TestWatchdog(unittest.TestCase):
    def test_heartbeat_slow_warning_and_self_healing_deadline(self) -> None:
        log = logging.getLogger("test.watchdog")
        wd = ProgressWatchdog("unit_stage", total=2, heartbeat_s=60.0, warn_item_s=0.0, max_item_s=0.01, logger=log)
        buf = io.StringIO()
        with self.assertLogs(log, level="WARNING") as cm, redirect_stdout(buf):
            wd.start_item("item-1")
            time.sleep(0.025)
            self.assertTrue(wd.check_item_deadline("item-1"))
            self.assertTrue(wd.check_item_deadline("item-1"))  # warning emitted once per item
            wd.end_item("item-1", extra="ok=1")
            wd.start_item("item-2")
            wd.end_item("item-2")

        out = buf.getvalue()
        self.assertIn("[unit_stage] 1/2", out)
        self.assertIn("[unit_stage] 2/2", out)
        self.assertTrue(any("Self-healing deadline hit on item-1" in m for m in cm.output))
        summary = wd.summary()
        self.assertEqual(summary["completed"], 2)
        self.assertEqual(len(summary["timed_out_items"]), 1)

        with self.assertRaises(WatchdogTimeoutError):
            wd.start_item("item-3")
            time.sleep(0.025)
            wd.check_item_deadline("item-3", raise_on_exceed=True)

    def test_stage_deadline_raises_timeout(self) -> None:
        wd = ProgressWatchdog("stage_cap", max_stage_s=0.01)
        time.sleep(0.025)
        with self.assertRaises(WatchdogTimeoutError):
            wd.check_stage_deadline()


class TestSiblingPipelineFixes(unittest.TestCase):
    def test_validate_batch_rtbatch_accepts_wrapped_dict_input(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            in_p = tdir / "rtbatch_01.json"
            out_p = tdir / "rtauthored_01.json"
            in_p.write_text(
                json.dumps(
                    {
                        "batch_id": "rtbatch_01",
                        "count": 1,
                        "items": [
                            {
                                "item_id": "rt_0001",
                                "abbr": 'דר"ה',
                                "allowed_options": ["דראש השנה", "דרשות הרבים", "דרב הונא"],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            out_p.write_text(
                json.dumps([{"item_id": "rt_0001", "expanded_he": "דרב הונא"}], ensure_ascii=False),
                encoding="utf-8",
            )
            res = subprocess.run(
                [sys.executable, "scripts/validate_batch.py", "--kind", "rtbatch", "--in", str(in_p), "--out", str(out_p)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("1/1 items valid", res.stdout)

    def test_align_sub_segments_to_citations_prevents_crossing(self) -> None:
        raw = "אמר רבי יוחנן משום רבי שמעון בר יוחאי גדול השלום שניתן לישראל"
        quote = "גדול השלום שניתן"
        q_start = raw.index(quote)
        q_end = q_start + len(quote)
        # Split strictly inside the citation anchor
        mid_split = q_start + 5
        subs = [
            {"sub_index": 1, "raw_start": 0, "raw_end": mid_split, "step_he": "חלק א"},
            {"sub_index": 2, "raw_start": mid_split, "raw_end": len(raw), "step_he": "חלק ב"},
        ]
        cits = [{"source_anchor": {"char_start": q_start, "char_end": q_end, "exact_text": quote}}]
        aligned = aam._align_sub_segments_to_citations(raw, subs, cits)
        self.assertTrue(
            any(sb["raw_start"] <= q_start and q_end <= sb["raw_end"] for sb in aligned),
            msg=f"Citation still crosses sub_segments: {aligned}",
        )
        self.assertEqual(raw[aligned[0]["raw_end"] : aligned[1]["raw_start"]].strip(), "")

    def test_rashei_tevos_dareh_includes_rav_huna_and_incremental_reuse(self) -> None:
        _, opts, status = rtr.resolve_gershayim_token('מ"ט דר"ה קסבר', 4, 8, 'דר"ה')
        self.assertEqual(status, "polysemous")
        self.assertIn("דרב הונא", opts or [])

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            ov_p = tdir / "rt_overrides.json"
            b_dir = tdir / "batches"
            a_dir = tdir / "authored"
            shards_dir = tdir / "maamarim" / "miketz"
            shards_dir.mkdir(parents=True, exist_ok=True)
            a_dir.mkdir(parents=True, exist_ok=True)

            raw = 'הנה כמ"ש בספרים'
            pos = raw.index('כמ"ש')
            ov_key = f"miketz-5671-01:1:{pos}:כמ\"ש"
            ov_p.write_text(json.dumps({"overrides": {ov_key: "כמו שכתוב"}}, ensure_ascii=False), encoding="utf-8")
            (shards_dir / "miketz-5671-01.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "miketz-5671-01",
                        "segments": [{"seg_index": 1, "is_year_header": False, "source_raw": raw}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            fake_inv = {
                "shards": 1,
                "unknown_g2": [],
                "corrupt_hits": [],
                "poly_items": [
                    {
                        "item_id": "rt_0001",
                        "maamar_id": "miketz-5671-01",
                        "seg_index": 1,
                        "char_start": pos,
                        "char_end": pos + 4,
                        "abbr": 'כמ"ש',
                        "norm_abbr": 'כמ"ש',
                        "allowed_options": ["כמו שכתוב", "כמו שאמרו"],
                        "raw_context": raw,
                        "context_hint": "הקדמה",
                    }
                ],
            }
            with (
                mock.patch.object(rrt, "collect_corpus_inventory", return_value=fake_inv),
                mock.patch.object(rrt, "BATCHES_DIR", b_dir),
                mock.patch.object(rrt, "AUTHORED_DIR", a_dir),
                mock.patch.object(rrt, "SHARDS_DIR", shards_dir.parent),
                mock.patch.object(rrt, "DATA_DIR", tdir),
                mock.patch.object(rtr, "CONTEXTUAL_OVERRIDES_PATH", ov_p),
            ):
                self.assertEqual(rrt.run_prepare_batches(rebuild_all=False), 0)
                meta = json.loads((b_dir / "rtbatch_meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["count"], 0)
                self.assertEqual(rrt.run_apply(), 0)


class TestStaticCodebaseGuards(unittest.TestCase):
    def _active_py_files(self) -> list[Path]:
        files = list((ROOT / "scripts").glob("*.py")) + list((ROOT / "scripts" / "smlib").glob("*.py"))
        files.extend((ROOT / ".agents" / "skills").glob("*/scripts/*.py"))
        return sorted(p for p in files if "legacy" not in p.parts)

    def test_no_unsanitized_canary_run_dir_audit_ids(self) -> None:
        bad: list[str] = []
        pat = re.compile(r'aud-[^\n]*run_dir\.name')
        for p in self._active_py_files():
            txt = p.read_text(encoding="utf-8", errors="replace")
            for idx, line in enumerate(txt.splitlines(), 1):
                if pat.search(line):
                    bad.append(f"{p.relative_to(ROOT)}:{idx}: {line.strip()}")
        self.assertEqual(bad, [], msg=f"Unsanitized run_dir.name in audit_id: {bad}")

    def test_citation_fts_queries_guard_megablobs_and_self_rows(self) -> None:
        targets = [
            ROOT / "scripts" / "citation_zone_matcher.py",
            ROOT / "scripts" / "authority_cue_scanner.py",
            ROOT / "scripts" / "verify_and_resolve_extractions.py",
            ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts" / "assemble_and_merge.py",
        ]
        for p in targets:
            txt = p.read_text(encoding="utf-8", errors="replace")
            with self.subTest(file=str(p.relative_to(ROOT))):
                self.assertIn("word_count <= 2500", txt)
                self.assertTrue(
                    "category != 'shem_mishmuel'" in txt or "IN ('tanach','bavli','midrash_aggadah','zohar_kabbalah','rishonim')" in txt,
                    msg=f"{p.name} missing shem_mishmuel exclusion",
                )
                self.assertIn("Shem MiShmuel", txt)


if __name__ == "__main__":
    unittest.main()
