#!/usr/bin/env python3
"""
Validates `shem-author` extraction outputs, builds targeted `retry_cbatch_*.json`
files on missing/malformed segments, resolves & normalizes Sefaria references against
`local_db/sefaria.sqlite` (with sibling sub-segment & FTS5 off-by-one verse rescue),
and emits `resolved_citations.json` + `missing_srefs.json`.

Usage (``--run-dir`` is required; there is no default run directory):
  python scripts/verify_and_resolve_extractions.py --stage check-extract --run-dir local_db/runs/<run>
  python scripts/verify_and_resolve_extractions.py --stage resolve-refs --run-dir local_db/runs/<run>
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import functools
import json
import re
import sqlite3
import sys
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_zone_matcher as czm
import external_source_resolver as esr
import fetch_tanach_and_refs as ftr
import hebrew_ref_resolver as hrr
import rashei_tevos_resolver as rtr
import unresolved_sources_store as uss  # noqa: F401  (kept: historical public import surface)
from smlib import io as smio
from smlib import work_matcher as wm
from smlib.batching import pack_batches
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    make_core_pair_key,
    resolve_learning_path,
)
from smlib.chronology import classify_witness_chronology, is_primary_classical_witness
from smlib.hebrew_norm import strip_proclitics as hn_strip_proclitics
from smlib.logging_utils import SkipCounter, get_logger, record_pipeline_issue
from smlib.works_registry import get_works_registry

log = get_logger("verify_and_resolve_extractions")
STAGE = "verify_and_resolve_extractions"

# Run-scoped paths. There is deliberately NO default run directory (a stale hardcoded
# `runs/citation_completeness_96` default used to silently read/write the wrong run).
# Call `configure_run_dir(run_dir)` or pass `run_dir=` to the stage functions.
RUN_DIR: Path | None = None
BATCHES_DIR: Path | None = None
RETRY_DIR: Path | None = None
EXTRACTED_DIR: Path | None = None
TOKENS_INDEX_PATH: Path | None = None
NORMALIZED_PATH: Path | None = None
MISSING_SREFS_PATH: Path | None = None
REF_MAP_PATH: Path | None = None
RESOLVED_PATH: Path | None = None
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"


@dataclass(frozen=True)
class RunPaths:
    run_dir: Path
    batches_dir: Path
    retry_dir: Path
    extracted_dir: Path
    tokens_index_path: Path
    normalized_path: Path
    missing_srefs_path: Path
    ref_map_path: Path
    resolved_path: Path

    @classmethod
    def from_run_dir(cls, run_dir: str | Path) -> RunPaths:
        rd = Path(run_dir)
        return cls(
            run_dir=rd,
            batches_dir=rd / "extract_batches",
            retry_dir=rd / "retry_extract_batches",
            extracted_dir=rd / "extracted",
            tokens_index_path=rd / "segment_tokens_index.json",
            normalized_path=rd / "normalized_extractions.json",
            missing_srefs_path=rd / "missing_srefs.json",
            ref_map_path=rd / "ref_resolution_map.json",
            resolved_path=rd / "resolved_citations.json",
        )


def _resolve_paths(run_dir: str | Path | None) -> RunPaths:
    """Explicit `run_dir` wins; otherwise fall back to the directory set by `configure_run_dir()`."""
    if run_dir is not None:
        return RunPaths.from_run_dir(run_dir)
    if RUN_DIR is None:
        raise RuntimeError(
            "verify_and_resolve_extractions: no run directory configured; pass run_dir= or call configure_run_dir()"
        )
    return RunPaths.from_run_dir(RUN_DIR)


@contextmanager
def _connect_existing_db(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    """Fail loudly if `db_path` does not exist, then delegate to `smlib.io.open_sqlite`."""
    if not Path(db_path).is_file():
        record_pipeline_issue(
            STAGE, "sqlite_missing", f"Local Sefaria SQLite not found: {db_path}", db_path=str(db_path)
        )
        raise FileNotFoundError(f"Local Sefaria SQLite not found: {db_path}")
    with smio.open_sqlite(db_path, readonly=True) as conn:
        yield conn


MAX_RETRY_BYTES = 39_000

VALID_MODES = {"direct_quote", "paraphrase", "explicit_locus", "implicit_allusion", "composite_quote"}

# Explicit cue tokens where an unlinked zone strongly implies a missed citation (registry-driven)
STRICT_EXPLICIT_KINDS: frozenset[str] = czm.get_zone_registry().explicit_zone_ids()


def ref_aliases(sref: str) -> list[str]:
    return ftr.ref_aliases(sref)


def snap_word_span(
    tokens: list[dict[str, Any]], w0: int, w1: int, sw: str = "", ew: str = ""
) -> tuple[int, int] | None:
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
    from smlib.hebrew_norm import center_excerpt as _smlib_center_excerpt

    return _smlib_center_excerpt(target_he, query_text, max_len=max_len)


def configure_run_dir(run_dir: Path) -> None:
    """Set the module-level run paths (kept for backward compatibility with older callers)."""
    global \
        RUN_DIR, \
        BATCHES_DIR, \
        RETRY_DIR, \
        EXTRACTED_DIR, \
        TOKENS_INDEX_PATH, \
        NORMALIZED_PATH, \
        MISSING_SREFS_PATH, \
        REF_MAP_PATH, \
        RESOLVED_PATH
    p = RunPaths.from_run_dir(run_dir)
    RUN_DIR = p.run_dir
    BATCHES_DIR = p.batches_dir
    RETRY_DIR = p.retry_dir
    EXTRACTED_DIR = p.extracted_dir
    TOKENS_INDEX_PATH = p.tokens_index_path
    NORMALIZED_PATH = p.normalized_path
    MISSING_SREFS_PATH = p.missing_srefs_path
    REF_MAP_PATH = p.ref_map_path
    RESOLVED_PATH = p.resolved_path


def load_all_extracted(run_dir: str | Path | None = None) -> dict[tuple[str, int], dict[str, Any]]:
    paths = _resolve_paths(run_dir)
    extracted_dir = paths.extracted_dir
    by_seg: dict[tuple[str, int], dict[str, Any]] = {}
    if not extracted_dir.exists():
        return by_seg
    files = sorted(f for f in extracted_dir.glob("cextracted_*.json") if not f.name.startswith("cextracted_retry_"))
    files.extend(sorted(extracted_dir.glob("cextracted_retry_*.json")))
    for ef in files:
        try:
            arr = json.loads(ef.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            # Segments from an unreadable file surface as `missing_segment_in_extracted` -> retry batches.
            print(f"ERROR parsing {ef.name}: {e}")
            record_pipeline_issue(
                STAGE, "extracted_file_unreadable", f"{ef.name}: {e}", run_dir=str(paths.run_dir), file=str(ef)
            )
            continue
        if not isinstance(arr, list):
            print(f"ERROR: {ef.name} is not a JSON list")
            record_pipeline_issue(
                STAGE,
                "extracted_file_not_list",
                f"{ef.name} is not a JSON list",
                run_dir=str(paths.run_dir),
                file=str(ef),
            )
            continue
        for item in arr:
            if not isinstance(item, dict):
                continue
            mid = item.get("id")
            if not mid:
                continue
            for seg in item.get("segs") or []:
                if not isinstance(seg, dict):
                    continue
                s_idx = seg.get("s")
                if isinstance(s_idx, int) and not isinstance(s_idx, bool):
                    by_seg[(mid, s_idx)] = seg
    return by_seg


def _write_retry_batch(path: Path, items: list[dict[str, Any]]) -> None:
    inner = ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in items)
    smio.atomic_write_text(path, f"[\n{inner}\n]\n")


def _existing_ref_prefixes(existing_segs: set[str]) -> set[str]:
    """All `es[:i]` for every ':' position i in every existing ref.

    `a in prefixes` is exactly equivalent to the legacy `any(es.startswith(a + ":") for es in existing_segs)`
    but O(1) per lookup instead of a full scan of every SQLite ref per alias.
    """
    out: set[str] = set()
    for es in existing_segs:
        idx = es.find(":")
        while idx != -1:
            out.add(es[:idx])
            idx = es.find(":", idx + 1)
    return out


def run_check_extract(run_dir: str | Path | None = None) -> int:
    paths = _resolve_paths(run_dir)
    if not paths.tokens_index_path.is_file():
        record_pipeline_issue(
            STAGE, "tokens_index_missing", f"Missing {paths.tokens_index_path}", run_dir=str(paths.run_dir)
        )
        raise FileNotFoundError(f"Missing segment token index: {paths.tokens_index_path}")
    tok_index = json.loads(paths.tokens_index_path.read_text(encoding="utf-8"))
    by_seg = load_all_extracted(paths.run_dir)

    # Load input batch segment objects for building targeted retry batches
    orig_seg_inputs: dict[tuple[str, int], tuple[str, dict[str, Any]]] = {}
    for bf in sorted(paths.batches_dir.glob("cbatch_*.json")):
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
            orig_entry = orig_seg_inputs.get((mid, s_idx))
            if orig_entry is None:
                # Token index lists a segment that no cbatch_* input carries: cannot verify vag coverage
                # nor build a retry batch for it, so fail the segment loudly instead of raising KeyError.
                reasons.append("missing_batch_input")
                failed_segs.append((mid, s_idx, reasons))
                continue
            orig_input = orig_entry[1]
            vag_ranges = orig_input.get("vag", [])
            covered_w = [(c["w"][0], c["w"][1]) for c in norm_cits] + [(v[0], v[1]) for v in vag_ranges]

            for z in zones:
                z_len_w = z["end_w"] - z["start_w"] + 1
                z_has_specific_locator = z_len_w >= 2 and any(
                    re.search(
                        r"\([א-ת\"׳']{1,5}[:.]?\)|שם$|^אמור$|^תצא$|^בראשית$|^שמות$|^ויקרא$|^במדבר$|^דברים$",
                        tokens[k]["raw"].strip(",.;:"),
                    )
                    for k in range(z["start_w"], min(len(tokens), z["end_w"] + 1))
                )
                if z["cue_kind"] in STRICT_EXPLICIT_KINDS and (z_len_w >= 4 or z_has_specific_locator):
                    if not any(cw1 >= z["start_w"] and cw0 <= z["end_w"] for cw0, cw1 in covered_w):
                        reasons.append(f"uncovered_explicit_zone:{z['cue_kind']}@{z['start_w']}")

            # Validate editorial fields
            q_marks = [int(x) for x in (ext.get("q_marks") or []) if isinstance(x, int) and 0 <= x < W]
            sent_dots = [int(x) for x in (ext.get("sent_dots") or []) if isinstance(x, int) and 0 <= x < W]
            colons = [int(x) for x in (ext.get("colons") or []) if isinstance(x, int) and 0 <= x < W]
            quotes_clean: list[list[int]] = []
            for qp in ext.get("quotes") or []:
                if isinstance(qp, list) and len(qp) == 2:
                    qs = snap_word_span(tokens, qp[0], qp[1])
                    if qs:
                        quotes_clean.append([qs[0], qs[1]])

            if W >= 35 and (len(sent_dots) + len(q_marks)) == 0:
                reasons.append("no_sentence_punctuation_on_substantive_segment")

            raw_splits = ext.get("splits") or []
            clean_splits: list[int] = []
            if W >= 150 and raw_splits:
                prev_sw = 0
                for sp_idx, item_sp in enumerate(raw_splits):
                    sw = item_sp[0] if isinstance(item_sp, list) and item_sp else item_sp
                    if not isinstance(sw, int) or not (prev_sw < sw < W):
                        reasons.append(f"non_monotonic_or_oob_split_{sp_idx}:{item_sp}")
                        break
                    split_bad = False
                    for c in norm_cits:
                        cw0, cw1 = c["w"]
                        if cw0 < sw <= cw1:
                            if (sw - cw0) <= (cw1 + 1 - sw) and cw0 > prev_sw + 12:
                                sw = cw0
                            elif cw1 + 1 < W:
                                sw = cw1 + 1
                            else:
                                reasons.append(f"split_inside_citation:{sw}_in_{cw0}..{cw1}")
                                split_bad = True
                                break
                    if not split_bad and any(c["w"][0] < sw <= c["w"][1] for c in norm_cits):
                        reasons.append(f"split_inside_citation_after_snap:{sw}")
                        split_bad = True
                    if split_bad:
                        break
                    if (sw - prev_sw) < 12 or (W - sw) < 12:
                        reasons.append(f"split_too_close_to_edge:{sw}")
                        break
                    clean_splits.append(sw)
                    prev_sw = sw

            raw_sub_steps = [str(x).strip() for x in (ext.get("sub_steps") or []) if str(x).strip()]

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
                    **({"sub_steps": raw_sub_steps} if raw_sub_steps else {}),
                }

    retry_dir = paths.retry_dir
    if retry_dir.exists():
        for rf in retry_dir.glob("*.json"):
            rf.unlink()

    if failed_segs:
        retry_dir.mkdir(parents=True, exist_ok=True)
        # Group failing segments by mid
        by_mid_retry: dict[str, dict[str, Any]] = {}
        no_input: list[tuple[str, int]] = []
        for mid, s_idx, reasons in failed_segs:
            entry = orig_seg_inputs.get((mid, s_idx))
            if entry is None:
                no_input.append((mid, s_idx))
                continue
            oa, s_obj = entry
            s_copy = dict(s_obj)
            s_copy["retry_reasons"] = reasons
            if mid not in by_mid_retry:
                by_mid_retry[mid] = {"id": mid, "oa": oa, "segs": []}
            by_mid_retry[mid]["segs"].append(s_copy)
        if no_input:
            record_pipeline_issue(
                STAGE,
                "segment_missing_batch_input",
                f"{len(no_input)} failed segment(s) have no cbatch_* input; no retry batch can be built for them",
                run_dir=str(paths.run_dir),
                examples=[f"{m}:{s}" for m, s in no_input[:10]],
            )

        retry_batches = pack_batches(
            list(by_mid_retry.values()),
            target_bytes=MAX_RETRY_BYTES,
            max_bytes=44_000,
            hard_cap_bytes=44_800,
            min_tail_items=1,
        )
        r_num = len(retry_batches)
        for r_idx, b_items in enumerate(retry_batches, 1):
            _write_retry_batch(retry_dir / f"retry_cbatch_{r_idx:02d}.json", b_items)

        print(f"CHECK-EXTRACT FAILED: {len(failed_segs)} segment(s) failed -> {r_num} retry batch(es) in {retry_dir}")
        for mid, s_idx, reasons in failed_segs[:20]:
            print(f"  - {mid}:{s_idx}: {reasons}")
        return 2

    all_srefs: set[str] = set()
    total_ext_cits = 0
    for segs_dict in normalized_by_mid.values():
        for sobj in segs_dict.values():
            for c in sobj["cits"]:
                total_ext_cits += 1
                sr = c["sref"]
                if not get_works_registry().is_external_ref(sr) and not hrr.is_non_classical_ref(sr):
                    all_srefs.add(sr)

    all_alias_candidates = {a for sr in all_srefs for a in ref_aliases(sr) if a}
    missing_srefs: list[str] = []
    with _connect_existing_db(DB_PATH) as conn:
        existing_segs = smio.fetch_existing_refs(conn, "segments", "sefaria_ref", all_alias_candidates)
        unmatched_aliases = sorted(all_alias_candidates - existing_segs)
        existing_prefixes: set[str] = set()
        for al in unmatched_aliases:
            for sep in (":", " "):
                lo, hi = smio.sql_prefix_range(f"{al}{sep}")
                if conn.execute(
                    "SELECT 1 FROM segments WHERE sefaria_ref >= ? AND sefaria_ref < ? LIMIT 1", (lo, hi)
                ).fetchone():
                    existing_prefixes.add(al)
                    break

    for sr in sorted(all_srefs):
        als = ref_aliases(sr)
        if any(a in existing_segs or a in existing_prefixes for a in als):
            continue
        missing_srefs.append(sr)

    smio.atomic_write_json(paths.normalized_path, normalized_by_mid, indent=None)
    smio.atomic_write_json(paths.missing_srefs_path, missing_srefs, indent=2)
    print(
        f"CHECK-EXTRACT PASSED! {len(normalized_by_mid)}/{len(tok_index)} maamarim, "
        f"{sum(len(v) for v in normalized_by_mid.values())}/{sum(len(m.get('segments') or {}) for m in tok_index.values())} body segments, "
        f"{total_ext_cits} extracted citations ({len(all_srefs)} unique Sefaria refs, "
        f"{len(missing_srefs)} missing from local SQLite)."
    )
    return 0


_effective_learning_path = functools.partial(resolve_learning_path, repo_root=ROOT)


def run_resolve_refs(
    run_dir: str | Path | None = None,
    *,
    learning_path: Path | None = None,
) -> int:
    paths = _resolve_paths(run_dir)
    if not paths.normalized_path.is_file():
        record_pipeline_issue(
            STAGE,
            "normalized_missing",
            f"Missing {paths.normalized_path} (run check-extract first)",
            run_dir=str(paths.run_dir),
        )
        raise FileNotFoundError(f"Missing {paths.normalized_path}; run --stage check-extract first")
    norm_data = json.loads(paths.normalized_path.read_text(encoding="utf-8"))
    ref_map = (
        json.loads(paths.ref_map_path.read_text(encoding="utf-8")) if paths.ref_map_path.exists() else {"resolved": {}}
    )
    map_res = ref_map.get("resolved", {})
    eff_lp = _effective_learning_path(paths.run_dir, learning_path=learning_path)
    store = AdaptiveLearningStore.load(eff_lp) if eff_lp and eff_lp.exists() else None
    rejected_citation_refs = store.get_active_set("core_citation", "rejected_citation_refs") if store else set()
    rejected_citation_pairs = store.get_active_set("core_citation", "rejected_citation_pairs") if store else set()
    raw_witness_upgrades = store.get_active_payloads("core_citation", "learned_witness_upgrades") if store else {}
    upgrades_by_old_anchor: dict[tuple[str, str], str] = {}
    upgrades_by_old: dict[str, str] = {}
    for u_key, u_meta in raw_witness_upgrades.items():
        if not isinstance(u_meta, dict):
            continue
        old_r = str(u_meta.get("old_ref") or "").strip()
        new_r = str(u_meta.get("new_ref") or u_meta.get("upgraded_ref") or "").strip()
        if not old_r and "=>" in u_key:
            old_r, _, new_r_k = u_key.partition("=>")
            new_r = new_r or new_r_k.strip()
        if old_r and new_r:
            anc_k = czm.norm_cons(str(u_meta.get("anchor_text") or ""))
            if anc_k:
                upgrades_by_old_anchor[(old_r, anc_k)] = new_r
                upgrades_by_old_anchor[(old_r, anc_k[:120])] = new_r
            else:
                upgrades_by_old.setdefault(old_r, new_r)
    skips = SkipCounter("resolve_refs", logger=log)

    # Self-healing offline index pass: if --stage fetch-missing populated local_db/sefaria_raw/cited_refs/,
    # index cached payloads for any remaining missing_srefs before resolving.
    if (
        DB_PATH.exists()
        and paths.missing_srefs_path.exists()
        and ftr.CITED_REFS_DIR.exists()
        and DB_PATH.resolve() == (ROOT / "local_db" / "sefaria.sqlite").resolve()
    ):
        ftr.index_cached_cited_refs()

    hrr._load_local_cache(force=True)
    candidate_refs: set[str] = set(upgrades_by_old.values()) | set(upgrades_by_old_anchor.values())
    prefix_roots: set[str] = set()
    for segs_dict in norm_data.values():
        for sobj in segs_dict.values():
            for cit in sobj.get("cits") or []:
                sr = str(cit.get("sref") or "").strip()
                if not sr:
                    continue
                for cr in ref_aliases(sr):
                    candidate_refs.add(cr)
                    prefix_roots.add(cr)
                    m_rng = re.match(r"^(.+?\s+\d+):(\d+)-(\d+)$", cr)
                    if m_rng:
                        v1, v2 = int(m_rng.group(2)), int(m_rng.group(3))
                        if 0 < (v2 - v1) <= 15:
                            candidate_refs.update(f"{m_rng.group(1)}:{vi}" for vi in range(v1, v2 + 1))
                m_info = map_res.get(sr)
                if isinstance(m_info, dict) and m_info.get("canon_ref"):
                    for cr in ref_aliases(str(m_info["canon_ref"])):
                        candidate_refs.add(cr)
                        prefix_roots.add(cr)

    with ExitStack() as stack:
        conn = stack.enter_context(_connect_existing_db(DB_PATH))
        db_by_ref: dict[str, tuple[Any, ...]] = dict(smio.fetch_segments_map_by_refs(conn, candidate_refs))

        # Index prefix -> subsegments only for candidate prefix roots using B-tree range scans
        sub_by_prefix: dict[str, list[str]] = {}
        for pref_root in sorted(prefix_roots):
            if not pref_root:
                continue
            for sep in (":", " "):
                lo, hi = smio.sql_prefix_range(f"{pref_root}{sep}")
                for row in conn.execute(
                    "SELECT sefaria_ref, sefaria_url, category, he_text, he_ref "
                    "FROM segments WHERE sefaria_ref >= ? AND sefaria_ref < ? LIMIT 80",
                    (lo, hi),
                ):
                    sref_sub = str(row[0])
                    db_by_ref.setdefault(sref_sub, tuple(row))
                    sub_by_prefix.setdefault(pref_root, []).append(sref_sub)

        comparative_by_key: dict[tuple[str, str], dict[str, Any]] = {}

        def resolve_to_sqlite_row(
            req_sref: str, exact_text: str, cmode: str
        ) -> tuple[str, tuple[Any, ...], float] | None:
            # 0. Honor promoted witness upgrades from AdaptiveLearningStore first
            norm_ex_key = czm.norm_cons(exact_text)
            up_ref = ""
            if norm_ex_key and (req_sref, norm_ex_key) in upgrades_by_old_anchor:
                up_ref = upgrades_by_old_anchor[(req_sref, norm_ex_key)]
            elif norm_ex_key and (req_sref, norm_ex_key[:120]) in upgrades_by_old_anchor:
                up_ref = upgrades_by_old_anchor[(req_sref, norm_ex_key[:120])]
            elif req_sref in upgrades_by_old:
                up_ref = upgrades_by_old[req_sref]
            elif norm_ex_key and f"{req_sref}|{norm_ex_key}" in raw_witness_upgrades:
                up_meta = raw_witness_upgrades[f"{req_sref}|{norm_ex_key}"]
                up_ref = str(up_meta.get("new_ref") or up_meta.get("upgraded_ref") or "").strip()
            if up_ref and up_ref in db_by_ref:
                up_row = db_by_ref[up_ref]
                return up_ref, up_row, czm.asymmetric_word_overlap(exact_text, up_row[3])

            # 0b. Honor promoted Rabbinic paraphrase -> classical primary redirects from AdaptiveLearningStore
            if store is not None and cmode in ("paraphrase", "implicit_allusion", "direct_quote"):
                redir_ref = store.lookup_paraphrase_redirect(exact_text)
                if redir_ref and redir_ref != req_sref:
                    redir_row = db_by_ref.get(redir_ref)
                    if redir_row is None:
                        r_hit = conn.execute(
                            "SELECT sefaria_ref, sefaria_url, category, he_text, he_ref FROM segments WHERE sefaria_ref=?",
                            (redir_ref,),
                        ).fetchone()
                        if r_hit:
                            redir_row = tuple(r_hit)
                            db_by_ref[redir_ref] = redir_row
                    if redir_row is not None:
                        r_ov = czm.asymmetric_word_overlap(exact_text, redir_row[3])
                        if r_ov >= 0.45:
                            return redir_ref, redir_row, r_ov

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

            def _missing_rare_words_for_best() -> list[str]:
                if not best_sub or best_sub[2] >= 0.90:
                    return []
                q_c = czm.norm_cons(rtr.expand_unambiguous_acronyms_for_search(exact_text))
                cand_words = [w for w in q_c.split() if len(w) >= 3 and w not in czm.STOPWORDS_HE]
                if not cand_words:
                    return []
                best_txt = best_sub[1][3] or ""
                best_stems = set()
                for bw in czm.norm_cons(czm.expand_aramaic_abbrs(best_txt)).split():
                    if bw:
                        best_stems.add(czm.skeleton_vav_yod(bw))
                        bw_np = hn_strip_proclitics(bw, max_strip=1, min_stem_len=3)
                        if bw_np != bw:
                            best_stems.add(czm.skeleton_vav_yod(bw_np))
                rare_hits: list[str] = []
                for cw in cand_words:
                    sk = czm.skeleton_vav_yod(cw)
                    cw_np = hn_strip_proclitics(cw, max_strip=1, min_stem_len=3)
                    sk_np = czm.skeleton_vav_yod(cw_np) if cw_np != cw else ""
                    if sk in best_stems or (sk_np and sk_np in best_stems):
                        continue
                    probe_w = cw_np
                    try:
                        cnt_rows = conn.execute(
                            "SELECT 1 FROM segments_fts WHERE he_consonants MATCH ? LIMIT 80",
                            (f'"{probe_w}"',),
                        ).fetchall()
                        if 0 < len(cnt_rows) < 80:
                            rare_hits.append(probe_w)
                    except sqlite3.Error:
                        continue
                return rare_hits

            rare_missing = _missing_rare_words_for_best() if (best_sub and best_sub[2] >= 0.35) else []
            if best_sub and best_sub[2] >= 0.35 and not rare_missing:
                return best_sub

            # FTS5 off-by-one / sibling verse / rare-word lexical rescue for verbatim quotes
            q_cons = czm.norm_cons(rtr.expand_unambiguous_acronyms_for_search(exact_text))
            sig_words = [w for w in q_cons.split() if len(w) >= 2 and w not in czm.STOPWORDS_HE]
            req_cat = hrr.citation_category_for_ref(req_sref)
            if len(sig_words) >= 3 or rare_missing:
                fts_terms = rare_missing[:3] if rare_missing else sig_words[:4]
                fts_q = " ".join(f'"{w}"' for w in fts_terms)
                try:
                    fts_rows = conn.execute(
                        """
                        SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text, s.he_ref
                        FROM segments_fts f
                        JOIN segments s ON s.rowid = f.rowid
                        WHERE f.he_consonants MATCH ?
                          AND s.word_count <= 2500
                          AND s.category != 'shem_mishmuel'
                          AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
                        LIMIT 250
                        """,
                        (fts_q,),
                    ).fetchall()
                except sqlite3.Error as e:
                    # Malformed FTS5 query (odd token) or missing FTS table: skip the rescue, but count it.
                    skips.add("fts_query_error", example=f"{req_sref}: {e}")
                    fts_rows = []
                fts_best = None
                reg_v = get_works_registry()
                norm_anchor = czm.norm_cons(exact_text) if hasattr(czm, "norm_cons") else ""
                for f_row in fts_rows:
                    fsr = str(f_row[0])
                    if fsr in rejected_citation_refs:
                        continue
                    if make_core_pair_key(exact_text, fsr) in rejected_citation_pairs or (
                        norm_anchor and f"{norm_anchor}|{fsr}" in rejected_citation_pairs
                    ):
                        continue
                    if hrr.is_non_classical_ref(fsr) or fsr.startswith("Shem MiShmuel"):
                        continue
                    row = db_by_ref.setdefault(fsr, tuple(f_row))
                    if not row[3] or len(row[3]) > 20000:
                        continue
                    cand_cat = hrr.citation_category_for_ref(fsr, row[2])
                    if cand_cat == "shem_mishmuel":
                        continue
                    if reg_v.normalize_citation_category(cand_cat) == "acharonim_chassidus" and (
                        reg_v.normalize_citation_category(req_cat) != "acharonim_chassidus"
                    ):
                        continue
                    if rare_missing and not is_primary_classical_witness(fsr, row[2] or "", cand_cat):
                        continue
                    ov = czm.asymmetric_word_overlap(exact_text, row[3])
                    if rare_missing:
                        row_cons = czm.norm_cons(row[3])
                        if not any(rm in row_cons for rm in rare_missing):
                            continue
                        row_stems = ccb._stem_set_for_text(row[3])
                        q_sig = [w for w in sig_words if len(w) >= 3]
                        matched_cnt = sum(1 for qw in q_sig if ccb._word_matches_stems(qw, row_stems))
                        min_ov = max(0.35, (best_sub[2] - 0.05) if best_sub else 0.35)
                        if matched_cnt < 2 or ov < min_ov:
                            continue
                    elif ov < 0.85:
                        continue
                    cand_tier, _ = classify_witness_chronology(fsr, row[2] or cand_cat)
                    cat_p = czm.CLASSICAL_CAT_PRIORITY.get(reg_v.normalize_citation_category(cand_cat), 50)
                    same_cat_bonus = 1 if (req_cat == "tanach" and cand_cat == "tanach") else 0
                    cand_tuple = (same_cat_bonus, ov, -cand_tier, -cat_p, fsr, row)
                    if fts_best is None or cand_tuple > fts_best:
                        fts_best = cand_tuple
                if fts_best:
                    if not best_sub or rare_missing or fts_best[1] > best_sub[2] + 0.15 or best_sub[2] < 0.35:
                        if best_sub and rare_missing and fts_best[4] != best_sub[0] and best_sub[2] >= 0.45:
                            comparative_by_key[(fts_best[4], norm_ex_key)] = {
                                "mode": "comparative_witness_ab",
                                "candidate_b_ref": best_sub[0],
                                "candidate_b_text": center_excerpt(best_sub[1][3], exact_text, 400),
                                "missing_rare_tokens": rare_missing,
                            }
                        return fts_best[4], fts_best[5], fts_best[1]
                    if rare_missing and fts_best[4] != best_sub[0]:
                        comparative_by_key[(best_sub[0], norm_ex_key)] = {
                            "mode": "comparative_witness_ab",
                            "candidate_b_ref": fts_best[4],
                            "candidate_b_text": center_excerpt(fts_best[5][3], exact_text, 400),
                            "missing_rare_tokens": rare_missing,
                        }

            if best_sub and best_sub[2] >= 0.35:
                return best_sub

            if best_sub and best_from_parent and best_sub[2] < 0.15:
                return None

            return best_sub

        def map_to_external_fallback(sref: str) -> tuple[str, str] | None:
            """Convert genuine named classical, liturgical, or Vilna-Zohar refs absent from SQLite into clean Hebrew External refs."""
            sr = (sref or "").strip().rstrip(".,;: ")
            reg = get_works_registry()
            if not sr or hrr.is_non_classical_ref(sr):
                return None

            m_z = re.match(r"^Zohar\s+(\d+):(\d+)([ab])$", sr)
            if m_z:
                v_h = hrr.int_to_hebrew_gematria(int(m_z.group(1)))
                d_h = hrr.int_to_hebrew_gematria(int(m_z.group(2)))
                a_h = "ע״א" if m_z.group(3) == "a" else "ע״ב"
                return f"זוהר הקדוש ח״{v_h.rstrip('׳')} דף {d_h} {a_h}", "zohar_kabbalah"
            if sr == "Zohar":
                return "זוהר הקדוש", "zohar_kabbalah"

            # Canonical full Hebrew resolution via hebrew_ref_resolver
            try:
                resolved_he = hrr.resolve_hebrew_ref(sr)
                if resolved_he and not hrr.ASCII_ALPHA_RE.search(resolved_he):
                    cat = reg.normalize_citation_category(hrr.citation_category_for_ref(sr))
                    return resolved_he, cat
            except (KeyError, ValueError, TypeError, IndexError, AttributeError) as e:
                skips.add("external_fallback_label_error", example=f"{sr}: {type(e).__name__}: {e}")

            # Fallback to canonical work title & category from WorksRegistry
            w_ent = reg.lookup_sefaria(sr)
            if (
                w_ent is not None
                and not w_ent.is_umbrella
                and w_ent.sefer_he
                and not hrr.ASCII_ALPHA_RE.search(w_ent.sefer_he)
                and not reg.is_non_classical_text(w_ent.sefer_en)
            ):
                return w_ent.sefer_he, reg.normalize_citation_category(w_ent.category)
            return None

        resolved_all: dict[str, dict[str, Any]] = {}
        stats = {
            "total": 0,
            "sqlite_resolved": 0,
            "external": 0,
            "ext_provider_resolved": 0,
            "rescued_or_sub": 0,
            "dropped_missing": 0,
        }
        label_errors: list[str] = []
        missing_report: list[dict[str, str]] = []
        still_missing_downloadable: list[str] = []
        ext_matcher = esr.LocalMultiProviderMatcher(db_path=DB_PATH)
        stack.callback(ext_matcher.close)

        reg_res = get_works_registry()
        for mid, segs_dict in sorted(norm_data.items()):
            resolved_all[mid] = {}
            for s_key, sobj in sorted(segs_dict.items(), key=lambda kv: int(kv[0])):
                new_cits: list[dict[str, Any]] = []
                for cit in sobj["cits"]:
                    stats["total"] += 1
                    sref = cit["sref"]
                    ex = cit["exact_text"]
                    cmode = cit["m"]

                    if reg_res.is_external_ref(sref):
                        ext_title = reg_res.strip_external_ref_prefix(sref)
                        if hrr.ASCII_ALPHA_RE.search(ext_title) or not ext_title:
                            missing_report.append(
                                {"mid": mid, "seg": s_key, "sref": sref, "reason": "bad_external_title"}
                            )
                            stats["dropped_missing"] += 1
                            continue
                        w_ext = reg_res.lookup_any("external_segments", sref, work_he=ext_title)
                        if w_ext is not None:
                            cat = reg_res.normalize_citation_category(w_ext.category)
                        else:
                            meta_ext = wm.resolve_external_book_meta(sref)
                            cat = (
                                reg_res.normalize_citation_category(meta_ext[0]) if meta_ext else "acharonim_chassidus"
                            )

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
                        if (
                            sref
                            and not reg_res.is_external_ref(sref)
                            and not hrr.is_non_classical_ref(sref)
                            and hrr.ASCII_ALPHA_RE.search(sref)
                            and sref not in still_missing_downloadable
                        ):
                            still_missing_downloadable.append(sref)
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
                        missing_report.append(
                            {"mid": mid, "seg": s_key, "sref": sref, "ex": ex[:70], "reason": "not_in_sqlite"}
                        )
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
                    entry_out: dict[str, Any] = {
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
                    comp = comparative_by_key.get((fin_sref, czm.norm_cons(ex)))
                    if comp is not None:
                        entry_out["comparative_rival"] = comp
                    new_cits.append(entry_out)
                    stats["sqlite_resolved"] += 1

                resolved_all[mid][s_key] = {**sobj, "cits": new_cits}

    smio.atomic_write_json(paths.resolved_path, resolved_all, indent=None)
    smio.atomic_write_json(paths.missing_srefs_path, still_missing_downloadable, indent=2)
    smio.atomic_write_json(
        paths.run_dir / "resolve_refs_report.json",
        {
            "stats": stats,
            "label_errors": label_errors,
            "missing": missing_report,
            "downloadable_missing_srefs": still_missing_downloadable,
        },
        indent=2,
    )
    skips.log_summary()
    skips.flush(stage=STAGE)
    print(
        f"RESOLVE-REFS complete: {stats} | label_errors={len(label_errors)} "
        f"| missing={len(missing_report)} | downloadable_missing_srefs={len(still_missing_downloadable)}"
    )
    if still_missing_downloadable:
        print(
            f"  [Step 4.5 hint] {len(still_missing_downloadable)} proposed Sefaria ref(s) missing from SQLite; "
            f"run `--stage fetch-missing --run-dir {paths.run_dir}` then re-run `--stage resolve-refs`."
        )
    if label_errors:
        print("  Label errors (add to hebrew_ref_resolver.py!):")
        for le in label_errors[:25]:
            print("   -", le)
        return 1
    if missing_report:
        print("  Missing refs sample:", missing_report[:15])
    return 0


def run_fetch_missing(run_dir: str | Path | None = None) -> int:
    """Fetch any uncached Sefaria refs recorded in `<run_dir>/missing_srefs.json` (requires network)."""
    paths = _resolve_paths(run_dir)
    if not paths.missing_srefs_path.is_file():
        print(f"No {paths.missing_srefs_path} found; nothing to fetch.")
        return 0
    raw = smio.fast_loads(paths.missing_srefs_path.read_bytes())
    refs = (
        raw.get("downloadable_missing_srefs") or [] if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    )
    if not refs:
        print("missing_srefs.json is empty; nothing to fetch.")
        return 0
    refs_list_path = paths.missing_srefs_path
    if isinstance(raw, dict):
        refs_list_path = paths.run_dir / "missing_srefs_list.json"
        smio.atomic_write_json(refs_list_path, refs, indent=2)
    return int(ftr.fetch_refs_list(refs_list_path))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["check-extract", "resolve-refs", "fetch-missing"])
    ap.add_argument(
        "--run-dir",
        required=True,
        help="Run directory containing extract_batches/ and extracted/ (required; no default run)",
    )
    ap.add_argument("--learning-path", default=None, help="Optional override path to pipeline_learning.json")
    args = ap.parse_args(argv)
    run_dir = Path(args.run_dir)
    configure_run_dir(run_dir)
    if args.stage == "check-extract":
        return run_check_extract(run_dir)
    if args.stage == "fetch-missing":
        return run_fetch_missing(run_dir)
    lp = Path(args.learning_path) if args.learning_path else None
    return run_resolve_refs(run_dir, learning_path=lp)


if __name__ == "__main__":
    sys.exit(main())
