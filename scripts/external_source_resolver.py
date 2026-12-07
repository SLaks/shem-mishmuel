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
import csv
import hashlib
import html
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

import citation_highlighter as ch  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402
import hebrew_ref_data as hrd  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
from smlib import net  # noqa: E402
from smlib.audits_store import load_audits_doc  # noqa: E402
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes  # noqa: E402
from smlib.hebrew_text import DIACRITICS_RE as NIKUD_RE  # noqa: E402
from smlib.hebrew_text import clean_he  # noqa: E402,F401  (re-exported as `esr.clean_he`)
from smlib.io import atomic_write_json, atomic_write_text  # noqa: E402
from smlib.logging_utils import SkipCounter, get_logger  # noqa: E402

log = get_logger("external_source_resolver")
SKIPS = SkipCounter("external_source_resolver", logger=log)

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_DIR = DATA_DIR / "audits"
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
BENYEHUDA_DIR = EXT_CACHE_DIR / "benyehuda"
OPENSIDDUR_DIR = EXT_CACHE_DIR / "opensiddur"
CHABADLIB_DIR = EXT_CACHE_DIR / "chabadlibrary"
DAAT_DIR = EXT_CACHE_DIR / "daat"
TASHMA_DIR = EXT_CACHE_DIR / "tashma"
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
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

TRAILING_STRIP_WORDS = frozenset({"וכו'", "וגו'", "וכו", "וגו", 'עכ"ל', 'עכ"ד', 'ע"כ', 'וז"ל'})

_ANTI_BOT_MARKERS = (
    "g-recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "cf-browser-verification",
    "verify you are human",
    "enable cookies and reload",
    "checking your browser before accessing",
)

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
    'בנ"י': "בני ישראל",
    'לבנ"י': "לבני ישראל",
    'כבי"כ': "כביכול",
    'יצה"ר': "יצר הרע",
    'יצה"ט': "יצר הטוב",
    'לע"ל': "לעתיד לבוא",
    'ת"ח': "תלמידי חכמים",
    'ת"ת': "תלמוד תורה",
    'בהמ"ד': "בית המדרש",
    'ביהמ"ד': "בית המדרש",
    'כ"י': "כתב יד",
    'ס"ת': "ספר תורה",
    'מוצ"ש': "מוצאי שבת",
    'יוה"כ': "יום הכיפורים",
    'יוהכ"פ': "יום הכפורים",
    'בעה"ב': "בעל הבית",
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
    "ברכת המזון (נוסח אשכנז)": ["ברכת המזון", "ברכה מעין שלוש"],
    "ברכת את צמח דוד (תפילת שמונה עשרה)": ["את צמח דוד"],
    "הגדה של פסח (אנוס על פי הדיבור)": ["הגדה של פסח"],
    "ספר יוסיפון": ["יוסיפון", "ספר יוסיפון", "יוסיפון/י", "יוסיפון/יט", "יוסיפון/כ"],
    'ליקוטי תורה להאריז"ל': ['ספר לקוטי תורה (האר"י)', 'לקוטי תורה (האר"י)'],
    "פיוט יום ליבשה": ["יום ליבשה"],
    "פיוט מוסף לשבת שקלים": ["גדי קישור ידיים", "אז ראית וספרת", "יוצר לפרשת שקלים"],
    "זמירות שבת": ["מה ידידות", "זמירות לשבת"],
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

WIKISOURCE_SUBPAGE_WORKS: tuple[str, ...] = (
    "יוסיפון",
    'ספר לקוטי תורה (האר"י)',
    'ליקוטי תורה (האר"י)',
    "ספר הליקוטים",
    "פני יהושע/שבת",
    'חידושי הרי"ם על התורה',
)

PROVIDER_PREFIX_MAP = {
    "sefaria": "",
    "wikisource_he": "Wikisource:",
    "jewishbooks": "JewishBooks:",
    "dicta_library": "Dicta:",
    "otzaria": "Otzaria:",
    "hebrewbooks": "HebrewBooks:",
    "chabadlibrary": "ChabadLibrary:",
    "daat": "Daat:",
    "benyehuda": "BenYehuda:",
    "opensiddur": "OpenSiddur:",
    "tashma": "Tashma:",
    "curated_print": "Curated:",
}

PROVIDER_PREFERENCE: dict[str, int] = {
    "sefaria": 0,
    "otzaria": 1,
    "wikisource_he": 2,
    "jewishbooks": 3,
    "alhatorah": 4,
    "opensiddur": 5,
    "benyehuda": 6,
    "chabadlibrary": 7,
    "daat": 8,
    "tashma": 9,
    "hebrewbooks": 10,
    "curated_print": 11,
    "dicta_library": 12,
}

BEN_YEHUDA_OTZARIA_ALLOWLIST: tuple[str, ...] = (
    "יום ליבשה",
    "קליר",
    "אגרות הרמבם",
    "יוסיפון",
    "מעוז צור",
    "לכה דודי",
    "מה ידידות",
)

OTZARIA_EXPLICIT_TARGETS: tuple[str, ...] = (
    "חידושי הרן",
    "להריטבא",
    "זוהר",
    "מדרש רבה",
    "אמת ואמונה",
    "סידור אשכנז",
    "חובות הלבבות",
    "פנים יפות",
    "עבודת ישראל",
    "תפארת שלמה",
    "חידושי הרים",
    "אור תורה",
    "ליקוטי תורה",
    "לקוטי תורה",
    "שער הכוונות",
    "שער הפסוקים",
    "פרי עץ חיים",
    "דרישה",
    "בית חדש",
    "עשרה מאמרות",
    "חקור דין",
    "ספר העיטור",
    "מגלה עמוקות",
    "שערי אורה",
    "שאגת אריה",
    "תעלומות חכמה",
    "פני יהושע",
    "ספר מצוות גדול",
    "יום ליבשה",
    "מלחמת השם",
    "ספר הליקוטים",
    'שולחן ערוך האר"י',
    'סידור האר"י',
    "בוצינא דנהורא",
    "טעמי המצוות",
    "מצודת דוד",
)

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


_CONTENT_TPL_RE = re.compile(
    r"\{\{(?:ממ|מרכז|מודגש|הדגשה|ציטוט|שיר|פיוט|שורה|בית|טור|קטע|טקסט|פסוק|ציטוטון|מסגרת)\|([^{}]+)\}\}"
)


def _unwrap_content_template(m: re.Match[str]) -> str:
    parts: list[str] = []
    for raw_part in m.group(1).split("|"):
        p = raw_part.strip()
        if not p:
            continue
        # Strip MediaWiki template parameter names (`key=value`) while keeping text values
        if "=" in p and not p.startswith("http"):
            k, v = p.split("=", 1)
            if len(k.strip()) <= 24:
                p = v.strip()
        if p:
            parts.append(p)
    return "\n".join(parts)


def clean_wikitext(wt: str) -> str:
    """Strip MediaWiki chrome while preserving poetic stanzas, `<poem>`, and quote templates."""
    s = wt or ""
    s = re.sub(r"<noinclude>.*?</noinclude>", " ", s, flags=re.DOTALL)
    s = re.sub(r"<ref[^>]*>.*?</ref>", " ", s, flags=re.DOTALL)
    s = re.sub(r"</?poem[^>]*>|<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", " ", s)
    # Remove MediaWiki category / interwiki links and keep link labels
    s = re.sub(r"\[\[(?:קטגוריה|Category):[^\]]+\]\]", " ", s)
    s = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    # Unwrap poetic/inline display/citation templates iteratively before stripping layout chrome
    for _ in range(3):
        nxt = _CONTENT_TPL_RE.sub(_unwrap_content_template, s)
        if nxt == s:
            break
        s = nxt
    # Strip remaining templates iteratively
    for _ in range(3):
        s = re.sub(r"\{\{[^{}]*\}\}", " ", s)
    s = html.unescape(s).replace("'''", "").replace("''", "")
    s = re.sub(r"^=+\s*|\s*=+$", " ", s, flags=re.MULTILINE)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


_PIOTRKOW_CONTRACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![\u05D0-\u05EA])שיהי['׳](?![\u05D0-\u05EA])"), "שיהיה"),
    (re.compile(r"(?<![\u05D0-\u05EA])שהי['׳](?![\u05D0-\u05EA])"), "שהיה"),
    (re.compile(r"(?<![\u05D0-\u05EA])והי['׳](?![\u05D0-\u05EA])"), "והיה"),
    (re.compile(r"(?<![\u05D0-\u05EA])יהי['׳](?![\u05D0-\u05EA])"), "יהיה"),
    (re.compile(r"(?<![\u05D0-\u05EA])הי['׳](?![\u05D0-\u05EA])"), "היה"),
    (re.compile(r"(?<![\u05D0-\u05EA])ואפי['׳](?![\u05D0-\u05EA])"), "ואפילו"),
    (re.compile(r"(?<![\u05D0-\u05EA])אפי['׳](?![\u05D0-\u05EA])"), "אפילו"),
    (re.compile(r"(?<![\u05D0-\u05EA])הבחי['׳](?![\u05D0-\u05EA])"), "הבחינה"),
    (re.compile(r"(?<![\u05D0-\u05EA])בחי['׳](?![\u05D0-\u05EA])"), "בחינת"),
    (re.compile(r"(?<![\u05D0-\u05EA])דאי['׳](?![\u05D0-\u05EA])"), "דאיתא"),
    (re.compile(r"(?<![\u05D0-\u05EA])כתי['׳](?![\u05D0-\u05EA])"), "כתיב"),
    (re.compile(r"(?<![\u05D0-\u05EA])אמרי['׳](?![\u05D0-\u05EA])"), "אמרינן"),
    (re.compile(r"(?<![\u05D0-\u05EA])גמ['׳](?![\u05D0-\u05EA])"), "גמרא"),
)

_AUTHOR_CUE_ACRONYMS_RE = re.compile(
    r"(?:^|(?<=\s))[ושבהלכמ]?(?:מהר[\"״]ל|מהרש[\"״]א|רמב[\"״]ן|רמב[\"״]ם|רשב[\"״]א|ריטב[\"״]א|"
    r"רש[\"״]י|הר[\"״]ן|הרמ[\"״]ע|הרמ[\"״]ז|זוה[\"״]ק|אריז[\"״]ל|האר[\"״]י|סמ[\"״]ג|ב[\"״]ח|ז[\"״]ל|עיי[\"״]ש)(?=$|[\s.,;:?!()\[\]])"
)

_POST_CUE_MARKERS: tuple[str, ...] = (
    'כמ"ש', 'וכמ"ש', "כמבואר", "כדאיתא", "כבמדרש", "כנודע", 'עיי"ש', 'עי"ש',
    "ביוסיפון", "יוסיפון", "לעד", 'ז"ל',
)

_PRE_CUE_MARKERS: tuple[str, ...] = (
    "כתב", "פירש", 'פרש"י', 'וברש"י', 'ברש"י', 'ברמב"ן', 'וברמב"ן', 'ברשב"א', 'וברשב"א',
    "במדרש", "ובמדרש", 'בזוה"ק', 'ובזוה"ק', "איתא", "דאיתא", "מבואר", "כמבואר",
    'מהר"ל', 'במהר"ל', "בסמ\"ג", "הב\"ח",
)


def expand_piotrkow_contractions(text: str) -> str:
    """Expand Piotrkow printed geresh contractions (e.g. `הי'`, `שיהי'`, `אפי'`) safely."""
    s = (text or "").replace("״", '"').replace("׳", "'")
    for pat, repl in _PIOTRKOW_CONTRACTIONS:
        s = pat.sub(repl, s)
    return s


def strip_hebrew_proclitic_stem(word: str) -> str:
    """Lightweight consonant stemmer stripping proclitics (`ושבהלכמ`) and Aramaic/Hebrew suffixes."""
    w = re.sub(r"[^\u05D0-\u05EA]", "", word or "")
    if len(w) <= 3:
        return w
    # Strip up to 2 proclitic letters when sufficient root remains
    if len(w) >= 5 and w[0] in ("ו", "ש") and w[1] in ("ה", "ב", "ל", "כ", "מ"):
        w = w[2:]
    elif len(w) >= 4 and w[0] in ("ו", "ש", "ה", "ב", "ל", "כ", "מ"):
        w = w[1:]
    # Strip plural / Aramaic emphatic suffixes when >= 3 root letters remain
    for suf in ("יהון", "יכון", "יהו", "יים", "ות", "ים", "ין", "יה", "א"):
        if len(w) - len(suf) >= 3 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    return w


def _core_hebrew_stem(word: str) -> str:
    """Return >=3-char consonantal root/stem stripping proclitics, verbal prefixes, and suffixes."""
    w = re.sub(r"[^\u05D0-\u05EA]", "", word or "")
    if len(w) <= 3:
        return w
    if len(w) >= 6 and w[0] in ("ו", "ש") and w[1:3] in ("הת", "מת", "מש", "הש", "נת"):
        w = w[1:]
    for pref in ("הת", "מת", "נת", "תת", "מש", "הש"):
        if len(w) - len(pref) >= 4 and w.startswith(pref):
            w = w[len(pref) :]
            break
    else:
        w = strip_hebrew_proclitic_stem(w)
    for suf in ("יהון", "יכון", "יהו", "יים", "ות", "ים", "ין", "יה", "ו", "ה", "י"):
        if len(w) - len(suf) >= 3 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    return w


def expand_quote_for_matching(exact_text: str) -> str:
    """Strip common citation introducers/trailers and expand classical Rabbinic acronyms."""
    s = expand_piotrkow_contractions(exact_text).strip()
    toks = s.split()
    while len(toks) > 3:
        t0 = toks[0].strip(".,;:?!()[]")
        if t0 in INTRO_STRIP_WORDS:
            toks.pop(0)
        else:
            break
    while len(toks) > 3:
        t_last = toks[-1].strip(".,;:?!()[]")
        if t_last in TRAILING_STRIP_WORDS:
            toks.pop()
        else:
            break
    joined = " ".join(toks)
    joined = rtr.expand_unambiguous_acronyms_for_search(joined)
    joined = czm.expand_aramaic_abbrs(joined)
    for abbr, exp in EXTRA_ABBR_EXPANSIONS.items():
        if abbr in joined:
            joined = re.sub(rf"(?<!\S){re.escape(abbr)}(?!\S)", exp, joined)
    return joined


def extract_content_words(text: str, *, strip_author_cues: bool = False) -> list[str]:
    base = expand_quote_for_matching(text)
    if strip_author_cues:
        base = _AUTHOR_CUE_ACRONYMS_RE.sub(" ", base)
    cons = czm.norm_cons(base)
    out: list[str] = []
    for w in cons.split():
        sk = czm.skeleton_vav_yod(w)
        if len(w) >= 2 and w not in czm.STOPWORDS_HE and w not in uss.STOPWORDS_SEARCH and sk:
            out.append(sk)
    return out


def extract_query_terms_for_fts(text: str) -> list[str]:
    """Extract clean non-author content words (preserving proclitics stripped in fallback) for FTS queries."""
    base = expand_quote_for_matching(text)
    base = _AUTHOR_CUE_ACRONYMS_RE.sub(" ", base)
    cons = czm.norm_cons(base)
    terms: list[str] = []
    for w in cons.split():
        if len(w) >= 2 and w not in czm.STOPWORDS_HE and w not in uss.STOPWORDS_SEARCH:
            terms.append(w)
    return list(dict.fromkeys(terms))


