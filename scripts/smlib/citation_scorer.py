"""Multi-Dimensional Citation Accuracy Scoring & Actionability (`scripts/smlib/citation_scorer.py`).

Computes 8 normalized `[0.0, 1.0]` accuracy dimensions for every citation in a
*Shem MiShmuel* shard using purely generic, corpus-distributional, structural,
and chronological principles (zero bug-specific or work-specific hardcoding):

  1. `lexical_fidelity`          - Stem/bigram correspondence against full target text
  2. `relevance`                 - Corpus-calibrated IDF specificity (+ optional dense cosine)
  3. `topic_alignment`           - Discourse-window + maamar-topic + focal-subject IDF coverage + locational bounds
  4. `surrounding_context`       - Local +/-250-char commentary-locus coherence & discourse-role check
  5. `work_authority_match`      - Stratum/supercommentary/oral-liturgical/tractate alignment from canonical metadata
  6. `span_boundary_integrity`   - Word-boundary, clause-transition, dangling-edge, and quote-span hygiene
  7. `chain_coherence`           - Containment precedence, delimiter isolation, and directional chain validity
  8. `chronological_plausibility`- Generic tier/era plausibility vs explicit attribution in window

All scoring runs offline using `local_db/sefaria.sqlite`, `hebrew_ref_data`,
`hebrew_ref_resolver`, `smlib.chronology`, and `smlib.hebrew_norm`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

if __package__ in (None, ""):
    import hebrew_ref_resolver as hrr
    from smlib import chronology as chron
    from smlib import citation_matcher as cm
    from smlib import hebrew_norm as hn
    from smlib import hebrew_ref_data as hrd
    from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore, get_cached_learning_store
    from smlib.citation_matcher import is_coarse_tanach_ref
    from smlib.hebrew_text import strip_diacritics, trim_word_boundary
    from smlib.io import atomic_write_json, get_sqlite_corpus_epoch, open_sqlite
    from smlib.logging_utils import get_logger
    from smlib.quote_worthiness import (
        has_local_explicit_cue,
        is_generic_cue_or_stock_formula,
        strip_cue_and_formula_tokens,
    )
    from smlib.works_registry import get_works_registry
else:
    import hebrew_ref_resolver as hrr  # type: ignore[import-not-found]
    from . import chronology as chron
    from . import citation_matcher as cm
    from . import hebrew_norm as hn
    from . import hebrew_ref_data as hrd
    from .adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore, get_cached_learning_store
    from .citation_matcher import is_coarse_tanach_ref
    from .hebrew_text import strip_diacritics, trim_word_boundary
    from .io import atomic_write_json, get_sqlite_corpus_epoch, open_sqlite
    from .logging_utils import get_logger
    from .quote_worthiness import has_local_explicit_cue, is_generic_cue_or_stock_formula, strip_cue_and_formula_tokens
    from .works_registry import get_works_registry

__all__ = [
    "SCORER_VERSION",
    "DIMENSIONS",
    "SEVERE_ACTION_FLAGS",
    "ScoringWeights",
    "AccuracyThresholds",
    "DEFAULT_WEIGHTS",
    "DEFAULT_THRESHOLDS",
    "load_calibrated_scoring_weights",
    "CitationCorpusContext",
    "score_citation",
    "score_maamar_citations",
    "score_work_authority_for_candidate",
    "should_auto_accept",
    "check_status_lattice",
    "audit_segment_completeness",
    "find_cross_maamar_witness_upgrades",
    "build_remediation_queue",
]

log = get_logger("smlib.citation_scorer")

SCORER_VERSION = "1.3.0"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"
DEFAULT_IDF_CACHE_PATH = ROOT / "local_db" / "sefaria_idf_stats.json"

DIMENSIONS: tuple[str, ...] = (
    "lexical_fidelity",
    "relevance",
    "topic_alignment",
    "surrounding_context",
    "work_authority_match",
    "span_boundary_integrity",
    "chain_coherence",
    "chronological_plausibility",
)

# Generic structural regexes (no work-specific or phrase-specific literals)
_CLAUSE_CROSSING_RE = re.compile(r",\s*(?:ו?ע\"כ|ולכן|לכן|לכך|אך|אבל|דהיינו|וזהו|וכיון|ונמצא|ויש לומר|וי\"ל|וא\"כ)\b")
_DANGLING_TAIL_TOKENS: frozenset[str] = frozenset(
    {"של", "על", "אל", "כי", "אשר", "שלא", "לא", "עוד לא", "עוד", "אם", "או", "גם", "רק", "אך"}
)
_QUOTE_DELIM_CROSSINGS: tuple[str, ...] = ('עכ"ד', 'עכ"ל', 'כ"ק אבי אדמו"ר', 'אבי אדמו"ר', 'אדמו"ר זצללה"ה')
_HE_LETTER_RE = re.compile(r"[\u05D0-\u05EA]")
_ZOHAR_REF_CH_RE = re.compile(r"^Zohar,\s*([^0-9:]+?)\s+(\d+)[ab]?(?::(\d+))?(?:-(\d+)[ab]?(?::(\d+))?)?$")
_PAREN_DAF_RE = re.compile(r"(?:ש\"ס|גמ'|גמרא)\s+([א-ת\"׳']{2,16})\s*\(([^()]{1,12})\)")
_SHAM_COMMENTARY_RE = re.compile(
    r"(?:ועיין|עיין|כמ\"ש|וכמ\"ש|פירש\"י|ופירש\"י|ברש\"י|ובתוס'|בתוס'|בריטב\"א|בר\"ן|ברמב\"ן)\s+"
    r"(?:ב?(?:ריטב\"א|רש\"י|תוס'|תוספות|ר\"ן|רמב\"ן|מהרש\"א)\s+)?שם\b"
)
_SHORT_ZOHAR_CUE_RE = re.compile(
    r"(?:ו?כ?ב?זוה\"ק|ו?ב?זוהר)\s+(?:הקדוש\s+)?(?:פ'|פרשת\s+)?([א-ת\"׳']{2,14})(?:\s+([א-ת\"׳']{2,12}))?"
)
# Only split epistemic claims (NOT nested verse markers like `שנאמר` or arbitrary colons)
_PROPOSITION_SPLIT_RE = re.compile(r"(?:משמע\s+ד|מבואר\s+ד|דאיתא\s+ד|איתא\s+ד|כתוב\s+ד)")
_ORAL_LITURGICAL_RE = re.compile(
    r"(?:^|\s)(?:שאנו אומרים|אנו אומרים|שאו?מרים|בתפלה|בתפילה|בנוסח|בסידור|בקריאת|בברכת)(?:\s|$)"
)
_LITURGICAL_GIRSA_NOTE_RE = re.compile(r"(?:תפלה|תפילה|סידור|נוסח)")
_KETIV_PARENS_RE = re.compile(r"\([^()]{1,30}\)")

# Canonical prefix-free editorial/citation meta-stems ignored during lexical stem overlap & boundary checks
_EDITORIAL_META_STEMS: frozenset[str] = frozenset(
    {
        "וגו",
        "וגומר",
        "וגמר",
        "וכו",
        "וכולי",
        "וכל",
        "שאמר",
        "עכל",
        "עכד",
        "עכ",
        "עייש",
        "עיש",
        "שם",
        "כמש",
        "כתיב",
        "שנאמר",
        "שנא",
        "אמרו",
        "תנו",
        "תנן",
        "תניא",
        "זל",
        "מדרש",
        "שס",
        "גמ",
        "גמרא",
        "ירושלמי",
        "זוהק",
        "רשי",
        "פירשי",
        "תוס",
        "משנה",
        "ריטבא",
    }
)


@lru_cache(maxsize=8192)
def _is_editorial_meta_token(tok: str) -> bool:
    clean = hn.norm_search_text(tok or "").strip()
    if not clean:
        return False
    return clean in _EDITORIAL_META_STEMS or hn.matches_with_proclitics(clean, _EDITORIAL_META_STEMS)


# Derived directly from `hebrew_ref_data.BAVLI_TRACTATES_HE` (+ canonical tractate abbreviations)
_TRACTATE_ABBR_EXTRAS: tuple[tuple[str, str], ...] = (
    ('ר"ה', "Rosh Hashanah"),
    ('ב"ק', "Bava Kamma"),
    ('ב"מ', "Bava Metzia"),
    ('ב"ב', "Bava Batra"),
    ('ע"ז', "Avodah Zarah"),
    ('מו"ק', "Moed Katan"),
)
_TRACTATE_STEMS: tuple[tuple[str, str], ...] = tuple(
    [(he_name, en_name) for en_name, he_name in hrd.BAVLI_TRACTATES_HE.items()] + list(_TRACTATE_ABBR_EXTRAS)
)
_VALID_BAVLI_TRACTATES: frozenset[str] = frozenset(hrd.BAVLI_TRACTATES_HE.keys())
_BAVLI_REF_RE = re.compile(
    r"^(?:Rashi on |Tosafot on |Ritva on |Ran on |Rashba on |Meiri on |Rosh on |Ramban on |Maharsha on |Rif on |Jerusalem Talmud |Mishnah )?([A-Za-z' ]+?)\s+\d+[ab]?(?::|$)"
)
_COMMENTARY_PREFIXES: tuple[str, ...] = (
    "Rashi on ",
    "Tosafot on ",
    "Ritva on ",
    "Ran on ",
    "Rashba on ",
    "Meiri on ",
    "Rosh on ",
    "Ramban on ",
    "Maharsha on ",
    "Rif on ",
    "Rabbeinu Chananel on ",
    "Nimukei Yosef on ",
    "Shitah Mekubetzet on ",
)
_COMMENTARY_CUE_TOKENS: tuple[str, ...] = ('רש"י', 'פירש"י', "תוס'", "תוספות", 'ריטב"א', 'רשב"א', 'ר"ן', "מאירי")

# Unambiguous tractate names that rarely function as ordinary prose nouns
_UNAMBIGUOUS_TRACTATE_STEMS: frozenset[str] = frozenset(
    {
        "עירובין",
        "פסחים",
        "חגיגה",
        "יבמות",
        "כתובות",
        "גיטין",
        "קידושין",
        "בבא קמא",
        "בבא מציעא",
        "בבא בתרא",
        "סוטה",
        "כריתות",
        "מעילה",
    }
)
_TALMUDIC_CONTEXT_MARKERS: tuple[str, ...] = (
    'ש"ס',
    "גמ'",
    "גמרא",
    "משנה",
    "מס'",
    "מסכת",
    'רש"י',
    "תוס'",
    'ריטב"א',
    'ר"ן',
    "מייתי",
    "בפרק",
    'פ"ק',
    'פ"ב',
    'פ"ג',
    'פ"ד',
    "דף",
    "ריש",
)

# Generic stratum expectations keyed to canonical `citation_category_for_ref` categories
_STRATUM_CATEGORY_RULES: tuple[tuple[tuple[str, ...], int, tuple[str, ...]], ...] = (
    (('זוה"ק', 'זה"ק', "זוהר", "תיקונים", 'ת"ז'), chron.TIER_GEONIM_ZOHAR, ("zohar_kabbalah",)),
    (('אריז"ל', 'כתבי האריז"ל', 'אר"י', "המקובלים"), chron.TIER_EARLY_ACHARONIM, ("zohar_kabbalah",)),
    (
        ("מדרש", 'מד"ר', 'מ"ר', "במדרש", "רבה", "תנחומא", "פסיקתא", "ילקוט"),
        chron.TIER_CHAZAL,
        ("midrash_aggadah", "midrash_halacha"),
    ),
    (("ספרא", 'תו"כ', "ספרי", "מכילתא"), chron.TIER_CHAZAL, ("midrash_halacha",)),
    (("ירושלמי",), chron.TIER_CHAZAL, ("yerushalmi",)),
    (('ש"ס', "גמ'", "גמרא"), chron.TIER_CHAZAL, ("bavli",)),
    (("משנה", "תוספתא"), chron.TIER_CHAZAL, ("mishnah_tosefta",)),
    (('רמב"ם',), chron.TIER_RISHONIM, ("rishonim", "halacha")),
    (('שו"ע', "שולחן ערוך", "טור"), chron.TIER_EARLY_ACHARONIM, ("halacha", "rishonim", "acharonim_chassidus")),
)

# Prefix-free authority cue stems; proclitics (`ד`, `ו`, `ב`, `כב`, etc.) are matched via `hn.matches_with_proclitics`.
_AUTHORITY_CUE_ROOTS: frozenset[str] = frozenset(
    {
        "שנא",
        "שנאמר",
        "כתיב",
        'כמ"ש',
        "תנן",
        "תניא",
        'ז"ל',
        "אמרו",
        "מדרש",
        'מד"ר',
        'זוה"ק',
        'ש"ס',
        "גמ",
        "משנה",
        "ירושלמי",
        'פירש"י',
        'רש"י',
        "תוס",
        'ריטב"א',
        'כ"ק',
        "רבי",
        "הרב",
        "ספר",
        'אדמו"ר',
    }
    | get_works_registry().get_work_acronym_set()
)
_HONORIFIC_ATTRIBUTION_RE = re.compile(
    r"(?:שמעתי\s+בשם|הגיד|בשם|אמר\s+הר|זצלה\"ה|זצללה\"ה|ז\"ל|כ\"ק|מוהר\"|בעל\s+ה|אדמו\"ר)"
)
_BIBLICAL_OR_CHAZAL_INNER_MARKER_RE = re.compile(
    r"(?:דכתיב|שנאמר|שנא'|כתיב|כמ\"ש|בפסוק|כאמרם|אמרו\s+ז\"ל|בדניאל|בישעי|בתהל|בבראשית|בשמות)"
)


@dataclass(frozen=True)
class ScoringWeights:
    """Immutable dimension weights summing to 1.0."""

    lexical_fidelity: float = 0.22
    relevance: float = 0.18
    topic_alignment: float = 0.14
    surrounding_context: float = 0.14
    work_authority_match: float = 0.12
    span_boundary_integrity: float = 0.08
    chain_coherence: float = 0.06
    chronological_plausibility: float = 0.06


@dataclass(frozen=True)
class AccuracyThresholds:
    """Immutable gating thresholds for triage tiers and auto-accept verification."""

    high_composite_min: float = 0.78
    high_min_dim: float = 0.68
    escalate_composite_max: float = 0.62
    escalate_min_dim: float = 0.40
    auto_accept_composite_min: float = 0.80
    auto_accept_lexical_min: float = 0.72
    auto_accept_relevance_min: float = 0.65
    auto_accept_context_min: float = 0.65
    auto_accept_authority_min: float = 0.75
    auto_accept_chronology_min: float = 0.80
    auto_accept_span_min: float = 0.85
    auto_accept_chain_min: float = 0.75
    bottleneck_weight: float = 0.35


DEFAULT_WEIGHTS = ScoringWeights()
DEFAULT_THRESHOLDS = AccuracyThresholds()


def _expand_proclitic_abbrs(text: str) -> str:
    """Expand Hebrew acronyms even when preceded by proclitics (e.g. `דביו\"ט` -> `יום טוב`)."""
    raw = hn.norm_quotes(strip_diacritics(text or ""))
    out_toks: list[str] = []
    for tok in raw.split():
        exp = hn.expand_search_abbreviations(tok, include_aramaic=True)
        if exp == tok and '"' in tok and len(tok) >= 4:
            for p_len in (1, 2):
                if len(tok) > p_len + 2 and tok[:p_len] in (
                    "ו",
                    "ה",
                    "ב",
                    "כ",
                    "ל",
                    "מ",
                    "ש",
                    "ד",
                    "דב",
                    "דל",
                    "דמ",
                    "וכ",
                    "וב",
                    "ול",
                    "ומ",
                    "וש",
                    "כב",
                    "מש",
                    "כש",
                ):
                    sub = hn.expand_search_abbreviations(tok[p_len:], include_aramaic=True)
                    if sub != tok[p_len:]:
                        exp = sub
                        break
        out_toks.append(exp)
    return " ".join(out_toks)


def _clean_tokens(text: str) -> list[str]:
    expanded = _expand_proclitic_abbrs(text)
    cons = hn.norm_search_text(expanded)
    return [w for w in cons.split() if len(w) >= 2]


def _content_stems(text: str) -> list[str]:
    out: list[str] = []
    for tok in _clean_tokens(text):
        if tok in hn.STOPWORDS_HE or _is_editorial_meta_token(tok):
            continue
        sk = hn.skeleton_word_clean(tok)
        if sk and sk not in hn.ARAMAIC_STOPWORDS_SKEL and len(sk) >= 2:
            if _is_editorial_meta_token(sk):
                continue
            out.append(sk)
    return out


def _stem_with_proclitic_variants(stem: str) -> set[str]:
    """Return a stem and its proclitic-stripped + Hebrew/Aramaic suffix-normalized equivalents."""
    variants = {stem}
    if len(stem) >= 4 and stem[0] in ("ו", "ה", "ב", "כ", "ל", "מ", "ש", "ד"):
        variants.add(stem[1:])
    if len(stem) >= 5 and stem[:2] in (
        "דב",
        "דל",
        "דמ",
        "וב",
        "וכ",
        "ול",
        "ומ",
        "וש",
        "מש",
        "כש",
        "כב",
        "שה",
        "בה",
        "לה",
        "כה",
        "מה",
    ):
        variants.add(stem[2:])
    expanded = set(variants)
    for v in variants:
        if len(v) >= 4 and v.endswith(("א", "ה", "ן", "ם")):
            expanded.add(v[:-1])
        if len(v) >= 5 and v.endswith(("ין", "ים", "יא", "ות", "תא")):
            expanded.add(v[:-2])
    return {x for x in expanded if len(x) >= 2}


def _stem_matches_target(stem: str, target_stem_variants: set[str]) -> bool:
    return bool(_stem_with_proclitic_variants(stem) & target_stem_variants)


def _extract_bavli_tractate(sefaria_ref: str) -> str:
    sref = (sefaria_ref or "").strip()
    if not sref or get_works_registry().is_external_ref(sref):
        return ""
    for prefix in _COMMENTARY_PREFIXES:
        if sref.startswith(prefix):
            sref = sref[len(prefix) :].strip()
            break
    m = _BAVLI_REF_RE.match(sref)
    if not m:
        return ""
    tract = m.group(1).strip()
    return tract if tract in _VALID_BAVLI_TRACTATES else ""


def _zohar_parsha_and_chapter(sefaria_ref: str) -> tuple[str, int | None, int | None]:
    m = _ZOHAR_REF_CH_RE.match((sefaria_ref or "").strip())
    if not m:
        return "", None, None
    parsha = m.group(1).strip()
    ch1 = int(m.group(2))
    # When `C:P1-P2` has `:para` on the left (`group(3)`) and no `:` on the right (`group(5)`), `-P2` is end-paragraph within `ch1`.
    ch2 = int(m.group(4)) if (m.group(4) and (m.group(5) is not None or m.group(3) is None)) else ch1
    return parsha, ch1, ch2


def _has_talmudic_context_marker(probe: str, he_name: str) -> bool:
    if he_name in _UNAMBIGUOUS_TRACTATE_STEMS:
        return True
    # Require an explicit Talmudic/commentary marker or (daf) notation near ambiguous tractate nouns (`שבת`, `סנהדרין`, `סוכה`, ...)
    pattern = rf"(?:{'|'.join(re.escape(m) for m in _TALMUDIC_CONTEXT_MARKERS)})\s*(?:ד|ב|דף\s+)?{re.escape(he_name)}|{re.escape(he_name)}\s*\(?[א-ת\"׳']{{1,4}}[:.]\)?"
    if re.search(pattern, probe):
        return True
    # Also accept proclitic-prefixed `<tractate>` (e.g. `ובסוכה`) + Talmudic citation marker in same clause
    if re.search(rf"(?:^|[\s(\[])[ובכמלהדש]{{0,3}}(?:מסכת\s+)?{re.escape(he_name)}(?:$|[\s)\],.:;])", probe) and any(
        tc in probe
        for tc in ('ש"ס', "גמ'", "גמרא", "מייתי", "תוס'", 'רש"י', 'ריטב"א', "בפרק", 'פ"ק', 'פ"ב', 'פ"ג', 'פ"ד')
    ):
        return True
    return False


def _clause_bounded_slice(seg_raw: str, cs: int, ce: int, left_pad: int = 35, right_pad: int = 12) -> str:
    """Extract a clause-bounded window around `[cs:ce]` without bleeding across major sentence/comma breaks."""
    lo = max(0, cs - left_pad)
    for sep in (".", "?", ";", ","):
        sp = seg_raw.rfind(sep, lo, cs)
        if sp != -1:
            lo = max(lo, sp + 1)
    hi = min(len(seg_raw), ce + right_pad)
    for sep in (".", "?", ";"):
        sp = seg_raw.find(sep, ce, hi)
        if sp != -1:
            hi = min(hi, sp)
    return strip_diacritics(seg_raw[lo:hi])


class CitationCorpusContext:
    """Preloaded offline lookup tables (SQLite segments, IDF stats, Zohar bounds) for fast batch scoring."""

    def __init__(
        self,
        segments_by_ref: dict[str, dict[str, Any]] | None = None,
        token_df: dict[str, int] | None = None,
        total_docs: int = 100_000,
        zohar_max_chapters: dict[str, int] | None = None,
        embedding_cosines: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        self.segments_by_ref: dict[str, dict[str, Any]] = segments_by_ref or {}
        self.token_df: dict[str, int] = token_df or {}
        self.total_docs = max(1, int(total_docs))
        self.zohar_max_chapters: dict[str, int] = zohar_max_chapters or {}
        self.embedding_cosines: dict[str, tuple[float, float]] = embedding_cosines or {}

    def idf(self, stem: str) -> float:
        df = self.token_df.get(stem, 0)
        if df <= 0:
            return math.log(1.0 + self.total_docs)
        return math.log(1.0 + self.total_docs / float(df))

    @classmethod
    def from_sqlite(
        cls,
        sqlite_path: Path | None = None,
        *,
        needed_refs: set[str] | None = None,
        idf_cache_path: Path | None = None,
        dry_run: bool = False,
    ) -> CitationCorpusContext:
        """Build a `CitationCorpusContext` from `local_db/sefaria.sqlite` cleanly without raw sqlite3.connect."""
        eff_sqlite = DEFAULT_SQLITE_PATH if sqlite_path is None else Path(sqlite_path)
        if not eff_sqlite.exists():
            return cls()

        # Never read or overwrite the global production IDF cache when operating on a
        # non-default/temporary SQLite database unless the caller explicitly opted in.
        effective_idf_cache_path: Path | None
        if idf_cache_path is None:
            effective_idf_cache_path = (
                DEFAULT_IDF_CACHE_PATH if eff_sqlite.resolve() == DEFAULT_SQLITE_PATH.resolve() else None
            )
        else:
            effective_idf_cache_path = idf_cache_path

        segments_by_ref: dict[str, dict[str, Any]] = {}
        zohar_max: dict[str, int] = {}
        token_df: dict[str, int] = {}
        total_docs = 100_000

        with open_sqlite(eff_sqlite, readonly=True) as conn:
            row_cnt_row = conn.execute("SELECT COUNT(*) FROM segments").fetchone()
            total_docs = max(1, int(row_cnt_row[0]) if row_cnt_row else 1)
            corpus_epoch = get_sqlite_corpus_epoch(conn)
            sw_hash = hashlib.sha256(
                "|".join(sorted(hn.STOPWORDS_HE) + sorted(hn.ARAMAIC_STOPWORDS_SKEL)).encode("utf-8")
            ).hexdigest()[:16]

            cols_info = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
            has_chron = "chronology_tier" in cols_info and "era_year" in cols_info
            cons_expr = "he_consonants" if "he_consonants" in cols_info else "''"
            sel_cols = (
                f"sefaria_ref, category, he_text, {cons_expr}, he_ref, chronology_tier, era_year"
                if has_chron
                else f"sefaria_ref, category, he_text, {cons_expr}, he_ref, NULL, NULL"
            )
            if needed_refs:
                reg = get_works_registry()
                clean_refs = sorted({r for r in needed_refs if r and not reg.is_external_ref(r)})
                amud_to_canon: dict[str, str] = {}
                extra_base_refs: set[str] = set()
                for cr in list(clean_refs):
                    am_ref = hrr.daf_to_1indexed_amud_ref(cr)
                    if am_ref:
                        amud_to_canon[am_ref] = cr
                    base_tan = _extract_base_tanach_ref(cr)
                    if base_tan:
                        extra_base_refs.add(base_tan)
                fetch_list = sorted(set(clean_refs) | set(amud_to_canon.keys()) | extra_base_refs)
                for idx in range(0, len(fetch_list), 500):
                    chunk = fetch_list[idx : idx + 500]
                    placeholders = ",".join("?" for _ in chunk)
                    for row in conn.execute(
                        f"SELECT {sel_cols} FROM segments WHERE sefaria_ref IN ({placeholders})",
                        chunk,
                    ):
                        rec = {
                            "sefaria_ref": row[0],
                            "category": row[1] or "",
                            "he_text": row[2] or "",
                            "he_consonants": row[3] or "",
                            "he_ref": row[4] or "",
                            "chronology_tier": row[5],
                            "era_year": row[6],
                        }
                        segments_by_ref[row[0]] = rec
                        canon_key = amud_to_canon.get(row[0])
                        if canon_key and canon_key not in segments_by_ref:
                            segments_by_ref[canon_key] = rec

            loaded_idf = False
            loaded_zohar = False
            if effective_idf_cache_path and effective_idf_cache_path.exists():
                try:
                    raw_idf = json.loads(effective_idf_cache_path.read_text(encoding="utf-8"))
                    if (
                        isinstance(raw_idf, dict)
                        and int(raw_idf.get("total_docs", 0)) == total_docs
                        and int(raw_idf.get("corpus_epoch", 0)) == corpus_epoch
                        and raw_idf.get("stopword_schema_hash") == sw_hash
                    ):
                        df_map = raw_idf.get("token_df")
                        if isinstance(df_map, dict):
                            token_df = {str(k): int(v) for k, v in df_map.items()}
                            loaded_idf = True
                        z_map = raw_idf.get("zohar_max_chapters")
                        if isinstance(z_map, dict):
                            zohar_max = {str(k): int(v) for k, v in z_map.items()}
                            loaded_zohar = True
                except FileNotFoundError:
                    pass
                except (OSError, ValueError, TypeError) as exc:
                    log.warning(
                        "Could not load IDF cache %s (%s); recomputing from SQLite.", effective_idf_cache_path, exc
                    )

            if not loaded_zohar:
                for (zref,) in conn.execute("SELECT sefaria_ref FROM segments WHERE sefaria_ref LIKE 'Zohar, %'"):
                    parsha, _ch1, ch2 = _zohar_parsha_and_chapter(zref)
                    if parsha and ch2 is not None and ch2 > zohar_max.get(parsha, 0):
                        zohar_max[parsha] = ch2

            if not loaded_idf and "he_consonants" in cols_info:
                df_counter: Counter[str] = Counter()
                for (he_cons,) in conn.execute("SELECT he_consonants FROM segments WHERE he_consonants IS NOT NULL"):
                    seen_stems: set[str] = set()
                    for tok in (he_cons or "").split():
                        if len(tok) < 2 or tok in hn.STOPWORDS_HE:
                            continue
                        sk = hn.skeleton_word_clean(tok)
                        if len(sk) >= 2 and sk not in hn.ARAMAIC_STOPWORDS_SKEL:
                            seen_stems.add(sk)
                    df_counter.update(seen_stems)
                token_df = {k: v for k, v in df_counter.items() if v >= 2}

            if (not loaded_idf or not loaded_zohar) and effective_idf_cache_path and not dry_run:
                try:
                    atomic_write_json(
                        effective_idf_cache_path,
                        {
                            "schema_version": "1.1.0",
                            "corpus_epoch": corpus_epoch,
                            "total_docs": total_docs,
                            "stopword_schema_hash": sw_hash,
                            "zohar_max_chapters": zohar_max,
                            "token_df": token_df,
                        },
                        indent=None,
                    )
                except OSError as exc:
                    log.debug("Could not write IDF cache %s: %s", effective_idf_cache_path, exc)

        return cls(
            segments_by_ref=segments_by_ref,
            token_df=token_df,
            total_docs=total_docs,
            zohar_max_chapters=zohar_max,
        )

    def fetch_ref(self, conn: sqlite3.Connection | None, sefaria_ref: str) -> dict[str, Any] | None:
        if sefaria_ref in self.segments_by_ref:
            return self.segments_by_ref[sefaria_ref]
        if conn is None or not sefaria_ref:
            return None
        row = conn.execute(
            "SELECT sefaria_ref, category, he_text, he_consonants, he_ref FROM segments WHERE sefaria_ref=?",
            (sefaria_ref,),
        ).fetchone()
        if not row:
            am_ref = hrr.daf_to_1indexed_amud_ref(sefaria_ref)
            if am_ref:
                row = conn.execute(
                    "SELECT sefaria_ref, category, he_text, he_consonants, he_ref FROM segments WHERE sefaria_ref=?",
                    (am_ref,),
                ).fetchone()
        if not row:
            return None
        rec = {
            "sefaria_ref": row[0],
            "category": row[1] or "",
            "he_text": row[2] or "",
            "he_consonants": row[3] or "",
            "he_ref": row[4] or "",
        }
        self.segments_by_ref[sefaria_ref] = rec
        return rec


def _best_window_stem_overlap(anchor_stems: list[str], target_stems: list[str]) -> tuple[float, tuple[int, int] | None]:
    """Return `(best_recall, (win_start_idx, win_end_idx))` for `anchor_stems` in `target_stems`."""
    if not anchor_stems or not target_stems:
        return 0.0, None
    t_variants = {v for ts in target_stems for v in _stem_with_proclitic_variants(ts)}
    global_rec = sum(1 for a in set(anchor_stems) if _stem_matches_target(a, t_variants)) / max(
        1, len(set(anchor_stems))
    )
    win = max(len(anchor_stems) + 6, 12)
    if len(target_stems) <= win:
        return global_rec, (0, len(target_stems))
    best_win = 0.0
    best_bounds: tuple[int, int] = (0, min(len(target_stems), win))
    stride = max(1, len(anchor_stems) // 3)
    for start in range(0, len(target_stems) - win + 1, stride):
        end = start + win
        w_vars = {v for ts in target_stems[start:end] for v in _stem_with_proclitic_variants(ts)}
        ov = sum(1 for a in set(anchor_stems) if _stem_matches_target(a, w_vars)) / max(1, len(set(anchor_stems)))
        if ov > best_win:
            best_win = ov
            best_bounds = (start, end)
    return max(global_rec * 0.85, best_win), best_bounds


_DISPERSION_CACHE: dict[tuple[str, int, str], int] = {}


def _work_prefix_for_dispersion(sefaria_ref: str) -> str:
    s = (sefaria_ref or "").strip()
    if "," in s:
        return s.split(",", 1)[0].strip()
    m = re.match(r"^([A-Za-z\s']+?)\s+\d", s)
    return m.group(1).strip() if m else s


def _anchor_work_dispersion(
    claim_text: str,
    *,
    sqlite_conn: sqlite3.Connection,
) -> int:
    """Return distinct work count containing a short unattributed claim via `segments_fts` (capped at 60 rows)."""
    tokens = [t for t in hn.norm_search_text(hn.expand_search_abbreviations(claim_text or "")).split() if len(t) >= 2]
    if len(tokens) < 2:
        return 0
    q_toks = tokens[:4]
    sig = " ".join(q_toks)
    try:
        db_file = next(
            (str(r[2] or "") for r in sqlite_conn.execute("PRAGMA database_list").fetchall() if r[1] == "main"),
            "",
        )
        epoch = get_sqlite_corpus_epoch(sqlite_conn) if db_file else 0
    except sqlite3.Error:
        return 0
    ck = (db_file, epoch, sig)
    if db_file and ck in _DISPERSION_CACHE:
        return _DISPERSION_CACHE[ck]
    try:
        has_fts = (
            sqlite_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='segments_fts' LIMIT 1"
            ).fetchone()
            is not None
        )
        if not has_fts:
            return 0
        fts_q = f"NEAR({' '.join(chr(34) + t.replace(chr(34), '') + chr(34) for t in q_toks)}, 2)"
        rows = sqlite_conn.execute(
            "SELECT s.sefaria_ref FROM segments_fts f JOIN segments s ON s.rowid = f.rowid WHERE segments_fts MATCH ? LIMIT 60",
            (fts_q,),
        ).fetchall()
    except sqlite3.Error:
        return 0
    works = {_work_prefix_for_dispersion(str(r[0] or "")) for r in rows if r and r[0]}
    count = len(works)
    if db_file:
        if len(_DISPERSION_CACHE) > 2048:
            _DISPERSION_CACHE.clear()
        _DISPERSION_CACHE[ck] = count
    return count


def _score_lexical_fidelity(
    cit: dict[str, Any],
    anchor_text: str,
    target_text: str,
) -> tuple[float, list[str], tuple[int, int] | None]:
    flags: list[str] = []
    if cit.get("source_text_available") is False or not target_text.strip():
        if cit.get("source_text_available") is False:
            flags.append("UNVERIFIED_EXTERNAL_TEXT")
            return 0.45, flags, None
        return 0.25, flags, None

    mode = str(cit.get("citation_mode") or "")
    claim_text = strip_cue_and_formula_tokens(anchor_text)
    if mode != "explicit_locus" and len(anchor_text.split()) >= 2 and is_generic_cue_or_stock_formula(anchor_text):
        if not _content_stems(claim_text):
            flags.append("GENERIC_CUE_OR_GLUE_ANCHOR")
            return 0.45, flags, None

    eval_anchor = claim_text if _content_stems(claim_text) else anchor_text
    a_stems = _content_stems(eval_anchor)
    if not a_stems:
        if mode == "explicit_locus":
            return 0.78, flags, None
        flags.append("GENERIC_CUE_OR_GLUE_ANCHOR")
        return 0.45, flags, None

    # Compare against both raw target and Ketiv-stripped target (`קִּיְּמוּ (וקבל) [וְקִבְּלוּ]`)
    t_stems_raw = _content_stems(target_text)
    t_clean_ketiv = _KETIV_PARENS_RE.sub(" ", target_text)
    t_stems_qere = _content_stems(t_clean_ketiv)

    best_score = 0.0
    best_bounds: tuple[int, int] | None = None
    a_bi = {(a_stems[i], a_stems[i + 1]) for i in range(len(a_stems) - 1)}
    for t_stems in (t_stems_raw, t_stems_qere):
        win_ov, bounds = _best_window_stem_overlap(a_stems, t_stems)
        raw_ov = cm.asymmetric_word_overlap(eval_anchor, target_text)
        t_bi = {(t_stems[i], t_stems[i + 1]) for i in range(len(t_stems) - 1)}
        bi_rec = (len(a_bi & t_bi) / max(1, len(a_bi))) if a_bi else win_ov
        sc = min(1.0, max(win_ov, raw_ov) * 0.65 + bi_rec * 0.35)
        if sc > best_score:
            best_score = sc
            best_bounds = bounds

    score = best_score
    if mode == "paraphrase":
        score = min(1.0, max(score, best_score * 0.90 + 0.18))
    elif mode == "explicit_locus":
        score = min(1.0, max(score, 0.74 if best_score >= 0.25 else 0.68))

    diyuk = cit.get("diyuk_check") or {}
    if diyuk.get("has_verbal_diyuk") and not diyuk.get("diyuk_phrase_in_sefaria", True):
        score = max(0.0, score - 0.25)

    if mode == "direct_quote" and score < 0.45:
        flags.append("LEXICAL_COLLAPSE")
    return round(min(1.0, max(0.0, score)), 4), flags, best_bounds


def _score_relevance(
    cit: dict[str, Any],
    anchor_text: str,
    target_text: str,
    ctx: CitationCorpusContext,
    *,
    lexical_fidelity: float = 0.0,
) -> tuple[float, list[str]]:
    flags: list[str] = []
    if cit.get("source_text_available") is False or not target_text.strip():
        return (0.45 if cit.get("source_text_available") is False else 0.30), flags

    mode = str(cit.get("citation_mode") or "")
    claim_text = strip_cue_and_formula_tokens(anchor_text)
    eval_anchor = claim_text if _content_stems(claim_text) else anchor_text
    a_stems = _content_stems(eval_anchor)
    if not a_stems:
        return (0.76 if mode == "explicit_locus" else 0.45), flags

    t_stems = _content_stems(_KETIV_PARENS_RE.sub(" ", target_text))
    t_variants = {v for ts in t_stems for v in _stem_with_proclitic_variants(ts)}

    total_w = 0.0
    matched_w = 0.0
    rare_matched = 0
    for st in a_stems:
        w = ctx.idf(st)
        total_w += w
        if _stem_matches_target(st, t_variants):
            matched_w += w
            df_val = ctx.token_df.get(st, 0)
            if df_val == 0 or df_val <= max(30, int(ctx.total_docs * 0.025)):
                rare_matched += 1

    idf_ov = (matched_w / total_w) if total_w > 0 else 0.0
    cat = str(cit.get("category") or "")
    is_short_classical_exact = (
        cat in ("tanach", "bavli", "mishnah_tosefta") and len(set(a_stems)) <= 4 and lexical_fidelity >= 0.72
    )

    if mode == "direct_quote" and rare_matched < 2 and len(set(a_stems)) >= 3 and not is_short_classical_exact:
        idf_ov *= 0.58
        flags.append("MISSING_RARE_IDF")

    cid = str(cit.get("citation_id") or "")
    if cid in ctx.embedding_cosines:
        emb_anchor_cos, _emb_topic_cos = ctx.embedding_cosines[cid]
        norm_cos = max(0.0, min(1.0, (emb_anchor_cos - 0.55) / 0.35))
        score = 0.65 * idf_ov + 0.35 * norm_cos
    else:
        score = idf_ov

    if mode in ("paraphrase", "explicit_locus") and (rare_matched >= 1 or lexical_fidelity >= 0.50):
        score = max(score, min(0.90, idf_ov + 0.28))
    elif is_short_classical_exact:
        score = max(score, min(0.92, 0.55 * idf_ov + 0.45 * lexical_fidelity))

    if score < 0.40 and rare_matched < 2 and not is_short_classical_exact and mode != "explicit_locus":
        if "MISSING_RARE_IDF" not in flags:
            flags.append("MISSING_RARE_IDF")
    return round(min(1.0, max(0.0, score)), 4), flags


def _score_topic_alignment(
    cit: dict[str, Any],
    anchor_text: str,
    window_text: str,
    target_text: str,
    maamar_doc: dict[str, Any],
    ctx: CitationCorpusContext,
    *,
    lexical_fidelity: float = 0.0,
) -> tuple[float, list[str]]:
    flags: list[str] = []
    sref = str(cit.get("sefaria_ref") or "")
    if cit.get("source_text_available") is False or not target_text.strip():
        return 0.74, flags

    t_stems = _content_stems(_KETIV_PARENS_RE.sub(" ", target_text))
    t_variants = {v for ts in t_stems for v in _stem_with_proclitic_variants(ts)}
    mavo = maamar_doc.get("mavo") or {}
    title = maamar_doc.get("title") or {}
    maamar_topic_txt = " ".join(
        [
            str(title.get("header_he") or ""),
            str(title.get("dibur_hamatchil_he") or ""),
            trim_word_boundary(str(mavo.get("summary_he") or ""), 400),
        ]
    )
    win_stems = _content_stems(window_text)
    win_variants = {v for ws in win_stems for v in _stem_with_proclitic_variants(ws)}
    topic_stems = _content_stems(maamar_topic_txt)

    win_idf_tot = sum(ctx.idf(st) for st in win_stems) or 1.0
    win_idf_hit = sum(ctx.idf(st) for st in win_stems if _stem_matches_target(st, t_variants))
    win_ratio = min(1.0, (win_idf_hit / win_idf_tot) * 1.65)

    tgt_idf_tot = sum(ctx.idf(st) for st in set(t_stems)) or 1.0
    tgt_idf_hit = sum(ctx.idf(st) for st in set(t_stems) if _stem_matches_target(st, win_variants))
    tgt_in_win = min(1.0, (tgt_idf_hit / tgt_idf_tot) * 1.45)

    topic_hits = sum(1 for st in set(topic_stems) if _stem_matches_target(st, t_variants))
    topic_ratio = min(1.0, topic_hits / max(2, min(8, len(set(topic_stems)))))

    # Smooth monotonic blend: short classical quotes/paraphrases shouldn't fall off a cliff at 0.65
    smooth_lex_prior = min(0.88, max(0.0, 0.24 + 0.78 * lexical_fidelity)) if lexical_fidelity >= 0.48 else 0.0
    score = max(0.65 * max(win_ratio, tgt_in_win) + 0.35 * topic_ratio, smooth_lex_prior)

    cid = str(cit.get("citation_id") or "")
    if cid in ctx.embedding_cosines:
        _a_cos, t_cos = ctx.embedding_cosines[cid]
        norm_t_cos = max(0.0, min(1.0, (t_cos - 0.55) / 0.35))
        score = 0.60 * score + 0.40 * norm_t_cos

    # 1. Generic Zohar & Tanach locational / multi-chapter container integrity
    if is_coarse_tanach_ref(sref):
        score = min(score, 0.35)
        if "MULTI_CHAPTER_SPAN" not in flags:
            flags.append("MULTI_CHAPTER_SPAN")
    parsha, ch1, ch2 = _zohar_parsha_and_chapter(sref)
    if parsha and ch1 is not None and ch2 is not None:
        if (ch2 - ch1) > 2:
            score = min(score, 0.35)
            flags.append("MULTI_CHAPTER_SPAN")
        max_ch = ctx.zohar_max_chapters.get(parsha, 0)
        anc_cons = strip_diacritics(anchor_text + " " + trim_word_boundary(window_text, 80))
        if max_ch >= 8:
            if "סוף " in anc_cons or "בסוף " in anc_cons:
                if (ch1 / max_ch) < 0.70:
                    score = min(score, 0.25)
                    flags.append("PARSHA_POSITION_MISMATCH")
            elif "ריש " in anc_cons or "בתחלת " in anc_cons or "בראש " in anc_cons:
                if (ch1 / max_ch) > 0.30:
                    score = min(score, 0.30)
                    flags.append("PARSHA_POSITION_MISMATCH")

    # 2. Generic Focal-Subject IDF Coverage for epistemic claims (`משמע ד<SUBJECT>...`)
    anc_norm = strip_diacritics(anchor_text)
    prop_m = _PROPOSITION_SPLIT_RE.search(anc_norm)
    if prop_m and cit.get("citation_mode") in ("paraphrase", "explicit_locus", "direct_quote"):
        prop_tail = anc_norm[prop_m.end() :]
        prop_stems = _content_stems(prop_tail)
        head_only = re.split(r"(?:דכתיב|שנאמר|שנא'|כתיב|כמ\"ש)", prop_tail, maxsplit=1)[0]
        head_stems = list(dict.fromkeys(_content_stems(head_only)))[:4]
        if len(head_stems) >= 2 and len(prop_stems) >= 4:
            head_idf = sum(ctx.idf(s) for s in head_stems)
            head_hit_idf = sum(ctx.idf(s) for s in head_stems if _stem_matches_target(s, t_variants))
            if head_idf > 0 and (head_hit_idf / head_idf) < 0.22 and lexical_fidelity < 0.65:
                score = min(score, 0.34)
                flags.append("OFF_TOPIC_SOURCE")

    return round(min(1.0, max(0.0, score)), 4), flags


_CHAZAL_EXPLICIT_CUES: tuple[str, ...] = (
    'כאמרם ז"ל',
    'מאמרם ז"ל',
    'דרשו רז"ל',
    'ארז"ל',
    'אחז"ל',
    'חז"ל',
)


def compute_verse_masked_context_score(
    seg_raw: str,
    cs: int,
    ce: int,
    target_text: str,
) -> tuple[float, int]:
    """Mask shared verse tokens in `[cs, ce]` and measure residual context overlap with non-verse prose in `target_text`.

    Returns `(overlap_ratio, surrounding_stem_count)` where `surrounding_stem_count` is the number of
    non-verse content stems in the Shem MiShmuel clause around `[cs, ce]`.
    """
    if not seg_raw or not target_text or ce <= cs:
        return 1.0, 0
    anc_stems = set(_content_stems(seg_raw[cs:ce]))
    tgt_stems = set(_content_stems(target_text))
    shared_verse = anc_stems & tgt_stems
    if len(shared_verse) < 3:
        return 1.0, 0
    # Surrounding clause in Shem MiShmuel (excluding the anchor itself)
    pre_clause = seg_raw[max(0, cs - 90) : cs]
    for sep in (".", ":", ";", "?"):
        pos = pre_clause.rfind(sep)
        if pos != -1:
            pre_clause = pre_clause[pos + 1 :]
    post_clause = seg_raw[ce : min(len(seg_raw), ce + 90)]
    for sep in (".", ":", ";", "?"):
        pos = post_clause.find(sep)
        if pos != -1:
            post_clause = post_clause[:pos]
    surr_stems = (set(_content_stems(pre_clause)) | set(_content_stems(post_clause))) - shared_verse
    tgt_residual = tgt_stems - shared_verse
    if len(surr_stems) < 2 or not tgt_residual:
        return 1.0, len(surr_stems)
    tgt_variants: set[str] = set()
    for ts in tgt_residual:
        tgt_variants.update(_stem_with_proclitic_variants(ts))
    hits = sum(1 for st in surr_stems if _stem_matches_target(st, tgt_variants))
    return round(hits / len(surr_stems), 4), len(surr_stems)


def _score_surrounding_context(
    cit: dict[str, Any],
    seg_raw: str,
    seg_cits: list[dict[str, Any]],
    maamar_doc: dict[str, Any],
    target_text: str,
) -> tuple[float, list[str]]:
    flags: list[str] = []
    sref = str(cit.get("sefaria_ref") or "")
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    anchor_text = str(anc.get("exact_text") or "")

    score = 0.90
    win_pre = seg_raw[max(0, cs - 180) : cs]
    near_cons = _clause_bounded_slice(seg_raw, cs, ce, left_pad=35, right_pad=12)
    anc_cons = strip_diacritics(anchor_text)

    # 1. Commentary with explicit commentary cue (`פירש"י`, `בתוס'`, `בריטב"א`, `שם`) omitting tractate
    #    must align with the active preceding Bavli/Mishnah tractate within 260 chars
    if sref.startswith(_COMMENTARY_PREFIXES):
        commentary_tract = _extract_bavli_tractate(sref)
        has_commentary_cue = any(cue in near_cons for cue in _COMMENTARY_CUE_TOKENS) or " שם" in near_cons
        anchor_names_tract = any(
            re.search(rf"(?:^|[\s(\[ובכמלהד]){re.escape(he_name)}(?:$|[\s)\],.:;])", near_cons)
            and _has_talmudic_context_marker(near_cons, he_name)
            for he_name, _en in _TRACTATE_STEMS
        )
        if commentary_tract and has_commentary_cue and not anchor_names_tract:
            preceding = [
                c
                for c in seg_cits
                if c.get("citation_id") != cit.get("citation_id")
                and int((c.get("source_anchor") or {}).get("char_end") or 0) <= cs + 10
                and cs - int((c.get("source_anchor") or {}).get("char_end") or 0) <= 260
                and c.get("category") in ("bavli", "mishnah_tosefta")
            ]
            if preceding:
                preceding.sort(key=lambda c: -int((c.get("source_anchor") or {}).get("char_end") or 0))
                prev_tract = _extract_bavli_tractate(str(preceding[0].get("sefaria_ref") or ""))
                if prev_tract and prev_tract != commentary_tract:
                    score = min(score, 0.22)
                    flags.append("CONTEXT_TRACTATE_CONFLICT")

    # 2. Unattributed direct_quote from late Acharonim/Chassidus inside Shem MiShmuel's own discourse
    cue_window = (win_pre[-35:] + " " + anc_cons[:35]).strip()
    has_cue = any(
        hn.matches_with_proclitics(tok.strip(".,;:?!()[]\"'״׳"), _AUTHORITY_CUE_ROOTS)
        for tok in cue_window.split()
        if tok
    )
    if cit.get("citation_mode") == "direct_quote" and not has_cue and target_text:
        tier, _yr = chron.classify_witness_chronology(sref, str(cit.get("category") or ""))
        if tier >= chron.TIER_LATE_ACHARONIM:
            score = min(score, 0.30)
            flags.append("DISCOURSE_ROLE_UNATTRIBUTED_QUOTE")

    # 3. Verse-masked residual context check: if a non-Tanach commentary/Midrash shares >= 3 verse tokens
    #    with the anchor, verify its non-verse prose aligns with Shem MiShmuel's surrounding clause.
    if cit.get("category") not in ("tanach",) and target_text:
        vm_ov, vm_cnt = compute_verse_masked_context_score(seg_raw, cs, ce, target_text)
        if vm_cnt >= 4 and vm_ov == 0.0:
            score = min(score, 0.45)
            flags.append("VERSE_ONLY_CONTEXT_MISMATCH")

    _ = maamar_doc
    return round(min(1.0, max(0.0, score)), 4), flags


def _extract_base_tanach_ref(sref: str) -> str | None:
    """Return the base `<TanachBook> C:V` ref if `sref` is a non-Targum commentary on a Tanach verse."""
    if not sref or " on " not in sref or sref.startswith(("Targum ", "Onkelos ")):
        return None
    base_ref_raw = sref.split(" on ", 1)[1].strip()
    m_tan = re.match(r"^([A-Za-z ]+?\s+\d+:\d+)(?::\d+)*$", base_ref_raw)
    if not m_tan:
        return None
    base_tanach_ref = m_tan.group(1).strip()
    return base_tanach_ref if hrr.citation_category_for_ref(base_tanach_ref, "") == "tanach" else None


def _score_work_authority_match(
    cit: dict[str, Any],
    seg_raw: str,
    ctx: CitationCorpusContext,
    *,
    lexical_fidelity: float = 0.0,
) -> tuple[float, list[str]]:
    flags: list[str] = []
    sref = str(cit.get("sefaria_ref") or "")
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    probe = _clause_bounded_slice(seg_raw, cs, ce, left_pad=30, right_pad=10)
    anc_cons = strip_diacritics(str(anc.get("exact_text") or ""))

    score = 0.95
    reg = get_works_registry()
    is_ext_ref = reg.is_external_ref(sref)
    seg_meta = ctx.segments_by_ref.get(sref) or {}
    sql_cat = str(seg_meta.get("category") or "")
    target_tier, _yr = chron.classify_witness_chronology(sref, sql_cat)
    target_cat = (
        hrr.citation_category_for_ref(sref, sql_cat) if sref and not is_ext_ref else str(cit.get("category") or "")
    )

    # 1. Generic supercommentary-over-base-work detection (`<Acharon> on <BaseWork>` when BaseWork is cued,
    #    or `<Commentator> on <TanachBook> C:V(:S)` shadowing an uncued direct Tanach quote)
    w_ent = reg.lookup_sefaria(sref) if sref and not is_ext_ref else None
    super_of = w_ent.is_supercommentary_of if w_ent else None
    if (" on " in sref or super_of) and target_tier >= chron.TIER_EARLY_ACHARONIM:
        disp_he = strip_diacritics(str(cit.get("display_ref_he") or ""))
        commentator_he = disp_he.split(" על ", 1)[0].split(",", 1)[0].strip() if " על " in disp_he else ""
        commentator_named = bool(commentator_he and len(commentator_he) >= 3 and commentator_he in probe)
        base_part = sref.split(" on ", 1)[1] if " on " in sref else (super_of or "")
        base_cued = (
            (("Zohar" in base_part or super_of == "zohar") and any(z in probe for z in ('זוה"ק', 'זה"ק', "זוהר")))
            or (
                ("Rabbah" in base_part or super_of == "midrash_rabbah")
                and any(m in probe for m in ("מדרש", 'מד"ר', 'מ"ר', "רבה"))
            )
            or (("Mishneh Torah" in base_part or super_of == "mishneh_torah") and 'רמב"ם' in probe)
        )
        if base_cued and not commentator_named:
            score = min(score, 0.25)
            flags.append("SUPERCOMMENTARY_OVER_BASE")

    # 1b. Tanach commentary shadowing an uncued direct Tanach verse quote
    #     (e.g. `Ibn Ezra on Proverbs 21:2:2` when text only quotes `כל דרך איש ישר בעיניו` with no commentator cue)
    base_tanach_ref = (
        _extract_base_tanach_ref(sref)
        if ("SUPERCOMMENTARY_OVER_BASE" not in flags and not is_ext_ref and cit.get("citation_mode") == "direct_quote")
        else None
    )
    if base_tanach_ref:
        probe_norm = hn.norm_quotes(probe)
        disp_he = hn.norm_quotes(strip_diacritics(str(cit.get("display_ref_he") or "")))
        comm_he = disp_he.split(" על ", 1)[0].split(",", 1)[0].strip() if " על " in disp_he else ""
        comm_names = {comm_he} if len(comm_he) >= 3 else set()
        if w_ent is not None:
            for cand_name in (w_ent.sefer_he, w_ent.author_he, *(w_ent.aliases_he or ())):
                cn = hn.norm_quotes(strip_diacritics(str(cand_name or ""))).strip()
                if len(cn) >= 3:
                    comm_names.add(cn)
        comm_named = any(cn in probe_norm for cn in comm_names)
        has_comm_cue = comm_named or any(
            kw in probe_norm
            for kw in (
                'רש"י',
                'רמב"ן',
                'ראב"ע',
                "אבן עזרא",
                'רד"ק',
                "ספורנו",
                'רלב"ג',
                "מצודת",
                'מלבי"ם',
                "אלשיך",
                "אור החיים",
                "פירש",
                "פירוש",
                "בפירוש",
                "מפרש",
            )
        )
        wide_comm_probe = hn.norm_quotes(strip_diacritics(seg_raw[max(0, cs - 95) : min(len(seg_raw), ce + 18)]))
        has_wide_comm = (
            has_comm_cue
            or any(cn in wide_comm_probe for cn in comm_names)
            or any(kw in wide_comm_probe for kw in ('רש"י', 'פירש"י', 'רמב"ן', 'עכ"ל'))
        )
        base_seg = ctx.segments_by_ref.get(base_tanach_ref)
        if not has_wide_comm and base_seg:
            anc_toks = [
                hn.skeleton_vav_yod(w)
                for w in hn.norm_search_text(anc_cons, expand_abbr=True).split()
                if len(w) >= 2 and w not in hn.STOPWORDS_HE
            ]
            base_toks = [
                hn.skeleton_vav_yod(w)
                for w in hn.norm_search_text(str(base_seg.get("he_text") or ""), expand_abbr=True).split()
                if len(w) >= 2 and w not in hn.STOPWORDS_HE
            ]
            non_verse_toks = set(anc_toks) - set(base_toks)
            if len(anc_toks) >= 3 and len(set(anc_toks) & set(base_toks)) >= 3 and len(non_verse_toks) <= 1:
                score = min(score, 0.25)
                flags.append("SUPERCOMMENTARY_OVER_BASE")

    # 2. Generic oral/liturgical framing or explicit prayer-text variant conflict on non-liturgical source
    is_liturgical_ref = (
        sref.startswith(("Siddur ", "Machzor ", "Pesach Haggadah", "Piyyut"))
        or "liturgy" in sql_cat.lower()
        or bool(w_ent and w_ent.author_id == "liturgy_tradition")
    )
    if not is_liturgical_ref:
        diyuk = cit.get("diyuk_check") or {}
        g_note = strip_diacritics(str(diyuk.get("girsa_variant_note_he") or ""))
        has_liturgical_note = bool(_LITURGICAL_GIRSA_NOTE_RE.search(g_note))
        has_oral_cue = bool(_ORAL_LITURGICAL_RE.search(probe))
        has_wording_conflict = bool(g_note) or (cit.get("citation_mode") == "direct_quote" and lexical_fidelity < 0.85)
        is_explicit_non_lit_stratum = (
            target_cat in ("midrash_aggadah", "midrash_halacha", "bavli", "zohar_kabbalah", "tanach")
            and not has_liturgical_note
            and any(m in probe for m in ("מדרש", 'מד"ר', 'זוה"ק', "זוהר", 'בש"ס', "בגמ'", "בפסוק", "הכתוב"))
        )
        if not is_explicit_non_lit_stratum and (has_liturgical_note or (has_oral_cue and has_wording_conflict)):
            score = min(score, 0.40)
            flags.append("LITURGY_VARIANT_CONFLICT")

    # 3. Generic stratum expectations (skip nested biblical/Chazal inner quotes inside outer commentary)
    is_inner_quote = bool(cit.get("cited_via")) or bool(_BIBLICAL_OR_CHAZAL_INNER_MARKER_RE.search(probe))
    for cue_markers, max_expected_tier, expected_cats in _STRATUM_CATEGORY_RULES:
        if any(cm in probe for cm in cue_markers) and not is_ext_ref:
            if target_cat not in expected_cats and "SUPERCOMMENTARY_OVER_BASE" not in flags:
                if target_tier > max_expected_tier:
                    score = min(score, 0.22)
                    flags.append("EXPLICIT_WORK_MISMATCH")
                elif max_expected_tier == chron.TIER_GEONIM_ZOHAR and not (
                    is_inner_quote and target_tier <= chron.TIER_CHAZAL
                ):
                    score = min(score, 0.25)
                    flags.append("EXPLICIT_WORK_MISMATCH")

    # 3b. Hard Chazal-cue chronology ceiling (`כאמרם ז"ל`, `דרשו רז"ל`, `מאמרם ז"ל`, `חז"ל`):
    #     a Rishon/Acharon commentary cannot directly satisfy an explicit Chazal attribution.
    if not is_ext_ref and target_tier >= chron.TIER_RISHONIM and not cit.get("cited_via"):
        probe_norm_c = hn.norm_quotes(probe)
        if any(cm in probe_norm_c for cm in (*_CHAZAL_EXPLICIT_CUES, 'חכז"ל', 'חכמז"ל')):
            score = min(score, 0.22)
            flags.append("CHAZAL_CUE_NON_CHAZAL_WITNESS")

    # 4. Explicit tractate mismatch inside anchor/immediate cue (collect ALL matched tractates, no early-break bias)
    target_tract = _extract_bavli_tractate(sref)
    named_tracts: list[str] = []
    for he_name, en_name in _TRACTATE_STEMS:
        if re.search(rf"(?:^|[\s(\[])[ובכמלהדש]{{0,3}}{re.escape(he_name)}(?:$|[\s)\],.:;])", probe):
            if _has_talmudic_context_marker(probe, he_name):
                named_tracts.append(en_name)
    if (
        named_tracts
        and not is_ext_ref
        and target_tract not in named_tracts
        and not any(nt in sref for nt in named_tracts)
    ):
        in_anchor = any(
            re.search(rf"(?:^|[\s(\[])[ובכמלהדש]{{0,3}}{re.escape(he_name)}(?:$|[\s)\],.:;])", anc_cons)
            and _has_talmudic_context_marker(anc_cons, he_name)
            for he_name, en_name in _TRACTATE_STEMS
            if en_name in named_tracts
        )
        if in_anchor or (len(named_tracts) == 1 and (bool(target_tract) or target_cat not in ("tanach",))):
            score = min(score, 0.20)
            flags.append("EXPLICIT_WORK_MISMATCH")

    return round(min(1.0, max(0.0, score)), 4), flags


def score_work_authority_for_candidate(
    cit: dict[str, Any],
    seg_raw: str,
    *,
    sefaria_ref: str | None = None,
    category: str | None = None,
    sql_category: str = "",
    lexical_fidelity: float = 1.0,
) -> tuple[float, list[str]]:
    """Evaluate `work_authority_match` for an existing or candidate `(sefaria_ref, category)`."""
    probe_ref = sefaria_ref if sefaria_ref is not None else str(cit.get("sefaria_ref") or "")
    probe_cat = category if category is not None else str(cit.get("category") or "")
    probe_cit = dict(cit)
    probe_cit["sefaria_ref"] = probe_ref
    if probe_cat:
        probe_cit["category"] = probe_cat
    if sefaria_ref is not None and sefaria_ref != cit.get("sefaria_ref"):
        # Clear display_ref_he when probing an alternative candidate so stale display metadata cannot mislead.
        probe_cit["display_ref_he"] = ""
    ctx = CitationCorpusContext(
        segments_by_ref={probe_ref: {"sefaria_ref": probe_ref, "category": sql_category or probe_cat}}
        if probe_ref
        else {}
    )
    return _score_work_authority_match(probe_cit, seg_raw, ctx, lexical_fidelity=lexical_fidelity)


def _score_span_boundary_integrity(
    cit: dict[str, Any],
    seg_raw: str,
    target_text: str,
    *,
    matched_win_bounds: tuple[int, int] | None = None,
) -> tuple[float, list[str]]:
    flags: list[str] = []
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    exact = str(anc.get("exact_text") or "")

    score = 1.0

    # 1. Mid-word slice check
    left_mid = cs > 0 and bool(_HE_LETTER_RE.match(seg_raw[cs - 1])) and bool(exact and _HE_LETTER_RE.match(exact[0]))
    right_mid = (
        ce < len(seg_raw) and bool(_HE_LETTER_RE.match(seg_raw[ce])) and bool(exact and _HE_LETTER_RE.match(exact[-1]))
    )
    if left_mid or right_mid:
        score -= 0.70
        flags.append("MID_WORD_SLICE")

    # 2. Clause-crossing transition inside anchor (must co-occur in the SAME local target window, not across 3KB)
    if _CLAUSE_CROSSING_RE.search(exact):
        parts = _CLAUSE_CROSSING_RE.split(exact, maxsplit=1)
        if len(parts) == 2 and target_text:
            pre_stems = _content_stems(parts[0])
            post_stems = _content_stems(parts[1])
            t_stems = _content_stems(_KETIV_PARENS_RE.sub(" ", target_text))
            win_sz = max(14, len(pre_stems) + len(post_stems) + 8)
            co_occurs_locally = False
            if t_stems:
                if len(t_stems) <= win_sz:
                    t_vars = {v for ts in t_stems for v in _stem_with_proclitic_variants(ts)}
                    pre_hit = (
                        (sum(1 for s in pre_stems if _stem_matches_target(s, t_vars)) / max(1, len(pre_stems)))
                        if pre_stems
                        else 1.0
                    )
                    post_hit = (
                        (sum(1 for s in post_stems if _stem_matches_target(s, t_vars)) / max(1, len(post_stems)))
                        if post_stems
                        else 1.0
                    )
                    co_occurs_locally = pre_hit >= 0.65 and post_hit >= 0.65
                else:
                    for st_i in range(0, len(t_stems) - win_sz + 1, 3):
                        w_vars = {v for ts in t_stems[st_i : st_i + win_sz] for v in _stem_with_proclitic_variants(ts)}
                        pre_hit = (
                            (sum(1 for s in pre_stems if _stem_matches_target(s, w_vars)) / max(1, len(pre_stems)))
                            if pre_stems
                            else 1.0
                        )
                        post_hit = (
                            (sum(1 for s in post_stems if _stem_matches_target(s, w_vars)) / max(1, len(post_stems)))
                            if post_stems
                            else 1.0
                        )
                        if pre_hit >= 0.65 and post_hit >= 0.65:
                            co_occurs_locally = True
                            break
            if not co_occurs_locally:
                score -= 0.50
                flags.append("CLAUSE_CROSSING_SPAN")
        else:
            score -= 0.40
            flags.append("CLAUSE_CROSSING_SPAN")

    # 3. Trailing comma + dangling particle
    norm_tail = strip_diacritics(exact).strip()
    if re.search(r",\s*(?:אך|אבל|כי|ולכן|וע\"כ|א\"כ|וגו|וכו)$", norm_tail) or any(
        norm_tail.endswith(" " + dt) for dt in _DANGLING_TAIL_TOKENS
    ):
        score -= 0.35
        flags.append("DANGLING_PREFIX_TAIL")

    # 4. Truncated quote edge: check directionally against stems adjacent to the aligned anchor endpoints
    if target_text and cit.get("citation_mode") == "direct_quote":
        t_stems = _content_stems(_KETIV_PARENS_RE.sub(" ", target_text))
        a_stems = _content_stems(exact)
        win_slice = (
            range(matched_win_bounds[0], min(len(t_stems), matched_win_bounds[1]))
            if matched_win_bounds is not None and t_stems
            else range(len(t_stems))
        )
        first_hits = [
            i
            for i in win_slice
            if a_stems and _stem_matches_target(a_stems[0], _stem_with_proclitic_variants(t_stems[i]))
        ]
        if not first_hits and len(a_stems) >= 2:
            first_hits = [
                max(0, i - 1)
                for i in win_slice
                if _stem_matches_target(a_stems[1], _stem_with_proclitic_variants(t_stems[i]))
            ]
        last_hits = [
            i
            for i in win_slice
            if a_stems and _stem_matches_target(a_stems[-1], _stem_with_proclitic_variants(t_stems[i]))
        ]
        if not last_hits and len(a_stems) >= 2:
            last_hits = [
                min(len(t_stems) - 1, i + 1)
                for i in win_slice
                if _stem_matches_target(a_stems[-2], _stem_with_proclitic_variants(t_stems[i]))
            ]
        right_pos = last_hits[-1] if last_hits else None
        left_candidates = [i for i in first_hits if right_pos is None or i <= right_pos] or first_hits
        left_pos = left_candidates[0] if left_candidates else None

        if left_pos is not None:
            left_t = t_stems[max(0, left_pos - 2) : left_pos]
        elif matched_win_bounds is None:
            left_t = t_stems
        else:
            left_t = []

        if right_pos is not None:
            right_t = t_stems[right_pos + 1 : min(len(t_stems), right_pos + 3)]
        elif matched_win_bounds is None:
            right_t = t_stems
        else:
            right_t = []
        left_variants = {v for ts in left_t for v in _stem_with_proclitic_variants(ts)}
        right_variants = {v for ts in right_t for v in _stem_with_proclitic_variants(ts)}

        exact_head = exact.lstrip().split()[0] if exact.strip() else ""
        head_toks = _clean_tokens(exact_head)
        head_is_cue = bool(head_toks and _is_editorial_meta_token(head_toks[0]))
        if not head_is_cue:
            # Left edge: abort if preceded by sentence/clause punctuation
            if left_variants:
                pre_gap = seg_raw[max(0, cs - 24) : cs]
                pre_m = re.search(r"(\S+)\s+$", pre_gap)
                if pre_m and not re.search(r"[.,;:?!()\[\]—]\s*$", pre_gap):
                    l_tok = pre_m.group(1)
                    if not _is_editorial_meta_token(l_tok.strip(".,;:?!()[]\"'׳״")):
                        l_stems = _content_stems(l_tok)
                        if l_stems and all(_stem_matches_target(s, left_variants) for s in l_stems):
                            score -= 0.35
                            flags.append("TRUNCATED_QUOTE_EDGE")

            # Right edge: abort if current anchor ended on punctuation or next token is delimiter/meta
            if right_variants:
                post_gap = seg_raw[ce : min(len(seg_raw), ce + 24)]
                post_m = re.match(r"^\s+(\S+)", post_gap)
                if post_m and not re.match(r"^[.,;:?!]", post_gap):
                    tok_clean = post_m.group(1).strip(".,;:?!()[]\"'׳״")
                    if not _is_editorial_meta_token(tok_clean) and not tok_clean.startswith(('ע"כ', 'עכ"')):
                        r_stems = _content_stems(tok_clean)
                        if r_stems and all(_stem_matches_target(s, right_variants) for s in r_stems):
                            score -= 0.35
                            if "TRUNCATED_QUOTE_EDGE" not in flags:
                                flags.append("TRUNCATED_QUOTE_EDGE")

    if (
        cit.get("citation_mode") == "direct_quote"
        and cit.get("source_text_available", True)
        and not cit.get("quote_spans")
    ):
        score -= 0.12

    return round(min(1.0, max(0.0, score)), 4), flags


def _score_chain_coherence(
    cit: dict[str, Any],
    seg_raw: str,
    seg_cits: list[dict[str, Any]],
) -> tuple[float, list[str]]:
    flags: list[str] = []
    via = cit.get("cited_via") or []
    children = cit.get("chain_children") or []
    if not via and not children:
        return 1.0, flags

    by_id = {c.get("citation_id"): c for c in seg_cits}
    via_ids = {str(p.get("citation_id") or "") for p in via}
    anc = cit.get("source_anchor") or {}
    cs, ce = int(anc.get("char_start") or 0), int(anc.get("char_end") or 0)
    score = 1.0

    for parent_node in via:
        pid = parent_node.get("citation_id")
        parent = by_id.get(pid)
        if not parent:
            continue
        p_anc = parent.get("source_anchor") or {}
        p_cs, p_ce = int(p_anc.get("char_start") or 0), int(p_anc.get("char_end") or 0)
        strictly_inside = p_cs <= cs and ce <= p_ce and (p_ce - p_cs) > (ce - cs)
        if strictly_inside:
            continue

        # Check for a non-parent intervening block containing this citation (excludes own `via_ids`!)
        intervening_container = any(
            other.get("citation_id") not in ({cit.get("citation_id")} | via_ids)
            and int((other.get("source_anchor") or {}).get("char_start") or 0) <= cs
            and ce <= int((other.get("source_anchor") or {}).get("char_end") or 0)
            and (
                int((other.get("source_anchor") or {}).get("char_end") or 0)
                - int((other.get("source_anchor") or {}).get("char_start") or 0)
            )
            > (ce - cs)
            for other in seg_cits
        )
        if intervening_container:
            score -= 0.75
            if "CROSSES_INTERVENING_BLOCK" not in flags:
                flags.append("CROSSES_INTERVENING_BLOCK")
            continue

        gap = seg_raw[min(p_ce, cs) : max(p_ce, cs)]
        if any(delim in gap for delim in _QUOTE_DELIM_CROSSINGS) or "." in gap or "?" in gap:
            score -= 0.65
            if "CHAIN_CROSSES_DELIM" not in flags:
                flags.append("CHAIN_CROSSES_DELIM")
        elif p_ce > cs and str(parent.get("sefaria_ref") or "").startswith(_COMMENTARY_PREFIXES):
            score -= 0.45
            if "CHAIN_BACKWARD_INVERSION" not in flags:
                flags.append("CHAIN_BACKWARD_INVERSION")

    if len(via) > 1:
        non_nested = 0
        for parent_node in via:
            p = by_id.get(parent_node.get("citation_id"))
            if not p:
                continue
            p_anc = p.get("source_anchor") or {}
            if not (int(p_anc.get("char_start") or 0) <= cs and ce <= int(p_anc.get("char_end") or 0)):
                non_nested += 1
        if non_nested >= 1 and "CROSSES_INTERVENING_BLOCK" not in flags and "CHAIN_CROSSES_DELIM" not in flags:
            score -= 0.45
            flags.append("MULTI_PARENT_NO_CONTAINMENT")

    return round(min(1.0, max(0.0, score)), 4), flags


def _score_chronological_plausibility(
    cit: dict[str, Any],
    seg_raw: str,
    ctx: CitationCorpusContext,
) -> tuple[float, list[str]]:
    flags: list[str] = []
    sref = str(cit.get("sefaria_ref") or "")
    if not sref or get_works_registry().is_external_ref(sref):
        return 0.95, flags

    seg_meta = ctx.segments_by_ref.get(sref) or {}
    sql_cat = str(seg_meta.get("category") or "")
    tier, era_year = chron.classify_witness_chronology(sref, sql_cat)

    if era_year is not None and era_year > 1926:
        flags.append("POST_1926_ANACHRONISM")
        return 0.05, flags

    if tier <= chron.TIER_RISHONIM:
        return 1.0, flags
    if tier == chron.TIER_EARLY_ACHARONIM:
        return 0.92, flags

    # Tier 6 (1751..1926): inspect FULL anchor + local context (`cs-45 : ce+25`) for explicit work/author attribution
    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    probe = strip_diacritics(seg_raw[max(0, cs - 45) : min(len(seg_raw), ce + 25)])
    disp_he = strip_diacritics(str(cit.get("display_ref_he") or ""))
    work_title_he = disp_he.split(",", 1)[0].split(" על ", 1)[0].strip()
    title_tokens = [w for w in work_title_he.split() if len(w) >= 3]
    has_work_title = bool(work_title_he and len(work_title_he) >= 3 and work_title_he in probe) or (
        len(title_tokens) >= 2 and all(t in probe for t in title_tokens[:2])
    )
    has_honorific = bool(_HONORIFIC_ATTRIBUTION_RE.search(probe)) and bool(
        any(t in probe for t in title_tokens) or 'אדמו"ר' in probe or "מגור" in probe or "זצ" in probe
    )
    if has_work_title or has_honorific:
        return 0.95, flags

    method = str((cit.get("verification") or {}).get("method") or "")
    if era_year is not None and era_year >= 1840 and method == "deterministic_ngram":
        flags.append("UNATTRIBUTED_LATE_CONCURRENCY")
        return 0.12, flags
    if era_year is not None and era_year >= 1840:
        flags.append("UNATTRIBUTED_LATE_CONCURRENCY")
        return 0.35, flags
    return 0.72, flags


def _recommended_action(weakest: str, flags: list[str], triage_tier: str) -> str:
    if "UNVERIFIED_EXTERNAL_TEXT" in flags:
        return "resolve_external_source_text"
    if "POST_1926_ANACHRONISM" in flags or "UNATTRIBUTED_LATE_CONCURRENCY" in flags:
        return "re_retrieve_classical_or_prune"
    if "EXPLICIT_WORK_MISMATCH" in flags or "CONTEXT_TRACTATE_CONFLICT" in flags:
        return "re_retrieve_with_context_constraint"
    if "SUPERCOMMENTARY_OVER_BASE" in flags:
        return "prefer_base_work"
    if "LITURGY_VARIANT_CONFLICT" in flags:
        return "prefer_liturgical_witness"
    if "PARSHA_POSITION_MISMATCH" in flags or "OFF_TOPIC_SOURCE" in flags or "MULTI_CHAPTER_SPAN" in flags:
        return "re_retrieve_with_topic_and_position_constraint"
    if (
        "CROSSES_INTERVENING_BLOCK" in flags
        or "CHAIN_CROSSES_DELIM" in flags
        or "CHAIN_BACKWARD_INVERSION" in flags
        or "MULTI_PARENT_NO_CONTAINMENT" in flags
    ):
        return "repair_chain_links"
    if "MID_WORD_SLICE" in flags or "TRUNCATED_QUOTE_EDGE" in flags or "CLAUSE_CROSSING_SPAN" in flags:
        return "snap_or_trim_anchor_span"
    if triage_tier == "high":
        return "none"
    return f"blind_review_{weakest}"


def _cached_scorer_learning_store(path: Path | None = None) -> AdaptiveLearningStore:
    """Return `mtime_ns`-cached `AdaptiveLearningStore` via `smlib.adaptive_learning` SSOT."""
    return get_cached_learning_store(DEFAULT_LEARNING_PATH if path is None else path)


def load_calibrated_scoring_weights(learning_path: Path | None = None) -> ScoringWeights:
    """Load promoted monotonic L2-calibrated `ScoringWeights` from `empirical_learners` when present."""
    try:
        store = _cached_scorer_learning_store(learning_path)
        payloads = store.get_active_payloads("empirical_learners", "calibrated_scorer_weights")
    except (OSError, ValueError):
        return DEFAULT_WEIGHTS
    pay = payloads.get("active_simplex_v1")
    if not isinstance(pay, dict):
        return DEFAULT_WEIGHTS
    raw_vals: list[float] = []
    for dim in DIMENSIONS:
        v = pay.get(dim)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) < 0.02:
            return DEFAULT_WEIGHTS
        raw_vals.append(float(v))
    tot = sum(raw_vals)
    if tot <= 0.0:
        return DEFAULT_WEIGHTS
    normed = [round(v / tot, 6) for v in raw_vals]
    return ScoringWeights(
        lexical_fidelity=normed[0],
        relevance=normed[1],
        topic_alignment=normed[2],
        surrounding_context=normed[3],
        work_authority_match=normed[4],
        span_boundary_integrity=normed[5],
        chain_coherence=normed[6],
        chronological_plausibility=normed[7],
    )


def score_citation(
    cit: dict[str, Any],
    seg_raw: str,
    maamar_doc: dict[str, Any],
    ctx: CitationCorpusContext,
    *,
    sqlite_conn: sqlite3.Connection,
    seg_cits: list[dict[str, Any]] | None = None,
    weights: ScoringWeights = DEFAULT_WEIGHTS,
    thresholds: AccuracyThresholds = DEFAULT_THRESHOLDS,
) -> dict[str, Any]:
    """Compute the 8-dimension `accuracy_scores` payload for one citation entry."""
    sref = str(cit.get("sefaria_ref") or "")
    ref_row = ctx.fetch_ref(sqlite_conn, sref) if sref and not get_works_registry().is_external_ref(sref) else None
    base_tan_ref = _extract_base_tanach_ref(sref)
    if base_tan_ref:
        ctx.fetch_ref(sqlite_conn, base_tan_ref)
    target_text = (ref_row.get("he_text") if ref_row else "") or str(cit.get("canonical_excerpt_he") or "")

    anc = cit.get("source_anchor") or {}
    cs = int(anc.get("char_start") or 0)
    ce = int(anc.get("char_end") or 0)
    anchor_text = str(anc.get("exact_text") or "")
    window_text = seg_raw[max(0, cs - 160) : min(len(seg_raw), ce + 160)] if seg_raw else anchor_text

    if seg_cits is None:
        si = int(cit.get("seg_index") or 0)
        seg_cits = [c for c in (maamar_doc.get("citations") or []) if int(c.get("seg_index") or 0) == si]

    lex_s, f_lex, matched_bounds = _score_lexical_fidelity(cit, anchor_text, target_text)
    rel_s, f_rel = _score_relevance(cit, anchor_text, target_text, ctx, lexical_fidelity=lex_s)

    # Work-dispersion entropy guard: short unattributed anchors matching >= 8 distinct works cannot auto-accept
    claim_for_disp = strip_cue_and_formula_tokens(anchor_text)
    disp_stems = _content_stems(claim_for_disp)
    mode_s = str(cit.get("citation_mode") or "")
    if (
        cit.get("source_text_available") is not False
        and mode_s != "explicit_locus"
        and 1 <= len(set(disp_stems)) <= 4
        and not has_local_explicit_cue(cit, seg_raw)
    ):
        disp_cnt = _anchor_work_dispersion(claim_for_disp, sqlite_conn=sqlite_conn)
        if disp_cnt >= 8 or is_generic_cue_or_stock_formula(anchor_text):
            if "HIGH_DISPERSION_STOCK_IDIOM" not in f_rel:
                f_rel.append("HIGH_DISPERSION_STOCK_IDIOM")
            rel_s = min(rel_s, 0.55)
    top_s, f_top = _score_topic_alignment(
        cit, anchor_text, window_text, target_text, maamar_doc, ctx, lexical_fidelity=lex_s
    )
    ctx_s, f_ctx = _score_surrounding_context(cit, seg_raw, seg_cits, maamar_doc, target_text)
    wrk_s, f_wrk = _score_work_authority_match(cit, seg_raw, ctx, lexical_fidelity=lex_s)
    spn_s, f_spn = _score_span_boundary_integrity(cit, seg_raw, target_text, matched_win_bounds=matched_bounds)
    chn_s, f_chn = _score_chain_coherence(cit, seg_raw, seg_cits)
    chr_s, f_chr = _score_chronological_plausibility(cit, seg_raw, ctx)

    dims = {
        "lexical_fidelity": lex_s,
        "relevance": rel_s,
        "topic_alignment": top_s,
        "surrounding_context": ctx_s,
        "work_authority_match": wrk_s,
        "span_boundary_integrity": spn_s,
        "chain_coherence": chn_s,
        "chronological_plausibility": chr_s,
    }

    eff_w = load_calibrated_scoring_weights() if weights == DEFAULT_WEIGHTS else weights
    w_mean = (
        eff_w.lexical_fidelity * lex_s
        + eff_w.relevance * rel_s
        + eff_w.topic_alignment * top_s
        + eff_w.surrounding_context * ctx_s
        + eff_w.work_authority_match * wrk_s
        + eff_w.span_boundary_integrity * spn_s
        + eff_w.chain_coherence * chn_s
        + eff_w.chronological_plausibility * chr_s
    )
    weakest_dim = min(DIMENSIONS, key=lambda d: (dims[d], d))
    min_dim = dims[weakest_dim]
    composite = round(
        min(1.0, max(0.0, (1.0 - thresholds.bottleneck_weight) * w_mean + thresholds.bottleneck_weight * min_dim)),
        4,
    )
    if cit.get("source_text_available") is False:
        composite = min(composite, 0.45)

    all_flags: list[str] = []
    for f in f_lex + f_rel + f_top + f_ctx + f_wrk + f_spn + f_chn + f_chr:
        if f not in all_flags:
            all_flags.append(f)

    if target_text and get_works_registry().is_external_ref(sref) and hn.is_external_header_or_blurb(target_text, sref):
        if "NON_QUOTE_EXTERNAL_STUB" not in all_flags:
            all_flags.append("NON_QUOTE_EXTERNAL_STUB")
        dims["lexical_fidelity"] = min(dims["lexical_fidelity"], 0.15)
        dims["relevance"] = min(dims["relevance"], 0.15)
        weakest_dim = min(DIMENSIONS, key=lambda d: (dims[d], d))
        min_dim = dims[weakest_dim]
        composite = min(composite, 0.25)

    # Detect crossing partial-overlap spans within the same segment (`a_cs < b_cs < a_ce < b_ce`)
    if ce > cs and seg_cits:
        cur_cid = str(cit.get("citation_id") or "")
        for other in seg_cits:
            if str(other.get("citation_id") or "") == cur_cid:
                continue
            oa = other.get("source_anchor") or {}
            ocs, oce = int(oa.get("char_start") or 0), int(oa.get("char_end") or 0)
            if (cs < ocs < ce < oce) or (ocs < cs < oce < ce):
                if "PARTIAL_OVERLAP_SPAN" not in all_flags:
                    all_flags.append("PARTIAL_OVERLAP_SPAN")
                break

    # Detect homonymous/ambiguous work mismatch against surrounding context
    if sref and window_text:
        disambig = get_works_registry().disambiguate_ambiguous_work(
            sref,
            window_text,
            store=_cached_scorer_learning_store(),
            sqlite_cur=sqlite_conn.cursor(),
        )
        if not disambig["compatible"] and "AMBIGUOUS_TITLE_MISMATCH" not in all_flags:
            all_flags.append("AMBIGUOUS_TITLE_MISMATCH")

    hard_flags = {
        "MID_WORD_SLICE",
        "EXPLICIT_WORK_MISMATCH",
        "CONTEXT_TRACTATE_CONFLICT",
        "CROSSES_INTERVENING_BLOCK",
        "CHAIN_CROSSES_DELIM",
        "MULTI_PARENT_NO_CONTAINMENT",
        "UNATTRIBUTED_LATE_CONCURRENCY",
        "POST_1926_ANACHRONISM",
        "MULTI_CHAPTER_SPAN",
        "PARSHA_POSITION_MISMATCH",
        "OFF_TOPIC_SOURCE",
        "LEXICAL_COLLAPSE",
        "CLAUSE_CROSSING_SPAN",
        "PARTIAL_OVERLAP_SPAN",
        "AMBIGUOUS_TITLE_MISMATCH",
        "GENERIC_CUE_OR_GLUE_ANCHOR",
        "HIGH_DISPERSION_STOCK_IDIOM",
        "NON_QUOTE_EXTERNAL_STUB",
    }
    if (
        min_dim < thresholds.escalate_min_dim
        or composite < thresholds.escalate_composite_max
        or (set(all_flags) & hard_flags)
    ):
        triage_tier = "escalate"
    elif min_dim < thresholds.high_min_dim or composite < thresholds.high_composite_min or all_flags:
        triage_tier = "review"
    else:
        triage_tier = "high"

    return {
        "scorer_version": SCORER_VERSION,
        "composite_score": composite,
        "weakest_dimension": weakest_dim,
        "triage_tier": triage_tier,
        "dimensions": dims,
        "action_flags": all_flags,
        "recommended_action": _recommended_action(weakest_dim, all_flags, triage_tier),
    }


def score_maamar_citations(
    doc: dict[str, Any],
    ctx: CitationCorpusContext,
    *,
    sqlite_conn: sqlite3.Connection,
    write_into_doc: bool = True,
) -> list[dict[str, Any]]:
    """Score every citation in `doc` and optionally attach `verification.accuracy_scores`."""
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments") or []}
    by_seg: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for c in doc.get("citations") or []:
        by_seg[int(c.get("seg_index") or 0)].append(c)

    maamar_weights = load_calibrated_scoring_weights()
    results: list[dict[str, Any]] = []
    for c in doc.get("citations") or []:
        si = int(c.get("seg_index") or 0)
        seg_raw = str((segs_by_idx.get(si) or {}).get("source_raw") or "")
        sc = score_citation(
            c,
            seg_raw,
            doc,
            ctx,
            seg_cits=by_seg[si],
            sqlite_conn=sqlite_conn,
            weights=maamar_weights,
        )
        if write_into_doc:
            ver = c.setdefault("verification", {})
            ver["accuracy_scores"] = sc
        results.append(
            {
                "maamar_id": doc.get("maamar_id"),
                "citation_id": c.get("citation_id"),
                "seg_index": si,
                "sefaria_ref": c.get("sefaria_ref"),
                "method": (c.get("verification") or {}).get("method"),
                "exact_text": (c.get("source_anchor") or {}).get("exact_text"),
                **sc,
            }
        )
    return results


def should_auto_accept(
    cit: dict[str, Any],
    score_obj: dict[str, Any],
    *,
    thresholds: AccuracyThresholds = DEFAULT_THRESHOLDS,
) -> tuple[bool, str]:
    """Hard verification gate: decide if a citation may bypass `blind-mashgiach`."""
    if cit.get("source_text_available") is False:
        return False, "source_text_unavailable"
    if score_obj.get("triage_tier") != "high":
        return False, f"triage_tier={score_obj.get('triage_tier')} flags={score_obj.get('action_flags')}"
    dims = score_obj.get("dimensions") or {}
    comp = float(score_obj.get("composite_score") or 0.0)
    if comp < thresholds.auto_accept_composite_min:
        return False, f"composite_score={comp:.3f}<{thresholds.auto_accept_composite_min}"
    checks = [
        ("lexical_fidelity", thresholds.auto_accept_lexical_min),
        ("relevance", thresholds.auto_accept_relevance_min),
        ("surrounding_context", thresholds.auto_accept_context_min),
        ("work_authority_match", thresholds.auto_accept_authority_min),
        ("chronological_plausibility", thresholds.auto_accept_chronology_min),
        ("span_boundary_integrity", thresholds.auto_accept_span_min),
        ("chain_coherence", thresholds.auto_accept_chain_min),
    ]
    for dim_name, min_val in checks:
        val = float(dims.get(dim_name, 0.0))
        if val < min_val:
            return False, f"{dim_name}={val:.3f}<{min_val}"
    if score_obj.get("action_flags"):
        return False, f"action_flags={score_obj.get('action_flags')}"
    return True, "passed_all_dimension_floors"


SEVERE_ACTION_FLAGS: frozenset[str] = frozenset(
    {
        "EXPLICIT_WORK_MISMATCH",
        "UNATTRIBUTED_LATE_CONCURRENCY",
        "LEXICAL_COLLAPSE",
        "POST_1926_ANACHRONISM",
        "TRUNCATED_QUOTE_EDGE",
        "DANGLING_PREFIX_TAIL",
        "PARTIAL_OVERLAP_SPAN",
        "AMBIGUOUS_TITLE_MISMATCH",
        "GENERIC_CUE_OR_GLUE_ANCHOR",
        "HIGH_DISPERSION_STOCK_IDIOM",
        "NON_QUOTE_EXTERNAL_STUB",
    }
)


def check_status_lattice(
    cit: dict[str, Any],
    audits_by_id: dict[str, dict[str, Any]],
) -> list[str]:
    """Verify status lattice invariant: `verified_exact` requires zero severe flags (or blind re-verification)."""
    ver = cit.get("verification") or {}
    if str(ver.get("status") or "") != "verified_exact":
        return []
    scores = ver.get("accuracy_scores") or {}
    flags = {str(f) for f in (scores.get("action_flags") or [])}
    severe = sorted(flags & SEVERE_ACTION_FLAGS)
    if not severe:
        return []
    aid = str(ver.get("audit_id") or "")
    if audits_by_id and aid in audits_by_id:
        aud = audits_by_id[aid]
        det_chk = aud.get("deterministic_checks") or {}
        if str(aud.get("verdict") or "").startswith("accepted") and (
            aud.get("blind_reverified_after_flags") or det_chk.get("reverified_after_flags")
        ):
            return []
    cid = str(cit.get("citation_id") or "")
    return [f"Citation {cid} has status='verified_exact' despite severe action_flags={severe}"]


def audit_segment_completeness(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Detect likely unlinked explicit citations inside a maamar's segments (Class B completeness audit)."""
    findings: list[dict[str, Any]] = []
    mid = doc.get("maamar_id")
    cits = doc.get("citations") or []
    by_seg: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for c in cits:
        by_seg[int(c.get("seg_index") or 0)].append(c)

    def _span_covered(si: int, start: int, end: int, *, category_filter: set[str] | None = None) -> bool:
        for c in by_seg[si]:
            if category_filter and c.get("category") not in category_filter:
                continue
            for a in [c.get("source_anchor") or {}] + list(c.get("extra_anchors") or []):
                acs, ace = int(a.get("char_start") or 0), int(a.get("char_end") or 0)
                if max(start, acs) < min(end, ace):
                    return True
        return False

    for seg in doc.get("segments") or []:
        si = int(seg.get("seg_index") or 0)
        raw = str(seg.get("source_raw") or "")
        if not raw:
            continue
        findings.extend(
            {
                "maamar_id": mid,
                "seg_index": si,
                "kind": "unlinked_explicit_talmud_daf",
                "char_start": m.start(),
                "char_end": m.end(),
                "snippet": m.group(0),
            }
            for m in _PAREN_DAF_RE.finditer(raw)
            if not _span_covered(si, m.start(), m.end(), category_filter={"bavli", "yerushalmi"})
        )
        findings.extend(
            {
                "maamar_id": mid,
                "seg_index": si,
                "kind": "unlinked_anaphoric_sham",
                "char_start": m.start(),
                "char_end": m.end(),
                "snippet": m.group(0),
            }
            for m in _SHAM_COMMENTARY_RE.finditer(raw)
            if not _span_covered(si, m.start(), m.end())
        )
        findings.extend(
            {
                "maamar_id": mid,
                "seg_index": si,
                "kind": "unlinked_zohar_cue",
                "char_start": m.start(),
                "char_end": m.end(),
                "snippet": m.group(0),
            }
            for m in _SHORT_ZOHAR_CUE_RE.finditer(raw)
            if not _span_covered(si, m.start(), m.end(), category_filter={"zohar_kabbalah"})
        )
    return findings


