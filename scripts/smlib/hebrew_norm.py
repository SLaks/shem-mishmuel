"""Unified Rabbinic/Chassidic Hebrew & Aramaic text normalization, abbreviation expansion,
orthographic/morphological stemming, gematria, and excerpt centering.

Pure Python stdlib. Loads canonical linguistic tables from `web/matching-lexicon.json`
so Python retrieval/indexing/validation and frontend JS search share one lexicon.
Built on top of `smlib.hebrew_text` (maqaf/paseq/sof-pasuq safe).
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from .hebrew_text import clean_he, clean_html, norm_search_consonants, strip_diacritics

__all__ = [
    "LEXICON_PATH",
    "FINAL_LETTER_TRANS",
    "STOPWORDS_HE",
    "STOPWORDS_SKEL",
    "ARAMAIC_STOPWORDS_SKEL",
    "load_matching_lexicon",
    "norm_quotes",
    "fold_final_letters",
    "expand_divine_name",
    "expand_piotrkow_contractions",
    "expand_search_abbreviations",
    "norm_cons",
    "norm_search_text",
    "norm_client_query",
    "skeleton_vav_yod",
    "skeleton_word_clean",
    "strip_proclitics",
    "is_valid_proclitic_prefix",
    "canonical_prefix_free_stem",
    "strip_proclitic_prefix",
    "matches_with_proclitics",
    "expand_proclitic_stem_map",
    "expand_proclitic_options_map",
    "point_proclitic_prefix",
    "deduplicate_proclitic_aliases",
    "core_hebrew_stem",
    "aramaic_stem_norm",
    "aramaic_skeleton",
    "stem_hebrew_word",
    "tokenize_hebrew",
    "parse_hebrew_gematria",
    "parse_canonical_hebrew_gematria",
    "parse_spelled_hebrew_letter_numeral",
    "int_to_hebrew_gematria",
    "is_phonologically_impossible_nikud",
    "repair_impossible_phonological_nikud",
    "strip_spurious_leading_dagesh",
    "center_excerpt",
    "center_chiddush_excerpt",
    "check_excerpt_footnote_entailment",
]

ROOT = Path(__file__).resolve().parents[2]
LEXICON_PATH = ROOT / "web" / "matching-lexicon.json"

NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")
_INTERNAL_VAV_YOD_RE = re.compile(r"(?<=[\u05D0-\u05EA])[וי](?=[\u05D0-\u05EA])")
_WS_RE = re.compile(r"\s+")

FINAL_LETTER_TRANS = str.maketrans({"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ"})

_GEM_VALUES: dict[str, int] = {
    "א": 1,
    "ב": 2,
    "ג": 3,
    "ד": 4,
    "ה": 5,
    "ו": 6,
    "ז": 7,
    "ח": 8,
    "ט": 9,
    "י": 10,
    "כ": 20,
    "ך": 20,
    "ל": 30,
    "מ": 40,
    "ם": 40,
    "נ": 50,
    "ן": 50,
    "ס": 60,
    "ע": 70,
    "פ": 80,
    "ף": 80,
    "צ": 90,
    "ץ": 90,
    "ק": 100,
    "ר": 200,
    "ש": 300,
    "ת": 400,
}

_GEM_FORMAT_VALS: tuple[tuple[int, str], ...] = (
    (400, "ת"),
    (300, "ש"),
    (200, "ר"),
    (100, "ק"),
    (90, "צ"),
    (80, "פ"),
    (70, "ע"),
    (60, "ס"),
    (50, "נ"),
    (40, "מ"),
    (30, "ל"),
    (20, "כ"),
    (10, "י"),
    (9, "ט"),
    (8, "ח"),
    (7, "ז"),
    (6, "ו"),
    (5, "ה"),
    (4, "ד"),
    (3, "ג"),
    (2, "ב"),
    (1, "א"),
)

_DEFAULT_STOPWORDS: frozenset[str] = frozenset(
    {
        "את",
        "של",
        "על",
        "אל",
        "כי",
        "אם",
        "או",
        "גם",
        "רק",
        "כל",
        "לא",
        "אין",
        "יש",
        "הוא",
        "היא",
        "הם",
        "הן",
        "היה",
        "הי'",
        "להיות",
        "כמו",
        "כן",
        "אבל",
        "אך",
        "עוד",
        "מה",
        "מי",
        "אשר",
        "בו",
        "בה",
        "לו",
        "לה",
        "לפי",
        "ענין",
        "דבר",
        "הנה",
        "נראה",
        "וכו",
        "וכו'",
        "וגו",
        "וגו'",
        "אמר",
        "כתיב",
        "דכתיב",
        "שנאמר",
    }
)


@lru_cache(maxsize=4)
def _load_lexicon_cached(resolved_path: str) -> dict[str, Any]:
    p = Path(resolved_path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def load_matching_lexicon(path: Path | None = None) -> dict[str, Any]:
    """Load the canonical cross-language matching lexicon (`web/matching-lexicon.json`)."""
    p = path if path is not None else LEXICON_PATH
    return _load_lexicon_cached(str(p.resolve()))


def norm_quotes(text: str | None) -> str:
    """Normalize Hebrew gershayim/geresh and doubled ASCII apostrophes to ASCII quotes."""
    if not text:
        return ""
    return text.replace("״", '"').replace("''", '"').replace("׳", "'")


def fold_final_letters(text: str | None) -> str:
    """Map Hebrew final letters (ךםןףץ) to their medial forms (כמנפצ)."""
    return (text or "").translate(FINAL_LETTER_TRANS)


@lru_cache(maxsize=1)
def _compiled_maps() -> dict[str, Any]:
    lex = load_matching_lexicon()
    div_map: dict[str, str] = dict(
        lex.get("divine_name_tokens")
        or {
            "אלקים": "אלהים",
            "אלוקים": "אלהים",
            "ה'": "יהוה",
            "ה׳": "יהוה",
        }
    )
    piot_map: dict[str, str] = {norm_quotes(k): v for k, v in (lex.get("piotrkow_contractions") or {}).items()}
    abbr_map: dict[str, str] = {norm_quotes(k): v for k, v in (lex.get("search_abbreviations") or {}).items()}
    aram_map: dict[str, str] = dict(lex.get("aramaic_hebrew_equivalents") or {})
    stop_raw = set(lex.get("stopwords_he") or _DEFAULT_STOPWORDS)
    stop_cons: set[str] = set()
    for sw in stop_raw:
        stop_cons.add(sw)
        c = re.sub(r"[^\u05D0-\u05EA]", "", norm_search_consonants(sw))
        if c:
            stop_cons.add(c)
    intro_phrases = tuple(
        sorted((norm_quotes(p) for p in (lex.get("intro_strip_phrases") or ())), key=len, reverse=True)
    )

    # Build compiled longest-first token patterns (safe Hebrew word boundaries)
    piot_sorted = sorted(piot_map.keys(), key=len, reverse=True)
    piot_re = (
        re.compile(r"(?<![\u05D0-\u05EA])(" + "|".join(re.escape(k) for k in piot_sorted) + r")(?![\u05D0-\u05EA])")
        if piot_sorted
        else None
    )

    abbr_sorted = sorted(abbr_map.keys(), key=len, reverse=True)
    abbr_re = (
        re.compile(
            r"(?<![\u05D0-\u05EA\"'])(" + "|".join(re.escape(k) for k in abbr_sorted) + r")(?![\u05D0-\u05EA\"'])"
        )
        if abbr_sorted
        else None
    )

    # Divine-name boundary regex preserving `אלקים` -> `אלהים` and `ה'` -> `יהוה`
    div_norm_map = {norm_quotes(k): v for k, v in div_map.items()}
    div_sorted = sorted(div_norm_map.keys(), key=len, reverse=True)
    div_re = (
        re.compile(r"(?<![\u05D0-\u05EA])(" + "|".join(re.escape(k) for k in div_sorted) + r")(?![\u05D0-\u05EA\"'])")
        if div_sorted
        else None
    )

    return {
        "div_map": div_norm_map,
        "div_re": div_re,
        "piot_map": piot_map,
        "piot_re": piot_re,
        "abbr_map": abbr_map,
        "abbr_re": abbr_re,
        "aram_map": aram_map,
        "stopwords": frozenset(stop_cons),
        "intro_phrases": intro_phrases,
    }


STOPWORDS_HE: frozenset[str] = _compiled_maps()["stopwords"]
STOPWORDS_SKEL: frozenset[str] = frozenset(_INTERNAL_VAV_YOD_RE.sub("", w) if len(w) >= 3 else w for w in STOPWORDS_HE)


_DIVINE_STANDALONE_RE = re.compile(r"(?<![\u05D0-\u05EA\"'])((?:ו[בכלמש]?|[בכלמש])?)ה['׳](?![\u05D0-\u05EA\"'])")


def expand_divine_name(text: str | None, *, include_elokim: bool = True) -> str:
    """Replace standalone & proclitic Divine-Name abbreviations (`ה'`, `בה'`, `וה'`, ...) cleanly."""
    if not text:
        return ""
    s = _DIVINE_STANDALONE_RE.sub(r"\1יהוה", text)
    if include_elokim:
        s = s.replace("אלקים", "אלהים").replace("אלוקים", "אלהים")
    return s


def expand_piotrkow_contractions(text: str | None) -> str:
    """Expand Piotrkow printed geresh contractions (e.g. `הי'`, `שיהי'`, `אפי'`, `בחי'`)."""
    s = norm_quotes(text)
    if not s:
        return ""
    cm = _compiled_maps()
    pat = cm["piot_re"]
    if pat is None:
        return s
    mp = cm["piot_map"]
    return pat.sub(lambda m: mp.get(m.group(1), m.group(1)), s)


def expand_search_abbreviations(text: str | None, *, include_aramaic: bool = True) -> str:
    """Expand unambiguous Rabbinic & Aramaic acronyms plus Piotrkow contractions for search."""
    s = expand_piotrkow_contractions(text)
    if not s:
        return ""
    cm = _compiled_maps()
    pat = cm["abbr_re"]
    if pat is not None:
        mp = cm["abbr_map"]
        # Legacy compatibility: `ב"ה` / `קוב"ה` etc. only suppressed if caller asks include_aramaic=False
        aram_only = {
            'קוב"ה',
            'קב"ה',
            'ת"ר',
            'ת"ש',
            'קמ"ל',
            'ה"נ',
            'ב"ה',
            'מנ"ל',
            'ה"מ',
            'ש"מ',
            'א"ל',
            'וא"ל',
            'ס"ד',
            'מ"ד',
            'למ"ד',
            'דמ"ד',
        }
        s = pat.sub(
            lambda m: (
                m.group(1) if (not include_aramaic and m.group(1) in aram_only) else mp.get(m.group(1), m.group(1))
            ),
            s,
        )
    return _WS_RE.sub(" ", s).strip()


def norm_cons(text: str | None) -> str:
    """Unified HTML-stripped, maqaf-safe consonantal search key with Divine-Name normalization."""
    return expand_divine_name(norm_search_consonants(clean_html(text or "")))


def norm_search_text(
    text: str | None,
    *,
    expand_abbr: bool = False,
    normalize_divine: bool = True,
    fold_finals: bool = False,
) -> str:
    """Canonical maqaf-safe Hebrew consonantal normalization for search and overlap scoring.

    Steps:
      1. `clean_he` (strips HTML tags, entities, bidi marks).
      2. Optional abbreviation + Piotrkow contraction expansion (`expand_abbr=True`).
      3. `norm_search_consonants` (converts maqaf/paseq/sof-pasuq/nun-hafukha to spaces, strips nikud).
      4. Optional Divine-Name unification (`אלקים`->`אלהים`, `ה'`->`יהוה`, `יי`->`יהוה`).
      5. Strip remaining non-Hebrew symbols and collapse whitespace.
      6. Optional final-letter folding (`fold_finals=True`).
    """
    if not text:
        return ""
    s = strip_diacritics(clean_he(text))
    if expand_abbr:
        s = expand_search_abbreviations(s)
    s = norm_quotes(norm_search_consonants(s))
    if normalize_divine:
        s = expand_divine_name(s, include_elokim=False)
        cm = _compiled_maps()
        d_re = cm["div_re"]
        d_mp = cm["div_map"]
        if d_re is not None:
            s = d_re.sub(lambda m: d_mp.get(m.group(1), m.group(1)), s)
    s = _WS_RE.sub(" ", NON_HEB_RE.sub(" ", s)).strip()
    if fold_finals:
        s = fold_final_letters(s)
    return s


def norm_client_query(text: str | None) -> list[dict[str, Any]]:
    """Tokenize a client search query preserving acronym identity (`רש\"י`) alongside expanded forms.

    Never mutates `norm_search_text()` defaults; provides explicit cross-runtime parity with
    `web/search-matcher.ts` (`tokenizeClientQuery`).
    """
    if not text:
        return []
    cleaned = norm_quotes(strip_diacritics(clean_he(text)))
    if not cleaned.strip():
        return []
    cm = _compiled_maps()
    abbr_map: dict[str, str] = cm["abbr_map"]
    piot_map: dict[str, str] = cm["piot_map"]
    tokens: list[dict[str, Any]] = []
    for raw_tok in cleaned.split():
        tok = raw_tok.strip(".,;:?!()[]–—- ")
        if not tok:
            continue
        has_quote = '"' in tok or "'" in tok
        cons = norm_search_text(tok.replace('"', "").replace("'", ""), expand_abbr=False)
        if not cons:
            continue
        skel = skeleton_vav_yod(cons)
        expanded_cons = ""
        if has_quote:
            exp = abbr_map.get(tok) or piot_map.get(tok)
            if not exp and len(tok) >= 4 and tok[0] in _SINGLE_PROCLITICS:
                rest = tok[1:]
                sub_exp = abbr_map.get(rest) or piot_map.get(rest)
                if sub_exp:
                    exp = f"{tok[0]}{sub_exp}"
            if exp:
                expanded_cons = norm_search_text(exp, expand_abbr=False)
        tokens.append(
            {
                "raw": tok,
                "is_acronym": bool('"' in tok and len(cons) >= 2),
                "cons": cons,
                "skel": skel,
                "expanded_cons": expanded_cons if expanded_cons != cons else "",
            }
        )
    return tokens


def skeleton_word_clean(word: str) -> str:
    """Fast internal vav/yod strip for an already-normalized consonantal Hebrew token."""
    return _INTERNAL_VAV_YOD_RE.sub("", word) if len(word) >= 3 else word


def skeleton_vav_yod(text: str | None) -> str:
    """Strip internal vav/yod on Hebrew words >= 3 chars while preserving maqaf spaces and 2-char words."""
    cons = norm_search_text(text)
    words = [skeleton_word_clean(w) for w in cons.split()]
    return " ".join(w for w in words if w)


_SINGLE_PROCLITICS = frozenset({"ה", "ו", "ב", "ל", "מ", "ש", "כ", "ד"})
_DOUBLE_PROCLITICS = frozenset(
    {
        "וה",
        "וב",
        "ול",
        "ומ",
        "וש",
        "וכ",
        "וד",
        "שב",
        "של",
        "שמ",
        "שה",
        "שכ",
        "דב",
        "דל",
        "דמ",
        "דה",
        "דכ",
        "כב",
        "כד",
        "כה",
        "כמ",
        "כש",
        "בה",
        "בכ",
        "בש",
        "לה",
        "לכ",
        "למ",
        "מה",
        "מב",
        "מד",
        "מל",
        "מש",
    }
)
_TRIPLE_PROCLITICS = frozenset(
    {f"ו{p}" for p in _DOUBLE_PROCLITICS if not p.startswith("ו")}
    | {f"{a}{b}ה" for a in ("ש", "ד") for b in ("ב", "כ", "ל", "מ")}
    | {"כשב", "כשה", "כשל", "כשמ", "לכש"}
)
_GUTTURALS = frozenset({"א", "ה", "ח", "ע", "ר"})
_BUMAP = frozenset({"ב", "ו", "מ", "פ"})
_SHIN_SIN_CONFLICT_LETTERS = frozenset({"א", "ה", "ח", "ע", "ר"})


def is_valid_proclitic_prefix(prefix: str) -> bool:
    """Return True if `prefix` is empty or a valid 1-3 letter Hebrew/Aramaic proclitic stack."""
    if not prefix:
        return True
    if len(prefix) == 1:
        return prefix in _SINGLE_PROCLITICS
    if len(prefix) == 2:
        return prefix in _DOUBLE_PROCLITICS
    if len(prefix) == 3:
        return prefix in _TRIPLE_PROCLITICS
    return False


def _hebrew_letter_count(token: str) -> int:
    return len(re.findall(r"[\u05D0-\u05EA]", token or ""))


def _norm_token_for_prefix(token: str) -> str:
    return norm_quotes(strip_diacritics(token or "")).strip()


def canonical_prefix_free_stem(
    token: str,
    *,
    min_core_len: int = 2,
    known_roots: Collection[str] = (),
) -> str:
    """Strip the longest valid 1-3 letter proclitic prefix preserving internal quotes/geresh.

    If `token` is multi-word (e.g. `"גור אריה"`, `"בגור אריה"`), strips proclitics on the
    first word while keeping the trailing words intact. When `known_roots` is provided,
    protects exact known root stems so root-initial letters are never stripped.
    """
    norm = _norm_token_for_prefix(token)
    if not norm:
        return ""
    roots_norm = {_norm_token_for_prefix(r) for r in known_roots if r} if known_roots else set()
    if roots_norm and norm in roots_norm:
        return norm
    parts = norm.split()
    first = parts[0]
    best = first
    for plen in (3, 2, 1):
        if len(first) <= plen:
            continue
        pref = first[:plen]
        rest = first[plen:]
        if not rest or rest[0] in ('"', "'"):
            continue
        if is_valid_proclitic_prefix(pref) and _hebrew_letter_count(rest) >= min_core_len:
            cand = rest if len(parts) == 1 else " ".join([rest] + parts[1:])
            if roots_norm and cand not in roots_norm and first in roots_norm:
                continue
            best = rest
            break
    if len(parts) == 1:
        return best
    return " ".join([best] + parts[1:])


def _match_single_word_proclitic(
    word: str,
    known_words: Collection[str],
    *,
    allow_leading_he_drop: bool = True,
) -> tuple[str, str] | None:
    if not word:
        return None
    if word in known_words:
        return "", word
    for plen in (1, 2, 3):
        if len(word) <= plen:
            continue
        pref = word[:plen]
        rest = word[plen:]
        if not rest or rest[0] in ('"', "'") or not is_valid_proclitic_prefix(pref):
            continue
        if rest in known_words:
            return pref, rest
        if allow_leading_he_drop and pref[-1] in ("ב", "כ", "ל"):
            he_rest = "ה" + rest
            if he_rest in known_words:
                return pref, he_rest
    return None


def strip_proclitic_prefix(
    token: str,
    known_stems: Collection[str],
    *,
    allow_leading_he_drop: bool = True,
) -> tuple[str, str] | None:
    """Match single- or multi-word `token` against `known_stems` with 0-3 proclitic letters.

    Checks shortest prefix first so an exact unprefixed stem wins over an accidental strip.
    Also handles `ב/כ/ל` + absorbed definite `ה` when `allow_leading_he_drop=True`.
    Returns `(prefix, matched_stem)` or `None`.
    """
    norm = _norm_token_for_prefix(token)
    if not norm:
        return None
    stem_set = known_stems if isinstance(known_stems, (set, frozenset)) else set(known_stems)
    if norm in stem_set:
        return "", norm
    parts = norm.split()
    if len(parts) == 1:
        return _match_single_word_proclitic(norm, stem_set, allow_leading_he_drop=allow_leading_he_drop)
    tail = " " + " ".join(parts[1:])
    matching_first_words = {s[: -len(tail)] for s in stem_set if s.endswith(tail) and len(s) > len(tail)}
    if not matching_first_words:
        return None
    res = _match_single_word_proclitic(parts[0], matching_first_words, allow_leading_he_drop=allow_leading_he_drop)
    if res is None:
        return None
    return res[0], res[1] + tail


def matches_with_proclitics(token: str, stems: Collection[str]) -> bool:
    """Return True if `token` matches any entry in `stems` with 0-3 valid proclitic prefixes."""
    return strip_proclitic_prefix(token, stems) is not None


def expand_proclitic_stem_map(
    token: str,
    stem_map: Mapping[str, str],
    *,
    exceptions: Mapping[str, str] | None = None,
    allow_leading_he_drop: bool = False,
) -> str | None:
    """Expand `token` using a prefix-free `stem_map`, reattaching any valid 0-3 letter proclitic prefix."""
    norm = _norm_token_for_prefix(token)
    if not norm:
        return None
    if exceptions and norm in exceptions:
        return exceptions[norm]
    hit = strip_proclitic_prefix(norm, stem_map.keys(), allow_leading_he_drop=allow_leading_he_drop)
    if hit is None:
        return None
    prefix, stem = hit
    base_exp = stem_map[stem]
    return f"{prefix}{base_exp}" if prefix else base_exp


def expand_proclitic_options_map(
    token: str,
    options_map: Mapping[str, Sequence[str]],
    *,
    exceptions: Mapping[str, Sequence[str]] | None = None,
    allow_leading_he_drop: bool = False,
) -> list[str] | None:
    """Expand polysemous `token` using a prefix-free `options_map`, prefixing every candidate option."""
    norm = _norm_token_for_prefix(token)
    if not norm:
        return None
    if exceptions and norm in exceptions:
        return list(exceptions[norm])
    hit = strip_proclitic_prefix(norm, options_map.keys(), allow_leading_he_drop=allow_leading_he_drop)
    if hit is None:
        return None
    prefix, stem = hit
    opts = options_map[stem]
    return [f"{prefix}{opt}" if prefix else str(opt) for opt in opts]


def _split_first_pointed_cluster(pointed: str) -> tuple[str, str, str]:
    """Split `pointed` into `(first_letter, first_marks, remainder)`."""
    if not pointed:
        return "", "", ""
    c0 = pointed[0]
    idx = 1
    marks: list[str] = []
    while (
        idx < len(pointed)
        and "\u0591" <= pointed[idx] <= "\u05c7"
        and pointed[idx] not in ("\u05be", "\u05c0", "\u05c3", "\u05c6")
    ):
        marks.append(pointed[idx])
        idx += 1
    return c0, "".join(marks), pointed[idx:]


def point_proclitic_prefix(prefix: str, pointed_stem: str) -> str:
    """Algorithmically vocalize `prefix` (0-3 proclitic letters) onto `pointed_stem`.

    Strictly verifies consonant lock (`strip_diacritics(out) == prefix + strip_diacritics(pointed_stem)`);
    raises `ValueError` if any consonant would drift.
    """
    if not pointed_stem:
        raise ValueError("pointed_stem must be non-empty")
    if not prefix:
        return pointed_stem
    if not is_valid_proclitic_prefix(prefix):
        raise ValueError(f"Invalid proclitic prefix: {prefix!r}")

    expected_cons = prefix + strip_diacritics(pointed_stem)
    cur = pointed_stem

    for idx_rev, p_ch in enumerate(reversed(prefix)):
        is_outermost = idx_rev == len(prefix) - 1
        c0, m0, rest = _split_first_pointed_cluster(cur)
        has_shva = "\u05b0" in m0
        has_chataf_segol = "\u05b1" in m0
        has_chataf_patach = "\u05b2" in m0
        has_chataf_qamats = "\u05b3" in m0

        if p_ch == "ו":
            if c0 in _BUMAP or has_shva:
                p_pointed = "ו\u05bc"
                # Word-medial BUMAP stops lose initial dagesh kal after shuruk unless doubled.
                if "\u05bc" in m0 and c0 in ("ב", "כ", "פ", "ת", "ג", "ד"):
                    cur = c0 + m0.replace("\u05bc", "") + rest
            elif c0 == "י" and has_shva:
                p_pointed = "ו\u05b4"
                cur = c0 + m0.replace("\u05b0", "") + rest
            else:
                p_pointed = "ו\u05b0"
        elif p_ch == "ה":
            if c0 in ("א", "ר"):
                p_pointed = "ה\u05b8"
            elif c0 in ("ה", "ח"):
                if has_chataf_patach or has_chataf_qamats or "\u05b8" in m0:
                    p_pointed = "ה\u05b6"
                else:
                    p_pointed = "ה\u05b7"
            elif c0 == "ע":
                if "\u05b8" in m0 and len(strip_diacritics(cur)) >= 3 and "\u05b9" not in m0:
                    p_pointed = "ה\u05b6"
                else:
                    p_pointed = "ה\u05b8"
            else:
                p_pointed = "ה\u05b7"
                if "\u05bc" not in m0:
                    cur = c0 + "\u05bc" + m0 + rest
        elif p_ch == "מ":
            if c0 in _GUTTURALS:
                p_pointed = "מ\u05b5"
            else:
                p_pointed = "מ\u05b4"
                if "\u05bc" not in m0:
                    cur = c0 + "\u05bc" + m0 + rest
        elif p_ch == "ש":
            p_pointed = "ש\u05c1\u05b6"
            if c0 not in _SHIN_SIN_CONFLICT_LETTERS and "\u05bc" not in m0:
                cur = c0 + "\u05bc" + m0 + rest
        elif p_ch in ("ב", "כ", "ל", "ד"):
            dagesh = "\u05bc" if (is_outermost and p_ch in ("ב", "כ", "ד")) else ""
            if c0 == "י" and has_shva:
                vowel = "\u05b4"
                cur = c0 + m0.replace("\u05b0", "") + rest
            elif has_shva:
                vowel = "\u05b4"
                if "\u05bc" in m0 and c0 in ("ב", "ג", "ד", "כ", "פ", "ת"):
                    cur = c0 + m0.replace("\u05bc", "") + rest
            elif has_chataf_segol:
                vowel = "\u05b6"
            elif has_chataf_patach:
                vowel = "\u05b7"
            elif has_chataf_qamats:
                vowel = "\u05b8"
            else:
                vowel = "\u05b0"
            p_pointed = f"{p_ch}{dagesh}{vowel}"
        else:
            raise ValueError(f"Unsupported proclitic char: {p_ch!r}")

        cur = p_pointed + cur

    if strip_diacritics(cur) != expected_cons:
        raise ValueError(
            f"point_proclitic_prefix consonant lock failed: {strip_diacritics(cur)!r} != {expected_cons!r}"
        )
    return cur


def deduplicate_proclitic_aliases(
    aliases: Iterable[str],
    *,
    known_roots: Iterable[str] = (),
    min_core_len: int = 2,
) -> list[str]:
    """Collapse proclitic-prefixed Hebrew aliases into canonical prefix-free forms.

    Uses shortest-stem clustering plus optional `known_roots` so root-initial letters like
    `מהר"ל` or `מדרש` or `כלי יקר` are never over-stripped, while all proclitic variants
    (`המהר"ל`, `במהר"ל`, `ובמהר"ל`, `בכלי יקר`, `כבמדרש`) collapse cleanly onto the base form.
    """
    cleaned = list(dict.fromkeys(_norm_token_for_prefix(a) for a in aliases if _norm_token_for_prefix(a)))
    root_pool = {_norm_token_for_prefix(r) for r in known_roots if _norm_token_for_prefix(r)}

    # Sort shortest-first (word count, letter count, raw length, original order) to discover minimal stems.
    indexed = sorted(
        enumerate(cleaned),
        key=lambda item: (len(item[1].split()), _hebrew_letter_count(item[1]), len(item[1]), item[0]),
    )
    kept_set: set[str] = set()
    stem_for_idx: dict[int, str] = {}
    for orig_idx, al in indexed:
        # 1. Check if `al` is a prefixed form of an explicit known root or already-kept shorter stem.
        pool = kept_set | root_pool
        m = strip_proclitic_prefix(al, pool, allow_leading_he_drop=True)
        if m is not None and _hebrew_letter_count(m[1]) >= min_core_len:
            kept_set.add(m[1])
            stem_for_idx[orig_idx] = m[1]
            continue
        kept_set.add(al)
        stem_for_idx[orig_idx] = al

    out: list[str] = []
    seen: set[str] = set()
    for orig_idx in range(len(cleaned)):
        st = stem_for_idx[orig_idx]
        if st not in seen:
            seen.add(st)
            out.append(st)
    return out


def strip_proclitics(word: str, *, max_strip: int = 2, min_stem_len: int = 3) -> str:
    """Strip up to 2 Rabbinic/Hebrew proclitic prefix letters while keeping >= `min_stem_len` letters."""
    w = re.sub(r"[^\u05D0-\u05EA]", "", word or "")
    if len(w) <= min_stem_len:
        return w
    if max_strip >= 2 and len(w) - 2 >= min_stem_len and w[:2] in _DOUBLE_PROCLITICS:
        return w[2:]
    if max_strip >= 1 and len(w) - 1 >= min_stem_len and w[0] in _SINGLE_PROCLITICS:
        return w[1:]
    return w


def core_hebrew_stem(word: str, *, fold_finals: bool = False) -> str:
    """Return >=3-char consonantal stem stripping proclitics, verbal prefixes, and plural/possessive suffixes."""
    w = re.sub(r"[^\u05D0-\u05EA]", "", word or "")
    if fold_finals:
        w = fold_final_letters(w)
    if len(w) <= 3:
        return w
    if len(w) >= 6 and w[0] in ("ו", "ש") and w[1:3] in ("הת", "מת", "מש", "הש", "נת"):
        w = w[1:]
    for pref in ("הת", "מת", "נת", "תת", "מש", "הש"):
        if len(w) - len(pref) >= 4 and w.startswith(pref):
            w = w[len(pref) :]
            break
    else:
        w = strip_proclitics(w, max_strip=2, min_stem_len=3)
    sufs = (
        "יהון",
        "יכון",
        "יהו",
        "יים",
        "יהם",
        "יהן",
        "יכם",
        "יכן",
        "ות",
        "ים",
        "ין",
        "יה",
        "הם",
        "הן",
        "כם",
        "כן",
        "נו",
        "ו",
        "ה",
        "י",
        "א",
    )
    if fold_finals:
        sufs = tuple(fold_final_letters(sf) for sf in sufs)
    for suf in sufs:
        if len(w) - len(suf) >= 3 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    return w


def aramaic_stem_norm(word: str) -> str:
    """Normalize a single Hebrew/Aramaic word to its skeleton/equivalent stem."""
    w_clean = re.sub(r"[^\u05D0-\u05EA]", "", word or "")
    aram_map = _compiled_maps()["aram_map"]
    if w_clean in aram_map:
        return aram_map[w_clean]
    if len(w_clean) >= 4 and w_clean[0] in ("ד", "ב", "ל", "מ", "ו", "ה") and w_clean[1:] in aram_map:
        return aram_map[w_clean[1:]]
    w = _INTERNAL_VAV_YOD_RE.sub("", w_clean)
    if w in aram_map:
        return aram_map[w]
    if len(w) >= 5 and w[0] in ("ד", "ב", "ל", "מ", "ו", "ה"):
        w = w[1:]
        if w in aram_map:
            return aram_map[w]
    for suf in ("יא", "ייא", "ין", "ים", "ות", "תא"):
        if len(w) >= 5 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    if len(w) >= 4 and w[-1] in ("א", "ה"):
        w = w[:-1]
    return w


def aramaic_skeleton(text: str | None) -> str:
    """Normalize an entire Hebrew/Aramaic passage into space-separated Aramaic/skeleton stems."""
    expanded = expand_search_abbreviations(text)
    cons = norm_search_text(expanded)
    words = [aramaic_stem_norm(w) for w in cons.split() if w]
    return " ".join(w for w in words if w)


ARAMAIC_STOPWORDS_SKEL: frozenset[str] = frozenset(
    aramaic_stem_norm(w) for w in STOPWORDS_SKEL if len(aramaic_stem_norm(w)) >= 1
)


def stem_hebrew_word(
    word: str,
    *,
    aramaic: bool = False,
    skeleton: bool = True,
    fold_finals: bool = False,
) -> str:
    """Unified stemmer combining Aramaic equivalence, proclitics, suffixes, final-folding, and vav/yod skeleton."""
    w = re.sub(r"[^\u05D0-\u05EA]", "", word or "")
    if not w:
        return ""
    if aramaic:
        st = aramaic_stem_norm(w)
        if skeleton and len(st) >= 3:
            st = _INTERNAL_VAV_YOD_RE.sub("", st)
        return fold_final_letters(st) if fold_finals else st

    aram_map = _compiled_maps()["aram_map"]
    if w in aram_map:
        st = aram_map[w]
        return fold_final_letters(st) if fold_finals else st

    st = strip_proclitics(w, max_strip=2, min_stem_len=3)
    # Strip nominal/plural/Aramaic suffixes when >= 3 root chars remain
    for suf in ("יות", "יים", "יהם", "יהן", "יה", "ות", "ים", "ין", "תא", "א"):
        if len(st) - len(suf) >= 3 and st.endswith(suf):
            st = st[: -len(suf)]
            break
    # Handle feminine/construct `-ה` (`סעודה`->`סעוד`) or `-ת` (`סעודת`->`סעוד`, `עבודת`->`עבוד`)
    if (len(st) >= 4 and st.endswith("ה")) or (len(st) >= 5 and st.endswith("ת")):
        st = st[:-1]
    if skeleton and len(st) >= 3:
        st = _INTERNAL_VAV_YOD_RE.sub("", st)
    if fold_finals:
        st = fold_final_letters(st)
    return st


def tokenize_hebrew(
    text: str | None,
    *,
    expand_abbr: bool = True,
    stem: bool = False,
    skeleton: bool = False,
    aramaic: bool = False,
    fold_finals: bool = False,
    drop_stopwords: bool = True,
    min_len: int = 2,
) -> list[str]:
    """Unified Hebrew/Aramaic tokenizer shared across topic, source, citation, and retrieval modules."""
    cons = norm_search_text(text, expand_abbr=expand_abbr)
    if not cons:
        return []
    out: list[str] = []
    for raw_w in cons.split():
        if len(raw_w) < min_len:
            continue
        if drop_stopwords and raw_w in STOPWORDS_HE:
            continue
        tok = raw_w
        if stem or aramaic:
            tok = stem_hebrew_word(raw_w, aramaic=aramaic, skeleton=(skeleton or aramaic), fold_finals=fold_finals)
        else:
            if skeleton and len(tok) >= 3:
                tok = _INTERNAL_VAV_YOD_RE.sub("", tok)
            if fold_finals:
                tok = fold_final_letters(tok)
        if len(tok) < min_len:
            continue
        if drop_stopwords:
            sk_check = _INTERNAL_VAV_YOD_RE.sub("", raw_w) if len(raw_w) >= 3 else raw_w
            if sk_check in STOPWORDS_SKEL or tok in STOPWORDS_HE:
                continue
        out.append(tok)
    return out


def parse_hebrew_gematria(tok: str | None, *, max_val: int = 1500) -> int | None:
    """Parse a Hebrew numeral string (`כ\"א`, `ל״ד`, `רס״ה`, `ט\"ו`) into `1..max_val`."""
    s = re.sub(r"[^\u05D0-\u05EA]", "", (tok or "").strip())
    if not s or len(s) > 7:
        return None
    val = sum(_GEM_VALUES.get(ch, 0) for ch in s)
    return val if 0 < val <= max_val else None


def parse_canonical_hebrew_gematria(tok: str | None, *, max_val: int = 1500) -> int | None:
    """Parse canonical hundreds->tens->units Hebrew numeral (`טו`/`טז`, `רס״ה`), rejecting non-numeral letter orders."""
    s = re.sub(r"[^\u05D0-\u05EA]", "", (tok or "").strip())
    if not s or len(s) > 4:
        return None
    if s in ("טו", "טז"):
        val = 15 if s == "טו" else 16
        return val if val <= max_val else None
    pos = 0
    total = 0
    if pos < len(s) and 100 <= _GEM_VALUES.get(s[pos], 0) <= 400:
        total += _GEM_VALUES[s[pos]]
        pos += 1
    if pos < len(s) and s[pos:] in ("טו", "טז"):
        total += 15 if s[pos:] == "טו" else 16
        return total if total <= max_val else None
    if pos < len(s) and 10 <= _GEM_VALUES.get(s[pos], 0) <= 90:
        total += _GEM_VALUES[s[pos]]
        pos += 1
    if pos < len(s) and 1 <= _GEM_VALUES.get(s[pos], 0) <= 9:
        total += _GEM_VALUES[s[pos]]
        pos += 1
    if pos != len(s) or total == 0 or total > max_val:
        return None
    return total


_SPELLED_HEBREW_LETTER_NUMERALS: dict[str, int] = {
    "אלף": 1,
    "בית": 2,
    "גימל": 3,
    "דלת": 4,
    "הא": 5,
    "הי": 5,
    "ואו": 6,
    "וו": 6,
    "זין": 7,
    "חית": 8,
    "טית": 9,
    "יוד": 10,
    "כף": 20,
    "למד": 30,
    "מם": 40,
    "נון": 50,
    "סמך": 60,
    "עין": 70,
    "פא": 80,
    "פי": 80,
    "צדי": 90,
    "צדיק": 90,
    "קוף": 100,
    "ריש": 200,
    "שין": 300,
    "תו": 400,
    "תיו": 400,
}


def parse_spelled_hebrew_letter_numeral(tok: str | None) -> int | None:
    """Parse spelled-out Hebrew letter names used as numerals (`תהלים ל\"ו יוד` -> `10`)."""
    s = re.sub(r"[^\u05D0-\u05EA]", "", strip_diacritics(tok or ""))
    return _SPELLED_HEBREW_LETTER_NUMERALS.get(s)


_INITIAL_GUTTURAL_SHVA_RE = re.compile(r"^[אהחע]\u05b0")
_POST_SHE_HEH_SHVA_RE = re.compile(r"ש[\u05bc\u05c1]*\u05b6[\u05bc\u05c1]*ה\u05b0יו\u05bc")
_GARBLED_PATACH_VAV_RE = re.compile(r"[א-הז-ת](?:\u05b7\u05bc|\u05bc\u05b7)ו(?=[א-הז-ת])")
_VOWEL_BEFORE_SHURUK_VAV_RE = re.compile(
    r"[א-הז-ת][\u05bc\u05c1\u05c2]*[\u05b0-\u05bb\u05c7][\u05bc\u05c1\u05c2]*ו[\u05b9\u05ba]*\u05bc[\u05b9\u05ba]*(?=[א-הז-ת])"
)
_WORD_INITIAL_NON_BGDKFT_DAGESH_RE = re.compile(r"^([אהזחטילמנסעצקש][\u05b0-\u05bb\u05c1\u05c2\u05c7]*)\u05bc")
_DAGESH_AFTER_INITIAL_SHURUK_VAV_RE = re.compile(r"^(ו\u05bc[א-ת][\u05b0-\u05bb\u05c1\u05c2\u05c7]*)\u05bc")
_DOUBLE_INITIAL_SHVA_RE = re.compile(
    r"^([בכלד][\u05bc\u05c1\u05c2]*)\u05b0([\u05bc\u05c1\u05c2]*[א-ת][\u05bc\u05c1\u05c2]*)\u05b0"
)
_QUIESCENT_YOD_DAGESH_RE = re.compile(
    r"([א-ת][\u05bc\u05c1\u05c2]*[\u05b5\u05b6][\u05bc\u05c1\u05c2]*י)([קכפבתגד][\u05b0-\u05bb\u05c7]*)\u05bc"
)
_VALID_3PL_MUT_VERB_STEMS: frozenset[str] = frozenset({"ימותו", "תמותו"})


def _is_valid_3pl_mut_verb(cons: str) -> bool:
    hit = strip_proclitic_prefix(cons, _VALID_3PL_MUT_VERB_STEMS, allow_leading_he_drop=False)
    return hit is not None and not any(ch in hit[0] for ch in ("ב", "ל", "מ"))


_BGDKFT = frozenset("בגדכפת")
_GUTTURALS = frozenset("אהחער")


def _split_pointed_clusters(token: str) -> list[tuple[str, str]]:
    clusters: list[tuple[str, str]] = []
    for ch in token:
        if "\u0591" <= ch <= "\u05c7" and ch not in ("\u05be", "\u05c0", "\u05c3", "\u05c6"):
            if clusters:
                b, mk = clusters[-1]
                clusters[-1] = (b, mk + ch)
        else:
            clusters.append((ch, ""))
    return clusters


def strip_spurious_leading_dagesh(pointed: str) -> str:
    """Strip grammatically impossible word-initial non-begadkefat dagesh or post-shuruk-vav dagesh (quote/punct safe)."""
    if not pointed:
        return pointed
    from .hebrew_text import strip_outer_punct

    lead, core, trail = strip_outer_punct(pointed)
    if not core:
        return pointed
    m_init = _WORD_INITIAL_NON_BGDKFT_DAGESH_RE.match(core)
    if m_init:
        return lead + m_init.group(1) + core[m_init.end() :] + trail
    m_vav = _DAGESH_AFTER_INITIAL_SHURUK_VAV_RE.match(core)
    if m_vav:
        return lead + m_vav.group(1) + core[m_vav.end() :] + trail
    return pointed


def repair_impossible_phonological_nikud(pointed: str, next_cons: str = "") -> str:
    """Deterministically repair universal consonant-preserving phonological defects on a single token.

    1. `double_initial_shva` (`צרור שוואים בראש מילה`): proclitic `ב/כ/ל/ד` with shva directly before
       another shva-carrying consonant (`דְּלְשָׁנָה` -> `דִּלְשָׁנָה`).
    2. `dagesh_after_quiescent_yod`: impossible dagesh chazak immediately after an unpointed mater-lectionis
       `י` following segol/tzere (`הֶיקֵּשׁ` -> `הֶיקֵשׁ`).
    3. `garbled_patach_vav`: patach before unpointed medial `ו` (`תְּפִלַּות` -> `תְּפִלּוֹת`, `דְּמִפַּורְסַם` -> `דְּמִפּוּרְסַם`).
    4. `abstract_ut_3pl_hallucination`: impossible `-וּתוּ` on abstract `-וּתוֹ` nouns (`שֶׁלֵּימוּתוּ` -> `שְׁלֵימוּתוֹ`,
       `מִשֶּׁלְּיָמוּתוּ` -> `מִשְּׁלֵימוּתוֹ`, `לְשֶׁלְּיָמוּתוּ` -> `לִשְׁלֵימוּתוֹ`).
    5. `mah_segol_before_non_guttural` (when `next_cons` is provided): `מֶה` -> `מַה` before non-guttural.
    6. `strip_spurious_leading_dagesh`.
    """
    if not pointed:
        return pointed
    cls = _split_pointed_clusters(pointed)
    heb_indices = [idx for idx, (b, _m) in enumerate(cls) if "\u05d0" <= b <= "\u05ea"]
    cons = "".join(cls[idx][0] for idx in heb_indices)
    changed = False

    if cons == "מה" and len(heb_indices) == 2 and next_cons:
        nxt_c = strip_diacritics(next_cons).strip(".,;:?!()[]\"'״׳–—- ")
        if nxt_c and nxt_c[0] not in _GUTTURALS and "\u05b6" in cls[heb_indices[0]][1]:
            b_m, mk_m = cls[heb_indices[0]]
            cls[heb_indices[0]] = (b_m, mk_m.replace("\u05b6", "\u05b7"))
            changed = True

    # Repair Dicta `-וּתוּ` abstract-noun 3pl hallucination (`שֶׁלֵּימוּתוּ` -> `שְׁלֵימוּתוֹ`, `*שֶׁלְּיָמוּתוּ` -> `*שְׁלֵימוּתוֹ`)
    if len(heb_indices) >= 5 and cons.endswith("ותו") and not _is_valid_3pl_mut_verb(cons):
        iv1, itav, iv2 = heb_indices[-3], heb_indices[-2], heb_indices[-1]
        if (
            cls[iv1][0] == "ו"
            and "\u05bc" in cls[iv1][1]
            and cls[itav][0] == "ת"
            and cls[iv2][0] == "ו"
            and "\u05bc" in cls[iv2][1]
        ):
            cls[iv2] = ("ו", cls[iv2][1].replace("\u05bc", "\u05b9"))
            cls[itav] = ("ת", "")
            # Also repair mis-segmented `שֶׁלֵּימוּתוּ` / `[מלובכ]שֶּׁלְּיָמוּתוּ` stem head -> `שְׁלֵימוּתוֹ`
            sh_pos = cons.find("שלימותו")
            if sh_pos >= 0:
                ish, ilam, iyod, imem = (
                    heb_indices[sh_pos],
                    heb_indices[sh_pos + 1],
                    heb_indices[sh_pos + 2],
                    heb_indices[sh_pos + 3],
                )
                shin_dagesh = "\u05bc" if sh_pos > 0 and cons[:sh_pos].endswith(("מ", "ה", "ש", "ד")) else ""
                cls[ish] = ("ש", f"{shin_dagesh}\u05c1\u05b0")
                cls[ilam] = ("ל", "\u05b5")
                cls[iyod] = ("י", "")
                cls[imem] = ("מ", "")
                if sh_pos == 1 and cons[0] in ("ב", "כ", "ל"):
                    ip0 = heb_indices[0]
                    d0 = "\u05bc" if "\u05bc" in cls[ip0][1] else ""
                    cls[ip0] = (cons[0], f"{d0}\u05b4")
            changed = True

    # Repair garbled patach before unpointed medial vav (`תְּפִלַּות` -> `תְּפִלּוֹת`, `דְּמִפַּורְסַם` -> `דְּמִפּוּרְסַם`)
    for pos_v in range(1, len(heb_indices) - 1):
        ip_c = heb_indices[pos_v - 1]
        iv_c = heb_indices[pos_v]
        in_c = heb_indices[pos_v + 1]
        bp_c, mp_c = cls[ip_c]
        bv_c, mv_c = cls[iv_c]
        bn_c, _mn_c = cls[in_c]
        if bv_c == "ו" and mv_c == "" and bp_c != "ו" and "\u05b7" in mp_c and "\u05bc" in mp_c:
            cls[ip_c] = (bp_c, mp_c.replace("\u05b7", ""))
            if pos_v + 1 == len(heb_indices) - 1 and bn_c == "ת":
                cls[iv_c] = ("ו", "\u05b9")
            else:
                cls[iv_c] = ("ו", "\u05bc")
            changed = True

    if len(heb_indices) >= 3 and not cons.startswith(("שתי", "שתים")):
        i0, i1 = heb_indices[0], heb_indices[1]
        b0, m0 = cls[i0]
        b1, m1 = cls[i1]
        if b0 in ("ב", "כ", "ל", "ד") and "\u05b0" in m0 and "\u05b0" in m1:
            new_m0 = m0.replace("\u05b0", "\u05b4")
            new_m1 = m1.replace("\u05bc", "") if b1 in _BGDKFT else m1
            if b1 == "י":
                new_m1 = new_m1.replace("\u05b0", "")
            cls[i0] = (b0, new_m0)
            cls[i1] = (b1, new_m1)
            changed = True
    for pos_h in range(1, len(heb_indices) - 1):
        iprev = heb_indices[pos_h - 1]
        iyod = heb_indices[pos_h]
        inext = heb_indices[pos_h + 1]
        _bp, mp = cls[iprev]
        by, my = cls[iyod]
        bn, mn = cls[inext]
        if by == "י" and my == "" and ("\u05b5" in mp or "\u05b6" in mp) and "\u05bc" in mn:
            cls[inext] = (bn, mn.replace("\u05bc", ""))
            changed = True
    rebuilt = "".join(b + mk for b, mk in cls) if changed else pointed
    repaired = strip_spurious_leading_dagesh(rebuilt)
    return repaired if strip_diacritics(repaired) == strip_diacritics(pointed) else pointed


def is_phonologically_impossible_nikud(pointed: str, next_cons: str = "") -> str | None:
    """Return a canonical phonological-defect code if `pointed` violates universal Hebrew nikud grammar, else None.

    Checks word-agnostic phonological laws (no hardcoded word lists):
      - `initial_guttural_shva`: word-initial guttural (`א`/`ה`/`ח`/`ע`) with simple shva (`חְשָׁךְ`).
      - `post_she_heh_shva`: proclitic `שֶׁ` followed by `הְיוּ` (`שֶׁהְיוּ`).
      - `mah_segol_before_non_guttural`: `מֶה` before any non-guttural consonant (only valid before `אהחער`).
      - `kamah_segol`: `כַּמֶּה` / `כַמֶּה` (always `כַּמָּה`).
      - `garbled_patach_vav`: dagesh+patach on a non-vav consonant directly before an unpointed medial `ו` (`כְּבַּוד`).
      - `vowel_before_shuruk_vav`: consonant with a vowel directly before `וּ` + consonant (`הַוּלְךָ`, `הַוֹּלֵךְ`).
      - `word_initial_non_bgdkft_dagesh`: word-initial non-begadkefat letter carrying dagesh (`מִּדֹּת`, `נֵּרוֹת`).
      - `dagesh_after_initial_shuruk_vav`: conjunction `וּ` directly followed by a dageshed consonant (`וּמָּסְרוּ`).
    """
    from .hebrew_text import canonicalize_pointed_hebrew_key

    core = canonicalize_pointed_hebrew_key((pointed or "").strip(".,;:?!()[]\"'״׳–—- "))
    if not core:
        return None
    if _INITIAL_GUTTURAL_SHVA_RE.search(core):
        return "initial_guttural_shva"
    if _POST_SHE_HEH_SHVA_RE.search(core):
        return "post_she_heh_shva"
    if core == canonicalize_pointed_hebrew_key("מֶה") and next_cons:
        nxt_c = strip_diacritics(next_cons).strip(".,;:?!()[]\"'״׳–—- ")
        if nxt_c and nxt_c[0] not in _GUTTURALS:
            return "mah_segol_before_non_guttural"
    if core in (canonicalize_pointed_hebrew_key("כַּמֶּה"), canonicalize_pointed_hebrew_key("כַמֶּה")):
        return "kamah_segol"
    if _GARBLED_PATACH_VAV_RE.search(core):
        return "garbled_patach_vav"
    if _VOWEL_BEFORE_SHURUK_VAV_RE.search(core):
        return "vowel_before_shuruk_vav"
    if _WORD_INITIAL_NON_BGDKFT_DAGESH_RE.search(core):
        return "word_initial_non_bgdkft_dagesh"
    if _DAGESH_AFTER_INITIAL_SHURUK_VAV_RE.search(core):
        return "dagesh_after_initial_shuruk_vav"
    cons_core = strip_diacritics(core)
    if len(cons_core) >= 5 and core.endswith("ו\u05bcתו\u05bc") and not _is_valid_3pl_mut_verb(cons_core):
        return "abstract_ut_3pl_hallucination"
    if _DOUBLE_INITIAL_SHVA_RE.search(core) and not cons_core.startswith(("שתי", "שתים")):
        return "double_initial_shva"
    if _QUIESCENT_YOD_DAGESH_RE.search(core):
        return "dagesh_after_quiescent_yod"
    return None


def int_to_hebrew_gematria(n: int, *, punctuate: bool = True) -> str:
    """Format a positive integer into standard Hebrew gematria (`ט״ו`, `ט״ז`, thousands `ב׳קט״ו`)."""
    if n <= 0 or n >= 10_000:
        return str(n)
    thousands, rem = divmod(n, 1000)
    prefix = ""
    if thousands > 0:
        th_letter = int_to_hebrew_gematria(thousands, punctuate=False)
        prefix = f"{th_letter}׳" if punctuate else th_letter
        if rem == 0:
            return prefix
    out: list[str] = []
    while rem > 0:
        if rem == 15:
            out.append("טו")
            break
        if rem == 16:
            out.append("טז")
            break
        for v, ch in _GEM_FORMAT_VALS:
            if rem >= v:
                out.append(ch)
                rem -= v
                break
    s = "".join(out)
    if not punctuate:
        return prefix + s
    if len(s) == 1:
        return prefix + s + "׳"
    return prefix + s[:-1] + "״" + s[-1]


def center_excerpt(
    raw_he: str | None,
    query_text_or_tokens: str | Iterable[str],
    max_len: int = 560,
    *,
    anchor_char_pos: int | None = None,
) -> str:
    """Slide a <= `max_len` character window centered around the strongest bigram/skeleton/stem hit."""
    txt = clean_he(raw_he)
    if not txt or len(txt) <= max_len:
        return txt

    if anchor_char_pos is not None and anchor_char_pos > 0:
        best_pos = max(0, min(anchor_char_pos - 70, len(txt) - max_len))
    else:
        if isinstance(query_text_or_tokens, str):
            q_norm_toks = [
                w
                for w in norm_search_text(query_text_or_tokens, expand_abbr=True).split()
                if len(w) >= 2 and w not in STOPWORDS_HE
            ]
        else:
            q_norm_toks = [
                w
                for t in query_text_or_tokens
                for w in norm_search_text(str(t), expand_abbr=True).split()
                if len(w) >= 2 and w not in STOPWORDS_HE
            ]
        q_words = [skeleton_word_clean(w) or w for w in q_norm_toks]
        q_cores = {st for w in q_norm_toks if len(st := core_hebrew_stem(w)) >= 3}
        if not q_words and not q_cores:
            return txt[:max_len]
        q_bi = [f"{q_words[i]} {q_words[i + 1]}" for i in range(len(q_words) - 1)]
        q_set = set(q_words)
        best_pos = 0
        best_score = -1
        seen_buckets: set[int] = set()
        for m in re.finditer(r"\S+", txt):
            pos_c = m.start()
            w_norm = norm_search_text(m.group(0))
            w_c = skeleton_word_clean(w_norm) if " " not in w_norm else skeleton_vav_yod(w_norm)
            w_core = core_hebrew_stem(w_norm)
            if w_c not in q_set and (not w_core or w_core not in q_cores):
                continue
            cand_s = max(0, min(pos_c - 60, len(txt) - max_len))
            bucket = cand_s // 80
            if bucket in seen_buckets:
                continue
            seen_buckets.add(bucket)
            win_cons = norm_search_text(txt[cand_s : cand_s + max_len])
            win_toks = win_cons.split()
            win_skel_toks = [skeleton_word_clean(wt) for wt in win_toks]
            win_skel_set = set(win_skel_toks)
            win_skel = " ".join(win_skel_toks)
            win_cores = {core_hebrew_stem(wt) for wt in win_toks if len(wt) >= 3}
            score = (
                3 * sum(1 for bg in q_bi if bg in win_skel) + 2 * len(q_set & win_skel_set) + len(q_cores & win_cores)
            )
            if score > best_score:
                best_score = score
                best_pos = cand_s

    if best_pos > 0:
        sp = txt.rfind(" ", 0, best_pos)
        best_pos = (sp + 1) if sp >= 0 else best_pos
    sl = txt[best_pos : best_pos + max_len]
    if best_pos + max_len < len(txt):
        sp_e = sl.rfind(" ")
        if sp_e > max_len // 2:
            sl = sl[:sp_e]
    pre = "..." if best_pos > 0 else ""
    suf = "..." if (best_pos + len(sl)) < len(txt) else ""
    return f"{pre}{sl.strip()}{suf}".strip()


_SAFE_HEB_SENT_SPLIT_RE = re.compile(r"(?<=[.?!׃:])\s+")
_CHIDDUSH_TRANSITION_RE = re.compile(
    r"(?:^|\s)(?:ו?יש\s+לומר|ו?י\"ל|ו?י״ל|ו?הענין|ו?התירוץ|ו?הנה\s+נראה|ו?נראה\s+לומר|ו?על\s+כן|ו?ע\"כ|ו?ע״כ|ו?בזה\s+יובן|לכן|לפיכך)"
)
_FOOTNOTE_GENERIC_STEMS: frozenset[str] = frozenset(
    {
        "מקביל",
        "מבאר",
        "מבארת",
        "שםמשמואל",
        "שמשמואל",
        "משמואל",
        "כאן",
        "לעומת",
        "דברי",
        "ענין",
        "מאמר",
        "מוסיף",
        "מדגיש",
    }
)


def _split_hebrew_sentences(text: str) -> list[str]:
    """Split Hebrew prose into sentences without breaking common Rabbinic abbreviations."""
    if not text:
        return []
    raw_parts = _SAFE_HEB_SENT_SPLIT_RE.split(text)
    merged: list[str] = []
    for part in raw_parts:
        p = part.strip()
        if not p:
            continue
        if merged and (
            merged[-1].endswith(('ד"ה', 'פ"א', 'ע"א', 'ע"ב', 'ר"ל', "וכו'", "וגו'", 'ס"ק', 'ח"א', 'ח"ב', "פ'", "ס'"))
            or len(merged[-1]) < 14
        ):
            merged[-1] = f"{merged[-1]} {p}"
        else:
            merged.append(p)
    return merged


def _distinctive_stems_for_window(text: str) -> set[str]:
    out: set[str] = set()
    for w in norm_search_text(text or "", expand_abbr=True).split():
        if len(w) < 2 or w in STOPWORDS_HE:
            continue
        st = core_hebrew_stem(w)
        if len(st) >= 3 and st not in STOPWORDS_HE:
            out.add(st)
    return out


def check_excerpt_footnote_entailment(excerpt_he: str, footnote_he: str) -> tuple[float, int, int]:
    """Return `(recall, matched_stems, total_footnote_stems)` verifying a parallel excerpt supports its footnote."""
    fn_stems = _distinctive_stems_for_window(footnote_he) - _FOOTNOTE_GENERIC_STEMS
    if not fn_stems:
        return (1.0, 0, 0)
    ex_stems = _distinctive_stems_for_window(clean_he(excerpt_he))
    matched = len(fn_stems & ex_stems)
    return (matched / len(fn_stems), matched, len(fn_stems))


def center_chiddush_excerpt(
    full_text: str | None,
    anchor_query: str,
    *,
    cited_excerpts: Sequence[str] = (),
    footnote_he: str = "",
    max_len: int = 720,
) -> str:
    """Asymmetric 20%/80% setup-to-chiddush excerpt windowing snapped cleanly to sentence boundaries.

    Strips HTML tags (Otzaria), masks tokens already appearing in `cited_excerpts` so a shared
    opening Midrash quote does not monopolize the window, weights `footnote_he` stems 2x over
    `anchor_query` stems, and frames 20% lead-in + 80% forward prose into the master's tirutz.
    """
    txt = clean_he(full_text)
    if not txt:
        return ""
    if len(txt) <= max_len:
        return txt

    sentences = _split_hebrew_sentences(txt)
    if len(sentences) <= 1:
        return center_excerpt(txt, footnote_he or anchor_query, max_len=max_len)

    quote_mask_stems: set[str] = set()
    for ce in cited_excerpts:
        quote_mask_stems.update(_distinctive_stems_for_window(ce))

    fn_stems = _distinctive_stems_for_window(footnote_he) - _FOOTNOTE_GENERIC_STEMS
    aq_stems = _distinctive_stems_for_window(anchor_query) - quote_mask_stems
    if not aq_stems:
        aq_stems = _distinctive_stems_for_window(anchor_query)

    best_idx = 0
    best_score = -1.0
    for idx, sent in enumerate(sentences):
        s_stems = _distinctive_stems_for_window(sent)
        fn_hits = len(s_stems & fn_stems)
        aq_hits = len(s_stems & aq_stems)
        novel_bonus = 1.5 if _CHIDDUSH_TRANSITION_RE.search(sent) else 0.0
        # Penalize pure echo of shared opening quote when no footnote/novelty exists
        quote_only_pen = (
            -1.0 if quote_mask_stems and s_stems and len(s_stems & quote_mask_stems) / len(s_stems) > 0.7 else 0.0
        )
        # Skip tiny dangling Otzaria/section header fragments
        frag_pen = -2.0 if idx == 0 and len(sent) < 28 else 0.0
        score = 2.0 * fn_hits + 1.0 * aq_hits + novel_bonus + quote_only_pen + frag_pen
        if score > best_score:
            best_score = score
            best_idx = idx

    # Build asymmetric 20% lead-in / 80% forward window snapped to complete sentence boundaries
    lead_budget = int(max_len * 0.20)
    start_idx = best_idx
    lead_used = 0
    while start_idx > 0:
        cand_len = len(sentences[start_idx - 1]) + 1
        if lead_used + cand_len <= lead_budget and not (start_idx - 1 == 0 and len(sentences[0]) < 24):
            start_idx -= 1
            lead_used += cand_len
        else:
            break

    end_idx = best_idx
    cur_len = sum(len(sentences[k]) for k in range(start_idx, end_idx + 1)) + max(0, end_idx - start_idx)
    while end_idx + 1 < len(sentences):
        nxt_len = len(sentences[end_idx + 1]) + 1
        if cur_len + nxt_len <= max_len:
            end_idx += 1
            cur_len += nxt_len
        else:
            break

    # If the focal sentence alone exceeded max_len, delegate to safe word-boundary centering
    if cur_len > max_len:
        return center_excerpt(sentences[best_idx], footnote_he or anchor_query, max_len=max_len)

    chunk = " ".join(sentences[start_idx : end_idx + 1]).strip()
    pre = "..." if start_idx > 0 else ""
    suf = "..." if end_idx + 1 < len(sentences) else ""
    return f"{pre}{chunk}{suf}".strip()
