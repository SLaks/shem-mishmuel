"""Shared Windows-spawn-safe process and thread pool helpers for deterministic pipeline speedups.

Centralizes worker-count capping, small-workload serial fallback, ordered result collection,
and clean exception propagation so parallelized stages produce bit-for-bit identical results
to serial execution without duplicating executor boilerplate.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, TypeVar

__all__ = [
    "resolve_sqlite_file_path",
    "resolve_worker_count",
    "run_process_map",
    "run_thread_map",
    "run_named_tasks",
]

T = TypeVar("T")
R = TypeVar("R")


def resolve_sqlite_file_path(conn: sqlite3.Connection) -> Path | None:
    """Return the backing file `Path` of an open SQLite connection, or `None` for `:memory:` DBs."""
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error:
        return None
    for row in rows:
        if len(row) >= 3 and row[1] == "main":
            raw_p = str(row[2] or "").strip()
            if raw_p and raw_p != ":memory:":
                p = Path(raw_p)
                if p.is_file():
                    return p
    return None


def _parse_env_worker_cap() -> int | None:
    raw = os.environ.get("SM_MAX_WORKERS", "").strip()
    if not raw:
        return None
    try:
        val = int(raw)
    except ValueError:
        return None
    return max(1, val)


def resolve_worker_count(
    item_count: int,
    *,
    cap: int = 8,
    min_items: int = 4,
    max_workers: int | None = None,
) -> int:
    """Choose a bounded worker count, returning `1` for small workloads or explicit serial caps."""
    if item_count <= 1 or item_count < max(1, int(min_items)):
        return 1
    eff_cap = max(1, int(cap))
    env_cap = _parse_env_worker_cap()
    if env_cap is not None:
        eff_cap = min(eff_cap, env_cap)
    if max_workers is not None:
        eff_cap = min(eff_cap, max(1, int(max_workers)))
    if eff_cap <= 1:
        return 1
    cpu = max(1, os.cpu_count() or 1)
    return max(1, min(eff_cap, cpu, item_count))


def run_process_map(
    fn: Callable[[T], R],
    items: Iterable[T],
    *,
    cap: int = 8,
    min_items: int = 4,
    max_workers: int | None = None,
    initializer: Callable[..., Any] | None = None,
    initargs: tuple[Any, ...] = (),
    chunksize: int = 1,
    on_result: Callable[[int, T, R], None] | None = None,
) -> list[R]:
    """Map a top-level picklable `fn` across `items` via `ProcessPoolExecutor` preserving input order.

    Falls back to in-process serial execution when `resolve_worker_count(...) <= 1` so small
    runs and unit tests incur zero Windows `spawn` overhead.
    """
    seq = list(items)
    if not seq:
        return []
    workers = resolve_worker_count(len(seq), cap=cap, min_items=min_items, max_workers=max_workers)
    if workers <= 1:
        if initializer is not None:
            initializer(*initargs)
        out: list[R] = []
        for idx, item in enumerate(seq):
            res = fn(item)
            out.append(res)
            if on_result is not None:
                on_result(idx, item, res)
        return out

    eff_chunk = max(1, int(chunksize))
    out = []
    pool_ctx = (
        ProcessPoolExecutor(max_workers=workers)
        if initializer is None
        else ProcessPoolExecutor(max_workers=workers, initializer=initializer, initargs=initargs)
    )
    with pool_ctx as pool:
        for idx, (item, res) in enumerate(zip(seq, pool.map(fn, seq, chunksize=eff_chunk), strict=True)):
            out.append(res)
            if on_result is not None:
                on_result(idx, item, res)
    return out


def run_thread_map(
    fn: Callable[[T], R],
    items: Iterable[T],
    *,
    cap: int = 8,
    min_items: int = 2,
    max_workers: int | None = None,
    on_result: Callable[[int, T, R], None] | None = None,
) -> list[R]:
    """Map `fn` across `items` via `ThreadPoolExecutor`, returning results in exact input order."""
    seq = list(items)
    if not seq:
        return []
    workers = resolve_worker_count(len(seq), cap=cap, min_items=min_items, max_workers=max_workers)
    if workers <= 1:
        out: list[R] = []
        for idx, item in enumerate(seq):
            res = fn(item)
            out.append(res)
            if on_result is not None:
                on_result(idx, item, res)
        return out

    completed: dict[int, R] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs: dict[Future[R], int] = {pool.submit(fn, item): idx for idx, item in enumerate(seq)}
        try:
            for fut in as_completed(futs):
                idx = futs[fut]
                res = fut.result()
                completed[idx] = res
                if on_result is not None:
                    on_result(idx, seq[idx], res)
        except BaseException:
            for fut in futs:
                fut.cancel()
            raise
    return [completed[i] for i in range(len(seq))]


def run_named_tasks(
    tasks: Mapping[str, Callable[[], R]],
    *,
    cap: int = 6,
    max_workers: int | None = None,
) -> dict[str, R]:
    """Execute independent named zero-arg callables concurrently and return results in key order."""
    items = list(tasks.items())
    if not items:
        return {}
    workers = resolve_worker_count(len(items), cap=cap, min_items=2, max_workers=max_workers)
    if workers <= 1:
        return {name: fn() for name, fn in items}

    completed: dict[str, R] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs: dict[Future[R], str] = {pool.submit(fn): name for name, fn in items}
        try:
            for fut in as_completed(futs):
                name = futs[fut]
                completed[name] = fut.result()
        except BaseException:
            for fut in futs:
                fut.cancel()
            raise
    return {name: completed[name] for name, _ in items}
