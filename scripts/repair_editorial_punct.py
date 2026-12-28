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
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_highlighter as ch
import hebrew_ref_resolver as hrr
import merge_extracted_citations as mec
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import source_license_resolver as slr
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore, resolve_learning_path
from smlib.audits_store import load_audits_doc
from smlib.catalog import STREAM_LABELS_HE
from smlib.citation_actions import execute_citation_action
from smlib.citation_scorer import (
    SCORER_VERSION,
    CitationCorpusContext,
)
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import trim_word_boundary
from smlib.io import serialize_json_bytes, open_readonly_or_empty_sqlite
from smlib.logging_utils import get_logger
from smlib.work_matcher import prefer_author_he
from smlib.works_registry import get_works_registry

log = get_logger("repair_editorial_punct")


DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_DIR = DATA_DIR / "audits"
MANIFEST_PATH = DATA_DIR / "manifest.json"
SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"


_OTZARIA_CHUNK_TAIL_RE = re.compile(r"\s*#\d+$")
_HEB_CHAR_RE = re.compile(r"[\u05D0-\u05EA]")


def _repair_kushya_links(doc: dict[str, Any]) -> bool:
    """Bidirectionally sync `mavo.kushyos[].resolved_in_segs` and `segments[].resolves_kushya_ids`."""
    segs = doc.get("segments") or []
    segs_by_idx = {int(s["seg_index"]): s for s in segs if s.get("seg_index") is not None}
    kushyos = (doc.get("mavo") or {}).get("kushyos") or []
    kush_by_id = {k.get("kushya_id"): k for k in kushyos if k.get("kushya_id")}
    changed = False
    for kid, k_obj in kush_by_id.items():
        for r_sidx in k_obj.get("resolved_in_segs") or []:
            seg = segs_by_idx.get(int(r_sidx))
            if seg is not None:
                cur_rks = list(seg.get("resolves_kushya_ids") or [])
                if kid not in cur_rks:
                    cur_rks.append(kid)
                    seg["resolves_kushya_ids"] = cur_rks
                    changed = True
    for seg in segs:
        sidx = seg.get("seg_index")
        if sidx is None:
            continue
        si = int(sidx)
        for kid in seg.get("resolves_kushya_ids") or []:
            k_obj = kush_by_id.get(kid)
            if k_obj is not None:
                cur_rs = [int(x) for x in (k_obj.get("resolved_in_segs") or [])]
                if si not in cur_rs:
                    k_obj["resolved_in_segs"] = sorted(cur_rs + [si])
                    changed = True
    return changed


