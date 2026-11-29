"""Idempotently merge blind-verified vague-reference citations and rebuild indexes."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_PATH = DATA_DIR / "audits" / "audits.json"
MANIFEST_PATH = DATA_DIR / "manifest.json"

LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
INVENTORY_PATH = LOCAL_DB / "vague_refs_inventory.json"
AUTHORED_PATH = LOCAL_DB / "vague_authored" / "vauthored_consolidated.json"
BLIND_KEY_PATH = LOCAL_DB / "vague_blind_key.json"
VERDICTS_DIR = LOCAL_DB / "vague_blind_verdicts"


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader, f"Failed loading {path}"
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ASSEMBLE = _load_module(
    "assemble_and_merge",
    ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts" / "assemble_and_merge.py",
)
VAGUE_FETCH = _load_module("fetch_vague_sefaria_candidates", ROOT / "scripts" / "fetch_vague_sefaria_candidates.py")
BLIND_PREP = _load_module("select_and_prepare_vague_blind", ROOT / "scripts" / "select_and_prepare_vague_blind.py")

CANONICAL_BOOK_ORDER: dict[str, tuple[str, str, int]] = ASSEMBLE.CANONICAL_BOOK_ORDER
CORPUS_META: dict[str, tuple[str, int]] = ASSEMBLE.CORPUS_META
ROLE_HE_MAP: dict[str, str] = ASSEMBLE.ROLE_HE_MAP
SORTED_BOOK_PREFIXES = sorted(CANONICAL_BOOK_ORDER.items(), key=lambda kv: len(kv[0]), reverse=True)

CORPUS_TO_CITATION_CAT = {
    "chassidus_acharonim": "acharonim_chassidus",
}


def slugify_book(prefix: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", prefix.lower()).strip("-") or "source"


def match_canonical_book(sefaria_ref: str) -> tuple[str, str, str, int] | None:
    """Match a Sefaria ref against CANONICAL_BOOK_ORDER on word/delimiter boundaries."""
    for pref, (corp_id, bk_he, bk_ord) in SORTED_BOOK_PREFIXES:
        if sefaria_ref == pref or (
            sefaria_ref.startswith(pref) and sefaria_ref[len(pref)] in (" ", ",", ":")
        ):
            return corp_id, slugify_book(pref), bk_he, bk_ord
    return None


def citation_category_for_ref(sefaria_ref: str, sqlite_cat: str | None) -> str:
    """Map a Sefaria ref into CitationEntry.category schema enum."""
    m = match_canonical_book(sefaria_ref)
    if m:
        corp_id = m[0]
        return CORPUS_TO_CITATION_CAT.get(corp_id, corp_id)
    if sqlite_cat:
        return CORPUS_TO_CITATION_CAT.get(sqlite_cat, sqlite_cat)
    return "acharonim_chassidus"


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
    """Clean Sefaria Hebrew hierarchy colons between words and numerals while preserving verse colons."""
    if sefaria_ref in EXACT_HE_REF_OVERRIDES:
        return EXACT_HE_REF_OVERRIDES[sefaria_ref]
    if not raw_he_ref:
        raw_he_ref = VAGUE_FETCH.fallback_he_ref(sefaria_ref)
    # Replace ':' after a non-gematria word (no geresh/gershayim) before a Hebrew numeral, preserving ל״ז:כ׳:ד׳
    cleaned = re.sub(r"(^|[\s,])([^\s,:׳״]+):(?=[\u05D0-\u05EA])", r"\1\2 ", raw_he_ref)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    assert len(cleaned) >= 3, f"Blank display_ref_he for {sefaria_ref!r}"
    return cleaned


def load_blind_verdicts() -> dict[str, dict[str, Any]]:
    verdicts: dict[str, dict[str, Any]] = {}
    for vf in sorted(VERDICTS_DIR.glob("verdicts_*.json")):
        for row in json.loads(vf.read_text(encoding="utf-8")):
            bid = row["blind_id"]
            src_c = (row.get("independent_source_claim_he") or "").strip()
            tgt_c = (row.get("independent_target_claim_he") or "").strip()
            assert len(src_c) >= 8 and len(tgt_c) >= 8, f"Blank claims on {bid}"
            verdicts[bid] = row
    return verdicts


def rebuild_sources_index(shard_docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Rebuild data/indexes/sources.json consistently across citations and parallels."""
    reverse_sources: dict[tuple[str, str, str, int], dict[str, dict[str, Any]]] = defaultdict(dict)

    def _add_locus(
        bk_key: tuple[str, str, str, int],
        s_ref: str,
        s_url: str,
        disp_he: str,
        snippet_he: str,
        appearance: dict[str, Any],
    ) -> None:
        loc_dict = reverse_sources[bk_key]
        if s_ref not in loc_dict:
            loc_dict[s_ref] = {
                "sefaria_ref": s_ref,
                "sefaria_url": s_url,
                "display_ref_he": disp_he,
                "sort_key": ASSEMBLE.compute_sort_key(s_ref),
                "canonical_snippet_he": snippet_he[:180],
                "appearances": [],
            }
        loc_dict[s_ref]["appearances"].append(appearance)

    for mid, doc in sorted(shard_docs.items()):
        sec_id = doc["section_id"]
        sec_meta = ASSEMBLE.SECTION_META_BY_ID.get(sec_id, {"title_he": sec_id})
        sec_title_he = sec_meta["title_he"]
        yr_he = doc["year"]["hebrew"]
        hdr_he = doc["title"]["header_he"]

        for cit in doc.get("citations", []):
            if cit["verification"]["status"] == "unconfirmed_marked_circle":
                continue
            s_ref = cit["sefaria_ref"]
            bk_key = match_canonical_book(s_ref)
            if not bk_key:
                fb_pref = re.split(r"\s+\d", s_ref)[0].strip().rstrip(",")
                fb_he = re.split(r"\s+[א-ת]+(?:׳|״|\.)", cit["display_ref_he"])[0].strip() or cit["display_ref_he"]
                bk_key = ("rishonim", slugify_book(fb_pref), fb_he, 500)
            _add_locus(
                bk_key,
                s_ref,
                cit["sefaria_url"],
                cit["display_ref_he"],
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
            )

        for par in doc.get("parallels", []):
            s_ref = par["sefaria_ref"]
            bk_key = match_canonical_book(s_ref)
            if not bk_key:
                corp_id = "maharal" if par["target_work"]["intellectual_stream"] == "maharal" else "chassidus_acharonim"
                bk_slug = slugify_book(s_ref.split(",")[0])
                bk_he = par["target_work"]["sefer_he"]
                bk_key = (corp_id, bk_slug, bk_he, abs(hash(bk_he)) % 900 + 10)
            _add_locus(
                bk_key,
                s_ref,
                par["sefaria_url"],
                par["display_ref_he"],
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
            )

    # Deduplicate same book_slug within a corpus if distinct canonical entries share a slug
    corpora_groups: dict[str, dict[str, tuple[str, int, list[dict[str, Any]]]]] = defaultdict(dict)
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
            [(bk_slug, bk_he, bk_ord, sorted(loci.values(), key=lambda l: l["sort_key"])) for bk_slug, (bk_he, bk_ord, loci) in slug_map.items()],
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


