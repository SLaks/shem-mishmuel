#!/usr/bin/env python3
"""
Incremental Sefaria & Dicta Rabbinic Nakdan Ingestion for Arbitrary Ranges.

Reads `local_db/runs/<run_id>/range_plan.json` and fetches ONLY uncached:
  1. Shem MiShmuel Hebrew chapters (`local_db/sefaria_raw/shem_mishmuel_<sec>_text.json`)
  2. Sefaria pre-existing links in 1 section-wide call (`local_db/sefaria_raw/shem_mishmuel_<sec>_links.json`)
  3. Co-cited Chassidic & Maharal loci (`local_db/sefaria_raw/cocitations/*.json`)
  4. Dicta Rabbinic Nakdan vocalizations (`local_db/sefaria_raw/nakdan/nakdan_<sec>_<ch>.json`),
     applying pre-vocalization Rabbinic geresh expansion hints (`הי'` -> `היה`, `בחי'` -> `בחינת`)
     followed by strict `enforce_exact_consonants` alignment.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
import functools
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import nikud_aligner as na
import hebrew_ref_resolver as hrr
import expand_parallel_corpus as epc
from smlib import hebrew_text as ht, net as smnet
from smlib.io import atomic_write_json, safe_slug
from smlib.logging_utils import SkipCounter, get_logger
from smlib.schemas import RangePlan, RangePlanTarget
from smlib.red_flags import (
    EXIT_RED_FLAG_PAUSE,
    CircuitBreaker,
    clear_red_flag_pause_report,
    evaluate_stage_red_flags,
    format_red_flag_banner,
    write_red_flag_pause_report,
)

log = get_logger("ingest_range")
SKIPS = SkipCounter("ingest_range", logger=log)
RATE_LIMITER = smnet.HostRateLimiter(rate_per_sec=5.0, burst=10)

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
COCITE_DIR = RAW_DIR / "cocitations"
NAKDAN_DIR = RAW_DIR / "nakdan"
CORPUS_DIR = RAW_DIR / "corpus"

SEFARIA_API = "https://www.sefaria.org/api"
NAKDAN_API = "https://nakdan-u1-0.loadbalancer.dicta.org.il/api"

NIKUD_RE = ht.DIACRITICS_RE
HTML_TAG_RE = ht.HTML_TAG_RE


def strip_html(s: str) -> str:
    return ht.clean_html(s)


strip_nikud = ht.strip_diacritics
enforce_exact_consonants = ht.enforce_exact_consonants


http_get_json = functools.partial(
    smnet.http_get_json_data,
    headers={"User-Agent": "ShemMiShmuelStudyEdition/1.0"},
    timeout=30.0,
    rate_limiter=RATE_LIMITER,
)


_OVERRIDES_CACHE: dict[str, dict[str, str]] = {}


def vocalize_segment(seg_raw: str, retries: int = 3) -> tuple[str, bool]:
    if not seg_raw.strip():
        return (seg_raw, True)
    ov_path = ROOT / "local_db" / "rabbinic_nikud_overrides.json"
    ov_key = str(ov_path)
    if ov_key not in _OVERRIDES_CACHE:
        _OVERRIDES_CACHE[ov_key] = na.load_overrides(ov_path)
    overrides = _OVERRIDES_CACHE[ov_key]
    hinted_text, recs = na.prepare_dicta_hint(seg_raw)

    body = {
        "task": "nakdan",
        "genre": "rabbinic",
        "data": hinted_text,
        "addmorph": False,
        "keepqq": True,
        "keepktivmale": True,
        "keepmetagim": False,
    }
    for attempt in range(retries):
        res = smnet.http_post_json(
            NAKDAN_API,
            body,
            headers={"User-Agent": "ShemMiShmuelStudyEdition/1.0"},
            timeout=30.0,
            max_retries=1,
            rate_limiter=RATE_LIMITER,
        )
        if not res.ok or not isinstance(res.data, list):
            if res.transient and attempt + 1 < retries:
                continue
            SKIPS.add("nakdan_http_error", example=f"status={res.status}:{res.error}")
            return (seg_raw, False)
        try:
            aligned = na.apply_dicta_response_to_raw(seg_raw, recs, res.data, overrides)

            # Verify non-trivial segments actually received nikud vowels
            heb_words = [w for w in seg_raw.split() if not na.should_skip_token_nikud(w)]
            pointed_cnt = sum(1 for w in aligned.split() if not na.should_skip_token_nikud(w) and na.has_vowel(w))
            if len(heb_words) >= 5 and pointed_cnt == 0:
                if attempt + 1 < retries:
                    continue
                return (seg_raw, False)
            return (aligned, na.strip_nikud(aligned) == na.strip_nikud(seg_raw))
        except Exception as exc:
            SKIPS.add("nakdan_align_error", example=str(exc))
            if attempt + 1 < retries:
                continue
    return (seg_raw, False)


def ingest_node(target: RangePlanTarget | dict[str, Any], *, breaker: CircuitBreaker | None = None) -> dict[str, int]:
    tgt_obj = target if isinstance(target, RangePlanTarget) else RangePlanTarget.model_validate(target)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    COCITE_DIR.mkdir(parents=True, exist_ok=True)
    NAKDAN_DIR.mkdir(parents=True, exist_ok=True)
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)

    sec_slug = safe_slug(tgt_obj.section_id)
    book_ref = tgt_obj.sefaria_book_ref
    enc_ref = urllib.parse.quote(book_ref)

    text_cache = RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
    data = json.loads(text_cache.read_text(encoding="utf-8")) if text_cache.exists() else None
    if not isinstance(data, dict) or data.get("error") or not data.get("he"):
        data = http_get_json(f"{SEFARIA_API}/texts/{enc_ref}?context=0&pad=0")
        if not isinstance(data, dict) or data.get("error") or not data.get("he"):
            raise RuntimeError(f"Sefaria text error for {book_ref}: {data}")
        atomic_write_json(text_cache, data)

    raw_he: list[Any] = data.get("he") or []
    he_chapters: list[list[str]] = [raw_he] if raw_he and isinstance(raw_he[0], str) else raw_he

    ch_start = tgt_obj.chapter_start or 1
    ch_end = min(tgt_obj.chapter_end or len(he_chapters), len(he_chapters))

    # Sefaria links: `with_text=1` only supports single-section refs (one chapter), so fetch per chapter
    # for multi-chapter nodes (and fall back per chapter if a single-section call returns that API error).
    links_cache = RAW_DIR / f"shem_mishmuel_{sec_slug}_links.json"
    fetched_links = 0
    if not links_cache.exists():

        def _fetch_links_for_ref(target_ref: str) -> tuple[list[dict[str, Any]], bool, int, str]:
            enc_target = urllib.parse.quote(target_ref)
            res = smnet.http_get_json(
                f"{SEFARIA_API}/links/{enc_target}?with_text=1",
                headers={"User-Agent": "ShemMiShmuelStudyEdition/1.0"},
                timeout=30.0,
                rate_limiter=RATE_LIMITER,
            )
            if not res.ok and res.transient:
                raise RuntimeError(
                    f"Transient Sefaria links error for {target_ref}: status={res.status} err={res.error}"
                )
            payload = res.data
            if isinstance(payload, dict) and payload.get("error"):
                err_txt = str(payload.get("error") or "")
                if "within one section" in err_txt.lower() or "with_text=1" in err_txt.lower():
                    return [], False, res.status, err_txt
                raise RuntimeError(f"Sefaria links error for {target_ref}: {payload}")
            if isinstance(payload, list):
                return payload, True, res.status, ""
            if res.status in (400, 404):
                return [], True, res.status, ""
            raise RuntimeError(f"Unexpected Sefaria links response for {target_ref}: status={res.status}")

        all_links: list[dict[str, Any]] = []
        if len(he_chapters) > 1:
            for ch_i in range(1, len(he_chapters) + 1):
                ch_lks, ch_ok, _st, ch_err = _fetch_links_for_ref(f"{book_ref} {ch_i}")
                if not ch_ok:
                    raise RuntimeError(f"Sefaria links error for {book_ref} {ch_i}: {ch_err}")
                all_links.extend(ch_lks)
            fetched_links = len(he_chapters)
        else:
            sec_lks, sec_ok, _st, sec_err = _fetch_links_for_ref(book_ref)
            if not sec_ok:
                raise RuntimeError(f"Sefaria links error for {book_ref}: {sec_err}")
            all_links = sec_lks
            fetched_links = 1
        atomic_write_json(links_cache, all_links)
    else:
        raw_l = json.loads(links_cache.read_text(encoding="utf-8"))
        all_links = raw_l if isinstance(raw_l, list) else [x for sub in raw_l.values() for x in sub]

    # Check if full-section nikud array already exists
    sec_nikud_cache = NAKDAN_DIR / f"shem_mishmuel_{sec_slug}_nikud.json"
    pre_nikud_chs = json.loads(sec_nikud_cache.read_text(encoding="utf-8")) if sec_nikud_cache.exists() else None

    vocalized_chs = 0
    anchor_refs_to_expand: set[str] = set()

    for lk in all_links:
        aref_sm = lk.get("anchorRef") or ""
        m_ch = re.search(r"\s(\d+)(?::\d+(?:-\d+)?)?$", aref_sm)
        ch_of_link = int(m_ch.group(1)) if m_ch else 1
        if ch_start <= ch_of_link <= ch_end:
            cat = lk.get("category", "")
            tref = lk.get("ref", "")
            if tref and cat in ("Tanakh", "Talmud", "Midrash", "Kabbalah"):
                anchor_refs_to_expand.add(tref)

    failed_nakdan_segs = 0
    for ch_num in range(ch_start, ch_end + 1):
        if breaker is not None and breaker.triggered:
            break
        ch_ref = f"{book_ref} {ch_num}" if len(he_chapters) > 1 or tgt_obj.sefaria_node != "Introduction" else book_ref
        nak_file = NAKDAN_DIR / f"nakdan_{sec_slug}_{ch_num:03d}.json"
        if nak_file.exists():
            cached_nk = json.loads(nak_file.read_text(encoding="utf-8"))
            if cached_nk.get("all_vocalized", True):
                continue
        elif pre_nikud_chs and ch_num <= len(pre_nikud_chs):
            continue
        raw_segs = [strip_html(s) for s in he_chapters[ch_num - 1]]
        pointed_segs: list[str] = []
        ch_ok = True
        broke_early = False
        for seg_idx, s in enumerate(raw_segs, 1):
            pt, ok = vocalize_segment(s)
            pointed_segs.append(pt)
            if ok:
                if breaker is not None:
                    breaker.record_success()
            else:
                ch_ok = False
                failed_nakdan_segs += 1
                if breaker is not None:
                    breaker.record_error(
                        "nakdan_vocalization_failed",
                        item_id=f"{sec_slug}:{ch_num}:{seg_idx}",
                        detail="Dicta Nakdan vocalization failed or returned unpointed segment",
                    )
                    if breaker.triggered:
                        broke_early = True
                        break
        if broke_early:
            break
        atomic_write_json(
            nak_file,
            {
                "section_id": tgt_obj.section_id,
                "chapter": ch_num,
                "sefaria_ref": ch_ref,
                "all_vocalized": ch_ok,
                "raw": raw_segs,
                "nikud": pointed_segs,
            },
        )
        vocalized_chs += 1

    uncached_anchors = []
    if not (breaker is not None and breaker.triggered):
        for aref in sorted(anchor_refs_to_expand):
            h = hashlib.md5(aref.encode("utf-8")).hexdigest()[:12]
            cpath = COCITE_DIR / f"cocite_{safe_slug(aref)[:40]}_{h}.json"
            if not cpath.exists():
                uncached_anchors.append((aref, cpath))

    expanded = 0
    if uncached_anchors:
        curated_classical_prefixes = epc.CURATED_PREFIXES

        def _fetch_one(pair: tuple[str, Path]) -> int:
            aref, cpath = pair
            if breaker is not None and breaker.triggered:
                return 0
            try:
                res = smnet.http_get_json(
                    f"{SEFARIA_API}/links/{urllib.parse.quote(aref, safe='')}?with_text=1",
                    headers={"User-Agent": "ShemMiShmuelStudyEdition/1.0"},
                    timeout=30.0,
                    rate_limiter=RATE_LIMITER,
                )
                if not res.ok:
                    if res.transient:
                        SKIPS.add("cocite_fetch_error", example=f"{aref}: transient status={res.status} {res.error}")
                        if breaker is not None:
                            breaker.record_error(
                                "cocite_fetch_error", item_id=aref, detail=res.error or str(res.status)
                            )
                        return 0
                    if res.status not in (400, 404):
                        return 0
                all_lks = res.data if res.ok else []
                kept = []
                for x in all_lks if isinstance(all_lks, list) else []:
                    if not isinstance(x, dict) or not x.get("he"):
                        continue
                    tref = x.get("ref") or ""
                    if not tref or hrr.is_non_classical_ref(tref):
                        continue
                    cat = x.get("category") or ""
                    if cat in ("Chasidut", "Kabbalah", "Jewish Thought", "Musar", "Maharal") or (
                        cat in ("Commentary", "Halakhah") and tref.startswith(curated_classical_prefixes)
                    ):
                        kept.append(
                            {
                                "anchor_ref": aref,
                                "ref": tref,
                                "index_title": x.get("index_title"),
                                "sourceHeRef": x.get("sourceHeRef") or x.get("heRef") or "",
                                "collectiveTitle": x.get("collectiveTitle"),
                                "category": cat,
                                "he": x.get("he"),
                            }
                        )
                atomic_write_json(cpath, kept)
                if breaker is not None:
                    breaker.record_success()
                return 1
            except Exception as exc:
                SKIPS.add("cocite_fetch_error", example=f"{aref}: {exc}")
                if breaker is not None:
                    breaker.record_error("cocite_fetch_error", item_id=aref, detail=str(exc))
                return 0

        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(_fetch_one, item) for item in uncached_anchors]
            for f in as_completed(futures):
                if not f.cancelled():
                    expanded += f.result()
                if breaker is not None and breaker.triggered:
                    for pending_fut in futures:
                        pending_fut.cancel()
                    break

    return {
        "chapters_checked": ch_end - ch_start + 1,
        "chapters_vocalized": vocalized_chs,
        "failed_nakdan_segments": failed_nakdan_segs,
        "link_sets_fetched": fetched_links,
        "cocitations_expanded": expanded,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Incrementally ingest Sefaria texts, links & Dicta nikud")
    ap.add_argument("--plan", required=True, help="Path to range_plan.json")
    ap.add_argument(
        "--ack-red-flags",
        action="store_true",
        help="Acknowledge systemic red-flag pause after investigation so rerun may proceed",
    )
    args = ap.parse_args()

    plan_path = Path(args.plan)
    run_dir = plan_path.parent
    plan = RangePlan.model_validate(json.loads(plan_path.read_text(encoding="utf-8")))
    breaker = None if args.ack_red_flags else CircuitBreaker()
    for t in plan.targets:
        if breaker is not None and breaker.triggered:
            break
        stats = ingest_node(t, breaker=breaker)
        print(f"[{t.sefaria_book_ref}] {stats}")
    skip_snap = SKIPS.summary()
    SKIPS.flush()
    SKIPS.log_summary()

    extra_flags = [breaker.tripped_flag] if breaker is not None and breaker.tripped_flag is not None else []
    report = evaluate_stage_red_flags("ingest_range", skip_summary=skip_snap, extra_flags=extra_flags)
    if report.triggered and not args.ack_red_flags:
        report_path = write_red_flag_pause_report(report, run_dir=run_dir)
        print(format_red_flag_banner(report, report_path=report_path), flush=True)
        return EXIT_RED_FLAG_PAUSE

    clear_red_flag_pause_report(run_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
