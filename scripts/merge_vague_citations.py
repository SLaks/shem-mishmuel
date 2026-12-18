"""Idempotently merge blind-verified vague-reference citations and rebuild indexes."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from contextlib import ExitStack
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import citation_chain_builder as ccb
import citation_zone_matcher as czm
import external_source_resolver as esr
import citation_highlighter as ch
import hebrew_ref_resolver as hrr
import select_and_prepare_vague_blind as spvb
import source_license_resolver as slr
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore, resolve_learning_path
from smlib.audits_store import load_audits_doc
from smlib.blind import (
    coerce_verdict,
    enforce_canary_gate,
    gate,
    load_typed_verdicts_map,
)
from smlib.catalog import (
    CANONICAL_BOOK_ORDER,
    CORPUS_META,
    ROLE_HE_MAP,
    SECTION_META_BY_ID,
    classify_citation_usage,
    compute_sort_key,
)
from smlib.chronology import classify_witness_chronology
from smlib.citation_scorer import CitationCorpusContext, score_maamar_citations
from smlib.collective_motifs import (
    canonicalize_source_url,
    classify_cue_multiplicity,
    extract_provider_from_ref,
)
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import trim_word_boundary
from smlib.io import open_readonly_or_empty_sqlite
from smlib.schemas import BlindCitationVerdict, resolve_citation_mode_and_status

from smlib.works_registry import get_works_registry

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_DIR = DATA_DIR / "audits"
MANIFEST_PATH = DATA_DIR / "manifest.json"

LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
INVENTORY_PATH = LOCAL_DB / "vague_refs_inventory.json"
_ORIG_DEFAULT_LEARNING_PATH = DEFAULT_LEARNING_PATH
AUTHORED_PATH = LOCAL_DB / "vague_authored" / "vauthored_consolidated.json"
BLIND_KEY_PATH = LOCAL_DB / "vague_blind_key.json"
VERDICTS_DIR = LOCAL_DB / "vague_blind_verdicts"

SORTED_BOOK_PREFIXES = sorted(CANONICAL_BOOK_ORDER.items(), key=lambda kv: len(kv[0]), reverse=True)

CORPUS_TO_CITATION_CAT = {cid: meta.citation_category for cid, meta in get_works_registry().corpora.items()}


def slugify_book(prefix: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", prefix.lower()).strip("-") or "source"


def match_canonical_book(sefaria_ref: str, fallback_cat: str = "") -> tuple[str, str, str, int]:
    """Match a Sefaria ref against canonical book tables on strict word/delimiter boundaries."""
    return hrr.resolve_book_meta(sefaria_ref, fallback_cat)


def citation_category_for_ref(sefaria_ref: str, sqlite_cat: str | None) -> str:
    """Map a Sefaria ref into CitationEntry.category schema enum."""
    return hrr.citation_category_for_ref(sefaria_ref, sqlite_cat or "")


EXACT_HE_REF_OVERRIDES: dict[str, str] = {
    "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1": "עבודת ישראל, ספר בראשית, דרושים לחנוכה א׳",
    "Beit Yaakov on Torah, Vayeshev 10:1-10": "בית יעקב על התורה, פרשת וישב י׳:א׳–י׳",
    "Bnei Yissaschar, Kislev and Tevet 3:14:1": "בני יששכר, מאמרי חדשי כסלו וטבת ג׳:י״ד:א׳",
    "Bnei Yissaschar, Kislev and Tevet 4:88:8": "בני יששכר, מאמרי חדשי כסלו וטבת ד׳:פ״ח:ח׳",
    "Maor VaShemesh, Miketz 11": "מאור ושמש, פרשת מקץ י״א",
    "Ner Mitzvah, Volume I 17": "נר מצוה, חלק א׳ י״ז",
    "Parashat Derakhim 1:48": "פרשת דרכים, דרוש א׳:מ״ח",
    "Peri Tzadik, Chanukah 16:1": "פרי צדיק, חנוכה ט״ז:א׳",
    "Sefat Emet, Genesis, For Chanuka 6:6": "שפת אמת, בראשית, לחנוכה ו׳:ו׳",
    "Sefat Emet, Genesis, For Chanuka 28:9": "שפת אמת, בראשית, לחנוכה כ״ח:ט׳",
    "Sefer HaIkkarim, Maamar 4:26:10": "ספר העקרים, מאמר ד׳:כ״ו:י׳",
    "Yismach Moshe, Vayeshev 9:5": "ישמח משה, פרשת וישב ט׳:ה׳",
}


def clean_display_ref_he(raw_he_ref: str | None, sefaria_ref: str) -> str:
    """Resolve and normalize canonical Hebrew display_ref_he using shared resolver."""
    ext_prov, _ = hrr.strip_external_ref_prefix(sefaria_ref)
    raw_clean = hrr.DOUBLE_SPACE_RE.sub(" ", (raw_he_ref or "").strip())
    if (
        ext_prov is not None
        and raw_clean
        and not hrr.ASCII_ALPHA_RE.search(raw_clean)
        and hrr.validate_display_ref_completeness(sefaria_ref, raw_clean) is None
    ):
        return raw_clean
    return hrr.resolve_hebrew_ref(sefaria_ref, raw_he_ref or "")


def load_blind_verdicts(verdicts_dir: Path | None = None) -> dict[str, BlindCitationVerdict]:
    eff_verdicts_dir = VERDICTS_DIR if verdicts_dir is None else verdicts_dir
    verdicts = load_typed_verdicts_map(eff_verdicts_dir, BlindCitationVerdict, pattern="verdicts_*.json")
    for bid, v in verdicts.items():
        gate(
            len(v.src_claim_he) >= 8 and len(v.tgt_claim_he) >= 8,
            "merge_vague_citations",
            "blank_claim",
            f"Blank claims on {bid}",
        )
    return verdicts


def rebuild_sources_index(shard_docs: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Rebuild data/indexes/sources.json consistently across citations and parallels."""
    reverse_sources: dict[tuple[str, str, str, int], dict[str, dict[str, Any]]] = defaultdict(dict)

    def _add_locus(
        bk_key: tuple[str, str, str, int],
        s_ref: str,
        s_url: str,
        disp_he: str,
        snippet_he: str,
        appearance: dict[str, Any],
        source_provider: str | None = None,
        source_url: str | None = None,
        source_license: str | None = None,
        source_license_url: str | None = None,
        source_version_title: str | None = None,
    ) -> None:
        loc_dict = reverse_sources[bk_key]
        if s_ref not in loc_dict:
            loc_obj: dict[str, Any] = {
                "sefaria_ref": s_ref,
                "sefaria_url": s_url,
                "display_ref_he": disp_he,
                "sort_key": compute_sort_key(s_ref),
                "canonical_snippet_he": trim_word_boundary(snippet_he, 180),
                "appearances": [],
            }
            if source_provider and source_provider != "unavailable":
                loc_obj["source_provider"] = source_provider
            if source_url:
                loc_obj["source_url"] = source_url
            if source_license:
                loc_obj["source_license"] = source_license
            if source_license_url:
                loc_obj["source_license_url"] = source_license_url
            if source_version_title:
                loc_obj["source_version_title"] = source_version_title
            loc_dict[s_ref] = loc_obj
        loc_dict[s_ref]["appearances"].append(appearance)

    for mid, doc in sorted(shard_docs.items()):
        sec_id = doc["section_id"]
        sec_meta = SECTION_META_BY_ID.get(sec_id, {"title_he": sec_id})
        sec_title_he = sec_meta["title_he"]
        yr_he = doc["year"]["hebrew"]
        hdr_he = doc["title"]["header_he"]

        for cit in doc.get("citations", []):
            if (
                cit["verification"]["status"] == "unconfirmed_marked_circle"
                or cit.get("source_text_available") is False
            ):
                continue
            s_ref = cit["sefaria_ref"]
            bk_key = match_canonical_book(s_ref, cit.get("category", ""))
            cit_disp = (
                cit["display_ref_he"]
                if hrr.is_curated_composite_ref_he(s_ref, cit.get("display_ref_he", ""))
                else hrr.resolve_hebrew_ref(s_ref, cit.get("display_ref_he", ""))
            )
            _add_locus(
                bk_key,
                s_ref,
                cit["sefaria_url"],
                cit_disp,
                cit["canonical_excerpt_he"],
                {
                    "maamar_id": mid,
                    "seg_index": cit["seg_index"],
                    "reference_kind": "citation",
                    "ref_id": cit["citation_id"],
                    "role_in_maamar": cit["usage_role"],
                    "role_label_he": ROLE_HE_MAP.get(cit["usage_role"], "מקור"),
                    "year_he": yr_he,
                    "section_title_he": sec_title_he,
                    "maamar_header_he": hdr_he,
                },
                source_provider=cit.get("source_provider"),
                source_url=cit.get("source_url"),
                source_license=cit.get("source_license"),
                source_license_url=cit.get("source_license_url"),
                source_version_title=cit.get("source_version_title"),
            )

        for par in doc.get("parallels", []):
            s_ref = par["sefaria_ref"]
            bk_key = match_canonical_book(s_ref, par["target_work"]["intellectual_stream"])
            _add_locus(
                bk_key,
                s_ref,
                par.get("sefaria_url", ""),
                hrr.resolve_hebrew_ref(s_ref, par.get("display_ref_he", "")),
                par["target_excerpt_he"],
                {
                    "maamar_id": mid,
                    "seg_index": par["seg_index"],
                    "reference_kind": "parallel_footnote",
                    "ref_id": par["parallel_id"],
                    "role_in_maamar": par["relationship_type"],
                    "role_label_he": ROLE_HE_MAP.get(par["relationship_type"], "השוואה"),
                    "year_he": yr_he,
                    "section_title_he": sec_title_he,
                    "maamar_header_he": hdr_he,
                },
                source_provider=par.get("source_provider"),
                source_url=par.get("source_url"),
                source_license=par.get("source_license"),
                source_license_url=par.get("source_license_url"),
                source_version_title=par.get("source_version_title"),
            )

    # Deduplicate same book_slug within a corpus if distinct canonical entries share a slug
    corpora_groups: dict[str, dict[str, tuple[str, int, dict[str, dict[str, Any]]]]] = defaultdict(dict)
    for (corp_id, bk_slug, bk_he, bk_ord), loc_dict in reverse_sources.items():
        if bk_slug not in corpora_groups[corp_id]:
            corpora_groups[corp_id][bk_slug] = (bk_he, bk_ord, dict(loc_dict))
        else:
            existing_he, existing_ord, merged_loci = corpora_groups[corp_id][bk_slug]
            for s_ref, loc in loc_dict.items():
                if s_ref not in merged_loci:
                    merged_loci[s_ref] = loc
                else:
                    merged_loci[s_ref]["appearances"].extend(loc["appearances"])
            corpora_groups[corp_id][bk_slug] = (existing_he, min(existing_ord, bk_ord), merged_loci)

    built_corpora: list[dict[str, Any]] = []
    for corp_id, (corp_he, corp_ord) in sorted(CORPUS_META.items(), key=lambda kv: kv[1][1]):
        slug_map = corpora_groups.get(corp_id)
        if not slug_map:
            continue
        bks_sorted = sorted(
            [
                (bk_slug, bk_he, bk_ord, sorted(loci.values(), key=lambda loc: loc["sort_key"]))
                for bk_slug, (bk_he, bk_ord, loci) in slug_map.items()
            ],
            key=lambda x: (x[2], x[1]),
        )
        built_books = [
            {
                "book_slug": bk_slug,
                "title_he": bk_he,
                "canonical_order": idx_b,
                "loci": sorted_loci,
            }
            for idx_b, (bk_slug, bk_he, _, sorted_loci) in enumerate(bks_sorted, 1)
        ]
        built_corpora.append(
            {
                "corpus_id": corp_id,
                "title_he": corp_he,
                "order": corp_ord,
                "books": built_books,
            }
        )
    return {"schema_version": "1.0.0", "corpora": built_corpora}


