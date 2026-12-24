"""Content-Addressed Offline Adjudication Cache (`smlib.offline_adjudication_cache`).

Append-only, deterministic offline adjudication cache keyed by:
    `sha256(nikud_stripped_consonantal_hash + "|" + sorted_candidate_ids + "|" + prompt_schema_version)`

Supports three scholarly adjudication tasks without making live network/LLM calls inside
normal CI or `PIPELINE_STAGES`:
  1. `citation_gray_zone`: Disambiguating borderline/escalate witness candidates.
  2. `keystone_phrase_bounds`: Refining ambiguous intra-paragraph propositional keystone phrase bounds.
  3. `theme_generalization`: Polishing generalized theme titles and semantic slugs.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
from typing import Literal

from .hebrew_norm import norm_cons, norm_quotes
from .hebrew_text import strip_diacritics
from .io import FileBackedCache, atomic_write_json, fast_loads, file_lock
from .logging_utils import get_logger
from .paths import OFFLINE_ADJUDICATION_CACHE_PATH
from .schemas import OfflineAdjudicationCacheDoc, OfflineAdjudicationRecord

AdjudicationTaskKind = Literal[
    "citation_gray_zone",
    "keystone_phrase_bounds",
    "theme_generalization",
]

CACHE_SCHEMA_VERSION = "1.0.0"
DEFAULT_ADJUDICATION_CACHE_PATH: Path = OFFLINE_ADJUDICATION_CACHE_PATH

log = get_logger("smlib.offline_adjudication_cache")


def resolve_adjudication_cache_path(cache_path: Path | None = None) -> Path:
    """Resolve offline adjudication cache path, honoring `SM_ADJUDICATION_CACHE_PATH` for test isolation."""
    if cache_path is not None:
        return Path(cache_path)
    env_override = os.environ.get("SM_ADJUDICATION_CACHE_PATH", "").strip()
    if env_override:
        return Path(env_override)
    return DEFAULT_ADJUDICATION_CACHE_PATH


def compute_consonantal_text_hash(text_he: str) -> str:
    """Compute SHA-256 over nikud-stripped, quote- and Divine-Name-normalized consonantal Hebrew text."""
    stripped = norm_cons(norm_quotes(strip_diacritics(text_he or "")))
    return hashlib.sha256(stripped.encode("utf-8")).hexdigest()


def compute_adjudication_key(
    text_he: str,
    candidate_ids: Sequence[str],
    prompt_schema_version: str,
    *,
    task_kind: AdjudicationTaskKind | None = None,
) -> str:
    """Compute deterministic content-addressed SHA-256 key:
    `sha256(nikud_stripped_consonantal_hash + candidate_ids + prompt_schema_version)`.
    """
    cons_hash = compute_consonantal_text_hash(text_he)
    canon_cands = ",".join(sorted(str(cid).strip() for cid in candidate_ids if str(cid).strip()))
    ver = str(prompt_schema_version or "v1").strip()
    prefix = f"{task_kind}:" if task_kind else ""
    material = f"{prefix}{cons_hash}|{canon_cands}|{ver}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_cache_doc(path: Path) -> OfflineAdjudicationCacheDoc:
    if not path.exists():
        return OfflineAdjudicationCacheDoc(
            schema_version=CACHE_SCHEMA_VERSION,
            updated_at=_utc_now(),
            entries={},
        )
    raw = fast_loads(path.read_bytes())
    return OfflineAdjudicationCacheDoc.model_validate(raw)


_ADJUDICATION_FILE_CACHE: FileBackedCache[OfflineAdjudicationCacheDoc] = FileBackedCache(_load_cache_doc)


def load_adjudication_cache(cache_path: Path | None = None) -> OfflineAdjudicationCacheDoc:
    """Load and Pydantic-validate the offline adjudication cache (`mtime_ns`-cached when file exists)."""
    eff = resolve_adjudication_cache_path(cache_path)
    if not eff.exists():
        return _load_cache_doc(eff)
    return _ADJUDICATION_FILE_CACHE.get(eff)


def clear_adjudication_file_cache() -> None:
    """Clear in-process `FileBackedCache` for offline adjudication lookups."""
    _ADJUDICATION_FILE_CACHE.clear()


def lookup_adjudication(
    *,
    task_kind: AdjudicationTaskKind,
    text_he: str,
    candidate_ids: Sequence[str],
    prompt_schema_version: str,
    cache_path: Path | None = None,
) -> OfflineAdjudicationRecord | None:
    """Pure, deterministic, side-effect-free lookup for `PIPELINE_STAGES` and offline CI."""
    doc = load_adjudication_cache(cache_path)
    key = compute_adjudication_key(
        text_he,
        candidate_ids,
        prompt_schema_version,
        task_kind=task_kind,
    )
    hit = doc.entries.get(key)
    if hit is not None:
        return hit
    unprefixed_key = compute_adjudication_key(text_he, candidate_ids, prompt_schema_version, task_kind=None)
    hit_unprefixed = doc.entries.get(unprefixed_key)
    if hit_unprefixed is not None and hit_unprefixed.task_kind == task_kind:
        return hit_unprefixed
    return None


def append_adjudication_records(
    records: Sequence[OfflineAdjudicationRecord],
    *,
    cache_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Append new content-addressed adjudication records without mutating existing keys.

    Strictly append-only: existing keys are preserved byte-identically;
    `--dry-run` performs zero filesystem locks or writes.
    """
    eff = resolve_adjudication_cache_path(cache_path)
    if dry_run:
        existing = load_adjudication_cache(eff).entries if eff.exists() else {}
        to_add = sum(1 for r in records if r.cache_key not in existing)
        skipped = len(records) - to_add
        return {"added": to_add, "skipped_existing": skipped, "total_entries": len(existing) + to_add}

    with file_lock(eff):
        cur_doc = _load_cache_doc(eff)
        merged: dict[str, OfflineAdjudicationRecord] = dict(cur_doc.entries)
        added = 0
        skipped = 0
        for rec in records:
            if rec.cache_key in merged:
                skipped += 1
                continue
            merged[rec.cache_key] = rec
            added += 1
        if added > 0 or not eff.exists():
            ordered = dict(sorted(merged.items()))
            next_doc = OfflineAdjudicationCacheDoc(
                schema_version=CACHE_SCHEMA_VERSION,
                updated_at=_utc_now(),
                entries=ordered,
            )
            atomic_write_json(eff, next_doc.model_dump(mode="json"), indent=2)
            clear_adjudication_file_cache()
        return {"added": added, "skipped_existing": skipped, "total_entries": len(merged)}


