#!/usr/bin/env python3
"""Step 2.5 Pre-Authoring Deterministic Locus & Commentary Pre-Fetcher (`scripts/prefetch_missing_sources.py`).

Scans raw segments in `--run-dir` BEFORE Step 3 packet building to extract:
  1. Explicit classical references (`כתובות קי"א.`, `מגילה ז'`, `ספרי`, `בראשית רבה`, `זוהר`), AND
  2. Implied commentator companions co-occurring with base loci in the same segment/clause
     (`פירש"י` / `רש"י` + `כתובות קי"א` -> `Rashi on Ketubot 111a` / `111b`, `תוס'` -> `Tosafot on ...`).

Diffs extracted refs against `local_db/sefaria.sqlite` and plans/fetches/indexes missing
sources cleanly in split sandbox-respecting modes:
  - Plan only (offline):  `uv run python scripts/prefetch_missing_sources.py --run-dir <run>`
  - Fetch only (network): `uv run python scripts/prefetch_missing_sources.py --run-dir <run> --fetch-only`
  - Index only (offline): `uv run python scripts/prefetch_missing_sources.py --run-dir <run> --index-only`
"""

from __future__ import annotations

import argparse
import functools
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_tanach_and_refs as ftr
import hebrew_ref_resolver as hrr
import sefaria_export_ingester as sei
from smlib.hebrew_norm import is_valid_proclitic_prefix, norm_quotes, strip_proclitics
from smlib.io import (
    atomic_write_json,
    ensure_utf8_stdio,
    fast_loads,
    open_readonly_or_empty_sqlite,
    ref_or_descendant_in_segments,
)
from smlib.logging_utils import get_logger
from smlib.works_registry import get_works_registry

log = get_logger("prefetch_missing_sources")

DEFAULT_DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
DEFAULT_GCS_CATALOG_PATH = ROOT / "local_db" / "sefaria_raw" / "export" / "gcs_catalog.json"
DEFAULT_MAAMARIM_DIR = ROOT / "data" / "maamarim"

_PAREN_RE = re.compile(r"\(([^()]{2,48})\)")
_LOCUS_CUE_RE = re.compile(r"[\"'״׳:.\d]")
_PRE_LOCUS_MARKERS = frozenset({"דף", "פרק", "סימן", "סי'", 'סי"'})

_COMMENTATOR_STEM_PREFIXES: dict[str, tuple[str, ...]] = {
    'רש"י': ("Rashi on ",),
    "רשי": ("Rashi on ",),
    'פירש"י': ("Rashi on ",),
    "פירשי": ("Rashi on ",),
    "תוס": ("Tosafot on ",),
    "תוספות": ("Tosafot on ",),
    'מהרש"א': ("Chidushei Halachot on ", "Chidushei Agadot on "),
    "מהרשא": ("Chidushei Halachot on ", "Chidushei Agadot on "),
    'רמב"ן': ("Ramban on ",),
    "רמבן": ("Ramban on ",),
    "עזרא": ("Ibn Ezra on ",),
    'ראב"ע': ("Ibn Ezra on ",),
    "ראבע": ("Ibn Ezra on ",),
    "ספורנו": ("Sforno on ",),
}

_TANACH_COMM_ALLOWED = frozenset({"Rashi on ", "Ramban on ", "Ibn Ezra on ", "Sforno on "})
_BAVLI_COMM_ALLOWED = frozenset({"Rashi on ", "Tosafot on ", "Chidushei Halachot on ", "Chidushei Agadot on "})


@functools.lru_cache(maxsize=1)
def _known_work_matcher() -> tuple[re.Pattern[str] | None, dict[str, str]]:
    """Compile a single boundary-aware regex over canonical non-copyrighted work titles."""
    reg = get_works_registry()
    title_to_wid: dict[str, str] = {}
    for w_ent in reg.by_id.values():
        if w_ent.is_post_1926_or_copyrighted() or w_ent.is_circular() or w_ent.is_umbrella:
            continue
        title_he = norm_quotes(w_ent.sefer_he).strip()
        if len(title_he) >= 4:
            title_to_wid.setdefault(title_he, w_ent.work_id)
    if not title_to_wid:
        return None, {}
    alts = "|".join(re.escape(t) for t in sorted(title_to_wid, key=len, reverse=True))
    pat = re.compile(rf"(?:^|(?<=[\s(\[\"']))(?:[א-ת]{{0,2}})?({alts})(?=$|[\s.,;:?!()\[\]\"'״׳])")
    return pat, title_to_wid