def _validate_no_duplicate_citations(mid: str, citations: list[dict[str, Any]]) -> None:
    """Fail if the same segment span is cited twice for the same target reference."""
    seen_anchors: set[tuple[int, int, int, str]] = set()
    for c in citations:
        ref_key = str(c.get("sefaria_ref") or c.get("display_ref_he") or "").strip()
        key = (c["seg_index"], c["source_anchor"]["char_start"], c["source_anchor"]["char_end"], ref_key)
        gate(key not in seen_anchors, "merge_vague_citations", "duplicate_anchor", f"Duplicate anchor {key} in {mid}")
        seen_anchors.add(key)


def is_blind_verdict_accepted(verdict_value: str | None) -> bool:
    """Return True only when a blind verdict explicitly confirms or girsa-confirms a citation."""
    return str(verdict_value or "") in ("accepted", "accepted_with_girsa_note")


def restore_existing_vague_citation(
    target_mid: str,
    target_cid: str,
    *,
    shard_docs: dict[str, dict[str, Any]],
    existing_cits_by_mid_cid: dict[tuple[str, str], dict[str, Any]],
    existing_audits_by_id: dict[str, dict[str, Any]],
    new_audits: list[dict[str, Any]],
    restored_cids: set[tuple[str, str]],
    restored_aids: set[str],
) -> bool:
    """Preserve a pre-existing verified `cit-vag-*` citation and its accepted audit if a backfill rejects."""
    orig_cit = existing_cits_by_mid_cid.get((target_mid, target_cid))
    if orig_cit is None or (target_mid, target_cid) in restored_cids:
        return False
    restored_cids.add((target_mid, target_cid))
    shard_docs[target_mid]["citations"].append(orig_cit)
    orig_aid = str((orig_cit.get("verification") or {}).get("audit_id") or "").strip()
    if orig_aid and orig_aid in existing_audits_by_id and orig_aid not in restored_aids:
        restored_aids.add(orig_aid)
        new_audits.append(existing_audits_by_id[orig_aid])
    return True


