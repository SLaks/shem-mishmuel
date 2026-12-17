"""Adaptive Quote-Worthiness, Contrastive Prose Log-Odds, and Concept-vs-Glue Gate.

Evaluates whether a candidate or existing citation represents:
  1. A genuine attributed or canonical primary quote (`direct_quote` / `paraphrase`),
  2. A substantive Torah concept allusion (`implicit_allusion` — kept without curly quotes
     and deduplicated to first occurrence per paragraph), or
  3. Non-citational *Shem MiShmuel* prose, discourse glue, echoing paraphrase of an
     already-cited nearby verse, or an unattributed Tier 5-6 hijack (pruned or archived
     into `citation_graph.sqlite` for context-matched future reuse).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from .adaptive_learning import AdaptiveLearningStore
from .chronology import TIER_EARLY_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
from .hebrew_norm import (
    STOPWORDS_HE,
    expand_search_abbreviations,
    fold_final_letters,
    norm_search_text,
    strip_proclitics,
)
from .io import get_sqlite_corpus_epoch
from .logging_utils import get_logger
from .works_registry import WorksRegistry

__all__ = [
    "WorthinessDecision",
    "compute_prose_log_odds",
    "evaluate_citation_worthiness",
    "has_local_explicit_cue",
]

log = get_logger("smlib.quote_worthiness")

# Generic discourse connector / quantifier stems (excluding substantive Torah concept nouns)
_CONNECTOR_STEMS: frozenset[str] = frozenset(
    {
        "לפי",
        "אמור",
        "יובנ",
        "ידוע",
        "נראה",
        "לפרש",
        "הנה",
        "יותר",
        "פחות",
        "ראוי",
        "כלל",
        "פרט",
        "דבר",
        "ענינ",
        "אופנ",
        "בחינ",
        "מאוד",
        "הרבה",
        "לכן",
        "עכ",
        "אמרו",
        "כתב",
        "כתוב",
        "נאמר",
        "כמו",
        "שכתוב",
        "הינו",
        "זהו",
        "אלא",
        "אחכ",
        "אומרימ",
    }
)

_EXPLICIT_CUE_RE = re.compile(
    r"(?:^|[\s,(])(?:"
    r"[ושדכ]?ב?(?:מדר\"ת|מדרש|מד\"ר|רש\"י|פירש\"י|רמב\"ן|רמב\"ם|רשב\"א|טור|תוס'|תוספות|זוה\"ק|זוהר|תקה\"ז|מהר\"ל|מהרש\"א|גמ'|גמרא|ש\"ס|ירושלמי|סדור|סידור|זמירות|תרגום|ראשונים)"
    r"|כמ\"ש|וכמ\"ש|זש\"ה|שנא'|שנאמר|כתיב|דכתיב|אמרו\s+ז\"ל|שאמרו\s+ז\"ל|תנו\s+רבנן|ת\"ר|תנן|תניא|דאיתא|איתא\s+ב"
    r"|כמו\s+שכתב|שכתב\s|וז\"ל|האר\"י|אריז\"ל|כ\"ק\s+אאמו\"ר|כ\"ק\s+אבי"
    r")"
)
_INTRODUCER_STRIP_RE = re.compile(
    r"(?:ו?הנה|ידוע|כבר|מה\s+ש?אמרו\s+ז[\"״']ל|ש?אמרו\s+ז[\"״']ל|תנו\s+רבנן|ת[\"״']ר|"
    r"ו?כמ[\"״']ש|כמו\s+שכתב[וה]?|כמו\s+שאמרו|דאיתא|איתא\s+ב\S+|"
    r"דכתיב|כתיב|שנא[\"״']?|שנאמר|וז[\"״']ל|עכ[\"״']ל|ז[\"״']ל)"
)
_TRAILING_AUTH_MISMATCH_RE = re.compile(
    r"\s+ו?ב?(?P<auth>זוה[\"״']ק|תקה[\"״']ז|מדרש|רש[\"״']י|רמב[\"״']ן|גמ[\"״']|ש[\"״']ס)$"
)


def _has_conflicting_trailing_authority(exact: str, sref: str, cat: str) -> bool:
    """True only when a trailing authority cue names a different corpus family than `sref`/`cat`."""
    m = _TRAILING_AUTH_MISMATCH_RE.search(exact or "")
    if not m:
        return False
    auth = re.sub(r"[\"'״׳\s]+", "", m.group("auth"))
    if auth in ("זוהק", "תקהז"):
        return cat != "zohar_kabbalah"
    if auth == "מדרש":
        return cat not in ("midrash", "midrash_aggadah", "midrash_halacha")
    if auth in ("גמ", "שס"):
        return cat not in ("bavli", "yerushalmi")
    if auth == "רשי":
        return "rashi" not in sref.lower() and 'רש"י' not in sref and "רשי" not in sref
    if auth == "רמבן":
        return "ramban" not in sref.lower() and 'רמב"ן' not in sref
    return False


_LOG_ODDS_CACHE: dict[tuple[str, int, str], tuple[float, int, int]] = {}


@dataclass(frozen=True)
class WorthinessDecision:
    keep: bool
    recommended_mode: str
    allow_quotes: bool
    concept_dedup: bool
    archive_to_graph: bool
    prose_log_odds: float
    reason: str


def _content_stems(text: str) -> list[str]:
    cleaned = norm_search_text(expand_search_abbreviations(text or ""))
    out: list[str] = []
    for tok in cleaned.split():
        if len(tok) < 2 or tok in STOPWORDS_HE:
            continue
        st = fold_final_letters(strip_proclitics(tok, max_strip=1, min_stem_len=3))
        if len(st) >= 3 and st not in STOPWORDS_HE:
            out.append(st)
    return out


def _surface_fts_tokens(text: str) -> list[str]:
    cleaned = norm_search_text(expand_search_abbreviations(text or ""))
    all_toks = [tok for tok in cleaned.split() if len(tok) >= 2]
    non_stop = [tok for tok in all_toks if tok not in STOPWORDS_HE]
    return non_stop if len(non_stop) >= 2 else all_toks


def has_local_explicit_cue(cit: Mapping[str, Any], segment_raw: str) -> bool:
    """True when the citation itself or the immediate `[-45, +12]` pre-span window carries an explicit cue."""
    cid = str(cit.get("citation_id") or "")
    if cid.startswith(("cit-cue-", "cit-vag-")):
        return True
    sa = cit.get("source_anchor") or {}
    cs = int(sa.get("char_start") or 0)
    ce = int(sa.get("char_end") or 0)
    exact = str(sa.get("exact_text") or "")
    if _EXPLICIT_CUE_RE.search(exact[:40]):
        return True
    win_l = segment_raw[max(0, cs - 45) : min(len(segment_raw), cs + 12)]
    if _EXPLICIT_CUE_RE.search(win_l):
        return True
    if ce > cs:
        tail = segment_raw[ce : min(len(segment_raw), ce + 24)]
        # Only parenthetical right-hand locus citations count — never cues after comma/clause breaks
        if tail.lstrip().startswith("(") and _EXPLICIT_CUE_RE.search(tail):
            return True
    return False


def compute_prose_log_odds(
    phrase_text: str,
    *,
    sqlite_cur: sqlite3.Cursor,
) -> tuple[float, int, int]:
    """Return `(log_odds, sm_prose_df, tier1_3_canon_df)` comparing 68-vol *Shem MiShmuel* vs. classical canon."""
    q_toks = [t for t in _surface_fts_tokens(phrase_text) if len(t) >= 2]
    if len(q_toks) < 2:
        return 0.0, 0, 0
    sig = " ".join(q_toks[:4])
    db_file = next(
        (str(row[2] or "") for row in sqlite_cur.execute("PRAGMA database_list").fetchall() if row[1] == "main"),
        "",
    )
    ck: tuple[str, int, str] | None = None
    if db_file:
        epoch = get_sqlite_corpus_epoch(sqlite_cur.connection)
        ck = (str(Path(db_file).resolve()), epoch, sig)
        if ck in _LOG_ODDS_CACHE:
            return _LOG_ODDS_CACHE[ck]

    if len(_LOG_ODDS_CACHE) > 20_000:
        _LOG_ODDS_CACHE.clear()

    terms_q = " ".join(f'"{t}"' for t in q_toks[:4])
    near_q = f"NEAR({terms_q}, 6)"
    sm_df = 0
    canon_df = 0
    try:
        has_sm = sqlite_cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus_fts'"
        ).fetchone()
        if has_sm:
            sm_df = len(
                sqlite_cur.execute(
                    "SELECT 1 FROM shem_mishmuel_corpus_fts WHERE he_consonants MATCH ? LIMIT 80",
                    (near_q,),
                ).fetchall()
            )
    except sqlite3.Error:
        sm_df = 0

    try:
        has_seg = sqlite_cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='segments_fts'"
        ).fetchone()
        if has_seg:
            canon_df = len(
                sqlite_cur.execute(
                    """
                    SELECT 1
                    FROM segments_fts f
                    JOIN segments s ON s.sefaria_ref = f.sefaria_ref
                    WHERE f.he_consonants MATCH ? AND COALESCE(s.chronology_tier, 6) <= 3
                    LIMIT 80
                    """,
                    (near_q,),
                ).fetchall()
            )
    except sqlite3.Error:
        canon_df = 0

    log_odds = round(math.log((sm_df + 0.5) / (canon_df + 1.0)), 4)
    res = (log_odds, sm_df, canon_df)
    if ck is not None:
        _LOG_ODDS_CACHE[ck] = res
    return res


def _strip_introducer_tokens(phrase_text: str) -> str:
    """Strip framing/authority introducer cues (`מה שאמרו ז\"ל`, `והנה`, `ידוע`) before glue checking."""
    return re.sub(r"\s+", " ", _INTRODUCER_STRIP_RE.sub(" ", phrase_text or "")).strip(".,;:?!()[]\"'״׳ ")


def _is_syntactic_discourse_glue(phrase_text: str) -> bool:
    stripped_core = _strip_introducer_tokens(phrase_text)
    if not stripped_core:
        return True
    stems = _content_stems(stripped_core)
    if not stems:
        return True
    substantive = [s for s in stems if s not in _CONNECTOR_STEMS and len(s) >= 3]
    return len(substantive) <= 1


def ordered_token_coverage(exact_he: str, source_he: str) -> float:
    """Fraction of tokens in `exact_he` that align monotonically in `source_he`."""
    ex_toks = norm_search_text(expand_search_abbreviations(exact_he or "", include_aramaic=True)).split()
    ex_toks = [fold_final_letters(strip_proclitics(t, max_strip=1, min_stem_len=3)) for t in ex_toks if len(t) >= 2]
    if not ex_toks:
        return 0.0
    src_toks = norm_search_text(
        expand_search_abbreviations((source_he or "").replace("\u05be", " "), include_aramaic=True)
    ).split()
    src_norm = [fold_final_letters(strip_proclitics(t, max_strip=1, min_stem_len=3)) for t in src_toks if len(t) >= 2]
    if not src_norm:
        return 0.0
    pos = 0
    hits = 0
    for et in ex_toks:
        found = -1
        for k in range(pos, len(src_norm)):
            if src_norm[k] == et or (
                len(et) >= 3 and len(src_norm[k]) >= 3 and (et in src_norm[k] or src_norm[k] in et)
            ):
                found = k
                break
        if found >= 0:
            hits += 1
            pos = found + 1
    return hits / len(ex_toks)


def _echoes_nearby_source_stems(
    phrase_text: str,
    seg_citations: Sequence[Mapping[str, Any]],
    cur_cid: str,
) -> bool:
    """True when unattributed non-Tanach prose shares >=50% of its substantive stems with an earlier segment citation."""
    p_words = [
        fold_final_letters(t)
        for t in norm_search_text(expand_search_abbreviations(phrase_text or "")).split()
        if len(t) >= 3 and t not in STOPWORDS_HE
    ]
    p_stems = [s for s in _content_stems(phrase_text) if s not in _CONNECTOR_STEMS and len(s) >= 3]
    p_probes = list(dict.fromkeys([*p_words, *p_stems]))
    if len(p_probes) < 2:
        return False
    other_tokens: set[str] = set()
    for other in seg_citations:
        if str(other.get("citation_id") or "") == cur_cid:
            continue
        if other.get("source_text_available") is False:
            continue
        # Inspect ONLY the other citation's canonical source excerpt (never its anchor text)
        # so a spurious neighboring anchor cannot echo-prune a genuine primary citation.
        other_txt = str(other.get("canonical_excerpt_he") or "")
        if not other_txt:
            continue
        other_tokens.update(
            fold_final_letters(t)
            for t in norm_search_text(expand_search_abbreviations(other_txt)).split()
            if len(t) >= 3
        )
        other_tokens.update(s for s in _content_stems(other_txt) if len(s) >= 3)
    if not other_tokens:
        return False
    hits = sum(
        1
        for ps in p_probes
        if any(ps == os or (len(ps) >= 4 and len(os) >= 4 and ps[:4] == os[:4]) for os in other_tokens)
    )
    return (hits / len(p_probes)) >= 0.45


def _echoes_nearby_cited_verse(
    phrase_text: str,
    seg_citations: Sequence[Mapping[str, Any]],
    char_start: int,
    char_end: int,
    cur_cid: str,
) -> bool:
    p_stems = [s for s in _content_stems(phrase_text) if len(s) >= 3]
    p_words = [w for w in norm_search_text(expand_search_abbreviations(phrase_text or "")).split() if len(w) >= 2]
    if not p_stems or len(p_words) < 2:
        return False
    for other in seg_citations:
        if str(other.get("citation_id") or "") == cur_cid:
            continue
        if str(other.get("category") or "") != "tanach":
            continue
        osa = other.get("source_anchor") or {}
        ocs = int(osa.get("char_start") or 0)
        oce = int(osa.get("char_end") or 0)
        if abs(char_start - ocs) > 240 and abs(char_end - oce) > 240:
            continue
        other_txt = f"{osa.get('exact_text') or ''} {other.get('canonical_excerpt_he') or ''}"
        o_stems = [s for s in _content_stems(other_txt) if len(s) >= 3]
        o_words = [w for w in norm_search_text(expand_search_abbreviations(other_txt)).split() if len(w) >= 2]
        if not o_stems or not o_words:
            continue
        substantive_hits = sum(
            1
            for ps in p_stems
            if any(ps == os or (len(ps) >= 3 and len(os) >= 3 and (ps in os or os in ps)) for os in o_stems)
        )
        word_hits = sum(
            1
            for pw in p_words
            if any(pw == ow or (len(pw) >= 3 and len(ow) >= 3 and (pw in ow or ow in pw)) for ow in o_words)
        )
        stem_cov = substantive_hits / len(p_stems)
        word_cov = word_hits / len(p_words)
        if stem_cov >= 0.55 or (substantive_hits >= 1 and word_cov >= 0.50):
            return True
    return False


def evaluate_citation_worthiness(
    cit: Mapping[str, Any],
    segment_raw: str,
    *,
    seg_citations: Sequence[Mapping[str, Any]],
    sqlite_cur: sqlite3.Cursor,
    store: AdaptiveLearningStore,
    reg: WorksRegistry,
) -> WorthinessDecision:
    """Evaluate quote-worthiness, ambiguous-work compatibility, and concept-vs-glue classification."""
    sa = cit.get("source_anchor") or {}
    exact = str(sa.get("exact_text") or "").strip()
    cs = int(sa.get("char_start") or 0)
    ce = int(sa.get("char_end") or 0)
    cid = str(cit.get("citation_id") or "")
    sref = str(cit.get("sefaria_ref") or "").strip()
    cat = str(cit.get("category") or "")
    orig_mode = str(cit.get("citation_mode") or "direct_quote")

    if not exact:
        return WorthinessDecision(False, orig_mode, False, False, False, 0.0, "empty_anchor")

    # 1. Adaptive non-citational prose/template suppression
    if store.is_non_citational_phrase(exact):
        return WorthinessDecision(False, orig_mode, False, False, False, 2.0, "adaptive_non_citational_phrase")

    # 2. Ambiguous / homonymous work disambiguation against local attribution cues
    win_he = segment_raw[max(0, cs - 60) : min(len(segment_raw), ce + 25)]
    disambig = reg.disambiguate_ambiguous_work(sref, win_he, store=store, sqlite_cur=sqlite_cur)
    if not disambig["compatible"]:
        return WorthinessDecision(False, orig_mode, False, False, True, 0.0, str(disambig["reason"]))

    # 3. Chronology & explicit attribution check
    tier, era_yr = classify_witness_chronology(sref, cat)
    if era_yr is not None and era_yr > 1926:
        return WorthinessDecision(False, orig_mode, False, False, False, 0.0, "post_1926_anachronism")

    explicit_cue = has_local_explicit_cue(cit, segment_raw)
    log_odds, sm_df, canon_df = compute_prose_log_odds(exact, sqlite_cur=sqlite_cur)
    is_glue = _is_syntactic_discourse_glue(exact)
    ver_flags = {
        str(f) for f in (((cit.get("verification") or {}).get("accuracy_scores") or {}).get("action_flags") or [])
    }
    can_excerpt = str(cit.get("canonical_excerpt_he") or "")

    # Reject bare introducer/authority stubs even when explicit cues (`שאמרו ז"ל`, `והנה ידוע`) appear inside them
    if is_glue and cat != "tanach":
        stripped_core = _strip_introducer_tokens(exact)
        if not stripped_core or len([s for s in _content_stems(stripped_core) if s not in _CONNECTOR_STEMS]) <= 1:
            return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "bare_introducer_glue")

    if not explicit_cue and "EXPLICIT_WORK_MISMATCH" in ver_flags and tier >= TIER_RISHONIM:
        return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "explicit_work_mismatch")

    if _has_conflicting_trailing_authority(exact, sref, cat) and tier >= TIER_RISHONIM:
        return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "trailing_authority_mismatch")

    if not explicit_cue and is_glue and tier >= TIER_RISHONIM:
        return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "syntactic_discourse_glue")

    if not explicit_cue and tier >= TIER_EARLY_ACHARONIM:
        w_ent = reg.lookup_sefaria(sref)
        w_key = w_ent.work_id if w_ent is not None else sref.split(",", 1)[0].strip()
        prec, obs_tot = store.get_work_unattributed_precision(w_key)
        is_concept = (
            orig_mode == "implicit_allusion" and not is_glue and canon_df >= 1 and prec >= 0.70 and obs_tot >= 2
        )
        if not is_concept:
            return WorthinessDecision(
                False,
                orig_mode,
                False,
                False,
                True,
                log_odds,
                f"unattributed_tier{tier}_archived(prec={prec:.2f})",
            )

    if not explicit_cue and cat != "tanach":
        if _echoes_nearby_cited_verse(exact, seg_citations, cs, ce, cid):
            return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "echoes_nearby_cited_verse")
        if (
            can_excerpt
            and ordered_token_coverage(exact, can_excerpt) < 0.58
            and _echoes_nearby_source_stems(exact, seg_citations, cid)
        ):
            return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "unattributed_prose_echo")

    if not explicit_cue and tier >= TIER_RISHONIM:
        if is_glue:
            return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "syntactic_discourse_glue")
        if sm_df >= 5 and log_odds >= 0.8 and canon_df <= 2 and orig_mode != "implicit_allusion":
            return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "high_sm_prose_log_odds")

    # 4. Prune single-word non-Tanach fragments (`direct_quote`/`paraphrase` < 2 words when digitized or unattributed)
    words = exact.split()
    if (
        len(words) < 2
        and cat != "tanach"
        and orig_mode != "implicit_allusion"
        and ((cit.get("source_text_available", True) and not reg.is_external_ref(sref)) or not explicit_cue)
    ):
        return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "single_word_fragment")

    # 5. Concept-allusion / unattributed non-Tanach paraphrase retention (zero curly quotes without >= 0.85 verbatim match)
    is_concept_allusion = orig_mode == "implicit_allusion" or (
        not explicit_cue and tier <= TIER_RISHONIM and len(words) <= 5 and cat != "tanach" and not is_glue
    )
    if is_concept_allusion:
        return WorthinessDecision(True, "implicit_allusion", False, True, False, log_odds, "substantive_concept")

    if not explicit_cue and cat != "tanach":
        ord_cov = ordered_token_coverage(exact, can_excerpt) if can_excerpt else 0.0
        if ord_cov < 0.85:
            return WorthinessDecision(
                True, "paraphrase", False, False, False, log_odds, "unattributed_paraphrase_no_quotes"
            )

    allow_q = orig_mode == "direct_quote"
    return WorthinessDecision(True, orig_mode, allow_q, False, False, log_odds, "worthy_citation")