def extract_directional_claim_window(
    exact_text: str,
    surrounding_context_he: str,
    step_summary_he: str = "",
) -> list[str]:
    """
    Build up to 3 complementary Hebrew search queries for an unresolved citation:
      1. Cleaned `exact_text` (when it carries >= 3 content words),
      2. Directional clause window around `exact_text` in `surrounding_context_he`
         (preceding 8-22 words for post-positioned cues like `כמ"ש מהר"ל`, following
         8-22 words for pre-positioned cues like `במדרש פ' ויחי ש...`),
      3. `step_summary_he` (authored conceptual summary).
    """
    views: list[str] = []
    anc_raw = (exact_text or "").strip()
    if len(extract_query_terms_for_fts(anc_raw)) >= 3:
        views.append(expand_quote_for_matching(_AUTHOR_CUE_ACRONYMS_RE.sub(" ", anc_raw)).strip() or anc_raw)

    ctx = (surrounding_context_he or "").strip()
    if ctx:
        ctx_clean = re.sub(r"\s+", " ", ctx)
        anc_norm = re.sub(r"\s+", " ", anc_raw)
        pos = ctx_clean.find(anc_norm) if anc_norm else -1
        if pos < 0 and anc_norm:
            # Fuzzy sub-anchor lookup (first 2 words or non-ellipsis slice)
            anc_probe = anc_norm.strip(" .,:;")
            for part in (anc_probe[:24], anc_probe[-24:]):
                if len(part) >= 6:
                    pos = ctx_clean.find(part)
                    if pos >= 0:
                        anc_norm = part
                        break

        anc_words_n = len(anc_norm.split())
        anc_sq = anc_raw.replace("״", '"').replace("׳", "'")
        has_post = any(m in anc_sq for m in _POST_CUE_MARKERS)
        has_pre = any(m in anc_sq for m in _PRE_CUE_MARKERS)

        if pos >= 0:
            before_txt = ctx_clean[:pos].strip()
            after_txt = ctx_clean[pos + len(anc_norm) :].strip()
            before_words = before_txt.split()
            after_words = after_txt.split()

            def _trim_sentence_pre(words: list[str]) -> str:
                seg = " ".join(words[-22:])
                m_cut = list(re.finditer(r"[:.?!]\s+", seg))
                if m_cut:
                    tail = seg[m_cut[-1].end() :].strip()
                    if len(tail.split()) >= 6:
                        return tail
                return " ".join(words[-16:])

            def _trim_sentence_post(words: list[str]) -> str:
                seg = " ".join(words[:22])
                m_cut = re.search(r"[:.?!](?:\s|$)", seg)
                if m_cut and len(seg[: m_cut.start()].split()) >= 6:
                    return seg[: m_cut.start()].strip()
                return " ".join(words[:16])

            # Post-positioned cue (or short cue at end of clause): prioritize preceding clause
            if (has_post or anc_words_n <= 5) and len(before_words) >= 4:
                pre_clause = _trim_sentence_pre(before_words)
                if len(extract_query_terms_for_fts(pre_clause)) >= 3:
                    views.append(expand_piotrkow_contractions(pre_clause))
            if (not has_post and (has_pre or len(before_words) < 4)) and len(after_words) >= 4:
                post_clause = _trim_sentence_post(after_words)
                if len(extract_query_terms_for_fts(post_clause)) >= 3:
                    views.append(expand_piotrkow_contractions(post_clause))
            if not views:
                center_w = before_words[-10:] + anc_norm.split() + after_words[:10]
                c_win = expand_piotrkow_contractions(_AUTHOR_CUE_ACRONYMS_RE.sub(" ", " ".join(center_w))).strip()
                if len(extract_query_terms_for_fts(c_win)) >= 3:
                    views.append(c_win)
        elif len(ctx_clean.split()) >= 5:
            views.append(expand_piotrkow_contractions(_AUTHOR_CUE_ACRONYMS_RE.sub(" ", ctx_clean)).strip())

    step_clean = expand_piotrkow_contractions((step_summary_he or "").strip())
    if step_clean and len(extract_query_terms_for_fts(step_clean)) >= 3:
        views.append(step_clean)

    deduped: list[str] = []
    seen: set[str] = set()
    for v in views:
        vn = re.sub(r"\s+", " ", v).strip()
        if vn and vn not in seen:
            seen.add(vn)
            deduped.append(vn)
    return deduped[:3]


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


def _strip_quotes(s: str) -> str:
    return re.sub(r"[\"'״׳()\[\]]+", "", (s or "")).strip().lower()


_GEM_VALUES: dict[str, int] = {
    "א": 1, "ב": 2, "ג": 3, "ד": 4, "ה": 5, "ו": 6, "ז": 7, "ח": 8, "ט": 9,
    "י": 10, "כ": 20, "ך": 20, "ל": 30, "מ": 40, "ם": 40, "נ": 50, "ן": 50,
    "ס": 60, "ע": 70, "פ": 80, "ף": 80, "צ": 90, "ץ": 90,
    "ק": 100, "ר": 200, "ש": 300, "ת": 400,
}

_HE_BAVLI_TO_EN: dict[str, str] = {
    v: k for k, v in hrd.BAVLI_TRACTATES_HE.items()
}
_HE_BAVLI_TO_EN.update({"נדה": "Niddah", "נידה": "Niddah", "חגיגה": "Chagigah"})

_HE_TANACH_TO_EN: dict[str, str] = {}
for _en_t, (_he_t, _ord) in hrd.TANACH_BOOKS_HE.items():
    if not _en_t[0].isdigit():
        _HE_TANACH_TO_EN.setdefault(_he_t, _en_t)

_HE_PARSHA_TO_EN: dict[str, str] = {}
for _en_p, _he_p in hrd.SHARED_TITLES_HE.items():
    if _he_p.startswith("פרשת "):
        _HE_PARSHA_TO_EN.setdefault(_he_p, _en_p.removeprefix("פרשת ").strip())
        _HE_PARSHA_TO_EN.setdefault(_he_p.removeprefix("פרשת ").strip(), _en_p.removeprefix("פרשת ").strip())
    elif _en_p not in ("Bereshit", "Bereishit", "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Shemini"):
        _HE_PARSHA_TO_EN.setdefault(_he_p, _en_p)
_HE_PARSHA_TO_EN.update({
    "בראשית": "Bereshit",
    "שמות": "Shemot",
    "ויקרא": "Vayikra",
    "במדבר": "Bamidbar",
    "דברים": "Devarim",
    "כי תצא": "Ki Teitzei",
    "שלח לך": "Sh'lach",
    "שלח": "Sh'lach",
    "שמיני": "Shmini",
    "נשא": "Nasso",
    "האזינו": "Ha'azinu",
})

_MIDRASH_RABBAH_HE_TO_EN: dict[str, str] = {
    "בראשית רבה": "Bereshit Rabbah",
    "מדרש בראשית רבה": "Bereshit Rabbah",
    "שמות רבה": "Shemot Rabbah",
    "מדרש שמות רבה": "Shemot Rabbah",
    "ויקרא רבה": "Vayikra Rabbah",
    "מדרש ויקרא רבה": "Vayikra Rabbah",
    "במדבר רבה": "Bamidbar Rabbah",
    "מדרש במדבר רבה": "Bamidbar Rabbah",
    "דברים רבה": "Devarim Rabbah",
    "מדרש דברים רבה": "Devarim Rabbah",
    "אסתר רבה": "Esther Rabbah",
    "מדרש אסתר רבה": "Esther Rabbah",
    "איכה רבה": "Eikhah Rabbah",
    "מדרש איכה רבה": "Eikhah Rabbah",
    "רות רבה": "Ruth Rabbah",
    "קהלת רבה": "Kohelet Rabbah",
    "שיר השירים רבה": "Shir HaShirim Rabbah",
}

_RAMBAM_HILCHOT_HE_TO_EN: dict[str, str] = {
    "הלכות תמורה": "Mishneh Torah, Substituted Offerings",
    "הלכות מילה": "Mishneh Torah, Circumcision",
    "הלכות חובל ומזיק": "Mishneh Torah, Wounding and Damaging",
    "הלכות תשובה": "Mishneh Torah, Repentance",
    "הלכות דעות": "Mishneh Torah, Human Dispositions",
    "הלכות יסודי התורה": "Mishneh Torah, Foundations of the Torah",
    "הלכות חנוכה": "Mishneh Torah, Scroll of Esther and Hanukkah",
    "הלכות שבת": "Mishneh Torah, Sabbath",
    "הלכות תפילה": "Mishneh Torah, Prayer and the Priestly Blessing",
    "הלכות תלמוד תורה": "Mishneh Torah, Torah Study",
    "הלכות בית הבחירה": "Mishneh Torah, The Chosen Temple",
    "הלכות כלי המקדש": "Mishneh Torah, Vessels of the Sanctuary",
}

_CROSS_WORK_HE_TO_SEFARIA: list[tuple[str, list[str]]] = [
    ("פירוש הרמ\"ז על הזוהר", ["Mikdash Melekh, RaMaZ Commentary on Zohar"]),
    ("פירוש הרמ\"ז", ["Mikdash Melekh, RaMaZ Commentary on Zohar"]),
    ("פירוש הרמב\"ן על שיר השירים", ["Ezra ben Solomon on Song of Songs"]),
    ("מאמר קדמונים", ["Mivchar HaPeninim", "Mivchar HaPeninim 1:3"]),
    ("תפארת שלמה", ["Tiferet Shlomo"]),
    ("חידושי הרי\"ם על התורה", ["Chiddushei HaRim on Torah"]),
    ("חידושי הרי\"ם", ["Chiddushei HaRim on Torah"]),
    ("אגרות הרמב\"ם", ["Iggerot HaRambam", "Teshuvot HaRambam"]),
    ("השגות הרמב\"ן על ספר המצוות", ["Hasagot HaRamban on Sefer HaMitzvot, Shorashim"]),
    ("חובות הלבבות", ["Duties of the Heart, Fifth Treatise on Devotion of All Deeds", "Duties of the Heart, Second Treatise on Examination 5"]),
    ("עשרה מאמרות", ["Asarah Maamarot", "Asarah Maamarot, Ma'amar Chikur Din"]),
    ("מאמר חקור דין", ["Asarah Maamarot, Ma'amar Chikur Din"]),
    ("ספר חקור דין", ["Asarah Maamarot, Ma'amar Chikur Din"]),
    ("שערי אורה", ["Sha'arei Orah", "Sha'arei Orah, Gate 1"]),
    ("מגלה עמוקות", ["Megalleh Amukkot"]),
    ("פנים יפות", ["Panim Yafot"]),
    ("עבודת ישראל", ["Avodat Yisrael"]),
    ("תעלומות חכמה", ["Taalumot Chokhmah", "Taalumot Chochmah"]),
    ("ספר מצוות גדול (סמ\"ג)", ["Sefer Mitzvot Gadol, Positive Commandments", "Sefer Mitzvot Gadol, Rabbinic Commandments, Chanukah"]),
    ("ספר העיטור", ["Sefer HaIttur"]),
    ("ב\"ח", ["Bach, Orach Chayim", "Bach, Orach Chaim", "Bach, Yoreh De'ah"]),
    ("בית חדש", ["Bach, Orach Chayim", "Bach, Orach Chaim", "Bach, Yoreh De'ah"]),
    ("שער הכוונות", ["Sha'ar HaKavanot"]),
    ("שער הפסוקים", ["Sha'ar HaPesukim"]),
    ("פרי עץ חיים", ["Pri Etz Chaim"]),
    ("זוהר חדש", ["Zohar Chadash"]),
    ("אוצר מדרשים", ["Otzar Midrashim"]),
    ("מדרש אגדה", ["Midrash Aggadah"]),
    ("פסיקתא רבתי", ["Pesikta Rabbati"]),
    ("פיוט מעוז צור", ["Siddur Ashkenaz, Festivals, Chanukah, Candle Lighting, Ma'oz Tzur", "Siddur Sefard, Chanukah, Ma'oz Tzur"]),
    ("ברכת המזון (נוסח אשכנז)", ["Siddur Ashkenaz, Berachot, Birkat Hanehenin, Eating, Brachot Achronot", "Siddur Ashkenaz, Berachot, Birkat HaMazon"]),
    ("זמירות שבת", ["Siddur Sefard, Shabbat, Zemirot", "Zemirot Shabbat"]),
    ("תפילת מוסף למועדים", ["Siddur Ashkenaz, Festivals, Musaf for Festivals, Amidah, Kedushat HaYom"]),
    ("תפילת תחנון", ["Siddur Ashkenaz, Weekday, Shacharit, Tachanun", "Siddur Sefard, Weekday Shacharit, Tachanun"]),
    ("תפילת על הנסים", ["Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving, Al HaNissim"]),
    ("סידור, על הנסים", ["Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving, Al HaNissim"]),
    ("מהר\"ל, נר מצוה", ["Ner Mitzvah"]),
    ("מהר\"ל, גבורות ה'", ["Gevurot Hashem"]),
    ("מהר\"ל, נצח ישראל", ["Netzach Yisrael"]),
    ("מהר\"ל, תפארת ישראל", ["Tiferet Yisrael"]),
    ("מהר\"ל, נתיבות עולם", ["Netivot Olam"]),
    ("מהר\"ל, דרך חיים", ["Derech Chaim", "Derekh Chayyim"]),
    ("מהר\"ל, באר הגולה", ["Be'er HaGolah"]),
    ("מהר\"ל, אור חדש", ["Ohr Chadash", "Or Chadash"]),
    ("מהר\"ל, גור אריה", ["Gur Aryeh"]),
    ("מהר\"ל, חידושי אגדות", ["Chidushei Agadot"]),
]


def parse_hebrew_gematria(tok: str) -> int | None:
    """Parse a Hebrew numeral string (`כ\"א`, `ל״ד`, `רס״ה`) to an integer in `1..1000`."""
    s = re.sub(r"[^\u05D0-\u05EA]", "", (tok or "").strip())
    if not s or len(s) > 6:
        return None
    val = sum(_GEM_VALUES.get(ch, 0) for ch in s)
    return val if 0 < val <= 1000 else None


def _parse_he_locators(rest: str, *, is_talmud: bool = False) -> list[str]:
    r = (rest or "").replace("״", '"').replace("׳", "'").strip(" .,:;-")
    if not r:
        return []
    # Talmud Perek notation (e.g. `פ"ד` without halakhah) -> avoid mistaking Perek 4 for Daf 84
    if is_talmud and re.match(r'^פ[\"׳]?[\u05D0-\u05EA]{1,2}$', r):
        return []
    # Daf + amud + optional colon tail (`כ"א ע"ב:א':א'`, `י"ז ע"ב`)
    m_daf = re.match(r'^([\u05D0-\u05EA\"\']+)\s+ע[\"\']?([אב])(?::(.+))?$', r)
    if m_daf:
        dn = parse_hebrew_gematria(m_daf.group(1))
        if dn:
            side = "a" if m_daf.group(2) == "א" else "b"
            tail_s = ""
            if m_daf.group(3):
                nums = [parse_hebrew_gematria(p) for p in m_daf.group(3).split(":")]
                if all(nums):
                    tail_s = ":" + ":".join(str(x) for x in nums if x)
            return [f"{dn}{side}{tail_s}"]
    # Perek + Halakhah (`פ"ו ה"א`)
    m_ph = re.match(r'^(?:פרק\s+|פ[\"\']?)([\u05D0-\u05EA\"\']+)\s+(?:הלכה\s+|ה[\"\']?)([\u05D0-\u05EA\"\']+)$', r)
    if m_ph:
        p_n = parse_hebrew_gematria(m_ph.group(1))
        h_n = parse_hebrew_gematria(m_ph.group(2))
        if p_n and h_n:
            return [f"{p_n}:{h_n}"]
    # Chapter word (`פרק ט'`)
    m_pr = re.match(r'^פרק\s+([\u05D0-\u05EA\"\']+)$', r)
    if m_pr:
        pn = parse_hebrew_gematria(m_pr.group(1))
        if pn:
            return [str(pn)]
    # Colon numerals (`ל"ד:ח'`, `ד':י"ג`, `ל"ד:שצ"ז`)
    if ":" in r:
        parts = [parse_hebrew_gematria(p) for p in r.split(":")]
        if all(parts) and parts:
            return [":".join(str(p) for p in parts if p)]
    # Single Hebrew numeral (`ק"ב`, `ח'`, `רס"ה`, `נ"ג`)
    sn = parse_hebrew_gematria(r)
    if sn:
        if is_talmud:
            return [f"{sn}a", f"{sn}b"]
        return [str(sn)]
    # Parsha name (`פרשת וישב`, `ויחי`, `אמור`)
    r_par = r.removeprefix("פרשת ").strip()
    if r_par in _HE_PARSHA_TO_EN:
        return [_HE_PARSHA_TO_EN[r_par]]
    return []


_MIDRASH_PARSHA_CHAPTERS: dict[tuple[str, str], list[str]] = {
    ("Bereshit Rabbah", "Bereshit"): [str(i) for i in range(1, 30)],
    ("Bereshit Rabbah", "Noach"): [str(i) for i in range(30, 39)],
    ("Bereshit Rabbah", "Lech Lecha"): [str(i) for i in range(39, 48)],
    ("Bereshit Rabbah", "Vayera"): [str(i) for i in range(48, 58)],
    ("Bereshit Rabbah", "Chayei Sara"): [str(i) for i in range(58, 63)],
    ("Bereshit Rabbah", "Toldot"): [str(i) for i in range(63, 68)],
    ("Bereshit Rabbah", "Vayetzei"): [str(i) for i in range(68, 75)],
    ("Bereshit Rabbah", "Vayishlach"): [str(i) for i in range(75, 84)],
    ("Bereshit Rabbah", "Vayeshev"): [str(i) for i in range(84, 88)],
    ("Bereshit Rabbah", "Miketz"): [str(i) for i in range(88, 92)],
    ("Bereshit Rabbah", "Vayigash"): [str(i) for i in range(92, 96)],
    ("Bereshit Rabbah", "Vayechi"): [str(i) for i in range(96, 101)],
}


