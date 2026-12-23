#!/usr/bin/env python3
"""Stratified Citation, Highlighted-Span & Parallel Review Packet Builder.

Prepares compact, pre-rendered, byte-capped Markdown packets (`<= 42,000` bytes
per file so `read_file` never paginates) for frontier-model scholarly review of
imported *Shem MiShmuel* shards.

Every packet pre-renders:
  - Editorial punctuation (`punct_edits`) and paragraph splits (`¶`) inline
    with exact citation (`⟦C1: ...⟧`) and self-ref (`⟦S1: ...⟧`) boundaries so
    reviewers never have to compute Unicode character offsets mentally.
  - Precomputed inside-excerpt highlight spans (`«...»` for `quote_spans` and
    `⟪...⟫` for `diyuk_span`) plus verbatim extracted substrings.
  - Full parallel cards/pills (`iyun` / `ayen_od`), expounders, citation chains,
    term glosses, and zero-LLM deterministic pre-check alerts.

Usage:
  uv run python scripts/prepare_citation_review_packets.py --audit-all
  uv run python scripts/prepare_citation_review_packets.py --seed 20261218 --per-section 3 --out-dir <dir>
  uv run python scripts/prepare_citation_review_packets.py --self-test
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import random
import re
import sys
from typing import Any, Literal

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.blind import gate
from smlib.citation_graph import is_clean_angle_label_he
from smlib.citation_matcher import is_quote_only_parallel
from smlib.chronology import TIER_LATE_ACHARONIM, classify_witness_chronology
from smlib.editorial_sync import verify_segment_editorial_parity
from smlib.hebrew_norm import matches_with_proclitics
from smlib.hebrew_text import RAW_CHUNK_MARKER_RE, strip_diacritics, trim_word_boundary
from smlib.io import atomic_write_json, atomic_write_text, read_json
from smlib.schemas import (
    AuditGateSummary,
    ReviewDeterministicIssue,
    ReviewPacketEntry,
    ReviewPacketManifest,
    ReviewShardSummary,
    resolve_run_scope,
)
from smlib.quote_worthiness import has_local_explicit_cue
from smlib.year_refs import has_hebrew_year, is_year_indexed_ref

DEFAULT_SHARDS_DIR = ROOT / "data" / "maamarim"
HARD_MAX_PACKET_BYTES = 44_000
DEFAULT_MAX_PACKET_BYTES = 40_000
DEFAULT_SEED = 20261218
DEFAULT_PER_SECTION = 3

_HE_LETTER_RE = re.compile(r"[\u05D0-\u05EA]")
_OTZARIA_CHUNK_RE = RAW_CHUNK_MARKER_RE
_PAREN_RE = re.compile(r"\([^()]*\)")
_ZOHAR_MULTI_SEC_RE = re.compile(r"^Zohar,\s+.+\s+\d+:(\d+)")
_YEAR_WORK_DISPLAY_RE = re.compile(r"(?:שפת אמת|שם משמואל)")
_ANAPHORA_OPEN_RE = re.compile(r"^(?:ביה|איהו|אמאי|וכד|האי|וביה|דביה|ליה|עליה|תמן|והכי|ועוד)\b")
_CHAPTER_INDEX_TAIL_RE = re.compile(
    r"(?:^|[\s,])(?:\d+(?::\d+)?|[א-ת]{1,3}[\"\u05F4\u05F3'][א-ת]?(?::[א-ת]{1,3}[\"\u05F4\u05F3'][א-ת]?)?|[א-ת]{1,3}:[א-ת]{1,3})$"
)
_NEGATION_BASE_STEMS = frozenset({"לא", "אין"})


def _is_he_letter(ch: str) -> bool:
    return bool(ch and _HE_LETTER_RE.match(ch))


def _is_mid_word_slice(raw: str, start: int, end: int) -> bool:
    if not raw or start < 0 or end > len(raw) or start >= end:
        return True
    left_mid = start > 0 and _is_he_letter(raw[start - 1]) and _is_he_letter(raw[start])
    right_mid = end < len(raw) and _is_he_letter(raw[end - 1]) and _is_he_letter(raw[end])
    return left_mid or right_mid


def _has_unbalanced_brackets(text: str) -> bool:
    for open_ch, close_ch in (("[", "]"), ("(", ")")):
        depth = 0
        for ch in text:
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth < 0:
                    return True
        if depth != 0:
            return True
    return False


def _non_paren_he_word_count(text: str) -> int:
    cleaned = _PAREN_RE.sub(" ", strip_diacritics(text or ""))
    return sum(1 for tok in cleaned.split() if _HE_LETTER_RE.search(tok))


def _work_prefix_he(display_ref_he: str) -> str:
    head = (display_ref_he or "").split(",", 1)[0].strip()
    return re.sub(r"\s+", " ", head)


def _spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _is_bad_year_work_display(sefaria_ref: str, display_ref_he: str) -> bool:
    sref = (sefaria_ref or "").strip()
    disp = (display_ref_he or "").strip()
    if "במאמר זה" in disp and not (_YEAR_WORK_DISPLAY_RE.search(disp) and _CHAPTER_INDEX_TAIL_RE.search(disp)):
        return False
    if is_year_indexed_ref(sref):
        return not has_hebrew_year(disp)
    if _YEAR_WORK_DISPLAY_RE.search(disp) and not has_hebrew_year(disp):
        return bool(_CHAPTER_INDEX_TAIL_RE.search(disp))
    return False


def audit_shard_deterministic(doc: dict[str, Any]) -> list[ReviewDeterministicIssue]:
    """Run all zero-LLM deterministic pre-checks on one maamar shard."""
    mid = str(doc.get("maamar_id") or "unknown")
    issues: list[ReviewDeterministicIssue] = []

    def add(
        seg_idx: int,
        target_id: str,
        severity: Literal["P0", "P1", "P2", "P3"],
        defect_class: str,
        message: str,
    ) -> None:
        issues.append(
            ReviewDeterministicIssue(
                maamar_id=mid,
                seg_index=max(0, int(seg_idx)),
                target_id=target_id,
                severity=severity,
                defect_class=defect_class,
                message=message,
            )
        )

    cits = list(doc.get("citations") or [])
    srefs = list(doc.get("self_refs") or [])
    pars = list(doc.get("parallels") or [])
    segs = list(doc.get("segments") or [])

    segs_by_idx: dict[int, dict[str, Any]] = {int(s.get("seg_index") or 0): s for s in segs}
    cits_by_seg: dict[int, list[dict[str, Any]]] = {}
    srefs_by_seg: dict[int, list[dict[str, Any]]] = {}
    resolved_works: set[str] = set()
    unavailable_works: set[str] = set()

    for sr in srefs:
        si = int(sr.get("seg_index") or 0)
        srefs_by_seg.setdefault(si, []).append(sr)
        tsref = str(sr.get("target_unit_ref") or sr.get("target_sefaria_ref") or sr.get("target_ref") or "")
        tdisp = str(sr.get("display_ref_he") or sr.get("target_display_he") or "")
        if tsref and _is_bad_year_work_display(tsref, tdisp):
            add(
                si,
                str(sr.get("self_ref_id") or ""),
                "P0",
                "chapter_index_year_work_ref",
                f"Self-ref uses chapter index instead of Hebrew year: {tdisp!r} ({tsref})",
            )

    for c in cits:
        si = int(c.get("seg_index") or 0)
        cid = str(c.get("citation_id") or "")
        cits_by_seg.setdefault(si, []).append(c)
        seg = segs_by_idx.get(si, {})
        raw = str(seg.get("source_raw") or "")
        sa = c.get("source_anchor") or {}
        cs = int(sa.get("char_start") or 0)
        ce = int(sa.get("char_end") or 0)
        exact = str(sa.get("exact_text") or "")
        sref = str(c.get("sefaria_ref") or "")
        disp = str(c.get("display_ref_he") or "")
        cat = str(c.get("category") or "")
        cmode = str(c.get("citation_mode") or "")
        avail = bool(c.get("source_text_available", True))
        ex = str(c.get("canonical_excerpt_he") or "")
        ver = c.get("verification") or {}
        vstatus = str(ver.get("status") or "")
        acc = ver.get("accuracy_scores") or {}
        flags = list(acc.get("action_flags") or [])

        if raw and _is_mid_word_slice(raw, cs, ce):
            add(si, cid, "P0", "mid_word_anchor_slice", f"Anchor slices mid-word: {exact!r} [{cs}:{ce}]")

        if _has_unbalanced_brackets(exact):
            add(si, cid, "P0", "unbalanced_bracket_span", f"Unbalanced bracket/paren in anchor: {exact!r}")

        for ea_i, ea in enumerate(c.get("extra_anchors") or []):
            ea_txt = str(ea.get("exact_text") or "")
            if _has_unbalanced_brackets(ea_txt):
                add(
                    si,
                    f"{cid}#extra{ea_i}",
                    "P0",
                    "unbalanced_bracket_span",
                    f"Unbalanced bracket/paren in extra_anchor: {ea_txt!r}",
                )

        if _OTZARIA_CHUNK_RE.search(disp):
            add(si, cid, "P0", "raw_otzaria_chunk_ref", f"Raw Otzaria chunk ID in display_ref_he: {disp!r}")

        for cw in c.get("collective_witnesses") or []:
            cw_disp = str(cw.get("display_ref_he") or "")
            if _OTZARIA_CHUNK_RE.search(cw_disp):
                add(
                    si, cid, "P0", "raw_otzaria_chunk_ref", f"Raw Otzaria chunk ID in collective_witnesses: {cw_disp!r}"
                )

        if _is_bad_year_work_display(sref, disp):
            add(
                si,
                cid,
                "P0",
                "chapter_index_year_work_ref",
                f"Year-indexed work rendered without Hebrew year: {disp!r} ({sref})",
            )

        _tier, era_yr = classify_witness_chronology(sref, cat)
        if (era_yr is not None and era_yr > 1926) or "POST_1926_ANACHRONISM" in flags:
            add(si, cid, "P0", "post_1926_anachronism", f"Post-1926 source: {sref} (era_year={era_yr})")

        if vstatus == "verified_girsa_variant" and cmode in ("paraphrase", "implicit_allusion"):
            add(
                si,
                cid,
                "P0",
                "paraphrase_verified_girsa",
                f"verified_girsa_variant set on {cmode} citation ({disp})",
            )

        albl = str(c.get("angle_label_he") or "").strip()
        if albl and not is_clean_angle_label_he(albl):
            add(si, cid, "P0", "garbled_angle_label", f"Garbled angle_label_he: {albl!r}")

        for via in c.get("cited_via") or []:
            v_sref = str(via.get("sefaria_ref") or "")
            v_cid = str(via.get("citation_id") or "")
            v_tier, _ = classify_witness_chronology(v_sref, "")
            if v_tier >= TIER_LATE_ACHARONIM:
                parent_cit = next((pc for pc in cits if str(pc.get("citation_id") or "") == v_cid), None)
                seg_raw_v = str((segs_by_idx.get(si) or {}).get("source_raw") or "")
                p_anc = (parent_cit or {}).get("source_anchor") or {}
                c_anc = c.get("source_anchor") or {}
                is_contained = (
                    parent_cit is not None
                    and int(p_anc.get("char_start") or 0) <= int(c_anc.get("char_start") or 0)
                    and int(c_anc.get("char_end") or 0) <= int(p_anc.get("char_end") or 0)
                )
                is_attributed = parent_cit is not None and has_local_explicit_cue(parent_cit, seg_raw_v)
                if not (is_contained and is_attributed):
                    add(
                        si,
                        cid,
                        "P1",
                        "tier5plus_cited_via",
                        f"Unattributed or non-contained Late Acharon in cited_via: {v_sref} (tier={v_tier})",
                    )

        if avail and ex and cmode in ("direct_quote", "composite_quote", "paraphrase"):
            wc = _non_paren_he_word_count(ex)
            qspans = c.get("quote_spans") or []
            dspan = (c.get("diyuk_check") or {}).get("diyuk_span")
            if wc >= 12 and not qspans:
                add(
                    si,
                    cid,
                    "P1",
                    "missing_long_quote_spans",
                    f"Long excerpt ({wc} words) has no quote_spans ({disp})",
                )
            elif qspans and len(ex) > 0:
                covered = sum(max(0, int(sp[1]) - int(sp[0])) for sp in qspans if len(sp) == 2)
                ratio = covered / len(ex)
                if ratio > 0.82:
                    add(
                        si,
                        cid,
                        "P2",
                        "overwide_quote_spans",
                        f"quote_spans covers {ratio:.0%} of excerpt ({disp})",
                    )
                for sp in qspans:
                    if len(sp) != 2:
                        continue
                    qa, qb = int(sp[0]), int(sp[1])
                    if 0 <= qa < qb <= len(ex):
                        pre_plain = strip_diacritics(ex[max(0, qa - 14) : qa]).strip()
                        pre_tail = pre_plain.split()[-1] if pre_plain.split() else ""
                        if pre_tail and matches_with_proclitics(pre_tail, _NEGATION_BASE_STEMS):
                            add(
                                si,
                                cid,
                                "P2",
                                "quote_span_drops_leading_negation",
                                f"quote_spans drops leading negation {pre_tail!r} before {trim_word_boundary(ex[qa:qb], 24)!r}",
                            )
                    if dspan and len(dspan) == 2:
                        da, db = int(dspan[0]), int(dspan[1])
                        if (qa < da < qb < db) or (da < qa < db < qb):
                            add(
                                si,
                                cid,
                                "P1",
                                "crossing_quote_diyuk_spans",
                                f"Crossing quote_spans [{qa}:{qb}] x diyuk_span [{da}:{db}] ({disp})",
                            )

        mz = _ZOHAR_MULTI_SEC_RE.match(sref)
        if mz and int(mz.group(1)) >= 2 and ex and not ex.lstrip().startswith("["):
            ex_plain = strip_diacritics(ex).lstrip(" .,:;\"'״׳-")
            if _ANAPHORA_OPEN_RE.match(ex_plain):
                add(
                    si,
                    cid,
                    "P1",
                    "anaphoric_zohar_no_referent",
                    f"Zohar excerpt opens anaphorically without [...] referent: {sref}",
                )

        if avail and sref and not sref.startswith("External:"):
            wp = _work_prefix_he(disp)
            if wp:
                resolved_works.add(wp)
        elif disp:
            wp = _work_prefix_he(disp)
            if wp:
                unavailable_works.add(wp)

        triage_tier = str(acc.get("triage_tier") or "")
        if triage_tier == "escalate" or flags:
            add(
                si,
                cid,
                "P2",
                "scorer_escalate_or_flags",
                f"triage_tier={triage_tier or 'none'} flags={flags}",
            )

    for split_work in sorted(resolved_works & unavailable_works):
        add(
            0,
            split_work,
            "P1",
            "intra_maamar_work_split",
            f"Work prefix appears both resolved and unavailable in same maamar: {split_work}",
        )

    for si, sc in sorted(cits_by_seg.items()):
        seen_srefs: dict[str, str] = {}
        seen_concepts: set[tuple[str, str]] = set()
        for idx_a, ca in enumerate(sc):
            cid_a = str(ca.get("citation_id") or "")
            sref_a = str(ca.get("sefaria_ref") or "").strip()
            sa_a = ca.get("source_anchor") or {}
            acs, ace = int(sa_a.get("char_start") or 0), int(sa_a.get("char_end") or 0)
            exact_a = str(sa_a.get("exact_text") or "")

            if sref_a and not sref_a.startswith("External:"):
                if sref_a in seen_srefs:
                    add(
                        si,
                        cid_a,
                        "P1",
                        "duplicate_same_seg_ref",
                        f"Duplicate sefaria_ref in seg {si}: {sref_a} (also {seen_srefs[sref_a]})",
                    )
                else:
                    seen_srefs[sref_a] = cid_a

            if ca.get("citation_mode") == "implicit_allusion":
                ck = (sref_a, exact_a)
                if ca.get("extra_anchors") or ck in seen_concepts:
                    add(
                        si,
                        cid_a,
                        "P1",
                        "duplicate_paragraph_concept",
                        f"Repeated or multi-anchor implicit_allusion in seg {si}: {sref_a} ({exact_a})",
                    )
                seen_concepts.add(ck)

            for cb in sc[idx_a + 1 :]:
                sb_b = cb.get("source_anchor") or {}
                bcs, bce = int(sb_b.get("char_start") or 0), int(sb_b.get("char_end") or 0)
                if (acs < bcs < ace < bce) or (bcs < acs < bce < ace):
                    add(
                        si,
                        f"{cid_a}~{cb.get('citation_id') or ''}",
                        "P0",
                        "non_laminar_crossing",
                        f"Crossing anchor spans [{acs}:{ace}] x [{bcs}:{bce}] in seg {si}",
                    )

    for seg in segs:
        si = int(seg.get("seg_index") or 0)
        sc = cits_by_seg.get(si, [])
        sr = srefs_by_seg.get(si, [])
        for p_msg in verify_segment_editorial_parity(seg, sc, sr):
            add(si, f"seg-{si}", "P0", "editorial_parity_issue", p_msg)

        rts = list(seg.get("rashei_tevos") or [])
        for gl in seg.get("glosses_he") or []:
            gs, ge = int(gl.get("char_start") or 0), int(gl.get("char_end") or 0)
            phrase = str(gl.get("phrase_he") or "")
            for rt in rts:
                rs, re_end = int(rt.get("char_start") or 0), int(rt.get("char_end") or 0)
                if _spans_overlap(gs, ge, rs, re_end):
                    add(
                        si,
                        f"gloss-{si}-{gs}",
                        "P2",
                        "gloss_rt_overlap",
                        f"Gloss {phrase!r} overlaps rashei_tevos {rt.get('abbr')!r}",
                    )
                    break

    for p in pars:
        pid = str(p.get("parallel_id") or "")
        psi = int(p.get("seg_index") or 0)
        pdisp = str(p.get("display_ref_he") or "")
        psref = str(p.get("sefaria_ref") or "")
        p_ex = str(p.get("target_excerpt_he") or "")
        p_fn = str(p.get("footnote_he") or "")

        if _OTZARIA_CHUNK_RE.search(pdisp):
            add(psi, pid, "P0", "raw_otzaria_chunk_ref", f"Raw Otzaria chunk ID in parallel display_ref_he: {pdisp!r}")

        if _is_bad_year_work_display(psref, pdisp):
            add(
                psi,
                pid,
                "P0",
                "chapter_index_year_work_ref",
                f"Parallel uses chapter index instead of Hebrew year: {pdisp!r} ({psref})",
            )
        elif re.search(r"(?:שפת אמת|שם משמואל)[^.\n]{0,25}\b\d+\b", p_fn) and not has_hebrew_year(p_fn):
            add(
                psi,
                pid,
                "P0",
                "chapter_index_year_work_ref",
                f"Parallel footnote cites Sefat Emet/Shem MiShmuel numerically: {trim_word_boundary(p_fn, 80)!r}",
            )

        seg_cited_excerpts = [
            str(c.get("canonical_excerpt_he") or "") for c in cits_by_seg.get(psi, []) if c.get("canonical_excerpt_he")
        ]
        if p_ex and seg_cited_excerpts and is_quote_only_parallel(p_ex, seg_cited_excerpts):
            add(psi, pid, "P0", "quote_only_parallel", f"Parallel appears quote-only vs seg {psi} cited sources")

    return issues


def render_excerpt_with_spans(
    excerpt: str,
    quote_spans: list[list[int]] | list[tuple[int, int]] | None,
    diyuk_span: list[int] | tuple[int, int] | None,
) -> str:
    """Insert `«...»` (`quote_spans`) and `⟪...⟫` (`diyuk_span`) in a single sorted sweep."""
    if not excerpt:
        return ""
    n = len(excerpt)
    # Events: (pos, order, tag) where closing tags fire before opening tags at the same offset.
    events: list[tuple[int, int, str]] = []
    for sp in quote_spans or []:
        if len(sp) != 2:
            continue
        s, e = int(sp[0]), int(sp[1])
        if 0 <= s < e <= n:
            events.append((s, 2, "«"))
            events.append((e, 1, "»"))
    if diyuk_span is not None and len(diyuk_span) == 2:
        ds, de = int(diyuk_span[0]), int(diyuk_span[1])
        if 0 <= ds < de <= n:
            events.append((ds, 3, "⟪"))
            events.append((de, 0, "⟫"))
    if not events:
        return excerpt
    events.sort(key=lambda item: (item[0], item[1]))
    parts: list[str] = []
    cursor = 0
    for pos, _ord, tag in events:
        if pos > cursor:
            parts.append(excerpt[cursor:pos])
            cursor = pos
        parts.append(tag)
    if cursor < n:
        parts.append(excerpt[cursor:])
    return "".join(parts)


def render_source_with_markers(
    raw: str,
    punct_edits: list[dict[str, Any]],
    sub_segments: list[dict[str, Any]],
    seg_cits: list[tuple[str, dict[str, Any]]],
    seg_srefs: list[tuple[str, dict[str, Any]]],
) -> str:
    """Render `source_raw` with editorial punctuation, `¶` splits, and `⟦C1:...⟧`/`⟦S1:...⟧` markers.

    Sweeps original `source_raw` character positions exactly once so overlapping,
    nested, and multi-anchor spans never drift or corrupt offsets.
    """
    if not raw:
        return ""
    n = len(raw)

    # Map replacement edits starting at raw_pos (only replace_len >= 0 inside bounds).
    replaces: dict[int, tuple[int, str]] = {}
    point_events: list[tuple[int, int, int, str]] = []

    for pe in punct_edits:
        rp = int(pe.get("raw_pos") or 0)
        rl = int(pe.get("replace_len") or 0)
        txt = str(pe.get("text") or "")
        if rp < 0 or rp > n:
            continue
        if rl > 0:
            replaces[rp] = (min(rl, n - rp), txt)
        elif txt:
            # Editorial punctuation sits directly adjacent to text (outside span closers and openers).
            point_events.append((rp, 2, 0, txt))

    for sub in sub_segments:
        rstart = int(sub.get("raw_start") or 0)
        sub_idx = int(sub.get("sub_index") or 0)
        if sub_idx >= 2 and 0 < rstart < n:
            point_events.append((rstart, 1, sub_idx, f"\n¶[{sub_idx}] "))

    for label, cit in seg_cits:
        sa = cit.get("source_anchor") or {}
        cs, ce = int(sa.get("char_start") or 0), int(sa.get("char_end") or 0)
        if 0 <= cs < ce <= n:
            # Closer priority 0 (outermost closed last -> reverse start), opener priority 3 (outermost opened first -> -end).
            point_events.append((cs, 3, -ce, f"⟦{label}:"))
            point_events.append((ce, 0, -cs, f":{label}⟧"))
        for ei, ea in enumerate(cit.get("extra_anchors") or [], 1):
            ecs, ece = int(ea.get("char_start") or 0), int(ea.get("char_end") or 0)
            if 0 <= ecs < ece <= n:
                elbl = f"{label}.{ei}"
                point_events.append((ecs, 3, -ece, f"⟦{elbl}:"))
                point_events.append((ece, 0, -ecs, f":{elbl}⟧"))

    for label, sr in seg_srefs:
        sr_anc = sr.get("source_anchor") or {}
        scs = int(sr_anc.get("char_start") or sr.get("char_start") or 0)
        sce = int(sr_anc.get("char_end") or sr.get("char_end") or 0)
        if 0 <= scs < sce <= n:
            point_events.append((scs, 4, -sce, f"⟦{label}:"))
            point_events.append((sce, 0, -scs, f":{label}⟧"))

    point_events.sort(key=lambda item: (item[0], item[1], item[2]))
    events_by_pos: dict[int, list[str]] = {}
    for pos, _pri, _tie, tag in point_events:
        events_by_pos.setdefault(pos, []).append(tag)

    parts: list[str] = []
    i = 0
    while i <= n:
        if i in events_by_pos:
            parts.extend(events_by_pos[i])
        if i == n:
            break
        if i in replaces:
            rlen, rtxt = replaces[i]
            parts.append(rtxt)
            # Emit any events strictly inside replaced range after the replacement text.
            for j in range(i + 1, i + rlen):
                if j in events_by_pos:
                    parts.extend(events_by_pos[j])
            i += rlen
        else:
            parts.append(raw[i])
            i += 1
    return "".join(parts)


def _surrounding_context(raw: str, cs: int, ce: int, pad: int = 24) -> str:
    if not raw or cs < 0 or ce > len(raw) or cs >= ce:
        return raw[max(0, cs) : max(0, ce)]
    left = max(0, cs - pad)
    right = min(len(raw), ce + pad)
    prefix = ("..." if left > 0 else "") + raw[left:cs]
    suffix = raw[ce:right] + ("..." if right < len(raw) else "")
    return f"{prefix}[{raw[cs:ce]}]{suffix}"


def _format_header_block(doc: dict[str, Any], issues: list[ReviewDeterministicIssue]) -> str:
    mid = str(doc.get("maamar_id") or "")
    sec = str(doc.get("section_id") or "")
    yr = str((doc.get("year") or {}).get("hebrew") or "")
    hdr = str((doc.get("title") or {}).get("header_he") or "")
    mavo = doc.get("mavo") or {}
    oa = mavo.get("opening_anchor") or {}
    yesod = str((mavo.get("core_yesod") or {}).get("statement_he") or "")
    lines = [
        f"## MAAMAR `{mid}` ({sec} · {yr})",
        f"- **Header**: {hdr}",
        f"- **Opening Anchor**: {oa.get('display_ref_he', '')} (`{oa.get('sefaria_ref', '')}`) — {oa.get('focus_quote_he', '')}",
        f"- **Summary**: {mavo.get('summary_he', '')}",
        f"- **Core Yesod**: {yesod}",
        f"- **Counts**: segs={len(doc.get('segments') or [])}, cits={len(doc.get('citations') or [])}, pars={len(doc.get('parallels') or [])}, self_refs={len(doc.get('self_refs') or [])}",
    ]
    if issues:
        lines.append(f"- **Deterministic Pre-Check Alerts ({len(issues)})**:")
        lines.extend(
            f"  - `[{iss.severity}]` seg {iss.seg_index} `{iss.target_id}` `{iss.defect_class}`: {iss.message}"
            for iss in issues
        )
    else:
        lines.append("- **Deterministic Pre-Check Alerts**: none")
    return "\n".join(lines) + "\n"


def _format_segment_block(
    seg: dict[str, Any],
    seg_cits: list[tuple[str, dict[str, Any]]],
    seg_srefs: list[tuple[str, dict[str, Any]]],
) -> str:
    si = int(seg.get("seg_index") or 0)
    role = str(seg.get("discourse_role") or "")
    raw = str(seg.get("source_raw") or "")
    editorial = seg.get("editorial") or {}
    pe = list(editorial.get("punct_edits") or [])
    subs = list(editorial.get("sub_segments") or [])
    rendered_raw = render_source_with_markers(raw, pe, subs, seg_cits, seg_srefs)

    lines = [
        f"\n### Seg {si} (`{role}`)",
        f"**Marked Makor**:\n> {rendered_raw.replace(chr(10), chr(10) + '> ')}",
    ]

    if seg_cits:
        lines.append("\n**Citations**:")
        for label, c in seg_cits:
            cid = str(c.get("citation_id") or "")
            disp = str(c.get("display_ref_he") or "")
            sref = str(c.get("sefaria_ref") or "")
            cat = str(c.get("category") or "")
            cmode = str(c.get("citation_mode") or "")
            urole = str(c.get("usage_role") or "")
            prov = str(c.get("source_provider") or "")
            avail = bool(c.get("source_text_available", True))
            ver = c.get("verification") or {}
            vstat = str(ver.get("status") or "")
            acc = ver.get("accuracy_scores") or {}
            comp = acc.get("composite_score")
            tier = acc.get("triage_tier") or ""
            flags = acc.get("action_flags") or []
            score_str = f"{comp:.2f}/{tier}" if isinstance(comp, (int, float)) else "unscored"
            if flags:
                score_str += f" flags={flags}"

            sa = c.get("source_anchor") or {}
            cs, ce = int(sa.get("char_start") or 0), int(sa.get("char_end") or 0)
            ctx_snip = _surrounding_context(raw, cs, ce)
            lines.append(
                f"- **{label}** `{cid}` | **{disp}** (`{sref}`) | {cat} · {cmode} · {urole} | {vstat} · {prov} · avail={avail} | score={score_str}"
            )
            lines.append(f"  - Anchor: `{ctx_snip}`")

            ex = str(c.get("canonical_excerpt_he") or "")
            qspans = c.get("quote_spans") or []
            dc = c.get("diyuk_check") or {}
            dspan = dc.get("diyuk_span")
            if ex:
                marked_ex = render_excerpt_with_spans(ex, qspans, dspan)
                if len(marked_ex) > 950:
                    marked_ex = trim_word_boundary(marked_ex, 950) + " [...]"
                lines.append(f"  - Excerpt: {marked_ex}")
            if qspans:
                q_parts: list[str] = []
                for sp in qspans:
                    if len(sp) != 2:
                        continue
                    qa, qb = int(sp[0]), int(sp[1])
                    if 0 <= qa < qb <= len(ex):
                        q_parts.append(f"«{ex[qa:qb]}»")
                if q_parts:
                    lines.append(f"  - `quote_spans`: {' | '.join(q_parts)}")
            if dc.get("has_verbal_diyuk") or dc.get("diyuk_phrase_he") or dc.get("girsa_variant_note_he"):
                d_info: list[str] = []
                if dc.get("diyuk_phrase_he"):
                    d_info.append(f"phrase=`{dc['diyuk_phrase_he']}`")
                if dspan and len(dspan) == 2 and 0 <= int(dspan[0]) < int(dspan[1]) <= len(ex):
                    d_info.append(f"span=`⟪{ex[int(dspan[0]) : int(dspan[1])]}⟫`")
                if "diyuk_phrase_in_sefaria" in dc:
                    d_info.append(f"in_src={dc['diyuk_phrase_in_sefaria']}")
                if dc.get("girsa_variant_note_he"):
                    d_info.append(f"girsa={dc['girsa_variant_note_he']}")
                lines.append(f"  - Diyuk: {', '.join(d_info)}")
            if c.get("attribution_note_he"):
                lines.append(f"  - Attribution note: {c['attribution_note_he']}")
            if c.get("cited_via"):
                via_str = "; ".join(
                    f"{v.get('display_he') or v.get('display_ref_he') or ''} ({v.get('sefaria_ref', '')})"
                    for v in c["cited_via"]
                )
                lines.append(f"  - `cited_via`: {via_str}")
            if c.get("chain_children"):
                ch_str = "; ".join(
                    f"{v.get('display_he') or v.get('display_ref_he') or ''} ({v.get('sefaria_ref', '')})"
                    for v in c["chain_children"]
                )
                lines.append(f"  - `chain_children`: {ch_str}")
            if c.get("quoted_in_witnesses"):
                qw_str = "; ".join(f"{w.get('display_he', '')}" for w in c["quoted_in_witnesses"])
                lines.append(f"  - `quoted_in_witnesses`: {qw_str}")
            if c.get("collective_witnesses"):
                cw_str = "; ".join(f"{w.get('display_ref_he', '')}" for w in c["collective_witnesses"][:4])
                lines.append(f"  - `collective_witnesses`: {cw_str}")
            if c.get("angle_label_he"):
                lines.append(f"  - `angle_label_he`: `{c['angle_label_he']}`")
            for ei, ea in enumerate(c.get("extra_anchors") or [], 1):
                ea_ex = str(ea.get("excerpt_he") or "")
                ea_qs = ea.get("quote_spans") or []
                if ea_ex:
                    ea_disp = render_excerpt_with_spans(ea_ex, ea_qs, None)
                elif ea_qs and ex:
                    ea_disp = render_excerpt_with_spans(ex, ea_qs, None)
                else:
                    ea_disp = "(shares primary excerpt)"
                if len(ea_disp) > 400:
                    ea_disp = trim_word_boundary(ea_disp, 400) + " [...]"
                lines.append(f"  - Extra `{label}.{ei}` `{ea.get('exact_text', '')}` -> {ea_disp}")
            for ex_s in c.get("expounding_sources") or []:
                e_ex = trim_word_boundary(str(ex_s.get("excerpt_he") or ""), 240)
                lines.append(
                    f"  - Expounder ({ex_s.get('relationship_tier', '')}): **{ex_s.get('display_he', '')}** [`{ex_s.get('angle_label_he', '')}`] — {ex_s.get('one_line_note_he', '')} | {e_ex}"
                )

    if seg_srefs:
        lines.append("\n**Self-Refs**:")
        for label, sr in seg_srefs:
            sr_anc = sr.get("source_anchor") or {}
            sr_exact = str(sr_anc.get("exact_text") or sr.get("exact_text") or "")
            sr_disp = str(sr.get("display_ref_he") or sr.get("target_display_he") or "")
            sr_ex = trim_word_boundary(str(sr.get("target_excerpt_he") or sr.get("summary_he") or ""), 200)
            lines.append(
                f"- **{label}** `{sr.get('self_ref_id', '')}`: `{sr_exact}` -> {sr_disp} (`{sr.get('target_maamar_id', '')}` seg {sr.get('target_seg_index', '')}) | {sr_ex}"
            )

    glosses = list(seg.get("glosses_he") or [])
    if glosses:
        lines.append("\n**Term Glosses**:")
        for gi, gl in enumerate(glosses, 1):
            lines.append(f"- G{gi}: `{gl.get('phrase_he', '')}` -> {gl.get('gloss_he', '')}")

    return "\n".join(lines) + "\n"


def _format_parallels_block(doc: dict[str, Any]) -> str:
    pars = list(doc.get("parallels") or [])
    if not pars:
        return "\n### Parallels\n- (none)\n"
    lines = [f"\n### Parallels ({len(pars)})"]
    for idx, p in enumerate(pars, 1):
        pid = str(p.get("parallel_id") or "")
        si = p.get("seg_index")
        tier = str(p.get("tier") or "")
        rel = str(p.get("relationship_type") or p.get("relationship") or "")
        tw = p.get("target_work") or {}
        stream = str(tw.get("intellectual_stream") or p.get("stream") or "")
        disp = str(p.get("display_ref_he") or "")
        sref = str(p.get("sefaria_ref") or "")
        auth = str(tw.get("author_he") or p.get("author_he") or "")
        dh = str(p.get("dibur_hamatchil_he") or "")
        gq = str(p.get("guiding_question_he") or p.get("guided_question_he") or "")
        note = str(p.get("one_line_note_he") or p.get("short_note_he") or "")
        fn = str(p.get("footnote_he") or "")
        ex = trim_word_boundary(str(p.get("target_excerpt_he") or ""), 650)
        lines.append(
            f"- **P{idx}** `{pid}` | seg {si} | **{tier}** · `{rel}` · `{stream}` | **{disp}** (`{sref}`) | {auth}"
        )
        if dh:
            lines.append(f"  - DH: `{dh}`")
        if gq:
            lines.append(f"  - Guided Q: {gq}")
        if note:
            lines.append(f"  - Short Note: {note}")
        lines.append(f"  - Footnote: {fn}")
        lines.append(f"  - Target Excerpt: {ex}")
    return "\n".join(lines) + "\n"


def render_maamar_review_sections(
    doc: dict[str, Any],
    issues: list[ReviewDeterministicIssue],
) -> list[str]:
    """Return ordered Markdown chunks `[header, seg..., parallels]` for safe byte-cap splitting."""
    segs = list(doc.get("segments") or [])
    cits = sorted(
        list(doc.get("citations") or []),
        key=lambda c: (int(c.get("seg_index") or 0), int((c.get("source_anchor") or {}).get("char_start") or 0)),
    )
    srefs = sorted(
        list(doc.get("self_refs") or []),
        key=lambda sr: (
            int(sr.get("seg_index") or 0),
            int((sr.get("source_anchor") or {}).get("char_start") or sr.get("char_start") or 0),
        ),
    )

    cits_by_seg: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    for idx, c in enumerate(cits, 1):
        si = int(c.get("seg_index") or 0)
        cits_by_seg.setdefault(si, []).append((f"C{idx}", c))

    srefs_by_seg: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    for idx, sr in enumerate(srefs, 1):
        si = int(sr.get("seg_index") or 0)
        srefs_by_seg.setdefault(si, []).append((f"S{idx}", sr))

    chunks = [_format_header_block(doc, issues)]
    for seg in segs:
        if seg.get("discourse_role") == "year_header":
            continue
        si = int(seg.get("seg_index") or 0)
        chunks.append(_format_segment_block(seg, cits_by_seg.get(si, []), srefs_by_seg.get(si, [])))
    chunks.append(_format_parallels_block(doc))
    return chunks


def render_maamar_review_markdown(doc: dict[str, Any], issues: list[ReviewDeterministicIssue]) -> str:
    """Render a complete single-maamar review document."""
    return "\n".join(render_maamar_review_sections(doc, issues))


def select_stratified_sample(
    shards_dir: Path,
    *,
    seed: int,
    per_section: int,
    exclude_ids: set[str],
    explicit_ids: set[str],
    allowed_paths: set[Path] | None = None,
) -> list[Path]:
    """Select a reproducible stratified sample across imported sections."""
    all_paths = sorted(shards_dir.rglob("*.json"))
    if allowed_paths is not None:
        allowed_resolved = {p.resolve() for p in allowed_paths}
        all_paths = [p for p in all_paths if p.resolve() in allowed_resolved]

    if explicit_ids:
        return [p for p in all_paths if p.stem in explicit_ids]

    by_section: dict[str, list[Path]] = {}
    for p in all_paths:
        if p.stem in exclude_ids:
            continue
        by_section.setdefault(p.parent.name, []).append(p)

    rng = random.Random(seed)
    selected: list[Path] = []
    for sec in sorted(by_section):
        pool = sorted(by_section[sec], key=lambda x: x.stem)
        rng.shuffle(pool)
        preferred: list[Path] = []
        fallback: list[Path] = []
        for p in pool:
            if len(preferred) >= per_section:
                break
            d = read_json(p)
            if isinstance(d, dict) and len(d.get("citations") or []) >= 3:
                preferred.append(p)
            else:
                fallback.append(p)
        chosen = (preferred + fallback)[:per_section]
        selected.extend(sorted(chosen, key=lambda x: x.stem))
    return selected


def _pack_chunks_into_packets(
    section_id: str,
    maamar_items: list[tuple[str, int, int, list[str]]],
    *,
    max_packet_bytes: int,
    out_dir: Path,
) -> list[ReviewPacketEntry]:
    """Pack per-maamar rendered Markdown chunks into UTF-8 files strictly `<= max_packet_bytes`."""
    gate(
        max_packet_bytes <= HARD_MAX_PACKET_BYTES,
        "citation_review",
        "invalid_packet_cap",
        f"max_packet_bytes ({max_packet_bytes}) exceeds hard cap ({HARD_MAX_PACKET_BYTES})",
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    packets: list[ReviewPacketEntry] = []

    pkt_idx = 0
    cur_parts: list[str] = []
    cur_mids: list[str] = []
    cur_cits = 0
    cur_pars = 0
    cur_bytes = 0

    def flush() -> None:
        nonlocal pkt_idx, cur_parts, cur_mids, cur_cits, cur_pars, cur_bytes
        if not cur_parts:
            return
        pkt_idx += 1
        pid = f"packet_{section_id}_{pkt_idx:02d}"
        fpath = out_dir / f"{pid}.md"
        banner = f"# Citation, Span & Parallel Review Packet: `{pid}` (`{section_id}`)\n\n"
        banner_bytes = len(banner.encode("utf-8"))
        body = banner + "\n---\n\n".join(cur_parts)
        raw_bytes = body.encode("utf-8")
        gate(
            len(raw_bytes) <= max_packet_bytes,
            "citation_review",
            "packet_byte_cap_exceeded",
            f"Packet {pid} exceeded byte cap ({len(raw_bytes)} > {max_packet_bytes}; banner={banner_bytes})",
        )
        atomic_write_text(fpath, body, newline="\n")
        packets.append(
            ReviewPacketEntry(
                packet_id=pid,
                section_id=section_id,
                file_path=str(fpath),
                byte_size=len(raw_bytes),
                maamar_ids=list(dict.fromkeys(cur_mids)),
                citation_count=cur_cits,
                parallel_count=cur_pars,
            )
        )
        cur_parts = []
        cur_mids = []
        cur_cits = 0
        cur_pars = 0
        cur_bytes = 0

    # Reserve generous space for banner + separators.
    budget = max_packet_bytes - 220
    sep_bytes = len(b"\n---\n\n")

    for mid, n_cits, n_pars, chunks in maamar_items:
        joined = "\n".join(chunks)
        joined_bytes = len(joined.encode("utf-8"))
        if joined_bytes <= budget:
            needed = joined_bytes + (sep_bytes if cur_parts else 0)
            if cur_parts and cur_bytes + needed > budget:
                flush()
            cur_parts.append(joined)
            cur_mids.append(mid)
            cur_cits += n_cits
            cur_pars += n_pars
            cur_bytes += joined_bytes + (sep_bytes if len(cur_parts) > 1 else 0)
        else:
            flush()
            part_no = 1
            for ch in chunks:
                ch_bytes = len(ch.encode("utf-8"))
                # If a single chunk itself exceeds budget (rare huge segment), slice cleanly on line boundaries.
                sub_pieces = [ch]
                if ch_bytes > budget:
                    sub_pieces = []
                    buf_lines: list[str] = []
                    buf_len = 0
                    for ln in ch.splitlines(keepends=True):
                        ln_len = len(ln.encode("utf-8"))
                        if buf_lines and buf_len + ln_len > budget - 80:
                            sub_pieces.append("".join(buf_lines))
                            buf_lines = [ln]
                            buf_len = ln_len
                        else:
                            buf_lines.append(ln)
                            buf_len += ln_len
                    if buf_lines:
                        sub_pieces.append("".join(buf_lines))

                for piece in sub_pieces:
                    p_label = f"_(continued `{mid}`, part {part_no})_\n" if cur_parts == [] and part_no > 1 else ""
                    cand = p_label + piece
                    cand_bytes = len(cand.encode("utf-8"))
                    if cur_parts and cur_bytes + cand_bytes + sep_bytes > budget:
                        flush()
                        part_no += 1
                        cand = f"_(continued `{mid}`, part {part_no})_\n" + piece
                        cand_bytes = len(cand.encode("utf-8"))
                    cur_parts.append(cand)
                    cur_mids.append(mid)
                    if part_no == 1 and ch is chunks[0] and piece is sub_pieces[0]:
                        cur_cits += n_cits
                        cur_pars += n_pars
                    cur_bytes += cand_bytes + (sep_bytes if len(cur_parts) > 1 else 0)
            flush()

    flush()
    return packets


def audit_all_shards(shard_paths: list[Path]) -> dict[str, int]:
    """Run deterministic pre-checks across every shard in `shard_paths`."""
    counts: Counter[str] = Counter()
    counts["shards_scanned"] = len(shard_paths)
    for sp in shard_paths:
        doc = read_json(sp)
        if not isinstance(doc, dict):
            continue
        for iss in audit_shard_deterministic(doc):
            counts[iss.defect_class] += 1
            counts[f"severity_{iss.severity}"] += 1
    return dict(sorted(counts.items()))


def build_review_packets(
    *,
    shards_dir: Path,
    out_dir: Path,
    seed: int,
    per_section: int,
    exclude_ids: set[str],
    explicit_ids: set[str],
    max_packet_bytes: int,
    allowed_paths: set[Path] | None = None,
) -> ReviewPacketManifest:
    """Sample shards, run deterministic pre-checks, emit packets and manifest."""
    selected = select_stratified_sample(
        shards_dir,
        seed=seed,
        per_section=per_section,
        exclude_ids=exclude_ids,
        explicit_ids=explicit_ids,
        allowed_paths=allowed_paths,
    )
    by_sec: dict[str, list[tuple[str, int, int, list[str]]]] = {}
    summaries: list[ReviewShardSummary] = []

    for sp in selected:
        doc = read_json(sp)
        if not isinstance(doc, dict):
            continue
        mid = str(doc.get("maamar_id") or sp.stem)
        sec = str(doc.get("section_id") or sp.parent.name)
        yr = str((doc.get("year") or {}).get("hebrew") or "")
        title = str((doc.get("title") or {}).get("header_he") or "")
        cits = list(doc.get("citations") or [])
        pars = list(doc.get("parallels") or [])
        srefs = list(doc.get("self_refs") or [])
        exp_count = sum(len(c.get("expounding_sources") or []) for c in cits)
        issues = audit_shard_deterministic(doc)
        summaries.append(
            ReviewShardSummary(
                maamar_id=mid,
                section_id=sec,
                year_he=yr,
                title_he=title,
                segment_count=len(doc.get("segments") or []),
                citation_count=len(cits),
                parallel_count=len(pars),
                self_ref_count=len(srefs),
                expounder_count=exp_count,
                deterministic_issues=issues,
            )
        )
        chunks = render_maamar_review_sections(doc, issues)
        by_sec.setdefault(sec, []).append((mid, len(cits), len(pars), chunks))

    packets: list[ReviewPacketEntry] = []
    for sec in sorted(by_sec):
        packets.extend(_pack_chunks_into_packets(sec, by_sec[sec], max_packet_bytes=max_packet_bytes, out_dir=out_dir))

    precheck_counts: Counter[str] = Counter()
    precheck_counts["sampled_shards"] = len(summaries)
    for sm in summaries:
        for iss in sm.deterministic_issues:
            precheck_counts[iss.defect_class] += 1

    manifest = ReviewPacketManifest(
        seed=seed,
        per_section=per_section,
        sampled_maamar_ids=[s.maamar_id for s in summaries],
        excluded_maamar_ids=sorted(exclude_ids),
        packets=packets,
        shard_summaries=summaries,
        corpus_precheck_counts=dict(sorted(precheck_counts.items())),
    )
    atomic_write_json(out_dir / "manifest.json", manifest.model_dump(mode="json"))
    return manifest


def _self_test() -> int:
    rendered_ex = render_excerpt_with_spans("אבג דהו זחט יכל", [[0, 3]], [4, 7])
    gate(
        rendered_ex == "«אבג» ⟪דהו⟫ זחט יכל",
        "self_test",
        "excerpt_render",
        f"Unexpected excerpt rendering: {rendered_ex!r}",
    )
    rendered_src = render_source_with_markers(
        "אמר רשי טוב",
        [{"raw_pos": 8, "replace_len": 0, "text": "”"}],
        [],
        [("C1", {"source_anchor": {"char_start": 8, "char_end": 11}})],
        [],
    )
    gate(
        "⟦C1:" in rendered_src and ":C1⟧" in rendered_src and "טוב" in rendered_src,
        "self_test",
        "source_render",
        f"Bad src: {rendered_src!r}",
    )
    gate(_has_unbalanced_brackets("טקסט] המשך"), "self_test", "unbalanced_detect", "Expected unbalanced bracket")
    gate(not _has_unbalanced_brackets("(א) [ב]"), "self_test", "balanced_detect", "Expected balanced brackets")
    print("prepare_citation_review_packets.py self-test OK")
    return 0


def summarize_audit_issues(
    issues: list[ReviewDeterministicIssue] | tuple[ReviewDeterministicIssue, ...],
    shards_checked: int,
) -> AuditGateSummary:
    """Aggregate deterministic review issues into a typed `AuditGateSummary` for Step 7B gating."""
    sev_counts: Counter[str] = Counter()
    cls_counts: Counter[str] = Counter()
    for iss in issues:
        sev_counts[iss.severity] += 1
        cls_counts[iss.defect_class] += 1
    return AuditGateSummary(
        shards_checked=max(0, int(shards_checked)),
        p0_count=int(sev_counts.get("P0", 0)),
        p1_count=int(sev_counts.get("P1", 0)),
        p2_count=int(sev_counts.get("P2", 0)),
        p3_count=int(sev_counts.get("P3", 0)),
        defect_counts=dict(sorted(cls_counts.items())),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Build stratified citation, span & parallel review packets")
    ap.add_argument("--shards-dir", default=str(DEFAULT_SHARDS_DIR), help="Directory containing section shard folders")
    ap.add_argument("--out-dir", default="", help="Output directory for Markdown review packets and manifest.json")
    ap.add_argument("--run-dir", default="", help="Optional run directory with range_plan.json to scope sampling/audit")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Random seed for stratified sampling")
    ap.add_argument("--per-section", type=int, default=DEFAULT_PER_SECTION, help="Shards to sample per section")
    ap.add_argument("--maamar-ids", default="", help="Comma-separated explicit maamar IDs overriding random sampling")
    ap.add_argument("--exclude-ids", default="", help="Comma-separated maamar IDs excluded from random sampling")
    ap.add_argument(
        "--max-packet-bytes",
        type=int,
        default=DEFAULT_MAX_PACKET_BYTES,
        help=f"Maximum UTF-8 byte size per packet (<= {HARD_MAX_PACKET_BYTES})",
    )
    ap.add_argument("--audit-all", action="store_true", help="Run zero-LLM deterministic pre-checks across all shards")
    ap.add_argument("--self-test", action="store_true", help="Run offline -O-safe self-test")
    args = ap.parse_args()

    if args.self_test:
        return _self_test()

    shards_dir = Path(args.shards_dir)
    allowed_paths: set[Path] | None = None
    if args.run_dir:
        allowed_paths = set(resolve_run_scope(Path(args.run_dir), shards_dir).shard_paths)

    if args.audit_all:
        paths = sorted(allowed_paths) if allowed_paths is not None else sorted(shards_dir.rglob("*.json"))
        summary = audit_all_shards(paths)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if not args.out_dir:
        ap.error("--out-dir is required unless --audit-all or --self-test is passed")

    exclude_ids = {s.strip() for s in args.exclude_ids.split(",") if s.strip()}
    explicit_ids = {s.strip() for s in args.maamar_ids.split(",") if s.strip()}
    manifest = build_review_packets(
        shards_dir=shards_dir,
        out_dir=Path(args.out_dir),
        seed=args.seed,
        per_section=max(1, args.per_section),
        exclude_ids=exclude_ids,
        explicit_ids=explicit_ids,
        max_packet_bytes=args.max_packet_bytes,
        allowed_paths=allowed_paths,
    )
    print(
        f"Generated {len(manifest.packets)} packet(s) covering {len(manifest.sampled_maamar_ids)} maamarim "
        f"-> {Path(args.out_dir) / 'manifest.json'}"
    )
    for pkt in manifest.packets:
        print(
            f"  {pkt.packet_id}: {pkt.byte_size} bytes | m={pkt.maamar_ids} | cits={pkt.citation_count} | pars={pkt.parallel_count}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
