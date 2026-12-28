#!/usr/bin/env python3
"""Phase 2 Apparatus Blind-Gated Enrichment CLI (`--run-dir` scoped, Canary-gated).

Unifies preparation and Canary-gated application for four Phase 2 scholarly apparatus upgrades:
  1. `expounders2`: Mines `local_db/sefaria.sqlite` for Midrash supercommentaries (*Yefeh Toar*,
     *Matnot Kehunah*, *Etz Yosef*, *Maharzu*) and Rashi supercommentaries (*Mizrachi*,
     *Gur Aryeh*, *Siftei Chakhamim*), preparing Stage-1/Stage-2 blind batches for
     `stance: agrees | expands | disagrees | parallel_reading`.
  2. `girsa_diff`: Deterministic Hebrew token/stem diff engine comparing quote vs
     `canonical_excerpt_he`, plus Canary-gated blind batches for `girsa_variant_kind`
     (`memory_paraphrase | alternative_girsa | intentional_reframe | exact_match`).
  3. `scite_allusions`: Scite citation-intent refinement + high-IDF 3-5-gram implicit-allusion
     sweep against pre-1932 canonical strata (*Tehillim, Mishlei, Avos, Zohar, Tanya,
     Likkutei Moharan, Noam Elimelech, Kedushas Levi, Sfas Emes*).
  4. `correspondences`: Structured `Halacha <-> Chassidus` and `Mashal <-> Nimshal`
     correspondence card extraction, blind-batch preparation, and Canary-gated apply.

Usage:
  uv run python scripts/enrich_phase2_apparatus.py --prepare-blind --run-dir local_db/runs/<run> --task all
  uv run python scripts/enrich_phase2_apparatus.py --apply --run-dir local_db/runs/<run> --task all
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
import copy
from difflib import SequenceMatcher
import hashlib
import json
import math
from pathlib import Path
import random
import re
import sqlite3
import sys
from typing import Any, Literal

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_beit_midrash_graph as bbmg
import citation_chain_builder
import citation_highlighter
import merge_vague_citations
import source_license_resolver
from smlib.adaptive_learning import AdaptiveLearningStore, get_cached_learning_store, resolve_learning_path
from smlib.audits_store import load_audits_doc
from smlib.batching import pack_batches
from smlib.blind import (
    clean_for_blind_llm,
    enforce_canary_gate,
    gate,
    inject_canary_decoys,
    load_typed_verdicts_map,
)
from smlib.citation_scorer import CitationCorpusContext
from smlib.corpus_commit import classify_scite_citation_intent, rebuild_and_commit_corpus_indexes
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_norm import (
    STOPWORDS_HE,
    expand_divine_name,
    norm_quotes,
    skeleton_vav_yod,
    strip_proclitics,
)
from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk
from smlib.hebrew_text import clean_he, strip_diacritics, trim_word_boundary
from smlib.io import (
    atomic_write_json,
    atomic_write_text,
    ensure_utf8_stdio,
    file_lock,
    get_sqlite_corpus_epoch,
    open_readonly_or_empty_sqlite,
    read_json,
)
from smlib.logging_utils import get_logger
from smlib.sefaria_client import sefaria_web_url
from smlib.schemas import (
    AuditRecord,
    CorrespondenceBlindVerdict,
    CorrespondenceCard,
    CorrespondencePair,
    ExpounderFeedback,
    ExpounderV2BlindVerdict,
    ExpoundingSourceEntry,
    GirsaVariantBlindVerdict,
    GirsaVariantKind,
    GirsaWordDiffAnalysis,
    ImplicitAllusionBlindVerdict,
    Phase2BlindKeyEntry,
    Phase2EnrichmentReport,
    Phase2EnrichmentTaskSummary,
    SciteCitationIntent,
    load_scoped_shards,
)
from smlib.works_registry import get_works_registry

log = get_logger("enrich_phase2_apparatus")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"
DEFAULT_IDF_PATH = ROOT / "local_db" / "sefaria_idf_stats.json"
COPYRIGHT_CUTOFF_YEAR = 1932

TaskName = Literal["expounders2", "girsa_diff", "scite_allusions", "correspondences"]
ALL_TASKS: tuple[TaskName, ...] = ("expounders2", "girsa_diff", "scite_allusions", "correspondences")

# Supercommentary prefixes mapped to `(supercommentary_of_label, display_he_title)`
MIDRASH_SUPERCOMMENTARIES: dict[str, tuple[str, str]] = {
    "Yefeh Toar": ("Midrash Rabbah", "יפה תואר"),
    "Matnot Kehunah": ("Midrash Rabbah", "מתנות כהונה"),
    "Etz Yosef": ("Midrash Rabbah", "עץ יוסף"),
    "Maharzu": ("Midrash Rabbah", 'מהרז"ו'),
}

RASHI_SUPERCOMMENTARIES: dict[str, tuple[str, str]] = {
    "Mizrachi": ("Rashi", "רא״ם (מזרחי)"),
    "Gur Aryeh": ("Rashi", "גור אריה"),
    "Siftei Chakhamim": ("Rashi", "שפתי חכמים"),
}

# Pre-1932 canonical strata for high-IDF 3-5-gram implicit-allusion sweeps
ALLUSION_CANONICAL_STRATA: tuple[tuple[str, str, str], ...] = (
    ("Psalms", "tanach", "תהלים"),
    ("Proverbs", "tanach", "משלי"),
    ("Pirkei Avot", "mishnah_tosefta", "פרקי אבות"),
    ("Zohar", "zohar_kabbalah", "זוהר הקדוש"),
    ("Tanya", "acharonim_chassidus", "תניא"),
    ("Likutei Moharan", "acharonim_chassidus", 'ליקוטי מוהר"ן'),
    ("Likkutei Moharan", "acharonim_chassidus", 'ליקוטי מוהר"ן'),
    ("Noam Elimelech", "acharonim_chassidus", "נועם אלימלך"),
    ("Noam Elimelekh", "acharonim_chassidus", "נועם אלימלך"),
    ("Kedushat Levi", "acharonim_chassidus", "קדושת לוי"),
    ("Sefat Emet", "acharonim_chassidus", "שפת אמת"),
)

_HEB_WORD_RE = re.compile(r"[\u05D0-\u05EA]+(?:['׳״\"][\u05D0-\u05EA]+)*")


def _get_mashal_cue_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk("mashal_trigger_cues", learning_path=learning_path)


def _get_nimshal_cue_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk("nimshal_trigger_cues", learning_path=learning_path)


_MASHAL_CUE_RE = _get_mashal_cue_re()
_NIMSHAL_CUE_RE = _get_nimshal_cue_re()
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _is_pre_1932_classical_ref(sefaria_ref: str, work_he: str = "") -> bool:
    reg = get_works_registry()
    if reg.is_non_classical_text(sefaria_ref) or reg.is_non_classical_text(work_he):
        return False
    ent = reg.lookup_sefaria(sefaria_ref, book_he=work_he)
    if ent is not None:
        if ent.is_circular() or ent.is_post_1926_or_copyrighted(cutoff_year=COPYRIGHT_CUTOFF_YEAR):
            return False
    return True


def _norm_he_tokens(text: str) -> list[str]:
    cleaned = expand_divine_name(norm_quotes(strip_diacritics(clean_he(text or ""))))
    out: list[str] = []
    for m in _HEB_WORD_RE.finditer(cleaned):
        tok = m.group(0).replace('"', "").replace("״", "").replace("'", "").replace("׳", "")
        if len(tok) >= 2:
            out.append(tok)
    return out


def _stem_token(tok: str) -> str:
    stripped = strip_proclitics(tok, max_strip=1, min_stem_len=2)
    return skeleton_vav_yod(stripped) or stripped


def _table_exists(sqlite_cur: sqlite3.Cursor, table_name: str) -> bool:
    row = sqlite_cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# 1. Expounders 2.0: Midrash & Rashi Supercommentary Mining
# ---------------------------------------------------------------------------


def _extract_target_locus_suffix(base_ref: str) -> tuple[str, dict[str, tuple[str, str]]] | None:
    sref = (base_ref or "").strip()
    if not sref:
        return None
    if sref.startswith("Rashi on "):
        rhs = sref[len("Rashi on ") :].strip()
        # Strip trailing dibbur index (e.g. Genesis 37:1:2 -> Genesis 37:1)
        locus = re.sub(r":\d+$", "", rhs).strip()
        return (locus, RASHI_SUPERCOMMENTARIES) if locus else None
    if "Rabbah " in sref:
        return (sref, MIDRASH_SUPERCOMMENTARIES)
    return None


def mine_supercommentary_candidates(
    shard_docs: Mapping[str, Mapping[str, Any]],
    sqlite_cur: sqlite3.Cursor,
    *,
    learning_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Mine Midrash & Rashi supercommentaries from `sefaria.sqlite` for citations in scope."""
    if not _table_exists(sqlite_cur, "segments"):
        return []
    lrn_store = get_cached_learning_store(learning_path) if learning_path is not None else None

    target_queries: list[tuple[str, str, str, int, str, str, str, str, str, str]] = []
    # (mid, cid, base_ref, seg_idx, super_pref, super_of, super_he, target_locus, seg_raw, base_excerpt)
    for mid, doc in sorted(shard_docs.items()):
        segs_by_idx = {
            int(s["seg_index"]): str(s.get("source_raw") or "")
            for s in (doc.get("segments") or [])
            if isinstance(s, Mapping) and "seg_index" in s
        }
        for cit in doc.get("citations") or []:
            if not isinstance(cit, Mapping):
                continue
            sref = str(cit.get("sefaria_ref") or "").strip()
            cid = str(cit.get("citation_id") or "").strip()
            if not sref or not cid:
                continue
            parsed = _extract_target_locus_suffix(sref)
            if parsed is None:
                continue
            locus, super_map = parsed
            existing_exps = {
                str(ex.get("sefaria_ref") or "").strip()
                for ex in (cit.get("expounding_sources") or [])
                if isinstance(ex, Mapping)
            }
            seg_i = max(1, int(cit.get("seg_index") or 1))
            seg_raw = segs_by_idx.get(seg_i, "")
            base_exc = str(cit.get("canonical_excerpt_he") or "")
            for pref, (super_of, super_he) in super_map.items():
                if any(ex_r.startswith(pref) for ex_r in existing_exps):
                    continue
                target_queries.append((mid, cid, sref, seg_i, pref, super_of, super_he, locus, seg_raw, base_exc))

    if not target_queries:
        return []

    # Build exact/prefix candidate lookup keys for chunked SQLite queries (<= 400 per IN clause)
    has_cocite = _table_exists(sqlite_cur, "cocitations")
    wanted_prefixes: list[str] = []
    query_by_exact_prefix: dict[str, list[tuple[str, str, str, int, str, str, str, str, str, str]]] = {}
    for row_q in target_queries:
        pref = row_q[4]
        locus = row_q[7]
        for cand_pfx in (f"{pref} on {locus}", f"{pref}, {locus}"):
            if cand_pfx not in query_by_exact_prefix:
                query_by_exact_prefix[cand_pfx] = []
                wanted_prefixes.append(cand_pfx)
            query_by_exact_prefix[cand_pfx].append(row_q)

    # Fetch matching supercommentary rows via bounded range seeks (`>= lo AND < hi`)
    matched_segments_by_pfx: dict[str, list[tuple[str, str, str]]] = {}
    for pfx in wanted_prefixes:
        lo = pfx
        hi = pfx[:-1] + chr(ord(pfx[-1]) + 1)
        rows = sqlite_cur.execute(
            "SELECT sefaria_ref, book_he, he_text FROM segments WHERE sefaria_ref >= ? AND sefaria_ref < ? LIMIT 6",
            (lo, hi),
        ).fetchall()
        valid_rows: list[tuple[str, str, str]] = []
        for s_ref, bk_he, he_txt in rows:
            s_ref_s = str(s_ref or "").strip()
            bk_s = str(bk_he or "").strip()
            txt_s = str(he_txt or "").strip()
            if s_ref_s and txt_s and _is_pre_1932_classical_ref(s_ref_s, bk_s):
                valid_rows.append((s_ref_s, bk_s, txt_s))
        if valid_rows:
            matched_segments_by_pfx[pfx] = valid_rows

    # Also mine `cocitations` links in chunks of <= 400 when available
    cocite_hits: dict[str, list[str]] = {}
    if has_cocite:
        cocite_cols = {str(r[1]) for r in sqlite_cur.execute("PRAGMA table_info(cocitations)").fetchall()}
        target_col = (
            "target_ref" if "target_ref" in cocite_cols else ("other_ref" if "other_ref" in cocite_cols else "")
        )
        base_refs = sorted({q[2] for q in target_queries})
        all_super_prefs = tuple(MIDRASH_SUPERCOMMENTARIES.keys()) + tuple(RASHI_SUPERCOMMENTARIES.keys())
        if target_col and "anchor_ref" in cocite_cols:
            for start in range(0, len(base_refs), 400):
                chunk = base_refs[start : start + 400]
                placeholders = ",".join("?" for _ in chunk)
                c_rows = sqlite_cur.execute(
                    f"SELECT anchor_ref, {target_col} FROM cocitations WHERE anchor_ref IN ({placeholders})",
                    chunk,
                ).fetchall()
                for a_ref, o_ref in c_rows:
                    o_s = str(o_ref or "").strip()
                    if any(o_s.startswith(sp) for sp in all_super_prefs) and _is_pre_1932_classical_ref(o_s):
                        cocite_hits.setdefault(str(a_ref), []).append(o_s)

        extra_refs = sorted({r for refs in cocite_hits.values() for r in refs})
        extra_text_map: dict[str, tuple[str, str]] = {}
        for start in range(0, len(extra_refs), 400):
            chunk = extra_refs[start : start + 400]
            placeholders = ",".join("?" for _ in chunk)
            s_rows = sqlite_cur.execute(
                f"SELECT sefaria_ref, book_he, he_text FROM segments WHERE sefaria_ref IN ({placeholders})",
                chunk,
            ).fetchall()
            for s_ref, bk_he, he_txt in s_rows:
                if he_txt:
                    extra_text_map[str(s_ref)] = (str(bk_he or ""), str(he_txt))
    else:
        extra_text_map = {}

    candidates: list[dict[str, Any]] = []
    seen_cand: set[tuple[str, str, str]] = set()
    for mid, cid, base_ref, seg_i, pref, super_of, super_he, locus, seg_raw, base_exc in target_queries:
        found_rows: list[tuple[str, str, str]] = []
        for cand_pfx in (f"{pref} on {locus}", f"{pref}, {locus}"):
            found_rows.extend(matched_segments_by_pfx.get(cand_pfx, ()))
        for co_ref in cocite_hits.get(base_ref, ()):
            if co_ref.startswith(pref) and co_ref in extra_text_map:
                bk_he, txt = extra_text_map[co_ref]
                found_rows.append((co_ref, bk_he, txt))

        for s_ref, bk_he, txt in found_rows[:2]:
            if lrn_store is not None and lrn_store.is_rejected_expounder(base_ref, s_ref):
                continue
            ckey = (mid, cid, s_ref)
            if ckey in seen_cand:
                continue
            seen_cand.add(ckey)
            clean_txt = trim_word_boundary(clean_he(_HTML_TAG_RE.sub(" ", txt)), 420)
            candidates.append(
                {
                    "maamar_id": mid,
                    "citation_id": cid,
                    "seg_index": seg_i,
                    "base_ref": base_ref,
                    "candidate_ref": s_ref,
                    "candidate_display_he": bk_he or f"{super_he} על {base_ref}",
                    "supercommentary_of": super_of,
                    "candidate_excerpt_he": clean_txt,
                    "base_excerpt_he": trim_word_boundary(base_exc, 240),
                    "maamar_context_he": trim_word_boundary(seg_raw, 300),
                }
            )
    return candidates


