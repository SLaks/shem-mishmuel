#!/usr/bin/env python3
"""Unit tests for scripts/run_affected_checks.py change-aware check selection."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_affected_checks as rac


class TestRunAffectedChecks(unittest.TestCase):
    def test_data_only_skips_ts_unit_and_python_suites(self) -> None:
        plan = rac.build_check_plan(
            [
                "data/maamarim/vayeshev/vayeshev-5671-01.json",
                "data/indexes/graph.json",
                "local_db/pipeline_learning.json",
            ]
        )
        self.assertEqual(plan.categories, ("data",))
        argvs = [c.argv for c in plan.checks]
        self.assertEqual(argvs, [("uv", "run", "python", "scripts/validate_data.py")])
        self.assertTrue(any("skipped `npm run test:unit`" in n for n in plan.notes))

    def test_schema_change_triggers_validate_typecheck_and_contract(self) -> None:
        plan = rac.build_check_plan(["schema/maamar.schema.json"])
        self.assertIn("schema", plan.categories)
        self.assertIn("contract", plan.categories)
        argvs = [c.argv for c in plan.checks]
        self.assertIn(("uv", "run", "python", "scripts/validate_data.py"), argvs)
        self.assertIn(("npm", "run", "typecheck"), argvs)
        self.assertIn(("npm", "run", "test:contract"), argvs)
        self.assertNotIn(("npm", "run", "check"), argvs)

    def test_web_parser_change_triggers_check_build_contract_and_e2e(self) -> None:
        plan = rac.build_check_plan(["web/src/lib/graphQuery.ts"], npx_exe="/custom/npx")
        self.assertIn("web", plan.categories)
        self.assertIn("contract", plan.categories)
        self.assertIn("ui_e2e", plan.categories)
        argvs = [c.argv for c in plan.checks]
        self.assertIn(("npm", "run", "check"), argvs)
        self.assertIn(("npm", "run", "build"), argvs)
        self.assertIn(("npm", "run", "test:contract"), argvs)
        self.assertIn(("/custom/npx", "playwright", "test"), argvs)

    def test_ts_unit_test_only_skips_build_and_contract(self) -> None:
        plan = rac.build_check_plan(["tests/js/graph-query.test.ts"])
        self.assertEqual(plan.categories, ("web",))
        argvs = [c.argv for c in plan.checks]
        self.assertEqual(argvs, [("npm", "run", "check")])

    def test_ts_script_triggers_web_check_without_python_suite(self) -> None:
        plan = rac.build_check_plan(["scripts/check-no-js.ts"])
        self.assertEqual(plan.categories, ("web",))
        self.assertEqual([c.argv for c in plan.checks], [("npm", "run", "check")])

    def test_stray_javascript_file_escalates_to_web_check_no_js(self) -> None:
        for bad_js in ("web/new-helper.js", "tests/ui/new.spec.js", "tools/helper.mjs", "old.cjs", "Comp.jsx"):
            plan = rac.build_check_plan([bad_js])
            self.assertIn("web", plan.categories, msg=bad_js)
            self.assertIn(("npm", "run", "check"), [c.argv for c in plan.checks], msg=bad_js)

    def test_agents_dot_dir_is_preserved_and_classified(self) -> None:
        skill_plan = rac.build_check_plan([".agents/skills/shem-mishmuel-web-dev/SKILL.md"])
        self.assertEqual(skill_plan.categories, ("docs",))
        self.assertEqual([c.argv for c in skill_plan.checks], [("uv", "run", "python", "scripts/verify_docs.py")])

        script_plan = rac.build_check_plan(["./.agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py"])
        self.assertIn("python", script_plan.categories)
        self.assertIn("docs", script_plan.categories)
        self.assertIn(("uv", "run", "ruff", "check"), [c.argv for c in script_plan.checks])
        self.assertIn(("uv", "run", "python", "scripts/verify_docs.py"), [c.argv for c in script_plan.checks])

    def test_author_spec_is_docs_not_data(self) -> None:
        plan = rac.build_check_plan(["local_db/AUTHOR_SPEC.md"])
        self.assertEqual(plan.categories, ("docs",))
        self.assertEqual([c.argv for c in plan.checks], [("uv", "run", "python", "scripts/verify_docs.py")])

    def test_ui_spec_and_helper_use_resolved_npx(self) -> None:
        spec_plan = rac.build_check_plan(["tests/ui/toc.spec.ts"], npx_exe="/custom/npx")
        self.assertEqual(spec_plan.categories, ("ui_e2e",))
        self.assertEqual(
            [c.argv for c in spec_plan.checks], [("/custom/npx", "playwright", "test", "tests/ui/toc.spec.ts")]
        )

        helper_plan = rac.build_check_plan(["tests/ui/fixtures.ts"], npx_exe="/custom/npx")
        self.assertEqual(helper_plan.categories, ("ui_e2e",))
        self.assertEqual([c.argv for c in helper_plan.checks], [("/custom/npx", "playwright", "test")])

        cfg_plan = rac.build_check_plan(["playwright.config.ts"], npx_exe="/custom/npx")
        self.assertEqual(cfg_plan.categories, ("web", "ui_e2e"))
        self.assertIn(("npm", "run", "check"), [c.argv for c in cfg_plan.checks])
        self.assertIn(("/custom/npx", "playwright", "test"), [c.argv for c in cfg_plan.checks])

    def test_mixed_data_and_python_omits_data_only_note(self) -> None:
        plan = rac.build_check_plan(["data/maamarim/vayeshev/vayeshev-5671-01.json", "scripts/validate_data.py"])
        self.assertIn("data", plan.categories)
        self.assertIn("python", plan.categories)
        self.assertFalse(any("Data-only change" in n for n in plan.notes))

    def test_python_and_docs_select_matching_checks(self) -> None:
        plan = rac.build_check_plan(["scripts/validate_data.py", "docs/engineering-fixes/INDEX.md"])
        self.assertIn("python", plan.categories)
        self.assertIn("docs", plan.categories)
        argvs = [c.argv for c in plan.checks]
        self.assertIn(("uv", "run", "ruff", "check"), argvs)
        self.assertIn(("uv", "run", "ty", "check", "--python-platform", "linux"), argvs)
        self.assertIn(("uv", "run", "ty", "check", "--python-platform", "win32"), argvs)
        self.assertIn(("uv", "run", "pytest", "-n", "auto"), argvs)
        self.assertIn(
            ("uv", "run", "python", "-O", "-m", "unittest", "discover", "-s", "tests/python", "-t", "tests"), argvs
        )
        self.assertIn(("uv", "run", "python", "scripts/verify_docs.py"), argvs)
        self.assertNotIn(("npm", "run", "check"), argvs)

    def test_dry_run_does_not_spawn_subprocesses(self) -> None:
        buf = io.StringIO()
        with mock.patch.object(rac.subprocess, "run") as mock_run, redirect_stdout(buf):
            rc = rac.main(["--dry-run", "--files", "data/maamarim/chanukah/chanukah-5671-01.json"])
        self.assertEqual(rc, 0)
        mock_run.assert_not_called()
        out = buf.getvalue()
        self.assertIn("validate_data.py", out)
        self.assertIn("skipped `npm run test:unit`", out)

    def test_nonzero_exit_short_circuits(self) -> None:
        buf = io.StringIO()
        completed = mock.Mock(returncode=2)
        with (
            mock.patch.object(rac.subprocess, "run", return_value=completed) as mock_run,
            redirect_stdout(buf),
        ):
            rc = rac.main(["--files", "scripts/validate_data.py"])
        self.assertEqual(rc, 2)
        self.assertEqual(mock_run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
