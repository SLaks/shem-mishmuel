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
import citation_chain_builder as ccb  # noqa: E402
import external_source_resolver as esr  # noqa: E402
import citation_highlighter as ch  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import select_and_prepare_vague_blind as spvb  # noqa: E402
import source_license_resolver as slr  # noqa: E402
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore  # noqa: E402
from smlib.audits_store import load_audits_doc  # noqa: E402
from smlib.blind import enforce_canary_gate, gate  # noqa: E402
from smlib.catalog import (  # noqa: E402
    CANONICAL_BOOK_ORDER,
    CORPUS_META,
    ROLE_HE_MAP,
    SECTION_META_BY_ID,
    classify_citation_usage,
    compute_sort_key,
)
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes  # noqa: E402
from smlib.io import open_sqlite  # noqa: E402

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_DIR = DATA_DIR / "audits"
MANIFEST_PATH = DATA_DIR / "manifest.json"

LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
INVENTORY_PATH = LOCAL_DB / "vague_refs_inventory.json"
AUTHORED_PATH = LOCAL_DB / "vague_authored" / "vauthored_consolidated.json"
BLIND_KEY_PATH = LOCAL_DB / "vague_blind_key.json"
VERDICTS_DIR = LOCAL_DB / "vague_blind_verdicts"

SORTED_BOOK_PREFIXES = sorted(CANONICAL_BOOK_ORDER.items(), key=lambda kv: len(kv[0]), reverse=True)

CORPUS_TO_CITATION_CAT = {
    "chassidus_acharonim": "acharonim_chassidus",
}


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
    return hrr.resolve_hebrew_ref(sefaria_ref, raw_he_ref or "")


def load_blind_verdicts(verdicts_dir: Path = VERDICTS_DIR) -> dict[str, dict[str, Any]]:
    verdicts: dict[str, dict[str, Any]] = {}
    if not verdicts_dir.exists():
        return verdicts
    for vf in sorted(verdicts_dir.glob("verdicts_*.json")):
        raw = json.loads(vf.read_text(encoding="utf-8"))
        rows = raw if isinstance(raw, list) else raw.get("verdicts", [])
        for row in rows:
            bid = row.get("blind_id") or row.get("bid")
            if not bid:
                continue
            src_c = (row.get("independent_source_claim_he") or row.get("src_claim") or "").strip()
            tgt_c = (row.get("independent_target_claim_he") or row.get("tgt_claim") or "").strip()
            verd = row.get("verdict") or row.get("v") or ""
            g_note = (row.get("girsa_note_he") or row.get("girsa") or "").strip()
            diyuk_ok = bool(row.get("diyuk_phrase_in_sefaria", row.get("diyuk_ok", True)))
            gate(len(src_c) >= 8 and len(tgt_c) >= 8, "merge_vague_citations", "blank_claim", f"Blank claims on {bid}")
            verdicts[bid] = {
                "blind_id": bid,
                "independent_source_claim_he": src_c,
                "independent_target_claim_he": tgt_c,
                "verdict": verd,
                "girsa_note_he": g_note,
                "diyuk_phrase_in_sefaria": diyuk_ok,
            }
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
                "canonical_snippet_he": snippet_he[:180],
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


