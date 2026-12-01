#!/usr/bin/env python3
"""
Validates `shem-author` extraction outputs, builds targeted `retry_cbatch_*.json`
files on missing/malformed segments, resolves & normalizes Sefaria references against
`local_db/sefaria.sqlite` (with sibling sub-segment & FTS5 off-by-one verse rescue),
and emits `resolved_citations.json` + `missing_srefs.json`.

Usage:
  python scripts/verify_and_resolve_extractions.py --stage check-extract
  python scripts/verify_and_resolve_extractions.py --stage resolve-refs
"""

from __future__ import annotations

import argparse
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

import citation_zone_matcher as czm  # noqa: E402
import external_source_resolver as esr  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402

RUN_DIR = ROOT / "local_db" / "runs" / "citation_completeness_96"
BATCHES_DIR = RUN_DIR / "extract_batches"
RETRY_DIR = RUN_DIR / "retry_extract_batches"
EXTRACTED_DIR = RUN_DIR / "extracted"
TOKENS_INDEX_PATH = RUN_DIR / "segment_tokens_index.json"
NORMALIZED_PATH = RUN_DIR / "normalized_extractions.json"
MISSING_SREFS_PATH = RUN_DIR / "missing_srefs.json"
REF_MAP_PATH = RUN_DIR / "ref_resolution_map.json"
RESOLVED_PATH = RUN_DIR / "resolved_citations.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

MAX_RETRY_BYTES = 39_000

VALID_MODES = {"direct_quote", "paraphrase", "explicit_locus", "implicit_allusion", "composite_quote"}

# Explicit cue tokens where an unlinked zone strongly implies a missed citation
STRICT_EXPLICIT_KINDS = {"rashi", "ramban", "tosafot", "rambam", "yerushalmi", "zohar", "maharal"}


def ref_aliases(sref: str) -> list[str]:
    return ftr.ref_aliases(sref)


def snap_word_span(tokens: list[dict[str, Any]], w0: int, w1: int, sw: str = "", ew: str = "") -> tuple[int, int] | None:
    n = len(tokens)
    if n == 0 or not isinstance(w0, int) or not isinstance(w1, int):
        return None
    if w0 < 0 or w1 >= n or w0 > w1:
        return None

    def _clean_tok(s: str) -> str:
        return czm.strip_nikud(s or "").strip(".,;:?!()[]\"'׳״")

    sw_c = _clean_tok(sw)
    ew_c = _clean_tok(ew)

    if sw_c and _clean_tok(tokens[w0]["raw"]) != sw_c:
        for delta in (-1, 1, -2, 2):
            cand = w0 + delta
            if 0 <= cand <= w1 and _clean_tok(tokens[cand]["raw"]) == sw_c:
                w0 = cand
                break
    if ew_c and _clean_tok(tokens[w1]["raw"]) != ew_c:
        for delta in (1, -1, 2, -2):
            cand = w1 + delta
            if w0 <= cand < n and _clean_tok(tokens[cand]["raw"]) == ew_c:
                w1 = cand
                break

    if w0 > w1:
        return None
    return w0, w1


def center_excerpt(target_he: str, query_text: str, max_len: int = 560) -> str:
    txt = re.sub(r"<[^>]+>", "", target_he or "").replace("&nbsp;", " ").strip()
    if len(txt) <= max_len:
        return txt
    expanded_q = rtr.expand_unambiguous_acronyms_for_search(query_text)
    q_words = [
        czm.skeleton_vav_yod(w)
        for w in czm.norm_cons(expanded_q).split()
        if len(w) >= 2 and w not in czm.STOPWORDS_HE
    ]
    q_words = [w for w in q_words if w]
    if not q_words:
        return txt[:max_len]
    # Find best window of length <= max_len in txt favoring contiguous 2-word shingles + content words
    q_bi = [f"{q_words[i]} {q_words[i + 1]}" for i in range(len(q_words) - 1)]
    q_set = set(q_words)
    words_in_t = [(m.start(), czm.skeleton_vav_yod(czm.norm_cons(m.group(0)))) for m in re.finditer(r"\S+", txt)]
    best_pos = 0
    best_score = -1
    for pos_c, w_c in words_in_t:
        if w_c in q_set:
            cand_start = max(0, min(pos_c - 60, len(txt) - max_len))
            win_skel = czm.skeleton_vav_yod(czm.norm_cons(txt[cand_start : cand_start + max_len]))
            bi_hits = sum(1 for bg in q_bi if bg in win_skel)
            w_hits = len(q_set & set(win_skel.split()))
            score = 3 * bi_hits + w_hits
            if score > best_score:
                best_score = score
                best_pos = cand_start
    # Snap start to whitespace boundary
    if best_pos > 0:
        sp = txt.rfind(" ", 0, best_pos)
        best_pos = (sp + 1) if sp >= 0 else best_pos
    slice_t = txt[best_pos : best_pos + max_len]
    if best_pos + max_len < len(txt):
        sp_end = slice_t.rfind(" ")
        if sp_end > max_len // 2:
            slice_t = slice_t[:sp_end]
    prefix = "..." if best_pos > 0 else ""
    suffix = "..." if (best_pos + len(slice_t)) < len(txt) else ""
    return f"{prefix}{slice_t.strip()}{suffix}".strip()


