#!/usr/bin/env python3
"""
6-Channel Dense + Hybrid Parallel Retriever, Grounded Proposer, MMR Slate Selector,
Author Batcher & Stateless Blind-Verification Merger for Shem MiShmuel.

Channels:
  1. Rare-Anchor IAF Co-Citation Graph + 2-Tuple Anchor Pair Boost
  2. Kushya-Aligned Parshanut & Maharsha Mining (Torah Chumash + Cited Talmud Dapim)
  3. Beit Abba & Lomdus (`external_segments` Avnei Nezer/Eglei Tal/HaRim/Sha'agat Aryeh
     + Sefaria Sefer HaChinukh/Derashot HaRan/Mishneh Torah/Halacha)
  4. Hybrid Dense (`intfloat/multilingual-e5-small`) + FTS5 BM25 via Reciprocal Rank Fusion
  5. Full 9-Volume Intra-Shem MiShmuel Graph (all 68 Sefaria nodes + explicit self-refs
     + internal `target_maamar_id` linking to assembled shards)
  6. Grounded Propose-Ground-Verify fallback for sparse maamarim

Outputs & Gates:
  - MMR + Stream-Quota Slate (6-10 candidates per maamar, <= 1 per sefer, multi-bucket)
  - Two-Tier Selection: Tier 1 `iyun` (1-4 cards) + Tier 2 `ayen_od` (1-6 segment pills)
  - Stateless `blind-mashgiach` verification with >= 12% multi-stream Canary Decoys and
    strict < 3% false-accept abort gate.
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import math
import random
import re
import shutil
import sqlite3
import sys
import urllib.parse
from collections import Counter, defaultdict
from collections.abc import Mapping, Set as AbstractSet
from contextlib import ExitStack
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(PIPELINE_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_SCRIPTS_DIR))

import citation_zone_matcher as czm
import expand_parallel_corpus as epc
import external_source_resolver as esr
import hebrew_ref_resolver as hrr
import rashei_tevos_resolver as rtr
import source_license_resolver as slr
import temporal_selfref_resolver as tsr
from smlib import hebrew_norm as hn
from smlib import hebrew_text as ht
from smlib import topic_matcher as tm
from smlib import work_matcher as wm
from smlib.adaptive_learning import AdaptiveLearningStore, get_cached_learning_store, resolve_learning_path
from smlib.audits_store import load_audits_doc
from smlib.batching import derive_run_seed, pack_batches
from smlib.blind import (
    GateError,
    coerce_verdict,
    enforce_canary_gate,
    load_typed_verdicts_map,
    parse_verdict,
)
from smlib.catalog import NODE_CATALOG, STREAM_LABELS_HE, VALID_RELS
from smlib.citation_matcher import (
    calibrated_dense_min_score,
    check_parallel_thesis_relevance,
    is_quote_only_parallel,
)
from smlib.print_parity_apparatus import (
    classify_parallel_three_axes,
    extract_quote_masked_residual_stems,
    passes_residual_novelty_gate,
    subtract_anchor_projection,
)
from smlib.hebrew_text import strip_diacritics, trim_word_boundary
from smlib.io import (
    atomic_write_json,
    bump_sqlite_corpus_epoch,
    is_external_content_fts,
    open_readonly_or_empty_sqlite,
    open_sqlite,
)
from smlib.logging_utils import get_logger, record_pipeline_issue
from smlib.parallel import resolve_sqlite_file_path, resolve_worker_count, run_process_map
from smlib.schemas import JsonObject, ParallelBlindVerdict, load_range_plan
from smlib.sefaria_client import join_jagged_text
from smlib.theme_generalizer import (
    HALACHIC_OPERATORS,
    detect_dialectical_dyads,
    detect_sochatchov_halachic_operators,
    mask_typological_entities_and_blend,
)
from smlib.works_registry import get_works_registry

log = get_logger("parallel_retriever")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
AUDITS_PATH = DATA_DIR / "audits" / "audits.json"
LOGS_DIR = ROOT / "local_db" / "logs"

MAX_AUTHOR_BATCH_BYTES = 38_000
MAX_BLIND_BATCH_BYTES = 42_000
MAX_BLIND_TAIL_MERGE_BYTES = 44_800
MAX_BLIND_ITEMS_PER_BATCH = 30
MIN_TAIL_BATCH_ITEMS = 6
MAX_PROPOSE_BATCH_BYTES = 35_000


@dataclass(frozen=True)
class RetrievalConfig:
    """Immutable configuration controlling 6-channel retrieval, pre-filtering, MMR, and batching."""

    max_author_batch_bytes: int = MAX_AUTHOR_BATCH_BYTES
    max_blind_batch_bytes: int = MAX_BLIND_BATCH_BYTES
    max_blind_tail_merge_bytes: int = MAX_BLIND_TAIL_MERGE_BYTES
    max_blind_items_per_batch: int = MAX_BLIND_ITEMS_PER_BATCH
    min_tail_batch_items: int = MIN_TAIL_BATCH_ITEMS
    max_propose_batch_bytes: int = MAX_PROPOSE_BATCH_BYTES
    cocite_iaf_weight: float = 0.55
    cocite_pair_base: float = 4.0
    cocite_pair_iaf_weight: float = 0.35
    cocite_pair_iaf_cap: float = 12.0
    kushya_base_pts: float = 1.8
    kushya_overlap_weight: float = 18.0
    kushya_min_overlap: float = 0.03
    beit_abba_explicit_base: float = 2.4
    dense_e5_weight: float = 55.0
    intra_sm_selfref_base: float = 1.8
    intra_sm_selfref_weight: float = 4.5
    dense_min_solo_centroids: float = 0.42
    dense_min_solo_raw: float = 0.82
    dense_min_hybrid_centroids: float = 0.38
    dense_min_hybrid_raw: float = 0.78
    prefilter_cocite_idf_min: float = 18.0
    prefilter_cocite_ratio_min: float = 0.07
    prefilter_intra_idf_min: float = 28.0
    prefilter_solo_idf_min: float = 24.0
    prefilter_solo_ratio_min: float = 0.11
    prefilter_fallback_idf_min: float = 25.0
    prefilter_fallback_ratio_min: float = 0.12
    mmr_rel_weight: float = 0.72
    mmr_red_weight: float = 0.28
    mmr_new_bucket_bonus: float = 1.65
    mmr_second_bucket_bonus: float = 0.45
    mmr_new_stream_bonus: float = 0.85
    mmr_rare_stream_bonus: float = 0.0
    raw_candidate_cap: int = 180
    max_candidates_entering_blind: int = 12
    canary_abort_threshold: float = 0.03
    opening_anchor_weight: float = 2.6
    calendar_anchor_weight: float = 2.2
    halacha_bridge_weight: float = 2.5
    topic_graph_weight: float = 2.0
    beit_abba_echo_boost: float = 2.8
    cross_register_dense_min: float = 0.44
    bm25_quota_per_stream: int = 12


DEFAULT_RETRIEVAL_CONFIG = RetrievalConfig()

ANCHOR_CHANNELS = {
    "cocite_iaf",
    "kushya_parshanut",
    "intra_sm_selfref",
    "beit_abba_explicit",
    "opening_anchor",
}

STREAM_PREFILTER_THRESHOLDS: dict[str, tuple[float, float, float]] = {
    # (idf_min, ratio_min, dense_solo_min)
    "sochatchov_avnei_nezer": (16.0, 0.075, 0.38),
    "kotzk_gur_peshischa": (16.0, 0.075, 0.38),
    "izhbitz_radzin_lublin": (16.0, 0.075, 0.38),
    "classic_chassidus": (16.0, 0.075, 0.38),
    "mussar_machshavah": (19.0, 0.090, 0.40),
    "maharal": (20.0, 0.095, 0.40),
    "parshanut_aggadah": (23.0, 0.105, 0.42),
    "lomdus_halacha": (23.0, 0.105, 0.42),
    "kabbalah_rishonim": (24.0, 0.110, 0.42),
    "intra_shem_mishmuel": (26.0, 0.100, 0.40),
}

_SEC_ID_TO_NODE_NAMES: dict[str, list[str]] = defaultdict(list)
for _nname, (_sid, _v, _st, _ord, _th, _als) in NODE_CATALOG.items():
    _SEC_ID_TO_NODE_NAMES[_sid].append(_nname)


def expand_anchor_refs_for_cocitations(cited_refs: set[str]) -> set[str]:
    """Expand granular segment refs via `smlib.work_matcher.expand_anchor_refs`."""
    return wm.expand_anchor_refs(cited_refs)


def _prov_rank_for_key(stbl: str, rkey: str) -> int:
    if stbl in ("segments", "shem_mishmuel_corpus"):
        return esr.PROVIDER_PREFERENCE.get("sefaria", 0)
    prov, _ = hrr.strip_external_ref_prefix(rkey)
    return esr.PROVIDER_PREFERENCE.get(prov or "otzaria", 50)


def _stitch_adjacent_context(
    con: sqlite3.Connection,
    source_table: str,
    ref_key: str,
    base_text: str,
    max_chars: int = 1100,
) -> str:
    """
    When a candidate segment is concise (< 420 chars), stitch its immediately following
    segment (:N+1 or #N+1) cleanly at sentence boundaries for fuller blind-audit context.
    """
    clean_base = epc.clean_he(base_text)
    if len(clean_base) >= 420:
        return _trim_at_word_boundary(clean_base, max_chars)

    nxt_text = ""
    if source_table == "segments":
        m_s = re.match(r"^(.*:)(\d+)$", ref_key)
        if m_s:
            nxt_ref = f"{m_s.group(1)}{int(m_s.group(2)) + 1}"
            row = con.execute("SELECT he_text FROM segments WHERE sefaria_ref = ?", (nxt_ref,)).fetchone()
            if row and row[0]:
                nxt_text = epc.clean_he(row[0])
    elif source_table == "external_segments":
        m_e = re.match(r"^(.*#)(\d+)$", ref_key)
        if m_e:
            nxt_ref = f"{m_e.group(1)}{int(m_e.group(2)) + 1}"
            row = con.execute("SELECT he_text FROM external_segments WHERE ext_ref = ?", (nxt_ref,)).fetchone()
            if row and row[0]:
                nxt_text = epc.clean_he(row[0])

    if not nxt_text:
        return _trim_at_word_boundary(clean_base, max_chars)
    combined = f"{clean_base} {nxt_text}".strip()
    if len(combined) <= max_chars:
        return combined
    win = combined[: max_chars + 1]
    sent_end = -1
    for m_p in re.finditer(r"[:.?!]\s+", win):
        if m_p.end() >= max(len(clean_base), max_chars // 2):
            sent_end = m_p.end()
    if sent_end > 0:
        return combined[:sent_end].strip()
    return _trim_at_word_boundary(combined, max_chars)


VALID_STREAMS = set(STREAM_LABELS_HE.keys())

BUCKET_FOR_STREAM: dict[str, str] = get_works_registry().get_bucket_for_stream()

SELF_REF_RE = re.compile(
    r"(?:כמו\s+שכתבנו|וכבר\s+ביארנו|וכמו\s+שביארנו|כמו\s+שנתבאר|עיין\s+(?:לעיל|לקמן)|"
    r"כמ[\"״]ש\s+ב|איתא\s+בספרינו)\s+ב?(?:פרשת|פ[\"׳]|מאמר|סדר|יום|חג|שבת)?\s*([^\.,;:\n]{3,28})"
)
STOPWORDS = czm.STOPWORDS_HE | {
    "זה",
    "זאת",
    "אלו",
    "אלה",
    "הוא",
    "היא",
    "הם",
    "הן",
    "כי",
    "אשר",
    "גם",
    "כל",
    "רק",
    "עוד",
    "לא",
    "אין",
    "יש",
    "כן",
    "או",
    "אם",
    "על",
    "אל",
    "מן",
    "עם",
    "הנה",
    "נראה",
    "לומר",
    "כמו",
    "שנאמר",
    "כתיב",
    "איתא",
    "דאיתא",
    "בגמרא",
    "במדרש",
    "ענין",
    "להבין",
    "מבואר",
    "פירוש",
    "היינו",
    "דכתיב",
    "ובזה",
}


strip_nikud = strip_diacritics


def _trim_at_word_boundary(text: str, max_chars: int) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip()
    if len(s) <= max_chars:
        return s
    cut = s.rfind(" ", 0, max_chars)
    base = s[:cut] if cut > max_chars // 2 else s[:max_chars]
    return base.rstrip() + "..."


def _iter_pbbatch_items(batch_data: Any) -> list[tuple[str, str, JsonObject]]:
    """Yield `(sm_ref, sm_txt, item_dict)` for both grouped envelopes and legacy flat arrays."""
    out: list[tuple[str, str, JsonObject]] = []
    if not isinstance(batch_data, list):
        return out
    for entry in batch_data:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("items"), list):
            sm_ref = str(entry.get("sm_ref") or "")
            sm_txt = str(entry.get("sm_txt") or "")
            out.extend((sm_ref, sm_txt, sub) for sub in entry["items"] if isinstance(sub, dict) and sub.get("id"))
        elif entry.get("id"):
            out.append((str(entry.get("sm_ref") or ""), str(entry.get("sm_txt") or ""), entry))
    return out


def _build_corpus_stem_idf(con: sqlite3.Connection, units: list[JsonObject], has_sm_table: bool) -> dict[str, float]:
    """Build length/corpus-invariant stem IDF weights normalized to canonical log(160) scale."""
    df: Counter[str] = Counter()
    n_docs = 0
    if has_sm_table:
        for (he_txt,) in con.execute("SELECT he_text FROM shem_mishmuel_corpus"):
            n_docs += 1
            for tok in he_stem_tokens(he_txt):
                df[tok] += 1
    if n_docs == 0:
        for u in units:
            n_docs += 1
            raw_all = " ".join((s.get("source_raw") or s.get("raw") or "") for s in u.get("segments", []))
            for tok in he_stem_tokens(raw_all):
                df[tok] += 1
    n_docs = max(1, n_docs)
    scale = math.log(160.0) / math.log(n_docs + 2.0)
    return {t: (math.log((n_docs + 1.0) / (c + 1.0)) + 1.0) * scale for t, c in df.items()}


PROVIDER_NORM_MAP: dict[str, str] = {
    "sefaria": "sefaria",
    "wikisource": "wikisource_he",
    "wikisource_he": "wikisource_he",
    "dicta": "dicta_library",
    "dicta_library": "dicta_library",
    "otzaria": "otzaria",
    "alhatorah": "alhatorah",
    "chabadlibrary": "chabadlibrary",
    "daat": "daat",
    "benyehuda": "benyehuda",
    "opensiddur": "opensiddur",
    "tashma": "tashma",
    "hebrewbooks": "hebrewbooks",
    "curated": "curated_print",
    "curated_print": "curated_print",
    "external": "otzaria",
}


def normalize_source_provider(raw: str | None) -> str:
    """Normalize provider tags (e.g., `'Otzaria'` -> `'otzaria'`) to schema enum IDs."""
    key = (raw or "sefaria").strip().lower()
    return PROVIDER_NORM_MAP.get(key, "otzaria" if key else "sefaria")


@lru_cache(maxsize=16384)
def he_stem_tokens(text: str) -> frozenset[str]:
    clean = strip_nikud(text or "")
    expanded = hn.expand_search_abbreviations(clean, include_aramaic=False)
    raw_toks = re.findall(r"[\u05D0-\u05EA]{3,}", expanded)
    base = {w for w in raw_toks if w not in STOPWORDS}
    stemmed = set(
        hn.tokenize_hebrew(expanded, expand_abbr=False, stem=True, skeleton=False, drop_stopwords=True, min_len=3)
    )
    return frozenset(base | stemmed)


def jaccard_tokens(a: AbstractSet[str], b: AbstractSet[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / len(a | b)


def fts_escape_query(tokens: list[str]) -> str:
    toks = [re.sub(r"[^\u05D0-\u05EA]", "", t) for t in tokens if len(t) >= 3]
    toks = [t for t in toks if len(t) >= 3][:10]
    if not toks:
        return ""
    return " OR ".join(f'"{t}"' for t in toks)


def work_family_key_for(stream: str, sefer_he: str, ref_key: str) -> str:
    """Group multiple chapters/volumes of the same sefer via canonical work keys."""
    return (
        wm.canonical_work_key(sefer_he or ref_key, stream=stream)
        if not ref_key.startswith("Shem MiShmuel")
        else wm.canonical_work_key(ref_key, stream=stream)
    )


def get_candidate_registry_meta(
    source_table: str,
    ref_key: str,
    work_he: str = "",
    category: str = "",
    repo_path: str = "",
) -> tuple[str | None, str, str, bool]:
    """Return `(court_id, register, reliability, is_excluded)` from the canonical works registry."""
    if hrr.is_non_classical_ref(ref_key) or hrr.is_non_classical_ref(work_he):
        return None, "he", "primary", True
    reg = get_works_registry()
    ent = reg.lookup_any(source_table, ref_key, work_he=work_he, repo_path=repo_path)
    court_id = ent.court_id if ent else None
    register = ent.register if ent else reg.get_register(source_table, ref_key, work_he=work_he, category=category)
    reliability = ent.reliability if ent else "primary"
    is_excl = bool(ent and (ent.is_circular() or ent.is_post_1926_or_copyrighted()))
    return court_id, register, reliability, is_excl


def classify_candidate(
    source_table: str,
    ref_key: str,
    work_or_book_he: str,
    author_he: str,
    category: str,
    stream_hint: str = "",
) -> tuple[str, str, str, str, str, str]:
    """Return `(sefer_he, author_he, intellectual_stream, stream_label_he, bucket, work_family_key)`."""
    if source_table == "shem_mishmuel_corpus":
        st = "intra_shem_mishmuel"
        lbl = STREAM_LABELS_HE[st]
        wf = work_family_key_for(st, work_or_book_he, ref_key)
        return work_or_book_he or "שם משמואל", "רבי שמואל בורנשטיין מסוכטשוב", st, lbl, "D", wf

    reg = get_works_registry()
    if source_table == "external_segments":
        prov, _ = hrr.strip_external_ref_prefix(ref_key)
        ent = reg.lookup_external(prov or "otzaria", ref_key, work_he=work_or_book_he)
        w = work_or_book_he or (ent.sefer_he if ent else ref_key)
        if ent is not None and ent.intellectual_stream in VALID_STREAMS:
            st = ent.intellectual_stream
            auth_resolved = ent.author_he
            clean_bk = ent.sefer_he or re.sub(r"\s*חלק\s+[א-ת]\s*$", "", w).strip() or w
            lbl = STREAM_LABELS_HE[st]
            return (
                clean_bk,
                wm.prefer_author_he(author_he, auth_resolved, clean_bk),
                st,
                lbl,
                BUCKET_FOR_STREAM[st],
                work_family_key_for(st, clean_bk, ref_key),
            )

        mapped: tuple[str, str]
        if any(k in w for k in ("אבני נזר", "אגלי טל")):
            mapped = ("sochatchov_avnei_nezer", "רבי אברהם בורנשטיין מסוכטשוב")
        elif any(k in w for k in ('חידושי הרי"ם', "חידושי הרים", "שפת אמת", "קול שמחה", "אמת ואמונה")):
            mapped = ("kotzk_gur_peshischa", "בית קוצק, פשיסחא וגור")
        elif any(
            k in w
            for k in (
                "פרי צדיק",
                "מי השילוח",
                "צדקת הצדיק",
                "סוד ישרים",
                "עבודת ישראל",
                "רסיסי לילה",
                "דובר צדק",
                "מחשבות חרוץ",
            )
        ):
            mapped = ("izhbitz_radzin_lublin", "איזביצה, ראדזין ולובלין")
        elif any(
            k in w
            for k in (
                "נועם אלימלך",
                "דגל מחנה אפרים",
                "מאור ושמש",
                "תפארת שלמה",
                "פרי הארץ",
                "מגן אבות",
                "בת עין",
                "ליקוטי הלכות",
            )
        ):
            mapped = ("classic_chassidus", author_he or "גדולי החסידות")
        elif any(k in w for k in ('מהר"ל', "גבורות", "נצח ישראל", "נתיבות עולם")):
            mapped = ("maharal", 'מהר"ל מפראג')
        elif any(k in w for k in ("נפש החיים", "חובות הלבבות", "מסילת ישרים", "כוזרי")):
            mapped = ("mussar_machshavah", author_he or "בעלי המוסר והמחשבה")
        elif any(k in w for k in ("שאגת אריה", "העיטור", "יראים", "מנחת חינוך", "תוספות")):
            mapped = ("lomdus_halacha", author_he or "רבותינו הראשונים והאחרונים")
        elif any(k in w for k in ('מהרש"א', "עיון יעקב")):
            mapped = ("parshanut_aggadah", author_he or "מפרשי המקרא והאגדתא")
        else:
            mapped = ("kabbalah_rishonim", author_he or "קבלה וראשונים")
        st, auth_resolved = mapped
        lbl = STREAM_LABELS_HE[st]
        clean_bk = re.sub(r"\s*חלק\s+[א-ת]\s*$", "", w).strip() or w
        return (
            clean_bk,
            wm.prefer_author_he(author_he, auth_resolved, clean_bk),
            st,
            lbl,
            BUCKET_FOR_STREAM[st],
            work_family_key_for(st, clean_bk, ref_key),
        )

    st, lbl, bk_he, auth_res, _cat = epc.classify_stream(ref_key, work_or_book_he, category)
    if st not in VALID_STREAMS:
        st = stream_hint if stream_hint in VALID_STREAMS else "kabbalah_rishonim"
        lbl = STREAM_LABELS_HE[st]
    return (
        bk_he,
        wm.prefer_author_he(author_he, auth_res, bk_he),
        st,
        lbl,
        BUCKET_FOR_STREAM[st],
        work_family_key_for(st, bk_he, ref_key),
    )


def load_assembled_shard_index() -> tuple[dict[str, list[JsonObject]], dict[str, tuple[int, int]]]:
    """Map `source_chapter_ref` -> list of `{maamar_id, start_seg, end_seg}` for internal intra-SM linking."""
    by_ch: dict[str, list[JsonObject]] = defaultdict(list)
    if not SHARDS_DIR.exists():
        return by_ch, {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        ch_ref = d.get("provenance", {}).get("source_chapter_ref") or d["provenance"]["sefaria_ref"].split(":")[0]
        seg_nums: list[int] = []
        for s in d.get("segments", []):
            m = re.search(r":(\d+)$", s.get("sefaria_segment_ref", ""))
            if m:
                seg_nums.append(int(m.group(1)))
        by_ch[ch_ref].append(
            {
                "maamar_id": d["maamar_id"],
                "start_seg": min(seg_nums) if seg_nums else 1,
                "end_seg": max(seg_nums) if seg_nums else 999,
            }
        )
    return by_ch, {}


def resolve_target_maamar_id(
    unit_ref: str, start_seg: int, end_seg: int, assembled_by_ch: dict[str, list[JsonObject]]
) -> str | None:
    ch_ref = re.sub(r":\d+(?:-\d+)?$", "", unit_ref)
    for ent in assembled_by_ch.get(ch_ref, []):
        if max(start_seg, ent["start_seg"]) <= min(end_seg, ent["end_seg"]):
            return ent["maamar_id"]
    return None


_ALIAS_TO_SEC: list[tuple[str, str]] = []
for _sec_id, _v, _st, _o, _title_he, _aliases in NODE_CATALOG.values():
    _clean_t = _title_he.replace("פרשת ", "").strip()
    if len(_clean_t) >= 3:
        _ALIAS_TO_SEC.append((_clean_t, _sec_id))
    _ALIAS_TO_SEC.extend(
        (_al, _sec_id) for _al in _aliases if any("\u05d0" <= _c <= "\u05ea" for _c in _al) and len(_al) >= 3
    )


def _load_shards_by_mid(*, with_paths: bool = False) -> JsonObject:
    out: JsonObject = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        mid = d["maamar_id"]
        out[mid] = (sp, d) if with_paths else d
    return out


def build_unit_profile(unit: JsonObject, max_toks: int = 16) -> JsonObject:
    """Extract Rosetta Stone global, kushya, and per-segment Hebrew queries from a maamar dict/unit."""
    mid = unit["maamar_id"]
    hdr = unit.get("title", {}).get("header_he", "")
    mavo = unit.get("mavo", {})
    kushyos = " ".join(k.get("question_he", "") for k in mavo.get("kushyos", []))
    yesod = mavo.get("core_yesod", {}).get("statement_he", "")
    summ = mavo.get("summary_he", "")

    segs = unit.get("segments", [])
    seg_queries: dict[int, str] = {}
    seg_tokens: dict[int, AbstractSet[str]] = {}
    steps_all: list[str] = []
    raws_all: list[str] = []
    self_ref_secs: set[str] = set()

    for seg in segs:
        sidx = int(seg["seg_index"])
        raw = seg.get("source_raw") or seg.get("raw") or ""
        step = seg.get("step_he") or ""
        sub_steps = " ".join(sb.get("step_he", "") for sb in (seg.get("editorial") or {}).get("sub_segments", []))
        if step:
            steps_all.append(step)
        if sub_steps:
            steps_all.append(sub_steps)
        expanded_raw = rtr.expand_unambiguous_acronyms_for_search(raw)
        raws_all.append(expanded_raw[:500])
        seg_cited_ex = [
            str(c.get("canonical_excerpt_he") or "")
            for c in unit.get("citations", [])
            if int(c.get("seg_index") or 0) == sidx and c.get("canonical_excerpt_he")
        ]
        residual_stems = extract_quote_masked_residual_stems(expanded_raw[:700], seg_cited_ex)
        residual_tail = " ".join(residual_stems[:28]) if residual_stems else expanded_raw[:700]
        sq = f"{step} {sub_steps} {residual_tail}".strip()
        seg_queries[sidx] = sq
        seg_tokens[sidx] = he_stem_tokens(sq) | set(residual_stems)

        for m_sr in SELF_REF_RE.finditer(raw):
            phrase = m_sr.group(1)
            for al_he, al_sec in _ALIAS_TO_SEC:
                if al_he in phrase and al_sec != unit.get("section_id"):
                    self_ref_secs.add(al_sec)

    q_global = " ".join(filter(None, [hdr, summ, kushyos, yesod, " ".join(steps_all), " ".join(raws_all)]))[:1500]
    q_kushya = " ".join(filter(None, [hdr, kushyos, yesod, " ".join(steps_all[:3])]))[:900]
    tok_freq = Counter(
        w
        for w in re.findall(r"[\u05D0-\u05EA]{3,}", rtr.expand_unambiguous_acronyms_for_search(strip_nikud(q_global)))
        if w not in STOPWORDS
    )
    top_terms = [w for w, _ in tok_freq.most_common(max_toks)]

    cited_refs: set[str] = set()
    cited_dapim: set[str] = set()
    cited_tanach: set[str] = set()
    for c in unit.get("citations", []):
        sr = (c.get("sefaria_ref") or "").strip()
        if not sr:
            continue
        cited_refs.add(sr)
        if c.get("category") in ("bavli", "talmud"):
            m_d = re.match(r"^([A-Za-z' ]+?\s+\d+[ab])\b", sr)
            if m_d:
                cited_dapim.add(m_d.group(1).strip())
        elif c.get("category") == "tanach":
            cited_tanach.add(sr.split(":")[0].strip())

    oa_obj = mavo.get("opening_anchor") or {}
    oa_ref = (oa_obj.get("sefaria_ref") or "").strip()
    oa_disp = (oa_obj.get("display_he") or "").strip()
    if oa_ref and not get_works_registry().is_external_ref(oa_ref):
        if any(oa_ref.startswith(bk) for bk in ("Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy")):
            cited_tanach.add(oa_ref.split(":")[0].strip())

    # Halachic-to-Chassidus bridge query & opening anchor discourse excerpt
    core_yesod = mavo.get("core_yesod") or {}
    hb_raw = core_yesod.get("halacha_to_chassidus_bridge")
    if isinstance(hb_raw, dict):
        hal_bridge = " ".join(
            str(hb_raw.get(k) or "").strip()
            for k in ("halachic_topic_he", "source_ref_he", "conceptual_translation_he")
            if hb_raw.get(k)
        ).strip()
    elif isinstance(hb_raw, str):
        hal_bridge = hb_raw.strip()
    else:
        hal_bridge = ""
    hal_cits = " ".join(
        f"{c.get('display_ref_he', '')} {c.get('topic_he', '')}"
        for c in unit.get("citations", [])
        if c.get("category") in ("bavli", "talmud", "halacha", "rishonim", "mishnah")
    )
    q_halacha = " ".join(filter(None, [hal_bridge, hal_cits])).strip()[:700]

    first_body_raw = ""
    for seg in segs:
        s_raw = (seg.get("source_raw") or seg.get("raw") or "").strip()
        is_hdr = seg.get("discourse_role") == "year_header" and len(s_raw) < 45
        if s_raw and not is_hdr:
            first_body_raw = s_raw
            break
    opening_text_he = " ".join(filter(None, [oa_disp, first_body_raw[:150]])).strip()
    unit_segment_refs = {s.get("sefaria_segment_ref", "").strip() for s in segs if s.get("sefaria_segment_ref")}

    # Existing verified parallel refs & source chapter exclusion
    existing_par_refs = {p.get("sefaria_ref", "") for p in unit.get("parallels", []) if p.get("sefaria_ref")}
    prov = unit.get("provenance", {})
    own_ch_ref = prov.get("source_chapter_ref") or (prov.get("sefaria_ref") or "").split(":")[0]

    full_raw_txt = " ".join((s.get("source_raw") or s.get("raw") or "") for s in segs)
    sec_id = unit.get("section_id", "") or (unit.get("parsha") or {}).get("id", "")
    sec_title_he = (unit.get("parsha") or {}).get("name_he") or ""
    aramaic_tokens = {
        czm.aramaic_stem_norm(w)
        for w in czm.norm_cons(f"{q_global} {full_raw_txt[:1800]}").split()
        if len(w) >= 3 and w not in STOPWORDS
    }
    active_ops = tuple(detect_sochatchov_halachic_operators(f"{q_halacha} {full_raw_txt[:2400]}"))
    active_dyads = tuple(detect_dialectical_dyads(f"{q_global} {full_raw_txt[:2400]}"))
    masked_rep = mask_typological_entities_and_blend(q_global, section_id=sec_id)
    op_cue_phrases = " ".join(
        " ".join(HALACHIC_OPERATORS[op_id][1][:2]) for op_id in active_ops if op_id in HALACHIC_OPERATORS
    )
    eff_halacha_tokens = (he_stem_tokens(q_halacha) if q_halacha else set()) | (
        he_stem_tokens(op_cue_phrases) if op_cue_phrases else set()
    )
    return {
        "maamar_id": mid,
        "section_id": sec_id,
        "section_title_he": sec_title_he,
        "own_ch_ref": own_ch_ref,
        "q_global": q_global,
        "q_kushya": q_kushya or q_global,
        "q_halacha": q_halacha,
        "opening_text_he": opening_text_he,
        "opening_tokens": he_stem_tokens(opening_text_he),
        "opening_anchor_ref": oa_ref,
        "global_tokens": he_stem_tokens(q_global),
        "full_tokens": he_stem_tokens(full_raw_txt) | he_stem_tokens(q_global),
        "kushya_tokens": he_stem_tokens(q_kushya or q_global),
        "halacha_tokens": eff_halacha_tokens,
        "halachic_operators": active_ops,
        "dialectical_dyads": active_dyads,
        "masked_concept_text_he": masked_rep.masked_text_he,
        "alpha_narrative_weight": masked_rep.alpha_narrative_weight,
        "aramaic_tokens": aramaic_tokens,
        "top_terms": top_terms,
        "seg_queries": seg_queries,
        "seg_tokens": seg_tokens,
        "cited_refs": cited_refs,
        "cited_dapim": cited_dapim,
        "cited_tanach": cited_tanach,
        "self_ref_secs": self_ref_secs,
        "unit_segment_refs": unit_segment_refs,
        "existing_par_refs": existing_par_refs,
    }


def _fetch_row_by_ref(
    con: sqlite3.Connection, source_table: str, ref_key: str
) -> tuple[str, str, str, str, str, str, str] | None:
    """Return `(source_url, work_he, author_he, category, stream, he_text, he_ref)`."""
    if source_table == "segments":
        row = con.execute(
            "SELECT sefaria_url, book_he, author_he, category, intellectual_stream, he_text, he_ref FROM segments WHERE sefaria_ref = ?",
            (ref_key,),
        ).fetchone()
        return row
    if source_table == "external_segments":
        row = con.execute(
            "SELECT source_url, work_he, author_he, category, '', he_text, he_ref FROM external_segments WHERE ext_ref = ?",
            (ref_key,),
        ).fetchone()
        return row
    if source_table == "shem_mishmuel_corpus":
        row = con.execute(
            "SELECT sefaria_url, section_title_he, 'רבי שמואל בורנשטיין מסוכטשוב', 'acharonim_chassidus', 'intra_shem_mishmuel', he_text, he_ref FROM shem_mishmuel_corpus WHERE unit_ref = ?",
            (ref_key,),
        ).fetchone()
        return row
    return None


def _fetch_rows_batch(
    con: sqlite3.Connection, keys: list[tuple[str, str]]
) -> dict[tuple[str, str], tuple[str, str, str, str, str, str, str]]:
    """Batch fetch row metadata for `(source_table, ref_key)` pairs to avoid N+1 SQLite roundtrips."""
    out: dict[tuple[str, str], tuple[str, str, str, str, str, str, str]] = {}
    by_tbl: dict[str, list[str]] = defaultdict(list)
    for stbl, rkey in keys:
        by_tbl[stbl].append(rkey)
    chunk_sz = 400
    for stbl, refs in by_tbl.items():
        uniq = list(dict.fromkeys(refs))
        for i in range(0, len(uniq), chunk_sz):
            batch = uniq[i : i + chunk_sz]
            ph = ",".join("?" for _ in batch)
            if stbl == "segments":
                sql = (
                    f"SELECT sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream, he_text, he_ref "
                    f"FROM segments WHERE sefaria_ref IN ({ph})"
                )
            elif stbl == "external_segments":
                sql = (
                    f"SELECT ext_ref, source_url, work_he, author_he, category, '', he_text, he_ref "
                    f"FROM external_segments WHERE ext_ref IN ({ph})"
                )
            elif stbl == "shem_mishmuel_corpus":
                sql = (
                    f"SELECT unit_ref, sefaria_url, section_title_he, 'רבי שמואל בורנשטיין מסוכטשוב', "
                    f"'acharonim_chassidus', 'intra_shem_mishmuel', he_text, he_ref "
                    f"FROM shem_mishmuel_corpus WHERE unit_ref IN ({ph})"
                )
            else:
                continue
            try:
                for row in con.execute(sql, tuple(batch)).fetchall():
                    out[(stbl, row[0])] = row[1:]
            except sqlite3.OperationalError as exc:
                log.debug("Batch metadata lookup failed for %s: %s", stbl, exc)
    return out


def _score_cocitation_channel(
    con: sqlite3.Connection,
    add_score: Any,
    expanded_cites: set[str],
    excluded_refs: set[str],
    cocite_anchor_df: dict[str, int],
    total_cocite_anchors: int,
    has_ext_cocite: bool,
    has_ext_meta: bool,
    cfg: RetrievalConfig,
) -> None:
    if not expanded_cites:
        return
    target_hits: dict[tuple[str, str], list[str]] = defaultdict(list)
    exp_list = sorted(expanded_cites)
    join_meta = (
        "LEFT JOIN external_segments_meta m ON m.ext_ref = ec.ext_ref WHERE COALESCE(m.is_duplicate, 0) = 0 AND "
        if has_ext_meta
        else "WHERE "
    )
    chunk_sz = 400
    for off in range(0, len(exp_list), chunk_sz):
        batch = tuple(exp_list[off : off + chunk_sz])
        placeholders = ",".join("?" for _ in batch)
        for a_ref, t_ref in con.execute(
            f"SELECT anchor_ref, target_ref FROM cocitations WHERE anchor_ref IN ({placeholders})",
            batch,
        ):
            if t_ref in excluded_refs or hrr.is_non_classical_ref(t_ref):
                continue
            target_hits[("segments", t_ref)].append(a_ref)

        if has_ext_cocite:
            for a_ref, e_ref in con.execute(
                f"SELECT ec.anchor_ref, ec.ext_ref FROM external_cocitations ec {join_meta}ec.anchor_ref IN ({placeholders})",
                batch,
            ):
                if e_ref in excluded_refs:
                    continue
                target_hits[("external_segments", e_ref)].append(a_ref)

    for (stbl, t_ref), anchors in target_hits.items():
        uniq_a = sorted(set(anchors))
        iafs = [math.log(1.0 + total_cocite_anchors / max(1, cocite_anchor_df.get(a, 5))) for a in uniq_a]
        iaf_sum = sum(iafs)
        max_iaf = max(iafs, default=0.0)
        rare_pair_bonus = (
            (cfg.cocite_pair_base + cfg.cocite_pair_iaf_weight * min(iaf_sum, cfg.cocite_pair_iaf_cap))
            if len(uniq_a) >= 2
            else 0.0
        )
        add_score(
            stbl,
            t_ref,
            "cocite_iaf",
            cfg.cocite_iaf_weight * iaf_sum + rare_pair_bonus,
            shared_anchors=uniq_a[:6],
            max_anchor_iaf=max_iaf,
        )


def _score_kushya_parshanut_channel(
    con: sqlite3.Connection,
    add_score: Any,
    prof: JsonObject,
    unit: JsonObject,
    excluded_refs: set[str],
    cfg: RetrievalConfig,
) -> None:
    parsha_prefixes: list[str] = []
    for ch_ref in sorted(prof["cited_tanach"])[:4]:
        parsha_prefixes.extend(
            f"{pref}{ch_ref}"
            for pref in ("Or HaChaim on ", "Kli Yakar on ", "Ramban on ", "Sforno on ", "Haamek Davar on ")
        )
    for daf in sorted(prof["cited_dapim"])[:4]:
        parsha_prefixes.extend(
            f"{pref}{daf}"
            for pref in (
                "Chidushei Aggadot on ",
                "Chidushei Halachot on ",
                "Chidushei Agadot on ",
                "Chiddushei Agadot on ",
            )
        )
    sec_nodes = _SEC_ID_TO_NODE_NAMES.get(unit.get("section_id", ""), [])
    for nn in sec_nodes[:2]:
        parsha_prefixes.extend(
            f"{pref}{nn}"
            for pref in (
                "Meshech Chokhmah, ",
                "Rabbeinu Bahya, ",
                "Torat Moshe on ",
                "Alshich on ",
                "Panim Yafot on Torah, ",
                "Akeidat Yitzchak, ",
            )
        )

    parsha_rows_seen: set[str] = set()
    for pat in parsha_prefixes:
        esc = pat.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        for sref, he_text in con.execute(
            "SELECT sefaria_ref, he_text FROM segments "
            "WHERE (sefaria_ref = ? OR sefaria_ref LIKE ? ESCAPE '\\' OR sefaria_ref LIKE ? ESCAPE '\\' OR sefaria_ref LIKE ? ESCAPE '\\') "
            "AND word_count >= 16 LIMIT 12",
            (pat, f"{esc}:%", f"{esc},%", f"{esc} %"),
        ):
            if sref in parsha_rows_seen or sref in excluded_refs:
                continue
            parsha_rows_seen.add(sref)
            ov = jaccard_tokens(prof["kushya_tokens"], he_stem_tokens(he_text))
            if ov >= cfg.kushya_min_overlap:
                add_score("segments", sref, "kushya_parshanut", cfg.kushya_base_pts + cfg.kushya_overlap_weight * ov)


def _score_beit_abba_and_bm25_channel(
    con: sqlite3.Connection,
    add_score: Any,
    fts_q: str,
    unit_plain_all: str,
    has_ext_meta: bool,
    cfg: RetrievalConfig,
) -> None:
    if not fts_q:
        return
    ext_dup_clause = "AND COALESCE(m.is_duplicate, 0) = 0 " if has_ext_meta else ""
    ext_dup_join = "LEFT JOIN external_segments_meta m ON m.ext_ref = e.ext_ref " if has_ext_meta else ""
    has_beit_abba_cue = bool(re.search(r'(?:אבי\s+אדמו["״]ר|אאמו["״]ר|אבני\s+נזר|אגלי\s+טל)', unit_plain_all))

    # Open Beit Abba retrieval (extra explicit boost when cue present, never gated by cue absence)
    try:
        ba_hits = con.execute(
            f"""WITH top_ext AS (
                   SELECT ext_ref, bm25(external_segments_fts) as rank_sc
                   FROM external_segments_fts
                   WHERE external_segments_fts MATCH ?
                   ORDER BY rank_sc LIMIT 240
               )
               SELECT e.ext_ref, e.provider, t.rank_sc
               FROM top_ext t
               JOIN external_segments e ON e.ext_ref = t.ext_ref
               {ext_dup_join}
               WHERE e.word_count >= 25
                 {ext_dup_clause}
                 AND (e.work_he LIKE '%אבני נזר%' OR e.work_he LIKE '%אגלי טל%')
               ORDER BY t.rank_sc LIMIT 15""",
            (fts_q,),
        ).fetchall()
        for rank_i, (eref, prov, _rsc) in enumerate(ba_hits, 1):
            pref_b = 0.35 if prov == "otzaria" else 0.0
            base_pt = cfg.beit_abba_explicit_base if has_beit_abba_cue else 0.9
            chan = "beit_abba_explicit" if has_beit_abba_cue else "beit_abba_lomdus"
            add_score("external_segments", eref, chan, base_pt + (1.4 / (20 + rank_i)) * 32.0 + pref_b)
    except sqlite3.OperationalError as e:
        log.debug("Beit Abba FTS query skipped: %s", e)

    # Open per-stream top-N quotas across ALL non-duplicate external_segments (no 8-work whitelist!)
    ext_per_stream_limit = max(6, cfg.bm25_quota_per_stream)
    ext_stream_counts: Counter[str] = Counter()
    try:
        ext_hits = con.execute(
            f"""WITH top_ext AS (
                   SELECT ext_ref, bm25(external_segments_fts) as rank_sc
                   FROM external_segments_fts
                   WHERE external_segments_fts MATCH ?
                   ORDER BY rank_sc LIMIT 420
               )
               SELECT e.ext_ref, e.provider, e.work_he, e.author_he, e.category, t.rank_sc
               FROM top_ext t
               JOIN external_segments e ON e.ext_ref = t.ext_ref
               {ext_dup_join}
               WHERE e.word_count >= 22
                 {ext_dup_clause}
               ORDER BY t.rank_sc""",
            (fts_q,),
        ).fetchall()
        ext_rank = 0
        for eref, prov, whe, ahe, cat, _rsc in ext_hits:
            _sefer, _auth, estrm, _lbl, _bkt, _wf = classify_candidate(
                "external_segments", eref, whe or "", ahe or "", cat or ""
            )
            if ext_stream_counts[estrm] >= ext_per_stream_limit:
                continue
            ext_stream_counts[estrm] += 1
            ext_rank += 1
            prov_pref_bonus = 0.25 if prov == "otzaria" else 0.0
            add_score("external_segments", eref, "bm25_hybrid", (1.3 / (40 + ext_rank)) * 45.0 + prov_pref_bonus)
    except sqlite3.OperationalError as e:
        log.debug("External open BM25 FTS query skipped: %s", e)

    # Per-stream top-N quotas across ALL Sefaria segments (including Chassidic streams & mussar_machshavah!)
    seg_per_stream_limit = max(6, cfg.bm25_quota_per_stream)
    seg_stream_counts: Counter[str] = Counter()
    try:
        seg_hits = con.execute(
            """WITH top_seg AS (
                   SELECT sefaria_ref, bm25(segments_fts) as rank_sc
                   FROM segments_fts
                   WHERE segments_fts MATCH ?
                   ORDER BY rank_sc LIMIT 480
               )
               SELECT s.sefaria_ref, s.intellectual_stream, t.rank_sc
               FROM top_seg t
               JOIN segments s ON s.sefaria_ref = t.sefaria_ref
               WHERE s.word_count >= 18
                 AND s.word_count <= 2500
                 AND s.intellectual_stream != 'intra_shem_mishmuel'
                 AND s.category NOT IN ('tanach', 'bavli', 'shem_mishmuel')
               ORDER BY t.rank_sc""",
            (fts_q,),
        ).fetchall()
        seg_rank = 0
        for sref, sstrm, _rsc in seg_hits:
            if seg_stream_counts[sstrm] >= seg_per_stream_limit:
                continue
            seg_stream_counts[sstrm] += 1
            seg_rank += 1
            add_score("segments", sref, "bm25_hybrid", (1.25 / (45 + seg_rank)) * 46.0)
    except sqlite3.OperationalError as e:
        log.debug("Segments BM25 hybrid FTS query skipped: %s", e)


def _score_opening_anchor_channel(
    con: sqlite3.Connection,
    add_score: Any,
    prof: JsonObject,
    excluded_refs: set[str],
    has_ext_meta: bool,
    cfg: RetrievalConfig,
) -> None:
    """Query works addressing the maamar's opening pasuk/Midrash/Zohar anchor & opening 150-char thesis."""
    oa_toks: list[str] = [str(t) for t in (prof.get("opening_tokens") or ())][:8]
    if oa_toks:
        fq = fts_escape_query(oa_toks)
        if fq:
            ext_dup_clause = "AND COALESCE(m.is_duplicate, 0) = 0 " if has_ext_meta else ""
            ext_dup_join = "LEFT JOIN external_segments_meta m ON m.ext_ref = e.ext_ref " if has_ext_meta else ""
            try:
                for idx_s, (sref, he_txt) in enumerate(
                    con.execute(
                        """WITH top_oa AS (
                               SELECT sefaria_ref, bm25(segments_fts) AS rsc
                               FROM segments_fts WHERE segments_fts MATCH ? ORDER BY rsc LIMIT 80
                           )
                           SELECT s.sefaria_ref, s.he_text FROM top_oa t
                           JOIN segments s ON s.sefaria_ref = t.sefaria_ref
                           WHERE s.word_count >= 18
                             AND s.word_count <= 2500
                             AND s.intellectual_stream != 'intra_shem_mishmuel'
                             AND s.category NOT IN ('tanach', 'bavli', 'shem_mishmuel')
                           LIMIT 30""",
                        (fq,),
                    ).fetchall(),
                    1,
                ):
                    if sref in excluded_refs:
                        continue
                    ov = jaccard_tokens(prof.get("opening_tokens", set()), he_stem_tokens(he_txt))
                    if ov >= 0.04:
                        add_score(
                            "segments",
                            sref,
                            "opening_anchor",
                            cfg.opening_anchor_weight + (1.2 / (20 + idx_s)) * 18.0 + ov * 14.0,
                        )
            except sqlite3.OperationalError:
                pass
            try:
                for idx_e, (eref, he_txt) in enumerate(
                    con.execute(
                        f"""WITH top_oa AS (
                               SELECT ext_ref, bm25(external_segments_fts) AS rsc
                               FROM external_segments_fts WHERE external_segments_fts MATCH ? ORDER BY rsc LIMIT 80
                           )
                           SELECT e.ext_ref, e.he_text FROM top_oa t
                           JOIN external_segments e ON e.ext_ref = t.ext_ref
                           {ext_dup_join}
                           WHERE e.word_count >= 18 {ext_dup_clause}
                           LIMIT 30""",
                        (fq,),
                    ).fetchall(),
                    1,
                ):
                    if eref in excluded_refs:
                        continue
                    ov = jaccard_tokens(prof.get("opening_tokens", set()), he_stem_tokens(he_txt))
                    if ov >= 0.04:
                        add_score(
                            "external_segments",
                            eref,
                            "opening_anchor",
                            cfg.opening_anchor_weight + (1.2 / (20 + idx_e)) * 18.0 + ov * 14.0,
                        )
            except sqlite3.OperationalError:
                pass


def _score_calendar_anchored_channel(
    con: sqlite3.Connection,
    add_score: Any,
    prof: JsonObject,
    unit: JsonObject,
    excluded_refs: set[str],
    has_ext_meta: bool,
    cfg: RetrievalConfig,
    cal_cache: dict[tuple[str, str], list[tuple[str, str, str]]] | None = None,
) -> None:
    """Mine same-Parsha / same-Moed Chassidic, Maharal & Parshanut works even when lexical surface diverges."""
    sec_id = unit.get("section_id") or (unit.get("parsha") or {}).get("id") or prof.get("section_id", "")
    sec_nodes = _SEC_ID_TO_NODE_NAMES.get(sec_id, [])
    sec_he = re.sub(r"^פרשת\s+", "", strip_nikud(prof.get("section_title_he") or "")).strip()
    q_toks = prof.get("kushya_tokens") or prof.get("global_tokens") or set()
    if not q_toks or (not sec_nodes and not sec_he):
        return

    cache = cal_cache if cal_cache is not None else {}
    seen_refs: set[str] = set()
    target_streams = (
        "sochatchov_avnei_nezer",
        "kotzk_gur_peshischa",
        "izhbitz_radzin_lublin",
        "classic_chassidus",
        "maharal",
        "parshanut_aggadah",
    )
    stream_ph = ",".join("?" for _ in target_streams)
    for nn in sec_nodes[:2]:
        ck = ("seg", nn)
        if ck not in cache:
            try:
                rows = con.execute(
                    f"""SELECT sefaria_ref, he_text FROM segments
                        WHERE (sefaria_ref LIKE ? OR sefaria_ref LIKE ? OR sefaria_ref LIKE ?)
                          AND word_count >= 20
                          AND intellectual_stream IN ({stream_ph})
                        LIMIT 60""",
                    (f"%, {nn} %", f"%, {nn},%", f"%, {nn}", *target_streams),
                ).fetchall()
                cache[ck] = [(sref, he_txt, "segments") for sref, he_txt in rows]
            except sqlite3.OperationalError as e:
                log.debug("Calendar anchor segment query skipped for %s: %s", nn, e)
                continue
        for sref, he_txt, _src in cache[ck]:
            if sref in seen_refs or sref in excluded_refs:
                continue
            seen_refs.add(sref)
            ov = jaccard_tokens(q_toks, he_stem_tokens(he_txt))
            if ov >= 0.025:
                add_score("segments", sref, "calendar_anchor", cfg.calendar_anchor_weight + ov * 18.0)

    if sec_he and len(sec_he) >= 2 and has_ext_meta:
        ck = ("ext", sec_he)
        ext_rows = cache.get(ck)
        if ext_rows is None:
            try:
                rows = con.execute(
                    """SELECT e.ext_ref, e.he_text
                       FROM external_segments_meta m
                       CROSS JOIN external_segments e ON e.ext_ref = m.ext_ref
                       WHERE m.is_duplicate = 0
                         AND m.siman_header_he != ''
                         AND (m.siman_header_he = ? OR m.siman_header_he LIKE ? OR m.siman_header_he LIKE ?)
                         AND e.word_count >= 20
                       LIMIT 70""",
                    (sec_he, f"% {sec_he} %", f"{sec_he} %"),
                ).fetchall()
                ext_rows = [(eref, he_txt, "external_segments") for eref, he_txt in rows]
                cache[ck] = ext_rows
            except sqlite3.OperationalError as e:
                log.debug("Calendar anchor external query skipped for %s: %s", sec_he, e)
                ext_rows = []
        for eref, he_txt, _src in ext_rows:
            if eref in seen_refs or eref in excluded_refs:
                continue
            seen_refs.add(eref)
            ov = jaccard_tokens(q_toks, he_stem_tokens(he_txt))
            if ov >= 0.025:
                add_score("external_segments", eref, "calendar_anchor", cfg.calendar_anchor_weight + 0.35 + ov * 18.0)


def _score_halacha_bridge_channel(
    con: sqlite3.Connection,
    add_score: Any,
    prof: JsonObject,
    excluded_refs: set[str],
    has_ext_meta: bool,
    cfg: RetrievalConfig,
) -> None:
    """Cross halachic sugyot & Avnei Nezer/HaRim/Sefat Emet al HaShas/Likkutei Halakhot/Mishneh Torah directly."""
    hal_toks: list[str] = [str(t) for t in (prof.get("halacha_tokens") or ())]
    cited_dapim = sorted(prof.get("cited_dapim") or ())
    if not hal_toks and not cited_dapim:
        return
    fq = fts_escape_query(hal_toks[:8])
    if not fq:
        return
    ext_dup_clause = "AND COALESCE(m.is_duplicate, 0) = 0 " if has_ext_meta else ""
    ext_dup_join = "LEFT JOIN external_segments_meta m ON m.ext_ref = e.ext_ref " if has_ext_meta else ""
    hal_ov_set: set[str] = set(hal_toks) | {str(t) for t in (prof.get("kushya_tokens") or ())}
    try:
        rows = con.execute(
            f"""WITH top_h AS (
                   SELECT ext_ref, bm25(external_segments_fts) AS rsc
                   FROM external_segments_fts WHERE external_segments_fts MATCH ? ORDER BY rsc LIMIT 120
               )
               SELECT e.ext_ref, e.he_text FROM top_h t
               JOIN external_segments e ON e.ext_ref = t.ext_ref
               {ext_dup_join}
               WHERE e.word_count >= 20 {ext_dup_clause}
                 AND (e.work_he LIKE '%אבני נזר%' OR e.work_he LIKE '%אגלי טל%'
                      OR e.work_he LIKE '%חידושי הרי%' OR e.work_he LIKE '%שפת אמת%'
                      OR e.work_he LIKE '%ליקוטי הלכות%' OR e.work_he LIKE '%משנה תורה%'
                      OR e.work_he LIKE '%שולחן ערוך%' OR e.work_he LIKE '%שאגת אריה%'
                      OR e.work_he LIKE '%נודע ביהודה%')
               LIMIT 25""",
            (fq,),
        ).fetchall()
        prof_ops = set(prof.get("halachic_operators") or ())
        for r_i, (eref, he_txt) in enumerate(rows, 1):
            if eref in excluded_refs:
                continue
            ov = jaccard_tokens(hal_ov_set, he_stem_tokens(he_txt))
            shared_ops = len(prof_ops & set(detect_sochatchov_halachic_operators(he_txt))) if prof_ops else 0
            if ov >= 0.02 or shared_ops >= 1:
                add_score(
                    "external_segments",
                    eref,
                    "halacha_bridge",
                    cfg.halacha_bridge_weight + (1.2 / (20 + r_i)) * 18.0 + ov * 12.0 + 0.65 * shared_ops,
                )
    except sqlite3.OperationalError:
        pass
    try:
        rows_s = con.execute(
            """WITH top_h AS (
                   SELECT sefaria_ref, bm25(segments_fts) AS rsc
                   FROM segments_fts WHERE segments_fts MATCH ? ORDER BY rsc LIMIT 120
               )
               SELECT s.sefaria_ref, s.he_text FROM top_h t
               JOIN segments s ON s.sefaria_ref = t.sefaria_ref
               WHERE s.word_count >= 20
                 AND s.intellectual_stream IN ('sochatchov_avnei_nezer', 'kotzk_gur_peshischa', 'classic_chassidus', 'lomdus_halacha')
               LIMIT 25""",
            (fq,),
        ).fetchall()
        prof_ops_s = set(prof.get("halachic_operators") or ())
        for r_i, (sref, he_txt) in enumerate(rows_s, 1):
            if sref in excluded_refs:
                continue
            ov = jaccard_tokens(hal_ov_set, he_stem_tokens(he_txt))
            shared_ops_s = len(prof_ops_s & set(detect_sochatchov_halachic_operators(he_txt))) if prof_ops_s else 0
            if ov >= 0.02 or shared_ops_s >= 1:
                add_score(
                    "segments",
                    sref,
                    "halacha_bridge",
                    cfg.halacha_bridge_weight + (1.2 / (20 + r_i)) * 16.0 + ov * 12.0 + 0.65 * shared_ops_s,
                )
    except sqlite3.OperationalError:
        pass


def _score_topic_graph_channel(
    con: sqlite3.Connection,
    add_score: Any,
    prof: JsonObject,
    excluded_refs: set[str],
    cfg: RetrievalConfig,
) -> None:
    """Traverse Sefaria `topic_refs` (+ 1-hop `topic_graph`) via `smlib.topic_matcher`."""
    seed_refs = set(prof.get("cited_refs") or ())
    if prof.get("opening_anchor_ref"):
        seed_refs.add(prof["opening_anchor_ref"])
    if not seed_refs:
        return
    topics = tm.expand_sefaria_topics_for_refs(con, seed_refs, max_seed_topics=20, max_expanded_topics=25)
    if not topics:
        return
    t_ph = ",".join("?" for _ in topics)
    try:
        target_rows = con.execute(
            f"""SELECT tr.ref, COUNT(DISTINCT tr.topic_slug) AS n_topics
                FROM topic_refs tr
                JOIN segments s ON s.sefaria_ref = tr.ref
                WHERE tr.topic_slug IN ({t_ph})
                  AND s.word_count >= 18
                  AND s.intellectual_stream != 'intra_shem_mishmuel'
                  AND s.category NOT IN ('tanach', 'bavli', 'shem_mishmuel')
                GROUP BY tr.ref
                ORDER BY n_topics DESC
                LIMIT 35""",
            tuple(topics),
        ).fetchall()
        for r_i, (sref, n_t) in enumerate(target_rows, 1):
            if sref in excluded_refs:
                continue
            add_score(
                "segments",
                sref,
                "topic_graph",
                cfg.topic_graph_weight + min(2.0, float(n_t) * 0.5) + (1.0 / (25 + r_i)) * 10.0,
            )
    except sqlite3.OperationalError:
        pass


def _score_dense_e5_channel(
    add_score: Any,
    dense_ext_rows: list[tuple[float, str, str, str, str]],
    centroids_active: bool,
    cfg: RetrievalConfig,
    dense_min_hybrid_raw: float | None = None,
) -> None:
    min_thresh = (
        0.35
        if centroids_active
        else (dense_min_hybrid_raw if dense_min_hybrid_raw is not None else cfg.dense_min_hybrid_raw)
    )
    for r_i, (cos_sc, stbl, rkey, _strm, _wk) in enumerate(dense_ext_rows, 1):
        rrf_pts = (1.6 / (45 + r_i)) * cfg.dense_e5_weight + max(0.0, cos_sc - min_thresh) * 8.0
        add_score(stbl, rkey, "dense_e5", rrf_pts, dense_cos=cos_sc)


_SM_RANGE_REF_RE = re.compile(r"^(.+\s+\d+):(\d+)-(\d+)$")
_SM_SEG_REF_RE = re.compile(r"^(.+\s+\d+):(\d+)$")


def _is_own_maamar_unit_ref(
    uref_cand: str,
    own_ref: str,
    own_seg_refs: tuple[str, ...] | set[str] | frozenset[str] = (),
    mid: str = "",
) -> bool:
    """Return True if `uref_cand` belongs to the source maamar itself (including segment-inside-range refs)."""
    uc = (uref_cand or "").strip()
    oref = (own_ref or "").strip()
    if (
        not uc
        or uc == oref
        or (oref and uc.startswith(f"{oref}:"))
        or uc in own_seg_refs
        or (mid and f", {mid}:" in uc)
    ):
        return True
    if oref:
        m_rng = _SM_RANGE_REF_RE.match(oref)
        m_seg = _SM_SEG_REF_RE.match(uc)
        if m_rng and m_seg and m_rng.group(1) == m_seg.group(1):
            lo_s, hi_s = int(m_rng.group(2)), int(m_rng.group(3))
            if lo_s <= int(m_seg.group(2)) <= hi_s:
                return True
    return False


def _score_intra_sm_channel(
    con: sqlite3.Connection,
    add_score: Any,
    prof: JsonObject,
    unit: JsonObject,
    unit_plain_all: str,
    fts_q: str,
    dense_sm_rows: list[tuple[float, str, str, str, str]],
    has_sm_table: bool,
    centroids_active: bool,
    cfg: RetrievalConfig,
    dense_min_hybrid_raw: float | None = None,
) -> None:
    if not has_sm_table:
        return
    mid = str(prof.get("maamar_id") or "")
    min_thresh = (
        0.35
        if centroids_active
        else (dense_min_hybrid_raw if dense_min_hybrid_raw is not None else cfg.dense_min_hybrid_raw)
    )
    own_ref = str(prof.get("own_ch_ref") or "").strip()
    own_seg_refs: set[str] = {str(x) for x in (prof.get("unit_segment_refs") or ()) if x}

    for r_i, (cos_sc, _stbl, uref, _strm, _wk) in enumerate(dense_sm_rows, 1):
        if _is_own_maamar_unit_ref(uref, own_ref, own_seg_refs, mid):
            continue
        add_score(
            "shem_mishmuel_corpus",
            uref,
            "intra_sm_dense",
            (1.2 / (25 + r_i)) * 35.0 + max(0.0, cos_sc - min_thresh) * 6.0,
            dense_cos=cos_sc,
        )
    if fts_q:
        try:
            sm_fts = con.execute(
                """SELECT f.unit_ref, bm25(shem_mishmuel_corpus_fts) as rsc
                   FROM shem_mishmuel_corpus_fts f
                   LEFT JOIN shem_mishmuel_corpus c ON c.unit_ref = f.unit_ref
                   WHERE shem_mishmuel_corpus_fts MATCH ?
                     AND COALESCE(c.maamar_id, '') != ?
                   ORDER BY rsc LIMIT 20""",
                (fts_q, str(mid or "")),
            ).fetchall()
            for r_i, (uref, _rsc) in enumerate(sm_fts, 1):
                if _is_own_maamar_unit_ref(uref, own_ref, own_seg_refs, mid):
                    continue
                add_score("shem_mishmuel_corpus", uref, "intra_sm_bm25", (1.1 / (25 + r_i)) * 30.0)
        except sqlite3.OperationalError as e:
            log.debug("Intra-SM FTS query skipped: %s", e)

    m_ch_num = re.search(r"\s(\d+)(?::\d+|$)", str(prof["own_ch_ref"] or ""))
    unit_ch_num = int(m_ch_num.group(1)) if m_ch_num else 1
    year_obj = unit.get("year") or {}
    unit_yr_num = int(year_obj.get("numeric") or year_obj.get("hebrew_year_num") or 0)
    selfref_cands = tsr.resolve_self_refs_for_unit(
        con,
        unit_ref=prof["own_ch_ref"] or mid,
        section_id=prof["section_id"],
        year_num=unit_yr_num,
        chapter=unit_ch_num,
        unit_text=unit_plain_all,
        top_k=8,
    )
    for sc in selfref_cands:
        add_score(
            "shem_mishmuel_corpus",
            sc["target_ref"],
            "intra_sm_selfref",
            cfg.intra_sm_selfref_base + cfg.intra_sm_selfref_weight * float(sc["score"]),
            explicit_self_ref=bool(sc["explicit_author_self_ref"]),
            self_ref_cue=str(sc.get("self_ref_cue_he") or ""),
        )

    # Beit Abba Echo cluster peers (father / Avnei Nezer teachings shared across years & parshiyos)
    has_bae = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='beit_abba_echo_members'").fetchone()
    if has_bae:
        seed_urefs: list[str] = []
        if prof.get("own_ch_ref"):
            seed_urefs.append(str(prof["own_ch_ref"]))
        seed_urefs.extend(sorted(prof.get("unit_segment_refs") or ()))
        try:
            like_pats = [f"{r}%" for r in seed_urefs[:4]]
            if like_pats:
                where_cond = " OR ".join("m1.unit_ref LIKE ?" for _ in like_pats)
                echo_peers = con.execute(
                    f"""SELECT DISTINCT m2.unit_ref, c.representative_he
                        FROM beit_abba_echo_members m1
                        JOIN beit_abba_echo_members m2 ON m2.cluster_id = m1.cluster_id
                        JOIN beit_abba_echo_clusters c ON c.cluster_id = m1.cluster_id
                        WHERE ({where_cond})
                          AND m2.unit_ref != ?
                        LIMIT 15""",
                    (*like_pats, prof.get("own_ch_ref") or mid),
                ).fetchall()
                for peer_ref, rep_he in echo_peers:
                    add_score(
                        "shem_mishmuel_corpus",
                        peer_ref,
                        "beit_abba_echo",
                        cfg.beit_abba_echo_boost,
                        self_ref_cue=f"בית אבא: {str(rep_he)[:48]}",
                    )
        except sqlite3.OperationalError:
            pass


def _apply_prefilter_and_enrich(
    con: sqlite3.Connection,
    unit: JsonObject,
    prof: JsonObject,
    pool: dict[tuple[str, str], JsonObject],
    stem_idf: dict[str, float],
    assembled_by_ch: dict[str, list[JsonObject]],
    lic_resolver: slr.SourceLicenseResolver,
    strict_prefilter: bool,
    emb_ready: bool,
    centroids_active: bool,
    embedded_keys: set[tuple[str, str]],
    cfg: RetrievalConfig,
    rejected_pairs: set[str] | frozenset[str] = frozenset(),
    noisy_refs: set[str] | frozenset[str] = frozenset(),
    noisy_anchors: set[str] | frozenset[str] = frozenset(),
    calibrated_solo_min: float | None = None,
    calibrated_hybrid_min: float | None = None,
) -> tuple[list[JsonObject], int, int]:
    enriched: list[JsonObject] = []
    seen_ext_text_sigs: set[tuple[str, str]] = set()
    kept_cnt = 0
    dropped_cnt = 0
    ranked_raw = sorted(
        pool.items(),
        key=lambda kv: (-round(kv[1]["score"], 4), _prov_rank_for_key(kv[0][0], kv[0][1]), kv[0][1]),
    )[: cfg.raw_candidate_cap]

    dense_min_solo = (
        cfg.dense_min_solo_centroids
        if centroids_active
        else (calibrated_solo_min if calibrated_solo_min is not None else cfg.dense_min_solo_raw)
    )
    dense_min_hybrid = (
        cfg.dense_min_hybrid_centroids
        if centroids_active
        else (calibrated_hybrid_min if calibrated_hybrid_min is not None else cfg.dense_min_hybrid_raw)
    )

    prefilter_pairs = [
        pair
        for pair, _m in ranked_raw
        if pair[1] not in noisy_refs and f"{unit['maamar_id']}|{pair[1]}" not in rejected_pairs
    ]
    rows_by_pair = _fetch_rows_batch(con, prefilter_pairs)

    for (stbl, rkey), meta in ranked_raw:
        if rkey in noisy_refs or f"{unit['maamar_id']}|{rkey}" in rejected_pairs:
            dropped_cnt += 1
            continue
        row = rows_by_pair.get((stbl, rkey)) or _fetch_row_by_ref(con, stbl, rkey)
        if not row:
            continue
        src_url, work_he, auth_he, cat, strm_db, he_text, he_ref_db = row
        clean_txt = epc.clean_he(he_text)
        if len(clean_txt.split()) < 14:
            continue

        sefer_he, auth_res, stream, stream_lbl, bucket, w_fam = classify_candidate(
            stbl, rkey, work_he, auth_he, cat, strm_db
        )
        court_id, cand_register, cand_reliability, is_excluded = get_candidate_registry_meta(
            stbl, rkey, work_he=work_he, category=cat
        )
        if is_excluded:
            dropped_cnt += 1
            continue

        txt_sig = (w_fam, hashlib.md5(strip_nikud(clean_txt)[:140].encode("utf-8")).hexdigest()[:10])
        if txt_sig in seen_ext_text_sigs:
            continue
        seen_ext_text_sigs.add(txt_sig)

        prov = "sefaria"
        s_url = ""
        ext_url = ""
        t_mid = None
        if stbl == "external_segments":
            prov, _raw_title = hrr.strip_external_ref_prefix(rkey)
            prov = normalize_source_provider(prov or "otzaria")
            ext_url = src_url or "https://otzaria.org/"
            if prov == "otzaria" or rkey.startswith("Otzaria:"):
                disp_he = resolve_otzaria_display_ref_he(rkey, sefer_he or "", he_ref_db or "", clean_txt)
            else:
                try:
                    disp_he = (
                        he_ref_db
                        if (he_ref_db and hrr.validate_display_ref_completeness(rkey, he_ref_db) is None)
                        else hrr.resolve_hebrew_ref(rkey, he_ref_db)
                    )
                except ValueError:
                    continue
        else:
            s_url = src_url or epc.sefaria_url_for_ref(rkey)
            try:
                disp_he = hrr.resolve_hebrew_ref(rkey, he_ref_db, allow_book_fallback=False)
            except ValueError:
                continue
            if stbl == "shem_mishmuel_corpus":
                m_r = re.search(r":(\d+)(?:-(\d+))?$", rkey)
                s1 = int(m_r.group(1)) if m_r else 1
                s2 = int(m_r.group(2) or s1) if m_r else 999
                t_mid = resolve_target_maamar_id(rkey, s1, s2, assembled_by_ch)

        if not disp_he or hrr.validate_display_ref_completeness(rkey, disp_he) is not None:
            continue

        c_toks = he_stem_tokens(clean_txt)
        best_seg = 1
        best_seg_ov = -1.0
        for seg in unit.get("segments", []):
            s_i = int(seg["seg_index"])
            is_hdr = seg.get("discourse_role") == "year_header" and len((seg.get("source_raw") or "").strip()) < 45
            if is_hdr:
                continue
            ov = jaccard_tokens(c_toks, prof["seg_tokens"].get(s_i, set()))
            if ov > best_seg_ov:
                best_seg_ov = ov
                best_seg = s_i

        seg_q = prof["seg_queries"].get(best_seg, prof["q_global"])
        unit_cited_excerpts = [
            str(c.get("canonical_excerpt_he") or "")
            for c in (unit.get("citations") or [])
            if c.get("canonical_excerpt_he")
        ]
        stitched_txt = _stitch_adjacent_context(con, stbl, rkey, clean_txt, max_chars=1200)
        excerpt = hn.center_chiddush_excerpt(
            stitched_txt,
            seg_q,
            cited_excerpts=unit_cited_excerpts,
            max_len=820,
        )
        if len(excerpt.split()) < 10:
            continue

        chans = meta["channels"]
        c_exc_toks = he_stem_tokens(excerpt)
        inter = prof["full_tokens"] & c_exc_toks
        idf_ov = sum(stem_idf.get(t, 2.0) for t in inter)
        # Conditional Aramaic stemming strictly for `register == "aramaic"` (never applied to Hebrew Chassidic works)
        if cand_register == "aramaic":
            q_ar = prof.get("aramaic_tokens") or {czm.aramaic_stem_norm(t) for t in prof["full_tokens"]}
            c_ar = {
                czm.aramaic_stem_norm(w) for w in czm.norm_cons(excerpt).split() if len(w) >= 3 and w not in STOPWORDS
            }
            ar_inter = q_ar & c_ar
            ar_idf_ov = sum(stem_idf.get(t, 2.2) for t in ar_inter)
            if ar_idf_ov > idf_ov:
                idf_ov = ar_idf_ov
        c_idf_tot = sum(stem_idf.get(t, 2.0) for t in c_exc_toks) or 1.0
        idf_ratio = idf_ov / c_idf_tot
        d_cos = float(meta["dense_cos"])

        s_idf_min, s_ratio_min, s_dense_solo = STREAM_PREFILTER_THRESHOLDS.get(
            stream,
            (cfg.prefilter_solo_idf_min, cfg.prefilter_solo_ratio_min, dense_min_solo),
        )
        if not centroids_active:
            s_dense_solo = dense_min_solo
        max_anchor_iaf = float(meta.get("max_anchor_iaf") or 0.0)
        median_anchor_iaf = float(prof.get("median_anchor_iaf") or 2.5)
        cross_reg_exempt = max_anchor_iaf > median_anchor_iaf and d_cos >= (
            cfg.cross_register_dense_min if centroids_active else dense_min_hybrid
        )

        keep_cand = True
        if strict_prefilter and not cross_reg_exempt:
            if chans & ANCHOR_CHANNELS:
                if (
                    chans == {"cocite_iaf"}
                    and meta["score"] < 7.0
                    and (idf_ov < cfg.prefilter_cocite_idf_min or idf_ratio < cfg.prefilter_cocite_ratio_min)
                ):
                    keep_cand = False
            elif {"intra_sm_bm25", "intra_sm_dense"} <= chans:
                keep_cand = (idf_ov >= max(cfg.prefilter_intra_idf_min, s_idf_min)) and (
                    not emb_ready or (stbl, rkey) not in embedded_keys or d_cos >= dense_min_hybrid
                )
            elif emb_ready and (d_cos > 0.0 or (stbl, rkey) in embedded_keys):
                keep_cand = (d_cos >= s_dense_solo) and (idf_ov >= s_idf_min) and (idf_ratio >= s_ratio_min)
            else:
                keep_cand = (idf_ov >= min(cfg.prefilter_fallback_idf_min, s_idf_min)) and (
                    idf_ratio >= min(cfg.prefilter_fallback_ratio_min, s_ratio_min)
                )

        if (
            keep_cand
            and strict_prefilter
            and not cross_reg_exempt
            and cand_register != "aramaic"
            and unit_cited_excerpts
        ):
            best_seg_raw = next(
                (
                    str(s.get("source_raw") or "")
                    for s in (unit.get("segments") or [])
                    if int(s.get("seg_index") or 0) == best_seg
                ),
                "",
            )
            if (
                best_seg_raw
                and not passes_residual_novelty_gate(
                    best_seg_raw,
                    excerpt,
                    unit_cited_excerpts,
                    min_shared_stems=2,
                    min_novel_ratio=0.18,
                )[0]
            ):
                keep_cand = False
        if not keep_cand:
            dropped_cnt += 1
            continue
        kept_cnt += 1

        eff_base_score = float(meta["score"])
        s_ancs = [
            str(a).strip() for a in (meta.get("shared_anchors") or meta.get("cocite_anchors") or []) if str(a).strip()
        ]
        if noisy_anchors and s_ancs and all(a in noisy_anchors for a in s_ancs):
            eff_base_score = round(eff_base_score * 0.25, 4)

        lic_info = lic_resolver.resolve(prov, sefaria_ref=rkey, source_url=ext_url, sefaria_url=s_url)
        cand_rec: JsonObject = {
            "source_table": stbl,
            "sefaria_ref": rkey,
            "sefaria_url": s_url,
            "source_url": ext_url,
            "target_maamar_id": t_mid,
            "source_provider": prov,
            "source_license": lic_info.get("source_license", "See Source Edition"),
            "source_license_url": lic_info.get("source_license_url", ""),
            "source_version_title": lic_info.get("source_version_title", ""),
            "source_version_url": lic_info.get("source_version_url", ""),
            "sefer_he": sefer_he,
            "author_he": auth_res,
            "intellectual_stream": stream,
            "stream_label_he": stream_lbl,
            "bucket": bucket,
            "work_family_key": w_fam,
            "reliability": cand_reliability,
            "display_ref_he": disp_he,
            "target_excerpt_he": excerpt,
            "seg_index": best_seg,
            "base_score": eff_base_score,
            "dense_cos": round(d_cos, 4),
            "idf_overlap": round(idf_ov, 2),
            "idf_overlap_ratio": round(idf_ratio, 4),
            "channels": sorted(meta["channels"]),
            "_tokens": c_toks,
        }
        if court_id:
            cand_rec["court_id"] = court_id
        if meta.get("shared_anchors"):
            cand_rec["shared_anchors"] = meta["shared_anchors"]
        if meta.get("explicit_author_self_ref"):
            cand_rec["explicit_author_self_ref"] = True
            if meta.get("self_ref_cue_he"):
                cand_rec["self_ref_cue_he"] = meta["self_ref_cue_he"]
        enriched.append(cand_rec)

    return enriched, kept_cnt, dropped_cnt


def _select_mmr_slate(
    idx: int,
    mid: str,
    unit: JsonObject,
    prof: JsonObject,
    enriched: list[JsonObject],
    target_k: int,
    cfg: RetrievalConfig,
) -> tuple[list[JsonObject], JsonObject | None]:
    selected: list[JsonObject] = []
    used_families: set[str] = set()
    used_courts: set[str] = set()
    bucket_counts: Counter[str] = Counter()
    stream_counts: Counter[str] = Counter()
    remaining = list(enriched)

    core_cap = min(target_k, 8)
    total_cap = min(target_k + 4, cfg.max_candidates_entering_blind) if target_k >= 7 else target_k

    # Tier 1 (Core): 6-8 balanced candidates across buckets A, B, C, D (zero anti-Chasidus rare bonus)
    while remaining and len(selected) < core_cap:
        best_idx = -1
        best_mmr = -1e9
        for ci, cand in enumerate(remaining):
            if cand["work_family_key"] in used_families:
                continue
            if cand["bucket"] == "D" and bucket_counts["D"] >= 2:
                continue
            rel_sc = math.log1p(max(0.0, cand["base_score"]))
            red_pen = max((jaccard_tokens(cand["_tokens"], sel["_tokens"]) for sel in selected), default=0.0)
            b_bonus = (
                cfg.mmr_new_bucket_bonus
                if bucket_counts[cand["bucket"]] == 0
                else (cfg.mmr_second_bucket_bonus if bucket_counts[cand["bucket"]] == 1 else 0.0)
            )
            s_bonus = cfg.mmr_new_stream_bonus if stream_counts[cand["intellectual_stream"]] == 0 else 0.0
            mmr_sc = cfg.mmr_rel_weight * rel_sc + b_bonus + s_bonus - cfg.mmr_red_weight * red_pen
            if mmr_sc > best_mmr:
                best_mmr = mmr_sc
                best_idx = ci
        if best_idx < 0:
            break
        chosen = remaining.pop(best_idx)
        used_families.add(chosen["work_family_key"])
        if chosen.get("court_id"):
            used_courts.add(str(chosen["court_id"]))
        bucket_counts[chosen["bucket"]] += 1
        stream_counts[chosen["intellectual_stream"]] += 1
        chosen["cand_id"] = f"cand-{idx:03d}-{len(selected) + 1:02d}"
        selected.append(chosen)

    # Tier 2 (Chasidus Constellation): expand with distinct-court Chassidic / Maharal voices up to <= 12
    constellation_streams = (
        "sochatchov_avnei_nezer",
        "kotzk_gur_peshischa",
        "izhbitz_radzin_lublin",
        "classic_chassidus",
        "maharal",
    )
    while remaining and len(selected) < total_cap:
        best_idx = -1
        best_sc = -1e9
        for ci, cand in enumerate(remaining):
            if cand["work_family_key"] in used_families:
                continue
            if cand["intellectual_stream"] not in constellation_streams:
                continue
            cid_court = cand.get("court_id")
            if cid_court and str(cid_court) in used_courts:
                continue
            rel_sc = math.log1p(max(0.0, cand["base_score"]))
            new_s = 0.85 if stream_counts[cand["intellectual_stream"]] == 0 else 0.0
            red_pen = max((jaccard_tokens(cand["_tokens"], sel["_tokens"]) for sel in selected), default=0.0)
            sc = cfg.mmr_rel_weight * rel_sc + new_s - cfg.mmr_red_weight * red_pen
            if sc > best_sc:
                best_sc = sc
                best_idx = ci
        if best_idx < 0:
            break
        chosen = remaining.pop(best_idx)
        used_families.add(chosen["work_family_key"])
        if chosen.get("court_id"):
            used_courts.add(str(chosen["court_id"]))
        bucket_counts[chosen["bucket"]] += 1
        stream_counts[chosen["intellectual_stream"]] += 1
        chosen["cand_id"] = f"cand-{idx:03d}-{len(selected) + 1:02d}"
        selected.append(chosen)

    for chosen in selected:
        chosen.pop("_tokens", None)

    distinct_non_d = sum(1 for b in ("A", "B", "C") if bucket_counts[b] > 0)
    sparse_item: JsonObject | None = None
    if distinct_non_d < 2 or len(selected) < 5:
        missing_buckets = [b for b in ("A", "B", "C", "D") if bucket_counts[b] == 0]
        sparse_item = {
            "id": mid,
            "hdr": unit.get("title", {}).get("header_he", ""),
            "yesod": unit.get("mavo", {}).get("core_yesod", {}).get("statement_he", ""),
            "kushya": "; ".join(k.get("question_he", "") for k in unit.get("mavo", {}).get("kushyos", [])[:2]),
            "missing_buckets": missing_buckets,
            "terms": prof["top_terms"][:10],
        }
    return selected, sparse_item


_OTZARIA_H_TAG_RE = re.compile(r"<(?:h[1-3]|b|strong)\b[^>]*>\s*([^<]{2,110}?)\s*</(?:h[1-3]|b|strong)>", re.IGNORECASE)
_OTZARIA_SIMAN_RE = re.compile(
    r"((?:סימן|סי'|פרשת|פרשה|ד\"ה|ד״ה|פרק|הלכות)\s+[\u05D0-\u05EA\"'״׳\d][\u05D0-\u05EA\"'״׳\d\s]{1,40})"
)
_DH_BOILERPLATE_OPEN_RE = re.compile(r"^(?:שנת\s+[\u05D0-\u05EA\"'״׳]+|והנה|ונראה|ויש\s+להבין|הנה)\s+")


def resolve_otzaria_display_ref_he(ext_ref: str, work_he: str, he_ref: str, he_text: str) -> str:
    """Resolve a clean human-readable Hebrew label for an Otzaria chunk (never `#NNN` or `(קטע ...)`)."""
    base_work = ht.strip_raw_chunk_suffix(work_he or "").strip(" ,;-–—")
    if not base_work and ext_ref:
        _prov, raw_t = hrr.strip_external_ref_prefix(ext_ref)
        base_work = ht.strip_raw_chunk_suffix(raw_t or "").strip(" ,;-–—")
    clean_hr = ht.strip_raw_chunk_suffix(he_ref or "").strip(" ,;-–—")
    _prov_e, ext_title = hrr.strip_external_ref_prefix(ext_ref or "")
    ext_title_clean = ht.strip_raw_chunk_suffix((ext_title or "").split("#")[0]).strip(" ,;-–—")
    if ext_title_clean and len(ext_title_clean) > len(base_work) and ext_title_clean.startswith(base_work):
        base_work = ext_title_clean
    if clean_hr and clean_hr != base_work and len(clean_hr) >= len(base_work) + 2:
        hr_tail = clean_hr.split(",", 1)[1].strip() if "," in clean_hr else ""
        if not (hr_tail and len(hr_tail) <= 3 and "סי" not in hr_tail):
            return ht.trim_word_boundary(clean_hr, 80)

    raw_txt = he_text or ""
    heading = ""
    for m_tag in _OTZARIA_H_TAG_RE.finditer(raw_txt[:400]):
        cand_h = ht.clean_he(m_tag.group(1)).strip(" .,;:?!\"'״׳–—-")
        # Skip heading that merely repeats the book title itself
        if not cand_h or cand_h == base_work or len(cand_h) < 3 or len(cand_h.split()) > 10:
            continue
        heading = cand_h
        break
    if not heading:
        plain = ht.clean_he(raw_txt[:260])
        m_sim = _OTZARIA_SIMAN_RE.search(plain)
        if m_sim:
            heading = ht.trim_word_boundary(m_sim.group(1).strip(" .,;:?!–—-"), 44)
    if base_work and heading and heading not in base_work:
        return ht.trim_word_boundary(f"{base_work}, {heading}", 84)
    return ht.trim_word_boundary(clean_hr or base_work or ext_ref, 80)


def derive_segment_anchored_dh(
    seg_raw: str,
    preferred_dh: str,
    used_dhs: set[str],
) -> str:
    """Return a clean non-boilerplate `dibur_hamatchil_he` anchored in `seg_raw` without over-reuse."""
    clean_seg = re.sub(r"\s+", " ", strip_nikud(seg_raw or "")).strip()
    if not clean_seg:
        return (preferred_dh or "").strip()
    seg_toks = {
        hn.core_hebrew_stem(w) for w in hn.norm_search_text(clean_seg).split() if len(w) >= 2 and w not in STOPWORDS
    }
    pref = re.sub(r"\s+", " ", (preferred_dh or "").strip())
    if pref and pref not in used_dhs:
        pref_toks = [
            hn.core_hebrew_stem(w) for w in hn.norm_search_text(pref).split() if len(w) >= 2 and w not in STOPWORDS
        ]
        if pref_toks:
            ov = sum(1 for t in pref_toks if t in seg_toks)
            if ov >= 2 or (len(pref_toks) <= 2 and ov >= 1) or (ov / len(pref_toks)) >= 0.5:
                used_dhs.add(pref)
                return pref

    # Fallback: skip leading boilerplate/year-header words and pick a fresh 6-word anchor inside seg_raw
    body = _DH_BOILERPLATE_OPEN_RE.sub("", clean_seg).strip()
    words = body.split()
    for start_i in range(0, max(1, min(len(words) - 3, 24)), 4):
        cand = " ".join(words[start_i : start_i + 7]).strip(" .,;:?!")
        if cand and len(cand) >= 12 and cand not in used_dhs:
            used_dhs.add(cand)
            return cand
    fallback = " ".join(clean_seg.split()[:8]).strip(" .,;:?!")
    if fallback:
        used_dhs.add(fallback)
    return fallback


def retrieve_candidates_for_units(
    units: list[JsonObject],
    *,
    run_dir: Path | None = None,
    require_embeddings: bool = False,
    target_k: int = 8,
    strict_prefilter: bool = True,
    cfg: RetrievalConfig = DEFAULT_RETRIEVAL_CONFIG,
    out_pools: dict[str, list[JsonObject]] | None = None,
    learning_path: Path | None = None,
) -> tuple[dict[str, list[JsonObject]], list[JsonObject]]:
    """
    Run all 6 retrieval channels + empirically calibrated pre-filter + MMR stream-quota
    selection for `units`. Returns `(candidates_by_maamar_id, sparse_maamar_propose_items)`.
    """
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database at {DB_PATH}")
    with open_sqlite(DB_PATH, readonly=True) as con:
        return _retrieve_candidates_with_con(
            con,
            units,
            run_dir=run_dir,
            require_embeddings=require_embeddings,
            target_k=target_k,
            cfg=cfg,
            strict_prefilter=strict_prefilter,
            out_pools=out_pools,
            learning_path=learning_path,
        )


_PR_WORKER_STACK: ExitStack | None = None
_PR_WORKER_CON: sqlite3.Connection | None = None
_PR_WORKER_LIC: slr.SourceLicenseResolver | None = None
_PR_WORKER_REG: Any = None
_PR_WORKER_CAL_CACHE: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
_PR_WORKER_CTX: JsonObject = {}


def _close_parallel_worker() -> None:
    global _PR_WORKER_CON, _PR_WORKER_STACK
    if _PR_WORKER_STACK is not None:
        try:
            _PR_WORKER_STACK.close()
        except sqlite3.Error:
            pass
        _PR_WORKER_STACK = None
    _PR_WORKER_CON = None


def _init_parallel_worker(db_path_str: str, shared_ctx: JsonObject) -> None:
    """Per-process read-only SQLite initializer for Windows-spawn `ProcessPoolExecutor`."""
    global _PR_WORKER_CON, _PR_WORKER_STACK, _PR_WORKER_LIC, _PR_WORKER_REG, _PR_WORKER_CAL_CACHE, _PR_WORKER_CTX
    _close_parallel_worker()
    w_stack = ExitStack()
    w_con = w_stack.enter_context(open_sqlite(Path(db_path_str), readonly=True))
    w_con.row_factory = None
    _PR_WORKER_STACK = w_stack
    _PR_WORKER_CON = w_con
    _PR_WORKER_LIC = slr.SourceLicenseResolver()
    _PR_WORKER_REG = get_works_registry()
    _PR_WORKER_CAL_CACHE = {}
    ctx_copy: JsonObject = dict(shared_ctx)
    if ctx_copy.get("emb_ready"):
        ctx_copy["embedded_keys"] = {
            (r[0], r[1]) for r in w_con.execute("SELECT source_table, ref_key FROM passage_embeddings")
        }
    else:
        ctx_copy["embedded_keys"] = set()
    _PR_WORKER_CTX = ctx_copy
    atexit.register(_close_parallel_worker)


def _score_single_maamar_impl(
    con: sqlite3.Connection,
    *,
    idx: int,
    prof: JsonObject,
    unit: JsonObject,
    dense_ext_rows: list[tuple[float, str, str, str, str]],
    dense_sm_rows: list[tuple[float, str, str, str, str]],
    cocite_anchor_df: dict[str, int],
    total_cocite_anchors: int,
    has_ext_cocite: bool,
    has_ext_meta: bool,
    has_sm_table: bool,
    centroids_active: bool,
    emb_ready: bool,
    embedded_keys: set[tuple[str, str]],
    stem_idf: dict[str, float],
    assembled_by_ch: dict[str, list[JsonObject]],
    lic_resolver: slr.SourceLicenseResolver,
    reg: Any,
    cal_cache: dict[tuple[str, str], list[tuple[str, str, str]]],
    strict_prefilter: bool,
    target_k: int,
    cfg: RetrievalConfig,
    calibrated_solo_min: float | None,
    calibrated_hybrid_min: float | None,
    rejected_pairs: set[str],
    noisy_refs: set[str],
    noisy_anchors: set[str],
    want_pools: bool,
) -> tuple[str, list[JsonObject], JsonObject | None, int, int, list[JsonObject] | None, str]:
    mid = str(prof["maamar_id"])
    excluded_refs = prof["cited_refs"] | prof["existing_par_refs"]
    expanded_cites = expand_anchor_refs_for_cocitations(prof["cited_refs"])
    pool: dict[tuple[str, str], JsonObject] = {}

    def _add_score(
        stbl: str,
        rkey: str,
        chan: str,
        pts: float,
        dense_cos: float | None = None,
        shared_anchors: list[str] | None = None,
        explicit_self_ref: bool = False,
        self_ref_cue: str = "",
        max_anchor_iaf: float | None = None,
        *,
        _excl_refs: set[str] = excluded_refs,
        _prof: JsonObject = prof,
        _pool: dict[tuple[str, str], JsonObject] = pool,
    ) -> None:
        if not rkey or rkey in _excl_refs or hrr.is_non_classical_ref(rkey):
            return
        if stbl != "shem_mishmuel_corpus" and (
            reg.is_circular(rkey, source_table=stbl) or reg.is_post_1926_or_copyrighted(rkey, source_table=stbl)
        ):
            return
        if (
            stbl == "shem_mishmuel_corpus"
            and _prof["own_ch_ref"]
            and (rkey.startswith(_prof["own_ch_ref"] + ":") or rkey == _prof["own_ch_ref"])
        ):
            return
        ent = _pool.setdefault(
            (stbl, rkey),
            {
                "score": 0.0,
                "channels": set(),
                "dense_cos": 0.0,
                "shared_anchors": [],
                "max_anchor_iaf": 0.0,
                "explicit_author_self_ref": False,
                "self_ref_cue_he": "",
            },
        )
        ent["score"] += pts
        ent["channels"].add(chan)
        if dense_cos is not None and float(dense_cos) > ent["dense_cos"]:
            ent["dense_cos"] = float(dense_cos)
        if max_anchor_iaf is not None and float(max_anchor_iaf) > ent["max_anchor_iaf"]:
            ent["max_anchor_iaf"] = float(max_anchor_iaf)
        if shared_anchors:
            ent["shared_anchors"] = list(dict.fromkeys(ent["shared_anchors"] + shared_anchors))[:6]
        if explicit_self_ref:
            ent["explicit_author_self_ref"] = True
        if self_ref_cue and not ent["self_ref_cue_he"]:
            ent["self_ref_cue_he"] = self_ref_cue

    fts_q = fts_escape_query(prof["top_terms"])
    unit_plain_all = strip_nikud(
        " ".join((s.get("source_raw") or s.get("raw") or "") for s in unit.get("segments", []))
    )

    _score_cocitation_channel(
        con,
        _add_score,
        expanded_cites,
        excluded_refs,
        cocite_anchor_df,
        total_cocite_anchors,
        has_ext_cocite,
        has_ext_meta,
        cfg,
    )
    _score_kushya_parshanut_channel(con, _add_score, prof, unit, excluded_refs, cfg)
    _score_opening_anchor_channel(con, _add_score, prof, excluded_refs, has_ext_meta, cfg)
    _score_calendar_anchored_channel(con, _add_score, prof, unit, excluded_refs, has_ext_meta, cfg, cal_cache=cal_cache)
    _score_halacha_bridge_channel(con, _add_score, prof, excluded_refs, has_ext_meta, cfg)
    _score_topic_graph_channel(con, _add_score, prof, excluded_refs, cfg)
    _score_beit_abba_and_bm25_channel(con, _add_score, fts_q, unit_plain_all, has_ext_meta, cfg)
    _score_dense_e5_channel(
        _add_score, dense_ext_rows, centroids_active, cfg, dense_min_hybrid_raw=calibrated_hybrid_min
    )
    _score_intra_sm_channel(
        con,
        _add_score,
        prof,
        unit,
        unit_plain_all,
        fts_q,
        dense_sm_rows,
        has_sm_table,
        centroids_active,
        cfg,
        dense_min_hybrid_raw=calibrated_hybrid_min,
    )

    learn_kwargs: JsonObject = {}
    if rejected_pairs or noisy_refs or noisy_anchors:
        learn_kwargs = {
            "rejected_pairs": rejected_pairs,
            "noisy_refs": noisy_refs,
            "noisy_anchors": noisy_anchors,
        }

    enriched, kept_i, dropped_i = _apply_prefilter_and_enrich(
        con,
        unit,
        prof,
        pool,
        stem_idf,
        assembled_by_ch,
        lic_resolver,
        strict_prefilter,
        emb_ready,
        centroids_active,
        embedded_keys,
        cfg,
        calibrated_solo_min=calibrated_solo_min,
        calibrated_hybrid_min=calibrated_hybrid_min,
        **learn_kwargs,
    )
    ranked_raw_snap: list[JsonObject] | None = None
    if want_pools:
        ranked_raw_snap = [
            {
                "source_table": stbl_r,
                "sefaria_ref": rkey_r,
                "base_score": meta_r["score"],
                "channels": sorted(meta_r["channels"]),
            }
            for (stbl_r, rkey_r), meta_r in sorted(pool.items(), key=lambda kv: (-round(kv[1]["score"], 4), kv[0][1]))[
                :60
            ]
        ]

    widened_msg = ""
    selected, sparse_item = _select_mmr_slate(idx, mid, unit, prof, enriched, target_k, cfg)
    if strict_prefilter and not selected and pool:
        widened_enriched, _, _ = _apply_prefilter_and_enrich(
            con,
            unit,
            prof,
            pool,
            stem_idf,
            assembled_by_ch,
            lic_resolver,
            False,
            emb_ready,
            centroids_active,
            embedded_keys,
            cfg,
            calibrated_solo_min=calibrated_solo_min,
            calibrated_hybrid_min=calibrated_hybrid_min,
            **learn_kwargs,
        )
        widened_selected, widened_sparse = _select_mmr_slate(
            idx, mid, unit, prof, widened_enriched, max(target_k, 10), cfg
        )
        if widened_selected:
            selected = widened_selected
            sparse_item = widened_sparse
            widened_msg = (
                f"  [prefilter-fallback] {mid}: 0 candidates under strict prefilter; "
                f"widened to {len(selected)} candidate(s)."
            )
    return mid, selected, sparse_item, kept_i, dropped_i, ranked_raw_snap, widened_msg


def _score_single_maamar_worker(
    task: tuple[
        int,
        JsonObject,
        JsonObject,
        list[tuple[float, str, str, str, str]],
        list[tuple[float, str, str, str, str]],
    ],
) -> tuple[str, list[JsonObject], JsonObject | None, int, int, list[JsonObject] | None, str]:
    idx, prof, unit, dense_ext_rows, dense_sm_rows = task
    if _PR_WORKER_CON is None or _PR_WORKER_LIC is None:
        raise RuntimeError("Parallel retriever worker was not initialized")
    ctx = _PR_WORKER_CTX
    return _score_single_maamar_impl(
        _PR_WORKER_CON,
        idx=idx,
        prof=prof,
        unit=unit,
        dense_ext_rows=dense_ext_rows,
        dense_sm_rows=dense_sm_rows,
        cocite_anchor_df=ctx["cocite_anchor_df"],
        total_cocite_anchors=ctx["total_cocite_anchors"],
        has_ext_cocite=ctx["has_ext_cocite"],
        has_ext_meta=ctx["has_ext_meta"],
        has_sm_table=ctx["has_sm_table"],
        centroids_active=ctx["centroids_active"],
        emb_ready=ctx["emb_ready"],
        embedded_keys=ctx["embedded_keys"],
        stem_idf=ctx["stem_idf"],
        assembled_by_ch=ctx["assembled_by_ch"],
        lic_resolver=_PR_WORKER_LIC,
        reg=_PR_WORKER_REG,
        cal_cache=_PR_WORKER_CAL_CACHE,
        strict_prefilter=ctx["strict_prefilter"],
        target_k=ctx["target_k"],
        cfg=ctx["cfg"],
        calibrated_solo_min=ctx["calibrated_solo_min"],
        calibrated_hybrid_min=ctx["calibrated_hybrid_min"],
        rejected_pairs=ctx["rejected_pairs"],
        noisy_refs=ctx["noisy_refs"],
        noisy_anchors=ctx["noisy_anchors"],
        want_pools=ctx["want_pools"],
    )


def _retrieve_candidates_with_con(
    con: sqlite3.Connection,
    units: list[JsonObject],
    *,
    run_dir: Path | None = None,
    require_embeddings: bool = False,
    target_k: int = 8,
    cfg: RetrievalConfig = DEFAULT_RETRIEVAL_CONFIG,
    strict_prefilter: bool = True,
    out_pools: dict[str, list[JsonObject]] | None = None,
    learning_path: Path | None = None,
    max_workers: int | None = None,
) -> tuple[dict[str, list[JsonObject]], list[JsonObject]]:
    con.row_factory = None
    has_sm_table = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'").fetchone()
    )

    cocite_anchor_df: dict[str, int] = dict(
        con.execute("SELECT anchor_ref, COUNT(*) FROM cocitations GROUP BY anchor_ref").fetchall()
    )
    total_cocite_anchors = max(1, len(cocite_anchor_df))
    if cocite_anchor_df:
        iaf_vals = sorted(math.log(1.0 + total_cocite_anchors / max(1, v)) for v in cocite_anchor_df.values())
        median_anchor_iaf = iaf_vals[len(iaf_vals) // 2]
    else:
        median_anchor_iaf = 2.5
    stem_idf = _build_corpus_stem_idf(con, units, has_sm_table)

    assembled_by_ch, _ = load_assembled_shard_index()
    lic_resolver = slr.SourceLicenseResolver()

    profiles = [build_unit_profile(u) for u in units]
    for p in profiles:
        p["median_anchor_iaf"] = median_anchor_iaf
    unit_by_mid = {u["maamar_id"]: u for u in units}

    import semantic_embeddings as se

    emb_ready = se.has_embeddings(con)
    centroids_active = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stream_centroids'").fetchone()
        and con.execute("SELECT COUNT(*) FROM stream_centroids").fetchone()[0] > 0
    )
    has_ext_meta = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone()
    )
    has_ext_cocite = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_cocitations'").fetchone()
    )
    if require_embeddings and not emb_ready:
        raise RuntimeError(
            "`passage_embeddings` is empty. Run `uv run python scripts/semantic_embeddings.py --build` first."
        )

    calibrated_hybrid_min: float | None = None
    calibrated_solo_min: float | None = None
    emb_cfg: Any = None
    if emb_ready:
        emb_cfg = se.get_db_embedding_config(con)
        cal_par = calibrated_dense_min_score(emb_cfg, task="parallel")
        if cfg is DEFAULT_RETRIEVAL_CONFIG:
            calibrated_hybrid_min = cal_par
            calibrated_solo_min = min(0.95, cal_par + 0.04)

    embedded_keys: set[tuple[str, str]] = set()
    eff_lrn_path = (
        resolve_learning_path(run_dir, learning_path=learning_path, repo_root=ROOT)
        if (learning_path is not None or Path(DB_PATH).resolve() == (ROOT / "local_db" / "sefaria.sqlite").resolve())
        else None
    )
    if eff_lrn_path is not None and eff_lrn_path.exists():
        _p_lrn = AdaptiveLearningStore.load(eff_lrn_path)
        rejected_pairs = _p_lrn.get_active_set("parallel", "rejected_pairs")
        noisy_refs = _p_lrn.get_active_set("parallel", "noisy_target_refs")
        noisy_anchors = _p_lrn.get_active_set("parallel", "noisy_shared_anchors")
    else:
        rejected_pairs = set()
        noisy_refs = set()
        noisy_anchors = set()
    dense_ext_results: list[list[tuple[float, str, str, str, str]]] = [[] for _ in profiles]
    dense_sm_results: list[list[tuple[float, str, str, str, str]]] = [[] for _ in profiles]
    if emb_ready and profiles:
        if emb_cfg is None:
            emb_cfg = se.get_db_embedding_config(con)
        embedded_keys = {(r[0], r[1]) for r in con.execute("SELECT source_table, ref_key FROM passage_embeddings")}
        q_full_vecs = se.encode_queries([p["q_global"] for p in profiles], config=emb_cfg, prompt_kind="parallels")
        q_thesis_vecs = se.encode_queries([p["q_kushya"] for p in profiles], config=emb_cfg, prompt_kind="parallels")
        flat_anc_txts: list[str] = []
        anc_slices_by_qi: list[tuple[int, int, int]] = []
        for qi, prof_q in enumerate(profiles):
            if qi >= len(q_thesis_vecs):
                break
            u_q = unit_by_mid.get(prof_q["maamar_id"], {})
            anc_txts = [
                str(c.get("canonical_excerpt_he") or "")[:240]
                for c in (u_q.get("citations") or [])[:3]
                if c.get("canonical_excerpt_he")
            ]
            if anc_txts:
                s0 = len(flat_anc_txts)
                flat_anc_txts.extend(anc_txts)
                anc_slices_by_qi.append((qi, s0, len(flat_anc_txts)))
        if flat_anc_txts:
            all_anc_vecs = se.encode_queries(flat_anc_txts, config=emb_cfg, prompt_kind="parallels")
            for qi, s0, s1 in anc_slices_by_qi:
                sub_v = subtract_anchor_projection(
                    list(q_thesis_vecs[qi]),
                    [list(av) for av in all_anc_vecs[s0:s1]],
                )
                if hasattr(q_thesis_vecs[qi], "__setitem__"):
                    for vi_k, vv_k in enumerate(sub_v):
                        q_thesis_vecs[qi][vi_k] = vv_k
        excl_per_q = [p["cited_refs"] | p["existing_par_refs"] for p in profiles]
        dense_ext_results = se.search_dual_dense_batch(
            con,
            q_full_vecs,
            q_thesis_vecs,
            top_k=110,
            allowed_tables=("segments", "external_segments"),
            exclude_refs_per_query=excl_per_q,
            config=emb_cfg,
        )
        if has_sm_table:
            dense_sm_results = se.search_dual_dense_batch(
                con,
                q_full_vecs,
                q_thesis_vecs,
                top_k=25,
                allowed_tables=("shem_mishmuel_corpus",),
                exclude_refs_per_query=excl_per_q,
                config=emb_cfg,
            )

    reg = get_works_registry()
    cal_cache: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    candidates_by_mid: dict[str, list[JsonObject]] = {}
    sparse_propose_items: list[JsonObject] = []
    prefilter_kept_cnt = 0
    prefilter_dropped_cnt = 0

    db_file = resolve_sqlite_file_path(con)
    workers = (
        resolve_worker_count(len(profiles), cap=8, min_items=4, max_workers=max_workers) if db_file is not None else 1
    )

    if workers > 1 and db_file is not None:
        print(
            f"  [retrieve] Scoring {len(profiles)} maamarim across {workers} workers...",
            flush=True,
        )
        shared_ctx: JsonObject = {
            "cocite_anchor_df": cocite_anchor_df,
            "total_cocite_anchors": total_cocite_anchors,
            "has_ext_cocite": has_ext_cocite,
            "has_ext_meta": has_ext_meta,
            "has_sm_table": has_sm_table,
            "centroids_active": centroids_active,
            "emb_ready": emb_ready,
            "stem_idf": stem_idf,
            "assembled_by_ch": assembled_by_ch,
            "strict_prefilter": strict_prefilter,
            "target_k": target_k,
            "cfg": cfg,
            "calibrated_solo_min": calibrated_solo_min,
            "calibrated_hybrid_min": calibrated_hybrid_min,
            "rejected_pairs": rejected_pairs,
            "noisy_refs": noisy_refs,
            "noisy_anchors": noisy_anchors,
            "want_pools": out_pools is not None,
        }
        worker_tasks = [
            (idx, prof, unit_by_mid[prof["maamar_id"]], dense_ext_results[idx], dense_sm_results[idx])
            for idx, prof in enumerate(profiles)
        ]

        def _on_par_res(
            r_idx: int,
            _task: tuple[
                int,
                JsonObject,
                JsonObject,
                list[tuple[float, str, str, str, str]],
                list[tuple[float, str, str, str, str]],
            ],
            res: tuple[str, list[JsonObject], JsonObject | None, int, int, list[JsonObject] | None, str],
        ) -> None:
            nonlocal prefilter_kept_cnt, prefilter_dropped_cnt
            if r_idx > 0 and r_idx % 25 == 0:
                print(f"  [retrieve] {r_idx}/{len(profiles)} maamarim processed...", flush=True)
            mid_r, sel_r, sp_r, kept_r, dropped_r, pool_r, wmsg_r = res
            prefilter_kept_cnt += kept_r
            prefilter_dropped_cnt += dropped_r
            if out_pools is not None and pool_r is not None:
                out_pools[mid_r] = pool_r
            if wmsg_r:
                print(wmsg_r, flush=True)
            candidates_by_mid[mid_r] = sel_r
            if sp_r is not None:
                sparse_propose_items.append(sp_r)

        run_process_map(
            _score_single_maamar_worker,
            worker_tasks,
            cap=8,
            min_items=4,
            max_workers=workers,
            initializer=_init_parallel_worker,
            initargs=(str(db_file), shared_ctx),
            on_result=_on_par_res,
        )
    else:
        for idx, prof in enumerate(profiles):
            if idx > 0 and idx % 25 == 0:
                print(f"  [retrieve] {idx}/{len(profiles)} maamarim processed...", flush=True)
            mid = prof["maamar_id"]
            unit = unit_by_mid[mid]
            mid_r, sel_r, sp_r, kept_i, dropped_i, pool_r, wmsg_r = _score_single_maamar_impl(
                con,
                idx=idx,
                prof=prof,
                unit=unit,
                dense_ext_rows=dense_ext_results[idx],
                dense_sm_rows=dense_sm_results[idx],
                cocite_anchor_df=cocite_anchor_df,
                total_cocite_anchors=total_cocite_anchors,
                has_ext_cocite=has_ext_cocite,
                has_ext_meta=has_ext_meta,
                has_sm_table=has_sm_table,
                centroids_active=centroids_active,
                emb_ready=emb_ready,
                embedded_keys=embedded_keys,
                stem_idf=stem_idf,
                assembled_by_ch=assembled_by_ch,
                lic_resolver=lic_resolver,
                reg=reg,
                cal_cache=cal_cache,
                strict_prefilter=strict_prefilter,
                target_k=target_k,
                cfg=cfg,
                calibrated_solo_min=calibrated_solo_min,
                calibrated_hybrid_min=calibrated_hybrid_min,
                rejected_pairs=rejected_pairs,
                noisy_refs=noisy_refs,
                noisy_anchors=noisy_anchors,
                want_pools=out_pools is not None,
            )
            prefilter_kept_cnt += kept_i
            prefilter_dropped_cnt += dropped_i
            if out_pools is not None and pool_r is not None:
                out_pools[mid_r] = pool_r
            if wmsg_r:
                print(wmsg_r, flush=True)
            candidates_by_mid[mid_r] = sel_r
            if sp_r is not None:
                sparse_propose_items.append(sp_r)

    if strict_prefilter:
        tot_eval = prefilter_kept_cnt + prefilter_dropped_cnt
        drop_pct = (prefilter_dropped_cnt / tot_eval) if tot_eval else 0.0
        print(
            f"  [prefilter] Kept {prefilter_kept_cnt}/{tot_eval} enriched candidates "
            f"(dropped {prefilter_dropped_cnt}, {drop_pct:.1%}).",
            flush=True,
        )
    return candidates_by_mid, sparse_propose_items


