#!/usr/bin/env python3
"""
Multi-Maamar Chapter Splitter & Option C Lossless Migration Engine for Shem MiShmuel.

Divides multi-discourse Sefaria chapters (where multiple independent maamarim were
grouped under a single year/date chapter node) into cohesive individual maamarim.

Supports two workflows:
  1. Future Pipeline Runs (`--prepare-run` / `--verify-run` / `--apply-run`):
     - Reads `local_db/runs/<run_id>/range_plan.json` + Sefaria raw text/nikud caches.
     - Deterministically resolves 1-body-segment chapters at 0 LLM tokens and packs
       multi-segment chapters into compact `split_batches/sbatch_XX.json` (<= 35 KB).
     - Verifies 100% contiguous segment coverage (`--verify-run`, exit code 2 + retry
       batches on any gap/overlap) and writes `split_units.json` for `build_compact_packets.py`.
  2. Existing Corpus Migration (`--prepare-existing` / `--verify-existing` / `--apply-existing`):
     - Splits all existing shards in `data/maamarim/` with 0 loss of `source_nikud`,
       `rashei_tevos`, `rashei_tevos_contextual_overrides.json` (all 504 keys remapped),
       `citations[]`, `editorial.punct_edits`, `editorial.sub_segments` (stripped of `biur_he`),
       existing `parallels[]` (tagged `tier: "iyun"`), and `data/themes.json` pathways.
     - Stages migrated shards safely into `run_dir/migrated_shards/` and emits separated
       Option C authoring batches (`existing_option_c_batches/batch_full_XX.json` for
       `inherit`, `batch_delta_XX.json` for `flash`, <= 38 KB / tail-merged <= 44 KB)
       using full authoring for newly split child maamarim and lightweight `delta_gloss`
       batches for unsplit single-maamar chapters.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk, record_pattern_feedback
from smlib.batching import pack_batches
from smlib.blind import gate, load_verdicts_deterministic
from smlib.schemas import RangePlan
from smlib.catalog import CANONICAL_YEAR_HE, YEAR_MAP, era_for_year, section_title_he
from smlib.hebrew_norm import norm_quotes as _sm_norm_quotes
from smlib.hebrew_text import clean_html, trim_word_boundary
from smlib.io import atomic_write_json, safe_slug
import rashei_tevos_resolver as rtr

_YEAR_MAP_SORTED: list[tuple[str, int]] = sorted(YEAR_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
NAKDAN_DIR = RAW_DIR / "nakdan"
DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
RT_OVERRIDES_PATH = ROOT / "local_db" / "rashei_tevos_contextual_overrides.json"
THEMES_PATH = DATA_DIR / "themes.json"

MAX_SPLIT_BATCH_BYTES = 35_000
MAX_AUTHOR_BATCH_BYTES = 38_000

HTML_RE = re.compile(r"<[^>]+>")
BOLD_HEAD_RE = re.compile(r"^\s*<b>(.*?)</b>", re.DOTALL)


def _get_continuation_open_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk(
        "splitter_continuation_openers",
        prefix_expr=r"^ו?",
        suffix_expr=r"\b",
        learning_path=learning_path,
    )


def _get_fresh_topic_open_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk(
        "splitter_fresh_topic_openers",
        prefix_expr=r"^",
        suffix_expr=r"\b",
        learning_path=learning_path,
    )


CONTINUATION_OPEN_RE = _get_continuation_open_re()
FRESH_TOPIC_OPEN_RE = _get_fresh_topic_open_re()


def strip_html(s: str) -> str:
    return clean_html(s)


def extract_bold_prefix(html_seg: str) -> str:
    m = BOLD_HEAD_RE.match(html_seg or "")
    if not m:
        return ""
    return strip_html(m.group(1)).strip()


def norm_quotes(s: str) -> str:
    return _sm_norm_quotes(s).strip()


def parse_year_and_occasion(
    seg1: str, active_year: tuple[str, int], section_id: str, section_type: str
) -> tuple[tuple[str, int], dict[str, Any]]:
    yr_he, yr_num = active_year
    s_norm = norm_quotes(seg1)
    # Prefer longest key match first so תרע"ו matches before תר"ע, and normalize chronograms to canonical שנה
    for k_he, k_num in _YEAR_MAP_SORTED:
        if k_he in s_norm:
            yr_num = k_num
            yr_he = CANONICAL_YEAR_HE.get(k_num, k_he)
            break

    tags = [
        f"parshas_{section_id.replace('-', '_')}"
        if section_type == "parsha"
        else f"moed_{section_id.replace('-', '_')}"
    ]

    # Shabbat boundaries & weekly occasions across ALL 68 sections
    if any(k in s_norm for k in ('מוצש"ק', 'למוצש"ק', 'מוש"ק', "מוצאי שבת")):
        tags.append("motzaei_shabbos")
    if any(k in s_norm for k in ('עש"ק', "ערב שבת")):
        tags.append("erev_shabbos")
    if any(k in s_norm for k in ("סעודה שלישית", "סעודתא שלישית", 'סע"ש', "מנחה בשבת")):
        tags.append("seuda_shlishit")
    if ("ברית מילה" in s_norm) or ("ברית" in s_norm and "מילה" in s_norm) or ("למילה" in s_norm) or ("במילה" in s_norm):
        tags.append("brit_milah")
    if "מברכין" in s_norm or "מברכים" in s_norm:
        tags.append("shabbos_mevarchim")
    if any(k in s_norm for k in ('ר"ח', "ראש חודש", "ראש חדש")):
        tags.append("rosh_chodesh")
        if "שבת" in s_norm:
            tags.append("shabbos_rosh_chodesh")
        if "טבת" in s_norm or section_id in ("miketz", "chanukah"):
            tags.append("rosh_chodesh_tevet")

    # Tishrei / Yamim Noraim
    if any(k in s_norm for k in ("סליחות", "סליחה")):
        tags.append("selichot")
    if any(k in s_norm for k in ('ערב ר"ה', "ערב ראש השנה", "זכור ברית")) or section_id == "erev-rosh-hashanah":
        tags.append("erev_rosh_hashanah")
    if any(k in s_norm for k in ("יום א' דר\"ה", "ליל א' דר\"ה", "א' דר\"ה", "יום א' דראש השנה")) or (
        (section_id == "rosh-hashanah" or 'ר"ה' in s_norm or "ראש השנה" in s_norm)
        and re.search(r"(?:^|\s)(?:ליל|יום)?\s*א['׳](?:\s|$)", s_norm)
    ):
        tags.append("rosh_hashanah_day1")
    if any(k in s_norm for k in ("יום ב' דר\"ה", "ליל ב' דר\"ה", "ב' דר\"ה", "יום ב' דראש השנה")) or (
        (section_id == "rosh-hashanah" or 'ר"ה' in s_norm or "ראש השנה" in s_norm)
        and re.search(r"(?:^|\s)(?:ליל|יום)?\s*ב['׳](?:\s|$)", s_norm)
    ):
        tags.append("rosh_hashanah_day2")
    if any(k in s_norm for k in ("שבת שובה", "שבת תשובה", 'עשי"ת', "עשרת ימי תשובה")):
        tags.append("aseret_yemei_teshuvah")
        if "שבת" in s_norm:
            tags.append("shabbat_shuva")
    if any(k in s_norm for k in ('עיוה"כ', 'ערב יו"כ', 'ערב יוה"כ', "ערב יום כפור", "ערב יום הכיפורים")):
        tags.append("erev_yom_kippur")
    if (
        any(k in s_norm for k in ('יוה"כ', 'יו"כ', "יום כפור", "יום הכיפורים", "כל נדרי", "נעילה"))
        or section_id == "yom-kippur"
    ):
        if "erev_yom_kippur" not in tags:
            tags.append("yom_kippur")
    if any(k in s_norm for k in ("סוכות", "סוכה", 'וש"ח סוכות', 'חוה"מ סוכות')) or section_id in (
        "sukkot",
        "shabbat-chol-hamoed-sukkot",
    ):
        tags.append("sukkot")
        if "חול המועד" in s_norm or 'חוה"מ' in s_norm or 'וש"ח' in s_norm or section_id == "shabbat-chol-hamoed-sukkot":
            tags.append("chol_hamoed_sukkot")
        for d_idx, d_let in enumerate(["א", "ב", "ג", "ד", "ה", "ו", "ז"], 1):
            if re.search(rf"(?:ליל|יום)\s+{d_let}['׳]\s*ד?סוכות", s_norm):
                tags.append(f"day_{d_idx}_sukkot")
    if any(k in s_norm for k in ("הושענא רבה", 'הו"ר')) or section_id == "hoshana-rabbah":
        tags.append("hoshana_rabba")
    if any(k in s_norm for k in ("שמיני עצרת", 'שמע"צ')):
        tags.append("shemini_atzeret")
    if any(k in s_norm for k in ("שמחת תורה", 'שמח"ת')):
        tags.append("simchat_torah")

    # Chanukah / Kislev / Tevet / Shevat
    if "שבת חנוכה" in s_norm or (section_id == "vayeshev" and "חנוכה" in s_norm):
        tags.append("shabbos_chanukah")
    if "זאת חנוכה" in s_norm:
        tags.append("zot_chanukah")
    for d_idx, d_let in enumerate(["א", "ב", "ג", "ד", "ה", "ו", "ז", "ח"], 1):
        if re.search(rf"(?:ליל|יום)\s+{d_let}['׳](?:\s*ד?חנוכה)?", s_norm) and (
            "חנוכה" in s_norm or section_id in ("chanukah", "vayeshev", "miketz")
        ):
            tags.append(f"ner_{d_idx}_chanukah")
    if any(k in s_norm for k in ("עשרה בטבת", "י' בטבת")):
        tags.append("asara_betevet")
    if any(k in s_norm for k in ('ט"ו בשבט', "חמשה עשר בשבט")):
        tags.append("tu_bishvat")

    # Arba Parshiyos & Purim
    for ap_he, ap_tag in [
        ("שקלים", "parshas_shekalim"),
        ("זכור", "parshas_zachor"),
        ("פרה", "parshas_parah"),
        ("החודש", "parshas_hachodesh"),
    ]:
        if re.search(rf"(?:פרשת|שבת|פ')\s*{ap_he}", s_norm):
            tags.append("arba_parshiyos")
            tags.append(ap_tag)
    if "תענית אסתר" in s_norm:
        tags.append("taanit_esther")
    if "שושן פורים" in s_norm:
        tags.append("shushan_purim")
    elif "פורים" in s_norm or section_id == "purim":
        tags.append("purim")

    # Pesach, Sefirah, Shavuot, Bein HaMetzarim & Nechemta
    if "שבת הגדול" in s_norm:
        tags.append("shabbat_hagadol")
    if "ערב פסח" in s_norm or ('ע"פ' in s_norm and ("פסח" in s_norm or "ניסן" in s_norm or section_id == "pesach")):
        tags.append("erev_pesach")
    if any(k in s_norm for k in ("שביעי של פסח", 'שש"פ', "ליל ז' דפסח")):
        tags.append("shevii_shel_pesach")
    if any(k in s_norm for k in ("אחרון של פסח", 'אש"פ', "ח' דפסח")):
        tags.append("acharon_shel_pesach")
    if "פסח שני" in s_norm:
        tags.append("pesach_sheni")
    elif any(k in s_norm for k in ("ליל התקדש", "סדר", "פסח", "ליל א' דפסח")) or section_id == "pesach":
        tags.append("pesach")
        if "חול המועד" in s_norm or 'חוה"מ' in s_norm or 'וש"ח' in s_norm:
            tags.append("chol_hamoed_pesach")
    if any(k in s_norm for k in ('ל"ג בעומר', "לג בעומר")):
        tags.append("lag_baomer")
    if any(k in s_norm for k in ("ספירה", "בעומר")):
        tags.append("sefirat_haomer")
    if any(k in s_norm for k in ("שבועות", "מתן תורה")) or section_id == "shavuot":
        tags.append("shavuot")
    if any(k in s_norm for k in ('י"ז בתמוז', "שבעה עשר בתמוז")):
        tags.append("shiva_asar_betammuz")
    if "שבת חזון" in s_norm:
        tags.append("shabbat_chazon")
    if any(k in s_norm for k in ("תשעה באב", "ט' באב")):
        tags.append("tisha_bav")
    if "שבת נחמו" in s_norm or (section_id == "vaeschanan" and "נחמו" in s_norm):
        tags.append("shabbat_nachamu")
    if any(k in s_norm for k in ('ט"ו באב', "חמשה עשר באב")):
        tags.append("tu_bav")

    if len(tags) == 1 and section_type == "parsha":
        tags.append("shabbos_kodesh")

    lbl = seg1.strip().rstrip(":.") if len(seg1.strip()) <= 52 else f"שנת {yr_he}"
    return (yr_he, yr_num), {"tags": sorted(set(tags)), "label_he": lbl}


def is_short_year_header(plain_seg: str) -> bool:
    s = (plain_seg or "").strip()
    if len(s) >= 45:
        return False
    return bool(
        re.search(
            r'שנת\s+תר|ליל\s+[א-ח][\'׳]|ר["״]ח\s+טבת|זאת\s+חנוכה|למילה|לב["״]מ|מוצש["״]ק|עש["״]ק|חנוכה|שבת|פרשת', s
        )
        or len(s.split()) <= 4
    )


def propose_chapter_splits(html_segs: list[str], plain_segs: list[str] | None = None) -> tuple[bool, list[list[int]]]:
    """
    Heuristically propose `[start_seg, end_seg]` (1-based) maamar groups for a chapter.
    Returns `(has_year_header, groups)`.
    """
    plains = plain_segs if plain_segs is not None else [strip_html(h) for h in html_segs]
    n = len(plains)
    if n == 0:
        return False, []
    has_hdr = n >= 2 and is_short_year_header(plains[0])
    body_start = 2 if has_hdr else 1
    if n - body_start + 1 <= 1:
        return has_hdr, [[body_start, n]]

    starts = [body_start]
    for s_idx in range(body_start + 1, n + 1):
        txt = norm_quotes(plains[s_idx - 1])
        bold = norm_quotes(extract_bold_prefix(html_segs[s_idx - 1])) if s_idx <= len(html_segs) else ""
        bold_words = [w for w in bold.split() if len(w) >= 2]
        cont_rx = _get_continuation_open_re()
        fresh_rx = _get_fresh_topic_open_re()
        has_fresh = bool(fresh_rx.match(txt))
        is_cont = bool(cont_rx.match(txt)) and not has_fresh
        has_multi_bold = len(bold_words) >= 2 and (bool(fresh_rx.match(bold)) or not cont_rx.match(bold))
        # A plain non-continuation opening with bold marker also hints at a new maamar
        if has_multi_bold or has_fresh or (bold and not is_cont and not txt.startswith("ו")):
            starts.append(s_idx)

    groups: list[list[int]] = []
    for idx, st in enumerate(starts):
        en = (starts[idx + 1] - 1) if idx + 1 < len(starts) else n
        groups.append([st, en])
    return has_hdr, groups


def detect_bundled_shard_splits(
    doc: dict[str, Any],
    *,
    learning_path: Path | None = None,
) -> list[int]:
    """Return 1-based `seg_index` split points inside an assembled shard that open a separate discourse.

    Fires when a body segment (`seg_index >= 3`, following a terminal `:` on the preceding body segment)
    opens with a `splitter_fresh_topic_openers` cue (`עוד יש לומר בענין ...`) and NOT a continuation cue.
    """
    segs = [s for s in (doc.get("segments") or []) if isinstance(s, dict)]
    if not segs:
        return []
    fresh_rx = _get_fresh_topic_open_re(learning_path=learning_path)
    if len(segs) == 1:
        only_seg = segs[0]
        s_idx_only = int(only_seg.get("seg_index") or 0)
        only_raw = norm_quotes(str(only_seg.get("source_raw") or "")).lstrip()
        if s_idx_only >= 3 and only_seg.get("discourse_role") != "year_header" and fresh_rx.match(only_raw):
            return [s_idx_only]
        return []
    if len(segs) < 3:
        return []
    split_starts: list[int] = []
    for idx in range(2, len(segs)):
        prev_seg = segs[idx - 1]
        cur_seg = segs[idx]
        if prev_seg.get("discourse_role") == "year_header" or cur_seg.get("discourse_role") == "year_header":
            continue
        prev_raw = str(prev_seg.get("source_raw") or "").rstrip()
        cur_raw = norm_quotes(str(cur_seg.get("source_raw") or "")).lstrip()
        if not prev_raw.endswith(":") or not cur_raw:
            continue
        if (
            idx == len(segs) - 1
            and cur_seg.get("discourse_role") == "chasima"
            and not cur_raw.startswith(("עוד יש לומר בענין", 'עוד י"ל בענין'))
        ):
            continue
        if fresh_rx.match(cur_raw):
            split_starts.append(int(cur_seg.get("seg_index") or (idx + 1)))
    return split_starts


def compact_seg_preview(plain: str) -> str:
    words = plain.strip().split()
    if len(words) <= 55:
        return " ".join(words)
    return " ".join(words[:35]) + " ... / ... " + " ".join(words[-18:])


def load_section_chapters(sec_id: str, sefaria_book_ref: str) -> list[dict[str, Any]]:
    sec_slug = safe_slug(sec_id)
    text_file = RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
    per_ch_files = sorted(NAKDAN_DIR.glob(f"nakdan_{sec_slug}_*.json"))
    sec_nikud_file = NAKDAN_DIR / f"shem_mishmuel_{sec_slug}_nikud.json"

    html_chs: list[list[str]] = []
    if text_file.exists():
        raw_t = json.loads(text_file.read_text(encoding="utf-8")).get("he") or []
        if raw_t and isinstance(raw_t[0], str):
            raw_t = [raw_t]
        html_chs = raw_t

    chapters: list[dict[str, Any]] = []
    if per_ch_files:
        for nf in per_ch_files:
            nd = json.loads(nf.read_text(encoding="utf-8"))
            ch = int(nd["chapter"])
            raw_l = [strip_html(s) for s in nd["raw"]]
            nk_l = [strip_html(s) for s in nd["nikud"]]
            html_l = html_chs[ch - 1] if ch <= len(html_chs) else raw_l
            chapters.append(
                {
                    "chapter": ch,
                    "sefaria_ref": nd.get("sefaria_ref") or f"{sefaria_book_ref} {ch}",
                    "html": html_l,
                    "raw": raw_l,
                    "nikud": nk_l,
                }
            )
    elif html_chs:
        nk_chs = json.loads(sec_nikud_file.read_text(encoding="utf-8")) if sec_nikud_file.exists() else []
        for ch, h_list in enumerate(html_chs, 1):
            raw_l = [strip_html(s) for s in h_list]
            nk_l = [strip_html(s) for s in nk_chs[ch - 1]] if ch <= len(nk_chs) else raw_l
            chapters.append(
                {
                    "chapter": ch,
                    "sefaria_ref": f"{sefaria_book_ref} {ch}",
                    "html": h_list,
                    "raw": raw_l,
                    "nikud": nk_l,
                }
            )
    return chapters


def _pack_batches_with_tail_merge(
    items: list[dict[str, Any]],
    out_dir: Path,
    prefix: str,
    max_bytes: int,
    *,
    tail_merge_bytes: int = 44_000,
    min_tail: int = 2,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_f in out_dir.glob(f"{prefix}_*.json"):
        old_f.unlink()
    if not items:
        return 0

    batches = pack_batches(
        items,
        target_bytes=max_bytes,
        max_bytes=tail_merge_bytes,
        hard_cap_bytes=46_080,
        min_tail_items=min_tail,
    )
    for b_idx, batch in enumerate(batches, 1):
        atomic_write_json(out_dir / f"{prefix}_{b_idx:02d}.json", batch, indent=None)
    return len(batches)


def write_split_batches(run_dir: Path, chapter_records: list[dict[str, Any]]) -> tuple[int, int]:
    """Write `split_plan.json` and compact `split_batches/sbatch_XX.json` (<= 35 KB, tail-merged <= 44 KB)."""
    batches_dir = run_dir / "split_batches"
    atomic_write_json(run_dir / "split_plan.json", chapter_records)

    multi_items = [
        {
            "k": rec["chapter_key"],
            "ref": rec["sefaria_ref"],
            "occ": rec["occ_label"],
            "body_start": rec["body_start"],
            "last_seg": rec["last_seg"],
            "proposed": rec["proposed_groups"],
            "segs": rec["previews"],
        }
        for rec in chapter_records
        if rec["needs_llm"]
    ]

    b_idx = _pack_batches_with_tail_merge(
        multi_items, batches_dir, "sbatch", MAX_SPLIT_BATCH_BYTES, tail_merge_bytes=44_000, min_tail=2
    )
    auto_cnt = sum(1 for r in chapter_records if not r["needs_llm"])
    print(
        f"Prepared {len(chapter_records)} chapter(s): {auto_cnt} auto-resolved (<=1 body seg), "
        f"{len(multi_items)} multi-segment -> {b_idx} compact split batch(es) in {batches_dir}"
    )
    return len(multi_items), b_idx


def cmd_prepare_existing(run_dir: Path) -> int:
    run_dir.mkdir(parents=True, exist_ok=True)
    shards_by_chapter: dict[str, dict[str, Any]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        ch_ref = doc["provenance"].get("source_chapter_ref") or doc["provenance"]["sefaria_ref"]
        m_ch = re.search(r"\s(\d+)(?::\d+(?:-\d+)?)?$", ch_ref)
        ch_num = int(m_ch.group(1)) if m_ch else 1
        key = f"{doc['section_id']}:{ch_num}"
        if key not in shards_by_chapter:
            shards_by_chapter[key] = {
                "section_id": doc["section_id"],
                "volume_id": doc["volume_id"],
                "chapter": ch_num,
                "sefaria_ref": f"{ch_ref.split(':')[0]}",
                "year": doc["year"],
                "occasion": doc["occasion"],
                "shards": [],
            }
        shards_by_chapter[key]["shards"].append((sp, doc))

    html_cache: dict[str, list[list[str]]] = {}
    for sec_id in sorted({v["section_id"] for v in shards_by_chapter.values()}):
        tf = RAW_DIR / f"shem_mishmuel_{safe_slug(sec_id)}_text.json"
        if tf.exists():
            he_chs = json.loads(tf.read_text(encoding="utf-8")).get("he") or []
            if he_chs and isinstance(he_chs[0], str):
                he_chs = [he_chs]
            html_cache[sec_id] = he_chs

    records: list[dict[str, Any]] = []
    for key, info in sorted(shards_by_chapter.items(), key=lambda kv: (kv[1]["section_id"], kv[1]["chapter"])):
        sec_id = info["section_id"]
        ch_num = info["chapter"]
        # Reconstruct chapter segments ordered by original Sefaria segment index
        seg_map: dict[int, str] = {}
        for _sp, doc in info["shards"]:
            for seg in doc["segments"]:
                m_s = re.search(r":(\d+)$", seg["sefaria_segment_ref"])
                s_i = int(m_s.group(1)) if m_s else seg["seg_index"]
                seg_map[s_i] = seg["source_raw"]
        max_s = max(seg_map)
        plain_segs = [seg_map[i] for i in range(1, max_s + 1)]
        html_chs = html_cache.get(sec_id, [])
        html_segs = html_chs[ch_num - 1] if ch_num <= len(html_chs) else plain_segs

        has_hdr, proposed = propose_chapter_splits(html_segs, plain_segs)
        body_start = 2 if has_hdr else 1
        needs_llm = (max_s - body_start + 1) >= 2
        previews = []
        if needs_llm:
            for s_i in range(body_start, max_s + 1):
                b_pref = extract_bold_prefix(html_segs[s_i - 1]) if s_i <= len(html_segs) else ""
                previews.append([s_i, b_pref, compact_seg_preview(plain_segs[s_i - 1])])

        records.append(
            {
                "chapter_key": key,
                "section_id": sec_id,
                "volume_id": info["volume_id"],
                "chapter": ch_num,
                "sefaria_ref": info["sefaria_ref"],
                "year": info["year"],
                "occ_label": info["occasion"]["label_he"],
                "occasion": info["occasion"],
                "has_year_header": has_hdr,
                "body_start": body_start,
                "last_seg": max_s,
                "needs_llm": needs_llm,
                "proposed_groups": proposed,
                "previews": previews,
            }
        )

    write_split_batches(run_dir, records)
    return 0


def cmd_prepare_run(plan_path: Path, run_dir: Path) -> int:
    run_dir.mkdir(parents=True, exist_ok=True)
    plan = RangePlan.model_validate(json.loads(plan_path.read_text(encoding="utf-8")))
    records: list[dict[str, Any]] = []

    for tgt in plan.targets:
        sec_id = tgt.section_id
        chapters = load_section_chapters(sec_id, tgt.sefaria_book_ref)
        active_year = ('תרע"א', 5671)
        hdr_filter = re.compile(tgt.header_filter_regex) if tgt.header_filter_regex else None

        for ch_obj in chapters:
            ch_num = ch_obj["chapter"]
            if tgt.chapter_start and ch_num < tgt.chapter_start:
                continue
            if tgt.chapter_end and ch_num > tgt.chapter_end:
                continue
            plain_segs = ch_obj["raw"]
            html_segs = ch_obj["html"]
            if not plain_segs:
                continue

            active_year, occ = parse_year_and_occasion(plain_segs[0], active_year, sec_id, tgt.section_type)
            yr_he, yr_num = active_year

            if hdr_filter and not (
                hdr_filter.search(plain_segs[0]) or (len(plain_segs) > 1 and hdr_filter.search(plain_segs[1][:120]))
            ):
                continue
            if tgt.virtual_occasion_tag and tgt.virtual_occasion_tag not in occ["tags"]:
                occ["tags"].append(tgt.virtual_occasion_tag)
            if tgt.year_min and yr_num < tgt.year_min:
                continue
            if tgt.year_max and yr_num > tgt.year_max:
                continue

            has_hdr, proposed = propose_chapter_splits(html_segs, plain_segs)
            body_start = 2 if has_hdr else 1
            max_s = len(plain_segs)
            needs_llm = (max_s - body_start + 1) >= 2
            previews = []
            if needs_llm:
                for s_i in range(body_start, max_s + 1):
                    b_pref = extract_bold_prefix(html_segs[s_i - 1]) if s_i <= len(html_segs) else ""
                    previews.append([s_i, b_pref, compact_seg_preview(plain_segs[s_i - 1])])

            era_code, era_he = era_for_year(yr_num)
            records.append(
                {
                    "chapter_key": f"{sec_id}:{ch_num}",
                    "section_id": sec_id,
                    "volume_id": tgt.volume_id,
                    "section_type": tgt.section_type,
                    "section_title_he": tgt.title_he,
                    "section_order": tgt.order,
                    "sefaria_book_ref": tgt.sefaria_book_ref,
                    "chapter": ch_num,
                    "sefaria_ref": ch_obj["sefaria_ref"],
                    "year": {"hebrew": yr_he, "numeric": yr_num, "historical_era": era_code, "era_label_he": era_he},
                    "occ_label": occ["label_he"],
                    "occasion": occ,
                    "has_year_header": has_hdr,
                    "body_start": body_start,
                    "last_seg": max_s,
                    "needs_llm": needs_llm,
                    "proposed_groups": proposed,
                    "previews": previews,
                }
            )

    write_split_batches(run_dir, records)
    return 0


def verify_split_outputs(run_dir: Path) -> int:
    plan_path = run_dir / "split_plan.json"
    if not plan_path.exists():
        print(f"SPLIT CHECK FAILED: Missing {plan_path}")
        return 2
    records = json.loads(plan_path.read_text(encoding="utf-8"))

    authored_by_k: dict[str, list[list[int]]] = {}
    auth_dir = run_dir / "split_authored"
    if auth_dir.exists():
        for item in load_verdicts_deterministic(auth_dir, pattern="sauthored_*.json", dedupe_by_id=False):
            k = item.get("k") or item.get("chapter_key")
            grps = item.get("groups")
            if k and isinstance(grps, list):
                authored_by_k[k] = grps

    failed_items: list[dict[str, Any]] = []
    final_chapters: dict[str, Any] = {}

    for rec in records:
        k = rec["chapter_key"]
        b_start = rec["body_start"]
        last_s = rec["last_seg"]
        if not rec["needs_llm"]:
            final_chapters[k] = {**rec, "groups": rec["proposed_groups"]}
            continue

        grps = authored_by_k.get(k)
        reasons: list[str] = []
        if not grps:
            reasons.append("missing_chapter_in_split_authored")
        else:
            expected_next = b_start
            for gi, g in enumerate(grps):
                if not isinstance(g, list) or len(g) != 2 or not all(isinstance(x, int) for x in g):
                    reasons.append(f"bad_group_{gi}:{g}")
                    break
                gs, ge = g
                if gs != expected_next:
                    reasons.append(f"gap_or_overlap_at_group_{gi}:expected_{expected_next}_got_{gs}")
                    break
                if ge < gs or ge > last_s:
                    reasons.append(f"invalid_end_at_group_{gi}:{g}_max_{last_s}")
                    break
                expected_next = ge + 1
            if not reasons and expected_next != last_s + 1:
                reasons.append(f"incomplete_tail:ended_at_{expected_next - 1}_expected_{last_s}")

        if reasons:
            failed_items.append(
                {
                    "k": k,
                    "ref": rec["sefaria_ref"],
                    "occ": rec["occ_label"],
                    "body_start": b_start,
                    "last_seg": last_s,
                    "proposed": rec["proposed_groups"],
                    "segs": rec["previews"],
                    "retry_reasons": reasons,
                }
            )
        else:
            final_chapters[k] = {**rec, "groups": grps}

    retry_dir = run_dir / "retry_split_batches"
    if retry_dir.exists():
        for rf in retry_dir.glob("*.json"):
            rf.unlink()

    if failed_items:
        retry_dir.mkdir(parents=True, exist_ok=True)
        retry_batches = pack_batches(
            failed_items,
            target_bytes=MAX_SPLIT_BATCH_BYTES,
            max_bytes=44_000,
            hard_cap_bytes=46_080,
            min_tail_items=1,
        )
        r_idx = 0
        for r_idx, r_batch in enumerate(retry_batches, 1):
            atomic_write_json(retry_dir / f"retry_sbatch_{r_idx:02d}.json", r_batch, indent=None)
        print(f"SPLIT CHECK FAILED: {len(failed_items)} chapter(s) failed -> {retry_dir} ({r_idx} batch(es))")
        return 2

    out_path = run_dir / "split_chapters.json"
    atomic_write_json(out_path, {"chapters": list(final_chapters.values())})
    if run_dir.resolve().is_relative_to(ROOT.resolve()):
        new_cont_cues: list[str] = []
        for ch_rec in final_chapters.values():
            if not ch_rec.get("needs_llm"):
                continue
            prop_starts = {int(g[0]) for g in (ch_rec.get("proposed_groups") or []) if isinstance(g, list) and g}
            auth_starts = {int(g[0]) for g in (ch_rec.get("groups") or []) if isinstance(g, list) and g}
            prev_by_s = {
                int(p[0]): str(p[2] or "")
                for p in (ch_rec.get("previews") or [])
                if isinstance(p, list) and len(p) >= 3
            }
            for merged_s in sorted(prop_starts - auth_starts):
                lead_toks = norm_quotes(prev_by_s.get(merged_s, "")).split()
                if lead_toks:
                    w0 = lead_toks[0].strip(".,;:?!()[]")
                    if len(w0) >= 3 and all("\u05d0" <= c <= "\u05ea" or c == '"' for c in w0):
                        new_cont_cues.append(w0[1:] if (len(w0) >= 4 and w0.startswith("ו")) else w0)
        if new_cont_cues:
            AdaptiveLearningStore.locked_update(
                DEFAULT_LEARNING_PATH,
                lambda store: record_pattern_feedback(
                    store,
                    pattern_id="splitter_continuation_openers",
                    tokens=new_cont_cues,
                    action="add",
                    source_id=run_dir.name,
                    run_id=f"split_check:{run_dir.name}",
                ),
            )
    tot_maamarim = sum(len(c["groups"]) for c in final_chapters.values())
    print(f"SPLIT CHECK PASSED: {len(final_chapters)} chapters -> {tot_maamarim} cohesive maamarim -> {out_path}")
    return 0


def _build_sefaria_range_ref(chapter_ref: str, s1: int, s2: int, is_whole_chapter: bool) -> str:
    if is_whole_chapter:
        return chapter_ref
    if s1 == s2:
        return f"{chapter_ref}:{s1}"
    return f"{chapter_ref}:{s1}-{s2}"


def _build_sefaria_url(sref: str) -> str:
    # Convert "Shem MiShmuel, Vayeshev 1:6-7" -> "https://www.sefaria.org/Shem_MiShmuel,_Vayeshev.1.6-7"
    parts = sref.rsplit(" ", 1)
    if len(parts) == 2 and re.match(r"^\d+(?::\d+(?:-\d+)?)?$", parts[1]):
        return f"https://www.sefaria.org/{parts[0].replace(' ', '_')}.{parts[1].replace(':', '.')}"
    return f"https://www.sefaria.org/{sref.replace(' ', '_').replace(':', '.')}"


def cmd_apply_run(run_dir: Path) -> int:
    split_doc = json.loads((run_dir / "split_chapters.json").read_text(encoding="utf-8"))
    chapters = split_doc["chapters"]

    loaded_by_sec_ch: dict[tuple[str, int], dict[str, Any]] = {}
    for rec in chapters:
        sec_id = rec["section_id"]
        if (sec_id, rec["chapter"]) not in loaded_by_sec_ch:
            for ch_obj in load_section_chapters(sec_id, rec["sefaria_book_ref"]):
                loaded_by_sec_ch[(sec_id, ch_obj["chapter"])] = ch_obj

    seq_by_sec_year: Counter[tuple[str, int]] = Counter()
    replacing_refs = {str(rec.get("sefaria_ref") or "").strip() for rec in chapters if rec.get("sefaria_ref")}
    for sec_id in sorted({str(rec["section_id"]) for rec in chapters}):
        sec_dir = SHARDS_DIR / sec_id
        if not sec_dir.exists():
            continue
        for sp in sorted(sec_dir.glob("*.json")):
            try:
                ex_doc = json.loads(sp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            ex_prov = str((ex_doc.get("provenance") or {}).get("sefaria_ref") or "").strip()
            ex_base = re.sub(r":\d+(?:-\d+)?$", "", ex_prov)
            if ex_prov in replacing_refs or ex_base in replacing_refs:
                continue
            ex_yr = int((ex_doc.get("year") or {}).get("numeric") or 0)
            ex_seq = int(ex_doc.get("sequence_in_year") or 0)
            if not ex_seq:
                m_seq = re.search(r"-(\d+)$", str(ex_doc.get("maamar_id") or ""))
                if m_seq:
                    ex_seq = int(m_seq.group(1))
            if ex_yr and ex_seq > seq_by_sec_year[(sec_id, ex_yr)]:
                seq_by_sec_year[(sec_id, ex_yr)] = ex_seq

    units: list[dict[str, Any]] = []

    for rec in chapters:
        sec_id = rec["section_id"]
        ch_num = rec["chapter"]
        ch_obj = loaded_by_sec_ch[(sec_id, ch_num)]
        yr_num = rec["year"]["numeric"]
        groups: list[list[int]] = rec["groups"]
        ch_cnt = len(groups)
        has_hdr = rec["has_year_header"]

        for g_idx, (g_start, g_end) in enumerate(groups, 1):
            seq_by_sec_year[(sec_id, yr_num)] += 1
            seq = seq_by_sec_year[(sec_id, yr_num)]
            mid = f"{sec_id}-{yr_num}-{seq:02d}"

            orig_segs = []
            if g_idx == 1 and has_hdr:
                orig_segs.append(1)
            orig_segs.extend(range(g_start, g_end + 1))

            is_whole = ch_cnt == 1 and orig_segs[0] == 1 and orig_segs[-1] == len(ch_obj["raw"])
            s_ref = _build_sefaria_range_ref(rec["sefaria_ref"], orig_segs[0], orig_segs[-1], is_whole)
            s_url = _build_sefaria_url(s_ref)

            segs_out = []
            for new_s_idx, orig_s in enumerate(orig_segs, 1):
                segs_out.append(
                    {
                        "seg_index": new_s_idx,
                        "orig_seg_index": orig_s,
                        "sefaria_segment_ref": f"{rec['sefaria_ref']}:{orig_s}",
                        "raw": ch_obj["raw"][orig_s - 1],
                        "nikud": ch_obj["nikud"][orig_s - 1],
                        "is_year_header": (orig_s == 1 and has_hdr),
                    }
                )

            units.append(
                {
                    "maamar_id": mid,
                    "volume_id": rec["volume_id"],
                    "section_id": sec_id,
                    "section_type": rec["section_type"],
                    "section_title_he": rec["section_title_he"],
                    "section_order": rec["section_order"],
                    "sefaria_book_ref": rec["sefaria_book_ref"],
                    "sequence_in_year": seq,
                    "chapter": ch_num,
                    "source_chapter_ref": rec["sefaria_ref"],
                    "maamar_index_in_chapter": g_idx,
                    "chapter_maamar_count": ch_cnt,
                    "sefaria_ref": s_ref,
                    "sefaria_url": s_url,
                    "year": rec["year"],
                    "occasion": rec["occasion"],
                    "segments": segs_out,
                }
            )

    out_path = run_dir / "split_units.json"
    atomic_write_json(out_path, {"units": units})
    print(f"Built {len(units)} split maamar unit(s) from {len(chapters)} chapter(s) -> {out_path}")
    return 0


def cmd_apply_existing(run_dir: Path) -> int:
    split_doc = json.loads((run_dir / "split_chapters.json").read_text(encoding="utf-8"))
    chapters = split_doc["chapters"]

    # Index all existing shards by (sefaria_segment_ref)
    old_shards_by_mid: dict[str, dict[str, Any]] = {}
    seg_by_sref: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        old_shards_by_mid[doc["maamar_id"]] = doc
        for seg in doc["segments"]:
            seg_by_sref[seg["sefaria_segment_ref"]] = (doc, seg)

    rt_doc = json.loads(RT_OVERRIDES_PATH.read_text(encoding="utf-8"))
    old_rt_ov: dict[str, str] = rt_doc.get("overrides", {})

    # Pre-index RT overrides by (old_mid, old_seg_index)
    rt_by_old_seg: dict[tuple[str, int], list[tuple[int, str, str]]] = defaultdict(list)
    for k, val in old_rt_ov.items():
        o_mid, o_seg_s, cs_s, abbr = k.split(":", 3)
        rt_by_old_seg[(o_mid, int(o_seg_s))].append((int(cs_s), abbr, val))

    migrated_dir = run_dir / "migrated_shards"
    if migrated_dir.exists():
        for f in migrated_dir.rglob("*.json"):
            f.unlink()
    migrated_dir.mkdir(parents=True, exist_ok=True)

    seq_by_sec_year: Counter[tuple[str, int]] = Counter()
    seg_migration_map: dict[str, dict[str, Any]] = {}
    old_to_new_mids: dict[str, list[str]] = defaultdict(list)
    migrated_shards: dict[str, dict[str, Any]] = {}
    new_rt_ov: dict[str, str] = {}
    full_packets_meta: list[dict[str, Any]] = []
    author_batch_items: list[dict[str, Any]] = []

    for rec in chapters:
        sec_id = rec["section_id"]
        ch_ref = rec["sefaria_ref"]
        yr_num = rec["year"]["numeric"]
        groups: list[list[int]] = rec["groups"]
        ch_cnt = len(groups)
        has_hdr = rec["has_year_header"]

        for g_idx, (g_start, g_end) in enumerate(groups, 1):
            seq_by_sec_year[(sec_id, yr_num)] += 1
            seq = seq_by_sec_year[(sec_id, yr_num)]
            new_mid = f"{sec_id}-{yr_num}-{seq:02d}"

            orig_segs: list[int] = []
            if g_idx == 1 and has_hdr:
                orig_segs.append(1)
            orig_segs.extend(range(g_start, g_end + 1))

            # Collect parent shard metadata (all segments in one chapter come from one parent shard in the 96-shard corpus)
            parent_doc = seg_by_sref[f"{ch_ref}:{orig_segs[0]}"][0]
            old_mid = parent_doc["maamar_id"]
            old_to_new_mids[old_mid].append(new_mid)

            is_whole = ch_cnt == 1 and orig_segs[0] == 1 and orig_segs[-1] == rec["last_seg"]
            new_sref = _build_sefaria_range_ref(ch_ref, orig_segs[0], orig_segs[-1], is_whole)
            new_url = _build_sefaria_url(new_sref)

            # Map old_seg_index -> new_seg_index
            old_to_new_seg: dict[int, int] = {}
            new_segments: list[dict[str, Any]] = []
            for new_s_idx, orig_s in enumerate(orig_segs, 1):
                sref_seg = f"{ch_ref}:{orig_s}"
                p_doc, old_seg = seg_by_sref[sref_seg]
                old_s_idx = old_seg["seg_index"]
                old_to_new_seg[old_s_idx] = new_s_idx

                seg_migration_map[sref_seg] = {
                    "old_mid": p_doc["maamar_id"],
                    "old_seg_index": old_s_idx,
                    "new_mid": new_mid,
                    "new_seg_index": new_s_idx,
                }

                # Remap RT contextual overrides
                for cs_i, abbr, exp_val in rt_by_old_seg.get((p_doc["maamar_id"], old_s_idx), []):
                    new_key = f"{new_mid}:{new_s_idx}:{cs_i}:{abbr}"
                    new_rt_ov[new_key] = exp_val

                # Strip biur_he / elucidation_woven_he; preserve editorial.punct_edits & sub_segments ranges
                new_seg: dict[str, Any] = {
                    "seg_index": new_s_idx,
                    "sefaria_segment_ref": sref_seg,
                    "discourse_role": old_seg["discourse_role"],
                    "source_raw": old_seg["source_raw"],
                    "source_nikud": old_seg["source_nikud"],
                    "rashei_tevos": rtr.extract_rashei_tevos(
                        old_seg["source_raw"], maamar_id=new_mid, seg_index=new_s_idx, contextual_overrides=new_rt_ov
                    ),
                }
                if ch_cnt == 1 and old_seg.get("resolves_kushya_ids"):
                    new_seg["resolves_kushya_ids"] = list(old_seg["resolves_kushya_ids"])
                elif ch_cnt == 1:
                    new_seg["resolves_kushya_ids"] = []
                if ch_cnt == 1 and old_seg.get("kinyan_prompt_he"):
                    new_seg["kinyan_prompt_he"] = old_seg["kinyan_prompt_he"]

                old_ed = old_seg.get("editorial") or {}
                new_ed: dict[str, Any] = {}
                if old_ed.get("punct_edits"):
                    new_ed["punct_edits"] = old_ed["punct_edits"]
                if old_ed.get("sub_segments"):
                    new_ed["sub_segments"] = [
                        {
                            "sub_index": sb["sub_index"],
                            "raw_start": sb["raw_start"],
                            "raw_end": sb["raw_end"],
                        }
                        for sb in old_ed["sub_segments"]
                    ]
                if new_ed:
                    new_seg["editorial"] = new_ed
                new_segments.append(new_seg)

            # Filter and remap citations belonging to segments in this child maamar
            new_citations: list[dict[str, Any]] = []
            for cit in parent_doc.get("citations", []):
                o_s = cit["seg_index"]
                if o_s not in old_to_new_seg:
                    continue
                c_copy = json.loads(json.dumps(cit, ensure_ascii=False))
                c_copy["seg_index"] = old_to_new_seg[o_s]
                new_citations.append(c_copy)

            # Re-elect opening_catalyst if split orphaned it from this child chapter
            if new_citations and not any(c.get("usage_role") == "opening_catalyst" for c in new_citations):
                body_seg_indices = {
                    s["seg_index"]
                    for s in new_segments
                    if not (s.get("discourse_role") == "year_header" and len((s.get("source_raw") or "").strip()) < 45)
                }
                role_rank = {
                    "kushya_target": 0,
                    "proof_text": 1,
                    "diyuk_wording": 2,
                    "resolved_contradiction": 3,
                    "supporting_illustration": 4,
                }
                eligible = sorted(
                    new_citations,
                    key=lambda c: (
                        0 if c["seg_index"] in body_seg_indices else 1,
                        c["seg_index"],
                        role_rank.get(c.get("usage_role", ""), 5),
                        c.get("source_anchor", {}).get("char_start", 0),
                    ),
                )
                eligible[0]["usage_role"] = "opening_catalyst"

            # Filter and remap existing verified parallels, tagging tier="iyun"
            new_parallels: list[dict[str, Any]] = []
            for par in parent_doc.get("parallels", []):
                o_s = par["seg_index"]
                if o_s not in old_to_new_seg:
                    continue
                p_copy = json.loads(json.dumps(par, ensure_ascii=False))
                p_copy["seg_index"] = old_to_new_seg[o_s]
                p_copy["tier"] = p_copy.get("tier") or "iyun"
                new_parallels.append(p_copy)

            # Compute dibur_hamatchil_he for this child maamar
            first_body = next(
                (
                    s
                    for s in new_segments
                    if not (s["discourse_role"] == "year_header" and len(s["source_raw"].strip()) < 45)
                ),
                new_segments[0],
            )
            dh_he = trim_word_boundary(" ".join(first_body["source_raw"].split()[:10]), 68)

            # Build staged migrated shard
            new_doc: dict[str, Any] = {
                "schema_version": "2.0.0",
                "maamar_id": new_mid,
                "volume_id": parent_doc["volume_id"],
                "section_id": sec_id,
                "sequence_in_year": seq,
                "year": rec["year"],
                "occasion": rec["occasion"],
                "title": {
                    "header_he": parent_doc["title"]["header_he"] if ch_cnt == 1 else "",
                    **(
                        {"subtitle_he": parent_doc["title"]["subtitle_he"]}
                        if ch_cnt == 1 and parent_doc["title"].get("subtitle_he")
                        else {}
                    ),
                    "dibur_hamatchil_he": parent_doc["title"]["dibur_hamatchil_he"] if ch_cnt == 1 else dh_he,
                },
                "provenance": {
                    "sefaria_ref": new_sref,
                    "sefaria_url": new_url,
                    "source_version_title": parent_doc["provenance"]["source_version_title"],
                    "source_chapter_ref": ch_ref,
                    "maamar_index_in_chapter": g_idx,
                    "chapter_maamar_count": ch_cnt,
                },
                "mavo": parent_doc["mavo"]
                if ch_cnt == 1
                else {
                    "summary_he": "",
                    "opening_anchor": parent_doc["mavo"]["opening_anchor"],
                    "kushyos": [],
                    "core_yesod": {"statement_he": "", "intellectual_roots": []},
                    "avodah_takeaway_he": "",
                },
                "segments": new_segments,
                "citations": new_citations,
                "parallels": new_parallels,
                "theme_memberships": parent_doc.get("theme_memberships", []) if ch_cnt == 1 else [],
            }
            migrated_shards[new_mid] = new_doc
            sec_out_dir = migrated_dir / sec_id
            atomic_write_json(sec_out_dir / f"{new_mid}.json", new_doc)

            # Prepare Option C authoring item (`full` for split child maamarim, `delta_gloss` for unsplit 1-group chapters)
            author_mode = "full" if ch_cnt > 1 else "delta_gloss"
            segs_for_llm: list[dict[str, Any]] = []
            for seg in new_segments:
                is_hdr = seg["discourse_role"] == "year_header" and len(seg["source_raw"].strip()) < 45
                if is_hdr:
                    if author_mode == "full":
                        segs_for_llm.append({"s": seg["seg_index"], "hdr_only": True, "txt": seg["source_raw"]})
                    continue
                subs = (seg.get("editorial") or {}).get("sub_segments")
                if subs:
                    segs_for_llm.append(
                        {
                            "s": seg["seg_index"],
                            "subs": [
                                [sb["sub_index"], seg["source_raw"][sb["raw_start"] : sb["raw_end"]]] for sb in subs
                            ],
                        }
                    )
                else:
                    segs_for_llm.append({"s": seg["seg_index"], "txt": seg["source_raw"]})

            if author_mode == "full":
                cits_hint = [
                    [
                        c["seg_index"],
                        c["display_ref_he"],
                        c["sefaria_ref"],
                        trim_word_boundary(c["source_anchor"]["exact_text"], 60),
                    ]
                    for c in new_citations[:8]
                    if not c["sefaria_ref"].startswith("External:")
                ]
                batch_it: dict[str, Any] = {
                    "id": new_mid,
                    "mode": "full",
                    "sec": section_title_he(sec_id),
                    "yr": rec["year"]["hebrew"],
                    "occ": rec["occ_label"],
                    "segs": segs_for_llm,
                    "cits_hint": cits_hint,
                }
            else:
                batch_it = {
                    "id": new_mid,
                    "mode": "delta_gloss",
                    "hdr": new_doc["title"]["header_he"],
                    "segs": segs_for_llm,
                }

            author_batch_items.append(batch_it)
            full_packets_meta.append(
                {
                    "maamar_id": new_mid,
                    "author_mode": author_mode,
                    "section_id": sec_id,
                    "year": rec["year"],
                    "occasion": rec["occasion"],
                    "segments": [
                        {
                            "seg_index": s["seg_index"],
                            "source_raw": s["source_raw"],
                            "is_year_header": (
                                s["discourse_role"] == "year_header" and len(s["source_raw"].strip()) < 45
                            ),
                            "sub_count": len((s.get("editorial") or {}).get("sub_segments", [])),
                        }
                        for s in new_segments
                    ],
                    "candidate_parallels": [],
                }
            )

    # Enforce 100% lossless preservation of all contextual RT overrides & segments (survives python -O)
    gate(
        len(new_rt_ov) == len(old_rt_ov),
        "maamar_splitter",
        "rt_override_count_mismatch",
        f"RT override count mismatch: migrated {len(new_rt_ov)} != original {len(old_rt_ov)}!",
    )
    orig_seg_total = sum(len(d["segments"]) for d in old_shards_by_mid.values())
    gate(
        len(seg_migration_map) == orig_seg_total,
        "maamar_splitter",
        "segment_count_mismatch",
        f"Migrated segment count ({len(seg_migration_map)}) does not match original ({orig_seg_total})!",
    )

    # Remap themes.json pathways to exact child maamarim using anchor & distinctive angle similarity
    old_themes = json.loads(THEMES_PATH.read_text(encoding="utf-8"))
    new_themes = json.loads(json.dumps(old_themes, ensure_ascii=False))
    for thm in new_themes.get("themes", []):
        anchor_refs = {a["sefaria_ref"] for a in thm.get("shared_canonical_anchors", [])}
        for step in thm.get("study_pathway", []):
            o_mid = step["maamar_id"]
            cands = old_to_new_mids.get(o_mid, [])
            if len(cands) == 1:
                step["maamar_id"] = cands[0]
            elif len(cands) > 1:
                ang_words = {w for w in re.findall(r"[\u05D0-\u05EA]{3,}", step.get("distinctive_angle_he", ""))}
                best_c = cands[0]
                best_sc = (-1, -1)
                for cmid in cands:
                    cdoc = migrated_shards[cmid]
                    c_refs = {c["sefaria_ref"] for c in cdoc["citations"]}
                    ref_hits = len(anchor_refs & c_refs)
                    txt_words = set(
                        re.findall(r"[\u05D0-\u05EA]{3,}", " ".join(s["source_raw"] for s in cdoc["segments"]))
                    )
                    w_hits = len(ang_words & txt_words)
                    sc = (ref_hits, w_hits)
                    if sc > best_sc:
                        best_sc = sc
                        best_c = cmid
                step["maamar_id"] = best_c

    atomic_write_json(
        run_dir / "migration_map.json",
        {
            "old_to_new_mids": dict(old_to_new_mids),
            "segments_by_sref": seg_migration_map,
            "migrated_sections": sorted({d["section_id"] for d in migrated_shards.values()}),
        },
    )
    rt_out = dict(rt_doc)
    rt_out["count"] = len(new_rt_ov)
    rt_out["overrides"] = new_rt_ov
    atomic_write_json(run_dir / "migrated_rt_overrides.json", rt_out)
    atomic_write_json(run_dir / "migrated_themes.json", new_themes)
    atomic_write_json(run_dir / "deterministic_packets.json", full_packets_meta)

    # Pack separated existing_option_c_batches/batch_full_XX.json (inherit) & batch_delta_XX.json (flash)
    batches_dir = run_dir / "existing_option_c_batches"
    batches_dir.mkdir(parents=True, exist_ok=True)
    for old_b in batches_dir.glob("batch_*.json"):
        old_b.unlink()

    full_items = [x for x in author_batch_items if x["mode"] == "full"]
    delta_items = [x for x in author_batch_items if x["mode"] == "delta_gloss"]
    n_full_b = _pack_batches_with_tail_merge(
        full_items, batches_dir, "batch_full", MAX_AUTHOR_BATCH_BYTES, tail_merge_bytes=44_000, min_tail=2
    )
    n_delta_b = _pack_batches_with_tail_merge(
        delta_items, batches_dir, "batch_delta", MAX_AUTHOR_BATCH_BYTES, tail_merge_bytes=44_000, min_tail=2
    )

    total_b = sum(p.stat().st_size for p in batches_dir.glob("batch_*.json"))
    print(
        f"Applied existing corpus split -> {len(migrated_shards)} shards staged in {migrated_dir}\n"
        f"  Losslessly remapped: {len(seg_migration_map)} segments, {len(new_rt_ov)} RT overrides, "
        f"{sum(len(d['citations']) for d in migrated_shards.values())} citations, "
        f"{sum(len(d['parallels']) for d in migrated_shards.values())} parallels, {len(new_themes.get('themes', []))} themes.\n"
        f"  Authoring batches ({total_b:,} bytes): {n_full_b} batch_full_*.json ({len(full_items)} items, Model: inherit) + "
        f"{n_delta_b} batch_delta_*.json ({len(delta_items)} items, Model: flash)."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-maamar chapter splitter and Option C lossless migrator")
    ap.add_argument("--run-dir", required=True, help="Run directory under local_db/runs/<run_id>")
    ap.add_argument("--plan", default=None, help="Path to range_plan.json (for --prepare-run)")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--prepare-existing", action="store_true")
    group.add_argument("--verify-existing", action="store_true")
    group.add_argument("--apply-existing", action="store_true")
    group.add_argument("--prepare-run", action="store_true")
    group.add_argument("--verify-run", action="store_true")
    group.add_argument("--apply-run", action="store_true")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    if args.prepare_existing:
        return cmd_prepare_existing(run_dir)
    if args.verify_existing or args.verify_run:
        return verify_split_outputs(run_dir)
    if args.apply_existing:
        return cmd_apply_existing(run_dir)
    if args.prepare_run:
        plan_p = Path(args.plan) if args.plan else (run_dir / "range_plan.json")
        return cmd_prepare_run(plan_p, run_dir)
    if args.apply_run:
        return cmd_apply_run(run_dir)
    return 1


if __name__ == "__main__":
    sys.exit(main())
