#!/usr/bin/env python3
"""
Stage Completeness Gate, Automatic Retry-Batch Builder, and Persistent Investigation Logger
for the Shem MiShmuel Assembly Pipeline.

Catches EVERY missing, blank, truncated, unvocalized, or fallback item BEFORE assembly,
generates targeted retry batches (`retry_ingest.json`, `retry_author_batches/*.json`,
`retry_blind_batches/*.json`) when retries are needed (exiting with code 2), and records
all retry events plus non-blocking scholarly anomalies in an append-only deduplicated log:
  - `local_db/logs/pipeline_issues.jsonl`
  - `local_db/logs/INVESTIGATION_SUMMARY.md`

Usage:
  python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage ingest --run-dir local_db/runs/<id>
  python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage author --run-dir local_db/runs/<id>
  python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage blind  --run-dir local_db/runs/<id>
  python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage post-merge [--run-dir local_db/runs/<id>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import detect_typos as dt
import external_source_resolver as esr
import gloss_filter as gf
import nikud_aligner as na
import rashei_tevos_resolver as rtr
import hebrew_ref_resolver as hrr
import unresolved_sources_store as uss
import validate_batch as vb
from smlib.adaptive_learning import AdaptiveLearningStore, resolve_learning_path
from smlib.audits_store import load_audits_doc
from smlib.batching import pack_batches
from smlib.blind import (
    GateError,
    enforce_canary_gate,
    gate,
    load_verdicts_map,
    parse_verdict,
    try_parse_verdict,
)
from smlib.catalog import STREAM_LABELS_HE, VALID_RELS, VALID_ROLES
from smlib.citation_scorer import check_status_lattice
from smlib.collective_motifs import compile_vague_cue_pattern
from smlib.editorial_sync import verify_segment_editorial_parity
from smlib.hebrew_text import DIACRITICS_RE, is_valid_unpointed_he, trim_word_boundary
from smlib.io import (
    atomic_write_json,
    atomic_write_text,
    fast_loads,
    file_lock,
    open_readonly_or_empty_sqlite,
    open_sqlite,
    safe_slug,
)
from smlib.logging_utils import get_logger
from smlib.obligation_ledger import verify_obligations_discharged
from smlib.red_flags import (
    EXIT_RED_FLAG_PAUSE,
    clear_red_flag_pause_report,
    evaluate_stage_red_flags,
    format_red_flag_banner,
    write_red_flag_pause_report,
)
from smlib.schemas import (
    BlindCitationVerdict,
    OptionCBlindVerdict,
    ParallelBlindVerdict,
    SelfRefBlindVerdict,
    TypoBlindVerdict,
    TypoTriageVerdict,
    extract_raw_verdict_fields,
)

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
NAKDAN_DIR = RAW_DIR / "nakdan"
DATA_DIR = ROOT / "data"
LOGS_DIR = ROOT / "local_db" / "logs"
ISSUES_JSONL = LOGS_DIR / "pipeline_issues.jsonl"
SUMMARY_MD = LOGS_DIR / "INVESTIGATION_SUMMARY.md"

MAX_AUTHOR_RETRY_BYTES = 38_000
MAX_BLIND_RETRY_BYTES = 42_000

log = get_logger("verify_stage_outputs")

NIKUD_ALL_RE = DIACRITICS_RE
HEB_WORD_RE = re.compile(r"[\u05D0-\u05EA]{2,}")
EXPLICIT_CUE_RE = re.compile(
    r"(?:^|(?<=[\s(\[\"']))(?:[ושדכבלמה]{1,2})?"
    r"(?:כתיב|שנאמר|מדרש|מ\"ר|ש\"ס|גמרא|רש\"י|רמב\"ן|זוה\"ק|זוהר|מהר\"ל)"
    r"(?=$|[\s.,;:?!()\[\]\"'״׳])"
)


def _get_vague_cue_re(run_dir: Path | None = None) -> re.Pattern[str]:
    lrn_p = resolve_learning_path(run_dir)
    store = (
        AdaptiveLearningStore.load(lrn_p)
        if lrn_p is not None
        else AdaptiveLearningStore(ROOT / "local_db" / "pipeline_learning.json", {})
    )
    return compile_vague_cue_pattern(store)


def _effective_issues_path() -> tuple[Path, bool]:
    env_override = os.environ.get("SM_ISSUES_LOG_PATH", "").strip()
    if env_override:
        return Path(env_override), True
    return ISSUES_JSONL, False


def load_existing_issue_keys() -> set[str]:
    issues_p, _ = _effective_issues_path()
    if not issues_p.exists():
        return set()
    keys: set[str] = set()
    with issues_p.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                keys.add(obj.get("dedup_key", ""))
            except (json.JSONDecodeError, ValueError) as exc:
                log.debug("Skipping malformed line in %s: %s", issues_p, exc)
    return keys


def append_issues(records: list[dict[str, Any]]) -> int:
    issues_p, _ = _effective_issues_path()
    issues_p.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    with file_lock(issues_p):
        seen = load_existing_issue_keys()
        with issues_p.open("a", encoding="utf-8") as f:
            for rec in records:
                dk = rec.get("dedup_key") or f"{rec.get('stage')}:{rec.get('issue_type')}:{rec.get('target_id')}"
                if dk in seen:
                    continue
                seen.add(dk)
                payload = {"logged_at": now_iso, "dedup_key": dk, **rec}
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
                added += 1
    return added


def write_summary_markdown() -> None:
    issues_p, is_redirected = _effective_issues_path()
    summary_p = issues_p.parent / "INVESTIGATION_SUMMARY.md" if is_redirected else SUMMARY_MD
    summary_p.parent.mkdir(parents=True, exist_ok=True)
    if not issues_p.exists():
        atomic_write_text(summary_p, "# Pipeline Investigation Log Summary\n\nNo issues logged.\n")
        return

    entries: list[dict[str, Any]] = []
    for line in issues_p.read_text(encoding="utf-8").splitlines():
        s_line = line.strip()
        if not s_line:
            continue
        try:
            obj = json.loads(s_line)
            if isinstance(obj, dict):
                entries.append(obj)
        except json.JSONDecodeError:
            continue
    by_type = Counter(str(e.get("issue_type") or e.get("code") or "unknown") for e in entries)
    by_sev = Counter(str(e.get("severity") or "info") for e in entries)

    lines = [
        "# Pipeline Failure & Investigation Log Summary",
        "",
        f"Total unique logged items: `{len(entries)}` (`red_flag_pause`: `{by_sev.get('red_flag_pause', 0)}`, `retry_required`: `{by_sev.get('retry_required', 0)}`, `investigate`: `{by_sev.get('investigate', 0)}`, `info`: `{by_sev.get('info', 0)}`)",
        "",
        "## Counts by Issue Category",
        "",
        "| Issue Type | Count | Description |",
        "| :--- | ---: | :--- |",
    ]
    descriptions = {
        "red_flag_pause": "Stop-the-line pause triggered by systemic error cluster, high failure/rejection rate, or Canary decoy failure.",
        "missing_nakdan_or_unvocalized": "Segment returned zero/low nikud vowels from Dicta Nakdan and requires vocalization retry.",
        "missing_authored_maamar": "Authoring batch omitted an expected maamar_id.",
        "blank_or_invalid_authored_field": "Authoring output had a blank, too-short, fallback-copy, or misaligned field.",
        "hallucinated_parallel_ref": "Authoring output proposed a parallel Sefaria ref not in the pre-grounded packet.",
        "missing_or_invalid_blind_verdict": "Blind verifier omitted a blind_id or returned blank claims / invalid scores.",
        "missing_or_invalid_vague_author": "Vague-attribution authoring output missed an item, returned invalid resolution/ref, or had blank attribution note.",
        "missing_or_invalid_vague_blind": "Vague-attribution blind verifier omitted a blind_id or returned blank claims / invalid verdict.",
        "missing_or_invalid_selfref_author": "Self-ref author selector omitted an sref_id or returned an invalid pick / reason.",
        "missing_or_invalid_selfref_blind": "Self-ref blind verifier omitted a blind_id or returned blank claims / invalid verdict.",
        "missing_or_invalid_typo_triage": "Typo triage output missed a candidate tid or failed decision/nikud/unpointed validation.",
        "missing_or_invalid_typo_blind": "Typo blind verifier omitted a bid, returned invalid unpointed claims/kind, or tripped Canary gate.",
        "rejected_sefaria_autolink": "Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link.",
        "girsa_variant_detected": "Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria.",
        "external_or_unconfirmed_source": "Explicitly named external/print source marked with circle (○) pending full text in local DB.",
        "unmatched_citation_cue": 'Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation.',
        "unresolved_vague_cue": 'Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation.',
        "low_nikud_segment": "Assembled segment has < 95% vocalized non-abbreviation Hebrew words.",
        "unexpanded_rashei_tevos": "Non-exempt gershayim acronym in source_raw is missing from rashei_tevos[].",
    }
    for itype, cnt in sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| `{itype}` | `{cnt}` | {descriptions.get(itype, 'Logged pipeline anomaly.')} |")

    lines.extend(["", "## Sample Recent Items for Investigation", ""])
    for e in entries[-25:]:
        sev = str(e.get("severity") or "info").upper()
        itype = str(e.get("issue_type") or e.get("code") or "unknown")
        tgt_id = e.get("target_id") or e.get("stage") or "-"
        detail = e.get("detail") or e.get("message") or ""
        lines.append(f"- **[{sev}] `{itype}`** on `{tgt_id}`: {detail}")

    atomic_write_text(summary_p, "\n".join(lines) + "\n")


def nikud_word_ratio(pointed_text: str) -> tuple[int, int, float]:
    plain_words = 0
    vocalized_words = 0
    for w in pointed_text.split():
        if na.should_skip_token_nikud(w):
            continue  # Skip acronyms, folio refs, and non-vocalizable abbreviations
        if HEB_WORD_RE.search(na.strip_nikud(w)):
            plain_words += 1
            if na.has_vowel(w):
                vocalized_words += 1
    if plain_words == 0:
        return (0, 0, 1.0)
    return (vocalized_words, plain_words, vocalized_words / plain_words)


def _finalize_stage_red_flags(
    stage: str,
    run_dir: Path | None,
    *,
    issues: Sequence[Mapping[str, Any]] = (),
    errors: Sequence[str | Mapping[str, Any]] = (),
    total_items: int | None = None,
    accepted_count: int | None = None,
    rejected_count: int | None = None,
    canary_false_accepts: int = 0,
    canary_total: int = 0,
    extra_flags: Sequence[Mapping[str, Any]] = (),
    ack_red_flags: bool = False,
    base_rc: int = 0,
) -> int:
    combined_errors: list[str | Mapping[str, Any]] = list(issues) + list(errors)
    report = evaluate_stage_red_flags(
        stage,
        errors=combined_errors,
        total_items=total_items,
        accepted_count=accepted_count,
        rejected_count=rejected_count,
        canary_false_accepts=canary_false_accepts,
        canary_total=canary_total,
        extra_flags=extra_flags,
    )
    if report.triggered and not ack_red_flags:
        report_path = write_red_flag_pause_report(report, run_dir=run_dir, log_issue=True)
        write_summary_markdown()
        print(format_red_flag_banner(report, report_path=report_path), flush=True)
        return 3 if base_rc == 3 else EXIT_RED_FLAG_PAUSE
    if not report.triggered and base_rc == 0:
        clear_red_flag_pause_report(run_dir)
    return base_rc


def check_ingest_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    plan = json.loads((run_dir / "range_plan.json").read_text(encoding="utf-8"))
    retry_items: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    total_checked = 0

    for tgt in plan["targets"]:
        sec_id = tgt["section_id"]
        sec_slug = safe_slug(sec_id)
        t_file = RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
        l_file = RAW_DIR / f"shem_mishmuel_{sec_slug}_links.json"
        if not t_file.exists() or not l_file.exists():
            total_checked += 1
            retry_items.append(
                {
                    "section_id": sec_id,
                    "sefaria_book_ref": tgt["sefaria_book_ref"],
                    "reason": "missing_text_or_links_cache",
                }
            )
            issues.append(
                {
                    "stage": "ingest",
                    "severity": "retry_required",
                    "issue_type": "missing_nakdan_or_unvocalized",
                    "target_id": tgt["sefaria_book_ref"],
                    "detail": "Missing cached Sefaria text or links JSON.",
                }
            )
            continue

        he_chs = json.loads(t_file.read_text(encoding="utf-8")).get("he") or []
        if he_chs and isinstance(he_chs[0], str):
            he_chs = [he_chs]
        ch_s = tgt.get("chapter_start") or 1
        ch_e = min(tgt.get("chapter_end") or len(he_chs), len(he_chs))

        sec_nk_file = NAKDAN_DIR / f"shem_mishmuel_{sec_slug}_nikud.json"
        sec_nk = json.loads(sec_nk_file.read_text(encoding="utf-8")) if sec_nk_file.exists() else None

        for ch_num in range(ch_s, ch_e + 1):
            ch_nk_file = NAKDAN_DIR / f"nakdan_{sec_slug}_{ch_num:03d}.json"
            if ch_nk_file.exists():
                nk_segs = json.loads(ch_nk_file.read_text(encoding="utf-8")).get("nikud") or []
            elif sec_nk and ch_num <= len(sec_nk):
                nk_segs = sec_nk[ch_num - 1]
            else:
                total_checked += 1
                retry_items.append({"section_id": sec_id, "chapter": ch_num, "reason": "missing_nakdan_chapter"})
                issues.append(
                    {
                        "stage": "ingest",
                        "severity": "retry_required",
                        "issue_type": "missing_nakdan_or_unvocalized",
                        "target_id": f"{tgt['sefaria_book_ref']} {ch_num}",
                        "detail": f"Missing Nakdan chapter file for {sec_id} chapter {ch_num}.",
                    }
                )
                continue

            expected_segs = len(he_chs[ch_num - 1]) if 1 <= ch_num <= len(he_chs) else 0
            if expected_segs > 0 and len(nk_segs) != expected_segs:
                total_checked += 1
                retry_items.append(
                    {
                        "section_id": sec_id,
                        "chapter": ch_num,
                        "reason": f"nakdan_segment_count_mismatch:{len(nk_segs)}!={expected_segs}",
                    }
                )
                issues.append(
                    {
                        "stage": "ingest",
                        "severity": "retry_required",
                        "issue_type": "missing_nakdan_or_unvocalized",
                        "target_id": f"{tgt['sefaria_book_ref']} {ch_num}",
                        "detail": f"Truncated Nakdan chapter: got {len(nk_segs)} segment(s), expected {expected_segs}.",
                    }
                )
                continue

            total_checked += len(nk_segs)
            for s_idx, n_txt in enumerate(nk_segs, 1):
                voc, tot, ratio = nikud_word_ratio(n_txt)
                if tot >= 5 and (voc == 0 or ratio < 0.90):
                    retry_items.append(
                        {
                            "section_id": sec_id,
                            "chapter": ch_num,
                            "seg_index": s_idx,
                            "reason": "unvocalized_or_low_nikud",
                        }
                    )
                    issues.append(
                        {
                            "stage": "ingest",
                            "severity": "retry_required",
                            "issue_type": "missing_nakdan_or_unvocalized",
                            "target_id": f"{tgt['sefaria_book_ref']} {ch_num}:{s_idx}",
                            "detail": f"Only {voc}/{tot} ({ratio:.0%}) vocalizable Hebrew words pointed (Dicta API fallback or plene drop detected).",
                        }
                    )

    if issues:
        append_issues(issues)
        write_summary_markdown()
    if retry_items:
        retry_path = run_dir / "retry_ingest.json"
        atomic_write_json(retry_path, retry_items)
        print(f"INGEST CHECK FAILED: {len(retry_items)} item(s) need retry -> {retry_path}")
        return _finalize_stage_red_flags(
            "ingest",
            run_dir,
            issues=issues,
            total_items=total_checked,
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    print("INGEST CHECK PASSED: All chapters & vocalizations present with zero unvocalized fallbacks.")
    return _finalize_stage_red_flags(
        "ingest",
        run_dir,
        issues=issues,
        total_items=total_checked,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def _is_valid_unpointed_he(text: Any, min_len: int = 4, max_len: int = 140) -> bool:
    return is_valid_unpointed_he(text, min_len=min_len, max_len=max_len)


def _load_authored_map(directory: Path, primary_glob: str, retry_glob: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not directory.exists():
        return out
    files = [f for f in sorted(directory.glob(primary_glob)) if "_retry_" not in f.name]
    files.extend(sorted(directory.glob(retry_glob)))
    for af in files:
        try:
            arr = json.loads(af.read_text(encoding="utf-8"))
            for it in arr:
                mid = it.get("id") or it.get("bid") or it.get("maamar_id")
                if mid:
                    out[mid] = it
        except Exception as e:
            print(f"Malformed JSON in {af}: {e}")
    return out


def check_author_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
    authored_by_id = _load_authored_map(run_dir / "authored", "authored_*.json", "authored_retry_*.json")

    # Also load original batch items if `existing_option_c_batches` or `author_batches` exists for faithful retry preservation
    orig_batch_by_id: dict[str, dict[str, Any]] = {}
    for bdir_name in ("existing_option_c_batches", "author_batches"):
        bdir = run_dir / bdir_name
        if bdir.exists():
            for bf in sorted(bdir.glob("batch_*.json")):
                for bit in json.loads(bf.read_text(encoding="utf-8")):
                    if bit.get("id"):
                        orig_batch_by_id[bit["id"]] = bit

    failed_lean_items: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    for pkt in pkts:
        mid = pkt["maamar_id"]
        mode = pkt.get("author_mode", "full")
        reasons: list[str] = []
        auth = authored_by_id.get(mid)
        if not auth:
            reasons.append("missing_maamar_in_authored_output")
            issues.append(
                {
                    "stage": "author",
                    "severity": "retry_required",
                    "issue_type": "missing_authored_maamar",
                    "target_id": mid,
                    "detail": "Maamar missing from authored/*.json.",
                }
            )
        else:
            if mode == "full":
                hdr = (auth.get("hdr") or auth.get("header_he") or "").strip()
                if len(hdr) < 8 or NIKUD_ALL_RE.search(hdr):
                    reasons.append("blank_short_or_vocalized_header")

                mavo = auth.get("mavo") or {}
                msum = (mavo.get("sum") or mavo.get("summary_he") or "").strip()
                yesod = mavo.get("yesod") or mavo.get("core_yesod") or {}
                yst = (yesod.get("st") or yesod.get("statement_he") or "").strip()
                avd = (mavo.get("avodah") or mavo.get("avodah_takeaway_he") or "").strip()
                k_list = mavo.get("k") if "k" in mavo else mavo.get("kushyos")

                if len(msum) < 30:
                    reasons.append("blank_or_too_short_mavo_summary")
                if len(yst) < 20:
                    reasons.append("blank_or_too_short_core_yesod")
                if len(avd) < 15:
                    reasons.append("blank_or_too_short_avodah_takeaway")
                body_seg_count = sum(
                    1
                    for s in pkt["segments"]
                    if not (
                        s.get("is_year_header")
                        or (s.get("discourse_role") == "year_header" and len(s["source_raw"].strip()) < 45)
                    )
                )
                if body_seg_count >= 2 and not k_list:
                    reasons.append("missing_kushyos_on_multi_segment_maamar")

            segs_in = auth.get("segs") if "segs" in auth else auth.get("segments_biur", [])
            by_s = {(x.get("s") or x.get("seg_index")): x for x in (segs_in or []) if isinstance(x, dict)}
            seen_gl_keys: set[str] = set()

            for seg in pkt["segments"]:
                s_i = seg["seg_index"]
                s_raw = seg["source_raw"].strip()
                is_yr_hdr = bool(
                    seg.get("is_year_header")
                    or (seg.get("discourse_role") == "year_header" and len(s_raw) < 45)
                    or (s_i == 1 and len(s_raw) < 45 and len(pkt["segments"]) >= 2)
                )
                b_obj = by_s.get(s_i)
                if not b_obj:
                    if is_yr_hdr and mode == "delta_gloss":
                        continue
                    reasons.append(f"missing_seg_{s_i}")
                    continue

                if any(k in b_obj for k in ("b", "w", "biur_he", "elucidation_woven_he")):
                    reasons.append(f"forbidden_legacy_biur_field_seg_{s_i}")

                if mode == "full":
                    role = b_obj.get("r") or b_obj.get("discourse_role")
                    if role not in VALID_ROLES:
                        reasons.append(f"invalid_role_seg_{s_i}")

                if not is_yr_hdr:
                    step_val = (b_obj.get("step") or b_obj.get("step_he") or "").strip()
                    if not _is_valid_unpointed_he(step_val, 4, 140) or step_val == s_raw:
                        reasons.append(f"invalid_or_missing_step_seg_{s_i}")

                    expected_subs = int(seg.get("sub_count") or 0)
                    if expected_subs >= 2:
                        sub_steps = b_obj.get("sub_steps")
                        if not isinstance(sub_steps, list) or len(sub_steps) != expected_subs:
                            reasons.append(f"sub_steps_count_mismatch_seg_{s_i}:expected_{expected_subs}")
                        elif any(not _is_valid_unpointed_he(ss, 4, 140) for ss in sub_steps):
                            reasons.append(f"invalid_sub_step_text_seg_{s_i}")
                    elif "splits" in b_obj:
                        splits_val = b_obj.get("splits")
                        n_toks = len(s_raw.split())
                        if not isinstance(splits_val, list):
                            reasons.append(f"invalid_splits_type_seg_{s_i}")
                        elif any(
                            not isinstance(sp, int) or isinstance(sp, bool) or sp <= 0 or sp >= n_toks
                            for sp in splits_val
                        ):
                            reasons.append(f"out_of_bounds_split_seg_{s_i}")
                        elif any(splits_val[idx_sp] >= splits_val[idx_sp + 1] for idx_sp in range(len(splits_val) - 1)):
                            reasons.append(f"non_increasing_splits_seg_{s_i}")
                        elif len(splits_val) > 0:
                            exp_n = len(splits_val) + 1
                            sub_steps = b_obj.get("sub_steps")
                            if not isinstance(sub_steps, list) or len(sub_steps) != exp_n:
                                reasons.append(f"sub_steps_split_mismatch_seg_{s_i}:expected_{exp_n}")
                            elif any(not _is_valid_unpointed_he(ss, 4, 140) for ss in sub_steps):
                                reasons.append(f"invalid_sub_step_text_seg_{s_i}")

                rt_spans = rtr.extract_rashei_tevos(seg["source_raw"], contextual_overrides={})
                for g_i, g_it in enumerate(b_obj.get("gl") or []):
                    if isinstance(g_it, list) and len(g_it) >= 2:
                        ph, gl_txt = str(g_it[0]), str(g_it[1])
                    elif isinstance(g_it, dict):
                        ph, gl_txt = str(g_it.get("phrase_he") or ""), str(g_it.get("gloss_he") or "")
                    else:
                        reasons.append(f"bad_gloss_format_seg_{s_i}_{g_i}")
                        break
                    if not ph or ph not in seg["source_raw"]:
                        reasons.append(f"gloss_phrase_not_in_raw_seg_{s_i}:{ph[:25]}")
                    elif not _is_valid_unpointed_he(gl_txt, 3, 140):
                        reasons.append(f"invalid_gloss_explanation_seg_{s_i}_{g_i}")
                    else:
                        gs_pos = seg["source_raw"].find(ph)
                        ge_pos = gs_pos + len(ph)
                        gl_reasons = gf.check_gloss_quality(seg["source_raw"], gs_pos, ge_pos, ph, gl_txt, rt_spans)
                        if gl_reasons:
                            reasons.append(f"gloss_rt_mirror_seg_{s_i}_{g_i}:{','.join(gl_reasons)}")
                        pkey = gf.normalize_gloss_phrase_key(ph)
                        if pkey and pkey in seen_gl_keys:
                            reasons.append(f"duplicate_gloss_seg_{s_i}_{g_i}")
                        elif pkey:
                            seen_gl_keys.add(pkey)

            if mode == "full":
                tops = auth.get("tops") if "tops" in auth else auth.get("topics", [])
                if not tops:
                    reasons.append("missing_topics")
                else:
                    for tp in tops:
                        t_str = (tp.get("term") or tp.get("term_he") or "").strip()
                        if not t_str or len(t_str.split()) > 6:
                            reasons.append("blank_or_overlong_topic_term")
                            break

                cand_pars = pkt.get("candidate_parallels") or []
                allowed_srefs = {p["sefaria_ref"] for p in cand_pars}
                allowed_cids = {p.get("cand_id") for p in cand_pars if p.get("cand_id")}
                pars_in = auth.get("pars") if "pars" in auth else auth.get("selected_parallels", [])
                for sp in pars_in or []:
                    sref = sp.get("sref") or sp.get("sefaria_ref") or ""
                    cid = sp.get("cid") or ""
                    if (
                        (not sref and not cid)
                        or (sref and sref not in allowed_srefs)
                        or (cid and cid not in allowed_cids)
                    ):
                        reasons.append(f"hallucinated_parallel_ref:{sref or cid}")
                    fn_txt = (sp.get("fn") or sp.get("footnote_he") or "").strip()
                    if len(fn_txt) < 20:
                        reasons.append(f"blank_or_short_footnote:{sref or cid}")
                    tier = sp.get("tier", "iyun")
                    if tier not in ("iyun", "ayen_od"):
                        reasons.append(f"invalid_parallel_tier:{tier}")
                    elif tier == "iyun" and len((sp.get("gq") or sp.get("guiding_question_he") or "").strip()) < 8:
                        reasons.append(f"missing_gq_on_iyun:{sref or cid}")
                    elif tier == "ayen_od" and len((sp.get("note") or sp.get("one_line_note_he") or "").strip()) < 8:
                        reasons.append(f"missing_note_on_ayen_od:{sref or cid}")
                    rel = sp.get("rel") or sp.get("relationship_type") or "parallel_synthesis"
                    if rel not in VALID_RELS:
                        reasons.append(f"invalid_parallel_rel:{rel}")

            if reasons:
                issues.append(
                    {
                        "stage": "author",
                        "severity": "retry_required",
                        "issue_type": "blank_or_invalid_authored_field",
                        "target_id": mid,
                        "detail": ", ".join(reasons),
                    }
                )

        if reasons:
            base_it = (
                dict(orig_batch_by_id[mid])
                if mid in orig_batch_by_id
                else {
                    "id": mid,
                    "mode": mode,
                    "sec": pkt.get("section_title_he", ""),
                    "yr": pkt["year"]["hebrew"],
                    "occ": pkt["occasion"]["label_he"],
                    "segs": [[s["seg_index"], s["source_raw"]] for s in pkt["segments"]],
                    "c_cits": [
                        [c["seg_index"], c["display_ref_he"], c["sefaria_ref"], c["source_anchor"]["exact_text"]]
                        for c in pkt.get("candidate_citations", [])
                        if not c.get("unconfirmed_external")
                    ],
                    "c_pars": [
                        {"sref": p["sefaria_ref"], "ref_he": p["display_ref_he"], "txt": p["target_excerpt_he"]}
                        for p in pkt.get("candidate_parallels", [])
                    ],
                }
            )
            base_it["retry_reasons"] = reasons
            failed_lean_items.append(base_it)

    if issues:
        append_issues(issues)
        write_summary_markdown()

    retry_dir = run_dir / "retry_author_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()

    if failed_lean_items:
        full_fails = [it for it in failed_lean_items if it.get("mode", "full") == "full"]
        delta_fails = [it for it in failed_lean_items if it.get("mode", "full") == "delta_gloss"]
        if full_fails and delta_fails:
            n_fb = _pack_retry_batches(
                full_fails, retry_dir, "retry_batch_full", MAX_AUTHOR_RETRY_BYTES, clean_dir=False
            )
            n_db = _pack_retry_batches(
                delta_fails, retry_dir, "retry_batch_delta", MAX_AUTHOR_RETRY_BYTES, clean_dir=False
            )
            print(
                f"AUTHOR CHECK FAILED: {len(failed_lean_items)} maamar(im) require retry -> {retry_dir} "
                f"({n_fb} retry_batch_full [Model: inherit], {n_db} retry_batch_delta [Model: flash])."
            )
        else:
            b_idx = _pack_retry_batches(failed_lean_items, retry_dir, "retry_batch", MAX_AUTHOR_RETRY_BYTES)
            print(
                f"AUTHOR CHECK FAILED: {len(failed_lean_items)} maamar(im) require retry -> {retry_dir} ({b_idx} batch(es))."
            )
        return _finalize_stage_red_flags(
            "author",
            run_dir,
            issues=issues,
            total_items=len(pkts),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    print(f"AUTHOR CHECK PASSED: All {len(pkts)} maamar(im) complete with zero blank, missing, or hallucinated fields.")
    return _finalize_stage_red_flags(
        "author",
        run_dir,
        issues=issues,
        total_items=len(pkts),
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_blind_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    key_doc = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))
    internal_mapping: dict[str, dict[str, Any]] = key_doc["internal_mapping"]

    # Map bid -> original blind item + sm_he from blind_batches/*.json for targeted retry generation
    orig_by_bid: dict[str, tuple[str, dict[str, Any]]] = {}
    for bf in sorted((run_dir / "blind_batches").glob("blind_*.json")):
        for env in json.loads(bf.read_text(encoding="utf-8")):
            sm_he = env["sm_he"]
            for it in env["items"]:
                orig_by_bid[it["bid"]] = (sm_he, it)

    v_dir = run_dir / "blind_verdicts"
    verdicts_by_bid = load_verdicts_map(v_dir, pattern="verdicts_*.json") if v_dir.exists() else {}

    retry_envelopes: dict[str, list[dict[str, Any]]] = {}
    issues: list[dict[str, Any]] = []
    missing_unmapped = 0
    accepted_real_cnt = 0
    rejected_real_cnt = 0

    for bid, meta in internal_mapping.items():
        v = verdicts_by_bid.get(bid)
        reasons: list[str] = []
        parsed_v: OptionCBlindVerdict | None = None
        if not v:
            reasons.append("missing_blind_verdict")
        else:
            cclass = meta["connection_class"]
            cls_tag = "cit" if cclass == "citation" else ("par" if cclass == "parallel_footnote" else "theme")
            parsed_v, parse_err = try_parse_verdict({"bid": bid, "cls": cls_tag, **v}, OptionCBlindVerdict)
            if parsed_v is None:
                reasons.append(f"invalid_blind_schema:{parse_err}")
                verd_diag, sc_src, sc_tgt = extract_raw_verdict_fields(v)
                if len(sc_src) < 8 or len(sc_tgt) < 8:
                    reasons.append("blank_or_too_short_independent_claims")
                if cclass == "citation" and verd_diag not in (
                    "accepted",
                    "accepted_with_girsa_note",
                    "marked_unconfirmed",
                    "rejected",
                ):
                    reasons.append(f"invalid_citation_verdict:{verd_diag}")
                elif cclass == "parallel_footnote" and verd_diag not in ("accepted", "rejected"):
                    reasons.append(f"invalid_parallel_verdict:{verd_diag}")
            else:
                if len(parsed_v.src_claim_he) < 8 or len(parsed_v.tgt_claim_he) < 8:
                    reasons.append("blank_or_too_short_independent_claims")

        if reasons:
            issues.append(
                {
                    "stage": "blind",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_blind_verdict",
                    "target_id": f"{bid} ({meta['object_id']})",
                    "detail": ", ".join(reasons),
                }
            )
            if bid in orig_by_bid:
                sm_he, it_obj = orig_by_bid[bid]
                retry_envelopes.setdefault(sm_he, []).append(it_obj)
            else:
                missing_unmapped += 1
        elif not meta.get("is_canary") and parsed_v is not None:
            if parsed_v.verdict == "rejected":
                rejected_real_cnt += 1
            else:
                accepted_real_cnt += 1

    if issues:
        append_issues(issues)
        write_summary_markdown()

    retry_dir = run_dir / "retry_blind_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()

    if retry_envelopes or missing_unmapped > 0:
        envs = [{"sm_he": k, "items": val} for k, val in retry_envelopes.items()]
        c_idx = (
            _pack_retry_batches(envs, retry_dir, "retry_blind", MAX_BLIND_RETRY_BYTES, clean_dir=False) if envs else 0
        )
        total_missing = sum(len(x["items"]) for x in envs) + missing_unmapped
        print(f"BLIND CHECK FAILED: {total_missing} blind item(s) missing/invalid -> {retry_dir} ({c_idx} chunk(s)).")
        return _finalize_stage_red_flags(
            "blind",
            run_dir,
            issues=issues,
            total_items=len(internal_mapping),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    canary_tot = sum(1 for meta in internal_mapping.values() if meta.get("is_canary"))
    real_tot = len(internal_mapping) - canary_tot
    canary_fa = sum(
        1
        for bid, meta in internal_mapping.items()
        if meta.get("is_canary")
        and parse_verdict(
            {
                "bid": bid,
                "cls": (
                    "cit"
                    if meta["connection_class"] == "citation"
                    else ("par" if meta["connection_class"] == "parallel_footnote" else "theme")
                ),
                **verdicts_by_bid[bid],
            },
            OptionCBlindVerdict,
        ).is_canary_false_accept
    )
    try:
        enforce_canary_gate(
            canary_tot,
            canary_fa,
            max_rate=0.03,
            min_decoys=(1 if real_tot > 0 else 0),
            stage="blind",
        )
    except GateError as exc:
        print(f"BLIND GATE FAILED: {exc}")
        return _finalize_stage_red_flags(
            "blind",
            run_dir,
            issues=issues,
            total_items=len(internal_mapping),
            accepted_count=accepted_real_cnt,
            rejected_count=rejected_real_cnt,
            canary_false_accepts=canary_fa,
            canary_total=canary_tot,
            ack_red_flags=ack_red_flags,
            base_rc=3,
        )

    print(
        f"BLIND CHECK PASSED: All {len(internal_mapping)} blind verdict(s) present and well-formed (Canary FA: {canary_fa}/{canary_tot})."
    )
    return _finalize_stage_red_flags(
        "blind",
        run_dir,
        issues=issues,
        total_items=len(internal_mapping),
        accepted_count=accepted_real_cnt,
        rejected_count=rejected_real_cnt,
        canary_false_accepts=canary_fa,
        canary_total=canary_tot,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_vague_author_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    shortlist_path = run_dir / "vague_candidates_shortlist.json"
    if not shortlist_path.exists():
        print(
            f"VAGUE-AUTHOR CHECK FAILED: Missing {shortlist_path} (run fetch_vague_sefaria_candidates.py --run-dir {run_dir} first)."
        )
        return 2
    shortlist_doc = json.loads(shortlist_path.read_text(encoding="utf-8"))
    items = shortlist_doc.get("items", [])
    retry_dir = run_dir / "retry_vague_author_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not items:
        print("VAGUE-AUTHOR CHECK PASSED: 0 unresolved vague-attribution items to author.")
        return 0

    authored_dir = run_dir / "vague_authored"
    authored: dict[str, dict[str, Any]] = {}

    def _ingest_vauth_row(r: dict[str, Any]) -> None:
        if r.get("vague_id"):
            authored[r["vague_id"]] = r
            for mvid in r.get("member_vague_ids") or []:
                if mvid:
                    authored[str(mvid)] = {**r, "vague_id": str(mvid)}

    if authored_dir.exists():
        cons_p = authored_dir / "vauthored_consolidated.json"
        if cons_p.exists():
            for r in json.loads(cons_p.read_text(encoding="utf-8")):
                _ingest_vauth_row(r)
        non_retry = [
            f
            for f in sorted(authored_dir.glob("vauthored_*.json"))
            if f.name != "vauthored_consolidated.json" and not f.name.startswith("vauthored_retry_")
        ]
        retry_files = sorted(authored_dir.glob("vauthored_retry_*.json"))
        for af in non_retry + retry_files:
            try:
                for r in json.loads(af.read_text(encoding="utf-8")):
                    _ingest_vauth_row(r)
            except Exception as e:
                print(f"Malformed JSON in {af}: {e}")

    db_path = ROOT / "local_db" / "sefaria.sqlite"
    if not db_path.exists():
        print(f"VAGUE-AUTHOR CHECK FAILED: Missing {db_path}")
        return 2

    ext_table_cache: dict[int, bool] = {}

    def _ref_in_sqlite(conn_obj: Any, sref_val: str) -> bool:
        if conn_obj.execute("SELECT 1 FROM segments WHERE sefaria_ref = ? LIMIT 1", (sref_val,)).fetchone() is not None:
            return True
        cid = id(conn_obj)
        has_ext = ext_table_cache.get(cid)
        if has_ext is None:
            has_ext = (
                conn_obj.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'"
                ).fetchone()
                is not None
            )
            ext_table_cache[cid] = has_ext
        if has_ext:
            return (
                conn_obj.execute("SELECT 1 FROM external_segments WHERE ext_ref = ? LIMIT 1", (sref_val,)).fetchone()
                is not None
            )
        return False

    valid_rels = {"originator", "independent", "echoes_earlier", "same_lineage"}
    failed_items: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    with open_sqlite(db_path, readonly=True) as conn:
        for it in items:
            vid = it["vague_id"]
            dec = authored.get(vid)
            reasons: list[str] = []
            if not dec:
                reasons.append("missing_vague_id")
            else:
                res = dec.get("resolution")
                if res not in ("sefaria_match", "external_print", "unresolved"):
                    reasons.append(f"invalid_resolution:{res}")
                elif res == "sefaria_match":
                    sel = (dec.get("selected_sefaria_ref") or "").strip()
                    note = (dec.get("attribution_note_he") or "").strip()
                    if not sel:
                        reasons.append("missing_selected_sefaria_ref")
                    elif not _ref_in_sqlite(conn, sel):
                        reasons.append(f"selected_ref_not_in_sqlite:{sel}")
                    if len(note) < 8:
                        reasons.append("blank_or_short_attribution_note")
                    for wi, aw in enumerate(dec.get("additional_witnesses") or [], 1):
                        wref = str((aw or {}).get("sefaria_ref") or "").strip()
                        rel = str((aw or {}).get("relation_to_primary") or "").strip()
                        wnote = str((aw or {}).get("note_he") or "").strip()
                        if not wref or not _ref_in_sqlite(conn, wref):
                            reasons.append(f"witness_{wi}_not_in_sqlite:{wref}")
                        if rel not in valid_rels:
                            reasons.append(f"witness_{wi}_invalid_relation:{rel}")
                        if len(wnote) < 6:
                            reasons.append(f"witness_{wi}_blank_note")
                elif res == "external_print":
                    ext_t = (dec.get("external_title_he") or "").strip()
                    note = (dec.get("attribution_note_he") or "").strip()
                    if len(ext_t) < 3:
                        reasons.append("blank_external_title_he")
                    if len(note) < 8:
                        reasons.append("blank_or_short_attribution_note")

            if reasons:
                issues.append(
                    {
                        "stage": "vague-author",
                        "severity": "retry_required",
                        "issue_type": "missing_or_invalid_vague_author",
                        "target_id": vid,
                        "detail": ", ".join(reasons),
                    }
                )
                cands_trim = [
                    {
                        "sefaria_ref": c["sefaria_ref"],
                        "he_ref": NIKUD_ALL_RE.sub("", c.get("he_ref") or ""),
                        "centered_excerpt_he": trim_word_boundary(
                            NIKUD_ALL_RE.sub("", c.get("centered_excerpt_he") or ""), 340
                        ),
                    }
                    for c in it.get("candidates", [])[:5]
                ]
                failed_items.append(
                    {
                        "vague_id": vid,
                        "maamar_id": it["maamar_id"],
                        "seg_index": it["seg_index"],
                        "retry_reasons": reasons,
                        "cue": NIKUD_ALL_RE.sub("", it.get("cue") or ""),
                        "cue_family": it.get("cue_family") or "",
                        "source_anchor_he": NIKUD_ALL_RE.sub(
                            "", (it.get("source_anchor") or {}).get("exact_text") or ""
                        ),
                        "context_he": trim_word_boundary(NIKUD_ALL_RE.sub("", it.get("context_he") or ""), 220),
                        "candidates": cands_trim,
                    }
                )

    if issues:
        append_issues(issues)
        write_summary_markdown()

    if failed_items:
        retry_dir.mkdir(parents=True, exist_ok=True)
        cur: list[dict[str, Any]] = []
        b_idx = 0
        for fit in failed_items:
            if cur and len(json.dumps(cur + [fit], ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 32_000:
                b_idx += 1
                atomic_write_json(retry_dir / f"retry_vbatch_{b_idx:02d}.json", cur, indent=None)
                cur = [fit]
            else:
                cur.append(fit)
        if cur:
            b_idx += 1
            atomic_write_json(retry_dir / f"retry_vbatch_{b_idx:02d}.json", cur, indent=None)
        print(f"VAGUE-AUTHOR CHECK FAILED: {len(failed_items)} item(s) need retry -> {retry_dir} ({b_idx} batch(es)).")
        return _finalize_stage_red_flags(
            "vague-author",
            run_dir,
            issues=issues,
            total_items=len(items),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    print(f"VAGUE-AUTHOR CHECK PASSED: All {len(items)} vague-attribution item(s) authored and SQLite-grounded.")
    return _finalize_stage_red_flags(
        "vague-author",
        run_dir,
        issues=issues,
        total_items=len(items),
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_vague_blind_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    key_path = run_dir / "vague_blind_key.json"
    if not key_path.exists():
        print(
            f"VAGUE-BLIND CHECK FAILED: Missing {key_path} (run select_and_prepare_vague_blind.py --build-blind-batches --run-dir {run_dir} first)."
        )
        return 2
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    blind_meta: dict[str, dict[str, Any]] = key_doc.get("blind_items_meta", {})

    retry_dir = run_dir / "retry_vague_blind_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not blind_meta:
        print("VAGUE-BLIND CHECK PASSED: 0 vague blind item(s) to verify.")
        return 0

    orig_by_bid: dict[str, dict[str, Any]] = {}
    for bf in sorted((run_dir / "vague_blind_batches").glob("blind_*.json")):
        for item in json.loads(bf.read_text(encoding="utf-8")):
            if item.get("blind_id"):
                orig_by_bid[item["blind_id"]] = item

    v_dir = run_dir / "vague_blind_verdicts"
    verdicts_by_bid = load_verdicts_map(v_dir, pattern="verdicts_*.json")

    failed_items: list[dict[str, Any]] = []
    missing_unmapped = 0
    issues: list[dict[str, Any]] = []
    accepted_real_cnt = 0
    rejected_real_cnt = 0
    for bid, meta in sorted(blind_meta.items()):
        v = verdicts_by_bid.get(bid)
        reasons: list[str] = []
        parsed_v: BlindCitationVerdict | None = None
        if not v:
            reasons.append("missing_vague_blind_verdict")
        else:
            parsed_v, parse_err = try_parse_verdict({"blind_id": bid, **v}, BlindCitationVerdict)
            if parsed_v is None:
                reasons.append(f"invalid_verdict_schema:{parse_err}")
            elif len(parsed_v.src_claim_he) < 8 or len(parsed_v.tgt_claim_he) < 8:
                reasons.append("blank_or_short_independent_claims")

        if reasons:
            issues.append(
                {
                    "stage": "vague-blind",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_vague_blind",
                    "target_id": f"{bid} ({meta['vague_id']})",
                    "detail": ", ".join(reasons),
                }
            )
            if bid in orig_by_bid:
                failed_items.append(orig_by_bid[bid])
            else:
                missing_unmapped += 1
        elif not meta.get("is_canary") and parsed_v is not None:
            if not parsed_v.is_canary_false_accept:
                rejected_real_cnt += 1
            else:
                accepted_real_cnt += 1

    if issues:
        append_issues(issues)
        write_summary_markdown()

    if failed_items or missing_unmapped > 0:
        b_idx = (
            _pack_retry_batches(failed_items, retry_dir, "retry_vblind", 35_000, clean_dir=False) if failed_items else 0
        )
        total_fail = len(failed_items) + missing_unmapped
        print(f"VAGUE-BLIND CHECK FAILED: {total_fail} verdict(s) missing/invalid -> {retry_dir} ({b_idx} batch(es)).")
        return _finalize_stage_red_flags(
            "vague-blind",
            run_dir,
            issues=issues,
            total_items=len(blind_meta),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    canary_tot = sum(1 for meta in blind_meta.values() if meta.get("is_canary"))
    real_tot = len(blind_meta) - canary_tot
    canary_fa = sum(
        1
        for bid, meta in blind_meta.items()
        if meta.get("is_canary")
        and parse_verdict({"blind_id": bid, **verdicts_by_bid[bid]}, BlindCitationVerdict).is_canary_false_accept
    )
    try:
        enforce_canary_gate(
            canary_tot,
            canary_fa,
            max_rate=0.0,
            min_decoys=(1 if real_tot > 0 else 0),
            stage="vague_blind",
        )
    except GateError as exc:
        print(f"VAGUE-BLIND GATE FAILED: {exc}")
        return _finalize_stage_red_flags(
            "vague-blind",
            run_dir,
            issues=issues,
            total_items=len(blind_meta),
            accepted_count=accepted_real_cnt,
            rejected_count=rejected_real_cnt,
            canary_false_accepts=canary_fa,
            canary_total=canary_tot,
            ack_red_flags=ack_red_flags,
            base_rc=3,
        )

    print(
        f"VAGUE-BLIND CHECK PASSED: All {len(blind_meta)} vague blind verdict(s) present and well-formed (Canary FA: {canary_fa}/{canary_tot})."
    )
    return _finalize_stage_red_flags(
        "vague-blind",
        run_dir,
        issues=issues,
        total_items=len(blind_meta),
        accepted_count=accepted_real_cnt,
        rejected_count=rejected_real_cnt,
        canary_false_accepts=canary_fa,
        canary_total=canary_tot,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_selfref_author_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    """Validate all Step 6E self-ref author selections (`selfref_authored/srauthored_*.json`)."""
    in_dir = run_dir / "selfref_author_batches"
    if not in_dir.is_dir():
        print(
            f"SELFREF-AUTHOR CHECK FAILED: Missing {in_dir} "
            f"(run temporal_selfref_resolver.py --prepare-author-batches --run-dir {run_dir} first)."
        )
        return 2
    batch_files = sorted(in_dir.glob("srabatch_*.json"))
    in_items: list[dict[str, Any]] = []
    for bf in batch_files:
        in_items.extend(x for x in json.loads(bf.read_text(encoding="utf-8")) if isinstance(x, dict))

    retry_dir = run_dir / "retry_selfref_author_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not in_items:
        print("SELFREF-AUTHOR CHECK PASSED: 0 self-ref items to select.")
        return 0

    authored_dir = run_dir / "selfref_authored"
    authored: dict[str, dict[str, Any]] = {}
    if authored_dir.exists():
        non_retry = [
            f for f in sorted(authored_dir.glob("srauthored_*.json")) if not f.name.startswith("srauthored_retry_")
        ]
        retry_f = sorted(authored_dir.glob("srauthored_retry_*.json"))
        for af in non_retry + retry_f:
            try:
                raw = json.loads(af.read_text(encoding="utf-8"))
                rows = raw if isinstance(raw, list) else raw.get("selections", [])
                for row in rows:
                    if isinstance(row, dict) and row.get("sref_id"):
                        authored[str(row["sref_id"])] = row
            except Exception as exc:
                print(f"Malformed JSON in {af}: {exc}")

    failed_items: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for it in in_items:
        sid = str(it["sref_id"])
        dec = authored.get(sid)
        reasons: list[str] = []
        if dec is None:
            reasons.append("missing_sref_id")
        else:
            _, v_errs, _ = vb.validate_selfref_author([it], [dec])
            reasons.extend(v_errs)
        if reasons:
            issues.append(
                {
                    "stage": "selfref-author",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_selfref_author",
                    "target_id": sid,
                    "detail": "; ".join(reasons),
                }
            )
            copy_it = dict(it)
            copy_it["retry_reasons"] = reasons
            failed_items.append(copy_it)

    if issues:
        append_issues(issues)
        write_summary_markdown()

    if failed_items:
        n_rb = _pack_retry_batches(failed_items, retry_dir, "retry_srabatch", MAX_AUTHOR_RETRY_BYTES)
        print(f"SELFREF-AUTHOR CHECK FAILED: {len(failed_items)} item(s) need retry -> {retry_dir} ({n_rb} batch(es)).")
        return _finalize_stage_red_flags(
            "selfref-author",
            run_dir,
            issues=issues,
            total_items=len(in_items),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    print(f"SELFREF-AUTHOR CHECK PASSED: All {len(in_items)} self-ref selection(s) valid.")
    return _finalize_stage_red_flags(
        "selfref-author",
        run_dir,
        issues=issues,
        total_items=len(in_items),
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_selfref_blind_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    """Validate Step 6E blind self-ref verdicts (`selfref_blind_verdicts/srbverdict_*.json`) and Canary < 3%."""
    key_path = run_dir / "selfref_blind_key.json"
    if not key_path.exists():
        print(
            f"SELFREF-BLIND CHECK FAILED: Missing {key_path} "
            f"(run temporal_selfref_resolver.py --prepare-blind --run-dir {run_dir} first)."
        )
        return 2
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    blind_meta: dict[str, dict[str, Any]] = key_doc.get("blind_items_meta", {})

    retry_dir = run_dir / "retry_selfref_blind_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not blind_meta:
        print("SELFREF-BLIND CHECK PASSED: 0 self-ref blind item(s) to verify.")
        return 0

    orig_by_bid: dict[str, dict[str, Any]] = {}
    for bf in sorted((run_dir / "selfref_blind_batches").glob("srbbatch_*.json")):
        for item in json.loads(bf.read_text(encoding="utf-8")):
            if isinstance(item, dict) and item.get("blind_id"):
                orig_by_bid[str(item["blind_id"])] = item

    v_dir = run_dir / "selfref_blind_verdicts"
    verdicts_by_bid = load_verdicts_map(v_dir, pattern="srbverdict_*.json")

    failed_items: list[dict[str, Any]] = []
    missing_unmapped = 0
    issues: list[dict[str, Any]] = []
    accepted_real_cnt = 0
    rejected_real_cnt = 0
    for bid, meta in sorted(blind_meta.items()):
        v = verdicts_by_bid.get(bid)
        reasons: list[str] = []
        parsed_v: SelfRefBlindVerdict | None = None
        if not v:
            reasons.append("missing_selfref_blind_verdict")
        else:
            parsed_v, parse_err = try_parse_verdict({"blind_id": bid, **v}, SelfRefBlindVerdict)
            if parsed_v is None:
                reasons.append(f"invalid_verdict_schema:{parse_err}")
            elif bid in orig_by_bid:
                _, v_errs, _ = vb.validate_selfref_blind([orig_by_bid[bid]], [v])
                reasons.extend(v_errs)

        if reasons:
            issues.append(
                {
                    "stage": "selfref-blind",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_selfref_blind",
                    "target_id": f"{bid} ({meta.get('sref_id', '')})",
                    "detail": "; ".join(reasons),
                }
            )
            if bid in orig_by_bid:
                failed_items.append(orig_by_bid[bid])
            else:
                missing_unmapped += 1
        elif not meta.get("is_canary") and parsed_v is not None:
            if parsed_v.is_accepted:
                accepted_real_cnt += 1
            else:
                rejected_real_cnt += 1

    if issues:
        append_issues(issues)
        write_summary_markdown()

    if failed_items or missing_unmapped > 0:
        n_rb = _pack_retry_batches(failed_items, retry_dir, "retry_srbbatch", MAX_BLIND_RETRY_BYTES, clean_dir=False)
        total_fail = len(failed_items) + missing_unmapped
        print(f"SELFREF-BLIND CHECK FAILED: {total_fail} verdict(s) missing/invalid -> {retry_dir} ({n_rb} batch(es)).")
        return _finalize_stage_red_flags(
            "selfref-blind",
            run_dir,
            issues=issues,
            total_items=len(blind_meta),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    canary_tot = sum(1 for meta in blind_meta.values() if meta.get("is_canary"))
    real_tot = len(blind_meta) - canary_tot
    canary_fa = sum(
        1
        for bid, meta in blind_meta.items()
        if meta.get("is_canary")
        and parse_verdict({"blind_id": bid, **verdicts_by_bid[bid]}, SelfRefBlindVerdict).is_canary_false_accept
    )
    try:
        enforce_canary_gate(
            canary_tot,
            canary_fa,
            max_rate=0.03,
            min_decoys=(1 if real_tot > 0 else 0),
            stage="selfref_blind",
        )
    except GateError as exc:
        print(f"SELFREF-BLIND GATE FAILED: {exc}")
        return _finalize_stage_red_flags(
            "selfref-blind",
            run_dir,
            issues=issues,
            total_items=len(blind_meta),
            accepted_count=accepted_real_cnt,
            rejected_count=rejected_real_cnt,
            canary_false_accepts=canary_fa,
            canary_total=canary_tot,
            ack_red_flags=ack_red_flags,
            base_rc=3,
        )

    print(
        f"SELFREF-BLIND CHECK PASSED: All {len(blind_meta)} self-ref blind verdict(s) valid "
        f"(Canary FA: {canary_fa}/{canary_tot})."
    )
    return _finalize_stage_red_flags(
        "selfref-blind",
        run_dir,
        issues=issues,
        total_items=len(blind_meta),
        accepted_count=accepted_real_cnt,
        rejected_count=rejected_real_cnt,
        canary_false_accepts=canary_fa,
        canary_total=canary_tot,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def scan_post_merge(
    run_dir: Path | None = None,
    ack_red_flags: bool = False,
) -> int:
    """
    Scans assembled `data/` shards and `data/audits/audits.json` to populate
    `local_db/logs/pipeline_issues.jsonl` and `INVESTIGATION_SUMMARY.md` with
    scholarly follow-up items (unmatched cues, circle-marked refs, rejected Sefaria
    auto-links, girsa variants, and low-nikud segments).
    """
    issues: list[dict[str, Any]] = []
    placeholder_errors: list[str] = []
    gloss_errors: list[str] = []
    untracked_unavail_errors: list[str] = []

    unres_path = DATA_DIR / "unresolved_sources.json"
    unres_by_id: dict[str, dict[str, Any]] = {}
    if unres_path.exists():
        unres_doc = json.loads(unres_path.read_text(encoding="utf-8"))
        if not isinstance(unres_doc, dict) or not isinstance(unres_doc.get("entries"), list):
            raise ValueError(f"Malformed {unres_path}: expected JSON object with 'entries' list")
        unres_by_id = {
            e["unresolved_id"]: e for e in unres_doc["entries"] if isinstance(e, dict) and e.get("unresolved_id")
        }

    run_mids: set[str] | None = None
    run_secs: set[str] | None = None
    if run_dir:
        det_p = run_dir / "deterministic_packets.json"
        plan_p = run_dir / "range_plan.json"
        if det_p.exists():
            run_mids = {p["maamar_id"] for p in json.loads(det_p.read_text(encoding="utf-8")) if p.get("maamar_id")}
        elif plan_p.exists():
            run_secs = {
                t["section_id"].lower()
                for t in json.loads(plan_p.read_text(encoding="utf-8")).get("targets", [])
                if t.get("section_id")
            }
    uncovered_vague_in_run: list[str] = []

    audits = load_audits_doc(DATA_DIR / "audits", root=ROOT).get("audits", [])
    audits_by_id: dict[str, dict[str, Any]] = {
        str(a.get("audit_id") or ""): a for a in audits if isinstance(a, dict) and a.get("audit_id")
    }
    if audits:
        for a in audits:
            aid = a["audit_id"]
            c_cls = a["connection_class"]
            verdict = a["verdict"]
            ev = a.get("blind_agent_evaluation") or {}
            bi = a.get("blind_inputs") or {}

            if c_cls == "citation" and verdict == "rejected":
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "investigate",
                        "issue_type": "rejected_sefaria_autolink",
                        "target_id": f"{bi.get('shem_mishmuel_ref')} -> {bi.get('candidate_sefaria_ref')}",
                        "dedup_key": f"rejected_autolink:{aid}",
                        "detail": f"Rejected upstream link ({aid}): {ev.get('notes') or ev.get('independent_target_claim_he', '')}",
                    }
                )
            elif c_cls == "citation" and verdict == "accepted_with_girsa_note":
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "info",
                        "issue_type": "girsa_variant_detected",
                        "target_id": f"{bi.get('shem_mishmuel_ref')} -> {bi.get('candidate_sefaria_ref')}",
                        "dedup_key": f"girsa_variant:{aid}",
                        "detail": ev.get("notes", "Girsa variant noted."),
                    }
                )

    run_docs: list[dict[str, Any]] = []
    sec_by_mid: dict[str, str] = {}
    scoped_cit_refs: set[str] = set()
    motif_sigs: dict[str, set[tuple[str, tuple[str, ...]]]] = {}
    vague_cue_re = _get_vague_cue_re(run_dir)
    for sp in sorted((DATA_DIR / "maamarim").rglob("*.json")):
        doc = fast_loads(sp.read_bytes())
        mid = doc["maamar_id"]
        sec_by_mid[mid] = str(doc.get("section_id") or "")
        if (run_mids is not None and mid in run_mids) or (
            run_secs is not None and str(doc.get("section_id") or "").lower() in run_secs
        ):
            run_docs.append(doc)
            oa_ref = str(((doc.get("mavo") or {}).get("opening_anchor") or {}).get("sefaria_ref") or "").strip()
            if oa_ref:
                scoped_cit_refs.add(oa_ref)
            for sc_item in doc.get("citations") or []:
                sr_item = str(sc_item.get("sefaria_ref") or "").strip()
                if sr_item:
                    scoped_cit_refs.add(sr_item)
        cit_segs = {c["seg_index"] for c in doc["citations"]}

        oa = doc["mavo"]["opening_anchor"]
        oa_err = hrr.validate_display_ref_completeness(oa["sefaria_ref"], oa["display_ref_he"])
        if oa_err:
            issues.append(
                {
                    "stage": "post-merge",
                    "severity": "investigate",
                    "issue_type": "invalid_or_incomplete_display_ref",
                    "target_id": f"{mid}:opening_anchor ({oa['sefaria_ref']})",
                    "dedup_key": f"bad_disp_ref:{mid}:oa",
                    "detail": oa_err,
                }
            )

        for c in doc["citations"]:
            cid = c["citation_id"]
            cmid = str(c.get("motif_id") or "").strip()
            if cmid:
                motif_sigs.setdefault(cmid, set()).add(
                    (
                        str(c.get("sefaria_ref") or ""),
                        tuple(sorted(str(w.get("sefaria_ref") or "") for w in (c.get("collective_witnesses") or []))),
                    )
                )
            if uss.is_placeholder_excerpt(c.get("canonical_excerpt_he")):
                placeholder_errors.append(f"{mid}:{cid} has forbidden placeholder canonical_excerpt_he")
            if uss.is_forbidden_url(c.get("sefaria_url")):
                placeholder_errors.append(f"{mid}:{cid} has forbidden generic URL {c.get('sefaria_url')!r}")
            c_err = hrr.validate_display_ref_completeness(c["sefaria_ref"], c["display_ref_he"])
            if c_err:
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "investigate",
                        "issue_type": "invalid_or_incomplete_display_ref",
                        "target_id": f"{mid}:{cid} ({c['sefaria_ref']})",
                        "dedup_key": f"bad_disp_ref:{cid}",
                        "detail": c_err,
                    }
                )
            if c["verification"]["status"] == "unconfirmed_marked_circle" or c.get("source_text_available") is False:
                uid = c.get("unresolved_source_id") or f"unres-{cid}"
                if not unres_path.exists() or uid not in unres_by_id:
                    untracked_unavail_errors.append(
                        f"{mid}:{cid} missing entry '{uid}' in data/unresolved_sources.json"
                    )
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "investigate",
                        "issue_type": "external_or_unconfirmed_source",
                        "target_id": f"{mid}:seg{c['seg_index']} ({c['display_ref_he']})",
                        "dedup_key": f"unconfirmed_circle:{cid}",
                        "detail": f"Unavailable primary source ({uid}): '{c['source_anchor']['exact_text']}' ({c['display_ref_he']}).",
                    }
                )

        for p in doc["parallels"]:
            p_err = hrr.validate_display_ref_completeness(p["sefaria_ref"], p["display_ref_he"])
            if p_err:
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "investigate",
                        "issue_type": "invalid_or_incomplete_display_ref",
                        "target_id": f"{mid}:{p['parallel_id']} ({p['sefaria_ref']})",
                        "dedup_key": f"bad_disp_ref:{p['parallel_id']}",
                        "detail": p_err,
                    }
                )

        for gs_i, gl_i, ph, gl_reasons in gf.check_maamar_glosses(doc["segments"]):
            gloss_errors.append(f"{mid}:seg{gs_i}.gloss[{gl_i}] ({', '.join(gl_reasons)}): {ph!r}")

        for seg in doc["segments"]:
            s_i = seg["seg_index"]
            raw = seg["source_raw"]
            if "biur_he" in seg or "elucidation_woven_he" in seg:
                placeholder_errors.append(f"{mid}:seg{s_i} contains forbidden legacy biur_he/elucidation_woven_he")
            is_hdr = seg.get("discourse_role") == "year_header" and len(raw.strip()) < 45
            if not is_hdr and not _is_valid_unpointed_he(seg.get("step_he"), 4, 140):
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "investigate",
                        "issue_type": "missing_or_invalid_step_he",
                        "target_id": f"{mid}:seg{s_i}",
                        "dedup_key": f"missing_step:{mid}:{s_i}",
                        "detail": f"Invalid or missing marginal step_he on segment {s_i}.",
                    }
                )
            issues.extend(
                {
                    "stage": "post-merge",
                    "severity": "investigate",
                    "issue_type": "missing_or_invalid_step_he",
                    "target_id": f"{mid}:seg{s_i}:sub{sb.get('sub_index')}",
                    "dedup_key": f"missing_sub_step:{mid}:{s_i}:{sb.get('sub_index')}",
                    "detail": "Sub-segment missing valid step_he or retains forbidden biur_he.",
                }
                for sb in (seg.get("editorial") or {}).get("sub_segments", [])
                if "biur_he" in sb or not _is_valid_unpointed_he(sb.get("step_he"), 4, 140)
            )
            m_cue = EXPLICIT_CUE_RE.search(raw)
            if m_cue and s_i not in cit_segs:
                snippet = raw[max(0, m_cue.start() - 15) : min(len(raw), m_cue.end() + 55)]
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "investigate",
                        "issue_type": "unmatched_citation_cue",
                        "target_id": f"{mid}:seg{s_i}",
                        "dedup_key": f"unmatched_cue:{mid}:{s_i}",
                        "detail": f"Explicit cue '{m_cue.group(0)}' without linked Sefaria citation: \"{snippet}\"",
                    }
                )

            seg_resolved_vague = [c for c in doc["citations"] if c["seg_index"] == s_i and c.get("attribution_note_he")]
            for mv in vague_cue_re.finditer(raw):
                vs, ve = mv.start(), mv.end()
                covered = any(
                    c["source_anchor"]["char_start"] <= vs and ve <= c["source_anchor"]["char_end"]
                    for c in seg_resolved_vague
                )
                if not covered:
                    if (run_mids is not None and mid in run_mids) or (
                        run_secs is not None and doc["section_id"].lower() in run_secs
                    ):
                        uncovered_vague_in_run.append(f"{mid}:seg{s_i}@{vs}")
                    snippet = raw[max(0, vs - 15) : min(len(raw), ve + 55)]
                    issues.append(
                        {
                            "stage": "post-merge",
                            "severity": "investigate",
                            "issue_type": "unresolved_vague_cue",
                            "target_id": f"{mid}:seg{s_i}@{vs}",
                            "dedup_key": f"unresolved_vague:{mid}:{s_i}:{vs}",
                            "detail": f"Vague cue '{mv.group(0)}' pending Sefaria resolution: \"{snippet}\"",
                        }
                    )

            voc, tot, ratio = nikud_word_ratio(seg["source_nikud"])
            if tot >= 12 and ratio < 0.95:
                issues.append(
                    {
                        "stage": "post-merge",
                        "severity": "investigate",
                        "issue_type": "low_nikud_segment",
                        "target_id": f"{mid}:seg{s_i}",
                        "dedup_key": f"low_nikud:{mid}:{s_i}",
                        "detail": f"Only {voc}/{tot} ({ratio:.0%}) vocalizable Hebrew words carry nikud.",
                    }
                )

            rt_spans = {(rt["char_start"], rt["char_end"]) for rt in seg.get("rashei_tevos", [])}
            for m_rt in rtr.GERSHAYIM_RE.finditer(raw):
                rs, re_pos = m_rt.start(), m_rt.end()
                ntok = rtr.normalize_tok(m_rt.group(0))
                exempt, _ = rtr.is_exempt_gershayim_token(raw, rs, re_pos, ntok)
                if not exempt and (rs, re_pos) not in rt_spans:
                    issues.append(
                        {
                            "stage": "post-merge",
                            "severity": "investigate",
                            "issue_type": "unexpanded_rashei_tevos",
                            "target_id": f"{mid}:seg{s_i}@{rs}",
                            "dedup_key": f"unexpanded_rt:{mid}:{s_i}:{rs}",
                            "detail": f"Non-exempt gershayim acronym '{m_rt.group(0)}' missing from rashei_tevos[].",
                        }
                    )

    sources_file = DATA_DIR / "indexes" / "sources.json"
    is_run_scoped = run_mids is not None or run_secs is not None
    if sources_file.exists():
        sources_doc = json.loads(sources_file.read_text(encoding="utf-8"))
        for corp in sources_doc.get("corpora", []):
            for bk in corp.get("books", []):
                loci_list = bk.get("loci", [])
                in_scope_book = (not is_run_scoped) or any(
                    str(loc.get("sefaria_ref") or "").strip() in scoped_cit_refs for loc in loci_list
                )
                if in_scope_book and (
                    hrr.ASCII_ALPHA_RE.search(bk["title_he"]) or hrr.DOUBLE_SPACE_RE.search(bk["title_he"])
                ):
                    issues.append(
                        {
                            "stage": "post-merge",
                            "severity": "investigate",
                            "issue_type": "invalid_or_incomplete_display_ref",
                            "target_id": f"sources.json:{bk['book_slug']}",
                            "dedup_key": f"bad_disp_ref:book:{corp['corpus_id']}:{bk['book_slug']}",
                            "detail": f"Invalid book title_he '{bk['title_he']}'",
                        }
                    )
                for loc in loci_list:
                    if is_run_scoped and str(loc.get("sefaria_ref") or "").strip() not in scoped_cit_refs:
                        continue
                    l_err = hrr.validate_display_ref_completeness(loc["sefaria_ref"], loc["display_ref_he"])
                    if l_err:
                        issues.append(
                            {
                                "stage": "post-merge",
                                "severity": "investigate",
                                "issue_type": "invalid_or_incomplete_display_ref",
                                "target_id": f"sources.json:{loc['sefaria_ref']}",
                                "dedup_key": f"bad_disp_ref:loc:{loc['sefaria_ref']}",
                                "detail": l_err,
                            }
                        )

    cache_dir = ROOT / "local_db" / "nakdan_ktivmale_cache"
    nakdan_raw_dir = ROOT / "local_db" / "sefaria_raw" / "nakdan"
    all_mids = sorted(sp.stem for sp in (DATA_DIR / "maamarim").rglob("*.json"))

    def _has_nakdan_cache(mid_val: str) -> bool:
        if (cache_dir / f"{mid_val}.json").exists():
            return True
        sec_id = sec_by_mid.get(mid_val, "")
        if sec_id and nakdan_raw_dir.exists():
            s_slug = safe_slug(sec_id)
            alt_slug = re.sub(r"[^a-z0-9]+", "_", sec_id.lower()).strip("_")
            for pat_slug in dict.fromkeys((s_slug, alt_slug)):
                if pat_slug and any(nakdan_raw_dir.glob(f"nakdan_{pat_slug}_*.json")):
                    return True
        return False

    missing_cache_mids = [m for m in all_mids if not _has_nakdan_cache(m)]
    if missing_cache_mids and (run_mids is None or any(m in run_mids for m in missing_cache_mids)):
        scoped_missing = (
            [m for m in missing_cache_mids if m in run_mids] if run_mids is not None else missing_cache_mids
        )
        if scoped_missing:
            issues.append(
                {
                    "stage": "post-merge",
                    "severity": "investigate",
                    "issue_type": "missing_dicta_cache",
                    "target_id": f"{len(scoped_missing)}_shards",
                    "dedup_key": f"missing_dicta_cache:{len(scoped_missing)}:{scoped_missing[0]}",
                    "detail": (
                        f"{len(scoped_missing)} shard(s) lack local_db/nakdan_ktivmale_cache JSON "
                        f"(first: {scoped_missing[:5]}); Layer 4 morph sieve skipped without Dicta cache."
                    ),
                }
            )

    added = append_issues(issues)
    write_summary_markdown()
    print(f"POST-MERGE SCAN COMPLETE: {added} new investigation item(s) logged -> {ISSUES_JSONL} & {SUMMARY_MD}")

    for cmid, sigs in sorted(motif_sigs.items()):
        if len(sigs) > 1:
            placeholder_errors.append(f"Cross-year motif inconsistency for {cmid}: {sorted(sigs)[:3]}")
    if placeholder_errors:
        print(f"POST-MERGE GATE FAILED: {len(placeholder_errors)} citation(s) contain forbidden placeholder text/URLs:")
        for pe in placeholder_errors[:15]:
            print(f"  - {pe}")
        return 2
    if gloss_errors:
        print(f"POST-MERGE GATE FAILED: {len(gloss_errors)} gloss(es) mirror rashei_tevos or duplicate within maamar:")
        for ge in gloss_errors[:15]:
            print(f"  - {ge}")
        return 2
    if untracked_unavail_errors:
        print(
            f"POST-MERGE GATE FAILED: {len(untracked_unavail_errors)} unavailable citation(s) missing from data/unresolved_sources.json:"
        )
        for ue in untracked_unavail_errors[:15]:
            print(f"  - {ue}")
        return 2
    if (
        DATA_DIR.resolve() == (ROOT / "data").resolve()
        and missing_cache_mids
        and (run_mids is None or any(m in run_mids for m in missing_cache_mids))
    ):
        scoped_m_cache = (
            [m for m in missing_cache_mids if m in run_mids] if run_mids is not None else missing_cache_mids
        )
        if scoped_m_cache:
            print(
                f"POST-MERGE GATE FAILED: {len(scoped_m_cache)} shard(s) lack Dicta Nakdan cache "
                f"(first: {scoped_m_cache[:5]}). Hydrate local_db/nakdan_ktivmale_cache before merging."
            )
            return 2

    if run_dir:
        inv_p = run_dir / "vague_refs_inventory.json"
        if not inv_p.exists() and uncovered_vague_in_run:
            print(
                f"POST-MERGE GATE FAILED: {len(uncovered_vague_in_run)} uncovered vague cue(s) in run ({uncovered_vague_in_run[:5]}) "
                f"and Step 6B inventory {inv_p} is missing!\n"
                f"Run:\n"
                f"  python scripts/extract_vague_refs.py --run-dir {run_dir}\n"
                f"  python scripts/fetch_vague_sefaria_candidates.py --run-dir {run_dir}\n"
                f"  python scripts/select_and_prepare_vague_blind.py --run-dir {run_dir} --prepare-author-batches\n"
                f"  python scripts/select_and_prepare_vague_blind.py --run-dir {run_dir} --build-blind-batches\n"
                f"  python scripts/merge_vague_citations.py --run-dir {run_dir}"
            )
            return 2
        if inv_p.exists():
            inv_items = json.loads(inv_p.read_text(encoding="utf-8")).get("items", [])
            if inv_items and not (
                (run_dir / "vague_candidates_shortlist.json").exists() and (run_dir / "vague_blind_key.json").exists()
            ):
                print(
                    f"POST-MERGE GATE FAILED: {inv_p} has {len(inv_items)} vague items, but Step 6B shortlist/blind artifacts are incomplete in {run_dir}!"
                )
                return 2

        cand_p = dt.resolve_typo_candidates_path(run_dir)
        apply_p = run_dir / "typo_apply_summary.json"
        if not cand_p.exists() or not apply_p.exists():
            print(
                f"POST-MERGE GATE FAILED: Missing Step 6D typo artifacts in {run_dir} "
                f"(candidates={cand_p.exists()}, typo_apply_summary={apply_p.exists()})!\n"
                f"Run:\n"
                f"  python scripts/detect_typos.py --scan --run-dir {run_dir}\n"
                f"  python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage typo-triage --run-dir {run_dir}\n"
                f"  python scripts/detect_typos.py --prepare-blind --run-dir {run_dir}\n"
                f"  python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage typo-blind --run-dir {run_dir}\n"
                f"  python scripts/detect_typos.py --apply --run-dir {run_dir}"
            )
            return 2
        cand_doc = json.loads(cand_p.read_text(encoding="utf-8"))
        if cand_doc.get("total_candidates", 0) > 0 and not (run_dir / "typo_blind_key.json").exists():
            print(
                f"POST-MERGE GATE FAILED: {cand_p} has {cand_doc.get('total_candidates')} typo candidate(s), "
                f"but typo_blind_key.json is missing in {run_dir}!"
            )
            return 2
        apply_doc = json.loads(apply_p.read_text(encoding="utf-8"))
        if float(apply_doc.get("canary_false_accept_rate", 1.0)) >= 0.03:
            print(
                f"POST-MERGE GATE FAILED: Step 6D Canary FA rate {apply_doc.get('canary_false_accept_rate')} >= 0.03 in {apply_p}!"
            )
            return 2
        if run_mids and "scoped_maamar_ids" in apply_doc:
            missing_scope = sorted(run_mids - set(apply_doc["scoped_maamar_ids"]))
            if missing_scope:
                print(
                    f"POST-MERGE GATE FAILED: {len(missing_scope)} run maamar(im) missing from Step 6D typo scope "
                    f"({missing_scope[:5]}) in {apply_p}!"
                )
                return 2

        sr_cand_p = run_dir / "selfref_candidates.json"
        sr_unres_p = run_dir / "unresolved_self_refs.json"
        if not sr_cand_p.exists() or not sr_unres_p.exists():
            print(
                f"POST-MERGE GATE FAILED: Missing Step 6E self-reference artifacts in {run_dir} "
                f"(candidates={sr_cand_p.exists()}, unresolved={sr_unres_p.exists()})!\n"
                f"Run:\n"
                f"  python scripts/temporal_selfref_resolver.py --prepare-candidates --run-dir {run_dir}\n"
                f"  python scripts/temporal_selfref_resolver.py --prepare-author-batches --run-dir {run_dir}\n"
                f"  python scripts/temporal_selfref_resolver.py --prepare-blind --run-dir {run_dir}\n"
                f"  python scripts/temporal_selfref_resolver.py --merge --run-dir {run_dir}"
            )
            return 2
        sr_cand_doc = json.loads(sr_cand_p.read_text(encoding="utf-8"))
        if sr_cand_doc.get("items") and not (run_dir / "selfref_blind_key.json").exists():
            print(
                f"POST-MERGE GATE FAILED: {sr_cand_p} has {len(sr_cand_doc['items'])} self-ref candidate(s), "
                f"but selfref_blind_key.json is missing in {run_dir}!"
            )
            return 2

        with open_readonly_or_empty_sqlite(ROOT / "local_db" / "sefaria.sqlite") as ob_con:
            ob_summary = verify_obligations_discharged(
                run_docs,
                store=AdaptiveLearningStore.load(),
                sqlite_cur=ob_con.cursor(),
            )
            unres_audit: dict[str, Any] | None = None
            if (ROOT / "local_db" / "sefaria.sqlite").exists():
                unres_audit = esr.audit_importable_unresolved_works(
                    {str(d.get("maamar_id") or ""): d for d in run_docs if d.get("maamar_id")},
                    sqlite_conn=ob_con,
                    run_dir=run_dir,
                    unresolved_path=DATA_DIR / "unresolved_sources.json",
                )
        if int(ob_summary.get("tier1_undischarged_count", 0)) > 0:
            sample = ob_summary["tier1_undischarged"][:5]
            print(
                f"POST-MERGE GATE FAILED: {ob_summary['tier1_undischarged_count']} Tier 1 undischarged "
                f"reference obligation(s) in {run_dir}: {sample}"
            )
            return _finalize_stage_red_flags(
                "post-merge",
                run_dir,
                errors=[
                    {
                        "issue_type": "undischarged_tier1_obligation",
                        "target_id": str(ob.get("maamar_id") or run_dir.name),
                        "detail": f"Undischarged Tier 1 obligation: {ob.get('cue') or ob}",
                    }
                    for ob in ob_summary["tier1_undischarged"]
                ],
                ack_red_flags=ack_red_flags,
                base_rc=2,
            )

        run_strict_errors: list[dict[str, Any]] = []
        if unres_audit is not None:
            for bucket_name in ("already_in_sqlite_needs_recheck", "available_in_open_catalog_not_indexed"):
                for uwork in unres_audit.get("buckets", {}).get(bucket_name, []):
                    if int(uwork.get("non_oral_count") or 0) <= 0:
                        continue
                    run_strict_errors.append(
                        {
                            "issue_type": f"importable_unresolved_{bucket_name}",
                            "target_id": ",".join(uwork.get("maamar_ids") or [run_dir.name]),
                            "detail": (
                                f"Unresolved work '{uwork.get('work_title_he')}' classified as {bucket_name} "
                                f"({uwork.get('non_oral_count')} non-oral citation(s)); run Step 6C fetch/apply."
                            ),
                        }
                    )
        for rdoc in run_docs:
            rmid = str(rdoc.get("maamar_id") or "")
            cits_by_seg: dict[int, list[dict[str, Any]]] = {}
            for rc_item in rdoc.get("citations") or []:
                cits_by_seg.setdefault(int(rc_item.get("seg_index") or 0), []).append(rc_item)
                disp_he = str(rc_item.get("display_ref_he") or "")
                if re.search(r"#\d+$|\(קטע\s+[^)]+\)", disp_he):
                    run_strict_errors.append(
                        {
                            "issue_type": "raw_otzaria_chunk_ref",
                            "target_id": f"{rmid}:{rc_item.get('citation_id')}",
                            "detail": f"Raw Otzaria chunk ref leaked into display_ref_he={disp_he!r}",
                        }
                    )
                run_strict_errors.extend(
                    {
                        "issue_type": "status_lattice_violation",
                        "target_id": f"{rmid}:{rc_item.get('citation_id')}",
                        "detail": l_msg,
                    }
                    for l_msg in check_status_lattice(rc_item, audits_by_id)
                )
            for rsi_c, sc_list in cits_by_seg.items():
                seen_concepts_pm: set[str] = set()
                for ci_i, ca in enumerate(sc_list):
                    saa = ca.get("source_anchor") or {}
                    acs, ace = int(saa.get("char_start") or 0), int(saa.get("char_end") or 0)
                    if ca.get("citation_mode") == "implicit_allusion":
                        ckey_pm = f"{ca.get('sefaria_ref') or ''}|{saa.get('exact_text') or ''}"
                        if ca.get("extra_anchors") or ckey_pm in seen_concepts_pm:
                            run_strict_errors.append(
                                {
                                    "issue_type": "duplicate_concept_citation",
                                    "target_id": f"{rmid}:{ca.get('citation_id')}",
                                    "detail": f"Concept citation duplicated or carries extra_anchors in seg {rsi_c}",
                                }
                            )
                        seen_concepts_pm.add(ckey_pm)
                    for cb in sc_list[ci_i + 1 :]:
                        sab = cb.get("source_anchor") or {}
                        bcs, bce = int(sab.get("char_start") or 0), int(sab.get("char_end") or 0)
                        if (acs < bcs < ace < bce) or (bcs < acs < bce < ace):
                            run_strict_errors.append(
                                {
                                    "issue_type": "partial_crossing_overlap",
                                    "target_id": f"{rmid}:seg{rsi_c}",
                                    "detail": f"Crossing overlap [{acs}:{ace}] vs [{bcs}:{bce}]",
                                }
                            )
            srefs_by_seg: dict[int, list[dict[str, Any]]] = {}
            for rsr in rdoc.get("self_refs") or []:
                srefs_by_seg.setdefault(int(rsr.get("seg_index") or 0), []).append(rsr)
            for rseg in rdoc.get("segments") or []:
                rsi = int(rseg.get("seg_index") or 0)
                run_strict_errors.extend(
                    {
                        "issue_type": "editorial_parity_violation",
                        "target_id": f"{rmid}:seg{rsi}",
                        "detail": p_msg,
                    }
                    for p_msg in verify_segment_editorial_parity(
                        rseg, cits_by_seg.get(rsi, []), srefs_by_seg.get(rsi, [])
                    )
                )
        # Step 7B deterministic citation/span/parallel audit gate (P0 == 0 enforced for in-scope shards)
        import prepare_citation_review_packets as pcrp

        step7b_issues: list[Any] = []
        for rdoc in run_docs:
            step7b_issues.extend(pcrp.audit_shard_deterministic(rdoc))
        step7b_summary = pcrp.summarize_audit_issues(step7b_issues, len(run_docs))
        if step7b_summary.p0_count > 0:
            run_strict_errors.extend(
                {
                    "issue_type": f"step7b_{s7b.defect_class}",
                    "target_id": f"{s7b.maamar_id}:{s7b.target_id or f'seg{s7b.seg_index}'}",
                    "detail": s7b.message,
                }
                for s7b in step7b_issues
                if s7b.severity == "P0"
            )
        if run_strict_errors:
            print(
                f"POST-MERGE GATE FAILED: {len(run_strict_errors)} editorial parity / status lattice / Step 7B P0 error(s) "
                f"in {run_dir} (Step 7B: P0={step7b_summary.p0_count}, P1={step7b_summary.p1_count}, "
                f"P2={step7b_summary.p2_count}): {[e['detail'] for e in run_strict_errors[:5]]}"
            )
            return _finalize_stage_red_flags(
                "post-merge",
                run_dir,
                errors=run_strict_errors,
                ack_red_flags=ack_red_flags,
                base_rc=2,
            )

    _RED_FLAG_ISSUE_TYPES = {
        "invalid_or_incomplete_display_ref",
        "missing_or_invalid_step_he",
        "low_nikud_segment",
        "unexpanded_rashei_tevos",
        "missing_dicta_cache",
    }
    scoped_red_flag_issues: list[dict[str, Any]] = []
    for iss in issues:
        if iss.get("issue_type") not in _RED_FLAG_ISSUE_TYPES:
            continue
        if run_mids is not None or run_secs is not None:
            tgt_str = str(iss.get("target_id") or "")
            tgt_mid = tgt_str.split(":", 1)[0].split(" ", 1)[0]
            in_scope = (run_mids is not None and tgt_mid in run_mids) or (
                run_secs is not None and any(tgt_mid.lower().startswith(f"{sec}-") for sec in run_secs)
            )
            if not in_scope and iss.get("issue_type") != "missing_dicta_cache":
                continue
        scoped_red_flag_issues.append(iss)
    return _finalize_stage_red_flags(
        "post-merge",
        run_dir,
        issues=scoped_red_flag_issues,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def _pack_retry_batches(
    items: list[dict[str, Any]],
    retry_dir: Path,
    prefix: str,
    max_bytes: int,
    *,
    tail_merge_bytes: int = 44_500,
    min_tail: int = 2,
    clean_dir: bool = True,
    max_items: int | None = None,
    item_counter: Any = None,
) -> int:
    if clean_dir and retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not items:
        return 0
    retry_dir.mkdir(parents=True, exist_ok=True)
    for old_p in retry_dir.glob(f"{prefix}_*.json"):
        old_p.unlink()

    batches = pack_batches(
        items,
        target_bytes=max_bytes,
        max_bytes=min(max(max_bytes, tail_merge_bytes), 45_500),
        hard_cap_bytes=46_080,
        min_tail_items=min_tail,
        max_items=max_items,
        item_counter=item_counter,
    )
    for idx, batch in enumerate(batches, 1):
        atomic_write_json(retry_dir / f"{prefix}_{idx:02d}.json", batch, indent=None)
    return len(batches)


def check_parallel_author_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    in_items: dict[str, dict[str, Any]] = {}
    in_dir = run_dir / "parallel_author_batches"
    if not in_dir.is_dir():
        print(f"PARALLEL-AUTHOR CHECK FAILED: Missing {in_dir}")
        return 2
    for bf in sorted(in_dir.glob("pabatch_*.json")):
        for it in json.loads(bf.read_text(encoding="utf-8")):
            in_items[it["id"]] = it
    if not in_items:
        print(f"PARALLEL-AUTHOR CHECK FAILED: No pabatch_*.json items found in {in_dir}")
        return 2
    authored = _load_authored_map(run_dir / "parallel_authored", "pauthored_*.json", "pauthored_retry_*.json")
    valid_rels = VALID_RELS
    failed: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for mid, src_it in in_items.items():
        auth = authored.get(mid)
        reasons: list[str] = []
        allowed_cids = {c["cid"] for c in src_it.get("cands", [])}
        if not auth:
            reasons.append("missing_maamar_in_parallel_authored")
        else:
            pars = auth.get("pars") or []
            if not pars:
                reasons.append("empty_pars")
            for sp in pars:
                cid = sp.get("cid", "")
                if cid not in allowed_cids:
                    reasons.append(f"hallucinated_cid:{cid}")
                tier = sp.get("tier")
                if tier not in ("iyun", "ayen_od"):
                    reasons.append(f"invalid_tier:{tier}")
                elif tier == "iyun" and len((sp.get("gq") or "").strip()) < 8:
                    reasons.append(f"missing_gq_on_iyun:{cid}")
                elif tier == "ayen_od" and len((sp.get("note") or "").strip()) < 8:
                    reasons.append(f"missing_note_on_ayen_od:{cid}")
                if sp.get("rel") not in valid_rels:
                    reasons.append(f"invalid_rel:{sp.get('rel')}")
                fn_s = (sp.get("fn") or "").strip()
                if len(fn_s) < 20 or re.search(r"[A-Za-z]", fn_s):
                    reasons.append(f"bad_or_short_fn:{cid}")
        if reasons:
            issues.append(
                {
                    "stage": "parallel-author",
                    "severity": "retry_required",
                    "issue_type": "invalid_parallel_authored",
                    "target_id": mid,
                    "detail": ", ".join(reasons),
                }
            )
            copy_it = dict(src_it)
            copy_it["retry_reasons"] = reasons
            failed.append(copy_it)
    if issues:
        append_issues(issues)
        write_summary_markdown()
    n_rb = _pack_retry_batches(
        failed, run_dir / "retry_parallel_author_batches", "retry_pabatch", MAX_AUTHOR_RETRY_BYTES
    )
    if failed:
        print(f"PARALLEL-AUTHOR CHECK FAILED: {len(failed)} maamar(im) failed -> {n_rb} retry batch(es).")
        return _finalize_stage_red_flags(
            "parallel-author",
            run_dir,
            issues=issues,
            total_items=len(in_items),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )
    print(f"PARALLEL-AUTHOR CHECK PASSED: {len(in_items)} maamar(im) verified with zero hallucinations.")
    return _finalize_stage_red_flags(
        "parallel-author",
        run_dir,
        issues=issues,
        total_items=len(in_items),
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def _iter_pbbatch_entries(batch_data: Any) -> list[tuple[str, str, dict[str, Any]]]:
    out: list[tuple[str, str, dict[str, Any]]] = []
    if not isinstance(batch_data, list):
        return out
    for entry in batch_data:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("items"), list):
            sm_ref = str(entry.get("sm_ref") or "")
            sm_txt = str(entry.get("sm_txt") or "")
            out.extend((sm_ref, sm_txt, sub) for sub in entry["items"] if isinstance(sub, dict) and sub.get("id"))
        elif entry.get("id"):
            out.append((str(entry.get("sm_ref") or ""), str(entry.get("sm_txt") or ""), entry))
    return out


def _load_pb_verdict_files(files: list[Path]) -> dict[str, dict[str, Any]]:
    verdicts: dict[str, dict[str, Any]] = {}
    for vf in files:
        if not vf.exists():
            continue
        try:
            vdata = json.loads(vf.read_text(encoding="utf-8"))
            vlist = vdata if isinstance(vdata, list) else vdata.get("verdicts", [])
            for row in vlist:
                if isinstance(row, dict) and row.get("id"):
                    verdicts[row["id"]] = row
        except Exception as exc:
            print(f"Malformed JSON in {vf}: {exc}")
    return verdicts


def _validate_pb_verdict_row(v: dict[str, Any] | ParallelBlindVerdict | None) -> list[str]:
    if not v:
        return ["missing_verdict"]
    if isinstance(v, ParallelBlindVerdict):
        pv_model: ParallelBlindVerdict | None = v
        pv_err: str | None = None
    else:
        pv_model, pv_err = try_parse_verdict(v, ParallelBlindVerdict)
    reasons: list[str] = []
    if pv_model is None:
        reasons.append(f"invalid_parallel_blind_schema:{pv_err}")
        src_c = extract_raw_verdict_fields(v)[1] if isinstance(v, Mapping) else ""
        tgt_c = extract_raw_verdict_fields(v)[2] if isinstance(v, Mapping) else ""
    else:
        src_c = pv_model.src_claim_he
        tgt_c = pv_model.tgt_claim_he
    if not _is_valid_unpointed_he(src_c, 6, 300) or not _is_valid_unpointed_he(tgt_c, 6, 300):
        reasons.append("short_blank_or_invalid_independent_claims")
    return reasons


def _pack_grouped_pbbatch_retries(
    failed_entries: list[tuple[str, str, dict[str, Any]]],
    retry_dir: Path,
    prefix: str,
) -> int:
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not failed_entries:
        return 0
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for sm_ref, sm_txt, item in failed_entries:
        gk = (sm_ref, sm_txt)
        groups.setdefault(gk, []).append(
            {
                "id": item["id"],
                "tgt_ref": item["tgt_ref"],
                "tgt_txt": item["tgt_txt"],
            }
        )
    envs = [{"sm_ref": k[0], "sm_txt": k[1], "items": v} for k, v in groups.items()]
    return _pack_retry_batches(
        envs,
        retry_dir,
        prefix,
        MAX_BLIND_RETRY_BYTES,
        tail_merge_bytes=44_500,
        min_tail=6,
        clean_dir=False,
        max_items=30,
        item_counter=lambda e: len(e["items"]),
    )


def _eval_pb_canary_stats(
    key_map: dict[str, dict[str, Any]],
    verdicts: dict[str, dict[str, Any]],
) -> tuple[int, int, float]:
    canary_tot = 0
    canary_fa = 0
    for bid, meta in key_map.items():
        if meta.get("kind") != "canary_decoy":
            continue
        canary_tot += 1
        raw_v = verdicts.get(bid)
        if raw_v is None:
            continue
        pv_model, _ = try_parse_verdict(raw_v, ParallelBlindVerdict)
        if pv_model is not None and pv_model.triggers_canary:
            canary_fa += 1
    fa_rate = (canary_fa / canary_tot) if canary_tot > 0 else 0.0
    return canary_fa, canary_tot, fa_rate


def _resolve_pb_key_path(run_dir: Path, filename: str, legacy_filename: str) -> Path:
    primary = run_dir / filename
    return primary if primary.exists() else (run_dir / legacy_filename)


def check_parallel_blind_s1_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    key_path = _resolve_pb_key_path(run_dir, "parallel_blind_internal_key.json", "blind_internal_key.json")
    internal_key: dict[str, dict[str, Any]] = json.loads(key_path.read_text(encoding="utf-8"))
    orig_items: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for bf in sorted((run_dir / "parallel_blind_batches").glob("pbbatch_*.json")):
        for sm_ref, sm_txt, it in _iter_pbbatch_entries(json.loads(bf.read_text(encoding="utf-8"))):
            orig_items[it["id"]] = (sm_ref, sm_txt, it)

    s1_dir = run_dir / "parallel_blind_verdicts_s1"
    s1_files: list[Path] = []
    if s1_dir.exists():
        s1_files = [
            f for f in sorted(s1_dir.glob("pbverdict_s1_*.json")) if not f.name.startswith("pbverdict_s1_retry_")
        ]
        s1_files.extend(sorted(s1_dir.glob("pbverdict_s1_retry_*.json")))
    verdicts = _load_pb_verdict_files(s1_files)

    failed_entries: list[tuple[str, str, dict[str, Any]]] = []
    issues: list[dict[str, Any]] = []
    missing_unmapped = 0
    for bid in internal_key:
        reasons = _validate_pb_verdict_row(verdicts.get(bid))
        if reasons:
            issues.append(
                {
                    "stage": "parallel-blind-s1",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_parallel_blind",
                    "target_id": bid,
                    "detail": ", ".join(reasons),
                }
            )
            if bid in orig_items:
                failed_entries.append(orig_items[bid])
            else:
                missing_unmapped += 1

    if issues:
        append_issues(issues)
        write_summary_markdown()

    n_rb = _pack_grouped_pbbatch_retries(
        failed_entries, run_dir / "retry_parallel_blind_s1_batches", "retry_pbbatch_s1"
    )
    if failed_entries or missing_unmapped > 0:
        print(
            f"PARALLEL-BLIND-S1 CHECK FAILED: {len(failed_entries) + missing_unmapped} verdict(s) missing/invalid -> {n_rb} retry batch(es)."
        )
        return _finalize_stage_red_flags(
            "parallel-blind-s1",
            run_dir,
            issues=issues,
            total_items=len(internal_key),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    cnry_fa, cnry_tot, fa_rate = _eval_pb_canary_stats(internal_key, verdicts)
    real_s1 = len(internal_key) - cnry_tot
    auto_rej_real = 0
    s2_surv_real = 0
    for bid, meta in internal_key.items():
        if meta.get("kind") == "canary_decoy":
            continue
        pv_model = parse_verdict(verdicts[bid], ParallelBlindVerdict)
        if pv_model.scores.conceptual_depth <= 1 or pv_model.scores.total <= 3:
            auto_rej_real += 1
        else:
            s2_surv_real += 1

    try:
        enforce_canary_gate(
            cnry_tot,
            cnry_fa,
            max_rate=0.03,
            min_decoys=(1 if real_s1 > 0 else 0),
            stage="parallel_blind_s1",
        )
    except GateError as exc:
        print(f"PARALLEL-BLIND-S1 GATE FAILED: {exc}")
        return _finalize_stage_red_flags(
            "parallel-blind-s1",
            run_dir,
            issues=issues,
            total_items=len(internal_key),
            accepted_count=s2_surv_real,
            rejected_count=auto_rej_real,
            canary_false_accepts=cnry_fa,
            canary_total=cnry_tot,
            ack_red_flags=ack_red_flags,
            base_rc=3,
        )

    print(
        f"PARALLEL-BLIND-S1 CHECK PASSED: {len(internal_key)} verdicts valid. "
        f"Canary FA: {cnry_fa}/{cnry_tot} ({fa_rate:.2%}). "
        f"Triage: {auto_rej_real} auto-rejected, {s2_surv_real} survivors for Stage 2."
    )
    return _finalize_stage_red_flags(
        "parallel-blind-s1",
        run_dir,
        issues=issues,
        total_items=len(internal_key),
        accepted_count=s2_surv_real,
        rejected_count=auto_rej_real,
        canary_false_accepts=cnry_fa,
        canary_total=cnry_tot,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_parallel_blind_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    s1_key_path = _resolve_pb_key_path(run_dir, "parallel_blind_internal_key.json", "blind_internal_key.json")
    internal_key: dict[str, dict[str, Any]] = json.loads(s1_key_path.read_text(encoding="utf-8"))
    s2_key_path = _resolve_pb_key_path(run_dir, "parallel_blind_internal_key_s2.json", "blind_internal_key_s2.json")
    v_dir = run_dir / "parallel_blind_verdicts"

    if s2_key_path.exists():
        s2_key: dict[str, dict[str, Any]] = json.loads(s2_key_path.read_text(encoding="utf-8")).get("items", {})
        s1_settled_expected = {bid: meta for bid, meta in internal_key.items() if bid not in s2_key}
        autorej_file = v_dir / "pbverdict_s1_autoreject.json"
        if not autorej_file.exists():
            print(
                f"PARALLEL-BLIND CHECK FAILED: Missing {autorej_file}; re-run parallel_retriever.py --prepare-blind-stage2."
            )
            return 2
        s1_settled_verdicts = _load_pb_verdict_files([autorej_file])
        missing_s1_settled = [
            bid for bid in s1_settled_expected if _validate_pb_verdict_row(s1_settled_verdicts.get(bid))
        ]
        if missing_s1_settled:
            print(
                f"PARALLEL-BLIND CHECK FAILED: {len(missing_s1_settled)} Stage-1 settled item(s) missing/invalid in "
                f"{autorej_file} ({missing_s1_settled[:5]}); re-run parallel_retriever.py --prepare-blind-stage2."
            )
            return 2

        orig_s2: dict[str, tuple[str, str, dict[str, Any]]] = {}
        for bf in sorted((run_dir / "parallel_blind_batches_s2").glob("pbbatch_s2_*.json")):
            for sm_ref, sm_txt, it in _iter_pbbatch_entries(json.loads(bf.read_text(encoding="utf-8"))):
                orig_s2[it["id"]] = (sm_ref, sm_txt, it)

        s2_files: list[Path] = []
        if v_dir.exists():
            s2_files = [
                f for f in sorted(v_dir.glob("pbverdict_s2_*.json")) if not f.name.startswith("pbverdict_s2_retry_")
            ]
            s2_files.extend(sorted(v_dir.glob("pbverdict_s2_retry_*.json")))
        s2_verdicts = _load_pb_verdict_files(s2_files)

        failed_s2: list[tuple[str, str, dict[str, Any]]] = []
        issues_s2: list[dict[str, Any]] = []
        missing_s2_unmapped = 0
        for bid in s2_key:
            s2_reasons = _validate_pb_verdict_row(s2_verdicts.get(bid))
            if s2_reasons:
                issues_s2.append(
                    {
                        "stage": "parallel-blind",
                        "severity": "retry_required",
                        "issue_type": "missing_or_invalid_parallel_blind",
                        "target_id": bid,
                        "detail": ", ".join(s2_reasons),
                    }
                )
                if bid in orig_s2:
                    failed_s2.append(orig_s2[bid])
                else:
                    missing_s2_unmapped += 1

        if issues_s2:
            append_issues(issues_s2)
            write_summary_markdown()

        n_rb = _pack_grouped_pbbatch_retries(failed_s2, run_dir / "retry_parallel_blind_batches", "retry_pbbatch_s2")
        if failed_s2 or missing_s2_unmapped > 0:
            print(
                f"PARALLEL-BLIND CHECK FAILED: {len(failed_s2) + missing_s2_unmapped} Stage-2 verdict(s) missing/invalid -> {n_rb} retry batch(es)."
            )
            return _finalize_stage_red_flags(
                "parallel-blind",
                run_dir,
                issues=issues_s2,
                total_items=len(s2_key),
                ack_red_flags=ack_red_flags,
                base_rc=2,
            )

        s1_fa, s1_tot, s1_rate = _eval_pb_canary_stats(internal_key, s1_settled_verdicts)
        s2_fa, s2_tot, s2_rate = _eval_pb_canary_stats(s2_key, s2_verdicts)
        real_s1 = sum(1 for m in internal_key.values() if m.get("kind") != "canary_decoy")
        real_s2 = len(s2_key) - s2_tot
        s2_acc = sum(
            1
            for bid, meta in s2_key.items()
            if meta.get("kind") != "canary_decoy"
            and parse_verdict(s2_verdicts[bid], ParallelBlindVerdict).triggers_canary
        )
        s2_rej = real_s2 - s2_acc
        try:
            enforce_canary_gate(
                s1_tot,
                s1_fa,
                max_rate=0.03,
                min_decoys=(1 if real_s1 > 0 else 0),
                stage="parallel_blind_s1",
            )
            enforce_canary_gate(
                s2_tot,
                s2_fa,
                max_rate=0.03,
                min_decoys=(1 if real_s2 > 0 else 0),
                stage="parallel_blind_s2",
            )
        except GateError as exc:
            print(f"PARALLEL-BLIND GATE FAILED: {exc}")
            return _finalize_stage_red_flags(
                "parallel-blind",
                run_dir,
                issues=issues_s2,
                total_items=len(s2_key),
                accepted_count=s2_acc,
                rejected_count=s2_rej,
                canary_false_accepts=s1_fa + s2_fa,
                canary_total=s1_tot + s2_tot,
                ack_red_flags=ack_red_flags,
                base_rc=3,
            )

        print(
            f"PARALLEL-BLIND CHECK PASSED (Two-Stage): Stage 1 settled={len(s1_settled_expected)}, "
            f"Stage 2 verified={len(s2_key)}. "
            f"S1 Canary FA: {s1_fa}/{s1_tot} ({s1_rate:.2%}); S2 Canary FA: {s2_fa}/{s2_tot} ({s2_rate:.2%})."
        )
        return _finalize_stage_red_flags(
            "parallel-blind",
            run_dir,
            issues=issues_s2,
            total_items=len(s2_key),
            accepted_count=s2_acc,
            rejected_count=s2_rej,
            canary_false_accepts=s1_fa + s2_fa,
            canary_total=s1_tot + s2_tot,
            ack_red_flags=ack_red_flags,
            base_rc=0,
        )

    # Classic single-stage verification (supports both grouped and legacy flat pbbatch_*.json)
    orig_env_items: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for bf in sorted((run_dir / "parallel_blind_batches").glob("pbbatch_*.json")):
        for sm_ref, sm_txt, it in _iter_pbbatch_entries(json.loads(bf.read_text(encoding="utf-8"))):
            orig_env_items[it["id"]] = (sm_ref, sm_txt, it)

    v_files: list[Path] = []
    if v_dir.exists():
        v_files = [
            f
            for f in sorted(v_dir.glob("pbverdict_*.json"))
            if f.name != "pbverdict_s1_autoreject.json" and not f.name.startswith(("pbverdict_retry_", "pbverdict_s2_"))
        ]
        v_files.extend(sorted(v_dir.glob("pbverdict_retry_*.json")))
    verdicts = _load_pb_verdict_files(v_files)

    failed_items: list[tuple[str, str, dict[str, Any]]] = []
    issues_classic: list[dict[str, Any]] = []
    missing_unmapped = 0
    for bid in internal_key:
        c_reasons = _validate_pb_verdict_row(verdicts.get(bid))
        if c_reasons:
            issues_classic.append(
                {
                    "stage": "parallel-blind",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_parallel_blind",
                    "target_id": bid,
                    "detail": ", ".join(c_reasons),
                }
            )
            if bid in orig_env_items:
                failed_items.append(orig_env_items[bid])
            else:
                missing_unmapped += 1

    if issues_classic:
        append_issues(issues_classic)
        write_summary_markdown()

    n_rb = _pack_grouped_pbbatch_retries(failed_items, run_dir / "retry_parallel_blind_batches", "retry_pbbatch")
    if failed_items or missing_unmapped > 0:
        print(
            f"PARALLEL-BLIND CHECK FAILED: {len(failed_items) + missing_unmapped} verdict(s) missing/invalid -> {n_rb} retry batch(es)."
        )
        return _finalize_stage_red_flags(
            "parallel-blind",
            run_dir,
            issues=issues_classic,
            total_items=len(internal_key),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )
    canary_fa, canary_tot, fa_rate = _eval_pb_canary_stats(internal_key, verdicts)
    real_tot = len(internal_key) - canary_tot
    real_acc = sum(
        1
        for bid, meta in internal_key.items()
        if meta.get("kind") != "canary_decoy" and parse_verdict(verdicts[bid], ParallelBlindVerdict).triggers_canary
    )
    real_rej = real_tot - real_acc
    try:
        enforce_canary_gate(
            canary_tot,
            canary_fa,
            max_rate=0.03,
            min_decoys=(1 if real_tot > 0 else 0),
            stage="parallel_blind",
        )
    except GateError as exc:
        print(f"PARALLEL-BLIND GATE FAILED: {exc}")
        return _finalize_stage_red_flags(
            "parallel-blind",
            run_dir,
            issues=issues_classic,
            total_items=len(internal_key),
            accepted_count=real_acc,
            rejected_count=real_rej,
            canary_false_accepts=canary_fa,
            canary_total=canary_tot,
            ack_red_flags=ack_red_flags,
            base_rc=3,
        )
    print(
        f"PARALLEL-BLIND CHECK PASSED: {len(internal_key)} verdicts valid. Canary FA: {canary_fa}/{canary_tot} ({fa_rate:.2%})."
    )
    return _finalize_stage_red_flags(
        "parallel-blind",
        run_dir,
        issues=issues_classic,
        total_items=len(internal_key),
        accepted_count=real_acc,
        rejected_count=real_rej,
        canary_false_accepts=canary_fa,
        canary_total=canary_tot,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_typo_triage_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    """Validate all Step 6D typo triage verdicts (`typo_triage_authored/tverdict_*.json`)."""
    cand_p = dt.resolve_typo_candidates_path(run_dir)
    if not cand_p.exists():
        print(f"TYPO-TRIAGE CHECK FAILED: Missing {cand_p} (run detect_typos.py --scan --run-dir {run_dir} first).")
        return 2
    cand_doc = json.loads(cand_p.read_text(encoding="utf-8"))
    candidates = cand_doc.get("candidates", [])

    retry_dir = run_dir / "retry_typo_triage_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not candidates:
        print("TYPO-TRIAGE CHECK PASSED: 0 typo candidates to triage.")
        return 0

    auth_dir = dt.resolve_typo_triage_authored_dir(run_dir)
    verdicts_map = load_verdicts_map(auth_dir, pattern="tverdict_*.json")

    failed_items: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    dec_counts: Counter[str] = Counter()

    for cand in candidates:
        tid = cand["tid"]
        ans = verdicts_map.get(tid)
        reasons: list[str] = []
        if ans is None:
            reasons.append("missing_typo_triage_verdict")
        else:
            _, v_errs, _ = vb.validate_typo_triage([cand], [ans])
            reasons.extend(v_errs)

        if reasons or ans is None:
            issues.append(
                {
                    "stage": "typo-triage",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_typo_triage",
                    "target_id": f"{tid} ({cand['maamar_id']}:{cand['seg_index']})",
                    "detail": "; ".join(reasons),
                }
            )
            copy_c = dict(cand)
            copy_c["retry_reasons"] = reasons
            failed_items.append(copy_c)
        else:
            tv_model = parse_verdict(ans, TypoTriageVerdict)
            dec_counts[tv_model.decision] += 1

    if issues:
        append_issues(issues)
        write_summary_markdown()

    if failed_items:
        n_rb = _pack_retry_batches(failed_items, retry_dir, "retry_tbatch", MAX_AUTHOR_RETRY_BYTES)
        print(
            f"TYPO-TRIAGE CHECK FAILED: {len(failed_items)} candidate(s) missing/invalid -> {retry_dir} ({n_rb} batch(es))."
        )
        return _finalize_stage_red_flags(
            "typo-triage",
            run_dir,
            issues=issues,
            total_items=len(candidates),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    print(
        f"TYPO-TRIAGE CHECK PASSED: All {len(candidates)} candidate(s) valid "
        f"(confirmed_typo={dec_counts.get('confirmed_typo', 0)}, "
        f"nikud_only={dec_counts.get('nikud_only', 0)}, "
        f"false_positive={dec_counts.get('false_positive', 0)})."
    )
    return _finalize_stage_red_flags(
        "typo-triage",
        run_dir,
        issues=issues,
        total_items=len(candidates),
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_typo_blind_stage(run_dir: Path, ack_red_flags: bool = False) -> int:
    """Validate Step 6D blind verdicts (`typo_blind_verdicts/tbverdict_*.json`) and Canary FA < 3%."""
    key_p = run_dir / "typo_blind_key.json"
    if not key_p.exists():
        print(
            f"TYPO-BLIND CHECK FAILED: Missing {key_p} (run detect_typos.py --prepare-blind --run-dir {run_dir} first)."
        )
        return 2
    key_doc = json.loads(key_p.read_text(encoding="utf-8"))
    key_items = key_doc.get("items", [])

    retry_dir = run_dir / "retry_typo_blind_batches"
    if retry_dir.exists():
        for f in retry_dir.glob("*.json"):
            f.unlink()
    if not key_items:
        print("TYPO-BLIND CHECK PASSED: 0 blind typo items required.")
        return 0

    batches_dir = dt.resolve_typo_blind_batches_dir(run_dir)
    orig_by_bid: dict[str, dict[str, Any]] = {}
    if batches_dir.is_dir():
        for bf in sorted(batches_dir.glob("tbbatch_*.json")):
            for item in json.loads(bf.read_text(encoding="utf-8")):
                if isinstance(item, dict) and item.get("bid"):
                    orig_by_bid[item["bid"]] = item

    verdicts_dir = dt.resolve_typo_blind_verdicts_dir(run_dir)
    verdicts_map = load_verdicts_map(verdicts_dir, pattern="tbverdict_*.json")

    failed_items: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    accepted_cnt = 0
    rejected_cnt = 0
    accepted_real_cnt = 0
    rejected_real_cnt = 0

    for meta in key_items:
        bid = meta["bid"]
        pub = orig_by_bid.get(bid) or {
            "bid": bid,
            "maamar_id": meta["maamar_id"],
            "seg_index": meta["seg_index"],
            "original_he": meta["original_he"],
            "proposed_he": meta["proposed_he"],
            "context_raw": meta["context_raw"],
        }
        v = verdicts_map.get(bid)
        reasons: list[str] = []
        if v is None:
            reasons.append("missing_typo_blind_verdict")
        else:
            _, v_errs, _ = vb.validate_typo_blind([pub], [v])
            reasons.extend(v_errs)

        if reasons or v is None:
            issues.append(
                {
                    "stage": "typo-blind",
                    "severity": "retry_required",
                    "issue_type": "missing_or_invalid_typo_blind",
                    "target_id": f"{bid} ({meta['maamar_id']}:{meta['seg_index']})",
                    "detail": "; ".join(reasons),
                }
            )
            copy_p = dict(pub)
            copy_p["retry_reasons"] = reasons
            failed_items.append(copy_p)
        else:
            tb_model = parse_verdict(v, TypoBlindVerdict)
            if tb_model.is_accepted:
                accepted_cnt += 1
                if not meta.get("is_canary"):
                    accepted_real_cnt += 1
            else:
                rejected_cnt += 1
                if not meta.get("is_canary"):
                    rejected_real_cnt += 1

    if issues:
        append_issues(issues)
        write_summary_markdown()

    if failed_items:
        n_rb = _pack_retry_batches(failed_items, retry_dir, "retry_tbbatch", MAX_BLIND_RETRY_BYTES, max_items=26)
        print(
            f"TYPO-BLIND CHECK FAILED: {len(failed_items)} verdict(s) missing/invalid -> {retry_dir} ({n_rb} batch(es))."
        )
        return _finalize_stage_red_flags(
            "typo-blind",
            run_dir,
            issues=issues,
            total_items=len(key_items),
            ack_red_flags=ack_red_flags,
            base_rc=2,
        )

    canary_tot = sum(1 for meta in key_items if meta.get("is_canary"))
    real_tot = len(key_items) - canary_tot
    canary_fa = sum(
        1
        for meta in key_items
        if meta.get("is_canary") and parse_verdict(verdicts_map[meta["bid"]], TypoBlindVerdict).is_canary_false_accept
    )
    fa_rate = (canary_fa / canary_tot) if canary_tot > 0 else 0.0
    try:
        enforce_canary_gate(
            canary_tot,
            canary_fa,
            max_rate=0.03,
            min_decoys=(1 if real_tot > 0 else 0),
            stage="typo_blind",
        )
    except GateError as exc:
        print(f"TYPO-BLIND GATE FAILED: Canary FA {canary_fa}/{canary_tot} ({fa_rate:.2%}) >= 3.0%! ({exc})")
        return _finalize_stage_red_flags(
            "typo-blind",
            run_dir,
            issues=issues,
            total_items=len(key_items),
            accepted_count=accepted_real_cnt,
            rejected_count=rejected_real_cnt,
            canary_false_accepts=canary_fa,
            canary_total=canary_tot,
            ack_red_flags=ack_red_flags,
            base_rc=3,
        )

    print(
        f"TYPO-BLIND CHECK PASSED: All {len(key_items)} verdict(s) valid "
        f"(accepted={accepted_cnt}, rejected={rejected_cnt}). "
        f"Canary FA: {canary_fa}/{canary_tot} ({fa_rate:.2%})."
    )
    return _finalize_stage_red_flags(
        "typo-blind",
        run_dir,
        issues=issues,
        total_items=len(key_items),
        accepted_count=accepted_real_cnt,
        rejected_count=rejected_real_cnt,
        canary_false_accepts=canary_fa,
        canary_total=canary_tot,
        ack_red_flags=ack_red_flags,
        base_rc=0,
    )


def check_corpus_coverage_stage() -> int:
    """Validate SQLite retrieval corpus completeness: 0 Steinsaltz, 0 FTS dups, all 10 streams populated."""
    cov_path = ROOT / "local_db" / "corpus_coverage.json"
    db_path = ROOT / "local_db" / "sefaria.sqlite"
    if not db_path.exists():
        print(f"CORPUS-COVERAGE CHECK FAILED: Missing {db_path}")
        return 2
    import sefaria_export_ingester as sei

    with open_sqlite(db_path, readonly=True) as con:
        cov = sei.compute_corpus_coverage(con)
    atomic_write_json(cov_path, cov)

    tot = cov["totals"]
    streams = cov["streams"]
    gate(
        tot["fts_duplicates"] == 0,
        "corpus-coverage",
        "duplicate_fts_refs",
        f"Detected {tot['fts_duplicates']} duplicate FTS refs!",
    )
    gate(
        tot["steinsaltz_rows"] == 0,
        "corpus-coverage",
        "steinsaltz_leakage",
        f"Detected {tot['steinsaltz_rows']} Steinsaltz rows in segments!",
    )
    gate(tot["shem_mishmuel_corpus"] > 0, "corpus-coverage", "empty_sm_corpus", "shem_mishmuel_corpus is empty!")

    empty_streams = [sid for sid in STREAM_LABELS_HE if streams.get(sid, {}).get("total", 0) <= 0]
    if empty_streams:
        append_issues(
            [
                {
                    "stage": "corpus-coverage",
                    "issue_type": "empty_intellectual_stream",
                    "target_id": st,
                    "detail": f"Stream {st} has 0 indexed segments across segments + external_segments",
                    "dedup_key": f"corpus-coverage:empty_stream:{st}",
                }
                for st in empty_streams
            ]
        )
        print(f"CORPUS-COVERAGE CHECK FAILED: Empty streams {empty_streams}")
        return 2

    print(
        f"CORPUS-COVERAGE CHECK PASSED! segments={tot['segments']:,}, "
        f"external_deduped={tot['external_segments_deduped']:,}, "
        f"sm_corpus={tot['shem_mishmuel_corpus']:,}, cocitations={tot['cocitations']:,}, "
        f"streams={len(streams)}/{len(STREAM_LABELS_HE)}, fts_dups=0, steinsaltz=0"
    )
    return 0


def _check_generic_blind_stage(
    run_dir: Path,
    *,
    stage_name: str,
    key_rel: str,
    verdicts_rel: str,
    verdict_pattern: str,
    model_cls: type[Any],
    ack_red_flags: bool = False,
    require_decoys: bool = True,
) -> int:
    """Verify Canary gate + verdict completeness + red-flag thresholds for expounder/Phase 2/cross-year blind stages."""
    from smlib.blind import load_typed_verdicts_map
    from smlib.io import read_json

    key_path = run_dir / key_rel
    if not key_path.is_file():
        print(f"SKIP: {stage_name} key not present at {key_path}")
        return 0
    key_raw = read_json(key_path)
    raw_entries = key_raw.get("entries") or key_raw.get("items") or []
    entry_pairs: list[tuple[str, dict[str, Any]]] = []
    if isinstance(raw_entries, dict):
        for ek, ev in sorted(raw_entries.items()):
            if isinstance(ev, dict):
                entry_pairs.append((str(ev.get("blind_id") or ev.get("bid") or ek), ev))
    elif isinstance(raw_entries, list):
        entry_pairs.extend(
            (str(ev.get("blind_id") or ev.get("bid") or ""), ev) for ev in raw_entries if isinstance(ev, dict)
        )
    verdicts_dir = run_dir / verdicts_rel
    verdicts = (
        load_typed_verdicts_map(verdicts_dir, model_cls, pattern=verdict_pattern) if verdicts_dir.is_dir() else {}
    )

    missing_real: list[str] = []
    missing_canary: list[str] = []
    giveaway_ids: list[str] = []
    total_decoys = 0
    false_accepts = 0
    accepted = 0
    rejected = 0
    for bid, ent in entry_pairs:
        if not bid:
            continue
        low_bid = bid.lower()
        if "canary" in low_bid or "decoy" in low_bid:
            giveaway_ids.append(bid)
        is_can = bool(ent.get("is_canary"))
        v_obj = verdicts.get(bid)
        if v_obj is None:
            if is_can:
                missing_canary.append(bid)
            else:
                missing_real.append(bid)
            continue
        is_acc = bool(getattr(v_obj, "accepted", getattr(v_obj, "is_accepted", getattr(v_obj, "pass_to_s2", False))))
        if is_can:
            total_decoys += 1
            is_false_acc = bool(getattr(v_obj, "is_canary_false_accept", is_acc))
            if is_false_acc:
                false_accepts += 1
        elif is_acc:
            accepted += 1
        else:
            rejected += 1

    errors: list[str] = []
    if giveaway_ids:
        errors.append(f"Blind key contains leaked giveaway ID(s): {giveaway_ids[:5]}")
    if require_decoys and entry_pairs and total_decoys == 0 and not missing_canary:
        errors.append(f"Non-empty blind stage {stage_name} has zero Canary decoys")
    if missing_canary:
        errors.append(f"Missing {len(missing_canary)} Canary decoy verdict(s): {missing_canary[:5]}")
    if missing_real:
        errors.append(f"Missing {len(missing_real)} real verdict(s): {missing_real[:5]}")
    canary_rate = (false_accepts / total_decoys) if total_decoys else 0.0
    if total_decoys > 0 and canary_rate >= 0.03:
        errors.append(f"Canary decoy false-accept rate {false_accepts}/{total_decoys} ({canary_rate:.1%}) >= 3%")

    base_rc = (
        3
        if (
            giveaway_ids
            or (require_decoys and entry_pairs and total_decoys == 0 and not missing_canary)
            or (total_decoys > 0 and canary_rate >= 0.03)
        )
        else (2 if (missing_canary or missing_real) else 0)
    )
    rf_rc = _finalize_stage_red_flags(
        stage_name,
        run_dir,
        errors=errors,
        total_items=len(entry_pairs),
        accepted_count=accepted,
        rejected_count=rejected,
        canary_false_accepts=false_accepts,
        canary_total=total_decoys,
        ack_red_flags=ack_red_flags,
        base_rc=base_rc,
    )
    if rf_rc != 0:
        if errors and not (run_dir / "red_flag_pause.json").is_file():
            for err in errors:
                print(f"{stage_name.upper()} FAIL: {err}")
        return rf_rc
    print(
        f"{stage_name.upper()} PASSED! accepted={accepted}, rejected={rejected}, decoys={false_accepts}/{total_decoys}"
    )
    return 0


def check_phase2_blind_stage(run_dir: Path, *, ack_red_flags: bool = False) -> int:
    from smlib.schemas import (
        CorrespondenceBlindVerdict,
        ExpounderV2BlindVerdict,
        GirsaVariantBlindVerdict,
        ImplicitAllusionBlindVerdict,
    )

    task_models: tuple[tuple[str, type[Any]], ...] = (
        ("expounders2", ExpounderV2BlindVerdict),
        ("girsa_diff", GirsaVariantBlindVerdict),
        ("scite_allusions", ImplicitAllusionBlindVerdict),
        ("correspondences", CorrespondenceBlindVerdict),
    )
    worst_rc = 0
    for task, m_cls in task_models:
        rc = _check_generic_blind_stage(
            run_dir,
            stage_name=f"phase2-blind:{task}",
            key_rel=f"phase2_apparatus/{task}/blind_key.json",
            verdicts_rel=f"phase2_apparatus/{task}/verdicts",
            verdict_pattern="*verdict_*.json",
            model_cls=m_cls,
            ack_red_flags=ack_red_flags,
        )
        if rc != 0:
            worst_rc = max(worst_rc, rc)
    return worst_rc


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify stage outputs, build retry batches & log failures")
    ap.add_argument(
        "--stage",
        required=True,
        choices=[
            "ingest",
            "split",
            "author",
            "blind",
            "parallel-author",
            "parallel-blind-s1",
            "parallel-blind",
            "vague-author",
            "vague-blind",
            "selfref-author",
            "selfref-blind",
            "typo-triage",
            "typo-blind",
            "expounder-s1",
            "expounder-s2",
            "phase2-blind",
            "cross-year-blind",
            "post-merge",
            "corpus-coverage",
        ],
    )
    ap.add_argument("--run-dir", default=None, help="Path to local_db/runs/<run_id>")
    ap.add_argument(
        "--ack-red-flags",
        action="store_true",
        help="Allow proceeding past a red-flag pause ONLY after investigating and fixing the root cause",
    )
    args = ap.parse_args()

    if (
        args.stage
        in (
            "ingest",
            "split",
            "author",
            "blind",
            "parallel-author",
            "parallel-blind-s1",
            "parallel-blind",
            "vague-author",
            "vague-blind",
            "selfref-author",
            "selfref-blind",
            "typo-triage",
            "typo-blind",
            "expounder-s1",
            "expounder-s2",
            "phase2-blind",
            "cross-year-blind",
        )
        and not args.run_dir
    ):
        ap.error(f"--run-dir is required for --stage {args.stage}")

    if args.stage == "corpus-coverage":
        return check_corpus_coverage_stage()

    if args.stage == "ingest":
        return check_ingest_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "split":
        import maamar_splitter as ms

        return ms.verify_split_outputs(Path(args.run_dir))
    if args.stage == "author":
        return check_author_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "blind":
        return check_blind_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "parallel-author":
        return check_parallel_author_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "parallel-blind-s1":
        return check_parallel_blind_s1_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "parallel-blind":
        return check_parallel_blind_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "vague-author":
        return check_vague_author_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "vague-blind":
        return check_vague_blind_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "selfref-author":
        return check_selfref_author_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "selfref-blind":
        return check_selfref_blind_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "typo-triage":
        return check_typo_triage_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "typo-blind":
        return check_typo_blind_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "expounder-s1":
        from smlib.schemas import ExpounderStage1Verdict

        return _check_generic_blind_stage(
            Path(args.run_dir),
            stage_name="expounder-s1",
            key_rel="expounder_s1_manifest.json",
            verdicts_rel="exp_s1_verdicts",
            verdict_pattern="es1verdict_*.json",
            model_cls=ExpounderStage1Verdict,
            ack_red_flags=args.ack_red_flags,
            require_decoys=False,
        )
    if args.stage == "expounder-s2":
        from smlib.schemas import ExpounderStage2Verdict

        return _check_generic_blind_stage(
            Path(args.run_dir),
            stage_name="expounder-s2",
            key_rel="expounder_internal_key.json",
            verdicts_rel="exp_s2_verdicts",
            verdict_pattern="es2verdict_*.json",
            model_cls=ExpounderStage2Verdict,
            ack_red_flags=args.ack_red_flags,
        )
    if args.stage == "phase2-blind":
        return check_phase2_blind_stage(Path(args.run_dir), ack_red_flags=args.ack_red_flags)
    if args.stage == "cross-year-blind":
        from smlib.schemas import CrossYearBlindVerdict

        return _check_generic_blind_stage(
            Path(args.run_dir),
            stage_name="cross-year-blind",
            key_rel="cross_year_blind/cy_blind_key.json",
            verdicts_rel="cross_year_blind/verdicts",
            verdict_pattern="cyverdict_*.json",
            model_cls=CrossYearBlindVerdict,
            ack_red_flags=args.ack_red_flags,
        )
    return scan_post_merge(
        Path(args.run_dir) if args.run_dir else None,
        ack_red_flags=args.ack_red_flags,
    )


if __name__ == "__main__":
    sys.exit(main())
