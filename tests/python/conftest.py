"""Session-level pytest isolation guards for tracked local_db artifacts."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_LOCAL_DB = _REPO_ROOT / "local_db"

_PROTECTED_LOCAL_DB_FILES: tuple[str, ...] = (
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
)


def _snapshot_local_db() -> dict[str, tuple[int, int] | None]:
    snap: dict[str, tuple[int, int] | None] = {}
    for rel in _PROTECTED_LOCAL_DB_FILES:
        path = _LOCAL_DB / rel
        if path.exists():
            st = path.stat()
            snap[rel] = (st.st_mtime_ns, st.st_size)
        else:
            snap[rel] = None
    return snap


@pytest.fixture(scope="session", autouse=True)
def _guard_tracked_local_db_immutability() -> Iterator[None]:
    """Fail loudly if any test mutates tracked registries or learning files in repo local_db/."""
    before = _snapshot_local_db()
    yield
    after = _snapshot_local_db()
    mutated = [rel for rel, prev in before.items() if after.get(rel) != prev]
    if mutated:
        pytest.fail("Test session mutated tracked local_db files instead of using tmp_path: " + ", ".join(mutated))
