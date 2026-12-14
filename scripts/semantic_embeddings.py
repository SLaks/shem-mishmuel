#!/usr/bin/env python3
"""
Local CPU Dense Semantic Embeddings (`intfloat/multilingual-e5-small`) for Shem MiShmuel.

Strict Isolation Design:
  All ML imports (`numpy`, `torch`, `sentence_transformers`) happen lazily inside helper
  functions so stdlib-only scripts (`scripts/validate_data.py`, CI deploy workflows) can
  never fail even if optional ML packages are absent.

Storage Format:
  SQLite table `passage_embeddings` in `local_db/sefaria.sqlite`:
    - source_table: 'segments' | 'external_segments' | 'shem_mishmuel_corpus'
    - ref_key:      primary key in the corresponding table
    - stream:       one of the 9 schema intellectual_stream enums
    - work_key:     normalized sefer key (for per-sefer caps & deduplication)
    - vec:          L2-normalized float16 vector (384 dims * 2 bytes = 768 bytes)

CLI Modes:
  --download-model  Download `intfloat/multilingual-e5-small` into local HF cache (requires network)
  --build           Encode eligible passages in batches with progress/ETA logging (offline local cache only)
  --stats           Print current embedding counts per source table and stream
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.blind import gate  # noqa: E402
from smlib.citation_matcher import calibrated_dense_min_score  # noqa: E402
from smlib.hebrew_text import DIACRITICS_RE, HTML_TAG_RE, strip_diacritics, trim_word_boundary  # noqa: E402
from smlib.io import (  # noqa: E402
    bump_sqlite_corpus_epoch,
    ensure_sefaria_indexes,
    get_sqlite_corpus_epoch,
    open_sqlite,
)
from smlib.logging_utils import get_logger  # noqa: E402
from smlib.schemas import RerankSliceKey  # noqa: E402
from smlib.work_matcher import canonical_work_key  # noqa: E402
from smlib.works_registry import get_works_registry  # noqa: E402

log = get_logger("semantic_embeddings")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
DEFAULT_QUERY_CACHE_PATH = ROOT / "local_db" / "query_embedding_cache.sqlite"
REGISTRY_PATH = ROOT / "local_db" / "authority_cues_registry.json"
MODEL_PROFILES: dict[str, dict[str, Any]] = {
    "ein-mishpat-ai-1.7b": {
        "model_name": "ai-arie/ein-mishpat-ai-1.7b",
        "embed_dim": 2048,
        "max_seq_length": 320,
        "chunk_words": 320,
        "chunk_stride": 240,
        "schema_version": "2",
        "use_e5_prefix": False,
        "citation_min_score": 0.28,
        "selfref_min_score": 0.40,
        "topic_merge_min_score": 0.82,
        "topic_related_min_score": 0.55,
        "prompt_map": {
            "parallels": "parallels",
            "sources": "sources_of_ruling",
            "related": "related",
        },
    },
    "neodictabert-bilingual-embed": {
        "model_name": "dicta-il/neodictabert-bilingual-embed",
        "embed_dim": 768,
        "max_seq_length": 1024,
        "chunk_words": 280,
        "chunk_stride": 90,
        "schema_version": "2",
        "use_e5_prefix": False,
        "citation_min_score": 0.42,
        "selfref_min_score": 0.52,
        "topic_merge_min_score": 0.84,
        "topic_related_min_score": 0.62,
        "prompt_map": {},
    },
    "ein-mishpat-ai-0.6b": {
        "model_name": "ai-arie/ein-mishpat-ai-0.6b",
        "embed_dim": 1024,
        "max_seq_length": 512,
        "chunk_words": 220,
        "chunk_stride": 80,
        "schema_version": "2",
        "use_e5_prefix": False,
        "citation_min_score": 0.28,
        "selfref_min_score": 0.40,
        "topic_merge_min_score": 0.82,
        "topic_related_min_score": 0.55,
        "prompt_map": {
            "parallels": "parallels",
            "sources": "sources_of_ruling",
            "related": "related",
        },
    },
    "e5-small": {
        "model_name": "intfloat/multilingual-e5-small",
        "embed_dim": 384,
        "max_seq_length": 256,
        "chunk_words": 140,
        "chunk_stride": 40,
        "schema_version": "1",
        "use_e5_prefix": True,
        "citation_min_score": 0.72,
        "selfref_min_score": 0.74,
        "topic_merge_min_score": 0.88,
        "topic_related_min_score": 0.78,
        "prompt_map": {},
    },
}
DEFAULT_PROFILE_NAME = "ein-mishpat-ai-1.7b"
MODEL_NAME = MODEL_PROFILES[DEFAULT_PROFILE_NAME]["model_name"]
EMBED_DIM = int(MODEL_PROFILES[DEFAULT_PROFILE_NAME]["embed_dim"])


@dataclass(frozen=True)
class EmbeddingSearchConfig:
    """Immutable configuration controlling dense embedding encoding, storage, and search."""

    model_name: str = MODEL_NAME
    embed_dim: int = EMBED_DIM
    max_seq_length: int = 512
    chunk_words: int = 220
    chunk_stride: int = 80
    use_e5_prefix: bool = False
    debias_alpha: float = 0.5
    min_keep_debiased: float = 0.25
    min_keep_raw: float = 0.72
    citation_min_score: float = 0.28
    selfref_min_score: float = 0.40
    topic_merge_min_score: float = 0.82
    topic_related_min_score: float = 0.55
    dual_full_weight: float = 0.60
    dual_thesis_weight: float = 0.40
    block_size: int = 20_000
    schema_version: str = "2"
    prompt_map: dict[str, str] = field(default_factory=dict)


def config_for_profile(profile_name: str = DEFAULT_PROFILE_NAME) -> EmbeddingSearchConfig:
    prof = MODEL_PROFILES.get(profile_name)
    if prof is None:
        raise ValueError(f"Unknown embedding profile {profile_name!r}; expected one of {list(MODEL_PROFILES)}")
    dim_val = int(prof["embed_dim"])
    default_raw = float(calibrated_dense_min_score(dim_val, task="parallel"))
    return EmbeddingSearchConfig(
        model_name=str(prof["model_name"]),
        embed_dim=dim_val,
        max_seq_length=int(prof["max_seq_length"]),
        chunk_words=int(prof["chunk_words"]),
        chunk_stride=int(prof["chunk_stride"]),
        use_e5_prefix=bool(prof["use_e5_prefix"]),
        min_keep_raw=float(prof.get("min_keep_raw", default_raw)),
        citation_min_score=float(prof.get("citation_min_score", 0.28)),
        selfref_min_score=float(prof.get("selfref_min_score", 0.40)),
        topic_merge_min_score=float(prof.get("topic_merge_min_score", 0.82)),
        topic_related_min_score=float(prof.get("topic_related_min_score", 0.55)),
        schema_version=str(prof["schema_version"]),
        prompt_map=dict(prof.get("prompt_map") or {}),
    )


DEFAULT_CONFIG = config_for_profile(DEFAULT_PROFILE_NAME)

PRIORITY_CITATION_CORE_PREFIXES: tuple[str, ...] = (
    "Kuzari%",
    "Tikkunei Zohar%",
    "Ner Mitzvah%",
    "Netzach Yisrael%",
    "Gevurot Hashem%",
    "Tiferet Yisrael%",
    "Chiddushei Aggadot%",
    "Chidushei Aggadot%",
    "Gur Aryeh%",
    "Be'er HaGolah%",
    "Derech Chaim%",
    "Or Chadash%",
    "Netivot Olam%",
    "Sefer Yetzirah%",
    "Bereshit Rabbah%",
    "Shemot Rabbah%",
    "Vayikra Rabbah%",
    "Bamidbar Rabbah%",
    "Devarim Rabbah%",
    "Midrash Tanchuma%",
    "Pesikta%",
    "Pirkei DeRabbi Eliezer%",
    "Sha'ar HaPesukim%",
    "Sha'ar HaGilgulim%",
    "Sha'ar HaKavanot%",
    "Pri Etz Chaim%",
    "Etz Chaim%",
    "Likkutei Moharan%",
    "Kedushat Levi%",
    "Bnei Yissaschar%",
    "Sefat Emet%",
    "Ohr HaChaim%",
    "Alshich%",
    "Kli Yakar%",
    "Beit Yaakov%",
    "Mei HaShiloach%",
    "Peri Tzadik%",
)
PRIORITY_CITATION_ZOHAR_PREFIXES: tuple[str, ...] = ("Zohar%",)

HTML_RE = HTML_TAG_RE
NIKUD_RE = DIACRITICS_RE
WORK_CLEAN_RE = re.compile(r"[^a-zA-Z0-9\u05D0-\u05EA]+")
_BOILERPLATE_RE = re.compile(
    r"(?:^|\s)(?:"
    r"ויש\s+לומר\s+ד(?:הנה)?|ונראה\s+ל(?:באר|ומר)|והנה\s+(?:יש\s+להקשות|איתא|מבואר)|"
    r"איתא\s+בספרים\s+הקדושים|במה\s+שכתבתי\s+לעיל|עפ[\"״]י\s+מה\s+שכתוב|"
    r"על\s+דרך\s+האמור|ידוע\s+לדברי\s+המפרשים|וזה\s+ידוע"
    r")(?=\s|$)"
)


def _import_numpy() -> Any:
    import numpy as np

    return np


def _inference_context() -> Any:
    try:
        import torch

        return torch.inference_mode()
    except ImportError:
        import contextlib

        return contextlib.nullcontext()


def _import_ml() -> tuple[Any, Any, Any]:
    np = _import_numpy()
    import torch
    from sentence_transformers import SentenceTransformer

    return np, torch, SentenceTransformer


def _sqlite_cache_identity(con: sqlite3.Connection, count_sql: str, *extra: Any) -> tuple[Any, ...]:
    row_db = con.execute("PRAGMA database_list").fetchone()
    db_path = (row_db[2] if row_db and len(row_db) > 2 else "") or f"mem:{id(con)}"
    row_cnt = int(con.execute(count_sql).fetchone()[0])
    corpus_epoch = get_sqlite_corpus_epoch(con)
    return (db_path, corpus_epoch, row_cnt, *extra)


def ensure_embeddings_table(con: sqlite3.Connection) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS passage_embeddings (
            source_table TEXT NOT NULL,
            ref_key TEXT NOT NULL,
            stream TEXT NOT NULL,
            work_key TEXT NOT NULL,
            vec BLOB NOT NULL,
            PRIMARY KEY (source_table, ref_key)
        )"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_emb_table_stream ON passage_embeddings(source_table, stream)")
    con.execute(
        """CREATE TABLE IF NOT EXISTS passage_embeddings_chunks (
            source_table TEXT NOT NULL,
            ref_key TEXT NOT NULL,
            chunk_idx INTEGER NOT NULL,
            stream TEXT NOT NULL,
            work_key TEXT NOT NULL,
            vec BLOB NOT NULL,
            PRIMARY KEY (source_table, ref_key, chunk_idx)
        )"""
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS stream_centroids (
            stream TEXT PRIMARY KEY,
            count INTEGER NOT NULL,
            centroid BLOB NOT NULL
        )"""
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS embedding_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )"""
    )
    ensure_sefaria_indexes(con)


def _infer_existing_embed_dim(con: sqlite3.Connection) -> int | None:
    for tbl in ("passage_embeddings", "passage_embeddings_chunks"):
        has_tbl = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (tbl,),
        ).fetchone()
        if not has_tbl:
            continue
        row = con.execute(f"SELECT LENGTH(vec) FROM {tbl} LIMIT 1").fetchone()
        if row and row[0]:
            byte_len = int(row[0])
            if byte_len % 2 != 0:
                raise RuntimeError(f"Corrupt float16 vector length {byte_len} in {tbl}")
            return byte_len // 2
    return None


def write_embedding_meta(
    con: sqlite3.Connection,
    *,
    config: EmbeddingSearchConfig = DEFAULT_CONFIG,
    detected_dim: int | None = None,
) -> dict[str, str]:
    ensure_embeddings_table(con)
    dim_val = int(detected_dim if detected_dim is not None else config.embed_dim)
    if dim_val != config.embed_dim:
        raise RuntimeError(
            f"Cannot write embedding_meta: SQLite vector dim {dim_val} != configured dim {config.embed_dim}"
        )
    rows = {
        "model_name": config.model_name,
        "embed_dim": str(dim_val),
        "chunk_words": str(config.chunk_words),
        "chunk_stride": str(config.chunk_stride),
        "schema_version": config.schema_version,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    con.executemany(
        "INSERT OR REPLACE INTO embedding_meta(key, value) VALUES (?, ?)",
        list(rows.items()),
    )
    con.commit()
    return rows


def _validate_embedding_meta(
    con: sqlite3.Connection,
    *,
    config: EmbeddingSearchConfig = DEFAULT_CONFIG,
) -> None:
    has_tbl = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='embedding_meta'").fetchone()
    if not has_tbl:
        log.warning(
            "embedding_meta table is absent in SQLite; run `python scripts/semantic_embeddings.py --sync-meta`."
        )
        return
    meta = {k: v for k, v in con.execute("SELECT key, value FROM embedding_meta").fetchall()}
    if not meta:
        log.warning("embedding_meta table is empty in SQLite; run `python scripts/semantic_embeddings.py --sync-meta`.")
        return
    db_model = meta.get("model_name")
    if db_model and db_model != config.model_name:
        raise RuntimeError(f"Embedding model mismatch: db={db_model!r} expected={config.model_name!r}")
    db_dim_raw = meta.get("embed_dim")
    if db_dim_raw is not None and int(db_dim_raw) != config.embed_dim:
        raise RuntimeError(f"Embedding dimension mismatch: db={db_dim_raw!r} expected={config.embed_dim!r}")


def cmd_sync_meta(config: EmbeddingSearchConfig = DEFAULT_CONFIG) -> int:
    if not DB_PATH.exists():
        print(f"Database not found: {DB_PATH}")
        return 1
    with open_sqlite(DB_PATH) as con:
        ensure_embeddings_table(con)
        detected = _infer_existing_embed_dim(con)
        rows = write_embedding_meta(con, config=config, detected_dim=detected)
        print(
            f"Synchronized embedding_meta in {DB_PATH}: "
            f"model={rows['model_name']}, embed_dim={rows['embed_dim']}, "
            f"chunk={rows['chunk_words']}/{rows['chunk_stride']}."
        )
    return 0


def get_db_embedding_config(
    con: sqlite3.Connection, fallback: EmbeddingSearchConfig = DEFAULT_CONFIG
) -> EmbeddingSearchConfig:
    """Read active model profile from SQLite `embedding_meta`, falling back to inferred vector dim."""
    has_meta = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='embedding_meta'").fetchone()
    meta = {k: v for k, v in con.execute("SELECT key, value FROM embedding_meta").fetchall()} if has_meta else {}
    db_model = meta.get("model_name") or ""
    db_dim_raw = meta.get("embed_dim")
    inferred_dim = int(db_dim_raw) if db_dim_raw else _infer_existing_embed_dim(con)
    for prof_name, prof in MODEL_PROFILES.items():
        if db_model and db_model == prof["model_name"]:
            return config_for_profile(prof_name)
        if not db_model and inferred_dim and int(prof["embed_dim"]) == inferred_dim:
            return config_for_profile(prof_name)
    if inferred_dim and inferred_dim != fallback.embed_dim:
        is_e5 = "e5" in db_model.lower()
        return EmbeddingSearchConfig(
            model_name=db_model or fallback.model_name,
            embed_dim=inferred_dim,
            max_seq_length=fallback.max_seq_length,
            chunk_words=int(meta.get("chunk_words") or fallback.chunk_words),
            chunk_stride=int(meta.get("chunk_stride") or fallback.chunk_stride),
            use_e5_prefix=is_e5,
            citation_min_score=0.72 if is_e5 else 0.28,
            selfref_min_score=0.74 if is_e5 else 0.40,
            topic_merge_min_score=0.88 if is_e5 else 0.82,
            topic_related_min_score=0.78 if is_e5 else 0.55,
            schema_version=str(meta.get("schema_version") or fallback.schema_version),
        )
    return fallback


def has_embeddings(con: sqlite3.Connection) -> bool:
    row = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='passage_embeddings'").fetchone()
    if not row:
        return False
    cnt = con.execute("SELECT COUNT(*) FROM passage_embeddings").fetchone()[0]
    return cnt > 0


def has_chunk_embeddings(con: sqlite3.Connection) -> bool:
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='passage_embeddings_chunks'"
    ).fetchone()
    if not row:
        return False
    cnt = con.execute("SELECT COUNT(*) FROM passage_embeddings_chunks").fetchone()[0]
    return cnt > 0


def clean_passage_text(
    text: str,
    max_chars: int = 1100,
    strip_boilerplate: bool = True,
    header_prefix: str = "",
) -> str:
    s = re.sub(r"<br\s*/?>", " ", str(text or ""))
    s = HTML_RE.sub("", s)
    s = s.replace("&nbsp;", " ").replace("&thinsp;", " ")
    s = strip_diacritics(s)
    if strip_boilerplate:
        s = _BOILERPLATE_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if header_prefix:
        hdr_clean = strip_diacritics(header_prefix).strip()
        if hdr_clean and not s.startswith(hdr_clean):
            s = f"{hdr_clean}: {s}"
    return s[:max_chars]


_DISCOURSE_TRANSITION_CUES: tuple[str, ...] = (
    "והנה",
    "ויש להבין",
    "ואינו מובן",
    "ונראה לפרש",
    "ונראה לומר",
    "ובזה יובן",
    "עוד יש לדקדק",
    "אמנם",
    "מעתה",
    "נמצא",
)
_BOLD_OPEN_RE = re.compile(r"^\s*<b>", re.I)


def _compute_paren_depths(words: list[str]) -> list[int]:
    """Track cumulative parenthesis depth *after* each word to avoid splitting inside locators."""
    depths: list[int] = []
    d = 0
    for w in words:
        d = max(0, d + w.count("(") - w.count(")"))
        depths.append(d)
    return depths


def _starts_discourse_transition(words: list[str], idx: int) -> bool:
    if idx < 0 or idx >= len(words):
        return False
    probe = " ".join(strip_diacritics(words[j]).strip(".,;:!?()[]\"״'׳") for j in range(idx, min(len(words), idx + 3)))
    return any(probe == cue or probe.startswith(cue + " ") for cue in _DISCOURSE_TRANSITION_CUES)


def split_sliding_word_chunks(
    text: str,
    window_words: int = 140,
    stride_words: int = 40,
    *,
    respect_boundaries: bool = True,
) -> list[str]:
    """Split normalized passage into overlapping windows snapped to Rabbinic discourse/sentence boundaries (`Patot` Pass-2)."""
    words = text.split()
    n = len(words)
    if n <= window_words:
        return [text] if words else []

    depths = _compute_paren_depths(words) if respect_boundaries else []
    chunks: list[str] = []
    step = max(1, stride_words)
    overlap = max(0, window_words - step)
    start = 0
    while start < n:
        raw_end = min(n, start + window_words)
        end_idx = raw_end
        if respect_boundaries and raw_end < n:
            min_end = min(raw_end, start + max(16, int(window_words * 0.60)))
            tier1 = -1
            tier2 = -1
            for k in range(raw_end, min_end - 1, -1):
                if depths[k - 1] > 0:
                    continue
                prev_w = words[k - 1]
                if prev_w.endswith((".", ":", ";", "?", "!", "—")) or _starts_discourse_transition(words, k):
                    tier1 = k
                    break
                if tier2 == -1 and prev_w.endswith(","):
                    tier2 = k
            if tier1 != -1:
                end_idx = tier1
            elif tier2 != -1:
                end_idx = tier2

        win = words[start:end_idx]
        if len(win) < 20 and chunks:
            break
        chunks.append(" ".join(win))
        if end_idx >= n:
            break

        if step >= window_words:
            next_start = end_idx
        else:
            next_start = max(start + 1, end_idx - overlap)
            if respect_boundaries:
                snap_hi = min(end_idx, next_start + 12)
                for k in range(next_start, snap_hi):
                    if (
                        k > 0
                        and depths[k - 1] == 0
                        and (words[k - 1].endswith((".", ":", ";", "?", "!")) or _starts_discourse_transition(words, k))
                    ):
                        next_start = k
                        break
        if next_start <= start:
            next_start = start + 1
        start = next_start
    return chunks or [text]


def normalize_work_key(label: str) -> str:
    return WORK_CLEAN_RE.sub("_", (label or "").strip().lower()).strip("_")[:64] or "unknown"


def _ext_stream_for_work(work_he: str, ext_ref: str, provider: str = "") -> tuple[str, int] | None:
    """
    Map prioritized `external_segments.work_he` rows to `(intellectual_stream, min_words)`
    via the canonical `local_db/works_registry.json`.
    Returns None for circular, post-1926, copyrighted, or low-yield/noisy external texts.
    """
    reg = get_works_registry()
    prov = (provider or "").strip().lower()
    if not prov and ":" in (ext_ref or ""):
        pfx = ext_ref.split(":", 1)[0].strip().lower()
        prov = {"dicta": "dicta_library", "wikisource": "wikisource_he"}.get(pfx, pfx)
    ent = reg.lookup_external(prov or "otzaria", ext_ref, work_he=work_he)
    if ent is not None:
        if ent.is_circular() or ent.is_post_1926_or_copyrighted():
            return None
        return (ent.intellectual_stream, ent.min_words_embed)
    return None


def _group_section_bounded_passages(
    con: sqlite3.Connection,
    sref: str,
    he_text: str,
    max_chars: int = 1350,
    min_self_words: int = 75,
) -> str:
    """
    Section-bounded (`patot`) grouping: when a Sefaria segment is shorter than `min_self_words`,
    safely append sibling segments `:N+1`, `:N+2` within the SAME section (never crossing
    chapter/section boundaries) up to `max_chars` so 512-token models see full discourse context.
    """
    ct = clean_passage_text(he_text, max_chars=max_chars)
    words = ct.split()
    if len(words) >= min_self_words or len(ct) >= max_chars - 120:
        return ct
    m = re.match(r"^(.*:)(\d+)$", sref or "")
    if not m:
        return ct
    base_prefix, seg_num = m.group(1), int(m.group(2))
    nxt_refs = [f"{base_prefix}{seg_num + 1}", f"{base_prefix}{seg_num + 2}"]
    placeholders = ",".join("?" for _ in nxt_refs)
    rows = dict(
        con.execute(
            f"SELECT sefaria_ref, he_text FROM segments WHERE sefaria_ref IN ({placeholders})",
            tuple(nxt_refs),
        ).fetchall()
    )
    parts = [ct]
    cur_len = len(ct)
    for nr in nxt_refs:
        if nr not in rows:
            break
        raw_nxt = str(rows[nr] or "")
        if _BOLD_OPEN_RE.match(raw_nxt):
            break
        nxt_c = clean_passage_text(raw_nxt, max_chars=max_chars)
        if not nxt_c:
            continue
        if cur_len + 1 + len(nxt_c) > max_chars:
            rem = max_chars - cur_len - 1
            if rem >= 120:
                parts.append(trim_word_boundary(nxt_c, rem))
            break
        parts.append(nxt_c)
        cur_len += 1 + len(nxt_c)
        if len(" ".join(parts).split()) >= 190:
            break
    return " ".join(parts).strip()


def _select_passages_to_encode(
    con: sqlite3.Connection,
    max_ext_per_work: int = 1200,
    max_chars: int = 1350,
    budget_tier: str = "full",
) -> list[tuple[str, str, str, str, str]]:
    """
    Return balanced, co-citation-prioritized list of `(source_table, ref_key, stream, work_key, clean_text)`
    not yet embedded. Deduplicates `external_segments` across providers and applies section-bounded
    (`patot`) neighbor context on short `segments`.
    """
    existing = {(r[0], r[1]) for r in con.execute("SELECT source_table, ref_key FROM passage_embeddings")}
    tasks: list[tuple[str, str, str, str, str]] = []

    # 1. Full 9-volume Shem MiShmuel corpus (high priority, always encode all)
    has_sm = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'").fetchone()
    if has_sm:
        for u_ref, sec_title, he_text in con.execute(
            "SELECT unit_ref, section_title_he, he_text FROM shem_mishmuel_corpus ORDER BY unit_ref"
        ):
            if ("shem_mishmuel_corpus", u_ref) in existing:
                continue
            ct = clean_passage_text(he_text, max_chars=max_chars)
            if len(ct.split()) >= 12:
                tasks.append(
                    (
                        "shem_mishmuel_corpus",
                        u_ref,
                        "intra_shem_mishmuel",
                        normalize_work_key(sec_title or "shem_mishmuel"),
                        ct,
                    )
                )

    # 2. Balanced multi-stream Sefaria segments prioritized by co-citation frequency & substance
    cocite_freq = dict(con.execute("SELECT target_ref, COUNT(*) FROM cocitations GROUP BY target_ref").fetchall())
    if budget_tier == "core":
        seg_stream_budgets = {
            "sochatchov_avnei_nezer": 500,
            "kotzk_gur_peshischa": 700,
            "izhbitz_radzin_lublin": 700,
            "classic_chassidus": 850,
            "maharal": 700,
            "parshanut_aggadah": 550,
            "kabbalah_rishonim": 500,
            "lomdus_halacha": 300,
            "mussar_machshavah": 300,
            "intra_shem_mishmuel": 0,
        }
        seg_work_caps = {
            "sochatchov_avnei_nezer": 500,
            "kotzk_gur_peshischa": 450,
            "izhbitz_radzin_lublin": 450,
            "maharal": 220,
            "classic_chassidus": 140,
            "parshanut_aggadah": 120,
            "lomdus_halacha": 100,
            "kabbalah_rishonim": 100,
            "mussar_machshavah": 150,
        }
    else:
        seg_stream_budgets = {
            "sochatchov_avnei_nezer": 1500,
            "kotzk_gur_peshischa": 1500,
            "izhbitz_radzin_lublin": 2000,
            "maharal": 3500,
            "classic_chassidus": 3500,
            "parshanut_aggadah": 4000,
            "lomdus_halacha": 2500,
            "kabbalah_rishonim": 3000,
            "mussar_machshavah": 2500,
            "intra_shem_mishmuel": 0,  # Already 100% covered in shem_mishmuel_corpus
        }
        seg_work_caps = {
            "sochatchov_avnei_nezer": 1000,
            "kotzk_gur_peshischa": 900,
            "izhbitz_radzin_lublin": 900,
            "maharal": 600,
            "classic_chassidus": 350,
            "parshanut_aggadah": 300,
            "lomdus_halacha": 250,
            "kabbalah_rishonim": 220,
            "mussar_machshavah": 350,
        }
    seg_rows = con.execute(
        """SELECT sefaria_ref, book_he, category, intellectual_stream, word_count, he_text
           FROM segments
           WHERE word_count >= 22 AND category NOT IN ('tanach', 'bavli', 'yerushalmi')"""
    ).fetchall()
    seg_rows.sort(key=lambda r: (-cocite_freq.get(r[0], 0), -r[4], r[0]))
    seg_stream_cnts: dict[str, int] = {}
    seg_work_cnts: dict[tuple[str, str], int] = {}
    noisy_seg_prefixes = ("Rashi on ", "Shulchan Arukh", "Shulchan Aruch", "Magen Avraham", "Turei Zahav", "Ran on ")

    for sref, bk_he, _cat, stream, wc, he_text in seg_rows:
        st_id = stream or "kabbalah_rishonim"
        s_budget = seg_stream_budgets.get(st_id, 0)
        if seg_stream_cnts.get(st_id, 0) >= s_budget:
            continue
        if sref.startswith(noisy_seg_prefixes) and wc < 32:
            continue
        w_cap = 1500 if sref.startswith(("Chidushei Aggadot", "Chidushei Halachot")) else seg_work_caps.get(st_id, 220)
        w_key = normalize_work_key(bk_he)
        if seg_work_cnts.get((st_id, w_key), 0) >= w_cap:
            continue
        # Reserve quota globally (whether newly added or already embedded from previous partial run)
        seg_stream_cnts[st_id] = seg_stream_cnts.get(st_id, 0) + 1
        seg_work_cnts[(st_id, w_key)] = seg_work_cnts.get((st_id, w_key), 0) + 1
        if ("segments", sref) in existing:
            continue
        ct = _group_section_bounded_passages(con, sref, he_text, max_chars=max_chars)
        if len(ct.split()) >= 15:
            tasks.append(("segments", sref, st_id, w_key, ct))

    # 3. Prioritized & deduplicated external_segments with per-stream & per-work caps
    prov_rank = {"otzaria": 0, "wikisource_he": 1, "dicta_library": 2}
    meta_by_ext: dict[str, tuple[str, int]] = {}
    has_meta = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'"
    ).fetchone()
    if has_meta:
        for er, shdr, is_dup in con.execute(
            "SELECT ext_ref, siman_header_he, is_duplicate FROM external_segments_meta"
        ):
            meta_by_ext[er] = (shdr or "", int(is_dup or 0))

    ext_rows = con.execute(
        """SELECT ext_ref, provider, work_he, word_count, he_text
           FROM external_segments
           WHERE word_count >= 22"""
    ).fetchall()
    ext_rows.sort(key=lambda r: (prov_rank.get(r[1], 9), -r[3], r[0]))

    if budget_tier == "core":
        ext_stream_budgets = {
            "sochatchov_avnei_nezer": 650,
            "kotzk_gur_peshischa": 420,
            "izhbitz_radzin_lublin": 330,
            "classic_chassidus": 420,
            "lomdus_halacha": 130,
            "kabbalah_rishonim": 100,
            "mussar_machshavah": 50,
            "maharal": 50,
            "parshanut_aggadah": 50,
        }
        ext_work_caps = {
            "sochatchov_avnei_nezer": min(max_ext_per_work, 350),
            "kotzk_gur_peshischa": min(max_ext_per_work, 220),
            "izhbitz_radzin_lublin": min(max_ext_per_work, 180),
            "classic_chassidus": min(max_ext_per_work, 140),
            "lomdus_halacha": min(max_ext_per_work, 100),
            "kabbalah_rishonim": min(max_ext_per_work, 100),
            "mussar_machshavah": min(max_ext_per_work, 100),
            "parshanut_aggadah": min(max_ext_per_work, 100),
            "maharal": min(max_ext_per_work, 100),
        }
    else:
        ext_stream_budgets = {
            "sochatchov_avnei_nezer": 2400,
            "kotzk_gur_peshischa": 1500,
            "lomdus_halacha": 1200,
            "classic_chassidus": 1500,
            "kabbalah_rishonim": 600,
            "mussar_machshavah": 500,
            "parshanut_aggadah": 400,
            "maharal": 400,
            "izhbitz_radzin_lublin": 1200,
        }
        ext_work_caps = {
            "sochatchov_avnei_nezer": min(max_ext_per_work, 1200),
            "kotzk_gur_peshischa": min(max_ext_per_work, 550),
            "lomdus_halacha": min(max_ext_per_work, 400),
            "classic_chassidus": min(max_ext_per_work, 300),
            "kabbalah_rishonim": min(max_ext_per_work, 250),
            "mussar_machshavah": min(max_ext_per_work, 400),
            "parshanut_aggadah": min(max_ext_per_work, 400),
            "maharal": min(max_ext_per_work, 400),
            "izhbitz_radzin_lublin": min(max_ext_per_work, 300),
        }

    seen_ext_dedup: set[tuple[str, str]] = set()
    ext_stream_cnts: dict[str, int] = {}
    ext_work_cnts: dict[str, int] = {}

    for ext_ref, prov, work_he, wc, he_text in ext_rows:
        shdr, is_dup = meta_by_ext.get(ext_ref, ("", 0))
        if is_dup == 1:
            continue
        mapped = _ext_stream_for_work(work_he, ext_ref, provider=prov)
        if not mapped:
            continue
        stream, min_w = mapped
        if wc < min_w:
            continue
        w_base = re.sub(r"\s+(חלק\s+[א-ת]|אורח חיים|יורה דעה|אבן העזר|חושן משפט).*", "", work_he).strip()
        w_key = normalize_work_key(w_base)
        ct = clean_passage_text(he_text, max_chars=max_chars, header_prefix=shdr)
        sig = hashlib.md5(ct[:160].encode("utf-8")).hexdigest()[:12]
        if (w_key, sig) in seen_ext_dedup:
            continue
        seen_ext_dedup.add((w_key, sig))

        if ext_stream_cnts.get(stream, 0) >= ext_stream_budgets.get(stream, 400):
            continue
        if ext_work_cnts.get(w_key, 0) >= ext_work_caps.get(stream, 250):
            continue
        ext_stream_cnts[stream] = ext_stream_cnts.get(stream, 0) + 1
        ext_work_cnts[w_key] = ext_work_cnts.get(w_key, 0) + 1

        if ("external_segments", ext_ref) in existing:
            continue
        tasks.append(("external_segments", ext_ref, stream, w_key, ct))

    if budget_tier == "core":
        stream_order = (
            "intra_shem_mishmuel",
            "sochatchov_avnei_nezer",
            "kotzk_gur_peshischa",
            "izhbitz_radzin_lublin",
            "classic_chassidus",
            "maharal",
            "parshanut_aggadah",
            "kabbalah_rishonim",
            "lomdus_halacha",
            "mussar_machshavah",
        )
        by_stream: dict[str, list[tuple[str, str, str, str, str]]] = {}
        for row in tasks:
            by_stream.setdefault(row[2], []).append(row)
        for st_list in by_stream.values():
            st_list.sort(key=lambda r: len(r[4]))
        ordered_streams = [s for s in stream_order if s in by_stream] + sorted(
            s for s in by_stream if s not in stream_order
        )
        interleaved: list[tuple[str, str, str, str, str]] = []
        offsets = {s: 0 for s in ordered_streams}
        batch_slice = 16
        while True:
            progressed = False
            for s in ordered_streams:
                pos = offsets[s]
                lst = by_stream[s]
                if pos < len(lst):
                    interleaved.extend(lst[pos : pos + batch_slice])
                    offsets[s] = pos + batch_slice
                    progressed = True
            if not progressed:
                break
        return interleaved

    tasks.sort(key=lambda r: len(r[4]))
    return tasks


def _load_model(
    config: EmbeddingSearchConfig = DEFAULT_CONFIG,
    local_files_only: bool = True,
) -> Any:
    _np, torch, SentenceTransformer = _import_ml()
    torch.set_num_threads(max(1, min(16, os.cpu_count() or 14)))
    load_kw: dict[str, Any] = {"device": "cpu", "local_files_only": local_files_only}
    if not config.use_e5_prefix:
        load_kw["model_kwargs"] = {"dtype": torch.float32}
    model = SentenceTransformer(config.model_name, **load_kw)
    model.max_seq_length = config.max_seq_length
    prompts = getattr(model, "prompts", None)
    if isinstance(prompts, dict) and prompts:
        log.info(
            "Loaded %s (dim=%d, max_seq=%d, prompts=%s)",
            config.model_name,
            config.embed_dim,
            config.max_seq_length,
            sorted(prompts.keys()),
        )
    return model


def _resolve_prompt_name(
    model: Any,
    prompt_kind: str = "parallels",
    *,
    config: EmbeddingSearchConfig | None = None,
) -> str | None:
    prompts = getattr(model, "prompts", None)
    if not isinstance(prompts, dict) or not prompts:
        return None
    if config is not None and config.prompt_map:
        mapped = config.prompt_map.get(prompt_kind)
        if mapped and mapped in prompts:
            return mapped
    if prompt_kind in prompts:
        return prompt_kind
    if prompt_kind == "document":
        return "document" if "document" in prompts else None
    for cand in ("sources_of_ruling", "parallels", "related", "query"):
        if cand in prompts:
            return cand
    return None


def cmd_download_model(config: EmbeddingSearchConfig = DEFAULT_CONFIG) -> int:
    """Download the configured SentenceTransformer model into local HuggingFace cache."""
    print(f"Downloading embedding model {config.model_name} (dim={config.embed_dim})...", flush=True)
    model = _load_model(config=config, local_files_only=False)
    prompts = getattr(model, "prompts", None)
    dim_fn = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
    dim_actual = dim_fn()
    print(
        f"Cached {config.model_name} cleanly (actual_dim={dim_actual}, prompts={sorted(prompts.keys()) if isinstance(prompts, dict) else []}).",
        flush=True,
    )
    return 0


def compute_stream_centroids(
    con: sqlite3.Connection,
    *,
    config: EmbeddingSearchConfig | None = None,
) -> dict[str, int]:
    """Compute and persist normalized float16 centroids per stream & `__ALL__` in SQLite."""
    np = _import_numpy()
    ensure_embeddings_table(con)
    active_cfg = config or get_db_embedding_config(con)
    dim = int(_infer_existing_embed_dim(con) or active_cfg.embed_dim)
    sums: dict[str, Any] = {}
    counts: dict[str, int] = {}
    cur = con.execute(
        "SELECT stream, vec FROM passage_embeddings "
        "WHERE source_table != 'shem_mishmuel_corpus' AND stream NOT IN ('shem_mishmuel', 'self')"
    )
    while True:
        rows = cur.fetchmany(20_000)
        if not rows:
            break
        mat = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float16).reshape(len(rows), dim).astype(np.float32)
        if "__ALL__" not in sums:
            sums["__ALL__"] = np.zeros(dim, dtype=np.float64)
            counts["__ALL__"] = 0
        sums["__ALL__"] += mat.sum(axis=0)
        counts["__ALL__"] += len(rows)
        stream_idxs: dict[str, list[int]] = {}
        for idx, (st, _) in enumerate(rows):
            stream_idxs.setdefault(st, []).append(idx)
        for st, idxs in stream_idxs.items():
            if st not in sums:
                sums[st] = np.zeros(dim, dtype=np.float64)
                counts[st] = 0
            sums[st] += mat[idxs].sum(axis=0)
            counts[st] += len(idxs)

    con.execute("DELETE FROM stream_centroids")
    centroid_rows: list[tuple[str, int, bytes]] = []
    for st, total_vec in sums.items():
        norm = float(np.linalg.norm(total_vec))
        unit = (total_vec / max(norm, 1e-8)).astype(np.float16)
        centroid_rows.append((st, counts[st], unit.tobytes()))
    con.executemany("INSERT INTO stream_centroids(stream, count, centroid) VALUES (?,?,?)", centroid_rows)
    con.commit()
    return counts


def _load_centroids_map(con: sqlite3.Connection) -> dict[str, Any]:
    np = _import_numpy()
    row = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stream_centroids'").fetchone()
    if not row:
        return {}
    out: dict[str, Any] = {}
    for st, blob in con.execute("SELECT stream, centroid FROM stream_centroids"):
        out[st] = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
    return out


def cmd_recompute_centroids(config: EmbeddingSearchConfig | None = None) -> int:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    with open_sqlite(DB_PATH) as con:
        if not has_embeddings(con):
            print("No passage_embeddings rows to compute centroids.", flush=True)
            return 0
        cnts = compute_stream_centroids(con, config=config)
    print(f"Computed {len(cnts)} stream centroids (total={cnts.get('__ALL__', 0)}).", flush=True)
    return 0


def _encode_text_batch(model: Any, texts: list[str], *, batch_size: int, prompt_name: str | None = None) -> Any:
    if prompt_name:
        try:
            return model.encode(
                texts,
                batch_size=batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
                prompt_name=prompt_name,
            )
        except TypeError:
            pass
    return model.encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)


def cmd_build(
    batch_size: int = 64,
    max_ext_per_work: int = 1200,
    rebuild: bool = False,
    config: EmbeddingSearchConfig = DEFAULT_CONFIG,
    budget_tier: str = "full",
    max_minutes: float = 0.0,
) -> int:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    np, torch, _st = _import_ml()
    with open_sqlite(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        ensure_embeddings_table(con)
        if rebuild:
            con.execute("DELETE FROM passage_embeddings")
            con.execute("DELETE FROM passage_embeddings_chunks")
            con.execute("DELETE FROM stream_centroids")
            con.execute("DELETE FROM embedding_meta")
            con.commit()
        existing_dim = _infer_existing_embed_dim(con)
        gate(
            existing_dim is None or existing_dim == config.embed_dim,
            "semantic_embeddings",
            "embed_dim_mismatch",
            f"Existing SQLite embed_dim={existing_dim} != configured {config.embed_dim}; pass --rebuild or matching --profile.",
        )

        max_chars_val = (
            720
            if config.max_seq_length <= 256
            else (760 if config.max_seq_length <= 320 else (1400 if config.max_seq_length >= 512 else 1100))
        )
        tasks = _select_passages_to_encode(
            con,
            max_ext_per_work=max_ext_per_work,
            max_chars=max_chars_val,
            budget_tier=budget_tier,
        )
        if not tasks:
            print("All eligible passages already embedded in passage_embeddings.", flush=True)
            compute_stream_centroids(con, config=config)
            write_embedding_meta(con, config=config)
            return 0

        print(
            f"Encoding {len(tasks)} unembedded passages ({budget_tier} tier) using {config.model_name} "
            f"(dim={config.embed_dim}, batch_size={batch_size}, max_seq_length={config.max_seq_length}, "
            f"max_chars={max_chars_val}, max_minutes={max_minutes or 'unlimited'})...",
            flush=True,
        )
        model = _load_model(config=config, local_files_only=True)

        # Group chunks per passage so --max-minutes commits whole passages atomically.
        passage_groups: list[list[tuple[str, str, int, str, str, str]]] = []
        total_chunks = 0
        for stbl, rkey, strm, wkey, ctext in tasks:
            wins = split_sliding_word_chunks(ctext, window_words=config.chunk_words, stride_words=config.chunk_stride)
            grp = [(stbl, rkey, cidx, strm, wkey, wtxt) for cidx, wtxt in enumerate(wins)]
            if grp:
                passage_groups.append(grp)
                total_chunks += len(grp)

        # Write initial embedding_meta early so resumable partial builds stay self-consistent
        write_embedding_meta(con, config=config, detected_dim=config.embed_dim)
        p_doc = _resolve_prompt_name(model, prompt_kind="document", config=config) if not config.use_e5_prefix else None
        t0 = time.time()
        chunk_commit = 256 if config.embed_dim >= 1024 else 1500
        done = 0
        since_commit = 0
        idx_g = 0
        while idx_g < len(passage_groups):
            if max_minutes > 0 and ((time.time() - t0) / 60.0) >= max_minutes:
                print(
                    f"Reached --max-minutes={max_minutes:.1f} wall-clock cutoff at {done}/{total_chunks} chunks; "
                    "committing clean checkpoint and computing stream centroids.",
                    flush=True,
                )
                break
            batch: list[tuple[str, str, int, str, str, str]] = []
            while idx_g < len(passage_groups) and (not batch or len(batch) + len(passage_groups[idx_g]) <= batch_size):
                batch.extend(passage_groups[idx_g])
                idx_g += 1
            for sub_i in range(0, len(batch), batch_size):
                sub_b = batch[sub_i : sub_i + batch_size]
                texts = [("passage: " + row[5]) if config.use_e5_prefix else row[5] for row in sub_b]
                with torch.inference_mode():
                    vecs = _encode_text_batch(model, texts, batch_size=batch_size, prompt_name=p_doc)
                vecs_f16 = np.asarray(vecs, dtype=np.float16)

                base_rows = [
                    (row[0], row[1], row[3], row[4], vecs_f16[j].tobytes())
                    for j, row in enumerate(sub_b)
                    if row[2] == 0
                ]
                if base_rows:
                    con.executemany(
                        "INSERT OR REPLACE INTO passage_embeddings(source_table, ref_key, stream, work_key, vec) VALUES (?, ?, ?, ?, ?)",
                        base_rows,
                    )
                chunk_rows = [
                    (row[0], row[1], row[2], row[3], row[4], vecs_f16[j].tobytes()) for j, row in enumerate(sub_b)
                ]
                con.executemany(
                    "INSERT OR REPLACE INTO passage_embeddings_chunks(source_table, ref_key, chunk_idx, stream, work_key, vec) VALUES (?, ?, ?, ?, ?, ?)",
                    chunk_rows,
                )
            done += len(batch)
            since_commit += len(batch)
            if since_commit >= chunk_commit or idx_g == len(passage_groups):
                con.commit()
                since_commit = 0
                elapsed = time.time() - t0
                rate = done / max(0.1, elapsed)
                eta_s = (total_chunks - done) / max(0.1, rate)
                print(
                    f"  [embed] {done}/{total_chunks} chunks ({done / max(1, total_chunks):.1%}) | "
                    f"{rate:.1f} chunk/s | elapsed {elapsed:.1f}s | ETA {eta_s / 60:.1f}m",
                    flush=True,
                )

        con.commit()
        compute_stream_centroids(con, config=config)
        write_embedding_meta(con, config=config, detected_dim=config.embed_dim)
    print(f"Completed embedding {done} chunks in {time.time() - t0:.1f}s.", flush=True)
    return 0


def cmd_stats() -> int:
    if not DB_PATH.exists():
        print(f"Database not found: {DB_PATH}")
        return 1
    with open_sqlite(DB_PATH, readonly=True) as con:
        if not has_embeddings(con):
            print("passage_embeddings table is missing or empty (0 rows).")
            return 0
        tot = con.execute("SELECT COUNT(*) FROM passage_embeddings").fetchone()[0]
        print(f"Total passage_embeddings rows: {tot}")
        for tbl, cnt in con.execute("SELECT source_table, COUNT(*) FROM passage_embeddings GROUP BY 1 ORDER BY 2 DESC"):
            print(f"  table {tbl}: {cnt}")
        for st, cnt in con.execute("SELECT stream, COUNT(*) FROM passage_embeddings GROUP BY 1 ORDER BY 2 DESC"):
            print(f"  stream {st}: {cnt}")
    return 0


# ---- Library APIs for `parallel_retriever.py` ----

_CACHED_MODELS: dict[str, Any] = {}


def _get_cached_model(config: EmbeddingSearchConfig) -> Any:
    model = _CACHED_MODELS.get(config.model_name)
    if model is None:
        model = _load_model(config=config, local_files_only=True)
        _CACHED_MODELS[config.model_name] = model
    return model


def _resolve_query_cache_path(cache_path: Path | None = None) -> Path | None:
    """Resolve persistent query cache path, skipping production cache when DB_PATH is a test/temp DB."""
    if cache_path is not None:
        return Path(cache_path)
    if Path(DB_PATH).resolve() == (ROOT / "local_db" / "sefaria.sqlite").resolve():
        return DEFAULT_QUERY_CACHE_PATH
    return None


def _ensure_query_cache_table(con: sqlite3.Connection) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS query_embedding_cache (
            model_name TEXT NOT NULL,
            prompt_kind TEXT NOT NULL,
            embed_dim INTEGER NOT NULL,
            text_sha256 TEXT NOT NULL,
            vec BLOB NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (model_name, prompt_kind, embed_dim, text_sha256)
        )"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_qcache_updated_at ON query_embedding_cache(updated_at)")


def encode_queries(
    texts: list[str],
    *,
    config: EmbeddingSearchConfig | None = None,
    prompt_kind: str = "parallels",
    cache_path: Path | None = None,
    use_cache: bool = True,
) -> Any:
    """Encode Hebrew query strings into L2-normalized float32 matrix `(N, embed_dim)` with SQLite hash cache."""
    np = _import_numpy()
    active_cfg = config
    if active_cfg is None:
        if DB_PATH.exists():
            with open_sqlite(DB_PATH, readonly=True) as _con:
                active_cfg = get_db_embedding_config(_con)
        else:
            active_cfg = DEFAULT_CONFIG
    if not texts:
        return np.zeros((0, active_cfg.embed_dim), dtype=np.float32)

    prepared = [
        ("query: " + clean_passage_text(t, max_chars=900))
        if active_cfg.use_e5_prefix
        else clean_passage_text(t, max_chars=900)
        for t in texts
    ]
    hashes = [hashlib.sha256(p.encode("utf-8")).hexdigest() for p in prepared]
    eff_cache = _resolve_query_cache_path(cache_path) if use_cache else None
    vec_by_hash: dict[str, Any] = {}
    expected_bytes = active_cfg.embed_dim * 2

    if eff_cache is not None and eff_cache.exists():
        try:
            with open_sqlite(eff_cache, readonly=True) as qcon:
                has_tbl = qcon.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='query_embedding_cache'"
                ).fetchone()
                if has_tbl:
                    uniq_hashes = list(dict.fromkeys(hashes))
                    for off in range(0, len(uniq_hashes), 400):
                        chunk_h = uniq_hashes[off : off + 400]
                        ph = ",".join("?" for _ in chunk_h)
                        rows = qcon.execute(
                            f"""
                            SELECT text_sha256, vec
                            FROM query_embedding_cache
                            WHERE model_name = ? AND prompt_kind = ? AND embed_dim = ?
                              AND text_sha256 IN ({ph})
                            """,
                            (active_cfg.model_name, prompt_kind, active_cfg.embed_dim, *chunk_h),
                        ).fetchall()
                        for sh, blob in rows:
                            if isinstance(blob, (bytes, bytearray, memoryview)) and len(blob) == expected_bytes:
                                vec = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
                                nrm = float(np.linalg.norm(vec))
                                vec_by_hash[sh] = vec / max(nrm, 1e-8)
        except sqlite3.Error as exc:
            log.debug("Could not read query embedding cache %s: %s", eff_cache, exc)

    missing_items: list[tuple[str, str]] = []
    seen_missing: set[str] = set()
    for sh, prep in zip(hashes, prepared, strict=True):
        if sh not in vec_by_hash and sh not in seen_missing:
            seen_missing.add(sh)
            missing_items.append((sh, prep))

    if missing_items:
        _np, torch, _st = _import_ml()
        model = _get_cached_model(active_cfg)
        p_name = (
            _resolve_prompt_name(model, prompt_kind=prompt_kind, config=active_cfg)
            if not active_cfg.use_e5_prefix
            else None
        )
        with torch.inference_mode():
            enc_vecs = _encode_text_batch(model, [p for _sh, p in missing_items], batch_size=32, prompt_name=p_name)
        enc_f32 = np.asarray(enc_vecs, dtype=np.float32)
        new_rows: list[tuple[str, str, int, str, bytes, str]] = []
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for idx_m, (sh, _prep) in enumerate(missing_items):
            vec_by_hash[sh] = enc_f32[idx_m]
            new_rows.append(
                (
                    active_cfg.model_name,
                    prompt_kind,
                    active_cfg.embed_dim,
                    sh,
                    np.asarray(enc_f32[idx_m], dtype=np.float16).tobytes(),
                    now_iso,
                )
            )
        if eff_cache is not None and new_rows:
            try:
                eff_cache.parent.mkdir(parents=True, exist_ok=True)
                with open_sqlite(eff_cache) as qcon:
                    qcon.execute("PRAGMA journal_mode=WAL")
                    _ensure_query_cache_table(qcon)
                    qcon.executemany(
                        """INSERT OR REPLACE INTO query_embedding_cache
                           (model_name, prompt_kind, embed_dim, text_sha256, vec, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        new_rows,
                    )
                    qcon.commit()
            except sqlite3.Error as exc:
                log.debug("Could not write query embedding cache %s: %s", eff_cache, exc)

    return np.stack([vec_by_hash[sh] for sh in hashes]).astype(np.float32)


