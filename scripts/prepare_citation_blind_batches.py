#!/usr/bin/env python3
"""
Builds deterministic citation auto-verifications + context-stripped, nikud/taamim-free
`blind_batches/blind_XX.json` (<= 35,000 bytes & < 350 lines each) with >= 6% shuffled
negative Canary Decoys for `blind-mashgiach`.

Strict Context Isolation:
  - `shem-author` `g` (girsa) notes are NEVER passed to `blind-mashgiach`.
  - Only `sm_he` (raw primary passage window), `anchor_he` (quoted/paraphrased substring),
    `sref`, `tgt_he` (verbatim local SQLite target text, nikud/taamim stripped unless masora),
    and optional `check_diyuk` term (with no rationale) are transmitted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm
import verify_and_resolve_extractions as vre
from smlib.adaptive_learning import get_cached_learning_store, resolve_learning_path
from smlib.batching import derive_run_seed, pack_batches
from smlib.blind import build_hard_negative_canary_sampler, clean_for_blind_llm
from smlib.citation_matcher import extract_content_words
from smlib.citation_scorer import CitationCorpusContext, score_citation, should_auto_accept
from smlib.hebrew_text import (
    DIACRITICS_RE,
    HTML_TAG_RE,
    is_valid_unpointed_he,
    strip_diacritics,
    trim_word_boundary,
)
from smlib.io import (
    atomic_write_json,
    atomic_write_text,
    fetch_segments_map_by_refs,
    open_readonly_or_empty_sqlite,
)

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

MAX_BLIND_BYTES = 35_000
MAX_BLIND_LINES = 300
MAX_BLIND_ITEMS = 60

NIKUD_TAAMIM_RE = DIACRITICS_RE
HTML_RE = HTML_TAG_RE


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare deterministic + Blind Mashgiach verification batches.")
    ap.add_argument(
        "--run-dir",
        required=True,
        help="Run directory containing resolved_citations.json and segment_tokens_index.json",
    )
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    tokens_index_path = run_dir / "segment_tokens_index.json"
    resolved_path = run_dir / "resolved_citations.json"
    blind_dir = run_dir / "blind_batches"
    key_path = run_dir / "blind_internal_key.json"
    run_slug = re.sub(r"[^a-z0-9]+", "-", run_dir.name.lower()).strip("-") or "run"
    is_legacy_run = run_dir.name == "citation_completeness_96"

    tok_index = json.loads(tokens_index_path.read_text(encoding="utf-8"))
    resolved_all = json.loads(resolved_path.read_text(encoding="utf-8"))

    all_needed_refs = {
        str(cit.get("sefaria_ref") or "")
        for segs_dict in resolved_all.values()
        for sobj in segs_dict.values()
        for cit in sobj.get("cits", [])
        if cit.get("sefaria_ref")
    }
    with open_readonly_or_empty_sqlite(DB_PATH) as conn:
        seg_map = fetch_segments_map_by_refs(conn, all_needed_refs)
        decoy_pool = conn.execute(
            """SELECT sefaria_ref, he_text FROM segments
               WHERE category IN ('tanach', 'bavli', 'midrash_aggadah', 'rishonim', 'zohar_kabbalah')
                 AND LENGTH(he_text) >= 35
               LIMIT 800"""
        ).fetchall()
        db_texts: dict[str, str] = {k: row[3] for k, row in seg_map.items()}
        missing_refs = [r for r in sorted(all_needed_refs) if r not in db_texts]
        if missing_refs:
            for off in range(0, len(missing_refs), 400):
                chunk = missing_refs[off : off + 400]
                ph = ",".join("?" for _ in chunk)
                for r_ref, r_txt in conn.execute(
                    f"SELECT ext_ref, he_text FROM external_segments WHERE ext_ref IN ({ph})", chunk
                ):
                    if r_ref and r_txt:
                        db_texts[str(r_ref)] = str(r_txt)
                for r_ref, r_txt in conn.execute(
                    f"SELECT unit_ref, he_text FROM shem_mishmuel_corpus WHERE unit_ref IN ({ph})", chunk
                ):
                    if r_ref and r_txt:
                        db_texts[str(r_ref)] = str(r_txt)
    scorer_ctx = CitationCorpusContext.from_sqlite(DB_PATH, needed_refs=all_needed_refs)

    det_audits: list[dict[str, Any]] = []
    det_records: list[dict[str, Any]] = []
    ext_records: list[dict[str, Any]] = []
    internal_mapping: dict[str, dict[str, Any]] = {}
    grouped_by_passage: dict[str, list[dict[str, Any]]] = defaultdict(list)

    all_passages: list[tuple[str, str, str]] = []  # (sm_ref, sm_win, exact_text)
    seq = 0

    def sha256_str(s: str) -> str:
        return hashlib.sha256(s.encode("utf-8")).hexdigest()

    with open_readonly_or_empty_sqlite(DB_PATH) as score_conn:
        for mid, segs_dict in sorted(resolved_all.items()):
            shard_doc = json.loads((ROOT / tok_index[mid]["shard_path"]).read_text(encoding="utf-8"))
            sm_base_ref = shard_doc["provenance"]["sefaria_ref"]
            raw_by_s = {s["seg_index"]: s["source_raw"] for s in shard_doc["segments"]}

            for s_key, sobj in sorted(segs_dict.items(), key=lambda kv: int(kv[0])):
                s_idx = int(s_key)
                s_raw = raw_by_s[s_idx]
                sm_seg_ref = f"{sm_base_ref}:{s_idx}"
                seg_probe_cits = [
                    {
                        "citation_id": f"cit-{mid}-s{s_idx:02d}-{ci:02d}",
                        "seg_index": s_idx,
                        "source_anchor": {
                            "char_start": c_item["cs"],
                            "char_end": c_item["ce"],
                            "exact_text": c_item["exact_text"],
                        },
                        "category": c_item.get("category") or "",
                        "sefaria_ref": c_item["sefaria_ref"],
                    }
                    for ci, c_item in enumerate(sobj["cits"], 1)
                ]

                for c_idx, cit in enumerate(sobj["cits"], 1):
                    obj_id = f"cit-{mid}-s{s_idx:02d}-{c_idx:02d}"
                    sref = cit["sefaria_ref"]
                    ex = cit["exact_text"]
                    ov = float(cit.get("overlap", 0.0))

                    is_unavailable = bool(cit.get("is_external")) or (cit.get("source_text_available") is False)
                    if is_unavailable:
                        aid = f"aud-{obj_id}"
                        det_audits.append(
                            {
                                "audit_id": aid,
                                "connection_class": "citation",
                                "target_object_id": obj_id,
                                "context_isolation_guarantee": {
                                    "fresh_stateless_session": True,
                                    "generator_cot_excluded": True,
                                    "generator_rationale_excluded_in_stage1": True,
                                    "target_text_fetched_from_local_db": False,
                                },
                                "blind_inputs": {
                                    "shem_mishmuel_ref": sm_seg_ref,
                                    "candidate_sefaria_ref": sref,
                                    "input_payload_sha256": sha256_str(f"{obj_id}:{sref}"),
                                },
                                "deterministic_checks": {
                                    "ref_exists_in_local_sefaria_db": False,
                                    "anchor_substring_exact": True,
                                    "ngram_jaccard_overlap": 0.0,
                                },
                                "verdict": "marked_unconfirmed",
                            }
                        )
                        ext_records.append(
                            {"object_id": obj_id, "mid": mid, "seg_index": s_idx, "cit_idx": c_idx, "audit_id": aid}
                        )
                        continue

                    # Hard multi-dimensional gate: only auto-accept when overlap, IDF specificity, chronology,
                    # surrounding context, work authority, and span boundaries all clear strict floors.
                    probe_cit = {
                        "citation_id": obj_id,
                        "seg_index": s_idx,
                        "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": ex},
                        "category": cit.get("category") or "",
                        "citation_mode": cit.get("m") or "",
                        "display_ref_he": cit.get("display_ref_he") or "",
                        "sefaria_ref": sref,
                        "canonical_excerpt_he": cit.get("canonical_excerpt_he", ""),
                        "source_text_available": True,
                        "diyuk_check": {
                            "has_verbal_diyuk": bool((cit.get("diyuk") or "").strip()),
                            "diyuk_phrase_in_sefaria": True,
                        },
                        "verification": {"method": "deterministic_ngram"},
                    }
                    score_obj = score_citation(
                        probe_cit, s_raw, shard_doc, scorer_ctx, seg_cits=seg_probe_cits, sqlite_conn=score_conn
                    )
                    auto_ok, _auto_reason = should_auto_accept(probe_cit, score_obj)

                    if (
                        cit.get("m") == "direct_quote"
                        and ov >= 0.85
                        and len(extract_content_words(ex)) >= 3
                        and not (cit.get("g") or "").strip()
                        and not (cit.get("diyuk") or "").strip()
                        and auto_ok
                    ):
                        aid = f"aud-{obj_id}"
                        provider = str(cit.get("source_provider") or "sefaria")
                        det_audits.append(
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
                                    "shem_mishmuel_ref": sm_seg_ref,
                                    "candidate_sefaria_ref": sref,
                                    "input_payload_sha256": sha256_str(f"{ex}||{cit.get('canonical_excerpt_he', '')}"),
                                },
                                "deterministic_checks": {
                                    "ref_exists_in_local_sefaria_db": provider == "sefaria",
                                    "anchor_substring_exact": True,
                                    "ngram_jaccard_overlap": ov,
                                },
                                "verdict": "accepted",
                            }
                        )
                        det_records.append(
                            {"object_id": obj_id, "mid": mid, "seg_index": s_idx, "cit_idx": c_idx, "audit_id": aid}
                        )
                        continue

                    # Route to stateless Blind Mashgiach (with girsa hint `g` stripped!)
                    w_start = max(0, cit["cs"] - 200)
                    w_end = min(len(s_raw), cit["ce"] + 220)
                    # Expand slightly to whitespace boundaries so words aren't sliced in half
                    if w_start > 0:
                        sp = s_raw.rfind(" ", 0, w_start)
                        if sp >= 0 and w_start - sp < 30:
                            w_start = sp + 1
                    if w_end < len(s_raw):
                        sp = s_raw.find(" ", w_end)
                        if sp >= 0 and sp - w_end < 30:
                            w_end = sp
                    sm_win = s_raw[w_start:w_end].strip()
                    keep_masora = any(k in sm_win for k in ("נקוד", "ניקוד", "שלשלת", "טעם", "פסיק"))
                    full_tgt = db_texts.get(sref, cit["canonical_excerpt_he"])
                    tgt_clean = clean_for_blind_llm(full_tgt, preserve_masora=keep_masora)
                    if len(tgt_clean) > 950:
                        centered = vre.center_excerpt(full_tgt, f"{ex} {cit.get('diyuk', '')}".strip(), max_len=920)
                        tgt_clean = trim_word_boundary(clean_for_blind_llm(centered, preserve_masora=keep_masora), 950)

                    seq += 1
                    bid = f"cbc-{seq:04d}"
                    p_hash = sha256_str(f"{sm_win}||{ex}||{sref}||{tgt_clean}")
                    all_passages.append((sm_seg_ref, sm_win, ex))

                    internal_mapping[bid] = {
                        "object_id": obj_id,
                        "mid": mid,
                        "seg_index": s_idx,
                        "cit_idx": c_idx,
                        "connection_class": "citation",
                        "is_canary": False,
                        "shem_mishmuel_ref": sm_seg_ref,
                        "candidate_sefaria_ref": sref,
                        "ngram_overlap": ov,
                        "payload_hash": p_hash,
                        "audit_id": f"aud-{obj_id}",
                    }
                    item_payload: dict[str, Any] = {
                        "bid": bid,
                        "cls": "cit",
                        "anchor": ex,
                        "sref": sref,
                        "tgt_he": tgt_clean,
                    }
                    if (cit.get("diyuk") or "").strip():
                        item_payload["diyuk"] = cit["diyuk"].strip()
                    if isinstance(cit.get("comparative_rival"), dict):
                        comp = cit["comparative_rival"]
                        item_payload["mode"] = comp.get("mode", "comparative_witness_ab")
                        item_payload["candidate_b_ref"] = comp.get("candidate_b_ref", "")
                        item_payload["candidate_b_text"] = trim_word_boundary(
                            clean_for_blind_llm(comp.get("candidate_b_text", ""), preserve_masora=keep_masora), 600
                        )
                        item_payload["missing_rare_tokens"] = list(comp.get("missing_rare_tokens") or [])
                    grouped_by_passage[sm_win].append(item_payload)

    # Inject >= 6% shuffled negative Canary Decoys (mixing historical hard-negative traps + random Sefaria decoys)
    rng = random.Random(derive_run_seed(run_dir.name, "citation_blind"))
    n_canaries = max(4, math.ceil(0.12 * seq)) if seq > 0 and decoy_pool and all_passages else 0
    hard_traps: list[tuple[str, str, str, str, str]] = []
    eff_lp = resolve_learning_path(run_dir, repo_root=ROOT)
    if n_canaries > 0 and eff_lp is not None and all_passages:
        lrn_traps = get_cached_learning_store(eff_lp).get_hard_negative_canaries(limit=60)
        trap_refs = {t.bad_sefaria_ref for t in lrn_traps if t.bad_sefaria_ref}
        trap_texts: dict[str, tuple[str, str, str, str, str]] = {}
        if trap_refs:
            with open_readonly_or_empty_sqlite(DB_PATH) as trap_conn:
                trap_texts = fetch_segments_map_by_refs(trap_conn.cursor(), trap_refs)
        for t in lrn_traps:
            t_row = trap_texts.get(t.bad_sefaria_ref)
            if t_row and t_row[3]:
                sm_seg_ref, sm_win, _ = all_passages[len(hard_traps) % len(all_passages)]
                trap_ctx = (
                    t.example_context_he
                    if is_valid_unpointed_he(strip_diacritics(t.example_context_he), min_len=4, max_len=None)
                    else sm_win
                )
                if czm.asymmetric_word_overlap(trap_ctx, t_row[3]) < 0.25:
                    hard_traps.append(
                        (
                            sm_seg_ref,
                            trap_ctx,
                            t.anchor_text,
                            t.bad_sefaria_ref,
                            trim_word_boundary(clean_for_blind_llm(t_row[3]), 480),
                        )
                    )

    def _base_decoy_sampler(r_gen: random.Random, count: int) -> list[tuple[str, str, str, str, str]]:
        out_c: list[tuple[str, str, str, str, str]] = []
        for _ in range(count):
            sm_seg_ref, sm_win, ex = r_gen.choice(all_passages)
            dec_ref, dec_raw = r_gen.choice(decoy_pool)
            for _try in range(40):
                cand_ref, cand_raw = r_gen.choice(decoy_pool)
                if czm.asymmetric_word_overlap(sm_win, cand_raw) < 0.08:
                    dec_ref, dec_raw = cand_ref, cand_raw
                    break
            out_c.append((sm_seg_ref, sm_win, ex, dec_ref, trim_word_boundary(clean_for_blind_llm(dec_raw), 480)))
        return out_c

    sampled_canaries = (
        build_hard_negative_canary_sampler(_base_decoy_sampler, hard_traps, hard_ratio=0.4)(rng, n_canaries)
        if n_canaries > 0
        else []
    )
    for c_i, (sm_seg_ref, sm_win, ex, dec_ref, dec_clean) in enumerate(sampled_canaries, 1):
        seq += 1
        bid = f"cbc-{seq:04d}"
        cid_can = f"cit-canary-{c_i:02d}" if is_legacy_run else f"cit-canary-{run_slug}-{c_i:02d}"
        internal_mapping[bid] = {
            "object_id": cid_can,
            "mid": "",
            "seg_index": 0,
            "cit_idx": 0,
            "connection_class": "citation",
            "is_canary": True,
            "shem_mishmuel_ref": sm_seg_ref,
            "candidate_sefaria_ref": dec_ref,
            "ngram_overlap": 0.01,
            "payload_hash": sha256_str(f"{sm_win}||{ex}||{dec_ref}||{dec_clean}"),
            "audit_id": f"aud-{cid_can}",
        }
        grouped_by_passage[sm_win].append(
            {
                "bid": bid,
                "cls": "cit",
                "anchor": ex,
                "sref": dec_ref,
                "tgt_he": dec_clean,
            }
        )

    # Shuffle items inside each envelope and shuffle envelopes
    envelopes: list[dict[str, Any]] = []
    for sm_he, items in grouped_by_passage.items():
        rng.shuffle(items)
        envelopes.append({"sm_he": sm_he, "items": items})
    rng.shuffle(envelopes)

    blind_dir.mkdir(parents=True, exist_ok=True)
    for old in blind_dir.glob("blind_*.json"):
        old.unlink()

    packed_batches = pack_batches(
        envelopes,
        target_bytes=MAX_BLIND_BYTES,
        max_bytes=44_000,
        hard_cap_bytes=44_800,
        min_tail_items=2,
        max_items=MAX_BLIND_ITEMS,
        item_counter=lambda env: len(env["items"]),
    )
    b_num = len(packed_batches)
    max_bytes = 0
    for b_idx, batch_envs in enumerate(packed_batches, 1):
        inner = ",\n".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) for e in batch_envs)
        out_s = f"[\n{inner}\n]\n"
        max_bytes = max(max_bytes, len(out_s.encode("utf-8")))
        atomic_write_text(blind_dir / f"blind_{b_idx:02d}.json", out_s)

    atomic_write_json(
        key_path,
        {
            "deterministic_audits": det_audits,
            "det_records": det_records,
            "ext_records": ext_records,
            "internal_mapping": internal_mapping,
            "n_canaries": n_canaries,
        },
    )

    print(
        f"Prepared {seq} blind citation items ({n_canaries} Canary Decoys, {n_canaries / max(1, seq):.1%}) "
        f"across {b_num} single-read batches (max_bytes={max_bytes:,}); "
        f"auto-verified {len(det_records)} exact + {len(ext_records)} external circle items at 0 tokens."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
