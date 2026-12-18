"""Shared test-suite isolation helpers for both `pytest` and `unittest` runners.

Guarantees:
  1. `SM_ISSUES_LOG_PATH` is isolated into a temporary directory before any test logs issues.
  2. Tracked `local_db/` registries, overrides, keys, and learning stores remain byte-identical
     across the entire test run (both under `pytest` and `python -m unittest discover`).
"""

from __future__ import annotations

import atexit
import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCAL_DB_DIR = REPO_ROOT / "local_db"

PROTECTED_LOCAL_DB_FILES: tuple[str, ...] = (
    "authority_cues_registry.json",
    "blind_internal_key.json",
    "citation_completeness_key.json",
    "citation_highlight_overrides.json",
    "collective_motif_registry.json",
    "corpus_coverage.json",
    "corpus_quote_memory.json",
    "external_source_overrides.json",
    "never_forget_canaries.json",
    "nikud_contextual_overrides.json",
    "pipeline_learning.json",
    "rabbinic_nikud_overrides.json",
    "rabbinic_nikud_rules.json",
    "rashei_tevos_contextual_overrides.json",
    "sefaria_idf_stats.json",
    "typo_overrides.json",
    "vague_blind_key.json",
    "works_registry.json",
    "logs/citation_accuracy_queue.json",
    "logs/corpus_health_report.json",
    "logs/typo_audit_summary.json",
)

PROTECTED_LOCAL_DB_SQLITE: tuple[str, ...] = (
    "sefaria.sqlite",
    "citation_graph.sqlite",
)

_TEMP_ISSUES_DIR: str | None = None
_UNITTEST_SNAPSHOT: dict[str, tuple[int, str] | None] | None = None
_UNITTEST_HOOK_REGISTERED = False


def install_issues_log_isolation() -> Path:
    """Redirect `SM_ISSUES_LOG_PATH` to a session temp dir if not already overridden."""
    global _TEMP_ISSUES_DIR
    existing = os.environ.get("SM_ISSUES_LOG_PATH", "").strip()
    if existing:
        return Path(existing)
    _TEMP_ISSUES_DIR = tempfile.mkdtemp(prefix="sm_test_issues_")
    issues_path = Path(_TEMP_ISSUES_DIR) / "pipeline_issues.jsonl"
    os.environ["SM_ISSUES_LOG_PATH"] = str(issues_path)

    def _cleanup_temp_dir() -> None:
        if _TEMP_ISSUES_DIR:
            shutil.rmtree(_TEMP_ISSUES_DIR, ignore_errors=True)

    atexit.register(_cleanup_temp_dir)
    return issues_path


def snapshot_local_db() -> dict[str, tuple[int, str] | None]:
    """Capture `(size_bytes, sha256_hex)` for tracked `local_db/` files and `(size, epoch)` for SQLite DBs."""
    snap: dict[str, tuple[int, str] | None] = {}
    for rel in PROTECTED_LOCAL_DB_FILES:
        path = LOCAL_DB_DIR / rel
        if path.exists():
            raw = path.read_bytes()
            snap[rel] = (len(raw), hashlib.sha256(raw).hexdigest())
        else:
            snap[rel] = None
    for rel_db in PROTECTED_LOCAL_DB_SQLITE:
        db_p = LOCAL_DB_DIR / rel_db
        if db_p.exists():
            st = db_p.stat()
            scripts_dir = str(REPO_ROOT / "scripts")
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            from smlib.io import get_sqlite_corpus_epoch

            epoch = get_sqlite_corpus_epoch(db_p)
            snap[rel_db] = (int(st.st_size), f"epoch:{epoch}")
        else:
            snap[rel_db] = None
    return snap


def find_mutated_local_db_files(before: dict[str, tuple[int, str] | None]) -> list[str]:
    """Return relative paths of any protected `local_db/` files whose bytes changed."""
    after = snapshot_local_db()
    return [rel for rel, prev in before.items() if after.get(rel) != prev]


def register_unittest_local_db_guard() -> None:
    """Verify tracked `local_db/` immutability at process exit when running outside pytest."""
    global _UNITTEST_SNAPSHOT, _UNITTEST_HOOK_REGISTERED
    if _UNITTEST_HOOK_REGISTERED:
        return
    _UNITTEST_HOOK_REGISTERED = True
    _UNITTEST_SNAPSHOT = snapshot_local_db()

    def _check_at_exit() -> None:
        if "pytest" in sys.modules or _UNITTEST_SNAPSHOT is None:
            return
        mutated = find_mutated_local_db_files(_UNITTEST_SNAPSHOT)
        if mutated:
            sys.stderr.write(
                "ERROR: Test run mutated tracked local_db files instead of using tmp_path: " + ", ".join(mutated) + "\n"
            )
            sys.stderr.flush()
            raise SystemExit(2)

    atexit.register(_check_at_exit)
