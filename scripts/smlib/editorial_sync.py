"""Deterministic cross-layer editorial synchronization (`scripts/smlib/editorial_sync.py`).

Pure Python stdlib module keeping `segments[].editorial.sub_segments` and
`segments[].editorial.punct_edits` strictly synchronized with active citations,
`self_refs`, `rashei_tevos`, `glosses_he`, and `typos`:
  - Whole-token quote-core computation (`compute_quote_core`) via Smith-Waterman
    alignment with conjunction/meta-tail trimming and zero mid-word slicing.
  - Bidirectional constraint solver (`solve_sub_segment_boundaries`) replacing
    left-biased shifting, honoring span vetoes, introducer vetoes, rhetoric cues,
    minimum displacement, and `step_he` lexical affinity.
  - Full segment/shard editorial sync (`sync_segment_editorial`,
    `sync_shard_editorial`) including unsplit segments and terminal punctuation.
  - In-memory parity checker (`verify_segment_editorial_parity`) for `validate_data.py`
    without adding schema fields.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from functools import lru_cache
from pathlib import Path
import re
import sys
from typing import Any

from .schemas import EditorialSubSegmentDict

_SCRIPTS_ROOT = str(Path(__file__).resolve().parents[1])
if _SCRIPTS_ROOT not in sys.path:
    sys.path.insert(0, _SCRIPTS_ROOT)

from . import hebrew_ref_data as _hrd
from .adaptive_patterns import (
    load_compiled_adaptive_regex_from_disk,
    load_effective_pattern_set_from_disk,
    load_effective_pattern_tuple_from_disk,
)
from .chronology import TIER_LATE_ACHARONIM, classify_witness_chronology
from .hebrew_norm import (
    STOPWORDS_HE,
    expand_divine_name,
    expand_piotrkow_contractions,
    expand_search_abbreviations,
    fold_final_letters,
    matches_with_proclitics,
    norm_quotes,
    norm_search_text,
    skeleton_vav_yod,
    strip_proclitic_prefix,
    strip_proclitics,
)
from .hebrew_text import DIACRITICS_RE, strip_diacritics
from .quote_worthiness import has_local_explicit_cue, ordered_token_coverage

__all__ = [
    "TRAILING_META_TOKENS",
    "CLAUSE_BREAK_STEMS",
    "OPEN_INTRODUCER_STEMS",
    "ALWAYS_INTRO_STEMS",
    "CONTEXT_INTRO_STEMS",
    "CANONICAL_INTRO_STEMS",
    "is_leading_intro_token",
    "rt_overlaps",
    "source_stem_set",
    "token_matches_source",
    "is_syntactic_indirect_paraphrase",
    "compute_quote_core",
    "solve_sub_segment_boundaries",
    "sync_segment_editorial",
    "sync_shard_editorial",
    "verify_segment_editorial_parity",
]

_WS_TOK_RE = re.compile(r"\S+")
_HE_LETTER_RE = re.compile(r"[\u05D0-\u05EA]")

TRAILING_META_TOKENS: frozenset[str] = frozenset(
    {'עכ"ל', 'עכ"ד', 'עי"ש', 'עיי"ש', 'ע"ש', "וכו'", "וגו'", "וכולי", "בלבד", "וגומר"}
)

CLAUSE_BREAK_STEMS: frozenset[str] = frozenset(
    {"אך", "אבל", "ואולם", 'ע"כ', "לכן", "לכך", "דהיינו", "זהו", "נמצא", 'י"ל', 'א"כ'}
)

OPEN_INTRODUCER_STEMS: frozenset[str] = frozenset(
    {
        "כמו",
        "שכתוב",
        'כמ"ש',
        "שנאמר",
        "נאמר",
        "כתיב",
        "איתא",
        "תניא",
        "תנו",
        'ת"ר',
        "אמר",
        "אמרו",
        "אומר",
        "אומרת",
        "מדרש",
        'מד"ר',
        'ז"ל',
        "לשון",
        "להלן",
        "לעיל",
        "הלוא",
        "הלא",
        "מבואר",
        "אמרינן",
    }
)

# Strictly prefix-free unambiguous citation introducer stems (matched with 0-3 proclitics via smlib.hebrew_norm).
ALWAYS_INTRO_STEMS: frozenset[str] = frozenset(
    {
        "כמו",
        "שכתוב",
        "נאמר",
        "כתיב",
        "שנינו",
        "איתא",
        "תניא",
        'ת"ר',
        "תנן",
        "תוס'",
        "ירושלמי",
        "תרגום",
        "אונקלוס",
        "מפורש",
        'ז"ל',
        "אמרינן",
        'מ"ש',
        'מ"ר',
        'ב"ר',
        'שמו"ר',
        'ויק"ר',
        'במדב"ר',
        'ד"ה',
        'ארז"ל',
        'חכז"ל',
        'אריז"ל',
        'פרש"י',
        'פירש"י',
        'רש"י',
        'רמב"ן',
        'רמב"ם',
        'ש"ס',
        'מד"ר',
        'זוה"ק',
        'תקה"ז',
        "גמ'",
        'עפימ"ש',
        'עפמ"ש',
        'כמש"נ',
    }
)
_ALWAYS_INTRO_STEMS: frozenset[str] = ALWAYS_INTRO_STEMS

CONTEXT_INTRO_STEMS: frozenset[str] = frozenset(
    {
        "כתוב",
        "כתב",
        "אמר",
        "אמרו",
        "אומר",
        "אומרת",
        "מדרש",
        "גמרא",
        "זוהר",
        "פסוק",
        'מהר"ל',
        'מהרש"א',
        'ריטב"א',
        'רשב"א',
        "תנחומא",
        "פסיקתא",
        "ילקוט",
        'ילק"ש',
        'יע"ד',
        'יש"מ',
        "פרשת",
        "פרשה",
        "פרק",
        "הלכות",
        "ספר",
        "מאמר",
        "מאמרם",
        "הגדה",
        "דברי",
        "ליקוטי",
        "סימן",
        "דף",
        "רמז",
        "אות",
        "רבה",
        "משנה",
        "סוף",
        "שם",
        "לעיל",
        "בפנים",
        "יצירה",
        "עזרא",
        "כתבי",
        "תשובה",
        "מלכים",
        "מלאכים",
        "חנוכה",
        "ה'",
        "פ'",
        "פר'",
        "מהל'",
        "בהל'",
        "סי'",
        'פ"ט',
        'פ"ה',
        'מ"י',
        'ע"א',
        'ע"ב',
        'ח"א',
        'ח"ב',
        'ח"ג',
    }
)
_CONTEXT_INTRO_STEMS: frozenset[str] = CONTEXT_INTRO_STEMS
CANONICAL_INTRO_STEMS: frozenset[str] = ALWAYS_INTRO_STEMS | CONTEXT_INTRO_STEMS
_NO_PROCLITIC_WRAPPER_STEMS: frozenset[str] = frozenset({"שם", "דף", "אות", "סוף"})


def is_leading_intro_token(token: str) -> bool:
    """Single source of truth for detecting a leading citation introducer before an opening quote mark."""
    clean = norm_quotes(strip_diacritics(token or "")).strip('.,;:?!()[]"״”’“‘ \t\n').lstrip("'׳")
    if not clean:
        return False
    if matches_with_proclitics(clean, ALWAYS_INTRO_STEMS):
        return True
    hit = strip_proclitic_prefix(clean, CONTEXT_INTRO_STEMS)
    if hit is None or not hit[0]:
        return False
    return len(hit[1]) >= 3 and hit[1] not in _NO_PROCLITIC_WRAPPER_STEMS


_RHETORIC_SPLIT_STEMS: frozenset[str] = frozenset(
    {
        "אך",
        "אבל",
        "ואולם",
        "הנה",
        "נראה",
        'לפי"ז',
        'ע"כ',
        'הנ"ל',
        'להנ"ל',
        "במדרש",
        "אמנם",
        "ועוד",
        'י"ל',
    }
)

_EXTRA_WRAPPER_TOKENS: frozenset[str] = frozenset(
    {"בשינוי", "לשון", "מעט", "הצריך", "לענינינו", "לעניינינו", "על", "בן", "בר", "רב", "רבי", "בשם", "של"}
)


def _has_pre_locus_framing_marker(pre_txt: str, *, learning_path: Path | None = None) -> bool:
    """Return True when `pre_txt` ends with an adaptive `pre_locus_framing_markers_he` token (with 0-2 proclitics)."""
    if not pre_txt:
        return False
    rx = load_compiled_adaptive_regex_from_disk(
        "pre_locus_framing_markers_he",
        prefix_expr=r"(?:^|[\s,(\[])(?:[ובהלמשכד]{0,2})",
        suffix_expr=r"\s*$",
        learning_path=learning_path,
    )
    return bool(rx.search(strip_diacritics(pre_txt)))


_COMMENTARY_INTERNAL_CUE_RE = re.compile(
    r"^(?:ש?פ[יי]?רש[\"״']י|ש?פ[יי]?ר[\"״']ש[יי]|כ?מ[\"״]ש\s+רש[\"״']י|ש?פי['׳]|ו?פ[יי]?רש[\"״']י)$"
)
_TRAILING_AUTH_CUE_RE = re.compile(
    r"^ו?ב?(?:זוה[\"״']ק|זוהר|תקה[\"״']ז|רש[\"״']י|רמב[\"״']ן|תוס['׳]|תוספות|מדרש|מד[\"״']ר|ש[\"״']ס|גמ['׳]|גמרא|כמ[\"״]ש|כדאיתא|וכמ[\"״]ש|וכדאיתא)$"
)
_NEGATIVE_DIYUK_TAIL_RE = re.compile(r"^ו?ל[או]\s+(?:נאמר|כתב|כתיב|אמר|הוזכר|קאמר|דבר|דיבר|מזכיר)\b")
_LEADING_CONJ_WITH_COMMA: frozenset[str] = frozenset({"כי", "דכי", "הרי", "שהרי", "אף", "הנה", "והנה", "אך", "אבל"})
_EXTENDED_CLAUSE_BREAKS: frozenset[str] = CLAUSE_BREAK_STEMS | {
    "אך",
    "אבל",
    "רק",
    "אלא",
    "היינו",
    "ודווקא",
    "ודוקא",
    'ומ"מ',
    'וע"כ',
    "לפיכך",
}


_LOCATOR_UNIT_WORDS: frozenset[str] = frozenset(
    {"פרשה", "פרשת", "פרק", "הלכות", "סימן", "דף", "אות", "רמז", "פ'", "פר'", "הל'", "סי'", "ס'"}
)
_LOCATOR_EDGE_WORDS: frozenset[str] = frozenset({"ריש", "סוף", "תחילת", "אמצע"})
_META_BRIDGE_STEMS: frozenset[str] = frozenset({"קאי", "מיירי", "קאמר"})
_LOCATOR_NUMERAL_RE = re.compile(r"^(?:[א-ת]{1,3}['׳]|[א-ת]{1,3}[\"״][א-ת]{1,2})$")


@lru_cache(maxsize=1)
def _canonical_locator_names() -> tuple[frozenset[str], frozenset[str]]:
    """Build prefix-free single-word and multi-word Parsha/Book/Tractate locator names from `hebrew_ref_data`."""
    single: set[str] = set()
    multi: set[str] = set()
    sources: list[str] = []
    sources.extend(_hrd.BAVLI_TRACTATES_HE.values())
    sources.extend(v[0] for v in _hrd.TANACH_BOOKS_HE.values())
    sources.extend(_hrd.SHARED_TITLES_HE.values())
    from .catalog import NODE_CATALOG

    sources.extend(meta[4] for meta in NODE_CATALOG.values())
    for title in sources:
        clean = _clean_tok(title)
        for pref in ("פרשת ", "ספר ", "מגילת "):
            if clean.startswith(pref):
                clean = clean[len(pref) :].strip()
        parts = clean.split()
        if len(parts) == 1 and len(parts[0]) >= 2:
            single.add(parts[0])
        elif len(parts) >= 2:
            multi.add(" ".join(parts[:2]))
    return frozenset(single), frozenset(multi)


@lru_cache(maxsize=1)
def _canonical_bavli_and_hilchot_names() -> tuple[frozenset[str], frozenset[str]]:
    """Build prefix-free single-word Bavli tractate names and Mishneh Torah Hilchot words."""
    bavli: set[str] = set()
    hilchot: set[str] = set()
    for t_he in _hrd.BAVLI_TRACTATES_HE.values():
        c_b = _clean_tok(t_he)
        if len(c_b.split()) == 1 and len(c_b) >= 2:
            bavli.add(c_b)
    for h_he in _hrd.MISHNEH_TORAH_HILCHOT_HE.values():
        c_h = _clean_tok(h_he)
        for pref in ('רמב"ם, הלכות ', "הלכות "):
            if c_h.startswith(pref):
                body_h = c_h[len(pref) :].strip()
                if body_h:
                    for part in body_h.split():
                        if len(part) >= 2:
                            hilchot.add(part)
    hilchot.update({"חנוכה", "מגילה", "תפלה", "תפילה", "תשובה", "דעות", "שבת", "מלכים", "מלאכים"})
    return frozenset(bavli), frozenset(hilchot)


def _match_leading_locator_len(
    toks: list[dict[str, Any]],
    w0: int,
    w1: int,
    src_stems: set[str],
    loc_single: frozenset[str],
    loc_multi: frozenset[str],
    bavli_single: frozenset[str],
    hilchot_words: frozenset[str],
) -> int:
    """Return number of leading bibliographic locator tokens to trim (>=0), always leaving >=2 quote tokens."""
    rem = w1 - w0 + 1
    if rem < 3:
        return 0
    c0 = _clean_tok(str(toks[w0]["raw"]))
    if _token_matches_source(str(toks[w0]["raw"]), src_stems):
        return 0

    def _is_loc_arg(tok_raw: str) -> bool:
        cl = _clean_tok(tok_raw)
        if not cl or _token_matches_source(tok_raw, src_stems):
            return False
        if _LOCATOR_NUMERAL_RE.match(cl):
            return True
        if cl in loc_single or cl in hilchot_words:
            return True
        if cl in ("רבה", "זוטא", "קטן", "גדול", "קמא", "בתרא"):
            return True
        return False

    # Pattern A: `(ריש|סוף) + (הלכות/פ'/פרשה/פרק/סי' + arg | book/tractate/hilchot)`
    # e.g., `ריש הלכות חנוכה`, `ריש פ' בהעלותך`, `ריש פסחים`
    if c0 in _LOCATOR_EDGE_WORDS and rem >= 4:
        c1 = _clean_tok(str(toks[w0 + 1]["raw"]))
        if c1 in _LOCATOR_UNIT_WORDS and not _token_matches_source(str(toks[w0 + 1]["raw"]), src_stems):
            span = 2
            while w0 + span <= w1 - 1 and span < 4 and _is_loc_arg(str(toks[w0 + span]["raw"])):
                span += 1
            if span >= 3 and (w1 - (w0 + span) + 1) >= 2:
                return span
        elif (c1 in loc_single or c1 in bavli_single) and not _token_matches_source(
            str(toks[w0 + 1]["raw"]), src_stems
        ):
            if (w1 - (w0 + 2) + 1) >= 2:
                return 2

    # Pattern B: `[Book/Tractate]? + (פרשה|פ'|פרק|הלכות|הל'|סימן|סי'|דף|אות|רמז) + [Numeral/Hilchot/Parsha]`
    # e.g., `ויקרא פרשה כ"ט`, `פרשה נ"ו`, `בראשית פ' כ"ז סי' ז'`, `הלכות חנוכה`
    if c0 in _LOCATOR_UNIT_WORDS and rem >= 4:
        span = 1
        while w0 + span <= w1 - 1 and span < 3 and _is_loc_arg(str(toks[w0 + span]["raw"])):
            span += 1
        if span >= 2 and (w1 - (w0 + span) + 1) >= 2:
            return span
    if c0 in loc_single and rem >= 5:
        c1 = _clean_tok(str(toks[w0 + 1]["raw"]))
        if c1 in _LOCATOR_UNIT_WORDS and not _token_matches_source(str(toks[w0 + 1]["raw"]), src_stems):
            span = 2
            while w0 + span <= w1 - 1 and span < 4 and _is_loc_arg(str(toks[w0 + span]["raw"])):
                span += 1
            if span >= 3 and (w1 - (w0 + span) + 1) >= 2:
                return span

    # Pattern C: Bare leading Bavli tractate (e.g., `יומא אל תקרי ונטמאתם בם`) when not in source text
    if c0 in bavli_single and rem >= 4:
        return 1

    # Pattern D: Leading meta-commentary bridge (`דקאי`, `דמיירי`) after authority introducer (`ובתרגום דקאי על...`)
    if matches_with_proclitics(c0, _META_BRIDGE_STEMS) and rem >= 4:
        return 1

    return 0


def trim_anchor_token_bounds(
    raw_full: str,
    toks: list[dict[str, Any]],
    w0: int,
    w1: int,
    src_stems: set[str],
    canonical_excerpt_he: str = "",
    *,
    is_commentary: bool = False,
    is_tanach: bool = False,
    is_verbatim_primary: bool = False,
) -> tuple[int, int]:
    """Trim swallowed Parsha/Tractate/Halacha locators, meta-bridges, comma+conjunctions, commentary cues, and post-break tails."""
    eff_verbatim = bool(is_tanach or is_verbatim_primary)
    loc_single, loc_multi = _canonical_locator_names()
    bavli_single, hilchot_words = _canonical_bavli_and_hilchot_names()

    # 1. Trim leading Parsha/Tractate/Halacha/Chapter locators and meta-bridges
    topic_stems = load_effective_pattern_set_from_disk("topic_framing_prepositions_he")
    changed_head = True
    while w0 < w1 and changed_head:
        changed_head = False
        raw_t0 = str(toks[w0]["raw"])
        clean_t0 = _clean_tok(raw_t0)
        cs_t0 = int(toks[w0]["cs"])
        pre_txt = raw_full[:cs_t0] if raw_full else ""
        if _has_pre_locus_framing_marker(pre_txt):
            if w1 - (w0 + 2) >= 2 and not str(toks[w0 + 2]["raw"]).startswith("("):
                bi = f"{clean_t0} {_clean_tok(str(toks[w0 + 1]['raw']))}"
                if bi in loc_multi:
                    w0 += 2
                    changed_head = True
                    continue
            if (
                clean_t0 in loc_single
                and (w1 - w0) >= 2
                and not str(toks[w0 + 1]["raw"]).startswith("(")
                and not _token_matches_source(raw_t0, src_stems)
            ):
                w0 += 1
                changed_head = True
                continue
        loc_trim = _match_leading_locator_len(
            toks, w0, w1, src_stems, loc_single, loc_multi, bavli_single, hilchot_words
        )
        if loc_trim > 0:
            w0 += loc_trim
            changed_head = True
            continue
        if raw_t0.rstrip().endswith(",") and clean_t0 in _LEADING_CONJ_WITH_COMMA and (w1 - w0) >= 2:
            w0 += 1
            changed_head = True
            continue
        if clean_t0 in ("שהי'", "יהי'", "והי'", "הי'") and not _token_matches_source(raw_t0, src_stems):
            w0 += 1
            changed_head = True
            continue
        # 1b. Duplicate-stem framing prefix (`בבריאת [העולם] עולם חסד יבנה` -> `עולם חסד יבנה`)
        if (w1 - w0) >= 2 and canonical_excerpt_he.strip():
            st0 = fold_final_letters(
                skeleton_vav_yod(
                    strip_proclitics(norm_search_text(clean_t0, expand_abbr=False), max_strip=1, min_stem_len=3)
                )
            )
            clean_t1 = _clean_tok(str(toks[w0 + 1]["raw"]))
            st1 = fold_final_letters(
                skeleton_vav_yod(
                    strip_proclitics(norm_search_text(clean_t1, expand_abbr=False), max_strip=1, min_stem_len=3)
                )
            )
            if len(st0) >= 3 and st0 == st1:
                src_seq = [
                    fold_final_letters(skeleton_vav_yod(strip_proclitics(sw, max_strip=1, min_stem_len=3)))
                    for sw in norm_search_text(canonical_excerpt_he.replace("־", " "), expand_abbr=False).split()
                    if sw
                ]
                has_geminate_in_witness = any(
                    src_seq[i_s] == st0 and src_seq[i_s + 1] == st0 for i_s in range(len(src_seq) - 1)
                )
                if not has_geminate_in_witness:
                    w0 += 1
                    changed_head = True
                    continue
        # 1c. Verbatim-primary distant-word / speech-subject prefix trim (`שאמרו [הגוים] עם ה' אלה ומארצו יצאו` -> `עם ה' אלה ומארצו יצאו`)
        if eff_verbatim and (w1 - w0) >= 3 and canonical_excerpt_he.strip() and raw_full:
            cur_cs_t = int(toks[w0]["cs"])
            nxt_cs_t = int(toks[w0 + 1]["cs"])
            cur_ce_t = int(toks[w1]["ce"])
            al_t = _aligned_bounds(raw_full[cur_cs_t:cur_ce_t], canonical_excerpt_he)
            if al_t is not None and (cur_cs_t + al_t[0]) >= nxt_cs_t:
                w0 += 1
                changed_head = True
                continue
        # Pre-complementizer topic-framing NP head (`בענין גלות [מצרים] שישראל...` -> `שישראל...`)
        if pre_txt and canonical_excerpt_he.strip() and (w1 - w0) >= 4:
            pre_tail = re.split(r"[.?!,:;()\[\]]", pre_txt[max(0, len(pre_txt) - 40) :])[-1]
            if pre_tail.strip():
                has_topic_prep = False
                for p_raw in pre_tail.split()[-3:]:
                    p_hit = strip_proclitic_prefix(_clean_tok(p_raw), topic_stems, allow_leading_he_drop=True)
                    if p_hit is not None and any(ch in p_hit[0] for ch in ("ב", "ל", "מ")):
                        has_topic_prep = True
                        break
                if has_topic_prep and not clean_t0.startswith(("ש", "ד")):
                    cur_cs_0 = int(toks[w0]["cs"])
                    cur_ce_0 = int(toks[w1]["ce"])
                    sub_0 = raw_full[cur_cs_0:cur_ce_0]
                    al_0 = _aligned_bounds(sub_0, canonical_excerpt_he)
                    if al_0 is not None and al_0[0] > 0:
                        al_abs_start = cur_cs_0 + al_0[0]
                        snapped_k = 0
                        for k_step in (1, 2):
                            if w0 + k_step < w1 and (w1 - (w0 + k_step)) >= 3:
                                tk_clean = _clean_tok(str(toks[w0 + k_step]["raw"]))
                                tk_cs = int(toks[w0 + k_step]["cs"])
                                if len(tk_clean) >= 4 and tk_clean.startswith(("ש", "ד")) and al_abs_start >= tk_cs:
                                    snapped_k = k_step
                                    break
                        if snapped_k > 0:
                            w0 += snapped_k
                            changed_head = True
                            continue

    # 2. Skip internal commentary introducer `[base_word] שפירש"י ...` on commentary citations
    if is_commentary and (w1 - w0) >= 2:
        for k in range(w0, min(w1 - 1, w0 + 3)):
            if _COMMENTARY_INTERNAL_CUE_RE.match(_clean_tok(str(toks[k]["raw"]))):
                if w1 - (k + 1) >= 2:
                    w0 = k + 1
                break

    # 3. Truncate trailing authority introducers (`ובזוה"ק`, `וכמ"ש`) & unaligned post-comma clause/diyuk tails
    while w1 > w0:
        t_last_clean = _clean_tok(str(toks[w1]["raw"]))
        if _TRAILING_AUTH_CUE_RE.match(t_last_clean) and not _token_matches_source(str(toks[w1]["raw"]), src_stems):
            w1 -= 1
            continue
        break

    if canonical_excerpt_he.strip() and (w1 - w0) >= 2:
        cur_cs = int(toks[w0]["cs"])
        cur_ce = int(toks[w1]["ce"])
        sub_txt = raw_full[cur_cs:cur_ce] if raw_full else " ".join(str(toks[k]["raw"]) for k in range(w0, w1 + 1))
        al = _aligned_bounds(sub_txt, canonical_excerpt_he)
        al_ce_abs = (cur_cs + al[1]) if al is not None else -1

        for k in range(w0 + 2, w1 + 1):
            prev_raw = str(toks[k - 1]["raw"])
            if not prev_raw.rstrip().endswith((",", ";", ":")):
                continue
            tail_words = " ".join(_clean_tok(str(toks[m]["raw"])) for m in range(k, min(w1 + 1, k + 3)))
            head_tok_clean = _clean_tok(str(toks[k]["raw"]))
            is_neg_diyuk = bool(_NEGATIVE_DIYUK_TAIL_RE.match(tail_words))
            is_clause_break = matches_with_proclitics(head_tok_clean, _EXTENDED_CLAUSE_BREAKS)
            if not (is_neg_diyuk or is_clause_break):
                continue
            tok_k_cs = int(toks[k]["cs"])
            # Keep post-comma break ONLY if it falls inside a verified contiguous ordered alignment AND isn't negative diyuk
            head_sub = (
                raw_full[cur_cs : int(toks[k - 1]["ce"])]
                if raw_full
                else " ".join(str(toks[m]["raw"]) for m in range(w0, k))
            )
            tail_sub = (
                raw_full[tok_k_cs:cur_ce] if raw_full else " ".join(str(toks[m]["raw"]) for m in range(k, w1 + 1))
            )
            norm_tail = norm_search_text(expand_search_abbreviations(tail_sub, include_aramaic=True))
            norm_src = norm_search_text(expand_search_abbreviations(canonical_excerpt_he, include_aramaic=True))
            if is_neg_diyuk and norm_tail and norm_tail not in norm_src:
                w1 = k - 1
                break
            if al_ce_abs > 0 and tok_k_cs >= al_ce_abs and (k - 1) - w0 >= 1:
                w1 = k - 1
                break
            if not _aligned_bounds(tail_sub, canonical_excerpt_he) and _aligned_bounds(head_sub, canonical_excerpt_he):
                w1 = k - 1
                break

    # 4. Verbatim-primary sentence-period mid-anchor split guard (`ואלה שמות. שקולים הן ישראל` -> `ואלה שמות`)
    _ABBR_PERIOD_EXEMPT = frozenset({"סי", "סעי", "עמ", "שו"})
    if eff_verbatim and (w1 - w0) >= 2:
        for k_p in range(w0 + 1, w1):
            rk_p = str(toks[k_p]["raw"]).rstrip()
            ck_p = _clean_tok(rk_p)
            if (
                rk_p.endswith(".")
                and len(ck_p) >= 2
                and '"' not in rk_p
                and "'" not in rk_p
                and "״" not in rk_p
                and "׳" not in rk_p
                and ck_p not in _ABBR_PERIOD_EXEMPT
            ):
                nxt_raw_p = str(toks[k_p + 1]["raw"])
                nxt_clean_p = _clean_tok(nxt_raw_p)
                strict_src_stems = _source_stem_set(canonical_excerpt_he) if canonical_excerpt_he.strip() else src_stems
                if matches_with_proclitics(nxt_clean_p, _EXTENDED_CLAUSE_BREAKS) or not _token_matches_source(
                    nxt_raw_p, strict_src_stems
                ):
                    w1 = k_p
                    break

    return w0, w1


def _tokenize_raw(raw: str) -> list[dict[str, Any]]:
    return [
        {"w": idx, "cs": m.start(), "ce": m.end(), "raw": m.group(0)}
        for idx, m in enumerate(_WS_TOK_RE.finditer(raw or ""))
    ]


def _clean_tok(raw_tok: str) -> str:
    return norm_quotes(strip_diacritics(raw_tok or "")).strip(".,;:?!()[]”’“‘ \t\n")


def _is_intro_or_wrapper(raw_tok: str) -> bool:
    clean = _clean_tok(raw_tok)
    if not clean:
        return False
    if clean in TRAILING_META_TOKENS or clean in _EXTRA_WRAPPER_TOKENS:
        return True
    if matches_with_proclitics(clean, _ALWAYS_INTRO_STEMS) or matches_with_proclitics(clean, OPEN_INTRODUCER_STEMS):
        return True
    hit = strip_proclitic_prefix(clean, _CONTEXT_INTRO_STEMS)
    if hit is not None and hit[0] and len(hit[1]) >= 3:
        return True
    _IN_QUOTE_CONTENT_ACRONYMS = {
        'א"י',
        'א"ע',
        'הקב"ה',
        'קוב"ה',
        'קב"ה',
        'הש"י',
        'השי"ת',
        'ע"ז',
        'ג"ע',
        'שפ"ד',
        'י"ט',
        'יו"ט',
        'ר"ח',
        'ב"נ',
        'ב"ד',
        'ת"ח',
        'ע"ה',
        'מ"ע',
        'ל"ת',
        'רמ"ח',
        'שס"ה',
        'ביהמ"ק',
        'כה"ג',
        'ק"ש',
        'ש"ש',
        'ת"ת',
        'רה"ר',
        'רה"י',
    }
    if '"' in clean:
        is_content_acro = (
            clean in _IN_QUOTE_CONTENT_ACRONYMS
            or strip_proclitic_prefix(clean, _IN_QUOTE_CONTENT_ACRONYMS) is not None
            or (len(clean) >= 4 and clean[0] == "ד" and clean[1:] in _IN_QUOTE_CONTENT_ACRONYMS)
        )
        if not is_content_acro and re.match(r"^(?:[פדמבלכהו])?[\u05D0-\u05EA]{1,3}\"[\u05D0-\u05EA]{0,2}$", clean):
            return True
    if (
        "'" in clean
        and clean not in ("הי'", "והי'", "יהי'", "אהי'", "בני'")
        and expand_divine_name(clean) == clean
        and expand_piotrkow_contractions(clean) == clean
        and re.match(r"^(?:[פדמבלכהו])?[\u05D0-\u05EA]{1,2}'$", clean)
    ):
        return True
    return False


def _is_trailing_open_introducer(raw_tok: str) -> bool:
    """True if `raw_tok` sitting right before a split boundary introduces the next clause's quote."""
    clean = _clean_tok(raw_tok)
    if not clean:
        return False
    if matches_with_proclitics(clean, OPEN_INTRODUCER_STEMS):
        return True
    hit = strip_proclitic_prefix(clean, _CONTEXT_INTRO_STEMS)
    return hit is not None and len(hit[1]) >= 3


