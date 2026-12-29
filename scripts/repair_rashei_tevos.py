#!/usr/bin/env python3
"""
Audit, batch-disambiguate, and rebuild all `rashei_tevos[]` entries across data/maamarim/.

Modes:
  --audit            Audit every gershayim and geresh token across all 96 shards.
  --prepare-batches  Emit compact JSON batches (<= 28 KB each) for polysemous acronyms/geresh.
  --apply            Validate authored contextual resolutions, persist
                     local_db/rashei_tevos_contextual_overrides.json, rebuild rashei_tevos[]
                     on all shards, and refresh data/manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import rashei_tevos_resolver as rtr
from smlib.adaptive_learning import (
    DEFAULT_LEARNING_PATH,
    AdaptiveLearningStore,
    get_cached_learning_store,
    is_plausible_rt_expansion,
    sync_rt_overrides_to_learning,
)
from smlib.batching import pack_batches
from smlib.blind import gate
from smlib.hebrew_text import clean_html, trim_word_boundary
from smlib.adaptive_patterns import load_effective_pattern_tuple_from_disk
from smlib.io import atomic_write_json, safe_slug, serialize_json_bytes
from smlib.schemas import RTDisambiguationDecision, load_corpus_shards, load_range_plan

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
SEFARIA_RAW_DIR = ROOT / "local_db" / "sefaria_raw"
BATCHES_DIR = ROOT / "local_db" / "rt_disambig_batches"
AUTHORED_DIR = ROOT / "local_db" / "rt_disambig_authored"
MAX_BATCH_BYTES = 46_080
TARGET_BATCH_BYTES = 41_500
TAIL_MERGE_BATCH_BYTES = 44_800


def _get_corrupt_substrings(learning_path: Path | None = None) -> tuple[str, ...]:
    return load_effective_pattern_tuple_from_disk("corrupt_rt_prefixes", learning_path=learning_path)


CORRUPT_SUBSTRINGS: tuple[str, ...] = _get_corrupt_substrings()


def _context_hint(seg: dict[str, Any], mavo: dict[str, Any]) -> str:
    parts = [seg.get("step_he") or ""]
    parts.extend(sb["step_he"] for sb in (seg.get("editorial") or {}).get("sub_segments", []) if sb.get("step_he"))
    if mavo.get("summary_he"):
        parts.append(mavo["summary_he"])
    return trim_word_boundary(" | ".join(p for p in parts if p), 220)


def _marked_raw_window(raw: str, start: int, end: int) -> str:
    lo = max(0, start - 60)
    hi = min(len(raw), end + 60)
    return f"{raw[lo:start]}[[{raw[start:end]}]]{raw[end:hi]}"


def _scan_units_into_inventory(units: list[dict[str, Any]]) -> dict[str, Any]:
    g2_counts = Counter()
    exempt_counts = Counter()
    det_counts = Counter()
    poly_items: list[dict[str, Any]] = []
    unknown_g2: list[tuple[str, str, int, int, str]] = []
    geresh_det_counts = Counter()
    geresh_skip_counts = Counter()
    corrupt_hits: list[str] = []

    seq = 0
    for doc in units:
        mid = doc["maamar_id"]
        mavo = doc.get("mavo") or {}
        for seg in doc.get("segments", []):
            sidx = int(seg["seg_index"])
            raw = seg.get("source_raw") if seg.get("source_raw") is not None else (seg.get("raw") or "")
            ctx_h = _context_hint(seg, mavo)

            for m in rtr.GERSHAYIM_RE.finditer(raw):
                start, end = m.start(), m.end()
                tok = m.group(0)
                ntok = rtr.normalize_tok(tok)
                g2_counts[ntok] += 1

                exempt, reason = rtr.is_exempt_gershayim_token(raw, start, end, ntok)
                if exempt:
                    exempt_counts[reason] += 1
                    continue

                det_exp, poly_opts, status = rtr.resolve_gershayim_token(raw, start, end, ntok)
                if det_exp:
                    det_counts[status] += 1
                    corrupt_hits.extend(
                        f"{mid}:{sidx} {tok} -> {det_exp}" for bad in _get_corrupt_substrings() if bad in det_exp
                    )
                elif poly_opts:
                    seq += 1
                    poly_items.append(
                        {
                            "item_id": f"rt_{seq:04d}",
                            "maamar_id": mid,
                            "seg_index": sidx,
                            "char_start": start,
                            "char_end": end,
                            "abbr": tok,
                            "norm_abbr": ntok,
                            "allowed_options": poly_opts,
                            "raw_context": _marked_raw_window(raw, start, end),
                            "context_hint": ctx_h,
                        }
                    )
                else:
                    unknown_g2.append((ntok, mid, sidx, start, _marked_raw_window(raw, start, end)))

            for m in rtr.GERESH_RE.finditer(raw):
                start, end = m.start(), m.end()
                tok = m.group(0)
                ntok = rtr.normalize_tok(tok)
                det_exp, poly_opts, status = rtr.resolve_geresh_token(raw, start, end, ntok)
                if det_exp:
                    geresh_det_counts[ntok] += 1
                elif poly_opts:
                    seq += 1
                    poly_items.append(
                        {
                            "item_id": f"rt_{seq:04d}",
                            "maamar_id": mid,
                            "seg_index": sidx,
                            "char_start": start,
                            "char_end": end,
                            "abbr": tok,
                            "norm_abbr": ntok,
                            "allowed_options": poly_opts,
                            "raw_context": _marked_raw_window(raw, start, end),
                            "context_hint": ctx_h,
                        }
                    )
                else:
                    geresh_skip_counts[ntok] += 1

    return {
        "shards": len(units),
        "g2_total": sum(g2_counts.values()),
        "g2_unique": len(g2_counts),
        "exempt_counts": exempt_counts,
        "det_counts": det_counts,
        "poly_items": poly_items,
        "unknown_g2": unknown_g2,
        "geresh_det_counts": geresh_det_counts,
        "geresh_skip_counts": geresh_skip_counts,
        "corrupt_hits": corrupt_hits,
    }


def collect_corpus_inventory() -> dict[str, Any]:
    shards = sorted(SHARDS_DIR.rglob("*.json"))
    units = [json.loads(p.read_text(encoding="utf-8")) for p in shards]
    return _scan_units_into_inventory(units)


def collect_run_inventory(run_dir: Path) -> dict[str, Any]:
    """Audit raw segments for a pre-merge run directory (`split_units.json`, `raw_ingested.json`, or `range_plan.json`)."""
    split_units_path = run_dir / "split_units.json"
    if split_units_path.exists():
        split_doc = json.loads(split_units_path.read_text(encoding="utf-8"))
        return _scan_units_into_inventory(list(split_doc.get("units") or []))

    raw_ingested_path = run_dir / "raw_ingested.json"
    if raw_ingested_path.exists():
        raw_doc = json.loads(raw_ingested_path.read_text(encoding="utf-8"))
        units_raw = raw_doc.get("maamarim") if isinstance(raw_doc, dict) else None
        if isinstance(units_raw, list):
            return _scan_units_into_inventory(units_raw)

    plan = load_range_plan(run_dir)
    units: list[dict[str, Any]] = []
    for target in plan.targets:
        sec_id = target.section_id
        sec_slug = safe_slug(sec_id)
        text_cache = SEFARIA_RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
        if not text_cache.exists():
            alt_slug = re.sub(r"[^a-z0-9_]+", "_", sec_id.lower()).strip("_")
            alt_cache = SEFARIA_RAW_DIR / f"shem_mishmuel_{alt_slug}_text.json"
            if alt_cache.exists():
                text_cache = alt_cache
        if not text_cache.exists():
            continue
        raw_doc = json.loads(text_cache.read_text(encoding="utf-8"))
        he_chapters = raw_doc.get("he") or []
        if he_chapters and isinstance(he_chapters[0], str):
            he_chapters = [he_chapters]
        ch_start = int(target.chapter_start or 1)
        ch_end = min(int(target.chapter_end or len(he_chapters)), len(he_chapters))
        for ch_num in range(ch_start, ch_end + 1):
            ch_segs = he_chapters[ch_num - 1]
            if isinstance(ch_segs, str):
                ch_segs = [ch_segs]
            units.append(
                {
                    "maamar_id": f"{sec_id}-ch{ch_num:03d}",
                    "mavo": {},
                    "segments": [
                        {"seg_index": s_idx, "source_raw": clean_html(str(seg_txt or ""))}
                        for s_idx, seg_txt in enumerate(ch_segs, 1)
                        if str(seg_txt or "").strip()
                    ],
                }
            )
    return _scan_units_into_inventory(units)


def run_audit(run_dir: Path | None = None, *, ranker: Any = None) -> int:
    inv = collect_run_inventory(run_dir) if run_dir is not None else collect_corpus_inventory()
    poly_by_tok = Counter(it["norm_abbr"] for it in inv["poly_items"])
    unk_by_tok = Counter(u[0] for u in inv["unknown_g2"])

    print(f"Shards audited:        {inv['shards']}")
    print(f"Gershayim total/uniq:  {inv['g2_total']} / {inv['g2_unique']}")
    print(f"Exempt (year/folio/v): {dict(inv['exempt_counts'])}")
    print(f"Deterministic G2:      {sum(inv['det_counts'].values())} {dict(inv['det_counts'])}")
    print(f"Genuine Geresh det:    {sum(inv['geresh_det_counts'].values())} ({len(inv['geresh_det_counts'])} unique)")
    print(f"Skipped Geresh elis:   {sum(inv['geresh_skip_counts'].values())} ({len(inv['geresh_skip_counts'])} unique)")
    print(f"Polysemous to review:  {len(inv['poly_items'])} ({len(poly_by_tok)} unique forms)")
    print(f"Unknown G2 occurrences:{len(inv['unknown_g2'])} ({len(unk_by_tok)} unique forms)")
    print(f"Corrupt substrings:    {len(inv['corrupt_hits'])}")

    if poly_by_tok:
        print("\nPolysemous breakdown (top 40):")
        for k, v in poly_by_tok.most_common(40):
            print(f"  {v:3d}  {k}")

    if inv["unknown_g2"]:
        if ranker is None:
            import sefaria_nlp

            if sefaria_nlp.is_model_cached(sefaria_nlp.BERTEVOT_MODEL_ID):
                ranker = sefaria_nlp.BeRTevotRanker()
            else:
                print(
                    "Note: Sefaria/BeRTevot not cached locally; run `repair_rashei_tevos.py --download-bertevot` for neural suggestions."
                )
        print("\nUNACCOUNTED G2 SAMPLES:")
        seen_u = set()
        for ntok, mid, sidx, _start, ctx in inv["unknown_g2"]:
            if ntok not in seen_u:
                seen_u.add(ntok)
                print(f"  {ntok} ({unk_by_tok[ntok]}x) [{mid}:{sidx}]: {ctx}")
                if ranker is not None:
                    try:
                        l_br = ctx.find("[[")
                        r_br = ctx.find("]]", l_br + 2) if l_br != -1 else -1
                        if l_br != -1 and r_br != -1:
                            clean_ctx = ctx[:l_br] + ctx[l_br + 2 : r_br] + ctx[r_br + 2 :]
                            t_cs, t_ce = l_br, r_br - 2
                        else:
                            clean_ctx = ctx
                            t_cs, t_ce = 0, len(clean_ctx)
                        sugg = ranker.suggest_unknown_acronym(ntok, clean_ctx, t_cs, t_ce, top_k=3)
                        if sugg:
                            print("    BeRTevot suggestions:", ", ".join(f"{s} ({sc:.3f})" for s, sc in sugg))
                    except Exception as exc:
                        print(f"    BeRTevot lookup skipped: {exc}")
        return 1

    if inv["corrupt_hits"]:
        print("\nCORRUPT EXPANSIONS:")
        for ch in inv["corrupt_hits"][:20]:
            print(" ", ch)
        return 1

    print("\nAUDIT CLEAN: 0 unaccounted gershayim tokens and 0 corrupt expansions.")
    return 0


def _load_existing_contextual_overrides() -> dict[str, str]:
    """Load persisted contextual Rashei Tevos overrides `{maamar_id:seg:pos:abbr: exp}`."""
    if not rtr.CONTEXTUAL_OVERRIDES_PATH.exists():
        return {}
    doc = json.loads(rtr.CONTEXTUAL_OVERRIDES_PATH.read_text(encoding="utf-8"))
    gate(
        isinstance(doc, dict),
        "rashei_tevos",
        "corrupt_overrides",
        f"Corrupt rashei_tevos_contextual_overrides JSON at {rtr.CONTEXTUAL_OVERRIDES_PATH}",
    )
    raw_map = doc.get("overrides") or {}
    gate(
        isinstance(raw_map, dict),
        "rashei_tevos",
        "corrupt_overrides",
        f"Invalid 'overrides' field in {rtr.CONTEXTUAL_OVERRIDES_PATH}",
    )
    return {str(k): str(v) for k, v in raw_map.items() if str(k).strip() and str(v).strip()}


def _enrich_item_with_bertevot(
    lean_item: dict[str, Any],
    raw_seg: str,
    char_start: int,
    char_end: int,
    ranker: Any,
) -> dict[str, Any]:
    opts = list(lean_item.get("allowed_options") or [])
    if len(opts) < 2 or ranker is None:
        return lean_item
    ranked = ranker.rank_options(raw_seg, char_start, char_end, opts)
    if len(ranked) >= 2:
        lean_item = dict(lean_item)
        lean_item["bertevot_top"] = ranked[0][0]
        lean_item["bertevot_margin"] = round(float(ranked[0][1]) - float(ranked[1][1]), 4)
    return lean_item


def run_prepare_batches(
    *,
    rebuild_all: bool = False,
    ranker: Any = None,
) -> int:
    inv = collect_corpus_inventory()
    if inv["unknown_g2"] or inv["corrupt_hits"]:
        print("ERROR: Cannot prepare batches while unknown_g2 or corrupt_hits remain. Run --audit.")
        return 1

    all_poly = inv["poly_items"]
    existing_overrides = {} if rebuild_all else _load_existing_contextual_overrides()
    items: list[dict[str, Any]] = []
    reused_count = 0
    for it in all_poly:
        ov_key = f"{it['maamar_id']}:{it['seg_index']}:{it['char_start']}:{it['abbr']}"
        if ov_key in existing_overrides:
            reused_count += 1
        else:
            items.append(it)
    if reused_count:
        print(
            f"Reused {reused_count} existing contextual overrides; {len(items)} new polysemous items to review.",
            flush=True,
        )
    if len(items) > 600:
        print(f"WARNING: poly_items={len(items)} exceeds 600 threshold!")

    BATCHES_DIR.mkdir(parents=True, exist_ok=True)
    for old in BATCHES_DIR.glob("rtbatch_*.json"):
        old.unlink()
    AUTHORED_DIR.mkdir(parents=True, exist_ok=True)
    for old_auth in AUTHORED_DIR.glob("rtauthored_*.json"):
        old_auth.unlink()

    if not items:
        atomic_write_json(BATCHES_DIR / "rtbatch_meta.json", {"count": 0, "items": {}})
        print("Prepared 0 batches (all polysemous items already covered by contextual overrides).", flush=True)
        return 0

    if ranker is None:
        import sefaria_nlp

        if sefaria_nlp.is_model_cached(sefaria_nlp.BERTEVOT_MODEL_ID):
            ranker = sefaria_nlp.BeRTevotRanker()
        else:
            print(
                "Note: Sefaria/BeRTevot not cached locally; run `repair_rashei_tevos.py --download-bertevot` for neural priors."
            )

    raw_by_seg: dict[tuple[str, int], str] = {}
    needed_mids = {it["maamar_id"] for it in items}
    for mid_s, (_sp, doc) in load_corpus_shards(SHARDS_DIR).items():
        if mid_s in needed_mids:
            for seg in doc.get("segments") or []:
                raw_by_seg[(mid_s, int(seg["seg_index"]))] = str(seg.get("source_raw") or "")

    lrn_store = (
        get_cached_learning_store(DEFAULT_LEARNING_PATH)
        if SHARDS_DIR.resolve().is_relative_to(ROOT.resolve())
        and rtr.CONTEXTUAL_OVERRIDES_PATH.resolve().is_relative_to(ROOT.resolve())
        else None
    )

    # Persist full item metadata locally; ship lean prompt items to subagents (<= 36 KB per batch)
    meta_by_id: dict[str, dict[str, Any]] = {}
    lean_items: list[dict[str, Any]] = []
    for it in items:
        meta_by_id[it["item_id"]] = {
            "item_id": it["item_id"],
            "maamar_id": it["maamar_id"],
            "seg_index": it["seg_index"],
            "char_start": it["char_start"],
            "char_end": it["char_end"],
            "abbr": it["abbr"],
        }
        opts_out = list(it["allowed_options"])
        lean_it: dict[str, Any] = {
            "item_id": it["item_id"],
            "abbr": it["abbr"],
            "allowed_options": opts_out,
            "raw_context": it["raw_context"],
            "context_hint": it["context_hint"],
        }
        seg_raw = raw_by_seg.get((it["maamar_id"], int(it["seg_index"])), it["raw_context"])
        if lrn_store is not None and seg_raw:
            cs_i, ce_i = int(it["char_start"]), int(it["char_end"])
            left_t = re.findall(r"\S+", seg_raw[:cs_i])
            right_t = re.findall(r"\S+", seg_raw[ce_i:])
            prior_exp = lrn_store.lookup_rt_context_prior(
                it["abbr"],
                prev_tok=left_t[-1] if left_t else "",
                next_tok=right_t[0] if right_t else "",
                allowed_options=opts_out,
            )
            if prior_exp:
                lean_it["learned_top"] = prior_exp
                if prior_exp in opts_out:
                    lean_it["allowed_options"] = [prior_exp] + [o for o in opts_out if o != prior_exp]
        if ranker is not None:
            lean_it = _enrich_item_with_bertevot(lean_it, seg_raw, it["char_start"], it["char_end"], ranker)
        lean_items.append(lean_it)

    atomic_write_json(BATCHES_DIR / "rtbatch_meta.json", {"count": len(meta_by_id), "items": meta_by_id})

    batches = pack_batches(
        lean_items,
        target_bytes=TARGET_BATCH_BYTES,
        max_bytes=TAIL_MERGE_BATCH_BYTES,
        hard_cap_bytes=MAX_BATCH_BYTES,
        serializer=lambda chunk: json.dumps(
            {"batch_id": "rtbatch_99", "count": len(chunk), "items": chunk},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8"),
        min_tail_items=3,
    )

    manifest_batches = []
    for b_idx, b_items in enumerate(batches, 1):
        b_path = BATCHES_DIR / f"rtbatch_{b_idx:02d}.json"
        doc = {
            "batch_id": f"rtbatch_{b_idx:02d}",
            "count": len(b_items),
            "items": b_items,
        }
        txt = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        gate(
            len(txt.encode("utf-8")) < MAX_BATCH_BYTES,
            "rt_prepare_batches",
            "batch_oversized",
            f"{b_path.name} exceeded {MAX_BATCH_BYTES} bytes ({len(txt.encode('utf-8'))})!",
        )
        atomic_write_json(b_path, doc, indent=None)
        manifest_batches.append((b_path.name, len(b_items), len(txt.encode("utf-8"))))

    print(f"Prepared {len(manifest_batches)} batches for {len(items)} polysemous items:")
    for name, cnt, sz in manifest_batches:
        print(f"  {name}: {cnt} items, {sz:,} bytes")
    return 0


def run_apply() -> int:
    meta_path = BATCHES_DIR / "rtbatch_meta.json"
    if meta_path.exists():
        expected_items = json.loads(meta_path.read_text(encoding="utf-8"))["items"]
    else:
        batch_files = sorted(p for p in BATCHES_DIR.glob("rtbatch_*.json") if p.name != "rtbatch_meta.json")
        if not batch_files:
            print("ERROR: No rtbatch_*.json files found. Run --prepare-batches first.")
            return 1
        expected_items = {}
        for bf in batch_files:
            bdoc = json.loads(bf.read_text(encoding="utf-8"))
            for it in bdoc["items"]:
                expected_items[it["item_id"]] = it

    overrides: dict[str, str] = _load_existing_contextual_overrides()
    resolutions: dict[str, str] = {}
    if expected_items:
        authored_files = sorted(AUTHORED_DIR.glob("rtauthored_*.json"))
        if not authored_files:
            print("ERROR: No rtauthored_*.json files found in local_db/rt_disambig_authored/.")
            return 1

        for af in authored_files:
            adoc = json.loads(af.read_text(encoding="utf-8"))
            rows = adoc if isinstance(adoc, list) else adoc.get("items", adoc.get("resolutions", []))
            for row in rows:
                dec = RTDisambiguationDecision.model_validate(row)
                if dec.item_id in expected_items and dec.expanded_he:
                    resolutions[dec.item_id] = dec.expanded_he

        missing = sorted(set(expected_items) - set(resolutions))
        if missing:
            print(f"ERROR: Missing {len(missing)} authored item_ids: {missing[:15]}")
            return 1

    def _check_rt_expansion(label: str, abbr: str, exp: str) -> str | None:
        if "/" in exp and "דפוס:" not in exp:
            return f"{label} ({abbr}): slash in '{exp}'"
        if any(bad in exp for bad in corrupt_subs):
            return f"{label} ({abbr}): corrupt '{exp}'"
        if not any("\u05d0" <= ch <= "\u05ea" for ch in exp):
            return f"{label} ({abbr}): non-Hebrew '{exp}'"
        if not is_plausible_rt_expansion(abbr, exp):
            return f"{label} ({abbr}): implausible '{exp}'"
        return None

    corrupt_subs = _get_corrupt_substrings()
    bad_rows = []
    for iid, exp in sorted(resolutions.items()):
        it = expected_items[iid]
        err = _check_rt_expansion(iid, str(it["abbr"]), exp)
        if err:
            bad_rows.append(err)
            continue
        ov_key = f"{it['maamar_id']}:{it['seg_index']}:{it['char_start']}:{it['abbr']}"
        overrides[ov_key] = exp

    for ov_k, exp in sorted(overrides.items()):
        parts = ov_k.split(":", 3)
        if len(parts) != 4:
            continue
        err = _check_rt_expansion(f"existing({ov_k})", parts[3], exp)
        if err:
            bad_rows.append(err)

    if bad_rows:
        print(f"ERROR: {len(bad_rows)} invalid authored resolutions:")
        for b in bad_rows[:20]:
            print(" ", b)
        return 1

    ov_doc = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(overrides),
        "overrides": overrides,
    }
    atomic_write_json(rtr.CONTEXTUAL_OVERRIDES_PATH, ov_doc)

    # Content-gated update across shards without touching source_raw, source_nikud, citations, parallels, or weave
    total_rt = 0
    written_shards = 0
    shards = sorted(SHARDS_DIR.rglob("*.json"))
    for p in shards:
        doc = json.loads(p.read_text(encoding="utf-8"))
        before_bytes = serialize_json_bytes(doc)
        mid = doc["maamar_id"]
        for seg in doc["segments"]:
            sidx = seg["seg_index"]
            rt_list = rtr.extract_rashei_tevos(
                seg["source_raw"],
                maamar_id=mid,
                seg_index=sidx,
                contextual_overrides=overrides,
            )
            seg["rashei_tevos"] = rt_list
            total_rt += len(rt_list)
        if serialize_json_bytes(doc) != before_bytes:
            atomic_write_json(p, doc)
            written_shards += 1

    manifest_path = DATA_DIR / "manifest.json"
    if written_shards and manifest_path.exists():
        mdoc = json.loads(manifest_path.read_text(encoding="utf-8"))
        mdoc["generated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(manifest_path, mdoc)

    if (
        overrides
        and SHARDS_DIR.resolve().is_relative_to(ROOT.resolve())
        and rtr.CONTEXTUAL_OVERRIDES_PATH.resolve().is_relative_to(ROOT.resolve())
    ):
        _ov_sig = hashlib.sha1("\n".join(f"{k}={v}" for k, v in sorted(overrides.items())).encode("utf-8")).hexdigest()[
            :10
        ]
        sync_tag = f"rt_apply:{_ov_sig}"
        AdaptiveLearningStore.locked_update(
            DEFAULT_LEARNING_PATH,
            lambda store: sync_rt_overrides_to_learning(
                rtr.CONTEXTUAL_OVERRIDES_PATH,
                SHARDS_DIR,
                store,
                run_id=sync_tag,
            ),
        )

    print(f"Applied {len(overrides)} contextual overrides across {len(shards)} shards ({written_shards} modified).")
    print(f"Total rashei_tevos spans emitted: {total_rt}")
    return 0


def run_eval_bertevot(*, ranker: Any = None, shards_dir: Path | None = None) -> int:
    """Benchmark `Sefaria/BeRTevot` top-1 accuracy against persisted contextual overrides."""
    eff_shards_dir = SHARDS_DIR if shards_dir is None else shards_dir
    overrides = _load_existing_contextual_overrides()
    if not overrides:
        print("No contextual overrides found to benchmark against.")
        return 1
    if ranker is None:
        import sefaria_nlp

        ranker = sefaria_nlp.BeRTevotRanker()

    docs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(eff_shards_dir.rglob("*.json"))]
    inv = _scan_units_into_inventory(docs)
    raw_by_seg: dict[tuple[str, int], str] = {}
    for doc in docs:
        for seg in doc.get("segments") or []:
            raw_by_seg[(doc["maamar_id"], int(seg["seg_index"]))] = str(seg.get("source_raw") or "")

    total = 0
    correct = 0
    high_margin_total = 0
    high_margin_correct = 0
    for it in inv["poly_items"]:
        ov_key = f"{it['maamar_id']}:{it['seg_index']}:{it['char_start']}:{it['abbr']}"
        gold = overrides.get(ov_key)
        if not gold or gold not in it["allowed_options"]:
            continue
        seg_raw = raw_by_seg.get((it["maamar_id"], int(it["seg_index"])), "")
        if not seg_raw:
            continue
        ranked = ranker.rank_options(seg_raw, it["char_start"], it["char_end"], it["allowed_options"])
        if not ranked:
            continue
        total += 1
        pred = ranked[0][0]
        margin = (ranked[0][1] - ranked[1][1]) if len(ranked) >= 2 else 1.0
        if pred == gold:
            correct += 1
        if margin >= ranker.cfg.min_confidence_margin:
            high_margin_total += 1
            if pred == gold:
                high_margin_correct += 1

    acc = (correct / total * 100.0) if total else 0.0
    hm_acc = (high_margin_correct / high_margin_total * 100.0) if high_margin_total else 0.0
    print(f"BeRTevot gold benchmark: {correct}/{total} ({acc:.1f}%) top-1")
    print(f"BeRTevot high-margin:    {high_margin_correct}/{high_margin_total} ({hm_acc:.1f}%)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Corpus-wide Rashei Tevos audit, batch prep, and application.")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--run-dir", help="Optional run directory to scope --audit before Step 6 merge")
    ap.add_argument("--prepare-batches", action="store_true")
    ap.add_argument(
        "--rebuild-all", action="store_true", help="Ignore existing contextual overrides when preparing batches"
    )
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--download-bertevot", action="store_true", help="Download Sefaria/BeRTevot into local HF cache")
    ap.add_argument(
        "--eval-bertevot", action="store_true", help="Evaluate Sefaria/BeRTevot against contextual overrides"
    )
    args = ap.parse_args()

    if args.download_bertevot:
        import sefaria_nlp

        return sefaria_nlp.download_sefaria_hf_model(sefaria_nlp.BERTEVOT_MODEL_ID, kind="bertevot")
    if args.eval_bertevot:
        return run_eval_bertevot()
    if args.audit:
        return run_audit(run_dir=Path(args.run_dir) if args.run_dir else None)
    if args.prepare_batches:
        return run_prepare_batches(rebuild_all=bool(args.rebuild_all))
    if args.apply:
        return run_apply()
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
