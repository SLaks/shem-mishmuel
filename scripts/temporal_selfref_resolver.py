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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm  # noqa: E402
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore  # noqa: E402
from smlib.batching import derive_run_seed, pack_batches  # noqa: E402
from smlib.blind import enforce_canary_gate  # noqa: E402
from smlib.catalog import NODE_CATALOG  # noqa: E402
from smlib.hebrew_text import DIACRITICS_RE, strip_diacritics  # noqa: E402
from smlib.io import atomic_write_json, open_sqlite  # noqa: E402

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
LOCAL_DB = ROOT / "local_db"
LOGS_DIR = LOCAL_DB / "logs"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
MAX_BATCH_BYTES = 41_500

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
    r"(?:ב?זוהר|ב?זוה[\"״]ק|ב?זה[\"״]ק|ב?תקה[\"״]ז|ב?מדרש|ב?מד[\"״]ר|תנחומא|ילקוט|"
    r"רש[\"״]י|רמב[\"״]ן|רמב[\"״]ם|ספורנו|אור\s+החיים|תוס['׳]|ב?גמרא|ב?ש[\"״]ס|ירושלמי|"
    r"כלי\s+יקר|מהר[\"״]ל|אבני\s+נזר|שפת\s+אמת|בני\s+יששכר|פרי\s+צדיק|רשב[\"״]ם|"
    r"האריז[\"״]ל|האר[\"״]י|של[\"״]ה)\s*(?:של|ד|ש)?\s*$"
)

_PREV_SHABBAT_RE = re.compile(
    r"(?:בשבת\s+העבר|בפרשה\s+הקודמת|בשבוע\s+העבר|בשבת\s+שלפני\s+זה|בסדרא\s+הקודמת|"
    r"בפ['׳]\s+הקודמת|שבת\s+שעברה|בש[\"״]ק(?:\s+העבר)?)"
)
_PRIOR_MAAMAR_RE = re.compile(
    r"(?:במאמרים?\s+הקודמים?|במאמר\s+הקודם|בליל\s+[א-ח]['׳]|ביום\s+הראשון|ביום\s+א['׳]|"
    r"אתמול|אמש|במאמר\s+הראשון)"
)
_PREV_YEAR_RE = re.compile(
    r"(?:אשתקד|בשנה\s+שעברה|בשנה\s+העברה|לשנה\s+שעברה|בשנים\s+(?:קדומות|הקודמות|קדמוניות|עברו)|בכל\s+שנה)"
)
_SELF_V_STEMS = (
    r"(?:ביארנו|בארנו|אמרנו|דיברנו|דברנו|פירשנו|פרשנו|כתבנו|"
    r"הזכרנו|הארכנו|הוכחנו|יישבנו|ציינו|הבאנו|עמדנו|חילקנו)"
)
_AUTHOR_ACTION_RE = re.compile(
    rf"(?:כבר\s+{_SELF_V_STEMS}|"
    rf"{_SELF_V_STEMS}\s+(?:לעיל|בזה|כבר|גם|במק[\"״]א|במקום\s+אחר)|"
    rf"(?:כמו\s+ש|כאשר\s+|כפי\s+ש|שכבר\s+){_SELF_V_STEMS}(?:\s+(?:בזה|לעיל|במק[\"״]א))?|"
    rf"(?:ש)?נתבאר\s+(?:אצלינו|אצלנו|לעיל|במק[\"״]א|במקום\s+אחר)|"
    rf"כמ[\"״]ש\s+(?:לעיל|כבר)|כמש[\"״]ל|במק[\"״]א|במקום\s+אחר|לעיל\s+ב)"
)
_NAMED_SEC_ALT = "|".join(re.escape(al_he) for al_he, _sid in _SECTION_ALIAS_PAIRS)
_NAMED_SECTION_CUE_RE = re.compile(
    rf"(?:ו?(?:ב|ל|מ|כ)?(?:פ['׳]\s*|פרשת\s+|שבת\s+|חג\s+|יום\s+|ליל\s+|סדר\s+|מאמר\s+)|"
    rf"(?:כבר\s+(?:אמרנו|בארנו|ביארנו|כתבנו|דברנו|דיברנו|פרשנו|פירשנו|הזכרנו)|כמ[\"״]ש|לעיל)\s+ב?)({_NAMED_SEC_ALT})(?=\s|[.,;:?!)\-\n]|$)"
)

