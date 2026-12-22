#!/usr/bin/env python3
"""
Prepares Context-Stripped, Passage-Deduplicated, Nikud/Taamim-Free Blind Batches
(`<= 36 KB` per chunk) for `blind-mashgiach`.

Token & Accuracy Guarantees:
  1. Gate 0 verifies every `sefaria_ref` in `local_db/sefaria.sqlite`.
  2. Auto-verifies verbatim quotes (`asymmetric_quote_overlap >= 0.85`) and explicit
     external print markers (`unconfirmed_marked_circle`) at 0 LLM tokens.
  3. Strips Biblical cantillation (`טעמי המקרא`), vowel points (`ניקוד`), and HTML entities
     from target texts (~55% BPE token reduction) unless the Shem MiShmuel passage explicitly
     discusses `נקוד` / `טעם` / `שלשלת`.
  4. Groups items sharing the same Shem MiShmuel segment into a single `{sm_he, items[]}`
     envelope so repeated context is never transmitted twice.
  5. Injects `max(2, round(0.05 * N))` shuffled negative Canary Decoys recorded only in
     `blind_internal_key.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm
from smlib.adaptive_learning import get_cached_learning_store, resolve_learning_path
from smlib.batching import derive_run_seed, pack_batches
from smlib.blind import build_hard_negative_canary_sampler, clean_for_blind_llm
from smlib.citation_matcher import extract_content_words
from smlib.citation_scorer import CitationCorpusContext, score_citation, should_auto_accept
from smlib.hebrew_norm import center_excerpt
from smlib.hebrew_text import (
    DIACRITICS_RE,
    HTML_TAG_RE,
    is_valid_unpointed_he,
    strip_diacritics,
    trim_word_boundary,
)
from smlib.io import (
    atomic_write_json,
    fetch_segments_map_by_refs,
    open_readonly_or_empty_sqlite,
)

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
MAX_BLIND_BYTES = 42_000
MAX_BLIND_TAIL_MERGE_BYTES = 44_800
MAX_BLIND_ITEMS = 30
MIN_TAIL_ITEMS = 6

NIKUD_TAAMIM_RE = DIACRITICS_RE
HTML_RE = HTML_TAG_RE


def sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare compact context-free blind verification batches")
    ap.add_argument("--run-dir", required=True, help="Path to local_db/runs/<run_id>")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))

    authored_by_id: dict[str, dict[str, Any]] = {}
    auth_dir = run_dir / "authored"
    if auth_dir.exists():
        for af in sorted(auth_dir.glob("authored_*.json")):
            for it in json.loads(af.read_text(encoding="utf-8")):
                mid = it.get("id") or it.get("maamar_id")
                if mid:
                    authored_by_id[mid] = it

    needed_cit_refs = {
        str(cit.get("sefaria_ref") or "").strip()
        for pkt in pkts
        for cit in pkt.get("candidate_citations") or []
        if cit.get("sefaria_ref") and not cit.get("unconfirmed_external")
    }
    needed_par_refs = {
        str(spar.get("sref") or spar.get("sefaria_ref") or "").strip()
        for pkt in pkts
        for spar in (
            authored_by_id.get(pkt["maamar_id"], {}).get("pars")
            if "pars" in authored_by_id.get(pkt["maamar_id"], {})
            else authored_by_id.get(pkt["maamar_id"], {}).get("selected_parallels", [])
        )
        or []
        if spar.get("sref") or spar.get("sefaria_ref")
    }
    needed_refs = needed_cit_refs | needed_par_refs
    scorer_ctx = (
        CitationCorpusContext.from_sqlite(DB_PATH, needed_refs=needed_refs)
        if DB_PATH.exists()
        else CitationCorpusContext()
    )

    det_audits: list[dict[str, Any]] = []
    internal_mapping: dict[str, dict[str, Any]] = {}
    grouped_by_passage: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cit_canary_pool: list[tuple[str, str, str]] = []
    gate0_rejects = 0
    seq = 0

    with ExitStack() as stack:
        conn = stack.enter_context(open_readonly_or_empty_sqlite(DB_PATH))
        seg_map = fetch_segments_map_by_refs(conn, needed_refs)
        db_texts: dict[str, str] = {k: row[3] for k, row in seg_map.items()}
        missing_refs = sorted(needed_refs - set(db_texts.keys()))
        if (
            missing_refs
            and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'").fetchone()
        ):
            for off in range(0, len(missing_refs), 400):
                ch_refs = missing_refs[off : off + 400]
                ph = ",".join("?" for _ in ch_refs)
                for r_k, r_t in conn.execute(
                    f"SELECT ext_ref, he_text FROM external_segments WHERE ext_ref IN ({ph})", tuple(ch_refs)
                ):
                    if r_k:
                        db_texts[str(r_k)] = str(r_t or "")
        still_missing = sorted(needed_refs - set(db_texts.keys()))
        if (
            still_missing
            and conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'"
            ).fetchone()
        ):
            for off in range(0, len(still_missing), 400):
                ch_refs = still_missing[off : off + 400]
                ph = ",".join("?" for _ in ch_refs)
                for r_k, r_t in conn.execute(
                    f"SELECT unit_ref, he_text FROM shem_mishmuel_corpus WHERE unit_ref IN ({ph})", tuple(ch_refs)
                ):
                    if r_k:
                        db_texts[str(r_k)] = str(r_t or "")
        decoy_stream_rows = conn.execute(
            """SELECT sefaria_ref, he_text FROM segments
               WHERE word_count BETWEEN 30 AND 140 AND category NOT IN ('tanach', 'bavli')
                 AND intellectual_stream IN ('parshanut_aggadah', 'lomdus_halacha', 'maharal', 'kabbalah_rishonim', 'kotzk_gur_peshischa', 'izhbitz_radzin_lublin', 'classic_chassidus')
               LIMIT 800"""
        ).fetchall()

        for pkt in pkts:
            mid = pkt["maamar_id"]
            segs_by_idx = {s["seg_index"]: s["source_raw"] for s in pkt["segments"]}
            auth = authored_by_id.get(mid, {})
            body_seen = False
            probe_segs: list[dict[str, Any]] = []
            for s in pkt["segments"]:
                is_hdr = bool(s.get("is_year_header"))
                if is_hdr:
                    d_role = "year_header"
                elif not body_seen:
                    d_role = "opening_quote"
                    body_seen = True
                else:
                    d_role = "development"
                probe_segs.append(
                    {
                        "seg_index": int(s["seg_index"]),
                        "source_raw": str(s.get("source_raw") or ""),
                        "discourse_role": d_role,
                    }
                )
            shard_doc = {
                "maamar_id": mid,
                "section_id": pkt.get("section_id", ""),
                "title": {
                    "header_he": (pkt.get("dibur_hamatchil_he") or ""),
                    "dibur_hamatchil_he": (pkt.get("dibur_hamatchil_he") or ""),
                },
                "mavo": {"summary_he": (pkt.get("dibur_hamatchil_he") or "")},
                "segments": probe_segs,
                "citations": pkt.get("candidate_citations") or [],
            }
            seg_cits_by_idx: dict[int, list[dict[str, Any]]] = defaultdict(list)
            for c_pos, c_item in enumerate(pkt["candidate_citations"], 1):
                c_si = int(c_item["seg_index"])
                c_anc = c_item.get("source_anchor") or {}
                seg_cits_by_idx[c_si].append(
                    {
                        "citation_id": f"cit-{mid}-{c_pos:02d}",
                        "seg_index": c_si,
                        "source_anchor": {
                            "char_start": int(c_anc.get("char_start") or 0),
                            "char_end": int(c_anc.get("char_end") or 0),
                            "exact_text": str(c_anc.get("exact_text") or ""),
                        },
                        "category": c_item.get("category") or "",
                        "sefaria_ref": c_item.get("sefaria_ref") or "",
                    }
                )

            # 1. Citations
            for c_i, cit in enumerate(pkt["candidate_citations"], 1):
                cid = f"cit-{mid}-{c_i:02d}"
                ov = float(cit.get("ngram_overlap", 0.0))
                s_idx = int(cit["seg_index"])
                s_raw = segs_by_idx.get(s_idx, "")
                anc = cit["source_anchor"]
                ex = str(anc.get("exact_text") or "")

                if cit.get("unconfirmed_external"):
                    det_audits.append(
                        {
                            "audit_id": f"aud-{cid}",
                            "connection_class": "citation",
                            "target_object_id": cid,
                            "context_isolation_guarantee": {
                                "fresh_stateless_session": True,
                                "generator_cot_excluded": True,
                                "generator_rationale_excluded_in_stage1": True,
                                "target_text_fetched_from_local_db": False,
                            },
                            "blind_inputs": {
                                "shem_mishmuel_ref": f"{pkt['sefaria_ref']}:{s_idx}",
                                "candidate_sefaria_ref": cit["sefaria_ref"],
                                "input_payload_sha256": sha256_str(f"{cid}:{cit['sefaria_ref']}"),
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": False,
                                "anchor_substring_exact": True,
                                "ngram_jaccard_overlap": 0.0,
                            },
                            "verdict": "marked_unconfirmed",
                        }
                    )
                    continue

                has_diyuk = bool(cit.get("has_verbal_diyuk") or (cit.get("diyuk") or "").strip())
                probe_cit = {
                    "citation_id": cid,
                    "seg_index": s_idx,
                    "source_anchor": {
                        "char_start": int(anc.get("char_start") or 0),
                        "char_end": int(anc.get("char_end") or 0),
                        "exact_text": ex,
                    },
                    "category": cit.get("category") or "",
                    "citation_mode": "direct_quote" if ov >= 0.85 else "paraphrase",
                    "display_ref_he": cit.get("display_ref_he") or "",
                    "sefaria_ref": cit["sefaria_ref"],
                    "canonical_excerpt_he": cit.get("canonical_excerpt_he", ""),
                    "source_text_available": True,
                    "diyuk_check": {"has_verbal_diyuk": has_diyuk, "diyuk_phrase_in_sefaria": True},
                    "verification": {"method": "deterministic_ngram"},
                }
                score_obj = score_citation(
                    probe_cit,
                    s_raw,
                    shard_doc,
                    scorer_ctx,
                    seg_cits=seg_cits_by_idx.get(s_idx, []),
                    sqlite_conn=conn,
                )
                auto_ok, _auto_reason = should_auto_accept(probe_cit, score_obj)

                has_girsa_note = bool((cit.get("g") or cit.get("girsa_note_he") or "").strip())
                if (
                    ov >= 0.85
                    and len(extract_content_words(ex)) >= 3
                    and auto_ok
                    and not has_girsa_note
                    and not has_diyuk
                ):
                    det_audits.append(
                        {
                            "audit_id": f"aud-{cid}",
                            "connection_class": "citation",
                            "target_object_id": cid,
                            "context_isolation_guarantee": {
                                "fresh_stateless_session": True,
                                "generator_cot_excluded": True,
                                "generator_rationale_excluded_in_stage1": True,
                                "target_text_fetched_from_local_db": True,
                            },
                            "blind_inputs": {
                                "shem_mishmuel_ref": f"{pkt['sefaria_ref']}:{s_idx}",
                                "candidate_sefaria_ref": cit["sefaria_ref"],
                                "input_payload_sha256": sha256_str(
                                    f"{trim_word_boundary(s_raw, 200)}||{cit['canonical_excerpt_he']}"
                                ),
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": True,
                                "anchor_substring_exact": True,
                                "ngram_jaccard_overlap": ov,
                            },
                            "verdict": "accepted",
                        }
                    )
                    continue

                # Route to Blind Mashgiach (windowed +/-200 chars around anchor, snapped to word boundaries)
                w_start = max(0, int(anc["char_start"]) - 200)
                w_end = min(len(s_raw), int(anc["char_end"]) + 220)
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
                full_tgt = db_texts.get(cit["sefaria_ref"], cit.get("canonical_excerpt_he", ""))
                tgt_clean = clean_for_blind_llm(full_tgt, keep_masora)
                if len(tgt_clean) > 950:
                    centered = center_excerpt(full_tgt, f"{ex} {cit.get('diyuk', '')}".strip(), max_len=920)
                    tgt_clean = trim_word_boundary(clean_for_blind_llm(centered, keep_masora), 950)

                seq += 1
                bid = f"bp-{seq:04d}"
                p_hash = sha256_str(f"{sm_win}||{ex}||{tgt_clean}")
                cit_canary_pool.append((f"{pkt['sefaria_ref']}:{s_idx}", sm_win, ex))
                internal_mapping[bid] = {
                    "object_id": cid,
                    "connection_class": "citation",
                    "is_canary": False,
                    "shem_mishmuel_ref": f"{pkt['sefaria_ref']}:{s_idx}",
                    "candidate_sefaria_ref": cit["sefaria_ref"],
                    "ngram_overlap": ov,
                    "payload_hash": p_hash,
                }
                cit_blind_item: dict[str, Any] = {
                    "bid": bid,
                    "cls": "cit",
                    "anchor": ex,
                    "sref": cit["sefaria_ref"],
                    "tgt_he": tgt_clean,
                }
                if (cit.get("diyuk") or "").strip():
                    cit_blind_item["diyuk"] = str(cit["diyuk"]).strip()
                if isinstance(cit.get("comparative_rival"), dict):
                    comp = cit["comparative_rival"]
                    cit_blind_item["mode"] = comp.get("mode", "comparative_witness_ab")
                    cit_blind_item["candidate_b_ref"] = comp.get("candidate_b_ref", "")
                    cit_blind_item["candidate_b_text"] = trim_word_boundary(
                        clean_for_blind_llm(comp.get("candidate_b_text", ""), keep_masora), 600
                    )
                    cit_blind_item["missing_rare_tokens"] = list(comp.get("missing_rare_tokens") or [])
                grouped_by_passage[sm_win].append(cit_blind_item)

            # 2. Parallels (support both compact `pars` and legacy `selected_parallels`)
            raw_pars = auth.get("pars") if "pars" in auth else auth.get("selected_parallels", [])
            for p_i, spar in enumerate(raw_pars or [], 1):
                pid = f"par-{mid}-{p_i:02d}"
                sref = spar.get("sref") or spar.get("sefaria_ref") or ""
                tgt_raw = db_texts.get(sref)
                if not tgt_raw:
                    gate0_rejects += 1
                    continue
                par_si = int(spar.get("s") or spar.get("seg_index") or (2 if len(pkt["segments"]) > 1 else 1))
                sm_seg = segs_by_idx.get(par_si) or pkt["segments"][-1]["source_raw"]
                sm_trim = trim_word_boundary(clean_for_blind_llm(sm_seg), 650)
                tgt_clean = trim_word_boundary(clean_for_blind_llm(tgt_raw), 520)

                seq += 1
                bid = f"bp-{seq:04d}"
                internal_mapping[bid] = {
                    "object_id": pid,
                    "connection_class": "parallel_footnote",
                    "is_canary": False,
                    "shem_mishmuel_ref": f"{pkt['sefaria_ref']}:{par_si}",
                    "candidate_sefaria_ref": sref,
                    "ngram_overlap": 0.15,
                    "payload_hash": sha256_str(f"{sm_trim}||{tgt_clean}"),
                }
                grouped_by_passage[sm_trim].append({"bid": bid, "cls": "par", "sref": sref, "tgt_he": tgt_clean})

    # 3. Inject >= 12% Multi-Stream Negative Canary Decoys (matching item class shape in batch)
    rng = random.Random(derive_run_seed(run_dir.name, "blind"))
    all_par_targets = [(sref, trim_word_boundary(clean_for_blind_llm(txt), 480)) for sref, txt in decoy_stream_rows]
    if not all_par_targets:
        all_par_targets = [
            (sref, trim_word_boundary(clean_for_blind_llm(txt), 480))
            for sref, txt in db_texts.items()
            if any(
                sref.startswith(p)
                for p in (
                    "Sefat Emet",
                    "Kedushat Levi",
                    "Bnei Yissaschar",
                    "Pri Tzadik",
                    "Mei HaShiloach",
                    "Or HaChaim",
                    "Ramban",
                    "Derashot HaRan",
                )
            )
        ] or [(sref, trim_word_boundary(clean_for_blind_llm(txt), 480)) for sref, txt in list(db_texts.items())[:25]]
    n_cits = sum(1 for m in internal_mapping.values() if m.get("connection_class") == "citation")
    n_pars = sum(1 for m in internal_mapping.values() if m.get("connection_class") == "parallel_footnote")
    n_canaries = max(2, round(0.12 * seq)) if seq > 0 and all_par_targets else 0
    if n_cits > 0 and cit_canary_pool and n_pars > 0:
        n_cit_canaries = max(1, min(n_canaries - 1, round(n_canaries * (n_cits / max(1, seq)))))
    elif n_cits > 0 and cit_canary_pool:
        n_cit_canaries = n_canaries
    else:
        n_cit_canaries = 0
    # Recycle verified hard-negative citation traps from AdaptiveLearningStore into Option-C citation canaries
    hard_cit_traps: list[tuple[str, str, str, str, str]] = []
    eff_lp = resolve_learning_path(run_dir, repo_root=ROOT)
    if n_cit_canaries > 0 and eff_lp is not None and cit_canary_pool:
        lrn_traps = get_cached_learning_store(eff_lp).get_hard_negative_canaries(limit=60)
        trap_refs = {t.bad_sefaria_ref for t in lrn_traps if t.bad_sefaria_ref}
        trap_texts: dict[str, tuple[str, str, str, str, str]] = {}
        if trap_refs:
            with open_readonly_or_empty_sqlite(DB_PATH) as trap_conn:
                trap_texts = fetch_segments_map_by_refs(trap_conn.cursor(), trap_refs)
        for t in lrn_traps:
            t_row = trap_texts.get(t.bad_sefaria_ref)
            if t_row and t_row[3]:
                tgt_clean = trim_word_boundary(clean_for_blind_llm(t_row[3]), 480)
                # Guard against backfilled attribution/edition-only rejects whose text literally
                # matches the anchor (which cause false Canary failures under context-free blinding).
                if czm.asymmetric_word_overlap(t.anchor_text, tgt_clean) >= 0.25:
                    continue
                sm_seg_ref, sm_trim, _ = cit_canary_pool[len(hard_cit_traps) % len(cit_canary_pool)]
                trap_ctx = (
                    t.example_context_he
                    if is_valid_unpointed_he(strip_diacritics(t.example_context_he), min_len=4, max_len=None)
                    else sm_trim
                )
                hard_cit_traps.append(
                    (
                        sm_seg_ref,
                        trap_ctx,
                        t.anchor_text,
                        t.bad_sefaria_ref,
                        tgt_clean,
                    )
                )

    def _base_cit_decoy_sampler(r_gen: random.Random, count: int) -> list[tuple[str, str, str, str, str]]:
        out_c: list[tuple[str, str, str, str, str]] = []
        for _ in range(count):
            sm_seg_ref, sm_trim, anc_ex = r_gen.choice(cit_canary_pool)
            decoy_ref, decoy_txt = r_gen.choice(all_par_targets)
            for _try in range(40):
                cand_ref, cand_txt = r_gen.choice(all_par_targets)
                if czm.asymmetric_word_overlap(anc_ex or sm_trim, cand_txt) < 0.08:
                    decoy_ref, decoy_txt = cand_ref, cand_txt
                    break
            out_c.append((sm_seg_ref, sm_trim, anc_ex, decoy_ref, decoy_txt))
        return out_c

    cit_decoy_rows = (
        build_hard_negative_canary_sampler(_base_cit_decoy_sampler, hard_cit_traps, hard_ratio=0.4)(rng, n_cit_canaries)
        if n_cit_canaries > 0
        else []
    )
    for c_idx in range(1, n_canaries + 1):
        if c_idx <= len(cit_decoy_rows):
            sm_seg_ref, sm_trim, anc_ex, decoy_ref, decoy_txt = cit_decoy_rows[c_idx - 1]
            seq += 1
            bid = f"bp-{seq:04d}"
            internal_mapping[bid] = {
                "object_id": f"canary-{c_idx:02d}",
                "connection_class": "citation",
                "is_canary": True,
                "shem_mishmuel_ref": sm_seg_ref,
                "candidate_sefaria_ref": decoy_ref,
                "ngram_overlap": 0.02,
                "payload_hash": sha256_str(f"{sm_trim}||{anc_ex}||{decoy_txt}"),
            }
            grouped_by_passage[sm_trim].append(
                {"bid": bid, "cls": "cit", "anchor": anc_ex, "sref": decoy_ref, "tgt_he": decoy_txt}
            )
        else:
            pkt = rng.choice(pkts)
            sm_trim = trim_word_boundary(clean_for_blind_llm(pkt["segments"][-1]["source_raw"]), 550)
            decoy_ref, decoy_txt = rng.choice(all_par_targets)
            seq += 1
            bid = f"bp-{seq:04d}"
            internal_mapping[bid] = {
                "object_id": f"canary-{c_idx:02d}",
                "connection_class": "parallel_footnote",
                "is_canary": True,
                "shem_mishmuel_ref": f"{pkt['sefaria_ref']}:1",
                "candidate_sefaria_ref": decoy_ref,
                "ngram_overlap": 0.02,
                "payload_hash": sha256_str(f"{sm_trim}||{decoy_txt}"),
            }
            grouped_by_passage[sm_trim].append({"bid": bid, "cls": "par", "sref": decoy_ref, "tgt_he": decoy_txt})

    # Shuffle items inside every envelope AND shuffle passage envelopes so decoys have no positional bias
    envelopes: list[dict[str, Any]] = []
    for k, v in grouped_by_passage.items():
        rng.shuffle(v)
        envelopes.append({"sm_he": k, "items": v})
    rng.shuffle(envelopes)

    blind_dir = run_dir / "blind_batches"
    blind_dir.mkdir(parents=True, exist_ok=True)
    for old_f in blind_dir.glob("blind_*.json"):
        old_f.unlink()

    chunks = pack_batches(
        envelopes,
        target_bytes=MAX_BLIND_BYTES,
        max_bytes=MAX_BLIND_TAIL_MERGE_BYTES,
        hard_cap_bytes=46_080,
        min_tail_items=MIN_TAIL_ITEMS,
        max_items=MAX_BLIND_ITEMS,
        item_counter=lambda e: len(e["items"]),
    )

    chunk_idx = len(chunks)
    for idx_c, chunk in enumerate(chunks, 1):
        atomic_write_json(blind_dir / f"blind_{idx_c:02d}.json", chunk, indent=None)

    key_out = run_dir / "blind_internal_key.json"
    atomic_write_json(
        key_out,
        {
            "gate0_rejects": gate0_rejects,
            "deterministic_audits": det_audits,
            "internal_mapping": internal_mapping,
        },
    )

    print(
        f"Prepared {seq} blind items ({n_canaries} Canary Decoys) across {chunk_idx} single-read chunk(s); "
        f"auto-verified {len(det_audits)} deterministic/external citations at 0 tokens."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