def source_stem_set(source_text_he: str) -> set[str]:
    """Build folded skeleton + proclitic-stripped stem set for `token_matches_source()`."""
    norm_txt = norm_search_text(expand_search_abbreviations(source_text_he or "", include_aramaic=True))
    src_tokens = [fold_final_letters(skeleton_vav_yod(w)) for w in norm_txt.split() if w]
    stems = set(src_tokens)
    for sw in src_tokens:
        stripped = strip_proclitics(sw, max_strip=1, min_stem_len=3)
        if stripped != sw:
            stems.add(stripped)
    return stems


_source_stem_set = source_stem_set


def token_matches_source(raw_tok: str, src_stems: set[str]) -> bool:
    """Return True if `raw_tok` aligns with any skeleton/proclitic stem in `src_stems`."""
    clean = _clean_tok(raw_tok)
    if not clean:
        return False
    c_exp = expand_divine_name(expand_piotrkow_contractions(clean))
    c_no_q = c_exp.rstrip("'") if c_exp == clean else c_exp
    nc = norm_search_text(expand_search_abbreviations(c_no_q, include_aramaic=True))
    if not nc:
        return False
    for part in nc.split():
        sk = fold_final_letters(skeleton_vav_yod(part))
        if sk in src_stems:
            return True
        stripped = strip_proclitics(part, max_strip=1, min_stem_len=3)
        if stripped != part and fold_final_letters(skeleton_vav_yod(stripped)) in src_stems:
            return True
        if clean.endswith("'") and len(sk) >= 2 and any(st.startswith(sk) for st in src_stems):
            return True
    return False


