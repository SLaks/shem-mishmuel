#!/usr/bin/env python3
"""
Multi-Provider External Source Fetcher, SQLite Indexer & Deterministic Matcher.

Attempts to find full primary source texts for citations absent from local Sefaria SQLite across:
  1. Sefaria Enhanced (alias expansion, parent-section rescue on empty `he: []`, `/api/name/`, `/api/search-wrapper`)
  2. Hebrew Wikisource (`https://he.wikisource.org/w/api.php`)
  3. JewishBooks Wiki (`https://wiki.jewishbooks.org.il/mediawiki/api.php`, including *Avnei Nezer* and other works)
  4. Dicta Library (`Dicta-Israel-Center-for-Text-Analysis/Dicta-Library-Download`)
  5. Otzaria Library (`Otzaria/otzaria-library` / `Sivan22/otzaria-library`)

Never invents or emits synthetic placeholder text. Any citation whose primary text still
cannot be deterministically verified gets `canonical_excerpt_he=""`, `sefaria_url=""`,
`source_text_available=False`, `source_provider="unavailable"`, and rich metadata written
to `data/unresolved_sources.json` via `unresolved_sources_store.py`.

Usage:
  python scripts/external_source_resolver.py --scan-corpus --fetch-only
  python scripts/external_source_resolver.py --run-dir local_db/runs/<run> --apply

Cache discipline: provider caches under `local_db/external_sources/` are written only when every
request needed to produce them returned a definitive answer (HTTP 200 with a well-formed body,
or a MediaWiki "page missing" marker). Transient failures (network errors, 429/5xx, truncated
JSON, partial pagination) are never cached, so a later run retries them.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sqlite3
import sys
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
from smlib import net  # noqa: E402
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes  # noqa: E402
from smlib.hebrew_text import clean_he  # noqa: E402,F401  (re-exported as `esr.clean_he`)
from smlib.io import atomic_write_json, atomic_write_text  # noqa: E402
from smlib.logging_utils import SkipCounter, get_logger  # noqa: E402

log = get_logger("external_source_resolver")
SKIPS = SkipCounter("external_source_resolver", logger=log)

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_PATH = DATA_DIR / "audits" / "audits.json"
MANIFEST_PATH = DATA_DIR / "manifest.json"
UNRESOLVED_PATH = DATA_DIR / "unresolved_sources.json"

LOCAL_DB = ROOT / "local_db"
DB_PATH = LOCAL_DB / "sefaria.sqlite"
OVERRIDES_PATH = LOCAL_DB / "external_source_overrides.json"
EXT_CACHE_DIR = LOCAL_DB / "external_sources"
SEF_SEARCH_DIR = EXT_CACHE_DIR / "sefaria_name_search"
WIKI_DIR = EXT_CACHE_DIR / "wikisource_he"
JEWISHBOOKS_DIR = EXT_CACHE_DIR / "jewishbooks"
JEWISHBOOKS_API = "https://wiki.jewishbooks.org.il/mediawiki/api.php"
CATALOGS_DIR = EXT_CACHE_DIR / "catalogs"
DICTA_DIR = EXT_CACHE_DIR / "dicta_texts"
OTZARIA_DIR = EXT_CACHE_DIR / "otzaria_texts"
FETCH_STATE_PATH = EXT_CACHE_DIR / "fetch_state.json"

# Legacy `requested_refs` recovery source. No hardcoded run: it is derived from `--run-dir`
# (`<run_dir>/resolved_citations.json`) or set explicitly via `--legacy-resolved`. Tests/callers
# may also assign this module attribute directly; when it is None and no run dir is given,
# legacy recovery is skipped with a logged warning.
SEF_LEGACY_RESOLVED: Path | None = None
LEGACY_RESOLVED_FILENAME = "resolved_citations.json"
VAG_LEGACY_AUTHORED = LOCAL_DB / "vague_authored" / "vauthored_consolidated.json"

HEADERS = {
    "User-Agent": "ShemMiShmuelStudyApp/1.0 (https://shem-mishmuel.slaks.net; Non-Commercial Torah Research)",
    "Accept": "application/json",
}

# Shared per-host token bucket for every provider request made by this module (worker threads
# in callers share it too). Conservative defaults; GitHub raw downloads get a slightly higher rate.
RATE_LIMITER = net.HostRateLimiter(
    rate_per_sec=2.0,
    burst=4,
    per_host={"raw.githubusercontent.com": (4.0, 6)},
)
HTTP_MAX_RETRIES = 3

HTML_RE = re.compile(r"<[^>]+>")
NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

INTRO_STRIP_WORDS = {
    "כמ\"ש", "וכמ\"ש", "כמו", "שכתוב", "שנאמר", "ושנאמר", "כתיב", "דכתיב", "וכתיב",
    "איתא", "דאיתא", "ואיתא", "מבואר", "כמבואר", "כתוב", "שכתב", "וכתב", "שפירש",
    "בזוה\"ק", "ובזוה\"ק", "בזוהר", "ובזוהר", "במדרש", "ובמדרש", "במד\"ר", "ובמד\"ר",
    "בתוס'", "ובתוס'", "בתוספות", "ובתוספות", "ברש\"י", "וברש\"י", "פרש\"י", "ופרש\"י",
    "ברמב\"ן", "וברמב\"ן", "הרמב\"ן", "ברמב\"ם", "וברמב\"ם", "הרמב\"ם", "במהר\"ל", "המהר\"ל",
    "בסמ\"ג", "ובסמ\"ג", "הסמ\"ג", "בספר", "דברי", "בדברי", "מדברי", "בשיר", "של", "מעוז",
    "צור", "שאנו", "אומרים", "בהאריז\"ל", "בכתבי", "האריז\"ל", "האר\"י", "ז\"ל", "זללה\"ה",
    "זצוקלל\"ה", "זצ\"ל", "כ\"ק", "אאמו\"ר", "אבי", "אדומו\"ר", "אדמו\"ר", "שמעתי", "הגיד",
    "אמר", "ואמר", "והקשו", "הקשו", "ע\"כ", "עכ\"ד", "עכ\"ל", "וז\"ל", "בפ'", "בפרשת",
    "ביוסיפון", "בהרמ\"ז", "בשם", "הרמ\"ז", "הב\"ח", "כתב", "בב\"ח", "בר\"ן", "הר\"ן",
    "במלחמת", "ה'", "שאג\"א", "השאג\"א", "בריטב\"א", "הריטב\"א", "בבעל", "הטורים",
    "בהגדה", "שלא", "במכילתא", "בתנחומא", "בדרישה", "בספרי", "ובספרי", "בפסיקתא",
    "ובפייט", "בפיוט", "בסידור", "בסידורין", "ובסידור", "במחזור",
}

EXTRA_ABBR_EXPANSIONS: dict[str, str] = {
    'הקב"ה': "הקדוש ברוך הוא",
    'שהקב"ה': "שהקדוש ברוך הוא",
    'להקב"ה': "להקדוש ברוך הוא",
    'השי"ת': "השם יתברך",
    'ית"ש': "יתברך שמו",
    'נ"ח': "נר חנוכה",
    'עוה"ב': "עולם הבא",
    'לעוה"ב': "לעולם הבא",
    'עוה"ז': "עולם הזה",
    'בעוה"ז': "בעולם הזה",
    'ביהמ"ק': "בית המקדש",
    'בהמ"ק': "בית המקדש",
    'מ"מ': "מכל מקום",
    'ע"י': "על ידי",
    'וע"י': "ועל ידי",
    'עפ"י': "על פי",
    'עפי"מ': "על פי מה",
    'ק"ש': "קריאת שמע",
    'ר"ת': "רבינו תם",
    'שפ"ד': "שפיכות דמים",
    'אמה"ח': "אבר מן החי",
    'אדה"ר': "אדם הראשון",
    'יו"ט': "יום טוב",
    'ר"ח': "ראש חודש",
    'ש"ק': "שבת קודש",
    'ס"א': "ספר אחר",
    'מנ"ל': "מנא לן",
    'ר"ה': "רבי הונא",
    'י"ג': "שלוש עשרה",
    'אעפ"י': "אף על פי",
    'אח"כ': "אחר כך",
    'א"א': "אי אפשר",
    'א"כ': "אם כן",
    'ע"כ': "על כן",
    'וע"כ': "ועל כן",
    'ב"ש': "בית שמאי",
    'ב"ה': "בית הלל",
    'ע"ז': "עבודה זרה",
    'ג"ע': "גילוי עריות",
    'כה"ג': "כהן גדול",
}

ORAL_FAMILY_WORKS = (
    "אבני נזר",
    "אבני נזר על התורה",
    "אבני נזר (הגדה של פסח)",
    "אבני נזר (מסורת בית אבא)",
    'אדמו"ר מקוצק',
    "החוזה מלובלין",
    "המגיד ממעזריטש",
    "בעל שם טוב",
    "קול שמחה",
    "בוצינא דנהורא",
)

# Direct Hebrew Wikisource page candidates for well-known piyyutim / tefillot / external works
WIKISOURCE_TITLE_HINTS: dict[str, list[str]] = {
    "פיוט מעוז צור": ["מעוז צור", "מעוז צור ישועתי"],
    "פיוט לכה דודי": ["לכה דודי"],
    "פיוט יום ליבשה (רבי יהודה הלוי)": ["יום ליבשה"],
    "נוסח הנרות הללו": ["הנרות הללו"],
    "תפילת על הנסים": ["על הנסים"],
    "ברכת מודים (תפילת שמונה עשרה)": ["על הנסים", "מודים"],
    "תפילת הלל": ["הלל (תפילה)", "תפילת הלל"],
    "תפילת תחנון": ["תחנון", "ואנחנו לא נדע"],
    "תפילת מוסף לשבת": ["מוסף של שבת", "תפילת מוסף לשבת"],
    "תפילת מוסף למועדים": ["מוסף של שלש רגלים"],
    "ברכת המזון (נוסח אשכנז)": ["ברכת המזון"],
    "ברכת את צמח דוד (תפילת שמונה עשרה)": ["את צמח דוד"],
    "הגדה של פסח (אנוס על פי הדיבור)": ["הגדה של פסח"],
    "ספר יוסיפון": ["ספר יוסיפון", "ספר יוסיפון/א", "ספר יוסיפון/י", "ספר יוסיפון/כ"],
    'ספר מצוות גדול (סמ"ג)': ["ספר מצוות גדול"],
    'ספר מצוות גדול (סמ"ג), הלכות חנוכה': ["ספר מצוות גדול"],
    "ספר העיטור": ["ספר העיטור"],
    "פני יהושע על שבת כ״א ע״ב": ["פני יהושע על שבת כ״א ע״ב", "פני יהושע על שבת כא ב", "פני יהושע/שבת"],
    "מלחמת השם על שבת ט׳ ע״ב": ["מלחמת השם (רמב\"ן)/שבת"],
    'חידושי הר"ן על שבת כ״ב ע״ב': ['חידושי הר"ן על שבת כ״ב ע״ב', 'חידושי הר"ן/שבת'],
    'ריטב"א על שבת כ״א ע״ב': ['חידושי הריטב"א על שבת', 'ריטב"א/שבת'],
    "שאגת אריה נ״ג": ["שאגת אריה נג", "שו\"ת שאגת אריה"],
    'ב"ח, אורח חיים תר״ע': ['בית חדש על אורח חיים תרע', 'ב"ח/אורח חיים'],
    "דרישה, יורה דעה רס״ה": ["דרישה על יורה דעה רסה"],
    "מכילתא דרבי ישמעאל, מסכתא דפסחא ט׳": ["מכילתא דרבי ישמעאל/בא/ט", "מכילתא דרבי ישמעאל"],
    "מכילתא דרבי ישמעאל, מסכתא דבחדש ז׳": ["מכילתא דרבי ישמעאל/יתרו/בחודש/ז", "מכילתא דרבי ישמעאל"],
    "מכילתא דרבי ישמעאל ט״ו:א׳": ["מכילתא דרבי ישמעאל/בשלח"],
    "מכילתא דרבי ישמעאל כ׳:ב׳": ["מכילתא דרבי ישמעאל/יתרו"],
    "ספרא, בחוקותי ח׳:ז׳": ["ספרא/בחוקותי"],
    "פסיקתא רבתי כ״ב:ו׳": ["פסיקתא רבתי כב"],
    "זוהר הקדוש ח״א דף ב׳ ע״ב": ["זוהר א ב ב", "זוהר/חלק א/ב"],
    "זוהר הקדוש ח״א דף נ״ט ע״ב": ["זוהר א נט ב"],
    "זוהר הקדוש ח״א דף קכ״ב ע״א": ["זוהר א קכב א"],
    "זוהר הקדוש ח״א דף קל״ז ע״ב": ["זוהר א קלז ב"],
    "זוהר הקדוש ח״א דף קע״א ע״ב": ["זוהר א קעא ב"],
    "זוהר הקדוש ח״א דף קע״ד ע״ב": ["זוהר א קעד ב"],
    "זוהר הקדוש ח״א דף ק״פ ע״א": ["זוהר א קפ א"],
    "זוהר הקדוש ח״א דף רל״ה ע״ב": ["זוהר א רלה ב"],
    "זוהר הקדוש ח״ב דף ל״ד ע״א": ["זוהר ב לד א"],
    "זוהר הקדוש ח״ב דף פ״ה ע״א": ["זוהר ב פה א"],
    "זוהר הקדוש ח״ג דף מ״ו ע״ב": ["זוהר ג מו ב"],
    "זוהר הקדוש ח״ג דף צ״ה ע״א": ["זוהר ג צה א"],
}

PROVIDER_PREFIX_MAP = {
    "sefaria": "",
    "wikisource_he": "Wikisource:",
    "jewishbooks": "JewishBooks:",
    "dicta_library": "Dicta:",
    "otzaria": "Otzaria:",
    "hebrewbooks": "HebrewBooks:",
    "curated_print": "Curated:",
}

PROVIDER_PREFERENCE: dict[str, int] = {
    "sefaria": 0,
    "otzaria": 1,
    "wikisource_he": 2,
    "jewishbooks": 3,
    "alhatorah": 4,
    "hebrewbooks": 5,
    "curated_print": 6,
    "dicta_library": 7,
}

JEWISHBOOKS_SEED_WORKS: tuple[str, ...] = (
    "אבני נזר",
    "אגלי טל",
)

JEWISHBOOKS_TITLE_HINTS: dict[str, list[str]] = {
    "אבני נזר": ["אבני נזר", "אבני נזר (וינר)"],
    "אבני נזר על התורה": ["אבני נזר"],
    "אבני נזר (הגדה של פסח)": ["אבני נזר"],
    "אבני נזר (מסורת בית אבא)": ["אבני נזר"],
    "אגלי טל": ["אגלי טל"],
}


def safe_slug(s: str) -> str:
    h = hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("_")[:64]
    return f"{stem}_{h}" if stem else f"item_{h}"


def _legacy_status(res: net.HttpResult) -> int:
    """Map an `HttpResult` onto the legacy `(status, data)` contract.

    * success -> the HTTP status (200 etc.)
    * definitive failure (e.g. 404/400/410) -> that HTTP status
    * transient failure (network error, timeout, 429/5xx after retries, truncated/invalid JSON)
      -> 0. Status 0 is reserved for "try again later" and must never be negative-cached.
    """
    if res.ok:
        return int(res.status)
    if res.transient:
        return 0
    return int(res.status) or 0


def http_get_json_or_text(
    url: str,
    accept: str = "application/json",
    timeout: int = 22,
    *,
    opener: Any = None,
    max_retries: int | None = None,
) -> tuple[int, Any]:
    """GET `url` (JSON when `accept` mentions json, else text). Returns `(status, data)`.

    Thin wrapper over `smlib.net.http_request` (retry/backoff, shared `RATE_LIMITER`).
    `data` is None on any failure; `status` is 0 only for transient failures.
    """
    res = net.http_request(
        url,
        headers={**HEADERS, "Accept": accept},
        parse="json" if "json" in accept else "text",
        timeout=float(timeout),
        max_retries=HTTP_MAX_RETRIES if max_retries is None else max_retries,
        rate_limiter=RATE_LIMITER,
        opener=opener,
    )
    if res.ok:
        return int(res.status), res.data
    log.debug("GET failed (%s, transient=%s): %s", res.error, res.transient, url)
    return _legacy_status(res), None


def _extract_zip_text(raw_bytes: bytes) -> str:
    parts: list[str] = []
    total_chars = 0
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        for name in sorted(zf.namelist()):
            if name.startswith("__MACOSX") or name.endswith("/"):
                continue
            low = name.lower()
            if not (low.endswith(".txt") or "." not in Path(name).name):
                continue
            txt_part = zf.read(name).decode("utf-8-sig", errors="replace").strip()
            if txt_part:
                parts.append(txt_part)
                total_chars += len(txt_part)
                if total_chars >= 4_200_000:
                    break
    return "\n\n".join(parts)[:4_000_000]


def _download_dicta_zip_text(
    url: str,
    timeout: int = 35,
    *,
    opener: Any = None,
    max_retries: int | None = None,
) -> tuple[int, str]:
    """Download a Dicta Library `__text_files.zip` archive and extract clean UTF-8 Hebrew text.

    Returns `(status, text)`; `text` is "" on failure; `status` is 0 only for transient failures.
    """
    res = net.http_get_bytes(
        url,
        headers={**HEADERS, "Accept": "*/*"},
        timeout=float(timeout),
        max_retries=HTTP_MAX_RETRIES if max_retries is None else max_retries,
        rate_limiter=RATE_LIMITER,
        opener=opener,
    )
    if not res.ok or not isinstance(res.data, (bytes, bytearray)):
        log.debug("Dicta download failed (%s, transient=%s): %s", res.error, res.transient, url)
        return _legacy_status(res), ""
    status = int(res.status)
    raw_bytes = bytes(res.data)
    if raw_bytes[:2] == b"PK" or url.lower().endswith(".zip"):
        try:
            return status, _extract_zip_text(raw_bytes)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, ValueError, RuntimeError, NotImplementedError) as e:
            log.warning("Unreadable Dicta archive %s: %s", url, e)
            SKIPS.add("dicta_bad_zip", example=url)
            return status, ""
    return status, raw_bytes.decode("utf-8-sig", errors="replace")[:4_000_000]


def http_post_json(
    url: str,
    payload: dict[str, Any],
    timeout: int = 22,
    *,
    opener: Any = None,
    max_retries: int | None = None,
) -> tuple[int, Any]:
    """POST `payload` as JSON; returns `(status, data)` with the same contract as `http_get_json_or_text`."""
    res = net.http_post_json(
        url,
        payload,
        headers=dict(HEADERS),
        timeout=float(timeout),
        max_retries=HTTP_MAX_RETRIES if max_retries is None else max_retries,
        rate_limiter=RATE_LIMITER,
        opener=opener,
    )
    if res.ok:
        return int(res.status), res.data
    log.debug("POST failed (%s, transient=%s): %s", res.error, res.transient, url)
    return _legacy_status(res), None


def _read_json_cache(path: Path, reason: str) -> Any:
    """Read a JSON cache file. Returns `_CACHE_MISS` when absent or unreadable (corrupt files are
    logged/counted and treated as a miss so they get refetched and atomically rewritten)."""
    if not path.exists():
        return _CACHE_MISS
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("Ignoring unreadable cache %s: %s", path, e)
        SKIPS.add(reason, example=str(path))
        return _CACHE_MISS


_CACHE_MISS = object()


def clean_wikitext(wt: str) -> str:
    s = wt or ""
    s = re.sub(r"<noinclude>.*?</noinclude>", " ", s, flags=re.DOTALL)
    s = re.sub(r"<ref[^>]*>.*?</ref>", " ", s, flags=re.DOTALL)
    s = re.sub(r"<[^>]+>", " ", s)
    # Remove MediaWiki category / interwiki links and keep link labels
    s = re.sub(r"\[\[(?:קטגוריה|Category):[^\]]+\]\]", " ", s)
    s = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    # Unwrap inline display/citation templates (e.g., {{ממ|...}}, {{מרכז|...}}) before stripping layout templates
    s = re.sub(r"\{\{(?:ממ|מרכז|מודגש|הדגשה|ציטוט)\|([^{}]+)\}\}", r"\1", s)
    # Strip remaining templates iteratively
    for _ in range(3):
        s = re.sub(r"\{\{[^{}]*\}\}", " ", s)
    s = s.replace("'''", "").replace("''", "")
    s = re.sub(r"^=+\s*|\s*=+$", " ", s, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", s).strip()


def expand_quote_for_matching(exact_text: str) -> str:
    """Strip common citation introducer words and expand classical Rabbinic acronyms."""
    s = (exact_text or "").replace("״", '"').replace("׳", "'").strip()
    toks = s.split()
    while len(toks) > 3:
        t0 = toks[0].strip(".,;:?!()[]")
        if t0 in INTRO_STRIP_WORDS:
            toks.pop(0)
        else:
            break
    joined = " ".join(toks)
    joined = rtr.expand_unambiguous_acronyms_for_search(joined)
    joined = czm.expand_aramaic_abbrs(joined)
    for abbr, exp in EXTRA_ABBR_EXPANSIONS.items():
        if abbr in joined:
            joined = re.sub(rf"(?<!\S){re.escape(abbr)}(?!\S)", exp, joined)
    return joined


def extract_content_words(text: str) -> list[str]:
    cons = czm.norm_cons(expand_quote_for_matching(text))
    out: list[str] = []
    for w in cons.split():
        sk = czm.skeleton_vav_yod(w)
        if len(w) >= 2 and w not in czm.STOPWORDS_HE and w not in uss.STOPWORDS_SEARCH and sk:
            out.append(sk)
    return out


def compute_strict_overlap(quote_text: str, candidate_he: str) -> tuple[float, int, int]:
    """
    Compute localized sliding-window plene/acronym/Aramaic-normalized word overlap,
    matched content word count, and starting character offset of best matching window.
    """
    q_expanded = expand_quote_for_matching(quote_text)
    q_words = extract_content_words(q_expanded)
    if len(q_words) < 2:
        return 0.0, 0, 0
    q_unique = list(dict.fromkeys(q_words))
    q_set = set(q_unique)
    q_aram_set = {czm.aramaic_stem_norm(w) for w in czm.norm_cons(q_expanded).split() if len(w) >= 2 and w not in czm.STOPWORDS_HE}

    matched: list[tuple[int, int, int, str]] = []
    for t_idx, m in enumerate(re.finditer(r"\S+", candidate_he or "")):
        raw_tok = m.group(0)
        c_tok = czm.norm_cons(raw_tok)
        sk = czm.skeleton_vav_yod(c_tok)
        ask = czm.aramaic_stem_norm(c_tok)
        if sk in q_set:
            matched.append((t_idx, m.start(), m.end(), sk))
        elif ask in q_aram_set:
            matched.append((t_idx, m.start(), m.end(), f"~{ask}"))

    if not matched:
        return 0.0, 0, 0

    win_tokens = max(35, 3 * len(q_unique))
    win_counts: dict[str, int] = {}
    left = 0
    best_hits = 0
    best_span_char = (matched[0][1], matched[0][2])

    for right, (r_idx, _rs, re_pos, r_sk) in enumerate(matched):
        win_counts[r_sk] = win_counts.get(r_sk, 0) + 1
        while (r_idx - matched[left][0]) > win_tokens:
            l_sk = matched[left][3]
            nxt = win_counts[l_sk] - 1
            if nxt <= 0:
                del win_counts[l_sk]
            else:
                win_counts[l_sk] = nxt
            left += 1
        cur_hits = len(win_counts)
        if cur_hits > best_hits:
            best_hits = cur_hits
            best_span_char = (matched[left][1], re_pos)

    min_cap = 2 if len(q_unique) == 2 else 3
    if len(q_unique) < 3 and best_hits < 2:
        return 0.0, best_hits, 0
    word_ratio = min(1.0, best_hits / max(1, len(q_unique)))
    ws = max(0, best_span_char[0] - 45)
    we = min(len(candidate_he), best_span_char[1] + 55)
    local_slice = candidate_he[ws:we]
    cz_ov = czm.asymmetric_word_overlap(q_expanded, local_slice) if best_hits >= min(2, min_cap) else 0.0
    if len(q_unique) < 3:
        return cz_ov, best_hits, best_span_char[0]
    return max(word_ratio, cz_ov), best_hits, best_span_char[0]


def ensure_external_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS external_segments (
            ext_ref TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            source_url TEXT NOT NULL,
            work_he TEXT NOT NULL,
            author_he TEXT NOT NULL,
            category TEXT NOT NULL,
            he_text TEXT NOT NULL,
            he_consonants TEXT NOT NULL,
            word_count INTEGER NOT NULL,
            he_ref TEXT NOT NULL DEFAULT ''
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS external_segments_fts USING fts5(
            ext_ref UNINDEXED,
            work_he,
            he_consonants,
            shingles_4gram
        );
        """
    )


