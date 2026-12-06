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
from smlib import hebrew_text as ht  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402

log = get_logger("citation_zone_matcher")

# Legacy "narrow" class kept byte-identical: unlike smlib.hebrew_text.DIACRITICS_RE it also deletes
# U+05C6 (nun hafukha) via the \u05C4-\u05C7 range. strip_nikud()/norm_cons() feed persisted
# sqlite/index keys, so their output must not drift.
NIKUD_RE = re.compile(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")
TRAILING_PUNCT_RE = re.compile(r"[,.;:?!\-–—]+$")

CLASSICAL_CAT_PRIORITY: dict[str, int] = {
    "tanach": 0,
    "bavli": 1,
    "yerushalmi": 2,
    "mishnah_tosefta": 3,
    "midrash_aggadah": 4,
    "midrash_halacha": 5,
    "zohar_kabbalah": 6,
    "rishonim": 7,
    "maharal": 8,
    "chassidus_acharonim": 9,
}

# Explicit locus cue tokens/prefixes (normalized consonants + geresh/gershayim preserved in raw check)
RASHI_CUES = {'ברש"י', 'וברש"י', 'פרש"י', 'ופרש"י', 'שפירש"י', 'כפרש"י', 'וכפרש"י', 'דרש"י', 'רש"י'}
RAMBAN_CUES = {'ברמב"ן', 'וברמב"ן', 'דרמב"ן', 'הרמב"ן', 'רמב"ן'}
TOSAFOT_CUES = {"בתוס'", "ובתוס'", "תוס'"}
RAMBAM_CUES = {'ברמב"ם', 'וברמב"ם', 'הרמב"ם', 'דרמב"ם', 'רמב"ם', "מהל'", "בהל'", "ובהל'"}
MIDRASH_CUES = {
    "במדרש", "ובמדרש", 'במד"ר', 'ובמד"ר', 'במ"ר', 'ובמ"ר', 'במדר"ר', "במכילתא",
    "בספרי", "בספרא", "בתנחומא", "ובתנחומא", "בפסיקתא", "ובפסיקתא", "בילקוט", "ובילקוט",
    'ילק"ש', 'שוח"ט', "בפרדר\"א", "באבות דר\"נ",
}
BAVLI_CUES = {'בש"ס', 'ובש"ס', "בגמרא", "ובגמרא", "בגמ'", "ובגמ'", 'ת"ר', "דתניא", "תניא", 'חגי"ר', 'חז"ל'}
YERUSHALMI_CUES = {"בירושלמי", "ובירושלמי", "ירושלמי"}
MISHNAH_CUES = {"במשנה", "ובמשנה", "במשניות", "דתנן", "תנן", "באבות", "בתוספתא", "ובתוספתא"}
ZOHAR_CUES = {
    'בזוה"ק', 'ובזוה"ק', 'זוה"ק', "בזוהר", "ובזוהר", "בתיקונים", 'בת"ז', 'ת"ז',
    "בזה\"ק", "ובזה\"ק", 'האר"י', 'בהאריז"ל', 'אריז"ל', 'האריז"ל', "בכתבי האריז\"ל",
}
MAHARAL_CUES = {'במהר"ל', 'ובמהר"ל', 'המהר"ל', 'מהר"ל', 'בגור אריה', 'בנר מצוה'}
POSEK_CUES = {"בטור", "ובטור", 'בשו"ע', 'ובשו"ע', 'בט"ז', 'ובט"ז', 'במג"א', 'ובמג"א', 'בסמ"ג', 'ובסמ"ג', 'בב"י', "באבודרהם"}
TANACH_CUES = {"כתיב", "דכתיב", "וכתיב", "שנאמר", "ושנאמר", "דכתי'", 'כמ"ש', 'וכמ"ש', "דכמ\"ש", "בפסוק", "ובפסוק"}

ALL_CUE_SETS: list[tuple[str, set[str]]] = [
    ("rashi", RASHI_CUES),
    ("ramban", RAMBAN_CUES),
    ("tosafot", TOSAFOT_CUES),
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

STOPWORDS_HE = {
    "את", "של", "על", "אל", "כי", "אם", "או", "גם", "רק", "כל", "לא", "אין",
    "יש", "הוא", "היא", "הם", "הן", "היה", "הי'", "להיות", "כמו", "כן", "אבל",
    "אך", "עוד", "מה", "מי", "אשר", "בו", "בה", "לו", "לה", "לפי", "ענין", "דבר",
    "הנה", "נראה", "וכו", "וכו'", "וגו", "וגו'", "אמר", "כתיב", "דכתיב", "שנאמר",
}

HILCHOT_ENGLISH_KEYWORDS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("תשובה",), ("Repentance",)),
    (("מלכים", "מלאכים"), ("Kings and Wars",)),
    (("חנוכה", "מגילה"), ("Scroll of Esther and Hanukkah",)),
    (("יסודי",), ("Foundations of the Torah",)),
    (("דעות",), ("Human Dispositions",)),
    (("תלמוד",), ("Torah Study",)),
    (("תפלה", "תפילה"), ("Prayer and the Priestly Blessing",)),
    (("שבת",), ("Sabbath",)),
    (("קידוש", "החדש"), ("Sanctification of the New Month",)),
    (("חמץ", "מצה"), ("Leavened and Unleavened Bread",)),
    (("עבודה", "עכו\"ם", "עכום"), ("Foreign Worship",)),
    (("ביאת", "מקדש"), ("Admission into the Sanctuary",)),
    (("כלי", "המקדש"), ("Vessels of the Sanctuary",)),
    (("קרבן", "פסח"), ("Paschal Offering",)),
    (("תמידין",), ("Daily Offerings",)),
    (("שבועות",), ("Oaths",)),
    (("דבר", "רוצח"), ("Murderer",)),
]