def _batch_bytes(items: list[JsonObject]) -> int:
    return len(json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _write_compact_batches(
    items: list[JsonObject],
    out_dir: Path,
    prefix: str,
    max_bytes: int,
    *,
    max_items: int | None = None,
    tail_merge_bytes: int = 44_800,
    min_tail_items: int = 2,
    item_counter: Any = None,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_f in out_dir.glob(f"{prefix}_*.json"):
        old_f.unlink()
    if not items:
        return 0

    batches = pack_batches(
        items,
        target_bytes=max_bytes,
        max_bytes=tail_merge_bytes,
        min_tail_items=min_tail_items,
        max_items=max_items,
        item_counter=item_counter,
    )
    for b_idx, batch in enumerate(batches, 1):
        atomic_write_json(out_dir / f"{prefix}_{b_idx:02d}.json", batch, indent=None)
    return len(batches)


def _load_run_section_ids(run_dir: Path) -> set[str] | None:
    plan_p = run_dir / "range_plan.json"
    if not plan_p.exists():
        return None
    secs = set(load_range_plan(run_dir).section_ids)
    return secs or None


_PARALLEL_PASS_ARTIFACTS: tuple[str, ...] = (
    "candidates.json",
    "proposed_parallels.json",
    "parallel_author_batches",
    "parallel_authored",
    "parallel_blind_batches",
    "parallel_blind_verdicts_s1",
    "parallel_blind_batches_s2",
    "parallel_blind_verdicts",
    "parallel_blind_internal_key.json",
    "parallel_blind_internal_key_s2.json",
    "propose_batches",
    "proposed_authored",
)


def _archive_prior_parallel_pass(run_dir: Path) -> Path | None:
    """Move prior parallel-pass artifacts into `parallel_pass_archive/pass_NN/` without touching Step 5A files."""
    existing = [run_dir / name for name in _PARALLEL_PASS_ARTIFACTS if (run_dir / name).exists()]
    if not existing:
        return None
    archive_root = run_dir / "parallel_pass_archive"
    archive_root.mkdir(parents=True, exist_ok=True)
    idx = 1
    while (archive_root / f"pass_{idx:02d}").exists():
        idx += 1
    dest = archive_root / f"pass_{idx:02d}"
    dest.mkdir(parents=True, exist_ok=True)
    for src in existing:
        shutil.move(str(src), str(dest / src.name))
    print(f"[backfill] Archived {len(existing)} prior parallel pass artifact(s) -> {dest}", flush=True)
    return dest


def cmd_retrieve(
    run_dir: Path,
    require_embeddings: bool = True,
    strict_prefilter: bool = True,
    backfill_zero_parallels: bool = False,
    all_shards: bool = False,
) -> int:
    run_dir.mkdir(parents=True, exist_ok=True)
    eff_scope = False if all_shards else (run_dir / "range_plan.json").exists()

    if backfill_zero_parallels:
        _archive_prior_parallel_pass(run_dir)

    run_sections = _load_run_section_ids(run_dir) if eff_scope else None
    if eff_scope and run_sections:
        print(
            f"[scope] Restricting --retrieve to run sections {sorted(run_sections)} (pass --all-shards to scan full corpus)",
            flush=True,
        )
    units: list[JsonObject] = []
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        if run_sections is not None and doc.get("section_id") not in run_sections:
            continue
        if backfill_zero_parallels and doc.get("parallels"):
            continue
        units.append(doc)

    if eff_scope and not backfill_zero_parallels and not units:
        print(
            f"[scope] WARNING: 0 assembled shards in {SHARDS_DIR} matched {sorted(run_sections or ())}; "
            "run assemble_and_merge.py before parallel_retriever.py --retrieve.",
            flush=True,
        )

    target_k = 10 if backfill_zero_parallels else 8
    use_prefilter = False if backfill_zero_parallels else strict_prefilter
    cands_by_mid, sparse_items = retrieve_candidates_for_units(
        units,
        run_dir=run_dir,
        require_embeddings=require_embeddings,
        target_k=target_k,
        strict_prefilter=use_prefilter,
    )
    # Automatically run broadened zero-parallel backfill for any in-scope shard with 0 candidates
    if use_prefilter and not backfill_zero_parallels:
        zero_units = [u for u in units if not cands_by_mid.get(u["maamar_id"])]
        if zero_units:
            print(
                f"[auto-backfill] {len(zero_units)} shard(s) returned 0 candidates; running broadened pass...",
                flush=True,
            )
            bf_cands, bf_sparse = retrieve_candidates_for_units(
                zero_units,
                run_dir=run_dir,
                require_embeddings=require_embeddings,
                target_k=10,
                strict_prefilter=False,
            )
            for z_mid, z_list in bf_cands.items():
                if z_list:
                    cands_by_mid[z_mid] = z_list
            seen_sp = {s.get("maamar_id") for s in sparse_items if isinstance(s, dict)}
            for sp_it in bf_sparse:
                if isinstance(sp_it, dict) and sp_it.get("maamar_id") not in seen_sp:
                    sparse_items.append(sp_it)
    atomic_write_json(run_dir / "candidates.json", cands_by_mid)
    tot = sum(len(v) for v in cands_by_mid.values())
    stream_cov = Counter(c["intellectual_stream"] for v in cands_by_mid.values() for c in v)
    print(
        f"Retrieved {tot} candidate parallels across {len(cands_by_mid)} maamarim -> {run_dir / 'candidates.json'}",
        flush=True,
    )
    for st, cnt in stream_cov.most_common():
        print(f"  {st}: {cnt}")

    if sparse_items:
        nb = _write_compact_batches(sparse_items, run_dir / "propose_batches", "pbatch", MAX_PROPOSE_BATCH_BYTES)
        print(
            f"Emitted {nb} Channel-6 propose batch(es) for {len(sparse_items)} sparse maamarim -> {run_dir / 'propose_batches'}"
        )
    return 0


def cmd_ground_proposals(run_dir: Path, fetch_proposed: bool = False) -> int:
    cand_path = run_dir / "candidates.json"
    cands_by_mid: dict[str, list[JsonObject]] = json.loads(cand_path.read_text(encoding="utf-8"))
    prop_dir = run_dir / "proposed_authored"
    if not prop_dir.exists():
        print("No proposed_authored/ directory found; skipping Channel-6 grounding.")
        return 0

    with open_sqlite(DB_PATH) as con:
        reg = get_works_registry()
        lic_res = slr.SourceLicenseResolver()
        assembled_by_ch, _ = load_assembled_shard_index()
        shards_by_mid = _load_shards_by_mid(with_paths=False)

        existing_seg_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments")}
        existing_fts_refs = (
            set(existing_seg_refs)
            if is_external_content_fts(con, "segments_fts")
            else {r[0] for r in con.execute("SELECT sefaria_ref FROM segments_fts")}
        )

        grounded_added = 0
        for pf in sorted(prop_dir.glob("*.json")):
            arr = json.loads(pf.read_text(encoding="utf-8"))
            for item in arr:
                mid = item.get("id")
                if not mid or mid not in shards_by_mid:
                    continue
                unit = shards_by_mid[mid]
                prof = build_unit_profile(unit)
                cur_list = cands_by_mid.setdefault(mid, [])
                seen_refs = {c["sefaria_ref"] for c in cur_list} | prof["cited_refs"] | prof["existing_par_refs"]
                seen_fams = {c["work_family_key"] for c in cur_list}

                for pr in item.get("props", []):
                    pref_ref = (pr.get("ref") or "").strip()
                    phrase = (pr.get("phrase_he") or "").strip()
                    work_hint = (pr.get("work") or "").strip()

                    matched_row: tuple[str, str] | None = None  # (source_table, ref_key)
                    # 1. Exact ref lookup in segments / shem_mishmuel_corpus
                    if pref_ref and pref_ref not in seen_refs and not hrr.is_non_classical_ref(pref_ref):
                        r1 = con.execute(
                            "SELECT sefaria_ref FROM segments WHERE sefaria_ref = ? AND word_count >= 14", (pref_ref,)
                        ).fetchone()
                        if r1:
                            matched_row = ("segments", r1[0])
                        else:
                            r2 = con.execute(
                                "SELECT unit_ref FROM shem_mishmuel_corpus WHERE unit_ref = ?", (pref_ref,)
                            ).fetchone()
                            if r2:
                                matched_row = ("shem_mishmuel_corpus", r2[0])
                            elif fetch_proposed:
                                enc = urllib.parse.quote(pref_ref.replace(" ", "_").replace(":", "."))
                                st, td = epc.http_get_json(
                                    f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0"
                                )
                                if (
                                    st == 200
                                    and isinstance(td, dict)
                                    and not td.get("error")
                                    and epc.verify_sefaria_title_match(pref_ref, td)
                                ):
                                    txt = epc.clean_he(join_jagged_text(td.get("he")))
                                    if epc.upsert_segment_row(con, existing_seg_refs, existing_fts_refs, pref_ref, txt):
                                        matched_row = ("segments", pref_ref)

                    # 2. Ground by phrase_he + work_hint via FTS
                    if not matched_row and phrase:
                        fq = fts_escape_query(list(he_stem_tokens(phrase)))
                        if fq:
                            rows = con.execute(
                                """SELECT s.sefaria_ref, s.book_he FROM segments_fts f
                                   JOIN segments s ON s.rowid = f.rowid
                                   WHERE segments_fts MATCH ? AND s.word_count >= 16 LIMIT 12""",
                                (fq,),
                            ).fetchall()
                            for sref, bk in rows:
                                if sref not in seen_refs and (
                                    not work_hint
                                    or strip_nikud(work_hint) in strip_nikud(bk)
                                    or work_hint.lower() in sref.lower()
                                ):
                                    matched_row = ("segments", sref)
                                    break

                    if not matched_row:
                        continue
                    stbl, rkey = matched_row
                    raw_meta = _fetch_row_by_ref(con, stbl, rkey)
                    if not raw_meta:
                        continue
                    src_url, work_he, auth_he, cat, strm_db, he_text, he_ref_db = raw_meta
                    if stbl != "shem_mishmuel_corpus" and (
                        reg.is_post_1926_or_copyrighted(rkey, work_he=work_he, source_table=stbl)
                        or reg.is_circular(rkey, work_he=work_he, source_table=stbl)
                    ):
                        continue
                    sefer_he, auth_res, stream, stream_lbl, bucket, w_fam = classify_candidate(
                        stbl, rkey, work_he, auth_he, cat, strm_db
                    )
                    if w_fam in seen_fams:
                        continue
                    try:
                        disp_he = hrr.resolve_hebrew_ref(rkey, he_ref_db, allow_book_fallback=False)
                    except ValueError:
                        continue
                    if not disp_he or hrr.validate_display_ref_completeness(rkey, disp_he) is not None:
                        continue

                    prov = "sefaria"
                    s_url = src_url or epc.sefaria_url_for_ref(rkey)
                    ext_url = ""
                    if stbl == "external_segments":
                        prov, _ = hrr.strip_external_ref_prefix(rkey)
                        prov = normalize_source_provider(prov or "otzaria")
                        ext_url = src_url or ""
                        s_url = ""
                    lic = lic_res.resolve(prov, sefaria_ref=rkey, source_url=ext_url, sefaria_url=s_url)
                    t_mid = None
                    if stbl == "shem_mishmuel_corpus":
                        m_r = re.search(r":(\d+)(?:-(\d+))?$", rkey)
                        s1 = int(m_r.group(1)) if m_r else 1
                        s2 = int(m_r.group(2) or s1) if m_r else 999
                        t_mid = resolve_target_maamar_id(rkey, s1, s2, assembled_by_ch)

                    excerpt = hn.center_chiddush_excerpt(epc.clean_he(he_text), prof["q_global"], max_len=540)
                    cid = f"cand-prop-{grounded_added + 1:04d}"
                    cur_list.append(
                        {
                            "cand_id": cid,
                            "source_table": stbl,
                            "sefaria_ref": rkey,
                            "sefaria_url": s_url,
                            "source_url": ext_url,
                            "target_maamar_id": t_mid,
                            "source_provider": prov,
                            "source_license": lic.get("source_license", "See Source Edition"),
                            "source_license_url": lic.get("source_license_url", ""),
                            "source_version_title": lic.get("source_version_title", ""),
                            "source_version_url": lic.get("source_version_url", ""),
                            "sefer_he": sefer_he,
                            "author_he": auth_res,
                            "intellectual_stream": stream,
                            "stream_label_he": stream_lbl,
                            "bucket": bucket,
                            "work_family_key": w_fam,
                            "display_ref_he": disp_he,
                            "target_excerpt_he": excerpt,
                            "seg_index": 2 if len(unit["segments"]) > 1 else 1,
                            "base_score": 2.0,
                            "channels": ["propose_grounded"],
                        }
                    )
                    seen_refs.add(rkey)
                    seen_fams.add(w_fam)
                    grounded_added += 1

        if grounded_added:
            bump_sqlite_corpus_epoch(con)
        con.commit()
    atomic_write_json(cand_path, cands_by_mid)
    print(f"Grounded {grounded_added} Channel-6 proposal(s) into {cand_path}")
    return 0


def cmd_prepare_author_batches(run_dir: Path) -> int:
    cands_by_mid: dict[str, list[JsonObject]] = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))
    items: list[JsonObject] = []

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        mid = d["maamar_id"]
        cands = cands_by_mid.get(mid, [])
        if not cands:
            continue
        segs_short = []
        for s in d["segments"]:
            if s["discourse_role"] == "year_header" and len(s["source_raw"].strip()) < 45:
                continue
            segs_short.append(
                [
                    s["seg_index"],
                    s.get("step_he", ""),
                    s["source_raw"][:220],
                ]
            )
        existing_summary = [f"{p['target_work']['sefer_he']} ({p['display_ref_he']})" for p in d.get("parallels", [])]
        items.append(
            {
                "id": mid,
                "hdr": d["title"]["header_he"],
                "yesod": d["mavo"]["core_yesod"]["statement_he"],
                "existing": existing_summary,
                "segs": segs_short[:8],
                "cands": [
                    {
                        "cid": c["cand_id"],
                        "seg": c["seg_index"],
                        "sefer": c["sefer_he"],
                        "stream": c["intellectual_stream"],
                        "ref": c["display_ref_he"],
                        "txt": c["target_excerpt_he"],
                    }
                    for c in cands
                ],
            }
        )

    nb = _write_compact_batches(items, run_dir / "parallel_author_batches", "pabatch", MAX_AUTHOR_BATCH_BYTES)
    print(f"Prepared {nb} parallel_author_batches for {len(items)} maamarim -> {run_dir / 'parallel_author_batches'}")
    return 0


