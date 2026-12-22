"""Two-Tier Reference Obligation Ledger (`scripts/smlib/obligation_ledger.py`).

Pure Python stdlib module that harvests reference obligations across 4 segment
layers (`rashei_tevos[].expanded_he` with inner construct-`ה` folding & locator
stripping, raw authority aliases, syntactic quote markers, and `glosses_he` naming
classical sources), applies intra-maamar anaphora & `AdaptiveLearningStore` priors,
and enforces Tier 1 discharge on new `--run-dir` imports plus a monotonic ratchet
on existing corpus shards.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Literal

_SCRIPTS_ROOT = str(Path(__file__).resolve().parents[1])
if _SCRIPTS_ROOT not in sys.path:
    sys.path.insert(0, _SCRIPTS_ROOT)

from .adaptive_learning import AdaptiveLearningStore
from .io import search_segments_by_prefix
from .hebrew_norm import (
    STOPWORDS_HE,
    expand_search_abbreviations,
    fold_final_letters,
    matches_with_proclitics,
    norm_quotes,
    norm_search_text,
    skeleton_vav_yod,
    strip_proclitic_prefix,
)
from . import hebrew_ref_data as hrd

__all__ = [
    "DEFAULT_REGISTRY_PATH",
    "fold_construct_he",
    "strip_trailing_locator",
    "load_authority_index",
    "match_authority_with_folding",
    "extract_segment_obligations",
    "audit_maamar_obligations",
    "resolve_locator_obligation",
    "verify_obligations_discharged",
    "check_obligations_ratchet",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY_PATH = ROOT / "local_db" / "authority_cues_registry.json"

_WS_TOK_RE = re.compile(r"\S+")

_ARAMAIC_MARKER_WORDS: frozenset[str] = frozenset(
    {
        "לית",
        "אית",
        "דאית",
        "דלית",
        "עביד",
        "רחמנא",
        "ניסא",
        "לשיקרא",
        "למגנא",
        "קטורא",
        "נהורא",
        "נהורין",
        "מגרמה",
        "בינייהו",
        "עלייהו",
        "תרוייהו",
        "יומין",
        "שבתא",
        "עלמא",
        "אריכתא",
        "דמיא",
        "טעמא",
        "קבילו",
        "מיניה",
        "מיני'",
        "בבעלי'",
    }
)


_SYNTACTIC_QUOTE_MARKERS: frozenset[str] = frozenset(
    {"וגו'", "וגומר", 'וז"ל', 'עכ"ל', 'עכ"ד', 'כמ"ש', 'כמש"נ', "שנאמר", "דכתיב"}
)

_BIBLIOGRAPHIC_FRAME_CUES: frozenset[str] = frozenset(
    {"עיין", "עי'", 'עיי"ש', 'עי"ש', "דברי", "ספר", "מבואר", "כתוב", "איתא", "לשון", "פירוש"}
)

_LOCATOR_TAIL_RE = re.compile(
    r"\s+(?:"
    r"חלק\s+[א-ת\"'׳]{1,4}|"
    r"ח[\"״][א-ת]|"
    r"פרשת\s+[\u05D0-\u05EA\"״'׳]{2,14}|"
    r"פ[\"״׳']\s*[\u05D0-\u05EA\"״'׳]{1,14}|"
    r"דרוש\s+[א-ת\"'׳]{1,4}|"
    r"סי(?:מן|\")?\s*[א-ת\"'׳]{1,6}|"
    r"דף\s+[א-ת\"'׳]{1,5}|"
    r"פרק\s+[א-ת\"'׳]{1,5}|"
    r"אות\s+[א-ת\"'׳]{1,4}"
    r")(?:\s+.*)?$"
)

_GLOSS_CORPUS_STEMS: frozenset[str] = frozenset(
    {"גמרא", "גמ'", "משנה", "מדרש", "זוהר", "פסוק", "תלמוד", "ברייתא", "ירושלמי", "תוספתא", "חגיגה", "ברכות", "שבת"}
)
_BAVLI_HE_LIST = sorted({v for v in hrd.BAVLI_TRACTATES_HE.values() if v}, key=len, reverse=True)
_TANACH_HE_LIST = sorted({v[0] for v in hrd.TANACH_BOOKS_HE.values() if v[0]}, key=len, reverse=True)
_KNOWN_BOOKS_ALT = "|".join(
    re.escape(name)
    for name in (
        *_BAVLI_HE_LIST,
        "בבא",
        *_TANACH_HE_LIST,
        "ישעיה",
        "ירמיה",
        "מדרש רבה",
        "תיקוני הזוהר",
        "תיקוני זוהר",
    )
)
_SPECIFIC_TRACTATE_OR_BOOK_RE = re.compile(
    rf"(?:^|\s)[ובלכמשה]?(?:גמרא\s+[בל]?(?:{'|'.join(re.escape(t) for t in _BAVLI_HE_LIST)}|בבא)|"
    rf"{_KNOWN_BOOKS_ALT})"
)
del _BAVLI_HE_LIST, _TANACH_HE_LIST, _KNOWN_BOOKS_ALT


def _norm_tok(text: str) -> str:
    return norm_quotes(text or "").strip(".,;:?!()[]”’“‘ \t\n")


def fold_construct_he(phrase: str) -> str:
    """Fold definite article `ה` on non-initial construct words (`תיקוני הזוהר` <-> `תיקוני זוהר`)."""
    words = [_norm_tok(w) for w in (phrase or "").split() if _norm_tok(w)]
    if len(words) < 2:
        return " ".join(words)
    out = [words[0]]
    for w in words[1:]:
        if len(w) >= 4 and w.startswith("ה"):
            out.append(w[1:])
        else:
            out.append(w)
    return " ".join(out)


def strip_trailing_locator(phrase: str) -> tuple[str, str]:
    """Split a work+locator phrase (`יערות דבש חלק ב`) into `(work_stem, locator_tail)`."""
    s = " ".join(_norm_tok(phrase).split())
    m = _LOCATOR_TAIL_RE.search(s)
    if not m:
        return s, ""
    work = s[: m.start()].strip()
    loc = m.group(0).strip()
    return (work or s), loc


def load_authority_index(
    registry_path: Path | None = None,
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Load prefix-free authority lookup keyed by both raw and construct-`ה`-folded aliases."""
    p = Path(registry_path) if registry_path is not None else DEFAULT_REGISTRY_PATH
    if not p.exists():
        return {}, set()
    reg = json.loads(p.read_text(encoding="utf-8"))
    alias_lookup: dict[str, dict[str, Any]] = {}
    non_source: set[str] = set()
    for ent in reg.get("authorities") or []:
        st = str(ent.get("status") or "active")
        if st == "non_source":
            for al in ent.get("aliases_he") or []:
                na = _norm_tok(str(al))
                if na:
                    non_source.add(na)
            continue
        if st != "active":
            continue
        for al in ent.get("aliases_he") or []:
            na = _norm_tok(str(al))
            if not na:
                continue
            work_only, _ = strip_trailing_locator(na)
            for variant in {na, fold_construct_he(na), work_only, fold_construct_he(work_only)}:
                if variant:
                    alias_lookup.setdefault(variant, ent)
    return alias_lookup, non_source


