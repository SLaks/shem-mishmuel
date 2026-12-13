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
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "out_file": {"type": "string"},
        "items": {"type": "integer"},
        "status": {"type": "string"},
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
            json.dumps({"stage": stage, "total": len(batch_files), "skipped": skipped, "completed": 0, "results": []})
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
    chunk_results = await pipeline(chunks, lambda chunk: parallel(chunk, _run_one))
    flat_results = [row for chunk in chunk_results for row in chunk]
    log(f"[{stage}] Completed {len(flat_results)}/{len(pending)} pending batch(es).")
    print(
        json.dumps(
            {
                "stage": stage,
                "total": len(batch_files),
                "skipped": skipped,
                "completed": len(flat_results),
                "results": flat_results,
            },
            ensure_ascii=False,
        )
    )


await _execute_wave()