def _debias_query_matrix(q_mat: Any, centroids: dict[str, Any], alpha: float = 0.5) -> Any:
    np = _import_numpy()
    if "intra_shem_mishmuel" in centroids or "__ALL__" in centroids:
        c = centroids.get("intra_shem_mishmuel", centroids.get("__ALL__"))
        dq = q_mat - (alpha * c)[None, :]
        norms = np.linalg.norm(dq, axis=1, keepdims=True)
        return dq / np.maximum(norms, 1e-6)
    return q_mat


def _debias_target_block(
    mat: Any,
    streams: list[str],
    centroids: dict[str, Any],
    alpha: float = 0.5,
    embed_dim: int = EMBED_DIM,
) -> Any:
    np = _import_numpy()
    if not centroids:
        return mat
    dim = int(mat.shape[1]) if mat.ndim == 2 and mat.shape[1] else embed_dim
    c_default = centroids.get("__ALL__")
    c_mat = np.stack(
        [
            centroids.get(s, c_default)
            if (s in centroids or c_default is not None)
            else np.zeros(dim, dtype=np.float32)
            for s in streams
        ]
    )
    mat -= alpha * c_mat
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    mat /= np.maximum(norms, 1e-6)
    return mat


def _open_dense_cursor(
    con: sqlite3.Connection,
    allowed_tables: tuple[str, ...],
) -> Any:
    placeholders = ",".join("?" for _ in allowed_tables)
    if has_chunk_embeddings(con):
        sql = f"""
            SELECT source_table, ref_key, stream, work_key, vec, 0 AS is_base_fallback
            FROM passage_embeddings_chunks
            WHERE source_table IN ({placeholders})
            UNION ALL
            SELECT p.source_table, p.ref_key, p.stream, p.work_key, p.vec, 1 AS is_base_fallback
            FROM passage_embeddings p
            WHERE p.source_table IN ({placeholders})
              AND NOT EXISTS (
                  SELECT 1 FROM passage_embeddings_chunks c
                  WHERE c.source_table = p.source_table AND c.ref_key = p.ref_key
              )
        """
        return con.execute(sql, allowed_tables + allowed_tables)
    return con.execute(
        f"SELECT source_table, ref_key, stream, work_key, vec, 0 AS is_base_fallback FROM passage_embeddings WHERE source_table IN ({placeholders})",
        allowed_tables,
    )


