"""Stop-the-Line red-flag detection, loop circuit breakers, and pause reporting.

Detects clusters of similar errors, high failure/rejection rates, Canary decoy leaks,
skip clusters, and watchdog timeouts during corpus ingestion, worker waves, and stage
verification so imports pause immediately for root-cause investigation and repair.
"""

from __future__ import annotations

import os
import re
import threading
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .io import atomic_write_json
from .logging_utils import record_pipeline_issue

__all__ = [
    "EXIT_RED_FLAG_PAUSE",
    "RedFlagPauseError",
    "RedFlagThresholds",
    "DEFAULT_RED_FLAG_THRESHOLDS",
    "RedFlagReport",
    "CircuitBreaker",
    "normalize_error_signature",
    "evaluate_stage_red_flags",
    "write_red_flag_pause_report",
    "clear_red_flag_pause_report",
    "format_red_flag_banner",
]

EXIT_RED_FLAG_PAUSE = 4

_RECOMMENDED_ACTIONS: tuple[str, ...] = (
    "1. PAUSE: Stop the import immediately; do not blindly retry or pass --ack-red-flags.",
    "2. INVESTIGATE: Inspect the grouped error signatures and sample items in red_flag_pause.json and local_db/logs/INVESTIGATION_SUMMARY.md.",
    "3. FIX ROOT CAUSE: Repair the systemic bug in code, prompts, registries, or caches and add a regression test so it cannot recur.",
    "4. RERUN: Re-execute this pipeline task cleanly and confirm exit code 0.",
)

_ID_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b[a-z]+(?:-[a-z]+)*-\d{4}-\d{2}(?::seg\d+(?:@\d+)?)?\b"), "<MAAMAR_ID>"),
    (re.compile(r"\b(?:pb|tb|srb)-\d+\b"), "<BLIND_ID>"),
    (re.compile(r"\bsref-[^\s:,\]\)]+"), "<SREF_ID>"),
    (re.compile(r"\btypo-\d+\b"), "<TYPO_ID>"),
    (re.compile(r"\brt_\d+\b"), "<RT_ID>"),
    (re.compile(r"\bbatch[^\s:,\]\)]*"), "<BATCH>"),
)
_QUOTED_STR_RE = re.compile(r"(?:'[^']{3,}'|\"[^\"]{3,}\")")
_HEX_RE = re.compile(r"\b(?:0x[0-9a-fA-F]+|[0-9a-f]{8,})\b")
_NUM_RE = re.compile(r"(?:\b|(?<=_))\d+(?:\b|(?=_))")
_WS_RE = re.compile(r"\s+")


class RedFlagPauseError(RuntimeError):
    """Raised when a pipeline stage pauses due to systemic errors or red flags."""

    def __init__(self, report: RedFlagReport, *, report_path: Path | None = None) -> None:
        self.report = report
        self.report_path = report_path
        flags = ", ".join(str(f.get("kind", "red_flag")) for f in report.flags) or "red_flag"
        super().__init__(f"[{report.stage}] Red-flag pause triggered ({flags})")


@dataclass(frozen=True)
class RedFlagThresholds:
    """Numeric thresholds governing when a stage triggers a Stop-the-Line pause."""

    similar_error_min_count: int = 3
    failure_rate_min_count: int = 3
    failure_rate_threshold: float = 0.20
    consecutive_error_limit: int = 3
    skip_cluster_min_count: int = 3
    timeout_item_min_count: int = 2
    slow_item_min_count: int = 5
    high_rejection_rate: float = 0.85
    high_rejection_min_total: int = 10
    zero_accept_min_total: int = 5
    canary_nonzero_pause: bool = True


DEFAULT_RED_FLAG_THRESHOLDS = RedFlagThresholds()


