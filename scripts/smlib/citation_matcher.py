"""Unified Citation Overlap, Query Extraction, Anchor Alignment & Calibrated Dense Thresholds.

Pure Python stdlib. Consolidates quote expansion, IDF/content term extraction for FTS5,
phonetic/skeleton/proclitic/Aramaic word overlap, sliding-window strict overlap, zone-
constrained anchor span alignment, and embedding-profile-calibrated dense score thresholds.
"""

from __future__ import annotations

import functools
from pathlib import Path
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

_SCRIPTS_ROOT = str(Path(__file__).resolve().parents[1])
if _SCRIPTS_ROOT not in sys.path:
    sys.path.insert(0, _SCRIPTS_ROOT)

from . import hebrew_ref_data as _hrd

from .hebrew_text import strip_diacritics
from .hebrew_norm import (
    ARAMAIC_STOPWORDS_SKEL,
    STOPWORDS_HE,
    STOPWORDS_SKEL,
    aramaic_skeleton,
    aramaic_stem_norm,
    core_hebrew_stem,
    expand_divine_name,
    expand_piotrkow_contractions,
    expand_search_abbreviations,
    extract_conceptual_stems,
    is_valid_proclitic_prefix,
    fold_final_letters,
    matches_with_proclitics,
    norm_quotes,
    norm_search_text,
    skeleton_vav_yod,
    skeleton_word_clean,
    strip_proclitic_prefix,
    strip_proclitics,
)
from .adaptive_patterns import load_effective_pattern_set_from_disk

__all__ = [
    "CitationMatchConfig",
    "DEFAULT_CITATION_CONFIG",
    "expand_quote_for_matching",
    "extract_content_words",
    "extract_query_terms_for_fts",
    "extract_directional_claim_window",
    "asymmetric_word_overlap",
    "compute_strict_overlap",
    "find_anchor_span_in_segment",
    "parse_coarse_tanach_bounds",
    "is_coarse_tanach_ref",
    "calibrated_dense_min_score",
    "recover_leading_witness_particles",
    "recover_trailing_witness_tokens",
    "trim_trailing_dangling_anchor_tail",
    "refine_matched_span_edges",
    "compute_localized_ngram_jaccard",
    "close_citation_spans",
    "is_quote_only_parallel",
    "check_parallel_thesis_relevance",
]

_INTRO_STRIP_WORDS = frozenset(
    {
        "כמו",
        "שכתוב",
        'כמ"ש',
        'וכמ"ש',
        "שנאמר",
        "ושנאמר",
        "דכתיב",
        "כתיב",
        "וכתיב",
        "איתא",
        "דאיתא",
        "תניא",
        "דתניא",
        "תנו",
        "רבנן",
        'ת"ר',
        "אמר",
        "אמרו",
        "במדרש",
        "ובמדרש",
        'במד"ר',
        'בזוה"ק',
        'ובזוה"ק',
        "בזוהר",
        "בגמרא",
        "בגמ'",
        'בש"ס',
        'וברש"י',
        'ברש"י',
        'רש"י',
        'ברמב"ן',
        'וברמב"ן',
        "וראה",
        "ודע",
        "דאמרינן",
        "ואמרו",
        'וז"ל',
        'ע"ש',
        "שם",
        "לעיל",
        "להלן",
        "מבואר",
        "דמבואר",
    }
)
_TRAILING_STRIP_WORDS = frozenset(
    {
        "וגו'",
        "וגו׳",
        "וגו",
        "וגומר",
        "וכו'",
        "וכו׳",
        "וכו",
        "וכולי",
        'עכ"ל',
        'עכ"ד',
        'עכת"ד',
        'עכדה"ק',
        'עיי"ש',
        'עי"ש',
        'יע"ש',
        "ועוד",
        "שם",
    }
)
_AUTHOR_CUE_ACRONYMS_RE = re.compile(
    r"(?:^|(?<=\s))[ושבהלכמ]?(?:מהר[\"״]ל|מהרש[\"״]א|רמב[\"״]ן|רמב[\"״]ם|רשב[\"״]א|ריטב[\"״]א|"
    r"רש[\"״]י|הר[\"״]ן|הרמ[\"״]ע|הרמ[\"״]ז|זוה[\"״]ק|אריז[\"״]ל|האר[\"״]י|סמ[\"״]ג|ב[\"״]ח|ז[\"״]ל|עיי[\"״]ש)"
    r"(?=$|[\s.,;:?!()\[\]])"
)
_POST_CUE_MARKERS: tuple[str, ...] = (
    'כמ"ש',
    'וכמ"ש',
    "כמבואר",
    "כדאיתא",
    "כבמדרש",
    "כנודע",
    'עיי"ש',
    'עי"ש',
    "ביוסיפון",
    "יוסיפון",
    "לעד",
    'ז"ל',
)
_PRE_CUE_MARKERS: tuple[str, ...] = (
    "כתב",
    "פירש",
    'פרש"י',
    'וברש"י',
    'ברש"י',
    'ברמב"ן',
    'וברמב"ן',
    'ברשב"א',
    'וברשב"א',
    "במדרש",
    "ובמדרש",
    'בזוה"ק',
    'ובזוה"ק',
    "איתא",
    "דאיתא",
    "מבואר",
    "כמבואר",
    'מהר"ל',
    'במהר"ל',
    'בסמ"ג',
    'הב"ח',
)
_PHONETIC_TRANS = str.maketrans({"ע": "א", "ש": "ס", "ט": "ת", "כ": "ק"})
_PHONETIC_STOPWORDS_SKEL = frozenset(fold_final_letters(s).translate(_PHONETIC_TRANS) for s in STOPWORDS_SKEL)


@dataclass(frozen=True)
class CitationMatchConfig:
    """Configurable weights and thresholds for citation matching and dense score calibration."""

    skeleton_weight: float = 0.96
    aramaic_weight: float = 0.91
    phonetic_weight: float = 0.85
    strict_win_mult: int = 3
    strict_min_win_tokens: int = 35
    # Profile-calibrated minimum cosine scores (`ein-mishpat` vs `e5-small`)
    ein_mishpat_citation_min: float = 0.28
    ein_mishpat_selfref_min: float = 0.40
    ein_mishpat_parallel_min: float = 0.34
    e5_citation_min: float = 0.72
    e5_selfref_min: float = 0.74
    e5_parallel_min: float = 0.74


DEFAULT_CITATION_CONFIG = CitationMatchConfig()


def _phonetic_norm(text: str) -> str:
    """Fold emphatic/guttural/sibilant phonetic doublets + final letters for typo-tolerant Hebrew match."""
    return fold_final_letters(text).translate(_PHONETIC_TRANS)


def expand_quote_for_matching(exact_text: str | None) -> str:
    """Strip common citation introducers/trailers and expand Piotrkow contractions & Rabbinic acronyms."""
    s = expand_piotrkow_contractions(exact_text or "").strip()
    if not s:
        return ""
    toks = s.split()
    while len(toks) > 3:
        t0 = norm_quotes(toks[0].strip(".,;:?!()[]"))
        if t0 in _INTRO_STRIP_WORDS:
            toks.pop(0)
        else:
            break
    while len(toks) > 3:
        t_last = norm_quotes(toks[-1].strip(".,;:?!()[]"))
        if t_last in _TRAILING_STRIP_WORDS:
            toks.pop()
        else:
            break
    return expand_search_abbreviations(" ".join(toks), include_aramaic=True)


def extract_content_words(text: str | None, *, strip_author_cues: bool = False) -> list[str]:
    """Extract plene-skeleton content tokens after quote/acronym expansion and stopword filtering."""
    base = expand_quote_for_matching(text)
    if strip_author_cues:
        base = _AUTHOR_CUE_ACRONYMS_RE.sub(" ", base)
    cons = norm_search_text(base)
    out: list[str] = []
    for w in cons.split():
        if len(w) >= 2 and w not in STOPWORDS_HE:
            sk = skeleton_word_clean(w)
            if sk and sk not in STOPWORDS_SKEL:
                out.append(sk)
    return out


def extract_query_terms_for_fts(
    text: str | None,
    *,
    max_terms: int | None = None,
    idf_lookup: Mapping[str, float] | None = None,
) -> list[str]:
    """Extract deduplicated clean non-author content words for FTS5 (optionally IDF-ranked & capped)."""
    base = expand_quote_for_matching(text)
    base = _AUTHOR_CUE_ACRONYMS_RE.sub(" ", base)
    cons = norm_search_text(base)
    terms: list[str] = [w for w in cons.split() if len(w) >= 2 and w not in STOPWORDS_HE]
    unique = list(dict.fromkeys(terms))
    if idf_lookup is not None and unique:
        unique.sort(key=lambda t: (-idf_lookup.get(t, 4.0 + min(3.0, len(t) * 0.4)), -len(t), t))
    elif max_terms is not None and len(unique) > max_terms:
        unique.sort(key=lambda t: (-len(t), t))
    if max_terms is not None:
        return unique[:max_terms]
    return unique


def extract_directional_claim_window(
    exact_text: str,
    surrounding_context_he: str,
    step_summary_he: str = "",
) -> list[str]:
    """Build up to 3 complementary Hebrew search queries (direct, directional clause, step_he)."""
    views: list[str] = []
    anc_raw = (exact_text or "").strip()
    if len(extract_query_terms_for_fts(anc_raw)) >= 3:
        views.append(expand_quote_for_matching(_AUTHOR_CUE_ACRONYMS_RE.sub(" ", anc_raw)).strip() or anc_raw)

    ctx = (surrounding_context_he or "").strip()
    if ctx:
        ctx_clean = re.sub(r"\s+", " ", ctx)
        anc_norm = re.sub(r"\s+", " ", anc_raw)
        pos = ctx_clean.find(anc_norm) if anc_norm else -1
        if pos < 0 and anc_norm:
            anc_probe = anc_norm.strip(" .,:;")
            for part in (anc_probe[:24], anc_probe[-24:]):
                if len(part) >= 6:
                    pos = ctx_clean.find(part)
                    if pos >= 0:
                        anc_norm = part
                        break

        anc_words_n = len(anc_norm.split())
        anc_sq = norm_quotes(anc_raw)
        has_post = any(m in anc_sq for m in _POST_CUE_MARKERS)
        has_pre = any(m in anc_sq for m in _PRE_CUE_MARKERS)

        if pos >= 0:
            before_words = ctx_clean[:pos].strip().split()
            after_words = ctx_clean[pos + len(anc_norm) :].strip().split()

            def _trim_pre(words: list[str]) -> str:
                seg = " ".join(words[-22:])
                m_cut = list(re.finditer(r"[:.?!]\s+", seg))
                if m_cut:
                    tail = seg[m_cut[-1].end() :].strip()
                    if len(tail.split()) >= 6:
                        return tail
                return " ".join(words[-16:])

            def _trim_post(words: list[str]) -> str:
                seg = " ".join(words[:22])
                m_cut = re.search(r"[:.?!](?:\s|$)", seg)
                if m_cut and len(seg[: m_cut.start()].split()) >= 6:
                    return seg[: m_cut.start()].strip()
                return " ".join(words[:16])

            if (has_post or anc_words_n <= 5) and len(before_words) >= 4:
                pre_clause = _trim_pre(before_words)
                if len(extract_query_terms_for_fts(pre_clause)) >= 3:
                    views.append(expand_piotrkow_contractions(pre_clause))
            if (not has_post and (has_pre or len(before_words) < 4)) and len(after_words) >= 4:
                post_clause = _trim_post(after_words)
                if len(extract_query_terms_for_fts(post_clause)) >= 3:
                    views.append(expand_piotrkow_contractions(post_clause))
            if not views:
                center_w = before_words[-10:] + anc_norm.split() + after_words[:10]
                c_win = expand_piotrkow_contractions(_AUTHOR_CUE_ACRONYMS_RE.sub(" ", " ".join(center_w))).strip()
                if len(extract_query_terms_for_fts(c_win)) >= 3:
                    views.append(c_win)
        elif len(ctx_clean.split()) >= 5:
            views.append(expand_piotrkow_contractions(_AUTHOR_CUE_ACRONYMS_RE.sub(" ", ctx_clean)).strip())

    step_clean = expand_piotrkow_contractions((step_summary_he or "").strip())
    if step_clean and len(extract_query_terms_for_fts(step_clean)) >= 3:
        views.append(step_clean)

    deduped: list[str] = []
    seen: set[str] = set()
    for v in views:
        vn = re.sub(r"\s+", " ", v).strip()
        if vn and vn not in seen:
            seen.add(vn)
            deduped.append(vn)
    return deduped[:3]