def _repair_citations_metadata_and_anachronisms(
    doc: dict[str, Any],
    cur: sqlite3.Cursor,
    works_reg: Any,
    score_ctx: CitationCorpusContext,
    store: AdaptiveLearningStore,
) -> bool:
    """Replace/prune POST_1926 citations and normalize category/display_ref_he."""
    changed = False
    cits = list(doc.get("citations") or [])
    kept_cits: list[dict[str, Any]] = []
    pruned_ids: set[str] = set()
    pruned_refs: set[str] = set()

    for cit in cits:
        sref = str(cit.get("sefaria_ref") or "").strip()
        flags = ((cit.get("verification") or {}).get("accuracy_scores") or {}).get("action_flags") or []
        is_post1926 = "POST_1926_ANACHRONISM" in flags or (
            sref and not sref.startswith("Shem MiShmuel") and works_reg.is_post_1926_or_copyrighted(sref)
        )
        if is_post1926:
            res = execute_citation_action(
                doc,
                cit,
                flag="POST_1926_ANACHRONISM",
                ctx=score_ctx,
                sqlite_cur=cur,
                store=store,
            )
            new_flags = ((cit.get("verification") or {}).get("accuracy_scores") or {}).get("action_flags") or []
            new_sref = str(cit.get("sefaria_ref") or "").strip()
            still_post1926 = "POST_1926_ANACHRONISM" in new_flags or works_reg.is_post_1926_or_copyrighted(new_sref)
            if res.get("status") == "applied_dropped" or still_post1926:
                pruned_ids.add(str(cit.get("citation_id") or ""))
                pruned_refs.add(sref)
                changed = True
                continue
            changed = True
        kept_cits.append(cit)

    if pruned_ids:
        for cit in kept_cits:
            for field in ("cited_via", "chain_children"):
                nodes = cit.get(field)
                if isinstance(nodes, list):
                    filtered = [
                        n for n in nodes if (n.get("citation_id") if isinstance(n, dict) else n) not in pruned_ids
                    ]
                    if len(filtered) != len(nodes):
                        if filtered:
                            cit[field] = filtered
                        else:
                            cit.pop(field, None)
        doc["citations"] = kept_cits

    for cit in doc.get("citations") or []:
        sref = str(cit.get("sefaria_ref") or "").strip()
        if not sref:
            continue
        new_cat = hrr.citation_category_for_ref(sref, str(cit.get("category") or ""))
        if new_cat and new_cat != cit.get("category"):
            cit["category"] = new_cat
            changed = True
        disp = str(cit.get("display_ref_he") or "")
        if not hrr.is_curated_composite_ref_he(sref, disp):
            try:
                new_disp = hrr.resolve_hebrew_ref(sref, disp)
                if new_disp != disp:
                    cit["display_ref_he"] = new_disp
                    changed = True
            except (ValueError, sqlite3.Error) as exc:
                log.debug("resolve_hebrew_ref skipped for %s: %s", sref, exc)

    # Resync opening_anchor only if its target was pruned or its focus_quote_he cuts mid-word
    oa = (doc.get("mavo") or {}).get("opening_anchor")
    if isinstance(oa, dict):
        oa_ref = str(oa.get("sefaria_ref") or "").strip()
        confirmed = [
            c
            for c in (doc.get("citations") or [])
            if (c.get("verification") or {}).get("status") != "unconfirmed_marked_circle"
        ]
        if oa_ref in pruned_refs and confirmed:
            min_seg = min(int(c.get("seg_index") or 1) for c in confirmed)
            first_c = next((c for c in confirmed if int(c.get("seg_index") or 1) == min_seg), confirmed[0])
            oa["display_ref_he"] = first_c["display_ref_he"]
            oa["sefaria_ref"] = first_c["sefaria_ref"]
            oa["sefaria_url"] = first_c["sefaria_url"]
            oa["focus_quote_he"] = trim_word_boundary(first_c["source_anchor"]["exact_text"], 90)
            changed = True
        elif (
            oa.get("focus_quote_he")
            and len(oa["focus_quote_he"]) >= 95
            and _HEB_CHAR_RE.match(oa["focus_quote_he"][-1])
        ):
            s1_raw = str(((doc.get("segments") or [{}])[0]).get("source_raw") or "")
            fq = oa["focus_quote_he"]
            if fq in s1_raw:
                idx = s1_raw.index(fq) + len(fq)
                if idx < len(s1_raw) and _HEB_CHAR_RE.match(s1_raw[idx]):
                    oa["focus_quote_he"] = trim_word_boundary(fq, len(fq) - 1)
                    changed = True
    return changed