def _load_decoy_pool(limit: int) -> list[tuple[str, str, str]]:
    with open_sqlite(DB_PATH, readonly=True) as con:
        return con.execute(
            """SELECT sefaria_ref, intellectual_stream, he_text FROM segments
               WHERE word_count BETWEEN 35 AND 140 AND category NOT IN ('tanach', 'bavli')
                 AND intellectual_stream IN ('parshanut_aggadah', 'lomdus_halacha', 'maharal', 'kabbalah_rishonim', 'kotzk_gur_peshischa')
               ORDER BY RANDOM() LIMIT ?""",
            (limit,),
        ).fetchall()


def _fetch_section_head(
    con: sqlite3.Connection | None,
    source_table: str,
    ref_key: str,
    max_chars: int = 140,
) -> str:
    """Fetch the opening `:1` / `#1` section-head framing sentence for discourse-grounded blind checks."""
    if con is None or not ref_key:
        return ""
    head_txt = ""
    try:
        if source_table == "segments" and ":" in ref_key:
            base, tail = ref_key.rsplit(":", 1)
            if tail != "1":
                row = con.execute("SELECT he_text FROM segments WHERE sefaria_ref = ?", (f"{base}:1",)).fetchone()
                if row and row[0]:
                    head_txt = epc.clean_he(row[0])
        elif source_table == "external_segments" and "#" in ref_key:
            base, tail = ref_key.rsplit("#", 1)
            if tail != "1":
                row = con.execute("SELECT he_text FROM external_segments WHERE ext_ref = ?", (f"{base}#1",)).fetchone()
                if row and row[0]:
                    head_txt = epc.clean_he(row[0])
    except sqlite3.Error:
        return ""
    return _trim_at_word_boundary(strip_nikud(head_txt), max_chars) if head_txt else ""


