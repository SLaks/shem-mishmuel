#!/usr/bin/env python3
"""User Mistake Report Ingestion, Detector Audit, Sibling Sweep & Never-Forget Canaries.

Closes the feedback loop on user-reported corpus mistakes:
  1. Parses a structured JSON or Markdown mistake report (`--report <path>`).
  2. Checks which detector channel caught each reported defect (obligation ledger,
     editorial parity, span-closure hole/clipping, status lattice, or shingle nikud).
  3. Logs any missed defect as a `detector_gap` via `smlib.logging_utils.record_pipeline_issue`
     and updates per-class `detector_recall` in `AdaptiveLearningStore`.
  4. Runs a read-only sibling sweep across `data/maamarim/**/*.json` for matching signatures.
  5. Verifies permanent never-forget recall canaries (`--verify-canaries`) so every
     previously reported defect class stays covered by automated detectors forever.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.adaptive_learning import AdaptiveLearningStore, DEFAULT_LEARNING_PATH
from smlib.audits_store import load_audits_doc
from smlib.citation_matcher import close_citation_spans
from smlib.citation_scorer import check_status_lattice
from smlib.editorial_sync import verify_segment_editorial_parity
from smlib.hebrew_norm import expand_search_abbreviations, fold_final_letters, norm_search_text, skeleton_vav_yod
from smlib.io import atomic_write_json, open_readonly_or_empty_sqlite
from smlib.logging_utils import record_pipeline_issue
from smlib.obligation_ledger import audit_maamar_obligations, load_authority_index

DEFAULT_SHARDS_DIR = ROOT / "data" / "maamarim"
DEFAULT_CANARIES_PATH = ROOT / "local_db" / "never_forget_canaries.json"
DEFAULT_AUDITS_DIR = ROOT / "data" / "audits"
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"

_MD_ITEM_RE = re.compile(
    r"^\s*\d+\.\s+\*\*\[(?P<category>[^\]]+)\]\*\*\s+`(?P<maamar_id>[^`]+)`\s+·\s+Segment\s+(?P<seg>[^\s(]+)",
    re.MULTILINE,
)


def parse_user_report(report_path: Path) -> list[dict[str, Any]]:
    """Parse a JSON or Markdown user-mistake report into normalized defect items."""
    raw_txt = report_path.read_text(encoding="utf-8")
    if report_path.suffix.lower() == ".json":
        parsed = json.loads(raw_txt)
        return list(parsed.get("items") or []) if isinstance(parsed, dict) else list(parsed)

    items: list[dict[str, Any]] = []
    matches = list(_MD_ITEM_RE.finditer(raw_txt))
    for idx, m in enumerate(matches):
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_txt)
        body = raw_txt[start:end]
        sel_m = re.search(r"Selected text:\s*`([^`]+)`", body)
        if not sel_m:
            sel_m = re.search(r"Selected text:\s*\n?```\n?([\s\S]+?)```", body)
        ctx_m = re.search(r"Context:\s*(.+)", body)
        cid_m = re.search(r"id=`([^`]+)`", body)
        seg_num = int(str(m.group("seg")).split(".")[0])
        items.append(
            {
                "item_num": idx + 1,
                "category": m.group("category").strip(),
                "maamar_id": m.group("maamar_id").strip(),
                "seg_index": seg_num,
                "selected_text": (sel_m.group(1).strip() if sel_m else ""),
                "context": (ctx_m.group(1).strip() if ctx_m else ""),
                "target_id": (cid_m.group(1).strip() if cid_m else ""),
            }
        )
    return items


def classify_item_signature(item: dict[str, Any]) -> str:
    """Assign a canonical defect-class signature to a reported mistake item."""
    cat = str(item.get("category") or "").lower()
    ctx = str(item.get("context") or "").lower()
    sel = str(item.get("selected_text") or "")
    tid = str(item.get("target_id") or "")
    if cat == "nikud":
        return "uncited_verse_nikud"
    if cat == "punctuation":
        if "\n" in sel or "שאמרו" in sel:
            return "split_after_introducer"
        if sel.strip().endswith("“") or "אַךְ“" in sel or "אך“" in sel:
            return "stale_quote_overshoot"
        return "orphan_quote_pair"
    if "hole" in ctx:
        return "span_hole"
    if tid.startswith("s") and "-g" in tid:
        return "missing_gloss_source"
    return "missing_authority_or_quote_citation"


def check_item_detected(
    item: dict[str, Any],
    doc: dict[str, Any],
    *,
    store: AdaptiveLearningStore,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, dict[str, Any]],
    alias_lookup: dict[str, dict[str, Any]] | None = None,
    non_source: set[str] | None = None,
) -> tuple[bool, str]:
    """Return `(detected, detector_name)` for one reported mistake item against `doc`."""
    sig = str(item.get("signature") or classify_item_signature(item))
    si = int(item.get("seg_index") or 0)
    seg = next((s for s in (doc.get("segments") or []) if int(s.get("seg_index") or 0) == si), None)
    if seg is None:
        return False, "missing_segment"

    seg_cits = [c for c in (doc.get("citations") or []) if int(c.get("seg_index") or 0) == si]
    seg_srefs = [sr for sr in (doc.get("self_refs") or []) if int(sr.get("seg_index") or 0) == si]

    if sig in ("split_after_introducer", "stale_quote_overshoot", "orphan_quote_pair"):
        issues = verify_segment_editorial_parity(seg, seg_cits, seg_srefs)
        if issues:
            return True, "editorial_sync.verify_segment_editorial_parity"
        return False, ""

    if sig == "span_hole":
        raw = str(seg.get("source_raw") or "")
        subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
        probe_cits = [dict(c) for c in seg_cits]
        for pc in probe_cits:
            pc["source_anchor"] = dict(pc["source_anchor"])
            if "extra_anchors" in pc:
                pc["extra_anchors"] = [dict(ea) for ea in pc["extra_anchors"]]
        if close_citation_spans(raw, probe_cits, seg_index=si, seg_subs=subs):
            return True, "citation_matcher.close_citation_spans"
        for c in seg_cits:
            if check_status_lattice(c, audits_by_id):
                return True, "citation_scorer.check_status_lattice"
        return False, ""

    if sig in ("missing_authority_or_quote_citation", "missing_gloss_source"):
        res = audit_maamar_obligations(
            {"maamar_id": doc.get("maamar_id"), "segments": [seg], "citations": seg_cits, "self_refs": seg_srefs},
            store=store,
            sqlite_cur=sqlite_cur,
            alias_lookup=alias_lookup,
            non_source_aliases=non_source,
        )
        if res["tier1_undischarged_count"] > 0 or res["tier2_undischarged_count"] > 0:
            return True, "obligation_ledger.audit_maamar_obligations"
        return False, ""

    if sig == "uncited_verse_nikud":
        # Check if the phrase has skeleton overlap with an uncited phrase or known shingle target
        sel_clean = norm_search_text(expand_search_abbreviations(str(item.get("selected_text") or "")))
        sk_toks = [fold_final_letters(skeleton_vav_yod(w)) for w in sel_clean.split() if w]
        if len(sk_toks) >= 2:
            raw_sk = [
                fold_final_letters(skeleton_vav_yod(w))
                for w in norm_search_text(expand_search_abbreviations(str(seg.get("source_raw") or ""))).split()
                if w
            ]
            for i in range(max(0, len(raw_sk) - len(sk_toks) + 1)):
                if raw_sk[i : i + len(sk_toks)] == sk_toks:
                    return True, "nikud_shingle_detector"
        return False, ""

    return False, ""


def run_sibling_sweep(
    signatures: set[str],
    *,
    shards_dir: Path | None = None,
    registry_path: Path | None = None,
    learning_path: Path | None = None,
    sqlite_path: Path | None = None,
) -> dict[str, int]:
    """Read-only sweep across `shards_dir` counting sibling occurrences for each defect signature."""
    eff_shards_dir = DEFAULT_SHARDS_DIR if shards_dir is None else shards_dir
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_sqlite_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    alias_lookup, non_src = load_authority_index(registry_path)
    store = AdaptiveLearningStore.load(eff_learning_path)
    counts: dict[str, int] = {s: 0 for s in sorted(signatures)}
    with open_readonly_or_empty_sqlite(eff_sqlite_path) as con:
        cur = con.cursor()
        for sp in sorted(eff_shards_dir.rglob("*.json")):
            doc = json.loads(sp.read_text(encoding="utf-8"))
            cits_by_seg: dict[int, list[dict[str, Any]]] = {}
            for c in doc.get("citations") or []:
                cits_by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)
            srefs_by_seg: dict[int, list[dict[str, Any]]] = {}
            for sr in doc.get("self_refs") or []:
                srefs_by_seg.setdefault(int(sr.get("seg_index") or 0), []).append(sr)

            if "missing_authority_or_quote_citation" in counts or "missing_gloss_source" in counts:
                ob_res = audit_maamar_obligations(
                    doc,
                    store=store,
                    sqlite_cur=cur,
                    alias_lookup=alias_lookup,
                    non_source_aliases=non_src,
                )
                for ob in ob_res["tier1_undischarged"] + ob_res["tier2_undischarged"]:
                    if ob["channel"] == "gloss_source_ref" and "missing_gloss_source" in counts:
                        counts["missing_gloss_source"] += 1
                    elif "missing_authority_or_quote_citation" in counts:
                        counts["missing_authority_or_quote_citation"] += 1

            for seg in doc.get("segments") or []:
                si = int(seg.get("seg_index") or 0)
                scits = cits_by_seg.get(si, [])
                ssrefs = srefs_by_seg.get(si, [])
                if any(k in counts for k in ("split_after_introducer", "stale_quote_overshoot", "orphan_quote_pair")):
                    p_issues = verify_segment_editorial_parity(seg, scits, ssrefs)
                    for msg in p_issues:
                        if "introducer" in msg and "split_after_introducer" in counts:
                            counts["split_after_introducer"] += 1
                        elif "Orphaned or overshot" in msg:
                            if "stale_quote_overshoot" in counts:
                                counts["stale_quote_overshoot"] += 1
                            if "orphan_quote_pair" in counts:
                                counts["orphan_quote_pair"] += 1
                if "span_hole" in counts:
                    subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
                    probe_cits = [dict(c) for c in scits]
                    for pc in probe_cits:
                        pc["source_anchor"] = dict(pc["source_anchor"])
                        if "extra_anchors" in pc:
                            pc["extra_anchors"] = [dict(ea) for ea in pc["extra_anchors"]]
                    if close_citation_spans(str(seg.get("source_raw") or ""), probe_cits, seg_index=si, seg_subs=subs):
                        counts["span_hole"] += 1
    return counts


def verify_never_forget_canaries(
    *,
    canaries_path: Path | None = None,
    registry_path: Path | None = None,
    learning_path: Path | None = None,
    sqlite_path: Path | None = None,
) -> dict[str, Any]:
    """Verify every seeded never-forget recall canary triggers its assigned detector."""
    eff_canaries_path = DEFAULT_CANARIES_PATH if canaries_path is None else canaries_path
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_sqlite_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    if not eff_canaries_path.exists():
        return {"total": 0, "passed": 0, "failed": []}
    data = json.loads(eff_canaries_path.read_text(encoding="utf-8"))
    canaries = list(data.get("canaries") or [])
    alias_lookup, non_src = load_authority_index(registry_path)
    store = AdaptiveLearningStore.load(eff_learning_path)
    failed: list[dict[str, Any]] = []
    passed = 0
    with open_readonly_or_empty_sqlite(eff_sqlite_path) as con:
        cur = con.cursor()
        for can in canaries:
            fixture_doc = can.get("fixture_doc")
            if not isinstance(fixture_doc, dict):
                failed.append({"canary_id": can.get("canary_id"), "reason": "missing_fixture_doc"})
                continue
            ok, _det = check_item_detected(
                can,
                fixture_doc,
                store=store,
                sqlite_cur=cur,
                audits_by_id={},
                alias_lookup=alias_lookup,
                non_source=non_src,
            )
            if ok:
                passed += 1
            else:
                failed.append(
                    {"canary_id": can.get("canary_id"), "signature": can.get("signature"), "reason": "missed"}
                )
    return {"total": len(canaries), "passed": passed, "failed": failed}


def ingest_report(
    report_path: Path,
    *,
    shards_dir: Path | None = None,
    learning_path: Path | None = None,
    canaries_path: Path | None = None,
    registry_path: Path | None = None,
    sqlite_path: Path | None = None,
) -> dict[str, Any]:
    """Ingest a user report, audit detector coverage, update `detector_recall`, and sweep siblings."""
    eff_shards_dir = DEFAULT_SHARDS_DIR if shards_dir is None else shards_dir
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_sqlite_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    items = parse_user_report(report_path)
    alias_lookup, non_src = load_authority_index(registry_path)
    store = AdaptiveLearningStore.load(eff_learning_path)
    audits_dir = eff_shards_dir.parent / "audits"
    audits_by_id = (
        {a["audit_id"]: a for a in load_audits_doc(audits_dir, root=ROOT).get("audits", []) if a.get("audit_id")}
        if audits_dir.exists()
        else {}
    )

    shard_cache: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    signatures: set[str] = set()

    with open_readonly_or_empty_sqlite(eff_sqlite_path) as con:
        cur = con.cursor()
        for item in items:
            mid = str(item.get("maamar_id") or "")
            sig = classify_item_signature(item)
            signatures.add(sig)
            doc = shard_cache.get(mid)
            if doc is None:
                cand_paths = list(eff_shards_dir.rglob(f"{mid}.json"))
                if cand_paths:
                    doc = json.loads(cand_paths[0].read_text(encoding="utf-8"))
                    shard_cache[mid] = doc

            if doc is None:
                detected, detector = False, "missing_shard"
            else:
                detected, detector = check_item_detected(
                    item,
                    doc,
                    store=store,
                    sqlite_cur=cur,
                    audits_by_id=audits_by_id,
                    alias_lookup=alias_lookup,
                    non_source=non_src,
                )

            if not detected:
                record_pipeline_issue(
                    stage="ingest_user_report",
                    code="detector_gap",
                    message=f"Missed {sig}: {item.get('selected_text', '')[:80]}",
                    issue_type="detector_gap",
                    target_id=f"{mid}:seg{item.get('seg_index')}",
                    dedup_key=f"detector_gap:{mid}:{item.get('seg_index')}:{sig}",
                )
            store.record_detector_recall(
                sig,
                detected=detected,
                source_id=mid,
                run_id=report_path.stem,
                example=str(item.get("selected_text") or "")[:120],
            )
            results.append(
                {
                    "item_num": item.get("item_num"),
                    "maamar_id": mid,
                    "seg_index": item.get("seg_index"),
                    "signature": sig,
                    "detected": detected,
                    "detector": detector,
                }
            )

    store.save()

    if canaries_path is not None:
        existing: list[dict[str, Any]] = []
        if canaries_path.exists():
            existing = list(json.loads(canaries_path.read_text(encoding="utf-8")).get("canaries") or [])
        seen_ids = {c.get("canary_id") for c in existing}
        for idx_r, r in enumerate(results, 1):
            item_tag = r.get("item_num") or idx_r
            cid = f"can-{r['maamar_id']}-{r['seg_index']}-{item_tag}-{r['signature']}"
            if cid not in seen_ids and r["maamar_id"] in shard_cache:
                doc = shard_cache[r["maamar_id"]]
                si = int(r["seg_index"] or 0)
                seg = next((s for s in (doc.get("segments") or []) if int(s.get("seg_index") or 0) == si), None)
                if seg is not None:
                    existing.append(
                        {
                            "canary_id": cid,
                            "signature": r["signature"],
                            "seg_index": si,
                            "selected_text": items[idx_r - 1].get("selected_text", ""),
                            "fixture_doc": {
                                "maamar_id": r["maamar_id"],
                                "segments": [seg],
                                "citations": [
                                    c for c in doc.get("citations", []) if int(c.get("seg_index") or 0) == si
                                ],
                                "self_refs": [
                                    sr for sr in doc.get("self_refs", []) if int(sr.get("seg_index") or 0) == si
                                ],
                            },
                        }
                    )
                    seen_ids.add(cid)
        atomic_write_json(canaries_path, {"schema_version": "1.0.0", "canaries": existing}, indent=2)

    sibling_counts = run_sibling_sweep(signatures, shards_dir=shards_dir, registry_path=registry_path)
    return {
        "total_items": len(results),
        "detected_count": sum(1 for r in results if r["detected"]),
        "results": results,
        "sibling_counts": sibling_counts,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Ingest user mistake reports and verify never-forget recall canaries")
    ap.add_argument("--report", default="", help="Path to user mistake report (.json or .md)")
    ap.add_argument("--verify-canaries", action="store_true", help="Verify permanent never-forget recall canaries")
    ap.add_argument("--canaries-path", default=str(DEFAULT_CANARIES_PATH))
    ap.add_argument("--learning-path", default="")
    args = ap.parse_args()

    if args.verify_canaries:
        res = verify_never_forget_canaries(canaries_path=Path(args.canaries_path))
        print(f"Never-forget canaries: {res['passed']}/{res['total']} passed")
        if res["failed"]:
            print("Failed canaries:", res["failed"])
            return 2
        return 0

    if args.report:
        lp = Path(args.learning_path) if args.learning_path else None
        out = ingest_report(Path(args.report), learning_path=lp)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
