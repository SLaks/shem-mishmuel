"""Test package initialization ensuring process-level `SM_ISSUES_LOG_PATH` and `local_db/` isolation."""

from __future__ import annotations

from pathlib import Path
import sys

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from _isolation import install_issues_log_isolation, register_unittest_local_db_guard

install_issues_log_isolation()
register_unittest_local_db_guard()
