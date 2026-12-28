#!/usr/bin/env python3
"""Retroactive Cross-Shard Citation Backfiller & Secondary-Witness Archiver.

Upgrades earlier imported *Shem MiShmuel* shards whenever later discoveries, newly
indexed whole works (e.g. *Tur*, *Siddur*, *Midrash Tanchuma*, *Teshuvot haRashba*),
or learned `paraphrase_bridges` reveal:
  1. Previously unavailable (`source_text_available == False` / `External:...`)
     citations whose primary canonical source is now in `local_db/sefaria.sqlite`,
  2. Unlinked explicit or anaphoric references (`ברש\"י שם`, `והרשב\"א בתשובה ח\"ד`),
  3. Secondary Tier >= 4 witnesses hijacking an earlier Tier 1-3 primary quote —
     upgrading the inline citation to the primary root AND archiving the displaced
     secondary witness into `local_db/citation_graph.sqlite` for the Citation Drawer
     ("מפרשים בכיוון דומה").
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_zone_matcher as czm
import hebrew_ref_resolver as hrr
import shard_finalizer as sf
import source_license_resolver as slr
import unresolved_sources_store as uss
from smlib import citation_graph as cg
from smlib.audits_store import load_audits_doc, save_sharded_audits
from smlib.blind import GateError
from smlib.chronology import TIER_EARLY_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
from smlib.citation_scorer import CitationCorpusContext
from smlib.corpus_quote_memory import _tokenize_with_spans, load_corpus_quote_memory
from smlib.io import (
    atomic_write_json,
    ensure_utf8_stdio,
    fast_loads,
    open_sqlite,
    sqlite_corpus_write_tx,
)
from smlib.schemas import resolve_run_scope
from smlib.logging_utils import get_logger
from smlib.works_registry import get_works_registry

DATA_DIR = ROOT / "data"
MAAMARIM_DIR = DATA_DIR / "maamarim"
DEFAULT_DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

log = get_logger("backfill_discovered_citations")


_ANCESTOR_BRIDGE_CACHE: dict[tuple[str, int, str], tuple[str, float] | None] = {}


def _cached_primary_ancestor(sqlite_cur: sqlite3.Cursor, exact: str) -> tuple[str, float] | None:
    from smlib.io import get_sqlite_corpus_epoch

    conn = sqlite_cur.connection
    db_file = ""
    try:
        for row_db in conn.execute("PRAGMA database_list").fetchall():
            if str(row_db[1]) == "main":
                db_file = str(row_db[2] or "").strip()
                break
    except sqlite3.Error:
        db_file = ""
    if not db_file or db_file == ":memory:":
        anc_nc = czm.trace_primary_ancestor_from_late_hits(sqlite_cur, exact, "")
        return (str(anc_nc[0]), float(anc_nc[4])) if anc_nc is not None else None
    epoch = get_sqlite_corpus_epoch(conn)
    key = (db_file, epoch, czm.norm_cons(exact))
    if key in _ANCESTOR_BRIDGE_CACHE:
        return _ANCESTOR_BRIDGE_CACHE[key]
    anc = czm.trace_primary_ancestor_from_late_hits(sqlite_cur, exact, "")
    val = (str(anc[0]), float(anc[4])) if anc is not None else None
    if len(_ANCESTOR_BRIDGE_CACHE) > 4096:
        _ANCESTOR_BRIDGE_CACHE.clear()
    _ANCESTOR_BRIDGE_CACHE[key] = val
    return val


def _try_upgrade_unavailable_via_bridge(
    doc: dict[str, Any],
    sqlite_cur: sqlite3.Cursor,
    graph_conn: sqlite3.Connection,
    lic_resolver: slr.SourceLicenseResolver,
) -> bool:
    """Resolve unavailable/external citations against newly indexed SQLite works or paraphrase bridges."""
    reg = get_works_registry()
    changed = False
    for cit in doc.get("citations") or []:
        sref = str(cit.get("sefaria_ref") or "").strip()
        is_otzaria_fallback = sref.startswith("Otzaria:")
        if cit.get("source_text_available", True) and not reg.is_external_ref(sref) and not is_otzaria_fallback:
            continue
        exact = str((cit.get("source_anchor") or {}).get("exact_text") or "").strip()
        if len(exact) < 6:
            continue

        cand_ref = ""
        stem_cnt = len(set(cg.content_stems(exact)))
        # 1. Check paraphrase bridge learned from other shards (>=3 unique content stems required)
        if stem_cnt >= cg.MIN_BRIDGE_CONTENT_STEMS:
            br = cg.lookup_paraphrase_bridge(graph_conn, exact)
            if br is not None:
                cand_ref = str(br.get("canonical_ref") or "").strip()

        # 2. Check Tier 1-3 ancestor in newly indexed SQLite corpus (skip Arizal & Tier >= 4 print works)
        old_tier, _ = classify_witness_chronology(sref, str(cit.get("category") or ""))
        has_arizal = any(marker in sref for marker in ('האר"י', "האר״י", 'אריז"ל', "אריז״ל"))
        if (
            not cand_ref
            and stem_cnt >= cg.MIN_BRIDGE_CONTENT_STEMS
            and old_tier < TIER_EARLY_ACHARONIM
            and not has_arizal
        ):
            anc_hit = _cached_primary_ancestor(sqlite_cur, exact)
            if anc_hit is not None and anc_hit[1] >= 0.78:
                cand_ref = anc_hit[0]

        # 3. Upgrade Otzaria Rashi/Bavli fallback to newly indexed `Rashi on <Tractate>` in Sefaria SQLite
        if not cand_ref and is_otzaria_fallback and ("רשי" in sref or 'רש"י' in sref):
            probes = [w for w in czm.norm_cons(exact).split() if len(w) >= 3 and w not in czm.STOPWORDS_HE][:3]
            if len(probes) >= 2:
                try:
                    rows_r = sqlite_cur.execute(
                        """
                        SELECT s.sefaria_ref, s.he_text
                        FROM segments_fts f
                        JOIN segments s ON s.rowid = f.rowid
                        WHERE f.he_consonants MATCH ?
                          AND s.sefaria_ref LIKE 'Rashi on %'
                          AND s.word_count <= 2500
                        LIMIT 15
                        """,
                        (" ".join(f'"{p}"' for p in probes),),
                    ).fetchall()
                except sqlite3.Error:
                    rows_r = []
                best_r = max(
                    ((czm.asymmetric_word_overlap(exact, str(ht or "")), str(sr)) for sr, ht in rows_r if ht),
                    default=(0.0, ""),
                )
                if best_r[0] >= 0.65:
                    cand_ref = best_r[1]

        if not cand_ref:
            continue
        row = sqlite_cur.execute(
            """
            SELECT sefaria_ref, sefaria_url, category, he_text,
                   COALESCE(NULLIF(he_ref, ''), '')
            FROM segments WHERE sefaria_ref = ?
            """,
            (cand_ref,),
        ).fetchone()
        if not row or not row[3]:
            continue
        new_ref, new_url, new_cat_raw, new_he, new_href = row
        ov_new = max(
            czm.asymmetric_word_overlap(exact, str(new_he)),
            czm._proclitic_stem_overlap(exact, str(new_he)),
        )
        if ov_new < 0.45:
            continue
        canon_cat = hrr.citation_category_for_ref(new_ref, str(new_cat_raw or ""))
        try:
            disp_he = hrr.resolve_hebrew_ref(new_ref, str(new_href or cit.get("display_ref_he") or new_ref))
        except (ValueError, sqlite3.Error):
            disp_he = str(new_href or new_ref)
        cit["sefaria_ref"] = new_ref
        cit["sefaria_url"] = str(new_url or f"https://www.sefaria.org/{new_ref.replace(' ', '_').replace(':', '.')}")
        cit["category"] = canon_cat
        cit["display_ref_he"] = disp_he
        cit["source_text_available"] = True
        cit["source_provider"] = "sefaria"
        cit.pop("unresolved_source_id", None)
        cit["canonical_excerpt_he"] = ccb._center_excerpt_for_anchor(str(new_he), exact, max_len=560)
        ver = cit.setdefault("verification", {})
        ver["status"] = (
            "verified_exact" if czm.asymmetric_word_overlap(exact, str(new_he)) >= 0.85 else "verified_paraphrase"
        )
        lic_meta = lic_resolver.resolve("sefaria", sefaria_ref=new_ref, sefaria_url=cit["sefaria_url"])
        for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
            if lic_meta.get(lk):
                cit[lk] = lic_meta[lk]
        changed = True
    return changed


def _has_explicit_secondary_cue(cit: dict[str, Any], seg_raw: str) -> bool:
    """Return True if context explicitly names a secondary work or commentary (never overwrite with primary)."""
    if str(cit.get("citation_mode") or "") == "explicit_locus":
        return True
    sa = cit.get("source_anchor") or {}
    cs = int(sa.get("char_start") or 0)
    ce = int(sa.get("char_end") or 0)
    win = seg_raw[max(0, cs - 80) : min(len(seg_raw), ce + 25)] if seg_raw else ""
    if not win:
        return False
    disp = str(cit.get("display_ref_he") or "").strip()
    work_he, _, _, _ = uss.parse_work_and_locus(disp, list(cit.get("requested_refs") or []))
    cand_names: list[str] = []
    if work_he:
        cand_names.append(work_he)
    reg = get_works_registry()
    for ent in reg.by_id.values():
        if ent.is_umbrella:
            continue
        names = [ent.sefer_he, *ent.aliases_he, *ent.external_work_he_aliases]
        if work_he and work_he in names:
            cand_names.extend(nm for nm in names if nm and len(nm) >= 3)
            break
    win_clean = czm.norm_cons(win)
    for nm in cand_names:
        nm_c = czm.norm_cons(nm)
        if len(nm_c) >= 3 and nm_c in win_clean:
            return True
    matched_cue = str(cit.get("matched_cue") or "").strip()
    return bool(matched_cue and czm.norm_cons(matched_cue) in win_clean)


def canonicalize_shard_witnesses_from_memory(
    doc: dict[str, Any],
    *,
    memory_doc: dict[str, Any],
    sqlite_cur: sqlite3.Cursor,
    graph_conn: sqlite3.Connection,
    lic_resolver: slr.SourceLicenseResolver,
    audits_by_id: dict[str, dict[str, Any]],
    dry_run: bool = False,
) -> dict[str, Any]:
    """Upgrade secondary-witness citations matching primary quote-memory witnesses; archive displaced Tier >= 4."""
    entries = memory_doc.get("entries") or []
    wmap = memory_doc.get("witness_canonical_map") or {}
    if not entries and not wmap:
        return {"canonicalized": 0, "archived": 0, "canonicalized_cids": []}

    entries_by_sec: dict[str, list[tuple[str, set[str]]]] = {}
    for ent in entries:
        p_ref = str(ent.get("sefaria_ref") or "").strip()
        stems = {str(s) for s in (ent.get("stems") or []) if s}
        if not p_ref or len(stems) < 2:
            continue
        for sec_r in ent.get("canonical_over_refs") or []:
            entries_by_sec.setdefault(str(sec_r), []).append((p_ref, stems))

    reg = get_works_registry()
    cat_prio = {c.citation_category: c.priority for c in reg.corpora.values()}
    segs_by_idx = {int(s["seg_index"]): s for s in (doc.get("segments") or []) if s.get("seg_index") is not None}

    canonicalized = 0
    archived = 0
    canonicalized_cids: list[str] = []
    graph_mutated = False

    for cit in doc.get("citations") or []:
        if cit.get("source_provider", "sefaria") != "sefaria" or not cit.get("source_text_available", True):
            continue
        cur_ref = str(cit.get("sefaria_ref") or "").strip()
        if not cur_ref:
            continue
        seg_raw = str((segs_by_idx.get(int(cit.get("seg_index") or 0)) or {}).get("source_raw") or "")
        if _has_explicit_secondary_cue(cit, seg_raw):
            continue
        sa = cit.get("source_anchor") or {}
        exact_txt = str(sa.get("exact_text") or "").strip()
        if not exact_txt:
            continue

        cur_tier, _ = classify_witness_chronology(cur_ref, str(cit.get("category") or ""))
        cur_prio = cat_prio.get(str(cit.get("category") or ""), 99)

        target_ref = ""
        ex_stems = {st for _, _, _, st in _tokenize_with_spans(exact_txt) if st} | ccb._stem_set_for_text(exact_txt)
        for cand_p, req_stems in entries_by_sec.get(cur_ref, []):
            if len(req_stems & ex_stems) >= min(len(req_stems), 2):
                target_ref = cand_p
                break
        if not target_ref and cur_ref in wmap and cur_tier >= TIER_EARLY_ACHARONIM:
            target_ref = str(wmap[cur_ref] or "").strip()
        if not target_ref or target_ref == cur_ref:
            continue

        row = sqlite_cur.execute(
            "SELECT sefaria_ref, sefaria_url, category, he_text, he_ref FROM segments WHERE sefaria_ref=?",
            (target_ref,),
        ).fetchone()
        if not row:
            continue
        t_ref, t_url, t_cat, t_he, t_href = row
        norm_cat = hrr.citation_category_for_ref(t_ref, t_cat or "")
        t_tier, _ = classify_witness_chronology(t_ref, norm_cat)
        t_prio = cat_prio.get(norm_cat, 99)
        if t_tier > TIER_RISHONIM or (t_tier, t_prio) >= (cur_tier, cur_prio):
            continue
        if czm.asymmetric_word_overlap(exact_txt, str(t_he or "")) < 0.45:
            continue

        old_disp = str(cit.get("display_ref_he") or cur_ref)
        cit["sefaria_ref"] = t_ref
        if t_url:
            cit["sefaria_url"] = t_url
            cit["source_url"] = t_url
        cit["category"] = norm_cat
        try:
            cit["display_ref_he"] = hrr.resolve_hebrew_ref(t_ref, t_href or t_ref)
        except Exception:
            cit["display_ref_he"] = str(t_href or t_ref)
        cit["canonical_excerpt_he"] = ccb._center_excerpt_for_anchor(str(t_he or ""), exact_txt, max_len=560)
        cit.pop("quote_spans", None)

        aid = str((cit.get("verification") or {}).get("audit_id") or "")
        if aid and aid in audits_by_id:
            aud = audits_by_id[aid]
            aud.setdefault("blind_inputs", {})["candidate_sefaria_ref"] = t_ref
            aud["verdict"] = "accepted"

        canonicalized += 1
        cid_val = str(cit.get("citation_id") or "")
        if cid_val:
            canonicalized_cids.append(cid_val)
        if cur_tier >= TIER_EARLY_ACHARONIM:
            if not dry_run:
                cg.upsert_graph_node(
                    graph_conn,
                    ref_key=t_ref,
                    node_kind="canonical_source",
                    source_table="segments",
                    display_ref_he=str(cit["display_ref_he"] or t_ref),
                    category=norm_cat,
                    chronology_tier=t_tier,
                )
                cg.upsert_graph_node(
                    graph_conn,
                    ref_key=cur_ref,
                    node_kind="expounder",
                    source_table="segments",
                    display_ref_he=old_disp,
                    chronology_tier=cur_tier,
                )
                cg.upsert_graph_edge(
                    graph_conn,
                    base_ref=t_ref,
                    related_ref=cur_ref,
                    edge_kind="expounds_primary",
                )
                cg.upsert_paraphrase_bridge(
                    graph_conn,
                    phrase_text=exact_txt,
                    canonical_ref=t_ref,
                    alt_refs=[cur_ref],
                    source_origin="quote_memory_canonicalization",
                )
                graph_mutated = True
            archived += 1

    if canonicalized > 0:
        slr.enrich_shard_licenses(doc, lic_resolver)
    if graph_mutated and not dry_run:
        with sqlite_corpus_write_tx(graph_conn):
            pass
    return {"canonicalized": canonicalized, "archived": archived, "canonicalized_cids": canonicalized_cids}


def backfill_shard_citations(
    doc: dict[str, Any],
    *,
    sqlite_cur: sqlite3.Cursor,
    sqlite_conn: sqlite3.Connection,
    graph_conn: sqlite3.Connection,
    audits_by_id: dict[str, dict[str, Any]],
    lic_resolver: slr.SourceLicenseResolver,
    ctx: CitationCorpusContext,
    memory_doc: dict[str, Any] | None = None,
    close_spans: bool = True,
    re_score: bool = False,
    dry_run: bool = False,
    finalize_unchanged: bool = True,
) -> dict[str, Any]:
    """Run deterministic upgrades + primary-source discovery on one shard and update graph bridges."""
    before_map: dict[str, tuple[str, int, int, int, int, str, str, bool]] = {}
    for c in doc.get("citations") or []:
        cid = str(c.get("citation_id") or "")
        sref = str(c.get("sefaria_ref") or "").strip()
        sa = c.get("source_anchor") or {}
        tier, _ = classify_witness_chronology(sref, str(c.get("category") or ""))
        before_map[cid] = (
            sref,
            tier,
            int(c.get("seg_index") or 0),
            int(sa.get("char_start") or 0),
            int(sa.get("char_end") or 0),
            str(sa.get("exact_text") or ""),
            str(c.get("display_ref_he") or ""),
            bool(c.get("source_text_available", True)),
        )

    ch_bridge = _try_upgrade_unavailable_via_bridge(doc, sqlite_cur, graph_conn, lic_resolver)
    mem_res = (
        canonicalize_shard_witnesses_from_memory(
            doc,
            memory_doc=memory_doc,
            sqlite_cur=sqlite_cur,
            graph_conn=graph_conn,
            lic_resolver=lic_resolver,
            audits_by_id=audits_by_id,
            dry_run=dry_run,
        )
        if memory_doc is not None
        else {"canonicalized": 0, "archived": 0, "canonicalized_cids": []}
    )
    mem_cids = set(mem_res.get("canonicalized_cids") or [])
    ch_mem = int(mem_res["canonicalized"]) > 0
    ch_backfill = (
        ccb.backfill_known_distinctive_citations(
            doc,
            sqlite_cur,
            audits_by_id=audits_by_id,
            lic_resolver=lic_resolver,
            memory_doc=memory_doc,
        )
        if memory_doc is not None
        else False
    )
    post_upgrade_refs = {
        str(c.get("citation_id") or ""): str(c.get("sefaria_ref") or "").strip() for c in doc.get("citations") or []
    }
    if finalize_unchanged or ch_bridge or ch_mem or ch_backfill or re_score:
        fin_res = sf.finalize_shard(
            doc,
            sqlite_cur=sqlite_cur,
            sqlite_conn=sqlite_conn,
            audits_by_id=audits_by_id,
            lic_resolver=lic_resolver,
            ctx=ctx,
            close_spans=close_spans,
            create_editorial_if_missing=False,
            re_score=bool(ch_bridge or ch_mem or ch_backfill or re_score),
        )
    else:
        fin_res = {"changed": False, "chains_changed": False, "rescored": False, "highlighted": 0}

    after_cits = doc.get("citations") or []
    before_cnt = len(before_map)
    after_by_id = {str(c.get("citation_id") or ""): c for c in after_cits}
    after_by_seg: dict[int, list[tuple[int, int, str, int, bool]]] = {}
    for c in after_cits:
        a_ref = str(c.get("sefaria_ref") or "").strip()
        a_tier, _ = classify_witness_chronology(a_ref, str(c.get("category") or ""))
        a_avail = bool(c.get("source_text_available", True))
        seg_idx = int(c.get("seg_index") or 0)
        for anc in [c.get("source_anchor"), *(c.get("extra_anchors") or [])]:
            if isinstance(anc, dict):
                after_by_seg.setdefault(seg_idx, []).append(
                    (int(anc.get("char_start") or 0), int(anc.get("char_end") or 0), a_ref, a_tier, a_avail)
                )

    unexplained_drops = 0
    for cid, (old_ref, old_tier, si, ocs, oce, _exact_txt, _old_disp, old_avail) in before_map.items():
        if cid in after_by_id:
            continue
        post_ref = post_upgrade_refs.get(cid, "")
        explained = any(
            max(ocs, acs) < min(oce, ace)
            and (
                (bool(old_ref) and a_ref == old_ref)
                or (bool(post_ref) and a_ref == post_ref)
                or (bool(a_ref) and a_tier <= TIER_RISHONIM and a_tier <= old_tier)
                or ((not old_avail) and a_avail)
            )
            for acs, ace, a_ref, a_tier, a_avail in after_by_seg.get(si, [])
        )
        if not explained:
            unexplained_drops += 1

    if before_cnt >= 8 and unexplained_drops >= 2 and (unexplained_drops / before_cnt) > 0.02:
        raise GateError(
            f"Backfill drop circuit-breaker tripped on {doc.get('maamar_id')}: "
            f"dropped {unexplained_drops}/{before_cnt} unexplained ({unexplained_drops / before_cnt:.1%}) > 2.0%"
        )

    # Index overlapping surviving primary citations per segment for archiving displaced Tier >= 4 hits
    primary_by_seg: dict[int, list[tuple[int, int, str, str]]] = {}
    for c in after_cits:
        sref = str(c.get("sefaria_ref") or "").strip()
        tier, _ = classify_witness_chronology(sref, str(c.get("category") or ""))
        if sref and tier <= TIER_RISHONIM:
            sa = c.get("source_anchor") or {}
            primary_by_seg.setdefault(int(c.get("seg_index") or 0), []).append(
                (
                    int(sa.get("char_start") or 0),
                    int(sa.get("char_end") or 0),
                    sref,
                    str(c.get("display_ref_he") or sref),
                )
            )

    upgraded = mem_res["canonicalized"]
    archived_expounders = mem_res["archived"]
    bridges_recorded = 0
    graph_mutated = False

    for cid, (old_ref, old_tier, si, ocs, oce, exact_txt, old_disp, _old_avail) in before_map.items():
        if not old_ref or cid in mem_cids:
            continue
        after = after_by_id.get(cid)
        if after is not None:
            new_ref = str(after.get("sefaria_ref") or "").strip()
            new_tier, _ = classify_witness_chronology(new_ref, str(after.get("category") or ""))
            if new_ref and new_ref != old_ref and new_tier <= TIER_RISHONIM:
                upgraded += 1
                if old_tier >= TIER_EARLY_ACHARONIM:
                    if not dry_run:
                        cg.upsert_graph_node(
                            graph_conn,
                            ref_key=new_ref,
                            node_kind="canonical_source",
                            source_table="segments",
                            display_ref_he=str(after.get("display_ref_he") or new_ref),
                            category=str(after.get("category") or ""),
                            chronology_tier=new_tier,
                        )
                        cg.upsert_graph_node(
                            graph_conn,
                            ref_key=old_ref,
                            node_kind="expounder",
                            source_table="segments",
                            display_ref_he=old_disp or old_ref,
                            category="",
                            chronology_tier=old_tier,
                        )
                        cg.upsert_graph_edge(
                            graph_conn,
                            base_ref=new_ref,
                            related_ref=old_ref,
                            edge_kind="expounds_primary",
                        )
                        graph_mutated = True
                    archived_expounders += 1
                if exact_txt:
                    if not dry_run:
                        cg.upsert_paraphrase_bridge(
                            graph_conn,
                            phrase_text=exact_txt,
                            canonical_ref=new_ref,
                            alt_refs=[old_ref] if old_ref != new_ref else (),
                            source_origin="backfill",
                        )
                        graph_mutated = True
                    bridges_recorded += 1
        elif old_tier >= TIER_EARLY_ACHARONIM:
            # Displaced secondary citation: archive into citation_graph if overlapping a surviving primary citation
            for pcs, pce, p_ref, p_disp in primary_by_seg.get(si, []):
                if max(ocs, pcs) < min(oce, pce):
                    if not dry_run:
                        cg.upsert_graph_node(
                            graph_conn,
                            ref_key=p_ref,
                            node_kind="canonical_source",
                            source_table="segments",
                            display_ref_he=p_disp or p_ref,
                            chronology_tier=classify_witness_chronology(p_ref, "")[0],
                        )
                        cg.upsert_graph_node(
                            graph_conn,
                            ref_key=old_ref,
                            node_kind="expounder",
                            source_table="segments",
                            display_ref_he=old_disp or old_ref,
                            chronology_tier=old_tier,
                        )
                        cg.upsert_graph_edge(
                            graph_conn,
                            base_ref=p_ref,
                            related_ref=old_ref,
                            edge_kind="expounds_primary",
                        )
                        graph_mutated = True
                    archived_expounders += 1
                    break

    if graph_mutated and not dry_run:
        with sqlite_corpus_write_tx(graph_conn):
            pass

    return {
        "changed": bool(ch_bridge or ch_mem or ch_backfill or fin_res["changed"]),
        "upgraded": upgraded,
        "archived_expounders": archived_expounders,
        "bridges_recorded": bridges_recorded,
        "added_or_removed": len(after_cits) - len(before_map),
    }


def _resolve_target_shards(
    *,
    run_dir: Path | None,
    all_shards: bool,
    maamarim_dir: Path,
) -> list[Path]:
    if all_shards:
        return sorted(maamarim_dir.glob("*/*.json"))
    if run_dir is None:
        return []
    return list(resolve_run_scope(run_dir, maamarim_dir).shard_paths)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Retroactively upgrade and backfill citations across Shem MiShmuel shards")
    ap.add_argument("--run-dir", default="", help="Run directory containing range_plan.json")
    ap.add_argument("--all-shards", action="store_true", help="Process all shards under data/maamarim/")
    ap.add_argument("--dry-run", action="store_true", help="Inspect improvements without writing shard JSON files")
    ap.add_argument("--db-path", default=str(DEFAULT_DB_PATH), help="Path to local_db/sefaria.sqlite")
    ap.add_argument("--graph-path", default="", help="Optional override for local_db/citation_graph.sqlite")
    ap.add_argument("--maamarim-dir", default=str(MAAMARIM_DIR), help="Path to data/maamarim directory")
    args = ap.parse_args(argv)

    if not args.all_shards and not args.run_dir:
        ap.error("Specify either --run-dir <dir> or --all-shards")

    m_dir = Path(args.maamarim_dir)
    shard_paths = _resolve_target_shards(
        run_dir=Path(args.run_dir) if args.run_dir else None,
        all_shards=bool(args.all_shards),
        maamarim_dir=m_dir,
    )
    if not shard_paths:
        print("No shards found in scope.")
        return 0

    data_root = m_dir.parent
    audits_dir = data_root / "audits"
    audits_doc = load_audits_doc(audits_dir, manifest={}, root=ROOT) if audits_dir.exists() else {}
    audits_by_id = {str(a.get("audit_id") or ""): a for a in (audits_doc.get("audits") or []) if a.get("audit_id")}
    audit_snap = {
        k: (
            v.get("verdict"),
            (v.get("blind_inputs") or {}).get("candidate_sefaria_ref"),
            (v.get("context_isolation_guarantee") or {}).get("target_text_fetched_from_local_db"),
        )
        for k, v in audits_by_id.items()
    }
    lic_resolver = slr.SourceLicenseResolver()
    g_path = Path(args.graph_path) if args.graph_path else None
    db_path = Path(args.db_path)
    ctx = CitationCorpusContext.from_sqlite(db_path, dry_run=bool(args.dry_run))
    memory_doc = load_corpus_quote_memory()

    totals = {"shards": len(shard_paths), "modified": 0, "upgraded": 0, "archived_expounders": 0, "bridges": 0}
    changed_writes: list[tuple[Path, dict[str, Any]]] = []
    all_shard_docs: dict[str, dict[str, Any]] = {}
    with (
        open_sqlite(db_path, readonly=True) as sconn,
        cg.open_citation_graph(g_path, readonly=bool(args.dry_run)) as gconn,
    ):
        scur = sconn.cursor()
        for sp in shard_paths:
            doc = fast_loads(sp.read_text(encoding="utf-8"))
            res = backfill_shard_citations(
                doc,
                sqlite_cur=scur,
                sqlite_conn=sconn,
                graph_conn=gconn,
                audits_by_id=audits_by_id,
                lic_resolver=lic_resolver,
                ctx=ctx,
                memory_doc=memory_doc,
                dry_run=bool(args.dry_run),
                finalize_unchanged=not bool(args.all_shards),
            )
            totals["upgraded"] += int(res["upgraded"])
            totals["archived_expounders"] += int(res["archived_expounders"])
            totals["bridges"] += int(res["bridges_recorded"])
            mid = str(doc.get("maamar_id") or sp.stem)
            all_shard_docs[mid] = doc
            if res["changed"]:
                totals["modified"] += 1
                changed_writes.append((sp, doc))

    audits_changed = len(audits_by_id) != len(audit_snap) or any(
        audit_snap.get(k)
        != (
            v.get("verdict"),
            (v.get("blind_inputs") or {}).get("candidate_sefaria_ref"),
            (v.get("context_isolation_guarantee") or {}).get("target_text_fetched_from_local_db"),
        )
        for k, v in audits_by_id.items()
    )
    if not args.dry_run:
        if audits_changed and audits_dir.exists():
            save_sharded_audits(
                {
                    "schema_version": str(audits_doc.get("schema_version") or "1.0.0"),
                    "audits": list(audits_by_id.values()),
                },
                audits_dir=audits_dir,
                root=ROOT,
            )
        if changed_writes:
            if (data_root / "indexes").is_dir() and (data_root / "manifest.json").is_file():
                from smlib.corpus_commit import rebuild_and_commit_corpus_indexes

                for sp in sorted(m_dir.glob("*/*.json")):
                    if sp.stem not in all_shard_docs:
                        d_other = fast_loads(sp.read_text(encoding="utf-8"))
                        all_shard_docs[str(d_other.get("maamar_id") or sp.stem)] = d_other
                rebuild_and_commit_corpus_indexes(
                    data_dir=data_root,
                    shard_docs=all_shard_docs,
                    audits_doc={
                        "schema_version": str(audits_doc.get("schema_version") or "1.0.0"),
                        "audits": list(audits_by_id.values()),
                    },
                    sqlite_path=db_path,
                    changed_shard_writes=changed_writes,
                    stage="backfill_discovered_citations",
                )
            else:
                for sp, doc in changed_writes:
                    atomic_write_json(sp, doc)

    print(
        f"Backfill summary ({'dry-run' if args.dry_run else 'applied'}): "
        f"{totals['modified']}/{totals['shards']} shards updated, "
        f"{totals['upgraded']} primary upgrades, "
        f"{totals['archived_expounders']} secondary witnesses archived, "
        f"{totals['bridges']} paraphrase bridges recorded."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
