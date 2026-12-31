"""Dedicated Local Vector+Graph SQLite Store (`local_db/citation_graph.sqlite`).

Stores canonical source nodes, expounder/commentator nodes, *Shem MiShmuel* segment
nodes, Gram-Schmidt orthogonalized `delta_vec` edge embeddings, quote-stripped
`residual_vec` embeddings, online adaptive `pos_proto_vec` / `neg_proto_vec` feedback
prototypes, unified cross-corpus interpretive angle clusters (`citation_angle_clusters`),
and verified `paraphrase_bridges` in an isolated local SQLite store.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Generator, Mapping
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from .adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
from .hebrew_norm import (
    STOPWORDS_HE,
    expand_search_abbreviations,
    fold_final_letters,
    matches_with_proclitics,
    norm_search_text,
    strip_proclitics,
)
from .hebrew_text import strip_diacritics, trim_word_boundary
from .io import bump_sqlite_corpus_epoch, get_sqlite_corpus_epoch, open_sqlite
from .logging_utils import get_logger

__all__ = [
    "DEFAULT_GRAPH_DB_PATH",
    "VALID_EDGE_KINDS",
    "VALID_NODE_KINDS",
    "open_citation_graph",
    "ensure_citation_graph_schema",
    "encode_f16_vec",
    "decode_f16_vec",
    "normalize_vec",
    "gram_schmidt_delta",
    "mask_base_quote_tokens",
    "content_stems",
    "upsert_graph_node",
    "upsert_graph_edge",
    "score_edge_for_context",
    "rank_edges_for_context",
    "record_edge_feedback",
    "is_clean_angle_label_he",
    "clean_complete_angle_phrase",
    "is_angle_label_grounded_in_maamar",
    "cluster_angles_for_base_ref",
    "get_angle_groups_for_base_ref",
    "MIN_BRIDGE_CONTENT_STEMS",
    "prune_weak_paraphrase_bridges",
    "upsert_paraphrase_bridge",
    "lookup_paraphrase_bridge",
]

log = get_logger("smlib.citation_graph")

DEFAULT_GRAPH_DB_PATH = ROOT / "local_db" / "citation_graph.sqlite"
MIN_BRIDGE_CONTENT_STEMS = 3

VALID_NODE_KINDS: frozenset[str] = frozenset({"canonical_source", "expounder", "shem_mishmuel"})
VALID_EDGE_KINDS: frozenset[str] = frozenset(
    {
        "expounds_primary",
        "sm_expounds_primary",
        "transmits_quote",
        "paraphrase_bridge",
        "co_quoted_sibling",
    }
)


def _utc_now() -> str:
    from .io import utc_now_iso

    return utc_now_iso()


def ensure_citation_graph_schema(conn: sqlite3.Connection) -> None:
    """Idempotently create all tables and indexes in `citation_graph.sqlite`."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS citation_graph_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS citation_graph_nodes (
            ref_key TEXT PRIMARY KEY,
            node_kind TEXT NOT NULL,
            source_table TEXT NOT NULL,
            display_ref_he TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            chronology_tier INTEGER NOT NULL DEFAULT 6,
            stream TEXT NOT NULL DEFAULT '',
            court TEXT,
            era_year INTEGER,
            base_vec BLOB,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS citation_graph_edges (
            base_ref TEXT NOT NULL,
            related_ref TEXT NOT NULL,
            edge_kind TEXT NOT NULL,
            residual_vec BLOB,
            delta_vec BLOB,
            angle_id TEXT NOT NULL DEFAULT '',
            angle_label_he TEXT NOT NULL DEFAULT '',
            angle_stems_json TEXT NOT NULL DEFAULT '[]',
            pos_proto_vec BLOB,
            neg_proto_vec BLOB,
            pos_count INTEGER NOT NULL DEFAULT 0,
            neg_count INTEGER NOT NULL DEFAULT 0,
            evidence_count INTEGER NOT NULL DEFAULT 1,
            source_origin TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            PRIMARY KEY (base_ref, related_ref, edge_kind)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS citation_angle_clusters (
            base_ref TEXT NOT NULL,
            angle_id TEXT NOT NULL,
            label_he TEXT NOT NULL,
            centroid_vec BLOB,
            top_stems_json TEXT NOT NULL DEFAULT '[]',
            sm_count INTEGER NOT NULL DEFAULT 0,
            ext_count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (base_ref, angle_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS paraphrase_bridges (
            phrase_sig TEXT PRIMARY KEY,
            sample_phrase_he TEXT NOT NULL,
            canonical_ref TEXT NOT NULL,
            alt_refs_json TEXT NOT NULL DEFAULT '[]',
            evidence_count INTEGER NOT NULL DEFAULT 1,
            confidence REAL NOT NULL DEFAULT 0.9,
            source_origin TEXT NOT NULL DEFAULT 'genealogy',
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cg_edges_base ON citation_graph_edges(base_ref, edge_kind)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cg_edges_rel ON citation_graph_edges(related_ref)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cg_edges_angle ON citation_graph_edges(base_ref, angle_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cg_clusters_base ON citation_angle_clusters(base_ref)")
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='corpus_meta'").fetchone():
        bump_sqlite_corpus_epoch(conn)
    conn.commit()


@contextmanager
def open_citation_graph(
    db_path: Path | None = None, *, readonly: bool = False
) -> Generator[sqlite3.Connection, None, None]:
    """Open `local_db/citation_graph.sqlite`, ensuring schema exists on read-write opens."""
    eff_path = DEFAULT_GRAPH_DB_PATH if db_path is None else Path(db_path)
    if readonly and not eff_path.exists():
        # Create empty schema in-memory? Never mutate unexpected readonly path; yield in-memory empty schema.
        with open_sqlite(":memory:") as mem_con:
            ensure_citation_graph_schema(mem_con)
            yield mem_con
            return
    with open_sqlite(eff_path, readonly=readonly) as conn:
        if not readonly:
            ensure_citation_graph_schema(conn)
            prune_weak_paraphrase_bridges(conn)
        yield conn


def normalize_vec(vec: np.ndarray | list[float] | tuple[float, ...]) -> np.ndarray:
    """Return an L2-normalized `float32` 1D array (zero vector if norm <= 1e-8)."""
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-8:
        return np.zeros_like(arr, dtype=np.float32)
    return (arr / norm).astype(np.float32, copy=False)


def encode_f16_vec(vec: np.ndarray | list[float] | tuple[float, ...] | None) -> bytes | None:
    """L2-normalize and serialize a vector as compact `float16` bytes."""
    if vec is None:
        return None
    normed = normalize_vec(vec)
    if normed.size == 0 or float(np.linalg.norm(normed)) <= 1e-8:
        return None
    return normed.astype(np.float16).tobytes()


def decode_f16_vec(blob: bytes | memoryview | None) -> np.ndarray | None:
    """Deserialize a `float16` BLOB into an L2-normalized `float32` vector."""
    if not blob:
        return None
    arr = np.frombuffer(bytes(blob), dtype=np.float16).astype(np.float32)
    if arr.size == 0:
        return None
    return normalize_vec(arr)


def gram_schmidt_delta(vec: np.ndarray | list[float], base_vec: np.ndarray | list[float] | None) -> np.ndarray:
    """Orthogonalize `vec` against `base_vec` to isolate interpretive direction (`delta_vec`)."""
    v = normalize_vec(vec)
    if base_vec is None or v.size == 0:
        return v
    b = normalize_vec(base_vec)
    if b.size != v.size or float(np.linalg.norm(b)) <= 1e-8:
        return v
    proj = float(np.dot(v, b)) * b
    ortho = v - proj
    norm_ortho = float(np.linalg.norm(ortho))
    if norm_ortho <= 1e-5:
        return v
    return (ortho / norm_ortho).astype(np.float32, copy=False)


def content_stems(text: str) -> list[str]:
    """Extract proclitic-stripped, final-folded Hebrew content stems."""
    cleaned = norm_search_text(expand_search_abbreviations(text or ""))
    out: list[str] = []
    for tok in cleaned.split():
        if len(tok) < 3 or tok in STOPWORDS_HE:
            continue
        st = fold_final_letters(strip_proclitics(tok, max_strip=2, min_stem_len=3))
        if len(st) >= 3 and st not in STOPWORDS_HE:
            out.append(st)
    return out


def mask_base_quote_tokens(related_text: str, base_text: str) -> str:
    """Strip shared base-quote tokens from `related_text` so embeddings capture commentary only."""
    base_stems = set(content_stems(base_text))
    if not base_stems:
        return (related_text or "").strip()
    kept: list[str] = []
    for raw_tok in (related_text or "").split():
        stems = content_stems(raw_tok)
        if stems and all(s in base_stems for s in stems):
            continue
        kept.append(raw_tok)
    return " ".join(kept).strip()


def upsert_graph_node(
    conn: sqlite3.Connection,
    *,
    ref_key: str,
    node_kind: str,
    source_table: str,
    display_ref_he: str,
    category: str = "",
    chronology_tier: int = 6,
    stream: str = "",
    court: str | None = None,
    era_year: int | None = None,
    base_vec: np.ndarray | list[float] | None = None,
) -> None:
    """Insert or update a node in `citation_graph_nodes`."""
    if node_kind not in VALID_NODE_KINDS:
        raise ValueError(f"Invalid node_kind {node_kind!r}")
    blob = encode_f16_vec(base_vec)
    conn.execute(
        """
        INSERT INTO citation_graph_nodes
            (ref_key, node_kind, source_table, display_ref_he, category, chronology_tier,
             stream, court, era_year, base_vec, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ref_key) DO UPDATE SET
            node_kind = excluded.node_kind,
            source_table = excluded.source_table,
            display_ref_he = CASE WHEN excluded.display_ref_he != '' THEN excluded.display_ref_he ELSE citation_graph_nodes.display_ref_he END,
            category = CASE WHEN excluded.category != '' THEN excluded.category ELSE citation_graph_nodes.category END,
            chronology_tier = excluded.chronology_tier,
            stream = CASE WHEN excluded.stream != '' THEN excluded.stream ELSE citation_graph_nodes.stream END,
            court = COALESCE(excluded.court, citation_graph_nodes.court),
            era_year = COALESCE(excluded.era_year, citation_graph_nodes.era_year),
            base_vec = COALESCE(excluded.base_vec, citation_graph_nodes.base_vec),
            updated_at = excluded.updated_at
        """,
        (
            ref_key,
            node_kind,
            source_table,
            display_ref_he,
            category,
            int(chronology_tier),
            stream,
            court,
            era_year,
            blob,
            _utc_now(),
        ),
    )


def upsert_graph_edge(
    conn: sqlite3.Connection,
    *,
    base_ref: str,
    related_ref: str,
    edge_kind: str,
    residual_vec: np.ndarray | list[float] | None = None,
    delta_vec: np.ndarray | list[float] | None = None,
    angle_stems: list[str] | tuple[str, ...] = (),
    angle_id: str = "",
    angle_label_he: str = "",
    evidence_count: int = 1,
    source_origin: str = "",
) -> None:
    """Insert or update a typed edge in `citation_graph_edges` while preserving learned prototypes."""
    if edge_kind not in VALID_EDGE_KINDS:
        raise ValueError(f"Invalid edge_kind {edge_kind!r}")
    res_blob = encode_f16_vec(residual_vec)
    del_blob = encode_f16_vec(delta_vec)
    stems_json = json.dumps(list(dict.fromkeys(str(s) for s in angle_stems if s)), ensure_ascii=False)
    conn.execute(
        """
        INSERT INTO citation_graph_edges
            (base_ref, related_ref, edge_kind, residual_vec, delta_vec, angle_id, angle_label_he,
             angle_stems_json, evidence_count, source_origin, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(base_ref, related_ref, edge_kind) DO UPDATE SET
            residual_vec = COALESCE(excluded.residual_vec, citation_graph_edges.residual_vec),
            delta_vec = COALESCE(excluded.delta_vec, citation_graph_edges.delta_vec),
            angle_id = CASE WHEN excluded.angle_id != '' THEN excluded.angle_id ELSE citation_graph_edges.angle_id END,
            angle_label_he = CASE WHEN excluded.angle_label_he != '' THEN excluded.angle_label_he ELSE citation_graph_edges.angle_label_he END,
            angle_stems_json = CASE WHEN excluded.angle_stems_json != '[]' THEN excluded.angle_stems_json ELSE citation_graph_edges.angle_stems_json END,
            evidence_count = MAX(citation_graph_edges.evidence_count, excluded.evidence_count),
            source_origin = CASE WHEN excluded.source_origin != '' THEN excluded.source_origin ELSE citation_graph_edges.source_origin END,
            updated_at = excluded.updated_at
        """,
        (
            base_ref,
            related_ref,
            edge_kind,
            res_blob,
            del_blob,
            angle_id,
            angle_label_he,
            stems_json,
            int(evidence_count),
            source_origin,
            _utc_now(),
        ),
    )


def _cos(a: np.ndarray | None, b: np.ndarray | None) -> float:
    if a is None or b is None or a.size == 0 or b.size == 0 or a.size != b.size:
        return 0.0
    return float(np.dot(a, b))


def score_edge_for_context(
    edge: dict[str, Any],
    q_delta: np.ndarray | None,
    q_stems: set[str],
    idf_map: dict[str, float],
) -> float:
    """Compute contextual relevance score combining orthogonal `delta_vec`, `residual_vec`, and online prototypes."""
    del_v = edge.get("delta_vec")
    if isinstance(del_v, (bytes, memoryview)):
        del_v = decode_f16_vec(del_v)
    res_v = edge.get("residual_vec")
    if isinstance(res_v, (bytes, memoryview)):
        res_v = decode_f16_vec(res_v)
    pos_v = edge.get("pos_proto_vec")
    if isinstance(pos_v, (bytes, memoryview)):
        pos_v = decode_f16_vec(pos_v)
    neg_v = edge.get("neg_proto_vec")
    if isinstance(neg_v, (bytes, memoryview)):
        neg_v = decode_f16_vec(neg_v)

    s_delta = _cos(q_delta, del_v)
    s_resid = _cos(q_delta, res_v)
    s_pos = _cos(q_delta, pos_v)
    s_neg = _cos(q_delta, neg_v)
    neg_pen = 0.30 * max(0.0, s_neg - 0.78)

    estems_raw = edge.get("angle_stems")
    if estems_raw is None:
        try:
            estems_raw = json.loads(str(edge.get("angle_stems_json") or "[]"))
        except json.JSONDecodeError:
            estems_raw = []
    estems = {str(s) for s in estems_raw if s}
    shared = q_stems & estems
    idf_bonus = 0.0
    if shared and q_stems:
        tot_q = sum(idf_map.get(s, 1.0) for s in q_stems) or 1.0
        idf_bonus = min(0.25, 0.25 * (sum(idf_map.get(s, 1.0) for s in shared) / tot_q))

    if q_delta is None or del_v is None:
        return round(idf_bonus * 2.5 - neg_pen, 4)
    return round(0.60 * s_delta + 0.25 * s_resid + 0.15 * s_pos - neg_pen + idf_bonus, 4)


def rank_edges_for_context(
    conn: sqlite3.Connection,
    base_ref: str,
    q_delta: np.ndarray | None,
    q_stems: set[str],
    idf_map: dict[str, float],
    *,
    edge_kinds: tuple[str, ...] = ("expounds_primary",),
    top_k: int = 12,
) -> list[dict[str, Any]]:
    """Fetch and rank outgoing graph edges for `base_ref` against the current context."""
    allowed_kinds = set(edge_kinds)
    rows = conn.execute(
        """
        SELECT e.base_ref, e.related_ref, e.edge_kind, e.residual_vec, e.delta_vec,
               e.angle_id, e.angle_label_he, e.angle_stems_json,
               e.pos_proto_vec, e.neg_proto_vec, e.pos_count, e.neg_count, e.evidence_count,
               n.display_ref_he, n.category, n.chronology_tier, n.stream, n.court, n.era_year
        FROM citation_graph_edges e
        LEFT JOIN citation_graph_nodes n ON n.ref_key = e.related_ref
        WHERE e.base_ref = ?
        """,
        (base_ref,),
    ).fetchall()
    scored: list[dict[str, Any]] = []
    for r in rows:
        if r[2] not in allowed_kinds:
            continue
        item = {
            "base_ref": r[0],
            "related_ref": r[1],
            "edge_kind": r[2],
            "residual_vec": r[3],
            "delta_vec": r[4],
            "angle_id": r[5] or "",
            "angle_label_he": r[6] or "",
            "angle_stems_json": r[7] or "[]",
            "pos_proto_vec": r[8],
            "neg_proto_vec": r[9],
            "pos_count": int(r[10] or 0),
            "neg_count": int(r[11] or 0),
            "evidence_count": int(r[12] or 1),
            "display_ref_he": r[13] or r[1],
            "category": r[14] or "",
            "chronology_tier": int(r[15] or 6),
            "stream": r[16] or "",
            "court": r[17],
            "era_year": r[18],
        }
        item["context_score"] = score_edge_for_context(item, q_delta, q_stems, idf_map)
        scored.append(item)
    scored.sort(key=lambda it: (-it["context_score"], it["chronology_tier"], it["related_ref"]))
    return scored[: max(1, top_k)]


def record_edge_feedback(
    conn: sqlite3.Connection,
    base_ref: str,
    related_ref: str,
    edge_kind: str,
    q_delta: np.ndarray | list[float] | None,
    *,
    accepted: bool,
) -> bool:
    """Update online `pos_proto_vec` or `neg_proto_vec` without deleting the graph edge."""
    row = conn.execute(
        """
        SELECT pos_proto_vec, neg_proto_vec, pos_count, neg_count
        FROM citation_graph_edges
        WHERE base_ref = ? AND related_ref = ? AND edge_kind = ?
        """,
        (base_ref, related_ref, edge_kind),
    ).fetchone()
    if not row:
        return False
    pos_blob, neg_blob, pos_cnt, neg_cnt = row
    q_norm = normalize_vec(q_delta) if q_delta is not None else None
    if accepted:
        new_cnt = int(pos_cnt or 0) + 1
        new_blob = pos_blob
        if q_norm is not None and q_norm.size > 0:
            prev = decode_f16_vec(pos_blob)
            if prev is None or prev.size != q_norm.size:
                new_blob = encode_f16_vec(q_norm)
            else:
                merged = prev * float(pos_cnt or 0) + q_norm
                new_blob = encode_f16_vec(merged)
        conn.execute(
            """
            UPDATE citation_graph_edges
            SET pos_proto_vec = ?, pos_count = ?, updated_at = ?
            WHERE base_ref = ? AND related_ref = ? AND edge_kind = ?
            """,
            (new_blob, new_cnt, _utc_now(), base_ref, related_ref, edge_kind),
        )
    else:
        new_cnt = int(neg_cnt or 0) + 1
        new_blob = neg_blob
        if q_norm is not None and q_norm.size > 0:
            prev = decode_f16_vec(neg_blob)
            if prev is None or prev.size != q_norm.size:
                new_blob = encode_f16_vec(q_norm)
            else:
                merged = prev * float(neg_cnt or 0) + q_norm
                new_blob = encode_f16_vec(merged)
        conn.execute(
            """
            UPDATE citation_graph_edges
            SET neg_proto_vec = ?, neg_count = ?, updated_at = ?
            WHERE base_ref = ? AND related_ref = ? AND edge_kind = ?
            """,
            (new_blob, new_cnt, _utc_now(), base_ref, related_ref, edge_kind),
        )
    bump_sqlite_corpus_epoch(conn)
    conn.commit()
    return True


_SURFACE_PUNCT_RE = re.compile(r"[^\u05D0-\u05EA\"'״׳\s\-]")
_ANGLE_CLAUSE_SPLIT_RE = re.compile(r"(?:[.?!;:\n]+|\s[–—-]\s)")
_BASE_DANGLING_ANGLE_TAIL_STEMS: frozenset[str] = frozenset(
    {
        "של",
        "על",
        "אל",
        "מן",
        "עם",
        "עד",
        "בין",
        "את",
        "כי",
        "אשר",
        "לא",
        "אין",
        "או",
        "גם",
        "אך",
        "רק",
        "אבל",
        "לפי",
        "מפני",
        "מתוך",
        "כדי",
        "כמו",
        "אלא",
        "הוא",
        "היא",
        "יש",
        "כן",
        "אף",
        "הנה",
        "הביא",
        "מביא",
        "איתא",
        "נאמר",
        "כתיב",
        "כתב",
        "אמר",
        "קריאת",
        "בייחוד",
        "ביחוד",
        "מצד",
        "בבחינת",
        "מבחינת",
        "לעניין",
        "לענין",
        "בעניין",
        "בענין",
        "כעניין",
        "כענין",
    }
)
_DANGLING_TAIL_CACHE: dict[Path, tuple[int, int, frozenset[str]]] = {}


def _resolve_dangling_angle_tail_stems(learning_path: Path | None = None) -> frozenset[str]:
    eff_path = Path(learning_path) if learning_path is not None else DEFAULT_LEARNING_PATH
    if not eff_path.is_file():
        return _BASE_DANGLING_ANGLE_TAIL_STEMS
    try:
        st = eff_path.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return _BASE_DANGLING_ANGLE_TAIL_STEMS
    cached = _DANGLING_TAIL_CACHE.get(eff_path)
    if cached is not None and cached[:2] == sig:
        return cached[2]
    learned = AdaptiveLearningStore.load(eff_path).get_learned_dangling_angle_tails()
    merged = frozenset(_BASE_DANGLING_ANGLE_TAIL_STEMS | learned)
    _DANGLING_TAIL_CACHE[eff_path] = (sig[0], sig[1], merged)
    return merged


def _has_unbalanced_angle_brackets(text: str) -> bool:
    for open_ch, close_ch in (("[", "]"), ("(", ")")):
        depth = 0
        for ch in text:
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth < 0:
                    return True
        if depth != 0:
            return True
    return False


def _has_dangling_angle_tail(label: str, *, learning_path: Path | None = None) -> bool:
    raw = (label or "").strip()
    if not raw:
        return True
    if raw[-1] in (":", ",", "·", "–", "-", ";"):
        return True
    body = re.sub(r"^כיוון:\s*", "", raw).strip()
    if not body:
        return True
    raw_last = re.split(r"[\s·]+", body)[-1].strip(".,;:?!()[] \t\n")
    if any(q in raw_last for q in ('"', "״", "'", "׳")):
        return False
    last_tok = raw_last.strip("\"'״׳")
    if not last_tok:
        return True
    if len(last_tok) == 1 and "\u05d0" <= last_tok <= "\u05ea":
        return True
    stems = _resolve_dangling_angle_tail_stems(learning_path)
    return matches_with_proclitics(last_tok, stems)


def _is_clean_surface_token(tok: str) -> bool:
    """True when `tok` has natural Hebrew spelling (digits, quoted acronyms, or normal non-folded endings)."""
    w = (tok or "").strip(".,;:?!()[] \t\n")
    if not w:
        return False
    if w.isdigit():
        return True
    if any(q in w for q in ('"', "״", "'", "׳")):
        return True
    w_letters = w.strip(".,;:?!()[]\"'״׳ \t\n")
    if len(w_letters) < 2:
        return False
    return w_letters[-1] not in ("כ", "מ", "נ", "פ", "צ")


def is_clean_angle_label_he(label: str, *, learning_path: Path | None = None) -> bool:
    """True when an `angle_label_he` is clean, balanced, and does not end mid-clause."""
    raw = (label or "").strip()
    if not raw:
        return False
    if _has_unbalanced_angle_brackets(raw):
        return False
    if re.fullmatch(r"כיוון\s+\d+", raw):
        return True
    body = re.sub(r"^כיוון:\s*", "", raw).strip()
    toks = [t for t in re.split(r"[\s·]+", body) if t.strip(".,;:?!()[]\"'״׳")]
    if not toks:
        return False
    if not all(_is_clean_surface_token(t) for t in toks):
        return False
    return not _has_dangling_angle_tail(body, learning_path=learning_path)


def clean_complete_angle_phrase(
    text: str,
    max_chars: int = 92,
    *,
    learning_path: Path | None = None,
) -> str:
    """Normalize a candidate interpretive-angle label into a complete phrase without `'כיוון: '` prefix."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    cleaned = re.sub(r"^כיוון:\s*", "", cleaned).strip()
    cleaned = re.sub(r"^כיוון\s+(?!\d+$)", "", cleaned).strip()
    if not cleaned:
        return ""
    # Pick the first substantive clause bounded by natural punctuation
    clauses = [c.strip(" ,;:") for c in _ANGLE_CLAUSE_SPLIT_RE.split(cleaned) if c.strip(" ,;:")]
    chosen = next((c for c in clauses if len(c) >= 10), clauses[0] if clauses else cleaned)
    if len(chosen) > max_chars:
        # Prefer comma boundary before falling back to word-boundary trim
        comma_parts = [cp.strip() for cp in chosen.split(",") if cp.strip()]
        if comma_parts and 10 <= len(comma_parts[0]) <= max_chars:
            chosen = comma_parts[0]
        else:
            chosen = trim_word_boundary(chosen, max_chars).rstrip(".,;:–—-· ")
    dangling = _resolve_dangling_angle_tail_stems(learning_path)
    words = [w.strip(".,;:?!–—-·") for w in chosen.split() if w.strip(".,;:?!–—-·")]
    _divine_tokens = frozenset({"ה'", "ה׳", "ד'", "ד׳", "לה'", "לה׳", "בה'", "בה׳", "מה'", "מה׳", "וה'", "וה׳"})
    while len(words) >= 2:
        raw_last = words[-1].strip(".,;:?!()[]")
        if raw_last in _divine_tokens:
            words[-1] = raw_last.replace("'", "׳")
            break
        last = raw_last.strip("\"'״׳")
        if not last or (len(last) == 1 and "\u05d0" <= last <= "\u05ea") or matches_with_proclitics(last, dangling):
            words.pop()
            continue
        break
    if len(words) < 2 or not all(_is_clean_surface_token(w) for w in words):
        return ""
    candidate = " ".join(words)
    if not is_clean_angle_label_he(candidate, learning_path=learning_path):
        return ""
    return candidate


_DIVINE_CONSTRUCT_TAILS = frozenset(
    {"יראת", "ברכת", "עבודת", "אהבת", "דבר", "שם", "תורת", "מצות", "בית", "כבוד", "רצון", "אור", "קדושה"}
)


def heal_truncated_divine_name_angle(label_he: str, context_he: str) -> str:
    """Restore trailing `' ה׳'` when an earlier pass stripped `'ה׳'` after a construct noun attested with `'ה׳'` in `context_he`."""
    lbl = (label_he or "").strip()
    if not lbl or not context_he:
        return lbl
    toks = lbl.split()
    if len(toks) >= 2 and toks[-1] in _DIVINE_CONSTRUCT_TAILS:
        tail_w = toks[-1]
        if f"{tail_w} ה'" in context_he or f"{tail_w} ה׳" in context_he or f"{tail_w} ד'" in context_he:
            return f"{lbl} ה׳"
    return lbl


def is_angle_label_grounded_in_maamar(
    label_he: str,
    maamar_text: str,
    *,
    citation_context_he: str = "",
    learning_path: Path | None = None,
    preloaded_ubiquitous_stems: frozenset[str] | None = None,
) -> bool:
    """True when `label_he` is substantively grounded in `maamar_text` beyond corpus-ubiquitous stems."""
    lbl_body = re.sub(r"^כיוון:\s*", "", (label_he or "").strip())
    if not lbl_body or re.fullmatch(r"כיוון\s+\d+", lbl_body):
        return False
    m_stems = set(content_stems(strip_diacritics(maamar_text or "")))
    if not m_stems:
        return False
    raw_lbl_stems = list(dict.fromkeys(st for st in content_stems(strip_diacritics(lbl_body)) if len(st) >= 3))
    if not raw_lbl_stems:
        return False
    from .adaptive_patterns import load_effective_pattern_set_from_disk

    ubiq = (
        preloaded_ubiquitous_stems
        if preloaded_ubiquitous_stems is not None
        else load_effective_pattern_set_from_disk("ubiquitous_angle_stems_he", learning_path=learning_path)
    )
    distinctive = [st for st in raw_lbl_stems if st not in ubiq]
    if not distinctive:
        return False
    matched_distinctive = [st for st in distinctive if st in m_stems]
    req = 1 if len(distinctive) == 1 else min(2, len(distinctive))
    if len(matched_distinctive) < req:
        return False
    if len(distinctive) >= 3 and len(matched_distinctive) / len(distinctive) < 0.5:
        return False
    # Guard against cross-maamar leaked proper nouns / Moadim across all 68 sections via adaptive pattern registry
    prop_seeds = load_effective_pattern_set_from_disk("proper_entity_and_moed_stems_he", learning_path=learning_path)
    prop_stems = frozenset(st_p for w_p in prop_seeds for st_p in content_stems(w_p))
    for st in raw_lbl_stems:
        if st in prop_stems and st not in m_stems:
            return False
    if citation_context_he:
        ctx_stems = set(content_stems(strip_diacritics(citation_context_he)))
        if ctx_stems and not any(st in ctx_stems for st in distinctive):
            return False
    return True


def _build_natural_angle_label(
    members: list[tuple[str, str]],
    top_stems: list[str],
    surface_phrases_by_rel: Mapping[str, str] | None,
    *,
    fallback_idx: int,
    learning_path: Path | None = None,
) -> str:
    """Build a natural Hebrew interpretive-angle label (never `'כיוון: '` prefix or folded stems)."""
    sm_phrases: list[str] = []
    ext_phrases: list[str] = []
    if surface_phrases_by_rel:
        for rel_ref, ekind in members:
            raw_p = re.sub(r"\s+", " ", str(surface_phrases_by_rel.get(rel_ref) or "").strip())
            if not raw_p:
                continue
            if ekind == "sm_expounds_primary":
                sm_phrases.append(raw_p)
            else:
                ext_phrases.append(raw_p)

    # 1. Map folded `top_stems` back to the most common clean surface words from cluster phrases
    surface_by_stem: dict[str, Counter[str]] = defaultdict(Counter)
    for phrase in sm_phrases + ext_phrases:
        cleaned_p = _SURFACE_PUNCT_RE.sub(" ", phrase)
        for raw_w in cleaned_p.split():
            w = raw_w.strip(".,;:?!()[] \t\n-'\"׳״")
            if len(w) < 2 or w in STOPWORDS_HE or not _is_clean_surface_token(w):
                continue
            for st in content_stems(w):
                surface_by_stem[st][w] += 1

    # 2. Prefer a complete, clean phrase from the cluster's Shem MiShmuel segments
    if sm_phrases:
        top_set = set(top_stems)

        def _phrase_rank(p: str) -> tuple[int, int, int, str]:
            p_stems = set(content_stems(p))
            overlap = len(p_stems & top_set)
            within_cap = 1 if len(p) <= 92 else 0
            return (-within_cap, -overlap, len(p), p)

        for cand_p in sorted(sm_phrases, key=_phrase_rank):
            clean_lbl = clean_complete_angle_phrase(cand_p, max_chars=92, learning_path=learning_path)
            if clean_lbl:
                return clean_lbl

    # 3. Fallback: join natural surface words recovered for top_stems (preserving ם/ן/ף/ך/ץ and prefixes)
    picked_words: list[str] = []
    seen_w: set[str] = set()
    for st in top_stems:
        cnt = surface_by_stem.get(st)
        if cnt:
            surf = cnt.most_common(1)[0][0]
            if surf not in seen_w and _is_clean_surface_token(surf):
                picked_words.append(surf)
                seen_w.add(surf)
                if len(picked_words) >= 3:
                    break
    if picked_words:
        joined = " · ".join(picked_words)
        if is_clean_angle_label_he(joined, learning_path=learning_path):
            return joined

    clean_stems = [st for st in top_stems if _is_clean_surface_token(st)][:3]
    if len(clean_stems) >= 2:
        joined = " · ".join(clean_stems)
        if is_clean_angle_label_he(joined, learning_path=learning_path):
            return joined
    return f"כיוון {fallback_idx}"


def cluster_angles_for_base_ref(
    conn: sqlite3.Connection,
    base_ref: str,
    *,
    sim_threshold: float = 0.72,
    surface_phrases_by_rel: Mapping[str, str] | None = None,
    learning_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Cluster *Shem MiShmuel* & external edges on `base_ref` into shared interpretive angles."""
    rows = conn.execute(
        """
        SELECT related_ref, edge_kind, delta_vec, residual_vec, angle_stems_json
        FROM citation_graph_edges
        WHERE base_ref = ? AND edge_kind IN ('sm_expounds_primary', 'expounds_primary')
        ORDER BY CASE WHEN edge_kind = 'sm_expounds_primary' THEN 0 ELSE 1 END, related_ref
        """,
        (base_ref,),
    ).fetchall()
    if not rows:
        return []

    clusters: list[dict[str, Any]] = []
    for rel_ref, ekind, del_blob, res_blob, stems_json in rows:
        vec = decode_f16_vec(del_blob)
        if vec is None:
            vec = decode_f16_vec(res_blob)
        try:
            stems = [str(s) for s in json.loads(stems_json or "[]") if s]
        except json.JSONDecodeError:
            stems = []
        stem_set = set(stems)

        best_idx = -1
        best_sim = -1.0
        for idx, cl in enumerate(clusters):
            c_vec = cl["centroid"]
            if vec is not None and c_vec is not None and vec.size == c_vec.size:
                sim = _cos(vec, c_vec)
            else:
                c_stems = cl["stem_set"]
                union = len(stem_set | c_stems)
                sim = (len(stem_set & c_stems) / union) if union else 0.0
            if sim >= sim_threshold and sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx < 0:
            clusters.append(
                {
                    "members": [(rel_ref, ekind)],
                    "vec_sum": vec.copy() if vec is not None else None,
                    "vec_cnt": 1 if vec is not None else 0,
                    "centroid": vec,
                    "stem_counts": Counter(stems),
                    "stem_set": set(stems),
                }
            )
        else:
            cl = clusters[best_idx]
            cl["members"].append((rel_ref, ekind))
            if vec is not None:
                if cl["vec_sum"] is None:
                    cl["vec_sum"] = vec.copy()
                    cl["vec_cnt"] = 1
                else:
                    cl["vec_sum"] = cl["vec_sum"] + vec
                    cl["vec_cnt"] += 1
                cl["centroid"] = normalize_vec(cl["vec_sum"] / float(cl["vec_cnt"]))
            cl["stem_counts"].update(stems)
            cl["stem_set"].update(stems)

    conn.execute("DELETE FROM citation_angle_clusters WHERE base_ref = ?", (base_ref,))
    out: list[dict[str, Any]] = []
    for idx, cl in enumerate(clusters, 1):
        top_stems = [st for st, _ in cl["stem_counts"].most_common(4)]
        sig_key = f"{base_ref}|{'|'.join(sorted(top_stems[:3]))}|{idx}"
        angle_id = "ang-" + hashlib.sha1(sig_key.encode("utf-8")).hexdigest()[:8]
        label_he = _build_natural_angle_label(
            cl["members"],
            top_stems,
            surface_phrases_by_rel,
            fallback_idx=idx,
            learning_path=learning_path,
        )
        sm_refs = [r for r, k in cl["members"] if k == "sm_expounds_primary"]
        ext_refs = [r for r, k in cl["members"] if k == "expounds_primary"]
        cent_blob = encode_f16_vec(cl["centroid"])

        conn.execute(
            """
            INSERT OR REPLACE INTO citation_angle_clusters
                (base_ref, angle_id, label_he, centroid_vec, top_stems_json, sm_count, ext_count)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                base_ref,
                angle_id,
                label_he,
                cent_blob,
                json.dumps(top_stems, ensure_ascii=False),
                len(sm_refs),
                len(ext_refs),
            ),
        )
        for rel_ref, ekind in cl["members"]:
            conn.execute(
                """
                UPDATE citation_graph_edges
                SET angle_id = ?, angle_label_he = ?, updated_at = ?
                WHERE base_ref = ? AND related_ref = ? AND edge_kind = ?
                """,
                (angle_id, label_he, _utc_now(), base_ref, rel_ref, ekind),
            )
        out.append(
            {
                "angle_id": angle_id,
                "label_he": label_he,
                "top_stems": top_stems,
                "sm_refs": sm_refs,
                "ext_refs": ext_refs,
            }
        )
    bump_sqlite_corpus_epoch(conn)
    conn.commit()
    return out


def get_angle_groups_for_base_ref(conn: sqlite3.Connection, base_ref: str) -> list[dict[str, Any]]:
    """Return clustered interpretive angle groups (with both *Shem MiShmuel* & external refs) for `base_ref`."""
    clusters = conn.execute(
        """
        SELECT angle_id, label_he, top_stems_json, sm_count, ext_count
        FROM citation_angle_clusters
        WHERE base_ref = ?
        ORDER BY (sm_count + ext_count) DESC, angle_id
        """,
        (base_ref,),
    ).fetchall()
    edges = conn.execute(
        """
        SELECT e.related_ref, e.edge_kind, e.angle_id, n.display_ref_he, n.category, n.stream, n.court, n.era_year
        FROM citation_graph_edges e
        LEFT JOIN citation_graph_nodes n ON n.ref_key = e.related_ref
        WHERE e.base_ref = ? AND e.edge_kind IN ('sm_expounds_primary', 'expounds_primary')
        ORDER BY e.edge_kind, e.related_ref
        """,
        (base_ref,),
    ).fetchall()
    by_angle: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rel_ref, ekind, aid, disp_he, cat, stream, court, era_yr in edges:
        by_angle[str(aid or "")].append(
            {
                "ref": rel_ref,
                "edge_kind": ekind,
                "display_ref_he": disp_he or rel_ref,
                "category": cat or "",
                "stream": stream or "",
                "court": court,
                "era_year": era_yr,
            }
        )
    out: list[dict[str, Any]] = []
    for aid, lbl, stems_j, sm_c, ext_c in clusters:
        try:
            stems = json.loads(stems_j or "[]")
        except json.JSONDecodeError:
            stems = []
        members = by_angle.get(aid, [])
        out.append(
            {
                "angle_id": aid,
                "label_he": lbl,
                "top_stems": stems,
                "sm_count": int(sm_c),
                "ext_count": int(ext_c),
                "sm_members": [m for m in members if m["edge_kind"] == "sm_expounds_primary"],
                "ext_members": [m for m in members if m["edge_kind"] == "expounds_primary"],
            }
        )
    return out


def _phrase_sig(phrase_text: str) -> str:
    stems = content_stems(phrase_text)
    if len(set(stems)) < MIN_BRIDGE_CONTENT_STEMS:
        return ""
    return " ".join(stems[:12])


def prune_weak_paraphrase_bridges(conn: sqlite3.Connection) -> int:
    """Remove persisted paraphrase bridges with fewer than `MIN_BRIDGE_CONTENT_STEMS` unique stems."""
    rows = conn.execute("SELECT phrase_sig, sample_phrase_he FROM paraphrase_bridges").fetchall()
    bad_sigs = [
        str(sig)
        for sig, sample in rows
        if len(set(str(sig or "").split())) < MIN_BRIDGE_CONTENT_STEMS or not _phrase_sig(str(sample or ""))
    ]
    if not bad_sigs:
        return 0
    conn.executemany("DELETE FROM paraphrase_bridges WHERE phrase_sig = ?", [(s,) for s in bad_sigs])
    bump_sqlite_corpus_epoch(conn)
    conn.commit()
    return len(bad_sigs)


def upsert_paraphrase_bridge(
    conn: sqlite3.Connection,
    *,
    phrase_text: str,
    canonical_ref: str,
    alt_refs: list[str] | tuple[str, ...] = (),
    confidence: float = 0.9,
    source_origin: str = "genealogy",
) -> str:
    """Persist a verified Rabbinic paraphrase -> classical primary source bridge."""
    sig = _phrase_sig(phrase_text)
    if not sig or not canonical_ref:
        return ""
    alts_json = json.dumps(
        list(dict.fromkeys(str(r) for r in alt_refs if r and r != canonical_ref)), ensure_ascii=False
    )
    conn.execute(
        """
        INSERT INTO paraphrase_bridges
            (phrase_sig, sample_phrase_he, canonical_ref, alt_refs_json, evidence_count, confidence, source_origin, updated_at)
        VALUES (?, ?, ?, ?, 1, ?, ?, ?)
        ON CONFLICT(phrase_sig) DO UPDATE SET
            canonical_ref = excluded.canonical_ref,
            alt_refs_json = CASE WHEN excluded.alt_refs_json != '[]' THEN excluded.alt_refs_json ELSE paraphrase_bridges.alt_refs_json END,
            evidence_count = paraphrase_bridges.evidence_count + 1,
            confidence = MAX(paraphrase_bridges.confidence, excluded.confidence),
            updated_at = excluded.updated_at
        """,
        (
            sig,
            trim_word_boundary(phrase_text or "", 180),
            canonical_ref,
            alts_json,
            float(confidence),
            source_origin,
            _utc_now(),
        ),
    )
    bump_sqlite_corpus_epoch(conn)
    conn.commit()
    return sig


def lookup_paraphrase_bridge(conn: sqlite3.Connection, phrase_text: str) -> dict[str, Any] | None:
    """Look up a previously resolved classical primary source for a Rabbinic paraphrase."""
    sig = _phrase_sig(phrase_text)
    if not sig:
        return None
    row = conn.execute(
        """
        SELECT phrase_sig, sample_phrase_he, canonical_ref, alt_refs_json, evidence_count, confidence, source_origin
        FROM paraphrase_bridges
        WHERE phrase_sig = ?
        """,
        (sig,),
    ).fetchone()
    if not row:
        return None
    try:
        alts = json.loads(row[3] or "[]")
    except json.JSONDecodeError:
        alts = []
    return {
        "phrase_sig": row[0],
        "sample_phrase_he": row[1],
        "canonical_ref": row[2],
        "alt_refs": alts,
        "evidence_count": int(row[4] or 1),
        "confidence": float(row[5] or 0.9),
        "source_origin": row[6] or "",
        "graph_epoch": get_sqlite_corpus_epoch(conn),
    }