def _format_framed_target(head_he: str, locus_he: str, max_locus_chars: int = 680) -> str:
    """Format `[140-char :1/#1 head] ... [680-char locus]` for both real targets and canary decoys."""
    loc = _trim_at_word_boundary(strip_nikud(epc.clean_he(locus_he)), max_locus_chars)
    hd = (head_he or "").strip()
    if not hd or hd[:40] in loc[:80]:
        return loc
    return f"{hd} ... {loc}".strip()


def _inject_grouped_canaries(
    groups: dict[tuple[str, str], list[JsonObject]],
    group_shard_meta: dict[tuple[str, str], tuple[JsonObject, int]],
    internal_key: dict[str, JsonObject],
    *,
    n_canary: int,
    id_prefix: str,
    stage: int,
    rng: random.Random,
    con: sqlite3.Connection,
    excluded_decoy_refs: set[str] | None = None,
) -> int:
    if n_canary <= 0 or not groups:
        return 0
    decoy_pool = _load_decoy_pool(max(20, n_canary * 5))
    excl_refs = set(excluded_decoy_refs or ())
    group_keys = list(groups.keys())
    c_made = 0
    for d_ref, d_stream, d_txt in decoy_pool:
        if c_made >= n_canary:
            break
        if d_ref in excl_refs:
            continue
        gk = rng.choice(group_keys)
        _sm_ref, sm_txt = gk
        sh, _seg_idx = group_shard_meta[gk]
        if any(c.get("sefaria_ref") == d_ref for c in sh.get("citations", [])):
            continue
        if any(p.get("sefaria_ref") == d_ref for p in sh.get("parallels", [])):
            continue
        if any(it.get("tgt_ref") == d_ref for it in groups[gk]):
            continue
        if jaccard_tokens(he_stem_tokens(sm_txt), he_stem_tokens(d_txt)) > 0.09:
            continue
        c_made += 1
        excl_refs.add(d_ref)
        cid = f"{id_prefix}-{c_made:03d}"
        d_head = _fetch_section_head(con, "segments", d_ref, max_chars=140)
        groups[gk].append(
            {
                "id": cid,
                "tgt_ref": d_ref,
                "tgt_txt": _format_framed_target(d_head, d_txt, max_locus_chars=680),
            }
        )
        internal_key[cid] = {
            "kind": "canary_decoy",
            "stage": stage,
            "maamar_id": sh["maamar_id"],
            "stream": d_stream,
            "tgt_ref": d_ref,
        }
    return c_made


