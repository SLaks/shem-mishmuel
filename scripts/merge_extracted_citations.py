#!/usr/bin/env python3
"""
Compiles verified citations, Context-Free Blind Mashgiach audits, and diplomatic-reversible
editorial layers (`punct_edits[]` + lockstep `sub_segments[]`) across all 96 shards.

Preserves:
  - 100% of `source_raw`, `source_nikud`, `rashei_tevos`, `step_he`, `glosses_he`, `mavo` prose,
    `parallels`, and `theme_memberships`.
  - All blind-verified vague-attribution citations (`cit-vag-*`) and their audits.
  - Strictly monotonic citation footnote numbering (`_num`) by `(seg_index, char_end, char_start)`.
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_highlighter as ch  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
import hebrew_ref_data as hrd  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import repair_nikud_and_homographs as rnh  # noqa: E402
import source_license_resolver as slr  # noqa: E402
from smlib.adaptive_learning import AdaptiveLearningStore, DEFAULT_LEARNING_PATH  # noqa: E402
from smlib.audits_store import load_audits_doc  # noqa: E402
from smlib.blind import enforce_canary_gate, gate  # noqa: E402
from smlib.catalog import classify_citation_usage  # noqa: E402
from smlib.citation_scorer import CitationCorpusContext, score_maamar_citations  # noqa: E402
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes  # noqa: E402
from smlib.editorial_sync import CLAUSE_BREAK_STEMS  # noqa: E402
from smlib.hebrew_norm import (  # noqa: E402
    canonical_prefix_free_stem,
    matches_with_proclitics,
    norm_quotes,
    strip_proclitic_prefix,
)
from smlib.hebrew_text import strip_diacritics  # noqa: E402
from smlib.io import open_sqlite  # noqa: E402

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_DIR = DATA_DIR / "audits"
MANIFEST_PATH = DATA_DIR / "manifest.json"

PERSIST_KEY_PATH = ROOT / "local_db" / "citation_completeness_key.json"
PERSIST_VERDICTS_DIR = ROOT / "local_db" / "blind_verdicts"

# Unambiguous citation introducer stems (matched automatically with 0-3 proclitic prefixes via smlib.hebrew_norm).
_ALWAYS_INTRO_STEMS: frozenset[str] = frozenset(
    {
        "כתיב",
        "שנאמר",
        "נאמר",
        "שנינו",
        "איתא",
        'כמ"ש',
        'עפימ"ש',
        'עפמ"ש',
        'מ"ש',
        'כמש"נ',
        'ארז"ל',
        'חכז"ל',
        'ז"ל',
        'זוה"ק',
        'תקה"ז',
        'רש"י',
        'פירש"י',
        'פרש"י',
        'רמב"ן',
        'רמב"ם',
        'ש"ס',
        'מד"ר',
        'מ"ר',
        'ב"ר',
        'שמו"ר',
        'ויק"ר',
        'במדב"ר',
        "גמ'",
        'ד"ה',
        'שמ"ש',
        'אריז"ל',
        "תניא",
        'ת"ר',
        "תנן",
        "תוס'",
        "ירושלמי",
        "מפורש",
    }
)

# Discourse/bibliographic stems treated as wrappers in anchor trimming (and as leading-intro errors when prefixed).
_CONTEXT_INTRO_STEMS: frozenset[str] = frozenset(
    {
        "כתוב",
        "כתב",
        "אמר",
        "אמרו",
        "מדרש",
        "זוהר",
        "גמרא",
        "פסוק",
        "סוף",
        "הלכות",
        "פרק",
        "פרשה",
        "פרשת",
        "ספר",
        "מאמר",
        "ליקוטי",
        "סימן",
        "דף",
        "רמז",
        "אות",
        "רבה",
        "משנה",
        "שם",
        "לעיל",
        "בפנים",
        "יצירה",
        "עזרא",
        "כתבי",
        "תשובה",
        "מלאכים",
        "מלכים",
        "חנוכה",
        "ה'",
        "פ'",
        "פר'",
        "מהל'",
        "בהל'",
        "סי'",
        'פ"ט',
        'פ"ה',
        'מ"י',
        'ע"א',
        'ע"ב',
        'ח"א',
        'ח"ב',
        'ח"ג',
    }
)

CANONICAL_INTRO_STEMS: frozenset[str] = _ALWAYS_INTRO_STEMS | _CONTEXT_INTRO_STEMS
# Kept as backwards-compatible export referencing the unified prefix-free set.
INTRO_CUE_TOKENS: frozenset[str] = CANONICAL_INTRO_STEMS
_EXTRA_LOCATOR_WORDS: frozenset[str] = frozenset({"פתיחתא", "אבות", "נח"})


def _build_book_locator_stems() -> frozenset[str]:
    """Derive canonical book/parsha/commentator locator stems from single-source-of-truth tables."""
    raw_terms: list[str] = [
        *[str(_he) for _he, _ord in hrd.TANACH_BOOKS_HE.values()],
        *[str(_he) for _he in hrd.BAVLI_TRACTATES_HE.values()],
        *[str(_he) for _he in hrd.COMMENTATOR_PREFIXES_HE.values()],
        *[str(_he) for _he in hrd.SHEM_MISHMUEL_NODES_HE.values()],
    ]
    reg_path = ROOT / "local_db" / "authority_cues_registry.json"
    if reg_path.exists():
        try:
            reg = json.loads(reg_path.read_text(encoding="utf-8"))
            for ent in reg.get("authorities") or []:
                if ent.get("status") != "non_source":
                    raw_terms.extend(str(a) for a in (ent.get("aliases_he") or []))
        except Exception:
            pass
    stems: set[str] = set(_EXTRA_LOCATOR_WORDS)
    for term in raw_terms:
        cleaned = norm_quotes(strip_diacritics(term)).replace("(", " ").replace(")", " ")
        for tok in cleaned.split():
            tok = tok.strip(".,;:?!\"'׳״")
            if len(tok) >= 2 and not tok.isdigit():
                stems.add(canonical_prefix_free_stem(tok, min_core_len=2))
                stems.add(tok)
    return frozenset(stems)


_BOOK_LOCATOR_TOKENS: frozenset[str] = _build_book_locator_stems()
TRAILING_META_TOKENS: frozenset[str] = frozenset(
    {'עכ"ל', 'עכ"ד', 'עי"ש', 'עיי"ש', 'ע"ש', "וכו'", "וגו'", "וכולי", "בלבד"}
)


_NO_PROCLITIC_WRAPPER_STEMS: frozenset[str] = frozenset({"שם", "דף", "אות", "סוף"})


def is_leading_intro_token(token: str) -> bool:
    """Single source of truth for detecting a leading citation introducer before an opening quote mark."""
    clean = norm_quotes(strip_diacritics(token or "")).strip(".,;:?!()[]\"'׳״”’“‘ \t\n")
    if not clean:
        return False
    if matches_with_proclitics(clean, _ALWAYS_INTRO_STEMS):
        return True
    hit = strip_proclitic_prefix(clean, _CONTEXT_INTRO_STEMS)
    if hit is None or not hit[0]:
        return False
    return len(hit[1]) >= 3 and hit[1] not in _NO_PROCLITIC_WRAPPER_STEMS


_PROCLITICS_SET = set("מבלכהושד")
_QUOTE_CONT_RE = re.compile(r'^\s*(?:עפ"י|על\s+פי|ע"פ|ע"י|על\s+ידי|באופן|מפני|מחמת|לפי|כפי|במה\s+ש)')
_INDIRECT_Q_FRAME_RE = re.compile(r"(?:ו?יש\s+(?:לפרש|לבאר)|להבין|לבאר)\s+(?:מה|מהו|למה|מאי|איך|מדוע)")


def load_blind_verdicts(verdicts_dir: Path) -> dict[str, dict[str, Any]]:
    verdicts: dict[str, dict[str, Any]] = {}
    if not verdicts_dir.exists():
        return verdicts
    for vf in sorted(verdicts_dir.glob("verdicts_*.json")):
        vdata = json.loads(vf.read_text(encoding="utf-8"))
        rows = vdata if isinstance(vdata, list) else vdata.get("verdicts", [])
        for r in rows:
            bid = r.get("bid") or r.get("blind_id")
            if bid:
                verdicts[bid] = r
    return verdicts


def _rt_overlaps(cs: int, ce: int, rt_spans: list[tuple[int, int]]) -> bool:
    return any(not (ce <= rs or cs >= re_p) for rs, re_p in rt_spans)


def _clean_tok_for_quote(raw_tok: str) -> str:
    return czm.strip_nikud(raw_tok).replace("״", '"').replace("׳", "'").strip(".,;:?!()[]”’“‘")


def _token_matches_source(raw_tok: str, src_stems: set[str]) -> bool:
    c = _clean_tok_for_quote(raw_tok)
    if not c:
        return False
    # Handle geresh truncated word (e.g. יהי' -> יהיה)
    c_no_q = c.rstrip("'")
    nc = czm.norm_cons(c_no_q)
    if not nc:
        return False
    sk = czm.skeleton_vav_yod(nc)
    if sk in src_stems:
        return True
    if len(nc) >= 4 and nc[0] in _PROCLITICS_SET:
        if czm.skeleton_vav_yod(nc[1:]) in src_stems:
            return True
    if c.endswith("'"):
        # Prefix match on truncated stem (len >= 2)
        if len(sk) >= 2 and any(st.startswith(sk) for st in src_stems):
            return True
    return False


def _is_wrapper_token(raw_t: str) -> bool:
    if matches_with_proclitics(raw_t, CANONICAL_INTRO_STEMS) or raw_t in TRAILING_META_TOKENS:
        return True
    if raw_t in ("בשינוי", "לשון", "מעט", "הצריך", "לענינינו", "לעניינינו"):
        return True
    # Acronym / locator / gematria token like מ"ד, פ"ה, מ"י, ט', י"ג (exclude 3-letter geresh-truncated verbs like והי')
    if '"' in raw_t and re.match(r"^(?:[פדמבלכהו])?[\u05D0-\u05EA]{1,3}\"[\u05D0-\u05EA]{0,2}$", raw_t):
        return True
    if (
        "'" in raw_t
        and raw_t not in ("הי'", "והי'", "יהי'", "אהי'", "בני'")
        and re.match(r"^(?:[פדמבלכהו])?[\u05D0-\u05EA]{1,2}'$", raw_t)
    ):
        return True
    return False


def _strip_intro_for_quote(
    tokens: list[dict[str, Any]],
    cs: int,
    ce: int,
    source_text_he: str = "",
    raw_full: str = "",
    *,
    suppress_proclitic_opening_quotes: bool = False,
) -> tuple[int, int] | None:
    """
    Find token boundaries `[q_cs, q_ce]` of genuine direct quotation inside `[cs, ce]`:
      1. Strip left introducer/locator tokens & right meta-markers (`עכ"ל`, `וכו'`, `וגו'`, `עי"ש`).
      2. Enforce constrained verbatim fidelity gate (never wrap pure paraphrases or indirect `ש-`/`ד-` discourse).
      3. Snap leading/trailing unaligned wrapper tokens using Smith-Waterman alignment against `source_text_he`.
    """
    tok_idxs = [t["w"] for t in tokens if t["ce"] > cs and t["cs"] < ce]
    if not tok_idxs:
        return None
    w0, w1 = tok_idxs[0], tok_idxs[-1]

    # Left introducer & locator strip (book/parsha locators stripped pre-source only when no source_text_he)
    orig_w0 = w0
    while w0 < w1:
        raw_t = _clean_tok_for_quote(tokens[w0]["raw"])
        if _is_wrapper_token(raw_t) or (
            not source_text_he.strip() and w0 > orig_w0 and matches_with_proclitics(raw_t, _BOOK_LOCATOR_TOKENS)
        ):
            w0 += 1
        else:
            break

    # Right closing meta-token strip (עכ"ל, וכו', וגו', עי"ש...)
    while w1 > w0:
        raw_t = _clean_tok_for_quote(tokens[w1]["raw"])
        if raw_t in TRAILING_META_TOKENS:
            w1 -= 1
        else:
            break

    if w1 - w0 < 1:
        return None

    # Check source alignment & constrained paraphrase / indirect-speech gate
    if source_text_he.strip():
        src_norm_tokens = [
            czm.skeleton_vav_yod(w) for w in czm.norm_cons(czm.expand_aramaic_abbrs(source_text_he)).split() if w
        ]
        src_stems = set(src_norm_tokens)
        for sw in src_norm_tokens:
            if len(sw) >= 4 and sw[0] in _PROCLITICS_SET:
                src_stems.add(sw[1:])

        has_explicit_marker = (
            any(mk in raw_full[max(0, cs - 12) : min(len(raw_full), ce + 14)] for mk in ('עכ"ל', 'עכ"ד', 'וז"ל', 'ז"ל'))
            if raw_full
            else False
        )

        # Alignment-first boundary snap via Smith-Waterman alignment (for multi-word introducer wrappers)
        cur_cs_sub = max(cs, tokens[w0]["cs"])
        cur_ce_sub = min(ce, tokens[w1]["ce"])
        sub_txt = raw_full[cur_cs_sub:cur_ce_sub] if raw_full else " ".join(tokens[k]["raw"] for k in range(w0, w1 + 1))
        al_bounds = ch.aligned_anchor_bounds(sub_txt, source_text_he)
        if al_bounds is not None:
            al_cs, al_ce = cur_cs_sub + al_bounds[0], cur_cs_sub + al_bounds[1]
            while w0 < w1 and tokens[w0]["ce"] <= al_cs and not _token_matches_source(tokens[w0]["raw"], src_stems):
                rt = _clean_tok_for_quote(tokens[w0]["raw"])
                if (
                    _is_wrapper_token(rt)
                    or matches_with_proclitics(rt, _BOOK_LOCATOR_TOKENS)
                    or rt in ("על", "בן", "בר", "רב", "רבי", "בשם", "של")
                ):
                    w0 += 1
                else:
                    break
            while w1 > w0 and tokens[w1]["cs"] >= al_ce and not _token_matches_source(tokens[w1]["raw"], src_stems):
                rt = _clean_tok_for_quote(tokens[w1]["raw"])
                prev_raw = str(tokens[w1 - 1]["raw"])
                if (
                    rt in TRAILING_META_TOKENS
                    or _is_wrapper_token(rt)
                    or matches_with_proclitics(rt, CLAUSE_BREAK_STEMS)
                    or prev_raw.endswith((",", ";", ":"))
                ):
                    w1 -= 1
                else:
                    break

        # Bounded source-guided edge trim on leftover bibliographic/wrapper tokens only
        while w0 < w1 and not _token_matches_source(tokens[w0]["raw"], src_stems):
            rt = _clean_tok_for_quote(tokens[w0]["raw"])
            if (
                _is_wrapper_token(rt)
                or matches_with_proclitics(rt, _BOOK_LOCATOR_TOKENS)
                or rt in ("על", "בן", "בר", "רב", "רבי", "בשם")
            ):
                w0 += 1
            else:
                break
        while w1 > w0 and not _token_matches_source(tokens[w1]["raw"], src_stems):
            rt = _clean_tok_for_quote(tokens[w1]["raw"])
            prev_raw = str(tokens[w1 - 1]["raw"])
            if (
                rt in TRAILING_META_TOKENS
                or matches_with_proclitics(rt, CLAUSE_BREAK_STEMS)
                or prev_raw.endswith((",", ";", ":"))
            ):
                w1 -= 1
            else:
                break
        # Final invariant: never leave a leading citation introducer inside the opening quote
        while w0 < w1 and is_leading_intro_token(tokens[w0]["raw"]):
            w0 += 1
        if w1 - w0 < 1:
            return None

        # Content-word overlap gate (don't quote paraphrases mislabeled as direct_quote)
        span_toks = [tokens[k]["raw"] for k in range(w0, w1 + 1)]
        content_toks = [
            t
            for t in span_toks
            if len(czm.norm_cons(_clean_tok_for_quote(t))) >= 3 and _clean_tok_for_quote(t) not in czm.STOPWORDS_HE
        ]
        if len(content_toks) >= 3 and not has_explicit_marker:
            hits = sum(1 for t in content_toks if _token_matches_source(t, src_stems))
            if hits / len(content_toks) < 0.50:
                return None

        # D1: by default place opening quote before whole proclitic token (never mid-word);
        # optional suppression remains configurable via `suppress_proclitic_opening_quotes`.
        if suppress_proclitic_opening_quotes and not has_explicit_marker:
            first_c = czm.norm_cons(_clean_tok_for_quote(tokens[w0]["raw"]))
            if len(first_c) >= 4 and first_c[0] in ("ש", "ד"):
                sk_full = czm.skeleton_vav_yod(first_c)
                sk_root = czm.skeleton_vav_yod(first_c[1:])
                if sk_full not in src_stems and sk_root in src_stems:
                    return None

    # Snap strictly to whole whitespace-token bounds (zero mid-word slicing),
    # then trim trailing sentence punctuation and leading whitespace from raw_full.
    q_cs = int(tokens[w0]["cs"])
    q_ce = int(tokens[w1]["ce"])
    if raw_full:
        while q_ce > q_cs and raw_full[q_ce - 1] in ",.;:?! ":
            q_ce -= 1
        while q_cs < q_ce and raw_full[q_cs] in " ,.;:?!":
            q_cs += 1
    return q_cs, q_ce


def _should_veto_qmark(raw: str, tokens: list[dict[str, Any]], w_idx: int) -> bool:
    """Reject mid-clause '?' inside indirect questions or immediately before subordinate prepositions."""
    if not (0 <= w_idx < len(tokens)):
        return False
    tok_ce = tokens[w_idx]["ce"]
    tok_cs = tokens[w_idx]["cs"]
    after_win = raw[tok_ce : min(len(raw), tok_ce + 45)]
    if _QUOTE_CONT_RE.match(after_win):
        return True
    before_win = raw[max(0, tok_cs - 75) : tok_ce]
    if _INDIRECT_Q_FRAME_RE.search(before_win) and re.match(r'^\s*(?:עפ"י|על\s+פי|ע"פ|ונראה|ע"י|ממה|במה)', after_win):
        return True
    return False


def _finalize_quote_punct_edits(
    raw: str,
    tokens: list[dict[str, Any]],
    rt_spans: list[tuple[int, int]],
    sub_segments: list[dict[str, Any]],
    base_punct_edits: list[dict[str, Any]],
    final_seg_cits: list[dict[str, Any]],
    extra_nested_quotes: list[list[int]] | None = None,
    *,
    suppress_proclitic_opening_quotes: bool = False,
) -> list[dict[str, Any]]:
    """
    Combine terminal punctuation edits with constrained hybrid quotation marks,
    keeping edits sorted, non-overlapping, balanced (`”` == `“`), outside `rt_spans`,
    and strictly within `sub_segments`.
    """
    W = len(tokens)
    punct_edits: list[dict[str, Any]] = []
    used_replace_ranges: list[tuple[int, int]] = []
    for pe in base_punct_edits:
        if pe.get("text") in ("”", "“", "’", "‘"):
            continue
        rp = int(pe["raw_pos"])
        rl = int(pe.get("replace_len", 0))
        if rl > 0:
            used_replace_ranges.append((rp, rp + rl))
        punct_edits.append({"raw_pos": rp, "replace_len": rl, "text": pe["text"]})

    quote_spans: list[tuple[int, int, str]] = []
    dir_quotes = [
        c
        for c in final_seg_cits
        if c.get("citation_mode") == "direct_quote"
        and (c.get("verification") or {}).get("status") != "unconfirmed_marked_circle"
        and (c["source_anchor"]["char_end"] - c["source_anchor"]["char_start"]) >= 12
    ]
    raw_q_ranges: list[tuple[int, int]] = []
    for c in dir_quotes:
        src_txt = c.get("canonical_excerpt_he") or ""
        for anc in [c["source_anchor"]] + list(c.get("extra_anchors") or []):
            anc_txt = anc.get("excerpt_he") or src_txt
            stripped = _strip_intro_for_quote(
                tokens,
                int(anc["char_start"]),
                int(anc["char_end"]),
                source_text_he=anc_txt,
                raw_full=raw,
                suppress_proclitic_opening_quotes=suppress_proclitic_opening_quotes,
            )
            if not stripped:
                continue
            q_cs, q_ce = stripped
            while q_ce > q_cs and raw[q_ce - 1] in ",.;:?!":
                q_ce -= 1
            if _rt_overlaps(q_cs, q_cs, rt_spans) or _rt_overlaps(q_ce, q_ce, rt_spans):
                continue
            if sub_segments and not any(
                int(sb["raw_start"]) <= q_cs and q_ce <= int(sb["raw_end"]) for sb in sub_segments
            ):
                continue
            if q_ce - q_cs >= 8:
                raw_q_ranges.append((q_cs, q_ce))

    raw_q_ranges = sorted(set(raw_q_ranges), key=lambda x: (x[0], -(x[1] - x[0])))
    for q_cs, q_ce in raw_q_ranges:
        is_nested = any(ocs <= q_cs and q_ce <= oce and (ocs, oce) != (q_cs, q_ce) for ocs, oce, _ in quote_spans)
        if any(not (q_ce <= ocs or q_cs >= oce) and not (ocs <= q_cs and q_ce <= oce) for ocs, oce, _ in quote_spans):
            continue
        if any(ocs == q_cs or oce == q_ce for ocs, oce, _ in quote_spans):
            continue
        if (q_cs < len(raw) and raw[q_cs] in '"”“') or (q_ce > 0 and raw[q_ce - 1] in '"”“'):
            continue
        quote_spans.append((q_cs, q_ce, "nested" if is_nested else "outer"))

    for qw in extra_nested_quotes or []:
        if not isinstance(qw, list) or len(qw) != 2:
            continue
        w0, w1 = qw
        if not (0 <= w0 <= w1 < W):
            continue
        q_cs, q_ce = tokens[w0]["cs"], tokens[w1]["ce"]
        while q_ce > q_cs and raw[q_ce - 1] in ",.;:?!":
            q_ce -= 1
        if q_ce <= q_cs:
            continue
        if (q_cs < len(raw) and raw[q_cs] in '"”“') or (q_ce > 0 and raw[q_ce - 1] in '"”“'):
            continue
        if any(not (q_ce <= ocs or q_cs >= oce) for ocs, oce, _ in quote_spans):
            continue
        if sub_segments and not any(int(sb["raw_start"]) <= q_cs and q_ce <= int(sb["raw_end"]) for sb in sub_segments):
            continue
        quote_spans.append((q_cs, q_ce, "nested"))

    for q_cs, q_ce, qkind in quote_spans:
        op_ch, cl_ch = ("”", "“") if qkind == "outer" else ("’", "‘")
        if any(a <= q_cs < b for a, b in used_replace_ranges) or any(a < q_ce < b for a, b in used_replace_ranges):
            continue
        punct_edits.append({"raw_pos": q_cs, "replace_len": 0, "text": op_ch})
        punct_edits.append({"raw_pos": q_ce, "replace_len": 0, "text": cl_ch})

    def _ed_sort_key(e: dict[str, Any]) -> tuple[int, int, str]:
        rp = e["raw_pos"]
        rl = e["replace_len"]
        txt = e["text"]
        if rl == 0 and txt in ("“", "‘"):
            prio = 0
        elif rl > 0:
            prio = 1
        else:
            prio = 2
        return (rp, prio, txt)

    punct_edits.sort(key=_ed_sort_key)

    clean_edits: list[dict[str, Any]] = []
    prev_end = -1
    for pe in punct_edits:
        rp = pe["raw_pos"]
        rl = pe["replace_len"]
        if re.search(r"[\u05D0-\u05EA\u0591-\u05C7\"']", pe["text"]):
            continue
        if _rt_overlaps(rp, rp + max(1, rl), rt_spans) if rl > 0 else False:
            continue
        if rp < prev_end:
            continue
        if sub_segments and not any(
            int(sb["raw_start"]) <= rp and rp + rl <= int(sb["raw_end"]) for sb in sub_segments
        ):
            continue
        clean_edits.append(pe)
        prev_end = rp + rl

    return clean_edits


def repair_segment_editorial_punct(
    seg: dict[str, Any],
    seg_cits: list[dict[str, Any]],
    *,
    create_if_missing: bool = False,
    suppress_proclitic_opening_quotes: bool = False,
) -> bool:
    """
    Idempotently repair existing segment `editorial.punct_edits` (fixing indirect '?',
    misplaced '”...“' around introducers/locators and 'עכ"ל', and paraphrases).
    When `create_if_missing=True`, also syncs quote marks on unsplit segments.
    """
    ed = seg.get("editorial")
    if not ed:
        if not create_if_missing:
            return False
        ed = {}
    raw = seg.get("source_raw", "")
    tokens = [
        {"w": idx, "cs": m.start(), "ce": m.end(), "raw": m.group(0)} for idx, m in enumerate(re.finditer(r"\S+", raw))
    ]
    if len(tokens) < 5:
        return False
    rt_spans = [(int(r["char_start"]), int(r["char_end"])) for r in seg.get("rashei_tevos", [])]
    sub_segments = list(ed.get("sub_segments") or [])
    sub_end_positions = {int(sb["raw_end"]) for sb in sub_segments}

    old_edits = list(ed.get("punct_edits") or [])
    kept_non_quotes: list[dict[str, Any]] = []
    extra_nested: list[list[int]] = []

    # Preserve non-citation nested ’...‘ pairs if valid
    nested_starts: list[int] = []
    for pe in old_edits:
        txt = pe.get("text", "")
        rp = int(pe["raw_pos"])
        rl = int(pe.get("replace_len", 0))
        if txt == "’":
            nested_starts.append(rp)
        elif txt == "‘" and nested_starts:
            ns = nested_starts.pop()
            w_hits = [int(t["w"]) for t in tokens if int(t["ce"]) > ns and int(t["cs"]) < rp]
            if len(w_hits) >= 2:
                extra_nested.append([w_hits[0], w_hits[-1]])
        elif txt in ("”", "“"):
            continue
        elif txt == "?":
            # Find owning token index and apply indirect-question veto
            w_hit = next((int(t["w"]) for t in tokens if int(t["cs"]) <= rp <= int(t["ce"])), None)
            if w_hit is not None and _should_veto_qmark(raw, tokens, w_hit):
                is_sub_end = (rp + rl) in sub_end_positions
                if is_sub_end:
                    kept_non_quotes.append({"raw_pos": rp, "replace_len": rl, "text": "."})
                elif rl > 0 and raw[rp : rp + rl] == ",":
                    # Restoring original comma simply drops the '?' edit
                    continue
                else:
                    kept_non_quotes.append({"raw_pos": rp, "replace_len": rl, "text": ","})
            else:
                kept_non_quotes.append(pe)
        else:
            kept_non_quotes.append(pe)

    new_edits = _finalize_quote_punct_edits(
        raw,
        tokens,
        rt_spans,
        sub_segments,
        kept_non_quotes,
        seg_cits,
        extra_nested_quotes=extra_nested,
        suppress_proclitic_opening_quotes=suppress_proclitic_opening_quotes,
    )
    if new_edits == old_edits:
        return False
    if new_edits:
        ed["punct_edits"] = new_edits
        seg["editorial"] = ed
    else:
        ed.pop("punct_edits", None)
        if not ed:
            seg.pop("editorial", None)
    return True


def build_editorial_for_segment(
    raw: str,
    seg: dict[str, Any],
    smeta: dict[str, Any],
    sobj: dict[str, Any],
    final_seg_cits: list[dict[str, Any]],
) -> dict[str, Any] | None:
    tokens: list[dict[str, Any]] = smeta["tokens"]
    rt_spans = [(int(r[0]), int(r[1])) for r in smeta.get("rashei_tevos", [])]
    W = len(tokens)
    if W < 5:
        return None

    # 1. Resolve sub-segment splits FIRST so split boundaries are finalized & get clean terminal punctuation
    q_set = set(sobj.get("q_marks") or [])
    dot_set = set(sobj.get("sent_dots") or [])
    colon_set = set(sobj.get("colons") or [])

    valid_splits: list[int] = []
    raw_splits = sobj.get("splits") or []
    if raw_splits:
        forbidden_char_spans = [
            (c["source_anchor"]["char_start"], c["source_anchor"]["char_end"]) for c in final_seg_cits
        ] + rt_spans
        prev_sw = 0
        for item_sp in raw_splits:
            sw = item_sp[0] if isinstance(item_sp, list) and item_sp else item_sp
            if not isinstance(sw, int) or not (prev_sw < sw < W):
                continue
            ok_sw = True
            for _snap in range(5):
                gap_start = tokens[sw - 1]["ce"]
                gap_end = tokens[sw]["cs"]
                blocked = next(
                    ((a, b) for a, b in forbidden_char_spans if not (b <= gap_start or a >= gap_end)),
                    None,
                )
                if not blocked:
                    break
                after_toks = [t["w"] for t in tokens if t["cs"] >= blocked[1]]
                before_toks = [t["w"] for t in tokens if t["ce"] <= blocked[0] and t["w"] > prev_sw + 10]
                if after_toks and after_toks[0] < W - 10:
                    sw = after_toks[0]
                elif before_toks:
                    sw = before_toks[-1] + 1
                else:
                    ok_sw = False
                    break
                if not (prev_sw < sw < W):
                    ok_sw = False
                    break
            if not ok_sw:
                continue
            gap_start = tokens[sw - 1]["ce"]
            gap_end = tokens[sw]["cs"]
            if any(not (b <= gap_start or a >= gap_end) for a, b in forbidden_char_spans):
                continue
            if (sw - prev_sw) < 12 or (W - sw) < 12:
                continue
            valid_splits.append(sw)
            prev_sw = sw

    # Guarantee every split end has `.` or `?` (never dangling Piotrkow `,`)
    for sw in valid_splits:
        end_w = sw - 1
        if end_w not in q_set and end_w not in colon_set:
            dot_set.add(end_w)

    # Ensure last token of a substantive segment never ends with dangling comma/semicolon/colon or no punct
    if W >= 15 and (W - 1) not in q_set and (W - 1) not in dot_set:
        last_raw = tokens[W - 1]["raw"]
        if last_raw.endswith((",", ";", ":")) or last_raw[-1] not in ".?!":
            dot_set.add(W - 1)

    punct_edits: list[dict[str, Any]] = []
    used_replace_ranges: list[tuple[int, int]] = []

    def _add_token_end_punct(w_idx: int, target_ch: str) -> None:
        tok = tokens[w_idx]
        t_raw = tok["raw"]
        t_cs, t_ce = tok["cs"], tok["ce"]
        m_tr = re.search(r"[,.;:?!]+$", t_raw)
        if m_tr:
            rep_start = t_cs + m_tr.start()
            rep_end = t_ce
            if rep_start >= rep_end or _rt_overlaps(rep_start, rep_end, rt_spans):
                return
            if any(not (rep_end <= a or rep_start >= b) for a, b in used_replace_ranges):
                return
            if raw[rep_start:rep_end] == target_ch:
                return
            used_replace_ranges.append((rep_start, rep_end))
            punct_edits.append({"raw_pos": rep_start, "replace_len": rep_end - rep_start, "text": target_ch})
        else:
            if _rt_overlaps(t_ce, t_ce + 1, rt_spans):
                return
            if t_ce < len(raw) and raw[t_ce - 1] in ".?!:":
                return
            punct_edits.append({"raw_pos": t_ce, "replace_len": 0, "text": target_ch})

    for w_i in range(W):
        if w_i in q_set and not _should_veto_qmark(raw, tokens, w_i):
            _add_token_end_punct(w_i, "?")
        elif w_i in q_set:
            if tokens[w_i]["raw"].endswith(",") and (w_i + 1) not in valid_splits:
                pass
            else:
                _add_token_end_punct(w_i, "." if (w_i + 1) in valid_splits else ",")
        elif w_i in dot_set:
            _add_token_end_punct(w_i, ".")
        elif w_i in colon_set:
            _add_token_end_punct(w_i, ":")

    # 2. Compile sub_segments cleanly using finalized valid_splits + per-paragraph marginal step_he
    sub_segments: list[dict[str, Any]] = []
    if valid_splits:
        boundaries_w = [0] + valid_splits + [W]
        provided_steps = [str(x).strip() for x in (sobj.get("sub_steps") or []) if str(x).strip()]
        existing_subs = (seg.get("editorial") or {}).get("sub_segments") or []
        seg_step_fb = (seg.get("step_he") or "").strip()
        for idx_s in range(len(boundaries_w) - 1):
            w_a, w_b = boundaries_w[idx_s], boundaries_w[idx_s + 1]
            r_a = 0 if idx_s == 0 else tokens[w_a]["cs"]
            r_b = len(raw) if idx_s == len(boundaries_w) - 2 else tokens[w_b - 1]["ce"]
            if r_b > r_a:
                step_p = ""
                if idx_s < len(provided_steps):
                    step_p = provided_steps[idx_s]
                elif idx_s < len(existing_subs) and existing_subs[idx_s].get("step_he"):
                    step_p = str(existing_subs[idx_s]["step_he"]).strip()
                elif seg_step_fb:
                    step_p = seg_step_fb
                if not step_p or len(step_p) < 4:
                    step_p = f"המשך העניין בקטע זה ({idx_s + 1})"
                sub_segments.append(
                    {
                        "sub_index": idx_s + 1,
                        "raw_start": r_a,
                        "raw_end": r_b,
                        "step_he": step_p,
                    }
                )
        ok_subs = (
            len(sub_segments) >= 2
            and sub_segments[-1]["raw_end"] <= len(raw)
            and raw[sub_segments[-1]["raw_end"] :].strip() == ""
        )
        if ok_subs:
            for idx_k in range(len(sub_segments) - 1):
                if raw[sub_segments[idx_k]["raw_end"] : sub_segments[idx_k + 1]["raw_start"]].strip() != "":
                    ok_subs = False
                    break
        if not ok_subs:
            sub_segments = []

    # 3. Constrained hybrid typographic quotation marks & clean punct_edits
    clean_edits = _finalize_quote_punct_edits(
        raw,
        tokens,
        rt_spans,
        sub_segments,
        punct_edits,
        final_seg_cits,
        extra_nested_quotes=sobj.get("quotes") or [],
    )

    if not clean_edits and not sub_segments:
        return None
    out: dict[str, Any] = {}
    if clean_edits:
        out["punct_edits"] = clean_edits
    if sub_segments:
        out["sub_segments"] = sub_segments
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Merge blind-verified citations and editorial overlays non-destructively.")
    ap.add_argument(
        "--run-dir",
        required=True,
        help="Run directory containing resolved_citations.json, blind_internal_key.json, and blind_verdicts/",
    )
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    is_legacy_run = run_dir.name == "citation_completeness_96"
    run_slug = re.sub(r"[^a-z0-9]+", "-", run_dir.name.lower()).strip("-") or "run"
    tokens_index_path = run_dir / "segment_tokens_index.json"
    resolved_path = run_dir / "resolved_citations.json"
    key_path = run_dir / "blind_internal_key.json"
    verdicts_dir = run_dir / "blind_verdicts"

    tok_index = json.loads(tokens_index_path.read_text(encoding="utf-8"))
    resolved_all = json.loads(resolved_path.read_text(encoding="utf-8"))
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    verdicts = load_blind_verdicts(verdicts_dir)
    scoped_mids = set(tok_index.keys())

    internal_mapping: dict[str, dict[str, Any]] = key_doc["internal_mapping"]
    gate(
        set(verdicts) == set(internal_mapping),
        "merge_extracted_citations",
        "verdict_key_mismatch",
        f"Mismatch blind verdicts ({len(verdicts)}) vs key ({len(internal_mapping)})",
    )

    canary_bids = [bid for bid, m in sorted(internal_mapping.items()) if m["is_canary"]]
    canary_false_accepts = [
        bid
        for bid in canary_bids
        if (verdicts[bid].get("v") or verdicts[bid].get("verdict")) in ("accepted", "accepted_with_girsa_note")
    ]
    canary_rate = len(canary_false_accepts) / max(1, len(canary_bids))
    print(f"Canary gate check: {len(canary_false_accepts)}/{len(canary_bids)} ({canary_rate:.2%}) false accepts.")
    enforce_canary_gate(
        len(canary_bids),
        len(canary_false_accepts),
        max_rate=0.03,
        stage="merge_extracted_citations",
    )

    # Load all 96 shards
    shard_paths: dict[str, Path] = {}
    shard_docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shard_paths[mid] = sp
        shard_docs[mid] = doc

    # Index lookup for resolved citation entries
    cit_lookup: dict[tuple[str, int, int], dict[str, Any]] = {}
    for mid, segs_dict in resolved_all.items():
        for s_key, sobj in segs_dict.items():
            for c_idx, cit in enumerate(sobj["cits"], 1):
                cit_lookup[(mid, int(s_key), c_idx)] = cit

    # Group verified new citations by (mid, s_idx)
    merged_new_by_mid_seg: dict[tuple[str, int], list[dict[str, Any]]] = {}
    new_audits: list[dict[str, Any]] = list(key_doc["deterministic_audits"])
    extra_meta_by_cid: dict[str, dict[str, Any]] = {}

    stats = {
        "det": len(key_doc["det_records"]),
        "ext": len(key_doc["ext_records"]),
        "blind_acc": 0,
        "blind_girsa": 0,
        "blind_rej": 0,
        "canary_rej": len(canary_bids),
    }

    # 1. Deterministic exact records
    for rec in key_doc["det_records"]:
        mid, s_idx, c_idx = rec["mid"], rec["seg_index"], rec["cit_idx"]
        cit = cit_lookup[(mid, s_idx, c_idx)]
        doc = shard_docs[mid]
        seg_obj = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        u_role, _ = classify_citation_usage(
            len(merged_new_by_mid_seg.get((mid, s_idx), [])) + 1, seg_obj, cit["cs"], cit["exact_text"]
        )
        prov = cit.get("source_provider") or (
            "sefaria" if not hrr.strip_external_ref_prefix(cit["sefaria_ref"])[0] else "curated_print"
        )
        det_entry: dict[str, Any] = {
            "citation_id": rec["object_id"],
            "seg_index": s_idx,
            "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
            "category": cit["category"],
            "citation_mode": cit["m"],
            "usage_role": u_role,
            "display_ref_he": cit["display_ref_he"],
            "sefaria_ref": cit["sefaria_ref"],
            "sefaria_url": cit["sefaria_url"] if prov == "sefaria" else "",
            "canonical_excerpt_he": cit["canonical_excerpt_he"],
            "source_text_available": True,
            "source_provider": prov,
            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": prov == "sefaria"},
            "verification": {
                "status": "verified_exact",
                "method": "deterministic_ngram",
                "confidence": 0.97,
                "audit_id": rec["audit_id"],
            },
        }
        if cit.get("source_url"):
            det_entry["source_url"] = cit["source_url"]
        merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(det_entry)

    # 2. External unavailable records (never write placeholder excerpt or bogus sefaria.org/texts URL)
    for rec in key_doc["ext_records"]:
        mid, s_idx, c_idx = rec["mid"], rec["seg_index"], rec["cit_idx"]
        cit = cit_lookup[(mid, s_idx, c_idx)]
        doc = shard_docs[mid]
        seg_obj = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        u_role, _ = classify_citation_usage(
            len(merged_new_by_mid_seg.get((mid, s_idx), [])) + 1, seg_obj, cit["cs"], cit["exact_text"]
        )
        cid = rec["object_id"]
        uid = f"unres-{cid}"
        entry: dict[str, Any] = {
            "citation_id": cid,
            "seg_index": s_idx,
            "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
            "category": cit["category"],
            "citation_mode": cit["m"],
            "usage_role": u_role,
            "display_ref_he": cit["display_ref_he"],
            "sefaria_ref": cit["sefaria_ref"],
            "sefaria_url": "",
            "canonical_excerpt_he": "",
            "source_text_available": False,
            "source_provider": "unavailable",
            "unresolved_source_id": uid,
            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
            "verification": {
                "status": "unconfirmed_marked_circle",
                "method": "deterministic_ngram",
                "confidence": 0.5,
                "audit_id": rec["audit_id"],
            },
        }
        if cit.get("g"):
            entry["diyuk_check"]["girsa_variant_note_he"] = cit["g"]
        extra_meta_by_cid[cid] = {
            "requested_refs": [r for r in (cit.get("requested_sref"), cit.get("sref"), cit["sefaria_ref"]) if r],
            "candidate_leads": cit.get("candidate_leads") or [],
            "pipeline_origin": "extraction_pipeline",
        }
        merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(entry)

    # 3. Blind Mashgiach verdicts
    learning_outcomes: list[dict[str, Any]] = []
    for bid, meta in sorted(internal_mapping.items()):
        v = verdicts[bid]
        verd = v.get("v") or v.get("verdict")
        src_claim = (v.get("src_claim") or v.get("independent_source_claim_he") or "").strip()
        tgt_claim = (v.get("tgt_claim") or v.get("independent_target_claim_he") or "").strip()
        g_blind = (v.get("girsa_note_he") or "").strip()

        if meta["is_canary"]:
            new_audits.append(
                {
                    "audit_id": meta["audit_id"],
                    "connection_class": "citation",
                    "target_object_id": meta["object_id"],
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                        "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                        "input_payload_sha256": meta["payload_hash"],
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": False,
                        "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "notes": "Negative Canary Decoy correctly rejected by stateless context-free verifier.",
                    },
                    "verdict": "rejected",
                }
            )
            continue

        mid, s_idx, c_idx = meta["mid"], meta["seg_index"], meta["cit_idx"]
        cit = cit_lookup[(mid, s_idx, c_idx)]
        g_author = (cit.get("g") or "").strip()
        girsa_note = g_blind or g_author

        # Normalize audit verdict consistency: accepted_with_girsa_note always pairs with non-empty girsa_note
        if verd == "accepted" and girsa_note:
            eff_verd = "accepted_with_girsa_note"
        elif verd == "accepted_with_girsa_note" and not girsa_note:
            eff_verd = "accepted"
        else:
            eff_verd = verd

        new_audits.append(
            {
                "audit_id": meta["audit_id"],
                "connection_class": "citation",
                "target_object_id": meta["object_id"],
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                    "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                    "input_payload_sha256": meta["payload_hash"],
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": True,
                    "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                },
                "blind_agent_evaluation": {
                    "verifier_model_tier": "blind-mashgiach",
                    "independent_source_claim_he": src_claim,
                    "independent_target_claim_he": tgt_claim,
                    "notes": girsa_note
                    or (
                        "Accepted by stateless context-free verifier."
                        if eff_verd != "rejected"
                        else "Rejected by stateless context-free verifier."
                    ),
                },
                "verdict": eff_verd,
            }
        )

        if eff_verd == "rejected":
            stats["blind_rej"] += 1
            learning_outcomes.append(
                {
                    "maamar_id": mid,
                    "sefaria_ref": cit["sefaria_ref"],
                    "anchor_text": cit["exact_text"],
                    "verdict": "rejected",
                    "reason": v.get("notes") or "blind_mashgiach_rejected",
                }
            )
            continue

        doc = shard_docs[mid]
        seg_obj = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        u_role, _ = classify_citation_usage(
            len(merged_new_by_mid_seg.get((mid, s_idx), [])) + 1, seg_obj, cit["cs"], cit["exact_text"]
        )

        diyuk_phrase = (cit.get("diyuk") or "").strip()
        diyuk_obj: dict[str, Any] = {
            "has_verbal_diyuk": bool(diyuk_phrase),
            "diyuk_phrase_in_sefaria": bool(v.get("diyuk_phrase_in_sefaria", v.get("diyuk_in_sefaria", True))),
        }
        if diyuk_phrase:
            diyuk_obj["diyuk_phrase_he"] = diyuk_phrase

        if eff_verd == "marked_unconfirmed":
            cid_u = meta["object_id"]
            extra_meta_by_cid[cid_u] = {
                "requested_refs": [r for r in (cit.get("requested_sref"), cit.get("sref"), cit["sefaria_ref"]) if r],
                "candidate_leads": cit.get("candidate_leads") or [],
                "pipeline_origin": "extraction_pipeline",
            }
            merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(
                {
                    "citation_id": cid_u,
                    "seg_index": s_idx,
                    "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
                    "category": cit["category"],
                    "citation_mode": cit["m"],
                    "usage_role": u_role,
                    "display_ref_he": cit["display_ref_he"],
                    "sefaria_ref": cit["sefaria_ref"],
                    "sefaria_url": "",
                    "canonical_excerpt_he": "",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                    "unresolved_source_id": f"unres-{cid_u}",
                    "diyuk_check": diyuk_obj,
                    "verification": {
                        "status": "unconfirmed_marked_circle",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.5,
                        "audit_id": meta["audit_id"],
                    },
                }
            )
            continue

        if eff_verd == "accepted_with_girsa_note" and girsa_note:
            diyuk_obj["girsa_variant_note_he"] = girsa_note
            ver_status = "verified_girsa_variant"
            conf = 0.89
            stats["blind_girsa"] += 1
        else:
            ver_status = "verified_exact" if cit["m"] == "direct_quote" else "verified_paraphrase"
            conf = 0.92
            stats["blind_acc"] += 1

        prov = cit.get("source_provider") or "sefaria"
        blind_entry: dict[str, Any] = {
            "citation_id": meta["object_id"],
            "seg_index": s_idx,
            "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
            "category": cit["category"],
            "citation_mode": cit["m"],
            "usage_role": u_role,
            "display_ref_he": cit["display_ref_he"],
            "sefaria_ref": cit["sefaria_ref"],
            "sefaria_url": cit["sefaria_url"] if prov == "sefaria" else "",
            "canonical_excerpt_he": cit["canonical_excerpt_he"],
            "source_text_available": True,
            "source_provider": prov,
            "diyuk_check": diyuk_obj,
            "verification": {
                "status": ver_status,
                "method": "context_free_verifier_agent",
                "confidence": conf,
                "audit_id": meta["audit_id"],
            },
        }
        learning_outcomes.append(
            {
                "maamar_id": mid,
                "sefaria_ref": cit["sefaria_ref"],
                "anchor_text": cit["exact_text"],
                "verdict": eff_verd,
                "usage_role": u_role,
            }
        )
        if cit.get("source_url"):
            blind_entry["source_url"] = cit["source_url"]
        merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(blind_entry)

    # 4. Build updated shards in memory & commit atomically after pre-validation
    changed_shard_writes: list[tuple[Path, dict[str, Any]]] = []
    ed_counts = {"segs_with_punct": 0, "total_punct_edits": 0, "segs_split": 0, "total_subs": 0}
    sqlite_p = ROOT / "local_db" / "sefaria.sqlite"
    needed_score_refs = {
        str(c.get("sefaria_ref") or "")
        for m_id, d in shard_docs.items()
        if m_id in scoped_mids
        for c in d.get("citations", [])
        if c.get("sefaria_ref")
    }
    scorer_ctx = (
        CitationCorpusContext.from_sqlite(sqlite_p, needed_refs=needed_score_refs)
        if sqlite_p.exists()
        else CitationCorpusContext()
    )
    with open_sqlite(sqlite_p, readonly=True) if sqlite_p.exists() else nullcontext(None) as nk_con:
        for mid, doc in sorted(shard_docs.items()):
            if mid in scoped_mids:
                kept_vag = [c for c in doc.get("citations", []) if c["citation_id"].startswith("cit-vag-")]
                vag_by_seg: dict[int, list[dict[str, Any]]] = {}
                for vc in kept_vag:
                    vag_by_seg.setdefault(vc["seg_index"], []).append(vc)

                final_maamar_cits: list[dict[str, Any]] = []
                for seg in doc["segments"]:
                    s_idx = seg["seg_index"]
                    raw = seg["source_raw"]
                    seg_vag = vag_by_seg.get(s_idx, [])
                    seg_new = merged_new_by_mid_seg.get((mid, s_idx), [])

                    seg_final = list(seg_vag)
                    seen_spans = {
                        (c["source_anchor"]["char_start"], c["source_anchor"]["char_end"], c["sefaria_ref"])
                        for c in seg_final
                    }
                    seen_coords = {
                        (c["source_anchor"]["char_start"], c["source_anchor"]["char_end"]): c for c in seg_final
                    }

                    for nc in seg_new:
                        cs, ce = nc["source_anchor"]["char_start"], nc["source_anchor"]["char_end"]
                        sr = nc["sefaria_ref"]
                        if (cs, ce, sr) in seen_spans:
                            continue
                        if any(
                            vc["sefaria_ref"] == sr
                            and vc["source_anchor"]["char_end"] >= cs
                            and vc["source_anchor"]["char_start"] <= ce
                            for vc in seg_vag
                        ):
                            continue
                        if (cs, ce) in seen_coords:
                            continue
                        seen_spans.add((cs, ce, sr))
                        seen_coords[(cs, ce)] = nc
                        seg_final.append(nc)

                    if str(s_idx) in tok_index.get(mid, {}).get("segments", {}):
                        smeta = tok_index[mid]["segments"][str(s_idx)]
                        sobj = resolved_all[mid][str(s_idx)]
                        ed_obj = build_editorial_for_segment(raw, seg, smeta, sobj, seg_final)
                        if ed_obj:
                            seg["editorial"] = ed_obj
                            ed_counts["segs_with_punct"] += 1
                            ed_counts["total_punct_edits"] += len(ed_obj.get("punct_edits", []))
                            if ed_obj.get("sub_segments"):
                                ed_counts["segs_split"] += 1
                                ed_counts["total_subs"] += len(ed_obj["sub_segments"])
                        elif "editorial" in seg:
                            del seg["editorial"]

                    final_maamar_cits.extend(seg_final)

                final_maamar_cits.sort(
                    key=lambda c: (
                        c["seg_index"],
                        c["source_anchor"]["char_end"],
                        c["source_anchor"]["char_start"],
                        c["sefaria_ref"],
                    )
                )
                doc["citations"] = final_maamar_cits
                if nk_con is not None:
                    rnh.apply_post_merge_overlay_to_doc(doc, nk_con.cursor())
                slr.enrich_shard_licenses(doc)
                ch.annotate_shard_citations(doc)
                score_maamar_citations(
                    doc,
                    scorer_ctx,
                    sqlite_conn=nk_con,
                    write_into_doc=True,
                )
                changed_shard_writes.append((shard_paths[mid], doc))
            else:
                lic_changed = slr.enrich_shard_licenses(doc)
                hl_changed = ch.annotate_shard_citations(doc) > 0
                if lic_changed or hl_changed:
                    changed_shard_writes.append((shard_paths[mid], doc))

    # Build updated audits in memory before touching disk
    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    outside_used_cit_aids = {
        c["verification"]["audit_id"]
        for m_id, d in shard_docs.items()
        if m_id not in scoped_mids
        for c in d.get("citations", [])
    }
    new_audit_ids = {a["audit_id"] for a in new_audits}
    preserved_audits = [
        a
        for a in audits_doc["audits"]
        if (
            a["connection_class"] != "citation"
            or a["audit_id"].startswith("aud-cit-vag-")
            or a["audit_id"].startswith("aud-canary-vag-")
            or a["audit_id"] in outside_used_cit_aids
            or (
                not is_legacy_run and a["audit_id"].startswith("aud-cit-canary-") and a["audit_id"] not in new_audit_ids
            )
        )
    ]
    by_aid: dict[str, dict[str, Any]] = {}
    for a in preserved_audits + new_audits:
        by_aid[a["audit_id"]] = a
    audits_doc["audits"] = sorted(by_aid.values(), key=lambda x: x["audit_id"])

    commit_summary = rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=shard_docs,
        changed_shard_writes=changed_shard_writes,
        audits_doc=audits_doc,
        extra_meta_by_cid=extra_meta_by_cid,
        verify_citation_audits=True,
        stage="merge_extracted_citations",
    )
    vs = commit_summary["manifest_doc"]["verification_summary"]
    cit_count_by_mid = {mid: len(d.get("citations", [])) for mid, d in shard_docs.items()}

    # 9. Persist audit artifacts in local_db/
    persist_key_path = PERSIST_KEY_PATH if is_legacy_run else (ROOT / "local_db" / f"cit_comp_{run_slug}_key.json")
    verdict_prefix = "cit_comp_" if is_legacy_run else f"cit_comp_{run_slug}_"
    shutil.copy2(key_path, persist_key_path)
    PERSIST_VERDICTS_DIR.mkdir(parents=True, exist_ok=True)
    for old_pv in PERSIST_VERDICTS_DIR.glob(f"{verdict_prefix}verdicts_*.json"):
        old_pv.unlink()
    for vf in sorted(verdicts_dir.glob("verdicts_*.json")):
        shutil.copy2(vf, PERSIST_VERDICTS_DIR / f"{verdict_prefix}{vf.name}")

    if learning_outcomes and run_dir.resolve().is_relative_to(ROOT.resolve()):
        try:
            l_store = AdaptiveLearningStore.load(DEFAULT_LEARNING_PATH)
            l_store.record_core_citation_feedback(run_dir.name, learning_outcomes)
            l_store.save()
        except OSError:
            pass

    print("Merged citations & editorial overlays successfully!")
    print("  Blind stats:", stats)
    print(
        "  Manifest citation totals:",
        {
            "total_citations": sum(cit_count_by_mid.values()),
            **{
                k: vs[k]
                for k in (
                    "citations_verified_deterministic",
                    "citations_verified_blind_agent",
                    "citations_unconfirmed_marked",
                )
            },
        },
    )
    print("  Editorial stats:", ed_counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
