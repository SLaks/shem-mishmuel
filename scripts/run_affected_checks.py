#!/usr/bin/env python3
"""Select and run only the verification checks affected by changed files.

Prevents running the full TS unit suite on routine `data/` or `local_db/` fixes,
while automatically escalating to cross-language contract checks (`npm run test:contract`)
whenever `schema/` or pure TS corpus parsers change, and running `npm run check`
(`check:no-js` + strict 4-project `tsc` + `eslint` + unit tests) whenever any
web, TS config, or forbidden JavaScript file path appears.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.io import ensure_utf8_stdio

FORBIDDEN_JS_EXTENSIONS = (".js", ".mjs", ".cjs", ".jsx")


@dataclass(frozen=True)
class CheckCommand:
    label: str
    argv: tuple[str, ...]
    category: str


@dataclass(frozen=True)
class ChangePlan:
    categories: tuple[str, ...]
    checks: tuple[CheckCommand, ...]
    notes: tuple[str, ...]


def _normalize_rel(path: str) -> str:
    rel = path.strip().replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    return rel.lstrip("/")


def _resolve_node_exe(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        fnm_root = Path(appdata) / "fnm" / "node-versions"
        if fnm_root.is_dir():
            ext = ".cmd" if os.name == "nt" else ""
            candidates = sorted(fnm_root.glob(f"*/installation/{name}{ext}"), reverse=True)
            if candidates:
                return str(candidates[0])
    return name


def _is_data_file(rel: str) -> bool:
    return rel.startswith("data/") or (rel.startswith("local_db/") and rel.endswith((".json", ".jsonl")))


def _is_forbidden_js_file(rel: str) -> bool:
    return not _is_data_file(rel) and rel.lower().endswith(FORBIDDEN_JS_EXTENSIONS)


def _is_python_file(rel: str) -> bool:
    return (
        rel.startswith(("scripts/", "tests/python/"))
        or (rel.startswith(".agents/skills/") and "/scripts/" in rel and rel.endswith(".py"))
        or rel in ("pyproject.toml", "uv.lock")
    ) and not rel.endswith(".ts")


def _is_docs_file(rel: str) -> bool:
    return rel.startswith(("docs/", ".agents/")) or rel in ("README.md", "AGENTS.md", "local_db/AUTHOR_SPEC.md")


def _is_web_file(rel: str) -> bool:
    return (
        _is_forbidden_js_file(rel)
        or rel.startswith(("web/", "tests/js/", "public/"))
        or (rel.startswith("scripts/") and rel.endswith(".ts"))
        or rel
        in (
            "index.html",
            "vite.config.ts",
            "eslint.config.ts",
            "playwright.config.ts",
            "tsconfig.json",
            "tsconfig.node.json",
            "tsconfig.web.json",
            "tsconfig.sw.json",
            "package.json",
            "package-lock.json",
        )
    )


def _is_contract_trigger(rel: str) -> bool:
    return rel.startswith(("schema/", "web/src/lib/")) or rel in (
        "web/src/reader/makorSegments.ts",
        "web/src/types/corpus.ts",
        "web/src/i18n/strings.ts",
        "web/src/utils/sealStatus.ts",
        "web/hebrew-text.ts",
        "web/ui-helpers.ts",
        "web/matching-lexicon.json",
        "web/citation-highlight.ts",
        "web/search-matcher.ts",
        "tests/js/corpus-smoke.contract.ts",
        "scripts/smlib/schemas.py",
        "scripts/smlib/hebrew_norm.py",
        "scripts/smlib/cross_year.py",
        "scripts/smlib/chronology.py",
        "scripts/smlib/print_parity_apparatus.py",
        "scripts/smlib/works_registry.py",
        "scripts/smlib/scale_budgets.py",
        "scripts/smlib/pipeline_manifest.py",
        "scripts/smlib/corpus_commit.py",
        "scripts/citation_highlighter.py",
    )


def build_check_plan(
    changed_files: Sequence[str],
    *,
    npm_exe: str = "npm",
    npx_exe: str = "npx",
) -> ChangePlan:
    """Classify changed repository-relative paths into a minimal verification plan."""
    norm_files = sorted({_normalize_rel(f) for f in changed_files if _normalize_rel(f)})
    has_data = any(_is_data_file(f) for f in norm_files)
    has_schema = any(f.startswith("schema/") for f in norm_files)
    has_python = any(_is_python_file(f) for f in norm_files)
    has_web = any(_is_web_file(f) for f in norm_files)
    has_build_web = any(
        f.startswith(("web/", "public/")) or f in ("index.html", "vite.config.ts", "package.json", "package-lock.json")
        for f in norm_files
    )
    has_contract = any(_is_contract_trigger(f) for f in norm_files)
    has_docs = any(_is_docs_file(f) for f in norm_files)
    ui_specs = [f for f in norm_files if f.startswith("tests/ui/") and f.endswith(".spec.ts")]
    ui_helpers = [
        f
        for f in norm_files
        if (f.startswith("tests/ui/") and not f.endswith(".spec.ts")) or f == "playwright.config.ts"
    ]

    categories: list[str] = []
    checks: list[CheckCommand] = []
    notes: list[str] = []

    if has_data or has_schema:
        categories.append("data" if has_data and not has_schema else "schema")
        checks.append(
            CheckCommand(
                label="Validate corpus data",
                argv=("uv", "run", "python", "scripts/validate_data.py"),
                category="data",
            )
        )

    has_local_db_registry = any(
        f
        in (
            "local_db/works_registry.json",
            "local_db/authority_cues_registry.json",
            "local_db/rabbinic_nikud_rules.json",
            "local_db/collective_motif_registry.json",
            "scripts/smlib/adaptive_patterns_seed.json",
        )
        for f in norm_files
    )
    if has_python or has_schema or has_local_db_registry:
        categories.append("python")
        checks.extend(
            [
                CheckCommand(
                    label="Ruff format check",
                    argv=("uv", "run", "ruff", "format", "--check"),
                    category="python",
                ),
                CheckCommand(
                    label="Ruff lint",
                    argv=("uv", "run", "ruff", "check"),
                    category="python",
                ),
                CheckCommand(
                    label="Ty type check (linux)",
                    argv=("uv", "run", "ty", "check", "--python-platform", "linux"),
                    category="python",
                ),
                CheckCommand(
                    label="Ty type check (win32)",
                    argv=("uv", "run", "ty", "check", "--python-platform", "win32"),
                    category="python",
                ),
                CheckCommand(
                    label="Pytest suite",
                    argv=("uv", "run", "pytest", "-n", "auto"),
                    category="python",
                ),
                CheckCommand(
                    label="Unittest (-O optimized)",
                    argv=(
                        "uv",
                        "run",
                        "python",
                        "-O",
                        "-m",
                        "unittest",
                        "discover",
                        "-s",
                        "tests/python",
                        "-t",
                        "tests",
                    ),
                    category="python",
                ),
            ]
        )

    if has_web:
        categories.append("web")
        checks.append(
            CheckCommand(
                label="Web check (no-js + tsc + eslint + unit)",
                argv=(npm_exe, "run", "check"),
                category="web",
            )
        )
        if has_build_web:
            checks.append(CheckCommand(label="Web build", argv=(npm_exe, "run", "build"), category="web"))
    elif has_schema:
        checks.append(CheckCommand(label="Web typecheck", argv=(npm_exe, "run", "typecheck"), category="schema"))

    if has_contract:
        categories.append("contract")
        checks.append(
            CheckCommand(
                label="Live-corpus TS contract smoke",
                argv=(npm_exe, "run", "test:contract"),
                category="contract",
            )
        )

    if has_docs:
        categories.append("docs")
        checks.append(
            CheckCommand(
                label="Verify documentation",
                argv=("uv", "run", "python", "scripts/verify_docs.py"),
                category="docs",
            )
        )

    if ui_helpers or has_build_web:
        categories.append("ui_e2e")
        label = (
            "Playwright E2E suite (shared test helper changed)"
            if ui_helpers and not has_build_web
            else "Playwright E2E suite (full, web build changed)"
        )
        checks.append(
            CheckCommand(
                label=label,
                argv=(npx_exe, "playwright", "test"),
                category="ui_e2e",
            )
        )
    elif ui_specs:
        categories.append("ui_e2e")
        checks.append(
            CheckCommand(
                label="Affected Playwright specs",
                argv=(npx_exe, "playwright", "test", *ui_specs),
                category="ui_e2e",
            )
        )

    if has_data and not (has_web or has_schema or has_python or has_docs or ui_specs or ui_helpers):
        notes.append(
            "Data-only change: skipped `npm run test:unit` and `npm run test:contract` (TS unit tests are hermetic)."
        )
        notes.append(
            "If `data/` changes shifted citation indices, ToC defaults, or manifest counts, run `npx playwright test` before pushing."
        )

    return ChangePlan(categories=tuple(dict.fromkeys(categories)), checks=tuple(checks), notes=tuple(notes))


def _collect_changed_files_from_git(base_ref: str) -> list[str]:
    files: set[str] = set()
    cmds = (
        ["git", "-c", "core.quotepath=false", "--no-pager", "diff", "--name-only", "--diff-filter=ACMRD", base_ref],
        ["git", "-c", "core.quotepath=false", "--no-pager", "diff", "--name-only", "--diff-filter=ACMRD", "--cached"],
        ["git", "-c", "core.quotepath=false", "--no-pager", "ls-files", "--others", "--exclude-standard"],
    )
    for cmd in cmds:
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", check=True)
        for line in proc.stdout.splitlines():
            rel = _normalize_rel(line)
            if rel:
                files.add(rel)
    return sorted(files)


def main(argv: Sequence[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Run only the checks affected by changed files.")
    parser.add_argument(
        "--base",
        default="HEAD",
        help="Git base ref to diff against (default: HEAD).",
    )
    parser.add_argument(
        "--files",
        nargs="*",
        default=None,
        help="Explicit list of repository-relative changed files (skips git inspection).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the selected check plan without executing any commands.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    changed = list(args.files) if args.files is not None else _collect_changed_files_from_git(args.base)
    npm_exe = _resolve_node_exe("npm")
    npx_exe = _resolve_node_exe("npx")
    plan = build_check_plan(changed, npm_exe=npm_exe, npx_exe=npx_exe)

    print(f"Changed files: {len(changed)}")
    print(f"Categories:    {', '.join(plan.categories) if plan.categories else '(none)'}")
    for note in plan.notes:
        print(f"Note: {note}")
    if not plan.checks:
        print("No checks required.")
        return 0

    print("Selected checks:")
    for chk in plan.checks:
        print(f"  - [{chk.category}] {chk.label}: {' '.join(chk.argv)}")

    if args.dry_run:
        return 0

    for chk in plan.checks:
        print(f"\n==> {chk.label}")
        rc = subprocess.run(chk.argv, cwd=str(ROOT), check=False).returncode
        if rc != 0:
            print(f"FAILED ({rc}): {chk.label}", file=sys.stderr)
            return rc
    print("\nAll selected checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
