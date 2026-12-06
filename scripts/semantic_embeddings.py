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
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.hebrew_text import DIACRITICS_RE, HTML_TAG_RE, strip_diacritics  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402

log = get_logger("semantic_embeddings")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
REGISTRY_PATH = ROOT / "local_db" / "authority_cues_registry.json"
MODEL_NAME = "intfloat/multilingual-e5-small"
EMBED_DIM = 384


@dataclass(frozen=True)
class EmbeddingSearchConfig:
    """Immutable configuration controlling E5 embedding encoding, storage, and dense search."""

    model_name: str = MODEL_NAME
    embed_dim: int = EMBED_DIM
    chunk_words: int = 140
    chunk_stride: int = 40
    debias_alpha: float = 0.5
    min_keep_debiased: float = 0.25
    min_keep_raw: float = 0.72
    dual_full_weight: float = 0.60
    dual_thesis_weight: float = 0.40
    block_size: int = 20_000
    schema_version: str = "1"


DEFAULT_CONFIG = EmbeddingSearchConfig()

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


def _import_ml() -> tuple[Any, Any, Any]:
    import numpy as np  # type: ignore
    import torch  # type: ignore
    from sentence_transformers import SentenceTransformer  # type: ignore

    return np, torch, SentenceTransformer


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
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_emb_table_stream ON passage_embeddings(source_table, stream)"
    )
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
        "CREATE INDEX IF NOT EXISTS idx_emb_chunks_tbl_ref ON passage_embeddings_chunks(source_table, ref_key)"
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
    has_tbl = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='embedding_meta'"
    ).fetchone()
    if not has_tbl:
        log.warning("embedding_meta table is absent in SQLite; run `python scripts/semantic_embeddings.py --sync-meta`.")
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
    con = sqlite3.connect(str(DB_PATH))
    try:
        ensure_embeddings_table(con)
        detected = _infer_existing_embed_dim(con)
        rows = write_embedding_meta(con, config=config, detected_dim=detected)
        print(
            f"Synchronized embedding_meta in {DB_PATH}: "
            f"model={rows['model_name']}, embed_dim={rows['embed_dim']}, "
            f"chunk={rows['chunk_words']}/{rows['chunk_stride']}."
        )
    finally:
        con.close()
    return 0


def has_embeddings(con: sqlite3.Connection) -> bool:
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='passage_embeddings'"
    ).fetchone()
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


def split_sliding_word_chunks(text: str, window_words: int = 140, stride_words: int = 40) -> list[str]:
    """Split normalized passage into overlapping 140-word windows (40-word stride)."""
    words = text.split()
    if len(words) <= window_words:
        return [text] if words else []
    chunks: list[str] = []
    step = max(1, stride_words)
    for start in range(0, len(words), step):
        win = words[start : start + window_words]
        if len(win) < 20 and chunks:
            break
        chunks.append(" ".join(win))
        if start + window_words >= len(words):
            break
    return chunks or [text]


def normalize_work_key(label: str) -> str:
    return WORK_CLEAN_RE.sub("_", (label or "").strip().lower()).strip("_")[:64] or "unknown"


def _ext_stream_for_work(work_he: str, ext_ref: str) -> tuple[str, int] | None:
    """
    Map prioritized `external_segments.work_he` rows to `(intellectual_stream, min_words)`.
    Returns None for low-yield/noisy external texts so dense build stays fast & focused.
    """
    w = work_he or ""
    if any(k in w for k in ("אבני נזר", "אגלי טל")):
        return ("sochatchov_avnei_nezer", 25)
    if any(k in w for k in ("חידושי הרי\"ם", "חידושי הרים", "שפת אמת", "קול שמחה")):
        return ("kotzk_gur_peshischa", 25)
    if any(k in w for k in ("פרי צדיק", "מי השילוח", "צדקת הצדיק", "סוד ישרים")):
        return ("izhbitz_radzin_lublin", 25)
    if any(k in w for k in ("עבודת ישראל", "נועם אלימלך", "דגל מחנה אפרים", "מאור ושמש", "תפארת שלמה")):
        return ("classic_chassidus", 25)
    if any(k in w for k in ("מהר\"ל", "גבורות", "נצח ישראל", "נתיבות עולם")):
        return ("maharal", 25)
    if any(k in w for k in ("שאגת אריה", "העיטור", "יראים", "מנחת חינוך")):
        return ("lomdus_halacha", 30)
    if any(k in w for k in ("מהרש\"א", "עיון יעקב")):
        return ("parshanut_aggadah", 22)
    if any(k in w for k in ("נפש החיים", "הכוזרי", "מסילת ישרים", "פרי עץ חיים", "שער הכוונות", "שער הפסוקים", "מגלה עמוקות")):
        return ("kabbalah_rishonim", 28)
    return None


