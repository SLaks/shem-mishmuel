#!/usr/bin/env python3
"""
Resolves arbitrary Shem MiShmuel range specifications (English or Hebrew Parshiyos,
Chumash volumes, Moadim, Arba Parshiyos / Special Shabbatot, chapter slices, and
optional Hebrew year ranges) into a deterministic `range_plan.json`.

Usage examples:
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "Miketz, Vayigash" --run-id miketz-vayigash
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "Arba Parshiyos" --run-id arba-parshiyos
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "Passover:1-8" --years 5675-5678 --run-id pesach-wwi
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "volume:shemos" --run-id vol-shemos
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.catalog import NODE_CATALOG, VIRTUAL_SLICES, VOLUME_META
from smlib.io import atomic_write_json, safe_slug

INDEX_CACHE = ROOT / "local_db" / "sefaria_raw" / "shem_mishmuel_index.json"


def norm_token(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"^(parshas|parashat|parsha|פרשת|מועדי|חג ה|חג)\s+", "", s)
    return re.sub(r"[\s_\-׳״'\"]+", " ", s).strip()


def match_sefaria_node(token: str) -> str | None:
    nt = norm_token(token)
    for sef_key, (sec_id, _vol, _stype, _ord, title_he, aliases) in NODE_CATALOG.items():
        candidates = [sef_key, sec_id, title_he] + aliases
        if any(norm_token(c) == nt for c in candidates):
            return sef_key
    return None


def parse_years(years_str: str | None) -> tuple[int, int] | None:
    if not years_str:
        return None
    m = re.match(r"^\s*(\d{4})\s*(?:-\s*(\d{4}))?\s*$", years_str)
    if not m:
        raise ValueError(f"Expected numeric Hebrew year or range like 5671-5678, got {years_str!r}")
    y1 = int(m.group(1))
    y2 = int(m.group(2) or y1)
    return (min(y1, y2), max(y1, y2))


def resolve_spec(range_spec: str, year_bounds: tuple[int, int] | None) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, Any, Any, Any]] = set()

    for raw_part in [p.strip() for p in range_spec.split(",") if p.strip()]:
        # 1. Volume-level selector: volume:bereishis, volume:moadim, etc.
        if raw_part.lower().startswith("volume:"):
            vol_target = raw_part.split(":", 1)[1].strip().lower()
            matched = [k for k, v in NODE_CATALOG.items() if v[1] == vol_target]
            if not matched:
                valid_vols = ", ".join(sorted(VOLUME_META.keys()))
                raise ValueError(f"Unknown volume '{vol_target}'. Valid: {valid_vols}")
            for k in matched:
                sec_id, vol_id, stype, ord_v, title_he, _ = NODE_CATALOG[k]
                sig = (k, None, None, None)
                if sig not in seen_keys:
                    seen_keys.add(sig)
                    targets.append(
                        {
                            "sefaria_node": k,
                            "sefaria_book_ref": f"Shem MiShmuel, {k}",
                            "section_id": sec_id,
                            "volume_id": vol_id,
                            "section_type": stype,
                            "order": ord_v,
                            "title_he": title_he,
                            "chapter_start": None,
                            "chapter_end": None,
                            "header_filter_regex": None,
                            "virtual_occasion_tag": None,
                            "year_min": year_bounds[0] if year_bounds else None,
                            "year_max": year_bounds[1] if year_bounds else None,
                        }
                    )
            continue

        # 2. Virtual liturgical selector (Arba Parshiyos, Shekalim, Zachor, Parah, HaChodesh, etc.)
        nt_full = norm_token(raw_part)
        matched_virtual = None
        for v_slug, v_cfg in VIRTUAL_SLICES.items():
            if nt_full == norm_token(v_slug) or any(nt_full == norm_token(a) for a in v_cfg["aliases"]):
                matched_virtual = (v_slug, v_cfg)
                break
        if matched_virtual:
            v_slug, v_cfg = matched_virtual
            for k in v_cfg["host_nodes"]:
                sec_id, vol_id, stype, ord_v, title_he, _ = NODE_CATALOG[k]
                sig = (k, None, None, v_cfg["header_regex"])
                if sig not in seen_keys:
                    seen_keys.add(sig)
                    targets.append(
                        {
                            "sefaria_node": k,
                            "sefaria_book_ref": f"Shem MiShmuel, {k}",
                            "section_id": sec_id,
                            "volume_id": vol_id,
                            "section_type": "arba_parshiyos"
                            if "parshas_" in v_cfg["occasion_tag"] or v_slug == "arba-parshiyos"
                            else stype,
                            "order": ord_v,
                            "title_he": title_he,
                            "chapter_start": None,
                            "chapter_end": None,
                            "header_filter_regex": v_cfg["header_regex"],
                            "virtual_occasion_tag": v_cfg["occasion_tag"],
                            "year_min": year_bounds[0] if year_bounds else None,
                            "year_max": year_bounds[1] if year_bounds else None,
                        }
                    )
            continue

        # 3. Node selector with optional `:start-end` chapter slice (e.g. "Bereshit:1-5")
        ch_start = None
        ch_end = None
        node_part = raw_part
        if ":" in raw_part:
            node_part, ch_part = raw_part.split(":", 1)
            m_ch = re.match(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$", ch_part)
            if not m_ch:
                raise ValueError(f"Invalid chapter range '{ch_part}' in '{raw_part}'")
            ch_start = int(m_ch.group(1))
            ch_end = int(m_ch.group(2) or ch_start)
            if ch_start < 1 or ch_end < 1:
                raise ValueError(f"Chapter range must be >= 1, got '{ch_part}' in '{raw_part}'")
            if ch_start > ch_end:
                raise ValueError(f"Chapter start ({ch_start}) > chapter end ({ch_end}) in '{raw_part}'")

        sef_key = match_sefaria_node(node_part)
        if not sef_key:
            raise ValueError(f"Could not resolve range token {raw_part!r} against Sefaria Shem MiShmuel catalog.")
        sec_id, vol_id, stype, ord_v, title_he, _ = NODE_CATALOG[sef_key]
        sig = (sef_key, ch_start, ch_end, None)
        if sig not in seen_keys:
            seen_keys.add(sig)
            targets.append(
                {
                    "sefaria_node": sef_key,
                    "sefaria_book_ref": f"Shem MiShmuel, {sef_key}",
                    "section_id": sec_id,
                    "volume_id": vol_id,
                    "section_type": stype,
                    "order": ord_v,
                    "title_he": title_he,
                    "chapter_start": ch_start,
                    "chapter_end": ch_end,
                    "header_filter_regex": None,
                    "virtual_occasion_tag": None,
                    "year_min": year_bounds[0] if year_bounds else None,
                    "year_max": year_bounds[1] if year_bounds else None,
                }
            )

    return targets


def main() -> int:
    ap = argparse.ArgumentParser(description="Resolve arbitrary Shem MiShmuel range into range_plan.json")
    ap.add_argument("--range", required=True, help="Section name(s), volume:<id>, virtual slice, or Node:start-end")
    ap.add_argument("--years", default=None, help="Optional numeric Hebrew year filter, e.g. 5671-5678")
    ap.add_argument("--run-id", default=None, help="Run directory slug under local_db/runs/<run_id>")
    ap.add_argument("--runs-dir", default=None, help="Optional override base runs directory (default local_db/runs)")
    args = ap.parse_args()

    year_bounds = parse_years(args.years)
    targets = resolve_spec(args.range, year_bounds)

    raw_slug = args.run_id or args.range
    slug = safe_slug(raw_slug, max_len=80).replace("_", "-")
    if not slug or slug == "item":
        slug = "custom-range"
    base_runs_dir = Path(args.runs_dir) if args.runs_dir else (ROOT / "local_db" / "runs")
    run_dir = base_runs_dir / slug
    run_dir.mkdir(parents=True, exist_ok=True)

    plan = {
        "run_id": slug,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "requested_range": args.range,
        "requested_years": list(year_bounds) if year_bounds else None,
        "index_cache_present": INDEX_CACHE.exists(),
        "targets": targets,
    }
    out_path = run_dir / "range_plan.json"
    atomic_write_json(out_path, plan)

    print(f"Resolved {len(targets)} Sefaria node target(s) -> {out_path}")
    for t in targets:
        ch_lbl = f" [ch {t['chapter_start']}-{t['chapter_end']}]" if t["chapter_start"] else ""
        vf_lbl = f" [filter: {t['virtual_occasion_tag']}]" if t["virtual_occasion_tag"] else ""
        yr_lbl = f" [years: {t['year_min']}-{t['year_max']}]" if t["year_min"] else ""
        print(f"  - {t['sefaria_book_ref']} ({t['title_he']}, vol={t['volume_id']}){ch_lbl}{vf_lbl}{yr_lbl}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
