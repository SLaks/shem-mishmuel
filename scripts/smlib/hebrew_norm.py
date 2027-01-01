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
from typing import Any, TypedDict

from .hebrew_text import clean_he, clean_html, norm_search_consonants, strip_diacritics

__all__ = [
    "LEXICON_PATH",
    "FINAL_LETTER_TRANS",
    "STOPWORDS_HE",
    "SINGLE_PROCLITICS",
    "DOUBLE_PROCLITICS",
    "TRIPLE_PROCLITICS",
    "ClientQueryTokenDict",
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
    "preserves_proclitic_grammatical_feature",
    "deduplicate_proclitic_aliases",
    "core_hebrew_stem",
    "aramaic_stem_norm",
    "aramaic_skeleton",
    "stem_hebrew_word",
    "tokenize_hebrew",
    "parse_hebrew_gematria",
    "parse_canonical_hebrew_gematria",
    "parse_spelled_hebrew_letter_numeral",
    "parse_hebrew_number_words",
    "int_to_hebrew_gematria",
    "PLENE_TITLE_PAIRS",
    "extract_conceptual_stems",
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


@lru_cache(maxsize=8)
def _load_lexicon_cached(resolved_path: str, mtime_ns: int, size_bytes: int) -> dict[str, Any]:
    del mtime_ns, size_bytes
    p = Path(resolved_path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def load_matching_lexicon(path: Path | None = None) -> dict[str, Any]:
    """Load the canonical cross-language matching lexicon (`web/matching-lexicon.json`) with mtime invalidation."""
    p = path if path is not None else LEXICON_PATH
    if not p.exists():
        return {}
    st = p.stat()
    return _load_lexicon_cached(str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))


_NORM_DOUBLE_QUOTE_TRANS = str.maketrans(
    {
        "\u05f4": '"',
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u05f3": "'",
        "\u2018": "'",
        "\u2019": "'",
        "`": "'",
    }
)


def norm_quotes(text: str | None) -> str:
    """Normalize Hebrew gershayim/geresh, typographic curly quotes, and doubled apostrophes to ASCII quotes."""
    if not text:
        return ""
    return text.translate(_NORM_DOUBLE_QUOTE_TRANS).replace("''", '"')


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


class ClientQueryTokenDict(TypedDict):
    raw: str
    is_acronym: bool
    cons: str
    skel: str
    expanded_cons: str


def norm_client_query(text: str | None) -> list[ClientQueryTokenDict]:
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
    tokens: list[ClientQueryTokenDict] = []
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
            if not exp:
                for k in (1, 2, 3):
                    if len(tok) - k >= 3 and is_valid_proclitic_prefix(tok[:k]):
                        rest = tok[k:]
                        sub_exp = abbr_map.get(rest) or piot_map.get(rest)
                        if sub_exp:
                            exp = f"{tok[:k]}{sub_exp}"
                            break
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
    | {"דכש", "כשב", "כשה", "כשל", "כשמ", "לכש", "שכש"}
)
_GUTTURALS = frozenset({"א", "ה", "ח", "ע", "ר"})
_BUMAP = frozenset({"ב", "ו", "מ", "פ"})
SINGLE_PROCLITICS: frozenset[str] = _SINGLE_PROCLITICS
DOUBLE_PROCLITICS: frozenset[str] = _DOUBLE_PROCLITICS
TRIPLE_PROCLITICS: frozenset[str] = _TRIPLE_PROCLITICS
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


_TAIL_INDEX_CACHE: dict[int, tuple[object, int, dict[str, frozenset[str]]]] = {}


def _get_multiword_tail_index(known_stems: Collection[str]) -> dict[str, frozenset[str]]:
    obj_id = id(known_stems)
    n_len = len(known_stems)
    hit = _TAIL_INDEX_CACHE.get(obj_id)
    if hit is not None and hit[0] is known_stems and hit[1] == n_len:
        return hit[2]
    buckets: dict[str, set[str]] = {}
    for s in known_stems:
        sp = s.find(" ")
        if sp > 0:
            buckets.setdefault(s[sp:], set()).add(s[:sp])
    idx = {k: frozenset(v) for k, v in buckets.items()}
    if len(_TAIL_INDEX_CACHE) > 64:
        _TAIL_INDEX_CACHE.clear()
    _TAIL_INDEX_CACHE[obj_id] = (known_stems, n_len, idx)
    return idx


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
    stem_lookup = known_stems if isinstance(known_stems, (set, frozenset, Mapping)) else set(known_stems)
    if norm in stem_lookup:
        return "", norm
    parts = norm.split()
    if len(parts) == 1:
        return _match_single_word_proclitic(norm, stem_lookup, allow_leading_he_drop=allow_leading_he_drop)
    tail = " " + " ".join(parts[1:])
    matching_first_words = _get_multiword_tail_index(stem_lookup).get(tail, frozenset())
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
            if c0 == "י" and has_shva:
                p_pointed = "ו\u05b4"
                cur = c0 + m0.replace("\u05b0", "") + rest
            elif c0 in _BUMAP or (has_shva and c0 not in _GUTTURALS):
                p_pointed = "ו\u05bc"
                # Word-medial BUMAP stops lose initial dagesh kal after shuruk unless doubled.
                if "\u05bc" in m0 and c0 in ("ב", "כ", "פ", "ת", "ג", "ד"):
                    cur = c0 + m0.replace("\u05bc", "") + rest
            elif has_chataf_segol:
                p_pointed = "ו\u05b6"
            elif has_chataf_patach:
                p_pointed = "ו\u05b7"
            elif has_chataf_qamats:
                p_pointed = "ו\u05b8"
            else:
                p_pointed = "ו\u05b0"
                if "\u05bc" in m0 and c0 in ("ב", "ג", "ד", "כ", "פ", "ת"):
                    cur = c0 + m0.replace("\u05bc", "") + rest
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
                if "\u05bc" in m0 and c0 in ("ב", "ג", "ד", "כ", "פ", "ת"):
                    cur = c0 + m0.replace("\u05bc", "") + rest
            p_pointed = f"{p_ch}{dagesh}{vowel}"
        else:
            raise ValueError(f"Unsupported proclitic char: {p_ch!r}")

        cur = p_pointed + cur

    if strip_diacritics(cur) != expected_cons:
        raise ValueError(
            f"point_proclitic_prefix consonant lock failed: {strip_diacritics(cur)!r} != {expected_cons!r}"
        )
    return cur


