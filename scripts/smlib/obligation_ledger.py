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
from collections.abc import Mapping, Sequence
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
from .schemas import ExplicitQuoteCueWindow
from .adaptive_patterns import compile_adaptive_regex, load_effective_pattern_tuple_from_disk
from .io import search_segments_by_prefix
from .logging_utils import get_logger
from .hebrew_norm import (
    PLENE_TITLE_PAIRS,
    STOPWORDS_HE,
    expand_search_abbreviations,
    fold_final_letters,
    matches_with_proclitics,
    norm_quotes,
    norm_search_text,
    skeleton_vav_yod,
    is_valid_proclitic_prefix,
    strip_proclitic_prefix,
    strip_proclitics,
)
from . import hebrew_ref_data as hrd

__all__ = [
    "DEFAULT_REGISTRY_PATH",
    "fold_construct_he",
    "fold_title_plene",
    "is_postpositive_authority_span",
    "iter_explicit_quote_cue_windows",
    "iter_explicit_verse_cue_windows",
    "mine_and_record_note88_pattern_feedback",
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


log = get_logger("obligation_ledger")


def _norm_tok(text: str) -> str:
    return norm_quotes(text or "").strip(".,;:?!()[]”’“‘ \t\n")


_QUOTE_CUE_STRATA_SPECS: tuple[tuple[Literal["tanach", "rabbinic", "liturgy_targum"], str], ...] = (
    ("tanach", "tanach_explicit_verse_cues_he"),
    ("rabbinic", "rabbinic_explicit_quote_cues_he"),
    ("liturgy_targum", "liturgy_targum_explicit_quote_cues_he"),
)


def _scope_for_quote_cue(
    stratum_id: Literal["tanach", "rabbinic", "liturgy_targum"],
    cue_surf: str,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Derive `(target_categories, target_prefixes)` for a matched explicit quote-introducer surface."""
    norm_c = norm_quotes(cue_surf)
    if stratum_id == "tanach":
        return (("tanach",), ())
    if stratum_id == "rabbinic":
        if "זוה" in norm_c or "זהר" in norm_c:
            return (("zohar_kabbalah",), ("Zohar%", "Tikkunei Zohar%", "Zohar Chadash%"))
        if "מדרש" in norm_c:
            return (("midrash_aggadah", "midrash_halacha"), ())
        if "גמ" in norm_c or "תניא" in norm_c or "תנן" in norm_c:
            return (("bavli", "mishnah_tosefta", "yerushalmi"), ())
        return (("bavli", "mishnah_tosefta", "midrash_aggadah", "midrash_halacha", "yerushalmi"), ())
    if "תרגום" in norm_c or "תרגם" in norm_c or "מתרגמ" in norm_c or "אונקלוס" in norm_c:
        return (("tanach", "rishonim"), ("Onkelos%", "Targum%"))
    return (("liturgy",), ("Siddur%", "Machzor%", "Pesach Haggadah%", "Kitzur%"))


def iter_explicit_quote_cue_windows(
    raw: str,
    *,
    learning_path: Path | None = None,
) -> list[ExplicitQuoteCueWindow]:
    """Yield typed `ExplicitQuoteCueWindow` records across Tanach, Rabbinic, and Liturgical/Targumic quote cues."""
    if not raw:
        return []
    from .adaptive_patterns import load_effective_pattern_set_from_disk, load_effective_pattern_tuple_from_disk

    active_subj_verbs = load_effective_pattern_set_from_disk(
        "tanach_verse_cue_subject_verbs_he",
        learning_path=learning_path,
    )
    gloss_stops = {
        norm_quotes(g)
        for g in load_effective_pattern_set_from_disk("verse_quote_gloss_stop_cues_he", learning_path=learning_path)
    }

    windows: list[ExplicitQuoteCueWindow] = []
    seen_cue_starts: set[int] = set()
    for stratum_id, pat_id in _QUOTE_CUE_STRATA_SPECS:
        cues = sorted(
            load_effective_pattern_tuple_from_disk(pat_id, learning_path=learning_path),
            key=len,
            reverse=True,
        )
        if not cues:
            continue
        cue_alt = "|".join(re.escape(norm_quotes(c)).replace(r"\"", '["״]').replace(r"\'", "['׳]") for c in cues)
        cue_re = re.compile(rf"(?:^|[\s,(\[])([ובלכמשד]{{0,2}})(?:{cue_alt})(?=\s)")
        for m_qc in cue_re.finditer(raw):
            vcs = m_qc.start()
            while vcs < m_qc.end() and raw[vcs] in " \t\n,([":
                vcs += 1
            vce = m_qc.end()
            if any(abs(vcs - prev_s) <= 2 for prev_s in seen_cue_starts):
                continue
            cue_surf = raw[vcs:vce].strip()
            if stratum_id == "tanach" and cue_surf.endswith("הכתוב") and len(cue_surf.split()) == 1:
                pre_words = norm_search_text(raw[max(0, vcs - 18) : vcs], expand_abbr=False).split()
                if pre_words and pre_words[-1] in active_subj_verbs:
                    continue
            tail = raw[vce : min(len(raw), vce + 160)]
            ws_pos = 0
            while ws_pos < len(tail) and tail[ws_pos].isspace():
                ws_pos += 1
            if ws_pos < len(tail) and tail[ws_pos] == "(":
                cp = tail.find(")", ws_pos)
                if 0 < cp <= 28:
                    ws_pos = cp + 1
                    while ws_pos < len(tail) and tail[ws_pos].isspace():
                        ws_pos += 1
            sub_tail = tail[ws_pos:]
            q_base = vce + ws_pos
            tok_matches: list[tuple[int, int, str, str]] = []
            stopped_gloss_tok = ""
            max_toks = 14 if stratum_id == "tanach" else 18
            for tm in re.finditer(r"\S+", sub_tail):
                rt = tm.group(0)
                from .hebrew_norm import expand_piotrkow_contractions as _exp_pc_ol

                clean_rt = _exp_pc_ol(norm_quotes(rt.strip('.,;:?!()[]"״“”‘’')))
                if not clean_rt or clean_rt in ("וגו'", "וגו׳", "וכו'", "וכו׳"):
                    break
                if clean_rt in gloss_stops:
                    stopped_gloss_tok = clean_rt
                    break
                tok_matches.append((q_base + tm.start(), q_base + tm.end(), rt, clean_rt))
                if (
                    any(rt.endswith(p) for p in (",", ".", ";", ":", "?", "!", ")", "]"))
                    or len(tok_matches) >= max_toks
                ):
                    break
            if len(tok_matches) >= 3:
                seen_cue_starts.add(vcs)
                t_cats, t_prefs = _scope_for_quote_cue(stratum_id, cue_surf)
                windows.append(
                    ExplicitQuoteCueWindow(
                        stratum_id=stratum_id,
                        cue_char_start=vcs,
                        cue_char_end=vce,
                        cue_surface_he=cue_surf,
                        target_categories=t_cats,
                        target_prefixes=t_prefs,
                        tokens=tuple(tok_matches),
                        stopped_gloss_token=stopped_gloss_tok,
                    )
                )
    windows.sort(key=lambda w: (w.cue_char_start, w.cue_char_end))
    return windows


def iter_explicit_verse_cue_windows(
    raw: str,
    *,
    learning_path: Path | None = None,
) -> list[tuple[int, int, str, list[tuple[int, int, str, str]], str]]:
    """Backward-compatible Tanach slice of `iter_explicit_quote_cue_windows`."""
    return [
        (w.cue_char_start, w.cue_char_end, w.cue_surface_he, list(w.tokens), w.stopped_gloss_token)
        for w in iter_explicit_quote_cue_windows(raw, learning_path=learning_path)
        if w.stratum_id == "tanach"
    ]


def fold_title_plene(phrase: str) -> str:
    """Normalize common plene/defective rabbinic book-title head words (`ליקוטי` <-> `לקוטי`)."""
    words = [_norm_tok(w) for w in (phrase or "").split() if _norm_tok(w)]
    if not words:
        return ""
    out: list[str] = []
    for w in words:
        replaced = w
        for plene_w, def_w in PLENE_TITLE_PAIRS:
            if w == plene_w:
                replaced = def_w
                break
            if (
                len(w) > len(plene_w)
                and w.endswith(plene_w)
                and w[: -len(plene_w)] in ("ב", "ל", "מ", "ה", "ו", "כ", "ש", "ד", "מה", "לה", "בה")
            ):
                replaced = w[: -len(plene_w)] + def_w
                break
        out.append(replaced)
    return " ".join(out)


def is_postpositive_authority_span(raw: str, cs: int, ce: int) -> tuple[bool, int]:
    """Return `(True, cue_char_start)` when `raw[cs:ce]` is a postpositive clause-closing attribution."""
    if not raw or cs <= 0 or ce > len(raw):
        return False, cs
    tail = raw[ce : min(len(raw), ce + 24)]
    surf_nq = norm_quotes(raw[cs:ce]).strip()
    # Fused `כב<Authority>` / `וכב<Authority>` (`כבמדרש`, `כבזוה"ק`, `כברש"י`) closing an open >=2-word clause
    if surf_nq.startswith(("כב", "וכב")) and len(surf_nq) >= 5:
        pre_clause_full = re.split(r"[.?!,:;]", raw[max(0, cs - 80) : cs])[-1]
        pre_words_f = [w for w in pre_clause_full.split() if len(_norm_tok(w)) >= 2]
        if (
            len(pre_words_f) >= 2
            and _norm_tok(pre_words_f[-1]) not in ("איתא", "מבואר", "מפורש", "נראה", "הנה", "דהנה", "והנה")
            and bool(re.match(r"^(?:\s*[,.;:?!)]|\s+ו[א-ת\"״'׳]{2,})", tail))
        ):
            return True, cs
    # Allow optional trailing honorific `ז"ל`/`שם` or 1-word parsha/book/section locator (`בראשית,`, `בהקדמתו,`, `בפרשתנו,`) before closing punctuation
    m_close = re.match(
        r"^(?:\s+(?:ז[\"״]ל|זצ[\"״]ל|שם|בהקדמתו|בפרשתנו|בפ[\"״׳']\s*[א-ת]{2,9}|בראשית|שמות|ויקרא|במדבר|דברים|ח[\"״][א-ד]))?\s*[,.;:?!)]",
        tail,
    )
    if m_close is None:
        return False, cs
    pre = raw[max(0, cs - 28) : cs]
    pre_stripped = pre.rstrip()
    if not pre_stripped:
        return False, cs
    cues = load_effective_pattern_tuple_from_disk("postpositive_attribution_cues_he")
    for cue in sorted(cues, key=len, reverse=True):
        for cand_cue in (cue, f"ו{cue}", f"{cue} ב", f"ו{cue} ב"):
            if norm_quotes(pre_stripped).endswith(norm_quotes(cand_cue)):
                cue_rel = norm_quotes(pre_stripped).rfind(norm_quotes(cand_cue))
                before_cue = pre_stripped[:cue_rel].rstrip()
                # Must follow an open attributed clause (not start after sentence/clause punctuation)
                if before_cue and before_cue[-1] in ".,;:?!([":
                    return False, cs
                abs_cue_cs = max(0, cs - 28) + cue_rel
                return True, abs_cue_cs
    # Also handle fused preposition on authority (`כמבואר בהאריז"ל,`, `כמפורסם בזוה"ק,`)
    if norm_quotes(raw[cs:ce]).startswith(("ב", "בה")):
        for cue in sorted(cues, key=len, reverse=True):
            for cand_cue in (cue, f"ו{cue}"):
                if norm_quotes(pre_stripped).endswith(norm_quotes(cand_cue)):
                    cue_rel = norm_quotes(pre_stripped).rfind(norm_quotes(cand_cue))
                    before_cue = pre_stripped[:cue_rel].rstrip()
                    if before_cue and before_cue[-1] in ".,;:?!([":
                        return False, cs
                    return True, max(0, cs - 28) + cue_rel
    return False, cs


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
            base_vars = {na, fold_construct_he(na), work_only, fold_construct_he(work_only)}
            for variant in base_vars | {fold_title_plene(v) for v in base_vars}:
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
    raw_cands = (
        cleaned,
        fold_construct_he(cleaned),
        work_only,
        fold_construct_he(work_only),
    )
    seen_cands: set[str] = set()
    for cand in (*raw_cands, *(fold_title_plene(c) for c in raw_cands)):
        if not cand or cand in seen_cands:
            continue
        seen_cands.add(cand)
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


_TOSAFOT_ABSTRACT_COMPLEMENTS: frozenset[str] = frozenset(
    {"כח", "כוח", "אור", "קדושה", "טהרה", "שמחה", "ברכה", "חיים", "דעת", "חכמה", "התלהבות", "מעלה", "שכר", "טובה"}
)


def extract_segment_obligations(
    seg: dict[str, Any],
    *,
    alias_lookup: dict[str, dict[str, Any]],
    store: AdaptiveLearningStore,
    sqlite_cur: sqlite3.Cursor,
    non_source_aliases: set[str] | None = None,
    ner_spans: list[dict[str, Any]] | None = None,
    existing_citations: Sequence[Mapping[str, Any]] = (),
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
    disambiguated_non_auth_rt_spans: set[tuple[int, int]] = set()

    # 1. Layer A: rashei_tevos expansions (e.g. תקה"ז -> תיקוני הזוהר, ביע"ד -> ביערות דבש, יש"מ -> ישמח משה)
    #    and explicit syntactic quote markers (וגו', וז"ל, עכ"ל, כמ"ש)
    for rt in seg.get("rashei_tevos") or []:
        cs = int(rt.get("char_start") or 0)
        ce = int(rt.get("char_end") or 0)
        abbr = _norm_tok(str(rt.get("abbr") or ""))
        exp = _norm_tok(str(rt.get("expanded_he") or ""))
        if not abbr or abbr in non_src or abbr in non_citational:
            continue

        auth_hit = match_authority_with_folding(exp, alias_lookup) if exp else None
        if auth_hit is None:
            cand_abbr_hit = match_authority_with_folding(abbr, alias_lookup)
            if cand_abbr_hit is not None:
                cand_ent = cand_abbr_hit[0]
                abbr_norm = re.sub(r"\s+", "", norm_search_text(abbr, expand_abbr=False))
                matched_alias_lens = [
                    len(al_n)
                    for t in (cand_ent.get("canonical_he") or "", *(cand_ent.get("aliases_he") or ()))
                    if (al_n := re.sub(r"\s+", "", norm_search_text(str(t), expand_abbr=False)))
                    and abbr_norm.endswith(al_n)
                ]
                base_len = max(matched_alias_lens) if matched_alias_lens else len(abbr_norm)
                exp_words_0 = exp.split() if exp else []
                is_non_auth_rt_exp = bool(
                    len(exp_words_0) >= 2
                    and (
                        (
                            strip_proclitic_prefix(exp_words_0[0], ("אמר",), allow_leading_he_drop=False) is not None
                            and exp_words_0[1] in ("רבי", "רב")
                        )
                        or (exp_words_0[0] == "האות")
                        or (exp in ("כמו כן", "כל כך"))
                    )
                )
                if not is_non_auth_rt_exp and (not exp or base_len >= 3):
                    auth_hit = cand_abbr_hit
                else:
                    exp_norm = norm_search_text(exp, expand_abbr=False)
                    ent_terms = [
                        norm_search_text(str(t), expand_abbr=False)
                        for t in (
                            cand_ent.get("canonical_he") or "",
                            *(cand_ent.get("aliases_he") or ()),
                        )
                        if len(norm_search_text(str(t), expand_abbr=False)) >= 3
                    ]
                    if any(term in exp_norm for term in ent_terms):
                        auth_hit = cand_abbr_hit
        if auth_hit is None and exp:
            disambiguated_non_auth_rt_spans.add((cs, ce))
        if auth_hit is not None:
            ent, loc_in_phrase = auth_hit
            has_frame, post_loc = _has_bibliographic_frame(raw, cs, ce)
            locator = loc_in_phrase or post_loc
            # Guard: Definite `עץ החיים` (`עה"ח`, especially paired with `עץ הדעת` / `הדטו"ר`) without bibliographic framing is the Biblical Tree of Life, not *Sefer Etz Chaim*
            if (
                str(ent.get("authority_id") or "") in ("etz_chaim", "auto_etz_chaim")
                and not has_frame
                and not locator
                and norm_quotes(exp).strip().endswith("עץ החיים")
            ):
                continue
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
        for span_len in (4, 3, 2, 1):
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
            if span_len == 1 and (ts, te) in disambiguated_non_auth_rt_spans:
                continue
            key = (ts // 6, te // 6, str(ent["authority_id"]))
            for k in range(span_len):
                consumed.add(i + k)
            if key in seen_spans:
                break
            seen_spans.add(key)
            has_frame, post_loc = _has_bibliographic_frame(raw, ts, te)
            locator = loc_in_phrase or post_loc
            aid_b = str(ent.get("authority_id") or "")
            # Guard 1: Bare Aramaic baraita opener `דתניא`/`כדתניא` is not the Chassidic work *Tanya*
            if (
                aid_b == "auto_tanya"
                and not has_frame
                and not locator
                and _norm_tok(raw[ts:te]).startswith(("ד", "כד"))
            ):
                continue
            # Guard 2: Ordinary Hebrew noun construct `בתוספות כח / בתוספות קדושה` ("with added strength/holiness") is not *Tosafot*
            if aid_b == "tosafot" and not has_frame and not locator and i + span_len < n_rt:
                nxt_clean = norm_search_text(_norm_tok(raw_toks[i + span_len][2]), expand_abbr=False)
                if nxt_clean in _TOSAFOT_ABSTRACT_COMPLEMENTS:
                    continue
            # Guard 3: Auto-seeded multi-word work titles homonymous with Biblical/liturgical phrases (`כתונת פסים`, `בית יוסף`, `נחלת יעקב`, `אור זרוע לצדיק`, `תורה אור`, `ישמח משה`)
            if aid_b.startswith("auto_") and not has_frame and not locator:
                inside_quote = any(
                    str(ec.get("category") or "") in ("tanach", "liturgy")
                    and any(
                        int(anc.get("char_start") or 0) <= ts and te <= int(anc.get("char_end") or 0)
                        for anc in [ec.get("source_anchor") or {}, *(ec.get("extra_anchors") or [])]
                    )
                    for ec in existing_citations
                )
                surf_first = _norm_tok(raw_toks[i][2])
                if inside_quote or not surf_first.startswith(("ב", "וב", "שב", "כב", "לב", "מב", "דב")):
                    continue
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

    # 2b. Layer B2: Explicit Scripture verse-cue obligations (`פירוש הכתוב`, `מקרא שנאמר`, `הכתוב`)
    eff_lp = store.path if store is not None else None
    for vcs, vce, cue_surf, tok_matches, _stopped_gloss in iter_explicit_verse_cue_windows(raw, learning_path=eff_lp):
        head_words = [
            w
            for _, _, _, clean_rt in tok_matches
            for w in norm_search_text(clean_rt, expand_abbr=False).split()
            if len(w) >= 2
        ]
        if len(head_words) < 3:
            continue
        content_probe = [w for w in head_words[:5] if len(w) >= 3 and w not in STOPWORDS_HE]
        if len(content_probe) < 2:
            continue
        _cue_core_v = norm_quotes(cue_surf).lstrip("ובלכמשד")
        _is_strict_scripture_only_cue = _cue_core_v in ('המד"א', 'הד"א', 'כמד"א', 'מהד"א', 'כמש"נ')
        has_tanach_hit = _is_strict_scripture_only_cue
        if not has_tanach_hit and sqlite_cur is not None:
            try:
                fts_probe = " ".join(f'"{w}"' for w in content_probe[:2])
                v_rows = sqlite_cur.execute(
                    "SELECT s.he_text FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                    "WHERE segments_fts MATCH ? AND s.category = 'tanach' AND s.word_count <= 160 LIMIT 30",
                    (fts_probe,),
                ).fetchall()
                q_sk3 = [fold_final_letters(skeleton_vav_yod(w)) for w in head_words[:3]]
                q_sk4 = [fold_final_letters(skeleton_vav_yod(w)) for w in head_words[:4]]
                for (v_htxt,) in v_rows:
                    v_sk = [
                        fold_final_letters(skeleton_vav_yod(w))
                        for w in norm_search_text(str(v_htxt or ""), expand_abbr=False).split()
                        if w
                    ]
                    if any(v_sk[idx_v : idx_v + 3] == q_sk3 for idx_v in range(max(0, len(v_sk) - 2))):
                        has_tanach_hit = True
                        break
                    if len(q_sk4) == 4 and any(
                        sum(1 for qa, vb in zip(q_sk4, v_sk[idx_v : idx_v + 4], strict=True) if qa == vb) >= 3
                        for idx_v in range(max(0, len(v_sk) - 3))
                    ):
                        has_tanach_hit = True
                        break
            except sqlite3.Error as exc:
                log.debug("obligation_ledger Tanach verse-cue FTS probe skipped: %s", exc)
                has_tanach_hit = False
        if not has_tanach_hit:
            continue
        vkey = (vcs // 6, vce // 6, "explicit_verse_cue")
        if vkey not in seen_spans:
            seen_spans.add(vkey)
            obligations.append(
                {
                    "seg_index": si,
                    "char_start": vcs,
                    "char_end": vce,
                    "surface_he": cue_surf,
                    "expanded_he": "",
                    "channel": "explicit_verse_cue",
                    "tier": "tier1",
                    "authority_id": "tanach_verse_cue",
                    "category": "tanach",
                    "sefaria_book_prefixes": [],
                    "locator_he": "",
                    "is_anaphoric": False,
                }
            )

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

        is_def_gloss = gloss_he.lstrip().startswith(("כינוי", "סעודת", "לשון", "מונח", "ביטוי", "שם "))
        has_real_tractate = False
        for m_spec in _SPECIFIC_TRACTATE_OR_BOOK_RE.finditer(gloss_he):
            m_norm = norm_search_text(m_spec.group(0), expand_abbr=False)
            if is_def_gloss and matches_with_proclitics(m_norm, frozenset({"שבת"})):
                if not re.search(r"(?:מסכת|במסכת|בגמרא|דף)\s+שבת", gloss_he):
                    continue
            has_real_tractate = True
            break
        is_specific = has_real_tractate or (
            gl_auth is not None
            and gl_auth.get("authority_id") not in ("zohar", "midrash", "bavli", "yerushalmi", "chazal")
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

    # 3c. Layer F: Presupposed `כידוע` / `כנודע` epistemic-axiom cues (Tier 2 lookup obligations)
    axiom_rx = compile_adaptive_regex("epistemic_axiom_cues_he", store)
    for m_ax in axiom_rx.finditer(raw):
        ax_cs, ax_ce = m_ax.start(), m_ax.end()
        while ax_cs < ax_ce and raw[ax_cs].isspace():
            ax_cs += 1
        while ax_ce > ax_cs and raw[ax_ce - 1].isspace():
            ax_ce -= 1
        if ax_ce <= ax_cs:
            continue
        if not any(max(ax_cs, int(o["char_start"])) < min(ax_ce, int(o["char_end"])) for o in obligations):
            obligations.append(
                {
                    "seg_index": si,
                    "char_start": ax_cs,
                    "char_end": ax_ce,
                    "surface_he": raw[ax_cs:ax_ce],
                    "expanded_he": "",
                    "channel": "epistemic_axiom",
                    "tier": "tier2",
                    "authority_id": "epistemic_axiom",
                    "category": "",
                    "sefaria_book_prefixes": [],
                    "locator_he": "",
                    "is_anaphoric": False,
                }
            )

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


_GENERIC_STRATUM_AUTHORITY_IDS: frozenset[str] = frozenset(
    {"midrash", "shas", "bavli", "yerushalmi", "mishnah", "tosefta", "tanach"}
)


def _is_obligation_covered(
    ob: Mapping[str, object],
    seg_cits: list[dict[str, Any]],
    seg_self_refs: list[dict[str, Any]],
    unresolved_by_cid: set[str],
    *,
    seg_raw: str = "",
) -> str | None:
    cs = int(str(ob.get("char_start") or 0))
    ce = int(str(ob.get("char_end") or 0))
    raw_prefs = ob.get("sefaria_book_prefixes")
    prefixes = [str(p).rstrip("%").lower() for p in (raw_prefs if isinstance(raw_prefs, list) else []) if p]
    channel = str(ob.get("channel") or "")
    aid = str(ob.get("authority_id") or "")

    # Self-reference discharge
    for sr in seg_self_refs:
        anc = sr.get("source_anchor") or {}
        scs, sce = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
        if max(cs - 20, scs) < min(ce + 60, sce):
            return "discharged_by_selfref"

    if channel == "explicit_verse_cue":
        for cit in seg_cits:
            if str(cit.get("category") or "") != "tanach":
                continue
            cid = str(cit.get("citation_id") or "")
            is_unres = cit.get("source_text_available") is False or cid in unresolved_by_cid
            for anc in [cit.get("source_anchor") or {}] + list(cit.get("extra_anchors") or []):
                acs, ace = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
                if max(cs, acs) < min(ce + 30, ace):
                    return "discharged_by_unresolved" if is_unres else "discharged_by_citation"
        return None

    is_postpos, post_cue_cs = (
        is_postpositive_authority_span(seg_raw, cs, ce)
        if seg_raw and channel in ("rt_authority", "raw_authority")
        else (False, cs)
    )

    win_lo = max(0, (post_cue_cs - 90) if is_postpos else (cs - 55))
    win_hi = (ce + 2) if is_postpos else (ce + 95)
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
            # Forward authority cues cannot be discharged by a citation from a previous sentence before `cs`
            if not is_postpos and channel in ("rt_authority", "raw_authority") and ace < cs and seg_raw:
                between = seg_raw[ace:cs]
                if any(ch in between for ch in ".;:?!“”") or ("," in between and (cs - ace) > 12):
                    continue
            if prefixes and channel in ("rt_authority", "raw_authority"):
                cat = str(cit.get("category") or "")
                ob_cat = str(ob.get("category") or "")
                is_ext_prov = str(cit.get("source_provider") or "sefaria") != "sefaria"
                matches_pref = any(sref_low.startswith(pref) for pref in prefixes)
                if not matches_pref and not is_unres:
                    if is_ext_prov and ob_cat and cat == ob_cat:
                        if not aid or aid in _GENERIC_STRATUM_AUTHORITY_IDS:
                            return "discharged_by_citation"
                        cit_title_norm = norm_search_text(
                            f"{cit.get('display_ref_he') or ''} {cit.get('sefaria_ref') or ''}",
                            expand_abbr=False,
                        )
                        ob_title_toks = [
                            strip_proclitics(norm_search_text(w, expand_abbr=False))
                            for w in f"{ob.get('surface_he') or ''} {ob.get('expanded_he') or ''}".split()
                        ]
                        if any(len(t) >= 3 and t not in STOPWORDS_HE and t in cit_title_norm for t in ob_title_toks):
                            return "discharged_by_citation"
                    # Named individual authors/works (e.g. `ari`, `maharal`, `ramban`) cannot be discharged by Zohar/Midrash
                    if aid and aid not in _GENERIC_STRATUM_AUTHORITY_IDS:
                        continue
                    if ob_cat and cat != ob_cat:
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
            existing_citations=scits,
        )
        for ob in seg_obs:
            aid = str(ob.get("authority_id") or "")
            surf_key = norm_search_text(fold_final_letters(str(ob.get("surface_he") or "")))
            span_waiver_key = f"{mid}:{si}:{surf_key}" if (mid and surf_key) else ""
            cov = _is_obligation_covered(ob, scits, ssrefs, unres_cids, seg_raw=str(seg.get("source_raw") or ""))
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


def mine_and_record_note88_pattern_feedback(
    shard_docs: Sequence[Mapping[str, Any]],
    store: AdaptiveLearningStore,
    *,
    run_id: str,
    registry_path: Path | None = None,
) -> int:
    """Mine verified corpus evidence for all declarative Note 88 pattern groups and indirect witness rules."""
    from .adaptive_patterns import (
        get_effective_pattern_tokens,
        get_effective_pattern_tuple,
        record_pattern_feedback,
    )
    from .disciple_witnesses import iter_indirect_witness_cue_spans, record_disciple_witness_learning
    from .hebrew_norm import strip_proclitic_prefix

    post_cues = get_effective_pattern_tuple("postpositive_attribution_cues_he", store)
    verse_cues = sorted(get_effective_pattern_tuple("tanach_explicit_verse_cues_he", store), key=len, reverse=True)
    rab_cues = sorted(get_effective_pattern_tuple("rabbinic_explicit_quote_cues_he", store), key=len, reverse=True)
    lit_cues = sorted(
        get_effective_pattern_tuple("liturgy_targum_explicit_quote_cues_he", store), key=len, reverse=True
    )
    subj_verbs = get_effective_pattern_tokens("tanach_verse_cue_subject_verbs_he", store)
    gloss_stops = {norm_quotes(t) for t in get_effective_pattern_tokens("verse_quote_gloss_stop_cues_he", store)}
    topic_stems = get_effective_pattern_tokens("topic_framing_prepositions_he", store)
    part_stems = get_effective_pattern_tokens("quote_left_edge_particle_stems_he", store)
    right_part_stems = get_effective_pattern_tokens("quote_right_edge_particle_stems_he", store)
    right_dangling = get_effective_pattern_tokens("quote_right_edge_dangling_tails_he", store)
    bmak_cues = sorted(get_effective_pattern_tuple("bmak_locus_cues_he", store), key=len, reverse=True)
    pre_locus_markers = sorted(
        get_effective_pattern_tuple("pre_locus_framing_markers_he", store), key=len, reverse=True
    )
    split_transitions = sorted(
        get_effective_pattern_tuple("long_segment_split_transitions_he", store), key=len, reverse=True
    )
    concept_eq_pairs = sorted(get_effective_pattern_tokens("conceptual_equivalence_pairs_he", store))
    metalang_phrases = sorted(
        get_effective_pattern_tuple("non_citational_metalanguage_he", store), key=len, reverse=True
    )
    from .editorial_sync import _canonical_locator_names
    from .hebrew_text import strip_diacritics

    loc_single_m, loc_multi_m = _canonical_locator_names()

    rab_cats = frozenset(
        {"bavli", "mishnah_tosefta", "midrash_aggadah", "midrash_halacha", "yerushalmi", "zohar_kabbalah"}
    )
    lit_cats = frozenset({"liturgy", "tanach", "rishonim"})

    def _matches_pre_cue(pre_text: str, cue_seeds: Sequence[str]) -> str:
        for sc in cue_seeds:
            sc_n = norm_quotes(sc)
            idx0 = len(pre_text) - len(sc_n)
            if (
                idx0 >= 0
                and pre_text.endswith(sc_n)
                and (idx0 == 0 or pre_text[idx0 - 1].isspace() or pre_text[idx0 - 1] in ",([")
            ):
                return sc
            for p_len in (1, 2):
                idx_p = len(pre_text) - len(sc_n) - p_len
                if idx_p >= 0 and pre_text[idx_p + p_len :] == sc_n:
                    pref_c = pre_text[idx_p : idx_p + p_len]
                    if (idx_p == 0 or pre_text[idx_p - 1].isspace() or pre_text[idx_p - 1] in ",([") and (
                        is_valid_proclitic_prefix(pref_c) or pref_c in ("ד", "כד", "בד", "וד", "לד", "מד")
                    ):
                        return sc
        return ""

    recorded_total = 0
    for doc in shard_docs:
        mid = str(doc.get("maamar_id") or "").strip()
        if not mid:
            continue
        segs_by_idx = {
            int(s["seg_index"]): str(s.get("source_raw") or "")
            for s in (doc.get("segments") or [])
            if isinstance(s, Mapping) and s.get("seg_index") is not None
        }
        cits_by_seg: dict[int, list[Mapping[str, Any]]] = {}
        for c in doc.get("citations") or []:
            if isinstance(c, Mapping) and c.get("source_text_available", True):
                cits_by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)

        observed: dict[str, set[str]] = {
            "postpositive_attribution_cues_he": set(),
            "tanach_explicit_verse_cues_he": set(),
            "rabbinic_explicit_quote_cues_he": set(),
            "liturgy_targum_explicit_quote_cues_he": set(),
            "tanach_verse_cue_subject_verbs_he": set(),
            "verse_quote_gloss_stop_cues_he": set(),
            "topic_framing_prepositions_he": set(),
            "quote_left_edge_particle_stems_he": set(),
            "quote_right_edge_particle_stems_he": set(),
            "quote_right_edge_dangling_tails_he": set(),
            "bmak_locus_cues_he": set(),
            "conceptual_equivalence_pairs_he": set(),
            "pre_locus_framing_markers_he": set(),
            "long_segment_split_transitions_he": set(),
            "non_citational_metalanguage_he": set(),
        }

        # Mine verified self_refs BMAK cues
        for sr_m in doc.get("self_refs") or []:
            if isinstance(sr_m, Mapping):
                sr_ex = norm_quotes(strip_diacritics(str((sr_m.get("source_anchor") or {}).get("exact_text") or "")))
                for bc in bmak_cues:
                    if norm_quotes(bc) in sr_ex:
                        observed["bmak_locus_cues_he"].add(bc)
                        break

        # Mine verified sub-segment split transition openers (`sub_segments[1:]`)
        for seg_m in doc.get("segments") or []:
            if not isinstance(seg_m, Mapping):
                continue
            s_raw_m = norm_quotes(strip_diacritics(str(seg_m.get("source_raw") or "")))
            subs_m = list((seg_m.get("editorial") or {}).get("sub_segments") or [])
            for sb_m in subs_m[1:]:
                if isinstance(sb_m, Mapping):
                    rs_m = int(sb_m.get("raw_start") or 0)
                    head_m = s_raw_m[rs_m : min(len(s_raw_m), rs_m + 32)].lstrip("([ ")
                    for tr_c in split_transitions:
                        if head_m.startswith(norm_quotes(tr_c) + " "):
                            observed["long_segment_split_transitions_he"].add(tr_c)
                            break

        for si, raw in segs_by_idx.items():
            if not raw:
                continue
            scits = cits_by_seg.get(si, [])
            norm_raw = norm_quotes(raw)

            # Active-subject `<verb> הכתוב` negative-cue confirmations (no Tanach citation right after הכתוב)
            for m_hk in re.finditer(r"(\S+)\s+[ובלכמשד]?הכתוב(?=\s)", norm_raw):
                v_word = norm_search_text(m_hk.group(1), expand_abbr=False)
                if v_word in subj_verbs:
                    hk_end = m_hk.end()
                    has_tanach_right_after = any(
                        c.get("category") == "tanach"
                        and hk_end <= int((c.get("source_anchor") or {}).get("char_start") or -1) <= hk_end + 12
                        for c in scits
                    )
                    if not has_tanach_right_after:
                        observed["tanach_verse_cue_subject_verbs_he"].add(v_word)

            # Indirect / parallel-redaction witness confirmations (`core_citation.learned_disciple_witnesses`)
            for _ics, ice, irule in iter_indirect_witness_cue_spans(raw, registry_path=registry_path):
                for c in scits:
                    sref_c = str(c.get("sefaria_ref") or "")
                    sa_c = c.get("source_anchor")
                    if not isinstance(sa_c, Mapping):
                        continue
                    ccs = int(sa_c.get("char_start") or -1)
                    if ice <= ccs <= ice + 14 and any(
                        sref_c.startswith(pf.rstrip("%")) for pf in irule.disciple_sefaria_prefixes if pf.rstrip("%")
                    ):
                        if record_disciple_witness_learning(
                            store,
                            master_id=irule.master_id,
                            clause_he=str(sa_c.get("exact_text") or ""),
                            sefaria_ref=sref_c,
                            he_ref=str(c.get("display_ref_he") or ""),
                            source_id=mid,
                            run_id=f"{run_id}:indirect:{irule.master_id}:{mid}:{si}",
                        ):
                            recorded_total += 1
                        break

            for c in scits:
                sa = c.get("source_anchor")
                if not isinstance(sa, Mapping):
                    continue
                cs = int(sa.get("char_start") or 0)
                ce = int(sa.get("char_end") or 0)
                ex = str(sa.get("exact_text") or "")
                cat = str(c.get("category") or "")
                if ce <= cs or not ex:
                    continue

                # Postpositive cue after pre-cue quote (`<quote> [ו]כמ"ש <Authority>,`)
                post_slice = norm_quotes(raw[ce : min(len(raw), ce + 44)]).lstrip()
                for pc in post_cues:
                    pc_n = norm_quotes(pc)
                    if post_slice.startswith((f"{pc_n} ", f"ו{pc_n} ")):
                        observed["postpositive_attribution_cues_he"].add(pc)
                        break

                # Multi-stratum explicit quote cues immediately before citation anchor + gloss stop immediately after
                pre_qc = norm_quotes(raw[max(0, cs - 40) : cs]).rstrip()
                matched_cue_group = ""
                matched_seed = ""
                if cat == "tanach":
                    matched_seed = _matches_pre_cue(pre_qc, verse_cues)
                    if matched_seed:
                        matched_cue_group = "tanach_explicit_verse_cues_he"
                if not matched_seed and cat in rab_cats:
                    matched_seed = _matches_pre_cue(pre_qc, rab_cues)
                    if matched_seed:
                        matched_cue_group = "rabbinic_explicit_quote_cues_he"
                if not matched_seed and cat in lit_cats:
                    matched_seed = _matches_pre_cue(pre_qc, lit_cues)
                    if matched_seed:
                        matched_cue_group = "liturgy_targum_explicit_quote_cues_he"
                if matched_cue_group and matched_seed:
                    observed[matched_cue_group].add(matched_seed)
                if cat == "tanach" or (matched_cue_group and matched_seed):
                    after_tok_m = re.match(r"^[\s,.;:]*(\S+)", raw[ce : min(len(raw), ce + 24)])
                    if after_tok_m is not None:
                        aft_clean = norm_quotes(after_tok_m.group(1).strip('.,;:?!()[]"״“”‘’'))
                        if aft_clean in gloss_stops:
                            observed["verse_quote_gloss_stop_cues_he"].add(aft_clean)
                        elif (
                            2 <= len(aft_clean) <= 6
                            and re.fullmatch(r"[א-ת]+", aft_clean)
                            and not aft_clean.startswith("ו")
                            and not raw[max(0, ce - 1) : ce + 2].strip().startswith(".")
                            and aft_clean not in {"אמר", "אמרו", "כתוב", "כתיב", "נאמר"}
                        ):
                            from .hebrew_norm import skeleton_vav_yod, strip_proclitics

                            can_v_m = norm_quotes(strip_diacritics(str(c.get("canonical_excerpt_he") or "")))
                            if aft_clean not in can_v_m.split():
                                post_two = [
                                    norm_quotes(t.strip('.,;:?!()[]"״“”‘’'))
                                    for t in raw[ce : min(len(raw), ce + 36)].split()[1:3]
                                ]
                                ex_skels = {
                                    strip_proclitics(
                                        skeleton_vav_yod(norm_quotes(t.strip('.,;:?!()[]"״“”‘’'))),
                                        max_strip=1,
                                        min_stem_len=3,
                                    )
                                    for t in ex.split()
                                    if len(t.strip('.,;:?!()[]"״“”‘’')) >= 4
                                }
                                post_skels = {
                                    strip_proclitics(skeleton_vav_yod(pw), max_strip=1, min_stem_len=3)
                                    for pw in post_two
                                    if len(pw) >= 4
                                }
                                if ex_skels and (ex_skels & post_skels):
                                    observed["verse_quote_gloss_stop_cues_he"].add(aft_clean)

                # Pre-complementizer topic-framing preposition (`בענין <NP> שישראל...`)
                first_w = _norm_tok(ex.split()[0]) if ex.split() else ""
                if len(first_w) >= 4 and first_w.startswith(("ש", "ד")):
                    pre_clause = re.split(r"[.?!,:;()\[\]]", raw[max(0, cs - 48) : cs])[-1]
                    for pt in pre_clause.split()[-4:]:
                        ph = strip_proclitic_prefix(_norm_tok(pt), topic_stems, allow_leading_he_drop=True)
                        if ph is not None and any(ch in ph[0] for ch in ("ב", "ל", "מ")):
                            observed["topic_framing_prepositions_he"].add(ph[1])

                # Witness-attested leading polarity/quantifier/deictic particle (`ולא`, `דכל`, `דהא`)
                if first_w:
                    ph_p = strip_proclitic_prefix(first_w, part_stems, allow_leading_he_drop=False)
                    if ph_p is not None:
                        observed["quote_left_edge_particle_stems_he"].add(ph_p[1])

                # Witness-attested right-edge particle/clitic (`לה`, `לו`, `כולו`, `ה'`) & outside discourse opener
                last_raw_w = norm_quotes(ex.split()[-1].strip('.,;:?!()[]"״“”‘’')) if ex.split() else ""
                if last_raw_w:
                    if last_raw_w in right_part_stems:
                        observed["quote_right_edge_particle_stems_he"].add(last_raw_w)
                    else:
                        ph_r = strip_proclitic_prefix(
                            _norm_tok(last_raw_w), right_part_stems, allow_leading_he_drop=False
                        )
                        if ph_r is not None:
                            observed["quote_right_edge_particle_stems_he"].add(ph_r[1])
                out_tail_m = re.match(r"^[\s,.;:]+(\S+)", raw[ce : min(len(raw), ce + 24)])
                if out_tail_m is not None:
                    out_clean = norm_quotes(out_tail_m.group(1).strip('.,;:?!()[]"״“”‘’'))
                    if out_clean in right_dangling:
                        observed["quote_right_edge_dangling_tails_he"].add(out_clean)

                # Mine `<pre_locus_marker> <Locator> <verified_quote>` frames (`במדרש תולדות ויצא הראשון...`)
                pre_loc_win = norm_quotes(strip_diacritics(raw[max(0, cs - 36) : cs])).strip()
                pre_loc_toks = [t.strip(".,;:?!()[]") for t in pre_loc_win.split() if t.strip(".,;:?!()[]")]
                if len(pre_loc_toks) >= 2:
                    last_loc = pre_loc_toks[-1]
                    prev_mkr = pre_loc_toks[-2]
                    is_loc = (last_loc in loc_single_m) or (
                        len(pre_loc_toks) >= 3 and f"{pre_loc_toks[-2]} {last_loc}" in loc_multi_m
                    )
                    cand_mkr = (
                        pre_loc_toks[-3]
                        if (len(pre_loc_toks) >= 3 and f"{pre_loc_toks[-2]} {last_loc}" in loc_multi_m)
                        else prev_mkr
                    )
                    if is_loc:
                        hit_mkr = strip_proclitic_prefix(cand_mkr, pre_locus_markers, allow_leading_he_drop=False)
                        if hit_mkr is not None:
                            observed["pre_locus_framing_markers_he"].add(hit_mkr[1])

                # Mine verified conceptual equivalence pairs bridging `exact_text` <-> `canonical_excerpt_he`
                can_ex_m = norm_quotes(strip_diacritics(str(c.get("canonical_excerpt_he") or "")))
                if can_ex_m:
                    ex_n_m = norm_quotes(strip_diacritics(ex))
                    for eq_p in concept_eq_pairs:
                        if "=>" not in eq_p:
                            continue
                        lhs_e, rhs_e = eq_p.split("=>", 1)
                        if (lhs_e in ex_n_m and rhs_e in can_ex_m) or (rhs_e in ex_n_m and lhs_e in can_ex_m):
                            observed["conceptual_equivalence_pairs_he"].add(eq_p)

            # Mine unanchored non-citational metalanguage occurring outside all citation spans in segment
            for ml_p in metalang_phrases:
                ml_n = norm_quotes(ml_p)
                idx_ml = norm_raw.find(ml_n)
                if idx_ml >= 0 and not any(
                    max(idx_ml, int((cc.get("source_anchor") or {}).get("char_start") or 0))
                    < min(idx_ml + len(ml_n), int((cc.get("source_anchor") or {}).get("char_end") or 0))
                    for cc in scits
                ):
                    observed["non_citational_metalanguage_he"].add(ml_p)

        for pat_id, toks in observed.items():
            if not toks:
                continue
            res = record_pattern_feedback(
                store,
                pattern_id=pat_id,
                tokens=sorted(toks),
                action="add",
                source_id=mid,
                run_id=f"{run_id}:{pat_id}:{mid}",
            )
            recorded_total += int(res.get("recorded", 0))
    return recorded_total