def search_dense_batch(
    con: sqlite3.Connection,
    query_vecs: Any,
    *,
    top_k: int = 80,
    allowed_tables: tuple[str, ...] = ("segments", "external_segments"),
    exclude_refs_per_query: list[set[str]] | None = None,
    debias_alpha: float = DEFAULT_CONFIG.debias_alpha,
    config: EmbeddingSearchConfig = DEFAULT_CONFIG,
) -> list[list[tuple[float, str, str, str, str]]]:
    """
    Vectorized dense cosine search over SQLite `passage_embeddings_chunks` (UNION ALL unchunked
    rows from `passage_embeddings`) with stream-centroid debiasing and external dedup.
    """
    np = _import_numpy()
    if query_vecs is None or len(query_vecs) == 0 or not has_embeddings(con):
        return [[] for _ in range(len(query_vecs) if query_vecs is not None else 0)]

    _validate_embedding_meta(con, config=config)
    nq = len(query_vecs)
    q_mat = np.asarray(query_vecs, dtype=np.float32)
    centroids = _load_centroids_map(con)
    if debias_alpha > 0.0 and centroids:
        q_mat = _debias_query_matrix(q_mat, centroids, alpha=debias_alpha)

    dup_ext_refs: set[str] = set()
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone():
        dup_ext_refs = {r[0] for r in con.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")}

    cur = _open_dense_cursor(con, allowed_tables)

    best_per_ref: list[dict[tuple[str, str], tuple[float, str, str, str, str]]] = [{} for _ in range(nq)]
    fallback_rows = 0

    while True:
        rows = cur.fetchmany(config.block_size)
        if not rows:
            break
        fallback_rows += sum(int(r[5]) for r in rows)
        mat = (
            np.frombuffer(b"".join(r[4] for r in rows), dtype=np.float16)
            .reshape(len(rows), config.embed_dim)
            .astype(np.float32)
        )
        if debias_alpha > 0.0 and centroids:
            mat = _debias_target_block(
                mat, [r[2] for r in rows], centroids, alpha=debias_alpha, embed_dim=config.embed_dim
            )
        sims = q_mat @ mat.T
        k_block = min(top_k + 40, len(rows))
        top_idxs = np.argpartition(-sims, kth=k_block - 1, axis=1)[:, :k_block]
        min_keep = config.min_keep_debiased if (debias_alpha > 0.0 and centroids) else config.min_keep_raw
        for qi in range(nq):
            excl = exclude_refs_per_query[qi] if exclude_refs_per_query else set()
            q_best = best_per_ref[qi]
            for ri in top_idxs[qi]:
                score = float(sims[qi, ri])
                if score < min_keep:
                    continue
                stbl, rkey, strm, wkey, _, _ = rows[ri]
                if rkey in excl:
                    continue
                if stbl == "external_segments" and rkey in dup_ext_refs:
                    continue
                prev = q_best.get((stbl, rkey))
                if prev is None or score > prev[0]:
                    q_best[(stbl, rkey)] = (score, stbl, rkey, strm, wkey)

    if fallback_rows > 0:
        log.warning(
            "search_dense_batch: included %d unchunked fallback row(s) from passage_embeddings (allowed_tables=%s)",
            fallback_rows,
            allowed_tables,
        )

    results: list[list[tuple[float, str, str, str, str]]] = []
    for q_best in best_per_ref:
        ranked = sorted(q_best.values(), key=lambda x: -x[0])
        results.append(ranked[:top_k])
    return results


def search_dual_dense_batch(
    con: sqlite3.Connection,
    full_vecs: Any,
    thesis_vecs: Any,
    *,
    top_k: int = 80,
    allowed_tables: tuple[str, ...] = ("segments", "external_segments"),
    exclude_refs_per_query: list[set[str]] | None = None,
    config: EmbeddingSearchConfig | None = None,
) -> list[list[tuple[float, str, str, str, str]]]:
    """Combine full-unit dense scores (0.60) and core thesis scores (0.40) in a single SQLite matrix scan."""
    if full_vecs is None or len(full_vecs) == 0:
        return []
    active_cfg = config or get_db_embedding_config(con)
    if not has_embeddings(con):
        return [[] for _ in range(len(full_vecs))]
    np = _import_numpy()
    _validate_embedding_meta(con, config=active_cfg)

    q_full = np.asarray(full_vecs, dtype=np.float32)
    q_thesis = (
        np.asarray(thesis_vecs, dtype=np.float32)
        if thesis_vecs is not None and len(thesis_vecs) == len(q_full)
        else q_full
    )
    nq = len(q_full)

    centroids = _load_centroids_map(con)
    alpha = active_cfg.debias_alpha
    if alpha > 0.0 and centroids:
        q_full = _debias_query_matrix(q_full, centroids, alpha=alpha)
        q_thesis = _debias_query_matrix(q_thesis, centroids, alpha=alpha)

    dup_ext_refs: set[str] = set()
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone():
        dup_ext_refs = {r[0] for r in con.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")}

    cur = _open_dense_cursor(con, allowed_tables)
    cand_k = top_k + 30
    best_full: list[dict[tuple[str, str], tuple[float, str, str, str, str]]] = [{} for _ in range(nq)]
    best_thesis: list[dict[tuple[str, str], tuple[float, str, str, str, str]]] = [{} for _ in range(nq)]
    min_keep = active_cfg.min_keep_debiased if (alpha > 0.0 and centroids) else active_cfg.min_keep_raw

    while True:
        rows = cur.fetchmany(active_cfg.block_size)
        if not rows:
            break
        mat = (
            np.frombuffer(b"".join(r[4] for r in rows), dtype=np.float16)
            .reshape(len(rows), active_cfg.embed_dim)
            .astype(np.float32)
        )
        if alpha > 0.0 and centroids:
            mat = _debias_target_block(
                mat, [r[2] for r in rows], centroids, alpha=alpha, embed_dim=active_cfg.embed_dim
            )
        k_block = min(cand_k + 40, len(rows))
        for q_mat, best_acc in ((q_full, best_full), (q_thesis, best_thesis)):
            sims = q_mat @ mat.T
            top_idxs = np.argpartition(-sims, kth=k_block - 1, axis=1)[:, :k_block]
            for qi in range(nq):
                excl = exclude_refs_per_query[qi] if exclude_refs_per_query else set()
                q_best = best_acc[qi]
                for ri in top_idxs[qi]:
                    score = float(sims[qi, ri])
                    if score < min_keep:
                        continue
                    stbl, rkey, strm, wkey, _, _ = rows[ri]
                    if rkey in excl or (stbl == "external_segments" and rkey in dup_ext_refs):
                        continue
                    prev = q_best.get((stbl, rkey))
                    if prev is None or score > prev[0]:
                        q_best[(stbl, rkey)] = (score, stbl, rkey, strm, wkey)

    out: list[list[tuple[float, str, str, str, str]]] = []
    for qi in range(nq):
        f_list = sorted(best_full[qi].values(), key=lambda x: -x[0])[:cand_k]
        t_list = sorted(best_thesis[qi].values(), key=lambda x: -x[0])[:cand_k]
        by_key: dict[tuple[str, str], list[Any]] = {}
        for sc, stbl, rkey, strm, wkey in f_list:
            by_key[(stbl, rkey)] = [active_cfg.dual_full_weight * sc, stbl, rkey, strm, wkey]
        for sc, stbl, rkey, strm, wkey in t_list:
            k = (stbl, rkey)
            if k in by_key:
                by_key[k][0] += active_cfg.dual_thesis_weight * sc
            else:
                by_key[k] = [active_cfg.dual_thesis_weight * sc, stbl, rkey, strm, wkey]
        merged: list[tuple[float, str, str, str, str]] = sorted(
            ((float(v[0]), str(v[1]), str(v[2]), str(v[3]), str(v[4])) for v in by_key.values()),
            key=lambda x: -x[0],
        )
        out.append(merged[:top_k])
    return out


_RESCUE_MATRIX_CACHE: tuple[tuple[Any, ...], list[tuple[str, str]], Any] | None = None


def search_citation_rescue_dense(
    con: sqlite3.Connection,
    quote_he: str,
    top_k: int = 12,
    *,
    min_score: float | None = None,
    config: EmbeddingSearchConfig | None = None,
) -> list[tuple[str, str]]:
    """
    Cached dense candidate lookup used strictly as an additive Citation Rescue generator.
    Caches the normalized float32 embedding matrix in memory keyed by `(db_path, row_count, dim)`.
    """
    global _RESCUE_MATRIX_CACHE
    if not has_embeddings(con):
        return []
    active_cfg = config or get_db_embedding_config(con)
    _validate_embedding_meta(con, config=active_cfg)
    dim = active_cfg.embed_dim
    eff_min = active_cfg.citation_min_score if min_score is None else float(min_score)
    np = _import_numpy()
    db_path_key = _sqlite_cache_identity(
        con,
        "SELECT COUNT(*) FROM passage_embeddings WHERE source_table IN ('segments', 'external_segments')",
        active_cfg.model_name,
        dim,
    )
    if _RESCUE_MATRIX_CACHE is None or _RESCUE_MATRIX_CACHE[0] != db_path_key:
        dup_ext_refs: set[str] = set()
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone():
            dup_ext_refs = {
                r[0] for r in con.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")
            }
        rows = con.execute(
            "SELECT source_table, ref_key, vec FROM passage_embeddings WHERE source_table IN ('segments', 'external_segments')"
        ).fetchall()
        rows = [r for r in rows if not (r[0] == "external_segments" and r[1] in dup_ext_refs)]
        if not rows:
            _RESCUE_MATRIX_CACHE = (db_path_key, [], np.zeros((0, dim), dtype=np.float16))
        else:
            keys = [(r[0], r[1]) for r in rows]
            mat = np.frombuffer(b"".join(r[2] for r in rows), dtype=np.float16).reshape(len(rows), dim)
            _RESCUE_MATRIX_CACHE = (db_path_key, keys, mat)

    _k, keys, mat = _RESCUE_MATRIX_CACHE
    if len(keys) == 0:
        return []
    qvec = encode_queries([quote_he], config=active_cfg, prompt_kind="sources")[0]
    if len(keys) <= 50_000:
        sims = mat.astype(np.float32) @ qvec
    else:
        sims = np.empty(len(keys), dtype=np.float32)
        for s_i in range(0, len(keys), 50_000):
            e_i = min(len(keys), s_i + 50_000)
            sims[s_i:e_i] = mat[s_i:e_i].astype(np.float32) @ qvec
    k = min(top_k, len(keys))
    top_idxs = np.argpartition(-sims, kth=k - 1)[:k]
    ranked = sorted(((float(sims[i]), keys[i]) for i in top_idxs if sims[i] >= eff_min), key=lambda x: -x[0])
    return [pair for _sc, pair in ranked]


def _load_priority_citation_prefixes() -> list[str]:
    prefixes: list[str] = list(PRIORITY_CITATION_CORE_PREFIXES)
    if REGISTRY_PATH.exists():
        try:
            reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
            for ent in reg.get("authorities", []):
                if ent.get("status") == "non_source":
                    continue
                for pref in ent.get("sefaria_book_prefixes", []):
                    p = str(pref or "").strip()
                    if p and p not in prefixes:
                        prefixes.append(p)
        except (OSError, ValueError) as exc:
            log.warning("Could not read priority citation registry %s: %s", REGISTRY_PATH, exc)
    for zp in PRIORITY_CITATION_ZOHAR_PREFIXES:
        if zp not in prefixes:
            prefixes.append(zp)
    return prefixes


def ensure_clean_fts_maqaf(con: sqlite3.Connection) -> int:
    """Verify segments.he_consonants has zero maqaf-glued words; rebuild FTS5 if needed."""
    glued = con.execute(
        "SELECT COUNT(*) FROM segments WHERE he_consonants LIKE '%\u05be%' OR he_consonants LIKE '%\u05c0%' OR he_consonants LIKE '%\u05c3%'"
    ).fetchone()[0]
    if glued == 0:
        return 0
    rows = con.execute(
        "SELECT rowid, he_text FROM segments WHERE he_consonants LIKE '%\u05be%' OR he_consonants LIKE '%\u05c0%' OR he_consonants LIKE '%\u05c3%'"
    ).fetchall()
    updates = []
    for rid, htxt in rows:
        s = re.sub(r"[\u05BE\u05C0\u05C3\u05C6]", " ", str(htxt or ""))
        s = strip_diacritics(s)
        s = re.sub(r"[^\u05D0-\u05EA\s]", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        updates.append((s, rid))
    con.executemany("UPDATE segments SET he_consonants=? WHERE rowid=?", updates)
    con.execute("INSERT INTO segments_fts(segments_fts) VALUES('rebuild')")
    bump_sqlite_corpus_epoch(con)
    con.commit()
    return len(updates)


def _select_citation_work_tasks(
    con: sqlite3.Connection,
) -> list[tuple[str, str, str, str, str, bool]]:
    """
    Select unembedded priority citation works (100% coverage, bypassing stream/work caps)
    plus missing `passage_embeddings_chunks` for `shem_mishmuel_corpus` and long citation works.
    Returns `(source_table, ref_key, stream, work_key, clean_text, allow_multi_chunk)`.
    """
    existing_base = {(r[0], r[1]) for r in con.execute("SELECT source_table, ref_key FROM passage_embeddings")}
    existing_chunks = {
        (r[0], r[1]) for r in con.execute("SELECT DISTINCT source_table, ref_key FROM passage_embeddings_chunks")
    }
    tasks: list[tuple[str, str, str, str, str, bool]] = []
    seen_task: set[tuple[str, str]] = set()

    # 1. Chunks for all 2,722 shem_mishmuel_corpus units (so long discourses are chunk-searchable)
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'").fetchone():
        for u_ref, sec_title, he_text in con.execute(
            "SELECT unit_ref, section_title_he, he_text FROM shem_mishmuel_corpus ORDER BY unit_ref"
        ):
            k = ("shem_mishmuel_corpus", u_ref)
            if k in existing_base and k in existing_chunks:
                continue
            ct = clean_passage_text(he_text, max_chars=2400)
            if len(ct.split()) >= 12:
                tasks.append(
                    (
                        "shem_mishmuel_corpus",
                        u_ref,
                        "intra_shem_mishmuel",
                        normalize_work_key(sec_title or "shem_mishmuel"),
                        ct,
                        True,
                    )
                )
                seen_task.add(k)

    # 2. Priority citation works in segments (core works first, Zohar last)
    prefixes = _load_priority_citation_prefixes()
    core_set = set(PRIORITY_CITATION_CORE_PREFIXES)
    for pref in prefixes:
        is_zohar = pref.startswith("Zohar")
        rows = con.execute(
            "SELECT sefaria_ref, book_he, intellectual_stream, word_count, he_text FROM segments WHERE sefaria_ref LIKE ? AND word_count >= 8 ORDER BY sefaria_ref",
            (pref,),
        ).fetchall()
        for sref, bk_he, stream, wc, he_text in rows:
            k = ("segments", sref)
            if k in seen_task:
                continue
            need_base = k not in existing_base
            need_chunks = (not is_zohar) and (pref in core_set or wc >= 150) and (k not in existing_chunks)
            if not need_base and not need_chunks:
                continue
            ct = clean_passage_text(he_text, max_chars=1800 if not is_zohar else 540, strip_boilerplate=False)
            if len(ct.split()) < 6:
                continue
            tasks.append(
                (
                    "segments",
                    sref,
                    stream or "kabbalah_rishonim",
                    normalize_work_key(bk_he or sref),
                    ct,
                    not is_zohar,
                )
            )
            seen_task.add(k)

    return tasks


def cmd_build_citation_works(
    batch_size: int = 96,
    config: EmbeddingSearchConfig = DEFAULT_CONFIG,
) -> int:
    """Embed 100% of priority cited works and chunked long passages for citation & self-ref rescue."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    np, torch, _st = _import_ml()
    with open_sqlite(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        ensure_embeddings_table(con)
        existing_dim = _infer_existing_embed_dim(con)
        gate(
            existing_dim is None or existing_dim == config.embed_dim,
            "semantic_embeddings",
            "embed_dim_mismatch",
            f"Existing SQLite embed_dim={existing_dim} != configured {config.embed_dim} in cmd_build_citation_works.",
        )
        fixed_maqaf = ensure_clean_fts_maqaf(con)
        if fixed_maqaf:
            print(
                f"Fixed {fixed_maqaf} maqaf-contaminated segments.he_consonants rows and rebuilt segments_fts.",
                flush=True,
            )

        tasks = _select_citation_work_tasks(con)
        if not tasks:
            print("All priority citation works & chunks already embedded.", flush=True)
            compute_stream_centroids(con, config=config)
            return 0

        chunk_tasks: list[tuple[str, str, int, str, str, str]] = []
        for stbl, rkey, strm, wkey, ctext, allow_multi in tasks:
            if allow_multi:
                wins = split_sliding_word_chunks(
                    ctext, window_words=config.chunk_words, stride_words=config.chunk_stride
                )
            else:
                wins = [ctext[: (1350 if config.max_seq_length >= 512 else 540)]]
            for cidx, wtxt in enumerate(wins):
                chunk_tasks.append((stbl, rkey, cidx, strm, wkey, wtxt))

        # Sort non-Zohar core tasks before Zohar while keeping short-to-long batching inside groups
        chunk_tasks.sort(key=lambda r: (1 if r[1].startswith("Zohar") else 0, len(r[5])))
        print(
            f"Encoding {len(tasks)} priority passages ({len(chunk_tasks)} chunks) using {config.model_name}...",
            flush=True,
        )
        model = _load_model(config=config, local_files_only=True)
        p_doc = _resolve_prompt_name(model, prompt_kind="document", config=config) if not config.use_e5_prefix else None

        t0 = time.time()
        chunk_commit = 2000
        done = 0
        for i in range(0, len(chunk_tasks), batch_size):
            batch = chunk_tasks[i : i + batch_size]
            texts = [("passage: " + row[5]) if config.use_e5_prefix else row[5] for row in batch]
            with torch.inference_mode():
                vecs = _encode_text_batch(model, texts, batch_size=batch_size, prompt_name=p_doc)
            vecs_f16 = np.asarray(vecs, dtype=np.float16)

            base_rows = [
                (row[0], row[1], row[3], row[4], vecs_f16[j].tobytes()) for j, row in enumerate(batch) if row[2] == 0
            ]
            if base_rows:
                con.executemany(
                    "INSERT OR REPLACE INTO passage_embeddings(source_table, ref_key, stream, work_key, vec) VALUES (?, ?, ?, ?, ?)",
                    base_rows,
                )
            chunk_rows = [
                (row[0], row[1], row[2], row[3], row[4], vecs_f16[j].tobytes()) for j, row in enumerate(batch)
            ]
            con.executemany(
                "INSERT OR REPLACE INTO passage_embeddings_chunks(source_table, ref_key, chunk_idx, stream, work_key, vec) VALUES (?, ?, ?, ?, ?, ?)",
                chunk_rows,
            )
            done += len(batch)
            if done % chunk_commit < batch_size or done == len(chunk_tasks):
                con.commit()
                elapsed = time.time() - t0
                rate = done / max(0.1, elapsed)
                eta_s = (len(chunk_tasks) - done) / max(0.1, rate)
                print(
                    f"  [cite-embed] {done}/{len(chunk_tasks)} chunks ({done / len(chunk_tasks):.1%}) | "
                    f"{rate:.1f} chunk/s | elapsed {elapsed:.1f}s | ETA {eta_s / 60:.1f}m",
                    flush=True,
                )

        con.commit()
        compute_stream_centroids(con, config=config)
        write_embedding_meta(con, config=config)
    print(f"Completed priority citation embeddings ({done} chunks) in {time.time() - t0:.1f}s.", flush=True)
    return 0


_BOOK_EMBED_CACHE: OrderedDict[tuple[Any, ...], tuple[list[tuple[str, str]], Any]] = OrderedDict()
_MAX_BOOK_EMBED_CACHE = 128
_SM_EMBED_CACHE: tuple[tuple[Any, ...], list[str], Any] | None = None


def search_book_scoped_dense(
    con: sqlite3.Connection,
    query_he: str,
    ref_prefixes: list[str],
    *,
    top_k: int = 12,
    min_score: float | None = None,
    config: EmbeddingSearchConfig | None = None,
    use_fast_index: bool = False,
) -> list[tuple[float, str, str]]:
    """
    Dense cosine search strictly scoped to candidate book/author prefixes in `passage_embeddings`
    and `passage_embeddings_chunks` with in-memory matrix caching.
    """
    if not ref_prefixes:
        return []
    fast_default_min = calibrated_dense_min_score(config_for_profile("e5-small"), task="citation")

    def _fast_fallback() -> list[tuple[float, str, str]]:
        if not (use_fast_index and has_citation_fast_embeddings(con)):
            return []
        f_hits = search_citation_fast_dense(
            con,
            [query_he],
            ref_prefixes=ref_prefixes,
            top_k=top_k,
            min_score=(fast_default_min if min_score is None else float(min_score)),
        )
        return [(sc, stbl, rkey) for sc, stbl, rkey, _cidx in f_hits]

    if not has_embeddings(con):
        return _fast_fallback()
    active_cfg = config or get_db_embedding_config(con)
    _validate_embedding_meta(con, config=active_cfg)
    dim = active_cfg.embed_dim
    eff_min = calibrated_dense_min_score(active_cfg, task="citation") if min_score is None else float(min_score)
    np = _import_numpy()
    qvec = encode_queries([query_he], config=active_cfg, prompt_kind="sources")[0]

    params = tuple(sorted(p if p.endswith("%") else f"{p}%" for p in ref_prefixes))
    has_chunks_tbl = has_chunk_embeddings(con)
    chunk_cnt = (
        int(con.execute("SELECT COUNT(*) FROM passage_embeddings_chunks").fetchone()[0]) if has_chunks_tbl else 0
    )
    has_ext_meta = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone()
    )
    dup_ext_cnt = (
        int(con.execute("SELECT COUNT(*) FROM external_segments_meta WHERE is_duplicate = 1").fetchone()[0])
        if has_ext_meta
        else 0
    )
    cache_key = _sqlite_cache_identity(
        con,
        "SELECT COUNT(*) FROM passage_embeddings",
        chunk_cnt,
        dup_ext_cnt,
        dim,
        active_cfg.model_name,
        *params,
    )
    cached = _BOOK_EMBED_CACHE.get(cache_key)
    if cached is not None:
        _BOOK_EMBED_CACHE.move_to_end(cache_key)
    if cached is None:
        dup_ext_refs = (
            {r[0] for r in con.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")}
            if dup_ext_cnt > 0
            else set()
        )
        like_clauses = " OR ".join("ref_key LIKE ?" for _ in params)
        rows_all: list[tuple[str, str, bytes]] = []
        seen_tables: set[tuple[str, str]] = set()
        if has_chunks_tbl:
            c_rows = con.execute(
                f"SELECT source_table, ref_key, vec FROM passage_embeddings_chunks WHERE source_table IN ('segments', 'external_segments') AND ({like_clauses})",
                params,
            ).fetchall()
            for stbl, rkey, v in c_rows:
                if stbl == "external_segments" and rkey in dup_ext_refs:
                    continue
                rows_all.append((stbl, rkey, v))
                seen_tables.add((stbl, rkey))

        b_rows = con.execute(
            f"SELECT source_table, ref_key, vec FROM passage_embeddings WHERE source_table IN ('segments', 'external_segments') AND ({like_clauses})",
            params,
        ).fetchall()
        for stbl, rkey, v in b_rows:
            if stbl == "external_segments" and rkey in dup_ext_refs:
                continue
            if (stbl, rkey) not in seen_tables:
                rows_all.append((stbl, rkey, v))

        if not rows_all:
            _BOOK_EMBED_CACHE[cache_key] = ([], None)
            if len(_BOOK_EMBED_CACHE) > _MAX_BOOK_EMBED_CACHE:
                _BOOK_EMBED_CACHE.popitem(last=False)
            return _fast_fallback()
        meta = [(r[0], r[1]) for r in rows_all]
        mat = np.frombuffer(b"".join(r[2] for r in rows_all), dtype=np.float16).reshape(len(rows_all), dim)
        cached = (meta, mat)
        _BOOK_EMBED_CACHE[cache_key] = cached
        if len(_BOOK_EMBED_CACHE) > _MAX_BOOK_EMBED_CACHE:
            _BOOK_EMBED_CACHE.popitem(last=False)

    meta, mat = cached
    if mat is None or not meta:
        return _fast_fallback()
    sims = mat.astype(np.float32) @ qvec
    best_by_ref: dict[tuple[str, str], float] = {}
    for idx, sc_raw in enumerate(sims):
        sc = float(sc_raw)
        if sc < eff_min:
            continue
        k = meta[idx]
        if k not in best_by_ref or sc > best_by_ref[k]:
            best_by_ref[k] = sc
    ranked = sorted(((sc, stbl, rkey) for (stbl, rkey), sc in best_by_ref.items()), key=lambda x: -x[0])
    if not ranked:
        return _fast_fallback()
    return ranked[:top_k]


UNRESOLVED_PATH = ROOT / "data" / "unresolved_sources.json"

_CITATION_FAST_SEFARIA_PREFIXES: tuple[str, ...] = (
    "Zohar%",
    "Sha'ar HaKavanot%",
    "Sha'ar HaPesukim%",
    "Pri Etz Chaim%",
    "Etz Chaim%",
    "Sefer HaLikutim%",
    "Bereshit Rabbah%",
    "Bereishit Rabbah%",
    "Shemot Rabbah%",
    "Vayikra Rabbah%",
    "Bamidbar Rabbah%",
    "Devarim Rabbah%",
    "Esther Rabbah%",
    "Eikhah Rabbah%",
    "Eichah Rabbah%",
    "Shir HaShirim Rabbah%",
    "Midrash Tanchuma%",
    "Pesikta%",
    "Mekhilta%",
    "Sifrei%",
    "Sifra%",
    "Midrash Aggadah%",
    "Otzar Midrashim%",
    "Ramban on Genesis%",
    "Ramban on Exodus%",
    "Ramban on Leviticus%",
    "Ramban on Numbers%",
    "Ramban on Deuteronomy%",
    "Sefer Mitzvot Gadol%",
    "Iggerot HaRambam%",
    "Teshuvot HaRambam%",
    "Chiddushei HaRan%",
    "Ritva%",
    "Chiddushei HaRashba%",
    "Milchemet Hashem%",
    "Sha'arei Orah%",
    "Ezra ben Solomon%",
    "Mikdash Melekh, RaMaZ%",
    "Ner Mitzvah%",
    "Netzach Yisrael%",
    "Gevurot Hashem%",
    "Tiferet Yisrael%",
    "Chiddushei Aggadot%",
    "Chidushei Aggadot%",
    "Netivot Olam%",
    "Derekh Chayyim%",
    "Derech Chaim%",
    "Be'er HaGolah%",
    "Or Chadash%",
    "Asarah Maamarot%",
    "Megalleh Amukkot%",
    "Tiferet Shlomo%",
    "Avodat Yisrael%",
    "Chiddushei HaRim on Torah%",
    "Panim Yafot%",
    "Siddur%",
    "Mahari Weil%",
    "Derishah%",
    "Taalumot%",
    "Mivchar HaPeninim%",
    "Megillah%",
    "Yoma%",
    "Shabbat%",
    "Taanit%",
    "Avodah Zarah%",
    "Rosh Hashanah%",
    "Berakhot%",
    "Pesachim%",
    "Chagigah%",
    "Rashi on Genesis%",
    "Rashi on Exodus%",
    "Rashi on Daniel%",
    "Rashi on Psalms%",
    "Rashi on Esther%",
)

_CITATION_FAST_EXT_SUBSTRINGS: tuple[str, ...] = (
    "יוסיפון",
    "אבני נזר",
    "אגלי טל",
    'ב"ח',
    "בית חדש",
    "עשרה מאמרות",
    "חקור דין",
    'רשב"א',
    'ריטב"א',
    "לקוטי תורה",
    "ליקוטי תורה",
    "ספר הליקוטים",
    "אור תורה",
    "בוצינא",
    "קול שמחה",
    'חידושי הרי"ם על התורה',
    "דרישה",
    'מהר"י וייל',
    'רש"י על בראשית רבה',
    'שולחן ערוך האר"י',
    'שלחן ערוך האר"י',
    "טעמי המצ",
    "מצודת דוד",
    "אריסטו",
    "גדי קישור",
    "מוסף לשבת שקלים",
)

_CITATION_FAST_EXT_EXCLUDE_SUBSTRINGS: tuple[str, ...] = (
    "תניא / תורה אור / לקוטי תורה",
    "אגרות תשובה",
    "ליקוטים ממדרש מי השילוח",
    "הערות על ",
)


def ensure_citation_fast_tables(con: sqlite3.Connection) -> None:
    """Create isolated `citation_embeddings_fast` & `citation_embedding_meta` tables (separate from 1.7b parallel vectors)."""
    con.execute(
        """CREATE TABLE IF NOT EXISTS citation_embeddings_fast (
            source_table TEXT NOT NULL,
            ref_key TEXT NOT NULL,
            chunk_idx INTEGER NOT NULL,
            work_key TEXT NOT NULL,
            vec BLOB NOT NULL,
            PRIMARY KEY (source_table, ref_key, chunk_idx)
        )"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_cite_fast_tbl_work ON citation_embeddings_fast(source_table, work_key)")
    con.execute(
        """CREATE TABLE IF NOT EXISTS citation_embedding_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )"""
    )
    ensure_sefaria_indexes(con)


def ensure_citation_rerank_cache(con: sqlite3.Connection) -> bool:
    """Create or migrate content-addressed `citation_rerank_cache`; returns False if `con` is read-only."""
    try:
        qo_row = con.execute("PRAGMA query_only").fetchone()
        if qo_row and int(qo_row[0] or 0) == 1:
            return False
        has_tbl = bool(
            con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='citation_rerank_cache'").fetchone()
        )
        if has_tbl:
            cols = {row[1] for row in con.execute("PRAGMA table_info(citation_rerank_cache)").fetchall()}
            if "text_sha256" not in cols:
                con.execute("DROP TABLE citation_rerank_cache")
        con.execute(
            """CREATE TABLE IF NOT EXISTS citation_rerank_cache (
                model_name TEXT NOT NULL,
                source_table TEXT NOT NULL,
                ref_key TEXT NOT NULL,
                chunk_idx INTEGER NOT NULL,
                text_sha256 TEXT NOT NULL DEFAULT '',
                vec BLOB NOT NULL,
                PRIMARY KEY (model_name, source_table, ref_key, chunk_idx, text_sha256)
            )"""
        )
        ensure_sefaria_indexes(con)
        return True
    except sqlite3.OperationalError as exc:
        if "readonly" in str(exc).lower():
            return False
        raise


def has_citation_fast_embeddings(con: sqlite3.Connection) -> bool:
    row = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='citation_embeddings_fast'").fetchone()
    if not row:
        return False
    return con.execute("SELECT COUNT(*) FROM citation_embeddings_fast").fetchone()[0] > 0


def citation_fast_chunks(clean_text: str) -> list[str]:
    """Chunk passage for fast citation indexing, widening stride on mega-blobs (`> 1,500` words)."""
    words = (clean_text or "").split()
    if not words:
        return []
    if len(words) <= 1500:
        return split_sliding_word_chunks(clean_text, window_words=150, stride_words=75, respect_boundaries=False)
    return split_sliding_word_chunks(clean_text, window_words=180, stride_words=120, respect_boundaries=False)


def slice_text_around_fast_chunk(raw_text: str, chunk_idx: int, *, max_chars: int = 1300) -> str:
    """Slice a mega-blob passage cleanly around the word region corresponding to `chunk_idx`."""
    ct = clean_passage_text(raw_text, max_chars=2_000_000, strip_boilerplate=False)
    if len(ct) <= max_chars:
        return ct
    words = ct.split()
    stride = 75 if len(words) <= 1500 else 120
    win_start = max(0, chunk_idx * stride - 25)
    win_words = words[win_start : win_start + 210]
    sliced = " ".join(win_words).strip()
    if len(sliced) > max_chars:
        sp = sliced.rfind(" ", max_chars // 2, max_chars)
        sliced = sliced[: (sp if sp > 0 else max_chars)].strip()
    return sliced or ct[:max_chars]


def _collect_unresolved_prefixes(unresolved_path: Path | None) -> list[str]:
    prefixes = list(_CITATION_FAST_SEFARIA_PREFIXES)
    reg_fast = get_works_registry()
    p = unresolved_path or UNRESOLVED_PATH
    if p.exists():
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            for ent in doc.get("entries", []):
                for rr in ent.get("requested_refs", []):
                    if not rr or reg_fast.is_external_ref(rr) or not re.search(r"[A-Za-z]", rr):
                        continue
                    base = re.sub(r"[\s,:]+\d.*$", "", rr).strip()
                    if base and f"{base}%" not in prefixes and not base.startswith("Shem MiShmuel"):
                        prefixes.append(f"{base}%")
        except (OSError, ValueError, TypeError) as exc:
            log.debug("Failed reading unresolved refs %s (%s)", p, exc)
    return list(dict.fromkeys(prefixes))


def _select_citation_fast_tasks(
    con: sqlite3.Connection,
    *,
    tier: str = "unresolved",
    unresolved_path: Path | None = None,
) -> list[tuple[str, str, str, str]]:
    """
    Select unembedded passages across `segments` and deduplicated `external_segments`
    for `citation_embeddings_fast`, ordered smallest work first.
    Returns `(source_table, ref_key, work_key, clean_text)`.
    """
    ensure_citation_fast_tables(con)
    existing = {
        (r[0], r[1]) for r in con.execute("SELECT DISTINCT source_table, ref_key FROM citation_embeddings_fast")
    }
    if tier == "unresolved":
        prefixes = list(_CITATION_FAST_SEFARIA_PREFIXES)
        reg_fast = get_works_registry()
        p = unresolved_path or UNRESOLVED_PATH
        if p.exists():
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                for ent in doc.get("entries", []):
                    for rr in ent.get("requested_refs", []):
                        if not rr or reg_fast.is_external_ref(rr) or not re.search(r"[A-Za-z]", rr):
                            continue
                        if rr.startswith(("Likkutei Torah", "Shem MiShmuel")):
                            continue
                        base = re.sub(r"[\s,:]+\d.*$", "", rr).strip()
                        if base and not any(base.startswith(ex.rstrip("%")) for ex in prefixes):
                            if base not in ("Mishneh Torah", "Shulchan Arukh"):
                                prefixes.append(f"{base}%")
            except (OSError, ValueError, TypeError) as exc:
                log.debug("Failed reading unresolved refs for citation fast %s (%s)", p, exc)
        prefixes = list(dict.fromkeys(prefixes))
    else:
        prefixes = _collect_unresolved_prefixes(unresolved_path)
        for pref in PRIORITY_CITATION_CORE_PREFIXES:
            if pref not in prefixes:
                prefixes.append(pref)
        for p in ("Rashi on %",):
            if p not in prefixes:
                prefixes.append(p)

    # Filter eligible Sefaria refs
    like_sql = " OR ".join("sefaria_ref LIKE ?" for _ in prefixes)
    extra_cat = " OR category = 'bavli'" if tier == "core" else ""
    seg_rows = con.execute(
        f"SELECT sefaria_ref, book_he, word_count, he_text FROM segments WHERE word_count >= 5 AND ({like_sql}{extra_cat})",
        tuple(prefixes),
    ).fetchall()

    raw_tasks: list[tuple[str, str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    work_counts: dict[str, int] = {}

    for sref, bk_he, _wc, he_text in seg_rows:
        if sref.startswith("Shem MiShmuel"):
            continue
        k = ("segments", sref)
        if k in existing or k in seen:
            continue
        ct = clean_passage_text(he_text, max_chars=2_000_000, strip_boilerplate=False)
        if len(ct.split()) < 4:
            continue
        wk = normalize_work_key(bk_he or sref.split(",")[0])
        raw_tasks.append(("segments", sref, wk, ct))
        seen.add(k)
        work_counts[wk] = work_counts.get(wk, 0) + 1

    # Deduplicated external segments matching unresolved/target works
    has_meta = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone()
    )
    ext_sql = (
        "SELECT e.ext_ref, e.work_he, e.he_text FROM external_segments e "
        "LEFT JOIN external_segments_meta m ON e.ext_ref = m.ext_ref "
        "WHERE COALESCE(m.is_duplicate, 0) = 0 AND e.word_count >= 5"
        if has_meta
        else "SELECT ext_ref, work_he, he_text FROM external_segments WHERE word_count >= 5"
    )
    for er, whe, he_text in con.execute(ext_sql):
        whe_s = (whe or "").strip()
        if not whe_s:
            continue
        if tier != "core":
            if any(ex in whe_s for ex in _CITATION_FAST_EXT_EXCLUDE_SUBSTRINGS):
                continue
            if not any(sub in whe_s for sub in _CITATION_FAST_EXT_SUBSTRINGS):
                continue
        k = ("external_segments", er)
        if k in existing or k in seen:
            continue
        ct = clean_passage_text(he_text, max_chars=2_000_000, strip_boilerplate=False)
        if len(ct.split()) < 4:
            continue
        wk = normalize_work_key(whe_s)
        raw_tasks.append(("external_segments", er, wk, ct))
        seen.add(k)
        work_counts[wk] = work_counts.get(wk, 0) + 1

    # Order smallest works first so quick wins checkpoint early, keeping Zohar/giant works later
    raw_tasks.sort(key=lambda r: (work_counts.get(r[2], 999_999), r[2], r[1]))
    return raw_tasks


def cmd_build_citation_fast(
    *,
    tier: str = "unresolved",
    batch_size: int = 96,
    max_minutes: float | None = None,
    unresolved_path: Path | None = None,
) -> int:
    """Build B1 `intfloat/multilingual-e5-small` fast citation index (`citation_embeddings_fast`)."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    np, torch, _st = _import_ml()
    cfg = config_for_profile("e5-small")
    with open_sqlite(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        ensure_citation_fast_tables(con)
        row_dim_f = con.execute("SELECT LENGTH(vec) FROM citation_embeddings_fast LIMIT 1").fetchone()
        if row_dim_f and row_dim_f[0]:
            gate(
                int(row_dim_f[0]) == cfg.embed_dim * 2,
                "semantic_embeddings",
                "citation_fast_dim_mismatch",
                f"Existing citation_embeddings_fast vector byte_len={row_dim_f[0]} != {cfg.embed_dim * 2}.",
            )

        tasks = _select_citation_fast_tasks(con, tier=tier, unresolved_path=unresolved_path)
        if not tasks:
            print(f"citation_embeddings_fast ({tier}) is already up to date.", flush=True)
            return 0

        # Group chunks per passage so --max-minutes commits whole passages atomically.
        passage_groups: list[list[tuple[str, str, int, str, str]]] = []
        total_chunks = 0
        for stbl, rkey, wkey, ctext in tasks:
            grp = [(stbl, rkey, cidx, wkey, wtxt) for cidx, wtxt in enumerate(citation_fast_chunks(ctext))]
            if grp:
                passage_groups.append(grp)
                total_chunks += len(grp)

        print(
            f"Encoding {len(tasks)} passages ({total_chunks} chunks, tier={tier}) into citation_embeddings_fast using {cfg.model_name}...",
            flush=True,
        )
        model = _load_model(config=cfg, local_files_only=True)
        t0 = time.time()
        deadline = (t0 + max_minutes * 60.0) if (max_minutes and max_minutes > 0) else None
        chunk_commit = 2000
        done = 0
        since_commit = 0
        idx_g = 0

        while idx_g < len(passage_groups):
            if deadline and time.time() >= deadline:
                print(
                    f"Soft --max-minutes={max_minutes} reached after {done}/{total_chunks} chunks; checkpointing.",
                    flush=True,
                )
                break
            batch: list[tuple[str, str, int, str, str]] = []
            while idx_g < len(passage_groups) and (not batch or len(batch) + len(passage_groups[idx_g]) <= batch_size):
                batch.extend(passage_groups[idx_g])
                idx_g += 1
            for sub_i in range(0, len(batch), batch_size):
                sub_b = batch[sub_i : sub_i + batch_size]
                texts = ["passage: " + row[4] for row in sub_b]
                with torch.inference_mode():
                    vecs = _encode_text_batch(model, texts, batch_size=batch_size)
                vecs_f16 = np.asarray(vecs, dtype=np.float16)
                rows_ins = [(row[0], row[1], row[2], row[3], vecs_f16[j].tobytes()) for j, row in enumerate(sub_b)]
                con.executemany(
                    "INSERT OR REPLACE INTO citation_embeddings_fast(source_table, ref_key, chunk_idx, work_key, vec) VALUES (?,?,?,?,?)",
                    rows_ins,
                )
            done += len(batch)
            since_commit += len(batch)
            if since_commit >= chunk_commit or idx_g == len(passage_groups):
                con.commit()
                since_commit = 0
                elapsed = time.time() - t0
                rate = done / max(0.1, elapsed)
                eta_m = (total_chunks - done) / max(0.1, rate) / 60.0
                print(
                    f"  [cite-fast] {done}/{total_chunks} ({done / max(1, total_chunks):.1%}) | {rate:.1f} chunk/s | elapsed {elapsed:.1f}s | ETA {eta_m:.1f}m",
                    flush=True,
                )

        con.executemany(
            "INSERT OR REPLACE INTO citation_embedding_meta(key, value) VALUES (?, ?)",
            [
                ("model_name", cfg.model_name),
                ("embed_dim", str(cfg.embed_dim)),
                ("tier", tier),
                ("chunk_normal", "150/75"),
                ("chunk_mega", "180/120"),
                ("updated_at", datetime.now(timezone.utc).isoformat()),
            ],
        )
        con.commit()
    print(f"Completed citation_embeddings_fast checkpoint ({done} chunks) in {time.time() - t0:.1f}s.", flush=True)
    return 0


def cmd_stats_citation_fast() -> int:
    if not DB_PATH.exists():
        print(f"Database not found: {DB_PATH}")
        return 1
    with open_sqlite(DB_PATH, readonly=True) as con:
        if not has_citation_fast_embeddings(con):
            print("citation_embeddings_fast table is missing or empty (0 rows).")
            return 0
        tot_chunks = con.execute("SELECT COUNT(*) FROM citation_embeddings_fast").fetchone()[0]
        tot_refs = con.execute(
            "SELECT COUNT(*) FROM (SELECT DISTINCT source_table, ref_key FROM citation_embeddings_fast)"
        ).fetchone()[0]
        print(f"citation_embeddings_fast: {tot_chunks:,} chunks across {tot_refs:,} unique passages")
        for tbl, cnt in con.execute(
            "SELECT source_table, COUNT(*) FROM citation_embeddings_fast GROUP BY 1 ORDER BY 2 DESC"
        ):
            print(f"  {tbl}: {cnt:,} chunks")
    return 0


_FAST_INDEX_CACHE: (
    tuple[tuple[Any, ...], list[tuple[str, str, int]], Any, dict[tuple[str, str], Any], dict[tuple[str, str], Any]]
    | None
) = None

_MULTI_VOLUME_CANONICAL_WORKS: frozenset[str] = frozenset(
    {
        "avnei_nezer",
        "bach",
        "shulchan_arukh",
        "zohar",
        "tikkunei_zohar",
        "chiddushei_haran",
        "teshuvot_harashba",
        "bnei_yissaschar",
        "pri_etz_chaim",
        "etz_chaim",
    }
)


def _get_fast_index_cached(
    con: sqlite3.Connection,
    embed_dim: int,
) -> tuple[list[tuple[str, str, int]], Any, dict[tuple[str, str], Any], dict[tuple[str, str], Any]]:
    """Load `citation_embeddings_fast` into an in-memory float16 matrix keyed by both raw and canonical work keys."""
    global _FAST_INDEX_CACHE
    np = _import_numpy()
    db_key = _sqlite_cache_identity(con, "SELECT COUNT(*) FROM citation_embeddings_fast", embed_dim)
    if _FAST_INDEX_CACHE is not None and _FAST_INDEX_CACHE[0] == db_key:
        return _FAST_INDEX_CACHE[1], _FAST_INDEX_CACHE[2], _FAST_INDEX_CACHE[3], _FAST_INDEX_CACHE[4]

    rows = con.execute(
        "SELECT source_table, ref_key, chunk_idx, work_key, vec FROM citation_embeddings_fast"
    ).fetchall()
    if not rows:
        empty_mat = np.zeros((0, embed_dim), dtype=np.float16)
        _FAST_INDEX_CACHE = (db_key, [], empty_mat, {}, {})
        return [], empty_mat, {}, {}

    keys: list[tuple[str, str, int]] = []
    by_tbl_work_lists: dict[tuple[str, str], list[int]] = {}
    by_tbl_canon_lists: dict[tuple[str, str], list[int]] = {}
    blobs: list[bytes] = []
    canon_work_cache: dict[str, str] = {}
    for idx, (stbl, rk, cidx, wk, blob) in enumerate(rows):
        keys.append((stbl, rk, int(cidx)))
        by_tbl_work_lists.setdefault((stbl, wk), []).append(idx)
        c_wk = canon_work_cache.get(wk)
        if c_wk is None:
            c_wk = canonical_work_key(wk.replace("_", " "))
            canon_work_cache[wk] = c_wk
        by_tbl_canon_lists.setdefault((stbl, c_wk), []).append(idx)
        rk_head = rk.split(",")[0].split(":")[0].strip()
        if rk_head:
            c_rk = canon_work_cache.get(rk_head)
            if c_rk is None:
                c_rk = canonical_work_key(rk_head)
                canon_work_cache[rk_head] = c_rk
            if c_rk != c_wk:
                by_tbl_canon_lists.setdefault((stbl, c_rk), []).append(idx)
        blobs.append(blob)

    mat_f16 = np.frombuffer(b"".join(blobs), dtype=np.float16).reshape(len(rows), embed_dim)
    by_tbl_work = {k: np.asarray(idxs, dtype=np.int32) for k, idxs in by_tbl_work_lists.items()}
    by_tbl_canon = {k: np.asarray(sorted(set(idxs)), dtype=np.int32) for k, idxs in by_tbl_canon_lists.items()}
    _FAST_INDEX_CACHE = (db_key, keys, mat_f16, by_tbl_work, by_tbl_canon)
    return keys, mat_f16, by_tbl_work, by_tbl_canon


def search_citation_fast_dense(
    con: sqlite3.Connection,
    queries_he: list[str],
    *,
    ref_prefixes: list[str] | None = None,
    book_names_he: list[str] | None = None,
    ext_work_names: list[str] | None = None,
    top_k: int = 30,
    min_score: float = 0.0,
) -> list[tuple[float, str, str, int]]:
    """
    Search B1 `citation_embeddings_fast` (`e5-small`), optionally scoped to specific books/works.
    Uses an in-memory float16 matrix cache grouped by `(source_table, work_key)` and
    canonical work key for `< 5 ms` scoped cosine search with zero repeated SQLite BLOB reads.
    Returns `[(score, source_table, ref_key, best_chunk_idx), ...]`.
    """
    clean_qs = [q.strip() for q in queries_he if q and q.strip()]
    if not clean_qs or not has_citation_fast_embeddings(con):
        return []
    cfg = config_for_profile("e5-small")
    np = _import_numpy()
    qmat = encode_queries(clean_qs, config=cfg)

    keys, mat_f16, by_tbl_work, by_tbl_canon = _get_fast_index_cached(con, cfg.embed_dim)
    if not keys:
        return []

    has_scope = bool(ref_prefixes or book_names_he or ext_work_names)
    dup_ext_refs: set[str] = set()
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone():
        dup_ext_refs = {r[0] for r in con.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")}
    best: dict[tuple[str, str], tuple[float, int]] = {}

    if has_scope:
        idx_chunks: list[Any] = []
        for tbl_name, raw_names in (("segments", book_names_he or ()), ("external_segments", ext_work_names or ())):
            for raw_n in dict.fromkeys(x for x in raw_names if x):
                exact_arr = by_tbl_work.get((tbl_name, normalize_work_key(raw_n)))
                if exact_arr is not None:
                    idx_chunks.append(exact_arr)
                cwk = canonical_work_key(raw_n)
                if exact_arr is None or cwk in _MULTI_VOLUME_CANONICAL_WORKS:
                    c_arr = by_tbl_canon.get((tbl_name, cwk))
                    if c_arr is not None:
                        idx_chunks.append(c_arr)
        if ref_prefixes:
            pref_clean = tuple(p.rstrip("%") for p in ref_prefixes if p)
            if pref_clean:
                p_idxs = [i for i, (_stbl, rk, _ci) in enumerate(keys) if rk.startswith(pref_clean)]
                if p_idxs:
                    idx_chunks.append(np.asarray(p_idxs, dtype=np.int32))
        if not idx_chunks:
            return []
        sel_idxs = np.unique(np.concatenate(idx_chunks))
        sims = (mat_f16[sel_idxs].astype(np.float32) @ qmat.T).max(axis=1)
        for pos, sc_raw in enumerate(sims):
            sc = float(sc_raw)
            if sc < min_score:
                continue
            stbl, rkey, cidx = keys[int(sel_idxs[pos])]
            if stbl == "external_segments" and rkey in dup_ext_refs:
                continue
            pk = (stbl, rkey)
            if pk not in best or sc > best[pk][0]:
                best[pk] = (sc, cidx)
    else:
        block = 40_000
        n_rows = len(keys)
        for start in range(0, n_rows, block):
            end = min(n_rows, start + block)
            sims = (mat_f16[start:end].astype(np.float32) @ qmat.T).max(axis=1)
            for off, sc_raw in enumerate(sims):
                sc = float(sc_raw)
                if sc < min_score:
                    continue
                stbl, rkey, cidx = keys[start + off]
                if stbl == "external_segments" and rkey in dup_ext_refs:
                    continue
                pk = (stbl, rkey)
                if pk not in best or sc > best[pk][0]:
                    best[pk] = (sc, cidx)

    ranked = sorted(((sc, stbl, rkey, cidx) for (stbl, rkey), (sc, cidx) in best.items()), key=lambda x: -x[0])
    return ranked[:top_k]


def rerank_citation_candidates_ein_mishpat(
    con: sqlite3.Connection,
    query_texts: list[str],
    candidates: list[tuple[str, str, int, str]],
    *,
    profile_name: str = DEFAULT_PROFILE_NAME,
    batch_size: int = 16,
) -> list[tuple[float, str, str]]:
    """
    B2 Lazy On-Demand Reranker using `ein-mishpat` (`sources_of_ruling` vs `document` prompt).
    `candidates` are `(source_table, ref_key, chunk_idx, text_he)`.
    Looks up cached vectors in `citation_rerank_cache` (or `passage_embeddings` for chunk 0),
    encodes only uncached passages on CPU in float32, persists to cache, and returns max
    cosine per `(source_table, ref_key)` across `query_texts`.
    """
    clean_qs = [q.strip() for q in query_texts if q and q.strip()]
    if not clean_qs or not candidates:
        return []
    cfg = config_for_profile(profile_name)
    np = _import_numpy()
    can_write_cache = ensure_citation_rerank_cache(con)

    # Deduplicate candidate slices using content-addressed RerankSliceKey (text_sha256)
    cand_map: dict[RerankSliceKey, str] = {}
    cand_order: list[RerankSliceKey] = []
    for stbl, rkey, cidx, txt in candidates:
        clean_t = clean_passage_text(txt, max_chars=1400, strip_boilerplate=False)
        if not clean_t:
            continue
        t_sha = hashlib.sha256(clean_t.encode("utf-8")).hexdigest()[:32]
        skey = RerankSliceKey(
            model_name=cfg.model_name,
            source_table=stbl,
            ref_key=rkey,
            chunk_idx=int(cidx),
            text_sha256=t_sha,
        )
        if skey not in cand_map:
            cand_map[skey] = clean_t
            cand_order.append(skey)
    if not cand_map:
        return []

    has_cache_sha = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='citation_rerank_cache'").fetchone()
    ) and ("text_sha256" in {row[1] for row in con.execute("PRAGMA table_info(citation_rerank_cache)").fetchall()})

    # Batch lookup in citation_rerank_cache & passage_embeddings using chunked IN queries
    expected_bytes = cfg.embed_dim * 2
    vec_by_key: dict[RerankSliceKey, Any] = {}
    unique_refs = sorted({sk.ref_key for sk in cand_order})
    if has_cache_sha:
        for off in range(0, len(unique_refs), 200):
            chunk_refs = unique_refs[off : off + 200]
            ph = ",".join("?" for _ in chunk_refs)
            for stbl, rkey, cidx, t_sha, blob in con.execute(
                f"SELECT source_table, ref_key, chunk_idx, text_sha256, vec FROM citation_rerank_cache "
                f"WHERE model_name=? AND ref_key IN ({ph})",
                (cfg.model_name, *chunk_refs),
            ):
                if not t_sha or len(str(t_sha)) < 8:
                    continue
                skey = RerankSliceKey(
                    model_name=cfg.model_name,
                    source_table=stbl,
                    ref_key=rkey,
                    chunk_idx=int(cidx),
                    text_sha256=str(t_sha),
                )
                if skey not in cand_map or not blob:
                    continue
                if len(blob) != expected_bytes:
                    log.warning(
                        "Ignoring corrupt/mismatched citation_rerank_cache BLOB (%d bytes != %d) for %s",
                        len(blob),
                        expected_bytes,
                        skey,
                    )
                    continue
                vec_by_key[skey] = np.frombuffer(blob, dtype=np.float16).astype(np.float32)

    uncached = [(sk, txt) for sk, txt in cand_map.items() if sk not in vec_by_key]
    if uncached:
        uncached.sort(key=lambda x: len(x[1]))
        model = _get_cached_model(cfg)
        p_name = _resolve_prompt_name(model, prompt_kind="document", config=cfg) if not cfg.use_e5_prefix else None
        t0 = time.time()
        print(f"Lazy reranker ({cfg.model_name}): encoding {len(uncached)} uncached candidate(s)...", flush=True)
        for i in range(0, len(uncached), batch_size):
            batch = uncached[i : i + batch_size]
            texts = [("passage: " + t) if cfg.use_e5_prefix else t for _, t in batch]
            with _inference_context():
                vecs = _encode_text_batch(model, texts, batch_size=batch_size, prompt_name=p_name)
            vecs_f32 = np.asarray(vecs, dtype=np.float32)
            vecs_f16 = vecs_f32.astype(np.float16)
            ins_rows = []
            for j, (skey, _) in enumerate(batch):
                vec_by_key[skey] = vecs_f32[j]
                ins_rows.append(
                    (
                        skey.model_name,
                        skey.source_table,
                        skey.ref_key,
                        skey.chunk_idx,
                        skey.text_sha256,
                        vecs_f16[j].tobytes(),
                    )
                )
            if can_write_cache and ins_rows:
                try:
                    con.executemany(
                        "INSERT OR REPLACE INTO citation_rerank_cache"
                        "(model_name, source_table, ref_key, chunk_idx, text_sha256, vec) VALUES (?,?,?,?,?,?)",
                        ins_rows,
                    )
                    if ((i + len(batch)) % max(64, batch_size * 4) < batch_size) or (i + len(batch) == len(uncached)):
                        con.commit()
                        elapsed = time.time() - t0
                        rate = (i + len(batch)) / max(0.1, elapsed)
                        print(
                            f"  [rerank-cache] {i + len(batch)}/{len(uncached)} | {rate:.2f} pass/s | elapsed {elapsed:.1f}s",
                            flush=True,
                        )
                except sqlite3.OperationalError as exc:
                    if "readonly" in str(exc).lower():
                        can_write_cache = False
                    else:
                        raise

    qmat = encode_queries(clean_qs, config=cfg, prompt_kind="sources")
    active_keys = [sk for sk in cand_order if sk in vec_by_key]
    if not active_keys:
        return []
    cmat = np.stack([vec_by_key[sk] for sk in active_keys])
    sims = (cmat @ qmat.T).max(axis=1)
    best: dict[tuple[str, str], float] = {}
    for idx, sc_raw in enumerate(sims):
        sc = float(sc_raw)
        sk = active_keys[idx]
        pk = (sk.source_table, sk.ref_key)
        if pk not in best or sc > best[pk]:
            best[pk] = sc
    return sorted(((sc, stbl, rkey) for (stbl, rkey), sc in best.items()), key=lambda x: -x[0])


def search_shem_mishmuel_dense(
    con: sqlite3.Connection,
    query_he: str,
    *,
    exclude_ref: str | None = None,
    allowed_refs: set[str] | None = None,
    top_k: int = 15,
    min_score: float | None = None,
    config: EmbeddingSearchConfig | None = None,
) -> list[tuple[float, str]]:
    """Dense cosine search across `shem_mishmuel_corpus` embeddings with in-memory matrix cache."""
    global _SM_EMBED_CACHE
    if not has_embeddings(con):
        return []
    active_cfg = config or get_db_embedding_config(con)
    _validate_embedding_meta(con, config=active_cfg)
    dim = active_cfg.embed_dim
    eff_min = calibrated_dense_min_score(active_cfg, task="selfref") if min_score is None else float(min_score)
    np = _import_numpy()
    qvec = encode_queries([query_he], config=active_cfg, prompt_kind="parallels")[0]

    use_tbl = "passage_embeddings_chunks" if has_chunk_embeddings(con) else "passage_embeddings"
    sm_cache_key = _sqlite_cache_identity(
        con,
        f"SELECT COUNT(*) FROM {use_tbl} WHERE source_table='shem_mishmuel_corpus'",
        active_cfg.model_name,
        dim,
        use_tbl,
    )
    if _SM_EMBED_CACHE is None or _SM_EMBED_CACHE[0] != sm_cache_key:
        rows = con.execute(f"SELECT ref_key, vec FROM {use_tbl} WHERE source_table='shem_mishmuel_corpus'").fetchall()
        if use_tbl == "passage_embeddings_chunks":
            chunked_refs = {r[0] for r in rows}
            base_missing = [
                r
                for r in con.execute(
                    "SELECT ref_key, vec FROM passage_embeddings WHERE source_table='shem_mishmuel_corpus'"
                )
                if r[0] not in chunked_refs
            ]
            rows.extend(base_missing)
        if not rows:
            _SM_EMBED_CACHE = (sm_cache_key, [], None)
        else:
            sm_refs = [r[0] for r in rows]
            sm_mat = (
                np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float16).reshape(len(rows), dim).astype(np.float32)
            )
            _SM_EMBED_CACHE = (sm_cache_key, sm_refs, sm_mat)

    _ck, sm_refs, sm_mat = _SM_EMBED_CACHE
    if sm_mat is None or not sm_refs:
        return []
    sims = sm_mat @ qvec
    best: dict[str, float] = {}
    for idx, sc_raw in enumerate(sims):
        sc = float(sc_raw)
        if sc < eff_min:
            continue
        rk = sm_refs[idx]
        if exclude_ref and rk == exclude_ref:
            continue
        if allowed_refs is not None and rk not in allowed_refs:
            continue
        if rk not in best or sc > best[rk]:
            best[rk] = sc
    return sorted(((sc, rk) for rk, sc in best.items()), key=lambda x: -x[0])[:top_k]


def encode_topics_for_matching(
    texts: list[str],
    *,
    config: EmbeddingSearchConfig | None = None,
    batch_size: int = 32,
) -> list[list[float]] | None:
    """Offline-safe CPU topic encoder returning L2-normalized vectors, or None if ML deps/cache absent."""
    clean = [t.strip() for t in texts if t and t.strip()]
    if not clean or len(clean) != len(texts):
        return None
    active_cfg = config or DEFAULT_CONFIG
    try:
        np, torch, _st = _import_ml()
        model = _get_cached_model(active_cfg)
        prepared = [("query: " + t) if active_cfg.use_e5_prefix else t for t in clean]
        p_name = (
            _resolve_prompt_name(model, prompt_kind="related", config=active_cfg)
            if not active_cfg.use_e5_prefix
            else None
        )
        with torch.inference_mode():
            vecs = _encode_text_batch(model, prepared, batch_size=batch_size, prompt_name=p_name)
        arr = np.asarray(vecs, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        arr = arr / np.maximum(norms, 1e-8)
        return arr.tolist()
    except (ImportError, OSError, RuntimeError) as exc:
        log.info("Offline topic embedding unavailable (%s); falling back to lexical/synonym matching.", exc)
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Build & query local CPU dense embeddings in SQLite")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument(
        "--download-model", action="store_true", help="Download configured embedding model (needs network)"
    )
    grp.add_argument("--build", action="store_true", help="Encode unembedded SQLite passages using local HF cache")
    grp.add_argument(
        "--build-citation-works", action="store_true", help="Encode 100% of priority citation works & chunked passages"
    )
    grp.add_argument(
        "--build-citation-fast",
        action="store_true",
        help="Build fast B1 e5-small citation index (`citation_embeddings_fast`)",
    )
    grp.add_argument(
        "--stats-citation-fast", action="store_true", help="Show `citation_embeddings_fast` row statistics"
    )
    grp.add_argument(
        "--rebuild", action="store_true", help="Rebuild all passage_embeddings & sliding-window chunks cleanly"
    )
    grp.add_argument(
        "--recompute-centroids", action="store_true", help="Recompute stream_centroids from existing passage_embeddings"
    )
    grp.add_argument(
        "--sync-meta", action="store_true", help="Write/update embedding_meta in existing SQLite DB without re-encoding"
    )
    grp.add_argument("--stats", action="store_true", help="Show passage_embeddings row statistics")
    ap.add_argument(
        "--profile", default=DEFAULT_PROFILE_NAME, choices=sorted(MODEL_PROFILES.keys()), help="Embedding model profile"
    )
    ap.add_argument(
        "--citation-tier", default="unresolved", choices=("unresolved", "core"), help="Scope for --build-citation-fast"
    )
    ap.add_argument(
        "--include-citation-works", action="store_true", help="With --build, also encode priority citation works"
    )
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--max-ext-per-work", type=int, default=1200)
    ap.add_argument("--budget-tier", default="full", choices=("full", "core"), help="Passage stream budget tier")
    ap.add_argument(
        "--max-minutes", type=float, default=0.0, help="Optional soft wall-clock cutoff (minutes) for --build/--rebuild"
    )
    args = ap.parse_args()

    cfg = config_for_profile(args.profile)
    if args.download_model:
        return cmd_download_model(config=cfg)
    if args.sync_meta:
        return cmd_sync_meta(config=cfg)
    if args.build_citation_fast:
        return cmd_build_citation_fast(
            tier=args.citation_tier,
            batch_size=max(32, args.batch_size),
            max_minutes=(args.max_minutes if args.max_minutes > 0 else None),
        )
    if args.stats_citation_fast:
        return cmd_stats_citation_fast()
    if args.build_citation_works:
        return cmd_build_citation_works(batch_size=max(64, args.batch_size), config=cfg)
    if args.build or args.rebuild:
        rc = cmd_build(
            batch_size=args.batch_size,
            max_ext_per_work=args.max_ext_per_work,
            rebuild=args.rebuild,
            config=cfg,
            budget_tier=args.budget_tier,
            max_minutes=args.max_minutes,
        )
        if rc == 0 and args.include_citation_works:
            rc = cmd_build_citation_works(batch_size=max(64, args.batch_size), config=cfg)
        return rc
    if args.recompute_centroids:
        return cmd_recompute_centroids(config=cfg)
    if args.stats:
        return cmd_stats()
    return 1


if __name__ == "__main__":
    sys.exit(main())
