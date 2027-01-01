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

from collections.abc import Mapping, MutableMapping, Sequence
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, TypedDict

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import citation_highlighter as ch
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.catalog import is_moed_section
from smlib.citation_scorer import (
    SCORER_VERSION,
    CitationCorpusContext,
    check_status_lattice,
    score_maamar_citations,
)
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import strip_diacritics, strip_raw_chunk_suffix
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


def heal_occasion_year_label(doc: dict[str, Any]) -> bool:
    """Repair OCR-corrupted Hebrew year tokens inside `occasion.label_he` (e.g. `שנת תשרע"ו` -> `שנת תרע"ו`) from canonical `year_he`."""
    import re as _re_occ
    from smlib.hebrew_norm import norm_quotes as _nq_occ

    yr_obj = doc.get("year")
    yr_he = str(doc.get("year_he") or (yr_obj.get("hebrew") if isinstance(yr_obj, dict) else "") or "").strip()
    occ = doc.get("occasion")
    if not yr_he or not isinstance(occ, dict):
        return False
    lbl = str(occ.get("label_he") or "")
    if not lbl:
        return False
    yr_nq = _nq_occ(yr_he)
    if yr_nq.startswith("תר") and len(yr_nq) >= 4:
        bad_tash = "תש" + yr_nq[1:]  # e.g. תרע"ו -> תשרע"ו
        for cand_bad in (bad_tash, bad_tash.replace('"', "״")):
            if cand_bad in lbl:
                quote_ch = "״" if "״" in cand_bad else ('"' if '"' in cand_bad else "")
                rep_yr = yr_nq.replace('"', quote_ch) if quote_ch else yr_he
                occ["label_he"] = _re_occ.sub(_re_occ.escape(cand_bad), rep_yr, lbl)
                return True
    return False


def strip_printer_colophon_segments(doc: dict[str, Any], *, learning_path: Path | None = None) -> bool:
    """Strip trailing Piotrkow printer-imprint colophon lines accidentally segmented as `chasima`."""
    from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk as _load_col_rx

    segs = doc.get("segments")
    if not isinstance(segs, list) or len(segs) < 2:
        return False
    last_seg = segs[-1]
    if not isinstance(last_seg, Mapping):
        return False
    raw_last = strip_diacritics(str(last_seg.get("source_raw") or "")).strip()
    col_rx = _load_col_rx("printer_colophon_cues_he", learning_path=learning_path)
    if len(raw_last) > 160 or not col_rx.search(raw_last):
        return False
    last_si = int(last_seg.get("seg_index") or 0)
    has_links = any(
        int(item.get("seg_index") or 0) == last_si
        for coll in ("citations", "parallels", "self_refs")
        for item in (doc.get(coll) or ())
        if isinstance(item, Mapping)
    )
    if has_links:
        return False
    segs.pop()
    for mk in (doc.get("mavo") or {}).get("kushyos") or ():
        if isinstance(mk, dict) and isinstance(mk.get("resolved_in_segs"), list):
            mk["resolved_in_segs"] = [s for s in mk["resolved_in_segs"] if int(s) != last_si]
    return True


def complete_short_canonical_excerpts(doc: dict[str, Any], sqlite_cur: sqlite3.Cursor) -> int:
    """Replace truncated `canonical_excerpt_he` strings when the full verified Sefaria segment is <= 560 chars."""
    import re as _re_sh

    repaired = 0
    reg = ccb.get_works_registry()
    for cit in doc.get("citations") or ():
        if not isinstance(cit, dict) or not bool(cit.get("source_text_available", True)):
            continue
        sr = str(cit.get("sefaria_ref") or "").strip()
        ex = str(cit.get("canonical_excerpt_he") or "")
        if sr and not reg.is_external_ref(sr) and 0 < len(ex) < 420:
            row = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref=?", (sr,)).fetchone()
            if row and row[0]:
                full_s = _re_sh.sub(r"<[^>]+>", "", str(row[0])).replace("&nbsp;", " ").strip()
                if len(ex) + 18 < len(full_s) <= 560:
                    cit["canonical_excerpt_he"] = full_s
                    cit.pop("quote_spans", None)
                    repaired += 1
    return repaired


def heal_parallel_one_line_notes(doc: dict[str, Any]) -> int:
    """Heal mid-sentence truncated `one_line_note_he` summaries on parallels from `footnote_he`."""
    healed = 0
    for par in doc.get("parallels") or ():
        if not isinstance(par, dict):
            continue
        old_oln = str(par.get("one_line_note_he") or "")
        fn_full = str(par.get("footnote_he") or "").strip()
        if old_oln and fn_full:
            oln_r = old_oln.rstrip()
            if (
                (old_oln != oln_r or (len(oln_r) >= 110 and not oln_r.endswith((".", "!", "?", "]"))))
                and fn_full.startswith(oln_r)
                and len(fn_full) > len(oln_r)
            ):
                first_sent = fn_full.split(". ", 1)[0].strip()
                if len(first_sent) > 155:
                    for cl_sep in (", ורק ", ", ואילו ", ", ועל ", "; "):
                        if cl_sep in first_sent and first_sent.index(cl_sep) >= 45:
                            first_sent = first_sent[: first_sent.index(cl_sep)].strip()
                            break
                if first_sent and not first_sent.endswith((".", "!", "?", "]")):
                    first_sent = f"{first_sent}."
                if len(first_sent) >= 12 and first_sent != old_oln:
                    par["one_line_note_he"] = first_sent
                    healed += 1
    return healed


def _fetch_full_parallel_text_sf(sqlite_cur: sqlite3.Cursor, par: Mapping[str, Any]) -> tuple[str, str, str]:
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