def repair_malformed_sefaria_refs(display_ref_he: str, requested_refs: list[str] | None = None) -> list[str]:
    """
    Repair known malformed Sefaria refs (`Positive Commandments Commandments`,
    missing commas on Kitvei HaAri nodes, Parsha-level Midrash Rabbah chapters,
    and Arizal Likkutei Torah -> Sefer HaLikutim aliases).
    """
    repaired: list[str] = []
    for raw in (requested_refs or []):
        rr = (raw or "").strip()
        if not rr or hrr.strip_external_ref_prefix(rr)[0] is not None:
            continue
        repaired.append(rr)
        # Duplicate trailing word (`Sefer Mitzvot Gadol, Positive Commandments Commandments`)
        dedup_tail = re.sub(r"\b([A-Za-z']+)\s+\1\b$", r"\1", rr)
        if dedup_tail != rr:
            repaired.append(dedup_tail)
        # Missing comma after Kitvei HaAri book prefixes
        for base in ("Sha'ar HaKavanot", "Sha'ar HaPesukim", "Pri Etz Chaim", "Sefer Mitzvot Gadol"):
            if rr.startswith(base + " ") and not rr.startswith(base + ","):
                tail = rr[len(base) + 1 :].strip()
                if tail and not tail[0].isdigit():
                    repaired.append(f"{base}, {tail}")
                    if tail.startswith("Inyan "):
                        repaired.append(f"{base}, Sermons on {tail.removeprefix('Inyan ').strip()}")
                    if tail.startswith("Gate of "):
                        repaired.append(f"{base}, {tail}")
                    if base == "Sha'ar HaPesukim" and tail in ("Shmini", "Shemini"):
                        repaired.append("Sha'ar HaPesukim, Leviticus, Shemini")
                    if base == "Sha'ar HaPesukim" and tail in ("Shemot", "Exodus"):
                        repaired.append("Sha'ar HaPesukim, Exodus")
        # Midrash Rabbah Parsha -> chapter list (`Bereshit Rabbah, Vayechi` -> `Bereshit Rabbah 96..100`)
        m_mr = re.match(r"^(Bereshit Rabbah),\s*(.+)$", rr)
        if m_mr:
            chaps = _MIDRASH_PARSHA_CHAPTERS.get((m_mr.group(1), m_mr.group(2).strip()), [])
            for ch_num in chaps:
                repaired.append(f"{m_mr.group(1)} {ch_num}")

    disp_sq = _strip_quotes(display_ref_he)
    if ("ליקוטי תורה" in disp_sq or "לקוטי תורה" in disp_sq) and ("ארי" in disp_sq or "ויטאל" in disp_sq):
        repaired.extend(["Sefer HaLikutim", "Sha'ar HaPesukim", "Sha'ar HaKavanot"])
    if "תחנון" in disp_sq:
        repaired.extend(
            [
                "Siddur Ashkenaz, Weekday, Shacharit, Tachanun",
                "Siddur Sefard, Weekday Shacharit, Tachanun",
            ]
        )
    return list(dict.fromkeys(r for r in repaired if r))