_token_matches_source = token_matches_source


def _aligned_bounds(sub_txt: str, source_text_he: str) -> tuple[int, int] | None:
    try:
        import citation_highlighter as ch  # type: ignore[import-not-found]
    except ImportError:
        return None
    return ch.aligned_anchor_bounds(sub_txt, source_text_he)


def compute_quote_core(
    raw_full: str,
    cs: int,
    ce: int,
    canonical_excerpt_he: str = "",
    *,
    tokens: list[dict[str, Any]] | None = None,
    is_commentary: bool = False,
) -> tuple[int, int] | None:
    """Compute whole-token `[q_cs, q_ce]` quote boundaries inside `[cs, ce]`.

    Never slices mid-word (always snaps to whitespace-token boundaries), trims
    leading introducers/locators and trailing meta tokens or unaligned conjunctions
    (`, אך`, `, אבל`, `, וע"כ`), and honors D1 (opening `”` before proclitic `ש-`).
    """
    toks = tokens if tokens is not None else _tokenize_raw(raw_full)
    tok_idxs = [int(t["w"]) for t in toks if int(t["ce"]) > cs and int(t["cs"]) < ce]
    if not tok_idxs:
        return None
    w0, w1 = tok_idxs[0], tok_idxs[-1]

    src_stems = _source_stem_set(canonical_excerpt_he) if canonical_excerpt_he.strip() else set()

    while w0 < w1 and (
        _is_intro_or_wrapper(toks[w0]["raw"])
        or (
            _clean_tok(toks[w0]["raw"]) in ("וזהו", "זהו")
            and w0 + 1 <= w1
            and _is_intro_or_wrapper(toks[w0 + 1]["raw"])
        )
    ):
        # Never strip an ambiguous wrapper token (`רב`, `רבי`, `על`, `בן`, `אמר`, `אמרו`, etc.)
        # when it actually matches the canonical source text (e.g. `רב כחו של יוסף בני`).
        clean_head = _clean_tok(toks[w0]["raw"])
        if src_stems and (clean_head in _EXTRA_WRAPPER_TOKENS or matches_with_proclitics(clean_head, ("אמר", "אמרו"))):
            if _token_matches_source(toks[w0]["raw"], src_stems):
                break
        w0 += 1

    while w1 > w0 and _clean_tok(toks[w1]["raw"]) in TRAILING_META_TOKENS:
        w1 -= 1

    if w1 - w0 < 1:
        return None

    w0, w1 = trim_anchor_token_bounds(
        raw_full,
        toks,
        w0,
        w1,
        src_stems,
        canonical_excerpt_he,
        is_commentary=is_commentary,
    )
    if w1 - w0 < 1:
        return None

    if canonical_excerpt_he.strip():
        win_ctx = raw_full[max(0, cs - 12) : min(len(raw_full), ce + 14)] if raw_full else ""
        has_explicit_marker = any(mk in win_ctx for mk in ('עכ"ל', 'עכ"ד', 'וז"ל', 'ז"ל'))

        cur_cs_sub = int(toks[w0]["cs"])
        cur_ce_sub = int(toks[w1]["ce"])
        sub_txt = (
            raw_full[cur_cs_sub:cur_ce_sub] if raw_full else " ".join(str(toks[k]["raw"]) for k in range(w0, w1 + 1))
        )
        al_bounds = _aligned_bounds(sub_txt, canonical_excerpt_he)
        if al_bounds is not None:
            al_cs, al_ce = cur_cs_sub + al_bounds[0], cur_cs_sub + al_bounds[1]
            while (
                w0 < w1
                and int(toks[w0]["ce"]) <= al_cs
                and not _token_matches_source(toks[w0]["raw"], src_stems)
                and _is_intro_or_wrapper(toks[w0]["raw"])
            ):
                w0 += 1
            while w1 > w0 and int(toks[w1]["cs"]) >= al_ce and not _token_matches_source(toks[w1]["raw"], src_stems):
                rt = _clean_tok(toks[w1]["raw"])
                prev_raw = str(toks[w1 - 1]["raw"])
                if (
                    rt in TRAILING_META_TOKENS
                    or _is_intro_or_wrapper(toks[w1]["raw"])
                    or matches_with_proclitics(rt, CLAUSE_BREAK_STEMS)
                    or prev_raw.endswith((",", ";", ":"))
                ):
                    w1 -= 1
                else:
                    break

        while (
            w0 < w1 and not _token_matches_source(toks[w0]["raw"], src_stems) and _is_intro_or_wrapper(toks[w0]["raw"])
        ):
            w0 += 1

        while w1 > w0 and not _token_matches_source(toks[w1]["raw"], src_stems):
            rt = _clean_tok(toks[w1]["raw"])
            prev_raw = str(toks[w1 - 1]["raw"])
            if (
                rt in TRAILING_META_TOKENS
                or matches_with_proclitics(rt, CLAUSE_BREAK_STEMS)
                or prev_raw.endswith((",", ";", ":"))
            ):
                w1 -= 1
            else:
                break

        while w0 < w1 and _is_trailing_open_introducer(toks[w0]["raw"]):
            w0 += 1

        if w1 - w0 < 1:
            return None

        span_toks = [str(toks[k]["raw"]) for k in range(w0, w1 + 1)]
        content_toks = [
            t for t in span_toks if len(norm_search_text(_clean_tok(t))) >= 3 and _clean_tok(t) not in STOPWORDS_HE
        ]
        if len(content_toks) >= 3 and not has_explicit_marker:
            hits = sum(1 for t in content_toks if _token_matches_source(t, src_stems))
            if hits / len(content_toks) < 0.50:
                return None

    q_cs = int(toks[w0]["cs"])
    q_ce = int(toks[w1]["ce"])
    while q_ce > q_cs and q_ce <= len(raw_full) and raw_full[q_ce - 1] in ",.;:?!":
        q_ce -= 1
    if q_ce <= q_cs:
        return None
    return q_cs, q_ce


