#!/usr/bin/env python3
"""
Deterministic Citation Chain Builder, Same-Segment Anchor Deduplicator,
Opening-Catalyst Resync, and Verbal Diyuk Checker for Shem MiShmuel Shards.

100% Python stdlib so `assemble_and_merge.py` and CI validators never require ML packages.
"""

from __future__ import annotations

import copy
import re
from typing import Any

import citation_zone_matcher as czm
import hebrew_ref_resolver as hrr


_ROLE_PRIORITY: dict[str, int] = {
    "opening_catalyst": 0,
    "kushya_target": 1,
    "diyuk_wording": 2,
    "resolved_contradiction": 3,
    "proof_text": 4,
    "supporting_illustration": 5,
}

_DIYUK_CUE_RE = re.compile(
    r"(?:"
    r"דקדוק|מדויק|לשון\s+ה(?:כתוב|מדרש|זוהר|גמרא|תוספות|רמב\"ן|רש\"י)|"
    r"והלשון|ולא\s+(?:כתב|נאמר|אמר)|מא[י]י?\s+(?:איריא|טעמא|לשון)|"
    r"הו[\"״]?ל\s+למימר|קרא\s+יתירא|דווקא|דוקא|משמע\s+מזה|מדכתיב|"
    r"למה\s+(?:כתב|נאמר|הזכיר)"
    r")"
)

_QUOTED_PHRASE_RE = re.compile(r'["״]([^"״]{3,42})["״]')

_TRIVIAL_DIYUK_WORDS = czm.STOPWORDS_HE | {
    "שנאמר", "כתיב", "דכתיב", "איתא", "מפורש", "ענין", "עניין", "דווקא", "דוקא",
    "ולא", "הלא", "מאי", "למה", "כתב", "נאמר", "אמר", "לשון", "והלשון", "תיבת",
}


def _cit_dedup_key(cit: dict[str, Any]) -> tuple[int, str, str]:
    """Group key for deduplicating repeated references within one segment."""
    seg_idx = int(cit["seg_index"])
    sref = (cit.get("sefaria_ref") or "").strip()
    attr = (cit.get("attribution_note_he") or "").strip()
    return (seg_idx, sref, attr)