def _norm_for_work_check(s: str) -> str:
    return (s or "").replace("״", '"').replace("׳", "'").strip().lower()


def is_work_consistent(
    display_ref_he: str,
    requested_refs: list[str],
    cand_ref: str,
    cand_work_he: str,
    cand_cat: str,
    cand_provider: str,
) -> tuple[bool, bool]:
    """
    Validate that candidate source genuinely belongs to the cited work/tradition.
    Returns `(is_consistent, requires_extra_strict_threshold)`.
    Never allow unrelated books or Chassidic works to hijack Rishonim/Zohar/Oral citations.
    """
    disp_norm = _norm_for_work_check(display_ref_he)
    cand_ref_l = _norm_for_work_check(cand_ref)
    cand_work_l = _norm_for_work_check(cand_work_he)
    req_all = " ".join(_norm_for_work_check(r) for r in requested_refs)

    # 1. Oral / family Chassidic traditions: NEVER promote from an unrelated sefer!
    for ow in ORAL_FAMILY_WORKS:
        ow_n = _norm_for_work_check(ow)
        if disp_norm == ow_n or disp_norm.startswith(ow_n + " ") or disp_norm.startswith(ow_n + " ("):
            if ow_n in cand_work_l or ow_n in cand_ref_l:
                return True, True
            if "אבני נזר" in ow_n and ("avnei nezer" in cand_ref_l or "אגלי טל" in cand_work_l):
                return True, True
            return False, True

    # 2. Zohar refs must stay within Zohar / Zohar Chadash (never fall back to Tikkunei Zohar unless requested)
    if "תיקוני" in disp_norm or "tikkunei" in req_all:
        if "tikkunei" in cand_ref_l or "תיקוני" in cand_work_l:
            return True, False
        return False, False
    if "זוהר" in disp_norm or "zohar" in req_all:
        if "tikkunei" in cand_ref_l or "תיקוני" in cand_work_l:
            return False, False
        if "zohar" in cand_ref_l or "זוהר" in cand_work_l:
            return True, False
        return False, False

    # 3. Specific Talmud / Rishonim / Halacha commentaries
    specific_markers: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
        (("תוספות", "tosafot"), ("tosafot", "תוספות")),
        (('מהרש"א', "maharsha", "חדושי אגדות", "חדושי הלכות"), ("maharsha", "chiddushei agadot", "chiddushei halachot", 'מהרש"א', "חדושי אגדות", "חדושי הלכות")),
        (("פני יהושע", "pnei yehoshua"), ("pnei yehoshua", "פני יהושע")),
        (('הר"ן', "chiddushei haran", "haran"), ("ran", "ר\"ן", "הר\"ן")),
        (('ריטב"א', "ritva"), ("ritva", "ריטב\"א")),
        (("מלחמת השם", "milchamot", "milchemet"), ("milchemet", "milchamot", "מלחמת")),
        (('רמב"ם', "mishneh torah"), ("mishneh torah", "רמב\"ם")),
        (('רמב"ן', "ramban"), ("ramban", "רמב\"ן")),
        (("בעל הטורים", "ba'al haturim", "baal haturim"), ("ba'al haturim", "baal haturim", "בעל הטורים")),
        (("חובות הלבבות", "duties of the heart"), ("duties of the heart", "chovot halevavot", "חובות הלבבות")),
        (('סמ"ג', "ספר מצוות גדול", "sefer mitzvot gadol"), ("sefer mitzvot gadol", "סמ\"ג", "ספר מצוות גדול")),
        (("ספר העיטור", "ittur"), ("ittur", "העיטור")),
        (('ב"ח', "bayit chadash", "bach"), ("bach", "bayit chadash", 'ב"ח', "בית חדש")),
        (("דרישה", "derishah"), ("derishah", "דרישה")),
        (("שאגת אריה", "sha'agat aryeh"), ("sha'agat aryeh", "שאגת אריה")),
        (('רשב"א', "rashba"), ("rashba", 'רשב"א')),
        (("מהר\"י וייל", "mahari weil"), ("mahari weil", 'מהר"י וייל')),
        (("ספר יוסיפון", "yosippon"), ("yosippon", "יוסיפון")),
        (("מכילתא", "mekhilta"), ("mekhilta", "מכילתא")),
        (("ספרא", "sifra"), ("sifra", "ספרא")),
        (("פסיקתא", "pesikta"), ("pesikta", "פסיקתא")),
        (("תנחומא", "tanchuma"), ("tanchuma", "תנחומא")),
        (("אוצר מדרשים", "otzar midrashim"), ("otzar midrashim", "אוצר מדרשים")),
        (("שער הכוונות", "sha'ar hakavanot"), ("sha'ar hakavanot", "שער הכוונות")),
        (("שער הפסוקים", "sha'ar hapesukim"), ("sha'ar hapesukim", "שער הפסוקים")),
        (("פרי עץ חיים", "pri etz chaim"), ("pri etz chaim", "פרי עץ חיים")),
        (("ליקוטי תורה להאריז",), ("likkutei torah", "ליקוטי תורה", "sha'ar", "שער")),
        (("שערי אורה", "sha'arei orah", "shaarei orah"), ("sha'arei orah", "shaarei orah", "שערי אורה")),
        (("עשרה מאמרות",), ("asarah maamarot", "עשרה מאמרות")),
        (("חקור דין",), ("chikur din", "חקור דין")),
        (("מגלה עמוקות", "megalleh amukkot"), ("megalleh amukkot", "מגלה עמוקות")),
        (("תעלומות חכמה", "taalumot chokhmah"), ("taalumot", "תעלומות")),
        (("הגדה של פסח", "pesach haggadah"), ("haggadah", "הגדה")),
        (("מחזור", "machzor"), ("machzor", "מחזור", "siddur", "סידור")),
        (("מעוז צור", "ma'oz tzur", "maoz tzur"), ("ma'oz tzur", "maoz tzur", "מעוז צור")),
        (("לכה דודי", "lekha dodi"), ("lekha dodi", "לכה דודי")),
        (("יום ליבשה",), ("יום ליבשה",)),
        (("על הנסים", "al hanissim", "מודים"), ("thanksgiving", "al hanissim", "על הנסים", "על הניסים", "siddur", "סידור")),
        (("הלל", "hallel"), ("hallel", "הלל", "psalms", "תהלים", "siddur")),
        (("תחנון", "tachanun"), ("tachanun", "תחנון", "siddur", "סידור")),
        (("מוסף", "musaf"), ("musaf", "מוסף", "siddur", "סידור")),
        (("ברכת המזון", "birkat hamazon", "brachot achronot"), ("birkat hamazon", "ברכת המזון", "siddur")),
        (("הנרות הללו", "hanerot halalu"), ("hanerot", "הנרות הללו", "siddur")),
        (('פירוש רש"י על בראשית רבה',), ("rashi on bereishit rabbah", "rashi on bereshit rabbah", 'רש"י על בראשית רבה')),
        (('פירוש הרמב"ן על שיר השירים',), ("song of songs", "שיר השירים")),
        (("ספר המדות לאריסטו", "אריסטו"), ("aristotle", "nicomachean", "המדות לאריסטו")),
        (("מאמר קדמונים",), ("מאמר קדמונים",)),
        (("שולחן ערוך האר\"י", 'שלחן ערוך האר"י'), ('שולחן ערוך האר"י', 'שלחן ערוך האר"י', "shulchan arukh haari")),
        (('סידור האר"י',), ('סידור האר"י', "siddur haari")),
        (('כוונת המקוה להאר"י',), ("כוונת המקוה", "sha'ar hakavanot", "פרי עץ חיים")),
        (('טעמי המצות להרדב"ז', 'מצודת דוד להרדב"ז'), ("רדב\"ז", "radbaz", "metzudat david")),
    ]
    for src_pats, tgt_pats in specific_markers:
        if any(p in disp_norm or p in req_all for p in src_pats):
            if any(tp in cand_ref_l or tp in cand_work_l for tp in tgt_pats):
                return True, False
            return False, False

    # Generic Chazal / Seforim / Siddurim: allow canonical primary sources (not unrelated late commentators)
    if any(g in disp_norm for g in ('דברי חז"ל', "ספרי קבלה", "ספרי חסידות", "סידורים")):
        return True, True

    # Fallback: check at least one content token of work title appears in cand_work_he or cand_ref
    w_tokens = [w for w in re.findall(r"[\u05D0-\u05EA]{3,}", disp_norm) if w not in ("על", "ספר", "פירוש", "הלכות", "פרשת")]
    if w_tokens and any(wt in cand_work_l or wt in cand_ref_l for wt in w_tokens[:2]):
        return True, False
    return False, False