def _word_overlap_core(
    q_str: str,
    t_str: str,
    stop_words: frozenset[str] | set[str],
    *,
    t_words: frozenset[str] | set[str] | None = None,
) -> float:
    q_words = [w for w in q_str.split() if w]
    t_word_set = t_words if t_words is not None else set(t_str.split())
    if not q_words or not t_word_set:
        return 0.0
    if len(q_words) < 3:
        if len(q_words) == 2 and " ".join(q_words) in t_str:
            return 0.92
        if len(q_words) == 2 and all(w in t_word_set for w in q_words):
            return 0.65
        return 0.0
    if " ".join(q_words) in t_str:
        return 0.99
    shingles = [" ".join(q_words[i : i + 3]) for i in range(max(1, len(q_words) - 2))]
    shingle_hits = sum(1 for sh in shingles if sh in t_str)
    sh_score = shingle_hits / len(shingles)
    content_q = [w for w in q_words if len(w) >= 2 and w not in stop_words]
    if not content_q:
        content_q = q_words
    w_score = sum(1 for w in content_q if w in t_word_set) / len(content_q)
    return max(sh_score, 0.85 * w_score if sh_score > 0.25 else 0.7 * w_score)


@functools.lru_cache(maxsize=1024)
def _target_cons_view(canonical_he: str) -> tuple[str, frozenset[str]]:
    t_cons = norm_search_text(canonical_he)
    return t_cons, frozenset(t_cons.split())


@functools.lru_cache(maxsize=1024)
def _target_skel_view(canonical_he: str) -> tuple[str, frozenset[str]]:
    t_cons, _ = _target_cons_view(canonical_he)
    t_skel = skeleton_vav_yod(t_cons)
    return t_skel, frozenset(t_skel.split())


@functools.lru_cache(maxsize=1024)
def _target_aram_view(canonical_he: str) -> tuple[str, frozenset[str]]:
    t_exp = expand_search_abbreviations(canonical_he, include_aramaic=True)
    t_aram = aramaic_skeleton(t_exp)
    return t_aram, frozenset(t_aram.split())


@functools.lru_cache(maxsize=1024)
def _target_phonetic_view(canonical_he: str) -> tuple[str, frozenset[str]]:
    t_skel, _ = _target_skel_view(canonical_he)
    ph_t = _phonetic_norm(t_skel)
    return ph_t, frozenset(ph_t.split())


def asymmetric_word_overlap(
    quote_he: str,
    canonical_he: str,
    *,
    use_aramaic: bool = True,
    use_phonetic: bool = True,
    config: CitationMatchConfig = DEFAULT_CITATION_CONFIG,
) -> float:
    """Compute high-coverage asymmetric word/shingle overlap across consonant, skeleton, Aramaic, and phonetic views."""
    if not quote_he or not canonical_he:
        return 0.0
    t_cons, t_cons_words = _target_cons_view(canonical_he)
    if not t_cons:
        return 0.0
    q_exp = expand_quote_for_matching(quote_he)
    q_cons = norm_search_text(q_exp)
    if not q_cons:
        return 0.0

    best = _word_overlap_core(q_cons, t_cons, STOPWORDS_HE, t_words=t_cons_words)
    q_skel: str | None = None
    if best < config.skeleton_weight:
        q_skel = skeleton_vav_yod(q_cons)
        t_skel, t_skel_words = _target_skel_view(canonical_he)
        best = max(
            best,
            config.skeleton_weight * _word_overlap_core(q_skel, t_skel, STOPWORDS_SKEL, t_words=t_skel_words),
        )

    if use_aramaic and best < config.aramaic_weight:
        t_aram, t_aram_words = _target_aram_view(canonical_he)
        aram_sc = _word_overlap_core(
            aramaic_skeleton(q_exp),
            t_aram,
            ARAMAIC_STOPWORDS_SKEL,
            t_words=t_aram_words,
        )
        best = max(best, config.aramaic_weight * aram_sc)

    if use_phonetic and best < config.phonetic_weight:
        if q_skel is None:
            q_skel = skeleton_vav_yod(q_cons)
        ph_q = _phonetic_norm(q_skel)
        ph_t, ph_t_words = _target_phonetic_view(canonical_he)
        ph_sc = _word_overlap_core(ph_q, ph_t, _PHONETIC_STOPWORDS_SKEL, t_words=ph_t_words)
        best = max(best, config.phonetic_weight * ph_sc)

    return round(min(1.0, best), 3)


def compute_strict_overlap(
    quote_text: str,
    candidate_he: str,
    config: CitationMatchConfig = DEFAULT_CITATION_CONFIG,
) -> tuple[float, int, int]:
    """Localized sliding-window plene/acronym/Aramaic overlap returning `(overlap, hits, anchor_char_pos)`."""
    q_expanded = expand_quote_for_matching(quote_text)
    q_words = extract_content_words(q_expanded)
    if len(q_words) < 2:
        return 0.0, 0, 0
    q_unique = list(dict.fromkeys(q_words))
    q_set = set(q_unique)
    q_aram_set = {
        aramaic_stem_norm(w) for w in norm_search_text(q_expanded).split() if len(w) >= 2 and w not in STOPWORDS_HE
    }
    q_stem_set = {strip_proclitics(w, max_strip=2, min_stem_len=3) for w in q_unique}

    matched: list[tuple[int, int, int, str]] = []
    for t_idx, m in enumerate(re.finditer(r"\S+", candidate_he or "")):
        c_tok = norm_search_text(m.group(0))
        if not c_tok:
            continue
        sk = skeleton_word_clean(c_tok) if " " not in c_tok else skeleton_vav_yod(c_tok)
        ask = aramaic_stem_norm(c_tok)
        pst = strip_proclitics(sk, max_strip=2, min_stem_len=3)
        if sk in q_set:
            matched.append((t_idx, m.start(), m.end(), sk))
        elif ask in q_aram_set:
            matched.append((t_idx, m.start(), m.end(), f"~{ask}"))
        elif len(pst) >= 3 and pst in q_stem_set:
            matched.append((t_idx, m.start(), m.end(), f"^{pst}"))

    if not matched:
        return 0.0, 0, 0

    win_tokens = max(config.strict_min_win_tokens, config.strict_win_mult * len(q_unique))
    win_counts: dict[str, int] = {}
    left = 0
    best_hits = 0
    best_span_char = (matched[0][1], matched[0][2])

    for _right, (r_idx, _rs, re_pos, r_sk) in enumerate(matched):
        win_counts[r_sk] = win_counts.get(r_sk, 0) + 1
        while (r_idx - matched[left][0]) > win_tokens:
            l_sk = matched[left][3]
            nxt = win_counts[l_sk] - 1
            if nxt <= 0:
                del win_counts[l_sk]
            else:
                win_counts[l_sk] = nxt
            left += 1
        cur_hits = len(win_counts)
        if cur_hits > best_hits:
            best_hits = cur_hits
            best_span_char = (matched[left][1], re_pos)

    min_cap = 2 if len(q_unique) == 2 else 3
    if len(q_unique) < 3 and best_hits < 2:
        return 0.0, best_hits, 0
    word_ratio = min(1.0, best_hits / max(1, len(q_unique)))
    ws = max(0, best_span_char[0] - 45)
    we = min(len(candidate_he), best_span_char[1] + 55)
    local_slice = candidate_he[ws:we]
    cz_ov = asymmetric_word_overlap(q_expanded, local_slice) if best_hits >= min(2, min_cap) else 0.0
    if len(q_unique) < 3:
        return cz_ov, best_hits, best_span_char[0]
    return max(word_ratio, cz_ov), best_hits, best_span_char[0]