def strip_nikud(text: str) -> str:
    """Strip nikud/cantillation, keep maqaf/paseq/sof-pasuq; ALSO drop U+05C6 (legacy, byte-identical)."""
    return ht.strip_diacritics(text).replace("\u05c6", "")


def norm_cons(text: str) -> str:
    """Search key: maqaf/paseq/sof-pasuq/nun-hafukha -> spaces, strip nikud, Divine-Name normalization,
    non-Hebrew -> spaces. Built on `smlib.hebrew_text.norm_search_consonants` (byte-identical output)."""
    s = ht.norm_search_consonants(text)
    s = s.replace("אלקים", "אלהים").replace("ה'", "יהוה").replace("ה׳", "יהוה")
    return re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", s)).strip()


_INTERNAL_VAV_YOD_RE = re.compile(r"(?<=[\u05D0-\u05EA])[וי](?=[\u05D0-\u05EA])")

ARAMAIC_ABBR_EXPANSIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:^|(?<=\s))קוב[\"״]ה(?=\s|$)"), "קודשא בריך הוא"),
    (re.compile(r"(?:^|(?<=\s))קב[\"״]ה(?=\s|$)"), "הקדוש ברוך הוא"),
    (re.compile(r"(?:^|(?<=\s))ק[\"״]ה(?=\s|$)"), "הקדוש ברוך הוא"),
    (re.compile(r"(?:^|(?<=\s))א[\"״]ר(?=\s|$)"), "אמר רבי"),
    (re.compile(r"(?:^|(?<=\s))א[\"״]ל(?=\s|$)"), "אמר ליה"),
    (re.compile(r"(?:^|(?<=\s))ת[\"״]ר(?=\s|$)"), "תנו רבנן"),
    (re.compile(r"(?:^|(?<=\s))ת[\"״]ש(?=\s|$)"), "תא שמע"),
    (re.compile(r"(?:^|(?<=\s))קמ[\"״]ל(?=\s|$)"), "קא משמע לן"),
    (re.compile(r"(?:^|(?<=\s))ס[\"״]ל(?=\s|$)"), "סבירא לן"),
    (re.compile(r"(?:^|(?<=\s))ה[\"״]נ(?=\s|$)"), "הכי נמי"),
    (re.compile(r"(?:^|(?<=\s))ב[\"״]ה(?=\s|$)"), "בריך הוא"),
    (re.compile(r"(?:^|(?<=\s))מנ[\"״]ל(?=\s|$)"), "מנא לן"),
    (re.compile(r"(?:^|(?<=\s))ה[\"״]מ(?=\s|$)"), "הני מילי"),
    (re.compile(r"(?:^|(?<=\s))ש[\"״]מ(?=\s|$)"), "שמע מינה"),
    (re.compile(r"(?:^|(?<=\s))י[\"״]א(?=\s|$)"), "יש אומרים"),
    (re.compile(r"(?:^|(?<=\s))אוה[\"״]ע(?=\s|$)"), "אומות העולם"),
    (re.compile(r"(?:^|(?<=\s))עכו[\"״]ם(?=\s|$)"), "עובדי כוכבים"),
    (re.compile(r"(?:^|(?<=\s))לה[\"״]ק(?=\s|$)"), "לשון הקודש"),
    (re.compile(r"(?:^|(?<=\s))ע\"?[הע](?:[\"״][ב])?(?=\s|$)"), ""),
]

