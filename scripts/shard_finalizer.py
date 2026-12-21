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
    if has_cits and (re_score or ch_chain or ch_ed or _shard_needs_rescore(doc)):
        score_maamar_citations(doc, ctx, sqlite_conn=sqlite_conn, write_into_doc=True)
        did_score = True
        # Re-sync editorial curly quotes after scoring so newly scored triage_tier / action_flags stay in 100% parity
        if sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
            ch_ed = True
            ch.annotate_shard_citations(doc)
    ch_lic = slr.enrich_shard_licenses(doc, lic_resolver)
    return {
        "chains_changed": bool(ch_chain or ch_cw),
        "expounders_changed": bool(ch_exp),
        "editorial_changed": bool(ch_ed),
        "rescored": did_score,
        "licenses_changed": bool(ch_lic),
        "changed": bool(ch_chain or ch_cw or ch_exp or ch_ed or did_score or ch_lic),
    }