@dataclass(frozen=True)
class RedFlagReport:
    """Structured diagnostic summary emitted when a pipeline stage detects red flags."""

    stage: str
    triggered: bool
    flags: tuple[dict[str, Any], ...]
    error_clusters: tuple[dict[str, Any], ...]
    metrics: dict[str, Any]
    recommended_actions: tuple[str, ...]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize the red-flag report into a JSON-compatible dictionary."""
        return {
            "stage": self.stage,
            "triggered": self.triggered,
            "created_at": self.created_at,
            "flags": [dict(f) for f in self.flags],
            "error_clusters": [dict(c) for c in self.error_clusters],
            "metrics": dict(self.metrics),
            "recommended_actions": list(self.recommended_actions),
        }


def normalize_error_signature(raw_msg: str) -> str:
    """Collapse item IDs, quoted payloads, and numeric literals into a canonical error signature."""
    text = _WS_RE.sub(" ", (raw_msg or "").strip())
    if not text:
        return ""
    for pat, repl in _ID_PATTERNS:
        text = pat.sub(repl, text)
    text = _QUOTED_STR_RE.sub("'<str>'", text)
    text = _HEX_RE.sub("<N>", text)
    text = _NUM_RE.sub("<N>", text)
    return _WS_RE.sub(" ", text).strip()


def _parse_error_entry(err: str | Mapping[str, Any]) -> tuple[str, str, str]:
    if isinstance(err, str):
        return ("error", err, "")
    reason = str(err.get("issue_type") or err.get("code") or err.get("reason") or "error")
    detail = str(err.get("detail") or err.get("message") or err.get("error") or reason)
    target_id = str(err.get("target_id") or err.get("item_id") or "")
    return (reason, detail, target_id)


def evaluate_stage_red_flags(
    stage: str,
    *,
    errors: Sequence[str | Mapping[str, Any]] = (),
    total_items: int | None = None,
    accepted_count: int | None = None,
    rejected_count: int | None = None,
    canary_false_accepts: int = 0,
    canary_total: int = 0,
    skip_summary: Mapping[str, Any] | None = None,
    watchdog_summary: Mapping[str, Any] | None = None,
    extra_flags: Sequence[Mapping[str, Any]] = (),
    thresholds: RedFlagThresholds = DEFAULT_RED_FLAG_THRESHOLDS,
) -> RedFlagReport:
    """Analyze stage errors, rates, skips, Canary outcomes, and watchdog metrics for red flags."""
    cluster_counts: dict[tuple[str, str], int] = defaultdict(int)
    cluster_examples: dict[tuple[str, str], list[str]] = defaultdict(list)
    for err in errors:
        reason, detail, target_id = _parse_error_entry(err)
        sig = normalize_error_signature(detail)
        key = (reason, sig)
        cluster_counts[key] += 1
        ex_list = cluster_examples[key]
        if len(ex_list) < 5:
            sample = f"{target_id}: {detail}" if target_id else detail
            ex_list.append(sample)

    sorted_clusters: list[tuple[str, str, int, list[str]]] = sorted(
        (
            (reason, sig, count, list(cluster_examples[(reason, sig)]))
            for (reason, sig), count in cluster_counts.items()
        ),
        key=lambda item: (-item[2], item[0], item[1]),
    )
    error_clusters = tuple(
        {
            "reason": reason,
            "signature": sig,
            "count": count,
            "examples": examples,
        }
        for reason, sig, count, examples in sorted_clusters
    )

    flags: list[dict[str, Any]] = [
        {
            "kind": "similar_error_cluster",
            "reason": reason,
            "signature": sig,
            "count": count,
            "examples": list(examples),
            "message": f"{count} similar '{reason}' error(s) matching '{sig}'",
        }
        for reason, sig, count, examples in sorted_clusters
        if count >= thresholds.similar_error_min_count
    ]

    error_count = len(errors)
    if (
        total_items is not None
        and total_items > 0
        and error_count >= thresholds.failure_rate_min_count
        and (error_count / total_items) >= thresholds.failure_rate_threshold
    ):
        rate = error_count / total_items
        flags.append(
            {
                "kind": "high_failure_rate",
                "error_count": error_count,
                "total_items": total_items,
                "rate": round(rate, 4),
                "message": f"High stage failure rate: {error_count}/{total_items} ({rate:.1%})",
            }
        )

    if accepted_count is not None and rejected_count is not None:
        decided = accepted_count + rejected_count
        if decided >= thresholds.high_rejection_min_total:
            rej_rate = rejected_count / decided
            if rej_rate >= thresholds.high_rejection_rate:
                flags.append(
                    {
                        "kind": "high_rejection_rate",
                        "accepted_count": accepted_count,
                        "rejected_count": rejected_count,
                        "decided": decided,
                        "rate": round(rej_rate, 4),
                        "message": f"High blind rejection rate: {rejected_count}/{decided} ({rej_rate:.1%})",
                    }
                )
        if accepted_count == 0 and rejected_count >= thresholds.zero_accept_min_total:
            flags.append(
                {
                    "kind": "zero_accepted_items",
                    "accepted_count": accepted_count,
                    "rejected_count": rejected_count,
                    "message": f"Zero items accepted across {rejected_count} evaluated item(s)",
                }
            )

    if thresholds.canary_nonzero_pause and canary_false_accepts > 0:
        fa_rate = (canary_false_accepts / canary_total) if canary_total > 0 else 1.0
        flags.append(
            {
                "kind": "canary_false_accepts",
                "canary_false_accepts": canary_false_accepts,
                "canary_total": canary_total,
                "rate": round(fa_rate, 6),
                "message": f"Canary decoy false-accepts detected: {canary_false_accepts}/{canary_total} ({fa_rate:.2%})",
            }
        )

    if skip_summary:
        by_reason = skip_summary.get("by_reason") or {}
        skip_examples = skip_summary.get("examples") or {}
        for reason, cnt_raw in sorted(by_reason.items()):
            cnt = int(cnt_raw)
            if cnt >= thresholds.skip_cluster_min_count:
                flags.append(
                    {
                        "kind": "skip_cluster",
                        "reason": str(reason),
                        "count": cnt,
                        "examples": list(skip_examples.get(reason, []))[:5],
                        "message": f"{cnt} skipped item(s) due to '{reason}'",
                    }
                )

    if watchdog_summary:
        timed_out = list(watchdog_summary.get("timed_out_items") or ())
        if len(timed_out) >= thresholds.timeout_item_min_count:
            flags.append(
                {
                    "kind": "watchdog_timeouts",
                    "count": len(timed_out),
                    "examples": [str(x) for x in timed_out[:5]],
                    "message": f"{len(timed_out)} item(s) hit watchdog timeout deadline",
                }
            )
        slow_items = list(watchdog_summary.get("slow_items") or ())
        if len(slow_items) >= thresholds.slow_item_min_count:
            flags.append(
                {
                    "kind": "watchdog_slow_items",
                    "count": len(slow_items),
                    "examples": [str(x) for x in slow_items[:5]],
                    "message": f"{len(slow_items)} slow item(s) exceeded watchdog warning threshold",
                }
            )

    flags.extend(dict(ef) for ef in extra_flags)

    metrics: dict[str, Any] = {
        "error_count": error_count,
        "cluster_count": len(error_clusters),
        "total_items": total_items,
        "accepted_count": accepted_count,
        "rejected_count": rejected_count,
        "canary_false_accepts": canary_false_accepts,
        "canary_total": canary_total,
    }
    if skip_summary:
        metrics["skip_total"] = int(skip_summary.get("total") or 0)

    return RedFlagReport(
        stage=stage,
        triggered=bool(flags),
        flags=tuple(flags),
        error_clusters=error_clusters,
        metrics=metrics,
        recommended_actions=_RECOMMENDED_ACTIONS,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


class CircuitBreaker:
    """Thread-safe loop guard that trips on consecutive failures or similar-error clusters."""

    def __init__(self, thresholds: RedFlagThresholds = DEFAULT_RED_FLAG_THRESHOLDS) -> None:
        self.thresholds = thresholds
        self._lock = threading.Lock()
        self._consecutive_errors = 0
        self._cluster_counts: dict[tuple[str, str], int] = defaultdict(int)
        self._cluster_examples: dict[tuple[str, str], list[str]] = defaultdict(list)
        self._errors: list[dict[str, Any]] = []
        self._tripped_flag: dict[str, Any] | None = None

    @property
    def triggered(self) -> bool:
        """Return True once the circuit breaker has tripped."""
        with self._lock:
            return self._tripped_flag is not None

    @property
    def tripped_flag(self) -> dict[str, Any] | None:
        """Return a copy of the triggering flag payload if tripped, else None."""
        with self._lock:
            return dict(self._tripped_flag) if self._tripped_flag is not None else None

    def record_success(self) -> None:
        """Reset the consecutive failure counter after a successful item."""
        with self._lock:
            self._consecutive_errors = 0

    def record_error(self, reason: str, *, item_id: str = "", detail: str = "") -> dict[str, Any] | None:
        """Record an item error and return the tripping flag if a threshold was crossed."""
        detail_txt = detail or reason
        sig = normalize_error_signature(detail_txt)
        key = (reason, sig)
        sample = f"{item_id}: {detail_txt}" if item_id else detail_txt

        with self._lock:
            self._consecutive_errors += 1
            self._cluster_counts[key] += 1
            if len(self._cluster_examples[key]) < 5:
                self._cluster_examples[key].append(sample)
            self._errors.append({"reason": reason, "target_id": item_id, "detail": detail_txt})

            if self._tripped_flag is None:
                cluster_cnt = self._cluster_counts[key]
                if self._consecutive_errors >= self.thresholds.consecutive_error_limit:
                    self._tripped_flag = {
                        "kind": "consecutive_errors_circuit_breaker",
                        "reason": reason,
                        "signature": sig,
                        "consecutive_errors": self._consecutive_errors,
                        "examples": list(self._cluster_examples[key]),
                        "message": (
                            f"Circuit breaker tripped after {self._consecutive_errors} consecutive error(s) "
                            f"(latest reason='{reason}')"
                        ),
                    }
                elif cluster_cnt >= self.thresholds.similar_error_min_count:
                    self._tripped_flag = {
                        "kind": "similar_error_circuit_breaker",
                        "reason": reason,
                        "signature": sig,
                        "count": cluster_cnt,
                        "examples": list(self._cluster_examples[key]),
                        "message": (
                            f"Circuit breaker tripped after {cluster_cnt} similar '{reason}' error(s) matching '{sig}'"
                        ),
                    }
            return dict(self._tripped_flag) if self._tripped_flag is not None else None

    def to_report(self, stage: str, *, total_items: int | None = None) -> RedFlagReport:
        """Build a `RedFlagReport` from all errors recorded so far."""
        with self._lock:
            errs = list(self._errors)
            extra = [dict(self._tripped_flag)] if self._tripped_flag is not None else []
        return evaluate_stage_red_flags(
            stage,
            errors=errs,
            total_items=total_items,
            extra_flags=extra,
            thresholds=self.thresholds,
        )


def write_red_flag_pause_report(
    report: RedFlagReport,
    *,
    run_dir: str | os.PathLike[str] | None = None,
    log_path: str | os.PathLike[str] | None = None,
    log_issue: bool = True,
) -> Path | None:
    """Atomically write `<run_dir>/red_flag_pause.json` and log a `red_flag_pause` pipeline issue."""
    report_path: Path | None = None
    if run_dir is not None:
        report_path = Path(run_dir) / "red_flag_pause.json"
        atomic_write_json(report_path, report.to_dict(), indent=2)
    if log_issue:
        flag_kinds = ", ".join(str(f.get("kind", "red_flag")) for f in report.flags) or "red_flag"
        record_pipeline_issue(
            report.stage,
            "red_flag_pause",
            f"Red-flag pause in {report.stage}: {flag_kinds}",
            log_path=log_path,
            issue_type="red_flag_pause",
            severity="red_flag_pause",
            target_id=report.stage,
            detail=report.flags[0].get("message", flag_kinds) if report.flags else flag_kinds,
            flags=[dict(f) for f in report.flags],
            report_path=str(report_path) if report_path else None,
            dedup_key=f"{report.stage}:red_flag_pause:{flag_kinds}",
        )
    return report_path


def clear_red_flag_pause_report(run_dir: str | os.PathLike[str] | None) -> None:
    """Remove any stale `red_flag_pause.json` from `run_dir` after a clean rerun."""
    if run_dir is None:
        return
    report_path = Path(run_dir) / "red_flag_pause.json"
    try:
        report_path.unlink(missing_ok=True)
    except OSError:
        pass


def format_red_flag_banner(report: RedFlagReport, *, report_path: Path | None = None) -> str:
    """Render a clear terminal banner detailing red flags and Pause -> Investigate -> Fix -> Rerun steps."""
    lines = [
        "=" * 72,
        f"RED-FLAG PAUSE TRIGGERED IN STAGE: {report.stage}",
        "=" * 72,
        "Triggered Red Flags:",
    ]
    for flag in report.flags:
        msg = flag.get("message") or flag.get("kind") or "red_flag"
        lines.append(f"  - [{flag.get('kind', 'red_flag')}] {msg}")
        lines.extend(f"      sample: {ex}" for ex in list(flag.get("examples") or ())[:3])
    if report.error_clusters:
        lines.append("Top Error Clusters:")
        lines.extend(f"  - {cl['count']}x [{cl['reason']}] {cl['signature']}" for cl in report.error_clusters[:3])
    if report_path is not None:
        lines.append(f"Report written: {report_path}")
    lines.append("Required Next Steps:")
    lines.extend(f"  {action}" for action in report.recommended_actions)
    lines.append("=" * 72)
    return "\n".join(lines)
