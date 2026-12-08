"""Shared hang-detection heartbeats, slow-item warnings, and self-healing deadlines."""

from __future__ import annotations

import logging
import time
from typing import Any

from .logging_utils import get_logger

__all__ = ["ProgressWatchdog", "WatchdogTimeoutError"]


class WatchdogTimeoutError(RuntimeError):
    """Raised when a pipeline stage or guarded item exceeds a hard time budget."""

    def __init__(self, message: str, *, stage: str, item_id: str | None = None, elapsed_s: float = 0.0) -> None:
        super().__init__(message)
        self.stage = stage
        self.item_id = item_id
        self.elapsed_s = elapsed_s


class ProgressWatchdog:
    """Monitors loop progress, flushes non-TTY heartbeats, and enforces per-item deadlines."""

    def __init__(
        self,
        stage: str,
        total: int | None = None,
        *,
        heartbeat_s: float = 15.0,
        warn_item_s: float = 15.0,
        max_item_s: float | None = None,
        max_stage_s: float | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.stage = stage
        self.total = total
        self.heartbeat_s = heartbeat_s
        self.warn_item_s = warn_item_s
        self.max_item_s = max_item_s
        self.max_stage_s = max_stage_s
        self.logger = logger or get_logger(f"watchdog.{stage}")

        self.stage_start = time.monotonic()
        self.last_heartbeat = self.stage_start
        self.item_start: float | None = None
        self.current_item_id: str | None = None
        self.completed = 0
        self.slow_items: list[tuple[str, float]] = []
        self.timed_out_items: list[tuple[str, float]] = []
        self._warned_timeout_items: set[str] = set()

    def check_stage_deadline(self) -> None:
        """Raise `WatchdogTimeoutError` if `max_stage_s` is configured and exceeded."""
        if self.max_stage_s is None:
            return
        elapsed = time.monotonic() - self.stage_start
        if elapsed > self.max_stage_s:
            raise WatchdogTimeoutError(
                f"[{self.stage}] Stage deadline exceeded ({elapsed:.2f}s > {self.max_stage_s:.2f}s)",
                stage=self.stage,
                elapsed_s=elapsed,
            )

    def start_item(self, item_id: str) -> float:
        """Begin timing `item_id` after verifying any configured stage deadline."""
        self.check_stage_deadline()
        now = time.monotonic()
        self.item_start = now
        self.current_item_id = item_id
        return now

    def check_item_deadline(self, item_id: str | None = None, *, raise_on_exceed: bool = False) -> bool:
        """Return True if the active item has exceeded `max_item_s` (optionally raising)."""
        if self.max_item_s is None or self.item_start is None:
            return False
        now = time.monotonic()
        elapsed = now - self.item_start
        if elapsed <= self.max_item_s:
            return False
        iid = item_id or self.current_item_id or "<item>"
        if iid not in self._warned_timeout_items:
            self._warned_timeout_items.add(iid)
            self.timed_out_items.append((iid, round(elapsed, 3)))
            self.logger.warning(
                "[%s] Self-healing deadline hit on %s after %.2fs (cap %.2fs); bailing early with best-so-far.",
                self.stage,
                iid,
                elapsed,
                self.max_item_s,
            )
        if raise_on_exceed:
            raise WatchdogTimeoutError(
                f"[{self.stage}] Item {iid} exceeded {self.max_item_s:.2f}s ({elapsed:.2f}s)",
                stage=self.stage,
                item_id=iid,
                elapsed_s=elapsed,
            )
        return True

    def end_item(self, item_id: str | None = None, *, extra: str = "") -> float:
        """Record completion of `item_id`, warn if slow, and emit flushed periodic heartbeats."""
        now = time.monotonic()
        iid = item_id or self.current_item_id or f"item-{self.completed + 1}"
        dur = (now - self.item_start) if self.item_start is not None else 0.0
        self.item_start = None
        self.current_item_id = None
        self.completed += 1

        if dur >= self.warn_item_s:
            self.slow_items.append((iid, round(dur, 3)))
            self.logger.warning(
                "[%s] Slow item %s took %.2fs (warn threshold %.2fs)", self.stage, iid, dur, self.warn_item_s
            )

        is_boundary = self.completed == 1 or (self.total is not None and self.completed >= self.total)
        if is_boundary or (now - self.last_heartbeat) >= self.heartbeat_s:
            self.last_heartbeat = now
            elapsed = max(1e-6, now - self.stage_start)
            rate = self.completed / elapsed
            if self.total is not None and self.total > 0:
                rem = max(0, self.total - self.completed)
                eta_str = f" | ETA {rem / max(rate, 1e-6):.0f}s"
                frac = f"{self.completed}/{self.total}"
            else:
                eta_str = ""
                frac = f"{self.completed}"
            extra_str = f" | {extra}" if extra else ""
            print(
                f"[{self.stage}] {frac} | {rate:.2f} it/s | elapsed {elapsed:.1f}s{eta_str}{extra_str}",
                flush=True,
            )
        return dur

    def summary(self) -> dict[str, Any]:
        """Return structured timing and anomaly counts for the stage."""
        return {
            "stage": self.stage,
            "completed": self.completed,
            "total": self.total,
            "elapsed_s": round(time.monotonic() - self.stage_start, 3),
            "slow_items": list(self.slow_items),
            "timed_out_items": list(self.timed_out_items),
        }
