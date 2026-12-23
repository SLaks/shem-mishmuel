#!/usr/bin/env python3
"""
Extract all vague/unspecific source attributions across the Shem MiShmuel corpus
(e.g., חכמי האמת, בספרים, בספה"ק, בכתבי האר"י / האריז"ל, המקובלים, המפרשים,
קושית הראשונים/האחרונים) into `local_db/vague_refs_inventory.json`.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import sys

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk, load_effective_pattern_set_from_disk
from smlib.collective_motifs import (
    classify_cue_family,
    classify_cue_multiplicity,
    cluster_vague_items_into_motifs,
    compile_vague_cue_pattern,
    discover_candidate_collective_cues,
    extract_base_locus_ref,
    load_motif_registry,
)
from smlib.hebrew_norm import strip_proclitic_prefix
from smlib.io import atomic_write_json
from smlib.schemas import resolve_run_scope

DATA_DIR = ROOT / "data" / "maamarim"
OUT_PATH = ROOT / "local_db" / "vague_refs_inventory.json"


# Strictly prefix-free canonical stems for trailing dangling-token trimming.
# Safe proclitic variants (`ו`/`ש` + stem, plus `ו`+`את`/`דוק`, `ל`+`אמר`) are matched dynamically.
def _get_vague_dangling_ends(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("vague_dangling_ends", learning_path=learning_path)


DANGLING_ENDS: frozenset[str] = _get_vague_dangling_ends()
_DANGLING_CONJ_STEMS = frozenset({"אמר", "אמרו", "לא", "כי", "רבי", "הי", "לכך", "הוא", "היא"})
_DANGLING_VAV_ONLY_STEMS = frozenset({"את", "דוק"})


def _is_dangling_end_token(clean_tok: str) -> bool:
    if clean_tok in _get_vague_dangling_ends():
        return True
    res = strip_proclitic_prefix(clean_tok, _DANGLING_CONJ_STEMS)
    if res is not None and res[0] in ("ו", "ש") and res[1] in _DANGLING_CONJ_STEMS:
        return True
    res_vav = strip_proclitic_prefix(clean_tok, _DANGLING_VAV_ONLY_STEMS)
    if res_vav is not None and res_vav[0] == "ו" and res_vav[1] in _DANGLING_VAV_ONLY_STEMS:
        return True
    return clean_tok == "לאמר"


_VAGUE_CUE_RE_CACHE: re.Pattern[str] | None = None


def get_vague_cue_pattern(learning_path: Path | None = None) -> re.Pattern[str]:
    """Compile vague-cue regex lazily (avoiding import-time disk reads of `pipeline_learning.json`)."""
    global _VAGUE_CUE_RE_CACHE
    if learning_path is not None:
        return compile_vague_cue_pattern(AdaptiveLearningStore.load(learning_path))
    if _VAGUE_CUE_RE_CACHE is None:
        _VAGUE_CUE_RE_CACHE = compile_vague_cue_pattern(AdaptiveLearningStore.load())
    return _VAGUE_CUE_RE_CACHE


def __getattr__(name: str) -> Any:
    if name == "VAGUE_CUE_RE":
        return get_vague_cue_pattern()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


LEAD_BACKTRACK_RE = re.compile(
    r"(?:עפ[\"״]י|כמ[\"״]ש|עפי[\"״]מ|ובא\s+הפי[\"׳]|והדבר\s+ידוע|וכי?דוע|כמו\s+ש?כתב[וה]?|"
    r"דאיתא|איתא|וכתב[וה]?|שפירשו|ופירשו|ש?דחקו)\s+$"
)

TRAILING_CUE_RE = re.compile(
    r"^(?:\s+(?:ז[\"״]ל|עכת?[\"״]ד|עכ[\"״]ל|ובזוה[\"״]ק|ובמדרש|ובספה[\"״]ק|ובספרים|ובכתבי\s+האר[\"״]י))*\s*(?:[.,:\]\)]|אך\b)"
)

PRE_INTRO_ONLY_RE = re.compile(r"^\s*(?:ו?הדבר\s+ידוע|ו?עוד\s+הדבר\s+ידוע|כידוע)\s*$")


def _get_stop_break_re(learning_path: Path | None = None) -> re.Pattern[str]:
    cue_rx = load_compiled_adaptive_regex_from_disk(
        "vague_stop_break_cues",
        prefix_expr=r"\s+",
        suffix_expr=r"\b",
        learning_path=learning_path,
    )
    return re.compile(rf"[,;:\]\)]|{cue_rx.pattern}")


STOP_BREAK_RE = _get_stop_break_re()


def compute_clause_anchor(raw: str, cue_start: int, cue_end: int) -> tuple[int, int, str]:
    """
    Compute a clean clause-bounded anchor capturing the vague cue and its attributed thesis
    (handling both forward cues like `איתא בספרים ד...` and trailing cues like `...כידוע בכתבי האריז"ל:`).
    """
    cs = cue_start
    ce = cue_end

    # Check if this is a trailing cue right before comma/period/colon/closing bracket
    tail = raw[cue_end:]
    prev_slice = raw[:cue_start]
    m_prev_all = list(re.finditer(r"[,:\[\(\n]", prev_slice))
    # Skip an immediately adjacent delimiter right before a trailing cue (`..., כדאיתא בספה"ק,`)
    while m_prev_all and len(re.sub(r"\s+", "", prev_slice[m_prev_all[-1].end() :])) < 12:
        m_prev_all.pop()
    prev_seg = prev_slice[m_prev_all[-1].end() :] if m_prev_all else prev_slice[-90:]
    is_trailing = (
        bool(TRAILING_CUE_RE.match(tail))
        and not re.match(r"^\s*[,:]\s*(?:וז[\"״]ל|המחלק|כי\b)", tail)
        and not PRE_INTRO_ONLY_RE.match(prev_seg)
    )

    if is_trailing:
        # Walk backwards to previous comma/colon/open bracket to capture the thesis BEFORE the cue!
        if m_prev_all:
            cs = max(m_prev_all[-1].end(), cue_start - 135)
        else:
            cs = max(0, cue_start - 110)
        m_trail_end = re.match(
            r"^(?:\s+(?:ז[\"״]ל|עכת?[\"״]ד|עכ[\"״]ל|ובזוה[\"״]ק|ובמדרש|ובספה[\"״]ק|ובספרים|ובכתבי\s+האר[\"״]י))*",
            tail,
        )
        ce = cue_end + (m_trail_end.end() if m_trail_end else 0)
    else:
        # Include short preposition before cue (e.g. עפ"י / כידוע / כמו שכתבו / ודחקו)
        prefix_slice = raw[max(0, cs - 22) : cs]
        m_lead = LEAD_BACKTRACK_RE.search(prefix_slice)
        if m_lead:
            cs -= len(m_lead.group(0))

        # Walk forward across the attributed clause
        search_pos = 0
        # Handle "ד"ה ולמה, וז"ל ..." or "המחלק ... כתב ..." parenthetical comma
        m_vzl = re.match(r"^[^,;:\]\)]{0,45},\s*(?:וז[\"״]ל|המחלק[^,]{1,40},)\s*", tail)
        if m_vzl:
            search_pos = m_vzl.end()
        elif re.match(r"^\s*[,:]\s*(?:וז[\"״]ל)?", tail) and tail.lstrip()[:1] in (",", ":"):
            m_comma = re.match(r"^\s*[,:]\s*(?:וז[\"״]ל\s*)?", tail)
            if m_comma:
                search_pos = m_comma.end()

        m_brk = _get_stop_break_re().search(tail, search_pos)
        if m_brk:
            pos = m_brk.start()
            if pos < 18:
                m_next = _get_stop_break_re().search(tail, m_brk.end())
                if m_next and m_next.start() <= 165:
                    pos = m_next.start()
            ce = cue_end + pos
        else:
            ce = len(raw)

    # Cap max anchor span to ~180 chars cleanly (keep rightmost if trailing, leftmost if forward)
    if ce - cs > 180:
        if is_trailing:
            cs = ce - 165
            sp_pos = raw.find(" ", cs, cue_start)
            if sp_pos != -1:
                cs = sp_pos + 1
        else:
            cut_slice = raw[cs : cs + 180]
            comma_pos = cut_slice.rfind(",")
            if comma_pos >= 55:
                ce = cs + comma_pos
            else:
                sp_pos = cut_slice.rfind(" ")
                if sp_pos > 25:
                    ce = cs + sp_pos

    while ce > cs and raw[ce - 1] in " \t\n,.;:-(":
        ce -= 1
    while ce > cs and raw[cs] in " \t\n,.;:-(":
        cs += 1

    # Strip any trailing dangling word (reporting verbs, bare prepositions, conjunctions)
    while ce > cs:
        toks = raw[cs:ce].split()
        if len(toks) <= 2:
            break
        last_tok = toks[-1]
        last_clean = re.sub(r"[^\u05D0-\u05EA]", "", last_tok)
        prev_clean = re.sub(r"[^\u05D0-\u05EA]", "", toks[-2]) if len(toks) >= 2 else ""
        if last_clean == "מה" and prev_clean in ("כח", "ה"):
            break
        if _is_dangling_end_token(last_clean) and last_clean not in ("ש", "ד") and last_tok not in ('ע"ז', 'ג"כ'):
            # Note: allow acronyms except וכו'/וגו'/עכ"ד/ע"ש
            if not any(q in last_tok for q in ('"', "״", "'", "׳")) or last_clean in ("וכו", "וגו"):
                ce = cs + raw[cs:ce].rfind(last_tok)
                while ce > cs and raw[ce - 1] in " \t\n,.;:-":
                    ce -= 1
                continue
        break

    # Align cleanly to whole-token boundaries
    while cs > 0 and raw[cs - 1] not in " \t\n([,\"'":
        cs -= 1
    while ce < len(raw) and raw[ce] not in ' \t\n.,;:!?)]}"':
        ce += 1
    while ce > cs and raw[ce - 1] in " \t\n,.;:-[":
        ce -= 1

    return cs, ce, raw[cs:ce]


def allocate_unique_vague_id(
    mid: str,
    s_idx: int,
    matched_cit: dict[str, Any] | None,
    *,
    base_seq: int,
    seen_vague_ids: set[str],
    existing_shard_vids: set[str],
    emitted_existing_cids: set[str],
) -> str | None:
    """Allocate a globally unique `vague_id`, skipping duplicate re-emissions of one existing citation."""
    if matched_cit is not None:
        cid = str(matched_cit.get("citation_id") or "")
        if cid:
            if cid in emitted_existing_cids:
                return None
            if cid.startswith("cit-vag-"):
                cand_vid = cid.removeprefix("cit-")
                if cand_vid not in seen_vague_ids:
                    emitted_existing_cids.add(cid)
                    seen_vague_ids.add(cand_vid)
                    return cand_vid
            emitted_existing_cids.add(cid)
    seq = max(1, int(base_seq))
    while True:
        vid = f"vag-{mid}-{s_idx:02d}-{seq:03d}"
        if vid not in seen_vague_ids and vid not in existing_shard_vids:
            seen_vague_ids.add(vid)
            return vid
        seq += 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract vague source attributions across Shem MiShmuel shards.")
    ap.add_argument(
        "--run-dir",
        default=None,
        help="Run directory (writes <run-dir>/vague_refs_inventory.json and scopes via deterministic_packets.json / range_plan.json)",
    )
    ap.add_argument(
        "--sections", default=None, help="Optional comma-separated section_id filter (e.g. vayeshev,chanukah)"
    )
    ap.add_argument("--out", default=None, help="Explicit output JSON path override")
    args = ap.parse_args()

    lrn_store = AdaptiveLearningStore.load()
    cue_rx = compile_vague_cue_pattern(lrn_store)
    registry_doc = load_motif_registry()

    run_dir = Path(args.run_dir) if args.run_dir else None
    out_path = Path(args.out) if args.out else (run_dir / "vague_refs_inventory.json" if run_dir else OUT_PATH)

    target_mids: set[str] | None = None
    target_secs: set[str] | None = None
    if args.sections:
        target_secs = {s.strip().lower() for s in args.sections.split(",") if s.strip()}
    elif run_dir:
        scope = resolve_run_scope(run_dir, DATA_DIR)
        if scope.maamar_ids:
            target_mids = set(scope.maamar_ids)
        elif scope.section_ids:
            target_secs = {s.lower() for s in scope.section_ids}

    shards = sorted(DATA_DIR.rglob("*.json"))
    scanned_shards = 0
    scanned_mids: list[str] = []
    scanned_docs: list[dict[str, Any]] = []
    raw_hits = 0
    already_resolved = []
    items: list[dict[str, Any]] = []
    seen_vague_ids: set[str] = set()
    family_counts = Counter()

    for sf in shards:
        doc = json.loads(sf.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        sec_id = doc["section_id"]
        if target_mids is not None and mid not in target_mids:
            continue
        if target_secs is not None and sec_id.lower() not in target_secs:
            continue
        scanned_shards += 1
        scanned_mids.append(mid)
        scanned_docs.append(doc)
        resolved_cits = [c for c in doc.get("citations", []) if c.get("attribution_note_he")]
        existing_shard_vids = {
            str(c.get("citation_id", "")).removeprefix("cit-")
            for c in doc.get("citations", [])
            if str(c.get("citation_id", "")).startswith("cit-vag-")
        }
        emitted_existing_cids: set[str] = set()
        cits_by_seg: dict[int, list[dict[str, Any]]] = {}
        for c in resolved_cits:
            cits_by_seg.setdefault(c["seg_index"], []).append(c)

        for seg in doc["segments"]:
            s_idx = seg["seg_index"]
            raw = seg["source_raw"]
            seen_spans: list[tuple[int, int]] = []

            for m in cue_rx.finditer(raw):
                cue_s, cue_e = m.start(), m.end()
                if any(cue_s < se and ss < cue_e for ss, se in seen_spans):
                    continue
                seen_spans.append((cue_s, cue_e))
                raw_hits += 1
                cue_txt = m.group(0)

                cs, ce, exact = compute_clause_anchor(raw, cue_s, cue_e)
                fam = classify_cue_family(cue_txt)
                mult = classify_cue_multiplicity(cue_txt, fam)
                seg_resolved = cits_by_seg.get(s_idx, [])
                matched_cit = next(
                    (
                        c
                        for c in seg_resolved
                        if c["source_anchor"]["char_start"] <= cue_s and cue_e <= c["source_anchor"]["char_end"]
                    ),
                    None,
                )
                if matched_cit is not None:
                    matched_existing = f"{matched_cit['citation_id']} -> {matched_cit['sefaria_ref']}"
                    already_resolved.append(
                        {"maamar_id": mid, "seg_index": s_idx, "cue": cue_txt, "existing": matched_existing}
                    )
                    if not (mult == "collective_plural" and not matched_cit.get("motif_id")):
                        continue

                vid = allocate_unique_vague_id(
                    mid,
                    s_idx,
                    matched_cit,
                    base_seq=len(items) + 1,
                    seen_vague_ids=seen_vague_ids,
                    existing_shard_vids=existing_shard_vids,
                    emitted_existing_cids=emitted_existing_cids,
                )
                if vid is None:
                    continue

                base_ref, base_he = extract_base_locus_ref(doc, s_idx, cue_s, cue_e)
                family_counts[fam] += 1
                ctx_s = max(0, min(cs, cue_s) - 45)
                ctx_e = min(len(raw), max(ce + 60, cue_e + 180))
                item_obj: dict[str, Any] = {
                    "vague_id": vid,
                    "maamar_id": mid,
                    "section_id": sec_id,
                    "seg_index": s_idx,
                    "shard_path": str(sf.relative_to(ROOT)).replace("\\", "/"),
                    "cue": cue_txt,
                    "cue_family": fam,
                    "cue_multiplicity": mult,
                    "base_locus_ref": base_ref,
                    "base_locus_he": base_he,
                    "cue_char_start": cue_s,
                    "cue_char_end": cue_e,
                    "source_anchor": {
                        "char_start": cs,
                        "char_end": ce,
                        "exact_text": exact,
                    },
                    "context_he": raw[ctx_s:ctx_e],
                    "step_he": seg.get("step_he", ""),
                }
                if matched_cit is not None:
                    item_obj["existing_citation_id"] = matched_cit["citation_id"]
                    item_obj["existing_sefaria_ref"] = matched_cit.get("sefaria_ref", "")
                items.append(item_obj)

    motif_groups = cluster_vague_items_into_motifs(items, registry_doc=registry_doc)
    discovered_cues = discover_candidate_collective_cues(scanned_docs, store=lrn_store, min_count=2)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "total_shards_scanned": scanned_shards,
        "target_maamar_ids": sorted(scanned_mids),
        "raw_cue_matches": raw_hits,
        "already_resolved_count": len(already_resolved),
        "already_resolved": already_resolved,
        "unresolved_vague_count": len(items),
        "unique_motif_groups": len(motif_groups),
        "motif_groups": motif_groups,
        "discovered_cue_candidates": discovered_cues[:25],
        "counts_by_family": dict(family_counts),
        "items": items,
    }
    atomic_write_json(out_path, payload)
    print(
        f"Scanned {scanned_shards} shards: {raw_hits} vague cues -> {len(already_resolved)} already resolved, {len(items)} to resolve -> {out_path}"
    )
    print("By family:", dict(family_counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
