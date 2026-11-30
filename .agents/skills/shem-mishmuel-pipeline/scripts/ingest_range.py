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
import difflib
import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import nikud_aligner as na  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
COCITE_DIR = RAW_DIR / "cocitations"
NAKDAN_DIR = RAW_DIR / "nakdan"
CORPUS_DIR = RAW_DIR / "corpus"

SEFARIA_API = "https://www.sefaria.org/api"
NAKDAN_API = "https://nakdan-u1-0.loadbalancer.dicta.org.il/api"

NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
HTML_TAG_RE = re.compile(r"<[^>]+>")

GERESH_HINTS = {
    "הי'": "היה", "והי'": "והיה", "שהי'": "שהיה", "יהי'": "יהיה", "שיהי'": "שיהיה",
    "בחי'": "בחינת", "ובחי'": "ובחינת", "ראוי'": "ראויה", "עלי'": "עליה",
    "אלי'": "אליה", "עשי'": "עשיה", "הוי'": "הויה", "ברי'": "בריאה",
}


def strip_html(s: str) -> str:
    s = HTML_TAG_RE.sub("", s)
    return s.replace("&nbsp;", " ").replace("&thinsp;", " ").strip()


def strip_nikud(s: str) -> str:
    return NIKUD_RE.sub("", s)


def enforce_exact_consonants(raw: str, pointed: str) -> str:
    raw_base = strip_nikud(raw)
    if strip_nikud(pointed) == raw_base:
        return pointed
    r_toks = re.findall(r"\S+|\s+", raw)
    r_stripped = [strip_nikud(t) for t in r_toks]
    p_toks = re.findall(r"\S+|\s+", pointed)
    p_stripped = [strip_nikud(t) for t in p_toks]
    sm = difflib.SequenceMatcher(None, r_stripped, p_stripped, autojunk=False)
    out: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            out.extend(p_toks[j1:j2])
        else:
            out.extend(r_toks[i1:i2])
    res = "".join(out)
    return res if strip_nikud(res) == raw_base else raw


def http_get_json(url: str, retries: int = 3) -> Any:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ShemMiShmuelStudyEdition/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            if attempt + 1 < retries:
                time.sleep(0.8 * (2 ** attempt))
    raise RuntimeError(f"HTTP GET failed after {retries} attempts for {url}: {last_err}")