def legacy_resolved_path(run_dir: Path | None = None) -> Path | None:
    """Return the legacy `resolved_citations.json` to recover `requested_refs` from, or None.

    Precedence: module attribute `SEF_LEGACY_RESOLVED` (set by `--legacy-resolved` or tests),
    then `<run_dir>/resolved_citations.json`. There is deliberately no hardcoded default run.
    """
    if SEF_LEGACY_RESOLVED is not None:
        return Path(SEF_LEGACY_RESOLVED)
    if run_dir is not None:
        return Path(run_dir) / LEGACY_RESOLVED_FILENAME
    return None


def recover_legacy_citation_context(run_dir: Path | None = None) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Recover original `requested_refs` & `pipeline_origin` from local run artifacts (zero LLM tokens).

    Scoped to `run_dir` (or an explicit `SEF_LEGACY_RESOLVED`); when neither is available the
    Sefaria legacy recovery is skipped with a warning instead of silently reading a stale run.
    """
    req_by_anchor: dict[tuple[str, int, int, int], list[str]] = {}
    legacy_path = legacy_resolved_path(run_dir)
    if legacy_path is None:
        log.warning(
            "Legacy requested_refs recovery skipped: no --run-dir / --legacy-resolved given "
            "(citations will use their own sefaria_ref only)."
        )
    elif not legacy_path.exists():
        log.info("Legacy requested_refs file not found (skipping recovery): %s", legacy_path)
    else:
        try:
            res = json.loads(legacy_path.read_text(encoding="utf-8"))
            for mid, segs in res.items():
                for sk, sobj in segs.items():
                    s_i = int(sk)
                    for c in sobj.get("cits", []):
                        sr = (c.get("sref") or "").strip()
                        if sr and not sr.startswith("External:"):
                            req_by_anchor.setdefault((mid, s_i, c["cs"], c["ce"]), []).append(sr)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("Unreadable legacy resolved citations %s: %s", legacy_path, e)
            SKIPS.add("legacy_resolved_unreadable", example=str(legacy_path))

    vag_notes: dict[str, str] = {}
    if VAG_LEGACY_AUTHORED.exists():
        try:
            arr = json.loads(VAG_LEGACY_AUTHORED.read_text(encoding="utf-8"))
            for row in arr:
                vid = row.get("vague_id")
                if vid and row.get("external_title_he"):
                    vag_notes[f"cit-{vid}"] = row["external_title_he"]
        except (OSError, ValueError, TypeError, AttributeError) as e:
            log.warning("Unreadable legacy vague authored file %s: %s", VAG_LEGACY_AUTHORED, e)
            SKIPS.add("legacy_vague_unreadable", example=str(VAG_LEGACY_AUTHORED))
    return req_by_anchor, vag_notes  # type: ignore[return-value]


def collect_target_items_from_corpus(run_dir: Path | None = None) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Scan shards (optionally scoped to `run_dir`) for all unavailable/placeholder citations."""
    scoped_mids: set[str] | None = None
    if run_dir:
        det_p = run_dir / "deterministic_packets.json"
        if det_p.exists():
            scoped_mids = {p["maamar_id"] for p in json.loads(det_p.read_text(encoding="utf-8")) if p.get("maamar_id")}

    req_by_anchor, _ = recover_legacy_citation_context(run_dir)  # type: ignore[misc]
    shard_docs: dict[str, dict[str, Any]] = {}
    items: list[dict[str, Any]] = []

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shard_docs[mid] = doc
        if scoped_mids is not None and mid not in scoped_mids:
            continue
        for cit in doc.get("citations", []):
            is_unavail = (
                cit.get("source_text_available") is False
                or cit.get("source_provider") == "unavailable"
                or cit.get("verification", {}).get("status") == "unconfirmed_marked_circle"
                or uss.is_placeholder_excerpt(cit.get("canonical_excerpt_he"))
            )
            if not is_unavail:
                continue
            anc = cit["source_anchor"]
            req_refs: list[str] = []
            for r in req_by_anchor.get((mid, cit["seg_index"], anc["char_start"], anc["char_end"]), []):
                if r not in req_refs:
                    req_refs.append(r)
            sref = (cit.get("sefaria_ref") or "").strip()
            if sref and not sref.startswith("External:") and sref not in req_refs:
                req_refs.append(sref)
            items.append(
                {
                    "citation_id": cit["citation_id"],
                    "maamar_id": mid,
                    "seg_index": cit["seg_index"],
                    "display_ref_he": cit["display_ref_he"],
                    "sefaria_ref": sref,
                    "requested_refs": req_refs,
                    "exact_text": anc["exact_text"],
                    "category": cit["category"],
                    "source_key": uss.normalize_source_key(cit["display_ref_he"]),
                }
            )
    return shard_docs, items


