#!/usr/bin/env python3
"""Cross-Corpus Citation & Nikud Health Telemetry, Consistency Sieve & Typo Queue Router.

Reads all assembled shards (`data/maamarim/**/*.json`) and `local_db/sefaria.sqlite`
to surface zero-LLM structural drift signals across imports:
  1. Cross-Corpus Citation Consistency Sieve:
     - Quote-signature drift: identical >=3-word direct quotes pointing to >=2 distinct refs.
     - Singleton coarse Zohar daf refs (`Zohar 2:85a`) awaiting Parsha:section canonicalization.
     - `verified_girsa_variant` citations containing a rare SQLite token missing from their
       target ref while an earlier/primary-classical rival matches it (`smlib.chronology`).
     - Citations whose `canonical_excerpt_he` lacks high-IDF anchor words present in the full ref.
  2. Global Corpus Nikud Consistency Sieve:
     - Bigram frequency table across all 100K+ pointed tokens flagging minority outliers
       (`<= 2` occurrences vs `>= 90%` dominant vocalization across `>= 5` distinct maamarim).
  3. Dicta Cache Coverage Check (`local_db/nakdan_ktivmale_cache/<maamar_id>.json`).
  4. Consonant-Mismatch Print-Typo Router (`route_nikud_consonant_mismatches_to_typo_queue`),
     emitting `ו`/`י` or adjacent-letter print variant findings into
     `local_db/nikud_routed_typo_candidates.json` for Step 6D `detect_typos.py --scan`.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

from rapidfuzz.distance import Levenshtein

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_zone_matcher as czm
import hebrew_ref_resolver as hrr
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, check_channel_precision_red_flags, get_cached_learning_store
from smlib.chronology import is_chronologically_eligible_upgrade
from smlib.citation_scorer import CitationCorpusContext, build_remediation_queue
from smlib.corpus_quote_memory import _tokenize_with_spans
from smlib.hebrew_norm import norm_quotes
from smlib.hebrew_text import canonicalize_pointed_hebrew_key, strip_diacritics, trim_word_boundary
from smlib.io import atomic_write_json, open_readonly_or_empty_sqlite, safe_slug
from smlib.logging_utils import get_logger

log = get_logger("audit_corpus_health")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
CACHE_DIR = LOCAL_DB / "nakdan_ktivmale_cache"
NAKDAN_RAW_DIR = LOCAL_DB / "sefaria_raw" / "nakdan"
DEFAULT_REPORT_PATH = LOCAL_DB / "logs" / "corpus_health_report.json"
DEFAULT_QUEUE_PATH = LOCAL_DB / "logs" / "citation_accuracy_queue.json"
DEFAULT_ROUTED_TYPOS_PATH = LOCAL_DB / "nikud_routed_typo_candidates.json"

_ZOHAR_COARSE_RE = re.compile(r"^Zohar\s+[123]:\d+[ab]$")
_EDGE_PUNCT = ".,;:?!()[]\"'׳״”’“‘–—-"


def _strip_edge(tok: str) -> str:
    return norm_quotes(strip_diacritics(tok or "")).strip(_EDGE_PUNCT)


def _is_one_edit_vav_yod_or_swap(a: str, b: str) -> bool:
    """True if unpointed `a` and `b` differ by a single `ו`/`י` insertion/deletion or 1-edit substitution/swap."""
    ca = _strip_edge(a)
    cb = _strip_edge(b)
    if not ca or not cb or ca == cb:
        return False
    # Single vav/yod insertion or omission (e.g. המפורשים vs המפרשים)
    if len(ca) - len(cb) == 1:
        for i, ch in enumerate(ca):
            if ch in ("ו", "י") and ca[:i] + ca[i + 1 :] == cb:
                return True
    if len(cb) - len(ca) == 1:
        for i, ch in enumerate(cb):
            if ch in ("ו", "י") and cb[:i] + cb[i + 1 :] == ca:
                return True
    return Levenshtein.distance(ca, cb) <= 1


def route_nikud_consonant_mismatches_to_typo_queue(
    findings: list[dict[str, Any]],
    *,
    out_path: Path | None = None,
    write: bool = True,
) -> list[dict[str, Any]]:
    """Route consonant-locked nikud rejections (1-edit `ו`/`י` or swap print variants) to Step 6D queue.

    Each input finding expects `maamar_id`, `seg_index`, `tok_idx`, `raw_tok`,
    `proposed_pointed`, and optional `reason`. Returns the merged queued items list.
    """
    eff_out_path = DEFAULT_ROUTED_TYPOS_PATH if out_path is None else out_path
    existing_by_key: dict[str, dict[str, Any]] = {}
    if eff_out_path.exists():
        try:
            prev_doc = json.loads(eff_out_path.read_text(encoding="utf-8"))
            for it in prev_doc.get("items") or []:
                k = f"{it['maamar_id']}:{it['seg_index']}:{it['tok_idx']}:{it['original_he']}"
                existing_by_key[k] = it
        except Exception as exc:
            log.debug("Could not read prior routed typo queue %s: %s", eff_out_path, exc)

    for f in findings:
        mid = str(f.get("maamar_id") or "").strip()
        raw_tok = str(f.get("raw_tok") or "").strip()
        prop_pointed = str(f.get("proposed_pointed") or "").strip()
        if not mid or not raw_tok or not prop_pointed:
            continue
        si = int(f.get("seg_index", 0))
        ti = int(f.get("tok_idx", 0))
        raw_cons = _strip_edge(raw_tok)
        prop_cons = _strip_edge(prop_pointed)
        if not raw_cons or not prop_cons or raw_cons == prop_cons:
            continue
        if not _is_one_edit_vav_yod_or_swap(raw_cons, prop_cons):
            continue
        k = f"{mid}:{si}:{ti}:{raw_cons}"
        existing_by_key[k] = {
            "maamar_id": mid,
            "seg_index": si,
            "tok_idx": ti,
            "original_he": raw_cons,
            "suggested_he": prop_cons,
            "suggested_pointed_he": prop_pointed.strip(_EDGE_PUNCT),
            "reason": str(f.get("reason") or "nikud_audit_consonant_variant"),
            "routed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    items = sorted(existing_by_key.values(), key=lambda x: (x["maamar_id"], x["seg_index"], x["tok_idx"]))
    if write:
        atomic_write_json(
            eff_out_path,
            {
                "schema_version": "1.0.0",
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "total_items": len(items),
                "items": items,
            },
            indent=2,
        )
    return items


def _load_dicta_morph_options(
    maamar_id: str,
    seg_index: int,
    tok_idx: int,
    raw_tok: str,
    *,
    cache_dir: Path,
    loaded_caches: dict[str, dict[str, Any] | None],
) -> list[dict[str, Any]]:
    """Read Dicta Nakdan `opts` + `morph` entries lazily for a single flagged outlier token."""
    if maamar_id not in loaded_caches:
        cpath = cache_dir / f"{maamar_id}.json"
        loaded_caches[maamar_id] = None
        if cpath.exists():
            try:
                loaded_caches[maamar_id] = json.loads(cpath.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                loaded_caches[maamar_id] = None
    doc = loaded_caches.get(maamar_id)
    if not isinstance(doc, dict):
        return []
    seg_entry = (doc.get("segments") or {}).get(str(seg_index))
    if not isinstance(seg_entry, dict):
        return []
    raw_toks = seg_entry.get("raw_toks") or []
    opts_list = seg_entry.get("opts") or []
    morph_list = seg_entry.get("morph") or []
    if not raw_toks or not opts_list:
        return []

    target_idx = -1
    clean_target = _strip_edge(raw_tok)
    if 0 <= tok_idx < len(raw_toks) and _strip_edge(str(raw_toks[tok_idx])) == clean_target:
        target_idx = tok_idx
    else:
        for cand_i, rt in enumerate(raw_toks):
            if _strip_edge(str(rt)) == clean_target and (
                target_idx == -1 or abs(cand_i - tok_idx) < abs(target_idx - tok_idx)
            ):
                target_idx = cand_i
    if target_idx < 0 or target_idx >= len(opts_list):
        return []
    tok_opts = opts_list[target_idx] or []
    tok_morphs = morph_list[target_idx] if target_idx < len(morph_list) else []
    out: list[dict[str, Any]] = []
    for idx_o, opt_val in enumerate(tok_opts):
        morph_val = tok_morphs[idx_o] if isinstance(tok_morphs, list) and idx_o < len(tok_morphs) else None
        out.append({"pointed": str(opt_val), "morph": morph_val})
    return out


def audit_global_nikud_consistency(
    shard_docs: dict[str, dict[str, Any]],
    *,
    min_dominant_maamarim: int = 5,
    min_dominant_share: float = 0.90,
    max_minority_count: int = 2,
    nakdan_cache_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Flag minority bigram vocalizations contradicted by >=90% usage across >=5 maamarim, enriched with Dicta POS."""
    eff_cache_dir = CACHE_DIR if nakdan_cache_dir is None else nakdan_cache_dir
    loaded_caches: dict[str, dict[str, Any] | None] = {}
    # Map (dir, nbr_cons, core_cons) -> {canon_pointed_key: [(mid, si, ti, raw_tok, ctx, orig_pointed), ...]}
    bigram_occ: dict[tuple[str, str, str], dict[str, list[tuple[str, int, int, str, str, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for mid, doc in sorted(shard_docs.items()):
        for seg in doc.get("segments", []):
            si = int(seg.get("seg_index", 0))
            r_toks = [m.group(0) for m in re.finditer(r"\S+", seg.get("source_raw", ""))]
            n_toks = [m.group(0) for m in re.finditer(r"\S+", seg.get("source_nikud", ""))]
            if len(r_toks) != len(n_toks):
                continue
            cleaned = [_strip_edge(t) for t in r_toks]
            for ti, rc in enumerate(cleaned):
                if len(rc) < 2:
                    continue
                pc = n_toks[ti].strip(_EDGE_PUNCT)
                if not pc or strip_diacritics(pc) != rc:
                    continue
                pk = canonicalize_pointed_hebrew_key(pc)
                ctx = " ".join(r_toks[max(0, ti - 2) : min(len(r_toks), ti + 3)])
                if ti + 1 < len(cleaned) and len(cleaned[ti + 1]) >= 2:
                    bigram_occ[("next", cleaned[ti + 1], rc)][pk].append((mid, si, ti, r_toks[ti], ctx, pc))
                if ti >= 1 and len(cleaned[ti - 1]) >= 2:
                    bigram_occ[("prev", cleaned[ti - 1], rc)][pk].append((mid, si, ti, r_toks[ti], ctx, pc))

    outliers: list[dict[str, Any]] = []
    seen_pos: set[tuple[str, int, int, str]] = set()
    for (direction, nbr_cons, _core_cons), forms in sorted(bigram_occ.items()):
        if len(forms) < 2:
            continue
        ranked = sorted(forms.items(), key=lambda kv: (-len(kv[1]), -len({x[0] for x in kv[1]}), kv[0]))
        _dom_key, dom_occs = ranked[0]
        dom_form = dom_occs[0][5]
        dom_mids = {x[0] for x in dom_occs}
        if len(dom_mids) < min_dominant_maamarim:
            continue
        total_cnt = sum(len(v) for v in forms.values())
        dom_share = len(dom_occs) / max(1, total_cnt)
        if dom_share < min_dominant_share:
            continue
        for _min_key, min_occs in ranked[1:]:
            if len(min_occs) > max_minority_count:
                continue
            for mid, si, ti, rtok, ctx, min_form in min_occs:
                pos_k = (mid, si, ti, min_form)
                if pos_k in seen_pos:
                    continue
                seen_pos.add(pos_k)
                outliers.append(
                    {
                        "maamar_id": mid,
                        "seg_index": si,
                        "tok_idx": ti,
                        "direction": direction,
                        "neighbor_cons": nbr_cons,
                        "raw_tok": rtok,
                        "minority_pointed": min_form,
                        "dominant_pointed": dom_form,
                        "dominant_share": round(dom_share, 3),
                        "dominant_maamarim": len(dom_mids),
                        "context_he": ctx,
                        "dicta_morph_options": _load_dicta_morph_options(
                            mid,
                            si,
                            ti,
                            rtok,
                            cache_dir=eff_cache_dir,
                            loaded_caches=loaded_caches,
                        ),
                    }
                )
    outliers.sort(key=lambda o: (-o["dominant_maamarim"], o["maamar_id"], o["seg_index"], o["tok_idx"]))
    return outliers


def audit_cross_corpus_citations(
    shard_docs: dict[str, dict[str, Any]],
    sqlite_cur: sqlite3.Cursor,
    *,
    max_rare_witness_checks: int = 120,
) -> dict[str, Any]:
    """Check cross-maamar citation drift, singleton coarse Zohar refs, rare-word misses & IDF excerpt coverage."""
    sig_refs: dict[tuple[str, ...], dict[str, list[dict[str, str]]]] = defaultdict(lambda: defaultdict(list))
    coarse_zohar: list[dict[str, str]] = []
    excerpt_idf_misses: list[dict[str, Any]] = []
    girsa_rare_rivals: list[dict[str, Any]] = []
    idf_cache: dict[str, float] = {}
    rare_checks_done = 0

    for mid, doc in sorted(shard_docs.items()):
        for cit in doc.get("citations") or []:
            if cit.get("source_provider", "sefaria") != "sefaria" or not cit.get("source_text_available", True):
                continue
            cid = str(cit.get("citation_id") or "")
            sref = str(cit.get("sefaria_ref") or "").strip()
            ex = str((cit.get("source_anchor") or {}).get("exact_text") or "").strip()
            if _ZOHAR_COARSE_RE.match(sref):
                coarse_zohar.append(
                    {
                        "maamar_id": mid,
                        "citation_id": cid,
                        "sefaria_ref": sref,
                        "exact_text": trim_word_boundary(ex, 80),
                    }
                )

            if (
                cit.get("citation_mode") == "direct_quote"
                and (cit.get("verification") or {}).get("status") == "verified_exact"
            ):
                toks = [st for _, _, _, st in _tokenize_with_spans(ex) if st]
                if len(toks) >= 3:
                    for i in range(len(toks) - 2):
                        sig = tuple(toks[i : i + 3])
                        if len(set(sig)) >= 2:
                            sig_refs[sig][sref].append(
                                {
                                    "maamar_id": mid,
                                    "citation_id": cid,
                                    "exact_text": trim_word_boundary(ex, 90),
                                }
                            )

            if sqlite_cur is not None:
                full_txt = ccb._fetch_full_source_text(cit, sqlite_cur)
                if full_txt and len(full_txt) > 560:
                    full_stems = ccb._stem_set_for_text(full_txt)
                    matched_q = [
                        w
                        for w in czm.norm_cons(czm.expand_aramaic_abbrs(ex)).split()
                        if len(w) >= 3 and w not in czm.STOPWORDS_HE and ccb._word_matches_stems(w, full_stems)
                    ]
                    if matched_q:
                        hi = [w for w in matched_q if ccb._token_idf_weight(sqlite_cur, w, idf_cache) >= 5.65]
                        if hi:
                            ex_stems = ccb._stem_set_for_text(cit.get("canonical_excerpt_he") or "")
                            missing_hi = [w for w in hi if not ccb._word_matches_stems(w, ex_stems)]
                            if missing_hi:
                                excerpt_idf_misses.append(
                                    {
                                        "maamar_id": mid,
                                        "citation_id": cid,
                                        "sefaria_ref": sref,
                                        "missing_high_idf_words": missing_hi[:5],
                                    }
                                )

                ver_st = (cit.get("verification") or {}).get("status")
                if (
                    ver_st == "verified_girsa_variant"
                    and not cid.startswith("cit-vag-")
                    and rare_checks_done < max_rare_witness_checks
                ):
                    rare_checks_done += 1
                    if full_txt:
                        cur_stems = ccb._stem_set_for_text(full_txt)
                        q_words = [
                            w
                            for w in czm.norm_cons(czm.expand_aramaic_abbrs(ex)).split()
                            if len(w) >= 3 and w not in czm.STOPWORDS_HE
                        ]
                        for qw in q_words:
                            if ccb._word_matches_stems(qw, cur_stems):
                                continue
                            probe = ccb._strip_single_proclitic(qw) if len(qw) >= 4 else qw
                            try:
                                rows_rp = sqlite_cur.execute(
                                    """
                                    SELECT s.sefaria_ref, s.category, s.he_text
                                    FROM segments_fts f
                                    JOIN segments s ON s.rowid = f.rowid
                                    WHERE f.he_consonants MATCH ?
                                      AND s.word_count <= 2500
                                      AND s.category != 'shem_mishmuel'
                                    LIMIT 40
                                    """,
                                    (f'"{probe}"',),
                                ).fetchall()
                            except sqlite3.Error:
                                continue
                            if 0 < len(rows_rp) < 40:
                                cur_cat = cit.get("category") or ""
                                eligible = [
                                    r[0]
                                    for r in rows_rp
                                    if r[0] != sref
                                    and not hrr.is_non_classical_ref(r[0])
                                    and is_chronologically_eligible_upgrade(sref, cur_cat, r[0], r[1] or "")
                                    and czm.asymmetric_word_overlap(ex, r[2] or "") >= 0.40
                                ]
                                if eligible:
                                    girsa_rare_rivals.append(
                                        {
                                            "maamar_id": mid,
                                            "citation_id": cid,
                                            "current_ref": sref,
                                            "missing_rare_word": qw,
                                            "rival_refs": eligible[:3],
                                        }
                                    )
                                    break

    drift_entries: list[dict[str, Any]] = []
    seen_ref_pairs: set[tuple[str, ...]] = set()
    for sig, by_ref in sorted(sig_refs.items()):
        if len(by_ref) < 2:
            continue
        ref_key = tuple(sorted(by_ref.keys()))
        if ref_key in seen_ref_pairs:
            continue
        seen_ref_pairs.add(ref_key)
        drift_entries.append(
            {
                "signature": " ".join(sig),
                "refs": {r: len(v) for r, v in sorted(by_ref.items())},
                "sample_citations": [v[0] for v in by_ref.values()][:3],
            }
        )

    return {
        "cross_maamar_citation_drift_count": len(drift_entries),
        "cross_maamar_citation_drift": drift_entries[:50],
        "coarse_zohar_ref_count": len(coarse_zohar),
        "coarse_zohar_refs": coarse_zohar[:30],
        "excerpt_high_idf_miss_count": len(excerpt_idf_misses),
        "excerpt_high_idf_misses": excerpt_idf_misses[:30],
        "girsa_variant_rare_rival_count": len(girsa_rare_rivals),
        "girsa_variant_rare_rivals": girsa_rare_rivals[:30],
    }


_CH_REF_NUM_RE = re.compile(r"\s(\d+)(?::\d+(?:[-–]\d+)?)?$")


def _has_dicta_cache_for_shard(
    mid: str,
    doc: dict[str, Any],
    *,
    cache_dir: Path,
    nakdan_dir: Path,
    sec_nikud_cache: dict[str, bool] | None = None,
) -> bool:
    """True when either legacy `nakdan_ktivmale_cache/<mid>.json` or ingest `nakdan/` chapter cache exists."""
    if (cache_dir / f"{mid}.json").exists():
        return True
    sec_id = str(doc.get("section_id") or "").strip()
    if not sec_id:
        return False
    sec_slug = safe_slug(sec_id)
    prov = doc.get("provenance") or {}
    ch_ref = str(prov.get("source_chapter_ref") or prov.get("sefaria_ref") or "").strip()
    m_ch = _CH_REF_NUM_RE.search(ch_ref)
    if m_ch and (nakdan_dir / f"nakdan_{sec_slug}_{int(m_ch.group(1)):03d}.json").exists():
        return True
    if sec_nikud_cache is None or sec_slug not in sec_nikud_cache:
        sec_p = nakdan_dir / f"shem_mishmuel_{sec_slug}_nikud.json"
        has_sec = sec_p.exists() and sec_p.stat().st_size > 2
        if sec_nikud_cache is not None:
            sec_nikud_cache[sec_slug] = has_sec
        return has_sec
    return sec_nikud_cache[sec_slug]


def run_corpus_health_audit(
    *,
    shards_dir: Path | None = None,
    sqlite_path: Path | None = None,
    cache_dir: Path | None = None,
    nakdan_dir: Path | None = None,
    report_path: Path | None = None,
    learning_path: Path | None = None,
    write: bool = True,
) -> dict[str, Any]:
    """Execute full citation + nikud + Dicta cache health telemetry across assembled shards."""
    eff_shards_dir = SHARDS_DIR if shards_dir is None else shards_dir
    eff_sqlite_path = SQLITE_PATH if sqlite_path is None else sqlite_path
    eff_cache_dir = CACHE_DIR if cache_dir is None else cache_dir
    eff_nakdan_dir = NAKDAN_RAW_DIR if nakdan_dir is None else nakdan_dir
    env_rep = os.environ.get("SM_HEALTH_REPORT_PATH", "").strip()
    eff_report_path = (Path(env_rep) if env_rep else DEFAULT_REPORT_PATH) if report_path is None else report_path
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    shard_docs: dict[str, dict[str, Any]] = {}
    if eff_shards_dir.exists():
        for sp in sorted(eff_shards_dir.rglob("*.json")):
            try:
                doc = json.loads(sp.read_text(encoding="utf-8"))
                mid = str(doc.get("maamar_id") or sp.stem)
                shard_docs[mid] = doc
            except (OSError, ValueError) as exc:
                log.warning("Skipping unreadable shard %s: %s", sp, exc)

    sec_nikud_cache: dict[str, bool] = {}
    missing_cache = sorted(
        mid
        for mid, doc in shard_docs.items()
        if not _has_dicta_cache_for_shard(
            mid, doc, cache_dir=eff_cache_dir, nakdan_dir=eff_nakdan_dir, sec_nikud_cache=sec_nikud_cache
        )
    )
    missing_hinted_cache = sorted(mid for mid in shard_docs if not (eff_cache_dir / f"{mid}.json").exists())
    nikud_outliers = audit_global_nikud_consistency(shard_docs)

    with open_readonly_or_empty_sqlite(eff_sqlite_path) as conn:
        citation_report = audit_cross_corpus_citations(shard_docs, sqlite_cur=conn.cursor())

    routed_typos_cnt = 0
    if DEFAULT_ROUTED_TYPOS_PATH.exists():
        try:
            routed_typos_cnt = len(json.loads(DEFAULT_ROUTED_TYPOS_PATH.read_text(encoding="utf-8")).get("items") or [])
        except (OSError, ValueError) as exc:
            log.warning("Could not read prior routed typo queue %s: %s", DEFAULT_ROUTED_TYPOS_PATH, exc)
            routed_typos_cnt = 0

    channel_drift_alerts: list[dict[str, Any]] = []
    precision_red_flags: list[str] = []
    if eff_learning_path.exists():
        try:
            lrn_st = get_cached_learning_store(eff_learning_path)
            channel_drift_alerts = lrn_st.detect_channel_drift()
            precision_red_flags = check_channel_precision_red_flags(lrn_st)
        except (OSError, ValueError) as exc:
            log.warning("Could not compute learning channel drift from %s: %s", eff_learning_path, exc)

    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "shards_scanned": len(shard_docs),
        "dicta_cache": {
            "total_shards": len(shard_docs),
            "cached_shards": len(shard_docs) - len(missing_cache),
            "missing_count": len(missing_cache),
            "missing_maamarim": missing_cache,
            "coverage_ratio": round((len(shard_docs) - len(missing_cache)) / max(1, len(shard_docs)), 4),
            "hinted_ktm_cached_shards": len(shard_docs) - len(missing_hinted_cache),
            "missing_hinted_ktm_count": len(missing_hinted_cache),
            "missing_hinted_ktm_maamarim": missing_hinted_cache,
        },
        "citations": citation_report,
        "nikud": {
            "minority_bigram_outlier_count": len(nikud_outliers),
            "minority_bigram_outliers": nikud_outliers[:80],
            "routed_typo_queue_count": routed_typos_cnt,
        },
        "learning_channel_drift": {
            "alert_count": len(channel_drift_alerts),
            "alerts": channel_drift_alerts,
            "precision_red_flag_count": len(precision_red_flags),
            "precision_red_flags": precision_red_flags,
        },
        "scale_budgets": _build_scale_budgets_telemetry(eff_shards_dir),
    }
    if write and eff_report_path is not None:
        atomic_write_json(eff_report_path, report, indent=2)
    return report


def _build_scale_budgets_telemetry(shards_dir: Path) -> dict[str, object]:
    from smlib.scale_budgets import evaluate_scale_budgets, format_exceeded_budget_error, format_warn_budget_notice

    # Infer effective repo root when shards_dir is `<root>/data/maamarim`
    cand_root = shards_dir.parent.parent if shards_dir.name == "maamarim" and shards_dir.parent.name == "data" else ROOT
    rep = evaluate_scale_budgets(repo_root=cand_root, include_build_outputs=(cand_root == ROOT))
    return {
        "warning_count": len(rep.warnings),
        "exceeded_count": len(rep.exceeded),
        "bundled_corpus_chunks": list(rep.bundled_corpus_chunks_in_dist_assets),
        "warnings": [format_warn_budget_notice(w) for w in rep.warnings],
        "exceeded": [format_exceeded_budget_error(e) for e in rep.exceeded],
    }


def print_health_summary(report: dict[str, Any]) -> None:
    """Print concise human-readable corpus health telemetry summary."""
    dc = report["dicta_cache"]
    cr = report["citations"]
    nk = report["nikud"]
    print("\nCORPUS HEALTH TELEMETRY REPORT:")
    print(f"  Shards scanned:              {report['shards_scanned']}")
    print(f"  Dicta cache coverage:        {dc['cached_shards']}/{dc['total_shards']} ({dc['coverage_ratio']:.1%})")
    if dc.get("missing_hinted_ktm_count", 0) > 0:
        print(
            f"  Hinted KTM cache missing:    {dc['missing_hinted_ktm_count']}/{dc['total_shards']} "
            "(run repair_nikud_and_homographs.py --fetch-dicta --apply)"
        )
    print(f"  Coarse Zohar daf refs:       {cr['coarse_zohar_ref_count']}")
    print(f"  Cross-maamar citation drift: {cr['cross_maamar_citation_drift_count']}")
    print(f"  Girsa rare-word rivals:      {cr['girsa_variant_rare_rival_count']}")
    print(f"  Excerpt high-IDF misses:     {cr['excerpt_high_idf_miss_count']}")
    print(f"  Nikud minority bigrams:      {nk['minority_bigram_outlier_count']}")
    print(f"  Nikud->typo queued items:    {nk['routed_typo_queue_count']}")
    sb_doc = report.get("scale_budgets") or {}
    print(
        f"  Scale budget alerts:         {int(sb_doc.get('warning_count', 0))} warn / "
        f"{int(sb_doc.get('exceeded_count', 0))} exceeded"
    )
    for sb_msg in (sb_doc.get("warnings") or [])[:5]:
        print(f"    - WARN: {sb_msg}")
    for sb_err in (sb_doc.get("exceeded") or [])[:5]:
        print(f"    - EXCEEDED: {sb_err}")
    drift_doc = report.get("learning_channel_drift") or {}
    drift_cnt = int(drift_doc.get("alert_count", 0))
    print(f"  Learning channel drift:      {drift_cnt}")
    for alert in (drift_doc.get("alerts") or [])[:5]:
        prec = alert.get("precision")
        if prec is not None:
            print(
                f"    - {alert.get('pipeline')}/{alert.get('channel')}: "
                f"precision={float(prec):.1%} ({alert.get('positive', 0)}/{alert.get('total', 0)} positive)"
            )
        else:
            print(
                f"    - {alert.get('pipeline')}/{alert.get('channel')}: "
                f"rate={alert.get('recent_rate')} vs baseline={alert.get('baseline_rate')}"
            )


def run_citation_scoring_audit(
    *,
    shards_dir: Path | None = None,
    sqlite_path: Path | None = None,
    queue_path: Path | None = None,
    write_queue: bool = True,
    write_scores_to_shards: bool = False,
) -> dict[str, Any]:
    """Score every citation across all assembled shards and emit a ranked remediation queue."""
    eff_shards_dir = SHARDS_DIR if shards_dir is None else shards_dir
    eff_sqlite_path = SQLITE_PATH if sqlite_path is None else sqlite_path
    eff_queue_path = DEFAULT_QUEUE_PATH if queue_path is None else queue_path
    shard_paths: list[Path] = sorted(eff_shards_dir.rglob("*.json")) if eff_shards_dir.exists() else []
    docs_with_paths: list[tuple[Path, dict[str, Any]]] = []
    needed_refs: set[str] = set()
    for sp in shard_paths:
        try:
            doc = json.loads(sp.read_text(encoding="utf-8"))
            docs_with_paths.append((sp, doc))
            for c in doc.get("citations") or []:
                sr = str(c.get("sefaria_ref") or "").strip()
                if sr and not sr.startswith("External:"):
                    needed_refs.add(sr)
        except (OSError, ValueError) as exc:
            log.warning("Skipping unreadable shard %s: %s", sp, exc)

    ctx = (
        CitationCorpusContext.from_sqlite(eff_sqlite_path, needed_refs=needed_refs)
        if eff_sqlite_path.exists()
        else CitationCorpusContext()
    )
    docs = [d for _p, d in docs_with_paths]
    with open_readonly_or_empty_sqlite(eff_sqlite_path) as conn:
        queue_doc = build_remediation_queue(docs, ctx, sqlite_conn=conn, write_into_docs=write_scores_to_shards)

    if write_scores_to_shards:
        for sp, doc in docs_with_paths:
            atomic_write_json(sp, doc)

    if write_queue:
        atomic_write_json(eff_queue_path, queue_doc, indent=2)
    return queue_doc


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit corpus-wide citation & nikud consistency telemetry")
    ap.add_argument("--report", action="store_true", help="Write local_db/logs/corpus_health_report.json")
    ap.add_argument(
        "--score-citations", action="store_true", help="Run 8-dimension citation scorer & write remediation queue"
    )
    ap.add_argument("--write-scores", action="store_true", help="Backfill verification.accuracy_scores onto all shards")
    ap.add_argument("--out", default=str(DEFAULT_REPORT_PATH))
    ap.add_argument("--queue-out", default=str(DEFAULT_QUEUE_PATH))
    args = ap.parse_args()
    if args.score_citations or args.write_scores:
        qdoc = run_citation_scoring_audit(
            queue_path=Path(args.queue_out),
            write_queue=True,
            write_scores_to_shards=bool(args.write_scores),
        )
        print(
            f"Citation Accuracy Scorer ({qdoc['scorer_version']}): total={qdoc['total_citations']} "
            f"tiers={qdoc['tier_counts']} gaps={qdoc['completeness_gap_count']} "
            f"cross_upgrades={len(qdoc['cross_maamar_upgrades'])}"
        )
        if not args.report:
            return 0
    rep = run_corpus_health_audit(report_path=Path(args.out), write=bool(args.report))
    print_health_summary(rep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