def match_authority_with_folding(
    phrase: str,
    alias_lookup: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], str] | None:
    """Match `phrase` against `alias_lookup` using proclitic stripping, inner-`ה` folding, and locator stripping."""
    cleaned = _norm_tok(phrase)
    if not cleaned:
        return None
    work_only, loc_tail = strip_trailing_locator(cleaned)
    candidates = [
        cleaned,
        fold_construct_he(cleaned),
        work_only,
        fold_construct_he(work_only),
    ]
    for cand in candidates:
        if not cand:
            continue
        hit = strip_proclitic_prefix(cand, alias_lookup, allow_leading_he_drop=True)
        if hit is not None:
            ent = alias_lookup.get(hit[1])
            if ent is not None:
                return ent, loc_tail
    return None


def _has_bibliographic_frame(raw: str, cs: int, ce: int) -> tuple[bool, str]:
    pre = raw[max(0, cs - 24) : cs]
    post = raw[ce : min(len(raw), ce + 32)]
    pre_toks = [_norm_tok(t) for t in pre.split()][-3:]
    post_toks = [_norm_tok(t) for t in post.split()][:4]
    has_pre = any(matches_with_proclitics(t, _BIBLIOGRAPHIC_FRAME_CUES) for t in pre_toks if t)
    m_loc = _LOCATOR_TAIL_RE.search(" " + " ".join(post_toks))
    loc_str = m_loc.group(0).strip() if m_loc else ""
    has_post_cue = any(_norm_tok(t) in ('עיי"ש', 'עי"ש', 'ז"ל', 'עכ"ל') for t in post_toks)
    return bool(has_pre or loc_str or has_post_cue), loc_str


