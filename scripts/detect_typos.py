#!/usr/bin/env python3
"""
Multi-Channel Rabbinic Typo Detection, Two-Stage Verification & Diplomatic Marking Pipeline.

Channels:
  A. Sefaria's `Sefaria/BEREL_3.0-hebrew-error-detector` (token classification over
     sliding word windows, cached locally via HuggingFace).
  B. Live Sefaria API diff (`Shem MiShmuel, Vayeshev` and `Shem MiShmuel, Chanukah`)
     against diplomatic Piotrków `source_raw`.
  C. 68-volume Shem MiShmuel + 715K classical Sefaria vocabulary hapax / OCR confusion /
     medial-final-letter / split-word / joined-word detection.
  D. Verified citation-anchor vs. canonical excerpt diff (catches misprinted book names
     such as `ה' מלאכים` -> `ה' מלכים` and 1-edit quote corruptions).

Subcommands:
  --download-model                 Download BEREL error detector into local HF cache
  --fetch-sefaria-live --run-dir   Fetch live Sefaria Vayeshev & Chanukah JSON
  --scan --run-dir                 Run all offline channels & emit triage batches
  --prepare-blind --run-dir        Strip triage rationale & inject Canary Decoys
  --apply --run-dir                Enforce Canary gate & apply verified typos/nikud fixes
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import math
import re
import sqlite3
import sys
import urllib.parse
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rapidfuzz.distance import Levenshtein

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_data as hrd
import nikud_aligner as na
import ocr_scan_witness as osw
import rashei_tevos_resolver as rtr
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    check_channel_precision_red_flags,
    get_cached_learning_store,
    record_typo_run_feedback,
    resolve_learning_path,
    sync_contextual_overrides_to_learning,
)
from smlib.batching import derive_run_seed, pack_batches
from smlib.blind import (
    enforce_canary_gate,
    gate,
    inject_canary_decoys,
    load_typed_verdicts_map,
)
from smlib.schemas import JsonObject, TextTypoNoteDict, TypoBlindVerdict, TypoTriageVerdict, load_range_plan
from smlib.catalog import NODE_CATALOG, SECTION_META_BY_ID
from smlib.hebrew_norm import (
    int_to_hebrew_gematria,
    norm_quotes,
    parse_hebrew_gematria,
    skeleton_vav_yod,
    strip_proclitics,
)
from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
from smlib.hebrew_text import (
    DIACRITICS_RE,
    HEBREW_LETTER_RE,
    clean_html,
    norm_search_consonants,
    strip_diacritics,
)
from smlib.io import (
    atomic_write_json,
    get_sqlite_corpus_epoch,
    open_readonly_or_empty_sqlite,
    open_sqlite,
)
from smlib.logging_utils import get_logger, record_pipeline_issue
from smlib.net import HostRateLimiter, http_get_json, http_post_json

log = get_logger("detect_typos")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
MANIFEST_PATH = DATA_DIR / "manifest.json"
LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
TYPO_OVERRIDES_PATH = LOCAL_DB / "typo_overrides.json"
CONTEXTUAL_OVERRIDES_PATH = LOCAL_DB / "nikud_contextual_overrides.json"
ROUTED_NIKUD_TYPOS_PATH = LOCAL_DB / "nikud_routed_typo_candidates.json"
TYPO_AUDIT_LOG_PATH = LOCAL_DB / "logs" / "typo_audit_summary.json"

HEBREW_ALPHABET = tuple("אבגדהוזחטיךכלםמןנסעףפץצקרשת")
FINAL_TO_MEDIAL = {"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ"}
MEDIAL_FINAL_RE = re.compile(r"[ךםןףץ](?=[\u05D0-\u05EA])")
PLAIN_HEB_RE = re.compile(r"^[\u05D0-\u05EA]+$")
SEG_REF_RE = re.compile(r"^Shem MiShmuel,\s+(.+?)\s+(\d+):(\d+)$")
_SINGLE_CH_SEG_REF_RE = re.compile(r"^Shem MiShmuel,\s+(Introduction)\s+(\d+)$", re.I)

_SEFARIA_NODE_TO_SEC_ID: dict[str, str] = {}
for _sef_k, (_sec_id, _vol, _stype, _ord, _title_he, _aliases) in NODE_CATALOG.items():
    _SEFARIA_NODE_TO_SEC_ID[_sef_k.lower()] = _sec_id
    _SEFARIA_NODE_TO_SEC_ID[_sec_id.lower()] = _sec_id


def resolve_section_id(name: str) -> str | None:
    """Resolve any Sefaria node key, section_id, or catalog alias into canonical section_id."""
    key = (name or "").strip().lower()
    if not key:
        return None
    if key in _SEFARIA_NODE_TO_SEC_ID:
        return _SEFARIA_NODE_TO_SEC_ID[key]
    norm_hyph = key.replace(" ", "-").replace("_", "-")
    if norm_hyph in _SEFARIA_NODE_TO_SEC_ID:
        return _SEFARIA_NODE_TO_SEC_ID[norm_hyph]
    for sec_id, meta in SECTION_META_BY_ID.items():
        for al in meta.get("aliases", []):
            if str(al).strip().lower() == key:
                return sec_id
    return None


def sefaria_live_url_for_section(sec_id: str) -> str | None:
    """Build the Sefaria v1/texts API URL for any canonical Shem MiShmuel section."""
    canon_id = resolve_section_id(sec_id)
    if not canon_id or canon_id not in SECTION_META_BY_ID:
        return None
    book_ref = SECTION_META_BY_ID[canon_id]["sefaria_book_ref"]
    enc_ref = urllib.parse.quote(book_ref)
    return f"https://www.sefaria.org/api/texts/{enc_ref}?context=0&pad=0"


def resolve_typo_live_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_sefaria_live"
    if p.exists():
        return p
    legacy = run_dir / "sefaria_live"
    return legacy if legacy.exists() else p


def resolve_typo_vocab_path(run_dir: Path) -> Path:
    p = run_dir / "typo_vocab_stats.json"
    if p.exists():
        return p
    legacy = run_dir / "vocab_stats.json"
    return legacy if legacy.exists() else p


def resolve_typo_candidates_path(run_dir: Path) -> Path:
    p = run_dir / "typo_candidates.json"
    if p.exists():
        return p
    legacy = run_dir / "candidates.json"
    if legacy.exists():
        try:
            doc = json.loads(legacy.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and "total_candidates" in doc and isinstance(doc.get("candidates"), list):
                cands = doc["candidates"]
                if not cands or (isinstance(cands[0], dict) and "tid" in cands[0]):
                    return legacy
        except (OSError, ValueError) as exc:
            log.debug("Could not inspect legacy typo candidates %s (%s)", legacy, exc)
    return p


def resolve_typo_triage_batches_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_triage_batches"
    if p.exists():
        return p
    legacy = run_dir / "triage_batches"
    if legacy.is_dir() and any(legacy.glob("tbatch_*.json")):
        return legacy
    return p


def resolve_typo_triage_authored_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_triage_authored"
    if p.exists():
        return p
    legacy = run_dir / "triage_authored"
    if legacy.is_dir() and any(legacy.glob("tverdict_*.json")):
        return legacy
    return p


def resolve_typo_blind_batches_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_blind_batches"
    if p.exists():
        return p
    legacy = run_dir / "blind_batches"
    if legacy.is_dir() and any(legacy.glob("tbbatch_*.json")):
        return legacy
    return p


def resolve_typo_blind_verdicts_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_blind_verdicts"
    if p.exists():
        return p
    legacy = run_dir / "blind_verdicts"
    if legacy.is_dir() and any(legacy.glob("tbverdict_*.json")):
        return legacy
    return p


def resolve_typo_nikud_proposed_path(run_dir: Path) -> Path:
    p = run_dir / "typo_nikud_fixes_proposed.json"
    if p.exists():
        return p
    legacy = run_dir / "nikud_fixes_proposed.json"
    return legacy if legacy.exists() else p


def resolve_typo_nikud_extra_path(run_dir: Path) -> Path:
    p = run_dir / "typo_nikud_fixes_extra.json"
    if p.exists():
        return p
    legacy = run_dir / "nikud_fixes_extra.json"
    return legacy if legacy.exists() else p


OCR_CONFUSION_GROUPS: tuple[str, ...] = (
    "ויזן",
    "דרך",
    "החת",
    "בכפךף",
    "מסם",
    "גנן",
    "עצץ",
    "טמ",
    "שע",
    "אע",
    "כנ",
)
OCR_CONFUSION_MAP: dict[str, set[str]] = {}
for _grp in OCR_CONFUSION_GROUPS:
    for _ch in _grp:
        OCR_CONFUSION_MAP.setdefault(_ch, set()).update(_grp)
for _fch, _mch in FINAL_TO_MEDIAL.items():
    OCR_CONFUSION_MAP.setdefault(_fch, set()).add(_mch)
    OCR_CONFUSION_MAP.setdefault(_mch, set()).add(_fch)


def _get_citation_cue_stopwords(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("typo_citation_cue_stopwords", learning_path=learning_path)


def get_geresh_typo_watchlist(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("geresh_typo_watchlist", learning_path=learning_path)


CITATION_CUE_STOPWORDS: frozenset[str] = _get_citation_cue_stopwords()
_GERESH_TYPO_WATCHLIST: frozenset[str] = get_geresh_typo_watchlist()

_PIOTRKOW_ELISION_EXTRA_BASES: frozenset[str] = frozenset(
    {
        "הי'",
        "יהי'",
        "עלי'",
        "אלי'",
        "תי'",
        "שני'",
        "ידי'",
        "פני'",
        "עיני'",
        "אחרי'",
        "לפני'",
        "מיני'",
        "חיי'",
        "תחי'",
        "ראי'",
        "שרי'",
        "תלוי'",
        "גלוי'",
        "פנוי'",
        "בנוי'",
        "רצוי'",
        "שנוי'",
        "קרוי'",
        "מצוי'",
        "דאי'",
        "מאי'",
        "מיש'",
        "ואמרי'",
        "אמרי'",
    }
)

_VALID_PIOTRKOW_GERESH_BASES: frozenset[str] = (
    frozenset(na.EXPLICIT_GERESH_EXPANSIONS.keys())
    | frozenset(na.SKIP_GERESH_EXACT)
    | frozenset(rtr.GERESH_UNAMBIGUOUS.keys())
    | _PIOTRKOW_ELISION_EXTRA_BASES
) - _GERESH_TYPO_WATCHLIST

_GERESH_PROCLITIC_PREFIXES: tuple[str, ...] = tuple(
    sorted(
        {
            "ו",
            "ה",
            "ב",
            "כ",
            "ל",
            "מ",
            "ש",
            "ד",
            "וה",
            "וב",
            "וכ",
            "ול",
            "ומ",
            "וש",
            "וד",
            "שה",
            "שב",
            "שכ",
            "של",
            "שמ",
            "שד",
            "דה",
            "דב",
            "דכ",
            "דל",
            "דמ",
            "בה",
            "כה",
            "לה",
            "מה",
            "כש",
            "וכש",
            "כשה",
            "ובב",
            "שבב",
            "מהב",
        },
        key=len,
        reverse=True,
    )
)

_PROCLITIC_STACK_RE = re.compile(r"^(?:ו?[דש]?[בכלמ]?ה?|כש[הבכלמ]?|וכש[הבכלמ]?|מה[בכל]?|מב[ה]?)(.+)$")

_COLLOCATION_STOPWORDS: frozenset[str] = frozenset(
    {
        "את",
        "של",
        "על",
        "אל",
        "מן",
        "עם",
        "כל",
        "כי",
        "אם",
        "או",
        "גם",
        "רק",
        "אך",
        "לא",
        "אין",
        "יש",
        "הוא",
        "היא",
        "הם",
        "הן",
        "היה",
        "זה",
        "זאת",
        "אלו",
        "אשר",
        "כמו",
        "כן",
        "כך",
        "אבל",
        "עוד",
        "מה",
        "מי",
        "בו",
        "בה",
        "לו",
        "לה",
        "בהם",
        "להם",
        "לפי",
        "ענין",
        "דבר",
        "הנה",
        "והנה",
        "וזה",
        "שזה",
        "ואין",
        "ולא",
        "וגם",
        "שכל",
        "ואת",
        "ועל",
        "אלא",
        "הרי",
    }
)

LEGITIMATE_REDUPLICATIONS: frozenset[str] = frozenset(
    {
        "יום",
        "איש",
        "שנה",
        "חודש",
        "בבוקר",
        "פעם",
        "מעט",
        "קימעא",
        "מאד",
        "מאוד",
        "סוף",
        "לך",
        "למעלה",
        "למטה",
        "חבילות",
        "טרף",
        "מנא",
        "הן",
        "אלו",
        "ואלו",
        "שכלתי",
        "עורי",
        "ששה",
        "גילדי",
        "לבי",
        "קדש",
        "קדוש",
        "אמן",
        "ברוך",
        "דוד",
        "אברהם",
        "יעקב",
        "משה",
        "שמואל",
        "יוסף",
        "אהרן",
        "כל",
        "כולם",
        "זה",
        "זו",
        "אחד",
        "שנים",
        "עשרה",
        "מאה",
        "אלף",
        "סביב",
        "הלוך",
        "דרור",
        "כבוד",
        "נעים",
        "שלום",
        "צדיק",
        "רשע",
        "חיה",
        "רצוא",
        "כה",
        "שם",
        "פה",
        "מטה",
        "מעלה",
        "ראשונה",
        "לאט",
        "רגע",
        "עדה",
        "לפי",
        "אין",
        "הרבה",
    }
)

_BIBLIO_GENERIC_WORDS: frozenset[str] = frozenset(
    {
        "הלכות",
        "פרשת",
        "פרשה",
        "מסכת",
        "פרק",
        "ספר",
        "מדרש",
        "רבה",
        "תלמוד",
        "בבלי",
        "ירושלמי",
        "משנה",
        "תורה",
        "רמבם",
        "זוהר",
        "הקדוש",
        "שולחן",
        "ערוך",
        "חלק",
        "סימן",
        "סעיף",
        "דף",
        "עמוד",
        "קטן",
        "גדול",
        "אות",
        "אורח",
        "חיים",
        "יורה",
        "דעה",
        "אבן",
        "העזר",
        "חושן",
        "משפט",
        "בראשית",
        "שמות",
        "ויקרא",
        "במדבר",
        "דברים",
        "וישב",
        "מקץ",
        "חנוכה",
    }
)

_BIBLIO_CUE_PRECEDERS: frozenset[str] = frozenset(
    {
        "ה'",
        "ה׳",
        "בה'",
        "בה׳",
        "מה'",
        "מה׳",
        "הל'",
        "הל׳",
        "מהל'",
        "מהל׳",
        "הלכות",
        "בהלכות",
        "מהלכות",
        "מס'",
        "מס׳",
        "במס'",
        "במס׳",
        "ובמס'",
        "ובמס׳",
        "מסכת",
        "במסכת",
        "ובמסכת",
        "ומסכת",
        'ש"ס',
        "ש״ס",
        'בש"ס',
        "בש״ס",
        'כבש"ס',
        "כבש״ס",
        "גמ'",
        "גמ׳",
        "בגמ'",
        "בגמ׳",
        "גמרא",
        "בגמרא",
        "ובגמרא",
        'רמב"ם',
        "רמב״ם",
        'ברמב"ם',
        "ברמב״ם",
        'וברמב"ם',
        "וברמב״ם",
        "בטור",
        'בשו"ע',
        'שו"ע',
        "פ'",
        "פ׳",
        "בפ'",
        "בפ׳",
        "פרשת",
        "בפרשת",
        "ופרק",
        "ובפרק",
        "פרק",
        "בפרק",
        "פרשה",
        "מדרש",
        "במדרש",
        "ובמדרש",
        "זוהר",
        'זוה"ק',
        'בזוה"ק',
        "ובסוף",
        "בסוף",
        "סוף",
        "בריש",
        "ריש",
        "בתלמוד",
    }
)

_GEMATRIA_LOCATOR_CUES: frozenset[str] = frozenset(
    {
        "פ'",
        "פ׳",
        "בפ'",
        "בפ׳",
        "פרק",
        "דף",
        "סי'",
        "סי׳",
        "סימן",
        "סעיף",
        "אות",
    }
)


@dataclass(frozen=True)
class TypoDetectionConfig:
    """Immutable configuration controlling multi-channel typo detection and verification."""

    berel_model_id: str = "Sefaria/BEREL_3.0-hebrew-error-detector"
    berel_high_threshold: float = 0.872
    berel_triage_threshold: float = 0.86
    berel_common_word_threshold: float = 0.94
    berel_common_word_min_sm: int = 20
    berel_attested_threshold: float = 0.92
    berel_attested_classical_min: int = 25
    berel_corrob_threshold: float = 0.35
    berel_rt_override_threshold: float = 0.96
    window_words: int = 140
    window_stride: int = 100
    max_length: int = 256
    hapax_max_sm_count: int = 2
    hapax_max_classical_count: int = 2
    proclitic_stem_min_sm: int = 15
    proclitic_stem_min_classical: int = 200
    recurring_ocr_max_sm: int = 2
    recurring_ocr_max_classical: int = 150
    recurring_ocr_min_ratio: float = 40.0
    recurring_ocr_neighbor_min_sm: int = 10
    recurring_ocr_neighbor_min_classical: int = 1000
    edit2_hapax_min_len: int = 5
    neighbor_min_sm_count: int = 30
    neighbor_min_classical_count: int = 500
    min_word_len: int = 4
    mlm_model_id: str = "Sefaria/BERURIA"
    mlm_max_length: int = 1024
    mlm_max_subtokens: int = 4
    mlm_logodds_threshold: float = 3.5
    mlm_max_targets_per_seg: int = 40
    collocation_min_alt_bigram: int = 5
    collocation_max_orig_bigram: int = 1
    collocation_max_orig_sm: int = 40
    collocation_common_min_alt_bigram: int = 12
    canary_ratio: float = 0.12
    min_canaries: int = 6
    canary_max_false_accept_rate: float = 0.03


DEFAULT_CONFIG = TypoDetectionConfig()

_LEAD_TRIM_CHARS = ".,;:!?()[]{}<>\"'״׳”’“‘-–—/"
_TRAIL_PUNCT_CHARS = '.,;:!?()[]{}<>"״”’“‘-–—/'


def trim_token_span(raw: str, ws_start: int, ws_end: int) -> tuple[int, int, str]:
    """Trim outer punctuation from raw[ws_start:ws_end] while preserving internal quotes and Rabbinic geresh."""
    s, e = ws_start, ws_end
    while s < e and raw[s] in _LEAD_TRIM_CHARS:
        s += 1
    while e > s:
        ch = raw[e - 1]
        if ch in _TRAIL_PUNCT_CHARS:
            e -= 1
        elif ch in ("'", "\u05f3"):
            # Keep geresh only when attached right after a Hebrew letter (e.g. הי', וכו')
            if e - 2 >= s and HEBREW_LETTER_RE.match(raw[e - 2]):
                break
            e -= 1
        else:
            break
    return s, e, raw[s:e]


def strip_outer_punct(tok: str) -> tuple[str, str, str]:
    """Split token into (leading_punct, core, trailing_punct)."""
    s, e, core = trim_token_span(tok, 0, len(tok))
    return tok[:s], core, tok[e:]


def extract_context_window(raw: str, char_start: int, char_end: int, radius_words: int = 20) -> str:
    """Return a clean window of ~2*radius_words centered on raw[char_start:char_end] with 【target】 markers."""
    before_words = raw[:char_start].split()
    after_words = raw[char_end:].split()
    left = " ".join(before_words[-radius_words:])
    right = " ".join(after_words[:radius_words])
    target = raw[char_start:char_end]
    prefix = (left + " ") if left else ""
    suffix = (" " + right) if right else ""
    ellipsis_l = "… " if len(before_words) > radius_words else ""
    ellipsis_r = " …" if len(after_words) > radius_words else ""
    return f"{ellipsis_l}{prefix}【{target}】{suffix}{ellipsis_r}".strip()


def _load_all_shards() -> list[tuple[Path, JsonObject]]:
    return [(sp, json.loads(sp.read_text(encoding="utf-8"))) for sp in sorted(SHARDS_DIR.rglob("*.json"))]


def _has_double_vowel(text: str) -> bool:
    for bchar, cmarks in na.cluster_hebrew(text):
        if HEBREW_LETTER_RE.match(bchar) and len(na.VOWEL_ONLY_RE.findall(cmarks)) > 1:
            return True
    return False


def _is_ocr_confused_pair(a: str, b: str) -> bool:
    if a == b:
        return False
    return b in OCR_CONFUSION_MAP.get(a, ())


def generate_edit1_neighbors(
    word: str,
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    *,
    min_sm: int = 30,
    min_classical: int = 500,
) -> list[JsonObject]:
    """Generate high-frequency 1-edit and 2-word-split Hebrew neighbors in O(|word| * |alphabet|)."""
    cands: dict[str, JsonObject] = {}
    n = len(word)

    def _maybe_add(cand: str, edit_kind: str, ocr_match: bool = False) -> None:
        sm_c = int(sm_counts.get(cand, 0))
        cl_c = int(classical_counts.get(cand, 0))
        if sm_c < min_sm and cl_c < min_classical:
            return
        score = (sm_c * 12) + cl_c + (5000 if ocr_match else 0)
        prev = cands.get(cand)
        if prev is None or score > prev["score"]:
            cands[cand] = {
                "word": cand,
                "edit_kind": edit_kind,
                "ocr_pair": ocr_match,
                "sm_count": sm_c,
                "classical_count": cl_c,
                "score": score,
            }

    # 1. Substitutions
    for i in range(n):
        orig_ch = word[i]
        for ch in HEBREW_ALPHABET:
            if ch == orig_ch:
                continue
            _maybe_add(word[:i] + ch + word[i + 1 :], "sub", ocr_match=_is_ocr_confused_pair(orig_ch, ch))

    # 2. Deletions (extra letter in typo)
    if n >= 4:
        for i in range(n):
            _maybe_add(word[:i] + word[i + 1 :], "del", ocr_match=False)

    # 3. Insertions (missing letter in typo)
    for i in range(n + 1):
        for ch in HEBREW_ALPHABET:
            _maybe_add(word[:i] + ch + word[i:], "ins", ocr_match=False)

    # 4. Adjacent transpositions
    for i in range(n - 1):
        if word[i] != word[i + 1]:
            _maybe_add(word[:i] + word[i + 1] + word[i] + word[i + 2 :], "trans", ocr_match=False)

    # 5. Joined two-word splits (w1 + " " + w2)
    if n >= 5:
        for cut in range(2, n - 1):
            w1, w2 = word[:cut], word[cut:]
            sm1, sm2 = int(sm_counts.get(w1, 0)), int(sm_counts.get(w2, 0))
            cl1, cl2 = int(classical_counts.get(w1, 0)), int(classical_counts.get(w2, 0))
            if (sm1 >= 25 or cl1 >= min_classical) and (sm2 >= 25 or cl2 >= min_classical):
                joined_sugg = f"{w1} {w2}"
                score = min(sm1, sm2) * 12 + min(cl1, cl2) + 3000
                cands[joined_sugg] = {
                    "word": joined_sugg,
                    "edit_kind": "split_joined",
                    "ocr_pair": False,
                    "sm_count": min(sm1, sm2),
                    "classical_count": min(cl1, cl2),
                    "score": score,
                }

    ranked = sorted(cands.values(), key=lambda x: (-x["score"], x["word"]))
    return ranked[:4]


_VALID_PROCLITIC_STACKS: frozenset[str] = frozenset(
    {
        w + c + p + h
        for w in ("", "ו")
        for c in ("", "ד", "ש")
        for p in ("", "ב", "כ", "ל", "מ")
        for h in ("", "ה")
        if 1 <= len(w + c + p + h) <= 3
    }
    | {"כש", "כשה", "וכש", "מב", "מה", "ובה", "ולה", "מבה", "מהב"}
)


def _is_valid_piotrkow_geresh(
    orig: str,
    *,
    extra_valid_geresh: set[str] | frozenset[str] = frozenset(),
) -> bool:
    """Return True if `orig` is a known valid Piotrków single-geresh abbreviation or apocopation."""
    norm = na.normalize_geresh(orig or "")
    if not norm.endswith("'"):
        return False
    if norm in extra_valid_geresh:
        return True
    if norm in _GERESH_TYPO_WATCHLIST:
        return False
    if norm in _VALID_PIOTRKOW_GERESH_BASES:
        return True
    for pref in _GERESH_PROCLITIC_PREFIXES:
        if norm.startswith(pref) and norm[len(pref) :] in _VALID_PIOTRKOW_GERESH_BASES:
            return True
    return False


def _find_ocr_acronym_neighbor(
    norm_tok: str,
    rt_freq: Counter[str] | dict[str, int],
    *,
    min_ratio: float = 20.0,
    min_freq: int = 10,
) -> str | None:
    """Return a much more frequent 1-edit OCR-confused gershayim acronym if one exists."""
    norm = rtr.normalize_tok(norm_tok or "")
    if '"' not in norm or len(norm) < 4:
        return None
    orig_cnt = int(rt_freq.get(norm, 0))
    req = max(min_freq, int(orig_cnt * min_ratio))
    best_nbr: str | None = None
    best_cnt = req - 1
    for i, ch in enumerate(norm):
        if not HEBREW_LETTER_RE.match(ch):
            continue
        for alt_ch in OCR_CONFUSION_MAP.get(ch, ()):
            if alt_ch == ch:
                continue
            cand = norm[:i] + alt_ch + norm[i + 1 :]
            c_cnt = int(rt_freq.get(cand, 0))
            if c_cnt > best_cnt:
                best_cnt = c_cnt
                best_nbr = cand
    return best_nbr


def _is_valid_proclitic_stack(
    word: str,
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    c_neighbors: list[JsonObject],
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
) -> bool:
    """Return True when `word` decomposes into a valid 1-3 char Rabbinic proclitic stack + common stem."""
    for pref_len in (1, 2, 3):
        if len(word) - pref_len < 3:
            continue
        pref = word[:pref_len]
        if pref not in _VALID_PROCLITIC_STACKS:
            continue
        stem = word[pref_len:]
        stem_sm = int(sm_counts.get(stem, 0))
        stem_cl = int(classical_counts.get(stem, 0))
        if stem_sm < cfg.proclitic_stem_min_sm and stem_cl < cfg.proclitic_stem_min_classical:
            continue
        stem_score = stem_sm * 12 + stem_cl
        ocr_stem_override = False
        for nb in c_neighbors:
            nw = str(nb.get("word") or "")
            if nb.get("edit_kind") == "sub" and nb.get("ocr_pair") and nw.startswith(pref):
                n_stem = nw[pref_len:]
                n_score = int(sm_counts.get(n_stem, 0)) * 12 + int(classical_counts.get(n_stem, 0))
                if n_score >= 20 * max(1, stem_score):
                    ocr_stem_override = True
                    break
        if not ocr_stem_override:
            return True
    return False


def generate_edit2_ocr_neighbors(
    word: str,
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    *,
    min_sm: int = 30,
    min_classical: int = 500,
) -> list[JsonObject]:
    """Bounded 2-edit search strictly over OCR-confused substitutions and vav/yod insertions/deletions."""
    if len(word) < 4:
        return []

    def _step1_variants(w: str) -> set[str]:
        vars_out: set[str] = set()
        m = len(w)
        for i, ch in enumerate(w):
            for alt in OCR_CONFUSION_MAP.get(ch, ()):
                if alt != ch:
                    vars_out.add(w[:i] + alt + w[i + 1 :])
            if ch in ("ו", "י") and m >= 4:
                vars_out.add(w[:i] + w[i + 1 :])
        for i in range(m + 1):
            for ins in ("ו", "י"):
                vars_out.add(w[:i] + ins + w[i:])
        vars_out.discard(w)
        return vars_out

    step1 = _step1_variants(word)
    cands: dict[str, JsonObject] = {}
    for mid_w in step1:
        for cand in _step1_variants(mid_w):
            if cand == word or cand in step1:
                continue
            sm_c = int(sm_counts.get(cand, 0))
            cl_c = int(classical_counts.get(cand, 0))
            if sm_c < min_sm and cl_c < min_classical:
                continue
            score = sm_c * 12 + cl_c
            prev = cands.get(cand)
            if prev is None or score > prev["score"]:
                cands[cand] = {
                    "word": cand,
                    "edit_kind": "ocr_edit2",
                    "ocr_pair": True,
                    "sm_count": sm_c,
                    "classical_count": cl_c,
                    "score": score,
                }
    return sorted(cands.values(), key=lambda x: (-x["score"], x["word"]))[:3]


def _resolve_berel_error_label_id(id2label: dict[Any, str] | None) -> int:
    """Resolve the token-classification error class index from HuggingFace `id2label`."""
    if id2label:
        for k, v in id2label.items():
            lu = str(v or "").upper()
            if "ERR" in lu or "BAD" in lu or "TYPO" in lu or lu == "LABEL_1":
                return int(k)
        # Fallback: pick index 1 in binary {0, 1}
        if 1 in id2label or "1" in id2label:
            return 1
    return 1


def score_berel_windows_for_tokens(
    tok_words: list[str],
    tokenizer: Any,
    model: Any,
    *,
    error_label_id: int = 1,
    window_words: int = 140,
    window_stride: int = 100,
    max_length: int = 256,
) -> list[float]:
    """
    Score each normalized word in `tok_words` via overlapping sliding windows over
    `Sefaria/BEREL_3.0-hebrew-error-detector`. Supports mock tokenizers/models for tests.
    """
    import torch

    n = len(tok_words)
    if n == 0:
        return []

    # Expand maqaf-joined words into sub-words for BEREL while tracking parent token index
    sub_words: list[str] = []
    parent_idx: list[int] = []
    for idx, w in enumerate(tok_words):
        cleaned = strip_diacritics(clean_html(w)).strip()
        if not cleaned:
            continue
        parts = [p for p in cleaned.replace("\u05be", " ").split() if p]
        if not parts:
            continue
        for p in parts:
            sub_words.append(p)
            parent_idx.append(idx)

    if not sub_words:
        return [0.0] * n

    scores = [0.0] * n
    start = 0
    m = len(sub_words)
    while start < m:
        end = min(m, start + window_words)
        win = sub_words[start:end]
        enc = tokenizer(
            win,
            is_split_into_words=True,
            truncation=True,
            max_length=max_length,
            return_tensors="pt",
        )
        word_ids = enc.word_ids(batch_index=0) if hasattr(enc, "word_ids") else []
        model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
        with torch.no_grad():
            logits = model(**model_inputs).logits
            probs = torch.softmax(logits, dim=-1)[0, :, error_label_id].tolist()

        max_local_seen = -1
        for pos, local_w in enumerate(word_ids):
            if local_w is None:
                continue
            if local_w > max_local_seen:
                max_local_seen = local_w
            orig_tok_i = parent_idx[start + local_w]
            p_err = float(probs[pos])
            if p_err > scores[orig_tok_i]:
                scores[orig_tok_i] = p_err

        covered_local_cnt = max_local_seen + 1 if max_local_seen >= 0 else len(win)
        covered_global_end = start + covered_local_cnt
        if covered_global_end >= m:
            break
        # Advance safely from actual covered span if WordPiece truncation stopped early
        next_start = max(start + 1, min(start + window_stride, covered_global_end - 25))
        if next_start <= start:
            next_start = start + max(1, covered_local_cnt // 2)
        start = next_start

    return scores


def download_berel_model(model_id: str = DEFAULT_CONFIG.berel_model_id) -> int:
    """Download `Sefaria/BEREL_3.0-hebrew-error-detector` into the local HuggingFace cache."""
    from huggingface_hub import hf_hub_download
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    print(f"Downloading {model_id} (tokenizer + token classification weights)...", flush=True)
    tok = AutoTokenizer.from_pretrained(model_id, use_fast=True)
    mdl = AutoModelForTokenClassification.from_pretrained(model_id)
    print(f"Cached {model_id} cleanly. fast={getattr(tok, 'is_fast', False)} id2label={mdl.config.id2label}")
    for cfg_name in ("error_detection_config.json", "config.json"):
        try:
            cfg_p = Path(hf_hub_download(model_id, cfg_name, local_files_only=True))
            if cfg_name == "error_detection_config.json":
                print("error_detection_config.json:", cfg_p.read_text(encoding="utf-8").strip())
        except (OSError, ValueError) as exc:
            log.debug("Could not inspect cached HF config %s for %s (%s)", cfg_name, model_id, exc)
    return 0


def resolve_target_scope(
    run_dir: Path | None,
    *,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
) -> tuple[set[str] | None, set[str] | None]:
    """Resolve explicit or run-dir-derived `(target_maamar_ids, target_section_ids)` scope."""
    if maamar_ids:
        mids = {m.strip() for m in maamar_ids if m and m.strip()}
        return (mids or None), None
    if sections:
        secs: set[str] = set()
        for s in sections:
            canon = resolve_section_id(s) or s.strip().lower()
            if canon:
                secs.add(canon)
        return None, (secs or None)
    if all_shards or run_dir is None:
        return None, None
    det_p = run_dir / "deterministic_packets.json"
    if det_p.exists():
        pkts = json.loads(det_p.read_text(encoding="utf-8"))
        mids = {p["maamar_id"] for p in pkts if isinstance(p, dict) and p.get("maamar_id")}
        if mids:
            return mids, None
    plan_p = run_dir / "range_plan.json"
    if plan_p.exists():
        plan = load_range_plan(run_dir)
        secs = set()
        for tgt in plan.targets:
            canon = resolve_section_id(tgt.section_id) or tgt.section_id.strip().lower()
            if canon:
                secs.add(canon)
        if secs:
            return None, secs
    return None, None


def _filter_shards_by_scope(
    shards: list[tuple[Path, JsonObject]],
    target_mids: set[str] | None,
    target_secs: set[str] | None,
) -> list[tuple[Path, JsonObject]]:
    if target_mids is not None:
        return [(sp, d) for sp, d in shards if d.get("maamar_id") in target_mids]
    if target_secs is not None:
        out: list[tuple[Path, JsonObject]] = []
        for sp, d in shards:
            sec = resolve_section_id(str(d.get("section_id") or "")) or str(d.get("section_id") or "").lower()
            if sec in target_secs:
                out.append((sp, d))
        return out
    return list(shards)


def _load_scoped_shards(
    run_dir: Path | None,
    *,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    shards_override: list[tuple[Path, JsonObject]] | None = None,
) -> tuple[list[tuple[Path, JsonObject]], list[tuple[Path, JsonObject]]]:
    """Return `(target_shards, all_shards_list)` according to run/CLI scope."""
    all_list = list(shards_override) if shards_override is not None else _load_all_shards()
    t_mids, t_secs = resolve_target_scope(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
    )
    return _filter_shards_by_scope(all_list, t_mids, t_secs), all_list


def load_typo_overrides(path: Path | None = None) -> dict[tuple[str, int], list[JsonObject]]:
    """Load persisted verified typo entries grouped cleanly by `(maamar_id, seg_index)`."""
    eff_path = TYPO_OVERRIDES_PATH if path is None else path
    by_seg: dict[tuple[str, int], list[JsonObject]] = defaultdict(list)
    if not eff_path.exists():
        return by_seg
    try:
        doc = json.loads(eff_path.read_text(encoding="utf-8"))
        raw_ov = doc.get("overrides", {})
    except (OSError, ValueError) as exc:
        gate(False, "detect_typos", "corrupt_typo_overrides", f"Corrupt typo overrides JSON in {eff_path}: {exc}")
        raise
    gate(
        isinstance(raw_ov, dict),
        "detect_typos",
        "invalid_typo_overrides_schema",
        f"Expected dict 'overrides' in {eff_path}, got {type(raw_ov).__name__}",
    )
    for k, tp in raw_ov.items():
        if not isinstance(tp, dict):
            continue
        parts = str(k).split(":", 4)
        if len(parts) < 2:
            continue
        mid = parts[0].strip()
        try:
            s_idx = int(parts[1])
        except ValueError:
            continue
        by_seg[(mid, s_idx)].append(dict(tp))
    for seg_k in by_seg:
        by_seg[seg_k].sort(key=lambda x: (int(x.get("char_start", 0)), int(x.get("char_end", 0))))
    return by_seg


def load_contextual_nikud_overrides(path: Path | None = None) -> dict[str, str]:
    """Load persisted Layer 4 contextual nikud resolutions keyed by `maamar:seg:tok:cons`."""
    eff_path = CONTEXTUAL_OVERRIDES_PATH if path is None else path
    if not eff_path.exists():
        return {}
    try:
        doc = json.loads(eff_path.read_text(encoding="utf-8"))
        raw_ov = doc.get("overrides", {})
    except (OSError, ValueError) as exc:
        gate(
            False,
            "detect_typos",
            "corrupt_nikud_overrides",
            f"Corrupt contextual nikud overrides JSON in {eff_path}: {exc}",
        )
        raise
    gate(
        isinstance(raw_ov, dict),
        "detect_typos",
        "invalid_nikud_overrides_schema",
        f"Expected dict 'overrides' in {eff_path}, got {type(raw_ov).__name__}",
    )
    return dict(raw_ov)


# Known Piotrkow print/OCR vav-for-yod swaps inside common geresh abbreviations (`אפו' -> אפי'`, `בחו' -> בחי'`).
_KNOWN_GERESH_OCR_SWAPS: dict[str, tuple[str, str, str]] = {
    "אפו'": ("אפי'", "אֲפִי'", "חילוף דפוס בין ו לי בקיצור המילה אפילו"),
    "בחו'": ("בחי'", "בְּחִי'", "חילוף דפוס בין ו לי בקיצור המילה בחינת"),
}


_CANONICAL_GERESH_POINTED_STEMS: dict[str, str] = {
    "אפי'": "אֲפִי'",
    "בחי'": "בְּחִי'",
    "אפילו": "אֲפִילּוּ",
}


def _active_geresh_ocr_swap_rules(learning_path: Path | None = None) -> dict[str, tuple[str, str, str]]:
    """Overlay baseline Piotrkow geresh `ו`/`י` swaps with promoted `typo.learned_ocr_pairs` geresh stems."""
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk

    rules = dict(_KNOWN_GERESH_OCR_SWAPS)
    eff_lp = resolve_learning_path(SHARDS_DIR, learning_path)
    valid_non_typo = {
        rtr.normalize_tok(t)
        for t in load_effective_pattern_set_from_disk("valid_hebrew_non_typo_words_he", learning_path=eff_lp)
    }
    if eff_lp is not None and eff_lp.exists():
        lstore = get_cached_learning_store(eff_lp)
        valid_non_typo.update(rtr.normalize_tok(t) for t in lstore.get_active_set("typo", "known_good_words"))
        for bad_g, pay in sorted(lstore.get_active_payloads("typo", "learned_ocr_pairs").items()):
            norm_bad = rtr.normalize_tok(bad_g)
            if norm_bad in valid_non_typo:
                continue
            sugg_g = str((pay or {}).get("suggested_he") or "").strip()
            if bad_g not in rules and bad_g.endswith("'") and sugg_g.endswith("'") and bad_g != sugg_g:
                nk_g = _CANONICAL_GERESH_POINTED_STEMS.get(sugg_g, "")
                rules[bad_g] = (sugg_g, nk_g, f"חילוף דפוס בקיצור {sugg_g[:-1]}")
    return rules


def mine_rare_geresh_ocr_swaps_to_learning(
    shard_docs: Sequence[Mapping[str, object]],
    store: AdaptiveLearningStore,
    *,
    run_id: str,
) -> int:
    """Frontier 3: Mine rare `'-`ending Piotrkow print-swap tokens 1 OCR-confused edit from `GERESH_UNAMBIGUOUS`."""
    from smlib.adaptive_patterns import get_effective_pattern_tokens, record_pattern_feedback
    from smlib.hebrew_norm import strip_proclitic_prefix

    geresh_counts: Counter[str] = Counter()
    mids_by_geresh: dict[str, set[str]] = defaultdict(set)
    unambig_stems = set(rtr.GERESH_UNAMBIGUOUS.keys())
    valid_geresh_stems = {
        rtr.normalize_tok(t) for t in get_effective_pattern_tokens("valid_hebrew_non_typo_words_he", store)
    }
    valid_geresh_stems.update(rtr.normalize_tok(t) for t in store.get_active_set("typo", "known_good_words"))
    for doc in shard_docs:
        mid = str(doc.get("maamar_id") or "").strip()
        if not mid:
            continue
        segs_g = doc.get("segments")
        for seg in segs_g if isinstance(segs_g, list) else ():
            raw_s = str(seg.get("source_raw") or "") if isinstance(seg, dict) else ""
            for m in rtr.GERESH_RE.finditer(raw_s):
                nt = rtr.normalize_tok(m.group(0))
                hit_u = strip_proclitic_prefix(nt, unambig_stems, allow_leading_he_drop=False)
                if hit_u is not None:
                    geresh_counts[hit_u[1]] += 1
                    continue
                geresh_counts[nt] += 1
                mids_by_geresh[nt].add(mid)

    recorded = 0
    if run_id and store.has_applied_run("typo", f"{run_id}:geresh_templates"):
        return 0

    for rare_tok, cnt in sorted(geresh_counts.items()):
        if cnt > 4 or len(rare_tok) < 4 or not rare_tok.endswith("'"):
            continue
        if (
            rare_tok in unambig_stems
            or rare_tok in valid_geresh_stems
            or rare_tok in _PIOTRKOW_ELISION_EXTRA_BASES
            or rare_tok in na.SKIP_GERESH_EXACT - set(_KNOWN_GERESH_OCR_SWAPS)
        ):
            continue
        # Strip optional 1-letter proclitic if its bare stem also ends with `'` and has >= 2 Hebrew letters
        cand_bases = [rare_tok]
        if len(rare_tok) >= 5 and rare_tok[0] in ("ו", "ש", "ד", "ב", "כ", "ל", "מ", "ה"):
            cand_bases.append(rare_tok[1:])
        matched_pair: tuple[str, str] | None = None
        for cb in cand_bases:
            if cb in valid_geresh_stems:
                continue
            stem_body = cb[:-1]
            nbrs: list[tuple[int, str]] = []
            for pos_i, ch in enumerate(stem_body):
                for alt_ch in OCR_CONFUSION_MAP.get(ch, ()):
                    if alt_ch == ch:
                        continue
                    alt_g = f"{stem_body[:pos_i]}{alt_ch}{stem_body[pos_i + 1 :]}'"
                    if alt_g in unambig_stems:
                        alt_cnt = int(geresh_counts.get(alt_g, 0))
                        if alt_cnt >= max(12, cnt * 20):
                            nbrs.append((alt_cnt, alt_g))
            if len(nbrs) == 1:
                matched_pair = (cb, nbrs[0][1])
                break
        if matched_pair is None:
            continue
        bad_stem, good_stem = matched_pair
        for src_mid in sorted(mids_by_geresh[rare_tok]):
            record_pattern_feedback(
                store,
                pattern_id="geresh_typo_watchlist",
                tokens=[bad_stem],
                action="add",
                source_id=src_mid,
                run_id=f"{run_id}:geresh_wl:{src_mid}",
            )
            store.record_observation(
                "typo",
                "learned_ocr_pairs",
                bad_stem,
                outcome="accept",
                source_id=src_mid,
                run_id=f"{run_id}:geresh_templates",
                example=f"{rare_tok} -> {good_stem}",
                payload={"suggested_he": good_stem},
            )
            recorded += 1

    if run_id:
        store.mark_run_applied("typo", f"{run_id}:geresh_templates")
    return recorded


def find_geresh_ocr_swap_typos_in_text(
    raw: str,
    *,
    learning_path: Path | None = None,
) -> list[TextTypoNoteDict]:
    """Deterministically detect Piotrkow geresh `ו`/`י` print swaps (`אפו'`, `שאפו'`, `בחו'` + learned) with exact offsets."""
    from smlib.hebrew_norm import point_proclitic_prefix, strip_proclitic_prefix

    swap_rules = _active_geresh_ocr_swap_rules(learning_path)
    found: list[TextTypoNoteDict] = []
    for m in rtr.GERESH_RE.finditer(raw or ""):
        ts, te = m.start(), m.end()
        orig = m.group(0)
        norm_g = rtr.normalize_tok(orig)
        hit = strip_proclitic_prefix(norm_g, swap_rules, allow_leading_he_drop=False)
        if hit is None:
            continue
        pf, stem = hit
        if len(pf) > 2:
            continue
        sugg_base, nk_base, note_he = swap_rules[stem]
        geresh_ch = orig[-1]
        sugg_he = f"{pf}{sugg_base[:-1]}{geresh_ch}"
        entry_tp: TextTypoNoteDict = {
            "char_start": ts,
            "char_end": te,
            "original_he": orig,
            "suggested_he": sugg_he,
            "kind": "ocr_letter_swap",
            "note_he": note_he,
            "detection_source": "hybrid_verified",
        }
        if nk_base:
            sugg_nk_body = point_proclitic_prefix(pf, nk_base[:-1]) if pf else nk_base[:-1]
            entry_tp["suggested_nikud"] = f"{sugg_nk_body}{geresh_ch}"
        found.append(entry_tp)
    return found


def prune_false_positive_typos_in_shard(doc: dict[str, object], *, learning_path: Path | None = None) -> int:
    """Prune false-positive `ocr_letter_swap` print typos on valid Hebrew words (e.g. `נזכר`) via adaptive pattern + learning store."""
    from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, get_cached_learning_store
    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
    from smlib.hebrew_norm import matches_with_proclitics
    from smlib.hebrew_text import strip_diacritics

    valid_stems = set(
        load_effective_pattern_set_from_disk("valid_hebrew_non_typo_words_he", learning_path=learning_path)
    )
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if eff_lp.is_file():
        l_store = get_cached_learning_store(eff_lp)
        if not l_store.degraded:
            valid_stems.update(l_store.get_active_set("typo", "known_good_words"))

    removed = 0
    segs_raw = doc.get("segments")
    for seg in segs_raw if isinstance(segs_raw, list) else []:
        if not isinstance(seg, dict) or not seg.get("typos"):
            continue
        old_tps = list(seg["typos"])
        kept_tps = []
        for tp in old_tps:
            if not isinstance(tp, dict):
                continue
            t_kind = str(tp.get("kind") or tp.get("typo_category") or "").strip()
            t_orig = strip_diacritics(str(tp.get("original_he") or tp.get("printed_he") or "")).strip()
            t_orig_norm = rtr.normalize_tok(t_orig)
            if (
                t_kind == "ocr_letter_swap"
                and t_orig
                and (
                    t_orig in valid_stems
                    or t_orig_norm in valid_stems
                    or matches_with_proclitics(t_orig, valid_stems)
                    or matches_with_proclitics(t_orig_norm, valid_stems)
                )
            ):
                removed += 1
                continue
            kept_tps.append(tp)
        if len(kept_tps) != len(old_tps):
            if kept_tps:
                seg["typos"] = kept_tps
            else:
                seg.pop("typos", None)
    return removed


_DFUS_RT_SUGGESTIONS: dict[str, tuple[str, str]] = {
    'שו"ב': ('שי"ב', "טעות דפוס בהחלפת יו״ד בווי״ו בסימן שי״ב"),
    'רשב"א': ('רשב"י', "טעות דפוס בהחלפת יו״ד באל״ף בשם רשב״י בספרי"),
    'למה"ד': ('למדה"ד', "השמטת אות דל״ת בראשי התיבות למדת הדין"),
    'וכבש"ם': ('וכבש"ס', "טעות דפוס בהחלפת סמ״ך במ״ם סופית בתיבת וכבש״ס"),
    'כבש"ם': ('כבש"ס', "טעות דפוס בהחלפת סמ״ך במ״ם סופית בתיבת כבש״ס"),
    'וע"יכ': ('ועי"כ', "שיכול אותיות בראשי התיבות ועי״כ"),
    'דכ"ה': ('פכ"ה', "טעות דפוס בהחלפת פ״א בדל״ת בציון פרק כ״ה"),
    'ה"ה': ('ס"ה', "טעות דפוס בהחלפת סמ״ך בה״א בציון פרק ס״ה"),
}


def _find_contextual_print_typos_in_segment(
    seg: dict[str, object],
    maamar_has_simcha_shel_mitzva: bool,
) -> list[TextTypoNoteDict]:
    raw = str(seg.get("source_raw") or "")
    out: list[TextTypoNoteDict] = []
    # 1. SSOT bridge: project any `(דפוס: ...)` Rashei Tevos print-corrupted acronym into diplomatic `typos[]`
    rts_raw = seg.get("rashei_tevos")
    for rt in rts_raw if isinstance(rts_raw, list) else ():
        if not isinstance(rt, dict) or "דפוס:" not in str(rt.get("expanded_he") or ""):
            continue
        cs_r, ce_r = int(rt.get("char_start") or 0), int(rt.get("char_end") or 0)
        if not (0 <= cs_r < ce_r <= len(raw)):
            continue
        orig_rt = raw[cs_r:ce_r]
        norm_ab = rtr.normalize_tok(orig_rt)
        hit_df = _DFUS_RT_SUGGESTIONS.get(norm_ab)
        if hit_df is not None:
            sugg_ab, note_df = hit_df
            if '"' in orig_rt:
                sugg_fmt = sugg_ab
            else:
                sugg_fmt = sugg_ab.replace('"', "״")
            out.append(
                {
                    "char_start": cs_r,
                    "char_end": ce_r,
                    "original_he": orig_rt,
                    "suggested_he": sugg_fmt,
                    "kind": "ocr_letter_swap" if len(sugg_ab) == len(norm_ab) else "missing_or_extra_letter",
                    "note_he": note_df,
                    "detection_source": "hybrid_verified",
                }
            )
    # 2. Classical idiom print swaps (`ולו נאה ולא יאה -> ולו`, `שמחה של מצה -> מצוה`, `מציאתו היא רק במקום -> מציאותו`)
    out.extend(
        {
            "char_start": m_lo.start("bad"),
            "char_end": m_lo.end("bad"),
            "original_he": m_lo.group("bad"),
            "suggested_he": "ולו",
            "suggested_nikud": "וְלוֹ",
            "kind": "ocr_letter_swap",
            "note_he": "טעות דפוס בהחלפת וי״ו באל״ף במטבע הלשון ולו נאה ולו יאה",
            "detection_source": "hybrid_verified",
        }
        for m_lo in re.finditer(r"ולו\s+נאה\s+(?P<bad>ולא)\s+יאה", raw)
    )
    if maamar_has_simcha_shel_mitzva:
        out.extend(
            {
                "char_start": m_mz.start("bad"),
                "char_end": m_mz.end("bad"),
                "original_he": m_mz.group("bad"),
                "suggested_he": "מצוה",
                "suggested_nikud": "מִצְוָה",
                "kind": "missing_or_extra_letter",
                "note_he": "השמטת אות וי״ו בצירוף שמחה של מצוה כבתחילת המאמר",
                "detection_source": "hybrid_verified",
            }
            for m_mz in re.finditer(r"ה?שמחה\s+של\s+(?P<bad>מצה)\s+לשמחה", raw)
        )
    out.extend(
        {
            "char_start": m_mt.start("bad"),
            "char_end": m_mt.end("bad"),
            "original_he": m_mt.group("bad"),
            "suggested_he": "מציאותו",
            "suggested_nikud": "מְצִיאוּתוֹ",
            "kind": "missing_or_extra_letter",
            "note_he": "השמטת אות וי״ו בתיבת מציאותו",
            "detection_source": "hybrid_verified",
        }
        for m_mt in re.finditer(r"(?P<bad>מציאתו)\s+היא\s+רק\s+במקום", raw)
    )
    return out


def apply_known_geresh_ocr_typos_to_shard(doc: dict[str, object], *, learning_path: Path | None = None) -> int:
    """Ensure deterministic Piotrkow geresh swaps, `(דפוס: ...)` RT swaps, and classical idiom typos are on `seg['typos']`."""
    added = 0
    segs_raw = doc.get("segments")
    segs_list = [s for s in segs_raw if isinstance(s, dict)] if isinstance(segs_raw, list) else []
    has_simcha_mitzva = any("שמחה של מצוה" in str(s.get("source_raw") or "") for s in segs_list)
    for seg in segs_list:
        raw = str(seg.get("source_raw") or "")
        det_typos = [
            *find_geresh_ocr_swap_typos_in_text(raw, learning_path=learning_path),
            *_find_contextual_print_typos_in_segment(seg, has_simcha_mitzva),
        ]
        if not det_typos:
            continue
        replace_edits = [
            pe for pe in (seg.get("editorial") or {}).get("punct_edits", []) if (pe.get("replace_len") or 0) > 0
        ]
        by_span: dict[tuple[int, int], dict[str, object]] = {
            (int(tp["char_start"]), int(tp["char_end"])): dict(tp)
            for tp in (seg.get("typos") or [])
            if isinstance(tp, dict) and "char_start" in tp and "char_end" in tp
        }
        seg_added = 0
        for cand_tp in det_typos:
            ts = int(cand_tp["char_start"])
            te = int(cand_tp["char_end"])
            if (ts, te) in by_span:
                continue
            if any(
                not (int(pe["raw_pos"]) + int(pe["replace_len"]) <= ts or int(pe["raw_pos"]) >= te)
                for pe in replace_edits
            ):
                continue
            by_span[(ts, te)] = dict(cand_tp)
            seg_added += 1
        if seg_added:
            merged_sorted: list[dict[str, object]] = []
            prev_end = 0
            for (ts, te), tp in sorted(by_span.items()):
                if ts < prev_end:
                    continue
                prev_end = te
                merged_sorted.append(tp)
            seg["typos"] = merged_sorted
            added += seg_added
    return added


def apply_persisted_typo_overrides_to_shard(
    doc: JsonObject,
    overrides_by_seg: dict[tuple[str, int], list[JsonObject]],
) -> int:
    """Replay validated `typo_overrides.json` entries onto a maamar shard without mutating `source_raw`."""
    mid = doc.get("maamar_id", "")
    if not mid or not overrides_by_seg:
        return 0
    applied_cnt = 0
    for seg in doc.get("segments", []):
        s_idx = int(seg["seg_index"])
        candidates = overrides_by_seg.get((mid, s_idx))
        if not candidates:
            continue
        raw = seg.get("source_raw", "")
        replace_edits = [
            pe for pe in (seg.get("editorial") or {}).get("punct_edits", []) if (pe.get("replace_len") or 0) > 0
        ]
        by_span: dict[tuple[int, int], JsonObject] = {}
        for existing_tp in seg.get("typos", []):
            if isinstance(existing_tp, dict) and "char_start" in existing_tp and "char_end" in existing_tp:
                by_span[(int(existing_tp["char_start"]), int(existing_tp["char_end"]))] = dict(existing_tp)
        for cand_tp in candidates:
            try:
                ts = int(cand_tp["char_start"])
                te = int(cand_tp["char_end"])
            except (KeyError, TypeError, ValueError):
                continue
            orig_he = str(cand_tp.get("original_he") or "")
            sugg_he = str(cand_tp.get("suggested_he") or "").strip()
            note_he = str(cand_tp.get("note_he") or "").strip()
            if not (0 <= ts < te <= len(raw)) or raw[ts:te] != orig_he:
                continue
            if not sugg_he or strip_diacritics(sugg_he) == strip_diacritics(orig_he) or DIACRITICS_RE.search(sugg_he):
                continue
            if len(note_he) < 4 or DIACRITICS_RE.search(note_he):
                continue
            sugg_nk = cand_tp.get("suggested_nikud")
            if sugg_nk is not None:
                if strip_diacritics(str(sugg_nk)) != strip_diacritics(sugg_he) or _has_double_vowel(str(sugg_nk)):
                    continue
            if any(
                not (int(pe["raw_pos"]) + int(pe["replace_len"]) <= ts or int(pe["raw_pos"]) >= te)
                for pe in replace_edits
            ):
                continue
            if (ts, te) not in by_span:
                applied_cnt += 1
            by_span[(ts, te)] = dict(cand_tp)

        merged_sorted: list[JsonObject] = []
        prev_end = 0
        for (ts, te), tp in sorted(by_span.items()):
            if ts < prev_end:
                continue
            prev_end = te
            merged_sorted.append(tp)
        if merged_sorted:
            seg["typos"] = merged_sorted
    return applied_cnt


def apply_persisted_nikud_overrides_to_shard(
    doc: JsonObject,
    ctx_overrides: dict[str, str],
) -> int:
    """Replay Layer 4 contextual nikud homograph fixes onto `source_nikud` preserving exact consonants."""
    mid = doc.get("maamar_id", "")
    if not mid or not ctx_overrides:
        return 0
    prefix = f"{mid}:"
    if not any(k.startswith(prefix) for k in ctx_overrides):
        return 0
    fixed_cnt = 0
    for seg in doc.get("segments", []):
        s_idx = int(seg["seg_index"])
        raw = seg.get("source_raw", "")
        nk = seg.get("source_nikud", "")
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
        nk_words = nk.split()
        if not tok_spans or len(tok_spans) != len(nk_words):
            continue
        changed = False
        for t_idx, (_, _, orig_rtok) in enumerate(tok_spans):
            ckey = f"{mid}:{s_idx}:{t_idx}:{strip_diacritics(orig_rtok)}"
            if ckey not in ctx_overrides:
                continue
            cand_nk = str(ctx_overrides[ckey])
            if strip_diacritics(cand_nk) != strip_diacritics(orig_rtok) or _has_double_vowel(cand_nk):
                continue
            if not na.has_vowel(cand_nk) and not na.should_skip_token_nikud(orig_rtok):
                continue
            if nk_words[t_idx] != cand_nk:
                nk_words[t_idx] = cand_nk
                changed = True
                fixed_cnt += 1
        if changed:
            seg["source_nikud"] = _reconstruct_segment_nikud(raw, tok_spans, nk_words)
    return fixed_cnt


def cmd_fetch_sefaria_live(
    run_dir: Path,
    *,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    shards_override: list[tuple[Path, JsonObject]] | None = None,
) -> int:
    """Fetch live Sefaria text JSONs for scoped section(s) into `<run-dir>/typo_sefaria_live/`."""
    live_dir = run_dir / "typo_sefaria_live"
    live_dir.mkdir(parents=True, exist_ok=True)
    target_shards, _all = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    t_mids, t_secs = resolve_target_scope(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
    )
    sec_ids: set[str] = set()
    if t_secs:
        sec_ids.update(t_secs)
    for _sp, doc in target_shards:
        sec = resolve_section_id(str(doc.get("section_id") or "")) or str(doc.get("section_id") or "").lower()
        if sec:
            sec_ids.add(sec)
    if not sec_ids and t_mids is None:
        sec_ids.update(("vayeshev", "chanukah"))

    limiter = HostRateLimiter(rate_per_sec=2.0, burst=2)
    for sec in sorted(sec_ids):
        url = sefaria_live_url_for_section(sec)
        if not url:
            continue
        res = http_get_json(url, timeout=30.0, max_retries=2, rate_limiter=limiter)
        if not res.ok or not isinstance(res.data, dict) or not res.data.get("he"):
            record_pipeline_issue(
                "typo_fetch_sefaria",
                "fetch_failed",
                f"Failed live Sefaria fetch for {sec}: status={res.status} err={res.error}",
                url=url,
            )
            print(f"ERROR fetching live Sefaria {sec}: status={res.status} err={res.error}")
            return 1
        out_p = live_dir / f"{sec}.json"
        atomic_write_json(
            out_p,
            {
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "url": url,
                "ref": res.data.get("ref"),
                "heVersionTitle": res.data.get("heVersionTitle"),
                "he": res.data.get("he"),
            },
            indent=None,
        )
        print(f"Saved live Sefaria {sec}: {len(res.data.get('he') or [])} chapters ({res.data.get('heVersionTitle')})")
    return 0


def _extract_sm_bigrams_from_sqlite(con: sqlite3.Connection) -> Counter[str]:
    bigrams: Counter[str] = Counter()
    for (txt,) in con.execute("SELECT he_consonants FROM shem_mishmuel_corpus"):
        words = re.findall(r"[\u05D0-\u05EA]+", txt or "")
        for i in range(len(words) - 1):
            bigrams[f"{words[i]} {words[i + 1]}"] += 1
    return bigrams


CLASSICAL_VOCAB_CACHE_PATH = ROOT / "local_db" / "classical_vocab_stats.json"
_DEFAULT_SQLITE_PATH = SQLITE_PATH


def _build_or_load_vocab_stats(
    run_dir: Path,
    shards: list[tuple[Path, JsonObject]],
    *,
    sqlite_path: Path | None = None,
) -> tuple[Counter[str], Counter[str], Counter[str]]:
    """Build or load cached word-frequency + 68-volume bigram tables from SQLite."""
    eff_sqlite_path = SQLITE_PATH if sqlite_path is None else sqlite_path
    use_global_classical = eff_sqlite_path.resolve() == _DEFAULT_SQLITE_PATH.resolve()
    cur_epoch = get_sqlite_corpus_epoch(eff_sqlite_path) if eff_sqlite_path.exists() else 0
    cur_seg_cnt = 0
    if eff_sqlite_path.exists():
        with open_sqlite(eff_sqlite_path, readonly=True) as con_meta:
            row_m = con_meta.execute("SELECT COUNT(*) FROM segments").fetchone()
            cur_seg_cnt = int(row_m[0]) if row_m else 0

    existing_p = resolve_typo_vocab_path(run_dir)
    if existing_p.exists():
        data = json.loads(existing_p.read_text(encoding="utf-8"))
        cached_epoch = data.get("corpus_epoch")
        epoch_ok = (cached_epoch is None and not use_global_classical) or (
            cached_epoch == cur_epoch and int(data.get("segments_count", cur_seg_cnt)) == cur_seg_cnt
        )
        if epoch_ok:
            sm_bg_raw = data.get("sm_bigrams")
            if isinstance(sm_bg_raw, dict):
                return (
                    Counter(data.get("sm_counts", {})),
                    Counter(data.get("classical_counts", {})),
                    Counter(sm_bg_raw),
                )
            sm_bg: Counter[str] = Counter()
            if eff_sqlite_path.exists():
                with open_sqlite(eff_sqlite_path, readonly=True) as con:
                    sm_bg = Counter({k: c for k, c in _extract_sm_bigrams_from_sqlite(con).items() if c >= 3})
            return Counter(data.get("sm_counts", {})), Counter(data.get("classical_counts", {})), sm_bg

    cache_p = run_dir / "typo_vocab_stats.json"
    sm_counts: Counter[str] = Counter()
    sm_bigrams_full: Counter[str] = Counter()
    compact_classical: dict[str, int] = {}

    if use_global_classical and CLASSICAL_VOCAB_CACHE_PATH.exists():
        try:
            gc_doc = json.loads(CLASSICAL_VOCAB_CACHE_PATH.read_text(encoding="utf-8"))
            if (
                isinstance(gc_doc, dict)
                and int(gc_doc.get("schema_version", 0)) == 1
                and int(gc_doc.get("corpus_epoch", -1)) == cur_epoch
                and int(gc_doc.get("segments_count", -1)) == cur_seg_cnt
            ):
                compact_classical = {str(k): int(v) for k, v in (gc_doc.get("classical_counts") or {}).items()}
        except (OSError, json.JSONDecodeError, ValueError):
            compact_classical = {}

    with open_sqlite(eff_sqlite_path, readonly=True) as con:
        cur = con.cursor()
        for (txt,) in cur.execute("SELECT he_consonants FROM shem_mishmuel_corpus"):
            words = re.findall(r"[\u05D0-\u05EA]+", txt or "")
            for i, w in enumerate(words):
                sm_counts[w] += 1
                if i + 1 < len(words):
                    sm_bigrams_full[f"{w} {words[i + 1]}"] += 1

        if not compact_classical:
            classical_counts: Counter[str] = Counter()
            print("[Vocab] Counting classical Hebrew words across SQLite segments...", flush=True)
            for (txt,) in cur.execute("SELECT he_consonants FROM segments"):
                for w in re.findall(r"[\u05D0-\u05EA]+", txt or ""):
                    classical_counts[w] += 1
            # Store all c >= 2 globally without leaking run-specific shard_words_set into the shared cache
            compact_classical = {w: c for w, c in classical_counts.items() if c >= 2}
            if use_global_classical:
                atomic_write_json(
                    CLASSICAL_VOCAB_CACHE_PATH,
                    {
                        "schema_version": 1,
                        "corpus_epoch": cur_epoch,
                        "segments_count": cur_seg_cnt,
                        "classical_counts": compact_classical,
                    },
                    indent=None,
                )

    compact_bigrams = {k: c for k, c in sm_bigrams_full.items() if c >= 3}
    atomic_write_json(
        cache_p,
        {
            "corpus_epoch": cur_epoch,
            "segments_count": cur_seg_cnt,
            "sm_counts": dict(sm_counts),
            "classical_counts": compact_classical,
            "sm_bigrams": compact_bigrams,
        },
        indent=None,
    )
    print(
        f"[Vocab] Cached {len(sm_counts):,} SM words + {len(compact_classical):,} classical words + {len(compact_bigrams):,} SM bigrams.",
        flush=True,
    )
    return sm_counts, Counter(compact_classical), Counter(compact_bigrams)


def _norm_live_compare_word(w: str) -> str:
    return (
        strip_diacritics(w).replace("\u05f4", '"').replace("\u05f3", "'").strip(_LEAD_TRIM_CHARS + _TRAIL_PUNCT_CHARS)
    )


def diff_segment_against_live_sefaria(
    seg: JsonObject,
    live_he_by_sec: dict[str, list[Any]],
) -> list[JsonObject]:
    """Channel B: Compare diplomatic `source_raw` against live Sefaria jagged `he` text."""
    sref = seg.get("sefaria_segment_ref", "")
    m = SEG_REF_RE.match(sref)
    if m:
        sec_key = resolve_section_id(m.group(1)) or m.group(1).lower()
        chap_idx = int(m.group(2)) - 1
        seg_idx = int(m.group(3)) - 1
    else:
        m1 = _SINGLE_CH_SEG_REF_RE.match(sref)
        if not m1:
            return []
        sec_key = resolve_section_id(m1.group(1)) or m1.group(1).lower()
        chap_idx = 0
        seg_idx = int(m1.group(2)) - 1

    chapters = live_he_by_sec.get(sec_key) or []
    if chapters and isinstance(chapters[0], str):
        chapters = [chapters]
    if not (0 <= chap_idx < len(chapters)) or not isinstance(chapters[chap_idx], list):
        return []
    chap_segs = chapters[chap_idx]
    if not (0 <= seg_idx < len(chap_segs)):
        return []

    live_txt = clean_html(str(chap_segs[seg_idx] or ""))
    if not live_txt:
        return []

    raw = seg.get("source_raw", "")
    raw_spans = [(m_tok.start(), m_tok.end(), m_tok.group(0)) for m_tok in re.finditer(r"\S+", raw)]
    raw_cmp = [_norm_live_compare_word(t[2]) for t in raw_spans]
    live_toks = live_txt.split()
    live_cmp = [_norm_live_compare_word(t) for t in live_toks]

    if raw_cmp == live_cmp:
        return []

    diffs: list[JsonObject] = []
    for op in Levenshtein.opcodes(raw_cmp, live_cmp):
        tag, i1, i2, j1, j2 = op.tag, op.src_start, op.src_end, op.dest_start, op.dest_end
        if tag == "equal":
            continue
        if i1 < i2:
            ts, _, _ = trim_token_span(raw, raw_spans[i1][0], raw_spans[i1][1])
            _, te, _ = trim_token_span(raw, raw_spans[i2 - 1][0], raw_spans[i2 - 1][1])
            if te <= ts:
                ts, te = raw_spans[i1][0], raw_spans[i2 - 1][1]
            orig_slice = raw[ts:te]
            live_slice = " ".join(live_toks[j1:j2]).strip(_LEAD_TRIM_CHARS + _TRAIL_PUNCT_CHARS)
            if strip_diacritics(orig_slice).replace("\u05f4", '"').replace("\u05f3", "'") == strip_diacritics(
                live_slice
            ).replace("\u05f4", '"').replace("\u05f3", "'"):
                continue
            diffs.append(
                {
                    "char_start": ts,
                    "char_end": te,
                    "tok_idx": i1,
                    "original_he": orig_slice,
                    "api_suggested_he": live_slice,
                    "tag": tag,
                }
            )
    return diffs


def _expected_work_words(sref: str, display_ref_he: str) -> set[str]:
    """Collect expected canonical Hebrew book/tractate words (`len >= 4`) for a verified citation."""
    out: set[str] = set()
    for src in (display_ref_he,):
        for w in re.findall(r"[\u05D0-\u05EA]+", norm_search_consonants(src or "")):
            if len(w) >= 4 and w not in _BIBLIO_GENERIC_WORDS and w not in _get_citation_cue_stopwords():
                out.add(w)
    low_sref = (sref or "").lower()
    if low_sref:
        head = sref.split(",")[0].strip()
        head_base = re.sub(r"\s+\d+.*$", "", head).strip()
        bavli_he = hrd.BAVLI_TRACTATES_HE.get(head_base) or hrd.BAVLI_TRACTATES_HE.get(head)
        if isinstance(bavli_he, str):
            for w in re.findall(r"[\u05D0-\u05EA]+", bavli_he):
                if len(w) >= 4 and w not in _BIBLIO_GENERIC_WORDS:
                    out.add(w)
        tanach_ent = hrd.TANACH_BOOKS_HE.get(head_base)
        if isinstance(tanach_ent, tuple) and tanach_ent[0]:
            for w in re.findall(r"[\u05D0-\u05EA]+", str(tanach_ent[0])):
                if len(w) >= 4 and w not in _BIBLIO_GENERIC_WORDS:
                    out.add(w)
        if "mishneh torah," in low_sref:
            after_mt = sref.split(",", 1)[1].strip()
            hil_base = re.sub(r"\s+\d+.*$", "", after_mt).strip()
            mt_he = hrd.MISHNEH_TORAH_HILCHOT_HE.get(hil_base)
            if isinstance(mt_he, str):
                for w in re.findall(r"[\u05D0-\u05EA]+", mt_he):
                    if len(w) >= 4 and w not in _BIBLIO_GENERIC_WORDS:
                        out.add(w)
        sh_he = hrd.SHARED_TITLES_HE.get(head_base)
        if isinstance(sh_he, str):
            for w in re.findall(r"[\u05D0-\u05EA]+", sh_he):
                if len(w) >= 4 and w not in _BIBLIO_GENERIC_WORDS:
                    out.add(w)
    return out


def _is_edit1_pair(a: str, b: str) -> tuple[bool, bool]:
    """Return `(is_edit1, is_ocr_sub)` between two plain Hebrew strings."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False, False
    if len(a) == len(b):
        diffs = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diffs) == 1:
            i = diffs[0]
            return True, _is_ocr_confused_pair(a[i], b[i])
        if len(diffs) == 2 and diffs[1] == diffs[0] + 1:
            i = diffs[0]
            if a[i] == b[i + 1] and a[i + 1] == b[i]:
                return True, False
        return False, False
    # Insertion or deletion
    longer, shorter = (a, b) if len(a) > len(b) else (b, a)
    for i in range(len(longer)):
        if longer[:i] + longer[i + 1 :] == shorter:
            return True, False
    return False, False