def _detect_commentator_cues(toks: list[str]) -> list[str]:
    """Identify implied commentator companions via proclitic-stripped token lookup."""
    cues: list[str] = []
    seen: set[str] = set()
    for raw_t in toks:
        cleaned = norm_quotes(raw_t).strip(".,;:?![]()\"'״׳")
        if not cleaned:
            continue
        cands = [cleaned]
        stripped = strip_proclitics(cleaned, max_strip=2, min_stem_len=2)
        if stripped and stripped != cleaned:
            cands.append(stripped)
        if len(cleaned) >= 4 and is_valid_proclitic_prefix(cleaned[0]):
            cands.append(cleaned[1:])
        for ck in cands:
            prefs = _COMMENTATOR_STEM_PREFIXES.get(ck)
            if not prefs:
                continue
            for p in prefs:
                if p not in seen:
                    seen.add(p)
                    cues.append(p)
    return cues


def _load_run_segments(run_dir: Path, *, maamarim_dir: Path | None = None) -> list[tuple[str, int, str]]:
    """Collect `(maamar_id, seg_index, source_raw)` tuples from the earliest available run artifact."""
    eff_mdir = DEFAULT_MAAMARIM_DIR if maamarim_dir is None else maamarim_dir
    out: list[tuple[str, int, str]] = []

    mig_dir = run_dir / "migrated_shards"
    if mig_dir.exists():
        for sp in sorted(mig_dir.rglob("*.json")):
            doc = fast_loads(sp.read_bytes())
            mid = str(doc.get("maamar_id") or sp.stem)
            for seg in doc.get("segments") or []:
                raw = str(seg.get("source_raw") or "")
                if raw:
                    out.append((mid, int(seg.get("seg_index") or 0), raw))
        if out:
            return out

    det_p = run_dir / "deterministic_packets.json"
    if det_p.exists():
        pkts = fast_loads(det_p.read_bytes())
        for pkt in pkts if isinstance(pkts, list) else []:
            mid = str(pkt.get("maamar_id") or "")
            for seg in pkt.get("segments") or []:
                raw = str(seg.get("source_raw") or "")
                if raw:
                    out.append((mid, int(seg.get("seg_index") or 0), raw))
        if out:
            return out

    units_p = run_dir / "split_units.json"
    if units_p.exists():
        units_doc = fast_loads(units_p.read_bytes())
        units = (
            units_doc.get("units")
            if isinstance(units_doc, dict)
            else (units_doc if isinstance(units_doc, list) else [])
        )
        for it in units or []:
            if not isinstance(it, dict):
                continue
            mid = str(it.get("maamar_id") or it.get("id") or "")
            for seg in it.get("segments") or []:
                raw = str(seg.get("source_raw") or seg.get("raw") or seg.get("text") or "")
                if raw:
                    out.append((mid, int(seg.get("seg_index") or seg.get("s") or 0), raw))
        if out:
            return out

    split_p = run_dir / "split_chapters.json"
    if split_p.exists():
        split_doc = fast_loads(split_p.read_bytes())
        items = split_doc.get("maamarim") or (split_doc if isinstance(split_doc, list) else [])
        for it in items:
            mid = str(it.get("maamar_id") or it.get("id") or "")
            for seg in it.get("segments") or []:
                raw = str(seg.get("source_raw") or seg.get("raw") or seg.get("text") or "")
                if raw:
                    out.append((mid, int(seg.get("seg_index") or seg.get("s") or 0), raw))
        if out:
            return out

    plan_p = run_dir / "range_plan.json"
    if plan_p.exists():
        from smlib.schemas import resolve_run_scope

        for sp in resolve_run_scope(run_dir, eff_mdir).shard_paths:
            doc = fast_loads(sp.read_bytes())
            mid = str(doc.get("maamar_id") or sp.stem)
            for seg in doc.get("segments") or []:
                raw = str(seg.get("source_raw") or "")
                if raw:
                    out.append((mid, int(seg.get("seg_index") or 0), raw))
    return out


