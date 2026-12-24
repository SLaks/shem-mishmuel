"""Read-Only Curated Gold Overrides Ledger (`smlib.gold_overrides`).

Layers curated, non-decaying domain pins and revocations from `data/gold_overrides.json`
strictly read-only over empirical `local_db/pipeline_learning.json` (`AdaptiveLearningStore`):
  - Curated *rashei tevos* passing `is_plausible_rt_expansion()`
  - Homograph / *nikud* overrides
  - Dynastic honorifics & Sochatchov court aliases
  - `works_registry.json` pins
  - Consonantal-boundary zone anchors
  - Pinned theme titles & semantic slugs

`PIPELINE_STAGES` scripts are strictly forbidden (by AST guard in
`tests/python/test_watchdog_and_codebase_guards.py` and SHA-256 verification in
`scripts/validate_data.py`) from writing or mutating `data/gold_overrides.json`.
Only out-of-band `MANUAL_UTILITIES` (`scripts/migrate_learning_ledger.py`,
`scripts/pipeline_learning_cli.py`) may write to `data/gold_overrides.json`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import os
from pathlib import Path

from .io import FileBackedCache, atomic_write_json, fast_loads, file_lock
from .paths import GOLD_OVERRIDES_PATH
from .schemas import GoldOverrideEntry, GoldOverridesDocument

GOLD_SCHEMA_VERSION = "1.0.0"
DEFAULT_GOLD_OVERRIDES_PATH: Path = GOLD_OVERRIDES_PATH


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_gold_overrides_path(gold_path: Path | None = None, *, learning_path: Path | None = None) -> Path | None:
    """Resolve `gold_overrides.json` path while isolating temp/test `learning_path` outside the repo."""
    if gold_path is not None:
        return Path(gold_path)
    env_override = os.environ.get("SM_GOLD_OVERRIDES_PATH", "").strip()
    if env_override:
        return Path(env_override)
    if learning_path is not None:
        lp = Path(learning_path).resolve()
        repo_root = DEFAULT_GOLD_OVERRIDES_PATH.parents[1].resolve()
        if not lp.is_relative_to(repo_root):
            sibling = lp.parent / "gold_overrides.json"
            return sibling if sibling.is_file() else None
    return DEFAULT_GOLD_OVERRIDES_PATH


def _load_gold_doc(path: Path) -> GoldOverridesDocument:
    if not path.is_file():
        return GoldOverridesDocument(
            schema_version=GOLD_SCHEMA_VERSION,
            updated_at=_utc_now(),
            entries={},
        )
    raw = fast_loads(path.read_bytes())
    return GoldOverridesDocument.model_validate(raw)


_GOLD_OVERRIDES_CACHE: FileBackedCache[GoldOverridesDocument] = FileBackedCache(_load_gold_doc)


def load_gold_overrides(
    gold_path: Path | None = None,
    *,
    learning_path: Path | None = None,
) -> GoldOverridesDocument:
    """Load and Pydantic-validate read-only `data/gold_overrides.json` (`mtime_ns`-cached)."""
    eff = resolve_gold_overrides_path(gold_path, learning_path=learning_path)
    if eff is None or not eff.is_file():
        return GoldOverridesDocument(
            schema_version=GOLD_SCHEMA_VERSION,
            updated_at=_utc_now(),
            entries={},
        )
    return _GOLD_OVERRIDES_CACHE.get(eff)


def clear_gold_overrides_cache() -> None:
    """Clear the in-process `FileBackedCache` for `GoldOverridesDocument`."""
    _GOLD_OVERRIDES_CACHE.clear()


def make_gold_composite_id(pipeline: str, list_name: str, key: str) -> str:
    """Canonical composite key `<pipeline>::<list_name>::<key>` inside `gold_overrides.json`."""
    return f"{pipeline.strip()}::{list_name.strip()}::{key.strip()}"


def overlay_gold_active_set(
    pipeline: str,
    list_name: str,
    empirical_set: set[str],
    *,
    gold_doc: GoldOverridesDocument,
) -> set[str]:
    """Layer read-only `gold_overrides.json` `pin`/`revoke` decisions over an empirical active set."""
    if not gold_doc.entries:
        return empirical_set
    out = set(empirical_set)
    for ent in gold_doc.entries.values():
        if ent.pipeline != pipeline or ent.list_name != list_name:
            continue
        if ent.action == "pin":
            out.add(ent.key)
        elif ent.action == "revoke":
            out.discard(ent.key)
    return out


def overlay_gold_active_payloads(
    pipeline: str,
    list_name: str,
    empirical_payloads: Mapping[str, Mapping[str, object]],
    *,
    gold_doc: GoldOverridesDocument,
) -> dict[str, dict[str, object]]:
    """Layer read-only `gold_overrides.json` payloads over empirical active payloads."""
    out: dict[str, dict[str, object]] = {str(k): dict(v) for k, v in empirical_payloads.items()}
    if not gold_doc.entries:
        return out
    for ent in gold_doc.entries.values():
        if ent.pipeline != pipeline or ent.list_name != list_name:
            continue
        if ent.action == "revoke":
            out.pop(ent.key, None)
        elif ent.action == "pin" and ent.payload:
            merged = dict(out.get(ent.key, {}))
            merged.update(ent.payload)
            out[ent.key] = merged
    return out


def lookup_gold_entry(
    pipeline: str,
    list_name: str,
    key: str,
    *,
    gold_doc: GoldOverridesDocument,
) -> GoldOverrideEntry | None:
    """Return a matching `GoldOverrideEntry` if `(pipeline, list_name, key)` is governed by gold overrides."""
    if not gold_doc.entries:
        return None
    cid = make_gold_composite_id(pipeline, list_name, key)
    hit = gold_doc.entries.get(cid)
    if hit is not None:
        return hit
    for ent in gold_doc.entries.values():
        if ent.pipeline == pipeline and ent.list_name == list_name and ent.key == key:
            return ent
    return None


def write_gold_overrides_manual(
    entries: Mapping[str, GoldOverrideEntry],
    *,
    gold_path: Path | None = None,
) -> Path:
    """Write `data/gold_overrides.json` atomically from an authorized `MANUAL_UTILITIES` tool."""
    target = DEFAULT_GOLD_OVERRIDES_PATH if gold_path is None else Path(gold_path)
    ordered = dict(sorted(entries.items()))
    doc = GoldOverridesDocument(
        schema_version=GOLD_SCHEMA_VERSION,
        updated_at=_utc_now(),
        entries=ordered,
    )
    with file_lock(target):
        res = atomic_write_json(target, doc.model_dump(mode="json"), indent=2)
    clear_gold_overrides_cache()
    return res


__all__ = [
    "GOLD_SCHEMA_VERSION",
    "DEFAULT_GOLD_OVERRIDES_PATH",
    "resolve_gold_overrides_path",
    "load_gold_overrides",
    "clear_gold_overrides_cache",
    "make_gold_composite_id",
    "overlay_gold_active_set",
    "overlay_gold_active_payloads",
    "lookup_gold_entry",
    "write_gold_overrides_manual",
]