def _protected_spans(
    seg: dict[str, Any] | None,
    seg_cits: list[dict[str, Any]],
    seg_self_refs: list[dict[str, Any]] | None = None,
) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for cit in seg_cits:
        for anc in [cit.get("source_anchor") or {}] + list(cit.get("extra_anchors") or []):
            if "char_start" in anc and "char_end" in anc:
                cs, ce = int(anc["char_start"]), int(anc["char_end"])
                if ce > cs:
                    spans.append((cs, ce))
    for sr in seg_self_refs or []:
        anc = sr.get("source_anchor") or {}
        if "char_start" in anc and "char_end" in anc:
            cs, ce = int(anc["char_start"]), int(anc["char_end"])
            if ce > cs:
                spans.append((cs, ce))
    if seg is not None:
        for coll_key in ("rashei_tevos", "glosses_he", "typos"):
            for ent in seg.get(coll_key) or []:
                if "char_start" in ent and "char_end" in ent:
                    cs, ce = int(ent["char_start"]), int(ent["char_end"])
                    if ce > cs:
                        spans.append((cs, ce))
    return spans


def _stem_set(text: str) -> set[str]:
    cons = norm_search_text(expand_search_abbreviations(text or "", include_aramaic=True))
    out: set[str] = set()
    for w in cons.split():
        if len(w) >= 2 and w not in STOPWORDS_HE:
            out.add(fold_final_letters(skeleton_vav_yod(w)))
    return out


