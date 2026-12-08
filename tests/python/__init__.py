"""Test package initialization ensuring process-level `SM_ISSUES_LOG_PATH` isolation."""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

_TEMP_ISSUES_DIR: str | None = None

if not os.environ.get("SM_ISSUES_LOG_PATH"):
    _TEMP_ISSUES_DIR = tempfile.mkdtemp(prefix="sm_unittest_issues_")
    os.environ["SM_ISSUES_LOG_PATH"] = str(Path(_TEMP_ISSUES_DIR) / "pipeline_issues.jsonl")

    def _cleanup_temp_issues_dir() -> None:
        if _TEMP_ISSUES_DIR:
            shutil.rmtree(_TEMP_ISSUES_DIR, ignore_errors=True)

    atexit.register(_cleanup_temp_issues_dir)
