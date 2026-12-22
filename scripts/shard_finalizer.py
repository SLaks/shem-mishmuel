#!/usr/bin/env python3
"""Unified Idempotent Shard Finalizer (`scripts/shard_finalizer.py`).

Consolidates the per-shard post-mutation finalization sequence shared by both
`assemble_and_merge.py` (incremental + full rebuild) and `backfill_discovered_citations.py`:
  1. Citation chains, anaphora context stitching, and verbal diyuk (`citation_chain_builder`).
  2. Editorial punctuation / sub-segment parity sync (`smlib.editorial_sync`).
  3. Inline citation span highlighting (`citation_highlighter`).
  4. 8-dimension citation accuracy scoring (`smlib.citation_scorer`).
  5. Source license & version metadata enrichment (`source_license_resolver`).

Kept as a top-level script (outside `scripts/smlib/`) to preserve strict downward dependency
direction inside `smlib`.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import citation_highlighter as ch
import source_license_resolver as slr
from smlib.citation_scorer import SCORER_VERSION, CitationCorpusContext, score_maamar_citations
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import strip_raw_chunk_suffix


_SEVERE_DOWNGRADE_FLAGS: frozenset[str] = frozenset(
    {
        "EXPLICIT_WORK_MISMATCH",
        "CHAZAL_CUE_NON_CHAZAL_WITNESS",
        "SUPERCOMMENTARY_OVER_BASE",
    }
)


def enforce_severe_escalate_downgrades(doc: dict[str, Any]) -> bool:
    """Downgrade deterministic `verified_exact` citations that hit severe `escalate` mismatch flags."""
    changed = False
    for cit in doc.get("citations") or []:
        ver = cit.get("verification") or {}
        if ver.get("status") != "verified_exact" or ver.get("method") == "blind_llm_two_stage":
            continue
        acc = ver.get("accuracy_scores") or {}
        if acc.get("triage_tier") != "escalate":
            continue
        flags = set(acc.get("action_flags") or ())
        if flags & _SEVERE_DOWNGRADE_FLAGS or (
            "LITURGY_VARIANT_CONFLICT" in flags and float(acc.get("rare_idf_recall") or 0.0) < 0.50
        ):
            ver["status"] = "verified_paraphrase"
            cit["citation_mode"] = "paraphrase"
            dk = cit.get("diyuk_check")
            if isinstance(dk, dict):
                dk.pop("girsa_variant_note_he", None)
                dk.pop("girsa_variant_kind", None)
            changed = True
    return changed


def reconcile_girsa_notes_with_typos(doc: dict[str, Any]) -> bool:
    """Prevent `girsa_variant_note_he` from rationalizing recorded print `seg.typos[]` as memory variants."""
    segs_by_idx = {int(s["seg_index"]): s for s in (doc.get("segments") or []) if "seg_index" in s}
    changed = False
    for cit in doc.get("citations") or []:
        dk = cit.get("diyuk_check")
        if not isinstance(dk, dict):
            continue
        note = str(dk.get("girsa_variant_note_he") or "").strip()
        if not note or "טעות דפוס" in note:
            continue
        seg = segs_by_idx.get(int(cit.get("seg_index") or 0))
        if not seg or not seg.get("typos"):
            continue
        anc = cit.get("source_anchor") or {}
        acs, ace = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
        for tp in seg.get("typos") or []:
            tcs, tce = int(tp.get("char_start") or 0), int(tp.get("char_end") or 0)
            orig_w = str(tp.get("original_he") or "").strip()
            sugg_w = str(tp.get("suggested_he") or "").strip()
            if (
                max(acs, tcs) < min(ace, tce)
                and orig_w
                and orig_w in note
                and ("מהזיכרון" in note or "שינוי גרסה" in note or "והחלפת" in note)
            ):
                dk["girsa_variant_note_he"] = f"טעות דפוס בתיבת {orig_w} במקום {sugg_w} כמסומן בגוף הטקסט"
                changed = True
                break
    return changed


def scrub_collective_witness_chunks(doc: dict[str, Any]) -> bool:
    changed = False
    for cit in doc.get("citations") or []:
        for cw in cit.get("collective_witnesses") or []:
            if not isinstance(cw, dict):
                continue
            for key in ("display_ref_he", "display_he"):
                raw_val = cw.get(key)
                if isinstance(raw_val, str) and raw_val:
                    cleaned = strip_raw_chunk_suffix(raw_val)
                    if cleaned != raw_val:
                        cw[key] = cleaned
                        changed = True
    return changed


def _shard_needs_rescore(doc: dict[str, Any]) -> bool:
    return any(
        ((c.get("verification") or {}).get("accuracy_scores") or {}).get("scorer_version") != SCORER_VERSION
        for c in (doc.get("citations") or [])
    )


def finalize_shard(
    doc: dict[str, Any],
    *,
    sqlite_cur: sqlite3.Cursor,
    sqlite_conn: sqlite3.Connection,
    audits_by_id: dict[str, dict[str, Any]],
    lic_resolver: slr.SourceLicenseResolver,
    ctx: CitationCorpusContext,
    close_spans: bool = True,
    create_editorial_if_missing: bool = False,
    re_score: bool = False,
) -> dict[str, bool]:
    """Run deterministic chain/editorial/highlight/score/license finalization idempotently on one shard."""
    ch_chain = ccb.process_shard_chains_and_diyuk(
        doc,
        sqlite_cur=sqlite_cur,
        audits_by_id=audits_by_id,
        lic_resolver=lic_resolver,
        close_spans=close_spans,
    )
    ch_cw = scrub_collective_witness_chunks(doc)
    ch_exp = cep.deduplicate_maamar_expounders(doc)
    ch_ed = sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing)
    ch.annotate_shard_citations(doc)
    has_cits = bool(doc.get("citations"))
    did_score = False
    ch_typg = reconcile_girsa_notes_with_typos(doc)
    ch_down = False
    if has_cits and (
        (bool(ctx.segments_by_ref) and (re_score or ch_chain or ch_ed or ch_typg)) or _shard_needs_rescore(doc)
    ):
        score_maamar_citations(doc, ctx, sqlite_conn=sqlite_conn, write_into_doc=True)
        did_score = True
    if has_cits and enforce_severe_escalate_downgrades(doc):
        ch_down = True
    if did_score or ch_down:
        if sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
            ch_ed = True
        ch.annotate_shard_citations(doc)
    ch_lic = slr.enrich_shard_licenses(doc, lic_resolver)
    return {
        "chains_changed": bool(ch_chain or ch_cw or ch_down),
        "expounders_changed": bool(ch_exp),
        "editorial_changed": bool(ch_ed or ch_typg),
        "rescored": did_score,
        "licenses_changed": bool(ch_lic),
        "changed": bool(ch_chain or ch_cw or ch_typg or ch_down or ch_exp or ch_ed or did_score or ch_lic),
    }