def find_cross_maamar_witness_upgrades(
    docs: list[dict[str, Any]],
    ctx: CitationCorpusContext,
) -> list[dict[str, Any]]:
    """Cross-Maamar Echo Consistency Oracle: surface parallel-year witness disagreements."""
    clusters: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for doc in docs:
        mid = str(doc.get("maamar_id") or "")
        for c in doc.get("citations") or []:
            anc = str((c.get("source_anchor") or {}).get("exact_text") or "")
            stems = sorted(
                {st for st in _content_stems(anc) if ctx.token_df.get(st, 0) <= max(50, int(ctx.total_docs * 0.03))}
            )
            if len(stems) < 3:
                continue
            sig = tuple(stems[:4])
            sc = (c.get("verification") or {}).get("accuracy_scores") or {}
            clusters[sig].append(
                {
                    "maamar_id": mid,
                    "citation_id": c.get("citation_id"),
                    "seg_index": c.get("seg_index"),
                    "sefaria_ref": c.get("sefaria_ref"),
                    "category": c.get("category"),
                    "composite_score": float(sc.get("composite_score") or 0.0),
                    "exact_text": anc,
                }
            )

    proposals: list[dict[str, Any]] = []
    reg_u = get_works_registry()
    for sig, members in sorted(clusters.items()):
        refs = {
            m["sefaria_ref"] for m in members if m["sefaria_ref"] and not reg_u.is_external_ref(str(m["sefaria_ref"]))
        }
        if len(refs) <= 1:
            continue
        best = max(members, key=lambda m: (m["composite_score"], 1 if " on " not in str(m["sefaria_ref"]) else 0))
        proposals.extend(
            {
                "stem_signature": list(sig),
                "target_maamar_id": m["maamar_id"],
                "target_citation_id": m["citation_id"],
                "current_ref": m["sefaria_ref"],
                "current_score": m["composite_score"],
                "recommended_ref": best["sefaria_ref"],
                "donor_maamar_id": best["maamar_id"],
                "donor_score": best["composite_score"],
            }
            for m in members
            if m["sefaria_ref"] != best["sefaria_ref"] and best["composite_score"] - m["composite_score"] >= 0.08
        )
    return proposals