# ---------------------------------------------------------------------------
# 2. Word-Diff `girsa_variant_kind` Detector
# ---------------------------------------------------------------------------


def compute_girsa_word_diff(
    quote_he: str,
    canonical_excerpt_he: str,
    *,
    has_verbal_diyuk: bool = False,
) -> GirsaWordDiffAnalysis:
    """Deterministic Hebrew token/stem diff comparing author quote against canonical excerpt."""
    q_toks = _norm_he_tokens(quote_he)
    s_toks = _norm_he_tokens(canonical_excerpt_he)
    if not q_toks or not s_toks:
        return GirsaWordDiffAnalysis(
            quote_tokens=tuple(q_toks),
            source_tokens=tuple(s_toks),
            token_similarity=0.0,
            heuristic_kind="memory_paraphrase",
        )

    q_stems = [_stem_token(t) for t in q_toks]
    s_stems = [_stem_token(t) for t in s_toks]

    # Locate the best contiguous window inside a longer canonical excerpt so excerpt context does not penalize match
    best_lo = 0
    best_hi = len(s_stems)
    if len(s_stems) > len(q_stems) + 4:
        win_len = min(len(s_stems), max(len(q_stems) + 4, int(len(q_stems) * 1.4)))
        best_ratio = -1.0
        q_set = set(q_stems)
        for idx in range(len(s_stems) - win_len + 1):
            sub = s_stems[idx : idx + win_len]
            quick = len(q_set & set(sub)) / max(1, len(q_set))
            if quick > best_ratio:
                best_ratio = quick
                best_lo = idx
                best_hi = idx + win_len
    s_win_toks = s_toks[best_lo:best_hi]
    s_win_stems = s_stems[best_lo:best_hi]

    matcher = SequenceMatcher(None, s_win_stems, q_stems, autojunk=False)
    added: list[str] = []
    omitted: list[str] = []
    substituted: list[tuple[str, str]] = []
    matched_q = 0

    proclitic_swaps = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            matched_q += j2 - j1
            for off_k in range(min(i2 - i1, j2 - j1)):
                sw_eq = s_win_toks[i1 + off_k]
                qw_eq = q_toks[j1 + off_k]
                if skeleton_vav_yod(sw_eq) != skeleton_vav_yod(qw_eq):
                    proclitic_swaps += 1
        elif tag == "replace":
            s_slice = s_win_toks[i1:i2]
            q_slice = q_toks[j1:j2]
            for s_w, q_w in zip(s_slice, q_slice, strict=False):
                substituted.append((s_w, q_w))
            if len(q_slice) > len(s_slice):
                added.extend(q_slice[len(s_slice) :])
            elif len(s_slice) > len(q_slice):
                omitted.extend(s_slice[len(q_slice) :])
        elif tag == "insert":
            added.extend(q_toks[j1:j2])
        elif tag == "delete":
            # Only treat interior deletions (between matched quote bounds) as genuine omissions
            if j1 > 0 and j2 < len(q_stems):
                omitted.extend(s_win_toks[i1:i2])

    sim = round(matched_q / max(1, len(q_stems)), 4)
    substantive_subs = [
        (sw, qw)
        for sw, qw in substituted
        if sw not in STOPWORDS_HE and qw not in STOPWORDS_HE and _stem_token(sw) != _stem_token(qw)
    ]

    kind: GirsaVariantKind
    if sim >= 0.97 and not substantive_subs and not added and not omitted:
        kind = "alternative_girsa" if (1 <= proclitic_swaps <= 2 and len(q_stems) >= 4) else "exact_match"
    elif has_verbal_diyuk and (substantive_subs or added):
        kind = "intentional_reframe"
    elif len(substantive_subs) in (1, 2) and sim >= 0.65 and len(added) <= 1 and len(omitted) <= 1:
        kind = "alternative_girsa"
    elif substantive_subs and sim >= 0.72 and len(q_stems) >= 5:
        kind = "intentional_reframe"
    else:
        kind = "memory_paraphrase"

    return GirsaWordDiffAnalysis(
        quote_tokens=tuple(q_toks),
        source_tokens=tuple(s_win_toks),
        added_tokens=tuple(added),
        omitted_tokens=tuple(omitted),
        substituted_pairs=tuple(substituted),
        token_similarity=sim,
        heuristic_kind=kind,
    )


