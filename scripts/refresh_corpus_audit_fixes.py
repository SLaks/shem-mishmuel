#!/usr/bin/env python3
"""Zero-Token Deterministic Corpus Refresh for the 8 Audit-Driven Systemic Fixes.

Safely upgrades existing shards in-place (never mutating `source_raw`, `source_nikud`,
or `citation_id`):
  1. Mines recurring left-edge polarity/clause particles into `local_db/pipeline_learning.json`
     (`mine_corpus_span_edge_particles`).
  2. Fix 3: Cleans `angle_label_he` (strips `'כיוון: '` prefix, removes singleton/ungrounded/
     dangling labels, and re-clusters genuine multi-member / expounder angles via
     `citation_expounder_pipeline.run_stage0`).
  3. Fix 4: Re-runs `annotate_shard_citations` (adaptive left-edge particles + relaxed 12-20w
     highlighting + laminar `quote_spans` x `diyuk_span`) and `sanitize_and_verify_girsa_note`.
  4. Fix 5: Runs `deduplicate_maamar_expounders`.
  5. Fix 6: Re-runs `link_citation_chains`, scrubs raw `(קטע ...)` / `#NNN` from
     `collective_witnesses`, and rescores citations via `score_maamar_citations`
     (capping `avail=False` at `<= 0.45`, cue-masked lexical fidelity, work-dispersion guard).
  6. Fix 7 + Fix 1: Resolves clean Otzaria `display_ref_he` headings, re-centers cutoff parallel
     excerpts via `center_chiddush_excerpt` ONLY when full text exists in SQLite and footnote
     entailment recall >= existing excerpt, and repairs duplicate/off-segment parallel DHs.
  7. Rebuilds corpus indexes via `rebuild_and_commit_corpus_indexes`.

Usage:
  uv run python scripts/refresh_corpus_audit_fixes.py --all-shards
  uv run python scripts/refresh_corpus_audit_fixes.py --all-shards --dry-run
  uv run python scripts/refresh_corpus_audit_fixes.py --run-dir local_db/runs/<run>
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
import sqlite3
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import citation_highlighter as ch
import parallel_retriever as pr
import prepare_citation_review_packets as pcrp
from shard_finalizer import enforce_severe_escalate_downgrades, scrub_collective_witness_chunks
from smlib.adaptive_learning import (
    DEFAULT_LEARNING_PATH,
    AdaptiveLearningStore,
    get_cached_learning_store,
    mine_corpus_nikud_and_rt_consensus,
    mine_corpus_span_edge_particles,
)
from smlib.audits_store import load_audits_doc
from smlib.blind import gate
from smlib.citation_graph import (
    DEFAULT_GRAPH_DB_PATH,
    clean_complete_angle_phrase,
    ensure_citation_graph_schema,
    is_angle_label_grounded_in_maamar,
    is_clean_angle_label_he,
    open_citation_graph,
)
from smlib.citation_scorer import CitationCorpusContext, score_maamar_citations
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.hebrew_norm import center_chiddush_excerpt, check_excerpt_footnote_entailment
from smlib.hebrew_text import RAW_CHUNK_MARKER_RE, strip_raw_chunk_suffix
from smlib.io import ensure_utf8_stdio, fast_loads, open_sqlite
from smlib.logging_utils import get_logger
from smlib.schemas import JsonObject, resolve_run_scope

DATA_DIR = ROOT / "data"
MAAMARIM_DIR = DATA_DIR / "maamarim"
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"

log = get_logger("refresh_corpus_audit_fixes")
_OTZARIA_CHUNK_MARKER_RE = RAW_CHUNK_MARKER_RE


def _build_maamar_text(doc: dict[str, Any]) -> str:
    return " ".join(
        [
            str((doc.get("title") or {}).get("header_he") or ""),
            str((doc.get("mavo") or {}).get("summary_he") or ""),
            *(
                f"{s.get('source_raw') or ''} {s.get('step_he') or ''}"
                for s in (doc.get("segments") or [])
                if isinstance(s, dict)
            ),
        ]
    )


def _fetch_full_parallel_text(sqlite_cur: sqlite3.Cursor, par: dict[str, Any]) -> tuple[str, str, str]:
    """Return `(full_he_text, work_he, he_ref)` from `sefaria.sqlite` for one parallel entry."""
    sref = str(par.get("sefaria_ref") or "").strip()
    if not sref:
        return ("", "", "")
    if sref.startswith("Otzaria:") or str(par.get("source_provider") or "") == "otzaria":
        try:
            row = sqlite_cur.execute(
                "SELECT he_text, work_he, he_ref FROM external_segments WHERE ext_ref=? LIMIT 1",
                (sref,),
            ).fetchone()
            if row:
                return (str(row[0] or ""), str(row[1] or ""), str(row[2] or ""))
        except sqlite3.OperationalError:
            pass
    try:
        row_seg = sqlite_cur.execute(
            "SELECT he_text, '', he_ref FROM segments WHERE sefaria_ref=? LIMIT 1",
            (sref,),
        ).fetchone()
        if row_seg:
            return (str(row_seg[0] or ""), "", str(row_seg[2] or ""))
    except sqlite3.OperationalError:
        pass
    for sql_q in (
        "SELECT he_text, section_title_he, he_ref FROM shem_mishmuel_corpus WHERE unit_ref=? LIMIT 1",
        "SELECT he_text, work_he, he_ref FROM external_segments WHERE ext_ref=? LIMIT 1",
    ):
        try:
            row_opt = sqlite_cur.execute(sql_q, (sref,)).fetchone()
            if row_opt:
                return (str(row_opt[0] or ""), str(row_opt[1] or ""), str(row_opt[2] or ""))
        except sqlite3.OperationalError:
            continue
    return ("", "", "")


def _refresh_parallels(
    doc: dict[str, Any],
    sqlite_cur: sqlite3.Cursor,
    stats: Counter[str],
) -> bool:
    pars = doc.get("parallels") or []
    if not pars:
        return False
    changed = False
    segs_by_idx = {int(s["seg_index"]): str(s.get("source_raw") or "") for s in doc.get("segments") or []}
    cited_excerpts = [
        str(c.get("canonical_excerpt_he") or "") for c in (doc.get("citations") or []) if c.get("canonical_excerpt_he")
    ]
    used_dhs: set[str] = set()
    dh_counts: Counter[str] = Counter(str(p.get("dibur_hamatchil_he") or "").strip() for p in pars)

    for par in pars:
        if not isinstance(par, dict):
            continue
        sref = str(par.get("sefaria_ref") or "").strip()
        old_disp = str(par.get("display_ref_he") or "").strip()
        old_ex = str(par.get("target_excerpt_he") or "")
        is_otz = sref.startswith("Otzaria:") or str(par.get("source_provider") or "") == "otzaria"
        needs_cutoff_fix = bool(old_ex and (old_ex.startswith("...") or old_ex.endswith("...") or len(old_ex) >= 500))
        full_txt = ""
        work_he = ""
        he_ref = ""
        if is_otz or needs_cutoff_fix or _OTZARIA_CHUNK_MARKER_RE.search(old_disp):
            full_txt, work_he, he_ref = _fetch_full_parallel_text(sqlite_cur, par)

        if is_otz and (full_txt or _OTZARIA_CHUNK_MARKER_RE.search(old_disp) or not old_disp or old_disp == work_he):
            t_work = work_he or str((par.get("target_work") or {}).get("sefer_he") or "")
            new_disp = pr.resolve_otzaria_display_ref_he(sref, t_work, he_ref or old_disp, full_txt)
            if new_disp and new_disp != old_disp:
                par["display_ref_he"] = new_disp
                changed = True
                stats["otzaria_disp_updated"] += 1
        elif _OTZARIA_CHUNK_MARKER_RE.search(old_disp):
            cleaned_d = strip_raw_chunk_suffix(old_disp)
            if cleaned_d and cleaned_d != old_disp:
                par["display_ref_he"] = cleaned_d
                changed = True
                stats["otzaria_disp_updated"] += 1

        if needs_cutoff_fix and full_txt and len(full_txt) > len(old_ex):
            si = int(par.get("seg_index") or 1)
            seg_raw = segs_by_idx.get(si, "")
            fn_he = str(par.get("footnote_he") or par.get("one_line_note_he") or "")
            new_ex = center_chiddush_excerpt(
                full_txt,
                seg_raw,
                cited_excerpts=cited_excerpts,
                footnote_he=fn_he,
                max_len=780,
            )
            if new_ex and new_ex != old_ex:
                from smlib.citation_matcher import is_quote_only_parallel

                seg_cits_ex = [
                    str(c.get("canonical_excerpt_he") or "")
                    for c in (doc.get("citations") or [])
                    if int(c.get("seg_index") or 0) == si and c.get("canonical_excerpt_he")
                ]
                old_rec, _, _ = check_excerpt_footnote_entailment(old_ex, fn_he)
                new_rec, _, _ = check_excerpt_footnote_entailment(new_ex, fn_he)
                if (
                    new_rec >= old_rec
                    and "... ... ..." not in new_ex
                    and (is_quote_only_parallel(old_ex, seg_cits_ex) or not is_quote_only_parallel(new_ex, seg_cits_ex))
                ):
                    par["target_excerpt_he"] = new_ex
                    changed = True
                    stats["parallel_excerpts_recentered"] += 1

        si_dh = int(par.get("seg_index") or 1)
        seg_raw_dh = segs_by_idx.get(si_dh, "")
        old_dh = str(par.get("dibur_hamatchil_he") or "").strip()
        if seg_raw_dh and (not old_dh or dh_counts.get(old_dh, 0) >= 3 or old_dh in used_dhs):
            new_dh = pr.derive_segment_anchored_dh(seg_raw_dh, old_dh, used_dhs)
            if new_dh and new_dh != old_dh:
                par["dibur_hamatchil_he"] = new_dh
                changed = True
                stats["parallel_dh_repaired"] += 1
        elif old_dh:
            used_dhs.add(old_dh)

    return changed


def _mine_corpus_adaptive_angle_and_honorific_patterns(
    shard_docs: Sequence[Mapping[str, Any]],
    store: AdaptiveLearningStore,
    *,
    run_id: str,
) -> tuple[int, int]:
    """Mine corpus-ubiquitous angle stems (>=45% maamar DF across >=3 sections) & recurring multi-word honorific RTs."""
    from smlib.adaptive_patterns import record_pattern_feedback
    from smlib.citation_graph import content_stems
    from smlib.hebrew_norm import norm_quotes, strip_proclitics
    from smlib.hebrew_text import strip_diacritics

    n_docs = len(shard_docs)
    if n_docs < 6:
        return 0, 0
    stem_mids: dict[str, list[str]] = {}
    stem_secs: dict[str, set[str]] = {}
    rt_mids: dict[str, list[str]] = {}
    honorific_markers = ("עליו השלום", "זכרונו לברכה", "זכרונם לברכה", "ברוך הוא", "יתברך", "אבינו", "המלך", "הראשון")
    for doc in shard_docs:
        mid = str(doc.get("maamar_id") or "")
        sec = str(doc.get("section_id") or "")
        if not mid:
            continue
        doc_stems: set[str] = set()
        doc_rts: set[str] = set()
        for seg in doc.get("segments") or []:
            if not isinstance(seg, Mapping):
                continue
            doc_stems.update(
                st for st in content_stems(strip_diacritics(str(seg.get("source_raw") or ""))) if len(st) >= 3
            )
            for rt in seg.get("rashei_tevos") or ():
                if not isinstance(rt, Mapping):
                    continue
                abbr = norm_quotes(str(rt.get("abbr") or "")).strip()
                exp_h = str(rt.get("expanded_he") or "").strip()
                if '"' in abbr and len(exp_h.split()) >= 2 and any(hm in exp_h for hm in honorific_markers):
                    base_rt = strip_proclitics(abbr, max_strip=1, min_stem_len=3)
                    doc_rts.add(base_rt if '"' in base_rt else abbr)
        for st in doc_stems:
            stem_mids.setdefault(st, []).append(mid)
            if sec:
                stem_secs.setdefault(st, set()).add(sec)
        for rt_k in doc_rts:
            rt_mids.setdefault(rt_k, []).append(mid)

    n_ubiq = 0
    df_floor = max(4, int(n_docs * 0.48))
    for st, mids_list in sorted(stem_mids.items()):
        if len(mids_list) >= df_floor and len(stem_secs.get(st, set())) >= 3:
            for m_src in mids_list[:4]:
                record_pattern_feedback(
                    store,
                    pattern_id="ubiquitous_angle_stems_he",
                    tokens=(st,),
                    action="add",
                    source_id=m_src,
                    run_id=run_id,
                    example=f"maamar_df={len(mids_list)}/{n_docs}",
                )
            n_ubiq += 1

    n_hon = 0
    rt_floor = max(4, int(n_docs * 0.15))
    for rt_k, mids_list in sorted(rt_mids.items()):
        if len(mids_list) >= rt_floor:
            for m_src in mids_list[:4]:
                record_pattern_feedback(
                    store,
                    pattern_id="quote_memory_honorific_abbrs_he",
                    tokens=(rt_k,),
                    action="add",
                    source_id=m_src,
                    run_id=run_id,
                    example=f"honorific_rt_df={len(mids_list)}/{n_docs}",
                )
            n_hon += 1
    return n_ubiq, n_hon


def refresh_shard_in_place(
    doc: dict[str, Any],
    *,
    sqlite_cur: sqlite3.Cursor,
    sqlite_conn: sqlite3.Connection,
    ctx: CitationCorpusContext,
    overrides: dict[str, Any],
    learning_path: Path,
    stats: Counter[str],
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
    musagim_entries: list[dict[str, object]],
    feedback_events: list[tuple[str, str, str, str]],
) -> bool:
    """Apply all deterministic audit fixes idempotently to one shard without touching raw/nikud/citation_id."""
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk

    changed = False
    maamar_text = _build_maamar_text(doc)
    mavo_hdr = f"{(doc.get('title') or {}).get('header_he') or ''} {(doc.get('mavo') or {}).get('summary_he') or ''}"
    seg_ctx_by_idx = {
        int(s.get("seg_index") or 0): f"{mavo_hdr} {s.get('source_raw') or ''} {s.get('step_he') or ''}"
        for s in (doc.get("segments") or [])
        if isinstance(s, dict)
    }
    ubiq_stems = load_effective_pattern_set_from_disk("ubiquitous_angle_stems_he", learning_path=learning_path)

    # Fix 3: sanitize any existing legacy `'כיוון: '` / dangling / ungrounded angle labels
    for cit in doc.get("citations") or []:
        old_lbl = str(cit.get("angle_label_he") or "").strip()
        if old_lbl:
            has_exps = bool(cit.get("expounding_sources"))
            cleaned_lbl = clean_complete_angle_phrase(old_lbl, learning_path=learning_path)
            cit_ctx = seg_ctx_by_idx.get(int(cit.get("seg_index") or 0), "")
            is_grounded = is_angle_label_grounded_in_maamar(
                cleaned_lbl,
                maamar_text,
                citation_context_he=cit_ctx,
                learning_path=learning_path,
                preloaded_ubiquitous_stems=ubiq_stems,
            )
            if (
                old_lbl.startswith("כיוון:")
                or not cleaned_lbl
                or not is_clean_angle_label_he(cleaned_lbl, learning_path=learning_path)
                or not is_grounded
            ):
                if has_exps and cleaned_lbl and is_grounded:
                    cit["angle_label_he"] = cleaned_lbl
                else:
                    cit.pop("angle_label_he", None)
                    if not has_exps:
                        cit.pop("angle_id", None)
                changed = True
                stats["angle_labels_cleaned"] += 1
            elif cleaned_lbl != old_lbl:
                cit["angle_label_he"] = cleaned_lbl
                changed = True
                stats["angle_labels_cleaned"] += 1

    # Fix 4: sanitize & verify girsa notes + deterministic proclitic-swap `alternative_girsa` sync
    import detect_typos as dt
    import enrich_phase2_apparatus as epa
    import rashei_tevos_resolver as rtr

    rt_ctx_ov = rtr.load_contextual_overrides()
    mid_doc = str(doc.get("maamar_id") or "")
    for seg in doc.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        s_i = int(seg.get("seg_index") or 0)
        new_rts = rtr.extract_rashei_tevos(
            str(seg.get("source_raw") or ""),
            maamar_id=mid_doc,
            seg_index=s_i,
            contextual_overrides=rt_ctx_ov,
            learning_path=learning_path,
        )
        if new_rts != (seg.get("rashei_tevos") or []):
            seg["rashei_tevos"] = new_rts
            changed = True
            stats["rashei_tevos_refreshed_segments"] += 1

    n_geresh_tp = dt.apply_known_geresh_ocr_typos_to_shard(doc, learning_path=learning_path)
    if n_geresh_tp:
        changed = True
        stats["geresh_ocr_typos_added"] += n_geresh_tp

    import temporal_selfref_resolver as tsr_san

    if tsr_san.sanitize_shard_self_refs(doc):
        changed = True
        stats["selfrefs_sanitized_shards"] += 1

    for sr_norm in doc.get("self_refs") or []:
        if isinstance(sr_norm, dict) and sr_norm.get("resolution_method") == "deterministic_idf_selfref":
            sr_norm["resolution_method"] = "shared_source_plus_e5"
            changed = True
            stats["selfref_methods_normalized"] += 1

    for cit in doc.get("citations") or []:
        dc = cit.get("diyuk_check")
        if isinstance(dc, dict):
            ex_txt_g = str((cit.get("source_anchor") or {}).get("exact_text") or "")
            can_ex_g = str(cit.get("canonical_excerpt_he") or "")
            if (
                ex_txt_g
                and can_ex_g
                and str(cit.get("citation_mode") or "") in ("direct_quote", "composite_quote", "paraphrase")
            ):
                g_diff = epa.compute_girsa_word_diff(ex_txt_g, can_ex_g)
                if g_diff.heuristic_kind == "alternative_girsa" and dc.get("girsa_variant_kind") != "alternative_girsa":
                    dc["girsa_variant_kind"] = "alternative_girsa"
                    changed = True
                    stats["girsa_variant_kind_upgraded"] += 1
        if isinstance(dc, dict) and dc.get("girsa_variant_note_he"):
            old_gn = str(dc.get("girsa_variant_note_he") or "")
            new_gn = ccb.sanitize_and_verify_girsa_note(
                old_gn,
                str(cit.get("canonical_excerpt_he") or ""),
                str((cit.get("source_anchor") or {}).get("exact_text") or ""),
                category=str(cit.get("category") or ""),
            )
            if new_gn != old_gn:
                if new_gn:
                    dc["girsa_variant_note_he"] = new_gn
                else:
                    dc.pop("girsa_variant_note_he", None)
                changed = True
                stats["girsa_notes_cleaned"] += 1

    # Fix 4a: primary-source honesty rescue (recording witness upgrades), Zohar anaphora stitching, invariant sync & span closure
    from shard_finalizer import assign_two_tier_makor_remez
    from smlib.editorial_sync import sync_shard_editorial, verify_segment_editorial_parity
    from smlib.print_parity_apparatus import (
        annotate_segment_band2_biur_notes,
        apply_cross_granularity_subsumption,
        bind_apparatus_to_blueprint_moves,
    )
    import source_license_resolver as slr

    pre_refs_by_cid = {
        str(c.get("citation_id") or ""): (
            str(c.get("sefaria_ref") or ""),
            str((c.get("source_anchor") or {}).get("exact_text") or ""),
        )
        for c in (doc.get("citations") or [])
    }
    if ccb.enforce_primary_source_honesty(doc, sqlite_cur, audits_by_id):
        for c_now in doc.get("citations") or []:
            cid_now = str(c_now.get("citation_id") or "")
            old_r, anc_ex_h = pre_refs_by_cid.get(cid_now, ("", ""))
            new_r = str(c_now.get("sefaria_ref") or "")
            if old_r and new_r and old_r != new_r and not new_r.startswith("External:"):
                feedback_events.append(("witness_upgrade", mid_doc, f"{old_r}=>{new_r}", anc_ex_h))
        sync_shard_editorial(doc, create_if_missing=False)
        changed = True
        stats["primary_honesty_rescued_shards"] += 1

    if ccb._stitch_anaphoric_context(doc, sqlite_cur):
        changed = True
        stats["zohar_anaphora_stitched_shards"] += 1

    if ccb.sync_shard_citation_invariants(doc, audits_by_id):
        changed = True
        stats["citation_invariants_synced_shards"] += 1

    if ccb.close_shard_citation_spans(doc):
        sync_shard_editorial(doc, create_if_missing=False)
        changed = True
        stats["citation_spans_closed_shards"] += 1

    # Fix 7 + Fix 1: Otzaria headings, chiddush excerpt centering, DH repair, cross-granularity subsumption
    if _refresh_parallels(doc, sqlite_cur, stats):
        changed = True

    old_pars = list(doc.get("parallels") or [])
    if old_pars:
        sub_pars = apply_cross_granularity_subsumption(
            old_pars,
            doc.get("citations") or [],
            doc.get("self_refs") or [],
        )
        if sub_pars != old_pars:
            kept_pids = {str(p.get("parallel_id") or "") for p in sub_pars}
            for p_old in old_pars:
                if str(p_old.get("parallel_id") or "") not in kept_pids:
                    pr_ref = str(p_old.get("sefaria_ref") or "").strip()
                    if pr_ref and not pr_ref.startswith("Shem MiShmuel"):
                        feedback_events.append(("parallel_reject", mid_doc, pr_ref, "subsumed_or_quote_only"))
            doc["parallels"] = sub_pars
            changed = True
            stats["parallels_subsumed_shards"] += 1

    # Fix 5: intra-maamar & cross-compartment expounder dedup & year-ref normalization
    if cep.deduplicate_maamar_expounders(doc, learning_path=learning_path):
        changed = True
        stats["expounders_deduped_shards"] += 1

    # Fix 6: strict chronological & non-liturgy cited_via links + collective_witnesses chunk scrub
    if ccb.link_citation_chains(doc):
        changed = True
        stats["chains_relinked_shards"] += 1

    if scrub_collective_witness_chunks(doc):
        changed = True
        stats["collective_witness_scrubbed"] += 1

    # Refresh Band-2 biur notes (word-bounded, maamar-deduped, <=48-char kiyzua proximity)
    old_bnotes = [list(s.get("biur_notes") or []) for s in (doc.get("segments") or []) if isinstance(s, dict)]
    annotate_segment_band2_biur_notes(doc, musagim_entries)
    new_bnotes = [list(s.get("biur_notes") or []) for s in (doc.get("segments") or []) if isinstance(s, dict)]
    if new_bnotes != old_bnotes:
        bind_apparatus_to_blueprint_moves(doc)
        changed = True
        stats["biur_notes_refreshed_shards"] += 1

    # Fix 4: adaptive-learning quote_spans + laminar quote_spans x diyuk_span + makor/remez tier sync
    n_hl = ch.annotate_shard_citations(doc, overrides=overrides, learning_path=learning_path)
    if n_hl:
        changed = True
        stats["citations_rehighlighted"] += n_hl

    ch_tier_r, _ = assign_two_tier_makor_remez(doc)
    if ch_tier_r:
        changed = True
        stats["makor_remez_reassigned_shards"] += 1

    if slr.enrich_shard_licenses(doc, lic_resolver):
        changed = True
        stats["licenses_reconciled_shards"] += 1

    # Fix 6 + Fix 2: rescore all citations with avail=False <= 0.45, cue-masking & dispersion guard
    if doc.get("citations"):
        old_modes = [str(c.get("citation_mode") or "") for c in doc["citations"]]
        old_scores = [((c.get("verification") or {}).get("accuracy_scores") or {}).copy() for c in doc["citations"]]
        score_maamar_citations(doc, ctx, sqlite_conn=sqlite_conn, write_into_doc=True)
        new_modes = [str(c.get("citation_mode") or "") for c in doc["citations"]]
        new_scores = [(c.get("verification") or {}).get("accuracy_scores") or {} for c in doc["citations"]]
        if new_modes != old_modes:
            sync_shard_editorial(doc, create_if_missing=False)
            changed = True
        if new_scores != old_scores:
            changed = True
            stats["citations_rescored_shards"] += 1

    # Ensure zero stale/orphaned curly quotes or sub-segment split parity issues remain after refresh
    cits_by_seg_ed: dict[int, list[dict[str, Any]]] = {}
    for c_ed in doc.get("citations") or []:
        cits_by_seg_ed.setdefault(int(c_ed.get("seg_index") or 0), []).append(c_ed)
    srefs_by_seg_ed: dict[int, list[dict[str, Any]]] = {}
    for sr_ed in doc.get("self_refs") or []:
        srefs_by_seg_ed.setdefault(int(sr_ed.get("seg_index") or 0), []).append(sr_ed)
    has_ed_issue = any(
        bool(
            verify_segment_editorial_parity(
                seg_ed,
                cits_by_seg_ed.get(int(seg_ed.get("seg_index") or 0), []),
                srefs_by_seg_ed.get(int(seg_ed.get("seg_index") or 0), []),
            )
        )
        for seg_ed in (doc.get("segments") or [])
        if isinstance(seg_ed, dict)
    )
    if has_ed_issue and sync_shard_editorial(doc, create_if_missing=False):
        changed = True
        stats["editorial_parity_repaired_shards"] += 1

    return changed


def _run_refresh(
    shard_paths: list[Path],
    *,
    dry_run: bool,
    sqlite_path: Path,
    graph_db_path: Path,
    learning_path: Path,
) -> int:
    stats: Counter[str] = Counter()
    loaded: list[tuple[Path, dict[str, Any]]] = []
    before_issues: list[Any] = []
    for sp in shard_paths:
        doc = fast_loads(sp.read_text(encoding="utf-8"))
        loaded.append((sp, doc))
        before_issues.extend(pcrp.audit_shard_deterministic(doc))

    before_sum = pcrp.summarize_audit_issues(before_issues, len(loaded))
    print(
        f"[before] shards={before_sum.shards_checked} P0={before_sum.p0_count} "
        f"P1={before_sum.p1_count} P2={before_sum.p2_count} P3={before_sum.p3_count}"
    )

    if not dry_run:
        from smlib.obligation_ledger import mine_and_record_note88_pattern_feedback

        shard_only_docs = [d for _, d in loaded]

        def _mine_all_patterns(store: AdaptiveLearningStore) -> tuple[int, int, int, int]:
            n_edge = mine_corpus_span_edge_particles(
                shard_only_docs,
                store,
                run_id="refresh_corpus_audit_fixes_v1",
            )
            n_pat = mine_and_record_note88_pattern_feedback(
                shard_only_docs,
                store,
                run_id="refresh_note88_patterns_v1",
            )
            import detect_typos as _dt_mine

            n_nk, n_rt = mine_corpus_nikud_and_rt_consensus(
                shard_only_docs,
                store,
                run_id="refresh_nikud_rt_consensus_v1",
            )
            _dt_mine.mine_rare_geresh_ocr_swaps_to_learning(
                shard_only_docs,
                store,
                run_id="refresh_geresh_swaps_v1",
            )
            _mine_corpus_adaptive_angle_and_honorific_patterns(
                shard_only_docs,
                store,
                run_id="refresh_angle_honorific_patterns_v1",
            )
            return n_edge, n_pat, n_nk, n_rt

        mined, mined_pat, mined_nk, mined_rt = AdaptiveLearningStore.locked_update(learning_path, _mine_all_patterns)
        print(
            f"[adaptive-learning] mined/recorded {mined} edge-particle + "
            f"{mined_pat} Note-88 pattern + {mined_nk} nikud + {mined_rt} RT observation(s) -> {learning_path}"
        )

    overrides = ch.load_overrides()
    needed_refs = {
        str(c.get("sefaria_ref") or "").strip()
        for _, d in loaded
        for c in (d.get("citations") or [])
        if c.get("sefaria_ref")
    }
    ctx = CitationCorpusContext.from_sqlite(sqlite_path, needed_refs=needed_refs, dry_run=dry_run)

    changed_writes: list[tuple[Path, dict[str, Any]]] = []
    snapshots: dict[str, tuple[list[tuple[int, str, str]], list[str]]] = {}
    audits_dir_pre = DATA_DIR / "audits"
    audits_doc_pre = load_audits_doc(audits_dir_pre, manifest={}, root=ROOT) if audits_dir_pre.exists() else None
    audits_by_id_pre = {
        str(a.get("audit_id") or ""): a for a in ((audits_doc_pre or {}).get("audits") or []) if isinstance(a, dict)
    }
    with open_sqlite(sqlite_path, readonly=True) as con:
        cur = con.cursor()
        import temporal_selfref_resolver as tsr
        from smlib.editorial_sync import sync_shard_editorial as _sync_sr_ed

        for _sp_s, _doc_s in loaded:
            _mid_s = str(_doc_s.get("maamar_id") or _sp_s.stem)
            snapshots[_mid_s] = (
                [
                    (int(s.get("seg_index") or 0), str(s.get("source_raw") or ""), str(s.get("source_nikud") or ""))
                    for s in (_doc_s.get("segments") or [])
                ],
                [str(c.get("citation_id") or "") for c in (_doc_s.get("citations") or [])],
            )
        loaded_by_mid = {str(d.get("maamar_id") or sp.stem): d for sp, d in loaded}
        n_sr_all, sr_changed_mids = tsr.harvest_high_confidence_selfrefs(
            loaded_by_mid,
            con,
            store=get_cached_learning_store(learning_path),
        )
        if n_sr_all:
            stats["selfrefs_harvested"] += n_sr_all
            for sr_mid in sr_changed_mids:
                _sync_sr_ed(loaded_by_mid[sr_mid], create_if_missing=False)
        import source_license_resolver as _slr_init
        from smlib.adaptive_learning import make_parallel_pair_key
        from smlib.print_parity_apparatus import load_merged_curated_musagim_entries

        lic_res_shared = _slr_init.SourceLicenseResolver()
        musagim_shared = load_merged_curated_musagim_entries(write_back=False)
        refresh_fb_events: list[tuple[str, str, str, str]] = []
        for sp, doc in loaded:
            mid_k = str(doc.get("maamar_id") or sp.stem)
            did_change = refresh_shard_in_place(
                doc,
                sqlite_cur=cur,
                sqlite_conn=con,
                ctx=ctx,
                overrides=overrides,
                learning_path=learning_path,
                stats=stats,
                audits_by_id=audits_by_id_pre,
                lic_resolver=lic_res_shared,
                musagim_entries=musagim_shared,
                feedback_events=refresh_fb_events,
            )
            if enforce_severe_escalate_downgrades(doc, audits_by_id=audits_by_id_pre):
                _sync_sr_ed(doc, create_if_missing=False)
                ch.annotate_shard_citations(doc, overrides=overrides, learning_path=learning_path)
                did_change = True
                stats["status_lattice_downgraded_shards"] += 1
            if did_change or mid_k in sr_changed_mids:
                post_segs = [
                    (int(s.get("seg_index") or 0), str(s.get("source_raw") or ""), str(s.get("source_nikud") or ""))
                    for s in (doc.get("segments") or [])
                ]
                post_cids = [str(c.get("citation_id") or "") for c in (doc.get("citations") or [])]
                gate(
                    post_segs == snapshots[mid_k][0],
                    "refresh_corpus_audit_fixes",
                    "immutable_segment_violation",
                    f"Shard {mid_k} mutated source_raw/source_nikud during refresh!",
                )
                gate(
                    post_cids == snapshots[mid_k][1],
                    "refresh_corpus_audit_fixes",
                    "immutable_citation_id_violation",
                    f"Shard {mid_k} mutated citation_id order/set during refresh!",
                )
                changed_writes.append((sp, doc))

    # Persist verified rescue & subsumption feedback into AdaptiveLearningStore when not dry_run
    if not dry_run:
        if refresh_fb_events:

            def _record_refresh_fb(store_fb: AdaptiveLearningStore) -> int:
                rec_cnt = 0
                for kind_fb, mid_fb, payload_fb, ex_fb in refresh_fb_events:
                    if kind_fb == "witness_upgrade" and "=>" in payload_fb:
                        o_r, n_r = payload_fb.split("=>", 1)
                        store_fb.record_witness_upgrade(
                            o_r,
                            n_r,
                            anchor_text=ex_fb,
                            source_id=mid_fb,
                            run_id="refresh_primary_honesty_v1",
                        )
                        if ex_fb:
                            store_fb.record_paraphrase_redirect(
                                ex_fb,
                                n_r,
                                source_id=mid_fb,
                                run_id="refresh_primary_honesty_v1",
                            )
                        rec_cnt += 1
                    elif kind_fb == "parallel_reject" and payload_fb:
                        store_fb.record_observation(
                            "parallel",
                            "rejected_pairs",
                            make_parallel_pair_key(mid_fb, payload_fb),
                            outcome="reject",
                            source_id=mid_fb,
                            run_id="refresh_parallel_subsumption_v1",
                            example=ex_fb,
                        )
                        rec_cnt += 1
                return rec_cnt

            AdaptiveLearningStore.locked_update(learning_path, _record_refresh_fb)
        all_shard_docs: dict[str, dict[str, Any]] = {str(d.get("maamar_id") or sp.stem): d for sp, d in loaded}
        for sp in sorted(MAAMARIM_DIR.glob("*/*.json")):
            if sp.stem not in all_shard_docs:
                d_other = fast_loads(sp.read_text(encoding="utf-8"))
                all_shard_docs[str(d_other.get("maamar_id") or sp.stem)] = d_other
        audits_doc = audits_doc_pre
        gate(
            audits_doc is not None,
            "refresh_corpus_audit_fixes",
            "missing_audits_dir",
            f"Missing audits directory: {audits_dir_pre}",
        )
        assert_audits_doc = audits_doc if audits_doc is not None else {}
        # Run Stage 0 in memory BEFORE the single atomic corpus commit so citation angles
        # and all shard/index/manifest updates land together in one pass.
        loaded_by_path = {sp: doc for sp, doc in loaded}
        changed_by_path = {sp: doc for sp, doc in changed_writes}
        if graph_db_path.parent.is_dir():
            with open_sqlite(sqlite_path, readonly=True) as s_con:
                with open_citation_graph(graph_db_path) as g_con:
                    ensure_citation_graph_schema(g_con)
                    stage0_res = cep.run_stage0(
                        shard_paths,
                        sqlite_cur=s_con.cursor(),
                        graph_conn=g_con,
                        write_shards=False,
                        learning_path=learning_path,
                        shard_docs_by_path=loaded_by_path,
                    )
                    for cp in stage0_res.get("changed_paths") or ():
                        if cp in loaded_by_path:
                            changed_by_path[cp] = loaded_by_path[cp]
                    print(f"[citation-graph] stage0: { {k: v for k, v in stage0_res.items() if k != 'changed_paths'} }")
        else:
            log.warning("Graph DB directory missing (%s); skipped citation_graph stage0 re-clustering.", graph_db_path)

        final_writes = list(changed_by_path.items())
        rebuild_and_commit_corpus_indexes(
            data_dir=DATA_DIR,
            shard_docs=all_shard_docs,
            audits_doc=assert_audits_doc,
            sqlite_path=sqlite_path,
            changed_shard_writes=final_writes,
            stage="refresh_corpus_audit_fixes",
        )

        after_issues = []
        for sp in shard_paths:
            d_now = loaded_by_path.get(sp) or fast_loads(sp.read_text(encoding="utf-8"))
            after_issues.extend(pcrp.audit_shard_deterministic(d_now))
    else:
        after_issues = []
        for _sp, doc in loaded:
            after_issues.extend(pcrp.audit_shard_deterministic(doc))

    after_sum = pcrp.summarize_audit_issues(after_issues, len(loaded))
    print(
        f"[after]  shards={after_sum.shards_checked} P0={after_sum.p0_count} "
        f"P1={after_sum.p1_count} P2={after_sum.p2_count} P3={after_sum.p3_count}"
    )
    print(f"[changed_shards] {len(changed_writes)} / {len(loaded)} {'(dry-run)' if dry_run else '(written)'}")
    print(f"[stats] {dict(sorted(stats.items()))}")
    all_keys = sorted(set(before_sum.defect_counts) | set(after_sum.defect_counts))
    print("[defect_deltas]")
    for k in all_keys:
        b = before_sum.defect_counts.get(k, 0)
        a = after_sum.defect_counts.get(k, 0)
        if b != a or a > 0:
            print(f"  {k}: {b} -> {a} ({a - b:+d})")
    return 0


def main() -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Deterministic zero-token refresh for the 8 audit-driven systemic fixes")
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--all-shards", action="store_true", help="Refresh all shards under data/maamarim/")
    scope.add_argument("--run-dir", help="Path to local_db/runs/<run_id> to scope refresh")
    ap.add_argument("--dry-run", action="store_true", help="Report exact changes/deltas without writing files")
    args = ap.parse_args()

    if args.all_shards:
        shard_paths = sorted(MAAMARIM_DIR.glob("*/*.json"))
    else:
        shard_paths = list(resolve_run_scope(Path(args.run_dir), MAAMARIM_DIR).shard_paths)

    if not shard_paths:
        log.warning("No shards matched scope; nothing to do.")
        return 0

    return _run_refresh(
        shard_paths,
        dry_run=bool(args.dry_run),
        sqlite_path=DEFAULT_SQLITE_PATH,
        graph_db_path=DEFAULT_GRAPH_DB_PATH,
        learning_path=DEFAULT_LEARNING_PATH,
    )


if __name__ == "__main__":
    raise SystemExit(main())
