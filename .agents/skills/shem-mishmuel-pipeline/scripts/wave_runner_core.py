"""Pure wave planning, prompt rendering, and red-flag detection for `run_batch_wave.py`."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parents[4] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from smlib.io import atomic_write_json

RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "out_file": {"type": "string"},
        "items": {"type": "integer"},
        "status": {"type": "string"},
        "error": {"type": "string"},
    },
    "required": ["out_file", "status"],
}

_WAVE_ID_RE = re.compile(r"\b(?:batch[^\s:,]*|[a-z]+-\d{4}-\d{2}|(?:pb|tb|srb)-\d+|typo-\d+|rt_\d+)\b")
_WAVE_NUM_RE = re.compile(r"\b\d+\b")


@dataclass(frozen=True, slots=True)
class WaveConfig:
    """Validated runtime configuration for a homogeneous worker wave."""

    stage: str
    batches_dir: Path
    out_dir: Path
    batch_glob: str
    out_prefix: str
    validate_kind: str
    prompt_template: str
    model: str
    type_name: str
    chunk_size: int
    skip_existing: bool
    strip_prefix: str | None
    workspace: str
    worker_timeout_s: float
    run_dir: Path | None
    fail_pause_threshold: int


def parse_wave_config(raw: dict[str, Any] | None) -> WaveConfig:
    """Normalize workflow `args` into a validated `WaveConfig`."""
    cfg = dict(raw or {})
    raw_timeout = cfg.get("worker_timeout_s")
    raw_fail_thresh = cfg.get("fail_pause_threshold")
    return WaveConfig(
        stage=str(cfg.get("stage") or "batch_wave"),
        batches_dir=Path(str(cfg["batches_dir"])),
        out_dir=Path(str(cfg["out_dir"])),
        batch_glob=str(cfg.get("batch_glob") or "*.json"),
        out_prefix=str(cfg["out_prefix"]),
        validate_kind=str(cfg.get("validate_kind") or ""),
        prompt_template=str(cfg["prompt_template"]),
        model=str(cfg.get("model") or "inherit"),
        type_name=str(cfg.get("type_name") or "self"),
        chunk_size=max(1, int(cfg.get("chunk_size") or 15)),
        skip_existing=bool(cfg.get("skip_existing", True)),
        strip_prefix=str(cfg["strip_prefix"]) if cfg.get("strip_prefix") else None,
        workspace=str(cfg.get("workspace") or "inherit"),
        worker_timeout_s=420.0 if raw_timeout in (None, "") else float(raw_timeout),
        run_dir=Path(str(cfg["run_dir"])) if cfg.get("run_dir") else None,
        fail_pause_threshold=max(1, 2 if raw_fail_thresh in (None, "") else int(raw_fail_thresh)),
    )


def map_batch_to_out_file(
    batch_path: Path,
    out_dir: Path,
    out_prefix: str,
    strip_prefix: str | None = None,
) -> Path:
    """Map an input batch path like `pbbatch_s2_03.json` to `pbverdict_s2_03.json`."""
    stem = batch_path.stem
    pref = strip_prefix.rstrip("_") if strip_prefix else stem.split("_", 1)[0]
    if stem.startswith(pref + "_"):
        suffix = stem[len(pref) + 1 :]
    elif "_" in stem:
        suffix = stem.split("_", 1)[1]
    else:
        suffix = stem

    clean_out = out_prefix.rstrip("_")
    if "_" in clean_out:
        tag = clean_out.rsplit("_", 1)[1]
        if suffix.startswith(tag + "_"):
            suffix = suffix[len(tag) + 1 :]
    return out_dir / f"{clean_out}_{suffix}.json"


def chunk_list(items: list[Any], chunk_size: int) -> list[list[Any]]:
    """Split `items` into bounded wave chunks of at most `chunk_size` entries."""
    step = max(1, int(chunk_size))
    return [items[i : i + step] for i in range(0, len(items), step)]


def is_valid_json_output(out_path: Path) -> bool:
    """Return True if `out_path` exists, is non-trivial, and parses as JSON."""
    if not out_path.exists() or out_path.stat().st_size <= 2:
        return False
    try:
        json.loads(out_path.read_text(encoding="utf-8"))
        return True
    except (OSError, ValueError):
        return False


def plan_pending_batches(cfg: WaveConfig) -> tuple[list[Path], list[tuple[int, Path, Path]], int]:
    """Discover batch files and partition them into pending items vs skipped valid outputs."""
    if not cfg.batches_dir.exists():
        raise FileNotFoundError(f"batches_dir not found: {cfg.batches_dir}")
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    batch_files = [p for p in sorted(cfg.batches_dir.glob(cfg.batch_glob)) if p.is_file()]
    pending: list[tuple[int, Path, Path]] = []
    skipped = 0
    for idx, bpath in enumerate(batch_files, 1):
        opath = map_batch_to_out_file(bpath, cfg.out_dir, cfg.out_prefix, strip_prefix=cfg.strip_prefix)
        if cfg.skip_existing and is_valid_json_output(opath):
            skipped += 1
            continue
        pending.append((idx, bpath, opath))
    return batch_files, pending, skipped


def render_worker_prompt(prompt_template: str, bpath: Path, opath: Path, validate_kind: str) -> str:
    """Substitute batch placeholders and append mandatory anti-hang and red-flag instructions."""
    opath_posix = opath.as_posix()
    prompt = (
        prompt_template.replace("{IN_FILE}", bpath.as_posix())
        .replace("{OUT_FILE}", opath_posix)
        .replace("{VALIDATE_KIND}", validate_kind)
    )
    return (
        prompt + "\n\nANTI-HANG RULE: Never invoke interactive pagers (always `git --no-pager`); "
        "pass `WaitMsBeforeAsync=10000` and `NotificationTimeoutSeconds=60` on shell commands; "
        "never spawn nested subagents or leave background tasks running.\n"
        "RED-FLAG RULE: If `<IN_FILE>` contains systematic/repeated structural errors across multiple items, "
        "do NOT invent placeholder outputs; instead call `finish` with "
        f'`{{"out_file": "{opath_posix}", "items": 0, "status": "red_flag", '
        '"error": "<brief root-cause summary>"}}`.\n'
        f"When `{opath_posix}` is written and verified, call `finish` with "
        f'`{{"out_file": "{opath_posix}", "items": <count>, "status": "ok"}}`.'
    )


def normalize_worker_error(msg: str) -> str:
    """Normalize variable IDs and numbers out of worker error messages for clustering."""
    txt = " ".join((msg or "").split())
    if not txt:
        return "unknown_worker_error"
    txt = _WAVE_ID_RE.sub("<ID>", txt)
    txt = _WAVE_NUM_RE.sub("<N>", txt)
    return txt[:180]


def detect_wave_red_flags(
    chunk_results: list[dict[str, Any]],
    all_results: list[dict[str, Any]],
    fail_pause_threshold: int,
) -> list[dict[str, Any]]:
    """Detect explicit worker red-flags, chunk failure clusters, and recurring error signatures."""
    flags: list[dict[str, Any]] = []
    explicit_rf = [r for r in chunk_results if r.get("status") == "red_flag"]
    if explicit_rf:
        flags.append(
            {
                "kind": "worker_reported_red_flag",
                "count": len(explicit_rf),
                "examples": [f"{r.get('out_file')}: {r.get('error') or 'red_flag'}" for r in explicit_rf[:5]],
                "message": f"{len(explicit_rf)} worker(s) explicitly reported a systemic red_flag",
            }
        )

    if fail_pause_threshold > 0:
        chunk_failures = [r for r in chunk_results if r.get("status") not in ("ok", "red_flag")]
        if len(chunk_failures) >= fail_pause_threshold:
            flags.append(
                {
                    "kind": "chunk_failure_cluster",
                    "count": len(chunk_failures),
                    "threshold": fail_pause_threshold,
                    "examples": [
                        f"{r.get('out_file')}: [{r.get('status')}] {r.get('error') or ''}".strip()
                        for r in chunk_failures[:5]
                    ],
                    "message": (
                        f"{len(chunk_failures)} worker failure(s) in a single chunk (threshold={fail_pause_threshold})"
                    ),
                }
            )

        sig_threshold = max(3, fail_pause_threshold)
        sig_counts: Counter[str] = Counter()
        sig_examples: dict[str, list[str]] = {}
        for r in all_results:
            st = str(r.get("status") or "")
            if st == "ok":
                continue
            sig = f"{st}:{normalize_worker_error(str(r.get('error') or st))}"
            sig_counts[sig] += 1
            bucket = sig_examples.setdefault(sig, [])
            if len(bucket) < 5:
                bucket.append(f"{r.get('out_file')}: {r.get('error') or st}")
        for sig, cnt in sorted(sig_counts.items()):
            if cnt >= sig_threshold:
                flags.append(
                    {
                        "kind": "cumulative_similar_worker_errors",
                        "signature": sig,
                        "count": cnt,
                        "examples": sig_examples[sig],
                        "message": f"{cnt} cumulative similar worker failure(s) matching '{sig}'",
                    }
                )
    return flags


def write_wave_pause_report(
    run_dir: Path,
    stage: str,
    flags: list[dict[str, Any]],
    remaining_batches: list[str],
    completed_chunks: int,
    total_chunks: int,
) -> Path:
    """Atomically write `red_flag_pause.json` inside `run_dir` when a wave pauses."""
    run_dir.mkdir(parents=True, exist_ok=True)
    report_path = run_dir / "red_flag_pause.json"
    payload = {
        "stage": stage,
        "triggered": True,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "flags": flags,
        "remaining_batches": remaining_batches,
        "completed_chunks": completed_chunks,
        "total_chunks": total_chunks,
        "recommended_actions": [
            "1. PAUSE: Do not launch the remaining batch chunks.",
            "2. INVESTIGATE: Inspect red_flag_pause.json and the failing batch inputs/outputs.",
            "3. FIX ROOT CAUSE: Repair the systemic script, prompt, or input issue.",
            "4. RERUN: Re-run the stage after fixing the root cause.",
        ],
    }
    atomic_write_json(report_path, payload, indent=2)
    return report_path


def build_wave_summary(
    *,
    stage: str,
    total: int,
    skipped: int,
    results: list[dict[str, Any]],
    completed_chunks: int,
    total_chunks: int,
    paused_for_red_flags: bool,
    red_flags: list[dict[str, Any]],
    remaining_batches: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble the final JSON summary payload printed by `run_batch_wave.py`."""
    payload: dict[str, Any] = {
        "stage": stage,
        "total": total,
        "skipped": skipped,
        "completed": len(results),
        "completed_chunks": completed_chunks,
        "total_chunks": total_chunks,
        "paused_for_red_flags": paused_for_red_flags,
        "red_flags": red_flags,
        "results": results,
    }
    if remaining_batches is not None:
        payload["remaining_batches"] = remaining_batches
    return payload
