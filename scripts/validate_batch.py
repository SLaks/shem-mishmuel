#!/usr/bin/env python3
"""
Single-Command Batch Self-Validator for Shem MiShmuel Worker Subagents.

Replaces ad-hoc inline PowerShell Python validation scripts with a fast,
stdlib-only CLI validator covering every subagent batch stage.

Usage:
  python scripts/validate_batch.py --kind <split|option_c|parallel|parallel_blind|blind|vague_author|vague_blind> --in <batch.json> --out <output.json>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from collections.abc import Callable, Sequence
from typing import Any, TypeGuard

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import gloss_filter as gf
import nikud_aligner as na
import rashei_tevos_resolver as rtr
from smlib.adaptive_patterns import load_effective_pattern_tuple_from_disk
from smlib.adaptive_learning import is_plausible_rt_expansion
from smlib.blind import try_parse_verdict
from smlib.catalog import VALID_RELS, VALID_ROLES
from smlib.hebrew_norm import norm_search_text
from smlib.hebrew_text import DIACRITICS_RE, is_valid_unpointed_he, strip_diacritics
from smlib.io import ensure_utf8_stdio
from smlib.schemas import (
    BlindCitationVerdict,
    JsonObject,
    CorrespondenceBlindVerdict,
    CrossYearBlindVerdict,
    CueAuthorDecision,
    ExpounderStage1Verdict,
    ExpounderStage2Verdict,
    ExpounderV2BlindVerdict,
    GirsaVariantBlindVerdict,
    HydeExpansionDecision,
    ImplicitAllusionBlindVerdict,
    OptionCBlindVerdict,
    ParallelBlindVerdict,
    ParallelScores,
    RTDisambiguationDecision,
    SelfRefAuthorDecision,
    SelfRefBlindVerdict,
    TypoBlindVerdict,
    TypoTriageVerdict,
    VagueAuthorDecision,
    extract_raw_verdict_fields,
)

NIKUD_RE = DIACRITICS_RE
ASCII_ALPHA_RE = re.compile(r"[A-Za-z]")
HEB_CHAR_RE = re.compile(r"[\u05D0-\u05EA]")

VALID_MODES = {"direct_quote", "paraphrase", "explicit_locus", "implicit_allusion", "composite_quote"}
VALID_TYPO_KINDS = {
    "ocr_letter_swap",
    "missing_or_extra_letter",
    "joined_or_split_word",
    "wrong_word_print",
    "citation_ref_typo",
    "stray_char",
    "dittography",
}
FORBIDDEN_BIUR_KEYS = ("b", "w", "biur_he", "elucidation_woven_he")


def _is_valid_unpointed_he(text: Any, min_len: int = 4, max_len: int | None = 140) -> bool:
    return is_valid_unpointed_he(text, min_len=min_len, max_len=max_len)


def _word_count(text: Any) -> int:
    return len(str(text or "").strip().split())


def _is_int(val: Any) -> TypeGuard[int]:
    return isinstance(val, int) and not isinstance(val, bool)


def _load_json_list(path: Path, wrapper_key: str | None = None) -> tuple[list[object] | None, str | None]:
    if not path.exists():
        return None, f"File does not exist: {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"Invalid JSON in {path}: {exc}"
    if isinstance(data, list):
        return data, None
    if wrapper_key and isinstance(data, dict) and isinstance(data.get(wrapper_key), list):
        return data[wrapper_key], None
    expected = f"JSON array or object with '{wrapper_key}' list" if wrapper_key else "top-level JSON array"
    return None, f"Expected {expected} in {path}, got {type(data).__name__}"


def _check_id_parity(
    expected_ids: list[str],
    out_items: Sequence[object],
    id_getter: Callable[[JsonObject], object],
    label: str,
    errors: list[str],
) -> dict[str, JsonObject]:
    out_map: dict[str, JsonObject] = {}
    for idx, item in enumerate(out_items):
        if not isinstance(item, dict):
            errors.append(f"[{label}#{idx}] Output element must be a JSON object, got {type(item).__name__}")
            continue
        item_id = id_getter(item)
        if not isinstance(item_id, str) or not item_id.strip():
            errors.append(f"[{label}#{idx}] Missing or empty ID field")
            continue
        if item_id in out_map:
            errors.append(f"[{item_id}] Duplicate ID in output")
            continue
        out_map[item_id] = item

    exp_set = set(expected_ids)
    out_set = set(out_map.keys())
    missing = [eid for eid in expected_ids if eid not in out_set]
    extra = sorted(out_set - exp_set)
    if missing:
        errors.append(f"[IDs] Missing {len(missing)} expected item(s): {', '.join(missing[:10])}")
    if extra:
        errors.append(f"[IDs] Unexpected {len(extra)} extra item(s): {', '.join(extra[:10])}")
    return out_map


def validate_split(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_k = {it["k"]: it for it in in_items if isinstance(it, dict) and it.get("k")}
    out_by_k = _check_id_parity(
        list(exp_by_k.keys()), out_items, lambda x: x.get("k") or x.get("chapter_key"), "split", errors
    )

    for k, src in exp_by_k.items():
        out = out_by_k.get(k)
        if not out:
            continue
        b_start = int(src["body_start"])
        last_s = int(src["last_seg"])
        grps = out.get("groups")
        if not isinstance(grps, list) or not grps:
            errors.append(f"[{k}] 'groups' must be a non-empty list of [start, end] pairs")
            continue
        expected_next = b_start
        bad = False
        for gi, g in enumerate(grps):
            if not isinstance(g, list) or len(g) != 2 or not (_is_int(g[0]) and _is_int(g[1])):
                errors.append(f"[{k}] group[{gi}] must be [int, int], got {g!r}")
                bad = True
                break
            gs, ge = g
            if gs != expected_next:
                errors.append(f"[{k}] Gap or overlap at group[{gi}]: expected {expected_next}, got {gs}")
                bad = True
                break
            if ge < gs or ge > last_s:
                errors.append(f"[{k}] Invalid group end at group[{gi}]: {g!r} (max {last_s})")
                bad = True
                break
            expected_next = ge + 1
        if not bad and expected_next != last_s + 1:
            errors.append(f"[{k}] Incomplete tail: ended at {expected_next - 1}, expected {last_s}")

    return len(exp_by_k), errors, warnings


def _validate_claim_he(
    val: Any,
    bid: str,
    field_label: str,
    errors: list[str],
    warnings: list[str],
    *,
    max_len: int | None = None,
    warn_range: tuple[int, int] | None = None,
) -> None:
    s = str(val or "").strip()
    if not _is_valid_unpointed_he(s, min_len=8, max_len=max_len):
        errors.append(f"[{bid}] Invalid, short, pointed, or ASCII {field_label}")
    elif warn_range is not None:
        wc = _word_count(s)
        lo, hi = warn_range
        if not (lo <= wc <= hi):
            warnings.append(f"[{bid}] {field_label} is {wc} words (target {lo}-{hi})")


def _has_forbidden_nikud_marks(pointed: str, base_he: str) -> str | None:
    new_meta = set(na.CANTILLATION_AND_META_RE.findall(pointed)) - set(na.CANTILLATION_AND_META_RE.findall(base_he))
    if new_meta:
        codes = ", ".join(f"U+{ord(ch):04X}" for ch in sorted(new_meta))
        return f"Stray cantillation/meta mark(s): {codes}"
    if _has_double_vowel_mark(pointed):
        return "Multiple vowel marks on single consonant"
    return None


def _reconstruct_option_c_seg_texts(seg_in: JsonObject) -> tuple[list[str], int | None]:
    """Return `(candidate_raw_forms, token_count_if_toks)` for verbatim gloss checks."""
    if isinstance(seg_in.get("txt"), str):
        txt = seg_in["txt"]
        import citation_zone_matcher as czm

        return [txt], len(czm.tokenize_raw(txt))
    if isinstance(seg_in.get("subs"), list):
        sub_parts = [str(sub[1]) for sub in seg_in["subs"] if isinstance(sub, list) and len(sub) >= 2]
        forms = list(sub_parts)
        if sub_parts:
            forms.append(" ".join(sub_parts))
            forms.append("".join(sub_parts))
        return forms, None
    if isinstance(seg_in.get("toks"), str):
        toks_raw: list[str] = []
        for tok in seg_in["toks"].split():
            if ":" in tok:
                _idx_s, w_raw = tok.split(":", 1)
                toks_raw.append(w_raw)
            else:
                toks_raw.append(tok)
        joined = " ".join(toks_raw)
        return [joined], len(toks_raw)
    return [], None


def validate_option_c(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {it["id"]: it for it in in_items if isinstance(it, dict) and it.get("id")}
    out_by_id = _check_id_parity(
        list(exp_by_id.keys()), out_items, lambda x: x.get("id") or x.get("maamar_id"), "option_c", errors
    )

    for mid, src in exp_by_id.items():
        out = out_by_id.get(mid)
        if not out:
            continue

        errors.extend(f"[{mid}] Forbidden legacy field '{fk}' at top level" for fk in FORBIDDEN_BIUR_KEYS if fk in out)

        mode = src.get("mode", "full")
        if mode == "full":
            hdr = (out.get("hdr") or out.get("header_he") or "").strip()
            if not _is_valid_unpointed_he(hdr, min_len=8, max_len=160):
                errors.append(f"[{mid}] Invalid/short/vocalized hdr ({len(hdr)} chars)")

            sub_hdr = out.get("sub") or out.get("subtitle_he")
            if (
                sub_hdr is not None
                and str(sub_hdr).strip()
                and not _is_valid_unpointed_he(str(sub_hdr), min_len=4, max_len=200)
            ):
                errors.append(f"[{mid}] Invalid sub/subtitle_he (contains nikud or ASCII)")

            mavo = out.get("mavo")
            if not isinstance(mavo, dict):
                errors.append(f"[{mid}] Missing 'mavo' object")
            else:
                msum = (mavo.get("sum") or mavo.get("summary_he") or "").strip()
                yesod = mavo.get("yesod") or mavo.get("core_yesod") or {}
                yst = (yesod.get("st") or yesod.get("statement_he") or "").strip() if isinstance(yesod, dict) else ""
                avd = (mavo.get("avodah") or mavo.get("avodah_takeaway_he") or "").strip()
                k_list = mavo.get("k") if "k" in mavo else mavo.get("kushyos")

                if not _is_valid_unpointed_he(msum, min_len=30, max_len=None):
                    errors.append(f"[{mid}] Invalid or short mavo.sum (< 30 chars, nikud, or ASCII)")
                if not _is_valid_unpointed_he(yst, min_len=20, max_len=None):
                    errors.append(f"[{mid}] Invalid or short mavo.yesod.st (< 20 chars, nikud, or ASCII)")
                if not _is_valid_unpointed_he(avd, min_len=15, max_len=None):
                    errors.append(f"[{mid}] Invalid or short mavo.avodah (< 15 chars, nikud, or ASCII)")
                body_count = sum(1 for s in src.get("segs", []) if not s.get("hdr_only"))
                if k_list is not None:
                    if not isinstance(k_list, list):
                        errors.append(f"[{mid}] mavo.k must be a list")
                    else:
                        if body_count >= 2 and not k_list:
                            errors.append(f"[{mid}] Missing non-empty mavo.k (kushyos) on multi-segment maamar")
                        for ki, kitem in enumerate(k_list):
                            if not isinstance(kitem, dict):
                                errors.append(f"[{mid}] mavo.k[{ki}] must be an object")
                                break
                            kq = (kitem.get("q") or kitem.get("question_he") or "").strip()
                            if not _is_valid_unpointed_he(kq, min_len=6, max_len=None):
                                errors.append(f"[{mid}] Invalid/short/pointed mavo.k[{ki}].q")
                                break
                            klbl = kitem.get("lbl") or kitem.get("label_he")
                            if (
                                klbl is not None
                                and str(klbl).strip()
                                and not _is_valid_unpointed_he(str(klbl), min_len=2, max_len=120)
                            ):
                                errors.append(f"[{mid}] Invalid/pointed mavo.k[{ki}].lbl")
                                break
                elif body_count >= 2:
                    errors.append(f"[{mid}] Missing non-empty mavo.k (kushyos) on multi-segment maamar")

            tops = out.get("tops") if "tops" in out else out.get("topics")
            if not isinstance(tops, list) or not tops:
                errors.append(f"[{mid}] Missing non-empty 'tops' list")
            else:
                for ti, tp in enumerate(tops):
                    if not isinstance(tp, dict):
                        errors.append(f"[{mid}] tops[{ti}] must be an object")
                        break
                    term = (tp.get("term") or tp.get("term_he") or "").strip()
                    if not _is_valid_unpointed_he(term, min_len=2, max_len=100) or _word_count(term) > 6:
                        errors.append(f"[{mid}] Invalid or overlong tops[{ti}].term ({term!r})")
                        break

            c_pars = src.get("c_pars") or []
            allowed_cids = {str(p.get("cid")) for p in c_pars if p.get("cid")}
            allowed_srefs = {str(p.get("sref")) for p in c_pars if p.get("sref")}
            pars_out = out.get("pars") if "pars" in out else out.get("selected_parallels")
            if pars_out is not None or c_pars:
                if not isinstance(pars_out, list):
                    errors.append(f"[{mid}] 'pars' must be a list")
                else:
                    seen_p_cids: set[str] = set()
                    seen_p_srefs: set[str] = set()
                    for pi, sp in enumerate(pars_out):
                        if not isinstance(sp, dict):
                            errors.append(f"[{mid}] pars[{pi}] must be an object")
                            continue
                        cid = str(sp.get("cid") or "")
                        sref = str(sp.get("sref") or sp.get("sefaria_ref") or "")
                        if (
                            (not cid and not sref)
                            or (cid and cid not in allowed_cids)
                            or (sref and sref not in allowed_srefs)
                        ):
                            errors.append(
                                f"[{mid}] Hallucinated parallel ref/cid in pars[{pi}]: cid={cid!r}, sref={sref!r}"
                            )
                        if cid:
                            if cid in seen_p_cids:
                                errors.append(f"[{mid}] Duplicate parallel cid {cid!r} in pars[{pi}]")
                            seen_p_cids.add(cid)
                        if sref:
                            if sref in seen_p_srefs:
                                errors.append(f"[{mid}] Duplicate parallel sref {sref!r} in pars[{pi}]")
                            seen_p_srefs.add(sref)
                        tier = sp.get("tier", "iyun")
                        if tier not in ("iyun", "ayen_od"):
                            errors.append(f"[{mid}] Invalid parallel tier {tier!r} in pars[{pi}]")
                        elif tier == "iyun":
                            gq = (sp.get("gq") or sp.get("guiding_question_he") or "").strip()
                            if not _is_valid_unpointed_he(gq, min_len=8, max_len=None):
                                errors.append(f"[{mid}] Missing/invalid gq on iyun parallel pars[{pi}]")
                        else:
                            note = (sp.get("note") or sp.get("one_line_note_he") or "").strip()
                            if not _is_valid_unpointed_he(note, min_len=8, max_len=None):
                                errors.append(f"[{mid}] Missing/invalid note on ayen_od parallel pars[{pi}]")
                        rel = sp.get("rel") or sp.get("relationship_type") or "parallel_synthesis"
                        if rel not in VALID_RELS:
                            errors.append(f"[{mid}] Invalid parallel rel {rel!r} in pars[{pi}]")
                        fn = (sp.get("fn") or sp.get("footnote_he") or "").strip()
                        if not _is_valid_unpointed_he(fn, min_len=20, max_len=None):
                            errors.append(f"[{mid}] Invalid/short fn on pars[{pi}]")

        segs_out = out.get("segs") if "segs" in out else out.get("segments_biur")
        if not isinstance(segs_out, list):
            errors.append(f"[{mid}] Missing 'segs' list")
            continue
        by_s: dict[int, JsonObject] = {}
        for x in segs_out:
            if not isinstance(x, dict):
                errors.append(f"[{mid}] Each segment entry must be an object")
                continue
            s_raw = x.get("s") if "s" in x else x.get("seg_index")
            if not _is_int(s_raw):
                errors.append(f"[{mid}] Segment entry missing integer 's': {s_raw!r}")
                continue
            s_key = int(s_raw)
            if s_key in by_s:
                errors.append(f"[{mid}] Duplicate segment s={s_key}")
                continue
            by_s[s_key] = x
        seen_gl_keys: set[str] = set()
        rt_cache_by_form: dict[str, list[JsonObject]] = {}

        for seg_in in src.get("segs", []):
            s_i = int(seg_in["s"])
            is_hdr = bool(seg_in.get("hdr_only"))
            seg_out = by_s.get(s_i)
            if not seg_out:
                if is_hdr and mode == "delta_gloss":
                    continue
                errors.append(f"[{mid}:seg{s_i}] Missing segment in output")
                continue

            errors.extend(
                f"[{mid}:seg{s_i}] Forbidden legacy field '{fk}'" for fk in FORBIDDEN_BIUR_KEYS if fk in seg_out
            )

            if mode == "full":
                role = seg_out.get("r") or seg_out.get("discourse_role")
                if is_hdr and role != "year_header":
                    errors.append(f"[{mid}:seg{s_i}] Header-only segment must have r='year_header', got {role!r}")
                elif role not in VALID_ROLES:
                    errors.append(f"[{mid}:seg{s_i}] Invalid discourse role {role!r}")

            raw_forms, tok_count = _reconstruct_option_c_seg_texts(seg_in)
            if not is_hdr:
                step = (seg_out.get("step") or seg_out.get("step_he") or "").strip()
                if not _is_valid_unpointed_he(step, min_len=4, max_len=140) or any(
                    step == rf.strip() for rf in raw_forms
                ):
                    errors.append(f"[{mid}:seg{s_i}] Missing, vocalized, ASCII, or verbatim step")
                elif _word_count(step) > 15:
                    warnings.append(f"[{mid}:seg{s_i}] step is {_word_count(step)} words (target 4-12)")

                subs_in = seg_in.get("subs")
                if isinstance(subs_in, list) and len(subs_in) >= 2:
                    sub_steps = seg_out.get("sub_steps")
                    if not isinstance(sub_steps, list) or len(sub_steps) != len(subs_in):
                        errors.append(f"[{mid}:seg{s_i}] sub_steps must have length {len(subs_in)}")
                    elif any(not _is_valid_unpointed_he(ss, min_len=4, max_len=140) for ss in sub_steps):
                        errors.append(f"[{mid}:seg{s_i}] Invalid/vocalized item inside sub_steps")
                elif "splits" in seg_out and seg_out["splits"] is not None:
                    splits = seg_out["splits"]
                    if not isinstance(splits, list):
                        errors.append(f"[{mid}:seg{s_i}] splits must be a list of ints")
                    elif splits:
                        prev_sp = 0
                        bad_split = False
                        for sp in splits:
                            if not _is_int(sp) or sp <= prev_sp or (tok_count is not None and sp >= tok_count):
                                errors.append(f"[{mid}:seg{s_i}] Invalid split boundary {sp!r} (tok_count={tok_count})")
                                bad_split = True
                                break
                            prev_sp = sp
                        if not bad_split:
                            sub_steps = seg_out.get("sub_steps")
                            if not isinstance(sub_steps, list) or len(sub_steps) != len(splits) + 1:
                                errors.append(
                                    f"[{mid}:seg{s_i}] sub_steps must have length {len(splits) + 1} matching splits"
                                )
                            elif any(not _is_valid_unpointed_he(ss, min_len=4, max_len=140) for ss in sub_steps):
                                errors.append(f"[{mid}:seg{s_i}] Invalid/vocalized item inside sub_steps")

            gl_list = seg_out.get("gl")
            if gl_list is not None:
                if not isinstance(gl_list, list) or len(gl_list) > 4:
                    errors.append(f"[{mid}:seg{s_i}] gl must be a list of <= 4 glosses")
                else:
                    seen_gl_spans_seg: list[tuple[int, int]] = []
                    for gi, git in enumerate(gl_list):
                        if isinstance(git, list) and len(git) >= 2:
                            ph, gtxt = str(git[0]), str(git[1])
                        elif isinstance(git, dict):
                            ph, gtxt = str(git.get("phrase_he") or ""), str(git.get("gloss_he") or "")
                        else:
                            errors.append(f"[{mid}:seg{s_i}] gl[{gi}] must be [phrase, gloss]")
                            break
                        if not ph or (raw_forms and not any(ph in rf for rf in raw_forms)):
                            errors.append(
                                f"[{mid}:seg{s_i}] gl[{gi}] phrase not found verbatim in segment: {ph[:30]!r}"
                            )
                        elif not _is_valid_unpointed_he(gtxt, min_len=3, max_len=140):
                            errors.append(
                                f"[{mid}:seg{s_i}] gl[{gi}] gloss explanation must be 3..140 unpointed Hebrew chars"
                            )
                        else:
                            rf_match = next((rf for rf in raw_forms if ph in rf), None)
                            if rf_match is not None:
                                gs_pos = rf_match.find(ph)
                                ge_pos = gs_pos + len(ph)
                                if rf_match not in rt_cache_by_form:
                                    rt_cache_by_form[rf_match] = rtr.extract_rashei_tevos(
                                        rf_match, contextual_overrides={}
                                    )
                                rt_spans = rt_cache_by_form[rf_match]
                                gl_reasons = gf.check_gloss_quality(rf_match, gs_pos, ge_pos, ph, gtxt, rt_spans)
                                if gl_reasons:
                                    errors.append(
                                        f"[{mid}:seg{s_i}] gl[{gi}] mirrors/overlaps rashei_tevos ({', '.join(gl_reasons)}): {ph!r}"
                                    )
                                if any(not (ge_pos <= os_p or gs_pos >= oe_p) for os_p, oe_p in seen_gl_spans_seg):
                                    errors.append(
                                        f"[{mid}:seg{s_i}] gl[{gi}] phrase span [{gs_pos}:{ge_pos}] overlaps earlier gloss in segment"
                                    )
                                seen_gl_spans_seg.append((gs_pos, ge_pos))
                            pkey = gf.normalize_gloss_phrase_key(ph)
                            if pkey and pkey in seen_gl_keys:
                                errors.append(f"[{mid}:seg{s_i}] gl[{gi}] duplicate gloss phrase in maamar: {ph!r}")
                            elif pkey:
                                seen_gl_keys.add(pkey)

    return len(exp_by_id), errors, warnings


def validate_parallel(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {it["id"]: it for it in in_items if isinstance(it, dict) and it.get("id")}
    out_by_id = _check_id_parity(
        list(exp_by_id.keys()), out_items, lambda x: x.get("id") or x.get("maamar_id"), "parallel", errors
    )

    for mid, src in exp_by_id.items():
        out = out_by_id.get(mid)
        if not out:
            continue
        cands = src.get("cands") or []
        allowed_cids = {str(c.get("cid")) for c in cands if c.get("cid")}
        pars = out.get("pars")
        if not isinstance(pars, list):
            errors.append(f"[{mid}] Missing 'pars' list")
            continue
        if cands and not pars:
            errors.append(f"[{mid}] 'pars' is empty despite {len(cands)} candidate(s)")
            continue
        seen_cids: set[str] = set()
        dh_counts: Counter[str] = Counter()
        segs_by_idx_in: dict[int, str] = {
            int(s.get("seg_index") or s.get("s") or 0): str(s.get("source_raw") or s.get("txt") or "")
            for s in (src.get("segments") or [])
            if isinstance(s, dict)
        }
        iyun_n = 0
        ayen_n = 0
        for pi, sp in enumerate(pars):
            if not isinstance(sp, dict):
                errors.append(f"[{mid}] pars[{pi}] must be an object")
                continue
            cid = str(sp.get("cid") or "")
            if cid not in allowed_cids:
                errors.append(f"[{mid}] Hallucinated cid {cid!r} not in input cands")
            elif cid in seen_cids:
                errors.append(f"[{mid}] Duplicate cid {cid!r}")
            seen_cids.add(cid)

            dh_val = str(sp.get("dh") or sp.get("dibur_hamatchil_he") or "").strip()
            if dh_val:
                dh_counts[dh_val] += 1
                s_idx_raw = sp.get("s") if sp.get("s") is not None else sp.get("seg_index")
                if s_idx_raw is not None:
                    try:
                        s_idx_int = int(s_idx_raw)
                    except (TypeError, ValueError):
                        errors.append(f"[{mid}:{cid}] Invalid seg_index {s_idx_raw!r} on parallel")
                        s_idx_int = None
                    if s_idx_int is not None and s_idx_int in segs_by_idx_in:
                        seg_txt = segs_by_idx_in[s_idx_int]
                        if seg_txt:
                            seg_toks = {t for t in norm_search_text(seg_txt).split() if len(t) >= 2}
                            dh_toks = [t for t in norm_search_text(dh_val).split() if len(t) >= 2]
                            if dh_toks and (sum(1 for t in dh_toks if t in seg_toks) / len(dh_toks)) < 0.5:
                                errors.append(f"[{mid}:{cid}] dh {dh_val!r} not anchored in seg {s_idx_int}")

            tier = sp.get("tier")
            if tier not in ("iyun", "ayen_od"):
                errors.append(f"[{mid}:{cid}] Invalid tier {tier!r}")
            elif tier == "iyun":
                iyun_n += 1
                gq = (sp.get("gq") or "").strip()
                if not _is_valid_unpointed_he(gq, min_len=8, max_len=None):
                    errors.append(f"[{mid}:{cid}] Missing/invalid gq on iyun parallel")
            else:
                ayen_n += 1
                note = (sp.get("note") or "").strip()
                if not _is_valid_unpointed_he(note, min_len=8, max_len=None):
                    errors.append(f"[{mid}:{cid}] Missing/invalid note on ayen_od parallel")

            if sp.get("rel") not in VALID_RELS:
                errors.append(f"[{mid}:{cid}] Invalid rel {sp.get('rel')!r}")
            fn = (sp.get("fn") or "").strip()
            if not _is_valid_unpointed_he(fn, min_len=20, max_len=None):
                errors.append(f"[{mid}:{cid}] Short, vocalized, or non-Hebrew fn")

        for dh_k, dh_cnt in dh_counts.items():
            if dh_cnt >= 3:
                errors.append(f"[{mid}] Repeated dh {dh_k!r} used {dh_cnt} times (>= 3)")
        if iyun_n > 4:
            warnings.append(f"[{mid}] iyun count {iyun_n} > recommended max 4")
        if ayen_n > 6:
            warnings.append(f"[{mid}] ayen_od count {ayen_n} > recommended max 6")

    return len(exp_by_id), errors, warnings


def validate_parallel_blind(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids: list[str] = []
    for entry in in_items:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("items"), list):
            exp_ids.extend(str(sub["id"]) for sub in entry["items"] if isinstance(sub, dict) and sub.get("id"))
        elif entry.get("id"):
            exp_ids.append(str(entry["id"]))

    out_by_id = _check_id_parity(exp_ids, out_items, lambda x: x.get("id"), "parallel_blind", errors)

    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        pv_model, pv_err = try_parse_verdict(raw_v, ParallelBlindVerdict)
        if pv_model is not None:
            src_c = pv_model.src_claim_he
            tgt_c = pv_model.tgt_claim_he
            cd, tot = pv_model.scores.conceptual_depth, pv_model.scores.total
            score_ok = True
        else:
            _, src_c, tgt_c = extract_raw_verdict_fields(raw_v)
            sc_obj = raw_v.get("scores") if "scores" in raw_v else raw_v.get("sc")
            try:
                sc_model = ParallelScores.model_validate(sc_obj)
                cd, tot = sc_model.conceptual_depth, sc_model.total
                score_ok = True
            except Exception as exc:
                cd = tot = 0
                score_ok = False
                errors.append(f"[{bid}] Invalid parallel scores: {exc}")

        if not _is_valid_unpointed_he(src_c, min_len=6, max_len=None):
            errors.append(f"[{bid}] Invalid/short/vocalized src_claim_he")
        elif _word_count(src_c) > 24:
            warnings.append(f"[{bid}] src_claim_he has {_word_count(src_c)} words (target 8-18)")

        if not _is_valid_unpointed_he(tgt_c, min_len=6, max_len=None):
            errors.append(f"[{bid}] Invalid/short/vocalized tgt_claim_he")
        elif _word_count(tgt_c) > 24:
            warnings.append(f"[{bid}] tgt_claim_he has {_word_count(tgt_c)} words (target 8-18)")

        raw_notes = raw_v.get("notes")
        if raw_notes is not None:
            if not isinstance(raw_notes, str) or ASCII_ALPHA_RE.search(raw_notes):
                errors.append(f"[{bid}] notes must be a Hebrew string without ASCII letters")
            elif score_ok and (cd <= 1 or tot < 6) and _word_count(raw_notes) > 14:
                warnings.append(f"[{bid}] rejected item notes is {_word_count(raw_notes)} words (target <= 10)")

        if score_ok and pv_err:
            errors.append(f"[{bid}] Schema mismatch: {pv_err}")

    return len(exp_ids), errors, warnings


def validate_blind(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_cls: dict[str, str] = {}
    for env in in_items:
        if not isinstance(env, dict):
            continue
        for sub in env.get("items", []):
            if isinstance(sub, dict) and (sub.get("bid") or sub.get("blind_id")):
                bid = str(sub.get("bid") or sub.get("blind_id"))
                exp_cls[bid] = str(sub.get("cls") or "cit")

    out_by_id = _check_id_parity(
        list(exp_cls.keys()), out_items, lambda x: x.get("bid") or x.get("blind_id"), "blind", errors
    )

    for bid, cls in exp_cls.items():
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        norm_cls = "cit" if cls in ("cit", "citation") else "par"
        parsed_v, parse_err = try_parse_verdict({**raw_v, "cls": norm_cls}, OptionCBlindVerdict)
        if parsed_v is not None:
            src_c = parsed_v.src_claim_he
            tgt_c = parsed_v.tgt_claim_he
            verd = parsed_v.verdict
        else:
            verd, src_c, tgt_c = extract_raw_verdict_fields(raw_v)

        _validate_claim_he(src_c, bid, "src_claim", errors, warnings)
        _validate_claim_he(tgt_c, bid, "tgt_claim", errors, warnings)
        if norm_cls == "cit":
            if verd not in ("accepted", "accepted_with_girsa_note", "marked_unconfirmed", "rejected"):
                errors.append(f"[{bid}] Invalid citation verdict {verd!r}")
        else:
            if verd not in ("accepted", "rejected"):
                errors.append(f"[{bid}] Invalid parallel verdict {verd!r}")
            sc_raw = raw_v.get("sc") if "sc" in raw_v else raw_v.get("scores")
            if sc_raw is None:
                errors.append(f"[{bid}] Missing parallel scores ('sc' [3 ints] or complete 'scores' object)")
            else:
                try:
                    ParallelScores.model_validate(sc_raw)
                except Exception as exc:
                    errors.append(f"[{bid}] Invalid parallel scores: {exc}")
        if parse_err and not any(bid in e for e in errors):
            errors.append(f"[{bid}] Schema mismatch: {parse_err}")

    return len(exp_cls), errors, warnings


def validate_vague_author(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {str(it["vague_id"]): it for it in in_items if isinstance(it, dict) and it.get("vague_id")}

    expanded_out: list[JsonObject] = []
    for row in out_items:
        if not isinstance(row, dict):
            continue
        expanded_out.append(row)
        expanded_out.extend(
            {**row, "vague_id": str(mvid)}
            for mvid in (row.get("member_vague_ids") or [])
            if mvid and str(mvid) != str(row.get("vague_id")) and str(mvid) in exp_by_id
        )

    out_by_id = _check_id_parity(
        list(exp_by_id.keys()), expanded_out, lambda x: x.get("vague_id"), "vague_author", errors
    )

    for vid, src in exp_by_id.items():
        dec = out_by_id.get(vid)
        if not dec:
            continue
        parsed_dec, parse_err = try_parse_verdict(dec, VagueAuthorDecision)
        exp_members = [str(m) for m in (src.get("member_vague_ids") or []) if m]
        if len(exp_members) > 1:
            got_members = [str(m) for m in (dec.get("member_vague_ids") or []) if m]
            missing_members = [m for m in exp_members if m not in got_members]
            if missing_members:
                errors.append(f"[{vid}] Dropped member_vague_ids: {', '.join(missing_members)}")
        if parsed_dec is None:
            errors.append(f"[{vid}] Invalid vague author decision: {parse_err}")
            continue
        res = parsed_dec.resolution
        if res == "sefaria_match":
            sel = parsed_dec.selected_sefaria_ref
            allowed_refs = {str(c.get("sefaria_ref")) for c in src.get("candidates", []) if c.get("sefaria_ref")}
            if not sel:
                errors.append(f"[{vid}] Missing selected_sefaria_ref")
            elif sel not in allowed_refs:
                errors.append(f"[{vid}] selected_sefaria_ref {sel!r} not in input candidates")
            note = parsed_dec.attribution_note_he
            if len(note) < 8 or ASCII_ALPHA_RE.search(note):
                errors.append(f"[{vid}] Blank, short, or ASCII attribution_note_he")
            add_w = parsed_dec.additional_witnesses
            if len(add_w) > 7:
                errors.append(f"[{vid}] additional_witnesses must be a list of <= 7 objects")
            else:
                seen_w: set[str] = {sel} if sel else set()
                for wi, aw in enumerate(add_w, 1):
                    wref = aw.sefaria_ref
                    wnote = aw.note_he
                    if not wref or wref not in allowed_refs:
                        errors.append(f"[{vid}] additional_witnesses[{wi}] ref {wref!r} not in candidates")
                    elif wref in seen_w:
                        errors.append(f"[{vid}] duplicate additional_witnesses[{wi}] ref {wref!r}")
                    seen_w.add(wref)
                    if len(wnote) < 6 or ASCII_ALPHA_RE.search(wnote):
                        errors.append(f"[{vid}] additional_witnesses[{wi}] blank/short/ASCII note_he")
        elif res == "external_print":
            ext_t = parsed_dec.external_title_he
            note = parsed_dec.attribution_note_he
            if len(ext_t) < 3 or ASCII_ALPHA_RE.search(ext_t):
                errors.append(f"[{vid}] Blank, short, or ASCII external_title_he")
            if len(note) < 8 or ASCII_ALPHA_RE.search(note):
                errors.append(f"[{vid}] Blank, short, or ASCII attribution_note_he")

    return len(exp_by_id), errors, warnings


def validate_vague_blind(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids = [str(it["blind_id"]) for it in in_items if isinstance(it, dict) and it.get("blind_id")]
    out_by_id = _check_id_parity(exp_ids, out_items, lambda x: x.get("blind_id") or x.get("bid"), "vague_blind", errors)

    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, BlindCitationVerdict)
        if parsed_v is not None:
            _validate_claim_he(parsed_v.src_claim_he, bid, "independent_source_claim_he", errors, warnings)
            _validate_claim_he(parsed_v.tgt_claim_he, bid, "independent_target_claim_he", errors, warnings)
        else:
            errors.append(f"[{bid}] Invalid vague blind verdict: {parse_err}")

    return len(exp_ids), errors, warnings


def validate_cue_author(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {str(it["cue_id"]): it for it in in_items if isinstance(it, dict) and it.get("cue_id")}
    out_by_id = _check_id_parity(list(exp_by_id.keys()), out_items, lambda x: x.get("cue_id"), "cue_author", errors)

    for cid, src in exp_by_id.items():
        dec = out_by_id.get(cid)
        if not dec:
            continue
        parsed_dec, parse_err = try_parse_verdict(dec, CueAuthorDecision)
        if parsed_dec is None:
            errors.append(f"[{cid}] Invalid cue author decision: {parse_err}")
            continue
        res = parsed_dec.resolution
        toks = src.get("tokens") or []
        max_w = max(0, len(toks) - 1)
        if res in ("sefaria_match", "external_print"):
            w0 = parsed_dec.w_start
            w1 = parsed_dec.w_end
            if not _is_int(w0) or not _is_int(w1) or w0 < 0 or w1 < w0 or w1 > max_w:
                errors.append(f"[{cid}] Invalid token span w_start={w0!r}, w_end={w1!r} (max {max_w})")
        if res == "sefaria_match":
            sel = parsed_dec.selected_sefaria_ref
            allowed_refs = {str(c.get("sefaria_ref")) for c in src.get("candidates", []) if c.get("sefaria_ref")}
            if not sel:
                errors.append(f"[{cid}] Missing selected_sefaria_ref")
            elif sel not in allowed_refs:
                errors.append(f"[{cid}] selected_sefaria_ref {sel!r} not in input candidates")
        elif res == "external_print":
            ext_t = parsed_dec.external_title_he
            if len(ext_t) < 2 or ASCII_ALPHA_RE.search(ext_t) or not HEB_CHAR_RE.search(ext_t):
                errors.append(f"[{cid}] Blank, ASCII, or non-Hebrew external_title_he: {ext_t!r}")

    return len(exp_by_id), errors, warnings


def validate_cue_blind(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids = [str(it["blind_id"]) for it in in_items if isinstance(it, dict) and it.get("blind_id")]
    out_by_id = _check_id_parity(exp_ids, out_items, lambda x: x.get("blind_id") or x.get("bid"), "cue_blind", errors)

    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, BlindCitationVerdict)
        if parsed_v is not None:
            _validate_claim_he(parsed_v.src_claim_he, bid, "independent_source_claim_he", errors, warnings)
            _validate_claim_he(parsed_v.tgt_claim_he, bid, "independent_target_claim_he", errors, warnings)
        else:
            errors.append(f"[{bid}] Invalid cue blind verdict: {parse_err}")

    return len(exp_ids), errors, warnings


def validate_selfref_author(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {str(it["sref_id"]): it for it in in_items if isinstance(it, dict) and it.get("sref_id")}
    out_by_id = _check_id_parity(
        list(exp_by_id.keys()), out_items, lambda x: x.get("sref_id"), "selfref_author", errors
    )

    for sid, src in exp_by_id.items():
        dec = out_by_id.get(sid)
        if not dec:
            continue
        parsed_dec, parse_err = try_parse_verdict(dec, SelfRefAuthorDecision)
        if parsed_dec is None:
            errors.append(f"[{sid}] Invalid selfref author decision: {parse_err}")
            continue
        cands = src.get("candidates") or []
        pick = parsed_dec.pick
        if pick < -1 or pick >= len(cands):
            errors.append(f"[{sid}] Invalid pick {pick!r} (expected -1 or 0..{max(0, len(cands) - 1)})")
        reason = parsed_dec.reason_he
        if len(reason) < 6 or ASCII_ALPHA_RE.search(reason):
            errors.append(f"[{sid}] Blank, short, or ASCII reason_he")

    return len(exp_by_id), errors, warnings


def validate_selfref_blind(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids = [str(it["blind_id"]) for it in in_items if isinstance(it, dict) and it.get("blind_id")]
    out_by_id = _check_id_parity(
        exp_ids, out_items, lambda x: x.get("blind_id") or x.get("bid"), "selfref_blind", errors
    )

    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, SelfRefBlindVerdict)
        if parsed_v is not None:
            _validate_claim_he(parsed_v.src_claim_he, bid, "src_claim_he", errors, warnings)
            _validate_claim_he(parsed_v.tgt_claim_he, bid, "tgt_claim_he", errors, warnings)
        else:
            errors.append(f"[{bid}] Invalid selfref blind verdict: {parse_err}")

    return len(exp_ids), errors, warnings


def validate_nikud_homograph(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {str(it["item_id"]): it for it in in_items if isinstance(it, dict) and it.get("item_id")}
    out_by_id = _check_id_parity(
        list(exp_by_id.keys()), out_items, lambda x: x.get("item_id"), "nikud_homograph", errors
    )

    for iid, src in exp_by_id.items():
        ans = out_by_id.get(iid)
        if not ans:
            continue
        opts = src.get("options") or []
        pick = ans.get("pick")
        pointed_he = str(ans.get("pointed_he") or "").strip()

        chosen_str = ""
        if _is_int(pick):
            if not (0 <= pick < len(opts)):
                errors.append(f"[{iid}] Pick index {pick} out of bounds [0, {len(opts) - 1}]")
                continue
            chosen_str = str(opts[pick]).strip()
        elif pointed_he:
            chosen_str = pointed_he
        else:
            errors.append(f"[{iid}] Must specify integer 'pick' or non-empty 'pointed_he'")
            continue

        raw_tok = str(src.get("raw_tok") or "")
        proj = na.project_nikud_onto_raw(raw_tok, chosen_str)
        if proj is None and raw_tok.endswith(("'", "\u05f3")):
            proj = na.retruncate_pointed_geresh(raw_tok, chosen_str)
        if not proj or not na.has_vowel(proj) or not na.matches_printer_vowels(raw_tok, proj):
            errors.append(f"[{iid}] Vocalization {chosen_str!r} fails consonant/vowel lock against raw {raw_tok!r}")

    return len(exp_by_id), errors, warnings


def validate_cbatch(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {str(it["id"]): it for it in in_items if isinstance(it, dict) and it.get("id")}
    out_by_id = _check_id_parity(
        list(exp_by_id.keys()), out_items, lambda x: x.get("id") or x.get("maamar_id"), "cbatch", errors
    )

    for mid, src in exp_by_id.items():
        out = out_by_id.get(mid)
        if not out:
            continue
        in_segs = {int(s["s"]): s for s in src.get("segs", []) if isinstance(s, dict) and _is_int(s.get("s"))}
        raw_out_segs = out.get("segs")
        if not isinstance(raw_out_segs, list):
            errors.append(f"[{mid}] Missing 'segs' list")
            continue
        out_segs: dict[int, JsonObject] = {}
        for os_obj in raw_out_segs:
            if not isinstance(os_obj, dict) or not _is_int(os_obj.get("s")):
                errors.append(f"[{mid}] Segment entry must be dict with int 's'")
                continue
            s_idx = int(os_obj["s"])
            if s_idx in out_segs:
                errors.append(f"[{mid}] Duplicate seg {s_idx}")
                continue
            out_segs[s_idx] = os_obj

        missing_s = sorted(set(in_segs) - set(out_segs))
        extra_s = sorted(set(out_segs) - set(in_segs))
        if missing_s:
            errors.append(f"[{mid}] Missing segs: {missing_s}")
        if extra_s:
            errors.append(f"[{mid}] Extra segs: {extra_s}")

        for s_idx, src_s in in_segs.items():
            o_s = out_segs.get(s_idx)
            if not o_s:
                continue
            cits = o_s.get("cits")
            if not isinstance(cits, list):
                errors.append(f"[{mid}:{s_idx}] Missing 'cits' array")
                continue
            max_w = max(0, int(src_s.get("wc") or len(str(src_s.get("w", "")).split())) - 1)
            for ci, cit in enumerate(cits):
                if not isinstance(cit, dict):
                    errors.append(f"[{mid}:{s_idx}] cit[{ci}] must be a dict")
                    continue
                w_rng = cit.get("w")
                if (
                    not isinstance(w_rng, list)
                    or len(w_rng) != 2
                    or not (_is_int(w_rng[0]) and _is_int(w_rng[1]))
                    or w_rng[0] < 0
                    or w_rng[1] < w_rng[0]
                    or w_rng[1] > max_w
                ):
                    errors.append(f"[{mid}:{s_idx}] cit[{ci}] invalid word span w={w_rng!r} (max {max_w})")
                sref = str(cit.get("sref") or "").strip()
                if not sref:
                    errors.append(f"[{mid}:{s_idx}] cit[{ci}] empty sref")
                cmode = cit.get("m") or "paraphrase"
                if cmode not in VALID_MODES:
                    errors.append(f"[{mid}:{s_idx}] cit[{ci}] invalid mode {cmode!r}")

    return len(exp_by_id), errors, warnings


def validate_rtbatch(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    corrupt_substrings = load_effective_pattern_tuple_from_disk("corrupt_rt_prefixes")
    exp_by_id = {str(it["item_id"]): it for it in in_items if isinstance(it, dict) and it.get("item_id")}
    out_by_id = _check_id_parity(
        list(exp_by_id.keys()),
        out_items,
        lambda x: x.get("item_id") or x.get("id"),
        "rtbatch",
        errors,
    )

    for iid, src in exp_by_id.items():
        ans = out_by_id.get(iid)
        if not ans:
            continue
        parsed_ans, parse_err = try_parse_verdict(ans, RTDisambiguationDecision)
        if parsed_ans is None:
            errors.append(f"[{iid}] Invalid rtbatch decision: {parse_err}")
            continue
        exp = parsed_ans.expanded_he
        if "/" in exp and "דפוס:" not in exp:
            errors.append(f"[{iid}] Ambiguous slash in expanded_he: {exp!r}")
        if any(bad in exp for bad in corrupt_substrings):
            errors.append(f"[{iid}] Corrupt expansion substring in {exp!r}")
        if ASCII_ALPHA_RE.search(exp) or not HEB_CHAR_RE.search(exp):
            errors.append(f"[{iid}] Non-Hebrew or ASCII expanded_he: {exp!r}")
        allowed = [str(x).strip() for x in (src.get("allowed_options") or []) if str(x).strip()]
        if allowed and exp not in allowed and "דפוס:" not in exp:
            errors.append(f"[{iid}] expanded_he {exp!r} not in allowed_options {allowed!r}")
        src_abbr = str(src.get("abbr") or "").strip()
        if src_abbr and not is_plausible_rt_expansion(src_abbr, exp):
            errors.append(f"[{iid}] Implausible acronym expansion for {src_abbr!r}: {exp!r}")

    return len(exp_by_id), errors, warnings


def validate_hyde_expand(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id = {str(it["uid"]): it for it in in_items if isinstance(it, dict) and it.get("uid")}
    out_by_id = _check_id_parity(list(exp_by_id.keys()), out_items, lambda x: x.get("uid"), "hyde_expand", errors)

    for uid in exp_by_id:
        ans = out_by_id.get(uid)
        if not ans:
            continue
        parsed_ans, parse_err = try_parse_verdict(ans, HydeExpansionDecision)
        if parsed_ans is None:
            errors.append(f"[{uid}] Invalid hyde_expand output: {parse_err}")
            continue
        claim_he = parsed_ans.claim_he
        if not _is_valid_unpointed_he(claim_he, min_len=6, max_len=280):
            errors.append(f"[{uid}] Invalid or pointed/ASCII claim_he: {claim_he!r}")
        for idx, h in enumerate(parsed_ans.hypotheses_he):
            if not _is_valid_unpointed_he(h, min_len=6, max_len=280):
                errors.append(f"[{uid}] Invalid/pointed/ASCII hypotheses_he[{idx}]: {h!r}")
        for idx, p in enumerate(parsed_ans.pasuk_hints):
            if not _is_valid_unpointed_he(p, min_len=3, max_len=120):
                errors.append(f"[{uid}] Invalid/pointed/ASCII pasuk_hints[{idx}]: {p!r}")

    return len(exp_by_id), errors, warnings


def validate_unresolved_blind(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids: list[str] = []
    for env in in_items:
        if not isinstance(env, dict):
            continue
        if isinstance(env.get("items"), list):
            exp_ids.extend(
                str(sub.get("bid") or sub.get("blind_id"))
                for sub in env["items"]
                if isinstance(sub, dict) and (sub.get("bid") or sub.get("blind_id"))
            )
        elif env.get("bid") or env.get("blind_id"):
            exp_ids.append(str(env.get("bid") or env.get("blind_id")))

    out_by_id = _check_id_parity(
        exp_ids, out_items, lambda x: x.get("bid") or x.get("blind_id"), "unresolved_blind", errors
    )

    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, BlindCitationVerdict)
        if parsed_v is None:
            errors.append(f"[{bid}] Invalid unresolved blind verdict: {parse_err}")
            continue
        src_c = parsed_v.src_claim_he
        tgt_c = parsed_v.tgt_claim_he
        verd = parsed_v.verdict
        if not _is_valid_unpointed_he(src_c, min_len=8, max_len=320):
            errors.append(f"[{bid}] Blank/short/pointed/ASCII src_claim")
        elif not (6 <= _word_count(src_c) <= 26):
            warnings.append(f"[{bid}] src_claim is {_word_count(src_c)} words (target 8-22)")
        if not _is_valid_unpointed_he(tgt_c, min_len=8, max_len=320):
            errors.append(f"[{bid}] Blank/short/pointed/ASCII tgt_claim")
        elif not (6 <= _word_count(tgt_c) <= 26):
            warnings.append(f"[{bid}] tgt_claim is {_word_count(tgt_c)} words (target 8-22)")
        if verd not in ("accepted", "accepted_with_girsa_note", "rejected"):
            errors.append(f"[{bid}] Invalid verdict {verd!r} (must be accepted|accepted_with_girsa_note|rejected)")
        gnote = parsed_v.girsa_note_he
        if gnote and not _is_valid_unpointed_he(gnote, min_len=4, max_len=240):
            errors.append(f"[{bid}] Invalid/pointed/ASCII girsa_note")
        notes = parsed_v.notes
        if notes:
            if not _is_valid_unpointed_he(notes, min_len=3, max_len=240):
                errors.append(f"[{bid}] Invalid/pointed/ASCII notes")
            elif verd == "rejected" and _word_count(notes) > 14:
                warnings.append(f"[{bid}] rejected notes is {_word_count(notes)} words (target <= 10)")

    return len(exp_ids), errors, warnings


def _has_double_vowel_mark(text: str) -> bool:
    for bchar, cmarks in na.cluster_hebrew(text):
        if na.HEBREW_LETTER_RE.match(bchar) and len(na.VOWEL_ONLY_RE.findall(cmarks)) > 1:
            return True
    return False


def validate_typo_triage(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id: dict[str, JsonObject] = {}
    for env in in_items:
        if not isinstance(env, dict):
            continue
        if isinstance(env.get("items"), list):
            for sub in env["items"]:
                if isinstance(sub, dict) and sub.get("tid"):
                    exp_by_id[str(sub["tid"])] = sub
        elif env.get("tid"):
            exp_by_id[str(env["tid"])] = env

    out_by_id = _check_id_parity(list(exp_by_id.keys()), out_items, lambda x: x.get("tid"), "typo_triage", errors)

    for tid, src in exp_by_id.items():
        ans = out_by_id.get(tid)
        if not ans:
            continue
        parsed_ans, parse_err = try_parse_verdict(ans, TypoTriageVerdict)
        if parsed_ans is None:
            errors.append(f"[{tid}] Invalid typo triage decision: {parse_err}")
            continue
        decision = parsed_ans.decision
        orig_he = str(src.get("original_he") or "").strip()
        if decision == "confirmed_typo":
            sugg_he = parsed_ans.suggested_he
            if not _is_valid_unpointed_he(sugg_he, min_len=1, max_len=120):
                errors.append(f"[{tid}] Invalid/pointed/ASCII suggested_he: {sugg_he!r}")
            elif strip_diacritics(sugg_he) == strip_diacritics(orig_he):
                errors.append(
                    f"[{tid}] suggested_he {sugg_he!r} must differ consonantally from original_he {orig_he!r}"
                )
            kind = parsed_ans.kind
            if kind not in VALID_TYPO_KINDS:
                errors.append(f"[{tid}] Invalid typo kind {kind!r}")
            note_he = parsed_ans.note_he
            if not _is_valid_unpointed_he(note_he, min_len=4, max_len=160):
                errors.append(f"[{tid}] Invalid/short/pointed/ASCII note_he: {note_he!r}")
            snk = parsed_ans.suggested_nikud
            if snk:
                if ASCII_ALPHA_RE.search(snk):
                    errors.append(f"[{tid}] ASCII leaked into suggested_nikud: {snk!r}")
                elif sugg_he and strip_diacritics(snk) != strip_diacritics(sugg_he):
                    errors.append(
                        f"[{tid}] suggested_nikud {snk!r} drifted consonantally from suggested_he {sugg_he!r}"
                    )
                elif (nk_err := _has_forbidden_nikud_marks(snk, sugg_he or orig_he)) is not None:
                    errors.append(f"[{tid}] suggested_nikud: {nk_err}: {snk!r}")
        elif decision == "nikud_only":
            fixed_nk = parsed_ans.fixed_nikud
            cur_nk = str(src.get("current_nikud") or "").strip()
            if not fixed_nk or not na.has_vowel(fixed_nk) or ASCII_ALPHA_RE.search(fixed_nk):
                errors.append(f"[{tid}] fixed_nikud must contain pointed Hebrew without ASCII: {fixed_nk!r}")
            elif strip_diacritics(fixed_nk) != strip_diacritics(orig_he):
                errors.append(f"[{tid}] fixed_nikud {fixed_nk!r} drifted consonantally from original_he {orig_he!r}")
            elif fixed_nk == cur_nk:
                errors.append(f"[{tid}] fixed_nikud {fixed_nk!r} is identical to current_nikud")
            elif (nk_err := _has_forbidden_nikud_marks(fixed_nk, orig_he)) is not None:
                errors.append(f"[{tid}] fixed_nikud: {nk_err}: {fixed_nk!r}")
            note_he = parsed_ans.note_he
            if note_he and not _is_valid_unpointed_he(note_he, min_len=4, max_len=160):
                errors.append(f"[{tid}] Invalid/pointed/ASCII note_he in nikud_only: {note_he!r}")
        else:
            reason_he = parsed_ans.reason_he
            if reason_he:
                if not _is_valid_unpointed_he(reason_he, min_len=3, max_len=140):
                    errors.append(f"[{tid}] Invalid/pointed/ASCII reason_he: {reason_he!r}")
                elif _word_count(reason_he) > 12:
                    warnings.append(
                        f"[{tid}] false_positive reason_he is {_word_count(reason_he)} words (target <= 12)"
                    )

    return len(exp_by_id), errors, warnings


def validate_typo_blind(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_by_id: dict[str, JsonObject] = {}
    for env in in_items:
        if not isinstance(env, dict):
            continue
        if isinstance(env.get("items"), list):
            for sub in env["items"]:
                if isinstance(sub, dict) and (sub.get("bid") or sub.get("blind_id")):
                    exp_by_id[str(sub.get("bid") or sub.get("blind_id"))] = sub
        elif env.get("bid") or env.get("blind_id"):
            exp_by_id[str(env.get("bid") or env.get("blind_id"))] = env

    out_by_id = _check_id_parity(
        list(exp_by_id.keys()),
        out_items,
        lambda x: x.get("bid") or x.get("blind_id"),
        "typo_blind",
        errors,
    )

    for bid, src in exp_by_id.items():
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, TypoBlindVerdict)
        if parsed_v is None:
            errors.append(f"[{bid}] Invalid typo blind verdict: {parse_err}")
            continue
        ctx_r = parsed_v.context_reading_he
        if not _is_valid_unpointed_he(ctx_r, min_len=8, max_len=280):
            errors.append(f"[{bid}] Blank/short/pointed/ASCII context_reading_he: {ctx_r!r}")
        elif not (6 <= _word_count(ctx_r) <= 22):
            warnings.append(f"[{bid}] context_reading_he is {_word_count(ctx_r)} words (target 6-22)")
        verdict = parsed_v.verdict
        orig_he = str(src.get("original_he") or "").strip()
        if verdict == "accepted":
            sugg_he = parsed_v.suggested_he
            if not _is_valid_unpointed_he(sugg_he, min_len=1, max_len=120):
                errors.append(f"[{bid}] Invalid/pointed/ASCII suggested_he: {sugg_he!r}")
            elif strip_diacritics(sugg_he) == strip_diacritics(orig_he):
                errors.append(f"[{bid}] accepted suggested_he {sugg_he!r} matches original_he {orig_he!r}")
            kind = parsed_v.kind
            if kind not in VALID_TYPO_KINDS:
                errors.append(f"[{bid}] Invalid typo kind {kind!r}")
            note_he = parsed_v.note_he
            if not _is_valid_unpointed_he(note_he, min_len=4, max_len=160):
                errors.append(f"[{bid}] Invalid/short/pointed/ASCII note_he: {note_he!r}")
        else:
            notes = parsed_v.notes
            if notes:
                if not _is_valid_unpointed_he(notes, min_len=3, max_len=200):
                    errors.append(f"[{bid}] Invalid/pointed/ASCII rejected notes: {notes!r}")
                elif _word_count(notes) > 12:
                    warnings.append(f"[{bid}] rejected notes is {_word_count(notes)} words (target <= 12)")

    return len(exp_by_id), errors, warnings


def validate_expounder_s1(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids = [
        str(it.get("bid") or it.get("blind_id") or it.get("id"))
        for it in in_items
        if isinstance(it, dict) and (it.get("bid") or it.get("blind_id") or it.get("id"))
    ]
    out_by_id = _check_id_parity(
        exp_ids,
        out_items,
        lambda x: x.get("bid") or x.get("blind_id") or x.get("id"),
        "expounder_s1",
        errors,
    )
    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, ExpounderStage1Verdict)
        if parsed_v is None:
            errors.append(f"[{bid}] Invalid expounder_s1 verdict: {parse_err}")
            continue
        if not _is_valid_unpointed_he(parsed_v.reason_short, min_len=4, max_len=160):
            errors.append(f"[{bid}] Invalid/short/pointed/ASCII reason_short: {parsed_v.reason_short!r}")
    return len(exp_ids), errors, warnings


def validate_expounder_s2(in_items: Sequence[object], out_items: Sequence[object]) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids = [
        str(it.get("bid") or it.get("blind_id") or it.get("id"))
        for it in in_items
        if isinstance(it, dict) and (it.get("bid") or it.get("blind_id") or it.get("id"))
    ]
    out_by_id = _check_id_parity(
        exp_ids,
        out_items,
        lambda x: x.get("bid") or x.get("blind_id") or x.get("id"),
        "expounder_s2",
        errors,
    )
    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, ExpounderStage2Verdict)
        if parsed_v is None:
            errors.append(f"[{bid}] Invalid expounder_s2 verdict: {parse_err}")
            continue
        if parsed_v.verdict == "accepted":
            if not _is_valid_unpointed_he(parsed_v.angle_label_he, min_len=4, max_len=60):
                errors.append(f"[{bid}] Invalid/short/pointed/ASCII angle_label_he: {parsed_v.angle_label_he!r}")
            if not _is_valid_unpointed_he(parsed_v.one_line_note_he, min_len=8, max_len=200):
                errors.append(f"[{bid}] Invalid/short/pointed/ASCII one_line_note_he: {parsed_v.one_line_note_he!r}")
        elif parsed_v.notes and not _is_valid_unpointed_he(parsed_v.notes, min_len=3, max_len=200):
            errors.append(f"[{bid}] Invalid/pointed/ASCII rejected notes: {parsed_v.notes!r}")
    return len(exp_ids), errors, warnings


def _validate_pydantic_blind_batch(
    in_items: Sequence[object],
    out_items: Sequence[object],
    model_cls: type[Any],
    label: str,
) -> tuple[int, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exp_ids = [str(it.get("blind_id") or "") for it in in_items if isinstance(it, dict) and it.get("blind_id")]
    out_by_id: dict[str, JsonObject] = {}
    for row in out_items:
        if isinstance(row, dict):
            bid_val = str(row.get("blind_id") or row.get("bid") or "").strip()
            if bid_val:
                out_by_id[bid_val] = row
    missing = [bid for bid in exp_ids if bid not in out_by_id]
    if missing:
        errors.append(f"Missing {len(missing)} {label} verdict(s): {missing[:5]}")
    for bid in exp_ids:
        raw_v = out_by_id.get(bid)
        if not raw_v:
            continue
        parsed_v, parse_err = try_parse_verdict(raw_v, model_cls)
        if parsed_v is None:
            errors.append(f"[{bid}] Invalid {label} verdict: {parse_err}")
    return len(exp_ids), errors, warnings


def validate_cross_year_blind(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    return _validate_pydantic_blind_batch(in_items, out_items, CrossYearBlindVerdict, "cross_year_blind")


def validate_phase2_expounders2(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    return _validate_pydantic_blind_batch(in_items, out_items, ExpounderV2BlindVerdict, "phase2_expounders2")


def validate_phase2_girsa_diff(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    return _validate_pydantic_blind_batch(in_items, out_items, GirsaVariantBlindVerdict, "phase2_girsa_diff")


def validate_phase2_scite_allusions(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    return _validate_pydantic_blind_batch(in_items, out_items, ImplicitAllusionBlindVerdict, "phase2_scite_allusions")


def validate_phase2_correspondences(
    in_items: Sequence[object], out_items: Sequence[object]
) -> tuple[int, list[str], list[str]]:
    return _validate_pydantic_blind_batch(in_items, out_items, CorrespondenceBlindVerdict, "phase2_correspondences")


VALIDATORS = {
    "split": (validate_split, None),
    "option_c": (validate_option_c, None),
    "cbatch": (validate_cbatch, None),
    "rtbatch": (validate_rtbatch, "items"),
    "parallel": (validate_parallel, None),
    "parallel_blind": (validate_parallel_blind, "verdicts"),
    "blind": (validate_blind, "verdicts"),
    "vague_author": (validate_vague_author, None),
    "vague_blind": (validate_vague_blind, "verdicts"),
    "cue_author": (validate_cue_author, None),
    "cue_blind": (validate_cue_blind, "verdicts"),
    "selfref_author": (validate_selfref_author, "selections"),
    "selfref_blind": (validate_selfref_blind, "verdicts"),
    "nikud_homograph": (validate_nikud_homograph, None),
    "hyde_expand": (validate_hyde_expand, None),
    "unresolved_blind": (validate_unresolved_blind, "verdicts"),
    "typo_triage": (validate_typo_triage, None),
    "typo_blind": (validate_typo_blind, "verdicts"),
    "expounder_s1": (validate_expounder_s1, "verdicts"),
    "expounder_s2": (validate_expounder_s2, "verdicts"),
    "cross_year_blind": (validate_cross_year_blind, "verdicts"),
    "phase2_expounders2": (validate_phase2_expounders2, "verdicts"),
    "phase2_girsa_diff": (validate_phase2_girsa_diff, "verdicts"),
    "phase2_scite_allusions": (validate_phase2_scite_allusions, "verdicts"),
    "phase2_correspondences": (validate_phase2_correspondences, "verdicts"),
}


def main() -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Single-command batch self-validator for worker subagents")
    ap.add_argument("--kind", required=True, choices=sorted(VALIDATORS.keys()))
    ap.add_argument("--in", dest="in_path", required=True, help="Input batch JSON file")
    ap.add_argument("--out", dest="out_path", required=True, help="Worker output JSON file")
    args = ap.parse_args()

    in_path = Path(args.in_path)
    out_path = Path(args.out_path)
    validator_fn, out_wrapper = VALIDATORS[args.kind]

    in_wrapper = (
        "items"
        if args.kind
        in (
            "rtbatch",
            "expounder_s1",
            "expounder_s2",
            "cross_year_blind",
            "phase2_expounders2",
            "phase2_girsa_diff",
            "phase2_scite_allusions",
            "phase2_correspondences",
        )
        else None
    )
    in_items, in_err = _load_json_list(in_path, wrapper_key=in_wrapper)
    if in_err or in_items is None:
        print(f"ERROR: {in_err}")
        return 1

    out_items, out_err = _load_json_list(out_path, wrapper_key=out_wrapper)
    if out_err or out_items is None:
        print(f"ERROR: {out_err}")
        return 1

    total_n, errors, warnings = validator_fn(in_items, out_items)
    if errors:
        print(f"FAILED: {args.kind} {out_path.name} — {len(errors)} error(s) across {total_n} item(s):")
        for err in errors[:25]:
            print(f"  - {err}")
        if len(errors) > 25:
            print(f"  ... and {len(errors) - 25} more error(s).")
        return 1

    if warnings:
        for w in warnings[:10]:
            print(f"WARN: {w}")
    print(f"OK: {args.kind} {out_path.name} — {total_n}/{total_n} items valid (0 errors, {len(warnings)} warnings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
