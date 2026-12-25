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

from pathlib import Path
import sqlite3
import sys
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import citation_highlighter as ch
from smlib.citation_scorer import (
    SCORER_VERSION,
    CitationCorpusContext,
    check_status_lattice,
    score_maamar_citations,
)
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import strip_raw_chunk_suffix
from smlib.hybrid_witness import slice_quote_affine_smith_waterman
from smlib.structural_crf import annotate_shard_blueprint_moves
import source_license_resolver as slr

_SEVERE_DOWNGRADE_FLAGS: frozenset[str] = frozenset(
    {
        "EXPLICIT_WORK_MISMATCH",
        "CHAZAL_CUE_NON_CHAZAL_WITNESS",
        "SUPERCOMMENTARY_OVER_BASE",
    }
)


def enforce_severe_escalate_downgrades(
    doc: dict[str, Any],
    *,
    audits_by_id: dict[str, dict[str, Any]],
) -> bool:
    """Downgrade deterministic `verified_exact` citations that hit severe escalate or status-lattice flags."""
    changed = False
    raw_cits = doc.get("citations")
    cits_list = raw_cits if isinstance(raw_cits, list) else []
    for cit in cits_list:
        if not isinstance(cit, dict):
            continue
        ver = cit.get("verification") or {}
        if ver.get("status") != "verified_exact":
            continue
        lattice_severe = bool(check_status_lattice(cit, audits_by_id))
        if ver.get("method") == "blind_llm_two_stage" and not lattice_severe:
            continue
        acc = ver.get("accuracy_scores") or {}
        flags = {str(f) for f in (acc.get("action_flags") or ())}
        escalate_severe = acc.get("triage_tier") == "escalate" and (
            bool(flags & _SEVERE_DOWNGRADE_FLAGS)
            or ("LITURGY_VARIANT_CONFLICT" in flags and float(acc.get("rare_idf_recall") or 0.0) < 0.50)
        )
        if escalate_severe or lattice_severe:
            ver["status"] = "verified_paraphrase"
            if cit.get("citation_mode") != "implicit_allusion":
                cit["citation_mode"] = "paraphrase"
            dk = cit.get("diyuk_check")
            if isinstance(dk, dict):
                dk.pop("girsa_variant_note_he", None)
                dk.pop("girsa_variant_kind", None)
            if "apparatus_tier" in cit and (
                cit.get("citation_mode") == "implicit_allusion"
                or not cit.get("quote_spans")
                or "LEXICAL_COLLAPSE" in flags
            ):
                cit["apparatus_tier"] = "remez"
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


def assign_two_tier_makor_remez(doc: dict[str, object]) -> tuple[bool, bool]:
    """Assign `apparatus_tier` (`makor` vs `remez`) and split inline authorial glosses (`פירוש...`, `דהיינו...`, `כלומר...`)."""
    raw_segs = doc.get("segments")
    segs_list = raw_segs if isinstance(raw_segs, list) else []
    segs_by_idx = {
        int(s["seg_index"]): str(s.get("source_raw") or "")
        for s in segs_list
        if isinstance(s, dict) and "seg_index" in s
    }
    changed = False
    anchors_split = False
    raw_cits = doc.get("citations")
    cits_list = raw_cits if isinstance(raw_cits, list) else []
    for cit in cits_list:
        if not isinstance(cit, dict):
            continue
        mode = str(cit.get("citation_mode") or "")
        ver = cit.get("verification") if isinstance(cit.get("verification"), dict) else {}
        v_status = str(ver.get("status") or "")
        acc = ver.get("accuracy_scores") if isinstance(ver.get("accuracy_scores"), dict) else {}
        flags = {str(f) for f in ((acc.get("action_flags") if isinstance(acc, dict) else None) or ())}
        anc = cit.get("source_anchor") or {}
        ex_he = str(cit.get("canonical_excerpt_he") or "")
        seg_raw = segs_by_idx.get(int(cit.get("seg_index") or 0), "")
        cs = int(anc.get("char_start") or 0)
        ce = int(anc.get("char_end") or 0)
        exact = str(anc.get("exact_text") or "")

        # Route span-less / lexical-collapse semantic paraphrases and implicit_allusion to Remez drawer
        has_qspans = bool(cit.get("quote_spans"))
        if mode == "implicit_allusion" or (
            mode == "paraphrase"
            and v_status == "verified_paraphrase"
            and (not has_qspans or "LEXICAL_COLLAPSE" in flags)
        ):
            target_tier = "remez"
        else:
            target_tier = "makor"

        # Run affine-gap Smith-Waterman to split inline authorial glosses (`פירוש`, `דהיינו`, `כלומר`) cleanly
        if (
            target_tier == "makor"
            and ex_he
            and exact
            and seg_raw
            and 0 <= cs < ce <= len(seg_raw)
            and seg_raw[cs:ce] == exact
            and not cit.get("extra_anchors")
            and any(m in exact for m in ("פירוש ", "דהיינו ", "כלומר ", 'ר"ל '))
        ):
            sw = slice_quote_affine_smith_waterman(
                exact,
                ex_he,
                anchor_base_offset=cs,
                citation_mode=mode,
            )
            if len(sw.anchor_spans) >= 2 and all(
                0 <= s_cs < s_ce <= len(seg_raw) and seg_raw[s_cs:s_ce] == s_txt
                for s_cs, s_ce, s_txt in sw.anchor_spans
            ):
                p_cs, p_ce, p_txt = sw.anchor_spans[0]
                cit["source_anchor"] = {"char_start": p_cs, "char_end": p_ce, "exact_text": p_txt}
                cit["extra_anchors"] = [
                    {"char_start": e_cs, "char_end": e_ce, "exact_text": e_txt}
                    for e_cs, e_ce, e_txt in sw.anchor_spans[1:]
                ]
                changed = True
                anchors_split = True

        if cit.get("apparatus_tier") != target_tier:
            cit["apparatus_tier"] = target_tier
            changed = True
    return changed, anchors_split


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
    if has_cits and enforce_severe_escalate_downgrades(doc, audits_by_id=audits_by_id):
        ch_down = True
    if did_score or ch_down:
        if sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
            ch_ed = True
        ch.annotate_shard_citations(doc)
    ch_tier, ch_split = assign_two_tier_makor_remez(doc)
    if ch_split:
        if sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
            ch_ed = True
        ch.annotate_shard_citations(doc)
    sec_slug = str(doc.get("section_id") or "")
    is_moed_sec = sec_slug in {
        "chanukah",
        "purim",
        "pesach",
        "shavuot",
        "rosh-hashanah",
        "erev-rosh-hashanah",
        "shabbat-shuvah",
        "yom-kippur",
        "sukkot",
        "shabbat-chol-hamoed-sukkot",
        "hoshana-rabbah",
        "shemini-atzeret",
    }
    ch_bp = annotate_shard_blueprint_moves(doc, is_moed=is_moed_sec)
    ch_lic = slr.enrich_shard_licenses(doc, lic_resolver)
    return {
        "chains_changed": bool(ch_chain or ch_cw or ch_down or ch_split),
        "expounders_changed": bool(ch_exp),
        "editorial_changed": bool(ch_ed or ch_typg or ch_bp),
        "rescored": did_score,
        "licenses_changed": bool(ch_lic),
        "changed": bool(
            ch_chain or ch_cw or ch_typg or ch_down or ch_exp or ch_ed or did_score or ch_lic or ch_tier or ch_bp
        ),
    }