_ARAMAIC_EQUIV_TOKENS: dict[str, str] = {
    "הקדוש": "קדש",
    "קודשא": "קדש",
    "ברוך": "ברך",
    "בריך": "ברך",
    "שמא": "שם",
    "עלמא": "עלם",
    "עולם": "עלם",
    "אוריתא": "תור",
    "אורייתא": "תור",
    "תורת": "תור",
    "תורה": "תור",
    "נשמתא": "נשם",
    "נשמה": "נשם",
    "מלכא": "מלך",
    "מלין": "מל",
    "מלים": "מל",
    "שמיא": "שם",
    "שמים": "שם",
    "ארעא": "ארץ",
    "בגין": "שבל",
    "מאן": "מי",
    "ליה": "לו",
    "להו": "להם",
    "הכא": "כאן",
    "תמן": "שם",
}


def expand_aramaic_abbrs(text: str) -> str:
    out = text
    for pat, repl in ARAMAIC_ABBR_EXPANSIONS:
        out = pat.sub(repl, out)
    return out


def skeleton_vav_yod(text: str) -> str:
    cons = norm_cons(text)
    words = [
        _INTERNAL_VAV_YOD_RE.sub("", w) if len(w) >= 3 else w
        for w in cons.split()
    ]
    return " ".join(w for w in words if w)


def aramaic_stem_norm(word: str) -> str:
    w = _INTERNAL_VAV_YOD_RE.sub("", word)
    if word in _ARAMAIC_EQUIV_TOKENS:
        return _ARAMAIC_EQUIV_TOKENS[word]
    if len(w) >= 5 and w[0] in ("ד", "ב", "ל", "מ", "ו", "ה"):
        w = w[1:]
    for suf in ("יא", "ייא", "ין", "ים", "ות", "תא"):
        if len(w) >= 5 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    if len(w) >= 4 and w[-1] in ("א", "ה"):
        w = w[:-1]
    return w


def aramaic_skeleton(text: str) -> str:
    expanded = expand_aramaic_abbrs(rtr.expand_unambiguous_acronyms_for_search(text))
    cons = norm_cons(expanded)
    words = [aramaic_stem_norm(w) for w in cons.split() if w]
    return " ".join(w for w in words if w)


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
        if re.search(r"(?:^|\s)(?:ה'|הל'|מהל'|בהל'|ובהל'|הלכות|מהלכות|בהלכות)\s+(?:מלאכים|מלכים|תשובה|חנוכה|מגילה|שבת|יסודי|דעות|תלמוד|תפלה|תפילה|קידוש|חמץ|שופר|לולב|סנהדרין)", win):
            return "rambam"
    if qtok == "ה'" and idx > 0 and _norm_cue_with_quotes(tokens[idx - 1]["raw"]) in {"ובסוף", "בסוף"}:
        # handled at "ובסוף"
        return None
    for kind, cset in ALL_CUE_SETS:
        if qtok in cset or bare in cset:
            return kind
    # Check "א\"ר" + name (often introduces Midrash/Gemara quote)
    if qtok in {'א"ר', 'וא"ר', 'דא"ר'}:
        return "midrash_or_bavli"
    return None