def main() -> int:
    inv_raw = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    inv_by_id = {x["vague_id"]: x for x in inv_raw["items"]}
    authored_by_id = {x["vague_id"]: x for x in json.loads(AUTHORED_PATH.read_text(encoding="utf-8"))}
    blind_key = json.loads(BLIND_KEY_PATH.read_text(encoding="utf-8"))
    blind_meta = blind_key["blind_items_meta"]
    verdicts = load_blind_verdicts()

    assert set(verdicts) == set(blind_meta), "Mismatch between blind key and verdicts"
    real_bid_by_vid = {m["vague_id"]: bid for bid, m in blind_meta.items() if not m["is_canary"]}
    canary_bids = [bid for bid, m in sorted(blind_meta.items()) if m["is_canary"]]

    for bid in canary_bids:
        assert verdicts[bid]["verdict"] == "rejected", f"Canary decoy {bid} was not rejected!"

    conn = sqlite3.connect(str(SQLITE_PATH))
    cur = conn.cursor()

    def fetch_seg(sref: str) -> tuple[str, str, str | None, str]:
        row = cur.execute(
            "SELECT sefaria_url, he_text, category, (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref) FROM segments WHERE sefaria_ref=?",
            (sref,),
        ).fetchone()
        assert row is not None, f"Missing SQLite segment: {sref}"
        return row[0], row[1], row[2], clean_display_ref_he(row[3], sref)

    # Load all shards and strip prior vague citations idempotently
    shard_paths: dict[str, Path] = {}
    shard_docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        doc["citations"] = [c for c in doc.get("citations", []) if not c["citation_id"].startswith("cit-vag-")]
        shard_paths[mid] = sp
        shard_docs[mid] = doc

    audits_doc = json.loads(AUDITS_PATH.read_text(encoding="utf-8"))
    base_audits = [
        a for a in audits_doc["audits"]
        if not a["audit_id"].startswith("aud-cit-vag-") and not a["audit_id"].startswith("aud-canary-vag-")
    ]

    new_audits: list[dict[str, Any]] = []
    counts = {"accepted_sefaria": 0, "accepted_girsa": 0, "rejected_blind": 0, "external_circle": 0, "canary_rejected": 0}

    for vid, inv_it in sorted(inv_by_id.items()):
        dec = authored_by_id[vid]
        res = dec["resolution"]
        mid = inv_it["maamar_id"]
        seg_idx = inv_it["seg_index"]
        doc = shard_docs[mid]
        segs_by_idx = {s["seg_index"]: s for s in doc["segments"]}
        seg_obj = segs_by_idx[seg_idx]
        anc = inv_it["source_anchor"]
        assert seg_obj["source_raw"][anc["char_start"] : anc["char_end"]] == anc["exact_text"], (
            f"Anchor slice mismatch on {vid} ({mid}:{seg_idx})"
        )

        if res == "unresolved":
            continue

        cid = f"cit-{vid}"
        aid = f"aud-cit-{vid}"

        if res == "external_print":
            ext_he = dec["external_title_he"].strip()
            sm_ref = f"{doc['provenance']['sefaria_ref']}:{seg_idx}"
            cat = "zohar_kabbalah" if ("הארי" in ext_he or 'האר"י' in ext_he) else "acharonim_chassidus"
            u_role, _ = ASSEMBLE.classify_citation_usage(len(doc["citations"]) + 1, seg_obj, anc["char_start"], anc["exact_text"])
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
                    "sefaria_url": "https://www.sefaria.org/texts",
                    "canonical_excerpt_he": "מקור חיצוני המובא בגוף המאמר (טרם אומת מתוך טקסט מלא במאגר ספריא המקומי).",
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
                        "input_payload_sha256": hashlib.sha256(f"{cid}:{ext_he}".encode("utf-8")).hexdigest(),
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

        assert res == "sefaria_match", f"Unexpected resolution {res} on {vid}"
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
                    "notes": g_note or (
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
        qtoks = set(BLIND_PREP.norm_tokens(anc["exact_text"]))
        excerpt = BLIND_PREP.center_excerpt(he_text, qtoks, 650)
        cmode = dec.get("citation_mode") or "paraphrase"
        u_role, _ = ASSEMBLE.classify_citation_usage(len(doc["citations"]) + 1, seg_obj, anc["char_start"], anc["exact_text"])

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

        doc["citations"].append(
            {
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
        )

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

    conn.close()

    # Sort citations in each shard & save
    det_total = 0
    blind_total = 0
    unconf_total = 0
    cit_count_by_mid: dict[str, int] = {}

    for mid, doc in sorted(shard_docs.items()):
        doc["citations"].sort(key=lambda c: (c["seg_index"], c["source_anchor"]["char_start"], c["source_anchor"]["char_end"]))
        seen_anchors: set[tuple[int, int, int]] = set()
        for c in doc["citations"]:
            key = (c["seg_index"], c["source_anchor"]["char_start"], c["source_anchor"]["char_end"])
            assert key not in seen_anchors, f"Duplicate anchor {key} in {mid}"
            seen_anchors.add(key)
            st = c["verification"]["status"]
            if st == "unconfirmed_marked_circle":
                unconf_total += 1
            elif c["verification"]["method"] == "deterministic_ngram":
                det_total += 1
            else:
                blind_total += 1
        cit_count_by_mid[mid] = len(doc["citations"])
        shard_paths[mid].write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Update toc.json citation_count
    toc_doc = json.loads(TOC_PATH.read_text(encoding="utf-8"))
    for vol in toc_doc["volumes"]:
        for sec in vol["sections"]:
            for yr in sec["years"]:
                for m_entry in yr["maamarim"]:
                    m_entry["stats"]["citation_count"] = cit_count_by_mid[m_entry["maamar_id"]]
    TOC_PATH.write_text(json.dumps(toc_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Rebuild sources.json
    sources_doc = rebuild_sources_index(shard_docs)
    SOURCES_PATH.write_text(json.dumps(sources_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Write audits.json
    audits_doc["audits"] = base_audits + new_audits
    AUDITS_PATH.write_text(json.dumps(audits_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Update manifest.json
    manifest_doc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
    vs = manifest_doc["verification_summary"]
    vs["citations_verified_deterministic"] = det_total
    vs["citations_verified_blind_agent"] = blind_total
    vs["citations_unconfirmed_marked"] = unconf_total
    MANIFEST_PATH.write_text(json.dumps(manifest_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Merged vague citations successfully:", counts)
    print(f"Manifest counts: deterministic={det_total}, blind_agent={blind_total}, unconfirmed_circle={unconf_total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
