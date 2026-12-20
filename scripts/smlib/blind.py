"""Context-free Blind Mashgiach safety gates, deterministic verdict loading, and Canary injection.

Replaces `assert`-based runtime checks (which vanish under `python -O`) with `gate()` and
`enforce_canary_gate()`, recording every gate failure to `pipeline_issues.jsonl` before
raising `GateError`.
"""

from __future__ import annotations

import math
import os
import random
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .batching import derive_run_seed
from .hebrew_text import clean_html, strip_diacritics
from .io import fast_loads
from .logging_utils import record_pipeline_issue

__all__ = [
    "GateError",
    "gate",
    "enforce_canary_gate",
    "clean_for_blind_llm",
    "load_verdicts_deterministic",
    "load_verdicts_map",
    "parse_verdict",
    "try_parse_verdict",
    "coerce_verdict",
    "load_typed_verdicts_map",
    "inject_canary_decoys",
    "build_hard_negative_canary_sampler",
]

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)

_ID_KEYS: tuple[str, ...] = ("blind_id", "bid", "id", "vague_id", "cue_id", "item_id", "tid")
_WRAPPER_KEYS: tuple[str, ...] = ("verdicts", "items", "resolutions")


class GateError(RuntimeError):
    """Raised when a deterministic pipeline invariant or Canary gate fails."""

    def __init__(
        self,
        message: str,
        *,
        stage: str = "pipeline",
        code: str = "gate_failed",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.code = code
        self.message = message
        self.details: dict[str, Any] = dict(details or {})


def clean_for_blind_llm(text: str | None, preserve_masora: bool = False) -> str:
    """Normalize classical Hebrew text for context-free Blind Mashgiach payloads (HTML stripped; nikud stripped unless masora)."""
    cleaned = clean_html(text or "")
    if not preserve_masora:
        cleaned = strip_diacritics(cleaned)
    return " ".join(cleaned.split())


def gate(
    condition: bool,
    stage: str,
    code: str,
    message: str,
    *,
    log_path: str | os.PathLike[str] | None = None,
    **extra: Any,
) -> None:
    """Enforce `condition` regardless of Python optimization flags (`-O` / `-OO`).

    On failure, records a structured entry via `record_pipeline_issue` and raises `GateError`.
    """
    if bool(condition):
        return
    record_pipeline_issue(stage, code, message, log_path=log_path, **extra)
    raise GateError(f"[{stage}:{code}] {message}", stage=stage, code=code, details=extra)


def enforce_canary_gate(
    total_decoys: int,
    false_accepts: int,
    *,
    min_decoys: int,
    max_rate: float = 0.03,
    stage: str = "blind",
    log_path: str | os.PathLike[str] | None = None,
) -> float:
    """Verify negative Canary Decoy false-acceptance rate is `< max_rate` (or `== 0` if `max_rate == 0`).

    When `min_decoys > 0`, also requires `total_decoys >= min_decoys` so non-empty blind
    batches cannot silently pass with zero Canary decoys.
    Returns the observed false-acceptance rate `false_accepts / total_decoys` (`0.0` when `total_decoys == 0`).
    """
    gate(
        isinstance(total_decoys, int)
        and not isinstance(total_decoys, bool)
        and isinstance(false_accepts, int)
        and not isinstance(false_accepts, bool)
        and total_decoys >= 0
        and 0 <= false_accepts <= total_decoys
        and max_rate >= 0.0
        and min_decoys >= 0,
        stage,
        "invalid_canary_counts",
        f"Invalid Canary counts/threshold: false_accepts={false_accepts}, total_decoys={total_decoys}, max_rate={max_rate}",
        log_path=log_path,
        total_decoys=total_decoys,
        false_accepts=false_accepts,
        max_rate=max_rate,
    )
    if min_decoys > 0:
        gate(
            total_decoys >= min_decoys,
            stage,
            "missing_canary_decoys",
            f"Canary gate requires >= {min_decoys} decoy(s), found {total_decoys}",
            log_path=log_path,
            total_decoys=total_decoys,
            min_decoys=min_decoys,
        )
    rate = (false_accepts / total_decoys) if total_decoys > 0 else 0.0
    passed = (false_accepts == 0) if max_rate == 0.0 else (rate < max_rate)
    gate(
        passed,
        stage,
        "canary_false_accept_rate_exceeded",
        f"Canary decoy false-acceptance rate {false_accepts}/{total_decoys} ({rate:.2%}) violated max_rate={max_rate:.2%}",
        log_path=log_path,
        total_decoys=total_decoys,
        false_accepts=false_accepts,
        false_accept_rate=round(rate, 6),
        max_rate=max_rate,
    )
    return rate


def _extract_item_id(row: Mapping[str, Any]) -> str | None:
    for key in _ID_KEYS:
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _unwrap_verdict_rows(payload: Any, path: Path) -> list[dict[str, Any]]:
    rows: list[Any] | None = None
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        for wk in _WRAPPER_KEYS:
            sub = payload.get(wk)
            if isinstance(sub, list):
                rows = sub
                break
    if rows is None:
        raise ValueError(f"Expected JSON array or wrapper object in verdict file {path}, got {type(payload).__name__}")
    bad_idx = next((idx for idx, r in enumerate(rows) if not isinstance(r, dict)), None)
    if bad_idx is not None:
        raise ValueError(f"Expected verdict objects in {path}, got {type(rows[bad_idx]).__name__} at index {bad_idx}")
    return rows


def load_verdicts_deterministic(
    verdict_dir: str | os.PathLike[str],
    *,
    pattern: str = "*.json",
    dedupe_by_id: bool = True,
    exclude_prefixes: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Load verdict JSON files deterministically: sorted `non_retry` files first, then sorted `retry` files.

    When `dedupe_by_id=True` (default), retry entries with a matching ID (`blind_id`, `bid`, `id`,
    `vague_id`, `cue_id`, `item_id`) supersede earlier non-retry entries so no stale verdict remains.
    """
    vdir = Path(verdict_dir)
    if not vdir.exists():
        return []

    matched = [
        p for p in vdir.glob(pattern) if p.is_file() and not any(p.name.startswith(pref) for pref in exclude_prefixes)
    ]
    non_retry = sorted((p for p in matched if "retry" not in p.stem.lower()), key=lambda p: p.name)
    retry = sorted((p for p in matched if "retry" in p.stem.lower()), key=lambda p: p.name)

    by_id: dict[str, dict[str, Any]] = {}
    unkeyed: list[tuple[int, dict[str, Any]]] = []
    ordered_raw: list[dict[str, Any]] = []

    for vf in non_retry + retry:
        data = fast_loads(vf.read_bytes())
        rows = _unwrap_verdict_rows(data, vf)
        if not dedupe_by_id:
            ordered_raw.extend(rows)
            continue
        for row in rows:
            vid = _extract_item_id(row)
            if vid is None:
                unkeyed.append((len(by_id) + len(unkeyed), row))
                continue
            if vid in by_id:
                del by_id[vid]
            by_id[vid] = row

    if not dedupe_by_id:
        return ordered_raw
    if not unkeyed:
        return list(by_id.values())
    merged = list(by_id.values())
    for idx, row in unkeyed:
        merged.insert(min(idx, len(merged)), row)
    return merged


def load_verdicts_map(
    verdict_dir: str | os.PathLike[str],
    *,
    pattern: str = "*.json",
    exclude_prefixes: Sequence[str] = (),
) -> dict[str, dict[str, Any]]:
    """Load verdicts deterministically (`non_retry` -> `retry`) keyed by item ID."""
    out: dict[str, dict[str, Any]] = {}
    for row in load_verdicts_deterministic(
        verdict_dir, pattern=pattern, dedupe_by_id=True, exclude_prefixes=exclude_prefixes
    ):
        vid = _extract_item_id(row)
        if vid is not None:
            out[vid] = row
    return out


def parse_verdict(row: Mapping[str, Any], model_cls: type[M]) -> M:
    """Validate and normalize a raw verdict/decision dict into a frozen Pydantic schema model."""
    return model_cls.model_validate(dict(row))


def try_parse_verdict(row: Mapping[str, Any], model_cls: type[M]) -> tuple[M | None, str | None]:
    """Validate a raw verdict/decision dict into `model_cls`, returning `(model, error_message)`."""
    try:
        return model_cls.model_validate(dict(row)), None
    except ValidationError as exc:
        return None, "; ".join(err["msg"] for err in exc.errors())


def coerce_verdict(
    row: BaseModel | Mapping[str, Any],
    model_cls: type[M],
    *,
    fallback_id: str = "",
    id_field: str = "blind_id",
) -> M:
    """Normalize a raw dict or already-typed model into `model_cls`, injecting `fallback_id` only if no ID key exists."""
    if isinstance(row, model_cls):
        return row
    payload = dict(row) if isinstance(row, Mapping) else row.model_dump()
    if fallback_id and not any(payload.get(k) for k in _ID_KEYS):
        payload[id_field] = fallback_id
    return parse_verdict(payload, model_cls)


def load_typed_verdicts_map(
    verdict_dir: str | os.PathLike[str],
    model_cls: type[M],
    *,
    pattern: str = "*.json",
    exclude_prefixes: Sequence[str] = (),
    id_attr: str = "blind_id",
) -> dict[str, M]:
    """Deterministically load (`non_retry` -> `retry`) and Pydantic-validate verdict rows keyed by `id_attr`."""
    out: dict[str, M] = {}
    for row in load_verdicts_deterministic(
        verdict_dir, pattern=pattern, dedupe_by_id=True, exclude_prefixes=exclude_prefixes
    ):
        model = parse_verdict(row, model_cls)
        vid = str(getattr(model, id_attr))
        out[vid] = model
    return out


def inject_canary_decoys(
    real_items: Sequence[T],
    sampler: Callable[[random.Random, int], Sequence[T]],
    *,
    run_id: str,
    stage: str = "blind",
    ratio: float = 0.06,
    min_decoys: int = 4,
) -> tuple[list[T], int]:
    """Inject negative Canary Decoys via a domain-specific `sampler(rng, count)` and `run_id` seed.

    Returns `(combined_items, seed)`. When `real_items` is empty, returns `([], seed)` without
    invoking `sampler`.
    """
    if ratio < 0.0:
        raise ValueError(f"ratio must be >= 0.0, got {ratio}")
    if min_decoys < 0:
        raise ValueError(f"min_decoys must be >= 0, got {min_decoys}")

    seed = derive_run_seed(run_id, stage)
    if not real_items:
        return [], seed

    rng = random.Random(seed)
    target_count = max(min_decoys, math.ceil(ratio * len(real_items))) if (ratio > 0.0 or min_decoys > 0) else 0
    decoys = list(sampler(rng, target_count)) if target_count > 0 else []
    combined = list(real_items) + decoys
    rng.shuffle(combined)
    return combined, seed


def build_hard_negative_canary_sampler(
    base_sampler: Callable[[random.Random, int], Sequence[T]],
    hard_negatives: Sequence[T],
    *,
    hard_ratio: float = 0.4,
) -> Callable[[random.Random, int], list[T]]:
    """Return a decoy sampler mixing historical hard-negative traps with random `base_sampler` decoys."""
    if not 0.0 <= hard_ratio <= 1.0:
        raise ValueError(f"hard_ratio must be in [0.0, 1.0], got {hard_ratio}")
    traps = list(hard_negatives)

    def _mixed_sampler(rng: random.Random, count: int) -> list[T]:
        if count <= 0:
            return []
        if not traps or hard_ratio == 0.0:
            return list(base_sampler(rng, count))
        hard_n = min(len(traps), max(1, round(count * hard_ratio)))
        picked_hard = rng.sample(traps, k=hard_n) if len(traps) > hard_n else list(traps[:hard_n])
        rem = count - len(picked_hard)
        picked_base = list(base_sampler(rng, rem)) if rem > 0 else []
        out = picked_hard + picked_base
        rng.shuffle(out)
        return out

    return _mixed_sampler