def build_adjudication_record(
    *,
    task_kind: AdjudicationTaskKind,
    text_he: str,
    candidate_ids: Sequence[str],
    prompt_schema_version: str,
    selected_id: str = "",
    span_bounds: tuple[int, int] | None = None,
    generalized_title_he: str = "",
    canonical_slug: str = "",
    confidence: float = 1.0,
    rationale: str = "",
    metadata: Mapping[str, str] | None = None,
) -> OfflineAdjudicationRecord:
    """Construct a validated `OfflineAdjudicationRecord` with deterministic content-addressed hashes."""
    cons_hash = compute_consonantal_text_hash(text_he)
    sorted_cands = tuple(sorted(str(c).strip() for c in candidate_ids if str(c).strip()))
    ver = str(prompt_schema_version or "v1").strip()
    key = compute_adjudication_key(text_he, sorted_cands, ver, task_kind=task_kind)
    meta_clean = {str(k): str(v) for k, v in (metadata or {}).items()}
    return OfflineAdjudicationRecord(
        cache_key=key,
        task_kind=task_kind,
        consonantal_hash=cons_hash,
        candidate_ids=sorted_cands,
        prompt_schema_version=ver,
        selected_id=selected_id.strip(),
        span_bounds=span_bounds,
        generalized_title_he=generalized_title_he.strip(),
        canonical_slug=canonical_slug.strip(),
        confidence=round(float(confidence), 4),
        rationale=rationale.strip(),
        created_at=_utc_now(),
        metadata=meta_clean,
    )


__all__ = [
    "AdjudicationTaskKind",
    "CACHE_SCHEMA_VERSION",
    "DEFAULT_ADJUDICATION_CACHE_PATH",
    "resolve_adjudication_cache_path",
    "compute_consonantal_text_hash",
    "compute_adjudication_key",
    "load_adjudication_cache",
    "clear_adjudication_file_cache",
    "lookup_adjudication",
    "append_adjudication_records",
    "build_adjudication_record",
]