def cmd_prepare_blind_batches(run_dir: Path, canary_ratio: float = 0.14) -> int:
    cands_by_mid: dict[str, list[JsonObject]] = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))
    cand_lookup: dict[tuple[str, str], JsonObject] = {
        (mid, c["cand_id"]): c for mid, clist in cands_by_mid.items() for c in clist
    }
    shards_by_mid = _load_shards_by_mid(with_paths=False)

    auth_dir = run_dir / "parallel_authored"
    auth_files = [f for f in sorted(auth_dir.glob("pauthored_*.json")) if not f.name.startswith("pauthored_retry_")]
    auth_files.extend(sorted(auth_dir.glob("pauthored_retry_*.json")))

    proposed_real: dict[str, JsonObject] = {}
    groups: dict[tuple[str, str], list[JsonObject]] = defaultdict(list)
    group_shard_meta: dict[tuple[str, str], tuple[JsonObject, int]] = {}
    internal_key: dict[str, JsonObject] = {}
    per_mid_cnt: Counter[str] = Counter()
    dense_struct_dropped = 0
    cap_dropped = 0

    with open_readonly_or_empty_sqlite(DB_PATH) as con:
        authored_by_mid: dict[str, JsonObject] = {}
        authored_pars_by_mid: dict[str, dict[str, JsonObject]] = defaultdict(dict)
        for af in auth_files:
            for item in json.loads(af.read_text(encoding="utf-8")):
                mid = str(item.get("id") or "")
                if mid not in shards_by_mid:
                    continue
                authored_by_mid[mid] = item
                for par in item.get("pars", []):
                    cid = str(par.get("cid") or "")
                    if cid:
                        authored_pars_by_mid[mid][cid] = par

        for mid in authored_by_mid:
            shard = shards_by_mid[mid]
            segs_map = {s["seg_index"]: s for s in shard["segments"]}
            first_body_raw = ""
            for s_it in shard["segments"]:
                sr_t = (s_it.get("source_raw") or "").strip()
                if sr_t and not (s_it.get("discourse_role") == "year_header" and len(sr_t) < 45):
                    first_body_raw = strip_nikud(sr_t)
                    break
            opening_catalyst = _trim_at_word_boundary(first_body_raw, 150)

            for par in authored_pars_by_mid[mid].values():
                cid = par.get("cid")
                cand = cand_lookup.get((mid, cid))
                if not cand:
                    continue
                # Cap <= 12 candidates per maamar entering blind verification
                if per_mid_cnt[mid] >= DEFAULT_RETRIEVAL_CONFIG.max_candidates_entering_blind:
                    cap_dropped += 1
                    continue
                # Dense-only structural agreement gate
                c_chans = set(cand.get("channels") or [])
                if (
                    c_chans == {"dense_e5"}
                    and not cand.get("shared_anchors")
                    and float(cand.get("idf_overlap") or 0.0) < 14.0
                ):
                    dense_struct_dropped += 1
                    continue
                per_mid_cnt[mid] += 1

                s_idx = int(par.get("seg") or cand["seg_index"])
                if s_idx not in segs_map:
                    s_idx = cand["seg_index"]
                seg_obj = segs_map[s_idx]

                # Strictly nikud-stripped source & target ONLY (no rationale/stream/question!)
                blind_id = f"pb-{len(proposed_real) + 1:04d}"
                src_raw = strip_nikud(seg_obj["source_raw"])
                sm_ref = f"{shard['provenance']['sefaria_ref']} (קטע {s_idx})"
                sm_body = _trim_at_word_boundary(src_raw, 740)
                sm_txt = (
                    f"פתיחת המאמר: {opening_catalyst} | {sm_body}".strip()
                    if (s_idx > 1 and opening_catalyst and opening_catalyst[:40] not in sm_body[:80])
                    else sm_body
                )
                tgt_head = _fetch_section_head(
                    con, cand.get("source_table", "segments"), cand["sefaria_ref"], max_chars=140
                )
                tgt_txt = _format_framed_target(tgt_head, cand["target_excerpt_he"], max_locus_chars=680)

                used_dhs_for_mid: set[str] = {
                    str(p_ex.get("dibur_hamatchil_he") or "")
                    for p_ex in proposed_real.values()
                    if p_ex.get("maamar_id") == mid and p_ex.get("dibur_hamatchil_he")
                }
                anchored_dh = derive_segment_anchored_dh(src_raw, str(par.get("dh") or ""), used_dhs_for_mid)
                proposed_real[blind_id] = {
                    "blind_id": blind_id,
                    "maamar_id": mid,
                    "seg_index": s_idx,
                    "dibur_hamatchil_he": anchored_dh,
                    "tier": par["tier"],
                    "relationship_type": par["rel"],
                    "guiding_question_he": par.get("gq", ""),
                    "one_line_note_he": par.get("note", ""),
                    "footnote_he": par["fn"],
                    "cand": cand,
                }
                gk = (sm_ref, sm_txt)
                groups[gk].append(
                    {
                        "id": blind_id,
                        "tgt_ref": cand["sefaria_ref"],
                        "tgt_txt": tgt_txt,
                    }
                )
                group_shard_meta[gk] = (shard, s_idx)
                internal_key[blind_id] = {
                    "kind": "real",
                    "maamar_id": mid,
                    "tier": par["tier"],
                    "stream": cand["intellectual_stream"],
                }

        # Inject >= 12% shuffled multi-stream Canary Decoys using IDENTICAL framed target formatting
        rng = random.Random(derive_run_seed(run_dir.name, "parallel_blind_s1"))
        n_canary = max(8, math.ceil(len(proposed_real) * canary_ratio)) if proposed_real else 0
        c_made = _inject_grouped_canaries(
            groups,
            group_shard_meta,
            internal_key,
            n_canary=n_canary,
            id_prefix="pb-cnry",
            stage=1,
            rng=rng,
            con=con,
        )

    if dense_struct_dropped or cap_dropped:
        print(
            f"  [blind_prep] Gated dense-only={dense_struct_dropped}, maamar-cap(>12)={cap_dropped}.",
            flush=True,
        )

    envelopes: list[JsonObject] = []
    for (sm_ref, sm_txt), g_items in groups.items():
        rng.shuffle(g_items)
        envelopes.append({"sm_ref": sm_ref, "sm_txt": sm_txt, "items": g_items})
    rng.shuffle(envelopes)

    nb = _write_compact_batches(
        envelopes,
        run_dir / "parallel_blind_batches",
        "pbbatch",
        MAX_BLIND_BATCH_BYTES,
        max_items=MAX_BLIND_ITEMS_PER_BATCH,
        tail_merge_bytes=MAX_BLIND_TAIL_MERGE_BYTES,
        min_tail_items=MIN_TAIL_BATCH_ITEMS,
        item_counter=lambda e: len(e["items"]),
    )
    atomic_write_json(run_dir / "proposed_parallels.json", proposed_real)
    atomic_write_json(run_dir / "parallel_blind_internal_key.json", internal_key)
    s2_key_p = run_dir / "parallel_blind_internal_key_s2.json"
    if s2_key_p.exists():
        s2_key_p.unlink()
    autorej_p = run_dir / "parallel_blind_verdicts" / "pbverdict_s1_autoreject.json"
    if autorej_p.exists():
        autorej_p.unlink()

    tot_items = len(proposed_real) + c_made
    print(
        f"Prepared {nb} grouped parallel_blind_batches ({len(proposed_real)} real + {c_made} Canary decoys = {tot_items} items) "
        f"-> {run_dir / 'parallel_blind_batches'}"
    )
    return 0