def find_anchor_span_in_segment(
    source_raw: str,
    target_he: str,
    *,
    zone_start_w: int = 0,
    zone_end_w: int | None = None,
    tokens: list[dict[str, Any]] | None = None,
    cue_kind: str = "opening",
    is_compatible_fn: Any = None,
) -> tuple[int, int, str, float] | None:
    """Find best-matching anchor span `[cs, ce, source_raw[cs:ce], overlap]` inside a zone.

    Uses normalized consonants + plene skeleton + Aramaic stems + proclitic stems +
    expanded abbreviations instead of brittle exact consonant equality alone.
    """
    if tokens is None:
        tokens = [
            {
                "w": idx,
                "raw": m.group(0),
                "cs": m.start(),
                "ce": m.end(),
                "cons": norm_search_text(m.group(0)),
            }
            for idx, m in enumerate(re.finditer(r"\S+", source_raw))
        ]
    if not tokens:
        return None
    n = len(tokens)
    z_sw = max(0, zone_start_w)
    z_ew = (n - 1) if zone_end_w is None else min(n - 1, zone_end_w)
    if z_ew < z_sw:
        return None

    t_exp = expand_search_abbreviations(target_he, include_aramaic=True)
    t_cons = norm_search_text(t_exp)
    t_words = {w for w in t_cons.split() if len(w) >= 2}
    t_skels = {skeleton_vav_yod(w) for w in t_words}
    t_aram = {aramaic_stem_norm(w) for w in t_words}
    t_skel_str = skeleton_vav_yod(t_cons)
    if not t_words:
        return None

    z_len = z_ew - z_sw + 1
    max_win = min(32, z_len)
    best_score = 0.0
    best_range: tuple[int, int] | None = None

    # Precompute token stem sets once strictly inside the active zone [z_sw..z_ew]
    tok_skels: dict[int, list[str]] = {}
    tok_arams: dict[int, list[str]] = {}
    for k in range(z_sw, z_ew + 1):
        exp_c = norm_search_text(expand_search_abbreviations(tokens[k]["raw"], include_aramaic=True))
        ws = [w for w in exp_c.split() if len(w) >= 2]
        tok_skels[k] = [skeleton_word_clean(w) for w in ws]
        tok_arams[k] = [aramaic_stem_norm(w) for w in ws]

    pre_zone_txt = " ".join(tokens[k]["cons"] for k in range(max(0, z_sw - 3), min(len(tokens), z_sw + 1)))
    scriptural_cue_rx = r"(?<![\u05D0-\u05EA])(?:כתיב|דכתיב|שנאמר|שנא|בפסוק|כמש|הכתוב|האמור)(?![\u05D0-\u05EA])"
    zone_has_scriptural_cue = bool(re.search(scriptural_cue_rx, pre_zone_txt))
    for win in range(2, max_win + 1):
        for wi in range(z_sw, z_ew - win + 2):
            if win == 2 and not zone_has_scriptural_cue:
                pre_wi_txt = " ".join(tokens[k]["cons"] for k in range(max(0, wi - 3), wi))
                if not re.search(scriptural_cue_rx, pre_wi_txt):
                    continue
            wj = wi + win - 1
            sub_toks = tokens[wi : wj + 1]
            w_list = [w for t in sub_toks if t["cons"] for w in t["cons"].split() if len(w) >= 2]
            if not w_list:
                continue
            w_skel_list = [sk for k in range(wi, wj + 1) for sk in tok_skels[k] if sk]
            w_aram_list = [ar for k in range(wi, wj + 1) for ar in tok_arams[k] if ar]

            exact_hits = len(set(w_list) & t_words)
            skel_hits = len(set(w_skel_list) & t_skels)
            morph_prefix_hits = 0.0
            for sk in set(w_skel_list) - t_skels:
                if len(sk) >= 4 and any(len(ts) >= 4 and sk[:4] == ts[:4] for ts in t_skels):
                    morph_prefix_hits += 0.85
            aram_hits = len(set(w_aram_list) & t_aram)
            eff_hits = max(exact_hits, skel_hits * 0.95 + morph_prefix_hits, aram_hits * 0.90)
            if eff_hits < (1.75 if win == 2 else 2.0):
                continue
            if win == 2 and not any(len(w) >= 4 for w in w_list):
                continue

            denom = max(1, len(w_skel_list) or len(w_list))
            prec = min(1.0, eff_hits / denom)
            sub_cons = " ".join(t["cons"] for t in sub_toks if t["cons"])
            sub_skel = skeleton_vav_yod(sub_cons)
            exact_bonus = 0.25 if sub_cons in t_cons else (0.20 if (sub_skel and sub_skel in t_skel_str) else 0.0)
            len_bonus = min(0.18, 0.008 * eff_hits) if prec >= 0.68 else 0.0
            score = prec * 0.78 + exact_bonus + len_bonus

            if is_compatible_fn is not None and not is_compatible_fn(score):
                continue
            if cue_kind in (
                "rashi",
                "ramban",
                "tosafot",
                "rambam",
                "midrash",
                "yerushalmi",
                "bavli",
                "zohar",
                "maharal",
                "tanach",
            ):
                score += 0.04
            if score > best_score:
                best_score = score
                best_range = (wi, wj)

    if best_range is None:
        return None
    wi, wj = best_range

    # Extend boundaries by 1 adjacent token when proclitic/inflectional prefix or suffix caused a boundary drop
    # (e.g., `משהרס ... נבנית` around `הקב"ה עצתן של שבטים עוד לא`).
    def _token_hits_target(tok_raw: str) -> bool:
        exp_c = norm_search_text(expand_search_abbreviations(tok_raw, include_aramaic=True))
        ws = [w for w in exp_c.split() if len(w) >= 2]
        if not ws:
            return False
        for w in ws:
            if w in t_words or skeleton_word_clean(w) in t_skels or aramaic_stem_norm(w) in t_aram:
                return True
            # Strip proclitics dynamically (e.g., משהרס -> הרס)
            for p_len in (1, 2):
                if len(w) >= p_len + 3 and w[:p_len] in (
                    "ו",
                    "ה",
                    "ב",
                    "כ",
                    "ל",
                    "מ",
                    "ש",
                    "וש",
                    "וכ",
                    "וב",
                    "ול",
                    "ומ",
                    "מש",
                    "כש",
                    "לש",
                    "בש",
                ):
                    sub_w = w[p_len:]
                    if sub_w in t_words or skeleton_word_clean(sub_w) in t_skels:
                        return True
            # Strip feminine/plural/construct suffix (e.g., נבנית -> נבנ)
            if len(w) >= 4 and any(tw.startswith(w[:3]) for tw in t_words if len(tw) >= 4):
                return True
        return False

    if wi > z_sw and _token_hits_target(tokens[wi - 1]["raw"]):
        wi -= 1
    if wj < z_ew and _token_hits_target(tokens[wj + 1]["raw"]):
        wj += 1
    # Guard against trailing clause-crossing transitions (`הגוף, וע"כ ...` -> drop pre-comma unrelated head or trailing particle)
    if wj + 1 < len(tokens):
        nxt_raw = tokens[wj + 1]["raw"].strip(",.;:")
        if nxt_raw in ("וכו'", "וכו׳", "וגו'", "וגו׳"):
            wj += 1
    cs, ce = tokens[wi]["cs"], tokens[wj]["ce"]
    while cs < ce and source_raw[cs].isspace():
        cs += 1
    while ce > cs and source_raw[ce - 1].isspace():
        ce -= 1
    while ce > cs and source_raw[ce - 1] in ",.;:?!":
        ce -= 1
    # Trim leading/trailing clause-crossing conjunctions if unsupported by target_he
    span_txt = source_raw[cs:ce]
    m_cc = re.match(r"^([^,]{1,24}),\s*(?:ו?ע\"כ|ולכן|לכן|לכך|אך|אבל)\s+(.+)$", span_txt)
    if m_cc and not _token_hits_target(m_cc.group(1)):
        cs += m_cc.start(2)
    return cs, ce, source_raw[cs:ce], round(min(1.0, best_score), 3)


_TANACH_LOCATOR_RE = re.compile(r"^(.+?)\s+(\d+)(?::(\d+))?(?:[-–](\d+)(?::(\d+))?)?$")


def parse_coarse_tanach_bounds(sref: str | None) -> tuple[str, int, int, int, int] | None:
    """Parse canonical Tanach `sefaria_ref` into `(book_en, ch1, v1, ch2, v2)` bounds."""
    s = (sref or "").strip()
    if not s or s.startswith(_hrd.EXTERNAL_REF_PREFIXES) or "," in s or " on " in s:
        return None
    m = _TANACH_LOCATOR_RE.match(s)
    if not m:
        return None
    book_en = m.group(1).strip()
    if book_en not in _hrd.TANACH_BOOKS_HE:
        return None
    ch1 = int(m.group(2))
    v1_s, n4_s, v2_s = m.group(3), m.group(4), m.group(5)
    if v1_s is None:
        ch2 = int(n4_s) if n4_s is not None else ch1
        if ch2 < ch1:
            ch1, ch2 = ch2, ch1
        return (book_en, ch1, 1, ch2, 999)
    v1 = int(v1_s)
    if n4_s is None:
        return (book_en, ch1, v1, ch1, v1)
    if v2_s is None:
        v2 = int(n4_s)
        if v2 < v1:
            v1, v2 = v2, v1
        return (book_en, ch1, v1, ch1, v2)
    ch2 = int(n4_s)
    v2 = int(v2_s)
    if (ch2, v2) < (ch1, v1):
        ch1, v1, ch2, v2 = ch2, v2, ch1, v1
    return (book_en, ch1, v1, ch2, v2)


def is_coarse_tanach_ref(sref: str | None, *, max_verse_span: int = 3) -> bool:
    """True when a Tanach ref names a chapter/parsha container (`Genesis 44`, `Genesis 41:1-44:17`)
    or spans more than `max_verse_span` verses (`v2 - v1 > max_verse_span`).
    """
    bounds = parse_coarse_tanach_bounds(sref)
    if bounds is None:
        return False
    _book, ch1, v1, ch2, v2 = bounds
    if ch2 > ch1:
        return True
    s = (sref or "").strip()
    if ":" not in s:
        return True
    return (v2 - v1) > max_verse_span


def calibrated_dense_min_score(
    cfg_or_dim: Any,
    *,
    task: str = "citation",
    config: CitationMatchConfig = DEFAULT_CITATION_CONFIG,
) -> float:
    """Return profile-calibrated dense cosine minimum threshold (`ein-mishpat` vs `e5-small`)."""
    dim = 384
    model_name = ""
    if isinstance(cfg_or_dim, int):
        dim = cfg_or_dim
    elif cfg_or_dim is not None:
        dim = int(getattr(cfg_or_dim, "embed_dim", 384) or 384)
        model_name = str(getattr(cfg_or_dim, "model_name", "") or "").lower()
        if task == "citation" and hasattr(cfg_or_dim, "citation_min_score"):
            return float(cfg_or_dim.citation_min_score)
        if task == "selfref" and hasattr(cfg_or_dim, "selfref_min_score"):
            return float(cfg_or_dim.selfref_min_score)

    is_ein_mishpat = dim >= 1024 or "ein-mishpat" in model_name
    if task == "selfref":
        return config.ein_mishpat_selfref_min if is_ein_mishpat else config.e5_selfref_min
    if task == "parallel":
        return config.ein_mishpat_parallel_min if is_ein_mishpat else config.e5_parallel_min
    if task == "topic_merge":
        return 0.82 if is_ein_mishpat else 0.88
    if task == "topic_related":
        return 0.50 if is_ein_mishpat else 0.78
    return config.ein_mishpat_citation_min if is_ein_mishpat else config.e5_citation_min


def _fold_mem_nun_stem(word: str) -> str:
    s = fold_final_letters(skeleton_vav_yod(fold_final_letters(word)))
    if len(s) >= 3 and s.endswith(("הנ", "ינ", "כנ", "תנ", "ונ")):
        s = s[:-1] + "מ"
    return fold_final_letters(s)


def _canonical_stem_set(text: str) -> set[str]:
    out: set[str] = set()
    for w in norm_search_text(expand_search_abbreviations(text or "", include_aramaic=True)).split():
        if not w:
            continue
        out.add(_fold_mem_nun_stem(w))
        st = strip_proclitics(w, max_strip=2, min_stem_len=3)
        if st:
            out.add(_fold_mem_nun_stem(st))
    return out


_INLINE_ELLIPSIS_WORDS: frozenset[str] = frozenset({"וכו", "וכולי", "וגו", "וגומר"})
_IN_QUOTE_ACRONYM_EXPANSIONS: Mapping[str, str] = {
    'ק"ש': "קריאת שמע",
    'א"ע': "את עצמו",
    'אח"כ': "אחר כך",
    'ואח"כ': "ואחר כך",
    'הקב"ה': "הקדוש ברוך הוא",
}


def _expand_in_quote_acronyms(text: str) -> str:
    s = norm_quotes(text or "")
    for abbr, full in _IN_QUOTE_ACRONYM_EXPANSIONS.items():
        if abbr in s:
            s = s.replace(abbr, full)
    return s


def _gap_words_align_to_canonical(gap_text: str, canonical_stems: set[str]) -> bool:
    """True when every non-ellipsis content token in `gap_text` (1..5 words) aligns to `canonical_stems`."""
    raw_words = [w for w in (gap_text or "").split() if w.strip(".,;:?!()[]\"'׳״")]
    if not (1 <= len(raw_words) <= 5):
        return False
    if any(ch in gap_text for ch in ".?!,;[]()"):
        return False
    raw_norm_toks = [norm_quotes(w).strip(".,;:?!()[]' ") for w in raw_words]
    if "עד" in raw_norm_toks and any(t.rstrip("'") in _INLINE_ELLIPSIS_WORDS for t in raw_norm_toks):
        return False
    expanded_gap = expand_search_abbreviations(_expand_in_quote_acronyms(gap_text), include_aramaic=True)
    cons_words = [w for w in norm_search_text(expanded_gap).split() if w not in _INLINE_ELLIPSIS_WORDS]
    content = [w for w in cons_words if len(w) >= 2 and w not in STOPWORDS_HE]
    if not content:
        return True
    for w in content:
        st = strip_proclitics(w, max_strip=2, min_stem_len=3)
        if _fold_mem_nun_stem(w) in canonical_stems or _fold_mem_nun_stem(st) in canonical_stems:
            continue
        return False
    return True


def _witness_ordered_bigrams(witness_he: str) -> tuple[set[str], set[tuple[str, str]]]:
    """Build `(word_stems, adjacent_or_skip1_bigrams)` from `witness_he` preserving short polarity/quantifier words."""
    stems: set[str] = set()
    bigrams: set[tuple[str, str]] = set()
    for variant in (
        norm_search_text(witness_he, expand_abbr=False),
        norm_search_text(expand_search_abbreviations(_expand_in_quote_acronyms(witness_he), include_aramaic=True)),
    ):
        seq: list[list[str]] = []
        for w in variant.split():
            if not w:
                continue
            forms = [_fold_mem_nun_stem(w)]
            st1 = strip_proclitics(w, max_strip=1, min_stem_len=2)
            if st1 and _fold_mem_nun_stem(st1) not in forms:
                forms.append(_fold_mem_nun_stem(st1))
            for fm in forms:
                stems.add(fm)
            seq.append(forms)
        for idx in range(len(seq) - 1):
            for fa in seq[idx]:
                for fb in seq[idx + 1]:
                    bigrams.add((fa, fb))
            if idx + 2 < len(seq) and seq[idx + 1][0] in ("את", "הא", "כל"):
                for fa in seq[idx]:
                    for fc in seq[idx + 2]:
                        bigrams.add((fa, fc))
    return stems, bigrams