def _repair_parallels_metadata(doc: dict[str, Any], works_reg: Any) -> bool:
    """Fix generic/colliding parallel authors, strip Otzaria chunk IDs, and undo mid-word cuts."""
    changed = False
    maamar_dh = str((doc.get("title") or {}).get("dibur_hamatchil_he") or "").strip()
    for par in doc.get("parallels") or []:
        p_sref = str(par.get("sefaria_ref") or "").strip()
        p_prov = str(par.get("source_provider") or "sefaria")
        p_src_tbl = (
            "shem_mishmuel_corpus"
            if p_sref.startswith("Shem MiShmuel")
            else ("segments" if p_prov == "sefaria" else "external_segments")
        )
        tw = par.get("target_work")
        if isinstance(tw, dict):
            w_ent = works_reg.lookup_any(p_src_tbl, p_sref, work_he=str(tw.get("sefer_he") or ""))
            if w_ent is not None:
                if w_ent.work_id == "siftei_kohen_torah":
                    if tw.get("sefer_he") != w_ent.sefer_he:
                        tw["sefer_he"] = w_ent.sefer_he
                        changed = True
                    if tw.get("author_he") != w_ent.author_he:
                        tw["author_he"] = w_ent.author_he
                        changed = True
                    if tw.get("intellectual_stream") != w_ent.intellectual_stream:
                        tw["intellectual_stream"] = w_ent.intellectual_stream
                        tw["stream_label_he"] = STREAM_LABELS_HE.get(
                            w_ent.intellectual_stream, tw.get("stream_label_he", "")
                        )
                        changed = True
                else:
                    new_auth = prefer_author_he(
                        str(tw.get("author_he") or ""),
                        w_ent.author_he,
                        str(tw.get("sefer_he") or ""),
                    )
                    if new_auth and new_auth != tw.get("author_he"):
                        tw["author_he"] = new_auth
                        changed = True
        disp = str(par.get("display_ref_he") or "")
        cleaned_disp = _OTZARIA_CHUNK_TAIL_RE.sub("", disp).strip()
        if cleaned_disp != disp:
            par["display_ref_he"] = cleaned_disp
            changed = True
        dh = str(par.get("dibur_hamatchil_he") or "")
        if dh and len(dh) in (39, 40) and _HEB_CHAR_RE.match(dh[-1]):
            if maamar_dh.startswith(dh) and len(maamar_dh) > len(dh):
                restored = trim_word_boundary(maamar_dh, 64)
                if len(restored) >= len(dh):
                    par["dibur_hamatchil_he"] = restored
                    changed = True
            else:
                trimmed = trim_word_boundary(dh, len(dh) - 1)
                if trimmed and trimmed != dh:
                    par["dibur_hamatchil_he"] = trimmed
                    changed = True
        oln = str(par.get("one_line_note_he") or "")
        if (
            oln
            and 115 <= len(oln) <= 122
            and not oln.endswith((".", "!", "?", "״", '"'))
            and _HEB_CHAR_RE.match(oln[-1])
        ):
            fn = str(par.get("footnote_he") or "").strip()
            first_sent = fn.split(".")[0].strip() if fn else ""
            if first_sent.startswith(oln) and len(first_sent) > len(oln):
                par["one_line_note_he"] = first_sent + "."
                changed = True
            else:
                trimmed_oln = trim_word_boundary(oln, len(oln) - 1)
                if trimmed_oln and trimmed_oln != oln:
                    par["one_line_note_he"] = trimmed_oln
                    changed = True
    return changed


