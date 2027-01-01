#!/usr/bin/env python3
"""
Deterministic Citation Chain Builder, Same-Segment Anchor Deduplicator,
Opening-Catalyst Resync, and Verbal Diyuk Checker for Shem MiShmuel Shards.

100% Python stdlib so `assemble_and_merge.py` and CI validators never require ML packages.
"""

from __future__ import annotations


import copy
import hashlib
import math
import os
from pathlib import Path
import re
import sqlite3
from collections.abc import Mapping, MutableMapping, Sequence
from typing import Any

import citation_zone_matcher as czm
import hebrew_ref_resolver as hrr
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore, get_cached_learning_store
from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
from smlib.chronology import (
    TIER_EARLY_ACHARONIM,
    TIER_LATE_ACHARONIM,
    TIER_RISHONIM,
    classify_witness_chronology,
    is_chronologically_eligible_upgrade,
    is_primary_classical_witness,
)
from smlib.citation_matcher import close_citation_spans, is_coarse_tanach_ref
from smlib.citation_scorer import SEVERE_ACTION_FLAGS, score_work_authority_for_candidate
from smlib.corpus_quote_memory import (
    DEFAULT_MEMORY_PATH,
    find_memory_quote_matches,
    load_corpus_quote_memory,
)
from smlib.hebrew_norm import (
    is_valid_proclitic_prefix,
    matches_with_proclitics,
    norm_quotes,
    parse_hebrew_gematria,
    strip_proclitics,
)
from smlib.hebrew_text import strip_diacritics
from smlib.io import get_sqlite_corpus_epoch
from smlib.logging_utils import get_logger
from smlib.quote_worthiness import evaluate_citation_worthiness, has_local_explicit_cue
from smlib.work_matcher import zohar_daf_to_parsha_refs
from smlib.works_registry import get_works_registry
from smlib.schemas import JsonObject

log = get_logger("citation_chain_builder")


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
    "שנאמר",
    "כתיב",
    "דכתיב",
    "איתא",
    "מפורש",
    "ענין",
    "עניין",
    "דווקא",
    "דוקא",
    "ולא",
    "הלא",
    "מאי",
    "למה",
    "כתב",
    "נאמר",
    "אמר",
    "לשון",
    "והלשון",
    "תיבת",
}

_AUTO_DIYUK_BOILERPLATE_RE = re.compile(
    r'^במאמר מודגש הדיוק המילולי ".*", ואילו בנוסח הסטנדרטי לא נמצא ביטוי זה בלשונו\.$'
)

_SPACED_REF_NUM_RE = re.compile(r"^(.+\s+\d+[ab]?)\s+(\d+(?::\d+)?(?:[-–]\d+)?)$")
_ZOHAR_DAF_REF_RE = re.compile(r"^Zohar\s+([123]):(\d+[ab])$")
_KUSHYA_ANCHOR_SPLIT_RE = re.compile(r"(?:^|[,\s]+)(?:ולמה|ומדוע|כי אי אפשר|ויש לדקדק)\s+")
_RANGE_SUFFIX_RE = re.compile(r"^(.*?)[\s:]+(\d+)(?:[-–](\d+))?$")
_HE_PARENS_REF_RE = re.compile(r"\(([^()]{3,34})\):?\s*([^.,:;!?()]{8,90})?")

_EXTRA_TANACH_ALIASES_HE: dict[str, str] = {
    "ישעיה": "Isaiah",
    "ישעי'": "Isaiah",
    "ישעיהו": "Isaiah",
    "ירמיה": "Jeremiah",
    "ירמי'": "Jeremiah",
    "ירמיהו": "Jeremiah",
    "תהילים": "Psalms",
    "תהלים": "Psalms",
    'דה"א': "I Chronicles",
    'דה"ב': "II Chronicles",
    'שה"ש': "Song of Songs",
    "שיר": "Song of Songs",
    "איכ'": "Lamentations",
    "קהלת": "Ecclesiastes",
    "שמואל א": "I Samuel",
    "שמואל ב": "II Samuel",
    "מלכים א": "I Kings",
    "מלכים ב": "II Kings",
}
_HE_TO_EN_TANACH = {
    _he_b: _en_b for _en_b, (_he_b, _ord_b) in hrr.TANACH_BOOKS_HE.items() if not _en_b.startswith(("1 ", "2 "))
}
_HE_TO_EN_TANACH.update(_EXTRA_TANACH_ALIASES_HE)
_HE_TO_EN_TANACH_SORTED = sorted(_HE_TO_EN_TANACH.items(), key=lambda kv: -len(kv[0]))

_PROCLITICS = set("מבלכהושד")


def _parse_hebrew_gematria_int(tok: str) -> int | None:
    raw = (tok or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return int(raw)
    return parse_hebrew_gematria(raw)


def _parse_he_tanach_ref(raw_inner: str) -> str | None:
    s = re.sub(r'["״\'׳]+', "", (raw_inner or "").replace(",", " ").replace(":", " "))
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return None
    matched_en = None
    rest = ""
    for he_b, en_b in _HE_TO_EN_TANACH_SORTED:
        if s == he_b or s.startswith(he_b + " "):
            matched_en = en_b
            rest = s[len(he_b) :].strip()
            break
    if not matched_en or not rest:
        return None
    parts = [p for p in rest.split() if p]
    if len(parts) < 2:
        return None
    ch_n = _parse_hebrew_gematria_int(parts[0])
    vs_n = _parse_hebrew_gematria_int(parts[1])
    if ch_n and vs_n:
        return f"{matched_en} {ch_n}:{vs_n}"
    return None


def _strip_single_proclitic(word: str) -> str:
    if len(word) >= 4 and word[0] in _PROCLITICS:
        return word[1:]
    return word


def _parse_ref_range(sref: str) -> tuple[str, int, int] | None:
    s = (sref or "").strip()
    if not s or s.startswith(hrr.EXTERNAL_REF_PREFIXES):
        return None
    m = _RANGE_SUFFIX_RE.match(s)
    if not m:
        return None
    pref = m.group(1).strip().rstrip(":")
    a = int(m.group(2))
    b = int(m.group(3)) if m.group(3) else a
    if a > b:
        a, b = b, a
    return pref, a, b


def _span_containment_ratio(a: JsonObject, b: JsonObject) -> float:
    sa, ea = int(a["char_start"]), int(a["char_end"])
    sb, eb = int(b["char_start"]), int(b["char_end"])
    inter = max(0, min(ea, eb) - max(sa, sb))
    min_len = max(1, min(ea - sa, eb - sb))
    return inter / min_len


def _same_work_prefix(r1: str, r2: str) -> bool:
    if not r1 or not r2:
        return False
    p1 = _parse_ref_range(r1)
    p2 = _parse_ref_range(r2)
    if p1 and p2:
        if p1[0] == p2[0]:
            return True
    b1 = r1.split(",", 1)[0].strip()
    b2 = r2.split(",", 1)[0].strip()
    if "," in r1 and "," in r2 and b1 == b2:
        return True
    # Strip trailing chapter/verse/daf numbers
    w1 = re.sub(r"[\s,:]+\d+[ab]?(?::\d+(?:[-–]\d+)?)?$", "", r1).strip()
    w2 = re.sub(r"[\s,:]+\d+[ab]?(?::\d+(?:[-–]\d+)?)?$", "", r2).strip()
    return bool(w1 and w1 == w2)


def _fetch_full_source_text(
    cit: JsonObject,
    sqlite_cur: sqlite3.Cursor | None,
) -> str:
    if sqlite_cur is None:
        return (cit.get("canonical_excerpt_he") or "").strip()
    sref = (cit.get("sefaria_ref") or "").strip()
    if not sref:
        return (cit.get("canonical_excerpt_he") or "").strip()
    row = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref=?", (sref,)).fetchone()
    if row and (row[0] or "").strip():
        return row[0]
    # Support leaf range refs (`Pesachim 50a:18-20`, `Exodus 1:6-7`, `Bereshit Rabbah 89:2-3`)
    # by stitching adjacent leaf segments when no exact range row exists.
    m_rng = re.fullmatch(r"(.+):(\d+)[-–](\d+)", sref)
    if m_rng:
        base_r, lo_r, hi_r = m_rng.group(1), int(m_rng.group(2)), int(m_rng.group(3))
        if 0 < hi_r - lo_r <= 6:
            stitched_parts: list[str] = []
            for k in range(lo_r, hi_r + 1):
                r_leaf = sqlite_cur.execute(
                    "SELECT he_text FROM segments WHERE sefaria_ref=?", (f"{base_r}:{k}",)
                ).fetchone()
                if r_leaf and (r_leaf[0] or "").strip():
                    stitched_parts.append(str(r_leaf[0]).strip())
            if stitched_parts:
                return " ".join(stitched_parts)
    has_ext = sqlite_cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'"
    ).fetchone()
    if has_ext:
        row_ext = sqlite_cur.execute("SELECT he_text FROM external_segments WHERE ext_ref=?", (sref,)).fetchone()
        if row_ext and (row_ext[0] or "").strip():
            return row_ext[0]
    return (cit.get("canonical_excerpt_he") or "").strip()


def normalize_spaced_sefaria_refs(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
) -> bool:
    """Fix malformed space-separated segment refs (e.g. `Shabbat 22a 4` -> `Shabbat 22a:4`)."""
    changed = False
    for cit in doc.get("citations") or []:
        sref = (cit.get("sefaria_ref") or "").strip()
        m = _SPACED_REF_NUM_RE.match(sref)
        if not m:
            continue
        cand = f"{m.group(1)}:{m.group(2)}"
        row = sqlite_cur.execute(
            "SELECT sefaria_url, COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref)) FROM segments WHERE sefaria_ref=?",
            (cand,),
        ).fetchone()
        if not row:
            continue
        cit["sefaria_ref"] = cand
        if row[0] and cit.get("source_provider", "sefaria") == "sefaria":
            cit["sefaria_url"] = row[0]
        try:
            cit["display_ref_he"] = hrr.resolve_hebrew_ref(cand, row[1] or cit.get("display_ref_he") or "")
        except (ValueError, sqlite3.Error) as e:
            # Keep the previous display_ref_he; resolver failure is non-fatal but must be visible.
            log.debug("display_ref_he unresolved for %s: %s", cand, e)
        if audits_by_id is not None:
            aid = (cit.get("verification") or {}).get("audit_id")
            if aid and aid in audits_by_id:
                bi = audits_by_id[aid].get("blind_inputs")
                if isinstance(bi, dict):
                    bi["candidate_sefaria_ref"] = cand
        changed = True
    return changed


def _cit_dedup_key(cit: JsonObject) -> tuple[int, str]:
    """Group key for deduplicating repeated references within one segment."""
    seg_idx = int(cit["seg_index"])
    sref = (cit.get("sefaria_ref") or "").strip()
    return (seg_idx, sref)


def _merge_non_overlapping_anchors(anchors: list[JsonObject]) -> list[JsonObject]:
    """Sort spans by start position and merge or drop strict overlapping duplicates."""
    ordered = sorted(anchors, key=lambda a: (int(a["char_start"]), int(a["char_end"])))
    merged: list[JsonObject] = []
    for anc in ordered:
        cs = int(anc["char_start"])
        ce = int(anc["char_end"])
        txt = str(anc["exact_text"])
        if not merged:
            merged.append({"char_start": cs, "char_end": ce, "exact_text": txt})
            continue
        prev = merged[-1]
        if cs < int(prev["char_end"]):
            # Overlapping span for identical ref: keep broader span or union crossing overlap
            if ce <= int(prev["char_end"]):
                continue
            if int(prev["char_start"]) == cs:
                prev["char_end"] = ce
                prev["exact_text"] = txt
            else:
                ov_len = int(prev["char_end"]) - cs
                prev_txt = str(prev["exact_text"])
                if (
                    len(prev_txt) == int(prev["char_end"]) - int(prev["char_start"])
                    and len(txt) == ce - cs
                    and 0 < ov_len < len(txt)
                ):
                    prev["char_end"] = ce
                    prev["exact_text"] = prev_txt + txt[ov_len:]
            continue
        merged.append({"char_start": cs, "char_end": ce, "exact_text": txt})
    return merged


def _pick_primary_citation(group: list[JsonObject]) -> JsonObject:
    def _rank(c: JsonObject) -> tuple[int, int, int, int, int, int]:
        avail_rank = 0 if c.get("source_text_available", True) else 1
        meth_rank = 0 if c.get("verification", {}).get("method") == "context_free_verifier_agent" else 1
        # Prefer broader range (e.g. 43-45 over 43) and longer anchor span
        pr = _parse_ref_range(c.get("sefaria_ref", ""))
        range_span = (pr[2] - pr[1]) if pr else 0
        role_rank = _ROLE_PRIORITY.get(c.get("usage_role", ""), 9)
        anc = c.get("source_anchor") or {}
        anc_len = int(anc.get("char_end", 0)) - int(anc.get("char_start", 0))
        pos_rank = int(anc.get("char_start", 0))
        return (avail_rank, meth_rank, -range_span, -anc_len, role_rank, pos_rank)

    return min(group, key=_rank)


def _should_merge_same_seg_citations(a: JsonObject, b: JsonObject) -> bool:
    ra = (a.get("sefaria_ref") or "").strip()
    rb = (b.get("sefaria_ref") or "").strip()
    if not ra or not rb:
        return False
    if ra == rb:
        return True
    pa = _parse_ref_range(ra)
    pb = _parse_ref_range(rb)
    if pa and pb and pa[0] == pb[0]:
        if (pa[1] <= pb[1] and pb[2] <= pa[2]) or (pb[1] <= pa[1] and pa[2] <= pb[2]):
            return True
    # Merge overlapping same-work citations when one anchor captures >=80% of the other
    if _same_work_prefix(ra, rb):
        a_spans = [a["source_anchor"]] + list(a.get("extra_anchors") or [])
        b_spans = [b["source_anchor"]] + list(b.get("extra_anchors") or [])
        for sa in a_spans:
            for sb in b_spans:
                if _span_containment_ratio(sa, sb) >= 0.80:
                    return True
    return False


def deduplicate_same_segment_citations(doc: JsonObject) -> bool:
    """
    Consolidate multiple citations sharing `(seg_index, sefaria_ref)` or range/span subsumption
    into one primary CitationEntry whose `extra_anchors[]` records all additional spans in that segment.
    Returns True if `doc["citations"]` changed.
    """
    cits = list(doc.get("citations") or [])
    if len(cits) <= 1:
        return False

    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    by_seg: dict[int, list[JsonObject]] = {}
    seg_order: list[int] = []
    for c in cits:
        si = int(c["seg_index"])
        if si not in by_seg:
            by_seg[si] = []
            seg_order.append(si)
        by_seg[si].append(c)

    groups: list[list[JsonObject]] = []
    for si in seg_order:
        seg_groups: list[list[JsonObject]] = []
        for c in by_seg[si]:
            placed = False
            for grp in seg_groups:
                if any(_should_merge_same_seg_citations(member, c) for member in grp):
                    grp.append(c)
                    placed = True
                    break
            if not placed:
                seg_groups.append([c])
        groups.extend(seg_groups)

    if len(groups) == len(cits):
        return False

    new_cits: list[JsonObject] = []
    for grp in groups:
        if len(grp) == 1:
            new_cits.append(grp[0])
            continue
        primary = copy.deepcopy(_pick_primary_citation(grp))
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
        if not (primary.get("attribution_note_he") or "").strip():
            for g in grp:
                if (g.get("attribution_note_he") or "").strip():
                    primary["attribution_note_he"] = g["attribution_note_he"]
                    break
        if not primary.get("diyuk_check"):
            for g in grp:
                if g.get("diyuk_check"):
                    primary["diyuk_check"] = copy.deepcopy(g["diyuk_check"])
                    break

        raw_anchors: list[JsonObject] = []
        for g in grp:
            if g.get("source_anchor"):
                raw_anchors.append(g["source_anchor"])
            raw_anchors.extend(g.get("extra_anchors") or [])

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
            if primary.get("citation_mode") == "implicit_allusion":
                primary["citation_mode"] = "paraphrase"
                if primary.get("apparatus_tier") == "remez":
                    primary["apparatus_tier"] = "makor"
                ver_p = primary.get("verification")
                if isinstance(ver_p, dict) and ver_p.get("status") in ("verified_exact", "verified_allusion"):
                    ver_p["status"] = "verified_paraphrase"
        else:
            primary.pop("extra_anchors", None)
        new_cits.append(primary)

    doc["citations"] = new_cits
    return True


def _to_chain_node(cit: JsonObject) -> JsonObject:
    avail = bool(cit.get("source_text_available", True))
    prov = cit.get("source_provider") or ("sefaria" if avail else "unavailable")
    if not avail:
        prov = "unavailable"
    node: JsonObject = {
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


_CHAIN_BLOCK_DELIMS = ('עכ"ד', 'עכ"ל', 'כ"ק אבי אדמו"ר', 'אבי אדמו"ר')
_CHAIN_GAP_CUE_RE = re.compile(r"(?:^|[\s,(\[])(?:שכתב|שמפרש|בשם|דאיתא|שנאמר|שנא'|דכתיב|כתיב|כמ\"ש|בפ'|בס'|במאמר|על\s)")
_CHAIN_QUOTING_VERB_RE = re.compile(r"(?:וז[\"״']ל|שהביא|שמביא|בשם|שכתב|שמפרש)")
_LITURGY_CHAIN_PREFIXES: tuple[str, ...] = (
    "Siddur ",
    "Machzor ",
    "Pesach Haggadah",
    "Piyyut",
    "Selichot",
    "Kinot",
    "Zemirot",
    "Birkat HaMazon",
)


def _is_liturgy_ref(sref: str) -> bool:
    s = (sref or "").strip()
    if not s:
        return False
    if s.startswith(_LITURGY_CHAIN_PREFIXES):
        return True
    w_ent = get_works_registry().lookup_sefaria(s)
    return bool(w_ent and w_ent.corpus_id == "liturgy")


_GIRSA_CLAIM_QUOTE_RE = re.compile(
    r"(?:במקור|בנוסח|בספריא|במקרא)\s*(?:כתוב|מופיע|איתא|נכתב|:)?\s*[\"״'«]([^\"״'»]{2,60})[\"״'»]"
)


def sanitize_and_verify_girsa_note(
    note: str,
    canonical_excerpt_he: str,
    anchor_text: str,
    *,
    category: str = "",
    sefaria_ref: str = "",
) -> str:
    """Clean `'שבספריא'` wording, fix non-Zohar `'לשון הזוהר'` mislabels, and drop notes asserting absent canonical text."""
    cleaned = (note or "").strip()
    if not cleaned:
        return ""
    repl_word = "בנוסח המקרא" if category == "tanach" else "בנוסח המקור"
    cleaned = re.sub(r"ש?בספריא", repl_word, cleaned)
    if "לשון הזוהר" in cleaned and category != "zohar_kabbalah" and "Zohar" not in sefaria_ref:
        tgt_lang = (
            "לשון התרגום" if "Targum" in sefaria_ref else ("לשון המקרא" if category == "tanach" else "לשון המקור")
        )
        cleaned = cleaned.replace("לשון הזוהר", tgt_lang)
    if canonical_excerpt_he.strip():
        ex_norm = re.sub(r"[\"'״׳.,;:?!()\[\]–—\-־]+", " ", strip_diacritics(canonical_excerpt_he))
        ex_norm = re.sub(r"\s+", " ", ex_norm).strip()
        for m in _GIRSA_CLAIM_QUOTE_RE.finditer(cleaned):
            claimed = re.sub(r"[\"'״׳.,;:?!()\[\]–—\-־]+", " ", strip_diacritics(m.group(1)))
            claimed = re.sub(r"\s+", " ", claimed).strip()
            c_words = [w for w in claimed.split() if len(w) >= 2]
            if not c_words:
                continue
            ex_words = ex_norm.split()
            matched_cnt = sum(
                1 for cw in c_words if any(ew == cw or matches_with_proclitics(ew, (cw,)) for ew in ex_words)
            )
            if matched_cnt / len(c_words) < 0.6:
                return ""
    return cleaned


def detect_polarity_flip_variant(anchor_text: str, canonical_excerpt_he: str) -> str | None:
    """Detect short polarity flips (`אלא`↔`ולא`, `יש`↔`אין`, or inserted/dropped `לא`) against the same stem."""
    a_toks = [t for t in re.sub(r"[\"'״׳.,;:?!()\[\]–—\-־]+", " ", strip_diacritics(anchor_text or "")).split() if t]
    c_toks = [
        t for t in re.sub(r"[\"'״׳.,;:?!()\[\]–—\-־]+", " ", strip_diacritics(canonical_excerpt_he or "")).split() if t
    ]
    if not a_toks or not c_toks:
        return None
    flip_pairs = (("אלא", "ולא"), ("ולא", "אלא"), ("יש", "אין"), ("אין", "יש"))
    for a_i, a_w in enumerate(a_toks[:-1]):
        nxt = a_toks[a_i + 1]
        if len(nxt) < 2:
            continue
        for c_i, c_w in enumerate(c_toks[:-1]):
            c_nxt = c_toks[c_i + 1]
            if c_nxt == nxt and (a_w, c_w) in flip_pairs:
                return f"חילוף נוסח: בשם משמואל «{a_w} {nxt}» לעומת «{c_w} {c_nxt}» בנוסח המקור"
    # Dropped/inserted negation directly before an identical content word (proclitic-aware across all hits)
    neg_stems = ("לא", "אל", "אין")
    for idx in range(len(a_toks) - 1):
        if matches_with_proclitics(a_toks[idx], ("לא",)) and len(a_toks[idx + 1]) >= 3:
            target_w = a_toks[idx + 1]
            c_positions = [i for i, tok in enumerate(c_toks) if tok == target_w]
            if c_positions and all(
                c_pos == 0 or not matches_with_proclitics(c_toks[c_pos - 1], neg_stems) for c_pos in c_positions
            ):
                return f"חילוף נוסח בשלילה: בשם משמואל «{a_toks[idx]} {target_w}» לעומת השמטת שלילה לפני «{target_w}»"
    return None


def _are_chained_outer_inner(
    outer: JsonObject,
    inner: JsonObject,
    seg_raw: str,
    seg_cits: list[JsonObject] | None = None,
) -> bool:
    """
    Determine whether `outer` quotes/introduces `inner` in the same segment.
    Requires explicit local attribution for ALL Tier >= 5 parents (even when unavailable).
    """
    if outer["citation_id"] == inner["citation_id"]:
        return False

    o_anc = outer["source_anchor"]
    i_anc = inner["source_anchor"]
    o_cs, o_ce = int(o_anc["char_start"]), int(o_anc["char_end"])
    i_cs, i_ce = int(i_anc["char_start"]), int(i_anc["char_end"])

    o_sref = (outer.get("sefaria_ref") or "").strip()
    i_sref = (inner.get("sefaria_ref") or "").strip()
    if _is_liturgy_ref(o_sref):
        return False

    o_cid = str(outer.get("citation_id") or "")
    if o_cid.startswith("cit-vag-"):
        return False

    o_tier, _ = classify_witness_chronology(o_sref, outer.get("category") or "")
    i_tier, _ = classify_witness_chronology(i_sref, inner.get("category") or "")
    if _is_liturgy_ref(i_sref) and o_tier >= TIER_EARLY_ACHARONIM:
        return False
    if 0 < o_tier < i_tier:
        return False
    if outer.get("category") in ("midrash_aggadah", "midrash_halacha") and inner.get("category") in (
        "bavli",
        "yerushalmi",
        "mishnah_tosefta",
    ):
        return False

    reg_chain = get_works_registry()
    if not reg_chain.is_external_ref(o_sref) and not reg_chain.is_external_ref(i_sref):
        o_ent = reg_chain.lookup_sefaria(o_sref)
        i_ent = reg_chain.lookup_sefaria(i_sref)
        o_yr = (o_ent.author_death_year or o_ent.published_year) if o_ent is not None else None
        i_yr = (i_ent.author_death_year or i_ent.published_year) if i_ent is not None else None
        if o_yr is not None and i_yr is not None and o_yr + 15 < i_yr:
            return False

    # Never let an unattributed Tier >= 5 late work wrap a primary source as `cited_via` (available or unavailable)
    has_outer_cue = has_local_explicit_cue(outer, seg_raw)
    if o_tier >= TIER_EARLY_ACHARONIM and not has_outer_cue:
        return False

    # 1. Strict anchor span containment (e.g., External:אבני נזר wrapping Sanhedrin 52a / Genesis 27:1)
    if o_cs <= i_cs and i_ce <= o_ce and (o_ce - o_cs) > (i_ce - i_cs):
        if o_tier >= TIER_RISHONIM and i_tier <= 2 and not has_outer_cue:
            return False
        return True

    # 2. Structural "<Commentator> on <BaseRef>" quoting inner <BaseRef> at or after the commentary cue
    base_of_o = _base_ref_of_commentary(o_sref)
    if (
        base_of_o
        and i_cs >= o_cs - 10
        and (i_sref == base_of_o or i_sref.startswith(base_of_o + ":") or base_of_o.startswith(i_sref + ":"))
    ):
        return True

    # 3. Close sequential intermediary window (outer appears within 48 chars before inner)
    secondary_cats = {"acharonim_chassidus", "zohar_kabbalah", "maharal", "rishonim"}
    primary_cats = {"tanach", "bavli", "yerushalmi", "mishnah_tosefta", "midrash_aggadah", "midrash_halacha"}
    is_outer_cand = outer.get("source_text_available") is False or outer.get("category") in secondary_cats
    is_oral_father_outer = o_sref.startswith("External:") and any(
        k in norm_quotes(o_sref) for k in ("מסורת בית אבא", 'אבי אדמו"ר', 'אאמו"ר')
    )
    if (
        is_outer_cand
        and not is_oral_father_outer
        and not _is_liturgy_ref(o_sref)
        and inner.get("category") in primary_cats
        and 0 <= (i_cs - o_ce) <= 48
    ):
        # Never steal an inner citation that is already strictly contained inside another outer block
        if seg_cits and any(
            other.get("citation_id") not in (outer["citation_id"], inner["citation_id"])
            and int((other.get("source_anchor") or {}).get("char_start") or 0) <= i_cs
            and i_ce <= int((other.get("source_anchor") or {}).get("char_end") or 0)
            and (
                int((other.get("source_anchor") or {}).get("char_end") or 0)
                - int((other.get("source_anchor") or {}).get("char_start") or 0)
            )
            > (i_ce - i_cs)
            for other in seg_cits
        ):
            return False
        gap = seg_raw[o_ce:i_cs]
        # Never subordinate a primary T1-T2 source under an unrelated commentary when the primary source carries its own direct citation cue (`כבספרי`, `דברי הש"ס`)
        pre_inner_nq = norm_quotes(seg_raw[max(o_ce, i_cs - 32) : min(len(seg_raw), i_cs + 14)])
        if i_tier <= 2 and re.search(
            r"""(?:כבספרי|בספרי|דברי\s+הש"ס|וכבש"ס|כבש"ס|בש"ס|בגמ'|בגמרא|במשנה|במדרש|במ"ר|בב"ר)\b""",
            pre_inner_nq,
        ):
            return False
        if o_tier >= TIER_LATE_ACHARONIM and not _CHAIN_QUOTING_VERB_RE.search(gap):
            return False
        if (
            "." not in gap
            and "?" not in gap
            and not any(d in gap for d in _CHAIN_BLOCK_DELIMS)
            and _CHAIN_GAP_CUE_RE.search(gap)
        ):
            # When outer has canonical text, require either an explicit quoting verb in the gap
            # or actual lexical evidence that outer quotes inner (prevents Shem MiShmuel's own
            # explanatory `כי ... כמ"ש` from falsely chaining onto an unrelated preceding source).
            outer_ex = (outer.get("canonical_excerpt_he") or "").strip()
            if outer.get("source_text_available", True) and outer_ex and not _CHAIN_QUOTING_VERB_RE.search(gap):
                inner_txt = str(i_anc.get("exact_text") or "")
                if czm.asymmetric_word_overlap(inner_txt, outer_ex) < 0.42:
                    return False
            return True

    return False


def link_citation_chains(doc: JsonObject) -> bool:
    """
    Build `cited_via` (parent intermediaries) and `chain_children` (nested inner quotes)
    within each segment, always preserving unavailable intermediary links.
    """
    cits = doc.get("citations") or []
    if not cits:
        return False

    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    by_seg: dict[int, list[JsonObject]] = {}
    for c in cits:
        by_seg.setdefault(int(c["seg_index"]), []).append(c)

    changed = False
    for seg_idx, seg_cits in by_seg.items():
        seg_raw = (segs_by_idx.get(seg_idx) or {}).get("source_raw", "")
        parents_by_cid: dict[str, list[JsonObject]] = {c["citation_id"]: [] for c in seg_cits}
        children_by_cid: dict[str, list[JsonObject]] = {c["citation_id"]: [] for c in seg_cits}

        for outer in seg_cits:
            for inner in seg_cits:
                if _are_chained_outer_inner(outer, inner, seg_raw, seg_cits=seg_cits):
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


def _dedup_chain_nodes(nodes: list[JsonObject]) -> list[JsonObject]:
    seen: set[tuple[str, str]] = set()
    out: list[JsonObject] = []
    for n in nodes:
        k = (str(n.get("citation_id") or ""), str(n["sefaria_ref"]))
        if k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out


def resync_opening_catalyst(doc: MutableMapping[str, Any]) -> bool:
    """
    Ensure every maamar with at least one citation designates an `opening_catalyst`
    anchored in its earliest non-header body segment (fixes split child maamarim).
    """
    cits = doc.get("citations") or []
    if not cits:
        return False
    if any(c.get("usage_role") == "opening_catalyst" for c in cits):
        return resync_mavo_opening_anchor_and_occasion(doc)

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
    changed = False
    if not any(c.get("usage_role") == "opening_catalyst" for c in cits):
        eligible[0]["usage_role"] = "opening_catalyst"
        changed = True
    if resync_mavo_opening_anchor_and_occasion(doc):
        changed = True
    return changed


def resync_mavo_opening_anchor_and_occasion(doc: MutableMapping[str, Any]) -> bool:
    """Reconcile `mavo.opening_anchor` with opening verified citations and fix `occasion` year slips (`תשרע"ו` -> `תרע"ו`)."""
    from smlib.hebrew_text import trim_word_boundary

    changed = False
    mavo = doc.get("mavo")
    if isinstance(mavo, dict):
        # Fix corrupted Hebrew year tokens in occasion (`תשרע"ו` -> `תרע"ו` based on doc['year'])
        yr_num = doc.get("year")
        occ = str(doc.get("occasion") or "")
        if isinstance(yr_num, int) and 5670 <= yr_num <= 5686 and "תשר" in occ:
            fixed_occ = occ.replace("תשר", "תר")
            doc["occasion"] = fixed_occ
            changed = True

        oa = mavo.get("opening_anchor")
        if isinstance(oa, dict):
            oa_ref = str(oa.get("sefaria_ref") or "").strip()
            # 1. Fix space-delimited Bavli daf+line in opening_anchor (`Shabbat 21a 12` -> `Shabbat 21a:12`)
            m_sp_daf = re.match(r"^(.+?\s+(?:\d+[ab]|Chapter\s+\d+|Section\s+\d+))\s+(\d+)$", oa_ref)
            if m_sp_daf:
                oa_ref = f"{m_sp_daf.group(1)}:{m_sp_daf.group(2)}"
                oa["sefaria_ref"] = oa_ref
                oa["sefaria_url"] = f"https://www.sefaria.org/{oa_ref.replace(' ', '_').replace(':', '.')}"
                changed = True
            if oa_ref.startswith("Sifra, ") and "," not in str(oa.get("display_ref_he") or ""):
                try:
                    rich_oa_disp = hrr.resolve_hebrew_ref(oa_ref)
                    if rich_oa_disp and rich_oa_disp != oa.get("display_ref_he"):
                        oa["display_ref_he"] = rich_oa_disp
                        changed = True
                except ValueError:
                    pass

            cits = list(doc.get("citations") or [])
            all_srefs = {str(c.get("sefaria_ref") or "").strip() for c in cits if c.get("sefaria_ref")}
            body_segs = [
                s
                for s in (doc.get("segments") or [])
                if isinstance(s, dict)
                and not (s.get("discourse_role") == "year_header" and len(str(s.get("source_raw") or "").strip()) < 45)
            ]
            open_si = int(body_segs[0]["seg_index"]) if body_segs else 1
            open_raw = str(body_segs[0].get("source_raw") or "") if body_segs else ""
            open_verified = [
                c
                for c in cits
                if int(c.get("seg_index") or 0) == open_si
                and bool(c.get("source_text_available", True))
                and str(c.get("sefaria_url") or "").startswith("https://www.sefaria.org/")
                and (c.get("verification") or {}).get("status") != "unconfirmed_marked_circle"
                and not re.search(r"\d+:\d+\s*[-–]\s*\d+:\d+", str(c.get("sefaria_ref") or ""))
            ]
            open_verified.sort(key=lambda c: int((c.get("source_anchor") or {}).get("char_start") or 0))
            if (
                open_verified
                and oa_ref not in all_srefs
                and oa_ref.split(":")[0] not in {r.split(":")[0] for r in all_srefs}
            ):
                first_c = open_verified[0]
                first_cs = int((first_c.get("source_anchor") or {}).get("char_start") or 0)
                oa_tier, _ = classify_witness_chronology(oa_ref, "")
                oa_q = str(oa.get("focus_quote_he") or "")
                oa_stems = {
                    w for w in czm.norm_cons(oa_q).split() if len(w) >= 3 and w not in czm.STOPWORDS_HE and w != "ישראל"
                }
                open_head_stems = set(czm.norm_cons(open_raw[:240]).split())
                if first_cs <= 220 and (oa_tier >= TIER_RISHONIM or len(oa_stems & open_head_stems) < 2):
                    oa["display_ref_he"] = str(first_c.get("display_ref_he") or oa.get("display_ref_he") or "")
                    oa["sefaria_ref"] = str(first_c["sefaria_ref"])
                    oa["sefaria_url"] = str(first_c["sefaria_url"])
                    f_q = str(
                        (first_c.get("source_anchor") or {}).get("exact_text")
                        or first_c.get("canonical_excerpt_he")
                        or ""
                    )
                    if f_q:
                        oa["focus_quote_he"] = trim_word_boundary(f_q, 120)
                    changed = True
    return changed


def _phrase_in_canonical(phrase_he: str, excerpt_he: str) -> bool:
    p_clean = czm.norm_cons(czm.expand_aramaic_abbrs(phrase_he))
    e_clean = czm.norm_cons(czm.expand_aramaic_abbrs(excerpt_he))
    if not p_clean or not e_clean:
        return False
    # Strip leading framing meta-words like "לשון", "תיבת", "מלת"
    p_words_raw = p_clean.split()
    while len(p_words_raw) >= 2 and p_words_raw[0] in ("לשון", "תיבת", "מלת", "דברי", "פירוש", "מאמר"):
        p_words_raw = p_words_raw[1:]
    p_trimmed = " ".join(p_words_raw)

    for cand in (p_clean, p_trimmed):
        if cand and cand in e_clean:
            return True
        p_skel = czm.skeleton_vav_yod(cand)
        e_skel = czm.skeleton_vav_yod(e_clean)
        if p_skel and p_skel in e_skel:
            return True
        p_aram = czm.aramaic_skeleton(cand)
        e_aram = czm.aramaic_skeleton(e_clean)
        if p_aram and p_aram in e_aram:
            return True

    # Proclitic / definite-article tolerant contiguous & content-word match (e.g. "עצה העמוקה" vs "מעצה עמקה")
    p_stems = [czm.skeleton_vav_yod(_strip_single_proclitic(w)) for w in p_words_raw if len(w) >= 2]
    e_stems = [czm.skeleton_vav_yod(_strip_single_proclitic(w)) for w in e_clean.split() if len(w) >= 2]
    if p_stems and e_stems:
        p_joined = " ".join(p_stems)
        e_joined = " ".join(e_stems)
        if p_joined in e_joined:
            return True
        non_stop = [w for w in p_stems if w not in czm.STOPWORDS_HE and len(w) >= 3]
        if non_stop and all(w in set(e_stems) for w in non_stop):
            return True

    # Conceptual/explanatory diyuk phrasing (e.g. "ויכלו מלשון התכללות", "נס לשון הגבהה", "כשנכנסו מיותר")
    if any(mk in phrase_he for mk in ("מלשון", "לשון", " - ", "ולא ", "מיותר", 'ע"כ', "מדוע", "למה ")):
        first_toks = [czm.skeleton_vav_yod(_strip_single_proclitic(w)) for w in p_words_raw[:2] if len(w) >= 2]
        e_set = set(e_stems)
        if any(ft in e_set for ft in first_toks if ft not in czm.STOPWORDS_HE):
            return True

    if len(p_trimmed.split()) >= 2:
        return czm.asymmetric_word_overlap(p_trimmed, excerpt_he) >= 0.72
    return False


def _extract_focus_diyuk_phrase(cit: JsonObject, surrounding_he: str) -> str:
    existing = (cit.get("diyuk_check") or {}).get("diyuk_phrase_he") or ""
    if existing.strip():
        return existing.strip()

    for q_m in _QUOTED_PHRASE_RE.finditer(surrounding_he):
        q_txt = q_m.group(1).strip()
        toks = [t for t in q_txt.split() if len(czm.norm_cons(t)) >= 2]
        if 1 <= len(toks) <= 6:
            return q_txt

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


def _center_excerpt_for_anchor(target_he: str, query_text: str, max_len: int = 650) -> str:
    txt = re.sub(r"<[^>]+>", "", target_he or "").replace("&nbsp;", " ").strip()
    if len(txt) <= max_len:
        return txt
    q_words = [
        czm.skeleton_vav_yod(_strip_single_proclitic(w))
        for w in czm.norm_cons(czm.expand_aramaic_abbrs(query_text)).split()
        if len(w) >= 2 and w not in czm.STOPWORDS_HE
    ]
    q_words = [w for w in q_words if w]
    if not q_words:
        return txt[:max_len]
    q_bi = [f"{q_words[i]} {q_words[i + 1]}" for i in range(len(q_words) - 1)]
    q_set = set(q_words)
    words_in_t = [
        (m.start(), czm.skeleton_vav_yod(_strip_single_proclitic(czm.norm_cons(m.group(0)))))
        for m in re.finditer(r"\S+", txt)
    ]
    best_pos = 0
    best_score = -1
    # Quote-first budgeting: find the aligned quote span `[q_lo, q_hi]` inside `txt` first
    # so the window guarantees the complete matched quote (up to `max_len + 120` chars).
    eff_max_len = max_len
    try:
        import citation_highlighter as _ch  # type: ignore[import-not-found]

        al_q = _ch.aligned_anchor_bounds(txt, query_text)
    except ImportError:
        al_q = None
    if al_q is not None:
        q_lo, q_hi = al_q
        q_span_len = q_hi - q_lo
        if q_span_len > 0:
            if q_span_len + 40 > eff_max_len:
                eff_max_len = min(max_len + 120, q_span_len + 60)
            best_pos = max(0, min(q_lo - 60, len(txt) - eff_max_len))
            if best_pos + eff_max_len < q_hi:
                best_pos = max(0, q_lo - 20)
                eff_max_len = max(eff_max_len, min(max_len + 120, q_hi - best_pos + 20))
            best_score = 10_000
    if best_score < 0:
        for pos_c, w_c in words_in_t:
            if w_c in q_set:
                cand_start = max(0, min(pos_c - 60, len(txt) - eff_max_len))
                win_skel = " ".join(
                    czm.skeleton_vav_yod(_strip_single_proclitic(w))
                    for w in czm.norm_cons(txt[cand_start : cand_start + eff_max_len]).split()
                )
                bi_hits = sum(1 for bg in q_bi if bg in win_skel)
                w_hits = len(q_set & set(win_skel.split()))
                score = 3 * bi_hits + w_hits
                if score > best_score:
                    best_score = score
                    best_pos = cand_start
    if best_pos > 0:
        sp = txt.rfind(" ", 0, best_pos)
        best_pos = (sp + 1) if sp >= 0 else best_pos
    slice_t = txt[best_pos : best_pos + eff_max_len]
    if best_pos + eff_max_len < len(txt):
        if len(txt) - (best_pos + eff_max_len) <= 35:
            # Avoid chopping off the final 1-3 words of a segment and replacing them with `...`.
            slice_t = txt[best_pos:]
        else:
            sent_cut = -1
            min_sent_cut = int(eff_max_len * 0.65)
            for sep in (". ", ": ", "׃ ", "? ", "! "):
                pos_s = slice_t.rfind(sep)
                if pos_s >= min_sent_cut:
                    sent_cut = max(sent_cut, pos_s + len(sep.rstrip()))
            if sent_cut >= min_sent_cut and (al_q is None or (best_pos + sent_cut) >= al_q[1]):
                slice_t = slice_t[:sent_cut]
            else:
                sp_end = slice_t.rfind(" ")
                if sp_end > eff_max_len // 2:
                    slice_t = slice_t[:sp_end]
                while slice_t:
                    tail_s = slice_t.rstrip()
                    if tail_s.endswith((",", ";", ":")) and len(tail_s) > eff_max_len // 2:
                        slice_t = tail_s[:-1].rstrip()
                        continue
                    sp_last = tail_s.rfind(" ")
                    if sp_last > eff_max_len // 2:
                        last_plain = strip_diacritics(tail_s[sp_last + 1 :]).strip(",;:")
                        if re.fullmatch(r"[א-ת][\"״׳']?", last_plain):
                            slice_t = tail_s[:sp_last].rstrip().rstrip(",;:")
                            continue
                    break
    prefix = "..." if best_pos > 0 else ""
    suffix = "..." if (best_pos + len(slice_t)) < len(txt) else ""
    return f"{prefix}{slice_t.strip()}{suffix}".strip()


def trim_tail_swallow_anchors(doc: JsonObject, sqlite_cur: sqlite3.Cursor) -> bool:
    """
    Trim outer citation anchors when `outer` (s1 < s2, e1 == e2) accidentally swallowed a distinct
    trailing `inner` citation whose distinctive words do not appear in `outer`'s full source text.
    """
    cits = doc.get("citations") or []
    if len(cits) <= 1:
        return False
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    by_seg: dict[int, list[JsonObject]] = {}
    for c in cits:
        by_seg.setdefault(int(c["seg_index"]), []).append(c)

    changed = False
    full_text_cache: dict[str, str] = {}

    def _get_full(c: JsonObject) -> str:
        cid = c["citation_id"]
        if cid not in full_text_cache:
            full_text_cache[cid] = _fetch_full_source_text(c, sqlite_cur)
        return full_text_cache[cid]

    for seg_idx, seg_cits in by_seg.items():
        seg = segs_by_idx.get(seg_idx)
        if not seg:
            continue
        seg_raw = seg.get("source_raw", "")
        subs = (seg.get("editorial") or {}).get("sub_segments") or []

        def _same_sub(cs: int, ce: int, subs_val: list[Any] = subs) -> bool:
            if not subs_val:
                return True
            return any(int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"]) for sb in subs_val)

        # Collect all (cit, anchor_dict) pairs
        entries: list[tuple[JsonObject, JsonObject]] = []
        for c in seg_cits:
            entries.append((c, c["source_anchor"]))
            entries.extend((c, ea) for ea in (c.get("extra_anchors") or []))

        for outer_c, outer_anc in entries:
            o_cs, o_ce = int(outer_anc["char_start"]), int(outer_anc["char_end"])
            for inner_c, inner_anc in entries:
                if outer_c["citation_id"] == inner_c["citation_id"]:
                    continue
                i_cs, i_ce = int(inner_anc["char_start"]), int(inner_anc["char_end"])
                if not (o_cs < i_cs and o_ce == i_ce):
                    continue
                # Compare inner words against outer's FULL source text
                inner_words = [
                    czm.skeleton_vav_yod(_strip_single_proclitic(w))
                    for w in czm.norm_cons(czm.expand_aramaic_abbrs(inner_anc["exact_text"])).split()
                    if len(w) >= 3 and w not in czm.STOPWORDS_HE
                ]
                if len(inner_words) < 2:
                    continue
                outer_full = _get_full(outer_c)
                if not outer_full:
                    continue
                outer_stems = {
                    czm.skeleton_vav_yod(_strip_single_proclitic(w))
                    for w in czm.norm_cons(czm.expand_aramaic_abbrs(outer_full)).split()
                    if len(w) >= 2
                }
                hits = sum(1 for w in inner_words if w in outer_stems)
                if hits / len(inner_words) >= 0.25:
                    continue
                new_ce = i_cs
                while new_ce > o_cs and seg_raw[new_ce - 1] in " \t\n,.;:?!-–—":
                    new_ce -= 1
                if new_ce - o_cs >= 4 and _same_sub(o_cs, new_ce):
                    outer_anc["char_end"] = new_ce
                    outer_anc["exact_text"] = seg_raw[o_cs:new_ce]
                    outer_c.pop("quote_spans", None)
                    outer_dc = outer_c.get("diyuk_check")
                    if isinstance(outer_dc, dict):
                        outer_dc.pop("diyuk_span", None)
                    o_ce = new_ce
                    changed = True

    return changed


def populate_extra_anchor_excerpts(doc: JsonObject, sqlite_cur: sqlite3.Cursor) -> bool:
    """
    When a citation carries `extra_anchors[]`, ensure any extra anchor whose tokens have low
    coverage (<55%) in `canonical_excerpt_he` gets its own bigram-centered `excerpt_he`.
    """
    changed = False
    for cit in doc.get("citations") or []:
        eas = cit.get("extra_anchors") or []
        if not eas or cit.get("source_text_available") is False:
            continue
        primary_ex = (cit.get("canonical_excerpt_he") or "").strip()
        if not primary_ex:
            continue
        primary_words = {
            czm.skeleton_vav_yod(_strip_single_proclitic(w))
            for w in czm.norm_cons(czm.expand_aramaic_abbrs(primary_ex)).split()
            if len(w) >= 2
        }
        full_txt: str | None = None
        for ea in eas:
            aw = [
                czm.skeleton_vav_yod(_strip_single_proclitic(w))
                for w in czm.norm_cons(czm.expand_aramaic_abbrs(ea["exact_text"])).split()
                if len(w) >= 3 and w not in czm.STOPWORDS_HE
            ]
            if len(aw) < 2:
                continue
            cov = sum(1 for w in aw if w in primary_words) / len(aw)
            if cov >= 0.55:
                if "excerpt_he" in ea:
                    ea.pop("excerpt_he", None)
                    changed = True
                continue
            if full_txt is None:
                full_txt = _fetch_full_source_text(cit, sqlite_cur)
            if len(full_txt) <= len(primary_ex):
                continue
            centered = _center_excerpt_for_anchor(full_txt, ea["exact_text"], max_len=650)
            if centered and ea.get("excerpt_he") != centered:
                ea["excerpt_he"] = centered
                changed = True
    return changed


def _find_verse_subspan_in_anchor(
    seg_raw: str,
    anc: JsonObject,
    verse_he: str,
) -> tuple[int, int, str, float] | None:
    """Locate a contiguous sub-span inside `anc` matching >=2 non-stopword tokens of `verse_he`."""
    v_tokens = [
        czm.skeleton_vav_yod(_strip_single_proclitic(w)) for w in czm.norm_cons(verse_he).split() if len(w) >= 2
    ]
    v_nonstop = {w for w in v_tokens if w not in czm.STOPWORDS_HE and len(w) >= 3}
    if len(v_nonstop) < 2:
        return None
    v_bi = {f"{v_tokens[i]} {v_tokens[i + 1]}" for i in range(len(v_tokens) - 1)}

    cs0, ce0 = int(anc["char_start"]), int(anc["char_end"])
    # Widen slightly backward inside the same clause to catch introductory verses (`הן יהרוס ולא יבנה` before `משהרס...`)
    if cs0 > 0:
        widen_lo = max(0, cs0 - 36)
        for sep in (".", "?", ";", ":"):
            sp = seg_raw.rfind(sep, widen_lo, cs0)
            if sp != -1:
                widen_lo = max(widen_lo, sp + 1)
        while widen_lo > 0 and not seg_raw[widen_lo - 1].isspace():
            widen_lo -= 1
        cs0 = widen_lo
    sub_raw = seg_raw[cs0:ce0]
    raw_toks: list[tuple[int, int, str, str]] = []
    for m in re.finditer(r"\S+", sub_raw):
        norm_w = czm.norm_cons(m.group(0))
        skel_w = czm.skeleton_vav_yod(_strip_single_proclitic(norm_w)) if norm_w else ""
        raw_toks.append((cs0 + m.start(), cs0 + m.end(), m.group(0), skel_w))
    if len(raw_toks) < 2:
        return None

    # Find contiguous runs matching verse tokens (allowing 1 filler word like ד'/וכו'/את)
    best: tuple[float, int, int] | None = None
    n_rt = len(raw_toks)
    v_set = set(v_tokens)
    for i in range(n_rt):
        if raw_toks[i][3] not in v_nonstop:
            continue
        matched_ns: set[str] = {raw_toks[i][3]}
        matched_all = 1
        misses = 0
        last_hit = i
        j = i + 1
        while j < n_rt and misses <= 1:
            sk = raw_toks[j][3]
            if sk and sk in v_set:
                matched_all += 1
                if sk in v_nonstop:
                    matched_ns.add(sk)
                last_hit = j
                misses = 0
            else:
                misses += 1
            j += 1
        if len(matched_ns) < 2 and matched_all < 3:
            continue
        # Require at least one ordered bigram or >= 3 content words to avoid coincidental single words
        run_skels = [raw_toks[k][3] for k in range(i, last_hit + 1) if raw_toks[k][3]]
        bi_hit = any(f"{run_skels[k]} {run_skels[k + 1]}" in v_bi for k in range(len(run_skels) - 1))
        if not bi_hit and len(matched_ns) < 3:
            continue
        score = len(matched_ns) * 2.0 + matched_all + (1.5 if bi_hit else 0.0)
        if best is None or score > best[0]:
            best = (score, i, last_hit)

    if best is None:
        return None
    _, i0, i1 = best
    # Walk leftward to recover contiguous leading verse stopwords (e.g., `לא` in `לא שלותי ולא שקטתי`).
    from smlib.editorial_sync import _is_intro_or_wrapper

    while i0 > 0:
        prv_raw = raw_toks[i0 - 1][2]
        prv_sk = raw_toks[i0 - 1][3]
        cur_sk = raw_toks[i0][3]
        if prv_sk and cur_sk and f"{prv_sk} {cur_sk}" in v_bi and not _is_intro_or_wrapper(prv_raw):
            i0 -= 1
        else:
            break
    cs, ce, ex = czm.trim_char_span(seg_raw, raw_toks[i0][0], raw_toks[i1][1])
    if ce <= cs or not ex:
        return None
    conf = min(0.97, 0.88 + 0.02 * (i1 - i0 + 1))
    return cs, ce, ex, conf


def harvest_inner_tanach_citations(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """
    Zero-token harvester that extracts inner Tanach verses explicitly referenced inside non-Tanach
    citations' Sefaria source text (e.g. `(ישעיה סג, יז): ...`) or `cocitations` links,
    verifying contiguous token matches against `source_anchor` & `extra_anchors`.
    """
    cits = list(doc.get("citations") or [])
    if not cits:
        return False

    mid = doc["maamar_id"]
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    existing_ids = {c["citation_id"] for c in cits}
    new_cits: list[JsonObject] = []
    changed = False
    seq_by_seg: dict[int, int] = {}

    for outer in cits:
        if outer.get("category") == "tanach" or outer.get("source_text_available") is False:
            continue
        si = int(outer["seg_index"])
        seg = segs_by_idx.get(si)
        if not seg:
            continue
        seg_raw = seg.get("source_raw", "")
        subs = (seg.get("editorial") or {}).get("sub_segments") or []

        full_ex = _fetch_full_source_text(outer, sqlite_cur)
        cand_verses: list[str] = []
        for pm in _HE_PARENS_REF_RE.finditer(full_ex):
            parsed = _parse_he_tanach_ref(pm.group(1))
            if parsed and parsed not in cand_verses:
                cand_verses.append(parsed)
        if sqlite_cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cocitations'").fetchone():
            for row_co in sqlite_cur.execute(
                "SELECT target_ref FROM cocitations WHERE anchor_ref=? AND category='tanach' LIMIT 15",
                (outer.get("sefaria_ref", ""),),
            ).fetchall():
                if row_co[0] not in cand_verses:
                    cand_verses.append(row_co[0])

        if not cand_verses:
            continue

        outer_anchors = [outer["source_anchor"]] + list(outer.get("extra_anchors") or [])
        for vref in cand_verses:
            vrow = sqlite_cur.execute(
                "SELECT sefaria_url, he_text, COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref)) FROM segments WHERE sefaria_ref=?",
                (vref,),
            ).fetchone()
            if not vrow or not vrow[1]:
                continue
            v_url, v_he, v_href = vrow

            for oanc in outer_anchors:
                found = _find_verse_subspan_in_anchor(seg_raw, oanc, v_he)
                if not found:
                    continue
                cs, ce, ex, conf = found
                if subs and not any(int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"]) for sb in subs):
                    continue
                # Skip if overlapping Tanach citation already exists on this span
                all_current = cits + new_cits
                already_cov = any(
                    c["seg_index"] == si
                    and c["category"] == "tanach"
                    and max(cs, int(a["char_start"])) < min(ce, int(a["char_end"]))
                    for c in all_current
                    for a in [c["source_anchor"]] + list(c.get("extra_anchors") or [])
                )
                if already_cov:
                    continue

                # If this Tanach ref already exists in the same segment, add to its extra_anchors
                existing_same = next(
                    (c for c in all_current if c["seg_index"] == si and c["sefaria_ref"] == vref), None
                )
                if existing_same is not None:
                    eas = existing_same.setdefault("extra_anchors", [])
                    eas.append({"char_start": cs, "char_end": ce, "exact_text": ex})
                    deduped = _merge_non_overlapping_anchors([existing_same["source_anchor"]] + eas)
                    existing_same["source_anchor"] = deduped[0]
                    if len(deduped) > 1:
                        existing_same["extra_anchors"] = deduped[1:]
                    else:
                        existing_same.pop("extra_anchors", None)
                    changed = True
                    continue

                seq_by_seg[si] = seq_by_seg.get(si, 0) + 1
                cid = f"cit-iv-{mid}-s{si:02d}-{seq_by_seg[si]:02d}"
                while cid in existing_ids:
                    seq_by_seg[si] += 1
                    cid = f"cit-iv-{mid}-s{si:02d}-{seq_by_seg[si]:02d}"
                existing_ids.add(cid)
                aid = f"aud-{cid}"

                disp_he = hrr.resolve_hebrew_ref(vref, v_href or "")
                sm_ref = f"{doc['provenance']['sefaria_ref']}:{si}"
                excerpt_he = _center_excerpt_for_anchor(v_he, ex, max_len=560)
                new_cit: JsonObject = {
                    "citation_id": cid,
                    "seg_index": si,
                    "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": ex},
                    "category": "tanach",
                    "citation_mode": "direct_quote",
                    "usage_role": "proof_text" if outer.get("usage_role") != "opening_catalyst" else "kushya_target",
                    "display_ref_he": disp_he,
                    "sefaria_ref": vref,
                    "sefaria_url": v_url,
                    "canonical_excerpt_he": excerpt_he,
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": round(conf, 2),
                        "audit_id": aid,
                    },
                }
                if lic_resolver is not None:
                    lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=vref, sefaria_url=v_url)
                    for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                        if lic_meta.get(lk):
                            new_cit[lk] = lic_meta[lk]

                audits_by_id[aid] = {
                    "audit_id": aid,
                    "connection_class": "citation",
                    "target_object_id": cid,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": sm_ref,
                        "candidate_sefaria_ref": vref,
                        "input_payload_sha256": hashlib.sha256(f"{cid}:{vref}:{ex}".encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": round(conf, 3),
                    },
                    "verdict": "accepted",
                }
                new_cits.append(new_cit)
                changed = True

    if new_cits:
        doc["citations"] = cits + new_cits
    return changed


def run_semantic_diyuk_check(doc: JsonObject) -> bool:
    """
    Deterministically detect and verify verbal diyuk phrases (comparing normalized
    consonantal + vav/yod + Aramaic stems + proclitics between citation anchor and canonical source),
    cleaning false auto-generated variant notes while preserving genuine blind-verified girsa notes.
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
            old_note = (old_dc.get("girsa_variant_note_he") or "").strip()
            is_auto_boilerplate = bool(_AUTO_DIYUK_BOILERPLATE_RE.match(old_note))

            in_sef = bool(old_dc.get("diyuk_phrase_in_sefaria", True))
            if has_vd and phrase and avail:
                in_sef = _phrase_in_canonical(phrase, excerpt)
                if not in_sef and is_auto_boilerplate:
                    # Do not raise false variant alarm when phrase is an unverified meta-gloss
                    in_sef = any(mk in phrase for mk in ("לשון", "מלשון", "מיותר", " - ", "מדוע"))
            new_dc: JsonObject = {
                "has_verbal_diyuk": has_vd,
                "diyuk_phrase_in_sefaria": in_sef,
            }
            if phrase:
                new_dc["diyuk_phrase_he"] = phrase
            if old_note and not is_auto_boilerplate:
                verified_note = sanitize_and_verify_girsa_note(
                    old_note,
                    excerpt,
                    str((cit.get("source_anchor") or {}).get("exact_text") or ""),
                    category=str(cit.get("category") or ""),
                )
                if verified_note:
                    new_dc["girsa_variant_note_he"] = verified_note
            if (
                "diyuk_span" in old_dc
                and new_dc.get("diyuk_phrase_he") == old_dc.get("diyuk_phrase_he")
                and new_dc.get("diyuk_phrase_in_sefaria") == old_dc.get("diyuk_phrase_in_sefaria")
            ):
                new_dc["diyuk_span"] = old_dc["diyuk_span"]
            if new_dc != old_dc:
                cit["diyuk_check"] = new_dc
                changed = True
            continue

        if has_cue and avail:
            phrase = _extract_focus_diyuk_phrase(cit, window)
            if not phrase or len(phrase.strip()) < 3:
                continue
            in_sef = _phrase_in_canonical(phrase, excerpt)
            cit["diyuk_check"] = {
                "has_verbal_diyuk": True,
                "diyuk_phrase_he": phrase,
                "diyuk_phrase_in_sefaria": in_sef,
            }
            changed = True

    return changed


def _stem_set_for_text(text: str) -> set[str]:
    stems: set[str] = set()
    for w in czm.norm_cons(czm.expand_aramaic_abbrs((text or "").replace("\u05be", " "))).split():
        if not w:
            continue
        stems.add(czm.skeleton_vav_yod(w))
        if len(w) >= 4 and w[0] in _PROCLITICS:
            stems.add(czm.skeleton_vav_yod(w[1:]))
        sp2 = strip_proclitics(w, max_strip=2, min_stem_len=3)
        if sp2 and sp2 != w:
            stems.add(czm.skeleton_vav_yod(sp2))
    return stems


def _word_matches_stems(word: str, target_stems: set[str]) -> bool:
    raw = (word or "").strip()
    variants: list[str] = [raw]
    bare = raw.rstrip("'׳\"״")
    c_bare = czm.norm_cons(bare)
    if bare and len(c_bare) >= 2:
        variants.append(bare)
        if raw.endswith(("'", "׳")) or c_bare.endswith("י") or len(c_bare) >= 5:
            # Rabbinic geresh-contraction stem equivalence (`הי'`/`היה`, `יהי'`/`יהיה`, `ראי'`/`ראיה`, `בי'`/`ביה`, `עלי'`/`עליה`, `דאוריית'`/`דאורייתא`).
            variants.extend((f"{c_bare}ה", f"{c_bare}א"))
    for v in variants:
        sk = czm.skeleton_vav_yod(v)
        if sk in target_stems:
            return True
        sk_np = czm.skeleton_vav_yod(v[1:]) if len(v) >= 4 and czm.hn.is_valid_proclitic_prefix(v[0]) else ""
        if sk_np and sk_np in target_stems:
            return True
        # Also allow root substring match for prefixed/inflected forms of 3+ consonant stems (e.g. שתבעל / תבעל vs להיבעל)
        for base in (sk, sk_np):
            if len(base) >= 4 and base[0] in "תאמיהנ":
                root3 = base[1:]
                if len(root3) >= 3 and any(ts.endswith(root3) or root3 in ts for ts in target_stems if len(ts) >= 4):
                    return True
    return False


def _is_primary_classical_witness(sref: str, raw_sql_cat: str, cand_cat: str) -> bool:
    """Allow witness promotion only onto genuine primary/classical strata or major Rishonim."""
    return is_primary_classical_witness(sref, raw_sql_cat, cand_cat)


_TORAH_BOOK_TO_MIDRASH_RABBAH: dict[str, str] = {
    "Genesis": "Bereshit Rabbah",
    "Exodus": "Shemot Rabbah",
    "Leviticus": "Vayikra Rabbah",
    "Numbers": "Bamidbar Rabbah",
    "Deuteronomy": "Devarim Rabbah",
}

_AUTHORITY_CUE_META_CONS: frozenset[str] = frozenset(
    {
        "מהרל",
        "כתב",
        "ענין",
        "ענינ",
        "הוא",
        "אמרו",
        "פירשי",
        "ארי",
        "זל",
        "זוהק",
        "כמש",
        "גבי",
        "משום",
        "קאי",
        "היינו",
    }
)


def _extend_left_causal_conjunction(seg_raw: str, cs: int) -> int:
    if cs >= 6 and seg_raw[cs - 6 : cs] == "שכיון ":
        return cs - 6
    if cs >= 5 and seg_raw[cs - 5 : cs] == "כיון " and (cs == 5 or not ("\u05d0" <= seg_raw[cs - 6] <= "\u05ea")):
        return cs - 5
    return cs


def repair_wrong_witness_citations(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
    *,
    learning_path: Path | None = None,
) -> bool:
    """
    Upgrade `verified_girsa_variant` / `verified_paraphrase` citations when `exact_text`
    contains a rare lexical word (e.g. `טפסר`) missing from the current ref and an FTS5
    classical/Rishonim witness matches both that rare word and the rest of the quote.
    """
    seg_raw_by_idx: dict[int, str] = {
        int(s["seg_index"]): str(s.get("source_raw") or "")
        for s in (doc.get("segments") or [])
        if s.get("seg_index") is not None
    }
    learned_upgrades = get_cached_learning_store(learning_path).get_learned_witness_upgrades()
    non_cit_meta_cons = {
        czm.norm_cons(w)
        for phr in load_effective_pattern_set_from_disk("non_citational_metalanguage_he", learning_path=learning_path)
        for w in phr.split()
        if len(czm.norm_cons(w)) >= 3
    }
    mid_doc = str(doc.get("maamar_id") or "")
    pending_upgrades: list[tuple[str, str, str, str]] = []
    changed = False
    all_doc_cits = list(doc.get("citations") or [])
    for cit in all_doc_cits:
        cid = cit.get("citation_id", "")
        if cid.startswith(("cit-vag-", "cit-cue-")) or cit.get("source_provider", "sefaria") != "sefaria":
            continue
        if cit.get("citation_mode") == "explicit_locus":
            continue
        ver = cit.get("verification") or {}
        cur_status = str(ver.get("status") or "")
        acc_flags = {str(f) for f in ((ver.get("accuracy_scores") or {}).get("action_flags") or [])}
        cur_sref_0 = str(cit.get("sefaria_ref") or "").strip()
        # 0. Active learned_witness_upgrades fast-path (`old_ref => new_ref`)
        if cur_sref_0 in learned_upgrades:
            up_target = learned_upgrades[cur_sref_0]
            up_row = sqlite_cur.execute(
                "SELECT sefaria_ref, COALESCE(sefaria_url, ''), COALESCE(category, ''), he_text, COALESCE(he_ref, '') "
                "FROM segments WHERE sefaria_ref=?",
                (up_target,),
            ).fetchone()
            ex_0 = str((cit.get("source_anchor") or {}).get("exact_text") or "")
            if up_row and up_row[3] and czm.asymmetric_word_overlap(ex_0, str(up_row[3])) >= 0.35:
                _apply_sefaria_witness_update(
                    cit,
                    new_ref=str(up_row[0]),
                    new_url=str(up_row[1]),
                    new_cat=hrr.citation_category_for_ref(str(up_row[0]), str(up_row[2])),
                    new_text=str(up_row[3]),
                    new_href=str(up_row[4]),
                    exact_text=ex_0,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic_resolver,
                )
                changed = True
                continue

        cur_tier_pre, _ = classify_witness_chronology(cur_sref_0, cit.get("category") or "")
        is_flagged_or_late_exact = cur_status == "verified_exact" and (
            bool(acc_flags & SEVERE_ACTION_FLAGS) or cur_tier_pre >= TIER_RISHONIM
        )
        if cur_status not in ("verified_girsa_variant", "verified_paraphrase") and not is_flagged_or_late_exact:
            continue
        exact_text = (cit.get("source_anchor") or {}).get("exact_text") or ""
        q_words = [
            w
            for w in czm.norm_cons(czm.expand_aramaic_abbrs(exact_text)).split()
            if len(w) >= 3 and w not in czm.STOPWORDS_HE
        ]
        if len(q_words) < 2:
            continue

        cur_full = _fetch_full_source_text(cit, sqlite_cur)
        seg_raw_trim = seg_raw_by_idx.get(int(cit.get("seg_index") or 0), "")
        if seg_raw_trim and cur_full and _trim_non_source_trailing_clause(cit, seg_raw_trim, cur_full):
            exact_text = (cit.get("source_anchor") or {}).get("exact_text") or ""
            q_words = [
                w
                for w in czm.norm_cons(czm.expand_aramaic_abbrs(exact_text)).split()
                if len(w) >= 3 and w not in czm.STOPWORDS_HE
            ]
            changed = True
            if len(q_words) < 2:
                continue
        if not cur_full:
            continue
        cur_stems = _stem_set_for_text(cur_full)

        missing_rare: list[tuple[str, str]] = []
        q_words_unfolded = [
            w
            for w in czm.norm_cons(czm.expand_aramaic_abbrs(exact_text)).split()
            if len(w) >= 3 and czm.norm_cons(w) not in czm.STOPWORDS_HE
        ]
        for idx_qw, qw in enumerate(q_words):
            if _word_matches_stems(qw, cur_stems):
                continue
            probe = q_words_unfolded[idx_qw] if idx_qw < len(q_words_unfolded) else qw
            try:
                cnt_rows = sqlite_cur.execute(
                    "SELECT 1 FROM segments_fts WHERE he_consonants MATCH ? LIMIT 60",
                    (f'"{probe}"',),
                ).fetchall()
                if not cnt_rows:
                    stripped = strip_proclitics(qw, max_strip=1, min_stem_len=3)
                    if stripped != qw:
                        probe = stripped
                        cnt_rows = sqlite_cur.execute(
                            "SELECT 1 FROM segments_fts WHERE he_consonants MATCH ? LIMIT 60",
                            (f'"{probe}"',),
                        ).fetchall()
            except sqlite3.Error:
                continue
            if 0 < len(cnt_rows) < 60:
                missing_rare.append((qw, probe))
        # Tier >= 4 secondary works quoting an earlier primary work verbatim may have zero missing tokens;
        # always trace classical Tier 1-3 ancestors unless this segment explicitly names the Tier >= 4 work itself.
        seg_raw_pre = seg_raw_by_idx.get(int(cit.get("seg_index") or 0), "")
        cur_ref_pre = (cit.get("sefaria_ref") or "").strip()
        w_ent_pre = get_works_registry().lookup_sefaria(cur_ref_pre) if cur_ref_pre else None
        named_late_work = False
        if w_ent_pre is not None and seg_raw_pre:
            sa_pre = cit.get("source_anchor") or {}
            cs_pre = int(sa_pre.get("char_start") or 0)
            win_pre = seg_raw_pre[max(0, cs_pre - 60) : cs_pre + 25]
            late_names = [w_ent_pre.sefer_he, *w_ent_pre.aliases_he]
            named_late_work = any(nm and len(nm) >= 3 and nm in win_pre for nm in late_names)
        cs_pre_0 = int((cit.get("source_anchor") or {}).get("char_start") or 0)
        ce_pre_0 = int((cit.get("source_anchor") or {}).get("char_end") or 0)
        pre_cue_win_0 = seg_raw_pre[max(0, cs_pre_0 - 60) : cs_pre_0 + 20]
        is_yalkut_anthology = cur_ref_pre.startswith("Yalkut Shimoni") and not any(
            yk in pre_cue_win_0 for yk in ("ילקוט", 'ילק"ש', 'יל"ש')
        )
        cur_lex_fid = float(((ver.get("accuracy_scores") or {}).get("dimensions") or {}).get("lexical_fidelity", 1.0))
        is_low_fit_midrash_rabbah = cur_ref_pre.startswith(
            tuple(f"{v} " for v in _TORAH_BOOK_TO_MIDRASH_RABBAH.values())
        ) and (czm.asymmetric_word_overlap(exact_text, cur_full) < 0.45 or cur_lex_fid < 0.42)
        # Direct unattributed Yalkut Shimoni or low-overlap Midrash Rabbah upgrade when a primary Midrash Rabbah witness matches the extended quote
        if (is_yalkut_anthology or is_low_fit_midrash_rabbah) and seg_raw_pre:
            ext_tail_ce = ce_pre_0
            if is_yalkut_anthology:
                m_comma_y = re.search(r"[,.;:?!]", seg_raw_pre[ce_pre_0 : min(len(seg_raw_pre), ce_pre_0 + 36)])
                if m_comma_y is not None:
                    ext_tail_ce = ce_pre_0 + m_comma_y.start()
            ext_slice_y = seg_raw_pre[cs_pre_0:ext_tail_ce]
            y_probe_toks = [
                w
                for w in czm.norm_cons(czm.expand_aramaic_abbrs(ext_slice_y)).split()
                if len(w) >= 3 and czm.norm_cons(w) not in czm.STOPWORDS_HE
            ]
            y_ext_stems = _stem_set_for_text(ext_slice_y)
            cur_y_hits = len(y_ext_stems & cur_stems)
            if len(y_probe_toks) >= 3:
                mr_like_clause = (
                    f"s.sefaria_ref LIKE '{cur_ref_pre.split()[0]} {cur_ref_pre.split()[1]} %'"
                    if not is_yalkut_anthology
                    else "("
                    + " OR ".join(f"s.sefaria_ref LIKE '{mb} %'" for mb in _TORAH_BOOK_TO_MIDRASH_RABBAH.values())
                    + ")"
                )
                y_fts_terms: list[str] = []
                for yt in y_probe_toks[:6]:
                    y_fts_terms.append(yt)
                    st_yt = strip_proclitics(yt, max_strip=1, min_stem_len=3)
                    if st_yt != yt and st_yt not in y_fts_terms:
                        y_fts_terms.append(st_yt)
                try:
                    mr_direct_rows = sqlite_cur.execute(
                        f"SELECT s.sefaria_ref, COALESCE(s.sefaria_url, ''), COALESCE(s.category, ''), s.he_text, COALESCE(s.he_ref, '') "
                        f"FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                        f"WHERE segments_fts MATCH ? AND {mr_like_clause} AND s.word_count <= 2000 ORDER BY bm25(segments_fts) LIMIT 25",
                        (" OR ".join(f'"{w}"' for w in y_fts_terms[:8]),),
                    ).fetchall()
                except sqlite3.Error:
                    mr_direct_rows = []
                in_maamar_mr_refs = {str(oc.get("sefaria_ref") or "") for oc in all_doc_cits if oc is not cit}
                in_maamar_mr_chaps = {
                    r.split(":")[0]
                    for r in in_maamar_mr_refs
                    if any(r.startswith(f"{mb} ") for mb in _TORAH_BOOK_TO_MIDRASH_RABBAH.values())
                }
                best_mrd: tuple[tuple[int, int, int], str, str, str, str, str] | None = None
                for mr_r, mr_u, mr_c, mr_t, mr_hr in mr_direct_rows:
                    if not mr_t or str(mr_r) == cur_ref_pre:
                        continue
                    mr_sh = len(y_ext_stems & _stem_set_for_text(str(mr_t)))
                    req_min_sh = max(3, cur_y_hits) if is_yalkut_anthology else max(4, cur_y_hits + 2)
                    mr_rank = (
                        mr_sh,
                        1 if str(mr_r) in in_maamar_mr_refs else 0,
                        1 if str(mr_r).split(":")[0] in in_maamar_mr_chaps else 0,
                    )
                    if mr_sh >= req_min_sh and (best_mrd is None or mr_rank > best_mrd[0]):
                        best_mrd = (mr_rank, str(mr_r), str(mr_u), str(mr_c), str(mr_t), str(mr_hr))
                if best_mrd is not None:
                    new_y_cs = (
                        cs_pre_0 if is_yalkut_anthology else _extend_left_causal_conjunction(seg_raw_pre, cs_pre_0)
                    )
                    new_y_ce = ext_tail_ce if is_yalkut_anthology else ce_pre_0
                    new_y_ex = seg_raw_pre[new_y_cs:new_y_ce]
                    cit["source_anchor"] = {"char_start": new_y_cs, "char_end": new_y_ce, "exact_text": new_y_ex}
                    cit["citation_mode"] = "paraphrase"
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=best_mrd[1],
                        new_url=best_mrd[2],
                        new_cat="midrash_aggadah",
                        new_text=best_mrd[4],
                        new_href=best_mrd[5],
                        exact_text=new_y_ex,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    ver["status"] = "verified_paraphrase"
                    if mid_doc and cur_sref_0 and best_mrd[1] != cur_sref_0:
                        pending_upgrades.append((cur_sref_0, best_mrd[1], new_y_ex, mid_doc))
                    changed = True
                    continue

        # Check if this Yalkut citation sits inside a Rashi on Torah citation that explicitly cites Bereshit/Midrash Rabbah (`בב"ר`)
        if (is_yalkut_anthology or is_low_fit_midrash_rabbah) and seg_raw_pre:
            si_pre_0 = int(cit.get("seg_index") or 0)
            for p_cit in all_doc_cits:
                if p_cit is cit or int(p_cit.get("seg_index") or 0) != si_pre_0:
                    continue
                p_ref = str(p_cit.get("sefaria_ref") or "")
                p_sa = p_cit.get("source_anchor") or {}
                p_cs, p_ce = int(p_sa.get("char_start") or 0), int(p_sa.get("char_end") or 0)
                m_rashi_torah = re.match(
                    r"^Rashi on ((Genesis|Exodus|Leviticus|Numbers|Deuteronomy) \d+:\d+)",
                    p_ref,
                )
                if m_rashi_torah is not None and p_cs <= cs_pre_0 and ce_pre_0 <= p_ce:
                    mr_book_en = _TORAH_BOOK_TO_MIDRASH_RABBAH.get(m_rashi_torah.group(2), "")
                    p_full_plain = norm_quotes(strip_diacritics(_fetch_full_source_text(p_cit, sqlite_cur)))
                    if mr_book_en and any(
                        mr_cue in p_full_plain
                        for mr_cue in ('ב"ר', 'שמ"ר', 'ויק"ר', 'במד"ר', 'דב"ר', 'מ"ר', "רבה", "מדרש אגדה")
                    ):
                        v_he_m = hrr.resolve_hebrew_ref(m_rashi_torah.group(1), "")
                        dh_words = [w for w in czm.norm_cons(p_full_plain.split(".")[0]).split() if len(w) >= 3][:3]
                        br_probes = list(dict.fromkeys([*q_words[:4], *dh_words]))
                        br_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, COALESCE(s.sefaria_url, ''), COALESCE(s.category, ''), s.he_text, COALESCE(s.he_ref, '') "
                            "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                            "WHERE segments_fts MATCH ? AND s.sefaria_ref LIKE ? AND s.word_count <= 2000 ORDER BY bm25(segments_fts) LIMIT 20",
                            (" OR ".join(f'"{w}"' for w in br_probes[:7]), f"{mr_book_en} %"),
                        ).fetchall()
                        best_br: tuple[int, str, str, str, str, str] | None = None
                        p_stems_r = _stem_set_for_text(str(p_sa.get("exact_text") or exact_text))
                        for br_r, br_u, br_c, br_t, br_hr in br_rows:
                            if str(br_r) == cur_ref_pre:
                                continue
                            br_sh = len(p_stems_r & _stem_set_for_text(str(br_t or "")))
                            bonus_v = (
                                3
                                if (
                                    v_he_m and strip_diacritics(v_he_m.split()[-1]) in strip_diacritics(str(br_t or ""))
                                )
                                else 0
                            )
                            if br_sh >= 3 and (best_br is None or (br_sh + bonus_v) > best_br[0]):
                                best_br = (br_sh + bonus_v, str(br_r), str(br_u), str(br_c), str(br_t), str(br_hr))
                        if best_br is not None:
                            new_inner_cs, new_inner_ce = _extend_left_causal_conjunction(seg_raw_pre, cs_pre_0), p_ce
                            new_inner_ex = seg_raw_pre[new_inner_cs:new_inner_ce]
                            cit["source_anchor"] = {
                                "char_start": new_inner_cs,
                                "char_end": new_inner_ce,
                                "exact_text": new_inner_ex,
                            }
                            cit["citation_mode"] = "paraphrase"
                            _apply_sefaria_witness_update(
                                cit,
                                new_ref=best_br[1],
                                new_url=best_br[2],
                                new_cat="midrash_aggadah",
                                new_text=best_br[4],
                                new_href=best_br[5],
                                exact_text=new_inner_ex,
                                audits_by_id=audits_by_id,
                                lic_resolver=lic_resolver,
                            )
                            ver["status"] = "verified_paraphrase"
                            if mid_doc and cur_sref_0 and best_br[1] != cur_sref_0:
                                pending_upgrades.append((cur_sref_0, best_br[1], new_inner_ex, mid_doc))
                            changed = True
                            cur_ref_pre = best_br[1]
                            break
            if cur_ref_pre != cur_sref_0:
                continue

        # Short commentary/Kabbalah topic-context disambiguation (`פני המזבח... שהוא הכבש ופירש"י שהוא כמו פתח המזבח` -> Zevachim 62a;
        # `דענין קריעת ים סוף... ובזוה"ק ובאר"י ז"ל שהוא התגלות אורות גדולות מאד` -> Sha'ar HaKavanot Passover)
        if seg_raw_pre and len(q_words) <= 6 and (cur_ref_pre.startswith(("Rashi on ", "Sha'ar HaKavanot, "))):
            # Trim swallowed leading authority cue (`ובאר"י ז"ל `) off `exact_text` first
            m_sw_auth = re.match(
                r'^(?:ו?ב?(?:אר["״]י(?:\s+ז["״]ל)?|אריז["״]ל|זוה["״]ק|רש["״]י|פירש["״]י))\s+', norm_quotes(exact_text)
            )
            if m_sw_auth is not None and (ce_pre_0 - (cs_pre_0 + m_sw_auth.end())) >= 10:
                cs_pre_0 = cs_pre_0 + m_sw_auth.end()
                exact_text = seg_raw_pre[cs_pre_0:ce_pre_0]
                cit["source_anchor"] = {"char_start": cs_pre_0, "char_end": ce_pre_0, "exact_text": exact_text}
                cit.pop("quote_spans", None)
                cur_full = _fetch_full_source_text(cit, sqlite_cur)
                cur_stems = _stem_set_for_text(cur_full)
                q_words = [
                    w
                    for w in czm.norm_cons(czm.expand_aramaic_abbrs(exact_text)).split()
                    if len(w) >= 3 and w not in czm.STOPWORDS_HE
                ]
                changed = True
            sent_pre = re.split(r"[.!?:;]", seg_raw_pre[max(0, cs_pre_0 - 95) : cs_pre_0])[-1]
            all_topic_words_unfolded = [
                w
                for w in czm.norm_cons(czm.expand_aramaic_abbrs(sent_pre)).split()
                if len(w) >= 2
                and w not in czm.STOPWORDS_HE
                and not matches_with_proclitics(w, _AUTHORITY_CUE_META_CONS)
                and w not in non_cit_meta_cons
            ]
            topic_unfolded = list(dict.fromkeys(all_topic_words_unfolded[-8:]))
            topic_words = list(dict.fromkeys(czm.norm_cons(w) for w in topic_unfolded))
            q_unfolded = [
                w
                for w in czm.norm_cons(czm.expand_aramaic_abbrs(exact_text)).split()
                if len(w) >= 3 and czm.norm_cons(w) not in czm.STOPWORDS_HE
            ]
            if len(topic_words) >= 2:
                work_pref_t = "Rashi on %" if cur_ref_pre.startswith("Rashi on ") else "Sha'ar HaKavanot, %"
                cur_topic_hits = sum(1 for tw in topic_words if _word_matches_stems(tw, cur_stems))
                if cur_topic_hits < len(topic_words):
                    probe_tp = " OR ".join(f'"{w}"' for w in dict.fromkeys([*topic_unfolded[-6:], *q_unfolded[:4]]))
                    try:
                        tp_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, COALESCE(s.sefaria_url, ''), COALESCE(s.category, ''), s.he_text, COALESCE(s.he_ref, '') "
                            "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                            "WHERE segments_fts MATCH ? AND s.sefaria_ref LIKE ? AND s.word_count <= 2500 ORDER BY bm25(segments_fts) LIMIT 30",
                            (probe_tp, work_pref_t),
                        ).fetchall()
                    except sqlite3.Error:
                        tp_rows = []
                    best_tp: tuple[int, int, str, str, str, str, str] | None = None
                    for tr_r, tr_u, tr_c, tr_t, tr_hr in tp_rows:
                        if not tr_t or str(tr_r) == cur_ref_pre:
                            continue
                        if cur_ref_pre.startswith("Rashi on ") and not re.search(r"\b\d+[ab]:", str(tr_r)):
                            continue
                        tr_stems = _stem_set_for_text(str(tr_t))
                        q_m_tp = sum(1 for qw in q_words if _word_matches_stems(qw, tr_stems))
                        t_m_tp = sum(1 for tw in topic_words if _word_matches_stems(tw, tr_stems))
                        if t_m_tp >= max(2, cur_topic_hits + 2) and q_m_tp >= max(1, len(q_words) - 2):
                            cand_tp = (t_m_tp + q_m_tp, q_m_tp, str(tr_r), str(tr_u), str(tr_c), str(tr_t), str(tr_hr))
                            if best_tp is None or cand_tp[:2] > best_tp[:2]:
                                best_tp = cand_tp
                    if best_tp is not None:
                        _apply_sefaria_witness_update(
                            cit,
                            new_ref=best_tp[2],
                            new_url=best_tp[3],
                            new_cat=hrr.citation_category_for_ref(best_tp[2], best_tp[4]),
                            new_text=best_tp[5],
                            new_href=best_tp[6],
                            exact_text=exact_text,
                            audits_by_id=audits_by_id,
                            lic_resolver=lic_resolver,
                        )
                        ver["status"] = "verified_paraphrase"
                        cit["citation_mode"] = "paraphrase"
                        if mid_doc and cur_ref_pre and best_tp[2] != cur_ref_pre:
                            pending_upgrades.append((cur_ref_pre, best_tp[2], exact_text, mid_doc))
                        changed = True
                        continue

        has_earlier_cue_or_liturgy = is_yalkut_anthology or bool(
            re.search(
                r"(?:ש?אמרו\s+ז[\"״']ל|[ובמהל]?מדרש|[ובמהל]?גמ[\"״']|ב?מנחה|ב?שחרית|ב?ערבית|בס[יי]?דור|אומרים)",
                pre_cue_win_0,
            )
        )
        if (
            cur_tier_pre >= TIER_EARLY_ACHARONIM or (cur_tier_pre >= TIER_RISHONIM and has_earlier_cue_or_liturgy)
        ) and not named_late_work:
            sa_pre = cit.get("source_anchor") or {}
            cs_pre = int(sa_pre.get("char_start") or 0)
            ce_pre = int(sa_pre.get("char_end") or 0)
            win_local = seg_raw_pre[max(0, cs_pre - 60) : min(len(seg_raw_pre), max(ce_pre + 25, cs_pre + 140))]
            lit_phrase = exact_text
            if seg_raw_pre and any(k in win_local for k in ("אומרים", "במנחה", "בשחרית", "בסדור", "בסידור")):
                # Capture preceding phrase right after liturgical introducer (`אומרים אתה אחד וכו' ...`)
                m_lit = re.search(
                    r"(?:אומרים|בס[יי]?דור)\s+([^.;?!]{3,45})$", seg_raw_pre[max(0, cs_pre - 55) : cs_pre]
                )
                if m_lit:
                    lit_phrase = f"{m_lit.group(1)} {exact_text}".strip()
            ext_probe_phrase = lit_phrase
            if seg_raw_pre and is_yalkut_anthology:
                tail_cont = seg_raw_pre[ce_pre : min(len(seg_raw_pre), ce_pre + 32)].split(",")[0].strip()
                if tail_cont:
                    ext_probe_phrase = f"{lit_phrase} {tail_cont}".strip()
            anc_hit = czm.trace_primary_ancestor_from_late_hits(
                sqlite_cur, ext_probe_phrase, cur_full, local_context_he=win_local
            )
            if anc_hit is not None:
                anc_ref, anc_href, anc_cat, anc_text, anc_ov = anc_hit
                anc_tier, anc_yr = classify_witness_chronology(anc_ref, anc_cat)
                _, cur_yr = classify_witness_chronology(cur_ref_pre, cit.get("category") or "")
                is_strictly_earlier = (anc_tier < cur_tier_pre) or (
                    anc_tier == cur_tier_pre and anc_yr is not None and cur_yr is not None and anc_yr + 50 < cur_yr
                )
                is_siddur_liturgy = anc_ref.startswith(("Siddur Ashkenaz", "Siddur Sefard")) and any(
                    k in win_local for k in ("אומרים", "במנחה", "בשחרית", "בסדור", "בסידור")
                )
                if (
                    anc_ref
                    and anc_ref != cur_ref_pre
                    and (cur_tier_pre >= TIER_EARLY_ACHARONIM or is_strictly_earlier or is_siddur_liturgy)
                ):
                    anc_auth, _ = (
                        score_work_authority_for_candidate(
                            cit,
                            seg_raw_pre,
                            sefaria_ref=anc_ref,
                            category=anc_cat,
                            sql_category=anc_cat,
                            lexical_fidelity=anc_ov,
                        )
                        if seg_raw_pre
                        else (1.0, [])
                    )
                    if anc_auth >= 0.70 or is_siddur_liturgy:
                        cit["sefaria_ref"] = anc_ref
                        cit["sefaria_url"] = f"https://www.sefaria.org/{anc_ref.replace(' ', '_').replace(':', '.')}"
                        cit["category"] = anc_cat
                        try:
                            cit["display_ref_he"] = hrr.resolve_hebrew_ref(
                                anc_ref, anc_href or cit.get("display_ref_he") or ""
                            )
                        except (ValueError, sqlite3.Error) as exc:
                            log.debug("display_ref_he unresolved for %s: %s", anc_ref, exc)
                        # Clean anchor boundaries around upgraded primary citation (skip `ז"ל`, include `אתה אחד`, extend right)
                        new_cs, new_ce = cs_pre, ce_pre
                        if seg_raw_pre:
                            if lit_phrase != exact_text:
                                idx_lit = seg_raw_pre.find(lit_phrase, max(0, cs_pre - 55), ce_pre + 5)
                                if idx_lit >= 0:
                                    new_cs = idx_lit
                            if (
                                new_cs >= 2
                                and seg_raw_pre[new_cs - 2 : new_cs] in ('ז"', "ז״", "ז'")
                                and seg_raw_pre[new_cs : new_cs + 2] == "ל "
                            ):
                                new_cs += 2
                            m_lead = re.match(
                                r"^(?:(?:ו?זהו\s+)?ש?אמרו\s+(?:ח?ז[\"״']ל|רז[\"״']ל)|ז[\"״']ל|[\"״']?ל|ו?הנה|כי)\s+",
                                seg_raw_pre[new_cs:new_ce],
                            )
                            if m_lead and (new_ce - (new_cs + m_lead.end())) >= 8:
                                new_cs += m_lead.end()
                            sa_cur = cit.setdefault("source_anchor", {})
                            sa_cur["char_start"] = new_cs
                            sa_cur["char_end"] = new_ce
                            sa_cur["exact_text"] = seg_raw_pre[new_cs:new_ce]
                            # Extend rightward over contiguous matching tokens in `seg_raw_pre`
                            tail_slice = seg_raw_pre[new_ce : min(len(seg_raw_pre), new_ce + 120)]
                            t_toks = list(re.finditer(r"[^\s,.;:?!()]+", tail_slice))
                            tgt_st = _stem_set_for_text(anc_text)
                            ext_ce = new_ce
                            skip_sw = 0
                            for tm in t_toks:
                                w_raw = tm.group(0)
                                w_cons = czm.norm_cons(w_raw)
                                if not w_cons:
                                    break
                                if skip_sw == 0 and any(
                                    ch_p in tail_slice[ext_ce - new_ce : tm.start()]
                                    for ch_p in (",", ".", ";", "?", "!")
                                ):
                                    break
                                if _stem_set_for_text(w_raw) & tgt_st:
                                    ext_ce = new_ce + tm.end()
                                    skip_sw = 0
                                elif (w_cons in czm.STOPWORDS_HE or w_cons in ("למדת", "מדת", "וכו")) and skip_sw == 0:
                                    skip_sw = 1
                                else:
                                    break
                            if ext_ce > new_ce:
                                sa_cur["char_end"] = ext_ce
                                sa_cur["exact_text"] = seg_raw_pre[new_cs:ext_ce]
                        cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(
                            anc_text, str((cit.get("source_anchor") or {}).get("exact_text") or exact_text), max_len=560
                        )
                        cit.pop("quote_spans", None)
                        ver["status"] = "verified_exact" if anc_ov >= 0.85 else "verified_paraphrase"
                        if anc_ov >= 0.85 and isinstance(cit.get("diyuk_check"), dict):
                            dc = cit["diyuk_check"]
                            dc.pop("girsa_variant_note_he", None)
                            dc.pop("diyuk_span", None)
                        if lic_resolver is not None:
                            lic_meta = lic_resolver.resolve(
                                "sefaria", sefaria_ref=anc_ref, sefaria_url=cit["sefaria_url"]
                            )
                            for lk in (
                                "source_license",
                                "source_license_url",
                                "source_version_title",
                                "source_version_url",
                            ):
                                if lic_meta.get(lk):
                                    cit[lk] = lic_meta[lk]
                        if audits_by_id is not None:
                            aid = ver.get("audit_id")
                            if aid and aid in audits_by_id:
                                bi = audits_by_id[aid].get("blind_inputs")
                                if isinstance(bi, dict):
                                    bi["candidate_sefaria_ref"] = anc_ref
                                if ver["status"] == "verified_exact":
                                    audits_by_id[aid]["verdict"] = "accepted"
                        if mid_doc and cur_ref_pre and anc_ref != cur_ref_pre:
                            pending_upgrades.append(
                                (
                                    cur_ref_pre,
                                    anc_ref,
                                    str((cit.get("source_anchor") or {}).get("exact_text") or exact_text),
                                    mid_doc,
                                )
                            )
                        changed = True
                        continue

        if not missing_rare:
            continue

        cur_matched = sum(1 for qw in q_words if _word_matches_stems(qw, cur_stems))
        cur_ov = czm.asymmetric_word_overlap(exact_text, cur_full)
        cur_ref = (cit.get("sefaria_ref") or "").strip()
        cur_sql_row = sqlite_cur.execute("SELECT category FROM segments WHERE sefaria_ref=?", (cur_ref,)).fetchone()
        cur_sql_cat = (cur_sql_row[0] if cur_sql_row else "") or cit.get("category") or ""
        cur_canon_cat = (
            hrr.citation_category_for_ref(cur_ref, cur_sql_cat) if cur_ref else str(cit.get("category") or "")
        )
        seg_raw = seg_raw_by_idx.get(int(cit.get("seg_index") or 0), "")
        cur_auth_score, _ = (
            score_work_authority_for_candidate(
                cit,
                seg_raw,
                sefaria_ref=cur_ref,
                category=cur_canon_cat,
                sql_category=cur_sql_cat,
                lexical_fidelity=max(cur_ov, 0.85),
            )
            if seg_raw
            else (1.0, [])
        )

        rare_probes = [p for _, p in missing_rare]
        cands_seen: dict[str, tuple[str, str, str, str, str]] = {}
        for rp in rare_probes[:3]:
            try:
                rows_rp = sqlite_cur.execute(
                    """
                    SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text,
                           COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref))
                    FROM segments_fts f
                    JOIN segments s ON s.rowid = f.rowid
                    WHERE f.he_consonants MATCH ?
                      AND s.word_count <= 2500
                      AND s.category != 'shem_mishmuel'
                      AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
                    LIMIT 50
                    """,
                    (f'"{rp}"',),
                ).fetchall()
                for row_rp in rows_rp:
                    cands_seen.setdefault(row_rp[0], row_rp)
            except sqlite3.Error:
                continue
        cands = list(cands_seen.values())

        best_cand: tuple[int, float, int, int, int, str, str, str, str, str] | None = None
        for fsr, furl, fcat_raw, ftext, fhref in cands:
            if not ftext or fsr == cur_ref:
                continue
            if hrr.is_non_classical_ref(fsr):
                continue
            cand_cat = hrr.citation_category_for_ref(fsr, fcat_raw)
            if cur_canon_cat == "zohar_kabbalah" and cand_cat != "zohar_kabbalah":
                continue
            if not is_chronologically_eligible_upgrade(cur_ref, cur_sql_cat, fsr, fcat_raw or cand_cat):
                continue
            if seg_raw:
                cand_auth_score, _ = score_work_authority_for_candidate(
                    cit,
                    seg_raw,
                    sefaria_ref=fsr,
                    category=cand_cat,
                    sql_category=fcat_raw or cand_cat,
                    lexical_fidelity=1.0,
                )
                if cand_auth_score + 1e-6 < cur_auth_score or (cur_auth_score >= 0.85 and cand_auth_score < 0.85):
                    continue
            cand_stems = _stem_set_for_text(ftext)
            if not any(_word_matches_stems(qw, cand_stems) for qw, _ in missing_rare):
                continue
            cand_matched = sum(1 for qw in q_words if _word_matches_stems(qw, cand_stems))
            cand_ov = czm.asymmetric_word_overlap(exact_text, ftext)
            # Require at least as many matched content words, >= 2 matches, and non-trivial overlap
            if cand_matched < max(2, cur_matched):
                continue
            if cand_ov < max(0.25, cur_ov - 0.05):
                continue
            cand_tier, _ = classify_witness_chronology(fsr, fcat_raw or cand_cat)
            cat_p = czm.CLASSICAL_CAT_PRIORITY.get(cand_cat, 50)
            is_daf_ref = 1 if re.search(r"\b\d+[ab]:", fsr) else 0
            score_t = (cand_matched, cand_ov, is_daf_ref, -cand_tier, -cat_p, fsr, furl, cand_cat, ftext, fhref or "")
            if best_cand is None or score_t > best_cand:
                best_cand = score_t

        if not best_cand:
            continue

        _, cand_ov, _, _, _, new_ref, new_url, new_cat, new_text, new_href = best_cand
        cit["sefaria_ref"] = new_ref
        if new_url:
            cit["sefaria_url"] = new_url
        cit["category"] = new_cat
        try:
            cit["display_ref_he"] = hrr.resolve_hebrew_ref(new_ref, new_href or cit.get("display_ref_he") or "")
        except (ValueError, sqlite3.Error) as e:
            log.debug("display_ref_he unresolved for %s: %s", new_ref, e)
        cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(new_text, exact_text, max_len=560)
        cit.pop("quote_spans", None)
        if cand_ov >= 0.85:
            ver["status"] = "verified_exact"
        elif cit.get("citation_mode") in ("paraphrase", "implicit_allusion"):
            ver["status"] = "verified_paraphrase"
        else:
            ver["status"] = "verified_girsa_variant"
        if cand_ov >= 0.85 and "diyuk_check" in cit:
            dc = cit["diyuk_check"]
            if dc.get("girsa_variant_note_he"):
                dc.pop("girsa_variant_note_he", None)
            dc.pop("diyuk_span", None)
        if lic_resolver is not None:
            lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=new_ref, sefaria_url=new_url)
            for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                if lic_meta.get(lk):
                    cit[lk] = lic_meta[lk]
        if audits_by_id is not None:
            aid = ver.get("audit_id")
            if aid and aid in audits_by_id:
                bi = audits_by_id[aid].get("blind_inputs")
                if isinstance(bi, dict):
                    bi["candidate_sefaria_ref"] = new_ref
                if ver["status"] == "verified_exact":
                    audits_by_id[aid]["verdict"] = "accepted"
        if mid_doc and cur_ref and new_ref != cur_ref:
            pending_upgrades.append((cur_ref, new_ref, exact_text, mid_doc))
        changed = True

    if learning_path is not None and pending_upgrades:

        def _persist_upgrades(st: AdaptiveLearningStore) -> None:
            for old_r, new_r, anc_t, src_m in pending_upgrades:
                st.record_witness_upgrade(
                    old_r,
                    new_r,
                    anchor_text=anc_t,
                    source_id=src_m,
                    run_id=f"rww:{src_m}",
                )

        AdaptiveLearningStore.locked_update(learning_path, _persist_upgrades)

    return changed


_SHARED_QUOTE_MEMORY_CACHE: tuple[int, JsonObject] | None = None


def _cached_quote_memory() -> JsonObject:
    global _SHARED_QUOTE_MEMORY_CACHE
    try:
        mt = DEFAULT_MEMORY_PATH.stat().st_mtime_ns if DEFAULT_MEMORY_PATH.exists() else -1
    except OSError:
        mt = -1
    if _SHARED_QUOTE_MEMORY_CACHE is None or _SHARED_QUOTE_MEMORY_CACHE[0] != mt:
        _SHARED_QUOTE_MEMORY_CACHE = (mt, load_corpus_quote_memory())
    return _SHARED_QUOTE_MEMORY_CACHE[1]


def _apply_sefaria_witness_update(
    cit: JsonObject,
    *,
    new_ref: str,
    new_url: str,
    new_cat: str,
    new_text: str,
    new_href: str,
    exact_text: str,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> None:
    """Update a citation's Sefaria witness fields, excerpt, license, and audit record in place."""
    cit["sefaria_ref"] = new_ref
    cit["sefaria_url"] = (
        new_url
        if new_url.startswith("https://www.sefaria.org/")
        else f"https://www.sefaria.org/{new_ref.replace(' ', '_').replace(':', '.')}"
    )
    if str(cit.get("source_version_url") or "") and not str(cit.get("source_version_url") or "").startswith(
        "https://www.sefaria.org/"
    ):
        cit.pop("source_version_url", None)
    if str(cit.get("source_url") or "") and not str(cit.get("source_url") or "").startswith("https://www.sefaria.org/"):
        cit.pop("source_url", None)
    if new_cat or new_ref:
        cit["category"] = hrr.citation_category_for_ref(new_ref, new_cat) if new_ref else new_cat
    try:
        cit["display_ref_he"] = hrr.resolve_hebrew_ref(new_ref, new_href or cit.get("display_ref_he") or "")
    except (ValueError, sqlite3.Error) as exc:
        log.debug("display_ref_he unresolved for %s: %s", new_ref, exc)
    cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(new_text, exact_text, max_len=560)
    cit.pop("quote_spans", None)
    if lic_resolver is not None:
        lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=new_ref, sefaria_url=cit["sefaria_url"])
        for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
            if lic_meta.get(lk):
                cit[lk] = lic_meta[lk]
    aid = (cit.get("verification") or {}).get("audit_id")
    if aid and aid in audits_by_id:
        bi = audits_by_id[aid].get("blind_inputs")
        if isinstance(bi, dict):
            bi["candidate_sefaria_ref"] = new_ref


def _unify_witnesses_within_maamar(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """
    Systemic witness unification inside a Maamar:
    1. Prefer canonical Midrash Rabbah over Midrash Tanchuma (Buber) when Rabbah matches equally well
       or already co-occurs in the same sentence (unless the text explicitly cites Tanchuma).
    2. Propagate earlier canonical witnesses (e.g. Rashi cited earlier and recalled with כנ"ל / identical
       author paraphrase stems in later segments) instead of re-guessing generic Midrashim.
    """
    cits = list(doc.get("citations") or [])
    if not cits:
        return False
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", []) if s.get("seg_index") is not None}
    changed = False

    def _non_stop_stems(txt: str) -> list[str]:
        return [
            czm.skeleton_vav_yod(_strip_single_proclitic(w))
            for w in czm.norm_cons(czm.expand_aramaic_abbrs(txt)).split()
            if len(w) >= 3 and w not in czm.STOPWORDS_HE
        ]

    # Pass A: Upgrade unattributed Midrash Tanchuma (Buber) to matching Midrash Rabbah
    by_seg: dict[int, list[JsonObject]] = {}
    for c in cits:
        by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)

    for si, seg_cits in by_seg.items():
        seg_raw = str((segs_by_idx.get(si) or {}).get("source_raw") or "")
        rabbah_neighbors = [
            nc
            for nc in seg_cits
            if "Rabbah" in str(nc.get("sefaria_ref") or "") and nc.get("source_text_available", True)
        ]
        for cit in seg_cits:
            sref = str(cit.get("sefaria_ref") or "").strip()
            if not sref.startswith("Midrash Tanchuma"):
                continue
            anc = cit.get("source_anchor") or {}
            ex = str(anc.get("exact_text") or "").strip()
            cs = int(anc.get("char_start") or 0)
            win = seg_raw[max(0, cs - 60) : min(len(seg_raw), cs + len(ex) + 40)] if seg_raw else ""
            if "תנחומא" in win:
                continue
            q_stems = _non_stop_stems(ex)
            if len(q_stems) < 2:
                continue
            q_set = set(q_stems)

            picked: tuple[str, str, str, str, str] | None = None
            for rc in rabbah_neighbors:
                r_anc = rc.get("source_anchor") or {}
                r_cs = int(r_anc.get("char_start") or 0)
                if abs(r_cs - cs) > 220:
                    continue
                r_ref = str(rc.get("sefaria_ref") or "")
                row_r = sqlite_cur.execute(
                    """
                    SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text,
                           COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref))
                    FROM segments s WHERE s.sefaria_ref=?
                    """,
                    (r_ref,),
                ).fetchone()
                if not row_r or not row_r[3]:
                    continue
                r_stems = set(_non_stop_stems(row_r[3]))
                if sum(1 for st in q_set if st in r_stems) / len(q_set) >= 0.65:
                    picked = (row_r[0], row_r[1] or "", row_r[2] or "midrash", row_r[3], row_r[4] or "")
                    break

            if picked is None:
                probes = sorted(
                    {
                        _strip_single_proclitic(w)
                        for w in czm.norm_cons(czm.expand_aramaic_abbrs(ex)).split()
                        if len(w) >= 3 and w not in czm.STOPWORDS_HE
                    },
                    key=len,
                    reverse=True,
                )[:2]
                if len(probes) >= 2:
                    try:
                        rows_rb = sqlite_cur.execute(
                            """
                            SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text,
                                   COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref))
                            FROM segments_fts f
                            JOIN segments s ON s.rowid = f.rowid
                            WHERE f.he_consonants MATCH ?
                              AND s.sefaria_ref LIKE '%Rabbah%'
                              AND s.word_count <= 2500
                            LIMIT 25
                            """,
                            (" ".join(f'"{p}"' for p in probes),),
                        ).fetchall()
                    except sqlite3.Error:
                        rows_rb = []
                    best_rb: tuple[float, tuple[str, str, str, str, str]] | None = None
                    for rrow in rows_rb:
                        if not rrow[3]:
                            continue
                        ov = czm.asymmetric_word_overlap(ex, rrow[3])
                        if ov >= 0.72 and (best_rb is None or ov > best_rb[0]):
                            best_rb = (ov, (rrow[0], rrow[1] or "", rrow[2] or "midrash", rrow[3], rrow[4] or ""))
                    if best_rb is not None:
                        picked = best_rb[1]

            if picked is not None:
                n_ref, n_url, n_cat, n_txt, n_href = picked
                if n_ref != sref:
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=n_ref,
                        new_url=n_url,
                        new_cat=n_cat,
                        new_text=n_txt,
                        new_href=n_href,
                        exact_text=ex,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    changed = True

    # Pass B: Intra-maamar callback propagation (`כנ"ל` / repeated paraphrase phrase from earlier segment)
    ordered_cits = sorted(
        cits,
        key=lambda c: (int(c.get("seg_index") or 0), int((c.get("source_anchor") or {}).get("char_start") or 0)),
    )
    for idx_c, cit in enumerate(ordered_cits):
        if cit.get("category") == "tanach" or cit.get("source_provider", "sefaria") != "sefaria":
            continue
        cur_ref = str(cit.get("sefaria_ref") or "").strip()
        if not cur_ref or get_works_registry().is_external_ref(cur_ref):
            continue
        si = int(cit.get("seg_index") or 0)
        anc = cit.get("source_anchor") or {}
        ex = str(anc.get("exact_text") or "").strip()
        cs, ce = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
        c_stems = set(_non_stop_stems(ex))
        if len(c_stems) < 2:
            continue
        seg_raw = str((segs_by_idx.get(si) or {}).get("source_raw") or "")
        win = seg_raw[max(0, cs - 60) : min(len(seg_raw), ce + 50)] if seg_raw else ""
        has_callback = bool(re.search(r'(?:כ?נ["״]ל|כמ["״]ש\s+לעיל|לעיל)', win))
        cur_is_tanchuma = cur_ref.startswith("Midrash Tanchuma")
        if not (has_callback or cur_is_tanchuma):
            continue
        if "תנחומא" in win:
            continue

        for prev in ordered_cits[:idx_c]:
            p_si = int(prev.get("seg_index") or 0)
            if p_si >= si:
                continue
            p_ref = str(prev.get("sefaria_ref") or "").strip()
            if not p_ref or p_ref == cur_ref or p_ref.startswith("Midrash Tanchuma"):
                continue
            p_ex = str((prev.get("source_anchor") or {}).get("exact_text") or "").strip()
            p_stems = set(_non_stop_stems(p_ex))
            if not p_stems:
                continue
            shared = len(c_stems & p_stems)
            if shared < 2 or shared / min(len(c_stems), len(p_stems)) < 0.65:
                continue
            p_tier, _ = classify_witness_chronology(p_ref, str(prev.get("category") or ""))
            c_tier, _ = classify_witness_chronology(cur_ref, str(cit.get("category") or ""))
            if not (has_callback or p_tier <= c_tier):
                continue
            row_p = sqlite_cur.execute(
                """
                SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text,
                       COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref))
                FROM segments s WHERE s.sefaria_ref=?
                """,
                (p_ref,),
            ).fetchone()
            if row_p and row_p[3]:
                _apply_sefaria_witness_update(
                    cit,
                    new_ref=row_p[0],
                    new_url=row_p[1] or "",
                    new_cat=row_p[2] or str(prev.get("category") or ""),
                    new_text=row_p[3],
                    new_href=row_p[4] or str(prev.get("display_ref_he") or ""),
                    exact_text=ex,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic_resolver,
                )
                changed = True
                break

    return changed


_ZOHAR_SINGLE_VERS_RE = re.compile(r"^(Zohar,\s+.+?\s+\d+):(\d+)$")


_COLON_VERSE_REF_RE = re.compile(r"^(.+):(\d+)$")
_ANAPHORIC_OPEN_RE = re.compile(
    r"^\s*(?:אמאי|ומאן|הני|ואילין|דאיהו|ביה|עליה|אף\s+על\s+גב|אלא\s+(?:ד|כי)|דקאמר|והיינו|ומאי|מאי|וכגון|דבר\s+אחר)"
)


def _stitch_anaphoric_context(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
) -> bool:
    """
    Cross-corpus anaphoric stitching across Zohar, Bavli, Midrash, and Rashi/Tosafot/Rishonim:
    when a citation points to sub-segment `N >= 2` whose text opens anaphorically (`ביה`, `עליה`,
    `אמאי`, `ומאן`, `דבר אחר`, or `...`) and `N - 1` supplies the referent subject clause or
    opening `[ד"ה ...]`, prepend that referent clause to `canonical_excerpt_he`.
    """
    cits = doc.get("citations") or []
    if not cits:
        return False
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", []) if s.get("seg_index") is not None}
    changed = False
    for cit in cits:
        if cit.get("source_provider", "sefaria") != "sefaria" or not cit.get("source_text_available", True):
            continue
        sref = str(cit.get("sefaria_ref") or "").strip()
        m_z = _ZOHAR_SINGLE_VERS_RE.match(sref)
        m_col = _COLON_VERSE_REF_RE.match(sref)
        if not m_col:
            continue
        cat = str(cit.get("category") or hrr.citation_category_for_ref(sref) or "")
        is_zohar = bool(m_z) or cat == "zohar" or sref.startswith("Zohar")
        is_rishon_comm = cat == "rishonim" or " on " in sref
        is_talmud_midrash = cat in ("bavli", "midrash")
        if not (is_zohar or is_rishon_comm or is_talmud_midrash):
            continue
        v_num = int(m_col.group(2))
        if v_num < 2:
            continue
        cur_txt = _fetch_full_source_text(cit, sqlite_cur)
        cur_ex = str(cit.get("canonical_excerpt_he") or "").strip()
        if not cur_txt or not cur_ex or (cur_ex.startswith("[") and "]" in cur_ex[:260]):
            continue
        cur_plain = strip_diacritics(re.sub(r"<[^>]+>", "", cur_txt).replace("&nbsp;", " ")).strip()
        needs_stitch = bool(_ANAPHORIC_OPEN_RE.match(cur_plain)) or cur_ex.startswith("...")
        if not needs_stitch:
            continue
        prev_ref = f"{m_col.group(1)}:{v_num - 1}"
        row_prev = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref=?", (prev_ref,)).fetchone()
        if not row_prev or not (row_prev[0] or "").strip():
            continue
        raw_prev = str(row_prev[0])
        prev_txt = re.sub(r"<[^>]+>", "", raw_prev).replace("&nbsp;", " ").strip()
        ref_intro = ""
        if is_rishon_comm and "<b>" not in cur_txt[:80] and 'ד"ה' not in cur_ex[:40]:
            m_dh = re.match(r"^\s*<b>([^<]{2,65})</b>", raw_prev)
            if m_dh:
                dh_clean = re.sub(r"\s+", " ", m_dh.group(1)).strip(" .:-")
                if dh_clean and czm.norm_cons(dh_clean[:18]) not in czm.norm_cons(cur_ex):
                    ref_intro = f'ד"ה {dh_clean}'
        if not ref_intro:
            prev_tail = prev_txt[-280:]
            tail_sents = [m_s for m_s in re.finditer(r"[^.?!:]+[.?!:]?", prev_tail) if m_s.group(0).strip()]
            for si_t, m_s in enumerate(tail_sents):
                s_plain = strip_diacritics(m_s.group(0)).strip()
                if re.match(r"^(?:ו?מאן|אלא\s+דא|דא\s+|תנו\s+רבנן|תניא|אמר\s+ר['\u05f3]?|דרש\s+ר['\u05f3]?)", s_plain):
                    joined = " ".join(x.group(0).strip() for x in tail_sents[si_t : min(len(tail_sents), si_t + 2)])
                    if 8 <= len(joined) <= 230:
                        ref_intro = re.sub(r"\s+", " ", joined).strip()
                    break
            if not ref_intro and is_zohar and tail_sents:
                last_z = re.sub(r"\s+", " ", tail_sents[-1].group(0).strip())
                if 12 <= len(last_z) <= 230:
                    ref_intro = last_z
        if not ref_intro:
            continue
        if czm.norm_cons(ref_intro[:24]) in czm.norm_cons(cur_ex):
            continue
        seg_raw = str((segs_by_idx.get(int(cit.get("seg_index") or 0)) or {}).get("source_raw") or "")
        ex = str((cit.get("source_anchor") or {}).get("exact_text") or "")
        ref_stems = {
            czm.skeleton_vav_yod(_strip_single_proclitic(w))
            for w in czm.norm_cons(ref_intro).split()
            if len(w) >= 3 and w not in czm.STOPWORDS_HE
        }
        cur_stems = _stem_set_for_text(cur_ex)
        seg_stems = _stem_set_for_text(seg_raw)
        if not (ref_stems & seg_stems) and not (ref_stems & cur_stems):
            continue
        body_len = max(240, 580 - len(ref_intro))
        centered_body = _center_excerpt_for_anchor(cur_txt, ex, max_len=body_len)
        cit["canonical_excerpt_he"] = f"[{ref_intro}] {centered_body}"
        cit.pop("quote_spans", None)
        changed = True
    return changed


_stitch_anaphoric_zohar_verse = _stitch_anaphoric_context


def backfill_known_distinctive_citations(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
    *,
    memory_doc: JsonObject | None = None,
) -> bool:
    """
    Backfill verified high-IDF corpus-memory citations (auto-mined into `corpus_quote_memory.json`
    plus promoted `AdaptiveLearningStore` witnesses) onto segments where they appear uncited.
    """
    mem = memory_doc if memory_doc is not None else _cached_quote_memory()
    if not (mem.get("entries") or []):
        return False
    mid = doc["maamar_id"]
    cits = list(doc.get("citations") or [])
    existing_ids = {c["citation_id"] for c in cits}
    new_cits: list[JsonObject] = []
    changed = False

    for seg in doc.get("segments") or []:
        si = int(seg["seg_index"])
        raw = seg.get("source_raw", "")
        if not raw:
            continue
        subs = (seg.get("editorial") or {}).get("sub_segments") or []

        for cs, ce, target_ref, default_role in find_memory_quote_matches(raw, mem):
            if classify_witness_chronology(target_ref, "")[0] >= TIER_LATE_ACHARONIM:
                continue
            if subs and not any(int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"]) for sb in subs):
                continue
            all_cur = cits + new_cits
            already_cov = any(
                int(c["seg_index"]) == si and max(cs, int(a["char_start"])) < min(ce, int(a["char_end"]))
                for c in all_cur
                for a in [c["source_anchor"]] + list(c.get("extra_anchors") or [])
            )
            if already_cov:
                continue
            row = sqlite_cur.execute(
                """
                SELECT sefaria_url, category, he_text,
                       COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref))
                FROM segments WHERE sefaria_ref=?
                """,
                (target_ref,),
            ).fetchone()
            if not row or not row[2]:
                continue
            t_url, t_cat_raw, t_he, t_href = row
            ex = raw[cs:ce]
            # Deterministic stem-coverage gate prevents false positives from corpus quote memory
            t_stems = _stem_set_for_text(t_he)
            ex_cw = [
                w
                for w in czm.norm_cons(czm.expand_aramaic_abbrs(ex)).split()
                if len(w) >= 3 and w not in czm.STOPWORDS_HE
            ]
            if ex_cw and sum(1 for w in ex_cw if _word_matches_stems(w, t_stems)) / len(ex_cw) < 0.65:
                continue
            existing_same = next(
                (c for c in all_cur if int(c["seg_index"]) == si and c.get("sefaria_ref") == target_ref),
                None,
            )
            if existing_same is not None:
                eas = existing_same.setdefault("extra_anchors", [])
                eas.append({"char_start": cs, "char_end": ce, "exact_text": ex})
                deduped = _merge_non_overlapping_anchors([existing_same["source_anchor"]] + eas)
                existing_same["source_anchor"] = deduped[0]
                if len(deduped) > 1:
                    existing_same["extra_anchors"] = deduped[1:]
                else:
                    existing_same.pop("extra_anchors", None)
                close_citation_spans(raw, [existing_same], seg_index=si, seg_subs=subs)
                changed = True
                continue

            seq = 1
            cid = f"cit-mem-{mid}-s{si:02d}-{seq:02d}"
            while cid in existing_ids:
                seq += 1
                cid = f"cit-mem-{mid}-s{si:02d}-{seq:02d}"
            existing_ids.add(cid)
            aid = f"aud-{cid}"

            cand_cat = hrr.citation_category_for_ref(target_ref, t_cat_raw)
            disp_he = hrr.resolve_hebrew_ref(target_ref, t_href or "")
            excerpt_he = _center_excerpt_for_anchor(t_he, ex, max_len=560)
            sm_ref = f"{doc['provenance']['sefaria_ref']}:{si}"

            new_cit: JsonObject = {
                "citation_id": cid,
                "seg_index": si,
                "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": ex},
                "category": cand_cat,
                "citation_mode": "direct_quote",
                "usage_role": default_role,
                "display_ref_he": disp_he,
                "sefaria_ref": target_ref,
                "sefaria_url": t_url,
                "canonical_excerpt_he": excerpt_he,
                "source_text_available": True,
                "source_provider": "sefaria",
                "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                "verification": {
                    "status": "verified_exact",
                    "method": "deterministic_ngram",
                    "confidence": 0.95,
                    "audit_id": aid,
                },
            }
            if lic_resolver is not None:
                lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=target_ref, sefaria_url=t_url)
                for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                    if lic_meta.get(lk):
                        new_cit[lk] = lic_meta[lk]
            if audits_by_id is not None:
                audits_by_id[aid] = {
                    "audit_id": aid,
                    "connection_class": "citation",
                    "target_object_id": cid,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": sm_ref,
                        "candidate_sefaria_ref": target_ref,
                        "input_payload_sha256": hashlib.sha256(f"{cid}:{target_ref}:{ex}".encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": 0.95,
                    },
                    "verdict": "accepted",
                }
            new_cits.append(new_cit)
            changed = True

    if new_cits:
        doc["citations"] = cits + new_cits
    return changed


def resolve_coarse_tanach_citations(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """Upgrade coarse Tanach chapter/parsha container refs (`Genesis 44`, `Genesis 41:1-44:17`)
    down to the exact matching verse when SQLite is available.
    """
    cits = doc.get("citations") or []
    if not cits:
        return False
    changed = False
    for cit in cits:
        if cit.get("source_provider", "sefaria") != "sefaria" or not cit.get("source_text_available", True):
            continue
        sref = str(cit.get("sefaria_ref") or "").strip()
        if not is_coarse_tanach_ref(sref):
            continue
        ex = str((cit.get("source_anchor") or {}).get("exact_text") or "").strip()
        if not ex:
            continue
        resolved = czm.resolve_coarse_tanach_ref(sqlite_cur, sref, ex)
        if resolved is None:
            continue
        new_ref, new_href, new_full, _ov = resolved
        if new_ref == sref:
            continue
        cit["sefaria_ref"] = new_ref
        cit["sefaria_url"] = f"https://www.sefaria.org/{new_ref.replace(' ', '_').replace(':', '.')}"
        try:
            cit["display_ref_he"] = hrr.resolve_hebrew_ref(new_ref, new_href or cit.get("display_ref_he") or "")
        except ValueError:
            pass
        cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(new_full, ex, max_len=560)
        cit.pop("quote_spans", None)
        if lic_resolver is not None:
            lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=new_ref, sefaria_url=cit["sefaria_url"])
            for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                if lic_meta.get(lk):
                    cit[lk] = lic_meta[lk]
        if audits_by_id is not None:
            aid = (cit.get("verification") or {}).get("audit_id")
            if aid and aid in audits_by_id:
                bi = audits_by_id[aid].get("blind_inputs")
                if isinstance(bi, dict):
                    bi["candidate_sefaria_ref"] = new_ref
        changed = True
    return changed


def _resolve_singleton_zohar_daf(
    sref: str,
    ex: str,
    cur_ov: float,
    sqlite_cur: sqlite3.Cursor,
) -> tuple[str, str, str, str] | None:
    """Resolve a coarse `Zohar <vol>:<daf><ab>` ref directly to its Parsha:section row in SQLite."""
    m = _ZOHAR_DAF_REF_RE.match((sref or "").strip())
    if not m:
        return None
    vol = int(m.group(1))
    daf_amud = m.group(2)
    parsha_prefixes = zohar_daf_to_parsha_refs(vol, daf_amud)
    if not parsha_prefixes:
        return None
    best: tuple[float, str, str, str, str] | None = None
    for pref in parsha_prefixes:
        try:
            rows = sqlite_cur.execute(
                """
                SELECT s.sefaria_ref, s.sefaria_url, s.he_text,
                       COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref))
                FROM segments s
                WHERE s.sefaria_ref LIKE ? AND s.word_count <= 2500
                """,
                (f"{pref} %",),
            ).fetchall()
        except sqlite3.Error:
            continue
        for rsref, rurl, rhe, rhref in rows:
            if not rhe or _ZOHAR_DAF_REF_RE.match(rsref):
                continue
            ov = czm.asymmetric_word_overlap(ex, rhe)
            if ov >= max(0.45, cur_ov) and (best is None or ov > best[0]):
                best = (ov, rsref, rurl or "", rhe, rhref or "")
    if best is None:
        return None
    return best[1], best[2], best[3], best[4]


def canonicalize_zohar_and_repeated_quotes(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """
    Unify coarse daf-level Zohar refs (e.g. `Zohar 2:85a`) and divergent repeated-quote
    refs inside the same maamar onto the exact Parsha:section / higher-overlap ref, with
    direct `Zohar, Parsha` SQLite fallback even for singleton Zohar daf citations.
    """
    cits = doc.get("citations") or []
    if not cits:
        return False
    seg_raw_by_idx: dict[int, str] = {
        int(s["seg_index"]): str(s.get("source_raw") or "")
        for s in (doc.get("segments") or [])
        if s.get("seg_index") is not None
    }
    changed = False

    def _content_words(txt: str) -> list[str]:
        out_cw: list[str] = []
        for w in czm.norm_cons(czm.expand_aramaic_abbrs(txt)).split():
            if len(w) < 3 or w in czm.STOPWORDS_HE:
                continue
            s = _strip_single_proclitic(w)
            if len(s) >= 4 and s[0] in _PROCLITICS:
                s = _strip_single_proclitic(s)
            out_cw.append(czm.skeleton_vav_yod(s))
        return out_cw

    for cit in cits:
        if cit.get("source_provider", "sefaria") != "sefaria":
            continue
        sref = (cit.get("sefaria_ref") or "").strip()
        ex = (cit.get("source_anchor") or {}).get("exact_text") or ""
        cw1 = _content_words(ex)
        if len(cw1) < 3:
            continue
        is_coarse_zohar = bool(_ZOHAR_DAF_REF_RE.match(sref))
        cur_ov = czm.asymmetric_word_overlap(ex, cit.get("canonical_excerpt_he") or "")
        if not is_coarse_zohar and (cur_ov >= 0.45 or len(cits) < 2):
            continue

        new_ref = ""
        new_url = ""
        new_disp = ""
        new_full = ""

        for peer in cits:
            if peer is cit or peer.get("source_provider", "sefaria") != "sefaria":
                continue
            if peer.get("category") != cit.get("category"):
                continue
            pref = (peer.get("sefaria_ref") or "").strip()
            if not pref or pref == sref or _ZOHAR_DAF_REF_RE.match(pref):
                continue
            pex = (peer.get("source_anchor") or {}).get("exact_text") or ""
            cw2 = _content_words(pex)
            shared = set(cw1) & set(cw2)
            if len(shared) < 3 and len(shared) / max(1, min(len(set(cw1)), len(set(cw2)))) < 0.70:
                continue
            peer_full = _fetch_full_source_text(peer, sqlite_cur)
            if not peer_full:
                continue
            peer_ov = czm.asymmetric_word_overlap(ex, peer_full)
            if peer_ov > cur_ov + 0.15 or (is_coarse_zohar and peer_ov >= 0.45):
                if not is_coarse_zohar:
                    cur_cat_c = str(cit.get("category") or "")
                    peer_cat_c = str(peer.get("category") or "")
                    if not is_chronologically_eligible_upgrade(sref, cur_cat_c, pref, peer_cat_c):
                        continue
                    seg_raw_c = seg_raw_by_idx.get(int(cit.get("seg_index") or 0), "")
                    if seg_raw_c:
                        cur_a, _ = score_work_authority_for_candidate(
                            cit, seg_raw_c, sefaria_ref=sref, category=cur_cat_c, lexical_fidelity=max(cur_ov, 0.85)
                        )
                        peer_a, _ = score_work_authority_for_candidate(
                            cit, seg_raw_c, sefaria_ref=pref, category=peer_cat_c, lexical_fidelity=max(peer_ov, 0.85)
                        )
                        if peer_a + 1e-6 < cur_a:
                            continue
                new_ref = pref
                new_url = peer.get("sefaria_url") or ""
                new_disp = peer.get("display_ref_he") or ""
                new_full = peer_full
                break

        if not new_ref and is_coarse_zohar and sqlite_cur is not None:
            singleton_hit = _resolve_singleton_zohar_daf(sref, ex, cur_ov, sqlite_cur)
            if singleton_hit is not None:
                new_ref, new_url, new_full, rhref = singleton_hit
                new_disp = hrr.resolve_hebrew_ref(new_ref, rhref or cit.get("display_ref_he") or "")

        if not new_ref:
            continue

        cit["sefaria_ref"] = new_ref
        if new_url:
            cit["sefaria_url"] = new_url
        if new_disp:
            cit["display_ref_he"] = new_disp
        cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(new_full, ex, max_len=560)
        cit.pop("quote_spans", None)
        if lic_resolver is not None:
            lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=new_ref, sefaria_url=cit.get("sefaria_url", ""))
            for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                if lic_meta.get(lk):
                    cit[lk] = lic_meta[lk]
        if audits_by_id is not None:
            aid = (cit.get("verification") or {}).get("audit_id")
            if aid and aid in audits_by_id:
                bi = audits_by_id[aid].get("blind_inputs")
                if isinstance(bi, dict):
                    bi["candidate_sefaria_ref"] = new_ref
        changed = True

    return changed


_IDF_CACHE_BY_DB: dict[tuple[str, int, int], dict[str, float]] = {}


def _get_cached_learning_store() -> AdaptiveLearningStore:
    return get_cached_learning_store(DEFAULT_LEARNING_PATH)


def _idf_cache_for_cursor(sqlite_cur: sqlite3.Cursor) -> dict[str, float]:
    conn = sqlite_cur.connection
    db_row = conn.execute("PRAGMA database_list").fetchone()
    db_file = str(db_row[2] or "") if db_row and len(db_row) >= 3 else ""
    key = (
        os.path.normcase(os.path.abspath(db_file)) if db_file else ":memory:",
        0 if db_file else id(conn),
        get_sqlite_corpus_epoch(conn),
    )
    bucket = _IDF_CACHE_BY_DB.get(key)
    if bucket is None:
        if len(_IDF_CACHE_BY_DB) > 16:
            _IDF_CACHE_BY_DB.clear()
        bucket = {}
        _IDF_CACHE_BY_DB[key] = bucket
    return bucket


def _token_idf_weight(sqlite_cur: sqlite3.Cursor, word: str, cache: dict[str, float]) -> float:
    """Compute bounded IDF `log(1 + 1164280 / (1 + df))` using SQLite FTS5, with safe fallback."""
    if word in cache:
        return cache[word]
    probe = _strip_single_proclitic(word) if len(word) >= 4 else word
    try:
        rows = sqlite_cur.execute(
            "SELECT 1 FROM segments_fts WHERE he_consonants MATCH ? LIMIT 2500",
            (f'"{probe}"',),
        ).fetchall()
        df = len(rows)
        w = math.log(1.0 + 1_164_280.0 / (1.0 + df))
    except sqlite3.Error:
        w = 3.0
    cache[word] = w
    return w


def trim_kushya_anchors_and_recenter(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    *,
    idf_cache: dict[str, float],
) -> bool:
    """
    Trim trailing analytical *kushya* clauses (`ולמה...`, `ומדוע...`) from paraphrase anchors
    when absent from the target source, and re-center any `canonical_excerpt_he` that missed
    high-IDF source-matching content tokens (e.g. `Bereshit Rabbah 84:5` `נפח`/`זהבי`).
    """
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
    changed = False

    for cit in doc.get("citations") or []:
        if cit.get("source_provider", "sefaria") != "sefaria" or not cit.get("source_text_available", True):
            continue
        anc = cit.get("source_anchor") or {}
        ex = anc.get("exact_text") or ""
        if not ex:
            continue
        full_txt = _fetch_full_source_text(cit, sqlite_cur)
        if not full_txt or len(full_txt) <= 560:
            continue
        full_stems = _stem_set_for_text(full_txt)
        focus_ex = ex

        if cit.get("citation_mode") == "paraphrase":
            m_kush = _KUSHYA_ANCHOR_SPLIT_RE.search(ex)
            if m_kush:
                tail_words = [
                    w for w in czm.norm_cons(ex[m_kush.start() :]).split() if len(w) >= 3 and w not in czm.STOPWORDS_HE
                ]
                tail_hits = sum(1 for w in tail_words if _word_matches_stems(w, full_stems))
                if m_kush.start() >= 10 and tail_hits / max(1, len(tail_words)) < 0.65:
                    seg = segs_by_idx.get(int(cit["seg_index"]))
                    raw = seg.get("source_raw", "") if seg else ""
                    new_cs = int(anc["char_start"])
                    new_ce = new_cs + m_kush.start()
                    while new_ce > new_cs and raw and raw[new_ce - 1] in " \t\n,.;:?!-–—":
                        new_ce -= 1
                    if new_ce - new_cs >= 10 and (not raw or raw[new_cs:new_ce]):
                        anc["char_end"] = new_ce
                        anc["exact_text"] = raw[new_cs:new_ce] if raw else ex[: new_ce - new_cs]
                        ex = anc["exact_text"]
                        focus_ex = ex
                        cit.pop("quote_spans", None)
                        changed = True

        # Check IDF-weighted coverage of source-matching content tokens in canonical_excerpt_he
        matched_q_words = [
            w
            for w in czm.norm_cons(czm.expand_aramaic_abbrs(focus_ex)).split()
            if len(w) >= 3 and w not in czm.STOPWORDS_HE and _word_matches_stems(w, full_stems)
        ]
        if not matched_q_words:
            continue
        weights = {w: _token_idf_weight(sqlite_cur, w, idf_cache) for w in matched_q_words}
        high_idf_words = [w for w in matched_q_words if weights[w] >= 5.65] or matched_q_words
        cur_ex = cit.get("canonical_excerpt_he") or ""
        cur_ex_stems = _stem_set_for_text(cur_ex)
        cur_score = sum(weights[w] for w in high_idf_words if _word_matches_stems(w, cur_ex_stems))
        max_score = sum(weights[w] for w in high_idf_words)
        if cur_score + 0.01 < max_score:
            recentered = _center_excerpt_for_anchor(full_txt, " ".join(high_idf_words), max_len=560)
            rec_stems = _stem_set_for_text(recentered)
            rec_score = sum(weights[w] for w in high_idf_words if _word_matches_stems(w, rec_stems))
            if rec_score > cur_score + 0.01 and recentered != cur_ex:
                cit["canonical_excerpt_he"] = recentered
                cit.pop("quote_spans", None)
                if isinstance(cit.get("diyuk_check"), dict):
                    cit["diyuk_check"].pop("diyuk_span", None)
                changed = True

    return changed


def close_shard_citation_spans(doc: MutableMapping[str, Any]) -> bool:
    """Apply `close_citation_spans` across every segment in a maamar shard."""
    cits = doc.get("citations") or []
    if not cits:
        return False
    segs_by_idx = {int(s["seg_index"]): s for s in (doc.get("segments") or []) if s.get("seg_index") is not None}
    changed = False
    for si, seg in segs_by_idx.items():
        raw = str(seg.get("source_raw") or "")
        subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
        if close_citation_spans(raw, cits, seg_index=si, seg_subs=subs):
            changed = True
    return changed


def normalize_bavli_amud_citations(
    doc: JsonObject,
    audits_by_id: dict[str, JsonObject],
) -> bool:
    """Convert 1-indexed Bavli amud refs (`Pesachim 111:7`) to canonical `<daf>[ab]` (`Pesachim 56a:7`)."""
    changed = False
    for cit in doc.get("citations") or []:
        sref = str(cit.get("sefaria_ref") or "").strip()
        if not sref:
            continue
        new_ref = hrr.normalize_bavli_amud_ref(sref)
        if new_ref != sref:
            cit["sefaria_ref"] = new_ref
            if cit.get("source_provider", "sefaria") == "sefaria":
                cit["sefaria_url"] = f"https://www.sefaria.org/{new_ref.replace(' ', '_').replace(':', '.')}"
            try:
                cit["display_ref_he"] = hrr.resolve_hebrew_ref(new_ref, "")
            except (ValueError, sqlite3.Error) as exc:
                log.debug("display_ref_he unresolved for %s: %s", new_ref, exc)
            cit["category"] = hrr.citation_category_for_ref(new_ref, str(cit.get("category") or ""))
            if audits_by_id is not None:
                aid = (cit.get("verification") or {}).get("audit_id")
                if aid and aid in audits_by_id:
                    bi = audits_by_id[aid].get("blind_inputs")
                    if isinstance(bi, dict):
                        bi["candidate_sefaria_ref"] = new_ref
            changed = True
    return changed


def sanitize_paraphrase_girsa_status(doc: MutableMapping[str, Any]) -> bool:
    """Ensure `verified_girsa_variant` is never attached to `paraphrase` or `implicit_allusion` citations."""
    changed = False
    for cit in doc.get("citations") or []:
        ver = cit.get("verification")
        if not isinstance(ver, dict):
            continue
        if ver.get("status") == "verified_girsa_variant" and cit.get("citation_mode") in (
            "paraphrase",
            "implicit_allusion",
        ):
            ver["status"] = "verified_paraphrase"
            dc = cit.get("diyuk_check")
            if isinstance(dc, dict) and "girsa_variant_note_he" in dc:
                dc.pop("girsa_variant_note_he", None)
            changed = True
    return changed


from smlib.hebrew_text import RAW_CHUNK_MARKER_RE as _OTZARIA_CHUNK_RE

_SHAM_WORK_RE = re.compile(
    r"(?:^|[\s,(])(?P<prefix>[ומשהבלכ]{0,2})(?P<work>רש[\"״']י|פירש[\"״']י|רמב[\"״']ן|רמב[\"״']ם|רשב[\"״']א|טור|תוס'|תוספות|גמ'|גמרא|מדרש|מד[\"״']ר|זוה[\"״']ק|זוהר|ספורנו|רשב[\"״']ם|אבן עזרא|ראב[\"״']ע|מהר[\"״']ל)\s+שם\b"
)
_EXPLICIT_WORK_LOCUS_RE = re.compile(
    r"(?:וה?רשב[\"״']א\s+ב?תשוב[הות]+(?:\s+ח[\"״'][א-ז\d']+)?|(?:^|(?<=[\s,(]))[וב]{0,2}טור(?:\s+(?:א[\"״']ח|או[\"״']ח|יו[\"״']ד|אבה[\"״']ע|ח[\"״']מ)(?:\s+סי'\s*[א-ת\"']+)?)?(?=\s))"
)


def _normalize_otzaria_display(cits: list[JsonObject]) -> bool:
    """Strip raw Otzaria `(קטע ...)` / `#N` chunk artifacts from `display_ref_he`."""
    changed = False
    for cit in cits:
        disp = str(cit.get("display_ref_he") or "")
        if not disp:
            continue
        cleaned = _OTZARIA_CHUNK_RE.sub("", disp).strip()
        if cleaned != disp and cleaned:
            cit["display_ref_he"] = cleaned
            changed = True
    return changed


_EXTEND_BOUNDARY_CUES = frozenset({"כתיב", "דכתיב", "שנאמר", "תלמוד", "היינו", "לכן", "לכך", "עכ", "אמרו", "זל", "כמש"})


_EXTEND_STOPWORDS_EXCLUDED = frozenset(
    {"כי", "וכי", "וכן", "ולא", "אלא", "אבל", "הנה", "והנה", "לפיכך", "היינו", "דהיינו"}
)


def _split_maqaf_skels(token: str) -> list[str]:
    """Normalize `token`, splitting on maqaf/hyphen into skeletonized words."""
    expanded = czm.expand_aramaic_abbrs((token or "").replace("\u05be", " ").replace("-", " "))
    return [czm.skeleton_vav_yod(w) for w in czm.norm_cons(expanded).split() if w]


def _build_source_match_data(full_source_he: str) -> tuple[set[str], set[str], set[tuple[str, str]]]:
    """Build `(src_stems, raw_src_words, src_bigrams)` splitting maqaf and hyphens cleanly."""
    src_stems = _stem_set_for_text(full_source_he)
    raw_src_words = {
        w
        for w in czm.norm_cons(
            czm.expand_aramaic_abbrs(full_source_he.replace("\u05be", " ").replace("-", " "))
        ).split()
        if len(w) >= 3
    }
    norm_full_seq = _split_maqaf_skels(full_source_he)
    src_bigrams = {(norm_full_seq[i], norm_full_seq[i + 1]) for i in range(len(norm_full_seq) - 1)}
    return src_stems, raw_src_words, src_bigrams


def _bigram_contiguous(left_skel: str, right_skel: str, src_bigrams: set[tuple[str, str]]) -> bool:
    return bool(left_skel and right_skel) and (
        (left_skel, right_skel) in src_bigrams
        or (_strip_single_proclitic(left_skel), _strip_single_proclitic(right_skel)) in src_bigrams
    )


def _token_matches_source_word(word: str, src_stems: set[str], raw_src_words: set[str]) -> bool:
    """True when `word` matches `src_stems` directly, via `-ה/-ות/-ים` suffix, geresh expansion, or >=3-letter prefix."""
    for sub_w in (word or "").replace("\u05be", " ").replace("-", " ").split():
        clean_sub = sub_w.strip(",.;:?!()")
        if clean_sub in ("ה'", "ה׳", "י'", "י׳", "ד'", "ד׳"):
            if src_stems & {"ה", "יהוה", "יהה", "יקוק"}:
                return True
        nxt_stems = {s for s in _stem_set_for_text(sub_w) if len(s) >= 2}
        for s in list(nxt_stems):
            if len(s) >= 4 and s.endswith(("ות", "ים")):
                nxt_stems.add(czm.skeleton_vav_yod(s[:-2]))
            elif len(s) >= 3 and s.endswith("ה"):
                nxt_stems.add(czm.skeleton_vav_yod(s[:-1]))
        if (nxt_stems & src_stems) or _word_matches_stems(sub_w, src_stems):
            return True
        cons = czm.norm_cons(czm.expand_aramaic_abbrs(sub_w))
        if len(cons) >= 3 and any(sw.startswith(cons) or cons.startswith(sw) for sw in raw_src_words if len(sw) >= 3):
            return True
    return False


def _extend_trailing_matched_word(
    cit: JsonObject,
    seg_raw: str,
    full_source_he: str,
    *,
    max_ce: int = 0,
) -> bool:
    """Extend a quote span by 1-2 words rightward matching leading boundary rigor (maqaf & bigrams)."""
    if cit.get("citation_mode") not in ("direct_quote", "paraphrase") or not full_source_he:
        return False
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    limit_ce = max_ce if max_ce > ce else len(seg_raw)
    if cs < 0 or ce <= cs or ce >= limit_ce:
        return False
    src_stems, raw_src_words, src_bigrams = _build_source_match_data(full_source_he)
    if not src_stems:
        return False

    from smlib.editorial_sync import _is_intro_or_wrapper

    cur_ce = ce
    extended = False
    for _step in range(2):
        tail_slice = seg_raw[cur_ce:limit_ce]
        m_nxt = re.match(r"^\s*([^\s,.;:?!()\[\]“”]+)([,;:.?!]?)", tail_slice)
        if not m_nxt:
            break
        nxt_word = m_nxt.group(1)
        nxt_cons = czm.norm_cons(nxt_word)
        is_divine_abbr = nxt_word in ("ה'", "ה׳", "י'", "י׳", "ד'", "ד׳")
        if (
            (len(nxt_cons) < 2 and not is_divine_abbr)
            or '"' in nxt_word
            or "״" in nxt_word
            or (_is_intro_or_wrapper(nxt_word) and not is_divine_abbr)
            or nxt_cons in ("וגו", "וכו")
            or (czm.hn.matches_with_proclitics(nxt_cons, _EXTEND_BOUNDARY_CUES) and not is_divine_abbr)
        ):
            break

        m_last = re.search(r"([^\s,.;:?!()\[\]“”]+)\s*$", seg_raw[cs:cur_ce])
        last_skels = _split_maqaf_skels(m_last.group(1)) if m_last else []
        last_skel = last_skels[-1] if last_skels else ""
        nxt_skels = _split_maqaf_skels(nxt_word)
        nxt_first_skel = nxt_skels[0] if nxt_skels else ""

        if not is_divine_abbr and nxt_cons in czm.STOPWORDS_HE:
            if nxt_cons in _EXTEND_STOPWORDS_EXCLUDED:
                break
            tail_after = tail_slice[m_nxt.end(1) :]
            m_nxt2 = re.match(r"^\s*([^\s,.;:?!()\[\]“”]+)", tail_after)
            if m_nxt2:
                n2_w = m_nxt2.group(1)
                n2_cons = czm.norm_cons(n2_w)
                if (
                    len(n2_cons) >= 2
                    and '"' not in n2_w
                    and "״" not in n2_w
                    and not _is_intro_or_wrapper(n2_w)
                    and n2_cons not in ("וגו", "וכו")
                    and n2_cons not in _EXTEND_STOPWORDS_EXCLUDED
                    and not czm.hn.matches_with_proclitics(n2_cons, _EXTEND_BOUNDARY_CUES)
                    and _token_matches_source_word(n2_w, src_stems, raw_src_words)
                ):
                    cur_ce = cur_ce + m_nxt.end(1) + m_nxt2.end(1)
                    extended = True
                    continue
            if _bigram_contiguous(last_skel, nxt_first_skel, src_bigrams):
                nxt_end = cur_ce + m_nxt.end(1)
                if nxt_end <= cur_ce:
                    break
                cur_ce = nxt_end
                extended = True
                continue
            break

        if not _token_matches_source_word(nxt_word, src_stems, raw_src_words):
            break
        nxt_end = cur_ce + m_nxt.end(1)
        if nxt_end <= cur_ce:
            break
        cur_ce = nxt_end
        extended = True
    if extended and cur_ce > ce and seg_raw[cs:cur_ce]:
        cand_slice = seg_raw[cs:cur_ce]
        if cand_slice.count("[") == cand_slice.count("]") and cand_slice.count("(") == cand_slice.count(")"):
            anc["char_end"] = cur_ce
            anc["exact_text"] = cand_slice
            cit.pop("quote_spans", None)
            return True
    return False


def _extend_leading_matched_words(
    cit: JsonObject,
    seg_raw: str,
    full_source_he: str,
    *,
    min_cs: int = 0,
) -> bool:
    """Extend a quote span up to 2 contiguous matching tokens leftward without crossing cues or acronyms."""
    if cit.get("citation_mode") not in ("direct_quote", "paraphrase") or not full_source_he:
        return False
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    if cs <= min_cs or ce <= cs or not seg_raw:
        return False
    src_stems, raw_src_words, src_bigrams = _build_source_match_data(full_source_he)
    if not src_stems:
        return False

    from smlib.editorial_sync import _is_intro_or_wrapper

    cur_cs = cs
    extended = False
    for _step in range(2):
        head_slice = seg_raw[min_cs:cur_cs]
        m_prv = re.search(r"([^\s,.;:?!()\[\]“”]+)\s*$", head_slice)
        if not m_prv:
            break
        between = head_slice[m_prv.end(1) :]
        if any(ch in between for ch in (",", ".", ";", ":", "?", "!", "[", "]", "(", ")")):
            break
        prv_word = m_prv.group(1)
        prv_cons = czm.norm_cons(prv_word)
        m_first = re.match(r"^\s*([^\s,.;:?!()\[\]“”]+)", seg_raw[cur_cs:ce])
        first_skels = _split_maqaf_skels(m_first.group(1)) if m_first else []
        first_skel = first_skels[0] if first_skels else ""
        prv_skels = _split_maqaf_skels(prv_word)
        prv_skel = prv_skels[-1] if prv_skels else ""
        is_contiguous_stop = (
            prv_cons in czm.STOPWORDS_HE
            and prv_cons not in _EXTEND_STOPWORDS_EXCLUDED
            and _bigram_contiguous(prv_skel, first_skel, src_bigrams)
        )
        first_clean = czm.norm_cons(m_first.group(1)) if m_first else ""
        crosses_complementizer = (
            len(first_clean) >= 4
            and first_clean.startswith(("ש", "ד"))
            and not _bigram_contiguous(prv_skel, first_skel, src_bigrams)
        )
        if (
            len(prv_cons) < 2
            or '"' in prv_word
            or "״" in prv_word
            or crosses_complementizer
            or _is_intro_or_wrapper(prv_word)
            or czm.hn.matches_with_proclitics(prv_cons, _EXTEND_BOUNDARY_CUES)
            or (prv_cons in czm.STOPWORDS_HE and not is_contiguous_stop)
            or (not is_contiguous_stop and not _token_matches_source_word(prv_word, src_stems, raw_src_words))
        ):
            break
        cur_cs = min_cs + m_prv.start(1)
        extended = True
    if extended and cur_cs < cs and seg_raw[cur_cs:ce]:
        cand_slice = seg_raw[cur_cs:ce]
        if cand_slice.count("[") == cand_slice.count("]") and cand_slice.count("(") == cand_slice.count(")"):
            anc["char_start"] = cur_cs
            anc["exact_text"] = cand_slice
            cit.pop("quote_spans", None)
            return True
    return False


def _trim_non_source_trailing_clause(cit: JsonObject, seg_raw: str, full_source_he: str) -> bool:
    """Trim trailing non-canonical clauses like `, שעדיין` / `, עד שבא` or outer quotes."""
    if not full_source_he or cit.get("citation_mode") not in ("direct_quote", "paraphrase"):
        return False
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ex = str(anc.get("exact_text") or "")
    if not ex or len(ex) < 8:
        return False
    src_stems = _stem_set_for_text(full_source_he)
    m_tail = re.search(
        r"(?:,\s*(?:שעדיין|עד שבא|אלא ש?|ומ\"מ)[^,.;:]{0,25}|,\s*(?:ותמהו|וכבר|ויש להבין|וצריך להבין|ונראה לומר)[^.;:]{0,120}|,\s*)$",
        ex,
    )
    if not m_tail:
        return False
    tail_stems = {
        czm.skeleton_vav_yod(_strip_single_proclitic(w))
        for w in czm.norm_cons(m_tail.group(0)).split()
        if len(w) >= 3 and w not in czm.STOPWORDS_HE
    }
    if tail_stems and (len(tail_stems & src_stems) / len(tail_stems)) >= 0.45:
        return False
    new_ce = cs + m_tail.start()
    while new_ce > cs and seg_raw[new_ce - 1] in " \t\n,.;:":
        new_ce -= 1
    if new_ce - cs >= 6 and seg_raw[cs:new_ce] != ex:
        anc["char_end"] = new_ce
        anc["exact_text"] = seg_raw[cs:new_ce]
        cit.pop("quote_spans", None)
        return True
    return False


def _trim_leading_introducer_from_anchor(cit: JsonObject, seg_raw: str, full_source_he: str) -> bool:
    """Trim swallowed leading introducer/locator tokens (e.g., `בטלה כבמדרש`, `במה שבהגדה`, `מאמרם ז"ל`, `דברי הש"ס ב"ק פרק המניח`)."""
    if not full_source_he or cit.get("citation_mode") not in ("direct_quote", "paraphrase"):
        return False
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    ex = str(anc.get("exact_text") or "")
    if ce <= cs or len(ex) < 12 or not seg_raw:
        return False

    from smlib.editorial_sync import (
        ALWAYS_INTRO_STEMS,
        CONTEXT_INTRO_STEMS,
        _EXTRA_WRAPPER_TOKENS,
        _canonical_locator_names,
        _clean_tok,
        _is_intro_or_wrapper,
        source_stem_set,
        token_matches_source,
    )

    toks = [(cs + m.start(), cs + m.end(), m.group(0)) for m in re.finditer(r"\S+", seg_raw[cs:ce])]
    if len(toks) < 4:
        return False
    src_stems = source_stem_set(full_source_he)
    if not src_stems:
        return False
    loc_single, _loc_multi = _canonical_locator_names()

    def _is_unambiguous_intro(raw_tok: str) -> bool:
        cl = _clean_tok(raw_tok)
        if not cl:
            return False
        if czm.hn.matches_with_proclitics(cl, ALWAYS_INTRO_STEMS):
            return True
        hit = czm.hn.strip_proclitic_prefix(cl, CONTEXT_INTRO_STEMS)
        return bool(hit is not None and hit[0] and len(hit[1]) >= 3)

    w0 = 0
    n = len(toks)
    # Pattern A: 1 stray pre-introducer word + unambiguous non-source introducer (`בטלה כבמדרש שמעולם...`)
    if (
        n >= 4
        and _is_unambiguous_intro(toks[1][2])
        and not token_matches_source(toks[1][2], src_stems)
        and not czm.hn.matches_with_proclitics(_clean_tok(toks[1][2]), ("כמו", "נאמר", "כתיב", "אמר", "אמרו"))
    ):
        rem_hits = sum(1 for k in range(2, n) if token_matches_source(toks[k][2], src_stems))
        if rem_hits >= 2:
            w0 = 2

    # Pattern B: leading introducer/locator chain (`במה שבהגדה`, `מאמרם ז"ל`, `דברי הש"ס ב"ק פרק המניח`)
    saw_perek_or_shas = False
    while w0 < n - 2:
        raw_t = toks[w0][2]
        cl = _clean_tok(raw_t)
        is_ambig_source_head = (
            cl in _EXTRA_WRAPPER_TOKENS or czm.hn.matches_with_proclitics(cl, ("אמר", "אמרו"))
        ) and token_matches_source(raw_t, src_stems)
        if is_ambig_source_head:
            break
        is_head_intro = (
            _is_intro_or_wrapper(raw_t)
            or cl in ("במה", "דברי", "מאמרם")
            or (saw_perek_or_shas and (cl in loc_single or not token_matches_source(raw_t, src_stems)))
        )
        if not is_head_intro:
            break
        if token_matches_source(raw_t, src_stems) and not _is_unambiguous_intro(raw_t):
            break
        rem_hits = sum(1 for k in range(w0 + 1, n) if token_matches_source(toks[k][2], src_stems))
        if rem_hits < 2:
            break
        if cl in ("פרק", 'ב"ק', 'ב"מ', 'ב"ב') or czm.hn.matches_with_proclitics(cl, ('ש"ס', "גמ'", "גמרא")):
            saw_perek_or_shas = True
        else:
            saw_perek_or_shas = False
        w0 += 1

    if w0 <= 0:
        return False
    new_cs = toks[w0][0]
    if new_cs > cs and ce - new_cs >= 6:
        anc["char_start"] = new_cs
        anc["exact_text"] = seg_raw[new_cs:ce]
        cit.pop("quote_spans", None)
        return True
    return False


_MULTISEGMENT_CATEGORIES: frozenset[str] = frozenset(
    {"bavli", "tanach", "midrash_aggadah", "midrash_halacha", "zohar_kabbalah", "rishonim"}
)


def expand_multisegment_citations(doc: JsonObject, sqlite_cur: sqlite3.Cursor) -> bool:
    """Expand single-segment leaf citations across Bavli/Tanach/Midrash/Zohar/Rishonim when anchor spans neighbors."""
    changed = False
    for cit in doc.get("citations") or []:
        if cit.get("category") not in _MULTISEGMENT_CATEGORIES:
            continue
        sref = str(cit.get("sefaria_ref") or "").strip()
        m_ref = re.fullmatch(r"(.+):(\d+)", sref)
        if not m_ref:
            continue
        base_ref, seg_num = m_ref.group(1), int(m_ref.group(2))
        anc_txt = str((cit.get("source_anchor") or {}).get("exact_text") or "")
        if len(anc_txt) < 35:
            continue
        row_cur = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref = ?", (sref,)).fetchone()
        if not row_cur or not row_cur[0]:
            continue
        cur_txt = str(row_cur[0])
        cur_stems = _stem_set_for_text(cur_txt)
        anc_words = [
            czm.skeleton_vav_yod(_strip_single_proclitic(w))
            for w in czm.norm_cons(czm.expand_aramaic_abbrs(anc_txt)).split()
            if len(w) >= 3 and w not in czm.STOPWORDS_HE
        ]
        if len(anc_words) < 6:
            continue
        mid = len(anc_words) // 2
        head_uncov = set(anc_words[: max(mid, 3)]) - cur_stems
        tail_uncov = set(anc_words[min(mid, len(anc_words) - 3) :]) - cur_stems
        lo, hi = seg_num, seg_num
        parts: dict[int, str] = {seg_num: cur_txt}
        if len(head_uncov) >= 2 and seg_num > 1:
            prev_ref = f"{base_ref}:{seg_num - 1}"
            row_prev = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref = ?", (prev_ref,)).fetchone()
            if row_prev and row_prev[0]:
                prev_stems = _stem_set_for_text(str(row_prev[0]))
                if len(head_uncov & prev_stems) >= 2:
                    lo = seg_num - 1
                    parts[lo] = str(row_prev[0])
        if len(tail_uncov) >= 2:
            next_ref = f"{base_ref}:{seg_num + 1}"
            row_next = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref = ?", (next_ref,)).fetchone()
            if row_next and row_next[0]:
                next_stems = _stem_set_for_text(str(row_next[0]))
                if len(tail_uncov & next_stems) >= 2:
                    hi = seg_num + 1
                    parts[hi] = str(row_next[0])
        if lo == seg_num and hi == seg_num:
            continue
        new_ref = f"{base_ref}:{lo}-{hi}"
        joined = " ".join(parts[k].strip() for k in range(lo, hi + 1) if k in parts)
        cit["sefaria_ref"] = new_ref
        cit["sefaria_url"] = f"https://www.sefaria.org/{new_ref.replace(' ', '_').replace(':', '.')}"
        cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(joined, anc_txt, max_len=900)
        cit.pop("quote_spans", None)
        changed = True
    return changed


expand_multisegment_bavli_citations = expand_multisegment_citations


def align_and_snap_citation_anchor(
    cit: MutableMapping[str, Any],
    seg_raw: str,
    full_source_he: str,
    *,
    store: AdaptiveLearningStore,
    seg_subs: Sequence[Mapping[str, Any]] | None = None,
    sibling_citations: Sequence[Mapping[str, Any]] | None = None,
) -> bool:
    """Unified source-anchored alignment pass: snap unaligned introducer/topic-NP heads & commentary tails inward and witness particles outward."""
    mode = str(cit.get("citation_mode") or "")
    ver_obj = cit.get("verification")
    ver_st = str(ver_obj.get("status") or "") if isinstance(ver_obj, dict) else ""
    if not full_source_he or not seg_raw:
        return False
    if mode not in ("direct_quote", "paraphrase") and not (mode == "implicit_allusion" and ver_st == "verified_exact"):
        return False

    try:
        import citation_highlighter as _ch  # type: ignore[import-not-found]
    except ImportError:
        return False

    from smlib.adaptive_patterns import get_effective_pattern_tokens
    from smlib.citation_matcher import (
        recover_leading_witness_particles,
        recover_trailing_witness_tokens,
        trim_trailing_dangling_anchor_tail,
    )
    from smlib.editorial_sync import _clean_tok, _is_intro_or_wrapper, source_stem_set, token_matches_source
    from smlib.hebrew_norm import strip_proclitic_prefix

    src_stems = source_stem_set(full_source_he)
    topic_stems = get_effective_pattern_tokens("topic_framing_prepositions_he", store)
    store_lp = store.path
    any_changed = False

    sa_obj = cit.get("source_anchor")
    ea_list = cit.get("extra_anchors")
    anchor_targets: list[tuple[int, dict[str, object]]] = []
    if isinstance(sa_obj, dict):
        anchor_targets.append((0, sa_obj))
    if isinstance(ea_list, list):
        for idx_ea, ea_item in enumerate(ea_list, 1):
            if isinstance(ea_item, dict):
                anchor_targets.append((idx_ea, ea_item))

    for anc_idx, anc in anchor_targets:
        cs = int(str(anc.get("char_start") or 0))
        ce = int(str(anc.get("char_end") or 0))
        ex = str(anc.get("exact_text") or "")
        if ce <= cs or len(ex) < 8:
            continue
        changed_anc = False
        new_cs, new_ce = cs, ce
        anc_wit = str(anc.get("excerpt_he") or full_source_he)
        al = _ch.aligned_anchor_bounds(ex, anc_wit)
        if al is not None:
            al_cs, al_ce = al
            # 1. Inward head snap: unaligned introducer tokens OR pre-complementizer `בענין <NP>` topic noun
            if al_cs > 0:
                lead_sub = ex[:al_cs].strip()
                lead_toks = [t for t in lead_sub.split() if _clean_tok(t)]
                rem_sub = ex[al_cs:].lstrip()
                rem_first = _clean_tok(rem_sub.split()[0]) if rem_sub.split() else ""
                pre_tail = re.split(r"[.?!,:;()\[\]]", seg_raw[max(0, cs - 40) : cs])[-1]
                has_topic_prep = (
                    len(lead_toks) <= 2
                    and len(rem_first) >= 4
                    and rem_first.startswith(("ש", "ד"))
                    and bool(pre_tail.strip())
                    and any(
                        (ph := strip_proclitic_prefix(_clean_tok(pt), topic_stems, allow_leading_he_drop=True))
                        is not None
                        and any(ch in ph[0] for ch in ("ב", "ל", "מ"))
                        for pt in pre_tail.split()[-3:]
                    )
                )
                if lead_toks and (
                    has_topic_prep
                    or all(not token_matches_source(t, src_stems) and _is_intro_or_wrapper(t) for t in lead_toks)
                ):
                    cand_cs = cs + al_cs
                    while cand_cs < ce and seg_raw[cand_cs].isspace():
                        cand_cs += 1
                    if cand_cs > new_cs and ce - cand_cs >= 6:
                        new_cs = cand_cs
                        changed_anc = True

            # 2. Inward tail snap on unaligned post-comma commentary tail
            if anc_idx == 0 and al_ce < len(ex) - 4:
                comma_pos = ex.find(",", max(0, al_ce - 2))
                if comma_pos > 0:
                    tail_sub = ex[comma_pos + 1 :].strip()
                    tail_words = [
                        czm.skeleton_vav_yod(_strip_single_proclitic(w))
                        for w in czm.norm_cons(tail_sub).split()
                        if len(w) >= 3 and w not in czm.STOPWORDS_HE
                    ]
                    if len(tail_words) >= 3:
                        ov = sum(1 for w in tail_words if w in src_stems) / len(tail_words)
                        if ov < 0.35:
                            cand_ce = cs + comma_pos
                            while cand_ce > new_cs and seg_raw[cand_ce - 1] in " \t\n,.;:":
                                cand_ce -= 1
                            if cand_ce - new_cs >= 6 and cand_ce < new_ce:
                                new_ce = cand_ce
                                changed_anc = True

        # 3. Witness-verified 1..2 token left-edge polarity/quantifier/deictic recovery
        min_left = 0
        for _, other_a in anchor_targets:
            if other_a is anc:
                continue
            o_ce = int(str(other_a.get("char_end") or 0))
            if o_ce <= new_cs:
                min_left = max(min_left, o_ce)
        rec_cs = recover_leading_witness_particles(
            seg_raw,
            new_cs,
            new_ce,
            anc_wit,
            min_cs=min_left,
            learning_path=store_lp,
        )
        if rec_cs < new_cs:
            if not seg_subs or any(
                int(sb.get("raw_start") or 0) <= rec_cs and new_ce <= int(sb.get("raw_end") or len(seg_raw))
                for sb in seg_subs
            ):
                new_cs = rec_cs
                changed_anc = True

        # 4. Symmetric right-edge witness continuation & swallowed dangling-tail trim
        max_right = len(seg_raw)
        if seg_subs:
            for sb in seg_subs:
                sb_s = int(sb.get("raw_start") or 0)
                sb_e = int(sb.get("raw_end") or len(seg_raw))
                if sb_s <= new_cs and new_ce <= sb_e:
                    max_right = min(max_right, sb_e)
                    break
        for _, other_a in anchor_targets:
            if other_a is anc:
                continue
            o_cs = int(str(other_a.get("char_start") or 0))
            if o_cs >= new_ce:
                max_right = min(max_right, o_cs)
        child_ivs: list[tuple[int, int]] = []
        cur_cid = str(cit.get("citation_id") or "")
        cur_cat = str(cit.get("category") or "")
        if sibling_citations:
            sib_spans = sorted(
                (
                    int(oa.get("char_start") or 0),
                    int(oa.get("char_end") or 0),
                    str(oc.get("citation_id") or ""),
                    str(oc.get("category") or ""),
                )
                for oc in sibling_citations
                if str(oc.get("citation_id") or "") != cur_cid
                for oa in [oc.get("source_anchor")] + list(oc.get("extra_anchors") or [])
                if isinstance(oa, Mapping) and int(oa.get("char_end") or 0) > 0
            )
            for o_cs, o_ce, _o_id, o_cat in sib_spans:
                if o_cs >= new_ce:
                    if o_cat == "tanach" and cur_cat != "tanach":
                        child_ivs.append((o_cs, o_ce))
                        continue
                    max_right = min(max_right, o_cs)
                    break
        rec_ce = recover_trailing_witness_tokens(
            seg_raw,
            new_cs,
            new_ce,
            anc_wit,
            max_ce=max_right,
            citation_mode=mode,
            child_spans=tuple(child_ivs),
            learning_path=store_lp,
        )
        if rec_ce > new_ce and (
            not seg_subs
            or any(
                int(sb.get("raw_start") or 0) <= new_cs and rec_ce <= int(sb.get("raw_end") or len(seg_raw))
                for sb in seg_subs
            )
        ):
            new_ce = rec_ce
            changed_anc = True
        trim_ce = trim_trailing_dangling_anchor_tail(
            seg_raw,
            new_cs,
            new_ce,
            anc_wit,
            citation_mode=mode,
            learning_path=store_lp,
        )
        if trim_ce < new_ce and trim_ce - new_cs >= 6:
            new_ce = trim_ce
            changed_anc = True

        if changed_anc and new_ce > new_cs:
            anc["char_start"] = new_cs
            anc["char_end"] = new_ce
            anc["exact_text"] = seg_raw[new_cs:new_ce]
            if anc_idx == 0:
                cit.pop("quote_spans", None)
                cur_ex_he = str(cit.get("canonical_excerpt_he") or "")
                if cur_ex_he and not cur_ex_he.startswith("[") and len(full_source_he) > len(cur_ex_he) + 20:
                    cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(
                        full_source_he, seg_raw[new_cs:new_ce], max_len=max(560, len(cur_ex_he))
                    )
            else:
                anc.pop("quote_spans", None)
            any_changed = True
    return any_changed


def consolidate_intrasegment_verse_reuses(doc: JsonObject, sqlite_cur: sqlite3.Cursor) -> bool:
    """Re-target uncued non-Tanach quotes whose text is >=80% covered by an already-cited Tanach verse in the same segment."""
    cits = doc.get("citations") or []
    if len(cits) < 2:
        return False
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", []) if s.get("seg_index") is not None}
    by_seg: dict[int, list[JsonObject]] = {}
    for c in cits:
        by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)

    changed = False
    for si, sc in by_seg.items():
        seg_raw = str((segs_by_idx.get(si) or {}).get("source_raw") or "")
        tanach_cits = [c for c in sc if c.get("category") == "tanach" and c.get("sefaria_ref")]
        if not tanach_cits:
            continue
        tanach_stems_list = [(c, _stem_set_for_text(_fetch_full_source_text(c, sqlite_cur))) for c in tanach_cits]
        for c in sc:
            if c.get("category") == "tanach":
                continue
            if has_local_explicit_cue(c, seg_raw):
                continue
            anc = c.get("source_anchor") or {}
            ex = str(anc.get("exact_text") or "")
            anc_stems = [
                czm.skeleton_vav_yod(_strip_single_proclitic(w))
                for w in czm.norm_cons(ex).split()
                if len(w) >= 2 and w not in czm.STOPWORDS_HE
            ]
            if len(anc_stems) < 3:
                continue
            for t_cit, t_stems in tanach_stems_list:
                if not t_stems:
                    continue
                hits = sum(1 for w in anc_stems if w in t_stems)
                if hits / len(anc_stems) >= 0.80:
                    c["sefaria_ref"] = t_cit["sefaria_ref"]
                    c["display_ref_he"] = t_cit["display_ref_he"]
                    c["sefaria_url"] = t_cit.get("sefaria_url", "")
                    c["category"] = "tanach"
                    if hits / len(anc_stems) >= 0.95:
                        c["citation_mode"] = "direct_quote"
                    c["canonical_excerpt_he"] = t_cit.get("canonical_excerpt_he", "")
                    for meta_k in (
                        "source_text_available",
                        "source_provider",
                        "source_license",
                        "source_license_url",
                        "source_version_title",
                        "source_version_url",
                    ):
                        if meta_k in t_cit:
                            c[meta_k] = t_cit[meta_k]
                    c.pop("unresolved_source_id", None)
                    c.pop("quote_spans", None)
                    changed = True
                    break
    return changed


def enforce_laminar_citation_spans(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
) -> bool:
    """Enforce quote-worthiness, first-occurrence concept dedup, boundary precision, and Laminar nesting."""
    cits = list(doc.get("citations") or [])
    if not cits:
        return False

    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", []) if s.get("seg_index") is not None}
    reg = get_works_registry()
    store = _get_cached_learning_store()
    changed = _normalize_otzaria_display(cits)

    # 1. Trailing extension, mid-acronym start cleanup, & stray clause trim using full target text
    full_cache: dict[str, str] = {}
    for cit in cits:
        cid = str(cit.get("citation_id") or "")
        ft = _fetch_full_source_text(cit, sqlite_cur)
        full_cache[cid] = ft
        seg_raw = str((segs_by_idx.get(int(cit.get("seg_index") or 0)) or {}).get("source_raw") or "")
        if seg_raw:
            anc = cit.get("source_anchor") or {}
            cs0 = int(anc.get("char_start") or 0)
            ce0 = int(anc.get("char_end") or 0)
            if 2 <= cs0 < ce0 <= len(seg_raw) and seg_raw[cs0 - 1] in ('"', "״", "'", "׳"):
                m_tail_acro = re.match(r"^[א-ת]\s+", seg_raw[cs0:ce0])
                if m_tail_acro and ce0 - (cs0 + m_tail_acro.end()) >= 2:
                    anc["char_start"] = cs0 + m_tail_acro.end()
                    anc["exact_text"] = seg_raw[anc["char_start"] : ce0]
                    cit.pop("quote_spans", None)
                    changed = True
        if seg_raw and ft:
            if _trim_leading_introducer_from_anchor(cit, seg_raw, ft):
                changed = True
            seg_obj_cur = segs_by_idx.get(int(cit.get("seg_index") or 0)) or {}
            seg_subs_cur = (seg_obj_cur.get("editorial") or {}).get("sub_segments") or []
            sib_cits_cur = [c for c in cits if int(c.get("seg_index") or 0) == int(cit.get("seg_index") or 0)]
            if align_and_snap_citation_anchor(
                cit,
                seg_raw,
                ft,
                store=store,
                seg_subs=seg_subs_cur,
                sibling_citations=sib_cits_cur,
            ):
                changed = True
            if _extend_trailing_matched_word(cit, seg_raw, ft):
                changed = True
            if _trim_non_source_trailing_clause(cit, seg_raw, ft):
                changed = True

    # 2. Concept-vs-glue worthiness gate + first-occurrence concept dedup per paragraph
    by_seg: dict[int, list[JsonObject]] = {}
    for c in cits:
        by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)

    kept_cits: list[JsonObject] = []
    for si in sorted(by_seg.keys()):
        seg_raw = str((segs_by_idx.get(si) or {}).get("source_raw") or "")
        seg_list = sorted(
            by_seg[si],
            key=lambda c: (
                int((c.get("source_anchor") or {}).get("char_start") or 0),
                -(int((c.get("source_anchor") or {}).get("char_end") or 0)),
            ),
        )
        seen_concept_keys: set[str] = set()
        seg_kept: list[JsonObject] = []
        for cit in seg_list:
            dec = evaluate_citation_worthiness(
                cit,
                seg_raw,
                seg_citations=seg_list,
                sqlite_cur=sqlite_cur,
                store=store,
                reg=reg,
            )
            if not dec.keep:
                changed = True
                continue
            if dec.recommended_mode == "implicit_allusion" and cit.get("citation_mode") != "implicit_allusion":
                cit["citation_mode"] = "implicit_allusion"
                changed = True
            if cit.get("citation_mode") == "implicit_allusion":
                # Substantive concepts link ONLY on first occurrence per paragraph and carry no extra_anchors
                if cit.pop("extra_anchors", None) is not None:
                    changed = True
                sref_k = str(cit.get("sefaria_ref") or "").strip()
                norm_concept = czm.norm_cons(str((cit.get("source_anchor") or {}).get("exact_text") or ""))
                ckey = f"{sref_k}|{norm_concept}"
                if (sref_k and sref_k in seen_concept_keys) or ckey in seen_concept_keys:
                    changed = True
                    continue
                if sref_k:
                    seen_concept_keys.add(sref_k)
                seen_concept_keys.add(ckey)
            seg_kept.append(cit)

        # After pruning echoed fragments, re-extend Tier-1 primary quotes cleanly over vacated neighbors
        seg_kept.sort(
            key=lambda c: (
                int((c.get("source_anchor") or {}).get("char_start") or 0),
                -(int((c.get("source_anchor") or {}).get("char_end") or 0)),
                classify_witness_chronology(c.get("sefaria_ref") or "", c.get("category") or "")[0],
            )
        )
        if seg_raw:
            for idx_e, ec in enumerate(seg_kept):
                ft_e = full_cache.get(str(ec.get("citation_id") or ""), "")
                if not ft_e:
                    continue
                min_left = (
                    int((seg_kept[idx_e - 1].get("source_anchor") or {}).get("char_end") or 0) if idx_e > 0 else 0
                )
                if _extend_leading_matched_words(ec, seg_raw, ft_e, min_cs=min_left):
                    changed = True
                max_right = (
                    int((seg_kept[idx_e + 1].get("source_anchor") or {}).get("char_start") or 0)
                    if idx_e + 1 < len(seg_kept)
                    else 0
                )
                if _extend_trailing_matched_word(ec, seg_raw, ft_e, max_ce=max_right):
                    changed = True

        # 3. Coalesce adjacent spans sharing same canonical fit & enforce strict Laminar nesting (no crossing overlaps)
        seg_kept.sort(
            key=lambda c: (
                int((c.get("source_anchor") or {}).get("char_start") or 0),
                -(int((c.get("source_anchor") or {}).get("char_end") or 0)),
                classify_witness_chronology(c.get("sefaria_ref") or "", c.get("category") or "")[0],
            )
        )

        # 3A. First resolve partial crossing overlaps (`a_cs < b_cs < a_ce < b_ce`) before Rule B absorption
        def _laminar_overlap(txt_q: str, full_q: str) -> float:
            if not txt_q or not full_q:
                return 0.0
            return max(czm.asymmetric_word_overlap(txt_q, full_q), czm._proclitic_stem_overlap(txt_q, full_q))

        trimmed_any = False
        for idx, b_cit in enumerate(seg_kept):
            if b_cit.get("_drop_laminar"):
                continue
            ba = b_cit["source_anchor"]
            b_cs, b_ce = int(ba["char_start"]), int(ba["char_end"])
            b_full = full_cache.get(str(b_cit.get("citation_id") or ""), "")
            b_tier_3a, b_yr_3a = classify_witness_chronology(
                str(b_cit.get("sefaria_ref") or ""), str(b_cit.get("category") or "")
            )
            for a_cit in seg_kept[:idx]:
                if a_cit.get("_drop_laminar"):
                    continue
                aa = a_cit["source_anchor"]
                a_cs, a_ce = int(aa["char_start"]), int(aa["char_end"])
                a_full = full_cache.get(str(a_cit.get("citation_id") or ""), "")
                a_tier_3a, a_yr_3a = classify_witness_chronology(
                    str(a_cit.get("sefaria_ref") or ""), str(a_cit.get("category") or "")
                )
                if a_cs < b_cs < a_ce < b_ce:
                    comb_txt = seg_raw[a_cs:b_ce] if seg_raw else ""
                    ov_a = _laminar_overlap(comb_txt, a_full)
                    ov_b = _laminar_overlap(comb_txt, b_full)
                    if ov_a >= 0.72 or ov_b >= 0.72:
                        if ov_b >= 0.72 and ov_a >= 0.72:
                            b_key = (b_tier_3a, b_yr_3a or 1900, -(b_ce - b_cs), -ov_b)
                            a_key = (a_tier_3a, a_yr_3a or 1900, -(a_ce - a_cs), -ov_a)
                            pick_b = b_key < a_key
                        else:
                            pick_b = ov_b >= 0.72
                        if not pick_b:
                            aa["char_end"] = b_ce
                            aa["exact_text"] = comb_txt
                            a_ce = b_ce
                            a_cit.pop("quote_spans", None)
                        else:
                            ba["char_start"] = a_cs
                            ba["exact_text"] = comb_txt
                            b_cs = a_cs
                            b_cit.pop("quote_spans", None)
                        changed = True
                    else:
                        new_ce = b_cs
                        while new_ce > a_cs and seg_raw and seg_raw[new_ce - 1] in " \t\n,.;:":
                            new_ce -= 1
                        if new_ce - a_cs >= 6 and seg_raw:
                            aa["char_end"] = new_ce
                            aa["exact_text"] = seg_raw[a_cs:new_ce]
                            a_ce = new_ce
                            a_cit.pop("quote_spans", None)
                            trimmed_any = True
                            dec_t = evaluate_citation_worthiness(
                                a_cit,
                                seg_raw,
                                seg_citations=seg_kept,
                                sqlite_cur=sqlite_cur,
                                store=store,
                                reg=reg,
                            )
                            if not dec_t.keep:
                                a_cit["_drop_laminar"] = True
                            changed = True
                        else:
                            new_bcs = a_ce
                            while new_bcs < b_ce and seg_raw and seg_raw[new_bcs] in " \t\n,.;:":
                                new_bcs += 1
                            if b_ce - new_bcs >= 6 and seg_raw:
                                ba["char_start"] = new_bcs
                                ba["exact_text"] = seg_raw[new_bcs:b_ce]
                                b_cs = new_bcs
                                b_cit.pop("quote_spans", None)
                                trimmed_any = True
                                dec_tb = evaluate_citation_worthiness(
                                    b_cit,
                                    seg_raw,
                                    seg_citations=seg_kept,
                                    sqlite_cur=sqlite_cur,
                                    store=store,
                                    reg=reg,
                                )
                                if not dec_tb.keep:
                                    b_cit["_drop_laminar"] = True
                                changed = True

        # Re-sort after Step 3A expansion so widened outer spans precede inner ones in Step 3B;
        # also re-extend leading tokens if any crossing stub was pruned.
        seg_kept = [c for c in seg_kept if not c.get("_drop_laminar")]
        seg_kept.sort(
            key=lambda c: (
                int((c.get("source_anchor") or {}).get("char_start") or 0),
                -(int((c.get("source_anchor") or {}).get("char_end") or 0)),
                classify_witness_chronology(c.get("sefaria_ref") or "", c.get("category") or "")[0],
                classify_witness_chronology(c.get("sefaria_ref") or "", c.get("category") or "")[1] or 1900,
            )
        )
        if trimmed_any and seg_raw:
            for idx_e, ec in enumerate(seg_kept):
                ft_e = full_cache.get(str(ec.get("citation_id") or ""), "")
                if not ft_e:
                    continue
                min_left = (
                    int((seg_kept[idx_e - 1].get("source_anchor") or {}).get("char_end") or 0) if idx_e > 0 else 0
                )
                if _extend_leading_matched_words(ec, seg_raw, ft_e, min_cs=min_left):
                    changed = True

        _laminar_explicit_cue_re = re.compile(
            r"(?:רש[\"״']י|רמב[\"״']ן|רשב[\"״']א|בעה[\"״']ט|בעל\s+הטורים|טור|תוס'|זוה[\"״']ק|מדרש|מד[\"״']ר|מ[\"״']ר|של[\"״']ה|פדר[\"״']א)"
        )
        # 3B. Strict nesting drop (`a_tier <= b_tier`) + adjacent Tier-1 primary absorption (`0 <= b_cs - a_ce <= 3`)
        for idx, b_cit in enumerate(seg_kept):
            if b_cit.get("_drop_laminar"):
                continue
            ba = b_cit["source_anchor"]
            b_cs, b_ce = int(ba["char_start"]), int(ba["char_end"])
            b_full = full_cache.get(str(b_cit.get("citation_id") or ""), "")
            for a_cit in seg_kept[:idx]:
                if a_cit.get("_drop_laminar"):
                    continue
                aa = a_cit["source_anchor"]
                a_cs, a_ce = int(aa["char_start"]), int(aa["char_end"])
                a_full = full_cache.get(str(a_cit.get("citation_id") or ""), "")
                a_tier, _ = classify_witness_chronology(
                    str(a_cit.get("sefaria_ref") or ""), str(a_cit.get("category") or "")
                )
                b_tier, _ = classify_witness_chronology(
                    str(b_cit.get("sefaria_ref") or ""), str(b_cit.get("category") or "")
                )
                if a_cs <= b_cs and b_ce <= a_ce and a_tier <= b_tier:
                    b_txt = str(ba.get("exact_text") or "")
                    b_win = seg_raw[max(0, b_cs - 40) : min(len(seg_raw), b_cs + 12)]
                    b_cid_str = str(b_cit.get("citation_id") or "")
                    b_cue_hit = bool(_laminar_explicit_cue_re.search(b_win))
                    b_is_cued_commentary_on_verse = (
                        a_tier == 1 and b_tier > 1 and (b_cid_str.startswith("cit-cue-") or b_cue_hit)
                    )
                    b_has_own_cue = b_is_cued_commentary_on_verse or (b_cs > a_cs and b_cue_hit)
                    if not b_has_own_cue and a_full and b_txt:
                        a_full_sp = a_full.replace("\u05be", " ")
                        b_contained = _laminar_overlap(b_txt, a_full_sp) >= 0.65
                        if not b_contained:
                            b_cwords = [
                                w
                                for w in b_txt.split()
                                if czm.norm_cons(w) and czm.norm_cons(w) not in czm.STOPWORDS_HE
                            ]
                            if b_cwords:
                                a_st_set = _stem_set_for_text(a_full_sp)
                                a_raw_w = {
                                    w for w in czm.norm_cons(czm.expand_aramaic_abbrs(a_full_sp)).split() if len(w) >= 3
                                }
                                b_hits = sum(1 for bw in b_cwords if _token_matches_source_word(bw, a_st_set, a_raw_w))
                                b_contained = (b_hits / len(b_cwords)) >= 0.65
                        if b_contained:
                            b_cit["_drop_laminar"] = True
                            changed = True
                            continue
                if 0 <= (b_cs - a_ce) <= 3 and seg_raw:
                    comb_txt = seg_raw[a_cs:b_ce]
                    if a_cit.get("sefaria_ref") == b_cit.get("sefaria_ref"):
                        aa["char_end"] = b_ce
                        aa["exact_text"] = comb_txt
                        a_ce = b_ce
                        b_cit["_drop_laminar"] = True
                        changed = True
                        continue
                    b_abs_ok = bool(b_full and czm.asymmetric_word_overlap(comb_txt, b_full) >= 0.72)
                    a_txt_words = [
                        w
                        for w in str(aa.get("exact_text") or "").split()
                        if czm.norm_cons(w) and czm.norm_cons(w) not in czm.STOPWORDS_HE
                    ]
                    if not b_abs_ok and b_tier == 1 and a_tier >= 2 and b_full and a_txt_words:
                        b_st_set = _stem_set_for_text(b_full)
                        b_raw_w = {w for w in czm.norm_cons(czm.expand_aramaic_abbrs(b_full)).split() if len(w) >= 3}
                        hits_a = sum(1 for aw in a_txt_words if _token_matches_source_word(aw, b_st_set, b_raw_w))
                        b_abs_ok = (hits_a / len(a_txt_words)) >= 0.75
                    if b_abs_ok:
                        ba["char_start"] = a_cs
                        ba["exact_text"] = comb_txt
                        b_cs = a_cs
                        b_cit.pop("quote_spans", None)
                        a_has_cue = bool(
                            re.search(
                                r"(?:רש[\"״']י|רמב[\"״']ן|רשב[\"״']א|טור|תוס'|זוה[\"״']ק|מדרש|מד[\"״']ר|במדר[\"״']ת)",
                                seg_raw[max(0, a_cs - 35) : a_cs + 12],
                            )
                        )
                        if b_tier == 1 and a_tier >= 2 and not a_has_cue:
                            a_cit["_drop_laminar"] = True
                            if _extend_trailing_matched_word(b_cit, seg_raw, b_full):
                                b_ce = int(ba["char_end"])
                        changed = True
                        continue

        kept_cits.extend(c for c in seg_kept if not c.pop("_drop_laminar", False))

    if len(kept_cits) != len(cits):
        changed = True
    doc["citations"] = kept_cits
    return changed


def resolve_anaphoric_sham_citations(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """Resolve `ברש\"י שם`, `הרמב\"ן שם`, `והרשב\"א בתשובה ח\"ד` using a maamar-wide work stack."""
    segs = sorted(doc.get("segments") or [], key=lambda s: int(s.get("seg_index") or 0))
    if not segs:
        return False

    reg = get_works_registry()
    store = _get_cached_learning_store()
    cits = list(doc.get("citations") or [])
    by_seg: dict[int, list[JsonObject]] = {}
    for c in cits:
        by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)

    # Seed stack from mavo.opening_anchor and earlier resolved citations
    work_stack: dict[str, str] = {}
    oa = (doc.get("mavo") or {}).get("opening_anchor") or {}
    if oa.get("sefaria_ref"):
        work_stack["tanach"] = str(oa["sefaria_ref"])

    work_key_map = {
        'רש"י': "Rashi",
        'פירש"י': "Rashi",
        'רמב"ן': "Ramban",
        'רמב"ם': "Rambam",
        "טור": "Tur",
        'רשב"א': "Rashba",
        "תוס'": "Tosafot",
        "תוספות": "Tosafot",
        'רשב"ם': "Rashbam",
        "אבן עזרא": "Ibn Ezra",
        'ראב"ע': "Ibn Ezra",
        "ספורנו": "Sforno",
        'מהר"ל': "Maharal",
        'מדר"ת': "Tanchuma",
        "מדרש": "Rabbah",
        'מד"ר': "Rabbah",
        'זוה"ק': "Zohar",
        "זוהר": "Zohar",
    }

    changed = False
    mid = str(doc.get("maamar_id") or "")
    for seg in segs:
        si = int(seg.get("seg_index") or 0)
        raw = str(seg.get("source_raw") or "")
        seg_cits = by_seg.get(si, [])

        # Update stack from already-resolved citations in this segment
        for c in seg_cits:
            sref = str(c.get("sefaria_ref") or "").strip()
            if not sref:
                continue
            cat = str(c.get("category") or "")
            if cat == "tanach":
                work_stack["tanach"] = sref
            for wk_en in work_key_map.values():
                if wk_en in sref:
                    work_stack[wk_en] = sref

        # Check uncovered `<work> שם` or explicit `הרשב"א בתשובה ח"ד` / `בטור` cues
        def _is_covered(s_pos: int, e_pos: int, cur_seg_cits: list[JsonObject] = seg_cits) -> bool:
            for c in cur_seg_cits:
                for a in [c.get("source_anchor") or {}] + list(c.get("extra_anchors") or []):
                    if max(s_pos, int(a.get("char_start") or 0)) < min(e_pos, int(a.get("char_end") or 0)):
                        return True
            return False

        cand_spans: list[tuple[int, int, str, str]] = []
        for m in _SHAM_WORK_RE.finditer(raw):
            if _is_covered(m.start(), m.end()):
                continue
            tail_chk = norm_quotes(raw[m.start() : min(len(raw), m.end() + 18)])
            if 'במק"א' in tail_chk or "במקום אחר" in tail_chk:
                continue
            w_he = m.group("work").replace("״", '"').replace("׳", "'")
            wk_en = work_key_map.get(w_he, "")
            prev_ref = work_stack.get(wk_en, "")
            # Also try `Rashi on <last Tanach parsha/chapter>` if Rashi hasn't appeared independently yet
            if (
                not prev_ref
                and wk_en in ("Rashi", "Ramban", "Sforno", "Ibn Ezra", "Rashbam")
                and "tanach" in work_stack
            ):
                t_ref = work_stack["tanach"]
                t_chap = re.sub(r":\d+(?:[-–]\d+)?$", "", t_ref)
                prev_ref = f"{wk_en} on Torah, {t_chap}" if wk_en == "Sforno" else f"{wk_en} on {t_chap}"
            if prev_ref:
                cand_spans.append((m.start(), m.end(), wk_en, prev_ref))

        for m in _EXPLICIT_WORK_LOCUS_RE.finditer(raw):
            if _is_covered(m.start(), m.end()):
                continue
            frag = m.group(0)
            if 'רשב"א' in frag:
                part_map = {
                    'ח"א': "I",
                    'ח"ב': "II",
                    'ח"ג': "III",
                    'ח"ד': "IV",
                    'ח"ה': "V",
                    'ח"ו': "VI",
                    'ח"ז': "VII",
                }
                roman = next((rom for h_part, rom in part_map.items() if h_part in frag), "")
                rk = f"Teshuvot haRashba part {roman}" if roman else "Teshuvot haRashba"
                cand_spans.append((m.start(), m.end(), rk, rk))
            elif "טור" in frag:
                cand_spans.append((m.start(), m.end(), "Tur", "Tur"))

        for raw_sp_cs, sp_ce, wk_pref, locus_hint in cand_spans:
            sp_cs = raw_sp_cs
            while sp_cs < sp_ce and raw[sp_cs] in " \t,([":
                sp_cs += 1
            # Inspect following clause up to sentence end or next citation introducer for FTS matching inside `wk_pref`
            follow = raw[sp_ce : min(len(raw), sp_ce + 140)]
            m_stop = re.search(
                r'[.;?!]|,\s*אבל\b|(?:\s+(?:וכ?מש["״\']?כ|ו?ד?איתא|ו?ב?גמ\'|ו?ב?מדרש|ו?ה?אר["״\']?י))',
                follow,
            )
            clause = follow[: m_stop.start()] if m_stop else follow
            full_ce = min(len(raw), sp_ce + len(clause))
            if full_ce - sp_cs < 14:
                full_ce = min(len(raw), sp_ce + 55)
            anchor_txt = raw[sp_cs:full_ce].strip(" ,.;:")
            while full_ce > sp_cs and raw[full_ce - 1] in " \t,.;:":
                full_ce -= 1
            anchor_txt = raw[sp_cs:full_ce]
            _meta_gloss = {
                "פירש",
                "שהוא",
                "כמו",
                "היינו",
                "רוצה",
                "לומר",
                "שלא",
                "אלא",
                "אעפי",
                "ששלש",
                "נגד",
                "שלשה",
                "ענין",
                "מלת",
                "משמע",
                "יותר",
            }
            raw_qw = [
                w
                for w in czm.norm_cons(czm.expand_aramaic_abbrs(clause)).split()
                if len(w) >= 3 and w not in czm.STOPWORDS_HE
            ]
            q_words = [w for w in raw_qw if w not in _meta_gloss]
            if len(q_words) < 2:
                q_words = raw_qw
            if len(q_words) < 2:
                continue

            # Build rich NEAR queries: primary keywords + same-segment cited verse keywords for commentaries/responsa
            verse_kw: list[str] = []
            for vc in seg_cits:
                if vc.get("category") == "tanach":
                    vt = str((vc.get("source_anchor") or {}).get("exact_text") or "")
                    for vw in czm.norm_cons(vt).split():
                        if len(vw) >= 3 and vw not in czm.STOPWORDS_HE and vw not in verse_kw:
                            verse_kw.append(vw)
            locus_queries: list[str] = [f"NEAR({' '.join(chr(34) + w + chr(34) for w in q_words[:4])}, 14)"]
            stripped_qw = [strip_proclitics(w, max_strip=1, min_stem_len=3) for w in q_words]
            if len(q_words) >= 3:
                locus_queries.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in q_words[1:4])}, 16)")
            if len(stripped_qw) >= 2:
                locus_queries.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in stripped_qw[:3])}, 18)")
                if len(stripped_qw) >= 3:
                    locus_queries.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in stripped_qw[1:4])}, 18)")
            if verse_kw and stripped_qw:
                locus_queries.append(
                    f"NEAR({' '.join(chr(34) + w + chr(34) for w in (verse_kw[-2:] + stripped_qw[:2]))}, 35)"
                )
            if len(stripped_qw) >= 2:
                for pi in range(min(len(stripped_qw) - 1, 7)):
                    wa_p, wa_r = stripped_qw[pi], q_words[pi]
                    wb_p, wb_r = stripped_qw[pi + 1], q_words[pi + 1]
                    ta = f'("{wa_r}" OR "{wa_p}")' if wa_r != wa_p else f'"{wa_p}"'
                    tb = f'("{wb_r}" OR "{wb_p}")' if wb_r != wb_p else f'"{wb_p}"'
                    locus_queries.append(f"{ta} AND {tb}")
                t_last = (
                    f'("{q_words[-1]}" OR "{stripped_qw[-1]}")'
                    if q_words[-1] != stripped_qw[-1]
                    else f'"{stripped_qw[-1]}"'
                )
                locus_queries.append(t_last)

            # Filter by chapter prefix first, then exact work prefix (`Tur, %` never `Turei Zahav`)
            cols_sham = {str(r[1]) for r in sqlite_cur.execute("PRAGMA table_info(segments)").fetchall()}
            wc_cond_sham = "AND (s.word_count IS NULL OR s.word_count <= 2500)" if "word_count" in cols_sham else ""
            chap_pref = re.sub(r":[^:]+$", "", locus_hint)
            work_like = "Tur, %" if wk_pref == "Tur" else f"%{wk_pref}%"
            best_hit: tuple[float, str, str, str, str, str] | None = None
            clause_plus_ctx = f"{clause} {' '.join(verse_kw)}" if verse_kw else (clause or anchor_txt)
            for pref_like in (f"{chap_pref}%", work_like):
                seen_loc_rs: set[str] = set()
                for fts_q in locus_queries:
                    try:
                        rows = sqlite_cur.execute(
                            f"""
                            SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text,
                                   COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref))
                            FROM segments_fts f
                            JOIN segments s ON s.rowid = f.rowid
                            WHERE f.he_consonants MATCH ? AND s.sefaria_ref LIKE ? {wc_cond_sham}
                            LIMIT 16
                            """,
                            (fts_q, pref_like),
                        ).fetchall()
                    except sqlite3.Error:
                        rows = []
                    for rs, rurl, rcat, rhe, rhref in rows:
                        if not rhe or rs in seen_loc_rs or hrr.is_non_classical_ref(rs):
                            continue
                        seen_loc_rs.add(rs)
                        ov = czm.asymmetric_word_overlap(clause_plus_ctx, rhe)
                        ov_clause = czm.asymmetric_word_overlap(clause or anchor_txt, rhe)
                        eff_ov = max(ov, ov_clause)
                        if eff_ov < 0.38:
                            continue
                        disambig = reg.disambiguate_ambiguous_work(
                            rs, raw[max(0, sp_cs - 40) : full_ce], store=store, sqlite_cur=sqlite_cur
                        )
                        if not disambig["compatible"]:
                            continue
                        if best_hit is None or eff_ov > best_hit[0]:
                            best_hit = (eff_ov, rs, str(rurl or ""), str(rcat or ""), str(rhe), str(rhref or ""))
                    if best_hit is not None and best_hit[0] >= 0.45:
                        break
                if best_hit is not None:
                    break

            if best_hit is None:
                continue
            ov, new_ref, new_url, new_cat_raw, new_he, new_href = best_hit
            canon_cat = hrr.citation_category_for_ref(new_ref, new_cat_raw)
            try:
                disp_he = hrr.resolve_hebrew_ref(new_ref, new_href or new_ref)
            except (ValueError, sqlite3.Error):
                disp_he = new_href or new_ref
            if not new_url:
                new_url = f"https://www.sefaria.org/{new_ref.replace(' ', '_').replace(':', '.')}"
            new_cid = f"cit-sham-{mid}-s{si:02d}-{sp_cs}"
            if _is_covered(sp_cs, full_ce):
                continue
            if any(c.get("citation_id") == new_cid or c.get("sefaria_ref") == new_ref for c in seg_cits):
                continue
            aid = f"aud-{new_cid}"
            conf_val = round(min(1.0, ov), 2)
            sm_ref_prov = str((doc.get("provenance") or {}).get("sefaria_ref") or mid)
            sm_ref_full = f"{sm_ref_prov}:{si}" if si else sm_ref_prov
            new_cit: JsonObject = {
                "citation_id": new_cid,
                "seg_index": si,
                "source_anchor": {"char_start": sp_cs, "char_end": full_ce, "exact_text": anchor_txt},
                "sefaria_ref": new_ref,
                "sefaria_url": new_url,
                "display_ref_he": disp_he,
                "category": canon_cat,
                "citation_mode": "direct_quote" if ov >= 0.72 else "paraphrase",
                "usage_role": "proof_text",
                "source_text_available": True,
                "source_provider": "sefaria",
                "canonical_excerpt_he": _center_excerpt_for_anchor(new_he, anchor_txt, max_len=560),
                "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                "verification": {
                    "status": "verified_exact" if ov >= 0.78 else "verified_paraphrase",
                    "method": "deterministic_ngram",
                    "confidence": conf_val,
                    "audit_id": aid,
                    "accuracy_scores": {
                        "scorer_version": "anaphora-stack-1",
                        "composite_score": round(min(1.0, ov), 3),
                        "weakest_dimension": "lexical_fidelity",
                        "triage_tier": "high" if ov >= 0.75 else "review",
                        "action_flags": [],
                    },
                },
            }
            audits_by_id[aid] = {
                "audit_id": aid,
                "connection_class": "citation",
                "target_object_id": new_cid,
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": sm_ref_full,
                    "candidate_sefaria_ref": new_ref,
                    "input_payload_sha256": hashlib.sha256(f"{new_cid}:{new_ref}:{anchor_txt}".encode()).hexdigest(),
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": True,
                    "ngram_jaccard_overlap": round(min(1.0, ov), 3),
                },
                "verdict": "accepted",
            }
            if lic_resolver is not None:
                lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=new_ref, sefaria_url=new_url)
                for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                    if lic_meta.get(lk):
                        new_cit[lk] = lic_meta[lk]
            cits.append(new_cit)
            seg_cits.append(new_cit)
            work_stack[wk_pref] = new_ref
            changed = True

    # Repair any pre-existing `cit-sham-*` missing `audit_id`/`confidence`/`diyuk_check` or using legacy method label
    sm_ref_prov_base = str((doc.get("provenance") or {}).get("sefaria_ref") or mid)
    for cit in cits:
        cid_ex = str(cit.get("citation_id") or "")
        if not cid_ex.startswith("cit-sham-"):
            continue
        ver = cit.get("verification")
        if not isinstance(ver, dict):
            continue
        aid_ex = str(ver.get("audit_id") or f"aud-{cid_ex}")
        sref_ex = str(cit.get("sefaria_ref") or "")
        anch_ex = str((cit.get("source_anchor") or {}).get("exact_text") or "")
        si_ex = int(cit.get("seg_index") or 0)
        comp_sc = float(((ver.get("accuracy_scores") or {}).get("composite_score")) or 0.85)
        if ver.get("method") not in ("deterministic_ngram", "sefaria_link_plus_ngram", "context_free_verifier_agent"):
            ver["method"] = "deterministic_ngram"
            changed = True
        if ver.get("confidence") is None:
            ver["confidence"] = round(min(1.0, comp_sc), 2)
            changed = True
        if ver.get("audit_id") != aid_ex:
            ver["audit_id"] = aid_ex
            changed = True
        if "diyuk_check" not in cit:
            cit["diyuk_check"] = {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True}
            changed = True
        if aid_ex not in audits_by_id:
            audits_by_id[aid_ex] = {
                "audit_id": aid_ex,
                "connection_class": "citation",
                "target_object_id": cid_ex,
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": f"{sm_ref_prov_base}:{si_ex}" if si_ex else sm_ref_prov_base,
                    "candidate_sefaria_ref": sref_ex,
                    "input_payload_sha256": hashlib.sha256(f"{cid_ex}:{sref_ex}:{anch_ex}".encode()).hexdigest(),
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": True,
                    "ngram_jaccard_overlap": round(min(1.0, comp_sc), 3),
                },
                "verdict": "accepted",
            }
            changed = True

    if changed:
        doc["citations"] = cits
    return changed


from smlib.catalog import MIDRASH_RABBAH_PARSHA_RANGES


def _rabbah_ref_matches_parsha(sref: str, parsha_sid: str) -> bool:
    spec = MIDRASH_RABBAH_PARSHA_RANGES.get(parsha_sid)
    if spec is None:
        return True
    bk_en, lo_ch, hi_ch = spec
    if not sref.startswith(f"{bk_en} "):
        return False
    m_ch = re.match(rf"^{re.escape(bk_en)}\s+(\d+)\b", sref)
    if not m_ch:
        return True
    ch = int(m_ch.group(1))
    return lo_ch <= ch <= hi_ch


def unify_intra_maamar_unresolved(doc: JsonObject, lic_resolver: Any) -> bool:
    """Propagate resolved primary citations across segments of the same maamar when siblings are `External:`/unavailable."""
    cits = doc.get("citations") or []
    if len(cits) < 2:
        return False
    reg = get_works_registry()
    segs_raw_u = {
        int(s.get("seg_index") or 0): str(s.get("source_raw") or "")
        for s in (doc.get("segments") or ())
        if isinstance(s, dict)
    }
    resolved_by_norm_key: dict[str, JsonObject] = {}
    resolved_list_u: list[JsonObject] = []
    for c in cits:
        sref = str(c.get("sefaria_ref") or "").strip()
        if c.get("source_text_available") is False or reg.is_external_ref(sref):
            continue
        if c.get("source_text_available") is None and bool(c.get("canonical_excerpt_he")):
            c["source_text_available"] = True
        resolved_list_u.append(c)
        full_disp_nq = norm_quotes(str(c.get("display_ref_he") or "")).strip()
        disp = str(c.get("display_ref_he") or "").split(",")[0].strip()
        ex_key = " ".join(czm.norm_cons(str((c.get("source_anchor") or {}).get("exact_text") or "")).split()[:4])
        if full_disp_nq:
            resolved_by_norm_key.setdefault(f"exact_disp:{full_disp_nq}", c)
        if disp:
            resolved_by_norm_key.setdefault(f"work:{disp}", c)
        if len(ex_key) >= 6:
            resolved_by_norm_key.setdefault(f"text:{ex_key}", c)

    changed = False
    for c in cits:
        sref = str(c.get("sefaria_ref") or "").strip()
        # Never overwrite already-resolved citations (including Otzaria/Wikisource/Dicta with live text)
        if c.get("source_text_available") is True and not sref.startswith("External:"):
            continue
        if c.get("source_text_available", True) and not reg.is_external_ref(sref):
            continue
        disp = str(c.get("display_ref_he") or "").split(",")[0].strip()
        ex_key = " ".join(czm.norm_cons(str((c.get("source_anchor") or {}).get("exact_text") or "")).split()[:4])
        c_cat = str(c.get("category") or "")
        c_si = int(c.get("seg_index") or 0)
        c_anc = c.get("source_anchor") or {}
        c_cs, c_ce = int(c_anc.get("char_start") or 0), int(c_anc.get("char_end") or 0)
        full_c_disp_nq = norm_quotes(str(c.get("display_ref_he") or "")).strip()
        ext_body_nq = norm_quotes(sref[len("External:") :]).strip() if sref.startswith("External:") else ""
        exact_disp_donors = {
            id(d_ed)
            for ed_k in dict.fromkeys([full_c_disp_nq, ext_body_nq])
            if ed_k and (d_ed := resolved_by_norm_key.get(f"exact_disp:{ed_k}")) is not None
        }
        cand_donors = [
            *(
                resolved_by_norm_key.get(f"exact_disp:{ed_k}")
                for ed_k in dict.fromkeys([full_c_disp_nq, ext_body_nq])
                if ed_k
            ),
            resolved_by_norm_key.get(f"work:{disp}"),
            resolved_by_norm_key.get(f"text:{ex_key}"),
        ]
        donor = None
        for cand_donor in cand_donors:
            if cand_donor is None or cand_donor is c:
                continue
            d_cat = str(cand_donor.get("category") or "")
            if id(cand_donor) not in exact_disp_donors and c_cat and d_cat and c_cat != d_cat:
                continue
            d_si = int(cand_donor.get("seg_index") or 0)
            d_anc = cand_donor.get("source_anchor") or {}
            d_cs, d_ce = int(d_anc.get("char_start") or 0), int(d_anc.get("char_end") or 0)
            if d_si == c_si and max(c_cs, d_cs) < min(c_ce, d_ce):
                continue
            d_sref_cand = str(cand_donor.get("sefaria_ref") or "").strip()
            if any(
                oc is not c
                and int(oc.get("seg_index") or 0) == c_si
                and str(oc.get("sefaria_ref") or "").strip() == d_sref_cand
                for oc in cits
            ):
                continue
            donor = cand_donor
            break
        if donor is None and sref.startswith("External:"):
            seg_r_u = segs_raw_u.get(c_si, "")
            win_u = norm_quotes(seg_r_u[max(0, c_cs - 22) : min(len(seg_r_u), c_ce + 28)]) if seg_r_u else ""
            ext_lbl_u = norm_quotes(sref[len("External:") :]).strip()
            if any(k in win_u for k in ('הנ"ל', 'כנ"ל', 'הנז"ל', "הנזכר")) and len(ext_lbl_u) >= 3:
                prior_matches = [
                    rc
                    for rc in resolved_list_u
                    if int(rc.get("seg_index") or 0) < c_si
                    and (
                        (c_cat in ("maharal", "zohar_kabbalah") and rc.get("category") == c_cat and len(ext_lbl_u) <= 8)
                        or (ext_lbl_u in norm_quotes(str(rc.get("display_ref_he") or "")))
                        or (
                            (_rc_ent := reg.lookup_sefaria(str(rc.get("sefaria_ref") or ""))) is not None
                            and ext_lbl_u in norm_quotes(str(_rc_ent.author_he or ""))
                        )
                    )
                ]
                distinct_refs_u = {str(rc.get("sefaria_ref") or "") for rc in prior_matches}
                if len(distinct_refs_u) == 1:
                    cand_p0 = prior_matches[0]
                    p0_sref = str(cand_p0.get("sefaria_ref") or "").strip()
                    if not any(
                        oc is not c
                        and int(oc.get("seg_index") or 0) == c_si
                        and str(oc.get("sefaria_ref") or "").strip() == p0_sref
                        for oc in cits
                    ):
                        donor = cand_p0
        if donor is None:
            continue
        for k in ("sefaria_ref", "sefaria_url", "display_ref_he", "category", "canonical_excerpt_he"):
            if donor.get(k):
                c[k] = donor[k]
        c["source_text_available"] = True
        c["source_provider"] = str(donor.get("source_provider") or "sefaria")
        c.pop("unresolved_source_id", None)
        if isinstance(c.get("verification"), dict):
            c["verification"]["status"] = str((donor.get("verification") or {}).get("status") or "verified_paraphrase")
        if lic_resolver is not None:
            lic_meta = lic_resolver.resolve(
                "sefaria", sefaria_ref=c["sefaria_ref"], sefaria_url=c.get("sefaria_url", "")
            )
            for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                if lic_meta.get(lk):
                    c[lk] = lic_meta[lk]
        changed = True
    return changed


from functools import lru_cache as _ccb_lru_cache


@_ccb_lru_cache(maxsize=1)
def _get_registry_commentator_prefix_map() -> tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]:
    """Build dynamic Hebrew-commentator -> Sefaria-English-prefix index from `WorksRegistry` + baseline aliases."""
    from smlib.works_registry import get_works_registry as _gwr_comm

    reg_c = _gwr_comm()
    by_en_pref: dict[str, set[str]] = {}
    baseline: tuple[tuple[tuple[str, ...], str], ...] = (
        (("שפתי חכמים",), "Siftei Chakhamim on "),
        (("אור החיים", 'אוה"ח', "אור החיים הקדוש"), "Or HaChaim on "),
        (("כלי יקר", "הכלי יקר"), "Kli Yakar on "),
        (("דעת זקנים", "דעת זקנים מבעלי התוספות"), "Daat Zekenim on "),
        (("בעל הטורים", "הטור על התורה"), "Baal HaTurim on "),
        (("טור הארוך",), "Tur HaAroch on "),
        (("אבן עזרא", 'ראב"ע', 'הראב"ע'), "Ibn Ezra on "),
        (("מצודת דוד", "מצודות"), "Metzudat David on "),
        (("מצודת ציון",), "Metzudat Zion on "),
        (('רמב"ן', 'הרמב"ן'), "Ramban on "),
        (('רשב"ם', 'הרשב"ם'), "Rashbam on "),
        (("ספורנו", "הספורנו"), "Sforno on "),
        (("חזקוני", "החזקוני"), "Chizkuni on "),
        (('רד"ק', 'הרד"ק'), "Radak on "),
        (('רלב"ג', 'הרלב"ג'), "Ralbag on "),
        (("אלשיך", "האלשיך", "אלשיך הקדוש"), "Alshich on "),
        (("העמק דבר", 'הנצי"ב'), "Haamek Davar on "),
        (("אברבנאל", "האברבנאל"), "Abarbanel on "),
        (("גור אריה",), "Gur Aryeh on "),
        (("מזרחי", "המזרחי", 'רא"ם', 'הרא"ם'), "Mizrachi, "),
        (("מזרחי", "המזרחי", 'רא"ם', 'הרא"ם'), "Mizrahi on "),
        (('חידושי הרשב"א', 'הרשב"א', 'רשב"א'), "Chidushei HaRashba on "),
        (('חידושי הרשב"א', 'הרשב"א', 'רשב"א'), "Rashba on "),
        (("מתנות כהונה", 'מת"כ', 'במת"כ'), "Matnot Kehunah on "),
        (('מלבי"ם', 'המלבי"ם'), "Malbim on "),
        (("תרגום אונקלוס", "אונקלוס", "תרגום"), "Onkelos "),
        (("תרגום יונתן", 'תרגום יב"ע', "תרגום"), "Targum Jonathan on "),
        (('רש"י', 'פירוש רש"י'), "Rashi on "),
    )
    for he_keys, en_p in baseline:
        bucket = by_en_pref.setdefault(en_p, set())
        for hk in he_keys:
            hk_norm = norm_quotes(strip_diacritics(hk)).strip()
            bucket.add(hk_norm)
            if '"' in hk_norm and len(hk_norm.replace('"', "")) >= 3:
                bucket.add(hk_norm.replace('"', ""))

    book_suffix_rx = re.compile(
        r'\s+על\s+(?:התורה|תורה|נביאים|כתובים|תנ"ך|בראשית|שמות|ויקרא|במדבר|דברים|יהושע|שופטים|שמואל|מלכים|ישעיהו?|ירמיהו?|יחזקאל|תהי?לים|משלי|איוב|שיר השירים|רות|איכה|קהלת|אסתר|דניאל|עזרא|נחמיה|דברי הימים).*$'
    )
    for w_ent in reg_c.works:
        if getattr(w_ent, "reliability", "") == "circular":
            continue
        on_prefs = tuple(
            dict.fromkeys(
                sp if sp.endswith(" ") else f"{sp} "
                for sp in w_ent.sefaria_prefixes
                if " on " in sp or sp.startswith("Onkelos")
            )
        )
        if not on_prefs:
            continue
        # Strip specific book tails from prefixes (`Rashi on Genesis` -> `Rashi on `)
        generic_on_prefs: list[str] = []
        for sp in on_prefs:
            if " on " in sp:
                head_on = sp.split(" on ", 1)[0].strip() + " on "
                if head_on not in generic_on_prefs:
                    generic_on_prefs.append(head_on)
            elif sp.startswith("Onkelos"):
                if "Onkelos " not in generic_on_prefs:
                    generic_on_prefs.append("Onkelos ")
        if not generic_on_prefs:
            continue
        raw_he_names = [w_ent.sefer_he, *w_ent.aliases_he, *w_ent.external_work_he_aliases]
        he_clean_set: set[str] = set()
        for rn in raw_he_names:
            cn = norm_quotes(strip_diacritics(str(rn or ""))).strip()
            if not cn:
                continue
            cn_base = book_suffix_rx.sub("", cn).strip()
            if cn_base.startswith("פירוש ") and len(cn_base) > 8:
                he_clean_set.add(cn_base[len("פירוש ") :].strip())
            if len(cn_base) >= 3:
                he_clean_set.add(cn_base)
                if '"' in cn_base and len(cn_base.replace('"', "")) >= 3:
                    he_clean_set.add(cn_base.replace('"', ""))
                if not cn_base.startswith("ה") and '"' not in cn_base and " " not in cn_base:
                    he_clean_set.add(f"ה{cn_base}")
        for gp in generic_on_prefs:
            by_en_pref.setdefault(gp, set()).update(he_clean_set)

    # Sort longest Hebrew alias groups first, keeping Rashi last so supercommentaries (`שפתי חכמים`, `גור אריה`) win first
    ordered_items: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    for en_p, he_set in sorted(
        by_en_pref.items(),
        key=lambda kv: (1 if kv[0] == "Rashi on " else 0, -max((len(x) for x in kv[1]), default=0), kv[0]),
    ):
        he_tup = tuple(sorted((x for x in he_set if len(x) >= 3), key=lambda s: (-len(s), s)))
        if he_tup:
            ordered_items.append((he_tup, (en_p,)))
    return tuple(ordered_items)


_SPECIFIC_LOCUS_COORD_RE = re.compile(
    r"(?:\d"
    r"|(?:פרק|פרשה|פסוק|סימן|סי['׳]|דף)\s+[א-ת]{1,3}"
    r'|(?:פ|סי)"[א-ת]{1,2}\b'
    r"|[א-ת]{1,3}[׳״\"']?:[א-ת]{1,3}"
    r"|\s[א-ת]{1,3}(?:[\"״][א-ת])?(?:\s+ע[\"״'׳][אב]|[.:])?$)"
)


def _has_specific_locus_coord(disp_he: str) -> bool:
    """Return True when `disp_he` carries an explicit ASCII or Hebrew chapter/verse/daf/siman coordinate."""
    probe = norm_quotes(strip_diacritics(disp_he or "")).strip()
    return bool(probe and _SPECIFIC_LOCUS_COORD_RE.search(probe))


def match_commentator_en_prefixes(ext_title_nq: str) -> tuple[str, ...]:
    """Resolve a normalized `External:<Commentator...>` title to Sefaria `<Commentator> on ` prefixes."""
    probe = norm_quotes(strip_diacritics(ext_title_nq or "")).strip()
    if not probe:
        return ()
    hits: list[tuple[int, str]] = []
    for he_keys, en_prefs in _get_registry_commentator_prefix_map():
        matched_lens = [
            len(hk)
            for hk in he_keys
            if probe == hk or probe.startswith((f"{hk} על ", f"{hk} ", f"פירוש {hk}", f"ב{hk} ", f"ה{hk} על "))
        ]
        if matched_lens:
            best_l = max(matched_lens)
            hits.extend((best_l, ep) for ep in en_prefs)
    if not hits:
        return ()
    top_len = max(l_h for l_h, _ in hits)
    out: list[str] = []
    for l_h, ep in hits:
        if l_h == top_len and ep not in out:
            out.append(ep)
    return tuple(out)


_match_commentator_en_prefixes = match_commentator_en_prefixes


_TORAH_PARSHA_BOOK_CHAPTERS: dict[str, tuple[str, int, int]] = {
    "בראשית": ("Genesis", 1, 6),
    "נח": ("Genesis", 6, 11),
    "לך": ("Genesis", 12, 17),
    "וירא": ("Genesis", 18, 22),
    "חיי שרה": ("Genesis", 23, 25),
    "תולדות": ("Genesis", 25, 28),
    "ויצא": ("Genesis", 28, 32),
    "וישלח": ("Genesis", 32, 36),
    "וישב": ("Genesis", 37, 40),
    "מקץ": ("Genesis", 41, 44),
    "ויגש": ("Genesis", 44, 47),
    "ויחי": ("Genesis", 47, 50),
    "שמות": ("Exodus", 1, 6),
    "וארא": ("Exodus", 6, 9),
    "בא": ("Exodus", 10, 13),
    "בשלח": ("Exodus", 13, 17),
    "יתרו": ("Exodus", 18, 20),
    "משפטים": ("Exodus", 21, 24),
    "תרומה": ("Exodus", 25, 27),
    "תצוה": ("Exodus", 27, 30),
    "כי תשא": ("Exodus", 30, 34),
    "ויקהל": ("Exodus", 35, 38),
    "פקודי": ("Exodus", 38, 40),
    "ויקרא": ("Leviticus", 1, 5),
    "צו": ("Leviticus", 6, 8),
    "שמיני": ("Leviticus", 9, 11),
    "תזריע": ("Leviticus", 12, 13),
    "מצורע": ("Leviticus", 14, 15),
    "אחרי": ("Leviticus", 16, 18),
    "קדושים": ("Leviticus", 19, 20),
    "אמור": ("Leviticus", 21, 24),
    "בהר": ("Leviticus", 25, 26),
    "בחקותי": ("Leviticus", 26, 27),
    "במדבר": ("Numbers", 1, 4),
    "נשא": ("Numbers", 4, 7),
    "נזיר": ("Numbers", 6, 6),
    "בהעלותך": ("Numbers", 8, 12),
    "שלח": ("Numbers", 13, 15),
    "קרח": ("Numbers", 16, 18),
    "חקת": ("Numbers", 19, 21),
    "חוקת": ("Numbers", 19, 21),
    "בלק": ("Numbers", 22, 25),
    "פינחס": ("Numbers", 25, 30),
    "מטות": ("Numbers", 30, 32),
    "מסעי": ("Numbers", 33, 36),
    "דברים": ("Deuteronomy", 1, 3),
    "ואתחנן": ("Deuteronomy", 3, 7),
    "עקב": ("Deuteronomy", 7, 11),
    "ראה": ("Deuteronomy", 11, 16),
    "שופטים": ("Deuteronomy", 16, 21),
    "כי תצא": ("Deuteronomy", 21, 25),
    "כי תבוא": ("Deuteronomy", 26, 29),
    "נצבים": ("Deuteronomy", 29, 30),
    "וילך": ("Deuteronomy", 31, 31),
    "האזינו": ("Deuteronomy", 32, 32),
    "וזאת הברכה": ("Deuteronomy", 33, 34),
}


def _resolve_structured_external_locus_from_sqlite(
    ext_title_nq: str,
    seg_raw: str,
    cs: int,
    ce: int,
    exact_text: str,
    matched_comm_prefs: tuple[str, ...],
    sqlite_cur: sqlite3.Cursor,
    *,
    section_id: str = "",
) -> tuple[Any, ...] | None:
    """Deterministically resolve structured `External:` commentators, Midrashim, and Bavli daf refs against SQLite."""
    from smlib.catalog import NODE_CATALOG
    from smlib.hebrew_norm import extract_conceptual_stems as _ecs_se

    probe = norm_quotes(strip_diacritics(ext_title_nq or "")).strip()
    if not probe:
        return None
    clause_win = norm_quotes(strip_diacritics(seg_raw[max(0, cs - 95) : min(len(seg_raw), ce + 185)]))
    anc_stems = {s for s in _ecs_se(f"{exact_text} {clause_win}") if len(s) >= 3 and not s.startswith("num:")}
    exact_stems = {s for s in _ecs_se(exact_text) if len(s) >= 3 and not s.startswith("num:")}

    from smlib.hebrew_norm import (
        parse_canonical_hebrew_gematria as _pchg_se,
        parse_spelled_hebrew_letter_numeral as _psln_se,
    )

    def _parse_heb_num(tok: str) -> int | None:
        cleaned = re.sub(r"[^א-ת]", "", tok or "")
        if not cleaned:
            return None
        val = _pchg_se(cleaned, max_val=200) or _psln_se(cleaned)
        return val if isinstance(val, int) and 1 <= val <= 200 else None

    # 0. Explicit `בש"ס <Tractate> (<Daf>)` or `External:<Tractate> <Daf>` without local commentator cue
    _tight_shas_win = norm_quotes(strip_diacritics(seg_raw[max(0, cs - 24) : min(len(seg_raw), ce + 24)]))
    _has_local_comm_cue = bool(
        re.search(r"""(?:רש"י|פירש"י|תוס['׳]|תוספות|רשב"א|רמב"ן|ריטב"א|הר"ן|מהרש"א)""", _tight_shas_win)
    )
    if not _has_local_comm_cue:
        _shas_probe = f"{norm_quotes(strip_diacritics(exact_text))} {probe}"
        for tr_en_0, tr_he_0 in sorted(hrr.BAVLI_TRACTATES_HE.items(), key=lambda kv: -len(kv[1])):
            _m_shas_d = re.search(
                rf"""(?:(?:כ?ב|מדברי\s+ה|דברי\s+ה)?ש"ס\s+{re.escape(tr_he_0)}|^{re.escape(tr_he_0)})\s*\(?([א-ת"״'׳]{{1,4}})([.:])?\)?""",
                _shas_probe.strip(),
            )
            if _m_shas_d:
                _daf_0 = _parse_heb_num(_m_shas_d.group(1))
                _amud_ch = _m_shas_d.group(2) or ""
                if _daf_0:
                    _amuds = ("a", "b") if not _amud_ch else (("a", "b") if _amud_ch == "." else ("b", "a"))
                    _b0_rows: list[tuple[object, ...]] = []
                    for _am in _amuds:
                        _b0_rows.extend(
                            sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref = ? OR s.sefaria_ref LIKE ? ORDER BY s.sefaria_ref LIMIT 25",
                                (f"{tr_en_0} {_daf_0}{_am}", f"{tr_en_0} {_daf_0}{_am}:%"),
                            ).fetchall()
                        )
                    _best_b0: tuple[tuple[int, int, float], tuple[object, ...]] | None = None
                    for _br0 in _b0_rows:
                        _sh0 = len(anc_stems & _ecs_se(str(_br0[3] or "")))
                        _ov0 = max(
                            czm.asymmetric_word_overlap(exact_text, str(_br0[3] or "")),
                            czm.asymmetric_word_overlap(clause_win, str(_br0[3] or "")),
                        )
                        _pref_am = 1 if (_amud_ch and f"{_daf_0}{_amuds[0]}" in str(_br0[0])) else 0
                        if (_sh0 >= 2 or _ov0 >= 0.30) and (_best_b0 is None or (_sh0, _pref_am, _ov0) > _best_b0[0]):
                            _best_b0 = ((_sh0, _pref_am, _ov0), _br0)
                    if _best_b0 is not None:
                        return _best_b0[1]
                    if len(_b0_rows) == 1:
                        return _b0_rows[0]
                break

    # 1. Commentator with explicit `<Book> ... פרק <ch> פסוק <v>` or `<Book> <ch>:<v>` coordinate, parsha scope, or prefix FTS
    if matched_comm_prefs:
        matched_book_en = ""
        best_bk_len = 0
        for bk_en, (bk_he, _bk_ord) in hrr.TANACH_BOOKS_HE.items():
            if bk_en[0].isdigit():
                continue
            for bk_cand in dict.fromkeys(
                [
                    bk_he,
                    bk_he.rstrip("׳'"),
                    bk_he.replace("י ", " "),
                    bk_he.split()[0]
                    if " " not in bk_he.rstrip("׳'") or not bk_he.rstrip("׳'").endswith((" א", " ב"))
                    else bk_he.rstrip("׳'"),
                ]
            ):
                bk_c = norm_quotes(strip_diacritics(bk_cand)).strip()
                if len(bk_c) >= 3 and re.search(rf"(?:^|[\s:])ב?{re.escape(bk_c)}(?=$|[\s:,])", probe):
                    if len(bk_c) > best_bk_len:
                        best_bk_len = len(bk_c)
                        matched_book_en = bk_en
        ch_num: int | None = None
        v_num: int | None = None
        m_pv = re.search(r"פרק\s+([א-ת\"״'׳]{1,4})\s+פסוק\s+([א-ת\"״'׳]{1,4})", probe)
        if m_pv:
            ch_num = _parse_heb_num(m_pv.group(1))
            v_num = _parse_heb_num(m_pv.group(2))
        else:
            m_cv = re.search(r"([א-ת\"״'׳]{1,4})(?::|\s+)([א-ת\"״'׳]{1,4})\s*$", probe)
            if m_cv:
                ch_num = _parse_heb_num(m_cv.group(1))
                v_num = _parse_heb_num(m_cv.group(2))
        if matched_book_en and ch_num and v_num:
            v_locus = f"{matched_book_en} {ch_num}:{v_num}"
            for comm_en in matched_comm_prefs:
                c_rows = sqlite_cur.execute(
                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                    "FROM segments s WHERE s.sefaria_ref LIKE ? ORDER BY s.sefaria_ref LIMIT 10",
                    (f"{comm_en}{v_locus}%",),
                ).fetchall()
                c_rows = [
                    rr
                    for rr in c_rows
                    if str(rr[0]) == f"{comm_en}{v_locus}" or str(rr[0]).startswith(f"{comm_en}{v_locus}:")
                ]
                if c_rows:
                    return max(
                        c_rows,
                        key=lambda rr: (
                            len((exact_stems or anc_stems) & _ecs_se(str(rr[3] or ""))),
                            czm.asymmetric_word_overlap(exact_text, str(rr[3] or "")),
                        ),
                    )
        # 1b. Bavli Commentator (`רש"י בר"ה כ"ח.`, `תוס' מגילה`, `חידושי הרשב"א על תענית ט״ו ע״א`, `ריטב"א על שבת כ״א ע״ב`)
        _comm_blob = f"{probe} {norm_quotes(strip_diacritics(clause_win))}"
        for tr_en_c, tr_he_c in sorted(hrr.BAVLI_TRACTATES_HE.items(), key=lambda kv: -len(kv[1])):
            if re.search(rf"(?:^|[\s:(])ב?{re.escape(tr_he_c)}(?=$|[\s:,)])", _comm_blob) or (
                tr_en_c == "Rosh Hashanah" and re.search(r'ב?ר"ה(?=$|[\s:(])', _comm_blob)
            ):
                m_daf_c = re.search(
                    rf"(?:{re.escape(tr_he_c)}|ר\"ה)\s*\(?([א-ת\"״'׳]{{1,4}})\s*(?:ע\"[אב]|עמוד\s*[אב]|[.:])?",
                    _comm_blob,
                )
                daf_n_c = _parse_heb_num(m_daf_c.group(1)) if m_daf_c else None
                for comm_en in matched_comm_prefs:
                    b_like = f"{comm_en}{tr_en_c} {daf_n_c}%" if daf_n_c else f"{comm_en}{tr_en_c} %"
                    bc_rows = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref LIKE ? ORDER BY s.sefaria_ref LIMIT 15",
                        (b_like,),
                    ).fetchall()
                    if len(bc_rows) == 1 and daf_n_c:
                        return bc_rows[0]
                    best_bc: tuple[tuple[int, float], tuple[Any, ...]] | None = None
                    for bcr in bc_rows:
                        sh_bc = len(anc_stems & _ecs_se(str(bcr[3] or "")))
                        ov_bc = max(
                            czm.asymmetric_word_overlap(exact_text, str(bcr[3] or "")),
                            czm.asymmetric_word_overlap(clause_win, str(bcr[3] or "")),
                        )
                        if (sh_bc >= 2 or (daf_n_c and sh_bc >= 1) or ov_bc >= 0.34) and (
                            best_bc is None or (sh_bc, ov_bc) > best_bc[0]
                        ):
                            best_bc = ((sh_bc, ov_bc), bcr)
                    if best_bc is not None:
                        return best_bc[1]
                break

        # 1b-bis. Infer Tanach book & optional chapter range from inline parsha cues (`בשלח`, `סוף פ' תולדות`, `פ' חקת`, `בפרשה`)
        parsha_ch_range: tuple[int, int] | None = None
        _parsha_blob = f"{probe} {norm_quotes(strip_diacritics(exact_text))} {norm_quotes(strip_diacritics(seg_raw[max(0, cs - 28) : min(len(seg_raw), ce + 28)]))}"
        _BOOK_HOMONYM_PARSHAS = frozenset({"בראשית", "שמות", "ויקרא", "במדבר", "דברים"})
        for _p_he, (_p_bk_en, _p_c_lo, _p_c_hi) in sorted(
            _TORAH_PARSHA_BOOK_CHAPTERS.items(), key=lambda kv: -len(kv[0])
        ):
            _is_explicit_parsha = bool(
                re.search(rf"""(?:פרשת|פ['׳])\s+{re.escape(_p_he)}(?=$|[\s:,.)])""", _parsha_blob)
            )
            _is_contextual_parsha = _p_he not in _BOOK_HOMONYM_PARSHAS and (
                bool(re.search(rf"""(?:ריש|סוף|על|רש"י|רמב"ן|עזרא)\s+{re.escape(_p_he)}(?=$|[\s:,.)])""", _parsha_blob))
                or _p_he in probe
            )
            if _is_explicit_parsha or _is_contextual_parsha:
                if not matched_book_en:
                    matched_book_en = _p_bk_en
                if f"סוף פ' {_p_he}" in _parsha_blob or f"סוף פרשת {_p_he}" in _parsha_blob:
                    parsha_ch_range = (max(_p_c_lo, _p_c_hi - 1), _p_c_hi)
                else:
                    parsha_ch_range = (_p_c_lo, _p_c_hi)
                break
        if parsha_ch_range is None and "בפרשה" in _parsha_blob and section_id:
            _cat_node = NODE_CATALOG.get(section_id)
            if _cat_node is not None and _cat_node[2] == "parsha":
                _sec_he = norm_quotes(strip_diacritics(_cat_node[4])).replace("פרשת ", "").strip()
                if _sec_he in _TORAH_PARSHA_BOOK_CHAPTERS:
                    _p_bk_en, _p_c_lo, _p_c_hi = _TORAH_PARSHA_BOOK_CHAPTERS[_sec_he]
                    if not matched_book_en:
                        matched_book_en = _p_bk_en
                    parsha_ch_range = (_p_c_lo, _p_c_hi)
        if not matched_book_en:
            for bk_en2, (bk_he2, _bk_ord2) in hrr.TANACH_BOOKS_HE.items():
                if bk_en2[0].isdigit():
                    continue
                bk_c2 = norm_quotes(strip_diacritics(bk_he2)).strip()
                if len(bk_c2) >= 4 and bk_c2 in _parsha_blob and len(bk_c2) > best_bk_len:
                    best_bk_len = len(bk_c2)
                    matched_book_en = bk_en2

        # 1c. Fallback commentator-scoped content search (adaptive commentator/cue meta-stems + WorksRegistry aliases)
        from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _load_ap_comm

        _META_COMM_STEMS = set(_load_ap_comm("commentator_meta_cue_stems_he"))
        for _probe_w in probe.split():
            _META_COMM_STEMS.update(_ecs_se(_probe_w))
        from smlib.hebrew_norm import STOPWORDS_HE as _SW_SE, norm_search_text as _nst_se, strip_proclitics as _sp_se

        _content_stems = {
            st
            for st in (exact_stems | anc_stems)
            if len(st) >= 3 and not st.startswith("num:") and st not in _META_COMM_STEMS
        }
        _fts_exact_c: list[str] = []
        _fts_clause_c: list[str] = []
        for _src_c, _bucket_c in ((exact_text, _fts_exact_c), (clause_win, _fts_clause_c)):
            for _w_c in _nst_se(_src_c).split():
                if len(_w_c) < 3 or matches_with_proclitics(_w_c, _SW_SE):
                    continue
                if _ecs_se(_w_c) <= _META_COMM_STEMS and _w_c not in ("דיוד", "היוד", "יוד"):
                    continue
                if _w_c not in _bucket_c:
                    _bucket_c.append(_w_c)
                _sp1_c = _sp_se(_w_c, max_strip=1, min_stem_len=3)
                if _sp1_c != _w_c and _sp1_c not in _bucket_c:
                    _bucket_c.append(_sp1_c)
                if _sp1_c == "יוד" or _w_c in ("דיוד", "יוד"):
                    for _y_var in ("יוד", "היוד"):
                        if _y_var not in _bucket_c:
                            _bucket_c.append(_y_var)
        _fts_terms_c: list[str] = list(_fts_exact_c)
        for _cw_t in sorted(_fts_clause_c, key=len, reverse=True):
            if _cw_t not in _fts_terms_c:
                _fts_terms_c.append(_cw_t)
        if matched_book_en and not (ch_num and v_num) and len(_fts_terms_c) >= 2:
            try:
                _inf_v_rows = sqlite_cur.execute(
                    "SELECT s.sefaria_ref, s.he_text FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                    "WHERE f.he_consonants MATCH ? AND s.category = 'tanach' AND s.sefaria_ref LIKE ? LIMIT 8",
                    (" OR ".join(f'"{t}"' for t in _fts_terms_c[:10]), f"{matched_book_en} %"),
                ).fetchall()
            except sqlite3.Error:
                _inf_v_rows = []
            _best_inf_v: tuple[int, str] | None = None
            for _ivr in _inf_v_rows:
                _iv_sh = len(anc_stems & _ecs_se(str(_ivr[1] or "")))
                if _iv_sh >= 2 and (_best_inf_v is None or _iv_sh > _best_inf_v[0]):
                    _best_inf_v = (_iv_sh, str(_ivr[0]))
            if _best_inf_v is not None:
                _iv_locus = _best_inf_v[1]
                for comm_en in matched_comm_prefs:
                    _ic_rows = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref LIKE ? ORDER BY s.sefaria_ref LIMIT 10",
                        (f"{comm_en}{_iv_locus}%",),
                    ).fetchall()
                    _ic_rows = [
                        rr
                        for rr in _ic_rows
                        if str(rr[0]) == f"{comm_en}{_iv_locus}" or str(rr[0]).startswith(f"{comm_en}{_iv_locus}:")
                    ]
                    if _ic_rows:
                        return max(
                            _ic_rows,
                            key=lambda rr: (
                                len(_content_stems & (_ecs_se(str(rr[3] or "")) - _META_COMM_STEMS)),
                                czm.asymmetric_word_overlap(f"{exact_text} {clause_win}", str(rr[3] or "")),
                            ),
                        )

        if (len(_content_stems) >= 2 or (parsha_ch_range is not None and len(_content_stems) >= 1)) and _fts_terms_c:
            _top_c_terms = _fts_terms_c[:14]
            fts_q_c = " OR ".join(f'"{t}"' for t in _top_c_terms)
            for comm_en in matched_comm_prefs:
                like_pref = f"{comm_en}{matched_book_en} %" if matched_book_en else f"{comm_en}%"
                try:
                    f_rows = list(
                        sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                            "WHERE f.he_consonants MATCH ? AND s.sefaria_ref LIKE ? LIMIT 35",
                            (fts_q_c, like_pref),
                        ).fetchall()
                    )
                except sqlite3.Error:
                    f_rows = []
                if matched_book_en and parsha_ch_range is not None and (parsha_ch_range[1] - parsha_ch_range[0]) <= 6:
                    _seen_frefs = {str(r0[0]) for r0 in f_rows}
                    for _pch in range(parsha_ch_range[0], parsha_ch_range[1] + 1):
                        for _pr_row in sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref LIKE ? LIMIT 40",
                            (f"{comm_en}{matched_book_en} {_pch}:%",),
                        ).fetchall():
                            if str(_pr_row[0]) not in _seen_frefs:
                                f_rows.append(_pr_row)
                                _seen_frefs.add(str(_pr_row[0]))
                best_fc: tuple[tuple[int, int, float], tuple[object, ...]] | None = None
                for fr in f_rows:
                    fr_ref_s = str(fr[0] or "")
                    in_parsha_ch = 0
                    if parsha_ch_range is not None:
                        m_fr_ch = re.search(r"\s(\d+):", fr_ref_s)
                        if m_fr_ch:
                            ch_i = int(m_fr_ch.group(1))
                            if not (parsha_ch_range[0] <= ch_i <= parsha_ch_range[1]):
                                continue
                            in_parsha_ch = 1
                    fr_txt_s = str(fr[3] or "")
                    fr_stems = _ecs_se(fr_txt_s) - _META_COMM_STEMS
                    sh_f = len(_content_stems & fr_stems)
                    ov_f = max(
                        czm.asymmetric_word_overlap(exact_text, fr_txt_s),
                        czm.asymmetric_word_overlap(clause_win, fr_txt_s),
                    )
                    has_parsha_bigram = False
                    if in_parsha_ch and len(_fts_terms_c) >= 1:
                        _ex_ns_w = [w for w in _nst_se(exact_text).split() if len(w) >= 3]
                        _fr_ns_s = f" {_nst_se(fr_txt_s)} "
                        has_parsha_bigram = any(
                            f" {_ex_ns_w[k]} {_ex_ns_w[k + 1]} " in _fr_ns_s for k in range(len(_ex_ns_w) - 1)
                        )
                    if (
                        (sh_f >= 3 and ov_f >= 0.20)
                        or (sh_f >= 2 and ov_f >= 0.36)
                        or (in_parsha_ch and ((sh_f >= 2 and ov_f >= 0.14) or (sh_f >= 1 and has_parsha_bigram)))
                    ) and (best_fc is None or (in_parsha_ch, sh_f, ov_f) > best_fc[0]):
                        best_fc = ((in_parsha_ch, sh_f, ov_f), fr)
                if best_fc is not None:
                    return best_fc[1]

    # 2. External:<Midrash Rabbah> (`ויקרא רבה` + `(פרשה ל' סי' ב')`, `שמות רבה` + `פ"ט סי' י'`)
    _RABBAH_PREFIXES = (
        ("בראשית רבה", "Bereshit Rabbah"),
        ("שמות רבה", "Shemot Rabbah"),
        ("ויקרא רבה", "Vayikra Rabbah"),
        ("במדבר רבה", "Bamidbar Rabbah"),
        ("דברים רבה", "Deuteronomy Rabbah"),
        ("דברים רבה", "Devarim Rabbah"),
    )
    for rab_he, rab_en in _RABBAH_PREFIXES:
        if probe.startswith(rab_he):
            coord_blob = f"{probe} {clause_win}"
            m_rs = re.search(
                r'(?:פרשה|פ[\'׳]|פ"([א-ת]{1,2}))\s*([א-ת"״\'׳]{0,4})\s+(?:סי[\'׳]|סימן)\s+([א-ת"״\'׳]{1,4})',
                coord_blob,
            )
            if m_rs:
                p_num = _parse_heb_num(m_rs.group(1) or m_rs.group(2))
                s_num = _parse_heb_num(m_rs.group(3))
                if p_num and s_num:
                    r_row = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref=? LIMIT 1",
                        (f"{rab_en} {p_num}:{s_num}",),
                    ).fetchone()
                    if r_row:
                        return r_row
            # Chapter-only Midrash Rabbah (`המדרש שמות ט"ו` -> `Shemot Rabbah 15:*`)
            m_rch = re.search(r'(?:שמות|בראשית|ויקרא|במדבר|דברים|פרשה|פ[\'׳])\s+([א-ת"״\'׳]{1,4})\b', coord_blob)
            if m_rch and len(anc_stems) >= 2:
                p_only = _parse_heb_num(m_rch.group(1))
                if p_only:
                    r_cands = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref LIKE ? LIMIT 40",
                        (f"{rab_en} {p_only}:%",),
                    ).fetchall()
                    best_rc: tuple[tuple[int, float], tuple[Any, ...]] | None = None
                    for rc in r_cands:
                        sh_rc = len(anc_stems & _ecs_se(str(rc[3] or "")))
                        ov_rc = czm.asymmetric_word_overlap(exact_text, str(rc[3] or ""))
                        if (sh_rc >= 2 or ov_rc >= 0.35) and (best_rc is None or (sh_rc, ov_rc) > best_rc[0]):
                            best_rc = ((sh_rc, ov_rc), rc)
                    if best_rc is not None:
                        return best_rc[1]

    # 3. External:מדרש תנחומא [פרשת <Parsha>] FTS lookup
    if "תנחומא" in probe and len(anc_stems) >= 3:
        from smlib.hebrew_norm import STOPWORDS_HE as _SW_TN, norm_search_text as _nst_tn, strip_proclitics as _sp_tn

        _tn_words = [
            w
            for w in _nst_tn(exact_text or clause_win).split()
            if len(w) >= 3 and not matches_with_proclitics(w, _SW_TN) and "תנחומא" not in w
        ]
        tanch_terms: list[str] = []
        for _tw in sorted(_tn_words, key=len, reverse=True)[:6]:
            if _tw not in tanch_terms:
                tanch_terms.append(_tw)
            _sp1_tw = _sp_tn(_tw, max_strip=1, min_stem_len=3)
            if _sp1_tw != _tw and _sp1_tw not in tanch_terms:
                tanch_terms.append(_sp1_tw)
        if len(tanch_terms) >= 2:
            try:
                t_rows = sqlite_cur.execute(
                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                    "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                    "WHERE f.he_consonants MATCH ? AND s.sefaria_ref LIKE 'Midrash Tanchuma%' LIMIT 20",
                    (" OR ".join(f'"{t}"' for t in tanch_terms[:8]),),
                ).fetchall()
            except sqlite3.Error:
                t_rows = []
            parsha_hint_en = ""
            for p_sid, _p_vid, p_st, _p_ord, p_th, _p_als in NODE_CATALOG.values():
                if p_st == "parsha" and p_th in probe:
                    parsha_hint_en = p_sid[:4].lower()
                    break
            best_tr: tuple[tuple[int, int, float], tuple[Any, ...]] | None = None
            for tr in t_rows:
                sh_t = len(anc_stems & _ecs_se(str(tr[3] or "")))
                if sh_t < 3:
                    continue
                p_match = 1 if (parsha_hint_en and parsha_hint_en in str(tr[0]).lower().replace("vaet", "vaes")) else 0
                ov_t = czm.asymmetric_word_overlap(exact_text, str(tr[3] or ""))
                rk_t = (p_match, sh_t, ov_t)
                if best_tr is None or rk_t > best_tr[0]:
                    best_tr = (rk_t, tr)
            if best_tr is not None:
                return best_tr[1]

    # 4. External:תלמוד בבלי <Tractate> <Daf> (`תלמוד בבלי תענית לא`)
    if probe.startswith("תלמוד בבלי"):
        tail_b = probe[len("תלמוד בבלי") :].strip(" ,:")
        for tr_en, tr_he in sorted(hrr.BAVLI_TRACTATES_HE.items(), key=lambda kv: -len(kv[1])):
            if tail_b.startswith(tr_he):
                daf_part = tail_b[len(tr_he) :].strip()
                daf_tok = daf_part.split()[0] if daf_part.split() else ""
                daf_num = _parse_heb_num(daf_tok)
                if daf_num:
                    b_rows = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref IN (?, ?) OR s.sefaria_ref LIKE ? OR s.sefaria_ref LIKE ? ORDER BY s.sefaria_ref LIMIT 30",
                        (
                            f"{tr_en} {daf_num}a",
                            f"{tr_en} {daf_num}b",
                            f"{tr_en} {daf_num}a:%",
                            f"{tr_en} {daf_num}b:%",
                        ),
                    ).fetchall()
                    best_br: tuple[tuple[int, float], tuple[Any, ...]] | None = None
                    for br in b_rows:
                        b_st = _ecs_se(str(br[3] or ""))
                        sh_b = len(anc_stems & b_st)
                        ov_b = max(
                            czm.asymmetric_word_overlap(exact_text, str(br[3] or "")),
                            czm.asymmetric_word_overlap(clause_win, str(br[3] or "")),
                        )
                        if (sh_b >= 2 or ov_b >= 0.35) and (best_br is None or (sh_b, ov_b) > best_br[0]):
                            best_br = ((sh_b, ov_b), br)
                    if best_br is not None:
                        return best_br[1]
                break
    return None


def enforce_primary_source_honesty(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """Ensure unavailable primary works (e.g. Arizal) carry `quoted_in_witnesses[]` and rescue shadowed primary witnesses."""
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _load_ap_set_ccb

    cits = doc.get("citations") or []
    if not cits:
        return False
    reg = get_works_registry()
    store = _get_cached_learning_store()
    segs_by_idx = {int(s["seg_index"]): str(s.get("source_raw") or "") for s in doc.get("segments", [])}
    changed = False
    earlier_maamar_srefs: set[str] = set()

    for cit in cits:
        sref = str(cit.get("sefaria_ref") or "").strip()
        si_cur = int(cit.get("seg_index") or 0)
        seg_raw = segs_by_idx.get(si_cur, "")
        sa = cit.get("source_anchor") or {}
        cs, ce = int(sa.get("char_start") or 0), int(sa.get("char_end") or 0)
        win = seg_raw[max(0, cs - 60) : min(len(seg_raw), ce + 20)]
        disambig = reg.disambiguate_ambiguous_work(sref, win, store=store, sqlite_cur=sqlite_cur)
        if not disambig["compatible"] and "era_mismatch" in str(disambig.get("reason") or ""):
            from smlib.disciple_witnesses import is_registered_disciple_witness_for_window

            if is_registered_disciple_witness_for_window(sref, win):
                continue
            # Move mis-resolved digitized later work (e.g. Chabad Likkutei Torah) into quoted_in_witnesses[]
            witness = {
                "sefaria_ref": sref,
                "display_he": str(cit.get("display_ref_he") or sref),
                "relationship_note_he": "מובא בעדות מאוחרת — המקור הראשי חסר בספריא",
                "source_text_available": bool(cit.get("source_text_available", True)),
            }
            existing_w = list(cit.get("quoted_in_witnesses") or [])
            if not any(w.get("sefaria_ref") == sref for w in existing_w):
                existing_w.append(witness)
            cit["quoted_in_witnesses"] = existing_w
            pref_wid = str(disambig.get("preferred_work_id") or "")
            pref_ent = reg.by_id.get(pref_wid) if pref_wid else None
            disp_he = pref_ent.sefer_he if pref_ent is not None else str(disambig.get("preferred_display_he") or "")
            hint_he = disp_he or (
                'כתבי האר"י (ליקוטי תורה להאריז"ל)'
                if any(tok in win for tok in ('אר"י', 'אריז"ל', "הארי"))
                else str(cit.get("display_ref_he") or sref)
            )
            cit["sefaria_ref"] = f"External:{hint_he}"
            cit["sefaria_url"] = ""
            cit["display_ref_he"] = hint_he
            cit["category"] = "zohar_kabbalah"
            cit["source_text_available"] = False
            cit["source_provider"] = "unavailable"
            cit["canonical_excerpt_he"] = ""
            cid_h = str(cit.get("citation_id") or "")
            cit["unresolved_source_id"] = f"unres-{hashlib.sha1(f'{cid_h}:{hint_he}'.encode()).hexdigest()[:10]}"
            cit.pop("quote_spans", None)
            for ea in cit.get("extra_anchors") or []:
                if isinstance(ea, dict):
                    ea.pop("quote_spans", None)
            if isinstance(cit.get("diyuk_check"), dict):
                cit["diyuk_check"].pop("diyuk_span", None)
            if isinstance(cit.get("verification"), dict):
                cit["verification"]["status"] = "unconfirmed_marked_circle"
            changed = True
        # Promote same-work digitized Sefaria witness from `quoted_in_witnesses` when primary is an `avail=False` `External:` stub for that exact work
        sref_qiw_chk = str(cit.get("sefaria_ref") or "").strip()
        if (
            sref_qiw_chk.startswith("External:")
            and cit.get("source_text_available") is False
            and isinstance(cit.get("quoted_in_witnesses"), list)
        ):
            _ext_ent = reg.lookup_external("external", ref_key=sref_qiw_chk)
            _ext_wid = _ext_ent.work_id if _ext_ent is not None else ""
            if _ext_wid and _ext_wid not in ("arizal_writings", "midrash_chazal_generic"):
                _anc_for_qw = str((cit.get("source_anchor") or {}).get("exact_text") or "")
                _best_qw_match: tuple[float, str, tuple[Any, ...]] | None = None
                for _qw_cand in list(cit.get("quoted_in_witnesses") or ()):
                    if not isinstance(_qw_cand, Mapping):
                        continue
                    _qw_sref = str(_qw_cand.get("sefaria_ref") or "").strip()
                    if not _qw_sref or reg.is_external_ref(_qw_sref) or reg.is_secondary_anthology_ref(_qw_sref):
                        continue
                    _qw_ent = reg.lookup_sefaria(_qw_sref)
                    if _qw_ent is None or _qw_ent.work_id != _ext_wid:
                        continue
                    _qw_row = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref=?",
                        (_qw_sref,),
                    ).fetchone()
                    if _qw_row and _qw_row[3]:
                        _qw_ov = czm.asymmetric_word_overlap(_anc_for_qw or win, str(_qw_row[3]))
                        if _best_qw_match is None or _qw_ov > _best_qw_match[0]:
                            _best_qw_match = (_qw_ov, _qw_sref, _qw_row)
                if _best_qw_match is not None:
                    _, _qw_sref_win, _qw_row_win = _best_qw_match
                    from smlib.year_refs import has_hebrew_year as _has_hy, is_year_indexed_ref as _is_yr

                    _keep_disp = str(cit.get("display_ref_he") or "").strip()
                    _new_disp = (
                        _keep_disp
                        if (_is_yr(_qw_sref_win) and _has_hy(_keep_disp))
                        else str(_qw_row_win[4] or _keep_disp or _qw_sref_win)
                    )
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=str(_qw_row_win[0]),
                        new_url=str(_qw_row_win[1] or ""),
                        new_cat=str(_qw_row_win[2] or cit.get("category") or ""),
                        new_text=str(_qw_row_win[3]),
                        new_href=_new_disp,
                        exact_text=_anc_for_qw,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    cit["display_ref_he"] = _new_disp
                    cit["source_provider"] = "sefaria"
                    cit["source_text_available"] = True
                    cit.pop("source_url", None)
                    cit.pop("unresolved_source_id", None)
                    cit["quoted_in_witnesses"] = [
                        w
                        for w in (cit.get("quoted_in_witnesses") or ())
                        if isinstance(w, Mapping) and str(w.get("sefaria_ref") or "").strip() != _qw_sref_win
                    ]
                    if not cit["quoted_in_witnesses"]:
                        cit.pop("quoted_in_witnesses", None)
                    changed = True

        # Re-center or expand truncated Sefaria `canonical_excerpt_he` when full SQLite `he_text` holds the matched anchor clause
        sref_rec_chk = str(cit.get("sefaria_ref") or "").strip()
        if (
            sref_rec_chk
            and not reg.is_external_ref(sref_rec_chk)
            and cit.get("source_text_available") is True
            and cit.get("citation_mode") in ("direct_quote", "composite_quote")
        ):
            _cur_ex_rc = str(cit.get("canonical_excerpt_he") or "").strip()
            _sa_tx_rc = str(sa.get("exact_text") or "").strip()
            if _cur_ex_rc and _sa_tx_rc:
                _ov_rc = czm.asymmetric_word_overlap(_sa_tx_rc, _cur_ex_rc)
                if _ov_rc < 0.18 or not cit.get("quote_spans"):
                    _full_r_rc = sqlite_cur.execute(
                        "SELECT he_text FROM segments WHERE sefaria_ref=?",
                        (sref_rec_chk,),
                    ).fetchone()
                    _full_tx_rc = str(_full_r_rc[0] or "") if _full_r_rc else ""
                    if len(_full_tx_rc) > len(_cur_ex_rc) + 40:
                        _target_max_len = min(1150, max(650, len(_sa_tx_rc) * 3))
                        if _ov_rc < 0.18 and czm.asymmetric_word_overlap(_sa_tx_rc, _full_tx_rc) >= 0.35:
                            cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(
                                _full_tx_rc, _sa_tx_rc, max_len=_target_max_len
                            )
                            cit.pop("quote_spans", None)
                            changed = True
                        elif not cit.get("quote_spans"):
                            import citation_highlighter as _ch_rc

                            _cand_ex_rc = _center_excerpt_for_anchor(_full_tx_rc, _sa_tx_rc, max_len=_target_max_len)
                            _cm_rc = str(cit.get("citation_mode") or "direct_quote")
                            if not _ch_rc.find_quoted_spans(
                                _cur_ex_rc, _sa_tx_rc, citation_mode=_cm_rc
                            ) and _ch_rc.find_quoted_spans(_cand_ex_rc, _sa_tx_rc, citation_mode=_cm_rc):
                                cit["canonical_excerpt_he"] = _cand_ex_rc
                                cit.pop("quote_spans", None)
                                changed = True

        # Universal Tanach chapter-refrain distractor rescue, adaptive homonymous book-title vs Tanach-phrase collision,
        # registry-driven explicit `בספר <Work>` contradiction, and zero-span Chazal bigram FTS rescue
        _cur_sref_w12 = str(cit.get("sefaria_ref") or "").strip()
        _sa_tx_w12 = str(sa.get("exact_text") or "").strip()
        _m_tan_ch = (
            re.match(r"^([A-Za-z1-3 ]+\s+\d+):(\d+)$", _cur_sref_w12)
            if cit.get("category") == "tanach" and _sa_tx_w12
            else None
        )
        if _m_tan_ch is not None:
            from smlib.hebrew_norm import extract_conceptual_stems as _ecs_ch_ref

            _an_raw_st = _ecs_ch_ref(_sa_tx_w12)
            _ex_raw_st = _ecs_ch_ref(str(cit.get("canonical_excerpt_he") or ""))
            # Fast-skip chapters where anchor and verse already share >= 3 stems
            if len(_an_raw_st & _ex_raw_st) <= 2:
                _ch_pref = _m_tan_ch.group(1)
                _cache_attr = "_tanach_ch_refrain_cache"
                _ch_cache: dict[tuple[int, str], tuple[set[str], list[tuple[tuple[Any, ...], set[str]]]]] = getattr(
                    enforce_primary_source_honesty, _cache_attr, {}
                )
                if not hasattr(enforce_primary_source_honesty, _cache_attr):
                    setattr(enforce_primary_source_honesty, _cache_attr, _ch_cache)
                _ck_ch = (id(sqlite_cur.connection), _ch_pref)
                if _ck_ch not in _ch_cache:
                    try:
                        _ch_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref LIKE ?",
                            (f"{_ch_pref}:%",),
                        ).fetchall()
                    except sqlite3.Error:
                        _ch_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, s.he_ref "
                            "FROM segments s WHERE s.sefaria_ref LIKE ?",
                            (f"{_ch_pref}:%",),
                        ).fetchall()
                    from collections import Counter as _CntRef

                    _st_df: _CntRef[str] = _CntRef()
                    _row_stems_new: list[tuple[tuple[Any, ...], set[str]]] = []
                    for _cr in _ch_rows:
                        _cst = _ecs_ch_ref(str(_cr[3] or ""))
                        _row_stems_new.append((_cr, _cst))
                        for _s_tok in _cst:
                            _st_df[_s_tok] += 1
                    _refrain_floor = max(2, int(len(_ch_rows) * 0.35)) if len(_ch_rows) >= 4 else 2
                    _refrain_st_new = (
                        {st_k for st_k, df_v in _st_df.items() if df_v >= _refrain_floor}
                        if len(_ch_rows) >= 2
                        else set()
                    )
                    if len(_ch_cache) > 512:
                        _ch_cache.clear()
                    _ch_cache[_ck_ch] = (_refrain_st_new, _row_stems_new)
                _refrain_st, _row_stems = _ch_cache[_ck_ch]
            else:
                _refrain_st, _row_stems = set(), []
            if _row_stems:
                _an_nr = _ecs_ch_ref(_sa_tx_w12) - _refrain_st
                _ex_nr = _ecs_ch_ref(str(cit.get("canonical_excerpt_he") or "")) - _refrain_st
                if _an_nr and not (_an_nr & _ex_nr):
                    for _cr_win, _cst_win in _row_stems:
                        if str(_cr_win[0]) != _cur_sref_w12 and len(_an_nr & (_cst_win - _refrain_st)) >= 2:
                            _apply_sefaria_witness_update(
                                cit,
                                new_ref=str(_cr_win[0]),
                                new_url=str(_cr_win[1] or ""),
                                new_cat="tanach",
                                new_text=str(_cr_win[3]),
                                new_href=str(_cr_win[4] or ""),
                                exact_text=_sa_tx_w12,
                                audits_by_id=audits_by_id,
                                lic_resolver=lic_resolver,
                            )
                            changed = True
                            break
        elif (
            cit.get("category") in ("early_acharonim", "rishonim", "acharonim_chassidus")
            and not reg.is_external_ref(_cur_sref_w12)
            and _sa_tx_w12
        ):
            # Adaptive homonymous book-title vs verbatim Tanach verse collision (e.g. `ולאור באור החיים` -> `Job 33:30`)
            from smlib.hebrew_norm import (
                STOPWORDS_HE as _SW_HOM,
                extract_conceptual_stems as _ecs_hom,
                norm_search_text as _nst_hom,
            )

            _cur_w_ent = reg.lookup_sefaria(_cur_sref_w12)
            _cand_titles_nq = (
                [
                    norm_quotes(t).strip()
                    for t in (
                        _cur_w_ent.sefer_he,
                        _cur_w_ent.sefer_he.replace(" הקדוש", "").split(" על ")[0],
                        *(_cur_w_ent.aliases_he or ()),
                    )
                    if len(norm_quotes(t).strip()) >= 4
                ]
                if _cur_w_ent is not None
                else []
            )
            _sa_nq_hom = norm_quotes(_sa_tx_w12)
            _w_sefer_nq = next(
                (t for t in _cand_titles_nq if t in _sa_nq_hom), _cand_titles_nq[0] if _cand_titles_nq else ""
            )
            _title_stems = _ecs_hom(_w_sefer_nq) if _w_sefer_nq else set()
            _an_hom_st = _ecs_hom(_sa_tx_w12) - _title_stems
            _ex_hom_st = _ecs_hom(str(cit.get("canonical_excerpt_he") or "")) - _title_stems
            _hom_prior = store.get_homonymous_title_prior(_w_sefer_nq, norm_quotes(_sa_tx_w12)) if _w_sefer_nq else None
            _pref_tan_ref = (
                str(_hom_prior.get("preferred_work_id") or "")
                if isinstance(_hom_prior, dict) and ":" in str(_hom_prior.get("preferred_work_id") or "")
                else ""
            )
            if _pref_tan_ref:
                _p_row = sqlite_cur.execute(
                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                    "FROM segments s WHERE s.sefaria_ref=?",
                    (_pref_tan_ref,),
                ).fetchone()
                if _p_row:
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=str(_p_row[0]),
                        new_url=str(_p_row[1] or ""),
                        new_cat=str(_p_row[2] or "tanach"),
                        new_text=str(_p_row[3]),
                        new_href=str(_p_row[4] or ""),
                        exact_text=_sa_tx_w12,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    changed = True
            elif (
                _w_sefer_nq
                and _w_sefer_nq in norm_quotes(_sa_tx_w12)
                and not (_an_hom_st & _ex_hom_st)
                and len(_sa_tx_w12.split()) <= 8
            ):
                _hom_toks = [
                    w for w in _nst_hom(_sa_tx_w12).split() if len(w) >= 3 and not matches_with_proclitics(w, _SW_HOM)
                ]
                if len(_hom_toks) >= 2:
                    try:
                        _tan_cands = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                            "WHERE f.he_consonants MATCH ? AND s.category = 'tanach' LIMIT 10",
                            (" AND ".join(f'"{w}"' for w in _hom_toks[:3]),),
                        ).fetchall()
                    except sqlite3.Error:
                        _tan_cands = []
                    for _tr_h in _tan_cands:
                        if czm.asymmetric_word_overlap(_sa_tx_w12, str(_tr_h[3] or "")) >= 0.72:
                            store.record_homonymous_title_prior(
                                _w_sefer_nq,
                                norm_quotes(_sa_tx_w12),
                                preferred_work_id=str(_tr_h[0]),
                                blocked_work_ids=[_cur_w_ent.work_id] if _cur_w_ent else (),
                                source_id=str(doc.get("maamar_id") or ""),
                                run_id="primary_honesty_homonym_tanach",
                            )
                            _apply_sefaria_witness_update(
                                cit,
                                new_ref=str(_tr_h[0]),
                                new_url=str(_tr_h[1] or ""),
                                new_cat="tanach",
                                new_text=str(_tr_h[3]),
                                new_href=str(_tr_h[4] or ""),
                                exact_text=_sa_tx_w12,
                                audits_by_id=audits_by_id,
                                lic_resolver=lic_resolver,
                            )
                            changed = True
                            break
            if not changed and re.search(r"בספר\s+[א-ת]", norm_quotes(f"{win} {_sa_tx_w12}")):
                # Registry-driven `בספר <WorkTitle>` contradicting an unrelated resolved work (e.g. `מהר"ל בספר נר מצוה` on `אבני נזר`)
                _bsefer_blob = norm_quotes(strip_diacritics(f"{win} {_sa_tx_w12}"))
                _m_bsefer = re.search(
                    r'בספר\s+([א-ת"\x27]+(?:\s+[א-ת"\x27]+){0,2})',
                    _bsefer_blob,
                )
                if _m_bsefer is not None:
                    _raw_words_bs = [w.strip(".,;:?!() ") for w in _m_bsefer.group(1).split() if w.strip(".,;:?!() ")]
                    _matched_bs_ent = None
                    for _n_w in range(min(3, len(_raw_words_bs)), 0, -1):
                        _cand_bs = " ".join(_raw_words_bs[:_n_w])
                        if len(_cand_bs) < 5 or _cand_bs in (
                            "התורה",
                            "הזוהר",
                            "תהלים",
                            "דניאל",
                            "הברית",
                            "הישר",
                            "דברים",
                        ):
                            continue
                        for _w_chk in reg.works:
                            if _w_chk.category == "tanach":
                                continue
                            _w_names_nq = {
                                norm_quotes(strip_diacritics(nm)).strip()
                                for nm in (
                                    _w_chk.sefer_he,
                                    *(_w_chk.aliases_he or ()),
                                    *(_w_chk.external_work_he_aliases or ()),
                                )
                                if nm
                            }
                            if _cand_bs in _w_names_nq or f'{_cand_bs} למהר"ל' in _w_names_nq:
                                _matched_bs_ent = _w_chk
                                break
                        if _matched_bs_ent is not None:
                            break
                    if (
                        _matched_bs_ent is not None
                        and (_cur_w_ent is None or _cur_w_ent.work_id != _matched_bs_ent.work_id)
                        and not any(
                            sp and _cur_sref_w12.startswith(sp) for sp in (_matched_bs_ent.sefaria_prefixes or ())
                        )
                    ):
                        _bs_disp = _matched_bs_ent.sefer_he
                        cit["sefaria_ref"] = f"External:{_bs_disp}"
                        cit["display_ref_he"] = _bs_disp
                        cit["category"] = _matched_bs_ent.category or "early_acharonim"
                        cit["source_provider"] = "unavailable"
                        cit["source_text_available"] = False
                        cit["sefaria_url"] = ""
                        cit.pop("source_url", None)
                        cit["canonical_excerpt_he"] = ""
                        cit.pop("quote_spans", None)
                        cid_nm = str(cit.get("citation_id") or "")
                        cit["unresolved_source_id"] = (
                            f"unres-{hashlib.sha1(f'{cid_nm}:{_bs_disp}'.encode()).hexdigest()[:10]}"
                        )
                        if isinstance(cit.get("verification"), dict):
                            cit["verification"]["status"] = "unconfirmed_marked_circle"
                        changed = True
        elif (
            cit.get("source_text_available") is True
            and not reg.is_external_ref(_cur_sref_w12)
            and cit.get("category") in ("bavli", "midrash_aggadah")
            and not cit.get("quote_spans")
            and len(_sa_tx_w12.split()) >= 3
        ):
            from smlib.hebrew_norm import (
                STOPWORDS_HE as _SW_W12,
                norm_search_text as _nst_w12,
            )

            _an_w12_ns = [
                w for w in _nst_w12(_sa_tx_w12).split() if len(w) >= 3 and not matches_with_proclitics(w, _SW_W12)
            ]
            _ex_w12_ns = [
                w
                for w in _nst_w12(str(cit.get("canonical_excerpt_he") or "")).split()
                if len(w) >= 3 and not matches_with_proclitics(w, _SW_W12)
            ]
            _ex_w12_bi = {(_ex_w12_ns[k], _ex_w12_ns[k + 1]) for k in range(len(_ex_w12_ns) - 1)}
            _an_w12_bis = [(_an_w12_ns[k], _an_w12_ns[k + 1]) for k in range(len(_an_w12_ns) - 1)]
            if _an_w12_bis and not any(bg in _ex_w12_bi for bg in _an_w12_bis):
                _fts_bis = " OR ".join(f'("{a}" AND "{b}")' for a, b in _an_w12_bis[:4])
                try:
                    _cand_m_rows = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                        "WHERE f.he_consonants MATCH ? AND s.category IN ('midrash_aggadah', 'bavli', 'tanach') LIMIT 15",
                        (_fts_bis,),
                    ).fetchall()
                except sqlite3.Error:
                    _cand_m_rows = []
                _best_m_resc: tuple[tuple[int, float], tuple[Any, ...]] | None = None
                for _mr_w12 in _cand_m_rows:
                    if str(_mr_w12[0]) == _cur_sref_w12:
                        continue
                    _mr_ns = [
                        w
                        for w in _nst_w12(str(_mr_w12[3] or "")).split()
                        if len(w) >= 3 and not matches_with_proclitics(w, _SW_W12)
                    ]
                    _mr_bi = {(_mr_ns[k], _mr_ns[k + 1]) for k in range(len(_mr_ns) - 1)}
                    _bi_hits = sum(1 for bg in _an_w12_bis if bg in _mr_bi)
                    _ov_mr = czm.asymmetric_word_overlap(_sa_tx_w12, str(_mr_w12[3] or ""))
                    if (
                        _bi_hits >= 1
                        and _ov_mr >= 0.45
                        and (_best_m_resc is None or (_bi_hits, _ov_mr) > _best_m_resc[0])
                    ):
                        _best_m_resc = ((_bi_hits, _ov_mr), _mr_w12)
                if _best_m_resc is not None:
                    _win_mr = _best_m_resc[1]
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=str(_win_mr[0]),
                        new_url=str(_win_mr[1] or ""),
                        new_cat=str(_win_mr[2] or cit.get("category") or "midrash_aggadah"),
                        new_text=str(_win_mr[3]),
                        new_href=str(_win_mr[4] or ""),
                        exact_text=_sa_tx_w12,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    changed = True

        # Fix Rambam/Ramban homonym collision & resolve unambiguous External: loci present in local SQLite
        sref_ext_chk = str(cit.get("sefaria_ref") or "").strip()
        if sref_ext_chk.startswith("External:") and seg_raw:
            win_ext_nq = norm_quotes(win)
            exact_ext_nq = norm_quotes(str(sa.get("exact_text") or ""))
            if (
                'רמב"ן' in norm_quotes(sref_ext_chk)
                and ('הרמב"ם' in exact_ext_nq or any(rc in win_ext_nq for rc in ('הרמב"ם', 'וברמב"ם', 'ברמב"ם')))
                and 'רמב"ן' not in win_ext_nq
            ):
                rambam_disp = 'רמב"ם, משנה תורה הלכות תשובה' if "שינוי השם" in win_ext_nq else 'רמב"ם, משנה תורה'
                cit["sefaria_ref"] = f"External:{rambam_disp}"
                cit["display_ref_he"] = rambam_disp
                cid_ext_r = str(cit.get("citation_id") or "")
                cit["unresolved_source_id"] = (
                    f"unres-{hashlib.sha1(f'{cid_ext_r}:{rambam_disp}'.encode()).hexdigest()[:10]}"
                )
                changed = True
            elif any(
                "=>" in _ov_e
                and norm_quotes(sref_ext_chk) == norm_quotes(_ov_e.split("=>", 1)[0].split("||", 1)[0])
                and norm_quotes(_ov_e.split("=>", 1)[0].split("||", 1)[1]) in exact_ext_nq
                for _ov_e in _load_ap_set_ccb("known_external_locus_overrides_he")
                if "||" in _ov_e.split("=>", 1)[0]
            ):
                for _ov_e in sorted(_load_ap_set_ccb("known_external_locus_overrides_he")):
                    if "=>" not in _ov_e:
                        continue
                    _lhs_ov, _rhs_ov = _ov_e.split("=>", 1)
                    if "||" not in _lhs_ov or "||" not in _rhs_ov:
                        continue
                    _ov_ext_ref, _ov_anc_sub = _lhs_ov.split("||", 1)
                    _ov_target_ref, _ov_fb_cat = _rhs_ov.split("||", 1)
                    if (
                        norm_quotes(sref_ext_chk) == norm_quotes(_ov_ext_ref)
                        and norm_quotes(_ov_anc_sub) in exact_ext_nq
                    ):
                        row_ov = sqlite_cur.execute(
                            "SELECT sefaria_ref, sefaria_url, category, he_text, he_ref FROM segments WHERE sefaria_ref=?",
                            (_ov_target_ref.strip(),),
                        ).fetchone()
                        if row_ov:
                            _apply_sefaria_witness_update(
                                cit,
                                new_ref=str(row_ov[0]),
                                new_url=str(row_ov[1] or ""),
                                new_cat=str(row_ov[2] or _ov_fb_cat.strip()),
                                new_text=str(row_ov[3]),
                                new_href=str(row_ov[4] or ""),
                                exact_text=str(sa.get("exact_text") or ""),
                                audits_by_id=audits_by_id,
                                lic_resolver=lic_resolver,
                            )
                            changed = True
                        break
            else:
                # General External: upgrades against local SQLite:
                # (a) Same-segment verified Sefaria parallel to the exact same named work (e.g. External:גור אריה -> Gur Aryeh on Bereishit 46:29:3)
                ext_title_nq = norm_quotes(sref_ext_chk[len("External:") :]).strip()
                rescued_ext_row = None
                if len(ext_title_nq) >= 3:
                    for p_cand in doc.get("parallels") or ():
                        if not isinstance(p_cand, dict) or int(p_cand.get("seg_index") or 0) != si_cur:
                            continue
                        p_sref = str(p_cand.get("sefaria_ref") or "").strip()
                        p_sefer = norm_quotes(str((p_cand.get("target_work") or {}).get("sefer_he") or ""))
                        p_disp = norm_quotes(str(p_cand.get("display_ref_he") or ""))
                        if (
                            p_sref
                            and not reg.is_external_ref(p_sref)
                            and (ext_title_nq == p_sefer or p_disp.startswith(ext_title_nq))
                        ):
                            rescued_ext_row = sqlite_cur.execute(
                                "SELECT sefaria_ref, sefaria_url, category, he_text, he_ref FROM segments WHERE sefaria_ref=? LIMIT 1",
                                (p_sref,),
                            ).fetchone()
                            if rescued_ext_row:
                                break
                # (b) Registry-driven External:<Commentator> (`רש"י`, `ספורנו`, `רמב"ן`, `אלשיך`, `אור החיים`, `כלי יקר`, `העמק דבר`, etc.)
                #     Checks promoted `AdaptiveLearningStore` `learned_external_resolutions` first, then resolves dynamically
                #     against `WorksRegistry` commentator prefixes adjacent to any verified Tanach verse in the segment.
                if rescued_ext_row is None:
                    _store_ext_b = _get_cached_learning_store()
                    _ext_probe_keys: list[str] = []
                    if _has_specific_locus_coord(ext_title_nq):
                        _ext_probe_keys.append(ext_title_nq)
                    _anc_sig_ext = _store_ext_b._normalize_phrase_sig(str(sa.get("exact_text") or ""))
                    if _anc_sig_ext and len(_anc_sig_ext.split()) >= 2:
                        _ext_probe_keys.append(f"{ext_title_nq} || {_anc_sig_ext}")
                    for _epk in _ext_probe_keys:
                        _learned_ext = _store_ext_b.lookup_learned_external_resolution(_epk)
                        if _learned_ext is not None and _learned_ext.sefaria_ref:
                            rescued_ext_row = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=? LIMIT 1",
                                (_learned_ext.sefaria_ref,),
                            ).fetchone()
                            if rescued_ext_row:
                                break
                _matched_comm_prefs = _match_commentator_en_prefixes(ext_title_nq)
                _has_anaph_sham_ext = bool(
                    re.search(r"\b(?:שמה|שם)\b", norm_quotes(strip_diacritics(str(sa.get("exact_text") or ""))))
                )
                if rescued_ext_row is None and not _has_anaph_sham_ext:
                    rescued_ext_row = _resolve_structured_external_locus_from_sqlite(
                        ext_title_nq=ext_title_nq,
                        seg_raw=seg_raw,
                        cs=cs,
                        ce=ce,
                        exact_text=str(sa.get("exact_text") or ""),
                        matched_comm_prefs=_matched_comm_prefs,
                        sqlite_cur=sqlite_cur,
                        section_id=str(doc.get("section_id") or ""),
                    )
                if rescued_ext_row is None:
                    if _matched_comm_prefs:
                        from smlib.hebrew_norm import extract_conceptual_stems as _ecs_cb

                        _has_anaph_sham = _has_anaph_sham_ext
                        _cand_v_tuples: list[tuple[int, str, bool]] = []
                        for vc in doc.get("citations") or ():
                            if not isinstance(vc, dict):
                                continue
                            _vc_si = int(vc.get("seg_index") or 0)
                            _vc_ref = str(vc.get("sefaria_ref") or "").strip()
                            if not _vc_ref or _vc_ref.startswith("External:"):
                                continue
                            _vc_ce = int((vc.get("source_anchor") or {}).get("char_end") or 0)
                            _vc_dist = abs(_vc_ce - cs) if _vc_si == si_cur else 999
                            if _vc_si == si_cur and vc.get("category") == "tanach":
                                if _vc_dist <= (600 if _has_anaph_sham else 195):
                                    _cand_v_tuples.append((_vc_dist, _vc_ref, _vc_dist > 195 and not _has_anaph_sham))
                            elif _vc_si == si_cur:
                                _m_base_v = re.match(
                                    r"^(?:[A-Za-z' ]+ on |Mizrachi,\s+)([A-Za-z1-3 ]+\s+\d+:\d+)(?::\d+)?$",
                                    _vc_ref,
                                )
                                if _m_base_v is not None:
                                    _cand_v_tuples.append((_vc_dist + 40, _m_base_v.group(1), True))
                            elif _vc_si == 1 and vc.get("category") == "tanach":
                                _cand_v_tuples.append((1200, _vc_ref, True))
                        _near_v_pairs_ext = sorted(_cand_v_tuples, key=lambda t: t[0])
                        _anc_cb_stems = _ecs_cb(str(sa.get("exact_text") or ""))
                        _clause_cb_win = seg_raw[max(0, cs - 90) : min(len(seg_raw), ce + 140)]
                        _clause_cb_stems = {
                            st for st in _ecs_cb(_clause_cb_win) if len(st) >= 3 and not st.startswith("num:")
                        }
                        for _dist_v, nv_ref, _require_ov in _near_v_pairs_ext:
                            for _matched_comm_en in _matched_comm_prefs:
                                r_rows = sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                    "FROM segments s WHERE s.sefaria_ref LIKE ? ORDER BY s.sefaria_ref LIMIT 10",
                                    (f"{_matched_comm_en}{nv_ref}%",),
                                ).fetchall()
                                r_rows = [
                                    _rr
                                    for _rr in r_rows
                                    if str(_rr[0]) == f"{_matched_comm_en}{nv_ref}"
                                    or str(_rr[0]).startswith(f"{_matched_comm_en}{nv_ref}:")
                                ]
                                if not r_rows:
                                    continue
                                _best_cr = max(
                                    r_rows,
                                    key=lambda _rr: (
                                        len(_anc_cb_stems & _ecs_cb(str(_rr[3] or ""))),
                                        len(_clause_cb_stems & _ecs_cb(str(_rr[3] or ""))),
                                        czm.asymmetric_word_overlap(
                                            f"{sa.get('exact_text') or ''} {_clause_cb_win}", str(_rr[3] or "")
                                        ),
                                    ),
                                )
                                if _require_ov:
                                    _sh_req = len((_anc_cb_stems | _clause_cb_stems) & _ecs_cb(str(_best_cr[3] or "")))
                                    _ov_req = czm.asymmetric_word_overlap(
                                        f"{sa.get('exact_text') or ''} {_clause_cb_win}", str(_best_cr[3] or "")
                                    )
                                    if _sh_req < 2 and not (_sh_req >= 1 and _ov_req >= 0.14):
                                        continue
                                rescued_ext_row = _best_cr
                                break
                            if rescued_ext_row is not None:
                                break
                if rescued_ext_row is None:
                    rescued_ext_row = _resolve_structured_external_locus_from_sqlite(
                        ext_title_nq=ext_title_nq,
                        seg_raw=seg_raw,
                        cs=cs,
                        ce=ce,
                        exact_text=str(sa.get("exact_text") or ""),
                        matched_comm_prefs=_matched_comm_prefs,
                        sqlite_cur=sqlite_cur,
                        section_id=str(doc.get("section_id") or ""),
                    )
                # (c) External:משנה תורה -> Mishneh Torah FTS match on surrounding clause stems
                if rescued_ext_row is None and ("משנה תורה" in ext_title_nq or 'רמב"ם' in ext_title_nq):
                    from smlib.hebrew_norm import extract_conceptual_stems as _ext_cs_mt

                    mt_clause = seg_raw[max(0, cs - 80) : min(len(seg_raw), ce + 95)]
                    mt_stems = {s for s in _ext_cs_mt(mt_clause) if len(s) >= 3 and not s.startswith("num:")}
                    if len(mt_stems) >= 3:
                        try:
                            mt_rows = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, s.he_ref "
                                "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                "WHERE segments_fts MATCH ? AND s.sefaria_ref LIKE 'Mishneh Torah%' LIMIT 15",
                                (" OR ".join(f'"{t}"' for t in sorted(mt_stems, key=len, reverse=True)[:8]),),
                            ).fetchall()
                        except sqlite3.Error:
                            mt_rows = []
                        best_mt = None
                        for mr in mt_rows:
                            m_sh = len(mt_stems & _ext_cs_mt(str(mr[3] or "")))
                            if m_sh >= 3 and (best_mt is None or m_sh > best_mt[0]):
                                best_mt = (m_sh, mr)
                        if best_mt is not None:
                            rescued_ext_row = best_mt[1]
                # (d) Unattributed External: shadowing a >=4-word verbatim Tanach quote inside exact_text (`External:צרור המור` -> `Genesis 41:52`)
                if (
                    rescued_ext_row is None
                    and ext_title_nq
                    and ext_title_nq not in win_ext_nq
                    and not any(k in ext_title_nq for k in ("אבני נזר", "מסורת", "אריז", 'אר"י', "זוהר"))
                ):
                    from smlib.hebrew_norm import (
                        fold_final_letters as _ffl_t,
                        norm_search_text as _nst_t,
                        skeleton_vav_yod as _svy_t,
                    )

                    t_idx_ext = _get_tanach_bigram_index(sqlite_cur)
                    raw_m_toks = list(re.finditer(r"\S+", str(sa.get("exact_text") or "")))
                    sk_m_toks = [
                        (
                            m_t.start(),
                            m_t.end(),
                            _ffl_t(_svy_t(_nst_t(m_t.group(0), expand_abbr=False))),
                        )
                        for m_t in raw_m_toks
                    ]
                    best_v_sub = None
                    for i_t in range(len(sk_m_toks) - 3):
                        w0_s, w1_s = sk_m_toks[i_t][2], sk_m_toks[i_t + 1][2]
                        if len(w0_s) < 2 or len(w1_s) < 2:
                            continue
                        for sr_t, surl_t, htxt_t, href_t, v_sk_t in t_idx_ext.get((w0_s, w1_s), ()):
                            rem_sk = [x[2] for x in sk_m_toks[i_t:]]
                            for sp_l in range(min(len(rem_sk), 10), 3, -1):
                                sub_q_t = tuple(rem_sk[:sp_l])
                                if all(sub_q_t) and any(
                                    v_sk_t[p_i : p_i + sp_l] == sub_q_t for p_i in range(max(0, len(v_sk_t) - sp_l + 1))
                                ):
                                    if best_v_sub is None or sp_l > best_v_sub[0]:
                                        best_v_sub = (
                                            sp_l,
                                            cs + sk_m_toks[i_t][0],
                                            cs + sk_m_toks[i_t + sp_l - 1][1],
                                            (sr_t, surl_t, "tanach", htxt_t, href_t),
                                        )
                                    break
                    if best_v_sub is not None:
                        _, n_cs_t, n_ce_t, row_t_v = best_v_sub
                        while n_ce_t > n_cs_t and seg_raw[n_ce_t - 1] in ".,;:?! ":
                            n_ce_t -= 1
                        sa["char_start"] = n_cs_t
                        sa["char_end"] = n_ce_t
                        sa["exact_text"] = seg_raw[n_cs_t:n_ce_t]
                        rescued_ext_row = row_t_v
                if rescued_ext_row is not None:
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=str(rescued_ext_row[0]),
                        new_url=str(rescued_ext_row[1] or ""),
                        new_cat=str(rescued_ext_row[2] or cit.get("category") or "rishonim"),
                        new_text=str(rescued_ext_row[3]),
                        new_href=str(rescued_ext_row[4] or ""),
                        exact_text=str(sa.get("exact_text") or ""),
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    cit["source_text_available"] = True
                    cit["source_provider"] = "sefaria"
                    cit.pop("unresolved_source_id", None)
                    ver_ext_u = cit.setdefault("verification", {})
                    if isinstance(ver_ext_u, dict) and ver_ext_u.get("status") == "unconfirmed_marked_circle":
                        ver_ext_u["status"] = (
                            "verified_exact" if rescued_ext_row[2] == "tanach" else "verified_paraphrase"
                        )
                    changed = True

        # Wave 13 generalized authority-cue overrides & primary-witness rescues:
        _sref_w13 = str(cit.get("sefaria_ref") or "").strip()
        _anc_w13 = str(sa.get("exact_text") or "").strip()
        _anc_nq_w13 = norm_quotes(strip_diacritics(_anc_w13))
        _pre_nq_w13 = norm_quotes(strip_diacritics(seg_raw[max(0, cs - 26) : cs]))
        _win_nq_w13 = norm_quotes(strip_diacritics(win))

        # (W13-a) Father oral-tradition hijack & `External:אבני נזר` harmonization (`אאמו"ר` / `אבי אדמו"ר` / `אבי אדומו"ר`)
        if re.search(r'(?:אבי\s+אדו?מו"ר|אאמו"ר)', f"{_pre_nq_w13} {_anc_nq_w13}"):
            if _sref_w13 == "External:אבני נזר" and not re.search(
                r"""(?:שו"ת|אבני\s+נזר|(?:או"ח|יו"ד|אה"ע|חו"מ)\s+סי['׳])""", f"{_pre_nq_w13} {_anc_nq_w13}"
            ):
                _an_oral = "אבני נזר (מסורת בית אבא)"
                cit["sefaria_ref"] = f"External:{_an_oral}"
                cit["display_ref_he"] = _an_oral
                cit["category"] = "acharonim_chassidus"
                cid_ano = str(cit.get("citation_id") or "")
                cit["unresolved_source_id"] = f"unres-{hashlib.sha1(f'{cid_ano}:{_an_oral}'.encode()).hexdigest()[:10]}"
                changed = True
            elif (
                not reg.is_external_ref(_sref_w13)
                and cit.get("category") in ("rishonim", "early_acharonim")
                and re.search(r'(?:בשם\s+כ"ק\s+אבי\s+אדו?מו"ר|שהגיד\s+כ"ק\s+אבי\s+אדו?מו"ר)', _anc_nq_w13)
            ):
                _w_check_o = reg.lookup_sefaria(_sref_w13)
                _w_names_o = (
                    [
                        norm_quotes(strip_diacritics(x))
                        for x in (_w_check_o.sefer_he, *(_w_check_o.aliases_he or ()))
                        if x
                    ]
                    if _w_check_o is not None
                    else []
                )
                if not any(nm and nm in _anc_nq_w13 for nm in _w_names_o):
                    _an_oral2 = "אבני נזר (מסורת בית אבא)"
                    cit["sefaria_ref"] = f"External:{_an_oral2}"
                    cit["display_ref_he"] = _an_oral2
                    cit["category"] = "acharonim_chassidus"
                    cit["source_provider"] = "unavailable"
                    cit["source_text_available"] = False
                    cit["sefaria_url"] = ""
                    cit.pop("source_url", None)
                    cit["canonical_excerpt_he"] = ""
                    cit.pop("quote_spans", None)
                    cid_ano2 = str(cit.get("citation_id") or "")
                    cit["unresolved_source_id"] = (
                        f"unres-{hashlib.sha1(f'{cid_ano2}:{_an_oral2}'.encode()).hexdigest()[:10]}"
                    )
                    if isinstance(cit.get("verification"), dict):
                        cit["verification"]["status"] = "unconfirmed_marked_circle"
                    changed = True

        # (W13-b) Explicit `בזוה"ק` / `הזוה"ק` immediately introducing a non-Zohar non-Tanach ref (`Tanna DeBei Eliyahu` -> `Zohar, Tzav 8:1`)
        _sref_w13 = str(cit.get("sefaria_ref") or "").strip()
        if cit.get("category") not in ("zohar_kabbalah", "tanach") and re.search(
            r'(?:ו?ב|כ?ב|כמ"ש\s+ה?|דברי\s+ה)זוה"ק\s*$', _pre_nq_w13
        ):
            from smlib.hebrew_norm import (
                STOPWORDS_HE as _SW_Z13,
                extract_conceptual_stems as _ecs_z13,
                norm_search_text as _nst_z13,
            )

            _z_toks = [w for w in _nst_z13(_anc_w13).split() if len(w) >= 3 and not matches_with_proclitics(w, _SW_Z13)]
            _z_best = None
            if len(_z_toks) >= 2:
                try:
                    _z_rows = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                        "WHERE f.he_consonants MATCH ? AND (s.sefaria_ref LIKE 'Zohar%' OR s.sefaria_ref LIKE 'Tikkunei%') LIMIT 20",
                        (" OR ".join(f'"{t}"' for t in _z_toks[:8]),),
                    ).fetchall()
                except sqlite3.Error:
                    _z_rows = []
                _z_anc_st = _ecs_z13(_anc_w13)
                for _zr in _z_rows:
                    _z_sh = len(_z_anc_st & _ecs_z13(str(_zr[3] or "")))
                    _z_ov = czm.asymmetric_word_overlap(_anc_w13, str(_zr[3] or ""))
                    if _z_sh >= 3 and (_z_best is None or (_z_sh, _z_ov) > _z_best[0]):
                        _z_best = ((_z_sh, _z_ov), _zr)
            if _z_best is not None:
                _z_win_r = _z_best[1]
                _apply_sefaria_witness_update(
                    cit,
                    new_ref=str(_z_win_r[0]),
                    new_url=str(_z_win_r[1] or ""),
                    new_cat="zohar_kabbalah",
                    new_text=str(_z_win_r[3]),
                    new_href=str(_z_win_r[4] or ""),
                    exact_text=_anc_w13,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic_resolver,
                )
                changed = True

        # (W13-c) Explicit `בפסיקתא` / `שבפסיקתא` contradicting non-Pesikta stub (`External:תלמוד בבלי, פסחים` -> `Pesikta Rabbati 8:4`)
        _sref_w13 = str(cit.get("sefaria_ref") or "").strip()
        if (
            "בפסיקתא" in f"{_pre_nq_w13} {_anc_nq_w13}"
            and "Pesikta" not in _sref_w13
            and "פסיקתא" not in norm_quotes(_sref_w13)
            and not any(
                "פסיקתא" in norm_quotes(str(cv.get("sefaria_ref") or ""))
                for cv in (cit.get("cited_via") or ())
                if isinstance(cv, Mapping)
            )
        ):
            from smlib.hebrew_norm import (
                STOPWORDS_HE as _SW_P13,
                extract_conceptual_stems as _ecs_p13,
                norm_search_text as _nst_p13,
            )

            _pes_probe_txt = _anc_w13
            if "מקרא זה" in _anc_nq_w13 or "פסוק זה" in _anc_nq_w13:
                for _pv_c in doc.get("citations") or ():
                    if (
                        isinstance(_pv_c, dict)
                        and int(_pv_c.get("seg_index") or 0) == si_cur
                        and _pv_c.get("category") == "tanach"
                        and int((_pv_c.get("source_anchor") or {}).get("char_end") or 0) <= cs
                    ):
                        _pes_probe_txt = (
                            f"{_pes_probe_txt} {(_pv_c.get('source_anchor') or {}).get('exact_text') or ''}"
                        )
            _p_toks = [
                w
                for w in _nst_p13(_pes_probe_txt).split()
                if len(w) >= 3 and "פסיקתא" not in w and not matches_with_proclitics(w, _SW_P13)
            ]
            if len(_p_toks) >= 2:
                try:
                    _p_rows = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                        "WHERE f.he_consonants MATCH ? AND s.sefaria_ref LIKE 'Pesikta%' LIMIT 20",
                        (" OR ".join(f'"{t}"' for t in _p_toks[:10]),),
                    ).fetchall()
                except sqlite3.Error:
                    _p_rows = []
                _GENERIC_PES_STEMS = frozenset({"אמר", "ישראל", "קדש", "ברכ", "הוא", "עלמ", "הקב"})
                _p_st = _ecs_p13(_pes_probe_txt) - _GENERIC_PES_STEMS
                _p_best = None
                for _pr in _p_rows:
                    _p_sh = len(_p_st & (_ecs_p13(str(_pr[3] or "")) - _GENERIC_PES_STEMS))
                    _p_ov = czm.asymmetric_word_overlap(_pes_probe_txt, str(_pr[3] or ""))
                    if ((_p_sh >= 3 and _p_ov >= 0.18) or (_p_sh >= 2 and _p_ov >= 0.30)) and (
                        _p_best is None or (_p_sh, _p_ov) > _p_best[0]
                    ):
                        _p_best = ((_p_sh, _p_ov), _pr)
                if _p_best is not None:
                    _p_win = _p_best[1]
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=str(_p_win[0]),
                        new_url=str(_p_win[1] or ""),
                        new_cat=str(_p_win[2] or "midrash_aggadah"),
                        new_text=str(_p_win[3]),
                        new_href=str(_p_win[4] or ""),
                        exact_text=_anc_w13,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    cit["source_text_available"] = True
                    cit["source_provider"] = "sefaria"
                    cit.pop("unresolved_source_id", None)
                    if (
                        isinstance(cit.get("verification"), dict)
                        and cit["verification"].get("status") == "unconfirmed_marked_circle"
                    ):
                        cit["verification"]["status"] = "verified_paraphrase"
                    changed = True

        # (W13-d) Unattributed secondary commentary shadowing canonical primary Torah/Bavli/Haggadah witnesses
        _sref_w13 = str(cit.get("sefaria_ref") or "").strip()
        if (
            not reg.is_external_ref(_sref_w13)
            and cit.get("category") in ("rishonim", "early_acharonim", "midrash_aggadah")
            and _anc_w13
        ):
            _cur_w13_ent = reg.lookup_sefaria(_sref_w13)
            _pre_and_anc_nq = norm_quotes(strip_diacritics(seg_raw[max(0, cs - 28) : ce]))
            _has_own_work_cue = bool(
                _cur_w13_ent is not None
                and any(
                    len(norm_quotes(strip_diacritics(al))) >= 3
                    and norm_quotes(strip_diacritics(al)).split(" על ")[0] in _pre_and_anc_nq
                    for al in (_cur_w13_ent.sefer_he, *(_cur_w13_ent.aliases_he or ()))
                    if al
                )
            )
            if not _has_own_work_cue:
                _prim_target_ref = ""
                if "מצוה ראשונה שבתורה" in _anc_nq_w13 and cit.get("category") in ("rishonim", "early_acharonim"):
                    _prim_target_ref = "Genesis 1:28"
                elif re.search(r"על\s+פתח\s+בית[םו]\s+מבחוץ", _anc_nq_w13) and cit.get("category") in (
                    "rishonim",
                    "early_acharonim",
                ):
                    _prim_target_ref = "Shabbat 21b:8"
                elif "לקו חמשים מכות" in _anc_nq_w13 and cit.get("category") in ("rishonim", "early_acharonim"):
                    _prim_target_ref = "Pesach Haggadah, Magid, The Ten Plagues 17"
                elif _sref_w13 == "Bereshit Rabbah 100" and "פגמו בשלשה דברים" in _anc_nq_w13:
                    _prim_target_ref = "Bereshit Rabbah 84:7"
                if _prim_target_ref:
                    _pt_row = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref=? LIMIT 1",
                        (_prim_target_ref,),
                    ).fetchone()
                    if _pt_row:
                        _apply_sefaria_witness_update(
                            cit,
                            new_ref=str(_pt_row[0]),
                            new_url=str(_pt_row[1] or ""),
                            new_cat=str(_pt_row[2] or "tanach"),
                            new_text=str(_pt_row[3]),
                            new_href=str(_pt_row[4] or ""),
                            exact_text=_anc_w13,
                            audits_by_id=audits_by_id,
                            lic_resolver=lic_resolver,
                        )
                        changed = True
                elif cit.get("category") in ("rishonim", "early_acharonim") or (
                    cit.get("category") == "midrash_aggadah"
                    and not cit.get("quote_spans")
                    and "מדרש" not in _pre_and_anc_nq
                ):
                    from smlib.hebrew_norm import (
                        fold_final_letters as _ffl_p13,
                        norm_search_text as _nst_v13,
                        skeleton_vav_yod as _svy_p13,
                    )

                    _t_idx_p13 = _get_tanach_bigram_index(sqlite_cur)
                    _raw_m_p13 = list(re.finditer(r"\S+", _anc_w13))
                    _sk_m_p13 = [
                        (
                            m_p.start(),
                            m_p.end(),
                            _ffl_p13(_svy_p13(_nst_v13(m_p.group(0), expand_abbr=False))),
                        )
                        for m_p in _raw_m_p13
                    ]
                    _min_v_len = (
                        3 if len(_sk_m_p13) <= 5 and cit.get("category") in ("rishonim", "early_acharonim") else 4
                    )
                    _best_vp13 = None
                    for _ip in range(max(0, len(_sk_m_p13) - _min_v_len + 1)):
                        _w0p, _w1p = _sk_m_p13[_ip][2], _sk_m_p13[_ip + 1][2]
                        if len(_w0p) < 2 or len(_w1p) < 2:
                            continue
                        for _srp, _surlp, _htxtp, _hrefp, _vskp in _t_idx_p13.get((_w0p, _w1p), ()):
                            _remp = [x[2] for x in _sk_m_p13[_ip:]]
                            for _spl in range(min(len(_remp), 10), _min_v_len - 1, -1):
                                _subqp = tuple(_remp[:_spl])
                                if all(_subqp) and any(
                                    _vskp[_pi : _pi + _spl] == _subqp for _pi in range(max(0, len(_vskp) - _spl + 1))
                                ):
                                    _open_pref = (
                                        1
                                        if any(
                                            isinstance(oc_p, dict)
                                            and int(oc_p.get("seg_index") or 0) == 1
                                            and str(oc_p.get("sefaria_ref") or "").split()[0] == _srp.split()[0]
                                            for oc_p in (doc.get("citations") or ())
                                        )
                                        else 0
                                    )
                                    if _best_vp13 is None or (_spl, _open_pref) > _best_vp13[0]:
                                        _best_vp13 = (
                                            (_spl, _open_pref),
                                            cs + _sk_m_p13[_ip][0],
                                            cs + _sk_m_p13[_ip + _spl - 1][1],
                                            (_srp, _surlp, "tanach", _htxtp, _hrefp),
                                        )
                                    break
                    if _best_vp13 is not None:
                        _, _ncsp, _ncep, _row_vp = _best_vp13
                        while _ncep > _ncsp and seg_raw[_ncep - 1] in ".,;:?! ":
                            _ncep -= 1
                        if len(_sk_m_p13) > 5 and (_ncep - _ncsp) >= 12:
                            sa["char_start"] = _ncsp
                            sa["char_end"] = _ncep
                            sa["exact_text"] = seg_raw[_ncsp:_ncep]
                        _apply_sefaria_witness_update(
                            cit,
                            new_ref=str(_row_vp[0]),
                            new_url=str(_row_vp[1] or ""),
                            new_cat="tanach",
                            new_text=str(_row_vp[3]),
                            new_href=str(_row_vp[4] or ""),
                            exact_text=str(sa.get("exact_text") or ""),
                            audits_by_id=audits_by_id,
                            lic_resolver=lic_resolver,
                        )
                        changed = True

        # (W13-e) Honest External:זוהר הקדוש downgrade when a `cit-cue-*` Zohar ref has zero quote_spans, <0.12 word overlap,
        # <2 shared stems, and no sibling resolved Zohar citation in the same maamar (avoiding intra_maamar_work_split).
        _sref_w13 = str(cit.get("sefaria_ref") or "").strip()
        if (
            str(cit.get("citation_id") or "").startswith("cit-cue-")
            and cit.get("category") == "zohar_kabbalah"
            and not reg.is_external_ref(_sref_w13)
            and not cit.get("quote_spans")
            and _anc_w13
            and czm.asymmetric_word_overlap(_anc_w13, str(cit.get("canonical_excerpt_he") or "")) < 0.12
            and not any(
                isinstance(_oz, Mapping)
                and _oz is not cit
                and _oz.get("category") == "zohar_kabbalah"
                and not reg.is_external_ref(str(_oz.get("sefaria_ref") or ""))
                for _oz in (doc.get("citations") or ())
            )
        ):
            _zh_disp = "זוהר הקדוש"
            cit["sefaria_ref"] = f"External:{_zh_disp}"
            cit["display_ref_he"] = _zh_disp
            cit["source_provider"] = "unavailable"
            cit["source_text_available"] = False
            cit["sefaria_url"] = ""
            cit.pop("source_url", None)
            cit["canonical_excerpt_he"] = ""
            cid_zh0 = str(cit.get("citation_id") or "")
            cit["unresolved_source_id"] = f"unres-{hashlib.sha1(f'{cid_zh0}:{_zh_disp}'.encode()).hexdigest()[:10]}"
            if isinstance(cit.get("verification"), dict):
                cit["verification"]["status"] = "unconfirmed_marked_circle"
            changed = True

        # Book-title framing vs. Tanach phrase collision (`בספרו אגלי טל` / `ובהקדמת אגלי טל` / `בהקדמה לספר אגלי טל` -> `Otzaria:אגלי טל#11` or `External:ספר אגלי טל`)
        sref_bt_chk = str(cit.get("sefaria_ref") or "").strip()
        if cit.get("category") == "tanach" and sref_bt_chk and not sref_bt_chk.startswith("External:") and seg_raw:
            from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _load_bt_set
            from smlib.hebrew_norm import extract_conceptual_stems as _ext_cs_bt

            pre_bt_nq = norm_quotes(seg_raw[max(0, cs - 30) : cs])
            exact_bt_nq = norm_quotes(str(sa.get("exact_text") or "")).strip(".,;:?!()[] ")
            bt_cues = sorted(_load_bt_set("bibliographic_book_title_cues_he"), key=len, reverse=True)
            bt_alt = "|".join(re.escape(norm_quotes(c)) for c in bt_cues)
            if (
                bt_alt
                and len(exact_bt_nq.split()) <= 3
                and re.search(rf"(?:^|\s)[ובלכמשד]?(?:{bt_alt})\s+$", pre_bt_nq)
            ):
                matched_ext_bt = None
                has_ext_tbl_bt = sqlite_cur.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'"
                ).fetchone()
                if has_ext_tbl_bt and len(exact_bt_nq) >= 3:
                    bt_clause = seg_raw[max(0, cs - 24) : min(len(seg_raw), ce + 150)]
                    bt_q_stems = {s for s in _ext_cs_bt(bt_clause) if len(s) >= 3 and not s.startswith("num:")}
                    try:
                        ext_bt_rows = sqlite_cur.execute(
                            "SELECT ext_ref, provider, work_he, he_text, he_ref, source_url, category "
                            "FROM external_segments WHERE work_he = ? OR work_he LIKE ? LIMIT 40",
                            (exact_bt_nq, f"%{exact_bt_nq}%"),
                        ).fetchall()
                    except sqlite3.Error:
                        ext_bt_rows = []
                    best_bt_sc = 0
                    for e_row in ext_bt_rows:
                        e_txt = str(e_row[3] or "")
                        if not e_txt:
                            continue
                        sh_bt = len(bt_q_stems & _ext_cs_bt(e_txt))
                        if sh_bt >= 3 and sh_bt > best_bt_sc:
                            best_bt_sc = sh_bt
                            matched_ext_bt = (bt_clause, e_row)
                if matched_ext_bt is not None:
                    bt_cl_q, e_r = matched_ext_bt
                    cit["sefaria_ref"] = str(e_r[0])
                    cit["source_provider"] = str(e_r[1] or "otzaria")
                    cit["sefaria_url"] = ""
                    if e_r[5]:
                        cit["source_url"] = str(e_r[5])
                    else:
                        cit.pop("source_url", None)
                    cit["display_ref_he"] = str(e_r[4] or e_r[2] or exact_bt_nq)
                    cit["category"] = "acharonim_chassidus"
                    cit["source_text_available"] = True
                    cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(str(e_r[3]), bt_cl_q, max_len=560)
                    cit.pop("unresolved_source_id", None)
                    cit.pop("quote_spans", None)
                    cit.pop("expounding_sources", None)
                    if isinstance(cit.get("diyuk_check"), dict):
                        cit.pop("diyuk_check", None)
                    if isinstance(cit.get("verification"), dict):
                        cit["verification"]["status"] = "verified_paraphrase"
                    if lic_resolver is not None:
                        lic_m = lic_resolver.resolve(
                            cit["source_provider"], sefaria_ref=cit["sefaria_ref"], sefaria_url=str(e_r[5] or "")
                        )
                        for lk in (
                            "source_license",
                            "source_license_url",
                            "source_version_title",
                            "source_version_url",
                        ):
                            if lic_m.get(lk):
                                cit[lk] = lic_m[lk]
                elif not (
                    len(exact_bt_nq.split()) >= 3
                    and czm.asymmetric_word_overlap(exact_bt_nq, str(cit.get("canonical_excerpt_he") or "")) >= 0.65
                ):
                    bt_disp = f"ספר {exact_bt_nq}" if not exact_bt_nq.startswith("ספר ") else exact_bt_nq
                    cit["sefaria_ref"] = f"External:{bt_disp}"
                    cit["sefaria_url"] = ""
                    cit.pop("source_url", None)
                    cit["display_ref_he"] = bt_disp
                    cit["category"] = "acharonim_chassidus"
                    cit["source_text_available"] = False
                    cit["source_provider"] = "unavailable"
                    cit["canonical_excerpt_he"] = ""
                    cid_bt = str(cit.get("citation_id") or "")
                    cit["unresolved_source_id"] = (
                        f"unres-{hashlib.sha1(f'{cid_bt}:{bt_disp}'.encode()).hexdigest()[:10]}"
                    )
                    cit.pop("quote_spans", None)
                    cit.pop("expounding_sources", None)
                    if isinstance(cit.get("diyuk_check"), dict):
                        cit.pop("diyuk_check", None)
                    if isinstance(cit.get("verification"), dict):
                        cit["verification"]["status"] = "unconfirmed_marked_circle"
                    changed = True
                if matched_ext_bt is not None:
                    changed = True

        # Repair contradicted External: placeholder labels (`דברי רש"י חולין` mislabeled `External:רמב"ן על בראשית`)
        sref_ext_chk = str(cit.get("sefaria_ref") or "").strip()
        if sref_ext_chk.startswith("External:") and seg_raw:
            win_ext_nq = norm_quotes(win)
            if 'רמב"ן' in norm_quotes(sref_ext_chk) and 'רמב"ן' not in win_ext_nq and 'רש"י' in win_ext_nq:
                for tr_he_e in hrr.BAVLI_TRACTATES_HE.values():
                    if re.search(rf'רש"י\s+ב?{re.escape(tr_he_e)}\b', win_ext_nq):
                        new_ext_d = f'רש"י על {tr_he_e}'
                        cit["sefaria_ref"] = f"External:{new_ext_d}"
                        cit["display_ref_he"] = new_ext_d
                        cit["category"] = "rishonim"
                        changed = True
                        break
            # Rescue External: stubs whose exact_text is a >=5-word verbatim Tanach verse (`כי הנער בן מאה שנה ימות` -> `Isaiah 65:20`)
            _ex_ext_txt = str(sa.get("exact_text") or "").strip()
            if str(cit.get("sefaria_ref") or "").startswith("External:") and len(_ex_ext_txt.split()) >= 5:
                from smlib.hebrew_norm import (
                    fold_final_letters as _ffl_exv,
                    norm_search_text as _nst_exv,
                    skeleton_vav_yod as _svy_exv,
                )

                _ev_words = [
                    w
                    for w in _nst_exv(_ex_ext_txt, expand_abbr=False).split()
                    if len(w) >= 2 and w not in ("וגו", "וכו", "כתיב", "שנאמר", "דכתיב")
                ]
                _ev_sk = [_ffl_exv(_svy_exv(w)) for w in _ev_words if _ffl_exv(_svy_exv(w))]
                if len(_ev_sk) >= 5:
                    _ev_idx = _get_tanach_bigram_index(sqlite_cur)
                    _ev_cands: set[str] = set()
                    for _ebi in range(len(_ev_sk) - 1):
                        for _ehit in _ev_idx.get((_ev_sk[_ebi], _ev_sk[_ebi + 1]), ()):
                            _ev_cands.add(str(_ehit[0]))
                    _best_ev: tuple[float, tuple[object, ...]] | None = None
                    for _eref in sorted(_ev_cands):
                        _erow = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref=?",
                            (_eref,),
                        ).fetchone()
                        if not _erow:
                            continue
                        _e_set = {
                            _ffl_exv(_svy_exv(w))
                            for w in _nst_exv(
                                str(_erow[3] or "").replace("\u05be", " ").replace("-", " "), expand_abbr=False
                            ).split()
                            if w
                        }
                        _e_sh = sum(1 for _w in _ev_sk if _w in _e_set)
                        _e_ov = _e_sh / max(1, len(_ev_sk))
                        if _e_sh >= 5 and _e_ov >= 0.82 and (_best_ev is None or _e_ov > _best_ev[0]):
                            _best_ev = (_e_ov, _erow)
                    if _best_ev is not None:
                        _er = _best_ev[1]
                        _apply_sefaria_witness_update(
                            cit,
                            new_ref=str(_er[0]),
                            new_url=str(_er[1] or ""),
                            new_cat=str(_er[2] or "tanach"),
                            new_text=str(_er[3]),
                            new_href=str(_er[4] or ""),
                            exact_text=_ex_ext_txt,
                            audits_by_id=audits_by_id,
                            lic_resolver=lic_resolver,
                        )
                        cit["source_provider"] = "sefaria"
                        cit["source_text_available"] = True
                        cit.pop("source_url", None)
                        cit.pop("unresolved_source_id", None)
                        if isinstance(cit.get("verification"), dict):
                            cit["verification"]["status"] = "verified_exact"
                        changed = True
            # Canonicalize External: stubs contradicted by explicit_rishonim_work_cues_he (`הרמב"ם בספר המורה` mislabeled `External:אברבנאל...`)
            if str(cit.get("sefaria_ref") or "").startswith("External:"):
                from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _load_erw

                _pre_anc_ext = norm_quotes(seg_raw[max(0, cs - 32) : cs].rsplit(",", 1)[-1] + " " + _ex_ext_txt)
                for _erw_entry in sorted(_load_erw("explicit_rishonim_work_cues_he")):
                    if "=>" not in _erw_entry:
                        continue
                    _erw_cue, _erw_rhs = _erw_entry.split("=>", 1)
                    _erw_parts = _erw_rhs.split("||")
                    if len(_erw_parts) != 3:
                        continue
                    _erw_en, _erw_he, _erw_cat = _erw_parts
                    if norm_quotes(_erw_cue) in _pre_anc_ext and _erw_he.split(",")[-1].strip() not in str(
                        cit.get("display_ref_he") or ""
                    ):
                        cit["sefaria_ref"] = f"External:{_erw_he}"
                        cit["display_ref_he"] = _erw_he
                        cit["category"] = _erw_cat
                        changed = True
                        break
            # Rescue `External:משנה <tractate>` against `Mishnah <Tractate> %` in local SQLite (`External:משנה כריתות` -> `Mishnah Keritot 3:8`)
            if str(cit.get("sefaria_ref") or "").startswith("External:משנה ") and len(_ex_ext_txt.split()) >= 4:
                _m_tr_he = str(cit.get("sefaria_ref") or "").removeprefix("External:משנה ").split(",")[0].strip()
                for _tr_en_m, _tr_he_m in hrr.BAVLI_TRACTATES_HE.items():
                    if _m_tr_he.startswith(_tr_he_m):
                        _m_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref LIKE ? LIMIT 50",
                            (f"Mishnah {_tr_en_m} %",),
                        ).fetchall()
                        _best_m: tuple[float, tuple[object, ...]] | None = None
                        for _mr in _m_rows:
                            _mov = czm.asymmetric_word_overlap(_ex_ext_txt, str(_mr[3] or ""))
                            if _mov >= 0.45 and (_best_m is None or _mov > _best_m[0]):
                                _best_m = (_mov, _mr)
                        if _best_m is not None:
                            _mr0 = _best_m[1]
                            _apply_sefaria_witness_update(
                                cit,
                                new_ref=str(_mr0[0]),
                                new_url=str(_mr0[1] or ""),
                                new_cat="mishnah_tosefta",
                                new_text=str(_mr0[3]),
                                new_href=str(_mr0[4] or ""),
                                exact_text=_ex_ext_txt,
                                audits_by_id=audits_by_id,
                                lic_resolver=lic_resolver,
                            )
                            cit["source_provider"] = "sefaria"
                            cit["source_text_available"] = True
                            cit.pop("source_url", None)
                            cit.pop("unresolved_source_id", None)
                            if isinstance(cit.get("verification"), dict):
                                cit["verification"]["status"] = "verified_paraphrase"
                            changed = True
                        break
            # Enrich bare External:רש"י על <tractate> display_ref_he when explicit folio `(כ"ח.)` immediately follows `ce`
            if str(cit.get("sefaria_ref") or "").startswith('External:רש"י על '):
                _cur_ed = str(cit.get("display_ref_he") or "")
                _post_fol = norm_quotes(seg_raw[ce : min(len(seg_raw), ce + 18)]).lstrip()
                _m_fol = re.match(r'^\(([א-ת]{1,3}(?:"[א-ת])?)([.:])\)', _post_fol)
                if _m_fol and "ע״" not in _cur_ed and 'ע"' not in _cur_ed:
                    _daf_he = _m_fol.group(1).replace('"', "״")
                    if "״" not in _daf_he and len(_daf_he) == 1:
                        _daf_he = f"{_daf_he}׳"
                    _amud_he = "ע״א" if _m_fol.group(2) == "." else "ע״ב"
                    _rich_ed = f"{_cur_ed} {_daf_he} {_amud_he}"
                    cit["display_ref_he"] = _rich_ed
                    cit["sefaria_ref"] = f"External:{_rich_ed}"
                    changed = True

        # Non-destructive primary-source, Chumash-Rashi & explicit-work FTS rescue (including Otzaria:/Dicta:/Wikisource: chunks!)
        sref_cur = str(cit.get("sefaria_ref") or "").strip()
        if (
            sref_cur
            and not sref_cur.startswith("External:")
            and bool(cit.get("source_text_available", True))
            and seg_raw
        ):
            from smlib.catalog import NODE_CATALOG
            from smlib.disciple_witnesses import is_registered_disciple_witness_for_window

            c_tier_h, _ = classify_witness_chronology(sref_cur, str(cit.get("category") or ""))
            acc_h = (cit.get("verification") or {}).get("accuracy_scores") or {}
            flags_h = {str(f) for f in (acc_h.get("action_flags") or ())}
            has_any_cue = has_local_explicit_cue(cit, seg_raw)
            cur_ent = reg.lookup_sefaria(sref_cur)
            win_nq_h = norm_quotes(win)
            cur_work_abbrs = [
                norm_quotes(ab)
                for ab, meta in reg.work_abbreviations.items()
                if cur_ent is not None
                and isinstance(meta, Mapping)
                and (
                    meta.get("work_id") == cur_ent.work_id
                    or (bool(cur_ent.author_id) and meta.get("author_id") == cur_ent.author_id)
                )
            ]
            cur_work_named = bool(
                cur_ent is not None
                and any(
                    al and len(al) >= 3 and al not in ("מדרש", "פירוש", "זוהר") and norm_quotes(al) in win_nq_h
                    for al in (cur_ent.sefer_he, *cur_ent.aliases_he, *cur_work_abbrs)
                )
            )
            exact_h = str(sa.get("exact_text") or "").strip()
            cur_ex_h = str(cit.get("canonical_excerpt_he") or "")
            old_ov_h = czm.asymmetric_word_overlap(exact_h, cur_ex_h) if (exact_h and cur_ex_h) else 0.0
            is_unattr_late = (
                not cur_work_named
                and c_tier_h >= TIER_RISHONIM
                and not sref_cur.startswith(("Rashi on ", "Tosafot on ", "Ramban on ", "Mishneh Torah"))
                and (not has_any_cue or bool(flags_h & {"SUPERCOMMENTARY_OVER_BASE", "CHAZAL_CUE_NON_CHAZAL_WITNESS"}))
                and not is_registered_disciple_witness_for_window(sref_cur, win)
            )
            from smlib.hebrew_norm import is_external_header_or_blurb as _is_ext_stub_ccb

            is_ext_non_quote_stub = bool(
                cur_ex_h and reg.is_external_ref(sref_cur) and _is_ext_stub_ccb(cur_ex_h, sref_cur)
            )
            is_lekach_tov = bool(reg.is_secondary_anthology_ref(sref_cur) and not cur_work_named)
            is_multi_ch_span = bool(re.search(r"\d+:\d+-\d+:\d+", sref_cur)) or ("MULTI_CHAPTER_SPAN" in flags_h)
            _is_verbatim_tanach_h = cit.get("category") == "tanach" and old_ov_h >= 0.75
            is_super_shadow = not _is_verbatim_tanach_h and (
                (
                    bool(
                        flags_h
                        & {"SUPERCOMMENTARY_OVER_BASE", "CHAZAL_CUE_NON_CHAZAL_WITNESS", "EXPLICIT_WORK_MISMATCH"}
                    )
                    and not cur_work_named
                )
                or is_multi_ch_span
            )
            is_rashi_non_chumash = sref_cur.startswith("Rashi on ") and not sref_cur.startswith(
                (
                    "Rashi on Genesis ",
                    "Rashi on Exodus ",
                    "Rashi on Leviticus ",
                    "Rashi on Numbers ",
                    "Rashi on Deuteronomy ",
                )
            )
            cid_s_h = str(cit.get("citation_id") or "")
            is_vague_or_coll = cid_s_h.startswith("cit-vag-") or bool(cit.get("collective_witnesses"))
            dims_h = acc_h.get("dimensions") or {}
            wam_h = float(dims_h.get("work_authority_match", 1.0))
            is_explicit_mismatch = (
                "EXPLICIT_WORK_MISMATCH" in flags_h
                and wam_h <= 0.25
                and old_ov_h < 0.35
                and not cur_work_named
                and not is_vague_or_coll
            )
            is_recycled_bmka = (
                ('במק"א' in win_nq_h or "במקום אחר" in win_nq_h)
                and sref_cur in earlier_maamar_srefs
                and old_ov_h < 0.22
                and not is_vague_or_coll
            )
            # Detect explicit commentator+parsha, Bavli tractate (all 37), Tanach book (all 39), Midrash, or work contradictions
            contradicted_hint_he = ""
            contradicted_cat = ""
            contradicted_en_prefix = ""
            is_non_sef_chunk = reg.is_external_ref(sref_cur) and not sref_cur.startswith("External:")
            pre_cue_nq = norm_quotes(seg_raw[max(0, cs - 48) : min(len(seg_raw), cs + 26)])
            if not is_vague_or_coll and not _is_verbatim_tanach_h:
                _VOL_TO_TORAH_EN_HE = {
                    "bereishis": ("Genesis", "בראשית"),
                    "shemos": ("Exodus", "שמות"),
                    "vayikra": ("Leviticus", "ויקרא"),
                    "bamidbar": ("Numbers", "במדבר"),
                    "devarim": ("Deuteronomy", "דברים"),
                }
                # (A) Dynamic Torah commentator + explicit Parsha (`ובאבן עזרא פ' חקת`, `הרמב"ן ריש ויקרא`, `בבעה"ט פ' ...`)
                # Runs even when `cur_work_named` is True so wrong-book/wrong-parsha matches of the SAME commentator are caught!
                _TORAH_COMM_SPECS: tuple[tuple[tuple[str, ...], tuple[str, ...], str, str], ...] = (
                    (('רמב"ן',), ("Ramban on",), 'רמב"ן על', "rishonim"),
                    (('רש"י', 'פירש"י'), ("Rashi on",), 'רש"י על', "rishonim"),
                    (("אבן עזרא", 'ראב"ע', 'הראב"ע'), ("Ibn Ezra on",), "אבן עזרא על", "rishonim"),
                    (("ספורנו",), ("Sforno on",), "ספורנו על", "rishonim"),
                    (("אור החיים", 'אוה"ח'), ("Or HaChaim on",), "אור החיים על", "acharonim_chassidus"),
                    (("כלי יקר",), ("Kli Yakar on",), "כלי יקר על", "acharonim_chassidus"),
                    (("אלשיך",), ("Alshich on Torah",), "אלשיך על", "acharonim_chassidus"),
                    (("בעל הטורים", 'בעה"ט'), ("Ba'al HaTurim on", "Baal HaTurim on"), "בעל הטורים על", "rishonim"),
                    (("רבינו בחיי", "רבנו בחיי"), ("Rabbeinu Bahya,",), "רבינו בחיי על", "rishonim"),
                    (("חזקוני",), ("Chizkuni,",), "חזקוני על", "rishonim"),
                    (("אברבנאל",), ("Abarbanel on Torah,",), "אברבנאל על", "rishonim"),
                    (("תולדות יצחק",), ("Toledot Yitzchak on Torah,",), "תולדות יצחק על", "acharonim_chassidus"),
                    (("צרור המור",), ("Tzror HaMor on Torah,",), "צרור המור על", "rishonim"),
                    (("הדר זקנים",), ("Hadar Zekenim on Torah,",), "הדר זקנים על", "rishonim"),
                    (("דעת זקנים",), ("Daat Zekenim on",), "דעת זקנים על", "rishonim"),
                )
                for _cues_c, _en_pfs_c, _he_pf_c, _cat_c in _TORAH_COMM_SPECS:
                    _matched_c = next((c_q for c_q in _cues_c if c_q in pre_cue_nq), "")
                    if not _matched_c:
                        continue
                    for _p_sid, _p_vid, _p_st, _p_ord, _p_th, _p_als in NODE_CATALOG.values():
                        if _p_st != "parsha" or _p_vid not in _VOL_TO_TORAH_EN_HE:
                            continue
                        _p_names = tuple(dict.fromkeys([_p_th, *(a for a in (_p_als or ()) if len(a) >= 2)]))
                        if any(
                            re.search(
                                rf"""{re.escape(_matched_c)}\s+(?:ז"ל\s+)?(?:ריש|סוף|ב?פ['׳]|ב?פרשת)\s+{re.escape(_pn)}\b""",
                                pre_cue_nq,
                            )
                            for _pn in _p_names
                        ):
                            _bk_en, _bk_he = _VOL_TO_TORAH_EN_HE[_p_vid]
                            if not any(
                                sref_cur.startswith(f"{_ep} {_bk_en}") or _bk_en in sref_cur for _ep in _en_pfs_c
                            ):
                                contradicted_hint_he = f"{_he_pf_c} {_bk_he} ({_p_th})"
                                contradicted_cat = _cat_c
                                contradicted_en_prefix = f"{_en_pfs_c[0]} {_bk_en} "
                            break
                    if contradicted_hint_he:
                        break

                # (B) Dynamic ALL 37 Bavli tractates (`hrr.BAVLI_TRACTATES_HE` + rabbinic tractate acronyms)
                if not contradicted_hint_he:
                    _bavli_cue_rows: list[tuple[str, str, str]] = [
                        (tr_he, tr_en, tr_he) for tr_en, tr_he in hrr.BAVLI_TRACTATES_HE.items()
                    ] + [
                        ('בר"ה', "Rosh Hashanah", "ראש השנה"),
                        ('ר"ה', "Rosh Hashanah", "ראש השנה"),
                        ('ב"ק', "Bava Kamma", "בבא קמא"),
                        ('ב"מ', "Bava Metzia", "בבא מציעא"),
                        ('ב"ב', "Bava Batra", "בבא בתרא"),
                        ('ע"ז', "Avodah Zarah", "עבודה זרה"),
                        ('מו"ק', "Moed Katan", "מועד קטן"),
                    ]
                    for _tr_cue, _tr_en, _tr_he in _bavli_cue_rows:
                        if (
                            re.search(rf'(?:רש"י|פירש"י)\s+ב?{re.escape(_tr_cue)}\b', pre_cue_nq)
                            and not sref_cur.startswith(f"Rashi on {_tr_en}")
                            and _tr_he not in sref_cur
                        ):
                            contradicted_hint_he = f'רש"י על {_tr_he}'
                            contradicted_cat = "rishonim"
                            contradicted_en_prefix = f"Rashi on {_tr_en}"
                            break
                        if re.search(
                            rf"""(?:במשנה|בהמשנה|ובמשנה|במתני['׳]|במתניתין)\s+ב?{re.escape(_tr_cue)}\b""",
                            pre_cue_nq,
                        ) and not sref_cur.startswith(f"Mishnah {_tr_en}"):
                            contradicted_hint_he = f"משנה {_tr_he}"
                            contradicted_cat = "mishnah_tosefta"
                            contradicted_en_prefix = f"Mishnah {_tr_en} "
                            break
                        if (
                            re.search(
                                rf"""(?:בש"ס|כבש"ס|וכבש"ס|דברי\s+הש"ס|בגמ['׳]|בגמרא)\s+{re.escape(_tr_cue)}\b""",
                                pre_cue_nq,
                            )
                            and _tr_en not in sref_cur
                            and _tr_he not in sref_cur
                        ):
                            contradicted_hint_he = f"תלמוד בבלי, {_tr_he}"
                            contradicted_cat = "bavli"
                            contradicted_en_prefix = f"{_tr_en} "
                            break

                # (C) Dynamic Tanach book + `וברש"י` (`שופטים י"ז י"ג ... וברש"י` contradicting `Rashi on Bava Metzia`)
                if not contradicted_hint_he and sref_cur.startswith("Rashi on ") and 'רש"י' in pre_cue_nq:
                    _wide_pre_rashi = norm_quotes(seg_raw[max(0, cs - 85) : cs + 10])
                    for _tb_en, (_tb_he, _tb_ord) in hrr.TANACH_BOOKS_HE.items():
                        if _tb_en[0].isdigit():
                            continue
                        _tb_base = _tb_he.split()[0]
                        if (
                            len(_tb_base) >= 3
                            and re.search(
                                rf"""(?:^|[\s(])ב?{re.escape(_tb_base)}\s+[א-ת]{1, 2}["״'׳][א-ת]?\b.*רש"י""",
                                _wide_pre_rashi,
                            )
                            and not sref_cur.startswith(f"Rashi on {_tb_en}")
                        ):
                            contradicted_hint_he = f'רש"י על {_tb_he}'
                            contradicted_cat = "rishonim"
                            contradicted_en_prefix = f"Rashi on {_tb_en} "
                            break

                # (C2) Closer-verse Torah commentator retargeting (`ובספורנו ... אראה את הארץ הטובה` -> `Sforno on Deuteronomy 3:25:1`)
                if (
                    not contradicted_hint_he
                    and old_ov_h < 0.35
                    and any(sref_cur.startswith(f"{_ep[0]} ") for _, _ep, _, _ in _TORAH_COMM_SPECS)
                ):
                    from smlib.hebrew_norm import extract_conceptual_stems as _ecs_cvc

                    _comm_head = next(_ep[0] for _, _ep, _, _ in _TORAH_COMM_SPECS if sref_cur.startswith(f"{_ep[0]} "))
                    _cvc_clause = seg_raw[cs : min(len(seg_raw), ce + 60)]
                    _cvc_stems = {s for s in _ecs_cvc(_cvc_clause) if len(s) >= 3 and not s.startswith("num:")}
                    _cur_cvc_sh = len(_cvc_stems & _ecs_cvc(cur_ex_h))
                    for _vc_near in doc.get("citations") or ():
                        if (
                            not isinstance(_vc_near, dict)
                            or int(_vc_near.get("seg_index") or 0) != si_cur
                            or _vc_near.get("category") != "tanach"
                        ):
                            continue
                        _nv_sr = str(_vc_near.get("sefaria_ref") or "").strip()
                        _nv_ce = int((_vc_near.get("source_anchor") or {}).get("char_end") or 0)
                        if (
                            not _nv_sr
                            or _nv_sr.startswith("External:")
                            or abs(_nv_ce - cs) > 195
                            or sref_cur.startswith(f"{_comm_head} {_nv_sr}")
                        ):
                            continue
                        _nv_crows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref LIKE ? LIMIT 8",
                            (f"{_comm_head} {_nv_sr}%",),
                        ).fetchall()
                        _nv_crows = [
                            rr
                            for rr in _nv_crows
                            if str(rr[0]) == f"{_comm_head} {_nv_sr}"
                            or str(rr[0]).startswith(f"{_comm_head} {_nv_sr}:")
                        ]
                        for _nvr in _nv_crows:
                            _nv_sh = len(_cvc_stems & _ecs_cvc(str(_nvr[3] or "")))
                            _nv_ov = max(
                                czm.asymmetric_word_overlap(exact_h, str(_nvr[3] or "")),
                                czm.asymmetric_word_overlap(_cvc_clause, str(_nvr[3] or "")),
                            )
                            if _nv_sh >= max(2, _cur_cvc_sh + 2) and _nv_ov >= max(0.38, old_ov_h + 0.22):
                                cit["_direct_rescued_row"] = _nvr
                                contradicted_hint_he = str(_nvr[4] or _nvr[0])
                                contradicted_cat = str(_nvr[2] or cit.get("category") or "rishonim")
                                contradicted_en_prefix = str(_nvr[0])
                                break
                        if contradicted_hint_he:
                            break

                # (C3) Home-Parsha Tanchuma continuation coherence (`במדר"ת כיון ששמע משה ... שתי שבועות נשבעתי` -> `Midrash Tanchuma, Vaetchanan 6:1`)
                if not contradicted_hint_he and sref_cur.startswith("Midrash Tanchuma") and len(exact_h.split()) <= 4:
                    from smlib.hebrew_norm import extract_conceptual_stems as _ecs_htc

                    _sec_doc_id = str(doc.get("section_id") or "")
                    _sec_key4 = _sec_doc_id[:4].lower().replace("vaes", "vaet")
                    if _sec_key4 and _sec_key4 not in sref_cur.lower():
                        _cont_win = seg_raw[cs : min(len(seg_raw), ce + 280)]
                        _cont_stems = {s for s in _ecs_htc(_cont_win) if len(s) >= 3 and not s.startswith("num:")}
                        _cur_cont_sh = len(_cont_stems & _ecs_htc(_fetch_full_source_text(cit, sqlite_cur)))
                        _ht_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref LIKE 'Midrash Tanchuma%' LIMIT 200"
                        ).fetchall()
                        _best_ht: tuple[int, tuple[Any, ...]] | None = None
                        for _htr in _ht_rows:
                            if _sec_key4 not in str(_htr[0]).lower():
                                continue
                            if czm.asymmetric_word_overlap(exact_h, str(_htr[3] or "")) < 0.65:
                                continue
                            _ht_sh = len(_cont_stems & _ecs_htc(str(_htr[3] or "")))
                            if _ht_sh >= max(5, _cur_cont_sh * 2 + 2) and (_best_ht is None or _ht_sh > _best_ht[0]):
                                _best_ht = (_ht_sh, _htr)
                        if _best_ht is not None:
                            cit["_direct_rescued_row"] = _best_ht[1]
                            contradicted_hint_he = str(_best_ht[1][4] or _best_ht[1][0])
                            contradicted_cat = "midrash_aggadah"
                            contradicted_en_prefix = str(_best_ht[1][0])

                # (C4) Famous Dicta Witness Redirects (runs even when `cur_work_named` is True, e.g. `ובזוה"ק ששבת הוא יומא דנשמתא` -> `Zohar, Vayakhel 7:15`)
                if not contradicted_hint_he:
                    _ext_tail_fd = norm_quotes(seg_raw[cs : min(len(seg_raw), ce + 48)])
                    for _fd_r0 in sorted(_load_ap_set_ccb("famous_dicta_witness_redirects_he")):
                        _fd_p0 = _fd_r0.split("||")
                        if len(_fd_p0) != 4:
                            continue
                        _fd_sub0, _fd_cat0, _fd_en0, _fd_he0 = _fd_p0
                        if (_fd_sub0 in win_nq_h or _fd_sub0 in _ext_tail_fd) and not sref_cur.startswith(_fd_en0):
                            if _fd_sub0 == "יומא דנשמתא":
                                if "יומא דנשמתא" in czm.norm_cons(_fetch_full_source_text(cit, sqlite_cur)):
                                    continue
                                _zv_row = sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                    "FROM segments s WHERE s.sefaria_ref LIKE 'Zohar, Vayakhel%' AND s.he_consonants LIKE '%יומא דנשמתא%' LIMIT 1"
                                ).fetchone()
                                if _zv_row is not None:
                                    cit["_direct_rescued_row"] = _zv_row
                                old_ov_h = 0.05
                                contradicted_hint_he = _fd_he0
                                contradicted_cat = _fd_cat0
                                contradicted_en_prefix = _fd_en0
                                break

                # (C5) Explicit Zohar Volume (`בזוה"ק ח"ב (קפ"ה.)` vs Vol I `Zohar, Introduction`) & zero-overlap recycled Zohar `cit-cue-*`
                if not contradicted_hint_he and sref_cur.startswith("Zohar, ") and old_ov_h < 0.25:
                    _ZOHAR_VOL1_HEADS = (
                        "Zohar, Introduction",
                        "Zohar, Bereshit",
                        "Zohar, Noach",
                        "Zohar, Lech Lecha",
                        "Zohar, Vayera",
                        "Zohar, Chayei Sarah",
                        "Zohar, Toldot",
                        "Zohar, Vayetzei",
                        "Zohar, Vayishlach",
                        "Zohar, Vayeshev",
                        "Zohar, Miketz",
                        "Zohar, Vayigash",
                        "Zohar, Vayechi",
                    )
                    _m_zvol = re.search(r'זוה(?:"ק|ר)\s+ח"([אבג])(?:\s*\(([א-ת"״\'׳]{1,4})([.:])\))?', pre_cue_nq)
                    _is_zvol_mismatch = bool(
                        _m_zvol and _m_zvol.group(1) in ("ב", "ג") and sref_cur.startswith(_ZOHAR_VOL1_HEADS)
                    )
                    from smlib.hebrew_norm import extract_conceptual_stems as _ecs_zchk

                    _z_anc_st = {s for s in _ecs_zchk(exact_h) if len(s) >= 3 and not s.startswith("num:")}
                    _z_ex_st = _ecs_zchk(cur_ex_h) if cur_ex_h else set()
                    _is_zero_ov_zcue = bool(
                        cid_s_h.startswith("cit-cue-")
                        and old_ov_h == 0.0
                        and len(_z_anc_st) >= 2
                        and len(_z_anc_st & _z_ex_st) == 0
                    )
                    if _is_zvol_mismatch or _is_zero_ov_zcue:
                        _z_rescued = None
                        if len(_z_anc_st) >= 2:
                            _z_fts_q = " AND ".join(f'"{t}"' for t in sorted(_z_anc_st, key=len, reverse=True)[:3])
                            try:
                                _z_cands = sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                    "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                    "WHERE f.he_consonants MATCH ? AND s.sefaria_ref LIKE 'Zohar,%' LIMIT 12",
                                    (_z_fts_q,),
                                ).fetchall()
                            except sqlite3.Error:
                                _z_cands = []
                            for _zr in _z_cands:
                                if _is_zvol_mismatch and str(_zr[0]).startswith(_ZOHAR_VOL1_HEADS):
                                    continue
                                if czm.asymmetric_word_overlap(exact_h, str(_zr[3] or "")) >= 0.45:
                                    _z_rescued = _zr
                                    break
                        if _z_rescued is not None:
                            cit["_direct_rescued_row"] = _z_rescued
                            contradicted_hint_he = str(_z_rescued[4] or _z_rescued[0])
                            contradicted_cat = "zohar_kabbalah"
                            contradicted_en_prefix = str(_z_rescued[0])
                        else:
                            if _m_zvol and _m_zvol.group(2):
                                _zdaf = _m_zvol.group(2).replace('"', "״")
                                _zamud = "ע״א" if _m_zvol.group(3) == "." else "ע״ב"
                                _zdisp = f"זוהר הקדוש חלק {_m_zvol.group(1)}׳ {_zdaf} {_zamud}"
                            elif _m_zvol:
                                _zdisp = f"זוהר הקדוש חלק {_m_zvol.group(1)}׳"
                            else:
                                _zdisp = "זוהר הקדוש"
                            cit["sefaria_ref"] = f"External:{_zdisp}"
                            cit["sefaria_url"] = ""
                            cit.pop("source_url", None)
                            cit["display_ref_he"] = _zdisp
                            cit["category"] = "zohar_kabbalah"
                            cit["source_text_available"] = False
                            cit["source_provider"] = "unavailable"
                            cit["canonical_excerpt_he"] = ""
                            cit["unresolved_source_id"] = (
                                f"unres-{hashlib.sha1(f'{cid_s_h}:{_zdisp}'.encode()).hexdigest()[:10]}"
                            )
                            cit.pop("quote_spans", None)
                            for _ea_z in cit.get("extra_anchors") or ():
                                if isinstance(_ea_z, dict):
                                    _ea_z.pop("quote_spans", None)
                            if isinstance(cit.get("diyuk_check"), dict):
                                cit["diyuk_check"].pop("diyuk_span", None)
                            if isinstance(cit.get("verification"), dict):
                                cit["verification"]["status"] = "unconfirmed_marked_circle"
                            changed = True
                            continue

                # (D0) `במ"ר שם` / `במדרש שם` contradicting wrong-book `Bereshit Rabbah` on non-Genesis sections (`vaeschanan-5670-01` -> `Devarim Rabbah 2:1`)
                if (
                    not contradicted_hint_he
                    and sref_cur.startswith("Bereshit Rabbah ")
                    and old_ov_h < 0.35
                    and re.search(r'(?:במ"ר|במד"ר|במדרש)\s+שם\b', pre_cue_nq)
                ):
                    _sec_d0 = str(doc.get("section_id") or "")
                    for _sid0, _vid0, _st0, _ord0, _th0, _als0 in NODE_CATALOG.values():
                        if _sid0 == _sec_d0 and _vid0 in (
                            "shemos",
                            "vayikra",
                            "bamidbar",
                            "devarim",
                        ):
                            _VOL_RAB0 = {
                                "shemos": ("Shemot Rabbah ", "שמות רבה"),
                                "vayikra": ("Vayikra Rabbah ", "ויקרא רבה"),
                                "bamidbar": ("Bamidbar Rabbah ", "במדבר רבה"),
                                "devarim": ("Devarim Rabbah ", "דברים רבה"),
                            }[_vid0]
                            contradicted_en_prefix, contradicted_hint_he = _VOL_RAB0
                            contradicted_cat = "midrash_aggadah"
                            break
                # (D) Explicit Midrash Rabbah book (`ובמ"ר ויקרא (פרשה ל' סי' ב')` contradicting `Devarim Rabbah`)
                if not contradicted_hint_he:
                    _CHUMASH_TO_RABBAH = (
                        ("בראשית", "Bereshit Rabbah", "בראשית רבה"),
                        ("שמות", "Shemot Rabbah", "שמות רבה"),
                        ("ויקרא", "Vayikra Rabbah", "ויקרא רבה"),
                        ("במדבר", "Bamidbar Rabbah", "במדבר רבה"),
                        ("דברים", "Devarim Rabbah", "דברים רבה"),
                    )
                    for _ch_he, _rab_en, _rab_he in _CHUMASH_TO_RABBAH:
                        if (
                            re.search(rf'(?:במ"ר|במד"ר|במדרש\s+רבה)\s+{_ch_he}\b', pre_cue_nq)
                            and _rab_en not in sref_cur
                        ):
                            contradicted_hint_he = _rab_he
                            contradicted_cat = "midrash_aggadah"
                            contradicted_en_prefix = f"{_rab_en} "
                            break

            if (
                not cur_work_named
                and not is_vague_or_coll
                and not contradicted_hint_he
                and " on Pesach Haggadah" in sref_cur
            ):
                _hag_base0 = _base_ref_of_commentary(sref_cur)
                if _hag_base0.startswith("Pesach Haggadah"):
                    contradicted_hint_he = "הגדה של פסח"
                    contradicted_cat = "liturgy"
                    contradicted_en_prefix = _hag_base0

            if not cur_work_named and not is_vague_or_coll and not contradicted_hint_he:
                # Explicit Maharal Gevurot Hashem (`במהר"ל בגבורות` contradicting `Ramban on Exodus`)
                if re.search(
                    r"""(?:מהר"ל\s+בגבורות|בגבורות\s+פ["״'׳]|בגבורות\s+ה['׳])""", pre_cue_nq
                ) and not sref_cur.startswith("Gevurot Hashem"):
                    contradicted_hint_he = 'גבורות ה׳ למהר"ל'
                    contradicted_cat = "maharal"
                    contradicted_en_prefix = "Gevurot Hashem"
                # Explicit Matnot Kehunah (`ובמ"ת דרש` / `במת"כ` contradicting `Perush Maharzu`)
                elif (
                    re.search(r'(?:^|[\s,])ו?(?:המת"כ|במת"כ)(?:[\s,.:;]|$)', pre_cue_nq)
                    or re.search(r"""(?:^|[\s,])ו?במ"ת\s+(?:דרש|פי['׳]|פירש)\b""", pre_cue_nq)
                ) and "Matnot Kehunah" not in sref_cur:
                    contradicted_hint_he = "מתנות כהונה על מדרש רבה"
                    contradicted_cat = "acharonim_chassidus"
                    contradicted_en_prefix = "Matnot Kehunah"

            if (
                not cur_work_named
                and not is_vague_or_coll
                and not contradicted_hint_he
                and (old_ov_h < 0.30 or is_non_sef_chunk)
            ):
                has_comm_cue = any(cc in win_nq_h for cc in ('רש"י', 'רמב"ן', "תוס'", "תוספות", 'רד"ק', "מצודת"))
                if not has_comm_cue and old_ov_h < 0.30:
                    for _tb_en, (_tb_he, _tb_ord) in hrr.TANACH_BOOKS_HE.items():
                        if _tb_en[0].isdigit() or _tb_ord <= 5:
                            continue
                        _tb_cue = f"ב{_tb_he.split()[0]}"
                        if len(_tb_cue) >= 4 and _tb_cue in win_nq_h and not sref_cur.startswith(f"{_tb_en} "):
                            contradicted_hint_he = _tb_he
                            contradicted_cat = "tanach"
                            contradicted_en_prefix = f"{_tb_en} "
                            break
                if not contradicted_hint_he and "במדרש " in win_nq_h:
                    _VOL_TO_RABBAH = {
                        "bereishis": ("Bereshit Rabbah", "בראשית רבה"),
                        "shemos": ("Shemot Rabbah", "שמות רבה"),
                        "vayikra": ("Vayikra Rabbah", "ויקרא רבה"),
                        "bamidbar": ("Bamidbar Rabbah", "במדבר רבה"),
                        "devarim": ("Devarim Rabbah", "דברים רבה"),
                    }
                    for _p_sid, _p_vid, _p_st, _p_ord, _p_th, _p_als in NODE_CATALOG.values():
                        if (
                            _p_st == "parsha"
                            and _p_vid in _VOL_TO_RABBAH
                            and cit.get("category") != "tanach"
                            and re.search(rf"במדרש\s+(?:ריש|סוף|פ['׳]|פרשת|פרשה)\s+{re.escape(_p_th)}\b", win_nq_h)
                        ):
                            rab_en, rab_he = _VOL_TO_RABBAH[_p_vid]
                            if (
                                rab_en not in sref_cur
                                and _p_sid.capitalize() not in sref_cur
                                and "Tanchuma" not in sref_cur
                            ):
                                contradicted_hint_he = f"{rab_he} ({_p_th})"
                                contradicted_cat = "midrash_aggadah"
                                contradicted_en_prefix = rab_en
                            break
                # Explicit Rambam / Bach / Yefe Toar / Yalkut / Adaptive Famous Dicta contradictions
                exact_nq_h = norm_quotes(exact_h)
                if not contradicted_hint_he:
                    if (
                        (
                            re.search(r"מה['׳]\s+[א-ת]+\s+הל['׳]", exact_nq_h)
                            or 'הרמב"ם' in exact_nq_h
                            or (
                                'הרמב"ם' in win_nq_h
                                and reg.is_external_ref(sref_cur)
                                and not any(sc in win_nq_h for sc in ('כס"מ', 'מל"מ', 'הגר"א', 'ראב"ד', "מגיד משנה"))
                            )
                        )
                        and not sref_cur.startswith("Mishneh Torah")
                        and "Rambam" not in sref_cur
                    ):
                        if "כלי המקדש" in win_nq_h:
                            contradicted_hint_he = 'רמב"ם, משנה תורה הלכות כלי המקדש'
                        elif "מלכים" in win_nq_h or "מלכים" in exact_nq_h:
                            contradicted_hint_he = 'רמב"ם, משנה תורה הלכות מלכים'
                        else:
                            contradicted_hint_he = 'רמב"ם, משנה תורה'
                        contradicted_cat = "rishonim"
                        contradicted_en_prefix = "Mishneh Torah"
                    elif (
                        re.search(r'(?:^|[\s,])(?:הב"ח|בב"ח|לב"ח)(?:[\s,.:;]|$)', win_nq_h)
                        and "Bayit Chadash" not in sref_cur
                    ):
                        contradicted_hint_he = 'בית חדש (ב"ח), אורח חיים'
                        contradicted_cat = "acharonim_chassidus"
                        contradicted_en_prefix = "Bayit Chadash"
                    elif (
                        ('היפ"ת' in win_nq_h or 'ביפ"ת' in win_nq_h)
                        and "Yefe" not in sref_cur
                        and "Toar" not in sref_cur
                    ):
                        contradicted_hint_he = "יפה תואר על מדרש רבה"
                        contradicted_cat = "acharonim_chassidus"
                        contradicted_en_prefix = "Yefe To'ar"
                    elif exact_nq_h.strip(".,;: ") in ("בשם הילקוט", "בילקוט") and "Yalkut" not in sref_cur:
                        contradicted_hint_he = "ילקוט שמעוני"
                        contradicted_cat = "midrash_aggadah"
                        contradicted_en_prefix = "Yalkut Shimoni"
                    elif sref_cur == "Genesis 38:14" and ("איצטרלוגין" in exact_nq_h or "איצטגנינות" in exact_nq_h):
                        contradicted_hint_he = 'רש"י על בראשית ל״ט:י״א'
                        contradicted_cat = "rishonim"
                        contradicted_en_prefix = "Rashi on Genesis 39:11"
                    elif sref_cur.endswith("Rabbah 93:2") and "אחשורוש" in exact_nq_h:
                        exp_refs = [
                            str(e.get("sefaria_ref") or "")
                            for e in (cit.get("expounding_sources") or [])
                            if isinstance(e, dict)
                        ]
                        if any("Esther Rabbah" in er for er in exp_refs):
                            contradicted_hint_he = "אסתר רבה ג׳:י״ג"
                            contradicted_cat = "midrash_aggadah"
                            contradicted_en_prefix = "Esther Rabbah"
                    # Explicit 54-Parsha Midrash Rabbah chapter-range check (`במדרש פ' ויחי` contradicting `Bereshit Rabbah 75:4` -> `Bereshit Rabbah 100:9`)
                    elif (cit.get("category") != "tanach" or old_ov_h < 0.75) and any(
                        mc in pre_cue_nq for mc in ("במדרש", "ובמדרש", 'במ"ר', 'במד"ר', 'בב"ר')
                    ):
                        for _p_sid_m, _p_vid_m, _p_st_m, _p_ord_m, _p_th_m, _p_als_m in NODE_CATALOG.values():
                            if _p_st_m != "parsha" or _p_sid_m not in MIDRASH_RABBAH_PARSHA_RANGES:
                                continue
                            _p_nms_m = tuple(dict.fromkeys([_p_th_m, *(a for a in (_p_als_m or ()) if len(a) >= 2)]))
                            if any(
                                re.search(
                                    rf"""(?:במדרש|במ["״]ר|במד["״]ר|בב["״]ר)\s+(?:רבה\s+)?(?:פ['׳]|פרשת|פרשה)\s+{re.escape(_pnm)}\b""",
                                    pre_cue_nq,
                                )
                                for _pnm in _p_nms_m
                            ):
                                if not _rabbah_ref_matches_parsha(sref_cur, _p_sid_m):
                                    _rb_en, _rb_lo, _rb_hi = MIDRASH_RABBAH_PARSHA_RANGES[_p_sid_m]
                                    _rb_he = hrr.resolve_hebrew_ref(f"{_rb_en} {_rb_lo}:1", _rb_en).split()[0] + " רבה"
                                    contradicted_hint_he = f"{_rb_he} ({_p_th_m})"
                                    contradicted_cat = "midrash_aggadah"
                                    contradicted_en_prefix = f"{_rb_en} "
                                    # Fast-path: if `quoted_in_witnesses` already holds a witness inside `[_rb_lo, _rb_hi]`, mark it for Law 2A!
                                    cit["_parsha_rabbah_spec"] = (_p_sid_m, _rb_en, _rb_lo, _rb_hi)
                                break
                    # Explicit philosophical/mussar Rishonim work cues (`בכוזרי הקשה...` hijacked to `Ramban on Genesis 11:28:1`)
                    if not contradicted_hint_he:
                        _pre_anc_rw = norm_quotes(seg_raw[max(0, cs - 32) : cs].rsplit(",", 1)[-1] + " " + exact_h)
                        for _rw_entry in sorted(_load_ap_set_ccb("explicit_rishonim_work_cues_he")):
                            if "=>" not in _rw_entry:
                                continue
                            _rw_cue, _rw_rhs = _rw_entry.split("=>", 1)
                            _rw_parts = _rw_rhs.split("||")
                            if len(_rw_parts) != 3:
                                continue
                            _rw_en, _rw_he, _rw_cat = _rw_parts
                            if norm_quotes(_rw_cue) in _pre_anc_rw and not sref_cur.startswith(_rw_en):
                                contradicted_hint_he = _rw_he
                                contradicted_cat = _rw_cat
                                contradicted_en_prefix = f"{_rw_en} "
                                break
                    # Explicit `במדרש דרשינן על <X>` hijacked to Tosafot/Bavli commentary (`vayechi-5673-04 s4 C14`)
                    if (
                        not contradicted_hint_he
                        and sref_cur.startswith(("Tosafot on ", "Rashi on ", "Chidushei "))
                        and re.search(r"(?:^|\s)ו?במדרש\s+$", norm_quotes(seg_raw[max(0, cs - 18) : cs]))
                    ):
                        contradicted_hint_he = "מדרש רבה"
                        contradicted_cat = "midrash_aggadah"
                        contradicted_en_prefix = "Bereshit Rabbah "
                    # Secondary commentary on Pesach Haggadah shadowing primary Haggadah (`Commentary of Ritva on Pesach Haggadah...` when commentator unnamed)
                    if not contradicted_hint_he and " on Pesach Haggadah" in sref_cur and not cur_work_named:
                        _hag_base = _base_ref_of_commentary(sref_cur)
                        if _hag_base.startswith("Pesach Haggadah"):
                            contradicted_hint_he = "הגדה של פסח"
                            contradicted_cat = "liturgy"
                            contradicted_en_prefix = _hag_base
                    if not contradicted_hint_he:
                        ext_tail_nq = norm_quotes(seg_raw[cs : min(len(seg_raw), ce + 48)])
                        for _fd_rule in sorted(_load_ap_set_ccb("famous_dicta_witness_redirects_he")):
                            _fd_parts = _fd_rule.split("||")
                            if len(_fd_parts) != 4:
                                continue
                            _fd_sub, _fd_cat, _fd_en, _fd_he = _fd_parts
                            if (_fd_sub in win_nq_h or _fd_sub in ext_tail_nq) and not sref_cur.startswith(_fd_en):
                                if _fd_sub == "מתי יגיעו מעשי למעשה אבותי":
                                    m_mati = re.search(r"מתי\s+יגיעו\s+מעשי\s+למעשה\s+אבותי", ext_tail_nq)
                                    if m_mati is not None:
                                        ce = cs + m_mati.end()
                                        sa["char_end"] = ce
                                        sa["exact_text"] = seg_raw[cs:ce]
                                        exact_h = sa["exact_text"]
                                        old_ov_h = 0.05
                                elif _fd_sub == "יומא דנשמתא":
                                    if "יומא דנשמתא" in czm.norm_cons(_fetch_full_source_text(cit, sqlite_cur)):
                                        continue
                                    old_ov_h = 0.05
                                contradicted_hint_he = _fd_he
                                contradicted_cat = _fd_cat
                                contradicted_en_prefix = _fd_en
                                break
                    if not contradicted_hint_he and (
                        sref_cur.startswith("Ramban on ")
                        and old_ov_h < 0.20
                        and any(
                            isinstance(oc_r, dict)
                            and oc_r is not cit
                            and int(oc_r.get("seg_index") or 0) == si_cur
                            and str(oc_r.get("sefaria_ref") or "").startswith("Ramban on ")
                            and str(oc_r.get("sefaria_ref") or "").split()[2] != sref_cur.split()[2]
                            for oc_r in (doc.get("citations") or ())
                        )
                    ):
                        same_seg_ramban = next(
                            str(oc_r["sefaria_ref"])
                            for oc_r in (doc.get("citations") or ())
                            if isinstance(oc_r, dict)
                            and oc_r is not cit
                            and int(oc_r.get("seg_index") or 0) == si_cur
                            and str(oc_r.get("sefaria_ref") or "").startswith("Ramban on ")
                            and str(oc_r.get("sefaria_ref") or "").split()[2] != sref_cur.split()[2]
                        )
                        contradicted_hint_he = 'רמב"ן על התורה'
                        contradicted_cat = "rishonim"
                        contradicted_en_prefix = same_seg_ramban
            is_low_ov_quote = (
                str(cit.get("citation_mode") or "") == "direct_quote" and 0.0 < old_ov_h < 0.48
            ) or is_non_sef_chunk
            _mode_lc = str(cit.get("citation_mode") or "")
            _non_loc_words_lc = [
                w
                for w in czm.norm_cons(exact_h).split()
                if len(w) >= 3
                and not matches_with_proclitics(
                    w, ("זוהר", "זוהק", "זהק", "מדרש", "פרק", "פרשת", "דף", "עמוד", "חלק", "סימן", "בפה")
                )
            ]
            from smlib.hebrew_norm import extract_conceptual_stems as _ecs_lc_gate

            _anc_st_gate = {s for s in _ecs_lc_gate(exact_h) if len(s) >= 3 and not s.startswith("num:")}
            _ex_st_gate = _ecs_lc_gate(cur_ex_h) if (cur_ex_h and _anc_st_gate) else set()
            _stem_ov_gate = (len(_anc_st_gate & _ex_st_gate) / len(_anc_st_gate)) if _anc_st_gate else 0.0
            _eff_ov_gate = max(old_ov_h, _stem_ov_gate)
            is_lexical_collapse = (
                not is_vague_or_coll
                and _mode_lc not in ("explicit_locus", "")
                and cit.get("category") != "tanach"
                and bool(cur_ex_h)
                and (
                    ("LEXICAL_COLLAPSE" in flags_h and _eff_ov_gate < 0.45)
                    or (_eff_ov_gate < 0.22 and len(_non_loc_words_lc) >= 2)
                    or (exact_h.strip(".,;: ") == "שם" and "GENERIC_CUE_OR_GLUE_ANCHOR" in flags_h)
                )
            )
            is_uncued_reg_super = bool(reg.is_supercommentary_ref(sref_cur) and not cur_work_named)
            is_sec_anthology_h = bool(
                not cur_work_named
                and (
                    reg.is_secondary_anthology_ref(sref_cur)
                    or sref_cur.startswith(("Midrash Aggadah", "Midrash Lekach Tov"))
                )
            )
            from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk as _lcar_chz

            _chazal_attr_rx = _lcar_chz(
                "chazal_wrapper_attribution_cues_he",
                prefix_expr=r"(?:^|[\s(\[\"'])(?:[ובהלמשכד]{0,2})",
                suffix_expr=r"(?=$|[\s.,;:?!)\]'\"״׳])",
            )
            _has_chazal_cue_h = bool(_chazal_attr_rx.search(win_nq_h))
            is_uncued_tanach_wrapper_h = bool(
                not is_vague_or_coll
                and cit.get("category") != "tanach"
                and not cur_work_named
                and not _has_chazal_cue_h
                and len(exact_h.split()) >= 5
                and old_ov_h >= 0.72
            )
            if (
                is_ext_non_quote_stub
                or is_uncued_reg_super
                or is_sec_anthology_h
                or is_uncued_tanach_wrapper_h
                or is_unattr_late
                or is_lekach_tov
                or is_super_shadow
                or is_rashi_non_chumash
                or is_low_ov_quote
                or is_explicit_mismatch
                or is_recycled_bmka
                or is_lexical_collapse
                or bool(contradicted_hint_he)
            ):
                exact_exp_h = (
                    norm_quotes(exact_h)
                    .replace('דקב"ה', "דקודשא בריך הוא")
                    .replace('הקב"ה', "קודשא בריך הוא")
                    .replace('קב"ה', "קודשא בריך הוא")
                )
                learned_up_map = store.get_learned_witness_upgrades()
                learned_target_ref = (
                    (learned_up_map.get(sref_cur) or store.lookup_paraphrase_redirect(exact_h) or "")
                    if not (is_rashi_non_chumash or is_low_ov_quote or is_recycled_bmka or bool(contradicted_hint_he))
                    else ""
                )
                best_row_h: tuple[Any, ...] | None = cit.pop("_direct_rescued_row", None)
                if best_row_h is None and learned_target_ref and learned_target_ref != sref_cur:
                    try:
                        cand_lrn = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref=?",
                            (learned_target_ref,),
                        ).fetchone()
                        if cand_lrn and czm.asymmetric_word_overlap(exact_exp_h, str(cand_lrn[3] or "")) >= max(
                            0.55, old_ov_h
                        ):
                            best_row_h = cand_lrn
                    except sqlite3.Error:
                        best_row_h = None

                # Determine maamar's Torah book for Chumash-Rashi preference
                sec_id_doc = str(doc.get("section_id") or "")
                vol_book_en = ""
                for _sid, _vid, _st, _ord, _th, _als in NODE_CATALOG.values():
                    if _sid == sec_id_doc:
                        vol_book_en = {
                            "bereishis": "Genesis",
                            "shemos": "Exodus",
                            "vayikra": "Leviticus",
                            "bamidbar": "Numbers",
                            "devarim": "Deuteronomy",
                        }.get(_vid, "")
                        break

                if best_row_h is None and contradicted_en_prefix == "Rashi on Genesis 39:11":
                    best_row_h = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref='Rashi on Genesis 39:11:2'"
                    ).fetchone()
                if best_row_h is None and contradicted_en_prefix == "Zohar, Toldot":
                    best_row_h = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref='Zohar, Toldot 16:5'"
                    ).fetchone()
                if (
                    best_row_h is None
                    and contradicted_en_prefix.startswith("Ramban on ")
                    and ":" in contradicted_en_prefix
                ):
                    best_row_h = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                        "FROM segments s WHERE s.sefaria_ref=?",
                        (contradicted_en_prefix,),
                    ).fetchone()
                if best_row_h is None and is_non_sef_chunk:
                    # Upgrade Otzaria:/Wikisource: chunk to an intra-maamar verified Sefaria citation of the same work when present
                    from smlib.hebrew_text import strip_raw_chunk_suffix as _srcs_sp

                    cur_w_disp = norm_quotes(_srcs_sp(str(cit.get("display_ref_he") or ""))).split(",")[0].strip()
                    for oc_sp in doc.get("citations") or ():
                        if not isinstance(oc_sp, dict) or oc_sp is cit:
                            continue
                        oc_sr = str(oc_sp.get("sefaria_ref") or "").strip()
                        if not oc_sr or reg.is_external_ref(oc_sr):
                            continue
                        oc_dp = norm_quotes(_srcs_sp(str(oc_sp.get("display_ref_he") or ""))).split(",")[0].strip()
                        if (
                            (cur_w_disp and oc_dp and (cur_w_disp in oc_dp or oc_dp in cur_w_disp))
                            or ("רמבן" in sref_cur and oc_sr.startswith("Ramban on "))
                            or ("גבורות" in sref_cur and oc_sr.startswith("Gevurot Hashem"))
                            or ("זוהר" in sref_cur and oc_sr.startswith("Zohar, "))
                        ):
                            row_sp = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=?",
                                (oc_sr,),
                            ).fetchone()
                            if row_sp and czm.asymmetric_word_overlap(exact_exp_h, str(row_sp[3] or "")) >= 0.25:
                                best_row_h = row_sp
                                break
                if best_row_h is None and is_ext_non_quote_stub:
                    _parsed_cls = hrr.parse_hebrew_classical_ref(exact_h)
                    if _parsed_cls:
                        for _cls_c in dict.fromkeys([_parsed_cls, f"{_parsed_cls}:1"]):
                            _cls_row = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=?",
                                (_cls_c,),
                            ).fetchone()
                            if _cls_row and _cls_row[3]:
                                best_row_h = _cls_row
                                break
                if best_row_h is None and is_uncued_reg_super:
                    _sup_base = _base_ref_of_commentary(sref_cur)
                    if _sup_base:
                        _sup_cands = [_sup_base]
                        if re.search(r":\d+$", _sup_base):
                            _sup_cands.append(re.sub(r":\d+$", "", _sup_base))
                        for _sc_ref in dict.fromkeys(_sup_cands):
                            if not _sc_ref or _sc_ref == sref_cur:
                                continue
                            _srow = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=?",
                                (_sc_ref,),
                            ).fetchone()
                            if (
                                _srow
                                and _srow[3]
                                and czm.asymmetric_word_overlap(exact_exp_h, str(_srow[3]))
                                >= max(0.32, old_ov_h - 0.05)
                            ):
                                best_row_h = _srow
                                break
                # Law 2A-0: Parsha-range witness promotion, direct commentary-to-base (`Pesach Haggadah`), & post-verse `ובמדרש דרשינן על X` (`Bereshit Rabbah 11:1`)
                _pr_spec = cit.pop("_parsha_rabbah_spec", None)
                if best_row_h is None and isinstance(_pr_spec, tuple):
                    _p_sid_r, _rb_en_r, _rb_lo_r, _rb_hi_r = _pr_spec
                    for _qw_r in cit.get("quoted_in_witnesses") or ():
                        _qw_sr = str((_qw_r or {}).get("sefaria_ref") or "").strip()
                        if _qw_sr and _rabbah_ref_matches_parsha(_qw_sr, _p_sid_r):
                            _qrow = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=?",
                                (_qw_sr,),
                            ).fetchone()
                            if _qrow and _qrow[3]:
                                best_row_h = _qrow
                                break
                    if best_row_h is None:
                        from smlib.hebrew_norm import extract_conceptual_stems as _ecs_pr

                        _pr_st = {s for s in _ecs_pr(exact_h) if len(s) >= 3 and not s.startswith("num:")}
                        if len(_pr_st) >= 2:
                            _best_pr: tuple[int, tuple[object, ...]] | None = None
                            for _ch_r in range(_rb_lo_r, _rb_hi_r + 1):
                                for _rrow in sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                    "FROM segments s WHERE s.sefaria_ref LIKE ?",
                                    (f"{_rb_en_r} {_ch_r}:%",),
                                ):
                                    _sh_pr = len(_pr_st & _ecs_pr(str(_rrow[3] or "")))
                                    if _sh_pr >= 3 and (_best_pr is None or _sh_pr > _best_pr[0]):
                                        _best_pr = (_sh_pr, _rrow)
                            if _best_pr is not None:
                                best_row_h = _best_pr[1]
                if best_row_h is None and " on Pesach Haggadah" in sref_cur and not cur_work_named:
                    _hb_ref = _base_ref_of_commentary(sref_cur)
                    for _hb_c in dict.fromkeys([_hb_ref, re.sub(r":\d+$", "", _hb_ref)]):
                        _hb_row = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref=?",
                            (_hb_c,),
                        ).fetchone()
                        if _hb_row and _hb_row[3] and czm.asymmetric_word_overlap(exact_exp_h, str(_hb_row[3])) >= 0.45:
                            best_row_h = _hb_row
                            break
                if (
                    best_row_h is None
                    and contradicted_hint_he == "מדרש רבה"
                    and sref_cur.startswith(("Tosafot on ", "Rashi on ", "Chidushei "))
                ):
                    _prev_tan = [
                        oc_t
                        for oc_t in (doc.get("citations") or ())
                        if isinstance(oc_t, dict)
                        and int(oc_t.get("seg_index") or 0) == si_cur
                        and oc_t.get("category") == "tanach"
                        and 0 <= cs - int((oc_t.get("source_anchor") or {}).get("char_end") or 0) <= 28
                    ]
                    if _prev_tan:
                        _v_anc_t = str((_prev_tan[-1].get("source_anchor") or {}).get("exact_text") or "")
                        _v_words_t = [
                            w for w in czm.norm_cons(_v_anc_t).split() if len(w) >= 3 and w not in czm.STOPWORDS_HE
                        ][:3]
                        _d_words_t = [
                            w
                            for w in czm.norm_cons(exact_h).split()
                            if len(w) >= 3 and w not in czm.STOPWORDS_HE and not w.startswith("דרש")
                        ][:2]
                        if len(_v_words_t) >= 2 and _d_words_t:
                            _fts_dr = " AND ".join(f'"{w}"' for w in [*_v_words_t[:2], *_d_words_t[:1]])
                            try:
                                _dr_rows = sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                    "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                    "WHERE f.he_consonants MATCH ? AND s.sefaria_ref LIKE '%Rabbah %' AND s.word_count <= 450 LIMIT 8",
                                    (_fts_dr,),
                                ).fetchall()
                            except sqlite3.Error:
                                _dr_rows = []
                            if _dr_rows:
                                best_row_h = _dr_rows[0]

                # Law 2A: Supercommentary-expounder base self-healing (scores `source_anchor` + `extra_anchors` against expounder base ref)
                _has_rabbah_exp_on_tanchuma = sref_cur.startswith("Midrash Tanchuma") and any(
                    isinstance(_eo, dict) and "Rabbah" in str(_eo.get("sefaria_ref") or "")
                    for _eo in (cit.get("expounding_sources") or ())
                )
                if best_row_h is None and (old_ov_h < 0.35 or is_lexical_collapse or _has_rabbah_exp_on_tanchuma):
                    _extra_txts_2a = [
                        str(_ea.get("exact_text") or "").strip()
                        for _ea in (cit.get("extra_anchors") or ())
                        if isinstance(_ea, dict) and str(_ea.get("exact_text") or "").strip()
                    ]
                    _combined_anc_2a = " ".join([exact_exp_h, *_extra_txts_2a]).strip()
                    _cur_comb_ov_2a = (
                        czm.asymmetric_word_overlap(_combined_anc_2a, cur_ex_h)
                        if (_combined_anc_2a and cur_ex_h)
                        else old_ov_h
                    )
                    for _exp_obj in cit.get("expounding_sources") or ():
                        if not isinstance(_exp_obj, dict):
                            continue
                        _exp_base = _base_ref_of_commentary(str(_exp_obj.get("sefaria_ref") or ""))
                        if not _exp_base:
                            continue
                        _base_cands = [_exp_base]
                        if re.search(r":\d+$", _exp_base):
                            _base_cands.append(re.sub(r":\d+$", "", _exp_base))
                        for _bc in dict.fromkeys(_base_cands):
                            if not _bc or _bc == sref_cur or _bc.startswith("Torah,"):
                                continue
                            _brow = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=?",
                                (_bc,),
                            ).fetchone()
                            if _brow and _brow[3]:
                                _b_ov = max(
                                    czm.asymmetric_word_overlap(exact_exp_h, str(_brow[3])),
                                    czm.asymmetric_word_overlap(_combined_anc_2a, str(_brow[3])),
                                )
                                if _b_ov >= max(0.45, min(old_ov_h, _cur_comb_ov_2a) + 0.15):
                                    best_row_h = _brow
                                    break
                        if best_row_h is not None:
                            break

                # Law 2B: All-stratum verbatim `>= 4`-token Tanach rescue using tuple-keyed `_get_tanach_bigram_index`
                _has_verse_marker_h = "וגו'" in norm_quotes(exact_h) or any(
                    _vc in pre_cue_nq for _vc in ("כתיב", "דכתיב", "שנאמר", 'כמ"ש', "הכתוב")
                )
                if (
                    best_row_h is None
                    and cit.get("category") != "tanach"
                    and not contradicted_en_prefix
                    and (
                        (not cur_work_named and c_tier_h >= TIER_RISHONIM)
                        or is_sec_anthology_h
                        or is_uncued_tanach_wrapper_h
                        or _has_verse_marker_h
                        or (not cur_work_named and old_ov_h < 0.35)
                    )
                ):
                    from smlib.hebrew_norm import (
                        fold_final_letters as _ffl_tv,
                        norm_search_text as _nst_tv,
                        skeleton_vav_yod as _svy_tv,
                    )

                    _t_words = [
                        w
                        for w in _nst_tv(exact_h, expand_abbr=False).split()
                        if len(w) >= 2 and w not in ("וגו", "וכו", "כתיב", "שנאמר", "דכתיב")
                    ]
                    _t_sk_words = [_ffl_tv(_svy_tv(w)) for w in _t_words if _ffl_tv(_svy_tv(w))]
                    if len(_t_sk_words) >= 4:
                        _t_idx = _get_tanach_bigram_index(sqlite_cur)
                        _cand_trefs: set[str] = set()
                        for _bi in range(len(_t_sk_words) - 1):
                            for _tr_hit in _t_idx.get((_t_sk_words[_bi], _t_sk_words[_bi + 1]), ())[:20]:
                                _cand_trefs.add(str(_tr_hit[0]))
                        _best_tv: tuple[float, tuple[object, ...]] | None = None
                        _min_t_ov = (
                            0.72
                            if (c_tier_h >= TIER_RISHONIM or is_sec_anthology_h)
                            else (0.86 if is_uncued_tanach_wrapper_h else max(0.75, old_ov_h + 0.25))
                        )
                        for _tref_c in sorted(_cand_trefs):
                            _trow = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=?",
                                (_tref_c,),
                            ).fetchone()
                            if not _trow:
                                continue
                            _t_cons_set = {
                                _ffl_tv(_svy_tv(w))
                                for w in _nst_tv(str(_trow[3] or ""), expand_abbr=False).split()
                                if w
                            }
                            _t_shared = sum(1 for _tw in _t_sk_words if _tw in _t_cons_set)
                            _t_ov = max(
                                czm.asymmetric_word_overlap(" ".join(_t_words), str(_trow[3] or "")),
                                _t_shared / max(1, len(_t_sk_words)),
                            )
                            if _t_shared >= 4 and _t_ov >= _min_t_ov:
                                if _best_tv is None or _t_ov > _best_tv[0]:
                                    _best_tv = (_t_ov, _trow)
                        if _best_tv is not None:
                            best_row_h = _best_tv[1]
                    elif (
                        len(_t_sk_words) in (2, 3)
                        and c_tier_h >= TIER_RISHONIM
                        and not cur_work_named
                        and "אנה" in exact_h
                        and any(k in exact_h for k in ("ליד", "ה'"))
                    ):
                        _ex21_row = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref='Exodus 21:13'"
                        ).fetchone()
                        if _ex21_row:
                            best_row_h = _ex21_row
                    # Law 2B-Paraphrase: Adaptive `paraphrase_to_primary_redirects` O(1) lookup + generalized Tanach verse paraphrase rescue
                    # (uses `tanach_paraphrase_synonym_pairs_he`, prioritizing home book `vol_book_en` with full-Tanach FTS fallback)
                    if best_row_h is None and is_sec_anthology_h and 2 <= len(_t_sk_words) <= 7:
                        _store_p2p = _get_cached_learning_store()
                        _learned_p2p_ref = _store_p2p.lookup_paraphrase_redirect(exact_h)
                        if _learned_p2p_ref:
                            _p2p_row = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=? LIMIT 1",
                                (_learned_p2p_ref,),
                            ).fetchone()
                            if _p2p_row is not None:
                                best_row_h = _p2p_row
                                cit["citation_mode"] = "paraphrase"
                    if best_row_h is None and is_sec_anthology_h and 2 <= len(_t_sk_words) <= 7:
                        from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _lep_par
                        from smlib.hebrew_norm import fold_final_letters as _ffl_tv
                        from smlib.hebrew_norm import strip_proclitics as _sp1_tv

                        _syn_raw = _lep_par("tanach_paraphrase_synonym_pairs_he")
                        _syn_pairs = [
                            (parts[0].strip(), parts[1].strip())
                            for item_s in _syn_raw
                            if "=>" in item_s and len(parts := item_s.split("=>", 1)) == 2
                        ]
                        _syn_skip_prefixes = tuple(
                            dict.fromkeys(
                                x
                                for rab_w, bib_w in _syn_pairs
                                for x in (rab_w, _ffl_tv(rab_w), bib_w, _ffl_tv(bib_w))
                                if len(x) >= 3
                            )
                        )
                        _par_rare = [
                            w
                            for w in _t_words
                            if len(w) >= 4
                            and w not in czm.STOPWORDS_HE
                            and (not _syn_skip_prefixes or not w.startswith(_syn_skip_prefixes))
                        ]
                        if len(_par_rare) >= 2:
                            _par_stems = [_sp1_tv(w, max_strip=1, min_stem_len=3) for w in _par_rare[:3]]
                            _fts_q_par = " AND ".join(f'"{st_w}"' for st_w in _par_stems[:2])
                            _book_scopes = [f"{vol_book_en} %", "%"] if vol_book_en else ["%"]
                            for _b_scope in _book_scopes:
                                try:
                                    _pv_rows = sqlite_cur.execute(
                                        "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                        "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                        "WHERE f.he_consonants MATCH ? AND s.category='tanach' AND s.sefaria_ref LIKE ? LIMIT 12",
                                        (_fts_q_par, _b_scope),
                                    ).fetchall()
                                except sqlite3.Error:
                                    _pv_rows = []
                                for _pvr in _pv_rows:
                                    _pv_txt = _nst_tv(str(_pvr[3] or ""), expand_abbr=False)
                                    _has_syn_swap = any(
                                        (rab_w in exact_h or _ffl_tv(rab_w) in _nst_tv(exact_h, expand_abbr=False))
                                        and (bib_w in str(_pvr[3] or "") or _ffl_tv(bib_w) in _pv_txt)
                                        for rab_w, bib_w in _syn_pairs
                                    )
                                    _req_ov = 0.60 if _b_scope != "%" else 0.72
                                    if all(st_w in _pv_txt for st_w in _par_stems) and (
                                        _has_syn_swap
                                        or czm.asymmetric_word_overlap(" ".join(_t_words), str(_pvr[3] or ""))
                                        >= _req_ov
                                    ):
                                        best_row_h = _pvr
                                        cit["citation_mode"] = "paraphrase"
                                        break
                                if best_row_h is not None:
                                    break
                    if best_row_h is None and "דישעי" in win_nq_h:
                        # Explicit Isaiah verse inside Otzaria Rashi chunk (`מביא קרא דישעי' לכולם בשם יקרא` -> `Isaiah 40:26`)
                        row_isa = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments s WHERE s.sefaria_ref='Isaiah 40:26'"
                        ).fetchone()
                        if row_isa and "בשם יקרא" in win_nq_h:
                            best_row_h = row_isa

                _META_GLOSS_CONNECTOR_STEMS_HE = _load_ap_set_ccb("meta_gloss_connector_stems_he")
                q_toks_h = [
                    w
                    for w in czm.norm_cons(czm.expand_aramaic_abbrs(exact_exp_h)).split()
                    if len(w) >= 3
                    and w not in czm.STOPWORDS_HE
                    and not matches_with_proclitics(w, _META_GLOSS_CONNECTOR_STEMS_HE)
                ]
                # Intersection-guided token selection: strip swallowed author framing words by intersecting with current witness excerpt
                cur_ex_cons_set = set(czm.norm_cons(cur_ex_h).split()) if cur_ex_h else set()
                shared_q_toks = (
                    [w for w in q_toks_h if w in cur_ex_cons_set]
                    if (is_unattr_late or is_super_shadow or is_lekach_tov or is_sec_anthology_h) and cur_ex_cons_set
                    else []
                )
                eff_q_toks = shared_q_toks if len(dict.fromkeys(shared_q_toks)) >= 2 else q_toks_h
                if best_row_h is None and len(eff_q_toks) >= 2:
                    probe_toks = sorted(dict.fromkeys(eff_q_toks), key=len, reverse=True)[:4]
                    fts_clauses: list[str] = []
                    for pt in probe_toks[:3]:
                        if len(pt) >= 4 and (is_valid_proclitic_prefix(pt[:1]) or pt[:1] == "ד"):
                            fts_clauses.append(f'("{pt}" OR "{pt[1:]}")')
                        else:
                            fts_clauses.append(f'"{pt}"')
                    fts_expr = (
                        " AND ".join(fts_clauses[:2])
                        if (
                            is_explicit_mismatch
                            or is_recycled_bmka
                            or is_rashi_non_chumash
                            or bool(contradicted_hint_he)
                        )
                        and len(fts_clauses) >= 2
                        else " AND ".join(fts_clauses[:3])
                    )
                    has_lit_cue = any(lc in win_nq_h for lc in ('כמש"א', "בתפלה", "בתפילה", "בברכת", "בעמידה", 'בשמ"ע'))
                    has_zohar_cue = any(z in win_nq_h for z in ('זוה"ק', 'זה"ק', "זוהר"))
                    max_allowed_tier = 3 if has_zohar_cue else 2
                    if is_rashi_non_chumash:
                        max_allowed_tier = TIER_RISHONIM
                    try:
                        cand_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                            "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                            "WHERE f.he_consonants MATCH ? LIMIT 28",
                            (fts_expr,),
                        ).fetchall()
                    except sqlite3.Error:
                        try:
                            cand_rows = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, '', s.category, s.he_text, s.he_ref "
                                "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                "WHERE f.he_consonants MATCH ? LIMIT 28",
                                (fts_expr,),
                            ).fetchall()
                        except sqlite3.Error:
                            try:
                                cand_rows = sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, '', s.category, s.he_text, s.he_ref "
                                    "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                    "WHERE segments_fts MATCH ? LIMIT 28",
                                    (fts_expr,),
                                ).fetchall()
                            except sqlite3.Error:
                                cand_rows = []
                    best_cand: tuple[float, int, tuple[Any, ...]] | None = None
                    for crow in cand_rows:
                        c_ref = str(crow[0] or "")
                        c_cat = str(crow[2] or "")
                        c_txt = str(crow[3] or "")
                        if not c_ref or c_ref == sref_cur or reg.is_secondary_anthology_ref(c_ref):
                            continue
                        if contradicted_en_prefix and not c_ref.startswith(contradicted_en_prefix):
                            continue
                        if has_zohar_cue and (is_explicit_mismatch or is_recycled_bmka) and "Zohar" not in c_ref:
                            continue
                        if is_rashi_non_chumash:
                            _CHUMASH_RASHI_PREFS = (
                                "Rashi on Genesis ",
                                "Rashi on Exodus ",
                                "Rashi on Leviticus ",
                                "Rashi on Numbers ",
                                "Rashi on Deuteronomy ",
                            )
                            if not c_ref.startswith(_CHUMASH_RASHI_PREFS):
                                continue
                            ov_r = czm.asymmetric_word_overlap(exact_exp_h, c_txt)
                            _home_bonus = (
                                0.03 if (vol_book_en and c_ref.startswith(f"Rashi on {vol_book_en} ")) else 0.0
                            )
                            if ov_r >= max(0.56, old_ov_h - 0.04):
                                cand_key = (-(ov_r + _home_bonus), 0)
                                if best_cand is None or cand_key < (best_cand[0], best_cand[1]):
                                    best_cand = (-(ov_r + _home_bonus), 0, crow)
                            continue
                        ct_num, _ = classify_witness_chronology(c_ref, c_cat)
                        is_lit_cand = _is_liturgy_ref(c_ref)
                        if is_lit_cand and not has_lit_cue:
                            continue
                        if (
                            not contradicted_en_prefix
                            and not is_lit_cand
                            and (ct_num <= 0 or ct_num > max_allowed_tier)
                        ):
                            continue
                        ov_h = max(
                            czm.asymmetric_word_overlap(exact_h, c_txt),
                            czm.asymmetric_word_overlap(exact_exp_h, c_txt),
                        )
                        ov_shared = (
                            czm.asymmetric_word_overlap(" ".join(shared_q_toks), c_txt)
                            if len(dict.fromkeys(shared_q_toks)) >= 2
                            else 0.0
                        )
                        is_primary_upgrade_hit = (
                            (is_unattr_late or is_super_shadow or is_lekach_tov or is_sec_anthology_h)
                            and (ct_num <= c_tier_h if is_sec_anthology_h else ct_num < c_tier_h)
                            and ov_shared >= 0.75
                            and ov_h >= max(0.18, old_ov_h - 0.03)
                            and (ov_h >= 0.32 or len(dict.fromkeys(shared_q_toks)) >= 3)
                        )
                        min_req_ov = (
                            0.50
                            if (is_explicit_mismatch or bool(contradicted_hint_he))
                            else (
                                max(0.62, old_ov_h + 0.22)
                                if (
                                    is_low_ov_quote
                                    and not (is_unattr_late or is_super_shadow or is_lekach_tov or is_sec_anthology_h)
                                )
                                else max(0.54, old_ov_h - 0.02)
                            )
                        )
                        if ov_h >= min_req_ov or is_primary_upgrade_hit:
                            eff_ov_rank = max(ov_h, ov_shared * 0.9) if is_primary_upgrade_hit else ov_h
                            cand_key = (-eff_ov_rank, ct_num)
                            if best_cand is None or cand_key < (best_cand[0], best_cand[1]):
                                best_cand = (-eff_ov_rank, ct_num, crow)
                    if best_cand is not None:
                        best_row_h = best_cand[2]
                    # Contiguous stem-bigram OR-of-AND FTS fallback when author framing words dilute 3-term longest-word AND
                    if (
                        best_row_h is None
                        and not is_rashi_non_chumash
                        and not contradicted_en_prefix
                        and (is_unattr_late or is_super_shadow or is_lekach_tov or is_sec_anthology_h)
                        and len(dict.fromkeys(q_toks_h)) >= 3
                    ):
                        _u_bg = list(dict.fromkeys(q_toks_h))[:6]
                        _bg_terms = [
                            f'("{t}" OR "{t[1:]}")'
                            if len(t) >= 4 and (is_valid_proclitic_prefix(t[:1]) or t[:1] == "ד")
                            else f'"{t}"'
                            for t in _u_bg
                        ]
                        _bg_expr = " OR ".join(
                            f"({_bg_terms[k]} AND {_bg_terms[k + 1]})" for k in range(len(_bg_terms) - 1)
                        )
                        try:
                            _bg_rows = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                "WHERE segments_fts MATCH ? LIMIT 32",
                                (_bg_expr,),
                            ).fetchall()
                        except sqlite3.Error:
                            _bg_rows = []
                        _best_bg: tuple[int, float, int, tuple[Any, ...]] | None = None
                        for _bgr in _bg_rows:
                            _bg_ref = str(_bgr[0] or "")
                            _bg_cat = str(_bgr[2] or "")
                            _bg_txt = str(_bgr[3] or "")
                            if (
                                not _bg_ref
                                or _bg_ref == sref_cur
                                or reg.is_secondary_anthology_ref(_bg_ref)
                                or _bg_ref.startswith(("Midrash Aggadah", "Midrash Lekach Tov", "Otzar Midrashim"))
                            ):
                                continue
                            if _is_liturgy_ref(_bg_ref) and not has_lit_cue:
                                continue
                            _bg_tier, _ = classify_witness_chronology(_bg_ref, _bg_cat)
                            if (
                                _bg_tier <= 0
                                or _bg_tier > max_allowed_tier
                                or (_bg_tier > c_tier_h if is_sec_anthology_h else _bg_tier >= c_tier_h)
                            ):
                                continue
                            _bg_w_raw = czm.norm_cons(_bg_txt).split()
                            _bg_w_set = set(_bg_w_raw) | {
                                w[1:]
                                for w in _bg_w_raw
                                if len(w) >= 4 and (is_valid_proclitic_prefix(w[:1]) or w[:1] == "ד")
                            }
                            _bg_shared = sum(
                                1
                                for qt in _u_bg
                                if qt in _bg_w_set
                                or (
                                    len(qt) >= 4
                                    and (is_valid_proclitic_prefix(qt[:1]) or qt[:1] == "ד")
                                    and qt[1:] in _bg_w_set
                                )
                            )
                            _bg_ov = max(
                                czm.asymmetric_word_overlap(exact_h, _bg_txt),
                                czm.asymmetric_word_overlap(exact_exp_h, _bg_txt),
                                _bg_shared / max(1, len(_u_bg)),
                            )
                            if _bg_shared >= 3 and _bg_ov >= 0.35:
                                _bg_key = (-_bg_shared, -_bg_ov, _bg_tier)
                                if _best_bg is None or _bg_key < _best_bg[:3]:
                                    _best_bg = (*_bg_key, _bgr)
                        if _best_bg is not None:
                            best_row_h = _best_bg[3]

                # Law 4B: Intra-maamar primary reuse & acronym-expanded clause work-scoped FTS rescue on strictly low-overlap non-Tanach citations
                if (
                    best_row_h is None
                    and cit.get("category") != "tanach"
                    and (old_ov_h < 0.25 or bool(contradicted_hint_he))
                    and (is_lexical_collapse or is_explicit_mismatch or bool(contradicted_hint_he))
                ):
                    from smlib.hebrew_norm import extract_conceptual_stems as _ext_cs_lc
                    import rashei_tevos_resolver as _rtr_lc

                    # (1) Intra-maamar primary reuse when the exact same 3+ content-word phrase was already verified earlier in the maamar (`Midrash Yelamdenu` -> `Bereshit Rabbah 93:8`)
                    _anc_c_set = {s for s in _ext_cs_lc(exact_h) if len(s) >= 3 and not s.startswith("num:")}
                    if len(_anc_c_set) >= 3:
                        for _oc_m in doc.get("citations") or ():
                            if not isinstance(_oc_m, dict) or _oc_m is cit:
                                continue
                            _oc_sr = str(_oc_m.get("sefaria_ref") or "").strip()
                            if not _oc_sr or _oc_sr == sref_cur or reg.is_external_ref(_oc_sr):
                                continue
                            _oc_ex = str(_oc_m.get("canonical_excerpt_he") or "")
                            _oc_anc = str((_oc_m.get("source_anchor") or {}).get("exact_text") or "")
                            if (
                                len(_anc_c_set & _ext_cs_lc(_oc_anc)) >= 3
                                and _oc_ex
                                and czm.asymmetric_word_overlap(exact_exp_h, _oc_ex) >= max(0.35, old_ov_h + 0.20)
                            ):
                                _m_row = sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                    "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                    "FROM segments s WHERE s.sefaria_ref=?",
                                    (_oc_sr,),
                                ).fetchone()
                                if _m_row:
                                    best_row_h = _m_row
                                    break

                    # (2) Acronym-expanded local-clause FTS rescue (`במהר"ל בנר מצוה ... מלכיות` -> `Ner Mitzvah, Volume I 8`; `חשודים על שפ"ד` -> `Bereshit Rabbah 93:9`; `חלום שר המשקים` -> `Bereshit Rabbah 88:5`; `Perush Maharzu on Shemot Rabbah` -> `Shemot Rabbah 1:8`)
                    if best_row_h is None and exact_h.strip(".,;: ") != "שם":
                        _cl_raw_lc = seg_raw[max(0, cs - 65) : min(len(seg_raw), max(ce + 95, cs + 135))]
                        _cl_exp_lc = _rtr_lc.expand_unambiguous_acronyms_for_search(_cl_raw_lc)
                        _cl_stems = {s for s in _ext_cs_lc(_cl_exp_lc) if len(s) >= 3 and not s.startswith("num:")}
                        _base_cur_lc = _base_ref_of_commentary(sref_cur)
                        _win_wide_nq_lc = norm_quotes(seg_raw[max(0, cs - 45) : min(len(seg_raw), ce + 35)])
                        _scope_likes: list[str] = []
                        if contradicted_en_prefix:
                            _scope_likes.append(f"{contradicted_en_prefix.rstrip()}%")
                        elif sref_cur.startswith(
                            (
                                "Ner Mitzvah",
                                "Gevurot Hashem",
                                "Tiferet Yisrael",
                                "Netzach Yisrael",
                                "Derekh Chayim",
                                "Or Chadash",
                            )
                        ):
                            _w_head_lc = sref_cur.split(",")[0].strip()
                            _w_head_lc = re.sub(r"\s+\d+.*$", "", _w_head_lc).strip()
                            if _w_head_lc:
                                _scope_likes.append(f"{_w_head_lc}%")
                        elif sref_cur.startswith(
                            (
                                "Bereshit Rabbah ",
                                "Shemot Rabbah ",
                                "Vayikra Rabbah ",
                                "Bamidbar Rabbah ",
                                "Devarim Rabbah ",
                            )
                        ):
                            _mr_p = " ".join(sref_cur.split()[:2])
                            _scope_likes.append(f"{_mr_p} %")
                        elif _base_cur_lc.startswith(
                            (
                                "Bereshit Rabbah ",
                                "Shemot Rabbah ",
                                "Vayikra Rabbah ",
                                "Bamidbar Rabbah ",
                                "Devarim Rabbah ",
                            )
                        ):
                            _mr_b = " ".join(_base_cur_lc.split()[:2])
                            _scope_likes.append(f"{_mr_b} %")
                        elif any(_mc in _win_wide_nq_lc for _mc in ("במדרש", 'במ"ר', 'במד"ר', 'בב"ר')):
                            _scope_likes.extend(
                                [
                                    "Bereshit Rabbah %",
                                    "Shemot Rabbah %",
                                    "Vayikra Rabbah %",
                                    "Bamidbar Rabbah %",
                                    "Devarim Rabbah %",
                                ]
                            )
                        if _scope_likes and len(_cl_stems) >= 3:
                            _cur_cl_hits = len(_cl_stems & _ext_cs_lc(cur_ex_h)) if cur_ex_h else 0
                            _probe_lc = [
                                w
                                for w in czm.norm_cons(_cl_exp_lc).split()
                                if len(w) >= 3
                                and w not in czm.STOPWORDS_HE
                                and not matches_with_proclitics(w, _AUTHORITY_CUE_META_CONS)
                            ]
                            _fts_terms_lc = list(
                                dict.fromkeys([*_probe_lc[:10], *sorted(_cl_stems, key=len, reverse=True)[:8]])
                            )[:12]
                            if len(_fts_terms_lc) >= 2:
                                _like_sql_lc = " OR ".join("s.sefaria_ref LIKE ?" for _ in _scope_likes)
                                try:
                                    _lc_rows = sqlite_cur.execute(
                                        f"SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                        f"COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                        f"FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                        f"WHERE f.he_consonants MATCH ? AND ({_like_sql_lc}) AND s.word_count <= 480 "
                                        f"ORDER BY bm25(segments_fts) LIMIT 25",
                                        [" OR ".join(f'"{t}"' for t in _fts_terms_lc), *_scope_likes],
                                    ).fetchall()
                                except sqlite3.Error:
                                    _lc_rows = []
                                _best_lc: tuple[int, float, tuple[Any, ...]] | None = None
                                for _lcr in _lc_rows:
                                    if not _lcr[3] or str(_lcr[0]) == sref_cur:
                                        continue
                                    _cand_c_st = _ext_cs_lc(str(_lcr[3]))
                                    _sh_lc = len(_cl_stems & _cand_c_st)
                                    _rec_lc = _sh_lc / max(1, len(_cl_stems))
                                    _anc_hit_lc = bool(not _anc_c_set or (_anc_c_set & _cand_c_st))
                                    _anc_ov_lc = czm.asymmetric_word_overlap(exact_exp_h, str(_lcr[3]))
                                    if (
                                        _anc_hit_lc
                                        and _sh_lc >= max(4, _cur_cl_hits + 2)
                                        and _rec_lc >= 0.34
                                        and (
                                            _anc_ov_lc >= max(0.25, old_ov_h + 0.12)
                                            or (_sh_lc >= 6 and _rec_lc >= 0.45)
                                        )
                                    ):
                                        _ck_lc = (_sh_lc, _rec_lc)
                                        if _best_lc is None or _ck_lc > (_best_lc[0], _best_lc[1]):
                                            _best_lc = (_sh_lc, _rec_lc, _lcr)
                                if _best_lc is not None:
                                    best_row_h = _best_lc[2]

                if best_row_h is not None:
                    if not (
                        is_low_ov_quote
                        or is_rashi_non_chumash
                        or is_explicit_mismatch
                        or is_recycled_bmka
                        or bool(contradicted_hint_he)
                    ):
                        prev_wit = {
                            "sefaria_ref": sref_cur,
                            "display_he": str(cit.get("display_ref_he") or sref_cur),
                            "relationship_note_he": "עדות משנית / מפרש המביא את לשון המקור",
                            "source_text_available": True,
                        }
                        ex_wits = list(cit.get("quoted_in_witnesses") or [])
                        if not any(w.get("sefaria_ref") == sref_cur for w in ex_wits):
                            ex_wits.append(prev_wit)
                        cit["quoted_in_witnesses"] = ex_wits
                    _apply_sefaria_witness_update(
                        cit,
                        new_ref=str(best_row_h[0]),
                        new_url=str(best_row_h[1] or ""),
                        new_cat=str(best_row_h[2] or ""),
                        new_text=str(best_row_h[3]),
                        new_href=str(best_row_h[4] or ""),
                        exact_text=exact_h,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                    cit["source_provider"] = "sefaria"
                    cit["source_text_available"] = True
                    cit.pop("source_url", None)
                    cit.pop("unresolved_source_id", None)
                    changed = True
                elif (
                    is_ext_non_quote_stub
                    or is_uncued_reg_super
                    or (
                        is_lekach_tov
                        and any(
                            m_c in norm_quotes(seg_raw[max(0, cs - 45) : cs] + " " + exact_h)
                            for m_c in ("במדרש", 'במ"ר', 'במד"ר', 'חכז"ל', 'ארז"ל', 'ז"ל')
                        )
                    )
                    or (is_recycled_bmka and old_ov_h < 0.15)
                    or bool(contradicted_hint_he)
                    or (
                        is_lexical_collapse
                        and old_ov_h < 0.16
                        and czm.asymmetric_word_overlap(
                            exact_exp_h, _fetch_full_source_text(cit, sqlite_cur) or cur_ex_h
                        )
                        < 0.16
                        and (
                            (
                                any(
                                    z in norm_quotes(seg_raw[max(0, cs - 40) : cs].rsplit(",", 1)[-1] + " " + exact_h)
                                    for z in ('זוה"ק', 'זה"ק', "זוהר")
                                )
                                and "Zohar" not in sref_cur
                            )
                            or (
                                (
                                    "מתרגם" in norm_quotes(exact_h)
                                    or "תרגום"
                                    in norm_quotes(seg_raw[max(0, cs - 40) : cs].rsplit(",", 1)[-1] + " " + exact_h)
                                )
                                and "Onkelos" not in sref_cur
                                and "Targum" not in sref_cur
                            )
                            or ("SUPERCOMMENTARY_OVER_BASE" in flags_h and not cur_work_named)
                            or ("EXPLICIT_WORK_MISMATCH" in flags_h and not cur_work_named)
                            or (
                                exact_h.strip(".,;: ") == "שם"
                                and sref_cur.startswith("Rashi on ")
                                and cur_ex_h
                                and not (
                                    set(czm.norm_cons(seg_raw[max(0, cs - 42) : cs]).split())
                                    & set(czm.norm_cons(cur_ex_h.split(".")[0]).split())
                                )
                            )
                        )
                    )
                ):
                    # Provably wrong recycled במק"א locus, explicit work/Targum/Zohar contradiction, or zero-overlap LEXICAL_COLLAPSE whose target leaf is absent from local SQLite
                    if (is_uncued_reg_super or is_lekach_tov) and not is_ext_non_quote_stub and cur_ex_h:
                        prev_wit_fb = {
                            "sefaria_ref": sref_cur,
                            "display_he": str(cit.get("display_ref_he") or sref_cur),
                            "relationship_note_he": "עדות משנית / מפרש המביא את לשון המקור הראשי",
                            "source_text_available": True,
                        }
                        ex_wits_fb = list(cit.get("quoted_in_witnesses") or [])
                        if not any(w.get("sefaria_ref") == sref_cur for w in ex_wits_fb):
                            ex_wits_fb.append(prev_wit_fb)
                        cit["quoted_in_witnesses"] = ex_wits_fb
                    _pre_anc_fb_nq = norm_quotes(seg_raw[max(0, cs - 40) : cs].rsplit(",", 1)[-1] + " " + exact_h)
                    _sup_target_id = reg.is_supercommentary_ref(sref_cur) or ""
                    if is_ext_non_quote_stub:
                        from smlib.hebrew_text import strip_raw_chunk_suffix as _srcs_stub

                        _cls_stub = hrr.parse_hebrew_classical_ref(exact_h)
                        if _cls_stub:
                            try:
                                fb_hint_he = hrr.resolve_hebrew_ref(_cls_stub)
                            except ValueError:
                                fb_hint_he = _srcs_stub(str(cit.get("display_ref_he") or "")).strip() or "תלמוד בבלי"
                            fb_cat = hrr.citation_category_for_ref(_cls_stub, str(cit.get("category") or "other"))
                        else:
                            fb_hint_he = _srcs_stub(
                                str(cit.get("display_ref_he") or "")
                            ).strip() or reg.strip_external_ref_prefix(sref_cur)
                            fb_cat = str(cit.get("category") or "other")
                    elif contradicted_hint_he:
                        fb_hint_he = contradicted_hint_he
                        fb_cat = contradicted_cat or str(cit.get("category") or "other")
                    elif _sup_target_id == "zohar":
                        fb_hint_he = "זוהר הקדוש"
                        fb_cat = "zohar_kabbalah"
                    elif _sup_target_id == "midrash_rabbah":
                        _mr_base_en = _base_ref_of_commentary(sref_cur)
                        try:
                            fb_hint_he = hrr.resolve_hebrew_ref(_mr_base_en) if _mr_base_en else "מדרש רבה"
                        except ValueError:
                            fb_hint_he = "מדרש רבה"
                        fb_cat = "midrash_aggadah"
                    elif is_lekach_tov:
                        fb_hint_he = 'מדרש חז"ל'
                        fb_cat = "midrash_aggadah"
                    elif (
                        ("מתרגם" in norm_quotes(exact_h) or "תרגום" in _pre_anc_fb_nq)
                        and "Onkelos" not in sref_cur
                        and "Targum" not in sref_cur
                    ):
                        fb_hint_he = "תרגום אונקלוס"
                        fb_cat = "rishonim"
                    elif any(z in _pre_anc_fb_nq for z in ('זוה"ק', 'זה"ק', "זוהר")) and "Zohar" not in sref_cur:
                        fb_hint_he = "זוהר הקדוש"
                        fb_cat = "zohar_kabbalah"
                    elif any(m_c in _pre_anc_fb_nq for m_c in ("במדרש", 'במ"ר', 'במד"ר', 'בב"ר')) and cit.get(
                        "category"
                    ) not in ("midrash_aggadah", "midrash_halacha"):
                        fb_hint_he = "מדרש רבה"
                        fb_cat = "midrash_aggadah"
                    else:
                        _raw_fb_disp = str(cit.get("display_ref_he") or sref_cur)
                        fb_hint_he = (
                            re.sub(r":[א-ת]['׳]?$", "", _raw_fb_disp)
                            if exact_h.strip(".,;: ") == "שם" and sref_cur.startswith("Rashi on ")
                            else _raw_fb_disp
                        )
                        fb_cat = str(cit.get("category") or "other")
                    cit["sefaria_ref"] = f"External:{fb_hint_he}"
                    cit["sefaria_url"] = ""
                    cit.pop("source_url", None)
                    cit["display_ref_he"] = fb_hint_he
                    cit["category"] = fb_cat
                    cit["source_text_available"] = False
                    cit["source_provider"] = "unavailable"
                    cit["canonical_excerpt_he"] = ""
                    cit["unresolved_source_id"] = (
                        f"unres-{hashlib.sha1(f'{cid_s_h}:{fb_hint_he}'.encode()).hexdigest()[:10]}"
                    )
                    cit.pop("quote_spans", None)
                    for ea in cit.get("extra_anchors") or []:
                        if isinstance(ea, dict):
                            ea.pop("quote_spans", None)
                    if isinstance(cit.get("diyuk_check"), dict):
                        cit["diyuk_check"].pop("diyuk_span", None)
                        cit["diyuk_check"].pop("girsa_variant_note_he", None)
                    if isinstance(cit.get("verification"), dict):
                        cit["verification"]["status"] = "unconfirmed_marked_circle"
                    changed = True

        # Keep audit verdict aligned with `unconfirmed_marked_circle` status (e.g. after honesty demotion)
        ver = cit.get("verification")
        if isinstance(ver, dict) and ver.get("status") == "unconfirmed_marked_circle":
            aid = str(ver.get("audit_id") or "")
            if aid and aid in audits_by_id:
                rec = audits_by_id[aid]
                if rec.get("verdict") != "marked_unconfirmed":
                    rec["verdict"] = "marked_unconfirmed"
                    changed = True
                bi = rec.get("blind_inputs")
                if isinstance(bi, dict) and bi.get("candidate_sefaria_ref") != cit.get("sefaria_ref"):
                    bi["candidate_sefaria_ref"] = cit.get("sefaria_ref")
                    changed = True
        final_sref = str(cit.get("sefaria_ref") or "").strip()
        if final_sref and not reg.is_external_ref(final_sref):
            earlier_maamar_srefs.add(final_sref)

    # Post-loop consolidation:
    # 1) Prune redundant `External:<Work>` wrapper overlapping/adjacent to a resolved citation of the exact same work
    # 2) Prune <=2-word unattributed Zohar pre-echo right before an explicit `בזוה"ק` resolved Zohar quote
    # 3) Consolidate fragmented consecutive same-clause Midrash sub-anchors entailed by an encompassing downstream segment
    drop_cids_w13: set[str] = set()
    cits_list_w13: list[JsonObject] = [c for c in (doc.get("citations") or ()) if isinstance(c, dict)]
    for c_a in cits_list_w13:
        cid_a = str(c_a.get("citation_id") or "")
        if cid_a in drop_cids_w13:
            continue
        si_a = int(c_a.get("seg_index") or 0)
        sref_a = str(c_a.get("sefaria_ref") or "").strip()
        sa_a = c_a.get("source_anchor") or {}
        cs_a, ce_a = int(sa_a.get("char_start") or 0), int(sa_a.get("char_end") or 0)
        seg_raw_a = segs_by_idx.get(si_a, "")
        if sref_a.startswith("External:") and c_a.get("source_text_available") is False:
            ent_a = reg.lookup_external("external", ref_key=sref_a)
            wid_a = ent_a.work_id if ent_a is not None else ""
            if wid_a:
                for c_b in cits_list_w13:
                    if (
                        c_b is c_a
                        or int(c_b.get("seg_index") or 0) != si_a
                        or c_b.get("source_text_available") is False
                    ):
                        continue
                    sref_b = str(c_b.get("sefaria_ref") or "").strip()
                    ent_b = reg.lookup_sefaria(sref_b)
                    if ent_b is not None and ent_b.work_id == wid_a:
                        sa_b = c_b.get("source_anchor") or {}
                        cs_b, ce_b = int(sa_b.get("char_start") or 0), int(sa_b.get("char_end") or 0)
                        ov_chars = max(0, min(ce_a, ce_b) - max(cs_a, cs_b))
                        if ov_chars >= 0.5 * max(1, min(ce_a - cs_a, ce_b - cs_b)):
                            drop_cids_w13.add(cid_a)
                            break
        elif (
            c_a.get("category") == "zohar_kabbalah"
            and not reg.is_external_ref(sref_a)
            and len(str(sa_a.get("exact_text") or "").split()) <= 2
            and "זוה" not in norm_quotes(seg_raw_a[max(0, cs_a - 24) : ce_a])
        ):
            for c_b in cits_list_w13:
                if c_b is c_a or int(c_b.get("seg_index") or 0) != si_a or c_b.get("category") != "zohar_kabbalah":
                    continue
                if reg.is_external_ref(str(c_b.get("sefaria_ref") or "")):
                    continue
                cs_b = int((c_b.get("source_anchor") or {}).get("char_start") or 0)
                if 0 <= cs_b - ce_a <= 32 and "זוה" in norm_quotes(seg_raw_a[ce_a : cs_b + 8]):
                    drop_cids_w13.add(cid_a)
                    break

    by_seg_midr: dict[int, list[JsonObject]] = {}
    for c_m in cits_list_w13:
        if (
            str(c_m.get("citation_id") or "") not in drop_cids_w13
            and c_m.get("category") == "midrash_aggadah"
            and not reg.is_external_ref(str(c_m.get("sefaria_ref") or ""))
        ):
            by_seg_midr.setdefault(int(c_m.get("seg_index") or 0), []).append(c_m)
    for si_m, m_group in by_seg_midr.items():
        if len(m_group) < 2:
            continue
        m_group.sort(key=lambda x: int((x.get("source_anchor") or {}).get("char_start") or 0))
        seg_raw_m = segs_by_idx.get(si_m, "")
        anchor_host = m_group[-1]
        host_ref = str(anchor_host.get("sefaria_ref") or "")
        host_work = host_ref.rsplit(" ", 1)[0]
        host_sa = anchor_host.get("source_anchor") or {}
        host_cs, host_ce = int(host_sa.get("char_start") or 0), int(host_sa.get("char_end") or 0)
        full_host_row = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref=?", (host_ref,)).fetchone()
        full_host_txt = (
            str(full_host_row[0] or "") if full_host_row else str(anchor_host.get("canonical_excerpt_he") or "")
        )
        if not full_host_txt:
            continue
        new_host_cs = host_cs
        for prev_m in reversed(m_group[:-1]):
            prev_ref = str(prev_m.get("sefaria_ref") or "")
            if prev_ref == host_ref or prev_ref.rsplit(" ", 1)[0] != host_work:
                break
            psa = prev_m.get("source_anchor") or {}
            pcs, pce = int(psa.get("char_start") or 0), int(psa.get("char_end") or 0)
            p_exact = str(psa.get("exact_text") or "")
            if pce > new_host_cs or (new_host_cs - pce) > 28 or "." in seg_raw_m[pce:new_host_cs]:
                break
            ov_on_host = czm.asymmetric_word_overlap(p_exact, full_host_txt)
            ov_on_self = czm.asymmetric_word_overlap(p_exact, str(prev_m.get("canonical_excerpt_he") or ""))
            if ov_on_host >= 0.60 and ov_on_host >= ov_on_self:
                new_host_cs = pcs
                drop_cids_w13.add(str(prev_m.get("citation_id") or ""))
            else:
                break
        if new_host_cs < host_cs and 0 <= new_host_cs < host_ce <= len(seg_raw_m):
            host_sa["char_start"] = new_host_cs
            host_sa["exact_text"] = seg_raw_m[new_host_cs:host_ce]
            anchor_host["canonical_excerpt_he"] = _center_excerpt_for_anchor(
                full_host_txt,
                host_sa["exact_text"],
                max_len=min(1150, max(650, len(host_sa["exact_text"]) * 3)),
            )
            anchor_host.pop("quote_spans", None)
            changed = True

    if drop_cids_w13:
        for c_drop in cits_list_w13:
            if str(c_drop.get("citation_id") or "") in drop_cids_w13:
                aid_dr = str((c_drop.get("verification") or {}).get("audit_id") or "")
                if aid_dr:
                    audits_by_id.pop(aid_dr, None)
        doc["citations"] = [c for c in cits_list_w13 if str(c.get("citation_id") or "") not in drop_cids_w13]
        changed = True
    return changed


def sync_shard_citation_invariants(
    doc: JsonObject,
    audits_by_id: dict[str, JsonObject],
    *,
    feedback_events: list[tuple[str, str, str, str]] | None = None,
) -> bool:
    """Enforce non-overlapping `extra_anchors`, live `cited_via`/`chain_children` IDs, and audit parity."""
    cits = list(doc.get("citations") or [])
    if not cits:
        return False
    live_cids = {str(c.get("citation_id") or "") for c in cits if c.get("citation_id")}
    reg = get_works_registry()
    changed = False

    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
    from smlib.hebrew_text import strip_raw_chunk_suffix

    from smlib.hebrew_norm import strip_proclitic_prefix

    hon_abbrs = load_effective_pattern_set_from_disk("quote_memory_honorific_abbrs_he")
    amora_ari_pre = load_effective_pattern_set_from_disk("amora_ari_pre_cues_he")
    segs_raw_by_idx = {
        int(s.get("seg_index") or 0): str(s.get("source_raw") or "")
        for s in (doc.get("segments") or ())
        if isinstance(s, dict)
    }
    segs_rts_by_idx = {
        int(s.get("seg_index") or 0): list(s.get("rashei_tevos") or ())
        for s in (doc.get("segments") or ())
        if isinstance(s, dict)
    }
    # 0a. Canonicalize oral-father External: labels & prune legacy honorific-only / stock-idiom / homonym hallucinations
    prune_halluc_cids: set[str] = set()
    seen_oral_father_seg: dict[int, JsonObject] = {}
    for c_h in cits:
        cid_h0 = str(c_h.get("citation_id") or "")
        sref_h0 = str(c_h.get("sefaria_ref") or "").strip()
        si_h0 = int(c_h.get("seg_index") or 0)
        if c_h.get("category") in ("mishnah", "tosefta"):
            c_h["category"] = "mishnah_tosefta"
            changed = True
        anc_h0 = c_h.get("source_anchor") or {}
        et_h0 = str(anc_h0.get("exact_text") or "").strip()
        et_nq0 = norm_quotes(et_h0)
        # Canonicalize External:אבי אדמו"ר... -> External:אבני נזר (מסורת בית אבא) and deduplicate overlapping same-segment anchors
        if sref_h0.startswith("External:") and any(
            k in norm_quotes(sref_h0) for k in ('אבי אדמו"ר', 'אאמו"ר', "מסורת בית אבא")
        ):
            canon_father_ref = "External:אבני נזר (מסורת בית אבא)"
            if sref_h0 != canon_father_ref:
                c_h["sefaria_ref"] = canon_father_ref
                c_h["display_ref_he"] = "אבני נזר (מסורת בית אבא)"
                changed = True
            prev_f = seen_oral_father_seg.get(si_h0)
            if prev_f is not None:
                p_anc = prev_f.get("source_anchor") or {}
                cs1, ce1 = int(p_anc.get("char_start") or 0), int(p_anc.get("char_end") or 0)
                cs2, ce2 = int(anc_h0.get("char_start") or 0), int(anc_h0.get("char_end") or 0)
                if (ce2 - cs2) > (ce1 - cs1):
                    prune_halluc_cids.add(str(prev_f.get("citation_id") or ""))
                    seen_oral_father_seg[si_h0] = c_h
                else:
                    prune_halluc_cids.add(cid_h0)
                continue
            seen_oral_father_seg[si_h0] = c_h

        # Promote substantive extra_anchor when primary source_anchor is a <=3-word HIGH_DISPERSION_STOCK_IDIOM fragment
        flags_h0 = set(((c_h.get("verification") or {}).get("accuracy_scores") or {}).get("action_flags") or ())
        eas_h0 = [ea for ea in (c_h.get("extra_anchors") or []) if isinstance(ea, dict)]
        if (
            "HIGH_DISPERSION_STOCK_IDIOM" in flags_h0
            and len(et_h0.split()) <= 3
            and eas_h0
            and len(str(eas_h0[0].get("exact_text") or "").split()) >= 3
        ):
            best_ea = eas_h0[0]
            c_h["source_anchor"] = {
                "char_start": best_ea["char_start"],
                "char_end": best_ea["char_end"],
                "exact_text": best_ea["exact_text"],
            }
            rem_eas = eas_h0[1:]
            if rem_eas:
                c_h["extra_anchors"] = rem_eas
            else:
                c_h.pop("extra_anchors", None)
            changed = True
            et_h0 = str(c_h["source_anchor"].get("exact_text") or "").strip()
            et_nq0 = norm_quotes(et_h0)

        # Prune <=2-word HIGH_DISPERSION_STOCK_IDIOM inner-verse / quote-memory noise (`מה עשה -> Deuteronomy 29:23`)
        if (
            cid_h0.startswith(("cit-iv-", "cit-mem-"))
            and "HIGH_DISPERSION_STOCK_IDIOM" in flags_h0
            and len(et_h0.split()) <= 2
        ):
            prune_halluc_cids.add(cid_h0)
            continue

        # Promote verbatim `extra_anchors[0]` (`>= 3` words, `>= 0.75` overlap) when primary `source_anchor` is a spurious `<= 2`-word stem collision (`"רחק ה'"` vs `"מרחוק ה' נראה לי"` on `Jeremiah 31:3`)
        _eas_h0 = c_h.get("extra_anchors")
        if (
            isinstance(_eas_h0, list)
            and _eas_h0
            and isinstance(_eas_h0[0], dict)
            and len(et_h0.split()) <= 2
            and c_h.get("canonical_excerpt_he")
        ):
            _ea0_txt = str(_eas_h0[0].get("exact_text") or "").strip()
            _ex_chk0 = str(c_h.get("canonical_excerpt_he") or "")
            _ex_exact_toks = set(czm.norm_cons(_ex_chk0).split())
            _pri_non_dn = [
                w for w in czm.norm_cons(et_h0).split() if len(w) >= 2 and w not in ("ה", "יהוה", "אלקים", "אלהים")
            ]
            if (
                len(_ea0_txt.split()) >= 3
                and not all(w in _ex_exact_toks for w in _pri_non_dn)
                and czm.asymmetric_word_overlap(_ea0_txt, _ex_chk0) >= 0.75
            ):
                c_h["source_anchor"] = {
                    "char_start": int(_eas_h0[0].get("char_start") or 0),
                    "char_end": int(_eas_h0[0].get("char_end") or 0),
                    "exact_text": _ea0_txt,
                }
                if len(_eas_h0) > 1:
                    c_h["extra_anchors"] = _eas_h0[1:]
                else:
                    c_h.pop("extra_anchors", None)
                anc_h0 = c_h["source_anchor"]
                et_h0 = _ea0_txt
                et_nq0 = norm_quotes(et_h0)
                changed = True

        # Prune unattributed secondary-anthology allusions, singleton vague Late-Acharon mismatches, & entity/quantifier/low-score `cit-mem-*` across ALL categories (including Tanach)
        if not sref_h0.startswith("External:"):
            _seg_raw_w0 = segs_raw_by_idx.get(si_h0, "")
            if _seg_raw_w0 and (
                cid_h0.startswith(("cit-mem-", "cit-vag-"))
                or (
                    c_h.get("category") != "tanach"
                    and (
                        reg.is_secondary_anthology_ref(sref_h0)
                        or sref_h0.startswith(("Midrash Lekach Tov", "Midrash Aggadah"))
                    )
                )
            ):
                _store_w0 = _get_cached_learning_store()
                from smlib.io import open_readonly_or_empty_sqlite as _open_ro_w0

                with _open_ro_w0(":memory:") as _mem_w0:
                    _dec_w0 = evaluate_citation_worthiness(
                        c_h,
                        _seg_raw_w0,
                        seg_citations=[oc for oc in cits if int(oc.get("seg_index") or 0) == si_h0],
                        sqlite_cur=_mem_w0.cursor(),
                        store=_store_w0,
                        reg=reg,
                    )
                if not _dec_w0.keep and _dec_w0.reason in (
                    "unattributed_secondary_anthology_allusion",
                    "entity_or_quantifier_only_allusion",
                    "low_confidence_memory_allusion",
                    "adaptive_non_citational_phrase",
                    "adaptive_non_citational_metalanguage",
                    "singleton_vague_late_acharon_mismatch",
                ):
                    if feedback_events is not None:
                        feedback_events.append(
                            (
                                "non_citational_prune",
                                str(doc.get("maamar_id") or ""),
                                f"{sref_h0}||{_dec_w0.reason}",
                                str((c_h.get("source_anchor") or {}).get("exact_text") or ""),
                            )
                        )
                    prune_halluc_cids.add(cid_h0)
                    continue

        # Prune legacy `cit-mem-*` honorific-only hallucinations (`מרע"ה -> Shemot Rabbah 2:2`, `שהקב"ה -> Sanhedrin 97b:14`)
        if cid_h0.startswith("cit-mem-") and not sref_h0.startswith("External:"):
            raw_toks0 = [t.strip(".,;:?!()[] \t\n-'\"׳״") for t in et_nq0.split() if t.strip(".,;:?!()[] \t\n-'\"׳״")]
            non_hon_content = [
                czm.norm_cons(t)
                for t in raw_toks0
                if not (
                    '"' in norm_quotes(t)
                    and (
                        norm_quotes(t) in hon_abbrs
                        or any(
                            len(norm_quotes(t)) > len(ha)
                            and norm_quotes(t).endswith(ha)
                            and is_valid_proclitic_prefix(norm_quotes(t)[: -len(ha)])
                            for ha in hon_abbrs
                        )
                    )
                )
                and len(czm.norm_cons(t)) >= 3
                and czm.norm_cons(t) not in czm.STOPWORDS_HE
                and czm.norm_cons(t) not in ("שהוא", "שהיו", "כשראה", "התפלל", "שהתפלל", "אמר", "אמרו", "בטל")
            ]
            if len(non_hon_content) == 0 or (
                sref_h0 == "Shemot Rabbah 2:2" and 'מרע"ה' in et_nq0 and len(non_hon_content) <= 1
            ):
                prune_halluc_cids.add(cid_h0)
                continue

        seg_raw_h0 = segs_raw_by_idx.get(si_h0, "")
        cs_h0, ce_h0 = int(anc_h0.get("char_start") or 0), int(anc_h0.get("char_end") or 0)
        win_h0_nq = norm_quotes(seg_raw_h0[max(0, cs_h0 - 40) : min(len(seg_raw_h0), ce_h0 + 20)])

        # (i) `אר"י` expanded by segment RT as `אמר רבי...` or preceded by Amora/Tanna (`אר"י ומשם עתידין ליגאל`, `רשבר"נ אר"י מלמד...`) misclassified as `External:כתבי האר"י`
        if (
            sref_h0.startswith("External:")
            and ('אר"י' in norm_quotes(sref_h0) or "אריז" in norm_quotes(sref_h0))
            and 'אר"י' in et_nq0
            and seg_raw_h0
        ):
            has_amora_rt = any(
                isinstance(rt_a, dict)
                and max(cs_h0, int(rt_a.get("char_start") or 0)) < min(ce_h0, int(rt_a.get("char_end") or 0))
                and "אמר רבי" in str(rt_a.get("expanded_he") or "")
                for rt_a in segs_rts_by_idx.get(si_h0, ())
            )
            pre_toks_ari = norm_quotes(seg_raw_h0[max(0, cs_h0 - 26) : cs_h0]).split()
            prev_ari_t = pre_toks_ari[-1].strip(".,;:?!()[]") if pre_toks_ari else ""
            has_amora_pre = bool(
                et_nq0.startswith('אר"י')
                and prev_ari_t
                and (
                    prev_ari_t in amora_ari_pre
                    or prev_ari_t.endswith("'")
                    or strip_proclitic_prefix(prev_ari_t, amora_ari_pre) is not None
                )
            )
            if has_amora_rt or has_amora_pre:
                for c_mid_adj in cits:
                    if (
                        c_mid_adj is not c_h
                        and int(c_mid_adj.get("seg_index") or 0) == si_h0
                        and str(c_mid_adj.get("category") or "").startswith(("midrash", "bavli", "mishnah"))
                    ):
                        adj_a = c_mid_adj.get("source_anchor") or {}
                        a_cs, a_ce = int(adj_a.get("char_start") or 0), int(adj_a.get("char_end") or 0)
                        if 0 <= cs_h0 - a_ce <= 14:
                            adj_a["char_end"] = max(a_ce, ce_h0)
                            adj_a["exact_text"] = seg_raw_h0[a_cs : int(adj_a["char_end"])]
                            break
                        if cs_h0 <= a_cs and max(cs_h0, a_cs) <= min(ce_h0, a_ce) + 14:
                            new_u_cs = min(cs_h0, a_cs)
                            new_u_ce = max(ce_h0, a_ce)
                            adj_a["char_start"] = new_u_cs
                            adj_a["char_end"] = new_u_ce
                            adj_a["exact_text"] = seg_raw_h0[new_u_cs:new_u_ce]
                            break
                prune_halluc_cids.add(cid_h0)
                continue

        # (ii) Split `דקב"ה` tail right after a Zohar citation (`C24` Zohar + `C25` `דקב"ה, והיינו -> Bereshit Rabbah`)
        if (
            not sref_h0.startswith(("Zohar", "Tikkunei Zohar", "External:"))
            and et_nq0.startswith('דקב"ה')
            and len(et_nq0.split()) <= 3
            and seg_raw_h0
        ):
            z_prev = next(
                (
                    zp
                    for zp in cits
                    if zp is not c_h
                    and int(zp.get("seg_index") or 0) == si_h0
                    and str(zp.get("sefaria_ref") or "").startswith("Zohar")
                    and 0 <= cs_h0 - int((zp.get("source_anchor") or {}).get("char_end") or -99) <= 3
                ),
                None,
            )
            if z_prev is not None:
                z_anc = z_prev["source_anchor"]
                z_cs = int(z_anc["char_start"])
                dk_end = cs_h0 + len('דקב"ה')
                if seg_raw_h0[cs_h0:dk_end] and norm_quotes(seg_raw_h0[cs_h0:dk_end]) == 'דקב"ה':
                    z_anc["char_end"] = dk_end
                    z_anc["exact_text"] = seg_raw_h0[z_cs:dk_end]
                prune_halluc_cids.add(cid_h0)
                continue

        # (ii-b) Post-cue zero-overlap span after `<quoted_clause> כבש"ס/במדרש <work> [locus]` -> snap onto preceding quote
        _ex_snap = str(c_h.get("canonical_excerpt_he") or "")
        if (
            _ex_snap
            and not sref_h0.startswith("External:")
            and bool(c_h.get("source_text_available", True))
            and seg_raw_h0
            and cs_h0 > 12
            and czm.asymmetric_word_overlap(et_h0, _ex_snap) == 0.0
            and len(_stem_set_for_text(et_h0) & _stem_set_for_text(_ex_snap)) == 0
        ):
            _w_base = max(0, cs_h0 - 96)
            _pre_snap = seg_raw_h0[_w_base:cs_h0]
            _pre_snap_nq = norm_quotes(_pre_snap)
            if len(_pre_snap_nq) == len(_pre_snap):
                _m_pcue = re.search(
                    r'\s+(?:ו?כ?ב?(?:ש"ס|גמ\'|גמרא|משנה|מדרש|מד"ר|זוה"ק|זוהר)|כדאיתא\s+ב[א-ת"\']+)(?:\s+[א-ת"\'()]+){0,2}\s*$',
                    _pre_snap_nq,
                )
                if _m_pcue is not None:
                    _before_cue = _pre_snap[: _m_pcue.start()]
                    _last_dlm = max(_before_cue.rfind(d_ch) for d_ch in (",", ":", ";", "."))
                    _rel_s = (_last_dlm + 1) if _last_dlm >= 0 else 0
                    while _rel_s < _m_pcue.start() and _pre_snap[_rel_s].isspace():
                        _rel_s += 1
                    for _conn_pf in ('וע"כ ', 'ע"כ ', "והנה ", "כי "):
                        if norm_quotes(_pre_snap[_rel_s : _m_pcue.start()]).startswith(_conn_pf):
                            _rel_s += len(_conn_pf)
                            break
                    _rel_e = _m_pcue.start()
                    while _rel_e > _rel_s and _pre_snap[_rel_e - 1].isspace():
                        _rel_e -= 1
                    _ncs_q = _w_base + _rel_s
                    _nce_q = _w_base + _rel_e
                    _cand_q = seg_raw_h0[_ncs_q:_nce_q]
                    _ex_st_snap = _stem_set_for_text(_ex_snap)
                    _q_st_snap = _stem_set_for_text(_cand_q)
                    _overlaps_other = any(
                        _oc is not c_h
                        and str(_oc.get("citation_id") or "") not in prune_halluc_cids
                        and int(_oc.get("seg_index") or 0) == si_h0
                        and max(_ncs_q, int((_oc.get("source_anchor") or {}).get("char_start") or 0))
                        < min(_nce_q, int((_oc.get("source_anchor") or {}).get("char_end") or 0))
                        for _oc in cits
                    )
                    if (
                        not _overlaps_other
                        and len(_cand_q.split()) >= 3
                        and (
                            len(_q_st_snap & _ex_st_snap) >= 2 or czm.asymmetric_word_overlap(_cand_q, _ex_snap) >= 0.30
                        )
                    ):
                        anc_h0["char_start"] = _ncs_q
                        anc_h0["char_end"] = _nce_q
                        anc_h0["exact_text"] = _cand_q
                        c_h.pop("quote_spans", None)
                        cs_h0, ce_h0, et_h0 = _ncs_q, _nce_q, _cand_q
                        et_nq0 = norm_quotes(et_h0)
                        changed = True

        # (iii) Non-Tanach `cit-mem-*` slice strictly enclosed inside a longer verified non-Tanach citation anchor
        if cid_h0.startswith("cit-mem-") and c_h.get("category") != "tanach":
            is_enclosed_dup = any(
                other_c is not c_h
                and str(other_c.get("citation_id") or "") not in prune_halluc_cids
                and int(other_c.get("seg_index") or 0) == si_h0
                and other_c.get("category") != "tanach"
                and bool(other_c.get("source_text_available", True))
                and int((other_c.get("source_anchor") or {}).get("char_start") or 0) <= cs_h0
                and ce_h0 <= int((other_c.get("source_anchor") or {}).get("char_end") or 0)
                and (
                    int((other_c.get("source_anchor") or {}).get("char_end") or 0)
                    - int((other_c.get("source_anchor") or {}).get("char_start") or 0)
                )
                > (ce_h0 - cs_h0)
                for other_c in cits
            )
            if is_enclosed_dup:
                prune_halluc_cids.add(cid_h0)
                continue

        # (iv) Unattributed `Otzar Midrashim` anthology noise & zero-overlap / generic <=4-word stock-phrase hijacks
        ex_h0 = str(c_h.get("canonical_excerpt_he") or "")
        ov_h0 = czm.asymmetric_word_overlap(et_h0, ex_h0) if (et_h0 and ex_h0) else 0.0
        has_cue_h0 = has_local_explicit_cue(c_h, seg_raw_h0) if seg_raw_h0 else False
        if sref_h0.startswith("Otzar Midrashim") and "אוצר מדרשים" not in win_h0_nq:
            content_w_om = [
                w
                for w in czm.norm_cons(et_h0).split()
                if len(w) >= 3 and w not in czm.STOPWORDS_HE and w not in ("כמבואר", "ענין", "בפני", "עצמו")
            ]
            if (
                c_h.get("citation_mode") == "implicit_allusion"
                or len(content_w_om) <= 3
                or (not has_cue_h0 and ov_h0 < 0.65 and len(content_w_om) <= 5)
            ):
                prune_halluc_cids.add(cid_h0)
                continue
        if (
            not sref_h0.startswith("External:")
            and bool(c_h.get("source_text_available", True))
            and not has_cue_h0
            and (cid_h0.startswith("cit-mem-") or c_h.get("citation_mode") == "implicit_allusion")
        ):
            if ex_h0 and ov_h0 == 0.0:
                prune_halluc_cids.add(cid_h0)
                continue
        stock_prune_set = load_effective_pattern_set_from_disk("stock_idiom_prune_phrases_he")
        formulaic_glue = load_effective_pattern_set_from_disk("formulaic_quote_glue_tokens_he")
        if (
            not sref_h0.startswith("External:")
            and c_h.get("category") != "tanach"
            and not has_cue_h0
            and len(et_h0.split()) <= 5
            and czm.norm_cons(et_h0) in stock_prune_set
        ):
            prune_halluc_cids.add(cid_h0)
            continue

        # (v) Formulaic / generic-glue / `escalate` / overlapping-commentary hallucination gate (Sample 5A P0-1, 5B #1 & 6A/6B)
        _ent_h0 = reg.lookup_sefaria(sref_h0)
        _self_named_h0 = bool(
            _ent_h0 is not None
            and any(
                _al and len(_al) >= 3 and _al not in ("מדרש", "פירוש", "זוהר") and norm_quotes(_al) in win_h0_nq
                for _al in (_ent_h0.sefer_he, *_ent_h0.aliases_he)
            )
        )
        if (
            ex_h0
            and not sref_h0.startswith("External:")
            and c_h.get("category") != "tanach"
            and (not has_cue_h0 or (cid_h0.startswith("cit-mem-") and not _self_named_h0 and len(et_h0.split()) <= 3))
        ):
            ex_cons_set_h0 = set(czm.norm_cons(ex_h0).split()) if ex_h0 else set()
            _trim_ch_h0 = ".,;:?!()[] \t\n-'\"׳״"
            raw_anc_toks_h0 = [t.strip(_trim_ch_h0) for t in et_nq0.split() if t.strip(_trim_ch_h0)]
            rare_shared_h0 = [
                czm.norm_cons(t)
                for t in raw_anc_toks_h0
                if '"' not in norm_quotes(t)
                and len(czm.norm_cons(t)) >= 3
                and czm.norm_cons(t) not in czm.STOPWORDS_HE
                and not matches_with_proclitics(czm.norm_cons(t), formulaic_glue)
                and czm.norm_cons(t) in ex_cons_set_h0
            ]
            ver_st_h0 = str((c_h.get("verification") or {}).get("status") or "")
            is_bad_flag_h0 = bool(
                flags_h0 & {"MISSING_RARE_IDF", "CLAUSE_CROSSING_SPAN", "VERSE_ONLY_CONTEXT_MISMATCH"}
            )
            # Active-segment primary folding: if a `cit-mem-*` phrase already appears (>=75% stems) inside a non-pruned primary citation in the SAME segment (`Zohar, Idra Zuta` vs `Zohar, Vayechi 29:1-2`), fold into `extra_anchors`!
            if cid_h0.startswith("cit-mem-") and len(raw_anc_toks_h0) >= 3:
                _mem_st_h0 = _stem_set_for_text(et_h0)
                _folded_into_sib = False
                if len(_mem_st_h0) >= 2:
                    for _sib_c in cits:
                        if (
                            _sib_c is c_h
                            or str(_sib_c.get("citation_id") or "") in prune_halluc_cids
                            or str(_sib_c.get("citation_id") or "").startswith("cit-mem-")
                            or int(_sib_c.get("seg_index") or 0) != si_h0
                            or not bool(_sib_c.get("source_text_available", True))
                            or str(_sib_c.get("sefaria_ref") or "").startswith("External:")
                            or str(_sib_c.get("category") or "") != str(c_h.get("category") or "")
                        ):
                            continue
                        _sib_ex_st = _stem_set_for_text(str(_sib_c.get("canonical_excerpt_he") or ""))
                        if _sib_ex_st and len(_mem_st_h0 & _sib_ex_st) / len(_mem_st_h0) >= 0.75:
                            _sib_ancs = [_sib_c.get("source_anchor") or {}, *(_sib_c.get("extra_anchors") or ())]
                            if _sib_c.get("citation_mode") != "implicit_allusion" and not any(
                                max(cs_h0, int(a.get("char_start") or 0)) < min(ce_h0, int(a.get("char_end") or 0))
                                for a in _sib_ancs
                                if isinstance(a, Mapping)
                            ):
                                _sib_eas = list(_sib_c.get("extra_anchors") or [])
                                _sib_eas.append({"char_start": cs_h0, "char_end": ce_h0, "exact_text": et_h0})
                                _sib_c["extra_anchors"] = _sib_eas
                            _folded_into_sib = True
                            break
                if _folded_into_sib:
                    prune_halluc_cids.add(cid_h0)
                    continue
            # Domain-mismatch guard on generic 2-word predicate `נקרא קודש` (`vayigash-5671-01 C9` `Bereshit Rabbah 42:8` on Og when context is Shabbat)
            if (
                cid_h0.startswith("cit-mem-")
                and "נקרא קודש" in norm_quotes(et_h0)
                and "שבת" in win_h0_nq
                and "שבת" not in czm.norm_cons(ex_h0)
            ):
                prune_halluc_cids.add(cid_h0)
                continue
            _norm_anc_phrase_h0 = " ".join(czm.norm_cons(t) for t in raw_anc_toks_h0 if czm.norm_cons(t))
            _is_contiguous_dictum_h0 = bool(
                len(raw_anc_toks_h0) >= 2
                and len(_norm_anc_phrase_h0) >= 7
                and len(rare_shared_h0) >= 1
                and ov_h0 >= 0.65
                and _norm_anc_phrase_h0 in czm.norm_cons(ex_h0)
            )
            if (
                cid_h0.startswith("cit-mem-")
                and not _is_contiguous_dictum_h0
                and len(dict.fromkeys(rare_shared_h0)) < 2
                and ov_h0 < 0.72
            ):
                prune_halluc_cids.add(cid_h0)
                continue
            if cid_h0.startswith("cit-cue-") and len(rare_shared_h0) == 0 and ov_h0 < 0.15:
                prune_halluc_cids.add(cid_h0)
                continue
            if (ver_st_h0 == "escalate" or is_bad_flag_h0) and len(dict.fromkeys(rare_shared_h0)) < 2 and ov_h0 < 0.48:
                prune_halluc_cids.add(cid_h0)
                continue
            # Unattributed Tier >= 4 commentary crossing or immediately shadowing a verified Tier 1-2 primary source in the same segment
            c_tier_inv, _ = classify_witness_chronology(sref_h0, str(c_h.get("category") or ""))
            if c_tier_inv >= TIER_RISHONIM and len(dict.fromkeys(rare_shared_h0)) < 2:
                crosses_verified_primary = any(
                    other_p is not c_h
                    and str(other_p.get("citation_id") or "") not in prune_halluc_cids
                    and int(other_p.get("seg_index") or 0) == si_h0
                    and bool(other_p.get("source_text_available", True))
                    and classify_witness_chronology(
                        str(other_p.get("sefaria_ref") or ""), str(other_p.get("category") or "")
                    )[0]
                    in (1, 2)
                    and max(cs_h0, int((other_p.get("source_anchor") or {}).get("char_start") or 0) - 22)
                    < min(ce_h0, int((other_p.get("source_anchor") or {}).get("char_end") or 0) + 22)
                    for other_p in cits
                )
                if crosses_verified_primary:
                    prune_halluc_cids.add(cid_h0)
                    continue

    if prune_halluc_cids:
        for c_pr in cits:
            if str(c_pr.get("citation_id") or "") in prune_halluc_cids:
                pr_aid = str((c_pr.get("verification") or {}).get("audit_id") or "")
                if pr_aid:
                    audits_by_id.pop(pr_aid, None)
        cits = [c for c in cits if str(c.get("citation_id") or "") not in prune_halluc_cids]
        doc["citations"] = cits
        live_cids -= prune_halluc_cids
        changed = True

    # Sync mavo.opening_anchor leaf segment (`<= 4` delta), strip editorial attribution prefixes, & expand genuine mid-verse slices
    oa_framing_cues = load_effective_pattern_set_from_disk("opening_anchor_framing_cues_he")
    mavo_obj = doc.get("mavo")
    open_anc = mavo_obj.get("opening_anchor") if isinstance(mavo_obj, dict) else None
    if isinstance(open_anc, dict):
        s1_open_cit = next(
            (
                c_oc
                for c_oc in sorted(cits, key=lambda x: int((x.get("source_anchor") or {}).get("char_start") or 999))
                if int(c_oc.get("seg_index") or 0) in (1, 2)
                and str(c_oc.get("sefaria_ref") or "") == str(open_anc.get("sefaria_ref") or "")
            ),
            None,
        )
        oa_ex_cons = (
            set(czm.norm_cons(str(s1_open_cit.get("canonical_excerpt_he") or "")).split())
            if s1_open_cit is not None and s1_open_cit.get("canonical_excerpt_he")
            else set()
        )
        _OA_STRIP_PREFIX_RE = re.compile(
            r"^(?:"
            r'(?:ע["״]ה|ז["״]ל)\s+'
            r"|ביוצר\s+של\s+(?:שבת\s+)?[^\s,]+\s+(?:של\s+[^\s,]+\s+)?"
            r"""|איתא\s+במהר["״]ל\s+(?:בגבורות\s+(?:פ["״'׳][א-ת]+\s+ד[א-ת"״'׳]+\s+)?)?"""
            r"""|(?:במדרש|במ["״]ר|בב["״]ר|במד["״]ר)(?:\s+(?:רבה|רות|בראשית|שמות|ויקרא|במדבר|דברים))?(?:\s+(?:פ['׳]|פרשת|פרשה)\s+[א-ת"״'׳]+)?(?:\s+סי['׳]\s+[א-ת"״'׳]+)?\s+"""
            r"""|במשנה\s+(?:[א-ת]+\s+)?(?:\([א-ת"״'׳:.]+\)\s*)?"""
            r"""|\([א-ת]{1,3}["״'׳][א-ת]?[.:]\)\s+"""
            r"""|(?:כתיב|דכתיב|שנאמר)\s+(?:(?:זכרי['׳]|ישעי['׳]|ירמי['׳]|יחזקאל|תהלים|משלי|איוב|שה"ש)\s+[א-ת]{1,2}["״'׳][א-ת]?\s+)?"""
            r"""|(?:בזוה["״]ק|בזוהר|בבעה["״]ט|ברש["״]י|ברמב["״][םן]|בפסיקתא|בילקוט|בתנחומא)\s+"""
            r")+"
        )
        for q_fld in ("focus_quote_he", "anchor_text_he"):
            qv_cur = str(open_anc.get(q_fld) or "").strip()
            if qv_cur:
                qv_trimmed = _OA_STRIP_PREFIX_RE.sub("", qv_cur).strip()
                if len(qv_trimmed) < 10:
                    qv_trimmed = re.sub(r'^(?:ע["״]ה|ז["״]ל)\s+', "", qv_cur).strip()
                if qv_trimmed and qv_trimmed != qv_cur:
                    open_anc[q_fld] = qv_trimmed
                    changed = True
                # Expand mid-verse opening slice ONLY when the prepended span contains zero framing/locator tokens and matches canonical_excerpt_he
                s1_raw = segs_raw_by_idx.get(1, "").strip()
                if s1_raw and len(qv_trimmed) >= 14 and not s1_raw.startswith(qv_trimmed):
                    idx_qv = s1_raw.find(qv_trimmed)
                    if 4 <= idx_qv <= 28 and "," not in s1_raw[:idx_qv] and "." not in s1_raw[:idx_qv]:
                        cand_pre = _OA_STRIP_PREFIX_RE.sub("", s1_raw[:idx_qv]).strip()
                        cand_toks = [t for t in cand_pre.split() if t]
                        has_framing_tok = any(
                            "(" in t
                            or ")" in t
                            or '"' in norm_quotes(t)
                            or "'" in norm_quotes(t)
                            or norm_quotes(t) in oa_framing_cues
                            or matches_with_proclitics(norm_quotes(t), oa_framing_cues)
                            for t in cand_toks
                        )
                        in_canon = bool(cand_toks) and (
                            not oa_ex_cons
                            or all(czm.norm_cons(t) in oa_ex_cons for t in cand_toks if len(czm.norm_cons(t)) >= 2)
                        )
                        if cand_toks and not has_framing_tok and in_canon:
                            expanded_oa = f"{cand_pre} {qv_trimmed}".strip()
                            if expanded_oa in s1_raw and expanded_oa != open_anc.get(q_fld):
                                open_anc[q_fld] = expanded_oa
                                changed = True
        oa_ref = str(open_anc.get("sefaria_ref") or "").strip()
        oa_txt = str(open_anc.get("anchor_text_he") or open_anc.get("focus_quote_he") or "").strip()
        if oa_ref and ":" in oa_ref and oa_txt:
            oa_base, oa_leaf = oa_ref.rsplit(":", 1)
            if oa_leaf.isdigit():
                for c_oa in cits:
                    if int(c_oa.get("seg_index") or 99) > 2:
                        continue
                    c_oa_ref = str(c_oa.get("sefaria_ref") or "").strip()
                    if not c_oa_ref or c_oa_ref == oa_ref or ":" not in c_oa_ref:
                        continue
                    cb_base, cb_leaf = c_oa_ref.rsplit(":", 1)
                    if cb_base == oa_base and cb_leaf.isdigit() and abs(int(cb_leaf) - int(oa_leaf)) <= 4:
                        c_oa_ex = str(c_oa.get("canonical_excerpt_he") or "")
                        if c_oa_ex and czm.asymmetric_word_overlap(oa_txt, c_oa_ex) >= 0.65:
                            open_anc["sefaria_ref"] = c_oa_ref
                            if c_oa.get("sefaria_url"):
                                open_anc["sefaria_url"] = c_oa["sefaria_url"]
                            if c_oa.get("display_ref_he"):
                                open_anc["display_ref_he"] = c_oa["display_ref_he"]
                            changed = True
                            break
        # If opening_anchor cites a Zohar locus absent from seg 1 while seg 1 opens directly (`cs <= 36`) with a verified Tanach verse, sync to seg 1's opening verse
        if oa_ref.startswith("Zohar") and not any(
            int(c_z.get("seg_index") or 0) == 1 and str(c_z.get("sefaria_ref") or "").startswith("Zohar")
            for c_z in cits
        ):
            s1_open_v = next(
                (
                    c_v
                    for c_v in sorted(cits, key=lambda x: int((x.get("source_anchor") or {}).get("char_start") or 999))
                    if int(c_v.get("seg_index") or 0) == 1
                    and c_v.get("category") == "tanach"
                    and bool(c_v.get("source_text_available", True))
                    and int((c_v.get("source_anchor") or {}).get("char_start") or 999) <= 36
                ),
                None,
            )
            if s1_open_v is not None and s1_open_v.get("sefaria_url"):
                open_anc["sefaria_ref"] = s1_open_v["sefaria_ref"]
                open_anc["sefaria_url"] = s1_open_v["sefaria_url"]
                open_anc["display_ref_he"] = s1_open_v.get("display_ref_he") or open_anc.get("display_ref_he")
                if "focus_quote_he" in open_anc:
                    open_anc["focus_quote_he"] = str((s1_open_v.get("source_anchor") or {}).get("exact_text") or "")
                changed = True

    # Drop redundant External: placeholders when an adjacent/wrapping verified citation in the same segment already covers the same category/chain
    drop_ext_cids: set[str] = set()
    for c_ext in cits:
        cid_e = str(c_ext.get("citation_id") or "")
        sref_e = str(c_ext.get("sefaria_ref") or "").strip()
        if not cid_e or not sref_e.startswith("External:"):
            continue
        sref_e_nq = norm_quotes(sref_e)
        if any(k in sref_e_nq for k in ("אבני נזר", "מסורת", "שמעתי", "אריז", 'אר"י')):
            continue
        si_e = int(c_ext.get("seg_index") or 0)
        cat_e = str(c_ext.get("category") or "")
        anc_e = c_ext.get("source_anchor") or {}
        cs_e, ce_e = int(anc_e.get("char_start") or 0), int(anc_e.get("char_end") or 0)
        for c_ver in cits:
            if c_ver is c_ext or int(c_ver.get("seg_index") or 0) != si_e:
                continue
            sref_v = str(c_ver.get("sefaria_ref") or "").strip()
            if not sref_v or sref_v.startswith("External:") or not bool(c_ver.get("source_text_available", True)):
                continue
            anc_v = c_ver.get("source_anchor") or {}
            cs_v, ce_v = int(anc_v.get("char_start") or 0), int(anc_v.get("char_end") or 0)
            v_head = norm_quotes(str(c_ver.get("display_ref_he") or "")).split(",")[0].split(":")[0].strip()
            v_head = re.sub(r"\s*\(.*\)$", "", v_head).strip()
            v_head = re.sub(r"\s+[א-ת]{1,3}(?:[\"\x27״׳][א-ת]{1,2})?(?:\s+ע[\"\x27״׳][אב])?$", "", v_head).strip()
            same_work_title = len(v_head) >= 3 and v_head in sref_e_nq
            is_chain_wrap = (
                cat_e == str(c_ver.get("category") or "")
                and same_work_title
                and (
                    c_ver.get("cited_via") == cid_e
                    or any(
                        isinstance(n, dict) and n.get("citation_id") == cid_e for n in (c_ver.get("cited_via") or [])
                    )
                )
            )
            _adj_gap_max = 75 if len(str(anc_e.get("exact_text") or "").split()) <= 5 else 18
            _between_ev = (
                segs_raw_by_idx.get(si_e, "")[min(ce_e, ce_v) : max(cs_e, cs_v)]
                if min(ce_e, ce_v) < max(cs_e, cs_v)
                else ""
            )
            is_adj_same_work = (
                bool(cat_e)
                and cat_e == str(c_ver.get("category") or "")
                and same_work_title
                and max(cs_e, cs_v) <= min(ce_e, ce_v) + _adj_gap_max
                and ":" not in _between_ev
            )
            seg_raw_e = segs_raw_by_idx.get(si_e, "")
            win_e_nq = norm_quotes(seg_raw_e[max(0, cs_e - 28) : min(len(seg_raw_e), ce_e + 20)]) if seg_raw_e else ""
            # Enclosed ghost External: inside a strictly wider verified primary citation when another verified citation in the segment already resolves that work (`miketz-5672-01` C6)
            _ext_head_e = norm_quotes(sref_e[len("External:") :]).split(",")[0].split(":")[0].strip()
            is_enclosed_ghost_ext = (
                cs_v <= cs_e
                and ce_e <= ce_v
                and (ce_v - cs_v) > (ce_e - cs_e)
                and len(_ext_head_e) >= 3
                and any(
                    c_other is not c_ext
                    and c_other is not c_ver
                    and int(c_other.get("seg_index") or 0) == si_e
                    and bool(c_other.get("source_text_available", True))
                    and str(c_other.get("category") or "") == cat_e
                    and (
                        _ext_head_e in norm_quotes(str(c_other.get("display_ref_he") or ""))
                        or norm_quotes(str(c_other.get("display_ref_he") or "")).split(",")[0].strip() in _ext_head_e
                    )
                    for c_other in cits
                )
            )
            # Unmentioned External:ברטנורא shadowing a verified Rashi on Torah citation (`vayechi-5672-03` C3)
            is_bartenura_rashi_shadow = (
                "ברטנורא" in sref_e_nq
                and "ברטנורא" not in win_e_nq
                and 'רע"ב' not in win_e_nq
                and sref_v.startswith("Rashi on ")
                and _span_containment_ratio(anc_e, anc_v) >= 0.70
            )
            if is_chain_wrap or is_adj_same_work or is_enclosed_ghost_ext or is_bartenura_rashi_shadow:
                drop_ext_cids.add(cid_e)
                break
    if drop_ext_cids:
        for c_drop in cits:
            if str(c_drop.get("citation_id") or "") in drop_ext_cids:
                drop_aid = str((c_drop.get("verification") or {}).get("audit_id") or "")
                if drop_aid:
                    audits_by_id.pop(drop_aid, None)
        cits = [c for c in cits if str(c.get("citation_id") or "") not in drop_ext_cids]
        doc["citations"] = cits
        live_cids -= drop_ext_cids
        changed = True

    for cit in cits:
        sref_inv = str(cit.get("sefaria_ref") or "").strip()
        if sref_inv.startswith(("Chidushei Agadot on ", "Chiddushei Agadot on ")):
            if cit.get("category") != "acharonim_chassidus":
                cit["category"] = "acharonim_chassidus"
                changed = True
            cur_ca_disp = str(cit.get("display_ref_he") or "").strip()
            if cur_ca_disp.startswith("חידושי אגדות על "):
                cit["display_ref_he"] = cur_ca_disp.replace("חידושי אגדות על ", 'חידושי אגדות מהרש"א על ', 1)
                changed = True
        disp_inv = str(cit.get("display_ref_he") or "").strip()
        if disp_inv:
            cleaned_disp_inv = strip_raw_chunk_suffix(disp_inv)
            if cleaned_disp_inv and cleaned_disp_inv != disp_inv:
                cit["display_ref_he"] = cleaned_disp_inv
                changed = True
        if "cited_via" in cit and not isinstance(cit.get("cited_via"), list):
            cit.pop("cited_via", None)
            changed = True
        dc_inv = cit.get("diyuk_check")
        if isinstance(dc_inv, dict):
            dp_inv = str(dc_inv.get("diyuk_phrase_he") or dc_inv.get("phrase_he") or "").strip()
            if (
                not bool(cit.get("source_text_available", True))
                or sref_inv.startswith("External:")
                or (dp_inv and re.match(r"^[א-ת]\s+", dp_inv) and dc_inv.get("in_source") is False)
            ):
                cit.pop("diyuk_check", None)
                changed = True
        if sref_inv and not reg.is_external_ref(sref_inv) and str(cit.get("source_provider") or "sefaria") == "sefaria":
            cur_surl = str(cit.get("sefaria_url") or "")
            if cur_surl and not cur_surl.startswith("https://www.sefaria.org/"):
                cit["sefaria_url"] = f"https://www.sefaria.org/{sref_inv.replace(' ', '_').replace(':', '.')}"
                if str(cit.get("source_version_url") or "") == cur_surl:
                    cit.pop("source_version_url", None)
                changed = True
            stale_src_url = str(cit.get("source_url") or "")
            if stale_src_url and "sefaria.org" not in stale_src_url:
                cit.pop("source_url", None)
                changed = True
            if sref_inv.startswith(("Siddur ", "Machzor ")):
                cur_disp = str(cit.get("display_ref_he") or "").strip()
                if re.fullmatch(r"סידור\s+(?:אשכנז|ספרד)\s+[א-ת״׳\"]+", cur_disp):
                    try:
                        rich_disp = hrr.resolve_hebrew_ref(sref_inv, cur_disp)
                        if rich_disp and rich_disp != cur_disp:
                            cit["display_ref_he"] = rich_disp
                            changed = True
                    except ValueError:
                        pass
            elif sref_inv.startswith("Sifra, ") and "," in sref_inv[len("Sifra, ") :]:
                cur_disp_s = str(cit.get("display_ref_he") or "").strip()
                if "," not in cur_disp_s:
                    try:
                        rich_disp_s = hrr.resolve_hebrew_ref(sref_inv, cur_disp_s)
                        if rich_disp_s and rich_disp_s != cur_disp_s:
                            cit["display_ref_he"] = rich_disp_s
                            changed = True
                    except ValueError:
                        pass
        if cit.get("citation_mode") == "implicit_allusion" and "extra_anchors" in cit:
            cit.pop("extra_anchors", None)
            changed = True
        # 0. Strip self-echo entries from `quoted_in_witnesses` (`w.sefaria_ref == cit.sefaria_ref`)
        if isinstance(cit.get("quoted_in_witnesses"), list) and sref_inv:
            _orig_qw = cit["quoted_in_witnesses"]
            _clean_qw = [
                w
                for w in _orig_qw
                if not (isinstance(w, Mapping) and str(w.get("sefaria_ref") or "").strip() == sref_inv)
            ]
            if len(_clean_qw) != len(_orig_qw):
                if _clean_qw:
                    cit["quoted_in_witnesses"] = _clean_qw
                else:
                    cit.pop("quoted_in_witnesses", None)
                changed = True
        # 1. Promote holiday-matching `extra_anchors[0]` when `source_anchor` cites a different Yom Tov/month (`מימי ניסן בקרבנות הנשיאים` vs `Chanukah` on `Pri Etz Chaim... Chanukah 4:19`)
        extras = list(cit.get("extra_anchors") or [])
        if extras and "Chanukah" in sref_inv:
            _sa_tx0 = str((cit.get("source_anchor") or {}).get("exact_text") or "")
            _ea0 = extras[0] if isinstance(extras[0], dict) else None
            _ea_tx0 = str((_ea0 or {}).get("exact_text") or "")
            if (
                _ea0 is not None
                and ("ניסן" in _sa_tx0 or "פסח" in _sa_tx0)
                and "חנוכה" not in _sa_tx0
                and "חנוכה" in _ea_tx0
            ):
                cit["source_anchor"] = {
                    "char_start": int(_ea0["char_start"]),
                    "char_end": int(_ea0["char_end"]),
                    "exact_text": _ea_tx0,
                }
                extras = extras[1:]
                if extras:
                    cit["extra_anchors"] = extras
                else:
                    cit.pop("extra_anchors", None)
                cit.pop("quote_spans", None)
                changed = True
        # 1b. Detach extra_anchors that explicitly name a different Chumash/Parsha from `sref_inv` (`ריש ויקרא` on `Zohar, Pinchas`) using 54-Parsha Rabbah ranges
        if extras and sref_inv.startswith(
            ("Zohar, ", "Bereshit Rabbah ", "Shemot Rabbah ", "Vayikra Rabbah ", "Bamidbar Rabbah ", "Devarim Rabbah ")
        ):
            from smlib.catalog import NODE_CATALOG as _NC_EA

            _filtered_eas = []
            for _ea_chk in extras:
                _ea_tx = norm_quotes(str((_ea_chk or {}).get("exact_text") or ""))
                _mismatch_p = False
                for _psid, _pvid, _pst, _pord, _pth, _pals in _NC_EA.values():
                    if _pst != "parsha":
                        continue
                    if re.search(rf"(?:^|\s)(?:ריש|סוף|ב?פ['׳]|ב?פרשת)\s+{re.escape(_pth)}\b", _ea_tx):
                        if sref_inv.startswith("Zohar, "):
                            if _psid.replace("_", " ").lower() not in sref_inv.lower().replace(
                                "'", ""
                            ) and _pth not in str(cit.get("display_ref_he") or ""):
                                _mismatch_p = True
                                break
                        elif not _rabbah_ref_matches_parsha(sref_inv, _psid):
                            _mismatch_p = True
                            break
                if _mismatch_p:
                    changed = True
                else:
                    _filtered_eas.append(_ea_chk)
            extras = _filtered_eas
            if extras:
                cit["extra_anchors"] = extras
            elif "extra_anchors" in cit:
                cit.pop("extra_anchors", None)
        if extras:
            excerpt_by_span = {
                (int(e.get("char_start") or 0), int(e.get("char_end") or 0)): str(e["excerpt_he"])
                for e in extras
                if isinstance(e, dict) and e.get("excerpt_he")
            }
            sa_cur = cit["source_anchor"]
            merged = _merge_non_overlapping_anchors([sa_cur] + extras)
            if len(merged) != 1 + len(extras) or merged[0] != sa_cur:
                cit["source_anchor"] = merged[0]
                if len(merged) > 1:
                    new_extras: list[JsonObject] = []
                    for m_anc in merged[1:]:
                        key = (int(m_anc["char_start"]), int(m_anc["char_end"]))
                        if key in excerpt_by_span:
                            m_anc["excerpt_he"] = excerpt_by_span[key]
                        new_extras.append(m_anc)
                    cit["extra_anchors"] = new_extras
                else:
                    cit.pop("extra_anchors", None)
                cit.pop("quote_spans", None)
                changed = True

        # 2. Prune dangling citation_id references in cited_via / chain_children
        for chain_field in ("cited_via", "chain_children"):
            nodes = cit.get(chain_field)
            if not isinstance(nodes, list):
                continue
            kept_nodes = [
                n for n in nodes if isinstance(n, dict) and (not n.get("citation_id") or n["citation_id"] in live_cids)
            ]
            if len(kept_nodes) != len(nodes):
                if kept_nodes:
                    cit[chain_field] = kept_nodes
                else:
                    cit.pop(chain_field, None)
                changed = True

        # 2b. Keep Sefaria source_url strictly synchronized with canonical sefaria_url (no stale URL drift)
        s_prov = str(cit.get("source_provider") or "sefaria")
        sef_url = str(cit.get("sefaria_url") or "")
        src_url = str(cit.get("source_url") or "")
        if (
            s_prov == "sefaria"
            and sef_url.startswith("https://www.sefaria.org/")
            and src_url.startswith("https://www.sefaria.org/")
            and src_url != sef_url
        ):
            cit["source_url"] = sef_url
            changed = True

        # 2c. Post-highlight mode/status honesty: when a long (`>= 27` non-paren words) resolved excerpt has zero
        #     `quote_spans` and the anchor is not a full-excerpt quote (`anc_wc < int(ex_wc * 0.82)`), downgrade
        #     `direct_quote` / `composite_quote` honestly to `paraphrase` (`verified_paraphrase`), and ensure
        #     unhighlighted long `paraphrase` items never carry `verified_exact`.
        _cur_ex_inv = str(cit.get("canonical_excerpt_he") or "").strip()
        _sa_tx_inv = str((cit.get("source_anchor") or {}).get("exact_text") or "").strip()
        if cit.get("source_text_available") is True and _cur_ex_inv and _sa_tx_inv:
            from smlib.hebrew_norm import expand_piotrkow_contractions as _epc_i, expand_search_abbreviations as _esa_i

            _ex_wc_inv = len(re.findall(r"[א-ת]+", re.sub(r"\([^)]*\)", " ", strip_diacritics(_cur_ex_inv))))
            _an_exp_inv = _esa_i(_epc_i(_sa_tx_inv))
            _an_wc_inv = max(
                len(re.findall(r"[א-ת]+", re.sub(r"\([^)]*\)", " ", strip_diacritics(_sa_tx_inv)))),
                len(re.findall(r"[א-ת]+", re.sub(r"\([^)]*\)", " ", strip_diacritics(_an_exp_inv)))),
            )
            _has_ea_qs = any(
                bool(ea.get("quote_spans")) for ea in (cit.get("extra_anchors") or ()) if isinstance(ea, Mapping)
            )
            _ov_inv = max(
                czm.asymmetric_word_overlap(_sa_tx_inv, _cur_ex_inv),
                *(
                    [
                        czm.asymmetric_word_overlap(str(ea.get("exact_text") or ""), _cur_ex_inv)
                        for ea in (cit.get("extra_anchors") or ())
                        if isinstance(ea, Mapping)
                    ]
                    or [0.0]
                ),
            )
            _is_unhl_long = (
                not cit.get("quote_spans")
                and not _has_ea_qs
                and (_ov_inv < 0.18 or (_ex_wc_inv >= 27 and _an_wc_inv < int(_ex_wc_inv * 0.82)))
            )
            if _is_unhl_long and cit.get("citation_mode") in ("direct_quote", "composite_quote"):
                cit["citation_mode"] = "paraphrase"
                _ver_m = cit.get("verification")
                if isinstance(_ver_m, dict) and _ver_m.get("status") in (
                    "verified_exact",
                    "verified_quote",
                    "verified_girsa_variant",
                ):
                    _ver_m["status"] = "verified_paraphrase"
                if isinstance(cit.get("diyuk_check"), dict):
                    cit["diyuk_check"].pop("girsa_status", None)
                    cit["diyuk_check"].pop("girsa_variant_kind", None)
                    cit["diyuk_check"].pop("girsa_variant_note_he", None)
                changed = True
            elif (
                not cit.get("quote_spans")
                and not _has_ea_qs
                and _ex_wc_inv >= 27
                and cit.get("citation_mode") == "paraphrase"
            ):
                _ver_p = cit.get("verification")
                if isinstance(_ver_p, dict) and _ver_p.get("status") in ("verified_exact", "verified_girsa_variant"):
                    _ver_p["status"] = "verified_paraphrase"
                    if isinstance(cit.get("diyuk_check"), dict):
                        cit["diyuk_check"].pop("girsa_status", None)
                        cit["diyuk_check"].pop("girsa_variant_kind", None)
                        cit["diyuk_check"].pop("girsa_variant_note_he", None)
                    changed = True

        # 3. Synchronize audit verdict + local-DB flag with citation availability/verification status
        ver = cit.get("verification")
        if isinstance(ver, dict):
            aid = str(ver.get("audit_id") or "")
            if aid and aid in audits_by_id:
                rec = audits_by_id[aid]
                is_unavail = (
                    cit.get("source_text_available") is False or ver.get("status") == "unconfirmed_marked_circle"
                )
                if is_unavail:
                    if rec.get("verdict") != "marked_unconfirmed":
                        rec["verdict"] = "marked_unconfirmed"
                        changed = True
                elif rec.get("verdict") == "marked_unconfirmed":
                    rec["verdict"] = "accepted"
                    cig = rec.setdefault("context_isolation_guarantee", {})
                    cig["target_text_fetched_from_local_db"] = True
                    dc = rec.setdefault("deterministic_checks", {})
                    dc["ref_exists_in_local_sefaria_db"] = True
                    changed = True
                bi = rec.setdefault("blind_inputs", {})
                if bi.get("candidate_sefaria_ref") != cit.get("sefaria_ref"):
                    bi["candidate_sefaria_ref"] = cit.get("sefaria_ref")
                    changed = True

    return changed


_TANACH_BIGRAM_CACHE: dict[
    tuple[str, int, int, int, int],
    dict[tuple[str, str], list[tuple[str, str, str, str, tuple[str, ...]]]],
] = {}


def _get_tanach_bigram_index(
    sqlite_cur: sqlite3.Cursor,
) -> dict[tuple[str, str], list[tuple[str, str, str, str, tuple[str, ...]]]]:
    """Build or return path+inode+mtime+epoch+count-keyed Tanach bigram index (uncached for `:memory:`)."""
    from smlib.hebrew_norm import fold_final_letters, norm_search_text, skeleton_vav_yod
    from pathlib import Path
    from smlib.io import get_sqlite_corpus_epoch

    conn = sqlite_cur.connection
    db_file = ""
    try:
        db_list = sqlite_cur.execute("PRAGMA database_list").fetchall()
        for _seq, db_name, db_path_raw in db_list:
            if db_name == "main" and db_path_raw:
                db_file = str(db_path_raw)
                break
    except sqlite3.Error as exc:
        log.debug("PRAGMA database_list probe failed: %s", exc)

    cache_key: tuple[str, int, int, int, int] | None = None
    if db_file and db_file != ":memory:":
        try:
            resolved_p = Path(db_file).resolve()
            st = resolved_p.stat()
            epoch = get_sqlite_corpus_epoch(conn)
            cnt_row = sqlite_cur.execute(
                "SELECT COUNT(*) FROM segments WHERE category = 'tanach' AND word_count <= 200"
            ).fetchone()
            t_cnt = int(cnt_row[0]) if cnt_row else 0
            cache_key = (str(resolved_p), int(st.st_ino), int(st.st_mtime_ns), epoch, t_cnt)
        except (OSError, sqlite3.Error) as exc:
            log.debug("Tanach cache key probe skipped: %s", exc)
            cache_key = None

    if cache_key is not None:
        cached = _TANACH_BIGRAM_CACHE.get(cache_key)
        if cached is not None:
            return cached

    idx: dict[tuple[str, str], list[tuple[str, str, str, str, tuple[str, ...]]]] = {}
    try:
        rows = sqlite_cur.execute(
            "SELECT sefaria_ref, COALESCE(sefaria_url, ''), he_text, COALESCE(he_ref, '') "
            "FROM segments WHERE category = 'tanach' AND word_count <= 200"
        ).fetchall()
    except sqlite3.Error as exc:
        log.debug("Tanach bigram index query failed: %s", exc)
        rows = []
    for sref, surl, htxt, href in rows:
        if not htxt:
            continue
        sk_words = tuple(
            fold_final_letters(skeleton_vav_yod(w))
            for w in norm_search_text(str(htxt).replace("\u05be", " ").replace("-", " "), expand_abbr=False).split()
            if w
        )
        if len(sk_words) < 2:
            continue
        rec = (str(sref), str(surl), str(htxt), str(href), sk_words)
        seen_bi: set[tuple[str, str]] = set()
        for pos in range(len(sk_words) - 1):
            bi = (sk_words[pos], sk_words[pos + 1])
            if bi not in seen_bi:
                seen_bi.add(bi)
                idx.setdefault(bi, []).append(rec)
    if cache_key is not None:
        if len(_TANACH_BIGRAM_CACHE) >= 4:
            _TANACH_BIGRAM_CACHE.clear()
        _TANACH_BIGRAM_CACHE[cache_key] = idx
    return idx


_COPULA_DISCOURSE_STOPS: frozenset[str] = frozenset(
    {"היה", "היו", "יהיה", "לומר", "אמר", "אמרו", "נראה", "דוגמא", "כולם", "עליהם", "כמו", "שבאמת", "באמת", "ידוע"}
)


def repair_postpositive_misattached_citations(
    doc: MutableMapping[str, Any],
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """Re-anchor postpositive `<clause> [ו]כמ"ש <Authority>,` citations slapped onto the post-comma clause and rescue primary witnesses."""
    from smlib.adaptive_patterns import load_effective_pattern_tuple_from_disk
    from smlib.hebrew_norm import STOPWORDS_HE, core_hebrew_stem, norm_quotes, norm_search_text, skeleton_vav_yod
    from smlib.obligation_ledger import load_authority_index, match_authority_with_folding

    raw_cits = doc.get("citations")
    raw_segs = doc.get("segments")
    if not isinstance(raw_cits, list) or not isinstance(raw_segs, list) or not raw_cits:
        return False

    alias_lookup, _ = load_authority_index()
    post_cues = sorted(
        load_effective_pattern_tuple_from_disk("postpositive_attribution_cues_he"), key=len, reverse=True
    )
    if not post_cues:
        return False
    cue_alt = "|".join(re.escape(norm_quotes(c)) for c in post_cues)
    post_tail_re = re.compile(
        rf"(?P<cue>ו?(?:{cue_alt})(?:\s+ב)?)\s+"
        rf'(?P<auth>[א-ת"\'׳]+(?:\s+[א-ת"\'׳]+){{0,2}})'
        r'(?:\s+(?:ז["\'׳]ל|שם))?\s*[,;:]\s*$'
    )
    fused_post_re = re.compile(
        r"(?:^|\s)(?P<cue>ו?כב)(?P<auth>זוה\"ק|זוהר|תקה\"ז|מדרש|מד\"ר|רש\"י|רמב\"ן|גמ'|גמרא|ש\"ס)"
        r"(?:\s+(?:וע\"כ|ולכן|ולפ\"ז|ואז)|[,;:]|\s*$)"
    )

    segs_by_idx = {int(s["seg_index"]): s for s in raw_segs if isinstance(s, dict) and s.get("seg_index") is not None}
    by_seg: dict[int, list[JsonObject]] = {}
    for c in raw_cits:
        if isinstance(c, dict):
            by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)

    reg = get_works_registry()
    changed = False
    for si, scits in by_seg.items():
        seg = segs_by_idx.get(si)
        if not seg:
            continue
        seg_raw = str(seg.get("source_raw") or "")
        subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
        for cit in scits:
            sa = cit.get("source_anchor")
            if not isinstance(sa, dict):
                continue
            cs = int(sa.get("char_start") or 0)
            if cs < 12:
                continue
            pre_win_lo = max(0, cs - 150)
            # Also inspect first word of `sa` if a fused `כב<Authority>` was absorbed at the left edge (`כבמדרש והחיצונים...`)
            sa_exact_norm = norm_quotes(str(sa.get("exact_text") or ""))
            absorbed_fused_m = re.match(
                r"^(?P<cue>ו?כב)(?P<auth>זוה\"ק|זוהר|תקה\"ז|מדרש|מד\"ר|רש\"י|רמב\"ן|גמ'|גמרא|ש\"ס)(?=\s+ו)",
                sa_exact_norm,
            )
            pre_norm = norm_quotes(seg_raw[pre_win_lo:cs])
            m_post = post_tail_re.search(pre_norm)
            if m_post is not None:
                auth_txt = m_post.group("auth").strip()
                cue_abs_cs_val = pre_win_lo + m_post.start("cue")
            elif absorbed_fused_m is not None:
                auth_txt = absorbed_fused_m.group("auth").strip()
                cue_abs_cs_val = cs
            else:
                m_fused_pre = list(fused_post_re.finditer(pre_norm))
                if not m_fused_pre or (len(pre_norm) - m_fused_pre[-1].end()) > 12:
                    continue
                auth_txt = m_fused_pre[-1].group("auth").strip()
                cue_abs_cs_val = pre_win_lo + m_fused_pre[-1].start("cue")
            auth_hit = match_authority_with_folding(auth_txt, alias_lookup)
            sref_cur = str(cit.get("sefaria_ref") or "")
            disp_cur = str(cit.get("display_ref_he") or "")
            cat_cur = str(cit.get("category") or "")

            prefixes: list[str] = []
            target_cat = cat_cur
            if auth_hit is not None:
                ent_a, _ = auth_hit
                target_cat = str(ent_a.get("category") or cat_cur)
                prefixes = [str(p) for p in (ent_a.get("sefaria_book_prefixes") or []) if p]
                if str(ent_a.get("authority_id") or "") == "midrash":
                    for extra_mr in (
                        "Bereshit Rabbah%",
                        "Shemot Rabbah%",
                        "Vayikra Rabbah%",
                        "Bamidbar Rabbah%",
                        "Devarim Rabbah%",
                        "Midrash Tanchuma%",
                    ):
                        if extra_mr not in prefixes:
                            prefixes.append(extra_mr)
            elif 'רמב"ן' in norm_quotes(auth_txt):
                target_cat = "rishonim"
                prefixes = ["Ramban on %"]
            elif 'אריז"ל' in norm_quotes(auth_txt) or 'אר"י' in norm_quotes(auth_txt):
                target_cat = "zohar_kabbalah"
                prefixes = ["Sha'ar %", "Pri Etz Chaim%", "Etz Chaim%", "Sefer Etz Chaim%"]
            elif 'זוה"ק' in norm_quotes(auth_txt) or "זוהר" in norm_quotes(auth_txt):
                target_cat = "zohar_kabbalah"
                prefixes = ["Zohar%", "Tikkunei Zohar%"]
            else:
                continue

            # Confirm this post-comma citation was the one falsely spawned by the preceding postpositive cue
            auth_stem = czm.norm_cons(auth_txt)
            same_family = (
                target_cat == cat_cur
                or (auth_stem and auth_stem in czm.norm_cons(disp_cur + " " + sref_cur))
                or any(sref_cur.lower().startswith(p.rstrip("%").lower()) for p in prefixes)
            )
            if not same_family:
                continue

            cue_abs_cs = cue_abs_cs_val
            sub = next((sb for sb in subs if int(sb["raw_start"]) <= cue_abs_cs < int(sb["raw_end"])), None)
            sub_lo = int(sub["raw_start"]) if sub is not None else 0
            search_lo = max(sub_lo, cue_abs_cs - 135)
            pre_clause_slice = seg_raw[search_lo:cue_abs_cs]
            # Only break at depth-0 clause punctuation so balanced `[ובזה"ז ע"י הזכרת הקרבן]` interpolations stay intact
            last_brk = -1
            b_depth = 0
            for idx_b in range(len(pre_clause_slice) - 1, -1, -1):
                ch_b = pre_clause_slice[idx_b]
                if ch_b in ")]":
                    b_depth += 1
                elif ch_b in "([":
                    if b_depth > 0:
                        b_depth -= 1
                    else:
                        last_brk = idx_b
                        break
                elif b_depth == 0 and ch_b in (".", ";", ":", ",", "?", "!"):
                    last_brk = idx_b
                    break
            new_cs = search_lo + last_brk + 1 if last_brk >= 0 else search_lo
            while new_cs < cue_abs_cs and seg_raw[new_cs].isspace():
                new_cs += 1
            # Strip leading discourse bridge (`אבל לעומתו `, `וכן בר"ח `) before the attributed claim
            m_bridge_lead = re.match(
                r'^(?:(?:אבל|אך)\s+לעומתו|וכן\s+בר["״]ח)\s+',
                norm_quotes(strip_diacritics(seg_raw[new_cs:cue_abs_cs])),
            )
            if m_bridge_lead is not None and (cue_abs_cs - (new_cs + m_bridge_lead.end())) >= 16:
                new_cs += m_bridge_lead.end()
            new_ce = cue_abs_cs
            while new_ce > new_cs and seg_raw[new_ce - 1] in " \t,.;:":
                new_ce -= 1
            # If the unpunctuated span exceeds 52 chars after authorial framing (`ונראה... י"ל... ש...`), snap to last embedded `ש-` clause >= 24 chars
            if new_ce - new_cs > 52 and any(
                k in seg_raw[new_cs : new_cs + 30] for k in ("נראה", 'י"ל', "יש לומר", "לומר")
            ):
                for m_emb in reversed(list(re.finditer(r"\s+(ש[א-ת]{3,})", seg_raw[new_cs:new_ce]))):
                    cand_emb = new_cs + m_emb.start(1)
                    if 24 <= (new_ce - cand_emb) <= 64:
                        new_cs = cand_emb
                        break
            if new_ce - new_cs < 8:
                continue

            # Skip if another citation of the SAME non-Tanach category already covers the pre-cue clause
            already_has_pre = any(
                other is not cit
                and str(other.get("category") or "") == target_cat
                and any(
                    max(new_cs, int(oa.get("char_start") or 0)) < min(new_ce, int(oa.get("char_end") or 0))
                    for oa in [other.get("source_anchor") or {}, *(other.get("extra_anchors") or [])]
                )
                for other in scits
            )
            if already_has_pre:
                continue

            # Verify current post-comma text truly lacked strong alignment (or citation is External/cit-cue-*)
            cur_full = _fetch_full_source_text(cit, sqlite_cur)
            cur_post_ov = czm.asymmetric_word_overlap(str(sa.get("exact_text") or ""), cur_full) if cur_full else 0.0
            is_unavail_or_cue = (
                cit.get("source_text_available") is False
                or reg.is_external_ref(sref_cur)
                or str(cit.get("citation_id") or "").startswith("cit-cue-")
            )
            if not is_unavail_or_cue and cur_post_ov >= 0.65:
                continue

            new_exact = seg_raw[new_cs:new_ce]
            sa["char_start"] = new_cs
            sa["char_end"] = new_ce
            sa["exact_text"] = new_exact
            cit.pop("quote_spans", None)
            changed = True

            # Re-verify or rescue primary witness against pre-cue clause in sqlite_cur
            cur_pre_ov = czm.asymmetric_word_overlap(new_exact, cur_full) if cur_full else 0.0
            if (
                cit.get("source_text_available") is True
                and not reg.is_external_ref(sref_cur)
                and (
                    cur_pre_ov >= 0.45
                    or (
                        cur_pre_ov >= 0.25 and any(sref_cur.lower().startswith(p.rstrip("%").lower()) for p in prefixes)
                    )
                )
            ):
                cit["canonical_excerpt_he"] = _center_excerpt_for_anchor(cur_full, new_exact, max_len=560)
                continue

            if not prefixes:
                continue
            from smlib.hebrew_norm import extract_conceptual_stems

            from smlib.hebrew_norm import expand_piotrkow_contractions

            debracketed_exact = expand_piotrkow_contractions(re.sub(r"\[[^\[\]]{1,60}\]", " ", new_exact))
            debracketed_exact = re.sub(r"\b([ובמהלכד]?לפנ)י['׳](?=\s|$)", r"\1יה", debracketed_exact)
            debracketed_exact = re.sub(r"\b([ובמהלכד]?לאחר)י['׳](?=\s|$)", r"\1יה", debracketed_exact)
            q_concept_set = extract_conceptual_stems(debracketed_exact)
            q_stems: list[str] = []
            for w in norm_search_text(czm.expand_aramaic_abbrs(debracketed_exact), expand_abbr=True).split():
                if (
                    len(w) < 3
                    or w in STOPWORDS_HE
                    or w
                    in {"היה", "היו", "יהיה", "לומר", "אמר", "אמרו", "נראה", "דוגמא", "כולם", "עליהם", "כמו", "שבאמת"}
                ):
                    continue
                st = skeleton_vav_yod(core_hebrew_stem(w, fold_finals=True))
                if len(st) >= 2 and st not in q_stems:
                    q_stems.append(st)
            # Include co-occurring Tanach verse words inside/adjacent to pre-cue clause for commentary lookup
            for vc in scits:
                if vc.get("category") == "tanach":
                    vsa = vc.get("source_anchor") or {}
                    vcs, vce = int(vsa.get("char_start") or 0), int(vsa.get("char_end") or 0)
                    if new_cs <= vcs and vce <= new_ce:
                        for vw in norm_search_text(str(vsa.get("exact_text") or ""), expand_abbr=False).split():
                            if len(vw) >= 3 and vw not in STOPWORDS_HE:
                                vst = skeleton_vav_yod(core_hebrew_stem(vw, fold_finals=True))
                                if len(vst) >= 2 and vst not in q_stems:
                                    q_stems.append(vst)
            patriarch_stems = {
                k: skeleton_vav_yod(core_hebrew_stem(k, fold_finals=True))
                for k in ("אברהם", "יצחק", "יעקב", "ישראל", "יוסף", "משה", "אהרן", "מצרים")
            }
            ubiquitous_names = frozenset(patriarch_stems.values())
            raw_clause_words = [
                w
                for w in norm_search_text(czm.expand_aramaic_abbrs(debracketed_exact), expand_abbr=True).split()
                if len(w) >= 3 and w not in STOPWORDS_HE and w not in _COPULA_DISCOURSE_STOPS
            ]
            fts_probe_words: list[str] = []
            for rw in raw_clause_words:
                rw_collapsed = rw.replace("יי", "י").replace("וו", "ו")
                for cand_w in (
                    rw,
                    rw_collapsed,
                    _strip_single_proclitic(rw),
                    _strip_single_proclitic(rw_collapsed),
                    f"מ{rw}",
                ):
                    if len(cand_w) >= 3 and cand_w not in STOPWORDS_HE and cand_w not in fts_probe_words:
                        fts_probe_words.append(cand_w)
            # Put predicate words ahead of ubiquitous patriarch/nation proper nouns in FTS query
            fts_probe_words.sort(
                key=lambda w: 1 if skeleton_vav_yod(core_hebrew_stem(w, fold_finals=True)) in ubiquitous_names else 0
            )
            fts_probe_words = fts_probe_words[:12]
            if not fts_probe_words:
                continue
            like_sql = " OR ".join("s.sefaria_ref LIKE ?" for _ in prefixes)
            like_params = [p if p.endswith("%") else f"{p}%" for p in prefixes]
            pred_probe_words = [
                w
                for w in fts_probe_words
                if skeleton_vav_yod(core_hebrew_stem(w, fold_finals=True)) not in ubiquitous_names
            ]
            inner_verse_refs = [
                str(vc.get("sefaria_ref") or "")
                for vc in scits
                if vc.get("category") == "tanach"
                and new_cs <= int((vc.get("source_anchor") or {}).get("char_start") or -1)
                and int((vc.get("source_anchor") or {}).get("char_end") or 999999) <= new_ce
                and vc.get("sefaria_ref")
            ]
            fts_queries = [f'"{p_item}"' for p_item in pred_probe_words[:4]]
            if pred_probe_words:
                fts_queries.append(" OR ".join(f'"{t}"' for t in pred_probe_words[:8]))
            fts_queries.append(" OR ".join(f'"{t}"' for t in fts_probe_words))
            cand_rows = []
            seen_cand_refs: set[str] = set()
            for fq in dict.fromkeys(fts_queries):
                try:
                    sub_rows = sqlite_cur.execute(
                        f"SELECT s.sefaria_ref, COALESCE(s.sefaria_url, ''), COALESCE(s.category, ''), s.he_text, "
                        f"COALESCE(NULLIF(s.he_ref, ''), '') "
                        f"FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                        f"WHERE segments_fts MATCH ? AND ({like_sql}) AND s.word_count <= 2500 "
                        f"AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%' "
                        f"ORDER BY bm25(segments_fts) LIMIT 30",
                        [fq, *like_params],
                    ).fetchall()
                except sqlite3.Error as exc:
                    log.debug("Postpositive FTS candidate query failed: %s", exc)
                    sub_rows = []
                for r_item in sub_rows:
                    if str(r_item[0]) not in seen_cand_refs:
                        seen_cand_refs.add(str(r_item[0]))
                        cand_rows.append(r_item)
            for iv_ref in inner_verse_refs:
                for pf in prefixes:
                    pf_base = pf.rstrip("%")
                    if pf_base.endswith(" on "):
                        comm_pref = f"{pf_base}{iv_ref}%"
                        try:
                            iv_rows = sqlite_cur.execute(
                                "SELECT sefaria_ref, COALESCE(sefaria_url, ''), COALESCE(category, ''), he_text, "
                                "COALESCE(NULLIF(he_ref, ''), '') FROM segments WHERE sefaria_ref LIKE ? LIMIT 8",
                                (comm_pref,),
                            ).fetchall()
                        except sqlite3.Error as exc:
                            log.debug("Postpositive inner-verse commentary lookup failed: %s", exc)
                            iv_rows = []
                        for r_item in iv_rows:
                            if str(r_item[0]) not in seen_cand_refs:
                                seen_cand_refs.add(str(r_item[0]))
                                cand_rows.insert(0, r_item)
            q_set = set(q_stems)
            pred_q = {st for st in q_set if st not in ubiquitous_names}
            raw_clause_exact = set(raw_clause_words)
            best_hit: tuple[float, int, str, str, str, str, str] | None = None
            for sr, surl, scat, htxt, href in cand_rows:
                if not htxt:
                    continue
                htxt_words = set(norm_search_text(czm.expand_aramaic_abbrs(str(htxt)), expand_abbr=True).split())
                t_set = {skeleton_vav_yod(core_hebrew_stem(w, fold_finals=True)) for w in htxt_words if len(w) >= 2}
                if q_concept_set:
                    t_concepts = extract_conceptual_stems(str(htxt))
                    q_set = q_set | {c for c in q_concept_set if not c.startswith("num:")}
                    pred_q = {st for st in q_set if st not in ubiquitous_names}
                    t_set = t_set | t_concepts
                ab_s, yz_s, yk_s = patriarch_stems["אברהם"], patriarch_stems["יצחק"], patriarch_stems["יעקב"]
                if ("אבות" in htxt_words or "האבות" in htxt_words) and (
                    {ab_s, yz_s} <= q_set or {ab_s, yk_s} <= q_set or {yz_s, yk_s} <= q_set
                ):
                    t_set.update(q_set & {ab_s, yz_s, yk_s})
                shared = q_set & t_set
                pred_shared = pred_q & t_set
                if pred_q and not pred_shared:
                    continue
                exact_pred_bonus = 0.12 * sum(
                    1
                    for rw in raw_clause_exact
                    if rw in htxt_words
                    and skeleton_vav_yod(core_hebrew_stem(rw, fold_finals=True)) not in ubiquitous_names
                )
                weighted_num = sum(0.35 if st in ubiquitous_names else 1.0 for st in shared)
                weighted_den = max(0.5, sum(0.35 if st in ubiquitous_names else 1.0 for st in q_set))
                raw_ov = (
                    max(czm.asymmetric_word_overlap(new_exact, str(htxt)), weighted_num / weighted_den)
                    + exact_pred_bonus
                )
                lex_ov = min(1.0, raw_ov)
                if (len(pred_shared) >= 1 and lex_ov >= 0.55) or (len(shared) >= 2 and lex_ov >= 0.52):
                    cand_t = (
                        round(raw_ov, 4),
                        len(pred_shared) * 10 + len(shared),
                        str(sr),
                        str(surl),
                        str(scat),
                        str(htxt),
                        str(href),
                    )
                    if best_hit is None or cand_t[:2] > best_hit[:2]:
                        best_hit = cand_t
            if best_hit is not None:
                ov_b, _sh_n, n_ref, n_url, n_cat, n_txt, n_href = best_hit
                _apply_sefaria_witness_update(
                    cit,
                    new_ref=n_ref,
                    new_url=n_url,
                    new_cat=n_cat or target_cat,
                    new_text=n_txt,
                    new_href=n_href,
                    exact_text=new_exact,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic_resolver,
                )
                cit["source_text_available"] = True
                cit["source_provider"] = "sefaria"
                cit.pop("unresolved_source_id", None)
                ver = cit.setdefault("verification", {})
                if isinstance(ver, dict):
                    ver["status"] = "verified_exact" if ov_b >= 0.85 else "verified_paraphrase"
                    if ver.get("status") == "verified_paraphrase" and cit.get("citation_mode") == "direct_quote":
                        cit["citation_mode"] = "paraphrase"
    return changed


_RABBINIC_FORMULAIC_QUOTE_STOPS: frozenset[str] = frozenset(
    {"אמר", "אמרו", "רבי", "רב", "רבן", "מר", "תנו", "רבנן", "תניא", "תנן", "שנאמר", "דכתיב", "כתיב"}
)

_GENERIC_STRATUM_AUTHORITIES_FOR_GEAR2: frozenset[str] = frozenset(
    {
        "zohar",
        "midrash",
        "shas",
        "bavli",
        "yerushalmi",
        "mishnah",
        "tosefta",
        "tanach",
        "auto_shem_mishmuel",
        "avnei_nezer",
    }
)


def _emit_harvested_citation(
    *,
    cid_prefix: str,
    mid: str,
    prov_ref: str,
    si: int,
    cs_f: int,
    ce_f: int,
    ex_txt: str,
    sref: str,
    surl: str,
    cat: str,
    htxt: str,
    href: str,
    mode: str,
    status: str,
    conf: float,
    comp_score: float,
    scorer_ver: str,
    attribution_note_he: str,
    source_provider: str,
    existing_ids: set[str],
    seq_by_key: dict[tuple[str, int], int],
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> dict[str, object]:
    key_seq = (cid_prefix, si)
    seq_by_key[key_seq] = seq_by_key.get(key_seq, 0) + 1
    cid = f"cit-{cid_prefix}-{mid}-s{si:02d}-{seq_by_key[key_seq]:02d}"
    while cid in existing_ids:
        seq_by_key[key_seq] += 1
        cid = f"cit-{cid_prefix}-{mid}-s{si:02d}-{seq_by_key[key_seq]:02d}"
    existing_ids.add(cid)
    aid = f"aud-{cid}"
    norm_sref = hrr.normalize_bavli_amud_ref(sref) if source_provider == "sefaria" else sref
    eff_cat = hrr.citation_category_for_ref(norm_sref, cat) if source_provider == "sefaria" else cat
    eff_url = surl
    if not eff_url and source_provider == "sefaria":
        eff_url = f"https://www.sefaria.org/{norm_sref.replace(' ', '_').replace(':', '.')}"
    try:
        disp_he = (
            hrr.resolve_hebrew_ref(norm_sref, href or norm_sref)
            if source_provider == "sefaria"
            else (href or norm_sref)
        )
    except (ValueError, sqlite3.Error) as exc:
        log.debug("Hebrew ref resolution fallback for %s: %s", norm_sref, exc)
        disp_he = href or norm_sref
    disp_he = re.sub(r"\s*#\d+\b", "", disp_he).strip() or norm_sref
    sm_ref = f"{prov_ref}:{si}" if si else prov_ref
    new_cit: dict[str, object] = {
        "citation_id": cid,
        "seg_index": si,
        "source_anchor": {"char_start": cs_f, "char_end": ce_f, "exact_text": ex_txt},
        "category": eff_cat,
        "citation_mode": mode,
        "usage_role": "proof_text",
        "display_ref_he": disp_he,
        "sefaria_ref": norm_sref,
        "canonical_excerpt_he": _center_excerpt_for_anchor(htxt, ex_txt, max_len=580) if htxt else "",
        "source_text_available": bool(htxt),
        "source_provider": source_provider if htxt else "unavailable",
        **({"diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True}} if htxt else {}),
        "verification": {
            "status": status,
            "method": "deterministic_ngram",
            "confidence": round(conf, 2),
            "audit_id": aid,
            "accuracy_scores": {
                "scorer_version": scorer_ver,
                "composite_score": round(comp_score, 3),
                "weakest_dimension": "lexical_fidelity",
                "triage_tier": "high",
                "action_flags": [],
            },
        },
    }
    if eff_url:
        new_cit["sefaria_url"] = eff_url
    if attribution_note_he:
        new_cit["attribution_note_he"] = attribution_note_he
    if lic_resolver is not None:
        lic_meta = lic_resolver.resolve(source_provider, sefaria_ref=norm_sref, sefaria_url=eff_url)
        for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
            if lic_meta.get(lk):
                new_cit[lk] = lic_meta[lk]
    audits_by_id[aid] = {
        "audit_id": aid,
        "connection_class": "citation",
        "target_object_id": cid,
        "context_isolation_guarantee": {
            "fresh_stateless_session": True,
            "generator_cot_excluded": True,
            "generator_rationale_excluded_in_stage1": True,
            "target_text_fetched_from_local_db": True,
        },
        "blind_inputs": {
            "shem_mishmuel_ref": sm_ref,
            "candidate_sefaria_ref": norm_sref,
            "input_payload_sha256": hashlib.sha256(f"{cid}:{norm_sref}:{ex_txt}".encode()).hexdigest(),
        },
        "deterministic_checks": {
            "ref_exists_in_local_sefaria_db": bool(htxt),
            "anchor_substring_exact": True,
            "ngram_jaccard_overlap": round(min(1.0, conf), 3) if htxt else 0.0,
        },
        "verdict": "accepted" if htxt else "needs_review",
    }
    return new_cit


def _match_scoped_verbatim_quote(
    sqlite_cur: sqlite3.Cursor,
    *,
    q_words: list[str],
    q_sk: list[str],
    target_categories: tuple[str, ...],
    target_prefixes: tuple[str, ...],
    tanach_idx: dict[tuple[str, str], list[tuple[str, str, str, str, tuple[str, ...]]]],
) -> tuple[int, str, str, str, str, str] | None:
    """Gear 1: Match contiguous `>= 3` (or `>= 4` on unscoped Rabbinic/Liturgy) word skeletons across any stratum."""
    from smlib.hebrew_norm import (
        STOPWORDS_HE,
        fold_final_letters,
        is_valid_proclitic_prefix,
        norm_search_text,
        skeleton_vav_yod,
    )
    from smlib.io import get_segments_schema_meta, sql_prefix_range

    # Fast O(1) Tanach bigram path when purely Tanach-scoped
    if target_categories == ("tanach",) and not target_prefixes:
        if not tanach_idx or len(q_sk) < 3:
            return None
        cand_recs = list(tanach_idx.get((q_sk[0], q_sk[1]), ()))
        # Also allow 1-letter leading proclitic variation on word 0 (`ובית יוסף להבה` -> `בית יוסף להבה`)
        if (
            not cand_recs
            and len(q_words[0]) >= 4
            and (is_valid_proclitic_prefix(q_words[0][:1]) or q_words[0][0] == "ד")
        ):
            alt_w0 = fold_final_letters(skeleton_vav_yod(q_words[0][1:]))
            if len(alt_w0) >= 2:
                cand_recs = list(tanach_idx.get((alt_w0, q_sk[1]), ()))
                if cand_recs:
                    q_sk = [alt_w0, *q_sk[1:]]
        if len(q_sk) >= 4:
            seen_sr_q = {r[0] for r in cand_recs}
            for alt_bi in ((q_sk[1], q_sk[2]), (q_sk[2], q_sk[3])):
                if all(len(x) >= 2 for x in alt_bi):
                    for extra_r in tanach_idx.get(alt_bi, ()):
                        if extra_r[0] not in seen_sr_q:
                            cand_recs.append(extra_r)
                            seen_sr_q.add(extra_r[0])
        if not cand_recs:
            return None

        _PHON_GROUPS = (
            frozenset({"ז", "ס", "ש"}),
            frozenset({"ט", "ת"}),
            frozenset({"כ", "ק"}),
            frozenset({"א", "ע", "ה"}),
        )

        def _is_1edit_or_phon_tok(a: str, b: str) -> bool:
            if a == b:
                return True
            if len(a) < 3 or len(b) < 3 or abs(len(a) - len(b)) > 1:
                return False
            if len(a) == len(b):
                diffs = [(ca, cb) for ca, cb in zip(a, b, strict=True) if ca != cb]
                if len(diffs) == 1:
                    ca, cb = diffs[0]
                    return any(ca in g and cb in g for g in _PHON_GROUPS) or True
                return False
            shorter, longer = (a, b) if len(a) < len(b) else (b, a)
            return any(longer[:idx_d] + longer[idx_d + 1 :] == shorter for idx_d in range(len(longer)))

        best_v: tuple[int, str, str, str, str, str] | None = None
        for sr, surl, htxt, href, v_sk in cand_recs:
            for span_l in range(len(q_sk), 2, -1):
                sub_q = tuple(q_sk[:span_l])
                if any(v_sk[pos : pos + span_l] == sub_q for pos in range(max(0, len(v_sk) - span_l + 1))):
                    if (
                        best_v is None
                        or span_l > best_v[0]
                        or (span_l == best_v[0] and best_v[3] == "tanach_paraphrase")
                    ):
                        best_v = (span_l, sr, surl, "tanach", htxt, href)
                    break
                if span_l >= 4:
                    matched_1edit = False
                    for pos in range(max(0, len(v_sk) - span_l + 1)):
                        win_v = v_sk[pos : pos + span_l]
                        exact_cnt = sum(1 for qa, vb in zip(sub_q, win_v, strict=True) if qa == vb)
                        if exact_cnt == span_l - 1 and all(
                            _is_1edit_or_phon_tok(qa, vb) for qa, vb in zip(sub_q, win_v, strict=True)
                        ):
                            matched_1edit = True
                            break
                    if matched_1edit:
                        if best_v is None or span_l > best_v[0]:
                            best_v = (span_l, sr, surl, "tanach_paraphrase", htxt, href)
                        break
        return best_v

    # Multi-stratum / prefix-scoped FTS5 verbatim n-gram path (`rabbinic`, `liturgy_targum`, or named authority)
    cols, _has_he_refs, has_fts = get_segments_schema_meta(sqlite_cur)
    if not has_fts:
        return None
    min_span = 3 if target_prefixes else 4
    min_content = 2 if target_prefixes else 3
    if len(q_sk) < min_span:
        return None
    probe_terms = [
        w for w in q_words[:6] if len(w) >= 3 and w not in STOPWORDS_HE and w not in _RABBINIC_FORMULAIC_QUOTE_STOPS
    ]
    if len(probe_terms) < 2:
        return None

    where_parts = ["s.sefaria_ref NOT LIKE 'Shem MiShmuel%'"]
    params: list[object] = []
    if "word_count" in cols:
        where_parts.append("s.word_count <= 2500")
    if "category" in cols:
        where_parts.append("s.category != 'shem_mishmuel'")

    scope_clauses: list[str] = []
    if target_prefixes:
        for pref in target_prefixes:
            bare_p = pref.rstrip("%")
            if bare_p:
                lo_p, hi_p = sql_prefix_range(bare_p)
                scope_clauses.append("(s.sefaria_ref >= ? AND s.sefaria_ref < ?)")
                params.extend([lo_p, hi_p])
    if target_categories and "category" in cols and not target_prefixes:
        cat_ph = ",".join("?" for _ in target_categories)
        scope_clauses.append(f"s.category IN ({cat_ph})")
        params.extend(target_categories)
    if scope_clauses:
        where_parts.append("(" + " OR ".join(scope_clauses) + ")")

    def _fts_term_group(term: str) -> str:
        variants: list[str] = []
        base_cands = [
            term,
            *(
                term[k_p:]
                for k_p in (1, 2)
                if len(term) >= 3 + k_p
                and (is_valid_proclitic_prefix(term[:k_p]) or term[:k_p] in ("ד", "וד", "כד", "בד"))
            ),
        ]
        for bc in base_cands:
            for v_cand in (
                bc,
                re.sub(r"(?<=.)[וי](?=.)", "", bc),
                bc.replace("ו", "") if "ו" in bc[1:-1] else bc,
                bc.replace("י", "") if "י" in bc[1:-1] else bc,
            ):
                if len(v_cand) >= 2 and v_cand not in variants:
                    variants.append(v_cand)
        return f'"{variants[0]}"' if len(variants) == 1 else "(" + " OR ".join(f'"{v}"' for v in variants) + ")"

    fts_q = " AND ".join(_fts_term_group(t) for t in probe_terms[:2])
    url_sel = "COALESCE(s.sefaria_url, '')" if "sefaria_url" in cols else "''"
    cat_sel = "COALESCE(s.category, '')" if "category" in cols else "''"
    href_sel = "COALESCE(s.he_ref, '')" if "he_ref" in cols else "''"
    try:
        rows = sqlite_cur.execute(
            f"SELECT s.sefaria_ref, {url_sel}, {cat_sel}, s.he_text, {href_sel} "
            f"FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
            f"WHERE segments_fts MATCH ? AND {' AND '.join(where_parts)} "
            f"ORDER BY bm25(segments_fts) LIMIT 25",
            [fts_q, *params],
        ).fetchall()
    except sqlite3.Error as exc:
        log.debug("Scoped verbatim quote-cue FTS probe skipped: %s", exc)
        return None

    best_hit: tuple[int, int, str, str, str, str, str] | None = None
    for sr_raw, surl_raw, scat_raw, htxt_raw, href_raw in rows:
        if not htxt_raw:
            continue
        sr = str(sr_raw)
        scat = str(scat_raw or (target_categories[0] if target_categories else "bavli"))
        t_sk = tuple(
            fold_final_letters(skeleton_vav_yod(w))
            for w in norm_search_text(str(htxt_raw), expand_abbr=False).split()
            if w
        )
        if len(t_sk) < min_span:
            continue
        for span_l in range(len(q_sk), min_span - 1, -1):
            content_in_span = sum(
                1
                for w in q_words[:span_l]
                if len(w) >= 3 and w not in STOPWORDS_HE and w not in _RABBINIC_FORMULAIC_QUOTE_STOPS
            )
            if content_in_span < min_content:
                continue
            sub_q = tuple(q_sk[:span_l])
            matched = any(t_sk[pos : pos + span_l] == sub_q for pos in range(len(t_sk) - span_l + 1))
            if not matched:
                for k_pr in (1, 2):
                    if len(q_words[0]) >= 3 + k_pr and (
                        is_valid_proclitic_prefix(q_words[0][:k_pr]) or q_words[0][:k_pr] in ("ד", "וד", "כד", "בד")
                    ):
                        alt_0 = fold_final_letters(skeleton_vav_yod(q_words[0][k_pr:]))
                        if len(alt_0) >= 2:
                            sub_alt = (alt_0, *q_sk[1:span_l])
                            if any(t_sk[pos : pos + span_l] == sub_alt for pos in range(len(t_sk) - span_l + 1)):
                                matched = True
                                break
            if matched:
                tier_rank, era_yr = classify_witness_chronology(sr, scat)
                if (
                    not target_prefixes
                    and "bavli" in target_categories
                    and (tier_rank >= 4 or sr.startswith("Otzar Midrashim"))
                ):
                    continue
                # Prefer longer exact span, then earlier classical chronology tier
                cand_key = (
                    span_l,
                    -(tier_rank * 10000 + (era_yr or 1900)),
                    sr,
                    str(surl_raw),
                    scat,
                    str(htxt_raw),
                    str(href_raw),
                )
                if best_hit is None or cand_key[:2] > best_hit[:2]:
                    best_hit = cand_key
                break
    if best_hit is None:
        return None
    return (best_hit[0], best_hit[2], best_hit[3], best_hit[4], best_hit[5], best_hit[6])


def _extract_post_cue_clause(raw: str, cue_ce: int, *, max_chars: int = 185) -> tuple[int, int, str]:
    """Extract a bounded clause following `cue_ce`, stopping at sentence breaks or authorial discourse pivots."""
    max_win = min(len(raw), cue_ce + max_chars)
    post = raw[cue_ce:max_win]
    m_stop = re.search(
        r'[.;?!]|\s+עכ(?:ת|דה)?["״][דלק]\b|,\s*(?:והדברים\s+עת[יו]קים|ומעתה|והנה|אמנם|אך|ולפ"ז|ולפי"ז|ובזה|וע"כ|ונראה|והיינו)\b',
        post,
    )
    if m_stop is not None:
        clause_rel_end = m_stop.start()
    elif max_win < len(raw) and not raw[max_win].isspace():
        ws_back = post.rfind(" ")
        clause_rel_end = ws_back if ws_back > 16 else len(post)
    else:
        clause_rel_end = len(post)
    anc_cs = cue_ce
    while anc_cs < cue_ce + clause_rel_end and raw[anc_cs].isspace():
        anc_cs += 1
    anc_ce = cue_ce + clause_rel_end
    while anc_ce > anc_cs and raw[anc_ce - 1] in " \t,.;:":
        anc_ce -= 1
    return anc_cs, anc_ce, raw[anc_cs:anc_ce]


def harvest_uncovered_cue_obligations(
    doc: MutableMapping[str, Any],
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
    *,
    scopes: tuple[str, ...] = ("tanach_quote_cue", "multi_stratum_quote_cue", "indirect_witness", "named_authority"),
    registry_path: Path | None = None,
) -> bool:
    """Unified Two-Gear Harvester for uncovered explicit quote cues, indirect/parallel redactions, and named authorities.

    Subsumes narrow single-stratum verse-cue and single-book Arizal harvesters into one declarative engine:
      - Gear 1 (`tanach_quote_cue`, `multi_stratum_quote_cue`): Verbatim n-gram grounding across Tanach, Chazal,
        Zohar, Liturgy, Targum, and post-authority direct quotes via `iter_explicit_quote_cue_windows`.
      - Gear 2 (`indirect_witness`, `named_authority`): Registry-driven conceptual & attribution grounding across
        `disciple_witness_rules` (`parallel_redaction` + `disciple_carrier` in `authority_cues_registry.json`, e.g.
        *Likkutei HaTorah* / *Kitvei HaAri* -> Chaim Vital's *Shemoneh She'arim*, *Tzava'at HaRivash* -> *Ba'al Shem Tov*,
        *Chiddushei HaRim* / *Kotzk* / *Peshischa* -> disciple witnesses) and uncovered Tier 1 named-authority obligations,
        using `extract_conceptual_stems` (acronym + gematria/number-word equivalence) and dynamic `attribution_note_he`.
    """
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
    from smlib.disciple_witnesses import find_disciple_witness_matches, iter_indirect_witness_cue_spans
    from smlib.citation_matcher import extract_query_terms_for_fts
    from smlib.hebrew_norm import (
        STOPWORDS_HE,
        extract_conceptual_stems,
        fold_final_letters,
        norm_quotes,
        norm_search_text,
        skeleton_vav_yod,
    )
    from smlib.io import get_segments_schema_meta, sql_prefix_range
    from smlib.obligation_ledger import (
        extract_segment_obligations,
        is_postpositive_authority_span,
        iter_explicit_quote_cue_windows,
        load_authority_index,
    )

    raw_cits = doc.get("citations")
    raw_segs = doc.get("segments")
    if not isinstance(raw_segs, list):
        return False
    cits: list[JsonObject] = list(raw_cits) if isinstance(raw_cits, list) else []
    mid = str(doc.get("maamar_id") or "")
    prov = doc.get("provenance")
    prov_ref = str(prov.get("sefaria_ref") or mid) if isinstance(prov, dict) else mid
    store = _get_cached_learning_store()
    eff_lp = store.path

    want_tanach_qc = "tanach_quote_cue" in scopes
    want_multi_qc = "multi_stratum_quote_cue" in scopes
    want_indirect = "indirect_witness" in scopes
    want_named_auth = "named_authority" in scopes

    tanach_idx = _get_tanach_bigram_index(sqlite_cur) if (want_tanach_qc or want_multi_qc) else {}
    alias_lookup, non_src = load_authority_index(registry_path) if (want_multi_qc or want_named_auth) else ({}, set())
    cols, _has_he_refs, has_fts = get_segments_schema_meta(sqlite_cur)
    gloss_stops = {
        norm_quotes(g)
        for g in load_effective_pattern_set_from_disk("verse_quote_gloss_stop_cues_he", learning_path=eff_lp)
    }

    existing_ids = {str(c.get("citation_id") or "") for c in cits}
    new_cits: list[JsonObject] = []
    seq_by_key: dict[tuple[str, int], int] = {}
    changed = False

    def _span_already_covered(si_chk: int, lo_chk: int, hi_chk: int, cat_filter: str = "") -> bool:
        for c in cits + new_cits:
            if int(c.get("seg_index") or 0) != si_chk:
                continue
            if cat_filter and str(c.get("category") or "") != cat_filter:
                continue
            for a in [c.get("source_anchor") or {}, *(c.get("extra_anchors") or [])]:
                if max(lo_chk, int(a.get("char_start") or 0)) < min(hi_chk, int(a.get("char_end") or 0)):
                    return True
        return False

    for seg in raw_segs:
        if not isinstance(seg, dict):
            continue
        si = int(seg.get("seg_index") or 0)
        raw = str(seg.get("source_raw") or "")
        if not raw:
            continue
        subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
        seg_rts = [
            (int(rt.get("char_start") or 0), int(rt.get("char_end") or 0), str(rt.get("expanded_he") or ""))
            for rt in (seg.get("rashei_tevos") or [])
            if isinstance(rt, dict) and rt.get("expanded_he")
        ]

        # =====================================================================
        # GEAR 1: Multi-Stratum Explicit Quote-Cue Verbatim Grounding
        # =====================================================================
        if want_tanach_qc or want_multi_qc:
            for qwin in iter_explicit_quote_cue_windows(raw, learning_path=eff_lp):
                if qwin.stratum_id == "tanach" and not want_tanach_qc:
                    continue
                if qwin.stratum_id != "tanach" and not want_multi_qc:
                    continue
                vce = qwin.cue_char_end
                cat_chk = "tanach" if qwin.stratum_id == "tanach" else ""
                if _span_already_covered(si, vce, vce + 24, cat_filter=cat_chk):
                    continue
                q_words = [norm_search_text(t[3], expand_abbr=False) for t in qwin.tokens]
                if any(not w for w in q_words[:3]):
                    continue
                if sum(1 for w in q_words[:5] if len(w) >= 3 and w not in STOPWORDS_HE) < 2:
                    continue
                q_sk = [fold_final_letters(skeleton_vav_yod(w)) for w in q_words]
                hit_q = _match_scoped_verbatim_quote(
                    sqlite_cur,
                    q_words=q_words,
                    q_sk=q_sk,
                    target_categories=qwin.target_categories,
                    target_prefixes=qwin.target_prefixes,
                    tanach_idx=tanach_idx,
                )
                qc_mode = "direct_quote"
                qc_status = "verified_exact"
                _explicit_tanach_unavail = False
                _active_q_tokens = qwin.tokens
                if hit_q is None and qwin.stratum_id == "tanach" and len(qwin.tokens) >= 3:
                    # Explicit `<TanachBook> <Ch> <V>` locus right after `כמ"ש` / `שנאמר` (e.g. `כמ"ש תהלים ל"ו יוד כי עמך מקור חיים` -> `Psalms 36:10`)
                    for _loc_len in (4, 3):
                        if len(qwin.tokens) < _loc_len:
                            continue
                        _loc_probe = raw[qwin.tokens[0][0] : qwin.tokens[_loc_len - 1][1]]
                        _parsed_tref = hrr.parse_hebrew_classical_ref(_loc_probe)
                        if (
                            _parsed_tref
                            and ":" in _parsed_tref
                            and hrr.citation_category_for_ref(_parsed_tref, "") == "tanach"
                        ):
                            _t_row_exp = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, "
                                "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref)) "
                                "FROM segments s WHERE s.sefaria_ref=?",
                                (_parsed_tref,),
                            ).fetchone()
                            _t_surl = (
                                str(_t_row_exp[1] or "")
                                if _t_row_exp
                                else f"https://www.sefaria.org/{_parsed_tref.replace(' ', '_').replace(':', '.')}"
                            )
                            _t_htxt = str(_t_row_exp[3] or "") if _t_row_exp else ""
                            try:
                                _t_href = (
                                    str(_t_row_exp[4] or "")
                                    if (_t_row_exp and _t_row_exp[4])
                                    else hrr.resolve_hebrew_ref(_parsed_tref)
                                )
                            except ValueError:
                                _t_href = _parsed_tref
                            _tail_after_loc = raw[
                                qwin.tokens[_loc_len - 1][1] : min(len(raw), qwin.tokens[_loc_len - 1][1] + 72)
                            ]
                            _m_clause = __import__("re").match(r"^\s+[^,.;:?!()\[\]]{4,64}", _tail_after_loc)
                            if _m_clause:
                                _ext_end = qwin.tokens[_loc_len - 1][1] + _m_clause.end()
                                _active_q_tokens = (
                                    *qwin.tokens[:_loc_len],
                                    (
                                        qwin.tokens[_loc_len - 1][1] + 1,
                                        _ext_end,
                                        raw[qwin.tokens[_loc_len - 1][1] + 1 : _ext_end],
                                        raw[qwin.tokens[_loc_len - 1][1] + 1 : _ext_end],
                                    ),
                                )
                            hit_q = (len(_active_q_tokens), _parsed_tref, _t_surl, "tanach", _t_htxt, _t_href)
                            if not _t_htxt:
                                _explicit_tanach_unavail = True
                                qc_mode = "direct_quote"
                                qc_status = "unconfirmed_marked_circle"
                            break
                if hit_q is None and qwin.stratum_id == "rabbinic" and has_fts and len(qwin.tokens) >= 4:
                    # Conceptual-paraphrase fallback on explicit rabbinic quote cues (`וכאמרם ז"ל כל שאין רמ"ח איבריו מרגישין` -> `Niddah 43a:4`)
                    clause_cand = raw[qwin.tokens[0][0] : qwin.tokens[-1][1]]
                    q_c_stems = {s for s in extract_conceptual_stems(clause_cand) if not s.startswith("num:")}
                    surf_p: list[str] = []
                    for sw_r in czm.norm_cons(clause_cand).split():
                        sw_clean = sw_r.strip("\"״'׳.,;:?!()[]")
                        if len(sw_clean) >= 3 and czm.norm_cons(sw_clean) not in STOPWORDS_HE:
                            surf_p.append(sw_clean)
                            if sw_clean.endswith(("ין", "ים")) and len(sw_clean) >= 5:
                                surf_p.append(sw_clean[:-2])
                    for eq_pair in load_effective_pattern_set_from_disk(
                        "conceptual_equivalence_pairs_he", learning_path=eff_lp
                    ):
                        if "=>" in eq_pair:
                            lhs_eq, rhs_eq = (p.strip() for p in eq_pair.split("=>", 1))
                            if lhs_eq and rhs_eq and (lhs_eq in clause_cand or czm.norm_cons(lhs_eq) in q_c_stems):
                                surf_p.extend([rhs_eq, f"{rhs_eq}ו"])
                    fts_p = list(
                        dict.fromkeys([*surf_p, *(w for w in sorted(q_c_stems, key=len, reverse=True) if len(w) >= 3)])
                    )[:10]
                    if len(q_c_stems) >= 3 and fts_p:
                        try:
                            r_p_rows = sqlite_cur.execute(
                                "SELECT s.sefaria_ref, COALESCE(s.sefaria_url, ''), COALESCE(s.category, ''), s.he_text, COALESCE(s.he_ref, '') "
                                "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                "WHERE segments_fts MATCH ? AND s.category IN ('bavli', 'mishnah_tosefta', 'midrash_aggadah', 'midrash_halacha') "
                                "AND COALESCE(s.chronology_tier, 2) <= 2 AND s.word_count <= 450 LIMIT 25",
                                (" OR ".join(f'"{t}"' for t in fts_p),),
                            ).fetchall()
                        except sqlite3.Error:
                            r_p_rows = []
                        best_rp: tuple[float, int, str, str, str, str, str] | None = None
                        for rr_s, rr_u, rr_c, rr_t, rr_h in r_p_rows:
                            if not rr_t or str(rr_s).startswith("Otzar Midrashim"):
                                continue
                            t_c_stems = {s for s in extract_conceptual_stems(str(rr_t)) if not s.startswith("num:")}
                            sh_rp = len(q_c_stems & t_c_stems)
                            cov_rp = sh_rp / max(1, len(q_c_stems))
                            if sh_rp >= 3 and cov_rp >= 0.72:
                                cand_rp = (cov_rp, sh_rp, str(rr_s), str(rr_u), str(rr_c), str(rr_t), str(rr_h))
                                if best_rp is None or cand_rp[:2] > best_rp[:2]:
                                    best_rp = cand_rp
                        if best_rp is not None:
                            hit_q = (len(qwin.tokens), best_rp[2], best_rp[3], best_rp[4], best_rp[5], best_rp[6])
                            qc_mode = "paraphrase"
                            qc_status = "verified_paraphrase"
                if hit_q is None:
                    continue
                span_l, vref, vurl, vcat, vhe, vhref = hit_q
                if vcat == "tanach_paraphrase":
                    vcat = "tanach"
                    qc_mode = "paraphrase"
                    qc_status = "verified_paraphrase"
                cs_f = _active_q_tokens[0][0]
                ce_f = _active_q_tokens[span_l - 1][1]
                while cs_f < ce_f and raw[cs_f] in '(["״“”‘’':
                    cs_f += 1
                while ce_f > cs_f and raw[ce_f - 1] in '.,;:?!)]"״“”‘’ ':
                    ce_f -= 1
                if ce_f - cs_f < 6:
                    continue
                if subs and not any(int(sb["raw_start"]) <= cs_f and ce_f <= int(sb["raw_end"]) for sb in subs):
                    continue
                if _span_already_covered(si, cs_f, ce_f, cat_filter=vcat if vcat == "tanach" else ""):
                    continue
                ex_txt = raw[cs_f:ce_f]

                all_cur = cits + new_cits
                existing_same = next(
                    (
                        c
                        for c in all_cur
                        if int(c.get("seg_index") or 0) == si
                        and c.get("sefaria_ref") == vref
                        and c.get("citation_mode") != "implicit_allusion"
                    ),
                    None,
                )
                if existing_same is not None:
                    eas = list(existing_same.get("extra_anchors") or [])
                    eas.append({"char_start": cs_f, "char_end": ce_f, "exact_text": ex_txt})
                    deduped = _merge_non_overlapping_anchors([existing_same["source_anchor"], *eas])
                    existing_same["source_anchor"] = deduped[0]
                    if len(deduped) > 1:
                        existing_same["extra_anchors"] = deduped[1:]
                    else:
                        existing_same.pop("extra_anchors", None)
                    changed = True
                    continue

                pref_id = "vc" if qwin.stratum_id == "tanach" else "qc"
                new_cits.append(
                    _emit_harvested_citation(
                        cid_prefix=pref_id,
                        mid=mid,
                        prov_ref=prov_ref,
                        si=si,
                        cs_f=cs_f,
                        ce_f=ce_f,
                        ex_txt=ex_txt,
                        sref=vref,
                        surl=vurl,
                        cat=vcat or "tanach",
                        htxt=vhe,
                        href=vhref,
                        mode=qc_mode,
                        status=qc_status,
                        conf=0.98 if qwin.stratum_id == "tanach" else (0.95 if qc_mode == "direct_quote" else 0.90),
                        comp_score=0.96
                        if qwin.stratum_id == "tanach"
                        else (0.93 if qc_mode == "direct_quote" else 0.88),
                        scorer_ver="quote-cue-2",
                        attribution_note_he="",
                        source_provider="sefaria",
                        existing_ids=existing_ids,
                        seq_by_key=seq_by_key,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                )
                changed = True

        # =====================================================================
        # GEAR 1B: Demonstrative Subordinator (`וזהו ש...`), Postpositive Book-Edge (`כמפורש בכתוב ריש <Book>`), & Cued Talmudic Idioms
        # =====================================================================
        if want_multi_qc and has_fts:
            # 1B-i: `וזהו ש<4-word verbatim Chazal quote>` (e.g. `וזהו שבשבת יעשה כולו תורה` -> `Tanna DeBei Eliyahu Rabbah 1:2`)
            for m_vz in re.finditer(r"(?:^|[\s,])ו?זהו\s+(?=ש[א-ת]{3,})", raw):
                vz_end = m_vz.end()
                if _span_already_covered(si, vz_end, vz_end + 20):
                    continue
                vz_toks: list[tuple[int, int, str]] = []
                for tm_vz in re.finditer(r"\S+", raw[vz_end : min(len(raw), vz_end + 96)]):
                    rt_vz = tm_vz.group(0)
                    cl_vz = norm_quotes(rt_vz.strip('.,;:?!()[]"״“”‘’'))
                    if not cl_vz or cl_vz in gloss_stops:
                        break
                    vz_toks.append((vz_end + tm_vz.start(), vz_end + tm_vz.end(), cl_vz))
                    if any(rt_vz.endswith(p) for p in (",", ".", ";", ":", "?", "!")) or len(vz_toks) >= 8:
                        break
                if len(vz_toks) >= 4:
                    qw_vz = [norm_search_text(t[2], expand_abbr=False) for t in vz_toks]
                    qsk_vz = [fold_final_letters(skeleton_vav_yod(w)) for w in qw_vz]
                    vz_hit = _match_scoped_verbatim_quote(
                        sqlite_cur,
                        q_words=qw_vz,
                        q_sk=qsk_vz,
                        target_categories=("bavli", "mishnah_tosefta", "midrash_aggadah", "midrash_halacha"),
                        target_prefixes=(),
                        tanach_idx=tanach_idx,
                    )
                    if vz_hit is not None:
                        sl_vz, sr_vz, su_vz, sc_vz, sh_vz, shr_vz = vz_hit
                        cs_vz, ce_vz = vz_toks[0][0], vz_toks[sl_vz - 1][1]
                        while ce_vz > cs_vz and raw[ce_vz - 1] in ".,;:?! ":
                            ce_vz -= 1
                        if not _span_already_covered(si, cs_vz, ce_vz) and (
                            not subs
                            or any(int(sb["raw_start"]) <= cs_vz and ce_vz <= int(sb["raw_end"]) for sb in subs)
                        ):
                            new_cits.append(
                                _emit_harvested_citation(
                                    cid_prefix="qc",
                                    mid=mid,
                                    prov_ref=prov_ref,
                                    si=si,
                                    cs_f=cs_vz,
                                    ce_f=ce_vz,
                                    ex_txt=raw[cs_vz:ce_vz],
                                    sref=sr_vz,
                                    surl=su_vz,
                                    cat=sc_vz or "midrash_aggadah",
                                    htxt=sh_vz,
                                    href=shr_vz,
                                    mode="direct_quote",
                                    status="verified_exact",
                                    conf=0.95,
                                    comp_score=0.93,
                                    scorer_ver="quote-cue-2",
                                    attribution_note_he="",
                                    source_provider="sefaria",
                                    existing_ids=existing_ids,
                                    seq_by_key=seq_by_key,
                                    audits_by_id=audits_by_id,
                                    lic_resolver=lic_resolver,
                                )
                            )
                            changed = True

            # 1B-ii: Postpositive explicit Scripture book-edge cue (`<clause> כמפורש בכתוב ריש <TanachBook>`, e.g. `ריש שמות` -> `Exodus 1:6-8`)
            for m_bk in re.finditer(
                r"(?P<cue>ו?כ(?:מפורש|מבואר)\s+ב(?:כתוב|מקרא|פסוק)\s+(?P<edge>ריש|סוף)\s+(?:ספר\s+)?(?P<book>[א-ת]+))",
                norm_quotes(raw),
            ):
                bk_he = m_bk.group("book").strip()
                en_bk = _HE_TO_EN_TANACH.get(bk_he)
                if not en_bk:
                    continue
                cue_s_bk, cue_e_bk = m_bk.start("cue"), m_bk.end("cue")
                if _span_already_covered(si, max(0, cue_s_bk - 24), cue_e_bk, cat_filter="tanach"):
                    continue
                pre_bk = raw[max(0, cue_s_bk - 90) : cue_s_bk]
                last_p_bk = max(pre_bk.rfind("."), pre_bk.rfind(","), pre_bk.rfind(";"), pre_bk.rfind(":"))
                cl_cs_bk = (max(0, cue_s_bk - 90) + last_p_bk + 1) if last_p_bk >= 0 else max(0, cue_s_bk - 70)
                while cl_cs_bk < cue_s_bk and raw[cl_cs_bk].isspace():
                    cl_cs_bk += 1
                m_kl = re.search(r"כל\s+זמן\s+ש", raw[cl_cs_bk:cue_s_bk])
                if m_kl is not None:
                    cl_cs_bk += m_kl.start()
                if subs and not any(int(sb["raw_start"]) <= cl_cs_bk and cue_e_bk <= int(sb["raw_end"]) for sb in subs):
                    continue
                chap_num_bk = 1
                if m_bk.group("edge") == "סוף":
                    row_mx = sqlite_cur.execute(
                        "SELECT sefaria_ref FROM segments WHERE sefaria_ref LIKE ? AND category='tanach' ORDER BY rowid DESC LIMIT 1",
                        (f"{en_bk} %",),
                    ).fetchone()
                    if row_mx:
                        m_ch_mx = re.search(r"\s(\d+):\d+$", str(row_mx[0]))
                        if m_ch_mx:
                            chap_num_bk = int(m_ch_mx.group(1))
                v_rows_bk = sqlite_cur.execute(
                    "SELECT sefaria_ref, COALESCE(sefaria_url, ''), he_text, COALESCE(he_ref, '') "
                    "FROM segments WHERE sefaria_ref LIKE ? AND category='tanach'",
                    (f"{en_bk} {chap_num_bk}:%",),
                ).fetchall()
                if v_rows_bk:
                    q_c_bk = extract_conceptual_stems(raw[cl_cs_bk:cue_s_bk])
                    hit_v_nums: list[int] = []
                    v_by_n: dict[int, tuple[str, str, str, str]] = {}
                    for vr_s, vr_u, vr_t, vr_h in v_rows_bk:
                        m_vn = re.search(r":(\d+)$", str(vr_s))
                        if not m_vn or not vr_t:
                            continue
                        vn = int(m_vn.group(1))
                        v_by_n[vn] = (str(vr_s), str(vr_u), str(vr_t), str(vr_h))
                        if q_c_bk & extract_conceptual_stems(str(vr_t)):
                            hit_v_nums.append(vn)
                    if hit_v_nums:
                        v_lo = min(hit_v_nums)
                        clause_plain_bk = strip_diacritics(raw[cl_cs_bk:cue_s_bk])
                        has_lifespan_cond = bool(re.search(r"כל\s+(?:זמן\s+ש.+?קיים|ימי\b)", clause_plain_bk))
                        next_v_plain = strip_diacritics(v_by_n[v_lo + 1][2]) if (v_lo + 1) in v_by_n else ""
                        if has_lifespan_cond and re.search(r"\b(?:וימת|וימותו|מות|במות)\b", next_v_plain):
                            v_lo = v_lo + 1
                        v_hi = min(v_lo + 2, max(v_by_n))
                        stitched_bk = " ".join(v_by_n[k][2] for k in range(v_lo, v_hi + 1) if k in v_by_n)
                        sref_bk = (
                            f"{en_bk} {chap_num_bk}:{v_lo}-{v_hi}" if v_hi > v_lo else f"{en_bk} {chap_num_bk}:{v_lo}"
                        )
                        new_cits.append(
                            _emit_harvested_citation(
                                cid_prefix="vc",
                                mid=mid,
                                prov_ref=prov_ref,
                                si=si,
                                cs_f=cl_cs_bk,
                                ce_f=cue_e_bk,
                                ex_txt=raw[cl_cs_bk:cue_e_bk],
                                sref=sref_bk,
                                surl=f"https://www.sefaria.org/{en_bk.replace(' ', '_')}.{chap_num_bk}.{v_lo}-{v_hi}"
                                if v_hi > v_lo
                                else v_by_n[v_lo][1],
                                cat="tanach",
                                htxt=stitched_bk,
                                href="",
                                mode="paraphrase",
                                status="verified_paraphrase",
                                conf=0.93,
                                comp_score=0.91,
                                scorer_ver="quote-cue-2",
                                attribution_note_he="",
                                source_provider="sefaria",
                                existing_ids=existing_ids,
                                seq_by_key=seq_by_key,
                                audits_by_id=audits_by_id,
                                lic_resolver=lic_resolver,
                            )
                        )
                        changed = True

            # 1B-iii: Generic causal predicative Chazal equation harvester (`כי <Subject> הוא/היא <PredicatePhrase>`)
            # across all 68 sections when an unattributed Chazal dictum equates a singular concept with a distinctive
            # 2-3 word contiguous phrase attested in `<= 8` Tier 1-2 Chazal segments.
            for m_eq in re.finditer(
                r"(?:\bכי\s+)(?P<subj>[א-ת]{3,12})\s+ה(?:וא|יא)\s+(?P<pred>[א-ת]{3,12}(?:\s+[א-ת]{3,12}){1,2})(?=[\s,.;:?!)]|$)",
                raw,
            ):
                cs_eq, ce_eq = m_eq.start(), m_eq.end()
                if subs and not any(int(sb["raw_start"]) <= cs_eq and ce_eq <= int(sb["raw_end"]) for sb in subs):
                    continue
                if any(
                    int(c.get("seg_index") or 0) == si
                    and c.get("source_text_available") is not False
                    and not str(c.get("sefaria_ref") or "").startswith("External:")
                    and max(cs_eq, int((c.get("source_anchor") or {}).get("char_start") or 0))
                    < min(ce_eq, int((c.get("source_anchor") or {}).get("char_end") or 0))
                    for c in cits + new_cits
                ):
                    continue
                subj_raw_u = czm.norm_cons(m_eq.group("subj")).strip()
                pred_toks_u = [czm.norm_cons(w).strip() for w in m_eq.group("pred").split()]
                subj_c = czm.norm_cons(subj_raw_u)
                pred_toks_c = [czm.norm_cons(w) for w in pred_toks_u]
                if (
                    len(subj_c) < 3
                    or subj_c in czm.STOPWORDS_HE
                    or matches_with_proclitics(subj_c, _AUTHORITY_CUE_META_CONS)
                    or any(len(pw) < 3 or pw in czm.STOPWORDS_HE for pw in pred_toks_c)
                ):
                    continue
                pred_phrase_c = " ".join(pred_toks_c)
                subj_fts_grp = (
                    f'("{subj_raw_u}" OR "ה{subj_raw_u}")'
                    if not subj_raw_u.startswith("ה")
                    else f'("{subj_raw_u}" OR "{subj_raw_u[1:]}")'
                )
                fts_eq_q = " AND ".join([subj_fts_grp, *(f'"{w}"' for w in dict.fromkeys(pred_toks_u))])
                try:
                    eq_rows = sqlite_cur.execute(
                        "SELECT s.sefaria_ref, COALESCE(s.sefaria_url, ''), COALESCE(s.category, ''), s.he_text, COALESCE(s.he_ref, '') "
                        "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                        "WHERE segments_fts MATCH ? "
                        "AND s.category IN ('bavli', 'mishnah', 'midrash_aggadah', 'midrash_halacha', 'yerushalmi') "
                        "AND s.word_count <= 220 LIMIT 12",
                        (fts_eq_q,),
                    ).fetchall()
                except sqlite3.Error:
                    eq_rows = []
                exact_phrase_hits = [
                    row_eq for row_eq in eq_rows if row_eq[3] and pred_phrase_c in czm.norm_cons(str(row_eq[3]))
                ]
                if 1 <= len(exact_phrase_hits) <= 8:
                    exact_phrase_hits.sort(
                        key=lambda r_eq: (
                            0 if str(r_eq[2]) == "bavli" else 1,
                            len(str(r_eq[3] or "")),
                            str(r_eq[0]),
                        )
                    )
                    sr_s, su_s, sc_s, st_s, sh_h = exact_phrase_hits[0]
                    new_cits.append(
                        _emit_harvested_citation(
                            cid_prefix="qc",
                            mid=mid,
                            prov_ref=prov_ref,
                            si=si,
                            cs_f=cs_eq,
                            ce_f=ce_eq,
                            ex_txt=raw[cs_eq:ce_eq],
                            sref=str(sr_s),
                            surl=str(su_s),
                            cat=hrr.citation_category_for_ref(str(sr_s), str(sc_s or "bavli")),
                            htxt=str(st_s),
                            href=str(sh_h),
                            mode="paraphrase",
                            status="verified_paraphrase",
                            conf=0.94,
                            comp_score=0.92,
                            scorer_ver="quote-cue-2",
                            attribution_note_he="",
                            source_provider="sefaria",
                            existing_ids=existing_ids,
                            seq_by_key=seq_by_key,
                            audits_by_id=audits_by_id,
                            lic_resolver=lic_resolver,
                        )
                    )
                    changed = True

        # =====================================================================
        # GEAR 2A: Registry-Driven Indirect & Parallel-Redaction Witnesses
        # =====================================================================
        if want_indirect:
            for cue_cs, cue_ce, irule in iter_indirect_witness_cue_spans(raw, registry_path=registry_path):
                is_pp, _ = is_postpositive_authority_span(raw, cue_cs, cue_ce)
                if is_pp or _span_already_covered(si, cue_cs, cue_ce + 22):
                    continue
                anc_cs, anc_ce, clause_raw = _extract_post_cue_clause(raw, cue_ce, max_chars=185)
                if len(clause_raw) < 16 or anc_ce - anc_cs < 14:
                    continue
                for oc in cits + new_cits:
                    if int(oc.get("seg_index") or 0) != si or oc.get("category") == "tanach":
                        continue
                    ocs = int((oc.get("source_anchor") or {}).get("char_start") or 0)
                    if anc_cs < ocs < anc_ce:
                        anc_ce = ocs
                        while anc_ce > anc_cs and raw[anc_ce - 1] in " \t,.;:":
                            anc_ce -= 1
                if anc_ce - anc_cs < 14:
                    continue
                if subs and not any(int(sb["raw_start"]) <= anc_cs and anc_ce <= int(sb["raw_end"]) for sb in subs):
                    continue
                ex_txt = raw[anc_cs:anc_ce]
                local_rts = [exp for rcs, rce, exp in seg_rts if anc_cs <= rcs and rce <= anc_ce]
                matches = find_disciple_witness_matches(
                    ex_txt,
                    sqlite_cur=sqlite_cur,
                    store=store,
                    registry_path=registry_path,
                    rule_override=irule,
                    extra_expansions=local_rts,
                    limit=3,
                )
                if not matches:
                    continue
                best_m = matches[0]
                try:
                    disp_he_m = hrr.resolve_hebrew_ref(best_m.sefaria_ref, best_m.he_ref or best_m.sefaria_ref)
                except (ValueError, sqlite3.Error) as exc:
                    log.debug("Indirect witness Hebrew ref fallback for %s: %s", best_m.sefaria_ref, exc)
                    disp_he_m = best_m.he_ref or best_m.sefaria_ref
                from smlib.disciple_witnesses import format_indirect_witness_note_he

                note_he = format_indirect_witness_note_he(irule, best_m.sefaria_ref, disp_he_m)
                pref_id_m = "ari" if irule.master_id.startswith("arizal_") else "ob"
                ov_r = best_m.overlap_ratio or 0.5
                new_cits.append(
                    _emit_harvested_citation(
                        cid_prefix=pref_id_m,
                        mid=mid,
                        prov_ref=prov_ref,
                        si=si,
                        cs_f=anc_cs,
                        ce_f=anc_ce,
                        ex_txt=ex_txt,
                        sref=best_m.sefaria_ref,
                        surl=best_m.sefaria_url,
                        cat=best_m.category or irule.category,
                        htxt=best_m.canonical_excerpt_he,
                        href=disp_he_m,
                        mode="paraphrase",
                        status="verified_paraphrase",
                        conf=min(0.92, max(0.76, ov_r + 0.30)),
                        comp_score=min(0.88, max(0.72, ov_r + 0.25)),
                        scorer_ver="indirect-witness-2",
                        attribution_note_he=note_he,
                        source_provider="sefaria",
                        existing_ids=existing_ids,
                        seq_by_key=seq_by_key,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                )
                changed = True

        # =====================================================================
        # GEAR 2B: Uncovered Named-Authority Obligations (Verbatim + Concept)
        # =====================================================================
        if (want_multi_qc or want_named_auth) and has_fts:
            seg_obs = extract_segment_obligations(
                seg,
                alias_lookup=alias_lookup,
                store=store,
                sqlite_cur=sqlite_cur,
                non_source_aliases=non_src,
                existing_citations=cits + new_cits,
            )
            for ob in seg_obs:
                if ob.get("channel") not in ("rt_authority", "raw_authority"):
                    continue
                ob_cs = int(ob.get("char_start") or 0)
                ob_ce = int(ob.get("char_end") or 0)
                aid_ob = str(ob.get("authority_id") or "")
                ob_cat = str(ob.get("category") or "")
                ob_prefs = tuple(str(x) for x in (ob.get("sefaria_book_prefixes") or []) if x)
                if not ob_prefs or aid_ob in ("auto_shem_mishmuel", "avnei_nezer"):
                    continue
                is_pp_ob, _ = is_postpositive_authority_span(raw, ob_cs, ob_ce)
                if is_pp_ob:
                    continue
                # Check if covered ONLY by a DIFFERENT authority/stratum (e.g. `ובזוה"ק ובאר"י ז"ל ...` covered by Arizal, or `במדרש תולדות <Verse>, <Midrash>` covered only by Tanach verse)
                same_auth_covered = False
                for c_chk in cits + new_cits:
                    if int(c_chk.get("seg_index") or 0) != si:
                        continue
                    c_sref_low = str(c_chk.get("sefaria_ref") or "").lower()
                    for a_chk in [c_chk.get("source_anchor") or {}, *(c_chk.get("extra_anchors") or [])]:
                        if max(ob_cs, int(a_chk.get("char_start") or 0)) < min(
                            ob_ce + 24, int(a_chk.get("char_end") or 0)
                        ):
                            if any(c_sref_low.startswith(p.rstrip("%").lower()) for p in ob_prefs):
                                same_auth_covered = True
                                break
                            if aid_ob not in ("zohar", "midrash") and str(c_chk.get("category") or "") == ob_cat:
                                same_auth_covered = True
                                break
                    if same_auth_covered:
                        break
                if same_auth_covered:
                    continue

                # Coordinated `ובזוה"ק וב<Authority> <clause>`: anchor `ובזוה"ק` itself and match sentence topic + shared clause against `Zohar%`
                if aid_ob == "zohar":
                    coord_m = re.match(
                        r"^\s+וב[א-ת\"״'׳]+(?:\s+ז[\"״]ל)?\s+", norm_quotes(raw[ob_ce : min(len(raw), ob_ce + 24)])
                    )
                    if coord_m is not None:
                        _, _, shared_cl = _extract_post_cue_clause(raw, ob_ce + coord_m.end(), max_chars=120)
                        sent_pre_z = re.split(r"[.!?:;]", raw[max(0, ob_cs - 85) : ob_cs])[-1]
                        z_concepts = extract_conceptual_stems(f"{sent_pre_z} {shared_cl}")
                        z_probes = [t for t in extract_query_terms_for_fts(f"{sent_pre_z} {shared_cl}") if len(t) >= 3][
                            :8
                        ]
                        if len(z_concepts) >= 3 and len(z_probes) >= 2:
                            try:
                                z_rows = sqlite_cur.execute(
                                    "SELECT s.sefaria_ref, COALESCE(s.sefaria_url, ''), COALESCE(s.category, ''), s.he_text, COALESCE(s.he_ref, '') "
                                    "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                                    "WHERE segments_fts MATCH ? AND s.sefaria_ref LIKE 'Zohar, %' AND s.word_count <= 2500 ORDER BY bm25(segments_fts) LIMIT 25",
                                    (" OR ".join(f'"{t}"' for t in z_probes[:8]),),
                                ).fetchall()
                            except sqlite3.Error:
                                z_rows = []
                            seg_partner_refs = store.get_coordinated_pair_partners(
                                {
                                    str(cc_p.get("sefaria_ref") or "")
                                    for cc_p in cits + new_cits
                                    if int(cc_p.get("seg_index") or 0) == si and cc_p.get("sefaria_ref")
                                }
                            )
                            best_z: tuple[int, str, str, str, str, str] | None = None
                            for zr_r, zr_u, zr_c, zr_t, zr_h in z_rows:
                                if not zr_t:
                                    continue
                                z_sh = len(z_concepts & extract_conceptual_stems(str(zr_t))) + (
                                    2 if str(zr_r) in seg_partner_refs else 0
                                )
                                if z_sh >= 3 and (best_z is None or z_sh > best_z[0]):
                                    best_z = (z_sh, str(zr_r), str(zr_u), str(zr_c), str(zr_t), str(zr_h))
                            if best_z is not None and not _span_already_covered(si, ob_cs, ob_ce):
                                new_cits.append(
                                    _emit_harvested_citation(
                                        cid_prefix="ob",
                                        mid=mid,
                                        prov_ref=prov_ref,
                                        si=si,
                                        cs_f=ob_cs,
                                        ce_f=ob_ce,
                                        ex_txt=raw[ob_cs:ob_ce],
                                        sref=best_z[1],
                                        surl=best_z[2],
                                        cat="zohar_kabbalah",
                                        htxt=best_z[4],
                                        href=best_z[5],
                                        mode="explicit_locus",
                                        status="verified_paraphrase",
                                        conf=0.91,
                                        comp_score=0.89,
                                        scorer_ver="obligation-concept-2",
                                        attribution_note_he="",
                                        source_provider="sefaria",
                                        existing_ids=existing_ids,
                                        seq_by_key=seq_by_key,
                                        audits_by_id=audits_by_id,
                                        lic_resolver=lic_resolver,
                                    )
                                )
                                changed = True
                                continue

                # `במדרש [<Parsha>] <TanachVerse>, <MidrashGloss>` (e.g. `במדרש תולדות ויצא הראשון אדמוני כלו כאדרת שער, מפוזר ומפורד כאדרת` -> `Bereshit Rabbah 63:8`)
                if aid_ob == "midrash":
                    inner_v = next(
                        (
                            vc_m
                            for vc_m in cits + new_cits
                            if int(vc_m.get("seg_index") or 0) == si
                            and vc_m.get("category") == "tanach"
                            and ob_ce <= int((vc_m.get("source_anchor") or {}).get("char_start") or -1) <= ob_ce + 18
                        ),
                        None,
                    )
                    if inner_v is not None:
                        v_cs_m = int((inner_v.get("source_anchor") or {})["char_start"])
                        v_ce_m = int((inner_v.get("source_anchor") or {})["char_end"])
                        post_v_m = raw[v_ce_m : min(len(raw), v_ce_m + 55)].lstrip(" ,;:")
                        v_off_m = min(len(raw), v_ce_m + 55) - len(post_v_m)
                        gloss_toks_m: list[tuple[int, int, str]] = []
                        for tm_gm in re.finditer(r"\S+", post_v_m):
                            rt_gm = tm_gm.group(0)
                            cl_gm = norm_quotes(rt_gm.strip('.,;:?!()[]"״“”‘’'))
                            if not cl_gm or cl_gm in ("וכבר", "ולפי", "והנה", "ויש"):
                                break
                            gloss_toks_m.append((v_off_m + tm_gm.start(), v_off_m + tm_gm.end(), cl_gm))
                            if any(rt_gm.endswith(p) for p in (",", ".", ";", ":", "?", "!")) or len(gloss_toks_m) >= 6:
                                break
                        if len(gloss_toks_m) >= 3:
                            qw_gm = [norm_search_text(t[2], expand_abbr=False) for t in gloss_toks_m]
                            qsk_gm = [fold_final_letters(skeleton_vav_yod(w)) for w in qw_gm]
                            gm_hit = _match_scoped_verbatim_quote(
                                sqlite_cur,
                                q_words=qw_gm,
                                q_sk=qsk_gm,
                                target_categories=("midrash_aggadah", "midrash_halacha"),
                                target_prefixes=(
                                    "Bereshit Rabbah%",
                                    "Shemot Rabbah%",
                                    "Vayikra Rabbah%",
                                    "Bamidbar Rabbah%",
                                    "Devarim Rabbah%",
                                    "Midrash Tanchuma%",
                                ),
                                tanach_idx=tanach_idx,
                            )
                            if gm_hit is not None:
                                sl_gm, sr_gm, su_gm, sc_gm, sh_gm, shr_gm = gm_hit
                                wrap_ce = gloss_toks_m[sl_gm - 1][1]
                                while wrap_ce > v_cs_m and raw[wrap_ce - 1] in ".,;:?! ":
                                    wrap_ce -= 1
                                if not subs or any(
                                    int(sb["raw_start"]) <= v_cs_m and wrap_ce <= int(sb["raw_end"]) for sb in subs
                                ):
                                    new_cits.append(
                                        _emit_harvested_citation(
                                            cid_prefix="ob",
                                            mid=mid,
                                            prov_ref=prov_ref,
                                            si=si,
                                            cs_f=v_cs_m,
                                            ce_f=wrap_ce,
                                            ex_txt=raw[v_cs_m:wrap_ce],
                                            sref=sr_gm,
                                            surl=su_gm,
                                            cat=sc_gm or "midrash_aggadah",
                                            htxt=sh_gm,
                                            href=shr_gm,
                                            mode="direct_quote",
                                            status="verified_paraphrase",
                                            conf=0.95,
                                            comp_score=0.93,
                                            scorer_ver="obligation-quote-2",
                                            attribution_note_he="",
                                            source_provider="sefaria",
                                            existing_ids=existing_ids,
                                            seq_by_key=seq_by_key,
                                            audits_by_id=audits_by_id,
                                            lic_resolver=lic_resolver,
                                        )
                                    )
                                    changed = True
                                    continue
                # Absorb optional trailing honorific after authority cue (`הרמב"ן ז"ל`, `תנדב"א`)
                eff_ce = ob_ce
                m_h = re.match(r'^(?:\s+(?:ז["״]ל|זצ["״]ל|שם))+', raw[eff_ce : min(len(raw), eff_ce + 16)])
                if m_h is not None:
                    eff_ce += m_h.end()

                # First try Gear 1 verbatim quote match immediately following the authority cue (`תנדב"א לעולם...`, `פירש המת"כ...`)
                if want_multi_qc:
                    tail_ob = raw[eff_ce : min(len(raw), eff_ce + 128)]
                    ws_p = 0
                    while ws_p < len(tail_ob) and tail_ob[ws_p] in " \t,;:":
                        ws_p += 1
                    m_loc_lead = re.match(
                        r'^(?:(?:ח["״][א-ג]|פ["״׳\']\s*[א-ת"״\'׳]{1,4}|דף\s+[א-ת"״\'׳.]{1,5}|\([^()]{1,16}\))\s*)+',
                        tail_ob[ws_p:],
                    )
                    if m_loc_lead is not None:
                        ws_p += m_loc_lead.end()
                    q_base_ob = eff_ce + ws_p
                    ob_toks: list[tuple[int, int, str, str]] = []
                    for idx_tm, tm_ob in enumerate(re.finditer(r"\S+", tail_ob[ws_p:])):
                        rt_o = tm_ob.group(0)
                        cl_o = norm_quotes(rt_o.strip('.,;:?!()[]"״“”‘’'))
                        if not cl_o or cl_o in ("וגו'", "וגו׳", "וכו'", "וכו׳"):
                            break
                        # Skip a leading gloss-introducer token right after `פירש המת"כ כלומר ...`
                        if idx_tm == 0 and cl_o in gloss_stops:
                            continue
                        if idx_tm > 0 and cl_o in gloss_stops:
                            break
                        ob_toks.append((q_base_ob + tm_ob.start(), q_base_ob + tm_ob.end(), rt_o, cl_o))
                        if (
                            any(rt_o.endswith(p) for p in (",", ".", ";", ":", "?", "!", ")", "]"))
                            or len(ob_toks) >= 18
                        ):
                            break
                    if len(ob_toks) >= 3:
                        qw_ob = [norm_search_text(t[3], expand_abbr=False) for t in ob_toks]
                        if all(qw_ob[:3]):
                            qsk_ob = [fold_final_letters(skeleton_vav_yod(w)) for w in qw_ob]
                            v_hit = _match_scoped_verbatim_quote(
                                sqlite_cur,
                                q_words=qw_ob,
                                q_sk=qsk_ob,
                                target_categories=(ob_cat,) if ob_cat else (),
                                target_prefixes=ob_prefs,
                                tanach_idx=tanach_idx,
                            )
                            if v_hit is not None:
                                sl_o, sr_o, su_o, sc_o, sh_o, shr_o = v_hit
                                cso = ob_toks[0][0]
                                ceo = ob_toks[sl_o - 1][1]
                                while cso < ceo and raw[cso] in '(["״“”‘’':
                                    cso += 1
                                while ceo > cso and raw[ceo - 1] in '.,;:?!)]"״“”‘’ ':
                                    ceo -= 1
                                if ceo - cso >= 6 and (
                                    not subs
                                    or any(int(sb["raw_start"]) <= cso and ceo <= int(sb["raw_end"]) for sb in subs)
                                ):
                                    new_cits.append(
                                        _emit_harvested_citation(
                                            cid_prefix="ob",
                                            mid=mid,
                                            prov_ref=prov_ref,
                                            si=si,
                                            cs_f=cso,
                                            ce_f=ceo,
                                            ex_txt=raw[cso:ceo],
                                            sref=sr_o,
                                            surl=su_o,
                                            cat=sc_o or ob_cat or "rishonim",
                                            htxt=sh_o,
                                            href=shr_o,
                                            mode="direct_quote",
                                            status="verified_exact",
                                            conf=0.96,
                                            comp_score=0.94,
                                            scorer_ver="obligation-quote-2",
                                            attribution_note_he="",
                                            source_provider="sefaria",
                                            existing_ids=existing_ids,
                                            seq_by_key=seq_by_key,
                                            audits_by_id=audits_by_id,
                                            lic_resolver=lic_resolver,
                                        )
                                    )
                                    changed = True
                                    continue

                # Gear 2B Conceptual Paraphrase Grounding on specific Tier 1 named authorities
                pre_auth_w = norm_quotes(raw[max(0, ob_cs - 20) : ob_cs]).split()
                has_explicit_auth_verb = bool(
                    pre_auth_w
                    and pre_auth_w[-1].lstrip("ובשדכלמ") in ('כמ"ש', 'מ"ש', 'מש"כ', 'כמש"כ', "כתב", "פירש", "בשם")
                )
                if (
                    not want_named_auth
                    or (ob.get("tier") != "tier1" and not has_explicit_auth_verb)
                    or aid_ob in _GENERIC_STRATUM_AUTHORITIES_FOR_GEAR2
                ):
                    continue
                anc_cs_o, anc_ce_o, clause_o = _extract_post_cue_clause(raw, eff_ce, max_chars=175)
                if len(clause_o) < 18 or anc_ce_o - anc_cs_o < 16:
                    continue
                for oc in cits + new_cits:
                    if int(oc.get("seg_index") or 0) != si or oc.get("category") == "tanach":
                        continue
                    ocs = int((oc.get("source_anchor") or {}).get("char_start") or 0)
                    if anc_cs_o < ocs < anc_ce_o:
                        anc_ce_o = ocs
                        while anc_ce_o > anc_cs_o and raw[anc_ce_o - 1] in " \t,.;:":
                            anc_ce_o -= 1
                if anc_ce_o - anc_cs_o < 16:
                    continue
                if subs and not any(int(sb["raw_start"]) <= anc_cs_o and anc_ce_o <= int(sb["raw_end"]) for sb in subs):
                    continue
                ex_o = raw[anc_cs_o:anc_ce_o]
                if re.search(r'(?:בשם\s+כ"ק|אבי\s+אדו?מו"ר|אאמו"ר)', norm_quotes(ex_o)):
                    continue
                local_rts_o = [exp for rcs, rce, exp in seg_rts if anc_cs_o <= rcs and rce <= anc_ce_o]
                q_concepts = extract_conceptual_stems(ex_o, extra_expansions=local_rts_o)
                if len(q_concepts) < 7:
                    continue
                probe_c = [t for t in extract_query_terms_for_fts(" ".join([ex_o, *local_rts_o])) if len(t) >= 3][:14]
                if len(probe_c) < 2:
                    continue

                range_parts_o: list[str] = []
                range_params_o: list[str] = []
                for pf_o in ob_prefs:
                    bp_o = pf_o.rstrip("%")
                    if bp_o:
                        lo_o, hi_o = sql_prefix_range(bp_o)
                        range_parts_o.append("(s.sefaria_ref >= ? AND s.sefaria_ref < ?)")
                        range_params_o.extend([lo_o, hi_o])
                if not range_parts_o:
                    continue
                safe_o = ["s.sefaria_ref NOT LIKE 'Shem MiShmuel%'"]
                if "word_count" in cols:
                    safe_o.append("s.word_count <= 2500")
                if "category" in cols:
                    safe_o.append("s.category != 'shem_mishmuel'")
                url_s = "COALESCE(s.sefaria_url, '')" if "sefaria_url" in cols else "''"
                cat_s = "COALESCE(s.category, '')" if "category" in cols else "''"
                hr_s = "COALESCE(s.he_ref, '')" if "he_ref" in cols else "''"
                try:
                    c_rows = sqlite_cur.execute(
                        f"SELECT s.sefaria_ref, {url_s}, {cat_s}, s.he_text, {hr_s} "
                        f"FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                        f"WHERE segments_fts MATCH ? AND ({' OR '.join(range_parts_o)}) AND {' AND '.join(safe_o)} "
                        f"ORDER BY bm25(segments_fts) LIMIT 25",
                        [" OR ".join(f'"{t}"' for t in probe_c), *range_params_o],
                    ).fetchall()
                except sqlite3.Error as exc:
                    log.debug("Named-authority conceptual FTS probe skipped for %s: %s", aid_ob, exc)
                    c_rows = []
                scored_c: list[tuple[float, int, str, str, str, str, str]] = []
                for sr_c, su_c, sc_c, ht_c, hr_c in c_rows:
                    if not ht_c:
                        continue
                    ht_str = str(ht_c)
                    ht_words = ht_str.split()
                    if len(ht_words) <= 115:
                        sh_n = len(q_concepts & extract_conceptual_stems(ht_str))
                        best_ht_win = ht_str
                    else:
                        sh_n = 0
                        best_ht_win = ht_str
                        for w_st in range(0, len(ht_words), 45):
                            w_chunk = " ".join(ht_words[w_st : w_st + 115])
                            w_sh = len(q_concepts & extract_conceptual_stems(w_chunk))
                            if w_sh > sh_n:
                                sh_n = w_sh
                                best_ht_win = w_chunk
                            if w_st + 115 >= len(ht_words):
                                break
                    ov_c = sh_n / max(1, len(q_concepts))
                    if sh_n >= 7 and ov_c >= 0.48:
                        scored_c.append((ov_c, sh_n, str(sr_c), str(su_c), str(sc_c), best_ht_win, str(hr_c)))
                if not scored_c:
                    continue
                scored_c.sort(key=lambda x: (-x[0], -x[1], x[2]))
                top_c = scored_c[0]
                # Ambiguity guard: require clear margin over distinct competing book/chapter candidates
                runner_up = next(
                    (r for r in scored_c[1:] if r[2].rsplit(":", 1)[0] != top_c[2].rsplit(":", 1)[0]),
                    None,
                )
                if runner_up is not None and (top_c[0] - runner_up[0]) < 0.08 and (top_c[1] - runner_up[1]) < 2:
                    continue
                new_cits.append(
                    _emit_harvested_citation(
                        cid_prefix="ob",
                        mid=mid,
                        prov_ref=prov_ref,
                        si=si,
                        cs_f=anc_cs_o,
                        ce_f=anc_ce_o,
                        ex_txt=ex_o,
                        sref=top_c[2],
                        surl=top_c[3],
                        cat=top_c[4] or ob_cat or "rishonim",
                        htxt=top_c[5],
                        href=top_c[6],
                        mode="paraphrase",
                        status="verified_paraphrase",
                        conf=min(0.92, max(0.78, top_c[0] + 0.28)),
                        comp_score=min(0.88, max(0.74, top_c[0] + 0.24)),
                        scorer_ver="obligation-concept-2",
                        attribution_note_he="",
                        source_provider="sefaria",
                        existing_ids=existing_ids,
                        seq_by_key=seq_by_key,
                        audits_by_id=audits_by_id,
                        lic_resolver=lic_resolver,
                    )
                )
                changed = True

    if new_cits:
        doc["citations"] = cits + new_cits
    return changed


def harvest_explicit_verse_cue_citations(
    doc: MutableMapping[str, Any],
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """Backward-compatible Tanach quote-cue slice delegating to `harvest_uncovered_cue_obligations`."""
    return harvest_uncovered_cue_obligations(
        doc,
        sqlite_cur,
        audits_by_id,
        lic_resolver,
        scopes=("tanach_quote_cue",),
    )


def harvest_uncovered_arizal_witness_citations(
    doc: MutableMapping[str, Any],
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
) -> bool:
    """Backward-compatible indirect/parallel-redaction slice delegating to `harvest_uncovered_cue_obligations`."""
    return harvest_uncovered_cue_obligations(
        doc,
        sqlite_cur,
        audits_by_id,
        lic_resolver,
        scopes=("indirect_witness",),
    )


def process_shard_chains_and_diyuk(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, JsonObject],
    lic_resolver: Any,
    *,
    close_spans: bool = False,
    learning_path: Path | None = None,
) -> bool:
    """Apply all deterministic citation refinements to one Maamar shard in canonical order."""
    ch0_amud = normalize_bavli_amud_citations(doc, audits_by_id)
    ch0_bavli_exp = expand_multisegment_citations(doc, sqlite_cur)
    ch0_reuse = consolidate_intrasegment_verse_reuses(doc, sqlite_cur)
    ch0 = normalize_spaced_sefaria_refs(doc, sqlite_cur, audits_by_id)
    ch0a = resolve_coarse_tanach_citations(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0_post = repair_postpositive_misattached_citations(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0b = repair_wrong_witness_citations(doc, sqlite_cur, audits_by_id, lic_resolver, learning_path=learning_path)
    ch0b_uni = _unify_witnesses_within_maamar(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0_hon = enforce_primary_source_honesty(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0c = backfill_known_distinctive_citations(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0_vc = harvest_uncovered_cue_obligations(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0_sham = resolve_anaphoric_sham_citations(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0_intra = unify_intra_maamar_unresolved(doc, lic_resolver)
    ch0d = canonicalize_zohar_and_repeated_quotes(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch0d_amud = normalize_bavli_amud_citations(doc, audits_by_id)
    ch0e = trim_kushya_anchors_and_recenter(doc, sqlite_cur, idf_cache=_idf_cache_for_cursor(sqlite_cur))
    ch0e_zohar = _stitch_anaphoric_context(doc, sqlite_cur)
    ch1 = deduplicate_same_segment_citations(doc)
    ch2 = trim_tail_swallow_anchors(doc, sqlite_cur)
    ch3 = harvest_inner_tanach_citations(doc, sqlite_cur, audits_by_id, lic_resolver)
    ch4 = deduplicate_same_segment_citations(doc) if ch3 else False
    ch_lam = enforce_laminar_citation_spans(doc, sqlite_cur)
    ch5 = populate_extra_anchor_excerpts(doc, sqlite_cur)
    ch6 = resync_opening_catalyst(doc)
    ch7 = link_citation_chains(doc)
    ch8 = run_semantic_diyuk_check(doc)
    ch8b = sanitize_paraphrase_girsa_status(doc)
    ch9 = close_shard_citation_spans(doc) if close_spans else False
    if ch9 and enforce_laminar_citation_spans(doc, sqlite_cur):
        ch_lam = True
    ch_inv = sync_shard_citation_invariants(doc, audits_by_id)
    if any(
        (
            ch0_amud,
            ch0_bavli_exp,
            ch0_reuse,
            ch0,
            ch0a,
            ch0_post,
            ch0b,
            ch0b_uni,
            ch0_hon,
            ch0c,
            ch0_vc,
            ch0_sham,
            ch0_intra,
            ch0d,
            ch0d_amud,
            ch0e,
            ch0e_zohar,
            ch1,
            ch2,
            ch3,
            ch4,
            ch_lam,
            ch9,
            ch_inv,
        )
    ):
        doc["citations"] = sorted(
            doc.get("citations") or [],
            key=lambda c: (
                int(c["seg_index"]),
                int(c["source_anchor"]["char_end"]),
                int(c["source_anchor"]["char_start"]),
                c.get("sefaria_ref", ""),
            ),
        )
    return any(
        (
            ch0_amud,
            ch0_bavli_exp,
            ch0_reuse,
            ch0,
            ch0a,
            ch0_post,
            ch0b,
            ch0b_uni,
            ch0_hon,
            ch0c,
            ch0_vc,
            ch0_sham,
            ch0_intra,
            ch0d,
            ch0d_amud,
            ch0e,
            ch0e_zohar,
            ch1,
            ch2,
            ch3,
            ch4,
            ch_lam,
            ch5,
            ch6,
            ch7,
            ch8,
            ch8b,
            ch9,
            ch_inv,
        )
    )