def _merge_non_overlapping_anchors(anchors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort spans by start position and merge or drop strict overlapping duplicates."""
    ordered = sorted(anchors, key=lambda a: (int(a["char_start"]), int(a["char_end"])))
    merged: list[dict[str, Any]] = []
    for anc in ordered:
        cs = int(anc["char_start"])
        ce = int(anc["char_end"])
        txt = str(anc["exact_text"])
        if not merged:
            merged.append({"char_start": cs, "char_end": ce, "exact_text": txt})
            continue
        prev = merged[-1]
        if cs < int(prev["char_end"]):
            # Overlapping span for identical ref: keep the cleaner longer span (or earlier non-nested one)
            if ce <= int(prev["char_end"]):
                continue
            if int(prev["char_start"]) == cs:
                prev["char_end"] = ce
                prev["exact_text"] = txt
            # Otherwise omit colliding secondary span to preserve strict non-overlap invariant
            continue
        merged.append({"char_start": cs, "char_end": ce, "exact_text": txt})
    return merged


def _pick_primary_citation(group: list[dict[str, Any]]) -> dict[str, Any]:
    def _rank(c: dict[str, Any]) -> tuple[int, int, int, int]:
        avail_rank = 0 if c.get("source_text_available", True) else 1
        meth_rank = 0 if c.get("verification", {}).get("method") == "context_free_verifier_agent" else 1
        role_rank = _ROLE_PRIORITY.get(c.get("usage_role", ""), 9)
        pos_rank = int(c.get("source_anchor", {}).get("char_start", 0))
        return (avail_rank, meth_rank, role_rank, pos_rank)

    return min(group, key=_rank)


def deduplicate_same_segment_citations(doc: dict[str, Any]) -> bool:
    """
    Consolidate multiple citations sharing `(seg_index, sefaria_ref)` into one primary
    CitationEntry whose `extra_anchors[]` records all additional spans in that segment.
    Returns True if `doc["citations"]` changed.
    """
    cits = list(doc.get("citations") or [])
    if len(cits) <= 1:
        return False

    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    buckets: dict[tuple[int, str, str], list[dict[str, Any]]] = {}
    order_keys: list[tuple[int, str, str]] = []
    for c in cits:
        k = _cit_dedup_key(c)
        if k not in buckets:
            buckets[k] = []
            order_keys.append(k)
        buckets[k].append(c)

    if all(len(v) == 1 for v in buckets.values()):
        return False

    new_cits: list[dict[str, Any]] = []
    for k in order_keys:
        grp = buckets[k]
        if len(grp) == 1:
            new_cits.append(grp[0])
            continue
        primary = copy.deepcopy(_pick_primary_citation(grp))
        # Aggregate roles/diyuk/excerpt best metadata
        best_role = min(
            (c.get("usage_role", "supporting_illustration") for c in grp),
            key=lambda r: _ROLE_PRIORITY.get(r, 9),
        )
        primary["usage_role"] = best_role
        if not (primary.get("canonical_excerpt_he") or "").strip():
            for g in grp:
                if (g.get("canonical_excerpt_he") or "").strip():
                    primary["canonical_excerpt_he"] = g["canonical_excerpt_he"]
                    break
        if not primary.get("diyuk_check"):
            for g in grp:
                if g.get("diyuk_check"):
                    primary["diyuk_check"] = copy.deepcopy(g["diyuk_check"])
                    break

        raw_anchors: list[dict[str, Any]] = []
        for g in grp:
            if g.get("source_anchor"):
                raw_anchors.append(g["source_anchor"])
            for ex in g.get("extra_anchors") or []:
                raw_anchors.append(ex)

        # Ensure every anchor stays inside a single sub_segment if present and valid against source_raw
        seg = segs_by_idx.get(int(primary["seg_index"]))
        seg_raw = (seg or {}).get("source_raw", "")
        valid_anchors = [
            a
            for a in raw_anchors
            if 0 <= int(a["char_start"]) < int(a["char_end"]) <= len(seg_raw)
            and seg_raw[int(a["char_start"]) : int(a["char_end"])] == a["exact_text"]
        ]
        deduped_anchors = _merge_non_overlapping_anchors(valid_anchors or [primary["source_anchor"]])
        primary["source_anchor"] = deduped_anchors[0]
        if len(deduped_anchors) > 1:
            primary["extra_anchors"] = deduped_anchors[1:]
        else:
            primary.pop("extra_anchors", None)
        new_cits.append(primary)

    doc["citations"] = new_cits
    return True


def _to_chain_node(cit: dict[str, Any]) -> dict[str, Any]:
    avail = bool(cit.get("source_text_available", True))
    prov = cit.get("source_provider") or ("sefaria" if avail else "unavailable")
    if not avail:
        prov = "unavailable"
    node: dict[str, Any] = {
        "citation_id": cit["citation_id"],
        "sefaria_ref": cit["sefaria_ref"],
        "display_he": cit["display_ref_he"],
        "source_text_available": avail,
        "source_provider": prov,
    }
    if not avail and cit.get("unresolved_source_id"):
        node["unresolved_source_id"] = cit["unresolved_source_id"]
    return node


def _base_ref_of_commentary(sref: str) -> str:
    if " on " in (sref or ""):
        return sref.split(" on ", 1)[1].strip()
    return ""


def _are_chained_outer_inner(
    outer: dict[str, Any],
    inner: dict[str, Any],
    seg_raw: str,
) -> bool:
    """
    Determine whether `outer` quotes/introduces `inner` in the same segment.
    Explicitly preserves links even when `outer["source_text_available"]` is False.
    """
    if outer["citation_id"] == inner["citation_id"]:
        return False

    o_anc = outer["source_anchor"]
    i_anc = inner["source_anchor"]
    o_cs, o_ce = int(o_anc["char_start"]), int(o_anc["char_end"])
    i_cs, i_ce = int(i_anc["char_start"]), int(i_anc["char_end"])

    # 1. Strict anchor span containment (e.g., External:אבני נזר wrapping Genesis 27:1 / Yoma 28b)
    if o_cs <= i_cs and i_ce <= o_ce and (o_ce - o_cs) > (i_ce - i_cs):
        return True

    # 2. Structural "<Commentator> on <BaseRef>" quoting inner <BaseRef> in same segment
    o_sref = (outer.get("sefaria_ref") or "").strip()
    i_sref = (inner.get("sefaria_ref") or "").strip()
    base_of_o = _base_ref_of_commentary(o_sref)
    if base_of_o and (
        i_sref == base_of_o
        or i_sref.startswith(base_of_o + ":")
        or base_of_o.startswith(i_sref + ":")
    ):
        return True

    # 3. Close sequential intermediary window (outer appears within 48 chars before inner)
    secondary_cats = {"acharonim_chassidus", "zohar_kabbalah", "maharal", "rishonim"}
    primary_cats = {"tanach", "bavli", "yerushalmi", "mishnah_tosefta", "midrash_aggadah", "midrash_halacha"}
    is_outer_cand = (
        outer.get("source_text_available") is False
        or outer.get("category") in secondary_cats
    )
    if is_outer_cand and inner.get("category") in primary_cats and 0 <= (i_cs - o_ce) <= 48:
        gap = seg_raw[o_ce:i_cs]
        if "." not in gap and "?" not in gap and any(
            cue in gap
            for cue in ("שכתב", "שמפרש", "בשם", "דאיתא", "שנאמר", "בפ'", "בס'", "על", "ד", "במאמר")
        ):
            return True

    return False


def link_citation_chains(doc: dict[str, Any]) -> bool:
    """
    Build `cited_via` (parent intermediaries) and `chain_children` (nested inner quotes)
    within each segment, always preserving unavailable intermediary links.
    """
    cits = doc.get("citations") or []
    if not cits:
        return False

    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    by_seg: dict[int, list[dict[str, Any]]] = {}
    for c in cits:
        by_seg.setdefault(int(c["seg_index"]), []).append(c)

    changed = False
    for seg_idx, seg_cits in by_seg.items():
        seg_raw = (segs_by_idx.get(seg_idx) or {}).get("source_raw", "")
        parents_by_cid: dict[str, list[dict[str, Any]]] = {c["citation_id"]: [] for c in seg_cits}
        children_by_cid: dict[str, list[dict[str, Any]]] = {c["citation_id"]: [] for c in seg_cits}

        for outer in seg_cits:
            for inner in seg_cits:
                if _are_chained_outer_inner(outer, inner, seg_raw):
                    parents_by_cid[inner["citation_id"]].append(_to_chain_node(outer))
                    children_by_cid[outer["citation_id"]].append(_to_chain_node(inner))

        for c in seg_cits:
            cid = c["citation_id"]
            new_via = _dedup_chain_nodes(parents_by_cid[cid])
            new_children = _dedup_chain_nodes(children_by_cid[cid])
            if new_via:
                if c.get("cited_via") != new_via:
                    c["cited_via"] = new_via
                    changed = True
            elif "cited_via" in c:
                c.pop("cited_via", None)
                changed = True

            if new_children:
                if c.get("chain_children") != new_children:
                    c["chain_children"] = new_children
                    changed = True
            elif "chain_children" in c:
                c.pop("chain_children", None)
                changed = True

    return changed


def _dedup_chain_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for n in nodes:
        k = (str(n.get("citation_id") or ""), str(n["sefaria_ref"]))
        if k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out


def resync_opening_catalyst(doc: dict[str, Any]) -> bool:
    """
    Ensure every maamar with at least one citation designates an `opening_catalyst`
    anchored in its earliest non-header body segment (fixes split child maamarim).
    """
    cits = doc.get("citations") or []
    if not cits:
        return False
    if any(c.get("usage_role") == "opening_catalyst" for c in cits):
        return False

    body_seg_indices = {
        int(s["seg_index"])
        for s in doc.get("segments", [])
        if not (s.get("discourse_role") == "year_header" and len((s.get("source_raw") or "").strip()) < 45)
    }
    eligible = sorted(
        cits,
        key=lambda c: (
            0 if int(c["seg_index"]) in body_seg_indices else 1,
            int(c["seg_index"]),
            _ROLE_PRIORITY.get(c.get("usage_role", ""), 9),
            int(c.get("source_anchor", {}).get("char_start", 0)),
        ),
    )
    eligible[0]["usage_role"] = "opening_catalyst"
    return True


def _phrase_in_canonical(phrase_he: str, excerpt_he: str) -> bool:
    p_clean = czm.norm_cons(czm.expand_aramaic_abbrs(phrase_he))
    e_clean = czm.norm_cons(czm.expand_aramaic_abbrs(excerpt_he))
    if not p_clean or not e_clean:
        return False
    if p_clean in e_clean:
        return True
    p_skel = czm.skeleton_vav_yod(p_clean)
    e_skel = czm.skeleton_vav_yod(e_clean)
    if p_skel and p_skel in e_skel:
        return True
    p_aram = czm.aramaic_skeleton(p_clean)
    e_aram = czm.aramaic_skeleton(e_clean)
    if p_aram and p_aram in e_aram:
        return True
    if len(p_clean.split()) >= 2:
        return czm.asymmetric_word_overlap(phrase_he, excerpt_he) >= 0.78
    return False


def _extract_focus_diyuk_phrase(cit: dict[str, Any], surrounding_he: str) -> str:
    existing = (cit.get("diyuk_check") or {}).get("diyuk_phrase_he") or ""
    if existing.strip():
        return existing.strip()

    # Check explicit quoted emphasis right around the diyuk cue
    for q_m in _QUOTED_PHRASE_RE.finditer(surrounding_he):
        q_txt = q_m.group(1).strip()
        toks = [t for t in q_txt.split() if len(czm.norm_cons(t)) >= 2]
        if 1 <= len(toks) <= 6:
            return q_txt

    # Otherwise extract non-trivial key words from anchor that contrast/stand out from excerpt
    anchor_words = [
        w
        for w in czm.norm_cons(cit["source_anchor"]["exact_text"]).split()
        if len(w) >= 3 and w not in _TRIVIAL_DIYUK_WORDS
    ]
    excerpt_skel = set(czm.skeleton_vav_yod(cit.get("canonical_excerpt_he") or "").split())
    diff_words = [w for w in anchor_words if czm.skeleton_vav_yod(w) not in excerpt_skel]
    if diff_words:
        return " ".join(diff_words[:3])
    if len(anchor_words) >= 2:
        return " ".join(anchor_words[:3])
    return ""


def run_semantic_diyuk_check(doc: dict[str, Any]) -> bool:
    """
    Deterministically detect and verify verbal diyuk phrases (comparing normalized
    consonantal + vav/yod + Aramaic stems between citation anchor and canonical source),
    recording factual `girsa_variant_note_he` when a verbal nuance diverges from Sefaria.
    """
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    changed = False

    for cit in doc.get("citations") or []:
        seg = segs_by_idx.get(int(cit["seg_index"]))
        if not seg:
            continue
        raw = seg.get("source_raw", "")
        cs = int(cit["source_anchor"]["char_start"])
        ce = int(cit["source_anchor"]["char_end"])
        window = raw[max(0, cs - 60) : min(len(raw), ce + 200)]
        excerpt = (cit.get("canonical_excerpt_he") or "").strip()
        avail = bool(cit.get("source_text_available", True)) and bool(excerpt)

        old_dc = cit.get("diyuk_check")
        has_cue = bool(_DIYUK_CUE_RE.search(window)) or cit.get("usage_role") == "diyuk_wording"

        if old_dc is not None:
            phrase = (old_dc.get("diyuk_phrase_he") or "").strip()
            has_vd = bool(old_dc.get("has_verbal_diyuk", False))
            if has_vd and not phrase and has_cue:
                phrase = _extract_focus_diyuk_phrase(cit, window)
            if has_vd and phrase and avail:
                in_sef = _phrase_in_canonical(phrase, excerpt)
                new_dc: dict[str, Any] = {
                    "has_verbal_diyuk": True,
                    "diyuk_phrase_he": phrase,
                    "diyuk_phrase_in_sefaria": in_sef,
                }
                old_note = (old_dc.get("girsa_variant_note_he") or "").strip()
                if old_note:
                    new_dc["girsa_variant_note_he"] = old_note
                elif not in_sef:
                    new_dc["girsa_variant_note_he"] = (
                        f"במאמר מודגש הדיוק המילולי \"{phrase}\", ואילו בנוסח הסטנדרטי לא נמצא ביטוי זה בלשונו."
                    )
                if new_dc != old_dc:
                    cit["diyuk_check"] = new_dc
                    changed = True
            continue

        if has_cue and avail:
            phrase = _extract_focus_diyuk_phrase(cit, window)
            if not phrase or len(phrase.strip()) < 3:
                continue
            in_sef = _phrase_in_canonical(phrase, excerpt)
            dc_obj: dict[str, Any] = {
                "has_verbal_diyuk": True,
                "diyuk_phrase_he": phrase,
                "diyuk_phrase_in_sefaria": in_sef,
            }
            if not in_sef:
                dc_obj["girsa_variant_note_he"] = (
                    f"במאמר מודגש הדיוק המילולי \"{phrase}\", ואילו בנוסח הסטנדרטי לא נמצא ביטוי זה בלשונו."
                )
            cit["diyuk_check"] = dc_obj
            changed = True

    return changed


def process_shard_chains_and_diyuk(doc: dict[str, Any]) -> bool:
    """Apply all deterministic citation refinements to one Maamar shard in canonical order."""
    ch1 = deduplicate_same_segment_citations(doc)
    ch2 = resync_opening_catalyst(doc)
    ch3 = link_citation_chains(doc)
    ch4 = run_semantic_diyuk_check(doc)
    return ch1 or ch2 or ch3 or ch4
