"""Logging helpers: module loggers, `pipeline_issues.jsonl` recording, and skip counters.

`record_pipeline_issue` appends one JSON object per line to
`local_db/logs/pipeline_issues.jsonl` (override with `log_path=`), so silent fallbacks
(`except Exception: continue`) become countable, auditable anomalies.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = ["DEFAULT_ISSUES_PATH", "get_logger", "record_pipeline_issue", "SkipCounter"]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ISSUES_PATH = ROOT / "local_db" / "logs" / "pipeline_issues.jsonl"

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_WRITE_LOCK = threading.Lock()


def get_logger(name: str) -> logging.Logger:
    """Return a logger with a single stderr handler (idempotent). Level from `SM_LOG_LEVEL` (default INFO)."""
    logger = logging.getLogger(name)
    if not any(h.get_name() == "smlib_stderr" for h in logger.handlers):
        handler = logging.StreamHandler(stream=sys.stderr)
        handler.set_name("smlib_stderr")
        handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        logger.addHandler(handler)
        level_name = os.environ.get("SM_LOG_LEVEL", "INFO").upper()
        logger.setLevel(getattr(logging, level_name, logging.INFO))
        logger.propagate = False
    return logger


def record_pipeline_issue(
    stage: str,
    code: str,
    message: str,
    *,
    log_path: str | os.PathLike[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Append an issue record to the pipeline issues JSONL log and return the record.

    Record keys: `ts` (UTC ISO-8601), `stage`, `code`, `message`, `issue_type`, `severity`,
    plus any `extra` kwargs (non-JSON-serializable values are stringified).
    Honors `SM_ISSUES_LOG_PATH` when `log_path is None`.
    """
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    record: dict[str, Any] = {
        "ts": now_iso,
        "logged_at": now_iso,
        "stage": str(stage),
        "code": str(code),
        "issue_type": str(extra.get("issue_type") or code),
        "severity": str(extra.get("severity") or "investigate"),
        "message": str(message),
    }
    for k, v in extra.items():
        if k in ("issue_type", "severity"):
            continue
        out_k = f"extra_{k}" if k in record else k
        record[out_k] = v
    env_override = os.environ.get("SM_ISSUES_LOG_PATH", "").strip()
    path = Path(log_path) if log_path is not None else (Path(env_override) if env_override else DEFAULT_ISSUES_PATH)
    line = json.dumps(record, ensure_ascii=False, default=str)
    from .io import file_lock

    with _WRITE_LOCK, file_lock(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="") as fh:
            fh.write(line + "\n")
    return record


class SkipCounter:
    """Thread-safe counter of skipped items grouped by reason.

    Usage:
        skips = SkipCounter("index_external", logger=log)
        ...
        except json.JSONDecodeError:
            skips.add("bad_json", example=str(path))
        ...
        skips.log_summary()
        skips.flush(stage="index_external")   # writes one pipeline issue if anything was skipped
    """

    def __init__(self, name: str, *, logger: logging.Logger | None = None, max_examples: int = 5) -> None:
        self.name = name
        self.logger = logger or get_logger(f"smlib.skips.{name}")
        self.max_examples = max(0, int(max_examples))
        self.counts: Counter[str] = Counter()
        self.examples: dict[str, list[str]] = {}
        self._lock = threading.Lock()

    def add(self, reason: str, *, example: str | None = None, n: int = 1) -> None:
        with self._lock:
            self.counts[reason] += n
            if example is not None:
                bucket = self.examples.setdefault(reason, [])
                if len(bucket) < self.max_examples:
                    bucket.append(str(example))

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def __bool__(self) -> bool:
        return self.total > 0

    def _snapshot(self, *, reset: bool = False) -> dict[str, Any]:
        with self._lock:
            snap = {
                "name": self.name,
                "total": sum(self.counts.values()),
                "by_reason": dict(sorted(self.counts.items())),
                "examples": {k: list(v) for k, v in sorted(self.examples.items())},
            }
            if reset:
                self.counts.clear()
                self.examples.clear()
            return snap

    def summary(self) -> dict[str, Any]:
        return self._snapshot(reset=False)

    def log_summary(self, level: int = logging.WARNING) -> None:
        s = self._snapshot(reset=False)
        if not s["total"]:
            return
        parts = ", ".join(f"{k}={v}" for k, v in s["by_reason"].items())
        self.logger.log(level, "[%s] skipped %d item(s): %s", self.name, s["total"], parts)

    def flush(
        self,
        *,
        stage: str | None = None,
        code: str = "skipped_items",
        log_path: str | os.PathLike[str] | None = None,
        reset: bool = True,
    ) -> dict[str, Any] | None:
        """Write one pipeline issue summarizing skips (no-op when nothing was skipped)."""
        s = self._snapshot(reset=reset)
        if not s["total"]:
            return None
        return record_pipeline_issue(
            stage or self.name,
            code,
            f"{self.name}: skipped {s['total']} item(s)",
            log_path=log_path,
            by_reason=s["by_reason"],
            examples=s["examples"],
        )