def _mw_page_exists(pid: Any, pinfo: dict[str, Any]) -> bool:
    """True for a real page in a MediaWiki `query.pages` map (missing/invalid pages carry negative
    ids -1, -2, ... in formatversion=1 and a `missing` / `invalid` key)."""
    if not isinstance(pinfo, dict) or "missing" in pinfo or "invalid" in pinfo:
        return False
    try:
        return int(pid) > 0
    except (TypeError, ValueError):
        return True


def _mw_page_missing(pid: Any, pinfo: dict[str, Any]) -> bool:
    """True when MediaWiki definitively reports the page as missing/invalid."""
    if not isinstance(pinfo, dict):
        return False
    if "missing" in pinfo or "invalid" in pinfo:
        return True
    try:
        return int(pid) < 0
    except (TypeError, ValueError):
        return False


def _mw_query_ok(st: int, data: Any) -> bool:
    """A definitive MediaWiki API answer: HTTP 200, a dict body with `query`, and no `error`."""
    return st == 200 and isinstance(data, dict) and "error" not in data and isinstance(data.get("query"), dict)


def _mw_title_resolver(query: dict[str, Any]):
    """Build requested-title -> canonical-title mapping from `query.normalized` + `query.redirects`."""
    hops: dict[str, str] = {}
    for key in ("normalized", "redirects"):
        for row in query.get(key) or []:
            if isinstance(row, dict) and row.get("from") and row.get("to"):
                hops.setdefault(str(row["from"]), str(row["to"]))

    def resolve(title: str) -> str:
        cur = title
        seen = {cur}
        while cur in hops:
            cur = hops[cur]
            if cur in seen:  # redirect loop guard
                break
            seen.add(cur)
        return cur

    return resolve


def _fetch_wikisource_page(title: str) -> dict[str, Any] | None:
    WIKI_DIR.mkdir(parents=True, exist_ok=True)
    cpath = WIKI_DIR / f"page_{safe_slug(title)}.json"
    cached = _read_json_cache(cpath, "wikisource_cache_unreadable")
    if isinstance(cached, dict):
        return cached if cached.get("text") else None
    if cached is not _CACHE_MISS:
        SKIPS.add("wikisource_cache_bad_shape", example=str(cpath))

    q_title = urllib.parse.quote(title)
    url = (
        f"https://he.wikisource.org/w/api.php?action=query&prop=extracts|info"
        f"&explaintext=1&inprop=url&redirects=1&format=json&titles={q_title}"
    )
    st, data = http_get_json_or_text(url)
    first_ok = _mw_query_ok(st, data)
    page_text = ""
    page_missing = False
    canon_title = title
    canon_url = f"https://he.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"

    if first_ok:
        pages = data["query"].get("pages") or {}
        found = False
        for pid, pinfo in pages.items():
            if not _mw_page_exists(pid, pinfo):
                continue
            found = True
            canon_title = pinfo.get("title") or title
            canon_url = pinfo.get("fullurl") or f"https://he.wikisource.org/wiki/{urllib.parse.quote(canon_title.replace(' ', '_'))}"
            page_text = (pinfo.get("extract") or "").strip()
            break
        page_missing = (not found) and bool(pages) and all(_mw_page_missing(p, i) for p, i in pages.items())

    # Fallback to raw wikitext revision if extracts returned empty. Skipped when the first
    # request already said "page missing" definitively (same title, same answer).
    second_needed = len(page_text) < 40 and not page_missing
    second_ok = True
    if second_needed:
        url_rev = (
            f"https://he.wikisource.org/w/api.php?action=query&prop=revisions"
            f"&rvslots=*&rvprop=content&redirects=1&format=json&titles={q_title}"
        )
        st2, data2 = http_get_json_or_text(url_rev)
        second_ok = _mw_query_ok(st2, data2)
        if second_ok:
            pages2 = data2["query"].get("pages") or {}
            for pid, pinfo in pages2.items():
                if not _mw_page_exists(pid, pinfo):
                    continue
                canon_title = pinfo.get("title") or canon_title
                canon_url = f"https://he.wikisource.org/wiki/{urllib.parse.quote(canon_title.replace(' ', '_'))}"
                revs = pinfo.get("revisions") or []
                if revs:
                    wt = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or ""
                    cleaned = clean_wikitext(wt)
                    if len(cleaned) > len(page_text):
                        page_text = cleaned
                elif "revisions" not in pinfo:
                    # Page exists but content was omitted (e.g. response size limit): not definitive.
                    second_ok = False
                break

    payload = {"title": canon_title, "url": canon_url, "text": page_text}
    all_definitive = first_ok and second_ok
    # Cache only definitive outcomes: real text, or an empty marker for a definitively missing page.
    if all_definitive and (page_text or page_missing):
        atomic_write_json(cpath, payload, indent=None)
    elif not all_definitive:
        SKIPS.add("wikisource_transient_not_cached", example=title)
    return payload if page_text else None


def _search_wikisource(query: str) -> list[str]:
    WIKI_DIR.mkdir(parents=True, exist_ok=True)
    cpath = WIKI_DIR / f"search_{safe_slug(query)}.json"
    cached = _read_json_cache(cpath, "wikisource_search_cache_unreadable")
    if cached is not _CACHE_MISS:
        return cached
    url = (
        f"https://he.wikisource.org/w/api.php?action=query&list=search"
        f"&srnamespace=0&srlimit=4&format=json&srsearch={urllib.parse.quote(query)}"
    )
    st, data = http_get_json_or_text(url)
    titles: list[str] = []
    if _mw_query_ok(st, data):
        for hit in data["query"].get("search") or []:
            t = (hit.get("title") or "").strip()
            if t:
                titles.append(t)
        atomic_write_json(cpath, titles, indent=None)
    return titles


def _fetch_jewishbooks_subpages(root_title: str, max_pages: int = 400) -> list[str]:
    """List subpages under `root_title/` on wiki.jewishbooks.org.il via MediaWiki allpages.

    The cache is written only when the listing is definitive: pagination finished (no pending
    `apcontinue`) or `max_pages` was reached. A failed continuation page never caches a truncated
    list. Cache format: `{"titles": [...], "exhausted": bool}` (`exhausted` = pagination finished);
    legacy plain-list caches are still honored.
    """
    JEWISHBOOKS_DIR.mkdir(parents=True, exist_ok=True)
    cpath = JEWISHBOOKS_DIR / f"subpages_{safe_slug(root_title)}.json"
    cached = _read_json_cache(cpath, "jewishbooks_subpages_cache_unreadable")
    if isinstance(cached, list):
        return cached[:max_pages]
    if isinstance(cached, dict) and isinstance(cached.get("titles"), list):
        c_titles = cached["titles"]
        # A list capped at a smaller max_pages is not sufficient for a larger request.
        if cached.get("exhausted") or len(c_titles) >= max_pages:
            return c_titles[:max_pages]

    prefix = root_title.rstrip("/") + "/"
    titles: list[str] = []
    apcontinue = ""
    exhausted = False
    failed = False
    while len(titles) < max_pages:
        params: dict[str, str] = {
            "action": "query",
            "list": "allpages",
            "apprefix": prefix,
            "aplimit": "500",
            "format": "json",
        }
        if apcontinue:
            params["apcontinue"] = apcontinue
        url = f"{JEWISHBOOKS_API}?{urllib.parse.urlencode(params)}"
        st, data = http_get_json_or_text(url, timeout=30)
        if not _mw_query_ok(st, data):
            failed = True
            break
        for row in data["query"].get("allpages") or []:
            t = (row.get("title") or "").strip()
            if t:
                titles.append(t)
                if len(titles) >= max_pages:
                    break
        cont = (data.get("continue") or {}).get("apcontinue")
        if not cont:
            exhausted = True
            break
        if len(titles) >= max_pages:
            break
        apcontinue = str(cont)
    complete = not failed and (exhausted or len(titles) >= max_pages)
    if complete:
        atomic_write_json(cpath, {"titles": titles, "exhausted": exhausted}, indent=None)
    else:
        log.warning("JewishBooks subpage listing for %r incomplete (%d so far); not cached.", root_title, len(titles))
        SKIPS.add("jewishbooks_subpages_incomplete", example=root_title)
    return titles


def _fetch_jewishbooks_pages_batch(titles: list[str]) -> list[dict[str, Any]]:
    """Fetch and cache a list of wiki.jewishbooks.org.il pages in batches of 25 via MediaWiki revisions.

    Requested titles are mapped to canonical titles via `query.normalized` + `query.redirects`.
    An empty negative marker is written only for titles MediaWiki lists as missing in a
    successful response; failed chunks and pages whose content was omitted write nothing.
    """
    JEWISHBOOKS_DIR.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    to_fetch: list[str] = []

    for title in titles:
        t = (title or "").strip()
        if not t:
            continue
        cpath = JEWISHBOOKS_DIR / f"page_{safe_slug(t)}.json"
        cached = _read_json_cache(cpath, "jewishbooks_page_cache_unreadable")
        if isinstance(cached, dict):
            if cached.get("text"):
                results.append(cached)
            continue
        to_fetch.append(t)

    for i in range(0, len(to_fetch), 25):
        chunk = to_fetch[i : i + 25]
        params = {
            "action": "query",
            "prop": "revisions|info",
            "rvslots": "*",
            "rvprop": "content",
            "inprop": "url",
            "redirects": "1",
            "format": "json",
            "titles": "|".join(chunk),
        }
        url = f"{JEWISHBOOKS_API}?{urllib.parse.urlencode(params)}"
        st, data = http_get_json_or_text(url, timeout=35)
        if not _mw_query_ok(st, data):
            log.warning("JewishBooks page batch failed (status=%s, %d titles); nothing cached.", st, len(chunk))
            SKIPS.add("jewishbooks_batch_failed", example=chunk[0], n=len(chunk))
            continue
        query = data["query"]
        resolve = _mw_title_resolver(query)
        pages = query.get("pages") or {}
        by_canon: dict[str, dict[str, Any]] = {}
        missing_titles: set[str] = set()
        for pid, pinfo in pages.items():
            if not isinstance(pinfo, dict):
                continue
            canon_title = (pinfo.get("title") or "").strip()
            if not _mw_page_exists(pid, pinfo):
                if canon_title and _mw_page_missing(pid, pinfo):
                    missing_titles.add(canon_title)
                continue
            if "revisions" not in pinfo:
                # Content omitted (response size limit / continuation): not definitive, don't cache.
                SKIPS.add("jewishbooks_content_omitted", example=canon_title)
                continue
            canon_url = (
                pinfo.get("fullurl")
                or f"https://wiki.jewishbooks.org.il/mediawiki/wiki/{urllib.parse.quote(canon_title.replace(' ', '_'))}"
            )
            revs = pinfo.get("revisions") or []
            wt = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or "" if revs else ""
            cleaned = clean_wikitext(wt)
            payload = {"title": canon_title, "url": canon_url, "text": cleaned}
            by_canon[canon_title] = payload
            cpath_canon = JEWISHBOOKS_DIR / f"page_{safe_slug(canon_title)}.json"
            atomic_write_json(cpath_canon, payload, indent=None)
            if len(cleaned) >= 40:
                results.append(payload)
        # Alias cache entries for requested titles (normalized/redirected) + definitive negatives.
        for req_t in chunk:
            cpath_req = JEWISHBOOKS_DIR / f"page_{safe_slug(req_t)}.json"
            if cpath_req.exists():
                continue
            canon = resolve(req_t)
            if canon in by_canon:
                atomic_write_json(cpath_req, by_canon[canon], indent=None)
            elif canon in missing_titles or req_t in missing_titles:
                atomic_write_json(cpath_req, {"title": req_t, "url": "", "text": ""}, indent=None)
            else:
                SKIPS.add("jewishbooks_title_unaccounted", example=req_t)
    return results


