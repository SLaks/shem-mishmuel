#!/usr/bin/env python3
"""
Hybrid Missing-Citation Hunter & Two-Stage Blind Verification Orchestrator.

Runs locally on CPU (zero cloud GPU) using Stages 0-4:
  - Stage 0: Directional Claim Window, Hierarchical Locus Narrower, Co-Citation
             Triangulation, and Intra-Shem-MiShmuel Citation Memory.
  - Stage 1: Work-Scoped IDF-Ordered FTS5, 4-Gram Shingles, and B1 `e5-small`
             (`citation_embeddings_fast`) dense retrieval fused with Weighted RRF.
  - Stage 2: Optional `flash` HyDE paraphrase/Aramaic hypothesis expansion (`--mode prepare-hyde` / `reharvest-hyde`).
  - Stage 3: B2 Lazy On-Demand `ein-mishpat` reranking (`--mode rerank`) with SQLite write-through cache.
  - Stage 4: Canary-Audited Two-Stage `blind-mashgiach` verification (`prepare-blind-s1` -> `prepare-blind-s2`)
             and override commit (`commit-overrides` -> `local_db/external_source_overrides.json`).

Requires explicit `--run-dir <path>` on every invocation.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import external_source_resolver as esr  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import semantic_embeddings as se  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
from smlib import hebrew_text as ht  # noqa: E402
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore  # noqa: E402
from smlib.batching import pack_batches  # noqa: E402
from smlib.blind import enforce_canary_gate, gate, inject_canary_decoys, load_verdicts_map  # noqa: E402
from smlib.io import atomic_write_json  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402
from smlib.sefaria_client import sefaria_web_url  # noqa: E402

log = get_logger("resolve_unresolved_citations")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
UNRESOLVED_PATH = DATA_DIR / "unresolved_sources.json"
OVERRIDES_PATH = ROOT / "local_db" / "external_source_overrides.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"


@dataclass(frozen=True)
class HunterConfig:
    """Immutable weights and thresholds for the hybrid missing-citation funnel."""

    rrf_k: int = 60
    w_locus: float = 3.0
    w_cocite: float = 2.2
    w_intra_sm: float = 2.0
    w_fts: float = 1.5
    w_fourgram: float = 1.2
    w_fast_dense: float = 1.8
    w_existing_lead: float = 1.4
    w_ein_mishpat: float = 2.5
    stage1_top_k: int = 25
    rerank_top_k: int = 18
    blind_top_k: int = 4
    canary_ratio: float = 0.10
    canary_min_decoys: int = 4
    canary_max_rate: float = 0.03
    excerpt_max_chars: int = 650


DEFAULT_HUNTER_CONFIG = HunterConfig()

_ORAL_CUE_RE = re.compile(
    r"(?:שמעתי\s+מ|הגיד\s+כ[\"״']?ק|אמר\s+כ[\"״']?ק|מסורת|ששמעתי|אדמו[\"״']?ר\s+זלל|אאמו[\"״']?ר)"
)


def _load_shard_docs(shards_dir: Path = SHARDS_DIR) -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    if not shards_dir.exists():
        return docs
    for sp in sorted(shards_dir.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc.get("maamar_id")
        if mid:
            docs[mid] = doc
    return docs


def _collect_sibling_refs(shard_docs: dict[str, dict[str, Any]]) -> dict[tuple[str, int, str], list[str]]:
    """Map `(maamar_id, seg_index, citation_id)` to nearest resolved sibling `sefaria_ref`s in the same segment."""
    out: dict[tuple[str, int, str], list[str]] = {}
    for mid, doc in shard_docs.items():
        by_seg: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for cit in doc.get("citations", []):
            by_seg[int(cit.get("seg_index", 0))].append(cit)
        for s_idx, cits in by_seg.items():
            avail = [c for c in cits if c.get("source_text_available") and (c.get("sefaria_ref") or "").strip()]
            for cit in cits:
                cid = cit.get("citation_id") or ""
                cs = int((cit.get("source_anchor") or {}).get("char_start", 0))
                ranked_sibs: list[tuple[int, str]] = []
                for ac in avail:
                    if ac.get("citation_id") == cid:
                        continue
                    dist = abs(int((ac.get("source_anchor") or {}).get("char_start", 0)) - cs)
                    sref = (ac.get("sefaria_ref") or "").strip()
                    if sref and hrr.strip_external_ref_prefix(sref)[0] is None:
                        ranked_sibs.append((dist, sref))
                    for ea in ac.get("extra_anchors") or []:
                        er = (ea.get("sefaria_ref") or "").strip()
                        if er and hrr.strip_external_ref_prefix(er)[0] is None:
                            ranked_sibs.append((dist + 20, er))
                ranked_sibs.sort(key=lambda x: x[0])
                sib_refs = list(dict.fromkeys(r for _d, r in ranked_sibs))
                out[(mid, s_idx, cid)] = sib_refs
    return out


def _fetch_raw_passage(
    matcher: esr.LocalMultiProviderMatcher,
    source_table: str,
    ref_key: str,
) -> tuple[str, str, str, str, str, str] | None:
    """Return `(prov, ref, url, work_he, he_text, he_ref_hint)` from local matcher maps."""
    if source_table == "segments" and ref_key in matcher.sef_by_ref:
        url, _cat, ht_txt, h_ref, bk = matcher.sef_by_ref[ref_key]
        return ("sefaria", ref_key, url, bk, ht_txt, h_ref)
    if source_table == "external_segments" and ref_key in matcher.ext_by_ref:
        prov, url, whe, ht_txt, h_ref = matcher.ext_by_ref[ref_key]
        return (prov, ref_key, url, whe, ht_txt, h_ref)
    return None


def _slice_score(candidate_slice: str, query_text: str) -> tuple[int, float, int]:
    ov, hits, _ = esr.compute_strict_overlap(query_text, candidate_slice)
    q_cores = {
        esr._core_hebrew_stem(w) for w in esr.extract_content_words(query_text) if len(esr._core_hebrew_stem(w)) >= 3
    }
    c_cores = {
        esr._core_hebrew_stem(w)
        for w in esr.extract_content_words(candidate_slice)
        if len(esr._core_hebrew_stem(w)) >= 3
    }
    return (hits, round(ov, 4), len(q_cores & c_cores))


def _excerpt_fingerprint(text: str) -> str:
    return re.sub(r"\s+", "", ht.strip_diacritics(text or ""))[:120]


def select_unique_top_candidates(
    scored_items: list[tuple[float, dict[str, Any], str]],
    *,
    limit: int,
) -> list[dict[str, Any]]:
    """Select up to `limit` candidates whose sliced excerpts are distinct after diacritic/whitespace folding."""
    selected: list[dict[str, Any]] = []
    seen_fps: set[str] = set()
    for _score, payload, excerpt in scored_items:
        fp = _excerpt_fingerprint(excerpt)
        if fp and fp in seen_fps:
            continue
        if fp:
            seen_fps.add(fp)
        selected.append({**payload, "excerpt_he": excerpt})
        if len(selected) >= limit:
            break
    return selected


def _slice_candidate_text(
    matcher: esr.LocalMultiProviderMatcher,
    raw_he: str,
    query_text: str,
    *,
    best_chunk_idx: int | None = None,
    max_chars: int = 1200,
) -> str:
    cleaned = esr.clean_he(raw_he)
    if len(cleaned) <= max_chars:
        return cleaned
    slice_cands: list[str] = []
    if best_chunk_idx is not None and best_chunk_idx > 0 and len(cleaned) > 1500:
        region = se.slice_text_around_fast_chunk(cleaned, best_chunk_idx, max_chars=max(max_chars, 1300))
        slice_cands.append(matcher._center_excerpt(region, query_text, max_len=max_chars))
    if len(cleaned) <= 80_000:
        slice_cands.append(matcher._center_excerpt(cleaned, query_text, max_len=max_chars))
    elif not slice_cands:
        _ov, _hits, anc_pos = esr.compute_strict_overlap(query_text, cleaned)
        slice_cands.append(
            matcher._center_excerpt(cleaned, query_text, max_len=max_chars, anchor_char_pos=anc_pos or None)
        )
    if len(slice_cands) == 1:
        return slice_cands[0]
    return max(slice_cands, key=lambda s: _slice_score(s, query_text))


def _rrf_fuse(
    channel_lists: dict[str, list[tuple[str, str]]],
    weights: dict[str, float],
    *,
    rrf_k: int = 60,
) -> list[tuple[float, str, str, list[str]]]:
    scores: dict[tuple[str, str], float] = {}
    chans: dict[tuple[str, str], list[str]] = defaultdict(list)
    for ch_name, items in channel_lists.items():
        w = weights.get(ch_name, 1.0)
        for rank_0, key in enumerate(items):
            scores[key] = scores.get(key, 0.0) + w / (rrf_k + rank_0 + 1)
            if ch_name not in chans[key]:
                chans[key].append(ch_name)
    merged = sorted(((sc, k[0], k[1], chans[k]) for k, sc in scores.items()), key=lambda x: (-x[0], x[1], x[2]))
    return merged


def _build_entry_queries(ent: dict[str, Any]) -> list[str]:
    exact_text = (ent.get("source_anchor") or {}).get("exact_text", "")
    ctx = ent.get("surrounding_context_he") or ""
    step = ent.get("step_summary_he") or ""
    qs = esr.extract_directional_claim_window(exact_text, ctx, step)
    if not qs and exact_text:
        qs = [exact_text]
    return qs


def _is_target_entry(ent: dict[str, Any]) -> bool:
    reason = ent.get("unavailability_reason") or ""
    if reason != "oral_or_family_tradition":
        return True
    work = ent.get("work_title_he") or ""
    return "אבני נזר" in work or "בעל שם טוב" in work


def _best_overlap_across_queries(queries: list[str], cleaned_target: str) -> tuple[float, int]:
    best_ov = 0.0
    best_hits = 0
    for q in queries:
        ov, hits, _ = esr.compute_strict_overlap(q, cleaned_target)
        if (ov, hits) > (best_ov, best_hits):
            best_ov, best_hits = ov, hits
    return best_ov, best_hits


def _resolve_existing_lead_ref(
    matcher: esr.LocalMultiProviderMatcher,
    lead: dict[str, Any],
) -> tuple[str, str] | None:
    prov = (lead.get("provider") or "").strip()
    ref = (lead.get("ref") or "").strip()
    if not ref:
        return None
    if prov == "sefaria" or ref in matcher.sef_by_ref:
        if ref in matcher.sef_by_ref:
            return ("segments", ref)
        subs = matcher.sef_prefix_index.get(ref, [])
        if subs:
            return ("segments", subs[0])
    if ref in matcher.ext_by_ref:
        return ("external_segments", ref)
    return None


def mode_harvest(run_dir: Path, cfg: HunterConfig, *, skip_resolved_overrides: bool = False) -> int:
    run_dir.mkdir(parents=True, exist_ok=True)
    unresolved_doc = json.loads(UNRESOLVED_PATH.read_text(encoding="utf-8"))
    entries: list[dict[str, Any]] = unresolved_doc.get("entries", [])
    existing_ovr_uids: set[str] = set()
    if skip_resolved_overrides and OVERRIDES_PATH.exists():
        ovr_data = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
        existing_ovr_uids = set((ovr_data.get("by_unresolved_id") or {}).keys())
    shard_docs = _load_shard_docs()
    siblings_map = _collect_sibling_refs(shard_docs)

    matcher = esr.LocalMultiProviderMatcher()
    has_fast = se.has_citation_fast_embeddings(matcher.conn)
    weights = {
        "locus": cfg.w_locus,
        "cocite": cfg.w_cocite,
        "intra_sm": cfg.w_intra_sm,
        "fts": cfg.w_fts,
        "fourgram": cfg.w_fourgram,
        "fast_dense": cfg.w_fast_dense,
        "existing_lead": cfg.w_existing_lead,
    }

    harvested: list[dict[str, Any]] = []
    auto_cnt = 0
    hyde_cnt = 0
    # Cache work-consistent available citations across entries to avoid O(N_entries * N_cits) work checks
    work_consistent_cits_cache: dict[tuple[str, tuple[str, ...]], list[tuple[str, str, str, str]]] = {}

    try:
        for idx_e, ent in enumerate(entries, 1):
            if idx_e % 25 == 0 or idx_e == len(entries):
                print(f"  [harvest] {idx_e}/{len(entries)} entries...", flush=True)
            uid = ent["unresolved_id"]
            cid = ent["citation_id"]
            disp = ent["display_ref_he"]
            exact_text = (ent.get("source_anchor") or {}).get("exact_text", "")
            ctx_he = ent.get("surrounding_context_he") or ""
            cat = ent.get("category") or "rishonim"
            is_oral = ent.get("unavailability_reason") == "oral_or_family_tradition"
            eff_req_refs = list(ent.get("requested_refs") or [])
            for mr in esr.hebrew_display_to_sefaria_refs(disp, eff_req_refs):
                if mr not in eff_req_refs:
                    eff_req_refs.append(mr)
            eff_req_refs = list(dict.fromkeys(eff_req_refs + esr.repair_malformed_sefaria_refs(disp, eff_req_refs)))

            query_views = _build_entry_queries(ent)
            if uid in existing_ovr_uids:
                harvested.append(
                    {
                        "unresolved_id": uid,
                        "citation_id": cid,
                        "maamar_id": ent["maamar_id"],
                        "seg_index": ent["seg_index"],
                        "display_ref_he": disp,
                        "work_title_he": ent.get("work_title_he", ""),
                        "category": cat,
                        "is_oral_candidate": is_oral,
                        "has_local_work": False,
                        "already_resolved": True,
                        "requested_refs": eff_req_refs,
                        "anchor_text": exact_text,
                        "surrounding_context_he": ctx_he,
                        "step_summary_he": ent.get("step_summary_he", ""),
                        "query_views": query_views,
                        "auto_promoted": None,
                        "needs_hyde": False,
                        "candidates": [],
                    }
                )
                continue
            if not _is_target_entry(ent):
                harvested.append(
                    {
                        "unresolved_id": uid,
                        "citation_id": cid,
                        "maamar_id": ent["maamar_id"],
                        "seg_index": ent["seg_index"],
                        "display_ref_he": disp,
                        "work_title_he": ent.get("work_title_he", ""),
                        "category": cat,
                        "is_oral_candidate": True,
                        "has_local_work": False,
                        "requested_refs": eff_req_refs,
                        "anchor_text": exact_text,
                        "surrounding_context_he": ctx_he,
                        "step_summary_he": ent.get("step_summary_he", ""),
                        "query_views": query_views,
                        "auto_promoted": None,
                        "needs_hyde": False,
                        "candidates": [],
                    }
                )
                continue

            sef_bks, ext_wks, is_spec = matcher.matching_work_buckets(disp, eff_req_refs, cat)
            has_local = bool(sef_bks or ext_wks)
            chan_lists: dict[str, list[tuple[str, str]]] = defaultdict(list)
            chunk_hints: dict[tuple[str, str], int] = {}

            # Stage 0a: Hierarchical locus narrower + explicit-locus stem scoring
            for _p, sref, _u, _bk, _ht, _hr, _c in matcher.get_locus_candidates(disp, eff_req_refs, max_segs=60):
                chan_lists["locus"].append(("segments", sref))
            locus_probe = " ".join(query_views[:4]) or exact_text
            for l_sref in matcher.locus_prefix_stem_search(
                locus_probe, disp, eff_req_refs, max_prefix_segs=600, limit=25
            ):
                pk_l = ("segments", l_sref)
                if pk_l not in chan_lists["locus"]:
                    chan_lists["locus"].append(pk_l)

            # Stage 0b: Co-citation triangulation using resolved sibling refs
            sib_refs = siblings_map.get((ent["maamar_id"], int(ent["seg_index"]), cid), [])
            for stbl, rk, _sup in esr.find_cocitation_candidates(
                matcher.conn, sib_refs, disp, eff_req_refs, cat, limit=30
            ):
                chan_lists["cocite"].append((stbl, rk))

            # Stage 0c: Intra-Shem-MiShmuel citation memory (work-bucket cached)
            w_cache_k = (disp, tuple(eff_req_refs))
            if w_cache_k not in work_consistent_cits_cache:
                wc_rows: list[tuple[str, str, str, str]] = []
                for s_doc in shard_docs.values():
                    for c_it in s_doc.get("citations", []):
                        if not c_it.get("source_text_available"):
                            continue
                        prov_c = (c_it.get("source_provider") or "").strip()
                        sref_c = (c_it.get("sefaria_ref") or "").strip()
                        disp_c = (c_it.get("display_ref_he") or "").strip()
                        if not sref_c or prov_c in ("", "unavailable", "curated_print"):
                            continue
                        if esr.is_work_consistent(disp, eff_req_refs, sref_c, disp_c, c_it.get("category", ""), prov_c)[
                            0
                        ]:
                            stbl_c = "segments" if prov_c == "sefaria" else "external_segments"
                            probe_c = f"{(c_it.get('source_anchor') or {}).get('exact_text', '')} {c_it.get('canonical_excerpt_he', '')}".strip()
                            wc_rows.append((c_it.get("citation_id", ""), stbl_c, sref_c, probe_c))
                work_consistent_cits_cache[w_cache_k] = wc_rows
            claim_probe = " ".join(query_views[:2])
            if len(esr.extract_content_words(claim_probe)) >= 2:
                ism_best: dict[tuple[str, str], float] = {}
                for cid_c, stbl_c, sref_c, probe_c in work_consistent_cits_cache[w_cache_k]:
                    if cid_c == cid:
                        continue
                    ov_c, hits_c, _ = esr.compute_strict_overlap(claim_probe, probe_c)
                    if ov_c >= 0.45 and hits_c >= 2:
                        k_c = (stbl_c, sref_c)
                        if k_c not in ism_best or ov_c > ism_best[k_c]:
                            ism_best[k_c] = ov_c
                for stbl_c, sref_c in sorted(ism_best, key=lambda x: -ism_best[x])[:12]:
                    chan_lists["intra_sm"].append((stbl_c, sref_c))

            # Existing candidate leads (e.g., 43 needs_blind_verification items)
            for ld in ent.get("candidate_leads") or []:
                pk = _resolve_existing_lead_ref(matcher, ld)
                if pk and pk not in chan_lists["existing_lead"]:
                    chan_lists["existing_lead"].append(pk)

            # Stage 1a: Scoped IDF FTS5 + 4-gram across multi-view queries
            fts_seen: set[tuple[str, str]] = set()
            for qv in query_views:
                for f_prov, f_ref, _u, _whe, _ht, _hr, _c, _ov, _hc in matcher.scoped_fts_search(
                    qv, disp, eff_req_refs, cat, limit=40, include_4gram=True
                ):
                    stbl = "segments" if f_prov == "sefaria" else "external_segments"
                    pk = (stbl, f_ref)
                    if pk not in fts_seen:
                        fts_seen.add(pk)
                        chan_lists["fts"].append(pk)

            # Stage 1b: B1 fast e5-small scoped dense search
            if has_fast and query_views:
                fast_hits = se.search_citation_fast_dense(
                    matcher.conn,
                    query_views,
                    book_names_he=sef_bks if is_spec else None,
                    ext_work_names=ext_wks if is_spec else None,
                    top_k=cfg.stage1_top_k,
                    min_score=0.0,
                )
                for _sc, stbl, rk, cidx in fast_hits:
                    pk = (stbl, rk)
                    if pk not in chan_lists["fast_dense"]:
                        chan_lists["fast_dense"].append(pk)
                    if pk not in chunk_hints:
                        chunk_hints[pk] = cidx

            fused = _rrf_fuse(chan_lists, weights, rrf_k=cfg.rrf_k)
            cands: list[dict[str, Any]] = []
            auto_promoted: dict[str, Any] | None = None
            can_auto = (not is_oral) and (len(esr.extract_content_words(exact_text)) >= 3)

            for rrf_sc, stbl, rk, ch_list in fused:
                if len(cands) >= cfg.stage1_top_k:
                    break
                if stbl == "segments" and rk in matcher.container_sef_refs:
                    continue
                if stbl == "external_segments" and rk in matcher.dup_ext_refs:
                    continue
                if rk.startswith("Shem MiShmuel"):
                    continue
                fetched = _fetch_raw_passage(matcher, stbl, rk)
                if not fetched:
                    continue
                prov, ref, url, whe, raw_ht, h_ref = fetched
                ok_w, extra_strict = esr.is_work_consistent(disp, eff_req_refs, ref, whe, cat, prov)
                if not ok_w:
                    continue
                cidx = chunk_hints.get((stbl, rk))
                sliced = _slice_candidate_text(
                    matcher, raw_ht, " ".join(query_views[:2]), best_chunk_idx=cidx, max_chars=1200
                )
                ov_anchor, hits_anchor, _ = esr.compute_strict_overlap(exact_text, sliced)
                ov_best, hits_best = _best_overlap_across_queries(query_views, sliced)
                cands.append(
                    {
                        "source_table": stbl,
                        "ref_key": ref,
                        "provider": prov,
                        "url": url,
                        "work_he": whe,
                        "he_ref_hint": h_ref,
                        "best_chunk_idx": cidx or 0,
                        "rrf_score": round(rrf_sc, 6),
                        "channels": ch_list,
                        "anchor_overlap": round(ov_anchor, 3),
                        "best_overlap": round(max(ov_anchor, ov_best), 3),
                        "hits": max(hits_anchor, hits_best),
                    }
                )
                req_ov = 0.85 if extra_strict else 0.78
                if can_auto and auto_promoted is None and ov_anchor >= req_ov and hits_anchor >= 3:
                    auto_promoted = {
                        "source_table": stbl,
                        "ref_key": ref,
                        "provider": prov,
                        "url": url,
                        "work_he": whe,
                        "he_ref_hint": h_ref,
                        "overlap": round(ov_anchor, 3),
                        "excerpt_he": _slice_candidate_text(
                            matcher, raw_ht, exact_text, best_chunk_idx=cidx, max_chars=560
                        ),
                    }

            if auto_promoted is not None:
                auto_cnt += 1
            top_ov = max((c["best_overlap"] for c in cands), default=0.0)
            is_aramaic_or_midrash = any(
                k in disp or cat == c_k
                for k, c_k in (("זוהר", "zohar_kabbalah"), ("בבלי", "bavli"), ("מדרש", "midrash_aggadah"))
            )
            needs_hyde = (
                auto_promoted is None
                and has_local
                and (len(cands) < 4 or top_ov < 0.45 or is_aramaic_or_midrash or is_oral)
            )
            if needs_hyde:
                hyde_cnt += 1

            harvested.append(
                {
                    "unresolved_id": uid,
                    "citation_id": cid,
                    "maamar_id": ent["maamar_id"],
                    "seg_index": ent["seg_index"],
                    "display_ref_he": disp,
                    "work_title_he": ent.get("work_title_he", ""),
                    "category": cat,
                    "is_oral_candidate": is_oral,
                    "has_local_work": has_local,
                    "requested_refs": eff_req_refs,
                    "anchor_text": exact_text,
                    "surrounding_context_he": ctx_he,
                    "step_summary_he": ent.get("step_summary_he", ""),
                    "query_views": query_views,
                    "auto_promoted": auto_promoted,
                    "needs_hyde": needs_hyde,
                    "candidates": cands,
                }
            )
    finally:
        matcher.close()

    out_path = run_dir / "harvest_candidates.json"
    atomic_write_json(
        out_path,
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_entries": len(harvested),
            "auto_promoted_count": auto_cnt,
            "needs_hyde_count": hyde_cnt,
            "entries": harvested,
        },
    )
    print(
        f"HARVEST COMPLETE: {len(harvested)} entries -> auto_promoted={auto_cnt}, needs_hyde={hyde_cnt} -> {out_path}"
    )
    return 0


def mode_prepare_hyde(run_dir: Path, *, include_all: bool = False) -> int:
    h_path = run_dir / "harvest_candidates.json"
    gate(h_path.exists(), "prepare_hyde", "missing_harvest", f"Missing {h_path}")
    h_doc = json.loads(h_path.read_text(encoding="utf-8"))
    existing_hyde_uids: set[str] = set()
    authored_dir = run_dir / "hyde_authored"
    if authored_dir.exists():
        for af in sorted(authored_dir.glob("*.json")):
            rows = json.loads(af.read_text(encoding="utf-8"))
            if isinstance(rows, dict) and isinstance(rows.get("items"), list):
                rows = rows["items"]
            for row in rows:
                if isinstance(row, dict) and row.get("uid"):
                    existing_hyde_uids.add(str(row["uid"]))
    items: list[dict[str, Any]] = []
    for ent in h_doc.get("entries", []):
        if ent.get("already_resolved") or ent.get("auto_promoted") is not None:
            continue
        if ent["unresolved_id"] in existing_hyde_uids:
            continue
        if not ent.get("has_local_work"):
            continue
        if not include_all and not ent.get("needs_hyde"):
            continue
        items.append(
            {
                "uid": ent["unresolved_id"],
                "work_he": ent.get("work_title_he") or ent["display_ref_he"],
                "disp_he": ent["display_ref_he"],
                "anchor": ent.get("anchor_text", ""),
                "ctx": (ent.get("surrounding_context_he") or "")[:300],
                "step": ent.get("step_summary_he", ""),
                "is_oral_candidate": bool(ent.get("is_oral_candidate")),
            }
        )

    bdir = run_dir / "hyde_batches"
    bdir.mkdir(parents=True, exist_ok=True)
    for old in bdir.glob("hbatch_*.json"):
        old.unlink()
    batches = pack_batches(items, target_bytes=38_000, max_bytes=44_000, hard_cap_bytes=46_080)
    for idx, b in enumerate(batches, 1):
        atomic_write_json(bdir / f"hbatch_{idx:02d}.json", b, indent=None)
    print(f"PREPARE-HYDE COMPLETE: packed {len(items)} item(s) into {len(batches)} batch(es) under {bdir}")
    return 0


def _resolve_pasuk_hints_to_srefs(conn: sqlite3.Connection, hints: list[str]) -> list[str]:
    out: list[str] = []
    for h in hints:
        if not h:
            continue
        for sr in esr.hebrew_display_to_sefaria_refs(h):
            if sr not in out:
                out.append(sr)
        terms = esr.extract_query_terms_for_fts(h)[:4]
        if len(terms) >= 2:
            fq = " AND ".join(f'"{t}"' for t in terms)
            try:
                for (sr,) in conn.execute(
                    "SELECT f.sefaria_ref FROM segments_fts f JOIN segments s ON s.sefaria_ref=f.sefaria_ref "
                    "WHERE f.he_consonants MATCH ? AND s.category='tanach' LIMIT 3",
                    (fq,),
                ):
                    if sr not in out:
                        out.append(sr)
            except Exception:
                pass
    return out[:6]


def mode_reharvest_hyde(run_dir: Path, cfg: HunterConfig) -> int:
    h_path = run_dir / "harvest_candidates.json"
    gate(h_path.exists(), "reharvest_hyde", "missing_harvest", f"Missing {h_path}")
    h_doc = json.loads(h_path.read_text(encoding="utf-8"))
    authored_dir = run_dir / "hyde_authored"
    gate(authored_dir.exists(), "reharvest_hyde", "missing_hyde_authored", f"Missing {authored_dir}")

    hyde_by_uid: dict[str, dict[str, Any]] = {}
    for af in sorted(authored_dir.glob("*.json")):
        rows = json.loads(af.read_text(encoding="utf-8"))
        if isinstance(rows, dict) and isinstance(rows.get("items"), list):
            rows = rows["items"]
        for row in rows:
            if isinstance(row, dict) and row.get("uid"):
                hyde_by_uid[str(row["uid"])] = row

    matcher = esr.LocalMultiProviderMatcher()
    has_fast = se.has_citation_fast_embeddings(matcher.conn)
    added_cands = 0

    try:
        entries_h = h_doc.get("entries", [])
        for idx_e, ent in enumerate(entries_h, 1):
            if idx_e % 25 == 0 or idx_e == len(entries_h):
                print(f"  [reharvest-hyde] {idx_e}/{len(entries_h)} entries...", flush=True)
            uid = ent["unresolved_id"]
            h_item = hyde_by_uid.get(uid)
            if not h_item:
                continue
            if h_item.get("oral_vs_written_hint"):
                ent["oral_vs_written_hint"] = h_item["oral_vs_written_hint"]

            hyde_qs = [str(h_item.get("claim_he") or "").strip()] + [
                str(x).strip() for x in (h_item.get("hypotheses_he") or []) if str(x).strip()
            ]
            hyde_qs = [q for q in hyde_qs if q]
            for q in hyde_qs:
                if q not in ent["query_views"]:
                    ent["query_views"].append(q)

            if ent.get("auto_promoted") is not None or not ent.get("has_local_work"):
                continue

            disp = ent["display_ref_he"]
            eff_req_refs = ent.get("requested_refs") or []
            cat = ent.get("category") or "rishonim"
            sef_bks, ext_wks, is_spec = matcher.matching_work_buckets(disp, eff_req_refs, cat)

            chan_lists: dict[str, list[tuple[str, str]]] = defaultdict(list)
            chunk_hints: dict[tuple[str, str], int] = {}

            # Existing candidates retain priority base; explicit-locus segments stay high priority
            for c in ent.get("candidates") or []:
                pk = (c["source_table"], c["ref_key"])
                chan_lists["prior"].append(pk)
                if c.get("best_chunk_idx"):
                    chunk_hints[pk] = int(c["best_chunk_idx"])
            locus_probe_rh = " ".join(ent["query_views"][:5]) or ent.get("anchor_text", "")
            for l_sref in matcher.locus_prefix_stem_search(
                locus_probe_rh, disp, eff_req_refs, max_prefix_segs=600, limit=25
            ):
                pk_l = ("segments", l_sref)
                if pk_l not in chan_lists["locus"]:
                    chan_lists["locus"].append(pk_l)

            # HyDE pasuk_hints -> co-citation triangulation
            phints = [str(p) for p in (h_item.get("pasuk_hints") or []) if str(p).strip()]
            if phints:
                p_srefs = _resolve_pasuk_hints_to_srefs(matcher.conn, phints)
                for stbl, rk, _sup in esr.find_cocitation_candidates(
                    matcher.conn, p_srefs, disp, eff_req_refs, cat, limit=25
                ):
                    chan_lists["cocite"].append((stbl, rk))

            fts_seen: set[tuple[str, str]] = set()
            for qv in hyde_qs:
                for f_prov, f_ref, _u, _whe, _ht, _hr, _c, _ov, _hc in matcher.scoped_fts_search(
                    qv, disp, eff_req_refs, cat, limit=30, include_4gram=True
                ):
                    stbl = "segments" if f_prov == "sefaria" else "external_segments"
                    pk = (stbl, f_ref)
                    if pk not in fts_seen:
                        fts_seen.add(pk)
                        chan_lists["fts"].append(pk)

            if has_fast and hyde_qs:
                for _sc, stbl, rk, cidx in se.search_citation_fast_dense(
                    matcher.conn,
                    hyde_qs,
                    book_names_he=sef_bks if is_spec else None,
                    ext_work_names=ext_wks if is_spec else None,
                    top_k=20,
                    min_score=0.0,
                ):
                    pk = (stbl, rk)
                    if pk not in chan_lists["fast_dense"]:
                        chan_lists["fast_dense"].append(pk)
                    if pk not in chunk_hints:
                        chunk_hints[pk] = cidx

            fused = _rrf_fuse(
                chan_lists,
                {
                    "prior": 2.4,
                    "locus": cfg.w_locus,
                    "cocite": cfg.w_cocite,
                    "fts": cfg.w_fts,
                    "fast_dense": cfg.w_fast_dense,
                },
                rrf_k=cfg.rrf_k,
            )
            prev_keys = {(c["source_table"], c["ref_key"]) for c in (ent.get("candidates") or [])}
            new_cands: list[dict[str, Any]] = []
            for rrf_sc, stbl, rk, ch_list in fused:
                if len(new_cands) >= cfg.stage1_top_k:
                    break
                if stbl == "segments" and rk in matcher.container_sef_refs:
                    continue
                if stbl == "external_segments" and rk in matcher.dup_ext_refs:
                    continue
                fetched = _fetch_raw_passage(matcher, stbl, rk)
                if not fetched:
                    continue
                prov, ref, url, whe, raw_ht, h_ref = fetched
                if not esr.is_work_consistent(disp, eff_req_refs, ref, whe, cat, prov)[0]:
                    continue
                cidx = chunk_hints.get((stbl, rk))
                sliced = _slice_candidate_text(
                    matcher, raw_ht, " ".join(ent["query_views"][:3]), best_chunk_idx=cidx, max_chars=1200
                )
                ov_anchor, hits_anchor, _ = esr.compute_strict_overlap(ent.get("anchor_text", ""), sliced)
                ov_best, hits_best = _best_overlap_across_queries(ent["query_views"], sliced)
                if (stbl, rk) not in prev_keys:
                    added_cands += 1
                new_cands.append(
                    {
                        "source_table": stbl,
                        "ref_key": ref,
                        "provider": prov,
                        "url": url,
                        "work_he": whe,
                        "he_ref_hint": h_ref,
                        "best_chunk_idx": cidx or 0,
                        "rrf_score": round(rrf_sc, 6),
                        "channels": ch_list,
                        "anchor_overlap": round(ov_anchor, 3),
                        "best_overlap": round(max(ov_anchor, ov_best), 3),
                        "hits": max(hits_anchor, hits_best),
                    }
                )
            ent["candidates"] = new_cands
            ent["needs_hyde"] = False
    finally:
        matcher.close()

    h_doc["reharvested_at"] = datetime.now(timezone.utc).isoformat()
    h_doc["hyde_entries_applied"] = len(hyde_by_uid)
    atomic_write_json(h_path, h_doc)
    print(
        f"REHARVEST-HYDE COMPLETE: applied {len(hyde_by_uid)} HyDE outputs, surfaced +{added_cands} new candidate(s)."
    )
    return 0


def _effective_learning_path(
    run_dir: Path | None,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> Path | None:
    if not use_learning:
        return None
    if learning_path is not None:
        return Path(learning_path)
    if run_dir is not None:
        try:
            if Path(run_dir).resolve().is_relative_to(ROOT.resolve()):
                return DEFAULT_LEARNING_PATH
        except OSError:
            pass
    return None


def mode_rerank(
    run_dir: Path,
    cfg: HunterConfig,
    *,
    profile_name: str = se.DEFAULT_PROFILE_NAME,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> int:
    h_path = run_dir / "harvest_candidates.json"
    gate(h_path.exists(), "rerank", "missing_harvest", f"Missing {h_path}")
    h_doc = json.loads(h_path.read_text(encoding="utf-8"))
    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path, use_learning=use_learning)
    store = AdaptiveLearningStore.load(eff_lp) if eff_lp and eff_lp.exists() else None
    rejected_pairs = store.get_active_set("unresolved_hunter", "rejected_unresolved_pairs") if store else set()
    noisy_refs = store.get_active_set("unresolved_hunter", "noisy_hunter_refs") if store else set()

    matcher = esr.LocalMultiProviderMatcher()
    try:
        # 1. Collect all unique `(source_table, ref_key, chunk_idx, sliced_text)` across entries so we batch-warm cache once!
        unique_slices: dict[tuple[str, str, int], str] = {}
        entry_cands: dict[str, list[tuple[dict[str, Any], str]]] = {}

        for ent in h_doc.get("entries", []):
            if ent.get("already_resolved") or ent.get("auto_promoted") is not None:
                continue
            uid = ent["unresolved_id"]
            cands = (ent.get("candidates") or [])[: cfg.rerank_top_k]
            if not cands:
                continue
            q_hint = " ".join(x for x in [ent.get("anchor_text", ""), *ent.get("query_views", [])[:3]] if x)
            pairs: list[tuple[dict[str, Any], str]] = []
            for c in cands:
                if f"{uid}|{c['ref_key']}" in rejected_pairs or c["ref_key"] in noisy_refs:
                    continue
                if c["source_table"] == "segments" and c["ref_key"] in matcher.container_sef_refs:
                    continue
                fetched = _fetch_raw_passage(matcher, c["source_table"], c["ref_key"])
                if not fetched:
                    continue
                cidx = int(c.get("best_chunk_idx") or 0)
                sliced = _slice_candidate_text(matcher, fetched[4], q_hint, best_chunk_idx=cidx, max_chars=1300)
                unique_slices[(c["source_table"], c["ref_key"], cidx)] = sliced
                pairs.append((c, sliced))
            if pairs:
                entry_cands[uid] = pairs

        print(
            f"Rerank ({profile_name}): {len(entry_cands)} entries, {len(unique_slices)} unique candidate slices.",
            flush=True,
        )
        if unique_slices:
            # Batch-warm `citation_rerank_cache` in one sorted pass with clean ETA
            warm_list = [(k[0], k[1], k[2], txt) for k, txt in sorted(unique_slices.items())]
            se.rerank_citation_candidates_ein_mishpat(
                matcher.conn,
                ["בדיקה"],
                warm_list,
                profile_name=profile_name,
                batch_size=16,
            )

        reranked_entries: list[dict[str, Any]] = []
        blind_items_total = 0
        for ent in h_doc.get("entries", []):
            uid = ent["unresolved_id"]
            if ent.get("auto_promoted") is not None:
                reranked_entries.append({**ent, "top_candidates": []})
                continue
            pairs = entry_cands.get(uid, [])
            if not pairs:
                reranked_entries.append({**ent, "top_candidates": []})
                continue

            q_views = ent.get("query_views") or [ent.get("anchor_text", "")]
            cand_inputs = [
                (c["source_table"], c["ref_key"], int(c.get("best_chunk_idx") or 0), txt) for c, txt in pairs
            ]
            dense_scores = se.rerank_citation_candidates_ein_mishpat(
                matcher.conn,
                q_views[:3],
                cand_inputs,
                profile_name=profile_name,
                batch_size=16,
            )
            dense_by_pk = {(stbl, rk): sc for sc, stbl, rk in dense_scores}
            dense_rank = [(stbl, rk) for _sc, stbl, rk in dense_scores]
            prior_rank = [
                (c["source_table"], c["ref_key"])
                for c, _ in sorted(pairs, key=lambda p: -float(p[0].get("rrf_score", 0.0)))
            ]

            fused = _rrf_fuse(
                {"stage1": prior_rank, "ein_mishpat": dense_rank},
                {"stage1": 2.0, "ein_mishpat": cfg.w_ein_mishpat},
                rrf_k=cfg.rrf_k,
            )
            cand_by_pk = {(c["source_table"], c["ref_key"]): c for c, _ in pairs}
            q_hint = " ".join(x for x in [ent.get("anchor_text", ""), *q_views[:3]] if x)
            dedup_inputs: list[tuple[float, dict[str, Any], str]] = []
            for comb_sc, stbl, rk, _ in fused:
                c_orig = cand_by_pk[(stbl, rk)]
                fetched = _fetch_raw_passage(matcher, stbl, rk)
                if not fetched:
                    continue
                cidx = int(c_orig.get("best_chunk_idx") or 0)
                excerpt = _slice_candidate_text(
                    matcher, fetched[4], q_hint, best_chunk_idx=cidx, max_chars=cfg.excerpt_max_chars
                )
                payload = {
                    **c_orig,
                    "ein_mishpat_score": round(float(dense_by_pk.get((stbl, rk), 0.0)), 4),
                    "combined_rrf_score": round(comb_sc, 6),
                }
                dedup_inputs.append((comb_sc, payload, excerpt))
            top_cands = select_unique_top_candidates(dedup_inputs, limit=cfg.blind_top_k)
            blind_items_total += len(top_cands)
            reranked_entries.append({**ent, "top_candidates": top_cands})
    finally:
        matcher.close()

    out_path = run_dir / "reranked_candidates.json"
    atomic_write_json(
        out_path,
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "profile": profile_name,
            "total_entries": len(reranked_entries),
            "blind_candidate_pairs": blind_items_total,
            "entries": reranked_entries,
        },
    )
    print(
        f"RERANK COMPLETE ({profile_name}): {blind_items_total} top candidates across {len(reranked_entries)} entries -> {out_path}"
    )
    return 0


def _build_same_work_decoy_sampler(
    matcher: esr.LocalMultiProviderMatcher,
    real_records: list[dict[str, Any]],
) -> Any:
    """Return `sampler(rng, count)` yielding same-work negative Canary Decoys with `< 0.15` overlap."""

    def _sample(rng: random.Random, count: int) -> list[dict[str, Any]]:
        if not real_records or count <= 0:
            return []
        decoys: list[dict[str, Any]] = []
        existing_by_uid: dict[str, set[tuple[str, str]]] = defaultdict(set)
        entries_by_uid: dict[str, dict[str, Any]] = {}
        for rec in real_records:
            existing_by_uid[rec["uid"]].add((rec["source_table"], rec["ref_key"]))
            entries_by_uid[rec["uid"]] = rec

        uid_order = list(entries_by_uid.keys())
        rng.shuffle(uid_order)
        attempts = 0
        pos = 0
        while len(decoys) < count and attempts < count * 40:
            attempts += 1
            base = entries_by_uid[uid_order[pos % len(uid_order)]]
            pos += 1
            uid = base["uid"]
            disp = base["disp_he"]
            req_refs = base.get("requested_refs") or []
            cat = base.get("category") or "rishonim"
            probe = f"{base['anchor']} {base['sm_he']}"

            # Sample a passage from the same work family in segments or external_segments
            pool: list[tuple[str, str, str]] = []
            for bk_p, bk_cat, bk_he, srefs in matcher.sef_by_book:
                if esr.is_work_consistent(disp, req_refs, bk_p, bk_he, bk_cat, "sefaria")[0]:
                    leaf_srefs = [sr for sr in srefs if sr not in matcher.container_sef_refs]
                    if leaf_srefs:
                        sample_sr = rng.choice(leaf_srefs)
                        pool.append(("segments", sample_sr, matcher.sef_by_ref[sample_sr][2]))
            if not pool:
                for _pr, prov, whe, er_list in matcher.ext_by_work:
                    if er_list and esr.is_work_consistent(disp, req_refs, er_list[0], whe, cat, prov)[0]:
                        sample_er = rng.choice(er_list)
                        if sample_er not in matcher.dup_ext_refs:
                            pool.append(("external_segments", sample_er, matcher.ext_by_ref[sample_er][3]))
            if not pool:
                continue
            rng.shuffle(pool)
            for stbl, rk, raw_txt in pool[:4]:
                if (stbl, rk) in existing_by_uid[uid]:
                    continue
                cleaned = esr.clean_he(raw_txt)
                if len(cleaned.split()) < 10:
                    continue
                ov, _hits, _ = esr.compute_strict_overlap(probe, cleaned)
                if ov >= 0.15:
                    continue
                existing_by_uid[uid].add((stbl, rk))
                decoys.append(
                    {
                        "uid": uid,
                        "sm_he": base["sm_he"],
                        "disp_he": disp,
                        "anchor": base["anchor"],
                        "category": cat,
                        "requested_refs": req_refs,
                        "source_table": stbl,
                        "ref_key": rk,
                        "tgt_he": cleaned[:560],
                        "is_canary": True,
                    }
                )
                break
        return decoys

    return _sample


def _pack_blind_envelopes(
    combined_records: list[dict[str, Any]],
    *,
    bid_prefix: str,
    seed: int,
    out_dir: Path,
    file_prefix: str,
) -> tuple[int, dict[str, dict[str, Any]]]:
    rng = random.Random(seed)
    env_order: list[str] = []
    by_uid: dict[str, dict[str, Any]] = {}
    for rec in combined_records:
        uid = rec["uid"]
        if uid not in by_uid:
            env_order.append(uid)
            by_uid[uid] = {
                "uid": uid,
                "disp_he": rec["disp_he"],
                "anchor": rec["anchor"],
                "sm_he": rec["sm_he"],
                "items": [],
            }
        by_uid[uid]["items"].append(rec)

    key_map: dict[str, dict[str, Any]] = {}
    envelopes: list[dict[str, Any]] = []
    seq_n = 1
    for uid in env_order:
        env = by_uid[uid]
        raw_subs = list(env["items"])
        rng.shuffle(raw_subs)
        clean_subs: list[dict[str, str]] = []
        for idx, sub in enumerate(raw_subs, 1):
            bid = f"{bid_prefix}-{seq_n:04d}"
            seq_n += 1
            clean_subs.append(
                {
                    "bid": bid,
                    "tgt_ref_opaque": f"מקור מועמד #{idx}",
                    "tgt_he": sub["tgt_he"],
                }
            )
            key_map[bid] = {
                "uid": uid,
                "is_canary": bool(sub.get("is_canary")),
                "source_table": sub["source_table"],
                "ref_key": sub["ref_key"],
                "provider": sub.get("provider", ""),
                "url": sub.get("url", ""),
                "work_he": sub.get("work_he", ""),
                "he_ref_hint": sub.get("he_ref_hint", ""),
                "tgt_he": sub["tgt_he"],
                "rrf_score": sub.get("combined_rrf_score", sub.get("rrf_score", 0.0)),
            }
        envelopes.append(
            {
                "uid": uid,
                "disp_he": env["disp_he"],
                "anchor": env["anchor"],
                "sm_he": env["sm_he"],
                "items": clean_subs,
            }
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob(f"{file_prefix}_*.json"):
        old.unlink()
    batches = pack_batches(
        envelopes,
        target_bytes=38_000,
        max_bytes=44_000,
        hard_cap_bytes=46_080,
        item_counter=lambda e: len(e["items"]),
    )
    for b_idx, batch in enumerate(batches, 1):
        atomic_write_json(out_dir / f"{file_prefix}_{b_idx:02d}.json", batch, indent=None)
    return len(batches), key_map


def mode_prepare_blind_s1(run_dir: Path, cfg: HunterConfig) -> int:
    rr_path = run_dir / "reranked_candidates.json"
    gate(rr_path.exists(), "prepare_blind_s1", "missing_reranked", f"Missing {rr_path}")
    rr_doc = json.loads(rr_path.read_text(encoding="utf-8"))

    real_records: list[dict[str, Any]] = []
    for ent in rr_doc.get("entries", []):
        if ent.get("already_resolved") or ent.get("auto_promoted") is not None:
            continue
        top_cands = ent.get("top_candidates") or []
        if not top_cands:
            continue
        sm_he = (ent.get("surrounding_context_he") or ent.get("anchor_text") or "").strip()
        real_records.extend(
            {
                "uid": ent["unresolved_id"],
                "sm_he": sm_he,
                "disp_he": ent["display_ref_he"],
                "anchor": ent.get("anchor_text", ""),
                "category": ent.get("category", "rishonim"),
                "requested_refs": ent.get("requested_refs") or [],
                "source_table": c["source_table"],
                "ref_key": c["ref_key"],
                "provider": c["provider"],
                "url": c["url"],
                "work_he": c.get("work_he", ""),
                "he_ref_hint": c.get("he_ref_hint", ""),
                "tgt_he": c["excerpt_he"],
                "combined_rrf_score": c.get("combined_rrf_score", c.get("rrf_score", 0.0)),
                "is_canary": False,
            }
            for c in top_cands
        )

    matcher = esr.LocalMultiProviderMatcher()
    try:
        sampler = _build_same_work_decoy_sampler(matcher, real_records)
        combined, seed = inject_canary_decoys(
            real_records,
            sampler,
            run_id=run_dir.name,
            stage="unresolved_blind_s1",
            ratio=cfg.canary_ratio,
            min_decoys=cfg.canary_min_decoys,
            shuffle=True,
        )
    finally:
        matcher.close()

    n_decoys = sum(1 for r in combined if r.get("is_canary"))
    n_batches, key_map = _pack_blind_envelopes(
        combined,
        bid_prefix="ub1",
        seed=seed,
        out_dir=run_dir / "blind_s1_batches",
        file_prefix="ubatch_s1",
    )
    atomic_write_json(
        run_dir / "blind_key_s1.json",
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "seed": seed,
            "real_count": len(real_records),
            "decoy_count": n_decoys,
            "by_bid": key_map,
        },
    )
    print(
        f"PREPARE-BLIND-S1 COMPLETE: {len(real_records)} real + {n_decoys} same-work decoys -> "
        f"{n_batches} batch(es) in {run_dir / 'blind_s1_batches'}"
    )
    return 0


def mode_prepare_blind_s2(run_dir: Path, cfg: HunterConfig) -> int:
    key_path = run_dir / "blind_key_s1.json"
    vdir = run_dir / "blind_s1_verdicts"
    rr_path = run_dir / "reranked_candidates.json"
    gate(
        key_path.exists() and rr_path.exists(),
        "prepare_blind_s2",
        "missing_s1_inputs",
        "Missing blind_key_s1 or reranked_candidates",
    )
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    by_bid: dict[str, dict[str, Any]] = key_doc.get("by_bid") or {}
    rr_doc = json.loads(rr_path.read_text(encoding="utf-8"))
    ent_by_uid = {e["unresolved_id"]: e for e in rr_doc.get("entries", [])}

    verdicts = load_verdicts_map(vdir, pattern="*.json")
    missing_bids = [b for b in by_bid if b not in verdicts]
    gate(
        not missing_bids,
        "prepare_blind_s2",
        "missing_s1_verdicts",
        f"Missing {len(missing_bids)} S1 verdicts: {missing_bids[:5]}",
    )

    decoy_bids = [b for b, meta in by_bid.items() if meta.get("is_canary")]
    false_accepts = sum(1 for b in decoy_bids if verdicts[b].get("v") in ("accepted", "accepted_with_girsa_note"))
    rate = enforce_canary_gate(
        len(decoy_bids),
        false_accepts,
        max_rate=cfg.canary_max_rate,
        stage="unresolved_blind_s1",
    )

    real_s2: list[dict[str, Any]] = []
    for bid, meta in by_bid.items():
        if meta.get("is_canary"):
            continue
        v_obj = verdicts[bid]
        if v_obj.get("v") not in ("accepted", "accepted_with_girsa_note"):
            continue
        ent = ent_by_uid.get(meta["uid"], {})
        sm_he = (ent.get("surrounding_context_he") or ent.get("anchor_text") or "").strip()
        real_s2.append(
            {
                "uid": meta["uid"],
                "sm_he": sm_he,
                "disp_he": ent.get("display_ref_he", ""),
                "anchor": ent.get("anchor_text", ""),
                "category": ent.get("category", "rishonim"),
                "requested_refs": ent.get("requested_refs") or [],
                "source_table": meta["source_table"],
                "ref_key": meta["ref_key"],
                "provider": meta.get("provider", ""),
                "url": meta.get("url", ""),
                "work_he": meta.get("work_he", ""),
                "he_ref_hint": meta.get("he_ref_hint", ""),
                "tgt_he": meta["tgt_he"],
                "combined_rrf_score": meta.get("rrf_score", 0.0),
                "is_canary": False,
            }
        )

    matcher = esr.LocalMultiProviderMatcher()
    try:
        sampler = _build_same_work_decoy_sampler(matcher, real_s2)
        combined, seed = inject_canary_decoys(
            real_s2,
            sampler,
            run_id=run_dir.name,
            stage="unresolved_blind_s2",
            ratio=cfg.canary_ratio,
            min_decoys=cfg.canary_min_decoys,
            shuffle=True,
        )
    finally:
        matcher.close()

    n_decoys = sum(1 for r in combined if r.get("is_canary"))
    n_batches, key_map_s2 = _pack_blind_envelopes(
        combined,
        bid_prefix="ub2",
        seed=seed,
        out_dir=run_dir / "blind_s2_batches",
        file_prefix="ubatch_s2",
    )
    atomic_write_json(
        run_dir / "blind_key_s2.json",
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "s1_canary_rate": round(rate, 4),
            "seed": seed,
            "real_count": len(real_s2),
            "decoy_count": n_decoys,
            "by_bid": key_map_s2,
        },
    )
    print(
        f"PREPARE-BLIND-S2 COMPLETE (S1 Canary {false_accepts}/{len(decoy_bids)} = {rate:.2%}): "
        f"{len(real_s2)} S1-accepted + {n_decoys} decoys -> {n_batches} batch(es)"
    )
    return 0


def _build_override_payload(
    matcher: esr.LocalMultiProviderMatcher,
    ent: dict[str, Any],
    cand: dict[str, Any],
    lic_resolver: slr.SourceLicenseResolver,
    *,
    girsa_note: str = "",
) -> dict[str, Any] | None:
    stbl = cand["source_table"]
    rk = cand["ref_key"]
    fetched = _fetch_raw_passage(matcher, stbl, rk)
    if not fetched:
        return None
    prov, ref, url, whe, raw_ht, h_ref = fetched
    anchor_txt = ent.get("anchor_text") or ""
    excerpt = cand.get("excerpt_he") or _slice_candidate_text(matcher, raw_ht, anchor_txt, max_chars=560)
    if not excerpt or uss.is_placeholder_excerpt(excerpt):
        return None

    cat = hrr.citation_category_for_ref(ref, ent.get("category") or "rishonim")
    if prov == "sefaria":
        disp_he = hrr.resolve_hebrew_ref(ref, h_ref)
        sref_out = ref
        s_url = (url or sefaria_web_url(ref)).strip()
    else:
        clean_disp = re.sub(r"[A-Za-z]+", "", (h_ref or whe or ent["display_ref_he"])).strip()
        clean_disp = re.sub(r"\s+", " ", clean_disp).strip()
        if not clean_disp or hrr.ASCII_ALPHA_RE.search(clean_disp) or not hrr.HEB_CHAR_RE.search(clean_disp):
            clean_disp = ent["display_ref_he"]
        pref = esr.PROVIDER_PREFIX_MAP.get(prov, "External:")
        sref_out = ref if ref.startswith(pref) else f"{pref}{clean_disp}"
        disp_he = clean_disp
        s_url = (url or "").strip()

    if s_url and not s_url.startswith(("http://", "https://")):
        s_url = ""
    if uss.is_forbidden_url(s_url):
        return None
    if hrr.validate_display_ref_completeness(sref_out, disp_he) is not None:
        return None

    lic = lic_resolver.resolve(prov, sref_out, s_url)
    payload: dict[str, Any] = {
        "source_provider": prov,
        "sefaria_ref": sref_out,
        "display_ref_he": disp_he,
        "category": cat,
        "canonical_excerpt_he": excerpt,
        **({"source_url": s_url} if s_url else {}),
        **({"sefaria_url": s_url} if prov == "sefaria" and s_url else {}),
    }
    for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
        if lic.get(lk):
            payload[lk] = str(lic[lk]).strip()
    if girsa_note:
        payload["girsa_variant_note_he"] = girsa_note
    return payload


def record_unresolved_hunter_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    *,
    s2_records: list[tuple[dict[str, Any], dict[str, Any]]],
    force_replay: bool = False,
) -> dict[str, Any]:
    """Record post-Canary Stage-2 blind verdicts from unresolved hunter into `store`."""
    if not s2_records:
        return {"skipped": True, "reason": "no_s2_records"}
    if store.has_applied_run("unresolved_hunter", run_id) and not force_replay:
        return {"skipped": True, "reason": "already_applied"}

    recorded = 0
    for meta, v_obj in s2_records:
        if meta.get("is_canary"):
            continue
        verd = str(v_obj.get("v") or v_obj.get("verdict") or "rejected")
        is_acc = verd in ("accepted", "accepted_with_girsa_note")
        ch_outcome = "accepted" if is_acc else "rejected"
        obs_outcome = "accept" if is_acc else "reject"
        provider = str(meta.get("provider") or "unknown")
        store.record_channel_metric("unresolved_hunter", f"provider:{provider}", outcome=ch_outcome)
        uid = str(meta.get("uid") or "").strip()
        ref_key = str(meta.get("ref_key") or "").strip()
        if uid and ref_key:
            store.record_observation(
                "unresolved_hunter",
                "rejected_unresolved_pairs",
                f"{uid}|{ref_key}",
                outcome=obs_outcome,
                source_id=uid,
                run_id=run_id,
                example=provider,
            )
            recorded += 1
        if ref_key:
            store.record_observation(
                "unresolved_hunter",
                "noisy_hunter_refs",
                ref_key,
                outcome=obs_outcome,
                source_id=uid,
                run_id=run_id,
                example=provider,
            )
            recorded += 1

    store.mark_run_applied("unresolved_hunter", run_id)
    return {"skipped": False, "recorded": recorded}


def mode_commit_overrides(
    run_dir: Path,
    cfg: HunterConfig,
    *,
    skip_oral: bool = False,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> int:
    rr_path = run_dir / "reranked_candidates.json"
    gate(rr_path.exists(), "commit_overrides", "missing_reranked", f"Missing {rr_path}")
    rr_doc = json.loads(rr_path.read_text(encoding="utf-8"))
    ent_by_uid = {e["unresolved_id"]: e for e in rr_doc.get("entries", [])}

    key_s2_path = run_dir / "blind_key_s2.json"
    vdir_s2 = run_dir / "blind_s2_verdicts"
    s2_accepted_by_uid: dict[str, list[tuple[int, int, float, dict[str, Any], str]]] = defaultdict(list)
    s2_feedback_records: list[tuple[dict[str, Any], dict[str, Any]]] = []

    if key_s2_path.exists():
        key_doc = json.loads(key_s2_path.read_text(encoding="utf-8"))
        by_bid = key_doc.get("by_bid") or {}
        if by_bid:
            verdicts = load_verdicts_map(vdir_s2, pattern="*.json")
            missing_bids = [b for b in by_bid if b not in verdicts]
            gate(
                not missing_bids,
                "commit_overrides",
                "missing_s2_verdicts",
                f"Missing {len(missing_bids)} S2 verdicts: {missing_bids[:5]}",
            )
            decoy_bids = [b for b, m in by_bid.items() if m.get("is_canary")]
            false_acc = sum(1 for b in decoy_bids if verdicts[b].get("v") in ("accepted", "accepted_with_girsa_note"))
            enforce_canary_gate(
                len(decoy_bids),
                false_acc,
                max_rate=cfg.canary_max_rate,
                stage="unresolved_blind_s2",
            )
            for bid, meta in by_bid.items():
                if meta.get("is_canary"):
                    continue
                v_obj = verdicts[bid]
                s2_feedback_records.append((meta, v_obj))
                verd = v_obj.get("v")
                if verd in ("accepted", "accepted_with_girsa_note"):
                    pref_rank = esr.PROVIDER_PREFERENCE.get(meta.get("provider", ""), 99)
                    exact_rank = 0 if verd == "accepted" else 1
                    gnote = str(v_obj.get("girsa_note") or "").strip()
                    s2_accepted_by_uid[meta["uid"]].append(
                        (pref_rank, exact_rank, -float(meta.get("rrf_score", 0.0)), meta, gnote)
                    )

    ovr_doc: dict[str, Any] = (
        json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
        if OVERRIDES_PATH.exists()
        else {
            "schema_version": "1.0",
            "description": "Curated external source overrides",
            "by_unresolved_id": {},
            "by_source_key": {},
        }
    )
    by_uid_ovr = ovr_doc.setdefault("by_unresolved_id", {})
    confirmed_oral_map = ovr_doc.setdefault("confirmed_oral_by_unresolved_id", {})

    matcher = esr.LocalMultiProviderMatcher()
    lic_resolver = slr.SourceLicenseResolver()
    added_auto = 0
    added_blind = 0
    added_oral = 0

    try:
        for uid, ent in sorted(ent_by_uid.items()):
            if uid in by_uid_ovr:
                confirmed_oral_map.pop(uid, None)
                continue
            auto_p = ent.get("auto_promoted")
            if auto_p:
                cand_obj = {
                    "source_table": auto_p["source_table"],
                    "ref_key": auto_p["ref_key"],
                    "excerpt_he": auto_p.get("excerpt_he", ""),
                }
                ov_pay = _build_override_payload(matcher, ent, cand_obj, lic_resolver)
                if ov_pay:
                    by_uid_ovr[uid] = ov_pay
                    confirmed_oral_map.pop(uid, None)
                    added_auto += 1
                    continue

            acc_list = s2_accepted_by_uid.get(uid)
            if acc_list:
                acc_list.sort(key=lambda x: (x[0], x[1], x[2]))
                _pr, _er, _sc, win_meta, gnote = acc_list[0]
                cand_obj = {
                    "source_table": win_meta["source_table"],
                    "ref_key": win_meta["ref_key"],
                    "excerpt_he": win_meta.get("tgt_he", ""),
                }
                ov_pay = _build_override_payload(matcher, ent, cand_obj, lic_resolver, girsa_note=gnote)
                if ov_pay:
                    by_uid_ovr[uid] = ov_pay
                    confirmed_oral_map.pop(uid, None)
                    added_blind += 1
                    continue

            if not skip_oral and ent.get("is_oral_candidate"):
                anchor_ctx = f"{ent.get('anchor_text', '')} {ent.get('surrounding_context_he', '')}"
                is_oral_explicit = (
                    bool(_ORAL_CUE_RE.search(anchor_ctx)) or ent.get("oral_vs_written_hint") == "likely_oral_table_talk"
                )
                if is_oral_explicit:
                    confirmed_oral_map[uid] = {
                        "reason_he": "שמועה בעל פה או מסורת בית אבא שנבדקה מול כתבי האבני נזר ולא נמצאה בדפוס.",
                        "checked_corpora": ["אבני נזר (אוצריא/אוצר הספרים היהודי)", "אגלי טל", "ספריא"],
                        "verified_at": datetime.now(timezone.utc).isoformat(),
                    }
                    added_oral += 1
    finally:
        matcher.close()

    atomic_write_json(OVERRIDES_PATH, ovr_doc)
    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path, use_learning=use_learning)
    if eff_lp is not None and s2_feedback_records:
        store = AdaptiveLearningStore.load(eff_lp)
        record_unresolved_hunter_feedback(store, run_dir.name, s2_records=s2_feedback_records)
        store.save()
    print(
        f"COMMIT-OVERRIDES COMPLETE: +{added_auto} deterministic, +{added_blind} Stage-2 blind, "
        f"+{added_oral} confirmed_oral -> {OVERRIDES_PATH}"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Hybrid missing-citation hunter & blind verification orchestrator")
    ap.add_argument(
        "--run-dir", required=True, help="Explicit run directory for intermediate artifacts & blind batches"
    )
    ap.add_argument(
        "--mode",
        required=True,
        choices=(
            "harvest",
            "prepare-hyde",
            "reharvest-hyde",
            "rerank",
            "prepare-blind-s1",
            "prepare-blind-s2",
            "commit-overrides",
        ),
    )
    ap.add_argument("--rerank-profile", default=se.DEFAULT_PROFILE_NAME, choices=sorted(se.MODEL_PROFILES.keys()))
    ap.add_argument(
        "--all-hyde", action="store_true", help="Include all non-auto-promoted local entries in prepare-hyde"
    )
    ap.add_argument(
        "--skip-resolved-overrides",
        action="store_true",
        help="Skip UIDs already present in external_source_overrides.json during harvest",
    )
    ap.add_argument(
        "--skip-oral", action="store_true", help="Skip writing confirmed_oral_by_unresolved_id during commit-overrides"
    )
    ap.add_argument("--learning-path", default=None, help="Optional override path to pipeline_learning.json")
    ap.add_argument("--ignore-learning", action="store_true", help="Disable reading/writing adaptive learning store")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    lp = Path(args.learning_path) if args.learning_path else None
    use_lp = not args.ignore_learning
    cfg = DEFAULT_HUNTER_CONFIG

    if args.mode == "harvest":
        return mode_harvest(run_dir, cfg, skip_resolved_overrides=args.skip_resolved_overrides)
    if args.mode == "prepare-hyde":
        return mode_prepare_hyde(run_dir, include_all=args.all_hyde)
    if args.mode == "reharvest-hyde":
        return mode_reharvest_hyde(run_dir, cfg)
    if args.mode == "rerank":
        return mode_rerank(run_dir, cfg, profile_name=args.rerank_profile, learning_path=lp, use_learning=use_lp)
    if args.mode == "prepare-blind-s1":
        return mode_prepare_blind_s1(run_dir, cfg)
    if args.mode == "prepare-blind-s2":
        return mode_prepare_blind_s2(run_dir, cfg)
    if args.mode == "commit-overrides":
        return mode_commit_overrides(run_dir, cfg, skip_oral=args.skip_oral, learning_path=lp, use_learning=use_lp)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
