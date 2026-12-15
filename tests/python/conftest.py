"""Session-level pytest isolation guards for tracked local_db artifacts."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import sys

import pytest

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from _isolation import (
    find_mutated_local_db_files,
    install_issues_log_isolation,
    snapshot_local_db,
)

install_issues_log_isolation()


@pytest.fixture(scope="session", autouse=True)
def _guard_tracked_local_db_immutability() -> Iterator[None]:
    """Fail loudly if any test mutates tracked registries or learning files in repo local_db/."""
    before = snapshot_local_db()
    yield
    mutated = find_mutated_local_db_files(before)
    if mutated:
        pytest.fail("Test session mutated tracked local_db files instead of using tmp_path: " + ", ".join(mutated))