def _expand_bavli_amud_candidates(parsed_ref: str) -> list[str]:
    """Expand `Ketubot 111a` / `Ketubot 111` cleanly; for chapter:verse return as-is."""
    if not parsed_ref:
        return []
    m_b = re.match(r"^(.+?)\s+(\d+)([ab])(?::(\d+))?$", parsed_ref)
    if m_b:
        return [f"{m_b.group(1)} {m_b.group(2)}{m_b.group(3)}"]
    return [parsed_ref]


def extract_candidate_refs_from_text(raw_text: str) -> dict[str, Any]:
    """Deterministically extract explicit classical Sefaria refs + implied commentary companions."""
    txt = norm_quotes(raw_text or "").strip()
    if not txt:
        return {"explicit_refs": [], "companion_refs": [], "work_ids": []}

    explicit_refs: list[str] = []
    companion_refs: list[str] = []
    seen_exp: set[str] = set()
    seen_comp: set[str] = set()

    def _add_explicit(parsed: str) -> None:
        for cand in _expand_bavli_amud_candidates(parsed):
            if cand and not hrr.is_non_classical_ref(cand) and cand not in seen_exp:
                seen_exp.add(cand)
                explicit_refs.append(cand)

    # 1. Parenthetical explicit references like `(כתובות קי"א.)` or `(מגילה ז' ע"א)`
    for m_p in _PAREN_RE.finditer(txt):
        inner = m_p.group(1).strip()
        if not inner:
            continue
        parsed = hrr.parse_hebrew_classical_ref(inner)
        if parsed:
            _add_explicit(parsed)
        elif re.match(r"^[א-ת'\",.:\s]{1,14}(?:ע[\"']?[אב]|[.:])?$", inner):
            # Look immediately leftward for tractate / book name before parenthesis, e.g. `בכתובות (קי"א.)` or `ובבראשית (א, א)`
            left_ctx = txt[max(0, m_p.start() - 32) : m_p.start()].strip()
            left_words = [w.strip(".,;:?![]") for w in left_ctx.split()[-3:]]
            found_p2 = ""
            for k in range(1, len(left_words) + 1):
                head_w = left_words[-k]
                head_cands = [head_w]
                if len(head_w) >= 4 and is_valid_proclitic_prefix(head_w[0]):
                    head_cands.append(head_w[1:])
                if len(head_w) >= 5 and is_valid_proclitic_prefix(head_w[0]) and is_valid_proclitic_prefix(head_w[1]):
                    head_cands.append(head_w[2:])
                rest_left = left_words[-k + 1 :] if k > 1 else []
                for hc in head_cands:
                    tail = " ".join([hc, *rest_left])
                    p2 = hrr.parse_hebrew_classical_ref(f"{tail} {inner}")
                    if p2:
                        found_p2 = p2
                        break
                if found_p2:
                    _add_explicit(found_p2)
                    break

    # 2. Inline multi-word windows around book/tractate stems (preserve `:` for amud-bet; require locus/gematria cue)
    toks = [t.strip(".,;?![]()") for t in txt.split() if t.strip(".,;?![]()")]
    for i in range(len(toks)):
        for n in (2, 3, 4):
            if i + n > len(toks):
                continue
            win = toks[i : i + n]
            has_locus_cue = any(_LOCUS_CUE_RE.search(w) for w in win[1:]) or (
                i > 0 and toks[i - 1].strip(".,;:?![]()") in _PRE_LOCUS_MARKERS
            )
            if not has_locus_cue:
                continue
            cand_w = " ".join(win)
            parsed = hrr.parse_hebrew_classical_ref(cand_w)
            if not parsed and len(win[0]) >= 4 and is_valid_proclitic_prefix(win[0][0]):
                parsed = hrr.parse_hebrew_classical_ref(f"{win[0][1:]} {' '.join(win[1:])}")
            if parsed:
                _add_explicit(parsed)

    # 3. Synthesize implied commentary companions when commentator cue + base locus co-occur in the segment
    comm_cues = _detect_commentator_cues(toks)

    if comm_cues and explicit_refs:
        for base_ref in explicit_refs:
            cat = hrr.citation_category_for_ref(base_ref)
            if cat == "bavli":
                # Strip optional line `:3` and check both amudim when a daf was cited
                m_bv = re.match(r"^(.+?)\s+(\d+)([ab])(?::\d+)?$", base_ref)
                tract_daf_a = f"{m_bv.group(1)} {m_bv.group(2)}a" if m_bv else base_ref
                tract_daf_b = f"{m_bv.group(1)} {m_bv.group(2)}b" if m_bv else ""
                for cp in comm_cues:
                    if cp not in _BAVLI_COMM_ALLOWED:
                        continue
                    for d_ref in (tract_daf_a, tract_daf_b):
                        if d_ref:
                            comp_ref = f"{cp}{d_ref}"
                            if comp_ref not in seen_comp:
                                seen_comp.add(comp_ref)
                                companion_refs.append(comp_ref)
            elif cat == "tanach":
                for cp in comm_cues:
                    if cp in _TANACH_COMM_ALLOWED:
                        comp_ref = f"{cp}{base_ref}"
                        if comp_ref not in seen_comp:
                            seen_comp.add(comp_ref)
                            companion_refs.append(comp_ref)

    # 4. Also surface named canonical external/classical work IDs via precompiled boundary regex
    work_pat, title_to_wid = _known_work_matcher()
    work_ids = [title_to_wid[m.group(1)] for m in work_pat.finditer(txt)] if work_pat is not None else []

    return {
        "explicit_refs": explicit_refs,
        "companion_refs": companion_refs,
        "work_ids": sorted(set(work_ids)),
    }


