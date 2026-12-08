"""Pytest session/per-test fixtures for test isolation."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_pipeline_issues_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect `SM_ISSUES_LOG_PATH` to a per-test temp file so tests never touch committed logs."""
    monkeypatch.setenv("SM_ISSUES_LOG_PATH", str(tmp_path / "pipeline_issues.jsonl"))
