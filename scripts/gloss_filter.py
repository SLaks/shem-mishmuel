#!/usr/bin/env python3
"""
Shared Guardrails for User-Facing Surgical Term Glosses (`segments[].glosses_he`).

Prevents `glosses_he` from duplicating or echoing `rashei_tevos` annotations,
bisecting prefixed abbreviations, labeling abbreviations as "ראשי תיבות", or
repeating the exact same glossed phrase within a single maamar.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from smlib import hebrew_text as ht
from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
from smlib.hebrew_norm import strip_proclitics

# Nikud/cantillation marks only (maqaf, paseq, sof pasuq, nun hafukha are preserved and then
# turned into word separators by NON_HEB_RE, instead of gluing maqaf-joined words together).
NIKUD_RE = ht.DIACRITICS_RE
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")
PAREN_CONTENT_RE = re.compile(r"\(([^)]+)\)")
PAREN_STRIP_RE = re.compile(r"\([^)]*\)")


def _get_gloss_stop_words(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("gloss_stop_words", learning_path=learning_path)


STOP_WORDS: frozenset[str] = _get_gloss_stop_words()

EXPLICIT_RT_MARKERS: tuple[str, ...] = ("ראשי תיבות", 'ר"ת', "ר״ת")
QUOTE_CHARS: tuple[str, ...] = ('"', "'", "״", "׳")
GERSHAYIM_CHARS: tuple[str, ...] = ('"', "״")


strip_nikud = ht.strip_diacritics


def _norm_words(text: str) -> list[str]:
    clean = PAREN_STRIP_RE.sub(" ", strip_nikud(text))
    clean = NON_HEB_RE.sub(" ", clean)
    return [w for w in clean.split() if len(w) >= 2 and w not in _get_gloss_stop_words()]


def _strip_proclitic(word: str) -> str:
    return strip_proclitics(word, max_strip=1, min_stem_len=3)


def _all_heb_words(text: str) -> list[str]:
    clean = NON_HEB_RE.sub(" ", strip_nikud(text))
    return [w for w in clean.split() if len(w) >= 2]


def _rt_expansion_variants(expanded_he: str) -> list[list[str]]:
    """Return normalized proclitic-stripped content word lists for an RT expansion."""
    variants: list[list[str]] = []
    outer_raw = PAREN_STRIP_RE.sub(" ", expanded_he or "")
    outer = [_strip_proclitic(w) for w in _norm_words(outer_raw)]
    if outer and not (len(outer) == 1 and len(outer[0]) < 4):
        variants.append(outer)
    else:
        outer_all = [_strip_proclitic(w) for w in _all_heb_words(outer_raw)]
        if len(outer_all) >= 2:
            variants.append(outer_all)
    for inner_raw in PAREN_CONTENT_RE.findall(expanded_he or ""):
        inner_clean = NON_HEB_RE.sub(" ", strip_nikud(inner_raw))
        inner_words = [
            _strip_proclitic(w) for w in inner_clean.split() if len(w) >= 2 and w not in _get_gloss_stop_words()
        ]
        if inner_words and not (len(inner_words) == 1 and len(inner_words[0]) < 4):
            variants.append(inner_words)
        else:
            inner_all = [_strip_proclitic(w) for w in _all_heb_words(inner_raw)]
            if len(inner_all) >= 2:
                variants.append(inner_all)
    return variants


def normalize_gloss_phrase_key(phrase_he: str) -> str:
    """Canonicalize a gloss phrase for intra-maamar duplicate detection."""
    clean = NON_HEB_RE.sub(" ", strip_nikud(phrase_he))
    toks = [t for t in clean.split() if t]
    if toks:
        toks[0] = strip_proclitics(toks[0], max_strip=1, min_stem_len=3)
    return " ".join(toks)


def check_gloss_quality(
    raw: str,
    gs: int,
    ge: int,
    phrase_he: str,
    gloss_he: str,
    rt_spans: list[dict[str, Any]],
) -> list[str]:
    """
    Validate a single `[gs, ge]` gloss span against overlapping `rashei_tevos`
    annotations and explicit RT markers. Returns a list of violation tags.
    """
    reasons: list[str] = []
    ov_rts = [rt for rt in rt_spans if max(gs, rt["char_start"]) < min(ge, rt["char_end"])]

    if any(rt["char_start"] < gs or rt["char_end"] > ge for rt in ov_rts):
        reasons.append("partial_rt_overlap")

    if ov_rts:
        chars = list(raw[gs:ge])
        for rt in ov_rts:
            a = max(0, rt["char_start"] - gs)
            b = min(ge - gs, rt["char_end"] - gs)
            for idx in range(a, b):
                chars[idx] = " "
        residual = "".join(chars)
        if not _norm_words(residual):
            reasons.append("pure_rt_mirror")

    has_quote_in_phrase = any(ch in phrase_he for ch in QUOTE_CHARS)
    if any(marker in gloss_he for marker in EXPLICIT_RT_MARKERS) and (ov_rts or has_quote_in_phrase):
        reasons.append("explicit_rt_label")

    if ov_rts:
        gl_set = {_strip_proclitic(w) for w in _all_heb_words(gloss_he)}
        for rt in ov_rts:
            abbr = str(rt.get("abbr") or "")
            for variant_words in _rt_expansion_variants(str(rt.get("expanded_he") or "")):
                if variant_words and all(w in gl_set for w in variant_words):
                    reasons.append(f"rt_expansion_echo({abbr})")
                    break

        for rt in ov_rts:
            abbr = str(rt.get("abbr") or "")
            if any(ch in abbr for ch in GERSHAYIM_CHARS) and (rt["char_start"] == gs or rt["char_end"] == ge):
                reasons.append(f"gershayim_rt_on_edge({abbr})")

    return reasons


def check_maamar_glosses(segments: list[dict[str, Any]]) -> list[tuple[int, int, str, list[str]]]:
    """
    Check all `glosses_he` entries across every segment of a maamar for RT
    mirroring/overlap violations and intra-maamar duplicates.
    """
    issues: list[tuple[int, int, str, list[str]]] = []
    seen_keys: set[str] = set()
    for seg in segments:
        sidx = int(seg.get("seg_index", 0))
        raw = str(seg.get("source_raw") or "")
        rt_spans = seg.get("rashei_tevos") or []
        for gl_i, gl in enumerate(seg.get("glosses_he") or []):
            gs = int(gl.get("char_start", -1))
            ge = int(gl.get("char_end", -1))
            ph = str(gl.get("phrase_he") or "")
            gtxt = str(gl.get("gloss_he") or "")
            reasons = check_gloss_quality(raw, gs, ge, ph, gtxt, rt_spans)
            pkey = normalize_gloss_phrase_key(ph)
            if pkey and pkey in seen_keys:
                reasons.append("duplicate_in_maamar")
            if pkey:
                seen_keys.add(pkey)
            if reasons:
                issues.append((sidx, gl_i, ph, reasons))
    return issues


def resolve_and_filter_glosses(
    raw: str,
    gl_in: Any,
    rt_spans: list[dict[str, Any]],
    seen_keys: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Resolve authored `[phrase_he, gloss_he]` pairs to sorted non-overlapping spans
    in `raw`, dropping any that fail `check_gloss_quality` or duplicate `seen_keys`.
    Returns `(kept, dropped)`.
    """
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    if not isinstance(gl_in, list):
        return kept, dropped

    active_seen = seen_keys if seen_keys is not None else set()
    cursor = 0
    for item in gl_in[:4]:
        if isinstance(item, list) and len(item) >= 2:
            phrase, gtxt = str(item[0]).strip(), strip_nikud(str(item[1])).strip()
        elif isinstance(item, dict):
            phrase = str(item.get("phrase_he") or "").strip()
            gtxt = strip_nikud(str(item.get("gloss_he") or "")).strip()
        else:
            continue
        if not phrase or len(gtxt) < 3:
            continue

        pos = raw.find(phrase, cursor)
        if pos < 0:
            pos = raw.find(phrase)
            if pos < 0 or any(not (pos + len(phrase) <= x["char_start"] or pos >= x["char_end"]) for x in kept):
                continue
        ce = pos + len(phrase)
        exact_ph = raw[pos:ce]

        reasons = check_gloss_quality(raw, pos, ce, exact_ph, gtxt, rt_spans)
        pkey = normalize_gloss_phrase_key(exact_ph)
        if pkey and pkey in active_seen:
            reasons.append("duplicate_in_maamar")

        entry = {"char_start": pos, "char_end": ce, "phrase_he": exact_ph, "gloss_he": gtxt}
        if reasons:
            dropped.append({**entry, "reasons": reasons})
            continue

        if pkey:
            active_seen.add(pkey)
        kept.append(entry)
        cursor = max(cursor, ce)

    kept.sort(key=lambda g: g["char_start"])
    return kept, dropped