def preserves_proclitic_grammatical_feature(cur_pointed: str, prefix: str, new_pointed: str) -> bool:
    """Return False when projecting `prefix` onto an indefinite/conjunctive stem erases vav-consecutive or a contracted definite article."""
    if not prefix or not cur_pointed or not new_pointed:
        return True
    from .hebrew_text import canonicalize_pointed_hebrew_key

    cur_ck = canonicalize_pointed_hebrew_key(cur_pointed.strip(".,;:?!()[]\"'״׳–—- "))
    new_ck = canonicalize_pointed_hebrew_key(new_pointed.strip(".,;:?!()[]\"'״׳–—- "))
    cur_cls = [(b, mk) for b, mk in _split_pointed_clusters(cur_ck) if "\u05d0" <= b <= "\u05ea"]
    new_cls = [(b, mk) for b, mk in _split_pointed_clusters(new_ck) if "\u05d0" <= b <= "\u05ea"]
    if len(cur_cls) <= len(prefix) or len(cur_cls) != len(new_cls):
        return True
    _stem_c0, stem_m0 = cur_cls[len(prefix)]
    stem_has_chataf = any(ch in stem_m0 for ch in ("\u05b1", "\u05b2", "\u05b3"))
    for idx_p, p_ch in enumerate(prefix):
        _cb, cm = cur_cls[idx_p]
        _nb, nm = new_cls[idx_p]
        if p_ch == "ו" and "\u05b7" in cm and not stem_has_chataf and "\u05b7" not in nm:
            return False
        if (
            idx_p == len(prefix) - 1
            and p_ch in ("ב", "כ", "ל")
            and not stem_has_chataf
            and any(v in cm for v in ("\u05b7", "\u05b8", "\u05b6"))
            and any(v in nm for v in ("\u05b0", "\u05b4"))
        ):
            return False
    return True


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
    w = strip_proclitics(w, max_strip=2, min_stem_len=3)
    for pref in ("הת", "מת", "נת", "תת", "משת", "השת"):
        strip_len = 2
        if len(w) - strip_len >= 4 and w.startswith(pref):
            w = w[strip_len:]
            break
    sufs = (
        "ותיהם",
        "ותיהן",
        "ותיכם",
        "ותיכן",
        "ותיו",
        "ותם",
        "ותן",
        "ותי",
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


@lru_cache(maxsize=16384)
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
_INITIAL_SHVA_BGDKFT_DAGESH_RE = re.compile(
    r"^([בכלומד][\u05bc\u05c1\u05c2]*)\u05b0([בגדכפת][\u05b0-\u05bb\u05c1\u05c2\u05c7]*)\u05bc"
)
_QUIESCENT_YOD_DAGESH_RE = re.compile(
    r"([א-ת][\u05bc\u05c1\u05c2]*[\u05b5\u05b6][\u05bc\u05c1\u05c2]*י)([קכפבתגד][\u05b0-\u05bb\u05c7]*)\u05bc"
)
_HIPHIL_HAR_PREFIXES: tuple[str, ...] = (
    "הרבה",
    "הרבו",
    "הרגש",
    "הרגיש",
    "הראה",
    "הראי",
    "הראת",
    "הראנ",
    "הרחק",
    "הרחיק",
    "הרחב",
    "הרחיב",
    "הרכב",
    "הרכיב",
    "הרגל",
    "הרגיל",
    "הרשעה",
    "הרשעת",
    "הרשיע",
    "הררי",
    "הרצא",
    "הרפא",
    "הרפי",
    "הרגז",
    "הרגיז",
    "הרגע",
    "הרגיע",
    "הרוח",
    "הרויח",
    "הרעב",
    "הרעש",
    "הרעד",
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

    # Deduplicate repeated identical combining codepoints inside any single consonant cluster (`הַנֶּּפֶשׁ` -> `הַנֶּפֶשׁ`, `הַשּּׁוֹחַד` -> `הַשּׁוֹחַד`)
    for idx_dup in heb_indices:
        b_dup, m_dup = cls[idx_dup]
        if len(m_dup) > 1 and len(set(m_dup)) < len(m_dup):
            cls[idx_dup] = (b_dup, "".join(dict.fromkeys(m_dup)))
            changed = True

    # Strip impossible word-final dagesh in shin/sin (`*שֶׁיֵּשּׁ` -> `שֶׁיֵּשׁ`)
    if heb_indices:
        i_last = heb_indices[-1]
        b_last, m_last = cls[i_last]
        if b_last == "ש" and "\u05bc" in m_last and (i_last == len(cls) - 1 or cls[i_last + 1][0] not in ("'", "׳")):
            cls[i_last] = (b_last, m_last.replace("\u05bc", ""))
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
        elif b0 in ("ב", "כ", "ל", "ו", "ד", "מ") and "\u05b0" in m0 and b1 in _BGDKFT and "\u05bc" in m1:
            cls[i1] = (b1, m1.replace("\u05bc", ""))
            changed = True
    # Attenuated proclitic ב/כ/ל + chirik (optionally preceded by וְ) before BGDKFT with shva+dagesh (לִדְּבָרִים -> לִדְבָרִים, בִּתְּחִילָּה -> בִּתְחִילָּה)
    for _p_off in (0, 1):
        if _p_off == 1 and not (
            len(heb_indices) >= 5 and cls[heb_indices[0]][0] == "ו" and "\u05b0" in cls[heb_indices[0]][1]
        ):
            continue
        if len(heb_indices) >= _p_off + 4:
            _ip, _ib = heb_indices[_p_off], heb_indices[_p_off + 1]
            _bp, _mp = cls[_ip]
            _bb, _mb = cls[_ib]
            _sub_c = cons[_p_off:]
            _is_lev = _sub_c.startswith("לב") and (_sub_c in ("לבך", "לבכם", "לבכן") or _sub_c.startswith("לבב"))
            _is_piel_4 = len(_sub_c) == 4 and _sub_c[-1] in ("ו", "ה")
            if (
                _bp in ("ב", "כ", "ל")
                and "\u05b4" in _mp
                and _bb in _BGDKFT
                and "\u05b0" in _mb
                and "\u05bc" in _mb
                and not _is_lev
                and not _is_piel_4
            ):
                cls[_ib] = (_bb, _mb.replace("\u05bc", ""))
                changed = True
    # Aramaic emphatic diphthong -ייתָּא -> -ייתָא (מִדְּאוֹרַיְיתָּא / דְּאוֹרַיְיתָּא -> -יְיתָא)
    if len(heb_indices) >= 5 and cons.endswith("ייתא"):
        _itav_a = heb_indices[-2]
        if cls[_itav_a][0] == "ת" and "\u05bc" in cls[_itav_a][1]:
            cls[_itav_a] = ("ת", cls[_itav_a][1].replace("\u05bc", ""))
            changed = True
    # Chassidic אלקות* corrupted patach+dagesh-lamed (`אַלְּקוּתוֹ` -> `אֱלֹקוּתוֹ`)
    _elok_pos = cons.find("אלקות")
    if _elok_pos == 0 or (_elok_pos in (1, 2) and is_valid_proclitic_prefix(cons[:_elok_pos])):
        _ia_e, _il_e, _ik_e, _iv_e = (
            heb_indices[_elok_pos],
            heb_indices[_elok_pos + 1],
            heb_indices[_elok_pos + 2],
            heb_indices[_elok_pos + 3],
        )
        if "\u05b7" in cls[_ia_e][1] and "\u05bc" in cls[_il_e][1]:
            cls[_ia_e] = ("א", "\u05b1")
            cls[_il_e] = ("ל", "\u05b9")
            cls[_ik_e] = ("ק", "")
            cls[_iv_e] = ("ו", "\u05bc")
            changed = True
    # Corrupted `[וכשד]?אִיְּנוּ` (`כְּאִיְּנוּ` -> `כְּאֵינוֹ`)
    if cons in ("אינו", "כאינו", "שאינו", "ואינו", "דאינו"):
        _iy_ai, _in_ai, _iv_ai = heb_indices[-3], heb_indices[-2], heb_indices[-1]
        if "\u05bc" in cls[_iy_ai][1] and "\u05bc" in cls[_iv_ai][1]:
            cls[heb_indices[-4]] = ("א", "\u05b5")
            cls[_iy_ai] = ("י", "")
            cls[_in_ai] = ("נ", "")
            cls[_iv_ai] = ("ו", "\u05b9")
            changed = True
    # Impossible Nitpael `נִתַּC₁ְC₂ָ...` dagesh in tav (`נִתַּגְּרָה` -> `נִתְגָּרָה`, excluding 3-letter pe-nun stems)
    for _nt_off in (0, 1):
        if _nt_off == 1 and (not cons or cons[0] not in ("ו", "ש", "ד", "כ")):
            continue
        _nt_sub = cons[_nt_off:]
        if len(_nt_sub) >= 5 and _nt_sub.startswith("נת") and not _nt_sub.startswith(("נתנ", "נתק", "נתצ", "נתש")):
            _in_nt, _it_nt, _ic1_nt = (
                heb_indices[_nt_off],
                heb_indices[_nt_off + 1],
                heb_indices[_nt_off + 2],
            )
            if (
                "\u05b4" in cls[_in_nt][1]
                and "\u05bc" in cls[_it_nt][1]
                and "\u05b7" in cls[_it_nt][1]
                and "\u05b0" in cls[_ic1_nt][1]
            ):
                cls[_it_nt] = ("ת", "\u05b0")
                _c1_d = "\u05bc" if cls[_ic1_nt][0] in _BGDKFT else ""
                cls[_ic1_nt] = (cls[_ic1_nt][0], f"{_c1_d}\u05b8")
                changed = True
    # Impossible bare final non-yod consonant carrying standalone chirik (`הַעֲבִרִ` -> `הַעֲבֵר`)
    if len(heb_indices) >= 3:
        _ilast = heb_indices[-1]
        _iprev = heb_indices[-2]
        if cls[_ilast][0] != "י" and cls[_ilast][1] == "\u05b4":
            cls[_ilast] = (cls[_ilast][0], "")
            if "\u05b4" in cls[_iprev][1]:
                cls[_iprev] = (cls[_iprev][0], cls[_iprev][1].replace("\u05b4", "\u05b5"))
            changed = True
    # Definite article `הַרְ-` before resh without dagesh -> compensatory kamatz `הָרְ-`
    # (excluding Hiphil imperatives/infinitives `הַרְבֵּה`, `הַרְבּוֹת`, `הַרְגֵּשׁ`, `הַרְאֵינִי` and construct `הַרְרֵי`).
    for pref_len in (0, 1):
        has_valid_har_proc = (
            pref_len == 0 or cons[0] in ("ו", "ש", "ד") or (cons[0] == "מ" and "\u05b5" in cls[heb_indices[0]][1])
        )
        if len(heb_indices) >= pref_len + 4 and has_valid_har_proc:
            sub_cons = cons[pref_len:]
            from .adaptive_patterns import load_effective_pattern_set_from_disk

            eff_hiphil_rep = (
                tuple(load_effective_pattern_set_from_disk("hiphil_har_prefixes_he")) or _HIPHIL_HAR_PREFIXES
            )
            if sub_cons.startswith("הר") and not sub_cons.startswith(eff_hiphil_rep):
                ihe = heb_indices[pref_len]
                iresh = heb_indices[pref_len + 1]
                b_he, m_he = cls[ihe]
                b_r, m_r = cls[iresh]
                if b_he == "ה" and "\u05b7" in m_he and b_r == "ר" and "\u05b0" in m_r and "\u05bc" not in m_r:
                    cls[ihe] = ("ה", m_he.replace("\u05b7", "\u05b8"))
                    changed = True
                break

    # Passive participle masculine plural `-וּיָם`/`-וּיָן` -> `-וּיִם`/`-וּיִן` (`הָרְאוּיָם` -> `הָרְאוּיִם`, `רְאוּיָן` -> `רְאוּיִן`).
    _passive_uyim_roots = ("ראוי", "קרואי", "מצוי", "תלוי", "עשוי", "בנוי", "גלוי", "צפוי", "שבוי")
    if (
        len(heb_indices) >= 4
        and cons[-1] in ("ם", "ן")
        and any(cons[:-1].endswith(rt_u) for rt_u in _passive_uyim_roots)
    ):
        iv_u, iy_u, im_u = heb_indices[-3], heb_indices[-2], heb_indices[-1]
        if (
            cls[iv_u][0] == "ו"
            and "\u05bc" in cls[iv_u][1]
            and cls[iy_u][0] == "י"
            and "\u05b8" in cls[iy_u][1]
            and cls[im_u][0] in ("ם", "ן")
        ):
            cls[iy_u] = ("י", cls[iy_u][1].replace("\u05b8", "\u05b4"))
            changed = True

    # Definite plural `-וּיָם` verbal-noun hallucination (`הֲשִׁינּוּיָם`/`הַשִּׁינּוּיָם` -> `הַשִּׁינּוּיִם`).
    _def_uyim_nouns = ("השינוים", "הגילוים", "הריבוים", "המילוים", "הניסוים", "הצירופים")
    if len(heb_indices) >= 6 and any(cons.endswith(dn_u) for dn_u in _def_uyim_nouns):
        iv_d, iy_d, im_d = heb_indices[-3], heb_indices[-2], heb_indices[-1]
        if (
            cls[iv_d][0] == "ו"
            and "\u05bc" in cls[iv_d][1]
            and cls[iy_d][0] == "י"
            and "\u05b8" in cls[iy_d][1]
            and cls[im_d][0] == "ם"
        ):
            cls[iy_d] = ("י", cls[iy_d][1].replace("\u05b8", "\u05b4"))
            ihe_d = heb_indices[len(cons) - 7] if cons.endswith("השינוים") else -1
            if ihe_d >= 0 and cls[ihe_d][0] == "ה":
                cls[ihe_d] = ("ה", "\u05b7")
                ish_d = heb_indices[len(cons) - 6]
                if cls[ish_d][0] == "ש" and "\u05bc" not in cls[ish_d][1]:
                    cls[ish_d] = ("ש", "\u05bc" + cls[ish_d][1])
            changed = True

    # Hiphil sibilant action-noun spurious dagesh (`הַשְּׁפָּלָה` -> `הַשְׁפָּלָה`, `שֶׁהַשְּׁפָּעָתוֹ` -> `שֶׁהַשְׁפָּעָתוֹ`, `הַשְּׁגָּחָה` -> `הַשְׁגָּחָה`).
    from .adaptive_patterns import load_effective_pattern_set_from_disk as _load_pat_set

    _hiphil_sib_stems = _load_pat_set("hiphil_sibilant_action_noun_stems_he")
    _sib_hit = (
        strip_proclitic_prefix(cons, _hiphil_sib_stems, allow_leading_he_drop=False) if _hiphil_sib_stems else None
    )
    if _sib_hit is not None:
        _pf_sib = _sib_hit[0]
        _ihe_s = heb_indices[len(_pf_sib)]
        _ish_s = heb_indices[len(_pf_sib) + 1]
        if (
            cls[_ihe_s][0] == "ה"
            and "\u05b7" in cls[_ihe_s][1]
            and cls[_ish_s][0] == "ש"
            and "\u05bc" in cls[_ish_s][1]
            and "\u05b0" in cls[_ish_s][1]
        ):
            cls[_ish_s] = ("ש", cls[_ish_s][1].replace("\u05bc", ""))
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
    # Repair garbled_chataf_vav_shuruk (`צַעֲורֻן -> צַעוֹרֻן`, preserving consonant skeleton)
    if re.search(r"[\u05b1\u05b2\u05b3]ו[א-ת][\u05c1\u05c2]*\u05bb", rebuilt):
        rebuilt = re.sub(
            r"([\u05b1\u05b2\u05b3])ו([א-ת][\u05c1\u05c2]*)\u05bb",
            "ו\u05b9\\2\u05bb",
            rebuilt,
        )
    # Repair def_article_patach_missing_dagesh (`הַקֵץ -> הַקֵּץ`, `שֶׁהַשַׂר -> שֶׁהַשַּׂר`, CCC-safe & shva-safe via `(?!\u05b0)`)
    if len(cons) >= 3 and _sib_hit is None:
        rebuilt = re.sub(
            r"^((?:[^א-ת]*)(?:[ובכלמשד][\u05b0-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]*)?ה\u05bc?\u05b7)([בגדכפתקצטסזשנמלי])([\u05b4-\u05bc\u05c1\u05c2\u05c7]+)(?![\u05b0-\u05c7])",
            lambda m: m.group(0) if "\u05bc" in m.group(3) else f"{m.group(1)}{m.group(2)}\u05bc{m.group(3)}",
            rebuilt,
        )
        if any(
            cons.endswith(dn_sh)
            for dn_sh in ("קדושת", "קדושה", "ברכת", "ברכה", "גאולת", "גאולה", "שכינת", "שכינה", "קליפת", "קליפה")
        ):
            rebuilt = re.sub(
                r"^((?:[^א-ת]*)(?:[ובכלמשד][\u05b0-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]*)?ה\u05bc?\u05b7)([בגדכפתקצטסזשנ])([\u05b0\u05bc\u05c1\u05c2]+)(?![\u05b0-\u05c7])",
                lambda m: m.group(0) if "\u05bc" in m.group(3) else m.group(1) + m.group(2) + "\u05bc" + m.group(3),
                rebuilt,
            )
    # Repair Hiphil infinitive sibilant spurious dagesh (`לְהַשְּׁמִיד -> לְהַשְׁמִיד`, `לְהַשְּׁגִּיחַ -> לְהַשְׁגִּיחַ`, mark-order independent)
    if len(cons) >= 6 and not cons.endswith(("ים", "ין", "ות", "ית")):
        rebuilt = re.sub(
            r"^((?:[^א-ת]*)(?:[ושכ][\u05b0-\u05bd\u05c1\u05c2\u05c7]*)?ל\u05b0ה\u05b7)([שסזצ])([\u05b0\u05bc\u05c1\u05c2]*)([א-ת][\u05b0-\u05bd\u05c1\u05c2\u05c7]*\u05b4י?[א-ת][\u05b0-\u05bd\u05c1\u05c2\u05c7]*)$",
            lambda m: (
                m.group(1) + m.group(2) + m.group(3).replace("\u05bc", "") + m.group(4)
                if ("\u05bc" in m.group(3) and "\u05b0" in m.group(3))
                else m.group(0)
            ),
            rebuilt,
        )
    # Repair reduplicated_root_dagesh_after_shva (`מְמַשְׁמֵּשׁ -> מְמַשְׁמֵשׁ` in either raw or CCC mark order)
    rebuilt = re.sub(
        r"(([קצטסזשנמלי])[\u05b4-\u05bb\u05c1\u05c2\u05c7]+[א-ת][\u05c1\u05c2]*\u05b0[\u05c1\u05c2]*)(\2[\u05b0-\u05bb\u05c1\u05c2\u05c7]*)\u05bc",
        r"\1\3",
        rebuilt,
    )
    # Repair proclitic shva before chataf vowel (`וְהֲיִתָּכֵן -> וַהֲיִתָּכֵן`, `בְּאֲשֶׁר -> בַּאֲשֶׁר`)
    rebuilt = re.sub(
        r"^([^א-ת]*[ובכל]\u05bc?)\u05b0([אהחע])([\u05b1\u05b2\u05b3])",
        lambda m: (
            m.group(1)
            + ("\u05b6" if m.group(3) == "\u05b1" else "\u05b7" if m.group(3) == "\u05b2" else "\u05b8")
            + m.group(2)
            + m.group(3)
        ),
        rebuilt,
    )
    # Repair proclitic shva before quiescent unpointed yod (`בְּימֵי -> בִּימֵי`, `לְיתֵּן -> לִיתֵּן`)
    rebuilt = re.sub(
        r"^([^א-ת]*[ובכלמ]\u05bc?)\u05b0(י(?![\u05b0-\u05bc\u05c7])(?!ו[\u05b9\u05bc])[א-ת])",
        lambda m: f"{m.group(1)}\u05b4{m.group(2)}",
        rebuilt,
    )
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
    for _m_cl in re.finditer(r"[א-ת]([\u05b0-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]{2,})", core):
        _mks = _m_cl.group(1)
        if len(set(_mks)) < len(_mks):
            return "duplicate_combining_mark"
    if _INITIAL_GUTTURAL_SHVA_RE.search(core):
        return "initial_guttural_shva"
    if (
        core != strip_diacritics(core)
        and not any(q in core for q in ('"', "'", "״", "׳"))
        and re.match(r"^י(?![\u05b0-\u05bc\u05c7])(?!ו[\u05b9\u05bc])[א-ת]", core)
    ):
        return "word_initial_unpointed_yod"
    if re.match(r"^[ובכל]\u05bc?\u05b0[אהחע][\u05b1\u05b2\u05b3]", core):
        return "proclitic_shva_before_chataf"
    if re.match(r"^[ובכלמ]\u05bc?\u05b0י(?![\u05b0-\u05bc\u05c7])(?!ו[\u05b9\u05bc])[א-ת]", core):
        return "proclitic_shva_before_quiescent_yod"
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
    if (
        len(cons_core) >= 3
        and _INITIAL_SHVA_BGDKFT_DAGESH_RE.search(core)
        and not cons_core.startswith(("שתי", "שתים"))
    ):
        return "initial_shva_bgdkft_dagesh"
    if _QUIESCENT_YOD_DAGESH_RE.search(core):
        return "dagesh_after_quiescent_yod"
    if (
        len(cons_core) >= 2
        and not core.endswith(("'", "׳"))
        and re.search(r"ש[\u05b0-\u05bd\u05c1\u05c2]*\u05bc[\u05c1\u05c2]*$", core)
    ):
        return "word_final_shin_dagesh"
    if len(cons_core) >= 5 and cons_core.endswith("ייתא") and re.search(r"י[ְ-ׇ]*ת[ְ-ׇֻׁׂ]*ּ[ְ-ׇ]*א$", core):
        return "aramaic_diphthong_tav_dagesh"
    m_har = re.match(
        r"^(?P<proc>[ושד][\u05b0-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]*|מ\u05bc?\u05b5)?ה\u05bc?\u05b7ר\u05b0(?P<after>.*)",
        core,
    )
    if m_har and not re.match(r"^[בגדכפת][\u05c1\u05c2]*\u05bc", m_har.group("after")):
        har_cons = cons_core[1:] if m_har.group("proc") else cons_core
        from .adaptive_patterns import load_effective_pattern_set_from_disk

        eff_hiphil = tuple(load_effective_pattern_set_from_disk("hiphil_har_prefixes_he")) or _HIPHIL_HAR_PREFIXES
        if not har_cons.startswith(eff_hiphil):
            return "def_article_patach_before_resh"
    if len(cons_core) >= 4 and re.search(r"[ֱֲֳ]ו[א-ת][ׁׂ]*ֻ", core):
        return "garbled_chataf_vav_shuruk"
    m_hadag = re.match(
        r"^(?:[ובכלמשד][ְ-ׇֽֿׁׂׅׄ]*)?הּ?ַ(?P<c1>[בגדכפתקצטסזשנמלי])(?P<m1>[ְ-ׇֽֿׁׂׅׄ]*)",
        core,
    )
    if (
        m_hadag
        and len(cons_core) >= 3
        and m_hadag.group("m1")
        and "\u05bc" not in m_hadag.group("m1")
        and "\u05b0" not in m_hadag.group("m1")
        and not any(ch in m_hadag.group("m1") for ch in ("\u05b1", "\u05b2", "\u05b3"))
    ):
        return "def_article_patach_missing_dagesh"
    if (
        len(cons_core) >= 6
        and not cons_core.endswith(("ים", "ין", "ות", "ית"))
        and re.match(
            r"^(?:[ושכ][\u05b0-\u05bd\u05c1\u05c2\u05c7]*)?ל\u05b0ה\u05b7[שסזצ][\u05b0\u05bc\u05c1\u05c2]*\u05bc[\u05b0\u05c1\u05c2]*[א-ת][\u05b0-\u05bd\u05c1\u05c2\u05c7]*\u05b4י?[א-ת][\u05b0-\u05bd\u05c1\u05c2\u05c7]*$",
            core,
        )
    ):
        return "hiphil_infinitive_sibilant_dagesh"
    if (
        len(cons_core) >= 4
        and cons_core[-1] in ("ם", "ן")
        and any(
            cons_core[:-1].endswith(rt_u)
            for rt_u in ("ראוי", "קרואי", "מצוי", "תלוי", "עשוי", "בנוי", "גלוי", "צפוי", "שבוי")
        )
        and re.search(r"ו\u05bcי\u05b8[םן]$", core)
    ):
        return "passive_participle_uyim_uyan_kamatz"
    if (
        len(cons_core) >= 6
        and any(cons_core.endswith(dn_u) for dn_u in ("השינוים", "הגילוים", "הריבוים", "המילוים", "הניסוים"))
        and re.search(r"ו\u05bcי\u05b8ם$", core)
    ):
        return "def_article_plural_uyam_possessive"
    from .adaptive_patterns import load_effective_pattern_set_from_disk as _load_pat_chk

    _sib_stems_chk = _load_pat_chk("hiphil_sibilant_action_noun_stems_he")
    _sib_chk_hit = (
        strip_proclitic_prefix(cons_core, _sib_stems_chk, allow_leading_he_drop=False) if _sib_stems_chk else None
    )
    if _sib_chk_hit is not None:
        _cls_chk = [(b, mk) for b, mk in _split_pointed_clusters(core) if "\u05d0" <= b <= "\u05ea"]
        _off_s = len(_sib_chk_hit[0])
        if (
            len(_cls_chk) > _off_s + 1
            and _cls_chk[_off_s][0] == "ה"
            and "\u05b7" in _cls_chk[_off_s][1]
            and _cls_chk[_off_s + 1][0] == "ש"
            and "\u05bc" in _cls_chk[_off_s + 1][1]
            and "\u05b0" in _cls_chk[_off_s + 1][1]
        ):
            return "hiphil_action_noun_sibilant_dagesh"
    if (
        m_hadag
        and len(cons_core) >= 5
        and "\u05bc" not in m_hadag.group("m1")
        and "\u05b0" in m_hadag.group("m1")
        and m_hadag.group("c1") not in ("מ", "י", "ל")
        and any(
            cons_core.endswith(dn_sh)
            for dn_sh in ("קדושת", "קדושה", "ברכת", "ברכה", "גאולת", "גאולה", "שכינת", "שכינה", "קליפת", "קליפה")
        )
    ):
        return "def_article_patach_missing_dagesh"
    m_redup = re.search(
        r"([קצטסזשנמלי])[\u05b4-\u05bb\u05c1\u05c2\u05c7]+[א-ת][\u05c1\u05c2]*\u05b0[\u05c1\u05c2]*\1([\u05b0-\u05bb\u05c1\u05c2\u05c7]*)\u05bc",
        core,
    )
    if m_redup:
        return "reduplicated_root_dagesh_after_shva"
    return None


def int_to_hebrew_gematria(n: int, *, punctuate: bool = True) -> str:
    """Format a positive integer (1..9999) into Hebrew gematria (`ט״ו`, `ט״ז`); returns `str(n)` for `<= 0` or `>= 10_000`."""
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


_HEBREW_UNIT_WORDS: dict[str, int] = {
    "אחד": 1,
    "אחת": 1,
    "עשתי": 1,
    "שנים": 2,
    "שתים": 2,
    "שני": 2,
    "שתי": 2,
    "שלש": 3,
    "שלשה": 3,
    "שלוש": 3,
    "שלושה": 3,
    "ארבע": 4,
    "ארבעה": 4,
    "חמש": 5,
    "חמשה": 5,
    "חמישה": 5,
    "שש": 6,
    "ששה": 6,
    "שישה": 6,
    "שבע": 7,
    "שבעה": 7,
    "שמנה": 8,
    "שמונה": 8,
    "תשע": 9,
    "תשעה": 9,
}

_HEBREW_TEN_HEADS: frozenset[str] = frozenset({"עשר", "עשרה"})

_HEBREW_TENS_WORDS: dict[str, int] = {
    "עשרים": 20,
    "שלשים": 30,
    "שלושים": 30,
    "ארבעים": 40,
    "חמשים": 50,
    "חמישים": 50,
    "ששים": 60,
    "שישים": 60,
    "שבעים": 70,
    "שמונים": 80,
    "שמנים": 80,
    "תשעים": 90,
}

_HEBREW_HUNDRED_WORDS: dict[str, int] = {
    "מאה": 100,
    "מאת": 100,
    "מאתים": 200,
    "מאתיים": 200,
}

_HEBREW_PLURAL_HUNDREDS: frozenset[str] = frozenset({"מאות"})

_ALL_NUMBER_WORD_STEMS: frozenset[str] = frozenset(
    set(_HEBREW_UNIT_WORDS)
    | _HEBREW_TEN_HEADS
    | set(_HEBREW_TENS_WORDS)
    | set(_HEBREW_HUNDRED_WORDS)
    | _HEBREW_PLURAL_HUNDREDS
)


def parse_hebrew_number_words(text: str | None, *, min_val: int = 7) -> set[int]:
    """Extract compositional Hebrew cardinal number phrases (both Biblical ascending and Rabbinic descending orders)."""
    if not text:
        return set()
    words = norm_search_text(text, expand_abbr=False).split()
    if not words:
        return set()

    # Step 1: Resolve each word (allowing 1-2 letter proclitics like `ומאת`, `ושמונים`, `בשבע`) into atomic numeral slots
    # Slot format: `(place_kind, value)` where `place_kind` in `{"unit", "teen_head", "tens", "hundreds", "hund_pl", "other"}`
    slots: list[tuple[str, int]] = []
    for w in words:
        hit = strip_proclitic_prefix(w, _ALL_NUMBER_WORD_STEMS, allow_leading_he_drop=True)
        stem = hit[1] if hit is not None else ""
        if not stem:
            slots.append(("other", 0))
        elif stem in _HEBREW_UNIT_WORDS:
            slots.append(("unit", _HEBREW_UNIT_WORDS[stem]))
        elif stem in _HEBREW_TEN_HEADS:
            slots.append(("teen_head", 10))
        elif stem in _HEBREW_TENS_WORDS:
            slots.append(("tens", _HEBREW_TENS_WORDS[stem]))
        elif stem in _HEBREW_HUNDRED_WORDS:
            slots.append(("hundreds", _HEBREW_HUNDRED_WORDS[stem]))
        elif stem in _HEBREW_PLURAL_HUNDREDS:
            slots.append(("hund_pl", 100))
        else:
            slots.append(("other", 0))

    # Step 2: Fold tightly bound 2-word numeral compounds (`שבע עשרה` -> `teens:17`, `ארבע מאות` -> `hundreds:400`)
    folded: list[tuple[str, int]] = []
    idx = 0
    n_sl = len(slots)
    while idx < n_sl:
        kind, val = slots[idx]
        if kind == "unit" and idx + 1 < n_sl and slots[idx + 1][0] == "teen_head":
            folded.append(("teens", 10 + val))
            idx += 2
            continue
        if kind == "unit" and val >= 3 and idx + 1 < n_sl and slots[idx + 1][0] == "hund_pl":
            folded.append(("hundreds", 100 * val))
            idx += 2
            continue
        if kind == "teen_head":
            folded.append(("tens", 10))
            idx += 1
            continue
        if kind == "hund_pl":
            folded.append(("other", 0))
            idx += 1
            continue
        folded.append((kind, val))
        idx += 1

    # Step 3: Compose contiguous distinct-place runs (`שלשים ומאת` = 130, `מאה ושלשים` = 130, `ארבעה ושמונים` = 84)
    # Allow a single intervening noun like `שנה`/`שנים`/`יום` inside Biblical split numerals (`שלשים שנה ומאת שנה` -> 130)
    bridge_nouns = {"שנה", "שנים", "יום", "ימים", "איש", "נפש"}
    # Build parallel bridge mask on folded tokens if needed; direct adjacency already covers `שלשים ומאת`, `ארבעה ושמונים`
    out: set[int] = set()
    i = 0
    m_fl = len(folded)
    while i < m_fl:
        k0, v0 = folded[i]
        if k0 == "other":
            i += 1
            continue
        used_places = {k0}
        # `teens` occupies both tens and unit places
        if k0 == "teens":
            used_places.update({"tens", "unit"})
        total = v0
        j = i + 1
        while j < m_fl:
            kj, vj = folded[j]
            if kj == "other":
                break
            conflict = (kj in used_places) or (kj == "teens" and ("tens" in used_places or "unit" in used_places))
            if conflict:
                break
            used_places.add(kj)
            if kj == "teens":
                used_places.update({"tens", "unit"})
            total += vj
            j += 1
        if total >= min_val:
            out.add(total)
        i = j

    # Also detect Biblical split-noun pattern `<numA> <שנה|יום> ו<numB> <שנה|יום>` (e.g. `שלשים שנה ומאת שנה` = 130)
    for wi in range(len(words) - 2):
        if words[wi + 1] in bridge_nouns:
            h_left = parse_hebrew_number_words(words[wi], min_val=1)
            h_right = parse_hebrew_number_words(words[wi + 2], min_val=1)
            for vl in h_left:
                for vr in h_right:
                    if (vl < 10 <= vr < 100) or (vl < 100 <= vr) or (vr < 10 <= vl < 100) or (vr < 100 <= vl):
                        if vl + vr >= min_val:
                            out.add(vl + vr)
    return out


_CONCEPT_DISCOURSE_STOPS: frozenset[str] = frozenset(
    {
        "היה",
        "היו",
        "יהיה",
        "הרי",
        "אמר",
        "אמרו",
        "נראה",
        "כמו",
        "אמת",
        "ידוע",
        "נודע",
        "היינו",
    }
)

_NON_NUMERIC_QUOTE_ABBRS: frozenset[str] = frozenset(
    {
        'ז"ל',
        'זצ"ל',
        'זצללה"ה',
        'זצוק"ל',
        'ע"ה',
        'ע"ש',
        'עי"ש',
        'עיי"ש',
        'יעו"ש',
        'נ"ל',
        'ר"ל',
        'ז"ש',
        'זש"ה',
        'מ"ש',
        'מש"ה',
        'מש"נ',
        'עכ"ל',
        'עכ"ד',
        'א"כ',
        'ע"כ',
        'מ"מ',
        'ב"ה',
        'ה"נ',
        'ש"מ',
        'קמ"ל',
        'א"ל',
        'ס"ד',
        'מ"ד',
        "כו'",
        "גו'",
        "ה'",
    }
)


@lru_cache(maxsize=1)
def _reverse_abbr_concept_phrases() -> tuple[tuple[tuple[str, ...], str], ...]:
    """Build `(expansion_stem_tuple, acronym_skeleton)` pairs dynamically from `matching-lexicon.json`."""
    abbr_map: dict[str, str] = _compiled_maps()["abbr_map"]
    pairs: dict[tuple[str, ...], str] = {}
    for abbr_raw, expanded_raw in abbr_map.items():
        if abbr_raw in _NON_NUMERIC_QUOTE_ABBRS:
            continue
        acro_cons = fold_final_letters(norm_search_text(abbr_raw, expand_abbr=False).replace(" ", ""))
        if len(acro_cons) < 2:
            continue
        exp_words = [
            w
            for w in norm_search_text(expanded_raw, expand_abbr=False).split()
            if len(w) >= 2 and w not in STOPWORDS_HE
        ]
        if not (2 <= len(exp_words) <= 4):
            continue
        stem_tuple = tuple(
            skeleton_vav_yod(core_hebrew_stem(w, fold_finals=True))
            for w in exp_words
            if len(skeleton_vav_yod(core_hebrew_stem(w, fold_finals=True))) >= 2
        )
        if len(stem_tuple) >= 2:
            pairs.setdefault(stem_tuple, acro_cons)
            # For 3-4 word expansions ending in honorifics (`משה רבינו עליו השלום`), also index the 2-word head (`משה רבינו`)
            if len(stem_tuple) >= 3:
                pairs.setdefault(stem_tuple[:2], acro_cons)
    return tuple(pairs.items())


def _stem_for_concept(word: str) -> tuple[str, ...]:
    """Return canonical root stem(s) for a normalized Hebrew word, including reflexive binyan folding."""
    st = skeleton_vav_yod(core_hebrew_stem(word, fold_finals=True))
    if len(st) < 2 or st in ("זל", "הי", "היה"):
        return ()
    out = [st]
    # Reflexive Nithpa'el / Hithpa'el folding: `נתקן` (len 4) -> `תקנ`; `נתלבש`/`התלבש` (len >= 5) -> `לבש`
    if len(st) == 4 and st.startswith("נת"):
        out.append(st[1:])
    elif len(st) >= 5 and st.startswith(("נת", "הת")):
        out.append(st[2:])
    # Pe-Yod / Pe-Vav causative & nominal root unification (`מוליד`, `שהולידו`, `תולדות`, `נולדים` -> `ולד`)
    if any(k in st for k in ("מולד", "הולד", "תלד", "נלד", "ילד", "ולד")):
        out.append("ולד")
    return tuple(dict.fromkeys(s for s in out if len(s) >= 2))


@lru_cache(maxsize=8)
def _compile_conceptual_equivalence_rules(
    raw_pairs: tuple[str, ...],
) -> tuple[tuple[frozenset[str], str, frozenset[str], str], ...]:
    """Compile `<lhs>=><rhs>` adaptive conceptual equivalence pairs into stem sets + optional multi-word guard substrings."""
    abbr_map: dict[str, str] = _compiled_maps()["abbr_map"]

    def _side_spec(expr: str) -> tuple[frozenset[str], str]:
        cleaned = norm_quotes(expand_divine_name(clean_he(expr)))
        stems: set[str] = set()
        raw_words = [t.strip(".,;:?!()[]“”‘’") for t in cleaned.split() if t.strip(".,;:?!()[]“”‘’")]
        plain_words: list[str] = []
        for tok in raw_words:
            if '"' in tok:
                gval = parse_canonical_hebrew_gematria(tok)
                exp_v = abbr_map.get(tok)
                if gval is not None and gval >= 7:
                    stems.add(f"num:{gval}")
                if exp_v is not None or gval is None:
                    acro = fold_final_letters(norm_search_text(tok, expand_abbr=False).replace(" ", ""))
                    if len(acro) >= 2:
                        stems.add(acro)
                if exp_v:
                    plain_words.extend(norm_search_text(exp_v, expand_abbr=False).split())
            else:
                plain_words.append(norm_search_text(tok, expand_abbr=False))
        for pw in plain_words:
            for w in pw.split():
                if len(w) < 2 or w in STOPWORDS_HE:
                    continue
                stems.update(_stem_for_concept(w))
                # Also index unstripped 3+ char Aramaic emphatic stems (`ירחא`, `סיהרא`) when distinct
                raw_skel = fold_final_letters(skeleton_vav_yod(w))
                if len(raw_skel) >= 3:
                    stems.add(raw_skel)
        norm_phrase = norm_search_text(cleaned, expand_abbr=False)
        guard_sub = norm_phrase if (" " in norm_phrase and any(w in STOPWORDS_HE for w in norm_phrase.split())) else ""
        return frozenset(stems), guard_sub

    compiled: list[tuple[frozenset[str], str, frozenset[str], str]] = []
    for pair in raw_pairs:
        if "=>" not in pair:
            continue
        lhs_raw, rhs_raw = pair.split("=>", 1)
        lhs_stems, lhs_guard = _side_spec(lhs_raw)
        rhs_stems, rhs_guard = _side_spec(rhs_raw)
        if lhs_stems and rhs_stems:
            compiled.append((lhs_stems, lhs_guard, rhs_stems, rhs_guard))
    return tuple(compiled)


_DISCOURSE_CLOSER_ABBRS: frozenset[str] = frozenset({'ק"ל', 'דו"ק'})


def extract_conceptual_stems(
    text: str | None,
    *,
    extra_expansions: Sequence[str] = (),
) -> set[str]:
    """Extract corpus-agnostic conceptual stems with lexicon acronym equivalence and gematria/number-word unification.

    Generalizes across all Rabbinic/Kabbalistic/Chassidic strata without hardcoding individual acronyms or numbers:
      1. Proclitic-aware acronym lookup against `matching-lexicon.json` (`דאדה"ר` -> `אדם הראשון` + `אדהר`,
         `בג"ע` -> `גילוי עריות` + `גע`, `למרע"ה` -> `משה רבינו` + `מרעה`) plus caller `extra_expansions`.
      2. Reverse multi-word -> acronym equivalence so spelled-out phrases in witnesses (`אדם הראשון`, `גילוי עריות`,
         `בית המקדש`) share the acronym token with abbreviated citations.
      3. Canonical gematria <-> Hebrew number-word unification (`שבק"ל` / `הק"ל` / `ק"ל` <-> `שלשים ומאת` -> `num:130`,
         `י"ז` <-> `שבע עשרה` -> `num:17`, `פ"ד` <-> `ארבעה ושמונים` -> `num:84`).
      4. Divine-Name normalization and Nithpa'el/Hithpa'el reflexive binyan folding (`נתקן` <-> `תיקן`).
    """
    if not text and not extra_expansions:
        return set()

    abbr_map: dict[str, str] = _compiled_maps()["abbr_map"]
    s = norm_quotes(expand_divine_name(clean_he(text or "")))
    plain_tokens: list[str] = []
    expanded_chunks: list[str] = [*(norm_quotes(expand_divine_name(clean_he(x))) for x in extra_expansions if x)]
    out: set[str] = set()

    # 1. Inspect quote-bearing tokens (`"` / `'`) with 0..2 letter proclitic stripping (Hebrew + Aramaic `ד`)
    for raw_tok in s.split():
        cleaned_tok = raw_tok.strip(".,;:?!()[]“”‘’")
        if not cleaned_tok:
            continue
        if '"' not in cleaned_tok and "'" not in cleaned_tok:
            plain_tokens.append(cleaned_tok)
            continue
        # Piotrkow contractions (`שהי'`, `בחי'`, `אפי'`) pass through to Piotrkow expansion
        if "'" in cleaned_tok and '"' not in cleaned_tok:
            piot_exp = expand_piotrkow_contractions(cleaned_tok)
            if piot_exp != cleaned_tok:
                plain_tokens.append(piot_exp)
                continue
        handled_quote_tok = False
        for k in (0, 1, 2):
            if len(cleaned_tok) - k < 2:
                continue
            pref = cleaned_tok[:k]
            cand = cleaned_tok[k:]
            if k > 0 and not (
                is_valid_proclitic_prefix(pref)
                or pref in ("ד", "וד", "בד", "כד", "לד", "מד", "דה", "מה", "לה", "בה", "כה", "שה")
            ):
                continue
            if cand in _NON_NUMERIC_QUOTE_ABBRS:
                handled_quote_tok = True
                break
            if '"' in cand and len(cand) >= 3:
                gval = parse_canonical_hebrew_gematria(cand)
                if gval is not None and gval >= 7:
                    out.add(f"num:{gval}")
                    handled_quote_tok = True
            if cand not in _DISCOURSE_CLOSER_ABBRS:
                exp_val = abbr_map.get(cand)
                if exp_val is not None:
                    acro_cons = fold_final_letters(norm_search_text(cand, expand_abbr=False).replace(" ", ""))
                    if len(acro_cons) >= 2:
                        out.add(acro_cons)
                    expanded_chunks.append(exp_val)
                    handled_quote_tok = True
                    break
            if handled_quote_tok:
                break
        if not handled_quote_tok:
            # Unrecognized quoted word (e.g. `"ויחי"` wrapped in quotation marks) -> strip quotes and keep plain word
            unquoted = cleaned_tok.strip("\"'")
            if unquoted and '"' not in unquoted and "'" not in unquoted:
                plain_tokens.append(unquoted)

    # 2. Spelled-out Hebrew number words (`שלשים ומאת` -> `num:130`, `שבע עשרה` -> `num:17`, `ארבעה ושמונים` -> `num:84`)
    for nval in parse_hebrew_number_words(s, min_val=7):
        out.add(f"num:{nval}")

    # 3. Extract content stems across plain tokens + expanded acronyms, tracking ordered stems for reverse acronym lookup
    ordered_primary_stems: list[str] = []
    all_chunks = [" ".join(plain_tokens), *expanded_chunks]
    for chunk_idx, chunk in enumerate(all_chunks):
        exp_chunk = expand_piotrkow_contractions(chunk)
        for w in norm_search_text(exp_chunk, expand_abbr=False).split():
            if len(w) < 2 or w in STOPWORDS_HE or matches_with_proclitics(w, _CONCEPT_DISCOURSE_STOPS):
                continue
            stems = _stem_for_concept(w)
            if stems:
                out.update(stems)
                if chunk_idx == 0:
                    ordered_primary_stems.append(stems[0])

    # 4. Reverse multi-word -> acronym equivalence (`אדם הראשון` -> `אדהר`, `גילוי עריות` -> `גע`, `בית המקדש` -> `ביהמק`)
    if len(ordered_primary_stems) >= 2:
        primary_set = out.copy()
        for phrase_stems, acro_skel in _reverse_abbr_concept_phrases():
            plen = len(phrase_stems)
            if all(ps in primary_set for ps in phrase_stems):
                if any(
                    tuple(ordered_primary_stems[pos : pos + plen]) == phrase_stems
                    for pos in range(len(ordered_primary_stems) - plen + 1)
                ):
                    out.add(acro_skel)

    # 5. Adaptive Aramaic/Hebrew & Rabbinic conceptual equivalences (`conceptual_equivalence_pairs_he`)
    from .adaptive_patterns import load_effective_pattern_tuple_from_disk

    eq_pairs = load_effective_pattern_tuple_from_disk("conceptual_equivalence_pairs_he")
    if eq_pairs and out:
        norm_s = norm_search_text(s, expand_abbr=False)
        # Also include raw Aramaic emphatic skeletons (`ירחא`, `סיהרא`) for single-token lookup
        raw_skels = {fold_final_letters(skeleton_vav_yod(w)) for w in norm_s.split() if len(w) >= 3}
        probe_pool = out | raw_skels
        to_add: set[str] = set()
        for lhs_stems, lhs_guard, rhs_stems, rhs_guard in _compile_conceptual_equivalence_rules(eq_pairs):
            lhs_ok = (lhs_guard in norm_s) if lhs_guard else (lhs_stems <= probe_pool)
            rhs_ok = (rhs_guard in norm_s) if rhs_guard else (rhs_stems <= probe_pool)
            if lhs_ok and not rhs_ok:
                to_add.update(rhs_stems)
            elif rhs_ok and not lhs_ok:
                to_add.update(lhs_stems)
        out.update(to_add)

    return out


PLENE_TITLE_PAIRS: tuple[tuple[str, str], ...] = (
    ("ליקוטי", "לקוטי"),
    ("תיקוני", "תקוני"),
    ("חידושי", "חדושי"),
    ("פירוש", "פרוש"),
    ("ביאור", "באור"),
)


_OTZARIA_TOC_HEADER_RE = re.compile(
    r"^\s*(?:תלמוד\s+(?:בבלי|ירושלמי)|משנה|תוספתא)\s*-\s*.+?-\s*פרק\s+\S+.*?דף\s+[א-ת]{1,3}\s*-\s*[אב]\s*$"
)
_SHORT_TRACTATE_TOC_RE = re.compile(
    r"פרק\s+(?:ראשון|שני|שלישי|רביעי|[א-ת]{1,2})\s*-\s*[^.]{2,40}\s+דף\s+[א-ת]{1,3}\s*-\s*[אב]"
)
_WIKI_ENCYCLOPEDIA_BLURB_RE = re.compile(
    r"^\s*[^.\n]{2,55}\s+הוא\s+(?:ספר|חיבור|פירוש|מדרש|קובץ|מאמר)\s+ש(?:כתב|חיבר|ליקט|הדפיס|נכתב|נדפס)\b"
)


def is_external_header_or_blurb(text: str | None, sefaria_ref: str = "") -> bool:
    """Return True when an external chunk excerpt is a non-quote TOC/chapter header or encyclopedia intro blurb."""
    del sefaria_ref
    raw = strip_diacritics(norm_quotes(text or "")).strip()
    if not raw:
        return False
    collapsed = re.sub(r"\s+", " ", raw)
    if _OTZARIA_TOC_HEADER_RE.match(collapsed):
        return True
    if len(collapsed) <= 95 and " - " in collapsed and _SHORT_TRACTATE_TOC_RE.search(collapsed):
        return True
    if _WIKI_ENCYCLOPEDIA_BLURB_RE.match(collapsed):
        return True
    if "שהודפס לראשונה" in collapsed and ("תוכן הספר" in collapsed or "הוא ספר" in collapsed):
        return True
    return False