def build_remediation_queue(
    docs: list[dict[str, Any]],
    ctx: CitationCorpusContext,
    *,
    sqlite_conn: sqlite3.Connection,
    write_into_docs: bool = False,
) -> dict[str, Any]:
    """Score all citations across `docs` and emit a ranked, actionable remediation queue."""
    all_scored: list[dict[str, Any]] = []
    completeness_gaps: list[dict[str, Any]] = []
    for doc in docs:
        all_scored.extend(score_maamar_citations(doc, ctx, sqlite_conn=sqlite_conn, write_into_doc=write_into_docs))
        completeness_gaps.extend(audit_segment_completeness(doc))

    tier_counts = Counter(item["triage_tier"] for item in all_scored)
    weakest_counts = Counter(item["weakest_dimension"] for item in all_scored if item["triage_tier"] != "high")
    flag_counts = Counter(flag for item in all_scored for flag in item["action_flags"])

    queue = [item for item in all_scored if item["triage_tier"] != "high"]
    tier_rank = {"escalate": 0, "review": 1, "high": 2}
    queue.sort(
        key=lambda it: (
            tier_rank.get(it["triage_tier"], 2),
            it["composite_score"],
            it["maamar_id"] or "",
            it["citation_id"] or "",
        )
    )

    cross_upgrades = find_cross_maamar_witness_upgrades(docs, ctx)
    return {
        "scorer_version": SCORER_VERSION,
        "total_citations": len(all_scored),
        "tier_counts": dict(tier_counts),
        "weakest_dimension_counts": dict(weakest_counts.most_common()),
        "action_flag_counts": dict(flag_counts.most_common()),
        "completeness_gap_count": len(completeness_gaps),
        "completeness_gaps": completeness_gaps,
        "cross_maamar_upgrades": cross_upgrades,
        "remediation_queue": queue,
    }