def refresh_shard_parallels_hygiene(
    doc: dict[str, Any],
    sqlite_cur: sqlite3.Cursor,
    *,
    audits_by_id: MutableMapping[str, dict[str, Any]],
    stats: MutableMapping[str, int] | None = None,
    feedback_events: list[tuple[str, str, str, str]] | None = None,
) -> bool:
    """SSOT parallel hygiene pass: self-parallel pruning, WorksRegistry author_he sync, oral_ur_source verification, Otzaria display_ref_he resolution, chiddush excerpt recentering, DH repair, & one-line note healing."""
    from collections import Counter as _Counter_ph
    import parallel_retriever as pr
    from smlib.citation_matcher import is_quote_only_parallel
    from smlib.hebrew_norm import center_chiddush_excerpt, check_excerpt_footnote_entailment
    from smlib.hebrew_text import RAW_CHUNK_MARKER_RE, strip_raw_chunk_suffix
    from smlib.print_parity_apparatus import CURATED_BEIT_MIDRASH_PARALLELS, classify_parallel_three_axes
    from smlib.works_registry import get_works_registry

    pars = list(doc.get("parallels") or [])
    if not pars:
        return False
    changed = False
    mid_self = str(doc.get("maamar_id") or "").strip()
    reg_ph = get_works_registry()
    curated_seeds_by_ref = {sd.sefaria_ref: sd for sd in CURATED_BEIT_MIDRASH_PARALLELS}

    # 0. Prune self-parallels (`target_maamar_id == maamar_id`) and record `parallel_reject` feedback
    kept_pars: list[dict[str, Any]] = []
    for p_chk in pars:
        if not isinstance(p_chk, dict):
            continue
        t_mid_chk = str(p_chk.get("target_maamar_id") or "").strip()
        sref_chk = str(p_chk.get("sefaria_ref") or "").strip()
        if mid_self and (t_mid_chk == mid_self or sref_chk.startswith(f"Shem MiShmuel, {mid_self}:")):
            changed = True
            if stats is not None:
                stats["self_parallels_pruned"] = stats.get("self_parallels_pruned", 0) + 1
            aid_sp = str((p_chk.get("verification") or {}).get("audit_id") or "")
            if aid_sp:
                audits_by_id.pop(aid_sp, None)
            if feedback_events is not None:
                feedback_events.append(
                    ("parallel_reject", mid_self, f"{int(p_chk.get('seg_index') or 0)}||{sref_chk}", "")
                )
            continue
        kept_pars.append(p_chk)
    if len(kept_pars) != len(pars):
        doc["parallels"] = kept_pars
        pars = kept_pars
    if not pars:
        return changed
    segs_by_idx = {
        int(s["seg_index"]): str(s.get("source_raw") or "")
        for s in (doc.get("segments") or ())
        if isinstance(s, Mapping) and s.get("seg_index") is not None
    }
    cited_excerpts = [
        str(c.get("canonical_excerpt_he") or "")
        for c in (doc.get("citations") or ())
        if isinstance(c, Mapping) and c.get("canonical_excerpt_he")
    ]
    used_dhs: set[str] = set()
    dh_counts = _Counter_ph(str(p.get("dibur_hamatchil_he") or "").strip() for p in pars if isinstance(p, Mapping))

    for par in pars:
        if not isinstance(par, dict):
            continue
        sref = str(par.get("sefaria_ref") or "").strip()
        old_disp = str(par.get("display_ref_he") or "").strip()
        old_ex = str(par.get("target_excerpt_he") or "")

        # Sync canonical WorksRegistry `author_he` on non-SM parallels & repair Maharsha-vs-Maharal prose drift
        if sref and not sref.startswith("Shem MiShmuel"):
            is_ext_w = reg_ph.is_external_ref(sref) or str(par.get("source_provider") or "") not in ("", "sefaria")
            w_ent_p = reg_ph.lookup_any("external_segments" if is_ext_w else "segments", sref)
            tw_obj = par.get("target_work")
            if sref.startswith("Chidushei Agadot on "):
                for _pfield in ("footnote_he", "guiding_question_he", "one_line_note_he"):
                    _pval = par.get(_pfield)
                    if isinstance(_pval, str) and ('מהר"ל' in _pval or "מהר״ל" in _pval):
                        _pnew = (
                            _pval.replace('המהר"ל מפראג', 'המהרש"א')
                            .replace("המהר״ל מפראג", "המהרש״א")
                            .replace('מהר"ל מפראג', 'מהרש"א')
                            .replace("מהר״ל מפראג", "מהרש״א")
                            .replace('המהר"ל', 'המהרש"א')
                            .replace("המהר״ל", "המהרש״א")
                            .replace('מהר"ל', 'מהרש"א')
                            .replace("מהר״ל", "מהרש״א")
                        )
                        if _pnew != _pval:
                            par[_pfield] = _pnew
                            changed = True
                            if stats is not None:
                                stats["parallel_author_prose_repaired"] = (
                                    stats.get("parallel_author_prose_repaired", 0) + 1
                                )
            if w_ent_p is not None and w_ent_p.author_he and isinstance(tw_obj, dict):
                cur_tw_auth = str(tw_obj.get("author_he") or "").strip()
                if (
                    cur_tw_auth
                    and "בשם" not in cur_tw_auth
                    and "מסורת" not in cur_tw_auth
                    and w_ent_p.author_he not in cur_tw_auth
                    and cur_tw_auth not in w_ent_p.author_he
                ):
                    tw_obj["author_he"] = w_ent_p.author_he
                    if "author_he" in par:
                        par["author_he"] = w_ent_p.author_he
                    changed = True
                    if stats is not None:
                        stats["parallel_authors_synced"] = stats.get("parallel_authors_synced", 0) + 1

        # Sync curated seed verbatim `target_excerpt_he` when `par-pp-*` matches a curated seed
        if str(par.get("parallel_id") or "").startswith("par-pp-") and sref in curated_seeds_by_ref:
            seed_ex = curated_seeds_by_ref[sref].target_excerpt_he
            if seed_ex and old_ex != seed_ex:
                par["target_excerpt_he"] = seed_ex
                old_ex = seed_ex
                changed = True

        # Re-verify `oral_ur_source` rhetorical_stance against updated target-excerpt oral cue rule
        if par.get("rhetorical_stance") == "oral_ur_source":
            _sc_ax, st_ax, _str_ax = classify_parallel_three_axes(par, doc)
            if st_ax != "oral_ur_source":
                par["rhetorical_stance"] = st_ax
                changed = True
                if stats is not None:
                    stats["parallel_stances_repaired"] = stats.get("parallel_stances_repaired", 0) + 1

        # Grammatical gender agreement cleanup (`המדרש כורכת` -> `המדרש כורך`)
        for note_fld in ("footnote_he", "one_line_note_he"):
            nv = str(par.get(note_fld) or "")
            if "המדרש כורכת" in nv:
                par[note_fld] = nv.replace("המדרש כורכת", "המדרש כורך")
                changed = True
        is_otz = sref.startswith("Otzaria:") or str(par.get("source_provider") or "") == "otzaria"
        needs_cutoff_fix = bool(old_ex and (old_ex.startswith("...") or old_ex.endswith("...") or len(old_ex) >= 500))
        full_txt = ""
        work_he = ""
        he_ref = ""
        if is_otz or needs_cutoff_fix or RAW_CHUNK_MARKER_RE.search(old_disp):
            full_txt, work_he, he_ref = _fetch_full_parallel_text_sf(sqlite_cur, par)

        if is_otz and (full_txt or RAW_CHUNK_MARKER_RE.search(old_disp) or not old_disp or old_disp == work_he):
            t_work = work_he or str((par.get("target_work") or {}).get("sefer_he") or "")
            new_disp = pr.resolve_otzaria_display_ref_he(sref, t_work, he_ref or old_disp, full_txt)
            if new_disp and new_disp != old_disp:
                par["display_ref_he"] = new_disp
                changed = True
                if stats is not None:
                    stats["otzaria_disp_updated"] = stats.get("otzaria_disp_updated", 0) + 1
        elif RAW_CHUNK_MARKER_RE.search(old_disp):
            cleaned_d = strip_raw_chunk_suffix(old_disp)
            if cleaned_d and cleaned_d != old_disp:
                par["display_ref_he"] = cleaned_d
                changed = True
                if stats is not None:
                    stats["otzaria_disp_updated"] = stats.get("otzaria_disp_updated", 0) + 1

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
                seg_cits_ex = [
                    str(c.get("canonical_excerpt_he") or "")
                    for c in (doc.get("citations") or ())
                    if isinstance(c, Mapping) and int(c.get("seg_index") or 0) == si and c.get("canonical_excerpt_he")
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
                    if stats is not None:
                        stats["parallel_excerpts_recentered"] = stats.get("parallel_excerpts_recentered", 0) + 1

        si_dh = int(par.get("seg_index") or 1)
        seg_raw_dh = segs_by_idx.get(si_dh, "")
        old_dh = str(par.get("dibur_hamatchil_he") or "").strip()
        if seg_raw_dh and (not old_dh or dh_counts.get(old_dh, 0) >= 3 or old_dh in used_dhs):
            new_dh = pr.derive_segment_anchored_dh(seg_raw_dh, old_dh, used_dhs)
            if new_dh and new_dh != old_dh:
                par["dibur_hamatchil_he"] = new_dh
                changed = True
                if stats is not None:
                    stats["parallel_dh_repaired"] = stats.get("parallel_dh_repaired", 0) + 1
        elif old_dh:
            used_dhs.add(old_dh)

    n_oln = heal_parallel_one_line_notes(doc)
    if n_oln:
        changed = True
        if stats is not None:
            stats["parallel_one_line_notes_healed"] = stats.get("parallel_one_line_notes_healed", 0) + n_oln
    return changed


def sanitize_shard_angle_labels(
    doc: dict[str, Any],
    *,
    learning_path: Path | None = None,
    preloaded_ubiquitous_stems: frozenset[str] | None = None,
) -> int:
    """Heal Divine-Name truncations and drop ungrounded or mid-clause truncated `angle_label_he` strings."""
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
    from smlib.citation_graph import (
        clean_complete_angle_phrase,
        heal_truncated_divine_name_angle,
        is_angle_label_grounded_in_maamar,
        is_clean_angle_label_he,
    )

    mavo_hdr = f"{(doc.get('title') or {}).get('header_he') or ''} {(doc.get('mavo') or {}).get('summary_he') or ''}"
    maamar_text = " ".join(
        [
            mavo_hdr,
            *(
                f"{s.get('source_raw') or ''} {s.get('step_he') or ''}"
                for s in (doc.get("segments") or ())
                if isinstance(s, dict)
            ),
        ]
    )
    segs_by_idx = {
        int(s.get("seg_index") or 0): str(s.get("source_raw") or "")
        for s in (doc.get("segments") or ())
        if isinstance(s, dict)
    }
    seg_ctx_by_idx = {
        int(s.get("seg_index") or 0): f"{mavo_hdr} {s.get('source_raw') or ''} {s.get('step_he') or ''}"
        for s in (doc.get("segments") or ())
        if isinstance(s, dict)
    }
    group_ctx_by_key: dict[str, list[str]] = {}
    for c_grp in doc.get("citations") or ():
        if not isinstance(c_grp, Mapping):
            continue
        g_key = str(c_grp.get("angle_id") or c_grp.get("angle_label_he") or "").strip()
        if g_key:
            group_ctx_by_key.setdefault(g_key, []).append(
                f"{seg_ctx_by_idx.get(int(c_grp.get('seg_index') or 0), '')} "
                f"{c_grp.get('canonical_excerpt_he') or ''} {c_grp.get('display_ref_he') or ''}"
            )
    ubiq_stems = (
        preloaded_ubiquitous_stems
        if preloaded_ubiquitous_stems is not None
        else load_effective_pattern_set_from_disk("ubiquitous_angle_stems_he", learning_path=learning_path)
    )
    cleaned_n = 0
    for cit in doc.get("citations") or ():
        if not isinstance(cit, dict) or not cit.get("angle_label_he"):
            continue
        old_lbl = str(cit.get("angle_label_he") or "").strip()
        if not old_lbl:
            continue
        seg_txt = segs_by_idx.get(int(cit.get("seg_index") or 0), "")
        healed_lbl = heal_truncated_divine_name_angle(old_lbl, seg_txt or maamar_text)
        cleaned_lbl = clean_complete_angle_phrase(healed_lbl, max_chars=92, learning_path=learning_path)
        has_exps = bool(cit.get("expounding_sources"))
        g_key_c = str(cit.get("angle_id") or old_lbl).strip()
        cit_ctx = " ".join(group_ctx_by_key.get(g_key_c, [seg_ctx_by_idx.get(int(cit.get("seg_index") or 0), "")]))
        is_grounded = bool(
            cleaned_lbl
            and is_angle_label_grounded_in_maamar(
                cleaned_lbl,
                maamar_text,
                citation_context_he=cit_ctx,
                learning_path=learning_path,
                preloaded_ubiquitous_stems=ubiq_stems,
            )
        )
        is_clean = bool(cleaned_lbl and is_clean_angle_label_he(cleaned_lbl, learning_path=learning_path))
        if old_lbl.startswith("כיוון:") or not cleaned_lbl or not is_clean or not is_grounded:
            if has_exps and cleaned_lbl and is_clean and is_grounded:
                cit["angle_label_he"] = cleaned_lbl
            else:
                cit.pop("angle_label_he", None)
                if not has_exps:
                    cit.pop("angle_id", None)
            cleaned_n += 1
        elif cleaned_lbl != old_lbl:
            cit["angle_label_he"] = cleaned_lbl
            cleaned_n += 1
    return cleaned_n


_STALE_CIT_MID_RE = re.compile(
    r"^cit-(?P<kind>(?:cue-|mem-|iv-|vc-|vag-|ob-|sham-)?)?(?P<mid>[a-z0-9-]+-\d{4}-\d{2})-(?P<tail>.+)$"
)
_LEAD_ORPHAN_LOCATOR_RE = re.compile(r"^([א-ט]['׳]\s+)")
_PRE_LOCATOR_CUE_RE = re.compile(r"(?:סי['׳]|סימן|פרק|פ['׳]|אות)\s+$")
_TRAIL_TANACH_COMM_RE = re.compile(r'(\s+(?:ו?ש?פירש"י|ו?ש?פרש"י|ו?ש?פורש"י|ובתרגום|ותרגם|ופירש))$')


def _remap_strings_in_tree(node: object, str_map: Mapping[str, str]) -> object:
    if isinstance(node, str):
        return str_map.get(node, node)
    if isinstance(node, list):
        for i_n, item_n in enumerate(node):
            node[i_n] = _remap_strings_in_tree(item_n, str_map)
        return node
    if isinstance(node, dict):
        for k_n, val_n in list(node.items()):
            node[k_n] = _remap_strings_in_tree(val_n, str_map)
        return node
    return node


def normalize_shard_citation_ids_and_anchor_edges(
    doc: dict[str, object],
    audits_by_id: MutableMapping[str, dict[str, object]],
    *,
    orig_audits_by_id: Mapping[str, Mapping[str, object]] | None = None,
    consumed_old_aids: set[str] | None = None,
    emitted_new_audits: MutableMapping[str, dict[str, object]] | None = None,
) -> bool:
    """Normalize stale cross-maamar citation_id prefixes and trim orphaned locator/commentator edge tokens."""
    from smlib.hebrew_norm import norm_quotes, norm_search_text
    from smlib.hebrew_text import strip_diacritics

    mid_cur = str(doc.get("maamar_id") or "").strip()
    cits_raw = doc.get("citations")
    if not mid_cur or not isinstance(cits_raw, list) or not cits_raw:
        return False

    segs_raw = doc.get("segments")
    segs_map = {
        int(s.get("seg_index") or 0): str(s.get("source_raw") or "")
        for s in (segs_raw if isinstance(segs_raw, list) else ())
        if isinstance(s, Mapping)
    }
    used_cids = {str(c.get("citation_id") or "") for c in cits_raw if isinstance(c, Mapping)}
    str_remap: dict[str, str] = {}
    changed = False

    for cit in cits_raw:
        if not isinstance(cit, dict):
            continue
        cid = str(cit.get("citation_id") or "").strip()
        m_cid = _STALE_CIT_MID_RE.match(cid)
        if m_cid is not None and m_cid.group("mid") != mid_cur:
            kind_p = m_cid.group("kind") or ""
            tail_p = m_cid.group("tail")
            base_new = f"cit-{kind_p}{mid_cur}-{tail_p}"
            cand_new = base_new
            seq_s = 2
            while (
                cand_new in used_cids
                or (emitted_new_audits is not None and f"aud-{cand_new}" in emitted_new_audits)
                or (
                    emitted_new_audits is None
                    and f"aud-{cand_new}" in audits_by_id
                    and str(audits_by_id[f"aud-{cand_new}"].get("maamar_id") or "") not in ("", mid_cur)
                )
            ):
                cand_new = f"{base_new}-{seq_s}"
                seq_s += 1
            used_cids.discard(cid)
            used_cids.add(cand_new)
            str_remap[cid] = cand_new
            old_aid = str((cit.get("verification") or {}).get("audit_id") or f"aud-{cid}")
            new_aid = f"aud-{cand_new}"
            str_remap[old_aid] = new_aid
            str_remap[f"unres-{cid}"] = f"unres-{cand_new}"
            src_audits = orig_audits_by_id if orig_audits_by_id is not None else audits_by_id
            if old_aid in src_audits:
                rec_old = dict(src_audits[old_aid])
                rec_old["audit_id"] = new_aid
                if "maamar_id" in rec_old:
                    rec_old["maamar_id"] = mid_cur
                for id_fld in ("citation_id", "target_id", "item_id", "target_object_id"):
                    if rec_old.get(id_fld) == cid:
                        rec_old[id_fld] = cand_new
                if orig_audits_by_id is not None and consumed_old_aids is not None and emitted_new_audits is not None:
                    consumed_old_aids.add(old_aid)
                    emitted_new_audits[new_aid] = rec_old
                else:
                    audits_by_id.pop(old_aid, None)
                    audits_by_id[new_aid] = rec_old
            changed = True

        sa = cit.get("source_anchor")
        if not isinstance(sa, dict):
            continue
        si = int(cit.get("seg_index") or 0)
        seg_raw = segs_map.get(si, "")
        cs = int(sa.get("char_start") or 0)
        ce = int(sa.get("char_end") or 0)
        if not seg_raw or not (0 <= cs < ce <= len(seg_raw)):
            continue
        exact_now = seg_raw[cs:ce]

        # (a) Trim leading orphaned siman/perek numeral (`סי' [ד' ומה בין...]`)
        m_lead_loc = _LEAD_ORPHAN_LOCATOR_RE.match(norm_quotes(strip_diacritics(exact_now)))
        if m_lead_loc is not None:
            pre_loc = norm_quotes(strip_diacritics(seg_raw[max(0, cs - 14) : cs]))
            if _PRE_LOCATOR_CUE_RE.search(pre_loc):
                # Advance cs past first whitespace-delimited token
                m_first_ws = re.match(r"^\S+\s+", exact_now)
                if m_first_ws is not None and cs + m_first_ws.end() < ce:
                    cs += m_first_ws.end()
                    exact_now = seg_raw[cs:ce]
                    sa["char_start"] = cs
                    sa["exact_text"] = exact_now
                    cit.pop("quote_spans", None)
                    changed = True

        # (b) Trim trailing commentary-introducer token on Tanach verse anchors (`... שפרש"י`, `... ובתרגום`)
        if cit.get("category") == "tanach":
            m_tr_comm = _TRAIL_TANACH_COMM_RE.search(norm_quotes(strip_diacritics(exact_now)))
            if m_tr_comm is not None:
                tr_word = norm_search_text(m_tr_comm.group(1))
                ex_words = set(norm_search_text(str(cit.get("canonical_excerpt_he") or "")).split())
                if tr_word and tr_word not in ex_words:
                    m_last_tok = re.search(r"\s+\S+$", exact_now)
                    if m_last_tok is not None and cs < cs + m_last_tok.start():
                        ce = cs + m_last_tok.start()
                        while ce > cs and seg_raw[ce - 1] in " ,.;:":
                            ce -= 1
                        sa["char_end"] = ce
                        sa["exact_text"] = seg_raw[cs:ce]
                        cit.pop("quote_spans", None)
                        changed = True

    if str_remap:
        _remap_strings_in_tree(doc, str_remap)
    return changed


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
    refresh_rashei_tevos: bool = False,
    apply_nikud_overlay: bool = False,
    nikud_ctx_overrides: dict[str, str] | None = None,
    nikud_shingle_index: dict[tuple[str, ...], list[tuple[str, list[str]]]] | None = None,
    feedback_events: list[tuple[str, str, str, str]] | None = None,
) -> FinalizeShardResult:
    """Run deterministic chain/editorial/highlight/score/apparatus/CRF/license finalization idempotently."""
    import citation_zone_matcher as _czm_sf
    import detect_typos as dt
    import rashei_tevos_resolver as rtr
    import temporal_selfref_resolver as tsr
    from smlib.editorial_sync import verify_segment_editorial_parity
    from smlib.print_parity_apparatus import apply_cross_granularity_subsumption

    mid_sf = str(doc.get("maamar_id") or "")
    ch_ov_nk = False
    if apply_nikud_overlay:
        import repair_nikud_and_homographs as rnh

        eff_shingle = (
            nikud_shingle_index if nikud_shingle_index is not None else rnh.build_tanach_shingle_index(sqlite_cur)
        )
        if rnh.apply_post_merge_overlay_to_doc(
            doc,
            sqlite_cur,
            nikud_ctx_overrides or {},
            shingle_index=eff_shingle,
        ):
            ch_ov_nk = True

    ch_colophon = strip_printer_colophon_segments(doc)
    ch_cid_hyg = normalize_shard_citation_ids_and_anchor_edges(doc, audits_by_id)
    n_short_ex_pre = 0
    pre_refs_by_cid = {
        str(c.get("citation_id") or ""): (
            str(c.get("sefaria_ref") or ""),
            str((c.get("source_anchor") or {}).get("exact_text") or ""),
        )
        for c in (doc.get("citations") or ())
        if isinstance(c, Mapping)
    }

    ch_chain = ch_cid_hyg or ccb.process_shard_chains_and_diyuk(
        doc,
        sqlite_cur=sqlite_cur,
        audits_by_id=audits_by_id,
        lic_resolver=lic_resolver,
        close_spans=close_spans,
        learning_path=learning_path,
    )
    if feedback_events is not None and ch_chain:
        for c_now_sf in doc.get("citations") or ():
            if not isinstance(c_now_sf, Mapping):
                continue
            cid_sf = str(c_now_sf.get("citation_id") or "")
            old_r_sf, anc_sf = pre_refs_by_cid.get(cid_sf, ("", ""))
            new_r_sf = str(c_now_sf.get("sefaria_ref") or "")
            new_ex_sf = str(c_now_sf.get("canonical_excerpt_he") or "")
            if old_r_sf and new_r_sf and old_r_sf != new_r_sf and not new_r_sf.startswith("External:"):
                if old_r_sf.startswith("External:"):
                    feedback_events.append(
                        (
                            "external_resolution",
                            mid_sf,
                            f"{old_r_sf.removeprefix('External:')}=>{new_r_sf}||{c_now_sf.get('category') or 'rishonim'}",
                            anc_sf,
                        )
                    )
                elif (
                    _czm_sf.asymmetric_word_overlap(anc_sf, new_ex_sf) >= 0.72
                    or str(c_now_sf.get("citation_mode") or "") == "paraphrase"
                ):
                    feedback_events.append(("witness_upgrade", mid_sf, f"{old_r_sf}=>{new_r_sf}", anc_sf))

    # 2. Ensure `rashei_tevos` is populated before `(דפוס: ...)` -> `typos[]` bridge runs on new shard imports
    rt_ov_sf: dict[str, str] | None = None
    ch_rt_sf = False
    for seg_sf in doc.get("segments") or ():
        if (
            isinstance(seg_sf, dict)
            and (refresh_rashei_tevos or not seg_sf.get("rashei_tevos"))
            and str(seg_sf.get("source_raw") or "").strip()
        ):
            if rt_ov_sf is None:
                rt_ov_sf = rtr.load_contextual_overrides()
            new_rts_sf = rtr.extract_rashei_tevos(
                str(seg_sf.get("source_raw") or ""),
                maamar_id=mid_sf,
                seg_index=int(seg_sf.get("seg_index") or 0),
                contextual_overrides=rt_ov_sf,
                learning_path=learning_path,
            )
            if new_rts_sf != (seg_sf.get("rashei_tevos") or []):
                seg_sf["rashei_tevos"] = new_rts_sf
                ch_rt_sf = True

    # 3. Canonical typo order: add known geresh OCR swaps -> prune false positives -> suppress RT overlaps
    n_geresh_tp = dt.apply_known_geresh_ocr_typos_to_shard(doc, learning_path=learning_path)
    n_pruned_tp = dt.prune_false_positive_typos_in_shard(doc, learning_path=learning_path)
    n_rt_suppressed = rtr.suppress_rt_overlapping_non_acronym_typos(doc)
    ch_occ = heal_occasion_year_label(doc)
    n_short_ex_post = complete_short_canonical_excerpts(doc, sqlite_cur)
    ch_par_hyg = refresh_shard_parallels_hygiene(
        doc,
        sqlite_cur,
        audits_by_id=audits_by_id,
        feedback_events=feedback_events,
    )
    old_pars_sf: list[dict[str, object]] = [p for p in (doc.get("parallels") or ()) if isinstance(p, dict)]
    if old_pars_sf:
        sub_pars_sf = apply_cross_granularity_subsumption(
            old_pars_sf,
            doc.get("citations") or [],
            doc.get("self_refs") or [],
        )
        if sub_pars_sf != old_pars_sf:
            if feedback_events is not None:
                kept_pids_sf = {str(p.get("parallel_id") or "") for p in sub_pars_sf if isinstance(p, Mapping)}
                for p_old_sf in old_pars_sf:
                    if isinstance(p_old_sf, Mapping) and str(p_old_sf.get("parallel_id") or "") not in kept_pids_sf:
                        p_sref_sf = str(p_old_sf.get("sefaria_ref") or "").strip()
                        if p_sref_sf:
                            feedback_events.append(
                                (
                                    "parallel_reject",
                                    mid_sf,
                                    f"{int(str(p_old_sf.get('seg_index') or 0))}||{p_sref_sf}",
                                    str(p_old_sf.get("sm_anchor_he") or ""),
                                )
                            )
            doc["parallels"] = sub_pars_sf
            ch_par_hyg = True
    n_ang_san = sanitize_shard_angle_labels(doc, learning_path=learning_path)
    ch_sr_san = (
        tsr.sanitize_shard_self_refs(doc, learning_path=learning_path, feedback_events=feedback_events)
        or ch_occ
        or ch_rt_sf
        or ch_ov_nk
        or ch_par_hyg
        or ch_colophon
        or bool(n_short_ex_pre or n_short_ex_post or n_ang_san)
    )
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
    if has_cits and ccb.sanitize_paraphrase_girsa_status(doc):
        ch_down = True
    if did_score or ch_down:
        if ccb.close_shard_citation_spans(doc):
            ch_chain = True
        if sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
            ch_ed = True
        ch.annotate_shard_citations(doc, learning_path=learning_path)
    if has_cits and ccb.sync_shard_citation_invariants(doc, audits_by_id):
        ch_down = True
        if ccb.close_shard_citation_spans(doc):
            ch_chain = True
        if sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
            ch_ed = True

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
        # Re-highlight BEFORE rescoring so `quote_spans` on newly split/added citations are present during scoring
        ch.annotate_shard_citations(doc, learning_path=learning_path)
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

    # Final segment editorial parity guard (zero stale/orphaned curly quotes or sub-segment split parity issues)
    cits_by_seg_sf: dict[int, list[dict[str, Any]]] = {}
    for c_ed_sf in doc.get("citations") or ():
        if isinstance(c_ed_sf, dict):
            cits_by_seg_sf.setdefault(int(c_ed_sf.get("seg_index") or 0), []).append(c_ed_sf)
    srefs_by_seg_sf: dict[int, list[dict[str, Any]]] = {}
    for sr_ed_sf in doc.get("self_refs") or ():
        if isinstance(sr_ed_sf, dict):
            srefs_by_seg_sf.setdefault(int(sr_ed_sf.get("seg_index") or 0), []).append(sr_ed_sf)
    has_ed_parity_issue = any(
        bool(
            verify_segment_editorial_parity(
                seg_ed_sf,
                cits_by_seg_sf.get(int(seg_ed_sf.get("seg_index") or 0), []),
                srefs_by_seg_sf.get(int(seg_ed_sf.get("seg_index") or 0), []),
            )
        )
        for seg_ed_sf in (doc.get("segments") or ())
        if isinstance(seg_ed_sf, dict)
    )
    if has_ed_parity_issue and sync_shard_editorial(doc, create_if_missing=create_editorial_if_missing):
        ch_ed = True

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
    sixty_mids: dict[str, list[str]] = {}
    for doc_sx in shard_docs:
        mid_sx = str(doc_sx.get("maamar_id") or "")
        if not mid_sx:
            continue
        for seg_sx in doc_sx.get("segments") or ():
            if not isinstance(seg_sx, Mapping):
                continue
            raw_sx = str(seg_sx.get("source_raw") or "")
            for rt_sx in seg_sx.get("rashei_tevos") or ():
                if not isinstance(rt_sx, Mapping):
                    continue
                if str(rt_sx.get("expanded_he") or "").endswith("ששים") and norm_quotes(
                    str(rt_sx.get("abbr") or "")
                ).endswith("ס'"):
                    ce_sx = int(rt_sx.get("char_end") or 0)
                    nxt_sx = re.findall(r"\S+", raw_sx[ce_sx : min(len(raw_sx), ce_sx + 24)])
                    if nxt_sx:
                        nw_sx = norm_quotes(strip_diacritics(nxt_sx[0])).strip('.,;:?!()[]"')
                        if len(nw_sx) >= 3 and re.fullmatch(r"[א-ת]+", nw_sx):
                            sixty_mids.setdefault(nw_sx, []).append(mid_sx)
    for qw_sx, mids_sx in sorted(sixty_mids.items()):
        uniq_sx = list(dict.fromkeys(mids_sx))
        if len(uniq_sx) >= 2:
            for m_s in uniq_sx[:3]:
                record_pattern_feedback(
                    store,
                    pattern_id="rt_sixty_quantity_followers_he",
                    tokens=(qw_sx,),
                    action="add",
                    source_id=m_s,
                    run_id=f"{run_id}:rt_sixty",
                    example=f"ס' {qw_sx}",
                )
    return n_ubiq, n_hon


