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
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
MODEL_NAME = "intfloat/multilingual-e5-small"
EMBED_DIM = 384

HTML_RE = re.compile(r"<[^>]+>")
NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
WORK_CLEAN_RE = re.compile(r"[^a-zA-Z0-9\u05D0-\u05EA]+")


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


def has_embeddings(con: sqlite3.Connection) -> bool:
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='passage_embeddings'"
    ).fetchone()
    if not row:
        return False
    cnt = con.execute("SELECT COUNT(*) FROM passage_embeddings").fetchone()[0]
    return cnt > 0


def clean_passage_text(text: str, max_chars: int = 1100) -> str:
    s = re.sub(r"<br\s*/?>", " ", str(text or ""))
    s = HTML_RE.sub("", s)
    s = s.replace("&nbsp;", " ").replace("&thinsp;", " ")
    s = NIKUD_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:max_chars]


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
        mapped = _ext_stream_for_work(work_he, ext_ref)
        if not mapped:
            continue
        stream, min_w = mapped
        if wc < min_w:
            continue
        w_base = re.sub(r"\s+(חלק\s+[א-ת]|אורח חיים|יורה דעה|אבן העזר|חושן משפט).*", "", work_he).strip()
        w_key = normalize_work_key(w_base)
        ct = clean_passage_text(he_text, max_chars=540)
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
    model.max_seq_length = 160
    return model


def cmd_download_model() -> int:
    print(f"Downloading / verifying HuggingFace model '{MODEL_NAME}'...", flush=True)
    _np, _torch, SentenceTransformer = _import_ml()
    t0 = time.time()
    model = SentenceTransformer(MODEL_NAME, device="cpu", local_files_only=False)
    vec = model.encode(["query: חנוכה נר מצוה"], normalize_embeddings=True)
    print(f"Model ready in {time.time() - t0:.1f}s (embedding dim={vec.shape[-1]}).", flush=True)
    return 0


def cmd_build(batch_size: int = 64, max_ext_per_work: int = 1200) -> int:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database: {DB_PATH}")
    np, torch, _st = _import_ml()
    con = sqlite3.connect(str(DB_PATH))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    ensure_embeddings_table(con)

    tasks = _select_passages_to_encode(con, max_ext_per_work=max_ext_per_work)
    if not tasks:
        print("All eligible passages already embedded in passage_embeddings.", flush=True)
        con.close()
        return 0

    print(f"Encoding {len(tasks)} unembedded passages using {MODEL_NAME} (batch_size={batch_size})...", flush=True)
    model = _load_model(local_files_only=True)

    t0 = time.time()
    chunk_commit = 2000
    done = 0
    for i in range(0, len(tasks), batch_size):
        chunk = tasks[i : i + batch_size]
        texts = ["passage: " + row[4] for row in chunk]
        with torch.inference_mode():
            vecs = model.encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
        vecs_f16 = np.asarray(vecs, dtype=np.float16)

        rows_to_insert = [
            (row[0], row[1], row[2], row[3], vecs_f16[j].tobytes())
            for j, row in enumerate(chunk)
        ]
        con.executemany(
            "INSERT OR REPLACE INTO passage_embeddings(source_table, ref_key, stream, work_key, vec) VALUES (?, ?, ?, ?, ?)",
            rows_to_insert,
        )
        done += len(chunk)
        if done % chunk_commit < batch_size or done == len(tasks):
            con.commit()
            elapsed = time.time() - t0
            rate = done / max(0.1, elapsed)
            eta_s = (len(tasks) - done) / max(0.1, rate)
            print(
                f"  [embed] {done}/{len(tasks)} ({done / len(tasks):.1%}) | "
                f"{rate:.1f} pass/s | elapsed {elapsed:.1f}s | ETA {eta_s / 60:.1f}m",
                flush=True,
            )
            if done >= 4000 and eta_s > 1800:
                print(
                    "WARNING: Projected remaining CPU encoding time exceeds 30 minutes; "
                    "progress committed so far. Re-run with smaller slice or re-plan.",
                    flush=True,
                )
                con.close()
                return 3

    con.commit()
    con.close()
    print(f"Completed embedding {done} passages in {time.time() - t0:.1f}s.", flush=True)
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


def search_dense_batch(
    con: sqlite3.Connection,
    query_vecs: Any,
    *,
    top_k: int = 80,
    allowed_tables: tuple[str, ...] = ("segments", "external_segments"),
    exclude_refs_per_query: list[set[str]] | None = None,
) -> list[list[tuple[float, str, str, str, str]]]:
    """
    Vectorized dense cosine search over SQLite `passage_embeddings` in memory-bounded chunks.
    Returns for each query row: list of `(cosine_score, source_table, ref_key, stream, work_key)`.
    """
    np, _torch, _st = _import_ml()
    if query_vecs is None or len(query_vecs) == 0 or not has_embeddings(con):
        return [[] for _ in range(len(query_vecs) if query_vecs is not None else 0)]

    nq = len(query_vecs)
    q_mat = np.asarray(query_vecs, dtype=np.float32)

    placeholders = ",".join("?" for _ in allowed_tables)
    cur = con.execute(
        f"SELECT source_table, ref_key, stream, work_key, vec FROM passage_embeddings WHERE source_table IN ({placeholders})",
        allowed_tables,
    )

    # Maintain top candidates across 20k-row streaming blocks (zero OOM risk)
    heaps: list[list[tuple[float, str, str, str, str]]] = [[] for _ in range(nq)]
    keep_limit = top_k + 40

    while True:
        rows = cur.fetchmany(20_000)
        if not rows:
            break
        mat = np.frombuffer(b"".join(r[4] for r in rows), dtype=np.float16).reshape(len(rows), EMBED_DIM).astype(np.float32)
        sims = q_mat @ mat.T  # shape (nq, len(rows))
        k_block = min(keep_limit, len(rows))
        top_idxs = np.argpartition(-sims, kth=k_block - 1, axis=1)[:, :k_block]
        for qi in range(nq):
            excl = exclude_refs_per_query[qi] if exclude_refs_per_query else set()
            q_list = heaps[qi]
            for ri in top_idxs[qi]:
                score = float(sims[qi, ri])
                if score < 0.72:
                    continue
                stbl, rkey, strm, wkey, _ = rows[ri]
                if rkey in excl:
                    continue
                q_list.append((score, stbl, rkey, strm, wkey))
            if len(q_list) > keep_limit * 2:
                q_list.sort(key=lambda x: -x[0])
                del q_list[keep_limit:]

    results: list[list[tuple[float, str, str, str, str]]] = []
    for q_list in heaps:
        q_list.sort(key=lambda x: -x[0])
        results.append(q_list[:top_k])
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="Build & query local CPU E5 dense embeddings in SQLite")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--download-model", action="store_true", help="Download intfloat/multilingual-e5-small (needs network)")
    grp.add_argument("--build", action="store_true", help="Encode unembedded SQLite passages using local HF cache")
    grp.add_argument("--stats", action="store_true", help="Show passage_embeddings row statistics")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--max-ext-per-work", type=int, default=1200)
    args = ap.parse_args()

    if args.download_model:
        return cmd_download_model()
    if args.build:
        return cmd_build(batch_size=args.batch_size, max_ext_per_work=args.max_ext_per_work)
    if args.stats:
        return cmd_stats()
    return 1


if __name__ == "__main__":
    sys.exit(main())
