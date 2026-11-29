#!/usr/bin/env python3
"""
Audit, batch-disambiguate, and rebuild all `rashei_tevos[]` entries across data/maamarim/.

Modes:
  --audit            Audit every gershayim and geresh token across all 96 shards.
  --prepare-batches  Emit compact JSON batches (<= 28 KB each) for polysemous acronyms/geresh.
  --apply            Validate authored contextual resolutions, persist
                     local_db/rashei_tevos_contextual_overrides.json, rebuild rashei_tevos[]
                     on all shards, and refresh data/manifest.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import rashei_tevos_resolver as rtr  # noqa: E402

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
BATCHES_DIR = ROOT / "local_db" / "rt_disambig_batches"
AUTHORED_DIR = ROOT / "local_db" / "rt_disambig_authored"
MAX_BATCH_BYTES = 36_000

CORRUPT_SUBSTRINGS = (
    "האמר רבי",
    "לבעולם",
    "הרבי משה",
    "ברבי שלמה",
    "המורנו הרב",
    "במורנו הרב",
)


def _biur_window(raw: str, start: int, biur: str) -> str:
    if len(biur) <= 150:
        return biur
    ratio = start / max(1, len(raw))
    center = int(ratio * len(biur))
    lo = max(0, center - 75)
    hi = min(len(biur), lo + 150)
    if lo > 0:
        sp = biur.find(" ", lo)
        if sp != -1 and sp < lo + 25:
            lo = sp + 1
    if hi < len(biur):
        sp = biur.rfind(" ", lo, hi)
        if sp != -1 and sp > hi - 25:
            hi = sp
    prefix = "..." if lo > 0 else ""
    suffix = "..." if hi < len(biur) else ""
    return f"{prefix}{biur[lo:hi]}{suffix}"


def _marked_raw_window(raw: str, start: int, end: int) -> str:
    lo = max(0, start - 60)
    hi = min(len(raw), end + 60)
    return f"{raw[lo:start]}[[{raw[start:end]}]]{raw[end:hi]}"


def collect_corpus_inventory() -> dict[str, Any]:
    shards = sorted(SHARDS_DIR.rglob("*.json"))
    g2_counts = Counter()
    exempt_counts = Counter()
    det_counts = Counter()
    poly_items: list[dict[str, Any]] = []
    unknown_g2: list[tuple[str, str, int, int, str]] = []
    geresh_det_counts = Counter()
    geresh_skip_counts = Counter()
    corrupt_hits: list[str] = []

    seq = 0
    for p in shards:
        doc = json.loads(p.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        for seg in doc["segments"]:
            sidx = seg["seg_index"]
            raw = seg["source_raw"]
            biur = seg.get("biur_he", "")

            for m in rtr.GERSHAYIM_RE.finditer(raw):
                start, end = m.start(), m.end()
                tok = m.group(0)
                ntok = rtr.normalize_tok(tok)
                g2_counts[ntok] += 1

                exempt, reason = rtr.is_exempt_gershayim_token(raw, start, end, ntok)
                if exempt:
                    exempt_counts[reason] += 1
                    continue

                det_exp, poly_opts, status = rtr.resolve_gershayim_token(raw, start, end, ntok)
                if det_exp:
                    det_counts[status] += 1
                    for bad in CORRUPT_SUBSTRINGS:
                        if bad in det_exp:
                            corrupt_hits.append(f"{mid}:{sidx} {tok} -> {det_exp}")
                elif poly_opts:
                    seq += 1
                    poly_items.append({
                        "item_id": f"rt_{seq:04d}",
                        "maamar_id": mid,
                        "seg_index": sidx,
                        "char_start": start,
                        "char_end": end,
                        "abbr": tok,
                        "norm_abbr": ntok,
                        "allowed_options": poly_opts,
                        "raw_context": _marked_raw_window(raw, start, end),
                        "biur_hint": _biur_window(raw, start, biur),
                    })
                else:
                    unknown_g2.append((ntok, mid, sidx, start, _marked_raw_window(raw, start, end)))

            for m in rtr.GERESH_RE.finditer(raw):
                start, end = m.start(), m.end()
                tok = m.group(0)
                ntok = rtr.normalize_tok(tok)
                det_exp, poly_opts, status = rtr.resolve_geresh_token(raw, start, end, ntok)
                if det_exp:
                    geresh_det_counts[ntok] += 1
                elif poly_opts:
                    seq += 1
                    poly_items.append({
                        "item_id": f"rt_{seq:04d}",
                        "maamar_id": mid,
                        "seg_index": sidx,
                        "char_start": start,
                        "char_end": end,
                        "abbr": tok,
                        "norm_abbr": ntok,
                        "allowed_options": poly_opts,
                        "raw_context": _marked_raw_window(raw, start, end),
                        "biur_hint": _biur_window(raw, start, biur),
                    })
                else:
                    geresh_skip_counts[ntok] += 1

    return {
        "shards": len(shards),
        "g2_total": sum(g2_counts.values()),
        "g2_unique": len(g2_counts),
        "exempt_counts": exempt_counts,
        "det_counts": det_counts,
        "poly_items": poly_items,
        "unknown_g2": unknown_g2,
        "geresh_det_counts": geresh_det_counts,
        "geresh_skip_counts": geresh_skip_counts,
        "corrupt_hits": corrupt_hits,
    }


def run_audit() -> int:
    inv = collect_corpus_inventory()
    poly_by_tok = Counter(it["norm_abbr"] for it in inv["poly_items"])
    unk_by_tok = Counter(u[0] for u in inv["unknown_g2"])

    print(f"Shards audited:        {inv['shards']}")
    print(f"Gershayim total/uniq:  {inv['g2_total']} / {inv['g2_unique']}")
    print(f"Exempt (year/folio/v): {dict(inv['exempt_counts'])}")
    print(f"Deterministic G2:      {sum(inv['det_counts'].values())} {dict(inv['det_counts'])}")
    print(f"Genuine Geresh det:    {sum(inv['geresh_det_counts'].values())} ({len(inv['geresh_det_counts'])} unique)")
    print(f"Skipped Geresh elis:   {sum(inv['geresh_skip_counts'].values())} ({len(inv['geresh_skip_counts'])} unique)")
    print(f"Polysemous to review:  {len(inv['poly_items'])} ({len(poly_by_tok)} unique forms)")
    print(f"Unknown G2 occurrences:{len(inv['unknown_g2'])} ({len(unk_by_tok)} unique forms)")
    print(f"Corrupt substrings:    {len(inv['corrupt_hits'])}")

    if poly_by_tok:
        print("\nPolysemous breakdown (top 40):")
        for k, v in poly_by_tok.most_common(40):
            print(f"  {v:3d}  {k}")

    if inv["unknown_g2"]:
        print("\nUNACCOUNTED G2 SAMPLES:")
        seen_u = set()
        for ntok, mid, sidx, _start, ctx in inv["unknown_g2"]:
            if ntok not in seen_u:
                seen_u.add(ntok)
                print(f"  {ntok} ({unk_by_tok[ntok]}x) [{mid}:{sidx}]: {ctx}")
        return 1

    if inv["corrupt_hits"]:
        print("\nCORRUPT EXPANSIONS:")
        for ch in inv["corrupt_hits"][:20]:
            print(" ", ch)
        return 1

    print("\nAUDIT CLEAN: 0 unaccounted gershayim tokens and 0 corrupt expansions.")
    return 0


def run_prepare_batches() -> int:
    inv = collect_corpus_inventory()
    if inv["unknown_g2"] or inv["corrupt_hits"]:
        print("ERROR: Cannot prepare batches while unknown_g2 or corrupt_hits remain. Run --audit.")
        return 1

    items = inv["poly_items"]
    if len(items) > 600:
        print(f"WARNING: poly_items={len(items)} exceeds 600 threshold!")

    BATCHES_DIR.mkdir(parents=True, exist_ok=True)
    for old in BATCHES_DIR.glob("rtbatch_*.json"):
        old.unlink()

    # Persist full item metadata locally; ship lean prompt items to subagents (<= 36 KB per batch)
    meta_by_id: dict[str, dict[str, Any]] = {}
    lean_items: list[dict[str, Any]] = []
    for it in items:
        meta_by_id[it["item_id"]] = {
            "item_id": it["item_id"],
            "maamar_id": it["maamar_id"],
            "seg_index": it["seg_index"],
            "char_start": it["char_start"],
            "char_end": it["char_end"],
            "abbr": it["abbr"],
        }
        lean_items.append({
            "item_id": it["item_id"],
            "abbr": it["abbr"],
            "allowed_options": it["allowed_options"],
            "raw_context": it["raw_context"],
            "biur_hint": it["biur_hint"],
        })

    (BATCHES_DIR / "rtbatch_meta.json").write_text(
        json.dumps({"count": len(meta_by_id), "items": meta_by_id}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    batches: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for it in lean_items:
        trial = cur + [it]
        b_num = len(batches) + 1
        payload = json.dumps(
            {"batch_id": f"rtbatch_{b_num:02d}", "count": len(trial), "items": trial},
            ensure_ascii=False,
            indent=2,
        )
        if cur and len(payload.encode("utf-8")) > MAX_BATCH_BYTES:
            batches.append(cur)
            cur = [it]
        else:
            cur = trial
    if cur:
        batches.append(cur)

    manifest_batches = []
    for b_idx, b_items in enumerate(batches, 1):
        b_path = BATCHES_DIR / f"rtbatch_{b_idx:02d}.json"
        doc = {
            "batch_id": f"rtbatch_{b_idx:02d}",
            "count": len(b_items),
            "items": b_items,
        }
        txt = json.dumps(doc, ensure_ascii=False, indent=2)
        assert len(txt.encode("utf-8")) <= MAX_BATCH_BYTES, f"{b_path.name} exceeded {MAX_BATCH_BYTES} bytes!"
        b_path.write_text(txt, encoding="utf-8")
        manifest_batches.append((b_path.name, len(b_items), len(txt.encode("utf-8"))))

    print(f"Prepared {len(manifest_batches)} batches for {len(items)} polysemous items:")
    for name, cnt, sz in manifest_batches:
        print(f"  {name}: {cnt} items, {sz:,} bytes")
    return 0


def run_apply() -> int:
    meta_path = BATCHES_DIR / "rtbatch_meta.json"
    if meta_path.exists():
        expected_items = json.loads(meta_path.read_text(encoding="utf-8"))["items"]
    else:
        batch_files = sorted(p for p in BATCHES_DIR.glob("rtbatch_*.json") if p.name != "rtbatch_meta.json")
        if not batch_files:
            print("ERROR: No rtbatch_*.json files found. Run --prepare-batches first.")
            return 1
        expected_items = {}
        for bf in batch_files:
            bdoc = json.loads(bf.read_text(encoding="utf-8"))
            for it in bdoc["items"]:
                expected_items[it["item_id"]] = it

    authored_files = sorted(AUTHORED_DIR.glob("rtauthored_*.json"))
    if not authored_files:
        print("ERROR: No rtauthored_*.json files found in local_db/rt_disambig_authored/.")
        return 1

    resolutions: dict[str, str] = {}
    for af in authored_files:
        adoc = json.loads(af.read_text(encoding="utf-8"))
        rows = adoc if isinstance(adoc, list) else adoc.get("items", adoc.get("resolutions", []))
        for row in rows:
            iid = row.get("item_id") or row.get("id") or ""
            exp = (row.get("expanded_he") or row.get("exp") or "").strip()
            if iid in expected_items and exp:
                resolutions[iid] = exp

    missing = sorted(set(expected_items) - set(resolutions))
    if missing:
        print(f"ERROR: Missing {len(missing)} authored item_ids: {missing[:15]}")
        return 1

    bad_rows = []
    overrides: dict[str, str] = {}
    for iid, exp in sorted(resolutions.items()):
        it = expected_items[iid]
        if "/" in exp and "דפוס:" not in exp:
            bad_rows.append(f"{iid} ({it['abbr']}): slash in '{exp}'")
            continue
        if any(bad in exp for bad in CORRUPT_SUBSTRINGS):
            bad_rows.append(f"{iid} ({it['abbr']}): corrupt '{exp}'")
            continue
        if not any("\u05D0" <= ch <= "\u05EA" for ch in exp):
            bad_rows.append(f"{iid} ({it['abbr']}): non-Hebrew '{exp}'")
            continue
        ov_key = f"{it['maamar_id']}:{it['seg_index']}:{it['char_start']}:{it['abbr']}"
        overrides[ov_key] = exp

    if bad_rows:
        print(f"ERROR: {len(bad_rows)} invalid authored resolutions:")
        for b in bad_rows[:20]:
            print(" ", b)
        return 1

    ov_doc = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(overrides),
        "overrides": overrides,
    }
    rtr.CONTEXTUAL_OVERRIDES_PATH.write_text(json.dumps(ov_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Apply to all 96 shards without touching source_raw, source_nikud, citations, parallels, or weave
    total_rt = 0
    shards = sorted(SHARDS_DIR.rglob("*.json"))
    for p in shards:
        doc = json.loads(p.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        for seg in doc["segments"]:
            sidx = seg["seg_index"]
            rt_list = rtr.extract_rashei_tevos(
                seg["source_raw"],
                maamar_id=mid,
                seg_index=sidx,
                contextual_overrides=overrides,
            )
            seg["rashei_tevos"] = rt_list
            total_rt += len(rt_list)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    manifest_path = DATA_DIR / "manifest.json"
    if manifest_path.exists():
        mdoc = json.loads(manifest_path.read_text(encoding="utf-8"))
        mdoc["generated_at"] = datetime.now(timezone.utc).isoformat()
        manifest_path.write_text(json.dumps(mdoc, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Applied {len(overrides)} contextual overrides across {len(shards)} shards.")
    print(f"Total rashei_tevos spans emitted: {total_rt}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Corpus-wide Rashei Tevos audit, batch prep, and application.")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--prepare-batches", action="store_true")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if args.audit:
        return run_audit()
    if args.prepare_batches:
        return run_prepare_batches()
    if args.apply:
        return run_apply()
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
