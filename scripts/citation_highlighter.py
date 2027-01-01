#!/usr/bin/env python3
"""Build-time quoted-phrase and verbal-diyuk span precomputation for Shem MiShmuel.

Computes verified character `[start, end]` spans into `canonical_excerpt_he` (and
`extra_anchors[].excerpt_he`) using:
  1. Deterministic maqaf-safe Rabbinic Hebrew Smith-Waterman alignment (`find_quoted_spans`)
     and upgraded prefix/morphology-aware verbal diyuk matching (`find_diyuk_span`).
  2. Verbatim substring overrides from `local_db/citation_highlight_overrides.json`
     (populated via one-wave `flash` subagent review for semantic paraphrases and
     hard non-verbatim diyuk notes), fingerprint-checked with `excerpt_sha256`.

CLI modes:
  python scripts/citation_highlighter.py --apply-corpus
  python scripts/citation_highlighter.py --prepare-llm-batches --run-dir local_db/runs/<run>
  python scripts/citation_highlighter.py --merge-llm-batches --run-dir local_db/runs/<run>
  python scripts/citation_highlighter.py --self-test
"""

from __future__ import annotations

from collections.abc import Sequence

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
from smlib.batching import pack_batches
from smlib.blind import gate
from smlib.hebrew_norm import (
    is_valid_proclitic_prefix,
    matches_with_proclitics,
    norm_quotes,
    strip_proclitic_prefix,
    strip_proclitics,
)
from smlib.hebrew_text import DIACRITICS_RE, strip_diacritics
from functools import lru_cache
from smlib.adaptive_patterns import (
    load_compiled_adaptive_regex_from_disk,
    load_effective_pattern_set_from_disk,
    record_pattern_feedback,
)
from smlib.io import atomic_write_json
from smlib.logging_utils import SkipCounter, get_logger, record_pipeline_issue

LOGGER = get_logger("citation_highlighter")

DATA_DIR = ROOT / "data"
MAAMARIM_DIR = DATA_DIR / "maamarim"
DEFAULT_OVERRIDES_PATH = ROOT / "local_db" / "citation_highlight_overrides.json"
DEFAULT_ISSUES_PATH = ROOT / "local_db" / "logs" / "pipeline_issues.jsonl"

DIACRITICS_PAT = DIACRITICS_RE.pattern
_TOKEN_RX = re.compile(r"[^\s\u05BE\u05C0\u05C3\u05C6,.;:!?()\[\]{}—–\-/\\*]+")
_PAREN_RX = re.compile(r"\([^()]{1,65}\)")
_NON_HEB_RX = re.compile(r"[^\u05D0-\u05EA]")
_HAS_HEB_RX = re.compile(r"[\u05D0-\u05EA]")
_SENT_BREAK_RX = re.compile(r"[.!?:׃]")
_HAS_QUOTE_RX = re.compile(r'["״׳\'\u05F3\u05F4]')
_TRAILING_APOC_RX = re.compile(r"['׳\u05F3]$")
_YHWH_QUOTED_RX = re.compile(r"^(?:[ובלכמשד]?[הד])$")
_ELOK_RX = re.compile(r"^([ובלכמשדה]?)אלק")
_VAV_YOD_RE = re.compile(r"[וי]")
_ROOT_PREFIX_RX = re.compile(r"^[איתנמ]")
_ROOT_SUFFIX_RX = re.compile(r"(?:ימ|ינ|ות|המ|הנ|כמ|כנ|הו|ה|ו|י|כ)$")
_FINAL_TRANS = str.maketrans({"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ"})

_DIYUK_QUOTE_CLEAN_RX = re.compile(r'["”״\'׳()\[\],.;:!?]+')


