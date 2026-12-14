#!/usr/bin/env python3
"""
Reusable `run_workflow` fan-out driver for homogeneous Shem MiShmuel worker waves.

Invoke via `run_workflow(ScriptPath=".agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py", Args={...})`
so large batch waves (`split`, `option_c`, `parallel`, `parallel_blind_s1`, `parallel_blind_s2`,
`blind`, `vague_author`, `vague_blind`, `typo_triage`, `typo_blind`, `rtbatch`) wake the
coordinator ONCE per wave instead of once per worker completion.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

_SCRIPT_FILE = globals().get("__file__")
_THIS_DIR = (
    Path(str(_SCRIPT_FILE)).resolve().parent
    if _SCRIPT_FILE
    else (Path.cwd() / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts").resolve()
)
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from wave_runner_core import (  # noqa: E402
    RESULT_SCHEMA,
    build_wave_summary,
    chunk_list,
    detect_wave_red_flags,
    is_valid_json_output,
    map_batch_to_out_file,
    parse_wave_config,
    plan_pending_batches,
    render_worker_prompt,
    write_wave_pause_report,
)

__all__ = ["RESULT_SCHEMA", "chunk_list", "map_batch_to_out_file"]


async def _execute_wave() -> None:
    cfg = parse_wave_config(globals().get("args"))
    batch_files, pending, skipped = plan_pending_batches(cfg)

    phase(f"{cfg.stage} ({len(pending)} pending, {skipped} skipped)")
    log(
        f"[{cfg.stage}] Discovered {len(batch_files)} batches; running {len(pending)} "
        f"across waves of <= {cfg.chunk_size} (model={cfg.model}, type={cfg.type_name})."
    )
    if not pending:
        print(
            json.dumps(
                build_wave_summary(
                    stage=cfg.stage,
                    total=len(batch_files),
                    skipped=skipped,
                    results=[],
                    completed_chunks=0,
                    total_chunks=0,
                    paused_for_red_flags=False,
                    red_flags=[],
                )
            )
        )
        return

    async def _run_one(item: tuple[int, Path, Path]) -> dict[str, Any]:
        idx, bpath, opath = item
        opath_posix = opath.as_posix()
        prompt = render_worker_prompt(cfg.prompt_template, bpath, opath, cfg.validate_kind)
        try:
            coro = agent(
                prompt=prompt,
                schema=RESULT_SCHEMA,
                role=f"{cfg.stage} {idx:02d}",
                type_name=cfg.type_name,
                workspace=cfg.workspace,
                model=cfg.model,
            )
            res = await asyncio.wait_for(coro, timeout=cfg.worker_timeout_s) if cfg.worker_timeout_s > 0 else await coro
            return dict(res or {"out_file": opath_posix, "status": "ok"})
        except TimeoutError:
            err_msg = f"Timed out after {cfg.worker_timeout_s:.0f}s"
            log(f"[{cfg.stage}] Batch {bpath.name} TIMED OUT after {cfg.worker_timeout_s:.0f}s")
            return {"out_file": opath_posix, "status": "timeout", "error": err_msg}
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            log(f"[{cfg.stage}] Batch {bpath.name} failed: {err_msg}")
            return {"out_file": opath_posix, "status": "error", "error": err_msg}

    chunks = chunk_list(pending, cfg.chunk_size)
    flat_results: list[dict[str, Any]] = []
    for chunk_idx, chunk in enumerate(chunks, 1):
        res_chunk = await parallel(chunk, _run_one)
        for row in res_chunk:
            if row.get("status") == "ok" and not is_valid_json_output(Path(str(row.get("out_file") or ""))):
                row["status"] = "missing_output"
                row["error"] = "Worker reported ok but output file is missing or invalid JSON"

        flat_results.extend(res_chunk)
        flags = detect_wave_red_flags(res_chunk, flat_results, cfg.fail_pause_threshold)
        if flags:
            remaining_batches = [bpath.as_posix() for rem_chunk in chunks[chunk_idx:] for _, bpath, _ in rem_chunk]
            if cfg.run_dir is not None:
                write_wave_pause_report(cfg.run_dir, cfg.stage, flags, remaining_batches, chunk_idx, len(chunks))
            log(
                f"[{cfg.stage}] RED FLAG PAUSE after chunk {chunk_idx}/{len(chunks)}: "
                f"{flags[0]['message']} ({len(remaining_batches)} remaining batch(es) halted)."
            )
            print(
                json.dumps(
                    build_wave_summary(
                        stage=cfg.stage,
                        total=len(batch_files),
                        skipped=skipped,
                        results=flat_results,
                        completed_chunks=chunk_idx,
                        total_chunks=len(chunks),
                        paused_for_red_flags=True,
                        red_flags=flags,
                        remaining_batches=remaining_batches,
                    ),
                    ensure_ascii=False,
                )
            )
            return

    log(f"[{cfg.stage}] Completed {len(flat_results)}/{len(pending)} pending batch(es).")
    print(
        json.dumps(
            build_wave_summary(
                stage=cfg.stage,
                total=len(batch_files),
                skipped=skipped,
                results=flat_results,
                completed_chunks=len(chunks),
                total_chunks=len(chunks),
                paused_for_red_flags=False,
                red_flags=[],
            ),
            ensure_ascii=False,
        )
    )


await _execute_wave()