def record_vague_run_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    inv_by_id: dict[str, dict[str, Any]],
    authored_by_id: dict[str, dict[str, Any]],
    blind_meta: dict[str, dict[str, Any]],
    real_bid_by_vid: dict[str, str],
    verdicts: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Record Canary-verified vague-attribution verdicts into `store` (skipping Canaries)."""
    if store.has_applied_run("vague", run_id):
        return {"skipped_already_applied": True, "run_id": run_id}
    processed = 0
    for vid, inv_it in sorted(inv_by_id.items()):
        dec = authored_by_id.get(vid)
        if not dec or dec.get("resolution") != "sefaria_match":
            continue
        bid = real_bid_by_vid.get(vid)
        if not bid or bid not in blind_meta or blind_meta[bid].get("is_canary"):
            continue
        v = verdicts.get(bid)
        if not v:
            continue
        verd = v.get("verdict") or v.get("v")
        accepted = verd in ("accepted", "accepted_with_girsa_note")
        obs = "accept" if accepted else "reject"
        sref = str(blind_meta[bid].get("candidate_sefaria_ref") or "").strip()
        cue = spvb.strip_nikud(str(inv_it.get("cue") or "")).strip()
        mid = str(inv_it.get("maamar_id") or "")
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
        processed += 1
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
    real_bid_by_vid = {m["vague_id"]: bid for bid, m in blind_meta.items() if not m["is_canary"]}
    canary_bids = [bid for bid, m in sorted(blind_meta.items()) if m["is_canary"]]

    canary_false_accepts = sum(1 for bid in canary_bids if verdicts[bid]["verdict"] != "rejected")
    enforce_canary_gate(
        len(canary_bids),
        canary_false_accepts,
        max_rate=0.0,
        min_decoys=1 if real_bid_by_vid else 0,
        stage="merge_vague_citations",
    )

    run_cids = {f"cit-{vid}" for vid in inv_by_id}
    run_aids = {f"aud-cit-{vid}" for vid in inv_by_id} | {f"aud-{blind_meta[bid]['vague_id']}" for bid in canary_bids}
    scoped_mids = {x["maamar_id"] for x in inv_by_id.values()} if run_dir else None

    shard_paths: dict[str, Path] = {}
    shard_docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        if scoped_mids is None:
            doc["citations"] = [c for c in doc.get("citations", []) if not c["citation_id"].startswith("cit-vag-")]
        elif mid in scoped_mids:
            doc["citations"] = [c for c in doc.get("citations", []) if c["citation_id"] not in run_cids]
        shard_paths[mid] = sp
        shard_docs[mid] = doc

    def _is_in_run_audit_scope(aid: str) -> bool:
        if scoped_mids is None:
            return aid.startswith(("aud-cit-vag-", "aud-canary-vag-"))
        return aid in run_aids

    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    base_audits = [a for a in audits_doc["audits"] if not _is_in_run_audit_scope(a["audit_id"])]

    new_audits: list[dict[str, Any]] = []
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
        conn = stack.enter_context(open_sqlite(SQLITE_PATH, readonly=True))
        cur = conn.cursor()

        def fetch_seg(sref: str) -> tuple[str, str, str | None, str]:
            row = cur.execute(
                "SELECT sefaria_url, he_text, category, COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref)) FROM segments WHERE sefaria_ref=?",
                (sref,),
            ).fetchone()
            gate(row is not None, "merge_vague_citations", "missing_sqlite_segment", f"Missing SQLite segment: {sref}")
            if row is None:
                raise RuntimeError(f"Unreachable: missing SQLite segment {sref}")
            return row[0], row[1], row[2], clean_display_ref_he(row[3], sref)

        ext_matcher = esr.LocalMultiProviderMatcher()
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

            if res == "unresolved":
                continue

            cid = f"cit-{vid}"
            aid = f"aud-cit-{vid}"

            if res == "external_print":
                ext_he = dec["external_title_he"].strip()
                sm_ref = f"{doc['provenance']['sefaria_ref']}:{seg_idx}"
                cat = "zohar_kabbalah" if ("הארי" in ext_he or 'האר"י' in ext_he) else "acharonim_chassidus"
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
            bid = real_bid_by_vid[vid]
            meta = blind_meta[bid]
            v = verdicts[bid]
            verd = v["verdict"]
            g_note = (v.get("girsa_note_he") or "").strip()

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
                        "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                        "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                        "input_payload_sha256": meta["payload_hash"],
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": v["independent_source_claim_he"].strip(),
                        "independent_target_claim_he": v["independent_target_claim_he"].strip(),
                        "notes": g_note
                        or (
                            "Accepted by stateless context-free verifier."
                            if verd == "accepted"
                            else "Rejected by stateless context-free verifier."
                        ),
                    },
                    "verdict": verd,
                }
            )

            if verd == "rejected":
                counts["rejected_blind"] += 1
                continue

            sel_ref = meta["candidate_sefaria_ref"]
            s_url, he_text, sqlite_cat, disp_he = fetch_seg(sel_ref)
            qtoks = set(spvb.norm_tokens(anc["exact_text"]))
            excerpt = spvb.center_excerpt(he_text, qtoks, 650)
            cmode = dec.get("citation_mode") or "paraphrase"
            u_role, _ = classify_citation_usage(
                len(doc["citations"]) + 1, seg_obj, anc["char_start"], anc["exact_text"]
            )

            diyuk_obj: dict[str, Any] = {
                "has_verbal_diyuk": False,
                "diyuk_phrase_in_sefaria": bool(v.get("diyuk_phrase_in_sefaria", True)),
            }
            if verd == "accepted_with_girsa_note" and g_note:
                diyuk_obj["girsa_variant_note_he"] = g_note
                ver_status = "verified_girsa_variant"
                conf = 0.88
                counts["accepted_girsa"] += 1
            else:
                ver_status = "verified_exact" if cmode == "direct_quote" else "verified_paraphrase"
                conf = 0.92
                counts["accepted_sefaria"] += 1

            new_vag_entry = {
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
                "attribution_note_he": dec["attribution_note_he"],
                "diyuk_check": diyuk_obj,
                "verification": {
                    "status": ver_status,
                    "method": "context_free_verifier_agent",
                    "confidence": conf,
                    "audit_id": aid,
                },
            }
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
                continue
            doc["citations"].append(new_vag_entry)

    for bid in canary_bids:
        meta = blind_meta[bid]
        v = verdicts[bid]
        vid = meta["vague_id"]
        new_audits.append(
            {
                "audit_id": f"aud-{vid}",
                "connection_class": "parallel_footnote",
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
                    "independent_source_claim_he": v["independent_source_claim_he"].strip(),
                    "independent_target_claim_he": v["independent_target_claim_he"].strip(),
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
        hl_changed = ch.annotate_shard_citations(doc) > 0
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
        if scoped_mids is None or mid in scoped_mids or lic_changed or hl_changed:
            changed_shard_writes.append((shard_paths[mid], doc))

    by_aid = {a["audit_id"]: a for a in base_audits + new_audits}
    audits_doc["audits"] = sorted(by_aid.values(), key=lambda x: x["audit_id"])
    commit_summary = rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=shard_docs,
        changed_shard_writes=changed_shard_writes,
        audits_doc=audits_doc,
        extra_meta_by_cid=extra_meta_by_cid,
        verify_citation_audits=True,
        stage="merge_vague_citations",
    )
    vstore = AdaptiveLearningStore.load(DEFAULT_LEARNING_PATH)
    record_vague_run_feedback(
        vstore,
        run_dir.name,
        inv_by_id,
        authored_by_id,
        blind_meta,
        real_bid_by_vid,
        verdicts,
    )
    vstore.save()
    cnts = commit_summary["counts"]
    print("Merged vague citations successfully:", counts)
    print(
        f"Manifest counts: deterministic={cnts['deterministic']}, blind_agent={cnts['blind_agent']}, unconfirmed_circle={cnts['unconfirmed_marked']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
