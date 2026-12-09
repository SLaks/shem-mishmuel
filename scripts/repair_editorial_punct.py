#!/usr/bin/env python3
"""
Idempotent Deterministic Citation & Editorial Punctuation Repair Pass Across All Shards.

Applies in canonical order:
  1. `citation_chain_builder.process_shard_chains_and_diyuk()` with SQLite + audits + licenses:
     - Normalize space-separated Sefaria refs (`Shabbat 22a 4` -> `Shabbat 22a:4`)
     - Range-aware & same-book span deduplication
     - Tail-swallow anchor trimming (`Bereshit Rabbah 44:21` vs `Daniel 9:24`)
     - Zero-token Inner-Verse Harvester (`cit-iv-*` inside outer citations)
     - Dedicated `extra_anchors[].excerpt_he` centering
     - Verbal diyuk cleanup (strip meta-words, proclitic matching, drop false boilerplate notes)
     - Chain linking (`cited_via`, `chain_children`) & opening_catalyst resync
  2. `merge_extracted_citations.repair_segment_editorial_punct()`:
     - Indirect-question `?` veto
     - Constrained hybrid `”...“` quote snapping (outside introducers/locators & `עכ"ל`/`וכו'`, skipping paraphrases & indirect `ש-`/`ד-` discourse)
  3. Rebuild `toc.json`, `sources.json`, `unresolved_sources.json`, `audits.json`, and `manifest.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb  # noqa: E402
import merge_extracted_citations as mec  # noqa: E402
import repair_nikud_and_homographs as rnh  # noqa: E402
import source_license_resolver as slr  # noqa: E402
from smlib.audits_store import load_audits_doc  # noqa: E402
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes  # noqa: E402
from smlib.io import atomic_write_json, open_sqlite  # noqa: E402


DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_DIR = DATA_DIR / "audits"
MANIFEST_PATH = DATA_DIR / "manifest.json"
SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"


def run_repair(rebuild_indexes: bool = True) -> int:
    lic_resolver = slr.SourceLicenseResolver()
    ctx_overrides = rnh.load_contextual_overrides()

    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    audits_by_id: dict[str, dict[str, Any]] = {a["audit_id"]: a for a in audits_doc["audits"]}

    shard_docs: dict[str, dict[str, Any]] = {}
    changed_shard_writes: list[tuple[Path, dict[str, Any]]] = []
    changed_shards = 0
    punct_segs_repaired = 0
    iv_before = 0
    iv_after = 0

    with open_sqlite(SQLITE_PATH, readonly=True) as conn:
        cur = conn.cursor()
        for sp in sorted(SHARDS_DIR.rglob("*.json")):
            doc = json.loads(sp.read_text(encoding="utf-8"))
            mid = doc["maamar_id"]
            shard_docs[mid] = doc

            iv_before += sum(1 for c in doc.get("citations", []) if c["citation_id"].startswith("cit-iv-"))
            ch_cit = ccb.process_shard_chains_and_diyuk(
                doc,
                sqlite_cur=cur,
                audits_by_id=audits_by_id,
                lic_resolver=lic_resolver,
            )
            iv_after += sum(1 for c in doc.get("citations", []) if c["citation_id"].startswith("cit-iv-"))

            by_seg: dict[int, list[dict[str, Any]]] = {}
            for c in doc.get("citations") or []:
                by_seg.setdefault(int(c["seg_index"]), []).append(c)
            ch_punct = False
            for seg in doc.get("segments", []):
                if mec.repair_segment_editorial_punct(seg, by_seg.get(int(seg["seg_index"]), [])):
                    ch_punct = True
                    punct_segs_repaired += 1

            ch_lic = slr.enrich_shard_licenses(doc, lic_resolver)
            ch_nk = rnh.apply_post_merge_overlay_to_doc(doc, cur, ctx_overrides=ctx_overrides)
            if ch_cit or ch_punct or ch_lic or ch_nk:
                changed_shards += 1
                changed_shard_writes.append((sp, doc))

    if rebuild_indexes:
        used_cit_aids = {c["verification"]["audit_id"] for d in shard_docs.values() for c in d.get("citations") or []}
        kept_audits = [
            a
            for aid, a in sorted(audits_by_id.items())
            if a.get("connection_class") != "citation" or "canary" in aid or aid in used_cit_aids
        ]
        audits_doc["audits"] = kept_audits
        rebuild_and_commit_corpus_indexes(
            data_dir=DATA_DIR,
            shard_docs=shard_docs,
            changed_shard_writes=changed_shard_writes,
            audits_doc=audits_doc,
            verify_citation_audits=True,
            stage="repair_editorial_punct",
        )
    else:
        for sp, doc in changed_shard_writes:
            atomic_write_json(sp, doc)

    print(
        f"Deterministic repair complete: {changed_shards}/{len(shard_docs)} shards updated, "
        f"{punct_segs_repaired} segments punct-repaired, inner verses {iv_before} -> {iv_after}."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Repair citations, inner verses, diyuk, and editorial punctuation.")
    ap.add_argument("--no-indexes", action="store_true", help="Skip rebuilding toc/sources/audits/manifest")
    args = ap.parse_args()
    return run_repair(rebuild_indexes=not args.no_indexes)


if __name__ == "__main__":
    raise SystemExit(main())