def _load_left_edge_particle_stems(learning_path: Path | None = None) -> set[str]:
    from .adaptive_learning import DEFAULT_LEARNING_PATH, get_cached_learning_store
    from .editorial_sync import _clean_tok, _is_intro_or_wrapper

    particle_stems = set(
        load_effective_pattern_set_from_disk("quote_left_edge_particle_stems_he", learning_path=learning_path)
    )
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if eff_lp.is_file():
        store = get_cached_learning_store(eff_lp)
        for lp in store.get_learned_left_edge_particles():
            lp_c = _clean_tok(lp)
            if lp_c and not _is_intro_or_wrapper(lp_c):
                particle_stems.add(lp_c)
    return particle_stems


def recover_leading_witness_particles(
    raw: str,
    cs: int,
    ce: int,
    witness_he: str,
    *,
    min_cs: int = 0,
    learning_path: Path | None = None,
    preloaded_stems: set[str] | frozenset[str] | None = None,
) -> int:
    """Extend `cs` leftward by 1..2 polarity/quantifier/deictic tokens when contiguously attested in `witness_he`."""
    if not raw or not witness_he or cs <= min_cs or ce <= cs or ce > len(raw):
        return cs

    from .editorial_sync import _clean_tok, _is_intro_or_wrapper

    particle_stems = (
        set(preloaded_stems) if preloaded_stems is not None else _load_left_edge_particle_stems(learning_path)
    )

    raw_wit_words = set(norm_search_text(witness_he, expand_abbr=False).split()) | set(
        norm_search_text(expand_search_abbreviations(witness_he, include_aramaic=True)).split()
    )
    _wit_stems, wit_bigrams = _witness_ordered_bigrams(witness_he)
    if not wit_bigrams:
        return cs

    cur_cs = cs
    for _step in range(2):
        if cur_cs <= min_cs:
            break
        win_lo = max(min_cs, cur_cs - 24)
        head_slice = raw[win_lo:cur_cs]
        m_prv = re.search(r"(\S+)\s+$", head_slice)
        if m_prv is None:
            break
        prv_raw = m_prv.group(1)
        if any(prv_raw.endswith(ch) for ch in (",", ".", ";", ":", "?", "!", ")", "]", "”", "“", '"')):
            break
        cand_left = win_lo + m_prv.start(1)
        while cand_left < cur_cs and raw[cand_left] in '(["״”’':
            cand_left += 1
        if cand_left < min_cs or cand_left >= cur_cs:
            break
        prv_clean = _clean_tok(raw[cand_left : win_lo + m_prv.end(1)])
        if not prv_clean or _is_intro_or_wrapper(prv_clean):
            break
        hit = strip_proclitic_prefix(prv_clean, particle_stems, allow_leading_he_drop=False)
        if hit is None:
            break
        pref, matched_stem = hit
        prv_cons = norm_search_text(prv_clean, expand_abbr=False)
        if not prv_cons:
            break
        has_prep_pref = any(ch in pref for ch in ("ב", "ל", "כ", "מ"))
        if has_prep_pref and prv_cons not in raw_wit_words:
            break
        m_first = re.match(r"^\s*(\S+)", raw[cur_cs:ce])
        if m_first is None:
            break
        fst_clean = _clean_tok(m_first.group(1))
        fst_cons = norm_search_text(fst_clean, expand_abbr=False)
        if not fst_cons:
            break
        fst_forms = {_fold_mem_nun_stem(fst_cons)}
        fst_stripped = strip_proclitics(fst_cons, max_strip=1, min_stem_len=2)
        if fst_stripped:
            fst_forms.add(_fold_mem_nun_stem(fst_stripped))
        prv_forms = {_fold_mem_nun_stem(prv_cons)}
        if not has_prep_pref:
            stem_cons = norm_search_text(matched_stem, expand_abbr=False)
            if stem_cons:
                prv_forms.add(_fold_mem_nun_stem(stem_cons))
        if any((pf, ff) in wit_bigrams for pf in prv_forms for ff in fst_forms):
            cur_cs = cand_left
        else:
            break
    return cur_cs


_INCOMPLETE_PARAPHRASE_TAILS: frozenset[str] = frozenset({"אל", "על", "של", "את", "ואת", "עד", "לא", "ולא", "אלא"})
_DIALOGUE_SPEAKER_BRIDGE_TOKENS: frozenset[str] = frozenset({"ר'", "ר׳", "רבי", "רב", "אמר", "ואמר"})
_SPEAKER_TITLE_TOKENS: frozenset[str] = frozenset({"ר'", "ר׳", "רבי", "רב"})


def _load_right_edge_sets(
    learning_path: Path | None = None,
) -> tuple[set[str], set[str], set[str]]:
    from .adaptive_learning import DEFAULT_LEARNING_PATH, get_cached_learning_store
    from .editorial_sync import _clean_tok, _is_intro_or_wrapper

    right_particles = {
        norm_quotes(t)
        for t in load_effective_pattern_set_from_disk("quote_right_edge_particle_stems_he", learning_path=learning_path)
    }
    dangling_tails = {
        norm_quotes(t)
        for t in load_effective_pattern_set_from_disk("quote_right_edge_dangling_tails_he", learning_path=learning_path)
    }
    suppressed_right: set[str] = set()
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if eff_lp.is_file():
        store = get_cached_learning_store(eff_lp)
        for rp in store.get_learned_right_edge_particles():
            rp_c = _clean_tok(rp)
            if rp_c and not _is_intro_or_wrapper(rp_c):
                right_particles.add(rp_c)
        suppressed_right = set(store.get_active_set("span_alignment", "suppressed_right_edge_particles"))
    return right_particles - suppressed_right, dangling_tails, suppressed_right


def _right_edge_token_variants(tok: str) -> list[list[str]]:
    """Return normalized word-sequence variants for a surface token (preserving proclitic `ש`/`ד`/prepositions & equating Divine Names/acronyms)."""
    t_clean = norm_quotes(tok.strip('.,;:?!()[]"״“”‘’'))
    if not t_clean:
        return []
    if t_clean in ("ר'", "ר׳"):
        return [["רבי"], ["רב"]]
    out_lists: list[list[str]] = []
    for raw_v in (
        expand_divine_name(expand_piotrkow_contractions(t_clean)),
        expand_search_abbreviations(expand_divine_name(expand_piotrkow_contractions(t_clean)), include_aramaic=True),
    ):
        ws = [w for w in norm_search_text(raw_v, expand_abbr=False).split() if w]
        if ws and ws not in out_lists:
            out_lists.append(ws)
    if '"' in t_clean and len(t_clean) >= 4 and (is_valid_proclitic_prefix(t_clean[:1]) or t_clean[0] == "ד"):
        sub_exp = expand_search_abbreviations(t_clean[1:], include_aramaic=True)
        if sub_exp != t_clean[1:]:
            ws_p = [w for w in norm_search_text(t_clean[0] + sub_exp, expand_abbr=False).split() if w]
            if ws_p and ws_p not in out_lists:
                out_lists.append(ws_p)
    return out_lists


def _right_edge_word_forms(w: str, *, allow_all_single_proclitics: bool = False) -> set[str]:
    f0 = _fold_mem_nun_stem(w)
    forms = {f0}
    if len(w) >= 4 and w.endswith(("א", "ה", "ו")):
        forms.add(_fold_mem_nun_stem(w[:-1]))
    if f0 in ("יהוה", "אדני"):
        forms.update({"יהוה", "אדני"})
    allowed_p = ("ו", "ה", "ש", "ד", "ב", "כ", "ל", "מ") if allow_all_single_proclitics else ("ו", "ה")
    if len(w) >= 3 and w[0] in allowed_p:
        f1 = _fold_mem_nun_stem(w[1:])
        forms.add(f1)
        if f1 in ("יהוה", "אדני"):
            forms.update({"יהוה", "אדני"})
    return forms


def _strict_right_witness_bigrams(witness_he: str) -> set[tuple[str, str]]:
    """Build prefix-faithful ordered adjacent bigrams from `witness_he` (allowing only `ו`/`ה` variation, Divine Names, Piotrkow, and final `-ם`/`-ן`)."""
    variants = (
        norm_search_text(expand_divine_name(expand_piotrkow_contractions(witness_he)), expand_abbr=False),
        norm_search_text(
            expand_search_abbreviations(
                expand_divine_name(expand_piotrkow_contractions(witness_he)),
                include_aramaic=True,
            ),
            expand_abbr=False,
        ),
    )
    bigrams: set[tuple[str, str]] = set()
    for norm_txt in variants:
        ws = [w for w in norm_txt.split() if w]
        seq = [_right_edge_word_forms(w, allow_all_single_proclitics=False) for w in ws]
        for idx in range(len(seq) - 1):
            for fa in seq[idx]:
                for fb in seq[idx + 1]:
                    bigrams.add((fa, fb))
    return bigrams


