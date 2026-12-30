#!/usr/bin/env python3
"""3-Stage Citation Expounder & Angle-Clustering Pipeline (`local_db/citation_graph.sqlite`).

Pipeline Stages (token-efficient & Canary-gated):
  - `--stage0`: Build/refresh `citation_graph.sqlite` nodes & edges for all primary
    citations and *Shem MiShmuel* segments in scope, reuse precomputed embeddings in
    `sefaria.sqlite` (when present) or deterministic stem-projection vectors, compute
    Gram-Schmidt orthogonalized `delta_vec` + quote-masked `residual_vec`, and cluster
    *Shem MiShmuel* + external expounders by interpretive angle (`angle_id`/`angle_label_he`).
  - `--prepare-s1` / `--merge-s1`: Pack `flash` triage batches (`<= 42 KB`) and merge
    `ExpounderStage1Verdict` outputs (`es1verdict_*.json`).
  - `--prepare-s2` / `--merge-s2`: Pack Canary-seeded blind Stage 2 batches (`<= 42 KB`)
    for `inherit` verification (`es2verdict_*.json`), enforce `enforce_canary_gate`,
    update `pos_proto_vec`/`neg_proto_vec`, attach tiered `expounding_sources[]`
    (max 3 per citation), and stamp updated `angle_id`/`angle_label_he` on shards.
"""

from __future__ import annotations

import argparse
import atexit
from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
import hashlib
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr
from smlib import citation_graph as cg
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    get_cached_learning_store,
    resolve_learning_path,
)
from smlib.batching import pack_batches
from smlib.blind import enforce_canary_gate, gate, inject_canary_decoys, load_verdicts_map
from smlib.chronology import TIER_EARLY_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
from smlib.hebrew_norm import expand_search_abbreviations, fold_final_letters, norm_search_text, strip_proclitics
from smlib.hebrew_text import strip_diacritics, trim_word_boundary
from smlib.io import (
    atomic_write_json,
    bump_sqlite_corpus_epoch,
    ensure_utf8_stdio,
    fast_loads,
    open_sqlite,
    sqlite_corpus_write_tx,
)
from smlib.logging_utils import get_logger
from smlib.parallel import resolve_sqlite_file_path, resolve_worker_count, run_process_map
from smlib.schemas import (
    ExpounderFeedback,
    ExpounderStage1Verdict,
    ExpounderStage2Verdict,
    JsonObject,
    SpanEdgeFeedback,
    resolve_run_scope,
)

DATA_DIR = ROOT / "data"
MAAMARIM_DIR = DATA_DIR / "maamarim"
DEFAULT_DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

log = get_logger("citation_expounder_pipeline")

_MAX_BATCH_BYTES = 42_000
_VEC_DIM = 64


def text_to_feature_vec(text: str, *, dim: int = _VEC_DIM) -> np.ndarray:
    """Deterministic unit-normalized hashed bag-of-stems vector (`float32[dim]`) for fast CPU graph ops."""
    vec = np.zeros(dim, dtype=np.float32)
    cleaned = norm_search_text(expand_search_abbreviations(text or ""))
    tokens = [
        fold_final_letters(strip_proclitics(tok, max_strip=1, min_stem_len=2))
        for tok in cleaned.split()
        if len(tok) >= 2
    ]
    if not tokens:
        vec[0] = 1.0
        return vec
    for idx, tok in enumerate(tokens):
        h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=4).digest(), "little")
        vec[h % dim] += 1.0
        if idx + 1 < len(tokens):
            bh = int.from_bytes(hashlib.blake2b(f"{tok}_{tokens[idx + 1]}".encode(), digest_size=4).digest(), "little")
            vec[bh % dim] += 1.5
    return cg.normalize_vec(vec)