def extract_segment_obligations(
    seg: dict[str, Any],
    *,
    alias_lookup: dict[str, dict[str, Any]],
    store: AdaptiveLearningStore,
    sqlite_cur: sqlite3.Cursor,
    non_source_aliases: set[str] | None = None,
    ner_spans: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Harvest Tier 1 and Tier 2 reference obligations from one segment."""
    raw = str(seg.get("source_raw") or "")
    if not raw.strip():
        return []
    si = int(seg.get("seg_index") or 0)
    non_src = non_source_aliases or set()
    non_citational = store.get_active_set("authority_cue", "non_citational_cues")
    idiom_df_cutoff = store.get_obligation_threshold("register_idiom_min_df", 15.0)

    obligations: list[dict[str, Any]] = []
    seen_spans: set[tuple[int, int, str]] = set()

    # 1. Layer A: rashei_tevos expansions (e.g. תקה"ז -> תיקוני הזוהר, ביע"ד -> ביערות דבש, יש"מ -> ישמח משה)
    #    and explicit syntactic quote markers (וגו', וז"ל, עכ"ל, כמ"ש)
    for rt in seg.get("rashei_tevos") or []:
        cs = int(rt.get("char_start") or 0)
        ce = int(rt.get("char_end") or 0)
        abbr = _norm_tok(str(rt.get("abbr") or ""))
        exp = _norm_tok(str(rt.get("expanded_he") or ""))
        if not abbr or abbr in non_src or abbr in non_citational:
            continue

        auth_hit = match_authority_with_folding(abbr, alias_lookup) or (
            match_authority_with_folding(exp, alias_lookup) if exp else None
        )
        if auth_hit is not None:
            ent, loc_in_phrase = auth_hit
            has_frame, post_loc = _has_bibliographic_frame(raw, cs, ce)
            locator = loc_in_phrase or post_loc
            tier = (
                "tier1" if (has_frame or ent.get("category") != "tanach") and (has_frame or len(abbr) >= 4) else "tier2"
            )
            if has_frame or locator:
                tier = "tier1"
            key = (cs // 6, ce // 6, str(ent["authority_id"]))
            if key not in seen_spans:
                seen_spans.add(key)
                obligations.append(
                    {
                        "seg_index": si,
                        "char_start": cs,
                        "char_end": ce,
                        "surface_he": raw[cs:ce],
                        "expanded_he": exp,
                        "channel": "rt_authority",
                        "tier": tier,
                        "authority_id": str(ent["authority_id"]),
                        "category": str(ent.get("category") or ""),
                        "sefaria_book_prefixes": list(ent.get("sefaria_book_prefixes") or []),
                        "locator_he": locator,
                        "is_anaphoric": False,
                    }
                )
            continue

        if abbr in _SYNTACTIC_QUOTE_MARKERS or strip_proclitic_prefix(abbr, _SYNTACTIC_QUOTE_MARKERS) is not None:
            key = (cs // 6, ce // 6, "syntactic_marker")
            if key not in seen_spans:
                seen_spans.add(key)
                obligations.append(
                    {
                        "seg_index": si,
                        "char_start": cs,
                        "char_end": ce,
                        "surface_he": raw[cs:ce],
                        "expanded_he": exp,
                        "channel": "syntactic_quote_marker",
                        "tier": "tier2",
                        "authority_id": f"marker:{abbr}",
                        "category": "",
                        "sefaria_book_prefixes": [],
                        "locator_he": "",
                        "is_anaphoric": False,
                    }
                )

    # 2. Layer B: raw authority aliases (1..3 word windows)
    raw_toks = [(m.start(), m.end(), m.group(0)) for m in _WS_TOK_RE.finditer(raw)]
    n_rt = len(raw_toks)
    consumed: set[int] = set()
    for i in range(n_rt):
        if i in consumed:
            continue
        for span_len in (3, 2, 1):
            if i + span_len > n_rt:
                continue
            phrase = " ".join(_norm_tok(raw_toks[i + k][2]) for k in range(span_len))
            if not phrase or phrase in non_src or phrase in non_citational:
                continue
            auth_hit = match_authority_with_folding(phrase, alias_lookup)
            if auth_hit is None:
                continue
            ent, loc_in_phrase = auth_hit
            ts = raw_toks[i][0]
            te = raw_toks[i + span_len - 1][1]
            key = (ts // 6, te // 6, str(ent["authority_id"]))
            for k in range(span_len):
                consumed.add(i + k)
            if key in seen_spans:
                break
            seen_spans.add(key)
            has_frame, post_loc = _has_bibliographic_frame(raw, ts, te)
            locator = loc_in_phrase or post_loc
            tier = "tier1" if (has_frame or locator) else "tier2"
            obligations.append(
                {
                    "seg_index": si,
                    "char_start": ts,
                    "char_end": te,
                    "surface_he": raw[ts:te],
                    "expanded_he": "",
                    "channel": "raw_authority",
                    "tier": tier,
                    "authority_id": str(ent["authority_id"]),
                    "category": str(ent.get("category") or ""),
                    "sefaria_book_prefixes": list(ent.get("sefaria_book_prefixes") or []),
                    "locator_he": locator,
                    "is_anaphoric": False,
                }
            )
            break

    # 3. Layer C: glosses_he explicitly naming classical sources (`בגמרא בחגיגה`)
    for gl in seg.get("glosses_he") or []:
        gs = int(gl.get("char_start") or 0)
        ge = int(gl.get("char_end") or 0)
        phrase_he = str(gl.get("phrase_he") or "")
        gloss_he = str(gl.get("gloss_he") or "")
        if not gloss_he:
            continue
        has_corpus_word = any(matches_with_proclitics(_norm_tok(w), _GLOSS_CORPUS_STEMS) for w in gloss_he.split())
        gl_auth = None
        g_toks = [_norm_tok(w) for w in gloss_he.split() if _norm_tok(w)]
        for idx_g in range(len(g_toks)):
            for sl in (3, 2, 1):
                if idx_g + sl <= len(g_toks):
                    hit = match_authority_with_folding(" ".join(g_toks[idx_g : idx_g + sl]), alias_lookup)
                    if hit is not None:
                        gl_auth = hit[0]
                        break
            if gl_auth is not None:
                break

        if not has_corpus_word and gl_auth is None:
            continue

        is_specific = bool(_SPECIFIC_TRACTATE_OR_BOOK_RE.search(gloss_he)) or (
            gl_auth is not None and gl_auth.get("authority_id") not in ("zohar", "midrash")
        )
        # Check whether a non-specific stratum gloss (`בזוהר`) is a ubiquitous register idiom
        is_register_idiom = False
        if not is_specific and sqlite_cur is not None and phrase_he:
            q_terms = [
                norm_search_text(w)
                for w in expand_search_abbreviations(phrase_he).split()
                if len(norm_search_text(w)) >= 2 and norm_search_text(w) not in STOPWORDS_HE
            ]
            if q_terms:
                try:
                    fts_q = " ".join(f'"{t}"' for t in q_terms[:4])
                    df_rows = sqlite_cur.execute(
                        "SELECT 1 FROM segments_fts WHERE he_consonants MATCH ? LIMIT 30",
                        (fts_q,),
                    ).fetchall()
                    if len(df_rows) > idiom_df_cutoff:
                        is_register_idiom = True
                except sqlite3.Error:
                    pass

        obligations.append(
            {
                "seg_index": si,
                "char_start": gs,
                "char_end": ge,
                "surface_he": phrase_he,
                "expanded_he": gloss_he,
                "channel": "register_idiom" if is_register_idiom else "gloss_source_ref",
                "tier": "tier2"
                if is_register_idiom
                else ("tier1" if (is_specific and gl_auth is not None) else "tier2"),
                "authority_id": str(gl_auth["authority_id"]) if gl_auth else "gloss_named_source",
                "category": str(gl_auth.get("category") or "") if gl_auth else "",
                "sefaria_book_prefixes": list(gl_auth.get("sefaria_book_prefixes") or []) if gl_auth else [],
                "locator_he": "",
                "is_anaphoric": False,
            }
        )

    # 3b. Layer E: Unattributed 3+ word Aramaic maxims (Tier 2 lookup obligations)
    idx_a = 0
    while idx_a < n_rt - 2:
        run_end = idx_a
        aram_hits = 0
        while run_end < n_rt:
            wt = _norm_tok(raw_toks[run_end][2])
            wt_cons = re.sub(r"[^\u05D0-\u05EA']", "", wt)
            is_aram = wt_cons in _ARAMAIC_MARKER_WORDS or (
                len(wt_cons) >= 4 and wt_cons.endswith(("א", "ין", "יה", "נא", "תא")) and wt_cons not in STOPWORDS_HE
            )
            if is_aram:
                aram_hits += 1
                run_end += 1
            elif run_end > idx_a and len(wt_cons) <= 3 and run_end + 1 < n_rt:
                nxt_c = re.sub(r"[^\u05D0-\u05EA']", "", _norm_tok(raw_toks[run_end + 1][2]))
                if nxt_c in _ARAMAIC_MARKER_WORDS or (len(nxt_c) >= 4 and nxt_c.endswith(("א", "ין", "תא"))):
                    run_end += 1
                else:
                    break
            else:
                break
        if run_end - idx_a >= 3 and aram_hits >= 2:
            acs = raw_toks[idx_a][0]
            ace = raw_toks[min(run_end - 1, idx_a + 5)][1]
            if not any(max(acs, int(o["char_start"])) < min(ace, int(o["char_end"])) for o in obligations):
                obligations.append(
                    {
                        "seg_index": si,
                        "char_start": acs,
                        "char_end": ace,
                        "surface_he": raw[acs:ace],
                        "expanded_he": "",
                        "channel": "aramaic_maxim",
                        "tier": "tier2",
                        "authority_id": "aramaic_maxim",
                        "category": "",
                        "sefaria_book_prefixes": [],
                        "locator_he": "",
                        "is_anaphoric": False,
                    }
                )
            idx_a = run_end
        else:
            idx_a += 1

    # 4. Layer D: Sefaria/berel-linker-ner + he_subref_ner spans (`Cit` / `Per`)
    eff_ner = ner_spans if ner_spans is not None else list(seg.get("_linker_ner_spans") or [])
    existing_ranges = [(int(o["char_start"]), int(o["char_end"])) for o in obligations]
    for nsp in eff_ner:
        if not isinstance(nsp, dict):
            continue
        cs = int(nsp.get("char_start") or 0)
        ce = int(nsp.get("char_end") or 0)
        if ce <= cs or cs < 0 or ce > len(raw):
            continue
        lbl = str(nsp.get("label") or "").strip()
        sc = float(nsp.get("score") or 0.0)
        if lbl not in ("Cit", "Per"):
            continue
        surf = _norm_tok(str(nsp.get("surface_he") or raw[cs:ce]))
        if not surf or surf in non_src or surf in non_citational:
            continue
        if re.match(r'^תר[עפ]["״]?[א-ת]?$', surf):
            continue
        if any(max(cs, ecs) < min(ce, ece) for ecs, ece in existing_ranges):
            continue

        work_he = _norm_tok(str(nsp.get("work_he") or ""))
        loc_he = _norm_tok(str(nsp.get("locator_he") or ""))
        auth_hit = (match_authority_with_folding(work_he, alias_lookup) if work_he else None) or (
            match_authority_with_folding(surf, alias_lookup)
        )
        has_frame, post_loc = _has_bibliographic_frame(raw, cs, ce)
        eff_loc = loc_he or post_loc

        if auth_hit is not None:
            ent, loc_from_match = auth_hit
            eff_loc = eff_loc or loc_from_match
            aid = str(ent["authority_id"])
            key = (cs // 6, ce // 6, aid)
            if key in seen_spans:
                continue
            seen_spans.add(key)
            existing_ranges.append((cs, ce))
            tier = "tier1" if (has_frame or eff_loc) else "tier2"
            obligations.append(
                {
                    "seg_index": si,
                    "char_start": cs,
                    "char_end": ce,
                    "surface_he": raw[cs:ce],
                    "expanded_he": work_he or str(ent.get("authority_id") or ""),
                    "channel": f"linker_ner_{lbl.lower()}",
                    "tier": tier,
                    "authority_id": aid,
                    "category": str(ent.get("category") or ""),
                    "sefaria_book_prefixes": list(ent.get("sefaria_book_prefixes") or []),
                    "locator_he": eff_loc,
                    "is_anaphoric": False,
                }
            )
            continue

        if lbl == "Cit" and sc >= 0.75:
            stem_key = _norm_tok(work_he or surf)
            aid = f"ner_cit:{stem_key}"
            key = (cs // 6, ce // 6, aid)
            if key in seen_spans:
                continue
            seen_spans.add(key)
            existing_ranges.append((cs, ce))
            tier = "tier1" if (eff_loc and sc >= 0.85) else "tier2"
            obligations.append(
                {
                    "seg_index": si,
                    "char_start": cs,
                    "char_end": ce,
                    "surface_he": raw[cs:ce],
                    "expanded_he": work_he,
                    "channel": "linker_ner_cit",
                    "tier": tier,
                    "authority_id": aid,
                    "category": "",
                    "sefaria_book_prefixes": [],
                    "locator_he": eff_loc,
                    "is_anaphoric": False,
                }
            )
        elif lbl == "Per" and sc >= 0.80 and (has_frame or eff_loc):
            aid = f"ner_per:{surf}"
            key = (cs // 6, ce // 6, aid)
            if key in seen_spans:
                continue
            seen_spans.add(key)
            existing_ranges.append((cs, ce))
            obligations.append(
                {
                    "seg_index": si,
                    "char_start": cs,
                    "char_end": ce,
                    "surface_he": raw[cs:ce],
                    "expanded_he": surf,
                    "channel": "linker_ner_per",
                    "tier": "tier2",
                    "authority_id": aid,
                    "category": "",
                    "sefaria_book_prefixes": [],
                    "locator_he": eff_loc,
                    "is_anaphoric": False,
                }
            )

    obligations.sort(key=lambda o: (o["char_start"], o["char_end"]))
    return obligations


def _is_obligation_covered(
    ob: dict[str, Any],
    seg_cits: list[dict[str, Any]],
    seg_self_refs: list[dict[str, Any]],
    unresolved_by_cid: set[str],
) -> str | None:
    cs = int(ob["char_start"])
    ce = int(ob["char_end"])
    prefixes = [p.rstrip("%").lower() for p in (ob.get("sefaria_book_prefixes") or []) if p]
    channel = str(ob.get("channel") or "")

    # Self-reference discharge
    for sr in seg_self_refs:
        anc = sr.get("source_anchor") or {}
        scs, sce = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
        if max(cs - 20, scs) < min(ce + 60, sce):
            return "discharged_by_selfref"

    win_lo = max(0, cs - 55)
    win_hi = ce + 95
    if channel == "syntactic_quote_marker":
        win_lo = max(0, cs - 110)
        win_hi = ce + 110

    for cit in seg_cits:
        sref_low = str(cit.get("sefaria_ref") or "").lower()
        cid = str(cit.get("citation_id") or "")
        is_unres = cit.get("source_text_available") is False or cid in unresolved_by_cid
        for anc in [cit.get("source_anchor") or {}] + list(cit.get("extra_anchors") or []):
            acs, ace = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
            if max(win_lo, acs) >= min(win_hi, ace):
                continue
            if prefixes and channel in ("rt_authority", "raw_authority"):
                # Require work prefix or category consistency when authority prefixes are known
                cat = str(cit.get("category") or "")
                ob_cat = str(ob.get("category") or "")
                matches_pref = any(sref_low.startswith(pref) for pref in prefixes)
                if not matches_pref and not is_unres and ob_cat and cat != ob_cat:
                    continue
            return "discharged_by_unresolved" if is_unres else "discharged_by_citation"
    return None


def audit_maamar_obligations(
    doc: dict[str, Any],
    *,
    store: AdaptiveLearningStore,
    sqlite_cur: sqlite3.Cursor,
    alias_lookup: dict[str, dict[str, Any]] | None = None,
    non_source_aliases: set[str] | None = None,
    unresolved_ids: set[str] | None = None,
    ner_spans_by_seg: dict[int, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Extract and evaluate all segment obligations across a maamar with intra-maamar anaphora."""
    if alias_lookup is None:
        alias_lookup, loaded_non_src = load_authority_index()
        if non_source_aliases is None:
            non_source_aliases = loaded_non_src

    cits_by_seg: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for c in doc.get("citations") or []:
        cits_by_seg[int(c.get("seg_index") or 0)].append(c)
    srefs_by_seg: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for sr in doc.get("self_refs") or []:
        srefs_by_seg[int(sr.get("seg_index") or 0)].append(sr)

    waived = store.get_active_set("obligation_ledger", "waived_obligations")
    unres_cids = unresolved_ids or set()

    discharged_auths: set[str] = set()
    discharged_phrases: set[str] = set()
    all_obs: list[dict[str, Any]] = []

    mid = str(doc.get("maamar_id") or "")
    for seg in doc.get("segments") or []:
        si = int(seg.get("seg_index") or 0)
        scits = cits_by_seg.get(si, [])
        ssrefs = srefs_by_seg.get(si, [])
        seg_obs = extract_segment_obligations(
            seg,
            alias_lookup=alias_lookup,
            non_source_aliases=non_source_aliases,
            store=store,
            sqlite_cur=sqlite_cur,
            ner_spans=(ner_spans_by_seg.get(si) if ner_spans_by_seg is not None else None),
        )
        for ob in seg_obs:
            aid = str(ob.get("authority_id") or "")
            surf_key = norm_search_text(fold_final_letters(str(ob.get("surface_he") or "")))
            span_waiver_key = f"{mid}:{si}:{surf_key}" if (mid and surf_key) else ""
            cov = _is_obligation_covered(ob, scits, ssrefs, unres_cids)
            if cov is not None:
                ob["status"] = cov
                if aid and not aid.startswith("marker:") and aid != "gloss_named_source":
                    discharged_auths.add(aid)
                if surf_key:
                    discharged_phrases.add(surf_key)
            elif ob["channel"] == "register_idiom":
                ob["status"] = "discharged_as_register_idiom"
            elif f"{ob['channel']}:{surf_key}" in waived or (span_waiver_key and span_waiver_key in waived):
                ob["status"] = "discharged_by_waiver"
            elif not ob.get("locator_he") and (
                (aid in discharged_auths and ob["tier"] == "tier2") or (surf_key and surf_key in discharged_phrases)
            ):
                ob["is_anaphoric"] = True
                ob["status"] = "discharged_by_anaphora"
            else:
                ob["status"] = "undischarged"
            all_obs.append(ob)

    undischarged_t1 = [o for o in all_obs if o["status"] == "undischarged" and o["tier"] == "tier1"]
    undischarged_t2 = [o for o in all_obs if o["status"] == "undischarged" and o["tier"] == "tier2"]
    return {
        "maamar_id": str(doc.get("maamar_id") or ""),
        "total_obligations": len(all_obs),
        "tier1_undischarged_count": len(undischarged_t1),
        "tier2_undischarged_count": len(undischarged_t2),
        "obligations": all_obs,
        "tier1_undischarged": undischarged_t1,
        "tier2_undischarged": undischarged_t2,
    }


def resolve_locator_obligation(
    clause_raw: str,
    book_prefixes: list[str],
    sqlite_cur: sqlite3.Cursor,
    *,
    locator_prefix_override: str = "",
    low_overlap_locator_policy: Literal["blind_first", "explicit_locus"] = "blind_first",
    limit: int = 3,
) -> dict[str, Any]:
    """Resolve a locator-scoped allusion (`יע\"ד ח\"ב דרוש א'`) via scoped SQLite FTS/overlap.

    Honors D2: returns `blind_review_top3` when overlap is low under `blind_first`, falling back
    to `explicit_locus` (with real canonical excerpt) only when policy allows or after blind review.
    """
    prefixes = [locator_prefix_override] if locator_prefix_override else list(book_prefixes)
    prefixes = [p for p in prefixes if p]
    if not prefixes:
        return {"resolution": "unresolved", "candidates": []}

    q_terms = [
        norm_search_text(expand_search_abbreviations(w, include_aramaic=True)) for w in (clause_raw or "").split()
    ]
    clean_terms = []
    for qt in q_terms:
        clean_terms.extend(part for part in qt.split() if len(part) >= 2 and part not in STOPWORDS_HE)
    unique_terms = list(dict.fromkeys(clean_terms))
    q_skels = {fold_final_letters(skeleton_vav_yod(t)) for t in unique_terms}

    candidates: list[dict[str, Any]] = []
    for pref in prefixes:
        rows = search_segments_by_prefix(sqlite_cur, pref, unique_terms)
        for sref, surl, _cat, he_txt, he_ref in rows:
            if not he_txt:
                continue
            t_skels = {
                fold_final_letters(skeleton_vav_yod(w))
                for w in norm_search_text(expand_search_abbreviations(he_txt, include_aramaic=True)).split()
                if len(w) >= 2
            }
            ov = (len(q_skels & t_skels) / max(1, len(q_skels))) if q_skels else 0.0
            candidates.append(
                {
                    "sefaria_ref": str(sref),
                    "sefaria_url": str(surl or ""),
                    "he_ref": str(he_ref or ""),
                    "canonical_excerpt_he": str(he_txt)[:560],
                    "stem_overlap": round(ov, 4),
                }
            )

    strong = [c for c in candidates if c["stem_overlap"] >= 0.35]
    pool = strong if strong else (candidates if low_overlap_locator_policy in ("blind_first", "explicit_locus") else [])
    pool.sort(key=lambda c: (-c["stem_overlap"], c["sefaria_ref"]))
    top = pool[:limit]
    if not top:
        return {"resolution": "unresolved", "candidates": []}
    best = top[0]
    if best["stem_overlap"] >= 0.45:
        return {"resolution": "auto_accepted", "selected": best, "candidates": top}
    if low_overlap_locator_policy == "explicit_locus":
        return {"resolution": "explicit_locus", "selected": best, "candidates": top}
    return {"resolution": "blind_review_top3", "candidates": top}


def verify_obligations_discharged(
    docs: list[dict[str, Any]],
    *,
    store: AdaptiveLearningStore,
    sqlite_cur: sqlite3.Cursor,
    registry_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate Tier 1 and Tier 2 obligation discharge across a list of maamar shards."""
    alias_lookup, non_src = load_authority_index(registry_path)
    t1_missing: list[dict[str, Any]] = []
    t2_missing: list[dict[str, Any]] = []
    by_channel: Counter[str] = Counter()
    for doc in docs:
        res = audit_maamar_obligations(
            doc,
            alias_lookup=alias_lookup,
            non_source_aliases=non_src,
            store=store,
            sqlite_cur=sqlite_cur,
        )
        for ob in res["tier1_undischarged"]:
            t1_missing.append({"maamar_id": res["maamar_id"], **ob})
            by_channel[str(ob["channel"])] += 1
        t2_missing.extend({"maamar_id": res["maamar_id"], **ob} for ob in res["tier2_undischarged"])
    return {
        "tier1_undischarged_count": len(t1_missing),
        "tier2_undischarged_count": len(t2_missing),
        "tier1_by_channel": dict(sorted(by_channel.items())),
        "tier1_undischarged": t1_missing,
        "tier2_undischarged": t2_missing,
    }


def check_obligations_ratchet(
    summary: dict[str, Any],
    baseline_path: Path,
) -> tuple[bool, str]:
    """Enforce monotonically non-increasing Tier 1 undischarged obligation counts against a baseline."""
    if not baseline_path.exists():
        return True, "no_baseline_file"
    base = json.loads(baseline_path.read_text(encoding="utf-8"))
    prev_total = int(base.get("tier1_undischarged_count", 0))
    cur_total = int(summary.get("tier1_undischarged_count", 0))
    if cur_total > prev_total:
        return False, f"Tier 1 undischarged obligations regressed: {cur_total} > baseline {prev_total}"
    prev_by_ch = base.get("tier1_by_channel") or {}
    cur_by_ch = summary.get("tier1_by_channel") or {}
    for ch, cnt in cur_by_ch.items():
        if ch in prev_by_ch and int(cnt) > int(prev_by_ch[ch]):
            return False, f"Tier 1 channel {ch!r} regressed: {cnt} > baseline {prev_by_ch[ch]}"
    return True, f"ratchet_ok ({cur_total} <= {prev_total})"