def recover_trailing_witness_tokens(
    raw: str,
    cs: int,
    ce: int,
    witness_he: str,
    *,
    max_ce: int | None = None,
    max_steps: int = 12,
    citation_mode: str = "direct_quote",
    child_spans: tuple[tuple[int, int], ...] = (),
    learning_path: Path | None = None,
    preloaded_right_sets: tuple[set[str], set[str], set[str]] | None = None,
) -> int:
    """Extend `ce` rightward across witness-attested trailing tokens/clauses while respecting laminar & complementizer boundaries."""
    limit_ce = len(raw) if max_ce is None else min(len(raw), max_ce)
    if not raw or not witness_he or cs < 0 or ce <= cs or ce >= limit_ce:
        return ce

    from .editorial_sync import TRAILING_META_TOKENS, _is_intro_or_wrapper

    _right_particles, dangling_tails, suppressed_right = (
        preloaded_right_sets if preloaded_right_sets is not None else _load_right_edge_sets(learning_path)
    )
    gloss_stops = {
        norm_quotes(g)
        for g in load_effective_pattern_set_from_disk("verse_quote_gloss_stop_cues_he", learning_path=learning_path)
    }
    post_cues = {
        norm_quotes(p)
        for p in load_effective_pattern_set_from_disk("postpositive_attribution_cues_he", learning_path=learning_path)
    }
    stop_meta = set(TRAILING_META_TOKENS) | {"וגו'", "וגו׳", "וכו'", "וכו׳", 'עכ"ל', 'עכ"ד', 'עכת"ד', 'עיי"ש', 'עי"ש'}

    while ce > cs and raw[ce - 1].isspace():
        ce -= 1
    ex = raw[cs:ce]
    if not ex.strip():
        return ce
    if raw[ce : ce + 1] in ",.;:?!)]":
        return ce
    non_acro_dquotes = re.findall(
        r'(?<![\u05d0-\u05ea])"(?=[\u05d0-\u05ea])|(?<=[\u05d0-\u05ea])"(?![\u05d0-\u05ea])',
        ex,
    )
    has_unclosed_quote = (len(non_acro_dquotes) % 2 == 1) or (ex.count("“") > ex.count("”"))
    if not has_unclosed_quote and raw[ce : ce + 1] in '"״”“':
        return ce

    tail_slice = raw[ce : min(limit_ce, ce + 136)]
    if not tail_slice or not tail_slice[0].isspace():
        return ce

    wit_bigrams = _strict_right_witness_bigrams(witness_he)
    if not wit_bigrams:
        return ce

    last_raw_tok = ex.split()[-1]
    last_vars = _right_edge_token_variants(last_raw_tok)
    if not last_vars:
        return ce

    prev_forms: set[str] = set()
    for lv in last_vars:
        prev_forms |= _right_edge_word_forms(lv[-1], allow_all_single_proclitics=True)

    # Pass 1: Prefix-faithful contiguous ordered witness bigram continuation
    ext_steps: list[tuple[str, int]] = []
    cur_prev = prev_forms
    for tm in re.finditer(r"\S+", tail_slice):
        rt = tm.group(0)
        cl = norm_quotes(rt.strip('.,;:?!()[]"״“”‘’'))
        if (
            not cl
            or cl in stop_meta
            or cl in gloss_stops
            or cl in post_cues
            or cl.lstrip("ו") in post_cues
            or cl in suppressed_right
            or (cl not in _DIALOGUE_SPEAKER_BRIDGE_TOKENS and _is_intro_or_wrapper(cl))
        ):
            break
        cand_vars = _right_edge_token_variants(cl)
        if not cand_vars:
            break
        matched_end_forms: set[str] = set()
        for nw_list in cand_vars:
            ok_v = True
            tmp_f = cur_prev
            for nw in nw_list:
                nf_set = _right_edge_word_forms(nw, allow_all_single_proclitics=(len(nw) >= 4))
                if not any((pf, nf) in wit_bigrams for pf in tmp_f for nf in nf_set):
                    ok_v = False
                    break
                tmp_f = nf_set
            if ok_v:
                matched_end_forms |= tmp_f
        if not matched_end_forms:
            break
        tok_end = ce + tm.end()
        while tok_end > ce + tm.start() and raw[tok_end - 1] in ".,;:?!)[]":
            tok_end -= 1
        if not has_unclosed_quote:
            while tok_end > ce + tm.start() and raw[tok_end - 1] in '"״”“':
                tok_end -= 1
        ext_steps.append((cl, tok_end))
        cur_prev = matched_end_forms
        if (
            any(rt.endswith(p) for p in (",", ".", ";", ":", "?", "!", ")", "]", "”", '"', "״"))
            or len(ext_steps) >= max_steps
        ):
            break

    for k_sp in range(len(ext_steps) - 1, -1, -1):
        if ext_steps[k_sp][0] in _SPEAKER_TITLE_TOKENS and (len(ext_steps) - k_sp) < 4:
            ext_steps = ext_steps[:k_sp]
    while ext_steps and (ext_steps[-1][0] in dangling_tails or ext_steps[-1][0] in _DIALOGUE_SPEAKER_BRIDGE_TOKENS):
        ext_steps.pop()
    while ext_steps:
        cand_ce = ext_steps[-1][1]
        if any(ocs < cand_ce < oce for ocs, oce in child_spans):
            ext_steps.pop()
        else:
            break
    if ext_steps:
        return ext_steps[-1][1]

    # Pass 2: Dangling-preposition/negation paraphrase completion (`אלמלי שמרו... לא [שלטו בהם אומה ולשון]`, `אלא [בתוכחות]`, `על [ישראל]`)
    last_clean = norm_quotes(last_raw_tok.strip('.,;:?!()[]"״“”‘’'))
    if citation_mode == "paraphrase" and last_clean in _INCOMPLETE_PARAPHRASE_TAILS:
        wit_concepts = extract_conceptual_stems(witness_he) | {
            core_hebrew_stem(w, fold_finals=True)
            for w in norm_search_text(witness_he, expand_abbr=True).split()
            if len(w) >= 3
        }
        p_steps: list[tuple[str, int, bool]] = []
        for tm_p in re.finditer(r"\S+", tail_slice):
            rt_p = tm_p.group(0)
            cl_p = norm_quotes(rt_p.strip('.,;:?!()[]"״“”‘’'))
            if (
                not cl_p
                or cl_p in stop_meta
                or cl_p in gloss_stops
                or cl_p in post_cues
                or cl_p.lstrip("ו") in post_cues
                or _is_intro_or_wrapper(cl_p)
            ):
                break
            tok_concepts = extract_conceptual_stems(cl_p) | {
                core_hebrew_stem(w, fold_finals=True)
                for w in norm_search_text(
                    expand_divine_name(expand_piotrkow_contractions(cl_p)), expand_abbr=True
                ).split()
                if len(w) >= 3
            }
            is_hit = bool(tok_concepts & wit_concepts)
            tok_end_p = ce + tm_p.end()
            while tok_end_p > ce + tm_p.start() and raw[tok_end_p - 1] in '.,;:?!()[]"״“”':
                tok_end_p -= 1
            p_steps.append((cl_p, tok_end_p, is_hit))
            if (
                any(rt_p.endswith(p) for p in (",", ".", ";", ":", "?", "!", ")", "]", "”", '"', "״"))
                or len(p_steps) >= 5
            ):
                break
        while p_steps and (p_steps[-1][0] in dangling_tails or not p_steps[-1][2]):
            p_steps.pop()
        while p_steps:
            cand_p_ce = p_steps[-1][1]
            if any(ocs < cand_p_ce < oce for ocs, oce in child_spans):
                p_steps.pop()
            else:
                break
        if p_steps:
            hit_cnt = sum(1 for _c, _e, h_flag in p_steps if h_flag)
            if hit_cnt >= 1 and (hit_cnt / len(p_steps)) >= 0.60:
                return p_steps[-1][1]

    return ce


def trim_trailing_dangling_anchor_tail(
    raw: str,
    cs: int,
    ce: int,
    witness_he: str,
    *,
    citation_mode: str = "direct_quote",
    learning_path: Path | None = None,
    preloaded_right_sets: tuple[set[str], set[str], set[str]] | None = None,
) -> int:
    """Trim swallowed post-comma discourse openers (`, כי`, `, נראה כי`, `, הרי`) or unattested trailing openers without inverting paraphrase negations."""
    if not raw or not witness_he or cs < 0 or ce <= cs or ce > len(raw):
        return ce
    cur_ex = raw[cs:ce]
    tok_ms = list(re.finditer(r"\S+", cur_ex))
    if len(tok_ms) < 4:
        return ce

    _right_particles, dangling_tails, _suppressed_right = (
        preloaded_right_sets if preloaded_right_sets is not None else _load_right_edge_sets(learning_path)
    )

    # 1. Post-comma or post-`עכ"ל`/`עכ"ד` 1..2 token pure discourse/conjunction stub (`, כי`, `, נראה כי`, `, הרי כל`, `עכ"ל הרי`)
    last_comma = cur_ex.rfind(",")
    if last_comma > 0:
        post_c_toks = [
            norm_quotes(t.strip('.,;:?!()[]"״“”‘’'))
            for t in cur_ex[last_comma + 1 :].split()
            if t.strip('.,;:?!()[]"״“”‘’')
        ]
        if 1 <= len(post_c_toks) <= 2 and all(pt in dangling_tails for pt in post_c_toks):
            cand_ce = cs + last_comma
            while cand_ce > cs and raw[cand_ce - 1] in " \t,.;:":
                cand_ce -= 1
            if len(raw[cs:cand_ce].split()) >= 3:
                return cand_ce

    prev_cl = norm_quotes(tok_ms[-2].group(0).strip('.,;:?!()[]"״“”‘’'))
    last_cl = norm_quotes(tok_ms[-1].group(0).strip('.,;:?!()[]"״“”‘’'))
    if prev_cl in ('עכ"ל', 'עכ"ד', 'עכת"ד') and last_cl in dangling_tails:
        cand_ce = cs + tok_ms[-2].end()
        while cand_ce > cs and raw[cand_ce - 1] in " \t,.;:":
            cand_ce -= 1
        if len(raw[cs:cand_ce].split()) >= 3:
            return cand_ce

    # 2. Unpunctuated trailing authorial opener or bare preposition not attested as bigram `(w_{-2}, w_{-1})` in witness
    _BARE_DANGLING_PREPS = ("אל", "על", "של", "את", "ואת")
    if (last_cl not in dangling_tails and last_cl not in _BARE_DANGLING_PREPS) or last_cl == "אלא":
        return ce
    if last_cl == "מה" and prev_cl in ("מפני", "לשם", "במה", "כמה", "על"):
        return ce

    wit_bigrams = _strict_right_witness_bigrams(witness_he)
    p_vars = _right_edge_token_variants(prev_cl)
    l_vars = _right_edge_token_variants(last_cl)
    is_att = any(
        (pf, lf) in wit_bigrams
        for pv in p_vars
        for pf in _right_edge_word_forms(pv[-1], allow_all_single_proclitics=True)
        for lv in l_vars
        for lf in _right_edge_word_forms(lv[0], allow_all_single_proclitics=False)
    )
    if is_att:
        return ce

    after_tail = norm_quotes(raw[ce : min(len(raw), ce + 24)]).lstrip()
    should_trim = (
        last_cl in _BARE_DANGLING_PREPS
        or last_cl in ("הרי", "נראה", "דהנה", "והנה")
        or (last_cl in ("כמו", "כשם") and after_tail.startswith(("ש", "ד", "ב")))
        or (last_cl == "לא" and bool(re.match(r"^(?:כתיב|נאמר|כתב|אמר|הוזכר|מזכיר)\b", after_tail)))
        or (citation_mode == "direct_quote" and last_cl in ("ואין", "אין", "ולא", "לא", "עד", "כי", "כדי"))
    )

    if should_trim:
        cand_ce = cs + tok_ms[-2].end()
        while cand_ce > cs and raw[cand_ce - 1] in " \t,.;:":
            cand_ce -= 1
        if len(raw[cs:cand_ce].split()) >= 3:
            return cand_ce
    return ce


def refine_matched_span_edges(
    raw: str,
    cs: int,
    ce: int,
    witness_he: str,
    *,
    citation_mode: str = "direct_quote",
    min_cs: int = 0,
    limit_ce: int | None = None,
    learning_path: Path | None = None,
) -> tuple[int, int]:
    """Symmetrically refine a matched `[cs, ce)` anchor span against `witness_he`.

    Applies Three-Plane left-edge particle recovery, right-edge witness token recovery,
    and post-comma / dangling-opener tail trimming while preserving bracket balance and
    valid non-empty `[new_cs, new_ce)` bounds.
    """
    if not raw or not witness_he or cs < 0 or ce <= cs or ce > len(raw):
        return cs, ce
    eff_limit_ce = len(raw) if limit_ce is None else min(len(raw), max(ce, limit_ce))
    pre_left = _load_left_edge_particle_stems(learning_path)
    pre_right = _load_right_edge_sets(learning_path)
    new_cs = recover_leading_witness_particles(
        raw,
        cs,
        ce,
        witness_he,
        min_cs=max(0, min_cs),
        learning_path=learning_path,
        preloaded_stems=pre_left,
    )
    new_ce = recover_trailing_witness_tokens(
        raw,
        new_cs,
        ce,
        witness_he,
        max_ce=eff_limit_ce,
        citation_mode=citation_mode,
        learning_path=learning_path,
        preloaded_right_sets=pre_right,
    )
    new_ce = trim_trailing_dangling_anchor_tail(
        raw,
        new_cs,
        new_ce,
        witness_he,
        citation_mode=citation_mode,
        learning_path=learning_path,
        preloaded_right_sets=pre_right,
    )
    if new_cs < 0 or new_ce <= new_cs or new_ce > len(raw):
        return cs, ce
    cand_slice = raw[new_cs:new_ce]
    if (cand_slice.count("(") != cand_slice.count(")") or cand_slice.count("[") != cand_slice.count("]")) and (
        raw[cs:ce].count("(") == raw[cs:ce].count(")") and raw[cs:ce].count("[") == raw[cs:ce].count("]")
    ):
        return cs, ce
    return new_cs, new_ce