def _load_existing_embedding(
    sqlite_cur: sqlite3.Cursor,
    ref_key: str,
    fallback_text: str,
    *,
    fast_key_col: str = "",
    passage_key_col: str = "",
) -> np.ndarray:
    """Reuse precomputed `sefaria.sqlite` embedding if available and compatible, else hashed stem vector."""
    for tbl, col in (
        ("citation_embeddings_fast", fast_key_col),
        ("passage_embeddings", passage_key_col),
    ):
        if not col:
            continue
        row = sqlite_cur.execute(f"SELECT vec FROM {tbl} WHERE {col}=? LIMIT 1", (ref_key,)).fetchone()
        if row and row[0]:
            arr = np.frombuffer(row[0], dtype=np.float16).astype(np.float32)
            if arr.size == _VEC_DIM:
                return cg.normalize_vec(arr)
            if arr.size > _VEC_DIM:
                folded = arr[: (arr.size // _VEC_DIM) * _VEC_DIM].reshape(-1, _VEC_DIM).mean(axis=0)
                return cg.normalize_vec(folded)
    return text_to_feature_vec(fallback_text, dim=_VEC_DIM)


def _build_commentary_index(
    sqlite_cur: sqlite3.Cursor,
    *,
    has_word_count: bool,
) -> dict[str, list[str]]:
    """Pre-index `<Commentary> on <TargetRef>` rows in one sequential scan instead of O(N*M) LIKE scans."""
    wc_sql = " AND word_count <= 2500" if has_word_count else ""
    rows = sqlite_cur.execute(f"SELECT sefaria_ref FROM segments WHERE sefaria_ref LIKE '% on %'{wc_sql}").fetchall()
    idx: dict[str, list[str]] = defaultdict(list)
    for (sref_raw,) in rows:
        sref = str(sref_raw or "").strip()
        if " on " not in sref:
            continue
        rhs = sref.split(" on ", 1)[1].strip()
        if not rhs:
            continue
        keys = [rhs]
        if rhs.startswith("Torah, "):
            keys.append(rhs[len("Torah, ") :].strip())
        for k_base in list(keys):
            k_no_dibbur = re.sub(r":\d+$", "", k_base).strip()
            if k_no_dibbur and k_no_dibbur not in keys:
                keys.append(k_no_dibbur)
        for k in keys:
            bucket = idx[k]
            if len(bucket) < 16:
                bucket.append(sref)
    return dict(idx)


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_BOLD_DH_RE = re.compile(r"^\s*(?:<b>|<strong>)\s*([^<]{2,120}?)\s*(?:</b>|</strong>)", re.IGNORECASE)
_DH_SEP_RE = re.compile(r"(?:\.|—|–|\s-\s|פירוש|כלומר|ר\"ל|ר״ל)")
_LEADING_DH_PREFIX_RE = re.compile(r"^\s*(?:ד\"ה|ד״ה|בפסוק|פסוק|וכתוב)\s+")


def extract_commentary_dh_lemma(commentary_he: str) -> str:
    """Extract the leading `ד\"ה` lemma (`<= 8` words) from a classical commentary segment."""
    raw = commentary_he or ""
    m_bold = _BOLD_DH_RE.match(raw)
    if m_bold:
        cand = strip_diacritics(m_bold.group(1)).strip(" .,;:?!\"'״׳–—-")
        words = cand.split()
        if 1 <= len(words) <= 8:
            return " ".join(words)
    plain = strip_diacritics(_HTML_TAG_RE.sub(" ", raw)).strip()
    plain = _LEADING_DH_PREFIX_RE.sub("", plain)
    head = _DH_SEP_RE.split(plain, maxsplit=1)[0].strip(" .,;:?!\"'״׳–—-")
    words = head.split()
    if 1 <= len(words) <= 8:
        return " ".join(words)
    return ""


def _stems_set(text: str) -> set[str]:
    return set(cg.content_stems(strip_diacritics(_HTML_TAG_RE.sub(" ", text or ""))))


def commentary_matches_quoted_clause(
    commentary_he: str,
    anchor_exact: str,
    quote_spans_texts: Sequence[str],
    base_excerpt: str,
) -> bool:
    """Verify a commentary on a long verse (`>= 8` words) matches the quoted clause, not the unquoted half."""
    base_plain = strip_diacritics(_HTML_TAG_RE.sub(" ", base_excerpt or ""))
    if len(base_plain.split()) < 8:
        return True
    quoted_combined = " ".join(t for t in quote_spans_texts if t) or anchor_exact
    q_stems = _stems_set(quoted_combined)
    if not q_stems:
        return True
    lemma = extract_commentary_dh_lemma(commentary_he)
    if lemma:
        l_stems = _stems_set(lemma)
        if l_stems:
            if l_stems & q_stems:
                return True
            base_stems = _stems_set(base_plain)
            unquoted_stems = base_stems - q_stems
            if unquoted_stems and (l_stems & unquoted_stems):
                return False
    body_stems = _stems_set(commentary_he)
    return bool(body_stems & q_stems)


def _shingle3_set(text: str) -> set[tuple[str, str, str]]:
    stems = cg.content_stems(strip_diacritics(_HTML_TAG_RE.sub(" ", text or "")))
    if len(stems) < 3:
        return set()
    return {(stems[i], stems[i + 1], stems[i + 2]) for i in range(len(stems) - 2)}


def _shingle_jaccard(a: set[tuple[str, str, str]], b: set[tuple[str, str, str]]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def deduplicate_maamar_expounders(
    doc: dict[str, Any],
    *,
    learning_path: Path | None = None,
) -> bool:
    """Deduplicate expounders within/across compartments (`parallels`, same-seg `citations`, learned rejections) & normalize refs."""
    cits = doc.get("citations") or []
    if not cits:
        return False
    from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, get_cached_learning_store
    from smlib.hebrew_text import strip_raw_chunk_suffix
    from smlib.year_refs import has_hebrew_year, is_year_indexed_ref

    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    lrn_exp = get_cached_learning_store(eff_lp) if eff_lp.exists() else None
    changed = False
    par_refs = {
        str(p.get("sefaria_ref") or "").strip()
        for p in (doc.get("parallels") or [])
        if isinstance(p, dict) and str(p.get("sefaria_ref") or "").strip()
    }
    cit_refs_by_seg: dict[int, set[str]] = defaultdict(set)
    for c_seg in cits:
        sr_seg = str(c_seg.get("sefaria_ref") or "").strip()
        if sr_seg:
            cit_refs_by_seg[int(c_seg.get("seg_index") or 0)].add(sr_seg)
    # Track best owner citation for each `(base_ref, expounder_ref)` across the maamar
    owner_by_pair: dict[tuple[str, str], tuple[int, int, str]] = {}
    for cit in cits:
        base_ref = str(cit.get("sefaria_ref") or "").strip()
        cid = str(cit.get("citation_id") or "")
        exps = cit.get("expounding_sources") or []
        if not exps or not base_ref:
            continue
        anc_stems = _stems_set(str((cit.get("source_anchor") or {}).get("exact_text") or ""))
        for exp in exps:
            e_ref = str(exp.get("sefaria_ref") or "").strip()
            if not e_ref:
                continue
            e_stems = _stems_set(str(exp.get("excerpt_he") or "") + " " + str(exp.get("one_line_note_he") or ""))
            ov = len(anc_stems & e_stems)
            rel_rank = 0 if exp.get("relationship_tier") == "primary_expounder" else 1
            cand_key = (rel_rank, -ov, cid)
            pair = (base_ref, e_ref)
            if pair not in owner_by_pair or cand_key < owner_by_pair[pair]:
                owner_by_pair[pair] = cand_key

    seen_exp_by_seg: dict[int, set[str]] = defaultdict(set)
    _DISAGREE_MARKERS = ("חולק", "בניגוד", "אולם", "אך", "דוחה", "מקשה", "לעומת", "הפך", "שלא כ", "ולא כ", "ולא סבירא")
    for cit in cits:
        exps = cit.get("expounding_sources")
        if not isinstance(exps, list) or not exps:
            continue
        base_ref = str(cit.get("sefaria_ref") or "").strip()
        cid = str(cit.get("citation_id") or "")
        kept: list[dict[str, Any]] = []
        kept_shingles: list[tuple[int, set[tuple[str, str, str]]]] = []
        seg_i = int(cit.get("seg_index") or 0)
        seen_on_cit: set[str] = set()
        for exp in exps:
            e_ref = str(exp.get("sefaria_ref") or "").strip()
            if e_ref and not e_ref.startswith("External:"):
                if (
                    e_ref == base_ref
                    or e_ref in seen_on_cit
                    or e_ref in par_refs
                    or (e_ref in cit_refs_by_seg.get(seg_i, set()) and e_ref != base_ref)
                    or e_ref in seen_exp_by_seg[seg_i]
                    or (lrn_exp is not None and base_ref and lrn_exp.is_rejected_expounder(base_ref, e_ref))
                ):
                    changed = True
                    continue
                seen_on_cit.add(e_ref)
            if exp.get("stance") == "disagrees":
                _exp_notes = " ".join(
                    str(exp.get(_nk) or "")
                    for _nk in ("one_line_note_he", "relation_note_he", "relationship_note_he", "summary_he")
                )
                if not any(_dm in _exp_notes for _dm in _DISAGREE_MARKERS):
                    exp["stance"] = "expands"
                    changed = True
            old_edisp = str(exp.get("display_he") or "").strip()
            new_edisp = strip_raw_chunk_suffix(old_edisp) if old_edisp else ""
            if e_ref and is_year_indexed_ref(e_ref) and not has_hebrew_year(new_edisp):
                try:
                    new_edisp = hrr.resolve_hebrew_ref(e_ref, new_edisp)
                except ValueError:
                    pass
            if new_edisp and new_edisp != old_edisp:
                exp["display_he"] = new_edisp
                changed = True
            pair = (base_ref, e_ref)
            if base_ref and e_ref and owner_by_pair.get(pair, (0, 0, cid))[2] != cid:
                changed = True
                continue
            e_tier, _ = classify_witness_chronology(e_ref, "")
            e_sh = _shingle3_set(str(exp.get("excerpt_he") or ""))
            dup_idx = next(
                (i for i, (_kt, ksh) in enumerate(kept_shingles) if e_sh and _shingle_jaccard(e_sh, ksh) >= 0.75),
                -1,
            )
            if dup_idx >= 0:
                changed = True
                if e_tier < kept_shingles[dup_idx][0]:
                    kept[dup_idx] = exp
                    kept_shingles[dup_idx] = (e_tier, e_sh)
                continue
            kept.append(exp)
            kept_shingles.append((e_tier, e_sh))
            if e_ref and not e_ref.startswith("External:"):
                seen_exp_by_seg[seg_i].add(e_ref)
        if len(kept) != len(exps):
            changed = True
        if kept:
            cit["expounding_sources"] = kept
        else:
            cit.pop("expounding_sources", None)
    return changed


def _find_candidate_expounders_for_citation(
    sqlite_cur: sqlite3.Cursor,
    graph_conn: sqlite3.Connection,
    *,
    base_ref: str,
    seg_raw: str,
    anchor_exact: str,
    existing_cands: set[str],
    has_links_table: bool,
    has_cocit_table: bool,
    commentary_index: dict[str, list[str]],
    quote_spans_texts: Sequence[str] = (),
    base_excerpt: str = "",
) -> list[tuple[str, str, str, str, str]]:
    """Retrieve classical & Chassidic commentators expounding the same base citation (`<= 8` candidates)."""
    seen: set[str] = set(existing_cands) | {base_ref}
    out: list[tuple[str, str, str, str, str]] = []

    def _add_row(row: tuple[Any, ...], origin_kind: str) -> None:
        sref = str(row[0] or "").strip()
        if not sref or sref in seen:
            return
        if sref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(sref):
            return
        tier, era_yr = classify_witness_chronology(sref, str(row[2] or ""))
        if era_yr is not None and era_yr > 1926:
            return
        if tier < TIER_RISHONIM:
            # Skip citing a bare Tanach verse as an expounder of another primary text unless secondary commentary
            cat_c = str(row[2] or "")
            if cat_c in ("tanach", "bavli", "yerushalmi", "mishnah_tosefta"):
                return
        he_txt = str(row[3] or "").strip()
        if len(he_txt) < 20:
            return
        if not commentary_matches_quoted_clause(he_txt, anchor_exact, quote_spans_texts, base_excerpt):
            return
        seen.add(sref)
        out.append((sref, str(row[1] or ""), str(row[2] or ""), he_txt, origin_kind))

    # 1. Existing graph edges in citation_graph.sqlite
    for erow in graph_conn.execute(
        "SELECT related_ref, edge_kind FROM citation_graph_edges WHERE base_ref=? LIMIT 12",
        (base_ref,),
    ).fetchall():
        rel_ref = str(erow[0] or "")
        if rel_ref.startswith("sm:") or rel_ref in seen:
            continue
        r_db = sqlite_cur.execute(
            "SELECT sefaria_ref, sefaria_url, category, he_text FROM segments WHERE sefaria_ref=?",
            (rel_ref,),
        ).fetchone()
        if r_db:
            _add_row(r_db, str(erow[1] or "expounds_primary"))

    # 2. Structural Sefaria commentary `<Mefaresh> on <base_ref>:%` (O(1) pre-indexed lookup) + links/cocitations
    for comm_ref in commentary_index.get(base_ref, [])[:10]:
        if comm_ref in seen:
            continue
        cr = sqlite_cur.execute(
            "SELECT sefaria_ref, sefaria_url, category, he_text FROM segments WHERE sefaria_ref=?",
            (comm_ref,),
        ).fetchone()
        if cr:
            _add_row(cr, "expounds_primary")

    if has_links_table:
        try:
            lnk_rows = sqlite_cur.execute(
                """
                SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text
                FROM links l
                JOIN segments s ON s.sefaria_ref = l.target_ref
                WHERE l.source_ref = ? AND s.word_count <= 2500
                LIMIT 12
                """,
                (base_ref,),
            ).fetchall()
            for lr in lnk_rows:
                _add_row(lr, "expounds_primary")
        except sqlite3.Error as exc:
            log.debug("Links scan skipped for %s: %s", base_ref, exc)

    if has_cocit_table:
        try:
            co_rows = sqlite_cur.execute(
                """
                SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text
                FROM cocitations c
                JOIN segments s ON s.sefaria_ref = c.target_ref
                WHERE c.anchor_ref = ? AND s.word_count <= 2500
                LIMIT 10
                """,
                (base_ref,),
            ).fetchall()
            for co in co_rows:
                _add_row(co, "expounds_primary")
        except sqlite3.Error as exc:
            log.debug("Cocitations scan skipped for %s: %s", base_ref, exc)

    # 3. Discourse-context FTS probe using residual surrounding words from Shem MiShmuel
    masked = cg.mask_base_quote_tokens(seg_raw, anchor_exact)
    q_words = [w for w in norm_search_text(expand_search_abbreviations(masked)).split() if len(w) >= 3][:4]
    if len(q_words) >= 2:
        try:
            fts_q = f"NEAR({' '.join(chr(34) + w + chr(34) for w in q_words)}, 10)"
            fts_rows = sqlite_cur.execute(
                """
                SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text
                FROM segments_fts f
                JOIN segments s ON s.rowid = f.rowid
                WHERE f.he_consonants MATCH ? AND s.category != 'shem_mishmuel'
                LIMIT 8
                """,
                (fts_q,),
            ).fetchall()
            for fr in fts_rows:
                _add_row(fr, "expounds_primary")
        except sqlite3.Error:
            pass

    return out[:8]


def _resolve_shard_paths(*, run_dir: Path | None, all_shards: bool, maamarim_dir: Path) -> list[Path]:
    if all_shards:
        return sorted(maamarim_dir.glob("*/*.json"))
    if run_dir is None:
        return []
    return list(resolve_run_scope(run_dir, maamarim_dir).shard_paths)


_EXP_WORKER_STACK: ExitStack | None = None
_EXP_WORKER_SQLITE_CON: sqlite3.Connection | None = None
_EXP_WORKER_GRAPH_CON: sqlite3.Connection | None = None
_EXP_WORKER_META: JsonObject = {}


def _close_expounder_workers() -> None:
    global _EXP_WORKER_SQLITE_CON, _EXP_WORKER_GRAPH_CON, _EXP_WORKER_STACK
    if _EXP_WORKER_STACK is not None:
        try:
            _EXP_WORKER_STACK.close()
        except sqlite3.Error:
            pass
        _EXP_WORKER_STACK = None
    _EXP_WORKER_SQLITE_CON = None
    _EXP_WORKER_GRAPH_CON = None


def _init_expounder_stage0_worker(
    sqlite_path_str: str,
    graph_path_str: str,
    fast_key_col: str,
    passage_key_col: str,
    has_links: bool,
    has_cocit: bool,
    commentary_index: dict[str, list[str]],
) -> None:
    global _EXP_WORKER_SQLITE_CON, _EXP_WORKER_GRAPH_CON, _EXP_WORKER_STACK, _EXP_WORKER_META
    _close_expounder_workers()
    w_stack = ExitStack()
    _EXP_WORKER_SQLITE_CON = w_stack.enter_context(open_sqlite(Path(sqlite_path_str), readonly=True))
    _EXP_WORKER_GRAPH_CON = w_stack.enter_context(open_sqlite(Path(graph_path_str), readonly=True))
    _EXP_WORKER_STACK = w_stack
    _EXP_WORKER_META = {
        "fast_key_col": fast_key_col,
        "passage_key_col": passage_key_col,
        "has_links": has_links,
        "has_cocit": has_cocit,
        "commentary_index": commentary_index,
    }
    atexit.register(_close_expounder_workers)


def _extract_stage0_shard_records(
    sp: Path,
    doc_override: JsonObject | None,
    *,
    sqlite_cur: sqlite3.Cursor,
    graph_conn: sqlite3.Connection,
    fast_key_col: str,
    passage_key_col: str,
    has_links: bool,
    has_cocit: bool,
    commentary_index: dict[str, list[str]],
) -> tuple[
    str,
    JsonObject,
    list[tuple[str, str, str, str, str, int, str, int | None, np.ndarray]],
    list[tuple[str, str, str, np.ndarray, np.ndarray, list[str], str]],
    list[tuple[str, str, bool]],
    list[str],
]:
    doc: JsonObject = doc_override if doc_override is not None else fast_loads(sp.read_text(encoding="utf-8"))
    mid = str(doc.get("maamar_id") or "")
    segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", []) if s.get("seg_index") is not None}

    node_rows: list[tuple[str, str, str, str, str, int, str, int | None, np.ndarray]] = []
    edge_rows: list[tuple[str, str, str, np.ndarray, np.ndarray, list[str], str]] = []
    surface_phrases: list[tuple[str, str, bool]] = []
    base_refs: list[str] = []

    for cit in doc.get("citations") or []:
        sref = str(cit.get("sefaria_ref") or "").strip()
        if not sref or cit.get("source_text_available") is False:
            continue
        si = int(cit.get("seg_index") or 0)
        seg = segs_by_idx.get(si) or {}
        seg_raw = str(seg.get("source_raw") or "")
        step_he = str(seg.get("step_he") or "")
        anchor_ex = str((cit.get("source_anchor") or {}).get("exact_text") or "")
        base_he = str(cit.get("canonical_excerpt_he") or anchor_ex)
        tier, era_yr = classify_witness_chronology(sref, str(cit.get("category") or ""))

        base_vec = _load_existing_embedding(
            sqlite_cur,
            sref,
            base_he,
            fast_key_col=fast_key_col,
            passage_key_col=passage_key_col,
        )
        base_stem_vec = text_to_feature_vec(base_he, dim=_VEC_DIM)
        node_rows.append(
            (
                sref,
                "canonical_source",
                "segments",
                str(cit.get("display_ref_he") or sref),
                str(cit.get("category") or ""),
                tier,
                "",
                era_yr,
                base_vec,
            )
        )
        base_refs.append(sref)

        sm_key = f"sm:{mid}:s{si}"
        if step_he:
            surface_phrases.append((sm_key, step_he, True))
        elif seg_raw:
            surface_phrases.append((sm_key, trim_word_boundary(seg_raw, 120), False))
        sm_context = f"{step_he} {cg.mask_base_quote_tokens(seg_raw, anchor_ex)}".strip()
        sm_vec = text_to_feature_vec(sm_context or seg_raw, dim=_VEC_DIM)
        sm_delta = cg.gram_schmidt_delta(sm_vec, base_stem_vec)
        hdr_he = str((doc.get("title") or {}).get("header_he") or mid)
        node_rows.append(
            (
                sm_key,
                "shem_mishmuel",
                "maamarim",
                hdr_he,
                "acharonim_chassidus",
                TIER_EARLY_ACHARONIM,
                "sochatchov_avnei_nezer",
                1926,
                sm_vec,
            )
        )
        sm_stems = cg.content_stems(step_he or anchor_ex)[:8]
        edge_rows.append((sref, sm_key, "sm_expounds_primary", sm_delta, sm_vec, sm_stems, "stage0"))

        if tier <= TIER_RISHONIM:
            q_texts = [
                base_he[int(sp_i[0]) : int(sp_i[1])]
                for sp_i in (cit.get("quote_spans") or [])
                if isinstance(sp_i, (list, tuple))
                and len(sp_i) >= 2
                and 0 <= int(sp_i[0]) < int(sp_i[1]) <= len(base_he)
            ]
            cands = _find_candidate_expounders_for_citation(
                sqlite_cur,
                graph_conn,
                base_ref=sref,
                seg_raw=seg_raw,
                anchor_exact=anchor_ex,
                existing_cands=set(),
                has_links_table=has_links,
                has_cocit_table=has_cocit,
                commentary_index=commentary_index,
                quote_spans_texts=q_texts,
                base_excerpt=base_he,
            )
            for cand_ref, _curl, cand_cat, cand_he, e_kind in cands:
                c_tier, c_yr = classify_witness_chronology(cand_ref, cand_cat)
                try:
                    c_disp = hrr.resolve_hebrew_ref(cand_ref, cand_ref)
                except (ValueError, sqlite3.Error):
                    c_disp = cand_ref
                c_vec = _load_existing_embedding(
                    sqlite_cur,
                    cand_ref,
                    cand_he,
                    fast_key_col=fast_key_col,
                    passage_key_col=passage_key_col,
                )
                res_txt = cg.mask_base_quote_tokens(cand_he, base_he)
                if res_txt:
                    surface_phrases.append((cand_ref, trim_word_boundary(res_txt, 160), False))
                res_vec = text_to_feature_vec(res_txt, dim=_VEC_DIM)
                d_vec = cg.gram_schmidt_delta(res_vec, base_stem_vec)
                node_rows.append(
                    (
                        cand_ref,
                        "expounder",
                        "segments",
                        c_disp,
                        cand_cat,
                        c_tier,
                        "",
                        c_yr,
                        c_vec,
                    )
                )
                cand_stems = cg.content_stems(res_txt)[:8]
                edge_rows.append(
                    (
                        sref,
                        cand_ref,
                        e_kind if e_kind in cg.VALID_EDGE_KINDS else "expounds_primary",
                        d_vec,
                        res_vec,
                        cand_stems,
                        "stage0",
                    )
                )

    return str(sp), doc, node_rows, edge_rows, surface_phrases, base_refs


def _stage0_shard_worker(
    task: tuple[str, JsonObject | None],
) -> tuple[
    str,
    JsonObject,
    list[tuple[str, str, str, str, str, int, str, int | None, np.ndarray]],
    list[tuple[str, str, str, np.ndarray, np.ndarray, list[str], str]],
    list[tuple[str, str, bool]],
    list[str],
]:
    sp_str, doc_override = task
    if _EXP_WORKER_SQLITE_CON is None or _EXP_WORKER_GRAPH_CON is None:
        raise RuntimeError("Expounder stage0 worker SQLite connections were not initialized")
    m = _EXP_WORKER_META
    return _extract_stage0_shard_records(
        Path(sp_str),
        doc_override,
        sqlite_cur=_EXP_WORKER_SQLITE_CON.cursor(),
        graph_conn=_EXP_WORKER_GRAPH_CON,
        fast_key_col=m["fast_key_col"],
        passage_key_col=m["passage_key_col"],
        has_links=m["has_links"],
        has_cocit=m["has_cocit"],
        commentary_index=m["commentary_index"],
    )


def run_stage0(
    shard_paths: list[Path],
    *,
    sqlite_cur: sqlite3.Cursor,
    graph_conn: sqlite3.Connection,
    write_shards: bool = True,
    learning_path: Path | None = None,
    shard_docs_by_path: Mapping[Path, dict[str, Any]] | None = None,
    max_workers: int | None = None,
) -> dict[str, Any]:
    """Populate `citation_graph.sqlite`, encode delta vectors, and cluster interpretive angles."""
    tbls = {
        str(r[0])
        for r in sqlite_cur.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
    }
    fast_key_col = ""
    if "citation_embeddings_fast" in tbls:
        f_cols = {str(r[1]) for r in sqlite_cur.execute("PRAGMA table_info(citation_embeddings_fast)").fetchall()}
        fast_key_col = "ref_key" if "ref_key" in f_cols else ("sefaria_ref" if "sefaria_ref" in f_cols else "")
    passage_key_col = ""
    if "passage_embeddings" in tbls:
        p_cols = {str(r[1]) for r in sqlite_cur.execute("PRAGMA table_info(passage_embeddings)").fetchall()}
        passage_key_col = "ref_key" if "ref_key" in p_cols else ("passage_id" if "passage_id" in p_cols else "")
    has_links = "links" in tbls
    has_cocit = "cocitations" in tbls
    seg_cols = {str(r[1]) for r in sqlite_cur.execute("PRAGMA table_info(segments)").fetchall()}
    commentary_index = _build_commentary_index(sqlite_cur, has_word_count="word_count" in seg_cols)

    nodes_added = 0
    edges_added = 0
    angles_stamped = 0
    base_refs_touched: set[str] = set()
    surface_phrases_by_rel: dict[str, str] = {}
    loaded_docs: list[tuple[Path, JsonObject]] = []
    changed_paths: list[Path] = []

    sqlite_file = resolve_sqlite_file_path(sqlite_cur.connection)
    graph_file = resolve_sqlite_file_path(graph_conn)
    workers = (
        resolve_worker_count(len(shard_paths), cap=8, min_items=4, max_workers=max_workers)
        if (sqlite_file is not None and graph_file is not None)
        else 1
    )

    if workers > 1 and sqlite_file is not None and graph_file is not None:
        # Ensure any pending graph schema/writes are flushed so read-only workers see a clean snapshot
        graph_conn.commit()
        worker_tasks = [
            (
                str(sp),
                (shard_docs_by_path[sp] if (shard_docs_by_path is not None and sp in shard_docs_by_path) else None),
            )
            for sp in shard_paths
        ]
        extracted_batch = run_process_map(
            _stage0_shard_worker,
            worker_tasks,
            cap=8,
            min_items=4,
            max_workers=workers,
            initializer=_init_expounder_stage0_worker,
            initargs=(
                str(sqlite_file),
                str(graph_file),
                fast_key_col,
                passage_key_col,
                has_links,
                has_cocit,
                commentary_index,
            ),
        )
    else:
        extracted_batch = [
            _extract_stage0_shard_records(
                sp,
                shard_docs_by_path[sp] if (shard_docs_by_path is not None and sp in shard_docs_by_path) else None,
                sqlite_cur=sqlite_cur,
                graph_conn=graph_conn,
                fast_key_col=fast_key_col,
                passage_key_col=passage_key_col,
                has_links=has_links,
                has_cocit=has_cocit,
                commentary_index=commentary_index,
            )
            for sp in shard_paths
        ]

    # Single-writer parent SQLite upsert pass in deterministic shard order
    for sp_str, doc, node_rows, edge_rows, surface_phrases, base_refs in extracted_batch:
        sp = Path(sp_str)
        if shard_docs_by_path is not None and sp in shard_docs_by_path:
            # Preserve caller's in-memory dict reference when provided
            loaded_docs.append((sp, shard_docs_by_path[sp]))
        else:
            loaded_docs.append((sp, doc))
        for key_s, phrase_s, overwrite_s in surface_phrases:
            if overwrite_s:
                surface_phrases_by_rel[key_s] = phrase_s
            else:
                surface_phrases_by_rel.setdefault(key_s, phrase_s)
        base_refs_touched.update(base_refs)
        for ref_key, n_kind, src_tbl, disp_he, cat, c_tier, strm, era_yr, vec in node_rows:
            cg.upsert_graph_node(
                graph_conn,
                ref_key=ref_key,
                node_kind=n_kind,
                source_table=src_tbl,
                display_ref_he=disp_he,
                category=cat,
                chronology_tier=c_tier,
                stream=strm,
                era_year=era_yr,
                base_vec=vec,
            )
            nodes_added += 1
        for base_ref, rel_ref, e_kind, d_vec, r_vec, a_stems, s_orig in edge_rows:
            cg.upsert_graph_edge(
                graph_conn,
                base_ref=base_ref,
                related_ref=rel_ref,
                edge_kind=e_kind,
                delta_vec=d_vec,
                residual_vec=r_vec,
                angle_stems=a_stems,
                source_origin=s_orig,
            )
            edges_added += 1

    # Cluster each unique touched base_ref ONCE across all shards in scope, then stamp angle metadata
    angle_map_by_ref: dict[str, list[dict[str, Any]]] = {}
    for bref in sorted(base_refs_touched):
        cg.cluster_angles_for_base_ref(
            graph_conn,
            bref,
            surface_phrases_by_rel=surface_phrases_by_rel,
            learning_path=learning_path,
        )
        angle_map_by_ref[bref] = cg.get_angle_groups_for_base_ref(graph_conn, bref)

    from smlib.adaptive_patterns import load_effective_pattern_set_from_disk

    ubiq_angle_stems = load_effective_pattern_set_from_disk("ubiquitous_angle_stems_he", learning_path=learning_path)
    for sp, doc in loaded_docs:
        mid = str(doc.get("maamar_id") or "")
        doc_changed = False
        mavo_hdr = (
            f"{(doc.get('title') or {}).get('header_he') or ''} {(doc.get('mavo') or {}).get('summary_he') or ''}"
        )
        seg_ctx_by_idx = {
            int(s.get("seg_index") or 0): f"{mavo_hdr} {s.get('source_raw') or ''} {s.get('step_he') or ''}"
            for s in (doc.get("segments") or [])
            if isinstance(s, dict)
        }
        maamar_text = " ".join(
            [
                mavo_hdr,
                *(
                    f"{s.get('source_raw') or ''} {s.get('step_he') or ''}"
                    for s in (doc.get("segments") or [])
                    if isinstance(s, dict)
                ),
            ]
        )
        for cit in doc.get("citations") or []:
            sref = str(cit.get("sefaria_ref") or "").strip()
            if not sref or cit.get("source_text_available") is False:
                continue
            si = int(cit.get("seg_index") or 0)
            sm_key = f"sm:{mid}:s{si}"
            groups = angle_map_by_ref.get(sref, [])
            matched_grp = next(
                (g for g in groups if any(sm.get("ref") == sm_key for sm in g.get("sm_members", []))),
                None,
            )
            if matched_grp:
                aid = str(matched_grp["angle_id"])
                sm_cnt = int(matched_grp.get("sm_count") or len(matched_grp.get("sm_members") or []))
                ext_cnt = int(matched_grp.get("ext_count") or len(matched_grp.get("ext_members") or []))
                is_multi_or_exp = sm_cnt >= 2 or ext_cnt >= 1 or bool(cit.get("expounding_sources"))
                raw_albl = str(matched_grp.get("label_he") or matched_grp.get("angle_label_he") or "").strip()
                albl = cg.clean_complete_angle_phrase(raw_albl, learning_path=learning_path) if raw_albl else ""
                if (
                    is_multi_or_exp
                    and albl
                    and cg.is_clean_angle_label_he(albl, learning_path=learning_path)
                    and cg.is_angle_label_grounded_in_maamar(
                        albl,
                        maamar_text,
                        citation_context_he=seg_ctx_by_idx.get(si, ""),
                        learning_path=learning_path,
                        preloaded_ubiquitous_stems=ubiq_angle_stems,
                    )
                ):
                    if cit.get("angle_id") != aid or cit.get("angle_label_he") != albl:
                        cit["angle_id"] = aid
                        cit["angle_label_he"] = albl
                        doc_changed = True
                        angles_stamped += 1
                else:
                    # Drop singleton segment step_he copies, legacy `'כיוון: '` prefixes, and cross-maamar bleeds
                    if "angle_label_he" in cit:
                        cit.pop("angle_label_he", None)
                        doc_changed = True
                    if not is_multi_or_exp and "angle_id" in cit:
                        cit.pop("angle_id", None)
                        doc_changed = True
            else:
                # Sanitize existing stale labels if outside any matched angle cluster
                existing_lbl = str(cit.get("angle_label_he") or "").strip()
                if existing_lbl and (
                    existing_lbl.startswith("כיוון:")
                    or not cg.is_clean_angle_label_he(existing_lbl, learning_path=learning_path)
                    or not cg.is_angle_label_grounded_in_maamar(existing_lbl, maamar_text)
                ):
                    cit.pop("angle_label_he", None)
                    cit.pop("angle_id", None)
                    doc_changed = True

        if doc_changed:
            changed_paths.append(sp)
            if write_shards:
                atomic_write_json(sp, doc)

    bump_sqlite_corpus_epoch(graph_conn)
    graph_conn.commit()
    return {
        "shards": len(shard_paths),
        "nodes_upserted": nodes_added,
        "edges_upserted": edges_added,
        "base_refs_clustered": len(base_refs_touched),
        "angles_stamped": angles_stamped,
        "changed_paths": changed_paths,
    }


def prepare_s1(
    shard_paths: list[Path],
    *,
    run_dir: Path,
    sqlite_cur: sqlite3.Cursor,
    graph_conn: sqlite3.Connection,
) -> dict[str, Any]:
    """Pack Stage 1 `flash` triage batches (`exp_s1_batches/es1batch_*.json`, `<= 42 KB`)."""
    items: list[dict[str, Any]] = []
    batch_dir = run_dir / "exp_s1_batches"
    batch_dir.mkdir(parents=True, exist_ok=True)
    for old_f in batch_dir.glob("es1batch_*.json"):
        old_f.unlink()
    eff_lp_s1 = resolve_learning_path(run_dir, repo_root=ROOT)
    lrn_store_s1 = get_cached_learning_store(eff_lp_s1) if eff_lp_s1 is not None else None

    for sp in shard_paths:
        doc = fast_loads(sp.read_text(encoding="utf-8"))
        mid = str(doc.get("maamar_id") or "")
        segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", []) if s.get("seg_index") is not None}
        cited_refs_by_seg: dict[int, set[str]] = defaultdict(set)
        for c_all in doc.get("citations") or []:
            c_ref = str(c_all.get("sefaria_ref") or "").strip()
            if c_ref and c_all.get("seg_index") is not None:
                cited_refs_by_seg[int(c_all["seg_index"])].add(c_ref)
        for cit in doc.get("citations") or []:
            sref = str(cit.get("sefaria_ref") or "").strip()
            if not sref or cit.get("source_text_available") is False:
                continue
            tier, _ = classify_witness_chronology(sref, str(cit.get("category") or ""))
            if tier > TIER_RISHONIM:
                continue
            si = int(cit.get("seg_index") or 0)
            seg_cited_refs = cited_refs_by_seg.get(si, set())
            seg = segs_by_idx.get(si) or {}
            seg_raw = str(seg.get("source_raw") or "")
            anchor_ex = str((cit.get("source_anchor") or {}).get("exact_text") or "")
            masked_ctx = cg.mask_base_quote_tokens(seg_raw, anchor_ex)
            sm_vec = text_to_feature_vec(f"{seg.get('step_he') or ''} {masked_ctx}")
            base_vec = text_to_feature_vec(str(cit.get("canonical_excerpt_he") or anchor_ex))
            q_delta = cg.gram_schmidt_delta(sm_vec, base_vec)
            q_stems = set(cg.content_stems(masked_ctx or seg_raw))
            ranked = cg.rank_edges_for_context(
                graph_conn,
                sref,
                q_delta,
                q_stems,
                {},
                top_k=4,
            )
            for idx_r, cand in enumerate(ranked):
                r_ref = str(cand["related_ref"])
                if r_ref in seg_cited_refs:
                    continue
                if lrn_store_s1 is not None and lrn_store_s1.is_rejected_expounder(sref, r_ref):
                    continue
                r_row = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref=?", (r_ref,)).fetchone()
                c_txt_full = str(r_row[0] or "") if r_row else ""
                base_ex = str(cit.get("canonical_excerpt_he") or anchor_ex)
                q_texts = [
                    base_ex[int(sp[0]) : int(sp[1])]
                    for sp in (cit.get("quote_spans") or [])
                    if isinstance(sp, (list, tuple)) and len(sp) >= 2 and 0 <= int(sp[0]) < int(sp[1]) <= len(base_ex)
                ]
                if c_txt_full and not commentary_matches_quoted_clause(c_txt_full, anchor_ex, q_texts, base_ex):
                    continue
                c_txt = trim_word_boundary(c_txt_full, 280) if r_row else ""
                if not c_txt:
                    continue
                bid = f"es1-{mid}-s{si:02d}-{cit['citation_id']}-{idx_r}"
                items.append(
                    {
                        "bid": bid,
                        "maamar_id": mid,
                        "seg_index": si,
                        "citation_id": cit["citation_id"],
                        "base_ref": sref,
                        "base_display_he": str(cit.get("display_ref_he") or sref),
                        "sm_context_he": trim_word_boundary(seg_raw, 260),
                        "cand_ref": r_ref,
                        "cand_display_he": str(cand.get("display_ref_he") or r_ref),
                        "cand_excerpt_he": c_txt,
                        "graph_score": cand["context_score"],
                    }
                )

    packed = pack_batches(items, target_bytes=40_000, max_bytes=44_800, hard_cap_bytes=46_080)
    for b_idx, b_items in enumerate(packed, 1):
        atomic_write_json(
            batch_dir / f"es1batch_{b_idx:03d}.json",
            {"batch_index": b_idx, "stage": "expounder_s1", "items": b_items},
        )
    atomic_write_json(run_dir / "expounder_s1_manifest.json", {"items": items})
    return {"items": len(items), "batches": len(packed)}


def merge_s1(*, run_dir: Path) -> dict[str, Any]:
    """Validate and merge `exp_s1_verdicts/es1verdict_*.json` into `expounder_s1_passed.json`."""
    manifest = fast_loads((run_dir / "expounder_s1_manifest.json").read_text(encoding="utf-8"))
    items_by_bid = {str(it["bid"]): it for it in manifest.get("items") or []}
    verdicts_dir = run_dir / "exp_s1_verdicts"
    raw_map = load_verdicts_map(verdicts_dir, pattern="es1verdict_*.json") if verdicts_dir.exists() else {}

    missing_s1 = sorted(bid for bid in items_by_bid if bid not in raw_map)
    gate(
        not missing_s1,
        "expounder_s1_merge",
        "missing_s1_verdicts",
        f"Missing {len(missing_s1)} expounder Stage 1 verdict(s): {missing_s1[:5]}",
    )
    passed: list[dict[str, Any]] = []
    rejected = 0
    for bid, item in items_by_bid.items():
        v_obj = ExpounderStage1Verdict.model_validate(raw_map[bid])
        if v_obj.pass_to_s2:
            passed.append({**item, "s1_reason": v_obj.reason_short})
        else:
            rejected += 1
    atomic_write_json(run_dir / "expounder_s1_passed.json", {"items": passed, "rejected_s1": rejected})
    return {"passed": len(passed), "rejected_s1": rejected, "total": len(items_by_bid)}


def prepare_s2(
    *,
    run_dir: Path,
    sqlite_cur: sqlite3.Cursor,
) -> dict[str, Any]:
    """Pack Canary-seeded blind Stage 2 batches (`exp_s2_batches/es2batch_*.json`)."""
    passed_doc = fast_loads((run_dir / "expounder_s1_passed.json").read_text(encoding="utf-8"))
    real_items = list(passed_doc.get("items") or [])
    batch_dir = run_dir / "exp_s2_batches"
    batch_dir.mkdir(parents=True, exist_ok=True)
    for old_f in batch_dir.glob("es2batch_*.json"):
        old_f.unlink()

    # Inject shuffled negative Canary decoys via smlib.blind.inject_canary_decoys with opaque sequential IDs
    min_d = 5 if len(real_items) >= 5 else (1 if real_items else 0)
    import hebrew_ref_resolver as hrr

    decoy_rows = sqlite_cur.execute(
        "SELECT sefaria_ref, he_ref, he_text FROM segments "
        "WHERE category IN ('bavli', 'rishonim', 'midrash_aggadah', 'zohar_kabbalah') "
        "AND he_text IS NOT NULL AND he_text != '' ORDER BY RANDOM() LIMIT 200"
    ).fetchall()
    if not decoy_rows:
        try:
            decoy_rows = sqlite_cur.execute(
                "SELECT ext_ref, display_ref_he, he_text FROM external_segments "
                "WHERE he_text IS NOT NULL AND he_text != '' ORDER BY RANDOM() LIMIT 200"
            ).fetchall()
        except sqlite3.OperationalError:
            decoy_rows = []

    def _sample_decoys(rng: Any, target_count: int) -> list[dict[str, Any]]:
        out_d: list[dict[str, Any]] = []
        if not real_items or not decoy_rows:
            return out_d
        shuffled_rows = list(decoy_rows)
        rng.shuffle(shuffled_rows)
        for d_idx in range(target_count):
            anchor_it = real_items[d_idx % len(real_items)]
            base_pref = anchor_it["base_ref"].split()[0]
            dec_row = next(
                (
                    r
                    for r in shuffled_rows
                    if base_pref not in str(r[0]) and str(r[0]) != anchor_it["cand_ref"] and r[2]
                ),
                shuffled_rows[d_idx % len(shuffled_rows)],
            )
            dec_ref_s = str(dec_row[0])
            dec_disp_he = hrr.resolve_hebrew_ref(dec_ref_s, str(dec_row[1] or ""))
            out_d.append(
                {
                    "_is_canary": True,
                    "base_ref": anchor_it["base_ref"],
                    "base_display_he": anchor_it["base_display_he"],
                    "sm_context_he": anchor_it["sm_context_he"],
                    "cand_ref": dec_ref_s,
                    "cand_display_he": dec_disp_he,
                    "cand_excerpt_he": trim_word_boundary(str(dec_row[2]), 260),
                    "maamar_id": anchor_it["maamar_id"],
                    "seg_index": anchor_it["seg_index"],
                    "citation_id": anchor_it["citation_id"],
                }
            )
        return out_d

    combined, _seed = inject_canary_decoys(
        [{**it, "_is_canary": False} for it in real_items],
        _sample_decoys,
        run_id=run_dir.name,
        stage="expounder_s2",
        ratio=0.10,
        min_decoys=min_d,
    )

    internal_key: dict[str, dict[str, Any]] = {}
    blind_rows: list[dict[str, Any]] = []
    n_decoys = 0
    for idx_row, it in enumerate(combined, 1):
        bid = f"es2-{idx_row:04d}"
        is_c = bool(it.get("_is_canary"))
        if is_c:
            n_decoys += 1
        internal_key[bid] = {k: v for k, v in it.items() if k != "_is_canary"}
        internal_key[bid]["bid"] = bid
        internal_key[bid]["is_canary"] = is_c
        blind_rows.append(
            {
                "bid": bid,
                "base_ref_he": it["base_display_he"],
                "sm_context_he": it["sm_context_he"],
                "cand_display_he": it["cand_display_he"],
                "cand_excerpt_he": it["cand_excerpt_he"],
            }
        )

    packed = pack_batches(blind_rows, target_bytes=40_000, max_bytes=44_800, hard_cap_bytes=46_080)
    for b_idx, b_items in enumerate(packed, 1):
        atomic_write_json(
            batch_dir / f"es2batch_{b_idx:03d}.json",
            {"batch_index": b_idx, "stage": "expounder_s2", "items": b_items},
        )
    atomic_write_json(run_dir / "expounder_internal_key.json", {"items": internal_key, "decoy_count": n_decoys})
    return {"real_items": len(real_items), "decoys": n_decoys, "batches": len(packed)}


def merge_s2(
    shard_paths: list[Path],
    *,
    run_dir: Path,
    sqlite_cur: sqlite3.Cursor,
    graph_conn: sqlite3.Connection,
) -> dict[str, Any]:
    """Validate Stage 2 verdicts with Canary gate, update feedback vectors, and attach `expounding_sources[]`."""
    key_doc = fast_loads((run_dir / "expounder_internal_key.json").read_text(encoding="utf-8"))
    internal_items: dict[str, dict[str, Any]] = dict(key_doc.get("items") or {})
    verdicts_dir = run_dir / "exp_s2_verdicts"
    raw_map = load_verdicts_map(verdicts_dir, pattern="es2verdict_*.json") if verdicts_dir.exists() else {}

    total_decoys = 0
    false_accepts = 0
    accepted_by_cit: dict[tuple[str, str], list[tuple[int, int, dict[str, Any]]]] = defaultdict(list)
    feedback_events: list[tuple[str, str, bool, np.ndarray]] = []
    expounder_learning_outcomes: list[ExpounderFeedback] = []
    angle_tail_feedback: list[SpanEdgeFeedback] = []
    base_refs_touched: set[str] = set()

    for bid, meta in internal_items.items():
        if bid not in raw_map:
            continue
        v_obj = ExpounderStage2Verdict.model_validate(raw_map[bid])
        if meta.get("is_canary"):
            total_decoys += 1
            if v_obj.is_canary_false_accept:
                false_accepts += 1
            continue

        base_ref = str(meta["base_ref"])
        cand_ref = str(meta["cand_ref"])
        q_vec = text_to_feature_vec(str(meta.get("cand_excerpt_he") or "")) - text_to_feature_vec(
            str(meta.get("sm_context_he") or "")
        )
        feedback_events.append((base_ref, cand_ref, v_obj.is_accepted, cg.normalize_vec(q_vec)))
        expounder_learning_outcomes.append(
            ExpounderFeedback(
                base_ref=base_ref,
                cand_ref=cand_ref,
                accepted=v_obj.is_accepted,
                maamar_id=str(meta.get("maamar_id") or ""),
                angle_label_he=v_obj.angle_label_he or "",
            )
        )
        base_refs_touched.add(base_ref)

        if v_obj.is_accepted:
            row = sqlite_cur.execute(
                "SELECT sefaria_url, category, he_text FROM segments WHERE sefaria_ref=?",
                (cand_ref,),
            ).fetchone()
            s_url = str(row[0] or "") if row else ""
            cat_c = str(row[1] or "") if row else ""
            tier_c, _ = classify_witness_chronology(cand_ref, cat_c)
            rel_tier = v_obj.relationship_tier
            tier_rank = 0 if rel_tier == "primary_expounder" else 1
            exp_obj: dict[str, Any] = {
                "sefaria_ref": cand_ref,
                "display_he": str(meta.get("cand_display_he") or cand_ref),
                "sefaria_url": s_url or f"https://www.sefaria.org/{cand_ref.replace(' ', '_').replace(':', '.')}",
                "relationship_tier": rel_tier,
                "angle_label_he": v_obj.angle_label_he or "כיוון מקביל",
                "one_line_note_he": v_obj.one_line_note_he or v_obj.angle_label_he or "ביאור באותו כיוון",
                "excerpt_he": trim_word_boundary(str(row[2] if row else meta.get("cand_excerpt_he") or ""), 320),
            }
            accepted_by_cit[(str(meta["maamar_id"]), str(meta["citation_id"]))].append((tier_rank, tier_c, exp_obj))

    # Enforce BOTH Canary gates strictly BEFORE mutating shards or committing online prototype vectors
    missing_canary_bids = sorted(
        bid for bid, meta in internal_items.items() if meta.get("is_canary") and bid not in raw_map
    )
    gate(
        not missing_canary_bids,
        "expounder_s2",
        "missing_canary_verdicts",
        f"Missing canary verdict(s) in exp_s2_verdicts: {missing_canary_bids[:5]}",
    )
    gate(
        total_decoys > 0 or not internal_items,
        "expounder_s2",
        "missing_canary_verdicts",
        "Zero canary decoys evaluated.",
    )
    enforce_canary_gate(
        total_decoys,
        false_accepts,
        max_rate=0.03,
        min_decoys=5 if len(internal_items) >= 6 else min(1, int(key_doc.get("decoy_count") or 0)),
    )

    feedback_updates = 0
    for base_ref, cand_ref, accepted_flag, q_delta_vec in feedback_events:
        cg.record_edge_feedback(
            graph_conn,
            base_ref=base_ref,
            related_ref=cand_ref,
            edge_kind="expounds_primary",
            accepted=accepted_flag,
            q_delta=q_delta_vec,
        )
        feedback_updates += 1

    for bref in sorted(base_refs_touched):
        cg.cluster_angles_for_base_ref(graph_conn, bref)

    shards_updated = 0
    expounders_attached = 0
    changed_writes: list[tuple[Path, dict[str, Any]]] = []
    for sp in shard_paths:
        doc = fast_loads(sp.read_text(encoding="utf-8"))
        mid = str(doc.get("maamar_id") or "")
        changed = False
        for cit in doc.get("citations") or []:
            cid = str(cit.get("citation_id") or "")
            items = accepted_by_cit.get((mid, cid))
            if items:
                items.sort(key=lambda t: (t[0], t[1], t[2]["sefaria_ref"]))
                deduped: list[dict[str, Any]] = []
                seen_r: set[str] = set()
                for _tr, _tc, obj in items:
                    if obj["sefaria_ref"] not in seen_r:
                        seen_r.add(obj["sefaria_ref"])
                        deduped.append(obj)
                    if len(deduped) >= 3:
                        break
                cit["expounding_sources"] = deduped
                raw_lbl = deduped[0]["angle_label_he"]
                clean_lbl = cg.clean_complete_angle_phrase(raw_lbl)
                if raw_lbl and clean_lbl != raw_lbl.strip():
                    raw_words = raw_lbl.strip().split()
                    if raw_words and len(raw_words[-1]) >= 2:
                        angle_tail_feedback.append(
                            SpanEdgeFeedback(
                                maamar_id=mid,
                                particle_stem=raw_words[-1],
                                accepted=True,
                                kind="dangling_angle_tail",
                                example_context_he=trim_word_boundary(raw_lbl, 120),
                            )
                        )
                if clean_lbl:
                    cit["angle_label_he"] = clean_lbl
                    if not cit.get("angle_id"):
                        cit["angle_id"] = "ang-" + hashlib.sha1(clean_lbl.encode("utf-8")).hexdigest()[:8]
                else:
                    cit.pop("angle_label_he", None)
                expounders_attached += len(deduped)
                changed = True
        if deduplicate_maamar_expounders(doc):
            changed = True
        if changed:
            changed_writes.append((sp, doc))
            shards_updated += 1

    if changed_writes:
        data_root = changed_writes[0][0].parents[2]
        if (data_root / "indexes").is_dir() and (data_root / "manifest.json").is_file():
            import build_beit_midrash_graph as bbmg
            from smlib.audits_store import load_audits_doc
            from smlib.corpus_commit import rebuild_and_commit_corpus_indexes

            all_shard_docs = {str(d.get("maamar_id") or sp.stem): d for sp, d in changed_writes}
            for sp in sorted((data_root / "maamarim").glob("*/*.json")):
                if sp.stem not in all_shard_docs:
                    d_other = fast_loads(sp.read_text(encoding="utf-8"))
                    all_shard_docs[str(d_other.get("maamar_id") or sp.stem)] = d_other
            audits_dir = data_root / "audits"
            audits_doc = load_audits_doc(audits_dir, manifest={}, root=ROOT) if audits_dir.exists() else {}

            def _build_exp_graph(
                docs: dict[str, dict[str, Any]],
                *,
                out_path: Path | None = None,
                citation_graph_path: Path | None = None,
                themes_doc: Mapping[str, Any] | None = None,
            ) -> dict[str, Any]:
                return bbmg.build_graph(
                    docs,
                    db_path=DEFAULT_DB_PATH,
                    out_path=out_path,
                    citation_graph_path=citation_graph_path,
                    themes_doc=themes_doc,
                )

            rebuild_and_commit_corpus_indexes(
                data_dir=data_root,
                shard_docs=all_shard_docs,
                audits_doc=audits_doc,
                sqlite_path=DEFAULT_DB_PATH,
                changed_shard_writes=changed_writes,
                build_graph_fn=_build_exp_graph,
                stage="citation_expounder_merge_s2",
            )
        else:
            for sp, doc in changed_writes:
                atomic_write_json(sp, doc)

    eff_lp_s2 = resolve_learning_path(run_dir, repo_root=ROOT)
    if eff_lp_s2 is not None and (expounder_learning_outcomes or angle_tail_feedback):

        def _update_exp_learning(l_store: AdaptiveLearningStore) -> None:
            if expounder_learning_outcomes:
                l_store.record_expounder_feedback(run_dir.name, expounder_learning_outcomes)
                for b_r, c_r, acc_f, q_v in feedback_events:
                    if not acc_f:
                        l_store.archive_off_topic_expounder(
                            b_r,
                            c_r,
                            graph_conn=graph_conn,
                            q_delta=q_v,
                            edge_kind="expounds_primary",
                        )
            if angle_tail_feedback:
                l_store.record_span_alignment_feedback(f"exp_angles:{run_dir.name}", angle_tail_feedback)

        AdaptiveLearningStore.locked_update(eff_lp_s2, _update_exp_learning)

    with sqlite_corpus_write_tx(graph_conn):
        pass
    return {
        "decoys_checked": total_decoys,
        "false_accepts": false_accepts,
        "feedback_updates": feedback_updates,
        "shards_updated": shards_updated,
        "expounders_attached": expounders_attached,
    }


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="3-stage Citation Expounder & Angle-Clustering Pipeline")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stage0", action="store_true", help="Populate citation_graph.sqlite + angle clusters")
    mode.add_argument("--prepare-s1", action="store_true", help="Pack Stage 1 flash triage batches")
    mode.add_argument("--merge-s1", action="store_true", help="Merge Stage 1 verdicts")
    mode.add_argument("--prepare-s2", action="store_true", help="Pack Canary-seeded Stage 2 blind batches")
    mode.add_argument("--merge-s2", action="store_true", help="Merge Stage 2 verdicts & attach expounding_sources[]")

    ap.add_argument("--run-dir", default="", help="Run directory containing range_plan.json & batch dirs")
    ap.add_argument("--all-shards", action="store_true", help="Scope Stage 0 across all shards in data/maamarim/")
    ap.add_argument("--db-path", default=str(DEFAULT_DB_PATH), help="Path to local_db/sefaria.sqlite")
    ap.add_argument("--graph-path", default="", help="Optional override for local_db/citation_graph.sqlite")
    ap.add_argument("--maamarim-dir", default=str(MAAMARIM_DIR), help="Path to data/maamarim directory")
    args = ap.parse_args(argv)

    run_dir = Path(args.run_dir) if args.run_dir else None
    if not args.all_shards and run_dir is None:
        ap.error("Specify either --run-dir <dir> or --all-shards")
    if (args.prepare_s1 or args.merge_s1 or args.prepare_s2 or args.merge_s2) and run_dir is None:
        ap.error("Stages 1 and 2 require --run-dir <dir>")

    m_dir = Path(args.maamarim_dir)
    g_path = Path(args.graph_path) if args.graph_path else None
    shard_paths = _resolve_shard_paths(run_dir=run_dir, all_shards=bool(args.all_shards), maamarim_dir=m_dir)

    with open_sqlite(Path(args.db_path), readonly=True) as sconn, cg.open_citation_graph(g_path) as gconn:
        scur = sconn.cursor()
        if args.stage0:
            res = run_stage0(shard_paths, sqlite_cur=scur, graph_conn=gconn)
        elif args.prepare_s1 and run_dir is not None:
            res = prepare_s1(shard_paths, run_dir=run_dir, sqlite_cur=scur, graph_conn=gconn)
        elif args.merge_s1 and run_dir is not None:
            res = merge_s1(run_dir=run_dir)
        elif args.prepare_s2 and run_dir is not None:
            res = prepare_s2(run_dir=run_dir, sqlite_cur=scur)
        elif args.merge_s2 and run_dir is not None:
            res = merge_s2(shard_paths, run_dir=run_dir, sqlite_cur=scur, graph_conn=gconn)
        else:
            return 2

    log.info("citation_expounder_pipeline complete: %s", res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