def run_repair(*, run_dir: Path | None = None) -> int:
    lic_resolver = slr.SourceLicenseResolver()
    ctx_overrides = rnh.load_contextual_overrides()
    rt_overrides = rtr.load_contextual_overrides()
    works_reg = get_works_registry()

    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    audits_by_id: dict[str, dict[str, Any]] = {a["audit_id"]: a for a in audits_doc["audits"]}

    shard_docs: dict[str, dict[str, Any]] = {}
    shard_paths: dict[str, Path] = {}
    prior_hashes: dict[str, str] = {}
    changed_shard_writes: list[tuple[Path, dict[str, Any]]] = []
    changed_shards = 0
    punct_segs_repaired = 0
    iv_before = 0
    iv_after = 0

    scoped_mids: set[str] | None = None
    if run_dir is not None:
        from smlib.schemas import resolve_run_scope

        scoped_mids = {sp.stem for sp in resolve_run_scope(run_dir, SHARDS_DIR).shard_paths}

    all_paths = sorted(SHARDS_DIR.rglob("*.json"))
    all_needed_refs: set[str] = set()
    for sp in all_paths:
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shard_docs[mid] = doc
        shard_paths[mid] = sp
        prior_hashes[mid] = hashlib.sha1(serialize_json_bytes(doc)).hexdigest()
        if scoped_mids is None or mid in scoped_mids:
            for c in doc.get("citations") or []:
                sr = str(c.get("sefaria_ref") or "").strip()
                if sr and not sr.startswith("External:"):
                    all_needed_refs.add(sr)

    score_ctx = (
        CitationCorpusContext.from_sqlite(SQLITE_PATH, needed_refs=all_needed_refs)
        if SQLITE_PATH.exists()
        else CitationCorpusContext()
    )

    def _run_with_store(lrn_store: AdaptiveLearningStore) -> None:
        nonlocal changed_shards, punct_segs_repaired, iv_before, iv_after
        with open_readonly_or_empty_sqlite(SQLITE_PATH) as conn:
            cur = conn.cursor()
            shingle_index = rnh.build_tanach_shingle_index(cur)
            for mid, doc in sorted(shard_docs.items()):
                if scoped_mids is not None and mid not in scoped_mids:
                    continue
                sp = shard_paths[mid]
                iv_before += sum(1 for c in doc.get("citations", []) if c["citation_id"].startswith("cit-iv-"))
                # Prune anachronisms & fix metadata BEFORE chain/diyuk processing.
                ch_meta = _repair_citations_metadata_and_anachronisms(doc, cur, works_reg, score_ctx, lrn_store)
                ch_cit = ccb.process_shard_chains_and_diyuk(
                    doc,
                    sqlite_cur=cur,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic_resolver,
                )
                iv_after += sum(1 for c in doc.get("citations", []) if c["citation_id"].startswith("cit-iv-"))
                ch_kush = _repair_kushya_links(doc)
                ch_par = _repair_parallels_metadata(doc, works_reg)

                # Apply canonical nikud overlay BEFORE RT/editorial punctuation checks.
                ch_nk = rnh.apply_post_merge_overlay_to_doc(
                    doc, cur, ctx_overrides=ctx_overrides, shingle_index=shingle_index
                )
                ch_rt = False
                by_seg: dict[int, list[dict[str, Any]]] = {}
                for c in doc.get("citations") or []:
                    by_seg.setdefault(int(c["seg_index"]), []).append(c)
                ch_punct = False
                for seg in doc.get("segments", []):
                    si = int(seg["seg_index"])
                    new_rts = rtr.extract_rashei_tevos(
                        seg["source_raw"],
                        maamar_id=mid,
                        seg_index=si,
                        contextual_overrides=rt_overrides,
                    )
                    if new_rts != seg.get("rashei_tevos"):
                        seg["rashei_tevos"] = new_rts
                        ch_rt = True
                    if mec.repair_segment_editorial_punct(seg, by_seg.get(si, [])):
                        ch_punct = True
                        punct_segs_repaired += 1

                ch_lic = slr.enrich_shard_licenses(doc, lic_resolver)
                if ch_punct or ch_cit or ch_meta:
                    sync_shard_editorial(doc, create_if_missing=True)
                # Recompute quote_spans and diyuk_span LAST after chain/editorial refinements.
                ch_hl = ch.annotate_shard_citations(doc)

                needs_score = (
                    ch_cit
                    or ch_meta
                    or any(
                        ((c.get("verification") or {}).get("accuracy_scores") or {}).get("scorer_version")
                        != SCORER_VERSION
                        for c in (doc.get("citations") or [])
                    )
                )
                if needs_score:
                    if doc.get("citations") or []:
                        import shard_finalizer as sf

                        sf.score_and_enforce_status_lattice(doc, score_ctx, sqlite_conn=conn, audits_by_id=audits_by_id)
                    if sync_shard_editorial(doc, create_if_missing=True):
                        ch_punct = True
                        ch_hl = ch.annotate_shard_citations(doc) or ch_hl

                cand_hash = hashlib.sha1(serialize_json_bytes(doc)).hexdigest()
                if (
                    ch_cit
                    or ch_meta
                    or ch_kush
                    or ch_par
                    or ch_rt
                    or ch_punct
                    or ch_lic
                    or ch_nk
                    or ch_hl
                    or cand_hash != prior_hashes[mid]
                ):
                    changed_shards += 1
                    changed_shard_writes.append((sp, doc))

    eff_lp = resolve_learning_path(run_dir if run_dir is not None else ROOT, repo_root=ROOT)
    if eff_lp is not None:
        AdaptiveLearningStore.locked_update(eff_lp, _run_with_store)
    else:
        _fb_store = AdaptiveLearningStore.load(DEFAULT_LEARNING_PATH)
        if _fb_store.degraded:
            raise RuntimeError("Refusing repair_editorial_punct on degraded AdaptiveLearningStore load.")
        _run_with_store(_fb_store)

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
        sqlite_path=SQLITE_PATH,
        stage="repair_editorial_punct",
    )

    print(
        f"Deterministic repair complete: {changed_shards}/{len(shard_docs)} shards updated, "
        f"{punct_segs_repaired} segments punct-repaired, inner verses {iv_before} -> {iv_after}."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Repair citations, inner verses, diyuk, and editorial punctuation.")
    ap.add_argument(
        "--run-dir", default=None, help="Optional run dir to scope repair strictly to its range_plan sections"
    )
    args = ap.parse_args()
    return run_repair(run_dir=Path(args.run_dir) if args.run_dir else None)


if __name__ == "__main__":
    raise SystemExit(main())
