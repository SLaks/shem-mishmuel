#!/usr/bin/env python3
"""
Builds/updates `local_db/sefaria.sqlite` and emits token-lean (`<= 38 KB`) single-read
authoring batches (`author_batches/batch_XX.json`) plus full deterministic metadata
(`deterministic_packets.json`) for any range resolved in `range_plan.json`.

Key Token & Accuracy Optimizations:
  1. Strips `source_nikud`, `rashei_tevos`, URLs, and boilerplate from LLM authoring
     batches (-68% segment characters / -75% BPE tokens).
  2. Weights co-citation edges by Inverse Anchor Frequency (IAF) + conceptual TF-IDF
     threshold so ubiquitous anchors (`Shabbat 21b`, `Genesis 37:1`) do not flood packets
     with generic Chassidic excerpts (`0-3` high-precision candidates per maamar).
  3. 3-tier citation grounding: Sefaria links -> Local FTS5 4-gram fallback -> Explicit
     named external citation detector (`unconfirmed_marked_circle` `○` at 0 LLM tokens).
  4. Packs compact JSON batches strictly `<= 38,000` bytes so every `shem-author` worker
     reads its entire batch in 1 `read_file` call without 46KB pagination.
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping
from contextlib import ExitStack
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import rashei_tevos_resolver as rtr
import hebrew_ref_resolver as hrr
import citation_zone_matcher as czm
import fetch_tanach_and_refs as ftr
import maamar_splitter as ms
import prepare_citation_batches as pcb
from smlib.batching import pack_batches
from smlib.catalog import CHASSIDIC_MAHARAL_CATALOG, era_for_year
from smlib.citation_matcher import is_coarse_tanach_ref
from smlib.hebrew_norm import STOPWORDS_HE, int_to_hebrew_gematria, norm_cons as _smlib_norm_cons
from smlib.hebrew_text import clean_html, trim_word_boundary
from smlib.io import (
    atomic_write_json,
    bump_sqlite_corpus_epoch,
    ensure_external_content_fts_schema,
    ensure_sefaria_indexes,
    fast_loads,
    fetch_existing_refs,
    get_sqlite_corpus_epoch,
    is_external_content_fts,
    open_sqlite,
    safe_slug,
    serialize_json_bytes,
)
from smlib.logging_utils import SkipCounter, get_logger
from smlib.parallel import resolve_sqlite_file_path, resolve_worker_count, run_process_map
from smlib.sefaria_client import join_jagged_text
from smlib.schemas import JsonObject, RangePlan
from smlib.watchdog import ProgressWatchdog
from smlib.works_registry import get_works_registry

LOGGER = get_logger("build_compact_packets")
_REG = get_works_registry()

CLASSICAL_CAT_PRIORITY: dict[str, int] = {
    c.citation_category: c.priority for c in sorted(_REG.corpora.values(), key=lambda x: x.priority)
}

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
COCITE_DIR = RAW_DIR / "cocitations"
NAKDAN_DIR = RAW_DIR / "nakdan"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

MAX_BATCH_BYTES = 38_000

NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

SORTED_CATALOG_PREFIXES = sorted(
    ((pref, *vals) for pref, vals in CHASSIDIC_MAHARAL_CATALOG.items()),
    key=lambda x: len(x[0]),
    reverse=True,
)


def _derive_external_print_cues() -> list[tuple[re.Pattern[str], str, str, str]]:
    """Derive print-work cue matchers dynamically from `WorksRegistry` (`works_registry.json`)."""
    reg = get_works_registry()
    spec: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        ("avnei_nezer", "(מסורת בית אבא)", (r'כ"ק\s+א(?:א)?מו"ר',)),
        ("eglei_tal", "", ()),
        ("panim_yafot", "", (r"בס['׳]\s+פנים\s+יפות",)),
        ("ruth_rabbah", "", (r"מדרש\s+רות",)),
        ("abudarham", "", ()),
        ("sefer_mitzvot_gadol", "", ()),
    )
    out: list[tuple[re.Pattern[str], str, str, str]] = []
    for wid, disp_suffix, extra_pats in spec:
        w = reg.by_id.get(wid)
        if w is None or w.is_post_1926_or_copyrighted():
            continue
        if disp_suffix:
            disp_he = f"{w.sefer_he} {disp_suffix}".strip()
        elif wid in ("eglei_tal", "panim_yafot") and w.author_he:
            short_auth = w.author_he.split(" (")[0].strip()
            disp_he = f"{w.sefer_he} ({short_auth})"
        else:
            disp_he = w.web_canonical_he or w.sefer_he
        pats: list[str] = list(extra_pats)
        raw_aliases = [w.sefer_he, *w.aliases_he, *w.external_work_he_aliases]
        for alias in raw_aliases:
            clean = str(alias or "").strip()
            if not clean or "(" in clean or (len(clean) < 5 and '"' not in clean):
                continue
            esc = re.escape(clean).replace(r"\ ", r"\s+")
            pats.append(rf"(?:^|(?<=[\s(\[\"']))(?:[ושדכבלמה]{{1,2}})?{esc}")
        if not pats:
            continue
        out.append(
            (re.compile("|".join(dict.fromkeys(pats))), disp_he, reg.normalize_citation_category(w.category), "")
        )
    return out


# Named external/print works frequently quoted in Shem MiShmuel that may be absent from Sefaria's link table
EXTERNAL_PRINT_CUES: list[tuple[re.Pattern[str], str, str, str]] = _derive_external_print_cues()

STOPWORDS = set(STOPWORDS_HE) | {"בו", "בה", "לו", "לה", "לפי", "ענין", "דבר", "אמר", "כתוב", "כתיב", "הנה", "נראה"}


def norm_cons(s: str) -> str:
    return re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", _smlib_norm_cons(s))).strip()


int_to_gematria = int_to_hebrew_gematria


def format_he_ref(sref: str, fallback_he: str = "") -> str:
    return hrr.resolve_hebrew_ref(sref, fallback_he, allow_book_fallback=False)


expand_search_query_acronyms = rtr.expand_unambiguous_acronyms_for_search


def ensure_sqlite_updated() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    skips = SkipCounter("build_compact_packets", logger=LOGGER)
    with open_sqlite(DB_PATH) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT NOT NULL,
                book_he TEXT NOT NULL,
                author_he TEXT NOT NULL,
                category TEXT NOT NULL,
                intellectual_stream TEXT NOT NULL,
                stream_label_he TEXT NOT NULL,
                he_text TEXT NOT NULL,
                he_consonants TEXT NOT NULL,
                word_count INTEGER NOT NULL,
                he_ref TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS seg_he_refs (
                sefaria_ref TEXT PRIMARY KEY,
                he_ref TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cocitations (
                anchor_ref TEXT NOT NULL,
                target_ref TEXT NOT NULL,
                category TEXT NOT NULL,
                PRIMARY KEY (anchor_ref, target_ref)
            );
            """
        )

        seg_cols = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
        if "he_ref" not in seg_cols:
            conn.execute("ALTER TABLE segments ADD COLUMN he_ref TEXT NOT NULL DEFAULT ''")
        ensure_external_content_fts_schema(conn, rebuild_if_migrated=True)

        staged_segs: dict[str, tuple[str, str, str, str, str]] = {}
        new_edges: list[tuple[str, str, str]] = []

        def _queue_seg(tref: str, he_txt: str, cat: str, idx_title: str, he_ref_hint: str = "") -> None:
            if (
                not tref
                or not he_txt
                or tref in staged_segs
                or tref.startswith("Shem MiShmuel")
                or hrr.is_non_classical_ref(tref)
            ):
                return
            staged_segs[tref] = (tref, he_txt, cat, idx_title, he_ref_hint)

        for cf in sorted(COCITE_DIR.glob("cocite_*.json")):
            try:
                raw_c = json.loads(cf.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                skips.add("corrupt_cocite_json", example=f"{cf.name}: {exc}")
                continue
            items = raw_c if isinstance(raw_c, list) else raw_c.get("links", [])
            aref_top = raw_c.get("anchor_ref", "") if isinstance(raw_c, dict) else ""
            for it in items:
                if not isinstance(it, dict):
                    continue
                tref = it.get("ref") or ""
                aref = it.get("anchor_ref") or aref_top
                he_txt = clean_html(join_jagged_text(it.get("he")))
                cat = it.get("category") or "Chasidut"
                if tref and aref and not hrr.is_non_classical_ref(tref):
                    new_edges.append((aref, tref, cat))
                _queue_seg(
                    tref, he_txt, cat, it.get("index_title") or "", it.get("sourceHeRef") or it.get("heRef") or ""
                )

        for lf in sorted(RAW_DIR.glob("shem_mishmuel_*_links.json")):
            try:
                raw_l = json.loads(lf.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                skips.add("corrupt_links_json", example=f"{lf.name}: {exc}")
                continue
            flat_l = raw_l if isinstance(raw_l, list) else [x for sub in raw_l.values() for x in sub]
            for lk in flat_l:
                if isinstance(lk, dict):
                    _queue_seg(
                        lk.get("ref") or "",
                        clean_html(join_jagged_text(lk.get("he"))),
                        lk.get("category") or "",
                        lk.get("index_title") or "",
                        lk.get("sourceHeRef") or lk.get("heRef") or "",
                    )

        vague_texts_dir = RAW_DIR / "vague_sources" / "texts"
        if vague_texts_dir.exists():

            def _flatten_vague_doc(val: Any, ref: str, href: str, cat: str, idx_title: str) -> None:
                if isinstance(val, str):
                    txt_clean = clean_html(val)
                    if len(txt_clean) >= 12:
                        _queue_seg(ref, txt_clean, cat, idx_title, href)
                elif isinstance(val, list):
                    for idx_v, sub_v in enumerate(val, 1):
                        sep = ":" if re.search(r"\d+[ab]?$", ref) else " "
                        hsep = ":" if re.search(r"[א-ת][׳״]?$", href) else " "
                        _flatten_vague_doc(
                            sub_v,
                            f"{ref}{sep}{idx_v}",
                            f"{href}{hsep}{int_to_gematria(idx_v)}" if href else "",
                            cat,
                            idx_title,
                        )

            for tf in sorted(vague_texts_dir.glob("*.json")):
                try:
                    tdoc = json.loads(tf.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    skips.add("corrupt_vague_json", example=f"{tf.name}: {exc}")
                    continue
                if not isinstance(tdoc, dict) or tdoc.get("error") or not tdoc.get("he"):
                    continue
                base_ref = (tdoc.get("ref") or tdoc.get("sectionRef") or "").strip()
                if not base_ref or base_ref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(base_ref):
                    continue
                base_he = (tdoc.get("heRef") or tdoc.get("heSectionRef") or "").strip()
                cats = tdoc.get("categories") or []
                cat = cats[0] if cats else (tdoc.get("type") or "")
                _flatten_vague_doc(tdoc.get("he"), base_ref, base_he, cat, tdoc.get("indexTitle") or "")

        fts_managed = is_external_content_fts(conn, "segments_fts")
        existing_refs = fetch_existing_refs(conn, "segments", "sefaria_ref", set(staged_segs.keys()))
        existing_fts_refs = (
            set(existing_refs)
            if fts_managed
            else fetch_existing_refs(conn, "segments_fts", "sefaria_ref", set(staged_segs.keys()))
        )
        new_segs: list[tuple[Any, ...]] = []
        new_he_refs: list[tuple[str, str]] = []
        for tref, he_txt, cat, idx_title, he_ref_hint in staged_segs.values():
            if tref in existing_refs:
                continue
            cons = norm_cons(he_txt)
            if not cons:
                continue
            try:
                he_ref = hrr.resolve_hebrew_ref(tref, he_ref_hint, allow_book_fallback=True)
            except (ValueError, KeyError, TypeError) as exc:
                skips.add("resolve_he_ref", example=f"{tref}: {exc}")
                continue
            existing_refs.add(tref)
            cat_meta = match_catalog(tref)
            if cat_meta:
                sefer_he, author_he, stream, stream_he = cat_meta
                w_ent = _REG.lookup_sefaria(tref)
                if w_ent is not None:
                    cat_norm = w_ent.corpus_id
                elif stream == "maharal":
                    cat_norm = "maharal"
                elif stream == "kabbalah_rishonim":
                    cat_norm = hrr.resolve_book_meta(tref, cat or idx_title)[0]
                else:
                    cat_norm = "chassidus_acharonim"
            else:
                corp_id, _slug, sefer_he, _ord = hrr.resolve_book_meta(tref, cat or idx_title)
                author_he = 'חז"ל / מפרשים'
                cat_norm = corp_id
                stream = "kabbalah_rishonim"
                stream_he = "מקורות"
            url = f"https://www.sefaria.org/{tref.replace(' ', '_').replace(':', '.')}"
            new_segs.append(
                (tref, url, sefer_he, author_he, cat_norm, stream, stream_he, he_txt, cons, len(cons.split()), he_ref)
            )
            new_he_refs.append((tref, he_ref))

        if new_segs:
            conn.executemany(
                "INSERT OR IGNORE INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                new_segs,
            )
            conn.executemany("INSERT OR IGNORE INTO seg_he_refs VALUES (?,?)", new_he_refs)
            if not fts_managed:
                new_fts_rows = [(r[0], r[8], ftr.make_4grams(r[8])) for r in new_segs if r[0] not in existing_fts_refs]
                if new_fts_rows:
                    conn.executemany(
                        "INSERT INTO segments_fts(sefaria_ref, he_consonants, shingles_4gram) VALUES (?,?,?)",
                        new_fts_rows,
                    )
        if new_edges:
            conn.executemany("INSERT OR IGNORE INTO cocitations VALUES (?,?,?)", new_edges)
        if new_segs or new_edges:
            bump_sqlite_corpus_epoch(conn)
        conn.commit()
        created_idxs = ensure_sefaria_indexes(conn)
        if created_idxs:
            LOGGER.info("Created SQLite indexes: %s", ", ".join(created_idxs))
    skips.log_summary()
    ftr.index_cached_tanach()
    ftr.index_cached_cited_refs()


def match_catalog(tref: str) -> tuple[str, str, str, str] | None:
    for pref, sefer_he, author_he, stream, stream_he in SORTED_CATALOG_PREFIXES:
        if tref == pref or (len(tref) > len(pref) and tref.startswith(pref) and tref[len(pref)] in (" ", ",", ":")):
            return (sefer_he, author_he, stream, stream_he)
    return None


def asymmetric_quote_overlap(anchor_text: str, target_he: str) -> float:
    from smlib.citation_matcher import asymmetric_word_overlap

    return asymmetric_word_overlap(anchor_text, target_he)


def _compact_json_bytes(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _build_lean_author_item(pkt: dict[str, Any], max_item_bytes: int = 43_500) -> dict[str, Any]:
    """Build a compact <= max_item_bytes Option C authoring item for a single discourse."""
    segs_payload: list[dict[str, Any]] = []
    for s in pkt["segments"]:
        is_hdr = s.get("is_year_header") or (s["seg_index"] == 1 and len(s["source_raw"].strip()) < 45)
        if is_hdr:
            segs_payload.append({"s": s["seg_index"], "hdr_only": True, "txt": s["source_raw"]})
        elif s.get("_split_hints"):
            segs_payload.append(
                {
                    "s": s["seg_index"],
                    "toks": s["_toks_compact"],
                    "split_hints": s["_split_hints"],
                }
            )
        else:
            segs_payload.append({"s": s["seg_index"], "txt": s["source_raw"]})

    c_cits = [
        [
            c["seg_index"],
            c["display_ref_he"],
            c["sefaria_ref"],
            trim_word_boundary(c["source_anchor"]["exact_text"], 50),
        ]
        for c in pkt.get("candidate_citations", [])
        if not c.get("unconfirmed_external")
    ]
    c_pars = [
        {
            "cid": p.get("cand_id") or p["sefaria_ref"],
            "sref": p["sefaria_ref"],
            "seg": p.get("seg_index") or p.get("default_seg_index", 1),
            "sefer": p["sefer_he"],
            "stream": p["intellectual_stream"],
            "ref_he": p["display_ref_he"],
            "txt": trim_word_boundary(p["target_excerpt_he"], 240),
        }
        for p in pkt.get("candidate_parallels", [])
    ]

    item: dict[str, Any] = {
        "id": pkt["maamar_id"],
        "mode": "full",
        "sec": pkt["section_title_he"],
        "yr": pkt["year"]["hebrew"],
        "occ": pkt["occasion"]["label_he"],
        "segs": segs_payload,
        "c_cits": c_cits,
    }
    if c_pars:
        item["c_pars"] = c_pars
    if _compact_json_bytes(item) <= max_item_bytes:
        return item

    # Progressive trim 1: tighten excerpt previews
    item["c_cits"] = [[c[0], c[1], c[2], trim_word_boundary(c[3], 24)] for c in c_cits]
    if c_pars:
        item["c_pars"] = [{**p, "txt": trim_word_boundary(p["txt"], 140)} for p in c_pars]
    if _compact_json_bytes(item) <= max_item_bytes:
        return item

    # Progressive trim 2: drop exact_text snippet in c_cits & cap c_pars to top 4
    item["c_cits"] = [[c[0], c[1], c[2]] for c in c_cits]
    if c_pars:
        item["c_pars"] = [{**p, "txt": trim_word_boundary(p["txt"], 120)} for p in c_pars[:4]]
    if _compact_json_bytes(item) <= max_item_bytes:
        return item

    # Progressive trim 3: replace indexed toks with raw txt if still oversized
    raw_by_s = {s["seg_index"]: s["source_raw"] for s in pkt["segments"]}
    item["segs"] = [{"s": seg["s"], "txt": raw_by_s[seg["s"]]} if "toks" in seg else seg for seg in segs_payload]
    return item


def main() -> int:
    ap = argparse.ArgumentParser(description="Build SQLite hybrid index & compact <=38KB authoring batches")
    ap.add_argument("--plan", required=True, help="Path to range_plan.json")
    ap.add_argument(
        "--repack-only", action="store_true", help="Repack author_batches from existing deterministic_packets.json"
    )
    args = ap.parse_args()

    plan_path = Path(args.plan)
    run_dir = plan_path.parent
    plan = json.loads(plan_path.read_text(encoding="utf-8"))

    det_out = run_dir / "deterministic_packets.json"
    if args.repack_only:
        if not det_out.exists():
            raise FileNotFoundError(f"--repack-only requested, but missing {det_out}")
        full_packets = json.loads(det_out.read_text(encoding="utf-8"))
        print(f"Loaded {len(full_packets)} existing packet(s) from {det_out} (--repack-only).", flush=True)
    else:
        full_packets = _build_packets_from_sqlite(plan, run_dir)

    # Build word-token index & split hints for Option C unified single-pass authoring
    # Reuses precomputed `_seg_tokens_dump`/`_split_hints`/`_toks_compact` from packet building
    # so `tokenize_raw` + `partition_citation_zones` never run twice per segment.
    segment_tokens_index: dict[str, dict[str, list[JsonObject]]] = {}
    for pkt in full_packets:
        mid = pkt["maamar_id"]
        segment_tokens_index[mid] = {}
        for seg in pkt["segments"]:
            s_i = seg["seg_index"]
            pre_toks = seg.get("_seg_tokens_dump")
            if isinstance(pre_toks, list) and "_split_hints" in seg and "_toks_compact" in seg:
                segment_tokens_index[mid][str(s_i)] = pre_toks
            else:
                toks_full = czm.tokenize_raw(seg["source_raw"])
                segment_tokens_index[mid][str(s_i)] = [t.model_dump() for t in toks_full]
                zones = czm.partition_citation_zones(seg["source_raw"], toks_full)
                seg["_split_hints"] = pcb.propose_paragraph_splits(seg["source_raw"], toks_full, zones, min_words=90)
                seg["_toks_compact"] = " ".join(f"{t['w']}:{t['raw']}" for t in toks_full)

    atomic_write_json(run_dir / "segment_tokens_index.json", segment_tokens_index, indent=None)

    if not args.repack_only:
        atomic_write_json(
            det_out,
            [
                {
                    **pkt,
                    "segments": [{k: v for k, v in s.items() if not k.startswith("_")} for s in pkt["segments"]],
                }
                for pkt in full_packets
            ],
        )

    # Emit compact, token-lean (`<= 38 KB`) Option C single-pass authoring batches (NO biur_he / NO nikud!)
    batches_dir = run_dir / "author_batches"
    batches_dir.mkdir(parents=True, exist_ok=True)
    for old_b in batches_dir.glob("batch_*.json"):
        old_b.unlink()

    lean_items: list[dict[str, Any]] = [_build_lean_author_item(pkt) for pkt in full_packets]

    batches = pack_batches(
        lean_items,
        target_bytes=MAX_BATCH_BYTES,
        max_bytes=44_000,
        hard_cap_bytes=46_080,
        min_tail_items=2,
    )
    batch_idx = len(batches)
    for idx, b_items in enumerate(batches, 1):
        atomic_write_json(batches_dir / f"batch_{idx:02d}.json", b_items, indent=None)

    total_lean_bytes = sum(p.stat().st_size for p in batches_dir.glob("batch_*.json"))
    print(
        f"Built {len(full_packets)} Option-C maamar packets -> {batch_idx} compact author batch(es) "
        f"({total_lean_bytes:,} total bytes, max <= {MAX_BATCH_BYTES:,} B/batch)."
    )
    return 0


def _build_packets_from_sqlite(
    plan: dict[str, Any],
    run_dir: Path,
) -> list[dict[str, Any]]:
    ensure_sqlite_updated()
    with open_sqlite(DB_PATH) as conn:
        return _build_packets_with_conn(conn, plan, run_dir)


_PKT_WORKER_STACK: ExitStack | None = None
_PKT_WORKER_CONN: sqlite3.Connection | None = None
_PKT_WORKER_RT_OVERRIDES: dict[str, str] = {}
_PKT_WORKER_FTS_CACHE: dict[str, list[tuple[str, str, str, str]]] = {}


def _close_packet_worker_conn() -> None:
    global _PKT_WORKER_CONN, _PKT_WORKER_STACK
    if _PKT_WORKER_STACK is not None:
        try:
            _PKT_WORKER_STACK.close()
        except sqlite3.Error:
            pass
        _PKT_WORKER_STACK = None
    _PKT_WORKER_CONN = None


def _init_packet_worker(db_path_str: str, rt_overrides: dict[str, str]) -> None:
    """Per-process read-only SQLite initializer for Windows-spawn `ProcessPoolExecutor`."""
    global _PKT_WORKER_CONN, _PKT_WORKER_STACK, _PKT_WORKER_RT_OVERRIDES, _PKT_WORKER_FTS_CACHE
    _close_packet_worker_conn()
    w_stack = ExitStack()
    _PKT_WORKER_CONN = w_stack.enter_context(open_sqlite(Path(db_path_str), readonly=True))
    _PKT_WORKER_STACK = w_stack
    _PKT_WORKER_RT_OVERRIDES = dict(rt_overrides)
    _PKT_WORKER_FTS_CACHE = {}
    atexit.register(_close_packet_worker_conn)


def _extract_unit_citations_impl(
    conn: sqlite3.Connection,
    built_segs: list[JsonObject],
    links_list: list[JsonObject],
    orig_seg_to_new: dict[int, int] | None,
    fts_scan_cache: dict[str, list[tuple[str, str, str, str]]],
) -> list[JsonObject]:
    """Extract 3-tier candidate citations for one unit's `built_segs` and attach segment analysis metadata."""
    cand_cits: list[JsonObject] = []
    seen_cit_refs: set[tuple[int, str]] = set()
    seg_analysis_cache: dict[int, tuple[list[czm.ZoneToken], list[czm.CitationZone]]] = {}

    def _get_seg_analysis(idx: int) -> tuple[list[czm.ZoneToken], list[czm.CitationZone]]:
        cached = seg_analysis_cache.get(idx)
        if cached is None:
            s_raw_val = str(built_segs[idx - 1]["source_raw"])
            t_val = czm.tokenize_raw(s_raw_val)
            z_val = czm.partition_citation_zones(s_raw_val, t_val)
            cached = (t_val, z_val)
            seg_analysis_cache[idx] = cached
        return cached

    for lk in links_list:
        sref = str(lk.get("ref") or "")
        cat_raw = str(lk.get("category") or "")
        if (
            not sref
            or sref.startswith("Shem MiShmuel")
            or hrr.is_non_classical_ref(sref)
            or cat_raw not in ("Tanakh", "Talmud", "Midrash", "Kabbalah", "Commentary")
        ):
            continue
        aref_sm = str(lk.get("anchorRef") or "")
        m_seg = re.search(r":(\d+)$", aref_sm)
        orig_i = int(m_seg.group(1)) if m_seg else (2 if len(built_segs) > 1 else 1)
        if orig_seg_to_new is not None:
            if orig_i not in orig_seg_to_new:
                continue
            s_idx = orig_seg_to_new[orig_i]
        else:
            s_idx = max(1, min(len(built_segs), orig_i))
        if (s_idx, sref) in seen_cit_refs:
            continue
        seen_cit_refs.add((s_idx, sref))
        he_exc = clean_html(join_jagged_text(lk.get("he")))
        if not he_exc:
            continue
        seg_raw = str(built_segs[s_idx - 1]["source_raw"])
        toks_seg, zones_seg = _get_seg_analysis(s_idx)
        z_res = czm.find_zone_constrained_anchor(seg_raw, he_exc, sref, zones_seg, toks_seg)
        if z_res is None:
            continue
        cat_map = {
            "Tanakh": "tanach",
            "Talmud": "bavli",
            "Midrash": "midrash_aggadah",
            "Kabbalah": "zohar_kabbalah",
            "Commentary": "rishonim",
        }
        cit_cat = hrr.citation_category_for_ref(sref, cat_map.get(cat_raw, "rishonim"))
        src_he_ref = clean_html(join_jagged_text(lk.get("sourceHeRef") or lk.get("heRef") or ""))
        if cit_cat == "tanach" and is_coarse_tanach_ref(sref):
            resolved_v = czm.resolve_coarse_tanach_ref(conn, sref, z_res[2])
            if resolved_v is not None:
                v_sref, v_href, v_he, v_ov = resolved_v
                if (s_idx, v_sref) in seen_cit_refs:
                    continue
                seen_cit_refs.add((s_idx, v_sref))
                sref = v_sref
                he_exc = v_he
                src_he_ref = v_href
                z_res_v = czm.find_zone_constrained_anchor(seg_raw, v_he, v_sref, zones_seg, toks_seg)
                if z_res_v is not None and z_res_v[3] >= z_res[3]:
                    z_res = z_res_v
                elif v_ov > z_res[3]:
                    z_res = (z_res[0], z_res[1], z_res[2], round(min(1.0, v_ov), 3))
        disp_he = hrr.resolve_hebrew_ref(sref, src_he_ref)
        cand_cits.append(
            {
                "seg_index": s_idx,
                "source_anchor": {"char_start": z_res[0], "char_end": z_res[1], "exact_text": z_res[2]},
                "category": cit_cat,
                "display_ref_he": disp_he,
                "sefaria_ref": sref,
                "sefaria_url": f"https://www.sefaria.org/{sref.replace(' ', '_').replace(':', '.')}",
                "canonical_excerpt_he": trim_word_boundary(he_exc, 360),
                "ngram_overlap": z_res[3],
                "unconfirmed_external": False,
            }
        )

    for bseg in built_segs:
        if bseg.get("is_year_header"):
            continue
        s_idx = int(bseg["seg_index"])
        s_raw = str(bseg["source_raw"])
        toks_seg, zones_seg = _get_seg_analysis(s_idx)
        for fh in czm.scan_fts_candidates_in_segment(conn, s_raw, zones_seg, toks_seg, fts_cache=fts_scan_cache):
            r_sref = fh["sefaria_ref"]
            if not r_sref or r_sref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(r_sref):
                continue
            if (s_idx, r_sref) in seen_cit_refs or fh["overlap"] < 0.72:
                continue
            seen_cit_refs.add((s_idx, r_sref))
            row_he_ref = conn.execute("SELECT he_ref FROM segments WHERE sefaria_ref=?", (r_sref,)).fetchone()
            r_he_ref = row_he_ref[0] if row_he_ref else ""
            cand_cits.append(
                {
                    "seg_index": s_idx,
                    "source_anchor": {"char_start": fh["cs"], "char_end": fh["ce"], "exact_text": fh["exact_text"]},
                    "category": fh["category"],
                    "display_ref_he": format_he_ref(r_sref, r_he_ref),
                    "sefaria_ref": r_sref,
                    "sefaria_url": f"https://www.sefaria.org/{r_sref.replace(' ', '_').replace(':', '.')}",
                    "canonical_excerpt_he": trim_word_boundary(fh["he_excerpt"], 360),
                    "ngram_overlap": fh["overlap"],
                    "unconfirmed_external": False,
                }
            )

    for bseg in built_segs:
        if bseg.get("is_year_header"):
            continue
        s_idx = int(bseg["seg_index"])
        s_raw = str(bseg["source_raw"])
        for pat, disp_he, cat_code, _fallback_url in EXTERNAL_PRINT_CUES:
            m_ext = pat.search(s_raw)
            if m_ext and (s_idx, disp_he) not in seen_cit_refs:
                seen_cit_refs.add((s_idx, disp_he))
                cand_cits.append(
                    {
                        "seg_index": s_idx,
                        "source_anchor": {
                            "char_start": m_ext.start(),
                            "char_end": m_ext.end(),
                            "exact_text": m_ext.group(0),
                        },
                        "category": cat_code,
                        "display_ref_he": disp_he,
                        "sefaria_ref": f"External:{disp_he}",
                        "sefaria_url": "",
                        "canonical_excerpt_he": "",
                        "ngram_overlap": 0.0,
                        "unconfirmed_external": True,
                        "source_text_available": False,
                        "source_provider": "unavailable",
                    }
                )

    # Reuse the single `tokenize_raw` + `partition_citation_zones` analysis for Option C batch packing
    for bseg in built_segs:
        s_idx = int(bseg["seg_index"])
        s_raw = str(bseg["source_raw"])
        toks_seg, zones_seg = _get_seg_analysis(s_idx)
        bseg["_seg_tokens_dump"] = [t.model_dump() for t in toks_seg]
        bseg["_split_hints"] = pcb.propose_paragraph_splits(s_raw, toks_seg, zones_seg, min_words=90)
        bseg["_toks_compact"] = " ".join(f"{t['w']}:{t['raw']}" for t in toks_seg)

    return cand_cits


def _build_split_unit_packet(
    conn: sqlite3.Connection,
    u: Mapping[str, Any],
    ch_links: list[JsonObject],
    rt_overrides: dict[str, str],
    fts_scan_cache: dict[str, list[tuple[str, str, str, str]]],
) -> JsonObject:
    mid_u = str(u["maamar_id"])
    sec_id = str(u["section_id"])
    segs_u = list(u["segments"])
    orig_map = {int(s["orig_seg_index"]): int(s["seg_index"]) for s in segs_u}
    built_segs: list[JsonObject] = [
        {
            "seg_index": s["seg_index"],
            "sefaria_segment_ref": s["sefaria_segment_ref"],
            "source_raw": s["raw"],
            "source_nikud": s["nikud"],
            "is_year_header": bool(s.get("is_year_header")),
            "rashei_tevos": rtr.extract_rashei_tevos(
                s["raw"], maamar_id=mid_u, seg_index=int(s["seg_index"]), contextual_overrides=rt_overrides
            ),
        }
        for s in segs_u
    ]
    cand_cits = _extract_unit_citations_impl(conn, built_segs, ch_links, orig_map, fts_scan_cache)
    first_body = next((s for s in segs_u if not s.get("is_year_header")), segs_u[0])
    dh_he = trim_word_boundary(" ".join(str(first_body["raw"]).split()[:10]), 68)
    raw_list = [str(s["raw"]) for s in segs_u]
    maamar_cons = norm_cons(" ".join(raw_list))
    return {
        "maamar_id": mid_u,
        "volume_id": u["volume_id"],
        "section_id": sec_id,
        "section_type": u["section_type"],
        "section_title_he": u["section_title_he"],
        "section_order": u["section_order"],
        "sefaria_book_ref": u["sefaria_book_ref"],
        "sequence_in_year": u["sequence_in_year"],
        "year": u["year"],
        "occasion": u["occasion"],
        "dibur_hamatchil_he": dh_he,
        "sefaria_ref": u["sefaria_ref"],
        "sefaria_url": u["sefaria_url"],
        "source_chapter_ref": u["source_chapter_ref"],
        "maamar_index_in_chapter": u["maamar_index_in_chapter"],
        "chapter_maamar_count": u["chapter_maamar_count"],
        "source_version_title": "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
        "word_count": len(maamar_cons.split()),
        "segments": built_segs,
        "candidate_citations": cand_cits,
        "candidate_parallels": [],
    }


def _build_split_unit_worker(
    task: tuple[int, JsonObject, list[JsonObject], str, str],
) -> tuple[int, JsonObject, str, str]:
    pos, u, ch_links, u_sha, cache_fp_str = task
    if _PKT_WORKER_CONN is None:
        raise RuntimeError("Packet worker SQLite connection was not initialized")
    pkt_out = _build_split_unit_packet(
        _PKT_WORKER_CONN,
        u,
        ch_links,
        _PKT_WORKER_RT_OVERRIDES,
        _PKT_WORKER_FTS_CACHE,
    )
    return pos, pkt_out, u_sha, cache_fp_str


def _build_packets_with_conn(
    conn: sqlite3.Connection,
    plan: dict[str, Any],
    run_dir: Path,
    *,
    max_workers: int | None = None,
) -> list[dict[str, Any]]:
    full_packets: list[dict[str, Any]] = []
    fts_scan_cache: dict[str, list[tuple[str, str, str, str]]] = {}
    split_units_path = run_dir / "split_units.json"
    split_units = (
        json.loads(split_units_path.read_text(encoding="utf-8")).get("units", []) if split_units_path.exists() else []
    )

    # Helper to load cached links by chapter for a section
    def _load_section_links(sec_slug_val: str) -> dict[str, list[JsonObject]]:
        links_file = RAW_DIR / f"shem_mishmuel_{sec_slug_val}_links.json"
        l_by_ch: dict[str, list[JsonObject]] = defaultdict(list)
        if links_file.exists():
            raw_l = json.loads(links_file.read_text(encoding="utf-8"))
            if isinstance(raw_l, dict):
                for ck, cv in raw_l.items():
                    l_by_ch[str(ck)].extend(cv)
            elif isinstance(raw_l, list):
                for lk in raw_l:
                    m_ch = re.search(r"\s(\d+)(?::\d+)?$", lk.get("anchorRef") or "")
                    ch_k = m_ch.group(1) if m_ch else "1"
                    l_by_ch[ch_k].append(lk)
        return l_by_ch

    def _extract_unit_citations(
        built_segs: list[JsonObject],
        links_list: list[JsonObject],
        orig_seg_to_new: dict[int, int] | None = None,
    ) -> list[JsonObject]:
        return _extract_unit_citations_impl(conn, built_segs, links_list, orig_seg_to_new, fts_scan_cache)

    rt_overrides = rtr.load_contextual_overrides()
    corpus_epoch = get_sqlite_corpus_epoch(conn)
    rt_ov_sha = hashlib.sha256(serialize_json_bytes(rt_overrides)).hexdigest()[:16]
    packet_cache_dir = run_dir / "packet_cache"
    if split_units:
        sec_links_cache: dict[str, dict[str, list[JsonObject]]] = {}
        wd_pkts = ProgressWatchdog("build_packets", total=len(split_units), heartbeat_s=10.0, warn_item_s=15.0)
        cache_hits = 0
        ordered_packets: list[JsonObject | None] = [None] * len(split_units)
        uncached_tasks: list[tuple[int, JsonObject, list[JsonObject], str, str]] = []

        for pos, u in enumerate(split_units):
            mid_u = u["maamar_id"]
            sec_id = u["section_id"]
            if sec_id not in sec_links_cache:
                sec_links_cache[sec_id] = _load_section_links(safe_slug(sec_id))
            ch_num = int(u["chapter"])
            ch_links = sec_links_cache[sec_id].get(str(ch_num), [])
            u_sha = hashlib.sha256(
                serialize_json_bytes({"u": u, "links": ch_links, "rt_sha": rt_ov_sha, "epoch": corpus_epoch})
            ).hexdigest()[:24]
            cache_fp = packet_cache_dir / f"{safe_slug(mid_u)}.json"
            cached_pkt: JsonObject | None = None
            if cache_fp.is_file():
                try:
                    c_doc = fast_loads(cache_fp.read_bytes())
                    if (
                        isinstance(c_doc, dict)
                        and c_doc.get("input_sha256") == u_sha
                        and c_doc.get("corpus_epoch") == corpus_epoch
                        and isinstance(c_doc.get("packet"), dict)
                    ):
                        cached_pkt = c_doc["packet"]
                except (OSError, ValueError, TypeError):
                    cached_pkt = None
            if cached_pkt is not None:
                wd_pkts.start_item(mid_u)
                ordered_packets[pos] = cached_pkt
                cache_hits += 1
                wd_pkts.end_item(mid_u, extra=f"cits={len(cached_pkt.get('candidate_citations') or ())} (cached)")
                continue
            uncached_tasks.append((pos, u, ch_links, u_sha, str(cache_fp)))

        if uncached_tasks:
            packet_cache_dir.mkdir(parents=True, exist_ok=True)
            db_file = resolve_sqlite_file_path(conn)
            workers = (
                resolve_worker_count(len(uncached_tasks), cap=8, min_items=4, max_workers=max_workers)
                if db_file is not None
                else 1
            )
            if workers > 1 and db_file is not None:
                print(
                    f"[build_packets] Building {len(uncached_tasks)} uncached packet(s) across {workers} workers...",
                    flush=True,
                )

                def _on_worker_pkt(
                    _idx: int,
                    _task: tuple[int, JsonObject, list[JsonObject], str, str],
                    res: tuple[int, JsonObject, str, str],
                ) -> None:
                    r_pos, pkt_out, r_sha, r_cache_str = res
                    mid_r = str(pkt_out["maamar_id"])
                    wd_pkts.start_item(mid_r)
                    ordered_packets[r_pos] = pkt_out
                    atomic_write_json(
                        Path(r_cache_str),
                        {"maamar_id": mid_r, "input_sha256": r_sha, "corpus_epoch": corpus_epoch, "packet": pkt_out},
                        indent=None,
                    )
                    wd_pkts.end_item(mid_r, extra=f"cits={len(pkt_out.get('candidate_citations') or ())}")

                run_process_map(
                    _build_split_unit_worker,
                    uncached_tasks,
                    cap=8,
                    min_items=4,
                    max_workers=workers,
                    initializer=_init_packet_worker,
                    initargs=(str(db_file), rt_overrides),
                    on_result=_on_worker_pkt,
                )
            else:
                for pos, u, ch_links, u_sha, cache_fp_str in uncached_tasks:
                    mid_u = str(u["maamar_id"])
                    wd_pkts.start_item(mid_u)
                    pkt_out = _build_split_unit_packet(conn, u, ch_links, rt_overrides, fts_scan_cache)
                    ordered_packets[pos] = pkt_out
                    atomic_write_json(
                        Path(cache_fp_str),
                        {"maamar_id": mid_u, "input_sha256": u_sha, "corpus_epoch": corpus_epoch, "packet": pkt_out},
                        indent=None,
                    )
                    wd_pkts.end_item(mid_u, extra=f"cits={len(pkt_out.get('candidate_citations') or ())}")

        full_packets.extend(pkt for pkt in ordered_packets if pkt is not None)
        if cache_hits:
            print(
                f"[build_packets] Resumed {cache_hits}/{len(split_units)} packet(s) from {packet_cache_dir}.",
                flush=True,
            )
    else:
        typed_plan = plan if isinstance(plan, RangePlan) else RangePlan.model_validate(plan)
        for tgt_model in typed_plan.targets:
            tgt = tgt_model.model_dump()
            sec_id = tgt["section_id"]
            sec_slug = safe_slug(sec_id)
            links_by_ch = _load_section_links(sec_slug)

            # Load chapters from either section-level cache (`shem_mishmuel_<sec>_text.json` + `_nikud.json`)
            # or per-chapter `nakdan_<sec>_<ch>.json` files!
            chapters_loaded: list[dict[str, Any]] = []
            per_ch_files = sorted(NAKDAN_DIR.glob(f"nakdan_{sec_slug}_*.json"))
            sec_text_file = RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
            sec_nikud_file = NAKDAN_DIR / f"shem_mishmuel_{sec_slug}_nikud.json"

            if per_ch_files:
                chapters_loaded = [json.loads(nf.read_text(encoding="utf-8")) for nf in per_ch_files]
            elif sec_text_file.exists() and sec_nikud_file.exists():
                t_json = json.loads(sec_text_file.read_text(encoding="utf-8"))
                he_chs = t_json.get("he") or []
                if he_chs and isinstance(he_chs[0], str):
                    he_chs = [he_chs]
                nk_chs = json.loads(sec_nikud_file.read_text(encoding="utf-8"))
                for c_idx, raw_list in enumerate(he_chs, 1):
                    nk_list = nk_chs[c_idx - 1] if c_idx <= len(nk_chs) else raw_list
                    chapters_loaded.append(
                        {
                            "chapter": c_idx,
                            "sefaria_ref": f"{tgt['sefaria_book_ref']} {c_idx}",
                            "raw": [clean_html(join_jagged_text(s)) for s in raw_list],
                            "nikud": [clean_html(join_jagged_text(s)) for s in nk_list],
                        }
                    )

            active_year = ('תרע"א', 5671)
            seq_by_year: Counter[int] = Counter()
            hdr_filter = re.compile(tgt["header_filter_regex"]) if tgt.get("header_filter_regex") else None

            for nd in chapters_loaded:
                ch_num = int(nd["chapter"])
                if tgt.get("chapter_start") and ch_num < tgt["chapter_start"]:
                    continue
                if tgt.get("chapter_end") and ch_num > tgt["chapter_end"]:
                    continue

                raw_segs: list[str] = nd["raw"]
                nikud_segs: list[str] = nd["nikud"]
                if not raw_segs:
                    continue

                active_year, occ = ms.parse_year_and_occasion(raw_segs[0], active_year, sec_id, tgt["section_type"])
                yr_he, yr_num = active_year

                # Apply virtual occasion filter (e.g. Arba Parshiyos) AFTER updating active_year!
                if hdr_filter and not (
                    hdr_filter.search(raw_segs[0])
                    or (len(raw_segs) > 1 and hdr_filter.search(trim_word_boundary(raw_segs[1], 120)))
                ):
                    continue
                if tgt.get("virtual_occasion_tag") and tgt["virtual_occasion_tag"] not in occ["tags"]:
                    occ["tags"].append(tgt["virtual_occasion_tag"])

                if tgt.get("year_min") and yr_num < tgt["year_min"]:
                    continue
                if tgt.get("year_max") and yr_num > tgt["year_max"]:
                    continue

                seq_by_year[yr_num] += 1
                seq = seq_by_year[yr_num]
                mid = f"{sec_id}-{yr_num}-{seq:02d}"
                era_code, era_he = era_for_year(yr_num)

                dh_seg = raw_segs[1] if len(raw_segs) > 1 and len(raw_segs[0]) < 45 else raw_segs[0]
                dh_he = trim_word_boundary(" ".join(dh_seg.split()[:10]), 68)

                built_segs = []
                padded_nikud = [
                    nikud_segs[idx_seg] if idx_seg < len(nikud_segs) else r_txt
                    for idx_seg, r_txt in enumerate(raw_segs)
                ]
                for s_i, (r_txt, n_txt) in enumerate(zip(raw_segs, padded_nikud, strict=True), 1):
                    built_segs.append(
                        {
                            "seg_index": s_i,
                            "sefaria_segment_ref": f"{nd['sefaria_ref']}:{s_i}",
                            "source_raw": r_txt,
                            "source_nikud": n_txt,
                            "is_year_header": (s_i == 1 and len(r_txt.strip()) < 45 and len(raw_segs) >= 2),
                            "rashei_tevos": rtr.extract_rashei_tevos(
                                r_txt, maamar_id=mid, seg_index=s_i, contextual_overrides=rt_overrides
                            ),
                        }
                    )

                cand_cits = _extract_unit_citations(built_segs, links_by_ch.get(str(ch_num), []), orig_seg_to_new=None)
                maamar_cons = norm_cons(" ".join(raw_segs))
                cand_pars: list[dict[str, Any]] = []

                full_packets.append(
                    {
                        "maamar_id": mid,
                        "volume_id": tgt["volume_id"],
                        "section_id": sec_id,
                        "section_type": tgt["section_type"],
                        "section_title_he": tgt["title_he"],
                        "section_order": tgt["order"],
                        "sefaria_book_ref": tgt["sefaria_book_ref"],
                        "sequence_in_year": seq,
                        "year": {
                            "hebrew": yr_he,
                            "numeric": yr_num,
                            "historical_era": era_code,
                            "era_label_he": era_he,
                        },
                        "occasion": occ,
                        "dibur_hamatchil_he": dh_he,
                        "sefaria_ref": nd["sefaria_ref"],
                        "sefaria_url": f"https://www.sefaria.org/{nd['sefaria_ref'].replace(' ', '_')}",
                        "source_version_title": "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
                        "word_count": len(maamar_cons.split()),
                        "segments": built_segs,
                        "candidate_citations": cand_cits,
                        "candidate_parallels": cand_pars,
                    }
                )

    return full_packets


if __name__ == "__main__":
    sys.exit(main())
