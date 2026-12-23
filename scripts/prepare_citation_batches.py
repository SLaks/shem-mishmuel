#!/usr/bin/env python3
"""
Builds unified single-read extraction & editorial batches (`<= 39,500` bytes and `< 400` lines each)
for `shem-author`, plus `segment_tokens_index.json` for deterministic word-to-char offset conversion.

Features:
  1. Preserves all `cit-vag-*` citations (`attribution_note_he`), recording their word spans in `"vag"`.
  2. Audits existing non-vag citations using cue-partitioned zone compatibility and checks for
     trailing dangling truncation (tagging `ok_hint`, `suspect_crosswired`, or `suspect_truncated`).
  3. Runs SQLite FTS5 zone-constrained 4-word shingle matching against the full ~69k-row DB
     (including all 23,279 Tanach verses) to surface unlinked verses & Chazal quotes in `"hints"`.
  4. Emits deterministic rhetoric-cue `split_hints` on long segments (`>= 135` words) and
     preserves marginal `step_hint` phrases without duplicating `biur_he`.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm
from smlib.adaptive_patterns import load_effective_pattern_set_from_disk, load_effective_pattern_tuple_from_disk
from smlib.batching import pack_batches
from smlib.blind import gate
from smlib.io import atomic_write_json, fetch_segments_map_by_refs, open_sqlite
from smlib.schemas import CitationZone, ZoneToken
from smlib.works_registry import get_works_registry

SHARDS_DIR = ROOT / "data" / "maamarim"
TOC_PATH = ROOT / "data" / "toc.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

MAX_BATCH_BYTES = 39_500
MAX_BATCH_LINES = 350
LONG_SEG_MIN_WORDS = 135


def _get_dangling_end_words(learning_path: Path | None = None) -> frozenset[str]:
    return load_effective_pattern_set_from_disk("citation_batch_dangling_ends", learning_path=learning_path)


DANGLING_END_WORDS: frozenset[str] = _get_dangling_end_words()

BIUR_CUE_RE = re.compile(
    r'\([^)]{2,45}\)|פסוק|כתוב|נאמר|מדרש|גמרא|ש"ס|ירושלמי|משנה|תוספתא|רש"י|רמב"ם|רמב"ן|'
    r'תוספות|זוהר|מהר"ל|הלכות|פרק|מסכת|דף|שולחן ערוך|טור|סמ"ג|אבני נזר|שפת אמת|אריז"ל|חז"ל|רבי '
)


def _get_rhetoric_split_cues(learning_path: Path | None = None) -> tuple[str, ...]:
    return load_effective_pattern_tuple_from_disk("rhetoric_split_cues", learning_path=learning_path)


RHETORIC_SPLIT_CUES: tuple[str, ...] = _get_rhetoric_split_cues()


def propose_paragraph_splits(
    raw: str,
    tokens: Sequence[ZoneToken | Mapping[str, Any]],
    zones: Sequence[CitationZone | Mapping[str, Any]],
    min_words: int = 135,
) -> list[int]:
    """Deterministically propose clean source word split indices at Rabbinic transition cues outside citation zones."""
    w_cnt = len(tokens)
    if w_cnt < min_words:
        return []
    reg = czm.get_zone_registry()
    zone_spans = [(z["start_w"], z["end_w"]) for z in zones if reg.get_rule(str(z.get("cue_kind") or "")) is not None]
    cands: list[int] = []
    prev_w = 0
    for idx in range(24, w_cnt - 24):
        prev_raw = tokens[idx - 1]["raw"]
        if not prev_raw.endswith((",", ".", ":", ";")):
            continue
        window = " ".join(
            czm.strip_nikud(tokens[j]["raw"]).replace("״", '"').replace("׳", "'").strip(",.;:")
            for j in range(idx, min(w_cnt, idx + 3))
        )
        if any(window == c or window.startswith(c + " ") for c in RHETORIC_SPLIT_CUES):
            if idx - prev_w >= 28:
                in_zone = any(zs < idx <= ze for zs, ze in zone_spans)
                if not in_zone:
                    cands.append(idx)
                    prev_w = idx
    return cands[:4]


def char_span_to_word_range(tokens: Sequence[ZoneToken | Mapping[str, Any]], cs: int, ce: int) -> tuple[int, int]:
    w_hits = [t["w"] for t in tokens if t["ce"] > cs and t["cs"] < ce]
    if not w_hits:
        return (0, 0)
    return (w_hits[0], w_hits[-1])


def is_truncated_trailing(exact_text: str) -> bool:
    words = czm.strip_nikud(exact_text).strip().split()
    if not words:
        return False
    last_clean = words[-1].strip(".,;:?!()[]\"'")
    if last_clean in _get_dangling_end_words():
        return True
    if len(words) >= 2 and f"{words[-2].strip('.,;:')} {last_clean}" in ("לא כדי", "מה שמתוקן"):
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Build extraction & editorial batches for shem-author.")
    ap.add_argument("--run-dir", required=True, help="Run directory under local_db/runs/<run_id>")
    ap.add_argument("--sections", default=None, help="Optional comma-separated section_id filter")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    batches_dir = run_dir / "extract_batches"
    tokens_index_path = run_dir / "segment_tokens_index.json"

    t0 = time.time()
    run_dir.mkdir(parents=True, exist_ok=True)
    batches_dir.mkdir(parents=True, exist_ok=True)
    for old in batches_dir.glob("cbatch_*.json"):
        old.unlink()

    target_mids: set[str] | None = None
    target_secs: set[str] | None = None
    if args.sections:
        target_secs = {s.strip().lower() for s in args.sections.split(",") if s.strip()}
    elif (run_dir / "deterministic_packets.json").exists():
        target_mids = {
            p["maamar_id"]
            for p in json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
            if p.get("maamar_id")
        }
    elif (run_dir / "range_plan.json").exists():
        target_secs = {
            t["section_id"].lower()
            for t in json.loads((run_dir / "range_plan.json").read_text(encoding="utf-8")).get("targets", [])
            if t.get("section_id")
        }

    with open_sqlite(DB_PATH, readonly=True) as conn:
        # Iterate shards in canonical ToC order so batches follow book structure
        toc = json.loads(TOC_PATH.read_text(encoding="utf-8"))
        ordered_mids: list[tuple[str, Path]] = []
        for vol in toc.get("volumes", []):
            for sec in vol.get("sections", []):
                sec_id = (sec.get("section_id") or "").lower()
                if target_secs is not None and sec_id not in target_secs:
                    continue
                for yr in sec.get("years", []):
                    for entry in yr.get("maamarim", []):
                        if target_mids is not None and entry["maamar_id"] not in target_mids:
                            continue
                        ordered_mids.append((entry["maamar_id"], ROOT / entry["shard_path"]))

        loaded_docs: dict[str, dict[str, Any]] = {}
        needed_refs: set[str] = set()
        for mid, spath in ordered_mids:
            doc = json.loads(spath.read_text(encoding="utf-8"))
            loaded_docs[mid] = doc
            for cit in doc.get("citations", []):
                sref = str(cit.get("sefaria_ref") or "").strip()
                if sref:
                    needed_refs.add(sref)
        db_texts = fetch_segments_map_by_refs(conn, needed_refs)

        tokens_index: dict[str, dict[str, Any]] = {}
        batch_items: list[dict[str, Any]] = []

        stats = {
            "maamarim": 0,
            "body_segs": 0,
            "skipped_headers": 0,
            "long_segs": 0,
            "kept_vag": 0,
            "existing_ok": 0,
            "existing_suspect": 0,
            "fts_hints": 0,
        }

        for idx_m, (mid, spath) in enumerate(ordered_mids, 1):
            doc = loaded_docs[mid]
            gate(
                doc["maamar_id"] == mid,
                "prepare_citation_batches",
                "maamar_id_mismatch",
                f"{spath}: {doc.get('maamar_id')} != {mid}",
            )
            stats["maamarim"] += 1

            cits_by_seg: dict[int, list[dict[str, Any]]] = {}
            for cit in doc.get("citations", []):
                cits_by_seg.setdefault(cit["seg_index"], []).append(cit)

            seg_payloads: list[dict[str, Any]] = []
            tokens_index[mid] = {"shard_path": str(spath.relative_to(ROOT)).replace("\\", "/"), "segments": {}}

            for seg in doc["segments"]:
                s_idx = seg["seg_index"]
                raw = seg["source_raw"]
                seg_cits = cits_by_seg.get(s_idx, [])

                if seg["discourse_role"] == "year_header" and len(raw) < 40:
                    gate(
                        len(seg_cits) == 0,
                        "prepare_citation_batches",
                        "header_citation",
                        f"Unexpected citation on short year_header {mid}:{s_idx}",
                    )
                    stats["skipped_headers"] += 1
                    continue

                stats["body_segs"] += 1
                tokens = czm.tokenize_raw(raw)
                zones = czm.partition_citation_zones(raw, tokens)
                w_cnt = len(tokens)
                is_long = w_cnt >= LONG_SEG_MIN_WORDS
                if is_long:
                    stats["long_segs"] += 1

                split_hints = propose_paragraph_splits(raw, tokens, zones, LONG_SEG_MIN_WORDS) if is_long else []
                step_str = (seg.get("step_he") or "").strip()

                tokens_index[mid]["segments"][str(s_idx)] = {
                    "tokens": tokens,
                    "split_hints": split_hints,
                    "rashei_tevos": [[rt["char_start"], rt["char_end"]] for rt in seg.get("rashei_tevos", [])],
                    "zones": zones,
                }

                vag_list: list[list[Any]] = []
                hints_list: list[list[Any]] = []
                seen_hint_keys: set[tuple[int, int, str]] = set()

                for c in seg_cits:
                    anc = c["source_anchor"]
                    w0, w1 = char_span_to_word_range(tokens, anc["char_start"], anc["char_end"])
                    if c["citation_id"].startswith("cit-vag-"):
                        vag_list.append([w0, w1, c["sefaria_ref"]])
                        stats["kept_vag"] += 1
                        continue

                    sref = c["sefaria_ref"]
                    is_ext_sref = get_works_registry().is_external_ref(sref)
                    tgt_txt = db_texts.get(sref, c.get("canonical_excerpt_he", ""))
                    ov = czm.asymmetric_word_overlap(anc["exact_text"], tgt_txt) if not is_ext_sref else 1.0
                    # Find overlapping zones
                    z_hits = [z for z in zones if z["end_w"] >= w0 and z["start_w"] <= w1]
                    z_ok = any(czm.compatible_zone_for_ref(z, sref, ov) for z in z_hits) if not is_ext_sref else True
                    trunc = is_truncated_trailing(anc["exact_text"])

                    if not z_ok or (not is_ext_sref and ov < 0.35 and c.get("citation_mode") == "direct_quote"):
                        tag = "suspect_crosswired"
                        stats["existing_suspect"] += 1
                    elif trunc:
                        tag = "suspect_truncated"
                        stats["existing_suspect"] += 1
                    else:
                        tag = "ok_hint"
                        stats["existing_ok"] += 1

                    hk = (w0, w1, sref)
                    if hk not in seen_hint_keys:
                        seen_hint_keys.add(hk)
                        hints_list.append([w0, w1, sref, ov, tag])

                # Add deterministic FTS5 zone-constrained hints (skipping External & already-covered exact refs)
                existing_srefs = {c["sefaria_ref"] for c in seg_cits}
                fts_hits = czm.scan_fts_candidates_in_segment(conn, raw, zones, tokens)
                for fh in fts_hits:
                    if fh["sefaria_ref"] in existing_srefs:
                        continue
                    fw0, fw1 = fh["w"]
                    hk = (fw0, fw1, fh["sefaria_ref"])
                    if hk in seen_hint_keys:
                        continue
                    seen_hint_keys.add(hk)
                    hints_list.append([fw0, fw1, fh["sefaria_ref"], fh["overlap"], "fts_tanach_chazal"])
                    stats["fts_hints"] += 1

                hints_list.sort(key=lambda x: (x[0], x[1], x[2]))

                seg_obj: dict[str, Any] = {
                    "s": s_idx,
                    "wc": w_cnt,
                    "w": " ".join(f"{t['w']}:{t['raw']}" for t in tokens),
                    "vag": vag_list,
                    "hints": hints_list,
                    "is_long": is_long,
                }
                if split_hints:
                    seg_obj["split_hints"] = split_hints
                if step_str:
                    seg_obj["step_hint"] = step_str
                seg_payloads.append(seg_obj)

            batch_items.append(
                {
                    "id": mid,
                    "oa": doc["mavo"]["opening_anchor"]["sefaria_ref"],
                    "segs": seg_payloads,
                }
            )
            if idx_m % 24 == 0 or idx_m == len(ordered_mids):
                print(f"  Scanned {idx_m}/{len(ordered_mids)} maamarim ({time.time() - t0:.1f}s)...")

    # Save segment_tokens_index.json
    atomic_write_json(tokens_index_path, tokens_index, indent=None)

    def serialize_batch(items: list[dict[str, Any]]) -> str:
        if not items:
            return "[]"
        inner = ",\n".join(json.dumps(it, ensure_ascii=False, separators=(",", ":")) for it in items)
        return f"[\n{inner}\n]\n"

    expanded_units: list[dict[str, Any]] = []
    for item in batch_items:
        one_bytes = len(serialize_batch([item]).encode("utf-8"))
        if one_bytes <= MAX_BATCH_BYTES - 500:
            expanded_units.append(item)
        else:
            cur_segs: list[dict[str, Any]] = []
            for s in item["segs"]:
                cand = {"id": item["id"], "oa": item["oa"], "segs": cur_segs + [s]}
                if cur_segs and len(serialize_batch([cand]).encode("utf-8")) > MAX_BATCH_BYTES - 500:
                    expanded_units.append({"id": item["id"], "oa": item["oa"], "segs": cur_segs})
                    cur_segs = [s]
                else:
                    cur_segs.append(s)
            if cur_segs:
                expanded_units.append({"id": item["id"], "oa": item["oa"], "segs": cur_segs})

    batches = pack_batches(
        expanded_units,
        target_bytes=MAX_BATCH_BYTES,
        max_bytes=44_000,
        hard_cap_bytes=46_080,
        serializer=serialize_batch,
        min_tail_items=1,
        max_lines=MAX_BATCH_LINES,
    )
    batch_num = len(batches)
    max_b_bytes = 0
    max_b_lines = 0
    for idx_b, b_items in enumerate(batches, 1):
        out_str = serialize_batch(b_items)
        b_bytes = len(out_str.encode("utf-8"))
        b_lines = out_str.count("\n") + 1
        max_b_bytes = max(max_b_bytes, b_bytes)
        max_b_lines = max(max_b_lines, b_lines)
        from smlib.io import atomic_write_text

        atomic_write_text(batches_dir / f"cbatch_{idx_b:02d}.json", out_str)

    print(
        f"Prepared {batch_num} batches in {time.time() - t0:.1f}s | "
        f"max_bytes={max_b_bytes:,} | max_lines={max_b_lines} | stats={stats}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