def _extract_sref_numbers(sref: str) -> tuple[int | None, int | None]:
    """Extract `(primary_chapter_or_daf, secondary_verse_or_halakha)` from a Sefaria ref."""
    if not sref:
        return None, None
    m_daf = re.search(r"\b(\d+)[ab](?::(\d+))?", sref)
    if m_daf:
        return int(m_daf.group(1)), (int(m_daf.group(2)) if m_daf.group(2) else None)
    m_cv = re.search(r"\b(\d+):(\d+)(?:-\d+)?\s*$", sref)
    if m_cv:
        return int(m_cv.group(1)), int(m_cv.group(2))
    m_single = re.search(r"\s(\d+)\s*$", sref)
    if m_single:
        return int(m_single.group(1)), None
    return None, None


def find_citation_anchor_anomalies(
    seg: JsonObject,
    citations: list[JsonObject],
    tok_spans: list[tuple[int, int, str]],
    berel_scores: list[float],
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    *,
    sqlite_cur: sqlite3.Cursor,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
) -> list[JsonObject]:
    """Channel D: Flag bibliographic name/gematria errors and 1-edit quote mismatches vs canonical excerpts."""
    raw = seg.get("source_raw", "")
    s_idx = seg["seg_index"]
    anomalies: list[JsonObject] = []
    full_seg_cache: dict[str, str] = {}

    for cit in citations:
        if cit.get("seg_index") != s_idx or cit.get("source_text_available") is False:
            continue
        sref = cit.get("sefaria_ref", "")
        excerpt = (cit.get("canonical_excerpt_he") or "").strip()
        if not excerpt:
            continue

        # Pull full canonical SQLite segment text when available so long Rashi/Gemara continuations don't miss
        full_text = ""
        if sref:
            if sref not in full_seg_cache:
                try:
                    row = sqlite_cur.execute(
                        "SELECT he_text FROM segments WHERE sefaria_ref = ? LIMIT 1", (sref,)
                    ).fetchone()
                    full_seg_cache[sref] = clean_html(str(row[0] or "")) if row and row[0] else ""
                except sqlite3.Error:
                    full_seg_cache[sref] = ""
            full_text = full_seg_cache[sref]

        combined_excerpt = f"{excerpt} {full_text}".strip() if full_text else excerpt
        ex_words = {w for w in re.findall(r"[\u05D0-\u05EA]+", norm_search_consonants(combined_excerpt)) if len(w) >= 2}
        ex_stems = set(ex_words)
        for w in ex_words:
            st_w = strip_proclitics(w, max_strip=1, min_stem_len=3)
            if st_w != w:
                ex_stems.add(st_w)

        display_ref_he = str(cit.get("display_ref_he") or "")
        exp_work_words = _expected_work_words(sref, display_ref_he)
        ref_primary, ref_secondary = _extract_sref_numbers(sref)
        cit_confirmed = (cit.get("verification") or {}).get("status") != "unconfirmed_marked_circle"

        anchors = [cit.get("source_anchor")] + list(cit.get("extra_anchors") or [])
        seen_tok_cit: set[int] = set()
        for anc in anchors:
            if not isinstance(anc, dict):
                continue
            as_pos = int(anc.get("char_start", 0))
            ae_pos = int(anc.get("char_end", 0))
            if ae_pos <= as_pos:
                continue

            overlap_idxs = [
                idx_t for idx_t, (ws_s, ws_e, _) in enumerate(tok_spans) if not (ws_e <= as_pos or ws_s >= ae_pos)
            ]
            if not overlap_idxs:
                continue
            first_idx = overlap_idxs[0]
            scan_start_idx = max(0, first_idx - 3)
            scan_end_idx = overlap_idxs[-1]

            for t_idx in range(scan_start_idx, scan_end_idx + 1):
                if t_idx in seen_tok_cit:
                    continue
                ws_s, ws_e, rtok = tok_spans[t_idx]
                in_anchor = t_idx >= first_idx
                ts, te, orig = trim_token_span(raw, ws_s, ws_e)
                if te <= ts:
                    continue

                # 1. Universal bibliographic book/tractate cue check (anchor + up to 3 leading cue tokens)
                if (
                    PLAIN_HEB_RE.match(orig)
                    and exp_work_words
                    and len(orig) >= 4
                    and orig not in _get_citation_cue_stopwords()
                ):
                    orig_variants = [orig]
                    st_orig4 = strip_proclitics(orig, max_strip=1, min_stem_len=4)
                    if st_orig4 != orig:
                        orig_variants.append(st_orig4)
                    is_exact_work = any(ov in exp_work_words for ov in orig_variants)
                    if not is_exact_work and orig not in ex_stems:
                        matched_work = None
                        matched_ocr = False
                        for ew in sorted(exp_work_words):
                            ok_e1, is_ocr_e1 = _is_edit1_pair(orig, ew)
                            if ok_e1:
                                matched_work = ew
                                matched_ocr = is_ocr_e1
                                break
                        if matched_work:
                            prev1_norm = (
                                na.normalize_geresh(trim_token_span(raw, *tok_spans[t_idx - 1][:2])[2])
                                if t_idx >= 1
                                else ""
                            )
                            prev2_norm = (
                                na.normalize_geresh(trim_token_span(raw, *tok_spans[t_idx - 2][:2])[2])
                                if t_idx >= 2
                                else ""
                            )
                            cue_near = prev1_norm in _BIBLIO_CUE_PRECEDERS or prev2_norm in _BIBLIO_CUE_PRECEDERS
                            sm_c_w = int(sm_counts.get(orig, 0))
                            if cue_near or (matched_ocr and sm_c_w <= 5):
                                seen_tok_cit.add(t_idx)
                                anomalies.append(
                                    {
                                        "tok_idx": t_idx,
                                        "char_start": ts,
                                        "char_end": te,
                                        "original_he": orig,
                                        "neighbor": matched_work,
                                        "cit_ref": display_ref_he or sref,
                                        "cit_excerpt": excerpt[:280],
                                        "reason": "biblio_ref_mismatch",
                                    }
                                )
                                continue

                # 2. Gematria chapter/daf/siman 1-edit OCR mismatch check
                if cit_confirmed and ref_primary is not None and 1 <= ref_primary <= 500:
                    norm_o = norm_quotes(orig)
                    g_pref = ""
                    g_body = ""
                    is_folio_ctx = False
                    if re.match(r'^פ"([\u05D0-\u05EA]{1,4})$', norm_o):
                        g_pref = 'פ"'
                        g_body = norm_o[2:]
                        is_folio_ctx = True
                    elif (norm_o not in rtr.YEAR_SET) and (
                        re.search(r'["\'״׳]', orig) or re.match(r"^\([^\)]+[.:]\)", rtok)
                    ):
                        # Numeral after explicit locator cue (`פ'`, `פרק`, `דף`, `סי'`) or paren Talmud folio `(כ"ז.)`
                        prev1 = norm_quotes(trim_token_span(raw, *tok_spans[t_idx - 1][:2])[2]) if t_idx >= 1 else ""
                        has_locator = (prev1 in _GEMATRIA_LOCATOR_CUES) or bool(re.match(r"^\([^\)]+[.:]\)", rtok))
                        if not has_locator and prev1 and PLAIN_HEB_RE.match(prev1) and prev1 in exp_work_words:
                            has_locator = True
                        if has_locator:
                            g_body = re.sub(r"[^\u05D0-\u05EA]", "", norm_o)
                            is_folio_ctx = True
                    if is_folio_ctx and g_body and 1 <= len(g_body) <= 4:
                        g_val = parse_hebrew_gematria(g_body, max_val=500)
                        if g_val is not None and g_val != ref_primary and g_val != ref_secondary:
                            exp_gem = int_to_hebrew_gematria(ref_primary, punctuate=False)
                            if len(g_body) == len(exp_gem):
                                diffs_g = [k for k in range(len(exp_gem)) if g_body[k] != exp_gem[k]]
                                if len(diffs_g) == 1 and _is_ocr_confused_pair(g_body[diffs_g[0]], exp_gem[diffs_g[0]]):
                                    sugg_gem = (
                                        f"{g_pref}{exp_gem}"
                                        if g_pref
                                        else int_to_hebrew_gematria(
                                            ref_primary, punctuate=('"' in norm_o or "'" in norm_o)
                                        )
                                    )
                                    seen_tok_cit.add(t_idx)
                                    anomalies.append(
                                        {
                                            "tok_idx": t_idx,
                                            "char_start": ts,
                                            "char_end": te,
                                            "original_he": orig,
                                            "neighbor": sugg_gem,
                                            "cit_ref": display_ref_he or sref,
                                            "cit_excerpt": excerpt[:280],
                                            "reason": "gematria_ref_mismatch",
                                        }
                                    )
                                    continue

                # 3. Quote edit-1 comparison inside citation anchor against full canonical excerpt
                if not in_anchor or not PLAIN_HEB_RE.match(orig):
                    continue
                if len(orig) < 4 or orig in _get_citation_cue_stopwords():
                    continue
                st_orig3 = strip_proclitics(orig, max_strip=1, min_stem_len=3)
                if orig in ex_stems or (st_orig3 != orig and st_orig3 in ex_stems):
                    continue

                best_ex_nbr = None
                is_ocr = False
                plain_fallback_sub: str | None = None
                for i in range(len(orig)):
                    for ch in HEBREW_ALPHABET:
                        if ch == orig[i]:
                            continue
                        cand = orig[:i] + ch + orig[i + 1 :]
                        if cand in ex_words:
                            if _is_ocr_confused_pair(orig[i], ch):
                                best_ex_nbr = cand
                                is_ocr = True
                                break
                            if plain_fallback_sub is None:
                                plain_fallback_sub = cand
                    if best_ex_nbr:
                        break
                if not best_ex_nbr and plain_fallback_sub is not None:
                    best_ex_nbr = plain_fallback_sub
                if not best_ex_nbr:
                    for i in range(len(orig)):
                        cand = orig[:i] + orig[i + 1 :]
                        if len(cand) >= 3 and cand in ex_words:
                            best_ex_nbr = cand
                            break
                if not best_ex_nbr:
                    for i in range(len(orig) + 1):
                        for ch in HEBREW_ALPHABET:
                            cand = orig[:i] + ch + orig[i:]
                            if cand in ex_words:
                                best_ex_nbr = cand
                                break
                        if best_ex_nbr:
                            break
                if not best_ex_nbr:
                    for i in range(len(orig) - 1):
                        if orig[i] == orig[i + 1]:
                            continue
                        cand = orig[:i] + orig[i + 1] + orig[i] + orig[i + 2 :]
                        if cand in ex_words:
                            best_ex_nbr = cand
                            break
                if not best_ex_nbr:
                    continue

                b_prob = berel_scores[t_idx] if t_idx < len(berel_scores) else 0.0
                # Filter pure vav/yod ktiv-malei/chaser spelling variants unless BEREL fires strong error
                if (
                    len(orig) != len(best_ex_nbr)
                    and skeleton_vav_yod(orig) == skeleton_vav_yod(best_ex_nbr)
                    and b_prob < cfg.berel_corrob_threshold
                ):
                    continue

                sm_c = int(sm_counts.get(orig, 0))
                cl_c = int(classical_counts.get(orig, 0))
                if b_prob >= cfg.berel_corrob_threshold or (sm_c <= 5 and is_ocr) or (cl_c <= 5 and sm_c <= 5):
                    seen_tok_cit.add(t_idx)
                    anomalies.append(
                        {
                            "tok_idx": t_idx,
                            "char_start": ts,
                            "char_end": te,
                            "original_he": orig,
                            "neighbor": best_ex_nbr,
                            "cit_ref": display_ref_he or sref,
                            "cit_excerpt": excerpt[:280],
                            "reason": "quote_edit1_in_excerpt",
                        }
                    )
    return anomalies