BEIT_ABBA_CUE_RE = re.compile(
    r'(?:אבי\s+אדמו["״]ר(?:\s+זצוק["״]ל)?|אאמו["״]ר(?:\s+זצוק["״]ל)?|'
    r'מפי\s+אבא\s+מארי|אבא\s+מארי(?:\s+ז["״]ל)?|אבני\s+נזר|אגלי\s+טל)'
)
_BEIT_ABBA_STOP_STEMS = frozenset(
    {
        "אדמור",
        "אאמור",
        "אבי",
        "אבא",
        "מארי",
        "זצל",
        "זצוקל",
        "עכל",
        "וכו",
        "אבני",
        "נזר",
        "אגלי",
        "שמעתי",
        "אמר",
        "אומר",
        "פירש",
        "ביאר",
        "באר",
        "כתב",
        "הגיד",
        "כמו",
        "שכתוב",
        "שנאמר",
        "בזה",
        "היינו",
        "ענין",
        "עניין",
        "אלא",
        "אבל",
        "שהרי",
        "כיון",
        "מכל",
        "מקום",
        "אפשר",
        "לומר",
        "נראה",
        "דבר",
        "יודע",
        "בענין",
        "להבין",
        "דהנה",
        "והנה",
        "שיש",
        "מזה",
        "לפי",
    }
)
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


def _norm_words(text: str) -> list[str]:
    s = _NIKUD_RE.sub("", text or "").replace('"', "").replace("״", "")
    s = _PUNCT_RE.sub(" ", s)
    return [w for w in s.split() if len(w) >= 2]


def _strip_prefix_stem(word: str) -> str:
    w = word
    if len(w) >= 5 and w[0] in ("ו", "ה", "ב", "ל", "כ", "מ", "ש"):
        w = w[1:]
    for suf in ("ים", "ות", "יה", "הו"):
        if len(w) >= 5 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    return w


