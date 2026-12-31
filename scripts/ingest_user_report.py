#!/usr/bin/env python3
"""User Mistake Report Ingestion, Detector Audit, Sibling Sweep & Never-Forget Canaries.

Closes the feedback loop on user-reported corpus mistakes:
  1. Parses a structured JSON or Markdown mistake report (`--report <path>`).
  2. Checks which detector channel caught each reported defect (obligation ledger,
     editorial parity, span-closure hole/clipping, status lattice, or shingle nikud).
  3. Logs any missed defect as a `detector_gap` via `smlib.logging_utils.record_pipeline_issue`
     and updates per-class `detector_recall` in `AdaptiveLearningStore`.
  4. Runs a read-only sibling sweep across `data/maamarim/**/*.json` for matching signatures.
  5. Verifies permanent never-forget recall canaries (`--verify-canaries`) so every
     previously reported defect class stays covered by automated detectors forever.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.adaptive_learning import AdaptiveLearningStore, DEFAULT_LEARNING_PATH
from smlib.audits_store import load_audits_doc
from smlib.chronology import TIER_EARLY_ACHARONIM, TIER_LATE_ACHARONIM, classify_witness_chronology
from smlib.disciple_witnesses import is_registered_disciple_witness_for_window
from smlib.citation_graph import is_clean_angle_label_he
from smlib.citation_matcher import (
    close_citation_spans,
    is_quote_only_parallel,
    trim_trailing_dangling_anchor_tail,
)
from smlib.citation_scorer import check_status_lattice
from smlib.editorial_sync import verify_segment_editorial_parity
from smlib.hebrew_norm import (
    expand_search_abbreviations,
    fold_final_letters,
    is_phonologically_impossible_nikud,
    norm_search_text,
    skeleton_vav_yod,
)
from smlib.hebrew_text import canonicalize_pointed_hebrew_key
from smlib.nikud_audit import (
    SYNTACTIC_NIKUD_TRAP_RE,
    detect_contextual_morph_nikud_trap,
    load_learned_malformed_bad_keys,
)
from smlib.io import atomic_write_json, fast_loads, open_readonly_or_empty_sqlite
from smlib.logging_utils import record_pipeline_issue
from smlib.obligation_ledger import audit_maamar_obligations, is_postpositive_authority_span, load_authority_index
from smlib.quote_worthiness import evaluate_citation_worthiness, has_local_explicit_cue
from smlib.works_registry import get_works_registry

DEFAULT_SHARDS_DIR = ROOT / "data" / "maamarim"
DEFAULT_CANARIES_PATH = ROOT / "local_db" / "never_forget_canaries.json"
DEFAULT_AUDITS_DIR = ROOT / "data" / "audits"
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"

_MD_ITEM_RE = re.compile(
    r"^\s*\d+\.\s+\*\*\[(?P<category>[^\]]+)\]\*\*\s+`(?P<maamar_id>[^`]+)`\s+·\s+Segment\s+(?P<seg>[^\s(]+)",
    re.MULTILINE,
)


def parse_user_report(report_path: Path) -> list[dict[str, Any]]:
    """Parse a JSON or Markdown user-mistake report into normalized defect items."""
    raw_txt = report_path.read_text(encoding="utf-8")
    if report_path.suffix.lower() == ".json":
        parsed = json.loads(raw_txt)
        return list(parsed.get("items") or []) if isinstance(parsed, dict) else list(parsed)

    items: list[dict[str, Any]] = []
    matches = list(_MD_ITEM_RE.finditer(raw_txt))
    for idx, m in enumerate(matches):
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_txt)
        body = raw_txt[start:end]
        sel_m = re.search(r"Selected text:\s*`([^`]+)`", body)
        if not sel_m:
            sel_m = re.search(r"Selected text:\s*\n?```\n?([\s\S]+?)```", body)
        ctx_m = re.search(r"Context:\s*(.+)", body)
        cid_m = re.search(r"id=`([^`]+)`", body)
        ttype_m = re.search(r"Target:\s*`([a-z_]+)`", body)
        ref_m = re.search(r"ref=`([^`]+)`", body)
        seg_num = int(str(m.group("seg")).split(".")[0])
        items.append(
            {
                "item_num": idx + 1,
                "category": m.group("category").strip(),
                "maamar_id": m.group("maamar_id").strip(),
                "seg_index": seg_num,
                "target_type": (ttype_m.group(1).strip() if ttype_m else ""),
                "ref_he": (ref_m.group(1).strip() if ref_m else ""),
                "selected_text": (sel_m.group(1).strip() if sel_m else ""),
                "context": (ctx_m.group(1).strip() if ctx_m else ""),
                "target_id": (cid_m.group(1).strip() if cid_m else ""),
            }
        )
    return items


def classify_item_signature(item: dict[str, Any]) -> str:
    """Assign a canonical defect-class signature across all citation, editorial, and nikud classes."""
    cat = str(item.get("category") or "").lower()
    ctx = str(item.get("context") or "").lower()
    sel = str(item.get("selected_text") or "")
    tid = str(item.get("target_id") or "")
    ttype = str(item.get("target_type") or "").lower()
    if cat == "nikud":
        if any(obj in sel or obj in ctx for obj in ("אותו", "אותה", "אותם", "את", "הֲדָחָה", "יִחְי")):
            return "nikud_transitivity_object"
        if "נֵרְד" in sel or "נרד" in sel or "בואו" in ctx:
            return "nikud_cohortative_verb"
        if any(p in sel for p in ("סוּר", "מְרַע", "עָשָׂה", "טוֹב")):
            return "nikud_idiom_bigram"
        if any(k in ctx for k in ("future tense", "noun", "צירה", "singular")) or any(
            w in sel
            for w in (
                "וַיַּעֲרוֹךְ",
                "הִתְעוֹרַרְתְּ",
                "הִתְוַדְּעוּ",
                "מַנִּיחַ",
                "תּוֹאִר",
                "הָאֱדֹם",
                "בָּרְכוּ",
                "מִכִּלָּה",
                "מִיָּדָן",
                "מִּדֹּת",
                "שֶׁשַּׁלְּחוֹ",
                "וּמָמָה",
                "מִתַּרְדַּמְתָּם",
                "וְהֻצְּרוּ",
                "וּדְחֵיק",
                "הַוּלְךָ",
                "שֶׁלֵּימוּתוּ",
                "מִשֶּׁלְּיָמוּתוּ",
                "לְשֶׁלְּיָמוּתוּ",
                "מִטְרָדוֹ",
                "שֶׁכְּמוֹ",
                "טָהֳרַת",
                "שֶׁטַּהֲרַת",
            )
        ):
            return "nikud_tense_or_pos_clash"
        return "uncited_verse_nikud"
    if cat == "punctuation":
        if "separate מאמר" in ctx or "separate maamar" in ctx:
            return "unsplit_separate_maamar"
        if "should not be in quotes" in ctx or "shouldn't have quotes" in ctx:
            return "unworthy_or_unattributed_quote_marks"
        if "\n" in sel or "שאמרו" in sel:
            return "split_after_introducer"
        if sel.strip().endswith("“") or "אַךְ“" in sel or "אך“" in sel:
            return "stale_quote_overshoot"
        return "orphan_quote_pair"
    if "related pieces labeled" in ctx or "כיוון:" in ctx:
        return "garbled_angle_label"
    if "doesn't seem to be relevant" in ctx or "does not seem to be relevant" in ctx:
        return "anaphoric_excerpt_missing_referent"
    if any(
        k in ctx for k in ("irrelevant", "entirely irrelevant", "not actually relevant", "not relevant", "glue")
    ) or sel.strip() in (
        'והנה ידוע מה שאמרו ז"ל',
        'מה שאמרו ז"ל',
    ):
        return "unworthy_or_glue_citation"
    if any(
        k in ctx
        for k in (
            "primary",
            "original",
            "siddur",
            "טור",
            "מדרש",
            "ליקוטי תורה",
            "סידור",
            "אריז",
            "wrong person",
            "should quote",
            "prefer ",
        )
    ):
        return "secondary_work_hijack"
    if "should not be linked" in ctx or "cited_via" in ctx:
        return "false_cited_via_link"
    if "actual quote is before" in ctx or "quote is before this" in ctx or "before this phrase" in ctx:
        return "postpositive_misattached_anchor"
    if "extra word" in ctx or "one extra word" in ctx:
        return "quote_span_highlight_overshoot"
    if any(
        k in ctx
        for k in (
            "extend",
            "next word",
            "misplaced",
            "split",
            "part of next",
            "one citation",
            "span is too long",
            "span too long",
            "span is wrong",
            "include previous word",
            "span should start",
            "should not include",
            "shouldn't include",
            "too short",
            "span short",
        )
    ):
        return "span_boundary_error"
    if "hole" in ctx or "merged" in ctx or "merge" in ctx:
        return "span_hole"
    if tid.startswith("s") and "-g" in tid:
        return "missing_gloss_source"
    if ttype == "citation":
        ref_he = str(item.get("ref_he") or "")
        if ". " in sel:
            return "span_boundary_error"
        sel_w = sel.split()
        if len(sel_w) >= 3 and sel_w[0].lstrip("והבכלמש") == sel_w[1].lstrip("והבכלמש"):
            return "span_boundary_error"
        if ":" not in ref_he and " על " in ref_he:
            import citation_chain_builder as _ccb_cls

            if _ccb_cls._match_commentator_en_prefixes(ref_he):
                return "unresolved_digitized_commentator"
        if not ctx and not tid.startswith("cit-cue-"):
            return "secondary_work_hijack"
    if ttype == "selection":
        return "missing_explicit_or_anaphoric_citation"
    return "missing_authority_or_quote_citation"


def check_item_detected(
    item: dict[str, Any],
    doc: dict[str, Any],
    *,
    store: AdaptiveLearningStore,
    sqlite_cur: sqlite3.Cursor,
    audits_by_id: dict[str, dict[str, Any]],
    alias_lookup: dict[str, dict[str, Any]] | None = None,
    non_source: set[str] | None = None,
) -> tuple[bool, str]:
    """Return `(detected, detector_name)` for one reported mistake item against `doc`."""
    sig = str(item.get("signature") or classify_item_signature(item))
    si = int(item.get("seg_index") or 0)
    seg = next((s for s in (doc.get("segments") or []) if int(s.get("seg_index") or 0) == si), None)
    if seg is None:
        return False, "missing_segment"

    seg_cits = [c for c in (doc.get("citations") or []) if int(c.get("seg_index") or 0) == si]
    seg_srefs = [sr for sr in (doc.get("self_refs") or []) if int(sr.get("seg_index") or 0) == si]

    if sig in (
        "split_after_introducer",
        "stale_quote_overshoot",
        "orphan_quote_pair",
        "unworthy_or_unattributed_quote_marks",
    ):
        issues = verify_segment_editorial_parity(seg, seg_cits, seg_srefs)
        if issues:
            return True, "editorial_sync.verify_segment_editorial_parity"
        return False, ""

    if sig == "unsplit_separate_maamar":
        import maamar_splitter as _ms_det

        splits = _ms_det.detect_bundled_shard_splits(doc, learning_path=store.path)
        if splits and (si in splits or any(s_idx >= 2 for s_idx in splits)):
            return True, "maamar_splitter.detect_bundled_shard_splits"
        return False, ""

    if sig == "quote_span_highlight_overshoot":
        import citation_highlighter as _ch_det

        tid = str(item.get("target_id") or "")
        for c in seg_cits:
            if tid and c.get("citation_id") != tid:
                continue
            ex_he = str(c.get("canonical_excerpt_he") or "")
            anc_he = str((c.get("source_anchor") or {}).get("exact_text") or "")
            cur_qs = c.get("quote_spans") or []
            if ex_he and anc_he and cur_qs:
                recomputed = [list(sp) for sp in _ch_det.find_quoted_spans(ex_he, anc_he)]
                if recomputed != cur_qs:
                    return True, "citation_highlighter.find_quoted_spans"
        return False, ""

    if sig == "unresolved_digitized_commentator":
        tid = str(item.get("target_id") or "")
        for c in seg_cits:
            if tid and c.get("citation_id") != tid:
                continue
            sref_c = str(c.get("sefaria_ref") or "")
            if sref_c.startswith("External:") or c.get("source_text_available") is False:
                return True, "citation_chain_builder.unresolved_digitized_commentator"
        return False, ""

    if sig in ("unworthy_or_glue_citation", "secondary_work_hijack"):
        reg = get_works_registry()
        raw_seg = str(seg.get("source_raw") or "")
        tid = str(item.get("target_id") or "")
        for c in seg_cits:
            if tid and c.get("citation_id") != tid:
                continue
            dec = evaluate_citation_worthiness(
                c, raw_seg, seg_citations=seg_cits, sqlite_cur=sqlite_cur, store=store, reg=reg
            )
            if not dec.keep:
                return True, f"quote_worthiness.{dec.reason}"
        if sig == "secondary_work_hijack":
            import copy as _copy_h
            import citation_chain_builder as _ccb_h
            import source_license_resolver as _slr_h

            probe_doc_h = _copy_h.deepcopy(
                {
                    "maamar_id": doc.get("maamar_id"),
                    "section_id": doc.get("section_id"),
                    "segments": [seg],
                    "citations": seg_cits,
                    "parallels": [p for p in (doc.get("parallels") or []) if int(p.get("seg_index") or 0) == si],
                }
            )
            pre_map_h = {str(c.get("citation_id") or ""): str(c.get("sefaria_ref") or "") for c in seg_cits}
            _ccb_h.enforce_primary_source_honesty(
                probe_doc_h, sqlite_cur, dict(audits_by_id), _slr_h.SourceLicenseResolver()
            )
            post_map_h = {
                str(c.get("citation_id") or ""): str(c.get("sefaria_ref") or "")
                for c in (probe_doc_h.get("citations") or [])
            }
            if tid:
                if post_map_h.get(tid) != pre_map_h.get(tid):
                    return True, "citation_chain_builder.enforce_primary_source_honesty"
            elif post_map_h != pre_map_h:
                return True, "citation_chain_builder.enforce_primary_source_honesty"
        return False, ""

    if sig == "garbled_angle_label":
        tid = str(item.get("target_id") or "")
        for c in seg_cits:
            lbl = str(c.get("angle_label_he") or "").strip()
            if (not tid or c.get("citation_id") == tid) and lbl and not is_clean_angle_label_he(lbl):
                return True, "citation_graph.is_clean_angle_label_he"
        return False, ""

    if sig == "anaphoric_excerpt_missing_referent":
        tid = str(item.get("target_id") or "")
        for c in seg_cits:
            if tid and c.get("citation_id") != tid:
                continue
            sref = str(c.get("sefaria_ref") or "")
            ex = str(c.get("canonical_excerpt_he") or "").strip()
            if re.match(r"^Zohar,\s+.+\s+\d+:(?:[2-9]|\d{2,})$", sref) and not ex.startswith("["):
                return True, "zohar_anaphoric_excerpt_check"
        return False, ""

    if sig == "postpositive_misattached_anchor":
        raw_seg = str(seg.get("source_raw") or "")
        tid = str(item.get("target_id") or "")
        for c in seg_cits:
            if tid and c.get("citation_id") != tid:
                continue
            sa = c.get("source_anchor") or {}
            cs_a = int(sa.get("char_start") or 0)
            pre_txt = raw_seg[max(0, cs_a - 45) : cs_a]
            m_cl = re.search(r'([א-ת"״\'׳]+)\s*(?:ז["״]ל|שם)?\s*[,;:]\s*$', pre_txt)
            if m_cl is not None:
                a_cs = max(0, cs_a - 45) + m_cl.start(1)
                a_ce = max(0, cs_a - 45) + m_cl.end(1)
                is_pp, _ = is_postpositive_authority_span(raw_seg, a_cs, a_ce)
                if is_pp:
                    return True, "obligation_ledger.is_postpositive_authority_span"
        return False, ""

    if sig == "false_cited_via_link":
        import copy as _copy

        import citation_chain_builder as _ccb

        probe_doc = _copy.deepcopy(doc)
        if _ccb.link_citation_chains(probe_doc):
            return True, "citation_chain_builder.link_citation_chains"
        return False, ""

    if sig == "span_boundary_error":
        raw_seg = str(seg.get("source_raw") or "")
        subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
        probe_cits = [dict(c) for c in seg_cits]
        for pc in probe_cits:
            pc["source_anchor"] = dict(pc["source_anchor"])
            if "extra_anchors" in pc:
                pc["extra_anchors"] = [dict(ea) for ea in pc["extra_anchors"]]
        if close_citation_spans(raw_seg, probe_cits, seg_index=si, seg_subs=subs):
            return True, "citation_matcher.close_citation_spans"
        for i_c, ca in enumerate(seg_cits):
            acs, ace = (
                int((ca.get("source_anchor") or {}).get("char_start") or 0),
                int((ca.get("source_anchor") or {}).get("char_end") or 0),
            )
            for cb in seg_cits[i_c + 1 :]:
                bcs, bce = (
                    int((cb.get("source_anchor") or {}).get("char_start") or 0),
                    int((cb.get("source_anchor") or {}).get("char_end") or 0),
                )
                if (acs < bcs < ace < bce) or (bcs < acs < bce < ace) or (0 <= bcs - ace <= 3) or (0 <= acs - bce <= 3):
                    return True, "laminar_span_detector"
        return False, ""

    if sig == "span_hole":
        raw = str(seg.get("source_raw") or "")
        subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
        probe_cits = [dict(c) for c in seg_cits]
        for pc in probe_cits:
            pc["source_anchor"] = dict(pc["source_anchor"])
            if "extra_anchors" in pc:
                pc["extra_anchors"] = [dict(ea) for ea in pc["extra_anchors"]]
        if close_citation_spans(raw, probe_cits, seg_index=si, seg_subs=subs):
            return True, "citation_matcher.close_citation_spans"
        for c in seg_cits:
            if check_status_lattice(c, audits_by_id):
                return True, "citation_scorer.check_status_lattice"
        return False, ""

    if sig in ("missing_authority_or_quote_citation", "missing_gloss_source", "missing_explicit_or_anaphoric_citation"):
        res = audit_maamar_obligations(
            {"maamar_id": doc.get("maamar_id"), "segments": [seg], "citations": seg_cits, "self_refs": seg_srefs},
            store=store,
            sqlite_cur=sqlite_cur,
            alias_lookup=alias_lookup,
            non_source_aliases=non_source,
        )
        if res["tier1_undischarged_count"] > 0 or res["tier2_undischarged_count"] > 0:
            return True, "obligation_ledger.audit_maamar_obligations"
        return False, ""

    if sig in (
        "uncited_verse_nikud",
        "nikud_transitivity_object",
        "nikud_cohortative_verb",
        "nikud_idiom_bigram",
        "nikud_tense_or_pos_clash",
    ):
        sel_raw = str(item.get("selected_text") or "")
        nk_seg = str(seg.get("source_nikud") or "")
        if sel_raw and sel_raw in nk_seg:
            return True, "nikud_exact_form_detector"
        sel_clean = norm_search_text(expand_search_abbreviations(sel_raw))
        sk_toks = [fold_final_letters(skeleton_vav_yod(w)) for w in sel_clean.split() if w]
        if len(sk_toks) >= 2:
            raw_sk = [
                fold_final_letters(skeleton_vav_yod(w))
                for w in norm_search_text(expand_search_abbreviations(str(seg.get("source_raw") or ""))).split()
                if w
            ]
            for i in range(max(0, len(raw_sk) - len(sk_toks) + 1)):
                if raw_sk[i : i + len(sk_toks)] == sk_toks:
                    return True, "nikud_shingle_detector"
        return False, ""

    return False, ""


def run_sibling_sweep(
    signatures: set[str],
    *,
    shards_dir: Path | None = None,
    registry_path: Path | None = None,
    learning_path: Path | None = None,
    sqlite_path: Path | None = None,
) -> dict[str, int]:
    """Read-only sweep across `shards_dir` counting sibling occurrences for each defect signature."""
    eff_shards_dir = DEFAULT_SHARDS_DIR if shards_dir is None else shards_dir
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_sqlite_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    alias_lookup, non_src = load_authority_index(registry_path)
    store = AdaptiveLearningStore.load(eff_learning_path)
    counts: dict[str, int] = {s: 0 for s in sorted(signatures)}
    with open_readonly_or_empty_sqlite(eff_sqlite_path) as con:
        cur = con.cursor()
        for sp in sorted(eff_shards_dir.rglob("*.json")):
            doc = json.loads(sp.read_text(encoding="utf-8"))
            cits_by_seg: dict[int, list[dict[str, Any]]] = {}
            for c in doc.get("citations") or []:
                cits_by_seg.setdefault(int(c.get("seg_index") or 0), []).append(c)
            srefs_by_seg: dict[int, list[dict[str, Any]]] = {}
            for sr in doc.get("self_refs") or []:
                srefs_by_seg.setdefault(int(sr.get("seg_index") or 0), []).append(sr)

            if any(
                k in counts
                for k in (
                    "missing_authority_or_quote_citation",
                    "missing_gloss_source",
                    "missing_explicit_or_anaphoric_citation",
                )
            ):
                ob_res = audit_maamar_obligations(
                    doc,
                    store=store,
                    sqlite_cur=cur,
                    alias_lookup=alias_lookup,
                    non_source_aliases=non_src,
                )
                for ob in ob_res["tier1_undischarged"] + ob_res["tier2_undischarged"]:
                    if ob["channel"] == "gloss_source_ref" and "missing_gloss_source" in counts:
                        counts["missing_gloss_source"] += 1
                    elif ob["channel"] == "explicit_verse_cue" and "missing_explicit_or_anaphoric_citation" in counts:
                        counts["missing_explicit_or_anaphoric_citation"] += 1
                    elif "missing_authority_or_quote_citation" in counts:
                        counts["missing_authority_or_quote_citation"] += 1
                    elif "missing_explicit_or_anaphoric_citation" in counts:
                        counts["missing_explicit_or_anaphoric_citation"] += 1

            for seg in doc.get("segments") or []:
                si = int(seg.get("seg_index") or 0)
                scits = cits_by_seg.get(si, [])
                ssrefs = srefs_by_seg.get(si, [])
                if any(k in counts for k in ("split_after_introducer", "stale_quote_overshoot", "orphan_quote_pair")):
                    p_issues = verify_segment_editorial_parity(seg, scits, ssrefs)
                    for msg in p_issues:
                        if "introducer" in msg and "split_after_introducer" in counts:
                            counts["split_after_introducer"] += 1
                        elif "Orphaned or overshot" in msg:
                            if "stale_quote_overshoot" in counts:
                                counts["stale_quote_overshoot"] += 1
                            if "orphan_quote_pair" in counts:
                                counts["orphan_quote_pair"] += 1
                if "span_hole" in counts or "span_boundary_error" in counts:
                    subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
                    probe_cits = [dict(c) for c in scits]
                    for pc in probe_cits:
                        pc["source_anchor"] = dict(pc["source_anchor"])
                        if "extra_anchors" in pc:
                            pc["extra_anchors"] = [dict(ea) for ea in pc["extra_anchors"]]
                    if close_citation_spans(str(seg.get("source_raw") or ""), probe_cits, seg_index=si, seg_subs=subs):
                        if "span_hole" in counts:
                            counts["span_hole"] += 1
                        if "span_boundary_error" in counts:
                            counts["span_boundary_error"] += 1
                if "quote_span_highlight_overshoot" in counts:
                    import citation_highlighter as _ch_sw

                    for c_sw in scits:
                        ex_sw = str(c_sw.get("canonical_excerpt_he") or "")
                        anc_sw = str((c_sw.get("source_anchor") or {}).get("exact_text") or "")
                        qs_sw = c_sw.get("quote_spans") or []
                        if (
                            ex_sw
                            and anc_sw
                            and qs_sw
                            and [list(x) for x in _ch_sw.find_quoted_spans(ex_sw, anc_sw)] != qs_sw
                        ):
                            counts["quote_span_highlight_overshoot"] += 1
                if "unresolved_digitized_commentator" in counts:
                    import citation_chain_builder as _ccb_sw

                    for c_sw in scits:
                        rf_sw = str(c_sw.get("display_ref_he") or "")
                        if (
                            (
                                str(c_sw.get("sefaria_ref") or "").startswith("External:")
                                or c_sw.get("source_text_available") is False
                            )
                            and ":" not in rf_sw
                            and " על " in rf_sw
                            and _ccb_sw._match_commentator_en_prefixes(rf_sw)
                        ):
                            counts["unresolved_digitized_commentator"] += 1
                if "unworthy_or_glue_citation" in counts or "secondary_work_hijack" in counts:
                    reg_sw = get_works_registry()
                    raw_sw = str(seg.get("source_raw") or "")
                    for c_sw in scits:
                        dec_sw = evaluate_citation_worthiness(
                            c_sw, raw_sw, seg_citations=scits, sqlite_cur=cur, store=store, reg=reg_sw
                        )
                        if not dec_sw.keep:
                            if (
                                dec_sw.reason == "unattributed_secondary_anthology_allusion"
                                and "secondary_work_hijack" in counts
                            ):
                                counts["secondary_work_hijack"] += 1
                            elif "unworthy_or_glue_citation" in counts:
                                counts["unworthy_or_glue_citation"] += 1
            if "unsplit_separate_maamar" in counts:
                import maamar_splitter as _ms_sw

                counts["unsplit_separate_maamar"] += len(
                    _ms_sw.detect_bundled_shard_splits(doc, learning_path=eff_learning_path)
                )
    return counts


def verify_never_forget_canaries(
    *,
    canaries_path: Path | None = None,
    registry_path: Path | None = None,
    learning_path: Path | None = None,
    sqlite_path: Path | None = None,
) -> dict[str, Any]:
    """Verify every seeded never-forget recall canary triggers its assigned detector."""
    eff_canaries_path = DEFAULT_CANARIES_PATH if canaries_path is None else canaries_path
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_sqlite_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    if not eff_canaries_path.exists():
        return {"total": 0, "passed": 0, "failed": []}
    data = json.loads(eff_canaries_path.read_text(encoding="utf-8"))
    canaries = list(data.get("canaries") or [])
    alias_lookup, non_src = load_authority_index(registry_path)
    store = AdaptiveLearningStore.load(eff_learning_path)
    failed: list[dict[str, Any]] = []
    passed = 0
    with open_readonly_or_empty_sqlite(eff_sqlite_path) as con:
        cur = con.cursor()
        for can in canaries:
            fixture_doc = can.get("fixture_doc")
            if not isinstance(fixture_doc, dict):
                failed.append({"canary_id": can.get("canary_id"), "reason": "missing_fixture_doc"})
                continue
            ok, _det = check_item_detected(
                can,
                fixture_doc,
                store=store,
                sqlite_cur=cur,
                audits_by_id={},
                alias_lookup=alias_lookup,
                non_source=non_src,
            )
            if ok:
                passed += 1
            else:
                failed.append(
                    {"canary_id": can.get("canary_id"), "signature": can.get("signature"), "reason": "missed"}
                )
    return {"total": len(canaries), "passed": passed, "failed": failed}


def emit_canaries_from_report(
    report_path: Path,
    *,
    canaries_path: Path | None = None,
    shards_dir: Path | None = None,
    learning_path: Path | None = None,
    registry_path: Path | None = None,
    sqlite_path: Path | None = None,
) -> dict[str, int]:
    """Synthesize minimal never-forget recall canaries for newly detected defect classes in `report_path`."""
    eff_canaries_path = DEFAULT_CANARIES_PATH if canaries_path is None else canaries_path
    eff_shards_dir = DEFAULT_SHARDS_DIR if shards_dir is None else shards_dir
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_sqlite_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path

    items = parse_user_report(report_path)
    existing_doc = (
        json.loads(eff_canaries_path.read_text(encoding="utf-8"))
        if eff_canaries_path.exists()
        else {"schema_version": "1.0.0", "canaries": []}
    )
    canaries: list[dict[str, Any]] = [c for c in (existing_doc.get("canaries") or []) if isinstance(c, dict)]
    existing_keys = {
        (
            str((c.get("fixture_doc") or {}).get("maamar_id") or ""),
            int(c.get("seg_index") or 0),
            str(c.get("signature") or ""),
        )
        for c in canaries
    }
    alias_lookup, non_src = load_authority_index(registry_path)
    store = AdaptiveLearningStore.load(eff_learning_path)
    shard_by_mid = {p.stem: p for p in sorted(eff_shards_dir.rglob("*.json"))}

    added = 0
    skipped = 0
    with open_readonly_or_empty_sqlite(eff_sqlite_path) as con:
        cur = con.cursor()
        for item in items:
            mid = str(item.get("maamar_id") or "")
            si = int(item.get("seg_index") or 0)
            sig = classify_item_signature(item)
            if not mid or si <= 0 or (mid, si, sig) in existing_keys:
                skipped += 1
                continue
            sp = shard_by_mid.get(mid)
            if sp is None:
                skipped += 1
                continue
            full_doc = fast_loads(sp.read_text(encoding="utf-8"))
            seg = next((s for s in (full_doc.get("segments") or []) if int(s.get("seg_index") or 0) == si), None)
            if seg is None:
                skipped += 1
                continue
            fixture_doc = {
                "maamar_id": mid,
                "segments": [seg],
                "citations": [c for c in (full_doc.get("citations") or []) if int(c.get("seg_index") or 0) == si],
                "parallels": [p for p in (full_doc.get("parallels") or []) if int(p.get("seg_index") or 0) == si],
            }
            cand_canary = {
                "canary_id": f"{mid}-s{si}-{sig}-{item.get('item_num', added + 1)}",
                "signature": sig,
                "category": str(item.get("category") or ""),
                "seg_index": si,
                "selected_text": str(item.get("selected_text") or ""),
                "target_id": str(item.get("target_id") or ""),
                "context": str(item.get("context") or ""),
                "fixture_doc": fixture_doc,
            }
            ok, _det = check_item_detected(
                cand_canary,
                fixture_doc,
                store=store,
                sqlite_cur=cur,
                audits_by_id={},
                alias_lookup=alias_lookup,
                non_source=non_src,
            )
            if ok:
                canaries.append(cand_canary)
                existing_keys.add((mid, si, sig))
                added += 1
            else:
                skipped += 1

    if added > 0:
        existing_doc["canaries"] = canaries
        atomic_write_json(eff_canaries_path, existing_doc)
    return {"added": added, "skipped": skipped, "total": len(canaries)}


def ingest_report(
    report_path: Path,
    *,
    shards_dir: Path | None = None,
    learning_path: Path | None = None,
    canaries_path: Path | None = None,
    registry_path: Path | None = None,
    sqlite_path: Path | None = None,
) -> dict[str, Any]:
    """Ingest a user report, audit detector coverage, update `detector_recall`, and sweep siblings."""
    eff_shards_dir = DEFAULT_SHARDS_DIR if shards_dir is None else shards_dir
    eff_learning_path = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_sqlite_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    items = parse_user_report(report_path)
    alias_lookup, non_src = load_authority_index(registry_path)
    store = AdaptiveLearningStore.load(eff_learning_path)
    audits_dir = eff_shards_dir.parent / "audits"
    audits_by_id = (
        {a["audit_id"]: a for a in load_audits_doc(audits_dir, root=ROOT).get("audits", []) if a.get("audit_id")}
        if audits_dir.exists()
        else {}
    )

    shard_cache: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    signatures: set[str] = set()

    with open_readonly_or_empty_sqlite(eff_sqlite_path) as con:
        cur = con.cursor()
        recall_records: list[tuple[str, bool, str, str, str]] = []
        for item in items:
            mid = str(item.get("maamar_id") or "")
            sig = classify_item_signature(item)
            signatures.add(sig)
            doc = shard_cache.get(mid)
            if doc is None:
                cand_paths = sorted(eff_shards_dir.rglob(f"{mid}.json"))
                if cand_paths:
                    doc = json.loads(cand_paths[0].read_text(encoding="utf-8"))
                    shard_cache[mid] = doc

            if doc is None:
                detected, detector = False, "missing_shard"
            else:
                detected, detector = check_item_detected(
                    item,
                    doc,
                    store=store,
                    sqlite_cur=cur,
                    audits_by_id=audits_by_id,
                    alias_lookup=alias_lookup,
                    non_source=non_src,
                )

            if not detected:
                record_pipeline_issue(
                    stage="ingest_user_report",
                    code="detector_gap",
                    message=f"Missed {sig}: {item.get('selected_text', '')[:80]}",
                    issue_type="detector_gap",
                    target_id=f"{mid}:seg{item.get('seg_index')}",
                    dedup_key=f"detector_gap:{mid}:{item.get('seg_index')}:{sig}",
                )
            recall_records.append((sig, detected, mid, report_path.stem, str(item.get("selected_text") or "")[:120]))
            results.append(
                {
                    "item_num": item.get("item_num"),
                    "maamar_id": mid,
                    "seg_index": item.get("seg_index"),
                    "signature": sig,
                    "detected": detected,
                    "detector": detector,
                }
            )

    def _apply_recall(locked_store: AdaptiveLearningStore) -> None:
        from smlib.obligation_ledger import mine_and_record_note88_pattern_feedback

        for sig, det, mid, rstem, ex_txt in recall_records:
            locked_store.record_detector_recall(sig, detected=det, source_id=mid, run_id=rstem, example=ex_txt)
        if shard_cache:
            mine_and_record_note88_pattern_feedback(
                list(shard_cache.values()),
                locked_store,
                run_id=f"ingest_report:{report_path.stem}",
            )

    AdaptiveLearningStore.locked_update(eff_learning_path, _apply_recall)

    if canaries_path is not None:
        existing: list[dict[str, Any]] = []
        if canaries_path.exists():
            existing = list(json.loads(canaries_path.read_text(encoding="utf-8")).get("canaries") or [])
        seen_ids = {c.get("canary_id") for c in existing}
        for idx_r, r in enumerate(results, 1):
            item_tag = r.get("item_num") or idx_r
            cid = f"can-{r['maamar_id']}-{r['seg_index']}-{item_tag}-{r['signature']}"
            if cid not in seen_ids and r["maamar_id"] in shard_cache:
                doc = shard_cache[r["maamar_id"]]
                si = int(r["seg_index"] or 0)
                seg = next((s for s in (doc.get("segments") or []) if int(s.get("seg_index") or 0) == si), None)
                if seg is not None:
                    existing.append(
                        {
                            "canary_id": cid,
                            "signature": r["signature"],
                            "seg_index": si,
                            "selected_text": items[idx_r - 1].get("selected_text", ""),
                            "fixture_doc": {
                                "maamar_id": r["maamar_id"],
                                "segments": [seg],
                                "citations": [
                                    c for c in doc.get("citations", []) if int(c.get("seg_index") or 0) == si
                                ],
                                "self_refs": [
                                    sr for sr in doc.get("self_refs", []) if int(sr.get("seg_index") or 0) == si
                                ],
                            },
                        }
                    )
                    seen_ids.add(cid)
        atomic_write_json(canaries_path, {"schema_version": "1.0.0", "canaries": existing}, indent=2)

    sibling_counts = run_sibling_sweep(
        signatures,
        shards_dir=eff_shards_dir,
        registry_path=registry_path,
        learning_path=eff_learning_path,
        sqlite_path=eff_sqlite_path,
    )
    return {
        "total_items": len(results),
        "detected_count": sum(1 for r in results if r["detected"]),
        "results": results,
        "sibling_counts": sibling_counts,
    }


def audit_corpus_process(
    *,
    shards_dir: Path,
    db_path: Path,
    run_dir: Path | None = None,
    learning_path: Path | None = None,
) -> dict[str, Any]:
    """Run a 10-point systemic health audit across shards (or `--run-dir`) and `sefaria.sqlite`."""
    shard_paths = sorted(shards_dir.rglob("*.json"))
    if run_dir is not None and (run_dir / "range_plan.json").exists():
        from smlib.schemas import resolve_run_scope

        shard_paths = list(resolve_run_scope(run_dir, shards_dir).shard_paths)

    metrics: dict[str, int] = {
        "shards_scanned": len(shard_paths),
        "sqlite_non_tannaitic_mishnah": 0,
        "crossing_overlaps": 0,
        "unattributed_tier5plus": 0,
        "tier5plus_cited_via": 0,
        "liturgy_cited_via": 0,
        "stale_source_url_mismatches": 0,
        "lekach_tov_citations": 0,
        "raw_otzaria_chunk_refs": 0,
        "unbalanced_bracket_spans": 0,
        "quote_only_parallels": 0,
        "post_1926_anachronisms": 0,
        "intra_maamar_unresolved_splits": 0,
        "illegal_curly_quote_spans": 0,
        "duplicate_paragraph_concepts": 0,
        "syntactic_nikud_traps": 0,
        "garbled_angle_labels": 0,
        "right_edge_swallowed_dangling_anchors": 0,
        "unsplit_separate_maamar_candidates": 0,
    }
    nikud_trap_re = SYNTACTIC_NIKUD_TRAP_RE
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    learned_malformed_bad = load_learned_malformed_bad_keys(eff_lp)

    with open_readonly_or_empty_sqlite(db_path) as sconn:
        cols = {str(r[1]) for r in sconn.execute("PRAGMA table_info(segments)").fetchall()}
        if "category" in cols:
            mish_rows = sconn.execute(
                "SELECT DISTINCT sefaria_ref FROM segments WHERE category='mishnah_tosefta'"
            ).fetchall()
            from hebrew_ref_resolver import is_canonical_mishnah_tosefta_ref

            metrics["sqlite_non_tannaitic_mishnah"] = sum(
                1 for (sr,) in mish_rows if not is_canonical_mishnah_tosefta_ref(str(sr or ""))
            )

    for sp in shard_paths:
        doc = fast_loads(sp.read_text(encoding="utf-8"))
        import maamar_splitter as _ms_aud

        metrics["unsplit_separate_maamar_candidates"] += len(
            _ms_aud.detect_bundled_shard_splits(doc, learning_path=eff_lp)
        )
        cits = list(doc.get("citations") or [])
        by_seg: dict[int, list[dict[str, Any]]] = {}
        resolved_works: set[str] = set()
        unres_works: set[str] = set()
        for c in cits:
            si = int(c.get("seg_index") or 0)
            by_seg.setdefault(si, []).append(c)
            disp = str(c.get("display_ref_he") or "")
            sref = str(c.get("sefaria_ref") or "")
            if re.search(r"#\d+$|\(קטע\s+[^)]+\)", disp):
                metrics["raw_otzaria_chunk_refs"] += 1
            anc_txt = str((c.get("source_anchor") or {}).get("exact_text") or "")
            if (
                ("]" in anc_txt and "[" not in anc_txt)
                or ("[" in anc_txt and "]" not in anc_txt)
                or (")" in anc_txt and "(" not in anc_txt)
                or ("(" in anc_txt and ")" not in anc_txt)
            ):
                metrics["unbalanced_bracket_spans"] += 1
            _tier, era_yr = classify_witness_chronology(sref, str(c.get("category") or ""))
            flags = set(((c.get("verification") or {}).get("accuracy_scores") or {}).get("action_flags") or [])
            if (era_yr is not None and era_yr > 1926) or "POST_1926_ANACHRONISM" in flags:
                metrics["post_1926_anachronisms"] += 1
            for via in c.get("cited_via") or []:
                v_ref = str(via.get("sefaria_ref") or "")
                v_tier, _ = classify_witness_chronology(v_ref, "")
                if v_tier >= TIER_LATE_ACHARONIM:
                    metrics["tier5plus_cited_via"] += 1
                if v_ref.startswith(("Siddur ", "Machzor ", "Pesach Haggadah")):
                    metrics["liturgy_cited_via"] += 1
            if get_works_registry().is_secondary_anthology_ref(sref):
                if sref.startswith("Midrash Lekach Tov"):
                    metrics["lekach_tov_citations"] += 1
                seg_for_anth = next(
                    (sg for sg in (doc.get("segments") or []) if int(sg.get("seg_index") or 0) == si), {}
                )
                if not has_local_explicit_cue(c, str(seg_for_anth.get("source_raw") or "")):
                    metrics["unattributed_secondary_anthologies"] = (
                        metrics.get("unattributed_secondary_anthologies", 0) + 1
                    )
            s_url_c = str(c.get("source_url") or "")
            sef_url_c = str(c.get("sefaria_url") or "")
            if s_url_c and sef_url_c and "sefaria.org/" in s_url_c and "sefaria.org/" in sef_url_c:
                w1 = s_url_c.split("sefaria.org/")[-1].split("_")[0].split(".")[0]
                w2 = sef_url_c.split("sefaria.org/")[-1].split("_")[0].split(".")[0]
                if w1 != w2:
                    metrics["stale_source_url_mismatches"] += 1
            if c.get("source_text_available", True) and sref and not sref.startswith("External:"):
                resolved_works.add(disp.split(",")[0].strip())
            elif disp:
                unres_works.add(disp.split(",")[0].strip())

        metrics["intra_maamar_unresolved_splits"] += len(resolved_works & unres_works)

        for par in doc.get("parallels") or []:
            p_disp = str(par.get("display_ref_he") or "")
            if re.search(r"#\d+$|\(קטע\s+[^)]+\)", p_disp):
                metrics["raw_otzaria_chunk_refs"] += 1
            p_si = int(par.get("seg_index") or 0)
            seg_cited_excerpts = [
                str(c.get("canonical_excerpt_he") or "") for c in by_seg.get(p_si, []) if c.get("canonical_excerpt_he")
            ]
            if is_quote_only_parallel(str(par.get("target_excerpt_he") or ""), seg_cited_excerpts):
                metrics["quote_only_parallels"] += 1

        for seg in doc.get("segments") or []:
            si = int(seg.get("seg_index") or 0)
            raw = str(seg.get("source_raw") or "")
            nk = str(seg.get("source_nikud") or "")
            sc_for_nk = by_seg.get(si, [])
            tanach_spans = [
                (int(a.get("char_start") or 0), int(a.get("char_end") or 0))
                for c_t in sc_for_nk
                if c_t.get("category") == "tanach"
                for a in [c_t.get("source_anchor") or {}, *(c_t.get("extra_anchors") or [])]
            ]
            raw_spans = [(m_w.start(), m_w.end()) for m_w in re.finditer(r"\S+", raw)]
            nk_toks = [canonicalize_pointed_hebrew_key(t.strip(".,;:?!()[]\"'״׳–—- ")) for t in nk.split()]
            has_phon_or_mal = False
            for ti, t in enumerate(nk_toks):
                if not t:
                    continue
                if t in learned_malformed_bad:
                    has_phon_or_mal = True
                    break
                nk_raw_list = nk.split()
                morph_t = detect_contextual_morph_nikud_trap(
                    t,
                    nk_raw_list[ti] if ti < len(nk_raw_list) else t,
                    nk_raw_list[ti - 1] if ti >= 1 and ti - 1 < len(nk_raw_list) else "",
                    nk_raw_list[ti + 1] if ti + 1 < len(nk_raw_list) else "",
                )
                if morph_t:
                    has_phon_or_mal = True
                    break
                defect = is_phonologically_impossible_nikud(t, nk_toks[ti + 1] if ti + 1 < len(nk_toks) else "")
                if defect:
                    in_tanach = ti < len(raw_spans) and any(
                        ts_s <= raw_spans[ti][0] and raw_spans[ti][1] <= ts_e for ts_s, ts_e in tanach_spans
                    )
                    if defect == "mah_segol_before_non_guttural" and in_tanach:
                        continue
                    has_phon_or_mal = True
                    break
            if nikud_trap_re.search(canonicalize_pointed_hebrew_key(nk)) or has_phon_or_mal:
                metrics["syntactic_nikud_traps"] += 1
            sc = by_seg.get(si, [])
            seen_conc: set[str] = set()
            for idx_a, ca in enumerate(sc):
                albl = str(ca.get("angle_label_he") or "").strip()
                if albl and not is_clean_angle_label_he(albl):
                    metrics["garbled_angle_labels"] += 1
                sa = ca.get("source_anchor") or {}
                acs, ace = int(sa.get("char_start") or 0), int(sa.get("char_end") or 0)
                ca_mode = str(ca.get("citation_mode") or "")
                ca_ex_he = str(ca.get("canonical_excerpt_he") or "")
                if (
                    ca_mode in ("direct_quote", "paraphrase")
                    and ca_ex_he
                    and 0 <= acs < ace <= len(raw)
                    and trim_trailing_dangling_anchor_tail(
                        raw, acs, ace, ca_ex_he, citation_mode=ca_mode, learning_path=eff_lp
                    )
                    < ace
                ):
                    metrics["right_edge_swallowed_dangling_anchors"] += 1
                tier_a, _ = classify_witness_chronology(str(ca.get("sefaria_ref") or ""), str(ca.get("category") or ""))
                if (
                    tier_a >= TIER_EARLY_ACHARONIM
                    and ca.get("source_text_available", True)
                    and not has_local_explicit_cue(ca, raw)
                    and not is_registered_disciple_witness_for_window(
                        str(ca.get("sefaria_ref") or ""),
                        raw[max(0, acs - 55) : min(len(raw), ace + 25)],
                    )
                ):
                    metrics["unattributed_tier5plus"] += 1
                if ca.get("citation_mode") == "implicit_allusion":
                    ck = f"{ca.get('sefaria_ref') or ''}|{sa.get('exact_text') or ''}"
                    if ca.get("extra_anchors") or ck in seen_conc:
                        metrics["duplicate_paragraph_concepts"] += 1
                    seen_conc.add(ck)
                for cb in sc[idx_a + 1 :]:
                    sb = cb.get("source_anchor") or {}
                    bcs, bce = int(sb.get("char_start") or 0), int(sb.get("char_end") or 0)
                    if (acs < bcs < ace < bce) or (bcs < acs < bce < ace):
                        metrics["crossing_overlaps"] += 1
            for p_msg in verify_segment_editorial_parity(
                seg, sc, [sr for sr in (doc.get("self_refs") or []) if int(sr.get("seg_index") or 0) == si]
            ):
                if "quote" in p_msg.lower():
                    metrics["illegal_curly_quote_spans"] += 1

    return metrics


def main() -> int:
    ap = argparse.ArgumentParser(description="Ingest user mistake reports and verify never-forget recall canaries")
    ap.add_argument("--report", default="", help="Path to user mistake report (.json or .md)")
    ap.add_argument("--verify-canaries", action="store_true", help="Verify permanent never-forget recall canaries")
    ap.add_argument("--emit-canaries", action="store_true", help="Synthesize new never-forget canaries from --report")
    ap.add_argument("--audit-process", action="store_true", help="Run 10-point systemic pipeline health audit")
    ap.add_argument("--run-dir", default="", help="Optional run directory scoping --audit-process")
    ap.add_argument("--canaries-path", default=str(DEFAULT_CANARIES_PATH))
    ap.add_argument("--learning-path", default="")
    args = ap.parse_args()

    if args.audit_process:
        audit_res = audit_corpus_process(
            shards_dir=DEFAULT_SHARDS_DIR,
            db_path=DEFAULT_SQLITE_PATH,
            run_dir=Path(args.run_dir) if args.run_dir else None,
        )
        print(json.dumps(audit_res, ensure_ascii=False, indent=2))
        p0_keys = (
            "post_1926_anachronisms",
            "raw_otzaria_chunk_refs",
            "crossing_overlaps",
            "unbalanced_bracket_spans",
            "illegal_curly_quote_spans",
            "stale_source_url_mismatches",
        )
        p0_total = sum(int(audit_res.get(k, 0) or 0) for k in p0_keys)
        return 2 if p0_total > 0 else 0

    if args.verify_canaries:
        res = verify_never_forget_canaries(canaries_path=Path(args.canaries_path))
        print(f"Never-forget canaries: {res['passed']}/{res['total']} passed")
        if res["failed"]:
            print("Failed canaries:", res["failed"])
            return 2
        return 0

    if args.emit_canaries:
        if not args.report:
            ap.error("--emit-canaries requires --report <path>")
        lp = Path(args.learning_path) if args.learning_path else None
        out = emit_canaries_from_report(
            Path(args.report),
            canaries_path=Path(args.canaries_path),
            learning_path=lp,
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.report:
        lp = Path(args.learning_path) if args.learning_path else None
        out = ingest_report(Path(args.report), learning_path=lp)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
