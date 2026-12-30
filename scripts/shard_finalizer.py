#!/usr/bin/env python3
"""Unified Idempotent Shard Finalizer (`scripts/shard_finalizer.py`).

Consolidates the per-shard post-mutation finalization sequence shared by both
`assemble_and_merge.py` (incremental + full rebuild) and `backfill_discovered_citations.py`:
  1. Citation chains, anaphora context stitching, and verbal diyuk (`citation_chain_builder`).
  2. Editorial punctuation / sub-segment parity sync (`smlib.editorial_sync`).
  3. Inline citation span highlighting (`citation_highlighter`).
  4. 8-dimension citation accuracy scoring (`smlib.citation_scorer`) & severe status-lattice downgrades.
  5. Teacher-Student Structural CRF `blueprint_moves` (`smlib.structural_crf`).
  6. Print-parity apparatus enrichment (`smlib.print_parity_apparatus`: idiom gloss promotion,
     adjacent-verse ellipsis tails, intra-maamar knal self-refs, expounder stances, 3-axis
     parallel taxonomy & subsumption, Band-2 biur notes, and apparatus-to-blueprint binding).
  7. Two-tier `Makor` / `Remez` classification & inline authorial gloss splitting.
  8. Source license & version metadata enrichment (`source_license_resolver`).

Kept as a top-level script (outside `scripts/smlib/`) to preserve strict downward dependency
direction inside `smlib`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
import sqlite3
import sys
from typing import Any, TypedDict

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import citation_highlighter as ch
from smlib.catalog import is_moed_section
from smlib.citation_scorer import (
    SCORER_VERSION,
    CitationCorpusContext,
    check_status_lattice,
    score_maamar_citations,
)
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import strip_raw_chunk_suffix
from smlib.hybrid_witness import slice_quote_affine_smith_waterman
from smlib.io import serialize_json_bytes
from smlib.paths import LOCAL_DB_DIR
from smlib.print_parity_apparatus import (
    bind_apparatus_to_blueprint_moves,
    build_adjacent_verse_lookup_for_docs,
    enrich_shard_print_parity,
    load_merged_curated_musagim_entries,
)
from smlib.structural_crf import annotate_shard_blueprint_moves
import source_license_resolver as slr

_SEVERE_DOWNGRADE_FLAGS: frozenset[str] = frozenset(
    {
        "EXPLICIT_WORK_MISMATCH",
        "CHAZAL_CUE_NON_CHAZAL_WITNESS",
        "SUPERCOMMENTARY_OVER_BASE",
    }
)

_MUSAGIM_CACHE: tuple[tuple[int, int], list[dict[str, object]]] | None = None


class FinalizeShardResult(TypedDict):
    chains_changed: bool
    expounders_changed: bool
    editorial_changed: bool
    rescored: bool
    licenses_changed: bool
    changed: bool


def _get_cached_musagim_entries() -> list[dict[str, object]]:
    global _MUSAGIM_CACHE
    target = LOCAL_DB_DIR / "biurei_musagim_curated.json"
    try:
        st = target.stat()
        sig = (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        sig = (-1, -1)
    cached = _MUSAGIM_CACHE
    if cached is not None and cached[0] == sig:
        return cached[1]
    entries = load_merged_curated_musagim_entries(musagim_path=target, write_back=False)
    _MUSAGIM_CACHE = (sig, entries)
    return entries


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


def score_and_enforce_status_lattice(
    doc: dict[str, Any],
    ctx: CitationCorpusContext,
    *,
    sqlite_conn: sqlite3.Connection,
    audits_by_id: dict[str, dict[str, Any]],
) -> bool:
    """Rescore all citations on `doc` and immediately enforce severe status-lattice downgrades."""
    if not doc.get("citations"):
        return False
    score_maamar_citations(doc, ctx, sqlite_conn=sqlite_conn, write_into_doc=True)
    return enforce_severe_escalate_downgrades(doc, audits_by_id=audits_by_id)


def sync_girsa_variant_and_note(doc: dict[str, Any]) -> tuple[int, int]:
    """Upgrade deterministic proclitic-swap `alternative_girsa` diffs and sanitize/verify all `girsa_variant_note_he` strings."""
    import enrich_phase2_apparatus as epa

    upgraded = 0
    cleaned = 0
    for cit in doc.get("citations") or []:
        dc = cit.get("diyuk_check")
        if not isinstance(dc, dict):
            continue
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
                upgraded += 1
        if dc.get("girsa_variant_note_he"):
            old_gn = str(dc.get("girsa_variant_note_he") or "")
            new_gn = ccb.sanitize_and_verify_girsa_note(
                old_gn,
                can_ex_g,
                ex_txt_g,
                category=str(cit.get("category") or ""),
                sefaria_ref=str(cit.get("sefaria_ref") or ""),
            )
            if new_gn != old_gn:
                if new_gn:
                    dc["girsa_variant_note_he"] = new_gn
                else:
                    dc.pop("girsa_variant_note_he", None)
                cleaned += 1
    return upgraded, cleaned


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
    learning_path: Path | None = None,
) -> FinalizeShardResult:
    """Run deterministic chain/editorial/highlight/score/apparatus/CRF/license finalization idempotently."""
    ch_chain = ccb.process_shard_chains_and_diyuk(
        doc,
        sqlite_cur=sqlite_cur,
        audits_by_id=audits_by_id,
        lic_resolver=lic_resolver,
        close_spans=close_spans,
    )
    import detect_typos as dt
    import rashei_tevos_resolver as rtr
    import temporal_selfref_resolver as tsr

    # Ensure `rashei_tevos` is populated before `(דפוס: ...)` -> `typos[]` bridge runs on new shard imports (Sanity #3 M8)
    mid_sf = str(doc.get("maamar_id") or "")
    rt_ov_sf: dict[str, str] | None = None
    for seg_sf in doc.get("segments") or ():
        if isinstance(seg_sf, dict) and not seg_sf.get("rashei_tevos") and str(seg_sf.get("source_raw") or "").strip():
            if rt_ov_sf is None:
                rt_ov_sf = rtr.load_contextual_overrides()
            seg_sf["rashei_tevos"] = rtr.extract_rashei_tevos(
                str(seg_sf.get("source_raw") or ""),
                maamar_id=mid_sf,
                seg_index=int(seg_sf.get("seg_index") or 0),
                contextual_overrides=rt_ov_sf,
                learning_path=learning_path,
            )

    n_pruned_tp = dt.prune_false_positive_typos_in_shard(doc, learning_path=learning_path)
    n_geresh_tp = dt.apply_known_geresh_ocr_typos_to_shard(doc, learning_path=learning_path)
    n_rt_suppressed = rtr.suppress_rt_overlapping_non_acronym_typos(doc)
    ch_sr_san = tsr.sanitize_shard_self_refs(doc)
    ch_cw = scrub_collective_witness_chunks(doc)
    ch_exp = cep.deduplicate_maamar_expounders(doc, learning_path=learning_path)
    ch_ed = sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing)
    ch.annotate_shard_citations(doc, learning_path=learning_path)
    has_cits = bool(doc.get("citations"))
    did_score = False
    ch_typg = reconcile_girsa_notes_with_typos(doc) or bool(n_pruned_tp or n_geresh_tp or n_rt_suppressed)
    g_up, g_cl = sync_girsa_variant_and_note(doc)
    if g_up or g_cl:
        ch_typg = True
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
        ch.annotate_shard_citations(doc, learning_path=learning_path)

    is_moed_sec = is_moed_section(str(doc.get("section_id") or ""))
    ch_bp = annotate_shard_blueprint_moves(doc, is_moed=is_moed_sec)

    pp_before_bytes = serialize_json_bytes(doc)
    adj_verses = build_adjacent_verse_lookup_for_docs(sqlite_cur, (doc,))
    pp_audits: list[dict[str, object]] = []
    existing_aids = set(audits_by_id.keys())
    pp_stats = enrich_shard_print_parity(
        doc,
        adjacent_verse_lookup=adj_verses,
        musagim_entries=_get_cached_musagim_entries(),
        audits_list=pp_audits,
        existing_audit_ids=existing_aids,
    )
    for new_aud in pp_audits:
        aid_new = str(new_aud.get("audit_id") or "")
        if aid_new:
            audits_by_id[aid_new] = new_aud
    ch_pp = serialize_json_bytes(doc) != pp_before_bytes
    ch_pp_cit = int(pp_stats.get("idiom_citations_added", 0)) > 0
    ch_pp_sref = int(pp_stats.get("knal_selfrefs_added", 0)) > 0

    ch_tier, ch_split = assign_two_tier_makor_remez(doc)
    if ch_split or ch_pp_cit or ch_pp_sref:
        if (ch_split or ch_pp_cit) and doc.get("citations"):
            if score_and_enforce_status_lattice(doc, ctx, sqlite_conn=sqlite_conn, audits_by_id=audits_by_id):
                ch_down = True
            did_score = True
        if sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
            ch_ed = True
        ch.annotate_shard_citations(doc, learning_path=learning_path)
        if annotate_shard_blueprint_moves(doc, is_moed=is_moed_sec):
            ch_bp = True
        bind_apparatus_to_blueprint_moves(doc)

    ch_lic = slr.enrich_shard_licenses(doc, lic_resolver)
    return {
        "chains_changed": bool(ch_chain or ch_cw or ch_down or ch_split or ch_pp_cit),
        "expounders_changed": bool(ch_exp),
        "editorial_changed": bool(ch_ed or ch_sr_san or ch_typg or ch_bp or (ch_pp and not ch_pp_cit)),
        "rescored": did_score,
        "licenses_changed": bool(ch_lic),
        "changed": bool(
            ch_chain
            or ch_cw
            or ch_typg
            or ch_down
            or ch_exp
            or ch_ed
            or ch_sr_san
            or did_score
            or ch_lic
            or ch_tier
            or ch_bp
            or ch_pp
        ),
    }


def mine_corpus_adaptive_angle_and_honorific_patterns(
    shard_docs: Sequence[Mapping[str, Any]],
    store: Any,
    *,
    run_id: str,
    learning_path: Path | None = None,
) -> tuple[int, int]:
    """Mine corpus-ubiquitous angle stems (>=48% maamar DF across >=3 sections) & recurring multi-word honorific RTs."""
    from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk, record_pattern_feedback
    from smlib.citation_graph import content_stems
    from smlib.hebrew_norm import norm_quotes, strip_proclitics
    from smlib.hebrew_text import strip_diacritics

    n_docs = len(shard_docs)
    if n_docs < 6:
        return 0, 0
    hon_rx = load_compiled_adaptive_regex_from_disk("honorific_expansion_markers_he", learning_path=learning_path)
    stem_mids: dict[str, list[str]] = {}
    stem_secs: dict[str, set[str]] = {}
    rt_mids: dict[str, list[str]] = {}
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
                if '"' in abbr and len(exp_h.split()) >= 2 and hon_rx.search(exp_h):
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
        uniq_mids = list(dict.fromkeys(mids_list))
        if len(uniq_mids) >= df_floor and len(stem_secs.get(st, set())) >= 3:
            for m_src in uniq_mids[:4]:
                record_pattern_feedback(
                    store,
                    pattern_id="ubiquitous_angle_stems_he",
                    tokens=(st,),
                    action="add",
                    source_id=m_src,
                    run_id=run_id,
                    example=f"maamar_df={len(uniq_mids)}/{n_docs}",
                )
            n_ubiq += 1

    n_hon = 0
    rt_floor = max(4, int(n_docs * 0.15))
    for rt_k, mids_list in sorted(rt_mids.items()):
        uniq_mids = list(dict.fromkeys(mids_list))
        if len(uniq_mids) >= rt_floor:
            for m_src in uniq_mids[:4]:
                record_pattern_feedback(
                    store,
                    pattern_id="quote_memory_honorific_abbrs_he",
                    tokens=(rt_k,),
                    action="add",
                    source_id=m_src,
                    run_id=run_id,
                    example=f"honorific_rt_df={len(uniq_mids)}/{n_docs}",
                )
            n_hon += 1
    return n_ubiq, n_hon


def mine_all_corpus_learning(
    shard_docs: Sequence[Mapping[str, Any]],
    store: Any,
    *,
    run_id: str,
    learning_path: Path | None = None,
) -> dict[str, int]:
    """Unified SSOT adaptive-learning miner shared across assemble_and_merge, enrich_corpus_post_import, and refresh_corpus_audit_fixes."""
    import detect_typos as dt
    from smlib.adaptive_learning import (
        mine_corpus_nikud_and_rt_consensus,
        mine_corpus_span_edge_particles,
    )
    from smlib.obligation_ledger import mine_and_record_note88_pattern_feedback

    docs_list = list(shard_docs)
    n_edge = mine_corpus_span_edge_particles(docs_list, store, run_id=f"{run_id}:edge")
    n_pat = mine_and_record_note88_pattern_feedback(docs_list, store, run_id=f"{run_id}:note88")
    n_nk, n_rt = mine_corpus_nikud_and_rt_consensus(docs_list, store, run_id=f"{run_id}:nk_rt")
    n_ger = dt.mine_rare_geresh_ocr_swaps_to_learning(docs_list, store, run_id=f"{run_id}:geresh")
    n_ang, n_hon = mine_corpus_adaptive_angle_and_honorific_patterns(
        docs_list,
        store,
        run_id=f"{run_id}:ang_hon",
        learning_path=learning_path,
    )
    comp = store.compact_store()
    return {
        "edge_particles": n_edge,
        "note88_patterns": n_pat,
        "nikud_consensus": n_nk,
        "rt_consensus": n_rt,
        "geresh_ocr_swaps": n_ger,
        "ubiquitous_angles": n_ang,
        "honorific_abbrs": n_hon,
        "compacted_pruned": int(comp.get("pruned_entries", 0)),
    }
