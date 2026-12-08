#!/usr/bin/env python3
"""Rebuild derived matching indexes (`sources.json`, `topics.json`, `graph.json`) using `smlib`.

Does NOT modify `data/maamarim/*.json` or `data/audits/*.json`. Safe to re-run
deterministically after updating `web/matching-lexicon.json` or `scripts/smlib/`.

Usage:
  python scripts/rebuild_matching_indexes.py --dry-run
  python scripts/rebuild_matching_indexes.py --use-embeddings
  python scripts/rebuild_matching_indexes.py --only topics,graph
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_beit_midrash_graph as bbmg  # noqa: E402
from smlib.corpus_commit import rebuild_sources_index  # noqa: E402
from smlib.io import atomic_write_json  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402
from smlib.topic_matcher import cluster_topics  # noqa: E402

log = get_logger("rebuild_matching_indexes")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
INDEXES_DIR = DATA_DIR / "indexes"
SOURCES_PATH = INDEXES_DIR / "sources.json"
TOPICS_PATH = INDEXES_DIR / "topics.json"
GRAPH_PATH = INDEXES_DIR / "graph.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"


def _load_shard_docs() -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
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
    use_embeddings: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    targets = only or {"sources", "topics", "graph"}
    report: dict[str, Any] = {}
    shard_docs = _load_shard_docs() if ("sources" in targets or "graph" in targets) else {}

    if "sources" in targets:
        old_src = json.loads(SOURCES_PATH.read_text(encoding="utf-8")) if SOURCES_PATH.exists() else {}
        old_tot, old_ext = _count_ext_books(old_src)
        new_src = rebuild_sources_index(shard_docs)
        new_tot, new_ext = _count_ext_books(new_src)
        if not dry_run:
            atomic_write_json(SOURCES_PATH, new_src, indent=2)
        report["sources"] = {
            "books_before": old_tot,
            "books_after": new_tot,
            "ext_books_before": old_ext,
            "ext_books_after": new_ext,
        }

    if "topics" in targets and TOPICS_PATH.exists():
        old_top = json.loads(TOPICS_PATH.read_text(encoding="utf-8"))
        old_topics = list(old_top.get("topics") or [])
        embed_fn = None
        if use_embeddings:
            try:
                import semantic_embeddings as se  # optional CPU dense encoder

                embed_fn = se.encode_topics_for_matching
            except Exception as exc:
                log.warning(
                    "Could not load semantic_embeddings for topic clustering (%s); using lexical/synonym only.", exc
                )
        new_topics = cluster_topics(old_topics, embed_fn=embed_fn, preserve_ids=True)
        merged_groups = [(t["term_he"], t.get("aliases_he", [])) for t in new_topics if t.get("aliases_he")]
        if not dry_run:
            updated_top = {
                "schema_version": str(old_top.get("schema_version") or "1.0.0"),
                "facets": list(old_top.get("facets") or []),
                "topics": new_topics,
            }
            atomic_write_json(TOPICS_PATH, updated_top, indent=2)
        report["topics"] = {
            "topics_before": len(old_topics),
            "topics_after": len(new_topics),
            "merged_groups_count": len(merged_groups),
            "merged_groups": merged_groups,
        }

    if "graph" in targets:
        old_graph = json.loads(GRAPH_PATH.read_text(encoding="utf-8")) if GRAPH_PATH.exists() else {}
        new_graph = bbmg.build_graph(shard_docs, db_path=DB_PATH, out_path=None)
        if not dry_run:
            atomic_write_json(GRAPH_PATH, new_graph, indent=2)
        report["graph"] = {
            "kushya_before": len(old_graph.get("kushya_matrix") or []),
            "kushya_after": len(new_graph.get("kushya_matrix") or []),
            "mashal_before": len(old_graph.get("mashal_index") or []),
            "mashal_after": len(new_graph.get("mashal_index") or []),
            "halacha_before": len(old_graph.get("halacha_bridge_graph") or []),
            "halacha_after": len(new_graph.get("halacha_bridge_graph") or []),
        }

    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Rebuild derived data/indexes/{sources,topics,graph}.json via smlib")
    ap.add_argument("--use-embeddings", action="store_true", help="Also score topics via offline semantic embeddings")
    ap.add_argument("--dry-run", action="store_true", help="Compute and print report without writing files")
    ap.add_argument("--only", default="", help="Comma-separated subset of {sources,topics,graph}")
    args = ap.parse_args()

    only_set = {x.strip().lower() for x in args.only.split(",") if x.strip()} if args.only else None
    rep = rebuild_indexes(only=only_set, use_embeddings=args.use_embeddings, dry_run=args.dry_run)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
