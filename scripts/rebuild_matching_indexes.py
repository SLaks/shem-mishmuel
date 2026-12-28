#!/usr/bin/env python3
"""Rebuild derived matching indexes (`sources.json`, `topics.json`, `graph.json`) using `smlib`.

Does NOT modify `data/maamarim/*.json` or `data/audits/*.json`. Safe to re-run
deterministically after updating `web/matching-lexicon.json` or `scripts/smlib/`.

Usage:
  python scripts/rebuild_matching_indexes.py --dry-run
  python scripts/rebuild_matching_indexes.py --only topics,graph
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_beit_midrash_graph as bbmg
from smlib.corpus_commit import (
    build_concordance_terms_index,
    build_cross_year_matrix,
    build_graph_section_details,
    build_graph_topology,
    build_kushya_index,
    build_sharded_sources_indexes,
    rebuild_sources_index,
)
from smlib.cross_year import load_verified_cross_year_edges
from smlib.io import atomic_write_json, fast_loads
from smlib.logging_utils import get_logger
from smlib.phase3_indexes import build_biurei_musagim_index, build_era_and_lineage_index
from smlib.topic_matcher import cluster_topics

log = get_logger("rebuild_matching_indexes")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
INDEXES_DIR = DATA_DIR / "indexes"
SOURCES_PATH = INDEXES_DIR / "sources.json"
TOPICS_PATH = INDEXES_DIR / "topics.json"
GRAPH_PATH = INDEXES_DIR / "graph.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
CITATION_GRAPH_DB_PATH = ROOT / "local_db" / "citation_graph.sqlite"


def _load_shard_docs() -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = fast_loads(sp.read_bytes())
        mid = doc.get("maamar_id")
        if mid:
            docs[str(mid)] = doc
    return docs


def _count_ext_books(sources_doc: dict[str, Any]) -> tuple[int, int]:
    total = 0
    ext = 0
    for corp in sources_doc.get("corpora", []):
        for bk in corp.get("books", []):
            total += 1
            if str(bk.get("book_slug") or "").startswith("ext-"):
                ext += 1
    return total, ext


def rebuild_indexes(
    *,
    only: set[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    targets = only or {"sources", "topics", "graph", "concordance", "cross_year", "biurei_musagim", "era_and_lineage"}
    report: dict[str, Any] = {}
    now_iso = datetime.now(timezone.utc).isoformat()
    needs_shards = bool(
        targets & {"sources", "graph", "concordance", "cross_year", "biurei_musagim", "era_and_lineage"}
    )
    shard_docs = _load_shard_docs() if needs_shards else {}
    updated_top_doc: dict[str, Any] | None = None

    if "sources" in targets:
        old_src = fast_loads(SOURCES_PATH.read_bytes()) if SOURCES_PATH.exists() else {}
        old_tot, old_ext = _count_ext_books(old_src)
        new_src = rebuild_sources_index(shard_docs)
        new_tot, new_ext = _count_ext_books(new_src)
        src_manifest_model, category_shards = build_sharded_sources_indexes(new_src, generated_at=now_iso)
        src_idx_dir = SOURCES_PATH.parent
        src_shards_dir = src_idx_dir / "sources"
        if not dry_run:
            atomic_write_json(SOURCES_PATH, new_src, indent=2)
            atomic_write_json(
                src_idx_dir / "sources_manifest.json",
                src_manifest_model.model_dump(mode="json", exclude_none=True),
                indent=2,
            )
            for corp_id, corp_doc in sorted(category_shards.items()):
                atomic_write_json(src_shards_dir / f"{corp_id}.json", corp_doc, indent=2)
            if src_shards_dir.is_dir():
                for stale in sorted(src_shards_dir.glob("*.json")):
                    if stale.stem not in category_shards:
                        stale.unlink(missing_ok=True)
        report["sources"] = {
            "books_before": old_tot,
            "books_after": new_tot,
            "ext_books_before": old_ext,
            "ext_books_after": new_ext,
            "sharded_categories": len(category_shards),
            "total_loci": src_manifest_model.total_loci,
        }

    if "topics" in targets and TOPICS_PATH.exists():
        old_top = fast_loads(TOPICS_PATH.read_bytes())
        old_topics = list(old_top.get("topics") or [])
        embed_fn = None
        if not dry_run:
            try:
                import semantic_embeddings as se  # optional CPU dense encoder

                embed_fn = se.encode_topics_for_matching
            except Exception as exc:
                log.warning(
                    "Could not load semantic_embeddings for topic clustering (%s); using lexical/synonym only.", exc
                )
        new_topics = cluster_topics(old_topics, embed_fn=embed_fn)
        merged_groups = [(t["term_he"], t.get("aliases_he", [])) for t in new_topics if t.get("aliases_he")]
        updated_top_doc = {
            "schema_version": str(old_top.get("schema_version") or "1.0.0"),
            "facets": list(old_top.get("facets") or []),
            "topics": new_topics,
        }
        if not dry_run:
            atomic_write_json(TOPICS_PATH, updated_top_doc, indent=2)
        report["topics"] = {
            "topics_before": len(old_topics),
            "topics_after": len(new_topics),
            "merged_groups_count": len(merged_groups),
            "merged_groups": merged_groups,
        }

    eff_topics_doc: dict[str, Any] | None = updated_top_doc
    if eff_topics_doc is None and TOPICS_PATH.exists():
        loaded_t = fast_loads(TOPICS_PATH.read_bytes())
        if isinstance(loaded_t, dict):
            eff_topics_doc = loaded_t

    cross_year_model = None
    if "cross_year" in targets or "graph" in targets:
        verified_cy_edges = load_verified_cross_year_edges()
        cross_year_model = build_cross_year_matrix(
            shard_docs,
            verified_edges=verified_cy_edges,
            generated_at=now_iso,
        )
    if "cross_year" in targets and cross_year_model is not None:
        cy_payload = cross_year_model.model_dump(mode="json", exclude_none=True)
        cy_gz_bytes = len(gzip.compress(json.dumps(cy_payload, ensure_ascii=False, indent=2).encode("utf-8")))
        if not dry_run:
            atomic_write_json(GRAPH_PATH.parent / "cross_year_matrix.json", cy_payload, indent=2)
        report["cross_year"] = {
            "group_count": cross_year_model.stats.group_count,
            "grouped_maamarim": cross_year_model.stats.grouped_maamarim,
            "calendar_bridge_count": cross_year_model.stats.calendar_bridge_count,
            "evolution_edge_count": cross_year_model.stats.evolution_edge_count,
            "gzip_bytes": cy_gz_bytes,
        }

    new_graph: dict[str, Any] | None = None
    if "graph" in targets:
        old_graph = fast_loads(GRAPH_PATH.read_bytes()) if GRAPH_PATH.exists() else {}
        new_graph = bbmg.build_graph(
            shard_docs,
            db_path=DB_PATH,
            out_path=None,
            citation_graph_path=CITATION_GRAPH_DB_PATH,
        )
        if eff_topics_doc is not None:
            from smlib.schemas import TopicIndexDocument

            bbmg.annotate_mashal_nimshal_facets(
                new_graph["mashal_index"],
                TopicIndexDocument.model_validate(eff_topics_doc),
            )
        g_idx_dir = GRAPH_PATH.parent
        cm_path = g_idx_dir / "collective_motifs.json"
        cm_doc = fast_loads(cm_path.read_bytes()) if cm_path.exists() else None
        kushya_model = build_kushya_index(
            shard_docs,
            kushya_matrix=new_graph.get("kushya_matrix") or [],
            generated_at=now_iso,
        )
        topology_model = build_graph_topology(
            shard_docs,
            topics_doc=eff_topics_doc,
            collective_motifs_doc=cm_doc if isinstance(cm_doc, dict) else None,
            graph_doc=new_graph,
            cross_year_matrix=cross_year_model,
            citation_graph_path=CITATION_GRAPH_DB_PATH,
            generated_at=now_iso,
        )
        details_map = build_graph_section_details(
            shard_docs,
            graph_doc=new_graph,
            generated_at=now_iso,
        )
        topo_payload = topology_model.model_dump(mode="json", exclude_none=True)
        topo_gz_bytes = len(gzip.compress(json.dumps(topo_payload, ensure_ascii=False, indent=2).encode("utf-8")))
        details_dir = g_idx_dir / "graph_details"
        if not dry_run:
            atomic_write_json(GRAPH_PATH, new_graph, indent=2)
            pillars_dir = g_idx_dir / bbmg.GRAPH_PILLARS_SUBDIR
            for p_fname, p_payload in bbmg.build_graph_pillars_shards(new_graph).items():
                atomic_write_json(pillars_dir / p_fname, p_payload, indent=2)
            atomic_write_json(
                g_idx_dir / "kushya_index.json",
                kushya_model.model_dump(mode="json", exclude_none=True),
                indent=2,
            )
            atomic_write_json(g_idx_dir / "graph_topology.json", topo_payload, indent=2)
            for sec_id, det_model in sorted(details_map.items()):
                atomic_write_json(
                    details_dir / f"{sec_id}.json",
                    det_model.model_dump(mode="json", exclude_none=True),
                    indent=2,
                )
            if details_dir.is_dir():
                for stale in sorted(details_dir.glob("*.json")):
                    if stale.stem not in details_map:
                        stale.unlink(missing_ok=True)
        report["graph"] = {
            "kushya_before": len(old_graph.get("kushya_matrix") or []),
            "kushya_after": len(new_graph.get("kushya_matrix") or []),
            "mashal_before": len(old_graph.get("mashal_index") or []),
            "mashal_after": len(new_graph.get("mashal_index") or []),
            "halacha_before": len(old_graph.get("halacha_bridge_graph") or []),
            "halacha_after": len(new_graph.get("halacha_bridge_graph") or []),
            "topology_nodes": topology_model.stats.node_count,
            "topology_edges": topology_model.stats.edge_count,
            "topology_gzip_bytes": topo_gz_bytes,
            "detail_sections": list(topology_model.detail_sections),
            "kushya_questions": kushya_model.stats.total_questions,
        }

    if "concordance" in targets:
        conc_model = build_concordance_terms_index(
            shard_docs,
            topics_doc=eff_topics_doc,
            generated_at=now_iso,
        )
        conc_payload = conc_model.model_dump(mode="json", exclude_none=True)
        conc_gz_bytes = len(gzip.compress(json.dumps(conc_payload, ensure_ascii=False, indent=2).encode("utf-8")))
        if not dry_run:
            atomic_write_json(GRAPH_PATH.parent / "concordance_terms.json", conc_payload, indent=2)
        report["concordance"] = {
            "term_count": conc_model.stats.term_count,
            "glossed_term_count": conc_model.stats.glossed_term_count,
            "occurrence_count": conc_model.stats.occurrence_count,
            "gzip_bytes": conc_gz_bytes,
        }

    if "biurei_musagim" in targets:
        bm_model = build_biurei_musagim_index(shard_docs, sqlite_path=DB_PATH, generated_at=now_iso)
        bm_payload = bm_model.model_dump(mode="json", exclude_none=True)
        if not dry_run:
            atomic_write_json(GRAPH_PATH.parent / "biurei_musagim.json", bm_payload, indent=2)
        report["biurei_musagim"] = {
            "total_musagim": bm_model.stats.total_musagim,
            "total_corpus_occurrences": bm_model.stats.total_corpus_occurrences,
        }

    if "era_and_lineage" in targets:
        el_model = build_era_and_lineage_index(shard_docs, generated_at=now_iso)
        el_payload = el_model.model_dump(mode="json", exclude_none=True)
        if not dry_run:
            atomic_write_json(GRAPH_PATH.parent / "era_and_lineage.json", el_payload, indent=2)
        report["era_and_lineage"] = {
            "total_eras": el_model.stats.total_eras,
            "total_masters": el_model.stats.total_masters,
        }

    if not dry_run:
        manifest_candidate = SOURCES_PATH.parent.parent / "manifest.json"
        if manifest_candidate.is_file():
            man_doc = fast_loads(manifest_candidate.read_bytes())
            if isinstance(man_doc, dict):
                eps = man_doc.setdefault("entrypoints", {})
                if "sources" in targets:
                    eps["sources_manifest"] = "data/indexes/sources_manifest.json"
                    eps["sources_shard_pattern"] = "data/indexes/sources/{category}.json"
                if "graph" in targets:
                    eps["beit_midrash_graph"] = "data/indexes/graph.json"
                    eps["beit_midrash_graph_pillars"] = f"data/indexes/{bbmg.GRAPH_PILLARS_SUBDIR}/manifest.json"
                    eps["graph_topology"] = "data/indexes/graph_topology.json"
                    eps["graph_details_pattern"] = "data/indexes/graph_details/{section_id}.json"
                    eps["kushya_index"] = "data/indexes/kushya_index.json"
                if "concordance" in targets:
                    eps["concordance_terms"] = "data/indexes/concordance_terms.json"
                if "cross_year" in targets:
                    eps["cross_year_matrix"] = "data/indexes/cross_year_matrix.json"
                if "biurei_musagim" in targets:
                    eps["biurei_musagim"] = "data/indexes/biurei_musagim.json"
                if "era_and_lineage" in targets:
                    eps["era_and_lineage"] = "data/indexes/era_and_lineage.json"
                atomic_write_json(manifest_candidate, man_doc, indent=2)

    return report


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Rebuild derived data/indexes/{sources,topics,graph,graph_topology,kushya_index,concordance_terms,cross_year_matrix}.json via smlib"
    )
    ap.add_argument("--dry-run", action="store_true", help="Compute and print report without writing files")
    ap.add_argument(
        "--only",
        default="",
        help="Comma-separated subset of {sources,topics,graph,concordance,cross_year,biurei_musagim,era_and_lineage}",
    )
    args = ap.parse_args()

    only_set = {x.strip().lower() for x in args.only.split(",") if x.strip()} if args.only else None
    rep = rebuild_indexes(only=only_set, dry_run=args.dry_run)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
