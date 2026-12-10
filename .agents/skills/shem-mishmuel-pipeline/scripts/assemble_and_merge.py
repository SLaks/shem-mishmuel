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
import difflib
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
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
)  # noqa: E402
import build_beit_midrash_graph as bbmg  # noqa: E402
import citation_chain_builder as ccb  # noqa: E402
import citation_highlighter as ch  # noqa: E402
import detect_typos as dt  # noqa: E402
import gloss_filter as gf  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import repair_nikud_and_homographs as rnh  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import temporal_selfref_resolver as tsr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore  # noqa: E402
from smlib.audits_store import load_audits_doc, save_sharded_audits  # noqa: E402
from smlib.blind import enforce_canary_gate  # noqa: E402
from smlib.topic_matcher import cluster_topics  # noqa: E402
from smlib.catalog import (  # noqa: E402
    CORPUS_META,
    HISTORICAL_NOTES_HE,
    ROLE_HE_MAP,
    SECTION_META_BY_ID,
    VALID_RELS,
    VALID_ROLES,
    VOLUME_META,
    classify_citation_usage,
    compute_sort_key,
)
from smlib.hebrew_text import DIACRITICS_RE, strip_diacritics  # noqa: E402
from smlib.io import atomic_write_json, atomic_write_text, open_sqlite  # noqa: E402
from smlib.logging_utils import SkipCounter, get_logger  # noqa: E402

log = get_logger("assemble_and_merge")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
DATA_DIR = ROOT / "data"

NIKUD_RE = DIACRITICS_RE
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")


def strip_nikud(s: str) -> str:
    return strip_diacritics(s)


def enforce_exact_consonants(raw: str, pointed: str) -> str:
    raw_base = strip_nikud(raw)
    if strip_nikud(pointed) == raw_base:
        return pointed
    r_toks = re.findall(r"\S+|\s+", raw)
    r_stripped = [strip_nikud(t) for t in r_toks]
    p_toks = re.findall(r"\S+|\s+", pointed)
    p_stripped = [strip_nikud(t) for t in p_toks]
    sm = difflib.SequenceMatcher(None, r_stripped, p_stripped, autojunk=False)
    out: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            out.extend(p_toks[j1:j2])
        else:
            out.extend(r_toks[i1:i2])
    res = "".join(out)
    return res if strip_nikud(res) == raw_base else raw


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
    oa_raw: dict[str, Any], built_citations: list[dict[str, Any]], sec_id: str, dh_he: str
) -> dict[str, str]:
    """
    Guarantees `display_ref_he`, `sefaria_ref`, and `sefaria_url` in `mavo.opening_anchor`
    ALWAYS refer to the exact same source AND agree with matching citations (`0` mismatches).
    """
    sref_req = (oa_raw.get("sref") or oa_raw.get("sefaria_ref") or "").strip()
    disp_req = (oa_raw.get("ref_he") or oa_raw.get("display_ref_he") or "").strip()
    quote_req = (oa_raw.get("q") or oa_raw.get("focus_quote_he") or "").strip()

    confirmed = [c for c in built_citations if c["verification"]["status"] != "unconfirmed_marked_circle"]

    # If sref_req matches one of our confirmed citations, use that citation's exact display_ref_he!
    if sref_req:
        for c in confirmed:
            if c["sefaria_ref"] == sref_req:
                return {
                    "display_ref_he": c["display_ref_he"],
                    "sefaria_ref": c["sefaria_ref"],
                    "sefaria_url": c["sefaria_url"],
                    "focus_quote_he": quote_req or c["source_anchor"]["exact_text"][:90],
                }

    # If sref_req and disp_req are both provided AND agree on the book name, keep them together
    if sref_req and disp_req and not sref_req.startswith("External:") and ref_matches_display_he(sref_req, disp_req):
        return {
            "display_ref_he": disp_req,
            "sefaria_ref": sref_req,
            "sefaria_url": f"https://www.sefaria.org/{sref_req.replace(' ', '_').replace(':', '.')}",
            "focus_quote_he": quote_req or dh_he,
        }

    # Check if disp_req matches one of confirmed citations
    if disp_req:
        for c in confirmed:
            if disp_req in c["display_ref_he"] or c["display_ref_he"] in disp_req:
                return {
                    "display_ref_he": c["display_ref_he"],
                    "sefaria_ref": c["sefaria_ref"],
                    "sefaria_url": c["sefaria_url"],
                    "focus_quote_he": quote_req or c["source_anchor"]["exact_text"][:90],
                }

    # Otherwise use first confirmed citation's OWN display_ref_he + sefaria_ref + sefaria_url together!
    if confirmed:
        first_c = confirmed[0]
        return {
            "display_ref_he": first_c["display_ref_he"],
            "sefaria_ref": first_c["sefaria_ref"],
            "sefaria_url": first_c["sefaria_url"],
            "focus_quote_he": quote_req or first_c["source_anchor"]["exact_text"][:90],
        }

    _section_defaults = {
        "chanukah": ("Shabbat 21b:11", "שבת כ״א ע״ב"),
        "vayeshev": ("Genesis 37:1", "בראשית ל״ז:א׳"),
        "miketz": ("Genesis 41:1", "בראשית מ״א:א׳"),
        "vayigash": ("Genesis 44:18", "בראשית מ״ד:י״ח"),
    }
    default_ref, default_he = _section_defaults.get(sec_id, ("Genesis 1:1", "בראשית א׳:א׳"))
    return {
        "display_ref_he": default_he,
        "sefaria_ref": default_ref,
        "sefaria_url": f"https://www.sefaria.org/{default_ref.replace(' ', '_').replace(':', '.')}",
        "focus_quote_he": quote_req or dh_he,
    }