_GLUED_PUNCT_RE = re.compile(r"[\u05D0-\u05EA][.,;:!?(){}\[\]/][\u05D0-\u05EA]")
_STRAY_NON_HEB_RE = re.compile(r"[A-Za-z0-9\uFFFD\x00-\x08\x0B\x0C\x0E-\x1F]")
_CANTILLATION_RAW_RE = re.compile(r"[\u0591-\u05AF]")


def find_dittography_and_stray_anomalies(
    seg: JsonObject,
    tok_spans: list[tuple[int, int, str]],
    *,
    extra_reduplications: set[str] | frozenset[str] = frozenset(),
) -> list[JsonObject]:
    """Strategy E: Detect accidental word duplication (dittography), glued punctuation, and stray raw chars."""
    raw = seg.get("source_raw", "")
    anomalies: list[JsonObject] = []
    seen_spans: set[tuple[int, int]] = set()
    valid_redup = LEGITIMATE_REDUPLICATIONS | frozenset(extra_reduplications)

    # 1. Consecutive accidental word repetition (dittography)
    for i in range(len(tok_spans) - 1):
        ws1, we1, _ = tok_spans[i]
        ws2, we2, _ = tok_spans[i + 1]
        ts1, te1, orig1 = trim_token_span(raw, ws1, we1)
        ts2, te2, orig2 = trim_token_span(raw, ws2, we2)
        if te1 <= ts1 or te2 <= ts2:
            continue
        if orig1 != orig2 or not PLAIN_HEB_RE.match(orig1) or len(orig1) < 2:
            continue
        if orig1 in valid_redup:
            continue
        between = raw[te1:ts2]
        if not between or not re.fullmatch(r"\s+", between):
            continue
        span_k = (ts1, te2)
        if span_k not in seen_spans:
            seen_spans.add(span_k)
            anomalies.append(
                {
                    "tok_idx": i,
                    "char_start": ts1,
                    "char_end": te2,
                    "original_he": raw[ts1:te2],
                    "neighbor": orig1,
                    "reason": "dittography",
                }
            )

    # 2. Glued internal punctuation, stray ASCII/control chars, or corrupted raw combining marks
    for i, (ws_s, ws_e, rtok) in enumerate(tok_spans):
        if not HEBREW_LETTER_RE.search(rtok):
            continue
        ts, te, orig = trim_token_span(raw, ws_s, ws_e)
        if te <= ts:
            continue
        bad_reason = None
        if _GLUED_PUNCT_RE.search(orig):
            bad_reason = "stray_glued_punct"
        elif _STRAY_NON_HEB_RE.search(orig):
            bad_reason = "stray_ascii_or_ctrl"
        elif _CANTILLATION_RAW_RE.search(orig) or _has_double_vowel(orig) or (orig and DIACRITICS_RE.match(orig[0])):
            bad_reason = "stray_corrupt_diacritic"
        if bad_reason and (ts, te) not in seen_spans:
            seen_spans.add((ts, te))
            cleaned = strip_diacritics(_STRAY_NON_HEB_RE.sub("", re.sub(r"[.,;:!?(){}\[\]/]", "", orig)))
            anomalies.append(
                {
                    "tok_idx": i,
                    "char_start": ts,
                    "char_end": te,
                    "original_he": orig,
                    "neighbor": cleaned if cleaned and cleaned != orig else "",
                    "reason": bad_reason,
                }
            )
    return anomalies