def _get_diyuk_lead_prefix_rx(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk(
        "diyuk_lead_prefixes",
        prefix_expr=r"^",
        suffix_expr=r"\s+",
        learning_path=learning_path,
    )


def _get_diyuk_tail_split_rx(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk(
        "diyuk_tail_split_cues",
        prefix_expr=r"\s+",
        suffix_expr=r"(?:\s+|$)",
        learning_path=learning_path,
    )


_DIYUK_LEAD_PREFIX_RX = _get_diyuk_lead_prefix_rx()
_DIYUK_TAIL_SPLIT_RX = _get_diyuk_tail_split_rx()
_DIYUK_TRAILING_META: frozenset[str] = load_effective_pattern_set_from_disk("diyuk_trailing_meta")
_DIYUK_SINGLE_SKIP: frozenset[str] = load_effective_pattern_set_from_disk("diyuk_single_skip")

CONTENT_ABBR: dict[str, tuple[str, ...]] = {
    "הקבה": ("הקדוש", "ברוך", "הוא"),
    "קבה": ("קדוש", "ברוך", "הוא"),
    "דא": ("דבר", "אחר"),
    "יצט": ("יצר", "טוב"),
    "יצהר": ("יצר", "הרע"),
    "ויצהר": ("ויצר", "הרע"),
    "עוהז": ("עולם", "הזה"),
    "עהז": ("עולם", "הזה"),
    "עוהב": ("עולם", "הבא"),
    "עהב": ("עולם", "הבא"),
    "ביהמק": ("בית", "המקדש"),
    "אוהע": ("אומות", "העולם"),
    "יוהכ": ("יום", "הכפורים"),
    "יוהכפ": ("יום", "הכפורים"),
    "תח": ("תלמידי", "חכמים"),
    "אר": ("אמר", "רבי"),
    "בא": ("ברוך", "אתה"),
    "באי": ("ברוך", "אתה", "יהוה"),
    "עז": ("עבודה", "זרה"),
    "כהג": ("כהן", "גדול"),
    "בני": ("בני", "ישראל"),
    "שהש": ("שיר", "השירים"),
}

# Ambiguous short/Aramaic stems whose prefixed forms collide with Hebrew content roots
# (`מאמר`, `שמן`, `מלא`, `בעל`, `שאל`, `בכי`, `שדי`) — constrained away from full 0-3 proclitics:
_AMBIGUOUS_FULL_PROCLITIC_EXCLUSIONS = frozenset(
    {
        "אין",
        "אמר",
        "ד",
        "דא",
        "די",
        "הא",
        "הכי",
        "ידי",
        "כאשר",
        "כד",
        "לא",
        "להו",
        "ליה",
        "מאי",
        "מניה",
        "מפני",
        "פי",
        "פני",
    }
)
_VAV_SHIN_ELIGIBLE_STEMS = frozenset(
    {"לא", "אין", "כי", "גם", "כל", "עם", "זה", "זו", "הם", "הן", "כן", "מה", "מי", "יש", "אם", "רק", "אמר"}
)
_VAV_ONLY_ELIGIBLE_STEMS = frozenset({"את", "של", "על", "אל", "מן", "לו", "לי", "לה", "בו", "בה", "או", "כך", "עד"})


@lru_cache(maxsize=32)
def _derive_proclitic_tiers(
    active_tokens: frozenset[str],
    allow_vav_only: bool,
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    safe_full = frozenset(t for t in active_tokens if len(t) >= 3 and t not in _AMBIGUOUS_FULL_PROCLITIC_EXCLUSIONS)
    vav_shin = frozenset(t for t in active_tokens if t in _VAV_SHIN_ELIGIBLE_STEMS)
    vav_only = frozenset(t for t in active_tokens if t in _VAV_ONLY_ELIGIBLE_STEMS) if allow_vav_only else frozenset()
    return safe_full, vav_shin, vav_only


def _get_drop_abbr(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("citation_highlight_drop_abbr", learning_path=learning_path)


def _get_stop_words(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("citation_highlight_stop_words", learning_path=learning_path)


def _get_trailing_dangling(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("citation_highlight_trailing_dangling", learning_path=learning_path)


def _get_leading_meta(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("citation_highlight_leading_meta", learning_path=learning_path)


DROP_ABBR: frozenset[str] = _get_drop_abbr()
STOP_WORDS: frozenset[str] = _get_stop_words()
TRAILING_DANGLING: frozenset[str] = _get_trailing_dangling()
LEADING_META: frozenset[str] = _get_leading_meta()


def _is_stop_word(letters: str, *, stop_words: frozenset[str] | None = None) -> bool:
    if not letters:
        return False
    eff_sw = _get_stop_words() if stop_words is None else stop_words
    if letters in eff_sw:
        return True
    safe_stems, vs_stems, v_stems = _derive_proclitic_tiers(eff_sw, True)
    if safe_stems and matches_with_proclitics(letters, safe_stems):
        return True
    hit_vs = strip_proclitic_prefix(letters, vs_stems, allow_leading_he_drop=False)
    if hit_vs is not None and hit_vs[0] in ("ו", "ש", "וש", "ד", "וד"):
        return True
    hit_v = strip_proclitic_prefix(letters, v_stems, allow_leading_he_drop=False)
    if hit_v is not None and hit_v[0] == "ו":
        return True
    prep_targets = tuple(t for t in ("פני", "ידי", "הם", "הן") if t in eff_sw)
    hit_prep = strip_proclitic_prefix(letters, prep_targets, allow_leading_he_drop=False) if prep_targets else None
    if hit_prep is not None and hit_prep[0] in ("ב", "ל", "מ", "וב", "ול", "ומ"):
        return True
    return letters == "לאמר" and "אמר" in eff_sw


def _is_trailing_dangling(letters: str, *, trailing_dangling: frozenset[str] | None = None) -> bool:
    if not letters:
        return False
    eff_td = _get_trailing_dangling() if trailing_dangling is None else trailing_dangling
    if letters in eff_td:
        return True
    safe_stems, vs_stems, v_stems = _derive_proclitic_tiers(eff_td, True)
    if safe_stems and matches_with_proclitics(letters, safe_stems):
        return True
    hit_vs = strip_proclitic_prefix(letters, vs_stems, allow_leading_he_drop=False)
    if hit_vs is not None and hit_vs[0] in ("ו", "ש", "וש", "ד", "וד"):
        return True
    hit_v = strip_proclitic_prefix(letters, v_stems, allow_leading_he_drop=False)
    if hit_v is not None and hit_v[0] == "ו":
        return True
    prep_targets = tuple(t for t in ("פני", "ידי") if t in eff_td)
    hit_prep = strip_proclitic_prefix(letters, prep_targets, allow_leading_he_drop=False) if prep_targets else None
    return hit_prep is not None and hit_prep[0] in ("ב", "ל", "מ", "וב", "ול", "ומ")


def _is_leading_meta(letters: str, *, leading_meta: frozenset[str] | None = None) -> bool:
    if not letters:
        return False
    eff_lm = _get_leading_meta() if leading_meta is None else leading_meta
    if letters in eff_lm:
        return True
    safe_stems, vs_stems, _ = _derive_proclitic_tiers(eff_lm, False)
    if safe_stems and matches_with_proclitics(letters, safe_stems):
        return True
    hit_vs = strip_proclitic_prefix(letters, vs_stems, allow_leading_he_drop=False)
    return hit_vs is not None and hit_vs[0] in ("ו", "ש", "וש", "ד", "וד")


PHONETIC_PAIRS = frozenset(
    {
        "אע",
        "עא",
        "סש",
        "שס",
        "טת",
        "תט",
        "כק",
        "קכ",
        "הא",
        "אה",
        "חכ",
        "כח",
    }
)

NON_ARTICLE_H3 = frozenset({"הוא", "היא", "היה", "הנה", "הוי", "הרי", "הדא"})


@dataclass(frozen=True)
class HighlightConfig:
    """Frozen alignment, filtering, and coverage-gating thresholds."""

    min_excerpt_words: int = 12
    max_coverage_ratio: float = 0.80
    min_unhighlighted_words: int = 5
    max_spans: int = 3
    merge_gap_words: int = 2
    primary_min_score: float = 4.8
    primary_short_score: float = 3.7
    secondary_min_score: float = 5.6
    primary_min_density: float = 0.45
    secondary_min_density: float = 0.50
    gap_anchor: float = -1.7
    gap_excerpt: float = -1.4
    gap_paren: float = -0.05
    sentence_break_penalty: float = -0.6
    max_override_coverage: float = 0.80
    min_override_unhighlighted: int = 5


DEFAULT_CONFIG = HighlightConfig()


@dataclass(frozen=True)
class _HebToken:
    letters: str
    fin: str
    skel: str
    stems: tuple[str, ...]
    is_stop: bool
    trailing_apoc: bool
    raw: str
    start: int
    end: int
    in_paren: bool
    has_sentence_break: bool


def _to_skel(fin: str) -> str:
    if len(fin) >= 3:
        return fin[0] + _VAV_YOD_RE.sub("", fin[1:-1]) + fin[-1]
    return fin


def _strip_proclitics(fin: str) -> tuple[str, ...]:
    out: list[str] = [_to_skel(fin)]
    if len(fin) == 3 and fin[0] == "ה" and fin not in NON_ARTICLE_H3:
        s1 = fin[1:]
        if s1 not in _get_stop_words():
            out.append(s1)
    if len(fin) >= 4 and is_valid_proclitic_prefix(fin[0]):
        s1 = _to_skel(fin[1:])
        if len(s1) >= 3:
            out.append(s1)
    if len(fin) >= 5 and is_valid_proclitic_prefix(fin[:2]):
        s2 = _to_skel(fin[2:])
        if len(s2) >= 3:
            out.append(s2)
    return tuple(out)


def _norm_hebrew_word(
    raw: str,
    *,
    start: int = 0,
    end: int = 0,
    in_paren: bool = False,
    has_sentence_break: bool = False,
) -> _HebToken:
    s = strip_diacritics(raw)
    has_quote = bool(_HAS_QUOTE_RX.search(s))
    trailing_apoc = bool(_TRAILING_APOC_RX.search(s))
    letters = _NON_HEB_RX.sub("", s)
    if not letters:
        return _HebToken("", "", "", (), False, False, raw, start, end, in_paren, has_sentence_break)
    if letters in ("יהוה", "יי") or (has_quote and _YHWH_QUOTED_RX.match(letters)):
        return _HebToken("יהוה", "יהוה", "YHWH", ("YHWH",), False, False, raw, start, end, in_paren, has_sentence_break)
    l_norm = _ELOK_RX.sub(r"\1אלה", letters)
    fin = l_norm.translate(_FINAL_TRANS)
    skel = _to_skel(fin)
    stems = _strip_proclitics(fin)
    is_stop = _is_stop_word(l_norm)
    return _HebToken(l_norm, fin, skel, stems, is_stop, trailing_apoc, raw, start, end, in_paren, has_sentence_break)


def _norm_end(x: str) -> str:
    if x.endswith("תא"):
        x = x[:-2] + "ה"
    elif x.endswith("א"):
        x = x[:-1] + "ה"
    if x.endswith("נ"):
        x = x[:-1] + "מ"
    return x


def _edit_dist1_info(a: str, b: str) -> tuple[int, str]:
    if a == b:
        return (0, "")
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return (2, "")
    if la == lb:
        diffs = 0
        pair = ""
        for ca, cb in zip(a, b, strict=True):
            if ca != cb:
                diffs += 1
                pair = ca + cb
                if diffs > 1:
                    return (2, "")
        return (diffs, pair)
    i = j = diffs = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return (2, "")
            if la > lb:
                i += 1
            else:
                j += 1
    if i < la or j < lb:
        diffs += 1
    return (diffs, "")


def _word_sim(a: _HebToken, b: _HebToken) -> tuple[float, bool]:
    if not a.skel or not b.skel:
        return (-2.0, False)
    if a.skel == "YHWH" and b.skel == "YHWH":
        return (2.4, True)
    if a.letters == b.letters:
        return (1.4 if a.is_stop else 3.2, not a.is_stop)
    if a.skel == b.skel:
        return (1.2 if a.is_stop else 2.8, not a.is_stop)
    if len(a.skel) >= 3 and _norm_end(a.skel) == _norm_end(b.skel):
        return (1.0 if a.is_stop else 2.5, not a.is_stop)
    if a.trailing_apoc and len(a.fin) >= 3 and b.fin.startswith(a.fin):
        return (2.5, True)
    if b.trailing_apoc and len(b.fin) >= 3 and a.fin.startswith(b.fin):
        return (2.5, True)

    a_p = a.stems
    b_p = b.stems
    for ap in a_p:
        for bp in b_p:
            if len(ap) >= 2 and len(bp) >= 2:
                if ap == bp:
                    is_st = ap in _get_stop_words()
                    return (0.9 if is_st else 2.4, (not is_st) and len(ap) >= 3)
                if len(ap) >= 3 and _norm_end(ap) == _norm_end(bp):
                    return (2.1, True)

    a_stem = a_p[-1]
    b_stem = b_p[-1]
    if len(a_stem) >= 3 and len(b_stem) >= 3:
        dist, pair = _edit_dist1_info(a_stem, b_stem)
        if dist == 1:
            if min(len(a_stem), len(b_stem)) >= 5:
                return (1.8, True)
            if len(a_stem) == len(b_stem) and len(a_stem) >= 4 and a_stem[0] == b_stem[0] and a_stem[-1] == b_stem[-1]:
                return (1.8, True)
            if (
                len(a_stem) == 3
                and len(b_stem) == 3
                and a_stem[0] == b_stem[0]
                and a_stem[2] == b_stem[2]
                and pair in PHONETIC_PAIRS
            ):
                return (1.7, True)

    for ap in a_p:
        for bp in b_p:
            if len(ap) >= 3 and len(bp) >= 3:
                s1 = _ROOT_SUFFIX_RX.sub("", _ROOT_PREFIX_RX.sub("", ap))
                s2 = _ROOT_SUFFIX_RX.sub("", _ROOT_PREFIX_RX.sub("", bp))
                if len(s1) >= 3 and s1 == s2:
                    return (1.5, False)

    return (-2.0, False)


def expand_anchor_rashei_tevos(
    anchor_text: str,
    seg_rashei_tevos: list[dict[str, Any]] | None = None,
    anchor_start: int = 0,
    anchor_end: int = 0,
) -> str:
    """Expand segment-level `rashei_tevos` occurring strictly inside `[anchor_start, anchor_end]`."""
    src = str(anchor_text or "")
    if seg_rashei_tevos and anchor_end > anchor_start:
        inside = [
            r
            for r in seg_rashei_tevos
            if r
            and isinstance(r.get("char_start"), int)
            and isinstance(r.get("char_end"), int)
            and r["char_start"] >= anchor_start
            and r["char_end"] <= anchor_end
            and r.get("expanded_he")
        ]
        inside.sort(key=lambda r: r["char_start"], reverse=True)
        for r in inside:
            rel_s = r["char_start"] - anchor_start
            rel_e = r["char_end"] - anchor_start
            if 0 <= rel_s < rel_e <= len(src):
                src = f"{src[:rel_s]} {r['expanded_he']} {src[rel_e:]}"
    return src


def _tokenize(
    text: str,
    *,
    seg_rashei_tevos: list[dict[str, Any]] | None = None,
    anchor_start: int = 0,
    anchor_end: int = 0,
    track_parens: bool = False,
) -> list[_HebToken]:
    src = expand_anchor_rashei_tevos(text, seg_rashei_tevos, anchor_start, anchor_end)
    paren_ranges: list[tuple[int, int]] = (
        [(pm.start(), pm.end()) for pm in _PAREN_RX.finditer(src)] if track_parens else []
    )

    def _in_paren(idx: int) -> bool:
        return any(s <= idx < e for s, e in paren_ranges)

    tokens: list[_HebToken] = []
    prev_end = 0
    for m in _TOKEN_RX.finditer(src):
        raw = m.group(0)
        start, end = m.start(), m.end()
        between = src[prev_end:start]
        has_sent_break = bool(_SENT_BREAK_RX.search(between))
        prev_end = end
        bare = _NON_HEB_RX.sub("", strip_diacritics(raw))
        if not bare:
            continue
        in_paren = _in_paren(start)
        has_q = bool(_HAS_QUOTE_RX.search(raw))
        if has_q and bare in _get_drop_abbr():
            continue
        if has_q and bare in CONTENT_ABBR:
            tokens.extend(
                _norm_hebrew_word(w, start=start, end=end, in_paren=in_paren, has_sentence_break=has_sent_break)
                for w in CONTENT_ABBR[bare]
            )
            continue
        if has_q and bare == "הי":
            tokens.append(
                _norm_hebrew_word("היה", start=start, end=end, in_paren=in_paren, has_sentence_break=has_sent_break)
            )
            continue
        if has_q and bare == "יהי":
            tokens.append(
                _norm_hebrew_word("יהיה", start=start, end=end, in_paren=in_paren, has_sentence_break=has_sent_break)
            )
            continue
        tokens.append(
            _norm_hebrew_word(raw, start=start, end=end, in_paren=in_paren, has_sentence_break=has_sent_break)
        )
    return tokens


def _align_once(
    an_toks: list[_HebToken],
    ex_toks: list[_HebToken],
    used_an: list[bool],
    used_ex: list[bool],
    sim_matrix: list[list[tuple[float, bool]]],
    cfg: HighlightConfig,
) -> dict[str, Any] | None:
    m = len(an_toks)
    n = len(ex_toks)
    h_mat = [[0.0] * (n + 1) for _ in range(m + 1)]
    b_mat = [[0] * (n + 1) for _ in range(m + 1)]
    best_score = 0.0
    best_i = 0
    best_j = 0
    gap_an = cfg.gap_anchor
    gap_ex = cfg.gap_excerpt
    gap_par = cfg.gap_paren
    brk_pen = cfg.sentence_break_penalty

    for i in range(1, m + 1):
        if used_an[i - 1]:
            continue
        h_prev = h_mat[i - 1]
        h_curr = h_mat[i]
        b_curr = b_mat[i]
        sim_row = sim_matrix[i - 1]
        for j in range(1, n + 1):
            if used_ex[j - 1]:
                continue
            ex_t = ex_toks[j - 1]
            sim_score = -2.0 if ex_t.in_paren else sim_row[j - 1][0]
            bp = brk_pen if ex_t.has_sentence_break else 0.0
            diag = h_prev[j - 1] + sim_score
            up_base = h_prev[j]
            up = up_base + gap_an + (bp if up_base > 0.0 else 0.0)
            left_base = h_curr[j - 1]
            left = left_base + (gap_par if ex_t.in_paren else gap_ex + (bp if left_base > 0.0 else 0.0))

            val = 0.0
            direction = 0
            if diag > val:
                val = diag
                direction = 1
            if up > val:
                val = up
                direction = 2
            if left > val:
                val = left
                direction = 3
            h_curr[j] = val
            b_curr[j] = direction
            if val > best_score:
                best_score = val
                best_i = i
                best_j = j

    if best_score < 3.6:
        return None

    i, j = best_i, best_j
    pairs: list[tuple[int, int, float, bool]] = []
    while i > 0 and j > 0 and h_mat[i][j] > 0.0:
        direction = b_mat[i][j]
        if direction == 1:
            ex_t = ex_toks[j - 1]
            sim_score, is_strong = (-2.0, False) if ex_t.in_paren else sim_matrix[i - 1][j - 1]
            if sim_score > 0.0:
                pairs.append((i - 1, j - 1, sim_score, is_strong))
            i -= 1
            j -= 1
        elif direction == 2:
            i -= 1
        elif direction == 3:
            j -= 1
        else:
            break

    pairs.reverse()
    while len(pairs) > 1 and _is_trailing_dangling(ex_toks[pairs[-1][1]].letters):
        pairs.pop()
    while len(pairs) > 1 and _is_leading_meta(ex_toks[pairs[0][1]].letters) and ex_toks[pairs[0][1]].is_stop:
        if len(an_toks) > len(pairs) + 1:
            pairs.pop(0)
        else:
            break
    if len(pairs) < 2:
        return None

    ex_first = pairs[0][1]
    ex_last = pairs[-1][1]
    an_first = pairs[0][0]
    an_last = pairs[-1][0]
    strong_matches = sum(1 for p in pairs if p[3])
    pair_score_sum = sum(p[2] for p in pairs)
    span_words = sum(1 for k in range(ex_first, ex_last + 1) if not ex_toks[k].in_paren)
    matched_words = len(pairs)
    density = matched_words / max(1, span_words)
    eff_score = min(best_score, pair_score_sum)
    return {
        "ex_first": ex_first,
        "ex_last": ex_last,
        "an_first": an_first,
        "an_last": an_last,
        "matched_words": matched_words,
        "strong_matches": strong_matches,
        "span_words": span_words,
        "density": density,
        "score": eff_score,
    }


def _count_non_paren_words(text: str) -> int:
    stripped = _PAREN_RX.sub(" ", text)
    return sum(1 for m in _TOKEN_RX.finditer(stripped) if _HAS_HEB_RX.search(m.group(0)))


def _count_non_paren_words_in_span(text: str, start: int, end: int) -> int:
    paren_ranges = [(pm.start(), pm.end()) for pm in _PAREN_RX.finditer(text)]
    cnt = 0
    for m in _TOKEN_RX.finditer(text):
        if m.start() >= start and m.end() <= end and _HAS_HEB_RX.search(m.group(0)):
            if not any(ps <= m.start() < pe for ps, pe in paren_ranges):
                cnt += 1
    return cnt


_LEFT_EDGE_CACHE: dict[Path, tuple[int, int, frozenset[str]]] = {}
_RIGHT_EDGE_CACHE: dict[Path, tuple[int, int, frozenset[str]]] = {}
_EDGE_STOP_PUNCT_RE = re.compile(r"[.?!:;,\n]")
_EDGE_WORD_RX = re.compile(rf"[\u05D0-\u05EA{DIACRITICS_RE.pattern[1:-1]}\"׳״'-]+")


def _get_diyuk_source_cue_stems(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("diyuk_source_cue_stems", learning_path=learning_path)


_DIYUK_SOURCE_CUE_STEMS: frozenset[str] = _get_diyuk_source_cue_stems()


def _resolve_left_edge_particles(learning_path: Path | None = None) -> frozenset[str]:
    eff_path = Path(learning_path) if learning_path is not None else DEFAULT_LEARNING_PATH
    if not eff_path.is_file():
        return AdaptiveLearningStore.load(eff_path).get_learned_left_edge_particles()
    try:
        st = eff_path.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return AdaptiveLearningStore.load(eff_path).get_learned_left_edge_particles()
    cached = _LEFT_EDGE_CACHE.get(eff_path)
    if cached is not None and cached[:2] == sig:
        return cached[2]
    particles = AdaptiveLearningStore.load(eff_path).get_learned_left_edge_particles()
    _LEFT_EDGE_CACHE[eff_path] = (sig[0], sig[1], particles)
    return particles


def _resolve_right_edge_particles(learning_path: Path | None = None) -> frozenset[str]:
    eff_path = Path(learning_path) if learning_path is not None else DEFAULT_LEARNING_PATH
    seed_set = load_effective_pattern_set_from_disk("quote_right_edge_particle_stems_he", learning_path=learning_path)
    if not eff_path.is_file():
        store = AdaptiveLearningStore.load(eff_path)
        return frozenset(
            (seed_set | store.get_learned_right_edge_particles())
            - store.get_active_set("span_alignment", "suppressed_right_edge_particles")
        )
    try:
        st = eff_path.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        store = AdaptiveLearningStore.load(eff_path)
        return frozenset(
            (seed_set | store.get_learned_right_edge_particles())
            - store.get_active_set("span_alignment", "suppressed_right_edge_particles")
        )
    cached = _RIGHT_EDGE_CACHE.get(eff_path)
    if cached is not None and cached[:2] == sig:
        return cached[2]
    store = AdaptiveLearningStore.load(eff_path)
    particles = frozenset(
        (seed_set | store.get_learned_right_edge_particles())
        - store.get_active_set("span_alignment", "suppressed_right_edge_particles")
    )
    _RIGHT_EDGE_CACHE[eff_path] = (sig[0], sig[1], particles)
    return particles


def _next_token_span(text: str, pos: int) -> tuple[int, int, str] | None:
    """Return `(start, end, token)` of the Hebrew token immediately right of `pos` without crossing clause punct."""
    n = len(text)
    i = pos
    while i < n and (text[i].isspace() or text[i] in "«»\"'״׳–—-־"):
        if _EDGE_STOP_PUNCT_RE.match(text[i]):
            return None
        i += 1
    if i >= n or _EDGE_STOP_PUNCT_RE.match(text[i]) or text[i] in "()[]":
        return None
    start = i
    while i < n and not text[i].isspace() and text[i] not in "«»–—-־()[].,;:?!":
        i += 1
    end = i
    while end > start and text[end - 1] in '"”':
        # Keep internal acronym gershayim, strip outer closing quote
        end -= 1
    return (start, end, text[start:end]) if start < end else None


def _prev_token_span(text: str, pos: int) -> tuple[int, int, str] | None:
    """Return `(start, end, token)` of the Hebrew token immediately left of `pos` without crossing clause punct."""
    i = pos - 1
    while i >= 0 and (text[i].isspace() or text[i] in "«»\"'״׳–—-־()[]"):
        if _EDGE_STOP_PUNCT_RE.match(text[i]):
            return None
        i -= 1
    if i < 0 or _EDGE_STOP_PUNCT_RE.match(text[i]):
        return None
    end = i + 1
    while i >= 0 and not text[i].isspace() and text[i] not in "«»–—-־()[].,;:?!":
        i -= 1
    start = i + 1
    return (start, end, text[start:end]) if start < end else None


def _extend_span_for_leading_edge_particle(
    excerpt: str,
    span_start: int,
    span_end: int,
    anchor_text: str,
    *,
    seg_raw: str = "",
    anchor_char_start: int = -1,
    left_edge_particles: frozenset[str],
) -> tuple[int, int]:
    """Magnetically extend `span_start` leftward when an adaptive-learned polarity/edge particle was clipped."""
    if not left_edge_particles or span_start <= 0:
        return (span_start, span_end)
    prev_info = _prev_token_span(excerpt, span_start)
    if prev_info is None:
        return (span_start, span_end)
    p_start, _p_end, p_tok = prev_info
    p_clean = norm_quotes(strip_diacritics(p_tok)).strip(".,;:?!()[]\"'״׳–—-")
    if not p_clean or not _HAS_HEB_RX.search(p_clean):
        return (span_start, span_end)
    if not matches_with_proclitics(p_clean, left_edge_particles):
        return (span_start, span_end)

    # Confirm the particle appears in anchor_text OR within 2 Hebrew words left of anchor_char_start in seg_raw
    left_raw_words: list[str] = []
    if seg_raw and anchor_char_start > 0:
        left_raw_words = [
            norm_quotes(strip_diacritics(m.group(0))).strip(".,;:?!()[]\"'״׳–—-")
            for m in _EDGE_WORD_RX.finditer(seg_raw[:anchor_char_start])
        ][-2:]
    anc_words = [
        norm_quotes(strip_diacritics(m.group(0))).strip(".,;:?!()[]\"'״׳–—-")
        for m in _EDGE_WORD_RX.finditer(anchor_text or "")
    ]
    evidence_words = [w for w in (left_raw_words + anc_words) if w]
    p_stem = p_clean if p_clean in left_edge_particles else strip_proclitics(p_clean, max_strip=1, min_stem_len=2)
    # Prefer the longest matching stem present in left_edge_particles (e.g. 'בלי' over 'לי')
    if p_stem not in left_edge_particles:
        for cand_stem in sorted(left_edge_particles, key=len, reverse=True):
            if matches_with_proclitics(p_clean, (cand_stem,)):
                p_stem = cand_stem
                break
    neg_family = frozenset({"לא", "אין", "אינו", "אינה", "אינם", "אינן", "אי", "בלי", "מבלי", "לבלתי", "לית"})
    is_neg_particle = matches_with_proclitics(p_clean, ("לא", "אין", "בלי", "לית"))
    matched = any(matches_with_proclitics(ew, (p_stem,)) for ew in evidence_words)
    if not matched and is_neg_particle:
        matched = any(ew in neg_family or matches_with_proclitics(ew, neg_family) for ew in evidence_words)
        if not matched:
            span_plain_words = strip_diacritics(excerpt[span_start:span_end]).split()[:6]
            has_restrictive_correlative = any(w.strip(".,;:?!()[]\"'״׳") in ("אלא", "רק") for w in span_plain_words)
            if has_restrictive_correlative:
                matched = True
            elif matches_with_proclitics(p_clean, ("לא", "אין")):
                return (-1, -1)
    if not matched:
        return (span_start, span_end)

    new_start = p_start
    # If the word immediately before a proclitic negation (e.g. 'כיון' before 'שלא') is also in evidence, include it
    prev2 = _prev_token_span(excerpt, new_start)
    if prev2 is not None:
        p2_start, _p2_end, p2_tok = prev2
        p2_clean = norm_quotes(strip_diacritics(p2_tok)).strip(".,;:?!()[]\"'״׳–—-")
        if p2_clean and p2_clean in ("כיון", "כיוון", "מאחר", "הואיל", "מפני"):
            if any(matches_with_proclitics(ew, (p2_clean,)) for ew in evidence_words):
                new_start = p2_start
    return (new_start, span_end)


def _right_token_matches_anchor_word(ex_tok_raw: str, an_tok_raw: str) -> bool:
    from smlib.hebrew_norm import (
        expand_divine_name,
        expand_piotrkow_contractions,
        expand_search_abbreviations,
        fold_final_letters,
        norm_search_text,
        skeleton_vav_yod,
    )

    def _forms(s: str) -> set[str]:
        out: set[str] = set()
        for v in (
            expand_divine_name(expand_piotrkow_contractions(s)),
            expand_search_abbreviations(expand_divine_name(expand_piotrkow_contractions(s)), include_aramaic=True),
        ):
            ws = [fold_final_letters(skeleton_vav_yod(w)) for w in norm_search_text(v, expand_abbr=False).split() if w]
            if ws:
                joined = " ".join(ws)
                out.add(joined)
                if len(ws) == 1:
                    w0 = ws[0]
                    if w0 in ("יהוה", "אדני", "יהו", "אדנ"):
                        out.update({"יהוה", "אדני"})
                    if len(w0) >= 3 and w0[0] in ("ו", "ה"):
                        out.add(w0[1:])
        return out

    ef = _forms(ex_tok_raw)
    af = _forms(an_tok_raw)
    return bool(ef and af and (ef & af))


def _extend_span_for_trailing_edge_particle(
    excerpt: str,
    span_start: int,
    span_end: int,
    anchor_text: str,
    *,
    max_end: int | None = None,
    right_edge_particles: frozenset[str],
    unconsumed_anchor_tail: Sequence[str] | None = None,
) -> tuple[int, int]:
    """Magnetically extend `span_end` rightward by 1..2 anchor-attested trailing particles/clitics/short words."""
    limit_end = len(excerpt) if max_end is None else min(len(excerpt), max_end)
    if span_end >= limit_end or not anchor_text:
        return (span_start, span_end)
    if unconsumed_anchor_tail is not None:
        anc_tail = [
            norm_quotes(strip_diacritics(w)).strip(".,;:?!()[]–—-")
            for w in unconsumed_anchor_tail
            if w and norm_quotes(strip_diacritics(w)).strip(".,;:?!()[]–—-") not in ("וגו'", "וגו׳", "וכו'", "וכו׳")
        ][:2]
        if not anc_tail:
            return (span_start, span_end)
    else:
        anc_raw_toks = [
            norm_quotes(strip_diacritics(m.group(0))).strip(".,;:?!()[]–—-")
            for m in _EDGE_WORD_RX.finditer(anchor_text)
        ]
        anc_tail = [w for w in anc_raw_toks if w and w not in ("וגו'", "וגו׳", "וכו'", "וכו׳")][-3:]
        if not anc_tail:
            return (span_start, span_end)

    skip_meta = frozenset({"וגו'", "וגו׳", "וכו'", "וכו׳", "פי'", "פירש", "כלומר", 'עכ"ל', 'עכ"ד'})
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk

    dangling_right = {
        norm_quotes(t) for t in load_effective_pattern_set_from_disk("quote_right_edge_dangling_tails_he")
    } | {"ואין", "אין", "ולא", "לא", "כי", "עד", "אלא", "כמו", "כשם"}
    ext_ends: list[tuple[str, int]] = []
    cur_end = span_end
    for _step in range(2):
        nxt_info = _next_token_span(excerpt, cur_end)
        if nxt_info is None:
            break
        _n_start, n_end, n_tok = nxt_info
        if n_end > limit_end:
            break
        n_preserve = norm_quotes(strip_diacritics(n_tok)).strip(".,;:?!()[]–—-")
        n_bare = n_preserve.strip("\"'״׳")
        if not n_bare or not _HAS_HEB_RX.search(n_bare) or n_preserve in skip_meta or n_bare in skip_meta:
            break
        is_particle = (
            n_preserve in right_edge_particles
            or n_bare in right_edge_particles
            or matches_with_proclitics(n_bare, right_edge_particles)
        )
        if unconsumed_anchor_tail is not None:
            step_idx = len(ext_ends)
            check_window = [anc_tail[step_idx]] if step_idx < len(anc_tail) else []
        else:
            check_window = anc_tail if is_particle else anc_tail[-2:]
        if check_window and any(_right_token_matches_anchor_word(n_preserve, aw) for aw in check_window):
            ext_ends.append((n_bare, n_end))
            cur_end = n_end
        else:
            break
    while ext_ends and ext_ends[-1][0] in dangling_right:
        ext_ends.pop()
    return (span_start, ext_ends[-1][1] if ext_ends else span_end)


_BOUNDARY_WORD_SCAN_RE = re.compile(r'[\u05D0-\u05EA"״\'׳]+')


def _boundary_stem_tokens(text: str) -> list[tuple[int, int, str]]:
    from smlib.corpus_quote_memory import content_stem_for_word
    from smlib.hebrew_norm import STOPWORDS_HE

    plain = strip_diacritics(text)
    out: list[tuple[int, int, str]] = []
    for m in _BOUNDARY_WORD_SCAN_RE.finditer(plain):
        w_nq = norm_quotes(m.group(0)).strip("\"'")
        if len(w_nq) < 3 or w_nq in STOPWORDS_HE or w_nq in ("לה", "בה", "בו", "לו", "זה", "זו"):
            continue
        st = content_stem_for_word(w_nq)
        if len(st) >= 2 and st not in STOPWORDS_HE:
            out.append((m.start(), m.end(), st))
    return out


def has_repeated_boundary_quote_span_overshoot(excerpt: str, exact_anchor: str, qa: int, qb: int) -> bool:
    """Return True when `excerpt[qa:qb]` starts and ends with the same content stem more times than `exact_anchor`."""
    if not excerpt or not exact_anchor or not (0 <= qa < qb <= len(excerpt)):
        return False
    span_toks = _boundary_stem_tokens(excerpt[qa:qb])
    anc_toks = _boundary_stem_tokens(exact_anchor)
    if len(span_toks) < 3 or not anc_toks:
        return False
    head_st = span_toks[0][2]
    tail_st = span_toks[-1][2]
    if head_st != tail_st:
        return False
    span_cnt = sum(1 for _, _, st in span_toks if st == tail_st)
    anc_cnt = sum(1 for _, _, st in anc_toks if st == tail_st)
    return span_cnt > anc_cnt


def trim_repeated_boundary_quote_span_overshoot(excerpt: str, exact_anchor: str, qa: int, qb: int) -> tuple[int, int]:
    """Trim a trailing repeated boundary token when `excerpt[qa:qb]` overshoots into the next clause's repeated head word."""
    if not has_repeated_boundary_quote_span_overshoot(excerpt, exact_anchor, qa, qb):
        return (qa, qb)
    prev_tok = _prev_token_span(excerpt, qb)
    if prev_tok is None:
        return (qa, qb)
    cand_end = prev_tok[0]
    while cand_end > qa and (excerpt[cand_end - 1].isspace() or excerpt[cand_end - 1] in ",.;:?!-–—"):
        cand_end -= 1
    while cand_end > qa:
        tail_info = _prev_token_span(excerpt, cand_end)
        if tail_info is None:
            break
        t_clean = norm_quotes(strip_diacritics(tail_info[2])).strip(".,;:?!()[]\"'״׳–—-")
        if _is_trailing_dangling(t_clean) or t_clean in ("ואחר", 'ואח"כ', "כך", "עליו", "עליהם", "מקבל"):
            cand_end = tail_info[0]
            while cand_end > qa and (excerpt[cand_end - 1].isspace() or excerpt[cand_end - 1] in ",.;:?!-–—"):
                cand_end -= 1
        else:
            break
    if cand_end > qa and _count_non_paren_words_in_span(excerpt, qa, cand_end) >= 2:
        return (qa, cand_end)
    return (qa, qb)


def enforce_laminar_quote_and_diyuk_spans(
    quote_spans: list[list[int]],
    diyuk_span: list[int] | None,
    excerpt: str,
) -> tuple[list[list[int]], list[int] | None]:
    """Ensure `quote_spans` and `diyuk_span` are strictly laminar (disjoint, equal, or nested; never crossing)."""
    if not quote_spans or diyuk_span is None or len(diyuk_span) < 2:
        return (quote_spans, diyuk_span)
    ds, de = int(diyuk_span[0]), int(diyuk_span[1])
    if ds < 0 or de <= ds or de > len(excerpt):
        return (quote_spans, None)

    out_q = [[int(s[0]), int(s[1])] for s in quote_spans]
    out_d: list[int] | None = [ds, de]

    for idx, (qs, qe) in enumerate(out_q):
        if out_d is None:
            break
        cur_ds, cur_de = out_d
        is_crossing = (qs < cur_ds < qe < cur_de) or (cur_ds < qs < cur_de < qe)
        if not is_crossing:
            continue
        union_s = min(qs, cur_ds)
        union_e = max(qe, cur_de)
        prev_words = _count_non_paren_words_in_span(excerpt, qs, qe)
        union_words = _count_non_paren_words_in_span(excerpt, union_s, union_e)
        # Ensure expanding out_q does not collide with neighbor quote_spans
        prev_lim = out_q[idx - 1][1] if idx > 0 else 0
        next_lim = out_q[idx + 1][0] if idx + 1 < len(out_q) else len(excerpt)
        if union_words - prev_words <= 2 and union_s >= prev_lim and union_e <= next_lim:
            out_q[idx] = [union_s, union_e]
        else:
            inter_s = max(qs, cur_ds)
            inter_e = min(qe, cur_de)
            if inter_e > inter_s and _count_non_paren_words_in_span(excerpt, inter_s, inter_e) >= 1:
                out_d = [inter_s, inter_e]
            else:
                out_d = None
    return (out_q, out_d)


def find_quoted_spans(
    excerpt: str,
    anchor_text: str,
    *,
    seg_rashei_tevos: list[dict[str, Any]] | None = None,
    anchor_start: int = 0,
    anchor_end: int = 0,
    citation_mode: str = "",
    seg_raw: str = "",
    learning_path: Path | None = None,
    config: HighlightConfig = DEFAULT_CONFIG,
) -> list[list[int]]:
    """Find up to 3 monotonic non-overlapping `[start, end]` quoted-phrase spans in `excerpt`.

    Applies adaptive-learning left-edge polarity/clause particle extension (checking both
    `anchor_text` and up to 2 words left of `anchor_start` in `seg_raw`) and relaxes the
    unhighlighted-context floor for 12-20 word partial excerpts (`<= 72%` coverage, `>= 2`
    unhighlighted words).
    """
    if not excerpt or not anchor_text:
        return []
    if any(ord(ch) > 0xFFFF for ch in excerpt):
        return []

    ex_toks = _tokenize(excerpt, track_parens=True)
    an_toks = _tokenize(
        anchor_text,
        seg_rashei_tevos=seg_rashei_tevos,
        anchor_start=anchor_start,
        anchor_end=anchor_end,
        track_parens=False,
    )
    non_paren_words = sum(1 for t in ex_toks if not t.in_paren)
    if non_paren_words < config.min_excerpt_words or len(an_toks) < 2:
        return []

    sim_matrix = [[_word_sim(at, et) for et in ex_toks] for at in an_toks]
    used_an = [False] * len(an_toks)
    used_ex = [False] * len(ex_toks)
    raw_spans: list[dict[str, Any]] = []
    is_direct = citation_mode in ("direct_quote", "composite_quote")
    left_edge_particles = _resolve_left_edge_particles(learning_path)
    polarity_retries = 0

    while len(raw_spans) < config.max_spans and polarity_retries <= 2:
        round_idx = len(raw_spans)
        hit = _align_once(an_toks, ex_toks, used_an, used_ex, sim_matrix, config)
        if hit is None:
            break
        ok = False
        if round_idx == 0:
            if (
                hit["strong_matches"] >= 2
                and (
                    (hit["score"] >= config.primary_min_score and hit["density"] >= config.primary_min_density)
                    or (
                        non_paren_words >= 25
                        and hit["span_words"] <= 4
                        and hit["score"] >= 4.2
                        and hit["density"] >= 0.66
                    )
                )
            ) or (
                hit["strong_matches"] == 1
                and hit["matched_words"] >= 2
                and hit["span_words"] == hit["matched_words"]
                and hit["score"] >= config.primary_short_score
                and (len(an_toks) <= 6 or is_direct)
            ):
                ok = True
        elif (
            hit["strong_matches"] >= 2
            and hit["score"] >= config.secondary_min_score
            and hit["density"] >= config.secondary_min_density
        ):
            monotonic = all(
                (hit["an_first"] > prev["an_last"] and hit["ex_first"] > prev["ex_last"])
                or (hit["an_last"] < prev["an_first"] and hit["ex_last"] < prev["ex_first"])
                for prev in raw_spans
            )
            ok = monotonic

        if not ok:
            break
        cand_s, cand_e = _extend_span_for_leading_edge_particle(
            excerpt,
            ex_toks[hit["ex_first"]].start,
            ex_toks[hit["ex_last"]].end,
            anchor_text,
            seg_raw=seg_raw,
            anchor_char_start=anchor_start,
            left_edge_particles=left_edge_particles,
        )
        _cand_plain_hon = " ".join(
            strip_diacritics(excerpt[max(0, cand_s) : max(0, cand_e)]).strip(" ,.;:?!()[]\"'״׳–—-").split()
        )
        _hon_spans = load_effective_pattern_set_from_disk(
            "citation_highlight_honorific_only_spans_he",
            learning_path=learning_path,
        )
        _is_struct_hon_only = False
        if (
            _cand_plain_hon
            and len(_cand_plain_hon.split()) <= 4
            and any(h_sub in _cand_plain_hon for h_sub in ("ברוך הוא", "רבינו", "עליו השלום", "המלך"))
        ):
            from smlib.corpus_quote_memory import count_predicative_quote_memory_stems as _cpqm_ch

            _is_struct_hon_only = _cpqm_ch(_cand_plain_hon, learning_path=learning_path) == 0
        if cand_s < 0 or cand_e <= cand_s or _cand_plain_hon in _hon_spans or _is_struct_hon_only:
            for k in range(hit["ex_first"], hit["ex_last"] + 1):
                used_ex[k] = True
            polarity_retries += 1
            continue
        raw_spans.append(hit)
        for k in range(hit["an_first"], hit["an_last"] + 1):
            used_an[k] = True
        for k in range(hit["ex_first"], hit["ex_last"] + 1):
            used_ex[k] = True
        rem_an = sum(1 for k, tok in enumerate(an_toks) if not used_an[k] and not tok.is_stop)
        if rem_an < 2:
            break

    if not raw_spans and is_direct:
        # 2-lemma compressed direct quote (`האספו הטהרו` -> two non-adjacent Midrashic lemmas in same excerpt)
        non_stop_an_idx = [i_a for i_a, t_a in enumerate(an_toks) if not t_a.is_stop and len(t_a.letters) >= 4]
        if 2 <= len(an_toks) <= 3 and len(non_stop_an_idx) >= 2:
            paired_hits: list[dict[str, Any]] = []
            min_ex_idx = 0
            for i_a in non_stop_an_idx[:2]:
                best_j = -1
                best_sim = 2.0
                for j_e in range(min_ex_idx, len(ex_toks)):
                    if used_ex[j_e] or ex_toks[j_e].in_paren or ex_toks[j_e].is_stop:
                        continue
                    sim_val, is_strong_m = sim_matrix[i_a][j_e]
                    if is_strong_m and sim_val > best_sim:
                        cs_l, ce_l = _extend_span_for_leading_edge_particle(
                            excerpt,
                            ex_toks[j_e].start,
                            ex_toks[j_e].end,
                            anchor_text,
                            seg_raw=seg_raw,
                            anchor_char_start=anchor_start,
                            left_edge_particles=left_edge_particles,
                        )
                        if cs_l >= 0 and ce_l > cs_l:
                            best_sim = sim_val
                            best_j = j_e
                            break
                if best_j >= 0:
                    paired_hits.append(
                        {
                            "an_first": i_a,
                            "an_last": i_a,
                            "ex_first": best_j,
                            "ex_last": best_j,
                            "matched_words": 1,
                            "strong_matches": 1,
                            "span_words": 1,
                            "score": best_sim,
                            "density": 1.0,
                        }
                    )
                    min_ex_idx = best_j + 1
            if len(paired_hits) >= 2:
                raw_spans.extend(paired_hits)

    if not raw_spans:
        return []

    raw_spans.sort(key=lambda s: s["ex_first"])
    merged: list[dict[str, Any]] = [raw_spans[0]]
    for cur in raw_spans[1:]:
        prev = merged[-1]
        gap_w = sum(1 for k in range(prev["ex_last"] + 1, cur["ex_first"]) if not ex_toks[k].in_paren)
        if gap_w <= config.merge_gap_words:
            prev["ex_last"] = cur["ex_last"]
            prev["an_first"] = min(int(prev["an_first"]), int(cur["an_first"]))
            prev["an_last"] = max(int(prev["an_last"]), int(cur["an_last"]))
            prev["matched_words"] += cur["matched_words"]
            prev["strong_matches"] += cur["strong_matches"]
            prev["score"] += cur["score"]
            prev["span_words"] = sum(1 for k in range(prev["ex_first"], prev["ex_last"] + 1) if not ex_toks[k].in_paren)
        else:
            merged.append(cur)

    total_span_words = sum(s["span_words"] for s in merged)
    ratio = total_span_words / non_paren_words
    unhl = non_paren_words - total_span_words
    relaxed_partial = (non_paren_words >= 12 and ratio <= 0.72 and unhl >= 2) or (
        non_paren_words >= 28 and ratio <= 0.96 and unhl >= 2
    )
    eff_max_cov = 0.96 if (non_paren_words >= 28 and unhl >= 2) else config.max_coverage_ratio
    if ratio > eff_max_cov or (unhl < config.min_unhighlighted_words and not relaxed_partial):
        return []

    right_edge_particles = _resolve_right_edge_particles(learning_path)
    out: list[list[int]] = []
    for idx_m, s in enumerate(merged):
        start = ex_toks[s["ex_first"]].start
        end = ex_toks[s["ex_last"]].end
        start, end = _extend_span_for_leading_edge_particle(
            excerpt,
            start,
            end,
            anchor_text,
            seg_raw=seg_raw,
            anchor_char_start=anchor_start,
            left_edge_particles=left_edge_particles,
        )
        if start < 0 or end <= start:
            continue
        next_span_lim = ex_toks[merged[idx_m + 1]["ex_first"]].start if idx_m + 1 < len(merged) else len(excerpt)
        next_an_lim = int(merged[idx_m + 1]["an_first"]) if idx_m + 1 < len(merged) else len(an_toks)
        unconsumed_tail = [an_toks[k].raw for k in range(int(s["an_last"]) + 1, next_an_lim) if not used_an[k]]
        _r_start, cand_r_end = _extend_span_for_trailing_edge_particle(
            excerpt,
            start,
            end,
            anchor_text,
            max_end=next_span_lim,
            right_edge_particles=right_edge_particles,
            unconsumed_anchor_tail=unconsumed_tail,
        )
        if cand_r_end > end:
            added_w = _count_non_paren_words_in_span(excerpt, start, cand_r_end) - _count_non_paren_words_in_span(
                excerpt, start, end
            )
            proj_cov = total_span_words + max(0, added_w)
            proj_ratio = proj_cov / non_paren_words
            proj_unhl = non_paren_words - proj_cov
            if proj_ratio <= config.max_coverage_ratio and (
                proj_unhl >= config.min_unhighlighted_words
                or (non_paren_words >= 12 and proj_ratio <= 0.75 and proj_unhl >= 2)
            ):
                end = cand_r_end
        sub = excerpt[start:end]
        if sub.count("[") > sub.count("]") and end < len(excerpt) and excerpt[end] == "]":
            end += 1
        if start > 0 and excerpt[start - 1] == "[" and end < len(excerpt) and excerpt[end] == "]":
            start -= 1
            end += 1
        if out and start <= out[-1][1]:
            if end > out[-1][1]:
                out[-1][1] = end
            continue
        start, end = trim_repeated_boundary_quote_span_overshoot(excerpt, anchor_text, start, end)
        if 0 <= start < end <= len(excerpt) and excerpt[start:end].strip():
            out.append([start, end])

    if not out:
        return []
    ext_covered = sum(_count_non_paren_words_in_span(excerpt, s, e) for s, e in out)
    ext_ratio = ext_covered / non_paren_words
    ext_unhl = non_paren_words - ext_covered
    allow_long_framed = non_paren_words >= 28 and ext_unhl >= 2 and ext_ratio <= 0.96
    char_cov_ratio = sum(max(0, e - s) for s, e in out) / max(1, len(excerpt))
    if char_cov_ratio > (0.96 if allow_long_framed else 0.82):
        return []
    if ext_ratio > (0.96 if allow_long_framed else config.max_coverage_ratio) or (
        ext_unhl < config.min_unhighlighted_words
        and not ((non_paren_words >= 12 and ext_ratio <= 0.75 and ext_unhl >= 2) or allow_long_framed)
    ):
        return []
    return out


def aligned_anchor_bounds(
    anchor_text: str,
    source_text: str,
    *,
    config: HighlightConfig = DEFAULT_CONFIG,
) -> tuple[int, int] | None:
    """Return `(char_start, char_end)` in `anchor_text` covering tokens aligned to `source_text`."""
    if not anchor_text or not source_text:
        return None
    if any(ord(ch) > 0xFFFF for ch in anchor_text) or any(ord(ch) > 0xFFFF for ch in source_text):
        return None
    ex_toks = _tokenize(source_text, track_parens=True)
    an_toks = _tokenize(anchor_text, track_parens=False)
    if len(an_toks) < 2 or len(ex_toks) < 2:
        return None
    sim_matrix = [[_word_sim(at, et) for et in ex_toks] for at in an_toks]
    used_an = [False] * len(an_toks)
    used_ex = [False] * len(ex_toks)
    hit = _align_once(an_toks, ex_toks, used_an, used_ex, sim_matrix, config)
    if hit is None or hit["matched_words"] < 2:
        return None
    return an_toks[hit["an_first"]].start, an_toks[hit["an_last"]].end


def _build_diyuk_word_pattern(word_he: str) -> str:
    letters = [c for c in strip_diacritics(word_he) if "\u05d0" <= c <= "\u05ea"]
    if not letters:
        return ""
    if len(letters) >= 4 and letters[0] == "ה":
        letters = letters[1:]
    elif len(letters) >= 4 and is_valid_proclitic_prefix(letters[0]) and letters[1] == "ה":
        letters = letters[2:]

    pat = f"(?:[שמבלכהוד]{DIACRITICS_PAT}*)?(?:ה{DIACRITICS_PAT}*)?"
    last_idx = len(letters) - 1
    for i, ch in enumerate(letters):
        if 0 < i < last_idx and ch in ("ו", "י"):
            pat += f"(?:[{ch}]{DIACRITICS_PAT}*)?"
        elif i == last_idx and len(letters) >= 4 and ch in ("ן", "ם"):
            pat += f"[ןם]{DIACRITICS_PAT}*"
        elif i == last_idx and len(letters) >= 4 and ch in ("א", "ה"):
            pat += f"[אה]{DIACRITICS_PAT}*"
        else:
            pat += f"{ch}{DIACRITICS_PAT}*"
            if 0 < i < last_idx:
                pat += f"(?:[וי]{DIACRITICS_PAT}*)?"
    return pat


@lru_cache(maxsize=1024)
def _compile_diyuk_pattern_cached(pattern_str: str) -> re.Pattern[str] | None:
    try:
        return re.compile(pattern_str)
    except re.error:
        return None


def find_diyuk_span(
    excerpt: str,
    diyuk_phrase: str,
    *,
    quote_spans: list[list[int]] | None = None,
) -> list[int] | None:
    """Locate the `[start, end]` span of `diyuk_phrase` inside `excerpt`, or `None`."""
    if not excerpt or not diyuk_phrase or any(ord(ch) > 0xFFFF for ch in excerpt):
        return None

    # Never highlight a bare source-attribution cue (e.g. ברש"י, בתוס', בזוה"ק) as a verbal diyuk_span
    raw_cue_norm = norm_quotes(strip_diacritics(str(diyuk_phrase))).strip(".,;:?!()[]–—- ")
    eff_cue_stems = _get_diyuk_source_cue_stems()
    if raw_cue_norm and " " not in raw_cue_norm and matches_with_proclitics(raw_cue_norm, eff_cue_stems):
        return None
    eff_lead_rx = _get_diyuk_lead_prefix_rx()
    eff_tail_rx = _get_diyuk_tail_split_rx()
    eff_single_skip = load_effective_pattern_set_from_disk("diyuk_single_skip")
    eff_trailing_meta = load_effective_pattern_set_from_disk("diyuk_trailing_meta")
    cleaned = _DIYUK_QUOTE_CLEAN_RX.sub(" ", str(diyuk_phrase)).strip()
    while True:
        nxt = eff_lead_rx.sub("", cleaned).strip()
        if nxt == cleaned:
            break
        cleaned = nxt
    if not cleaned:
        return None

    candidates: list[str] = [cleaned]
    core_head = eff_tail_rx.split(cleaned, maxsplit=1)[0].strip()
    if core_head and core_head != cleaned:
        core_words = [w for w in re.split(r"[\s\u05BE]+", core_head) if _HAS_HEB_RX.search(w)]
        if len(core_words) >= 2 or (
            len(core_words) == 1 and _NON_HEB_RX.sub("", strip_diacritics(core_words[0])) not in eff_single_skip
        ):
            candidates.append(core_head)

    cleaned_words = [w for w in re.split(r"[\s\u05BE]+", cleaned) if _HAS_HEB_RX.search(w)]
    if 2 <= len(cleaned_words) <= 4:
        # Trim trailing explanatory adjectives/phrases like "טעמי וימאן המפסיקים" -> "וימאן"
        trimmed = list(cleaned_words)
        while len(trimmed) > 1 and _NON_HEB_RX.sub("", strip_diacritics(trimmed[-1])) in eff_trailing_meta:
            trimmed.pop()
        if 1 <= len(trimmed) < len(cleaned_words):
            cand = " ".join(trimmed)
            if cand not in candidates:
                candidates.append(cand)
        # Drop single leading descriptive noun when >=1 strong content word (>=3 letters) remains
        tail = " ".join(cleaned_words[1:])
        tail_letters = _NON_HEB_RX.sub("", strip_diacritics(tail))
        if len(tail_letters) >= 3 and tail not in eff_single_skip and tail not in candidates:
            candidates.append(tail)

    sep = r'[\s\u05BE\u05C0\u05C3\u05C6,.;:"״\'׳()\-–]+'
    he_or_niq = rf"\u05D0-\u05EA{DIACRITICS_PAT[1:-1]}"
    bound_start = rf"(?<![{he_or_niq}])"
    bound_end = rf"(?![{he_or_niq}])"
    for cand in candidates:
        words = [w for w in re.split(r"[\s\u05BE]+", cand) if _HAS_HEB_RX.search(w)]
        if not words:
            continue
        word_pats = [p for p in (_build_diyuk_word_pattern(w) for w in words[:6]) if p]
        if not word_pats:
            continue
        pattern_str = bound_start + sep.join(word_pats) + bound_end
        rx = _compile_diyuk_pattern_cached(pattern_str)
        if rx is None:
            continue
        matches = [
            [m.start(), m.end()]
            for m in rx.finditer(excerpt)
            if m.end() > m.start() and excerpt[m.start() : m.end()].strip()
        ]
        if not matches:
            continue
        if len(matches) == 1 or not quote_spans:
            return matches[0]

        # Prefer match overlapping or closest to the matched quoted phrase
        def _dist(sp: list[int]) -> tuple[int, int]:
            s, e = sp
            for qs, qe in quote_spans:
                if s < qe and e > qs:
                    return (0, s)
            return (min(abs(s - qe) if s >= qe else abs(qs - e) for qs, qe in quote_spans), s)

        return min(matches, key=_dist)
    return None


def excerpt_fingerprint(excerpt: str) -> str:
    """Short stable SHA-256 fingerprint of an excerpt string."""
    return hashlib.sha256((excerpt or "").encode("utf-8")).hexdigest()[:12]


def _find_verbatim_or_ws_collapsed(excerpt: str, sub: str, search_from: int = 0) -> list[int] | None:
    target = str(sub or "").strip()
    if not target or not excerpt:
        return None
    idx = excerpt.find(target, search_from)
    if idx == -1 and search_from > 0:
        idx = excerpt.find(target)
    if idx != -1:
        return [idx, idx + len(target)]

    # Fallback: collapse whitespace runs while mapping exact character positions back to `excerpt`
    ex_chars: list[str] = []
    ex_pos: list[int] = []
    in_ws = False
    for i, ch in enumerate(excerpt):
        if ch.isspace():
            if ex_chars and not in_ws:
                ex_chars.append(" ")
                ex_pos.append(i)
                in_ws = True
        else:
            ex_chars.append(ch)
            ex_pos.append(i)
            in_ws = False
    norm_ex = "".join(ex_chars).rstrip()
    norm_sub = " ".join(target.split())
    if not norm_sub:
        return None
    n_idx = norm_ex.find(norm_sub)
    if n_idx == -1:
        return None
    start_raw = ex_pos[n_idx]
    end_norm_idx = n_idx + len(norm_sub) - 1
    end_raw = ex_pos[end_norm_idx] + 1
    while start_raw < end_raw and excerpt[start_raw].isspace():
        start_raw += 1
    while end_raw > start_raw and excerpt[end_raw - 1].isspace():
        end_raw -= 1
    if 0 <= start_raw < end_raw <= len(excerpt):
        return [start_raw, end_raw]
    return None


def resolve_substrings_to_spans(
    excerpt: str,
    substrings: list[str],
    *,
    config: HighlightConfig = DEFAULT_CONFIG,
) -> tuple[list[list[int]], list[str]]:
    """Convert verbatim substrings into validated sorted non-overlapping `[start, end]` spans.

    Returns `(spans, errors)` where `errors` lists any substring that failed verbatim
    lookup or violated coverage/length gates.
    """
    if not excerpt or any(ord(ch) > 0xFFFF for ch in excerpt):
        return ([], ["empty_or_non_bmp_excerpt"] if substrings else [])
    if not substrings:
        return ([], [])

    non_paren_words = _count_non_paren_words(excerpt)
    if non_paren_words < config.min_excerpt_words:
        return ([], [f"excerpt_too_short:{non_paren_words}w"])

    raw_spans: list[list[int]] = []
    errors: list[str] = []
    search_from = 0
    for sub in substrings:
        if not isinstance(sub, str) or not sub.strip():
            continue
        sp = _find_verbatim_or_ws_collapsed(excerpt, sub, search_from=search_from)
        if sp is None:
            errors.append(f"not_found:{sub[:40]}")
            continue
        raw_spans.append(sp)
        search_from = sp[1]

    if not raw_spans:
        return ([], errors)

    raw_spans.sort(key=lambda pair: (pair[0], pair[1]))
    deduped: list[list[int]] = []
    prev_end = -1
    for s, e in raw_spans:
        if s >= prev_end and 0 <= s < e <= len(excerpt) and excerpt[s:e].strip():
            deduped.append([s, e])
            prev_end = e
        if len(deduped) >= config.max_spans:
            break

    if not deduped:
        return ([], errors)

    covered_words = sum(_count_non_paren_words_in_span(excerpt, s, e) for s, e in deduped)
    ratio = covered_words / max(1, non_paren_words)
    unhl = non_paren_words - covered_words
    if ratio > config.max_override_coverage or unhl < config.min_override_unhighlighted:
        errors.append(f"whole_excerpt_coverage:{covered_words}/{non_paren_words}")
        return ([], errors)

    return (deduped, errors)


def resolve_diyuk_substring(excerpt: str, sub: str) -> tuple[list[int] | None, str | None]:
    """Resolve a verbatim diyuk substring into `[start, end]`, or `(None, error)`."""
    if not sub or not isinstance(sub, str) or not sub.strip():
        return (None, None)
    if not excerpt or any(ord(ch) > 0xFFFF for ch in excerpt):
        return (None, "empty_or_non_bmp_excerpt")
    sp = _find_verbatim_or_ws_collapsed(excerpt, sub)
    if sp is None:
        return (None, f"diyuk_not_found:{sub[:40]}")
    if (sp[1] - sp[0]) > max(40, int(0.8 * len(excerpt))):
        return (None, f"diyuk_too_long:{sp[1] - sp[0]}/{len(excerpt)}")
    return (sp, None)


def load_overrides(path: Path | None = None) -> dict[str, Any]:
    """Load `local_db/citation_highlight_overrides.json` or return an empty envelope."""
    target = path or DEFAULT_OVERRIDES_PATH
    if not target.is_file():
        return {"schema_version": "1.0.0", "entries": {}}
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
        raise ValueError(f"Invalid citation highlight overrides file: {target}")
    return data


def _override_key(maamar_id: str, citation_id: str, anchor_idx: int) -> str:
    return f"{maamar_id}::{citation_id}::{anchor_idx}"


def annotate_citation(
    cit: dict[str, Any],
    seg: dict[str, Any] | None,
    *,
    maamar_id: str = "",
    overrides: dict[str, Any] | None = None,
    learning_path: Path | None = None,
    config: HighlightConfig = DEFAULT_CONFIG,
) -> bool:
    """Compute and attach/clean `quote_spans` and `diyuk_span` on a single `CitationEntry`.

    Returns `True` if any field on `cit` was modified.
    """
    changed = False
    cid = str(cit.get("citation_id") or "")
    entries = (overrides or {}).get("entries") or {}
    excerpt = (cit.get("canonical_excerpt_he") or "").strip()
    is_unavail = (
        cit.get("source_text_available") is False
        or cit.get("source_provider") == "unavailable"
        or (cit.get("verification") or {}).get("status") == "unconfirmed_marked_circle"
        or not excerpt
    )

    if is_unavail:
        if "quote_spans" in cit:
            cit.pop("quote_spans", None)
            changed = True
        dc = cit.get("diyuk_check")
        if isinstance(dc, dict) and "diyuk_span" in dc:
            dc.pop("diyuk_span", None)
            changed = True
        for ea in cit.get("extra_anchors") or []:
            if "quote_spans" in ea:
                ea.pop("quote_spans", None)
                changed = True
        return changed

    raw_excerpt = cit["canonical_excerpt_he"]
    seg_rt = (seg or {}).get("rashei_tevos")
    seg_raw = str((seg or {}).get("source_raw") or "")
    anc = cit.get("source_anchor") or {}
    q_spans = find_quoted_spans(
        raw_excerpt,
        anc.get("exact_text") or "",
        seg_rashei_tevos=seg_rt,
        anchor_start=int(anc.get("char_start") or 0),
        anchor_end=int(anc.get("char_end") or 0),
        citation_mode=str(cit.get("citation_mode") or ""),
        seg_raw=seg_raw,
        learning_path=learning_path,
        config=config,
    )
    fp0 = excerpt_fingerprint(raw_excerpt)
    ov0 = entries.get(_override_key(maamar_id, cid, 0)) if maamar_id and cid else None
    if not q_spans and isinstance(ov0, dict) and ov0.get("excerpt_sha256") == fp0:
        ov_subs = ov0.get("quote_substrings") or []
        if ov_subs:
            resolved, _ = resolve_substrings_to_spans(raw_excerpt, ov_subs, config=config)
            q_spans = resolved

    dc = cit.get("diyuk_check")
    d_span: list[int] | None = None
    if isinstance(dc, dict):
        dp = (dc.get("diyuk_phrase_he") or "").strip()
        if dp:
            d_span = find_diyuk_span(raw_excerpt, dp, quote_spans=q_spans)
            if d_span is None and isinstance(ov0, dict) and ov0.get("excerpt_sha256") == fp0:
                ov_d = (ov0.get("diyuk_substring") or "").strip()
                if ov_d:
                    d_span, _ = resolve_diyuk_substring(raw_excerpt, ov_d)

    if q_spans and anc.get("exact_text"):
        q_spans = [
            [ts, te]
            for sp in q_spans
            if len(sp) == 2
            for ts, te in (
                trim_repeated_boundary_quote_span_overshoot(
                    raw_excerpt, str(anc.get("exact_text") or ""), int(sp[0]), int(sp[1])
                ),
            )
            if 0 <= ts < te <= len(raw_excerpt)
        ]
    q_spans, d_span = enforce_laminar_quote_and_diyuk_spans(q_spans, d_span, raw_excerpt)

    if q_spans:
        if cit.get("quote_spans") != q_spans:
            cit["quote_spans"] = q_spans
            changed = True
    elif "quote_spans" in cit:
        cit.pop("quote_spans", None)
        changed = True

    if isinstance(dc, dict):
        if d_span is not None:
            if dc.get("diyuk_span") != d_span:
                dc["diyuk_span"] = d_span
                changed = True
        elif "diyuk_span" in dc:
            dc.pop("diyuk_span", None)
            changed = True

    for idx, ea in enumerate(cit.get("extra_anchors") or [], 1):
        ea_excerpt = ea.get("excerpt_he") or raw_excerpt
        if not (ea_excerpt or "").strip():
            if "quote_spans" in ea:
                ea.pop("quote_spans", None)
                changed = True
            continue
        ea_spans = find_quoted_spans(
            ea_excerpt,
            ea.get("exact_text") or "",
            seg_rashei_tevos=seg_rt,
            anchor_start=int(ea.get("char_start") or 0),
            anchor_end=int(ea.get("char_end") or 0),
            citation_mode=str(cit.get("citation_mode") or ""),
            seg_raw=seg_raw,
            learning_path=learning_path,
            config=config,
        )
        fp_e = excerpt_fingerprint(ea_excerpt)
        ov_e = entries.get(_override_key(maamar_id, cid, idx)) if maamar_id and cid else None
        if not ea_spans and isinstance(ov_e, dict) and ov_e.get("excerpt_sha256") == fp_e:
            ov_subs = ov_e.get("quote_substrings") or []
            if ov_subs:
                ea_spans, _ = resolve_substrings_to_spans(ea_excerpt, ov_subs, config=config)
        if ea_spans:
            if ea.get("quote_spans") != ea_spans:
                ea["quote_spans"] = ea_spans
                changed = True
        elif "quote_spans" in ea:
            ea.pop("quote_spans", None)
            changed = True

    return changed


def annotate_shard_citations(
    doc: dict[str, Any],
    *,
    overrides: dict[str, Any] | None = None,
    learning_path: Path | None = None,
    config: HighlightConfig = DEFAULT_CONFIG,
) -> int:
    """Annotate every citation in a maamar shard in-place. Returns count of modified citations."""
    ov = overrides if overrides is not None else load_overrides()
    mid = str(doc.get("maamar_id") or "")
    segs_by_idx = {s["seg_index"]: s for s in doc.get("segments") or [] if isinstance(s, dict) and "seg_index" in s}
    modified = 0
    for cit in doc.get("citations") or []:
        seg = segs_by_idx.get(cit.get("seg_index"))
        if annotate_citation(cit, seg, maamar_id=mid, overrides=ov, learning_path=learning_path, config=config):
            modified += 1
    return modified


def _iter_shard_paths(maamarim_dir: Path | None = None) -> list[Path]:
    eff_dir = MAAMARIM_DIR if maamarim_dir is None else maamarim_dir
    return sorted(eff_dir.rglob("*.json"))


def apply_corpus(
    *,
    maamarim_dir: Path | None = None,
    overrides_path: Path | None = None,
    config: HighlightConfig = DEFAULT_CONFIG,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Annotate all shards under `data/maamarim/` and print/return coverage statistics."""
    eff_maamarim_dir = MAAMARIM_DIR if maamarim_dir is None else maamarim_dir
    eff_overrides_path = DEFAULT_OVERRIDES_PATH if overrides_path is None else overrides_path
    overrides = load_overrides(eff_overrides_path)
    ov_entries = overrides.get("entries") or {}
    shards_written = 0
    cits_modified = 0
    prim_avail = 0
    prim_with_q = 0
    prim_from_ov = 0
    extra_avail = 0
    extra_with_q = 0
    diyuk_total = 0
    diyuk_with_span = 0
    diyuk_from_ov = 0
    by_mode: dict[str, Counter] = {}

    for sp in _iter_shard_paths(eff_maamarim_dir):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = str(doc.get("maamar_id") or "")
        segs_by_idx = {s["seg_index"]: s for s in doc.get("segments") or []}
        shard_changed = 0
        for cit in doc.get("citations") or []:
            seg = segs_by_idx.get(cit.get("seg_index"))
            if annotate_citation(cit, seg, maamar_id=mid, overrides=overrides, config=config):
                shard_changed += 1
            excerpt = (cit.get("canonical_excerpt_he") or "").strip()
            if cit.get("source_text_available") is False or not excerpt:
                continue
            prim_avail += 1
            mode = str(cit.get("citation_mode") or "")
            mc = by_mode.setdefault(mode, Counter())
            mc["total"] += 1
            if cit.get("quote_spans"):
                prim_with_q += 1
                mc["matched"] += 1
                key0 = _override_key(mid, str(cit.get("citation_id") or ""), 0)
                if key0 in ov_entries and (ov_entries[key0].get("quote_substrings") or []):
                    if not find_quoted_spans(
                        cit["canonical_excerpt_he"],
                        (cit.get("source_anchor") or {}).get("exact_text") or "",
                        seg_rashei_tevos=(seg or {}).get("rashei_tevos"),
                        anchor_start=int((cit.get("source_anchor") or {}).get("char_start") or 0),
                        anchor_end=int((cit.get("source_anchor") or {}).get("char_end") or 0),
                        citation_mode=mode,
                        config=config,
                    ):
                        prim_from_ov += 1
            dc = cit.get("diyuk_check") or {}
            if (dc.get("diyuk_phrase_he") or "").strip():
                diyuk_total += 1
                if dc.get("diyuk_span"):
                    diyuk_with_span += 1
                    key0 = _override_key(mid, str(cit.get("citation_id") or ""), 0)
                    if key0 in ov_entries and (ov_entries[key0].get("diyuk_substring") or "").strip():
                        if (
                            find_diyuk_span(
                                cit["canonical_excerpt_he"],
                                dc["diyuk_phrase_he"],
                                quote_spans=cit.get("quote_spans"),
                            )
                            is None
                        ):
                            diyuk_from_ov += 1
            for ea in cit.get("extra_anchors") or []:
                ea_ex = (ea.get("excerpt_he") or cit["canonical_excerpt_he"]).strip()
                if ea_ex:
                    extra_avail += 1
                    if ea.get("quote_spans"):
                        extra_with_q += 1

        if shard_changed:
            cits_modified += shard_changed
            shards_written += 1
            if not dry_run:
                atomic_write_json(sp, doc, trailing_newline=False)

    return {
        "shards_written": shards_written,
        "cits_modified": cits_modified,
        "prim_avail": prim_avail,
        "prim_with_q": prim_with_q,
        "prim_from_ov": prim_from_ov,
        "extra_avail": extra_avail,
        "extra_with_q": extra_with_q,
        "diyuk_total": diyuk_total,
        "diyuk_with_span": diyuk_with_span,
        "diyuk_from_ov": diyuk_from_ov,
        "by_mode": {k: dict(v) for k, v in sorted(by_mode.items())},
    }


def prepare_llm_batches(
    *,
    run_dir: Path,
    maamarim_dir: Path | None = None,
    overrides_path: Path | None = None,
    config: HighlightConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    """Pack unmatched longer citations and unmatched diyuk phrases into <= 44.8 KB batches."""
    eff_maamarim_dir = MAAMARIM_DIR if maamarim_dir is None else maamarim_dir
    eff_overrides_path = DEFAULT_OVERRIDES_PATH if overrides_path is None else overrides_path
    run_dir.mkdir(parents=True, exist_ok=True)
    for old_b in run_dir.glob("hlbatch_*.json"):
        old_b.unlink()

    overrides = load_overrides(eff_overrides_path)
    ov_entries = overrides.get("entries") or {}
    items: list[dict[str, Any]] = []

    for sp in _iter_shard_paths(eff_maamarim_dir):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = str(doc.get("maamar_id") or "")
        segs_by_idx = {s["seg_index"]: s for s in doc.get("segments") or []}
        for cit in doc.get("citations") or []:
            cid = str(cit.get("citation_id") or "")
            raw_ex = cit.get("canonical_excerpt_he") or ""
            if cit.get("source_text_available") is False or not raw_ex.strip():
                continue
            seg = segs_by_idx.get(cit.get("seg_index"))
            seg_rt = (seg or {}).get("rashei_tevos")
            mode = str(cit.get("citation_mode") or "")

            # Primary anchor (index 0)
            anc = cit.get("source_anchor") or {}
            anc_text = anc.get("exact_text") or ""
            anc_s = int(anc.get("char_start") or 0)
            anc_e = int(anc.get("char_end") or 0)
            ex_words = _count_non_paren_words(raw_ex)
            an_words = len(anc_text.split())
            det_q = find_quoted_spans(
                raw_ex,
                anc_text,
                seg_rashei_tevos=seg_rt,
                anchor_start=anc_s,
                anchor_end=anc_e,
                citation_mode=mode,
                config=config,
            )
            need_q0 = not det_q and ex_words >= config.min_excerpt_words and (an_words / max(1, ex_words)) <= 0.78
            dp = ((cit.get("diyuk_check") or {}).get("diyuk_phrase_he") or "").strip()
            det_d = find_diyuk_span(raw_ex, dp, quote_spans=det_q) if dp else None
            need_d0 = bool(dp and det_d is None)

            fp0 = excerpt_fingerprint(raw_ex)
            key0 = _override_key(mid, cid, 0)
            ov0 = ov_entries.get(key0)
            if isinstance(ov0, dict) and ov0.get("excerpt_sha256") == fp0:
                if "quote_substrings" in ov0:
                    need_q0 = False
                if "diyuk_substring" in ov0:
                    need_d0 = False

            if need_q0 or need_d0:
                items.append(
                    {
                        "key": key0,
                        "maamar_id": mid,
                        "citation_id": cid,
                        "anchor_idx": 0,
                        "display_ref_he": cit.get("display_ref_he") or "",
                        "citation_mode": mode,
                        "anchor_text": anc_text,
                        "anchor_expanded_he": expand_anchor_rashei_tevos(anc_text, seg_rt, anc_s, anc_e),
                        "excerpt_he": raw_ex,
                        "excerpt_sha256": fp0,
                        "need_quote": need_q0,
                        "need_diyuk": need_d0,
                        "diyuk_phrase_he": dp if need_d0 else "",
                    }
                )

            # Extra anchors (index >= 1) with independent misses
            for idx, ea in enumerate(cit.get("extra_anchors") or [], 1):
                ea_ex = ea.get("excerpt_he") or raw_ex
                if not ea_ex.strip():
                    continue
                ea_text = ea.get("exact_text") or ""
                ea_s = int(ea.get("char_start") or 0)
                ea_e = int(ea.get("char_end") or 0)
                ea_ex_w = _count_non_paren_words(ea_ex)
                ea_an_w = len(ea_text.split())
                det_ea = find_quoted_spans(
                    ea_ex,
                    ea_text,
                    seg_rashei_tevos=seg_rt,
                    anchor_start=ea_s,
                    anchor_end=ea_e,
                    citation_mode=mode,
                    config=config,
                )
                need_qe = not det_ea and ea_ex_w >= config.min_excerpt_words and (ea_an_w / max(1, ea_ex_w)) <= 0.78
                fp_e = excerpt_fingerprint(ea_ex)
                key_e = _override_key(mid, cid, idx)
                ov_e = ov_entries.get(key_e)
                if isinstance(ov_e, dict) and ov_e.get("excerpt_sha256") == fp_e and "quote_substrings" in ov_e:
                    need_qe = False
                if need_qe:
                    items.append(
                        {
                            "key": key_e,
                            "maamar_id": mid,
                            "citation_id": cid,
                            "anchor_idx": idx,
                            "display_ref_he": cit.get("display_ref_he") or "",
                            "citation_mode": mode,
                            "anchor_text": ea_text,
                            "anchor_expanded_he": expand_anchor_rashei_tevos(ea_text, seg_rt, ea_s, ea_e),
                            "excerpt_he": ea_ex,
                            "excerpt_sha256": fp_e,
                            "need_quote": True,
                            "need_diyuk": False,
                            "diyuk_phrase_he": "",
                        }
                    )

    batches = pack_batches(
        items,
        target_bytes=36_000,
        max_bytes=42_000,
        hard_cap_bytes=44_800,
        max_items=35,
        min_tail_items=2,
    )
    batch_files: list[str] = []
    for b_idx, batch in enumerate(batches, 1):
        out_p = run_dir / f"hlbatch_{b_idx:03d}.json"
        atomic_write_json(out_p, batch, trailing_newline=False)
        batch_files.append(out_p.name)

    return {
        "total_items": len(items),
        "quote_items": sum(1 for it in items if it["need_quote"]),
        "diyuk_items": sum(1 for it in items if it["need_diyuk"]),
        "batch_count": len(batches),
        "batch_files": batch_files,
    }


def merge_llm_batches(
    *,
    run_dir: Path,
    maamarim_dir: Path | None = None,
    overrides_path: Path | None = None,
    issues_path: Path | None = None,
    config: HighlightConfig = DEFAULT_CONFIG,
) -> dict[str, Any]:
    """Validate `hlout_*.json` worker outputs and merge into `citation_highlight_overrides.json`."""
    eff_maamarim_dir = MAAMARIM_DIR if maamarim_dir is None else maamarim_dir
    eff_overrides_path = DEFAULT_OVERRIDES_PATH if overrides_path is None else overrides_path
    eff_issues_path = DEFAULT_ISSUES_PATH if issues_path is None else issues_path
    excerpts_by_key: dict[str, str] = {}
    diyuk_phrases_by_key: dict[str, str] = {}
    for sp in _iter_shard_paths(eff_maamarim_dir):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = str(doc.get("maamar_id") or "")
        for cit in doc.get("citations") or []:
            cid = str(cit.get("citation_id") or "")
            raw_ex = cit.get("canonical_excerpt_he") or ""
            if raw_ex:
                excerpts_by_key[_override_key(mid, cid, 0)] = raw_ex
                dp_raw = str((cit.get("diyuk_check") or {}).get("diyuk_phrase_he") or "").strip()
                if dp_raw:
                    diyuk_phrases_by_key[_override_key(mid, cid, 0)] = dp_raw
            for idx, ea in enumerate(cit.get("extra_anchors") or [], 1):
                ea_ex = ea.get("excerpt_he") or raw_ex
                if ea_ex:
                    excerpts_by_key[_override_key(mid, cid, idx)] = ea_ex

    overrides = load_overrides(eff_overrides_path)
    entries = overrides.setdefault("entries", {})
    skips = SkipCounter("citation_highlighter_merge", logger=LOGGER)
    out_files = sorted(run_dir.glob("hlout_*.json"))
    gate(bool(out_files), "citation_highlighter", "missing_hlout", f"No hlout_*.json files found in {run_dir}")

    processed = 0
    accepted_quotes = 0
    empty_quotes = 0
    accepted_diyuks = 0
    rejected_quotes = 0
    rejected_diyuks = 0
    learned_diyuk_meta_tokens: set[str] = set()

    for of in out_files:
        rows = json.loads(of.read_text(encoding="utf-8"))
        gate(isinstance(rows, list), "citation_highlighter", "invalid_hlout_shape", f"{of.name} must be a JSON array")
        for row in rows:
            if not isinstance(row, dict):
                skips.add("non_dict_row", example=of.name)
                continue
            key = str(row.get("key") or "")
            excerpt = excerpts_by_key.get(key)
            if not excerpt:
                skips.add("unknown_key", example=key)
                continue
            fp = excerpt_fingerprint(excerpt)
            if row.get("excerpt_sha256") != fp:
                skips.add("stale_fingerprint", example=key)
                continue

            processed += 1
            entry = dict(entries.get(key) or {})
            entry["excerpt_sha256"] = fp
            entry["source"] = "llm_flash"

            if "quote_substrings" in row and isinstance(row["quote_substrings"], list):
                raw_subs = [str(s) for s in row["quote_substrings"] if isinstance(s, str) and s.strip()]
                if not raw_subs:
                    entry["quote_substrings"] = []
                    empty_quotes += 1
                else:
                    spans, q_errs = resolve_substrings_to_spans(excerpt, raw_subs, config=config)
                    if spans:
                        entry["quote_substrings"] = [excerpt[s:e] for s, e in spans]
                        accepted_quotes += 1
                    else:
                        rejected_quotes += 1
                        skips.add("rejected_quote", example=f"{key}: {','.join(q_errs)}")
                        record_pipeline_issue(
                            "citation_highlighter",
                            "rejected_llm_quote",
                            f"Rejected quote substrings for {key}: {q_errs}",
                            log_path=eff_issues_path,
                            key=key,
                            errors=q_errs,
                        )
                        entry.setdefault("quote_substrings", [])

            if "diyuk_substring" in row and isinstance(row["diyuk_substring"], str):
                raw_d = row["diyuk_substring"].strip()
                if not raw_d:
                    entry["diyuk_substring"] = ""
                else:
                    d_sp, d_err = resolve_diyuk_substring(excerpt, raw_d)
                    if d_sp is not None:
                        resolved_sub = excerpt[d_sp[0] : d_sp[1]]
                        entry["diyuk_substring"] = resolved_sub
                        accepted_diyuks += 1
                        orig_dp = _DIYUK_QUOTE_CLEAN_RX.sub(" ", diyuk_phrases_by_key.get(key, "")).strip()
                        sub_plain = _DIYUK_QUOTE_CLEAN_RX.sub(" ", strip_diacritics(resolved_sub)).strip()
                        orig_plain = strip_diacritics(orig_dp)
                        if orig_plain and sub_plain and orig_plain.startswith(sub_plain + " "):
                            rem_toks = [
                                t
                                for t in orig_plain[len(sub_plain) :].split()
                                if len(t) >= 3 and _HAS_HEB_RX.fullmatch(t)
                            ]
                            if len(rem_toks) == 1:
                                learned_diyuk_meta_tokens.add(rem_toks[0])
                    else:
                        rejected_diyuks += 1
                        skips.add("rejected_diyuk", example=f"{key}: {d_err}")
                        record_pipeline_issue(
                            "citation_highlighter",
                            "rejected_llm_diyuk",
                            f"Rejected diyuk substring for {key}: {d_err}",
                            log_path=eff_issues_path,
                            key=key,
                            error=d_err,
                        )
                        entry.setdefault("diyuk_substring", "")

            entries[key] = entry

    skips.log_summary()
    skips.flush(stage="citation_highlighter", code="merge_skips", log_path=eff_issues_path)
    atomic_write_json(eff_overrides_path, overrides, sort_keys=True, trailing_newline=False)

    if learned_diyuk_meta_tokens and eff_maamarim_dir.resolve().is_relative_to(ROOT.resolve()):
        run_tag = f"hl_merge:{run_dir.name}:{hashlib.sha1('|'.join(sorted(learned_diyuk_meta_tokens)).encode('utf-8')).hexdigest()[:8]}"
        AdaptiveLearningStore.locked_update(
            DEFAULT_LEARNING_PATH,
            lambda store: record_pattern_feedback(
                store,
                pattern_id="diyuk_trailing_meta",
                tokens=sorted(learned_diyuk_meta_tokens),
                action="add",
                source_id=run_dir.name,
                run_id=run_tag,
            ),
        )

    return {
        "out_files": len(out_files),
        "processed": processed,
        "accepted_quotes": accepted_quotes,
        "empty_quotes": empty_quotes,
        "rejected_quotes": rejected_quotes,
        "accepted_diyuks": accepted_diyuks,
        "rejected_diyuks": rejected_diyuks,
        "total_override_entries": len(entries),
    }


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _run_self_test() -> int:
    """Offline deterministic sanity tests (-O-safe)."""
    # 1. Short excerpt skipped
    short_ex = "וַיְכֻלּ֛וּ הַשָּׁמַ֥יִם וְהָאָ֖רֶץ וְכׇל־צְבָאָֽם׃"
    _check(find_quoted_spans(short_ex, "ויכלו השמים וגו'", citation_mode="direct_quote") == [], "short excerpt")

    # 2. Whole-excerpt skipped
    sforno_ex = (
        "וַיִּשְׂאוּ בְנֵי יִשְׂרָאֵל. שֶׁהָיוּ צְרִיכִים מִכָּאן וָאֵילָךְ לִהְיוֹתָם עִם בְּנֵי יִשְׂרָאֵל "
        "לְהִשְׂתָּרֵר עִם אֱלֹהִים וְעִם אֲנָשִׁים הַמִּתְקוֹמְמִים בְּלֶכְתָּם עַתָּה אֶל אַדְמַת נֵכָר."
    )
    sforno_anc = (
        "הספורנו בפרשת ויגש מ\"ו פסוק ה' וישאו בני ישראל, שהיו צריכין מכאן ואילך להיותם "
        'עם בני ישראל להשתרר עם אלקים ועם אנשים המתקוממים בלכתם עתה אל אדמת נכר עכ"ל'
    )
    _check(find_quoted_spans(sforno_ex, sforno_anc, citation_mode="direct_quote") == [], "sforno whole excerpt")

    # 3. Jeremiah 2:2 typo (לכחך/לכתך) + maqaf
    jer_ex = "הָלֹ֡ךְ וְֽקָרָ֩אתָ֩ בְאׇזְנֵ֨י יְרוּשָׁלַ֜͏ִם לֵאמֹ֗ר כֹּ֚ה אָמַ֣ר יְהֹוָ֔ה זָכַ֤רְתִּי לָךְ֙ חֶ֣סֶד נְעוּרַ֔יִךְ אַהֲבַ֖ת כְּלוּלֹתָ֑יִךְ לֶכְתֵּ֤ךְ אַֽחֲרַי֙ בַּמִּדְבָּ֔ר בְּאֶ֖רֶץ לֹ֥א זְרוּעָֽה׃"
    jer_sp = find_quoted_spans(
        jer_ex, "זכרתי לך חסד נעוריך אהבת כלילותיך לכחך אחרי במדבר בארץ לא זרועה", citation_mode="direct_quote"
    )
    _check(len(jer_sp) == 1, "jer_sp count")
    _check(jer_ex[jer_sp[0][0] : jer_sp[0][1]].startswith("זָכַ֤רְתִּי"), "jer_sp prefix")

    # 4. RT expansion inside anchor
    ber_ex = (
        "חַיָּב אָדָם לְבָרֵךְ עַל הָרָעָה כְּשֵׁם שֶׁהוּא מְבָרֵךְ עַל הַטּוֹבָה, שֶׁנֶּאֱמַר (דברים ו) "
        "וְאָהַבְתָּ אֵת יְיָ אֱלֹהֶיךָ בְּכָל לְבָבְךָ וּבְכָל נַפְשְׁךָ וּבְכָל מְאֹדֶךָ. בְּכָל לְבָבְךָ, "
        "בִּשְׁנֵי יְצָרֶיךָ, בְּיֵצֶר טוֹב וּבְיֵצֶר רָע. וּבְכָל נַפְשְׁךָ, אֲפִלּוּ הוּא נוֹטֵל אֶת נַפְשֶׁךָ."
    )
    rt = [
        {"char_start": 94, "char_end": 98, "abbr": 'יצ"ט', "expanded_he": "יצר טוב"},
        {"char_start": 99, "char_end": 105, "abbr": 'ויצה"ר', "expanded_he": "ויצר הרע"},
    ]
    ber_sp = find_quoted_spans(
        ber_ex,
        'דלבבכם הפירוש שני לבבות יצ"ט ויצה"ר',
        seg_rashei_tevos=rt,
        anchor_start=70,
        anchor_end=105,
        citation_mode="paraphrase",
    )
    _check(len(ber_sp) == 1 and ber_ex[ber_sp[0][0] : ber_sp[0][1]] == "בִּשְׁנֵי יְצָרֶיךָ, בְּיֵצֶר טוֹב וּבְיֵצֶר רָע", "ber_sp rt")

    # 5. Keri/Ketiv bracket balancing & false-positive defense
    esther_ex = (
        "קִיְּמ֣וּ (וקבל) [וְקִבְּל֣וּ] הַיְּהוּדִים֩ ׀ עֲלֵיהֶ֨ם ׀ וְעַל־זַרְעָ֜ם וְעַ֨ל כׇּל־הַנִּלְוִ֤ים "
        "עֲלֵיהֶם֙ וְלֹ֣א יַעֲב֔וֹר לִהְי֣וֹת עֹשִׂ֗ים אֵ֣ת שְׁנֵ֤י הַיָּמִים֙ הָאֵ֔לֶּה כִּכְתָבָ֖ם וְכִזְמַנָּ֑ם בְּכׇל־שָׁנָ֖ה וְשָׁנָֽה׃"
    )
    est_sp = find_quoted_spans(esther_ex, "קיימו וקבלו", citation_mode="direct_quote")
    _check(len(est_sp) == 1 and esther_ex[est_sp[0][0] : est_sp[0][1]] == "קִיְּמ֣וּ (וקבל) [וְקִבְּל֣וּ]", "est_sp keri")

    ran_ex = (
        "שתי נרות מזרחיים דולקין מדשן את המזרחי ומניח את המערבי דולק שממנו מדליק את המנורה בין הערבים "
        "מצאו שכבה מדשנו ומדליקו ממזבח העולה, והילכך לעולם נר מערבי דולק להדליק ממנו האחרים כמו בין הערבים שהי' עושה בשעת הנס."
    )
    _check(
        find_quoted_spans(ran_ex, "מדברי הר\"ן הי' דולק והולך לעולם", citation_mode="paraphrase") == [], "ran negative"
    )

    # 6. Upgraded diyuk tests
    rashi_ex = "מעמק חברון. וַהֲלֹא חֶבְרוֹן בָּהָר, אֶלָּא מֵעֵצָה עֲמֻקָּה שֶׁל אוֹתוֹ צַדִּיק"
    d_rashi = find_diyuk_span(rashi_ex, "לשון עצה העמוקה")
    _check(d_rashi is not None and rashi_ex[d_rashi[0] : d_rashi[1]] == "מֵעֵצָה עֲמֻקָּה", "d_rashi")

    sof_ex = "וכל שמונת ימי חנוכה הנרות האלו קודש ואין לנו רשות להשתמש בהן"
    d_sof = find_diyuk_span(sof_ex, "קודש ולא קדושים")
    _check(d_sof is not None and sof_ex[d_sof[0] : d_sof[1]] == "קודש", "d_sof")

    sa_ex = 'בכ"ה בכסליו (מתחילים) שמונת ימי חנוכה ואסורים בהספד ותענית'
    d_sa = find_diyuk_span(sa_ex, "תוספת תיבת מתחילין")
    _check(d_sa is not None and sa_ex[d_sa[0] : d_sa[1]] == "מתחילים", "d_sa")

    # 7. Verbatim substring resolver
    spans, errs = resolve_substrings_to_spans(jer_ex, ["זָכַ֤רְתִּי לָךְ֙ חֶ֣סֶד נְעוּרַ֔יִךְ"])
    _check(not errs and len(spans) == 1, "resolve_substrings_to_spans")
    print("citation_highlighter self-test passed!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Precompute quoted-phrase and diyuk spans on Shem MiShmuel citations.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--apply-corpus", action="store_true", help="Compute and persist spans onto data/maamarim/**/*.json"
    )
    mode.add_argument("--prepare-llm-batches", action="store_true", help="Write hlbatch_*.json into --run-dir")
    mode.add_argument(
        "--merge-llm-batches", action="store_true", help="Merge hlout_*.json from --run-dir into overrides"
    )
    mode.add_argument("--self-test", action="store_true", help="Run offline deterministic unit checks")
    parser.add_argument("--run-dir", type=Path, help="Explicit run directory (required for prepare/merge)")
    parser.add_argument(
        "--dry-run", action="store_true", help="For --apply-corpus: compute stats without writing shards"
    )
    args = parser.parse_args()

    if args.self_test:
        return _run_self_test()

    if args.prepare_llm_batches or args.merge_llm_batches:
        if not args.run_dir:
            parser.error("--run-dir is required for --prepare-llm-batches and --merge-llm-batches")
        run_dir = args.run_dir if args.run_dir.is_absolute() else (ROOT / args.run_dir)
        if args.prepare_llm_batches:
            summary = prepare_llm_batches(run_dir=run_dir)
            print("Prepared LLM batches:", json.dumps(summary, ensure_ascii=False))
            return 0
        summary = merge_llm_batches(run_dir=run_dir)
        print("Merged LLM batches:", json.dumps(summary, ensure_ascii=False))
        return 0

    if args.apply_corpus:
        summary = apply_corpus(dry_run=args.dry_run)
        print("Applied citation highlight spans:", json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
