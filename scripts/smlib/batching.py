"""Deterministic UTF-8 byte-capped batch packing, tail-merging, and run-seed derivation.

Enforces `AGENTS.md` Rule 5 batch sizing:
  - Packs items greedily up to `target_bytes` (default 40,000 UTF-8 bytes).
  - Merges or rebalances small tail batches (`<= min_tail_items`) within `max_bytes`
    (default 44,800 UTF-8 bytes) so 1-item tail batches are avoided whenever possible.
  - Guarantees every returned batch serializes to strictly `< hard_cap_bytes`
    (default 46,080 bytes, matching the single-call `read_file` byte ceiling).
  - Raises `ValueError` if any single item alone serializes to `>= hard_cap_bytes`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from typing import Any, TypeVar

__all__ = ["DEFAULT_SERIALIZER", "pack_batches", "derive_run_seed"]

T = TypeVar("T")


def DEFAULT_SERIALIZER(batch: list[Any]) -> str:
    """Compact UTF-8 JSON serializer matching subagent batch conventions."""
    return json.dumps(batch, ensure_ascii=False, separators=(",", ":"))


def _encoded_metrics(batch: list[Any], serializer: Callable[[list[Any]], str | bytes]) -> tuple[int, int]:
    raw = serializer(batch)
    encoded = raw if isinstance(raw, bytes) else raw.encode("utf-8")
    line_count = (encoded.count(b"\n") + 1) if encoded else 0
    return len(encoded), line_count


def pack_batches(
    items: Iterable[T],
    *,
    target_bytes: int = 40_000,
    max_bytes: int = 44_800,
    hard_cap_bytes: int = 46_080,
    serializer: Callable[[list[T]], str | bytes] | None = None,
    min_tail_items: int = 2,
    max_lines: int | None = None,
    max_items: int | None = None,
    item_counter: Callable[[T], int] | None = None,
) -> list[list[T]]:
    """Pack `items` into byte-capped, tail-merged batches strictly `< hard_cap_bytes`.

    Args:
        items: Sequence/iterable of batch items in canonical order.
        target_bytes: Greedy target byte budget per batch before starting a new batch.
        max_bytes: Upper byte bound permitted during tail-merging / rebalancing.
        hard_cap_bytes: Strict hard ceiling; every batch must be `< hard_cap_bytes`,
            and any single item `>= hard_cap_bytes` raises `ValueError`.
        serializer: Optional custom batch serializer `(list[T]) -> str | bytes`.
        min_tail_items: Tail batch length threshold (`<= min_tail_items`) triggering
            merge or 50/50 rebalance with the preceding batch.
        max_lines: Optional line-count ceiling per serialized batch.
        max_items: Optional logical-item-count ceiling per batch.
        item_counter: Optional function returning logical count per entry in `items`
            (defaults to 1 per entry). Useful for passage-grouped envelopes.
    """
    if hard_cap_bytes <= 2:
        raise ValueError(f"hard_cap_bytes must be > 2, got {hard_cap_bytes}")
    if target_bytes <= 0:
        raise ValueError(f"target_bytes must be > 0, got {target_bytes}")
    if max_bytes < target_bytes:
        raise ValueError(f"max_bytes ({max_bytes}) must be >= target_bytes ({target_bytes})")
    if max_bytes >= hard_cap_bytes:
        raise ValueError(f"max_bytes ({max_bytes}) must be strictly < hard_cap_bytes ({hard_cap_bytes})")
    if max_lines is not None and max_lines <= 0:
        raise ValueError(f"max_lines must be > 0 when set, got {max_lines}")
    if max_items is not None and max_items <= 0:
        raise ValueError(f"max_items must be > 0 when set, got {max_items}")

    seq = list(items)
    if not seq:
        return []

    ser: Callable[[list[Any]], str | bytes] = serializer or DEFAULT_SERIALIZER
    cnt_fn: Callable[[T], int] = item_counter or (lambda _x: 1)
    effective_tail_max = min(max_bytes, hard_cap_bytes - 1)

    def _logical_count(cand: list[T]) -> int:
        return sum(int(cnt_fn(x)) for x in cand)

    def _fits(cand: list[T], byte_limit: int) -> bool:
        if max_items is not None and _logical_count(cand) > max_items:
            return False
        b_len, l_cnt = _encoded_metrics(cand, ser)
        if b_len > byte_limit or b_len >= hard_cap_bytes:
            return False
        if max_lines is not None and l_cnt > max_lines:
            return False
        return True

    batches: list[list[T]] = []
    cur: list[T] = []

    for idx, item in enumerate(seq):
        single_bytes, single_lines = _encoded_metrics([item], ser)
        if single_bytes >= hard_cap_bytes:
            raise ValueError(
                f"Single item at index {idx} serializes to {single_bytes} bytes "
                f"(>= hard_cap_bytes {hard_cap_bytes})"
            )
        if max_lines is not None and single_lines > max_lines:
            raise ValueError(
                f"Single item at index {idx} serializes to {single_lines} lines (> max_lines {max_lines})"
            )

        if not cur:
            cur = [item]
            continue

        trial = cur + [item]
        if _fits(trial, target_bytes):
            cur = trial
        else:
            batches.append(cur)
            cur = [item]

    if cur:
        batches.append(cur)

    # Merge or rebalance small tail batches (`<= min_tail_items`) within `effective_tail_max`
    while len(batches) >= 2 and _logical_count(batches[-1]) <= min_tail_items:
        merged = batches[-2] + batches[-1]
        if _fits(merged, effective_tail_max):
            batches[-2] = merged
            batches.pop()
            continue
        best_cut: int | None = None
        best_diff = 10**9
        for cut in range(1, len(merged)):
            left, right = merged[:cut], merged[cut:]
            if _fits(left, effective_tail_max) and _fits(right, effective_tail_max):
                diff = abs(_logical_count(left) - _logical_count(right))
                if diff < best_diff:
                    best_diff = diff
                    best_cut = cut
        if best_cut is not None:
            batches[-2] = merged[:best_cut]
            batches[-1] = merged[best_cut:]
        break

    return batches


def derive_run_seed(run_id: str, stage: str = "") -> int:
    """Derive a deterministic 64-bit integer PRNG seed from `(run_id, stage)` via SHA-256."""
    normalized = f"{(run_id or '').strip()}:{(stage or '').strip()}"
    digest = hashlib.sha256(normalized.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=False)
