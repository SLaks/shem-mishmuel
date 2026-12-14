#!/usr/bin/env python3
"""
Cue-Partitioned Citation Zone Matcher & Span Finder for Shem MiShmuel.

Partitions each source segment into non-overlapping citation zones bounded by explicit
locus/commentator cues (Rashi, Ramban, Rambam + Hilchot, Midrash, Bavli, Yerushalmi,
Zohar, Maharal, Poskim, Tanach) and discourse transitions (kushya/tirutz markers),
preventing cross-wired anchors (Clause A jumping into Clause B's zone) and inner
hijacks (e.g. Bereishit Rabbah hijacking an identically worded phrase inside Rashi).
"""

from __future__ import annotations

import functools
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
from smlib import chronology as chron  # noqa: E402
from smlib import citation_matcher as cm  # noqa: E402
from smlib import hebrew_norm as hn  # noqa: E402
from smlib import hebrew_text as ht  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402
from smlib.watchdog import ProgressWatchdog  # noqa: E402
from smlib.work_matcher import derive_hilchot_keyword_map  # noqa: E402
from smlib.works_registry import get_works_registry  # noqa: E402
import hebrew_ref_data as hrd  # noqa: E402

log = get_logger("citation_zone_matcher")
_REG = get_works_registry()

# Legacy "narrow" class kept byte-identical: unlike smlib.hebrew_text.DIACRITICS_RE it also deletes
# U+05C6 (nun hafukha) via the \u05C4-\u05C7 range. strip_nikud()/norm_cons() feed persisted
# sqlite/index keys, so their output must not drift.
NIKUD_RE = re.compile(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")
TRAILING_PUNCT_RE = re.compile(r"[,.;:?!\-–—]+$")

CLASSICAL_CAT_PRIORITY: dict[str, int] = {
    c.citation_category: c.priority for c in sorted(_REG.corpora.values(), key=lambda x: x.priority)
}

# Prefix-free locus cue stems; proclitic prefixes (`ב`, `וב`, `כ`, `ד`, `ל`, `מ`, `ש`, `ה`)
# are stripped dynamically via `hn.strip_proclitic_prefix()` inside `classify_cue_at()`.
RASHI_CUES = {'רש"י', 'פרש"י', 'פירש"י'}
RAMBAN_CUES = {'רמב"ן'}
TOSAFOT_CUES = {"תוס'", "תוספות"}
RAMBAM_CUES = {'רמב"ם', "הל'"}
MIDRASH_CUES = {
    "מדרש",
    'מד"ר',
    'מ"ר',
    'מדר"ר',
    "מכילתא",
    "ספרי",
    "ספרא",
    "תנחומא",
    "פסיקתא",
    "ילקוט",
    'ילק"ש',
    'שוח"ט',
    'פרדר"א',
    'אבות דר"נ',
}
BAVLI_CUES = {'ש"ס', "גמרא", "גמ'", 'ת"ר', "תניא", 'חגי"ר', 'חז"ל'}
YERUSHALMI_CUES = {"ירושלמי"}
MISHNAH_CUES = {"משנה", "משניות", "תנן", "אבות", "תוספתא"}
ZOHAR_CUES = {'זוה"ק', "זוהר", "תיקונים", 'ת"ז', 'זה"ק', 'אר"י', 'אריז"ל', 'כתבי האריז"ל'}
MAHARAL_CUES = {'מהר"ל', "גור אריה", "נר מצוה"}
POSEK_CUES = {"טור", 'שו"ע', 'ט"ז', 'מג"א', 'סמ"ג', 'ב"י', "אבודרהם"}
RITVA_CUES = {'ריטב"א'}
RAN_CUES = {'ר"ן'}
TANACH_CUES = {"כתיב", "שנאמר", "כתי'", 'כמ"ש', "פסוק"}

_HILCHOT_HE_WORDS: set[str] = set()
for _h_title in hrd.MISHNEH_TORAH_HILCHOT_HE.values():
    _clean_h = ht.strip_diacritics(_h_title)
    for _pref_h in ('רמב"ם, הלכות ', "הלכות "):
        if _clean_h.startswith(_pref_h):
            _body_h = _clean_h[len(_pref_h) :].strip()
            if _body_h:
                _HILCHOT_HE_WORDS.add(_body_h.split()[0])
_HILCHOT_HE_WORDS.update({"מלאכים", "תפלה"})
_RAMBAM_HILCHOT_NAMES_ALT = "|".join(re.escape(w) for w in sorted(_HILCHOT_HE_WORDS, key=len, reverse=True))
_RAMBAM_LOCUS_RE = re.compile(
    rf"(?:^|\s)(?:ה'|הל'|מהל'|בהל'|ובהל'|הלכות|מהלכות|בהלכות)\s+(?:{_RAMBAM_HILCHOT_NAMES_ALT})"
)

ALL_CUE_SETS: list[tuple[str, set[str]]] = [
    ("rashi", RASHI_CUES),
    ("ramban", RAMBAN_CUES),
    ("tosafot", TOSAFOT_CUES),
    ("ritva", RITVA_CUES),
    ("ran", RAN_CUES),
    ("rambam", RAMBAM_CUES),
    ("yerushalmi", YERUSHALMI_CUES),
    ("mishnah_tosefta", MISHNAH_CUES),
    ("midrash", MIDRASH_CUES),
    ("zohar", ZOHAR_CUES),
    ("maharal", MAHARAL_CUES),
    ("posek", POSEK_CUES),
    ("bavli", BAVLI_CUES),
    ("tanach", TANACH_CUES),
]

DISCOURSE_BREAK_PHRASES: tuple[str, ...] = (
    "ויש לתמוה",
    "ואינו מובן",
    "ויש להבין",
    "ויש לפרש",
    "ונראה לפרש",
    "ונראה לומר",
    "עוד יש לדקדק",
    "ובזה יובן",
    "יש לדקדק",
    "והנה",
)

STOPWORDS_HE: set[str] = set(hn.STOPWORDS_HE)

HILCHOT_ENGLISH_KEYWORDS: list[tuple[tuple[str, ...], tuple[str, ...]]] = derive_hilchot_keyword_map()


strip_nikud = functools.partial(ht.strip_diacritics, strip_nun_hafukha=True)


def norm_cons(text: str) -> str:
    """Search key: maqaf/paseq/sof-pasuq/nun-hafukha -> spaces, strip nikud, Divine-Name normalization,
    non-Hebrew -> spaces. Built on `smlib.hebrew_text.norm_search_consonants`."""
    s = hn.expand_divine_name(ht.norm_search_consonants(text))
    return re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", s)).strip()


def expand_aramaic_abbrs(text: str) -> str:
    return hn.expand_search_abbreviations(text, include_aramaic=True)


def skeleton_vav_yod(text: str) -> str:
    return hn.skeleton_vav_yod(text)


def aramaic_stem_norm(word: str) -> str:
    return hn.aramaic_stem_norm(word)


def aramaic_skeleton(text: str) -> str:
    return hn.aramaic_skeleton(text)


def tokenize_raw(source_raw: str) -> list[dict[str, Any]]:
    toks: list[dict[str, Any]] = []
    for idx, m in enumerate(re.finditer(r"\S+", source_raw)):
        w_raw = m.group(0)
        toks.append(
            {
                "w": idx,
                "raw": w_raw,
                "cs": m.start(),
                "ce": m.end(),
                "cons": norm_cons(w_raw),
            }
        )
    return toks


def _norm_cue_token(raw_tok: str) -> str:
    t = strip_nikud(raw_tok).replace("״", '"').replace("׳", "'")
    return t.strip(".,;:?!()[]\"'").replace('""', '"')


def _norm_cue_with_quotes(raw_tok: str) -> str:
    t = strip_nikud(raw_tok).replace("״", '"').replace("׳", "'")
    return t.strip(".,;:?!()[]")


def classify_cue_at(tokens: list[dict[str, Any]], idx: int) -> str | None:
    raw_t = tokens[idx]["raw"]
    qtok = _norm_cue_with_quotes(raw_t)
    bare = qtok.strip("'\"")
    # Multi-word Rambam locus: "ה' מלכים" / "ה' מלאכים" / "הלכות תשובה" / "סוף ה' מלאכים"
    if qtok in {"ה'", "ובסוף", "בסוף", "הל'", "מהל'", "בהל'", "ובהל'", "הלכות", "בהלכות", "מהלכות"}:
        win = " ".join(_norm_cue_with_quotes(t["raw"]) for t in tokens[idx : min(len(tokens), idx + 3)])
        if _RAMBAM_LOCUS_RE.search(win):
            return "rambam"
    if qtok == "ה'" and idx > 0 and _norm_cue_with_quotes(tokens[idx - 1]["raw"]) in {"ובסוף", "בסוף"}:
        # handled at "ובסוף"
        return None
    for kind, cset in ALL_CUE_SETS:
        if qtok in cset or bare in cset:
            return kind
        if hn.strip_proclitic_prefix(qtok, cset, allow_leading_he_drop=True) is not None:
            return kind
    # Check "א\"ר" + name (often introduces Midrash/Gemara quote)
    if qtok in {'א"ר', 'וא"ר', 'דא"ר'}:
        return "midrash_or_bavli"
    return None


def _classify_ner_span_kind(span: dict[str, Any]) -> str | None:
    """Map a high-confidence `berel-linker-ner` `Cit` span into a `ALL_CUE_SETS` zone kind."""
    if str(span.get("label") or "") != "Cit" or float(span.get("score") or 0.0) < 0.75:
        return None
    probe = f"{span.get('work_he') or ''} {span.get('surface_he') or ''}".strip()
    if not probe:
        return None
    for tok_raw in probe.split():
        qtok = _norm_cue_with_quotes(tok_raw)
        bare = qtok.strip("'\"")
        for kind, cset in ALL_CUE_SETS:
            if qtok in cset or bare in cset or hn.strip_proclitic_prefix(qtok, cset, allow_leading_he_drop=True):
                return kind
    return None


def partition_citation_zones(
    source_raw: str,
    tokens: list[dict[str, Any]] | None = None,
    *,
    ner_spans: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """
    Partition a segment into non-overlapping citation zones bounded by explicit source
    introducers and discourse commentary transitions.
    """
    if tokens is None:
        tokens = tokenize_raw(source_raw)
    if not tokens:
        return []

    n = len(tokens)
    boundaries: list[tuple[int, str, str]] = [(0, "opening", "")]

    ner_by_tok: dict[int, str] = {}
    if ner_spans:
        for nsp in ner_spans:
            n_kind = _classify_ner_span_kind(nsp)
            if not n_kind:
                continue
            ncs = int(nsp.get("char_start") or 0)
            nce = int(nsp.get("char_end") or 0)
            for ti, tok in enumerate(tokens):
                if not (tok["ce"] <= ncs or tok["cs"] >= nce):
                    ner_by_tok.setdefault(ti, n_kind)
                    break

    for i in range(n):
        prev_raw = tokens[i - 1]["raw"] if i > 0 else ""
        has_prev_punct = i == 0 or prev_raw.endswith((",", ".", ";", ":"))

        # Check discourse transitions first (end previous citation zone)
        if has_prev_punct and i > 0:
            win_str = " ".join(tokens[k]["cons"] for k in range(i, min(n, i + 3)))
            if any(win_str.startswith(dp) for dp in DISCOURSE_BREAK_PHRASES):
                if boundaries[-1][0] != i:
                    boundaries.append((i, "discourse", win_str))
                continue

        ckind = classify_cue_at(tokens, i) or ner_by_tok.get(i)
        if ckind is None:
            continue

        # Merge "ובמדרש ... א\"ר אחא" if close to previous midrash/bavli cue without discourse break
        last_w, last_kind, _ = boundaries[-1]
        if ckind == "midrash_or_bavli" and last_kind in ("midrash", "bavli", "yerushalmi") and (i - last_w) <= 8:
            continue
        # Merge "מהל' תשובה" / "פ\"ט מהל'" into preceding "וברמב\"ם"
        if ckind == "rambam" and last_kind == "rambam" and (i - last_w) <= 4 and not has_prev_punct:
            continue
        # Merge "ז\"ל" or adjacent duplicate same-kind cue within 3 words without punctuation
        if ckind == last_kind and (i - last_w) <= 3 and not has_prev_punct:
            continue

        boundaries.append((i, ckind, tokens[i]["raw"]))

    zones: list[dict[str, Any]] = []
    for idx, (sw, kind, cue_tok) in enumerate(boundaries):
        ew = (boundaries[idx + 1][0] - 1) if idx + 1 < len(boundaries) else (n - 1)
        if ew < sw:
            continue
        locus_slice = " ".join(t["raw"] for t in tokens[sw : min(n, sw + 7)])
        zones.append(
            {
                "z_idx": idx,
                "start_w": sw,
                "end_w": ew,
                "cs": tokens[sw]["cs"],
                "ce": tokens[ew]["ce"],
                "cue_kind": kind,
                "cue_tok": cue_tok,
                "locus_text": locus_slice,
            }
        )
    return zones


def compatible_zone_for_ref(zone: dict[str, Any], sref: str, overlap: float = 0.0) -> bool:
    """
    Check whether a candidate Sefaria reference is allowed to anchor inside a given cue zone.
    Prevents cross-wiring across clauses and hijacking inside another commentator's quote.
    """
    z_kind = zone["cue_kind"]
    locus = strip_nikud(zone.get("locus_text") or "").replace("״", '"').replace("׳", "'")
    cat = hrr.citation_category_for_ref(sref)

    if z_kind == "rashi":
        if sref.startswith("Rashi on "):
            return True
        # An inner Tanach verse quoted verbatim inside Rashi is valid ONLY if overlap is very high
        return cat == "tanach" and overlap >= 0.85

    if z_kind == "ramban":
        return sref.startswith("Ramban on ") or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "tosafot":
        return sref.startswith("Tosafot on ") or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "rambam":
        if not sref.startswith("Mishneh Torah, "):
            return cat == "tanach" and overlap >= 0.85
        # Enforce Hilchot specificity if the zone explicitly named a treatise!
        for heb_kws, en_subs in HILCHOT_ENGLISH_KEYWORDS:
            if any(k in locus for k in heb_kws):
                return any(es in sref for es in en_subs)
        return True

    if z_kind == "yerushalmi":
        return cat == "yerushalmi" or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "midrash":
        return cat in ("midrash_aggadah", "midrash_halacha") or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "midrash_or_bavli":
        return cat in ("midrash_aggadah", "midrash_halacha", "bavli", "yerushalmi", "mishnah_tosefta") or (
            cat == "tanach" and overlap >= 0.85
        )

    if z_kind == "bavli":
        return (
            cat in ("bavli", "mishnah_tosefta")
            or sref.startswith(("Rashi on ", "Tosafot on ", "Ein Yaakov"))
            or (cat == "tanach" and overlap >= 0.85)
        )

    if z_kind == "mishnah_tosefta":
        return cat in ("mishnah_tosefta", "bavli") or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "zohar":
        return cat == "zohar_kabbalah" or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "maharal":
        return cat == "maharal" or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "posek":
        return cat in ("rishonim", "acharonim_chassidus") or sref.startswith(
            ("Tur,", "Shulchan Arukh", "Mishneh Torah", "Sefer Mitzvot")
        )

    if z_kind == "tanach":
        return cat == "tanach"

    # opening / discourse: allow any category!
    return True


def _strip_edge_tokens(tokens: list[dict[str, Any]], w_start: int, w_end: int) -> tuple[int, int]:
    """Ensure clean start/end token trimming without empty punctuation or whitespace."""
    while w_start < w_end and not tokens[w_start]["cons"] and tokens[w_start]["raw"] not in ('"', "'"):
        w_start += 1
    while w_end > w_start and not tokens[w_end]["cons"] and not tokens[w_end]["raw"].startswith(("וכו", "וגו")):
        w_end -= 1
    return w_start, w_end


def trim_char_span(source_raw: str, cs: int, ce: int) -> tuple[int, int, str]:
    while cs < ce and source_raw[cs].isspace():
        cs += 1
    while ce > cs and source_raw[ce - 1].isspace():
        ce -= 1
    # Trim trailing sentence punctuation while keeping geresh/gershayim/quotes intact
    while ce > cs and source_raw[ce - 1] in ",.;:?!":
        ce -= 1
    return cs, ce, source_raw[cs:ce]


_STOPWORDS_SKEL = hn.STOPWORDS_SKEL


def _word_overlap_core(q_str: str, t_str: str, stop_words: set[str] | frozenset[str]) -> float:
    return cm._word_overlap_core(q_str, t_str, stop_words)


_ARAMAIC_STOPWORDS_SKEL = hn.ARAMAIC_STOPWORDS_SKEL


def asymmetric_word_overlap(phrase_text: str, target_he: str) -> float:
    return cm.asymmetric_word_overlap(phrase_text, target_he)


def find_zone_constrained_anchor(
    source_raw: str,
    target_he: str,
    sref: str,
    zones: list[dict[str, Any]] | None = None,
    tokens: list[dict[str, Any]] | None = None,
) -> tuple[int, int, str, float] | None:
    """
    Find the best matching word span inside zones compatible with `sref`.
    Expands windows up to the full matching clause instead of capping at 6-8 words.
    """
    if tokens is None:
        tokens = tokenize_raw(source_raw)
    if not tokens:
        return None
    if zones is None:
        zones = partition_citation_zones(source_raw, tokens)

    target_words = set(w for w in norm_cons(target_he).split() if len(w) >= 2)
    t_cons_str = norm_cons(target_he)
    if not target_words:
        return None

    best_score = 0.0
    best_tok_range: tuple[int, int] | None = None

    for z in zones:
        # First check zone compatibility optimistically at 0.90 if tanach, else exact category check
        cat = hrr.citation_category_for_ref(sref)
        prelim_ok = compatible_zone_for_ref(z, sref, overlap=0.90 if cat == "tanach" else 0.0)
        if not prelim_ok:
            continue

        z_sw, z_ew = z["start_w"], z["end_w"]
        z_len = z_ew - z_sw + 1
        max_win = min(32, z_len)
        for win in range(3, max_win + 1):
            for wi in range(z_sw, z_ew - win + 2):
                wj = wi + win - 1
                sub_toks = tokens[wi : wj + 1]
                w_list = [w for t in sub_toks if t["cons"] for w in t["cons"].split() if len(w) >= 2]
                if not w_list:
                    continue
                w_set = set(w_list)
                inter = len(w_set & target_words)
                if inter < 2:
                    continue
                # Precision-first span score + bonus for exact contiguous substring match
                prec = inter / len(w_list)
                sub_cons = " ".join(t["cons"] for t in sub_toks if t["cons"])
                exact_bonus = 0.25 if sub_cons in t_cons_str else 0.0
                # Prefer longer matching quote when precision holds >= 0.72
                len_bonus = min(0.18, 0.008 * inter) if prec >= 0.70 else 0.0
                score = prec * 0.78 + exact_bonus + len_bonus
                # Enforce actual overlap gate for embedded Tanach inside commentator zones
                if not compatible_zone_for_ref(z, sref, overlap=score):
                    continue
                # Slightly prefer zones whose cue matches the category explicitly
                if z["cue_kind"] in (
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
                    best_tok_range = (wi, wj)

    if not best_tok_range:
        return None

    wi, wj = best_tok_range

    # Expand boundary by 1 token if proclitic/inflectional edge word (`משהרס ... נבנית`) matches target_words
    def _edge_tok_matches(tok_raw: str) -> bool:
        c_str = norm_cons(tok_raw)
        ws = [w for w in c_str.split() if len(w) >= 2]
        for w in ws:
            if w in target_words:
                return True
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
                    if w[p_len:] in target_words:
                        return True
            if len(w) >= 4 and any(tw.startswith(w[:3]) for tw in target_words if len(tw) >= 4):
                return True
        return False

    if wi > 0 and _edge_tok_matches(tokens[wi - 1]["raw"]):
        # Only extend backward within same zone/sentence
        if not any(ch in tokens[wi - 1]["raw"] for ch in (".", "?", ";")):
            wi -= 1
    if wj + 1 < len(tokens) and _edge_tok_matches(tokens[wj + 1]["raw"]):
        if not any(ch in tokens[wj]["raw"] for ch in (".", "?", ";")):
            wj += 1
    # Extend trailing "וכו'" / "וגו'" if immediately following the matched quote in the same zone
    if wj + 1 < len(tokens):
        nxt_raw = tokens[wj + 1]["raw"].strip(",.;:")
        if nxt_raw in ("וכו'", "וכו׳", "וגו'", "וגו׳"):
            wj += 1

    cs, ce, ex = trim_char_span(source_raw, tokens[wi]["cs"], tokens[wj]["ce"])
    m_cc = re.match(r"^([^,]{1,24}),\s*(?:ו?ע\"כ|ולכן|לכן|לכך|אך|אבל)\s+(.+)$", ex)
    if m_cc and not _edge_tok_matches(m_cc.group(1)):
        cs += m_cc.start(2)
        ex = source_raw[cs:ce]
    return cs, ce, ex, round(min(1.0, best_score), 3)


def resolve_coarse_tanach_ref(
    conn: sqlite3.Connection | sqlite3.Cursor,
    sref: str,
    anchor_text: str,
    *,
    min_overlap: float = 0.55,
) -> tuple[str, str, str, float] | None:
    """Resolve a chapter/parsha Tanach container ref (`Genesis 44`, `Genesis 41:1-44:17`)
    down to the best-scoring single verse row in SQLite `segments`.
    """
    if not cm.is_coarse_tanach_ref(sref):
        return None
    bounds = cm.parse_coarse_tanach_bounds(sref)
    if bounds is None or not (anchor_text or "").strip():
        return None
    book_en, ch1, v1, ch2, v2 = bounds
    if (ch2 - ch1) > 20:
        ch2 = ch1 + 20

    best: tuple[float, str, str, str] | None = None
    for ch in range(ch1, ch2 + 1):
        try:
            rows = conn.execute(
                """
                SELECT sefaria_ref,
                       COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref = segments.sefaria_ref)),
                       he_text
                FROM segments
                WHERE sefaria_ref LIKE ? AND sefaria_ref NOT LIKE '%-%' AND category = 'tanach'
                """,
                (f"{book_en} {ch}:%",),
            ).fetchall()
        except sqlite3.Error as exc:
            log.debug("resolve_coarse_tanach_ref query failed for %s ch %d: %s", book_en, ch, exc)
            continue
        for rsref, rhref, rhe in rows:
            if not rhe:
                continue
            vb = cm.parse_coarse_tanach_bounds(rsref)
            if vb is None or vb[1] != ch or vb[2] != vb[4]:
                continue
            v_num = vb[2]
            if ch == ch1 and v_num < v1:
                continue
            if ch == ch2 and v_num > v2:
                continue
            ov = asymmetric_word_overlap(anchor_text, rhe)
            if best is None or ov > best[0]:
                best = (ov, rsref, rhref or "", rhe)

    if best is None or best[0] < min_overlap:
        return None
    return best[1], best[2], best[3], round(best[0], 3)


def scan_fts_candidates_in_segment(
    conn: sqlite3.Connection,
    source_raw: str,
    zones: list[dict[str, Any]],
    tokens: list[dict[str, Any]],
    *,
    max_segment_seconds: float | None = 12.0,
    fts_cache: dict[str, list[tuple[str, str, str, str]]] | None = None,
    near_distance: int = 12,
) -> list[dict[str, Any]]:
    """
    Deterministically scan each zone with 4-word FTS5 queries against `local_db/sefaria.sqlite`
    (containing full 39-book Tanach + Bavli + Midrash + Zohar + Rishonim), returning
    merged word-span candidates `w: [start_w, end_w]`.

    If `fts_cache` is passed across segments, callers must scope it to a single read-only
    SQLite connection/snapshot so cached FTS results remain consistent.
    """
    wd = ProgressWatchdog(
        "scan_fts_segment",
        total=len(zones),
        heartbeat_s=30.0,
        warn_item_s=10.0,
        max_item_s=max_segment_seconds,
        logger=log,
    )
    wd.start_item(f"segment_{len(tokens)}toks")
    candidates_by_zone_ref: dict[tuple[int, str], dict[str, Any]] = {}
    has_word_count = any(row[1] == "word_count" for row in conn.execute("PRAGMA table_info(segments)").fetchall())
    fts_sql = (
        """
        SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
        FROM segments_fts f
        JOIN segments s ON s.sefaria_ref = f.sefaria_ref
        WHERE f.he_consonants MATCH ? AND s.word_count <= 2500
          AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
        LIMIT 16
        """
        if has_word_count
        else """
        SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
        FROM segments_fts f
        JOIN segments s ON s.sefaria_ref = f.sefaria_ref
        WHERE f.he_consonants MATCH ?
          AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
        LIMIT 16
        """
    )
    if fts_cache is None:
        fts_cache = {}
    elif len(fts_cache) > 50_000:
        fts_cache.clear()

    for z in zones:
        if wd.check_item_deadline():
            break
        z_sw, z_ew = z["start_w"], z["end_w"]
        step = 2 if z.get("cue_kind") in ("opening", "discourse") else 1
        # Collect content tokens in zone
        for i in range(z_sw, z_ew + 1, step):
            if wd.check_item_deadline():
                break
            # Build 4-word expanded window starting at token i
            win_end = min(z_ew, i + 5)
            phrase_raw = source_raw[tokens[i]["cs"] : tokens[win_end]["ce"]]
            exp_cons = norm_cons(rtr.expand_unambiguous_acronyms_for_search(phrase_raw))
            q_words = [w for w in exp_cons.split() if len(w) >= 2 and w not in {"וגו", "וכו", "כתיב", "דכתיב", "שנאמר"}]
            if len(q_words) < 3:
                continue
            # Require >= 2 non-stopword words so common particles don't explode FTS
            sig_words = [w for w in q_words if w not in STOPWORDS_HE]
            if len(sig_words) < 2:
                continue

            fts_terms = sig_words[:4] if len(sig_words) >= 3 else q_words[:4]
            quoted_terms = " ".join(f'"{w}"' for w in fts_terms)
            fts_q = (
                f"NEAR({quoted_terms}, {int(near_distance)})"
                if near_distance > 0 and len(fts_terms) >= 2
                else quoted_terms
            )
            rows = fts_cache.get(fts_q)
            if rows is None:
                try:
                    rows = conn.execute(fts_sql, (fts_q,)).fetchall()
                    fts_cache[fts_q] = rows
                except sqlite3.Error as e:
                    # Malformed FTS5 MATCH expression or transient error: treat as "no hits" without poisoning cache.
                    log.debug("FTS query failed (%s) for %r", e, fts_q)
                    rows = []

            if not rows:
                continue

            best_hit = None
            best_key = (0.0, -99)
            for r_sref, r_he_ref, r_cat, r_he in rows:
                if not r_he or len(r_he) > 20000:
                    continue
                if r_cat == "shem_mishmuel" or str(r_sref).startswith("Shem MiShmuel"):
                    continue
                if hrr.is_non_classical_ref(r_sref):
                    continue
                canon_cat = hrr.citation_category_for_ref(r_sref, r_cat)
                tier, era_year = chron.classify_witness_chronology(r_sref, r_cat or canon_cat)
                if era_year is not None and era_year > 1926:
                    continue
                if z["cue_kind"] in ("opening", "discourse") and (
                    canon_cat == "acharonim_chassidus" or tier >= chron.TIER_LATE_ACHARONIM
                ):
                    continue
                if not compatible_zone_for_ref(z, r_sref, overlap=0.90 if canon_cat == "tanach" else 0.0):
                    continue
                if canon_cat == "tanach" and cm.is_coarse_tanach_ref(r_sref):
                    resolved = resolve_coarse_tanach_ref(conn, r_sref, phrase_raw)
                    if resolved is not None:
                        r_sref, r_he_ref, r_he, _ov_r = resolved
                    elif len(r_he.split()) > 120:
                        continue
                ov = asymmetric_word_overlap(phrase_raw, r_he)
                if not compatible_zone_for_ref(z, r_sref, overlap=ov):
                    continue
                # Strict threshold: >= 0.72 for Tanach/Bavli/Rashi/Midrash, or >= 0.80 in discourse zone
                min_thr = 0.72 if z["cue_kind"] not in ("opening", "discourse") else 0.78
                if ov < min_thr:
                    continue
                norm_cat = _REG.normalize_citation_category(canon_cat)
                skey = (ov, -CLASSICAL_CAT_PRIORITY.get(norm_cat, 50))
                if skey > best_key:
                    best_key = skey
                    best_hit = (r_sref, r_he_ref, canon_cat, r_he, ov)

            if best_hit:
                r_sref, r_he_ref, canon_cat, r_he, ov = best_hit
                k = (z["z_idx"], r_sref)
                if k not in candidates_by_zone_ref:
                    candidates_by_zone_ref[k] = {
                        "z_idx": z["z_idx"],
                        "w_start": i,
                        "w_end": win_end,
                        "sefaria_ref": r_sref,
                        "category": canon_cat,
                        "overlap": ov,
                        "he_text": r_he[:320],
                    }
                else:
                    cur = candidates_by_zone_ref[k]
                    if i <= cur["w_end"] + 2:
                        cur["w_end"] = max(cur["w_end"], win_end)
                        cur["overlap"] = max(cur["overlap"], ov)

    out: list[dict[str, Any]] = []
    for item in candidates_by_zone_ref.values():
        w0, w1 = _strip_edge_tokens(tokens, item["w_start"], item["w_end"])
        if w1 < len(tokens) - 1:
            nxt = tokens[w1 + 1]["raw"].strip(",.;:")
            if nxt in ("וכו'", "וכו׳", "וגו'", "וגו׳"):
                w1 += 1
        cs, ce, ex = trim_char_span(source_raw, tokens[w0]["cs"], tokens[w1]["ce"])
        if len(cm.extract_content_words(ex)) < 3:
            continue
        out.append(
            {
                "w": [w0, w1],
                "cs": cs,
                "ce": ce,
                "exact_text": ex,
                "sefaria_ref": item["sefaria_ref"],
                "category": item["category"],
                "overlap": round(item["overlap"], 3),
                "he_excerpt": item["he_text"],
            }
        )
    out.sort(key=lambda x: (x["w"][0], x["w"][1], x["sefaria_ref"]))
    return out
