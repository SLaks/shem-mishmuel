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

import math
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, SKILL_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from resolve_range import NODE_CATALOG  # noqa: E402

_NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
_PUNCT_RE = re.compile(r"[^א-ת0-9\s]+")

# Chronological Yom Tov / Moed predecessor map spanning all 68 Shem MiShmuel sections
MOED_PREDECESSORS: dict[str, list[str]] = {
    "erev-rosh-hashanah": ["nitzavim", "vayeilech", "ki-tavo"],
    "rosh-hashanah": ["erev-rosh-hashanah", "vayeilech", "nitzavim"],
    "shabbat-shuva": ["rosh-hashanah", "erev-rosh-hashanah", "vayeilech", "haazinu"],
    "yom-kippur": ["shabbat-shuva", "rosh-hashanah", "haazinu", "erev-rosh-hashanah"],
    "sukkot": ["yom-kippur", "shabbat-shuva", "rosh-hashanah", "haazinu"],
    "shabbat-chol-hamoed-sukkot": ["sukkot", "yom-kippur", "shabbat-shuva"],
    "hoshana-rabba": ["sukkot", "shabbat-chol-hamoed-sukkot", "yom-kippur"],
    "shemini-atzeret": ["hoshana-rabba", "sukkot", "shabbat-chol-hamoed-sukkot"],
    "chanukah": ["vayeshev", "vayishlach", "vayetzei"],
    "miketz": ["chanukah", "vayeshev"],
    "vayigash": ["miketz", "chanukah"],
    "purim": ["ki-tisa", "tetzaveh", "vayakhel", "terumah"],
    "passover": ["tzav", "metzora", "shmini", "vayikra"],
    "shavuot": ["bamidbar", "bechukotai", "naso"],
    "vayechi": ["vayigash", "miketz"],
    "devarim": ["masei", "matot"],
    "bereshit": ["vzot-haberachah", "shemini-atzeret", "sukkot"],
}

# Build Parsha sequence (Bereshit .. V'Zot HaBerachah) from NODE_CATALOG dynamically
_PARSHA_SEQUENCE: list[str] = [
    meta[0]
    for _name, meta in sorted(NODE_CATALOG.items(), key=lambda kv: kv[1][3])
    if meta[2] == "parsha"
]
_PARSHA_PREV: dict[str, str] = {}
for _i, _sid in enumerate(_PARSHA_SEQUENCE):
    if _i > 0:
        _PARSHA_PREV[_sid] = _PARSHA_SEQUENCE[_i - 1]
    elif _PARSHA_SEQUENCE:
        _PARSHA_PREV[_sid] = _PARSHA_SEQUENCE[-1]

# Section alias map for explicit named references across ALL 68 sections
_SECTION_ALIAS_PAIRS: list[tuple[str, str]] = []
for _nname, (_sid, _vid, _stype, _ord, _title_he, _aliases) in NODE_CATALOG.items():
    clean_t = _NIKUD_RE.sub("", _title_he).replace("פרשת ", "").strip()
    if clean_t:
        _SECTION_ALIAS_PAIRS.append((clean_t, _sid))
    for _al in _aliases or []:
        ca = _NIKUD_RE.sub("", _al).strip()
        if len(ca) >= 2:
            _SECTION_ALIAS_PAIRS.append((ca, _sid))

# Additional classical Rabbinic abbreviations for Parshiyos & Moadim across the full calendar
_SECTION_ALIAS_PAIRS.extend([
    ('ר"ה', "rosh-hashanah"),
    ("ראש השנה", "rosh-hashanah"),
    ('עיוה"כ', "yom-kippur"),
    ('יוה"כ', "yom-kippur"),
    ('יו"כ', "yom-kippur"),
    ("יום כפור", "yom-kippur"),
    ("יום הכיפורים", "yom-kippur"),
    ("שבת תשובה", "shabbat-shuva"),
    ("שבת שובה", "shabbat-shuva"),
    ('שמע"צ', "shemini-atzeret"),
    ('שמח"ת', "shemini-atzeret"),
    ('הו"ר', "hoshana-rabba"),
    ("חג הסוכות", "sukkot"),
    ("חג המצות", "passover"),
    ("ליל הסדר", "passover"),
    ('שש"פ', "passover"),
    ("שבת הגדול", "tzav"),
    ("שבועות", "shavuot"),
    ("מתן תורה", "shavuot"),
    ("פורים", "purim"),
    ("חנוכה", "chanukah"),
    ("חיי שרה", "chayei-sarah"),
    ("לך לך", "lech-lecha"),
    ("ואתחנן", "vaetchanan"),
    ("ויקרא", "vayikra"),
    ("שמיני", "shmini"),
    ("אחרי מות", "achrei-mot"),
    ("בחקותי", "bechukotai"),
    ("בהעלותך", "behaalotcha"),
    ("שלח לך", "shlach"),
    ("שלח", "shlach"),
    ("כי תשא", "ki-tisa"),
    ("כי תצא", "ki-teitzei"),
    ("כי תבוא", "ki-tavo"),
    ("נצבים", "nitzavim"),
    ("וזאת הברכה", "vzot-haberachah"),
])
_SECTION_ALIAS_PAIRS.sort(key=lambda kv: len(kv[0]), reverse=True)

