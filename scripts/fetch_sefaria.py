#!/usr/bin/env python3
"""
All-in-One Sefaria Corpus & Dicta Nakdan Ingestion Script (Zero GCP / Zero Paid APIs).

In a single network run, this script:
  1. Fetches Sefaria's exact index & full Hebrew text for Shem MiShmuel on
     Vayeshev and Chanukah (plus full Shem MiShmuel TOC metadata including
     Arba Parshiyos / Moadim structure).
  2. Fetches all pre-existing Sefaria links (with Hebrew text) for every chapter
     of Shem MiShmuel on Vayeshev and Chanukah.
  3. Vocalizes every segment of Shem MiShmuel (Vayeshev & Chanukah) via Dicta's
     free public Rabbinic Nakdan API, enforcing 100% consonant invariance.
  4. Harvests a rich local reference & Chassidus corpus into `local_db/sefaria_raw/`:
     - Canonical primary texts (Genesis 37-41, Zechariah 1-6, Proverbs, Psalms,
       Shabbat 21a-24b, Bereishit Rabbah 84-88, Midrash Tanchuma Vayeshev/Miketz).
     - Major Chassidic & Maharal works on Vayeshev, Miketz, and Chanukah
       (Sefat Emet, Kedushat Levi, Noam Elimelech, Mei HaShiloach, Pri Tzaddik,
       Bnei Yissaschar, Degel Machaneh Ephraim, Meor Einayim, Ohev Yisrael,
       Maor VaShemesh, Torah Or, Maharal's Ner Mitzvah & Gur Aryeh).
     - Co-citation link expansion: for every Tanach/Bavli/Midrash locus linked to
       Shem MiShmuel (Vayeshev & Chanukah), pulls all Chassidic, Kabbalah, and
       Maharal passages across Sefaria that cite that exact locus!
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LOCAL_DB_DIR = ROOT / "local_db"
RAW_DIR = LOCAL_DB_DIR / "sefaria_raw"
CORPUS_DIR = RAW_DIR / "corpus"
COCITE_DIR = RAW_DIR / "cocitations"
NAKDAN_DIR = RAW_DIR / "nakdan"

HEADERS = {
    "User-Agent": "ShemMiShmuelStudyApp/1.0 (Local Torah Study; Zero-Commercial)",
    "Accept": "application/json",
}

NIKUD_RE = re.compile(r"[\u0591-\u05C7]")


def strip_nikud(text: str) -> str:
    return NIKUD_RE.sub("", text)


def safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")[:120]


def http_get_json(url: str, retries: int = 3, timeout: int = 25) -> Any:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"Failed GET {url}: {last_err}")


def http_post_json(url: str, payload: dict[str, Any], timeout: int = 25) -> Any:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={**HEADERS, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def summarize_schema_nodes(node: dict[str, Any], prefix: str = "") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    titles = node.get("titles", [])
    en_title = (
        node.get("title")
        or node.get("sharedTitle")
        or next((t["text"] for t in titles if t.get("lang") == "en" and t.get("primary")), "")
        or node.get("key")
        or ""
    )
    he_title = node.get("heTitle") or next(
        (t["text"] for t in titles if t.get("lang") == "he" and t.get("primary")), ""
    )
    full_en = f"{prefix}, {en_title}" if prefix and en_title else (en_title or prefix)
    if "nodes" in node:
        for child in node["nodes"]:
            out.extend(summarize_schema_nodes(child, full_en))
    else:
        out.append(
            {
                "ref_prefix": full_en,
                "en": en_title,
                "he": he_title,
                "lengths": node.get("lengths"),
                "sectionNames": node.get("sectionNames"),
            }
        )
    return out


def preserve_consonants(raw_token: str, pointed_token: str) -> str:
    """
    Transfer nikud from pointed_token onto raw_token ONLY if stripped consonants
    match 100%; otherwise return raw_token untouched so consonants never mutate!
    """
    cleaned = pointed_token.replace("|", "")
    # Strip cantillation / meteg outside standard vowel range if needed, keep U+05B0..U+05C7
    cleaned = re.sub(r"[\u0591-\u05AF]", "", cleaned)
    if strip_nikud(cleaned) == strip_nikud(raw_token):
        # If raw_token had zero nikud, cleaned has identical consonants + nikud!
        if strip_nikud(raw_token) == raw_token:
            return cleaned
    return raw_token


def find_working_nakdan() -> str | None:
    candidates = [
        "https://nakdan-u1-0.loadbalancer.dicta.org.il/api",
        "https://nakdan-5-3.loadbalancer.dicta.org.il/api",
        "https://nakdan-4-0.loadbalancer.dicta.org.il/api",
    ]
    for url in candidates:
        try:
            res = http_post_json(
                url,
                {
                    "task": "nakdan",
                    "genre": "rabbinic",
                    "data": "וישב יעקב בארץ מגורי אביו",
                    "addmorph": False,
                    "keepqq": True,
                    "keepmetagim": False,
                },
                timeout=12,
            )
            if isinstance(res, list) and len(res) > 0:
                print(f"   [Nakdan] Connected to {url}")
                return url
        except Exception:
            continue
    return None


def vocalize_text_dicta(nakdan_url: str, raw_text: str) -> str:
    # Preserve HTML tags stripped cleanly first if Sefaria embeds <b> or <small>
    res = http_post_json(
        nakdan_url,
        {
            "task": "nakdan",
            "genre": "rabbinic",
            "data": raw_text,
            "addmorph": False,
            "keepqq": True,
            "keepmetagim": False,
        },
        timeout=25,
    )
    if not isinstance(res, list):
        return raw_text
    out_parts: list[str] = []
    for item in res:
        if not isinstance(item, dict):
            continue
        word = item.get("word", "")
        if item.get("sep", False) or not item.get("options"):
            out_parts.append(word)
            continue
        opts = item["options"]
        best = opts[0]
        if isinstance(best, list) and best:
            best = best[0]
        if isinstance(best, str):
            # Do not vocalize rashei tevos containing quotes (" or ״)
            if '"' in word or "״" in word or "'" in word or "׳" in word:
                out_parts.append(word)
            else:
                out_parts.append(preserve_consonants(word, best))
        else:
            out_parts.append(word)
    candidate = "".join(out_parts)
    # Final hard check: stripped must equal raw_text
    if strip_nikud(candidate) == strip_nikud(raw_text):
        return candidate
    return raw_text


def clean_sefaria_html(s: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def fetch_sefaria_text_ref(ref: str) -> dict[str, Any] | None:
    fname = CORPUS_DIR / f"{safe_filename(ref)}.json"
    if fname.exists():
        try:
            return json.loads(fname.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        enc = urllib.parse.quote(ref)
        data = http_get_json(
            f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0",
            retries=2,
            timeout=25,
        )
        if isinstance(data, dict) and not data.get("error"):
            fname.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return data
    except Exception as e:
        print(f"   [warn] skip {ref}: {e}")
    return None


def discover_chassidus_and_maharal_refs() -> list[str]:
    """
    Inspect Sefaria indexes for major Chassidic & Maharal works and collect exact
    valid refs covering Vayeshev, Miketz, Chanukah, and Ner Mitzvah.
    """
    books = [
        "Sefat Emet",
        "Kedushat Levi",
        "Noam Elimelech",
        "Mei HaShiloach",
        "Pri Tzaddik",
        "Pri Tzadik",
        "Peri Tzadik",
        "Bnei Yissaschar",
        "Degel Machaneh Ephraim",
        "Me'or Einayim",
        "Meor Einayim",
        "Ohev Yisrael",
        "Maor VaShemesh",
        "Torah Or",
        "Chiddushei HaRim",
        "Tiferet Shlomo",
        "Ner Mitzvah",
        "Gur Aryeh on Bereishit",
        "Netzach Yisrael",
    ]
    refs: list[str] = [
        # Canonical Tanach, Bavli, Midrashim for Vayeshev & Chanukah
        "Genesis 37",
        "Genesis 38",
        "Genesis 39",
        "Genesis 40",
        "Genesis 41",
        "Numbers 7",
        "Numbers 8",
        "Zechariah 2",
        "Zechariah 3",
        "Zechariah 4",
        "Psalms 30",
        "Psalms 91",
        "Proverbs 6",
        "Proverbs 20",
        "Proverbs 31",
        "Shabbat 21a",
        "Shabbat 21b",
        "Shabbat 22a",
        "Shabbat 22b",
        "Shabbat 23a",
        "Shabbat 23b",
        "Shabbat 24a",
        "Chagigah 12a",
        "Yoma 29a",
        "Megillah 16a",
        "Sotah 36b",
        "Bereishit Rabbah 84",
        "Bereishit Rabbah 85",
        "Bereishit Rabbah 86",
        "Bereishit Rabbah 87",
        "Bereishit Rabbah 88",
        "Bereishit Rabbah 89",
        "Bereishit Rabbah 90",
        "Midrash Tanchuma, Vayeshev",
        "Midrash Tanchuma, Miketz",
        "Bamidbar Rabbah 13",
        "Bamidbar Rabbah 14",
        "Bamidbar Rabbah 15",
        "Pesikta Rabbati 2",
        "Pesikta Rabbati 3",
        "Pesikta Rabbati 6",
    ]

    keywords = ["vayeshev", "miketz", "chanuk", "hanuk", "kislev", "tevet", "ner mitzvah"]

    for book in books:
        try:
            enc = urllib.parse.quote(book.replace(" ", "_"))
            idx = http_get_json(f"https://www.sefaria.org/api/v2/raw/index/{enc}", retries=1, timeout=15)
            if isinstance(idx, dict) and "schema" in idx:
                (RAW_DIR / f"index_{safe_filename(book)}.json").write_text(
                    json.dumps(idx, ensure_ascii=False), encoding="utf-8"
                )
                leaves = summarize_schema_nodes(idx["schema"])
                if len(leaves) == 1 and "ner mitzvah" in book.lower():
                    refs.append(leaves[0]["ref_prefix"])
                elif "gur aryeh" in book.lower():
                    refs.extend(["Gur Aryeh on Bereishit 37", "Gur Aryeh on Bereishit 38", "Gur Aryeh on Bereishit 39", "Gur Aryeh on Bereishit 40"])
                else:
                    for leaf in leaves:
                        rp = leaf["ref_prefix"]
                        if any(k in rp.lower() for k in keywords) or any(
                            k in (leaf.get("he") or "") for k in ["וישב", "מקץ", "חנוכה", "כסלו", "טבת"]
                        ):
                            refs.append(rp)
        except Exception:
            continue

    return list(dict.fromkeys(refs))


def cmd_inspect_and_harvest() -> int:
    for d in (RAW_DIR, CORPUS_DIR, COCITE_DIR, NAKDAN_DIR):
        d.mkdir(parents=True, exist_ok=True)

    print("=== Step 1: Fetch Shem MiShmuel Schema & Sections ===")
    idx = http_get_json("https://www.sefaria.org/api/v2/raw/index/Shem_MiShmuel")
    (RAW_DIR / "shem_mishmuel_index.json").write_text(
        json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    leaves = summarize_schema_nodes(idx.get("schema", {}))
    print(f"Total Shem MiShmuel sections in Sefaria: {len(leaves)}")
    for lf in leaves:
        print(f"  - {lf['ref_prefix']} ({lf['he']}) lengths={lf['lengths']}")

    targets = [
        lf
        for lf in leaves
        if any(k in lf["ref_prefix"].lower() for k in ["vayeshev", "chanuk", "hanuk"])
        or any(k in (lf["he"] or "") for k in ["וישב", "חנוכה"])
    ]
    print("\nSelected target sections:", [t["ref_prefix"] for t in targets])

    cited_anchor_refs: set[str] = set()
    nakdan_url = find_working_nakdan()

    for lf in targets:
        ref = lf["ref_prefix"]
        slug = safe_filename(ref.replace("Shem MiShmuel, ", "").lower())
        enc = urllib.parse.quote(ref)
        print(f"\n=== Step 2: Fetch Text & Links for {ref} ===")
        txt = http_get_json(f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0")
        (RAW_DIR / f"shem_mishmuel_{slug}_text.json").write_text(
            json.dumps(txt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        he_chapters = txt.get("he", [])
        total_segs = sum(len(ch) for ch in he_chapters if isinstance(ch, list))
        print(
            f"  Chapters={len(he_chapters)}, Segments={total_segs}, "
            f"Version='{txt.get('heVersionTitle')}', License='{txt.get('heLicense')}'"
        )

        # Fetch pre-existing Sefaria links per chapter
        all_links: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = {
                pool.submit(
                    http_get_json,
                    f"https://www.sefaria.org/api/links/{urllib.parse.quote(f'{ref}.{ch_i}')}?with_text=1",
                ): ch_i
                for ch_i in range(1, len(he_chapters) + 1)
            }
            for fut in as_completed(futs):
                try:
                    ch_links = fut.result()
                    if isinstance(ch_links, list):
                        all_links.extend(ch_links)
                        for lk in ch_links:
                            sref = lk.get("sourceRef") or lk.get("ref")
                            if isinstance(sref, str) and not sref.startswith("Shem MiShmuel"):
                                cited_anchor_refs.add(sref)
                except Exception as e:
                    print(f"  [warn] link fetch chapter error: {e}")

        (RAW_DIR / f"shem_mishmuel_{slug}_links.json").write_text(
            json.dumps(all_links, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"  Saved {len(all_links)} Sefaria links ({len(cited_anchor_refs)} unique external refs so far)")

        # Vocalize chapters via Dicta Nakdan if available
        if nakdan_url:
            nakdan_out_path = NAKDAN_DIR / f"shem_mishmuel_{slug}_nikud.json"
            if nakdan_out_path.exists():
                print(f"  [Nakdan] Cached vocalization found at {nakdan_out_path.name}")
            else:
                print(f"  [Nakdan] Vocalizing {len(he_chapters)} chapters of {ref}...")
                pointed_chapters: list[list[str]] = [[] for _ in range(len(he_chapters))]

                def vocalize_chapter(ch_idx: int, segs: list[str]) -> tuple[int, list[str]]:
                    out_segs: list[str] = []
                    for s in segs:
                        clean_s = clean_sefaria_html(s)
                        if not clean_s:
                            out_segs.append("")
                            continue
                        try:
                            out_segs.append(vocalize_text_dicta(nakdan_url, clean_s))
                        except Exception:
                            out_segs.append(clean_s)
                    return ch_idx, out_segs

                with ThreadPoolExecutor(max_workers=6) as pool:
                    vfuts = [
                        pool.submit(vocalize_chapter, i, ch if isinstance(ch, list) else [str(ch)])
                        for i, ch in enumerate(he_chapters)
                    ]
                    for vfut in as_completed(vfuts):
                        ci, out_s = vfut.result()
                        pointed_chapters[ci] = out_s

                nakdan_out_path.write_text(
                    json.dumps(pointed_chapters, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                print(f"  [Nakdan] Saved vocalized text to {nakdan_out_path.name}")

    print("\n=== Step 3: Harvest Chassidus, Maharal & Canonical Texts ===")
    corpus_refs = discover_chassidus_and_maharal_refs()
    print(f"Discovered {len(corpus_refs)} target corpus sections to cache locally.")
    fetched_count = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        cfuts = {pool.submit(fetch_sefaria_text_ref, r): r for r in corpus_refs}
        for cfut in as_completed(cfuts):
            if cfut.result() is not None:
                fetched_count += 1
    print(f"Successfully cached {fetched_count}/{len(corpus_refs)} corpus sections.")

    print(f"\n=== Step 4: Co-Citation Expansion Across {len(cited_anchor_refs)} Cited Loci ===")
    kept_categories = {"Chasidut", "Kabbalah", "Jewish Thought", "Midrash", "Tanakh", "Talmud"}

    def fetch_cocitations(anchor: str) -> int:
        cpath = COCITE_DIR / f"{safe_filename(anchor)}.json"
        if cpath.exists():
            return 1
        try:
            enc = urllib.parse.quote(anchor)
            lks = http_get_json(f"https://www.sefaria.org/api/links/{enc}?with_text=1", retries=2, timeout=20)
            if not isinstance(lks, list):
                return 0
            filtered = [
                {
                    "ref": lk.get("ref"),
                    "sourceRef": lk.get("sourceRef"),
                    "category": lk.get("category"),
                    "collectiveTitle": lk.get("collectiveTitle"),
                    "he": lk.get("he"),
                }
                for lk in lks
                if lk.get("category") in kept_categories and lk.get("he")
            ]
            cpath.write_text(json.dumps(filtered, ensure_ascii=False), encoding="utf-8")
            return 1
        except Exception:
            return 0

    cocite_list = sorted(cited_anchor_refs)[:180]
    co_ok = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        efuts = [pool.submit(fetch_cocitations, a) for a in cocite_list]
        for efut in as_completed(efuts):
            co_ok += efut.result()
    print(f"Co-citation expansion completed for {co_ok}/{len(cocite_list)} cited loci.")
    print("\nALL NETWORK HARVESTING COMPLETE!")
    return 0


if __name__ == "__main__":
    sys.exit(cmd_inspect_and_harvest())