def _resolve_vocab_id(tokenizer: Any, token: str) -> int | None:
    if hasattr(tokenizer, "convert_tokens_to_ids"):
        tid = tokenizer.convert_tokens_to_ids(token)
        unk_id = getattr(tokenizer, "unk_token_id", None)
        if isinstance(tid, int) and tid >= 0 and (unk_id is None or tid != unk_id):
            return tid
    if hasattr(tokenizer, "get_vocab"):
        vocab = tokenizer.get_vocab()
        if isinstance(vocab, dict) and token in vocab:
            return int(vocab[token])
    return None


def _encode_word_subtokens(
    tokenizer: Any,
    word: str,
    *,
    max_subtokens: int = 4,
) -> list[int] | None:
    """Resolve `word` into 1..max_subtokens vocab IDs, checking exact single-token lookup first."""
    single_id = _resolve_vocab_id(tokenizer, word)
    if single_id is not None:
        return [single_id]
    if hasattr(tokenizer, "encode"):
        try:
            ids = tokenizer.encode(word, add_special_tokens=False)
        except TypeError:
            ids = tokenizer.encode(word)
        unk_id = getattr(tokenizer, "unk_token_id", None)
        if isinstance(ids, list) and 1 <= len(ids) <= max_subtokens:
            int_ids = [int(x) for x in ids if isinstance(x, int)]
            if len(int_ids) == len(ids) and all(x >= 0 and (unk_id is None or x != unk_id) for x in int_ids):
                return int_ids
    return None


def _collect_mlm_pending_for_segment(
    tok_words: list[str],
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    tokenizer: Any,
    *,
    cfg: TypoDetectionConfig,
    berel_scores: list[float] | None,
    mask_tok: str,
) -> list[tuple[int, str, list[int], list[tuple[str, list[int], int, int]], str]]:
    """Collect candidate `(idx, core, orig_sub_ids, nbr_cands, ctx_str)` tuples for one segment."""
    max_sub = int(getattr(cfg, "mlm_max_subtokens", 4))
    pending: list[tuple[int, str, list[int], list[tuple[str, list[int], int, int]], str]] = []
    evaluated = 0
    for idx, raw_tok in enumerate(tok_words):
        if evaluated >= cfg.mlm_max_targets_per_seg:
            break
        _, core, _ = strip_outer_punct(raw_tok)
        if not PLAIN_HEB_RE.match(core) or len(core) < 3:
            continue
        orig_sm = int(sm_counts.get(core, 0))
        orig_cl = int(classical_counts.get(core, 0))
        berel_p = float(berel_scores[idx]) if (berel_scores is not None and idx < len(berel_scores)) else 0.0
        # Rarity/BEREL pre-filter: skip frequent/well-attested Hebrew/Aramaic words unless corroborated by BEREL,
        # preventing MLM log-odds precision collapse (observed 10/131 -> 5/6 = 83.3% precision on live runs).
        if orig_sm >= 15:
            continue
        if orig_cl >= 50 and berel_p < 0.35:
            continue
        orig_sub_ids = _encode_word_subtokens(tokenizer, core, max_subtokens=max_sub)
        if not orig_sub_ids:
            continue
        sub_k = len(orig_sub_ids)

        # Collect high-frequency 1-edit OCR-group substitution neighbors with matching subtoken count
        nbr_cands: list[tuple[str, list[int], int, int]] = []
        seen_n: set[str] = set()
        min_nsm = max(10, orig_sm * 10)
        min_ncl = max(200, orig_cl * 10)
        for pos, ch in enumerate(core):
            for alt_ch in OCR_CONFUSION_MAP.get(ch, ()):
                if alt_ch == ch:
                    continue
                nw = core[:pos] + alt_ch + core[pos + 1 :]
                if nw in seen_n:
                    continue
                seen_n.add(nw)
                nsm = int(sm_counts.get(nw, 0))
                ncl = int(classical_counts.get(nw, 0))
                if nsm < min_nsm and ncl < min_ncl:
                    continue
                alt_sub_ids = _encode_word_subtokens(tokenizer, nw, max_subtokens=max_sub)
                if alt_sub_ids is not None and len(alt_sub_ids) == sub_k:
                    nbr_cands.append((nw, alt_sub_ids, nsm, ncl))
        if not nbr_cands:
            continue

        evaluated += 1
        win_lo = max(0, idx - 45)
        win_hi = min(len(tok_words), idx + 46)
        ctx_words: list[str] = []
        for j in range(win_lo, win_hi):
            if j == idx:
                ctx_words.extend([mask_tok] * sub_k)
            else:
                cleaned_ctx = strip_diacritics(tok_words[j])
                if cleaned_ctx != mask_tok:
                    ctx_words.append(cleaned_ctx)
        pending.append((idx, core, orig_sub_ids, nbr_cands, " ".join(ctx_words)))
    return pending