def close_citation_spans(
    raw: str,
    citations: list[dict[str, Any]],
    *,
    seg_index: int | None = None,
    seg_subs: list[dict[str, Any]] | None = None,
    learning_path: Path | None = None,
) -> bool:
    """Post-mutation span closure: bridge canonical-aligned holes, trim introducers/tails, and clip chain children."""
    if not raw or not citations:
        return False

    from .editorial_sync import (
        CLAUSE_BREAK_STEMS,
        TRAILING_META_TOKENS,
        _clean_tok,
        _is_intro_or_wrapper,
        trim_anchor_token_bounds,
    )

    def _same_sub(cs: int, ce: int) -> bool:
        if not seg_subs:
            return True
        return any(int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"]) for sb in seg_subs)

    from .adaptive_learning import get_cached_learning_store
    from .adaptive_patterns import load_effective_pattern_set_from_disk

    preloaded_particle_stems = _load_left_edge_particle_stems(learning_path)
    preloaded_right_sets = _load_right_edge_sets(learning_path)
    gloss_stop_cues = {
        norm_quotes(t)
        for t in load_effective_pattern_set_from_disk("verse_quote_gloss_stop_cues_he", learning_path=learning_path)
    }
    pmi_closers = get_cached_learning_store(learning_path).get_boundary_pmi_closers()

    def _live_other_spans(
        cur_cit: Mapping[str, Any], cur_anc: Mapping[str, Any], cur_cid: str, cur_seg_idx: int
    ) -> list[tuple[int, int, str, str]]:
        return sorted(
            (
                int(o_anc.get("char_start") or 0),
                int(o_anc.get("char_end") or 0),
                str(other_c.get("citation_id") or ""),
                str(other_c.get("category") or ""),
            )
            for other_c in citations
            if int(other_c.get("seg_index") or 0) == cur_seg_idx
            for o_anc in [other_c.get("source_anchor")] + list(other_c.get("extra_anchors") or [])
            if isinstance(o_anc, dict) and o_anc is not cur_anc and int(o_anc.get("char_end") or 0) > 0
        )

    changed = False
    for cit in citations:
        if seg_index is not None and int(cit.get("seg_index") or 0) != seg_index:
            continue
        if cit.get("source_text_available") is False:
            # Balance orphan edge brackets/parentheses on unavailable (`External:`) anchors too
            for u_anc in [cit.get("source_anchor")] + list(cit.get("extra_anchors") or []):
                if not isinstance(u_anc, dict):
                    continue
                ucs = int(u_anc.get("char_start") or 0)
                uce = int(u_anc.get("char_end") or 0)
                if not (0 <= ucs < uce <= len(raw)):
                    continue
                u_cs, u_ce = ucs, uce
                for o_ch, c_ch in (("[", "]"), ("(", ")")):
                    while (
                        u_ce > u_cs
                        and raw[u_cs:u_ce].count(c_ch) > raw[u_cs:u_ce].count(o_ch)
                        and raw[u_ce - 1] == c_ch
                    ):
                        u_ce -= 1
                        while u_ce > u_cs and raw[u_ce - 1] in " ,.;:?!":
                            u_ce -= 1
                    while u_ce > u_cs and raw[u_cs:u_ce].count(o_ch) > raw[u_cs:u_ce].count(c_ch) and raw[u_cs] == o_ch:
                        u_cs += 1
                        while u_cs < u_ce and raw[u_cs] in " ,.;:?!":
                            u_cs += 1
                if (u_cs, u_ce) != (ucs, uce) and u_ce > u_cs:
                    u_anc["char_start"] = u_cs
                    u_anc["char_end"] = u_ce
                    u_anc["exact_text"] = raw[u_cs:u_ce]
                    changed = True
            continue
        excerpt = str(cit.get("canonical_excerpt_he") or "").strip()
        if not excerpt:
            continue
        can_stems = _canonical_stem_set(excerpt)

        # 1. Bridge 1..5 word canonical-aligned holes between source_anchor and extra_anchors
        anchors = [dict(cit["source_anchor"])] + [dict(ea) for ea in (cit.get("extra_anchors") or [])]
        anchors.sort(key=lambda a: (int(a["char_start"]), int(a["char_end"])))
        if len(anchors) > 1:
            bridged: list[dict[str, Any]] = [anchors[0]]
            did_bridge = False
            for nxt in anchors[1:]:
                prev = bridged[-1]
                p_cs, p_ce = int(prev["char_start"]), int(prev["char_end"])
                n_cs, n_ce = int(nxt["char_start"]), int(nxt["char_end"])
                if n_cs <= p_ce:
                    if n_ce > p_ce and _same_sub(p_cs, n_ce):
                        prev["char_end"] = n_ce
                        prev["exact_text"] = raw[p_cs:n_ce]
                        did_bridge = True
                    continue
                gap_txt = raw[p_ce:n_cs]
                nxt_stems = _canonical_stem_set(str(nxt.get("excerpt_he") or excerpt))
                prev_c_stems = {
                    _fold_mem_nun_stem(w)
                    for w in norm_search_text(str(prev.get("exact_text") or "")).split()
                    if len(w) >= 3 and w not in STOPWORDS_HE
                }
                nxt_c_stems = {
                    _fold_mem_nun_stem(w)
                    for w in norm_search_text(str(nxt.get("exact_text") or "")).split()
                    if len(w) >= 3 and w not in STOPWORDS_HE
                }
                is_diyuk_requote = bool(nxt_c_stems and prev_c_stems and nxt_c_stems <= prev_c_stems)
                if (
                    not is_diyuk_requote
                    and _same_sub(p_cs, n_ce)
                    and _gap_words_align_to_canonical(gap_txt, can_stems | nxt_stems)
                ):
                    prev["char_end"] = n_ce
                    prev["exact_text"] = raw[p_cs:n_ce]
                    if "excerpt_he" in prev or "excerpt_he" in nxt:
                        prev.pop("excerpt_he", None)
                    did_bridge = True
                else:
                    bridged.append(nxt)
            if did_bridge:
                # Re-identify primary anchor (longest or first)
                prim_idx = max(
                    range(len(bridged)), key=lambda i: int(bridged[i]["char_end"]) - int(bridged[i]["char_start"])
                )
                cit["source_anchor"] = {
                    "char_start": int(bridged[prim_idx]["char_start"]),
                    "char_end": int(bridged[prim_idx]["char_end"]),
                    "exact_text": str(bridged[prim_idx]["exact_text"]),
                }
                rem = [b for j, b in enumerate(bridged) if j != prim_idx]
                if rem:
                    cit["extra_anchors"] = rem
                else:
                    cit.pop("extra_anchors", None)
                cit.pop("quote_spans", None)
                changed = True

        # 2. Trim swallowed leading introducers, locators, commentary cues, post-comma breaks, and chain children
        is_chain_child = bool(cit.get("cited_via"))
        sref_c = str(cit.get("sefaria_ref") or "")
        is_comm_cit = (
            " on " in sref_c
            or any(x in sref_c for x in ('רש"י', "רשי", 'רמב"ן', "תוספות"))
            or any(x in str(cit.get("display_ref_he") or "") for x in ('רש"י', "רשי", 'רמב"ן', "תוספות"))
        )
        for anc_idx, anc in enumerate([cit["source_anchor"]] + list(cit.get("extra_anchors") or [])):
            cs, ce = int(anc["char_start"]), int(anc["char_end"])
            if cs < 0 or ce <= cs or ce > len(raw):
                continue
            anc_ex = str(anc.get("excerpt_he") or excerpt)
            anc_stems = _canonical_stem_set(anc_ex)
            toks_rel = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw[cs:ce])]
            if len(toks_rel) < 2:
                continue
            tok_objs = [
                {"w": i, "cs": cs + rs, "ce": cs + re_i, "raw": rtxt} for i, (rs, re_i, rtxt) in enumerate(toks_rel)
            ]
            w0, w1 = 0, len(toks_rel) - 1
            while w0 < w1 and _is_intro_or_wrapper(toks_rel[w0][2]):
                w_norm = norm_search_text(
                    expand_search_abbreviations(_clean_tok(toks_rel[w0][2]), include_aramaic=True)
                )
                if not w_norm or not any(_fold_mem_nun_stem(p) in anc_stems for p in w_norm.split()):
                    w0 += 1
                else:
                    break
            w0, w1 = trim_anchor_token_bounds(
                raw,
                tok_objs,
                w0,
                w1,
                anc_stems,
                anc_ex,
                is_commentary=is_comm_cit,
                is_tanach=(str(cit.get("category") or "") == "tanach"),
                is_verbatim_primary=(
                    str(cit.get("category") or "") in ("tanach", "mishnah_tosefta", "midrash_halacha", "liturgy")
                    and str(cit.get("citation_mode") or "") in ("direct_quote", "exact_quote")
                ),
            )
            # 2a. Clip mid-span / trailing explanatory gloss transitions (`מאי בכוחך`, `שפירושו`) on Scripture quotes
            if str(cit.get("category") or "") == "tanach" and (w1 - w0) >= 2:
                for k_gl in range(w0 + 2, w1 + 1):
                    gl_clean = norm_quotes(_clean_tok(toks_rel[k_gl][2]))
                    if gl_clean in gloss_stop_cues:
                        gl_norm = norm_search_text(gl_clean, expand_abbr=False)
                        if not gl_norm or not any(_fold_mem_nun_stem(p) in anc_stems for p in gl_norm.split()):
                            w1 = k_gl - 1
                            break

            while w1 > w0:
                rt = _clean_tok(toks_rel[w1][2])
                rt_nq = norm_quotes(rt)
                prev_raw = toks_rel[w1 - 1][2]
                is_meta_or_conj = (
                    rt in TRAILING_META_TOKENS
                    or rt_nq in gloss_stop_cues
                    or rt_nq in pmi_closers
                    or matches_with_proclitics(rt, CLAUSE_BREAK_STEMS)
                )
                if is_meta_or_conj or (
                    prev_raw.endswith((",", ";", ":")) and not _gap_words_align_to_canonical(rt, anc_stems)
                ):
                    w_norm = norm_search_text(expand_search_abbreviations(rt, include_aramaic=True))
                    if not w_norm or not any(_fold_mem_nun_stem(p) in anc_stems for p in w_norm.split()):
                        w1 -= 1
                        continue
                break
            new_cs = cs + toks_rel[w0][0]
            new_ce = cs + toks_rel[w1][1]
            while new_ce > new_cs and raw[new_ce - 1] in ",.;:?! ":
                new_ce -= 1

            # Balance bracket/parenthesis boundaries cleanly using witness-aligned side selection:
            # 1) On orphan close (`]` / `)`), compare matched witness stems on left vs. right side (with strong
            #    preference for right when the matching open bracket appears shortly before `new_cs`, confirming
            #    the left fragment is a swallowed editorial bracket tail like `[של הבה נתחכמה]`).
            # 2) On orphan open (`[` / `(`), extend rightward up to 24 chars if a short parenthetical closes cleanly
            #    inside the same sub_segment; otherwise pick the witness-aligned side.
            span_slice = raw[new_cs:new_ce]
            for open_ch, close_ch in (("[", "]"), ("(", ")")):
                # Stack-based scan locates the true unmatched delimiter even when earlier balanced pairs exist.
                open_stack: list[int] = []
                unmatched_close_pos = -1
                for idx_ch, ch_s in enumerate(span_slice):
                    if ch_s == open_ch:
                        open_stack.append(idx_ch)
                    elif ch_s == close_ch:
                        if open_stack:
                            open_stack.pop()
                        elif unmatched_close_pos == -1:
                            unmatched_close_pos = idx_ch
                if unmatched_close_pos >= 0:
                    c_pos = unmatched_close_pos
                    cand_right_cs = min(new_ce, new_cs + c_pos + 1)
                    while cand_right_cs < new_ce and raw[cand_right_cs] in " ,.;:?!":
                        cand_right_cs += 1
                    left_frag = raw[new_cs : new_cs + c_pos].strip(" ,.;:?!")
                    right_frag = raw[cand_right_cs:new_ce].strip(" ,.;:?!")
                    look_back = raw[max(0, new_cs - 24) : new_cs]
                    opened_before = open_ch in look_back and close_ch not in look_back[look_back.rfind(open_ch) :]
                    right_hits = len(set(extract_content_words(right_frag)) & anc_stems)
                    left_hits = len(set(extract_content_words(left_frag)) & anc_stems)
                    if len(right_frag) >= 4 and (
                        right_hits > left_hits
                        or (
                            right_hits == left_hits and (c_pos < 8 or opened_before or len(right_frag) > len(left_frag))
                        )
                    ):
                        new_cs = cand_right_cs
                    elif len(left_frag) >= 4:
                        new_ce = new_cs + c_pos
                    elif len(right_frag) >= len(left_frag) and right_frag:
                        new_cs = cand_right_cs
                    elif left_frag:
                        new_ce = new_cs + c_pos
                    span_slice = raw[new_cs:new_ce]
                elif open_stack:
                    look_ahead = raw[new_ce : min(len(raw), new_ce + 24)]
                    close_rel = look_ahead.find(close_ch)
                    cand_ce = new_ce + close_rel + 1
                    if (
                        close_rel >= 0
                        and "\n" not in look_ahead[: close_rel + 1]
                        and open_ch not in look_ahead[:close_rel]
                        and _same_sub(new_cs, cand_ce)
                    ):
                        new_ce = cand_ce
                    else:
                        o_pos = open_stack[-1]
                        left_frag = span_slice[:o_pos].strip(" ,.;:?!")
                        cand_right_cs = min(new_ce, new_cs + o_pos + 1)
                        while cand_right_cs < new_ce and raw[cand_right_cs] in " ,.;:?!":
                            cand_right_cs += 1
                        right_frag = raw[cand_right_cs:new_ce].strip(" ,.;:?!")
                        if len(left_frag) >= 6 and (
                            len(set(extract_content_words(left_frag)) & anc_stems)
                            >= len(set(extract_content_words(right_frag)) & anc_stems)
                        ):
                            new_ce = new_cs + o_pos
                        elif len(right_frag) >= 6:
                            new_cs = cand_right_cs
                        elif len(left_frag) >= len(right_frag) and left_frag:
                            new_ce = new_cs + o_pos
                        elif right_frag:
                            new_cs = cand_right_cs
                    span_slice = raw[new_cs:new_ce]
            while new_ce > new_cs and raw[new_ce - 1] in ",.;:?! ":
                new_ce -= 1
            # Heal mid-word right-edge slices (e.g. from capped clause windows): extend to word boundary
            if (
                0 < new_ce < len(raw)
                and ("\u05d0" <= raw[new_ce - 1] <= "\u05ea")
                and ("\u05d0" <= raw[new_ce] <= "\u05ea")
            ):
                sub_cap = len(raw)
                if seg_subs:
                    for sb_m in seg_subs:
                        if int(sb_m["raw_start"]) <= new_cs < int(sb_m["raw_end"]):
                            sub_cap = int(sb_m["raw_end"])
                            break
                ext_ce = new_ce
                while ext_ce < sub_cap and not raw[ext_ce].isspace() and raw[ext_ce] not in ",.;:?!()[]":
                    ext_ce += 1
                if ext_ce <= sub_cap and ext_ce - new_ce <= 16:
                    new_ce = ext_ce

            # Chain-child sequential clipping (e.g. `הראש תבואתה לראש יוסף` -> `תבואתה לראש יוסף`)
            if is_chain_child and anc_idx == 0 and new_ce > new_cs:
                ch_mod = None
                try:
                    import citation_highlighter as ch  # type: ignore[import-not-found]

                    ch_mod = ch
                except ImportError:
                    ch_mod = None
                if ch_mod is not None:
                    al = ch_mod.aligned_anchor_bounds(raw[new_cs:new_ce], anc_ex)
                    if al is not None and al[0] > 0:
                        sub_toks = [(m.start(), m.end()) for m in re.finditer(r"\S+", raw[new_cs:new_ce])]
                        snapped = next((new_cs + ts for ts, te in sub_toks if te > al[0]), new_cs)
                        if new_ce - snapped >= 6:
                            new_cs = snapped

            # 3. Witness-verified 1-2 token left-edge polarity/quantifier/deictic recovery
            cit_mode = str(cit.get("citation_mode") or "direct_quote")
            ver_st = str((cit.get("verification") or {}).get("status") or "")
            if new_ce > new_cs and (
                cit_mode in ("direct_quote", "exact_quote", "paraphrase", "verified_paraphrase")
                or (cit_mode == "implicit_allusion" and ver_st in ("verified_exact", "exact_quote"))
            ):
                cur_cid = str(cit.get("citation_id") or "")
                cur_cat = str(cit.get("category") or "")
                cur_seg_idx = int(cit.get("seg_index") or 0)
                live_spans = _live_other_spans(cit, anc, cur_cid, cur_seg_idx)
                min_left_bound = 0
                max_right_bound = len(raw)
                if seg_subs:
                    for sb in seg_subs:
                        sb_s, sb_e = int(sb["raw_start"]), int(sb["raw_end"])
                        if sb_s <= new_cs and new_ce <= sb_e:
                            min_left_bound = max(min_left_bound, sb_s)
                            max_right_bound = min(max_right_bound, sb_e)
                            break
                for o_cs, o_ce, _o_cid, _o_cat in live_spans:
                    if o_ce <= new_cs:
                        min_left_bound = max(min_left_bound, o_ce)
                    elif o_cs <= cs and ce <= o_ce and (o_cs, o_ce) != (cs, ce):
                        min_left_bound = max(min_left_bound, o_cs)
                        max_right_bound = min(max_right_bound, o_ce)
                    elif o_cs < new_cs < o_ce < new_ce:
                        min_left_bound = max(min_left_bound, o_ce)

                rec_cs = recover_leading_witness_particles(
                    raw,
                    new_cs,
                    new_ce,
                    anc_ex,
                    min_cs=min_left_bound,
                    preloaded_stems=preloaded_particle_stems,
                )
                if rec_cs < new_cs and _same_sub(rec_cs, new_ce):
                    new_cs = rec_cs
                elif new_cs > min_left_bound:
                    # Contrapositive negation guard (`כל זמן שהי' יעקב אבינו קיים לא נסתם עיניהם ולבם של ישראל`):
                    # when `לא`/`אין` immediately precedes `new_cs` without appearing in the witness, include the
                    # contrapositive clause and downgrade `verified_exact` -> `verified_paraphrase`.
                    pre_neg_lo = max(min_left_bound, new_cs - 56)
                    pre_neg_slice = raw[pre_neg_lo:new_cs]
                    m_contra = re.search(
                        r"(?<![\u05d0-\u05ea])(?:(?P<temporal>[ובהשדכלמ]?כל\s+זמן\s+ש[^\s,.;:?!()]+(?:\s+[^\s,.;:?!()]+){1,3}\s+))?(?P<neg>לא|אין)\s+$",
                        strip_diacritics(pre_neg_slice),
                    )
                    if m_contra is not None and len(strip_diacritics(pre_neg_slice)) == len(pre_neg_slice):
                        cand_contra_cs = new_cs - len(m_contra.group(0))
                        if m_contra.group("temporal"):
                            temp_stems = {
                                _fold_mem_nun_stem(w)
                                for w in norm_search_text(m_contra.group("temporal"), expand_abbr=False).split()
                                if len(w) >= 3 and w not in STOPWORDS_HE and w not in ("זמן", "קיים", "שהי", "היה")
                            }
                            if not (temp_stems & anc_stems):
                                cand_contra_cs = new_cs - len(m_contra.group("neg")) - 1
                        while cand_contra_cs < new_cs and raw[cand_contra_cs].isspace():
                            cand_contra_cs += 1
                        while cand_contra_cs > min_left_bound and "\u05d0" <= raw[cand_contra_cs - 1] <= "\u05ea":
                            cand_contra_cs -= 1
                        is_whole_word_left = cand_contra_cs == 0 or not (
                            "\u05d0" <= raw[cand_contra_cs - 1] <= "\u05ea"
                        )
                        if (
                            is_whole_word_left
                            and cand_contra_cs >= min_left_bound
                            and _same_sub(cand_contra_cs, new_ce)
                        ):
                            new_cs = cand_contra_cs
                            if cit.get("citation_mode") in ("direct_quote", "exact_quote", "implicit_allusion"):
                                cit["citation_mode"] = "paraphrase"
                                cit_mode = "paraphrase"
                            if isinstance(cit.get("verification"), dict) and cit["verification"].get("status") in (
                                "verified_exact",
                                "exact_quote",
                            ):
                                cit["verification"]["status"] = "verified_paraphrase"

                # 4. Symmetric right-edge witness token continuation & swallowed dangling-tail trim
                child_ivs: list[tuple[int, int]] = []
                for o_cs, o_ce, _o_cid, o_cat in live_spans:
                    if new_cs < o_cs < new_ce < o_ce:
                        max_right_bound = min(max_right_bound, o_cs)
                    elif o_cs >= new_ce:
                        if o_cat == "tanach" and cur_cat != "tanach" and o_ce <= max_right_bound:
                            child_ivs.append((o_cs, o_ce))
                            continue
                        max_right_bound = min(max_right_bound, o_cs)
                        break
                rec_ce = recover_trailing_witness_tokens(
                    raw,
                    new_cs,
                    new_ce,
                    anc_ex,
                    max_ce=max_right_bound,
                    citation_mode=cit_mode,
                    child_spans=tuple(child_ivs),
                    preloaded_right_sets=preloaded_right_sets,
                )
                if rec_ce > new_ce and _same_sub(new_cs, rec_ce):
                    new_ce = rec_ce
                trim_ce = trim_trailing_dangling_anchor_tail(
                    raw,
                    new_cs,
                    new_ce,
                    anc_ex,
                    citation_mode=cit_mode,
                    preloaded_right_sets=preloaded_right_sets,
                )
                if trim_ce < new_ce and _same_sub(new_cs, trim_ce):
                    new_ce = trim_ce

                post_slice = raw[new_cs:new_ce]
                for o_ch_p, c_ch_p in (("[", "]"), ("(", ")")):
                    if post_slice.count(o_ch_p) != post_slice.count(c_ch_p):
                        p_stack: list[int] = []
                        unmatched_c = -1
                        for idx_p, ch_p in enumerate(post_slice):
                            if ch_p == o_ch_p:
                                p_stack.append(idx_p)
                            elif ch_p == c_ch_p:
                                if p_stack:
                                    p_stack.pop()
                                elif unmatched_c == -1:
                                    unmatched_c = idx_p
                        if unmatched_c >= 0 and unmatched_c < 14:
                            cand_p_cs = min(new_ce, new_cs + unmatched_c + 1)
                            while cand_p_cs < new_ce and raw[cand_p_cs] in " ,.;:?!":
                                cand_p_cs += 1
                            if new_ce - cand_p_cs >= 6:
                                new_cs = cand_p_cs
                                post_slice = raw[new_cs:new_ce]
                        elif p_stack and (len(post_slice) - p_stack[-1]) < 14:
                            cand_p_ce = new_cs + p_stack[-1]
                            while cand_p_ce > new_cs and raw[cand_p_ce - 1] in " ,.;:?!":
                                cand_p_ce -= 1
                            if cand_p_ce - new_cs >= 6:
                                new_ce = cand_p_ce
                                post_slice = raw[new_cs:new_ce]

            while new_cs > 0 and "\u05d0" <= raw[new_cs - 1] <= "\u05ea" and "\u05d0" <= raw[new_cs] <= "\u05ea":
                if not _same_sub(new_cs - 1, new_ce):
                    break
                new_cs -= 1
            while new_ce < len(raw) and "\u05d0" <= raw[new_ce - 1] <= "\u05ea" and "\u05d0" <= raw[new_ce] <= "\u05ea":
                if not _same_sub(new_cs, new_ce + 1):
                    break
                new_ce += 1

            if (new_cs, new_ce) != (cs, ce) and new_ce > new_cs:
                anc["char_start"] = new_cs
                anc["char_end"] = new_ce
                anc["exact_text"] = raw[new_cs:new_ce]
                if anc_idx == 0:
                    cit.pop("quote_spans", None)
                else:
                    anc.pop("quote_spans", None)
                changed = True

        # Re-coalesce any extra_anchors on the same citation that became overlapping after span refinement
        if cit.get("extra_anchors"):
            post_ancs = sorted(
                [dict(cit["source_anchor"])] + [dict(ea) for ea in (cit.get("extra_anchors") or [])],
                key=lambda a: (int(a["char_start"]), int(a["char_end"])),
            )
            merged_post: list[dict[str, Any]] = [post_ancs[0]]
            did_merge_post = False
            for nxt_p in post_ancs[1:]:
                prv_p = merged_post[-1]
                pcs, pce = int(prv_p["char_start"]), int(prv_p["char_end"])
                ncs, nce = int(nxt_p["char_start"]), int(nxt_p["char_end"])
                if ncs <= pce and _same_sub(pcs, max(pce, nce)):
                    prv_p["char_end"] = max(pce, nce)
                    prv_p["exact_text"] = raw[pcs : max(pce, nce)]
                    prv_p.pop("excerpt_he", None)
                    prv_p.pop("quote_spans", None)
                    did_merge_post = True
                else:
                    merged_post.append(nxt_p)
            if did_merge_post:
                p_i = max(
                    range(len(merged_post)),
                    key=lambda i: int(merged_post[i]["char_end"]) - int(merged_post[i]["char_start"]),
                )
                cit["source_anchor"] = {
                    "char_start": int(merged_post[p_i]["char_start"]),
                    "char_end": int(merged_post[p_i]["char_end"]),
                    "exact_text": str(merged_post[p_i]["exact_text"]),
                }
                rem_p = [b for j, b in enumerate(merged_post) if j != p_i]
                if rem_p:
                    cit["extra_anchors"] = rem_p
                else:
                    cit.pop("extra_anchors", None)
                cit.pop("quote_spans", None)
                changed = True

    # 5. Non-destructive laminar crossing reconciliation: eliminate any partial crossing overlaps (`a_cs < b_cs < a_ce < b_ce`)
    # while preserving whole-word boundaries and balanced brackets/parentheses.
    def _valid_laminar_slice(s_lo: int, s_hi: int) -> bool:
        if s_lo < 0 or s_hi <= s_lo or s_hi > len(raw) or not _same_sub(s_lo, s_hi):
            return False
        if s_lo > 0 and "\u05d0" <= raw[s_lo - 1] <= "\u05ea" and "\u05d0" <= raw[s_lo] <= "\u05ea":
            return False
        if s_hi < len(raw) and "\u05d0" <= raw[s_hi - 1] <= "\u05ea" and "\u05d0" <= raw[s_hi] <= "\u05ea":
            return False
        sub_s = raw[s_lo:s_hi]
        if len(sub_s.split()) < 2:
            return False
        return sub_s.count("(") == sub_s.count(")") and sub_s.count("[") == sub_s.count("]")

    seg_indices = [seg_index] if seg_index is not None else sorted({int(c.get("seg_index") or 0) for c in citations})
    for s_idx in seg_indices:
        for _pass in range(6):
            anc_entries: list[tuple[int, int, int, Any, Any]] = []
            for c_item in citations:
                if int(c_item.get("seg_index") or 0) != s_idx:
                    continue
                for a_i, a_obj in enumerate([c_item.get("source_anchor")] + list(c_item.get("extra_anchors") or [])):
                    if isinstance(a_obj, dict):
                        acs_i = int(a_obj.get("char_start") or 0)
                        ace_i = int(a_obj.get("char_end") or 0)
                        if 0 <= acs_i < ace_i <= len(raw):
                            anc_entries.append((acs_i, ace_i, a_i, a_obj, c_item))
            anc_entries.sort(key=lambda t: (t[0], -t[1]))
            fixed_crossing = False
            for i_a in range(len(anc_entries)):
                a_cs, a_ce, a_idx_i, a_obj, a_cit = anc_entries[i_a]
                for j_b in range(i_a + 1, len(anc_entries)):
                    b_cs, b_ce, b_idx_i, b_obj, b_cit = anc_entries[j_b]
                    if b_cs >= a_ce:
                        break
                    if a_cs < b_cs < a_ce < b_ce:
                        ov_len = a_ce - b_cs
                        len_a = a_ce - a_cs
                        len_b = b_ce - b_cs
                        cand_a_ce = b_cs
                        while cand_a_ce > a_cs and raw[cand_a_ce - 1] in " \t\n,.;:?!":
                            cand_a_ce -= 1
                        cand_b_ce = a_ce
                        while cand_b_ce > b_cs and raw[cand_b_ce - 1] in " \t\n,.;:?!":
                            cand_b_ce -= 1
                        cand_a_cs = b_cs
                        while cand_a_cs < a_ce and raw[cand_a_cs] in " \t\n,.;:?!":
                            cand_a_cs += 1
                        if ov_len < min(len_a, len_b) * 0.5 and _valid_laminar_slice(a_cs, cand_a_ce):
                            a_obj["char_end"] = cand_a_ce
                            a_obj["exact_text"] = raw[a_cs:cand_a_ce]
                            (a_cit if a_idx_i == 0 else a_obj).pop("quote_spans", None)
                        elif len_a >= len_b and _valid_laminar_slice(b_cs, cand_b_ce):
                            b_obj["char_end"] = cand_b_ce
                            b_obj["exact_text"] = raw[b_cs:cand_b_ce]
                            (b_cit if b_idx_i == 0 else b_obj).pop("quote_spans", None)
                        elif len_b > len_a and _valid_laminar_slice(cand_a_cs, a_ce):
                            a_obj["char_start"] = cand_a_cs
                            a_obj["exact_text"] = raw[cand_a_cs:a_ce]
                            (a_cit if a_idx_i == 0 else a_obj).pop("quote_spans", None)
                        elif _valid_laminar_slice(a_cs, b_ce):
                            a_obj["char_end"] = b_ce
                            a_obj["exact_text"] = raw[a_cs:b_ce]
                            (a_cit if a_idx_i == 0 else a_obj).pop("quote_spans", None)
                        else:
                            continue
                        changed = True
                        fixed_crossing = True
                        break
                if fixed_crossing:
                    break
            if not fixed_crossing:
                break

    return changed