def _select_passages_to_encode(
    con: sqlite3.Connection, max_ext_per_work: int = 1200
) -> list[tuple[str, str, str, str, str]]:
    """
    Return balanced, co-citation-prioritized list of `(source_table, ref_key, stream, work_key, clean_text)`
    not yet embedded. Deduplicates `external_segments` across `otzaria` / `dicta_library` / `wikisource_he`
    and sorts by passage length to minimize CPU dynamic-padding overhead.
    """
    existing = {
        (r[0], r[1])
        for r in con.execute("SELECT source_table, ref_key FROM passage_embeddings")
    }
    tasks: list[tuple[str, str, str, str, str]] = []

    # 1. Full 9-volume Shem MiShmuel corpus (high priority, always encode all)
    has_sm = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'"
    ).fetchone()
    if has_sm:
        for u_ref, sec_title, he_text in con.execute(
            "SELECT unit_ref, section_title_he, he_text FROM shem_mishmuel_corpus ORDER BY unit_ref"
        ):
            if ("shem_mishmuel_corpus", u_ref) in existing:
                continue
            ct = clean_passage_text(he_text, max_chars=650)
            if len(ct.split()) >= 12:
                tasks.append((
                    "shem_mishmuel_corpus",
                    u_ref,
                    "intra_shem_mishmuel",
                    normalize_work_key(sec_title or "shem_mishmuel"),
                    ct,
                ))

    # 2. Balanced multi-stream Sefaria segments prioritized by co-citation frequency & substance
    cocite_freq = dict(
        con.execute("SELECT target_ref, COUNT(*) FROM cocitations GROUP BY target_ref").fetchall()
    )
    seg_stream_budgets: dict[str, int] = {
        "sochatchov_avnei_nezer": 1500,
        "kotzk_gur_peshischa": 1500,
        "izhbitz_radzin_lublin": 2000,
        "maharal": 3500,
        "classic_chassidus": 3500,
        "parshanut_aggadah": 4000,
        "lomdus_halacha": 2500,
        "kabbalah_rishonim": 3000,
        "intra_shem_mishmuel": 0,  # Already 100% covered in shem_mishmuel_corpus
    }
    seg_work_caps: dict[str, int] = {
        "sochatchov_avnei_nezer": 1000,
        "kotzk_gur_peshischa": 900,
        "izhbitz_radzin_lublin": 900,
        "maharal": 600,
        "classic_chassidus": 350,
        "parshanut_aggadah": 300,
        "lomdus_halacha": 250,
        "kabbalah_rishonim": 220,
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
        ct = clean_passage_text(he_text, max_chars=540)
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

    ext_stream_budgets: dict[str, int] = {
        "sochatchov_avnei_nezer": 2400,
        "kotzk_gur_peshischa": 1500,
        "lomdus_halacha": 1200,
        "classic_chassidus": 600,
        "kabbalah_rishonim": 600,
        "parshanut_aggadah": 400,
        "maharal": 400,
        "izhbitz_radzin_lublin": 400,
    }
    ext_work_caps: dict[str, int] = {
        "sochatchov_avnei_nezer": min(max_ext_per_work, 1200),
        "kotzk_gur_peshischa": min(max_ext_per_work, 550),
        "lomdus_halacha": min(max_ext_per_work, 400),
        "classic_chassidus": min(max_ext_per_work, 250),
        "kabbalah_rishonim": min(max_ext_per_work, 250),
        "parshanut_aggadah": min(max_ext_per_work, 400),
        "maharal": min(max_ext_per_work, 400),
        "izhbitz_radzin_lublin": min(max_ext_per_work, 400),
    }

    seen_ext_dedup: set[tuple[str, str]] = set()
    ext_stream_cnts: dict[str, int] = {}
    ext_work_cnts: dict[str, int] = {}

    for ext_ref, _prov, work_he, wc, he_text in ext_rows:
        shdr, is_dup = meta_by_ext.get(ext_ref, ("", 0))
        if is_dup == 1:
            continue
        mapped = _ext_stream_for_work(work_he, ext_ref)
        if not mapped:
            continue
        stream, min_w = mapped
        if wc < min_w:
            continue
        w_base = re.sub(r"\s+(חלק\s+[א-ת]|אורח חיים|יורה דעה|אבן העזר|חושן משפט).*", "", work_he).strip()
        w_key = normalize_work_key(w_base)
        ct = clean_passage_text(he_text, max_chars=960, header_prefix=shdr)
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

    tasks.sort(key=lambda r: len(r[4]))
    return tasks


def _load_model(local_files_only: bool = True) -> Any:
    _np, torch, SentenceTransformer = _import_ml()
    torch.set_num_threads(max(1, min(12, torch.get_num_threads())))
    model = SentenceTransformer(MODEL_NAME, device="cpu", local_files_only=local_files_only)
    model.max_seq_length = 256
    return model


def compute_stream_centroids(con: sqlite3.Connection) -> dict[str, int]:
    """Compute and persist normalized float16 centroids per stream & `__ALL__` in SQLite."""
    np, _torch, _st = _import_ml()
    ensure_embeddings_table(con)
    sums: dict[str, Any] = {}
    counts: dict[str, int] = {}
    cur = con.execute("SELECT stream, vec FROM passage_embeddings")
    while True:
        rows = cur.fetchmany(20_000)
        if not rows:
            break
        mat = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float16).reshape(len(rows), EMBED_DIM).astype(np.float32)
        if "__ALL__" not in sums:
            sums["__ALL__"] = np.zeros(EMBED_DIM, dtype=np.float64)
            counts["__ALL__"] = 0
        sums["__ALL__"] += mat.sum(axis=0)
        counts["__ALL__"] += len(rows)
        stream_idxs: dict[str, list[int]] = {}
        for idx, (st, _) in enumerate(rows):
            stream_idxs.setdefault(st, []).append(idx)
        for st, idxs in stream_idxs.items():
            if st not in sums:
                sums[st] = np.zeros(EMBED_DIM, dtype=np.float64)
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
    np, _torch, _st = _import_ml()
    row = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stream_centroids'").fetchone()
    if not row:
        return {}
    out: dict[str, Any] = {}
    for st, blob in con.execute("SELECT stream, centroid FROM stream_centroids"):
        out[st] = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
    return out


