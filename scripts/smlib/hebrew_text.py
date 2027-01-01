"""Single source of truth for Hebrew diacritic / punctuation normalization.

Two deliberately distinct primitives (see docs/engineering-fixes):

* `strip_diacritics(s)` removes vowel points (nikud), cantillation (taamim), meteg, rafe,
  shin/sin dots, upper/lower dots and qamats qatan, but PRESERVES the Masoretic punctuation
  characters that are not marks on a letter:
      U+05BE maqaf (־), U+05C0 paseq (׀), U+05C3 sof pasuq (׃), U+05C6 nun hafukha (׆).
  Use it for consonant-lock checks and "is this unpointed Hebrew?" validation, where silently
  dropping or adding a maqaf must remain visible.

* `norm_search_consonants(s)` first turns those punctuation characters into spaces, then strips
  diacritics and collapses whitespace. Use it for search/overlap/token keys, so maqaf-joined
  words (בני־ישראל) split into two tokens instead of being glued (בניישראל).

The legacy pattern `[\\u0591-\\u05C7]` used across older scripts is WRONG for both purposes: it
deletes maqaf/paseq/sof-pasuq, gluing words together and hiding punctuation drift.
"""

from __future__ import annotations

import difflib
import html
import re
import unicodedata

__all__ = [
    "DIACRITICS_RE",
    "PUNCT_SEP_RE",
    "HEBREW_LETTER_RE",
    "LEGACY_NIKUD_RE",
    "HTML_TAG_RE",
    "RAW_CHUNK_MARKER_RE",
    "is_hebrew_combining_mark",
    "build_raw_to_pointed_map",
    "strip_diacritics",
    "enforce_exact_consonants",
    "norm_search_consonants",
    "canonicalize_pointed_hebrew_key",
    "normalize_pointed_hebrew_surface",
    "has_diacritics",
    "has_raw_chunk_marker",
    "clean_html",
    "clean_he",
    "is_valid_unpointed_he",
    "strip_outer_punct",
    "strip_edge_punct",
    "trim_word_boundary",
    "strip_raw_chunk_suffix",
]

# Points + cantillation, excluding U+05BE, U+05C0, U+05C3, U+05C6 (punctuation, not marks).
# NOTE: the older "narrow" class `[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]` still swallowed
# U+05C6 (nun hafukha) via the `\u05C4-\u05C7` range; it is spelled out explicitly here.
DIACRITICS_RE = re.compile(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]")
# Masoretic punctuation that separates words / verses.
PUNCT_SEP_RE = re.compile(r"[\u05BE\u05C0\u05C3\u05C6]")
HEBREW_LETTER_RE = re.compile(r"[\u05D0-\u05EA]")
# Kept only so callers/tests can document and detect the legacy behavior; do not use for new code.
LEGACY_NIKUD_RE = re.compile(r"[\u0591-\u05C7]")

_WS_RE = re.compile(r"\s+")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
HTML_TAG_RE = _TAG_RE
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")
_HEB_PRES_FORM_RE = re.compile(r"[\uFB1D-\uFB4F]")
_ASCII_ALPHA_RE = re.compile(r"[A-Za-z]")
_OUTER_PUNCT_RE = re.compile(r"^([^א-ת\u05B0-\u05C7]*)(.+?)([^א-ת'\u05F3\u05B0-\u05C7]*)$")
_EDGE_PUNCT_CHARS = ".,;:?!()[]\"'׳״–—-"


def is_hebrew_combining_mark(ch: str) -> bool:
    """Return True when the first character of `ch` is a combining Hebrew nikud/cantillation mark.

    Mirrors `isHebrewCombiningMark` in `web/hebrew-text.ts`, excluding Masoretic separators
    (`U+05BE` maqaf, `U+05C0` paseq, `U+05C3` sof pasuq, `U+05C6` nun hafukha).
    """
    if not ch:
        return False
    code = ord(ch[0])
    return 0x0591 <= code <= 0x05C7 and code not in (0x05BE, 0x05C0, 0x05C3, 0x05C6)