_QUOTE_ONLY_OPENERS_RE = re.compile(
    r"^\s*(?:עוד\s+)?(?:אמרו|איתא|שנינו|תניא|תנן|דרשו)\s+(?:במדרש|בחז\"?ל|בגמרא|בבראשית\s+רבה|במדרש\s+רבה|בש\"?ס)"
    r"|^\s*(?:במדרש|בבראשית\s+רבה|במדרש\s+רבה)\s+(?:איתא|אמרו|אמר)"
)


_MIDRASH_RECENSION_PREFIXES: tuple[str, ...] = (
    "Midrash Tanchuma",
    "Tanchuma Buber",
    "Bereshit Rabbah",
    "Shemot Rabbah",
    "Vayikra Rabbah",
    "Bamidbar Rabbah",
    "Devarim Rabbah",
    "Yalkut Shimoni",
    "Pesikta Rabbati",
    "Pesikta DeRav Kahana",
    "Ein Yaakov",
)


def is_quote_only_parallel(
    target_excerpt_he: str,
    cited_excerpts_he: Sequence[str],
    *,
    target_ref: str = "",
    target_category: str = "",
) -> bool:
    """Return True when a parallel excerpt merely quotes or recenses an already-cited Midrash/Gemara."""
    if not target_excerpt_he or not cited_excerpts_he:
        return False
    t_norm = norm_search_text(expand_search_abbreviations(target_excerpt_he, include_aramaic=True))
    t_words = [w for w in t_norm.split() if len(w) >= 2 and w not in STOPWORDS_HE]
    if len(t_words) < 10:
        return False
    t_skels = [skeleton_vav_yod(w) for w in t_words]
    t_set = set(t_skels)
    has_quote_opener = bool(_QUOTE_ONLY_OPENERS_RE.search(norm_quotes(strip_diacritics(target_excerpt_he))))
    is_midrash_recension = target_category == "midrash_aggadah" or any(
        (target_ref or "").startswith(pref) for pref in _MIDRASH_RECENSION_PREFIXES
    )

    for cex in cited_excerpts_he:
        if not cex:
            continue
        c_norm = norm_search_text(expand_search_abbreviations(cex, include_aramaic=True))
        c_skels = {skeleton_vav_yod(w) for w in c_norm.split() if len(w) >= 2 and w not in STOPWORDS_HE}
        if len(c_skels) < 6:
            continue
        shared = t_set & c_skels
        overlap_ratio = len(shared) / max(1, len(t_set))
        novel_words = len(t_set - c_skels)
        if overlap_ratio >= 0.72 and novel_words <= 14:
            return True
        if has_quote_opener and overlap_ratio >= 0.55 and novel_words <= 22:
            return True
        if is_midrash_recension and overlap_ratio >= 0.55 and novel_words < 12:
            return True
    return False