def _score_mlm_pending_items(
    pending_keyed: list[tuple[tuple[str, int], int, str, list[int], list[tuple[str, list[int], int, int]], str]],
    tokenizer: Any,
    model: Any,
    *,
    cfg: TypoDetectionConfig,
    mask_id: int,
    batch_size: int | None = None,
) -> dict[tuple[str, int], list[JsonObject]]:
    """Run length-sorted cross-segment mini-batched Masked-LM inference under `torch.inference_mode()`."""
    import torch

    if not pending_keyed:
        return {}
    mlm_max_len = int(getattr(cfg, "mlm_max_length", cfg.max_length))
    mlm_batch_size = max(1, int(batch_size if batch_size is not None else getattr(cfg, "mlm_batch_size", 32)))

    def _score_row(
        idx: int,
        core: str,
        orig_sub_ids: list[int],
        nbr_cands: list[tuple[str, list[int], int, int]],
        mask_log_probs: list[list[float]],
    ) -> JsonObject | None:
        sub_k = len(orig_sub_ids)
        orig_lp = sum(float(mask_log_probs[k][orig_sub_ids[k]]) for k in range(sub_k))
        best_hit: JsonObject | None = None
        for nw, alt_sub_ids, nsm, ncl in nbr_cands:
            alt_lp = sum(float(mask_log_probs[k][alt_sub_ids[k]]) for k in range(sub_k))
            log_odds = alt_lp - orig_lp
            if log_odds >= cfg.mlm_logodds_threshold:
                if best_hit is None or log_odds > best_hit["log_odds"]:
                    best_hit = {
                        "tok_idx": idx,
                        "original_he": core,
                        "neighbor": nw,
                        "log_odds": round(log_odds, 4),
                        "orig_logp": round(orig_lp, 4),
                        "alt_logp": round(alt_lp, 4),
                        "sm_count": nsm,
                        "classical_count": ncl,
                    }
        return best_hit

    # Sort globally by context length to minimize padding waste across mini-batches (restored by tok_idx below).
    ordered = sorted(pending_keyed, key=lambda item: len(item[5]))
    hits_by_seg: dict[tuple[str, int], list[JsonObject]] = {}
    ctx_mgr = getattr(torch, "inference_mode", torch.no_grad)

    for b_start in range(0, len(ordered), mlm_batch_size):
        chunk = ordered[b_start : b_start + mlm_batch_size]
        ctx_batch = [item[5] for item in chunk]
        used_batched = False
        if len(chunk) > 1:
            try:
                enc = tokenizer(
                    ctx_batch,
                    padding=True,
                    truncation=True,
                    max_length=mlm_max_len,
                    return_tensors="pt",
                )
                model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
                with ctx_mgr():
                    logits = model(**model_inputs).logits
                    log_probs_raw = torch.log_softmax(logits, dim=-1)
                for row_i, (seg_key, idx, core, orig_sub_ids, nbr_cands, _ctx_str) in enumerate(chunk):
                    in_ids = enc["input_ids"][row_i]
                    seq_list = in_ids.tolist() if hasattr(in_ids, "tolist") else list(in_ids)
                    mask_positions = [p for p, tid in enumerate(seq_list) if tid == mask_id]
                    if len(mask_positions) != len(orig_sub_ids):
                        continue
                    mask_log_probs: list[list[float]] = []
                    for mp in mask_positions:
                        try:
                            lp = log_probs_raw[row_i, mp]
                        except TypeError:
                            lp = log_probs_raw[row_i][mp]
                        mask_log_probs.append(lp.tolist() if hasattr(lp, "tolist") else list(lp))
                    hit = _score_row(idx, core, orig_sub_ids, nbr_cands, mask_log_probs)
                    if hit is not None:
                        hits_by_seg.setdefault(seg_key, []).append(hit)
                used_batched = True
            except (TypeError, ValueError, KeyError, IndexError):
                used_batched = False
        if not used_batched:
            for seg_key, idx, core, orig_sub_ids, nbr_cands, ctx_str in chunk:
                enc = tokenizer(ctx_str, truncation=True, max_length=mlm_max_len, return_tensors="pt")
                in_ids = enc["input_ids"][0]
                seq_list = in_ids.tolist() if hasattr(in_ids, "tolist") else list(in_ids)
                mask_positions = [p for p, tid in enumerate(seq_list) if tid == mask_id]
                if len(mask_positions) != len(orig_sub_ids):
                    continue
                model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
                with ctx_mgr():
                    logits = model(**model_inputs).logits
                    log_probs_raw = torch.log_softmax(logits, dim=-1)
                    mask_log_probs = []
                    for mp in mask_positions:
                        try:
                            lp = log_probs_raw[0, mp]
                        except TypeError:
                            lp = log_probs_raw[0][mp]
                        mask_log_probs.append(lp.tolist() if hasattr(lp, "tolist") else list(lp))
                hit = _score_row(idx, core, orig_sub_ids, nbr_cands, mask_log_probs)
                if hit is not None:
                    hits_by_seg.setdefault(seg_key, []).append(hit)

    for seg_hits in hits_by_seg.values():
        seg_hits.sort(key=lambda h: int(h["tok_idx"]))
    return hits_by_seg


def score_mlm_logodds_for_segment(
    tok_words: list[str],
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    tokenizer: Any,
    model: Any,
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
    berel_scores: list[float] | None = None,
) -> list[JsonObject]:
    """
    Strategy G: Compute Masked-LM log-odds (`log P(ocr_neighbor | ctx) - log P(orig | ctx)`)
    for tokens with high-frequency 1-edit OCR-group substitutions (supporting both single-token
    and equal-length multi-subtoken BPE/WordPiece words for `Sefaria/BERURIA`). Lazy `import torch`.
    """
    mask_tok = getattr(tokenizer, "mask_token", "[MASK]") or "[MASK]"
    mask_id = getattr(tokenizer, "mask_token_id", None)
    if mask_id is None:
        mask_id = _resolve_vocab_id(tokenizer, mask_tok)
    if mask_id is None:
        return []

    pending = _collect_mlm_pending_for_segment(
        tok_words,
        sm_counts,
        classical_counts,
        tokenizer,
        cfg=cfg,
        berel_scores=berel_scores,
        mask_tok=mask_tok,
    )
    if not pending:
        return []
    seg_key = ("_single", 0)
    keyed = [
        (seg_key, idx, core, orig_sub_ids, nbr_cands, ctx_str)
        for idx, core, orig_sub_ids, nbr_cands, ctx_str in pending
    ]
    return _score_mlm_pending_items(keyed, tokenizer, model, cfg=cfg, mask_id=int(mask_id)).get(seg_key, [])


def download_mlm_model(model_id: str = DEFAULT_CONFIG.mlm_model_id) -> int:
    """Download `Sefaria/BERURIA` (or overridden Masked-LM) into the local HuggingFace cache."""
    from transformers import AutoModelForMaskedLM, AutoTokenizer

    print(f"Downloading Masked-LM {model_id}...", flush=True)
    tok = AutoTokenizer.from_pretrained(model_id, use_fast=True)
    AutoModelForMaskedLM.from_pretrained(model_id)
    print(f"Cached Masked-LM {model_id} cleanly (fast={getattr(tok, 'is_fast', False)}).", flush=True)
    return 0


def _run_mlm_on_shards(
    shards: list[tuple[Path, JsonObject]],
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    cfg: TypoDetectionConfig,
    *,
    berel_scores_by_seg: dict[tuple[str, int], list[float]] | None = None,
    batch_size: int = 32,
) -> dict[tuple[str, int], list[JsonObject]]:
    """Run Masked-LM log-odds scoring across all scoped segments via length-sorted cross-segment mini-batches."""
    import torch
    from transformers import AutoModelForMaskedLM, AutoTokenizer

    torch.set_num_threads(max(1, min(12, torch.get_num_threads())))
    try:
        tok = AutoTokenizer.from_pretrained(cfg.mlm_model_id, local_files_only=True, use_fast=True)
        mdl = AutoModelForMaskedLM.from_pretrained(cfg.mlm_model_id, local_files_only=True).eval()
    except OSError as exc:
        raise RuntimeError(
            f"Masked-LM {cfg.mlm_model_id} not cached locally; run `uv run python scripts/detect_typos.py --download-model` first."
        ) from exc
    print(f"[MLM] Loaded {cfg.mlm_model_id} for log-odds OCR swap detection", flush=True)

    mask_tok = getattr(tok, "mask_token", "[MASK]") or "[MASK]"
    mask_id = getattr(tok, "mask_token_id", None)
    if mask_id is None:
        mask_id = _resolve_vocab_id(tok, mask_tok)
    if mask_id is None:
        return {}

    pending_all: list[tuple[tuple[str, int], int, str, list[int], list[tuple[str, list[int], int, int]], str]] = []
    for _sp, doc in shards:
        mid = doc["maamar_id"]
        for seg in doc.get("segments", []):
            raw = seg.get("source_raw", "")
            tok_words = [m.group(0) for m in re.finditer(r"\S+", raw)]
            seg_key = (mid, int(seg["seg_index"]))
            seg_berel = berel_scores_by_seg.get(seg_key) if berel_scores_by_seg is not None else None
            seg_pending = _collect_mlm_pending_for_segment(
                tok_words,
                sm_counts,
                classical_counts,
                tok,
                cfg=cfg,
                berel_scores=seg_berel,
                mask_tok=mask_tok,
            )
            for idx, core, orig_sub_ids, nbr_cands, ctx_str in seg_pending:
                pending_all.append((seg_key, idx, core, orig_sub_ids, nbr_cands, ctx_str))

    eff_bs = max(1, int(batch_size or getattr(cfg, "mlm_batch_size", 32)))
    if pending_all:
        print(
            f"[MLM] Scoring {len(pending_all)} candidate target(s) across {len(shards)} maamarim (batch_size={eff_bs})...",
            flush=True,
        )
    return _score_mlm_pending_items(pending_all, tok, mdl, cfg=cfg, mask_id=int(mask_id), batch_size=eff_bs)


def find_collocation_ocr_anomalies(
    raw: str,
    tok_spans: list[tuple[int, int, str]],
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    sm_bigrams: Counter[str] | dict[str, int],
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
) -> list[JsonObject]:
    """Strategy H: 68-volume SM bigram collocation OCR sieve catching valid-word OCR swaps."""
    if not sm_bigrams:
        return []
    anomalies: list[JsonObject] = []
    cores = [trim_token_span(raw, ws, we) for ws, we, _ in tok_spans]
    n = len(cores)

    for i, (ts, te, orig) in enumerate(cores):
        if te <= ts or not PLAIN_HEB_RE.match(orig) or len(orig) < 3 or orig in _COLLOCATION_STOPWORDS:
            continue
        orig_sm = int(sm_counts.get(orig, 0))
        min_alt_req = (
            cfg.collocation_min_alt_bigram
            if orig_sm <= cfg.collocation_max_orig_sm
            else cfg.collocation_common_min_alt_bigram
        )
        max_orig_bg = cfg.collocation_max_orig_bigram if orig_sm <= cfg.collocation_max_orig_sm else 0

        adj_pairs: list[tuple[str, str, bool]] = []
        if i > 0:
            p_ts, p_te, p_w = cores[i - 1]
            gap = raw[p_te:ts]
            if (
                p_te > p_ts
                and PLAIN_HEB_RE.match(p_w)
                and len(p_w) >= 3
                and p_w not in _COLLOCATION_STOPWORDS
                and re.fullmatch(r"[\s\u05BE]+", gap)
            ):
                adj_pairs.append((p_w, f"{p_w} {orig}", True))
        if i + 1 < n:
            n_ts, n_te, n_w = cores[i + 1]
            gap = raw[te:n_ts]
            if (
                n_te > n_ts
                and PLAIN_HEB_RE.match(n_w)
                and len(n_w) >= 3
                and n_w not in _COLLOCATION_STOPWORDS
                and re.fullmatch(r"[\s\u05BE]+", gap)
            ):
                adj_pairs.append((n_w, f"{orig} {n_w}", False))
        if not adj_pairs:
            continue

        best: JsonObject | None = None
        seen_n: set[str] = set()
        for pos, ch in enumerate(orig):
            for alt_ch in OCR_CONFUSION_MAP.get(ch, ()):
                if alt_ch == ch:
                    continue
                nw = orig[:pos] + alt_ch + orig[pos + 1 :]
                if nw in seen_n:
                    continue
                seen_n.add(nw)
                nsm = int(sm_counts.get(nw, 0))
                ncl = int(classical_counts.get(nw, 0))
                if nsm < 5 and ncl < 100:
                    continue
                for partner, orig_bg_key, is_left in adj_pairs:
                    orig_bg = int(sm_bigrams.get(orig_bg_key, 0))
                    if orig_bg > max_orig_bg:
                        continue
                    alt_bg_key = f"{partner} {nw}" if is_left else f"{nw} {partner}"
                    alt_bg = int(sm_bigrams.get(alt_bg_key, 0))
                    if alt_bg >= min_alt_req and alt_bg > orig_bg * 4:
                        score = alt_bg * 100 + nsm
                        if best is None or score > best["_score"]:
                            best = {
                                "_score": score,
                                "tok_idx": i,
                                "char_start": ts,
                                "char_end": te,
                                "original_he": orig,
                                "neighbor": nw,
                                "orig_bigram_count": orig_bg,
                                "alt_bigram_count": alt_bg,
                                "collocation_hint": f"{alt_bg_key} ({alt_bg} vs {orig_bg})",
                                "sm_count": nsm,
                                "classical_count": ncl,
                            }
        if best is not None:
            best.pop("_score", None)
            anomalies.append(best)
    return anomalies


_CONSTRUCT_COMPLEMENT_NOUNS: frozenset[str] = frozenset(
    {
        "שפע",
        "אור",
        "חכמה",
        "בינה",
        "דעת",
        "קדושה",
        "חיים",
        "ברכה",
        "חסד",
        "שכינה",
        "אלקות",
        "תורה",
        "ישראל",
        "עולם",
        "מלכות",
        "רוח",
        "נפש",
        "טובה",
    }
)

_CONSTRUCT_PREPS: frozenset[str] = frozenset({"ב", "ל", "מ", "על", 'ע"י', "מצד", "בחי'", "בחינת", "סוד", "ענין", "דרך"})


def _bare_he_stem(w: str) -> str:
    return strip_proclitics(w, max_strip=1, min_stem_len=3)


def find_nikud_homograph_anomalies(
    seg: JsonObject,
    tok_spans: list[tuple[int, int, str]],
    nk_words: list[str],
    *,
    suppressed_rules: set[str] | frozenset[str] = frozenset(),
) -> list[JsonObject]:
    """Strategy I: Precision rule sieve for high-risk Rabbinic nikud homograph mispointings."""
    if not tok_spans or len(tok_spans) != len(nk_words):
        return []
    raw = seg.get("source_raw", "")
    cores = [trim_token_span(raw, ws, we) for ws, we, _ in tok_spans]
    nk_cores = [strip_outer_punct(nw)[1] for nw in nk_words]
    n = len(cores)
    anomalies: list[JsonObject] = []

    def _window_bare(idx_center: int, lo_off: int, hi_off: int) -> set[str]:
        out_w: set[str] = set()
        for k in range(max(0, idx_center + lo_off), min(n, idx_center + hi_off + 1)):
            if k == idx_center:
                continue
            w = cores[k][2]
            if w:
                out_w.add(w)
                out_w.add(_bare_he_stem(w))
        return out_w

    for i, (ts, te, orig) in enumerate(cores):
        if te <= ts or not PLAIN_HEB_RE.match(orig):
            continue
        cur_nk = nk_cores[i]
        if not cur_nk or strip_diacritics(cur_nk) != orig:
            continue

        prev_w = cores[i - 1][2] if i > 0 else ""
        prev_norm = norm_quotes(prev_w)
        next_w = cores[i + 1][2] if i + 1 < n else ""
        next_norm = norm_quotes(next_w)
        next_bare = _bare_he_stem(next_w)

        fix_nk: str | None = None
        rule_id = ""
        reason = ""

        # 1. מְכַוֵּן -> מָכוֹן near Sanctuary / dwelling construct cues
        if orig == "מכון" and ("\u05b0" in cur_nk or "\u05b5" in cur_nk):
            ctx_m = _window_bare(i, -3, 3)
            if ctx_m & {"משכן", "לשבתו", "לשבתך", "שבתו", "כסאו", "מקדש", "בית", "עולם"}:
                fix_nk = "מָכוֹן"
                rule_id = "machon_noun"
                reason = "מכון במשמעות מקום ומעון ולא הפועל מכוון"

        # 2. שֶׁמִּן -> שֶׁמֶן near oil / Chanukah menorah cues
        elif orig == "שמן" and "\u05b4" in cur_nk:
            ctx_s = _window_bare(i, -4, 4)
            if ctx_s & {"נר", "חנוכה", "פך", "זית", "טהור", "מנורה", "הדלקה", "הדליק", "משחה", "שמנים"}:
                fix_nk = "שֶׁמֶן"
                rule_id = "shemen_oil"
                reason = "שמן של הדלקה ומנורה ולא ש-מן"

        # 3. 2ms past verb `ה...תָּ` before construct complement / preposition -> construct `...-ת`
        elif (
            len(orig) >= 5
            and orig.startswith("ה")
            and orig.endswith("ת")
            and cur_nk.endswith(("\u05ea\u05bc\u05b8", "\u05ea\u05b8"))
            and (
                next_w in _CONSTRUCT_COMPLEMENT_NOUNS
                or next_bare in _CONSTRUCT_COMPLEMENT_NOUNS
                or prev_w in _CONSTRUCT_PREPS
            )
        ):
            # Replace final kamatz on final ת with unvoweled ת (specific high-risk construct patterns)
            known_constructs = {
                "השפעת": "הַשְׁפָּעַת",
                "המשכת": "הַמְשָׁכַת",
                "השגחת": "הַשְׁגָּחַת",
                "הנהגת": "הַנְהָגַת",
                "הארת": "הַאֲרַת",
                "הרגשת": "הַרְגָּשַׁת",
            }
            if orig in known_constructs:
                fix_nk = known_constructs[orig]
                rule_id = "construct_fem_tav"
                reason = "שם בסמיכות ולא פועל נוכח עבר"

        # 4. אַתָּה -> אִתָּהּ immediately after `שהוא` / `הוא`
        elif (
            orig == "אתה"
            and cur_nk.startswith(("\u05d0\u05b7", "\u05d0\u05b8"))
            and prev_norm in {"הוא", "שהוא", "והוא", "היא", "שהיא", "להיות"}
        ):
            fix_nk = "אִתָּהּ"
            rule_id = "itah_preposition"
            reason = "אִתָּהּ במשמעות עמה ולא כינוי נוכח אַתָּה"

        # 5. רֵיחָם -> רִיחֵם before Divine / Israel / עַל cues
        elif orig == "ריחם" and "\u05b4" not in cur_nk and ("\u05b8" in cur_nk or "\u05b7" in cur_nk):
            ctx_r = {norm_quotes(x) for x in _window_bare(i, -3, 3)}
            if ctx_r & {"ה'", 'הקב"ה', "עלינו", "עליהם", "עליו", "ישראל", "בניו", "שריחם"}:
                fix_nk = "רִיחֵם"
                rule_id = "richem_mercy"
                reason = "ריחם לשון רחמים ולא רֵיחָם"

        # 6. נֶפַח -> נַפָּח near blacksmith / fire cues
        elif (
            orig == "נפח"
            and cur_nk.startswith("נ\u05b6")
            and (_window_bare(i, -4, 4) & {"אש", "ברזל", "כור", "אומן", "חנות", "מלאכה"})
        ):
            fix_nk = "נַפָּח"
            rule_id = "napach_smith"
            reason = "נפח בעל מלאכה ולא נֶפַח"

        # 7. זְהָבִי -> זַהָבִי near goldsmith cues
        elif (
            orig == "זהבי"
            and cur_nk.startswith("ז\u05b0")
            and (_window_bare(i, -4, 4) & {"כסף", "אומן", "מלאכה", "חנות", "צורף"})
        ):
            fix_nk = "זַהָבִי"
            rule_id = "zahavi_goldsmith"
            reason = "זהבי תכשיט של זהב או צורף זהב"

        # 8. עָרֵב -> עֶרֶב before Shabbat / festival
        elif (
            orig == "ערב" and "\u05b8" in cur_nk and next_norm in {"שבת", "פסח", "חג", 'יו"ט', 'ר"ה', 'יוה"כ', "סוכות"}
        ):
            fix_nk = "עֶרֶב"
            rule_id = "erev_holiday"
            reason = "ערב שבת או חג בסמיכות ולא עָרֵב"

        # 9. שָׁם -> שֵׁם immediately before Divine / honor construct
        elif (
            orig == "שם"
            and cur_nk in ("ש\u05c1\u05b8ם", "ש\u05b8ם")
            and next_norm in {"ה'", "הוי'", "שמים", "כבוד", "קודש", "אלקים", "קדשו"}
        ):
            fix_nk = "שֵׁם"
            rule_id = "shem_construct"
            reason = "שֵׁם ה׳ או שֵׁם שמים בסמיכות ולא תואר המקום שָׁם"

        if fix_nk and fix_nk != cur_nk and strip_diacritics(fix_nk) == orig and not _has_double_vowel(fix_nk):
            if f"{rule_id}:{orig}" in suppressed_rules:
                continue
            anomalies.append(
                {
                    "tok_idx": i,
                    "char_start": ts,
                    "char_end": te,
                    "original_he": orig,
                    "current_nikud": cur_nk,
                    "suggested_nikud": fix_nk,
                    "rule": rule_id,
                    "reason": reason,
                }
            )
    return anomalies


