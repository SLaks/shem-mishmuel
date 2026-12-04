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
import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timezone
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
import unresolved_sources_store as uss  # noqa: E402


def _load_merge_vag() -> Any:
    spec = importlib.util.spec_from_file_location("merge_vague_citations", SCRIPTS_DIR / "merge_vague_citations.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["merge_vague_citations"] = mod
    spec.loader.exec_module(mod)
    return mod


DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_PATH = DATA_DIR / "audits" / "audits.json"
MANIFEST_PATH = DATA_DIR / "manifest.json"
SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"


def run_repair(rebuild_indexes: bool = True) -> int:
    MERGE_VAG = _load_merge_vag()
    conn = sqlite3.connect(str(SQLITE_PATH))
    cur = conn.cursor()
    lic_resolver = slr.SourceLicenseResolver()

    audits_doc = json.loads(AUDITS_PATH.read_text(encoding="utf-8"))
    audits_by_id: dict[str, dict[str, Any]] = {a["audit_id"]: a for a in audits_doc["audits"]}

    shard_docs: dict[str, dict[str, Any]] = {}
    shard_paths: dict[str, Path] = {}
    changed_shards = 0
    punct_segs_repaired = 0
    iv_before = 0
    iv_after = 0

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shard_paths[mid] = sp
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
        ch_nk = rnh.apply_post_merge_overlay_to_doc(doc, cur)
        if ch_cit or ch_punct or ch_lic or ch_nk:
            changed_shards += 1
            sp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    conn.close()

    if rebuild_indexes:
        det_total = 0
        blind_total = 0
        unconf_total = 0
        cit_count_by_mid: dict[str, int] = {}
        used_cit_aids: set[str] = set()
        for mid, doc in sorted(shard_docs.items()):
            cits = doc.get("citations") or []
            cit_count_by_mid[mid] = len(cits)
            for c in cits:
                used_cit_aids.add(c["verification"]["audit_id"])
                st = c["verification"]["status"]
                if st == "unconfirmed_marked_circle" or c.get("source_text_available") is False:
                    unconf_total += 1
                elif c["verification"]["method"] == "deterministic_ngram":
                    det_total += 1
                else:
                    blind_total += 1

        toc_doc = json.loads(TOC_PATH.read_text(encoding="utf-8"))
        for vol in toc_doc["volumes"]:
            for sec in vol["sections"]:
                for yr in sec["years"]:
                    for m_entry in yr["maamarim"]:
                        m_entry["stats"]["citation_count"] = cit_count_by_mid[m_entry["maamar_id"]]
        TOC_PATH.write_text(json.dumps(toc_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        sources_doc = MERGE_VAG.rebuild_sources_index(shard_docs)
        SOURCES_PATH.write_text(json.dumps(sources_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        uss.rebuild_unresolved_sources_from_shards(shard_docs)

        # Keep non-citation audits, canary audits, and all citation audits referenced by shards
        kept_audits = [
            a
            for aid, a in sorted(audits_by_id.items())
            if a.get("connection_class") != "citation"
            or "canary" in aid
            or aid in used_cit_aids
        ]
        audits_doc["audits"] = kept_audits
        AUDITS_PATH.write_text(json.dumps(audits_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        manifest_doc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        manifest_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
        manifest_doc.setdefault("provenance", {})["source_licenses"] = slr.build_manifest_source_licenses(shard_docs)
        vs = manifest_doc["verification_summary"]
        vs["citations_verified_deterministic"] = det_total
        vs["citations_verified_blind_agent"] = blind_total
        vs["citations_unconfirmed_marked"] = unconf_total
        MANIFEST_PATH.write_text(json.dumps(manifest_doc, ensure_ascii=False, indent=2), encoding="utf-8")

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
