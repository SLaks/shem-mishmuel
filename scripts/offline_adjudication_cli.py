#!/usr/bin/env python3
"""Out-of-Band Offline Adjudication Cache CLI (`scripts/offline_adjudication_cli.py`).

Classified in `smlib.pipeline_manifest.MANUAL_UTILITIES`. Manages the append-only,
content-addressed offline adjudication cache (`local_db/offline_adjudication_cache.json`)
keyed by `sha256(nikud_stripped_consonantal_hash + candidate_ids + prompt_schema_version)`.

Keeps normal CI and `PIPELINE_STAGES` 100% offline and byte-deterministic.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.io import ensure_utf8_stdio, fast_loads
from smlib.offline_adjudication_cache import (
    AdjudicationTaskKind,
    append_adjudication_records,
    build_adjudication_record,
    compute_adjudication_key,
    load_adjudication_cache,
    lookup_adjudication,
    resolve_adjudication_cache_path,
)
from smlib.schemas import OfflineAdjudicationRecord


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Manage content-addressed offline scholarly adjudication cache")
    ap.add_argument("--cache-path", default=None, help="Optional override path for offline_adjudication_cache.json")
    ap.add_argument("--stats", action="store_true", help="Print cache entry counts by task_kind")
    ap.add_argument("--lookup", action="store_true", help="Look up an entry without mutating disk")
    ap.add_argument("--append", action="store_true", help="Append one adjudication decision to cache")
    ap.add_argument("--import-json", default=None, help="Append array of OfflineAdjudicationRecord objects from file")
    ap.add_argument("--dry-run", action="store_true", help="Simulate append/import with zero filesystem writes")
    ap.add_argument(
        "--task-kind",
        choices=("citation_gray_zone", "keystone_phrase_bounds", "theme_generalization"),
        default="citation_gray_zone",
    )
    ap.add_argument("--text-he", default="", help="Hebrew clause/title text (nikud-stripped consonantal hash input)")
    ap.add_argument("--candidates", default="", help="Comma-separated candidate IDs")
    ap.add_argument("--prompt-version", default="v1", help="Prompt/schema version tag")
    ap.add_argument("--selected-id", default="", help="Selected candidate ID")
    ap.add_argument("--span-bounds", default="", help="Optional start,end token span bounds")
    ap.add_argument("--generalized-title-he", default="", help="Optional generalized Hebrew theme title")
    ap.add_argument("--canonical-slug", default="", help="Optional semantic slug")
    ap.add_argument("--confidence", type=float, default=1.0)
    ap.add_argument("--rationale", default="")
    args = ap.parse_args(argv)

    cpath = Path(args.cache_path) if args.cache_path else resolve_adjudication_cache_path()
    task_kind: AdjudicationTaskKind = args.task_kind

    if args.stats:
        doc = load_adjudication_cache(cpath)
        by_kind: dict[str, int] = {}
        for rec in doc.entries.values():
            by_kind[rec.task_kind] = by_kind.get(rec.task_kind, 0) + 1
        print(f"Offline adjudication cache ({cpath}): {len(doc.entries)} total entries -> {by_kind}")
        return 0

    cand_list = [c.strip() for c in args.candidates.split(",") if c.strip()]

    if args.lookup:
        key = compute_adjudication_key(args.text_he, cand_list, args.prompt_version, task_kind=task_kind)
        hit = lookup_adjudication(
            task_kind=task_kind,
            text_he=args.text_he,
            candidate_ids=cand_list,
            prompt_schema_version=args.prompt_version,
            cache_path=cpath,
        )
        if hit is None:
            print(f"MISS key={key}")
            return 1
        print(f"HIT key={hit.cache_key} selected={hit.selected_id!r} slug={hit.canonical_slug!r}")
        return 0

    if args.append:
        bounds: tuple[int, int] | None = None
        if args.span_bounds.strip():
            parts = [p.strip() for p in args.span_bounds.split(",")]
            if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
                raise ValueError(f"--span-bounds expects 'start,end' integers, got {args.span_bounds!r}")
            bounds = (int(parts[0]), int(parts[1]))
        rec = build_adjudication_record(
            task_kind=task_kind,
            text_he=args.text_he,
            candidate_ids=cand_list,
            prompt_schema_version=args.prompt_version,
            selected_id=args.selected_id,
            span_bounds=bounds,
            generalized_title_he=args.generalized_title_he,
            canonical_slug=args.canonical_slug,
            confidence=args.confidence,
            rationale=args.rationale,
        )
        res = append_adjudication_records([rec], cache_path=cpath, dry_run=args.dry_run)
        print(f"Append result (dry_run={args.dry_run}): {res}")
        return 0

    if args.import_json:
        src_p = Path(args.import_json)
        raw = fast_loads(src_p.read_bytes())
        if not isinstance(raw, list):
            raise ValueError(f"Expected JSON array in {src_p}")
        recs = [OfflineAdjudicationRecord.model_validate(item) for item in raw]
        res = append_adjudication_records(recs, cache_path=cpath, dry_run=args.dry_run)
        print(f"Imported {len(recs)} record(s) (dry_run={args.dry_run}): {res}")
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