def build_raw_to_pointed_map(raw: str, pointed: str) -> tuple[int, ...]:
    """Align every character index in `raw` (`0..len(raw)`) to its starting index in `pointed`.

    Mirrors `buildRawToPointedMap` in `web/hebrew-text.ts` 1-to-1: preserves maqaf (`U+05BE`)
    as structural text and advances end boundaries past trailing combining marks on the preceding
    base character so slice projection never splits a base consonant from its nikud marks.
    """
    raw_len = len(raw)
    pointed_len = len(pointed)
    if raw == pointed:
        return tuple(range(raw_len + 1))
    out: list[int] = [0] * (raw_len + 1)
    p_idx = 0
    for r_idx in range(raw_len):
        out[r_idx] = p_idx
        if is_hebrew_combining_mark(raw[r_idx]):
            continue
        while p_idx < pointed_len and is_hebrew_combining_mark(pointed[p_idx]):
            p_idx += 1
        if p_idx < pointed_len:
            p_idx += 1
        while p_idx < pointed_len and is_hebrew_combining_mark(pointed[p_idx]):
            p_idx += 1
    out[raw_len] = pointed_len
    return tuple(out)


def _normalize_presentation_forms(s: str) -> str:
    """Decompose Hebrew Alphabetic Presentation Forms (`U+FB1D..U+FB4F`) via NFKC when present."""
    return unicodedata.normalize("NFKC", s) if _HEB_PRES_FORM_RE.search(s) else s


def strip_diacritics(s: str | None, *, strip_nun_hafukha: bool = False) -> str:
    """Remove nikud, cantillation, and zero-width/BiDi controls; keep letters, maqaf, paseq, sof pasuq."""
    normed = _ZERO_WIDTH_RE.sub("", _normalize_presentation_forms(s or ""))
    out = DIACRITICS_RE.sub("", normed)
    return out.replace("\u05c6", "") if strip_nun_hafukha else out


def norm_search_consonants(s: str | None) -> str:
    """Search key: punctuation separators -> spaces, then strip diacritics, collapse whitespace."""
    spaced = PUNCT_SEP_RE.sub(" ", _normalize_presentation_forms(s or ""))
    return _WS_RE.sub(" ", DIACRITICS_RE.sub("", spaced)).strip()


def canonicalize_pointed_hebrew_key(s: str | None) -> str:
    """Return a combining-mark-canonicalized comparison key for pointed Hebrew tokens.

    Normalizes to Unicode NFC (unifying shin/sin-dot, dagesh, and vowel mark ordering) and
    maps kamatz-katan (`U+05C7`) to standard kamatz (`U+05B8`) so typographic combining drift
    is collapsed while genuine vocalization differences remain distinct.
    """
    return unicodedata.normalize("NFC", s or "").replace("\u05c7", "\u05b8")


def _is_modifier_mark(code: int) -> bool:
    return code in (0x05BC, 0x05BF, 0x05C1, 0x05C2)


def _is_vowel_mark(code: int) -> bool:
    return (0x05B0 <= code <= 0x05BB) or code == 0x05C7


def _surface_mark_rank(ch: str) -> tuple[int, int]:
    code = ord(ch)
    if code in (0x05BC, 0x05BF):
        return (0, code)
    if code in (0x05C1, 0x05C2):
        return (1, code)
    if _is_vowel_mark(code):
        return (2, code)
    return (3, code)


def normalize_pointed_hebrew_surface(s: str | None) -> str:
    """Convert Unicode NFC vowel-before-modifier clusters (`vowel -> dagesh/shin-dot`) to surface order (`dagesh/shin-dot -> vowel`).

    Leaves clusters where dagesh/rafe/shin-sin already precede vowels untouched (preserving both
    `מִשָּׁם` and `הַשָּׁמַיִם` verbatim) while eliminating NFC `נִמְתָּחִין -> נִמְתָּחִין` mark-order drift.
    """
    text = _normalize_presentation_forms(s or "")
    if not text or not DIACRITICS_RE.search(text):
        return text
    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        base = text[i]
        out.append(base)
        i += 1
        if i < n and is_hebrew_combining_mark(text[i]):
            marks: list[str] = []
            seen_vowel = False
            has_nfc_inversion = False
            while i < n and is_hebrew_combining_mark(text[i]):
                m_ch = text[i]
                if m_ch not in marks:
                    code = ord(m_ch)
                    if _is_vowel_mark(code):
                        seen_vowel = True
                    elif seen_vowel and _is_modifier_mark(code):
                        has_nfc_inversion = True
                    marks.append(m_ch)
                i += 1
            if has_nfc_inversion:
                marks.sort(key=_surface_mark_rank)
            out.extend(marks)
    return "".join(out)


def has_diacritics(s: str | None) -> bool:
    """True if `s` contains any nikud/cantillation mark (maqaf etc. do NOT count)."""
    return bool(DIACRITICS_RE.search(s or ""))