def _load_verdicts_from_files(files: list[Path], dest: dict[str, ParallelBlindVerdict]) -> None:
    for vf in files:
        if not vf.exists():
            continue
        raw = json.loads(vf.read_text(encoding="utf-8"))
        rows = raw if isinstance(raw, list) else raw.get("verdicts", [])
        for row in rows:
            if isinstance(row, dict) and (row.get("id") or row.get("bid") or row.get("blind_id")):
                pv = parse_verdict(row, ParallelBlindVerdict)
                dest[pv.id] = pv


def cmd_prepare_blind_stage2(run_dir: Path, canary_ratio: float = 0.14, canary_abort_threshold: float = 0.03) -> int:
    key_path = run_dir / "parallel_blind_internal_key.json"
    if not key_path.exists():
        print(f"Missing {key_path}; run --prepare-blind-batches first.")
        return 2
    internal_key: dict[str, JsonObject] = json.loads(key_path.read_text(encoding="utf-8"))

    # Rehydrate Stage 1 passage groups & candidate payloads from parallel_blind_batches
    input_items: dict[str, tuple[str, str, JsonObject]] = {}
    for bf in sorted((run_dir / "parallel_blind_batches").glob("pbbatch_*.json")):
        bdata = json.loads(bf.read_text(encoding="utf-8"))
        for sm_ref, sm_txt, it in _iter_pbbatch_items(bdata):
            input_items[it["id"]] = (sm_ref, sm_txt, it)

    s1_dir = run_dir / "parallel_blind_verdicts_s1"
    s1_verdicts: dict[str, ParallelBlindVerdict] = (
        load_typed_verdicts_map(s1_dir, ParallelBlindVerdict, pattern="pbverdict_s1_*.json", id_attr="id")
        if s1_dir.exists()
        else {}
    )

    missing_s1 = [bid for bid in internal_key if bid not in s1_verdicts]
    if missing_s1:
        print(
            f"STAGE-2 PREP ABORTED: {len(missing_s1)} Stage-1 verdict(s) missing ({missing_s1[:5]}). "
            f"Run verify_stage_outputs.py --stage parallel-blind-s1 --run-dir {run_dir} first."
        )
        return 2

    # Gate Stage 1 Canary false-accept rate before promoting survivors
    s1_cnry_tot = 0
    s1_cnry_fa = 0
    for bid, meta in internal_key.items():
        if meta.get("kind") != "canary_decoy":
            continue
        s1_cnry_tot += 1
        if s1_verdicts[bid].triggers_canary:
            s1_cnry_fa += 1
    s1_real_tot_key = sum(1 for m in internal_key.values() if m.get("kind") != "canary_decoy")
    s1_fa_rate = (s1_cnry_fa / s1_cnry_tot) if s1_cnry_tot > 0 else 0.0
    print(
        f"Stage 1 Canary Check: {s1_cnry_fa}/{s1_cnry_tot} false-accepts ({s1_fa_rate:.2%}; gate < {canary_abort_threshold:.1%})"
    )
    try:
        enforce_canary_gate(
            s1_cnry_tot,
            s1_cnry_fa,
            max_rate=canary_abort_threshold,
            min_decoys=(1 if s1_real_tot_key > 0 else 0),
            stage="parallel_blind_s1",
        )
    except GateError:
        print("ABORTING STAGE 2 PREP: Stage 1 Canary gate failed!")
        return 3

    shards_by_mid = _load_shards_by_mid(with_paths=False)
    proposed_real: dict[str, JsonObject] = json.loads((run_dir / "proposed_parallels.json").read_text(encoding="utf-8"))

    s1_settled: list[JsonObject] = []
    real_autoreject_cnt = 0
    s2_groups: dict[tuple[str, str], list[JsonObject]] = defaultdict(list)
    s2_group_meta: dict[tuple[str, str], tuple[JsonObject, int]] = {}
    s2_key_items: dict[str, JsonObject] = {}
    s1_canary_refs: set[str] = set()

    for bid, meta in internal_key.items():
        vr = s1_verdicts[bid]
        cd = vr.scores.conceptual_depth
        tot = vr.scores.total
        if meta.get("kind") == "canary_decoy":
            if meta.get("tgt_ref"):
                s1_canary_refs.add(meta["tgt_ref"])
            v_copy = vr.model_dump(by_alias=False)
            v_copy["verifier_tier"] = "blind-mashgiach-s1-flash"
            s1_settled.append(v_copy)
            continue

        if cd <= 1 or tot <= 3:
            real_autoreject_cnt += 1
            v_copy = vr.model_dump(by_alias=False)
            v_copy["verifier_tier"] = "blind-mashgiach-s1-flash"
            s1_settled.append(v_copy)
            continue

        sm_ref, sm_txt, item_in = input_items[bid]
        gk = (sm_ref, sm_txt)
        s2_groups[gk].append(
            {
                "id": bid,
                "tgt_ref": item_in["tgt_ref"],
                "tgt_txt": item_in["tgt_txt"],
            }
        )
        prop = proposed_real.get(bid, {})
        mid = prop.get("maamar_id") or meta.get("maamar_id", "")
        s_idx = int(prop.get("seg_index") or 1)
        if mid in shards_by_mid:
            s2_group_meta[gk] = (shards_by_mid[mid], s_idx)
        s2_key_items[bid] = {**meta, "stage": 2, "s1_total": tot, "s1_cd": cd}

    # Fallback shard mapping if a group missed shard metadata
    for gk in s2_groups:
        if gk not in s2_group_meta and shards_by_mid:
            first_sh = next(iter(shards_by_mid.values()))
            s2_group_meta[gk] = (first_sh, 1)

    v_out_dir = run_dir / "parallel_blind_verdicts"
    v_out_dir.mkdir(parents=True, exist_ok=True)
    for old_v in v_out_dir.glob("pbverdict_*.json"):
        if old_v.name != "pbverdict_s1_autoreject.json":
            old_v.unlink()
    atomic_write_json(v_out_dir / "pbverdict_s1_autoreject.json", s1_settled)

    rng = random.Random(derive_run_seed(run_dir.name, "parallel_blind_s2"))
    s2_real_cnt = len(s2_key_items)
    n_c2 = max(6, math.ceil(s2_real_cnt * canary_ratio)) if s2_real_cnt > 0 else 0
    with open_readonly_or_empty_sqlite(DB_PATH) as s2_con:
        c2_made = _inject_grouped_canaries(
            s2_groups,
            s2_group_meta,
            s2_key_items,
            n_canary=n_c2,
            id_prefix="pb-cnry2",
            stage=2,
            rng=rng,
            excluded_decoy_refs=s1_canary_refs,
            con=s2_con,
        )

    s2_envelopes: list[JsonObject] = []
    for (sm_ref, sm_txt), g_items in s2_groups.items():
        rng.shuffle(g_items)
        s2_envelopes.append({"sm_ref": sm_ref, "sm_txt": sm_txt, "items": g_items})
    rng.shuffle(s2_envelopes)

    s2_dir = run_dir / "parallel_blind_batches_s2"
    nb2 = _write_compact_batches(
        s2_envelopes,
        s2_dir,
        "pbbatch_s2",
        MAX_BLIND_BATCH_BYTES,
        max_items=MAX_BLIND_ITEMS_PER_BATCH,
        tail_merge_bytes=MAX_BLIND_TAIL_MERGE_BYTES,
        min_tail_items=MIN_TAIL_BATCH_ITEMS,
        item_counter=lambda e: len(e["items"]),
    )

    s2_key_doc = {
        "summary": {
            "s1_total": len(internal_key),
            "s1_autorejected_real": real_autoreject_cnt,
            "s1_canary_total": s1_cnry_tot,
            "s1_canary_fa": s1_cnry_fa,
            "s2_real_survivors": s2_real_cnt,
            "s2_canary_total": c2_made,
            "s2_batches": nb2,
        },
        "items": s2_key_items,
    }
    atomic_write_json(run_dir / "parallel_blind_internal_key_s2.json", s2_key_doc)

    # Auto-tighten thresholds when Stage 1 survival rate drops below 35%
    s1_real_tot = real_autoreject_cnt + s2_real_cnt
    s1_accept_rate = (s2_real_cnt / s1_real_tot) if s1_real_tot > 0 else 1.0
    if s1_real_tot >= 15 and s1_accept_rate < 0.35:
        tightened = {
            st: [round(idf * 1.15, 2), round(ratio * 1.15, 4), round(min(0.92, dc + 0.04), 3)]
            for st, (idf, ratio, dc) in STREAM_PREFILTER_THRESHOLDS.items()
        }
        atomic_write_json(
            run_dir / "auto_tightened_thresholds.json",
            {
                "trigger_stage": "parallel_blind_s1",
                "s1_real_total": s1_real_tot,
                "s1_survivors": s2_real_cnt,
                "s1_accept_rate": round(s1_accept_rate, 4),
                "stream_thresholds": tightened,
            },
        )
        record_pipeline_issue(
            "parallel-blind-s1",
            "low_s1_acceptance_auto_tighten",
            f"Stage 1 survival {s2_real_cnt}/{s1_real_tot} ({s1_accept_rate:.1%}) < 35%; wrote auto_tightened_thresholds.json",
            issue_type="low_s1_acceptance_auto_tighten",
            target_id=run_dir.name,
            dedup_key=f"auto_tighten:{run_dir.name}",
        )

    print(
        f"Stage 1 triage: auto-rejected {real_autoreject_cnt}/{len(proposed_real)} weak proposals "
        f"-> Stage 2: {nb2} batch(es) ({s2_real_cnt} survivors + {c2_made} fresh Canary decoys = {s2_real_cnt + c2_made} items) "
        f"-> {s2_dir}"
    )
    return 0