def configure_run_dir(run_dir: Path) -> None:
    global RUN_DIR, BATCHES_DIR, RETRY_DIR, EXTRACTED_DIR, TOKENS_INDEX_PATH, NORMALIZED_PATH, MISSING_SREFS_PATH, REF_MAP_PATH, RESOLVED_PATH
    RUN_DIR = run_dir
    BATCHES_DIR = RUN_DIR / "extract_batches"
    RETRY_DIR = RUN_DIR / "retry_extract_batches"
    EXTRACTED_DIR = RUN_DIR / "extracted"
    TOKENS_INDEX_PATH = RUN_DIR / "segment_tokens_index.json"
    NORMALIZED_PATH = RUN_DIR / "normalized_extractions.json"
    MISSING_SREFS_PATH = RUN_DIR / "missing_srefs.json"
    REF_MAP_PATH = RUN_DIR / "ref_resolution_map.json"
    RESOLVED_PATH = RUN_DIR / "resolved_citations.json"


def load_all_extracted() -> dict[tuple[str, int], dict[str, Any]]:
    by_seg: dict[tuple[str, int], dict[str, Any]] = {}
    if not EXTRACTED_DIR.exists():
        return by_seg
    files = sorted(f for f in EXTRACTED_DIR.glob("cextracted_*.json") if not f.name.startswith("cextracted_retry_"))
    files.extend(sorted(EXTRACTED_DIR.glob("cextracted_retry_*.json")))
    for ef in files:
        try:
            arr = json.loads(ef.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"ERROR parsing {ef.name}: {e}")
            continue
        if not isinstance(arr, list):
            print(f"ERROR: {ef.name} is not a JSON list")
            continue
        for item in arr:
            mid = item.get("id")
            if not mid:
                continue
            for seg in item.get("segs", []):
                s_idx = seg.get("s")
                if isinstance(s_idx, int):
                    by_seg[(mid, s_idx)] = seg
    return by_seg