def extract_self_ref_cues(unit_text: str, current_section_id: str) -> list[TemporalCue]:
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

    def _add_cue(pos: int, end: int, kind: str, targets: list[str], explicit: bool) -> None:
        snippet = re.sub(r"\s+", " ", plain[max(0, pos - 4) : min(len(plain), end + 12)]).strip()
        if (pos // 10, kind) in seen_spans:
            return
        seen_spans.add((pos // 10, kind))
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

    for m in _NAMED_SECTION_CUE_RE.finditer(plain):
        ctx_before = plain[max(0, m.start() - 32) : m.start()]
        if _EXTERNAL_MENTION_GUARD_RE.search(ctx_before):
            continue
        matched_sec = re.sub(r"\s+", " ", m.group(1)).strip()
        near_win = plain[max(0, m.start() - 48) : min(len(plain), m.end() + 24)]
        has_action = bool(_AUTHOR_ACTION_RE.search(near_win))
        if not has_action and not any(k in near_win for k in ("כבר", "לעיל", "במאמר", 'כמ"ש', "כמ״ש")):
            continue
        for al_he, sid in _SECTION_ALIAS_PAIRS:
            if matched_sec == al_he:
                if sid != current_section_id or has_action:
                    _add_cue(m.start(), m.end(), "named_section", [sid], explicit=True)
                break

    for m in _AUTHOR_ACTION_RE.finditer(plain):
        if _EXTERNAL_MENTION_GUARD_RE.search(plain[max(0, m.start() - 28) : m.start()]):
            continue
        if any(abs(existing_k[0] - (m.start() // 10)) <= 2 for existing_k in seen_spans):
            continue
        near_targets = [current_section_id]
        if current_section_id in _PARSHA_PREV:
            near_targets.append(_PARSHA_PREV[current_section_id])
        near_targets.extend(MOED_PREDECESSORS.get(current_section_id, []))
        _add_cue(m.start(), m.end(), "generic_self", list(dict.fromkeys(near_targets)), explicit=False)

    return cues


def _predecessor_sections(section_id: str) -> list[str]:
    out = [section_id]
    if section_id in _PARSHA_PREV:
        p1 = _PARSHA_PREV[section_id]
        out.append(p1)
        if p1 in _PARSHA_PREV:
            out.append(_PARSHA_PREV[p1])
    out.extend(MOED_PREDECESSORS.get(section_id, []))
    return list(dict.fromkeys(out))


def resolve_self_refs_for_unit(
    conn: sqlite3.Connection,
    *,
    unit_ref: str,
    section_id: str,
    year_num: int,
    chapter: int,
    unit_text: str,
    top_k: int = 8,
) -> list[dict[str, Any]]:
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

    all_rows = conn.execute(
        """SELECT unit_ref, section_id, section_title_he, chapter, year_he, year_num,
                  occasion_he, sefaria_url, he_text, he_consonants, word_count, he_ref
           FROM shem_mishmuel_corpus
           WHERE unit_ref != ? AND word_count >= 25""",
        (unit_ref,),
    ).fetchall()
    if not all_rows:
        return []

    # Build corpus IDF over stemmed consonants for sharp cue-following matching
    df: dict[str, int] = {}
    doc_stems: dict[str, set[str]] = {}
    for row in all_rows:
        u_r = row[0]
        stems = {_strip_prefix_stem(w) for w in (row[9] or "").split() if len(w) >= 3}
        doc_stems[u_r] = stems
        for st in stems:
            df[st] = df.get(st, 0) + 1
    n_docs = max(1, len(all_rows))

    explicit_cues = [c for c in cues if c.explicit]
    active_cues = explicit_cues if explicit_cues else cues[:2]

    best_by_ref: dict[str, dict[str, Any]] = {}
    section_ord_map = {meta[0]: meta[3] for meta in NODE_CATALOG.values()}
    cur_sec_ord = section_ord_map.get(section_id, 50)

    for cue in active_cues:
        q_tokens = _norm_words(cue.follow_text or unit_text[:320])
        q_stems = {_strip_prefix_stem(w) for w in q_tokens if len(w) >= 3}
        q_weights = {
            st: math.log(1.0 + n_docs / max(1, df.get(st, 1)))
            for st in q_stems
            if n_docs < 5 or df.get(st, 0) < n_docs * 0.45
        }
        q_total_w = sum(q_weights.values()) or 1.0

        for row in all_rows:
            (t_ref, t_sec, t_sec_he, t_ch, t_yr_he, t_yr_num, t_occ, t_url, t_text, _t_cons, _wc, t_href) = row
            t_yr = int(t_yr_num or 0)
            t_ch_i = int(t_ch or 0)

            # Strictly chronological validity per cue kind: target must be chronologically PRIOR or valid
            is_prior_year = 0 < t_yr < year_num
            is_same_year = year_num > 0 and t_yr == year_num
            if cue.kind == "prev_year" and not is_prior_year:
                continue
            if cue.kind == "prior_maamar":
                if not (t_sec == section_id and is_same_year and t_ch_i < chapter):
                    continue
            elif cue.kind == "prev_parsha":
                if cue.target_sections and t_sec not in cue.target_sections:
                    continue
                if year_num > 0 and t_yr > year_num:
                    continue
                if (
                    is_same_year
                    and section_ord_map.get(t_sec, 0) >= cur_sec_ord
                    and t_sec not in MOED_PREDECESSORS.get(section_id, [])
                ):
                    continue
            elif cue.kind == "named_section":
                if t_sec not in cue.target_sections:
                    continue
                if year_num > 0 and t_yr > year_num:
                    continue
            else:  # generic_self
                if t_sec not in _predecessor_sections(section_id):
                    continue
                if year_num > 0 and t_yr > year_num:
                    continue
                if is_same_year and t_sec == section_id and t_ch_i >= chapter:
                    continue

            t_stems = doc_stems.get(t_ref, set())
            matched_w = sum(w for st, w in q_weights.items() if st in t_stems)
            idf_ratio = matched_w / q_total_w

            min_idf = 0.08 if cue.explicit else 0.18
            if idf_ratio < min_idf:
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

            score = round(min(2.5, struct_bonus + 1.8 * idf_ratio), 3)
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
                    "target_he_ref": t_href or f"שם משמואל, {t_sec_he}",
                    "target_excerpt_he": (t_text or "")[:850],
                    "target_year_he": t_yr_he or "",
                    "target_year_num": t_yr,
                    "explicit_author_self_ref": cue.explicit,
                    "self_ref_cue_he": cue.cue_he,
                    "score": score,
                    "cue_kind": cue.kind,
                }

    ranked = sorted(best_by_ref.values(), key=lambda d: -d["score"])
    return ranked[:top_k]


def _load_assembled_map() -> tuple[dict[str, tuple[Path, dict[str, Any]]], dict[str, tuple[str, int]]]:
    """Map Sefaria ref -> `(maamar_id, seg_index)` for all assembled shards."""
    shards: dict[str, tuple[Path, dict[str, Any]]] = {}
    ref_to_shard: dict[str, tuple[str, int]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shards[mid] = (sp, doc)
        for seg in doc.get("segments", []):
            sref = (seg.get("sefaria_segment_ref") or "").strip()
            if sref:
                ref_to_shard[sref] = (mid, int(seg["seg_index"]))
                # Also map parent unit_ref prefix e.g. "Shem MiShmuel, Vayeshev, ..." -> base chapter
        prov_ref = (doc.get("provenance", {}).get("sefaria_ref") or "").strip()
        if prov_ref and prov_ref not in ref_to_shard:
            first_body = next(
                (int(s["seg_index"]) for s in doc.get("segments", []) if s.get("discourse_role") != "year_header"),
                1,
            )
            ref_to_shard[prov_ref] = (mid, first_body)
    return shards, ref_to_shard


def _find_shared_citation_refs(doc: dict[str, Any], seg_idx: int, cue_ce: int, follow_len: int = 240) -> list[str]:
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


def _effective_learning_path(
    run_dir: Path | None,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> Path | None:
    if not use_learning:
        return None
    if learning_path is not None:
        return Path(learning_path)
    if run_dir is not None:
        try:
            if Path(run_dir).resolve().is_relative_to(ROOT.resolve()):
                return DEFAULT_LEARNING_PATH
        except OSError:
            pass
    return None


def _norm_selfref_phrase(text: str) -> str:
    return " ".join(strip_diacritics(text or "").split())


def prepare_inline_selfref_candidates(
    run_dir: Path,
    use_dense: bool = True,
    *,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> int:
    """
    Extract inline self-reference spans across all shards, resolve chronological candidates via
    same-maamar scan + shared-source pivot + Dense E5 + rare-IDF stem scoring, and pack blind batches.
    """
    run_dir.mkdir(parents=True, exist_ok=True)
    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path, use_learning=use_learning)
    store = AdaptiveLearningStore.load(eff_lp) if eff_lp and eff_lp.exists() else None
    non_selfref_phrases = store.get_active_set("selfref", "non_selfref_phrases") if store else set()
    rejected_selfref_pairs = store.get_active_set("selfref", "rejected_selfref_pairs") if store else set()
    shards, ref_to_shard = _load_assembled_map()
    with open_sqlite(SQLITE_PATH, readonly=True) as con:
        all_units = con.execute(
            """SELECT unit_ref, section_id, section_title_he, chapter, start_seg, end_seg,
                      year_he, year_num, sefaria_url, he_text, he_consonants, word_count, he_ref
               FROM shem_mishmuel_corpus WHERE word_count >= 25"""
        ).fetchall()
        return _prepare_candidates_with_con(
            con,
            run_dir=run_dir,
            use_dense=use_dense,
            non_selfref_phrases=non_selfref_phrases,
            rejected_selfref_pairs=rejected_selfref_pairs,
            shards=shards,
            ref_to_shard=ref_to_shard,
            all_units=all_units,
        )


def _prepare_candidates_with_con(
    con: sqlite3.Connection,
    *,
    run_dir: Path,
    use_dense: bool,
    non_selfref_phrases: set[str],
    rejected_selfref_pairs: set[str],
    shards: dict[str, tuple[Path, dict[str, Any]]],
    ref_to_shard: dict[str, tuple[str, int]],
    all_units: list[tuple[Any, ...]],
) -> int:
    unit_by_ref = {r[0]: r for r in all_units}
    section_ord_map = {meta[0]: meta[3] for meta in NODE_CATALOG.values()}

    # Build IDF stems across all 2,722 Shem MiShmuel units
    df: dict[str, int] = {}
    unit_stems: dict[str, set[str]] = {}
    for row in all_units:
        stems = {_strip_prefix_stem(w) for w in (row[10] or "").split() if len(w) >= 3}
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

    candidates_out: list[dict[str, Any]] = []
    seq = 0

    for mid, (_sp, doc) in sorted(shards.items()):
        sec_id = doc["section_id"]
        yr_num = int((doc.get("year") or {}).get("numeric") or 0)
        cur_ord = section_ord_map.get(sec_id, 50)
        prov_ref = (doc.get("provenance") or {}).get("sefaria_ref") or ""
        src_ch_ref = (doc.get("provenance") or {}).get("source_chapter_ref") or prov_ref
        # Estimate chapter from source_chapter_ref or provenance
        m_ch = re.search(r"(\d+)\s*$", src_ch_ref)
        cur_ch = int(m_ch.group(1)) if m_ch else 1

        # Build chronological valid unit set
        for seg in doc.get("segments", []):
            si = int(seg["seg_index"])
            raw = seg.get("source_raw", "")
            subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
            cues = extract_self_ref_cues(raw, sec_id)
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
                # Keep from last sentence terminator in pre_raw so preceding claim is captured cleanly
                last_sep = max(pre_raw.rfind("."), pre_raw.rfind(";"), pre_raw.rfind("?"))
                if last_sep != -1:
                    pre_raw = pre_raw[last_sep + 1 :]
                post_raw = raw[ce : min(sb_end, ce + 220)]
                m_dot = re.search(r"[.;?]", post_raw[35:])
                if m_dot:
                    post_raw = post_raw[: 35 + m_dot.start() + 1]

                combined_window = f"{pre_raw.strip()} {post_raw.strip()}".strip()
                q_tokens = _norm_words(combined_window or raw[max(sb_start, cs - 60) : min(sb_end, ce + 160)])
                q_stems = {_strip_prefix_stem(w) for w in q_tokens if len(w) >= 3}
                q_weights = {
                    st: math.log(1.0 + n_docs / max(1, df.get(st, 1)))
                    for st in q_stems
                    if df.get(st, 0) < n_docs * 0.42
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
                                    "display_ref_he": f"לעיל במאמר זה (אות {hrr_gematria(best_same[1])})"
                                    if best_same[1]
                                    else "לעיל במאמר זה",
                                    "sefaria_url": doc["provenance"]["sefaria_url"],
                                    "target_excerpt_he": best_same[2],
                                    "resolution_method": "same_maamar_scan",
                                    "shared_source_refs": shared_cits,
                                    "score": round(best_same[0], 3),
                                }
                            )
                            continue

                # Filter valid chronologically prior units across ALL 68 sections
                valid_refs: set[str] = set()
                for row in all_units:
                    u_ref, t_sec, _tshe, t_ch, _ss, _es, _tyh, t_yr_raw, *_rest = row
                    if u_ref == prov_ref or u_ref == src_ch_ref:
                        continue
                    t_yr = int(t_yr_raw or 0)
                    t_ch_i = int(t_ch or 0)
                    if yr_num > 0 and t_yr > yr_num:
                        continue
                    is_prior_year = 0 < t_yr < yr_num
                    is_same_year = yr_num > 0 and t_yr == yr_num
                    if cue.kind == "prev_year" and not is_prior_year:
                        continue
                    if cue.kind == "prior_maamar":
                        if not (t_sec == sec_id and is_same_year and t_ch_i < cur_ch):
                            continue
                    elif cue.kind == "prev_parsha":
                        if cue.target_sections and t_sec not in cue.target_sections:
                            continue
                        if (
                            is_same_year
                            and section_ord_map.get(t_sec, 0) >= cur_ord
                            and t_sec not in MOED_PREDECESSORS.get(sec_id, [])
                        ):
                            continue
                    elif cue.kind == "named_section":
                        if t_sec not in cue.target_sections:
                            continue
                        if is_same_year and t_sec == sec_id and t_ch_i >= cur_ch:
                            continue
                    else:
                        # For במק"א / generic_self: allow all chronologically earlier sections!
                        if is_same_year and t_sec == sec_id and t_ch_i >= cur_ch:
                            continue
                        if (
                            is_same_year
                            and section_ord_map.get(t_sec, 0) > cur_ord
                            and t_sec not in MOED_PREDECESSORS.get(sec_id, [])
                        ):
                            continue
                    valid_refs.add(u_ref)

                if not valid_refs:
                    continue

                dense_scores: dict[str, float] = {}
                if use_dense:
                    try:
                        import semantic_embeddings as se

                        dense_scores = {
                            rk: dsc
                            for dsc, rk in se.search_shem_mishmuel_dense(
                                con,
                                combined_window or raw[max(sb_start, cs - 40) : min(sb_end, ce + 200)],
                                allowed_refs=valid_refs,
                                top_k=16,
                                min_score=None,
                            )
                        }
                    except Exception:
                        pass

                # Combine Signal 1 (shared citation boost), Signal 2 (E5 dense), Signal 3 (IDF stems + struct bonus)
                scored_cands: list[tuple[float, str]] = []
                shared_mids = set()
                for sref_c in shared_cits:
                    shared_mids |= ref_to_sh_mids.get(sref_c, set())
                shared_mids.discard(mid)

                cand_pool = set(dense_scores.keys())
                # Also score top IDF matches across valid_refs
                for u_ref in valid_refs:
                    t_stems = unit_stems.get(u_ref, set())
                    mw = sum(w for st, w in q_weights.items() if st in t_stems) / q_tot_w
                    if mw >= 0.16 or u_ref in cand_pool:
                        row = unit_by_ref[u_ref]
                        t_sec, t_yr, t_ch = row[1], int(row[7] or 0), int(row[3] or 0)
                        d_sc = dense_scores.get(u_ref, 0.0)
                        struct_b = 0.0
                        if cue.kind == "prior_maamar" and t_sec == sec_id:
                            struct_b = 0.25
                        elif cue.kind == "prev_parsha" and t_sec in _predecessor_sections(sec_id):
                            struct_b = 0.22
                        elif cue.kind == "named_section":
                            struct_b = 0.28
                        elif t_sec in _predecessor_sections(sec_id):
                            struct_b = 0.10
                        # Shared source boost if mapped to an assembled shard sharing citations
                        t_mid, _t_seg = _resolve_target_shard(u_ref, ref_to_shard, shards, row)
                        cit_b = 0.28 if (t_mid and t_mid in shared_mids) else 0.0
                        tot = 0.55 * d_sc + 0.50 * min(1.0, mw) + struct_b + cit_b
                        if tot >= 0.42:
                            scored_cands.append((tot, u_ref))

                scored_cands.sort(key=lambda x: -x[0])
                filtered_cands = [
                    (sc, uref) for sc, uref in scored_cands if f"{mid}:{si}|{uref}" not in rejected_selfref_pairs
                ]
                if not filtered_cands:
                    continue
                top_sc, top_ref = filtered_cands[0]
                row = unit_by_ref[top_ref]
                t_mid, t_seg = _resolve_target_shard(top_ref, ref_to_shard, shards, row)
                method = "shared_source_plus_e5" if (t_mid and t_mid in shared_mids) else "temporal_e5_hybrid"

                seq += 1
                disp = row[12] or f"שם משמואל, {row[2]} ({row[6]})"
                exc = (row[9] or "")[:650]
                item: dict[str, Any] = {
                    "sref_id": f"sref-{mid}-s{si:02d}-{seq:03d}",
                    "maamar_id": mid,
                    "seg_index": si,
                    "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": cue.exact_text},
                    "cue_kind": cue.kind,
                    "follow_he": combined_window,
                    "target_unit_ref": top_ref,
                    "display_ref_he": disp,
                    "sefaria_url": row[8] or "",
                    "target_excerpt_he": exc,
                    "resolution_method": method,
                    "shared_source_refs": shared_cits,
                    "score": round(top_sc, 3),
                }
                if t_mid:
                    item["target_maamar_id"] = t_mid
                    item["target_seg_index"] = t_seg or 1
                candidates_out.append(item)

    atomic_write_json(run_dir / "selfref_candidates.json", {"items": candidates_out})
    print(f"Extracted {len(candidates_out)} self-reference candidates -> {run_dir / 'selfref_candidates.json'}")
    return 0


def hrr_gematria(n: int) -> str:
    import hebrew_ref_resolver as hrr

    return hrr.int_to_hebrew_gematria(n)


def _resolve_target_shard(
    unit_ref: str,
    ref_to_shard: dict[str, tuple[str, int]],
    shards: dict[str, tuple[Path, dict[str, Any]]],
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


def prepare_selfref_blind(run_dir: Path, canary_seed: int | None = None) -> int:
    cand_doc = json.loads((run_dir / "selfref_candidates.json").read_text(encoding="utf-8"))
    items = cand_doc.get("items", [])
    shards, _ = _load_assembled_map()
    with open_sqlite(SQLITE_PATH, readonly=True) as con:
        pool = con.execute(
            "SELECT unit_ref, section_title_he, he_text, he_ref FROM shem_mishmuel_corpus WHERE word_count >= 35 LIMIT 400"
        ).fetchall()

    blind_dir = run_dir / "selfref_blind_batches"
    blind_dir.mkdir(parents=True, exist_ok=True)
    for f in blind_dir.glob("*.json"):
        f.unlink()

    seed = canary_seed if canary_seed is not None else derive_run_seed(run_dir.name, "selfref_blind")
    rng = random.Random(seed)
    blind_meta: dict[str, dict[str, Any]] = {}
    blind_items: list[dict[str, Any]] = []
    seq = 0

    for it in items:
        seq += 1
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
                "candidate_ref_he": it["display_ref_he"],
                "candidate_text_he": it["target_excerpt_he"],
            }
        )

        if seq % 9 == 0 and pool:
            dec = rng.choice(pool)
            if dec[0] != it["target_unit_ref"]:
                cbid = f"srb-canary-{seq:04d}"
                blind_meta[cbid] = {"is_canary": True, "sref_id": f"canary-{it['sref_id']}"}
                blind_items.append(
                    {
                        "blind_id": cbid,
                        "sm_passage_he": sm_ctx,
                        "candidate_ref_he": dec[3] or f"שם משמואל, {dec[1]}",
                        "candidate_text_he": (dec[2] or "")[:560],
                    }
                )

    rng.shuffle(blind_items)
    atomic_write_json(run_dir / "selfref_blind_key.json", {"blind_items_meta": blind_meta})

    batches = pack_batches(blind_items, target_bytes=MAX_BATCH_BYTES, max_bytes=44_800, min_tail_items=2)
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
    by_sid: dict[str, dict[str, Any]],
    blind_meta: dict[str, dict[str, Any]],
    verdicts: dict[str, dict[str, Any]],
    force_replay: bool = False,
) -> dict[str, Any]:
    """Record post-Canary self-reference blind verdicts into `store`."""
    if store.has_applied_run("selfref", run_id) and not force_replay:
        return {"skipped": True, "reason": "already_applied"}

    recorded = 0
    for bid, meta in sorted(blind_meta.items()):
        if meta.get("is_canary"):
            continue
        v = verdicts.get(bid)
        if not v:
            continue
        it = by_sid.get(str(meta.get("sref_id") or ""))
        if not it:
            continue
        is_acc = v.get("verdict") == "accepted"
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

    store.mark_run_applied("selfref", run_id)
    return {"skipped": False, "recorded": recorded}


def merge_selfref_verdicts(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> int:
    cand_doc = json.loads((run_dir / "selfref_candidates.json").read_text(encoding="utf-8"))
    by_sid = {it["sref_id"]: it for it in cand_doc.get("items", [])}
    blind_meta = json.loads((run_dir / "selfref_blind_key.json").read_text(encoding="utf-8"))["blind_items_meta"]

    verdicts: dict[str, dict[str, Any]] = {}
    for vf in sorted((run_dir / "selfref_blind_verdicts").glob("srbverdict_*.json")):
        vd = json.loads(vf.read_text(encoding="utf-8"))
        rows = vd if isinstance(vd, list) else vd.get("verdicts", [])
        for r in rows:
            bid = r.get("blind_id") or r.get("bid")
            if bid:
                verdicts[bid] = r

    canary_bids = [bid for bid, m in blind_meta.items() if m["is_canary"]]
    false_acc = [bid for bid in canary_bids if verdicts.get(bid, {}).get("verdict") == "accepted"]
    enforce_canary_gate(
        len(canary_bids),
        len(false_acc),
        max_rate=0.03,
        stage="selfref_blind_merge",
        log_path=LOGS_DIR / "pipeline_issues.jsonl",
    )

    shards, _ = _load_assembled_map()
    by_mid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    accepted = 0
    rejected = 0

    for bid, meta in sorted(blind_meta.items()):
        if meta["is_canary"]:
            continue
        v = verdicts[bid]
        if v.get("verdict") != "accepted":
            rejected += 1
            continue
        it = by_sid[meta["sref_id"]]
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
        exc = (it.get("target_excerpt_he") or "").strip() or (it.get("display_ref_he") or "").strip()
        if not exc:
            continue
        entry: dict[str, Any] = {
            "self_ref_id": it["sref_id"],
            "seg_index": it["seg_index"],
            "source_anchor": anc,
            "cue_kind": it["cue_kind"],
            "target_unit_ref": it["target_unit_ref"],
            "display_ref_he": it["display_ref_he"],
            "sefaria_url": it["sefaria_url"],
            "target_excerpt_he": exc,
            "resolution_method": "blind_verified",
            "confidence": max(0.85, min(0.98, float(it["score"]))),
        }
        if it.get("target_maamar_id"):
            entry["target_maamar_id"] = it["target_maamar_id"]
        if it.get("target_seg_index"):
            entry["target_seg_index"] = it["target_seg_index"]
        if it.get("shared_source_refs"):
            entry["shared_source_refs"] = it["shared_source_refs"]
        by_mid[it["maamar_id"]].append(entry)
        accepted += 1

    for mid, (sp, doc) in sorted(shards.items()):
        # Deduplicate overlapping anchors within the same segment, keeping higher confidence
        raw_srefs = by_mid.get(mid, [])
        by_seg: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for sr in raw_srefs:
            by_seg[int(sr["seg_index"])].append(sr)
        kept_srefs: list[dict[str, Any]] = []
        for _s_idx, group in sorted(by_seg.items()):
            ordered = sorted(group, key=lambda x: (-float(x["confidence"]), x["source_anchor"]["char_start"]))
            chosen_seg: list[dict[str, Any]] = []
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
        atomic_write_json(sp, doc)

    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path, use_learning=use_learning)
    if eff_lp is not None:
        store = AdaptiveLearningStore.load(eff_lp)
        record_selfref_feedback(
            store,
            run_dir.name,
            by_sid=by_sid,
            blind_meta=blind_meta,
            verdicts=verdicts,
        )
        store.save()

    print(
        f"Merged self_refs across {len(shards)} shards: accepted={accepted}, rejected={rejected}, canaries_rejected={len(canary_bids)}"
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
    stems = [w for w in words if w not in _BEIT_ABBA_STOP_STEMS and len(w) >= 3]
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


def cluster_beit_abba_echoes(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """
    Cluster `אבי אדמו\"ר` / `אאמו\"ר` / `אבני נזר` teachings across all units
    in `shem_mishmuel_corpus` via 64-permutation MinHash LSH (16 bands x 4 rows),
    persist `beit_abba_echo_clusters` + `beit_abba_echo_members` in SQLite, and
    return the built clusters.
    """
    rows = con.execute(
        """
        SELECT unit_ref, section_id, section_title_he, chapter, year_he, year_num, he_ref, he_text
        FROM shem_mishmuel_corpus
        WHERE he_text LIKE '%אבי אדמו%'
           OR he_text LIKE '%אאמו%'
           OR he_text LIKE '%אבא מארי%'
           OR he_text LIKE '%אבני נזר%'
           OR he_text LIKE '%אגלי טל%'
        ORDER BY year_num, section_id, chapter, unit_ref
        """
    ).fetchall()

    spans: list[dict[str, Any]] = []
    for uref, sec_id, sec_he, ch, yr_he, yr_num, href, txt in rows:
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
                    "he_ref": href or "",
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

    comps: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for sp in spans:
        comps[_find(sp["idx"])].append(sp)

    clusters: list[dict[str, Any]] = []
    for members in comps.values():
        by_uref: dict[str, dict[str, Any]] = {}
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
    con.commit()
    return clusters


def build_beit_abba_echo_clusters(db_path: Path = SQLITE_PATH) -> list[dict[str, Any]]:
    """Connect to `db_path`, rebuild `beit_abba_echo_clusters`, and close cleanly."""
    with open_sqlite(db_path) as con:
        return cluster_beit_abba_echoes(con)


def main() -> int:
    ap = argparse.ArgumentParser(description="Chronological & inline Shem MiShmuel self-reference resolver")
    ap.add_argument("--prepare-candidates", action="store_true")
    ap.add_argument("--prepare-blind", action="store_true")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--build-beit-abba-echoes", action="store_true")
    ap.add_argument("--no-dense", action="store_true")
    ap.add_argument("--learning-path", default=None, help="Optional override path to pipeline_learning.json")
    ap.add_argument("--ignore-learning", action="store_true", help="Disable reading/writing adaptive learning store")
    ap.add_argument("--run-dir", help="Explicit working directory under local_db/runs/<run_id>")
    args = ap.parse_args()

    if (args.prepare_candidates or args.prepare_blind or args.merge) and not args.run_dir:
        ap.error("--run-dir is required for --prepare-candidates, --prepare-blind, and --merge")

    lp = Path(args.learning_path) if args.learning_path else None
    did = False
    if args.build_beit_abba_echoes:
        clusters = build_beit_abba_echo_clusters()
        print(f"Built {len(clusters)} beit_abba_echo clusters in {SQLITE_PATH}")
        did = True
    if args.prepare_candidates:
        prepare_inline_selfref_candidates(
            Path(args.run_dir), use_dense=not args.no_dense, learning_path=lp, use_learning=not args.ignore_learning
        )
        did = True
    if args.prepare_blind:
        prepare_selfref_blind(Path(args.run_dir))
        did = True
    if args.merge:
        merge_selfref_verdicts(Path(args.run_dir), learning_path=lp, use_learning=not args.ignore_learning)
        did = True
    if not did:
        ap.print_help()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
