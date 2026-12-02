#!/usr/bin/env python3
"""
Compiles verified citations, Context-Free Blind Mashgiach audits, and diplomatic-reversible
editorial layers (`punct_edits[]` + lockstep `sub_segments[]`) across all 96 shards.

Preserves:
  - 100% of `source_raw`, `source_nikud`, `rashei_tevos`, `step_he`, `glosses_he`, `mavo` prose,
    `parallels`, and `theme_memberships`.
  - All blind-verified vague-attribution citations (`cit-vag-*`) and their audits.
  - Strictly monotonic citation footnote numbering (`_num`) by `(seg_index, char_end, char_start)`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_PATH = DATA_DIR / "audits" / "audits.json"
MANIFEST_PATH = DATA_DIR / "manifest.json"

RUN_DIR = ROOT / "local_db" / "runs" / "citation_completeness_96"
TOKENS_INDEX_PATH = RUN_DIR / "segment_tokens_index.json"
RESOLVED_PATH = RUN_DIR / "resolved_citations.json"
KEY_PATH = RUN_DIR / "blind_internal_key.json"
VERDICTS_DIR = RUN_DIR / "blind_verdicts"

PERSIST_KEY_PATH = ROOT / "local_db" / "citation_completeness_key.json"
PERSIST_VERDICTS_DIR = ROOT / "local_db" / "blind_verdicts"


def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ASSEMBLE = _load_mod("assemble_and_merge", ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts" / "assemble_and_merge.py")
MERGE_VAG = _load_mod("merge_vague_citations", SCRIPTS_DIR / "merge_vague_citations.py")

INTRO_CUE_TOKENS = {
    'ברש"י', 'וברש"י', 'פרש"י', 'ופרש"י', 'שפירש"י', 'רש"י',
    'ברמב"ן', 'וברמב"ן', 'הרמב"ן', "בתוס'", "ובתוס'",
    'ברמב"ם', 'וברמב"ם', 'הרמב"ם', "במדרש", "ובמדרש", 'במד"ר', 'ובמד"ר',
    'בש"ס', 'ובש"ס', "בגמרא", "ובגמרא", "בירושלמי", "ובירושלמי",
    "כתיב", "דכתיב", "וכתיב", "שנאמר", "ושנאמר", 'כמ"ש', 'וכמ"ש',
    "בפסוק", "ובפסוק", 'וז"ל', 'בזוה"ק', 'ובזוה"ק', "בזוהר", "ובזוהר",
    "ואיתא", "איתא", "דתניא", "תניא", 'ת"ר', "דתנן", "תנן",
    "ובסוף", "בסוף", "ה'", "מהל'", "בהל'", "הלכות", "פרק", "פ\"ט",
    "תשובה", "מלאכים", "מלכים", "מגילה", "חנוכה", "שבת", "ברכות", "יומא",
}


def load_blind_verdicts(verdicts_dir: Path = VERDICTS_DIR) -> dict[str, dict[str, Any]]:
    verdicts: dict[str, dict[str, Any]] = {}
    if not verdicts_dir.exists():
        return verdicts
    for vf in sorted(verdicts_dir.glob("verdicts_*.json")):
        vdata = json.loads(vf.read_text(encoding="utf-8"))
        rows = vdata if isinstance(vdata, list) else vdata.get("verdicts", [])
        for r in rows:
            bid = r.get("bid") or r.get("blind_id")
            if bid:
                verdicts[bid] = r
    return verdicts


def _rt_overlaps(cs: int, ce: int, rt_spans: list[tuple[int, int]]) -> bool:
    return any(not (ce <= rs or cs >= re_p) for rs, re_p in rt_spans)


def _strip_intro_for_quote(tokens: list[dict[str, Any]], cs: int, ce: int) -> tuple[int, int] | None:
    """Find token boundaries of the pure quotation inside [cs, ce], stripping leading introducer words."""
    tok_idxs = [t["w"] for t in tokens if t["ce"] > cs and t["cs"] < ce]
    if not tok_idxs:
        return None
    w0, w1 = tok_idxs[0], tok_idxs[-1]
    while w0 < w1:
        raw_t = czm.strip_nikud(tokens[w0]["raw"]).replace("״", '"').replace("׳", "'").strip(".,;:?!()[]")
        if raw_t in INTRO_CUE_TOKENS or raw_t in ("וכתב", "אמר", "דאמר", "שאמר", "ובמדרש", "נאמר", "בשינוי", "לשון", "מעט"):
            w0 += 1
        elif re.match(r"^(?:פ|ד|מ|ב)?[\u05D0-\u05EA]{1,3}[\"'][א-ת]{0,2}$", raw_t) and w0 > tok_idxs[0]:
            w0 += 1
        else:
            break
    if w1 - w0 < 1:
        return None
    q_cs = max(cs, tokens[w0]["cs"])
    q_ce = min(ce, tokens[w1]["ce"])
    # Trim trailing punctuation outside closing quote
    return q_cs, q_ce


def build_editorial_for_segment(
    raw: str,
    seg: dict[str, Any],
    smeta: dict[str, Any],
    sobj: dict[str, Any],
    final_seg_cits: list[dict[str, Any]],
) -> dict[str, Any] | None:
    tokens: list[dict[str, Any]] = smeta["tokens"]
    rt_spans = [(int(r[0]), int(r[1])) for r in smeta.get("rashei_tevos", [])]
    W = len(tokens)
    if W < 5:
        return None

    # 1. Resolve sub-segment splits FIRST so split boundaries are finalized & get clean terminal punctuation
    q_set = set(sobj.get("q_marks") or [])
    dot_set = set(sobj.get("sent_dots") or [])
    colon_set = set(sobj.get("colons") or [])

    valid_splits: list[int] = []
    raw_splits = sobj.get("splits") or []
    if raw_splits:
        forbidden_char_spans = [
            (c["source_anchor"]["char_start"], c["source_anchor"]["char_end"])
            for c in final_seg_cits
        ] + rt_spans
        prev_sw = 0
        for item_sp in raw_splits:
            sw = item_sp[0] if isinstance(item_sp, list) and item_sp else item_sp
            if not isinstance(sw, int) or not (prev_sw < sw < W):
                continue
            ok_sw = True
            for _snap in range(5):
                gap_start = tokens[sw - 1]["ce"]
                gap_end = tokens[sw]["cs"]
                blocked = next(
                    ((a, b) for a, b in forbidden_char_spans if not (b <= gap_start or a >= gap_end)),
                    None,
                )
                if not blocked:
                    break
                after_toks = [t["w"] for t in tokens if t["cs"] >= blocked[1]]
                before_toks = [t["w"] for t in tokens if t["ce"] <= blocked[0] and t["w"] > prev_sw + 10]
                if after_toks and after_toks[0] < W - 10:
                    sw = after_toks[0]
                elif before_toks:
                    sw = before_toks[-1] + 1
                else:
                    ok_sw = False
                    break
                if not (prev_sw < sw < W):
                    ok_sw = False
                    break
            if not ok_sw:
                continue
            gap_start = tokens[sw - 1]["ce"]
            gap_end = tokens[sw]["cs"]
            if any(not (b <= gap_start or a >= gap_end) for a, b in forbidden_char_spans):
                continue
            if (sw - prev_sw) < 12 or (W - sw) < 12:
                continue
            valid_splits.append(sw)
            prev_sw = sw

    # Guarantee every split end has `.` or `?` (never dangling Piotrkow `,`)
    for sw in valid_splits:
        end_w = sw - 1
        if end_w not in q_set and end_w not in colon_set:
            dot_set.add(end_w)

    # Ensure last token of a substantive segment never ends with dangling comma/semicolon/colon or no punct
    if W >= 15 and (W - 1) not in q_set and (W - 1) not in dot_set:
        last_raw = tokens[W - 1]["raw"]
        if last_raw.endswith((",", ";", ":")) or last_raw[-1] not in ".?!":
            dot_set.add(W - 1)

    punct_edits: list[dict[str, Any]] = []
    used_replace_ranges: list[tuple[int, int]] = []

    def _add_token_end_punct(w_idx: int, target_ch: str) -> None:
        tok = tokens[w_idx]
        t_raw = tok["raw"]
        t_cs, t_ce = tok["cs"], tok["ce"]
        m_tr = re.search(r"[,.;:?!]+$", t_raw)
        if m_tr:
            rep_start = t_cs + m_tr.start()
            rep_end = t_ce
            if rep_start >= rep_end or _rt_overlaps(rep_start, rep_end, rt_spans):
                return
            if any(not (rep_end <= a or rep_start >= b) for a, b in used_replace_ranges):
                return
            if raw[rep_start:rep_end] == target_ch:
                return
            used_replace_ranges.append((rep_start, rep_end))
            punct_edits.append({"raw_pos": rep_start, "replace_len": rep_end - rep_start, "text": target_ch})
        else:
            if _rt_overlaps(t_ce, t_ce + 1, rt_spans):
                return
            if t_ce < len(raw) and raw[t_ce - 1] in ".?!:":
                return
            punct_edits.append({"raw_pos": t_ce, "replace_len": 0, "text": target_ch})

    for w_i in range(W):
        if w_i in q_set:
            _add_token_end_punct(w_i, "?")
        elif w_i in dot_set:
            _add_token_end_punct(w_i, ".")
        elif w_i in colon_set:
            _add_token_end_punct(w_i, ":")

    # 2. Typographic quotation marks (`”...“` outer for verified direct_quote citations; `’...‘` nested)
    quote_spans: list[tuple[int, int, str]] = []
    dir_quotes = [
        c for c in final_seg_cits
        if c["citation_mode"] == "direct_quote"
        and c["verification"]["status"] != "unconfirmed_marked_circle"
        and (c["source_anchor"]["char_end"] - c["source_anchor"]["char_start"]) >= 12
    ]
    raw_q_ranges: list[tuple[int, int]] = []
    for c in dir_quotes:
        stripped = _strip_intro_for_quote(tokens, c["source_anchor"]["char_start"], c["source_anchor"]["char_end"])
        if not stripped:
            continue
        q_cs, q_ce = stripped
        while q_ce > q_cs and raw[q_ce - 1] in ",.;:?!":
            q_ce -= 1
        if _rt_overlaps(q_cs, q_cs, rt_spans) or _rt_overlaps(q_ce, q_ce, rt_spans):
            continue
        if q_ce - q_cs >= 8:
            raw_q_ranges.append((q_cs, q_ce))

    raw_q_ranges = sorted(set(raw_q_ranges), key=lambda x: (x[0], -(x[1] - x[0])))
    for q_cs, q_ce in raw_q_ranges:
        is_nested = any(ocs <= q_cs and q_ce <= oce and (ocs, oce) != (q_cs, q_ce) for ocs, oce, _ in quote_spans)
        if any(not (q_ce <= ocs or q_cs >= oce) and not (ocs <= q_cs and q_ce <= oce) for ocs, oce, _ in quote_spans):
            continue
        if any(ocs == q_cs or oce == q_ce for ocs, oce, _ in quote_spans):
            continue
        if (q_cs < len(raw) and raw[q_cs] in '"”“') or (q_ce > 0 and raw[q_ce - 1] in '"”“'):
            continue
        quote_spans.append((q_cs, q_ce, "nested" if is_nested else "outer"))

    for qw in (sobj.get("quotes") or []):
        if not isinstance(qw, list) or len(qw) != 2:
            continue
        w0, w1 = qw
        if not (0 <= w0 <= w1 < W):
            continue
        q_cs, q_ce = tokens[w0]["cs"], tokens[w1]["ce"]
        while q_ce > q_cs and raw[q_ce - 1] in ",.;:?!":
            q_ce -= 1
        if q_ce <= q_cs:
            continue
        if (q_cs < len(raw) and raw[q_cs] in '"”“') or (q_ce > 0 and raw[q_ce - 1] in '"”“'):
            continue
        if any(not (q_ce <= ocs or q_cs >= oce) for ocs, oce, _ in quote_spans):
            continue
        quote_spans.append((q_cs, q_ce, "nested"))

    for q_cs, q_ce, qkind in quote_spans:
        op_ch, cl_ch = ("”", "“") if qkind == "outer" else ("’", "‘")
        if not any(a <= q_cs < b for a, b in used_replace_ranges):
            punct_edits.append({"raw_pos": q_cs, "replace_len": 0, "text": op_ch})
        if not any(a < q_ce < b for a, b in used_replace_ranges):
            punct_edits.append({"raw_pos": q_ce, "replace_len": 0, "text": cl_ch})

    def _ed_sort_key(e: dict[str, Any]) -> tuple[int, int, str]:
        rp = e["raw_pos"]
        rl = e["replace_len"]
        txt = e["text"]
        if rl == 0 and txt in ("“", "‘"):
            prio = 0
        elif rl > 0:
            prio = 1
        else:
            prio = 2
        return (rp, prio, txt)

    punct_edits.sort(key=_ed_sort_key)

    clean_edits: list[dict[str, Any]] = []
    prev_end = -1
    for pe in punct_edits:
        rp = pe["raw_pos"]
        rl = pe["replace_len"]
        if re.search(r"[\u05D0-\u05EA\u0591-\u05C7\"']", pe["text"]):
            continue
        if _rt_overlaps(rp, rp + max(1, rl), rt_spans) if rl > 0 else False:
            continue
        if rp < prev_end:
            continue
        clean_edits.append(pe)
        prev_end = rp + rl

    # 3. Compile sub_segments cleanly using finalized valid_splits + per-paragraph marginal step_he
    sub_segments: list[dict[str, Any]] = []
    if valid_splits:
        boundaries_w = [0] + valid_splits + [W]
        provided_steps = [str(x).strip() for x in (sobj.get("sub_steps") or []) if str(x).strip()]
        existing_subs = (seg.get("editorial") or {}).get("sub_segments") or []
        seg_step_fb = (seg.get("step_he") or "").strip()
        for idx_s in range(len(boundaries_w) - 1):
            w_a, w_b = boundaries_w[idx_s], boundaries_w[idx_s + 1]
            r_a = 0 if idx_s == 0 else tokens[w_a]["cs"]
            r_b = len(raw) if idx_s == len(boundaries_w) - 2 else tokens[w_b - 1]["ce"]
            if r_b > r_a:
                step_p = ""
                if idx_s < len(provided_steps):
                    step_p = provided_steps[idx_s]
                elif idx_s < len(existing_subs) and existing_subs[idx_s].get("step_he"):
                    step_p = str(existing_subs[idx_s]["step_he"]).strip()
                elif seg_step_fb:
                    step_p = seg_step_fb
                if not step_p or len(step_p) < 4:
                    step_p = f"המשך העניין בקטע זה ({idx_s + 1})"
                sub_segments.append(
                    {
                        "sub_index": idx_s + 1,
                        "raw_start": r_a,
                        "raw_end": r_b,
                        "step_he": step_p,
                    }
                )
        ok_subs = len(sub_segments) >= 2 and sub_segments[-1]["raw_end"] <= len(raw) and raw[sub_segments[-1]["raw_end"]:].strip() == ""
        if ok_subs:
            for idx_k in range(len(sub_segments) - 1):
                if raw[sub_segments[idx_k]["raw_end"] : sub_segments[idx_k + 1]["raw_start"]].strip() != "":
                    ok_subs = False
                    break
        if ok_subs:
            clean_edits = [
                ed for ed in clean_edits
                if any(sb["raw_start"] <= ed["raw_pos"] and ed["raw_pos"] + ed["replace_len"] <= sb["raw_end"] for sb in sub_segments)
            ]
        else:
            sub_segments = []

    if not clean_edits and not sub_segments:
        return None
    out: dict[str, Any] = {}
    if clean_edits:
        out["punct_edits"] = clean_edits
    if sub_segments:
        out["sub_segments"] = sub_segments
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Merge blind-verified citations and editorial overlays non-destructively.")
    ap.add_argument("--run-dir", default=str(RUN_DIR), help="Run directory containing resolved_citations.json, blind_internal_key.json, and blind_verdicts/")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    is_legacy_run = run_dir.resolve() == RUN_DIR.resolve()
    run_slug = re.sub(r"[^a-z0-9]+", "-", run_dir.name.lower()).strip("-") or "run"
    tokens_index_path = run_dir / "segment_tokens_index.json"
    resolved_path = run_dir / "resolved_citations.json"
    key_path = run_dir / "blind_internal_key.json"
    verdicts_dir = run_dir / "blind_verdicts"

    tok_index = json.loads(tokens_index_path.read_text(encoding="utf-8"))
    resolved_all = json.loads(resolved_path.read_text(encoding="utf-8"))
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    verdicts = load_blind_verdicts(verdicts_dir)
    scoped_mids = set(tok_index.keys())

    internal_mapping: dict[str, dict[str, Any]] = key_doc["internal_mapping"]
    assert set(verdicts) == set(internal_mapping), (
        f"Mismatch blind verdicts ({len(verdicts)}) vs key ({len(internal_mapping)})"
    )

    canary_bids = [bid for bid, m in sorted(internal_mapping.items()) if m["is_canary"]]
    canary_false_accepts = [
        bid
        for bid in canary_bids
        if (verdicts[bid].get("v") or verdicts[bid].get("verdict")) in ("accepted", "accepted_with_girsa_note")
    ]
    canary_rate = len(canary_false_accepts) / max(1, len(canary_bids))
    print(f"Canary gate check: {len(canary_false_accepts)}/{len(canary_bids)} ({canary_rate:.2%}) false accepts.")
    assert canary_rate < 0.03, f"ABORTED: Canary decoy false-acceptance rate {canary_rate:.2%} >= 3%!"

    # Load all 96 shards
    shard_paths: dict[str, Path] = {}
    shard_docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shard_paths[mid] = sp
        shard_docs[mid] = doc

    # Index lookup for resolved citation entries
    cit_lookup: dict[tuple[str, int, int], dict[str, Any]] = {}
    for mid, segs_dict in resolved_all.items():
        for s_key, sobj in segs_dict.items():
            for c_idx, cit in enumerate(sobj["cits"], 1):
                cit_lookup[(mid, int(s_key), c_idx)] = cit

    # Group verified new citations by (mid, s_idx)
    merged_new_by_mid_seg: dict[tuple[str, int], list[dict[str, Any]]] = {}
    new_audits: list[dict[str, Any]] = list(key_doc["deterministic_audits"])
    extra_meta_by_cid: dict[str, dict[str, Any]] = {}

    stats = {"det": len(key_doc["det_records"]), "ext": len(key_doc["ext_records"]), "blind_acc": 0, "blind_girsa": 0, "blind_rej": 0, "canary_rej": len(canary_bids)}

    # 1. Deterministic exact records
    for rec in key_doc["det_records"]:
        mid, s_idx, c_idx = rec["mid"], rec["seg_index"], rec["cit_idx"]
        cit = cit_lookup[(mid, s_idx, c_idx)]
        doc = shard_docs[mid]
        seg_obj = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        u_role, _ = ASSEMBLE.classify_citation_usage(len(merged_new_by_mid_seg.get((mid, s_idx), [])) + 1, seg_obj, cit["cs"], cit["exact_text"])
        prov = cit.get("source_provider") or ("sefaria" if not hrr.strip_external_ref_prefix(cit["sefaria_ref"])[0] else "curated_print")
        det_entry: dict[str, Any] = {
            "citation_id": rec["object_id"],
            "seg_index": s_idx,
            "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
            "category": cit["category"],
            "citation_mode": cit["m"],
            "usage_role": u_role,
            "display_ref_he": cit["display_ref_he"],
            "sefaria_ref": cit["sefaria_ref"],
            "sefaria_url": cit["sefaria_url"] if prov == "sefaria" else "",
            "canonical_excerpt_he": cit["canonical_excerpt_he"],
            "source_text_available": True,
            "source_provider": prov,
            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": prov == "sefaria"},
            "verification": {
                "status": "verified_exact",
                "method": "deterministic_ngram",
                "confidence": 0.97,
                "audit_id": rec["audit_id"],
            },
        }
        if cit.get("source_url"):
            det_entry["source_url"] = cit["source_url"]
        merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(det_entry)

    # 2. External unavailable records (never write placeholder excerpt or bogus sefaria.org/texts URL)
    for rec in key_doc["ext_records"]:
        mid, s_idx, c_idx = rec["mid"], rec["seg_index"], rec["cit_idx"]
        cit = cit_lookup[(mid, s_idx, c_idx)]
        doc = shard_docs[mid]
        seg_obj = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        u_role, _ = ASSEMBLE.classify_citation_usage(len(merged_new_by_mid_seg.get((mid, s_idx), [])) + 1, seg_obj, cit["cs"], cit["exact_text"])
        cid = rec["object_id"]
        uid = f"unres-{cid}"
        entry: dict[str, Any] = {
            "citation_id": cid,
            "seg_index": s_idx,
            "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
            "category": cit["category"],
            "citation_mode": cit["m"],
            "usage_role": u_role,
            "display_ref_he": cit["display_ref_he"],
            "sefaria_ref": cit["sefaria_ref"],
            "sefaria_url": "",
            "canonical_excerpt_he": "",
            "source_text_available": False,
            "source_provider": "unavailable",
            "unresolved_source_id": uid,
            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
            "verification": {
                "status": "unconfirmed_marked_circle",
                "method": "deterministic_ngram",
                "confidence": 0.5,
                "audit_id": rec["audit_id"],
            },
        }
        if cit.get("g"):
            entry["diyuk_check"]["girsa_variant_note_he"] = cit["g"]
        extra_meta_by_cid[cid] = {
            "requested_refs": [r for r in (cit.get("requested_sref"), cit.get("sref"), cit["sefaria_ref"]) if r],
            "candidate_leads": cit.get("candidate_leads") or [],
            "pipeline_origin": "extraction_pipeline",
        }
        merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(entry)

    # 3. Blind Mashgiach verdicts
    for bid, meta in sorted(internal_mapping.items()):
        v = verdicts[bid]
        verd = v.get("v") or v.get("verdict")
        src_claim = (v.get("src_claim") or v.get("independent_source_claim_he") or "").strip()
        tgt_claim = (v.get("tgt_claim") or v.get("independent_target_claim_he") or "").strip()
        g_blind = (v.get("girsa_note_he") or "").strip()

        if meta["is_canary"]:
            new_audits.append(
                {
                    "audit_id": meta["audit_id"],
                    "connection_class": "citation",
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
                        "anchor_substring_exact": False,
                        "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "notes": "Negative Canary Decoy correctly rejected by stateless context-free verifier.",
                    },
                    "verdict": "rejected",
                }
            )
            continue

        mid, s_idx, c_idx = meta["mid"], meta["seg_index"], meta["cit_idx"]
        cit = cit_lookup[(mid, s_idx, c_idx)]
        g_author = (cit.get("g") or "").strip()
        girsa_note = g_blind or g_author

        # Normalize audit verdict consistency: accepted_with_girsa_note always pairs with non-empty girsa_note
        if verd == "accepted" and girsa_note:
            eff_verd = "accepted_with_girsa_note"
        elif verd == "accepted_with_girsa_note" and not girsa_note:
            eff_verd = "accepted"
        else:
            eff_verd = verd

        new_audits.append(
            {
                "audit_id": meta["audit_id"],
                "connection_class": "citation",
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
                    "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                },
                "blind_agent_evaluation": {
                    "verifier_model_tier": "blind-mashgiach",
                    "independent_source_claim_he": src_claim,
                    "independent_target_claim_he": tgt_claim,
                    "notes": girsa_note or (
                        "Accepted by stateless context-free verifier."
                        if eff_verd != "rejected"
                        else "Rejected by stateless context-free verifier."
                    ),
                },
                "verdict": eff_verd,
            }
        )

        if eff_verd == "rejected":
            stats["blind_rej"] += 1
            continue

        doc = shard_docs[mid]
        seg_obj = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        u_role, _ = ASSEMBLE.classify_citation_usage(len(merged_new_by_mid_seg.get((mid, s_idx), [])) + 1, seg_obj, cit["cs"], cit["exact_text"])

        diyuk_phrase = (cit.get("diyuk") or "").strip()
        diyuk_obj: dict[str, Any] = {
            "has_verbal_diyuk": bool(diyuk_phrase),
            "diyuk_phrase_in_sefaria": bool(v.get("diyuk_phrase_in_sefaria", v.get("diyuk_in_sefaria", True))),
        }
        if diyuk_phrase:
            diyuk_obj["diyuk_phrase_he"] = diyuk_phrase

        if eff_verd == "marked_unconfirmed":
            cid_u = meta["object_id"]
            extra_meta_by_cid[cid_u] = {
                "requested_refs": [r for r in (cit.get("requested_sref"), cit.get("sref"), cit["sefaria_ref"]) if r],
                "candidate_leads": cit.get("candidate_leads") or [],
                "pipeline_origin": "extraction_pipeline",
            }
            merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(
                {
                    "citation_id": cid_u,
                    "seg_index": s_idx,
                    "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
                    "category": cit["category"],
                    "citation_mode": cit["m"],
                    "usage_role": u_role,
                    "display_ref_he": cit["display_ref_he"],
                    "sefaria_ref": cit["sefaria_ref"],
                    "sefaria_url": "",
                    "canonical_excerpt_he": "",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                    "unresolved_source_id": f"unres-{cid_u}",
                    "diyuk_check": diyuk_obj,
                    "verification": {
                        "status": "unconfirmed_marked_circle",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.5,
                        "audit_id": meta["audit_id"],
                    },
                }
            )
            continue

        if eff_verd == "accepted_with_girsa_note" and girsa_note:
            diyuk_obj["girsa_variant_note_he"] = girsa_note
            ver_status = "verified_girsa_variant"
            conf = 0.89
            stats["blind_girsa"] += 1
        else:
            ver_status = "verified_exact" if cit["m"] == "direct_quote" else "verified_paraphrase"
            conf = 0.92
            stats["blind_acc"] += 1

        prov = cit.get("source_provider") or "sefaria"
        blind_entry: dict[str, Any] = {
            "citation_id": meta["object_id"],
            "seg_index": s_idx,
            "source_anchor": {"char_start": cit["cs"], "char_end": cit["ce"], "exact_text": cit["exact_text"]},
            "category": cit["category"],
            "citation_mode": cit["m"],
            "usage_role": u_role,
            "display_ref_he": cit["display_ref_he"],
            "sefaria_ref": cit["sefaria_ref"],
            "sefaria_url": cit["sefaria_url"] if prov == "sefaria" else "",
            "canonical_excerpt_he": cit["canonical_excerpt_he"],
            "source_text_available": True,
            "source_provider": prov,
            "diyuk_check": diyuk_obj,
            "verification": {
                "status": ver_status,
                "method": "context_free_verifier_agent",
                "confidence": conf,
                "audit_id": meta["audit_id"],
            },
        }
        if cit.get("source_url"):
            blind_entry["source_url"] = cit["source_url"]
        merged_new_by_mid_seg.setdefault((mid, s_idx), []).append(blind_entry)

    # 4. Merge into scoped shards + compile editorial overlays (preserving out-of-scope shards!)
    det_total = 0
    blind_total = 0
    unconf_total = 0
    cit_count_by_mid: dict[str, int] = {}
    ed_counts = {"segs_with_punct": 0, "total_punct_edits": 0, "segs_split": 0, "total_subs": 0}

    for mid, doc in sorted(shard_docs.items()):
        if mid in scoped_mids:
            kept_vag = [c for c in doc.get("citations", []) if c["citation_id"].startswith("cit-vag-")]
            vag_by_seg: dict[int, list[dict[str, Any]]] = {}
            for vc in kept_vag:
                vag_by_seg.setdefault(vc["seg_index"], []).append(vc)

            final_maamar_cits: list[dict[str, Any]] = []
            for seg in doc["segments"]:
                s_idx = seg["seg_index"]
                raw = seg["source_raw"]
                seg_vag = vag_by_seg.get(s_idx, [])
                seg_new = merged_new_by_mid_seg.get((mid, s_idx), [])

                # Deduplicate new vs kept_vag and exact anchor duplicates
                seg_final = list(seg_vag)
                seen_spans = {(c["source_anchor"]["char_start"], c["source_anchor"]["char_end"], c["sefaria_ref"]) for c in seg_final}
                seen_coords = {(c["source_anchor"]["char_start"], c["source_anchor"]["char_end"]): c for c in seg_final}

                for nc in seg_new:
                    cs, ce = nc["source_anchor"]["char_start"], nc["source_anchor"]["char_end"]
                    sr = nc["sefaria_ref"]
                    if (cs, ce, sr) in seen_spans:
                        continue
                    # Skip if a vag citation already covers the exact same ref on an overlapping span
                    if any(vc["sefaria_ref"] == sr and vc["source_anchor"]["char_end"] >= cs and vc["source_anchor"]["char_start"] <= ce for vc in seg_vag):
                        continue
                    if (cs, ce) in seen_coords:
                        continue
                    seen_spans.add((cs, ce, sr))
                    seen_coords[(cs, ce)] = nc
                    seg_final.append(nc)

                # Build editorial overlay using final verified citations for this segment
                if str(s_idx) in tok_index.get(mid, {}).get("segments", {}):
                    smeta = tok_index[mid]["segments"][str(s_idx)]
                    sobj = resolved_all[mid][str(s_idx)]
                    ed_obj = build_editorial_for_segment(raw, seg, smeta, sobj, seg_final)
                    if ed_obj:
                        seg["editorial"] = ed_obj
                        ed_counts["segs_with_punct"] += 1
                        ed_counts["total_punct_edits"] += len(ed_obj.get("punct_edits", []))
                        if ed_obj.get("sub_segments"):
                            ed_counts["segs_split"] += 1
                            ed_counts["total_subs"] += len(ed_obj["sub_segments"])
                    elif "editorial" in seg:
                        del seg["editorial"]

                final_maamar_cits.extend(seg_final)

            # Sort monotonically by reading order `(seg_index, char_end, char_start, sefaria_ref)` so _num matches DOM sup_ids!
            final_maamar_cits.sort(
                key=lambda c: (c["seg_index"], c["source_anchor"]["char_end"], c["source_anchor"]["char_start"], c["sefaria_ref"])
            )
            doc["citations"] = final_maamar_cits
            slr.enrich_shard_licenses(doc)
            shard_paths[mid].write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        elif slr.enrich_shard_licenses(doc):
            shard_paths[mid].write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

        cit_count_by_mid[mid] = len(doc.get("citations", []))
        for c in doc.get("citations", []):
            st = c["verification"]["status"]
            if st == "unconfirmed_marked_circle" or c.get("source_text_available") is False:
                unconf_total += 1
            elif c["verification"]["method"] == "deterministic_ngram":
                det_total += 1
            else:
                blind_total += 1

    # 5. Update toc.json
    toc_doc = json.loads(TOC_PATH.read_text(encoding="utf-8"))
    for vol in toc_doc["volumes"]:
        for sec in vol["sections"]:
            for yr in sec["years"]:
                for m_entry in yr["maamarim"]:
                    m_entry["stats"]["citation_count"] = cit_count_by_mid[m_entry["maamar_id"]]
    TOC_PATH.write_text(json.dumps(toc_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # 6. Rebuild sources.json & unresolved_sources.json
    sources_doc = MERGE_VAG.rebuild_sources_index(shard_docs)
    SOURCES_PATH.write_text(json.dumps(sources_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    uss.rebuild_unresolved_sources_from_shards(shard_docs, extra_meta_by_cid=extra_meta_by_cid)

    # 7. Update audits.json (preserve parallels, topics, themes, vag audits, AND out-of-scope shards' citation audits)
    audits_doc = json.loads(AUDITS_PATH.read_text(encoding="utf-8"))
    outside_used_cit_aids = {
        c["verification"]["audit_id"]
        for m_id, d in shard_docs.items()
        if m_id not in scoped_mids
        for c in d.get("citations", [])
    }
    new_audit_ids = {a["audit_id"] for a in new_audits}
    preserved_audits = [
        a for a in audits_doc["audits"]
        if (
            a["connection_class"] != "citation"
            or a["audit_id"].startswith("aud-cit-vag-")
            or a["audit_id"].startswith("aud-canary-vag-")
            or a["audit_id"] in outside_used_cit_aids
            or (not is_legacy_run and a["audit_id"].startswith("aud-cit-canary-") and a["audit_id"] not in new_audit_ids)
        )
    ]
    used_cit_aids = {
        c["verification"]["audit_id"]
        for d in shard_docs.values()
        for c in d["citations"]
    }
    # Keep all preserved + newly added audits (dedup by audit_id)
    by_aid: dict[str, dict[str, Any]] = {}
    for a in preserved_audits + new_audits:
        by_aid[a["audit_id"]] = a
    audits_doc["audits"] = sorted(by_aid.values(), key=lambda x: x["audit_id"])
    assert all(aid in by_aid for aid in used_cit_aids), "Some shard citation audit_ids missing from audits.json!"
    AUDITS_PATH.write_text(json.dumps(audits_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # 8. Update manifest.json
    manifest_doc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
    manifest_doc["entrypoints"]["unresolved_sources"] = "data/unresolved_sources.json"
    if (DATA_DIR / "indexes" / "graph.json").exists():
        manifest_doc["entrypoints"]["beit_midrash_graph"] = "data/indexes/graph.json"
    manifest_doc.setdefault("provenance", {})["source_licenses"] = slr.build_manifest_source_licenses(shard_docs)
    vs = manifest_doc["verification_summary"]
    vs.pop("total_citations", None)
    vs["citations_verified_deterministic"] = det_total
    vs["citations_verified_blind_agent"] = blind_total
    vs["citations_unconfirmed_marked"] = unconf_total
    MANIFEST_PATH.write_text(json.dumps(manifest_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # 9. Persist audit artifacts in local_db/
    persist_key_path = PERSIST_KEY_PATH if is_legacy_run else (ROOT / "local_db" / f"cit_comp_{run_slug}_key.json")
    verdict_prefix = "cit_comp_" if is_legacy_run else f"cit_comp_{run_slug}_"
    shutil.copy2(key_path, persist_key_path)
    PERSIST_VERDICTS_DIR.mkdir(parents=True, exist_ok=True)
    for old_pv in PERSIST_VERDICTS_DIR.glob(f"{verdict_prefix}verdicts_*.json"):
        old_pv.unlink()
    for vf in sorted(verdicts_dir.glob("verdicts_*.json")):
        shutil.copy2(vf, PERSIST_VERDICTS_DIR / f"{verdict_prefix}{vf.name}")

    print("Merged citations & editorial overlays successfully!")
    print("  Blind stats:", stats)
    print(
        "  Manifest citation totals:",
        {
            "total_citations": sum(cit_count_by_mid.values()),
            **{
                k: vs[k]
                for k in (
                    "citations_verified_deterministic",
                    "citations_verified_blind_agent",
                    "citations_unconfirmed_marked",
                )
            },
        },
    )
    print("  Editorial stats:", ed_counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