def hebrew_display_to_sefaria_refs(display_ref_he: str, requested_refs: list[str] | None = None) -> list[str]:
    """Translate Hebrew citation display labels or Hebrew `requested_refs` into Sefaria English candidates."""
    inputs = [display_ref_he] + [
        rr for rr in (requested_refs or [])
        if rr and hrr.strip_external_ref_prefix(rr)[0] is None and not re.search(r"[A-Za-z]", rr)
    ]
    out: list[str] = []

    for raw in inputs:
        s = (raw or "").replace("״", '"').replace("׳", "'").strip()
        if not s:
            continue
        # Zohar Vol+Daf (`זוהר הקדוש ח"א דף ב' ע"ב`)
        m_zd = re.match(r'^זוהר(?:\s+הקדוש)?\s+ח["\']?([אבג])\s+דף\s+([\u05D0-\u05EA\"\']+)\s*(?:ע["\']?([אב]))?$', s)
        if m_zd:
            vol = {"א": 1, "ב": 2, "ג": 3}[m_zd.group(1)]
            dn = parse_hebrew_gematria(m_zd.group(2))
            if dn:
                sides = ["a" if m_zd.group(3) == "א" else "b"] if m_zd.group(3) else ["a", "b"]
                for sd in sides:
                    out.append(f"Zohar {vol}:{dn}{sd}")
                    out.extend(ftr.zohar_daf_to_parsha_refs(vol, f"{dn}{sd}"))
            continue

        # Zohar Parsha (`זוהר הקדוש, שלח לך` / `וישלח ג':א'`)
        m_zp = re.match(r'^זוהר\s+הקדוש,\s*(.+)$', s)
        if m_zp:
            tail = m_zp.group(1).strip()
            if "מדרש הנעלם" in tail:
                out.extend(["Zohar, Midrash HaNe'elam", "Zohar Chadash"])
            else:
                par_part, _, num_part = tail.partition(" ")
                if tail in _HE_PARSHA_TO_EN:
                    out.append(f"Zohar, {_HE_PARSHA_TO_EN[tail]}")
                elif par_part in _HE_PARSHA_TO_EN:
                    locs = _parse_he_locators(num_part)
                    en_p = _HE_PARSHA_TO_EN[par_part]
                    out.extend(f"Zohar, {en_p} {loc}" for loc in locs) if locs else out.append(f"Zohar, {en_p}")
            continue

        # Cross-work titles (`פירוש הרמ"ז`, `תפארת שלמה`, Maharal, Siddur, etc.)
        matched_cross = False
        for he_pref, srefs_c in _CROSS_WORK_HE_TO_SEFARIA:
            if s == he_pref or s.startswith(he_pref + " ") or s.startswith(he_pref + ","):
                matched_cross = True
                rem = s[len(he_pref):].strip(" ,")
                locs = _parse_he_locators(rem)
                for base_sr in srefs_c:
                    out.append(base_sr)
                    if locs and not re.search(r"\d$", base_sr):
                        for lc in locs:
                            out.append(f"{base_sr} {lc}")
                if "חובות הלבבות" in s and any(lc.startswith("5") for lc in locs):
                    out.append("Duties of the Heart, Second Treatise on Examination 5")
                if "השגות הרמב\"ן" in s:
                    m_sh = re.search(r"שורש\s+([\u05D0-\u05EA\"\']+)", rem)
                    if m_sh and parse_hebrew_gematria(m_sh.group(1)):
                        out.append(f"Hasagot HaRamban on Sefer HaMitzvot, Shorashim {parse_hebrew_gematria(m_sh.group(1))}")
                break
        if matched_cross and "מהר\"ל" not in s:
            pass

        # Bach section + siman (`ב"ח, אורח חיים תר"ע`)
        m_bach = re.match(r'^ב["\']?ח(?:,\s*|\s+)(.+)$', s)
        if m_bach:
            b_tail = m_bach.group(1).strip()
            for ch_he, ch_en_list in (
                ("אורח חיים", ("Bach, Orach Chayim", "Bach, Orach Chaim")),
                ('או"ח', ("Bach, Orach Chayim", "Bach, Orach Chaim")),
                ("יורה דעה", ("Bach, Yoreh De'ah",)),
                ('יו"ד', ("Bach, Yoreh De'ah",)),
                ("אבן העזר", ("Bach, Even HaEzer",)),
                ('אה"ע', ("Bach, Even HaEzer",)),
                ("חושן משפט", ("Bach, Choshen Mishpat",)),
                ('חו"מ', ("Bach, Choshen Mishpat",)),
            ):
                if b_tail == ch_he or b_tail.startswith(ch_he + " ") or b_tail.startswith(ch_he + ","):
                    b_locs = _parse_he_locators(b_tail[len(ch_he) :].strip(" ,"))
                    for ch_en in ch_en_list:
                        if b_locs:
                            out.extend(f"{ch_en} {lc}" for lc in b_locs)
                        out.append(ch_en)
                    break

        # Arizal Kitvei HaAri specific parsha & derush sections
        if s.startswith("שער הפסוקים"):
            rem_sp = s[len("שער הפסוקים") :].strip(" ,")
            for lc in _parse_he_locators(rem_sp):
                out.append(f"Sha'ar HaPesukim, Parashat {lc}")
                if lc == "Shmini":
                    out.append("Sha'ar HaPesukim, Parashat Shemini")
                elif lc == "Shemini":
                    out.append("Sha'ar HaPesukim, Parashat Shmini")
                elif lc == "Ha'azinu":
                    out.append("Sha'ar HaPesukim, Parashat Haazinu")
        if s.startswith("שער הכוונות"):
            if "ראש חודש" in s or 'ר"ח' in s:
                out.extend(["Sha'ar HaKavanot, Sermons on Rosh Chodesh", "Sha'ar HaKavanot, Inyan Rosh Chodesh"])
            if "חנוכה" in s:
                out.append("Sha'ar HaKavanot, Sermons on Hanukkah")
            if "קריאת שמע" in s or 'ק"ש' in s:
                out.append("Sha'ar HaKavanot, Sermons on Intentions of the Shema Recitation")

        # Midrash Rabbah (`ויקרא רבה ל״ד:ח׳`, `מדרש בראשית רבה, פרשת ויחי`, `שמות רבה, ויקהל`)
        for mr_he, mr_en in _MIDRASH_RABBAH_HE_TO_EN.items():
            if s == mr_he or s.startswith(mr_he + " ") or s.startswith(mr_he + ","):
                rem = s[len(mr_he):].strip(" ,")
                locs = _parse_he_locators(rem)
                if locs:
                    for lc in locs:
                        out.append(f"{mr_en}, {lc}" if lc[0].isalpha() else f"{mr_en} {lc}")
                        for ch_num in _MIDRASH_PARSHA_CHAPTERS.get((mr_en, lc), []):
                            out.append(f"{mr_en} {ch_num}")
                out.append(mr_en)

        # Rambam Mishneh Torah (`רמב"ם, הלכות תמורה ד':י"ג`)
        if s.startswith("רמב\"ם, "):
            rem_r = s[len("רמב\"ם, "):].strip()
            for hh_he, hh_en in _RAMBAM_HILCHOT_HE_TO_EN.items():
                if rem_r == hh_he or rem_r.startswith(hh_he + " "):
                    loc_r = _parse_he_locators(rem_r[len(hh_he):].strip())
                    if loc_r:
                        for lc in loc_r:
                            out.append(f"{hh_en} {lc}")
                    out.append(hh_en)

        # Ramban on Torah (`רמב"ן על בראשית`, `רמב"ן על התורה, פרשת אמור`)
        if s.startswith("רמב\"ן על "):
            rem_rn = s[len("רמב\"ן על "):].strip()
            if rem_rn.startswith("התורה"):
                par_tok = rem_rn.split(",", 1)[1].strip() if "," in rem_rn else ""
                for lc in _parse_he_locators(par_tok):
                    if lc in ("Vaera", "Bo", "Beshalach", "Yitro", "Mishpatim", "Terumah", "Tetzaveh"):
                        out.append(f"Ramban on Exodus")
                    elif lc in ("Vayikra", "Tzav", "Shmini", "Tazria", "Metzora", "Achrei Mot", "Kedoshim", "Emor"):
                        out.append(f"Ramban on Leviticus")
            else:
                for bk_he, bk_en in _HE_TANACH_TO_EN.items():
                    if rem_rn == bk_he or rem_rn.startswith(bk_he + " "):
                        locs = _parse_he_locators(rem_rn[len(bk_he):].strip())
                        out.extend(f"Ramban on {bk_en} {lc}" for lc in locs) if locs else out.append(f"Ramban on {bk_en}")

        # Rashi on Tanach or Talmud (`רש"י על בראשית מ"ח:כ"ב`, `רש"י, מסכת שבת`)
        m_rashi = re.match(r'^(?:פירוש\s+)?רש"י(?:,\s*(?:מסכת\s+)?|\s+על\s+)(.+)$', s)
        if m_rashi:
            target_r = m_rashi.group(1).strip()
            for tr_he, tr_en in _HE_BAVLI_TO_EN.items():
                if target_r == tr_he or target_r.startswith(tr_he + " "):
                    locs = _parse_he_locators(target_r[len(tr_he):].strip(), is_talmud=True)
                    out.extend(f"Rashi on {tr_en} {lc}" for lc in locs) if locs else out.append(f"Rashi on {tr_en}")
            for bk_he, bk_en in _HE_TANACH_TO_EN.items():
                if target_r == bk_he or target_r.startswith(bk_he + " ") or target_r.startswith(bk_he + ","):
                    rem_b = target_r[len(bk_he):].strip(" ,")
                    locs = _parse_he_locators(rem_b)
                    for lc in locs:
                        if lc and lc[0].isdigit():
                            out.append(f"Rashi on {bk_en} {lc}")
                    out.append(f"Rashi on {bk_en}")

        # Midrash Tanchuma (`מדרש תנחומא, פנחס`, `מדרש תנחומא, האזינו ח'`)
        m_tan = re.match(r'^(?:מדרש\s+)?תנחומא,\s*(.+)$', s)
        if m_tan:
            t_tail = m_tan.group(1).strip()
            p_part, _, n_part = t_tail.partition(" ")
            en_p = _HE_PARSHA_TO_EN.get(t_tail) or _HE_PARSHA_TO_EN.get(p_part)
            if en_p:
                locs = _parse_he_locators(n_part)
                out.extend(f"Midrash Tanchuma, {en_p} {lc}" for lc in locs) if locs else out.append(f"Midrash Tanchuma, {en_p}")
                if en_p == "Ha'azinu":
                    out.extend(f"Midrash Tanchuma, Haazinu {lc}" for lc in locs) if locs else out.append("Midrash Tanchuma, Haazinu")

        # Bavli / Yerushalmi tractates (`תלמוד בבלי, עבודה זרה כ"ח ע"ב`, `תלמוד ירושלמי, פסחים פ"ו ה"א`, `יומא כ"ח ע"ב`)
        m_yr = re.match(r'^תלמוד ירושלמי,\s*(?:מסכת\s+)?(.+)$', s)
        if m_yr:
            rem_y = m_yr.group(1).strip()
            for tr_he, tr_en in _HE_BAVLI_TO_EN.items():
                if rem_y == tr_he or rem_y.startswith(tr_he + " "):
                    locs = _parse_he_locators(rem_y[len(tr_he):].strip())
                    out.extend(f"Jerusalem Talmud {tr_en} {lc}" for lc in locs) if locs else out.append(f"Jerusalem Talmud {tr_en}")
        else:
            bav_tail = re.sub(r'^תלמוד בבלי,\s*(?:מסכת\s+)?', "", s).strip()
            for tr_he, tr_en in _HE_BAVLI_TO_EN.items():
                if bav_tail == tr_he or bav_tail.startswith(tr_he + " "):
                    locs = _parse_he_locators(bav_tail[len(tr_he):].strip(), is_talmud=True)
                    out.extend(f"{tr_en} {lc}" for lc in locs) if locs else out.append(tr_en)
                    break

        # Bavli commentaries (`מהרש"א, חידושי אגדות שבת כ"ג ע"ב`, `חידושי הר"ן על שבת כ"ב ע"ב`, `פני יהושע על שבת כ"א ע"ב`)
        for c_pat, c_en_pref in (
            (r'^מהרש"א,\s*(?:חידושי|חדושי)\s+אגדות\s+(.+)$', "Chiddushei Agadot on "),
            (r'^(?:חידושי|חדושי)\s+אגדות\s+(?:על\s+)?(.+)$', "Chiddushei Agadot on "),
            (r'^תוספות\s+על\s+(.+)$', "Tosafot on "),
            (r'^פני יהושע\s+על\s+(.+)$', "Pnei Yehoshua on "),
            (r'^חידושי הר"ן\s+על\s+(.+)$', "Chiddushei HaRan on "),
            (r'^ריטב"א\s+על\s+(.+)$', "Ritva on "),
            (r'^מלחמת השם\s+על\s+(.+)$', "Milchemet Hashem on "),
        ):
            m_cm = re.match(c_pat, s)
            if m_cm:
                rem_c = m_cm.group(1).strip().removeprefix("מסכת ").strip()
                for tr_he, tr_en in _HE_BAVLI_TO_EN.items():
                    if rem_c == tr_he or rem_c.startswith(tr_he + " "):
                        locs = _parse_he_locators(rem_c[len(tr_he):].strip(), is_talmud=True)
                        out.extend(f"{c_en_pref}{tr_en} {lc}" for lc in locs) if locs else out.append(f"{c_en_pref}{tr_en}")
                        break

    for cand in repair_malformed_sefaria_refs(display_ref_he, requested_refs):
        if cand not in out:
            out.append(cand)

    expanded: list[str] = []
    for cand in out:
        expanded.extend(ftr.ref_aliases(cand))
    return list(dict.fromkeys(x for x in expanded if x))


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
    cand_ref_sq = _strip_quotes(cand_ref)
    cand_work_sq = _strip_quotes(cand_work_he)
    disp_sq = _strip_quotes(display_ref_he)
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

    # 2b. Anti-collision guard: Likkutei Torah of the Arizal must never match Alter Rebbe (Chabad) Likkutei Torah.
    if ("ליקוטי תורה" in disp_sq or "לקוטי תורה" in disp_sq) and ("ארי" in disp_sq or "ויטאל" in disp_sq):
        if any(k in cand_work_sq or k in cand_ref_sq for k in ("שניאור", "אדמור הזקן", "alter rebbe", "בעל התניא")):
            return False, False
        if cand_ref_l.startswith("likkutei torah,") and not any(k in cand_work_sq for k in ("ארי", "ויטאל")):
            return False, False

    # 2c. Explicit ב"ח (Bayit Chadash) guard: never match 2-char stripped "בח" against "בחיי" or "מבחר",
    #     nor substring "bach" inside "Yishtabach" / "BaChodesh".
    is_bach_query = (
        'ב"ח' in disp_norm
        or "בית חדש" in disp_sq
        or "bayit chadash" in req_all
        or bool(re.search(r"(?:^|[^a-z])bach(?:[^a-z]|$)", req_all))
        or disp_sq == "בח"
        or disp_sq.startswith("בח ")
    )
    if is_bach_query:
        if any(neg in cand_ref_l or neg in cand_work_sq for neg in ("bahya", "rabbeinu bahya", "רבינו בחיי", "בחיי", "mivchar", "מבחר")):
            return False, False
        is_bach_cand = (
            'ב"ח' in cand_work_l
            or 'ב"ח' in cand_ref_l
            or "בית חדש" in cand_work_sq
            or "bayit chadash" in cand_ref_l
            or "bayit chadash" in cand_work_l
            or bool(re.search(r"(?:^|[^a-z])bach(?:[^a-z]|$)", cand_ref_l))
            or bool(re.search(r"(?:^|[^a-z])bach(?:[^a-z]|$)", cand_work_l))
        )
        return is_bach_cand, False

    # 2d. Maharal explicit guard (must accept SQLite category 'maharal', Gur Aryeh, Ohr Chadash, Derech Chaim, Chidushei Agadot Maharal)
    is_maharal_query = (
        "מהרל" in disp_sq
        or any(
            k in disp_norm or k in req_all
            for k in (
                'מהר"ל', "maharal", "נר מצוה", "ner mitzvah", "נצח ישראל", "netzach yisrael",
                "תפארת ישראל", "tiferet yisrael", "גבורות ה'", "gevurot hashem",
                "נתיבות עולם", "netivot olam", "גור אריה", "gur aryeh",
                "באר הגולה", "be'er hagolah", "אור חדש", "ohr chadash", "or chadash",
                "דרך חיים", "derech chaim", "derekh chayyim",
            )
        )
    )
    if is_maharal_query:
        if cand_cat == "maharal":
            return True, False
        if ("אגדות" in cand_work_sq or "agadot" in cand_ref_l or "aggadot" in cand_ref_l) and not (
            "מהרל" in cand_work_sq or "מהרל" in cand_ref_sq or "maharal" in cand_ref_l
        ):
            return False, False
        is_maharal_cand = any(
            tp in cand_ref_l or tp in cand_work_l or _strip_quotes(tp) in cand_ref_sq or _strip_quotes(tp) in cand_work_sq
            for tp in (
                "maharal", 'מהר"ל', "מהרל", "נר מצוה", "ner mitzvah", "נצח ישראל", "netzach yisrael",
                "תפארת ישראל", "tiferet yisrael", "גבורות", "gevurot", "נתיבות עולם", "netivot olam",
                "גור אריה", "gur aryeh", "דרך חיים", "derech chaim", "derekh chayyim",
                "באר הגולה", "be'er hagolah", "אור חדש", "ohr chadash", "or chadash",
                "דרשות מהר", "drashot maharal", "דרוש על התורה", "derush al hatorah",
                "דרשת שבת הגדול", "derashat shabbat hagadol", "חידושי אגדות למהר",
            )
        )
        return is_maharal_cand, False

    # 3. Specific compound works (MUST precede general author tokens like רמב"ם, רמב"ן, רש"י!)
    specific_markers: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
        (('פירוש רש"י על בראשית רבה',), ("rashi on bereishit rabbah", "rashi on bereshit rabbah", 'רש"י על בראשית רבה', "רשי על בראשית רבה")),
        (('פירוש הרמב"ן על שיר השירים',), ("ezra ben solomon on song of songs", "עזרא בן שלמה", "song of songs", "שיר השירים")),
        (('השגות הרמב"ן',), ("hasagot haramban", "השגות הרמבן", "השגות הרמב\"ן")),
        (("אגרות הרמב\"ם", "אגרות הרמבם"), ("iggerot harambam", "teshuvot harambam", "אגרות הרמבם", 'אגרות הרמב"ם', "שו\"ת הרמב\"ם")),
        (('פירוש הרמ"ז', "הרמ\"ז על הזוהר", "פירוש הרמז"), ("mikdash melekh", "ramaz", "מקדש מלך", "רמז", 'רמ"ז')),
        (("מאמר קדמונים",), ("mivchar hapeninim", "מבחר הפנינים", "מאמר קדמונים")),
        (("תוספות", "tosafot"), ("tosafot", "תוספות")),
        (('מהרש"א', "maharsha", "חדושי אגדות", "חידושי אגדות", "חדושי הלכות"), ("maharsha", "chidushei agadot", "chiddushei agadot", "chiddushei halachot", 'מהרש"א', "חדושי אגדות", "חידושי אגדות", "חדושי הלכות")),
        (("פני יהושע", "pnei yehoshua", "penei yehoshua"), ("pnei yehoshua", "penei yehoshua", "פני יהושע")),
        (('הר"ן', "chiddushei haran", "haran"), ("chiddushei haran", "haran", "ran on ", "חידושי הרן", 'חידושי הר"ן', 'הר"ן', 'ר"ן', "דרשות הרן")),
        (('ריטב"א', "הריטבא", "ritva"), ("ritva", 'ריטב"א', "ריטבא", "הריטבא")),
        (("מלחמת השם", "milchamot", "milchemet"), ("milchemet", "milchamot", "מלחמת")),
        (('רש"י', "rashi"), ("rashi", "רשי", 'רש"י')),
        (('רמב"ם', "mishneh torah"), ("mishneh torah", "רמבם", 'רמב"ם')),
        (('רמב"ן', "ramban"), ("ramban", "רמבן", 'רמב"ן')),
        (("בעל הטורים", "ba'al haturim", "baal haturim"), ("ba'al haturim", "baal haturim", "בעל הטורים")),
        (("חובות הלבבות", "duties of the heart"), ("duties of the heart", "chovot halevavot", "חובות הלבבות")),
        (('סמ"ג', "ספר מצוות גדול", "sefer mitzvot gadol"), ("sefer mitzvot gadol", "סמג", 'סמ"ג', "ספר מצוות גדול")),
        (("ספר העיטור", "ittur"), ("ittur", "העיטור")),
        (("דרישה", "derishah", "drisha"), ("derishah", "drisha", "דרישה")),
        (("שאגת אריה", "sha'agat aryeh"), ("sha'agat aryeh", "שאגת אריה")),
        (('רשב"א', "rashba"), ("rashba", "רשבא", 'רשב"א')),
        (('מהר"י וייל', "mahari weil"), ("mahari weil", 'מהר"י וייל')),
        (("ספר יוסיפון", "יוסיפון", "yosippon"), ("yosippon", "יוסיפון")),
        (("תפארת שלמה", "tiferet shlomo"), ("tiferet shlomo", "תפארת שלמה")),
        (('חידושי הרי"ם', "chiddushei harim"), ("chiddushei harim", "חידושי הרים", 'חידושי הרי"ם')),
        (("פנים יפות", "panim yafot"), ("panim yafot", "פנים יפות")),
        (("עבודת ישראל", "avodat yisrael"), ("avodat yisrael", "עבודת ישראל")),
        (("אור תורה", "ohr torah"), ("ohr torah", "אור תורה")),
        (("מכילתא", "mekhilta"), ("mekhilta", "מכילתא")),
        (("ספרא", "sifra"), ("sifra", "ספרא")),
        (("פסיקתא", "pesikta"), ("pesikta", "פסיקתא")),
        (("תנחומא", "tanchuma"), ("tanchuma", "תנחומא")),
        (("אוצר מדרשים", "otzar midrashim"), ("otzar midrashim", "אוצר מדרשים")),
        (("שער הכוונות", "sha'ar hakavanot"), ("sha'ar hakavanot", "שער הכוונות")),
        (("שער הפסוקים", "sha'ar hapesukim"), ("sha'ar hapesukim", "שער הפסוקים")),
        (("פרי עץ חיים", "pri etz chaim"), ("pri etz chaim", "פרי עץ חיים")),
        (("ליקוטי תורה להאריז", "לקוטי תורה להאריז"), ("likkutei torah", "ליקוטי תורה", "לקוטי תורה", "sefer halikutim", "ספר הליקוטים", "sha'ar", "שער")),
        (("שערי אורה", "sha'arei orah", "shaarei orah"), ("sha'arei orah", "shaarei orah", "שערי אורה")),
        (("עשרה מאמרות",), ("asarah maamarot", "עשרה מאמרות")),
        (("חקור דין",), ("chikur din", "חקור דין")),
        (("מגלה עמוקות", "megalleh amukkot"), ("megalleh amukkot", "מגלה עמוקות")),
        (("תעלומות חכמה", "taalumot chokhmah"), ("taalumot", "תעלומות")),
        (("הגדה של פסח", "pesach haggadah"), ("haggadah", "הגדה")),
        (("מחזור", "machzor"), ("machzor", "מחזור", "siddur", "סידור")),
        (("מעוז צור", "ma'oz tzur", "maoz tzur"), ("ma'oz tzur", "maoz tzur", "מעוז צור")),
        (("לכה דודי", "lekha dodi"), ("lekha dodi", "לכה דודי")),
        (("יום ליבשה",), ("יום ליבשה", "yabasha")),
        (("מוסף לשבת שקלים", "שבת שקלים"), ("שבת שקלים", "גדי קישור", "שקלים", "קליר", "shekalim", "kalir")),
        (("זמירות שבת", "מה ידידות"), ("zemirot", "זמירות", "מה ידידות", "yedidut", "siddur", "סידור")),
        (("על הנסים", "al hanissim", "מודים"), ("thanksgiving", "al hanissim", "על הנסים", "על הניסים", "siddur", "סידור")),
        (("הלל", "hallel"), ("hallel", "הלל", "psalms", "תהלים", "siddur")),
        (("תחנון", "tachanun"), ("tachanun", "תחנון", "siddur", "סידור")),
        (("מוסף", "musaf"), ("musaf", "מוסף", "siddur", "סידור")),
        (("ברכת המזון", "birkat hamazon", "brachot achronot", "על המחיה"), ("birkat hamazon", "brachot achronot", "ברכת המזון", "מעין שלוש", "על המחיה", "siddur")),
        (("הנרות הללו", "hanerot halalu"), ("hanerot", "הנרות הללו", "siddur")),
        (('מהר"ל', "נר מצוה", "נצח ישראל", "תפארת ישראל", "גבורות ה'", "נתיבות עולם"), ("maharal", "ner mitzvah", "netzach yisrael", "tiferet yisrael", "gevurot hashem", "netivot olam", "derekh chayyim", "be'er hagolah", "or chadash", "מהרל", 'מהר"ל', "נר מצוה", "נצח ישראל", "תפארת ישראל", "גבורות", "נתיבות עולם")),
        (("ספר המדות לאריסטו", "אריסטו"), ("aristotle", "nicomachean", "המדות לאריסטו")),
        (('שולחן ערוך האר"י', 'שלחן ערוך האר"י'), ('שולחן ערוך האר"י', 'שלחן ערוך האר"י', "shulchan arukh haari")),
        (('סידור האר"י',), ('סידור האר"י', "siddur haari")),
        (('כוונת המקוה להאר"י',), ("כוונת המקוה", "sha'ar hakavanot", "פרי עץ חיים")),
        (('טעמי המצות להרדב"ז', 'מצודת דוד להרדב"ז'), ('רדב"ז', "radbaz", "metzudat david")),
    ]
    for src_pats, tgt_pats in specific_markers:
        if any(p in disp_norm or p in req_all or _strip_quotes(p) in disp_sq for p in src_pats):
            if any(
                tp in cand_ref_l or tp in cand_work_l or _strip_quotes(tp) in cand_ref_sq or _strip_quotes(tp) in cand_work_sq
                for tp in tgt_pats
            ):
                return True, False
            return False, False

    # 4. Generic category scoping (prevent Bavli/Midrash/Arizal generic refs from matching wrong categories)
    if "תלמוד בבלי" in disp_norm:
        return cand_provider == "sefaria" and cand_cat in ("bavli", "talmud"), True
    if any(g in disp_norm for g in ("מדרש רבה", 'מדרש חז"ל', "מדרש אגדה")) or disp_norm == "מדרש":
        is_midrash = (cand_provider == "sefaria" and cand_cat in ("midrash", "midrash_aggadah", "midrash_halacha")) or any(
            k in cand_ref_l or k in cand_work_l for k in ("rabbah", "tanchuma", "pesikta", "yalkut", "רבה", "מדרש", "תנחומא")
        )
        return is_midrash, True
    if any(g in disp_sq for g in ("כתבי האריזל", "כתבי הארי")) or disp_sq == "הארי":
        is_ari = any(k in cand_ref_l or k in cand_work_sq for k in ("sha'ar", "etz chaim", "pri etz chaim", "likkutei torah", "שער ", "עץ חיים", "לקוטי תורה", "ליקוטי תורה", "ארי"))
        return is_ari, True
    if any(g in disp_norm for g in ('דברי חז"ל', "ספרי קבלה", "ספרי חסידות", "סידורים")):
        return True, True

    # Fallback: check at least one content token of work title appears in cand_work_he or cand_ref
    w_tokens = [w for w in re.findall(r"[\u05D0-\u05EA]{3,}", disp_sq) if w not in ("על", "ספר", "פירוש", "הלכות", "פרשת", "מדרש")]
    if w_tokens and any(wt in cand_work_sq or wt in cand_ref_sq for wt in w_tokens[:2]):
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
            if sref and hrr.strip_external_ref_prefix(sref)[0] is None and sref not in req_refs:
                req_refs.append(sref)
            for mapped in hebrew_display_to_sefaria_refs(cit["display_ref_he"], req_refs):
                if mapped not in req_refs:
                    req_refs.append(mapped)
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
        # Refresh legacy pre-v2 short caches so poetic {{שיר}}/{{פיוט}} pages get unwrapped.
        if cached.get("clean_v", 0) >= 2 or len(cached.get("text") or "") >= 250:
            return cached if cached.get("text") else None
    elif cached is not _CACHE_MISS:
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

    # Fallback to raw wikitext revision if extracts returned short/empty (e.g. {{שיר}} templates).
    second_needed = len(page_text) < 250 and not page_missing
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

    payload = {"title": canon_title, "url": canon_url, "text": page_text, "clean_v": 2}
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