def _run_berel_on_shards(
    shards: list[tuple[Path, JsonObject]],
    cfg: TypoDetectionConfig,
    *,
    batch_size: int = 32,
) -> dict[tuple[str, int], list[float]]:
    """Run Sefaria BEREL 3.0 error detector locally over all shard segments using length-sorted mini-batching."""
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    torch.set_num_threads(max(1, min(12, torch.get_num_threads())))
    tok: Any = AutoTokenizer.from_pretrained(cfg.berel_model_id, local_files_only=True, use_fast=True)
    mdl: Any = AutoModelForTokenClassification.from_pretrained(cfg.berel_model_id, local_files_only=True).eval()
    err_id = _resolve_berel_error_label_id(getattr(mdl.config, "id2label", None))
    print(f"[BEREL] Loaded {cfg.berel_model_id} (err_label_id={err_id}, id2label={mdl.config.id2label})", flush=True)

    scores_by_seg: dict[tuple[str, int], list[float]] = {}
    # Pre-plan overlapping sliding windows across all segments so CPU matmuls run in length-sorted batches
    # (falls back transparently to single-window coverage stepping if any window truncates short of its end).
    planned_windows: list[tuple[tuple[str, int], list[str], list[int], int]] = []
    raw_by_key: dict[tuple[str, int], str] = {}
    for _sp, doc in shards:
        mid = doc["maamar_id"]
        for seg in doc.get("segments", []):
            key = (mid, seg["seg_index"])
            raw = seg.get("source_raw", "")
            raw_by_key[key] = raw
            tok_words = [m.group(0) for m in re.finditer(r"\S+", raw)]
            scores_by_seg[key] = [0.0] * len(tok_words)
            sub_words: list[str] = []
            parent_idx: list[int] = []
            for idx, w in enumerate(tok_words):
                cleaned = strip_diacritics(clean_html(w)).strip()
                if not cleaned:
                    continue
                for part in cleaned.replace("\u05be", " ").split():
                    if part:
                        sub_words.append(part)
                        parent_idx.append(idx)
            if not sub_words:
                continue
            m = len(sub_words)
            start = 0
            while start < m:
                end = min(m, start + cfg.window_words)
                planned_windows.append((key, sub_words[start:end], parent_idx, start))
                if end >= m:
                    break
                start += max(1, cfg.window_stride)

    # Sort windows by token length so padding overhead inside each mini-batch is minimal
    planned_windows.sort(key=lambda x: len(x[1]))
    truncated_keys: set[tuple[str, int]] = set()
    eff_bs = max(1, int(batch_size))
    with torch.inference_mode():
        for b_start in range(0, len(planned_windows), eff_bs):
            chunk = planned_windows[b_start : b_start + eff_bs]
            wins = [c[1] for c in chunk]
            enc = tok(
                wins,
                is_split_into_words=True,
                truncation=True,
                padding=True,
                max_length=cfg.max_length,
                return_tensors="pt",
            )
            model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
            logits = mdl(**model_inputs).logits
            probs_batch = torch.softmax(logits, dim=-1)[:, :, err_id].tolist()
            for bi, (key, win, parent_idx, w_start) in enumerate(chunk):
                word_ids = enc.word_ids(batch_index=bi) if hasattr(enc, "word_ids") else []
                probs = probs_batch[bi]
                seg_scores = scores_by_seg[key]
                max_local = -1
                for pos, local_w in enumerate(word_ids):
                    if local_w is None:
                        continue
                    if local_w > max_local:
                        max_local = local_w
                    orig_tok_i = parent_idx[w_start + local_w]
                    p_err = float(probs[pos])
                    if p_err > seg_scores[orig_tok_i]:
                        seg_scores[orig_tok_i] = p_err
                if max_local + 1 < len(win):
                    truncated_keys.add(key)
            if (b_start // eff_bs + 1) % 8 == 0 or b_start + eff_bs >= len(planned_windows):
                done_w = min(len(planned_windows), b_start + eff_bs)
                print(
                    f"[BEREL] Scored {done_w}/{len(planned_windows)} windows across {len(shards)} maamarim...",
                    flush=True,
                )

    # Exact adaptive-stride fallback for any rare subword-heavy segment that hit WordPiece max_length truncation
    for key in sorted(truncated_keys):
        raw_seg = raw_by_key.get(key, "")
        tok_words = [m.group(0) for m in re.finditer(r"\S+", raw_seg)]
        scores_by_seg[key] = score_berel_windows_for_tokens(
            tok_words,
            tok,
            mdl,
            error_label_id=err_id,
            window_words=cfg.window_words,
            window_stride=cfg.window_stride,
            max_length=cfg.max_length,
        )
    return scores_by_seg


def scan_corpus_candidates(
    run_dir: Path,
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
    berel_scores_override: dict[tuple[str, int], list[float]] | None = None,
    shards_override: list[tuple[Path, JsonObject]] | None = None,
    sm_counts_override: Counter[str] | None = None,
    classical_counts_override: Counter[str] | None = None,
    sm_bigrams_override: Counter[str] | dict[str, int] | None = None,
    mlm_hits_override: dict[tuple[str, int], list[JsonObject]] | None = None,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    typo_overrides_path: Path | None = None,
    sqlite_path: Path | None = None,
    witness_dir: Path | None = None,
    ocr_dir: Path | None = None,
    page_images_dir: Path | None = None,
    learning_path: Path | None = None,
) -> JsonObject:
    """Run all offline/witness/ML typo & homograph channels on scoped shards and pack triage batches."""
    eff_typo_overrides_path = TYPO_OVERRIDES_PATH if typo_overrides_path is None else typo_overrides_path
    eff_sqlite_path = SQLITE_PATH if sqlite_path is None else sqlite_path
    run_dir.mkdir(parents=True, exist_ok=True)
    triage_dir = run_dir / "typo_triage_batches"
    triage_dir.mkdir(parents=True, exist_ok=True)
    for old_b in triage_dir.glob("tbatch_*.json"):
        old_b.unlink()

    eff_learning_path = resolve_learning_path(run_dir, learning_path=learning_path, repo_root=ROOT)
    if eff_learning_path is not None and eff_learning_path.exists():
        _lstore = AdaptiveLearningStore.load(eff_learning_path)
        learned_known_good = _lstore.get_active_set("typo", "known_good_words")
        learned_geresh = _lstore.get_active_set("typo", "known_good_geresh")
        learned_redups = _lstore.get_active_set("typo", "known_good_reduplications")
        learned_supp_homo = _lstore.get_active_set("typo", "suppressed_homograph_rules")
        learned_ocr_pairs = dict(_lstore.get_active_payloads("typo", "learned_ocr_pairs"))
        for k_ocr, pay_ocr in _lstore.get_active_payloads("empirical_learners", "ocr_confusion_loglikelihoods").items():
            learned_ocr_pairs.setdefault(k_ocr, pay_ocr)
    else:
        learned_known_good = set()
        learned_geresh = set()
        learned_redups = set()
        learned_supp_homo = set()
        learned_ocr_pairs = {}

    target_shards, all_shards_list = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    if sm_counts_override is not None and classical_counts_override is not None:
        sm_counts, classical_counts = sm_counts_override, classical_counts_override
        sm_bigrams = Counter(sm_bigrams_override) if sm_bigrams_override is not None else Counter()
    else:
        sm_counts, classical_counts, sm_bigrams = _build_or_load_vocab_stats(
            run_dir, all_shards_list, sqlite_path=eff_sqlite_path
        )
        if sm_bigrams_override is not None:
            sm_bigrams = Counter(sm_bigrams_override)

    # Load optional live Sefaria JSONs dynamically across all 68 sections
    live_he_by_sec: dict[str, list[Any]] = {}
    live_dir = resolve_typo_live_dir(run_dir)
    if live_dir.is_dir():
        for lp in sorted(live_dir.glob("*.json")):
            sec_k = resolve_section_id(lp.stem) or lp.stem.lower()
            try:
                live_he_by_sec[sec_k] = json.loads(lp.read_text(encoding="utf-8")).get("he") or []
            except Exception as exc:
                log.warning("Skipping unreadable live Sefaria JSON %s: %s", lp.name, exc)
                continue

    # Load optional independent second witnesses & raw OCR choice-lattices (Strategy F)
    eff_witness_dir = (
        witness_dir
        if witness_dir is not None
        else (run_dir / "typo_witnesses" if (run_dir / "typo_witnesses").is_dir() else None)
    )
    witnesses = osw.load_witness_directory(eff_witness_dir) if eff_witness_dir is not None else []

    eff_ocr_dir = (
        ocr_dir if ocr_dir is not None else (run_dir / "typo_ocr" if (run_dir / "typo_ocr").is_dir() else None)
    )
    ocr_words = osw.load_ocr_directory(eff_ocr_dir) if eff_ocr_dir is not None else []
    ocr_index = osw.OcrPageIndex(ocr_words) if ocr_words else None

    eff_pages_dir = (
        page_images_dir
        if page_images_dir is not None
        else (run_dir / "typo_pages" if (run_dir / "typo_pages").is_dir() else None)
    )

    # Count recurring rashei_tevos across full corpus so small-slice imports keep frequency context
    rt_freq: Counter[str] = Counter()
    for _sp, doc in all_shards_list:
        for seg in doc.get("segments", []):
            for rt in seg.get("rashei_tevos", []):
                rt_freq[rtr.normalize_tok(rt["abbr"])] += 1

    if berel_scores_override is not None:
        berel_scores_by_seg = berel_scores_override
    else:
        berel_scores_by_seg = _run_berel_on_shards(target_shards, cfg)

    mlm_red_flags: list[str] = []
    if eff_learning_path is not None and eff_learning_path.exists():
        mlm_red_flags = [
            a
            for a in check_channel_precision_red_flags(get_cached_learning_store(eff_learning_path))
            if a.startswith("channel_precision_collapse:typo/mlm_logodds")
        ]
    if mlm_hits_override is not None:
        mlm_hits_by_seg = mlm_hits_override
    elif mlm_red_flags:
        log.warning("Auto-throttling collapsed mlm_logodds channel (%s)", mlm_red_flags[0])
        mlm_hits_by_seg = {}
    else:
        mlm_hits_by_seg = _run_mlm_on_shards(
            target_shards, sm_counts, classical_counts, cfg, berel_scores_by_seg=berel_scores_by_seg
        )

    curated_spans: set[tuple[str, int, int, int, str]] = set()
    for (cmid, cs_idx), tp_list in load_typo_overrides(eff_typo_overrides_path).items():
        for tp in tp_list:
            curated_spans.add(
                (
                    cmid,
                    cs_idx,
                    int(tp.get("char_start", -1)),
                    int(tp.get("char_end", -1)),
                    str(tp.get("original_he") or ""),
                )
            )

    routed_by_seg: dict[tuple[str, int], list[JsonObject]] = defaultdict(list)
    if ROUTED_NIKUD_TYPOS_PATH.exists():
        try:
            r_doc = json.loads(ROUTED_NIKUD_TYPOS_PATH.read_text(encoding="utf-8"))
            for rit in r_doc.get("items") or []:
                if isinstance(rit, dict) and rit.get("maamar_id"):
                    routed_by_seg[(str(rit["maamar_id"]), int(rit.get("seg_index", 0)))].append(rit)
        except Exception as exc:
            log.debug("Could not read %s: %s", ROUTED_NIKUD_TYPOS_PATH, exc)

    candidates_map: dict[tuple[str, int, int, int], JsonObject] = {}
    chan_counts: Counter[str] = Counter()
    ocr_idx_by_key: dict[tuple[str, int, int, int], int] = {}
    skipped_curated = 0

    seg_keys_map: dict[tuple[str, int], list[tuple[str, int, int, int]]] = defaultdict(list)

    def _ensure_cand(
        mid: str,
        s_idx: int,
        ts: int,
        te: int,
        tok_idx: int,
        raw: str,
        nk_words: list[str],
        tok_spans: list[tuple[int, int, str]],
        berel_p: float,
    ) -> JsonObject:
        key = (mid, s_idx, ts, te)
        if key not in candidates_map:
            seg_keys_map[(mid, s_idx)].append(key)
            orig_he = raw[ts:te]
            cur_nk = nk_words[tok_idx] if len(nk_words) == len(tok_spans) and tok_idx < len(nk_words) else orig_he
            cur_nk_clean = (
                strip_outer_punct(cur_nk)[1]
                if strip_diacritics(strip_outer_punct(cur_nk)[1]) == strip_diacritics(orig_he)
                else cur_nk
            )
            nk_ctx_tokens = (
                nk_words[max(0, tok_idx - 7) : min(len(nk_words), tok_idx + 8)]
                if len(nk_words) == len(tok_spans)
                else []
            )
            candidates_map[key] = {
                "maamar_id": mid,
                "seg_index": s_idx,
                "char_start": ts,
                "char_end": te,
                "tok_idx": tok_idx,
                "original_he": orig_he,
                "current_nikud": cur_nk_clean,
                "context_raw": extract_context_window(raw, ts, te, radius_words=18),
                "context_nikud": " ".join(nk_ctx_tokens),
                "channels": [],
                "signals": {
                    "berel_prob": round(berel_p, 4),
                    "sm_count": int(sm_counts.get(orig_he, 0)),
                    "classical_count": int(classical_counts.get(orig_he, 0)),
                    "suggested_neighbors": [],
                },
            }
        return candidates_map[key]

    def _add_channel_and_neighbor(
        cand: JsonObject,
        channel: str,
        *,
        word: str | None = None,
        edit_kind: str = "sub",
        ocr_pair: bool = False,
    ) -> None:
        if channel not in cand["channels"]:
            cand["channels"].append(channel)
            chan_counts[channel] += 1
        if word:
            existing_words = {x["word"] for x in cand["signals"]["suggested_neighbors"]}
            if word not in existing_words:
                cand["signals"]["suggested_neighbors"].append(
                    {"word": word, "edit_kind": edit_kind, "ocr_pair": ocr_pair}
                )

    use_sqlite_db = (shards_override is None or eff_sqlite_path != SQLITE_PATH) and eff_sqlite_path.exists()
    ctx_mgr = (
        open_sqlite(eff_sqlite_path, readonly=True) if use_sqlite_db else open_readonly_or_empty_sqlite(eff_sqlite_path)
    )

    with ctx_mgr as sqlite_conn:
        sqlite_cur = sqlite_conn.cursor()
        for _sp, doc in target_shards:
            mid = doc["maamar_id"]
            cits = doc.get("citations", [])
            for seg in doc.get("segments", []):
                s_idx = seg["seg_index"]
                raw = seg.get("source_raw", "")
                nk_raw = seg.get("source_nikud", "")
                tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
                nk_words = nk_raw.split()
                b_scores = berel_scores_by_seg.get((mid, s_idx), [0.0] * len(tok_spans))

                rt_by_span = {(rt["char_start"], rt["char_end"]): rt for rt in seg.get("rashei_tevos", [])}
                glosses = seg.get("glosses_he", [])

                # Channel B: Live Sefaria API diff
                api_diffs = diff_segment_against_live_sefaria(seg, live_he_by_sec) if live_he_by_sec else []
                for df in api_diffs:
                    bp = b_scores[df["tok_idx"]] if df["tok_idx"] < len(b_scores) else 0.0
                    cand = _ensure_cand(
                        mid, s_idx, df["char_start"], df["char_end"], df["tok_idx"], raw, nk_words, tok_spans, bp
                    )
                    _add_channel_and_neighbor(
                        cand, "sefaria_api_diff", word=df["api_suggested_he"], edit_kind="api_diff"
                    )
                    cand["signals"]["api_diff"] = df["api_suggested_he"]

                # Channel D: Universal Bibliographic Cue / Gematria / Excerpt diff
                cit_anoms = find_citation_anchor_anomalies(
                    seg, cits, tok_spans, b_scores, sm_counts, classical_counts, sqlite_cur=sqlite_cur, cfg=cfg
                )
                for ca in cit_anoms:
                    bp = b_scores[ca["tok_idx"]] if ca["tok_idx"] < len(b_scores) else 0.0
                    cand = _ensure_cand(
                        mid, s_idx, ca["char_start"], ca["char_end"], ca["tok_idx"], raw, nk_words, tok_spans, bp
                    )
                    _add_channel_and_neighbor(
                        cand, "citation_compare", word=ca["neighbor"], edit_kind=ca["reason"], ocr_pair=True
                    )
                    cand["signals"]["overlapping_citation_ref"] = ca["cit_ref"]
                    cand["signals"]["overlapping_citation_excerpt"] = ca["cit_excerpt"]

                # Strategy E: Dittography & stray-character anomalies
                for da in find_dittography_and_stray_anomalies(seg, tok_spans, extra_reduplications=learned_redups):
                    bp = b_scores[da["tok_idx"]] if da["tok_idx"] < len(b_scores) else 0.0
                    cand = _ensure_cand(
                        mid, s_idx, da["char_start"], da["char_end"], da["tok_idx"], raw, nk_words, tok_spans, bp
                    )
                    _add_channel_and_neighbor(
                        cand,
                        "dittography",
                        word=(da["neighbor"] or None),
                        edit_kind=da["reason"],
                        ocr_pair=False,
                    )

                # Strategy F (Part 1): Second-witness edition diff
                for wit in witnesses:
                    for wd in osw.diff_segment_against_witness(raw, wit):
                        bp = b_scores[wd["tok_idx"]] if wd["tok_idx"] < len(b_scores) else 0.0
                        cand = _ensure_cand(
                            mid, s_idx, wd["char_start"], wd["char_end"], wd["tok_idx"], raw, nk_words, tok_spans, bp
                        )
                        _add_channel_and_neighbor(
                            cand, "ocr_witness", word=wd["witness_he"], edit_kind="witness_diff", ocr_pair=True
                        )
                        cand["signals"]["witness_diff"] = {
                            "label": wd["witness_label"],
                            "witness_he": wd["witness_he"],
                            "similarity": wd["window_similarity"],
                        }

                # Strategy F (Part 2): Raw OCR choice-lattice alignment + suspicious alternate flagging
                ocr_seg_map: dict[int, tuple[int, osw.OcrWordBox]] = (
                    osw.align_ocr_words_to_segment(raw, ocr_index) if ocr_index is not None else {}
                )
                ocr_evidence_by_tok: dict[int, tuple[int, JsonObject]] = {}
                for t_idx_o, (ocr_s_idx, ocr_box) in ocr_seg_map.items():
                    if not (0 <= t_idx_o < len(tok_spans)):
                        continue
                    ts_o, te_o, orig_o = trim_token_span(raw, tok_spans[t_idx_o][0], tok_spans[t_idx_o][1])
                    if te_o <= ts_o:
                        continue
                    ev = osw.score_ocr_alternates_for_word(orig_o, ocr_box, sm_counts, classical_counts)
                    if ev is not None:
                        ocr_evidence_by_tok[t_idx_o] = (ocr_s_idx, ev)
                        if ev.get("suspicious") and ev.get("best_alt"):
                            bp = b_scores[t_idx_o] if t_idx_o < len(b_scores) else 0.0
                            cand = _ensure_cand(mid, s_idx, ts_o, te_o, t_idx_o, raw, nk_words, tok_spans, bp)
                            _add_channel_and_neighbor(
                                cand, "ocr_lattice", word=ev["best_alt"], edit_kind="ocr_lattice", ocr_pair=True
                            )

                # Strategy G: Masked-LM log-odds OCR swap detection
                for mh in mlm_hits_by_seg.get((mid, s_idx), []):
                    t_idx_m = int(mh["tok_idx"])
                    if not (0 <= t_idx_m < len(tok_spans)):
                        continue
                    ts_m, te_m, orig_m = trim_token_span(raw, tok_spans[t_idx_m][0], tok_spans[t_idx_m][1])
                    if te_m <= ts_m:
                        continue
                    if orig_m in learned_known_good or sm_counts.get(orig_m, 0) >= 15:
                        continue
                    bp = b_scores[t_idx_m] if t_idx_m < len(b_scores) else 0.0
                    cand = _ensure_cand(mid, s_idx, ts_m, te_m, t_idx_m, raw, nk_words, tok_spans, bp)
                    _add_channel_and_neighbor(
                        cand, "mlm_logodds", word=mh["neighbor"], edit_kind="mlm_logodds", ocr_pair=True
                    )
                    cand["signals"]["mlm_log_odds"] = mh["log_odds"]

                # Strategy H: 68-volume Shem MiShmuel bigram collocation OCR sieve
                for ca in find_collocation_ocr_anomalies(
                    raw, tok_spans, sm_counts, classical_counts, sm_bigrams, cfg=cfg
                ):
                    ca_orig = raw[ca["char_start"] : ca["char_end"]]
                    if ca_orig in learned_known_good:
                        continue
                    bp = b_scores[ca["tok_idx"]] if ca["tok_idx"] < len(b_scores) else 0.0
                    cand = _ensure_cand(
                        mid, s_idx, ca["char_start"], ca["char_end"], ca["tok_idx"], raw, nk_words, tok_spans, bp
                    )
                    _add_channel_and_neighbor(
                        cand, "sm_collocation", word=ca["neighbor"], edit_kind="collocation_ocr", ocr_pair=True
                    )
                    cand["signals"]["collocation_hint"] = ca["collocation_hint"]

                # Strategy I: Dedicated nikud homograph sanity channel
                for nha in find_nikud_homograph_anomalies(seg, tok_spans, nk_words, suppressed_rules=learned_supp_homo):
                    bp = b_scores[nha["tok_idx"]] if nha["tok_idx"] < len(b_scores) else 0.0
                    cand = _ensure_cand(
                        mid, s_idx, nha["char_start"], nha["char_end"], nha["tok_idx"], raw, nk_words, tok_spans, bp
                    )
                    _add_channel_and_neighbor(cand, "nikud_homograph")
                    cand["signals"]["nikud_homograph_hint"] = {
                        "rule": nha["rule"],
                        "suggested_nikud": nha["suggested_nikud"],
                        "reason": nha["reason"],
                    }

                # Strategy J: Routed consonant-mismatch variants surfaced by nikud audits
                for r_it in routed_by_seg.get((mid, s_idx), []):
                    r_ti = int(r_it.get("tok_idx", -1))
                    if not (0 <= r_ti < len(tok_spans)):
                        continue
                    ts_r, te_r, _orig_r = trim_token_span(raw, tok_spans[r_ti][0], tok_spans[r_ti][1])
                    if te_r <= ts_r:
                        continue
                    bp = b_scores[r_ti] if r_ti < len(b_scores) else 0.0
                    cand = _ensure_cand(mid, s_idx, ts_r, te_r, r_ti, raw, nk_words, tok_spans, bp)
                    _add_channel_and_neighbor(
                        cand,
                        "nikud_audit_route",
                        word=(str(r_it.get("suggested_he") or "") or None),
                        edit_kind="vav_yod_variant",
                        ocr_pair=True,
                    )
                    cand["signals"]["nikud_audit_reason"] = str(r_it.get("reason") or "")

                # Channels A (BEREL) & C (Hapax / Recurring-OCR Ratio / Proclitic-Filter / 2-Edit OCR / Medial-Final / Split)
                covered_split_toks: set[int] = set()
                for t_idx, (ws_s, ws_e, _rtok) in enumerate(tok_spans):
                    if t_idx in covered_split_toks:
                        continue
                    ts, te, orig = trim_token_span(raw, ws_s, ws_e)
                    if te <= ts or not HEBREW_LETTER_RE.search(orig):
                        continue
                    b_prob = float(b_scores[t_idx]) if t_idx < len(b_scores) else 0.0
                    is_plain = bool(PLAIN_HEB_RE.match(orig))
                    sm_c = int(sm_counts.get(orig, 0)) if is_plain else 0
                    cl_c = int(classical_counts.get(orig, 0)) if is_plain else 0

                    # Channel C evaluation
                    c_hit = False
                    c_neighbors: list[JsonObject] = []
                    if is_plain and MEDIAL_FINAL_RE.search(orig):
                        c_hit = True
                        c_neighbors = generate_edit1_neighbors(
                            orig, sm_counts, classical_counts, min_sm=5, min_classical=50
                        )
                    elif (
                        is_plain
                        and len(orig) >= cfg.min_word_len
                        and sm_c <= cfg.hapax_max_sm_count
                        and cl_c <= cfg.hapax_max_classical_count
                    ):
                        c_neighbors = generate_edit1_neighbors(
                            orig,
                            sm_counts,
                            classical_counts,
                            min_sm=cfg.neighbor_min_sm_count,
                            min_classical=cfg.neighbor_min_classical_count,
                        )
                        if not c_neighbors and sm_c <= 1 and len(orig) >= cfg.edit2_hapax_min_len:
                            c_neighbors = generate_edit2_ocr_neighbors(
                                orig,
                                sm_counts,
                                classical_counts,
                                min_sm=cfg.neighbor_min_sm_count,
                                min_classical=cfg.neighbor_min_classical_count,
                            )
                        if c_neighbors and not _is_valid_proclitic_stack(
                            orig, sm_counts, classical_counts, c_neighbors, cfg
                        ):
                            c_hit = True
                    elif (
                        is_plain
                        and len(orig) >= cfg.min_word_len
                        and sm_c <= cfg.recurring_ocr_max_sm
                        and cfg.hapax_max_classical_count < cl_c <= cfg.recurring_ocr_max_classical
                    ):
                        raw_nbrs = generate_edit1_neighbors(
                            orig,
                            sm_counts,
                            classical_counts,
                            min_sm=cfg.recurring_ocr_neighbor_min_sm,
                            min_classical=cfg.recurring_ocr_neighbor_min_classical,
                        )
                        ocr_ratio_nbrs = [
                            nb
                            for nb in raw_nbrs
                            if nb["edit_kind"] == "sub"
                            and nb.get("ocr_pair")
                            and (nb["classical_count"] / max(1, cl_c)) >= cfg.recurring_ocr_min_ratio
                            and (
                                nb["sm_count"] >= cfg.recurring_ocr_neighbor_min_sm
                                or nb["classical_count"] >= cfg.recurring_ocr_neighbor_min_classical
                            )
                        ]
                        if ocr_ratio_nbrs and not _is_valid_proclitic_stack(
                            orig, sm_counts, classical_counts, ocr_ratio_nbrs, cfg
                        ):
                            c_neighbors = ocr_ratio_nbrs
                            c_hit = True

                    # Split-word fragment check
                    span_end_eff = te
                    if (
                        not c_hit
                        and is_plain
                        and 1 <= len(orig) <= 4
                        and sm_c == 0
                        and cl_c <= 2
                        and t_idx + 1 < len(tok_spans)
                    ):
                        _, next_te, next_orig = trim_token_span(raw, tok_spans[t_idx + 1][0], tok_spans[t_idx + 1][1])
                        if PLAIN_HEB_RE.match(next_orig) and 1 <= len(next_orig) <= 5:
                            joined = orig + next_orig
                            if sm_counts.get(joined, 0) >= 30 or classical_counts.get(joined, 0) >= 500:
                                c_hit = True
                                span_end_eff = next_te
                                covered_split_toks.add(t_idx + 1)
                                c_neighbors = [{"word": joined, "edit_kind": "merge_split", "ocr_pair": False}]

                    # Learned recurring OCR pair recall trigger (tracked separately from corpus_hapax)
                    sugg_learned = (
                        str((learned_ocr_pairs.get(orig) or {}).get("suggested_he") or "").strip()
                        if (is_plain and orig in learned_ocr_pairs)
                        else ""
                    )
                    if sugg_learned and sugg_learned == orig:
                        sugg_learned = ""
                    learned_hit = bool(sugg_learned)
                    if learned_hit and not any(nb.get("word") == sugg_learned for nb in c_neighbors):
                        c_neighbors.insert(0, {"word": sugg_learned, "edit_kind": "learned_ocr_pair", "ocr_pair": True})

                    # Suppress hapax-only noise if consistently verified false_positive across >=2 sources
                    if c_hit and orig in learned_known_good and not learned_hit:
                        c_hit = False

                    # Channel A (BEREL) with upgraded Piotrków acronym + geresh + learned known-good filtering
                    acr_ocr_nbr = _find_ocr_acronym_neighbor(rtr.normalize_tok(orig), rt_freq)
                    is_exempt_abbr = (
                        (ts, te) in rt_by_span or _is_valid_piotrkow_geresh(orig, extra_valid_geresh=learned_geresh)
                    ) and (acr_ocr_nbr is None)
                    eff_berel_thresh = (
                        cfg.berel_common_word_threshold
                        if (is_plain and sm_c >= cfg.berel_common_word_min_sm)
                        else (
                            cfg.berel_attested_threshold
                            if (is_plain and cl_c >= cfg.berel_attested_classical_min)
                            else cfg.berel_triage_threshold
                        )
                    )
                    a_high = (not is_exempt_abbr) and (orig not in learned_known_good) and (b_prob >= eff_berel_thresh)
                    a_corrob = (
                        (not is_exempt_abbr)
                        and (b_prob >= cfg.berel_corrob_threshold)
                        and (
                            (mid, s_idx, ts, te) in candidates_map
                            or (c_hit and orig not in learned_known_good)
                            or learned_hit
                            or (acr_ocr_nbr is not None)
                            or (
                                orig not in learned_known_good
                                and is_plain
                                and len(orig) >= 4
                                and sm_c <= 3
                                and cl_c <= 50
                                and bool(generate_edit1_neighbors(orig, sm_counts, classical_counts))
                            )
                        )
                    )

                    if a_high or a_corrob or c_hit or learned_hit:
                        cand = _ensure_cand(mid, s_idx, ts, span_end_eff, t_idx, raw, nk_words, tok_spans, b_prob)
                        if a_high or a_corrob:
                            _add_channel_and_neighbor(cand, "sefaria_berel")
                        if c_hit:
                            _add_channel_and_neighbor(cand, "corpus_hapax")
                        if learned_hit:
                            cand["signals"]["learned_ocr_suggested_he"] = sugg_learned
                            _add_channel_and_neighbor(
                                cand,
                                "learned_ocr_pair",
                                word=sugg_learned,
                                edit_kind="learned_ocr_pair",
                                ocr_pair=True,
                            )
                        elif a_high and acr_ocr_nbr and not cand["signals"]["suggested_neighbors"]:
                            c_neighbors = [{"word": acr_ocr_nbr, "edit_kind": "sub", "ocr_pair": True}]
                        elif a_high and is_plain and not cand["signals"]["suggested_neighbors"]:
                            c_neighbors = generate_edit1_neighbors(
                                orig, sm_counts, classical_counts, min_sm=10, min_classical=100
                            )
                        for nb in c_neighbors:
                            if nb.get("edit_kind") == "learned_ocr_pair":
                                continue
                            _add_channel_and_neighbor(
                                cand,
                                "corpus_hapax" if c_hit else "sefaria_berel",
                                word=nb["word"],
                                edit_kind=nb["edit_kind"],
                                ocr_pair=nb.get("ocr_pair", False),
                            )

                # Enrich only candidates in this segment (O(1) per candidate instead of O(S*C))
                for c_key in seg_keys_map.get((mid, s_idx), ()):
                    cmid, cs_idx, cts, cte = c_key
                    cand = candidates_map[c_key]
                    ct_idx = int(cand["tok_idx"])
                    if ct_idx in ocr_evidence_by_tok:
                        ocr_s_idx, ev = ocr_evidence_by_tok[ct_idx]
                        cand["signals"]["ocr_evidence"] = ev
                        ocr_idx_by_key[c_key] = ocr_s_idx
                    if not cand["signals"].get("overlapping_citation_ref"):
                        for cit in cits:
                            if cit.get("seg_index") != s_idx:
                                continue
                            anc = cit.get("source_anchor") or {}
                            if anc.get("char_start", 0) <= cts and cte <= anc.get("char_end", 0):
                                cand["signals"]["overlapping_citation_ref"] = cit.get("display_ref_he") or cit.get(
                                    "sefaria_ref"
                                )
                                if cit.get("canonical_excerpt_he"):
                                    cand["signals"]["overlapping_citation_excerpt"] = cit["canonical_excerpt_he"][:280]
                                break
                    for gl in glosses:
                        if gl.get("char_start", 0) <= cts and cte <= gl.get("char_end", 0):
                            cand["signals"]["overlapping_gloss"] = f"{gl.get('phrase_he')} -> {gl.get('gloss_he')}"
                            break

    ordered_raw = sorted(
        candidates_map.values(),
        key=lambda c: (c["maamar_id"], c["seg_index"], c["char_start"]),
    )
    ordered: list[JsonObject] = []
    for c in ordered_raw:
        if (c["maamar_id"], c["seg_index"], c["char_start"], c["char_end"], c["original_he"]) in curated_spans:
            skipped_curated += 1
            continue
        ordered.append(c)

    crops_written = 0
    crops_dir = run_dir / "typo_crops"
    for idx, c in enumerate(ordered, 1):
        c["tid"] = f"typo-{idx:04d}"
        ck = (c["maamar_id"], c["seg_index"], c["char_start"], c["char_end"])
        if eff_pages_dir is not None and ck in ocr_idx_by_key and ocr_words:
            crop_out = crops_dir / f"{c['tid']}.png"
            written_p = osw.extract_cropped_line_image(ocr_words, ocr_idx_by_key[ck], eff_pages_dir, crop_out)
            if written_p is not None:
                c["signals"]["ocr_crop_path"] = str(written_p.relative_to(run_dir)).replace("\\", "/")
                crops_written += 1

    scoped_mids = sorted(doc["maamar_id"] for _sp, doc in target_shards)
    atomic_write_json(
        run_dir / "typo_candidates.json",
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "scoped_maamar_ids": scoped_mids,
            "channel_counts": dict(chan_counts),
            "skipped_curated": skipped_curated,
            "crops_written": crops_written,
            "total_candidates": len(ordered),
            "candidates": ordered,
        },
        indent=2,
    )

    batches = (
        pack_batches(
            ordered,
            target_bytes=41_500,
            max_bytes=44_800,
            hard_cap_bytes=46_080,
            max_items=36,
            min_tail_items=3,
        )
        if ordered
        else []
    )
    for b_idx, batch in enumerate(batches, 1):
        bp = triage_dir / f"tbatch_{b_idx:02d}.json"
        atomic_write_json(bp, batch, indent=None)

    summary = {
        "scoped_maamar_ids": scoped_mids,
        "skipped_curated": skipped_curated,
        "crops_written": crops_written,
        "total_candidates": len(ordered),
        "channel_counts": dict(chan_counts),
        "batch_count": len(batches),
    }
    print(
        f"[Scan] Scoped={len(scoped_mids)} shards; total candidates={len(ordered)} "
        f"(skipped_curated={skipped_curated}) across {len(batches)} triage batches. Channels: {dict(chan_counts)}"
    )
    return summary


