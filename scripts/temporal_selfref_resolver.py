#!/usr/bin/env python3
"""
Temporal & Chronological Self-Reference Resolver Across All 68 Sections of Shem MiShmuel.

Pure Python stdlib (CI / sandbox safe). Identifies explicit and relative author temporal cues:
  - Explicit Parsha/Moed references ("כבר אמרנו בפ' נח", "כמ\"ש בר\"ה", "בפ' כי תצא")
  - Relative weekly Parsha & Yom Tov sequence ("בשבת העבר", "בפרשה הקודמת")
  - Consecutive night/day/shabbat discourse order ("ליל א'", "במאמרים הקודמים", "אתמול")
  - Cross-year section callbacks ("בשנה שעברה", "אשתקד", "בכל שנה")
  - Generic self-references ("כבר בארנו", "כמו שאמרנו לעיל") scored by rare-IDF stem overlap
    across prior chronological units.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm
import functools
from smlib.adaptive_learning import (
    get_cached_learning_store,
    AdaptiveLearningStore,
    resolve_learning_path,
)
from smlib.batching import derive_run_seed, pack_batches
from smlib.blind import (
    coerce_verdict,
    enforce_canary_gate,
    gate,
    load_typed_verdicts_map,
)
from smlib.catalog import (
    NODE_CATALOG,
    is_chronologically_prior_sm,
)
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import DIACRITICS_RE, strip_diacritics, trim_word_boundary
from smlib.adaptive_patterns import (
    load_compiled_adaptive_regex_from_disk,
    load_effective_pattern_set_from_disk,
    record_pattern_feedback,
)
from smlib.hebrew_norm import extract_conceptual_stems, is_valid_proclitic_prefix, norm_quotes
from smlib.io import (
    atomic_write_json,
    bump_sqlite_corpus_epoch,
    ensure_sefaria_indexes,
    open_sqlite,
    serialize_json_bytes,
)
from smlib.logging_utils import get_logger
from smlib.schemas import JsonObject, SelfRefBlindVerdict, SelfRefEntryDict

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
LOCAL_DB = ROOT / "local_db"
LOGS_DIR = LOCAL_DB / "logs"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
DEFAULT_OVERRIDES_PATH = LOCAL_DB / "selfref_overrides.json"
MAX_BATCH_BYTES = 41_500

log = get_logger("temporal_selfref_resolver")


@dataclass(frozen=True)
class SelfRefConfig:
    """Immutable configuration controlling self-reference retrieval, scoring, and batching."""

    top_k_candidates: int = 5
    min_prior_score: float = 0.52
    dense_weight: float = 0.50
    idf_weight: float = 0.45
    fts_weight: float = 0.30
    beit_abba_boost: float = 0.32
    shared_cit_boost: float = 0.25
    prior_same_year_bonus: float = 0.15
    prior_earlier_year_bonus: float = 0.12
    min_candidate_score: float = 0.36
    canary_every_n: int = 8
    max_author_batch_bytes: int = MAX_BATCH_BYTES
    max_blind_batch_bytes: int = MAX_BATCH_BYTES


DEFAULT_SELFREF_CONFIG = SelfRefConfig()

_NIKUD_RE = DIACRITICS_RE
_PUNCT_RE = re.compile(r"[^א-ת0-9\s]+")

# Chronological Yom Tov / Moed predecessor map spanning all 68 Shem MiShmuel sections
MOED_PREDECESSORS: dict[str, list[str]] = {
    "erev-rosh-hashanah": ["nitzavim", "vayeilech", "ki-savo"],
    "rosh-hashanah": ["erev-rosh-hashanah", "vayeilech", "nitzavim"],
    "shabbat-shuvah": ["rosh-hashanah", "erev-rosh-hashanah", "vayeilech", "haazinu"],
    "yom-kippur": ["shabbat-shuvah", "rosh-hashanah", "haazinu", "erev-rosh-hashanah"],
    "sukkot": ["yom-kippur", "shabbat-shuvah", "rosh-hashanah", "haazinu"],
    "shabbat-chol-hamoed-sukkot": ["sukkot", "yom-kippur", "shabbat-shuvah"],
    "hoshana-rabbah": ["sukkot", "shabbat-chol-hamoed-sukkot", "yom-kippur"],
    "shemini-atzeret": ["hoshana-rabbah", "sukkot", "shabbat-chol-hamoed-sukkot"],
    "chanukah": ["vayeshev", "vayishlach", "vayetzei"],
    "miketz": ["chanukah", "vayeshev"],
    "vayigash": ["miketz", "chanukah"],
    "purim": ["ki-sisa", "tetzaveh", "vayakhel", "terumah"],
    "pesach": ["tzav", "metzora", "shemini", "vayikra"],
    "shavuot": ["bamidbar", "bechukosai", "nasso"],
    "vayechi": ["vayigash", "miketz"],
    "devarim": ["masei", "matos"],
    "bereishis": ["vezos-haberachah", "shemini-atzeret", "sukkot"],
}

# Build Parsha sequence (Bereshit .. V'Zot HaBerachah) from NODE_CATALOG dynamically
_PARSHA_SEQUENCE: list[str] = [
    meta[0] for _name, meta in sorted(NODE_CATALOG.items(), key=lambda kv: kv[1][3]) if meta[2] == "parsha"
]
_PARSHA_PREV: dict[str, str] = {}
for _i, _sid in enumerate(_PARSHA_SEQUENCE):
    if _i > 0:
        _PARSHA_PREV[_sid] = _PARSHA_SEQUENCE[_i - 1]
    elif _PARSHA_SEQUENCE:
        _PARSHA_PREV[_sid] = _PARSHA_SEQUENCE[-1]

# Section alias map for explicit named references across ALL 68 sections
_SECTION_ALIAS_PAIRS: list[tuple[str, str]] = []
for _sid, _vid, _stype, _ord, _title_he, _aliases in NODE_CATALOG.values():
    clean_t = _NIKUD_RE.sub("", _title_he).replace("פרשת ", "").strip()
    if clean_t:
        _SECTION_ALIAS_PAIRS.append((clean_t, _sid))
    for _al in _aliases or []:
        ca = _NIKUD_RE.sub("", _al).strip()
        if len(ca) >= 2:
            _SECTION_ALIAS_PAIRS.append((ca, _sid))

# Additional classical Rabbinic abbreviations for Parshiyos & Moadim across the full calendar
_SECTION_ALIAS_PAIRS.extend(
    [
        ('ר"ה', "rosh-hashanah"),
        ("ראש השנה", "rosh-hashanah"),
        ('עיוה"כ', "yom-kippur"),
        ('יוה"כ', "yom-kippur"),
        ('יו"כ', "yom-kippur"),
        ("יום כפור", "yom-kippur"),
        ("יום הכיפורים", "yom-kippur"),
        ("שבת תשובה", "shabbat-shuvah"),
        ("שבת שובה", "shabbat-shuvah"),
        ('שמע"צ', "shemini-atzeret"),
        ('שמח"ת', "shemini-atzeret"),
        ('הו"ר', "hoshana-rabbah"),
        ("חג הסוכות", "sukkot"),
        ("חג המצות", "pesach"),
        ("ליל הסדר", "pesach"),
        ('שש"פ', "pesach"),
        ("שבת הגדול", "tzav"),
        ("שבועות", "shavuot"),
        ("מתן תורה", "shavuot"),
        ("פורים", "purim"),
        ("חנוכה", "chanukah"),
        ("חיי שרה", "chayei-sara"),
        ("לך לך", "lech-lecha"),
        ("ואתחנן", "vaeschanan"),
        ("ויקרא", "vayikra"),
        ("שמיני", "shemini"),
        ("אחרי מות", "acharei-mos"),
        ("בחקותי", "bechukosai"),
        ("בהעלותך", "behaalotecha"),
        ("שלח לך", "shelach"),
        ("שלח", "shelach"),
        ("כי תשא", "ki-sisa"),
        ("כי תצא", "ki-seitzei"),
        ("כי תבוא", "ki-savo"),
        ("נצבים", "nitzavim"),
        ("וזאת הברכה", "vezos-haberachah"),
    ]
)
_SECTION_ALIAS_PAIRS.sort(key=lambda kv: len(kv[0]), reverse=True)

_EXTERNAL_MENTION_GUARD_RE = re.compile(
    r"(?:ב?זוהר|ב?זוה[\"״]ק|ב?זה[\"״]ק|ב?תקה[\"״]ז|ב?מדרש(?:\s+רבה)?|ב?מד[\"״]ר|תנחומא|ילקוט|"
    r"רש[\"״]י|רמב[\"״]ן|רמב[\"״]ם|ספורנו|אור\s+החיים|תוס['׳]|ב?גמרא|ב?ש[\"״]ס|ירושלמי|"
    r"כלי\s+יקר|מהר[\"״]ל|אבני\s+נזר|שפת\s+אמת|בני\s+יששכר|פרי\s+צדיק|רשב[\"״]ם|"
    r"האריז[\"״]ל|האר[\"״]י(?:\s+ז[\"״]ל)?|של[\"״]ה|אלשיך)\s*(?:של|ד|ש)?\s*$"
)

_PREV_SHABBAT_RE = re.compile(
    r"(?<![א-ת])(?:ו|וכ|וש|וד|ומ)?(?:בשבת\s+העבר|בפרשה\s+הקודמת|בשבוע\s+העבר|בשבת\s+שלפני\s+זה|בסדרא\s+הקודמת|"
    r"בפ['׳]\s+הקודמת|שבת\s+שעברה|בש[\"״]ק(?:\s+העבר)?)(?![א-ת\"״'׳])"
)
_PRIOR_MAAMAR_RE = re.compile(
    r"(?<![א-ת])(?:"
    r"(?:ו|וכ|וש|וד|ומ)?(?:במאמרים?\s+הקודמים?|במאמר\s+הקודם|במאמר\s+הקדום|"
    r"בדיבורים?\s+הקודמים?|בדיבור\s+הקודם|בליל\s+ש[\"״]ק|בליל\s+[א-ח]['׳]|"
    r"ביום\s+הראשון|ביום\s+א['׳]|במאמר\s+הראשון)"
    r"|ו?(?:אתמול|אמש)"
    r")(?![א-ת\"״'׳])"
)
_PREV_YEAR_RE = re.compile(
    r"(?<![א-ת])(?:ו|וכ|וש|וד|ומ|מ|כ)?(?:אשתקד|בשנה\s+שעברה|בשנה\s+העברה|לשנה\s+שעברה|בשנים\s+(?:קדומות|הקודמות|קדמוניות|עברו)|בכל\s+שנה)(?![א-ת\"״'׳])"
)
_SELF_V_STEMS = (
    r"(?:ביארנו|בארנו|אמרנו|דיברנו|דברנו|פירשנו|פרשנו|כתבנו|"
    r"הזכרנו|הארכנו|הוכחנו|יישבנו|ציינו|הבאנו|עמדנו|חילקנו|"
    r"הגדנו|הגידנו|שמענו|לימדנו|למדנו|הסברנו|הראינו|הערנו|רמזנו|דקדקנו|הקשינו|תירצנו|"
    r"כתבתי|אמרתי|ביארתי|בארתי|פירשתי|פרשתי|דיברתי|דברתי|הזכרתי|הבאתי)"
)
_MID_MOD = r"(?:\s+(?:בזה|כבר|גם|שם|לעיל|אצלינו|אצלנו|זאת|זה|דבר\s+זה)){0,3}"
_LEAD_CONJ = (
    r"(?:ו?(?:עפ[\"״]י|עפי[\"״]מ|על\s+פי)\s+)?(?:(?:עם|את)\s+)?"
    r"(?:ו?מה\s+ש(?:כבר\s+)?|ו?כמו\s+ש(?:כבר\s+)?|ו?כאשר\s+(?:כבר\s+)?|ו?כפי\s+ש(?:כבר\s+)?|ו?שכבר\s+|ו?כבר\s+|ו?אשר\s+(?:כבר\s+)?)"
)


@functools.lru_cache(maxsize=16)
def _compile_author_action_re_from_bmak(bmak_core_pat: str) -> re.Pattern[str]:
    bmak_expr = rf"(?<![א-ת])(?:{bmak_core_pat})(?![א-ת])"
    return re.compile(
        rf"(?:"
        rf"{_LEAD_CONJ}{_SELF_V_STEMS}{_MID_MOD}(?:\s+{bmak_expr}|\s+לעיל|\s+בזה)?|"
        rf"(?:ובש[\"״]ק|בש[\"״]ק|אתמול|אמש|לעיל)\s+{_SELF_V_STEMS}|"
        rf"{_SELF_V_STEMS}{_MID_MOD}\s+(?:{bmak_expr}|לעיל|בזה|כבר|גם)|"
        rf"(?:ש)?נתבאר\s+(?:(?:אצלינו|אצלנו)(?:\s+(?:{bmak_expr}|לעיל))?|לעיל|{bmak_expr})|"
        rf"(?:ו)?מבואר\s+(?:(?:אצלינו|אצלנו)(?:\s+(?:{bmak_expr}|לעיל))?|לעיל|{bmak_expr})|"
        rf"כמ[\"״]ש\s+(?:לעיל|כבר|{bmak_expr})|"
        rf"כמש[\"״]ל|ו?כנ[\"״]ל|כאמור|כמדובר|{bmak_expr}|לעיל\s+ב"
        rf")"
    )


def _get_bmak_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk("bmak_locus_cues_he", learning_path=learning_path)


def _get_author_action_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return _compile_author_action_re_from_bmak(_get_bmak_re(learning_path=learning_path).pattern)


class _DynamicAuthorActionRegex:
    """Call-time delegating regex view over `_get_author_action_re()` (zero import-time snapshot)."""

    def search(self, string: str, pos: int = 0, endpos: int | None = None) -> re.Match[str] | None:
        pat = _get_author_action_re()
        return pat.search(string, pos) if endpos is None else pat.search(string, pos, endpos)

    def finditer(self, string: str, pos: int = 0, endpos: int | None = None) -> object:
        pat = _get_author_action_re()
        return pat.finditer(string, pos) if endpos is None else pat.finditer(string, pos, endpos)


_AUTHOR_ACTION_RE = _DynamicAuthorActionRegex()


_NAMED_SEC_ALT = "|".join(re.escape(al_he) for al_he, _sid in _SECTION_ALIAS_PAIRS)
_NAMED_SECTION_CUE_RE = re.compile(
    rf"(?:ו?(?:ב|ל|מ|כ)?(?:פ['׳]\s*|פרשת\s+|שבת\s+|חג\s+|יום\s+|ליל\s+|סדר\s+|מאמר\s+)|"
    rf"(?:כבר\s+(?:אמרנו|בארנו|ביארנו|כתבנו|דברנו|דיברנו|פרשנו|פירשנו|הזכרנו)|כמ[\"״]ש|לעיל)\s+ב)({_NAMED_SEC_ALT})(?=\s|[.,;:?!)\-\n]|$)"
)

BEIT_ABBA_CUE_RE = re.compile(
    r'(?:אבי\s+אדו?מו["״]ר(?:\s+ז(?:צוק|נללה|צללה|צ)["״](?:ל|ה))?|'
    r'אאמו["״]ר(?:\s+ז(?:צוק|נללה|צללה|צ)["״](?:ל|ה))?|'
    r'מפי\s+אבא\s+מארי|אבא\s+מארי(?:\s+ז["״]ל)?|אבני\s+נזר|אגלי\s+טל)'
)


def _get_beit_abba_stop_stems(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("beit_abba_stop_stems", learning_path=learning_path)


_BEIT_ABBA_STOP_STEMS: frozenset[str] = _get_beit_abba_stop_stems()
_MINHASH_MASK = (1 << 64) - 1
_MINHASH_SEEDS: tuple[tuple[int, int], ...] = tuple(
    (
        ((i + 1) * 0x9E3779B97F4A7C15 + 0xBF58476D1CE4E5B9) & _MINHASH_MASK | 1,
        ((i + 1) * 0x94D049BB133111EB + 0x2545F4914F6CDD1D) & _MINHASH_MASK,
    )
    for i in range(64)
)


@dataclass
class TemporalCue:
    kind: str  # named_section | prev_parsha | prior_maamar | prev_year | generic_self
    cue_he: str
    target_sections: list[str]
    explicit: bool
    follow_text: str
    char_start: int = 0
    char_end: int = 0
    exact_text: str = ""


def resolve_retroactive_cross_section_selfrefs(shard_docs: dict[str, JsonObject]) -> int:
    """Bind `target_maamar_id` & `target_seg_index` on existing unit-level `self_refs` when target sections land."""
    unit_to_maamar: dict[str, tuple[str, int]] = {}
    for mid, doc in sorted(shard_docs.items()):
        prov_ref = str((doc.get("provenance") or {}).get("sefaria_ref") or "").strip()
        if not prov_ref:
            continue
        unit_to_maamar.setdefault(prov_ref, (mid, 1))
        m_base = re.match(r"^(.+?\s+\d+)(?::(\d+))?", prov_ref)
        if m_base:
            unit_to_maamar.setdefault(m_base.group(1), (mid, 1))
        for seg in doc.get("segments") or []:
            sref = str(seg.get("sefaria_segment_ref") or "").strip()
            if sref:
                unit_to_maamar[sref] = (mid, int(seg.get("seg_index") or 1))

    resolved_cnt = 0
    for mid, doc in shard_docs.items():
        for sr in doc.get("self_refs") or []:
            if sr.get("target_maamar_id") and sr["target_maamar_id"] in shard_docs:
                continue
            uref = str(sr.get("target_unit_ref") or "").strip()
            if not uref:
                continue
            hit = unit_to_maamar.get(uref)
            if hit is None and "-" in uref:
                hit = unit_to_maamar.get(uref.split("-", 1)[0].strip())
            if hit is None and ":" in uref:
                hit = unit_to_maamar.get(uref.rsplit(":", 1)[0].strip())
            if hit is not None and hit[0] != mid:
                sr["target_maamar_id"] = hit[0]
                sr.setdefault("target_seg_index", hit[1])
                resolved_cnt += 1
    return resolved_cnt


def _norm_words(text: str) -> list[str]:
    s = _NIKUD_RE.sub("", text or "").replace('"', "").replace("״", "")
    s = _PUNCT_RE.sub(" ", s)
    return [w for w in s.split() if len(w) >= 2]


def _strip_prefix_stem(word: str) -> str:
    w = word
    if len(w) >= 4 and w[0] in ("ו", "ה", "ב", "ל", "כ", "מ", "ש"):
        w = w[1:]
    for suf in ("ים", "ין", "ות", "יה", "הו"):
        if len(w) >= 5 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    return w


def _selfref_stem_set(text: str) -> set[str]:
    base = {_strip_prefix_stem(w) for w in _norm_words(text) if len(w) >= 3}
    base.update(s for s in extract_conceptual_stems(text) if len(s) >= 3 and not s.startswith("num:"))
    return base


def extract_self_ref_cues(
    unit_text: str,
    current_section_id: str,
    *,
    learning_path: Path | None = None,
) -> list[TemporalCue]:
    """
    Scan a unit's Hebrew text for genuine author self-reference temporal cues across all 68 sections,
    strictly rejecting mentions of external works (Zohar Parsha, Midrash Parsha, Rishonim).
    """
    raw = unit_text or ""
    # Map stripped plain indices back to raw indices when unit_text contains nikud
    plain_chars: list[str] = []
    plain_to_raw: list[int] = []
    for ri, ch in enumerate(raw):
        if _NIKUD_RE.match(ch):
            continue
        plain_chars.append(ch)
        plain_to_raw.append(ri)
    plain_to_raw.append(len(raw))
    plain = "".join(plain_chars)

    cues: list[TemporalCue] = []
    seen_spans: set[tuple[int, str]] = set()
    seen_plain_ranges: list[tuple[int, int]] = []

    def _add_cue(pos: int, end: int, kind: str, targets: list[str], explicit: bool) -> None:
        snippet = re.sub(r"\s+", " ", plain[max(0, pos - 4) : min(len(plain), end + 12)]).strip()
        if (pos // 10, kind) in seen_spans:
            return
        seen_spans.add((pos // 10, kind))
        seen_plain_ranges.append((pos, end))
        r_cs = plain_to_raw[pos] if pos < len(plain_to_raw) else len(raw)
        r_ce = plain_to_raw[end] if end < len(plain_to_raw) else len(raw)
        exact = raw[r_cs:r_ce]
        follow = plain[end : min(len(plain), end + 260)]
        cues.append(
            TemporalCue(
                kind=kind,
                cue_he=snippet[:60],
                target_sections=targets,
                explicit=explicit,
                follow_text=follow,
                char_start=r_cs,
                char_end=r_ce,
                exact_text=exact,
            )
        )

    for m in _PREV_SHABBAT_RE.finditer(plain):
        if _EXTERNAL_MENTION_GUARD_RE.search(plain[max(0, m.start() - 28) : m.start()]):
            continue
        targets: list[str] = []
        if current_section_id in _PARSHA_PREV:
            targets.append(_PARSHA_PREV[current_section_id])
        targets.extend(MOED_PREDECESSORS.get(current_section_id, []))
        targets = list(dict.fromkeys(targets))
        _add_cue(m.start(), m.end(), "prev_parsha", targets, explicit=True)

    for m in _PRIOR_MAAMAR_RE.finditer(plain):
        if _EXTERNAL_MENTION_GUARD_RE.search(plain[max(0, m.start() - 28) : m.start()]):
            continue
        _add_cue(m.start(), m.end(), "prior_maamar", [current_section_id], explicit=True)

    for m in _PREV_YEAR_RE.finditer(plain):
        if _EXTERNAL_MENTION_GUARD_RE.search(plain[max(0, m.start() - 28) : m.start()]):
            continue
        _add_cue(m.start(), m.end(), "prev_year", [current_section_id], explicit=True)

    author_action_re = _get_author_action_re(learning_path=learning_path)
    anaph_cues = get_cached_learning_store(learning_path).get_learned_anaphoric_section_cues()
    anaph_stems = {c[1:] if len(c) >= 4 and c.startswith(("ב", "ל")) else c for c in anaph_cues}
    framing_set = load_effective_pattern_set_from_disk("pre_locus_framing_markers_he", learning_path=learning_path) | {
        "פרשת",
        "סדר",
        "סדרא",
        "פ'",
    }

    for m in _NAMED_SECTION_CUE_RE.finditer(plain):
        ctx_before = plain[max(0, m.start() - 32) : m.start()]
        if _EXTERNAL_MENTION_GUARD_RE.search(ctx_before):
            continue
        matched_sec = re.sub(r"\s+", " ", m.group(1)).strip()
        near_win = plain[max(0, m.start() - 48) : min(len(plain), m.end() + 24)]
        has_action = bool(author_action_re.search(near_win))
        if not has_action and not any(k in near_win for k in ("כבר", "לעיל", "במאמר", "בדיבור", 'כמ"ש', "כמ״ש")):
            continue
        for al_he, sid in _SECTION_ALIAS_PAIRS:
            if matched_sec == al_he:
                if sid != current_section_id or has_action:
                    _add_cue(m.start(), m.end(), "named_section", [sid], explicit=True)
                break

    for m in author_action_re.finditer(plain):
        if _EXTERNAL_MENTION_GUARD_RE.search(plain[max(0, m.start() - 28) : m.start()]):
            continue
        if any(max(m.start(), s0) < min(m.end(), e0) for s0, e0 in seen_plain_ranges):
            continue
        if any(abs(existing_k[0] - (m.start() // 10)) <= 2 for existing_k in seen_spans):
            continue
        # Frontier 4: Adaptive anaphoric section-locator cues (`במקומו`, `במועדו`, `בשעתו` + learned `selfref.anaphoric_section_cues`)
        action_with_tail = plain[m.start() : min(len(plain), m.end() + 18)]
        if any(st in action_with_tail for st in anaph_stems):
            pre_locus_ctx = plain[max(0, m.start() - 180) : m.start()]
            verb_homonym_sids = {
                "vayera",
                "vayetzei",
                "vayishlach",
                "vayeshev",
                "vayigash",
                "vayechi",
                "bo",
                "vayikra",
                "tzav",
                "emor",
                "nasso",
                "shelach",
                "reeh",
                "vayeilech",
            }
            anaphoric_sid: str | None = None
            best_key_anaph = (-1, -1)
            for al_he, sid in _SECTION_ALIAS_PAIRS:
                if sid == current_section_id or len(al_he) < 3:
                    continue
                for m_al in re.finditer(rf"(?<![א-ת]){re.escape(al_he)}(?![א-ת])", pre_locus_ctx):
                    prev_words_al = pre_locus_ctx[max(0, m_al.start() - 24) : m_al.start()].split()
                    prev_w_al = norm_quotes(prev_words_al[-1]).strip(".,;:?!()[]") if prev_words_al else ""
                    is_framed = int(prev_w_al in framing_set or prev_w_al.lstrip("ובכלהש") in framing_set)
                    if sid in verb_homonym_sids and not is_framed:
                        continue
                    cand_k = (is_framed, m_al.start())
                    if cand_k >= best_key_anaph:
                        best_key_anaph = cand_k
                        anaphoric_sid = sid
            if anaphoric_sid is not None:
                _add_cue(m.start(), m.end(), "named_section", [anaphoric_sid], explicit=True)
                continue
        near_targets = [current_section_id]
        if current_section_id in _PARSHA_PREV:
            near_targets.append(_PARSHA_PREV[current_section_id])
        near_targets.extend(MOED_PREDECESSORS.get(current_section_id, []))
        _add_cue(m.start(), m.end(), "generic_self", list(dict.fromkeys(near_targets)), explicit=False)

    return cues


_CUE_BOILERPLATE_RE = re.compile(
    r"^(?:ו?יתבאר\s+|ו?מבואר\s+|ו?יוצדקו\s+הדברים\s+|עפ[\"״]י\s+|עפי[\"״]מ\s+|על\s+פי\s+|"
    r"עם\s+|מה\s+ש|כמו\s+ש|כפי\s+ש|אשר\s+|בזה\s+|ד|ש|ה)+"
)


def _sqlite_table_exists(con: sqlite3.Connection, table_name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _load_sm_corpus_units_adaptive(
    con: sqlite3.Connection,
    *,
    min_words: int = 25,
    exclude_unit_ref: str = "",
) -> tuple[list[tuple[Any, ...]], dict[str, tuple[str, int]]]:
    """Load `shem_mishmuel_corpus` rows across both hydrated (`maamar_id, seg_index`) and legacy (`chapter, start_seg, end_seg`) schemas.

    Returns `(rows_13, direct_shard_loc_by_uref)` where each element of `rows_13` is:
      `(unit_ref, section_id, section_title_he, chapter, start_seg, end_seg,
        year_he, year_num, sefaria_url, he_text, he_consonants, word_count, he_ref)`
    """
    if not _sqlite_table_exists(con, "shem_mishmuel_corpus"):
        return [], {}
    cols = {str(r[1]) for r in con.execute("PRAGMA table_info(shem_mishmuel_corpus)").fetchall()}
    has_chapter = "chapter" in cols
    has_start_end = "start_seg" in cols and "end_seg" in cols
    has_mid_si = "maamar_id" in cols and "seg_index" in cols
    ch_expr = "COALESCE(chapter, 0)" if has_chapter else "0"
    s0_expr = "COALESCE(start_seg, 1)" if has_start_end else ("COALESCE(seg_index, 1)" if "seg_index" in cols else "1")
    s1_expr = "COALESCE(end_seg, 999)" if has_start_end else s0_expr
    mid_expr = "COALESCE(maamar_id, '')" if has_mid_si else "''"
    si_expr = "COALESCE(seg_index, 1)" if has_mid_si else "1"
    where_parts = ["word_count >= ?"]
    params: list[Any] = [min_words]
    if exclude_unit_ref:
        where_parts.append("unit_ref != ?")
        params.append(exclude_unit_ref)
    sql = f"""
        SELECT unit_ref, section_id, section_title_he, {ch_expr}, {s0_expr}, {s1_expr},
               year_he, year_num, sefaria_url, he_text, he_consonants, word_count, he_ref,
               {mid_expr}, {si_expr}
        FROM shem_mishmuel_corpus
        WHERE {" AND ".join(where_parts)}
    """
    raw_rows = con.execute(sql, tuple(params)).fetchall()
    out_rows: list[tuple[Any, ...]] = []
    direct_loc: dict[str, tuple[str, int]] = {}
    for r in raw_rows:
        u_ref = str(r[0] or "")
        ch_v, s0_v, s1_v = int(r[3] or 0), int(r[4] or 1), int(r[5] or 999)
        if not has_chapter and u_ref:
            parsed = _parse_sm_ref_coords(u_ref)
            if parsed is not None:
                _, ch_v, s0_v, s1_v = parsed
        out_rows.append((u_ref, r[1], r[2], ch_v, s0_v, s1_v, r[6], r[7], r[8], r[9], r[10], r[11], r[12]))
        if r[13]:
            direct_loc[u_ref] = (str(r[13]), int(r[14] or 1))
    return out_rows, direct_loc


def _extract_thesis_query(raw: str, cs: int, ce: int, sb_start: int, sb_end: int) -> str:
    """Extract the attributed thesis clause around a self-reference cue `[cs:ce]`."""
    pre_raw = raw[max(sb_start, cs - 140) : cs]
    last_sep = max(pre_raw.rfind("."), pre_raw.rfind(";"), pre_raw.rfind("?"), pre_raw.rfind(":"))
    if last_sep != -1:
        pre_raw = pre_raw[last_sep + 1 :]
    post_raw = raw[ce : min(sb_end, ce + 240)]
    m_dot = re.search(r"[.;?]", post_raw[35:])
    if m_dot:
        post_raw = post_raw[: 35 + m_dot.start() + 1]

    post_clean = strip_diacritics(post_raw).lstrip(" ,:;-–—")
    post_clean = _CUE_BOILERPLATE_RE.sub("", post_clean).strip()
    pre_clean = strip_diacritics(pre_raw).strip(" ,:;-–—")
    pre_clean = _CUE_BOILERPLATE_RE.sub("", pre_clean).strip()

    if len(post_clean) >= 28:
        return f"{post_clean} {pre_clean}".strip() if pre_clean else post_clean
    return f"{pre_clean} {post_clean}".strip()


def _fts_search_sm(
    con: sqlite3.Connection,
    query_text: str,
    *,
    allowed_refs: set[str] | None = None,
    limit: int = 30,
) -> dict[str, float]:
    """Query `shem_mishmuel_corpus_fts` (if present) and return normalized BM25 scores in `(0, 1]`."""
    if not _sqlite_table_exists(con, "shem_mishmuel_corpus_fts"):
        return {}
    words = [w for w in _norm_words(query_text) if len(w) >= 3]
    seen_w: list[str] = []
    for w in words:
        if w not in seen_w:
            seen_w.append(w)
        if len(seen_w) >= 8:
            break
    if not seen_w:
        return {}
    fts_expr = " OR ".join(f'"{w}"' for w in seen_w)
    try:
        rows = con.execute(
            """SELECT unit_ref, bm25(shem_mishmuel_corpus_fts) AS rank
               FROM shem_mishmuel_corpus_fts
               WHERE shem_mishmuel_corpus_fts MATCH ?
               ORDER BY rank
               LIMIT ?""",
            (fts_expr, max(limit * 3, 60)),
        ).fetchall()
    except sqlite3.Error:
        return {}
    out: dict[str, float] = {}
    for idx_r, (u_ref, _rank) in enumerate(rows):
        if allowed_refs is not None and u_ref not in allowed_refs:
            continue
        if u_ref not in out:
            out[u_ref] = round(1.0 / (1.0 + 0.12 * idx_r), 4)
        if len(out) >= limit:
            break
    return out


def _beit_abba_echo_boost_refs(
    con: sqlite3.Connection,
    src_unit_ref: str,
    window_text: str,
    *,
    allowed_refs: set[str] | None = None,
) -> set[str]:
    """Return `unit_ref`s sharing a Beit Abba echo cluster with `src_unit_ref` or matching stems."""
    if not _sqlite_table_exists(con, "beit_abba_echo_members"):
        return set()
    matched: set[str] = set()
    if src_unit_ref:
        rows = con.execute(
            """SELECT DISTINCT m2.unit_ref
               FROM beit_abba_echo_members m1
               JOIN beit_abba_echo_members m2 ON m1.cluster_id = m2.cluster_id
               WHERE m1.unit_ref = ? AND m2.unit_ref != ?""",
            (src_unit_ref, src_unit_ref),
        ).fetchall()
        for (u_ref,) in rows:
            if allowed_refs is None or u_ref in allowed_refs:
                matched.add(u_ref)
    if BEIT_ABBA_CUE_RE.search(strip_diacritics(window_text)) and _sqlite_table_exists(con, "beit_abba_echo_clusters"):
        q_stems, _ = _beit_abba_features(window_text)
        q_set = set(q_stems)
        if len(q_set) >= 2:
            cl_rows = con.execute("SELECT cluster_id, stems_json FROM beit_abba_echo_clusters").fetchall()
            hit_cids: list[str] = []
            for cid, stems_json in cl_rows:
                try:
                    c_stems = set(json.loads(stems_json or "[]"))
                except (json.JSONDecodeError, TypeError):
                    continue
                if len(q_set & c_stems) >= 2:
                    hit_cids.append(cid)
            if hit_cids:
                chunk_sz = 400
                for off in range(0, len(hit_cids), chunk_sz):
                    batch = tuple(hit_cids[off : off + chunk_sz])
                    ph = ",".join("?" for _ in batch)
                    m_rows = con.execute(
                        f"SELECT DISTINCT unit_ref FROM beit_abba_echo_members WHERE cluster_id IN ({ph})",
                        batch,
                    ).fetchall()
                    for (u_ref,) in m_rows:
                        if u_ref != src_unit_ref and (allowed_refs is None or u_ref in allowed_refs):
                            matched.add(u_ref)
    return matched


def _predecessor_sections(section_id: str) -> list[str]:
    out = [section_id]
    if section_id in _PARSHA_PREV:
        p1 = _PARSHA_PREV[section_id]
        out.append(p1)
        if p1 in _PARSHA_PREV:
            out.append(_PARSHA_PREV[p1])
    out.extend(MOED_PREDECESSORS.get(section_id, []))
    return list(dict.fromkeys(out))


_SM_CORPUS_STEM_CACHE: dict[
    tuple[str, int, int, int],
    tuple[list[tuple[Any, ...]], dict[str, int], dict[str, set[str]]],
] = {}


def _get_sm_corpus_stem_index(
    conn: sqlite3.Connection,
    *,
    min_words: int = 25,
) -> tuple[list[tuple[Any, ...]], dict[str, int], dict[str, set[str]]]:
    """Cache `shem_mishmuel_corpus` rows and IDF stem sets per `(db_file, corpus_epoch, row_count, min_words)`."""
    db_file = ""
    try:
        db_row = conn.execute("PRAGMA database_list").fetchone()
        db_file = str(db_row[2] or "").strip() if db_row and len(db_row) >= 3 else ""
    except sqlite3.Error:
        db_file = ""

    cache_key: tuple[str, int, int, int] | None = None
    if db_file:
        try:
            epoch_val = 0
            if _sqlite_table_exists(conn, "corpus_meta"):
                erow = conn.execute("SELECT value FROM corpus_meta WHERE key = 'corpus_epoch'").fetchone()
                epoch_val = int(erow[0]) if erow and erow[0] is not None else 0
            cnt_row = conn.execute("SELECT COUNT(*) FROM shem_mishmuel_corpus").fetchone()
            n_rows = int(cnt_row[0]) if cnt_row else 0
            cache_key = (db_file, epoch_val, n_rows, int(min_words))
            cached = _SM_CORPUS_STEM_CACHE.get(cache_key)
            if cached is not None:
                return cached
        except (sqlite3.Error, ValueError, TypeError):
            cache_key = None

    rows_13, _ = _load_sm_corpus_units_adaptive(conn, min_words=min_words, exclude_unit_ref="")
    all_rows = [(r[0], r[1], r[2], r[3], r[6], r[7], "", r[8], r[9], r[10], r[11], r[12]) for r in rows_13]
    df: dict[str, int] = {}
    doc_stems: dict[str, set[str]] = {}
    for row in all_rows:
        u_r = row[0]
        stems = _selfref_stem_set(row[8] or row[9] or "")
        doc_stems[u_r] = stems
        for st in stems:
            df[st] = df.get(st, 0) + 1

    result = (all_rows, df, doc_stems)
    if cache_key is not None:
        if len(_SM_CORPUS_STEM_CACHE) >= 4:
            _SM_CORPUS_STEM_CACHE.clear()
        _SM_CORPUS_STEM_CACHE[cache_key] = result
    return result


def resolve_self_refs_for_unit(
    conn: sqlite3.Connection,
    *,
    unit_ref: str,
    section_id: str,
    year_num: int,
    chapter: int,
    unit_text: str,
    top_k: int = 8,
) -> list[JsonObject]:
    """
    Resolve chronological & temporal self-references against `shem_mishmuel_corpus`
    across ALL 68 sections using cue-guided section filtering + rare-IDF stem overlap.
    Returns candidate dicts ordered by descending relevance score.
    """
    has_tbl = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'").fetchone()
    if not has_tbl:
        return []

    cues = extract_self_ref_cues(unit_text, section_id)
    if not cues:
        # Even without explicit verbal cues, keep lightweight prev-year/prev-parsha thematic check off
        return []

    cached_rows, df, doc_stems = _get_sm_corpus_stem_index(conn, min_words=25)
    all_rows = [r for r in cached_rows if r[0] != unit_ref] if unit_ref else cached_rows
    if not all_rows:
        return []
    n_docs = max(1, len(all_rows))

    explicit_cues = [c for c in cues if c.explicit]
    generic_cues = [c for c in cues if not c.explicit]
    active_cues = (explicit_cues + generic_cues)[:6]

    best_by_ref: dict[str, JsonObject] = {}
    has_fts = _sqlite_table_exists(conn, "shem_mishmuel_corpus_fts")
    bae_refs = _beit_abba_echo_boost_refs(conn, unit_ref, unit_text)

    for cue in active_cues:
        query_str = _extract_thesis_query(unit_text, cue.char_start, cue.char_end, 0, len(unit_text))
        q_tokens = _norm_words(query_str or cue.follow_text or trim_word_boundary(unit_text, 320))
        q_stems = _selfref_stem_set(query_str or cue.follow_text or " ".join(q_tokens))
        q_weights = {
            st: math.log(1.0 + n_docs / max(1, df.get(st, 1)))
            for st in q_stems
            if n_docs < 5 or df.get(st, 0) < n_docs * 0.45
        }
        q_total_w = sum(q_weights.values()) or 1.0
        fts_scores = _fts_search_sm(conn, query_str or cue.follow_text) if has_fts else {}

        found_prior = _score_unit_rows_for_cue(
            all_rows=all_rows,
            doc_stems=doc_stems,
            cue=cue,
            section_id=section_id,
            year_num=year_num,
            chapter=chapter,
            q_weights=q_weights,
            q_total_w=q_total_w,
            fts_scores=fts_scores,
            bae_refs=bae_refs,
            best_by_ref=best_by_ref,
            allow_fallback=False,
        )
        if not found_prior:
            _score_unit_rows_for_cue(
                all_rows=all_rows,
                doc_stems=doc_stems,
                cue=cue,
                section_id=section_id,
                year_num=year_num,
                chapter=chapter,
                q_weights=q_weights,
                q_total_w=q_total_w,
                fts_scores=fts_scores,
                bae_refs=bae_refs,
                best_by_ref=best_by_ref,
                allow_fallback=True,
            )

    ranked = sorted(best_by_ref.values(), key=lambda d: -d["score"])
    return ranked[:top_k]


def _score_unit_rows_for_cue(
    *,
    all_rows: list[tuple[Any, ...]],
    doc_stems: dict[str, set[str]],
    cue: TemporalCue,
    section_id: str,
    year_num: int,
    chapter: int,
    q_weights: dict[str, float],
    q_total_w: float,
    fts_scores: dict[str, float],
    bae_refs: set[str],
    best_by_ref: dict[str, JsonObject],
    allow_fallback: bool,
) -> bool:
    """Score `all_rows` for a single `TemporalCue`, updating `best_by_ref` and returning True if any matched."""
    found_any = False
    for row in all_rows:
        (t_ref, t_sec, t_sec_he, t_ch, t_yr_he, t_yr_num, _t_occ, t_url, t_text, _t_cons, _wc, _t_href) = row
        t_yr = int(t_yr_num or 0)
        t_ch_i = int(t_ch or 0)

        is_prior_year = 0 < t_yr < year_num
        is_same_year = year_num > 0 and t_yr == year_num
        is_prior_chron = is_chronologically_prior_sm(year_num, section_id, chapter, 1, t_yr, t_sec, t_ch_i, 0)

        if not allow_fallback:
            if cue.kind == "prev_year" and not is_prior_year:
                continue
            if cue.kind == "prior_maamar":
                if not (t_sec == section_id and is_same_year and t_ch_i < chapter):
                    continue
            elif cue.kind == "prev_parsha":
                if cue.target_sections and t_sec not in cue.target_sections:
                    continue
                if not is_prior_chron and not is_prior_year:
                    continue
            elif cue.kind == "named_section":
                if t_sec not in cue.target_sections:
                    continue
                if year_num > 0 and t_yr > year_num:
                    continue
            else:  # generic_self: allow prior years AND earlier pieces in the same year across ALL 68 sections
                if year_num > 0 and not is_prior_chron:
                    continue
        else:
            if cue.kind == "named_section" and cue.target_sections and t_sec not in cue.target_sections:
                continue

        t_stems = doc_stems.get(t_ref, set())
        matched_w = sum(w for st, w in q_weights.items() if st in t_stems)
        idf_ratio = matched_w / q_total_w
        fts_sc = fts_scores.get(t_ref, 0.0)
        bae_bonus = 0.28 if t_ref in bae_refs else 0.0

        min_idf = 0.08 if cue.explicit else 0.16
        if idf_ratio < min_idf and fts_sc < 0.45 and bae_bonus == 0.0:
            continue

        struct_bonus = 0.0
        if cue.kind == "prior_maamar" and (chapter - t_ch_i) <= 3:
            struct_bonus = 0.45 - 0.08 * max(0, chapter - t_ch_i - 1)
        elif cue.kind == "prev_parsha":
            struct_bonus = 0.42 if is_same_year else 0.18
        elif cue.kind == "named_section":
            struct_bonus = 0.38 if is_same_year else 0.25
        elif cue.kind == "prev_year":
            struct_bonus = 0.35 if (year_num - t_yr) <= 2 else 0.20
        elif is_prior_chron:
            struct_bonus = 0.15 if is_same_year else 0.10

        score = round(min(2.5, struct_bonus + 1.8 * idf_ratio + 0.35 * fts_sc + bae_bonus), 3)
        found_any = True
        prev = best_by_ref.get(t_ref)
        if prev is None or score > prev["score"]:
            best_by_ref[t_ref] = {
                "target_ref": t_ref,
                "source_table": "shem_mishmuel_corpus",
                "target_work_he": f"שם משמואל, {t_sec_he}",
                "target_author_he": "רבי שמואל בורנשטיין מסוכטשוב",
                "intellectual_stream": "intra_shem_mishmuel",
                "stream_label_he": "הקבלות פנימיות בשם משמואל",
                "sefaria_url": t_url or "",
                "source_provider": "sefaria",
                "target_he_ref": _resolve_sm_display_ref(t_ref, t_sec_he, t_yr_he),
                "target_excerpt_he": (t_text or "")[:850],
                "target_year_he": t_yr_he or "",
                "target_year_num": t_yr,
                "explicit_author_self_ref": cue.explicit,
                "self_ref_cue_he": cue.cue_he,
                "score": score,
                "cue_kind": cue.kind,
            }
    return found_any


def _load_assembled_map(
    shards_dir: Path | None = None,
) -> tuple[dict[str, tuple[Path, JsonObject]], dict[str, tuple[str, int]]]:
    """Map Sefaria ref -> `(maamar_id, seg_index)` for all assembled shards."""
    base_dir = Path(shards_dir) if shards_dir is not None else SHARDS_DIR
    shards: dict[str, tuple[Path, JsonObject]] = {}
    ref_to_shard: dict[str, tuple[str, int]] = {}
    if not base_dir.exists():
        return shards, ref_to_shard
    for sp in sorted(base_dir.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shards[mid] = (sp, doc)
        for seg in doc.get("segments", []):
            sref = (seg.get("sefaria_segment_ref") or "").strip()
            if sref:
                ref_to_shard[sref] = (mid, int(seg["seg_index"]))
        prov_ref = (doc.get("provenance", {}).get("sefaria_ref") or "").strip()
        if prov_ref and prov_ref not in ref_to_shard:
            first_body = next(
                (int(s["seg_index"]) for s in doc.get("segments", []) if s.get("discourse_role") != "year_header"),
                1,
            )
            ref_to_shard[prov_ref] = (mid, first_body)
    return shards, ref_to_shard


def _resolve_run_scope(
    run_dir: Path | None,
    sections: set[str] | list[str] | str | None,
    all_shards: bool = False,
) -> tuple[set[str] | None, set[str] | None]:
    """Return `(target_mids, target_secs)` for run-scoped self-reference extraction/merging."""
    if sections:
        if isinstance(sections, str):
            sec_set = {s.strip().lower() for s in sections.split(",") if s.strip()}
        else:
            sec_set = {str(s).strip().lower() for s in sections if str(s).strip()}
        if sec_set:
            return None, sec_set
    if all_shards or run_dir is None:
        return None, None
    det_p = run_dir / "deterministic_packets.json"
    if det_p.exists():
        mids = {
            str(p["maamar_id"])
            for p in json.loads(det_p.read_text(encoding="utf-8"))
            if isinstance(p, dict) and p.get("maamar_id")
        }
        if mids:
            return mids, None
    split_p = run_dir / "split_units.json"
    if split_p.exists():
        raw_su = json.loads(split_p.read_text(encoding="utf-8"))
        units = raw_su.get("units", raw_su) if isinstance(raw_su, dict) else raw_su
        if isinstance(units, list):
            mids = {str(u["maamar_id"]) for u in units if isinstance(u, dict) and u.get("maamar_id")}
            if mids:
                return mids, None
    plan_p = run_dir / "range_plan.json"
    if plan_p.exists():
        secs = {
            str(t["section_id"]).lower()
            for t in json.loads(plan_p.read_text(encoding="utf-8")).get("targets", [])
            if isinstance(t, dict) and t.get("section_id")
        }
        if secs:
            return None, secs
    return None, None


def _find_shared_citation_refs(doc: JsonObject, seg_idx: int, cue_ce: int, follow_len: int = 240) -> list[str]:
    out: list[str] = []
    for c in doc.get("citations") or []:
        if int(c["seg_index"]) != seg_idx or c.get("source_text_available") is False:
            continue
        cs = int(c["source_anchor"]["char_start"])
        if cue_ce - 15 <= cs <= cue_ce + follow_len:
            sr = (c.get("sefaria_ref") or "").strip()
            if sr and sr not in out:
                out.append(sr)
    return out


_effective_learning_path = functools.partial(resolve_learning_path, repo_root=ROOT)


def _norm_selfref_phrase(text: str) -> str:
    return " ".join(strip_diacritics(text or "").split())


def prepare_inline_selfref_candidates(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
    all_shards: bool = False,
    sections: set[str] | list[str] | str | None = None,
    shards_dir: Path | None = None,
    db_path: Path | None = None,
    config: SelfRefConfig = DEFAULT_SELFREF_CONFIG,
) -> int:
    """
    Extract inline self-reference spans across target shards, resolve chronological candidates
    (prior years + earlier pieces in the same year, with all-years fallback excluding self) via
    same-maamar scan + FTS5 + Dense E5 + Beit Abba echo clusters + shared-source pivot, and emit
    a top-K slate (`selfref_candidates.json`) plus `missed_cues`.
    """
    run_dir.mkdir(parents=True, exist_ok=True)
    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path)
    store = AdaptiveLearningStore.load(eff_lp) if eff_lp and eff_lp.exists() else None
    non_selfref_phrases = store.get_active_set("selfref", "non_selfref_phrases") if store else set()
    rejected_selfref_pairs = store.get_active_set("selfref", "rejected_selfref_pairs") if store else set()
    shards, ref_to_shard = _load_assembled_map(shards_dir)
    target_mids, target_secs = _resolve_run_scope(run_dir, sections, all_shards=all_shards)
    eff_db = Path(db_path) if db_path is not None else SQLITE_PATH
    with open_sqlite(eff_db, readonly=True) as con:
        all_units, direct_loc = _load_sm_corpus_units_adaptive(con, min_words=25)
        for u_ref_d, loc_d in direct_loc.items():
            ref_to_shard.setdefault(u_ref_d, loc_d)
        return _prepare_candidates_with_con(
            con,
            run_dir=run_dir,
            non_selfref_phrases=non_selfref_phrases,
            rejected_selfref_pairs=rejected_selfref_pairs,
            shards=shards,
            ref_to_shard=ref_to_shard,
            all_units=all_units,
            target_mids=target_mids,
            target_secs=target_secs,
            config=config,
        )


def _cocited_sm_units(
    con: sqlite3.Connection,
    shared_cits: list[str],
    units_by_sec_ch: dict[tuple[str, int], list[tuple[int, int, str]]],
) -> set[str]:
    """Return `Shem MiShmuel` `unit_ref`s co-citing any ref in `shared_cits` via `cocitations`."""
    if not shared_cits or not _sqlite_table_exists(con, "cocitations"):
        return set()
    out: set[str] = set()
    rows: list[tuple[str]] = []
    chunk_sz = 400
    try:
        for off in range(0, len(shared_cits), chunk_sz):
            batch = tuple(shared_cits[off : off + chunk_sz])
            ph = ",".join("?" for _ in batch)
            rows.extend(
                con.execute(
                    f"""SELECT DISTINCT target_ref FROM cocitations
                        WHERE anchor_ref IN ({ph}) AND target_ref LIKE 'Shem MiShmuel%'""",
                    batch,
                ).fetchall()
            )
    except sqlite3.Error:
        return set()
    for (t_ref,) in rows:
        t_str = str(t_ref or "").strip()
        if not t_str:
            continue
        parsed = _parse_sm_ref_coords(t_str)
        if not parsed:
            continue
        sec_id, ch, s0, s1 = parsed
        for u_s0, u_s1, u_ref in units_by_sec_ch.get((sec_id, ch), []):
            if max(s0, u_s0) <= min(s1, u_s1) or u_ref == t_str:
                out.add(u_ref)
    return out


def _score_candidate_pool_for_cue(
    *,
    con: sqlite3.Connection,
    ref_pool: set[str],
    is_prior_pool: bool,
    has_fts: bool,
    thesis_query: str,
    fallback_query: str,
    mid: str,
    si: int,
    sec_id: str,
    yr_num: int,
    cue: TemporalCue,
    q_weights: dict[str, float],
    q_tot_w: float,
    unit_stems: dict[str, set[str]],
    unit_by_ref: dict[str, tuple[Any, ...]],
    rejected_selfref_pairs: set[str],
    ref_to_shard: dict[str, tuple[str, int]],
    shards: dict[str, tuple[Path, JsonObject]],
    shared_mids: set[str],
    cocite_refs: set[str],
    local_bae_refs: set[str],
    config: SelfRefConfig,
) -> list[tuple[float, str, str]]:
    if not ref_pool:
        return []
    dense_scores: dict[str, float] = {}
    try:
        import semantic_embeddings as se

        if se.has_embeddings(con):
            dense_scores = {
                rk: dsc
                for dsc, rk in se.search_shem_mishmuel_dense(
                    con,
                    thesis_query or fallback_query,
                    allowed_refs=ref_pool,
                    top_k=24,
                    min_score=None,
                )
            }
    except (ImportError, sqlite3.Error, RuntimeError, ValueError) as exc:
        log.debug("Dense selfref search skipped for %s seg %s: %s", mid, si, exc)
    fts_scores = _fts_search_sm(con, thesis_query, allowed_refs=ref_pool, limit=30) if has_fts else {}
    cand_pool = set(dense_scores.keys()) | set(fts_scores.keys()) | (local_bae_refs & ref_pool)
    scored: list[tuple[float, str, str]] = []
    for u_ref in ref_pool:
        if f"{mid}:{si}|{u_ref}" in rejected_selfref_pairs:
            continue
        t_stems = unit_stems.get(u_ref, set())
        mw = sum(w for st, w in q_weights.items() if st in t_stems) / q_tot_w
        fts_sc = fts_scores.get(u_ref, 0.0)
        d_sc = dense_scores.get(u_ref, 0.0)
        if mw < 0.14 and u_ref not in cand_pool:
            continue
        row = unit_by_ref[u_ref]
        t_sec, t_yr = row[1], int(row[7] or 0)
        if cue.kind == "prev_year" and yr_num > 0 and t_yr > 0 and t_yr > yr_num - 1:
            continue
        struct_b = 0.0
        if cue.kind == "prev_year" and yr_num > 0 and t_yr == yr_num - 1:
            struct_b = 0.26 if t_sec == sec_id else 0.18
        elif cue.kind == "prior_maamar" and t_sec == sec_id:
            struct_b = 0.25
        elif cue.kind == "prev_parsha" and t_sec in _predecessor_sections(sec_id):
            struct_b = 0.22
        elif cue.kind == "named_section":
            struct_b = 0.28
        elif t_sec in _predecessor_sections(sec_id):
            struct_b = 0.08
        chron_b = (
            (config.prior_same_year_bonus if (yr_num > 0 and t_yr == yr_num) else config.prior_earlier_year_bonus)
            if is_prior_pool
            else 0.0
        )
        t_mid, _t_seg = _resolve_target_shard(u_ref, ref_to_shard, shards, row)
        has_shared_cit = (t_mid and t_mid in shared_mids) or (u_ref in cocite_refs)
        cit_b = config.shared_cit_boost if has_shared_cit else 0.0
        bae_b = config.beit_abba_boost if u_ref in local_bae_refs else 0.0
        tot = (
            config.dense_weight * d_sc
            + config.idf_weight * min(1.0, mw)
            + config.fts_weight * fts_sc
            + struct_b
            + chron_b
            + cit_b
            + bae_b
        )
        if tot >= config.min_candidate_score:
            if u_ref in local_bae_refs:
                meth = "beit_abba_echo"
            elif has_shared_cit:
                meth = "shared_source_plus_e5"
            else:
                meth = "temporal_e5_hybrid"
            scored.append((tot, u_ref, meth))
    scored.sort(key=lambda x: -x[0])
    return scored


def _prepare_candidates_with_con(
    con: sqlite3.Connection,
    *,
    run_dir: Path,
    non_selfref_phrases: set[str],
    rejected_selfref_pairs: set[str],
    shards: dict[str, tuple[Path, JsonObject]],
    ref_to_shard: dict[str, tuple[str, int]],
    all_units: list[tuple[Any, ...]],
    target_mids: set[str] | None = None,
    target_secs: set[str] | None = None,
    config: SelfRefConfig = DEFAULT_SELFREF_CONFIG,
) -> int:
    unit_by_ref = {r[0]: r for r in all_units}
    units_by_sec_ch: dict[tuple[str, int], list[tuple[int, int, str]]] = defaultdict(list)
    for row in all_units:
        units_by_sec_ch[(str(row[1]), int(row[3] or 0))].append((int(row[4] or 1), int(row[5] or 999), str(row[0])))
    has_fts = _sqlite_table_exists(con, "shem_mishmuel_corpus_fts")

    # Build IDF stems across all Shem MiShmuel units
    df: dict[str, int] = {}
    unit_stems: dict[str, set[str]] = {}
    for row in all_units:
        stems = _selfref_stem_set(row[9] or row[10] or "")
        unit_stems[row[0]] = stems
        for st in stems:
            df[st] = df.get(st, 0) + 1
    n_docs = max(1, len(all_units))

    # Map citation refs appearing in assembled shards for fast shared-source boost
    ref_to_sh_mids: dict[str, set[str]] = defaultdict(set)
    for mid, (_sp, doc) in shards.items():
        for c in doc.get("citations") or []:
            sr = (c.get("sefaria_ref") or "").strip()
            if sr:
                ref_to_sh_mids[sr].add(mid)

    candidates_out: list[JsonObject] = []
    missed_cues: list[JsonObject] = []
    scoped_mids: list[str] = []
    seq = 0
    eff_lp_prep = _effective_learning_path(run_dir)

    for mid, (_sp, doc) in sorted(shards.items()):
        sec_id = doc["section_id"]
        if target_mids is not None and mid not in target_mids:
            continue
        if target_secs is not None and sec_id.lower() not in target_secs:
            continue
        scoped_mids.append(mid)

        yr_num = int((doc.get("year") or {}).get("numeric") or 0)
        prov_ref = (doc.get("provenance") or {}).get("sefaria_ref") or ""
        src_ch_ref = (doc.get("provenance") or {}).get("source_chapter_ref") or prov_ref
        m_ch = re.search(r"(\d+)\s*$", src_ch_ref)
        cur_ch = int(m_ch.group(1)) if m_ch else 1
        bae_cluster_refs = _beit_abba_echo_boost_refs(con, prov_ref, "")

        for seg in doc.get("segments", []):
            si = int(seg["seg_index"])
            raw = seg.get("source_raw", "")
            subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
            cues = extract_self_ref_cues(raw, sec_id, learning_path=eff_lp_prep)
            if not cues:
                continue

            for cue in cues:
                cs, ce = cue.char_start, cue.char_end
                if ce <= cs or not cue.exact_text.strip():
                    continue
                if _norm_selfref_phrase(cue.exact_text) in non_selfref_phrases:
                    continue
                if subs and not any(int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"]) for sb in subs):
                    continue
                enc_sb = (
                    next((sb for sb in subs if int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"])), None)
                    if subs
                    else None
                )
                sb_start = int(enc_sb["raw_start"]) if enc_sb else 0
                sb_end = int(enc_sb["raw_end"]) if enc_sb else len(raw)

                pre_raw = raw[max(sb_start, cs - 120) : cs]
                last_sep = max(pre_raw.rfind("."), pre_raw.rfind(";"), pre_raw.rfind("?"))
                if last_sep != -1:
                    pre_raw = pre_raw[last_sep + 1 :]
                post_raw = raw[ce : min(sb_end, ce + 220)]
                m_dot = re.search(r"[.;?]", post_raw[35:])
                if m_dot:
                    post_raw = post_raw[: 35 + m_dot.start() + 1]

                combined_window = f"{pre_raw.strip()} {post_raw.strip()}".strip()
                thesis_query = _extract_thesis_query(raw, cs, ce, sb_start, sb_end) or combined_window
                q_tokens = _norm_words(thesis_query or raw[max(sb_start, cs - 60) : min(sb_end, ce + 160)])
                q_stems = _selfref_stem_set(thesis_query or cue.follow_text or " ".join(q_tokens))
                q_weights = {
                    st: math.log(1.0 + n_docs / max(1, df.get(st, 1)))
                    for st in q_stems
                    if n_docs < 5 or df.get(st, 0) < n_docs * 0.42
                }
                q_tot_w = sum(q_weights.values()) or 1.0

                shared_cits = _find_shared_citation_refs(doc, si, ce)

                # Signal 0: Check same-maamar earlier segments for לעיל / כנ"ל / כמש"ל
                if any(k in cue.exact_text for k in ("לעיל", 'כנ"ל', 'כמש"ל')) and si > 1:
                    best_same: tuple[float, int, str] | None = None
                    for prev_seg in doc["segments"]:
                        psi = int(prev_seg["seg_index"])
                        if psi >= si:
                            continue
                        p_stems = {_strip_prefix_stem(w) for w in _norm_words(prev_seg["source_raw"]) if len(w) >= 3}
                        mw = sum(w for st, w in q_weights.items() if st in p_stems) / q_tot_w
                        if mw >= 0.32 and (best_same is None or mw > best_same[0]):
                            best_same = (mw, psi, prev_seg["source_raw"][:480])
                    if best_same:
                        same_target_ref = f"{prov_ref}:{best_same[1]}" if prov_ref else mid
                        if f"{mid}:{si}|{same_target_ref}" not in rejected_selfref_pairs:
                            seq += 1
                            disp_same = (
                                f"לעיל במאמר זה (אות {hrr_gematria(best_same[1])})" if best_same[1] else "לעיל במאמר זה"
                            )
                            cand_same = {
                                "rank": 1,
                                "target_unit_ref": same_target_ref,
                                "display_ref_he": disp_same,
                                "sefaria_url": doc["provenance"]["sefaria_url"],
                                "target_excerpt_he": best_same[2],
                                "resolution_method": "same_maamar_scan",
                                "score": round(best_same[0], 3),
                                "is_prior": True,
                                "target_maamar_id": mid,
                                "target_seg_index": best_same[1],
                            }
                            candidates_out.append(
                                {
                                    "sref_id": f"sref-{mid}-s{si:02d}-{seq:03d}",
                                    "maamar_id": mid,
                                    "seg_index": si,
                                    "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": cue.exact_text},
                                    "cue_kind": "same_maamar",
                                    "follow_he": combined_window,
                                    "target_unit_ref": same_target_ref,
                                    "target_maamar_id": mid,
                                    "target_seg_index": best_same[1],
                                    "display_ref_he": disp_same,
                                    "sefaria_url": doc["provenance"]["sefaria_url"],
                                    "target_excerpt_he": best_same[2],
                                    "resolution_method": "same_maamar_scan",
                                    "shared_source_refs": shared_cits,
                                    "score": round(best_same[0], 3),
                                    "candidates": [cand_same],
                                }
                            )
                            continue

                # Partition all non-self units into chronologically prior (prior years + earlier same year)
                # vs. all-years fallback (excluding self).
                prior_refs: set[str] = set()
                fallback_refs: set[str] = set()
                for row in all_units:
                    u_ref, t_sec, _tshe, t_ch, _ss, _es, _tyh, t_yr_raw, *_rest = row
                    if u_ref in (prov_ref, src_ch_ref):
                        continue
                    t_yr = int(t_yr_raw or 0)
                    t_ch_i = int(t_ch or 0)
                    is_prior_year = 0 < t_yr < yr_num
                    is_same_year = yr_num > 0 and t_yr == yr_num
                    is_prior_chron = is_chronologically_prior_sm(yr_num, sec_id, cur_ch, si, t_yr, t_sec, t_ch_i, 0)

                    # Hard section filters for explicit section-named cues
                    if cue.kind == "named_section" and cue.target_sections and t_sec not in cue.target_sections:
                        continue
                    if cue.kind == "prev_parsha" and cue.target_sections and t_sec not in cue.target_sections:
                        fallback_refs.add(u_ref)
                        continue

                    if cue.kind == "prev_year":
                        if is_prior_year:
                            prior_refs.add(u_ref)
                        else:
                            fallback_refs.add(u_ref)
                    elif cue.kind == "prior_maamar":
                        if (t_sec == sec_id and is_same_year and t_ch_i < cur_ch) or is_prior_chron:
                            prior_refs.add(u_ref)
                        else:
                            fallback_refs.add(u_ref)
                    elif cue.kind == "named_section":
                        if is_prior_year or (is_same_year and (t_sec != sec_id or t_ch_i < cur_ch)):
                            prior_refs.add(u_ref)
                        else:
                            fallback_refs.add(u_ref)
                    else:
                        # generic_self (e.g., במק"א / מה שהגדנו במק"א): prior years + earlier same-year pieces across all 68 sections
                        if is_prior_chron or yr_num == 0:
                            prior_refs.add(u_ref)
                        else:
                            fallback_refs.add(u_ref)

                all_non_self = prior_refs | fallback_refs
                if not all_non_self:
                    missed_cues.append(
                        {
                            "maamar_id": mid,
                            "seg_index": si,
                            "cue_kind": cue.kind,
                            "exact_text": cue.exact_text,
                            "reason": "no_corpus_units",
                        }
                    )
                    continue

                shared_mids = set()
                for sref_c in shared_cits:
                    shared_mids |= ref_to_sh_mids.get(sref_c, set())
                shared_mids.discard(mid)
                cocite_refs = _cocited_sm_units(con, shared_cits, units_by_sec_ch)
                local_bae_refs = bae_cluster_refs | _beit_abba_echo_boost_refs(
                    con, prov_ref, combined_window, allowed_refs=all_non_self
                )

                fallback_q = raw[max(sb_start, cs - 40) : min(sb_end, ce + 200)]
                prior_scored = _score_candidate_pool_for_cue(
                    con=con,
                    ref_pool=prior_refs,
                    is_prior_pool=True,
                    has_fts=has_fts,
                    thesis_query=thesis_query,
                    fallback_query=fallback_q,
                    mid=mid,
                    si=si,
                    sec_id=sec_id,
                    yr_num=yr_num,
                    cue=cue,
                    q_weights=q_weights,
                    q_tot_w=q_tot_w,
                    unit_stems=unit_stems,
                    unit_by_ref=unit_by_ref,
                    rejected_selfref_pairs=rejected_selfref_pairs,
                    ref_to_shard=ref_to_shard,
                    shards=shards,
                    shared_mids=shared_mids,
                    cocite_refs=cocite_refs,
                    local_bae_refs=local_bae_refs,
                    config=config,
                )
                combined_scored: list[tuple[float, str, str, bool]] = [
                    (sc, uref, meth, True) for sc, uref, meth in prior_scored
                ]
                # All-years fallback (excluding self) when prior pieces didn't yield enough strong hits
                if len(prior_scored) < config.top_k_candidates or prior_scored[0][0] < config.min_prior_score:
                    fb_scored = _score_candidate_pool_for_cue(
                        con=con,
                        ref_pool=fallback_refs,
                        is_prior_pool=False,
                        has_fts=has_fts,
                        thesis_query=thesis_query,
                        fallback_query=fallback_q,
                        mid=mid,
                        si=si,
                        sec_id=sec_id,
                        yr_num=yr_num,
                        cue=cue,
                        q_weights=q_weights,
                        q_tot_w=q_tot_w,
                        unit_stems=unit_stems,
                        unit_by_ref=unit_by_ref,
                        rejected_selfref_pairs=rejected_selfref_pairs,
                        ref_to_shard=ref_to_shard,
                        shards=shards,
                        shared_mids=shared_mids,
                        cocite_refs=cocite_refs,
                        local_bae_refs=local_bae_refs,
                        config=config,
                    )
                    seen_u = {x[1] for x in combined_scored}
                    for sc, uref, meth in fb_scored:
                        if uref not in seen_u:
                            combined_scored.append((sc, uref, meth, False))
                    combined_scored.sort(key=lambda x: -x[0])

                if not combined_scored:
                    missed_cues.append(
                        {
                            "maamar_id": mid,
                            "seg_index": si,
                            "cue_kind": cue.kind,
                            "exact_text": cue.exact_text,
                            "follow_he": combined_window[:180],
                            "reason": "below_threshold",
                        }
                    )
                    continue

                top_slate: list[JsonObject] = []
                for rank_idx, (c_sc, c_ref, c_meth, c_prior) in enumerate(
                    combined_scored[: config.top_k_candidates], 1
                ):
                    c_row = unit_by_ref[c_ref]
                    c_mid, c_seg = _resolve_target_shard(c_ref, ref_to_shard, shards, c_row)
                    c_disp = _resolve_sm_display_ref(c_ref, c_row[2], c_row[6])
                    c_exc = (c_row[9] or "")[:650]
                    cand_entry: JsonObject = {
                        "rank": rank_idx,
                        "target_unit_ref": c_ref,
                        "display_ref_he": c_disp,
                        "sefaria_url": c_row[8] or "",
                        "target_excerpt_he": c_exc,
                        "resolution_method": c_meth,
                        "score": round(c_sc, 3),
                        "is_prior": c_prior,
                    }
                    if c_mid:
                        cand_entry["target_maamar_id"] = c_mid
                        cand_entry["target_seg_index"] = c_seg or 1
                    top_slate.append(cand_entry)

                top_c = top_slate[0]
                seq += 1
                item: JsonObject = {
                    "sref_id": f"sref-{mid}-s{si:02d}-{seq:03d}",
                    "maamar_id": mid,
                    "seg_index": si,
                    "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": cue.exact_text},
                    "cue_kind": cue.kind,
                    "follow_he": combined_window,
                    "target_unit_ref": top_c["target_unit_ref"],
                    "display_ref_he": top_c["display_ref_he"],
                    "sefaria_url": top_c["sefaria_url"],
                    "target_excerpt_he": top_c["target_excerpt_he"],
                    "resolution_method": top_c["resolution_method"],
                    "shared_source_refs": shared_cits,
                    "score": top_c["score"],
                    "candidates": top_slate,
                }
                if top_c.get("target_maamar_id"):
                    item["target_maamar_id"] = top_c["target_maamar_id"]
                    item["target_seg_index"] = top_c.get("target_seg_index") or 1
                candidates_out.append(item)

    if (target_mids is not None or target_secs is not None) and not scoped_mids:
        print(
            f"[scope] WARNING: 0 assembled shards matched --run-dir {run_dir.name} sections "
            f"{sorted(target_secs or ())}; run assemble_and_merge.py first.",
            flush=True,
        )

    atomic_write_json(
        run_dir / "selfref_candidates.json",
        {
            "scoped_maamar_ids": sorted(scoped_mids),
            "items": candidates_out,
            "missed_cues": missed_cues,
        },
    )
    print(
        f"Extracted {len(candidates_out)} self-reference candidates ({len(missed_cues)} missed cues) -> {run_dir / 'selfref_candidates.json'}"
    )
    return 0


def hrr_gematria(n: int) -> str:
    import hebrew_ref_resolver as hrr

    return hrr.int_to_hebrew_gematria(n)


def _resolve_sm_display_ref(unit_ref: str, section_title_he: str, year_he: str) -> str:
    """Resolve a Shem MiShmuel unit ref to year-based Hebrew display format (never Sefaria index)."""
    import hebrew_ref_resolver as hrr

    fallback = f"שם משמואל, {section_title_he} {year_he}".strip() if year_he else f"שם משמואל, {section_title_he}"
    try:
        return hrr.resolve_hebrew_ref(unit_ref, fallback)
    except ValueError:
        return fallback


def _resolve_target_shard(
    unit_ref: str,
    ref_to_shard: dict[str, tuple[str, int]],
    shards: dict[str, tuple[Path, JsonObject]],
    unit_row: tuple[Any, ...],
) -> tuple[str | None, int | None]:
    if unit_ref in ref_to_shard:
        return ref_to_shard[unit_ref]
    sec_id = unit_row[1]
    yr_num = int(unit_row[7] or 0)
    txt_norm = czm.norm_cons(unit_row[9] or "")[:120]
    for mid, (_sp, doc) in shards.items():
        if doc["section_id"] != sec_id:
            continue
        if yr_num and int((doc.get("year") or {}).get("numeric") or 0) != yr_num:
            continue
        for seg in doc.get("segments", []):
            s_norm = czm.norm_cons(seg.get("source_raw", ""))
            if txt_norm[:50] and txt_norm[:50] in s_norm:
                return mid, int(seg["seg_index"])
    return None, None


def _load_author_selections(run_dir: Path) -> dict[str, JsonObject]:
    """Load `pick` selections from `run_dir / selfref_authored / srauthored_*.json` if present."""
    authored_dir = run_dir / "selfref_authored"
    out: dict[str, JsonObject] = {}
    if not authored_dir.exists():
        return out
    for af in sorted(authored_dir.glob("srauthored_*.json")):
        raw = json.loads(af.read_text(encoding="utf-8"))
        rows = raw if isinstance(raw, list) else raw.get("selections", [])
        for r in rows:
            sid = str(r.get("sref_id") or "")
            if sid:
                out[sid] = r
    return out


def prepare_selfref_author_batches(
    run_dir: Path,
    *,
    shards_dir: Path | None = None,
    config: SelfRefConfig = DEFAULT_SELFREF_CONFIG,
) -> int:
    """Pack top-K self-reference slates into `selfref_author_batches/srabatch_*.json` (`Model: flash`)."""
    cand_doc = json.loads((run_dir / "selfref_candidates.json").read_text(encoding="utf-8"))
    items = cand_doc.get("items", [])
    shards, _ = _load_assembled_map(shards_dir)

    author_dir = run_dir / "selfref_author_batches"
    author_dir.mkdir(parents=True, exist_ok=True)
    for f in author_dir.glob("*.json"):
        f.unlink()

    author_items: list[JsonObject] = []
    for it in items:
        cands: list[JsonObject] = it.get("candidates") or [
            {
                "rank": 1,
                "target_unit_ref": it["target_unit_ref"],
                "display_ref_he": it["display_ref_he"],
                "sefaria_url": it.get("sefaria_url", ""),
                "target_excerpt_he": it.get("target_excerpt_he", ""),
                "resolution_method": it.get("resolution_method", "temporal_e5_hybrid"),
                "score": it.get("score", 0.0),
                "is_prior": True,
            }
        ]
        if not cands:
            continue
        _sp, doc = shards[it["maamar_id"]]
        seg = next(s for s in doc["segments"] if s["seg_index"] == it["seg_index"])
        cs = int(it["source_anchor"]["char_start"])
        ce = int(it["source_anchor"]["char_end"])
        sm_ctx = seg["source_raw"][max(0, cs - 120) : min(len(seg["source_raw"]), ce + 220)]
        author_items.append(
            {
                "sref_id": it["sref_id"],
                "maamar_id": it["maamar_id"],
                "seg_index": it["seg_index"],
                "cue_he": it["source_anchor"]["exact_text"],
                "cue_kind": it["cue_kind"],
                "sm_passage_he": sm_ctx,
                "candidates": [
                    {
                        "idx": idx_c,
                        "target_unit_ref": c["target_unit_ref"],
                        "display_ref_he": c["display_ref_he"],
                        "excerpt_he": str(c.get("target_excerpt_he") or "")[:420],
                        "score": c.get("score", 0.0),
                        "is_prior": bool(c.get("is_prior", True)),
                    }
                    for idx_c, c in enumerate(cands)
                ],
            }
        )

    batches = pack_batches(
        author_items,
        target_bytes=config.max_author_batch_bytes,
        max_bytes=44_800,
        min_tail_items=3,
    )
    for b_idx, b in enumerate(batches, 1):
        atomic_write_json(author_dir / f"srabatch_{b_idx:02d}.json", b, indent=None)
    print(f"Prepared {len(author_items)} self-ref author selection items -> {len(batches)} batches")
    return 0


def _pick_candidate_for_item(it: JsonObject, sel: JsonObject | None) -> tuple[JsonObject | None, str]:
    cands = it.get("candidates") or []
    if sel is not None:
        pick = sel.get("pick")
        if pick == -1:
            return None, str(sel.get("reason_he") or "author_rejected")
        if isinstance(pick, int) and not isinstance(pick, bool) and 0 <= pick < len(cands):
            chosen = dict(cands[pick])
            return chosen, ""
    if cands:
        return dict(cands[0]), ""
    return {
        "target_unit_ref": it["target_unit_ref"],
        "display_ref_he": it["display_ref_he"],
        "sefaria_url": it.get("sefaria_url", ""),
        "target_excerpt_he": it.get("target_excerpt_he", ""),
        "resolution_method": it.get("resolution_method", "temporal_e5_hybrid"),
        "score": it.get("score", 0.0),
        "target_maamar_id": it.get("target_maamar_id"),
        "target_seg_index": it.get("target_seg_index"),
    }, ""


def prepare_selfref_blind(
    run_dir: Path,
    canary_seed: int | None = None,
    *,
    shards_dir: Path | None = None,
    db_path: Path | None = None,
    config: SelfRefConfig = DEFAULT_SELFREF_CONFIG,
) -> int:
    cand_doc = json.loads((run_dir / "selfref_candidates.json").read_text(encoding="utf-8"))
    items = cand_doc.get("items", [])
    author_sels = _load_author_selections(run_dir)
    shards, _ = _load_assembled_map(shards_dir)
    eff_db = Path(db_path) if db_path is not None else SQLITE_PATH
    with open_sqlite(eff_db, readonly=True) as con:
        pool = con.execute(
            "SELECT unit_ref, section_title_he, he_text, year_he "
            "FROM shem_mishmuel_corpus WHERE word_count >= 35 ORDER BY unit_ref LIMIT 400"
        ).fetchall()

    blind_dir = run_dir / "selfref_blind_batches"
    blind_dir.mkdir(parents=True, exist_ok=True)
    for f in blind_dir.glob("*.json"):
        f.unlink()

    seed = canary_seed if canary_seed is not None else derive_run_seed(run_dir.name, "selfref_blind")
    rng = random.Random(seed)
    blind_meta: dict[str, JsonObject] = {}
    blind_items: list[JsonObject] = []
    chosen_by_sref: dict[str, JsonObject] = {}
    author_rejected: list[JsonObject] = []

    selected_pairs: list[tuple[JsonObject, JsonObject]] = []
    for it in items:
        chosen, rej_reason = _pick_candidate_for_item(it, author_sels.get(it["sref_id"]))
        if chosen is None:
            author_rejected.append(
                {
                    "sref_id": it["sref_id"],
                    "maamar_id": it["maamar_id"],
                    "seg_index": it["seg_index"],
                    "cue_kind": it["cue_kind"],
                    "exact_text": it["source_anchor"]["exact_text"],
                    "reason": rej_reason,
                }
            )
            continue
        selected_pairs.append((it, chosen))
        chosen_by_sref[it["sref_id"]] = chosen

    for seq, (it, chosen) in enumerate(selected_pairs, 1):
        bid = f"srb-{seq:04d}"
        _sp, doc = shards[it["maamar_id"]]
        seg = next(s for s in doc["segments"] if s["seg_index"] == it["seg_index"])
        cs = it["source_anchor"]["char_start"]
        ce = it["source_anchor"]["char_end"]
        sm_ctx = seg["source_raw"][max(0, cs - 120) : min(len(seg["source_raw"]), ce + 220)]
        blind_meta[bid] = {"is_canary": False, "sref_id": it["sref_id"]}
        blind_items.append(
            {
                "blind_id": bid,
                "sm_passage_he": sm_ctx,
                "candidate_ref_he": chosen["display_ref_he"],
                "candidate_text_he": chosen["target_excerpt_he"],
            }
        )

        need_canary = (seq % config.canary_every_n == 0) or (
            seq == len(selected_pairs) and not any(m["is_canary"] for m in blind_meta.values())
        )
        if need_canary and pool:
            dec_choices = [d for d in pool if d[0] != chosen["target_unit_ref"]]
            if dec_choices:
                dec = rng.choice(dec_choices)
                cbid = f"srb-canary-{seq:04d}"
                blind_meta[cbid] = {"is_canary": True, "sref_id": f"canary-{it['sref_id']}"}
                blind_items.append(
                    {
                        "blind_id": cbid,
                        "sm_passage_he": sm_ctx,
                        "candidate_ref_he": _resolve_sm_display_ref(dec[0], dec[1], dec[3] or ""),
                        "candidate_text_he": (dec[2] or "")[:560],
                    }
                )

    rng.shuffle(blind_items)
    atomic_write_json(
        run_dir / "selfref_blind_key.json",
        {
            "blind_items_meta": blind_meta,
            "chosen_by_sref": chosen_by_sref,
            "author_rejected": author_rejected,
        },
    )

    batches = pack_batches(blind_items, target_bytes=config.max_blind_batch_bytes, max_bytes=44_800, min_tail_items=2)
    for b_idx, b in enumerate(batches, 1):
        atomic_write_json(blind_dir / f"srbbatch_{b_idx:02d}.json", b, indent=None)

    print(
        f"Prepared {len(blind_items)} self-ref blind pairs ({sum(1 for m in blind_meta.values() if m['is_canary'])} canaries) -> {len(batches)} batches"
    )
    return 0


def record_selfref_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    *,
    by_sid: dict[str, JsonObject],
    blind_meta: dict[str, JsonObject],
    verdicts: Mapping[str, SelfRefBlindVerdict | Mapping[str, Any]],
) -> JsonObject:
    """Record post-Canary self-reference blind verdicts into `store`."""
    if store.has_applied_run("selfref", run_id):
        return {"skipped": True, "reason": "already_applied"}

    recorded = 0
    for bid, meta in sorted(blind_meta.items()):
        if meta.get("is_canary"):
            continue
        v_raw = verdicts.get(bid)
        if not v_raw:
            continue
        v = coerce_verdict(v_raw, SelfRefBlindVerdict, fallback_id=bid)
        it = by_sid.get(str(meta.get("sref_id") or ""))
        if not it:
            continue
        is_acc = v.is_accepted
        ch_outcome = "accepted" if is_acc else "rejected"
        obs_outcome = "accept" if is_acc else "reject"
        cue_kind = str(it.get("cue_kind") or "selfref")
        store.record_channel_metric("selfref", cue_kind, outcome=ch_outcome)
        phrase = _norm_selfref_phrase(str((it.get("source_anchor") or {}).get("exact_text") or ""))
        mid = str(it.get("maamar_id") or "")
        si = int(it.get("seg_index") or 0)
        tref = str(it.get("target_unit_ref") or "").strip()
        if phrase:
            store.record_observation(
                "selfref",
                "non_selfref_phrases",
                phrase,
                outcome=obs_outcome,
                source_id=mid,
                run_id=run_id,
                example=cue_kind,
            )
            recorded += 1
        if mid and tref:
            store.record_observation(
                "selfref",
                "rejected_selfref_pairs",
                f"{mid}:{si}|{tref}",
                outcome=obs_outcome,
                source_id=mid,
                run_id=run_id,
                example=phrase,
            )
            recorded += 1

        bmak_rx = _get_bmak_re(learning_path=store.path)
        m_bm = bmak_rx.search(norm_quotes(phrase))
        if m_bm and mid:
            bm_tok = norm_quotes(m_bm.group(0)).strip()
            if bm_tok:
                record_pattern_feedback(
                    store,
                    pattern_id="bmak_locus_cues_he",
                    tokens=[bm_tok],
                    action="add" if is_acc else "suppress",
                    source_id=mid,
                    run_id=f"selfref_bmak:{run_id}:{bid}:{obs_outcome}",
                    example=phrase,
                )

    store.mark_run_applied("selfref", run_id)
    return {"skipped": False, "recorded": recorded}


_SM_NODE_TO_SEC: dict[str, str] = {sef_key: meta[0] for sef_key, meta in NODE_CATALOG.items()}
_SORTED_SM_NODE_KEYS: list[str] = sorted(_SM_NODE_TO_SEC.keys(), key=len, reverse=True)
_SM_REF_LOC_RE = re.compile(r"^(\d+)(?::(\d+)(?:-(\d+))?)?$")


def _parse_sm_ref_coords(ref_str: str) -> tuple[str, int, int, int] | None:
    """Parse `Shem MiShmuel, <Node> <ch>(:<s0>(-<s1>)?)?` -> `(section_id, chapter, seg_lo, seg_hi)`."""
    s = (ref_str or "").strip()
    if not s.startswith("Shem MiShmuel, "):
        return None
    rest = s[len("Shem MiShmuel, ") :].strip()
    matched_node = next(
        (nk for nk in _SORTED_SM_NODE_KEYS if rest == nk or rest.startswith(nk + " ")),
        None,
    )
    if not matched_node:
        return None
    sec_id = _SM_NODE_TO_SEC[matched_node]
    tail = rest[len(matched_node) :].strip()
    if not tail:
        return (sec_id, 0, 1, 999)
    m = _SM_REF_LOC_RE.match(tail)
    if not m:
        return (sec_id, 0, 1, 999)
    ch = int(m.group(1))
    s0 = int(m.group(2)) if m.group(2) else 1
    s1 = int(m.group(3)) if m.group(3) else (s0 if m.group(2) else 999)
    return (sec_id, ch, s0, max(s0, s1))


def _norm_he_match_text(text: str) -> str:
    return re.sub(r"\s+", " ", _PUNCT_RE.sub(" ", _NIKUD_RE.sub("", text or ""))).strip()


def _find_best_target_seg_index(
    target_doc: Mapping[str, Any],
    excerpt_he: str,
    *,
    exact_seg_hint: int | None = None,
) -> int:
    """Locate the most relevant body paragraph `seg_index` in `target_doc` for `excerpt_he`."""
    segs = list(target_doc.get("segments") or [])
    body_segs = [s for s in segs if s.get("discourse_role") != "year_header"] or segs
    if not body_segs:
        return exact_seg_hint or 1

    norm_exc = _norm_he_match_text(excerpt_he)
    probes: list[str] = []
    if len(norm_exc) >= 32:
        probes.append(norm_exc[:55].strip())
        if len(norm_exc) >= 85:
            probes.append(norm_exc[28:83].strip())
            probes.append(norm_exc[min(len(norm_exc) - 45, 75) : min(len(norm_exc), 135)].strip())
        probes = [p for p in probes if len(p) >= 24]
    q_stems = {_strip_prefix_stem(w) for w in norm_exc.split() if len(w) >= 3}

    best_idx = exact_seg_hint or int(body_segs[0].get("seg_index") or 1)
    best_score = -1.0
    for seg in body_segs:
        si = int(seg.get("seg_index") or 1)
        seg_norm = _norm_he_match_text(seg.get("source_raw", ""))
        sc = 0.0
        for pr in probes:
            if pr and pr in seg_norm:
                sc += 10.0 + len(pr) / 100.0
        if q_stems:
            seg_stems = {_strip_prefix_stem(w) for w in seg_norm.split() if len(w) >= 3}
            sc += len(q_stems & seg_stems) / max(1, len(q_stems))
        if exact_seg_hint is not None and si == exact_seg_hint:
            sc += 0.05
        if sc > best_score:
            best_score = sc
            best_idx = si
    return best_idx


def _extract_year_from_excerpt(excerpt_he: str) -> int:
    from smlib.catalog import CANONICAL_YEAR_HE

    for yr_num, yr_he in CANONICAL_YEAR_HE.items():
        if yr_he and yr_he in trim_word_boundary(excerpt_he or "", 60):
            return yr_num
    return 0


def backfill_assembled_selfref_targets(shard_docs: dict[str, JsonObject]) -> JsonObject:
    """
    Deterministically link `self_refs` (and `intra_shem_mishmuel` parallels) across `shard_docs`
    to assembled `target_maamar_id` and exact `target_seg_index` in O(N) time.
    """
    seg_ref_to_loc: dict[str, tuple[str, int]] = {}
    prov_ref_to_mid: dict[str, str] = {}
    by_sec_ch: dict[tuple[str, int], list[tuple[int, int, str]]] = defaultdict(list)
    by_sec: dict[str, list[str]] = defaultdict(list)
    shard_seg_stems: dict[str, dict[int, set[str]]] = {}
    shard_seg_norm: dict[str, dict[int, str]] = {}

    for mid, doc in sorted(shard_docs.items()):
        sec_id = str(doc.get("section_id") or "")
        if sec_id:
            by_sec[sec_id].append(mid)
        prov = doc.get("provenance") or {}
        prov_ref = str(prov.get("sefaria_ref") or "").strip()
        if prov_ref:
            prov_ref_to_mid[prov_ref] = mid
        seg_stems_map: dict[int, set[str]] = {}
        seg_norm_map: dict[int, str] = {}
        seg_nums: list[int] = []
        ch_from_segs = 0
        for seg in doc.get("segments") or []:
            si = int(seg.get("seg_index") or 1)
            sref = str(seg.get("sefaria_segment_ref") or "").strip()
            if sref:
                seg_ref_to_loc[sref] = (mid, si)
                parsed_s = _parse_sm_ref_coords(sref)
                if parsed_s and parsed_s[1] > 0:
                    ch_from_segs = parsed_s[1]
                    seg_nums.append(parsed_s[2])
            snorm = _norm_he_match_text(seg.get("source_raw", ""))
            seg_norm_map[si] = snorm
            seg_stems_map[si] = {_strip_prefix_stem(w) for w in snorm.split() if len(w) >= 3}
        shard_seg_norm[mid] = seg_norm_map
        shard_seg_stems[mid] = seg_stems_map

        parsed_p = _parse_sm_ref_coords(prov_ref)
        if parsed_p and parsed_p[1] > 0:
            by_sec_ch[(parsed_p[0], parsed_p[1])].append((parsed_p[2], parsed_p[3], mid))
        elif sec_id and ch_from_segs > 0:
            by_sec_ch[(sec_id, ch_from_segs)].append((min(seg_nums or [1]), max(seg_nums or [999]), mid))

    def _resolve_unit_to_target(ref_str: str, excerpt_he: str) -> tuple[str | None, int | None]:
        ref_clean = (ref_str or "").strip()
        if ref_clean in seg_ref_to_loc:
            t_mid, exact_si = seg_ref_to_loc[ref_clean]
            return t_mid, _find_best_target_seg_index(shard_docs[t_mid], excerpt_he, exact_seg_hint=exact_si)
        if ref_clean in prov_ref_to_mid:
            t_mid = prov_ref_to_mid[ref_clean]
            return t_mid, _find_best_target_seg_index(shard_docs[t_mid], excerpt_he)

        parsed = _parse_sm_ref_coords(ref_clean)
        if not parsed:
            return None, None
        sec_id, ch, s0, s1 = parsed

        cand_mids: list[str] = []
        if ch > 0 and (sec_id, ch) in by_sec_ch:
            overlapping = [
                (min(s1, e1) - max(s0, e0), m_id)
                for e0, e1, m_id in by_sec_ch[(sec_id, ch)]
                if max(s0, e0) <= min(s1, e1)
            ]
            if overlapping:
                overlapping.sort(key=lambda kv: (-kv[0], kv[1]))
                cand_mids = [kv[1] for kv in overlapping]
            else:
                cand_mids = [m_id for _e0, _e1, m_id in by_sec_ch[(sec_id, ch)]]
        elif sec_id in by_sec:
            yr_hint = _extract_year_from_excerpt(excerpt_he)
            cand_mids = [
                m_id
                for m_id in by_sec[sec_id]
                if not yr_hint or int((shard_docs[m_id].get("year") or {}).get("numeric") or 0) == yr_hint
            ]

        if not cand_mids:
            return None, None
        if len(cand_mids) == 1 and ch > 0:
            t_mid = cand_mids[0]
            return t_mid, _find_best_target_seg_index(shard_docs[t_mid], excerpt_he)

        norm_exc = _norm_he_match_text(excerpt_he)
        probe = norm_exc[:55].strip()
        q_stems = {_strip_prefix_stem(w) for w in norm_exc.split() if len(w) >= 3}
        best_mid: str | None = None
        best_sc = -1.0
        for m_id in cand_mids:
            m_sc = 0.0
            for snorm in shard_seg_norm.get(m_id, {}).values():
                if len(probe) >= 24 and probe in snorm:
                    m_sc = max(m_sc, 10.0)
            if q_stems:
                all_m_stems = (
                    set().union(*shard_seg_stems.get(m_id, {}).values()) if shard_seg_stems.get(m_id) else set()
                )
                m_sc = max(m_sc, len(q_stems & all_m_stems) / max(1, len(q_stems)))
            if m_sc > best_sc:
                best_sc = m_sc
                best_mid = m_id
        if best_mid and (ch > 0 or best_sc >= 0.45):
            return best_mid, _find_best_target_seg_index(shard_docs[best_mid], excerpt_he)
        return None, None

    changed_mids: set[str] = set()
    self_refs_linked = 0
    parallels_linked = 0

    for mid, doc in sorted(shard_docs.items()):
        for sr in doc.get("self_refs") or []:
            cur_mid = sr.get("target_maamar_id")
            cur_seg = sr.get("target_seg_index")
            tref = str(sr.get("target_unit_ref") or "")
            texc = str(sr.get("target_excerpt_he") or "")

            if cur_mid and cur_mid in shard_docs:
                new_seg = _find_best_target_seg_index(shard_docs[cur_mid], texc, exact_seg_hint=cur_seg)
                if cur_seg != new_seg:
                    sr["target_seg_index"] = new_seg
                    changed_mids.add(mid)
                continue

            res_mid, res_seg = _resolve_unit_to_target(tref, texc)
            if res_mid:
                if sr.get("target_maamar_id") != res_mid or sr.get("target_seg_index") != res_seg:
                    sr["target_maamar_id"] = res_mid
                    sr["target_seg_index"] = res_seg or 1
                    changed_mids.add(mid)
                    self_refs_linked += 1
            elif cur_mid and cur_mid not in shard_docs:
                sr.pop("target_maamar_id", None)
                sr.pop("target_seg_index", None)
                changed_mids.add(mid)

        for par in doc.get("parallels") or []:
            tw = par.get("target_work") or {}
            if tw.get("intellectual_stream") != "intra_shem_mishmuel":
                continue
            cur_mid = par.get("target_maamar_id")
            if cur_mid and cur_mid in shard_docs:
                continue
            res_mid, _res_seg = _resolve_unit_to_target(
                str(par.get("sefaria_ref") or ""),
                str(par.get("target_excerpt_he") or ""),
            )
            if res_mid and par.get("target_maamar_id") != res_mid:
                par["target_maamar_id"] = res_mid
                changed_mids.add(mid)
                parallels_linked += 1
            elif cur_mid and cur_mid not in shard_docs:
                par.pop("target_maamar_id", None)
                changed_mids.add(mid)

    return {
        "changed_maamar_ids": changed_mids,
        "self_refs_linked": self_refs_linked,
        "parallels_linked": parallels_linked,
    }


def sanitize_shard_self_refs(
    doc: JsonObject,
    *,
    learning_path: Path | None = None,
    feedback_events: list[tuple[str, str, str, str]] | None = None,
) -> bool:
    """Drop mid-word false self-refs & self-pointing segment loops, and snap proclitic-sliced anchors to whole words."""
    srefs = doc.get("self_refs")
    if not isinstance(srefs, list) or not srefs:
        return False
    mid = str(doc.get("maamar_id") or "")
    segs_raw = {
        int(s["seg_index"]): str(s.get("source_raw") or "")
        for s in (doc.get("segments") or [])
        if isinstance(s, dict) and "seg_index" in s
    }
    segs_subs = {
        int(s["seg_index"]): list((s.get("editorial") or {}).get("sub_segments") or [])
        for s in (doc.get("segments") or [])
        if isinstance(s, dict) and "seg_index" in s
    }
    kept: list[JsonObject] = []
    changed = False
    for sr in srefs:
        if not isinstance(sr, dict):
            continue
        si = int(sr.get("seg_index") or 0)
        raw = segs_raw.get(si, "")
        t_mid = str(sr.get("target_maamar_id") or "")
        t_si_raw = sr.get("target_seg_index")
        t_si = int(t_si_raw) if isinstance(t_si_raw, int) else -1
        if mid and t_mid == mid and t_si == si:
            changed = True
            continue
        if sr.get("resolution_method") == "deterministic_idf_selfref":
            sr["resolution_method"] = "shared_source_plus_e5"
            changed = True
        anc = sr.get("source_anchor")
        if not isinstance(anc, dict) or not raw:
            kept.append(sr)
            continue
        cs = int(anc.get("char_start") or 0)
        ce = int(anc.get("char_end") or 0)
        if cs < 0 or ce <= cs or ce > len(raw):
            changed = True
            continue
        # Drop mid-word suffix false matches (e.g. 'אמש' inside 'אמשכם')
        if 0 < ce < len(raw) and ("א" <= raw[ce - 1] <= "ת") and ("א" <= raw[ce] <= "ת"):
            changed = True
            continue
        # Snap 1..2 letter valid proclitic slices on the left edge outward to the word start
        if 0 < cs < len(raw) and ("א" <= raw[cs - 1] <= "ת") and ("א" <= raw[cs] <= "ת"):
            w_start = cs
            while w_start > 0 and ("א" <= raw[w_start - 1] <= "ת"):
                w_start -= 1
            pref_slice = raw[w_start:cs]
            subs = segs_subs.get(si, [])
            same_sub = not subs or any(int(sb["raw_start"]) <= w_start and ce <= int(sb["raw_end"]) for sb in subs)
            if 1 <= len(pref_slice) <= 2 and is_valid_proclitic_prefix(pref_slice) and same_sub:
                anc["char_start"] = w_start
                anc["exact_text"] = raw[w_start:ce]
                changed = True
            else:
                changed = True
                continue
        ex_now = norm_quotes(str(anc.get("exact_text") or "")).strip()
        _mid_sr = str(doc.get("maamar_id") or "")
        # Consult AdaptiveLearningStore non_selfref_phrases & rejected_selfref_pairs
        _lrn_sr = get_cached_learning_store(learning_path)
        if not _lrn_sr.degraded and (
            ex_now in _lrn_sr.get_active_set("selfref", "non_selfref_phrases")
            or f"{_mid_sr}:{si}|{t_mid}" in _lrn_sr.get_active_set("selfref", "rejected_selfref_pairs")
        ):
            changed = True
            continue
        # Reject chronologically impossible forward self_refs (e.g. 5675 maamar pointing forward to 5678)
        _m_sy = re.search(r"-(56[78][0-9])-", _mid_sr)
        _m_ty = re.search(r"-(56[78][0-9])-", str(t_mid or ""))
        if _m_sy and _m_ty and int(_m_ty.group(1)) > int(_m_sy.group(1)):
            if feedback_events is not None and _mid_sr and t_mid:
                feedback_events.append(("selfref_reject", _mid_sr, f"{si}||{t_mid}||forward_year", ex_now))
            changed = True
            continue
        # Reject bare `בפ' <Parsha>` / `בפרשת <Parsha>` Torah-portion mentions unless an adaptive authorial discourse cue is in the same clause
        if re.match(r"^ו?ב?(?:פ'|פרשת)\s+[א-ת]+(?:\s+[א-ת]+)?$", ex_now):
            from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk as _load_sr_rx

            _cs_par = int(anc.get("char_start") or 0)
            _ce_par = int(anc.get("char_end") or 0)
            _par_left = re.split(r"[.,:;]", norm_quotes(raw[max(0, _cs_par - 36) : _cs_par]))[-1]
            _par_right = re.split(
                r'[.,:;]|\s+ו(?:כמו|כמ"ש|עי\x27|עיין|עוד|הנה)(?=$|\s|[.,:;])',
                norm_quotes(raw[_ce_par : min(len(raw), _ce_par + 24)]),
            )[0]
            _par_ctx = f"{_par_left} {_par_right}"
            _disc_rx = _load_sr_rx("selfref_authorial_discourse_cues_he", learning_path=learning_path)
            if not _disc_rx.search(_par_ctx):
                if feedback_events is not None and _mid_sr and t_mid:
                    feedback_events.append(("selfref_reject", _mid_sr, f"{si}||{t_mid}||torah_parsha_mention", ex_now))
                changed = True
                continue
        if ex_now in ("ביום הראשון", "וביום הראשון"):
            pre_ctx = norm_quotes(raw[max(0, int(anc.get("char_start") or 0) - 24) : int(anc.get("char_start") or 0)])
            if not re.search(r"(?:אמרנו|בארנו|ביארנו|דברנו|דיברנו|הגדנו|פרשנו|פירשנו|כתבנו)\s*$", pre_ctx):
                changed = True
                continue
        from smlib.hebrew_norm import strip_proclitic_prefix as _spp_tsr

        _et_hit = _spp_tsr(ex_now, ("אתמול", "אמש"), allow_leading_he_drop=False)
        if _et_hit is not None:
            if _et_hit[0] not in ("", "ו"):
                changed = True
                continue
            around_ctx = norm_quotes(
                raw[max(0, int(anc.get("char_start") or 0) - 28) : min(len(raw), int(anc.get("char_end") or 0) + 28)]
            )
            if not re.search(
                r'(?:אמרנו|בארנו|ביארנו|דברנו|דיברנו|הגדנו|פרשנו|פירשנו|כתבנו|הזכרנו|נתבאר|מבואר|כמ"ש)',
                around_ctx,
            ):
                changed = True
                continue
        if re.match(r"^ו?כמ\"ש\s+(?!ב?פ\'|ב?פרשת|לעיל|כבר|במק\"א|במקום)(?!ב[א-ת]{3,})[א-ת]+$", ex_now):
            changed = True
            continue
        dedup_key = (si, ex_now, t_mid, t_si)
        if any(
            (
                int(k_sr.get("seg_index") or 0),
                norm_quotes(str((k_sr.get("source_anchor") or {}).get("exact_text") or "")).strip(),
                str(k_sr.get("target_maamar_id") or ""),
                int(k_sr["target_seg_index"]) if isinstance(k_sr.get("target_seg_index"), int) else -1,
            )
            == dedup_key
            for k_sr in kept
        ):
            changed = True
            continue
        kept.append(sr)
    if len(kept) != len(srefs):
        doc["self_refs"] = kept
        changed = True
    return changed


def harvest_high_confidence_selfrefs(
    shard_docs: dict[str, JsonObject],
    con: sqlite3.Connection,
    *,
    store: AdaptiveLearningStore,
) -> tuple[int, set[str]]:
    """Deterministically ground high-confidence explicit inline self-references (`וכבר אמרנו...`, `וכבר פרשנו במקומו...`) across `shard_docs`."""
    all_units, direct_loc = _load_sm_corpus_units_adaptive(con, min_words=20)
    if not all_units:
        return 0, set()
    non_selfref = store.get_active_set("selfref", "non_selfref_phrases")
    rejected_pairs = store.get_active_set("selfref", "rejected_selfref_pairs")

    df: dict[str, int] = {}
    unit_stems: dict[str, set[str]] = {}
    unit_by_ref: dict[str, tuple[Any, ...]] = {}
    for row in all_units:
        u_ref = str(row[0])
        unit_by_ref[u_ref] = row
        stems = _selfref_stem_set(str(row[9] or row[10] or ""))
        unit_stems[u_ref] = stems
        for st in stems:
            df[st] = df.get(st, 0) + 1
    n_docs = max(1, len(all_units))

    added = 0
    changed_mids: set[str] = set()
    for mid, doc in sorted(shard_docs.items()):
        sec_id = str(doc.get("section_id") or "")
        yr_num = int((doc.get("year") or {}).get("numeric") or 0)
        prov_ref = str((doc.get("provenance") or {}).get("sefaria_ref") or "")
        src_ch_ref = str((doc.get("provenance") or {}).get("source_chapter_ref") or prov_ref)
        m_ch = re.search(r"(\d+)\s*$", src_ch_ref)
        cur_ch = int(m_ch.group(1)) if m_ch else 1
        own_seg_refs = {str(s.get("sefaria_segment_ref") or "").strip() for s in (doc.get("segments") or [])}
        own_seg_refs.update({prov_ref, src_ch_ref})
        own_seg_refs.discard("")

        existing_srefs: list[SelfRefEntryDict] = list(doc.get("self_refs") or [])
        did_add_mid = False
        for seg in doc.get("segments") or []:
            si = int(seg.get("seg_index") or 0)
            raw = str(seg.get("source_raw") or "")
            if not raw:
                continue
            subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
            cues = extract_self_ref_cues(raw, sec_id, learning_path=store.path)
            for cue in cues:
                cs, ce = cue.char_start, cue.char_end
                if ce <= cs or not cue.exact_text.strip():
                    continue
                norm_ex = _norm_selfref_phrase(cue.exact_text)
                if norm_ex in non_selfref:
                    continue
                # Only auto-ground explicit author-verb / named-section / BMAK callbacks (`פרשנו`, `אמרנו`, `ביארנו`, `במקומו`, `בפ' ...`)
                if not cue.explicit and not any(
                    v in norm_ex
                    for v in (
                        "אמרנו",
                        "פרשנו",
                        "פירשנו",
                        "בארנו",
                        "ביארנו",
                        "כתבנו",
                        "הזכרנו",
                        "דברנו",
                        "דיברנו",
                        "כתבתי",
                        "אמרתי",
                        "ביארתי",
                        "בארתי",
                        "פירשתי",
                        "פרשתי",
                        "הזכרתי",
                    )
                ):
                    continue
                if any(
                    int(sr.get("seg_index") or 0) == si
                    and max(cs, int((sr.get("source_anchor") or {}).get("char_start") or 0))
                    < min(ce, int((sr.get("source_anchor") or {}).get("char_end") or 0))
                    for sr in existing_srefs
                ):
                    continue
                if subs and not any(int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"]) for sb in subs):
                    continue
                enc_sb = (
                    next((sb for sb in subs if int(sb["raw_start"]) <= cs and ce <= int(sb["raw_end"])), None)
                    if subs
                    else None
                )
                sb_start = int(enc_sb["raw_start"]) if enc_sb else 0
                sb_end = int(enc_sb["raw_end"]) if enc_sb else len(raw)
                # Prefer the post-cue attributed thesis clause (`שהתולדות נמשכין...`, `הלשון מפוזר ומפורד באדם אחד...`)
                post_slice = raw[ce : min(sb_end, ce + 210)]
                m_stop = re.search(r"[.;:?]", post_slice[24:])
                if m_stop:
                    post_slice = post_slice[: 24 + m_stop.start() + 1]
                post_clean = _CUE_BOILERPLATE_RE.sub("", strip_diacritics(post_slice).lstrip(" ,:;-–—")).strip()
                thesis_q = post_clean if len(post_clean) >= 22 else _extract_thesis_query(raw, cs, ce, sb_start, sb_end)
                q_stems = {
                    st
                    for st in _selfref_stem_set(thesis_q)
                    if st not in _get_beit_abba_stop_stems() and (n_docs < 5 or df.get(st, 0) < n_docs * 0.38)
                }
                if len(q_stems) < 3:
                    continue
                q_weights = {st: math.log(1.0 + n_docs / max(1, df.get(st, 1))) for st in q_stems}
                q_tot_w = sum(q_weights.values()) or 1.0
                top_q_tot_w = sum(sorted(q_weights.values(), reverse=True)[:8]) or 1.0
                denom_w = top_q_tot_w if cue.kind == "named_section" else max(top_q_tot_w, q_tot_w * 0.72)

                best_hit: tuple[float, int, str] | None = None
                second_sc = 0.0
                for u_ref, row in unit_by_ref.items():
                    if u_ref in own_seg_refs or direct_loc.get(u_ref, ("", 0))[0] == mid:
                        continue
                    if f"{mid}:{si}|{u_ref}" in rejected_pairs:
                        continue
                    t_sec = str(row[1] or "")
                    t_ch_i = int(row[3] or 0)
                    t_yr = int(row[7] or 0)
                    if cue.kind == "named_section" and cue.target_sections and t_sec not in cue.target_sections:
                        continue
                    is_prior = is_chronologically_prior_sm(yr_num, sec_id, cur_ch, si, t_yr, t_sec, t_ch_i, 0)
                    if yr_num > 0 and t_yr > yr_num and cue.kind != "named_section":
                        continue
                    shared = q_stems & unit_stems.get(u_ref, set())
                    min_shared = 2 if cue.kind == "named_section" else 3
                    if len(shared) < min_shared:
                        continue
                    idf_cov = min(1.0, sum(q_weights[s] for s in shared) / denom_w)
                    struct_b = 0.24 if cue.kind == "named_section" else (0.12 if t_sec == sec_id else 0.04)
                    chron_b = 0.12 if is_prior else 0.0
                    sc = idf_cov + struct_b + chron_b
                    if best_hit is None or sc > best_hit[0]:
                        if best_hit is not None:
                            second_sc = max(second_sc, best_hit[0])
                        best_hit = (sc, len(shared), u_ref)
                    elif sc > second_sc:
                        second_sc = sc

                min_sc = 0.62 if cue.kind == "named_section" else 0.68
                if best_hit is None or best_hit[0] < min_sc or (best_hit[0] - second_sc) < 0.06:
                    continue
                chosen_ref = best_hit[2]
                c_row = unit_by_ref[chosen_ref]
                disp_he = _resolve_sm_display_ref(chosen_ref, str(c_row[2] or ""), str(c_row[6] or ""))
                exc_he = trim_word_boundary(str(c_row[9] or ""), 620)
                if not exc_he:
                    continue
                new_entry: SelfRefEntryDict = {
                    "self_ref_id": f"sref-{mid}-s{si:02d}-det{len(existing_srefs) + 1:02d}",
                    "seg_index": si,
                    "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": cue.exact_text},
                    "cue_kind": cue.kind,
                    "target_unit_ref": chosen_ref,
                    "display_ref_he": disp_he,
                    "sefaria_url": str(c_row[8] or ""),
                    "target_excerpt_he": exc_he,
                    "resolution_method": "shared_source_plus_e5",
                    "confidence": round(min(0.97, max(0.85, best_hit[0])), 3),
                }
                if chosen_ref in direct_loc and direct_loc[chosen_ref][0] in shard_docs:
                    new_entry["target_maamar_id"] = direct_loc[chosen_ref][0]
                    new_entry["target_seg_index"] = direct_loc[chosen_ref][1]
                existing_srefs.append(new_entry)
                did_add_mid = True
                added += 1

        if did_add_mid:
            existing_srefs.sort(
                key=lambda x: (
                    int(x["seg_index"]),
                    int(x["source_anchor"]["char_start"]),
                    int(x["source_anchor"]["char_end"]),
                )
            )
            doc["self_refs"] = existing_srefs
            changed_mids.add(mid)

    if added:
        backfill_assembled_selfref_targets(shard_docs)
    return added, changed_mids


def run_backfill_targets(shards_dir: Path | None = None) -> JsonObject:
    """Load all assembled shards, backfill `target_maamar_id`/`target_seg_index`, and write diffs atomically."""
    shards, _ = _load_assembled_map(shards_dir)
    docs_by_mid = {mid: doc for mid, (_sp, doc) in shards.items()}
    res = backfill_assembled_selfref_targets(docs_by_mid)
    for mid in sorted(res["changed_maamar_ids"]):
        sp, doc = shards[mid]
        atomic_write_json(sp, doc)
    print(
        f"Backfilled targets across {len(docs_by_mid)} shards: "
        f"changed_shards={len(res['changed_maamar_ids'])}, "
        f"self_refs_linked={res['self_refs_linked']}, parallels_linked={res['parallels_linked']}"
    )
    return res


def load_selfref_overrides(overrides_path: Path | None = None) -> dict[str, list[JsonObject]]:
    """Load curated `local_db/selfref_overrides.json` entries grouped by `maamar_id`."""
    p = Path(overrides_path) if overrides_path is not None else DEFAULT_OVERRIDES_PATH
    if not p.exists():
        return {}
    raw = json.loads(p.read_text(encoding="utf-8"))
    rows = raw.get("overrides", raw) if isinstance(raw, dict) else raw
    out: dict[str, list[JsonObject]] = defaultdict(list)
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("maamar_id"):
                out[str(row["maamar_id"])].append(row)
    return out


def merge_selfref_verdicts(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
    all_shards: bool = False,
    sections: set[str] | list[str] | str | None = None,
    shards_dir: Path | None = None,
    overrides_path: Path | None = None,
) -> int:
    cand_doc = json.loads((run_dir / "selfref_candidates.json").read_text(encoding="utf-8"))
    by_sid = {it["sref_id"]: it for it in cand_doc.get("items", [])}
    key_doc = json.loads((run_dir / "selfref_blind_key.json").read_text(encoding="utf-8"))
    blind_meta = key_doc["blind_items_meta"]
    chosen_by_sref = key_doc.get("chosen_by_sref") or {}

    verdicts = load_typed_verdicts_map(
        run_dir / "selfref_blind_verdicts",
        SelfRefBlindVerdict,
        pattern="srbverdict_*.json",
    )

    canary_bids = [bid for bid, m in sorted(blind_meta.items()) if m["is_canary"]]
    real_count = sum(1 for m in blind_meta.values() if not m["is_canary"])
    missing_canary_bids = [bid for bid in canary_bids if bid not in verdicts]
    gate(
        not missing_canary_bids,
        "selfref_blind_merge",
        "missing_canary_verdicts",
        f"Missing {len(missing_canary_bids)} Canary decoy verdict(s) in selfref_blind_merge: {missing_canary_bids[:5]}",
    )
    eval_canaries = [bid for bid in canary_bids if bid in verdicts]
    false_acc = [bid for bid in eval_canaries if verdicts[bid].is_canary_false_accept]
    enforce_canary_gate(
        len(eval_canaries),
        len(false_acc),
        max_rate=0.03,
        min_decoys=(1 if real_count > 0 else 0),
        stage="selfref_blind_merge",
    )

    shards, _ = _load_assembled_map(shards_dir)
    target_mids, target_secs = _resolve_run_scope(run_dir, sections, all_shards=all_shards)
    if target_mids is None and target_secs is None and cand_doc.get("scoped_maamar_ids"):
        scoped_from_cand = set(cand_doc["scoped_maamar_ids"])
        if scoped_from_cand and len(scoped_from_cand) < len(shards):
            target_mids = scoped_from_cand

    by_mid: dict[str, list[JsonObject]] = defaultdict(list)
    accepted = 0
    rejected = 0
    blind_rejected_audit: list[JsonObject] = []

    for bid, meta in sorted(blind_meta.items()):
        if meta["is_canary"]:
            continue
        gate(bid in verdicts, "selfref_blind_merge", "missing_verdict", f"Missing blind verdict for {bid}")
        v = verdicts[bid]
        it = by_sid[meta["sref_id"]]
        if not v.is_accepted:
            rejected += 1
            blind_rejected_audit.append(
                {
                    "sref_id": it["sref_id"],
                    "maamar_id": it["maamar_id"],
                    "seg_index": it["seg_index"],
                    "cue_kind": it["cue_kind"],
                    "exact_text": it["source_anchor"]["exact_text"],
                    "reason": "blind_rejected",
                }
            )
            continue
        chosen = chosen_by_sref.get(meta["sref_id"]) or it
        _sp, doc = shards[it["maamar_id"]]
        seg_obj = next((s for s in doc["segments"] if s["seg_index"] == it["seg_index"]), None)
        if not seg_obj:
            continue
        anc = it["source_anchor"]
        acs, ace = int(anc["char_start"]), int(anc["char_end"])
        seg_raw = seg_obj.get("source_raw", "")
        if not (0 <= acs < ace <= len(seg_raw)) or seg_raw[acs:ace] != anc["exact_text"]:
            continue
        subs = (seg_obj.get("editorial") or {}).get("sub_segments") or []
        if subs and not any(int(sb["raw_start"]) <= acs and ace <= int(sb["raw_end"]) for sb in subs):
            continue
        exc = (chosen.get("target_excerpt_he") or "").strip() or (chosen.get("display_ref_he") or "").strip()
        if not exc:
            continue
        entry: JsonObject = {
            "self_ref_id": it["sref_id"],
            "seg_index": it["seg_index"],
            "source_anchor": anc,
            "cue_kind": it["cue_kind"],
            "target_unit_ref": chosen["target_unit_ref"],
            "display_ref_he": chosen["display_ref_he"],
            "sefaria_url": chosen.get("sefaria_url", ""),
            "target_excerpt_he": exc,
            "resolution_method": "blind_verified",
            "confidence": max(0.85, min(0.98, float(chosen.get("score", it.get("score", 0.85))))),
        }
        if chosen.get("target_maamar_id"):
            entry["target_maamar_id"] = chosen["target_maamar_id"]
        if chosen.get("target_seg_index"):
            entry["target_seg_index"] = chosen["target_seg_index"]
        if it.get("shared_source_refs"):
            entry["shared_source_refs"] = it["shared_source_refs"]
        by_mid[it["maamar_id"]].append(entry)
        accepted += 1

    overrides_by_mid = load_selfref_overrides(overrides_path)
    docs_by_mid: dict[str, JsonObject] = {}
    prior_bytes: dict[str, bytes] = {mid: serialize_json_bytes(doc) for mid, (_sp, doc) in shards.items()}
    scoped_written_mids: set[str] = set()

    for mid, (_sp, doc) in sorted(shards.items()):
        docs_by_mid[mid] = doc
        in_scope = True
        if target_mids is not None:
            in_scope = mid in target_mids
        elif target_secs is not None:
            in_scope = str(doc.get("section_id") or "").lower() in target_secs
        if not in_scope and mid not in overrides_by_mid:
            continue

        scoped_written_mids.add(mid)
        raw_srefs = list(by_mid.get(mid, [])) if in_scope else list(doc.get("self_refs") or [])
        for ov in overrides_by_mid.get(mid, []):
            seg_o = next((s for s in doc.get("segments", []) if s["seg_index"] == ov.get("seg_index")), None)
            if not seg_o:
                continue
            cs_o, ce_o = int(ov.get("char_start", 0)), int(ov.get("char_end", 0))
            ex_o = str(ov.get("exact_text") or "")
            raw_o = seg_o.get("source_raw", "")
            if not (0 <= cs_o < ce_o <= len(raw_o)) or raw_o[cs_o:ce_o] != ex_o:
                continue
            ov_entry: JsonObject = {
                "self_ref_id": str(ov.get("self_ref_id") or f"sref-{mid}-ov-{len(raw_srefs) + 1:02d}"),
                "seg_index": int(ov["seg_index"]),
                "source_anchor": {"char_start": cs_o, "char_end": ce_o, "exact_text": ex_o},
                "cue_kind": str(ov.get("cue_kind") or "generic_self"),
                "target_unit_ref": str(ov["target_unit_ref"]),
                "display_ref_he": str(ov["display_ref_he"]),
                "sefaria_url": str(ov.get("sefaria_url") or ""),
                "target_excerpt_he": str(ov["target_excerpt_he"]),
                "resolution_method": str(ov.get("resolution_method") or "blind_verified"),
                "confidence": float(ov.get("confidence", 0.98)),
            }
            if ov.get("target_maamar_id"):
                ov_entry["target_maamar_id"] = str(ov["target_maamar_id"])
            if ov.get("target_seg_index"):
                ov_entry["target_seg_index"] = int(ov["target_seg_index"])
            raw_srefs.append(ov_entry)

        by_seg: dict[int, list[JsonObject]] = defaultdict(list)
        for sr in raw_srefs:
            by_seg[int(sr["seg_index"])].append(sr)
        kept_srefs: list[JsonObject] = []
        for _s_idx, group in sorted(by_seg.items()):
            ordered = sorted(group, key=lambda x: (-float(x["confidence"]), x["source_anchor"]["char_start"]))
            chosen_seg: list[JsonObject] = []
            for cand in ordered:
                c_s = int(cand["source_anchor"]["char_start"])
                c_e = int(cand["source_anchor"]["char_end"])
                if any(
                    max(c_s, int(k["source_anchor"]["char_start"])) < min(c_e, int(k["source_anchor"]["char_end"]))
                    for k in chosen_seg
                ):
                    continue
                chosen_seg.append(cand)
            kept_srefs.extend(chosen_seg)
        srefs = sorted(
            kept_srefs,
            key=lambda x: (x["seg_index"], x["source_anchor"]["char_start"], x["source_anchor"]["char_end"]),
        )
        if srefs:
            doc["self_refs"] = srefs
        else:
            doc.pop("self_refs", None)

    backfill_res = backfill_assembled_selfref_targets(docs_by_mid)
    to_write = scoped_written_mids | set(backfill_res["changed_maamar_ids"])
    for mid in sorted(to_write):
        if mid in shards:
            sp, doc = shards[mid]
            sync_shard_editorial(doc, create_if_missing=False)
            if serialize_json_bytes(doc) != prior_bytes.get(mid):
                atomic_write_json(sp, doc)

    # Emit unresolved self-reference audit report for this run
    missed_cues = list(cand_doc.get("missed_cues") or [])
    author_rejected = list(key_doc.get("author_rejected") or [])
    unresolved_items = missed_cues + author_rejected + blind_rejected_audit
    atomic_write_json(
        run_dir / "unresolved_self_refs.json",
        {
            "accepted": accepted,
            "missed_cues_count": len(missed_cues),
            "author_rejected_count": len(author_rejected),
            "blind_rejected_count": len(blind_rejected_audit),
            "unresolved_total": len(unresolved_items),
            "items": unresolved_items,
        },
    )

    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path)
    if eff_lp is not None:
        AdaptiveLearningStore.locked_update(
            eff_lp,
            lambda store: record_selfref_feedback(
                store,
                run_dir.name,
                by_sid=by_sid,
                blind_meta=blind_meta,
                verdicts=verdicts,
            ),
        )

    print(
        f"Merged self_refs across {len(scoped_written_mids)} scoped shard(s): "
        f"accepted={accepted}, rejected={rejected}, canaries_rejected={len(canary_bids)}, "
        f"backfilled_targets={backfill_res['self_refs_linked']}"
    )
    return 0


def extract_beit_abba_spans(text: str, *, max_chars: int = 280) -> list[tuple[str, str]]:
    """Extract `(cue_he, span_he)` statements following explicit Father/Avnei Nezer cues."""
    plain = _NIKUD_RE.sub("", text or "")
    out: list[tuple[str, str]] = []
    last_end = -1
    for m in BEIT_ABBA_CUE_RE.finditer(plain):
        if m.start() < last_end:
            continue
        end = min(len(plain), m.start() + max_chars)
        period = plain.find(". ", m.start() + 70, end)
        if period != -1:
            end = period + 1
        elif end < len(plain):
            sp = plain.rfind(" ", m.start() + 90, end)
            if sp != -1:
                end = sp
        span = re.sub(r"\s+", " ", plain[m.start() : end]).strip()
        if len(span) >= 35:
            cue = re.sub(r"\s+", " ", m.group(0)).strip()
            out.append((cue, span))
            last_end = m.start() + 90
    return out


def _beit_abba_features(span_he: str) -> tuple[list[str], set[str]]:
    """Return `(stems, shingle_features)` for MinHash LSH clustering."""
    words = [_strip_prefix_stem(w) for w in _norm_words(span_he) if len(w) >= 3]
    stems = [w for w in words if w not in _get_beit_abba_stop_stems() and len(w) >= 3]
    feats: set[str] = set()
    for i in range(len(stems)):
        feats.add(f"1:{stems[i]}")
        if i + 1 < len(stems):
            feats.add(f"2:{stems[i]}_{stems[i + 1]}")
        if i + 2 < len(stems):
            feats.add(f"3:{stems[i]}_{stems[i + 1]}_{stems[i + 2]}")
    return stems, feats


def _minhash64_signature(features: set[str]) -> tuple[int, ...]:
    """Compute deterministic 64-permutation MinHash signature using stdlib blake2b."""
    if not features:
        return tuple(_MINHASH_MASK for _ in range(64))
    base_hashes = [
        int.from_bytes(hashlib.blake2b(f.encode("utf-8"), digest_size=8).digest(), "little") for f in sorted(features)
    ]
    sig: list[int] = []
    for a, b in _MINHASH_SEEDS:
        mval = _MINHASH_MASK
        for h0 in base_hashes:
            hv = (a * h0 + b) & _MINHASH_MASK
            if hv < mval:
                mval = hv
        sig.append(mval)
    return tuple(sig)


def cluster_beit_abba_echoes(con: sqlite3.Connection) -> list[JsonObject]:
    """
    Cluster `אבי אדמו\"ר` / `אאמו\"ר` / `אבני נזר` teachings across all units
    in `shem_mishmuel_corpus` via 64-permutation MinHash LSH (16 bands x 4 rows),
    persist `beit_abba_echo_clusters` + `beit_abba_echo_members` in SQLite, and
    return the built clusters.
    """
    rows_13_bae, _ = _load_sm_corpus_units_adaptive(con, min_words=10)
    rows = [
        (r[0], r[1], r[2], r[3], r[6], r[7], r[12], r[9])
        for r in sorted(rows_13_bae, key=lambda x: (int(x[7] or 0), str(x[1] or ""), int(x[3] or 0), str(x[0] or "")))
        if any(k in str(r[9] or "") for k in ("אבי אדמו", "אבי אדומו", "אאמו", "אבא מארי", "אבני נזר", "אגלי טל"))
    ]

    spans: list[JsonObject] = []
    for uref, sec_id, sec_he, ch, yr_he, yr_num, _href, txt in rows:
        for cue, span in extract_beit_abba_spans(txt or ""):
            stems, feats = _beit_abba_features(span)
            unique_stems = set(stems)
            if len(unique_stems) < 4 or len(feats) < 6:
                continue
            spans.append(
                {
                    "idx": len(spans),
                    "unit_ref": uref,
                    "section_id": sec_id,
                    "section_title_he": sec_he or "",
                    "chapter": int(ch or 0),
                    "year_he": yr_he or "",
                    "year_num": int(yr_num or 0),
                    "he_ref": _resolve_sm_display_ref(uref, sec_he or "", yr_he or ""),
                    "cue_he": cue,
                    "span_he": span,
                    "stems": unique_stems,
                    "feats": feats,
                    "sig": _minhash64_signature(feats),
                }
            )

    # 32 bands x 2 rows (and 16x4 fallback) MinHash LSH candidate generation
    buckets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for sp in spans:
        sig = sp["sig"]
        idx = sp["idx"]
        for b in range(32):
            off = b * 2
            buckets[(b, sig[off], sig[off + 1])].append(idx)

    parent = list(range(len(spans)))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(x: int, y: int) -> None:
        rx, ry = _find(x), _find(y)
        if rx != ry:
            if rx < ry:
                parent[ry] = rx
            else:
                parent[rx] = ry

    seen_pairs: set[tuple[int, int]] = set()
    for bucket in buckets.values():
        if len(bucket) < 2 or len(bucket) > 40:
            continue
        for i in range(len(bucket)):
            ai = bucket[i]
            sa = spans[ai]
            for j in range(i + 1, len(bucket)):
                bi = bucket[j]
                if ai == bi:
                    continue
                pair = (ai, bi) if ai < bi else (bi, ai)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                sb = spans[bi]
                if sa["unit_ref"] == sb["unit_ref"]:
                    continue
                shared_stems = sa["stems"] & sb["stems"]
                if len(shared_stems) < 3:
                    continue
                inter = len(sa["feats"] & sb["feats"])
                union_sz = len(sa["feats"] | sb["feats"]) or 1
                jacc = inter / union_sz
                sig_matches = sum(1 for k in range(64) if sa["sig"][k] == sb["sig"][k])
                if (
                    jacc >= 0.14
                    or (len(shared_stems) >= 4 and inter >= 5)
                    or (jacc >= 0.10 and sig_matches >= 10 and len(shared_stems) >= 4)
                ):
                    _union(ai, bi)

    comps: dict[int, list[JsonObject]] = defaultdict(list)
    for sp in spans:
        comps[_find(sp["idx"])].append(sp)

    clusters: list[JsonObject] = []
    for members in comps.values():
        by_uref: dict[str, JsonObject] = {}
        for m in members:
            if m["unit_ref"] not in by_uref:
                by_uref[m["unit_ref"]] = m
        uniq = sorted(by_uref.values(), key=lambda m: (m["year_num"], m["section_id"], m["chapter"], m["unit_ref"]))
        if len(uniq) < 2:
            continue
        stem_counts: dict[str, int] = defaultdict(int)
        for m in uniq:
            for st in m["stems"]:
                stem_counts[st] += 1
        shared_stems = [
            st for st, cnt in sorted(stem_counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0])) if cnt >= 2
        ][:8]
        if len(shared_stems) < 3:
            continue
        # Pick representative span with highest count of shared stems
        rep = max(
            uniq,
            key=lambda m: (sum(1 for st in shared_stems if st in m["stems"]), -len(m["span_he"])),
        )
        cid_hash = hashlib.sha1("|".join(m["unit_ref"] for m in uniq).encode("utf-8")).hexdigest()[:10]
        cid = f"bae-{cid_hash}"
        parshiyos = {m["section_id"] for m in uniq}
        clusters.append(
            {
                "cluster_id": cid,
                "representative_he": rep["span_he"],
                "shared_stems": shared_stems,
                "member_count": len(uniq),
                "parshiyos_count": len(parshiyos),
                "members": [
                    {
                        "unit_ref": m["unit_ref"],
                        "section_id": m["section_id"],
                        "section_title_he": m["section_title_he"],
                        "chapter": m["chapter"],
                        "year_he": m["year_he"],
                        "year_num": m["year_num"],
                        "he_ref": m["he_ref"],
                        "cue_he": m["cue_he"],
                        "span_he": m["span_he"],
                    }
                    for m in uniq
                ],
            }
        )

    clusters.sort(key=lambda c: (-c["parshiyos_count"], -c["member_count"], c["cluster_id"]))

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS beit_abba_echo_clusters (
            cluster_id TEXT PRIMARY KEY,
            representative_he TEXT NOT NULL,
            stems_json TEXT NOT NULL,
            member_count INTEGER NOT NULL,
            parshiyos_count INTEGER NOT NULL,
            members_json TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS beit_abba_echo_members (
            unit_ref TEXT NOT NULL,
            cluster_id TEXT NOT NULL,
            section_id TEXT NOT NULL,
            span_he TEXT NOT NULL,
            cue_he TEXT NOT NULL,
            PRIMARY KEY (unit_ref, cluster_id)
        )
        """
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_bae_members_cluster ON beit_abba_echo_members(cluster_id)")
    con.execute("DELETE FROM beit_abba_echo_clusters")
    con.execute("DELETE FROM beit_abba_echo_members")
    for cl in clusters:
        con.execute(
            """
            INSERT INTO beit_abba_echo_clusters(cluster_id, representative_he, stems_json, member_count, parshiyos_count, members_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                cl["cluster_id"],
                cl["representative_he"],
                json.dumps(cl["shared_stems"], ensure_ascii=False),
                cl["member_count"],
                cl["parshiyos_count"],
                json.dumps(cl["members"], ensure_ascii=False),
            ),
        )
        for m in cl["members"]:
            con.execute(
                """
                INSERT OR IGNORE INTO beit_abba_echo_members(unit_ref, cluster_id, section_id, span_he, cue_he)
                VALUES (?, ?, ?, ?, ?)
                """,
                (m["unit_ref"], cl["cluster_id"], m["section_id"], m["span_he"], m["cue_he"]),
            )
    bump_sqlite_corpus_epoch(con)
    con.commit()
    ensure_sefaria_indexes(con)
    return clusters


def build_beit_abba_echo_clusters(db_path: Path | None = None) -> list[JsonObject]:
    """Connect to `db_path`, rebuild `beit_abba_echo_clusters`, and close cleanly."""
    eff_db_path = SQLITE_PATH if db_path is None else db_path
    with open_sqlite(eff_db_path) as con:
        return cluster_beit_abba_echoes(con)


def main() -> int:
    ap = argparse.ArgumentParser(description="Chronological & inline Shem MiShmuel self-reference resolver")
    ap.add_argument("--prepare-candidates", action="store_true")
    ap.add_argument("--prepare-author-batches", action="store_true")
    ap.add_argument("--prepare-blind", action="store_true")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--backfill-targets", action="store_true")
    ap.add_argument("--build-beit-abba-echoes", action="store_true")
    ap.add_argument(
        "--all-shards",
        action="store_true",
        help="Scan/merge all assembled shards even when <run_dir>/range_plan.json exists",
    )
    ap.add_argument("--sections", default=None, help="Optional comma-separated section_id filter")
    ap.add_argument("--learning-path", default=None, help="Optional override path to pipeline_learning.json")
    ap.add_argument("--run-dir", help="Explicit working directory under local_db/runs/<run_id>")
    args = ap.parse_args()

    if (
        args.prepare_candidates or args.prepare_author_batches or args.prepare_blind or args.merge
    ) and not args.run_dir:
        ap.error(
            "--run-dir is required for --prepare-candidates, --prepare-author-batches, --prepare-blind, and --merge"
        )

    run_path = Path(args.run_dir) if args.run_dir else None
    if (
        run_path is not None
        and not args.all_shards
        and not args.sections
        and (args.prepare_candidates or args.merge)
        and ((run_path / "range_plan.json").exists() or (run_path / "deterministic_packets.json").exists())
    ):
        print(
            f"[scope] Scoped to --run-dir {run_path.name} sections (pass --all-shards to scan full corpus)",
            flush=True,
        )

    lp = Path(args.learning_path) if args.learning_path else None
    did = False
    if args.build_beit_abba_echoes:
        clusters = build_beit_abba_echo_clusters()
        print(f"Built {len(clusters)} beit_abba_echo clusters in {SQLITE_PATH}")
        did = True
    if args.prepare_candidates:
        assert_run = Path(args.run_dir)
        prepare_inline_selfref_candidates(
            assert_run,
            learning_path=lp,
            all_shards=args.all_shards,
            sections=args.sections,
        )
        did = True
    if args.prepare_author_batches:
        prepare_selfref_author_batches(Path(args.run_dir))
        did = True
    if args.prepare_blind:
        prepare_selfref_blind(Path(args.run_dir))
        did = True
    if args.merge:
        merge_selfref_verdicts(
            Path(args.run_dir),
            learning_path=lp,
            all_shards=args.all_shards,
            sections=args.sections,
        )
        did = True
    if args.backfill_targets:
        run_backfill_targets()
        did = True
    if not did:
        ap.print_help()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