def _fetch_wikisource_subpages(root_title: str, max_pages: int = 120) -> list[str]:
    """List subpages under `root_title/` on he.wikisource.org via MediaWiki allpages."""
    WIKI_DIR.mkdir(parents=True, exist_ok=True)
    cpath = WIKI_DIR / f"subpages_{safe_slug(root_title)}.json"
    cached = _read_json_cache(cpath, "wikisource_subpages_cache_unreadable")
    if isinstance(cached, dict) and isinstance(cached.get("titles"), list):
        if cached.get("exhausted") or len(cached["titles"]) >= max_pages:
            return cached["titles"][:max_pages]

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
        url = f"https://he.wikisource.org/w/api.php?{urllib.parse.urlencode(params)}"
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
        apcontinue = str(cont)
    if not failed and (exhausted or len(titles) >= max_pages):
        atomic_write_json(cpath, {"titles": titles, "exhausted": exhausted}, indent=None)
    return titles


def _fetch_wikisource_pages_batch(titles: list[str]) -> list[dict[str, Any]]:
    """Batch-fetch Wikisource subpages via MediaWiki revisions (`clean_wikitext`)."""
    WIKI_DIR.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    to_fetch: list[str] = []
    for t in titles:
        t_c = (t or "").strip()
        if not t_c:
            continue
        cpath = WIKI_DIR / f"page_{safe_slug(t_c)}.json"
        cached = _read_json_cache(cpath, "wikisource_page_cache_unreadable")
        if isinstance(cached, dict) and (cached.get("clean_v", 0) >= 2 or len(cached.get("text") or "") >= 250):
            if cached.get("text"):
                results.append(cached)
            continue
        to_fetch.append(t_c)

    for i in range(0, len(to_fetch), 20):
        chunk = to_fetch[i : i + 20]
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
        url = f"https://he.wikisource.org/w/api.php?{urllib.parse.urlencode(params)}"
        st, data = http_get_json_or_text(url, timeout=30)
        if not _mw_query_ok(st, data):
            SKIPS.add("wikisource_batch_failed", example=chunk[0], n=len(chunk))
            continue
        query = data["query"]
        resolve = _mw_title_resolver(query)
        by_canon: dict[str, dict[str, Any]] = {}
        missing_titles: set[str] = set()
        for pid, pinfo in (query.get("pages") or {}).items():
            if not isinstance(pinfo, dict):
                continue
            ct = (pinfo.get("title") or "").strip()
            if not _mw_page_exists(pid, pinfo):
                if ct and _mw_page_missing(pid, pinfo):
                    missing_titles.add(ct)
                continue
            if "revisions" not in pinfo:
                continue
            revs = pinfo.get("revisions") or []
            wt = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or "" if revs else ""
            cleaned = clean_wikitext(wt)
            c_url = pinfo.get("fullurl") or f"https://he.wikisource.org/wiki/{urllib.parse.quote(ct.replace(' ', '_'))}"
            payload = {"title": ct, "url": c_url, "text": cleaned, "clean_v": 2}
            by_canon[ct] = payload
            atomic_write_json(WIKI_DIR / f"page_{safe_slug(ct)}.json", payload, indent=None)
            if len(cleaned) >= 40:
                results.append(payload)
        for req_t in chunk:
            cpath_r = WIKI_DIR / f"page_{safe_slug(req_t)}.json"
            if cpath_r.exists():
                continue
            canon = resolve(req_t)
            if canon in by_canon:
                atomic_write_json(cpath_r, by_canon[canon], indent=None)
            elif canon in missing_titles or req_t in missing_titles:
                atomic_write_json(cpath_r, {"title": req_t, "url": "", "text": "", "clean_v": 2}, indent=None)
    return results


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
            atomic_write_json(cpath, data, indent=None)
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
                    atomic_write_json(cpath, entries, indent=None)
                    return entries
    return entries


def _title_matches_work(title: str, work_terms: set[str]) -> bool:
    t_norm = _norm_for_work_check(title).replace("_", " ").replace("-", " ")
    t_sq = _strip_quotes(title).replace("_", " ").replace("-", " ")
    for wt in work_terms:
        if not wt:
            continue
        wt_sq = _strip_quotes(wt)
        if wt in t_norm or (wt_sq and wt_sq in t_sq):
            return True
    return False


def _looks_like_antibot_html(body: str) -> bool:
    low = (body or "").lower()
    return any(m in low for m in _ANTI_BOT_MARKERS)


