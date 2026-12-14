#!/usr/bin/env python3
"""Bridge runner executing standalone inline self-tests via `unittest`.

Runs child scripts without `-O` so inline `assert`-based self-tests remain active even when the
outer `unittest` process runs with `python -O`.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class TestStandaloneSelfTests(unittest.TestCase):
    def test_script_selftests_pass(self) -> None:
        cases = [
            ["scripts/hebrew_ref_resolver.py"],
            ["scripts/nikud_aligner.py"],
            ["scripts/gloss_filter.py"],
            ["scripts/rashei_tevos_resolver.py"],
            ["scripts/collect_blind_verdicts.py", "--self-test"],
            ["scripts/citation_highlighter.py", "--self-test"],
            ["scripts/optimize_sqlite.py", "--self-test"],
            ["scripts/sefaria_nlp.py", "--self-test"],
        ]
        for args in cases:
            with self.subTest(script=args[0]):
                res = subprocess.run(
                    [sys.executable, *args],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    res.returncode,
                    0,
                    msg=f"{' '.join(args)} failed (exit {res.returncode}):\n{res.stdout}\n{res.stderr}",
                )


if __name__ == "__main__":
    unittest.main()