_EXTERNAL_MENTION_GUARD_RE = re.compile(
    r"(?:ב?זוהר|ב?מדרש|תנחומא|ילקוט|רש[\"״]י|רמב[\"״]ן|ספורנו|אור\s+החיים|"
    r"כלי\s+יקר|מהר[\"״]ל|אבני\s+נזר|שפת\s+אמת|בני\s+יששכר|פרי\s+צדיק|רשב[\"״]ם)\s*$"
)

_PREV_SHABBAT_RE = re.compile(
    r"(?:בשבת\s+העבר|בפרשה\s+הקודמת|בשבוע\s+העבר|בשבת\s+שלפני\s+זה|בסדרא\s+הקודמת|"
    r"בפ['׳]\s+הקודמת|שבת\s+שעברה)"
)
_PRIOR_MAAMAR_RE = re.compile(
    r"(?:במאמרים?\s+הקודמים?|במאמר\s+הקודם|בליל\s+[א-ח]['׳]|ביום\s+הראשון|ביום\s+א['׳]|"
    r"אתמול|אמש|במאמר\s+הראשון)"
)
_PREV_YEAR_RE = re.compile(r"(?:אשתקד|בשנה\s+שעברה|לשנה\s+שעברה|בשנים\s+קדומות|בכל\s+שנה)")
_AUTHOR_ACTION_RE = re.compile(
    r"(?:כבר\s+(?:אמרנו|בארנו|כתבנו|דברנו|הזכרנו|הארכנו)|"
    r"(?:אמרנו|בארנו|כתבנו|הזכרנו|הארכנו)\s+(?:לעיל|בזה|כבר|גם)|"
    r"כמו\s+ש(?:אמרנו|בארנו|כתבנו)|כמ[\"״]ש\s+(?:לעיל|כבר)|לעיל\s+ב)"
)
_NAMED_SEC_ALT = "|".join(re.escape(al_he) for al_he, _sid in _SECTION_ALIAS_PAIRS)
_NAMED_SECTION_CUE_RE = re.compile(
    rf"(?:ו?(?:ב|ל|מ|כ)?(?:פ['׳]\s*|פרשת\s+|שבת\s+|חג\s+|יום\s+|ליל\s+|סדר\s+|מאמר\s+)|"
    rf"(?:כבר\s+(?:אמרנו|בארנו|כתבנו|הזכרנו)|כמ[\"״]ש|לעיל)\s+ב?)({_NAMED_SEC_ALT})(?=\s|[.,;:?!)\-\n]|$)"
)


@dataclass
class TemporalCue:
    kind: str  # named_section | prev_parsha | prior_maamar | prev_year | generic_self
    cue_he: str
    target_sections: list[str]
    explicit: bool
    follow_text: str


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
    plain = _NIKUD_RE.sub("", unit_text or "")
    cues: list[TemporalCue] = []
    seen_spans: set[tuple[int, str]] = set()

    def _add_cue(pos: int, end: int, kind: str, targets: list[str], explicit: bool) -> None:
        snippet = re.sub(r"\s+", " ", plain[max(0, pos - 4) : min(len(plain), end + 12)]).strip()
        if (pos // 10, kind) in seen_spans:
            return
        seen_spans.add((pos // 10, kind))
        follow = plain[end : min(len(plain), end + 260)]
        cues.append(TemporalCue(kind=kind, cue_he=snippet[:60], target_sections=targets, explicit=explicit, follow_text=follow))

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
        if not has_action and not any(k in near_win for k in ("כבר", "לעיל", "במאמר", "כמ\"ש", "כמ״ש")):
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
    has_tbl = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'"
    ).fetchone()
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
                if is_same_year and section_ord_map.get(t_sec, 0) >= cur_sec_ord and t_sec not in MOED_PREDECESSORS.get(section_id, []):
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