def build_prefetch_plan(
    run_dir: Path,
    *,
    sqlite_conn: sqlite3.Connection,
    gcs_catalog_path: Path | None = None,
    maamarim_dir: Path | None = None,
) -> dict[str, Any]:
    """Scan `<run_dir>` segments and diff explicit + companion refs against `sqlite_conn`."""
    eff_gcs = DEFAULT_GCS_CATALOG_PATH if gcs_catalog_path is None else gcs_catalog_path
    seg_rows = _load_run_segments(run_dir, maamarim_dir=maamarim_dir)
    all_explicit: dict[str, list[str]] = {}
    all_companions: dict[str, list[str]] = {}
    mentioned_work_ids: set[str] = set()

    for mid, si, raw in seg_rows:
        ext = extract_candidate_refs_from_text(raw)
        loc_tag = f"{mid}:seg{si}"
        for er in ext["explicit_refs"]:
            all_explicit.setdefault(er, []).append(loc_tag)
        for cr in ext["companion_refs"]:
            all_companions.setdefault(cr, []).append(loc_tag)
        mentioned_work_ids.update(ext["work_ids"])

    cur = sqlite_conn.cursor()
    all_cands = list(dict.fromkeys([*all_explicit.keys(), *all_companions.keys()]))
    missing_refs: list[str] = []
    present_count = 0
    for cand in all_cands:
        if ref_or_descendant_in_segments(cur, ftr.ref_aliases(cand)):
            present_count += 1
        else:
            missing_refs.append(cand)

    # Check if any missing ref belongs to an un-fetched GCS Sefaria-Export work
    gcs_prefixes_to_fetch: list[str] = []
    targeted_api_refs: list[str] = []
    gcs_work_prefixes: dict[str, str] = {}
    if eff_gcs.exists():
        try:
            cat_doc = fast_loads(eff_gcs.read_bytes())
            for w in cat_doc.get("works") or []:
                title = str(w.get("title") or "").strip()
                gcs_name = str(w.get("gcs_name") or "").strip()
                if title and gcs_name:
                    folder_pfx = gcs_name.rsplit("/Hebrew/merged.json", 1)[0] + "/"
                    gcs_work_prefixes[title] = folder_pfx
        except (OSError, ValueError) as exc:
            log.warning("Could not parse GCS catalog %s: %s", eff_gcs, exc)

    for mr in missing_refs:
        base = re.sub(r"\s+\d+[ab]?(?::\d+)*$", "", mr.split(",", 1)[0]).strip()
        if base in gcs_work_prefixes:
            pfx = gcs_work_prefixes[base]
            if pfx not in gcs_prefixes_to_fetch:
                gcs_prefixes_to_fetch.append(pfx)
        else:
            targeted_api_refs.append(mr)

    plan_doc = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_dir": str(run_dir),
        "segments_scanned": len(seg_rows),
        "candidate_refs_total": len(all_cands),
        "present_in_sqlite": present_count,
        "missing_refs_total": len(missing_refs),
        "whole_works_in_gcs": gcs_prefixes_to_fetch,
        "targeted_sefaria_refs": targeted_api_refs,
        "mentioned_work_ids": sorted(mentioned_work_ids),
        "missing_details": {mr: (all_explicit.get(mr) or all_companions.get(mr) or [])[:5] for mr in missing_refs},
    }
    atomic_write_json(run_dir / "prefetch_missing_plan.json", plan_doc, indent=2)
    return plan_doc