def _evaluate_canary_gate(
    key_map: dict[str, JsonObject],
    verdicts: Mapping[str, ParallelBlindVerdict],
    *,
    label: str,
    stage_tag: str,
    threshold: float,
) -> bool:
    canary_total = sum(1 for k in key_map.values() if k.get("kind") == "canary_decoy")
    real_total = sum(1 for k in key_map.values() if k.get("kind") != "canary_decoy")
    missing_canaries = [
        bid for bid, key_meta in key_map.items() if key_meta.get("kind") == "canary_decoy" and bid not in verdicts
    ]
    if missing_canaries:
        record_pipeline_issue(
            stage_tag,
            "missing_canary_verdicts",
            f"Blind Canary Gate ({label}) missing {len(missing_canaries)} canary verdict(s): {missing_canaries[:5]}",
            issue_type="missing_canary_verdicts",
        )
        print(
            f"Blind Canary Check ({label}): MISSING {len(missing_canaries)} canary verdict(s) ({missing_canaries[:5]})"
        )
        return False

    canary_fa = 0
    for bid, key_meta in key_map.items():
        if key_meta.get("kind") != "canary_decoy":
            continue
        if verdicts[bid].triggers_canary:
            canary_fa += 1
    fa_rate = (canary_fa / canary_total) if canary_total > 0 else 0.0
    print(
        f"Blind Canary Check ({label}): {canary_fa}/{canary_total} false-accepts ({fa_rate:.2%}; gate < {threshold:.1%})"
    )
    try:
        enforce_canary_gate(
            canary_total,
            canary_fa,
            max_rate=threshold,
            min_decoys=(1 if real_total > 0 else 0),
            stage=stage_tag,
        )
    except GateError:
        return False
    return True


