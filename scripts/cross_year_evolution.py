#!/usr/bin/env python3
"""Cross-Year Chronological Evolution (`5670-5686`) Builder & Canary-Gated Blind CLI.

Usage:
  # Deterministically rebuild data/indexes/cross_year_matrix.json across all shards
  uv run python scripts/cross_year_evolution.py --build

  # Prepare Canary-seeded blind verification batches for cross-year evolution edges
  uv run python scripts/cross_year_evolution.py --prepare-blind --run-dir local_db/runs/<run>

  # Enforce Canary gate (min_decoys >= 1, < 3% false-accepts) and apply blind verdicts
  uv run python scripts/cross_year_evolution.py --apply --run-dir local_db/runs/<run>
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sys
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.batching import pack_batches
from smlib.blind import (
    clean_for_blind_llm,
    enforce_canary_gate,
    gate,
    inject_canary_decoys,
    load_typed_verdicts_map,
)
from smlib.cross_year import (
    DEFAULT_VERIFIED_CROSS_YEAR_EDGES_PATH,
    build_cross_year_matrix,
    load_verified_cross_year_edges,
    save_verified_cross_year_edges,
)
from smlib.hebrew_text import trim_word_boundary
from smlib.io import atomic_write_json, ensure_utf8_stdio, fast_loads, read_json
from smlib.logging_utils import get_logger
from smlib.schemas import (
    CrossYearBlindKeyEntry,
    CrossYearBlindVerdict,
    CrossYearEdge,
    CrossYearEvolutionKind,
    CrossYearMatrixDocument,
    load_corpus_shards,
    load_scoped_shards,
)

log = get_logger("cross_year_evolution")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
INDEXES_DIR = DATA_DIR / "indexes"
CROSS_YEAR_MATRIX_PATH = INDEXES_DIR / "cross_year_matrix.json"
MANIFEST_PATH = DATA_DIR / "manifest.json"
DEFAULT_VERIFIED_EDGES_FILENAME = "cross_year_verified_edges.json"

_BLIND_RELATIONS: frozenset[str] = frozenset(
    {"deepens_mechanism", "shifts_wartime_emphasis", "contrasts_earlier_year", "same_yesod"}
)


def _load_verified_edges(edges_path: Path | None) -> list[CrossYearEdge]:
    if edges_path is None or not edges_path.is_file():
        return []
    raw = read_json(edges_path)
    rows = raw.get("edges") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        return []
    return [CrossYearEdge.model_validate(item) for item in rows]


def _make_blind_packet_item(
    blind_id: str,
    src_doc: Mapping[str, Any],
    dst_doc: Mapping[str, Any],
    *,
    shared_refs: tuple[str, ...],
) -> dict[str, Any]:
    src_mavo_raw = src_doc.get("mavo")
    src_mavo: Mapping[str, Any] = src_mavo_raw if isinstance(src_mavo_raw, Mapping) else {}
    dst_mavo_raw = dst_doc.get("mavo")
    dst_mavo: Mapping[str, Any] = dst_mavo_raw if isinstance(dst_mavo_raw, Mapping) else {}
    src_cy_raw = src_mavo.get("core_yesod")
    src_cy: Mapping[str, Any] = src_cy_raw if isinstance(src_cy_raw, Mapping) else {}
    dst_cy_raw = dst_mavo.get("core_yesod")
    dst_cy: Mapping[str, Any] = dst_cy_raw if isinstance(dst_cy_raw, Mapping) else {}
    src_yr_raw = src_doc.get("year")
    src_yr: Mapping[str, Any] = src_yr_raw if isinstance(src_yr_raw, Mapping) else {}
    dst_yr_raw = dst_doc.get("year")
    dst_yr: Mapping[str, Any] = dst_yr_raw if isinstance(dst_yr_raw, Mapping) else {}
    return {
        "blind_id": blind_id,
        "earlier_year_num": int(src_yr.get("numeric") or 0),
        "earlier_era": str(src_yr.get("historical_era") or ""),
        "earlier_summary_he": clean_for_blind_llm(trim_word_boundary(str(src_mavo.get("summary_he") or ""), 220)),
        "earlier_yesod_he": clean_for_blind_llm(trim_word_boundary(str(src_cy.get("statement_he") or ""), 220)),
        "earlier_avodah_he": clean_for_blind_llm(
            trim_word_boundary(str(src_mavo.get("avodah_takeaway_he") or ""), 160)
        ),
        "later_year_num": int(dst_yr.get("numeric") or 0),
        "later_era": str(dst_yr.get("historical_era") or ""),
        "later_summary_he": clean_for_blind_llm(trim_word_boundary(str(dst_mavo.get("summary_he") or ""), 220)),
        "later_yesod_he": clean_for_blind_llm(trim_word_boundary(str(dst_cy.get("statement_he") or ""), 220)),
        "later_avodah_he": clean_for_blind_llm(trim_word_boundary(str(dst_mavo.get("avodah_takeaway_he") or ""), 160)),
        "shared_anchor_count": len(shared_refs),
        "allowed_relations": [
            "deepens_mechanism",
            "shifts_wartime_emphasis",
            "contrasts_earlier_year",
            "same_yesod",
            "unrelated",
        ],
    }


def prepare_cross_year_blind_batches(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    run_dir: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Build deterministic cross-year candidate pairs + hard-negative Canary decoys packed < 46,080 bytes."""
    rdir = Path(run_dir)
    out_dir = rdir / "cross_year_blind"
    matrix = build_cross_year_matrix(shard_docs)

    real_entries: list[tuple[CrossYearBlindKeyEntry, dict[str, Any]]] = []
    seen_pairs: set[tuple[str, str]] = set()
    pair_idx = 0
    for grp in matrix.groups:
        for row in grp.rows:
            for edge in row.evolution_edges:
                if edge.provenance != "deterministic":
                    continue
                pkey = (edge.from_maamar_id, edge.to_maamar_id)
                if pkey in seen_pairs:
                    continue
                if edge.from_maamar_id not in shard_docs or edge.to_maamar_id not in shard_docs:
                    continue
                seen_pairs.add(pkey)
                pair_idx += 1
                bid = f"cy_{pair_idx:04d}"
                key_ent = CrossYearBlindKeyEntry(
                    blind_id=bid,
                    is_canary=False,
                    from_maamar_id=edge.from_maamar_id,
                    to_maamar_id=edge.to_maamar_id,
                    group_id=grp.group_id,
                    shared_refs=edge.shared_refs,
                )
                pkt = _make_blind_packet_item(
                    bid,
                    shard_docs[edge.from_maamar_id],
                    shard_docs[edge.to_maamar_id],
                    shared_refs=edge.shared_refs,
                )
                real_entries.append((key_ent, pkt))

    all_mids = sorted(shard_docs.keys())
    # Hard-negative Canary decoy sampler: pairs from disjoint sections & zero shared citations
    refs_by_mid: dict[str, set[str]] = {
        mid: {
            str(c.get("sefaria_ref") or "").strip()
            for c in (doc.get("citations") or [])
            if isinstance(c, Mapping) and c.get("sefaria_ref")
        }
        for mid, doc in shard_docs.items()
    }

    def _sample_decoys(rng: random.Random, n_needed: int) -> list[tuple[CrossYearBlindKeyEntry, dict[str, Any]]]:
        if len(all_mids) < 2 or n_needed <= 0:
            return []
        sec_by_mid = {m: str(shard_docs[m].get("section_id") or "") for m in all_mids}
        picked: list[tuple[str, str]] = []
        picked_set: set[tuple[str, str]] = set()
        # O(K) rejection sampling avoids O(N^2) enumeration at 68-volume (~3,500-shard) scale
        max_attempts = max(64, n_needed * 32)
        n_mids = len(all_mids)
        for _ in range(max_attempts):
            if len(picked) >= n_needed:
                break
            i = rng.randrange(n_mids)
            j = rng.randrange(n_mids)
            if i == j:
                continue
            m1, m2 = (all_mids[i], all_mids[j]) if i < j else (all_mids[j], all_mids[i])
            if (m1, m2) in seen_pairs or (m2, m1) in seen_pairs or (m1, m2) in picked_set:
                continue
            if sec_by_mid[m1] != sec_by_mid[m2] and not (refs_by_mid[m1] & refs_by_mid[m2]):
                picked.append((m1, m2))
                picked_set.add((m1, m2))
        if len(picked) < n_needed:
            # Bounded deterministic fallback for tiny fixtures where disjoint pairs are scarce
            for i, m1 in enumerate(all_mids[:120]):
                for m2 in all_mids[i + 1 : 120]:
                    if len(picked) >= n_needed:
                        break
                    if (m1, m2) in seen_pairs or (m2, m1) in seen_pairs or (m1, m2) in picked_set:
                        continue
                    picked.append((m1, m2))
                    picked_set.add((m1, m2))
                if len(picked) >= n_needed:
                    break
        if not picked:
            picked = [(all_mids[0], all_mids[-1])]
        decoys: list[tuple[CrossYearBlindKeyEntry, dict[str, Any]]] = []
        for k in range(n_needed):
            m1, m2 = picked[k % len(picked)]
            cbid = f"cy_canary_{k + 1:03d}"
            kent = CrossYearBlindKeyEntry(
                blind_id=cbid,
                is_canary=True,
                from_maamar_id=m1,
                to_maamar_id=m2,
                group_id="",
                shared_refs=(),
            )
            pkt = _make_blind_packet_item(cbid, shard_docs[m1], shard_docs[m2], shared_refs=())
            decoys.append((kent, pkt))
        return decoys

    run_id = rdir.name or "cross_year_run"
    min_decoys = max(1, min(4, len(real_entries))) if real_entries else 0
    combined, seed_used = inject_canary_decoys(
        real_entries,
        _sample_decoys,
        run_id=run_id,
        stage="cross_year_blind",
        ratio=0.08,
        min_decoys=min_decoys,
    )
    decoy_count = len(combined) - len(real_entries)

    key_entries = [k.model_dump(mode="json") for k, _ in combined]
    packets = [p for _, p in combined]
    batches = pack_batches(
        packets,
        target_bytes=40_000,
        max_bytes=44_800,
        hard_cap_bytes=46_080,
        min_tail_items=2,
    )

    if not dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        for stale in sorted(out_dir.glob("cybatch_*.json")):
            stale.unlink(missing_ok=True)
        for idx, b_items in enumerate(batches, 1):
            atomic_write_json(
                out_dir / f"cybatch_{idx:02d}.json",
                {"batch_id": f"cybatch_{idx:02d}", "count": len(b_items), "items": b_items},
                indent=2,
            )
        atomic_write_json(
            out_dir / "cy_blind_key.json",
            {
                "run_id": run_id,
                "seed": seed_used,
                "real_count": len(real_entries),
                "decoy_count": decoy_count,
                "entries": key_entries,
            },
            indent=2,
        )

    summary = {
        "run_id": run_id,
        "real_candidates": len(real_entries),
        "decoys_injected": decoy_count,
        "batches_written": len(batches),
        "out_dir": str(out_dir),
        "dry_run": dry_run,
    }
    if not dry_run:
        atomic_write_json(out_dir / "cy_prepare_summary.json", summary, indent=2)
    return summary


