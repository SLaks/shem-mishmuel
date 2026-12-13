#!/usr/bin/env python3
"""
Reusable `run_workflow` fan-out driver for homogeneous Shem MiShmuel worker waves.

Invoke via `run_workflow(ScriptPath=".agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py", Args={...})`
so large batch waves (`split`, `option_c`, `parallel`, `parallel_blind_s1`, `parallel_blind_s2`,
`blind`, `vague_author`, `vague_blind`, `typo_triage`, `typo_blind`, `rtbatch`) wake the
coordinator ONCE per wave instead of once per worker completion.

Expected `Args` keys:
  stage           Human-readable stage label for workflow phase UI
  batches_dir     Directory containing input batch JSON files
  out_dir         Directory where workers write validated output JSON files
  batch_glob      Glob inside `batches_dir` (e.g. "batch_full_*.json")
  out_prefix      Output filename prefix (e.g. "authored", "pbverdict_s1", "pbverdict_s2", "tverdict")
  validate_kind   `scripts/validate_batch.py --kind` value (pass "" to skip flag substitution)
  prompt_template Prompt template supporting `{IN_FILE}`, `{OUT_FILE}`, and `{VALIDATE_KIND}`
  model           Optional: "inherit" (default), "flash", "flash_lite", or "pro"
  type_name       Optional: worker subagent type (default "self")
  chunk_size      Optional: max concurrent workers per wave (default 15)
  skip_existing   Optional: skip batches whose non-empty output file already exists (default True)
  strip_prefix    Optional: explicit input filename prefix to strip before `_<suffix>`
  workspace       Optional: "inherit" (default), "share", or "branch"
  worker_timeout_s Optional: per-worker wall-clock cap in seconds (default 420; <=0 disables)
  run_dir         Optional: run directory where `red_flag_pause.json` is written on mid-wave pause
  fail_pause_threshold Optional: chunk failure count threshold to pause wave (default 2; <=0 disables)
  verify_output_exists Optional: verify `ok` workers wrote valid non-empty JSON on disk (default False)
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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


def map_batch_to_out_file(
    batch_path: Path,
    out_dir: Path,
    out_prefix: str,
    strip_prefix: str | None = None,
) -> Path:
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
    step = max(1, int(chunk_size))
    return [items[i : i + step] for i in range(0, len(items), step)]


_WAVE_ID_RE = re.compile(r"\b(?:batch[^\s:,]*|[a-z]+-\d{4}-\d{2}|(?:pb|tb|srb)-\d+|typo-\d+|rt_\d+)\b")
_WAVE_NUM_RE = re.compile(r"\b\d+\b")


def _normalize_worker_error(msg: str) -> str:
    txt = " ".join((msg or "").split())
    if not txt:
        return "unknown_worker_error"
    txt = _WAVE_ID_RE.sub("<ID>", txt)
    txt = _WAVE_NUM_RE.sub("<N>", txt)
    return txt[:180]


def _detect_wave_red_flags(
    chunk_results: list[dict[str, Any]],
    all_results: list[dict[str, Any]],
    fail_pause_threshold: int,
) -> list[dict[str, Any]]:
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
            sig = f"{st}:{_normalize_worker_error(str(r.get('error') or st))}"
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


def _write_wave_pause_report(
    run_dir: Path,
    stage: str,
    flags: list[dict[str, Any]],
    remaining_batches: list[str],
    completed_chunks: int,
    total_chunks: int,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    report_path = run_dir / "red_flag_pause.json"
    tmp_path = run_dir / f".red_flag_pause.{os.getpid()}.tmp"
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
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, report_path)
    return report_path


async def _execute_wave() -> None:
    cfg = dict(args or {})
    stage = str(cfg.get("stage") or "batch_wave")
    batches_dir = Path(str(cfg["batches_dir"]))
    out_dir = Path(str(cfg["out_dir"]))
    batch_glob = str(cfg.get("batch_glob") or "*.json")
    out_prefix = str(cfg["out_prefix"])
    validate_kind = str(cfg.get("validate_kind") or "")
    prompt_template = str(cfg["prompt_template"])
    model = str(cfg.get("model") or "inherit")
    type_name = str(cfg.get("type_name") or "self")
    chunk_size = max(1, int(cfg.get("chunk_size") or 15))
    skip_existing = bool(cfg.get("skip_existing", True))
    strip_prefix = str(cfg["strip_prefix"]) if cfg.get("strip_prefix") else None
    workspace = str(cfg.get("workspace") or "inherit")
    raw_timeout = cfg.get("worker_timeout_s")
    worker_timeout_s = 420.0 if raw_timeout in (None, "") else float(raw_timeout)
    run_dir = Path(str(cfg["run_dir"])) if cfg.get("run_dir") else None
    raw_fail_thresh = cfg.get("fail_pause_threshold")
    fail_pause_threshold = 2 if raw_fail_thresh in (None, "") else int(raw_fail_thresh)
    verify_output_exists = bool(cfg.get("verify_output_exists", False))

    if not batches_dir.exists():
        raise FileNotFoundError(f"batches_dir not found: {batches_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    batch_files = [p for p in sorted(batches_dir.glob(batch_glob)) if p.is_file()]
    pending: list[tuple[int, Path, Path]] = []
    skipped = 0
    for idx, bpath in enumerate(batch_files, 1):
        opath = map_batch_to_out_file(bpath, out_dir, out_prefix, strip_prefix=strip_prefix)
        if skip_existing and opath.exists() and opath.stat().st_size > 2:
            try:
                json.loads(opath.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            else:
                skipped += 1
                continue
        pending.append((idx, bpath, opath))

    phase(f"{stage} ({len(pending)} pending, {skipped} skipped)")
    log(
        f"[{stage}] Discovered {len(batch_files)} batches; running {len(pending)} across waves of <= {chunk_size} (model={model}, type={type_name})."
    )
    if not pending:
        print(
            json.dumps(
                {
                    "stage": stage,
                    "total": len(batch_files),
                    "skipped": skipped,
                    "completed": 0,
                    "completed_chunks": 0,
                    "total_chunks": 0,
                    "paused_for_red_flags": False,
                    "red_flags": [],
                    "results": [],
                }
            )
        )
        return

    async def _run_one(item: tuple[int, Path, Path]) -> dict[str, Any]:
        idx, bpath, opath = item
        opath_posix = opath.as_posix()
        prompt = (
            prompt_template.replace("{IN_FILE}", bpath.as_posix())
            .replace("{OUT_FILE}", opath_posix)
            .replace("{VALIDATE_KIND}", validate_kind)
        )
        prompt += (
            "\n\nANTI-HANG RULE: Never invoke interactive pagers (always `git --no-pager`); "
            "pass `WaitMsBeforeAsync=10000` and `NotificationTimeoutSeconds=60` on shell commands; "
            "never spawn nested subagents or leave background tasks running.\n"
            "RED-FLAG RULE: If `<IN_FILE>` contains systematic/repeated structural errors across multiple items, "
            "do NOT invent placeholder outputs; instead call `finish` with "
            f'`{{"out_file": "{opath_posix}", "items": 0, "status": "red_flag", '
            '"error": "<brief root-cause summary>"}}`.\n'
            f"When `{opath_posix}` is written and verified, call `finish` with "
            f'`{{"out_file": "{opath_posix}", "items": <count>, "status": "ok"}}`.'
        )
        try:
            coro = agent(
                prompt=prompt,
                schema=RESULT_SCHEMA,
                role=f"{stage} {idx:02d}",
                type_name=type_name,
                workspace=workspace,
                model=model,
            )
            res = await asyncio.wait_for(coro, timeout=worker_timeout_s) if worker_timeout_s > 0 else await coro
            return dict(res or {"out_file": opath_posix, "status": "ok"})
        except TimeoutError:
            err_msg = f"Timed out after {worker_timeout_s:.0f}s"
            log(f"[{stage}] Batch {bpath.name} TIMED OUT after {worker_timeout_s:.0f}s")
            return {"out_file": opath_posix, "status": "timeout", "error": err_msg}
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            log(f"[{stage}] Batch {bpath.name} failed: {err_msg}")
            return {"out_file": opath_posix, "status": "error", "error": err_msg}

    chunks = chunk_list(pending, chunk_size)
    flat_results: list[dict[str, Any]] = []
    for chunk_idx, chunk in enumerate(chunks, 1):
        res_chunk = await parallel(chunk, _run_one)
        if verify_output_exists:
            for row in res_chunk:
                if row.get("status") == "ok":
                    out_p = Path(str(row.get("out_file") or ""))
                    valid_file = False
                    if out_p.exists() and out_p.stat().st_size > 2:
                        try:
                            json.loads(out_p.read_text(encoding="utf-8"))
                            valid_file = True
                        except (OSError, ValueError):
                            valid_file = False
                    if not valid_file:
                        row["status"] = "missing_output"
                        row["error"] = "Worker reported ok but output file is missing or invalid JSON"

        flat_results.extend(res_chunk)
        flags = _detect_wave_red_flags(res_chunk, flat_results, fail_pause_threshold)
        if flags:
            remaining_batches = [bpath.as_posix() for rem_chunk in chunks[chunk_idx:] for _, bpath, _ in rem_chunk]
            if run_dir is not None:
                _write_wave_pause_report(run_dir, stage, flags, remaining_batches, chunk_idx, len(chunks))
            log(
                f"[{stage}] RED FLAG PAUSE after chunk {chunk_idx}/{len(chunks)}: "
                f"{flags[0]['message']} ({len(remaining_batches)} remaining batch(es) halted)."
            )
            print(
                json.dumps(
                    {
                        "stage": stage,
                        "total": len(batch_files),
                        "skipped": skipped,
                        "completed": len(flat_results),
                        "completed_chunks": chunk_idx,
                        "total_chunks": len(chunks),
                        "paused_for_red_flags": True,
                        "red_flags": flags,
                        "remaining_batches": remaining_batches,
                        "results": flat_results,
                    },
                    ensure_ascii=False,
                )
            )
            return

    log(f"[{stage}] Completed {len(flat_results)}/{len(pending)} pending batch(es).")
    print(
        json.dumps(
            {
                "stage": stage,
                "total": len(batch_files),
                "skipped": skipped,
                "completed": len(flat_results),
                "completed_chunks": len(chunks),
                "total_chunks": len(chunks),
                "paused_for_red_flags": False,
                "red_flags": [],
                "results": flat_results,
            },
            ensure_ascii=False,
        )
    )


await _execute_wave()
