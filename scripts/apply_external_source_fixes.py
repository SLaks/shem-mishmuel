#!/usr/bin/env python3
"""
Apply manual external-source fixes from `local_db/external_source_overrides.json`
to `data/maamarim/*/*.json`, update `data/audits/audits.json`, and rebuild
`data/unresolved_sources.json`, `data/indexes/sources.json`, `data/toc.json`, and `data/manifest.json`.

Usage:
  python scripts/apply_external_source_fixes.py
  python scripts/apply_external_source_fixes.py --dry-run
  python scripts/apply_external_source_fixes.py --override-file path/to/overrides.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_highlighter as ch
import external_source_resolver as esr
import hebrew_ref_resolver as hrr
import shard_finalizer as sf
import source_license_resolver as slr
import unresolved_sources_store as uss
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
from smlib.audits_store import load_audits_doc
from smlib.citation_scorer import CitationCorpusContext, score_citation
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.io import open_readonly_or_empty_sqlite
from smlib.schemas import ExternalResolutionFeedback
from smlib.sefaria_client import sefaria_web_url
from smlib.works_registry import get_works_registry

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
AUDITS_DIR = DATA_DIR / "audits"
SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"
DEFAULT_OVERRIDE_PATH = ROOT / "local_db" / "external_source_overrides.json"
VALID_PROVIDERS = get_works_registry().get_valid_providers()


def validate_override_entry(label: str, entry: dict[str, Any]) -> None:
    if not isinstance(entry, dict):
        raise ValueError(f"Override '{label}' must be a JSON object")
    excerpt = (entry.get("canonical_excerpt_he") or "").strip()
    if not excerpt:
        raise ValueError(f"Override '{label}' has empty canonical_excerpt_he")
    if uss.is_placeholder_excerpt(excerpt):
        raise ValueError(f"Override '{label}' contains forbidden placeholder text")
    prov = (entry.get("source_provider") or "curated_print").strip()
    if prov not in VALID_PROVIDERS:
        raise ValueError(f"Override '{label}' has invalid source_provider '{prov}'")
    s_url = (entry.get("source_url") or entry.get("sefaria_url") or "").strip()
    if uss.is_forbidden_url(s_url):
        raise ValueError(f"Override '{label}' uses forbidden generic URL '{s_url}'")
    if prov == "sefaria" and s_url and not s_url.startswith("https://www.sefaria.org/"):
        raise ValueError(f"Override '{label}' sefaria provider requires Sefaria URL, got '{s_url}'")
    if s_url and not s_url.startswith(("http://", "https://")):
        raise ValueError(f"Override '{label}' has invalid source_url '{s_url}'")


def validate_confirmed_oral_entry(uid: str, entry: Any) -> None:
    if not isinstance(entry, dict):
        raise ValueError(f"Confirmed oral override '{uid}' must be a JSON object")
    reason_he = (entry.get("reason_he") or "").strip()
    if not reason_he:
        raise ValueError(f"Confirmed oral override '{uid}' missing reason_he")


def main() -> int:
    ap = argparse.ArgumentParser(description="Apply curated manual external source text fixes")
    ap.add_argument("--override-file", default=str(DEFAULT_OVERRIDE_PATH), help="Path to overrides JSON")
    ap.add_argument(
        "--dry-run", action="store_true", help="Validate overrides and preview matches without writing data/"
    )
    args = ap.parse_args()

    ovr_path = Path(args.override_file)
    if not ovr_path.exists():
        print(f"ERROR: Override file not found: {ovr_path}")
        return 1

    ovr_doc = json.loads(ovr_path.read_text(encoding="utf-8"))
    by_uid: dict[str, dict[str, Any]] = ovr_doc.get("by_unresolved_id") or {}
    by_skey: dict[str, dict[str, Any]] = ovr_doc.get("by_source_key") or {}
    confirmed_oral: dict[str, Any] = ovr_doc.get("confirmed_oral_by_unresolved_id") or {}

    for uid, ent in by_uid.items():
        validate_override_entry(f"by_unresolved_id.{uid}", ent)
    for sk, ent in by_skey.items():
        validate_override_entry(f"by_source_key.{sk}", ent)
    for uid, ent in confirmed_oral.items():
        validate_confirmed_oral_entry(uid, ent)
    confirmed_oral_uids = {str(u).strip() for u in confirmed_oral.keys() if str(u).strip()}

    shard_docs: dict[str, dict[str, Any]] = {}
    scored_overrides = 0
    escalated_overrides: list[str] = []
    scorer_ctx = CitationCorpusContext.from_sqlite(dry_run=bool(args.dry_run))

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        shard_docs[doc["maamar_id"]] = doc

    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    audits_by_id = {a["audit_id"]: a for a in audits_doc.get("audits", [])}

    matched: list[str] = []
    changed_mids: set[str] = set()
    ext_learning_outcomes: list[ExternalResolutionFeedback] = []

    overrides = ch.load_overrides()
    lic_resolver = slr.SourceLicenseResolver()
    with open_readonly_or_empty_sqlite(SQLITE_PATH) as score_conn:
        score_cur = score_conn.cursor()
        for mid, doc in sorted(shard_docs.items()):
            segs_by_idx = {s["seg_index"]: s for s in doc.get("segments", [])}
            for cit in doc.get("citations", []):
                cid = cit["citation_id"]
                uid = cit.get("unresolved_source_id") or f"unres-{cid}"
                skey = uss.normalize_source_key(cit["display_ref_he"])
                ent = by_uid.get(uid) or by_skey.get(skey)
                if not ent:
                    continue

                prov = (ent.get("source_provider") or "curated_print").strip()
                disp_he = (ent.get("display_ref_he") or cit["display_ref_he"]).strip()
                pref = esr.PROVIDER_PREFIX_MAP.get(prov, "Curated:")
                sref = (ent.get("sefaria_ref") or f"{pref}{disp_he}").strip()
                err = hrr.validate_display_ref_completeness(sref, disp_he)
                if err:
                    raise ValueError(f"Invalid override ref/display_ref_he on {cid}: {err}")

                s_url = (ent.get("source_url") or ent.get("sefaria_url") or "").strip()
                excerpt = ent["canonical_excerpt_he"].strip()
                cat = ent.get("category") or hrr.citation_category_for_ref(sref, cit["category"])

                matched.append(f"{cid} -> {prov}:{disp_he}")
                if args.dry_run:
                    continue

                cit["display_ref_he"] = disp_he
                cit["sefaria_ref"] = sref
                cit["sefaria_url"] = (s_url or sefaria_web_url(sref)) if prov == "sefaria" else ""
                if s_url:
                    cit["source_url"] = s_url
                else:
                    cit.pop("source_url", None)
                cit["canonical_excerpt_he"] = excerpt
                cit["category"] = cat
                cit["source_text_available"] = True
                cit["source_provider"] = prov
                for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                    if ent.get(lk):
                        cit[lk] = str(ent[lk]).strip()
                    else:
                        cit.pop(lk, None)
                cit.pop("unresolved_source_id", None)
                cit["diyuk_check"] = {
                    **(cit.get("diyuk_check") or {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False}),
                    "diyuk_phrase_in_sefaria": prov == "sefaria",
                }
                aid = cit["verification"]["audit_id"]
                seg_obj = segs_by_idx.get(cit["seg_index"]) or {}
                seg_raw = str(seg_obj.get("source_raw") or "")
                seg_cits = [
                    c for c in doc.get("citations", []) if int(c.get("seg_index") or 0) == int(cit["seg_index"])
                ]
                score_obj = score_citation(cit, seg_raw, doc, scorer_ctx, seg_cits=seg_cits, sqlite_conn=score_conn)
                real_lex = float(score_obj["dimensions"]["lexical_fidelity"])
                real_work = float(score_obj["dimensions"]["work_authority_match"])
                real_top = float(score_obj["dimensions"]["topic_alignment"])
                scored_overrides += 1
                if score_obj["triage_tier"] == "escalate":
                    escalated_overrides.append(f"{cid}->{sref}({score_obj['action_flags']})")
                ver_status = (
                    "verified_exact"
                    if real_lex >= 0.65 and real_work >= 0.70 and real_top >= 0.55
                    else "verified_paraphrase"
                )
                cit["verification"] = {
                    "status": ver_status,
                    "method": "deterministic_ngram",
                    "confidence": round(max(0.75, min(0.95, score_obj["composite_score"])), 2),
                    "audit_id": aid,
                    "accuracy_scores": score_obj,
                }
                aud = audits_by_id.get(aid)
                if aud:
                    aud.setdefault("context_isolation_guarantee", {})["target_text_fetched_from_local_db"] = True
                    aud["blind_inputs"]["candidate_sefaria_ref"] = sref
                    aud["deterministic_checks"] = {
                        "ref_exists_in_local_sefaria_db": prov == "sefaria",
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": round(real_lex, 4),
                        "accuracy_triage_tier": score_obj["triage_tier"],
                    }
                    aud["verdict"] = "accepted"
                ch.annotate_citation(cit, segs_by_idx.get(cit["seg_index"]), maamar_id=mid, overrides=overrides)
                ext_learning_outcomes.append(
                    ExternalResolutionFeedback(
                        maamar_id=mid,
                        display_ref_he=disp_he,
                        sefaria_ref=sref,
                        source_provider=prov,
                        category=cat,
                        anchor_text=str((cit.get("source_anchor") or {}).get("exact_text") or ""),
                        accepted=True,
                    )
                )
                changed_mids.add(mid)
            if mid in changed_mids:
                sf.finalize_shard(
                    doc,
                    sqlite_cur=score_cur,
                    sqlite_conn=score_conn,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic_resolver,
                    ctx=scorer_ctx,
                    close_spans=False,
                    create_editorial_if_missing=True,
                    re_score=False,
                )
    if escalated_overrides:
        print(
            f"WARNING: {len(escalated_overrides)} override(s) flagged escalate by citation_scorer: {escalated_overrides[:5]}"
        )

    # Check if confirmed_oral_by_unresolved_id updates unresolved_sources.json even if no shards matched
    oral_needs_update = False
    if confirmed_oral_uids:
        unres_p = DATA_DIR / "unresolved_sources.json"
        if unres_p.exists():
            cur_unres = json.loads(unres_p.read_text(encoding="utf-8"))
            for ent in cur_unres.get("entries", []):
                if (
                    ent.get("unresolved_id") in confirmed_oral_uids
                    and ent.get("resolution_status") != "confirmed_oral_tradition"
                ):
                    oral_needs_update = True
                    break
        else:
            oral_needs_update = True

    if args.dry_run:
        print(
            f"DRY-RUN PASSED: validated {len(by_uid)} by_unresolved_id + {len(by_skey)} by_source_key + "
            f"{len(confirmed_oral_uids)} confirmed_oral override(s); {len(matched)} citation(s) matched"
            f"{' (oral status update needed)' if oral_needs_update else ''}."
        )
        for m in matched[:20]:
            print(" ", m)
        return 0

    if not changed_mids and not oral_needs_update:
        print("No citations matched overrides; data/ left unchanged.")
        return 0

    for mid, doc in sorted(shard_docs.items()):
        if slr.enrich_shard_licenses(doc, lic_resolver):
            changed_mids.add(mid)

    changed_shard_writes = [
        (SHARDS_DIR / shard_docs[mid]["section_id"] / f"{mid}.json", shard_docs[mid]) for mid in sorted(changed_mids)
    ]

    def _build_unresolved(
        docs: dict[str, dict[str, Any]],
        *,
        out_path: Path = DATA_DIR / "unresolved_sources.json",
        extra_meta_by_cid: dict[str, dict[str, Any]] | None = None,
        write: bool = False,
    ) -> dict[str, Any]:
        return uss.rebuild_unresolved_sources_from_shards(
            docs,
            extra_meta_by_cid=extra_meta_by_cid,
            out_path=out_path,
            confirmed_oral_uids=confirmed_oral_uids,
            overrides_path=ovr_path,
            write=write,
        )

    rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=shard_docs,
        changed_shard_writes=changed_shard_writes,
        audits_doc=audits_doc,
        sqlite_path=SQLITE_PATH,
        stage="apply_external_source_fixes",
        unresolved_builder=_build_unresolved,
    )
    eff_lp = (
        DEFAULT_LEARNING_PATH
        if SHARDS_DIR.resolve().is_relative_to(ROOT.resolve()) and ovr_path.resolve().is_relative_to(ROOT.resolve())
        else None
    )
    if ext_learning_outcomes and eff_lp is not None:
        AdaptiveLearningStore.locked_update(
            eff_lp,
            lambda lstore: lstore.record_external_resolution_feedback(
                f"ext_fix:{ovr_path.stem}:"
                + hashlib.sha1(
                    "\n".join(
                        sorted(f"{o.maamar_id}|{o.display_ref_he}|{o.sefaria_ref}" for o in ext_learning_outcomes)
                    ).encode("utf-8")
                ).hexdigest()[:10],
                ext_learning_outcomes,
            ),
        )
    print(
        f"Applied overrides to {len(matched)} citation(s) across {len(changed_mids)} maamar(im) "
        f"(confirmed_oral={len(confirmed_oral_uids)})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