def apply_cross_year_blind_verdicts(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    run_dir: Path,
    matrix_out_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Enforce Canary decoy gate on `cyverdict_*.json` and rebuild `cross_year_matrix.json`."""
    rdir = Path(run_dir)
    blind_dir = rdir / "cross_year_blind"
    key_path = blind_dir / "cy_blind_key.json"
    gate(
        key_path.is_file(),
        "cross_year_apply",
        "missing_blind_key",
        f"Missing cross-year blind key: {key_path}",
    )
    key_raw = read_json(key_path)
    entries = [CrossYearBlindKeyEntry.model_validate(e) for e in (key_raw.get("entries") or [])]
    key_by_id = {e.blind_id: e for e in entries}

    verdicts_dir = blind_dir / "verdicts"
    if not verdicts_dir.is_dir():
        verdicts_dir = blind_dir
    verdicts_map = load_typed_verdicts_map(verdicts_dir, CrossYearBlindVerdict, pattern="cyverdict_*.json")

    expected_decoys = sum(1 for e in entries if e.is_canary)
    missing_canary_bids = [bid for bid, kent in sorted(key_by_id.items()) if kent.is_canary and bid not in verdicts_map]
    gate(
        not missing_canary_bids,
        "cross_year_apply",
        "missing_canary_verdicts",
        f"Missing {len(missing_canary_bids)} Canary decoy verdict(s) in cross_year_apply: {missing_canary_bids[:5]}",
    )

    total_decoys = 0
    false_accepts = 0
    verified_edges: list[CrossYearEdge] = []

    for bid, kent in sorted(key_by_id.items()):
        v_obj = verdicts_map.get(bid)
        if kent.is_canary:
            if v_obj is not None:
                total_decoys += 1
                if v_obj.accepted and v_obj.relation in _BLIND_RELATIONS:
                    false_accepts += 1
            continue
        if v_obj is None or not v_obj.accepted or v_obj.relation not in _BLIND_RELATIONS:
            continue
        rel_typed = cast(CrossYearEvolutionKind, v_obj.relation)
        verified_edges.append(
            CrossYearEdge(
                from_maamar_id=kent.from_maamar_id,
                to_maamar_id=kent.to_maamar_id,
                relation=rel_typed,
                provenance="blind_verified",
                shared_refs=kent.shared_refs,
                note_he=v_obj.note_he or None,
                confidence=v_obj.confidence,
            )
        )

    far = enforce_canary_gate(
        total_decoys,
        false_accepts,
        max_rate=0.03,
        min_decoys=max(1, expected_decoys),
        stage="cross_year_apply",
    )

    eff_matrix_path = CROSS_YEAR_MATRIX_PATH if matrix_out_path is None else Path(matrix_out_path)
    eff_store_path: Path | None = (
        DEFAULT_VERIFIED_CROSS_YEAR_EDGES_PATH
        if matrix_out_path is None and rdir.resolve().is_relative_to(ROOT.resolve())
        else None
    )
    existing_store_edges = (
        load_verified_cross_year_edges(eff_store_path)
        if eff_store_path is not None and eff_store_path.is_file()
        else ()
    )
    merged_verified: dict[tuple[str, str], CrossYearEdge] = {
        (e.from_maamar_id, e.to_maamar_id): e for e in existing_store_edges
    }
    for e in verified_edges:
        merged_verified[(e.from_maamar_id, e.to_maamar_id)] = e
    all_verified_edges = [merged_verified[k] for k in sorted(merged_verified.keys())]

    matrix_model = build_cross_year_matrix(shard_docs, verified_edges=all_verified_edges)
    verified_edges_path = rdir / DEFAULT_VERIFIED_EDGES_FILENAME

    if not dry_run:
        atomic_write_json(
            verified_edges_path,
            {
                "run_id": rdir.name,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "edges": [e.model_dump(mode="json", exclude_none=True) for e in verified_edges],
            },
            indent=2,
        )
        if eff_store_path is not None:
            save_verified_cross_year_edges(verified_edges, path=eff_store_path, run_id=rdir.name)
        atomic_write_json(
            eff_matrix_path,
            matrix_model.model_dump(mode="json", exclude_none=True),
            indent=2,
        )

    return {
        "run_id": rdir.name,
        "total_decoys": total_decoys,
        "canary_false_accepts": false_accepts,
        "canary_false_accept_rate": far,
        "verified_edges_applied": len(verified_edges),
        "group_count": matrix_model.stats.group_count,
        "calendar_bridge_count": matrix_model.stats.calendar_bridge_count,
        "dry_run": dry_run,
    }


def build_and_write_cross_year_matrix(
    *,
    maamarim_dir: Path | None = None,
    out_path: Path | None = None,
    manifest_path: Path | None = None,
    verified_edges_path: Path | None = None,
    dry_run: bool = False,
) -> CrossYearMatrixDocument:
    """Deterministically build and optionally write `data/indexes/cross_year_matrix.json`."""
    mdir = SHARDS_DIR if maamarim_dir is None else Path(maamarim_dir)
    eff_out = CROSS_YEAR_MATRIX_PATH if out_path is None else Path(out_path)
    eff_man = MANIFEST_PATH if manifest_path is None else Path(manifest_path)

    loaded = load_corpus_shards(mdir)
    shard_docs = {mid: doc for mid, (_p, doc) in loaded.items()}
    v_edges = _load_verified_edges(verified_edges_path)
    matrix_model = build_cross_year_matrix(shard_docs, verified_edges=v_edges)

    if not dry_run:
        atomic_write_json(eff_out, matrix_model.model_dump(mode="json", exclude_none=True), indent=2)
        if eff_man.is_file():
            man_doc = fast_loads(eff_man.read_bytes())
            if isinstance(man_doc, dict):
                man_doc.setdefault("entrypoints", {})["cross_year_matrix"] = "data/indexes/cross_year_matrix.json"
                atomic_write_json(eff_man, man_doc, indent=2)
    return matrix_model


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Cross-Year Chronological Evolution Matrix & Blind-Gate CLI")
    mode_grp = ap.add_mutually_exclusive_group(required=True)
    mode_grp.add_argument("--build", action="store_true", help="Deterministically build cross_year_matrix.json")
    mode_grp.add_argument(
        "--prepare-blind",
        action="store_true",
        help="Prepare Canary-seeded blind batches for cross-year evolution edges",
    )
    mode_grp.add_argument(
        "--apply",
        action="store_true",
        help="Enforce Canary gate and apply verified cross-year evolution verdicts",
    )
    ap.add_argument("--run-dir", type=Path, help="Run directory (required for --prepare-blind and --apply)")
    ap.add_argument(
        "--all-shards",
        action="store_true",
        help="Scan all corpus shards instead of scoping strictly to <run_dir>/range_plan.json",
    )
    ap.add_argument("--dry-run", action="store_true", help="Compute summary without writing output files")
    args = ap.parse_args(argv)

    if args.build:
        v_path = (args.run_dir / DEFAULT_VERIFIED_EDGES_FILENAME) if args.run_dir else None
        model = build_and_write_cross_year_matrix(verified_edges_path=v_path, dry_run=args.dry_run)
        print(json.dumps(model.stats.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0

    if args.run_dir is None:
        ap.error("--run-dir is required for --prepare-blind and --apply")

    loaded = load_scoped_shards(SHARDS_DIR, run_dir=args.run_dir, all_shards=args.all_shards)
    shard_docs = {mid: doc for mid, (_p, doc) in loaded.items()}

    if args.prepare_blind:
        summary = prepare_cross_year_blind_batches(shard_docs, run_dir=args.run_dir, dry_run=args.dry_run)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    summary = apply_cross_year_blind_verdicts(shard_docs, run_dir=args.run_dir, dry_run=args.dry_run)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
