#!/usr/bin/env python3
"""Bridge runner executing standalone inline self-tests via `unittest`.

Forwards `-O` (`sys.flags.optimize`) so all inline `--self-test` entrypoints stay `-O`-safe
under `python -O -m unittest`.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class TestStandaloneSelfTests(unittest.TestCase):
    def test_script_selftests_pass(self) -> None:
        opt_flags = ["-O"] * sys.flags.optimize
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
                    [sys.executable, *opt_flags, *args],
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