def partition_citation_zones(source_raw: str, tokens: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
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

        ckind = classify_cue_at(tokens, i)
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
        return cat in ("midrash_aggadah", "midrash_halacha", "bavli", "yerushalmi", "mishnah_tosefta") or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "bavli":
        return cat in ("bavli", "mishnah_tosefta") or sref.startswith(("Rashi on ", "Tosafot on ", "Ein Yaakov")) or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "mishnah_tosefta":
        return cat in ("mishnah_tosefta", "bavli") or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "zohar":
        return cat == "zohar_kabbalah" or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "maharal":
        return cat == "maharal" or (cat == "tanach" and overlap >= 0.85)

    if z_kind == "posek":
        return cat in ("rishonim", "acharonim_chassidus") or sref.startswith(("Tur,", "Shulchan Arukh", "Mishneh Torah", "Sefer Mitzvot"))

    if z_kind == "tanach":
        return cat == "tanach"

    # opening / discourse: allow any category!
    return True


def _strip_edge_tokens(tokens: list[dict[str, Any]], w_start: int, w_end: int) -> tuple[int, int]:
    """Ensure clean start/end token trimming without empty punctuation or whitespace."""
    while w_start < w_end and not tokens[w_start]["cons"] and tokens[w_start]["raw"] not in ("\"", "'"):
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


_STOPWORDS_SKEL = STOPWORDS_HE | {
    _INTERNAL_VAV_YOD_RE.sub("", w) if len(w) >= 3 else w
    for w in STOPWORDS_HE
}


def _word_overlap_core(q_str: str, t_str: str, stop_words: set[str]) -> float:
    q_words = [w for w in q_str.split() if w]
    t_words = set(t_str.split())
    if not q_words or not t_words:
        return 0.0
    if len(q_words) < 3:
        if len(q_words) == 2 and " ".join(q_words) in t_str:
            return 0.92
        if len(q_words) == 2 and all(w in t_words for w in q_words):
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
    w_score = sum(1 for w in content_q if w in t_words) / len(content_q)
    return max(sh_score, 0.85 * w_score if sh_score > 0.25 else 0.7 * w_score)


_ARAMAIC_STOPWORDS_SKEL: set[str] = {
    aramaic_stem_norm(w) for w in _STOPWORDS_SKEL if len(aramaic_stem_norm(w)) >= 1
}


def asymmetric_word_overlap(phrase_text: str, target_he: str) -> float:
    expanded_q = expand_aramaic_abbrs(rtr.expand_unambiguous_acronyms_for_search(phrase_text))
    expanded_t = expand_aramaic_abbrs(target_he)
    q_cons = norm_cons(expanded_q)
    t_cons = norm_cons(target_he)
    exact_sc = _word_overlap_core(q_cons, t_cons, STOPWORDS_HE)
    skel_sc = _word_overlap_core(skeleton_vav_yod(q_cons), skeleton_vav_yod(t_cons), _STOPWORDS_SKEL)
    aram_sc = _word_overlap_core(
        aramaic_skeleton(expanded_q),
        aramaic_skeleton(expanded_t),
        _ARAMAIC_STOPWORDS_SKEL,
    )
    return round(max(exact_sc, 0.96 * skel_sc, 0.91 * aram_sc), 3)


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
                if z["cue_kind"] in ("rashi", "ramban", "tosafot", "rambam", "midrash", "yerushalmi", "bavli", "zohar", "maharal", "tanach"):
                    score += 0.04
                if score > best_score:
                    best_score = score
                    best_tok_range = (wi, wj)

    if not best_tok_range:
        return None

    wi, wj = best_tok_range
    # Extend trailing "וכו'" / "וגו'" if immediately following the matched quote in the same zone
    if wj + 1 < len(tokens):
        nxt_raw = tokens[wj + 1]["raw"].strip(",.;:")
        if nxt_raw in ("וכו'", "וכו׳", "וגו'", "וגו׳"):
            wj += 1

    cs, ce, ex = trim_char_span(source_raw, tokens[wi]["cs"], tokens[wj]["ce"])
    return cs, ce, ex, round(min(1.0, best_score), 3)


def scan_fts_candidates_in_segment(
    conn: sqlite3.Connection,
    source_raw: str,
    zones: list[dict[str, Any]],
    tokens: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Deterministically scan each zone with 4-word FTS5 queries against `local_db/sefaria.sqlite`
    (containing full 39-book Tanach + Bavli + Midrash + Zohar + Rishonim), returning
    merged word-span candidates `w: [start_w, end_w]`.
    """
    candidates_by_zone_ref: dict[tuple[int, str], dict[str, Any]] = {}

    for z in zones:
        z_sw, z_ew = z["start_w"], z["end_w"]
        # Collect content tokens in zone
        for i in range(z_sw, z_ew + 1):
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
            fts_q = " ".join(f'"{w}"' for w in fts_terms)
            try:
                rows = conn.execute(
                    """
                    SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
                    FROM segments_fts f
                    JOIN segments s ON s.sefaria_ref = f.sefaria_ref
                    WHERE f.he_consonants MATCH ?
                    LIMIT 16
                    """,
                    (fts_q,),
                ).fetchall()
            except sqlite3.Error as e:
                # Malformed FTS5 MATCH expression or missing index: treat as "no hits", but log it.
                log.debug("FTS query failed (%s) for %r", e, fts_q)
                rows = []

            if not rows:
                continue

            best_hit = None
            best_key = (0.0, -99)
            for r_sref, r_he_ref, r_cat, r_he in rows:
                if hrr.is_non_classical_ref(r_sref):
                    continue
                canon_cat = hrr.citation_category_for_ref(r_sref, r_cat)
                if not compatible_zone_for_ref(z, r_sref, overlap=0.90 if canon_cat == "tanach" else 0.0):
                    continue
                ov = asymmetric_word_overlap(phrase_raw, r_he)
                if not compatible_zone_for_ref(z, r_sref, overlap=ov):
                    continue
                # Strict threshold: >= 0.72 for Tanach/Bavli/Rashi/Midrash, or >= 0.80 in discourse zone
                min_thr = 0.72 if z["cue_kind"] not in ("opening", "discourse") else 0.78
                if ov < min_thr:
                    continue
                skey = (ov, -CLASSICAL_CAT_PRIORITY.get(canon_cat, 50))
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