def load_curated_gloss_overrides(
    path: Path | None = None,
) -> tuple[dict[tuple[str, int, str], tuple[str, str]], set[tuple[str, int, str]]]:
    """Load `(trims_map, obvious_drops_set)` from `local_db/curated_gloss_overrides.json`."""
    import json

    eff_path = (
        (Path(__file__).resolve().parent.parent / "local_db" / "curated_gloss_overrides.json")
        if path is None
        else Path(path)
    )
    if not eff_path.exists():
        return {}, set()
    doc = json.loads(eff_path.read_text(encoding="utf-8"))
    trims: dict[tuple[str, int, str], tuple[str, str]] = {}
    for row in doc.get("trims") or []:
        if isinstance(row, dict):
            trims[(str(row["maamar_id"]), int(row["seg_index"]), str(row["old_phrase_he"]))] = (
                str(row["new_phrase_he"]),
                str(row["new_gloss_he"]),
            )
    drops: set[tuple[str, int, str]] = set()
    for row in doc.get("obvious_drops") or []:
        if isinstance(row, dict):
            drops.add((str(row["maamar_id"]), int(row["seg_index"]), str(row["phrase_he"])))
    return trims, drops


def apply_curated_gloss_overrides_to_list(
    maamar_id: str,
    seg_index: int,
    raw: str,
    glosses: list[dict[str, Any]],
    rt_spans: list[dict[str, Any]],
    *,
    trims: dict[tuple[str, int, str], tuple[str, str]],
    obvious_drops: set[tuple[str, int, str]],
    seen_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Apply curated trims and obvious-gloss drops idempotently to resolved segment gloss entries."""
    out: list[dict[str, Any]] = []
    active_seen = seen_keys if seen_keys is not None else set()
    for gl in glosses:
        gs = int(gl["char_start"])
        ge = int(gl["char_end"])
        ph = str(gl["phrase_he"])
        gtxt = str(gl["gloss_he"])
        key = (maamar_id, seg_index, ph)
        if key in obvious_drops:
            continue
        if key in trims:
            new_ph, new_gl = trims[key]
            sub_idx = raw.find(new_ph, gs, ge)
            if sub_idx < 0:
                sub_idx = raw.find(new_ph)
            if sub_idx >= 0:
                gs = sub_idx
                ge = sub_idx + len(new_ph)
                ph = raw[gs:ge]
                gtxt = new_gl
        if check_gloss_quality(raw, gs, ge, ph, gtxt, rt_spans):
            continue
        pkey = normalize_gloss_phrase_key(ph)
        if pkey and pkey in active_seen:
            continue
        if pkey:
            active_seen.add(pkey)
        out.append({"char_start": gs, "char_end": ge, "phrase_he": ph, "gloss_he": gtxt})
    return out


def _run_self_test() -> None:
    import sys
    from pathlib import Path

    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import rashei_tevos_resolver as rtr

    def _check_one(raw: str, phrase: str, gloss: str) -> list[str]:
        gs = raw.index(phrase)
        ge = gs + len(phrase)
        rts = rtr.extract_rashei_tevos(raw, contextual_overrides={})
        return check_gloss_quality(raw, gs, ge, phrase, gloss, rts)

    def _check(cond: bool, msg: Any = "") -> None:
        if not cond:
            raise AssertionError(str(msg))

    # Expected rejections
    r1 = _check_one('כך אמר עכתדה"ק ושם', 'עכתדה"ק', "ראשי תיבות עד כאן תורף דבריו הקדושים")
    _check("pure_rt_mirror" in r1 and "explicit_rt_label" in r1, r1)

    r2 = _check_one('שלש עבירות ע"ז ג"ע שפ"ד הן', 'ע"ז ג"ע שפ"ד', "ראשי תיבות עבודה זרה גילוי עריות ושפיכות דמים")
    _check("pure_rt_mirror" in r2 and "explicit_rt_label" in r2, r2)

    r3 = _check_one('כוחות הסט"א שולטים', 'סט"א', "סטרא אחרא, הצד החיצוני")
    _check("partial_rt_overlap" in r3, r3)

    r4 = _check_one('שלחו להו כ"ש אנן דישראל בהדן', 'כ"ש אנן דישראל בהדן', "כל שכן אנו שישראל עמנו ובזכותם אנו שולטים")
    _check(
        any(x.startswith("rt_expansion_echo") for x in r4) and any(x.startswith("gershayim_rt_on_edge") for x in r4), r4
    )

    r5 = _check_one('עיברו ב"ד את החודש', 'עיברו ב"ד את החודש', "הוסיפו בית דין יום אחד לחודש אדר")
    _check(any(x.startswith("rt_expansion_echo") for x in r5), r5)

    r6 = _check_one('התחלקות מלכות ב"ד ובנין ביהמ"ק', 'מלכות ב"ד', "מלכות בית דוד המשיחית")
    _check(any(x.startswith("gershayim_rt_on_edge") for x in r6), r6)

    r7 = _check_one(
        'כך שמענו מכ"ק אבי אדומו"ר זצללה"ה ביום ההוא', 'כ"ק אבי אדומו"ר זצללה"ה', "כינוי כבוד לאביו של המחבר"
    )
    _check(any(x.startswith("gershayim_rt_on_edge") for x in r7), r7)

    # Duplicate intra-maamar check
    raw_dup_1 = "וזהו ירחין דעשו שמזיקים"
    raw_dup_2 = "חודש טבת מירחין דעשו הוא"
    segs_dup = [
        {
            "seg_index": 2,
            "source_raw": raw_dup_1,
            "rashei_tevos": [],
            "glosses_he": [
                {"char_start": 5, "char_end": 16, "phrase_he": "ירחין דעשו", "gloss_he": "חודשי החורף המיוחסים לעשו"}
            ],
        },
        {
            "seg_index": 7,
            "source_raw": raw_dup_2,
            "rashei_tevos": [],
            "glosses_he": [{"char_start": 10, "char_end": 21, "phrase_he": "ירחין דעשו", "gloss_he": "חודשי החורף"}],
        },
    ]
    dup_issues = check_maamar_glosses(segs_dup)
    _check(len(dup_issues) == 1 and "duplicate_in_maamar" in dup_issues[0][3], dup_issues)

    # Expected acceptances
    _check(
        _check_one(
            "ראשי תיבות חמור שור כלב הם", "חמור שור כלב", "ראשי תיבות של המילה חושך הרומזים לשלוש הקליפות הכלליות"
        )
        == [],
        "chamor shor",
    )
    _check(
        _check_one(
            "כמספר שני שמות הוי' אדנ' העולים צ\"א",
            "שני שמות הוי' אדנ'",
            'שם הויה בגימטריא כ"ו ושם אדנות ס"ה שיחד עולים צ"א',
        )
        == [],
        "shemot",
    )
    _check(
        _check_one('שלחו להו כ"ש אנן דישראל בהדן', "אנן דישראל בהדן", "אנו שישראל עמנו ובזכותם אנו שולטים") == [],
        "anan deyisrael",
    )
    _check(
        _check_one('אמר ר"י ש"מ לדידי קיימא שעתא', "לדידי קיימא שעתא", "עבורי עומדת השעה וההזדמנות למצוה") == [],
        "ledidi kayma",
    )
    _check(_check_one('בנולד ביה"ש לימהלי\' ממ"נ', "לימהלי'", "שנמול אותו (לשון ארמית)") == [], "limehalei")
    _check(
        _check_one(
            'נכלל בי"ב גבולי אלכסון', "גבולי אלכסון", "מושג קבלי מספר יצירה: שנים עשר קצוות המרחב הכוללים את הבריאה"
        )
        == [],
        "gevulei alachson",
    )
    _check(_check_one("דמהיכי תיתי לומר כן", "מהיכי תיתי", "ארמית: מניין יעלה על הדעת לומר כן") == [], "meheichi teiti")

    print("gloss_filter self-test PASSED (all assertions green).")


if __name__ == "__main__":
    _run_self_test()
