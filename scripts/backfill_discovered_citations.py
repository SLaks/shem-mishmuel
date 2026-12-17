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
import citation_highlighter as ch
import citation_zone_matcher as czm
import hebrew_ref_resolver as hrr
import source_license_resolver as slr
from smlib import citation_graph as cg
from smlib.audits_store import load_audits_doc, save_sharded_audits
from smlib.chronology import TIER_EARLY_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
from smlib.citation_scorer import CitationCorpusContext, score_maamar_citations
from smlib.editorial_sync import sync_shard_editorial
from smlib.io import (
    atomic_write_json,
    bump_sqlite_corpus_epoch,
    ensure_utf8_stdio,
    fast_loads,
    open_sqlite,
)
from smlib.logging_utils import get_logger
from smlib.works_registry import get_works_registry

DATA_DIR = ROOT / "data"
MAAMARIM_DIR = DATA_DIR / "maamarim"
DEFAULT_DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

log = get_logger("backfill_discovered_citations")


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
        # 1. Check paraphrase bridge learned from other shards
        br = cg.lookup_paraphrase_bridge(graph_conn, exact)
        if br is not None:
            cand_ref = str(br.get("canonical_ref") or "").strip()

        # 2. Check Tier 1-3 ancestor in newly indexed SQLite corpus (skip intentionally unavailable Arizal)
        if not cand_ref and 'האר"י' not in sref and 'אריז"ל' not in sref:
            anc = czm.trace_primary_ancestor_from_late_hits(sqlite_cur, exact, "")
            if anc is not None and anc[4] >= 0.78:
                cand_ref = anc[0]

        # 3. Upgrade Otzaria Rashi/Bavli fallback to newly indexed `Rashi on <Tractate>` in Sefaria SQLite
        if not cand_ref and is_otzaria_fallback and ("רשי" in sref or 'רש"י' in sref):
            probes = [w for w in czm.norm_cons(exact).split() if len(w) >= 3 and w not in czm.STOPWORDS_HE][:3]
            if len(probes) >= 2:
                try:
                    rows_r = sqlite_cur.execute(
                        """
                        SELECT s.sefaria_ref, s.he_text
                        FROM segments_fts f
                        JOIN segments s ON s.sefaria_ref = f.sefaria_ref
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


def backfill_shard_citations(
    doc: dict[str, Any],
    *,
    sqlite_cur: sqlite3.Cursor,
    sqlite_conn: sqlite3.Connection,
    graph_conn: sqlite3.Connection,
    audits_by_id: dict[str, dict[str, Any]],
    lic_resolver: slr.SourceLicenseResolver,
    ctx: CitationCorpusContext,
) -> dict[str, Any]:
    """Run deterministic upgrades + primary-source discovery on one shard and update graph bridges."""
    before_map: dict[str, tuple[str, int, int, int, int, str, str]] = {}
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
        )

    ch_bridge = _try_upgrade_unavailable_via_bridge(doc, sqlite_cur, graph_conn, lic_resolver)
    ch_chain = ccb.process_shard_chains_and_diyuk(doc, sqlite_cur, audits_by_id, lic_resolver, close_spans=True)
    ch_ed = sync_shard_editorial(doc) if (ch_bridge or ch_chain) else False
    if ch_bridge or ch_chain or ch_ed:
        ch.annotate_shard_citations(doc)
        score_maamar_citations(doc, ctx, sqlite_conn=sqlite_conn)

    after_cits = doc.get("citations") or []
    after_by_id = {str(c.get("citation_id") or ""): c for c in after_cits}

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

    upgraded = 0
    archived_expounders = 0
    bridges_recorded = 0
    graph_mutated = False

    for cid, (old_ref, old_tier, si, ocs, oce, exact_txt, old_disp) in before_map.items():
        if not old_ref:
            continue
        after = after_by_id.get(cid)
        if after is not None:
            new_ref = str(after.get("sefaria_ref") or "").strip()
            new_tier, _ = classify_witness_chronology(new_ref, str(after.get("category") or ""))
            if new_ref and new_ref != old_ref and new_tier <= TIER_RISHONIM:
                upgraded += 1
                if old_tier >= TIER_EARLY_ACHARONIM:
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
                    archived_expounders += 1
                    graph_mutated = True
                if exact_txt:
                    cg.upsert_paraphrase_bridge(
                        graph_conn,
                        phrase_text=exact_txt,
                        canonical_ref=new_ref,
                        alt_refs=[old_ref] if old_ref != new_ref else (),
                        source_origin="backfill",
                    )
                    bridges_recorded += 1
                    graph_mutated = True
        elif old_tier >= TIER_EARLY_ACHARONIM:
            # Displaced secondary citation: archive into citation_graph if overlapping a surviving primary citation
            for pcs, pce, p_ref, p_disp in primary_by_seg.get(si, []):
                if max(ocs, pcs) < min(oce, pce):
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
                    archived_expounders += 1
                    graph_mutated = True
                    break

    if graph_mutated:
        bump_sqlite_corpus_epoch(graph_conn)
        graph_conn.commit()

    return {
        "changed": bool(ch_bridge or ch_chain or ch_ed),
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
    plan_path = run_dir / "range_plan.json"
    if not plan_path.exists():
        raise FileNotFoundError(f"Missing {plan_path}")
    plan = fast_loads(plan_path.read_text(encoding="utf-8"))
    out: list[Path] = []
    for item in plan.get("maamarim") or []:
        sec = str(item.get("section") or "")
        mid = str(item.get("maamar_id") or "")
        if sec and mid:
            cand = maamarim_dir / sec / f"{mid}.json"
            if cand.exists():
                out.append(cand)
    return sorted(out)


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

    audits_doc = load_audits_doc(DATA_DIR / "audits", manifest={}, root=ROOT) if (DATA_DIR / "audits").exists() else {}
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
    ctx = CitationCorpusContext.from_sqlite(db_path)

    totals = {"shards": len(shard_paths), "modified": 0, "upgraded": 0, "archived_expounders": 0, "bridges": 0}
    with open_sqlite(db_path, readonly=True) as sconn, cg.open_citation_graph(g_path) as gconn:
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
            )
            totals["upgraded"] += int(res["upgraded"])
            totals["archived_expounders"] += int(res["archived_expounders"])
            totals["bridges"] += int(res["bridges_recorded"])
            if res["changed"]:
                totals["modified"] += 1
                if not args.dry_run:
                    atomic_write_json(sp, doc)

    audits_changed = len(audits_by_id) != len(audit_snap) or any(
        audit_snap.get(k)
        != (
            v.get("verdict"),
            (v.get("blind_inputs") or {}).get("candidate_sefaria_ref"),
            (v.get("context_isolation_guarantee") or {}).get("target_text_fetched_from_local_db"),
        )
        for k, v in audits_by_id.items()
    )
    if audits_changed and not args.dry_run and (DATA_DIR / "audits").exists():
        save_sharded_audits(
            {"schema_version": str(audits_doc.get("schema_version") or "1.0.0"), "audits": list(audits_by_id.values())},
            audits_dir=DATA_DIR / "audits",
            root=ROOT,
        )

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
