#!/usr/bin/env python3
"""
Non-Leaking Parallel Retrieval Evaluation Harness (`scripts/eval_parallel_recall.py`).

Benchmarks `scripts/parallel_retriever.py` across 4 clean datasets:
  1. `override_citations`: 71 curated unresolved citations in `local_db/external_source_overrides.json`
  2. `masked_inline_citations`: Stratified inline corpus citations with the target ref & co-citation
     anchors masked out of `unit["citations"]` / `opening_anchor` to prevent retrieval leakage
  3. `valid_parallels`: All shipped non-post-1926 parallels (`parallels` masked from exclusion)
  4. `hard_negatives`: Rejected blind audits & decoys checked against Top-12 retrieval slates

Reports overall and per-stream `Recall@50`, `Recall@12`, `MRR`, and `HardNeg@12`.
Supports `--compare <baseline.json>` for crisp A/B progression tracking across Phases 0/1/2/3.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import parallel_retriever as pr  # noqa: E402
from smlib.io import atomic_write_json, open_sqlite  # noqa: E402
from smlib.works_registry import get_works_registry  # noqa: E402

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
AUDITS_DIR = DATA_DIR / "audits"
OVERRIDES_PATH = ROOT / "local_db" / "external_source_overrides.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

_MID_RE = re.compile(r"([a-z-]+-\d{4}-\d{2})")


def load_all_shards(limit_maamarim: int | None = None) -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        docs[d["maamar_id"]] = d
        if limit_maamarim and len(docs) >= limit_maamarim:
            break
    return docs


def load_all_audits_raw() -> list[dict[str, Any]]:
    idx_path = AUDITS_DIR / "index.json"
    if idx_path.exists():
        idx_doc = json.loads(idx_path.read_text(encoding="utf-8"))
        out: list[dict[str, Any]] = []
        for rel in idx_doc.get("files", []):
            fp = ROOT / rel
            if fp.exists():
                out.extend(json.loads(fp.read_text(encoding="utf-8")).get("audits", []))
        return out
    mono = AUDITS_DIR / "audits.json"
    if mono.exists():
        return json.loads(mono.read_text(encoding="utf-8")).get("audits", [])
    return []


def _base_ref_prefix(ref: str) -> str:
    s = (ref or "").strip()
    if ":" in s:
        return s.rsplit(":", 1)[0]
    if "#" in s:
        return s.rsplit("#", 1)[0]
    return s


def ref_matches_gold(cand_ref: str, gold_ref: str) -> bool:
    c = (cand_ref or "").strip()
    g = (gold_ref or "").strip()
    if not c or not g:
        return False
    if c == g:
        return True
    if c.startswith((g + ":", g + "#")) or g.startswith((c + ":", c + "#")):
        return True
    # Range tolerance (e.g. "Zohar 1:174a-174b" vs "Zohar 1:174a" or "Zohar, Yitro 22:1-3" vs "Zohar, Yitro 22:2")
    if _base_ref_prefix(c) == _base_ref_prefix(g) and (":" in c and ":" in g or "#" in c and "#" in g):
        return True
    return False


def build_masked_unit_for_citation(shard: dict[str, Any], target_ref: str, mask_id: str) -> dict[str, Any]:
    """Return a clean deep copy of `shard` removing `target_ref` (and its chapter siblings) from citations/opening_anchor."""
    masked = copy.deepcopy(shard)
    masked["maamar_id"] = mask_id
    t_base = _base_ref_prefix(target_ref)
    t_after_on = target_ref.split(" on ", 1)[1].strip() if " on " in target_ref else ""
    t_after_base = _base_ref_prefix(t_after_on) if t_after_on else ""

    kept_cits: list[dict[str, Any]] = []
    for c in masked.get("citations") or []:
        sr = (c.get("sefaria_ref") or "").strip()
        if sr == target_ref or (t_base and _base_ref_prefix(sr) == t_base):
            continue
        if t_after_base and (sr == t_after_on or _base_ref_prefix(sr) == t_after_base):
            continue
        kept_cits.append(c)
    masked["citations"] = kept_cits
    masked["parallels"] = []

    oa = (masked.get("mavo") or {}).get("opening_anchor")
    if isinstance(oa, dict):
        oa_ref = (oa.get("sefaria_ref") or "").strip()
        if oa_ref and (oa_ref == target_ref or (t_base and _base_ref_prefix(oa_ref) == t_base)):
            masked["mavo"]["opening_anchor"] = {}
    return masked


def _build_override_cases(shards: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if not OVERRIDES_PATH.exists():
        return []
    reg = get_works_registry()
    doc = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = []
    for uid, ov in sorted((doc.get("by_unresolved_id") or {}).items()):
        m = _MID_RE.search(uid)
        if not m:
            continue
        mid = m.group(1)
        if mid not in shards:
            continue
        sref = (ov.get("sefaria_ref") or "").strip()
        if not sref:
            continue
        prov = ov.get("source_provider") or "sefaria"
        stbl = "sefaria" if prov == "sefaria" else "external_segments"
        _sefer, _auth, stream, _lbl, _bkt, _wf = pr.classify_candidate(
            "segments" if stbl == "sefaria" else "external_segments",
            sref,
            ov.get("display_ref_he") or "",
            "",
            ov.get("category") or "",
        )
        if reg.is_post_1926_or_copyrighted(
            sref,
            ov.get("display_ref_he") or "",
            source_table=("segments" if stbl == "sefaria" else "external_segments"),
        ):
            continue
        cases.append(
            {
                "case_id": uid,
                "maamar_id": mid,
                "query_id": mid,
                "gold_ref": sref,
                "stream": stream,
                "split": "override_citations",
            }
        )
    return cases


def _build_parallel_cases(shards: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    reg = get_works_registry()
    cases: list[dict[str, Any]] = []
    for mid, doc in sorted(shards.items()):
        for par in doc.get("parallels") or []:
            sref = (par.get("sefaria_ref") or "").strip()
            tw = par.get("target_work") or {}
            whe = tw.get("sefer_he") or ""
            stbl = (
                "shem_mishmuel_corpus"
                if tw.get("intellectual_stream") == "intra_shem_mishmuel"
                else ("segments" if (par.get("source_provider") or "sefaria") == "sefaria" else "external_segments")
            )
            if stbl != "shem_mishmuel_corpus" and reg.is_post_1926_or_copyrighted(sref, whe, source_table=stbl):
                continue
            cases.append(
                {
                    "case_id": par["parallel_id"],
                    "maamar_id": mid,
                    "query_id": mid,
                    "gold_ref": sref,
                    "stream": tw.get("intellectual_stream") or "kabbalah_rishonim",
                    "split": "valid_parallels",
                }
            )
    return cases


def _build_stratified_citation_cases(
    shards: dict[str, dict[str, Any]],
    max_total: int = 100,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    buckets: dict[str, list[tuple[str, dict[str, Any], str]]] = defaultdict(list)
    reg = get_works_registry()
    for mid, doc in sorted(shards.items()):
        for cit in doc.get("citations") or []:
            sref = (cit.get("sefaria_ref") or "").strip()
            if not sref or reg.is_external_ref(sref) or sref.startswith("FamilyTradition:"):
                continue
            cat = cit.get("category") or ""
            # Skip bare Tanach verses as citation targets (always cited verbatim in text anyway)
            if cat == "tanach":
                continue
            _sefer, _auth, stream, _lbl, _bkt, _wf = pr.classify_candidate(
                "segments" if (cit.get("source_provider") or "sefaria") == "sefaria" else "external_segments",
                sref,
                cit.get("display_ref_he") or "",
                "",
                cat,
            )
            if reg.is_post_1926_or_copyrighted(sref, cit.get("display_ref_he") or ""):
                continue
            buckets[stream].append((mid, cit, stream))

    selected_tuples: list[tuple[str, dict[str, Any], str]] = []
    # Round-robin across streams so rare streams are well represented
    iter_idx = 0
    seen_pairs: set[tuple[str, str]] = set()
    ordered_streams = sorted(buckets.keys())
    while len(selected_tuples) < max_total:
        progressed = False
        for st in ordered_streams:
            lst = buckets[st]
            if iter_idx < len(lst):
                mid, cit, _st = lst[iter_idx]
                sref = (cit.get("sefaria_ref") or "").strip()
                if (mid, sref) not in seen_pairs:
                    seen_pairs.add((mid, sref))
                    selected_tuples.append((mid, cit, st))
                    if len(selected_tuples) >= max_total:
                        break
                progressed = True
        iter_idx += 1
        if not progressed:
            break

    cases: list[dict[str, Any]] = []
    masked_units: list[dict[str, Any]] = []
    for idx, (mid, cit, stream) in enumerate(selected_tuples, 1):
        sref = (cit.get("sefaria_ref") or "").strip()
        q_id = f"{mid}__maskcit_{idx:03d}"
        masked_units.append(build_masked_unit_for_citation(shards[mid], sref, q_id))
        cases.append(
            {
                "case_id": cit.get("citation_id") or q_id,
                "maamar_id": mid,
                "query_id": q_id,
                "gold_ref": sref,
                "stream": stream,
                "split": "masked_inline_citations",
            }
        )
    return cases, masked_units


def _summarize_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"count": 0, "recall_at_50": 0.0, "recall_at_12": 0.0, "mrr": 0.0}
    h50 = sum(1 for r in rows if r["hit_50"])
    h12 = sum(1 for r in rows if r["hit_12"])
    mrr = sum((1.0 / r["best_rank"]) for r in rows if r["best_rank"] is not None) / n
    return {
        "count": n,
        "recall_at_50": round(h50 / n, 4),
        "recall_at_12": round(h12 / n, 4),
        "mrr": round(mrr, 4),
    }


def evaluate_recall(
    *,
    use_dense: bool = True,
    limit_maamarim: int | None = None,
    max_masked_cits: int = 100,
    model_tag: str = "",
) -> dict[str, Any]:
    shards = load_all_shards(limit_maamarim=limit_maamarim)
    # Strip existing parallels on base evaluation copies so valid_parallels are NOT masked out by excluded_refs
    base_units: list[dict[str, Any]] = []
    for _mid, doc in sorted(shards.items()):
        cp = copy.deepcopy(doc)
        cp["parallels"] = []
        base_units.append(cp)

    override_cases = _build_override_cases(shards)
    parallel_cases = _build_parallel_cases(shards)
    masked_cases, masked_units = _build_stratified_citation_cases(shards, max_total=max_masked_cits)

    import semantic_embeddings as se  # noqa: E402
    from contextlib import nullcontext
    from unittest import mock

    all_units = base_units + masked_units
    raw_pools: dict[str, list[dict[str, Any]]] = {}
    dense_ctx = mock.patch.object(se, "has_embeddings", return_value=False) if not use_dense else nullcontext()
    with dense_ctx:
        cands_by_qid, _sparse = pr.retrieve_candidates_for_units(
            all_units,
            require_embeddings=False,
            target_k=12,
            strict_prefilter=True,
            out_pools=raw_pools,
        )

    emb_info = {"model_name": "none", "embed_dim": 0}
    if DB_PATH.exists():
        with open_sqlite(DB_PATH, readonly=True) as con:
            cfg = se.get_db_embedding_config(con) if use_dense and se.has_embeddings(con) else None
            if cfg is not None:
                emb_info = {"model_name": cfg.model_name, "embed_dim": int(cfg.embed_dim)}

    eval_rows: list[dict[str, Any]] = []
    for case in override_cases + parallel_cases + masked_cases:
        qid = case["query_id"]
        gold = case["gold_ref"]
        pool50 = raw_pools.get(qid, [])[:50]
        slate12 = cands_by_qid.get(qid, [])[:12]

        rank_50: int | None = None
        for i, it in enumerate(pool50, 1):
            if ref_matches_gold(it["sefaria_ref"], gold):
                rank_50 = i
                break
        rank_12: int | None = None
        for i, it in enumerate(slate12, 1):
            if ref_matches_gold(it["sefaria_ref"], gold):
                rank_12 = i
                break

        best_rank = rank_12 if rank_12 is not None else rank_50
        eval_rows.append(
            {
                **case,
                "hit_50": rank_50 is not None or rank_12 is not None,
                "hit_12": rank_12 is not None,
                "rank_50": rank_50,
                "rank_12": rank_12,
                "best_rank": best_rank,
            }
        )

    # Hard negatives: rejected audits per maamar appearing in base_units Top-12 slate
    rejected_by_mid: dict[str, set[str]] = defaultdict(set)
    for aud in load_all_audits_raw():
        if aud.get("verdict") != "rejected":
            continue
        bi = aud.get("blind_inputs") or {}
        sm_ref = (bi.get("shem_mishmuel_ref") or "").strip()
        cand_ref = (bi.get("candidate_sefaria_ref") or "").strip()
        if not cand_ref or not sm_ref:
            continue
        for m_id, doc in shards.items():
            if doc.get("provenance", {}).get("sefaria_ref") and sm_ref.startswith(doc["provenance"]["sefaria_ref"]):
                rejected_by_mid[m_id].add(cand_ref)

    hn_total_slots = 0
    hn_hits = 0
    hn_samples: list[dict[str, str]] = []
    for mid in shards:
        rej_refs = rejected_by_mid.get(mid)
        if not rej_refs:
            continue
        slate = cands_by_qid.get(mid, [])[:12]
        for cand in slate:
            hn_total_slots += 1
            if any(ref_matches_gold(cand["sefaria_ref"], rr) for rr in rej_refs):
                hn_hits += 1
                if len(hn_samples) < 25:
                    hn_samples.append({"maamar_id": mid, "ref": cand["sefaria_ref"]})

    by_split: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_stream: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in eval_rows:
        by_split[r["split"]].append(r)
        by_stream[r["stream"]].append(r)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_tag": model_tag or emb_info["model_name"],
        "embedding_meta": emb_info,
        "use_dense": use_dense,
        "maamarim_evaluated": len(shards),
        "overall": _summarize_metrics(eval_rows),
        "hard_negatives": {
            "slots_checked": hn_total_slots,
            "hard_neg_hits_at_12": hn_hits,
            "hard_neg_rate_at_12": round((hn_hits / hn_total_slots), 4) if hn_total_slots else 0.0,
            "samples": hn_samples,
        },
        "by_split": {k: _summarize_metrics(v) for k, v in sorted(by_split.items())},
        "by_stream": {k: _summarize_metrics(v) for k, v in sorted(by_stream.items())},
    }
    return report


def print_comparison(cur: dict[str, Any], base: dict[str, Any]) -> None:
    print("\n=== Recall Comparison vs Baseline ===")
    print(f"Baseline: {base.get('model_tag')} ({base.get('generated_at', '')[:19]})")
    print(f"Current : {cur.get('model_tag')} ({cur.get('generated_at', '')[:19]})")
    print(
        f"{'Bucket/Stream':30s} {'N':>5s} {'R@50':>8s} {'dR@50':>8s} {'R@12':>8s} {'dR@12':>8s} {'MRR':>8s} {'dMRR':>8s}"
    )
    print("-" * 92)

    def _row(label: str, c: dict[str, Any], b: dict[str, Any]) -> None:
        r50, br50 = c.get("recall_at_50", 0.0), b.get("recall_at_50", 0.0)
        r12, br12 = c.get("recall_at_12", 0.0), b.get("recall_at_12", 0.0)
        mrr, bmrr = c.get("mrr", 0.0), b.get("mrr", 0.0)
        print(
            f"{label:30s} {c.get('count', 0):5d} "
            f"{r50:8.3f} {r50 - br50:+8.3f} "
            f"{r12:8.3f} {r12 - br12:+8.3f} "
            f"{mrr:8.3f} {mrr - bmrr:+8.3f}"
        )

    _row("OVERALL", cur.get("overall", {}), base.get("overall", {}))
    for k in sorted(set(cur.get("by_split", {})) | set(base.get("by_split", {}))):
        _row(f"split:{k[:24]}", cur.get("by_split", {}).get(k, {}), base.get("by_split", {}).get(k, {}))
    for k in sorted(set(cur.get("by_stream", {})) | set(base.get("by_stream", {}))):
        _row(f"stream:{k[:23]}", cur.get("by_stream", {}).get(k, {}), base.get("by_stream", {}).get(k, {}))
    chn = cur.get("hard_negatives", {})
    bhn = base.get("hard_negatives", {})
    print(
        f"HardNeg@12: {chn.get('hard_neg_rate_at_12', 0.0):.4f} "
        f"({chn.get('hard_neg_hits_at_12', 0)}/{chn.get('slots_checked', 0)}) vs "
        f"baseline {bhn.get('hard_neg_rate_at_12', 0.0):.4f} "
        f"(delta={chn.get('hard_neg_rate_at_12', 0.0) - bhn.get('hard_neg_rate_at_12', 0.0):+.4f})"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Non-leaking parallel retrieval evaluation harness")
    ap.add_argument("--out", help="Write evaluation JSON report to this path")
    ap.add_argument(
        "--no-dense", action="store_true", help="Disable dense vector search (lexical + anchor channels only)"
    )
    ap.add_argument("--compare", help="Optional baseline JSON report path to compare against")
    ap.add_argument("--limit-maamarim", type=int, default=0, help="Optional cap on maamarim for quick smoke runs")
    ap.add_argument("--max-masked-cits", type=int, default=100)
    ap.add_argument("--model-tag", default="")
    args = ap.parse_args()

    rep = evaluate_recall(
        use_dense=not args.no_dense,
        limit_maamarim=(args.limit_maamarim or None),
        max_masked_cits=args.max_masked_cits,
        model_tag=args.model_tag,
    )
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(out_p, rep)
        print(f"Wrote evaluation report -> {out_p}")

    ov = rep["overall"]
    hn = rep["hard_negatives"]
    print(
        f"[eval:{rep['model_tag']}] N={ov['count']} | R@50={ov['recall_at_50']:.3f} | "
        f"R@12={ov['recall_at_12']:.3f} | MRR={ov['mrr']:.3f} | HardNeg@12={hn['hard_neg_rate_at_12']:.4f}"
    )
    for st, m in sorted(rep["by_stream"].items()):
        print(
            f"  {st:26s} N={m['count']:4d} R@50={m['recall_at_50']:.3f} R@12={m['recall_at_12']:.3f} MRR={m['mrr']:.3f}"
        )

    if args.compare:
        comp_p = Path(args.compare)
        if not comp_p.exists():
            print(f"Baseline comparison file missing: {comp_p}")
            return 1
        base = json.loads(comp_p.read_text(encoding="utf-8"))
        print_comparison(rep, base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
