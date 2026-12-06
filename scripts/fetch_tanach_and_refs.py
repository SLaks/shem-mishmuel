#!/usr/bin/env python3
"""
Fetches and indexes the complete 39-book Sefaria Tanach corpus and any on-demand
canonical references into `local_db/sefaria_raw/` and `local_db/sefaria.sqlite`.

Supports split network/local execution for strict sandboxing:
  1. Fetch phase (requires network):
     python scripts/fetch_tanach_and_refs.py --tanach --fetch-only
     python scripts/fetch_tanach_and_refs.py --refs-file <path.json> --fetch-only
  2. Local SQLite indexing phase (runs offline in sandbox):
     python scripts/fetch_tanach_and_refs.py --tanach --index-only
     python scripts/fetch_tanach_and_refs.py --refs-file <path.json> --index-only --out-map <map.json>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr  # noqa: E402
from smlib import hebrew_text as ht  # noqa: E402
from smlib import net as smnet  # noqa: E402
from smlib.blind import gate  # noqa: E402
from smlib.catalog import classify_stream  # noqa: E402
from smlib.io import atomic_write_json  # noqa: E402
from smlib.logging_utils import record_pipeline_issue  # noqa: E402
from smlib.sefaria_client import norm_book_family, verify_title_match  # noqa: E402
from smlib.works_registry import get_works_registry  # noqa: E402

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
TANACH_DIR = RAW_DIR / "tanach"
CITED_REFS_DIR = RAW_DIR / "cited_refs"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

SEFARIA_API = "https://www.sefaria.org/api"
HEADERS = {
    "User-Agent": "ShemMiShmuelStudyApp/1.0 (Local Torah Study; Zero-Commercial)",
    "Accept": "application/json",
}

# One shared per-host token bucket for every ThreadPoolExecutor fetch loop in this module.
RATE_LIMITER = smnet.HostRateLimiter(rate_per_sec=5.0, burst=10)
# HTTP statuses that `http_get_json` returns as a (status, body) "not found" answer instead of raising.
_NOT_FOUND_STATUSES = (400, 404)

# Legacy consonant regex, kept for backward compatibility only. It differs from
# `smlib.hebrew_text.DIACRITICS_RE` solely by also deleting U+05C6 (nun hafukha). `norm_consonants`
# (which feeds the SQLite `he_consonants` / FTS keys) now uses `ht.norm_search_consonants`, which turns
# U+05BE/U+05C0/U+05C3/U+05C6 into spaces BEFORE stripping diacritics -- exactly what the legacy code
# did by hand -- so its output is byte-identical (pinned by tests/python/test_regress_fetchers.py).
NIKUD_CANT_RE = re.compile(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]")
HTML_RE = re.compile(r"<[^>]+>")
NON_HEB_WORDS_RE = re.compile(r"[^\u05D0-\u05EA\s]")

TANACH_BOOKS: list[str] = [
    "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy",
    "Joshua", "Judges", "I Samuel", "II Samuel", "I Kings", "II Kings",
    "Isaiah", "Jeremiah", "Ezekiel", "Hosea", "Joel", "Amos", "Obadiah",
    "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah", "Haggai", "Zechariah", "Malachi",
    "Psalms", "Proverbs", "Job", "Song of Songs", "Ruth", "Lamentations",
    "Ecclesiastes", "Esther", "Daniel", "Ezra", "Nehemiah",
    "I Chronicles", "II Chronicles",
]


def safe_slug(name: str) -> str:
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")[:90]
    return f"{stem}_{h}"


def tanach_cache_path(book: str) -> Path:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", book).strip("_")
    return TANACH_DIR / f"{stem}.json"


def clean_raw_keep_punct(text: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", text)
    s = HTML_RE.sub("", s)
    s = s.replace("&nbsp;", " ").replace("&thinsp;", " ").replace("\u200d", "").replace("\u200c", "")
    # Normalize Ketiv/Qere markers like "(כתיב) ... (קרי)" or Sefaria pilcrow/parasha markers minimally
    s = s.replace("\u05be", "\u05be")
    return re.sub(r"\s+", " ", s).strip()


def norm_consonants(text: str) -> str:
    # Masoretic punctuation -> spaces, then strip nikud/cantillation (see NIKUD_CANT_RE note above).
    s = ht.norm_search_consonants(text or "")
    s = s.replace("אלקים", "אלהים").replace("ה'", "יהוה").replace("ה׳", "יהוה")
    s = NON_HEB_WORDS_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def make_4grams(cons_text: str) -> str:
    words = [w for w in cons_text.split() if len(w) >= 2]
    if len(words) < 4:
        return "_".join(words) if words else ""
    return " ".join("_".join(words[i : i + 4]) for i in range(len(words) - 3))


def ref_to_sefaria_url(ref: str) -> str:
    r = ref.strip().replace(" ", "_").replace(":", ".")
    return f"https://www.sefaria.org/{r}"


def http_get_json(url: str, retries: int = 3, timeout: int = 30) -> tuple[int, Any]:
    res = smnet.http_get_json(
        url,
        headers=HEADERS,
        max_retries=retries,
        timeout=timeout,
        rate_limiter=RATE_LIMITER,
    )
    if not res.ok:
        if res.status in _NOT_FOUND_STATUSES:
            err_body = res.data if isinstance(res.data, dict) else {"error": f"HTTP {res.status}"}
            return res.status, err_body
        raise RuntimeError(f"HTTP GET failed after {retries} attempts for {url}: {res.error}")
    data = res.data
    if isinstance(data, dict) and data.get("error"):
        return 404, data
    return 200, data


def fetch_single_tanach_book(book: str) -> tuple[str, int, str]:
    cpath = tanach_cache_path(book)
    if cpath.exists():
        try:
            cached = json.loads(cpath.read_text(encoding="utf-8"))
            n_cached = int(cached.get("n_chapters") or 0)
            chapters_cached = cached.get("chapters")
            if (
                cached.get("book") == book
                and isinstance(chapters_cached, dict)
                and n_cached > 0
                and len(chapters_cached) == n_cached
                and all(str(i) in chapters_cached for i in range(1, n_cached + 1))
            ):
                v_cnt = sum(len(v) for v in chapters_cached.values())
                return book, v_cnt, "cached"
        except Exception:
            pass

    enc_book = urllib.parse.quote(book)
    st, ch1_data = http_get_json(f"{SEFARIA_API}/texts/{enc_book}.1?commentary=0&context=0&pad=0")
    if st != 200 or not isinstance(ch1_data, dict):
        raise RuntimeError(f"Failed fetching Tanach book metadata for {book}: status={st}")

    lengths = ch1_data.get("lengths") or []
    n_chapters = int(lengths[0]) if lengths else int(ch1_data.get("length") or 1)
    he_index_title = ch1_data.get("heIndexTitle") or ""

    chapters: dict[str, list[str]] = {}
    if n_chapters == 1:
        he_val = ch1_data.get("he") or []
        if isinstance(he_val, str):
            he_val = [he_val]
        chapters["1"] = [s if isinstance(s, str) else " ".join(str(x) for x in s) for s in he_val]
    else:
        # Fetch in spans of up to 35 chapters so 39 books take only ~52 calls total
        chunk_size = 35
        for c_start in range(1, n_chapters + 1, chunk_size):
            c_end = min(n_chapters, c_start + chunk_size - 1)
            span_ref = f"{book}.{c_start}-{c_end}" if c_start < c_end else f"{book}.{c_start}"
            enc_span = urllib.parse.quote(span_ref)
            st_s, s_data = http_get_json(f"{SEFARIA_API}/texts/{enc_span}?commentary=0&context=0&pad=0", timeout=45)
            ok_span = False
            if st_s == 200 and isinstance(s_data, dict):
                he_block = s_data.get("he") or []
                if c_start == c_end and isinstance(he_block, list) and (not he_block or isinstance(he_block[0], str)):
                    chapters[str(c_start)] = [str(x or "") for x in he_block]
                    ok_span = True
                elif isinstance(he_block, list) and len(he_block) == (c_end - c_start + 1):
                    for offset, ch_verses in enumerate(he_block):
                        ch_num = c_start + offset
                        if isinstance(ch_verses, str):
                            chapters[str(ch_num)] = [ch_verses]
                        elif isinstance(ch_verses, list):
                            chapters[str(ch_num)] = [
                                s if isinstance(s, str) else " ".join(str(x) for x in (s or []))
                                for s in ch_verses
                            ]
                    ok_span = True
            if not ok_span:
                # Fallback to per-chapter fetch
                for ch_num in range(c_start, c_end + 1):
                    st_c, c_data = http_get_json(
                        f"{SEFARIA_API}/texts/{urllib.parse.quote(f'{book}.{ch_num}')}?commentary=0&context=0&pad=0"
                    )
                    if st_c == 200 and isinstance(c_data, dict):
                        hv = c_data.get("he") or []
                        chapters[str(ch_num)] = [hv] if isinstance(hv, str) else [str(x or "") for x in hv]

    missing_chapters = [ch for ch in range(1, n_chapters + 1) if str(ch) not in chapters]
    if missing_chapters:
        record_pipeline_issue(
            "fetch_tanach",
            "incomplete_tanach_book",
            f"{book}: missing {len(missing_chapters)}/{n_chapters} chapter(s): {missing_chapters[:10]}",
            target_id=book,
            missing_chapters=missing_chapters[:10],
            severity="error",
        )
        raise RuntimeError(
            f"Incomplete Tanach book {book}: got {len(chapters)}/{n_chapters} chapters (missing {missing_chapters[:10]})"
        )

    payload = {
        "book": book,
        "heIndexTitle": he_index_title,
        "n_chapters": n_chapters,
        "chapters": chapters,
    }
    atomic_write_json(cpath, payload, indent=None)
    v_cnt = sum(len(v) for v in chapters.values())
    return book, v_cnt, "fetched"


def ensure_db_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;
        CREATE TABLE IF NOT EXISTS segments (
            sefaria_ref TEXT PRIMARY KEY,
            sefaria_url TEXT NOT NULL,
            book_he TEXT NOT NULL,
            author_he TEXT NOT NULL,
            category TEXT NOT NULL,
            intellectual_stream TEXT NOT NULL,
            stream_label_he TEXT NOT NULL,
            he_text TEXT NOT NULL,
            he_consonants TEXT NOT NULL,
            word_count INTEGER NOT NULL,
            he_ref TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS seg_he_refs (
            sefaria_ref TEXT PRIMARY KEY,
            he_ref TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5(
            sefaria_ref UNINDEXED,
            he_consonants,
            shingles_4gram
        );
        CREATE TABLE IF NOT EXISTS cocitations (
            anchor_ref TEXT NOT NULL,
            target_ref TEXT NOT NULL,
            category TEXT NOT NULL,
            PRIMARY KEY (anchor_ref, target_ref)
        );
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
    if "he_ref" not in cols:
        conn.execute("ALTER TABLE segments ADD COLUMN he_ref TEXT NOT NULL DEFAULT ''")


def upsert_sqlite_segments(conn: sqlite3.Connection, rows: list[tuple[str, str, str, str, str, str]]) -> int:
    """
    Bulk upsert segments into `segments`, `seg_he_refs`, and `segments_fts` (without duplicating FTS5 rows).
    Each input tuple: (sefaria_ref, he_text, category, book_he, author_he, he_ref_hint)
    """
    if not rows:
        return 0
    existing_fts = {r[0] for r in conn.execute("SELECT sefaria_ref FROM segments_fts").fetchall()}
    seg_batch: list[tuple[Any, ...]] = []
    shr_batch: list[tuple[str, str]] = []
    fts_batch: list[tuple[str, str, str]] = []
    seen_local: set[str] = set()

    for sref, he_raw, cat, bk_he, auth_he, he_hint in rows:
        if not sref or sref in seen_local or hrr.is_non_classical_ref(sref):
            continue
        cleaned = clean_raw_keep_punct(he_raw)
        if not cleaned:
            continue
        cons = norm_consonants(cleaned)
        if not cons:
            continue
        seen_local.add(sref)
        shingles = make_4grams(cons)
        wc = len(cons.split())
        url = ref_to_sefaria_url(sref)
        he_ref = hrr.resolve_hebrew_ref(sref, he_hint, allow_book_fallback=True)
        stream_id, stream_lbl, _bk, _auth, _cat = classify_stream(sref, bk_he, cat)
        seg_batch.append(
            (sref, url, bk_he, auth_he, cat, stream_id, stream_lbl, cleaned, cons, wc, he_ref)
        )
        shr_batch.append((sref, he_ref))
        if sref not in existing_fts:
            fts_batch.append((sref, cons, shingles))
            existing_fts.add(sref)

    if seg_batch:
        conn.executemany(
            "INSERT OR REPLACE INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            seg_batch,
        )
        conn.executemany("INSERT OR REPLACE INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?,?)", shr_batch)
    if fts_batch:
        conn.executemany(
            "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES (?,?,?)",
            fts_batch,
        )
    conn.commit()
    return len(seg_batch)


def index_cached_tanach() -> int:
    if not TANACH_DIR.exists():
        print("No cached Tanach directory found.")
        return 0
    hrr._load_local_cache(force=True)
    conn = sqlite3.connect(str(DB_PATH))
    ensure_db_schema(conn)

    to_insert: list[tuple[str, str, str, str, str, str]] = []
    books_count = 0
    for fpath in sorted(TANACH_DIR.glob("*.json")):
        doc = json.loads(fpath.read_text(encoding="utf-8"))
        book = doc.get("book") or ""
        if not book:
            continue
        books_count += 1
        bk_he = hrr.TANACH_BOOKS_HE.get(book, (book, 0))[0]
        chapters = doc.get("chapters") or {}
        for ch_str, verses in chapters.items():
            ch_num = int(ch_str)
            for v_idx, v_txt in enumerate(verses, 1):
                if not isinstance(v_txt, str) or not v_txt.strip():
                    continue
                sref = f"{book} {ch_num}:{v_idx}"
                to_insert.append((sref, v_txt, "tanach", bk_he, "תנ\"ך", ""))

    upserted = upsert_sqlite_segments(conn, to_insert)
    tanach_total = conn.execute("SELECT COUNT(*) FROM segments WHERE category='tanach'").fetchone()[0]
    fts_dups = conn.execute(
        "SELECT COUNT(*) FROM (SELECT sefaria_ref FROM segments_fts GROUP BY sefaria_ref HAVING COUNT(*) > 1)"
    ).fetchone()[0]
    conn.close()
    hrr._CACHE_LOADED = False
    print(f"Indexed {books_count} Tanach books ({upserted:,} verses upserted). Total tanach rows={tanach_total:,}, FTS dups={fts_dups}.")
    gate(fts_dups == 0, "fetch_tanach_and_refs", "duplicate_fts_refs", f"Detected {fts_dups} duplicate FTS refs!")
    return 0


def flatten_jagged_text(he_data: Any, base_ref: str, start_idx: int = 1) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(he_data, str):
        cleaned = clean_raw_keep_punct(he_data)
        if cleaned:
            out.append((base_ref, cleaned))
    elif isinstance(he_data, list):
        for idx, item in enumerate(he_data, start_idx):
            sep = ":" if re.search(r"(?:\d+|\d+[ab])$", base_ref) else " "
            out.extend(flatten_jagged_text(item, f"{base_ref}{sep}{idx}", start_idx=1))
    return out


def join_jagged_text(he_data: Any) -> str:
    if isinstance(he_data, str):
        return clean_raw_keep_punct(he_data)
    if isinstance(he_data, list):
        parts = [join_jagged_text(x) for x in he_data]
        return " ".join(p for p in parts if p).strip()
    return ""


ZOHAR_DAF_RANGES: dict[int, list[tuple[float, float, str]]] = {
    1: [
        (1.0, 14.5, "Zohar, Introduction"),
        (15.0, 59.0, "Zohar, Bereshit"),
        (59.5, 76.5, "Zohar, Noach"),
        (76.5, 96.5, "Zohar, Lech Lecha"),
        (97.0, 120.5, "Zohar, Vayera"),
        (121.0, 134.0, "Zohar, Chayei Sara"),
        (134.0, 146.5, "Zohar, Toldot"),
        (146.5, 165.5, "Zohar, Vayetzei"),
        (165.5, 179.0, "Zohar, Vayishlach"),
        (179.0, 193.0, "Zohar, Vayeshev"),
        (193.0, 205.0, "Zohar, Miketz"),
        (205.0, 211.5, "Zohar, Vayigash"),
        (211.5, 251.5, "Zohar, Vayechi"),
    ],
    2: [
        (2.0, 22.0, "Zohar, Shemot"),
        (22.0, 32.0, "Zohar, Vaera"),
        (32.0, 44.0, "Zohar, Bo"),
        (44.5, 67.0, "Zohar, Beshalach"),
        (67.0, 94.0, "Zohar, Yitro"),
        (94.0, 126.0, "Zohar, Mishpatim"),
        (126.0, 179.0, "Zohar, Terumah"),
        (179.0, 187.5, "Zohar, Tetzaveh"),
        (187.5, 194.5, "Zohar, Ki Tisa"),
        (194.5, 220.0, "Zohar, Vayakhel"),
        (220.0, 269.0, "Zohar, Pekudei"),
    ],
    3: [
        (2.0, 26.0, "Zohar, Vayikra"),
        (26.0, 36.0, "Zohar, Tzav"),
        (36.0, 42.0, "Zohar, Shmini"),
        (42.0, 52.0, "Zohar, Tazria"),
        (52.0, 56.0, "Zohar, Metzora"),
        (56.0, 80.0, "Zohar, Achrei Mot"),
        (80.0, 88.0, "Zohar, Kedoshim"),
        (88.0, 107.5, "Zohar, Emor"),
        (107.5, 112.5, "Zohar, Behar"),
        (112.5, 115.5, "Zohar, Bechukotai"),
        (117.0, 121.5, "Zohar, Bamidbar"),
        (121.5, 148.0, "Zohar, Nasso"),
        (127.5, 145.0, "Zohar, Idra Rabba"),
        (148.0, 156.5, "Zohar, Beha'alotcha"),
        (156.5, 175.5, "Zohar, Sh'lach"),
        (175.5, 179.0, "Zohar, Korach"),
        (179.0, 184.5, "Zohar, Chukat"),
        (184.5, 212.5, "Zohar, Balak"),
        (213.0, 259.0, "Zohar, Pinchas"),
        (259.0, 260.5, "Zohar, Vaetchanan"),
        (260.5, 270.0, "Zohar, Eikev"),
        (274.5, 276.5, "Zohar, Shoftim"),
        (276.5, 283.5, "Zohar, Ki Teitzei"),
        (283.5, 287.5, "Zohar, Vayeilech"),
        (287.5, 296.5, "Zohar, Idra Zuta"),
        (287.5, 299.5, "Zohar, Ha'Azinu"),
    ],
}


def zohar_daf_to_parsha_refs(vol: int, daf_str: str) -> list[str]:
    """Map Zohar volume + Mantua/Vilna daf (`85a`) to candidate Sefaria Parsha titles."""
    m = re.match(r"^(\d+)([ab])$", (daf_str or "").strip().lower())
    if not m:
        return []
    val = int(m.group(1)) + (0.5 if m.group(2) == "b" else 0.0)
    return [sec for lo, hi, sec in ZOHAR_DAF_RANGES.get(vol, []) if lo <= val <= hi]


def ref_aliases(sref: str) -> list[str]:
    s = (sref or "").strip().rstrip(".,;: ")
    cands = [s]
    prefix_repls = [
        ("Bereshit Rabbah ", "Bereishit Rabbah "),
        ("Bereishit Rabbah ", "Bereshit Rabbah "),
        ("Pri Tzadik", "Peri Tzadik"),
        ("Peri Tzadik", "Pri Tzadik"),
        ("Berakhot ", "Berachot "),
        ("Berachot ", "Berakhot "),
        ("Ta'anit ", "Taanit "),
        ("Taanit ", "Ta'anit "),
        ("Avot ", "Pirkei Avot "),
        ("Avot ", "Mishnah Avot "),
        ("Tamid ", "Mishnah Tamid "),
        ("Chagigah", "Chagiga"),
        ("1 Samuel", "I Samuel"),
        ("2 Samuel", "II Samuel"),
        ("1 Kings", "I Kings"),
        ("2 Kings", "II Kings"),
        ("1 Chronicles", "I Chronicles"),
        ("2 Chronicles", "II Chronicles"),
        ("Kohelet", "Ecclesiastes"),
        ("Tehillim", "Psalms"),
        ("Mishlei", "Proverbs"),
        ("Shir HaShirim", "Song of Songs"),
        ("Shulchan Aruch, ", "Shulchan Arukh, "),
        ("Shulchan Arukh, ", "Shulchan Aruch, "),
        ("Pesikta d'Rav Kahana", "Pesikta DeRav Kahana"),
        ("Mekhilta d'Rabbi Yishmael", "Mekhilta DeRabbi Yishmael"),
        ("Avot d'Rabbi Natan", "Avot DeRabbi Natan"),
        ("Avot D'Rabbi Natan", "Avot DeRabbi Natan"),
        ("Masekhet Soferim", "Tractate Soferim"),
        ("Baal HaTurim", "Ba'al HaTurim"),
        ("Zohar, Naso", "Zohar, Nasso"),
        ("Zohar, Shelach", "Zohar, Sh'lach"),
        ("Zohar, Ki Tetzei", "Zohar, Ki Teitzei"),
        ("Midrash Tanchuma, Ha'azinu", "Midrash Tanchuma, Haazinu"),
        ("Sha'arei Orah", "Shaarei Orah"),
        ("Sifra, Baraita d'Rabbi Yishmael", "Sifra, Baraita DeRabbi Yishmael"),
        ("Gur Aryeh on Numbers", "Gur Aryeh on Bamidbar"),
        ("Milchamot Hashem on ", "Milchemet Hashem on "),
        ("Milchemet Hashem on ", "Milchamot Hashem on "),
        ("Bayit Chadash, ", "Bach, "),
        ("Pesach Haggadah, Magid,", "Pesach Haggadah, Maggid,"),
        ("Pesach Haggadah, Maggid, ", "Pesach Haggadah, Magid, "),
        ("Machzor Rosh Hashanah, ", "Machzor Rosh Hashanah Ashkenaz, "),
        ("Machzor Rosh Hashanah Ashkenaz, ", "Machzor Rosh Hashanah, "),
        ("Mekhilta DeRabbi Yishmael", "Mekhilta d'Rabbi Yishmael"),
        ("Mekhilta DeRabbi Shimon bar Yochai", "Mekhilta d'Rabbi Shimon bar Yochai"),
        ("Sefer Mitzvot Gadol, Positive", "Sefer Mitzvot Gadol, Positive Commandments"),
        ("Sefer Mitzvot Gadol, Negative", "Sefer Mitzvot Gadol, Negative Commandments"),
        ("Duties of the Heart, Fifth Treatise", "Duties of the Heart, Fifth Treatise on Devotion of All Deeds"),
        ("Duties of the Heart, Second Treatise", "Duties of the Heart, Second Treatise on Examination"),
        ("Hasagot HaRamban on Sefer HaMitzvot, Principle ", "Hasagot HaRamban on Sefer HaMitzvot, Shorashim "),
        ("Hasagot HaRamban on Sefer HaMitzvot, Shoresh ", "Hasagot HaRamban on Sefer HaMitzvot, Shorashim "),
        ("Derishah, Yoreh Deah ", "Drisha on Tur, Yoreh Deah "),
        ("Derishah, Yoreh Deah ", "Derishah on Tur, Yoreh Deah "),
        ("Derishah, Yoreh Deah ", "Drisha, Yoreh Deah "),
        ("Penei Yehoshua on ", "Pnei Yehoshua on "),
        ("Pnei Yehoshua on ", "Penei Yehoshua on "),
        ("Penei Yehoshua ", "Pnei Yehoshua "),
        ("Chiddushei Aggadot, ", "Chiddushei Agadot on "),
        ("Chiddushei Aggadot on ", "Chiddushei Agadot on "),
        ("Chiddushei Agadot on ", "Chidushei Agadot on "),
        ("Chidushei Agadot on ", "Chiddushei Agadot on "),
        ("Chiddushei Halakhot on ", "Chiddushei Halachot on "),
        ("Chiddushei Halachot on ", "Chiddushei Halakhot on "),
        ("Teshuvot HaRashba Part IV ", "Teshuvot haRashba part IV "),
        ("Teshuvot HaRashba, Part IV ", "Teshuvot haRashba part IV "),
        ("Teshuvot HaRashba part IV ", "Teshuvot haRashba part IV "),
        ("Taalumot Chokhmah", "Ta'alumot Chokhmah"),
        ("Ta'alumot Chokhmah", "Taalumot Chochmah"),
        ("Siddur Ashkenaz, Weekday, Shacharit, Amidah, Modim", "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving"),
        ("Siddur Ashkenaz, Berachot, Birkat HaMazon", "Siddur Ashkenaz, Berachot, Birkat Hanehenin, Eating, Brachot Achronot"),
        ("Siddur Ashkenaz, Shabbat, Zemirot, Mah Yedidut", "Siddur Sefard, Shabbat, Zemirot"),
        ("Siddur Ashkenaz, Weekday, Shacharit, Vehu Rachum", "Siddur Ashkenaz, Weekday, Shacharit, Preparatory Prayers, Vehu Rachum"),
        ("Mishneh Torah, Substituted Offerings ", "Mishneh Torah, Substitution "),
        ("Mishneh Torah, Wounding and Damaging ", "Mishneh Torah, One Who Injures a Person or Property "),
        ("Mishneh Torah, Vessels of the Sanctuary ", "Mishneh Torah, Vessels of the Sanctuary and Those Who Serve Therein "),
    ]
    for a, b in prefix_repls:
        if s.startswith(a):
            cands.append(b + s[len(a):])
    m_z = re.match(r"^Zohar\s+([123])[:\.](\d+[ab])(?::(\d+))?$", s)
    if m_z:
        vol, daf, seg = m_z.group(1), m_z.group(2), m_z.group(3)
        cands.append(f"Zohar.{vol}.{daf}" + (f".{seg}" if seg else ""))
        cands.append(f"Zohar.{vol}.{daf}")
        cands.extend(zohar_daf_to_parsha_refs(int(vol), daf))
    elif s == "Sefer Mitzvot Gadol":
        cands.append("Sefer Mitzvot Gadol, Positive Commandments")
    extra: list[str] = []
    for cand in list(cands):
        if "Orach Chaim" in cand:
            extra.append(cand.replace("Orach Chaim", "Orach Chayim"))
        if "Orach Chayim" in cand:
            extra.append(cand.replace("Orach Chayim", "Orach Chaim"))
        if "Yoreh Deah" in cand:
            extra.append(cand.replace("Yoreh Deah", "Yoreh De'ah"))
        if "d'Rabbi" in cand:
            extra.append(cand.replace("d'Rabbi", "DeRabbi"))
        if "d'Rav" in cand:
            extra.append(cand.replace("d'Rav", "DeRav"))
    cands.extend(extra)
    return list(dict.fromkeys(x for x in cands if x))


def _has_nonempty_he(data: Any) -> bool:
    return isinstance(data, dict) and bool(join_jagged_text(data.get("he")))


_norm_book_family = norm_book_family


def verify_fetched_ref_matches_requested(req_ref: str, data: Any) -> bool:
    """
    Verify that a Sefaria /api/texts/ response matches the requested work/family via
    `smlib.sefaria_client.verify_title_match()` and reject oversized whole-book fallback blobs.
    """
    if not _has_nonempty_he(data):
        return False
    req = (req_ref or "").strip()
    ret_ref = str(data.get("ref") or "").strip()
    ret_idx = str(data.get("indexTitle") or data.get("book") or "").strip()
    if req and not verify_title_match(req, ret_ref, ret_idx):
        return False
    # Reject silent whole-book/tractate fallback dumps when an explicit numbered locator was requested.
    if req and re.search(r"\d+[ab]?$", req) and ret_ref and not re.search(r"\d", ret_ref):
        he_flat = join_jagged_text(data.get("he"))
        if len(he_flat) > 120_000:
            return False
    return True


def _is_polluted_segment_row(sref: str, book_he: str, he_txt: str, he_cons: str) -> bool:
    s_low = (sref or "").strip().lower()
    bk_he = book_he or ""
    txt_len = len(he_txt or "")
    cons = he_cons or ""

    if hrr.is_non_classical_ref(sref) or "שטיינזלץ" in bk_he:
        return True
    if get_works_registry().is_post_1926_or_copyrighted(sref, bk_he, source_table="segments"):
        return True

    # 1. Zohar non-Intro rows polluted with Tikkunei Zohar or Zohar, Introduction (122KB)
    is_zohar_ref = (s_low.startswith("zohar ") or s_low.startswith("zohar.")) and not s_low.startswith("zohar chadash")
    if is_zohar_ref:
        if (
            "תיקוני" in bk_he
            or "רבי שמעון אזל ליה" in cons
            or "רַבִּי שִׁמְעוֹן אָזַל" in (he_txt or "")
            or "רבי חזקיה פתח" in cons[:400]
            or txt_len > 120_000
        ):
            return True

    # 2. Commentary / Haggadah / Derishah / Siddur rows holding bare base text or huge whole-book dumps
    if " on " in s_low:
        req_comm = s_low.split(" on ", 1)[0]
        if any(k in req_comm for k in ("ran", "ritva", "rashba", "agadot", "aggadot", "kli yakar")):
            if txt_len > 120_000:
                return True
            if bk_he in {"שבת", "תענית", "נידה", "פסחים", "ברכות", "שמות", "בראשית"}:
                return True
    if s_low.startswith("pesach haggadah") and (bk_he == "פסחים" or txt_len > 120_000):
        return True
    if s_low.startswith("avot d'rabbi natan") and ("פרקי אבות" in bk_he or txt_len > 120_000):
        return True
    if s_low.startswith(("derishah", "drisha")) and ("שולחן ערוך" in bk_he or txt_len > 120_000):
        return True
    if s_low.startswith("sha'ar hapesukim") and bk_he in {"שמות", "בראשית", "ויקרא", "במדבר", "דברים"}:
        return True
    if s_low.startswith("siddur ") and bk_he in {"שבת", "ברכות", "פסחים", "תענית"}:
        return True
    if s_low.startswith("sha'agat aryeh") and txt_len > 120_000:
        return True
    if s_low.startswith("teshuvot harashba") and txt_len > 120_000:
        return True
    if s_low.startswith("sha'ar hakavanot, sermons on chanukah") and "ציצית" in cons[:300] and "חנוכה" not in cons[:800]:
        return True
    return False


def purge_polluted_sefaria_rows(conn: sqlite3.Connection) -> int:
    """
    Remove previously indexed Sefaria rows polluted by wrong-work/whole-book fallbacks
    across `segments`, `segments_fts`, `seg_he_refs`, co-citation tables, and embeddings,
    and remove invalid JSON files from `CITED_REFS_DIR`.
    """
    polluted_refs: list[str] = []
    for row in conn.execute(
        "SELECT sefaria_ref, book_he, he_text, he_consonants FROM segments"
    ).fetchall():
        sref, book_he, he_txt, he_cons = row
        if _is_polluted_segment_row(sref, book_he, he_txt, he_cons):
            polluted_refs.append(sref)

    if CITED_REFS_DIR.exists():
        for cfile in CITED_REFS_DIR.glob("*.json"):
            try:
                obj = json.loads(cfile.read_text(encoding="utf-8"))
                req = str(obj.get("requested_ref") or "")
                if obj.get("http_status") == 200 and not verify_fetched_ref_matches_requested(req, obj.get("data")):
                    if req:
                        polluted_refs.append(req)
                    cfile.unlink(missing_ok=True)
            except Exception:
                continue

    polluted_refs = list(dict.fromkeys(r for r in polluted_refs if r))
    if not polluted_refs:
        return 0

    cur = conn.cursor()
    existing_tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    polluted_set = set(polluted_refs)

    cur.execute("DROP TABLE IF EXISTS _purge_refs")
    cur.execute("CREATE TEMP TABLE _purge_refs(ref TEXT PRIMARY KEY)")
    cur.executemany("INSERT OR IGNORE INTO _purge_refs(ref) VALUES (?)", [(pref,) for pref in polluted_refs])

    cur.execute("DELETE FROM segments WHERE sefaria_ref IN (SELECT ref FROM _purge_refs)")
    deleted = cur.rowcount

    if "segments_fts" in existing_tables:
        # FTS5 `sefaria_ref` is UNINDEXED; a single scan by `rowid` avoids O(N*M) full-table scans.
        bad_rowids = [
            (rid,)
            for rid, sr in cur.execute("SELECT rowid, sefaria_ref FROM segments_fts").fetchall()
            if sr in polluted_set
        ]
        if bad_rowids:
            cur.executemany("DELETE FROM segments_fts WHERE rowid = ?", bad_rowids)
    if "seg_he_refs" in existing_tables:
        cur.execute("DELETE FROM seg_he_refs WHERE sefaria_ref IN (SELECT ref FROM _purge_refs)")
    if "cocitations" in existing_tables:
        cur.execute(
            "DELETE FROM cocitations WHERE anchor_ref IN (SELECT ref FROM _purge_refs) "
            "OR target_ref IN (SELECT ref FROM _purge_refs)"
        )
    if "external_cocitations" in existing_tables:
        cur.execute(
            "DELETE FROM external_cocitations WHERE anchor_ref IN (SELECT ref FROM _purge_refs) "
            "OR ext_ref IN (SELECT ref FROM _purge_refs)"
        )
    if "passage_embeddings" in existing_tables:
        cur.execute(
            "DELETE FROM passage_embeddings WHERE source_table = 'segments' "
            "AND ref_key IN (SELECT ref FROM _purge_refs)"
        )
    if "passage_embeddings_chunks" in existing_tables:
        cur.execute(
            "DELETE FROM passage_embeddings_chunks WHERE source_table = 'segments' "
            "AND ref_key IN (SELECT ref FROM _purge_refs)"
        )
    cur.execute("DROP TABLE IF EXISTS _purge_refs")
    conn.commit()
    return deleted


purge_polluted_zohar_rows = purge_polluted_sefaria_rows


def resolve_sefaria_ref_with_rescue(sref: str) -> tuple[str, int, Any, list[tuple[str, Any]]]:
    """
    Fetch a Sefaria ref trying:
      1. Canonical ref_aliases()
      2. Parent-section rescue when HTTP 200 returns empty `he: []`
      3. Sefaria `/api/name/<query>?limit=5&type=ref` autocomplete fallback
    Every HTTP 200 payload is validated with `verify_fetched_ref_matches_requested`.
    Returns `(resolved_ref, http_status, primary_data, extra_cached_sections)`.
    """
    extras: list[tuple[str, Any]] = []
    last_st = 404
    last_data: Any = {"error": "Not found"}
    aliases = ref_aliases(sref)

    for cand in aliases:
        enc = urllib.parse.quote(cand)
        st, data = http_get_json(f"{SEFARIA_API}/texts/{enc}?commentary=0&context=0&pad=0")
        last_st, last_data = st, data
        if st == 200 and verify_fetched_ref_matches_requested(cand, data):
            return cand, st, data, extras
        if st == 200 and isinstance(data, dict):
            # Parent-section rescue (e.g. `Tosafot on Shabbat 22a:3` -> `Tosafot on Shabbat 22a`)
            parent_cands: list[str] = []
            if ":" in cand:
                parent_cands.append(cand.rsplit(":", 1)[0])
            for key_hint in ("firstAvailableSectionRef", "prev", "next"):
                val = (data.get(key_hint) or "").strip()
                if val and not hrr.is_non_classical_ref(val):
                    parent_cands.append(val)
            for p_ref in dict.fromkeys(parent_cands):
                p_st, p_data = http_get_json(f"{SEFARIA_API}/texts/{urllib.parse.quote(p_ref)}?commentary=0&context=0&pad=0")
                if p_st == 200 and verify_fetched_ref_matches_requested(sref, p_data):
                    extras.append((p_ref, p_data))
                    return p_ref, 200, p_data, extras

    # Fallback: query /api/name/ for canonical Sefaria title normalization
    try:
        st_n, n_data = http_get_json(f"{SEFARIA_API}/name/{urllib.parse.quote(sref)}?limit=5&type=ref")
        if st_n == 200 and isinstance(n_data, dict):
            name_cands: list[str] = []
            for comp in n_data.get("completions") or []:
                if isinstance(comp, str):
                    name_cands.append(comp)
            for obj in n_data.get("completion_objects") or []:
                if isinstance(obj, dict) and obj.get("title"):
                    name_cands.append(str(obj["title"]))
            for nc in dict.fromkeys(name_cands):
                if nc == sref or hrr.is_non_classical_ref(nc):
                    continue
                st_c, c_data = http_get_json(f"{SEFARIA_API}/texts/{urllib.parse.quote(nc)}?commentary=0&context=0&pad=0")
                if st_c == 200 and verify_fetched_ref_matches_requested(sref, c_data):
                    extras.append((nc, c_data))
                    return nc, 200, c_data, extras
    except Exception:
        pass

    return sref, last_st, last_data, extras


def fetch_refs_list(refs_file: Path) -> int:
    req_refs = json.loads(refs_file.read_text(encoding="utf-8"))
    conn = sqlite3.connect(str(DB_PATH))
    ensure_db_schema(conn)
    purge_polluted_sefaria_rows(conn)
    existing_segs = {r[0] for r in conn.execute("SELECT sefaria_ref FROM segments").fetchall()}
    conn.close()

    CITED_REFS_DIR.mkdir(parents=True, exist_ok=True)
    to_fetch: list[str] = []
    cached_hits = 0
    db_hits = 0

    for raw_ref in req_refs:
        sref = str(raw_ref or "").strip()
        if not sref or hrr.strip_external_ref_prefix(sref)[0] is not None or hrr.is_non_classical_ref(sref):
            continue
        aliases = ref_aliases(sref)
        if any(a in existing_segs or any(es.startswith(a + ":") for es in existing_segs) for a in aliases):
            db_hits += 1
            continue
        cfile = CITED_REFS_DIR / f"{safe_slug(sref)}.json"
        if cfile.exists():
            try:
                cached_obj = json.loads(cfile.read_text(encoding="utf-8"))
                if cached_obj.get("http_status") == 200 and verify_fetched_ref_matches_requested(sref, cached_obj.get("data")):
                    cached_hits += 1
                    continue
            except Exception:
                pass
        to_fetch.append(sref)

    to_fetch = list(dict.fromkeys(to_fetch))
    print(f"Refs requested={len(req_refs)} | in_db={db_hits} | cached={cached_hits} | to_fetch={len(to_fetch)}")
    if not to_fetch:
        return 0

    fetched_ok = 0
    not_found = 0
    errors: list[tuple[str, str]] = []

    def _fetch_one(sref: str) -> tuple[str, int, Any, list[tuple[str, Any]]]:
        return resolve_sefaria_ref_with_rescue(sref)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_fetch_one, r): r for r in to_fetch}
        for idx, fut in enumerate(as_completed(futs), 1):
            orig = futs[fut]
            try:
                resolved_ref, st, data, extras = fut.result()
                cfile = CITED_REFS_DIR / f"{safe_slug(orig)}.json"
                if st == 200 and isinstance(data, dict) and verify_fetched_ref_matches_requested(orig, data):
                    payload = {"requested_ref": orig, "resolved_ref": resolved_ref, "http_status": 200, "data": data}
                    atomic_write_json(cfile, payload, indent=None)
                    for ex_ref, ex_data in extras:
                        ex_file = CITED_REFS_DIR / f"{safe_slug(ex_ref)}.json"
                        if not ex_file.exists():
                            atomic_write_json(
                                ex_file,
                                {"requested_ref": ex_ref, "http_status": 200, "data": ex_data},
                                indent=None,
                            )
                    fetched_ok += 1
                elif st in _NOT_FOUND_STATUSES:
                    payload = {"requested_ref": orig, "http_status": st, "data": data}
                    atomic_write_json(cfile, payload, indent=None)
                    not_found += 1
            except Exception as e:
                errors.append((orig, str(e)))
            if idx % 50 == 0 or idx == len(to_fetch):
                print(f"  Progress: {idx}/{len(to_fetch)} (ok={fetched_ok}, 404={not_found}, err={len(errors)})")

    if errors:
        print(f"WARNING: {len(errors)} transient network errors: {errors[:5]}")
        return 1 if fetched_ok == 0 and errors else 0
    return 0


def index_cached_cited_refs(refs_file: Path | None = None, out_map_path: Path | None = None) -> int:
    hrr._load_local_cache(force=True)
    conn = sqlite3.connect(str(DB_PATH))
    ensure_db_schema(conn)
    purge_polluted_sefaria_rows(conn)

    to_insert: list[tuple[str, str, str, str, str, str]] = []
    req_to_canon: dict[str, Any] = {}

    if CITED_REFS_DIR.exists():
        for cf in sorted(CITED_REFS_DIR.glob("*.json")):
            obj = json.loads(cf.read_text(encoding="utf-8"))
            orig_ref = obj.get("requested_ref") or ""
            if obj.get("http_status") != 200:
                if orig_ref:
                    req_to_canon[orig_ref] = {"status": "not_found", "http_status": obj.get("http_status")}
                continue
            data = obj.get("data") or {}
            if not verify_fetched_ref_matches_requested(orig_ref, data):
                continue
            canon_ref = data.get("ref") or orig_ref
            sec_ref = data.get("sectionRef") or canon_ref
            he_ref_hint = data.get("heRef") or ""
            he_sec_hint = data.get("heSectionRef") or ""
            s_cat = data.get("type") or (data.get("categories") or [""])[0]
            he_val = data.get("he")
            if not canon_ref or hrr.is_non_classical_ref(canon_ref):
                continue

            corp_id, _slug, bk_he, _ord = hrr.resolve_book_meta(canon_ref, s_cat)
            cat_code = hrr.citation_category_for_ref(canon_ref, s_cat)
            auth_he = bk_he

            is_parent_rescue = bool(orig_ref and canon_ref and orig_ref != canon_ref and orig_ref.startswith(canon_ref + ":"))
            # Handle spanning vs single vs jagged list cleanly
            if isinstance(he_val, str) and he_val.strip():
                to_insert.append((canon_ref, he_val, cat_code, bk_he, auth_he, he_ref_hint))
                if orig_ref and orig_ref != canon_ref and not is_parent_rescue:
                    to_insert.append((orig_ref, he_val, cat_code, bk_he, auth_he, he_ref_hint))
            elif isinstance(he_val, list):
                joined = join_jagged_text(he_val)
                if joined:
                    to_insert.append((canon_ref, joined, cat_code, bk_he, auth_he, he_ref_hint))
                    if orig_ref and orig_ref != canon_ref and not is_parent_rescue:
                        to_insert.append((orig_ref, joined, cat_code, bk_he, auth_he, he_ref_hint))
                # Never overwrite canonical single-verse Tanach rows from cited_refs ranges;
                # for non-Tanach lists, flatten safely respecting range start_idx.
                if cat_code != "tanach":
                    flat_items: list[tuple[str, str]] = []
                    if "-" not in canon_ref:
                        flat_items = flatten_jagged_text(he_val, canon_ref, start_idx=1)
                    else:
                        m_rng = re.match(r"^(.+?)([: ])(\d+)-(\d+)$", canon_ref)
                        if m_rng and len(he_val) == int(m_rng.group(4)) - int(m_rng.group(3)) + 1:
                            flat_items = flatten_jagged_text(he_val, m_rng.group(1), start_idx=int(m_rng.group(3)))
                    for sub_ref, sub_txt in flat_items:
                        if not hrr.is_non_classical_ref(sub_ref):
                            to_insert.append((sub_ref, sub_txt, cat_code, bk_he, auth_he, ""))

            if orig_ref:
                req_to_canon[orig_ref] = {
                    "status": "ok",
                    "canon_ref": canon_ref,
                    "he_ref_hint": he_ref_hint,
                    "he_sec_hint": he_sec_hint,
                }

    # Resolve Hebrew refs carefully: register Sefaria hints into seg_he_refs first so hrr can use them
    # even for brand-new commentary/poskim books!
    temp_hints: list[tuple[str, str]] = []
    for sref, _he_txt, _cat, _bk_he, _auth_he, he_hint in to_insert:
        if he_hint and not hrr.ASCII_ALPHA_RE.search(he_hint):
            temp_hints.append((sref, hrr._normalize_hebrew_ref(he_hint, sref)))
    if temp_hints:
        conn.executemany("INSERT OR IGNORE INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?,?)", temp_hints)
        conn.commit()
        hrr._load_local_cache(force=True)

    # Filter out any refs where hrr still lacks prefix mapping? NO - catch errors gracefully with allow_book_fallback=True
    safe_rows: list[tuple[str, str, str, str, str, str]] = []
    unresolved_labels: list[str] = []
    for row in to_insert:
        sref = row[0]
        try:
            _ = hrr.resolve_hebrew_ref(sref, row[5], allow_book_fallback=True)
            safe_rows.append(row)
        except Exception as e:
            unresolved_labels.append(f"{sref}: {e}")

    upserted = upsert_sqlite_segments(conn, safe_rows)
    if out_map_path:
        # Also include already-present refs from refs_file
        if refs_file and refs_file.exists():
            db_existing = {r[0]: r[1] for r in conn.execute("SELECT sefaria_ref, he_ref FROM segments").fetchall()}
            for r in json.loads(refs_file.read_text(encoding="utf-8")):
                rs = str(r or "").strip()
                if rs not in req_to_canon:
                    matched = next((a for a in ref_aliases(rs) if a in db_existing), None)
                    if not matched:
                        matched = next((k for k in db_existing if k.startswith(rs + ":")), None)
                    if matched:
                        req_to_canon[rs] = {"status": "ok", "canon_ref": matched, "he_ref_hint": db_existing[matched]}
                    else:
                        req_to_canon[rs] = {"status": "not_found"}
        atomic_write_json(out_map_path, {"resolved": req_to_canon, "unresolved_labels": unresolved_labels})

    total_rows = conn.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
    fts_dups = conn.execute(
        "SELECT COUNT(*) FROM (SELECT sefaria_ref FROM segments_fts GROUP BY sefaria_ref HAVING COUNT(*) > 1)"
    ).fetchone()[0]
    conn.close()
    hrr._CACHE_LOADED = False
    print(f"Indexed cited_refs ({upserted:,} segments upserted). Total SQLite={total_rows:,}, FTS dups={fts_dups}, unresolved_he_labels={len(unresolved_labels)}.")
    if unresolved_labels:
        print("  Sample unresolved Hebrew labels:", unresolved_labels[:10])
    gate(fts_dups == 0, "fetch_tanach_and_refs", "duplicate_fts_refs", f"Detected {fts_dups} duplicate FTS refs!")
    return 0


def run_fetch_tanach() -> int:
    TANACH_DIR.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, int, str]] = []
    errors: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(fetch_single_tanach_book, bk): bk for bk in TANACH_BOOKS}
        for fut in as_completed(futs):
            bk = futs[fut]
            try:
                results.append(fut.result())
            except Exception as e:
                errors.append((bk, str(e)))
    total_verses = sum(r[1] for r in results)
    fetched_cnt = sum(1 for r in results if r[2] == "fetched")
    cached_cnt = sum(1 for r in results if r[2] == "cached")
    print(f"Tanach fetch complete: {len(results)}/39 books ({fetched_cnt} fetched, {cached_cnt} cached), {total_verses:,} verses.")
    if errors:
        print("Tanach fetch errors:", errors)
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch & index complete Tanach and on-demand Sefaria refs.")
    ap.add_argument("--tanach", action="store_true", help="Fetch and/or index all 39 Tanach books")
    ap.add_argument("--refs-file", type=Path, help="JSON array of Sefaria refs to fetch and/or index")
    ap.add_argument("--out-map", type=Path, help="Optional output resolution map JSON for --refs-file")
    ap.add_argument("--fetch-only", action="store_true", help="Perform HTTP fetches into local_db/sefaria_raw without SQLite writes")
    ap.add_argument("--index-only", action="store_true", help="Index local_db/sefaria_raw caches into SQLite with zero network calls")
    args = ap.parse_args()

    if not args.tanach and not args.refs_file:
        ap.error("Specify --tanach and/or --refs-file")

    do_fetch = not args.index_only
    do_index = not args.fetch_only

    if args.refs_file:
        if do_fetch:
            rc = fetch_refs_list(args.refs_file)
            if rc != 0:
                return rc
        if do_index:
            rc = index_cached_cited_refs(args.refs_file, args.out_map)
            if rc != 0:
                return rc

    if args.tanach:
        if do_fetch:
            rc = run_fetch_tanach()
            if rc != 0:
                return rc
        if do_index:
            rc = index_cached_tanach()
            if rc != 0:
                return rc

    return 0


if __name__ == "__main__":
    sys.exit(main())
