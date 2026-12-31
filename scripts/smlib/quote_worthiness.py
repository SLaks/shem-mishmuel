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
from .adaptive_patterns import load_compiled_adaptive_regex_from_disk
from .chronology import TIER_EARLY_ACHARONIM, TIER_LATE_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
from .hebrew_norm import (
    STOPWORDS_HE,
    deduplicate_proclitic_aliases,
    expand_search_abbreviations,
    fold_final_letters,
    norm_quotes,
    norm_search_text,
    strip_proclitic_prefix,
    strip_proclitics,
)
from .hebrew_text import strip_diacritics
from .io import get_sqlite_corpus_epoch
from .logging_utils import get_logger
from .works_registry import WorksRegistry, get_works_registry

__all__ = [
    "WorthinessDecision",
    "compute_prose_log_odds",
    "evaluate_citation_worthiness",
    "has_local_explicit_cue",
    "is_generic_cue_or_stock_formula",
    "strip_cue_and_formula_tokens",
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

_EXPLICIT_SINGLE_STEMS: frozenset[str] = frozenset(
    {
        'מדר"ת',
        "מדרש",
        'מד"ר',
        'ב"ר',
        'ויק"ר',
        'רש"י',
        'פירש"י',
        'רמב"ן',
        'רמב"ם',
        'רשב"א',
        'ראב"ד',
        'רא"ש',
        "טור",
        'טוש"ע',
        'שו"ע',
        "תוס'",
        "תוספות",
        'זוה"ק',
        "זוהר",
        'תקה"ז',
        'מהר"ל',
        'מהרש"א',
        "גמ'",
        "גמרא",
        'ש"ס',
        "משנה",
        "ירושלמי",
        "סדור",
        "סידור",
        "זמירות",
        "תרגום",
        "ראשונים",
        "יוסיפון",
        "ספורנו",
        'אריז"ל',
        'ארי"ז',
        'אר"י',
        'כמ"ש',
        'זש"ה',
        "שנא'",
        "שנאמר",
        "כתיב",
        'ת"ר',
        "תנן",
        "תניא",
        "איתא",
        'ז"ל',
        'חז"ל',
        'רז"ל',
        "דרשו",
        "מפורש",
        "מבואר",
        'עיי"ש',
        'עכ"ד',
        'עכ"ל',
        'זצלה"ה',
        'הרי"ם',
        "קוצק",
        "ס'",
    }
)
_EXPLICIT_MULTI_PHRASES: frozenset[str] = frozenset(
    {
        'אמרו ז"ל',
        "תנו רבנן",
        "כמו שכתב",
        'עפ"י דברי',
        "כלשון ה",
        "לשון ה",
        'בשם כ"ק',
        'כ"ק אאמו"ר',
        'כ"ק אבי',
        'כ"ק אדומו"ר',
        'כ"ק אדמו"ר',
        'שמעתי מכ"ק',
        "אבני נזר",
        'חידושי הרי"ם',
        "קול שמחה",
        "אמר הרבי",
        "הובא בס",
        "חיבר ספר",
        "עי' ב",
        "עיין ב",
    }
)
_GENERIC_GLUE_PHRASES: frozenset[str] = frozenset(
    {
        "בכמה מקומות",
        "במקום אחר",
        'במק"א',
        "אברהם יצחק ויעקב",
        "הקדוש ברוך הוא",
        "עולם הזה",
        "עולם הבא",
        "כל ישראל",
    }
)
_CUE_ONLY_STRIP_RE = re.compile(
    r"(?:^|\s)(?:[הובלכמשד]?(?:כמ[\"״']ש|כמש[\"״']כ|מש[\"״']כ|איתא|דאיתא|כדאיתא|כתיב|דכתיב|שנאמר|שנא[\"״']?|"
    r"וז[\"״']ל|עכ[\"״']ל|עכ[\"״']ד|ז[\"״']ל|חז[\"״']ל|רז[\"״']ל|עיי[\"״']ש|עיין|ועיין|שם|הנ[\"״']ל|"
    r"זוה[\"״']ק|זוהר|תקה[\"״']ז|מדרש|מ[\"״']ר|מד[\"״']ר|גמרא|גמ[\"״']|ש[\"״']ס|ירושלמי|"
    r"רש[\"״']י|פירש[\"״']י|רמב[\"״']ן|רמב[\"״']ם|תוס[\"״']?|תוספות|מהר[\"״']ל|מהרש[\"״']א|"
    r"פ[\"״']|פרשת|פרשה|בכמה|מקומות|במקום|אחר|במק[\"״']א|כמו|שכתב|שכתוב|שמביא|שהביא|בשם))"
)
_LOCUS_NUM_RE = re.compile(r"(?:\d|[:\"״'׳][א-ת]{1,3}|פרק|דף|סימן|סעיף|הלכות)")


def strip_cue_and_formula_tokens(anchor_text: str) -> str:
    """Mask attribution cues and stock glue tokens so lexical overlap measures the claim, not the introducer."""
    raw = norm_quotes(strip_diacritics(anchor_text or ""))
    masked = _CUE_ONLY_STRIP_RE.sub(" ", raw)
    return re.sub(r"\s+", " ", masked).strip(" .,;:?!()[]–—-")


def is_generic_cue_or_stock_formula(anchor_text: str) -> bool:
    """True when `anchor_text` is pure attribution cue / generic glue without substantive quoted claim."""
    raw = norm_quotes(str(anchor_text or "")).strip(".,;:?!()[]–—- ")
    if not raw:
        return True
    if raw in _GENERIC_GLUE_PHRASES:
        return True
    meta_rx = load_compiled_adaptive_regex_from_disk(
        "non_citational_metalanguage_he",
        prefix_expr=r"^(?:[ובהלמשכד]{0,2})",
        suffix_expr=r"$",
    )
    if meta_rx.match(strip_diacritics(raw)):
        return True
    if _LOCUS_NUM_RE.search(raw) and any(k in raw for k in ("פרק", "דף", "סימן", "הלכות", "פ'", 'פ"', ":")):
        return False
    stripped = strip_cue_and_formula_tokens(raw)
    stripped = re.sub(r"[\"'״׳.,;:?!()\[\]–—\-]+", " ", stripped)
    rem = [w for w in stripped.split() if len(w) >= 2 and w not in STOPWORDS_HE]
    return len(rem) == 0


_CLAUSE_SPLIT_RE = re.compile(r"[,.;?!]")
_SHAM_TOKEN_RE = re.compile(r"(?:^|\s)שם(?:$|[\s,.:;)])")
_HE_ONLY_WORD_RE = re.compile(r"^[\u05D0-\u05EA]+$")
_REG_CUE_CACHE: dict[tuple[int, int, int], tuple[frozenset[str], frozenset[str], frozenset[str]]] = {}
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


def _registry_cue_index(
    reg: WorksRegistry,
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Build prefix-free cue stems, multi-word cues, and structural book exclusions."""
    ck = (id(reg), len(reg.works), len(reg.authors))
    cached = _REG_CUE_CACHE.get(ck)
    if cached is not None:
        return cached

    skip_books: set[str] = set()
    for sb_key in ("tanach_books", "bavli_tractates"):
        for row in reg.structural_books.get(sb_key, ()):
            he_val = row.get("he")
            raw_name = he_val[0] if isinstance(he_val, (list, tuple)) and he_val else he_val
            if raw_name:
                skip_books.add(norm_quotes(str(raw_name)).strip())
    for work in reg.works:
        if work.corpus_id in ("tanach", "bavli"):
            for bname in (work.sefer_he, *work.aliases_he):
                if bname:
                    skip_books.add(norm_quotes(str(bname)).strip())

    raw_acronyms: list[str] = []
    candidate_strings: list[tuple[str, bool]] = []

    def _collect(raw_cue: str, *, allow_single: bool) -> None:
        for sub in re.split(r"[()\[\]]", raw_cue or ""):
            cq = norm_quotes(sub).strip(".,;: ")
            if len(cq) < 3:
                continue
            words = cq.split()
            if len(words) >= 2:
                candidate_strings.append((cq, allow_single))
            elif '"' in cq or "'" in cq:
                raw_acronyms.append(cq)
            else:
                candidate_strings.append((cq, allow_single))

    for abbr in reg.work_abbreviations:
        _collect(abbr, allow_single=False)
    for author in reg.authors.values():
        _collect(author.canonical_he, allow_single=False)
        for alias in author.aliases_he:
            _collect(alias, allow_single=True)
        for abbr in author.abbreviations_he:
            _collect(abbr, allow_single=False)
    for work in reg.works:
        allow_s = work.category != "tanach"
        _collect(work.sefer_he, allow_single=allow_s)
        for alias in (*work.aliases_he, *work.external_work_he_aliases):
            _collect(alias, allow_single=False)

    clean_acros: set[str] = set()
    for stem in deduplicate_proclitic_aliases(raw_acronyms, min_core_len=2):
        # Strip leading definite article ה on acronyms (e.g. הגר"א -> גר"א) so וב/לה proclitics also match
        if (
            stem.startswith("ה")
            and len(stem) >= 4
            and stem[1] not in ('"', "'")
            and len(re.findall(r"[\u05D0-\u05EA]", stem[1:])) >= 3
        ):
            clean_acros.add(stem[1:])
        else:
            clean_acros.add(stem)

    single_cues: set[str] = set()
    multi_phrases: set[str] = set()
    for cq, allow_single in candidate_strings:
        words = cq.split()
        if len(words) >= 2:
            if cq not in skip_books:
                multi_phrases.add(cq)
        elif (
            allow_single
            and _HE_ONLY_WORD_RE.match(cq)
            and len(cq) >= 5
            and cq not in STOPWORDS_HE
            and cq not in skip_books
        ):
            single_cues.add(cq)

    built = (frozenset(clean_acros) | frozenset(single_cues), frozenset(multi_phrases), frozenset(skip_books))
    if len(_REG_CUE_CACHE) > 8:
        _REG_CUE_CACHE.clear()
    _REG_CUE_CACHE[ck] = built
    return built


def _tokenize_cue_window(text_nq: str) -> list[str]:
    return [tok for raw in (text_nq or "").split() if (tok := raw.strip(".,;:?!()[]"))]


def _tokens_match_stems(
    toks: Sequence[str],
    single_stems: frozenset[str],
    multi_stems: frozenset[str],
) -> bool:
    """True if any token or contiguous `2..4`-word window in `toks` matches a cue stem with valid proclitics."""
    n_toks = len(toks)
    for i, tok in enumerate(toks):
        if strip_proclitic_prefix(tok, single_stems) is not None:
            return True
        if multi_stems:
            for win_len in (2, 3, 4):
                if i + win_len <= n_toks:
                    ngram = " ".join(toks[i : i + win_len])
                    if strip_proclitic_prefix(ngram, multi_stems) is not None:
                        return True
    return False


def _matches_registry_cue(text_nq: str, *, sref: str, reg: WorksRegistry) -> bool:
    """True if `text_nq` names a registered work/author acronym, multi-word title, or the citation's target work."""
    if not text_nq:
        return False
    toks = _tokenize_cue_window(text_nq)
    if not toks:
        return False
    all_single_cues, multi_phrases, skip_books = _registry_cue_index(reg)
    if _tokens_match_stems(toks, all_single_cues, multi_phrases):
        return True
    ent = reg.lookup_sefaria(sref) if sref else None
    target_singles: set[str] = set()
    target_multis: set[str] = set()
    target_names: list[str] = []
    if ent is not None:
        target_names.extend([ent.sefer_he, *ent.aliases_he, *ent.external_work_he_aliases])
        if ent.author_id in reg.authors:
            au = reg.authors[ent.author_id]
            target_names.extend([au.canonical_he, *au.abbreviations_he])
    elif ":" in sref and reg.is_external_ref(sref):
        base = sref.split(":", 1)[1].split("#", 1)[0].split(",", 1)[0].split("/", 1)[0].strip()
        if base:
            target_names.append(base)
    for tn in target_names:
        tq = norm_quotes(tn or "").strip()
        if len(tq) < 4 or tq in skip_books:
            continue
        if " " in tq:
            target_multis.add(tq)
        else:
            target_singles.add(tq)
    if target_singles or target_multis:
        return _tokens_match_stems(toks, frozenset(target_singles), frozenset(target_multis))
    return False


def _has_explicit_or_registry_cue(text_nq: str, *, sref: str, reg: WorksRegistry) -> bool:
    if not text_nq:
        return False
    toks = _tokenize_cue_window(text_nq)
    if not toks:
        return False
    if _tokens_match_stems(toks, _EXPLICIT_SINGLE_STEMS, _EXPLICIT_MULTI_PHRASES):
        return True
    return _matches_registry_cue(text_nq, sref=sref, reg=reg)


def has_local_explicit_cue(cit: Mapping[str, Any], segment_raw: str) -> bool:
    """True when the citation itself or the clause-local pre-span window carries an explicit cue."""
    return _has_local_explicit_cue_with_reg(cit, segment_raw, reg=get_works_registry())


def _has_local_explicit_cue_with_reg(cit: Mapping[str, Any], segment_raw: str, *, reg: WorksRegistry) -> bool:
    cid = str(cit.get("citation_id") or "")
    if cid.startswith(("cit-cue-", "cit-vag-")):
        return True
    sa = cit.get("source_anchor") or {}
    cs = int(sa.get("char_start") or 0)
    ce = int(sa.get("char_end") or 0)
    sref = str(cit.get("sefaria_ref") or "").strip()
    exact_nq = norm_quotes(str(sa.get("exact_text") or ""))
    if _has_explicit_or_registry_cue(exact_nq, sref=sref, reg=reg):
        return True
    pre_win = segment_raw[max(0, cs - 55) : cs]
    breaks = list(_CLAUSE_SPLIT_RE.finditer(pre_win))
    if breaks:
        pre_win = pre_win[breaks[-1].end() :]
    win_l_nq = norm_quotes(f"{pre_win} {exact_nq[:24]}".strip())
    if _has_explicit_or_registry_cue(win_l_nq, sref=sref, reg=reg):
        return True
    if ce > cs:
        tail = segment_raw[ce : min(len(segment_raw), ce + 24)]
        # Only parenthetical right-hand locus citations count — never cues after comma/clause breaks
        tail_stripped = tail.lstrip()
        if tail_stripped.startswith("("):
            close_idx = tail_stripped.find(")")
            paren_chunk = tail_stripped[: close_idx + 1] if close_idx >= 0 else tail_stripped
            if _has_explicit_or_registry_cue(norm_quotes(paren_chunk), sref=sref, reg=reg):
                return True
    return False


def compute_prose_log_odds(
    phrase_text: str,
    *,
    sqlite_cur: sqlite3.Cursor,
) -> tuple[float, int, int]:
    """Return `(log_odds, sm_prose_df, tier1_4_canon_df)` comparing 68-vol *Shem MiShmuel* vs. classical canon."""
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
                    JOIN segments s ON s.rowid = f.rowid
                    WHERE f.he_consonants MATCH ? AND COALESCE(s.chronology_tier, 6) <= 4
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
    *,
    cur_tier: int,
) -> bool:
    """True when unattributed non-Tanach prose shares >=45% of its substantive stems with a same-or-earlier citation."""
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
        other_tier, _ = classify_witness_chronology(
            str(other.get("sefaria_ref") or ""),
            str(other.get("category") or ""),
        )
        if other_tier > cur_tier:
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

    # 1. Adaptive non-citational prose/template/metalanguage suppression
    if store.is_non_citational_phrase(exact):
        return WorthinessDecision(False, orig_mode, False, False, False, 2.0, "adaptive_non_citational_phrase")
    meta_full_rx = load_compiled_adaptive_regex_from_disk(
        "non_citational_metalanguage_he",
        prefix_expr=r"^(?:[ובהלמשכד]{0,2})",
        suffix_expr=r"$",
        learning_path=store.path,
    )
    clean_exact_meta = norm_quotes(strip_diacritics(exact)).strip(".,;:?!()[]–—- ")
    if clean_exact_meta and meta_full_rx.match(clean_exact_meta):
        return WorthinessDecision(False, orig_mode, False, False, False, 2.0, "adaptive_non_citational_metalanguage")
    # 1b. Unframed homonymous External:<Title> book-title ghosts (e.g. `כי שבת הוא נחלת יעקב` -> `External:נחלת יעקב`)
    if sref.startswith("External:") and cit.get("source_text_available") is False:
        ext_title_norm = norm_quotes(strip_diacritics(sref.split(":", 1)[1])).strip()
        if (
            ext_title_norm
            and " " in ext_title_norm
            and clean_exact_meta == ext_title_norm
            and not clean_exact_meta.startswith(("ב", "וב", "שב", "כב", "מב"))
        ):
            pre_hom_toks = [
                norm_quotes(strip_diacritics(t)).strip(".,;:?!()[]") for t in segment_raw[max(0, cs - 26) : cs].split()
            ]
            pre_hom_toks = [t for t in pre_hom_toks if t]
            has_bib_cue = any(
                t.lstrip("ובשדכלמ") in ("ספר", 'בס"', "כתב", "פירש", 'כמ"ש', "מבואר", "איתא", "בשם", "דברי")
                for t in pre_hom_toks[-2:]
            )
            if not has_bib_cue:
                return WorthinessDecision(False, orig_mode, False, False, False, 1.5, "unframed_homonymous_book_title")

    # 2. Ambiguous / homonymous work disambiguation against clause-local attribution cues
    pre_dis = segment_raw[max(0, cs - 55) : cs]
    dis_breaks = list(_CLAUSE_SPLIT_RE.finditer(pre_dis))
    if dis_breaks:
        pre_dis = pre_dis[dis_breaks[-1].end() :]
    tail_raw = segment_raw[ce : min(len(segment_raw), ce + 25)] if ce > cs else ""
    tail_dis = ""
    tail_l = tail_raw.lstrip()
    if tail_l.startswith("("):
        close_idx = tail_l.find(")")
        tail_dis = tail_l[: close_idx + 1] if close_idx >= 0 else tail_l
    win_he = " ".join(p for p in (pre_dis.strip(), exact, tail_dis) if p)
    disambig = reg.disambiguate_ambiguous_work(sref, win_he, store=store, sqlite_cur=sqlite_cur)
    from .disciple_witnesses import is_registered_disciple_witness_for_window

    is_disciple_witness = is_registered_disciple_witness_for_window(sref, win_he)
    if not disambig["compatible"] and not is_disciple_witness:
        return WorthinessDecision(False, orig_mode, False, False, True, 0.0, str(disambig["reason"]))

    # 3. Chronology & explicit attribution check
    tier, era_yr = classify_witness_chronology(sref, cat)
    if era_yr is not None and era_yr > 1926:
        return WorthinessDecision(False, orig_mode, False, False, False, 0.0, "post_1926_anachronism")

    explicit_cue = _has_local_explicit_cue_with_reg(cit, segment_raw, reg=reg) or is_disciple_witness
    log_odds, sm_df, canon_df = 0.0, 0, 0
    _log_odds_loaded = False

    def _ensure_log_odds() -> tuple[float, int, int]:
        nonlocal log_odds, sm_df, canon_df, _log_odds_loaded
        if not _log_odds_loaded:
            log_odds, sm_df, canon_df = compute_prose_log_odds(exact, sqlite_cur=sqlite_cur)
            _log_odds_loaded = True
        return log_odds, sm_df, canon_df

    is_glue = _is_syntactic_discourse_glue(exact)
    ver_flags = {
        str(f) for f in (((cit.get("verification") or {}).get("accuracy_scores") or {}).get("action_flags") or [])
    }
    can_excerpt = str(cit.get("canonical_excerpt_he") or "")

    # Reject bare introducer/authority stubs even when explicit cues (`שאמרו ז"ל`, `והנה ידוע`) appear inside them,
    # unless the span explicitly names a specific work/author, anaphoric `שם` locus, or is a non-empty `cit-cue-*`
    # topical reference immediately after an explicit authority cue (e.g. `בכתבי האריז"ל שהיא יצחק`).
    if is_glue and cat != "tanach":
        stripped_core = _strip_introducer_tokens(exact)
        has_named_work_or_sham = bool(
            _SHAM_TOKEN_RE.search(exact)
            or _matches_registry_cue(norm_quotes(exact), sref=sref, reg=reg)
            or (cid.startswith("cit-cue-") and any(s not in _CONNECTOR_STEMS for s in _content_stems(stripped_core)))
        )
        if not has_named_work_or_sham and (
            not stripped_core or len([s for s in _content_stems(stripped_core) if s not in _CONNECTOR_STEMS]) <= 1
        ):
            return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "bare_introducer_glue")

    # 3a-0. Singleton `cit-vag-*` unattributed Late Acharonim without `collective_witnesses`
    if (
        cid.startswith("cit-vag-")
        and not cit.get("collective_witnesses")
        and tier >= TIER_LATE_ACHARONIM
        and (
            not explicit_cue or ("EXPLICIT_WORK_MISMATCH" in ver_flags and "UNATTRIBUTED_LATE_CONCURRENCY" in ver_flags)
        )
    ):
        return WorthinessDecision(
            False, orig_mode, False, False, True, log_odds, "singleton_vague_late_acharon_mismatch"
        )

    if not explicit_cue and "EXPLICIT_WORK_MISMATCH" in ver_flags and tier >= TIER_RISHONIM:
        return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "explicit_work_mismatch")

    if _has_conflicting_trailing_authority(exact, sref, cat) and tier >= TIER_RISHONIM:
        return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "trailing_authority_mismatch")

    if not explicit_cue and is_glue and tier >= TIER_RISHONIM:
        return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "syntactic_discourse_glue")

    # 3b. Entity/quantifier-only `cit-mem-*` allusions across ALL categories (including Tanach: e.g. `'אברהם יצחק ויעקב' -> Leviticus 26:42`)
    if not explicit_cue and (
        (cid.startswith("cit-mem-") and orig_mode == "implicit_allusion")
        or (cat != "tanach" and orig_mode == "implicit_allusion")
    ):
        from .corpus_quote_memory import count_predicative_quote_memory_stems

        pred_cnt = count_predicative_quote_memory_stems(exact, learning_path=store.path)
        if pred_cnt <= 1:
            return WorthinessDecision(
                False, orig_mode, False, False, False, log_odds, "entity_or_quantifier_only_allusion"
            )

    # 3b-ter. Unattributed secondary Midrash anthologies (`Midrash Lekach Tov`, `Midrash Sekhel Tov`, `Midrash Aggadah`) & low-confidence memory allusions
    if not explicit_cue and cat != "tanach":
        is_sec_anth = reg.is_secondary_anthology_ref(sref) or sref.startswith(("Midrash Lekach Tov", "Midrash Aggadah"))
        if is_sec_anth and (
            "VERSE_ONLY_CONTEXT_MISMATCH" in ver_flags or cid.startswith("cit-mem-") or orig_mode == "implicit_allusion"
        ):
            return WorthinessDecision(
                False, orig_mode, False, False, True, log_odds, "unattributed_secondary_anthology_allusion"
            )
        if cid.startswith("cit-mem-") and orig_mode == "implicit_allusion":
            acc_sc = (cit.get("verification") or {}).get("accuracy_scores") or {}
            if "VERSE_ONLY_CONTEXT_MISMATCH" in ver_flags or (
                acc_sc.get("triage_tier") == "escalate" and float(acc_sc.get("composite_score") or 1.0) < 0.70
            ):
                return WorthinessDecision(
                    False, orig_mode, False, False, False, log_odds, "low_confidence_memory_allusion"
                )

    if not explicit_cue and tier >= TIER_EARLY_ACHARONIM:
        w_ent = reg.lookup_sefaria(sref)
        w_key = w_ent.work_id if w_ent is not None else sref.split(",", 1)[0].strip()
        prec, obs_tot = store.get_work_unattributed_precision(w_key)
        is_concept = False
        if orig_mode == "implicit_allusion" and not is_glue and prec >= 0.70 and obs_tot >= 2:
            _ensure_log_odds()
            is_concept = canon_df >= 1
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
        if (not can_excerpt or ordered_token_coverage(exact, can_excerpt) < 0.70) and _echoes_nearby_cited_verse(
            exact, seg_citations, cs, ce, cid
        ):
            return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "echoes_nearby_cited_verse")
        if (
            can_excerpt
            and ordered_token_coverage(exact, can_excerpt) < 0.58
            and _echoes_nearby_source_stems(exact, seg_citations, cid, cur_tier=tier)
        ):
            return WorthinessDecision(False, orig_mode, False, False, True, log_odds, "unattributed_prose_echo")

    if not explicit_cue and tier >= TIER_RISHONIM:
        if is_glue:
            return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "syntactic_discourse_glue")
        if orig_mode != "implicit_allusion" and (not can_excerpt or ordered_token_coverage(exact, can_excerpt) < 0.55):
            _ensure_log_odds()
            if sm_df >= 5 and log_odds >= 0.8 and canon_df == 0:
                return WorthinessDecision(False, orig_mode, False, False, False, log_odds, "high_sm_prose_log_odds")

    # 4. Prune single-word non-Tanach fragments (`direct_quote`/`paraphrase` < 2 words when digitized or unattributed),
    # while preserving grounded `explicit_locus` authority cues (`ובזוה"ק`, `כברש"י`, `כבמדרש`) and `implicit_allusion`.
    words = exact.split()
    if (
        len(words) < 2
        and cat != "tanach"
        and orig_mode not in ("implicit_allusion", "explicit_locus")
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