def prepare_blind_batches(
    run_dir: Path,
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
    shards_override: list[tuple[Path, JsonObject]] | None = None,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    learning_path: Path | None = None,
) -> JsonObject:
    """Strip triage metadata, inject clean-word Canary Decoys, and emit blind verifier batches."""
    cand_path = resolve_typo_candidates_path(run_dir)
    cand_doc = json.loads(cand_path.read_text(encoding="utf-8"))
    cands = cand_doc.get("candidates", [])
    cand_by_tid = {c["tid"]: c for c in cands}

    triage_dir = resolve_typo_triage_authored_dir(run_dir)
    verdicts_map = (
        load_typed_verdicts_map(triage_dir, TypoTriageVerdict, pattern="tverdict_*.json", id_attr="tid")
        if cands
        else {}
    )

    gate(
        len(verdicts_map) == len(cands) and all(tid in verdicts_map for tid in cand_by_tid),
        "typo_prepare_blind",
        "incomplete_triage_verdicts",
        f"Missing triage verdicts: {len(verdicts_map)}/{len(cands)} covered in {triage_dir}",
    )

    target_shards, all_shards_list = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    shard_by_mid = {doc["maamar_id"]: doc for _sp, doc in all_shards_list}

    real_items: list[JsonObject] = []
    nikud_fixes: list[JsonObject] = []
    flagged_keys: set[tuple[str, int, int, int]] = set()

    for tid, c in cand_by_tid.items():
        flagged_keys.add((c["maamar_id"], c["seg_index"], c["char_start"], c["char_end"]))
        tv = verdicts_map[tid]
        dec = tv.decision
        if dec == "confirmed_typo":
            doc = shard_by_mid[c["maamar_id"]]
            seg = next(s for s in doc["segments"] if s["seg_index"] == c["seg_index"])
            raw = seg["source_raw"]
            ctx_wide = extract_context_window(raw, c["char_start"], c["char_end"], radius_words=24)
            blind_entry: JsonObject = {
                "is_canary": False,
                "tid": tid,
                "maamar_id": c["maamar_id"],
                "seg_index": c["seg_index"],
                "char_start": c["char_start"],
                "char_end": c["char_end"],
                "tok_idx": c["tok_idx"],
                "original_he": c["original_he"],
                "proposed_he": tv.suggested_he,
                "proposed_kind": tv.kind,
                "proposed_note_he": tv.note_he,
                "proposed_nikud": tv.suggested_nikud or None,
                "channels": c.get("channels", []),
                "context_raw": ctx_wide,
            }
            if c.get("signals", {}).get("overlapping_citation_excerpt"):
                blind_entry["citation_ref_he"] = c["signals"].get("overlapping_citation_ref", "")
                blind_entry["citation_excerpt_he"] = c["signals"]["overlapping_citation_excerpt"]
            real_items.append(blind_entry)
        elif dec == "nikud_only":
            nikud_fixes.append(
                {
                    "tid": tid,
                    "maamar_id": c["maamar_id"],
                    "seg_index": c["seg_index"],
                    "char_start": c["char_start"],
                    "char_end": c["char_end"],
                    "tok_idx": c["tok_idx"],
                    "original_he": c["original_he"],
                    "fixed_nikud": tv.fixed_nikud,
                    "note_he": tv.note_he,
                }
            )

    atomic_write_json(run_dir / "typo_nikud_fixes_proposed.json", {"items": nikud_fixes}, indent=2)

    blind_dir = run_dir / "typo_blind_batches"
    blind_dir.mkdir(parents=True, exist_ok=True)
    for old_b in blind_dir.glob("tbbatch_*.json"):
        old_b.unlink()

    if not real_items:
        seed = derive_run_seed(run_dir.name, "typo_blind")
        atomic_write_json(
            run_dir / "typo_blind_key.json",
            {
                "seed": seed,
                "real_count": 0,
                "canary_count": 0,
                "nikud_only_count": len(nikud_fixes),
                "items": [],
            },
            indent=2,
        )
        print(f"[PrepareBlind] Real=0, Canaries=0, NikudOnly={len(nikud_fixes)}, Batches=0")
        return {
            "real_count": 0,
            "canary_count": 0,
            "nikud_only_count": len(nikud_fixes),
            "batch_count": 0,
        }

    # Build clean-word Canary Decoys with edit-distance-1 distractor replacements
    needed_canaries = max(cfg.min_canaries, math.ceil(len(real_items) * cfg.canary_ratio))
    all_vocab: Counter[str] = Counter()
    for _sp, doc in all_shards_list:
        for seg in doc.get("segments", []):
            for w in re.findall(r"[\u05D0-\u05EA]+", seg.get("source_raw", "")):
                all_vocab[w] += 1

    def _collect_clean_pool(
        source_shards: list[tuple[Path, JsonObject]], min_freq: int, allow_multi_per_seg: bool = False
    ) -> list[JsonObject]:
        pool: list[JsonObject] = []
        seen_spans: set[tuple[str, int, int, int]] = set()
        for _sp, doc in source_shards:
            mid = doc["maamar_id"]
            for seg in doc.get("segments", []):
                s_idx = seg["seg_index"]
                if seg.get("discourse_role") == "year_header":
                    continue
                raw = seg.get("source_raw", "")
                for ws_s, ws_e, _rtok in [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]:
                    ts, te, orig = trim_token_span(raw, ws_s, ws_e)
                    if not PLAIN_HEB_RE.match(orig) or len(orig) < 4:
                        continue
                    span_k = (mid, s_idx, ts, te)
                    if span_k in flagged_keys or span_k in seen_spans:
                        continue
                    if all_vocab[orig] < min_freq:
                        continue
                    distractors = [
                        nb["word"]
                        for nb in generate_edit1_neighbors(orig, all_vocab, {}, min_sm=2, min_classical=10**9)
                        if nb["edit_kind"] == "sub" and nb["word"] != orig
                    ]
                    if not distractors:
                        continue
                    seen_spans.add(span_k)
                    pool.append(
                        {
                            "maamar_id": mid,
                            "seg_index": s_idx,
                            "char_start": ts,
                            "char_end": te,
                            "original_he": orig,
                            "proposed_he": distractors[0],
                            "context_raw": extract_context_window(raw, ts, te, radius_words=24),
                        }
                    )
                    if not allow_multi_per_seg:
                        break
        return pool

    clean_pool = _collect_clean_pool(target_shards, min_freq=8, allow_multi_per_seg=False)
    if len(clean_pool) < needed_canaries:
        clean_pool = _collect_clean_pool(target_shards, min_freq=2, allow_multi_per_seg=True)
    if len(clean_pool) < needed_canaries and len(all_shards_list) > len(target_shards):
        clean_pool = _collect_clean_pool(all_shards_list, min_freq=8, allow_multi_per_seg=False)

    if real_items:
        gate(
            bool(clean_pool),
            "typo_blind",
            "empty_canary_pool",
            f"Cannot build blind batches for {len(real_items)} real item(s): clean canary pool is empty",
        )

    def _sample_canaries(rng: Any, count: int) -> list[JsonObject]:
        if not clean_pool:
            return []
        k = min(count, len(clean_pool))
        picked = rng.sample(clean_pool, k)
        out_c: list[JsonObject] = []
        for idx_c, p in enumerate(picked, 1):
            out_c.append(
                {
                    "is_canary": True,
                    "tid": f"canary-{idx_c:02d}",
                    "maamar_id": p["maamar_id"],
                    "seg_index": p["seg_index"],
                    "char_start": p["char_start"],
                    "char_end": p["char_end"],
                    "original_he": p["original_he"],
                    "proposed_he": p["proposed_he"],
                    "context_raw": p["context_raw"],
                }
            )
        return out_c

    combined, seed = inject_canary_decoys(
        real_items,
        _sample_canaries,
        run_id=run_dir.name,
        stage="typo_blind",
        ratio=cfg.canary_ratio,
        min_decoys=cfg.min_canaries,
    )

    key_entries: list[JsonObject] = []
    public_items: list[JsonObject] = []
    for idx, item in enumerate(combined, 1):
        bid = f"tb-{idx:04d}"
        key_entries.append({**item, "bid": bid})
        pub: JsonObject = {
            "bid": bid,
            "maamar_id": item["maamar_id"],
            "seg_index": item["seg_index"],
            "original_he": item["original_he"],
            "proposed_he": item["proposed_he"],
            "context_raw": item["context_raw"],
        }
        if item.get("citation_excerpt_he"):
            pub["citation_ref_he"] = item.get("citation_ref_he", "")
            pub["citation_excerpt_he"] = item["citation_excerpt_he"]
        public_items.append(pub)

    atomic_write_json(
        run_dir / "typo_blind_key.json",
        {
            "seed": seed,
            "real_count": len(real_items),
            "canary_count": sum(1 for x in key_entries if x["is_canary"]),
            "nikud_only_count": len(nikud_fixes),
            "items": key_entries,
        },
        indent=2,
    )

    batches = pack_batches(
        public_items,
        target_bytes=41_500,
        max_bytes=44_800,
        hard_cap_bytes=46_080,
        max_items=30,
        min_tail_items=3,
    )
    for b_idx, batch in enumerate(batches, 1):
        atomic_write_json(blind_dir / f"tbbatch_{b_idx:02d}.json", batch, indent=None)

    print(
        f"[PrepareBlind] Real={len(real_items)}, Canaries={sum(1 for x in key_entries if x['is_canary'])}, "
        f"NikudOnly={len(nikud_fixes)}, Batches={len(batches)}"
    )
    return {
        "real_count": len(real_items),
        "canary_count": sum(1 for x in key_entries if x["is_canary"]),
        "nikud_only_count": len(nikud_fixes),
        "batch_count": len(batches),
    }