def score_scoped_vague_shards(
    shard_docs: Mapping[str, dict[str, Any]],
    scoped_mids: set[str] | None,
    *,
    sqlite_path: Path | None = None,
) -> int:
    """Attach 8-dimension `verification.accuracy_scores` onto all scoped shards after Step 6B merging."""
    eff_sqlite_path = SQLITE_PATH if sqlite_path is None else sqlite_path
    target_docs = [doc for mid, doc in sorted(shard_docs.items()) if scoped_mids is None or mid in scoped_mids]
    if not target_docs:
        return 0
    needed_refs = {
        str(c.get("sefaria_ref") or "").strip()
        for doc in target_docs
        for c in (doc.get("citations") or [])
        if c.get("sefaria_ref")
    }
    scorer_ctx = (
        CitationCorpusContext.from_sqlite(eff_sqlite_path, needed_refs=needed_refs)
        if eff_sqlite_path.exists()
        else CitationCorpusContext()
    )
    scored_docs = 0
    with open_readonly_or_empty_sqlite(eff_sqlite_path) as score_con:
        for doc in target_docs:
            if doc.get("citations"):
                score_maamar_citations(doc, scorer_ctx, sqlite_conn=score_con, write_into_doc=True)
                scored_docs += 1
    return scored_docs


def record_vague_run_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    inv_by_id: dict[str, dict[str, Any]],
    authored_by_id: dict[str, dict[str, Any]],
    blind_meta: dict[str, dict[str, Any]],
    real_bid_by_vid: dict[str, str],
    verdicts: Mapping[str, BlindCitationVerdict | Mapping[str, Any]],
) -> dict[str, Any]:
    """Record Canary-verified vague-attribution verdicts into `store` (skipping Canaries)."""
    if store.has_applied_run("vague", run_id):
        return {"skipped_already_applied": True, "run_id": run_id}
    processed = 0
    seen_bids: set[str] = set()
    zone_outcomes = []

    def _record_one(vid: str, bid: str, inv_it: dict[str, Any]) -> None:
        nonlocal processed
        if not bid or bid in seen_bids or bid not in blind_meta or blind_meta[bid].get("is_canary"):
            return
        v_raw = verdicts.get(bid)
        if not v_raw:
            return
        seen_bids.add(bid)
        meta = blind_meta[bid]
        v_obj = coerce_verdict(v_raw, BlindCitationVerdict, fallback_id=bid)
        accepted = v_obj.is_accepted
        obs = "accept" if accepted else "reject"
        sref = str(meta.get("candidate_sefaria_ref") or "").strip()
        cue = spvb.strip_nikud(str(inv_it.get("cue") or "")).strip()
        mid = str(inv_it.get("maamar_id") or "")
        motif_sig = str(meta.get("motif_signature") or inv_it.get("motif_signature") or "").strip()
        store.record_channel_metric("vague", "sefaria_match", outcome=("accepted" if accepted else "rejected"))
        if sref:
            store.record_observation("vague", "rejected_vague_refs", sref, outcome=obs, source_id=mid, run_id=run_id)
        if cue and sref:
            store.record_observation(
                "vague", "rejected_cue_targets", f"{cue}|{sref}", outcome=obs, source_id=mid, run_id=run_id
            )
            work_pref = sref.split(",")[0].strip()
            if accepted and work_pref:
                store.record_observation(
                    "vague",
                    "learned_cue_work_priors",
                    cue,
                    outcome="accept",
                    source_id=mid,
                    run_id=run_id,
                    payload={"work_prefix": work_pref},
                )
        if motif_sig and sref:
            store.record_observation(
                "vague",
                "rejected_motif_targets",
                f"{motif_sig}|{sref}",
                outcome=obs,
                source_id=mid,
                run_id=run_id,
            )
        if cue:
            store.record_observation("vague", "learned_collective_cues", cue, outcome=obs, source_id=mid, run_id=run_id)
            store.record_observation(
                "vague", "suppressed_collective_cues", cue, outcome=obs, source_id=mid, run_id=run_id
            )
            if sref:
                zo = czm.make_zone_outcome(
                    cue_or_text=cue,
                    sefaria_ref=sref,
                    accepted=accepted,
                    maamar_id=mid,
                )
                if zo is not None:
                    zone_outcomes.append(zo)
        processed += 1

    for vid, inv_it in sorted(inv_by_id.items()):
        dec = authored_by_id.get(vid)
        if not dec or dec.get("resolution") != "sefaria_match":
            continue
        bid = real_bid_by_vid.get(vid)
        if bid:
            _record_one(vid, bid, inv_it)

    for bid, meta in sorted(blind_meta.items()):
        if meta.get("is_canary") or bid in seen_bids:
            continue
        vid = str(meta.get("vague_id") or "")
        inv_it = inv_by_id.get(vid)
        if inv_it:
            _record_one(vid, bid, inv_it)

    if zone_outcomes:
        store.record_zone_feedback(f"vague:{run_id}", zone_outcomes)
    store.mark_run_applied("vague", run_id)
    return {"skipped_already_applied": False, "run_id": run_id, "processed": processed}


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Merge blind-verified vague-reference citations non-destructively and rebuild indexes."
    )
    ap.add_argument(
        "--run-dir",
        required=True,
        help="Run directory containing vague_refs_inventory.json, vague_authored/, and vague_blind_verdicts/",
    )
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    base_dir = run_dir
    inv_path = base_dir / "vague_refs_inventory.json"
    authored_dir = base_dir / "vague_authored"
    blind_key_path = base_dir / "vague_blind_key.json"
    verdicts_dir = base_dir / "vague_blind_verdicts"

    inv_raw = json.loads(inv_path.read_text(encoding="utf-8"))
    inv_by_id = {x["vague_id"]: x for x in inv_raw.get("items", [])}
    if not inv_by_id:
        print(f"No unresolved vague items in {inv_path}; skipping merge without modifying shards.")
        return 0

    authored_by_id = spvb.load_vague_authored(authored_dir)
    blind_key = json.loads(blind_key_path.read_text(encoding="utf-8"))
    blind_meta = blind_key["blind_items_meta"]
    verdicts = load_blind_verdicts(verdicts_dir)

    gate(
        set(verdicts) == set(blind_meta),
        "merge_vague_citations",
        "verdict_key_mismatch",
        "Mismatch between blind key and verdicts",
    )
    real_bids_by_vid: dict[str, list[str]] = defaultdict(list)
    real_bid_by_vid: dict[str, str] = {}
    for bid, m in sorted(blind_meta.items()):
        if m.get("is_canary"):
            continue
        members = m.get("member_vague_ids") or [m["vague_id"]]
        for mvid in members:
            real_bids_by_vid[str(mvid)].append(bid)
            if m.get("witness_role", "primary") == "primary" and str(mvid) not in real_bid_by_vid:
                real_bid_by_vid[str(mvid)] = bid
    for mvid, bids in real_bids_by_vid.items():
        if mvid not in real_bid_by_vid and bids:
            real_bid_by_vid[mvid] = bids[0]
    canary_bids = [bid for bid, m in sorted(blind_meta.items()) if m["is_canary"]]

    canary_false_accepts = sum(1 for bid in canary_bids if verdicts[bid].is_canary_false_accept)
    enforce_canary_gate(
        len(canary_bids),
        canary_false_accepts,
        max_rate=0.0,
        min_decoys=1 if real_bid_by_vid else 0,
        stage="merge_vague_citations",
    )

    run_cids = {str(x.get("existing_citation_id") or f"cit-{vid}") for vid, x in inv_by_id.items()} | {
        f"cit-{vid}" for vid in inv_by_id
    }
    run_aids = (
        {f"aud-{cid}" for cid in run_cids}
        | {f"aud-cit-{vid}" for vid in inv_by_id}
        | {f"aud-{blind_meta[bid]['vague_id']}" for bid in canary_bids}
    )
    scoped_mids = {x["maamar_id"] for x in inv_by_id.values()} if run_dir else None

    shard_paths: dict[str, Path] = {}
    shard_docs: dict[str, dict[str, Any]] = {}
    existing_cits_by_mid_cid: dict[tuple[str, str], dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        if scoped_mids is None or mid in scoped_mids:
            kept_cits: list[dict[str, Any]] = []
            for c in doc.get("citations", []):
                if c["citation_id"] in run_cids:
                    existing_cits_by_mid_cid[(mid, c["citation_id"])] = c
                else:
                    kept_cits.append(c)
            doc["citations"] = kept_cits
        shard_paths[mid] = sp
        shard_docs[mid] = doc

    def _is_in_run_audit_scope(aid: str) -> bool:
        if scoped_mids is None:
            return aid.startswith(("aud-cit-vag-", "aud-canary-vag-"))
        return aid in run_aids or any(aid.startswith(f"{base}-w") for base in run_aids)

    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    base_audits: list[dict[str, Any]] = []
    existing_audits_by_id: dict[str, dict[str, Any]] = {}
    for a in audits_doc["audits"]:
        if _is_in_run_audit_scope(a["audit_id"]):
            existing_audits_by_id[a["audit_id"]] = a
        else:
            base_audits.append(a)

    new_audits: list[dict[str, Any]] = []
    restored_cids: set[tuple[str, str]] = set()
    restored_aids: set[str] = set()

    def _restore_existing(target_mid: str, target_cid: str) -> bool:
        return restore_existing_vague_citation(
            target_mid,
            target_cid,
            shard_docs=shard_docs,
            existing_cits_by_mid_cid=existing_cits_by_mid_cid,
            existing_audits_by_id=existing_audits_by_id,
            new_audits=new_audits,
            restored_cids=restored_cids,
            restored_aids=restored_aids,
        )

    counts = {
        "accepted_sefaria": 0,
        "accepted_girsa": 0,
        "rejected_blind": 0,
        "external_circle": 0,
        "external_provider_resolved": 0,
        "canary_rejected": 0,
    }
    extra_meta_by_cid: dict[str, dict[str, Any]] = {}

    with ExitStack() as stack:
        conn = stack.enter_context(open_readonly_or_empty_sqlite(SQLITE_PATH))
        cur = conn.cursor()

        seg_cols = {r[1] for r in cur.execute("PRAGMA table_info(segments)").fetchall()}
        has_ext_tbl = (
            cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'").fetchone()
            is not None
        )
        era_expr = "era_year" if "era_year" in seg_cols else "NULL"
        stream_expr = "intellectual_stream" if "intellectual_stream" in seg_cols else "''"

        def fetch_seg(sref: str) -> tuple[str, str, str | None, str, str, str, int | None, str]:
            row = cur.execute(
                f"SELECT sefaria_url, he_text, category, COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref)), {era_expr}, {stream_expr} "
                "FROM segments WHERE sefaria_ref=?",
                (sref,),
            ).fetchone()
            if row is not None:
                yr = int(row[4]) if row[4] is not None else classify_witness_chronology(sref, row[2] or "")[1]
                return (
                    row[0] or canonicalize_source_url(sref, "sefaria"),
                    row[1],
                    row[2],
                    clean_display_ref_he(row[3], sref),
                    "sefaria",
                    row[0] or canonicalize_source_url(sref, "sefaria"),
                    yr,
                    row[5] or "",
                )
            erow = (
                cur.execute(
                    "SELECT source_url, he_text, category, COALESCE(NULLIF(he_ref, ''), work_he), provider, work_he "
                    "FROM external_segments WHERE ext_ref=?",
                    (sref,),
                ).fetchone()
                if has_ext_tbl
                else None
            )
            gate(erow is not None, "merge_vague_citations", "missing_sqlite_segment", f"Missing SQLite segment: {sref}")
            if erow is None:
                raise RuntimeError(f"Unreachable: missing SQLite segment {sref}")
            prov = str(erow[4] or extract_provider_from_ref(sref))
            disp_raw = erow[3] or erow[5] or sref
            _, yr = classify_witness_chronology(sref, erow[2] or "")
            return (
                "",
                erow[1],
                erow[2],
                clean_display_ref_he(disp_raw, sref),
                prov,
                str(erow[0] or ""),
                yr,
                str(erow[2] or ""),
            )

        ext_matcher = esr.LocalMultiProviderMatcher(db_path=SQLITE_PATH)
        stack.callback(ext_matcher.close)

        for vid, inv_it in sorted(inv_by_id.items()):
            dec = authored_by_id[vid]
            res = dec["resolution"]
            mid = inv_it["maamar_id"]
            seg_idx = inv_it["seg_index"]
            doc = shard_docs[mid]
            segs_by_idx = {s["seg_index"]: s for s in doc["segments"]}
            seg_obj = segs_by_idx[seg_idx]
            anc = inv_it["source_anchor"]
            gate(
                seg_obj["source_raw"][anc["char_start"] : anc["char_end"]] == anc["exact_text"],
                "merge_vague_citations",
                "anchor_slice_mismatch",
                f"Anchor slice mismatch on {vid} ({mid}:{seg_idx})",
            )

            cid = str(inv_it.get("existing_citation_id") or f"cit-{vid}")
            aid = f"aud-{cid}"

            if res == "unresolved":
                _restore_existing(mid, cid)
                continue

            if res == "external_print":
                ext_he = dec["external_title_he"].strip()
                sm_ref = f"{doc['provenance']['sefaria_ref']}:{seg_idx}"
                reg_m = get_works_registry()
                w_ext = reg_m.lookup_external("otzaria", ext_he, work_he=ext_he)
                cat = (
                    reg_m.normalize_citation_category(w_ext.category)
                    if w_ext is not None
                    else ("zohar_kabbalah" if ("הארי" in ext_he or 'האר"י' in ext_he) else "acharonim_chassidus")
                )
                u_role, _ = classify_citation_usage(
                    len(doc["citations"]) + 1, seg_obj, anc["char_start"], anc["exact_text"]
                )
                ext_res = ext_matcher.resolve(cid, ext_he, anc["exact_text"], [ext_he], cat)
                if ext_res["resolved"]:
                    prov = ext_res["source_provider"]
                    ext_cit_entry: dict[str, Any] = {
                        "citation_id": cid,
                        "seg_index": seg_idx,
                        "source_anchor": anc,
                        "category": ext_res["category"],
                        "citation_mode": dec.get("citation_mode") or "paraphrase",
                        "usage_role": u_role,
                        "display_ref_he": ext_res["display_ref_he"],
                        "sefaria_ref": ext_res["sefaria_ref"],
                        "sefaria_url": ext_res["sefaria_url"],
                        "canonical_excerpt_he": ext_res["canonical_excerpt_he"],
                        "source_text_available": True,
                        "source_provider": prov,
                        "attribution_note_he": dec["attribution_note_he"],
                        "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": prov == "sefaria"},
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": round(max(0.85, float(ext_res.get("overlap", 0.85))), 2),
                            "audit_id": aid,
                        },
                    }
                    if ext_res.get("source_url"):
                        ext_cit_entry["source_url"] = ext_res["source_url"]
                    existing_match = next(
                        (
                            ex
                            for ex in doc["citations"]
                            if ex["seg_index"] == seg_idx and ccb._should_merge_same_seg_citations(ex, ext_cit_entry)
                        ),
                        None,
                    )
                    if existing_match is not None:
                        if not (existing_match.get("attribution_note_he") or "").strip():
                            existing_match["attribution_note_he"] = ext_cit_entry["attribution_note_he"]
                    else:
                        doc["citations"].append(ext_cit_entry)
                    new_audits.append(
                        {
                            "audit_id": aid,
                            "connection_class": "citation",
                            "target_object_id": cid,
                            "context_isolation_guarantee": {
                                "fresh_stateless_session": True,
                                "generator_cot_excluded": True,
                                "generator_rationale_excluded_in_stage1": True,
                                "target_text_fetched_from_local_db": True,
                            },
                            "blind_inputs": {
                                "shem_mishmuel_ref": sm_ref,
                                "candidate_sefaria_ref": ext_res["sefaria_ref"],
                                "input_payload_sha256": hashlib.sha256(
                                    f"{cid}:{ext_res['sefaria_ref']}".encode()
                                ).hexdigest(),
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": prov == "sefaria",
                                "anchor_substring_exact": True,
                                "ngram_jaccard_overlap": float(ext_res.get("overlap", 0.85)),
                            },
                            "verdict": "accepted",
                        }
                    )
                    counts["external_provider_resolved"] += 1
                    continue

                uid = f"unres-{cid}"
                doc["citations"].append(
                    {
                        "citation_id": cid,
                        "seg_index": seg_idx,
                        "source_anchor": anc,
                        "category": cat,
                        "citation_mode": dec.get("citation_mode") or "paraphrase",
                        "usage_role": u_role,
                        "display_ref_he": ext_he,
                        "sefaria_ref": f"External:{ext_he}",
                        "sefaria_url": "",
                        "canonical_excerpt_he": "",
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": uid,
                        "attribution_note_he": dec["attribution_note_he"],
                        "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
                        "verification": {
                            "status": "unconfirmed_marked_circle",
                            "method": "deterministic_ngram",
                            "confidence": 0.5,
                            "audit_id": aid,
                        },
                    }
                )
                extra_meta_by_cid[cid] = {
                    "requested_refs": [ext_he],
                    "candidate_leads": ext_res.get("candidate_leads") or [],
                    "pipeline_origin": "vague_pipeline",
                }
                new_audits.append(
                    {
                        "audit_id": aid,
                        "connection_class": "citation",
                        "target_object_id": cid,
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": sm_ref,
                            "candidate_sefaria_ref": f"External:{ext_he}",
                            "input_payload_sha256": hashlib.sha256(f"{cid}:{ext_he}".encode()).hexdigest(),
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": False,
                            "anchor_substring_exact": True,
                            "ngram_jaccard_overlap": 0.0,
                        },
                        "verdict": "marked_unconfirmed",
                    }
                )
                counts["external_circle"] += 1
                continue

            gate(
                res == "sefaria_match",
                "merge_vague_citations",
                "unexpected_resolution",
                f"Unexpected resolution {res} on {vid}",
            )
            bids_for_vid = sorted(
                real_bids_by_vid.get(vid, []),
                key=lambda b: (
                    0 if blind_meta[b].get("witness_role", "primary") == "primary" else 1,
                    int(blind_meta[b].get("witness_index") or 0),
                ),
            )
            gate(
                bool(bids_for_vid),
                "merge_vague_citations",
                "missing_blind_bid",
                f"No blind verdict mapping for {vid}",
            )

            accepted_witnesses: list[tuple[str, dict[str, Any], BlindCitationVerdict]] = []
            vid_audits: list[dict[str, Any]] = []
            for w_bid in bids_for_vid:
                w_meta = blind_meta[w_bid]
                w_v = verdicts[w_bid]
                w_verd = w_v.verdict
                w_note = w_v.girsa_note_he
                w_role = str(w_meta.get("witness_role") or "primary")
                w_idx = int(w_meta.get("witness_index") or 0)
                w_aid = aid if w_role == "primary" else f"{aid}-w{w_idx}"
                w_cid = cid if w_role == "primary" else f"{cid}-w{w_idx}"
                vid_audits.append(
                    {
                        "audit_id": w_aid,
                        "connection_class": "citation",
                        "target_object_id": w_cid,
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": w_meta["shem_mishmuel_ref"],
                            "candidate_sefaria_ref": w_meta["candidate_sefaria_ref"],
                            "input_payload_sha256": w_meta["payload_hash"],
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": True,
                            "ngram_jaccard_overlap": float(w_meta["ngram_overlap"]),
                        },
                        "blind_agent_evaluation": {
                            "verifier_model_tier": "blind-mashgiach",
                            "independent_source_claim_he": w_v.src_claim_he,
                            "independent_target_claim_he": w_v.tgt_claim_he,
                            "notes": w_note
                            or (
                                "Accepted by stateless context-free verifier."
                                if w_v.is_accepted
                                else "Rejected by stateless context-free verifier."
                            ),
                        },
                        "verdict": w_verd,
                    }
                )
                if w_v.is_accepted:
                    accepted_witnesses.append((w_bid, w_meta, w_v))

            if not accepted_witnesses:
                if not _restore_existing(mid, cid):
                    new_audits.extend(vid_audits)
                counts["rejected_blind"] += 1
                continue
            new_audits.extend(vid_audits)

            # Primary witness is first accepted (usually authored primary; promotes first accepted additional witness if primary was rejected)
            _p_bid, meta, v = accepted_witnesses[0]
            verd = v.verdict
            g_note = v.girsa_note_he
            p_role = str(meta.get("witness_role") or "primary")
            p_idx = int(meta.get("witness_index") or 0)
            p_aid = aid if p_role == "primary" else f"{aid}-w{p_idx}"

            sel_ref = meta["candidate_sefaria_ref"]
            s_url, he_text, sqlite_cat, disp_he, prov, src_url, _p_yr, _p_stream = fetch_seg(sel_ref)
            qtoks = set(spvb.norm_tokens(anc["exact_text"]))
            excerpt = spvb.center_excerpt(he_text, qtoks, 650)
            cmode = dec.get("citation_mode") or "paraphrase"
            u_role, _ = classify_citation_usage(
                len(doc["citations"]) + 1, seg_obj, anc["char_start"], anc["exact_text"]
            )

            girsa_res = resolve_citation_mode_and_status(
                citation_mode=cmode,
                overlap=float(meta.get("ngram_overlap") or 0.0),
                verdict=verd,
                girsa_note_he=g_note,
                has_anchored_quote=bool(anc.get("exact_text")),
            )
            cmode = girsa_res.citation_mode
            ver_status = girsa_res.verification_status
            diyuk_obj: dict[str, Any] = {
                "has_verbal_diyuk": False,
                "diyuk_phrase_in_sefaria": bool(v.diyuk_phrase_in_sefaria),
            }
            if girsa_res.girsa_variant_note_he:
                diyuk_obj["girsa_variant_note_he"] = girsa_res.girsa_variant_note_he
            if ver_status == "verified_girsa_variant":
                conf = 0.88
                counts["accepted_girsa"] += 1
            else:
                conf = 0.92
                counts["accepted_sefaria"] += 1

            # Build collective_witnesses[] from remaining accepted witnesses
            also_in_by_ref = {
                str(aw.get("sefaria_ref") or "").strip(): list(aw.get("also_in_refs") or [])
                for aw in (dec.get("additional_witnesses") or [])
            }
            collective_witnesses: list[dict[str, Any]] = []
            for _wb, w_meta, _wv in accepted_witnesses[1:]:
                w_ref = str(w_meta["candidate_sefaria_ref"]).strip()
                if not w_ref or w_ref == sel_ref:
                    continue
                ws_url, _whe, _wcat, w_disp, w_prov, w_src_url, w_yr, w_stream = fetch_seg(w_ref)
                cw_obj: dict[str, Any] = {
                    "sefaria_ref": w_ref,
                    "display_ref_he": w_disp,
                    "relation_to_primary": str(w_meta.get("relation_to_primary") or "independent"),
                    "source_provider": w_prov,
                }
                if w_yr is not None:
                    cw_obj["era_year"] = int(w_yr)
                if w_stream:
                    cw_obj["stream"] = w_stream
                if w_src_url and w_src_url.startswith(("http://", "https://")):
                    cw_obj["source_url"] = w_src_url
                if ws_url and ws_url.startswith("https://www.sefaria.org/"):
                    cw_obj["sefaria_url"] = ws_url
                wn_he = str(w_meta.get("witness_note_he") or "").strip()
                if wn_he:
                    cw_obj["note_he"] = wn_he
                if also_in_by_ref.get(w_ref):
                    cw_obj["also_in_refs"] = also_in_by_ref[w_ref]
                collective_witnesses.append(cw_obj)

            motif_id = str(inv_it.get("motif_id") or meta.get("motif_id") or "").strip()
            mult = str(inv_it.get("cue_multiplicity") or classify_cue_multiplicity(inv_it.get("cue", "")))

            new_vag_entry: dict[str, Any] = {
                "citation_id": cid,
                "seg_index": seg_idx,
                "source_anchor": anc,
                "category": citation_category_for_ref(sel_ref, sqlite_cat),
                "citation_mode": cmode,
                "usage_role": u_role,
                "display_ref_he": disp_he,
                "sefaria_ref": sel_ref,
                "sefaria_url": s_url,
                "canonical_excerpt_he": excerpt,
                "source_text_available": True,
                "source_provider": prov,
                "attribution_note_he": dec["attribution_note_he"],
                "diyuk_check": diyuk_obj,
                "verification": {
                    "status": ver_status,
                    "method": "context_free_verifier_agent",
                    "confidence": conf,
                    "audit_id": p_aid,
                },
            }
            if src_url and src_url.startswith(("http://", "https://")):
                new_vag_entry["source_url"] = src_url
            if motif_id and (
                collective_witnesses or mult == "collective_plural" or inv_raw.get("motif_groups", {}).get(motif_id, [])
            ):
                if collective_witnesses or mult == "collective_plural":
                    new_vag_entry["motif_id"] = motif_id
            if collective_witnesses:
                new_vag_entry["collective_witnesses"] = collective_witnesses

            existing_match = next(
                (
                    ex
                    for ex in doc["citations"]
                    if ex["seg_index"] == seg_idx and ccb._should_merge_same_seg_citations(ex, new_vag_entry)
                ),
                None,
            )
            if existing_match is not None:
                if not (existing_match.get("attribution_note_he") or "").strip():
                    existing_match["attribution_note_he"] = dec["attribution_note_he"]
                if new_vag_entry.get("motif_id") and not existing_match.get("motif_id"):
                    existing_match["motif_id"] = new_vag_entry["motif_id"]
                if collective_witnesses and not existing_match.get("collective_witnesses"):
                    existing_match["collective_witnesses"] = collective_witnesses
                continue
            doc["citations"].append(new_vag_entry)

    for bid in canary_bids:
        meta = blind_meta[bid]
        v = verdicts[bid]
        vid = meta["vague_id"]
        new_audits.append(
            {
                "audit_id": f"aud-{vid}",
                "connection_class": "citation",
                "target_object_id": vid,
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                    "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                    "input_payload_sha256": meta["payload_hash"],
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": False,
                    "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                },
                "blind_agent_evaluation": {
                    "verifier_model_tier": "blind-mashgiach",
                    "independent_source_claim_he": v.src_claim_he,
                    "independent_target_claim_he": v.tgt_claim_he,
                    "notes": "Negative Canary Decoy correctly rejected by stateless context-free verifier.",
                },
                "verdict": "rejected",
            }
        )
        counts["canary_rejected"] += 1

    # Sort citations in each shard, enrich licenses, validate anchors in memory, & commit atomically
    lic_resolver = slr.SourceLicenseResolver()
    changed_shard_writes: list[tuple[Path, dict[str, Any]]] = []

    for mid, doc in sorted(shard_docs.items()):
        lic_changed = slr.enrich_shard_licenses(doc, lic_resolver)
        if scoped_mids is None or mid in scoped_mids:
            doc["citations"].sort(
                key=lambda c: (
                    c["seg_index"],
                    c["source_anchor"]["char_end"],
                    c["source_anchor"]["char_start"],
                    c["sefaria_ref"],
                )
            )
            _validate_no_duplicate_citations(mid, doc["citations"])
            sync_shard_editorial(doc, create_if_missing=True)
        hl_changed = ch.annotate_shard_citations(doc) > 0
        if scoped_mids is None or mid in scoped_mids or lic_changed or hl_changed:
            changed_shard_writes.append((shard_paths[mid], doc))

    score_scoped_vague_shards(shard_docs, scoped_mids, sqlite_path=SQLITE_PATH)

    by_aid = {a["audit_id"]: a for a in base_audits + new_audits}
    audits_doc["audits"] = sorted(by_aid.values(), key=lambda x: x["audit_id"])
    commit_summary = rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=shard_docs,
        changed_shard_writes=changed_shard_writes,
        audits_doc=audits_doc,
        sqlite_path=SQLITE_PATH,
        extra_meta_by_cid=extra_meta_by_cid,
        stage="merge_vague_citations",
    )
    eff_lp = (
        DEFAULT_LEARNING_PATH
        if DEFAULT_LEARNING_PATH != _ORIG_DEFAULT_LEARNING_PATH
        else resolve_learning_path(run_dir)
    )
    if eff_lp is not None:
        AdaptiveLearningStore.locked_update(
            eff_lp,
            lambda vstore: record_vague_run_feedback(
                vstore,
                run_dir.name,
                inv_by_id,
                authored_by_id,
                blind_meta,
                real_bid_by_vid,
                verdicts,
            ),
        )
    cnts = commit_summary["counts"]
    print("Merged vague citations successfully:", counts)
    print(
        f"Manifest counts: deterministic={cnts['deterministic']}, blind_agent={cnts['blind_agent']}, unconfirmed_circle={cnts['unconfirmed_marked']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