def clean_html(s: str | None) -> str:
    """Strip HTML tags (`<br>` becomes a space), decode entities, collapse whitespace."""
    txt = _BR_RE.sub(" ", str(s or ""))
    txt = _TAG_RE.sub("", txt)
    txt = html.unescape(txt).replace("\u00a0", " ").replace("\u2009", " ")
    return _WS_RE.sub(" ", txt).strip()


def clean_he(s: str | None) -> str:
    """`clean_html` plus removal of zero-width / bidi control characters (ZWJ, ZWNJ, LRM, RLM, BOM)."""
    cleaned = _WS_RE.sub(" ", _ZERO_WIDTH_RE.sub("", clean_html(s))).strip()
    return _normalize_presentation_forms(cleaned)


def is_valid_unpointed_he(text: object, *, min_len: int = 4, max_len: int | None = 140) -> bool:
    """Return True if `text` is clean unpointed Hebrew within `[min_len, max_len]` with no ASCII letters."""
    if not isinstance(text, str):
        return False
    s = text.strip()
    if len(s) < min_len:
        return False
    if max_len is not None and len(s) > max_len:
        return False
    if DIACRITICS_RE.search(s) or _ASCII_ALPHA_RE.search(s):
        return False
    return bool(HEBREW_LETTER_RE.search(s))


def strip_outer_punct(tok: str) -> tuple[str, str, str]:
    """Split a whitespace token into `(leading_punct, core, trailing_punct)` preserving internal nikud and trailing geresh."""
    m = _OUTER_PUNCT_RE.match(tok or "")
    if not m:
        return "", (tok or ""), ""
    return m.group(1), m.group(2), m.group(3)


def strip_edge_punct(tok: str | None) -> str:
    """Strip diacritics, normalize quotes, and trim outer whitespace and punctuation from a Hebrew token or phrase."""
    s = strip_diacritics(tok or "").replace("\u05f4", '"').replace("\u05f3", "'").replace("''", '"')
    return s.strip().strip(_EDGE_PUNCT_CHARS).strip()


_CHUNK_SUFFIX_RE = re.compile(r"\s*(?:\(קטע\s+[^)]+\)|#\d+)\s*$")
RAW_CHUNK_MARKER_RE = re.compile(r"#\d+$|\(קטע\s+[^)]+\)")


def has_raw_chunk_marker(display_ref_he: str | None) -> bool:
    """Return True if `display_ref_he` still contains a raw Otzaria `#NNN` or `(קטע ...)` chunk marker."""
    return bool(RAW_CHUNK_MARKER_RE.search(str(display_ref_he or "").strip()))


def strip_raw_chunk_suffix(display_ref_he: str | None) -> str:
    """Strip raw Otzaria chunk markers (`(קטע ...)` or trailing `#NNN`) from Hebrew display labels."""
    s = str(display_ref_he or "").strip()
    while True:
        nxt = _CHUNK_SUFFIX_RE.sub("", s).strip()
        if nxt == s:
            break
        s = nxt
    return s


def trim_word_boundary(text: str | None, max_len: int) -> str:
    """Trim `text` to at most `max_len` characters without splitting a Hebrew/ASCII word mid-token."""
    s = _WS_RE.sub(" ", (text or "").strip())
    if max_len <= 0 or len(s) <= max_len:
        return s
    cut = s[:max_len]
    # If the character immediately following `cut` is whitespace or sentence punctuation, `cut` ends cleanly.
    if s[max_len].isspace() or s[max_len] in ".,;:!?)]}״\"'":
        return cut.rstrip(" ,;:")
    last_space = cut.rfind(" ")
    if last_space > 0:
        return cut[:last_space].rstrip(" ,;:")
    return cut


def enforce_exact_consonants(raw: str, pointed: str) -> str:
    """Guarantee `strip_diacritics(result) == strip_diacritics(raw)` by aligning pointed tokens onto `raw`."""
    raw_base = strip_diacritics(raw)
    if strip_diacritics(pointed) == raw_base:
        return pointed
    r_toks = re.findall(r"\S+|\s+", raw)
    r_stripped = [strip_diacritics(t) for t in r_toks]
    p_toks = re.findall(r"\S+|\s+", pointed)
    p_stripped = [strip_diacritics(t) for t in p_toks]
    sm = difflib.SequenceMatcher(None, r_stripped, p_stripped, autojunk=False)
    out: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            out.extend(p_toks[j1:j2])
        else:
            out.extend(r_toks[i1:i2])
    res = "".join(out)
    return res if strip_diacritics(res) == raw_base else raw