def run_check_extract() -> int:
    tok_index = json.loads(TOKENS_INDEX_PATH.read_text(encoding="utf-8"))
    by_seg = load_all_extracted()

    # Load input batch segment objects for building targeted retry batches
    orig_seg_inputs: dict[tuple[str, int], tuple[str, dict[str, Any]]] = {}
    for bf in sorted(BATCHES_DIR.glob("cbatch_*.json")):
        for item in json.loads(bf.read_text(encoding="utf-8")):
            mid = item["id"]
            oa = item["oa"]
            for s in item["segs"]:
                orig_seg_inputs[(mid, s["s"])] = (oa, s)

    failed_segs: list[tuple[str, int, list[str]]] = []
    normalized_by_mid: dict[str, dict[int, dict[str, Any]]] = {}

    for mid, mdata in tok_index.items():
        shard_doc = json.loads((ROOT / mdata["shard_path"]).read_text(encoding="utf-8"))
        raw_by_s = {s["seg_index"]: s["source_raw"] for s in shard_doc["segments"]}

        for s_key, smeta in mdata["segments"].items():
            s_idx = int(s_key)
            tokens = smeta["tokens"]
            W = len(tokens)
            b_sents = smeta["b_sents"]
            zones = smeta["zones"]
            raw = raw_by_s[s_idx]

            ext = by_seg.get((mid, s_idx))
            reasons: list[str] = []
            if not ext:
                reasons.append("missing_segment_in_extracted")
                failed_segs.append((mid, s_idx, reasons))
                continue

            raw_cits = ext.get("cits")
            if not isinstance(raw_cits, list):
                reasons.append("missing_cits_array")
                failed_segs.append((mid, s_idx, reasons))
                continue

            # Validate citations
            norm_cits: list[dict[str, Any]] = []
            for ci, cit in enumerate(raw_cits):
                if not isinstance(cit, dict):
                    reasons.append(f"cit_{ci}_not_dict")
                    continue
                w_rng = cit.get("w")
                sref = (cit.get("sref") or "").strip()
                cmode = cit.get("m") or "paraphrase"
                if not isinstance(w_rng, list) or len(w_rng) != 2:
                    reasons.append(f"cit_{ci}_bad_w")
                    continue
                snapped = snap_word_span(tokens, w_rng[0], w_rng[1], cit.get("sw", ""), cit.get("ew", ""))
                if not snapped:
                    reasons.append(f"cit_{ci}_oob_w:{w_rng}")
                    continue
                if not sref:
                    reasons.append(f"cit_{ci}_empty_sref")
                    continue
                if cmode not in VALID_MODES:
                    reasons.append(f"cit_{ci}_bad_mode:{cmode}")
                    continue
                w0, w1 = snapped
                cs, ce, ex = czm.trim_char_span(raw, tokens[w0]["cs"], tokens[w1]["ce"])
                if ce <= cs or not ex:
                    reasons.append(f"cit_{ci}_empty_slice")
                    continue
                norm_cits.append(
                    {
                        "w": [w0, w1],
                        "cs": cs,
                        "ce": ce,
                        "exact_text": ex,
                        "sref": sref,
                        "m": cmode,
                        "diyuk": (cit.get("diyuk") or "").strip(),
                        "g": (cit.get("g") or "").strip(),
                    }
                )

            # Coalesce adjacent explicit_locus + immediately following quote/paraphrase of the same sref
            norm_cits.sort(key=lambda c: (c["w"][0], c["w"][1], c["sref"]))
            coalesced: list[dict[str, Any]] = []
            for cur_c in norm_cits:
                if coalesced:
                    prev_c = coalesced[-1]
                    same_ref = prev_c["sref"].rstrip(".,;: ") == cur_c["sref"].rstrip(".,;: ")
                    gap_w = cur_c["w"][0] - prev_c["w"][1]
                    if same_ref and gap_w <= 3 and (prev_c["m"] == "explicit_locus" or cur_c["w"] == prev_c["w"]):
                        nw0 = min(prev_c["w"][0], cur_c["w"][0])
                        nw1 = max(prev_c["w"][1], cur_c["w"][1])
                        ncs, nce, nex = czm.trim_char_span(raw, tokens[nw0]["cs"], tokens[nw1]["ce"])
                        g_parts = [x for x in (prev_c["g"], cur_c["g"]) if x]
                        d_parts = [x for x in (prev_c["diyuk"], cur_c["diyuk"]) if x]
                        prev_c["w"] = [nw0, nw1]
                        prev_c["cs"] = ncs
                        prev_c["ce"] = nce
                        prev_c["exact_text"] = nex
                        prev_c["m"] = cur_c["m"] if cur_c["m"] != "explicit_locus" else prev_c["m"]
                        prev_c["g"] = "; ".join(dict.fromkeys(g_parts))
                        prev_c["diyuk"] = "; ".join(dict.fromkeys(d_parts))
                        continue
                coalesced.append(cur_c)
            norm_cits = coalesced

            # Check strict explicit cue zones (Rashi/Ramban/Rambam/Yerushalmi/Zohar/Maharal) against new cits + vag
            orig_input = orig_seg_inputs[(mid, s_idx)][1]
            vag_ranges = orig_input.get("vag", [])
            covered_w = [(c["w"][0], c["w"][1]) for c in norm_cits] + [(v[0], v[1]) for v in vag_ranges]

            for z in zones:
                if z["cue_kind"] in STRICT_EXPLICIT_KINDS and (z["end_w"] - z["start_w"] + 1) >= 4:
                    if not any(cw1 >= z["start_w"] and cw0 <= z["end_w"] for cw0, cw1 in covered_w):
                        reasons.append(f"uncovered_explicit_zone:{z['cue_kind']}@{z['start_w']}")

            # Validate editorial fields
            q_marks = [int(x) for x in (ext.get("q_marks") or []) if isinstance(x, int) and 0 <= x < W]
            sent_dots = [int(x) for x in (ext.get("sent_dots") or []) if isinstance(x, int) and 0 <= x < W]
            colons = [int(x) for x in (ext.get("colons") or []) if isinstance(x, int) and 0 <= x < W]
            quotes_clean: list[list[int]] = []
            for qp in (ext.get("quotes") or []):
                if isinstance(qp, list) and len(qp) == 2:
                    qs = snap_word_span(tokens, qp[0], qp[1])
                    if qs:
                        quotes_clean.append([qs[0], qs[1]])

            if W >= 35 and (len(sent_dots) + len(q_marks)) == 0:
                reasons.append("no_sentence_punctuation_on_substantive_segment")

            raw_splits = ext.get("splits") or []
            clean_splits: list[list[int]] = []
            if len(b_sents) >= 2 and W >= 150:
                if not isinstance(raw_splits, list) or len(raw_splits) == 0:
                    reasons.append("missing_paragraph_splits_on_long_segment")
                else:
                    prev_sw = 0
                    prev_sb = 0
                    for sp_idx, pair in enumerate(raw_splits):
                        if not isinstance(pair, list) or len(pair) != 2:
                            reasons.append(f"bad_split_pair_{sp_idx}")
                            break
                        sw, sb = pair[0], pair[1]
                        if not isinstance(sw, int) or not isinstance(sb, int):
                            reasons.append(f"non_int_split_{sp_idx}")
                            break
                        if not (prev_sw < sw < W) or not (prev_sb < sb < len(b_sents)):
                            reasons.append(f"non_monotonic_or_oob_split_{sp_idx}:{pair}")
                            break
                        # Snap split token out of any citation interior if it accidentally lands inside a cit!
                        for c in norm_cits:
                            cw0, cw1 = c["w"]
                            if cw0 < sw <= cw1:
                                # Snap to cw0 if closer or cw1+1 if within bounds
                                if (sw - cw0) <= (cw1 + 1 - sw) and cw0 > prev_sw + 12:
                                    sw = cw0
                                elif cw1 + 1 < W:
                                    sw = cw1 + 1
                                else:
                                    reasons.append(f"split_inside_citation:{sw}_in_{cw0}..{cw1}")
                        if (sw - prev_sw) < 12 or (W - sw) < 12:
                            reasons.append(f"split_too_close_to_edge:{sw}")
                            break
                        clean_splits.append([sw, sb])
                        prev_sw = sw
                        prev_sb = sb

            if reasons:
                failed_segs.append((mid, s_idx, reasons))
            else:
                normalized_by_mid.setdefault(mid, {})[s_idx] = {
                    "cits": norm_cits,
                    "q_marks": sorted(set(q_marks)),
                    "sent_dots": sorted(set(sent_dots)),
                    "colons": sorted(set(colons)),
                    "quotes": quotes_clean,
                    "splits": clean_splits,
                }

    if RETRY_DIR.exists():
        for rf in RETRY_DIR.glob("*.json"):
            rf.unlink()

    if failed_segs:
        RETRY_DIR.mkdir(parents=True, exist_ok=True)
        # Group failing segments by mid
        by_mid_retry: dict[str, dict[str, Any]] = {}
        for mid, s_idx, reasons in failed_segs:
            oa, s_obj = orig_seg_inputs[(mid, s_idx)]
            s_copy = dict(s_obj)
            s_copy["retry_reasons"] = reasons
            if mid not in by_mid_retry:
                by_mid_retry[mid] = {"id": mid, "oa": oa, "segs": []}
            by_mid_retry[mid]["segs"].append(s_copy)

        cur: list[dict[str, Any]] = []
        r_num = 0
        for item in by_mid_retry.values():
            cand = ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in (cur + [item]))
            if cur and len(f"[\n{cand}\n]\n".encode("utf-8")) > MAX_RETRY_BYTES:
                r_num += 1
                inner = ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in cur)
                (RETRY_DIR / f"retry_cbatch_{r_num:02d}.json").write_text(f"[\n{inner}\n]\n", encoding="utf-8")
                cur = [item]
            else:
                cur.append(item)
        if cur:
            r_num += 1
            inner = ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in cur)
            (RETRY_DIR / f"retry_cbatch_{r_num:02d}.json").write_text(f"[\n{inner}\n]\n", encoding="utf-8")

        print(f"CHECK-EXTRACT FAILED: {len(failed_segs)} segment(s) failed -> {r_num} retry batch(es) in {RETRY_DIR}")
        for mid, s_idx, reasons in failed_segs[:20]:
            print(f"  - {mid}:{s_idx}: {reasons}")
        return 2

    # Compute missing_srefs.json against SQLite!
    conn = sqlite3.connect(str(DB_PATH))
    existing_segs = {r[0] for r in conn.execute("SELECT sefaria_ref FROM segments").fetchall()}
    conn.close()

    all_srefs: set[str] = set()
    total_ext_cits = 0
    for mid, segs_dict in normalized_by_mid.items():
        for s_idx, sobj in segs_dict.items():
            for c in sobj["cits"]:
                total_ext_cits += 1
                sr = c["sref"]
                if not sr.startswith("External:") and not hrr.is_non_classical_ref(sr):
                    all_srefs.add(sr)

    missing_srefs: list[str] = []
    for sr in sorted(all_srefs):
        als = ref_aliases(sr)
        if any(a in existing_segs or any(es.startswith(a + ":") for es in existing_segs) for a in als):
            continue
        missing_srefs.append(sr)

    NORMALIZED_PATH.write_text(json.dumps(normalized_by_mid, ensure_ascii=False), encoding="utf-8")
    MISSING_SREFS_PATH.write_text(json.dumps(missing_srefs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"CHECK-EXTRACT PASSED! {len(normalized_by_mid)}/96 maamarim, "
        f"{sum(len(v) for v in normalized_by_mid.values())}/539 body segments, "
        f"{total_ext_cits} extracted citations ({len(all_srefs)} unique Sefaria refs, "
        f"{len(missing_srefs)} missing from local SQLite)."
    )
    return 0


def run_resolve_refs() -> int:
    norm_data = json.loads(NORMALIZED_PATH.read_text(encoding="utf-8"))
    ref_map = json.loads(REF_MAP_PATH.read_text(encoding="utf-8")) if REF_MAP_PATH.exists() else {"resolved": {}}
    map_res = ref_map.get("resolved", {})

    hrr._load_local_cache(force=True)
    conn = sqlite3.connect(str(DB_PATH))
    db_rows = conn.execute("SELECT sefaria_ref, sefaria_url, category, he_text, he_ref FROM segments").fetchall()
    db_by_ref = {r[0]: r for r in db_rows}

    # Index prefix -> subsegments (e.g. "Rashi on Shabbat 130a" -> ["Rashi on Shabbat 130a:12:1", ...])
    # Also index space-separated Talmud/Tosafot indexing from earlier builds (`Ketubot 3b 1`)
    sub_by_prefix: dict[str, list[str]] = {}
    for sref in db_by_ref:
        if ":" in sref:
            base = sref.rsplit(":", 1)[0]
            sub_by_prefix.setdefault(base, []).append(sref)
            if ":" in base:
                base2 = base.rsplit(":", 1)[0]
                sub_by_prefix.setdefault(base2, []).append(sref)
        parts_sp = sref.rsplit(" ", 1)
        if len(parts_sp) == 2 and parts_sp[1].split(":")[0].isdigit():
            sub_by_prefix.setdefault(parts_sp[0], []).append(sref)

    def resolve_to_sqlite_row(req_sref: str, exact_text: str, cmode: str) -> tuple[str, tuple[Any, ...], float] | None:
        cands_order = ref_aliases(req_sref)
        m_info = map_res.get(req_sref)
        if isinstance(m_info, dict) and m_info.get("canon_ref"):
            cands_order.extend(ref_aliases(m_info["canon_ref"]))

        # Multi-verse span synthesis (e.g. Exodus 20:2-3 -> join Exodus 20:2..20:3 from SQLite)
        for cr in list(dict.fromkeys(cands_order)):
            m_rng = re.match(r"^(.+?\s+\d+):(\d+)-(\d+)$", cr)
            if m_rng:
                bk_ch, v1_s, v2_s = m_rng.group(1), m_rng.group(2), m_rng.group(3)
                v1, v2 = int(v1_s), int(v2_s)
                if 0 < (v2 - v1) <= 15:
                    parts_rows = [db_by_ref.get(f"{bk_ch}:{vi}") for vi in range(v1, v2 + 1)]
                    found_rows = [pr for pr in parts_rows if pr is not None]
                    if len(found_rows) >= 2:
                        joined_txt = " ".join(pr[3] for pr in found_rows)
                        ov = czm.asymmetric_word_overlap(exact_text, joined_txt)
                        base_row = found_rows[0]
                        synth_row = (cr, base_row[1], base_row[2], joined_txt, "")
                        return cr, synth_row, ov

        best_sub: tuple[str, tuple[Any, ...], float] | None = None
        best_from_parent = False

        for cr in list(dict.fromkeys(cands_order)):
            if hrr.is_non_classical_ref(cr):
                continue
            subs = sub_by_prefix.get(cr)
            from_parent_here = False
            # Check parent segment prefix when numbered segment suffix (e.g. `:9`) wasn't exact in Sefaria
            if not subs and cr not in db_by_ref and ":" in cr:
                p1 = cr.rsplit(":", 1)[0]
                subs = sub_by_prefix.get(p1)
                if not subs and ":" in p1:
                    subs = sub_by_prefix.get(p1.rsplit(":", 1)[0])
                if subs:
                    from_parent_here = True
            if subs:
                for sr in subs:
                    row = db_by_ref[sr]
                    ov = czm.asymmetric_word_overlap(exact_text, row[3])
                    if best_sub is None or ov > best_sub[2]:
                        best_sub = (sr, row, ov)
                        best_from_parent = from_parent_here
            if cr in db_by_ref:
                row = db_by_ref[cr]
                ov = czm.asymmetric_word_overlap(exact_text, row[3])
                if best_sub is None or ov > best_sub[2] + 0.05:
                    best_sub = (cr, row, ov)
                    best_from_parent = False

        if best_sub and best_sub[2] >= 0.35:
            return best_sub

        # FTS5 off-by-one / sibling verse rescue for verbatim quotes
        q_cons = czm.norm_cons(rtr.expand_unambiguous_acronyms_for_search(exact_text))
        sig_words = [w for w in q_cons.split() if len(w) >= 2 and w not in czm.STOPWORDS_HE]
        req_cat = hrr.citation_category_for_ref(req_sref)
        if len(sig_words) >= 3:
            fts_q = " ".join(f'"{w}"' for w in sig_words[:4])
            try:
                fts_rows = conn.execute(
                    """
                    SELECT s.sefaria_ref
                    FROM segments_fts f
                    JOIN segments s ON s.sefaria_ref = f.sefaria_ref
                    WHERE f.he_consonants MATCH ?
                    LIMIT 250
                    """,
                    (fts_q,),
                ).fetchall()
            except Exception:
                fts_rows = []
            fts_best = None
            for (fsr,) in fts_rows:
                if fsr not in db_by_ref or hrr.is_non_classical_ref(fsr):
                    continue
                row = db_by_ref[fsr]
                cand_cat = hrr.citation_category_for_ref(fsr, row[2])
                if cand_cat in ("acharonim_chassidus", "chassidus_acharonim") and req_cat not in ("acharonim_chassidus", "chassidus_acharonim"):
                    continue
                ov = czm.asymmetric_word_overlap(exact_text, row[3])
                if ov >= 0.85:
                    cat_p = czm.CLASSICAL_CAT_PRIORITY.get(cand_cat, 50)
                    same_cat_bonus = 1 if (req_cat == "tanach" and cand_cat == "tanach") else 0
                    cand_tuple = (same_cat_bonus, ov, -cat_p, fsr, row)
                    if fts_best is None or cand_tuple > fts_best:
                        fts_best = cand_tuple
            if fts_best:
                return fts_best[3], fts_best[4], fts_best[1]

        if best_sub and best_from_parent and best_sub[2] < 0.15:
            return None

        return best_sub

    def map_to_external_fallback(sref: str) -> tuple[str, str] | None:
        """Convert genuine named classical, liturgical, or Vilna-Zohar refs absent from SQLite into clean Hebrew External refs."""
        sr = (sref or "").strip().rstrip(".,;: ")
        if not sr or hrr.is_non_classical_ref(sr):
            return None

        liturgy_map: list[tuple[str, str]] = [
            ("Al HaNissim", "תפילת על הנסים"),
            ("Ma'oz Tzur", "פיוט מעוז צור"),
            ("Maoz Tzur", "פיוט מעוז צור"),
            ("Hanerot Halalu", "נוסח הנרות הללו"),
            ("Hallel", "תפילת הלל"),
            ("Arami Oved Avi", "הגדה של פסח (אנוס על פי הדיבור)"),
            ("Pesach Haggadah", "הגדה של פסח"),
            ("Passover Haggadah", "הגדה של פסח"),
            ("Lekha Dodi", "פיוט לכה דודי"),
            ("Zemirot", "זמירות שבת"),
            ("Musaf for Festivals", "תפילת מוסף למועדים"),
            ("Musaf for Rosh Chodesh", "תפילת מוסף לראש חודש"),
            ("Musaf", "תפילת מוסף לשבת"),
            ("Brachot Achronot", "ברכת המזון (נוסח אשכנז)"),
            ("Kedushat HaYom", "קידוש וברכת היום"),
            ("Sanctity of the Day", "קידוש וברכת היום"),
            ("Kiddush", "קידוש לשבת"),
            ("Zikhronot", "זכרונות לראש השנה"),
            ("Zichronot", "זכרונות לראש השנה"),
            ("Tachanun", "תפילת תחנון"),
            ("David", "ברכת את צמח דוד (תפילת שמונה עשרה)"),
            ("Modim", "ברכת מודים (תפילת שמונה עשרה)"),
            ("Thanksgiving", "ברכת מודים (תפילת שמונה עשרה)"),
            ("Candle Lighting", "סדר הדלקת נר חנוכה"),
            ("Machzor Rosh Hashanah", "מחזור ראש השנה"),
            ("Siddur Sefard", "סידור נוסח ספרד"),
            ("Siddur Ashkenaz", "סידור נוסח אשכנז"),
        ]
        if sr.startswith(("Siddur ", "Machzor ", "Pesach Haggadah", "Passover Haggadah", "Ma'oz Tzur", "Maoz Tzur")):
            for needle, he_lbl in liturgy_map:
                if needle in sr:
                    return he_lbl, "rishonim"

        if sr.startswith("Sefer Mitzvot Gadol"):
            return 'ספר מצוות גדול (סמ"ג), הלכות חנוכה', "rishonim"
        if sr.startswith("Duties of the Heart"):
            return "חובות הלבבות, שער יחוד המעשה ה׳", "rishonim"
        if re.match(r"^Zohar\s+(\d+):(\d+)([ab])$", sr):
            m_z = re.match(r"^Zohar\s+(\d+):(\d+)([ab])$", sr)
            assert m_z
            v_h = hrr.int_to_hebrew_gematria(int(m_z.group(1)))
            d_h = hrr.int_to_hebrew_gematria(int(m_z.group(2)))
            a_h = "ע״א" if m_z.group(3) == "a" else "ע״ב"
            return f"זוהר הקדוש ח״{v_h.rstrip('׳')} דף {d_h} {a_h}", "zohar_kabbalah"
        if sr == "Zohar":
            return "זוהר הקדוש", "zohar_kabbalah"

        # Any other classical work resolvable via hebrew_ref_resolver with zero ASCII letters
        try:
            resolved_he = hrr.resolve_hebrew_ref(sr)
            if resolved_he and not hrr.ASCII_ALPHA_RE.search(resolved_he):
                cat = hrr.citation_category_for_ref(sr)
                return resolved_he, cat
        except Exception:
            pass
        return None

    resolved_all: dict[str, dict[str, Any]] = {}
    stats = {"total": 0, "sqlite_resolved": 0, "external": 0, "ext_provider_resolved": 0, "rescued_or_sub": 0, "dropped_missing": 0}
    label_errors: list[str] = []
    missing_report: list[dict[str, str]] = []
    ext_matcher = esr.LocalMultiProviderMatcher()

    for mid, segs_dict in sorted(norm_data.items()):
        resolved_all[mid] = {}
        for s_key, sobj in sorted(segs_dict.items(), key=lambda kv: int(kv[0])):
            new_cits: list[dict[str, Any]] = []
            for cit in sobj["cits"]:
                stats["total"] += 1
                sref = cit["sref"]
                ex = cit["exact_text"]
                cmode = cit["m"]

                if sref.startswith("External:"):
                    ext_title = sref[len("External:") :].strip()
                    if hrr.ASCII_ALPHA_RE.search(ext_title) or not ext_title:
                        missing_report.append({"mid": mid, "seg": s_key, "sref": sref, "reason": "bad_external_title"})
                        stats["dropped_missing"] += 1
                        continue
                    cat = "zohar_kabbalah" if ("הארי" in ext_title or 'האר"י' in ext_title) else "acharonim_chassidus"
                    if "סמ\"ג" in ext_title or "ספר מצות גדול" in ext_title or "ספר מצוות גדול" in ext_title or "אבודרהם" in ext_title or "רשב" in ext_title:
                        cat = "rishonim"
                    elif "פסיקתא" in ext_title or "ילקוט" in ext_title or "מדרש" in ext_title:
                        cat = "midrash_aggadah"

                    ext_res = ext_matcher.resolve(f"ext-{mid}-s{s_key}", ext_title, ex, [sref], cat)
                    if ext_res["resolved"]:
                        new_cits.append(
                            {
                                **cit,
                                "sefaria_ref": ext_res["sefaria_ref"],
                                "sefaria_url": ext_res["sefaria_url"],
                                "source_url": ext_res.get("source_url", ""),
                                "display_ref_he": ext_res["display_ref_he"],
                                "category": ext_res["category"],
                                "canonical_excerpt_he": ext_res["canonical_excerpt_he"],
                                "overlap": ext_res["overlap"],
                                "is_external": False,
                                "source_text_available": True,
                                "source_provider": ext_res["source_provider"],
                            }
                        )
                        stats["ext_provider_resolved"] += 1
                        continue

                    new_cits.append(
                        {
                            **cit,
                            "sefaria_ref": f"External:{ext_title}",
                            "sefaria_url": "",
                            "display_ref_he": ext_title,
                            "category": cat,
                            "canonical_excerpt_he": "",
                            "overlap": 0.0,
                            "is_external": True,
                            "source_text_available": False,
                            "source_provider": "unavailable",
                            "requested_sref": sref,
                            "candidate_leads": ext_res.get("candidate_leads", []),
                        }
                    )
                    stats["external"] += 1
                    continue

                hit = resolve_to_sqlite_row(sref, ex, cmode)
                if not hit:
                    ext_fb = map_to_external_fallback(sref)
                    if ext_fb:
                        ext_title, ext_cat = ext_fb
                        ext_res = ext_matcher.resolve(f"ext-{mid}-s{s_key}", ext_title, ex, [sref], ext_cat)
                        if ext_res["resolved"]:
                            new_cits.append(
                                {
                                    **cit,
                                    "sefaria_ref": ext_res["sefaria_ref"],
                                    "sefaria_url": ext_res["sefaria_url"],
                                    "source_url": ext_res.get("source_url", ""),
                                    "display_ref_he": ext_res["display_ref_he"],
                                    "category": ext_res["category"],
                                    "canonical_excerpt_he": ext_res["canonical_excerpt_he"],
                                    "overlap": ext_res["overlap"],
                                    "is_external": False,
                                    "source_text_available": True,
                                    "source_provider": ext_res["source_provider"],
                                }
                            )
                            stats["ext_provider_resolved"] += 1
                            continue
                        new_cits.append(
                            {
                                **cit,
                                "sefaria_ref": f"External:{ext_title}",
                                "sefaria_url": "",
                                "display_ref_he": ext_title,
                                "category": ext_cat,
                                "canonical_excerpt_he": "",
                                "overlap": 0.0,
                                "is_external": True,
                                "source_text_available": False,
                                "source_provider": "unavailable",
                                "requested_sref": sref,
                                "candidate_leads": ext_res.get("candidate_leads", []),
                            }
                        )
                        stats["external"] += 1
                        continue
                    missing_report.append({"mid": mid, "seg": s_key, "sref": sref, "ex": ex[:70], "reason": "not_in_sqlite"})
                    stats["dropped_missing"] += 1
                    continue

                fin_sref, row, ov = hit
                if fin_sref != sref:
                    stats["rescued_or_sub"] += 1
                s_url, s_cat, he_text, he_ref_db = row[1], row[2], row[3], row[4]

                try:
                    disp_he = hrr.resolve_hebrew_ref(fin_sref, he_ref_db)
                    err = hrr.validate_display_ref_completeness(fin_sref, disp_he)
                    if err:
                        label_errors.append(f"{fin_sref}: {err}")
                except Exception as e:
                    label_errors.append(f"{fin_sref}: {e}")
                    disp_he = ""

                canon_cat = hrr.citation_category_for_ref(fin_sref, s_cat)
                excerpt = center_excerpt(he_text, ex, 560)
                new_cits.append(
                    {
                        **cit,
                        "sefaria_ref": fin_sref,
                        "sefaria_url": s_url,
                        "source_url": s_url,
                        "display_ref_he": disp_he,
                        "category": canon_cat,
                        "canonical_excerpt_he": excerpt,
                        "overlap": round(ov, 3),
                        "is_external": False,
                        "source_text_available": True,
                        "source_provider": "sefaria",
                    }
                )
                stats["sqlite_resolved"] += 1

            resolved_all[mid][s_key] = {**sobj, "cits": new_cits}

    ext_matcher.close()
    conn.close()
    RESOLVED_PATH.write_text(json.dumps(resolved_all, ensure_ascii=False), encoding="utf-8")
    (RUN_DIR / "resolve_refs_report.json").write_text(
        json.dumps({"stats": stats, "label_errors": label_errors, "missing": missing_report}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"RESOLVE-REFS complete: {stats} | label_errors={len(label_errors)} | missing={len(missing_report)}")
    if label_errors:
        print("  Label errors (add to hebrew_ref_resolver.py!):")
        for le in label_errors[:25]:
            print("   -", le)
        return 1
    if missing_report:
        print("  Missing refs sample:", missing_report[:15])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["check-extract", "resolve-refs"])
    ap.add_argument("--run-dir", default=str(RUN_DIR), help="Run directory containing extract_batches/ and extracted/")
    args = ap.parse_args()
    configure_run_dir(Path(args.run_dir))
    if args.stage == "check-extract":
        return run_check_extract()
    return run_resolve_refs()


if __name__ == "__main__":
    sys.exit(main())