def vocalize_segment(seg_raw: str, retries: int = 3) -> tuple[str, bool]:
    if not seg_raw.strip():
        return (seg_raw, True)
    overrides = na.load_overrides(ROOT / "local_db" / "rabbinic_nikud_overrides.json")
    hinted_text, recs = na.prepare_dicta_hint(seg_raw)

    payload = json.dumps(
        {
            "task": "nakdan",
            "genre": "rabbinic",
            "data": hinted_text,
            "addmorph": False,
            "keepqq": True,
            "keepktivmale": True,
            "keepmetagim": False,
        }
    ).encode("utf-8")
    for attempt in range(retries):
        req = urllib.request.Request(
            NAKDAN_API,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "ShemMiShmuelStudyEdition/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                tokens = json.loads(resp.read().decode("utf-8"))

            aligned = na.apply_dicta_response_to_raw(seg_raw, recs, tokens, overrides)

            # Verify non-trivial segments actually received nikud vowels
            heb_words = [w for w in seg_raw.split() if not na.should_skip_token_nikud(w)]
            pointed_cnt = sum(1 for w in aligned.split() if not na.should_skip_token_nikud(w) and na.has_vowel(w))
            if len(heb_words) >= 5 and pointed_cnt == 0:
                if attempt + 1 < retries:
                    time.sleep(0.8 * (2 ** attempt))
                    continue
                return (seg_raw, False)
            return (aligned, na.strip_nikud(aligned) == na.strip_nikud(seg_raw))
        except Exception:
            if attempt + 1 < retries:
                time.sleep(0.8 * (2 ** attempt))
    return (seg_raw, False)


def safe_slug(s: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", s.lower()).strip("_")


def ingest_node(target: dict[str, Any]) -> dict[str, int]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    COCITE_DIR.mkdir(parents=True, exist_ok=True)
    NAKDAN_DIR.mkdir(parents=True, exist_ok=True)
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)

    sec_slug = safe_slug(target["section_id"])
    book_ref = target["sefaria_book_ref"]
    enc_ref = urllib.parse.quote(book_ref)

    text_cache = RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
    if not text_cache.exists():
        data = http_get_json(f"{SEFARIA_API}/texts/{enc_ref}?context=0&pad=0")
        text_cache.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        data = json.loads(text_cache.read_text(encoding="utf-8"))

    he_chapters: list[list[str]] = data.get("he") or []
    if he_chapters and isinstance(he_chapters[0], str):
        he_chapters = [he_chapters]  # type: ignore[list-item]

    ch_start = target.get("chapter_start") or 1
    ch_end = min(target.get("chapter_end") or len(he_chapters), len(he_chapters))

    # Single section-wide Sefaria links call (matches fetch_sefaria.py format!)
    links_cache = RAW_DIR / f"shem_mishmuel_{sec_slug}_links.json"
    fetched_links = 0
    if not links_cache.exists():
        l_data = http_get_json(f"{SEFARIA_API}/links/{enc_ref}?with_text=1")
        all_links = l_data if isinstance(l_data, list) else []
        links_cache.write_text(json.dumps(all_links, ensure_ascii=False, indent=2), encoding="utf-8")
        fetched_links = 1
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
        m_ch = re.search(r"\s(\d+)(?::\d+)?$", aref_sm)
        ch_of_link = int(m_ch.group(1)) if m_ch else 1
        if ch_start <= ch_of_link <= ch_end:
            cat = lk.get("category", "")
            tref = lk.get("ref", "")
            if tref and cat in ("Tanakh", "Talmud", "Midrash", "Kabbalah"):
                anchor_refs_to_expand.add(tref)

    failed_nakdan_segs = 0
    for ch_num in range(ch_start, ch_end + 1):
        ch_ref = f"{book_ref} {ch_num}" if len(he_chapters) > 1 or target["sefaria_node"] != "Introduction" else book_ref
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
        for s in raw_segs:
            pt, ok = vocalize_segment(s)
            pointed_segs.append(pt)
            if not ok:
                ch_ok = False
                failed_nakdan_segs += 1
        nak_file.write_text(
            json.dumps(
                {
                    "section_id": target["section_id"],
                    "chapter": ch_num,
                    "sefaria_ref": ch_ref,
                    "all_vocalized": ch_ok,
                    "raw": raw_segs,
                    "nikud": pointed_segs,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        vocalized_chs += 1

    uncached_anchors = []
    for aref in sorted(anchor_refs_to_expand):
        h = hashlib.md5(aref.encode("utf-8")).hexdigest()[:12]
        cpath = COCITE_DIR / f"cocite_{safe_slug(aref)[:40]}_{h}.json"
        if not cpath.exists():
            uncached_anchors.append((aref, cpath))

    expanded = 0
    if uncached_anchors:
        curated_classical_prefixes = (
            "Or HaChaim", "Kli Yakar", "Ramban", "Sforno", "Rabbeinu Bahya", "Rabeinu Bahya",
            "Panim Yafot", "Meshech Chokhmah", "Haamek Davar", "Akeidat Yitzchak", "Maharsha",
            "Chiddushei Agadot", "Chiddushei Aggadot", "Beit Yosef", "Mishneh Torah",
            "Hasagot HaRa'avad", "Magen Avraham", "Turei Zahav", "Sefer HaChinukh",
        )

        def _fetch_one(pair: tuple[str, Path]) -> int:
            aref, cpath = pair
            try:
                all_lks = http_get_json(f"{SEFARIA_API}/links/{urllib.parse.quote(aref)}?with_text=1")
                kept = []
                for x in (all_lks if isinstance(all_lks, list) else []):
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
                cpath.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
                return 1
            except Exception:
                return 0

        with ThreadPoolExecutor(max_workers=6) as pool:
            for f in as_completed([pool.submit(_fetch_one, item) for item in uncached_anchors]):
                expanded += f.result()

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
    args = ap.parse_args()

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    for t in plan["targets"]:
        stats = ingest_node(t)
        print(f"[{t['sefaria_book_ref']}] {stats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