def solve_sub_segment_boundaries(
    raw: str,
    subs: list[dict[str, Any]],
    seg_cits: list[dict[str, Any]],
    seg_self_refs: list[dict[str, Any]] | None = None,
    *,
    seg: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Bidirectionally solve `sub_segments` split positions using hard vetoes and `step_he` affinity."""
    if len(subs) < 2 or not raw:
        return subs

    toks = _tokenize_raw(raw)
    if len(toks) < 2:
        return subs
    protected = _protected_spans(seg, seg_cits, seg_self_refs)

    def _is_valid_split(a_end: int, b_start: int, cur_start: int, nxt_end: int, w_left: int) -> bool:
        if a_end <= cur_start or b_start >= nxt_end or a_end > b_start:
            return False
        if raw[a_end:b_start].strip() != "":
            return False
        if any(cs < b_start and ce > a_end for cs, ce in protected):
            return False
        if _is_trailing_open_introducer(toks[w_left]["raw"]):
            return False
        return True

    for i in range(len(subs) - 1):
        cur_sub = subs[i]
        nxt_sub = subs[i + 1]
        cur_start = int(cur_sub["raw_start"])
        cur_end = int(cur_sub["raw_end"])
        nxt_start = int(nxt_sub["raw_start"])
        nxt_end = int(nxt_sub["raw_end"])

        # Normalize trailing spaces on raw_end first
        norm_end = cur_end
        while norm_end > cur_start and raw[norm_end - 1].isspace():
            norm_end -= 1
        norm_next = nxt_start
        while norm_next < nxt_end and raw[norm_next].isspace():
            norm_next += 1
        if norm_end != cur_end or norm_next != nxt_start:
            cur_sub["raw_end"] = norm_end
            nxt_sub["raw_start"] = norm_next
            cur_end, nxt_start = norm_end, norm_next

        # Check whether the current boundary violates a protected span, introducer, or word boundary
        crosses_protected = any(cs < nxt_start and ce > cur_end for cs, ce in protected)
        prev_tok_idx = max(
            (int(t["w"]) for t in toks if int(t["ce"]) <= cur_end),
            default=-1,
        )
        breaks_after_intro = prev_tok_idx >= 0 and _is_trailing_open_introducer(toks[prev_tok_idx]["raw"])
        mid_word_split = (
            cur_end > 0
            and nxt_start < len(raw)
            and cur_end == nxt_start
            and not raw[cur_end - 1].isspace()
            and not raw[nxt_start].isspace()
        )
        if not crosses_protected and not breaks_after_intro and not mid_word_split:
            continue

        cur_step_stems = _stem_set(str(cur_sub.get("step_he") or ""))
        nxt_step_stems = _stem_set(str(nxt_sub.get("step_he") or ""))

        best_score: float | None = None
        best_pair: tuple[int, int] | None = None
        for w_idx in range(len(toks) - 1):
            cand_end = int(toks[w_idx]["ce"])
            cand_next = int(toks[w_idx + 1]["cs"])
            if not _is_valid_split(cand_end, cand_next, cur_start, nxt_end, w_idx):
                continue
            disp = abs(cand_end - cur_end)
            score = -disp * 0.05
            if raw[cand_end - 1] in ",;:.?!":
                score += 4.0
            nxt_clean = _clean_tok(toks[w_idx + 1]["raw"])
            if matches_with_proclitics(nxt_clean, _RHETORIC_SPLIT_STEMS):
                score += 3.5
            if nxt_step_stems:
                post_txt = " ".join(str(toks[k]["raw"]) for k in range(w_idx + 1, min(len(toks), w_idx + 10)))
                post_stems = _stem_set(post_txt)
                if post_stems:
                    score += 2.5 * (len(post_stems & nxt_step_stems) / max(1, len(nxt_step_stems)))
            if cur_step_stems:
                pre_txt = " ".join(str(toks[k]["raw"]) for k in range(max(0, w_idx - 8), w_idx + 1))
                pre_stems = _stem_set(pre_txt)
                if pre_stems:
                    score += 1.5 * (len(pre_stems & cur_step_stems) / max(1, len(cur_step_stems)))

            if best_score is None or score > best_score:
                best_score = score
                best_pair = (cand_end, cand_next)

        if best_pair is not None:
            cur_sub["raw_end"] = best_pair[0]
            nxt_sub["raw_start"] = best_pair[1]

    return subs


def rt_overlaps(cs: int, ce: int, rt_spans: list[tuple[int, int]]) -> bool:
    """Return True if character span `[cs, ce]` overlaps any Rashei Tevos span."""
    return any(not (ce <= rs or cs >= re_p) for rs, re_p in rt_spans)


_rt_overlaps = rt_overlaps


_QUOTE_DISQUALIFYING_FLAGS: frozenset[str] = frozenset(
    {
        "EXPLICIT_WORK_MISMATCH",
        "UNATTRIBUTED_LATE_CONCURRENCY",
        "LEXICAL_COLLAPSE",
        "POST_1926_ANACHRONISM",
        "TRUNCATED_QUOTE_EDGE",
        "DANGLING_PREFIX_TAIL",
        "PARTIAL_OVERLAP_SPAN",
        "AMBIGUOUS_TITLE_MISMATCH",
    }
)


_INDIRECT_SUBORDINATOR_HEADS: frozenset[str] = frozenset({"עד", "כאשר", "אחר", "לאחר", "קודם", "טרם", "מפני", "משום"})


def is_syntactic_indirect_paraphrase(exact_text: str, canonical_excerpt_he: str) -> bool:
    """True when `exact_text` transforms a canonical vav-consecutive (`וימת`) into a subordinate prose clause (`עד שמת`)."""
    if not exact_text or not canonical_excerpt_he:
        return False
    anc_toks = [_clean_tok(w) for w in exact_text.split() if _clean_tok(w)]
    if len(anc_toks) < 2:
        return False
    src_stems = _source_stem_set(canonical_excerpt_he)
    first_tok = anc_toks[0]
    if not _token_matches_source(first_tok, src_stems):
        if first_tok in _INDIRECT_SUBORDINATOR_HEADS:
            return True
        if first_tok.startswith("ש") and len(first_tok) >= 3:
            # Check if `ש<verb>` transforms a biblical vav-consecutive `וי<verb>` in canonical_excerpt_he
            sub_stem = fold_final_letters(skeleton_vav_yod(first_tok[1:]))
            if sub_stem and any(st.startswith("וי") and st[2:] == sub_stem for st in src_stems):
                return True
    if len(anc_toks) >= 2 and anc_toks[1].startswith("ש") and len(anc_toks[1]) >= 3:
        if not _token_matches_source(anc_toks[1], src_stems):
            sub_stem2 = fold_final_letters(skeleton_vav_yod(anc_toks[1][1:]))
            if sub_stem2 and any(st.startswith("וי") and st[2:] == sub_stem2 for st in src_stems):
                return True
    return False


def _is_eligible_for_curly_quotes(cit: dict[str, Any], seg_raw: str) -> bool:
    """Enforce strict quote-mark eligibility: zero quotes on concepts, flags, or unattributed Tier >= 5 hits."""
    if cit.get("citation_mode") != "direct_quote":
        return False
    ver = cit.get("verification") or {}
    if ver.get("status") == "unconfirmed_marked_circle":
        return False
    sa = cit.get("source_anchor") or {}
    if (int(sa.get("char_end", 0)) - int(sa.get("char_start", 0))) < 12:
        return False
    scores = ver.get("accuracy_scores") or {}
    if scores.get("triage_tier") == "low":
        return False
    flags = {str(f) for f in (scores.get("action_flags") or [])}
    if flags & _QUOTE_DISQUALIFYING_FLAGS:
        return False
    sref = str(cit.get("sefaria_ref") or "").strip()
    if sref:
        tier, _ = classify_witness_chronology(sref, str(cit.get("category") or ""))
        if tier >= TIER_LATE_ACHARONIM and not has_local_explicit_cue(cit, seg_raw):
            return False
    can_he = str(cit.get("canonical_excerpt_he") or "")
    if not has_local_explicit_cue(cit, seg_raw) and can_he:
        exact_txt = str(sa.get("exact_text") or "")
        if str(cit.get("category") or "") != "tanach":
            if ordered_token_coverage(exact_txt, can_he) < 0.85:
                return False
        else:
            # Unattributed Tanach prose allusions starting with a non-source subordinator
            # or transforming a vav-consecutive into a subordinate clause (`עד שמת` vs `וימת`)
            # must not get curly quotes.
            if is_syntactic_indirect_paraphrase(exact_txt, can_he):
                return False
            anc_words = [w for w in exact_txt.split() if _clean_tok(w)]
            if anc_words:
                src_stems = _source_stem_set(can_he)
                if (
                    not _token_matches_source(anc_words[0], src_stems)
                    and ordered_token_coverage(exact_txt, can_he) < 0.85
                ):
                    return False
    return True


_LONG_SEG_SPLIT_THRESHOLD_CHARS = 1600
_LONG_SEG_MIN_PART_CHARS = 380


@lru_cache(maxsize=16)
def _compile_long_seg_transition_re(cues: tuple[str, ...]) -> re.Pattern[str]:
    branches: list[str] = []
    for cue in sorted(cues, key=lambda c: (-len(c), c)):
        esc = re.escape(cue).replace(r"\ ", r"\s+").replace(r"\"", r'["״]').replace(r"\'", r"['׳]")
        if cue == "והנה":
            branches.append(rf"{esc}\s+(?!זה\b)")
        else:
            branches.append(rf"{esc}(?=\s)")
    if not branches:
        return re.compile(r"(?!x)x")
    alt = "|".join(branches)
    return re.compile(rf"(?:,\s+|:\s+|\.\s+|\]\s+)(?=\[?(?:{alt}))|\s+(?=\[(?:{alt}))")


def _get_long_seg_transition_re(*, learning_path: Path | None = None) -> re.Pattern[str]:
    cues = load_effective_pattern_tuple_from_disk("long_segment_split_transitions_he", learning_path=learning_path)
    return _compile_long_seg_transition_re(cues)


def _summarize_sub_segment_step_he(sub_raw: str, part_idx: int) -> str:
    """Derive a concise unpointed Hebrew `step_he` summary (`8..90` chars) without mirroring the full slice."""
    cleaned = strip_diacritics(sub_raw or "").strip().lstrip("[(").strip()
    cleaned = expand_search_abbreviations(
        expand_divine_name(expand_piotrkow_contractions(cleaned)),
        include_aramaic=False,
    )
    cleaned = re.sub(r"[^\u05D0-\u05EA\s]", " ", cleaned)
    words = [w for w in cleaned.split() if len(w) >= 2]
    while words and words[0] in (
        "ונראה",
        "ולפי",
        "דרכנו",
        "האמור",
        "ומעתה",
        "יובן",
        "ובזה",
        "דהנה",
        "והנה",
        "יש",
        "לומר",
        "לפרש",
    ):
        words.pop(0)
    core = " ".join(words[:9]).strip()
    if len(core) < 6:
        core = f"שלב במהלך הדרוש חלק {part_idx}"
    summary = f"שלב בביאור {core}" if core == strip_diacritics(sub_raw or "").strip() else core
    return summary[:110].strip()


def propose_long_segment_sub_segments(
    raw: str,
    seg_cits: Sequence[Mapping[str, Any]],
    seg_self_refs: Sequence[Mapping[str, Any]],
    *,
    threshold_chars: int = _LONG_SEG_SPLIT_THRESHOLD_CHARS,
) -> list[EditorialSubSegmentDict]:
    """Deterministically split unsplit `> 1,600`-char segments into 2-3 balanced sub-segments at depth-0 discourse transitions."""
    if not raw or len(raw) <= threshold_chars:
        return []

    protected: list[tuple[int, int]] = []
    for cit in seg_cits:
        for anc in [cit.get("source_anchor"), *(cit.get("extra_anchors") or [])]:
            if isinstance(anc, Mapping):
                cs_a, ce_a = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
                if ce_a > cs_a:
                    protected.append((max(0, cs_a - 10), min(len(raw), ce_a + 2)))
    for sr in seg_self_refs:
        anc_s = sr.get("source_anchor")
        if isinstance(anc_s, Mapping):
            cs_s, ce_s = int(anc_s.get("char_start") or 0), int(anc_s.get("char_end") or 0)
            if ce_s > cs_s:
                protected.append((max(0, cs_s - 6), min(len(raw), ce_s + 2)))

    depth_at = [0] * (len(raw) + 1)
    cur_d = 0
    for idx_ch, ch in enumerate(raw):
        depth_at[idx_ch] = cur_d
        if ch in "([":
            cur_d += 1
        elif ch in ")]" and cur_d > 0:
            cur_d -= 1
    depth_at[len(raw)] = cur_d

    cand_splits: list[int] = []
    for m_tr in _get_long_seg_transition_re().finditer(raw):
        sp = m_tr.end()
        if sp < _LONG_SEG_MIN_PART_CHARS or (len(raw) - sp) < _LONG_SEG_MIN_PART_CHARS:
            continue
        if depth_at[sp] != 0:
            continue
        if any(p_lo < sp < p_hi for p_lo, p_hi in protected):
            continue
        pre_toks = raw[max(0, sp - 28) : sp].split()
        if pre_toks and _is_trailing_open_introducer(pre_toks[-1]):
            continue
        cand_splits.append(sp)

    if not cand_splits:
        return []

    target_parts = 3 if len(raw) >= 2200 and len(cand_splits) >= 2 else 2
    chosen: list[int] = []
    if target_parts == 3:
        t1, t2 = len(raw) / 3.0, (2.0 * len(raw)) / 3.0
        best_pair: tuple[float, int, int] | None = None
        for i_a, s1 in enumerate(cand_splits):
            for s2 in cand_splits[i_a + 1 :]:
                if (s2 - s1) < _LONG_SEG_MIN_PART_CHARS:
                    continue
                cost = abs(s1 - t1) + abs(s2 - t2)
                if best_pair is None or cost < best_pair[0]:
                    best_pair = (cost, s1, s2)
        if best_pair is not None:
            chosen = [best_pair[1], best_pair[2]]
    if not chosen:
        mid_pt = len(raw) / 2.0
        chosen = [min(cand_splits, key=lambda x: abs(x - mid_pt))]

    bounds = [0, *chosen, len(raw)]
    out_subs: list[EditorialSubSegmentDict] = []
    for idx_b in range(len(bounds) - 1):
        rs_b = bounds[idx_b]
        re_b = bounds[idx_b + 1]
        while rs_b < re_b and raw[rs_b].isspace():
            rs_b += 1
        while re_b > rs_b and raw[re_b - 1].isspace():
            re_b -= 1
        if re_b <= rs_b:
            return []
        out_subs.append(
            {
                "sub_index": idx_b + 1,
                "raw_start": rs_b,
                "raw_end": re_b,
                "step_he": _summarize_sub_segment_step_he(raw[rs_b:re_b], idx_b + 1),
            }
        )
    return out_subs if len(out_subs) >= 2 else []


def sync_segment_editorial(
    seg: dict[str, Any],
    seg_cits: list[dict[str, Any]],
    seg_self_refs: list[dict[str, Any]] | None = None,
    *,
    create_if_missing: bool = True,
) -> bool:
    """Synchronize `sub_segments` boundaries, terminal marks, and `punct_edits` quotes with active citations."""
    raw = str(seg.get("source_raw") or "")
    if not raw.strip():
        return False
    ed = seg.get("editorial")
    if ed is None and not create_if_missing:
        return False
    toks = _tokenize_raw(raw)
    if len(toks) < 3:
        return False

    orig_ed = {
        "sub_segments": [dict(sb) for sb in (ed or {}).get("sub_segments", [])],
        "punct_edits": [dict(pe) for pe in (ed or {}).get("punct_edits", [])],
    }

    subs: list[Any] = [dict(sb) for sb in (ed or {}).get("sub_segments", [])]
    needs_long_split = not subs or (
        len(raw) >= 2400 and len(subs) == 2 and max(int(s["raw_end"]) - int(s["raw_start"]) for s in subs) >= 1300
    )
    if (
        needs_long_split
        and create_if_missing
        and len(raw) > _LONG_SEG_SPLIT_THRESHOLD_CHARS
        and seg.get("discourse_role") != "year_header"
    ):
        proposed: list[Any] = [dict(s) for s in propose_long_segment_sub_segments(raw, seg_cits, seg_self_refs or ())]
        if len(proposed) > len(subs):
            subs = proposed
    if subs:
        solve_sub_segment_boundaries(raw, subs, seg_cits, seg_self_refs, seg=seg)
        # Strip trailing whitespace on final sub_segment as well
        last_end = int(subs[-1]["raw_end"])
        while last_end > int(subs[-1]["raw_start"]) and raw[last_end - 1].isspace():
            last_end -= 1
        subs[-1]["raw_end"] = last_end

    rt_spans = [(int(r["char_start"]), int(r["char_end"])) for r in seg.get("rashei_tevos", [])]
    old_edits = list((ed or {}).get("punct_edits") or [])
    kept_non_quotes: list[dict[str, Any]] = []
    extra_nested: list[list[int]] = []
    nested_starts: list[int] = []

    for pe in old_edits:
        txt = str(pe.get("text") or "")
        rp = int(pe["raw_pos"])
        rl = int(pe.get("replace_len", 0))
        if txt == "’":
            nested_starts.append(rp)
        elif txt == "‘" and nested_starts:
            ns = nested_starts.pop()
            w_hits = [int(t["w"]) for t in toks if int(t["ce"]) > ns and int(t["cs"]) < rp]
            if len(w_hits) >= 2:
                extra_nested.append([w_hits[0], w_hits[-1]])
        elif txt in ("”", "“"):
            continue
        else:
            kept_non_quotes.append({"raw_pos": rp, "replace_len": rl, "text": txt})

    # Ensure every sub_segment ends with terminal punctuation (. / ? / :) rather than a dangling comma
    if subs:
        replace_positions = {
            (int(pe["raw_pos"]), int(pe.get("replace_len", 0)))
            for pe in kept_non_quotes
            if int(pe.get("replace_len", 0)) > 0
        }
        for sb in subs:
            re_end = int(sb["raw_end"])
            if re_end <= 0 or re_end > len(raw):
                continue
            last_ch = raw[re_end - 1]
            if last_ch in (".", "?", ":", "!"):
                continue
            if last_ch == ",":
                if (re_end - 1, 1) not in replace_positions and not _rt_overlaps(re_end - 1, re_end, rt_spans):
                    kept_non_quotes.append({"raw_pos": re_end - 1, "replace_len": 1, "text": "."})
                    replace_positions.add((re_end - 1, 1))
            elif not any(int(pe["raw_pos"]) == re_end and int(pe.get("replace_len", 0)) == 0 for pe in kept_non_quotes):
                if not _rt_overlaps(re_end, re_end, rt_spans):
                    kept_non_quotes.append({"raw_pos": re_end, "replace_len": 0, "text": "."})

    used_replace_ranges = [
        (int(pe["raw_pos"]), int(pe["raw_pos"]) + int(pe["replace_len"]))
        for pe in kept_non_quotes
        if int(pe.get("replace_len", 0)) > 0
    ]

    dir_quotes = [c for c in seg_cits if _is_eligible_for_curly_quotes(c, raw)]
    raw_q_ranges: list[tuple[int, int]] = []
    for c in dir_quotes:
        src_txt = str(c.get("canonical_excerpt_he") or "")
        is_comm = " on " in str(c.get("sefaria_ref") or "") or any(
            x in str(c.get("display_ref_he") or "") for x in ('רש"י', "רשי", 'רמב"ן', "תוספות")
        )
        for anc in [c["source_anchor"]] + list(c.get("extra_anchors") or []):
            anc_txt = str(anc.get("excerpt_he") or src_txt)
            q_bounds = compute_quote_core(
                raw,
                int(anc["char_start"]),
                int(anc["char_end"]),
                anc_txt,
                tokens=toks,
                is_commentary=is_comm,
            )
            if not q_bounds:
                continue
            q_cs, q_ce = q_bounds
            if _rt_overlaps(q_cs, q_cs, rt_spans) or _rt_overlaps(q_ce, q_ce, rt_spans):
                continue
            if subs and not any(int(sb["raw_start"]) <= q_cs and q_ce <= int(sb["raw_end"]) for sb in subs):
                continue
            if q_ce - q_cs >= 8:
                raw_q_ranges.append((q_cs, q_ce))

    quote_spans: list[tuple[int, int, str]] = []
    for q_cs, q_ce in sorted(set(raw_q_ranges), key=lambda x: (x[0], -(x[1] - x[0]))):
        is_nested = any(ocs <= q_cs and q_ce <= oce and (ocs, oce) != (q_cs, q_ce) for ocs, oce, _ in quote_spans)
        if any(not (q_ce <= ocs or q_cs >= oce) and not (ocs <= q_cs and q_ce <= oce) for ocs, oce, _ in quote_spans):
            continue
        if any(ocs == q_cs or oce == q_ce for ocs, oce, _ in quote_spans):
            continue
        if (q_cs < len(raw) and raw[q_cs] in '"”“') or (q_ce > 0 and raw[q_ce - 1] in '"”“'):
            continue
        quote_spans.append((q_cs, q_ce, "nested" if is_nested else "outer"))

    for qw in extra_nested:
        w0, w1 = qw[0], qw[1]
        if not (0 <= w0 <= w1 < len(toks)):
            continue
        q_cs, q_ce = int(toks[w0]["cs"]), int(toks[w1]["ce"])
        while q_ce > q_cs and raw[q_ce - 1] in ",.;:?!":
            q_ce -= 1
        if q_ce <= q_cs:
            continue
        if (q_cs < len(raw) and raw[q_cs] in '"”“') or (q_ce > 0 and raw[q_ce - 1] in '"”“'):
            continue
        if any(not (q_ce <= ocs or q_cs >= oce) for ocs, oce, _ in quote_spans):
            continue
        if subs and not any(int(sb["raw_start"]) <= q_cs and q_ce <= int(sb["raw_end"]) for sb in subs):
            continue
        quote_spans.append((q_cs, q_ce, "nested"))

    all_edits = list(kept_non_quotes)
    for raw_q_cs, raw_q_ce, qkind in quote_spans:
        q_cs, q_ce = raw_q_cs, raw_q_ce
        # Snap any accidental mid-word position outward to whole-word Hebrew boundaries.
        while 0 < q_cs < len(raw) and _HE_LETTER_RE.match(raw[q_cs - 1]) and _HE_LETTER_RE.match(raw[q_cs]):
            q_cs -= 1
        while 0 < q_ce < len(raw) and _HE_LETTER_RE.match(raw[q_ce - 1]) and _HE_LETTER_RE.match(raw[q_ce]):
            q_ce += 1
        op_ch, cl_ch = ("”", "“") if qkind == "outer" else ("’", "‘")
        if any(a <= q_cs < b for a, b in used_replace_ranges) or any(a < q_ce < b for a, b in used_replace_ranges):
            continue
        all_edits.append({"raw_pos": q_cs, "replace_len": 0, "text": op_ch})
        all_edits.append({"raw_pos": q_ce, "replace_len": 0, "text": cl_ch})

    def _ed_sort_key(e: dict[str, Any]) -> tuple[int, int, str]:
        rp = int(e["raw_pos"])
        rl = int(e["replace_len"])
        txt = str(e["text"])
        if rl == 0 and txt in ("“", "‘"):
            prio = 0
        elif rl > 0:
            prio = 1
        else:
            prio = 2
        return (rp, prio, txt)

    # Snap any surviving mid-word quote from kept_non_quotes/extra_nested to whole-word boundary BEFORE sorting
    snapped_all_edits: list[dict[str, Any]] = []
    for pe in all_edits:
        rp = int(pe["raw_pos"])
        rl = int(pe["replace_len"])
        txt = str(pe["text"])
        if rl == 0 and txt in ("”", "“", "’", "‘") and 0 < rp < len(raw):
            if _HE_LETTER_RE.match(raw[rp - 1]) and _HE_LETTER_RE.match(raw[rp]):
                if txt in ("”", "’"):
                    while rp > 0 and _HE_LETTER_RE.match(raw[rp - 1]):
                        rp -= 1
                else:
                    while rp < len(raw) and _HE_LETTER_RE.match(raw[rp]):
                        rp += 1
                pe_snapped = {**pe, "raw_pos": rp}
                snapped_all_edits.append(pe_snapped)
                continue
        snapped_all_edits.append(pe)
    all_edits = snapped_all_edits
    all_edits.sort(key=_ed_sort_key)

    clean_edits: list[dict[str, Any]] = []
    prev_end = -1
    for pe in all_edits:
        rp = int(pe["raw_pos"])
        rl = int(pe["replace_len"])
        txt = str(pe["text"])
        if DIACRITICS_RE.search(txt) or re.search(r"[\u05D0-\u05EA\"']", txt):
            continue
        if rl > 0 and _rt_overlaps(rp, rp + rl, rt_spans):
            continue
        if rp < prev_end:
            continue
        if subs and not any(int(sb["raw_start"]) <= rp and rp + rl <= int(sb["raw_end"]) for sb in subs):
            continue
        clean_edits.append({"raw_pos": rp, "replace_len": rl, "text": txt})
        prev_end = rp + rl

    new_ed: dict[str, Any] = {}
    if subs:
        new_ed["sub_segments"] = subs
    if clean_edits:
        new_ed["punct_edits"] = clean_edits

    changed = (subs != orig_ed["sub_segments"]) or (clean_edits != orig_ed["punct_edits"])
    if not changed:
        return False

    if new_ed:
        seg["editorial"] = new_ed
    else:
        seg.pop("editorial", None)
    return True


def sync_shard_editorial(
    doc: dict[str, Any],
    *,
    create_if_missing: bool = True,
) -> bool:
    """Run `sync_segment_editorial` across every segment in a maamar shard."""
    cits_by_seg: dict[int, list[dict[str, Any]]] = {}
    for c in doc.get("citations") or []:
        cits_by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)
    srefs_by_seg: dict[int, list[dict[str, Any]]] = {}
    for sr in doc.get("self_refs") or []:
        srefs_by_seg.setdefault(int(sr.get("seg_index") or 0), []).append(sr)

    changed = False
    for seg in doc.get("segments") or []:
        si = int(seg.get("seg_index") or 0)
        if sync_segment_editorial(
            seg,
            cits_by_seg.get(si, []),
            srefs_by_seg.get(si, []),
            create_if_missing=create_if_missing,
        ):
            changed = True
    return changed


def verify_segment_editorial_parity(
    seg: dict[str, Any],
    seg_cits: list[dict[str, Any]],
    seg_self_refs: list[dict[str, Any]] | None = None,
) -> list[str]:
    """In-memory cross-layer editorial parity check (zero schema bloat)."""
    issues: list[str] = []
    raw = str(seg.get("source_raw") or "")
    ed = seg.get("editorial") or {}
    punct = list(ed.get("punct_edits") or [])
    subs = list(ed.get("sub_segments") or [])

    dir_anchors: list[tuple[int, int]] = []
    for c in seg_cits:
        if _is_eligible_for_curly_quotes(c, raw):
            dir_anchors.extend(
                (int(anc["char_start"]), int(anc["char_end"]))
                for anc in [c.get("source_anchor") or {}] + list(c.get("extra_anchors") or [])
                if "char_start" in anc and "char_end" in anc
            )

    # 1. Check quote pairing, mid-word slicing, and orphan/overshoot quote marks
    open_stack: list[int] = []
    for pe in punct:
        txt = str(pe.get("text") or "")
        rp = int(pe.get("raw_pos", 0))
        rl = int(pe.get("replace_len", 0))
        if txt in ("”", "“", "’", "‘") and rl == 0:
            if 0 < rp < len(raw) and _HE_LETTER_RE.match(raw[rp - 1]) and _HE_LETTER_RE.match(raw[rp]):
                issues.append(f"Mid-word quote {txt!r} inserted at raw_pos={rp}")
        if txt == "”":
            open_stack.append(rp)
        elif txt == "“":
            if not open_stack:
                issues.append(f"Unmatched closing quote '“' at raw_pos={rp}")
            else:
                q_s = open_stack.pop()
                q_e = rp
                if not any(acs <= q_s and q_e <= ace + 2 for acs, ace in dir_anchors):
                    # Allow up to +2 chars only for punctuation trimming, NOT whole conjunctions
                    issues.append(f"Orphaned or overshot quote pair [{q_s}:{q_e}] without matching direct_quote anchor")
    if open_stack:
        issues.append(f"Unclosed opening quote(s) at {open_stack}")

    # 2. Check sub-segment boundary invariants
    if subs:
        toks = _tokenize_raw(raw)
        protected = _protected_spans(seg, seg_cits, seg_self_refs)
        for idx in range(len(subs) - 1):
            cur_end = int(subs[idx]["raw_end"])
            nxt_start = int(subs[idx + 1]["raw_start"])
            if 0 < cur_end <= len(raw) and raw[cur_end - 1] == ",":
                has_term = any(
                    int(pe.get("raw_pos", -1)) == cur_end - 1
                    and int(pe.get("replace_len", 0)) == 1
                    and str(pe.get("text") or "") in (".", "?", ":", "!")
                    for pe in punct
                )
                if not has_term:
                    issues.append(f"Sub-segment {idx + 1} ends with dangling comma at {cur_end}")
            if any(cs < nxt_start and ce > cur_end for cs, ce in protected):
                issues.append(f"Sub-segment split [{cur_end}:{nxt_start}] crosses protected span")
            prev_tok = max((int(t["w"]) for t in toks if int(t["ce"]) <= cur_end), default=-1)
            if prev_tok >= 0 and _is_trailing_open_introducer(toks[prev_tok]["raw"]):
                issues.append(
                    f"Sub-segment split [{cur_end}:{nxt_start}] immediately follows introducer {toks[prev_tok]['raw']!r}"
                )
    return issues
