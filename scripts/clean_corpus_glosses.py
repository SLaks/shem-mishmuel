#!/usr/bin/env python3
"""
Clean User-Facing Term Glosses (`segments[].glosses_he`) & Refresh Fixed Rashei Tevos
Across Existing Corpus Shards (`data/maamarim/**/*.json`).

Actions performed:
  1. Re-extracts `rashei_tevos` using the updated `rashei_tevos_resolver.py` +
     `local_db/rashei_tevos_contextual_overrides.json`.
  2. Trims the 4 RT-padded Aramaic/Kabbalistic glosses so `phrase_he` targets ONLY
     the genuinely non-obvious sub-phrase without overlapping any `rashei_tevos` span.
  3. Drops all glosses violating `gloss_filter.check_gloss_quality()` (pure RT mirrors,
     RT-echoing glosses, mid-word RT slices, gershayim-RT-edge spans, or explicit
     "ראשי תיבות" abbreviation explanations) plus intra-maamar duplicates.
  4. Drops all curated obvious / plain-Hebrew / universally known / text-self-explained
     glosses so `glosses_he` explains ONLY genuinely non-obvious terms.

Usage:
  python scripts/clean_corpus_glosses.py --dry-run
  python scripts/clean_corpus_glosses.py --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import gloss_filter as gf
import rashei_tevos_resolver as rtr
from smlib.blind import gate
from smlib.io import ensure_utf8_stdio

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
MANIFEST_PATH = DATA_DIR / "manifest.json"

CURATED_GLOSS_OVERRIDES_PATH = ROOT / "local_db" / "curated_gloss_overrides.json"
TRIMS, CURATED_OBVIOUS_DROPS = gf.load_curated_gloss_overrides(CURATED_GLOSS_OVERRIDES_PATH)


def run_cleanup(*, apply: bool) -> int:
    ensure_utf8_stdio()
    overrides = rtr.load_contextual_overrides()
    shard_paths = sorted(SHARDS_DIR.rglob("*.json"))

    before_glosses = 0
    after_glosses = 0
    segs_with_glosses_before = 0
    segs_with_glosses_after = 0
    shards_modified = 0
    rt_spans_updated = 0
    trimmed = 0
    dropped_rt_guardrail = 0
    dropped_curated_obvious = 0
    dropped_duplicate = 0
    remaining_rt_overlaps: list[tuple[str, int, str, list[str]]] = []

    seen_trims: set[tuple[str, int, str]] = set()
    seen_curated: set[tuple[str, int, str]] = set()
    pending_writes: list[tuple[Path, dict[str, Any]]] = []

    for sp in shard_paths:
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shard_changed = False
        seen_gl_keys: set[str] = set()

        for seg in doc.get("segments", []):
            sidx = int(seg["seg_index"])
            raw = seg["source_raw"]

            old_rts = seg.get("rashei_tevos", [])
            new_rts = rtr.extract_rashei_tevos(raw, maamar_id=mid, seg_index=sidx, contextual_overrides=overrides)
            if new_rts != old_rts:
                old_by_span = {(r["char_start"], r["char_end"], r["abbr"]): r["expanded_he"] for r in old_rts}
                new_by_span = {(r["char_start"], r["char_end"], r["abbr"]): r["expanded_he"] for r in new_rts}
                all_keys = set(old_by_span) | set(new_by_span)
                rt_spans_updated += sum(1 for k in all_keys if old_by_span.get(k) != new_by_span.get(k))
                seg["rashei_tevos"] = new_rts
                shard_changed = True

            old_glosses = seg.get("glosses_he") or []
            before_glosses += len(old_glosses)
            if old_glosses:
                segs_with_glosses_before += 1

            new_glosses: list[dict[str, Any]] = []
            for gl in old_glosses:
                gs = int(gl["char_start"])
                ge = int(gl["char_end"])
                ph = str(gl["phrase_he"])
                gtxt = str(gl["gloss_he"])
                key = (mid, sidx, ph)

                if key in TRIMS:
                    seen_trims.add(key)
                    new_ph, new_gtxt = TRIMS[key]
                    win_lo = max(0, gs - 2)
                    win_hi = min(len(raw), ge + 2)
                    rel_pos = raw[win_lo:win_hi].find(new_ph)
                    gate(
                        rel_pos >= 0,
                        "clean_corpus_glosses",
                        "trim_target_missing",
                        f"Trim target {new_ph!r} not found in {mid} s{sidx} [{win_lo}:{win_hi}]",
                    )
                    gs = win_lo + rel_pos
                    ge = gs + len(new_ph)
                    gate(
                        raw[gs:ge] == new_ph,
                        "clean_corpus_glosses",
                        "trim_slice_mismatch",
                        f"Trim slice mismatch in {mid} s{sidx}: {raw[gs:ge]!r} != {new_ph!r}",
                    )
                    ph = new_ph
                    gtxt = new_gtxt
                    trimmed += 1
                    shard_changed = True
                elif key in CURATED_OBVIOUS_DROPS:
                    seen_curated.add(key)
                    dropped_curated_obvious += 1
                    shard_changed = True
                    continue

                reasons = gf.check_gloss_quality(raw, gs, ge, ph, gtxt, new_rts)
                if reasons:
                    dropped_rt_guardrail += 1
                    shard_changed = True
                    continue

                pkey = gf.normalize_gloss_phrase_key(ph)
                if pkey and pkey in seen_gl_keys:
                    dropped_duplicate += 1
                    shard_changed = True
                    continue
                if pkey:
                    seen_gl_keys.add(pkey)

                new_glosses.append(
                    {
                        "char_start": gs,
                        "char_end": ge,
                        "phrase_he": ph,
                        "gloss_he": gtxt,
                    }
                )
                ov_rts = [rt["abbr"] for rt in new_rts if max(gs, rt["char_start"]) < min(ge, rt["char_end"])]
                if ov_rts:
                    remaining_rt_overlaps.append((mid, sidx, ph, ov_rts))

            if new_glosses != old_glosses:
                shard_changed = True
            if new_glosses:
                seg["glosses_he"] = new_glosses
                after_glosses += len(new_glosses)
                segs_with_glosses_after += 1
            else:
                if "glosses_he" in seg:
                    seg.pop("glosses_he", None)
                    shard_changed = True

        if shard_changed:
            shards_modified += 1
            pending_writes.append((sp, doc))

    missing_trims = set(TRIMS) - seen_trims
    missing_curated = CURATED_OBVIOUS_DROPS - seen_curated
    if missing_trims or missing_curated:
        msg = f"Expected cleanup targets missing/unmatched: trims={sorted(missing_trims)}, curated={sorted(missing_curated)[:10]}"
        print(f"ERROR: {msg}")
        return 1

    if apply and pending_writes:
        from smlib.io import atomic_write_json

        if (DATA_DIR / "indexes").is_dir() and MANIFEST_PATH.exists():
            from smlib.audits_store import load_audits_doc
            from smlib.corpus_commit import rebuild_and_commit_corpus_indexes

            all_shard_docs = {str(d.get("maamar_id") or sp.stem): d for sp, d in pending_writes}
            for sp in shard_paths:
                if sp.stem not in all_shard_docs:
                    d_other = json.loads(sp.read_text(encoding="utf-8"))
                    all_shard_docs[str(d_other.get("maamar_id") or sp.stem)] = d_other
            audits_dir = DATA_DIR / "audits"
            audits_doc = load_audits_doc(audits_dir, manifest={}, root=ROOT) if audits_dir.exists() else {}
            rebuild_and_commit_corpus_indexes(
                data_dir=DATA_DIR,
                shard_docs=all_shard_docs,
                audits_doc=audits_doc,
                sqlite_path=ROOT / "local_db" / "sefaria.sqlite",
                changed_shard_writes=pending_writes,
                stage="clean_corpus_glosses",
            )
        else:
            for sp, doc in pending_writes:
                atomic_write_json(sp, doc)
            if MANIFEST_PATH.exists():
                mdoc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
                mdoc["generated_at"] = datetime.now(timezone.utc).isoformat()
                atomic_write_json(MANIFEST_PATH, mdoc)

    mode_lbl = "APPLIED" if apply else "DRY-RUN"
    print(f"=== clean_corpus_glosses ({mode_lbl}) ===")
    print(f"  shards_scanned:           {len(shard_paths)}")
    print(f"  shards_modified:          {shards_modified}")
    print(f"  rt_spans_updated:         {rt_spans_updated}")
    print(f"  before_glosses:           {before_glosses}")
    print(f"  after_glosses:            {after_glosses}")
    print(f"  segs_with_glosses_before: {segs_with_glosses_before}")
    print(f"  segs_with_glosses_after:  {segs_with_glosses_after}")
    print(f"  trimmed:                  {trimmed}")
    print(f"  dropped_rt_guardrail:     {dropped_rt_guardrail}")
    print(f"  dropped_curated_obvious:  {dropped_curated_obvious}")
    print(f"  dropped_duplicate:        {dropped_duplicate}")
    print(f"  remaining_rt_overlaps:    {len(remaining_rt_overlaps)} -> {remaining_rt_overlaps}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Clean corpus glosses_he and refresh fixed rashei_tevos.")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--dry-run", action="store_true", help="Report exact changes without writing files")
    grp.add_argument("--apply", action="store_true", help="Write cleaned shards and refresh manifest timestamp")
    args = ap.parse_args()
    return run_cleanup(apply=bool(args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
