#!/usr/bin/env python3
"""Post-Import Cross-Corpus Enrichment (`scripts/enrich_corpus_post_import.py`).

Run after completing Step 6A–6F for a newly imported range so ALL existing works across
`data/maamarim/` benefit from newly discovered citations, quote memory, self-reference
targets, cross-corpus citation-expounder angles, and Beit Midrash Knowledge Graph links:
  1. Refresh `local_db/corpus_quote_memory.json` from the full corpus.
  2. Run `backfill_discovered_citations.py --all-shards` to propagate newly verified
     primary citations and witness canonicalizations into existing shards.
  3. Run `citation_expounder_pipeline.run_stage0` across all shards to update
     `local_db/citation_graph.sqlite` and re-cluster cross-corpus interpretive angles
     (`angle_id` / `angle_label_he`).
  4. Backfill `self_refs` and `intra_shem_mishmuel` parallel `target_maamar_id` /
     `target_seg_index` across all shards via `temporal_selfref_resolver`.
  5. Atomically rebuild `data/indexes/graph.json`, `toc.json`, `sources.json`,
     `unresolved_sources.json`, `sugya_dossiers.json`, `blueprint_matches.json`,
     sharded `data/audits/`, and `data/manifest.json` (content-gating shard writes to
     genuinely changed shards only), ratchet `status_lattice_baseline.json` downward,
     and sync adaptive learning priors.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import hashlib
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import backfill_discovered_citations as bdc
import build_beit_midrash_graph as bbmg
import citation_expounder_pipeline as cep
from smlib.adaptive_learning import (
    DEFAULT_LEARNING_PATH,
    AdaptiveLearningStore,
    load_nikud_rule_excluded_stems,
    mine_corpus_nikud_consensus,
    sync_contextual_overrides_to_learning,
    sync_rt_overrides_to_learning,
)
from smlib.audits_store import load_audits_doc
from smlib.citation_graph import ensure_citation_graph_schema
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.corpus_quote_memory import build_corpus_quote_memory
from smlib.io import (
    ensure_utf8_stdio,
    fast_loads,
    open_readonly_or_empty_sqlite,
    open_sqlite,
    serialize_json_bytes,
)
from smlib.logging_utils import get_logger
from smlib.print_parity_apparatus import (
    ratchet_status_lattice_baseline,
    record_print_parity_pattern_feedback,
)
import temporal_selfref_resolver as tsr

log = get_logger("enrich_corpus_post_import")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
AUDITS_DIR = DATA_DIR / "audits"
SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"
CITATION_GRAPH_PATH = ROOT / "local_db" / "citation_graph.sqlite"
QUOTE_MEMORY_PATH = ROOT / "local_db" / "corpus_quote_memory.json"
NIKUD_CONTEXTUAL_OVERRIDES_PATH = ROOT / "local_db" / "nikud_contextual_overrides.json"
NIKUD_RULES_PATH = ROOT / "local_db" / "rabbinic_nikud_rules.json"
RT_OVERRIDES_PATH = ROOT / "local_db" / "rashei_tevos_contextual_overrides.json"


def _load_all_shards(shards_dir: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Path], dict[str, str]]:
    shard_docs: dict[str, dict[str, Any]] = {}
    shard_paths: dict[str, Path] = {}
    hashes: dict[str, str] = {}
    for sp in sorted(shards_dir.rglob("*.json")):
        doc = fast_loads(sp.read_bytes())
        mid = str(doc.get("maamar_id") or sp.stem)
        shard_docs[mid] = doc
        shard_paths[mid] = sp
        hashes[mid] = hashlib.sha1(serialize_json_bytes(doc)).hexdigest()
    return shard_docs, shard_paths, hashes


def _load_nikud_excluded_stems(rules_path: Path) -> set[str]:
    """Delegate to SSOT `smlib.adaptive_learning.load_nikud_rule_excluded_stems` (fails loudly on corrupt JSON)."""
    return load_nikud_rule_excluded_stems(rules_path)


def enrich_all_existing_works(
    *,
    dry_run: bool = False,
    shards_dir: Path | None = None,
    data_dir: Path | None = None,
    audits_dir: Path | None = None,
    sqlite_path: Path | None = None,
    citation_graph_path: Path | None = None,
    quote_memory_path: Path | None = None,
    learning_path: Path | None = None,
) -> dict[str, Any]:
    """Propagate newly imported citations, self-ref targets, and graph angles across all corpus shards."""
    eff_data = DATA_DIR if data_dir is None else Path(data_dir)
    eff_shards = (eff_data / "maamarim") if shards_dir is None else Path(shards_dir)
    eff_audits = (eff_data / "audits") if audits_dir is None else Path(audits_dir)
    eff_sqlite = SQLITE_PATH if sqlite_path is None else Path(sqlite_path)
    eff_graph = CITATION_GRAPH_PATH if citation_graph_path is None else Path(citation_graph_path)
    eff_qmem = QUOTE_MEMORY_PATH if quote_memory_path is None else Path(quote_memory_path)
    if learning_path is not None:
        eff_learning: Path | None = Path(learning_path)
    elif eff_shards.resolve().is_relative_to(ROOT.resolve()):
        eff_learning = DEFAULT_LEARNING_PATH
    else:
        eff_learning = None

    all_paths = sorted(eff_shards.rglob("*.json"))
    summary: dict[str, Any] = {
        "shards_scanned": len(all_paths),
        "dry_run": dry_run,
        "quote_memory_entries": 0,
        "backfill_rc": 0,
        "stage0_stats": {},
        "selfref_backfilled": 0,
        "changed_shards_committed": 0,
        "learning_sync": {},
    }
    if not all_paths:
        log.info("No corpus shards found under %s; skipping post-import enrichment.", eff_shards)
        return summary

    # 1. Refresh corpus_quote_memory from all shards (including newly imported section)
    if not dry_run:
        log.info("[enrich 1/4] Rebuilding corpus_quote_memory across %d shard(s)...", len(all_paths))
        with open_readonly_or_empty_sqlite(eff_sqlite) as qcon:
            qmem_doc = build_corpus_quote_memory(
                shards_dir=eff_shards,
                out_path=eff_qmem,
                sqlite_cur=qcon.cursor(),
                write=True,
            )
        summary["quote_memory_entries"] = len(qmem_doc.get("entries") or ())

    # 2. Propagate newly discovered primary citations & witness canonicalizations to all existing shards
    log.info("[enrich 2/4] Running cross-corpus citation backfill (--all-shards)...")
    bdc_args = [
        "--all-shards",
        "--maamarim-dir",
        str(eff_shards),
        "--db-path",
        str(eff_sqlite),
        "--graph-path",
        str(eff_graph),
    ] + (["--dry-run"] if dry_run else [])
    backfill_rc = int(bdc.main(bdc_args))
    summary["backfill_rc"] = backfill_rc
    if backfill_rc != 0:
        raise RuntimeError(f"backfill_discovered_citations failed with exit code {backfill_rc}")

    # 3. Update citation_graph.sqlite and re-cluster cross-corpus interpretive angles across all shards
    if dry_run:
        log.info("[enrich 3/4] Dry-run: skipping citation_graph.sqlite writes across %d shard(s).", len(all_paths))
    else:
        log.info(
            "[enrich 3/4] Updating citation_graph.sqlite & cross-corpus angles across %d shard(s)...", len(all_paths)
        )
        with (
            open_readonly_or_empty_sqlite(eff_sqlite) as scon,
            open_sqlite(eff_graph) as gcon,
        ):
            ensure_citation_graph_schema(gcon)
            summary["stage0_stats"] = cep.run_stage0(
                all_paths,
                sqlite_cur=scon.cursor(),
                graph_conn=gcon,
                write_shards=True,
            )

    # 4. Backfill self_refs + intra-SM parallel targets and rebuild full Knowledge Graph + indexes
    log.info("[enrich 4/4] Backfilling self-ref targets & rebuilding full Beit Midrash Knowledge Graph...")
    shard_docs, shard_paths, prior_hashes = _load_all_shards(eff_shards)
    sr_stats = tsr.backfill_assembled_selfref_targets(shard_docs)
    summary["selfref_backfilled"] = int(sr_stats.get("self_refs_linked", 0)) + int(
        sr_stats.get("intra_parallels_linked", 0)
    )

    changed_writes: list[tuple[Path, dict[str, Any]]] = []
    for mid, doc in sorted(shard_docs.items()):
        cur_hash = hashlib.sha1(serialize_json_bytes(doc)).hexdigest()
        if cur_hash != prior_hashes[mid]:
            changed_writes.append((shard_paths[mid], doc))
    summary["changed_shards_committed"] = len(changed_writes)

    if not dry_run:
        audits_doc = load_audits_doc(eff_audits, root=eff_data.parent)

        def _build_graph(
            docs: dict[str, dict[str, Any]],
            *,
            out_path: Path | None = None,
            citation_graph_path: Path | None = None,
            themes_doc: Mapping[str, Any] | None = None,
        ) -> dict[str, Any]:
            return bbmg.build_graph(
                docs,
                db_path=eff_sqlite,
                out_path=out_path,
                citation_graph_path=eff_graph if citation_graph_path is None else citation_graph_path,
                themes_doc=themes_doc,
            )

        commit_res = rebuild_and_commit_corpus_indexes(
            data_dir=eff_data,
            shard_docs=shard_docs,
            changed_shard_writes=changed_writes,
            audits_doc=audits_doc,
            sqlite_path=eff_sqlite,
            build_graph_fn=_build_graph,
            stage="post_import_cross_corpus_enrichment",
        )
        summary["changed_shards_committed"] = len(commit_res.get("shards_written") or ())

        lat_baseline_path = eff_data.parent / "local_db" / "status_lattice_baseline.json"
        if lat_baseline_path.is_file():
            audits_by_id = {
                str(a["audit_id"]): a
                for a in (audits_doc.get("audits") or ())
                if isinstance(a, dict) and a.get("audit_id")
            }
            ratcheted = ratchet_status_lattice_baseline(
                baseline_path=lat_baseline_path,
                shard_docs=shard_docs,
                audits_by_id=audits_by_id,
                dry_run=False,
            )
            if ratcheted is not None:
                summary["status_lattice_warnings_remaining"] = ratcheted

        if eff_learning is not None:
            corpus_sig = hashlib.sha1(",".join(sorted(shard_docs.keys())).encode("utf-8")).hexdigest()[:10]
            sync_run_id = f"post_import_enrich_{len(shard_docs)}_{corpus_sig}"
            excluded_stems = _load_nikud_excluded_stems(NIKUD_RULES_PATH)
            sync_stats: dict[str, Any] = {}

            def _apply_learning_sync(store: AdaptiveLearningStore) -> None:
                sync_stats["nikud_contextual_overrides"] = sync_contextual_overrides_to_learning(
                    NIKUD_CONTEXTUAL_OVERRIDES_PATH,
                    eff_shards,
                    store,
                    run_id=f"{sync_run_id}:ctx_overrides",
                )
                sync_stats["nikud_consensus"] = mine_corpus_nikud_consensus(
                    eff_shards,
                    store,
                    excluded_stems=excluded_stems,
                    run_id=f"{sync_run_id}:nikud_consensus",
                )
                sync_stats["rt_overrides"] = sync_rt_overrides_to_learning(
                    RT_OVERRIDES_PATH,
                    eff_shards,
                    store,
                    run_id=f"{sync_run_id}:rt_overrides",
                )
                sync_stats["print_parity_patterns"] = record_print_parity_pattern_feedback(
                    store,
                    shard_docs,
                    run_id=f"{sync_run_id}:print_parity",
                )
                import shard_finalizer as _sf_enrich

                sync_stats["unified_corpus_mining"] = _sf_enrich.mine_all_corpus_learning(
                    list(shard_docs.values()),
                    store,
                    run_id=f"{sync_run_id}:mine_all",
                    learning_path=eff_learning,
                )

            AdaptiveLearningStore.locked_update(eff_learning, _apply_learning_sync)
            summary["learning_sync"] = sync_stats
        if eff_data.resolve() == (ROOT / "data").resolve():
            import validate_data as _vd_ratchet

            _vd_ratchet.ratchet_citation_audit_baseline(
                list(shard_docs.values()),
                baseline_path=ROOT / "local_db" / "citation_audit_baseline.json",
                dry_run=False,
            )
    log.info("Post-import cross-corpus enrichment complete: %s", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Propagate newly imported citations, self-ref targets, and graph angles across all existing works."
    )
    ap.add_argument("--dry-run", action="store_true", help="Preview cross-corpus enrichment without writing data/")
    args = ap.parse_args(argv)
    enrich_all_existing_works(dry_run=bool(args.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