def cmd_recompute_centroids() -> int:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    con = sqlite3.connect(str(DB_PATH))
    if not has_embeddings(con):
        print("No passage_embeddings rows to compute centroids.", flush=True)
        con.close()
        return 0
    cnts = compute_stream_centroids(con)
    con.close()
    print(f"Computed {len(cnts)} stream centroids (total={cnts.get('__ALL__', 0)}).", flush=True)
    return 0


def cmd_build(batch_size: int = 64, max_ext_per_work: int = 1200, rebuild: bool = False) -> int:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    np, torch, _st = _import_ml()
    con = sqlite3.connect(str(DB_PATH))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    ensure_embeddings_table(con)
    if rebuild:
        con.execute("DELETE FROM passage_embeddings")
        con.execute("DELETE FROM passage_embeddings_chunks")
        con.execute("DELETE FROM stream_centroids")
        con.commit()

    tasks = _select_passages_to_encode(con, max_ext_per_work=max_ext_per_work)
    if not tasks:
        print("All eligible passages already embedded in passage_embeddings.", flush=True)
        compute_stream_centroids(con)
        write_embedding_meta(con)
        con.close()
        return 0

    print(f"Encoding {len(tasks)} unembedded passages using {MODEL_NAME} (batch_size={batch_size}, max_seq_length=256)...", flush=True)
    model = _load_model(local_files_only=True)

    # Expand 140-word / 40-stride sliding windows when full-text rebuild/new encode runs
    chunk_tasks: list[tuple[str, str, int, str, str, str]] = []
    for stbl, rkey, strm, wkey, ctext in tasks:
        wins = split_sliding_word_chunks(ctext, window_words=140, stride_words=40)
        for cidx, wtxt in enumerate(wins):
            chunk_tasks.append((stbl, rkey, cidx, strm, wkey, wtxt))

    t0 = time.time()
    chunk_commit = 2000
    done = 0
    for i in range(0, len(chunk_tasks), batch_size):
        batch = chunk_tasks[i : i + batch_size]
        texts = ["passage: " + row[5] for row in batch]
        with torch.inference_mode():
            vecs = model.encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
        vecs_f16 = np.asarray(vecs, dtype=np.float16)

        base_rows = [
            (row[0], row[1], row[3], row[4], vecs_f16[j].tobytes())
            for j, row in enumerate(batch)
            if row[2] == 0
        ]
        if base_rows:
            con.executemany(
                "INSERT OR REPLACE INTO passage_embeddings(source_table, ref_key, stream, work_key, vec) VALUES (?, ?, ?, ?, ?)",
                base_rows,
            )
        chunk_rows = [
            (row[0], row[1], row[2], row[3], row[4], vecs_f16[j].tobytes())
            for j, row in enumerate(batch)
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
                f"  [embed] {done}/{len(chunk_tasks)} chunks ({done / len(chunk_tasks):.1%}) | "
                f"{rate:.1f} chunk/s | elapsed {elapsed:.1f}s | ETA {eta_s / 60:.1f}m",
                flush=True,
            )
            if done >= 4000 and eta_s > 1800:
                print(
                    "WARNING: Projected remaining CPU encoding time exceeds 30 minutes; "
                    "progress committed so far.",
                    flush=True,
                )
                compute_stream_centroids(con)
                write_embedding_meta(con)
                con.close()
                return 3

    con.commit()
    compute_stream_centroids(con)
    write_embedding_meta(con)
    con.close()
    print(f"Completed embedding {done} chunks in {time.time() - t0:.1f}s.", flush=True)
    return 0