def _build_corpus_pointed_lookup(shards: list[tuple[Path, JsonObject]]) -> dict[str, str]:
    """Build unpointed_core -> most frequent valid pointed form from corpus source_nikud."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for _sp, doc in shards:
        for seg in doc.get("segments", []):
            for ntok in seg.get("source_nikud", "").split():
                _, core, _ = strip_outer_punct(ntok)
                if not na.has_vowel(core) or _has_double_vowel(core):
                    continue
                plain = strip_diacritics(core)
                counts[plain][core] += 1
    return {plain: cnt.most_common(1)[0][0] for plain, cnt in counts.items()}


def _lookup_sqlite_pointed(word: str, cur: sqlite3.Cursor) -> str | None:
    """Search pointed SQLite segments (Tanach/Midrash/Siddur) for a clean pointed spelling of `word`."""
    rows: list[tuple[Any, ...]] = []
    if re.fullmatch(r"[\u05D0-\u05EA]{2,}", word):
        try:
            rows = cur.execute(
                """SELECT s.he_text FROM segments_fts f
                   JOIN segments s ON s.rowid = f.rowid
                   WHERE f.he_consonants MATCH ? AND s.he_text != s.he_consonants LIMIT 40""",
                (f'"{word}"',),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
    if not rows:
        return None
    hits: Counter[str] = Counter()
    for (htxt,) in rows:
        for tok in clean_html(htxt or "").split():
            _, core, _ = strip_outer_punct(tok)
            cleaned = na.CANTILLATION_AND_META_RE.sub("", core)
            if strip_diacritics(cleaned) == word and na.has_vowel(cleaned) and not _has_double_vowel(cleaned):
                hits[cleaned] += 1
    return hits.most_common(1)[0][0] if hits else None


def _vocalize_phrase_via_dicta(phrase_he: str) -> str | None:
    """Optionally call Dicta Nakdan on a short corrected phrase and project back onto `phrase_he`."""
    for ep in na.DICTA_ENDPOINTS:
        res = http_post_json(
            ep,
            {
                "task": "nakdan",
                "genre": "rabbinic",
                "data": phrase_he,
                "addmorph": False,
                "keepqq": True,
                "keepktivmale": True,
                "keepmetagim": False,
            },
            headers={"Content-Type": "application/json", "User-Agent": "ShemMiShmuel/1.0"},
            max_retries=2,
            timeout=20.0,
        )
        if not res.ok or not isinstance(res.data, list):
            continue
        pointed_raw = "".join(
            na.clean_dicta_option(it["options"][0])
            if (not it.get("sep") and it.get("options"))
            else str(it.get("word", ""))
            for it in res.data
            if isinstance(it, dict)
        )
        words_raw = phrase_he.split()
        words_p = pointed_raw.split()
        if len(words_raw) != len(words_p):
            continue
        projected: list[str] = []
        for rw, pw in zip(words_raw, words_p, strict=True):
            pr = na.project_nikud_onto_raw(rw, pw)
            if not pr or not na.has_vowel(pr) or _has_double_vowel(pr):
                projected = []
                break
            projected.append(pr)
        if projected:
            return " ".join(projected)
    return None


def _reconstruct_segment_nikud(raw: str, tok_spans: list[tuple[int, int, str]], choices: list[str]) -> str:
    parts: list[str] = []
    pos = 0
    for (rs, re_end, _), pt in zip(tok_spans, choices, strict=True):
        parts.append(raw[pos:rs])
        parts.append(pt)
        pos = re_end
    parts.append(raw[pos:])
    out = "".join(parts)
    gate(
        na.strip_nikud(out) == na.strip_nikud(raw),
        "typo_apply",
        "consonant_invariant_failed",
        f"Consonant drift while applying nikud fixes: {raw[:60]!r}",
    )
    return out


def apply_verified_typos_and_nikud(
    run_dir: Path,
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
    shards_override: list[tuple[Path, JsonObject]] | None = None,
    sqlite_path: Path | None = None,
    typo_overrides_path: Path | None = None,
    contextual_overrides_path: Path | None = None,
    manifest_path: Path | None = None,
    audit_log_path: Path | None = None,
    extra_nikud_fixes: list[JsonObject] | None = None,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    learning_path: Path | None = None,
) -> JsonObject:
    """Enforce Canary gate, write persistent overrides, and update scoped shards with verified typos & nikud fixes."""
    eff_sqlite_path = SQLITE_PATH if sqlite_path is None else sqlite_path
    eff_typo_overrides_path = TYPO_OVERRIDES_PATH if typo_overrides_path is None else typo_overrides_path
    eff_contextual_overrides_path = (
        CONTEXTUAL_OVERRIDES_PATH if contextual_overrides_path is None else contextual_overrides_path
    )
    eff_manifest_path = MANIFEST_PATH if manifest_path is None else manifest_path
    eff_audit_log_path = TYPO_AUDIT_LOG_PATH if audit_log_path is None else audit_log_path
    key_doc = json.loads((run_dir / "typo_blind_key.json").read_text(encoding="utf-8"))
    key_items = key_doc.get("items", [])

    if key_items:
        verdicts_map = load_typed_verdicts_map(
            resolve_typo_blind_verdicts_dir(run_dir), TypoBlindVerdict, pattern="tbverdict_*.json"
        )
        gate(
            len(verdicts_map) == len(key_items) and all(it["bid"] in verdicts_map for it in key_items),
            "typo_blind",
            "incomplete_blind_verdicts",
            f"Missing blind verdicts: {len(verdicts_map)}/{len(key_items)}",
        )
        total_decoys = sum(1 for it in key_items if it.get("is_canary"))
        real_in_key = len(key_items) - total_decoys
        false_accepts = sum(
            1 for it in key_items if it.get("is_canary") and verdicts_map[it["bid"]].is_canary_false_accept
        )
        canary_rate = enforce_canary_gate(
            total_decoys,
            false_accepts,
            max_rate=cfg.canary_max_false_accept_rate,
            min_decoys=(1 if real_in_key > 0 else 0),
            stage="typo_blind",
        )
    else:
        verdicts_map = {}
        total_decoys = 0
        false_accepts = 0
        canary_rate = 0.0

    # Load nikud_only fixes (from triage + optional extra list) before computing target scope
    nikud_prop_path = resolve_typo_nikud_proposed_path(run_dir)
    nikud_items = (
        list(json.loads(nikud_prop_path.read_text(encoding="utf-8")).get("items", []))
        if nikud_prop_path.exists()
        else []
    )
    extra_path = resolve_typo_nikud_extra_path(run_dir)
    if extra_path.exists():
        nikud_items.extend(json.loads(extra_path.read_text(encoding="utf-8")).get("items", []))
    if extra_nikud_fixes:
        nikud_items.extend(extra_nikud_fixes)

    target_shards, all_shards_list = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    scoped_mids: set[str] = {doc["maamar_id"] for _sp, doc in target_shards}
    if not sections and not maamar_ids and not all_shards:
        cand_path = resolve_typo_candidates_path(run_dir)
        if cand_path.exists():
            cand_meta = json.loads(cand_path.read_text(encoding="utf-8"))
            for cmid in cand_meta.get("scoped_maamar_ids") or []:
                scoped_mids.add(str(cmid))
        for it in key_items:
            if not it.get("is_canary") and it.get("maamar_id"):
                scoped_mids.add(str(it["maamar_id"]))
        for nf in nikud_items:
            if nf.get("maamar_id"):
                scoped_mids.add(str(nf["maamar_id"]))

    shard_map = {doc["maamar_id"]: (sp, doc) for sp, doc in all_shards_list if doc["maamar_id"] in scoped_mids}
    pointed_lookup = _build_corpus_pointed_lookup(all_shards_list)

    use_sqlite_db = (shards_override is None or eff_sqlite_path != SQLITE_PATH) and eff_sqlite_path.exists()
    ctx_apply_sql = open_sqlite(eff_sqlite_path, readonly=True) if use_sqlite_db else nullcontext(None)
    accepted_by_seg: dict[tuple[str, int], list[JsonObject]] = defaultdict(list)
    kind_counts: Counter[str] = Counter()
    rejected_real = 0

    with ctx_apply_sql as sqlite_conn:
        sqlite_cur = sqlite_conn.cursor() if sqlite_conn is not None else None

        def _resolve_suggested_nikud(sugg_he: str, proposed_nk: str | None, orig_he: str = "") -> str | None:
            allow_final_mappiq = strip_diacritics(orig_he).endswith("הה")
            if proposed_nk and na.has_vowel(proposed_nk) and strip_diacritics(proposed_nk) == strip_diacritics(sugg_he):
                cleaned_p = na.CANTILLATION_AND_META_RE.sub("", proposed_nk)
                if not _has_double_vowel(cleaned_p) and strip_diacritics(cleaned_p) == strip_diacritics(sugg_he):
                    return cleaned_p
            parts = sugg_he.split()
            resolved_parts: list[str] = []
            for pw in parts:
                p_cand = pointed_lookup.get(pw)
                if not p_cand and sqlite_cur is not None:
                    p_cand = _lookup_sqlite_pointed(pw, sqlite_cur)
                if p_cand and p_cand.endswith("הּ") and not allow_final_mappiq and pw not in ("לה", "בה"):
                    p_cand = p_cand[:-1]
                if not p_cand or strip_diacritics(p_cand) != pw or _has_double_vowel(p_cand):
                    resolved_parts = []
                    break
                resolved_parts.append(p_cand)
            if resolved_parts:
                return " ".join(resolved_parts)
            return _vocalize_phrase_via_dicta(sugg_he)

        def _detection_source(channels: list[str]) -> str:
            schema_single = {
                "sefaria_berel",
                "sefaria_api_diff",
                "corpus_hapax",
                "citation_compare",
                "dittography",
                "sm_collocation",
                "mlm_logodds",
                "ocr_witness",
                "ocr_lattice",
            }
            if len(channels) >= 2:
                return "hybrid_verified"
            ch = channels[0] if channels else "sefaria_berel"
            if ch in schema_single:
                return ch
            return "hybrid_verified"

        for it in key_items:
            if it.get("is_canary"):
                continue
            v = verdicts_map[it["bid"]]
            if not v.is_accepted:
                rejected_real += 1
                continue
            mid = it["maamar_id"]
            s_idx = int(it["seg_index"])
            sugg_he = (v.suggested_he or it["proposed_he"]).strip()
            kind = (v.kind or it["proposed_kind"]).strip()
            note_he = (v.note_he or it["proposed_note_he"]).strip()
            ts, te = int(it["char_start"]), int(it["char_end"])
            orig_he = it["original_he"]

            tp_obj: JsonObject = {
                "char_start": ts,
                "char_end": te,
                "original_he": orig_he,
                "suggested_he": sugg_he,
                "kind": kind,
                "note_he": note_he,
                "detection_source": _detection_source(it.get("channels", [])),
            }
            sugg_nk = _resolve_suggested_nikud(sugg_he, it.get("proposed_nikud"), orig_he=orig_he)
            if sugg_nk:
                tp_obj["suggested_nikud"] = sugg_nk
            accepted_by_seg[(mid, s_idx)].append(tp_obj)
            kind_counts[kind] += 1

    # Load existing persistent typo overrides if present (failing loudly if corrupt), then upsert newly verified ones
    curated_by_seg = load_typo_overrides(eff_typo_overrides_path)
    persisted_typos: dict[str, JsonObject] = {}
    if eff_typo_overrides_path.exists():
        old_t = json.loads(eff_typo_overrides_path.read_text(encoding="utf-8"))
        persisted_typos = dict(old_t.get("overrides", {}))

    applied_typos = 0
    dirty_mids: set[str] = set()

    # Validate newly accepted typos, upsert into persistent overrides, and apply to scoped shards
    for (mid, s_idx), tp_list in accepted_by_seg.items():
        if mid not in shard_map:
            continue
        _sp, doc = shard_map[mid]
        seg = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        raw = seg["source_raw"]
        replace_edits = [
            pe for pe in (seg.get("editorial") or {}).get("punct_edits", []) if (pe.get("replace_len") or 0) > 0
        ]
        tp_sorted = sorted(tp_list, key=lambda x: (x["char_start"], x["char_end"]))
        prev_end = 0
        for tp in tp_sorted:
            ts, te = tp["char_start"], tp["char_end"]
            gate(
                ts >= prev_end and 0 <= ts < te <= len(raw) and raw[ts:te] == tp["original_he"],
                "typo_apply",
                "invalid_typo_span",
                f"Invalid/overlapping typo span [{ts}:{te}] in {mid} seg {s_idx}",
            )
            gate(
                strip_diacritics(tp["suggested_he"]) != strip_diacritics(tp["original_he"]),
                "typo_apply",
                "noop_typo",
                f"Typo suggestion identical to original consonants in {mid} seg {s_idx}: {tp['original_he']!r}",
            )
            gate(
                not DIACRITICS_RE.search(tp["suggested_he"]) and bool(HEBREW_LETTER_RE.search(tp["suggested_he"])),
                "typo_apply",
                "invalid_suggested_he",
                f"suggested_he must be unpointed Hebrew in {mid} seg {s_idx}: {tp['suggested_he']!r}",
            )
            gate(
                4 <= len(tp["note_he"]) <= 200 and not DIACRITICS_RE.search(tp["note_he"]),
                "typo_apply",
                "invalid_note_he",
                f"note_he must be 4..200 chars of unpointed Hebrew in {mid} seg {s_idx}: {tp['note_he']!r}",
            )
            existing_for_seg = curated_by_seg.get((mid, s_idx), [])
            for ex_tp in existing_for_seg:
                exs, exe = int(ex_tp.get("char_start", -1)), int(ex_tp.get("char_end", -1))
                if (exs, exe) != (ts, te) and max(ts, exs) < min(te, exe):
                    gate(
                        False,
                        "typo_apply",
                        "cross_run_typo_overlap",
                        f"Typo [{ts}:{te}] overlaps persisted override [{exs}:{exe}] in {mid} seg {s_idx}",
                    )
            for pe in replace_edits:
                rp, rlen = pe["raw_pos"], pe["replace_len"]
                gate(
                    rp + rlen <= ts or rp >= te,
                    "typo_apply",
                    "punct_collision",
                    f"Typo [{ts}:{te}] collides with replace_len>0 punct_edit [{rp}:{rp + rlen}] in {mid} seg {s_idx}",
                )
            prev_end = te
            ov_key = f"{mid}:{s_idx}:{ts}:{te}:{tp['original_he']}"
            persisted_typos[ov_key] = tp
            curated_by_seg[(mid, s_idx)] = [
                c for c in existing_for_seg if (int(c.get("char_start", -1)), int(c.get("char_end", -1))) != (ts, te)
            ] + [tp]
            applied_typos += 1

    # Replay merged curated + newly verified typos only on scoped shards (never wiping out-of-scope shards)
    for mid, (_sp, doc) in shard_map.items():
        before_typos = [list(seg.get("typos", [])) for seg in doc.get("segments", [])]
        apply_persisted_typo_overrides_to_shard(doc, curated_by_seg)
        after_typos = [list(seg.get("typos", [])) for seg in doc.get("segments", [])]
        if after_typos != before_typos:
            dirty_mids.add(mid)

    ctx_ov_data = load_contextual_nikud_overrides(eff_contextual_overrides_path)

    applied_nikud_fixes = 0
    for nf in nikud_items:
        mid = nf["maamar_id"]
        if mid not in shard_map:
            continue
        _sp, doc = shard_map[mid]
        s_idx = int(nf["seg_index"])
        seg = next((s for s in doc["segments"] if s["seg_index"] == s_idx), None)
        if not seg:
            continue
        raw = seg["source_raw"]
        nk = seg["source_nikud"]
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
        nk_words = nk.split()
        if len(tok_spans) != len(nk_words):
            continue

        t_idx = nf.get("tok_idx")
        if t_idx is None:
            cs, ce = int(nf["char_start"]), int(nf["char_end"])
            for idx_w, (ws_s, ws_e, _) in enumerate(tok_spans):
                if ws_s <= cs and ce <= ws_e:
                    t_idx = idx_w
                    break
        if t_idx is None or not (0 <= t_idx < len(tok_spans)):
            continue

        orig_rtok = tok_spans[t_idx][2]
        lead, core, trail = strip_outer_punct(orig_rtok)
        fixed_core = str(nf["fixed_nikud"]).strip()
        # Allow passing either bare core or full token matching orig_rtok
        if strip_diacritics(fixed_core) == strip_diacritics(orig_rtok):
            new_tok = fixed_core
        elif strip_diacritics(fixed_core) == strip_diacritics(core):
            new_tok = f"{lead}{fixed_core}{trail}"
        else:
            gate(
                False,
                "typo_apply",
                "nikud_fix_consonant_drift",
                f"nikud_only fix {fixed_core!r} drifted from {orig_rtok!r} in {mid}:{s_idx}",
            )
            continue

        gate(
            na.has_vowel(new_tok)
            and not _has_double_vowel(new_tok)
            and strip_diacritics(new_tok) == strip_diacritics(orig_rtok),
            "typo_apply",
            "invalid_nikud_fix",
            f"Invalid fixed_nikud {new_tok!r} for {orig_rtok!r} in {mid}:{s_idx}",
        )
        if nk_words[t_idx] != new_tok:
            nk_words[t_idx] = new_tok
            seg["source_nikud"] = _reconstruct_segment_nikud(raw, tok_spans, nk_words)
            applied_nikud_fixes += 1
            dirty_mids.add(mid)
        ckey = f"{mid}:{s_idx}:{t_idx}:{strip_diacritics(orig_rtok)}"
        ctx_ov_data[ckey] = new_tok

    # Persist changed scoped shards atomically
    modified_shards = 0
    for mid in sorted(dirty_mids):
        sp, doc = shard_map[mid]
        atomic_write_json(sp, doc)
        modified_shards += 1

    atomic_write_json(
        eff_typo_overrides_path,
        {
            "schema_version": "1.0.0",
            "description": 'Curated diplomatic print/OCR typo annotations (צ"ל) verified across Shem MiShmuel.',
            "overrides": dict(sorted(persisted_typos.items())),
        },
    )
    atomic_write_json(
        eff_contextual_overrides_path,
        {
            "schema_version": "1.0.0",
            "description": "Context-specific Layer 4 homograph resolutions keyed by maamar:seg:tok:cons (0 LLM tokens on future passes).",
            "overrides": dict(sorted(ctx_ov_data.items())),
        },
    )

    if eff_manifest_path.exists():
        m_doc = json.loads(eff_manifest_path.read_text(encoding="utf-8"))
        m_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(eff_manifest_path, m_doc)

    # Record verified triage + blind outcomes strictly AFTER Canary gate passed
    learning_updates: JsonObject = {}
    eff_lrn_path = resolve_learning_path(run_dir, learning_path=learning_path, repo_root=ROOT)
    if eff_lrn_path is not None:
        cand_path_lrn = resolve_typo_candidates_path(run_dir)
        triage_dir_lrn = resolve_typo_triage_authored_dir(run_dir)
        cands_lrn = (
            json.loads(cand_path_lrn.read_text(encoding="utf-8")).get("candidates", [])
            if cand_path_lrn.exists()
            else []
        )
        tverdicts_lrn = (
            load_typed_verdicts_map(triage_dir_lrn, TypoTriageVerdict, pattern="tverdict_*.json", id_attr="tid")
            if (cands_lrn and triage_dir_lrn.is_dir())
            else {}
        )
        if (total_decoys > 0 and cands_lrn and tverdicts_lrn) or applied_nikud_fixes > 0:

            def _apply_typo_and_nikud_learning(lstore: AdaptiveLearningStore) -> JsonObject:
                out_lu: JsonObject = {}
                if total_decoys > 0 and cands_lrn and tverdicts_lrn:
                    out_lu = record_typo_run_feedback(
                        lstore,
                        run_dir.name,
                        candidates=cands_lrn,
                        triage_verdicts=tverdicts_lrn,
                        blind_key_items=key_items,
                        blind_verdicts=verdicts_map,
                        protected_geresh=_GERESH_TYPO_WATCHLIST,
                    )
                if applied_nikud_fixes > 0:
                    out_lu["nikud_bigram_sync"] = sync_contextual_overrides_to_learning(
                        eff_contextual_overrides_path,
                        SHARDS_DIR,
                        lstore,
                        run_id=f"typo_nikud:{run_dir.name}",
                    )
                return out_lu

            learning_updates = AdaptiveLearningStore.locked_update(eff_lrn_path, _apply_typo_and_nikud_learning)

    summary = {
        "run_dir": str(run_dir.relative_to(ROOT)) if run_dir.is_relative_to(ROOT) else str(run_dir),
        "applied_at": datetime.now(timezone.utc).isoformat(),
        "scoped_maamar_ids": sorted(shard_map.keys()),
        "canary_total": total_decoys,
        "canary_false_accepts": false_accepts,
        "canary_false_accept_rate": round(canary_rate, 6),
        "accepted_typos": applied_typos,
        "rejected_real_candidates": rejected_real,
        "typos_by_kind": dict(sorted(kind_counts.items())),
        "applied_nikud_fixes": applied_nikud_fixes,
        "shards_written": modified_shards,
        **({"learning_updates": learning_updates} if learning_updates else {}),
    }
    atomic_write_json(run_dir / "typo_apply_summary.json", summary, indent=2)
    atomic_write_json(eff_audit_log_path, summary, indent=2)
    print(
        f"[Apply] Applied {applied_typos} verified typos ({dict(kind_counts)}) + {applied_nikud_fixes} nikud fixes; "
        f"Canary {false_accepts}/{total_decoys} ({canary_rate:.2%}); rejected {rejected_real} non-typos."
    )
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Multi-channel Rabbinic print typo detector & diplomatic annotation pipeline"
    )
    ap.add_argument(
        "--download-model",
        action="store_true",
        help="Download Sefaria/BEREL_3.0-hebrew-error-detector and Sefaria/BERURIA into HF cache",
    )
    ap.add_argument(
        "--fetch-sefaria-live", action="store_true", help="Fetch live Sefaria section text(s) into --run-dir"
    )
    ap.add_argument(
        "--scan",
        action="store_true",
        help="Run all 10 offline/ML typo channels on scoped shards and emit triage batches",
    )
    ap.add_argument(
        "--prepare-blind", action="store_true", help="Strip rationale, inject Canary Decoys, emit blind batches"
    )
    ap.add_argument(
        "--apply", action="store_true", help="Verify Canary gate and apply blind-accepted typos + nikud fixes"
    )
    ap.add_argument(
        "--section", action="append", default=None, help="Repeatable target section filter (e.g. miketz, chanukah)"
    )
    ap.add_argument("--maamar-ids", default=None, help="Comma-separated maamar_id list to scope scan/apply")
    ap.add_argument(
        "--all-shards",
        action="store_true",
        help="Override run-dir auto-scoping and scan/apply across all shards in data/",
    )
    ap.add_argument(
        "--witness-dir",
        type=Path,
        default=None,
        help="Directory of independent .txt/.json/.pdf witness texts for --scan",
    )
    ap.add_argument(
        "--ocr-dir",
        type=Path,
        default=None,
        help="Directory of raw ALTO/hOCR/Vision/Tesseract-choice OCR files for --scan",
    )
    ap.add_argument(
        "--page-images-dir", type=Path, default=None, help="Directory of scanned page images for OCR line cropping"
    )
    ap.add_argument(
        "--run-dir",
        type=Path,
        help="Run directory (required for --fetch-sefaria-live, --scan, --prepare-blind, --apply)",
    )
    args = ap.parse_args()

    if args.download_model:
        rc_b = download_berel_model()
        rc_m = download_mlm_model()
        return 0 if (rc_b == 0 and rc_m == 0) else 1

    if args.fetch_sefaria_live or args.scan or args.prepare_blind or args.apply:
        if args.run_dir is None:
            ap.error("--run-dir is required for --fetch-sefaria-live, --scan, --prepare-blind, and --apply")

    mids_list = [x.strip() for x in args.maamar_ids.split(",") if x.strip()] if args.maamar_ids else None
    secs_list = list(args.section) if args.section else None

    if args.fetch_sefaria_live:
        return cmd_fetch_sefaria_live(
            args.run_dir,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
        )
    if args.scan:
        scan_corpus_candidates(
            args.run_dir,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
            witness_dir=args.witness_dir,
            ocr_dir=args.ocr_dir,
            page_images_dir=args.page_images_dir,
        )
        return 0
    if args.prepare_blind:
        prepare_blind_batches(
            args.run_dir,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
        )
        return 0
    if args.apply:
        apply_verified_typos_and_nikud(
            args.run_dir,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
        )
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