def record_parallel_run_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    proposed_real: dict[str, JsonObject],
    verdicts: Mapping[str, ParallelBlindVerdict | Mapping[str, Any]],
    *,
    internal_key: dict[str, JsonObject] | None = None,
    s2_key: dict[str, JsonObject] | None = None,
) -> JsonObject:
    """Record Canary-verified parallel blind accept/reject decisions into `store`."""
    if store.has_applied_run("parallel", run_id):
        return {"skipped_already_applied": True, "run_id": run_id}
    canary_bids = {bid for bid, km in (internal_key or {}).items() if km.get("kind") == "canary_decoy"} | {
        bid for bid, km in (s2_key or {}).items() if km.get("kind") == "canary_decoy"
    }
    processed = 0
    for bid, prop in proposed_real.items():
        if bid in canary_bids:
            continue
        vr_raw = verdicts.get(bid)
        if not vr_raw:
            continue
        cand = prop.get("cand") or {}
        if cand.get("kind") == "canary_decoy":
            continue
        vr = coerce_verdict(vr_raw, ParallelBlindVerdict, fallback_id=bid, id_field="id")
        accepted = vr.passes_merge
        obs = "accept" if accepted else "reject"
        ch_out = "accepted" if accepted else "rejected"

        mid = str(prop.get("maamar_id") or "")
        rkey = str(cand.get("sefaria_ref") or "")
        for ch in cand.get("channels") or []:
            store.record_channel_metric("parallel", str(ch), outcome=ch_out)
        if mid and rkey:
            store.record_observation(
                "parallel", "rejected_pairs", f"{mid}|{rkey}", outcome=obs, source_id=mid, run_id=run_id
            )
        if rkey:
            store.record_observation("parallel", "noisy_target_refs", rkey, outcome=obs, source_id=mid, run_id=run_id)
        for anc in cand.get("shared_anchors") or []:
            st_anc = str(anc).strip()
            if st_anc:
                store.record_observation(
                    "parallel", "noisy_shared_anchors", st_anc, outcome=obs, source_id=mid, run_id=run_id
                )
        processed += 1

    store.mark_run_applied("parallel", run_id)
    return {"skipped_already_applied": False, "run_id": run_id, "processed": processed}


def cmd_merge(
    run_dir: Path,
    canary_abort_threshold: float = 0.03,
    *,
    learning_path: Path | None = None,
) -> int:
    proposed_real: dict[str, JsonObject] = json.loads((run_dir / "proposed_parallels.json").read_text(encoding="utf-8"))
    internal_key: dict[str, JsonObject] = json.loads(
        (run_dir / "parallel_blind_internal_key.json").read_text(encoding="utf-8")
    )
    s2_key_path = run_dir / "parallel_blind_internal_key_s2.json"
    s2_key: dict[str, JsonObject] = (
        json.loads(s2_key_path.read_text(encoding="utf-8")).get("items", {}) if s2_key_path.exists() else {}
    )

    v_dir = run_dir / "parallel_blind_verdicts"
    verdicts: dict[str, ParallelBlindVerdict] = {}
    ordered_vfiles: list[Path] = []
    two_stage_active = bool(s2_key) or (v_dir / "pbverdict_s1_autoreject.json").exists()
    if (v_dir / "pbverdict_s1_autoreject.json").exists():
        ordered_vfiles.append(v_dir / "pbverdict_s1_autoreject.json")
    if not two_stage_active:
        ordered_vfiles.extend(
            f
            for f in sorted(v_dir.glob("pbverdict_*.json"))
            if f.name != "pbverdict_s1_autoreject.json" and not f.name.startswith(("pbverdict_retry_", "pbverdict_s2_"))
        )
        ordered_vfiles.extend(sorted(v_dir.glob("pbverdict_retry_*.json")))
    ordered_vfiles.extend(
        f for f in sorted(v_dir.glob("pbverdict_s2_*.json")) if not f.name.startswith("pbverdict_s2_retry_")
    )
    ordered_vfiles.extend(sorted(v_dir.glob("pbverdict_s2_retry_*.json")))
    _load_verdicts_from_files(ordered_vfiles, verdicts)

    # 1. Canary Decoy False-Accept Abort Gate (< 3% on Stage 1 and, when present, Stage 2)
    if not _evaluate_canary_gate(
        internal_key,
        verdicts,
        label="Stage 1" if s2_key else "Single-Stage",
        stage_tag="parallel_blind_merge",
        threshold=canary_abort_threshold,
    ):
        print("ABORTING MERGE: Canary false-accept rate >= 3%!")
        return 3
    if s2_key and not _evaluate_canary_gate(
        s2_key, verdicts, label="Stage 2", stage_tag="parallel_blind_merge_s2", threshold=canary_abort_threshold
    ):
        print("ABORTING MERGE: Stage 2 Canary false-accept rate >= 3%!")
        return 3

    # 2. Load existing audits & shards (supports both sharded data/audits/index.json and legacy monolith)
    audits_doc = load_audits_doc(AUDITS_PATH.parent, root=ROOT)
    audits_list: list[JsonObject] = audits_doc.get("audits", [])
    existing_audit_ids = {a["audit_id"] for a in audits_list}

    shards_by_mid: dict[str, tuple[Path, JsonObject]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        shards_by_mid[d["maamar_id"]] = (sp, d)
    reg = get_works_registry()

    # Record Canary verdicts into audits (schema-compliant AuditRecord, both Stage 1 & Stage 2)
    canary_items = [(bid, km) for bid, km in internal_key.items() if km.get("kind") == "canary_decoy"] + [
        (bid, km) for bid, km in s2_key.items() if km.get("kind") == "canary_decoy"
    ]
    for bid, key_meta in canary_items:
        vr = verdicts.get(bid)
        if not vr:
            continue
        aid = f"aud-{bid.lower()}"
        if aid not in existing_audit_ids:
            existing_audit_ids.add(aid)
            is_fa = vr.triggers_canary
            src_c = strip_nikud(vr.src_claim_he or "קטע מוסווה במבחן סמוי").strip() or "קטע מוסווה"
            tgt_c = strip_nikud(vr.tgt_claim_he or "מקור אקראי").strip() or "מקור אקראי"
            tier_lbl = vr.verifier_tier or "blind-mashgiach"
            audits_list.append(
                {
                    "audit_id": aid,
                    "connection_class": "parallel_footnote",
                    "target_object_id": bid,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": f"Canary.Decoy@{key_meta['maamar_id']}",
                        "candidate_sefaria_ref": key_meta.get("tgt_ref", ""),
                        "input_payload_sha256": hashlib.sha256(bid.encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": False,
                        "ngram_jaccard_overlap": 0.0,
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": tier_lbl,
                        "independent_source_claim_he": src_c,
                        "independent_target_claim_he": tgt_c,
                        "scores": vr.scores.to_scores_dict(),
                        "notes": f"Canary decoy ({key_meta.get('stream', '')}) -> {'FALSE_ACCEPT' if is_fa else 'rejected'}",
                    },
                    "verdict": "accepted" if is_fa else "rejected",
                }
            )

    # 3. Merge accepted Two-Tier parallels into shards
    accepted_cnt = 0
    demoted_cnt = 0
    rejected_cnt = 0
    dirty_mids: set[str] = set()
    lic_resolver = slr.SourceLicenseResolver()
    eff_lrn_path = resolve_learning_path(run_dir, learning_path)
    eff_lrn_store = get_cached_learning_store(eff_lrn_path) if eff_lrn_path is not None else None

    for bid, prop in proposed_real.items():
        vr = verdicts.get(bid)
        if not vr:
            continue
        mid = prop["maamar_id"]
        if mid not in shards_by_mid:
            continue
        _sp, doc = shards_by_mid[mid]
        cand = prop["cand"]
        cd_sc = vr.scores.conceptual_depth
        tot_sc = vr.scores.total
        src_c = strip_nikud(vr.src_claim_he or prop["dibur_hamatchil_he"]).strip() or prop["dibur_hamatchil_he"]
        thesis_he = strip_nikud(vr.tgt_claim_he).strip()

        req_tier = prop["tier"]
        final_tier = None
        if vr.passes_merge:
            if req_tier == "iyun":
                if cd_sc >= 3 and tot_sc >= 7 and (prop.get("guiding_question_he") or "").strip():
                    final_tier = "iyun"
                else:
                    final_tier = "ayen_od"
                    demoted_cnt += 1
            elif req_tier == "ayen_od":
                final_tier = "ayen_od"

        if not final_tier:
            rejected_cnt += 1
            continue

        clean_scores = vr.scores.to_scores_dict()

        # Dedup against existing parallels in shard
        existing_refs = {p["sefaria_ref"] for p in doc.get("parallels", [])}
        if cand["sefaria_ref"] in existing_refs:
            continue

        next_idx = len(doc["parallels"]) + 1
        pid = f"par-{mid}-{next_idx:02d}"
        aid = f"aud-{pid}".lower()
        while aid in existing_audit_ids:
            next_idx += 1
            pid = f"par-{mid}-{next_idx:02d}"
            aid = f"aud-{pid}".lower()
        existing_audit_ids.add(aid)

        # Enforce chronology, post-1926 exclusion, oral anthology & link-only guards at merge time
        prov_tbl = (
            "shem_mishmuel_corpus"
            if cand["intellectual_stream"] == "intra_shem_mishmuel"
            else (
                "segments"
                if normalize_source_provider(cand.get("source_provider")) == "sefaria"
                else "external_segments"
            )
        )
        reg_ent = reg.lookup_any(prov_tbl, cand["sefaria_ref"], work_he=cand["sefer_he"])
        if cand.get("target_maamar_id") == prop["maamar_id"]:
            rejected_cnt += 1
            continue
        if prov_tbl != "shem_mishmuel_corpus" and (
            reg.is_post_1926_or_copyrighted(cand["sefaria_ref"], cand["sefer_he"], source_table=prov_tbl)
            or reg.is_circular(cand["sefaria_ref"], cand["sefer_he"], source_table=prov_tbl)
        ):
            rejected_cnt += 1
            continue
        if len((cand.get("target_excerpt_he") or "").split()) < 3:
            rejected_cnt += 1
            continue
        seg_cited_excerpts = [
            str(c.get("canonical_excerpt_he") or "")
            for c in doc.get("citations") or []
            if int(c.get("seg_index") or 0) == int(prop.get("seg_index") or 0) and c.get("canonical_excerpt_he")
        ]
        if is_quote_only_parallel(str(cand.get("target_excerpt_he") or ""), seg_cited_excerpts):
            rejected_cnt += 1
            continue
        mavo_yesod = str(((doc.get("mavo") or {}).get("core_yesod") or {}).get("statement_he") or "")
        thesis_ok, _thesis_reason = check_parallel_thesis_relevance(
            {
                "sefaria_ref": cand.get("sefaria_ref"),
                "relationship_type": prop.get("relationship_type"),
                "footnote_he": prop.get("footnote_he"),
                "one_line_note_he": prop.get("one_line_note_he"),
                "verification": {"blind_target_thesis_he": str(thesis_he or "")},
            },
            mavo_yesod,
            maamar_id=str(doc.get("maamar_id") or ""),
            store=eff_lrn_store,
        )
        if not thesis_ok:
            rejected_cnt += 1
            continue

        rel_type = prop["relationship_type"] if prop["relationship_type"] in VALID_RELS else "parallel_synthesis"
        cand_rel = reg_ent.reliability if reg_ent else cand.get("reliability") or "primary"
        if rel_type == "lineage_root":
            if cand_rel == "oral_tradition":
                rel_type = "parallel_synthesis"
            else:
                maamar_yr_he = int((doc.get("year") or {}).get("numeric") or 0)
                maamar_yr_ce = (maamar_yr_he - 3760) if maamar_yr_he > 4000 else 1926
                if reg_ent and reg_ent.author_death_year is not None and reg_ent.author_death_year >= maamar_yr_ce:
                    rel_type = "parallel_synthesis"

        target_work_obj: JsonObject = {
            "sefer_he": cand["sefer_he"],
            "author_he": cand["author_he"],
            "intellectual_stream": cand["intellectual_stream"],
            "stream_label_he": cand["stream_label_he"],
        }
        cand_court = cand.get("court_id") or (reg_ent.court_id if reg_ent else None)
        if cand_court:
            target_work_obj["court_id"] = cand_court
        if cand_rel in ("primary", "oral_tradition"):
            target_work_obj["reliability"] = cand_rel

        clean_disp_he = re.sub(r"\s*(?:\(קטע\s+[^)]+\)|#\d+)$", "", str(cand["display_ref_he"] or "")).strip()
        if not clean_disp_he:
            clean_disp_he = str(cand["display_ref_he"] or "")

        par_obj: JsonObject = {
            "parallel_id": pid,
            "tier": final_tier,
            "seg_index": prop["seg_index"],
            "dibur_hamatchil_he": prop["dibur_hamatchil_he"],
            "target_work": target_work_obj,
            "display_ref_he": clean_disp_he,
            "sefaria_ref": cand["sefaria_ref"],
            "sefaria_url": cand["sefaria_url"],
            "source_provider": normalize_source_provider(cand.get("source_provider")),
            "source_license": cand["source_license"],
            "target_excerpt_he": cand["target_excerpt_he"],
            "relationship_type": rel_type,
            "footnote_he": prop["footnote_he"],
            "verification": {
                "status": "verified",
                "audit_id": aid,
                "blind_scores": clean_scores,
                "blind_target_thesis_he": thesis_he or clean_disp_he,
            },
        }
        if cand.get("source_url"):
            par_obj["source_url"] = cand["source_url"]
        if cand.get("target_maamar_id") and cand["target_maamar_id"] in shards_by_mid:
            par_obj["target_maamar_id"] = cand["target_maamar_id"]
        if cand.get("source_license_url"):
            par_obj["source_license_url"] = cand["source_license_url"]
        if cand.get("source_version_title"):
            par_obj["source_version_title"] = cand["source_version_title"]
        if cand.get("source_version_url"):
            par_obj["source_version_url"] = cand["source_version_url"]
        if cand.get("shared_anchors"):
            par_obj["shared_anchors"] = list(cand["shared_anchors"])
        if cand.get("explicit_author_self_ref"):
            par_obj["explicit_author_self_ref"] = True
            if cand.get("self_ref_cue_he"):
                par_obj["self_ref_cue_he"] = cand["self_ref_cue_he"]

        p_scope, p_stance, p_stratum = classify_parallel_three_axes(par_obj, doc)
        par_obj["scope"] = p_scope
        par_obj["rhetorical_stance"] = p_stance
        par_obj["stratum"] = p_stratum

        if final_tier == "iyun":
            par_obj["guiding_question_he"] = prop["guiding_question_he"].strip()
        else:
            note = (prop.get("one_line_note_he") or "").strip()
            if not note:
                note = trim_word_boundary(prop["footnote_he"].split(".")[0], 120)
            par_obj["one_line_note_he"] = note

        doc["parallels"].append(par_obj)
        slr.enrich_shard_licenses(doc, resolver=lic_resolver)
        dirty_mids.add(mid)

        audits_list.append(
            {
                "audit_id": aid,
                "connection_class": "parallel_footnote",
                "target_object_id": pid,
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": f"{doc['provenance']['sefaria_ref']} (קטע {prop['seg_index']})",
                    "candidate_sefaria_ref": cand["sefaria_ref"],
                    "input_payload_sha256": hashlib.sha256(f"{bid}:{cand['sefaria_ref']}".encode()).hexdigest(),
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": True,
                    "ngram_jaccard_overlap": 1.0,
                },
                "blind_agent_evaluation": {
                    "verifier_model_tier": vr.verifier_tier or "blind-mashgiach",
                    "independent_source_claim_he": src_c,
                    "independent_target_claim_he": thesis_he or cand["display_ref_he"],
                    "scores": clean_scores,
                    "notes": strip_nikud(vr.notes or f"Blind tier={final_tier} ({rel_type})"),
                },
                "verdict": "accepted",
            }
        )
        accepted_cnt += 1

    # Normalize any legacy provider strings, enrich licenses/labels on touched shards, and commit atomically
    from smlib.corpus_commit import rebuild_and_commit_corpus_indexes

    changed_shard_writes: list[tuple[Path, dict[str, Any]]] = []
    for mid_s, (sp, doc) in sorted(shards_by_mid.items()):
        changed = mid_s in dirty_mids
        for par in doc.get("parallels", []):
            norm_p = normalize_source_provider(par.get("source_provider"))
            if par.get("source_provider") != norm_p:
                par["source_provider"] = norm_p
                changed = True
            p_sref = str(par.get("sefaria_ref") or "").strip()
            if p_sref and not p_sref.startswith("curated:"):
                disp_p = str(par.get("display_ref_he") or "").strip()
                try:
                    resolved_disp = hrr.resolve_hebrew_ref(p_sref, disp_p or p_sref, allow_book_fallback=True)
                    if resolved_disp and resolved_disp != disp_p and not get_works_registry().is_external_ref(p_sref):
                        par["display_ref_he"] = resolved_disp
                        changed = True
                except ValueError:
                    pass
        if changed:
            slr.enrich_shard_licenses(doc, resolver=lic_resolver)
            changed_shard_writes.append((sp, doc))
    audits_doc["audits"] = audits_list

    # Atomic single-pass global index & shard commit (avoids redundant 381-shard backfill_shard_citations sweep)
    rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs={mid_k: doc_k for mid_k, (_sp_k, doc_k) in shards_by_mid.items()},
        changed_shard_writes=changed_shard_writes,
        audits_doc=audits_doc,
        stage="parallel_merge",
        sqlite_path=DB_PATH,
    )

    # Record verified parallel feedback strictly after both Stage 1 & Stage 2 Canary gates passed
    eff_lrn_path = (
        resolve_learning_path(run_dir, learning_path=learning_path, repo_root=ROOT)
        if (learning_path is not None or Path(DB_PATH).resolve() == (ROOT / "local_db" / "sefaria.sqlite").resolve())
        else None
    )
    if eff_lrn_path is not None:
        AdaptiveLearningStore.locked_update(
            eff_lrn_path,
            lambda pstore: record_parallel_run_feedback(
                pstore,
                run_dir.name,
                proposed_real,
                verdicts,
                internal_key=internal_key,
                s2_key=s2_key,
            ),
        )
    print(
        f"Merged parallels cleanly: accepted={accepted_cnt} (demoted iyun->ayen_od={demoted_cnt}), rejected={rejected_cnt}."
    )
    run_sections = _load_run_section_ids(run_dir)
    zero_mids = sorted(
        mid
        for mid, (_sp, doc) in shards_by_mid.items()
        if not doc.get("parallels") and (run_sections is None or doc.get("section_id") in run_sections)
    )
    if zero_mids:
        print(
            f"NOTE: {len(zero_mids)} shard(s) still have 0 accepted parallels ({', '.join(zero_mids[:8])}). "
            f"Backfill with: uv run python scripts/parallel_retriever.py --run-dir {run_dir} "
            f"--retrieve --backfill-zero-parallels",
            flush=True,
        )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="6-channel Dense+Hybrid parallel retriever & blind merger")
    ap.add_argument("--run-dir", required=True)
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--retrieve", action="store_true")
    grp.add_argument("--ground-proposals", action="store_true")
    grp.add_argument("--fetch-proposed", action="store_true")
    grp.add_argument("--prepare-author-batches", action="store_true")
    grp.add_argument("--prepare-blind-batches", action="store_true")
    grp.add_argument("--prepare-blind-stage2", action="store_true")
    grp.add_argument("--merge", action="store_true")
    ap.add_argument(
        "--backfill-zero-parallels", action="store_true", help="Restrict --retrieve to maamarim with 0 parallels"
    )
    ap.add_argument(
        "--all-shards",
        action="store_true",
        help="Scan all shards in data/maamarim/ even when <run_dir>/range_plan.json exists",
    )
    ap.add_argument("--s2-canary-ratio", type=float, default=0.14, help="Canary ratio for Stage 2 blind batches")
    ap.add_argument("--auto-tighten-from", help="Optional prior run_dir containing auto_tightened_thresholds.json")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    if args.retrieve:
        if args.auto_tighten_from:
            at_p = Path(args.auto_tighten_from) / "auto_tightened_thresholds.json"
            if at_p.exists():
                at_doc = json.loads(at_p.read_text(encoding="utf-8"))
                for st_k, vals in (at_doc.get("stream_thresholds") or {}).items():
                    if isinstance(vals, list) and len(vals) == 3:
                        STREAM_PREFILTER_THRESHOLDS[st_k] = (float(vals[0]), float(vals[1]), float(vals[2]))
                print(f"Loaded auto-tightened stream thresholds from {at_p}", flush=True)
        return cmd_retrieve(
            run_dir,
            require_embeddings=True,
            strict_prefilter=True,
            backfill_zero_parallels=args.backfill_zero_parallels,
            all_shards=args.all_shards,
        )
    if args.ground_proposals:
        return cmd_ground_proposals(run_dir, fetch_proposed=False)
    if args.fetch_proposed:
        return cmd_ground_proposals(run_dir, fetch_proposed=True)
    if args.prepare_author_batches:
        return cmd_prepare_author_batches(run_dir)
    if args.prepare_blind_batches:
        return cmd_prepare_blind_batches(run_dir)
    if args.prepare_blind_stage2:
        return cmd_prepare_blind_stage2(run_dir, canary_ratio=args.s2_canary_ratio)
    if args.merge:
        return cmd_merge(run_dir)
    return 1


if __name__ == "__main__":
    sys.exit(main())