def cmd_stats() -> int:
    if not DB_PATH.exists():
        print(f"Database not found: {DB_PATH}")
        return 1
    con = sqlite3.connect(str(DB_PATH))
    if not has_embeddings(con):
        print("passage_embeddings table is missing or empty (0 rows).")
        con.close()
        return 0
    tot = con.execute("SELECT COUNT(*) FROM passage_embeddings").fetchone()[0]
    print(f"Total passage_embeddings rows: {tot}")
    for tbl, cnt in con.execute("SELECT source_table, COUNT(*) FROM passage_embeddings GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  table {tbl}: {cnt}")
    for st, cnt in con.execute("SELECT stream, COUNT(*) FROM passage_embeddings GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  stream {st}: {cnt}")
    con.close()
    return 0


# ---- Library APIs for `parallel_retriever.py` ----

_CACHED_MODEL: Any = None


def encode_queries(texts: list[str]) -> Any:
    """Encode a list of Hebrew query strings into L2-normalized float32 matrix `(N, 384)`."""
    global _CACHED_MODEL
    np, torch, _st = _import_ml()
    if not texts:
        return np.zeros((0, EMBED_DIM), dtype=np.float32)
    if _CACHED_MODEL is None:
        _CACHED_MODEL = _load_model(local_files_only=True)
    prefixed = ["query: " + clean_passage_text(t, max_chars=600) for t in texts]
    with torch.inference_mode():
        vecs = _CACHED_MODEL.encode(prefixed, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
    return np.asarray(vecs, dtype=np.float32)


def _debias_query_matrix(q_mat: Any, centroids: dict[str, Any], alpha: float = 0.5) -> Any:
    np, _torch, _st = _import_ml()
    if "intra_shem_mishmuel" in centroids or "__ALL__" in centroids:
        c = centroids.get("intra_shem_mishmuel", centroids.get("__ALL__"))
        dq = q_mat - (alpha * c)[None, :]
        norms = np.linalg.norm(dq, axis=1, keepdims=True)
        return dq / np.maximum(norms, 1e-6)
    return q_mat


def _debias_target_block(mat: Any, streams: list[str], centroids: dict[str, Any], alpha: float = 0.5) -> Any:
    np, _torch, _st = _import_ml()
    if not centroids:
        return mat
    c_default = centroids.get("__ALL__")
    c_mat = np.stack([centroids.get(s, c_default) if (s in centroids or c_default is not None) else np.zeros(EMBED_DIM, dtype=np.float32) for s in streams])
    dm = mat - alpha * c_mat
    norms = np.linalg.norm(dm, axis=1, keepdims=True)
    return dm / np.maximum(norms, 1e-6)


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
    np, _torch, _st = _import_ml()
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
        cur = con.execute(sql, allowed_tables + allowed_tables)
    else:
        cur = con.execute(
            f"SELECT source_table, ref_key, stream, work_key, vec, 0 AS is_base_fallback FROM passage_embeddings WHERE source_table IN ({placeholders})",
            allowed_tables,
        )

    best_per_ref: list[dict[tuple[str, str], tuple[float, str, str, str, str]]] = [{} for _ in range(nq)]
    fallback_rows = 0

    while True:
        rows = cur.fetchmany(config.block_size)
        if not rows:
            break
        fallback_rows += sum(int(r[5]) for r in rows)
        mat = np.frombuffer(b"".join(r[4] for r in rows), dtype=np.float16).reshape(len(rows), config.embed_dim).astype(np.float32)
        if debias_alpha > 0.0 and centroids:
            mat = _debias_target_block(mat, [r[2] for r in rows], centroids, alpha=debias_alpha)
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
) -> list[list[tuple[float, str, str, str, str]]]:
    """
    Combine conceptual full-unit dense scores (0.60) and core kushya/yesod thesis scores (0.40).
    """
    if full_vecs is None or len(full_vecs) == 0:
        return []
    full_res = search_dense_batch(
        con,
        full_vecs,
        top_k=top_k + 30,
        allowed_tables=allowed_tables,
        exclude_refs_per_query=exclude_refs_per_query,
    )
    thesis_res = search_dense_batch(
        con,
        thesis_vecs,
        top_k=top_k + 30,
        allowed_tables=allowed_tables,
        exclude_refs_per_query=exclude_refs_per_query,
    )
    out: list[list[tuple[float, str, str, str, str]]] = []
    for f_list, t_list in zip(full_res, thesis_res):
        by_key: dict[tuple[str, str], list[Any]] = {}
        for sc, stbl, rkey, strm, wkey in f_list:
            by_key[(stbl, rkey)] = [0.60 * sc, stbl, rkey, strm, wkey]
        for sc, stbl, rkey, strm, wkey in t_list:
            k = (stbl, rkey)
            if k in by_key:
                by_key[k][0] += 0.40 * sc
            else:
                by_key[k] = [0.40 * sc, stbl, rkey, strm, wkey]
        merged = sorted((tuple(v) for v in by_key.values()), key=lambda x: -x[0])
        out.append(merged[:top_k])
    return out


