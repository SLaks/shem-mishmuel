"""
Adaptive Pipeline Learning Store CLI (`local_db/pipeline_learning.json`).

Supports reporting learned patterns and channel precision metrics across all 7
verification pipelines, ingesting historical Canary-verified typo runs, and
applying manual human `pin` / `revoke` overrides.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import detect_typos as dt
from smlib.adaptive_learning import (
    DEFAULT_LEARNING_PATH,
    PIPELINE_POLICIES,
    AdaptiveLearningStore,
    check_channel_precision_red_flags,
    record_typo_run_feedback,
    sync_rt_overrides_to_learning,
)
from smlib.adaptive_patterns import load_pattern_seed_registry, record_pattern_feedback
from smlib.paths import MAAMARIM_DIR, RT_OVERRIDES_PATH
from smlib.blind import enforce_canary_gate, gate, load_typed_verdicts_map
from smlib.io import ensure_utf8_stdio
from smlib.schemas import TypoBlindVerdict, TypoTriageVerdict


def ingest_typo_run(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
    max_canary_rate: float = 0.03,
) -> dict[str, Any]:
    """Verify Canary decoy gate for `run_dir` and record Stage 1+2 typo feedback."""
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    cand_path = dt.resolve_typo_candidates_path(run_dir)
    key_path = run_dir / "typo_blind_key.json"
    triage_dir = dt.resolve_typo_triage_authored_dir(run_dir)
    blind_dir = dt.resolve_typo_blind_verdicts_dir(run_dir)

    gate(cand_path.is_file(), "typo_learning_ingest", "missing_candidates", f"Missing {cand_path}")
    gate(triage_dir.is_dir(), "typo_learning_ingest", "missing_triage_dir", f"Missing {triage_dir}")
    gate(key_path.is_file(), "typo_learning_ingest", "missing_blind_key", f"Missing {key_path}")

    candidates = json.loads(cand_path.read_text(encoding="utf-8")).get("candidates", [])
    triage_verdicts = load_typed_verdicts_map(triage_dir, TypoTriageVerdict, pattern="tverdict_*.json", id_attr="tid")
    key_items = json.loads(key_path.read_text(encoding="utf-8")).get("items", [])

    if key_items:
        gate(blind_dir.is_dir(), "typo_learning_ingest", "missing_blind_dir", f"Missing {blind_dir}")
        blind_verdicts = load_typed_verdicts_map(blind_dir, TypoBlindVerdict, pattern="tbverdict_*.json")
        gate(
            all(it["bid"] in blind_verdicts for it in key_items),
            "typo_learning_ingest",
            "incomplete_blind_verdicts",
            f"Missing blind verdicts in {blind_dir} for {run_dir.name}",
        )
        total_decoys = sum(1 for it in key_items if it.get("is_canary"))
        false_accepts = sum(
            1 for it in key_items if it.get("is_canary") and blind_verdicts[it["bid"]].is_canary_false_accept
        )
        real_count = sum(1 for it in key_items if not it.get("is_canary"))
        canary_rate = enforce_canary_gate(
            total_decoys,
            false_accepts,
            min_decoys=1 if real_count > 0 else 0,
            max_rate=max_canary_rate,
            stage="typo_learning_ingest",
        )
    else:
        blind_verdicts = {}
        total_decoys = 0
        false_accepts = 0
        canary_rate = 0.0

    stats = AdaptiveLearningStore.locked_update(
        eff_learning_path,
        lambda store: record_typo_run_feedback(
            store,
            run_dir.name,
            candidates=candidates,
            triage_verdicts=triage_verdicts,
            blind_key_items=key_items,
            blind_verdicts=blind_verdicts,
            protected_geresh=dt.get_geresh_typo_watchlist(eff_learning_path),
        ),
    )
    return {
        "run_id": run_dir.name,
        "learning_path": str(eff_learning_path),
        "canary_total": total_decoys,
        "canary_false_accepts": false_accepts,
        "canary_false_accept_rate": round(canary_rate, 6),
        **stats,
    }


def format_report(store: AdaptiveLearningStore) -> str:
    """Format a concise human-readable report of learned rules and channel metrics."""
    rep = store.summary_report()
    lines = [
        f"Adaptive Pipeline Learning Store: {rep['path']}",
        f"Updated at: {rep.get('updated_at') or 'never'}",
        "",
    ]
    for pname, pinfo in rep["pipelines"].items():
        runs = pinfo.get("applied_runs") or []
        lists = pinfo.get("lists") or {}
        channels = pinfo.get("channels") or {}
        list_parts = [
            f"{ln}(promoted={c['promoted']}, pinned={c['pinned']}, observing={c['observing']}, revoked={c['revoked']})"
            for ln, c in lists.items()
        ]
        lines.append(f"[{pname}] applied_runs={len(runs)} {runs}")
        lines.extend(f"  - {lp}" for lp in list_parts)
        if channels:
            for ch_name, ch_rec in channels.items():
                acc = int(ch_rec.get("accepted", 0))
                nk = int(ch_rec.get("nikud_only", 0))
                rej = int(ch_rec.get("rejected", 0))
                tot = acc + nk + rej
                prec = ((acc + nk) / tot) if tot else 0.0
                lines.append(
                    f"  * channel {ch_name}: accepted={acc}, nikud_only={nk}, rejected={rej}, precision={prec:.1%}"
                )
    alerts = rep.get("drift_alerts") or []
    if alerts:
        lines.append("")
        lines.append(f"DRIFT ALERTS ({len(alerts)}):")
        lines.extend(
            f"  ! {al['pipeline']}/{al['channel']}: precision={al['precision']:.1%} ({al['positive']}/{al['total']} positive)"
            for al in alerts
        )
    else:
        lines.append("")
        lines.append("Drift alerts: none")
    return "\n".join(lines)


def _validate_pipeline_list(pipeline: str, list_name: str) -> None:
    if pipeline not in PIPELINE_POLICIES:
        raise ValueError(f"Unknown pipeline {pipeline!r}; valid: {sorted(PIPELINE_POLICIES)}")
    if list_name not in PIPELINE_POLICIES[pipeline]:
        raise ValueError(
            f"Unknown list {list_name!r} for pipeline {pipeline!r}; valid: {sorted(PIPELINE_POLICIES[pipeline])}"
        )


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Inspect and manage local_db/pipeline_learning.json")
    ap.add_argument("--learning-path", default=str(DEFAULT_LEARNING_PATH), help="Path to pipeline_learning.json")
    ap.add_argument("--report", action="store_true", help="Print adaptive learning status report")
    ap.add_argument("--json", action="store_true", help="Emit JSON output for --report / actions")
    ap.add_argument("--ingest-typo-run", default=None, help="Path to historical Canary-verified typo run dir")
    ap.add_argument("--pin", nargs=3, metavar=("PIPELINE", "LIST", "KEY"), help="Pin a key active permanently")
    ap.add_argument("--revoke", nargs=3, metavar=("PIPELINE", "LIST", "KEY"), help="Revoke a key permanently")
    ap.add_argument("--payload-json", default=None, help="Optional JSON object payload for --pin")
    ap.add_argument("--note", default="", help="Optional provenance note for --pin / --revoke")
    ap.add_argument(
        "--compact",
        action="store_true",
        help="Re-evaluate policies, prune zero-signal singletons, and save compact JSON",
    )
    ap.add_argument("--check-red-flags", action="store_true", help="Check channel precision collapse red-flag alerts")
    ap.add_argument(
        "--sync-rt-overrides", action="store_true", help="Sync validated RT contextual overrides into learning store"
    )
    ap.add_argument(
        "--record-pattern",
        nargs=3,
        metavar=("PATTERN_ID", "ACTION", "TOKEN"),
        help="Record add/suppress feedback for a declarative pattern_registry group",
    )
    ap.add_argument(
        "--source-id",
        default="cli_manual",
        help="Distinct source identifier for --record-pattern",
    )
    args = ap.parse_args(argv)

    lp = Path(args.learning_path)
    did = False
    out_payload: dict[str, Any] = {}

    if args.ingest_typo_run:
        did = True
        out_payload["ingest_typo_run"] = ingest_typo_run(
            Path(args.ingest_typo_run),
            learning_path=lp,
        )

    if args.pin:
        did = True
        pname, lname, key = args.pin
        _validate_pipeline_list(pname, lname)
        extra_payload = json.loads(args.payload_json) if args.payload_json else None
        if extra_payload is not None and not isinstance(extra_payload, dict):
            raise ValueError("--payload-json must decode to a JSON object")
        entry = AdaptiveLearningStore.locked_update(
            lp,
            lambda store: store.pin(pname, lname, key, payload=extra_payload, note=args.note),
        )
        out_payload["pin"] = {"pipeline": pname, "list": lname, "key": key, "entry": entry}

    if args.revoke:
        did = True
        pname, lname, key = args.revoke
        _validate_pipeline_list(pname, lname)
        entry = AdaptiveLearningStore.locked_update(
            lp,
            lambda store: store.revoke(pname, lname, key, note=args.note),
        )
        out_payload["revoke"] = {"pipeline": pname, "list": lname, "key": key, "entry": entry}

    if args.compact:
        did = True
        out_payload["compact"] = AdaptiveLearningStore.locked_update(
            lp,
            lambda store: store.compact_store(
                protected_keys_by_bucket={("typo", "known_good_geresh"): frozenset(dt.get_geresh_typo_watchlist(lp))}
            ),
        )

    if args.record_pattern:
        did = True
        pid, act, tok = args.record_pattern
        seed_reg = load_pattern_seed_registry().patterns
        if pid not in seed_reg:
            raise ValueError(f"Unknown pattern_id {pid!r}; valid: {sorted(seed_reg)}")
        if act not in ("add", "suppress"):
            raise ValueError(f"Invalid --record-pattern action {act!r}; expected 'add' or 'suppress'")
        rec_res = AdaptiveLearningStore.locked_update(
            lp,
            lambda store: record_pattern_feedback(
                store,
                pattern_id=pid,
                tokens=[tok],
                action=act,
                source_id=args.source_id,
                run_id="",
            ),
        )
        out_payload["record_pattern"] = {
            "pattern_id": pid,
            "action": act,
            "token": tok,
            "source_id": args.source_id,
            "entry": rec_res,
        }

    if args.sync_rt_overrides:
        did = True
        out_payload["sync_rt_overrides"] = AdaptiveLearningStore.locked_update(
            lp,
            lambda store: sync_rt_overrides_to_learning(RT_OVERRIDES_PATH, MAAMARIM_DIR, store),
        )

    if args.check_red_flags:
        did = True
        store_rf = AdaptiveLearningStore.load(lp)
        alerts = check_channel_precision_red_flags(store_rf)
        out_payload["red_flags"] = alerts
        if alerts and not args.json and not args.report:
            print("\n".join(alerts))
            return 4

    if args.report:
        did = True
        store = AdaptiveLearningStore.load(lp)
        if args.json:
            out_payload["report"] = store.summary_report()
        else:
            if out_payload:
                print(json.dumps(out_payload, ensure_ascii=False, indent=2))
            print(format_report(store))
            return 0

    if not did:
        ap.print_help()
        return 1

    if args.json or out_payload:
        print(json.dumps(out_payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