def run_fetch_only(plan_doc: dict[str, Any], run_dir: Path) -> int:
    """Download uncached GCS works and targeted Sefaria refs planned for `run_dir` (requires network)."""
    gcs_prefixes = tuple(plan_doc.get("whole_works_in_gcs") or ())
    if gcs_prefixes:
        sei.fetch_core_pillars(prefixes=gcs_prefixes)
    targ = list(plan_doc.get("targeted_sefaria_refs") or [])
    if targ:
        refs_list_path = run_dir / "prefetch_missing_refs_list.json"
        atomic_write_json(refs_list_path, targ, indent=2)
        return int(ftr.fetch_refs_list(refs_list_path))
    return 0


def run_index_only(plan_doc: dict[str, Any], run_dir: Path, *, db_path: Path | None = None) -> int:
    """Index downloaded GCS works and cited refs offline into target SQLite DB."""
    eff_db = DEFAULT_DB_PATH if db_path is None else Path(db_path)
    gcs_prefixes = tuple(plan_doc.get("whole_works_in_gcs") or ())
    refs_list_path = run_dir / "prefetch_missing_refs_list.json"
    prev_sei_db, prev_ftr_db = sei.DB_PATH, ftr.DB_PATH
    try:
        sei.DB_PATH = eff_db
        ftr.DB_PATH = eff_db
        if gcs_prefixes and eff_db.exists():
            sei.index_core_pillars(prefixes=gcs_prefixes)
        if refs_list_path.exists() or ((plan_doc.get("targeted_sefaria_refs") or []) and ftr.CITED_REFS_DIR.exists()):
            ftr.index_cached_cited_refs()
    finally:
        sei.DB_PATH = prev_sei_db
        ftr.DB_PATH = prev_ftr_db
    return 0


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Step 2.5 Pre-Authoring Deterministic Locus & Companion Pre-Fetcher")
    ap.add_argument("--run-dir", required=True, help="Run directory containing range_plan.json / split_chapters.json")
    ap.add_argument("--db-path", default=str(DEFAULT_DB_PATH), help="Path to local_db/sefaria.sqlite")
    ap.add_argument(
        "--fetch-only", action="store_true", help="Fetch missing refs/works over network (BypassSandbox=true)"
    )
    ap.add_argument("--index-only", action="store_true", help="Index cached fetches offline into sefaria.sqlite")
    args = ap.parse_args(argv)

    run_dir = Path(args.run_dir)
    if not run_dir.exists():
        ap.error(f"Run directory does not exist: {run_dir}")

    db_path = Path(args.db_path)
    with open_readonly_or_empty_sqlite(db_path) as sconn:
        plan_doc = build_prefetch_plan(run_dir, sqlite_conn=sconn)

    print(
        f"[prefetch] scanned={plan_doc['segments_scanned']} segs | "
        f"candidates={plan_doc['candidate_refs_total']} (in_sqlite={plan_doc['present_in_sqlite']}, "
        f"missing={plan_doc['missing_refs_total']}, gcs_works={len(plan_doc['whole_works_in_gcs'])})"
    )

    if args.fetch_only:
        return run_fetch_only(plan_doc, run_dir)
    if args.index_only:
        return run_index_only(plan_doc, run_dir, db_path=db_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