_SUPERCOMMENTARY_REF_PREFIXES: tuple[str, ...] = (
    "Siftei Chakhamim",
    "Mizrachi",
    "Gur Aryeh",
    "Maskil LeDavid",
    "Be'er BaSadeh",
)


def check_parallel_thesis_relevance(
    parallel: Mapping[str, Any],
    mavo_core_yesod_he: str,
    *,
    maamar_id: str,
    store: Any,
) -> tuple[bool, str]:
    """Check if a parallel connects to the maamar's thesis (`core_yesod_he`) and isn't suppressed in `AdaptiveLearningStore`.

    Returns `(is_relevant, reason)`. Filters out anchor-only technical Rashi supercommentaries
    (e.g., `Siftei Chakhamim` on `Rashi on Genesis 46:29:3`) that share a Rashi anchor with zero
    conceptual overlap with the maamar's `core_yesod_he`.
    """
    sref = str(parallel.get("sefaria_ref") or "").strip()
    if sref and store is not None:
        if sref in store.get_active_set("parallel", "noisy_target_refs"):
            return False, "learned_noisy_target_ref"
        if maamar_id and f"{maamar_id}|{sref}" in store.get_active_set("parallel", "rejected_pairs"):
            return False, "learned_rejected_pair"

    from .works_registry import get_works_registry

    w_ent = get_works_registry().lookup_sefaria(sref) if sref else None
    is_supercomm = bool(w_ent and w_ent.is_supercommentary_of) or any(
        sref.startswith(p) for p in _SUPERCOMMENTARY_REF_PREFIXES
    )
    rel_type = str(parallel.get("relationship_type") or "")
    if not (is_supercomm or rel_type == "halachic_bridge"):
        return True, "ok"
    if not mavo_core_yesod_he:
        return True, "ok"

    yesod_norm = norm_search_text(expand_search_abbreviations(mavo_core_yesod_he, include_aramaic=True))
    yesod_stems = {
        skeleton_vav_yod(strip_proclitics(w, max_strip=1, min_stem_len=3))
        for w in yesod_norm.split()
        if len(w) >= 3 and w not in STOPWORDS_HE
    }
    if len(yesod_stems) < 4:
        return True, "ok"

    ver = parallel.get("verification") or {}
    par_summary = " ".join(
        str(x or "")
        for x in (
            parallel.get("footnote_he"),
            parallel.get("one_line_note_he"),
            ver.get("blind_target_thesis_he") if isinstance(ver, Mapping) else "",
        )
    )
    par_norm = norm_search_text(expand_search_abbreviations(par_summary, include_aramaic=True))
    par_stems = {
        skeleton_vav_yod(strip_proclitics(w, max_strip=1, min_stem_len=3))
        for w in par_norm.split()
        if len(w) >= 3 and w not in STOPWORDS_HE
    }
    if len(par_stems) >= 3 and not (yesod_stems & par_stems):
        return False, "anchor_only_supercommentary_detour"
    return True, "ok"


def compute_localized_ngram_jaccard(anchor_he: str, source_he: str) -> float:
    """Compute symmetric localized stem-window Jaccard overlap in `[0.0, 1.0]` so short anchors never falsely report `1.0`."""
    a_words = [
        _fold_mem_nun_stem(w)
        for w in norm_search_text(expand_search_abbreviations(anchor_he or "", include_aramaic=True)).split()
        if len(w) >= 2 and w not in STOPWORDS_HE
    ]
    s_words = [
        _fold_mem_nun_stem(w)
        for w in norm_search_text(expand_search_abbreviations(source_he or "", include_aramaic=True)).split()
        if len(w) >= 2 and w not in STOPWORDS_HE
    ]
    if not a_words or not s_words:
        return 0.0
    a_set = set(a_words)
    win_sz = min(len(s_words), max(len(a_words) + 2, 4))
    best = 0.0
    for idx in range(max(1, len(s_words) - win_sz + 1)):
        w_set = set(s_words[idx : idx + win_sz])
        union_n = len(a_set | w_set)
        if union_n > 0:
            best = max(best, len(a_set & w_set) / union_n)
    return round(min(1.0, best), 4)