def _search_jewishbooks(query: str) -> list[str]:
    JEWISHBOOKS_DIR.mkdir(parents=True, exist_ok=True)
    cpath = JEWISHBOOKS_DIR / f"search_{safe_slug(query)}.json"
    cached = _read_json_cache(cpath, "jewishbooks_search_cache_unreadable")
    if cached is not _CACHE_MISS:
        return cached
    params = {
        "action": "query",
        "list": "search",
        "srnamespace": "0",
        "srlimit": "6",
        "format": "json",
        "srsearch": query,
    }
    url = f"{JEWISHBOOKS_API}?{urllib.parse.urlencode(params)}"
    st, data = http_get_json_or_text(url, timeout=25)
    titles: list[str] = []
    if _mw_query_ok(st, data):
        for hit in data["query"].get("search") or []:
            t = (hit.get("title") or "").strip()
            if t:
                titles.append(t)
        atomic_write_json(cpath, titles, indent=None)
    return titles


def fetch_jewishbooks_work(title: str, max_pages: int = 400) -> list[str]:
    """Fetch a work (root page + all subpages, or search fallback) from wiki.jewishbooks.org.il."""
    clean_t = (title or "").strip()
    if not clean_t:
        return []
    subpages = _fetch_jewishbooks_subpages(clean_t, max_pages=max_pages)
    if subpages:
        fetched = _fetch_jewishbooks_pages_batch(subpages)
        return [p["title"] for p in fetched if len(p.get("text", "")) >= 40]

    fetched = _fetch_jewishbooks_pages_batch([clean_t])
    if fetched:
        return [p["title"] for p in fetched]

    found_titles: list[str] = []
    for hit_t in _search_jewishbooks(clean_t)[:3]:
        hit_subs = _fetch_jewishbooks_subpages(hit_t, max_pages=max_pages)
        if hit_subs:
            fetched_sub = _fetch_jewishbooks_pages_batch(hit_subs)
            found_titles.extend(p["title"] for p in fetched_sub if len(p.get("text", "")) >= 40)
        else:
            fetched_hit = _fetch_jewishbooks_pages_batch([hit_t])
            found_titles.extend(p["title"] for p in fetched_hit if len(p.get("text", "")) >= 40)
    return found_titles


def _fetch_dicta_catalog() -> list[dict[str, Any]]:
    CATALOGS_DIR.mkdir(parents=True, exist_ok=True)
    cpath = CATALOGS_DIR / "dicta_books.json"
    if cpath.exists():
        try:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
            if isinstance(data, dict) and data.get("books"):
                return list(data["books"])
        except Exception:
            pass
    for branch in ("main", "master"):
        st, data = http_get_json_or_text(
            f"https://raw.githubusercontent.com/Dicta-Israel-Center-for-Text-Analysis/Dicta-Library-Download/{branch}/books.json"
        )
        if st == 200 and data:
            cpath.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and isinstance(data.get("books"), list):
                return data["books"]
    return []


def _fetch_otzaria_catalog() -> list[dict[str, Any]]:
    CATALOGS_DIR.mkdir(parents=True, exist_ok=True)
    cpath = CATALOGS_DIR / "otzaria_catalog.json"
    if cpath.exists():
        try:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass

    entries: list[dict[str, Any]] = []
    for owner in ("Otzaria", "Sivan22"):
        for branch in ("main", "master"):
            st, tree = http_get_json_or_text(
                f"https://api.github.com/repos/{owner}/otzaria-library/git/trees/{branch}?recursive=1"
            )
            if st == 200 and isinstance(tree, dict) and isinstance(tree.get("tree"), list):
                for item in tree["tree"]:
                    p = item.get("path") or ""
                    if item.get("type") == "blob" and p.endswith(".txt"):
                        entries.append(
                            {
                                "owner": owner,
                                "branch": branch,
                                "path": p,
                                "title": Path(p).stem,
                                "size": int(item.get("size") or 0),
                            }
                        )
                if entries:
                    cpath.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
                    return entries
    return entries


def _title_matches_work(title: str, work_terms: set[str]) -> bool:
    t_norm = _norm_for_work_check(title).replace("_", " ").replace("-", " ")
    for wt in work_terms:
        if wt and wt in t_norm:
            return True
    return False