_RESCUE_MATRIX_CACHE: tuple[str, list[tuple[str, str]], Any] | None = None


def search_citation_rescue_dense(
    con: sqlite3.Connection,
    quote_he: str,
    top_k: int = 12,
) -> list[tuple[str, str]]:
    """
    Cached dense candidate lookup used strictly as an additive Citation Rescue generator.
    Caches the normalized float32 embedding matrix in memory once per process (~40 MB).
    """
    global _RESCUE_MATRIX_CACHE
    if not has_embeddings(con):
        return []
    _validate_embedding_meta(con)
    np, _torch, _st = _import_ml()
    db_path_key = str(con.execute("PRAGMA database_list").fetchone()[2] or "")
    if _RESCUE_MATRIX_CACHE is None or _RESCUE_MATRIX_CACHE[0] != db_path_key:
        dup_ext_refs: set[str] = set()
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone():
            dup_ext_refs = {r[0] for r in con.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")}
        rows = con.execute(
            "SELECT source_table, ref_key, vec FROM passage_embeddings WHERE source_table IN ('segments', 'external_segments')"
        ).fetchall()
        rows = [r for r in rows if not (r[0] == "external_segments" and r[1] in dup_ext_refs)]
        if not rows:
            _RESCUE_MATRIX_CACHE = (db_path_key, [], np.zeros((0, EMBED_DIM), dtype=np.float32))
        else:
            keys = [(r[0], r[1]) for r in rows]
            mat = np.frombuffer(b"".join(r[2] for r in rows), dtype=np.float16).reshape(len(rows), EMBED_DIM).astype(np.float32)
            _RESCUE_MATRIX_CACHE = (db_path_key, keys, mat)

    _k, keys, mat = _RESCUE_MATRIX_CACHE
    if len(keys) == 0:
        return []
    qvec = encode_queries([quote_he])[0]
    sims = mat @ qvec
    k = min(top_k, len(keys))
    top_idxs = np.argpartition(-sims, kth=k - 1)[:k]
    ranked = sorted(((float(sims[i]), keys[i]) for i in top_idxs if sims[i] >= 0.72), key=lambda x: -x[0])
    return [pair for _sc, pair in ranked]


def _load_priority_citation_prefixes(include_zohar: bool = True) -> list[str]:
    prefixes: list[str] = list(PRIORITY_CITATION_CORE_PREFIXES)
    if REGISTRY_PATH.exists():
        try:
            reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
            for ent in reg.get("authorities", []):
                if ent.get("status") == "non_source":
                    continue
                for pref in ent.get("sefaria_book_prefixes", []):
                    p = str(pref or "").strip()
                    if p and p not in prefixes and (include_zohar or not p.startswith("Zohar")):
                        prefixes.append(p)
        except Exception:
            pass
    if include_zohar:
        for zp in PRIORITY_CITATION_ZOHAR_PREFIXES:
            if zp not in prefixes:
                prefixes.append(zp)
    return prefixes


def ensure_clean_fts_maqaf(con: sqlite3.Connection) -> int:
    """Verify segments.he_consonants has zero maqaf-glued words; rebuild FTS5 if needed."""
    glued = con.execute(
        "SELECT COUNT(*) FROM segments WHERE he_consonants LIKE '%\u05BE%' OR he_consonants LIKE '%\u05C0%' OR he_consonants LIKE '%\u05C3%'"
    ).fetchone()[0]
    if glued == 0:
        return 0
    rows = con.execute(
        "SELECT rowid, he_text FROM segments WHERE he_consonants LIKE '%\u05BE%' OR he_consonants LIKE '%\u05C0%' OR he_consonants LIKE '%\u05C3%'"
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
    con.commit()
    return len(updates)


def _select_citation_work_tasks(
    con: sqlite3.Connection,
    *,
    include_zohar: bool = True,
) -> list[tuple[str, str, str, str, str, bool]]:
    """
    Select unembedded priority citation works (100% coverage, bypassing stream/work caps)
    plus missing `passage_embeddings_chunks` for `shem_mishmuel_corpus` and long citation works.
    Returns `(source_table, ref_key, stream, work_key, clean_text, allow_multi_chunk)`.
    """
    existing_base = {(r[0], r[1]) for r in con.execute("SELECT source_table, ref_key FROM passage_embeddings")}
    existing_chunks = {(r[0], r[1]) for r in con.execute("SELECT DISTINCT source_table, ref_key FROM passage_embeddings_chunks")}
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
                tasks.append((
                    "shem_mishmuel_corpus",
                    u_ref,
                    "intra_shem_mishmuel",
                    normalize_work_key(sec_title or "shem_mishmuel"),
                    ct,
                    True,
                ))
                seen_task.add(k)

    # 2. Priority citation works in segments (core works first, Zohar last)
    prefixes = _load_priority_citation_prefixes(include_zohar=include_zohar)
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
            tasks.append((
                "segments",
                sref,
                stream or "kabbalah_rishonim",
                normalize_work_key(bk_he or sref),
                ct,
                not is_zohar,
            ))
            seen_task.add(k)

    return tasks


def cmd_build_citation_works(batch_size: int = 96, include_zohar: bool = True) -> int:
    """Embed 100% of priority cited works and chunked long passages for citation & self-ref rescue."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    np, torch, _st = _import_ml()
    con = sqlite3.connect(str(DB_PATH))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    ensure_embeddings_table(con)
    fixed_maqaf = ensure_clean_fts_maqaf(con)
    if fixed_maqaf:
        print(f"Fixed {fixed_maqaf} maqaf-contaminated segments.he_consonants rows and rebuilt segments_fts.", flush=True)

    tasks = _select_citation_work_tasks(con, include_zohar=include_zohar)
    if not tasks:
        print("All priority citation works & chunks already embedded.", flush=True)
        compute_stream_centroids(con)
        con.close()
        return 0

    chunk_tasks: list[tuple[str, str, int, str, str, str]] = []
    for stbl, rkey, strm, wkey, ctext, allow_multi in tasks:
        if allow_multi:
            wins = split_sliding_word_chunks(ctext, window_words=140, stride_words=45)
        else:
            wins = [ctext[:540]]
        for cidx, wtxt in enumerate(wins):
            chunk_tasks.append((stbl, rkey, cidx, strm, wkey, wtxt))

    # Sort non-Zohar core tasks before Zohar while keeping short-to-long batching inside groups
    chunk_tasks.sort(key=lambda r: (1 if r[1].startswith("Zohar") else 0, len(r[5])))
    print(f"Encoding {len(tasks)} priority passages ({len(chunk_tasks)} chunks) using {MODEL_NAME}...", flush=True)
    model = _load_model(local_files_only=True)

    t0 = time.time()
    chunk_commit = 2000
    done = 0
    for i in range(0, len(chunk_tasks), batch_size):
        batch = chunk_tasks[i : i + batch_size]
        texts = ["passage: " + row[5] for row in batch]
        with torch.inference_mode():
            vecs = model.encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
        vecs_f16 = np.asarray(vecs, dtype=np.float16)

        base_rows = [
            (row[0], row[1], row[3], row[4], vecs_f16[j].tobytes())
            for j, row in enumerate(batch)
            if row[2] == 0
        ]
        if base_rows:
            con.executemany(
                "INSERT OR REPLACE INTO passage_embeddings(source_table, ref_key, stream, work_key, vec) VALUES (?, ?, ?, ?, ?)",
                base_rows,
            )
        chunk_rows = [
            (row[0], row[1], row[2], row[3], row[4], vecs_f16[j].tobytes())
            for j, row in enumerate(batch)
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
    compute_stream_centroids(con)
    write_embedding_meta(con)
    con.close()
    print(f"Completed priority citation embeddings ({done} chunks) in {time.time() - t0:.1f}s.", flush=True)
    return 0


_BOOK_EMBED_CACHE: dict[tuple[str, ...], tuple[list[tuple[str, str]], Any]] = {}
_SM_EMBED_CACHE: tuple[list[str], Any] | None = None


def search_book_scoped_dense(
    con: sqlite3.Connection,
    query_he: str,
    ref_prefixes: list[str],
    *,
    top_k: int = 12,
    min_score: float = 0.68,
) -> list[tuple[float, str, str]]:
    """
    Dense cosine search strictly scoped to candidate book/author prefixes in `passage_embeddings`
    and `passage_embeddings_chunks` with in-memory matrix caching.
    """
    if not ref_prefixes or not has_embeddings(con):
        return []
    _validate_embedding_meta(con)
    np, _torch, _st = _import_ml()
    qvec = encode_queries([query_he])[0]

    params = tuple(sorted(p if p.endswith("%") else f"{p}%" for p in ref_prefixes))
    cached = _BOOK_EMBED_CACHE.get(params)
    if cached is None:
        like_clauses = " OR ".join("ref_key LIKE ?" for _ in params)
        rows_all: list[tuple[str, str, bytes]] = []
        seen_tables: set[tuple[str, str]] = set()
        if has_chunk_embeddings(con):
            c_rows = con.execute(
                f"SELECT source_table, ref_key, vec FROM passage_embeddings_chunks WHERE source_table IN ('segments', 'external_segments') AND ({like_clauses})",
                params,
            ).fetchall()
            for stbl, rkey, v in c_rows:
                rows_all.append((stbl, rkey, v))
                seen_tables.add((stbl, rkey))

        b_rows = con.execute(
            f"SELECT source_table, ref_key, vec FROM passage_embeddings WHERE source_table IN ('segments', 'external_segments') AND ({like_clauses})",
            params,
        ).fetchall()
        for stbl, rkey, v in b_rows:
            if (stbl, rkey) not in seen_tables:
                rows_all.append((stbl, rkey, v))

        if not rows_all:
            _BOOK_EMBED_CACHE[params] = ([], None)
            return []
        meta = [(r[0], r[1]) for r in rows_all]
        mat = np.frombuffer(b"".join(r[2] for r in rows_all), dtype=np.float16).reshape(len(rows_all), EMBED_DIM).astype(np.float32)
        cached = (meta, mat)
        _BOOK_EMBED_CACHE[params] = cached

    meta, mat = cached
    if mat is None or not meta:
        return []
    sims = mat @ qvec
    best_by_ref: dict[tuple[str, str], float] = {}
    for idx, sc_raw in enumerate(sims):
        sc = float(sc_raw)
        if sc < min_score:
            continue
        k = meta[idx]
        if k not in best_by_ref or sc > best_by_ref[k]:
            best_by_ref[k] = sc
    ranked = sorted(((sc, stbl, rkey) for (stbl, rkey), sc in best_by_ref.items()), key=lambda x: -x[0])
    return ranked[:top_k]


def search_shem_mishmuel_dense(
    con: sqlite3.Connection,
    query_he: str,
    *,
    exclude_ref: str | None = None,
    allowed_refs: set[str] | None = None,
    top_k: int = 15,
    min_score: float = 0.65,
) -> list[tuple[float, str]]:
    """Dense cosine search across `shem_mishmuel_corpus` embeddings with in-memory matrix cache."""
    global _SM_EMBED_CACHE
    if not has_embeddings(con):
        return []
    _validate_embedding_meta(con)
    np, _torch, _st = _import_ml()
    qvec = encode_queries([query_he])[0]

    if _SM_EMBED_CACHE is None:
        use_tbl = "passage_embeddings_chunks" if has_chunk_embeddings(con) else "passage_embeddings"
        rows = con.execute(
            f"SELECT ref_key, vec FROM {use_tbl} WHERE source_table='shem_mishmuel_corpus'"
        ).fetchall()
        if use_tbl == "passage_embeddings_chunks":
            chunked_refs = {r[0] for r in rows}
            base_missing = [
                r for r in con.execute("SELECT ref_key, vec FROM passage_embeddings WHERE source_table='shem_mishmuel_corpus'")
                if r[0] not in chunked_refs
            ]
            rows.extend(base_missing)
        if not rows:
            _SM_EMBED_CACHE = ([], None)
        else:
            sm_refs = [r[0] for r in rows]
            sm_mat = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float16).reshape(len(rows), EMBED_DIM).astype(np.float32)
            _SM_EMBED_CACHE = (sm_refs, sm_mat)

    sm_refs, sm_mat = _SM_EMBED_CACHE
    if sm_mat is None or not sm_refs:
        return []
    sims = sm_mat @ qvec
    best: dict[str, float] = {}
    for idx, sc_raw in enumerate(sims):
        sc = float(sc_raw)
        if sc < min_score:
            continue
        rk = sm_refs[idx]
        if exclude_ref and rk == exclude_ref:
            continue
        if allowed_refs is not None and rk not in allowed_refs:
            continue
        if rk not in best or sc > best[rk]:
            best[rk] = sc
    return sorted(((sc, rk) for rk, sc in best.items()), key=lambda x: -x[0])[:top_k]


def main() -> int:
    ap = argparse.ArgumentParser(description="Build & query local CPU E5 dense embeddings in SQLite")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--download-model", action="store_true", help="Download intfloat/multilingual-e5-small (needs network)")
    grp.add_argument("--build", action="store_true", help="Encode unembedded SQLite passages using local HF cache")
    grp.add_argument("--build-citation-works", action="store_true", help="Encode 100% of priority citation works & chunked passages")
    grp.add_argument("--rebuild", action="store_true", help="Rebuild all passage_embeddings & sliding-window chunks cleanly")
    grp.add_argument("--recompute-centroids", action="store_true", help="Recompute stream_centroids from existing passage_embeddings")
    grp.add_argument("--sync-meta", action="store_true", help="Write/update embedding_meta in existing SQLite DB without re-encoding")
    grp.add_argument("--stats", action="store_true", help="Show passage_embeddings row statistics")
    ap.add_argument("--include-citation-works", action="store_true", help="With --build, also encode priority citation works")
    ap.add_argument("--no-zohar", action="store_true", help="Exclude main Zohar when running --build-citation-works")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--max-ext-per-work", type=int, default=1200)
    args = ap.parse_args()

    if args.download_model:
        return cmd_download_model()
    if args.sync_meta:
        return cmd_sync_meta()
    if args.build_citation_works:
        return cmd_build_citation_works(batch_size=max(64, args.batch_size), include_zohar=not args.no_zohar)
    if args.build or args.rebuild:
        rc = cmd_build(batch_size=args.batch_size, max_ext_per_work=args.max_ext_per_work, rebuild=args.rebuild)
        if rc == 0 and args.include_citation_works:
            rc = cmd_build_citation_works(batch_size=max(64, args.batch_size), include_zohar=not args.no_zohar)
        return rc
    if args.recompute_centroids:
        return cmd_recompute_centroids()
    if args.stats:
        return cmd_stats()
    return 1


if __name__ == "__main__":
    sys.exit(main())