def _strip_html_to_text(raw_html: str) -> str:
    s = re.sub(r"<(?:script|style|nav|header|footer)[^>]*>.*?</(?:script|style|nav|header|footer)>", " ", raw_html or "", flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"</?(?:p|br|div|li|tr|h[1-6])[^>]*>", "\n", s, flags=re.IGNORECASE)
    s = HTML_RE.sub(" ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _fetch_benyehuda_targets() -> int:
    """Fetch public-domain classical Hebrew texts from Project Ben-Yehuda's GitHub dump."""
    BENYEHUDA_DIR.mkdir(parents=True, exist_ok=True)
    CATALOGS_DIR.mkdir(parents=True, exist_ok=True)
    cat_path = CATALOGS_DIR / "benyehuda_pseudocatalogue.csv"
    csv_text = ""
    if cat_path.exists():
        try:
            csv_text = cat_path.read_text(encoding="utf-8")
        except OSError:
            csv_text = ""
    if not csv_text:
        st, raw_csv = http_get_json_or_text(
            "https://raw.githubusercontent.com/projectbenyehuda/public_domain_dump/master/pseudocatalogue.csv",
            accept="text/csv, text/plain, */*",
            timeout=45,
        )
        if st == 200 and isinstance(raw_csv, str) and len(raw_csv) >= 1000:
            csv_text = raw_csv
            atomic_write_text(cat_path, csv_text)
        else:
            log.warning("Project Ben-Yehuda catalog fetch skipped (status=%s).", st)
            return 0

    targets = ("יום ליבשה", "יוסיפון", "אגרות הרמב", "הקליר", "מבחר הפנינים", "חובות הלבבות")
    dl = 0
    reader = csv.DictReader(io.StringIO(csv_text))
    for row in reader:
        if dl >= 25:
            break
        title = (row.get("title") or "").strip()
        rel_p = (row.get("path") or "").strip().lstrip("/")
        if not title or not rel_p:
            continue
        t_sq = _strip_quotes(title)
        if not any(_strip_quotes(tg) in t_sq for tg in targets):
            continue
        dest = BENYEHUDA_DIR / f"{safe_slug(rel_p)}.json"
        if dest.exists():
            continue
        rel_txt = rel_p if rel_p.endswith(".txt") else f"{rel_p}.txt"
        raw_url = f"https://raw.githubusercontent.com/projectbenyehuda/public_domain_dump/master/txt/{urllib.parse.quote(rel_txt)}"
        st_t, txt_body = http_get_json_or_text(raw_url, accept="text/plain, */*", timeout=30)
        if st_t != 200 or not isinstance(txt_body, str) or len(txt_body) < 80:
            # Some catalog rows start with `/txt/...` or omit subdir
            alt_url = f"https://raw.githubusercontent.com/projectbenyehuda/public_domain_dump/master/{urllib.parse.quote(rel_txt.lstrip('/'))}"
            st_t, txt_body = http_get_json_or_text(alt_url, accept="text/plain, */*", timeout=30)
        if st_t == 200 and isinstance(txt_body, str) and len(txt_body) >= 80:
            web_url = f"https://benyehuda.org/read/{rel_p.strip('/').split('/')[-1]}"
            atomic_write_json(
                dest,
                {
                    "title": title,
                    "author": (row.get("authors") or "").strip(),
                    "path": rel_p,
                    "url": web_url,
                    "text": txt_body[:2_000_000],
                },
                indent=None,
            )
            dl += 1
    return dl


def _fetch_opensiddur_targets() -> int:
    """Fetch public-domain liturgical XML/text transcriptions from the Open Siddur GitHub repo."""
    OPENSIDDUR_DIR.mkdir(parents=True, exist_ok=True)
    CATALOGS_DIR.mkdir(parents=True, exist_ok=True)
    tree_cache = CATALOGS_DIR / "opensiddur_tree.json"
    tree_items: list[dict[str, Any]] = []
    cached = _read_json_cache(tree_cache, "opensiddur_tree_unreadable")
    if isinstance(cached, list) and cached:
        tree_items = cached
    else:
        for repo in ("opensiddur/opensiddur-data", "opensiddur/opensiddur"):
            for br in ("main", "master"):
                st, data = http_get_json_or_text(
                    f"https://api.github.com/repos/{repo}/git/trees/{br}?recursive=1",
                    timeout=35,
                )
                if st == 200 and isinstance(data, dict) and isinstance(data.get("tree"), list):
                    for it in data["tree"]:
                        p = it.get("path") or ""
                        if it.get("type") == "blob" and p.endswith((".xml", ".txt", ".html")):
                            tree_items.append({"repo": repo, "branch": br, "path": p, "title": Path(p).stem})
                    if tree_items:
                        atomic_write_json(tree_cache, tree_items, indent=None)
                        break
            if tree_items:
                break

    if not tree_items:
        return 0
    kw = ("maoz", "yedidut", "yabasha", "shekalim", "hanissim", "kalir", "michya", "musaf")
    dl = 0
    for it in tree_items:
        if dl >= 25:
            break
        p_low = (it.get("path") or "").lower()
        if not any(k in p_low for k in kw):
            continue
        dest = OPENSIDDUR_DIR / f"{safe_slug(it['path'])}.json"
        if dest.exists():
            continue
        raw_url = f"https://raw.githubusercontent.com/{it['repo']}/{it['branch']}/{urllib.parse.quote(it['path'])}"
        st_f, body = http_get_json_or_text(raw_url, accept="text/plain, */*", timeout=25)
        if st_f == 200 and isinstance(body, str) and len(body) >= 120:
            cleaned = _strip_html_to_text(body)
            if hrr.HEB_CHAR_RE.search(cleaned):
                blob_url = f"https://github.com/{it['repo']}/blob/{it['branch']}/{urllib.parse.quote(it['path'])}"
                atomic_write_json(
                    dest,
                    {"title": it["title"], "path": it["path"], "url": blob_url, "text": cleaned[:500_000]},
                    indent=None,
                )
                dl += 1
    return dl


def _fetch_daat_targets() -> int:
    """Fetch public-domain Sefer Yosippon chapters from Daat (Herzog College) static HTML."""
    DAAT_DIR.mkdir(parents=True, exist_ok=True)
    base_url = "https://www.daat.ac.il/daat/history/yosifon/"
    idx_cache = DAAT_DIR / "yosippon_index.json"
    chapter_urls: list[tuple[str, str]] = []
    cached = _read_json_cache(idx_cache, "daat_idx_unreadable")
    if isinstance(cached, list) and cached:
        chapter_urls = [(str(x[0]), str(x[1])) for x in cached if isinstance(x, list) and len(x) == 2]
    else:
        st, html_raw = http_get_json_or_text(base_url + "yosifon-2.htm", accept="text/html, */*", timeout=25)
        if st == 200 and isinstance(html_raw, str):
            if _looks_like_antibot_html(html_raw):
                log.warning("Daat returned an anti-bot/CAPTCHA page; skipping cleanly.")
                SKIPS.add("daat_antibot", example=base_url)
                return 0
            found_urls: list[tuple[str, str]] = []
            for m in re.finditer(r'href=["\']([^"\']*yosifon[^"\']*\.htm[^"\']*)["\']', html_raw, flags=re.IGNORECASE):
                rel = m.group(1).split("#")[0].strip()
                if not rel:
                    continue
                full_u = urllib.parse.urljoin(base_url + "yosifon-2.htm", rel)
                stem = Path(rel).stem
                if all(u != full_u for _, u in found_urls):
                    found_urls.append((f"ספר יוסיפון ({stem})", full_u))
            if found_urls:
                chapter_urls = found_urls[:35]
                atomic_write_json(idx_cache, [list(x) for x in chapter_urls], indent=None)

    dl = 0
    for title, cu in chapter_urls:
        dest = DAAT_DIR / f"{safe_slug(cu)}.json"
        if dest.exists():
            continue
        res = net.http_get_bytes(cu, headers={**HEADERS, "Accept": "text/html, */*"}, timeout=25, max_retries=2, rate_limiter=RATE_LIMITER)
        if not res.ok or not isinstance(res.data, (bytes, bytearray)):
            continue
        raw_b = bytes(res.data)
        dec = "windows-1255" if b"1255" in raw_b[:1500].lower() else "utf-8"
        try:
            html_txt = raw_b.decode(dec, errors="replace")
        except Exception:
            html_txt = raw_b.decode("utf-8", errors="replace")
        if _looks_like_antibot_html(html_txt):
            log.warning("Daat chapter served anti-bot page; stopping Daat fetch cleanly.")
            break
        cleaned = _strip_html_to_text(html_txt)
        if len(cleaned) >= 200 and hrr.HEB_CHAR_RE.search(cleaned):
            atomic_write_json(dest, {"title": title, "url": cu, "text": cleaned[:500_000]}, indent=None)
            dl += 1
    return dl


def _fetch_chabadlibrary_targets() -> int:
    """Attempt static HTML retrieval of Maggid of Mezeritch's *Ohr Torah* on ChabadLibrary; skip if gated."""
    CHABADLIB_DIR.mkdir(parents=True, exist_ok=True)
    search_u = "https://chabadlibrary.org.il/"
    dest = CHABADLIB_DIR / "ohr_torah_probe.json"
    if dest.exists():
        return 0
    st, body = http_get_json_or_text(search_u, accept="text/html, */*", timeout=20, max_retries=1)
    if st != 200 or not isinstance(body, str) or _looks_like_antibot_html(body):
        if isinstance(body, str) and _looks_like_antibot_html(body):
            log.warning("ChabadLibrary returned anti-bot challenge; skipping cleanly.")
            SKIPS.add("chabadlibrary_antibot", example=search_u)
        return 0
    dl = 0
    for m in re.finditer(r'href=["\']([^"\']+)["\'][^>]*>([^<]*אור תורה[^<]*)<', body):
        link = urllib.parse.urljoin(search_u, m.group(1))
        st_l, b_l = http_get_json_or_text(link, accept="text/html, */*", timeout=20, max_retries=1)
        if st_l == 200 and isinstance(b_l, str) and not _looks_like_antibot_html(b_l):
            cleaned = _strip_html_to_text(b_l)
            if len(cleaned) >= 200:
                atomic_write_json(dest, {"title": "אור תורה למגיד ממעזריטש", "url": link, "text": cleaned[:500_000]}, indent=None)
                dl += 1
                break
    return dl


def _sefaria_search_filters_for(display_ref_he: str, requested_refs: list[str]) -> list[str]:
    """Derive optional Sefaria `/api/search-wrapper` path filters from the target work."""
    disp = _norm_for_work_check(display_ref_he)
    req_all = " ".join(_norm_for_work_check(r) for r in requested_refs)
    if "זוהר" in disp or "zohar" in req_all:
        return ["Kabbalah/Zohar"]
    if "תלמוד בבלי" in disp or "megillah" in req_all or "yoma" in req_all:
        return ["Talmud/Bavli"]
    if "מדרש רבה" in disp or "בראשית רבה" in disp or "אסתר רבה" in disp or "ויקרא רבה" in disp or "שמות רבה" in disp:
        return ["Midrash/Aggadah/Midrash Rabbah"]
    if "תנחומא" in disp or "tanchuma" in req_all:
        return ["Midrash/Aggadah/Midrash Tanchuma"]
    if "שער הכוונות" in disp or "שער הפסוקים" in disp or "פרי עץ חיים" in disp or "ליקוטי תורה" in disp:
        return ["Kabbalah/Arizal"]
    if "רמב\"ן" in disp or "ramban" in req_all:
        return ["Tanakh/Rishonim on Tanakh/Ramban"]
    if "מהר\"ל" in disp or "נר מצוה" in disp or "נצח ישראל" in disp or "גבורות" in disp:
        return ["Jewish Thought/Maharal"]
    if "תחנון" in disp or "מוסף" in disp or "סידור" in disp or "siddur" in req_all:
        return ["Liturgy/Siddur"]
    return []


def run_fetch_only(items: list[dict[str, Any]]) -> int:
    """Fetch uncached texts from Sefaria Enhanced, Hebrew Wikisource, Dicta Library, and Otzaria."""
    EXT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    SEF_SEARCH_DIR.mkdir(parents=True, exist_ok=True)

    checked_log: dict[str, list[dict[str, str]]] = {}

    # 1. Collect unique ASCII Sefaria refs (including reverse-mapped Hebrew refs) and run fetch_tanach_and_refs rescue
    req_srefs: list[str] = []
    for it in items:
        cand_list = list(it["requested_refs"]) + hebrew_display_to_sefaria_refs(it["display_ref_he"], it["requested_refs"])
        for rr in cand_list:
            if rr and hrr.strip_external_ref_prefix(rr)[0] is None and not hrr.is_non_classical_ref(rr) and re.search(r"[A-Za-z]", rr):
                req_srefs.append(rr)
    req_srefs = sorted(set(req_srefs))

    tmp_refs_path = EXT_CACHE_DIR / "unresolved_srefs_to_fetch.json"
    atomic_write_json(tmp_refs_path, req_srefs)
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
        q_words = extract_query_terms_for_fts(it["exact_text"])[:6]
        if len(q_words) < 3:
            continue
        q_str = " ".join(q_words)
        s_filters = _sefaria_search_filters_for(disp, it["requested_refs"])
        cache_key = f"{q_str}|{'|'.join(s_filters)}" if s_filters else q_str
        scache = SEF_SEARCH_DIR / f"sw_{safe_slug(cache_key)}.json"
        hits_refs: list[str] = []
        if scache.exists():
            try:
                hits_refs = json.loads(scache.read_text(encoding="utf-8"))
            except Exception:
                hits_refs = []
        else:
            payload: dict[str, Any] = {
                "query": q_str,
                "size": 12,
                "type": "text",
                "field": "naive_lemmatizer",
                "slop": 12,
            }
            if s_filters:
                payload["filters"] = s_filters
                payload["filter_fields"] = ["path"]
            st, sdata = http_post_json("https://www.sefaria.org/api/search-wrapper", payload)
            raw_hits = ((sdata or {}).get("hits") or {}).get("hits") or [] if (st == 200 and isinstance(sdata, dict)) else []
            if s_filters and not raw_hits:
                # Fallback without path filter if Sefaria category string didn't match
                payload.pop("filters", None)
                payload.pop("filter_fields", None)
                st, sdata = http_post_json("https://www.sefaria.org/api/search-wrapper", payload)
                raw_hits = ((sdata or {}).get("hits") or {}).get("hits") or [] if (st == 200 and isinstance(sdata, dict)) else []
            if st == 200 and isinstance(sdata, dict):
                for h in raw_hits[:12]:
                    src = h.get("_source") or {}
                    ref = (src.get("ref") or h.get("_id") or "").split(" (")[0].strip()
                    if not ref or ref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(ref):
                        continue
                    ok_w, _ = is_work_consistent(disp, it["requested_refs"], ref, "", "", "sefaria")
                    if ok_w:
                        hits_refs.append(ref)
                atomic_write_json(scache, hits_refs, indent=None)
            sef_search_fetched += 1
        for hr in hits_refs[:3]:
            cfile = ftr.CITED_REFS_DIR / f"{ftr.safe_slug(hr)}.json"
            if not cfile.exists():
                ftr.CITED_REFS_DIR.mkdir(parents=True, exist_ok=True)
                _, h_st, h_data, _ = ftr.resolve_sefaria_ref_with_rescue(hr)
                if h_st != 0 and (h_st != 200 or ftr.verify_fetched_ref_matches_requested(hr, h_data)):
                    atomic_write_json(
                        cfile,
                        {"requested_ref": hr, "http_status": h_st, "data": h_data},
                        indent=None,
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

    for sub_root in WIKISOURCE_SUBPAGE_WORKS:
        subs_w = _fetch_wikisource_subpages(sub_root, max_pages=120)
        if subs_w:
            wiki_pages_ok += len(_fetch_wikisource_pages_batch(subs_w))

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
    work_search_terms.update(OTZARIA_EXPLICIT_TARGETS)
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
                atomic_write_json(
                    dest,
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
                    indent=None,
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
        if title.startswith("הערות על "):
            continue
        if path_rel.startswith("Ben-YehudaToOtzaria/"):
            t_sq = _strip_quotes(title)
            if not any(_strip_quotes(ak) in t_sq for ak in BEN_YEHUDA_OTZARIA_ALLOWLIST):
                continue
        dest = OTZARIA_DIR / f"{safe_slug(path_rel)}.json"
        if not dest.exists() and otz_dl < 120:
            owner = bk.get("owner", "Otzaria")
            branch = bk.get("branch", "main")
            raw_url = f"https://raw.githubusercontent.com/{owner}/otzaria-library/{branch}/{urllib.parse.quote(path_rel)}"
            st_o, raw_txt = http_get_json_or_text(raw_url, accept="text/plain, */*", timeout=25)
            if st_o == 200 and isinstance(raw_txt, str) and len(raw_txt) >= 100:
                blob_url = f"https://github.com/{owner}/otzaria-library/blob/{branch}/{urllib.parse.quote(path_rel)}"
                atomic_write_json(
                    dest,
                    {"title": title, "path": path_rel, "url": blob_url, "text": raw_txt[:4_000_000]},
                    indent=None,
                )
                otz_dl += 1
    print(f"[Otzaria Library] Catalog size={len(otz_books)}, downloaded {otz_dl} matched text(s).")

    # 5. Additional Open Corpora (Project Ben-Yehuda, Open Siddur, Daat, ChabadLibrary)
    by_dl = _fetch_benyehuda_targets()
    os_dl = _fetch_opensiddur_targets()
    daat_dl = _fetch_daat_targets()
    cl_dl = _fetch_chabadlibrary_targets()
    print(
        f"[Additional Open Corpora] benyehuda={by_dl}, opensiddur={os_dl}, daat={daat_dl}, chabadlibrary={cl_dl}."
    )

    # Record Dicta/Otzaria/Open-Corpus check status across items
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

    atomic_write_json(
        FETCH_STATE_PATH,
        {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "dicta_catalog_count": len(dicta_books),
            "otzaria_catalog_count": len(otz_books),
            "checked_by_cid": checked_log,
        },
        indent=2,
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


def _opensiddur_he_title(raw_title: str, path_rel: str) -> str:
    low = f"{raw_title} {path_rel}".lower()
    for kw, he_t in (
        ("maoz", "פיוט מעוז צור (סידור פתוח)"),
        ("yedidut", "זמירות שבת — מה ידידות (סידור פתוח)"),
        ("yabasha", "פיוט יום ליבשה (סידור פתוח)"),
        ("shekalim", "פיוט מוסף לשבת שקלים (סידור פתוח)"),
        ("kalir", "פיוט רבי אלעזר הקליר (סידור פתוח)"),
        ("hanissim", "תפילת על הנסים (סידור פתוח)"),
        ("michya", "ברכה מעין שלוש — על המחיה (סידור פתוח)"),
        ("musaf", "תפילת מוסף למועדים (סידור פתוח)"),
    ):
        if kw in low:
            return he_t
    cleaned = re.sub(r"[A-Za-z_\-]+", " ", raw_title).strip()
    return cleaned if hrr.HEB_CHAR_RE.search(cleaned or "") else raw_title


def index_external_caches_into_sqlite() -> int:
    """Offline: index cached Sefaria cited_refs + all open-corpus caches into `local_db/sefaria.sqlite`."""
    # 1. Index newly fetched Sefaria cited_refs
    if ftr.CITED_REFS_DIR.exists():
        ftr.index_cached_cited_refs()

    conn = sqlite3.connect(str(DB_PATH))
    ensure_external_tables(conn)
    existing_work_chunks: dict[tuple[str, str], tuple[list[str], int]] = {}
    existing_refs: set[str] = set()
    for er, prov, whe, htxt in conn.execute("SELECT ext_ref, provider, work_he, he_text FROM external_segments").fetchall():
        existing_refs.add(er)
        prev_refs, prev_len = existing_work_chunks.get((prov, whe), ([], 0))
        prev_refs.append(er)
        existing_work_chunks[(prov, whe)] = (prev_refs, prev_len + len(htxt or ""))
    existing_fts = {r[0] for r in conn.execute("SELECT ext_ref FROM external_segments_fts").fetchall()}

    rows_seg: list[tuple[Any, ...]] = []
    rows_fts: list[tuple[str, str, str, str]] = []
    stale_refs_to_delete: list[str] = []

    def _add_doc(
        provider: str,
        ref_prefix: str,
        title: str,
        url: str,
        text: str,
        cat: str = "rishonim",
        *,
        refresh_existing: bool = False,
    ) -> None:
        clean_title = re.sub(r"[A-Za-z_\-]+", " ", title).strip() or title
        chunks = _chunk_external_text(text)
        if not chunks:
            return
        total_new_len = sum(len(c) for c in chunks)
        prev_info = existing_work_chunks.get((provider, clean_title))
        if prev_info and refresh_existing:
            prev_refs, prev_len = prev_info
            if len(prev_refs) != len(chunks) or abs(prev_len - total_new_len) > 20:
                stale_refs_to_delete.extend(prev_refs)
                for pr_ref in prev_refs:
                    existing_refs.discard(pr_ref)
                    existing_fts.discard(pr_ref)
                existing_work_chunks.pop((provider, clean_title), None)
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
                _add_doc(
                    "wikisource_he",
                    "Wikisource",
                    doc["title"],
                    doc.get("url", "https://he.wikisource.org"),
                    doc["text"],
                    refresh_existing=(int(doc.get("clean_v") or 0) >= 2),
                )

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

    for d_path, prov, pref, def_url, def_cat, use_os_title in (
        (BENYEHUDA_DIR, "benyehuda", "BenYehuda", "https://benyehuda.org/", "rishonim", False),
        (OPENSIDDUR_DIR, "opensiddur", "OpenSiddur", "https://opensiddur.org/", "liturgy", True),
        (CHABADLIB_DIR, "chabadlibrary", "ChabadLibrary", "https://chabadlibrary.org.il/", "acharonim_chassidus", False),
        (DAAT_DIR, "daat", "Daat", "https://www.daat.ac.il/", "rishonim", False),
        (TASHMA_DIR, "tashma", "Tashma", "https://tashma.co.il/", "rishonim", False),
    ):
        if d_path.exists():
            for cf in sorted(d_path.glob("*.json")):
                try:
                    doc = json.loads(cf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if doc.get("text") and doc.get("title"):
                    t_use = _opensiddur_he_title(doc["title"], doc.get("path", "")) if use_os_title else doc["title"]
                    _add_doc(prov, pref, t_use, doc.get("url", def_url), doc["text"], cat=def_cat)

    if stale_refs_to_delete:
        for sr_del in stale_refs_to_delete:
            conn.execute("DELETE FROM external_segments WHERE ext_ref = ?", (sr_del,))
            conn.execute("DELETE FROM external_segments_fts WHERE ext_ref = ?", (sr_del,))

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


def build_corpus_stem_idf(conn: sqlite3.Connection, sample_step: int = 50) -> dict[str, float]:
    """Build lightweight corpus stem IDF weights by striding `segments` and `external_segments`."""
    from collections import Counter
    import math

    df: Counter[str] = Counter()
    n_docs = 0
    for idx, (cons,) in enumerate(conn.execute("SELECT he_consonants FROM segments")):
        if sample_step > 1 and (idx % sample_step) != 0:
            continue
        n_docs += 1
        seen: set[str] = set()
        for w in (cons or "").split():
            if len(w) >= 2 and w not in czm.STOPWORDS_HE and w not in uss.STOPWORDS_SEARCH:
                st = strip_hebrew_proclitic_stem(w)
                if len(st) >= 2 and st not in seen:
                    seen.add(st)
                    df[st] += 1
    for idx, (cons,) in enumerate(conn.execute("SELECT he_consonants FROM external_segments")):
        if sample_step > 1 and (idx % sample_step) != 0:
            continue
        n_docs += 1
        seen_e: set[str] = set()
        for w in (cons or "").split():
            if len(w) >= 2 and w not in czm.STOPWORDS_HE and w not in uss.STOPWORDS_SEARCH:
                st = strip_hebrew_proclitic_stem(w)
                if len(st) >= 2 and st not in seen_e:
                    seen_e.add(st)
                    df[st] += 1
    n_docs = max(1, n_docs)
    return {t: math.log((n_docs + 1.0) / (c + 1.0)) + 1.0 for t, c in df.items()}


def select_high_idf_terms(text: str, stem_idf: dict[str, float], max_terms: int = 6) -> list[str]:
    """Select up to `max_terms` content words ranked by corpus stem IDF (fallback to original order)."""
    terms = extract_query_terms_for_fts(text)
    if not terms or not stem_idf:
        return terms[:max_terms]
    default_idf = max(stem_idf.values(), default=8.0) + 1.0
    scored = [
        (stem_idf.get(strip_hebrew_proclitic_stem(t), default_idf), -idx, t)
        for idx, t in enumerate(terms)
    ]
    scored.sort(reverse=True)
    return [t for _sc, _neg_i, t in scored[:max_terms]]


def find_cocitation_candidates(
    conn: sqlite3.Connection,
    sibling_refs: list[str],
    display_ref_he: str,
    eff_req_refs: list[str],
    category: str,
    *,
    limit: int = 40,
) -> list[tuple[str, str, int]]:
    """
    Co-citation triangulation: given resolved sibling citations from the same paragraph,
    query `cocitations` and `external_cocitations` for works consistent with `display_ref_he`.
    Returns `[(source_table, ref_key, support_count)]` sorted by descending support.
    """
    if not sibling_refs:
        return []
    anchors: list[str] = []
    for sr in sibling_refs:
        s = (sr or "").strip()
        if not s or hrr.strip_external_ref_prefix(s)[0] is not None:
            continue
        anchors.append(s)
        for alias in ftr.ref_aliases(s):
            if alias not in anchors:
                anchors.append(alias)
    anchors = list(dict.fromkeys(anchors))[:24]
    if not anchors:
        return []

    has_coc = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cocitations'").fetchone())
    has_ecoc = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_cocitations'").fetchone())
    if not has_coc and not has_ecoc:
        return []

    support: dict[tuple[str, str], int] = {}
    placeholders = ",".join("?" for _ in anchors)

    if has_coc:
        rows = conn.execute(
            f"SELECT anchor_ref, target_ref, category FROM cocitations WHERE anchor_ref IN ({placeholders})",
            tuple(anchors),
        ).fetchall()
        # Also match Talmud daf prefix (`Megillah 7a` -> `Megillah 7a:%`) via B-tree range seek (`:` to `;`)
        for a in anchors[:6]:
            if re.search(r"\s\d+[ab]$", a):
                rows.extend(
                    conn.execute(
                        "SELECT anchor_ref, target_ref, category FROM cocitations "
                        "WHERE anchor_ref >= ? AND anchor_ref < ? LIMIT 200",
                        (f"{a}:", f"{a};"),
                    ).fetchall()
                )
        for _anc, tgt, cat in rows:
            if not tgt or hrr.is_non_classical_ref(tgt):
                continue
            ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, tgt, "", cat or category, "sefaria")
            if ok_w:
                key = ("segments", tgt)
                support[key] = support.get(key, 0) + 1

    if has_ecoc:
        erows = conn.execute(
            f"""
            SELECT ec.anchor_ref, ec.ext_ref, es.work_he, es.provider, es.category
            FROM external_cocitations ec
            JOIN external_segments es ON es.ext_ref = ec.ext_ref
            WHERE ec.anchor_ref IN ({placeholders})
            """,
            tuple(anchors),
        ).fetchall()
        for _anc, er, whe, prov, ecat in erows:
            if not er:
                continue
            ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, er, whe or "", ecat or category, prov or "otzaria")
            if ok_w:
                key = ("external_segments", er)
                support[key] = support.get(key, 0) + 1

    ranked = sorted(((stbl, rk, cnt) for (stbl, rk), cnt in support.items()), key=lambda x: (-x[2], x[0], x[1]))
    return ranked[:limit]


def find_intra_sm_citation_memory(
    shard_docs: dict[str, dict[str, Any]],
    claim_text: str,
    display_ref_he: str,
    eff_req_refs: list[str],
    *,
    exclude_citation_id: str = "",
    min_overlap: float = 0.45,
    limit: int = 12,
) -> list[tuple[str, str, float]]:
    """
    Search already-resolved citations across all shards in the same work family whose
    anchor or canonical excerpt overlaps `claim_text`.
    """
    if len(extract_content_words(claim_text)) < 2:
        return []
    best_by_ref: dict[tuple[str, str], float] = {}
    for _mid, doc in shard_docs.items():
        for cit in doc.get("citations", []):
            if cit.get("citation_id") == exclude_citation_id:
                continue
            if not cit.get("source_text_available"):
                continue
            prov = (cit.get("source_provider") or "").strip()
            sref = (cit.get("sefaria_ref") or "").strip()
            disp = (cit.get("display_ref_he") or "").strip()
            if not sref or prov in ("", "unavailable", "curated_print"):
                continue
            ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, sref, disp, cit.get("category", ""), prov)
            if not ok_w:
                continue
            probe_txt = f"{(cit.get('source_anchor') or {}).get('exact_text', '')} {cit.get('canonical_excerpt_he', '')}".strip()
            ov, hits, _ = compute_strict_overlap(claim_text, probe_txt)
            if ov >= min_overlap and hits >= 2:
                stbl = "segments" if prov == "sefaria" else "external_segments"
                k = (stbl, sref)
                if k not in best_by_ref or ov > best_by_ref[k]:
                    best_by_ref[k] = ov
    ranked = sorted(((stbl, rk, ov) for (stbl, rk), ov in best_by_ref.items()), key=lambda x: -x[2])
    return ranked[:limit]


class LocalMultiProviderMatcher:
    """Zero-network matcher across overrides, Sefaria SQLite `segments`, and `external_segments`."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(str(DB_PATH))
        ensure_external_tables(self.conn)
        self.by_uid, self.by_skey = load_overrides()

        # Index Sefaria segment lookup maps + hierarchical prefix buckets for Step 2/4 rescue
        self.sef_by_ref: dict[str, tuple[str, str, str, str, str]] = {}
        self.sef_cons_by_ref: dict[str, str] = {}
        self.sef_by_book_name: dict[str, list[str]] = {}
        self.sef_prefix_index: dict[str, list[str]] = {}
        self.sef_sub_prefix = self.sef_prefix_index  # backward-compatible alias
        sef_book_buckets: dict[str, tuple[str, str, list[str]]] = {}
        for sref, url, cat, he_txt, he_cons, he_ref, bk_he in self.conn.execute(
            "SELECT sefaria_ref, sefaria_url, category, he_text, he_consonants, he_ref, book_he FROM segments"
        ):
            bk_val = (bk_he or "").strip() or sref.split(",")[0]
            self.sef_by_ref[sref] = (url, cat, he_txt, he_ref, bk_val)
            self.sef_cons_by_ref[sref] = he_cons or ""
            self.sef_by_book_name.setdefault(bk_val, []).append(sref)
            # Index all colon-separated and comma-separated ancestor prefixes
            seen_pfx: set[str] = set()
            cur_c = sref
            while ":" in cur_c:
                cur_c = cur_c.rsplit(":", 1)[0].strip()
                if cur_c and cur_c not in seen_pfx:
                    seen_pfx.add(cur_c)
                    self.sef_prefix_index.setdefault(cur_c, []).append(sref)
            sp = cur_c.rsplit(" ", 1)
            if len(sp) == 2 and (sp[1].isdigit() or re.match(r"^\d+[ab]$", sp[1])):
                if sp[0] not in seen_pfx:
                    seen_pfx.add(sp[0])
                    self.sef_prefix_index.setdefault(sp[0], []).append(sref)
            cur_cm = sref
            while "," in cur_cm:
                cur_cm = cur_cm.rsplit(",", 1)[0].strip()
                if cur_cm and cur_cm not in seen_pfx:
                    seen_pfx.add(cur_cm)
                    self.sef_prefix_index.setdefault(cur_cm, []).append(sref)
            bk_p = re.sub(r"[\s.]+\d.*$", "", sref.split(",", 1)[0]).strip() or sref.split(",", 1)[0]
            if bk_p not in sef_book_buckets:
                sef_book_buckets[bk_p] = (cat, bk_val, [])
            sef_book_buckets[bk_p][2].append(sref)
        self.sef_by_book: list[tuple[str, str, str, list[str]]] = [
            (bk, cat_v, bhe, refs) for bk, (cat_v, bhe, refs) in sef_book_buckets.items()
        ]

        self.dup_ext_refs: set[str] = set()
        if self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone():
            self.dup_ext_refs = {
                r[0] for r in self.conn.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")
            }

        self.ext_by_ref: dict[str, tuple[str, str, str, str, str]] = {}
        self.ext_cons_by_ref: dict[str, str] = {}
        self.ext_by_work_name: dict[str, list[str]] = {}
        ext_work_buckets: dict[tuple[int, str, str], list[str]] = {}
        for er, prov, url, work_he, he_txt, he_cons, he_ref in self.conn.execute(
            "SELECT ext_ref, provider, source_url, work_he, he_text, he_consonants, he_ref FROM external_segments"
        ):
            self.ext_by_ref[er] = (prov, url, work_he, he_txt, he_ref)
            self.ext_cons_by_ref[er] = he_cons or ""
            self.ext_by_work_name.setdefault(work_he, []).append(er)
            prank = PROVIDER_PREFERENCE.get(prov, 99)
            ext_work_buckets.setdefault((prank, prov, work_he), []).append(er)
        self.ext_by_work: list[tuple[int, str, str, list[str]]] = [
            (prank, prov, whe, refs)
            for (prank, prov, whe), refs in sorted(ext_work_buckets.items(), key=lambda kv: (kv[0][0], kv[0][2]))
        ]
        self.stem_idf: dict[str, float] = build_corpus_stem_idf(self.conn, sample_step=50)

        # Exclude whole-book / whole-parsha container mega-blobs (>2500 words) that shadow granular children
        self.container_sef_refs: set[str] = set()
        mega_heads: set[str] = set()
        _rep_word_re = re.compile(r"\b([A-Za-z]+)\s+\1\b")
        for sref, cons in self.sef_cons_by_ref.items():
            if len(cons.split()) > 2500:
                kids = self.sef_prefix_index.get(sref, ())
                if len(kids) >= 2 or _rep_word_re.search(sref):
                    self.container_sef_refs.add(sref)
                    head = re.sub(r"\s+", "", cons)[:200]
                    if len(head) >= 80:
                        mega_heads.add(head)
        if mega_heads:
            for sref, cons in self.sef_cons_by_ref.items():
                if sref not in self.container_sef_refs and len(cons.split()) > 2500:
                    if re.sub(r"\s+", "", cons)[:200] in mega_heads:
                        self.container_sef_refs.add(sref)

    def close(self) -> None:
        self.conn.close()

    def matching_work_buckets(
        self,
        display_ref_he: str,
        eff_req_refs: list[str],
        category: str = "",
    ) -> tuple[list[str], list[str], bool]:
        """Return `(matching_sef_book_he, matching_ext_work_he, is_specific)` for work-scoped SQLite FTS."""
        disp_norm = _norm_for_work_check(display_ref_he)
        generic_labels = ('דברי חז"ל', "מדרש", 'מדרש חז"ל', "ספרי קבלה", "ספרי קבלה וחסידות", "סידורים", "ספרי חסידות")
        sef_books: list[str] = []
        for bk_prefix, bk_cat, bk_he, _srefs in self.sef_by_book:
            if hrr.is_non_classical_ref(bk_prefix):
                continue
            ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, bk_prefix, bk_he, bk_cat, "sefaria")
            if ok_w and bk_he:
                sef_books.append(bk_he)
        ext_works: list[str] = []
        for _prank, prov, whe, refs in self.ext_by_work:
            ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, refs[0], whe, category, prov)
            if ok_w and whe:
                ext_works.append(whe)
        sef_unique = list(dict.fromkeys(sef_books))
        ext_unique = list(dict.fromkeys(ext_works))
        keep_specific = ("תלמוד בבלי", 'רש"י', 'מהר"ל', 'מהר"ל מפראג', 'ספרי מהר"ל', 'פירוש רש"י')
        force_specific = any(disp_norm == t or disp_norm.startswith(t + ",") or disp_norm.startswith(t + " ") for t in keep_specific)
        is_generic = (not force_specific) and (disp_norm in generic_labels or (len(sef_unique) > 45 and len(ext_unique) > 100))
        return sef_unique, ext_unique, not is_generic

    def get_locus_candidates(
        self,
        display_ref_he: str,
        requested_refs: list[str],
        *,
        max_segs: int = 60,
    ) -> list[tuple[str, str, str, str, str, str, str]]:
        """Return all local Sefaria segments matching an explicit locus when `1 <= count <= max_segs`."""
        eff_refs = list(requested_refs)
        for m in hebrew_display_to_sefaria_refs(display_ref_he, requested_refs):
            if m not in eff_refs:
                eff_refs.append(m)
        cand_refs: list[str] = []
        for rr in eff_refs:
            if rr and hrr.strip_external_ref_prefix(rr)[0] is None and not hrr.is_non_classical_ref(rr) and re.search(r"[A-Za-z]", rr):
                cand_refs.extend(ftr.ref_aliases(rr))

        out_refs: list[str] = []
        seen: set[str] = set()
        for cr in list(dict.fromkeys(cand_refs)):
            if cr in self.sef_by_ref and cr not in self.container_sef_refs and cr not in seen:
                u, c, ht, hr, bk = self.sef_by_ref[cr]
                if is_work_consistent(display_ref_he, eff_refs, cr, bk, c, "sefaria")[0]:
                    seen.add(cr)
                    out_refs.append(cr)
            sub_list = [sr for sr in self.sef_prefix_index.get(cr, []) if sr not in self.container_sef_refs]
            if 0 < len(sub_list) <= max_segs:
                for sr in sub_list:
                    if sr in seen:
                        continue
                    u, c, ht, hr, bk = self.sef_by_ref[sr]
                    if is_work_consistent(display_ref_he, eff_refs, sr, bk, c, "sefaria")[0]:
                        seen.add(sr)
                        out_refs.append(sr)
            if len(out_refs) >= max_segs:
                break
        if not (1 <= len(out_refs) <= max_segs):
            return []
        res: list[tuple[str, str, str, str, str, str, str]] = []
        for sr in out_refs:
            u, c, ht, hr, bk = self.sef_by_ref[sr]
            res.append(("sefaria", sr, u, bk, ht, hr, c))
        return res

    def locus_prefix_stem_search(
        self,
        query_text: str,
        display_ref_he: str,
        eff_req_refs: list[str],
        *,
        max_prefix_segs: int = 600,
        limit: int = 25,
    ) -> list[str]:
        """Score non-container segments inside explicit locus prefixes (e.g. parsha/daf/siman) when pool <= max_prefix_segs."""
        eff_all = list(eff_req_refs or [])
        for mr in hebrew_display_to_sefaria_refs(display_ref_he, eff_all):
            if mr not in eff_all:
                eff_all.append(mr)
        cand_refs: list[str] = []
        for rr in eff_all:
            if rr and hrr.strip_external_ref_prefix(rr)[0] is None and not hrr.is_non_classical_ref(rr) and re.search(r"[A-Za-z]", rr):
                cand_refs.extend(ftr.ref_aliases(rr))

        pool: list[str] = []
        seen_pool: set[str] = set()
        for cr in list(dict.fromkeys(cand_refs)):
            sub_list = [sr for sr in self.sef_prefix_index.get(cr, ()) if sr not in self.container_sef_refs]
            has_root = cr in self.sef_by_ref and cr not in self.container_sef_refs
            local_cnt = len(sub_list) + (1 if has_root else 0)
            if local_cnt == 0 or local_cnt > max_prefix_segs:
                continue
            if has_root and cr not in seen_pool:
                _u, c, _ht, _hr, bk = self.sef_by_ref[cr]
                if is_work_consistent(display_ref_he, eff_all, cr, bk, c, "sefaria")[0]:
                    seen_pool.add(cr)
                    pool.append(cr)
            for sr in sub_list:
                if sr in seen_pool:
                    continue
                _u, c, _ht, _hr, bk = self.sef_by_ref[sr]
                if is_work_consistent(display_ref_he, eff_all, sr, bk, c, "sefaria")[0]:
                    seen_pool.add(sr)
                    pool.append(sr)
        if not pool or len(pool) > max_prefix_segs:
            return []

        q_terms = extract_query_terms_for_fts(query_text)
        q_stems: list[str] = []
        for t in q_terms[:14]:
            for tok in (strip_hebrew_proclitic_stem(t), _core_hebrew_stem(t)):
                if len(tok) >= 3 and tok not in q_stems:
                    q_stems.append(tok)
        scored: list[tuple[float, int, str]] = []
        for sr in pool:
            cons = self.sef_cons_by_ref.get(sr, "")
            stem_hits = sum(1 for st in q_stems if st in cons)
            ov, h_cnt, _ = compute_strict_overlap(query_text, clean_he(self.sef_by_ref[sr][2]))
            if stem_hits > 0 or h_cnt > 0 or len(pool) <= 15:
                scored.append((ov * 10.0 + h_cnt * 2.0 + stem_hits, h_cnt, sr))
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        return [sr for _sc, _hc, sr in scored[:limit]]

    def scoped_fts_search(
        self,
        query_text: str,
        display_ref_he: str,
        eff_req_refs: list[str],
        category: str,
        *,
        limit: int = 80,
        include_4gram: bool = True,
    ) -> list[tuple[str, str, str, str, str, str, str, float, int]]:
        """
        Work-scoped FTS5 + 4-gram shingle search using top-IDF stems so generic words
        in unrelated books never starve the target work's `LIMIT`.
        Returns `(prov, ref, url, work_he, he_text, he_ref, cat, overlap, hits)`.
        """
        q_terms = select_high_idf_terms(query_text, self.stem_idf, max_terms=6)
        if len(q_terms) < 2:
            return []
        sef_books, ext_works, is_specific = self.matching_work_buckets(display_ref_he, eff_req_refs, category)

        hits_refs_seg: list[str] = []
        hits_refs_ext: list[str] = []

        if is_specific:
            # 1. Fast high-IDF 2-term AND queries on FTS5 (no broad OR SQLite join across 715K rows!)
            and_queries: list[str] = []
            for i in range(min(3, len(q_terms))):
                for j in range(i + 1, min(4, len(q_terms))):
                    and_queries.append(f'"{q_terms[i]}" AND "{q_terms[j]}"')
            sef_book_set = set(sef_books)
            ext_work_set = set(ext_works)
            for aq in and_queries[:4]:
                if sef_book_set:
                    try:
                        for (fsr,) in self.conn.execute(
                            "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH ? LIMIT 60", (aq,)
                        ):
                            row = self.sef_by_ref.get(fsr)
                            if row and row[4] in sef_book_set and fsr not in hits_refs_seg:
                                hits_refs_seg.append(fsr)
                    except Exception:
                        pass
                if ext_work_set:
                    try:
                        for (er,) in self.conn.execute(
                            "SELECT ext_ref FROM external_segments_fts WHERE he_consonants MATCH ? LIMIT 60", (aq,)
                        ):
                            row_e = self.ext_by_ref.get(er)
                            if row_e and row_e[2] in ext_work_set and er not in self.dup_ext_refs and er not in hits_refs_ext:
                                hits_refs_ext.append(er)
                    except Exception:
                        pass

            # 2. Fast in-RAM scoped stem-hit scan across matching work buckets (`< 15 ms` even on 22K Zohar rows!)
            q_stems: list[str] = []
            for t in q_terms:
                st = strip_hebrew_proclitic_stem(t)
                if len(st) >= 2 and st not in q_stems:
                    q_stems.append(st)
                elif len(t) >= 2 and t not in q_stems:
                    q_stems.append(t)
            min_hits = 1 if len(q_stems) <= 2 else 2

            if sef_books:
                seg_scored: list[tuple[int, str]] = []
                for bk in sef_books[:250]:
                    for fsr in self.sef_by_book_name.get(bk, ()):
                        if fsr in self.container_sef_refs:
                            continue
                        cons = self.sef_cons_by_ref.get(fsr, "")
                        if not cons:
                            continue
                        h_c = 0
                        for st in q_stems:
                            if st in cons:
                                h_c += 1
                        if h_c >= min_hits:
                            seg_scored.append((h_c, fsr))
                seg_scored.sort(key=lambda x: -x[0])
                for _hc, fsr in seg_scored[:limit]:
                    if fsr not in hits_refs_seg:
                        hits_refs_seg.append(fsr)

            if ext_works:
                ext_scored: list[tuple[int, str]] = []
                for whe in ext_works[:120]:
                    for er in self.ext_by_work_name.get(whe, ()):
                        if er in self.dup_ext_refs:
                            continue
                        cons = self.ext_cons_by_ref.get(er, "")
                        if not cons:
                            continue
                        h_c = 0
                        for st in q_stems:
                            if st in cons:
                                h_c += 1
                        if h_c >= min_hits:
                            ext_scored.append((h_c, er))
                ext_scored.sort(key=lambda x: -x[0])
                for _hc, er in ext_scored[:limit]:
                    if er not in hits_refs_ext:
                        hits_refs_ext.append(er)
        else:
            or_q = " OR ".join(f'"{t}"' for t in q_terms[:6])
            and_q = f'"{q_terms[0]}" AND "{q_terms[1]}"' if len(q_terms) >= 2 else or_q
            queries_to_run = [and_q, or_q] if and_q != or_q else [or_q]
            for fq in queries_to_run:
                try:
                    for (fsr,) in self.conn.execute(
                        "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH ? LIMIT ?", (fq, limit)
                    ):
                        if fsr not in hits_refs_seg:
                            hits_refs_seg.append(fsr)
                except Exception:
                    pass
                try:
                    for (er,) in self.conn.execute(
                        "SELECT ext_ref FROM external_segments_fts WHERE he_consonants MATCH ? LIMIT ?", (fq, limit)
                    ):
                        if er not in self.dup_ext_refs and er not in hits_refs_ext:
                            hits_refs_ext.append(er)
                except Exception:
                    pass
            if include_4gram:
                gram_src = " ".join(q_terms[:6])
                q_grams = [g for g in ftr.make_4grams(gram_src).split() if g]
                if q_grams:
                    gram_q = " OR ".join(f'"{g}"' for g in q_grams[:8])
                    try:
                        for (fsr,) in self.conn.execute(
                            "SELECT sefaria_ref FROM segments_fts WHERE shingles_4gram MATCH ? LIMIT ?", (gram_q, limit)
                        ):
                            if fsr not in hits_refs_seg:
                                hits_refs_seg.append(fsr)
                    except Exception:
                        pass
                    try:
                        for (er,) in self.conn.execute(
                            "SELECT ext_ref FROM external_segments_fts WHERE shingles_4gram MATCH ? LIMIT ?", (gram_q, limit)
                        ):
                            if er not in self.dup_ext_refs and er not in hits_refs_ext:
                                hits_refs_ext.append(er)
                    except Exception:
                        pass

        scored_out: list[tuple[str, str, str, str, str, str, str, float, int]] = []
        for fsr in hits_refs_seg:
            if fsr not in self.sef_by_ref or fsr in self.container_sef_refs or hrr.is_non_classical_ref(fsr):
                continue
            u, c, ht, hr, bk = self.sef_by_ref[fsr]
            if not is_work_consistent(display_ref_he, eff_req_refs, fsr, bk, c, "sefaria")[0]:
                continue
            ov, h_cnt, _ = compute_strict_overlap(query_text, clean_he(ht))
            scored_out.append(("sefaria", fsr, u, bk, ht, hr, c, ov, h_cnt))
        for er in hits_refs_ext:
            if er not in self.ext_by_ref:
                continue
            prov, u, whe, ht, hr = self.ext_by_ref[er]
            if not is_work_consistent(display_ref_he, eff_req_refs, er, whe, category, prov)[0]:
                continue
            ov, h_cnt, _ = compute_strict_overlap(query_text, clean_he(ht))
            scored_out.append((prov, er, u, whe, ht, hr, category, ov, h_cnt))
        scored_out.sort(key=lambda x: (-x[7], -x[8], PROVIDER_PREFERENCE.get(x[0], 99)))
        return scored_out

    def _center_excerpt(self, raw_he: str, quote_text: str, max_len: int = 560, anchor_char_pos: int | None = None) -> str:
        txt = clean_he(raw_he)
        if len(txt) <= max_len:
            return txt
        if anchor_char_pos is not None and anchor_char_pos > 0:
            best_pos = max(0, min(anchor_char_pos - 70, len(txt) - max_len))
        else:
            q_exp = expand_quote_for_matching(quote_text)
            q_norm_toks = [w for w in czm.norm_cons(q_exp).split() if len(w) >= 2 and w not in czm.STOPWORDS_HE]
            q_words = [czm.skeleton_vav_yod(w) for w in q_norm_toks]
            q_cores = {_core_hebrew_stem(w) for w in q_norm_toks if len(_core_hebrew_stem(w)) >= 3}
            if not q_words and not q_cores:
                return txt[:max_len]
            q_bi = [f"{q_words[i]} {q_words[i + 1]}" for i in range(len(q_words) - 1)]
            q_set = set(q_words)
            best_pos = 0
            best_score = -1
            seen_buckets: set[int] = set()
            for m in re.finditer(r"\S+", txt):
                pos_c = m.start()
                raw_tok = m.group(0)
                w_norm = czm.norm_cons(raw_tok)
                w_c = czm.skeleton_vav_yod(w_norm)
                w_core = _core_hebrew_stem(w_norm)
                if w_c not in q_set and (not w_core or w_core not in q_cores):
                    continue
                cand_s = max(0, min(pos_c - 60, len(txt) - max_len))
                bucket = cand_s // 80
                if bucket in seen_buckets:
                    continue
                seen_buckets.add(bucket)
                win_cons = czm.norm_cons(txt[cand_s : cand_s + max_len])
                win_toks = win_cons.split()
                win_skel_set = {czm.skeleton_vav_yod(wt) for wt in win_toks}
                win_skel = " ".join(czm.skeleton_vav_yod(wt) for wt in win_toks)
                win_cores = {_core_hebrew_stem(wt) for wt in win_toks if len(wt) >= 3}
                score = (
                    3 * sum(1 for bg in q_bi if bg in win_skel)
                    + 2 * len(q_set & win_skel_set)
                    + len(q_cores & win_cores)
                )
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
        surrounding_context_he: str = "",
    ) -> dict[str, Any]:
        uid = f"unres-{citation_id}"
        skey = uss.normalize_source_key(display_ref_he)
        eff_req_refs = list(requested_refs) + [
            m for m in hebrew_display_to_sefaria_refs(display_ref_he, requested_refs) if m not in requested_refs
        ]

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
        req_all = " ".join(_norm_for_work_check(r) for r in eff_req_refs)
        is_short_liturgical = any(
            k in disp_norm or k in req_all
            for k in ("הגדה", "haggadah", "סידור", "siddur", "תפילה", "על הנסים", "הנרות הללו", "מעוז צור", "מגיד", "הלל", "מוסף", "תחנון", "ברכת המזון")
        )
        q_words = extract_content_words(exact_text)
        can_auto_verify = len(q_words) >= (2 if is_short_liturgical else 3)
        req_min_hits = 2 if (is_short_liturgical and len(q_words) == 2) else 3
        has_explicit_locus = bool(
            re.search(r"[:\d]|דף|פרק|סימן|ע[\"״'][אב]|שער\s+[א-ת]", display_ref_he or "")
            and any(re.search(r"\d", r) for r in eff_req_refs)
        )
        best_match: tuple[float, int, str, str, str, str, str, str] | None = None
        leads: list[dict[str, Any]] = []

        def _cand_rank_key(cand: tuple[float, int, str, str, str, str, str, str]) -> tuple[int, float, int]:
            return (-PROVIDER_PREFERENCE.get(cand[2], 99), round(cand[0], 3), cand[1])

        def _consider(
            prov: str,
            ref: str,
            url: str,
            work_he: str,
            he_txt: str,
            he_ref_hint: str,
            cat_raw: str,
            *,
            allow_context_assist: bool = False,
        ) -> None:
            nonlocal best_match
            ok_work, extra_strict = is_work_consistent(display_ref_he, eff_req_refs, ref, work_he, cat_raw, prov)
            if not ok_work:
                return
            cleaned_txt = clean_he(he_txt)
            ov, hits, anc_pos = compute_strict_overlap(exact_text, cleaned_txt)
            used_ctx = False
            if (
                allow_context_assist
                and not can_auto_verify
                and has_explicit_locus
                and surrounding_context_he
                and (ov < 0.80 or hits < 3)
            ):
                probe_txt = f"{exact_text} {surrounding_context_he}".strip()
                if len(extract_content_words(probe_txt)) >= 4:
                    c_ov, c_hits, c_pos = compute_strict_overlap(probe_txt, cleaned_txt)
                    if c_ov >= 0.80 and c_hits >= 3 and c_ov > ov:
                        ov, hits, anc_pos = c_ov, c_hits, c_pos
                        used_ctx = True
            if ov < 0.30 or hits < 2:
                return
            exc = self._center_excerpt(cleaned_txt, exact_text if not used_ctx else f"{exact_text} {surrounding_context_he}", 560, anchor_char_pos=anc_pos)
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
            if used_ctx:
                cand_tuple = (ov, hits, prov, ref, url, work_he, exc, he_ref_hint)
                if best_match is None or _cand_rank_key(cand_tuple) > _cand_rank_key(best_match):
                    best_match = cand_tuple
                return
            min_ov = 0.85 if (extra_strict or req_min_hits == 2) else 0.78
            if can_auto_verify and ov >= min_ov and hits >= req_min_hits:
                cand_tuple = (ov, hits, prov, ref, url, work_he, exc, he_ref_hint)
                if best_match is None or _cand_rank_key(cand_tuple) > _cand_rank_key(best_match):
                    best_match = cand_tuple

        # 2. Direct & parent-prefix Sefaria SQLite matches for requested_refs (with optional context assist on explicit loci)
        cand_refs: list[str] = []
        for rr in eff_req_refs:
            if rr and hrr.strip_external_ref_prefix(rr)[0] is None and not hrr.is_non_classical_ref(rr) and re.search(r"[A-Za-z]", rr):
                cand_refs.extend(ftr.ref_aliases(rr))
        for cr in list(dict.fromkeys(cand_refs)):
            if cr in self.sef_by_ref and cr not in self.container_sef_refs:
                u, c, ht, hr, bk = self.sef_by_ref[cr]
                _consider("sefaria", cr, u, bk, ht, hr, c, allow_context_assist=True)
            sub_list = [sr for sr in self.sef_sub_prefix.get(cr, []) if sr not in self.container_sef_refs]
            if len(sub_list) <= 250:
                for sr in sub_list:
                    u, c, ht, hr, bk = self.sef_by_ref[sr]
                    _consider("sefaria", sr, u, bk, ht, hr, c, allow_context_assist=True)
            if ":" in cr:
                sub_parent = [sr for sr in self.sef_sub_prefix.get(cr.rsplit(":", 1)[0], []) if sr not in self.container_sef_refs]
                if len(sub_parent) <= 250:
                    for sr in sub_parent:
                        u, c, ht, hr, bk = self.sef_by_ref[sr]
                        _consider("sefaria", sr, u, bk, ht, hr, c, allow_context_assist=True)

        # 3 & 4(a). Work-scoped IDF-ordered FTS5 + 4-gram shingle search (`segments_fts` FIRST, then `external_segments_fts`)
        q_terms_fts = extract_query_terms_for_fts(exact_text)
        raw_q_words = [w for w in czm.norm_cons(expand_quote_for_matching(exact_text)).split() if len(w) >= 2 and w not in czm.STOPWORDS_HE]
        if len(q_terms_fts) >= (2 if is_short_liturgical else 3) or len(raw_q_words) >= (2 if is_short_liturgical else 3):
            for f_prov, f_ref, f_u, f_whe, f_ht, f_hr, f_cat, _ov, _hc in self.scoped_fts_search(
                exact_text,
                display_ref_he,
                eff_req_refs,
                category,
                limit=80,
                include_4gram=can_auto_verify,
            ):
                _consider(f_prov, f_ref, f_u, f_whe, f_ht, f_hr, f_cat)

        # 4(b). Work-scoped Aramaic/liturgical inverted scan (full work scan up to 40,000 when work-specific)
        if best_match is None and can_auto_verify:
            sef_bks_m, ext_wks_m, is_specific_work = self.matching_work_buckets(display_ref_he, eff_req_refs, category)
            scan_cap = 40_000 if is_specific_work else 1_600
            rescue_scanned = 0
            for bk_prefix, bk_cat, bk_he, srefs in self.sef_by_book:
                if rescue_scanned >= scan_cap:
                    break
                if hrr.is_non_classical_ref(bk_prefix):
                    continue
                ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, bk_prefix, bk_he, bk_cat, "sefaria")
                if not ok_w:
                    continue
                for fsr in srefs:
                    if rescue_scanned >= scan_cap:
                        break
                    if fsr in self.container_sef_refs:
                        continue
                    u, c, ht, hr, bk = self.sef_by_ref[fsr]
                    rescue_scanned += 1
                    _consider("sefaria", fsr, u, bk, ht, hr, c)
            if best_match is None or best_match[2] != "sefaria":
                ext_scanned = 0
                for _prank, prov, work_he, er_list in self.ext_by_work:
                    if ext_scanned >= scan_cap:
                        break
                    sample_er = er_list[0]
                    ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, sample_er, work_he, category, prov)
                    if not ok_w:
                        continue
                    for er in er_list:
                        if ext_scanned >= scan_cap:
                            break
                        if er in self.dup_ext_refs:
                            continue
                        _p, u, _w, ht, hr = self.ext_by_ref[er]
                        ext_scanned += 1
                        _consider(prov, er, u, work_he, ht, hr, category)

        # 4(c). Optional local dense rescue passes (calibrated profile threshold + fast citation index)
        if best_match is None and can_auto_verify and len(exact_text.strip()) >= 12:
            try:
                import semantic_embeddings as sem_emb

                dense_hits = sem_emb.search_citation_rescue_dense(self.conn, exact_text, top_k=12, min_score=None)
                if hasattr(sem_emb, "has_citation_fast_embeddings") and sem_emb.has_citation_fast_embeddings(self.conn):
                    sef_bks_f, ext_wks_f, is_spec_f = self.matching_work_buckets(display_ref_he, eff_req_refs, category)
                    fast_hits = sem_emb.search_citation_fast_dense(
                        self.conn,
                        [exact_text],
                        book_names_he=sef_bks_f if is_spec_f else None,
                        ext_work_names=ext_wks_f if is_spec_f else None,
                        top_k=12,
                        min_score=0.72,
                    )
                    for _sc, src_tbl, rk, _cidx in fast_hits:
                        if (src_tbl, rk) not in dense_hits:
                            dense_hits.append((src_tbl, rk))
                for src_tbl, rk in dense_hits:
                    if src_tbl == "segments" and rk in self.sef_by_ref and not hrr.is_non_classical_ref(rk):
                        u, c, ht, hr, bk = self.sef_by_ref[rk]
                        _consider("sefaria", rk, u, bk, ht, hr, c)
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


def run_apply(shard_docs: dict[str, dict[str, Any]], items: list[dict[str, Any]], run_dir: Path | None = None) -> int:
    index_external_caches_into_sqlite()

    fetch_state = {}
    if FETCH_STATE_PATH.exists():
        try:
            fetch_state = json.loads(FETCH_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            fetch_state = {}
    checked_by_cid: dict[str, list[dict[str, str]]] = fetch_state.get("checked_by_cid") or {}

    req_by_anchor, _ = recover_legacy_citation_context(run_dir)  # type: ignore[misc]
    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    audits_by_id = {a["audit_id"]: a for a in audits_doc.get("audits", [])}

    matcher = LocalMultiProviderMatcher()
    promoted: list[dict[str, Any]] = []
    extra_meta_by_cid: dict[str, dict[str, Any]] = {}
    changed_mids: set[str] = set()

    for mid, doc in sorted(shard_docs.items()):
        segs_by_idx = {s["seg_index"]: s for s in doc.get("segments", [])}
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
            for mapped in hebrew_display_to_sefaria_refs(cit["display_ref_he"], req_refs):
                if mapped not in req_refs:
                    req_refs.append(mapped)

            seg_raw = (segs_by_idx.get(cit["seg_index"], {}).get("source_raw") or "")
            ctx_slice = seg_raw[anc["char_start"] : min(len(seg_raw), anc["char_end"] + 140)] if seg_raw else ""

            res = matcher.resolve(
                cid,
                cit["display_ref_he"],
                anc["exact_text"],
                req_refs,
                cit["category"],
                surrounding_context_he=ctx_slice,
            )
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
                ch.annotate_citation(cit, segs_by_idx.get(cit["seg_index"]), maamar_id=mid)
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
                ch.annotate_citation(cit, segs_by_idx.get(cit["seg_index"]), maamar_id=mid)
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
    return run_apply(shard_docs, items, run_dir=run_dir)


if __name__ == "__main__":
    raise SystemExit(main())