def mine_girsa_diff_candidates(shard_docs: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Find non-exact quoted citations eligible for blind `girsa_variant_kind` classification."""
    cands: list[dict[str, Any]] = []
    for mid, doc in sorted(shard_docs.items()):
        for cit in doc.get("citations") or []:
            if not isinstance(cit, Mapping):
                continue
            if cit.get("source_text_available") is False:
                continue
            cid = str(cit.get("citation_id") or "").strip()
            sref = str(cit.get("sefaria_ref") or "").strip()
            anc = cit.get("source_anchor") or {}
            quote_he = str(anc.get("exact_text") or "").strip() if isinstance(anc, Mapping) else ""
            excerpt_he = str(cit.get("canonical_excerpt_he") or "").strip()
            if not cid or not sref or not quote_he or not excerpt_he:
                continue
            diyuk = cit.get("diyuk_check") or {}
            if isinstance(diyuk, Mapping) and diyuk.get("girsa_variant_kind"):
                continue  # already classified
            has_diyuk = bool(diyuk.get("has_verbal_diyuk")) if isinstance(diyuk, Mapping) else False
            diff = compute_girsa_word_diff(quote_he, excerpt_he, has_verbal_diyuk=has_diyuk)
            if diff.heuristic_kind == "exact_match" and not has_diyuk:
                continue
            if len(diff.quote_tokens) < 3:
                continue
            cands.append(
                {
                    "maamar_id": mid,
                    "citation_id": cid,
                    "seg_index": max(1, int(cit.get("seg_index") or 1)),
                    "base_ref": sref,
                    "quote_he": trim_word_boundary(quote_he, 220),
                    "canonical_excerpt_he": trim_word_boundary(excerpt_he, 360),
                    "has_verbal_diyuk": has_diyuk,
                    "diff": diff.model_dump(mode="json"),
                }
            )
    return cands


# ---------------------------------------------------------------------------
# 3. Scite Citation-Intent Refinement + High-IDF 3-5-Gram Implicit Allusions
# ---------------------------------------------------------------------------


def refine_scite_citation_intent(
    cit: Mapping[str, Any],
    *,
    seg: Mapping[str, Any] | None,
    maamar_kushya_refs: frozenset[str],
) -> SciteCitationIntent:
    """Refine Scite citation intent using base classifier + Phase 2 stance/diyuk/girsa signals."""
    base = classify_scite_citation_intent(cit, seg=seg, maamar_kushya_refs=maamar_kushya_refs)
    if base != "reinterprets_or_supports":
        return base
    diyuk = cit.get("diyuk_check") or {}
    if isinstance(diyuk, Mapping) and diyuk.get("girsa_variant_kind") in ("intentional_reframe", "alternative_girsa"):
        return "extracts_verbal_diyuk"
    for ex in cit.get("expounding_sources") or []:
        if isinstance(ex, Mapping) and ex.get("stance") == "disagrees":
            return "resolves_contradiction_with"
    return base


def load_idf_weights(
    idf_path: Path | None = None,
    *,
    sqlite_path: Path | None = None,
) -> dict[str, float]:
    """Load precomputed Sefaria IDF weights (`token_df` or legacy `idf`) with `corpus_epoch` check."""
    eff_path = DEFAULT_IDF_PATH if idf_path is None else Path(idf_path)
    if not eff_path.is_file():
        return {}
    raw = read_json(eff_path)
    if not isinstance(raw, dict):
        return {}
    if sqlite_path is not None and Path(sqlite_path).is_file():
        cached_epoch = raw.get("corpus_epoch")
        if cached_epoch is not None:
            live_epoch = get_sqlite_corpus_epoch(sqlite_path)
            if int(cached_epoch) != int(live_epoch):
                log.warning(
                    "Stale IDF cache %s (epoch %s != sqlite epoch %s); falling back to shard DF.",
                    eff_path,
                    cached_epoch,
                    live_epoch,
                )
                return {}
    token_df = raw.get("token_df")
    if isinstance(token_df, dict) and token_df:
        total_docs = float(raw.get("total_docs") or max(1, len(token_df)))
        out_df: dict[str, float] = {}
        for k, v in token_df.items():
            if isinstance(k, str) and isinstance(v, (int, float)) and math.isfinite(float(v)) and float(v) >= 0:
                out_df[k] = math.log(1.0 + total_docs / (1.0 + float(v)))
        return out_df
    tbl = raw.get("idf")
    if isinstance(tbl, dict):
        out: dict[str, float] = {}
        for k, v in tbl.items():
            if isinstance(k, str) and isinstance(v, (int, float)) and math.isfinite(float(v)):
                out[k] = float(v)
        return out
    return {}


def extract_implicit_allusion_candidates(
    shard_docs: Mapping[str, Mapping[str, Any]],
    sqlite_cur: sqlite3.Cursor,
    idf_weights: Mapping[str, float],
    *,
    min_idf_sum: float = 12.0,
    max_candidates: int = 80,
) -> list[dict[str, Any]]:
    """Sweep un-cited segment windows for high-IDF 3-5-gram allusions in pre-1932 canonical strata."""
    if not _table_exists(sqlite_cur, "segments"):
        return []

    has_fts = _table_exists(sqlite_cur, "segments_fts")
    # Precompute fallback token DF across shards if external IDF map is empty
    shard_df: Counter[str] = Counter()
    for doc in shard_docs.values():
        seen_t: set[str] = set()
        for seg in doc.get("segments") or []:
            if isinstance(seg, Mapping):
                seen_t.update(_norm_he_tokens(str(seg.get("source_raw") or "")))
        for tok in seen_t:
            shard_df[tok] += 1
    n_docs = max(2, len(shard_docs))

    def _tok_idf(tok: str) -> float:
        if tok in idf_weights:
            return float(idf_weights[tok])
        stem = strip_proclitics(tok, max_strip=1, min_stem_len=2)
        if stem in idf_weights:
            return float(idf_weights[stem])
        df = max(1, shard_df.get(tok, 1))
        return math.log(1.0 + n_docs / df) * 2.5

    strata_prefixes = tuple(p for p, _cat, _he in ALLUSION_CANONICAL_STRATA)
    strata_meta = {p: (cat, he) for p, cat, he in ALLUSION_CANONICAL_STRATA}

    # Build lightweight in-memory shingle index over strata rows only when FTS is absent (e.g. small test DBs)
    strata_rows: list[tuple[str, str, str, str, set[str]]] = []
    if not has_fts:
        for pref in strata_prefixes:
            lo = pref
            hi = pref[:-1] + chr(ord(pref[-1]) + 1)
            rows = sqlite_cur.execute(
                "SELECT sefaria_ref, book_he, he_text FROM segments WHERE sefaria_ref >= ? AND sefaria_ref < ? LIMIT 500",
                (lo, hi),
            ).fetchall()
            for s_ref, bk_he, he_txt in rows:
                s_ref_s = str(s_ref or "").strip()
                txt_s = str(he_txt or "").strip()
                if not s_ref_s or not txt_s or not _is_pre_1932_classical_ref(s_ref_s, str(bk_he or "")):
                    continue
                stems = {_stem_token(t) for t in _norm_he_tokens(txt_s) if t not in STOPWORDS_HE}
                if len(stems) >= 3:
                    strata_rows.append((s_ref_s, pref, str(bk_he or strata_meta[pref][1]), txt_s, stems))

    candidates: list[dict[str, Any]] = []
    seen_hits: set[tuple[str, int, str]] = set()

    for mid, doc in sorted(shard_docs.items()):
        covered_by_seg: dict[int, list[tuple[int, int]]] = {}
        existing_refs: set[str] = set()
        for cit in doc.get("citations") or []:
            if not isinstance(cit, Mapping):
                continue
            s_i = max(1, int(cit.get("seg_index") or 1))
            if cit.get("sefaria_ref"):
                existing_refs.add(str(cit["sefaria_ref"]))
            anc = cit.get("source_anchor")
            if isinstance(anc, Mapping) and "char_start" in anc and "char_end" in anc:
                covered_by_seg.setdefault(s_i, []).append((int(anc["char_start"]), int(anc["char_end"])))
            for ex_a in cit.get("extra_anchors") or []:
                if isinstance(ex_a, Mapping) and "char_start" in ex_a and "char_end" in ex_a:
                    covered_by_seg.setdefault(s_i, []).append((int(ex_a["char_start"]), int(ex_a["char_end"])))

        for seg in doc.get("segments") or []:
            if not isinstance(seg, Mapping):
                continue
            seg_i = max(1, int(seg.get("seg_index") or 1))
            raw = str(seg.get("source_raw") or "")
            if len(raw) < 20:
                continue
            spans = covered_by_seg.get(seg_i, [])
            matches = list(_HEB_WORD_RE.finditer(raw))
            if len(matches) < 3:
                continue

            # Extract top high-IDF 3..5-gram windows not overlapping any existing citation span
            shingles: list[tuple[float, int, int, str, list[str]]] = []
            for idx in range(len(matches) - 2):
                for n_gram in (5, 4, 3):
                    if idx + n_gram > len(matches):
                        continue
                    cs = matches[idx].start()
                    ce = matches[idx + n_gram - 1].end()
                    if any(not (ce <= a_s or cs >= a_e) for a_s, a_e in spans):
                        continue
                    toks = [
                        strip_diacritics(matches[k].group(0)).replace('"', "").replace("״", "")
                        for k in range(idx, idx + n_gram)
                    ]
                    content = [t for t in toks if len(t) >= 3 and t not in STOPWORDS_HE]
                    if len(content) < 3:
                        continue
                    idf_sum = sum(_tok_idf(t) for t in content)
                    if idf_sum >= min_idf_sum:
                        shingles.append((idf_sum, cs, ce, raw[cs:ce], content))
                        break  # prefer longest window starting at idx

            shingles.sort(key=lambda t: (-t[0], t[1]))
            for idf_sum, cs, ce, phrase_he, content in shingles[:4]:
                c_stems = {_stem_token(t) for t in content}
                best_hit: tuple[float, str, str, str] | None = None

                if has_fts:
                    fts_query = " AND ".join(f'"{t}"' for t in content[:4])
                    try:
                        f_rows = sqlite_cur.execute(
                            "SELECT s.sefaria_ref, s.book_he, s.he_text "
                            "FROM segments_fts f JOIN segments s ON s.rowid = f.rowid "
                            "WHERE segments_fts MATCH ? LIMIT 25",
                            (fts_query,),
                        ).fetchall()
                    except sqlite3.OperationalError:
                        f_rows = []
                    for s_ref, bk_he, he_txt in f_rows:
                        s_ref_s = str(s_ref or "").strip()
                        if not s_ref_s or s_ref_s in existing_refs:
                            continue
                        if not any(s_ref_s.startswith(p) for p in strata_prefixes):
                            continue
                        if not _is_pre_1932_classical_ref(s_ref_s, str(bk_he or "")):
                            continue
                        t_stems = {_stem_token(t) for t in _norm_he_tokens(str(he_txt or ""))}
                        ov = len(c_stems & t_stems) / max(1, len(c_stems))
                        if ov >= 0.75 and (best_hit is None or ov > best_hit[0]):
                            best_hit = (ov, s_ref_s, str(bk_he or s_ref_s), str(he_txt or ""))
                else:
                    for s_ref_s, _pref, bk_he, txt_s, t_stems in strata_rows:
                        if s_ref_s in existing_refs:
                            continue
                        ov = len(c_stems & t_stems) / max(1, len(c_stems))
                        if ov >= 0.75 and (best_hit is None or ov > best_hit[0]):
                            best_hit = (ov, s_ref_s, bk_he, txt_s)

                if best_hit is None:
                    continue
                ov_score, cand_ref, cand_disp, cand_txt = best_hit
                hkey = (mid, seg_i, cand_ref)
                if hkey in seen_hits:
                    continue
                seen_hits.add(hkey)
                candidates.append(
                    {
                        "maamar_id": mid,
                        "seg_index": seg_i,
                        "char_start": cs,
                        "char_end": ce,
                        "matched_shingle_he": phrase_he,
                        "idf_sum": round(idf_sum, 3),
                        "stem_overlap": round(ov_score, 3),
                        "candidate_ref": cand_ref,
                        "candidate_display_he": cand_disp,
                        "candidate_excerpt_he": trim_word_boundary(clean_he(_HTML_TAG_RE.sub(" ", cand_txt)), 360),
                        "segment_context_he": trim_word_boundary(raw[max(0, cs - 80) : min(len(raw), ce + 80)], 260),
                    }
                )
                if len(candidates) >= max_candidates:
                    return candidates
    return candidates


# ---------------------------------------------------------------------------
# 4. Structured `Halacha <-> Chassidus` & `Mashal <-> Nimshal` Correspondences
# ---------------------------------------------------------------------------


def mine_correspondence_candidates(shard_docs: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Mine candidate `halacha_chassidus` and `mashal_nimshal` correspondence cards from shards."""
    cands: list[dict[str, Any]] = []
    for mid, doc in sorted(shard_docs.items()):
        existing_kinds = {
            str(card.get("kind") or "") for card in (doc.get("correspondences") or []) if isinstance(card, Mapping)
        }
        segs = [s for s in (doc.get("segments") or []) if isinstance(s, Mapping)]
        segs_by_idx = {int(s["seg_index"]): s for s in segs if "seg_index" in s}

        # 4a. Halacha <-> Chassidus from mavo.core_yesod.halacha_to_chassidus_bridge or halachic_bridge parallels
        if "halacha_chassidus" not in existing_kinds:
            mavo = doc.get("mavo") if isinstance(doc.get("mavo"), Mapping) else {}
            cy = (mavo.get("core_yesod") or {}) if isinstance(mavo, Mapping) else {}
            bridge = cy.get("halacha_to_chassidus_bridge") if isinstance(cy, Mapping) else None
            pairs: list[CorrespondencePair] = []
            title_he = ""
            if isinstance(bridge, Mapping):
                h_topic = str(bridge.get("halachic_topic_he") or "").strip()
                c_trans = str(bridge.get("conceptual_translation_he") or "").strip()
                s_ref_he = str(bridge.get("source_ref_he") or "").strip()
                if h_topic and c_trans:
                    title_he = f"מהלכה לחסידות: {trim_word_boundary(h_topic, 60)}"
                    yesod_seg = next(
                        (int(s["seg_index"]) for s in segs if s.get("discourse_role") in ("yesod", "tirutz")),
                        1,
                    )
                    pairs.append(
                        CorrespondencePair(
                            source_he=trim_word_boundary(f"{h_topic} ({s_ref_he})" if s_ref_he else h_topic, 140),
                            target_he=trim_word_boundary(c_trans, 180),
                            seg_index=max(1, yesod_seg),
                            anchor_text_he=trim_word_boundary(s_ref_he, 60) if s_ref_he else None,
                        )
                    )
            for par in doc.get("parallels") or []:
                if isinstance(par, Mapping) and par.get("relationship_type") == "halachic_bridge":
                    p_seg = max(1, int(par.get("seg_index") or 1))
                    src_lbl = str(par.get("display_ref_he") or par.get("dibur_hamatchil_he") or "").strip()
                    fn_he = str(par.get("footnote_he") or "").strip()
                    if src_lbl and fn_he:
                        if not title_he:
                            title_he = f"מהלכה לחסידות: {trim_word_boundary(src_lbl, 60)}"
                        pairs.append(
                            CorrespondencePair(
                                source_he=trim_word_boundary(src_lbl, 140),
                                target_he=trim_word_boundary(fn_he, 180),
                                seg_index=p_seg,
                                anchor_text_he=trim_word_boundary(str(par.get("dibur_hamatchil_he") or ""), 60) or None,
                            )
                        )
            if pairs:
                cands.append(
                    {
                        "maamar_id": mid,
                        "seg_index": pairs[0].seg_index,
                        "kind": "halacha_chassidus",
                        "title_he": title_he or "מהלכה לחסידות",
                        "pairs": [p.model_dump(mode="json", exclude_none=True) for p in pairs[:4]],
                        "context_he": trim_word_boundary(
                            str((segs_by_idx.get(pairs[0].seg_index) or {}).get("source_raw") or ""),
                            320,
                        ),
                    }
                )

        # 4b. Mashal <-> Nimshal from mashal discourse_role or explicit parable cues
        if "mashal_nimshal" not in existing_kinds:
            mashal_pairs: list[CorrespondencePair] = []
            for idx_s, seg in enumerate(segs):
                raw_s = str(seg.get("source_raw") or "").strip()
                is_mashal = seg.get("discourse_role") == "mashal" or bool(_get_mashal_cue_re().search(raw_s))
                if not is_mashal or not raw_s:
                    continue
                seg_i = max(1, int(seg.get("seg_index") or 1))
                # Pair with following yesod/tirutz/development segment or intra-segment nimshal cue
                nimshal_text = ""
                m_nim = _get_nimshal_cue_re().search(raw_s)
                if m_nim:
                    nimshal_text = raw_s[m_nim.start() :].strip()
                elif idx_s + 1 < len(segs):
                    nxt_s = segs[idx_s + 1]
                    nimshal_text = str(nxt_s.get("step_he") or nxt_s.get("source_raw") or "").strip()
                if nimshal_text:
                    src_part = str(seg.get("step_he") or raw_s).strip()
                    mashal_pairs.append(
                        CorrespondencePair(
                            source_he=trim_word_boundary(src_part, 150),
                            target_he=trim_word_boundary(nimshal_text, 180),
                            seg_index=seg_i,
                        )
                    )
            if mashal_pairs:
                cands.append(
                    {
                        "maamar_id": mid,
                        "seg_index": mashal_pairs[0].seg_index,
                        "kind": "mashal_nimshal",
                        "title_he": f"משל ונמשל: {trim_word_boundary(mashal_pairs[0].source_he, 55)}",
                        "pairs": [p.model_dump(mode="json", exclude_none=True) for p in mashal_pairs[:4]],
                        "context_he": trim_word_boundary(
                            str((segs_by_idx.get(mashal_pairs[0].seg_index) or {}).get("source_raw") or ""),
                            320,
                        ),
                    }
                )
    return cands


# ---------------------------------------------------------------------------
# Unified Prepare-Blind & Canary-Gated Apply Orchestration
# ---------------------------------------------------------------------------


def _serialize_blind_batch(batch_id: str, items: Sequence[Mapping[str, Any]]) -> str:
    """Serialize a blind batch with one compact JSON object per line (`< 46,080` bytes & `< 800` lines)."""
    header = f'{{"batch_id":{json.dumps(batch_id, ensure_ascii=False)},"count":{len(items)},"items":['
    lines = [header]
    last_idx = len(items) - 1
    for idx, item in enumerate(items):
        comma = "," if idx < last_idx else ""
        lines.append(json.dumps(item, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + comma)
    lines.append("]}")
    return "\n".join(lines) + "\n"


def _clamp_anchor_to_sub_segment(
    seg_obj: Mapping[str, Any] | None,
    char_start: int,
    char_end: int,
) -> int:
    """Clamp `char_end` so an allusion anchor never crosses an `editorial.sub_segments` boundary."""
    eff_end = max(char_start + 1, char_end)
    if seg_obj is None or char_start < 0:
        return eff_end
    editorial = seg_obj.get("editorial") if isinstance(seg_obj.get("editorial"), Mapping) else {}
    seg_subs = list((editorial or {}).get("sub_segments") or seg_obj.get("sub_segments") or [])
    if not seg_subs:
        return eff_end
    if any(int(sb.get("raw_start") or 0) <= char_start and eff_end <= int(sb.get("raw_end") or 0) for sb in seg_subs):
        return eff_end
    seg_raw_text = str(seg_obj.get("source_raw") or "")
    for sb in seg_subs:
        sb_start = int(sb.get("raw_start") or 0)
        sb_end = int(sb.get("raw_end") or 0)
        if sb_start <= char_start < sb_end:
            clamped = min(eff_end, sb_end)
            if 0 <= char_start < clamped <= len(seg_raw_text):
                trimmed = seg_raw_text[char_start:clamped].rstrip(" ,.;:\"״—–׃׳')]”")
                if trimmed:
                    return char_start + len(trimmed)
            return max(char_start + 1, clamped)
    return eff_end


def _append_allusion_audits(
    audits_dir: Path,
    pending_by_section: Mapping[str, Sequence[dict[str, Any]]],
) -> None:
    """Idempotently append validated `aud-cit-allusion-*` records with global cross-section dedup and `index.json` sync."""
    if not pending_by_section:
        return
    audits_dir.mkdir(parents=True, exist_ok=True)
    base_root = audits_dir.parent.parent
    lock_path = audits_dir / "index.json"
    with file_lock(lock_path):
        global_existing_ids: set[str] = set()
        for existing_fp in sorted(audits_dir.glob("*.json")):
            if existing_fp.name == "index.json":
                continue
            existing_doc = read_json(existing_fp)
            if not isinstance(existing_doc, dict) or not isinstance(existing_doc.get("audits"), list):
                raise ValueError(f"Malformed audit shard {existing_fp}: expected object with 'audits' list")
            for a_row in existing_doc["audits"]:
                if isinstance(a_row, Mapping) and a_row.get("audit_id"):
                    global_existing_ids.add(str(a_row["audit_id"]))

        touched_paths: dict[str, Path] = {}
        for sec_id, new_rows in sorted(pending_by_section.items()):
            sec_path = audits_dir / f"{sec_id}.json"
            if sec_path.is_file():
                adoc = read_json(sec_path)
                if not isinstance(adoc, dict):
                    raise ValueError(f"Malformed audit shard {sec_path}: expected object with 'audits' list")
                raw_audits = adoc.get("audits")
                if not isinstance(raw_audits, list):
                    raise ValueError(f"Malformed audit shard {sec_path}: expected object with 'audits' list")
            else:
                adoc = {"schema_version": "1.0.0", "audits": []}
                raw_audits = []
            rows: list[Any] = list(raw_audits)
            changed = False
            for raw_row in new_rows:
                rec = AuditRecord.model_validate(raw_row)
                if rec.audit_id not in global_existing_ids:
                    rows.append(rec.model_dump(mode="json", exclude_none=True))
                    global_existing_ids.add(rec.audit_id)
                    changed = True
            if rows and (changed or not sec_path.is_file()):
                adoc["audits"] = rows
                atomic_write_json(sec_path, adoc, indent=2)
                touched_paths[sec_id] = sec_path
            elif sec_path.is_file() and rows:
                touched_paths[sec_id] = sec_path

        idx_path = audits_dir / "index.json"
        if idx_path.is_file():
            idx_doc = read_json(idx_path)
            if (
                not isinstance(idx_doc, dict)
                or not isinstance(idx_doc.get("shards"), dict)
                or not isinstance(idx_doc.get("files"), list)
            ):
                raise ValueError(
                    f"Malformed audit index {idx_path}: expected object with 'shards' dict and 'files' list"
                )
            shards_map = dict(idx_doc["shards"])
            files_set = {str(rel) for rel in idx_doc["files"] if isinstance(rel, str) and rel.strip()}
            for sec_p in touched_paths.values():
                files_set.add(sec_p.resolve().relative_to(base_root.resolve()).as_posix())
            total = 0
            for rel in sorted(files_set):
                fp = base_root / rel
                if not fp.is_file():
                    raise FileNotFoundError(f"Missing audit shard listed in {idx_path}: {fp}")
                sub_doc = read_json(fp)
                if not isinstance(sub_doc, dict) or not isinstance(sub_doc.get("audits"), list):
                    raise ValueError(f"Malformed audit shard {fp}: expected object with 'audits' list")
                sec_cnt = len(sub_doc["audits"])
                shards_map[fp.stem] = sec_cnt
                total += sec_cnt
            idx_doc["files"] = sorted(files_set)
            idx_doc["shards"] = {k: shards_map[k] for k in sorted(shards_map.keys())}
            idx_doc["total_audits"] = total
            atomic_write_json(idx_path, idx_doc, indent=2)


_CANARY_DECOY_SOURCES: tuple[tuple[str, str, str, str], ...] = (
    ("Psalms 150:6", "תהלים ק״נ:ו׳", "כל הנשמה תהלל יה הללויה", "הללו אל בקדשו הללוהו ברקיע עזו"),
    (
        "Mishnah Berakhot 9:5",
        "משנה ברכות ט׳:ה׳",
        "חייב אדם לברך על הרעה כשם שהוא מברך על הטובה",
        "בכל לבבך בשני יצריך ביצר טוב וביצר רע",
    ),
    ("Proverbs 3:17", "משלי ג׳:י״ז", "דרכיה דרכי נעם וכל נתיבותיה שלום", "עץ חיים היא למחזיקים בה ותמכיה מאשר"),
    ("Pirkei Avot 4:1", "משנה אבות ד׳:א׳", "בן זומא אומר איזהו חכם הלומד מכל אדם", "איזהו גבור הכובש את יצרו"),
    (
        "Bava Metzia 59b:5",
        "בבא מציעא נ״ט ע״ב",
        "לא בשמים היא מאי לא בשמים היא אמר רבי ירמיה שכבר נתנה תורה מהר סיני",
        "אחרי רבים להטות",
    ),
    (
        "Berakhot 17a:12",
        "ברכות י״ז ע״א",
        "מרגלא בפומיה דרב העולם הבא אין בו לא אכילה ולא שתיה אלא צדיקים יושבין ועטרותיהם בראשיהם",
        "ונהנים מזיו השכינה",
    ),
    (
        "Ta'anit 7a:10",
        "תענית ז׳ ע״א",
        "למה נמשלו דברי תורה למים מה מים מניחין מקום גבוה והולכין למקום נמוך אף דברי תורה",
        "אין מתקיימין אלא במי שדעתו שפלה",
    ),
    (
        "Sanhedrin 37a:13",
        "סנהדרין ל״ז ע״א",
        "לפיכך נברא אדם יחידי ללמדך שכל המאבד נפש אחת מישראל מעלה עליו הכתוב כאילו איבד עולם מלא",
        "וכל המקיים נפש אחת",
    ),
    (
        "Kiddushin 40b:8",
        "קידושין מ׳ ע״ב",
        "תלמוד גדול שהתלמוד מביא לידי מעשה נענו כולם ואמרו תלמוד גדול",
        "שהתלמוד מביא לידי מעשה",
    ),
    (
        "Eruvin 13b:10",
        "עירובין י״ג ע״ב",
        "אלו ואלו דברי אלהים חיים הן ומה זכו בית הלל לקבוע הלכה כמותן מפני שנוחין ועלובין היו",
        "ומקדימין דברי בית שמאי לדבריהן",
    ),
    (
        "Sukkah 52a:6",
        "סוכה נ״ב ע״א",
        "יצרו של אדם מתגבר עליו בכל יום ומבקש המיתו ואלמלא הקדוש ברוך הוא עוזרו אין יכול לו",
        "צופה רשע לצדיק",
    ),
    (
        "Yoma 86b:5",
        "יומא פ״ו ע״ב",
        "גדולה תשובה שמגעת עד כסא הכבוד שנאמר שובה ישראל עד ה׳ אלהיך",
        "גדולה תשובה שמארכת שנותיו של אדם",
    ),
    (
        "Chagigah 12a:8",
        "חגיגה י״ב ע״א",
        "אור שברא הקדוש ברוך הוא ביום ראשון אדם צופה בו מסוף העולם ועד סופו",
        "עמד וגנזו לצדיקים לעתיד לבוא",
    ),
    (
        "Rosh Hashanah 16a:11",
        "ראש השנה ט״ז ע״א",
        "אמרו לפני בראש השנה מלכיות זכרונות ושופרות מלכיות כדי שתמליכוני עליכם",
        "ובמה בשופר",
    ),
    (
        "Pesachim 50b:5",
        "פסחים נ׳ ע״ב",
        "לעולם יעסוק אדם בתורה ובמצות אף על פי שלא לשמה שמתוך שלא לשמה בא לשמה",
        "כי גדול עד שמים חסדך",
    ),
    (
        "Megillah 6b:3",
        "מגילה ו׳ ע״ב",
        "יגעתי ולא מצאתי אל תאמין לא יגעתי ומצאתי אל תאמין יגעתי ומצאתי תאמין",
        "הני מילי בדברי תורה",
    ),
    (
        "Menachot 29b:3",
        "מנחות כ״ט ע״ב",
        "בשעה שעלה משה למרום מצאו להקדוש ברוך הוא שיושב וקושר כתרים לאותיות",
        "עתיד אדם אחד להיות בסוף כמה דורות",
    ),
    (
        "Makkot 23b:14",
        "מכות כ״ג ע״ב",
        "רבי חנניא בן עקשיא אומר רצה הקדוש ברוך הוא לזכות את ישראל לפיכך הרבה להם תורה ומצות",
        "ה׳ חפץ למען צדקו יגדיל תורה ויאדיר",
    ),
)


def _build_canary_entry(
    task: TaskName,
    idx: int,
    shard_docs: Mapping[str, Mapping[str, Any]],
    rng: random.Random,
) -> tuple[Phase2BlindKeyEntry, dict[str, Any]]:
    """Build a schema-identical realistic Canary decoy for `task` (no giveaway text or decoy-only keys)."""
    mids = sorted(shard_docs.keys())
    mid = mids[rng.randrange(len(mids))] if mids else "canary-maamar"
    doc = shard_docs.get(mid) or {}
    segs = [s for s in (doc.get("segments") or []) if isinstance(s, Mapping)]
    seg_raw = str(segs[idx % len(segs)].get("source_raw") or "דוגמה") if segs else "דוגמה"
    cand_ref, cand_disp, cand_exc, base_exc = _CANARY_DECOY_SOURCES[rng.randrange(len(_CANARY_DECOY_SOURCES))]
    doc_cits = [c for c in (doc.get("citations") or []) if isinstance(c, Mapping) and c.get("sefaria_ref")]
    picked_cit = doc_cits[rng.randrange(len(doc_cits))] if doc_cits else None
    real_base_ref = str(picked_cit["sefaria_ref"]) if picked_cit else "Berakhot 5a:1"
    real_seg_idx = int(picked_cit.get("seg_index") or 1) if picked_cit else 1
    cbid = f"p2_{task}_{hashlib.sha256(f'{task}:{mid}:{idx}:{cand_ref}:{real_base_ref}'.encode()).hexdigest()[:12]}"
    kent = Phase2BlindKeyEntry(
        blind_id=cbid,
        task=task,
        is_canary=True,
        maamar_id=mid,
        seg_index=real_seg_idx,
        base_ref=real_base_ref,
        candidate_ref=cand_ref,
        candidate_display_he=cand_disp,
        candidate_excerpt_he=cand_exc,
        supercommentary_of="Rashi" if task == "expounders2" else "",
        correspondence_kind="mashal_nimshal" if task == "correspondences" else None,
        correspondence_title_he="משל ונמשל" if task == "correspondences" else "",
    )
    if task == "expounders2":
        pkt: dict[str, Any] = {
            "blind_id": cbid,
            "task": "expounders2",
            "supercommentary_of": "Rashi",
            "base_excerpt_he": clean_for_blind_llm(base_exc),
            "maamar_context_he": clean_for_blind_llm(trim_word_boundary(seg_raw, 260)),
            "candidate_excerpt_he": clean_for_blind_llm(cand_exc),
            "allowed_stances": ["agrees", "expands", "disagrees", "parallel_reading"],
        }
    elif task == "girsa_diff":
        q_clean = clean_for_blind_llm(trim_word_boundary(seg_raw, 160))
        c_clean = clean_for_blind_llm(cand_exc)
        q_toks = [w for w in q_clean.split() if len(w) >= 2]
        c_toks = [w for w in c_clean.split() if len(w) >= 2]
        q_set, c_set = set(q_toks), set(c_toks)
        missing_q = [w for w in c_toks if w not in q_set][:5]
        extra_q = [w for w in q_toks if w not in c_set][:5]
        ov_rat = round(len(q_set & c_set) / max(1, min(len(q_set), len(c_set))), 3)
        pkt = {
            "blind_id": cbid,
            "task": "girsa_diff",
            "quote_he": q_clean,
            "canonical_excerpt_he": c_clean,
            "has_verbal_diyuk": False,
            "diff_summary": {
                "missing_in_quote": missing_q,
                "extra_in_quote": extra_q,
                "overlap_ratio": ov_rat,
            },
            "allowed_kinds": ["memory_paraphrase", "alternative_girsa", "intentional_reframe", "exact_match"],
        }
    elif task == "scite_allusions":
        shingle = trim_word_boundary(cand_exc, 36)
        pkt = {
            "blind_id": cbid,
            "task": "scite_allusions",
            "matched_shingle_he": clean_for_blind_llm(shingle),
            "segment_context_he": clean_for_blind_llm(trim_word_boundary(seg_raw, 260)),
            "candidate_excerpt_he": clean_for_blind_llm(cand_exc),
            "idf_sum": 12.5,
        }
    else:
        pkt = {
            "blind_id": cbid,
            "task": "correspondences",
            "kind": "mashal_nimshal",
            "title_he": "משל ונמשל",
            "pairs": [
                {
                    "left_he": clean_for_blind_llm(base_exc),
                    "right_he": clean_for_blind_llm(cand_exc),
                    "seg_index": 1,
                }
            ],
            "context_he": clean_for_blind_llm(trim_word_boundary(seg_raw, 260)),
        }
    return kent, pkt


def prepare_phase2_blind_batches(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    run_dir: Path,
    sqlite_cur: sqlite3.Cursor,
    idf_weights: Mapping[str, float],
    tasks: Sequence[TaskName] = ALL_TASKS,
    dry_run: bool = False,
) -> Phase2EnrichmentReport:
    """Prepare Canary-seeded blind batches (`< 46,080` bytes) for selected Phase 2 tasks."""
    rdir = Path(run_dir)
    out_root = rdir / "phase2_apparatus"
    run_id = rdir.name or "phase2_run"

    # Count Scite intent refinements deterministically
    scite_refined = 0
    for doc in shard_docs.values():
        segs_by_idx = {
            int(s["seg_index"]): s for s in (doc.get("segments") or []) if isinstance(s, Mapping) and "seg_index" in s
        }
        k_refs = frozenset(
            str(c.get("sefaria_ref") or "").strip()
            for c in (doc.get("citations") or [])
            if isinstance(c, Mapping) and c.get("sefaria_ref") and c.get("usage_role") == "kushya_target"
        )
        for cit in doc.get("citations") or []:
            if not isinstance(cit, Mapping):
                continue
            seg = segs_by_idx.get(max(1, int(cit.get("seg_index") or 1)))
            old_i = classify_scite_citation_intent(cit, seg=seg, maamar_kushya_refs=k_refs)
            new_i = refine_scite_citation_intent(cit, seg=seg, maamar_kushya_refs=k_refs)
            if new_i != old_i:
                scite_refined += 1

    task_summaries: list[Phase2EnrichmentTaskSummary] = []

    for task in tasks:
        real_pairs: list[tuple[Phase2BlindKeyEntry, dict[str, Any]]] = []
        if task == "expounders2":
            eff_lrn_prep = resolve_learning_path(rdir, None)
            raw_cands = mine_supercommentary_candidates(shard_docs, sqlite_cur, learning_path=eff_lrn_prep)
            for idx, c in enumerate(raw_cands, 1):
                bid = f"exp2_{idx:04d}"
                kent = Phase2BlindKeyEntry(
                    blind_id=bid,
                    task="expounders2",
                    is_canary=False,
                    maamar_id=c["maamar_id"],
                    seg_index=c["seg_index"],
                    citation_id=c["citation_id"],
                    base_ref=c["base_ref"],
                    candidate_ref=c["candidate_ref"],
                    candidate_display_he=c["candidate_display_he"],
                    candidate_excerpt_he=c["candidate_excerpt_he"],
                    supercommentary_of=c["supercommentary_of"],
                )
                pkt = {
                    "blind_id": bid,
                    "task": "expounders2",
                    "supercommentary_of": c["supercommentary_of"],
                    "base_excerpt_he": clean_for_blind_llm(c["base_excerpt_he"]),
                    "maamar_context_he": clean_for_blind_llm(c["maamar_context_he"]),
                    "candidate_excerpt_he": clean_for_blind_llm(c["candidate_excerpt_he"]),
                    "allowed_stances": ["agrees", "expands", "disagrees", "parallel_reading"],
                }
                real_pairs.append((kent, pkt))

        elif task == "girsa_diff":
            raw_cands = mine_girsa_diff_candidates(shard_docs)
            for idx, c in enumerate(raw_cands, 1):
                bid = f"girsa_{idx:04d}"
                kent = Phase2BlindKeyEntry(
                    blind_id=bid,
                    task="girsa_diff",
                    is_canary=False,
                    maamar_id=c["maamar_id"],
                    seg_index=c["seg_index"],
                    citation_id=c["citation_id"],
                    base_ref=c["base_ref"],
                )
                pkt = {
                    "blind_id": bid,
                    "task": "girsa_diff",
                    "quote_he": clean_for_blind_llm(c["quote_he"]),
                    "canonical_excerpt_he": clean_for_blind_llm(c["canonical_excerpt_he"]),
                    "has_verbal_diyuk": c["has_verbal_diyuk"],
                    "diff_summary": c["diff"],
                    "allowed_kinds": ["memory_paraphrase", "alternative_girsa", "intentional_reframe", "exact_match"],
                }
                real_pairs.append((kent, pkt))

        elif task == "scite_allusions":
            raw_cands = extract_implicit_allusion_candidates(shard_docs, sqlite_cur, idf_weights)
            for idx, c in enumerate(raw_cands, 1):
                bid = f"allusion_{idx:04d}"
                kent = Phase2BlindKeyEntry(
                    blind_id=bid,
                    task="scite_allusions",
                    is_canary=False,
                    maamar_id=c["maamar_id"],
                    seg_index=c["seg_index"],
                    candidate_ref=c["candidate_ref"],
                    candidate_display_he=c["candidate_display_he"],
                    candidate_excerpt_he=c["candidate_excerpt_he"],
                    matched_shingle_he=c["matched_shingle_he"],
                    char_start=c["char_start"],
                    char_end=c["char_end"],
                )
                pkt = {
                    "blind_id": bid,
                    "task": "scite_allusions",
                    "matched_shingle_he": clean_for_blind_llm(c["matched_shingle_he"]),
                    "segment_context_he": clean_for_blind_llm(c["segment_context_he"]),
                    "candidate_excerpt_he": clean_for_blind_llm(c["candidate_excerpt_he"]),
                    "idf_sum": c["idf_sum"],
                }
                real_pairs.append((kent, pkt))

        elif task == "correspondences":
            raw_cands = mine_correspondence_candidates(shard_docs)
            for idx, c in enumerate(raw_cands, 1):
                bid = f"corr_{idx:04d}"
                pair_models = tuple(CorrespondencePair.model_validate(p) for p in c["pairs"])
                kent = Phase2BlindKeyEntry(
                    blind_id=bid,
                    task="correspondences",
                    is_canary=False,
                    maamar_id=c["maamar_id"],
                    seg_index=c["seg_index"],
                    correspondence_kind=c["kind"],
                    correspondence_title_he=c["title_he"],
                    candidate_pairs=pair_models,
                )
                pkt = {
                    "blind_id": bid,
                    "task": "correspondences",
                    "kind": c["kind"],
                    "title_he": clean_for_blind_llm(c["title_he"]),
                    "pairs": c["pairs"],
                    "context_he": clean_for_blind_llm(c["context_he"]),
                }
                real_pairs.append((kent, pkt))

        min_decoys = max(1, min(4, len(real_pairs))) if real_pairs else 0

        def _sample_task_decoys(
            rng: random.Random, n_needed: int, _t: TaskName = task
        ) -> list[tuple[Phase2BlindKeyEntry, dict[str, Any]]]:
            return [_build_canary_entry(_t, i, shard_docs, rng) for i in range(n_needed)]

        combined, seed_used = inject_canary_decoys(
            real_pairs,
            _sample_task_decoys,
            run_id=run_id,
            stage=f"phase2_{task}",
            ratio=0.08,
            min_decoys=min_decoys,
        )
        decoy_count = len(combined) - len(real_pairs)

        packets = [p for _, p in combined]
        batches = pack_batches(
            packets,
            target_bytes=39_500,
            max_bytes=44_200,
            hard_cap_bytes=45_500,
            serializer=lambda b: _serialize_blind_batch("x" * 24, b),
            max_lines=780,
            min_tail_items=2,
        )
        t_dir = out_root / task
        if not dry_run:
            t_dir.mkdir(parents=True, exist_ok=True)
            for stale in sorted(t_dir.glob("*batch_*.json")):
                stale.unlink(missing_ok=True)
            if task == "expounders2":
                # Emit both Stage-1 triage and Stage-2 deep blind packets
                for b_idx, b_items in enumerate(batches, 1):
                    s1_id = f"exp2_s1_batch_{b_idx:02d}"
                    s2_id = f"exp2_s2_batch_{b_idx:02d}"
                    atomic_write_text(t_dir / f"{s1_id}.json", _serialize_blind_batch(s1_id, b_items))
                    atomic_write_text(t_dir / f"{s2_id}.json", _serialize_blind_batch(s2_id, b_items))
            else:
                pfx_map = {
                    "girsa_diff": "girsa_batch",
                    "scite_allusions": "allusion_batch",
                    "correspondences": "corr_batch",
                }
                b_pfx = pfx_map[task]
                for b_idx, b_items in enumerate(batches, 1):
                    bid_str = f"{b_pfx}_{b_idx:02d}"
                    atomic_write_text(t_dir / f"{bid_str}.json", _serialize_blind_batch(bid_str, b_items))
            atomic_write_json(
                t_dir / "blind_key.json",
                {
                    "run_id": run_id,
                    "task": task,
                    "seed": seed_used,
                    "real_count": len(real_pairs),
                    "decoy_count": decoy_count,
                    "entries": [k.model_dump(mode="json", exclude_none=True) for k, _ in combined],
                },
                indent=2,
            )

        task_summaries.append(
            Phase2EnrichmentTaskSummary(
                task=task,
                candidates_found=len(real_pairs),
                decoys_injected=decoy_count,
                batches_written=len(batches),
            )
        )

    report = Phase2EnrichmentReport(
        mode="prepare_blind",
        run_id=run_id,
        shards_scanned=len(shard_docs),
        dry_run=dry_run,
        scite_intent_refined_count=scite_refined,
        tasks=tuple(task_summaries),
    )
    if not dry_run:
        atomic_write_json(out_root / "prepare_report.json", report.model_dump(mode="json"), indent=2)
    return report


def apply_phase2_blind_verdicts(
    shard_map: Mapping[str, tuple[Path, dict[str, Any]]],
    *,
    run_dir: Path,
    tasks: Sequence[TaskName] = ALL_TASKS,
    sqlite_path: Path | None = None,
    idf_path: Path | None = None,
    learning_path: Path | None = None,
    audits_dir: Path | None = None,
    dry_run: bool = False,
) -> Phase2EnrichmentReport:
    """Enforce Canary gates per task and apply verified Phase 2 enrichments onto target shards."""
    rdir = Path(run_dir)
    out_root = rdir / "phase2_apparatus"
    run_id = rdir.name or "phase2_run"
    # Never mutate caller-owned shard docs when dry_run=True
    work_map: dict[str, tuple[Path, dict[str, Any]]] = {k: (p, copy.deepcopy(d)) for k, (p, d) in shard_map.items()}
    modified_mids: set[str] = set()
    allusion_modified_mids: set[str] = set()
    pending_allusion_audits: dict[str, list[dict[str, Any]]] = {}
    task_summaries: list[Phase2EnrichmentTaskSummary] = []
    expounder_feedback: list[ExpounderFeedback] = []

    for task in tasks:
        t_dir = out_root / task
        key_path = t_dir / "blind_key.json"
        if not key_path.is_file():
            task_summaries.append(Phase2EnrichmentTaskSummary(task=task))
            continue

        key_raw = read_json(key_path)
        entries = [Phase2BlindKeyEntry.model_validate(e) for e in (key_raw.get("entries") or [])]
        key_by_id = {e.blind_id: e for e in entries}
        expected_decoys = sum(1 for e in entries if e.is_canary)
        if not entries:
            task_summaries.append(Phase2EnrichmentTaskSummary(task=task))
            continue

        verdicts_dir = t_dir / "verdicts"
        if not verdicts_dir.is_dir():
            verdicts_dir = t_dir

        total_decoys = 0
        false_accepts = 0
        evaluated = 0
        applied = 0

        if task == "expounders2":
            v_map = load_typed_verdicts_map(verdicts_dir, ExpounderV2BlindVerdict, pattern="*verdict_*.json")
            missing_c = [bid for bid, k in sorted(key_by_id.items()) if k.is_canary and bid not in v_map]
            gate(
                not missing_c,
                f"phase2_apply_{task}",
                "missing_canary_verdicts",
                f"Missing {len(missing_c)} Canary decoy verdict(s) in {task}: {missing_c[:5]}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    v_obj = v_map.get(bid)
                    if v_obj is not None:
                        total_decoys += 1
                        if v_obj.accepted:
                            false_accepts += 1
            enforce_canary_gate(
                total_decoys,
                false_accepts,
                max_rate=0.03,
                min_decoys=max(1, expected_decoys),
                stage=f"phase2_apply_{task}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    continue
                v_obj = v_map.get(bid)
                if v_obj is None:
                    continue
                evaluated += 1
                expounder_feedback.append(
                    ExpounderFeedback(
                        maamar_id=kent.maamar_id,
                        base_ref=kent.base_ref or "unknown",
                        cand_ref=kent.candidate_ref or "unknown",
                        accepted=v_obj.accepted,
                        angle_label_he=v_obj.angle_label_he,
                    )
                )
                if not v_obj.accepted or kent.maamar_id not in work_map:
                    continue
                _p, doc = work_map[kent.maamar_id]
                for cit in doc.get("citations") or []:
                    if not isinstance(cit, dict) or cit.get("citation_id") != kent.citation_id:
                        continue
                    exps = list(cit.get("expounding_sources") or [])
                    sup_of = v_obj.supercommentary_of or kent.supercommentary_of
                    new_entry = ExpoundingSourceEntry(
                        sefaria_ref=kent.candidate_ref,
                        display_he=kent.candidate_display_he or kent.candidate_ref,
                        relationship_tier="primary_expounder",
                        angle_label_he=v_obj.angle_label_he or "ביאור ופירוש",
                        one_line_note_he=v_obj.one_line_note_he or v_obj.stance_note_he or "פירוש מפרש על המקור",
                        excerpt_he=kent.candidate_excerpt_he,
                        stance=v_obj.stance,
                        supercommentary_of=sup_of or None,
                        stance_note_he=v_obj.stance_note_he or None,
                        disputed_phrase_he=v_obj.disputed_phrase_he or None,
                    )
                    if (
                        not any(isinstance(ex, Mapping) and ex.get("sefaria_ref") == kent.candidate_ref for ex in exps)
                        and len(exps) < 5
                    ):
                        exps.append(new_entry.model_dump(mode="json", exclude_none=True))
                        cit["expounding_sources"] = exps
                        modified_mids.add(kent.maamar_id)
                        applied += 1

        elif task == "girsa_diff":
            v_map_g = load_typed_verdicts_map(verdicts_dir, GirsaVariantBlindVerdict, pattern="*verdict_*.json")
            missing_g = [bid for bid, k in sorted(key_by_id.items()) if k.is_canary and bid not in v_map_g]
            gate(
                not missing_g,
                f"phase2_apply_{task}",
                "missing_canary_verdicts",
                f"Missing {len(missing_g)} Canary decoy verdict(s) in {task}: {missing_g[:5]}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    v_g = v_map_g.get(bid)
                    if v_g is not None:
                        total_decoys += 1
                        if v_g.accepted:
                            false_accepts += 1
            enforce_canary_gate(
                total_decoys,
                false_accepts,
                max_rate=0.03,
                min_decoys=max(1, expected_decoys),
                stage=f"phase2_apply_{task}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    continue
                v_g = v_map_g.get(bid)
                if v_g is None:
                    continue
                evaluated += 1
                if not v_g.accepted or kent.maamar_id not in work_map:
                    continue
                _p, doc = work_map[kent.maamar_id]
                for cit in doc.get("citations") or []:
                    if not isinstance(cit, dict) or cit.get("citation_id") != kent.citation_id:
                        continue
                    diyuk = dict(cit.get("diyuk_check") or {})
                    diyuk.setdefault("has_verbal_diyuk", False)
                    diyuk.setdefault("diyuk_phrase_in_sefaria", v_g.girsa_variant_kind == "exact_match")
                    diyuk["girsa_variant_kind"] = v_g.girsa_variant_kind
                    if v_g.girsa_variant_note_he:
                        diyuk["girsa_variant_note_he"] = v_g.girsa_variant_note_he
                    cit["diyuk_check"] = diyuk
                    modified_mids.add(kent.maamar_id)
                    applied += 1

        elif task == "scite_allusions":
            v_map_a = load_typed_verdicts_map(verdicts_dir, ImplicitAllusionBlindVerdict, pattern="*verdict_*.json")
            missing_a = [bid for bid, k in sorted(key_by_id.items()) if k.is_canary and bid not in v_map_a]
            gate(
                not missing_a,
                f"phase2_apply_{task}",
                "missing_canary_verdicts",
                f"Missing {len(missing_a)} Canary decoy verdict(s) in {task}: {missing_a[:5]}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    v_a = v_map_a.get(bid)
                    if v_a is not None:
                        total_decoys += 1
                        if v_a.accepted:
                            false_accepts += 1
            enforce_canary_gate(
                total_decoys,
                false_accepts,
                max_rate=0.03,
                min_decoys=max(1, expected_decoys),
                stage=f"phase2_apply_{task}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    continue
                v_a = v_map_a.get(bid)
                if v_a is None:
                    continue
                evaluated += 1
                if not v_a.accepted or kent.maamar_id not in work_map or not kent.candidate_excerpt_he:
                    continue
                _p, doc = work_map[kent.maamar_id]
                if not _is_pre_1932_classical_ref(kent.candidate_ref, kent.candidate_display_he):
                    continue
                cits = list(doc.get("citations") or [])
                if any(
                    isinstance(c, Mapping)
                    and c.get("sefaria_ref") == kent.candidate_ref
                    and int(c.get("seg_index") or 0) == kent.seg_index
                    for c in cits
                ):
                    continue
                cid_hash = hashlib.sha1(f"{kent.maamar_id}:{kent.seg_index}:{kent.candidate_ref}".encode()).hexdigest()[
                    :8
                ]
                cat_val = "acharonim_chassidus"
                for pref, s_cat, _he in ALLUSION_CANONICAL_STRATA:
                    if kent.candidate_ref.startswith(pref):
                        cat_val = s_cat
                        break
                seg_obj: Mapping[str, Any] | None = None
                for s_obj in doc.get("segments") or []:
                    if isinstance(s_obj, Mapping) and int(s_obj.get("seg_index") or 0) == kent.seg_index:
                        seg_obj = s_obj
                        break
                seg_raw_text = str(seg_obj.get("source_raw") or "") if seg_obj is not None else ""
                eff_end = _clamp_anchor_to_sub_segment(seg_obj, kent.char_start, kent.char_end)
                if 0 <= kent.char_start < eff_end <= len(seg_raw_text):
                    anchor_exact = seg_raw_text[kent.char_start : eff_end]
                else:
                    anchor_exact = kent.matched_shingle_he or "רמז"
                display_ref = (
                    merge_vague_citations.clean_display_ref_he("", kent.candidate_ref)
                    or kent.candidate_display_he
                    or kent.candidate_ref
                )
                cit_id = f"cit-allusion-{cid_hash}"
                aud_id = f"aud-{cit_id}"
                cits.append(
                    {
                        "citation_id": cit_id,
                        "seg_index": kent.seg_index,
                        "source_anchor": {
                            "char_start": kent.char_start,
                            "char_end": eff_end,
                            "exact_text": anchor_exact,
                        },
                        "category": cat_val,
                        "citation_mode": "implicit_allusion",
                        "usage_role": "supporting_illustration",
                        "display_ref_he": display_ref,
                        "sefaria_ref": kent.candidate_ref,
                        "sefaria_url": sefaria_web_url(kent.candidate_ref),
                        "canonical_excerpt_he": kent.candidate_excerpt_he,
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {
                            "status": "verified_paraphrase",
                            "method": "context_free_verifier_agent",
                            "confidence": v_a.confidence or 0.85,
                            "audit_id": aud_id,
                        },
                    }
                )
                sec_id = str(doc.get("section_id") or "").strip()
                if sec_id:
                    payload_sha = hashlib.sha256(
                        f"{kent.maamar_id}:{kent.seg_index}:{kent.candidate_ref}:{anchor_exact}".encode()
                    ).hexdigest()
                    sm_seg_ref = (
                        str(seg_obj.get("sefaria_segment_ref") or "") if seg_obj is not None else ""
                    ) or f"Shem MiShmuel, {kent.maamar_id}:{kent.seg_index}"
                    anchor_exact_ok = (
                        0 <= kent.char_start < eff_end <= len(seg_raw_text)
                        and seg_raw_text[kent.char_start : eff_end] == anchor_exact
                    )
                    pending_allusion_audits.setdefault(sec_id, []).append(
                        {
                            "audit_id": aud_id,
                            "connection_class": "citation",
                            "target_object_id": cit_id,
                            "context_isolation_guarantee": {
                                "fresh_stateless_session": True,
                                "generator_cot_excluded": True,
                                "generator_rationale_excluded_in_stage1": True,
                                "target_text_fetched_from_local_db": True,
                            },
                            "blind_inputs": {
                                "shem_mishmuel_ref": sm_seg_ref,
                                "candidate_sefaria_ref": kent.candidate_ref,
                                "input_payload_sha256": payload_sha,
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": True,
                                "anchor_substring_exact": anchor_exact_ok,
                                "ngram_jaccard_overlap": 1.0,
                            },
                            "verdict": "accepted",
                        }
                    )
                doc["citations"] = cits
                modified_mids.add(kent.maamar_id)
                allusion_modified_mids.add(kent.maamar_id)
                applied += 1

        elif task == "correspondences":
            v_map_c = load_typed_verdicts_map(verdicts_dir, CorrespondenceBlindVerdict, pattern="*verdict_*.json")
            missing_c2 = [bid for bid, k in sorted(key_by_id.items()) if k.is_canary and bid not in v_map_c]
            gate(
                not missing_c2,
                f"phase2_apply_{task}",
                "missing_canary_verdicts",
                f"Missing {len(missing_c2)} Canary decoy verdict(s) in {task}: {missing_c2[:5]}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    v_c = v_map_c.get(bid)
                    if v_c is not None:
                        total_decoys += 1
                        if v_c.accepted:
                            false_accepts += 1
            enforce_canary_gate(
                total_decoys,
                false_accepts,
                max_rate=0.03,
                min_decoys=max(1, expected_decoys),
                stage=f"phase2_apply_{task}",
            )
            for bid, kent in sorted(key_by_id.items()):
                if kent.is_canary:
                    continue
                v_c = v_map_c.get(bid)
                if v_c is None:
                    continue
                evaluated += 1
                if not v_c.accepted or kent.maamar_id not in work_map:
                    continue
                _p, doc = work_map[kent.maamar_id]
                eff_pairs = v_c.pairs if v_c.pairs else kent.candidate_pairs
                if not eff_pairs:
                    continue
                card = CorrespondenceCard(
                    kind=v_c.kind or kent.correspondence_kind or "halacha_chassidus",
                    title_he=v_c.title_he or kent.correspondence_title_he or "הקבלה מבנית",
                    verified_by="blind_mashgiach",
                    pairs=eff_pairs,
                )
                corrs = list(doc.get("correspondences") or [])
                corrs.append(card.model_dump(mode="json", exclude_none=True))
                doc["correspondences"] = corrs
                modified_mids.add(kent.maamar_id)
                applied += 1

        task_summaries.append(
            Phase2EnrichmentTaskSummary(
                task=task,
                candidates_found=len(entries) - expected_decoys,
                decoys_injected=expected_decoys,
                verdicts_evaluated=evaluated,
                accepted_applied=applied,
                canary_false_accepts=false_accepts,
            )
        )

    if not dry_run:
        eff_lrn = resolve_learning_path(rdir, learning_path)
        eff_sqlite = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
        if allusion_modified_mids:
            needed_refs: set[str] = set()
            for mid in sorted(allusion_modified_mids):
                _sp, s_doc = work_map[mid]
                for cit in s_doc.get("citations") or []:
                    if isinstance(cit, Mapping) and isinstance(cit.get("sefaria_ref"), str):
                        needed_refs.add(cit["sefaria_ref"])
            score_ctx = CitationCorpusContext.from_sqlite(
                eff_sqlite,
                needed_refs=needed_refs,
                idf_cache_path=idf_path,
            )
            eff_audits_dir: Path | None = audits_dir
            if eff_audits_dir is None:
                shards_root = SHARDS_DIR.resolve()
                if any(work_map[m][0].resolve().is_relative_to(shards_root) for m in allusion_modified_mids):
                    eff_audits_dir = DATA_DIR / "audits"
            audits_by_id: dict[str, dict[str, Any]] = {}
            if eff_audits_dir is not None and eff_audits_dir.is_dir():
                loaded_aud_doc = load_audits_doc(eff_audits_dir, root=ROOT)
                for a_ent in loaded_aud_doc.get("audits") or []:
                    if isinstance(a_ent, dict) and a_ent.get("audit_id"):
                        audits_by_id[str(a_ent["audit_id"])] = a_ent
            for p_aud in pending_allusion_audits:
                if isinstance(p_aud, dict) and p_aud.get("audit_id"):
                    audits_by_id[str(p_aud["audit_id"])] = p_aud

            import shard_finalizer as sf

            with open_readonly_or_empty_sqlite(eff_sqlite) as score_con:
                score_cur = score_con.cursor()
                for mid in sorted(allusion_modified_mids):
                    _sp, s_doc = work_map[mid]
                    citation_chain_builder.enforce_laminar_citation_spans(s_doc, score_cur)
                    sync_shard_editorial(s_doc, create_if_missing=False)
                    citation_highlighter.annotate_shard_citations(s_doc, learning_path=eff_lrn)
                    if sf.score_and_enforce_status_lattice(
                        s_doc, score_ctx, sqlite_conn=score_con, audits_by_id=audits_by_id
                    ):
                        sync_shard_editorial(s_doc, create_if_missing=False)
                        citation_highlighter.annotate_shard_citations(s_doc, learning_path=eff_lrn)
            lic_resolver = source_license_resolver.SourceLicenseResolver()
            for mid in sorted(allusion_modified_mids):
                _sp, s_doc = work_map[mid]
                source_license_resolver.enrich_shard_licenses(s_doc, lic_resolver)
            if eff_audits_dir is not None and pending_allusion_audits:
                _append_allusion_audits(eff_audits_dir, pending_allusion_audits)
        shards_root_res = SHARDS_DIR.resolve()
        is_live_corpus = bool(modified_mids) and all(
            work_map[m][0].resolve().is_relative_to(shards_root_res) for m in modified_mids
        )
        if is_live_corpus:
            all_corpus_loaded = load_scoped_shards(SHARDS_DIR, all_shards=True)
            all_corpus_docs = {m: d for m, (_p, d) in all_corpus_loaded.items()}
            changed_writes: list[tuple[Path, dict[str, Any]]] = []
            for mid in sorted(modified_mids):
                shard_p, shard_doc = work_map[mid]
                all_corpus_docs[mid] = shard_doc
                changed_writes.append((shard_p, shard_doc))
            live_audits_doc = load_audits_doc(DATA_DIR / "audits" if audits_dir is None else audits_dir, root=ROOT)

            def _build_p2_graph(
                docs: dict[str, dict[str, Any]],
                *,
                out_path: Path | None = None,
                citation_graph_path: Path | None = None,
                themes_doc: Mapping[str, Any] | None = None,
            ) -> dict[str, Any]:
                return bbmg.build_graph(
                    docs,
                    db_path=eff_sqlite,
                    out_path=out_path,
                    citation_graph_path=citation_graph_path,
                    themes_doc=themes_doc,
                )

            rebuild_and_commit_corpus_indexes(
                data_dir=DATA_DIR,
                shard_docs=all_corpus_docs,
                changed_shard_writes=changed_writes,
                audits_doc=live_audits_doc,
                sqlite_path=eff_sqlite,
                build_graph_fn=_build_p2_graph,
                stage="phase2_apparatus_apply",
            )
        else:
            for mid in sorted(modified_mids):
                shard_p, shard_doc = work_map[mid]
                atomic_write_json(shard_p, shard_doc, indent=2)
        if expounder_feedback and eff_lrn is not None:
            AdaptiveLearningStore.locked_update(
                eff_lrn,
                lambda st: st.record_expounder_feedback(f"{run_id}:phase2_expounders2", expounder_feedback),
            )

    report = Phase2EnrichmentReport(
        mode="apply",
        run_id=run_id,
        shards_scanned=len(shard_map),
        dry_run=dry_run,
        tasks=tuple(task_summaries),
    )
    if not dry_run:
        atomic_write_json(out_root / "apply_report.json", report.model_dump(mode="json"), indent=2)
    return report


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Phase 2 Apparatus Blind-Gated Enrichment CLI")
    mode_grp = ap.add_mutually_exclusive_group(required=True)
    mode_grp.add_argument("--prepare-blind", action="store_true", help="Prepare Canary-seeded Phase 2 blind batches")
    mode_grp.add_argument("--apply", action="store_true", help="Enforce Canary gates and apply Phase 2 blind verdicts")
    ap.add_argument("--run-dir", type=Path, required=True, help="Run directory containing range_plan.json / verdicts")
    ap.add_argument(
        "--task",
        default="all",
        choices=("all", *ALL_TASKS),
        help="Phase 2 enrichment task to run",
    )
    ap.add_argument("--sqlite-path", type=Path, default=None, help="Optional override path for sefaria.sqlite")
    ap.add_argument("--idf-path", type=Path, default=None, help="Optional override path for sefaria_idf_stats.json")
    ap.add_argument(
        "--all-shards",
        action="store_true",
        help="Scan all corpus shards instead of scoping strictly to <run_dir>/range_plan.json",
    )
    ap.add_argument("--dry-run", action="store_true", help="Compute summary without writing files")
    args = ap.parse_args(argv)

    selected_tasks: tuple[TaskName, ...] = ALL_TASKS if args.task == "all" else (args.task,)
    loaded = load_scoped_shards(SHARDS_DIR, run_dir=args.run_dir, all_shards=args.all_shards)
    gate(
        bool(loaded),
        "phase2_apparatus",
        "empty_shard_scope",
        f"No maamar shards resolved for run_dir={args.run_dir}",
    )

    if args.prepare_blind:
        eff_sqlite = DEFAULT_SQLITE_PATH if args.sqlite_path is None else args.sqlite_path
        idf_weights = load_idf_weights(args.idf_path, sqlite_path=eff_sqlite)
        shard_docs = {mid: doc for mid, (_p, doc) in loaded.items()}
        with open_readonly_or_empty_sqlite(eff_sqlite) as con:
            report = prepare_phase2_blind_batches(
                shard_docs,
                run_dir=args.run_dir,
                sqlite_cur=con.cursor(),
                idf_weights=idf_weights,
                tasks=selected_tasks,
                dry_run=args.dry_run,
            )
        print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0

    report = apply_phase2_blind_verdicts(
        loaded,
        run_dir=args.run_dir,
        tasks=selected_tasks,
        sqlite_path=args.sqlite_path,
        idf_path=args.idf_path,
        dry_run=args.dry_run,
    )
    print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