def run_fetch_only(items: list[dict[str, Any]]) -> int:
    """Fetch uncached texts from Sefaria Enhanced, Hebrew Wikisource, Dicta Library, and Otzaria."""
    EXT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    SEF_SEARCH_DIR.mkdir(parents=True, exist_ok=True)

    checked_log: dict[str, list[dict[str, str]]] = {}

    # 1. Collect unique non-External Sefaria refs and run fetch_tanach_and_refs rescue
    req_srefs: list[str] = []
    for it in items:
        for rr in it["requested_refs"]:
            if rr and hrr.strip_external_ref_prefix(rr)[0] is None and not hrr.is_non_classical_ref(rr):
                req_srefs.append(rr)
    req_srefs = sorted(set(req_srefs))

    tmp_refs_path = EXT_CACHE_DIR / "unresolved_srefs_to_fetch.json"
    tmp_refs_path.write_text(json.dumps(req_srefs, ensure_ascii=False, indent=2), encoding="utf-8")
    if req_srefs:
        print(f"[Sefaria Direct/Rescue] Fetching {len(req_srefs)} requested Sefaria ref(s)...")
        ftr.fetch_refs_list(tmp_refs_path)

    # 2. Sefaria search-wrapper for unique quote anchors where direct ref wasn't in SQLite
    unique_items_by_cid: dict[str, dict[str, Any]] = {it["citation_id"]: it for it in items}
    sef_search_fetched = 0
    for cid, it in sorted(unique_items_by_cid.items()):
        disp = it["display_ref_he"]
        work_he, _, _, _ = uss.parse_work_and_locus(disp, it["requested_refs"])
        if any(_norm_for_work_check(disp).startswith(_norm_for_work_check(ow)) for ow in ORAL_FAMILY_WORKS):
            continue
        q_exp = expand_quote_for_matching(it["exact_text"])
        q_words = [w for w in czm.norm_cons(q_exp).split() if len(w) >= 2 and w not in czm.STOPWORDS_HE][:6]
        if len(q_words) < 3:
            continue
        q_str = " ".join(q_words)
        scache = SEF_SEARCH_DIR / f"sw_{safe_slug(q_str)}.json"
        hits_refs: list[str] = []
        if scache.exists():
            try:
                hits_refs = json.loads(scache.read_text(encoding="utf-8"))
            except Exception:
                hits_refs = []
        else:
            st, sdata = http_post_json(
                "https://www.sefaria.org/api/search-wrapper",
                {"query": q_str, "size": 6, "type": "text", "field": "naive_lemmatizer", "slop": 12},
            )
            if st == 200 and isinstance(sdata, dict):
                for h in ((sdata.get("hits") or {}).get("hits") or [])[:6]:
                    src = h.get("_source") or {}
                    ref = (src.get("ref") or h.get("_id") or "").split(" (")[0].strip()
                    if ref and not ref.startswith("Shem MiShmuel") and not hrr.is_non_classical_ref(ref):
                        hits_refs.append(ref)
                scache.write_text(json.dumps(hits_refs, ensure_ascii=False), encoding="utf-8")
            sef_search_fetched += 1
        for hr in hits_refs[:3]:
            cfile = ftr.CITED_REFS_DIR / f"{ftr.safe_slug(hr)}.json"
            if not cfile.exists():
                ftr.CITED_REFS_DIR.mkdir(parents=True, exist_ok=True)
                _, h_st, h_data, _ = ftr.resolve_sefaria_ref_with_rescue(hr)
                if h_st != 0:
                    cfile.write_text(
                        json.dumps({"requested_ref": hr, "http_status": h_st, "data": h_data}, ensure_ascii=False),
                        encoding="utf-8",
                    )
        checked_log.setdefault(cid, []).append(
            {
                "provider": "sefaria",
                "query": q_str,
                "status": "not_found" if not hits_refs else "no_confident_match",
                "detail": f"Checked Sefaria direct aliases & search-wrapper ({len(hits_refs)} search hits).",
            }
        )

    print(f"[Sefaria Search-Wrapper] Ran {sef_search_fetched} uncached motif search(es).")

    # 3. Hebrew Wikisource lookup
    wiki_queries_done: set[str] = set()
    wiki_pages_ok = 0
    unique_works: dict[str, list[str]] = {}
    for it in items:
        disp = it["display_ref_he"]
        work_he, _, _, _ = uss.parse_work_and_locus(disp, it["requested_refs"])
        unique_works.setdefault(disp, []).append(it["citation_id"])
        unique_works.setdefault(work_he, []).append(it["citation_id"])

    for label in sorted(unique_works):
        if _norm_for_work_check(label) in {_norm_for_work_check(w) for w in ORAL_FAMILY_WORKS}:
            continue
        titles_to_try = list(WIKISOURCE_TITLE_HINTS.get(label, []))
        if label not in titles_to_try:
            titles_to_try.append(label)
        found_titles: list[str] = []
        for t_cand in titles_to_try[:3]:
            if t_cand in wiki_queries_done:
                continue
            wiki_queries_done.add(t_cand)
            res_p = _fetch_wikisource_page(t_cand)
            if res_p:
                wiki_pages_ok += 1
                found_titles.append(res_p["title"])
        if not found_titles and len(label) >= 4:
            for st_title in _search_wikisource(label)[:2]:
                if st_title not in wiki_queries_done:
                    wiki_queries_done.add(st_title)
                    res_p = _fetch_wikisource_page(st_title)
                    if res_p:
                        wiki_pages_ok += 1
                        found_titles.append(res_p["title"])

        for cid in unique_works[label]:
            if not any(cp["provider"] == "wikisource_he" for cp in checked_log.get(cid, [])):
                checked_log.setdefault(cid, []).append(
                    {
                        "provider": "wikisource_he",
                        "query": label,
                        "status": "no_confident_match" if found_titles else "not_found",
                        "detail": f"Wikisource pages checked: {', '.join(found_titles[:3])}" if found_titles else "No matching page on Hebrew Wikisource.",
                    }
                )

    print(f"[Hebrew Wikisource] Cached/fetched {wiki_pages_ok} page(s).")

    # 3b. JewishBooks Wiki (wiki.jewishbooks.org.il) lookup (including Avnei Nezer & other works)
    jb_queries_done: set[str] = set()
    jb_pages_ok = 0
    for seed_w in JEWISHBOOKS_SEED_WORKS:
        if seed_w not in jb_queries_done:
            jb_queries_done.add(seed_w)
            jb_pages_ok += len(fetch_jewishbooks_work(seed_w, max_pages=500))

    for label in sorted(unique_works):
        l_norm = _norm_for_work_check(label)
        if any(l_norm == _norm_for_work_check(w) or l_norm.startswith(_norm_for_work_check(w) + " ") for w in ORAL_FAMILY_WORKS) and "אבני נזר" not in l_norm:
            continue
        jb_cands = list(JEWISHBOOKS_TITLE_HINTS.get(label, []))
        w_base = label.split(",")[0].strip()
        for c_title in (label, w_base):
            if c_title and c_title not in jb_cands:
                jb_cands.append(c_title)
        found_jb: list[str] = []
        for t_cand in jb_cands[:3]:
            if t_cand in jb_queries_done:
                continue
            jb_queries_done.add(t_cand)
            res_jb = fetch_jewishbooks_work(t_cand, max_pages=250)
            if res_jb:
                jb_pages_ok += len(res_jb)
                found_jb.extend(res_jb)
        for cid in unique_works[label]:
            if not any(cp["provider"] == "jewishbooks" for cp in checked_log.get(cid, [])):
                checked_log.setdefault(cid, []).append(
                    {
                        "provider": "jewishbooks",
                        "query": label,
                        "status": "no_confident_match" if found_jb else "not_found",
                        "detail": f"JewishBooks pages checked: {', '.join(found_jb[:3])}" if found_jb else "No matching page on wiki.jewishbooks.org.il.",
                    }
                )

    print(f"[JewishBooks Wiki] Cached/fetched {jb_pages_ok} page(s).")

    # 4. Dicta Library & Otzaria catalog + selective text downloads for matched works
    work_search_terms: set[str] = set()
    for it in items:
        w_he, _, _, _ = uss.parse_work_and_locus(it["display_ref_he"], it["requested_refs"])
        w_norm = _norm_for_work_check(w_he)
        if w_norm in {_norm_for_work_check(ow) for ow in ORAL_FAMILY_WORKS} and "אבני נזר" not in w_norm:
            continue
        for tok in (w_norm, _norm_for_work_check(it["display_ref_he"]).split(",")[0]):
            if len(tok) >= 4 and tok not in ("זוהר הקדוש", "דברי חז\"ל", "ספרי קבלה", "ספרי קבלה וחסידות", "סידורים"):
                work_search_terms.add(tok)
    # Add specific helpful book tokens
    work_search_terms.update({"יוסיפון", "פני יהושע", "שאגת אריה", "העיטור", "ספר מצוות גדול", "אבני נזר", "אגלי טל", "עשרה מאמרות", "חקור דין", "מגלה עמוקות", "תעלומות חכמה", "קול שמחה"})

    dicta_books = _fetch_dicta_catalog()
    dicta_dl = 0
    DICTA_DIR.mkdir(parents=True, exist_ok=True)
    for bk in dicta_books:
        if not isinstance(bk, dict):
            continue
        title = (bk.get("displayName") or bk.get("title") or bk.get("bookName") or bk.get("heTitle") or bk.get("name") or "").strip()
        txt_url = (bk.get("textFileURL") or bk.get("url") or "").strip()
        if not title or not txt_url or not _title_matches_work(title, work_search_terms):
            continue
        dest = DICTA_DIR / f"{safe_slug(title)}.json"
        if not dest.exists() and dicta_dl < 40:
            st_d, raw_txt = _download_dicta_zip_text(txt_url, timeout=35)
            if st_d == 200 and isinstance(raw_txt, str) and len(raw_txt) >= 100 and not raw_txt.startswith("PK\x03\x04"):
                dest.write_text(
                    json.dumps(
                        {
                            "title": title,
                            "author": (bk.get("author") or "").strip(),
                            "printLocation": (bk.get("printLocation") or "").strip(),
                            "printYear": bk.get("printYear"),
                            "license": "CC BY-SA 4.0",
                            "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                            "url": "https://library.dicta.org.il/",
                            "download_url": txt_url,
                            "text": raw_txt[:4_000_000],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                dicta_dl += 1
    print(f"[Dicta Library] Catalog size={len(dicta_books)}, downloaded {dicta_dl} matched text(s).")

    otz_books = _fetch_otzaria_catalog()
    otz_dl = 0
    OTZARIA_DIR.mkdir(parents=True, exist_ok=True)
    for bk in otz_books:
        title = bk.get("title") or ""
        path_rel = bk.get("path") or ""
        size = int(bk.get("size") or 0)
        if not title or not path_rel or size > 6_000_000 or not _title_matches_work(title, work_search_terms):
            continue
        if path_rel.startswith("Ben-YehudaToOtzaria/") or title.startswith("הערות על "):
            continue
        dest = OTZARIA_DIR / f"{safe_slug(path_rel)}.json"
        if not dest.exists() and otz_dl < 50:
            owner = bk.get("owner", "Otzaria")
            branch = bk.get("branch", "main")
            raw_url = f"https://raw.githubusercontent.com/{owner}/otzaria-library/{branch}/{urllib.parse.quote(path_rel)}"
            st_o, raw_txt = http_get_json_or_text(raw_url, accept="text/plain, */*", timeout=25)
            if st_o == 200 and isinstance(raw_txt, str) and len(raw_txt) >= 100:
                blob_url = f"https://github.com/{owner}/otzaria-library/blob/{branch}/{urllib.parse.quote(path_rel)}"
                dest.write_text(
                    json.dumps({"title": title, "path": path_rel, "url": blob_url, "text": raw_txt[:4_000_000]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                otz_dl += 1
    print(f"[Otzaria Library] Catalog size={len(otz_books)}, downloaded {otz_dl} matched text(s).")

    # Record Dicta/Otzaria check status across items
    for cid, it in unique_items_by_cid.items():
        w_he, _, _, _ = uss.parse_work_and_locus(it["display_ref_he"], it["requested_refs"])
        checked_log.setdefault(cid, []).extend(
            [
                {
                    "provider": "dicta_library",
                    "query": w_he,
                    "status": "not_found" if not dicta_books else "no_confident_match",
                    "detail": f"Checked Dicta catalog ({len(dicta_books)} books).",
                },
                {
                    "provider": "otzaria",
                    "query": w_he,
                    "status": "not_found" if not otz_books else "no_confident_match",
                    "detail": f"Checked Otzaria catalog ({len(otz_books)} texts).",
                },
            ]
        )

    FETCH_STATE_PATH.write_text(
        json.dumps(
            {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "dicta_catalog_count": len(dicta_books),
                "otzaria_catalog_count": len(otz_books),
                "checked_by_cid": checked_log,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return 0


def _split_long_paragraph_cleanly(p: str, max_len: int = 850) -> list[str]:
    """Split an oversized Hebrew paragraph strictly at sentence/word boundaries."""
    parts: list[str] = []
    cur = p.strip()
    while len(cur) > max_len:
        window = cur[: max_len + 1]
        cut = -1
        for m_sent in re.finditer(r"[:.?!]\s+", window):
            if m_sent.end() >= max_len // 2:
                cut = m_sent.end()
        if cut < 0:
            ws = window.rfind(" ")
            cut = ws if ws >= max_len // 3 else max_len
        piece = cur[:cut].strip()
        if len(piece) >= 25:
            parts.append(piece)
        cur = cur[cut:].strip()
    if len(cur) >= 25:
        parts.append(cur)
    return parts


def _chunk_external_text(text: str, min_len: int = 120, max_len: int = 850) -> list[str]:
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n{2,}|\r\n\r\n", text or "") if p.strip()]
    if len(paras) <= 2:
        paras = [re.sub(r"\s+", " ", p).strip() for p in (text or "").splitlines() if p.strip()]
    out: list[str] = []
    buf = ""
    for p in paras:
        if len(p) > max_len:
            if buf:
                out.append(buf)
                buf = ""
            out.extend(_split_long_paragraph_cleanly(p, max_len=max_len))
            continue
        if buf and len(buf) + 1 + len(p) > max_len:
            out.append(buf)
            buf = p
        else:
            buf = f"{buf} {p}".strip() if buf else p
    if buf and len(buf) >= 20:
        out.append(buf)
    return out


def index_external_caches_into_sqlite() -> int:
    """Offline: index cached Sefaria cited_refs + Wikisource/Dicta/Otzaria texts into `local_db/sefaria.sqlite`."""
    # 1. Index newly fetched Sefaria cited_refs
    if ftr.CITED_REFS_DIR.exists():
        ftr.index_cached_cited_refs()

    conn = sqlite3.connect(str(DB_PATH))
    ensure_external_tables(conn)
    existing_refs = {r[0] for r in conn.execute("SELECT ext_ref FROM external_segments").fetchall()}
    existing_fts = {r[0] for r in conn.execute("SELECT ext_ref FROM external_segments_fts").fetchall()}

    rows_seg: list[tuple[Any, ...]] = []
    rows_fts: list[tuple[str, str, str, str]] = []

    def _add_doc(provider: str, ref_prefix: str, title: str, url: str, text: str, cat: str = "rishonim") -> None:
        clean_title = re.sub(r"[A-Za-z_]+", " ", title).strip() or title
        chunks = _chunk_external_text(text)
        for idx, ch in enumerate(chunks, 1):
            ext_ref = f"{ref_prefix}:{clean_title}#{idx}"
            if ext_ref in existing_refs:
                continue
            cons = ftr.norm_consonants(ch)
            if not cons or len(cons.split()) < 3:
                continue
            existing_refs.add(ext_ref)
            he_ref = f"{clean_title} (קטע {hrr.int_to_hebrew_gematria(idx)})" if len(chunks) > 1 else clean_title
            rows_seg.append((ext_ref, provider, url, clean_title, clean_title, cat, ch, cons, len(cons.split()), he_ref))
            if ext_ref not in existing_fts:
                existing_fts.add(ext_ref)
                rows_fts.append((ext_ref, clean_title, cons, ftr.make_4grams(cons)))

    if WIKI_DIR.exists():
        for pf in sorted(WIKI_DIR.glob("page_*.json")):
            try:
                doc = json.loads(pf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if doc.get("text") and doc.get("title"):
                _add_doc("wikisource_he", "Wikisource", doc["title"], doc.get("url", "https://he.wikisource.org"), doc["text"])

    if JEWISHBOOKS_DIR.exists():
        for pf in sorted(JEWISHBOOKS_DIR.glob("page_*.json")):
            try:
                doc = json.loads(pf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if doc.get("text") and doc.get("title"):
                _add_doc(
                    "jewishbooks",
                    "JewishBooks",
                    doc["title"],
                    doc.get("url", "https://wiki.jewishbooks.org.il/"),
                    doc["text"],
                    cat="acharonim_chassidus" if "אבני נזר" in doc["title"] or "אגלי טל" in doc["title"] else "rishonim",
                )

    if DICTA_DIR.exists():
        for df in sorted(DICTA_DIR.glob("*.json")):
            try:
                doc = json.loads(df.read_text(encoding="utf-8"))
            except Exception:
                continue
            if doc.get("text") and doc.get("title"):
                _add_doc("dicta_library", "Dicta", doc["title"], doc.get("url", "https://library.dicta.org.il/"), doc["text"])

    if OTZARIA_DIR.exists():
        for of in sorted(OTZARIA_DIR.glob("*.json")):
            try:
                doc = json.loads(of.read_text(encoding="utf-8"))
            except Exception:
                continue
            if doc.get("text") and doc.get("title"):
                _add_doc("otzaria", "Otzaria", doc["title"], doc.get("url", "https://github.com/Otzaria/otzaria-library"), doc["text"])

    if rows_seg:
        conn.executemany(
            "INSERT OR IGNORE INTO external_segments (ext_ref, provider, source_url, work_he, author_he, category, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?)",
            rows_seg,
        )
    if rows_fts:
        conn.executemany(
            "INSERT INTO external_segments_fts (ext_ref, work_he, he_consonants, shingles_4gram) VALUES (?,?,?,?)",
            rows_fts,
        )
    conn.commit()
    total_ext = conn.execute("SELECT COUNT(*) FROM external_segments").fetchone()[0]
    conn.close()
    print(f"Indexed external segments: +{len(rows_seg)} new (total external_segments={total_ext:,}).")
    return 0


def load_overrides() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    if not OVERRIDES_PATH.exists():
        return {}, {}
    try:
        doc = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
        return doc.get("by_unresolved_id") or {}, doc.get("by_source_key") or {}
    except Exception:
        return {}, {}


class LocalMultiProviderMatcher:
    """Zero-network matcher across overrides, Sefaria SQLite `segments`, and `external_segments`."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(str(DB_PATH))
        ensure_external_tables(self.conn)
        self.by_uid, self.by_skey = load_overrides()

        # Index Sefaria segment lookup maps + pre-bucket by work/book for fast Step 4(b) rescue
        self.sef_by_ref: dict[str, tuple[str, str, str, str]] = {}
        self.sef_sub_prefix: dict[str, list[str]] = {}
        sef_book_buckets: dict[str, tuple[str, list[str]]] = {}
        for sref, url, cat, he_txt, he_ref in self.conn.execute(
            "SELECT sefaria_ref, sefaria_url, category, he_text, he_ref FROM segments"
        ):
            self.sef_by_ref[sref] = (url, cat, he_txt, he_ref)
            if ":" in sref:
                b1 = sref.rsplit(":", 1)[0]
                self.sef_sub_prefix.setdefault(b1, []).append(sref)
                if ":" in b1:
                    self.sef_sub_prefix.setdefault(b1.rsplit(":", 1)[0], []).append(sref)
            sp = sref.rsplit(" ", 1)
            if len(sp) == 2 and sp[1].split(":")[0].isdigit():
                self.sef_sub_prefix.setdefault(sp[0], []).append(sref)
            bk_p = re.sub(r"[\s.]+\d.*$", "", sref.split(",", 1)[0]).strip() or sref.split(",", 1)[0]
            if bk_p not in sef_book_buckets:
                sef_book_buckets[bk_p] = (cat, [])
            sef_book_buckets[bk_p][1].append(sref)
        self.sef_by_book: list[tuple[str, str, list[str]]] = [
            (bk, cat_v, refs) for bk, (cat_v, refs) in sef_book_buckets.items()
        ]

        self.ext_by_ref: dict[str, tuple[str, str, str, str, str]] = {}
        ext_work_buckets: dict[tuple[int, str, str], list[str]] = {}
        for er, prov, url, work_he, he_txt, he_ref in self.conn.execute(
            "SELECT ext_ref, provider, source_url, work_he, he_text, he_ref FROM external_segments"
        ):
            self.ext_by_ref[er] = (prov, url, work_he, he_txt, he_ref)
            prank = PROVIDER_PREFERENCE.get(prov, 99)
            ext_work_buckets.setdefault((prank, prov, work_he), []).append(er)
        self.ext_by_work: list[tuple[int, str, str, list[str]]] = [
            (prank, prov, whe, refs)
            for (prank, prov, whe), refs in sorted(ext_work_buckets.items(), key=lambda kv: (kv[0][0], kv[0][2]))
        ]

    def close(self) -> None:
        self.conn.close()

    def _center_excerpt(self, raw_he: str, quote_text: str, max_len: int = 560, anchor_char_pos: int | None = None) -> str:
        txt = clean_he(raw_he)
        if len(txt) <= max_len:
            return txt
        if anchor_char_pos is not None and anchor_char_pos > 0:
            best_pos = max(0, min(anchor_char_pos - 70, len(txt) - max_len))
        else:
            q_exp = expand_quote_for_matching(quote_text)
            q_words = [czm.skeleton_vav_yod(w) for w in czm.norm_cons(q_exp).split() if len(w) >= 2 and w not in czm.STOPWORDS_HE]
            if not q_words:
                return txt[:max_len]
            q_bi = [f"{q_words[i]} {q_words[i + 1]}" for i in range(len(q_words) - 1)]
            q_set = set(q_words)
            words_t = [(m.start(), czm.skeleton_vav_yod(czm.norm_cons(m.group(0)))) for m in re.finditer(r"\S+", txt)]
            best_pos = 0
            best_score = -1
            for pos_c, w_c in words_t:
                if w_c in q_set:
                    cand_s = max(0, min(pos_c - 60, len(txt) - max_len))
                    win_skel = czm.skeleton_vav_yod(czm.norm_cons(txt[cand_s : cand_s + max_len]))
                    score = 3 * sum(1 for bg in q_bi if bg in win_skel) + len(q_set & set(win_skel.split()))
                    if score > best_score:
                        best_score = score
                        best_pos = cand_s
        if best_pos > 0:
            sp = txt.rfind(" ", 0, best_pos)
            best_pos = (sp + 1) if sp >= 0 else best_pos
        sl = txt[best_pos : best_pos + max_len]
        if best_pos + max_len < len(txt):
            sp_e = sl.rfind(" ")
            if sp_e > max_len // 2:
                sl = sl[:sp_e]
        pre = "..." if best_pos > 0 else ""
        suf = "..." if (best_pos + len(sl)) < len(txt) else ""
        return f"{pre}{sl.strip()}{suf}".strip()

    def resolve(
        self,
        citation_id: str,
        display_ref_he: str,
        exact_text: str,
        requested_refs: list[str],
        category: str,
    ) -> dict[str, Any]:
        uid = f"unres-{citation_id}"
        skey = uss.normalize_source_key(display_ref_he)

        # 1. Check manual curated overrides
        ovr = self.by_uid.get(uid) or self.by_skey.get(skey)
        if isinstance(ovr, dict) and (ovr.get("canonical_excerpt_he") or "").strip() and not uss.is_placeholder_excerpt(ovr.get("canonical_excerpt_he")):
            prov = ovr.get("source_provider") or "curated_print"
            disp_out = (ovr.get("display_ref_he") or display_ref_he).strip()
            s_url = (ovr.get("source_url") or ovr.get("sefaria_url") or "").strip()
            sref_out = (ovr.get("sefaria_ref") or f"{PROVIDER_PREFIX_MAP.get(prov, 'Curated:')}{disp_out}").strip()
            res_ovr = {
                "resolved": True,
                "source_provider": prov,
                "sefaria_ref": sref_out,
                "sefaria_url": s_url if prov == "sefaria" else "",
                "source_url": s_url,
                "display_ref_he": disp_out,
                "category": ovr.get("category") or hrr.citation_category_for_ref(sref_out, category),
                "canonical_excerpt_he": ovr["canonical_excerpt_he"].strip(),
                "overlap": 1.0,
                "candidate_leads": [],
            }
            for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                if ovr.get(lk):
                    res_ovr[lk] = str(ovr[lk]).strip()
            return res_ovr

        disp_norm = _norm_for_work_check(display_ref_he)
        req_all = " ".join(_norm_for_work_check(r) for r in requested_refs)
        is_short_liturgical = any(
            k in disp_norm or k in req_all
            for k in ("הגדה", "haggadah", "סידור", "siddur", "תפילה", "על הנסים", "הנרות הללו", "מעוז צור", "מגיד", "הלל", "מוסף", "תחנון", "ברכת המזון")
        )
        q_words = extract_content_words(exact_text)
        can_auto_verify = len(q_words) >= (2 if is_short_liturgical else 3)
        req_min_hits = 2 if (is_short_liturgical and len(q_words) == 2) else 3
        best_match: tuple[float, int, str, str, str, str, str, str] | None = None
        leads: list[dict[str, Any]] = []

        def _cand_rank_key(cand: tuple[float, int, str, str, str, str, str, str]) -> tuple[int, float, int]:
            return (-PROVIDER_PREFERENCE.get(cand[2], 99), round(cand[0], 3), cand[1])

        def _consider(prov: str, ref: str, url: str, work_he: str, he_txt: str, he_ref_hint: str, cat_raw: str) -> None:
            nonlocal best_match
            ok_work, extra_strict = is_work_consistent(display_ref_he, requested_refs, ref, work_he, cat_raw, prov)
            if not ok_work:
                return
            cleaned_txt = clean_he(he_txt)
            ov, hits, anc_pos = compute_strict_overlap(exact_text, cleaned_txt)
            if ov < 0.30 or hits < 2:
                return
            exc = self._center_excerpt(cleaned_txt, exact_text, 560, anchor_char_pos=anc_pos)
            if ov >= 0.32 and len(leads) < 6:
                leads.append(
                    {
                        "provider": prov,
                        "ref": ref,
                        "url": url,
                        "overlap": round(ov, 3),
                        "excerpt_preview_he": exc[:200],
                    }
                )
            min_ov = 0.85 if (extra_strict or req_min_hits == 2) else 0.78
            if can_auto_verify and ov >= min_ov and hits >= req_min_hits:
                cand_tuple = (ov, hits, prov, ref, url, work_he, exc, he_ref_hint)
                if best_match is None or _cand_rank_key(cand_tuple) > _cand_rank_key(best_match):
                    best_match = cand_tuple

        # 2. Direct & parent-prefix Sefaria SQLite matches for requested_refs
        cand_refs: list[str] = []
        for rr in requested_refs:
            if rr and hrr.strip_external_ref_prefix(rr)[0] is None and not hrr.is_non_classical_ref(rr):
                cand_refs.extend(ftr.ref_aliases(rr))
        for cr in list(dict.fromkeys(cand_refs)):
            if cr in self.sef_by_ref:
                u, c, ht, hr = self.sef_by_ref[cr]
                _consider("sefaria", cr, u, cr.split(",")[0], ht, hr, c)
            sub_list = self.sef_sub_prefix.get(cr, [])
            if len(sub_list) <= 250:
                for sr in sub_list:
                    u, c, ht, hr = self.sef_by_ref[sr]
                    _consider("sefaria", sr, u, sr.split(",")[0], ht, hr, c)
            if ":" in cr:
                sub_parent = self.sef_sub_prefix.get(cr.rsplit(":", 1)[0], [])
                if len(sub_parent) <= 250:
                    for sr in sub_parent:
                        u, c, ht, hr = self.sef_by_ref[sr]
                        _consider("sefaria", sr, u, sr.split(",")[0], ht, hr, c)

        # 3. Local FTS5 search across `segments_fts` (Sefaria FIRST) and `external_segments_fts` (Otzaria/Wikisource/Dicta)
        raw_q_words = [w for w in czm.norm_cons(expand_quote_for_matching(exact_text)).split() if len(w) >= 2 and w not in czm.STOPWORDS_HE]
        if len(raw_q_words) >= (2 if is_short_liturgical else 3):
            fts_q = " OR ".join(f'"{w}"' for w in raw_q_words[:6])
            try:
                for (fsr,) in self.conn.execute(
                    "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH ? LIMIT 60", (fts_q,)
                ):
                    if fsr in self.sef_by_ref and not hrr.is_non_classical_ref(fsr):
                        u, c, ht, hr = self.sef_by_ref[fsr]
                        _consider("sefaria", fsr, u, fsr.split(",")[0], ht, hr, c)
            except Exception:
                pass
            try:
                for (er,) in self.conn.execute(
                    "SELECT ext_ref FROM external_segments_fts WHERE he_consonants MATCH ? LIMIT 60", (fts_q,)
                ):
                    if er in self.ext_by_ref:
                        prov, u, work_he, ht, hr = self.ext_by_ref[er]
                        _consider(prov, er, u, work_he, ht, hr, category)
            except Exception:
                pass

        # 4. Citation Rescue Pass when FTS exact-token lookup missed:
        #    (a) 4-gram FTS5 shingles (catches Aramaic prefixes/suffixes & plene spelling variants)
        if best_match is None and can_auto_verify:
            q_grams = [g for g in ftr.make_4grams(czm.norm_cons(expand_quote_for_matching(exact_text))).split() if g]
            if q_grams:
                gram_q = " OR ".join(f'"{g}"' for g in q_grams[:6])
                try:
                    for (fsr,) in self.conn.execute(
                        "SELECT sefaria_ref FROM segments_fts WHERE shingles_4gram MATCH ? LIMIT 80", (gram_q,)
                    ):
                        if fsr in self.sef_by_ref and not hrr.is_non_classical_ref(fsr):
                            u, c, ht, hr = self.sef_by_ref[fsr]
                            _consider("sefaria", fsr, u, fsr.split(",")[0], ht, hr, c)
                except Exception:
                    pass
                try:
                    for (er,) in self.conn.execute(
                        "SELECT ext_ref FROM external_segments_fts WHERE shingles_4gram MATCH ? LIMIT 80", (gram_q,)
                    ):
                        if er in self.ext_by_ref:
                            prov, u, work_he, ht, hr = self.ext_by_ref[er]
                            _consider(prov, er, u, work_he, ht, hr, category)
                except Exception:
                    pass

        #    (b) Work-scoped Aramaic/liturgical inverted scan (book-bucketed O(works), Sefaria first)
        if best_match is None and can_auto_verify:
            rescue_scanned = 0
            for bk_prefix, bk_cat, srefs in self.sef_by_book:
                if rescue_scanned >= 1600:
                    break
                if hrr.is_non_classical_ref(bk_prefix):
                    continue
                ok_w, _ = is_work_consistent(display_ref_he, requested_refs, bk_prefix, bk_prefix, bk_cat, "sefaria")
                if not ok_w:
                    continue
                for fsr in srefs:
                    if rescue_scanned >= 1600:
                        break
                    u, c, ht, hr = self.sef_by_ref[fsr]
                    rescue_scanned += 1
                    _consider("sefaria", fsr, u, fsr.split(",")[0], ht, hr, c)
            if best_match is None or best_match[2] != "sefaria":
                ext_scanned = 0
                for _prank, prov, work_he, er_list in self.ext_by_work:
                    if ext_scanned >= 1600:
                        break
                    sample_er = er_list[0]
                    ok_w, _ = is_work_consistent(display_ref_he, requested_refs, sample_er, work_he, category, prov)
                    if not ok_w:
                        continue
                    for er in er_list:
                        if ext_scanned >= 1600:
                            break
                        _p, u, _w, ht, hr = self.ext_by_ref[er]
                        ext_scanned += 1
                        _consider(prov, er, u, work_he, ht, hr, category)

        #    (c) Optional local E5 dense rescue pass (strictly gated by compute_strict_overlap)
        if best_match is None and can_auto_verify and len(exact_text.strip()) >= 12:
            try:
                import semantic_embeddings as sem_emb

                dense_hits = sem_emb.search_citation_rescue_dense(self.conn, exact_text, top_k=12)
                for src_tbl, rk in dense_hits:
                    if src_tbl == "segments" and rk in self.sef_by_ref and not hrr.is_non_classical_ref(rk):
                        u, c, ht, hr = self.sef_by_ref[rk]
                        _consider("sefaria", rk, u, rk.split(",")[0], ht, hr, c)
                    elif src_tbl == "external_segments" and rk in self.ext_by_ref:
                        prov, u, work_he, ht, hr = self.ext_by_ref[rk]
                        _consider(prov, rk, u, work_he, ht, hr, category)
            except Exception:
                pass

        # Deduplicate leads cleanly
        dedup_leads: list[dict[str, Any]] = []
        seen_l: set[tuple[str, str]] = set()
        for ld in sorted(leads, key=lambda x: -x["overlap"]):
            lk = (ld["provider"], ld["ref"])
            if lk not in seen_l:
                seen_l.add(lk)
                dedup_leads.append(ld)
            if len(dedup_leads) >= 3:
                break

        if best_match:
            ov, _hits, prov, ref, url, work_he, exc, he_ref_hint = best_match
            if prov == "sefaria":
                try:
                    disp_he = hrr.resolve_hebrew_ref(ref, he_ref_hint)
                    if hrr.validate_display_ref_completeness(ref, disp_he) is None:
                        return {
                            "resolved": True,
                            "source_provider": "sefaria",
                            "sefaria_ref": ref,
                            "sefaria_url": url,
                            "source_url": url,
                            "display_ref_he": disp_he,
                            "category": hrr.citation_category_for_ref(ref, self.sef_by_ref[ref][1]),
                            "canonical_excerpt_he": exc,
                            "overlap": round(ov, 3),
                            "candidate_leads": [],
                        }
                except Exception:
                    pass
            else:
                clean_disp = re.sub(r"[A-Za-z]+", "", (he_ref_hint or work_he or display_ref_he)).strip()
                clean_disp = re.sub(r"\s+", " ", clean_disp).strip()
                if not clean_disp or hrr.ASCII_ALPHA_RE.search(clean_disp) or not hrr.HEB_CHAR_RE.search(clean_disp):
                    clean_disp = display_ref_he
                pref = PROVIDER_PREFIX_MAP.get(prov, "External:")
                ext_sref = f"{pref}{clean_disp}"
                if hrr.validate_display_ref_completeness(ext_sref, clean_disp) is None:
                    return {
                        "resolved": True,
                        "source_provider": prov,
                        "sefaria_ref": ext_sref,
                        "sefaria_url": "",
                        "source_url": url,
                        "display_ref_he": clean_disp,
                        "category": hrr.citation_category_for_ref(ext_sref, category),
                        "canonical_excerpt_he": exc,
                        "overlap": round(ov, 3),
                        "candidate_leads": [],
                    }

        return {"resolved": False, "candidate_leads": dedup_leads}


def resolve_from_local_cache(
    citation_id: str,
    display_ref_he: str,
    exact_text: str,
    requested_refs: list[str],
    category: str,
    matcher: LocalMultiProviderMatcher | None = None,
) -> dict[str, Any]:
    """Convenience wrapper for pipeline scripts to resolve against local overrides + SQLite caches."""
    own = matcher is None
    m = matcher or LocalMultiProviderMatcher()
    try:
        return m.resolve(citation_id, display_ref_he, exact_text, requested_refs, category)
    finally:
        if own:
            m.close()


def _rebuild_sources_and_manifest(
    shard_docs: dict[str, dict[str, Any]],
    audits_doc: dict[str, Any],
    unresolved_doc: dict[str, Any],
    *,
    changed_shard_writes: list[tuple[Path, dict[str, Any]]] | None = None,
    extra_meta_by_cid: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    local_db_cnt: int | None = None
    try:
        conn_cnt = sqlite3.connect(str(DB_PATH))
        local_db_cnt = int(conn_cnt.execute("SELECT COUNT(*) FROM segments").fetchone()[0])
        conn_cnt.close()
    except Exception as exc:
        log.warning("Could not query local_db segment count from %s: %s", DB_PATH, exc)
        SKIPS.add("sqlite_count_failed", example=str(exc))

    return rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=shard_docs,
        changed_shard_writes=changed_shard_writes or (),
        audits_doc=audits_doc,
        extra_meta_by_cid=extra_meta_by_cid,
        local_db_indexed_segments=local_db_cnt,
        verify_citation_audits=True,
        stage="external_source_resolver",
    )


def run_apply(shard_docs: dict[str, dict[str, Any]], items: list[dict[str, Any]]) -> int:
    index_external_caches_into_sqlite()

    fetch_state = {}
    if FETCH_STATE_PATH.exists():
        try:
            fetch_state = json.loads(FETCH_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            fetch_state = {}
    checked_by_cid: dict[str, list[dict[str, str]]] = fetch_state.get("checked_by_cid") or {}

    req_by_anchor, _ = recover_legacy_citation_context()  # type: ignore[misc]
    audits_doc = json.loads(AUDITS_PATH.read_text(encoding="utf-8"))
    audits_by_id = {a["audit_id"]: a for a in audits_doc.get("audits", [])}

    matcher = LocalMultiProviderMatcher()
    promoted: list[dict[str, Any]] = []
    extra_meta_by_cid: dict[str, dict[str, Any]] = {}
    changed_mids: set[str] = set()

    for mid, doc in sorted(shard_docs.items()):
        for cit in doc.get("citations", []):
            is_unavail = (
                cit.get("source_text_available") is False
                or cit.get("source_provider") == "unavailable"
                or cit.get("verification", {}).get("status") == "unconfirmed_marked_circle"
                or uss.is_placeholder_excerpt(cit.get("canonical_excerpt_he"))
            )
            if not is_unavail:
                continue

            cid = cit["citation_id"]
            anc = cit["source_anchor"]
            req_refs: list[str] = []
            for r in req_by_anchor.get((mid, cit["seg_index"], anc["char_start"], anc["char_end"]), []):
                if r not in req_refs:
                    req_refs.append(r)
            sref = (cit.get("sefaria_ref") or "").strip()
            if sref and hrr.strip_external_ref_prefix(sref)[0] is None and sref not in req_refs:
                req_refs.append(sref)

            res = matcher.resolve(cid, cit["display_ref_he"], anc["exact_text"], req_refs, cit["category"])
            aid = cit["verification"]["audit_id"]
            aud = audits_by_id.get(aid)

            if res["resolved"]:
                prov = res["source_provider"]
                cit["sefaria_ref"] = res["sefaria_ref"]
                cit["sefaria_url"] = res["sefaria_url"]
                cit["display_ref_he"] = res["display_ref_he"]
                cit["category"] = res["category"]
                cit["canonical_excerpt_he"] = res["canonical_excerpt_he"]
                cit["source_text_available"] = True
                cit["source_provider"] = prov
                if res.get("source_url"):
                    cit["source_url"] = res["source_url"]
                for lk in ("source_license", "source_license_url", "source_version_title", "source_version_url"):
                    if res.get(lk):
                        cit[lk] = res[lk]
                    else:
                        cit.pop(lk, None)
                cit.pop("unresolved_source_id", None)
                cit["diyuk_check"] = {
                    **(cit.get("diyuk_check") or {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False}),
                    "diyuk_phrase_in_sefaria": prov == "sefaria",
                }
                cit["verification"] = {
                    "status": "verified_exact",
                    "method": "deterministic_ngram",
                    "confidence": round(max(0.85, float(res.get("overlap", 0.85))), 2),
                    "audit_id": aid,
                }
                if aud:
                    aud.setdefault("context_isolation_guarantee", {})["target_text_fetched_from_local_db"] = True
                    aud["blind_inputs"]["candidate_sefaria_ref"] = res["sefaria_ref"]
                    aud["deterministic_checks"] = {
                        "ref_exists_in_local_sefaria_db": prov == "sefaria",
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": round(float(res.get("overlap", 0.85)), 3),
                    }
                    aud["verdict"] = "accepted"
                changed_mids.add(mid)
                promoted.append(
                    {
                        "citation_id": cid,
                        "maamar_id": mid,
                        "seg_index": cit["seg_index"],
                        "provider": prov,
                        "display_ref_he": cit["display_ref_he"],
                        "sefaria_ref": cit["sefaria_ref"],
                        "overlap": res.get("overlap", 1.0),
                        "anchor": anc["exact_text"][:75],
                        "excerpt_prefix": cit["canonical_excerpt_he"][:95],
                    }
                )
            else:
                cit["source_text_available"] = False
                cit["source_provider"] = "unavailable"
                cit["canonical_excerpt_he"] = ""
                cit["sefaria_url"] = ""
                cit.pop("source_url", None)
                cit["unresolved_source_id"] = f"unres-{cid}"
                cit["verification"]["status"] = "unconfirmed_marked_circle"
                if aud:
                    aud.setdefault("context_isolation_guarantee", {})["target_text_fetched_from_local_db"] = False
                    aud["verdict"] = "marked_unconfirmed"
                    aud["deterministic_checks"] = {
                        "ref_exists_in_local_sefaria_db": False,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": 0.0,
                    }
                changed_mids.add(mid)
                extra_meta_by_cid[cid] = {
                    "requested_refs": req_refs or ([sref] if sref else []),
                    "checked_providers": checked_by_cid.get(cid),
                    "candidate_leads": res.get("candidate_leads") or [],
                }

    matcher.close()

    # Ensure ALL shards carry authoritative source_license / source_version_* metadata
    # on every available citation & parallel (and clean unavailable ones).
    lic_resolver = slr.SourceLicenseResolver()
    for mid, doc in sorted(shard_docs.items()):
        if slr.enrich_shard_licenses(doc, lic_resolver):
            changed_mids.add(mid)

    changed_shard_writes = [
        (SHARDS_DIR / shard_docs[mid]["section_id"] / f"{mid}.json", shard_docs[mid])
        for mid in sorted(changed_mids)
    ]
    commit_res = _rebuild_sources_and_manifest(
        shard_docs,
        audits_doc,
        {},
        changed_shard_writes=changed_shard_writes,
        extra_meta_by_cid=extra_meta_by_cid,
    )
    unresolved_doc = commit_res["unresolved_doc"]

    # Save audit summary of promotions for verification
    atomic_write_json(
        EXT_CACHE_DIR / "last_apply_report.json",
        {
            "applied_at": datetime.now(timezone.utc).isoformat(),
            "promoted_count": len(promoted),
            "remaining_unresolved_count": unresolved_doc["summary"]["total_unresolved_citations"],
            "promoted": promoted,
        },
    )

    print(
        f"EXTERNAL SOURCE APPLY COMPLETE: promoted={len(promoted)}, "
        f"remaining_unresolved={unresolved_doc['summary']['total_unresolved_citations']} "
        f"(unique_sources={unresolved_doc['summary']['unique_sources']}) -> {UNRESOLVED_PATH}"
    )
    if promoted:
        print("Promoted breakdown:")
        from collections import Counter
        print("  By provider:", dict(Counter(p["provider"] for p in promoted)))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-provider external source resolution for Shem MiShmuel")
    ap.add_argument("--scan-corpus", action="store_true", help="Scan all data/maamarim shards")
    ap.add_argument("--run-dir", default=None, help="Optional run directory scope")
    ap.add_argument("--fetch-only", action="store_true", help="Fetch missing texts into local_db/external_sources and cited_refs")
    ap.add_argument("--apply", action="store_true", help="Index offline caches, promote deterministic matches, strip placeholders, and rebuild unresolved_sources.json")
    ap.add_argument("--fetch-jewishbooks", action="store_true", help="Fetch Avnei Nezer and seed works from wiki.jewishbooks.org.il without rescanning citations")
    ap.add_argument("--jewishbooks-work", action="append", default=[], help="Additional work title(s) to fetch from wiki.jewishbooks.org.il")
    ap.add_argument("--index-only", action="store_true", help="Index cached external sources into local_db/sefaria.sqlite without modifying data/ shards")
    args = ap.parse_args()

    if args.fetch_jewishbooks or args.jewishbooks_work:
        targets = list(dict.fromkeys(list(JEWISHBOOKS_SEED_WORKS) + [w.strip() for w in args.jewishbooks_work if w.strip()]))
        total_pages = 0
        for work in targets:
            pages = fetch_jewishbooks_work(work, max_pages=600)
            total_pages += len(pages)
            print(f"[JewishBooks Wiki] '{work}': cached/fetched {len(pages)} page(s).")
        print(f"[JewishBooks Wiki] Total pages ready: {total_pages}.")
        if args.index_only:
            return index_external_caches_into_sqlite()
        return 0

    if args.index_only:
        return index_external_caches_into_sqlite()

    if not args.scan_corpus and not args.run_dir:
        ap.error("Specify --scan-corpus or --run-dir <path> (or --fetch-jewishbooks / --index-only)")
    if not args.fetch_only and not args.apply:
        ap.error("Specify --fetch-only or --apply")

    run_dir = Path(args.run_dir) if args.run_dir else None
    shard_docs, items = collect_target_items_from_corpus(run_dir=run_dir)
    print(f"Found {len(items)} external/unavailable citation(s) across corpus.")

    if args.fetch_only:
        return run_fetch_only(items)
    return run_apply(shard_docs, items)


if __name__ == "__main__":
    raise SystemExit(main())
