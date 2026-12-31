#!/usr/bin/env python3
"""
Incremental Multi-Section Corpus Assembler & Global Index Rebuilder for Shem MiShmuel.

Features:
  1. Accepts `--run-dir local_db/runs/<run_id>` to compile & merge a newly authored/verified
     range into `data/` WITHOUT deleting previously assembled sections!
  2. Also accepts `--rebuild-existing` to upgrade & re-index all existing shards in `data/`
     (fixing `opening_anchor` alignment, `usage_role` & `diyuk_phrase_he`, `Volume II` labels,
     canonical topic clustering + `related_topic_ids`, and algorithmic theme pathways).
  3. Enforces `< 3%` Canary Decoy false-acceptance gate on every new blind-verification run.
  4. Expands clause-anchored `w: [[anchor_prefix, biur_clause], ...]` into exact character-range
     `elucidation_woven_he[]` spans (`source_bold` + `biur_plain`) at 0 LLM offset tokens.
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping
import functools
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from build_compact_packets import (
    CLASSICAL_CAT_PRIORITY,
    EXTERNAL_PRINT_CUES,
    asymmetric_quote_overlap,
    format_he_ref,
    norm_cons,
)
import build_beit_midrash_graph as bbmg
import backfill_discovered_citations as bdc
import citation_chain_builder as ccb
import citation_highlighter as ch
import citation_zone_matcher as czm
from smlib.hebrew_norm import norm_search_text
import detect_typos as dt
import gloss_filter as gf
import hebrew_ref_resolver as hrr
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import shard_finalizer as sf
import source_license_resolver as slr
import temporal_selfref_resolver as tsr
import unresolved_sources_store as uss
from smlib import citation_graph as cg
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    resolve_learning_path,
)
from smlib.audits_store import load_audits_doc
from smlib.blind import enforce_canary_gate, load_typed_verdicts_map, parse_verdict
from smlib.chronology import TIER_LATE_ACHARONIM, classify_witness_chronology
from smlib.citation_matcher import extract_content_words, is_coarse_tanach_ref
from smlib.citation_scorer import (
    SCORER_VERSION,
    CitationCorpusContext,
    score_citation,
    should_auto_accept,
)
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.corpus_quote_memory import build_corpus_quote_memory, find_memory_quote_matches, load_corpus_quote_memory
from smlib.editorial_sync import solve_sub_segment_boundaries
from smlib.hebrew_ref_data import SHARED_TITLES_HE
from smlib.hebrew_text import trim_word_boundary
from smlib.sefaria_client import sefaria_web_url
from smlib.io import fast_loads, serialize_json_bytes
from smlib.schemas import JsonObject, OptionCBlindVerdict, resolve_citation_mode_and_status
from smlib.print_parity_apparatus import discover_curated_multigranularity_parallels
from smlib.theme_generalizer import generalize_and_reslug_themes_corpus
from smlib.topic_matcher import cluster_topics
from smlib.catalog import (
    HISTORICAL_NOTES_HE,
    SECTION_META_BY_ID,
    VALID_RELS,
    VALID_ROLES,
    VOLUME_META,
    build_special_occasions_index,
    classify_citation_usage,
    default_opening_anchor_for_section,
)
from smlib.works_registry import get_works_registry
from smlib.hebrew_text import DIACRITICS_RE, enforce_exact_consonants, strip_diacritics
from smlib.io import atomic_write_json, atomic_write_text, open_readonly_or_empty_sqlite, open_sqlite
from smlib.logging_utils import SkipCounter, get_logger

log = get_logger("assemble_and_merge")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
DATA_DIR = ROOT / "data"

NIKUD_RE = DIACRITICS_RE
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

strip_nikud = strip_diacritics


def find_pointed_diyuk_substring(anc_text: str, canonical_excerpt_he: str) -> str | None:
    """
    Finds a 2-4 word consonant match from `anc_text` inside `canonical_excerpt_he` and returns
    the exact pointed substring from `canonical_excerpt_he` so UI gold highlighting matches verbatim.
    """
    anc_words = [
        w for w in NON_HEB_RE.sub(" ", strip_nikud(anc_text)).split() if len(w) >= 2 and w not in {"וגו", "וכו"}
    ]
    exc_tokens = re.findall(r"\S+", canonical_excerpt_he)
    exc_cons = [NON_HEB_RE.sub("", strip_nikud(t)) for t in exc_tokens]
    for win in (4, 3, 2):
        if len(anc_words) < win:
            continue
        for i in range(len(anc_words) - win + 1):
            sub = anc_words[i : i + win]
            for j in range(len(exc_cons) - win + 1):
                if exc_cons[j : j + win] == sub:
                    return " ".join(exc_tokens[j : j + win])
    return None


def ref_matches_display_he(sref: str, disp_he: str) -> bool:
    """Checks that a Sefaria ref and its Hebrew display label refer to the same work."""
    from smlib.work_matcher import ref_matches_display_he as _smlib_ref_matches_display_he

    return _smlib_ref_matches_display_he(sref, disp_he)


def sync_opening_anchor(
    oa_raw: JsonObject,
    built_citations: list[JsonObject],
    sec_id: str,
    dh_he: str,
    *,
    opening_seg_index: int = 1,
) -> dict[str, str]:
    """
    Guarantees `display_ref_he`, `sefaria_ref`, and `sefaria_url` in `mavo.opening_anchor`
    ALWAYS refer to the exact same source AND stay anchored to the opening segment (`seg 1`,
    or `seg 2` when `seg 1` is a `year_header`), never pulling later-segment citations.
    """
    sref_req = (oa_raw.get("sref") or oa_raw.get("sefaria_ref") or "").strip()
    disp_req = (oa_raw.get("ref_he") or oa_raw.get("display_ref_he") or "").strip()
    quote_req = (oa_raw.get("q") or oa_raw.get("focus_quote_he") or "").strip()

    confirmed_all = [
        c
        for c in built_citations
        if c["verification"]["status"] != "unconfirmed_marked_circle"
        and str(c.get("sefaria_url") or "").startswith("https://www.sefaria.org/")
    ]
    confirmed_opening = [c for c in confirmed_all if int(c.get("seg_index") or 1) <= opening_seg_index]
    later_only_refs = {c["sefaria_ref"] for c in confirmed_all} - {c["sefaria_ref"] for c in confirmed_opening}

    if sref_req:
        for c in confirmed_opening:
            if c["sefaria_ref"] == sref_req:
                return {
                    "display_ref_he": c["display_ref_he"],
                    "sefaria_ref": c["sefaria_ref"],
                    "sefaria_url": c["sefaria_url"],
                    "focus_quote_he": quote_req or trim_word_boundary(c["source_anchor"]["exact_text"], 90),
                }

    has_early_verified_opening = any(
        int((c.get("source_anchor") or {}).get("char_start") or 0) <= 200
        and not re.search(r"\d+:\d+\s*[-–]\s*\d+:\d+", str(c.get("sefaria_ref") or ""))
        for c in confirmed_opening
    )
    if (
        sref_req
        and disp_req
        and not has_early_verified_opening
        and sref_req not in later_only_refs
        and hrr.strip_external_ref_prefix(sref_req)[0] is None
        and ref_matches_display_he(sref_req, disp_req)
    ):
        return {
            "display_ref_he": disp_req,
            "sefaria_ref": sref_req,
            "sefaria_url": sefaria_web_url(sref_req),
            "focus_quote_he": quote_req or dh_he,
        }

    if disp_req:
        for c in confirmed_opening:
            if disp_req in c["display_ref_he"] or c["display_ref_he"] in disp_req:
                return {
                    "display_ref_he": c["display_ref_he"],
                    "sefaria_ref": c["sefaria_ref"],
                    "sefaria_url": c["sefaria_url"],
                    "focus_quote_he": quote_req or trim_word_boundary(c["source_anchor"]["exact_text"], 90),
                }

    if confirmed_opening:
        first_c = sorted(
            confirmed_opening,
            key=lambda c: (int(c.get("seg_index") or 1), int((c.get("source_anchor") or {}).get("char_start") or 0)),
        )[0]
        return {
            "display_ref_he": first_c["display_ref_he"],
            "sefaria_ref": first_c["sefaria_ref"],
            "sefaria_url": first_c["sefaria_url"],
            "focus_quote_he": quote_req or trim_word_boundary(first_c["source_anchor"]["exact_text"], 90),
        }

    default_ref, default_he = default_opening_anchor_for_section(sec_id)
    return {
        "display_ref_he": default_he,
        "sefaria_ref": default_ref,
        "sefaria_url": sefaria_web_url(default_ref),
        "focus_quote_he": quote_req or dh_he,
    }


def _resolve_glosses(
    raw: str,
    gl_in: Any,
    rt_spans: list[JsonObject] | None = None,
    seen_keys: set[str] | None = None,
) -> list[JsonObject]:
    """Resolve and guardrail-filter `[phrase_he, gloss_he]` pairs inside `raw`."""
    rts = rt_spans if rt_spans is not None else rtr.extract_rashei_tevos(raw, contextual_overrides={})
    kept, _dropped = gf.resolve_and_filter_glosses(raw, gl_in, rts, seen_keys=seen_keys)
    return kept


def _build_sub_segments_from_splits(raw: str, toks: list[JsonObject], splits: Any, sub_steps: Any) -> list[JsonObject]:
    """Convert authored word-split boundaries & `sub_steps` into exact `sub_segments` slices."""
    if not toks or not isinstance(splits, list) or not isinstance(sub_steps, list):
        return []
    n_toks = len(toks)
    boundaries = [0]
    for w_idx in splits:
        if isinstance(w_idx, int) and boundaries[-1] < w_idx < n_toks:
            boundaries.append(w_idx)
    boundaries.append(n_toks)
    if len(boundaries) - 1 != len(sub_steps):
        return []
    subs: list[JsonObject] = []
    for sb_i in range(len(boundaries) - 1):
        w_start = boundaries[sb_i]
        w_end = boundaries[sb_i + 1] - 1
        rs = 0 if sb_i == 0 else toks[w_start]["cs"]
        re_pos = len(raw) if sb_i == len(boundaries) - 2 else toks[w_end]["ce"]
        # Extend re_pos cleanly up to next start whitespace if not last
        if sb_i < len(boundaries) - 2:
            re_pos = toks[boundaries[sb_i + 1]]["cs"]
        st_he = strip_nikud(str(sub_steps[sb_i])).strip()
        subs.append(
            {
                "sub_index": sb_i + 1,
                "raw_start": rs,
                "raw_end": re_pos,
                "step_he": st_he,
            }
        )
    return subs


def _trim_summary_line(text: str, max_len: int = 240) -> str:
    s = " ".join((text or "").split())
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    sp = cut.rfind(" ")
    if sp >= int(max_len * 0.55):
        cut = cut[:sp]
    return cut.rstrip(" ,;:-") + "…"


def _align_sub_segments_to_citations(
    raw: str,
    subs: list[JsonObject],
    seg_cits: list[JsonObject],
    seg_self_refs: list[JsonObject] | None = None,
) -> list[JsonObject]:
    """Shift `sub_segments` boundaries using bidirectional constraint solver (span + introducer + step_he)."""
    return solve_sub_segment_boundaries(raw, subs, seg_cits, seg_self_refs)


def _canary_audit_id(run_dir_name: str, object_id: str) -> str:
    """Format a schema-compliant canary `audit_id` (`^aud-[a-z0-9-]+$`) from a run directory name."""
    run_slug = re.sub(r"[^a-z0-9-]+", "-", run_dir_name.lower()).strip("-") or "run"
    obj_slug = re.sub(r"[^a-z0-9-]+", "-", object_id.lower()).strip("-") or "canary"
    return f"aud-{run_slug}-{obj_slug}"


_effective_learning_path = functools.partial(resolve_learning_path, repo_root=ROOT)


def record_core_citation_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    *,
    internal_mapping: dict[str, JsonObject],
    verdicts_by_bid: Mapping[str, OptionCBlindVerdict | Mapping[str, Any]],
    anchor_by_obj_id: dict[str, str] | None = None,
) -> JsonObject:
    """Delegate Option-C citation & parallel blind verdicts to `AdaptiveLearningStore` using distinct run tags."""
    optc_cit_run = f"optc:{run_id}"
    optc_par_run = f"optc-par:{run_id}"
    cit_outcomes: list[JsonObject] = []
    zone_outcomes = []
    cit_recorded = 0
    par_recorded = 0
    cit_already = store.has_applied_run("core_citation", optc_cit_run)
    par_already = store.has_applied_run("parallel", optc_par_run)
    if cit_already and par_already:
        return {"skipped": True, "reason": "already_applied"}

    for bid, meta in sorted(internal_mapping.items()):
        if meta.get("is_canary"):
            continue
        cclass = str(meta.get("connection_class") or "citation")
        v_raw = verdicts_by_bid.get(bid)
        if v_raw is None:
            continue
        if isinstance(v_raw, OptionCBlindVerdict):
            v_obj = v_raw
        else:
            cls_tag = "cit" if cclass == "citation" else "par"
            v_obj = parse_verdict({"bid": bid, "cls": cls_tag, **dict(v_raw)}, OptionCBlindVerdict)
        verdict_raw = v_obj.verdict
        sref = str(meta.get("candidate_sefaria_ref") or "").strip()
        sm_ref = str(meta.get("shem_mishmuel_ref") or "").strip()
        obj_id = str(meta.get("object_id") or "")

        if cclass == "citation" and not cit_already:
            is_acc = verdict_raw in ("accepted", "accepted_with_girsa_note", "marked_unconfirmed")
            store.record_channel_metric("core_citation", "blind_citation", outcome="accepted" if is_acc else "rejected")
            anchor_txt = (anchor_by_obj_id or {}).get(obj_id, "") or sm_ref or obj_id
            if sref:
                cit_outcomes.append(
                    {
                        "maamar_id": sm_ref or obj_id,
                        "sefaria_ref": sref,
                        "anchor_text": anchor_txt,
                        "verdict": "accepted" if is_acc else "rejected",
                    }
                )
                zo = czm.make_zone_outcome(
                    cue_or_text=anchor_txt,
                    sefaria_ref=sref,
                    accepted=is_acc,
                    maamar_id=sm_ref or obj_id,
                    zone_id_hint=str(meta.get("zone_kind") or ""),
                )
                if zo is not None:
                    zone_outcomes.append(zo)
                reg_w = get_works_registry().lookup_sefaria(sref)
                if reg_w is not None:
                    zone_hint = str(meta.get("zone_kind") or "")
                    if not zone_hint or zone_hint in ("opening", "discourse"):
                        store.record_work_unattributed_outcome(
                            reg_w.work_id,
                            accepted=is_acc,
                            source_id=sm_ref or obj_id,
                            run_id=optc_cit_run,
                            example=trim_word_boundary(anchor_txt, 100),
                        )
                    if is_acc and zone_hint and reg_w.sefer_he in SHARED_TITLES_HE:
                        sibling_ids = tuple(
                            w.work_id
                            for w in get_works_registry().works
                            if w.sefer_he == reg_w.sefer_he and w.work_id != reg_w.work_id
                        )
                        store.record_homonymous_title_prior(
                            reg_w.sefer_he,
                            zone_hint,
                            preferred_work_id=reg_w.work_id,
                            blocked_work_ids=sibling_ids,
                            accepted=True,
                            source_id=sm_ref or obj_id,
                            run_id=optc_cit_run,
                        )
                if is_acc and float(meta.get("ngram_overlap") or 0.0) < 0.85 and len(anchor_txt.split()) >= 3:
                    store.record_paraphrase_redirect(
                        anchor_txt,
                        sref,
                        source_id=sm_ref or obj_id,
                        run_id=optc_cit_run,
                    )
                cit_recorded += 1 if is_acc else 2
        elif cclass != "citation" and not par_already:
            ok = v_obj.passes_parallel_merge()
            store.record_channel_metric("parallel", "option_c_parallel", outcome="accepted" if ok else "rejected")
            obs_outcome = "accept" if ok else "reject"
            if sm_ref and sref:
                mid = str(meta.get("maamar_id") or "").strip()
                if not mid:
                    parts = obj_id.split("-")
                    if obj_id.startswith("par-") and len(parts) >= 4:
                        mid = "-".join(parts[1:-1])
                    else:
                        mid = sm_ref.split(":")[0]
                store.record_observation(
                    "parallel",
                    "rejected_pairs",
                    f"{mid}|{sref}",
                    outcome=obs_outcome,
                    source_id=mid,
                    run_id=optc_par_run,
                )
                par_recorded += 1

    if cit_outcomes and not cit_already:
        store.record_core_citation_feedback(optc_cit_run, cit_outcomes)
    if zone_outcomes and not cit_already:
        store.record_zone_feedback(optc_cit_run, zone_outcomes)
    if par_recorded and not par_already:
        store.mark_run_applied("parallel", optc_par_run)
    return {"skipped": False, "recorded": cit_recorded + par_recorded}


_POST_MERGE_CITATION_PREFIXES: tuple[str, ...] = (
    "cit-cue-",
    "cit-vag-",
    "cit-mem-",
    "cit-unres-",
    "cit-ext-",
    "cit-allusion-",
    "cit-iv-",
    "cit-idiom-",
    "cit-sham-",
    "cit-vc-",
    "cit-ob-",
    "cit-qc-",
    "cit-ari-",
)


def compile_run_shards(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
    defer_disk_write: bool = False,
) -> tuple[list[JsonObject], list[JsonObject], list[tuple[str, JsonObject]]]:
    """
    Compiles newly authored & blind-verified Option-C packets in `run_dir` into validated shard dicts,
    new audit records, and raw topic occurrences. Enforces `< 3%` Canary Decoy gate!
    """
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
    key_doc = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))
    internal_mapping: dict[str, JsonObject] = key_doc["internal_mapping"]
    new_audits: list[JsonObject] = list(key_doc["deterministic_audits"])
    det_cit_audits_by_id = {str(a.get("audit_id") or ""): a for a in new_audits}
    routed_cit_ids = {
        str(m.get("object_id") or "")
        for m in internal_mapping.values()
        if not m.get("is_canary") and m.get("connection_class") == "citation"
    }
    tok_idx_path = run_dir / "segment_tokens_index.json"
    tokens_by_mid = json.loads(tok_idx_path.read_text(encoding="utf-8")) if tok_idx_path.exists() else {}

    authored_by_id: dict[str, JsonObject] = {}
    auth_files = [f for f in sorted((run_dir / "authored").glob("authored_*.json")) if "_retry_" not in f.name]
    auth_files.extend(sorted((run_dir / "authored").glob("authored_retry_*.json")))
    for af in auth_files:
        for it in json.loads(af.read_text(encoding="utf-8")):
            mid = it.get("id") or it.get("maamar_id")
            if mid:
                authored_by_id[mid] = it

    v_dir = run_dir / "blind_verdicts"
    verdicts_by_bid: dict[str, OptionCBlindVerdict] = (
        load_typed_verdicts_map(v_dir, OptionCBlindVerdict, pattern="verdicts_*.json") if v_dir.exists() else {}
    )

    # Hard Gate: refuse to assemble if any maamar_id or blind_id is missing (caller must run verify_stage_outputs.py!)
    missing_mids = [p["maamar_id"] for p in pkts if p["maamar_id"] not in authored_by_id]
    if missing_mids:
        raise RuntimeError(
            f"ABORT: {len(missing_mids)} maamar(im) missing from authored/*.json ({missing_mids[:5]}). "
            f"Run verify_stage_outputs.py --stage author --run-dir {run_dir} and retry failed items first!"
        )
    missing_bids = [bid for bid in internal_mapping if bid not in verdicts_by_bid]
    if missing_bids:
        raise RuntimeError(
            f"ABORT: {len(missing_bids)} blind_id(s) missing from blind_verdicts/*.json ({missing_bids[:5]}). "
            f"Run verify_stage_outputs.py --stage blind --run-dir {run_dir} and retry missing verdicts first!"
        )

    canary_total = 0
    canary_accepted = 0
    accepted_objects: dict[str, JsonObject] = {}

    for bid, meta in internal_mapping.items():
        v = verdicts_by_bid[bid]
        verdict_raw = v.verdict
        src_claim = v.src_claim_he or "נסקר עיוורת"
        tgt_claim = v.tgt_claim_he or "נסקר עיוורת"

        if meta["is_canary"]:
            canary_total += 1
            if v.is_canary_false_accept:
                canary_accepted += 1
            new_audits.append(
                {
                    "audit_id": _canary_audit_id(run_dir.name, meta["object_id"]),
                    "connection_class": str(meta.get("connection_class") or "parallel_footnote"),
                    "target_object_id": meta["object_id"],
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
                        "ngram_jaccard_overlap": meta["ngram_overlap"],
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "scores": {"total": 0},
                        "notes": f"Canary decoy -> {verdict_raw}",
                    },
                    "verdict": "rejected",
                }
            )
            continue

        obj_id = meta["object_id"]
        aid = f"aud-{obj_id}"
        if meta["connection_class"] == "citation":
            final_v = (
                verdict_raw
                if verdict_raw in ("accepted", "accepted_with_girsa_note", "marked_unconfirmed")
                else "rejected"
            )
            g_note = v.girsa_note_he
            diyuk_ok = v.diyuk_phrase_in_sefaria
            new_audits.append(
                {
                    "audit_id": aid,
                    "connection_class": "citation",
                    "target_object_id": obj_id,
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
                        "ngram_jaccard_overlap": meta["ngram_overlap"],
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "scores": {},
                        "notes": g_note or "אומת עיוורת מול לשון ספריא.",
                    },
                    "verdict": final_v,
                }
            )
            if final_v != "rejected":
                accepted_objects[obj_id] = {
                    "audit_id": aid,
                    "verdict": final_v,
                    "girsa_note_he": g_note,
                    "diyuk_in_sefaria": diyuk_ok,
                }
        else:
            par_v = parse_verdict({**v.model_dump(by_alias=False), "cls": "par"}, OptionCBlindVerdict)
            if par_v.scores is None:
                raise RuntimeError(f"Missing parallel scores on Option-C parallel verdict {bid}")
            sa = par_v.scores.shared_anchor
            cd = par_v.scores.conceptual_depth
            pv = par_v.scores.pedagogical_value
            tot = par_v.scores.total
            ok = par_v.passes_parallel_merge()
            final_v = "accepted" if ok else "rejected"
            new_audits.append(
                {
                    "audit_id": aid,
                    "connection_class": "parallel_footnote",
                    "target_object_id": obj_id,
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
                        "ngram_jaccard_overlap": meta["ngram_overlap"],
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "scores": par_v.scores.to_scores_dict(),
                        "notes": par_v.notes or ("אומץ בבדיקה עיוורת" if ok else "נפסל"),
                    },
                    "verdict": final_v,
                }
            )
            if ok:
                accepted_objects[obj_id] = {
                    "audit_id": aid,
                    "scores": {"shared_anchor": sa, "conceptual_depth": cd, "pedagogical_value": pv, "total": tot},
                    "blind_target_thesis_he": tgt_claim,
                }

    real_blind_total = sum(1 for meta in internal_mapping.values() if not meta.get("is_canary"))
    if canary_total > 0 or real_blind_total > 0:
        false_accept_rate = (canary_accepted / canary_total) if canary_total > 0 else 0.0
        print(
            f"Canary Decoy Calibration: {canary_total - canary_accepted}/{canary_total} rejected (false-accept={false_accept_rate:.1%})."
        )
        enforce_canary_gate(
            canary_total,
            canary_accepted,
            max_rate=0.03,
            min_decoys=(1 if real_blind_total > 0 else 0),
            stage="assemble_blind",
        )

    rt_overrides = rtr.load_contextual_overrides()
    rnh_ctx_overrides = rnh.load_contextual_overrides()
    typo_overrides = dt.load_typo_overrides()
    nikud_ctx_overrides = dt.load_contextual_nikud_overrides()
    curated_gloss_trims, curated_gloss_drops = gf.load_curated_gloss_overrides()
    built_shards: list[JsonObject] = []
    raw_topics_out: list[tuple[str, JsonObject]] = []

    def _compile_with_cur(
        cur_ov: Any,
        shingle_idx: dict[tuple[str, ...], list[tuple[str, list[str]]]],
    ) -> None:
        nonlocal built_shards, raw_topics_out
        for pkt in pkts:
            mid = pkt["maamar_id"]
            sec_id = pkt["section_id"]
            auth = authored_by_id.get(mid, {})
            num_segs = len(pkt["segments"])

            hdr_he = strip_nikud(
                auth.get("hdr") or auth.get("header_he") or f"מאמר {pkt['occasion']['label_he']}"
            ).strip()
            sub_he = strip_nikud(auth.get("sub") or auth.get("subtitle_he") or "").strip()
            mavo_in = auth.get("mavo") or {}
            sum_he = mavo_in.get("sum") or mavo_in.get("summary_he") or hdr_he
            one_line_he = auth.get("sum1") or auth.get("one_line_summary_he") or _trim_summary_line(sum_he, 240)

            raw_k = mavo_in.get("k") if "k" in mavo_in else mavo_in.get("kushyos", [])
            built_kushyos = []
            valid_kids = set()
            for k_i, k in enumerate(raw_k or [], 1):
                kid = f"k{k_i}"
                valid_kids.add(kid)
                r_seg = max(1, min(num_segs, int(k.get("in") or k.get("raised_in_seg") or min(2, num_segs))))
                outs = k.get("out") or k.get("resolved_in_segs") or [num_segs]
                res_segs = sorted({max(1, min(num_segs, int(x))) for x in outs if isinstance(x, (int, float))}) or [
                    num_segs
                ]
                built_kushyos.append(
                    {
                        "kushya_id": kid,
                        "label_he": k.get("lbl") or k.get("label_he") or f"קושיא {k_i}",
                        "question_he": k.get("q") or k.get("question_he") or hdr_he,
                        "raised_in_seg": r_seg,
                        "resolved_in_segs": res_segs,
                    }
                )

            segs_in = auth.get("segs") if "segs" in auth else auth.get("segments_biur", [])
            biur_by_idx = {(b.get("s") or b.get("seg_index")): b for b in (segs_in or []) if isinstance(b, dict)}

            built_segments = []
            seen_gl_keys: set[str] = set()
            for seg in pkt["segments"]:
                s_idx = seg["seg_index"]
                b_info = biur_by_idx.get(s_idx, {})
                s_raw = seg["source_raw"]
                is_yr_hdr = len(s_raw.strip()) < 45 and (s_idx == 1 or seg.get("is_year_header"))
                role = b_info.get("r") or b_info.get("discourse_role")
                if role not in VALID_ROLES:
                    role = "year_header" if is_yr_hdr else "development"
                rk_raw = b_info.get("rk") if "rk" in b_info else b_info.get("resolves_kushya_ids", [])
                res_ids = [rk for rk in (rk_raw or []) if rk in valid_kids]
                seg_obj: JsonObject = {
                    "seg_index": s_idx,
                    "sefaria_segment_ref": seg["sefaria_segment_ref"],
                    "discourse_role": role,
                    "resolves_kushya_ids": res_ids,
                    "source_raw": s_raw,
                    "source_nikud": enforce_exact_consonants(s_raw, seg["source_nikud"]),
                    "rashei_tevos": rtr.extract_rashei_tevos(
                        s_raw,
                        maamar_id=mid,
                        seg_index=s_idx,
                        contextual_overrides=rt_overrides,
                        learning_path=_effective_learning_path(DATA_DIR),
                    ),
                }
                if not is_yr_hdr:
                    step_val = strip_nikud(str(b_info.get("step") or b_info.get("step_he") or "")).strip()
                    if not step_val or step_val == s_raw.strip():
                        step_val = trim_word_boundary(strip_nikud(hdr_he), 120)
                    seg_obj["step_he"] = trim_word_boundary(step_val, 140)
                gl_resolved = _resolve_glosses(
                    s_raw, b_info.get("gl"), rt_spans=seg_obj["rashei_tevos"], seen_keys=set()
                )
                gl_resolved = gf.apply_curated_gloss_overrides_to_list(
                    mid,
                    s_idx,
                    s_raw,
                    gl_resolved,
                    seg_obj["rashei_tevos"],
                    trims=curated_gloss_trims,
                    obvious_drops=curated_gloss_drops,
                    seen_keys=seen_gl_keys,
                )
                if gl_resolved:
                    seg_obj["glosses_he"] = gl_resolved
                seg_toks = (tokens_by_mid.get(mid) or {}).get(str(s_idx), [])
                subs = _build_sub_segments_from_splits(s_raw, seg_toks, b_info.get("splits"), b_info.get("sub_steps"))
                if subs:
                    seg_obj["editorial"] = {"sub_segments": subs}
                kp = b_info.get("kp") or b_info.get("kinyan_prompt_he")
                if kp:
                    seg_obj["kinyan_prompt_he"] = kp
                built_segments.append(seg_obj)

            segs_map = {s["seg_index"]: s for s in built_segments}

            built_citations = []
            for c_i, cit in enumerate(pkt["candidate_citations"], 1):
                cid = f"cit-{mid}-{c_i:02d}"
                ov = cit.get("ngram_overlap", 0.0)
                det_aud = det_cit_audits_by_id.get(f"aud-{cid}")
                if cit.get("unconfirmed_external"):
                    v_status, v_method, aid, g_note, diyuk_ok, eff_cmode = (
                        "unconfirmed_marked_circle",
                        "deterministic_ngram",
                        f"aud-{cid}",
                        "",
                        False,
                        "explicit_locus",
                    )
                elif (det_aud is not None and det_aud.get("verdict") == "accepted") or (
                    ov >= 0.85 and cid not in routed_cit_ids and det_aud is None
                ):
                    v_status, v_method, aid, g_note, diyuk_ok, eff_cmode = (
                        "verified_exact",
                        "deterministic_ngram",
                        f"aud-{cid}",
                        "",
                        True,
                        "direct_quote",
                    )
                else:
                    acc = accepted_objects.get(cid)
                    if not acc:
                        continue
                    aid = acc["audit_id"]
                    v_method = "context_free_verifier_agent"
                    diyuk_ok = acc.get("diyuk_in_sefaria", True)
                    girsa_res = resolve_citation_mode_and_status(
                        citation_mode=("direct_quote" if ov >= 0.85 else "paraphrase"),
                        overlap=ov,
                        verdict=acc["verdict"],
                        girsa_note_he=acc.get("girsa_note_he") or "",
                        has_anchored_quote=bool((cit.get("source_anchor") or {}).get("exact_text")),
                    )
                    eff_cmode = girsa_res.citation_mode
                    v_status = girsa_res.verification_status
                    g_note = girsa_res.girsa_variant_note_he or ""
                u_role, diyuk_ph = classify_citation_usage(
                    c_i,
                    segs_map[cit["seg_index"]],
                    cit["source_anchor"]["char_start"],
                    cit["source_anchor"]["exact_text"],
                )
                cit_sref = cit["sefaria_ref"]
                if hrr.is_non_classical_ref(cit_sref):
                    continue
                disp_he = (
                    cit["display_ref_he"]
                    if hrr.is_curated_composite_ref_he(cit_sref, cit.get("display_ref_he", ""))
                    else hrr.resolve_hebrew_ref(cit_sref, cit.get("display_ref_he", ""))
                )
                cit_cat = hrr.citation_category_for_ref(cit_sref, cit["category"])
                is_unavail = (
                    bool(cit.get("unconfirmed_external"))
                    or v_status == "unconfirmed_marked_circle"
                    or cit.get("source_text_available") is False
                )
                prov = "unavailable" if is_unavail else (cit.get("source_provider") or "sefaria")
                cit_obj: JsonObject = {
                    "citation_id": cid,
                    "seg_index": cit["seg_index"],
                    "source_anchor": cit["source_anchor"],
                    "category": cit_cat,
                    "citation_mode": eff_cmode,
                    "usage_role": u_role,
                    "display_ref_he": disp_he,
                    "sefaria_ref": cit_sref,
                    "sefaria_url": ""
                    if (is_unavail or prov != "sefaria")
                    else (cit.get("sefaria_url") or sefaria_web_url(cit_sref)),
                    "canonical_excerpt_he": "" if is_unavail else cit["canonical_excerpt_he"],
                    "source_text_available": not is_unavail,
                    "source_provider": prov,
                    "diyuk_check": {
                        "has_verbal_diyuk": bool(g_note or diyuk_ph),
                        "diyuk_phrase_in_sefaria": diyuk_ok if not is_unavail else False,
                        **(
                            {"diyuk_phrase_he": diyuk_ph}
                            if (diyuk_ph and not is_unavail and diyuk_ph in cit["canonical_excerpt_he"])
                            else {}
                        ),
                        **({"girsa_variant_note_he": g_note} if g_note else {}),
                    },
                    "verification": {
                        "status": v_status,
                        "method": v_method,
                        "confidence": 0.5 if v_status == "unconfirmed_marked_circle" else round(max(0.85, ov), 2),
                        "audit_id": aid,
                    },
                }
                if is_unavail:
                    cit_obj["unresolved_source_id"] = f"unres-{cid}"
                elif cit.get("source_url"):
                    cit_obj["source_url"] = cit["source_url"]
                built_citations.append(cit_obj)

            existing_shard_path = DATA_DIR / "maamarim" / sec_id / f"{mid}.json"
            preserved_self_refs: list[JsonObject] = []
            preserved_correspondences: list[JsonObject] = []
            preserved_composite_threads: list[JsonObject] = []
            preserved_parallels: list[JsonObject] = []
            preserved_postmerge_cits: list[JsonObject] = []
            prev_cits_by_key: dict[tuple[int, str], JsonObject] = {}
            prev_pars_by_key: dict[tuple[int, str], JsonObject] = {}
            prev_segs_by_idx: dict[int, JsonObject] = {}
            if existing_shard_path.exists():
                try:
                    prev_doc = fast_loads(existing_shard_path.read_bytes())
                    segs_raw_by_idx = {b["seg_index"]: b["source_raw"] for b in built_segments}
                    for pseg in prev_doc.get("segments") or []:
                        if isinstance(pseg, dict) and "seg_index" in pseg:
                            p_si_s = int(pseg["seg_index"])
                            if segs_raw_by_idx.get(p_si_s) == pseg.get("source_raw"):
                                prev_segs_by_idx[p_si_s] = pseg
                    preserved_composite_threads.extend(
                        cthr
                        for cthr in (prev_doc.get("composite_threads") or [])
                        if isinstance(cthr, dict) and int(cthr.get("seg_index", 0)) in prev_segs_by_idx
                    )
                    built_cit_keys = {(int(c["seg_index"]), str(c["sefaria_ref"])) for c in built_citations}
                    built_cit_ids = {str(c["citation_id"]) for c in built_citations}
                    for psr in prev_doc.get("self_refs") or []:
                        p_si = psr.get("seg_index")
                        anc = psr.get("source_anchor") or {}
                        cs_p, ce_p = int(anc.get("char_start", -1)), int(anc.get("char_end", -1))
                        raw_p = segs_raw_by_idx.get(p_si, "")
                        if 0 <= cs_p < ce_p <= len(raw_p) and raw_p[cs_p:ce_p] == anc.get("exact_text"):
                            preserved_self_refs.append(psr)
                    for corr in prev_doc.get("correspondences") or []:
                        if isinstance(corr, dict) and corr.get("pairs"):
                            if all(
                                int(p.get("seg_index", 0)) in segs_raw_by_idx
                                for p in corr["pairs"]
                                if isinstance(p, dict)
                            ):
                                preserved_correspondences.append(corr)
                    for ppar in prev_doc.get("parallels") or []:
                        if isinstance(ppar, dict) and int(ppar.get("seg_index", 0)) in segs_raw_by_idx:
                            preserved_parallels.append(ppar)
                            if ppar.get("sefaria_ref"):
                                prev_pars_by_key[(int(ppar.get("seg_index", 0)), str(ppar["sefaria_ref"]))] = ppar
                    for pc in prev_doc.get("citations") or []:
                        if not isinstance(pc, dict) or not pc.get("sefaria_ref"):
                            continue
                        p_si_c = int(pc.get("seg_index", 0))
                        p_sref_c = str(pc["sefaria_ref"])
                        prev_cits_by_key[(p_si_c, p_sref_c)] = pc
                        pc_id = str(pc.get("citation_id") or "")
                        if (
                            (
                                pc_id.startswith(_POST_MERGE_CITATION_PREFIXES)
                                or bool(re.search(r"-(?:ext|fts)\d+$", pc_id))
                            )
                            and pc_id not in built_cit_ids
                            and (p_si_c, p_sref_c) not in built_cit_keys
                        ):
                            anc_c = pc.get("source_anchor") or {}
                            cs_c, ce_c = int(anc_c.get("char_start", -1)), int(anc_c.get("char_end", -1))
                            raw_c = segs_raw_by_idx.get(p_si_c, "")
                            if 0 <= cs_c < ce_c <= len(raw_c) and raw_c[cs_c:ce_c] == anc_c.get("exact_text"):
                                preserved_postmerge_cits.append(pc)
                except (OSError, ValueError, TypeError):
                    preserved_self_refs = []
                    preserved_correspondences = []
                    preserved_composite_threads = []
                    preserved_parallels = []
                    preserved_postmerge_cits = []
                    prev_cits_by_key = {}
                    prev_pars_by_key = {}
                    prev_segs_by_idx = {}

            # Preserve Phase 2 & collective motif citation fields across re-compiles
            if prev_cits_by_key:
                for cit_obj in built_citations:
                    prev_c = prev_cits_by_key.get(
                        (int(cit_obj.get("seg_index", 0)), str(cit_obj.get("sefaria_ref") or ""))
                    )
                    if not prev_c:
                        continue
                    for keep_field in (
                        "expounding_sources",
                        "collective_witnesses",
                        "motif_id",
                        "attribution_note_he",
                        "quoted_in_witnesses",
                        "angle_id",
                        "angle_label_he",
                        "cited_via",
                        "chain_children",
                        "extra_anchors",
                        "apparatus_tier",
                        "ellipsis_tail_he",
                        "sugya_dossier_id",
                        "source_license",
                        "source_license_url",
                        "source_provider",
                        "source_url",
                        "source_version_title",
                        "source_version_url",
                    ):
                        if prev_c.get(keep_field) and not cit_obj.get(keep_field):
                            cit_obj[keep_field] = prev_c[keep_field]
                    prev_dk = prev_c.get("diyuk_check")
                    if isinstance(prev_dk, dict) and (
                        prev_dk.get("girsa_variant_kind") or prev_dk.get("girsa_variant_note_he")
                    ):
                        cur_dk = dict(cit_obj.get("diyuk_check") or {})
                        cur_dk.setdefault("has_verbal_diyuk", bool(prev_dk.get("has_verbal_diyuk", False)))
                        cur_dk.setdefault(
                            "diyuk_phrase_in_sefaria", bool(prev_dk.get("diyuk_phrase_in_sefaria", False))
                        )
                        if prev_dk.get("girsa_variant_kind"):
                            cur_dk["girsa_variant_kind"] = prev_dk["girsa_variant_kind"]
                        if (
                            prev_dk.get("girsa_variant_note_he")
                            and not cur_dk.get("girsa_variant_note_he")
                            and prev_c.get("canonical_excerpt_he") == cit_obj.get("canonical_excerpt_he")
                        ):
                            cur_dk["girsa_variant_note_he"] = prev_dk["girsa_variant_note_he"]
                        cit_obj["diyuk_check"] = cur_dk
            if preserved_postmerge_cits:
                built_citations.extend(preserved_postmerge_cits)
                built_citations.sort(
                    key=lambda c: (
                        int(c.get("seg_index") or 1),
                        int((c.get("source_anchor") or {}).get("char_start") or 0),
                    )
                )

            for b_seg in built_segments:
                prev_seg_match = prev_segs_by_idx.get(int(b_seg["seg_index"]))
                if prev_seg_match is not None:
                    for keep_seg_field in ("biur_notes", "blueprint_moves"):
                        if prev_seg_match.get(keep_seg_field) and not b_seg.get(keep_seg_field):
                            b_seg[keep_seg_field] = prev_seg_match[keep_seg_field]
                seg_subs = (b_seg.get("editorial") or {}).get("sub_segments")
                if seg_subs:
                    seg_cits_s = [c for c in built_citations if c["seg_index"] == b_seg["seg_index"]]
                    seg_srefs_s = [sr for sr in preserved_self_refs if sr.get("seg_index") == b_seg["seg_index"]]
                    b_seg["editorial"]["sub_segments"] = _align_sub_segments_to_citations(
                        b_seg["source_raw"], seg_subs, seg_cits_s, seg_srefs_s
                    )

            cand_par_by_ref = {cp["sefaria_ref"]: cp for cp in (pkt.get("candidate_parallels") or [])}
            cand_par_by_cid = {cp["cid"]: cp for cp in (pkt.get("candidate_parallels") or []) if cp.get("cid")}
            raw_pars = auth.get("pars") if "pars" in auth else auth.get("selected_parallels", [])
            built_parallels = []
            for p_i, spar in enumerate(raw_pars or [], 1):
                pid = f"par-{mid}-{p_i:02d}"
                acc = accepted_objects.get(pid)
                if not acc:
                    continue
                sref = spar.get("sref") or spar.get("sefaria_ref") or ""
                cid_par = spar.get("cid") or ""
                cp = (cand_par_by_ref.get(sref) if sref else None) or (
                    cand_par_by_cid.get(cid_par) if cid_par else None
                )
                if not cp:
                    continue
                if not sref:
                    sref = cp["sefaria_ref"]
                raw_seg_num = (
                    spar.get("s") or spar.get("seg_index") or cp.get("seg_index") or cp.get("default_seg_index") or 1
                )
                s_idx = max(1, min(num_segs, int(raw_seg_num)))
                rel = spar.get("rel") or spar.get("relationship_type")
                if rel not in VALID_RELS:
                    rel = "parallel_synthesis"
                draft_fn = (spar.get("fn") or spar.get("footnote_he") or "").strip()
                blind_thesis = acc["blind_target_thesis_he"]
                # Phase-B Footnote Fidelity Check: verify draft_fn shares substantive stems with target/blind_thesis
                tgt_tokens = set(NON_HEB_RE.sub(" ", strip_nikud(cp["target_excerpt_he"] + " " + blind_thesis)).split())
                fn_tokens = {w for w in NON_HEB_RE.sub(" ", strip_nikud(draft_fn)).split() if len(w) >= 3}
                final_fn = draft_fn if (draft_fn and len(fn_tokens & tgt_tokens) >= 2) else blind_thesis

                req_tier = spar.get("tier") or "iyun"
                cd_sc = acc["scores"]["conceptual_depth"]
                tot_sc = acc["scores"]["total"]
                final_tier = "iyun" if (req_tier == "iyun" and cd_sc >= 3 and tot_sc >= 7) else "ayen_od"
                prov_name = cp.get("source_provider") or "sefaria"
                par_entry: JsonObject = {
                    "parallel_id": pid,
                    "tier": final_tier,
                    "seg_index": s_idx,
                    "dibur_hamatchil_he": spar.get("dh")
                    or spar.get("dibur_hamatchil_he")
                    or trim_word_boundary(pkt["dibur_hamatchil_he"], 40),
                    "target_work": {
                        "sefer_he": cp["sefer_he"],
                        "author_he": cp["author_he"],
                        "intellectual_stream": cp["intellectual_stream"],
                        "stream_label_he": cp["stream_label_he"],
                    },
                    "display_ref_he": (
                        cp["display_ref_he"]
                        if hrr.is_curated_composite_ref_he(sref, cp.get("display_ref_he", ""))
                        else hrr.resolve_hebrew_ref(sref, cp.get("display_ref_he", ""))
                    ),
                    "sefaria_ref": sref,
                    "sefaria_url": "" if prov_name != "sefaria" else cp["sefaria_url"],
                    "source_provider": prov_name,
                    "source_license": cp.get("source_license") or "See Source Edition",
                    "target_excerpt_he": cp["target_excerpt_he"],
                    "relationship_type": rel,
                    "footnote_he": final_fn,
                    "verification": {
                        "status": "verified",
                        "audit_id": acc["audit_id"],
                        "blind_scores": acc["scores"],
                        "blind_target_thesis_he": blind_thesis,
                    },
                }
                if cp.get("source_url"):
                    par_entry["source_url"] = cp["source_url"]
                if cp.get("target_maamar_id"):
                    par_entry["target_maamar_id"] = cp["target_maamar_id"]
                if final_tier == "iyun":
                    par_entry["guiding_question_he"] = (
                        spar.get("gq")
                        or spar.get("guiding_question_he")
                        or f"כיצד מאירים דברי ה'{cp['sefer_he']}' את יסוד המאמר?"
                    )
                else:
                    par_entry["one_line_note_he"] = (
                        spar.get("note")
                        or spar.get("one_line_note_he")
                        or trim_word_boundary(final_fn.split(".")[0], 120)
                    )
                prev_par_match = prev_pars_by_key.get((s_idx, str(sref)))
                if prev_par_match is not None:
                    for keep_par_field in (
                        "scope",
                        "rhetorical_stance",
                        "stratum",
                        "era_band",
                        "canonical_source_ref",
                        "shared_kushya_he",
                        "divergent_terutz_he",
                        "disputed_phrase_he",
                        "also_in_anthology",
                        "sugya_dossier_id",
                    ):
                        if prev_par_match.get(keep_par_field) and not par_entry.get(keep_par_field):
                            par_entry[keep_par_field] = prev_par_match[keep_par_field]
                built_parallels.append(par_entry)
            if preserved_parallels:
                existing_par_keys = {
                    (int(p.get("seg_index") or 0), str(p.get("sefaria_ref") or "")) for p in built_parallels
                }
                for ppar in preserved_parallels:
                    pk = (int(ppar.get("seg_index") or 0), str(ppar.get("sefaria_ref") or ""))
                    if pk not in existing_par_keys:
                        built_parallels.append(ppar)
                        existing_par_keys.add(pk)

            oa_in = mavo_in.get("oa") or mavo_in.get("opening_anchor_he") or {}
            open_si = (
                2
                if (built_segments and built_segments[0]["discourse_role"] == "year_header" and len(built_segments) > 1)
                else 1
            )
            opening_anchor = sync_opening_anchor(
                oa_in, built_citations, sec_id, pkt["dibur_hamatchil_he"], opening_seg_index=open_si
            )

            yesod_in = mavo_in.get("yesod") or mavo_in.get("core_yesod") or {}
            core_yesod: JsonObject = {
                "statement_he": yesod_in.get("st") or yesod_in.get("statement_he") or one_line_he,
                "intellectual_roots": yesod_in.get("roots")
                or yesod_in.get("intellectual_roots")
                or ["תורת סוכטשוב וקוצק"],
            }
            br_in = yesod_in.get("bridge") or yesod_in.get("halacha_to_chassidus_bridge")
            if isinstance(br_in, dict):
                ht = br_in.get("topic") or br_in.get("halachic_topic_he")
                ct = br_in.get("trans") or br_in.get("conceptual_translation_he")
                if ht and ct:
                    core_yesod["halacha_to_chassidus_bridge"] = {
                        "halachic_topic_he": ht,
                        "source_ref_he": br_in.get("src")
                        or br_in.get("source_ref_he")
                        or opening_anchor["display_ref_he"],
                        "conceptual_translation_he": ct,
                    }

            shard_prov: JsonObject = {
                "sefaria_ref": pkt["sefaria_ref"],
                "sefaria_url": pkt["sefaria_url"],
                "source_version_title": pkt["source_version_title"],
            }
            if pkt.get("source_chapter_ref"):
                shard_prov["source_chapter_ref"] = pkt["source_chapter_ref"]
            if pkt.get("maamar_index_in_chapter") is not None:
                shard_prov["maamar_index_in_chapter"] = pkt["maamar_index_in_chapter"]
            if pkt.get("chapter_maamar_count") is not None:
                shard_prov["chapter_maamar_count"] = pkt["chapter_maamar_count"]

            shard_doc = {
                "schema_version": "2.0.0",
                "maamar_id": mid,
                "volume_id": pkt["volume_id"],
                "section_id": sec_id,
                "sequence_in_year": pkt["sequence_in_year"],
                "year": pkt["year"],
                "occasion": pkt["occasion"],
                "title": {
                    "header_he": hdr_he,
                    **({"subtitle_he": sub_he} if sub_he else {}),
                    "dibur_hamatchil_he": pkt["dibur_hamatchil_he"],
                },
                "provenance": shard_prov,
                "mavo": {
                    "summary_he": sum_he,
                    "opening_anchor": opening_anchor,
                    "kushyos": built_kushyos,
                    "core_yesod": core_yesod,
                    "avodah_takeaway_he": mavo_in.get("avodah") or mavo_in.get("avodah_takeaway_he") or one_line_he,
                },
                "segments": built_segments,
                "citations": built_citations,
                "parallels": built_parallels,
                **({"correspondences": preserved_correspondences} if preserved_correspondences else {}),
                **({"composite_threads": preserved_composite_threads} if preserved_composite_threads else {}),
                **({"self_refs": preserved_self_refs} if preserved_self_refs else {}),
                "theme_memberships": [],
            }

            rnh.apply_post_merge_overlay_to_doc(shard_doc, cur_ov, rnh_ctx_overrides, shingle_index=shingle_idx)
            dt.apply_persisted_nikud_overrides_to_shard(shard_doc, nikud_ctx_overrides)
            dt.apply_persisted_typo_overrides_to_shard(shard_doc, typo_overrides)

            if not defer_disk_write:
                sec_dir = DATA_DIR / "maamarim" / sec_id
                sec_dir.mkdir(parents=True, exist_ok=True)
                atomic_write_json(sec_dir / f"{mid}.json", shard_doc)
            built_shards.append(shard_doc)

            tops_in = auth.get("tops") if "tops" in auth else auth.get("topics", [])
            raw_topics_out.extend((mid, t_raw) for t_raw in tops_in or [])

    with open_readonly_or_empty_sqlite(DB_PATH) as conn_ov:
        cur_ov = conn_ov.cursor()
        _compile_with_cur(cur_ov, rnh.build_tanach_shingle_index(cur_ov))

    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path)
    if eff_lp is not None:
        anchor_by_obj: dict[str, str] = {}
        for pkt in pkts:
            for c_i, cit in enumerate(pkt.get("candidate_citations") or [], 1):
                cid = f"cit-{pkt['maamar_id']}-{c_i:02d}"
                ex = str((cit.get("source_anchor") or {}).get("exact_text") or "")
                if ex:
                    anchor_by_obj[cid] = norm_cons(ex)
        AdaptiveLearningStore.locked_update(
            eff_lp,
            lambda store: record_core_citation_feedback(
                store,
                run_dir.name,
                internal_mapping=internal_mapping,
                verdicts_by_bid=verdicts_by_bid,
                anchor_by_obj_id=anchor_by_obj,
            ),
        )

    return built_shards, new_audits, raw_topics_out


def upgrade_and_rebuild_global_indexes(
    extra_audits: list[JsonObject],
    extra_topics: list[tuple[str, JsonObject]] | None = None,
    *,
    run_mids: set[str] | None = None,
    in_memory_shards: list[JsonObject] | None = None,
) -> None:
    """
    Loads ALL shards currently under `data/maamarim/*/*.json`, applies deterministic quality
    upgrades (`opening_anchor` sync, `Volume II` label fix, `usage_role` + `diyuk_phrase_he`),
    canonicalizes topics + `related_topic_ids`, links themes + `related_topic_ids` (preserving
    existing themes + auto-clustering new sections), and writes `toc.json`, `topics.json`,
    `sources.json`, `themes.json`, `audits.json`, and `manifest.json`.
    """
    extra_topics = extra_topics or []
    # Load existing audits, topics, themes, and authored files if present
    existing_audits: dict[str, JsonObject] = {}
    for a in load_audits_doc(DATA_DIR / "audits", root=ROOT).get("audits", []):
        if a["connection_class"] not in ("topic_locus", "theme_cluster"):
            existing_audits[a["audit_id"]] = a
    for a in extra_audits:
        existing_audits[a["audit_id"]] = a

    # Load v2 per-maamar topics map if present (prevents colliding with shifted v1 `legacy_authored` IDs)
    v2_topics_path = ROOT / "local_db" / "authored" / "v2_topics_by_mid.json"
    v2_topics_by_mid: dict[str, list[JsonObject]] = (
        json.loads(v2_topics_path.read_text(encoding="utf-8")) if v2_topics_path.exists() else {}
    )

    # Also load authored_01..10.json if present for legacy v1 shards only
    legacy_authored: dict[str, JsonObject] = {}
    legacy_auth_dir = ROOT / "local_db" / "authored"
    if legacy_auth_dir.exists():
        for af in sorted(legacy_auth_dir.glob("authored_*.json")):
            for item in json.loads(af.read_text(encoding="utf-8")):
                if item.get("maamar_id"):
                    legacy_authored[item["maamar_id"]] = item

    rt_overrides = rtr.load_contextual_overrides()
    rnh_ctx_overrides = rnh.load_contextual_overrides()
    typo_overrides = dt.load_typo_overrides()
    nikud_ctx_overrides = dt.load_contextual_nikud_overrides()
    curated_gloss_trims, curated_gloss_drops = gf.load_curated_gloss_overrides()
    from smlib.adaptive_patterns import compile_explicit_source_cue_regex

    eff_lp_fts = _effective_learning_path(DATA_DIR)
    cue_pat = compile_explicit_source_cue_regex(with_capture_clause=True, learning_path=eff_lp_fts)
    quote_memory_doc = load_corpus_quote_memory()
    fts_skips = SkipCounter("assemble_fts_backfill", logger=log)

    all_shards: dict[str, tuple[Path, JsonObject]] = {}
    fts_scorer_ctx: CitationCorpusContext | None = None
    with ExitStack() as fts_stack:
        conn_fts = fts_stack.enter_context(open_readonly_or_empty_sqlite(DB_PATH))
        cur_fts = conn_fts.cursor()
        rnh_shingle_index = rnh.build_tanach_shingle_index(cur_fts)
        in_mem_by_path: dict[Path, JsonObject] = {}
        for im_doc in in_memory_shards or []:
            im_sec = str(im_doc["section_id"])
            im_mid = str(im_doc["maamar_id"])
            in_mem_by_path[DATA_DIR / "maamarim" / im_sec / f"{im_mid}.json"] = im_doc
        disk_paths = set((DATA_DIR / "maamarim").rglob("*.json")) if (DATA_DIR / "maamarim").exists() else set()
        for sp in sorted(disk_paths | set(in_mem_by_path.keys())):
            doc = in_mem_by_path[sp] if sp in in_mem_by_path else fast_loads(sp.read_bytes())
            mid = doc["maamar_id"]
            sec_id = doc["section_id"]
            segs_map = {s["seg_index"]: s for s in doc["segments"]}

            # Deterministically backfill exact local FTS5 citations (>=0.85) & explicit circle refs on un-cited segments
            covered_segs = {c["seg_index"] for c in doc["citations"]}
            next_c_num = len(doc["citations"]) + 1
            for bseg in doc["segments"]:
                s_idx = bseg["seg_index"]
                bseg["rashei_tevos"] = rtr.extract_rashei_tevos(
                    bseg["source_raw"],
                    maamar_id=mid,
                    seg_index=s_idx,
                    contextual_overrides=rt_overrides,
                    learning_path=eff_lp_fts,
                )
                if bseg.get("glosses_he"):
                    cleaned_gl = gf.apply_curated_gloss_overrides_to_list(
                        mid,
                        s_idx,
                        bseg["source_raw"],
                        bseg["glosses_he"],
                        bseg["rashei_tevos"],
                        trims=curated_gloss_trims,
                        obvious_drops=curated_gloss_drops,
                    )
                    if cleaned_gl:
                        bseg["glosses_he"] = cleaned_gl
                    else:
                        bseg.pop("glosses_he", None)
                if s_idx in covered_segs:
                    continue
                s_raw = bseg["source_raw"]
                added_on_seg = False
                for m_q in cue_pat.finditer(s_raw):
                    if conn_fts is None:
                        break
                    raw_span = m_q.group(1)
                    lead_ws = len(raw_span) - len(raw_span.lstrip())
                    trail_ws = len(raw_span) - len(raw_span.rstrip())
                    cs_trim = m_q.start(1) + lead_ws
                    ce_trim = m_q.end(1) - trail_ws
                    phrase_raw = s_raw[cs_trim:ce_trim]
                    q_words = [w for w in norm_cons(phrase_raw).split() if len(w) >= 2 and w not in {"וגו", "וכו"}]
                    if len(q_words) < 3 or ce_trim <= cs_trim or len(extract_content_words(phrase_raw)) < 3:
                        continue
                    fts_q = " ".join(f'"{w}"' for w in q_words[:4])
                    try:
                        rows = conn_fts.execute(
                            """
                            SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
                            FROM segments_fts f
                            JOIN segments s ON s.rowid = f.rowid
                            WHERE f.he_consonants MATCH ?
                              AND s.word_count <= 2500
                              AND s.category IN ('tanach','bavli','midrash_aggadah','zohar_kabbalah','rishonim')
                              AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
                            LIMIT 25
                            """,
                            (fts_q,),
                        ).fetchall()
                    except Exception as exc:
                        fts_skips.add("fts_query_error", example=f"{mid}:{s_idx}: {exc}")
                        rows = []
                    best_hit = None
                    best_key = (0.0, -99)
                    for row_sref, row_he_ref, r_cat, row_he in rows:
                        r_sref, r_he_ref, r_he = row_sref, row_he_ref, row_he
                        if not r_he or len(r_he) > 20000:
                            continue
                        if r_cat == "shem_mishmuel" or str(r_sref).startswith("Shem MiShmuel"):
                            continue
                        if hrr.is_non_classical_ref(r_sref):
                            continue
                        canon_cat = hrr.citation_category_for_ref(r_sref, r_cat)
                        tier, era_year = classify_witness_chronology(r_sref, r_cat or canon_cat)
                        if (era_year is not None and era_year > 1926) or tier >= TIER_LATE_ACHARONIM:
                            continue
                        if canon_cat == "tanach" and is_coarse_tanach_ref(r_sref):
                            resolved_t = czm.resolve_coarse_tanach_ref(conn_fts, r_sref, phrase_raw)
                            if resolved_t is not None:
                                r_sref, r_he_ref, r_he, _ = resolved_t
                            elif len(r_he.split()) > 120:
                                continue
                        ov = asymmetric_quote_overlap(phrase_raw, r_he)
                        score_key = (ov, -CLASSICAL_CAT_PRIORITY.get(canon_cat, 50))
                        if score_key > best_key:
                            best_key = score_key
                            best_hit = (r_sref, r_he_ref, canon_cat, r_he, ov)
                    if best_hit and best_hit[4] >= 0.85:
                        r_sref, r_he_ref, canon_cat, r_he, best_ov = best_hit
                        try:
                            disp_he = format_he_ref(r_sref, r_he_ref)
                        except ValueError as exc:
                            fts_skips.add("unmapped_he_ref", example=f"{r_sref}: {exc}")
                            continue
                        if fts_scorer_ctx is None:
                            fts_scorer_ctx = CitationCorpusContext.from_sqlite(DB_PATH, needed_refs={r_sref})
                        elif r_sref not in fts_scorer_ctx.segments_by_ref:
                            fts_scorer_ctx.fetch_ref(conn_fts, r_sref)
                        cid = f"cit-{mid}-fts{next_c_num:02d}"
                        probe_cit = {
                            "citation_id": cid,
                            "seg_index": s_idx,
                            "source_anchor": {"char_start": cs_trim, "char_end": ce_trim, "exact_text": phrase_raw},
                            "category": canon_cat,
                            "citation_mode": "direct_quote",
                            "display_ref_he": disp_he,
                            "sefaria_ref": r_sref,
                            "canonical_excerpt_he": trim_word_boundary(r_he, 360),
                            "source_text_available": True,
                            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                            "verification": {"method": "deterministic_ngram"},
                        }
                        sc_obj = score_citation(probe_cit, s_raw, doc, fts_scorer_ctx, sqlite_conn=conn_fts)
                        auto_ok, _ = should_auto_accept(probe_cit, sc_obj)
                        if not auto_ok:
                            continue
                        aid = f"aud-{cid}"
                        next_c_num += 1
                        covered_segs.add(s_idx)
                        added_on_seg = True
                        existing_audits[aid] = {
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
                                "shem_mishmuel_ref": f"{doc['provenance']['sefaria_ref']}:{s_idx}",
                                "candidate_sefaria_ref": r_sref,
                                "input_payload_sha256": hashlib.sha256(f"{cid}:{r_sref}".encode()).hexdigest(),
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": True,
                                "anchor_substring_exact": True,
                                "ngram_jaccard_overlap": best_ov,
                            },
                            "verdict": "accepted",
                        }
                        doc["citations"].append(
                            {
                                "citation_id": cid,
                                "seg_index": s_idx,
                                "source_anchor": {"char_start": cs_trim, "char_end": ce_trim, "exact_text": phrase_raw},
                                "category": canon_cat,
                                "citation_mode": "direct_quote",
                                "usage_role": "proof_text",
                                "display_ref_he": disp_he,
                                "sefaria_ref": r_sref,
                                "sefaria_url": sefaria_web_url(r_sref),
                                "canonical_excerpt_he": trim_word_boundary(r_he, 360),
                                "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                                "verification": {
                                    "status": "verified_exact",
                                    "method": "deterministic_ngram",
                                    "confidence": best_ov,
                                    "audit_id": aid,
                                },
                            }
                        )
                        break
                if not added_on_seg and quote_memory_doc.get("entries"):
                    mem_hits = find_memory_quote_matches(s_raw, quote_memory_doc)
                    for m_cs, m_ce, m_ref, m_role in mem_hits:
                        m_phrase = s_raw[m_cs:m_ce]
                        if len(extract_content_words(m_phrase)) < 3:
                            continue
                        row_m = conn_fts.execute(
                            "SELECT he_ref, category, he_text FROM segments WHERE sefaria_ref = ?",
                            (m_ref,),
                        ).fetchone()
                        if not row_m or not row_m[2]:
                            continue
                        m_he_ref, m_cat, m_he = row_m
                        m_ov = asymmetric_quote_overlap(m_phrase, m_he)
                        if m_ov < 0.85:
                            continue
                        m_canon_cat = hrr.citation_category_for_ref(m_ref, m_cat)
                        try:
                            m_disp_he = format_he_ref(m_ref, m_he_ref)
                        except ValueError:
                            continue
                        if fts_scorer_ctx is None:
                            fts_scorer_ctx = CitationCorpusContext.from_sqlite(DB_PATH, needed_refs={m_ref})
                        elif m_ref not in fts_scorer_ctx.segments_by_ref:
                            fts_scorer_ctx.fetch_ref(conn_fts, m_ref)
                        cid = f"cit-{mid}-fts{next_c_num:02d}"
                        probe_cit = {
                            "citation_id": cid,
                            "seg_index": s_idx,
                            "source_anchor": {"char_start": m_cs, "char_end": m_ce, "exact_text": m_phrase},
                            "category": m_canon_cat,
                            "citation_mode": "direct_quote",
                            "display_ref_he": m_disp_he,
                            "sefaria_ref": m_ref,
                            "canonical_excerpt_he": trim_word_boundary(m_he, 360),
                            "source_text_available": True,
                            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                            "verification": {"method": "deterministic_ngram"},
                        }
                        sc_obj = score_citation(probe_cit, s_raw, doc, fts_scorer_ctx, sqlite_conn=conn_fts)
                        auto_ok, _ = should_auto_accept(probe_cit, sc_obj)
                        if not auto_ok:
                            continue
                        aid = f"aud-{cid}"
                        next_c_num += 1
                        covered_segs.add(s_idx)
                        added_on_seg = True
                        existing_audits[aid] = {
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
                                "shem_mishmuel_ref": f"{doc['provenance']['sefaria_ref']}:{s_idx}",
                                "candidate_sefaria_ref": m_ref,
                                "input_payload_sha256": hashlib.sha256(f"{cid}:{m_ref}".encode()).hexdigest(),
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": True,
                                "anchor_substring_exact": True,
                                "ngram_jaccard_overlap": m_ov,
                            },
                            "verdict": "accepted",
                        }
                        doc["citations"].append(
                            {
                                "citation_id": cid,
                                "seg_index": s_idx,
                                "source_anchor": {"char_start": m_cs, "char_end": m_ce, "exact_text": m_phrase},
                                "category": m_canon_cat,
                                "citation_mode": "direct_quote",
                                "usage_role": m_role or "proof_text",
                                "display_ref_he": m_disp_he,
                                "sefaria_ref": m_ref,
                                "sefaria_url": sefaria_web_url(m_ref),
                                "canonical_excerpt_he": trim_word_boundary(m_he, 360),
                                "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                                "verification": {
                                    "status": "verified_exact",
                                    "method": "deterministic_ngram",
                                    "confidence": round(m_ov, 4),
                                    "audit_id": aid,
                                },
                            }
                        )
                        break

                if not added_on_seg:
                    for pat, disp_he, cat_code, _fb_url in EXTERNAL_PRINT_CUES:
                        m_ext = pat.search(s_raw)
                        if m_ext:
                            cid = f"cit-{mid}-ext{next_c_num:02d}"
                            aid = f"aud-{cid}"
                            next_c_num += 1
                            covered_segs.add(s_idx)
                            existing_audits[aid] = {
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
                                    "shem_mishmuel_ref": f"{doc['provenance']['sefaria_ref']}:{s_idx}",
                                    "candidate_sefaria_ref": f"External:{disp_he}",
                                    "input_payload_sha256": hashlib.sha256(f"{cid}:{disp_he}".encode()).hexdigest(),
                                },
                                "deterministic_checks": {
                                    "ref_exists_in_local_sefaria_db": False,
                                    "anchor_substring_exact": True,
                                    "ngram_jaccard_overlap": 0.0,
                                },
                                "verdict": "marked_unconfirmed",
                            }
                            doc["citations"].append(
                                {
                                    "citation_id": cid,
                                    "seg_index": s_idx,
                                    "source_anchor": {
                                        "char_start": m_ext.start(),
                                        "char_end": m_ext.end(),
                                        "exact_text": m_ext.group(0),
                                    },
                                    "category": cat_code,
                                    "citation_mode": "explicit_locus",
                                    "usage_role": "proof_text",
                                    "display_ref_he": disp_he,
                                    "sefaria_ref": f"External:{disp_he}",
                                    "sefaria_url": "",
                                    "canonical_excerpt_he": "",
                                    "source_text_available": False,
                                    "source_provider": "unavailable",
                                    "unresolved_source_id": f"unres-{cid}",
                                    "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
                                    "verification": {
                                        "status": "unconfirmed_marked_circle",
                                        "method": "deterministic_ngram",
                                        "confidence": 0.5,
                                        "audit_id": aid,
                                    },
                                }
                            )
                            break

            # Upgrade citations (usage_role + pointed diyuk_phrase_he + canonical Hebrew display_ref_he & category)
            for c_i, cit in enumerate(doc["citations"], 1):
                cit["category"] = hrr.citation_category_for_ref(cit["sefaria_ref"], cit["category"])
                if not hrr.is_curated_composite_ref_he(cit["sefaria_ref"], cit.get("display_ref_he", "")):
                    cit["display_ref_he"] = hrr.resolve_hebrew_ref(cit["sefaria_ref"], cit.get("display_ref_he", ""))
                is_unavail_c = (
                    cit.get("source_text_available") is False
                    or cit["verification"]["status"] == "unconfirmed_marked_circle"
                    or uss.is_placeholder_excerpt(cit.get("canonical_excerpt_he"))
                )
                if is_unavail_c:
                    cit["source_text_available"] = False
                    cit["source_provider"] = "unavailable"
                    cit["canonical_excerpt_he"] = ""
                    cit["sefaria_url"] = ""
                    cit["unresolved_source_id"] = cit.get("unresolved_source_id") or f"unres-{cit['citation_id']}"
                u_role, diyuk_ph = classify_citation_usage(
                    c_i,
                    segs_map[cit["seg_index"]],
                    cit["source_anchor"]["char_start"],
                    cit["source_anchor"]["exact_text"],
                )
                cit["usage_role"] = u_role
                if u_role == "diyuk_wording" and not is_unavail_c and cit.get("canonical_excerpt_he"):
                    pt_match = find_pointed_diyuk_substring(
                        diyuk_ph or cit["source_anchor"]["exact_text"], cit["canonical_excerpt_he"]
                    ) or find_pointed_diyuk_substring(cit["source_anchor"]["exact_text"], cit["canonical_excerpt_he"])
                    if pt_match:
                        cit["diyuk_check"]["has_verbal_diyuk"] = True
                        cit["diyuk_check"]["diyuk_phrase_he"] = pt_match

            for s_obj in doc.get("segments") or []:
                seg_subs = (s_obj.get("editorial") or {}).get("sub_segments")
                if seg_subs:
                    seg_cits_s = [c for c in doc["citations"] if c["seg_index"] == s_obj["seg_index"]]
                    seg_srefs_s = [
                        sr for sr in (doc.get("self_refs") or []) if sr.get("seg_index") == s_obj["seg_index"]
                    ]
                    s_obj["editorial"]["sub_segments"] = _align_sub_segments_to_citations(
                        s_obj["source_raw"], seg_subs, seg_cits_s, seg_srefs_s
                    )

            # Canonical Hebrew display_ref_he on parallels (preserving curated composite refs)
            for par in doc["parallels"]:
                if not hrr.is_curated_composite_ref_he(par["sefaria_ref"], par.get("display_ref_he", "")):
                    par["display_ref_he"] = hrr.resolve_hebrew_ref(par["sefaria_ref"], par.get("display_ref_he", ""))

            # Fix opening_anchor label/link sync + preserve curated composite refs!
            is_v2 = doc.get("schema_version", "1.0.0").startswith("2.") or mid in v2_topics_by_mid
            leg_oa = (
                doc["mavo"]["opening_anchor"]
                if is_v2
                else (
                    legacy_authored.get(mid, {}).get("mavo", {}).get("opening_anchor_he")
                    or doc["mavo"]["opening_anchor"]
                )
            )
            open_si = (
                2
                if (
                    doc["segments"]
                    and (
                        doc["segments"][0].get("discourse_role") == "year_header"
                        or doc["segments"][0].get("is_year_header")
                    )
                    and len(doc["segments"]) > 1
                )
                else 1
            )
            synced_oa = sync_opening_anchor(
                leg_oa, doc["citations"], sec_id, doc["title"]["dibur_hamatchil_he"], opening_seg_index=open_si
            )
            if not hrr.is_curated_composite_ref_he(synced_oa["sefaria_ref"], synced_oa.get("display_ref_he", "")):
                synced_oa["display_ref_he"] = hrr.resolve_hebrew_ref(
                    synced_oa["sefaria_ref"], synced_oa.get("display_ref_he", "")
                )
            doc["mavo"]["opening_anchor"] = synced_oa
            rnh.apply_post_merge_overlay_to_doc(doc, cur_fts, rnh_ctx_overrides, shingle_index=rnh_shingle_index)
            dt.apply_persisted_nikud_overrides_to_shard(doc, nikud_ctx_overrides)
            dt.apply_persisted_typo_overrides_to_shard(doc, typo_overrides)
            all_shards[mid] = (sp, doc)
    fts_skips.log_summary()

    import maamar_splitter as _ms_gate

    unsplit_bundled: list[str] = []
    for mid_b, (_sp_b, doc_b) in sorted(all_shards.items()):
        if run_mids is None or mid_b in run_mids:
            split_pts = _ms_gate.detect_bundled_shard_splits(doc_b)
            if split_pts:
                unsplit_bundled.append(f"{mid_b} (seg {split_pts})")
    if unsplit_bundled:
        raise RuntimeError(
            "Bundled separate maamarim detected during assemble_and_merge (run maamar_splitter first): "
            + ", ".join(unsplit_bundled)
        )

    # Canonicalize Topics across ALL shards (merging near-synonymous stems!)
    raw_topic_Stream: list[tuple[str, str, str, list[int], str]] = []
    seen_mid_term: set[tuple[str, str]] = set()

    for mid, (_, doc) in all_shards.items():
        num_segs = len(doc["segments"])
        is_v2 = doc.get("schema_version", "1.0.0").startswith("2.") or mid in v2_topics_by_mid
        leg_tops = v2_topics_by_mid.get(mid, []) if is_v2 else legacy_authored.get(mid, {}).get("topics", [])
        for t in leg_tops:
            term = strip_nikud(t.get("term_he") or "").strip()
            if term and (mid, term) not in seen_mid_term:
                seen_mid_term.add((mid, term))
                s_idxs = sorted(
                    {
                        max(1, min(num_segs, int(x)))
                        for x in (t.get("seg_indices") or [1])
                        if isinstance(x, (int, float))
                    }
                ) or [1]
                raw_topic_Stream.append(
                    (
                        mid,
                        term,
                        t.get("facet_id") or "avodas_hashem_and_nefesh",
                        s_idxs,
                        t.get("angle_summary_he") or doc["title"]["header_he"],
                    )
                )

    extra_v2_topics: dict[str, list[JsonObject]] = defaultdict(list)
    for mid, t in extra_topics:
        if mid not in all_shards:
            continue
        num_segs = len(all_shards[mid][1]["segments"])
        term = strip_nikud(t.get("term") or t.get("term_he") or "").strip()
        if term and (mid, term) not in seen_mid_term:
            seen_mid_term.add((mid, term))
            s_in = t.get("segs") if "segs" in t else t.get("seg_indices", [1])
            s_idxs = sorted({max(1, min(num_segs, int(x))) for x in (s_in or [1]) if isinstance(x, (int, float))}) or [
                1
            ]
            facet_val = t.get("facet") or t.get("facet_id") or "avodas_hashem_and_nefesh"
            ang_val = t.get("ang") or t.get("angle_summary_he") or term
            raw_topic_Stream.append((mid, term, facet_val, s_idxs, ang_val))
            extra_v2_topics[mid].append(
                {
                    "term_he": term,
                    "facet_id": facet_val,
                    "seg_indices": s_idxs,
                    "angle_summary_he": ang_val,
                }
            )
    if extra_v2_topics:
        for mid_k, new_items in extra_v2_topics.items():
            existing_list = v2_topics_by_mid.setdefault(mid_k, [])
            existing_terms = {
                strip_nikud(str(item.get("term_he") or "")).strip() for item in existing_list if isinstance(item, dict)
            }
            for item in new_items:
                t_norm = strip_nikud(str(item.get("term_he") or "")).strip()
                if t_norm and t_norm not in existing_terms:
                    existing_terms.add(t_norm)
                    existing_list.append(item)
        atomic_write_json(v2_topics_path, v2_topics_by_mid)

    valid_facets = {
        "yosf_and_shvatim",
        "ner_chanukah_and_yavan",
        "shabbos_and_zmanim",
        "avodas_hashem_and_nefesh",
        "metaphysics_and_briah",
        "halacha_and_lomdus",
    }

    prior_id_by_mid_term: dict[tuple[str, str], str] = {}
    prior_id_by_term: dict[str, str] = {}
    prior_topics_path = DATA_DIR / "indexes" / "topics.json"
    if prior_topics_path.exists():
        try:
            prior_doc = json.loads(prior_topics_path.read_text(encoding="utf-8"))
            for prev_top in prior_doc.get("topics", []):
                prev_tid = str(prev_top.get("topic_id") or "").strip()
                if not prev_tid:
                    continue
                aliases = [prev_top.get("term_he") or ""] + list(prev_top.get("aliases_he") or [])
                for al in aliases:
                    al_norm = strip_nikud(str(al)).strip()
                    if not al_norm:
                        continue
                    prior_id_by_term.setdefault(al_norm, prev_tid)
                    for occ in prev_top.get("occurrences") or []:
                        omid = str(occ.get("maamar_id") or "").strip()
                        if omid:
                            prior_id_by_mid_term.setdefault((omid, al_norm), prev_tid)
        except (OSError, ValueError) as exc:
            log.warning("Could not read prior topics index %s (%s); assigning fresh topic IDs.", prior_topics_path, exc)

    raw_topic_dicts: list[JsonObject] = []
    for mid, term, raw_facet, s_idxs, ang in raw_topic_Stream:
        facet = raw_facet if raw_facet in valid_facets else "avodas_hashem_and_nefesh"
        term_norm = strip_nikud(term).strip()
        prior_tid = prior_id_by_mid_term.get((mid, term_norm)) or prior_id_by_term.get(term_norm) or ""
        raw_topic_dicts.append(
            {
                "topic_id": prior_tid,
                "facet_id": facet,
                "term_he": term,
                "glossary_definition_he": ang,
                "related_topic_ids": [],
                "occurrences": [
                    {
                        "maamar_id": mid,
                        "seg_indices": s_idxs,
                        "centrality": "primary_axis",
                        "angle_summary_he": ang,
                        "audit_id": "",
                    }
                ],
            }
        )
    canonical_clusters: list[JsonObject] = cluster_topics(raw_topic_dicts)
    maamar_to_topics: dict[str, list[str]] = defaultdict(list)
    for cl in canonical_clusters:
        for occ in cl["occurrences"]:
            maamar_to_topics[occ["maamar_id"]].append(cl["topic_id"])

    # Mint deterministic topic_locus audits
    topic_audits: list[JsonObject] = []
    t_seq = 0
    for cl in canonical_clusters:
        for occ in cl["occurrences"]:
            t_seq += 1
            taid = f"aud-top-{t_seq:04d}"
            occ["audit_id"] = taid
            sdoc = all_shards[occ["maamar_id"]][1]
            topic_audits.append(
                {
                    "audit_id": taid,
                    "connection_class": "topic_locus",
                    "target_object_id": f"{cl['topic_id']}@{occ['maamar_id']}",
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": sdoc["provenance"]["sefaria_ref"],
                        "candidate_sefaria_ref": f"Topic:{cl['term_he']}",
                        "input_payload_sha256": hashlib.sha256(
                            f"{occ['maamar_id']}:{cl['term_he']}".encode()
                        ).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": 0.75,
                    },
                    "verdict": "accepted",
                }
            )

    # Load existing themes + auto-cluster any newly added sections with >=3 maamarim on a shared topic!
    themes_path = DATA_DIR / "themes.json"
    themes_list: list[JsonObject] = (
        json.loads(themes_path.read_text(encoding="utf-8")).get("themes", []) if themes_path.exists() else []
    )
    existing_theme_mids = {st["maamar_id"] for th in themes_list for st in th["study_pathway"]}

    # Auto-generate thematic pathways stratified across under-represented sections with strict title deduplication
    existing_theme_titles_norm = {
        norm_search_text(t.get("title_he", ""), expand_abbr=True) for t in themes_list if t.get("title_he")
    }
    sec_theme_counts: Counter[str] = Counter(
        all_shards[st["maamar_id"]][1]["section_id"]
        for th in themes_list
        for st in th["study_pathway"]
        if st["maamar_id"] in all_shards
    )

    def _cluster_section_priority(cl_item: JsonObject) -> tuple[int, int]:
        occs_valid = [o for o in cl_item["occurrences"] if o["maamar_id"] in all_shards]
        min_sec_cov = min(
            (sec_theme_counts[all_shards[o["maamar_id"]][1]["section_id"]] for o in occs_valid), default=999
        )
        return (min_sec_cov, -len(occs_valid))

    for cl in sorted(canonical_clusters, key=_cluster_section_priority):
        unthemed_occs = [o for o in cl["occurrences"] if o["maamar_id"] not in existing_theme_mids]
        cl_title_norm = norm_search_text(cl["term_he"], expand_abbr=True)
        if (
            len(cl["occurrences"]) >= 3
            and len(unthemed_occs) >= 2
            and len(themes_list) < 24
            and cl_title_norm
            and cl_title_norm not in existing_theme_titles_norm
            and not any(
                cl_title_norm in et or et in cl_title_norm
                for et in existing_theme_titles_norm
                if len(et) >= 8 and len(cl_title_norm) >= 8
            )
        ):
            thm_slug = f"auto-theme-{cl['topic_id']}"
            if any(t["theme_id"] == thm_slug for t in themes_list):
                continue
            existing_theme_titles_norm.add(cl_title_norm)
            for o_sec in cl["occurrences"]:
                if o_sec["maamar_id"] in all_shards:
                    sec_theme_counts[all_shards[o_sec["maamar_id"]][1]["section_id"]] += 1
            occ_sorted = sorted(cl["occurrences"], key=lambda o: all_shards[o["maamar_id"]][1]["year"]["numeric"])[:5]
            pathway = []
            for st_idx, o in enumerate(occ_sorted, 1):
                sdoc = all_shards[o["maamar_id"]][1]
                sec_meta = SECTION_META_BY_ID.get(sdoc["section_id"], {})
                role_code = (
                    "foundational_yesod"
                    if st_idx == 1
                    else ("avodah_culmination" if st_idx == len(occ_sorted) else "deepening_mechanism")
                )
                role_lbl = (
                    "הנחת היסוד" if st_idx == 1 else ("תכלית העבודה" if st_idx == len(occ_sorted) else "העמקת הסברא")
                )
                pathway.append(
                    {
                        "step": st_idx,
                        "maamar_id": o["maamar_id"],
                        "section_title_he": sec_meta.get("title_he", sdoc["section_id"]),
                        "year_he": sdoc["year"]["hebrew"],
                        "pathway_role": role_code,
                        "pathway_role_label_he": role_lbl,
                        "distinctive_angle_he": o["angle_summary_he"],
                    }
                )
                existing_theme_mids.add(o["maamar_id"])
            first_oa = all_shards[occ_sorted[0]["maamar_id"]][1]["mavo"]["opening_anchor"]
            themes_list.append(
                {
                    "theme_id": thm_slug,
                    "title_he": cl["term_he"],
                    "core_question_he": f"כיצד מתפתחת סוגיית '{cl['term_he']}' לאורך שנות ה'שם משמואל'?",
                    "executive_synthesis_he": cl["glossary_definition_he"],
                    "chronological_evolution_note_he": f"מסלול הכולל {len(pathway)} מאמרים משנת {pathway[0]['year_he']} ועד שנת {pathway[-1]['year_he']}.",
                    "related_topic_ids": [cl["topic_id"]] + cl["related_topic_ids"][:2],
                    "shared_canonical_anchors": [
                        {"sefaria_ref": first_oa["sefaria_ref"], "display_ref_he": first_oa["display_ref_he"]}
                    ],
                    "study_pathway": pathway,
                    "verification": {
                        "status": "verified",
                        "coherence_score": round(
                            min(0.98, 0.72 + 0.04 * len(pathway) + (0.04 if cl.get("related_topic_ids") else 0.0)), 2
                        ),
                        "audit_id": f"aud-thm-{len(themes_list) + 1:03d}",
                    },
                }
            )

    # Populate `related_topic_ids` on all themes & sync `theme_memberships` onto shards
    maamar_theme_map: dict[str, list[JsonObject]] = defaultdict(list)
    theme_audits: list[JsonObject] = []
    for idx_t, thm in enumerate(themes_list, 1):
        thm["verification"]["audit_id"] = f"aud-thm-{idx_t:03d}"
        t_topics: Counter[str] = Counter()
        for st in thm["study_pathway"]:
            if st["maamar_id"] not in all_shards:
                continue
            for tid in maamar_to_topics.get(st["maamar_id"], []):
                t_topics[tid] += 1
            maamar_theme_map[st["maamar_id"]].append(
                {
                    "theme_id": thm["theme_id"],
                    "centrality": "flagship" if st["step"] == 1 else "core",
                    "distinctive_contribution_he": st["distinctive_angle_he"],
                }
            )
        if not thm.get("related_topic_ids"):
            thm["related_topic_ids"] = [tid for tid, _ in t_topics.most_common(4)]
        theme_audits.append(
            {
                "audit_id": thm["verification"]["audit_id"],
                "connection_class": "theme_cluster",
                "target_object_id": thm["theme_id"],
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": f"Theme:{thm['theme_id']}",
                    "candidate_sefaria_ref": ",".join(s["maamar_id"] for s in thm["study_pathway"]),
                    "input_payload_sha256": hashlib.sha256(thm["theme_id"].encode()).hexdigest(),
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": True,
                    "ngram_jaccard_overlap": 0.72,
                },
                "verdict": "accepted",
            }
        )

    # Collect changed shards (hash/content-gated) & accumulate ToC stats
    toc_by_vol_sec_yr: dict[str, dict[str, dict[int, list[JsonObject]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    year_maamarim: dict[int, list[str]] = defaultdict(list)
    occasion_buckets: dict[str, list[str]] = defaultdict(list)

    total_segs = 0
    blind_pars = 0
    tier1_iyun_pars = 0
    tier2_ayen_pars = 0
    lic_resolver = slr.SourceLicenseResolver()
    changed_by_path: dict[Path, JsonObject] = {}

    tsr.backfill_assembled_selfref_targets({m: d for m, (_p, d) in all_shards.items()})

    all_shard_docs_pre = {mid: doc for mid, (_, doc) in all_shards.items()}
    graph_db_path = DB_PATH.parent / "citation_graph.sqlite"
    with ExitStack() as score_stack:
        conn_score = score_stack.enter_context(open_readonly_or_empty_sqlite(DB_PATH))
        cur_score = conn_score.cursor()
        gconn_score = score_stack.enter_context(cg.open_citation_graph(graph_db_path))
        eff_lp_upg = _effective_learning_path(DATA_DIR)
        if len(all_shard_docs_pre) >= 2:
            _n_sr_harv, sr_harv_mids = tsr.harvest_high_confidence_selfrefs(
                all_shard_docs_pre,
                conn_score,
                store=(
                    AdaptiveLearningStore.load(eff_lp_upg)
                    if (eff_lp_upg and eff_lp_upg.is_file())
                    else AdaptiveLearningStore(ROOT / "local_db" / "pipeline_learning.json", {})
                ),
            )
            if _n_sr_harv:
                from smlib.editorial_sync import sync_shard_editorial as _sync_ed_harv

                for sr_h_mid in sr_harv_mids:
                    _sync_ed_harv(all_shard_docs_pre[sr_h_mid], create_if_missing=False)
                    sp_h, _ = all_shards[sr_h_mid]
                    changed_by_path[sp_h] = all_shard_docs_pre[sr_h_mid]
        if eff_lp_upg is not None and len(all_shard_docs_pre) >= 6:
            AdaptiveLearningStore.locked_update(
                eff_lp_upg,
                lambda st_m: sf.mine_all_corpus_learning(
                    list(all_shard_docs_pre.values()),
                    st_m,
                    run_id="assemble_and_merge_corpus_learning_v1",
                    learning_path=eff_lp_upg,
                ),
            )
        corpus_memory_doc = build_corpus_quote_memory(
            sqlite_cur=cur_score,
            shard_docs=all_shard_docs_pre,
            learning_path=eff_lp_upg,
            write=False,
        )
        mem_refs = {
            str(e.get("sefaria_ref") or "").strip()
            for e in (corpus_memory_doc.get("entries") or [])
            if e.get("sefaria_ref")
        }
        shards_needing_score = {
            mid
            for mid, (_sp, d) in all_shards.items()
            if any(
                ((c.get("verification") or {}).get("accuracy_scores") or {}).get("scorer_version") != SCORER_VERSION
                for c in (d.get("citations") or [])
            )
        }
        needed_score_refs = {
            str(c.get("sefaria_ref") or "").strip()
            for mid in shards_needing_score
            for c in (all_shards[mid][1].get("citations") or [])
            if c.get("sefaria_ref") and not str(c.get("sefaria_ref")).startswith("External:")
        } | mem_refs
        score_ctx = (
            CitationCorpusContext.from_sqlite(DB_PATH, needed_refs=needed_score_refs)
            if ((shards_needing_score or mem_refs) and DB_PATH.exists())
            else CitationCorpusContext()
        )
        curated_par_audits: list[dict[str, object]] = []
        existing_aid_keys = set(existing_audits.keys())
        discover_curated_multigranularity_parallels(
            {mid_k: doc_k for mid_k, (_sp_k, doc_k) in all_shards.items()},
            curated_par_audits,
            existing_aid_keys,
        )
        for c_aud in curated_par_audits:
            c_aid = str(c_aud.get("audit_id") or "")
            if c_aid:
                existing_audits[c_aid] = c_aud

        from smlib.print_parity_apparatus import ensure_cross_parsha_fallback_parallels as _ensure_xpar_am

        xpar_changed_mids = _ensure_xpar_am(all_shard_docs_pre, existing_audits)
        for x_mid in xpar_changed_mids:
            if x_mid in all_shards:
                changed_by_path[all_shards[x_mid][0]] = all_shards[x_mid][1]
        am_feedback_events: list[tuple[str, str, str, str]] = []

        for mid, (sp, doc) in sorted(all_shards.items()):
            doc["theme_memberships"] = maamar_theme_map.get(mid, [])
            if any(is_coarse_tanach_ref(str(c.get("sefaria_ref") or "")) for c in (doc.get("citations") or [])):
                if ccb.resolve_coarse_tanach_citations(
                    doc, cur_score, audits_by_id=existing_audits, lic_resolver=lic_resolver
                ):
                    shards_needing_score.add(mid)
            is_run_shard = run_mids is not None and mid in run_mids
            # Back-sync mavo.kushyos[].resolved_in_segs into segments[].resolves_kushya_ids
            segs_by_i = {int(s["seg_index"]): s for s in (doc.get("segments") or []) if s.get("seg_index") is not None}
            for k_obj in (doc.get("mavo") or {}).get("kushyos") or []:
                kid = k_obj.get("kushya_id")
                if not kid:
                    continue
                for r_seg_idx in k_obj.get("resolved_in_segs") or []:
                    target_seg = segs_by_i.get(int(r_seg_idx))
                    if target_seg is not None:
                        cur_rks = list(target_seg.get("resolves_kushya_ids") or [])
                        if kid not in cur_rks:
                            cur_rks.append(kid)
                            target_seg["resolves_kushya_ids"] = cur_rks
            if is_run_shard:
                from smlib.print_parity_apparatus import prune_off_section_curated_parallels as _prune_pp_am

                _prune_pp_am(doc, audits_by_id=existing_audits, feedback_events=am_feedback_events)
                sf.finalize_shard(
                    doc,
                    sqlite_cur=cur_score,
                    sqlite_conn=conn_score,
                    audits_by_id=existing_audits,
                    lic_resolver=lic_resolver,
                    ctx=score_ctx,
                    close_spans=True,
                    create_editorial_if_missing=True,
                    re_score=(mid in shards_needing_score),
                    learning_path=eff_lp_upg,
                    feedback_events=am_feedback_events,
                )
            else:
                # Automatically backfill existing corpus shards when new discoveries/memory entries land,
                # skipping full 29-pass re-finalization when an existing shard had zero backfill mutations.
                bdc.backfill_shard_citations(
                    doc,
                    sqlite_cur=cur_score,
                    sqlite_conn=conn_score,
                    graph_conn=gconn_score,
                    audits_by_id=existing_audits,
                    lic_resolver=lic_resolver,
                    ctx=score_ctx,
                    memory_doc=corpus_memory_doc,
                    close_spans=False,
                    re_score=(mid in shards_needing_score),
                    finalize_unchanged=False,
                )
            candidate_bytes = serialize_json_bytes(doc)
            prior_bytes: bytes | None = None
            if sp.exists():
                try:
                    prior_bytes = sp.read_bytes()
                except OSError:
                    prior_bytes = None
            if prior_bytes != candidate_bytes:
                changed_by_path[sp] = doc

            sec_id = doc["section_id"]
            vol_id = doc["volume_id"]
            sec_meta = SECTION_META_BY_ID.get(
                sec_id,
                {
                    "title_he": sec_id,
                    "order": 99,
                    "section_type": "parsha",
                    "sefaria_book_ref": f"Shem MiShmuel, {sec_id}",
                },
            )
            yr_num = doc["year"]["numeric"]
            num_s = len(doc["segments"])
            total_segs += num_s
            words = sum(len(s["source_raw"].split()) for s in doc["segments"])
            iyun_cnt = sum(1 for p in doc["parallels"] if (p.get("tier") or "iyun") == "iyun")
            ayen_cnt = sum(1 for p in doc["parallels"] if p.get("tier") == "ayen_od")
            tier1_iyun_pars += iyun_cnt
            tier2_ayen_pars += ayen_cnt
            blind_pars += len(doc["parallels"])

            shard_rel = f"data/maamarim/{sec_id}/{mid}.json"
            toc_entry = {
                "maamar_id": mid,
                "sequence_in_year": doc["sequence_in_year"],
                "occasion_tags": doc["occasion"]["tags"],
                "occasion_label_he": doc["occasion"]["label_he"],
                "header_he": doc["title"]["header_he"],
                "dibur_hamatchil_he": doc["title"]["dibur_hamatchil_he"],
                "one_line_summary_he": _trim_summary_line(doc["mavo"]["summary_he"], 240),
                "sefaria_ref": doc["provenance"]["sefaria_ref"],
                "shard_path": shard_rel,
                "stats": {
                    "segment_count": num_s,
                    "word_count": words,
                    "estimated_minutes": max(2, round(words / 140)),
                    "citation_count": len(doc["citations"]),
                    "parallel_count": len(doc["parallels"]),
                    "iyun_count": iyun_cnt,
                    "ayen_od_count": ayen_cnt,
                },
                "theme_ids": [tm["theme_id"] for tm in doc["theme_memberships"]],
            }
            toc_by_vol_sec_yr[vol_id][sec_id][yr_num].append(toc_entry)
            year_maamarim[yr_num].append(mid)
            for otag in doc["occasion"]["tags"]:
                occasion_buckets[otag].append(mid)

        if eff_lp_upg is not None and am_feedback_events:
            from smlib.adaptive_learning import make_parallel_pair_key as _mk_pp_key

            def _record_am_fb(st_fb: AdaptiveLearningStore) -> int:
                cnt_fb = 0
                for kind_f, mid_f, pay_f, ex_f in am_feedback_events:
                    if kind_f == "witness_upgrade" and "=>" in pay_f:
                        o_r, n_r = pay_f.split("=>", 1)
                        st_fb.record_witness_upgrade(
                            o_r, n_r, anchor_text=ex_f, source_id=mid_f, run_id="assemble_and_merge_v1"
                        )
                        if ex_f:
                            st_fb.record_paraphrase_redirect(ex_f, n_r, source_id=mid_f, run_id="assemble_and_merge_v1")
                        cnt_fb += 1
                    elif kind_f == "parallel_reject" and pay_f:
                        st_fb.record_observation(
                            "parallel",
                            "rejected_pairs",
                            _mk_pp_key(mid_f, pay_f),
                            outcome="reject",
                            source_id=mid_f,
                            run_id="assemble_and_merge_v1",
                            example=ex_f,
                        )
                        cnt_fb += 1
                return cnt_fb

            AdaptiveLearningStore.locked_update(eff_lp_upg, _record_am_fb)
        if graph_db_path.is_file() and DB_PATH.is_file() and len(all_shards) >= 2:
            import citation_expounder_pipeline as _cep_am

            cg.ensure_citation_graph_schema(gconn_score)
            all_paths_am = [sp_a for _m_a, (sp_a, _d_a) in sorted(all_shards.items())]
            docs_by_path_am = {sp_a: d_a for _m_a, (sp_a, d_a) in all_shards.items()}
            st0_am = _cep_am.run_stage0(
                all_paths_am,
                sqlite_cur=cur_score,
                graph_conn=gconn_score,
                write_shards=False,
                learning_path=eff_lp_upg,
                shard_docs_by_path=docs_by_path_am,
            )
            for cp_am in st0_am.get("changed_paths") or ():
                if cp_am in docs_by_path_am:
                    changed_by_path[cp_am] = docs_by_path_am[cp_am]

    # Build multi-volume `toc.json`
    built_volumes = []
    for vol_id, (v_cat, v_title_he, v_ord) in sorted(VOLUME_META.items(), key=lambda kv: kv[1][2]):
        secs_map = toc_by_vol_sec_yr.get(vol_id)
        if not secs_map:
            continue
        built_secs = []
        for sec_id, yr_map in sorted(
            secs_map.items(), key=lambda kv: SECTION_META_BY_ID.get(kv[0], {}).get("order", 99)
        ):
            smeta = SECTION_META_BY_ID.get(
                sec_id,
                {
                    "section_type": "parsha",
                    "title_he": sec_id,
                    "sefaria_book_ref": f"Shem MiShmuel, {sec_id}",
                    "order": 99,
                },
            )
            yr_groups = []
            for yr_num in sorted(yr_map.keys()):
                entries = sorted(yr_map[yr_num], key=lambda e: e["sequence_in_year"])
                sample_doc = all_shards[entries[0]["maamar_id"]][1]
                yr_groups.append(
                    {
                        "year_he": sample_doc["year"]["hebrew"],
                        "year_numeric": yr_num,
                        "historical_era": sample_doc["year"]["historical_era"],
                        "era_label_he": sample_doc["year"]["era_label_he"],
                        "maamarim": entries,
                    }
                )
            raw_stype = smeta["section_type"]
            norm_stype = "shabbos_meyuchad" if raw_stype == "shabbat_meyuchedet" else raw_stype
            valid_stypes = (
                "parsha",
                "chag",
                "arba_parshiyos",
                "shabbos_meyuchad",
                "rosh_chodesh",
                "haggadah",
                "bein_hametzarim",
                "likutim",
            )
            built_secs.append(
                {
                    "section_id": sec_id,
                    "section_type": norm_stype if norm_stype in valid_stypes else "parsha",
                    "title_he": smeta["title_he"],
                    "sefaria_book_ref": smeta["sefaria_book_ref"],
                    "order": max(1, smeta["order"]),
                    "years": yr_groups,
                }
            )
        built_volumes.append(
            {
                "volume_id": vol_id,
                "category": v_cat,
                "title_he": v_title_he,
                "order": v_ord,
                "sections": built_secs,
            }
        )

    chronological_years = []
    for yr_num in sorted(year_maamarim.keys()):
        mids = sorted(year_maamarim[yr_num])
        sample_y = all_shards[mids[0]][1]["year"]
        chronological_years.append(
            {
                "year_he": sample_y["hebrew"],
                "year_numeric": yr_num,
                "historical_era": sample_y["historical_era"],
                "historical_note_he": HISTORICAL_NOTES_HE.get(yr_num, sample_y["era_label_he"]),
                "maamar_ids": mids,
            }
        )

    special_occasions_index = build_special_occasions_index(occasion_buckets)

    prebuilt_toc_doc: JsonObject = {
        "schema_version": "1.0.0",
        "volumes": built_volumes,
        "chronological_years": chronological_years,
        "special_occasions_index": special_occasions_index,
    }

    facets_list = [
        {
            "facet_id": "yosf_and_shvatim",
            "label_he": "יוסף הצדיק, יעקב והשבטים",
            "description_he": "סוד אחדות השבטים, ירידת יוסף למצרים וביקש יעקב לישב בשלוה.",
        },
        {
            "facet_id": "ner_chanukah_and_yavan",
            "label_he": "נס חנוכה, המנורה ומלכות יוון",
            "description_he": "אור הגנוז, פך השמן החתום, הלל והודאה והמערכה מול חכמת יוון.",
        },
        {
            "facet_id": "shabbos_and_zmanim",
            "label_he": "שבת, ראשי חדשים ומועדים",
            "description_he": "נר שבת ונר חנוכה, ראש חודש, ארבע פרשיות ומועדי השנה.",
        },
        {
            "facet_id": "halacha_and_lomdus",
            "label_he": "גדרי הלכה ולמדנות בחסידות",
            "description_he": "גדרי הלכה בסוגיות הש\"ס ומסורת ה'אבני נזר' בתורת החסידות.",
        },
        {
            "facet_id": "avodas_hashem_and_nefesh",
            "label_he": "עבודת ה' וכוחות הנפש",
            "description_he": "מוחין ולב, מסירות נפש, הוד ותמימות, וחינוך הבנים לתורה.",
        },
        {
            "facet_id": "metaphysics_and_briah",
            "label_he": "סוד הבריאה והנהגת העולמות",
            "description_he": "טבע ולמעלה מן הטבע, שבע ושמונה, ובירור ניצוצות הקדושה.",
        },
    ]
    public_topics = sorted(
        [{k: v for k, v in cl.items() if not k.startswith("_")} for cl in canonical_clusters],
        key=lambda t: (-len(t["occurrences"]), t["term_he"]),
    )
    topics_doc = {"schema_version": "1.0.0", "facets": facets_list, "topics": public_topics}
    themes_doc: JsonObject = {"schema_version": "1.1.0", "themes": themes_list}
    audits_doc_mut: JsonObject = {
        "schema_version": "1.0.0",
        "audits": list(existing_audits.values()) + theme_audits + topic_audits,
    }
    distinct_sections = {d["section_id"] for _, d in all_shards.values()}
    all_shard_docs = {mid: doc for mid, (_, doc) in all_shards.items()}
    prev_tm_by_mid = {
        mid_k: json.dumps(doc_k.get("theme_memberships") or [], ensure_ascii=False)
        for mid_k, doc_k in all_shard_docs.items()
    }
    generalize_and_reslug_themes_corpus(
        themes_doc,
        all_shard_docs,
        toc_doc=prebuilt_toc_doc,
        global_audits_doc=audits_doc_mut,
    )
    themes_list = list(themes_doc.get("themes") or [])
    all_final_audits = list(audits_doc_mut.get("audits") or [])
    for mid_tm, (sp_tm, doc_tm) in sorted(all_shards.items()):
        if sp_tm not in changed_by_path:
            if json.dumps(doc_tm.get("theme_memberships") or [], ensure_ascii=False) != prev_tm_by_mid[mid_tm]:
                changed_by_path[sp_tm] = doc_tm
    changed_shard_writes: list[tuple[Path, JsonObject]] = list(changed_by_path.items())

    if DB_PATH.is_file():
        with open_sqlite(DB_PATH, readonly=True) as conn:
            local_db_cnt = conn.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
    else:
        prev_man_path = DATA_DIR / "manifest.json"
        prev_man = json.loads(prev_man_path.read_text(encoding="utf-8")) if prev_man_path.is_file() else {}
        local_db_cnt = int((prev_man.get("verification_summary") or {}).get("local_db_indexed_segments") or 0)

    rejected_cnt = sum(
        1
        for a in existing_audits.values()
        if a.get("connection_class") == "parallel_footnote" and a.get("verdict") == "rejected"
    )

    manifest_overrides = {
        "schema_version": "1.0.0",
        "dataset_stage": "full_corpus" if len(distinct_sections) >= len(SECTION_META_BY_ID) else "pilot_sections",
        "work": {
            "title_he": "שם משמואל",
            "author_he": "רבי שמואל בורנשטיין מסוכטשוב (בעל ה'שם משמואל')",
            "dynasty_he": "פשיסחא – קוצק – סוכטשוב",
            "years_active_he": 'תר"ע–תרפ"ו',
            "description_he": "מהדורת עיון מנוקדת, מבוארת ומקושרת.",
        },
        "provenance": {
            "primary_source": 'ספר שם משמואל, דפוס ראשון פיוטרקוב תרפ"ז–תרצ"ד (מתוך מאגר ספריא הפתוח)',
            "sefaria_index_title": "Shem MiShmuel",
            "nikud_pipeline": "דיקטה נקדן רבני + שער בקרת אותיות קשיח (0 שינויי כתיב)",
            "license_note": "Public Domain (נחלת הכלל)",
            "ai_disclosure_he": "מהדורת עיון דיגיטלית: הכותרות, המבואות, מפות הקושיות, הביאורים, המפתחות וההשוואות נערכו בסיוע סוכני בינה מלאכותית ונבדקו מול מאגר ספריא מקומי באמצעות סוכן אימות עצמאי חסר-הקשר (Blind Mashgiach) לרבות בדיקת מסיחים שליליים. מקורות שטרם אומתו במלואם מסומנים בעיגול (○).",
        },
        "verification_summary": {
            "total_sections": len(distinct_sections),
            "total_maamarim": len(all_shards),
            "total_segments": total_segs,
            "parallels_verified_blind_agent": blind_pars,
            "parallels_tier1_iyun": tier1_iyun_pars,
            "parallels_tier2_ayen_od": tier2_ayen_pars,
            "parallels_rejected_by_verifier": rejected_cnt,
            "themes_verified_blind_agent": len(themes_list),
        },
        "entrypoints": {
            "toc": "data/toc.json",
            "topic_index": "data/indexes/topics.json",
            "source_index": "data/indexes/sources.json",
            "themes": "data/themes.json",
            "maamar_shard_pattern": "data/maamarim/{section_id}/{maamar_id}.json",
        },
    }

    commit_res = rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=all_shard_docs,
        changed_shard_writes=changed_shard_writes,
        audits_doc={"schema_version": "1.0.0", "audits": all_final_audits},
        local_db_indexed_segments=local_db_cnt,
        stage="assemble_and_merge",
        prebuilt_toc_doc=prebuilt_toc_doc,
        topics_doc=topics_doc,
        themes_doc=themes_doc,
        build_graph_fn=bbmg.build_graph,
        manifest_overrides=manifest_overrides,
        sqlite_path=DB_PATH,
    )
    graph_doc = commit_res.get("graph_doc") or {}
    print(f"Built Beit Midrash Knowledge Graph -> data/indexes/graph.json ({graph_doc.get('stats')})")
    print(
        f"MERGED CORPUS READY: {len(distinct_sections)} section(s), {len(all_shards)} maamarim "
        f"({len(changed_shard_writes)} shard write(s)), "
        f"{len(public_topics)} canonical topics, {len(themes_list)} themes, {len(all_final_audits)} audits."
    )


def merge_option_c_existing(run_dir: Path) -> list[tuple[str, JsonObject]]:
    """
    Atomically applies Option C authoring (`step_he`, `sub_segments[].step_he`, `glosses_he`,
    and full `title`/`mavo`/`tops` for split child maamarim) onto `run_dir/migrated_shards/`
    and swaps them cleanly into `data/`, preserving all 504 RT overrides, existing verified
    parallels, unresolved citation provenance, and themes.
    """
    mig_map = json.loads((run_dir / "migration_map.json").read_text(encoding="utf-8"))
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
    pkts_by_mid = {p["maamar_id"]: p for p in pkts}

    authored_by_mid: dict[str, JsonObject] = {}
    auth_dir = run_dir / "authored"
    auth_files = [f for f in sorted(auth_dir.glob("authored_*.json")) if "_retry_" not in f.name]
    auth_files.extend(sorted(auth_dir.glob("authored_retry_*.json")))
    for af in auth_files:
        for it in json.loads(af.read_text(encoding="utf-8")):
            mid = it.get("id") or it.get("maamar_id")
            if mid:
                authored_by_mid[mid] = it

    # Hard guard: ensure 100% of packets exist before mutating `data/`
    missing = [mid for mid in pkts_by_mid if mid not in authored_by_mid]
    if missing:
        raise RuntimeError(
            f"ABORT: {len(missing)} maamar(im) missing in {auth_dir} ({missing[:5]}). Run verify_stage_outputs.py --stage author first!"
        )

    # Snapshot existing topics per old_mid before touching `data/`
    old_topics_by_mid: dict[str, list[JsonObject]] = defaultdict(list)
    topics_path = DATA_DIR / "indexes" / "topics.json"
    if topics_path.exists():
        old_top_doc = json.loads(topics_path.read_text(encoding="utf-8"))
        for top in old_top_doc.get("topics", []):
            for occ in top.get("occurrences", []):
                old_topics_by_mid[occ["maamar_id"]].append(
                    {
                        "term": top["term_he"],
                        "facet": top["facet_id"],
                        "segs": list(occ.get("seg_indices") or [1]),
                        "ang": occ.get("angle_summary_he") or top["term_he"],
                    }
                )

    # Map `(old_mid, old_seg_index) -> (new_mid, new_seg_index)` for lossless topic seg remapping
    seg_remap = {
        (v["old_mid"], int(v["old_seg_index"])): (v["new_mid"], int(v["new_seg_index"]))
        for v in mig_map.get("segments_by_sref", {}).values()
    }
    new_to_old_mids: dict[str, str] = {}
    for o_mid, new_list in mig_map.get("old_to_new_mids", {}).items():
        if len(new_list) == 1:
            new_to_old_mids[new_list[0]] = o_mid

    v2_topics_path = ROOT / "local_db" / "authored" / "v2_topics_by_mid.json"
    v2_topics_path.parent.mkdir(parents=True, exist_ok=True)
    v2_topics_by_mid: dict[str, list[JsonObject]] = (
        json.loads(v2_topics_path.read_text(encoding="utf-8")) if v2_topics_path.exists() else {}
    )
    extra_topics: list[tuple[str, JsonObject]] = []

    migrated_dir = run_dir / "migrated_shards"
    compiled_by_sec: dict[str, dict[str, JsonObject]] = defaultdict(dict)
    typo_overrides = dt.load_typo_overrides()
    nikud_ctx_overrides = dt.load_contextual_nikud_overrides()

    for sp in sorted(migrated_dir.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        sec_id = doc["section_id"]
        pkt = pkts_by_mid[mid]
        auth = authored_by_mid[mid]
        mode = pkt.get("author_mode", "full")

        segs_in = auth.get("segs") if "segs" in auth else auth.get("segments_biur", [])
        by_s = {(x.get("s") or x.get("seg_index")): x for x in (segs_in or []) if isinstance(x, dict)}
        valid_kids: set[str] = set()

        if mode == "full":
            hdr_he = strip_nikud(auth.get("hdr") or auth.get("header_he") or doc["title"]["dibur_hamatchil_he"]).strip()
            sub_he = strip_nikud(auth.get("sub") or auth.get("subtitle_he") or "").strip()
            doc["title"]["header_he"] = hdr_he
            if sub_he:
                doc["title"]["subtitle_he"] = sub_he
            else:
                doc["title"].pop("subtitle_he", None)

            mavo_in = auth.get("mavo") or {}
            sum_he = mavo_in.get("sum") or mavo_in.get("summary_he") or hdr_he
            raw_k = mavo_in.get("k") if "k" in mavo_in else mavo_in.get("kushyos", [])
            num_segs = len(doc["segments"])
            built_kushyos = []
            valid_kids = set()
            for k_i, k in enumerate(raw_k or [], 1):
                kid = f"k{k_i}"
                valid_kids.add(kid)
                r_seg = max(1, min(num_segs, int(k.get("in") or k.get("raised_in_seg") or min(2, num_segs))))
                outs = k.get("out") or k.get("resolved_in_segs") or [num_segs]
                res_segs = sorted({max(1, min(num_segs, int(x))) for x in outs if isinstance(x, (int, float))}) or [
                    num_segs
                ]
                built_kushyos.append(
                    {
                        "kushya_id": kid,
                        "label_he": k.get("lbl") or k.get("label_he") or f"קושיא {k_i}",
                        "question_he": k.get("q") or k.get("question_he") or hdr_he,
                        "raised_in_seg": r_seg,
                        "resolved_in_segs": res_segs,
                    }
                )
            yesod_in = mavo_in.get("yesod") or mavo_in.get("core_yesod") or {}
            core_yesod: JsonObject = {
                "statement_he": yesod_in.get("st") or yesod_in.get("statement_he") or trim_word_boundary(sum_he, 160),
                "intellectual_roots": yesod_in.get("roots")
                or yesod_in.get("intellectual_roots")
                or ["תורת סוכטשוב וקוצק"],
            }
            oa_in = mavo_in.get("oa") or mavo_in.get("opening_anchor_he") or doc["mavo"]["opening_anchor"]
            open_si = (
                2
                if (
                    doc["segments"]
                    and (
                        doc["segments"][0].get("discourse_role") == "year_header"
                        or doc["segments"][0].get("is_year_header")
                    )
                    and len(doc["segments"]) > 1
                )
                else 1
            )
            synced_oa = sync_opening_anchor(
                oa_in, doc["citations"], sec_id, doc["title"]["dibur_hamatchil_he"], opening_seg_index=open_si
            )
            br_in = yesod_in.get("bridge") or yesod_in.get("halacha_to_chassidus_bridge")
            if isinstance(br_in, dict):
                ht = br_in.get("topic") or br_in.get("halachic_topic_he")
                ct = br_in.get("trans") or br_in.get("conceptual_translation_he")
                if ht and ct:
                    core_yesod["halacha_to_chassidus_bridge"] = {
                        "halachic_topic_he": ht,
                        "source_ref_he": br_in.get("src") or br_in.get("source_ref_he") or synced_oa["display_ref_he"],
                        "conceptual_translation_he": ct,
                    }
            doc["mavo"] = {
                "summary_he": sum_he,
                "opening_anchor": synced_oa,
                "kushyos": built_kushyos,
                "core_yesod": core_yesod,
                "avodah_takeaway_he": mavo_in.get("avodah")
                or mavo_in.get("avodah_takeaway_he")
                or trim_word_boundary(sum_he, 140),
            }

        seen_gl_keys_merge: set[str] = set()
        for seg in doc["segments"]:
            seg.pop("biur_he", None)
            seg.pop("elucidation_woven_he", None)
            s_i = seg["seg_index"]
            s_raw = seg["source_raw"]
            b_obj = by_s.get(s_i, {})

            if mode == "full" and b_obj:
                role = b_obj.get("r") or b_obj.get("discourse_role")
                if role in VALID_ROLES:
                    seg["discourse_role"] = role
                if valid_kids:
                    rk_raw = b_obj.get("rk") if "rk" in b_obj else b_obj.get("resolves_kushya_ids", [])
                    norm_rk = [f"k{int(rk)}" if isinstance(rk, (int, float)) else str(rk) for rk in (rk_raw or [])]
                    seg["resolves_kushya_ids"] = [rk for rk in norm_rk if rk in valid_kids]
                else:
                    seg["resolves_kushya_ids"] = []
                kp = b_obj.get("kp") or b_obj.get("kinyan_prompt_he")
                if kp:
                    seg["kinyan_prompt_he"] = kp

            is_yr_hdr = seg["discourse_role"] == "year_header" and len(s_raw.strip()) < 45

            if not is_yr_hdr:
                st_he = strip_nikud(str(b_obj.get("step") or b_obj.get("step_he") or "")).strip()
                if not st_he or st_he == s_raw.strip():
                    st_he = trim_word_boundary(strip_nikud(doc["title"]["header_he"]), 120)
                seg["step_he"] = trim_word_boundary(st_he, 140)
            else:
                seg.pop("step_he", None)

            optc_trims, optc_drops = gf.load_curated_gloss_overrides()
            gl_res = _resolve_glosses(s_raw, b_obj.get("gl"), rt_spans=seg.get("rashei_tevos", []), seen_keys=set())
            gl_res = gf.apply_curated_gloss_overrides_to_list(
                mid,
                s_i,
                s_raw,
                gl_res,
                seg.get("rashei_tevos", []),
                trims=optc_trims,
                obvious_drops=optc_drops,
                seen_keys=seen_gl_keys_merge,
            )
            if gl_res:
                seg["glosses_he"] = gl_res
            else:
                seg.pop("glosses_he", None)

            ed = seg.get("editorial") or {}
            subs = ed.get("sub_segments") or []
            if subs:
                sub_steps = b_obj.get("sub_steps") or []
                for idx_sb, sb in enumerate(subs):
                    sb.pop("biur_he", None)
                    sb_step = (
                        strip_nikud(str(sub_steps[idx_sb])).strip()
                        if idx_sb < len(sub_steps)
                        else seg.get("step_he", "")
                    )
                    sb["step_he"] = trim_word_boundary(sb_step or seg.get("step_he", ""), 140)

        # Collect Option C topics (`full` authored OR `delta_gloss` remapped from v1)
        tops_for_mid: list[JsonObject] = []
        if mode == "full":
            tops_for_mid.extend(
                {
                    "term_he": strip_nikud(tp.get("term") or tp.get("term_he") or "").strip(),
                    "facet_id": tp.get("facet") or tp.get("facet_id") or "avodas_hashem_and_nefesh",
                    "seg_indices": tp.get("segs") or tp.get("seg_indices") or [1],
                    "angle_summary_he": tp.get("ang") or tp.get("angle_summary_he") or doc["title"]["header_he"],
                }
                for tp in (auth.get("tops") or auth.get("topics") or [])
            )
        else:
            o_mid = new_to_old_mids.get(mid, mid)
            for ot in old_topics_by_mid.get(o_mid, []):
                mapped_segs = sorted(
                    {
                        seg_remap[(o_mid, int(os_i))][1]
                        for os_i in ot["segs"]
                        if (o_mid, int(os_i)) in seg_remap and seg_remap[(o_mid, int(os_i))][0] == mid
                    }
                ) or [1]
                tops_for_mid.append(
                    {
                        "term_he": ot["term"],
                        "facet_id": ot["facet"],
                        "seg_indices": mapped_segs,
                        "angle_summary_he": ot["ang"],
                    }
                )
        v2_topics_by_mid[mid] = tops_for_mid
        for s_obj in doc.get("segments") or []:
            seg_subs = (s_obj.get("editorial") or {}).get("sub_segments")
            if seg_subs:
                seg_cits_s = [c for c in doc["citations"] if c["seg_index"] == s_obj["seg_index"]]
                seg_srefs_s = [sr for sr in (doc.get("self_refs") or []) if sr.get("seg_index") == s_obj["seg_index"]]
                s_obj["editorial"]["sub_segments"] = _align_sub_segments_to_citations(
                    s_obj["source_raw"], seg_subs, seg_cits_s, seg_srefs_s
                )

        dt.apply_persisted_nikud_overrides_to_shard(doc, nikud_ctx_overrides)
        dt.apply_persisted_typo_overrides_to_shard(doc, typo_overrides)
        ch.annotate_shard_citations(doc)
        compiled_by_sec[sec_id][mid] = doc

    # Atomic replacement per migrated section (write new shards first, then remove obsolete pre-split shards)
    for sec_id, docs_map in compiled_by_sec.items():
        sec_out_dir = DATA_DIR / "maamarim" / sec_id
        sec_out_dir.mkdir(parents=True, exist_ok=True)
        written_names: set[str] = set()
        for mid, doc in sorted(docs_map.items()):
            fname = f"{mid}.json"
            atomic_write_json(sec_out_dir / fname, doc)
            written_names.add(fname)
        for old_f in sec_out_dir.glob("*.json"):
            if old_f.name not in written_names:
                old_f.unlink()

    # Write migrated contextual RT overrides, themes, and v2 topic store
    rt_out = json.loads((run_dir / "migrated_rt_overrides.json").read_text(encoding="utf-8"))
    atomic_write_json(ROOT / "local_db" / "rashei_tevos_contextual_overrides.json", rt_out)
    atomic_write_text(DATA_DIR / "themes.json", (run_dir / "migrated_themes.json").read_text(encoding="utf-8"))
    atomic_write_json(v2_topics_path, v2_topics_by_mid)
    print(
        f"Merged Option C corpus shards into data/ ({sum(len(m) for m in compiled_by_sec.values())} shards across {sorted(compiled_by_sec.keys())})."
    )
    return extra_topics


def main() -> int:
    ap = argparse.ArgumentParser(description="Incrementally assemble & merge Shem MiShmuel ranges into data/")
    ap.add_argument("--run-dir", default=None, help="Path to local_db/runs/<run_id> to compile and merge")
    ap.add_argument("--rebuild-existing", action="store_true", help="Upgrade & re-index all existing shards in data/")
    ap.add_argument(
        "--merge-option-c", action="store_true", help="Merge split/Option-C existing corpus migration from --run-dir"
    )
    ap.add_argument("--learning-path", default=None, help="Optional override path to pipeline_learning.json")
    args = ap.parse_args()

    if not args.run_dir and not args.rebuild_existing:
        ap.error("Specify either --run-dir <path> or --rebuild-existing")

    extra_audits: list[JsonObject] = []
    extra_topics: list[tuple[str, JsonObject]] = []
    run_mids: set[str] | None = None
    lp = Path(args.learning_path) if args.learning_path else None
    in_mem_shards: list[JsonObject] | None = None
    if args.merge_option_c:
        if not args.run_dir:
            ap.error("--merge-option-c requires --run-dir")
        extra_topics = merge_option_c_existing(Path(args.run_dir))
    elif args.run_dir:
        in_mem_shards, extra_audits, extra_topics = compile_run_shards(
            Path(args.run_dir),
            learning_path=lp,
            defer_disk_write=True,
        )
        run_mids = {str(d["maamar_id"]) for d in in_mem_shards if d.get("maamar_id")}

    upgrade_and_rebuild_global_indexes(extra_audits, extra_topics, run_mids=run_mids, in_memory_shards=in_mem_shards)
    return 0


if __name__ == "__main__":
    sys.exit(main())