def mine_corpus_quote_worthiness_and_morph_feedback(
    shard_docs: Sequence[Mapping[str, Any]],
    store: Any,
    *,
    run_id: str,
    learning_path: Path | None = None,
) -> tuple[int, int]:
    """Closed-loop miner for `work_unattributed_precision`, non-citational entity stems, and morphological nikud repairs."""
    from collections import defaultdict as _dd_qw
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk, record_pattern_feedback
    from smlib.corpus_quote_memory import count_predicative_quote_memory_stems
    from smlib.hebrew_norm import core_hebrew_stem, norm_search_text, STOPWORDS_HE
    from smlib.hebrew_text import strip_diacritics
    from smlib.quote_worthiness import has_local_explicit_cue
    from smlib.works_registry import get_works_registry

    reg = get_works_registry()
    unattr_recorded = 0
    verified_2w_stems: set[str] = set()

    for doc in shard_docs:
        mid = str(doc.get("maamar_id") or "")
        if not mid:
            continue
        segs_raw = {
            int(s.get("seg_index") or 0): str(s.get("source_raw") or "")
            for s in (doc.get("segments") or ())
            if isinstance(s, Mapping)
        }
        for cit in doc.get("citations") or ():
            if not isinstance(cit, Mapping):
                continue
            sref = str(cit.get("sefaria_ref") or "").strip()
            cat = str(cit.get("category") or "")
            if not sref or sref.startswith("External:") or cat == "tanach":
                continue
            raw_anc = cit.get("source_anchor")
            anc: Mapping[str, Any] = raw_anc if isinstance(raw_anc, Mapping) else {}
            cs, ce = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
            exact = str(anc.get("exact_text") or "").strip()
            seg_raw = segs_raw.get(int(cit.get("seg_index") or 0), "")
            raw_ver = cit.get("verification")
            ver: Mapping[str, Any] = raw_ver if isinstance(raw_ver, Mapping) else {}
            raw_acc = ver.get("accuracy_scores")
            acc: Mapping[str, Any] = raw_acc if isinstance(raw_acc, Mapping) else {}
            mode = str(cit.get("citation_mode") or "")

            if mode == "direct_quote" and ver.get("status") == "verified_exact" and len(exact.split()) <= 3:
                for w_v in norm_search_text(strip_diacritics(exact)).split():
                    if len(w_v) >= 3 and w_v not in STOPWORDS_HE:
                        verified_2w_stems.add(core_hebrew_stem(w_v, fold_finals=True))

            if seg_raw and 0 <= cs < ce <= len(seg_raw) and not has_local_explicit_cue(cit, seg_raw):
                w_ent = reg.lookup_sefaria(sref)
                w_key = w_ent.work_id if w_ent is not None else sref.split(",", 1)[0].strip()
                flags = {str(f) for f in (acc.get("action_flags") or ())}
                triage = str(acc.get("triage_tier") or "")
                comp = float(acc.get("composite_score") or 0.0)
                if triage == "high" and comp >= 0.80 and not flags:
                    store.record_work_unattributed_outcome(
                        w_key,
                        accepted=True,
                        source_id=mid,
                        run_id=f"{run_id}:unattr",
                        example=exact[:80],
                    )
                    unattr_recorded += 1
                elif "VERSE_ONLY_CONTEXT_MISMATCH" in flags or (triage == "escalate" and comp < 0.65):
                    store.record_work_unattributed_outcome(
                        w_key,
                        accepted=False,
                        source_id=mid,
                        run_id=f"{run_id}:unattr",
                        example=exact[:80],
                    )
                    unattr_recorded += 1

    # Mine recurring non-predicative stems from hard_negative_canaries across >= 2 distinct maamarim
    existing_non_cit = load_effective_pattern_set_from_disk(
        "quote_memory_non_citational_stems_he",
        learning_path=learning_path,
    )
    cand_stem_mids: dict[str, set[str]] = _dd_qw(set)
    for can in store.get_hard_negative_canaries(limit=300):
        if len(can.anchor_text.split()) <= 3 and (
            can.defect_class == "entity_or_quantifier_only_allusion"
            or count_predicative_quote_memory_stems(can.anchor_text, learning_path=learning_path) <= 1
        ):
            for w_c in norm_search_text(strip_diacritics(can.anchor_text)).split():
                if len(w_c) >= 3 and w_c not in STOPWORDS_HE:
                    cs_c = core_hebrew_stem(w_c, fold_finals=True)
                    if len(cs_c) >= 3 and cs_c not in existing_non_cit and cs_c not in verified_2w_stems:
                        cand_stem_mids[cs_c].add(can.maamar_id or "canary")

    stems_promoted = 0
    for st_cand, mids_set in sorted(cand_stem_mids.items()):
        if len(mids_set) >= 2:
            for m_src in sorted(mids_set)[:4]:
                record_pattern_feedback(
                    store,
                    pattern_id="quote_memory_non_citational_stems_he",
                    tokens=(st_cand,),
                    action="add",
                    source_id=m_src,
                    run_id=f"{run_id}:non_cit_stems",
                    example=f"hard_neg_df={len(mids_set)}",
                )
            stems_promoted += 1
    return unattr_recorded, stems_promoted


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
        mine_authority_grounded_nikud_collocations,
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
    n_unattr, n_nc_stems = mine_corpus_quote_worthiness_and_morph_feedback(
        docs_list,
        store,
        run_id=f"{run_id}:qw_morph",
        learning_path=learning_path,
    )
    if not store.has_applied_run("nikud", "purge_v2_colloc_geresh_bgdkft"):
        store.reset_nikud_collocations_and_normalize_surfaces()
        store.mark_run_applied("nikud", "purge_v2_colloc_geresh_bgdkft")
    nk_col_stats = mine_authority_grounded_nikud_collocations(
        docs_list,
        store,
        run_id=f"{run_id}:nk_colloc",
    )
    comp = store.compact_store()
    return {
        "edge_particles": n_edge,
        "note88_patterns": n_pat,
        "nikud_consensus": n_nk,
        "nikud_collocations_promoted": int(nk_col_stats.get("collocation_rules_promoted", 0)),
        "rt_consensus": n_rt,
        "geresh_ocr_swaps": n_ger,
        "ubiquitous_angles": n_ang,
        "honorific_abbrs": n_hon,
        "work_unattributed_outcomes": n_unattr,
        "non_citational_stems_mined": n_nc_stems,
        "compacted_pruned": int(comp.get("pruned_entries", 0)),
    }