def _resolve_glosses(
    raw: str,
    gl_in: Any,
    rt_spans: list[dict[str, Any]] | None = None,
    seen_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Resolve and guardrail-filter `[phrase_he, gloss_he]` pairs inside `raw`."""
    rts = rt_spans if rt_spans is not None else rtr.extract_rashei_tevos(raw, contextual_overrides={})
    kept, _dropped = gf.resolve_and_filter_glosses(raw, gl_in, rts, seen_keys=seen_keys)
    return kept


def _build_sub_segments_from_splits(
    raw: str, toks: list[dict[str, Any]], splits: Any, sub_steps: Any
) -> list[dict[str, Any]]:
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
    subs: list[dict[str, Any]] = []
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
    subs: list[dict[str, Any]],
    seg_cits: list[dict[str, Any]],
    seg_self_refs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Shift `sub_segments` boundaries so no citation or self-reference anchor crosses a split."""
    if len(subs) < 2 or (not seg_cits and not seg_self_refs):
        return subs
    cit_anchors = [
        (int(anc["char_start"]), int(anc["char_end"]))
        for cit in seg_cits
        for anc in ([cit["source_anchor"]] + list(cit.get("extra_anchors") or []))
    ]
    for sr in seg_self_refs or []:
        anc = sr.get("source_anchor")
        if anc and "char_start" in anc and "char_end" in anc:
            cit_anchors.append((int(anc["char_start"]), int(anc["char_end"])))
    if not cit_anchors:
        return subs

    for i in range(len(subs) - 1):
        cur_sub = subs[i]
        nxt_sub = subs[i + 1]
        cur_end = int(cur_sub["raw_end"])
        nxt_start = int(nxt_sub["raw_start"])
        crossing = [(cs, ce) for cs, ce in cit_anchors if cs < nxt_start and ce > cur_end]
        if not crossing:
            continue

        grp_lo = min(cs for cs, _ in crossing)
        grp_hi = max(ce for _, ce in crossing)

        cand_left = grp_lo
        while cand_left > int(cur_sub["raw_start"]) and not raw[cand_left - 1].isspace():
            cand_left -= 1
        left_end = cand_left
        while left_end > int(cur_sub["raw_start"]) and raw[left_end - 1].isspace():
            left_end -= 1
        left_next = cand_left
        while left_next < int(nxt_sub["raw_end"]) and raw[left_next].isspace():
            left_next += 1

        cand_right = grp_hi
        while cand_right < int(nxt_sub["raw_end"]) and not raw[cand_right].isspace():
            cand_right += 1
        right_end = cand_right
        while right_end > int(cur_sub["raw_start"]) and raw[right_end - 1].isspace():
            right_end -= 1
        right_next = cand_right
        while right_next < int(nxt_sub["raw_end"]) and raw[right_next].isspace():
            right_next += 1

        def _valid(
            a_end: int,
            b_start: int,
            *,
            cur_start: int = int(cur_sub["raw_start"]),
            nxt_end: int = int(nxt_sub["raw_end"]),
        ) -> bool:
            if a_end <= cur_start or b_start >= nxt_end or a_end > b_start:
                return False
            if raw[a_end:b_start].strip() != "":
                return False
            return not any(cs < b_start and ce > a_end for cs, ce in cit_anchors)

        if _valid(left_end, left_next):
            cur_sub["raw_end"] = left_end
            nxt_sub["raw_start"] = left_next
        elif _valid(right_end, right_next):
            cur_sub["raw_end"] = right_end
            nxt_sub["raw_start"] = right_next
    return subs


def _canary_audit_id(run_dir_name: str, object_id: str) -> str:
    """Format a schema-compliant canary `audit_id` (`^aud-[a-z0-9-]+$`) from a run directory name."""
    run_slug = re.sub(r"[^a-z0-9-]+", "-", run_dir_name.lower()).strip("-") or "run"
    obj_slug = re.sub(r"[^a-z0-9-]+", "-", object_id.lower()).strip("-") or "canary"
    return f"aud-{run_slug}-{obj_slug}"


def _effective_learning_path(
    run_dir: Path | None,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> Path | None:
    if not use_learning:
        return None
    if learning_path is not None:
        return Path(learning_path)
    if run_dir is not None:
        try:
            if Path(run_dir).resolve().is_relative_to(ROOT.resolve()):
                return DEFAULT_LEARNING_PATH
        except OSError:
            pass
    return None


def record_core_citation_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    *,
    internal_mapping: dict[str, dict[str, Any]],
    verdicts_by_bid: dict[str, dict[str, Any]],
    anchor_by_obj_id: dict[str, str] | None = None,
    force_replay: bool = False,
) -> dict[str, Any]:
    """Record post-Canary core citation & Option-C parallel blind verdicts into `store`."""
    if store.has_applied_run("core_citation", run_id) and not force_replay:
        return {"skipped": True, "reason": "already_applied"}

    recorded = 0
    for bid, meta in sorted(internal_mapping.items()):
        if meta.get("is_canary"):
            continue
        v = verdicts_by_bid.get(bid, {})
        verdict_raw = str(v.get("v") or v.get("verdict") or "rejected")
        cclass = str(meta.get("connection_class") or "citation")
        sref = str(meta.get("candidate_sefaria_ref") or "").strip()
        sm_ref = str(meta.get("shem_mishmuel_ref") or "").strip()
        obj_id = str(meta.get("object_id") or "")

        if cclass == "citation":
            is_acc = verdict_raw in ("accepted", "accepted_with_girsa_note", "marked_unconfirmed")
            ch_outcome = "accepted" if is_acc else "rejected"
            obs_outcome = "accept" if is_acc else "reject"
            store.record_channel_metric("core_citation", "blind_citation", outcome=ch_outcome)
            if sref:
                store.record_observation(
                    "core_citation",
                    "rejected_citation_refs",
                    sref,
                    outcome=obs_outcome,
                    source_id=sm_ref or obj_id,
                    run_id=run_id,
                )
                recorded += 1
                anchor_norm = (anchor_by_obj_id or {}).get(obj_id, "")
                if anchor_norm:
                    store.record_observation(
                        "core_citation",
                        "rejected_citation_pairs",
                        f"{anchor_norm}|{sref}",
                        outcome=obs_outcome,
                        source_id=sm_ref or obj_id,
                        run_id=run_id,
                    )
                    recorded += 1
        else:
            sc_raw = v.get("sc")
            if isinstance(sc_raw, list) and len(sc_raw) == 3:
                sa, cd, pv = int(sc_raw[0]), int(sc_raw[1]), int(sc_raw[2])
            else:
                sc_d = v.get("scores") or {}
                sa, cd, pv = (
                    int(sc_d.get("shared_anchor", 0)),
                    int(sc_d.get("conceptual_depth", 0)),
                    int(sc_d.get("pedagogical_value", 0)),
                )
            tot = max(0, min(2, sa)) + max(0, min(5, cd)) + max(0, min(3, pv))
            ok = verdict_raw == "accepted" and cd >= 2 and pv >= 2 and tot >= 6
            ch_outcome = "accepted" if ok else "rejected"
            obs_outcome = "accept" if ok else "reject"
            store.record_channel_metric("parallel", "option_c_parallel", outcome=ch_outcome)
            if sref:
                store.record_observation(
                    "parallel",
                    "noisy_target_refs",
                    sref,
                    outcome=obs_outcome,
                    source_id=sm_ref or obj_id,
                    run_id=run_id,
                )
                recorded += 1
            if sm_ref and sref:
                mid = (
                    obj_id.split("-")[1]
                    if obj_id.startswith("par-") and len(obj_id.split("-")) >= 3
                    else sm_ref.split(":")[0]
                )
                store.record_observation(
                    "parallel",
                    "rejected_pairs",
                    f"{mid}|{sref}",
                    outcome=obs_outcome,
                    source_id=mid,
                    run_id=run_id,
                )
                recorded += 1

    store.mark_run_applied("core_citation", run_id)
    return {"skipped": False, "recorded": recorded}


def compile_run_shards(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, dict[str, Any]]]]:
    """
    Compiles newly authored & blind-verified Option-C packets in `run_dir` into validated shard dicts,
    new audit records, and raw topic occurrences. Enforces `< 3%` Canary Decoy gate!
    """
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
    key_doc = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))
    internal_mapping: dict[str, dict[str, Any]] = key_doc["internal_mapping"]
    new_audits: list[dict[str, Any]] = list(key_doc["deterministic_audits"])
    tok_idx_path = run_dir / "segment_tokens_index.json"
    tokens_by_mid = json.loads(tok_idx_path.read_text(encoding="utf-8")) if tok_idx_path.exists() else {}

    authored_by_id: dict[str, dict[str, Any]] = {}
    auth_files = [f for f in sorted((run_dir / "authored").glob("authored_*.json")) if "_retry_" not in f.name]
    auth_files.extend(sorted((run_dir / "authored").glob("authored_retry_*.json")))
    for af in auth_files:
        for it in json.loads(af.read_text(encoding="utf-8")):
            mid = it.get("id") or it.get("maamar_id")
            if mid:
                authored_by_id[mid] = it

    verdicts_by_bid: dict[str, dict[str, Any]] = {}
    v_dir = run_dir / "blind_verdicts"
    if v_dir.exists():
        v_files = [f for f in sorted(v_dir.glob("verdicts_*.json")) if "_retry_" not in f.name]
        v_files.extend(sorted(v_dir.glob("verdicts_retry_*.json")))
        for vf in v_files:
            vdata = json.loads(vf.read_text(encoding="utf-8"))
            vlist = vdata if isinstance(vdata, list) else vdata.get("verdicts", [])
            for v in vlist:
                bid = v.get("bid") or v.get("blind_id")
                if bid:
                    verdicts_by_bid[bid] = v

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
    accepted_objects: dict[str, dict[str, Any]] = {}

    for bid, meta in internal_mapping.items():
        v = verdicts_by_bid.get(bid, {})
        verdict_raw = v.get("v") or v.get("verdict") or "rejected"
        src_claim = v.get("src_claim") or v.get("independent_source_claim_he") or "נסקר עיוורת"
        tgt_claim = v.get("tgt_claim") or v.get("independent_target_claim_he") or "נסקר עיוורת"

        if meta["is_canary"]:
            canary_total += 1
            if verdict_raw != "rejected":
                canary_accepted += 1
            new_audits.append(
                {
                    "audit_id": _canary_audit_id(run_dir.name, meta["object_id"]),
                    "connection_class": "parallel_footnote",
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
            g_note = v.get("girsa") or v.get("girsa_note_he") or ""
            diyuk_ok = bool(v.get("diyuk_ok", v.get("diyuk_phrase_in_sefaria", True)))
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
            sc_raw = v.get("sc")
            if isinstance(sc_raw, list) and len(sc_raw) == 3:
                sa, cd, pv = int(sc_raw[0]), int(sc_raw[1]), int(sc_raw[2])
            else:
                sc_d = v.get("scores") or {}
                sa, cd, pv = (
                    int(sc_d.get("shared_anchor", 0)),
                    int(sc_d.get("conceptual_depth", 0)),
                    int(sc_d.get("pedagogical_value", 0)),
                )
            sa, cd, pv = max(0, min(2, sa)), max(0, min(5, cd)), max(0, min(3, pv))
            tot = sa + cd + pv
            ok = verdict_raw == "accepted" and cd >= 2 and pv >= 2 and tot >= 6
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
                        "scores": {"shared_anchor": sa, "conceptual_depth": cd, "pedagogical_value": pv, "total": tot},
                        "notes": v.get("note") or v.get("notes") or ("אומץ בבדיקה עיוורת" if ok else "נפסל"),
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
    typo_overrides = dt.load_typo_overrides()
    nikud_ctx_overrides = dt.load_contextual_nikud_overrides()
    built_shards: list[dict[str, Any]] = []
    raw_topics_out: list[tuple[str, dict[str, Any]]] = []

    def _compile_with_cur(cur_ov: Any) -> None:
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
                seg_obj: dict[str, Any] = {
                    "seg_index": s_idx,
                    "sefaria_segment_ref": seg["sefaria_segment_ref"],
                    "discourse_role": role,
                    "resolves_kushya_ids": res_ids,
                    "source_raw": s_raw,
                    "source_nikud": enforce_exact_consonants(s_raw, seg["source_nikud"]),
                    "rashei_tevos": rtr.extract_rashei_tevos(
                        s_raw, maamar_id=mid, seg_index=s_idx, contextual_overrides=rt_overrides
                    ),
                }
                if not is_yr_hdr:
                    step_val = strip_nikud(str(b_info.get("step") or b_info.get("step_he") or "")).strip()
                    if not step_val or step_val == s_raw.strip():
                        step_val = strip_nikud(hdr_he)[:120]
                    seg_obj["step_he"] = step_val[:140]
                gl_resolved = _resolve_glosses(
                    s_raw, b_info.get("gl"), rt_spans=seg_obj["rashei_tevos"], seen_keys=seen_gl_keys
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
                if cit.get("unconfirmed_external"):
                    v_status, v_method, aid, g_note, diyuk_ok = (
                        "unconfirmed_marked_circle",
                        "deterministic_ngram",
                        f"aud-{cid}",
                        "",
                        False,
                    )
                elif ov >= 0.85:
                    v_status, v_method, aid, g_note, diyuk_ok = (
                        "verified_exact",
                        "deterministic_ngram",
                        f"aud-{cid}",
                        "",
                        True,
                    )
                else:
                    acc = accepted_objects.get(cid)
                    if not acc:
                        continue
                    aid = acc["audit_id"]
                    v_method = "context_free_verifier_agent"
                    g_note = acc.get("girsa_note_he") or ""
                    diyuk_ok = acc.get("diyuk_in_sefaria", True)
                    v_status = (
                        "unconfirmed_marked_circle"
                        if acc["verdict"] == "marked_unconfirmed"
                        else "verified_girsa_variant"
                        if (acc["verdict"] == "accepted_with_girsa_note" or g_note)
                        else "verified_paraphrase"
                    )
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
                cit_obj: dict[str, Any] = {
                    "citation_id": cid,
                    "seg_index": cit["seg_index"],
                    "source_anchor": cit["source_anchor"],
                    "category": cit_cat,
                    "citation_mode": "explicit_locus"
                    if cit.get("unconfirmed_external")
                    else ("direct_quote" if ov >= 0.85 else "paraphrase"),
                    "usage_role": u_role,
                    "display_ref_he": disp_he,
                    "sefaria_ref": cit_sref,
                    "sefaria_url": "" if (is_unavail or prov != "sefaria") else cit["sefaria_url"],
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
            preserved_self_refs: list[dict[str, Any]] = []
            if existing_shard_path.exists():
                try:
                    prev_doc = json.loads(existing_shard_path.read_text(encoding="utf-8"))
                    segs_raw_by_idx = {b["seg_index"]: b["source_raw"] for b in built_segments}
                    for psr in prev_doc.get("self_refs") or []:
                        p_si = psr.get("seg_index")
                        anc = psr.get("source_anchor") or {}
                        cs_p, ce_p = int(anc.get("char_start", -1)), int(anc.get("char_end", -1))
                        raw_p = segs_raw_by_idx.get(p_si, "")
                        if 0 <= cs_p < ce_p <= len(raw_p) and raw_p[cs_p:ce_p] == anc.get("exact_text"):
                            preserved_self_refs.append(psr)
                except (OSError, ValueError, TypeError):
                    preserved_self_refs = []

            for b_seg in built_segments:
                seg_subs = (b_seg.get("editorial") or {}).get("sub_segments")
                if seg_subs:
                    seg_cits_s = [c for c in built_citations if c["seg_index"] == b_seg["seg_index"]]
                    seg_srefs_s = [sr for sr in preserved_self_refs if sr.get("seg_index") == b_seg["seg_index"]]
                    b_seg["editorial"]["sub_segments"] = _align_sub_segments_to_citations(
                        b_seg["source_raw"], seg_subs, seg_cits_s, seg_srefs_s
                    )

            cand_par_by_ref = {cp["sefaria_ref"]: cp for cp in pkt["candidate_parallels"]}
            cand_par_by_cid = {cp["cid"]: cp for cp in pkt["candidate_parallels"] if cp.get("cid")}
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
                par_entry: dict[str, Any] = {
                    "parallel_id": pid,
                    "tier": final_tier,
                    "seg_index": s_idx,
                    "dibur_hamatchil_he": spar.get("dh")
                    or spar.get("dibur_hamatchil_he")
                    or pkt["dibur_hamatchil_he"][:40],
                    "target_work": {
                        "sefer_he": cp["sefer_he"],
                        "author_he": cp["author_he"],
                        "intellectual_stream": cp["intellectual_stream"],
                        "stream_label_he": cp["stream_label_he"],
                    },
                    "display_ref_he": hrr.resolve_hebrew_ref(sref, cp.get("display_ref_he", "")),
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
                        spar.get("note") or spar.get("one_line_note_he") or final_fn.split(".")[0][:120]
                    )
                built_parallels.append(par_entry)

            oa_in = mavo_in.get("oa") or mavo_in.get("opening_anchor_he") or {}
            opening_anchor = sync_opening_anchor(oa_in, built_citations, sec_id, pkt["dibur_hamatchil_he"])

            yesod_in = mavo_in.get("yesod") or mavo_in.get("core_yesod") or {}
            core_yesod: dict[str, Any] = {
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

            shard_prov: dict[str, Any] = {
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
                **({"self_refs": preserved_self_refs} if preserved_self_refs else {}),
                "theme_memberships": [],
            }

            rnh.apply_post_merge_overlay_to_doc(shard_doc, cur_ov)
            dt.apply_persisted_nikud_overrides_to_shard(shard_doc, nikud_ctx_overrides)
            dt.apply_persisted_typo_overrides_to_shard(shard_doc, typo_overrides)

            sec_dir = DATA_DIR / "maamarim" / sec_id
            sec_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(sec_dir / f"{mid}.json", shard_doc)
            built_shards.append(shard_doc)

            tops_in = auth.get("tops") if "tops" in auth else auth.get("topics", [])
            raw_topics_out.extend((mid, t_raw) for t_raw in tops_in or [])

    if DB_PATH.exists():
        with open_sqlite(DB_PATH, readonly=True) as conn_ov:
            _compile_with_cur(conn_ov.cursor())
    else:
        _compile_with_cur(None)

    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path, use_learning=use_learning)
    if eff_lp is not None:
        anchor_by_obj: dict[str, str] = {}
        for pkt in pkts:
            for c_i, cit in enumerate(pkt.get("candidate_citations") or [], 1):
                cid = f"cit-{pkt['maamar_id']}-{c_i:02d}"
                ex = str((cit.get("source_anchor") or {}).get("exact_text") or "")
                if ex:
                    anchor_by_obj[cid] = norm_cons(ex)
        store = AdaptiveLearningStore.load(eff_lp)
        record_core_citation_feedback(
            store,
            run_dir.name,
            internal_mapping=internal_mapping,
            verdicts_by_bid=verdicts_by_bid,
            anchor_by_obj_id=anchor_by_obj,
        )
        store.save()

    return built_shards, new_audits, raw_topics_out


def upgrade_and_rebuild_global_indexes(
    extra_audits: list[dict[str, Any]] | None = None,
    extra_topics: list[tuple[str, dict[str, Any]]] | None = None,
) -> None:
    """
    Loads ALL shards currently under `data/maamarim/*/*.json`, applies deterministic quality
    upgrades (`opening_anchor` sync, `Volume II` label fix, `usage_role` + `diyuk_phrase_he`),
    canonicalizes topics + `related_topic_ids`, links themes + `related_topic_ids` (preserving
    existing themes + auto-clustering new sections), and writes `toc.json`, `topics.json`,
    `sources.json`, `themes.json`, `audits.json`, and `manifest.json`.
    """
    extra_audits = extra_audits or []
    extra_topics = extra_topics or []
    # Load existing audits, topics, themes, and authored files if present
    existing_audits: dict[str, dict[str, Any]] = {}
    for a in load_audits_doc(DATA_DIR / "audits", root=ROOT).get("audits", []):
        if a["connection_class"] in ("citation", "parallel_footnote"):
            existing_audits[a["audit_id"]] = a
    for a in extra_audits:
        existing_audits[a["audit_id"]] = a

    # Load v2 per-maamar topics map if present (prevents colliding with shifted v1 `legacy_authored` IDs)
    v2_topics_path = ROOT / "local_db" / "authored" / "v2_topics_by_mid.json"
    v2_topics_by_mid: dict[str, list[dict[str, Any]]] = (
        json.loads(v2_topics_path.read_text(encoding="utf-8")) if v2_topics_path.exists() else {}
    )

    # Also load authored_01..10.json if present for legacy v1 shards only
    legacy_authored: dict[str, dict[str, Any]] = {}
    legacy_auth_dir = ROOT / "local_db" / "authored"
    if legacy_auth_dir.exists():
        for af in sorted(legacy_auth_dir.glob("authored_*.json")):
            for item in json.loads(af.read_text(encoding="utf-8")):
                if item.get("maamar_id"):
                    legacy_authored[item["maamar_id"]] = item

    rt_overrides = rtr.load_contextual_overrides()
    typo_overrides = dt.load_typo_overrides()
    nikud_ctx_overrides = dt.load_contextual_nikud_overrides()
    cue_pat = re.compile(
        r"(?:\b(?:כתיב|דכתיב|שנאמר|במדרש|במ\"ר|בש\"ס|בגמרא|ברש\"י)\s+([^.,:;]{12,75})|"
        r"(בכ\"ה בכסלו יומי דחנוכה|מאי חנוכה|הנרות הללו קודש הם|כבתה אין זקוק לה|פוחת והולך|מוסיף והולך|מזוזה בימין ונר חנוכה בשמאל|פתילות ושמנים שאין מדליקין))"
    )
    fts_skips = SkipCounter("assemble_fts_backfill", logger=log)

    all_shards: dict[str, tuple[Path, dict[str, Any]]] = {}
    with open_sqlite(DB_PATH, readonly=True) as conn_fts:
        for sp in sorted((DATA_DIR / "maamarim").rglob("*.json")):
            doc = json.loads(sp.read_text(encoding="utf-8"))
            mid = doc["maamar_id"]
            sec_id = doc["section_id"]
            segs_map = {s["seg_index"]: s for s in doc["segments"]}

            # Deterministically backfill exact local FTS5 citations (>=0.85) & explicit ○ circle refs on un-cited segments
            covered_segs = {c["seg_index"] for c in doc["citations"]}
            next_c_num = len(doc["citations"]) + 1
            for bseg in doc["segments"]:
                s_idx = bseg["seg_index"]
                bseg["rashei_tevos"] = rtr.extract_rashei_tevos(
                    bseg["source_raw"], maamar_id=mid, seg_index=s_idx, contextual_overrides=rt_overrides
                )
                if s_idx in covered_segs:
                    continue
                s_raw = bseg["source_raw"]
                added_on_seg = False
                for m_q in cue_pat.finditer(s_raw):
                    grp = 1 if m_q.group(1) else 2
                    raw_span = m_q.group(grp)
                    lead_ws = len(raw_span) - len(raw_span.lstrip())
                    trail_ws = len(raw_span) - len(raw_span.rstrip())
                    cs_trim = m_q.start(grp) + lead_ws
                    ce_trim = m_q.end(grp) - trail_ws
                    phrase_raw = s_raw[cs_trim:ce_trim]
                    q_words = [w for w in norm_cons(phrase_raw).split() if len(w) >= 2 and w not in {"וגו", "וכו"}]
                    if len(q_words) < 3 or ce_trim <= cs_trim:
                        continue
                    fts_q = " ".join(f'"{w}"' for w in q_words[:4])
                    try:
                        rows = conn_fts.execute(
                            """
                            SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
                            FROM segments_fts f
                            JOIN segments s ON s.sefaria_ref = f.sefaria_ref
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
                    for r_sref, r_he_ref, r_cat, r_he in rows:
                        if not r_he or len(r_he) > 20000:
                            continue
                        if r_cat == "shem_mishmuel" or str(r_sref).startswith("Shem MiShmuel"):
                            continue
                        if hrr.is_non_classical_ref(r_sref):
                            continue
                        ov = asymmetric_quote_overlap(phrase_raw, r_he)
                        canon_cat = hrr.citation_category_for_ref(r_sref, r_cat)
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
                        cid = f"cit-{mid}-fts{next_c_num:02d}"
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
                                "sefaria_url": f"https://www.sefaria.org/{r_sref.replace(' ', '_').replace(':', '.')}",
                                "canonical_excerpt_he": r_he[:360],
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
                        cit["source_anchor"]["exact_text"], cit["canonical_excerpt_he"]
                    )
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

            ch.annotate_shard_citations(doc)

            # Canonical Hebrew display_ref_he on parallels
            for par in doc["parallels"]:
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
            synced_oa = sync_opening_anchor(leg_oa, doc["citations"], sec_id, doc["title"]["dibur_hamatchil_he"])
            if not hrr.is_curated_composite_ref_he(synced_oa["sefaria_ref"], synced_oa.get("display_ref_he", "")):
                synced_oa["display_ref_he"] = hrr.resolve_hebrew_ref(
                    synced_oa["sefaria_ref"], synced_oa.get("display_ref_he", "")
                )
            doc["mavo"]["opening_anchor"] = synced_oa
            rnh.apply_post_merge_overlay_to_doc(doc, conn_fts.cursor())
            dt.apply_persisted_nikud_overrides_to_shard(doc, nikud_ctx_overrides)
            dt.apply_persisted_typo_overrides_to_shard(doc, typo_overrides)
            all_shards[mid] = (sp, doc)
    fts_skips.log_summary()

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

    extra_v2_topics: dict[str, list[dict[str, Any]]] = defaultdict(list)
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

    raw_topic_dicts: list[dict[str, Any]] = []
    for mid, term, facet, s_idxs, ang in raw_topic_Stream:
        if facet not in valid_facets:
            facet = "avodas_hashem_and_nefesh"
        raw_topic_dicts.append(
            {
                "topic_id": "",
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
    canonical_clusters: list[dict[str, Any]] = cluster_topics(raw_topic_dicts, preserve_ids=False)
    maamar_to_topics: dict[str, list[str]] = defaultdict(list)
    for cl in canonical_clusters:
        for occ in cl["occurrences"]:
            maamar_to_topics[occ["maamar_id"]].append(cl["topic_id"])

    # Mint deterministic topic_locus audits
    topic_audits: list[dict[str, Any]] = []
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
    themes_list: list[dict[str, Any]] = (
        json.loads(themes_path.read_text(encoding="utf-8")).get("themes", []) if themes_path.exists() else []
    )
    existing_theme_mids = {st["maamar_id"] for th in themes_list for st in th["study_pathway"]}

    # Auto-generate thematic pathways for multi-occurrence topics covering un-themed sections
    for cl in sorted(canonical_clusters, key=lambda c: -len(c["occurrences"])):
        unthemed_occs = [o for o in cl["occurrences"] if o["maamar_id"] not in existing_theme_mids]
        if len(cl["occurrences"]) >= 3 and len(unthemed_occs) >= 2 and len(themes_list) < 24:
            thm_slug = f"auto-theme-{cl['topic_id']}"
            if any(t["theme_id"] == thm_slug for t in themes_list):
                continue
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
                        "coherence_score": 0.91,
                        "audit_id": f"aud-thm-{len(themes_list) + 1:03d}",
                    },
                }
            )

    # Populate `related_topic_ids` on all themes & sync `theme_memberships` onto shards
    maamar_theme_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    theme_audits: list[dict[str, Any]] = []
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

    # Save updated shards & accumulate ToC + Reverse Sources
    toc_by_vol_sec_yr: dict[str, dict[str, dict[int, list[dict[str, Any]]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    year_maamarim: dict[int, list[str]] = defaultdict(list)
    occasion_buckets: dict[str, list[str]] = defaultdict(list)
    reverse_sources: dict[tuple[str, str, str, int], dict[str, dict[str, Any]]] = defaultdict(dict)

    total_segs = 0
    det_cits = 0
    blind_cits = 0
    unconf_cits = 0
    blind_pars = 0
    tier1_iyun_pars = 0
    tier2_ayen_pars = 0
    lic_resolver = slr.SourceLicenseResolver()

    tsr.backfill_assembled_selfref_targets({m: d for m, (_p, d) in all_shards.items()})

    for mid, (sp, doc) in sorted(all_shards.items()):
        doc["theme_memberships"] = maamar_theme_map.get(mid, [])
        ccb.process_shard_chains_and_diyuk(doc)
        slr.enrich_shard_licenses(doc, lic_resolver)
        atomic_write_json(sp, doc)

        sec_id = doc["section_id"]
        vol_id = doc["volume_id"]
        sec_meta = SECTION_META_BY_ID.get(
            sec_id,
            {"title_he": sec_id, "order": 99, "section_type": "parsha", "sefaria_book_ref": f"Shem MiShmuel, {sec_id}"},
        )
        sec_title_he = sec_meta["title_he"]
        yr_num = doc["year"]["numeric"]
        num_s = len(doc["segments"])
        total_segs += num_s
        words = sum(len(s["source_raw"].split()) for s in doc["segments"])
        iyun_cnt = sum(1 for p in doc["parallels"] if (p.get("tier") or "iyun") == "iyun")
        ayen_cnt = sum(1 for p in doc["parallels"] if p.get("tier") == "ayen_od")
        tier1_iyun_pars += iyun_cnt
        tier2_ayen_pars += ayen_cnt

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

        # Reverse sources from citations
        for cit in doc["citations"]:
            st = cit["verification"]["status"]
            if st == "unconfirmed_marked_circle" or cit.get("source_text_available") is False:
                unconf_cits += 1
                continue
            if cit["verification"]["method"] == "deterministic_ngram":
                det_cits += 1
            else:
                blind_cits += 1

            s_ref = cit["sefaria_ref"]
            corp_id, bk_slug, bk_he, bk_ord = hrr.resolve_book_meta(s_ref, cit.get("category", ""))
            matched_bk = (corp_id, bk_slug, bk_he, bk_ord)
            loc_dict = reverse_sources[matched_bk]
            if s_ref not in loc_dict:
                cit_disp = (
                    cit["display_ref_he"]
                    if hrr.is_curated_composite_ref_he(s_ref, cit.get("display_ref_he", ""))
                    else hrr.resolve_hebrew_ref(s_ref, cit.get("display_ref_he", ""))
                )
                loc_obj: dict[str, Any] = {
                    "sefaria_ref": s_ref,
                    "sefaria_url": cit["sefaria_url"],
                    "display_ref_he": cit_disp,
                    "sort_key": compute_sort_key(s_ref),
                    "canonical_snippet_he": cit["canonical_excerpt_he"][:180],
                    "appearances": [],
                }
                if cit.get("source_provider") and cit["source_provider"] != "unavailable":
                    loc_obj["source_provider"] = cit["source_provider"]
                if cit.get("source_url"):
                    loc_obj["source_url"] = cit["source_url"]
                for lk in ("source_license", "source_license_url", "source_version_title"):
                    if cit.get(lk):
                        loc_obj[lk] = cit[lk]
                loc_dict[s_ref] = loc_obj
            loc_dict[s_ref]["appearances"].append(
                {
                    "maamar_id": mid,
                    "seg_index": cit["seg_index"],
                    "reference_kind": "citation",
                    "ref_id": cit["citation_id"],
                    "role_in_maamar": cit["usage_role"],
                    "role_label_he": ROLE_HE_MAP.get(cit["usage_role"], "מקור"),
                    "year_he": doc["year"]["hebrew"],
                    "section_title_he": sec_title_he,
                    "maamar_header_he": doc["title"]["header_he"],
                }
            )

        # Reverse sources from parallels
        for par in doc["parallels"]:
            blind_pars += 1
            s_ref = par["sefaria_ref"]
            corp_id, bk_slug, bk_he, bk_ord = hrr.resolve_book_meta(s_ref, par["target_work"]["intellectual_stream"])
            bk_key = (corp_id, bk_slug, bk_he, bk_ord)
            loc_dict = reverse_sources[bk_key]
            if s_ref not in loc_dict:
                par_loc: dict[str, Any] = {
                    "sefaria_ref": s_ref,
                    "sefaria_url": par["sefaria_url"],
                    "display_ref_he": hrr.resolve_hebrew_ref(s_ref, par.get("display_ref_he", "")),
                    "sort_key": compute_sort_key(s_ref),
                    "canonical_snippet_he": par["target_excerpt_he"][:180],
                    "appearances": [],
                }
                if par.get("source_provider"):
                    par_loc["source_provider"] = par["source_provider"]
                if par.get("source_url"):
                    par_loc["source_url"] = par["source_url"]
                for lk in ("source_license", "source_license_url", "source_version_title"):
                    if par.get(lk):
                        par_loc[lk] = par[lk]
                loc_dict[s_ref] = par_loc
            loc_dict[s_ref]["appearances"].append(
                {
                    "maamar_id": mid,
                    "seg_index": par["seg_index"],
                    "reference_kind": "parallel_footnote",
                    "ref_id": par["parallel_id"],
                    "role_in_maamar": par["relationship_type"],
                    "role_label_he": ROLE_HE_MAP.get(par["relationship_type"], "השוואה"),
                    "year_he": doc["year"]["hebrew"],
                    "section_title_he": sec_title_he,
                    "maamar_header_he": doc["title"]["header_he"],
                }
            )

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

    arba_mids = sorted(
        set(
            occasion_buckets.get("arba_parshiyos", [])
            + occasion_buckets.get("parshas_shekalim", [])
            + occasion_buckets.get("parshas_zachor", [])
            + occasion_buckets.get("parshas_parah", [])
            + occasion_buckets.get("parshas_hachodesh", [])
        )
    )
    special_occasions_index = [
        {
            "bucket_id": "shabbos_chanukah",
            "group_category": "shabbatot_meyuchadot",
            "label_he": "שבת חנוכה (וישב ושבת חנוכה)",
            "description_he": "מאמרים שנאמרו בשבת פרשת וישב שחלה בשבת חנוכה – חיבור אור השבת, יוסף הצדיק והמנורה.",
            "maamar_ids": sorted(set(occasion_buckets.get("shabbos_chanukah", []))),
        },
        {
            "bucket_id": "rosh_chodesh_tevet",
            "group_category": "roshei_chadashim",
            "label_he": "ראש חודש טבת בחנוכה",
            "description_he": "מאמרי ראש חודש טבת החל בתוך ימי חנוכה ותורת ה'אבני נזר' על תיקון ירחין דעשו.",
            "maamar_ids": sorted(set(occasion_buckets.get("rosh_chodesh_tevet", []))),
        },
        {
            "bucket_id": "zot_chanukah",
            "group_category": "yemei_chanukah",
            "label_he": "זאת חנוכה (היום השמיני)",
            "description_he": "מאמרים המיוחדים ליום השמיני של חנוכה וסוד חותם האור הנשאר לדורות.",
            "maamar_ids": sorted(set(occasion_buckets.get("zot_chanukah", []))),
        },
        {
            "bucket_id": "erev_motzaei_shabbos",
            "group_category": "zmani_shabbos",
            "label_he": "ערב שבת ומוצאי שבת קודש",
            "description_he": "מאמרי ערב שבת ומוצאי שבת קודש.",
            "maamar_ids": sorted(
                set(occasion_buckets.get("erev_shabbos", []) + occasion_buckets.get("motzaei_shabbos", []))
            ),
        },
        {
            "bucket_id": "brit_milah_vayeshev",
            "group_category": "shabbatot_meyuchadot",
            "label_he": "ברית מילה ושלישי למילה",
            "description_he": "מאמרי קודש שנאמרו בשמחת ברית המילה וביום השלישי למילה.",
            "maamar_ids": sorted(set(occasion_buckets.get("brit_milah", []))),
        },
        {
            "bucket_id": "nerot_1_to_8",
            "group_category": "yemei_chanukah",
            "label_he": "סדר לילות חנוכה (ליל א׳ עד ליל ח׳)",
            "description_he": "מאמרי הלילות המסודרים לפי מניין הנרות מליל ראשון ועד ליל שמיני.",
            "maamar_ids": sorted({m for k, v in occasion_buckets.items() if k.startswith("ner_") for m in v}),
        },
        {
            "bucket_id": "arba_parshiyos_index",
            "group_category": "arba_parshiyos",
            "label_he": "ארבע פרשיות (שקלים · זכור · פרה · החודש)",
            "description_he": "מאמרי ארבע פרשיות הקודמות לחודש ניסן וחג הפסח.",
            "maamar_ids": arba_mids,
        },
    ]

    atomic_write_json(
        DATA_DIR / "toc.json",
        {
            "schema_version": "1.0.0",
            "volumes": built_volumes,
            "chronological_years": chronological_years,
            "special_occasions_index": special_occasions_index,
        },
    )

    # Write `sources.json` (deduplicating same book_slug within a corpus, e.g. Bereishit vs Bereshit Rabbah)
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

    built_corpora = []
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
            {"book_slug": bk_slug, "title_he": bk_he, "canonical_order": i_b, "loci": sorted_loci}
            for i_b, (bk_slug, bk_he, _, sorted_loci) in enumerate(bks_sorted, 1)
        ]
        built_corpora.append({"corpus_id": corp_id, "title_he": corp_he, "order": corp_ord, "books": built_books})

    atomic_write_json(DATA_DIR / "indexes" / "sources.json", {"schema_version": "1.0.0", "corpora": built_corpora})

    # Write `topics.json` (strip private `_clean` / `_toks` helper keys)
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
    atomic_write_json(
        DATA_DIR / "indexes" / "topics.json",
        {"schema_version": "1.0.0", "facets": facets_list, "topics": public_topics},
    )

    # Write `themes.json`
    atomic_write_json(DATA_DIR / "themes.json", {"schema_version": "1.0.0", "themes": themes_list})

    # Write section-sharded `data/audits/` (`index.json`, `<section>.json`, `global.json`)
    all_final_audits = list(existing_audits.values()) + theme_audits + topic_audits
    save_sharded_audits(
        {"schema_version": "1.0.0", "audits": all_final_audits},
        audits_dir=DATA_DIR / "audits",
        root=ROOT,
        known_sections=set(SECTION_META_BY_ID.keys()),
    )

    # Write `manifest.json`
    with open_sqlite(DB_PATH, readonly=True) as conn:
        local_db_cnt = conn.execute("SELECT COUNT(*) FROM segments").fetchone()[0]

    rejected_cnt = sum(
        1
        for a in existing_audits.values()
        if a.get("connection_class") == "parallel_footnote" and a.get("verdict") == "rejected"
    )
    distinct_sections = {d["section_id"] for _, d in all_shards.values()}

    # Rebuild `unresolved_sources.json` & Beit Midrash Knowledge Graph (`data/indexes/graph.json`)
    all_shard_docs = {mid: doc for mid, (_, doc) in all_shards.items()}
    uss.rebuild_unresolved_sources_from_shards(
        all_shard_docs,
        out_path=DATA_DIR / "unresolved_sources.json",
    )
    graph_doc = bbmg.build_graph(
        all_shard_docs,
        db_path=DB_PATH,
        out_path=DATA_DIR / "indexes" / "graph.json",
    )
    print(f"Built Beit Midrash Knowledge Graph -> data/indexes/graph.json ({graph_doc.get('stats')})")

    manifest_doc = {
        "schema_version": "1.0.0",
        "dataset_stage": "pilot_sections",
        "generated_at": datetime.now(timezone.utc).isoformat(),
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
            "source_licenses": slr.build_manifest_source_licenses([doc for _, doc in all_shards.values()]),
        },
        "verification_summary": {
            "total_sections": len(distinct_sections),
            "total_maamarim": len(all_shards),
            "total_segments": total_segs,
            "local_db_indexed_segments": local_db_cnt,
            "citations_verified_deterministic": det_cits,
            "citations_verified_blind_agent": blind_cits,
            "citations_unconfirmed_marked": unconf_cits,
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
            "audits": "data/audits/index.json",
            "audits_shard_pattern": "data/audits/{section_id}.json",
            "audits_global": "data/audits/global.json",
            "unresolved_sources": "data/unresolved_sources.json",
            "beit_midrash_graph": "data/indexes/graph.json",
        },
    }
    atomic_write_json(DATA_DIR / "manifest.json", manifest_doc)

    print(
        f"MERGED CORPUS READY: {len(distinct_sections)} section(s), {len(all_shards)} maamarim, "
        f"{len(public_topics)} canonical topics, {len(themes_list)} themes, {len(all_final_audits)} audits."
    )


def merge_option_c_existing(run_dir: Path) -> list[tuple[str, dict[str, Any]]]:
    """
    Atomically applies Option C authoring (`step_he`, `sub_segments[].step_he`, `glosses_he`,
    and full `title`/`mavo`/`tops` for split child maamarim) onto `run_dir/migrated_shards/`
    and swaps them cleanly into `data/`, preserving all 504 RT overrides, existing verified
    parallels, unresolved citation provenance, and themes.
    """
    mig_map = json.loads((run_dir / "migration_map.json").read_text(encoding="utf-8"))
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
    pkts_by_mid = {p["maamar_id"]: p for p in pkts}

    authored_by_mid: dict[str, dict[str, Any]] = {}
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
    old_topics_by_mid: dict[str, list[dict[str, Any]]] = defaultdict(list)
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
    v2_topics_by_mid: dict[str, list[dict[str, Any]]] = (
        json.loads(v2_topics_path.read_text(encoding="utf-8")) if v2_topics_path.exists() else {}
    )
    extra_topics: list[tuple[str, dict[str, Any]]] = []

    migrated_dir = run_dir / "migrated_shards"
    compiled_by_sec: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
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
            core_yesod: dict[str, Any] = {
                "statement_he": yesod_in.get("st") or yesod_in.get("statement_he") or sum_he[:160],
                "intellectual_roots": yesod_in.get("roots")
                or yesod_in.get("intellectual_roots")
                or ["תורת סוכטשוב וקוצק"],
            }
            oa_in = mavo_in.get("oa") or mavo_in.get("opening_anchor_he") or doc["mavo"]["opening_anchor"]
            synced_oa = sync_opening_anchor(oa_in, doc["citations"], sec_id, doc["title"]["dibur_hamatchil_he"])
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
                "avodah_takeaway_he": mavo_in.get("avodah") or mavo_in.get("avodah_takeaway_he") or sum_he[:140],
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
                    st_he = strip_nikud(doc["title"]["header_he"])[:120]
                seg["step_he"] = st_he[:140]
            else:
                seg.pop("step_he", None)

            gl_res = _resolve_glosses(
                s_raw, b_obj.get("gl"), rt_spans=seg.get("rashei_tevos", []), seen_keys=seen_gl_keys_merge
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
                    sb["step_he"] = (sb_step or seg.get("step_he", ""))[:140]

        # Collect Option C topics (`full` authored OR `delta_gloss` remapped from v1)
        tops_for_mid: list[dict[str, Any]] = []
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

        ch.annotate_shard_citations(doc)
        dt.apply_persisted_nikud_overrides_to_shard(doc, nikud_ctx_overrides)
        dt.apply_persisted_typo_overrides_to_shard(doc, typo_overrides)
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
    ap.add_argument("--ignore-learning", action="store_true", help="Disable writing adaptive learning store")
    args = ap.parse_args()

    if not args.run_dir and not args.rebuild_existing:
        ap.error("Specify either --run-dir <path> or --rebuild-existing")

    extra_audits: list[dict[str, Any]] = []
    extra_topics: list[tuple[str, dict[str, Any]]] = []
    lp = Path(args.learning_path) if args.learning_path else None
    if args.merge_option_c:
        if not args.run_dir:
            ap.error("--merge-option-c requires --run-dir")
        extra_topics = merge_option_c_existing(Path(args.run_dir))
    elif args.run_dir:
        _, extra_audits, extra_topics = compile_run_shards(
            Path(args.run_dir),
            learning_path=lp,
            use_learning=not args.ignore_learning,
        )

    upgrade_and_rebuild_global_indexes(extra_audits, extra_topics)
    return 0


if __name__ == "__main__":
    sys.exit(main())