def persist_shard_feedback_events(
    store: AdaptiveLearningStore,
    feedback_events: Sequence[tuple[str, str, str, str]],
    *,
    run_id_prefix: str = "shard_finalizer",
) -> int:
    """SSOT 4-channel feedback persistence shared by `assemble_and_merge.py` and `refresh_corpus_audit_fixes.py`."""
    from smlib.adaptive_learning import make_parallel_pair_key
    from smlib.schemas import ExternalResolutionFeedback, HardNegativeCanaryRecord
    from smlib.works_registry import get_works_registry as _gwr_pfb

    rec_cnt = 0
    for kind_fb, mid_fb, payload_fb, ex_fb in feedback_events:
        if kind_fb == "witness_upgrade" and "=>" in payload_fb:
            o_r, n_r = payload_fb.split("=>", 1)
            store.record_witness_upgrade(
                o_r,
                n_r,
                anchor_text=ex_fb,
                source_id=mid_fb,
                run_id=f"{run_id_prefix}_primary_honesty_v1",
            )
            if ex_fb:
                store.record_paraphrase_redirect(
                    ex_fb,
                    n_r,
                    source_id=mid_fb,
                    run_id=f"{run_id_prefix}_primary_honesty_v1",
                )
            rec_cnt += 1
        elif kind_fb == "external_resolution" and "=>" in payload_fb:
            disp_fb, rhs_fb = payload_fb.split("=>", 1)
            sref_fb, _, cat_fb = rhs_fb.partition("||")
            if disp_fb and sref_fb:
                eff_disp_key = disp_fb if ccb._has_specific_locus_coord(disp_fb) else ""
                if not eff_disp_key and ex_fb:
                    sig_ext = store._normalize_phrase_sig(ex_fb)
                    if sig_ext and len(sig_ext.split()) >= 2:
                        eff_disp_key = f"{disp_fb} || {sig_ext}"
                if eff_disp_key:
                    store.record_external_resolution_feedback(
                        f"{run_id_prefix}_ext_res:{mid_fb}:{sref_fb}:{eff_disp_key[:40]}",
                        [
                            ExternalResolutionFeedback(
                                maamar_id=mid_fb,
                                display_ref_he=eff_disp_key,
                                sefaria_ref=sref_fb,
                                source_provider="sefaria",
                                category=cat_fb or "rishonim",
                                accepted=True,
                                anchor_text=ex_fb,
                            )
                        ],
                    )
                    rec_cnt += 1
                if ex_fb and len(ex_fb.split()) >= 2:
                    store.record_paraphrase_redirect(
                        ex_fb,
                        sref_fb,
                        source_id=mid_fb,
                        run_id=f"{run_id_prefix}_ext_redirect_v1",
                    )
        elif kind_fb == "non_citational_prune" and "||" in payload_fb:
            bad_ref_fb, reason_fb = payload_fb.split("||", 1)
            if ex_fb and reason_fb in (
                "entity_or_quantifier_only_allusion",
                "adaptive_non_citational_phrase",
            ):
                store.revoke_non_citational_phrase(
                    ex_fb,
                    source_id=mid_fb,
                    run_id=f"{run_id_prefix}_quote_worthiness_v1",
                    example=f"{bad_ref_fb} ({reason_fb})",
                )
                from smlib.adaptive_patterns import record_pattern_feedback as _rpf_sf
                from smlib.hebrew_norm import norm_search_text as _nst_fb

                _fb_words = _nst_fb(ex_fb).split()
                if len(_fb_words) == 1 and 2 <= len(_fb_words[0]) <= 3:
                    _rpf_sf(
                        store,
                        pattern_id="short_function_proclitic_bases_he",
                        tokens=(_fb_words[0],),
                        action="add",
                        source_id=mid_fb,
                        run_id=f"{run_id_prefix}_short_fn_v1",
                        example=ex_fb[:60],
                    )
            if bad_ref_fb:
                w_ent_fb = _gwr_pfb().lookup_sefaria(bad_ref_fb)
                w_key_fb = w_ent_fb.work_id if w_ent_fb is not None else bad_ref_fb.split(",", 1)[0].strip()
                store.record_work_unattributed_outcome(
                    w_key_fb,
                    accepted=False,
                    source_id=mid_fb,
                    run_id=f"{run_id_prefix}_quote_worthiness_v1",
                    example=ex_fb[:80],
                )
                if ex_fb:
                    store.record_hard_negative_canary(
                        HardNegativeCanaryRecord(
                            anchor_text=ex_fb[:120],
                            bad_sefaria_ref=bad_ref_fb,
                            maamar_id=mid_fb,
                            defect_class=reason_fb,
                            example_context_he=ex_fb[:120],
                        ),
                        run_id=f"{run_id_prefix}_quote_worthiness_v1",
                    )
            rec_cnt += 1
        elif kind_fb == "parallel_reject" and payload_fb:
            store.record_observation(
                "parallel",
                "rejected_pairs",
                make_parallel_pair_key(mid_fb, payload_fb),
                outcome="reject",
                source_id=mid_fb,
                run_id=f"{run_id_prefix}_parallel_subsumption_v1",
                example=ex_fb,
            )
            rec_cnt += 1
        elif kind_fb == "selfref_reject" and "||" in payload_fb:
            from smlib.adaptive_learning import make_selfref_pair_key

            parts_sr = payload_fb.split("||", 2)
            if len(parts_sr) == 3 and parts_sr[0].isdigit():
                si_sr, t_mid_sr, reason_sr = int(parts_sr[0]), parts_sr[1], parts_sr[2]
                store.record_observation(
                    "selfref",
                    "rejected_selfref_pairs",
                    make_selfref_pair_key(mid_fb, si_sr, t_mid_sr),
                    outcome="reject",
                    source_id=mid_fb,
                    run_id=f"{run_id_prefix}_selfref_hygiene_v1",
                    example=f"{ex_fb} ({reason_sr})",
                )
                if reason_sr == "torah_parsha_mention" and ex_fb:
                    store.record_observation(
                        "selfref",
                        "non_selfref_phrases",
                        ex_fb,
                        outcome="reject",
                        source_id=mid_fb,
                        run_id=f"{run_id_prefix}_selfref_hygiene_v1",
                        example=f"{mid_fb}:{si_sr} -> {t_mid_sr}",
                    )
                rec_cnt += 1
    return rec_cnt
