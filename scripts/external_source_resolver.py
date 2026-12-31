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
import atexit
from contextlib import ExitStack
import csv
import hashlib
import html
import io
import json
import math
import os
import re
import sqlite3
import sys
import urllib.parse
import zipfile
import zlib
from collections import Counter
from datetime import datetime, timezone
import functools
from pathlib import Path
from typing import Any

import mwparserfromhell

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_highlighter as ch
import citation_zone_matcher as czm
import fetch_tanach_and_refs as ftr
import hebrew_ref_resolver as hrr
import source_license_resolver as slr
import unresolved_sources_store as uss
from smlib import citation_matcher as cm
from smlib import hebrew_norm as hn
from smlib import hebrew_ref_data as hrd
from smlib import net
from smlib import work_matcher as wm
from smlib.adaptive_learning import (
    DEFAULT_LEARNING_PATH,
    AdaptiveLearningStore,
    get_cached_learning_store,
    resolve_learning_path,
)
from smlib.audits_store import load_audits_doc
from smlib.blind import gate
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.hebrew_text import clean_he, trim_word_boundary
from smlib.schemas import JsonObject, ExternalResolutionFeedback, extract_run_maamar_ids, resolve_run_scope
from smlib.io import (
    atomic_write_json,
    atomic_write_text,
    bump_sqlite_corpus_epoch,
    ensure_sefaria_indexes,
    fast_loads,
    hashed_slug,
    is_external_content_fts,
    open_sqlite,
    ref_or_descendant_in_segments,
    sql_prefix_range,
)
from smlib.logging_utils import SkipCounter, get_logger
from smlib.parallel import resolve_worker_count, run_named_tasks, run_process_map, run_thread_map
from smlib.watchdog import ProgressWatchdog
from smlib.works_registry import get_works_registry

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

_ANTI_BOT_MARKERS = (
    "g-recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "cf-browser-verification",
    "verify you are human",
    "enable cookies and reload",
    "checking your browser before accessing",
)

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
    "מלחמת השם על שבת ט׳ ע״ב": ['מלחמת השם (רמב"ן)/שבת'],
    'חידושי הר"ן על שבת כ״ב ע״ב': ['חידושי הר"ן על שבת כ״ב ע״ב', 'חידושי הר"ן/שבת'],
    'ריטב"א על שבת כ״א ע״ב': ['חידושי הריטב"א על שבת', 'ריטב"א/שבת'],
    "שאגת אריה נ״ג": ["שאגת אריה נג", 'שו"ת שאגת אריה'],
    'ב"ח, אורח חיים תר״ע': ["בית חדש על אורח חיים תרע", 'ב"ח/אורח חיים'],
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

_REG_ESR = get_works_registry()

PROVIDER_PREFIX_MAP = _REG_ESR.get_provider_prefix_map()

PROVIDER_PREFERENCE: dict[str, int] = {
    "sefaria": 0,
    **_REG_ESR.get_provider_resolution_ranks(),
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
    'ב"ח, אורח חיים תר״ע': ['ב"ח/אורח חיים', 'ב"ח'],
    'ב"ח': ['ב"ח/אורח חיים', 'ב"ח'],
    "דרישה, יורה דעה רס״ה": ["דרישה/יורה דעה", "דרישה"],
    "דרישה": ["דרישה/יורה דעה", "דרישה"],
    'ריטב"א על שבת כ״א ע״ב': ['ריטב"א/שבת', 'ריטב"א'],
    'ריטב"א': ['ריטב"א/שבת', 'ריטב"א'],
    'רמב"ם, הלכות חובל ומזיק ז׳:ז׳': ['רמב"ם/חובל ומזיק', 'רמב"ם'],
    'ספר מצוות גדול (סמ"ג), הלכות חנוכה': ["ספר מצוות גדול/עשין", "ספר מצוות גדול/מצוות עשה", "ספר מצוות גדול"],
    'ספר מצוות גדול (סמ"ג)': ["ספר מצוות גדול/עשין", "ספר מצוות גדול/מצוות עשה", "ספר מצוות גדול"],
}


safe_slug = functools.partial(hashed_slug, max_len=64, empty_prefix="item")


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
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            OSError,
            EOFError,
            ValueError,
            RuntimeError,
            NotImplementedError,
        ) as e:
            log.warning("Unreadable Dicta archive %s: %s", url, e)
            SKIPS.add("dicta_bad_zip", example=url)
            return status, ""
    return status, raw_bytes.decode("utf-8-sig", errors="replace")[:4_000_000]


http_post_json = functools.partial(
    net.http_post_status_json,
    headers=dict(HEADERS),
    rate_limiter=RATE_LIMITER,
    max_retries=HTTP_MAX_RETRIES,
    retry_non_idempotent=True,
)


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


_CONTENT_TPL_NAMES = frozenset(
    {
        "ממ",
        "מרכז",
        "מודגש",
        "הדגשה",
        "ציטוט",
        "שיר",
        "פיוט",
        "שורה",
        "בית",
        "טור",
        "קטע",
        "טקסט",
        "פסוק",
        "ציטוטון",
        "מסגרת",
        'הג"ה',
        "קטן",
        "יישור לשמאל",
        "יישור לימין",
    }
)
_CONTENT_TPL_RE = re.compile(r"\{\{(?:" + "|".join(_CONTENT_TPL_NAMES) + r")\|([^{}]+)\}\}")


def _unwrap_content_template(m: re.Match[str]) -> str:
    parts: list[str] = []
    for raw_part in m.group(1).split("|"):
        p = raw_part.strip()
        if not p:
            continue
        if "=" in p and not p.startswith("http"):
            k, v = p.split("=", 1)
            if len(k.strip()) <= 24:
                p = v.strip()
        if p:
            parts.append(p)
    return "\n".join(parts)


def _extract_tpl_text_mw(tpl: Any) -> str:
    parts: list[str] = []
    for param in tpl.params:
        val_s = clean_wikitext(str(param.value)).strip()
        if not val_s:
            continue
        if param.showkey:
            key_s = str(param.name).strip()
            if len(key_s) > 24 and not val_s:
                continue
        parts.append(val_s)
    return "\n".join(parts)


def _strip_mediawiki_plaintext_chrome(text: str) -> str:
    """Strip MediaWiki headings, edit buttons, and Wikisource commentary footers from plain text."""
    s = html.unescape(text or "").replace("'''", "").replace("''", "")
    s = re.sub(r"\[\s*עריכה\s*\]", " ", s)
    s = re.sub(r"(?m)^[ \t]*מפרשים:[^\n]*\|[^\n]*$", " ", s)
    s = re.sub(r"מפרשים:\s*[^=\n]*\|[^=\n]*(?=\s*==|$)", " ", s)
    s = re.sub(r"={2,}\s*([^=\n]+?)\s*={2,}", r"\1", s)
    s = re.sub(r"^=+\s*|\s*=+$", " ", s, flags=re.MULTILINE)
    s = re.sub(r"={2,}", " ", s)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _clean_wikitext_regex_fallback(wt: str) -> str:
    s = wt or ""
    s = re.sub(r"<noinclude>.*?</noinclude>", " ", s, flags=re.DOTALL)
    s = re.sub(r"<ref[^>]*>.*?</ref>", " ", s, flags=re.DOTALL)
    s = re.sub(r"</?poem[^>]*>|<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\[\[(?:קטגוריה|Category):[^\]]+\]\]", " ", s)
    s = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    for _ in range(3):
        nxt = _CONTENT_TPL_RE.sub(_unwrap_content_template, s)
        if nxt == s:
            break
        s = nxt
    for _ in range(3):
        s = re.sub(r"\{\{[^{}]*\}\}", " ", s)
    return _strip_mediawiki_plaintext_chrome(s)


def clean_wikitext(wt: str) -> str:
    """Strip MediaWiki chrome via `mwparserfromhell` while preserving `<poem>` and quote templates."""
    raw = wt or ""
    if not raw.strip():
        return ""
    try:
        code = mwparserfromhell.parse(raw)
        for tag in list(code.filter_tags(recursive=True)):
            tname = str(tag.tag).strip().lower()
            if tname in ("noinclude", "ref"):
                try:
                    code.remove(tag)
                except ValueError:
                    pass
            elif tname == "poem":
                inner = clean_wikitext(str(tag.contents or ""))
                try:
                    code.replace(tag, f"\n{inner}\n")
                except ValueError:
                    pass
            elif tname == "br":
                try:
                    code.replace(tag, "\n")
                except ValueError:
                    pass
        for wl in list(code.filter_wikilinks(recursive=True)):
            title_s = str(wl.title).strip()
            if title_s.startswith(("קטגוריה:", "Category:", "category:")):
                try:
                    code.remove(wl)
                except ValueError:
                    pass
        for tpl in list(code.filter_templates(recursive=True)):
            tname = str(tpl.name).strip()
            if tname in _CONTENT_TPL_NAMES:
                rep = _extract_tpl_text_mw(tpl)
                try:
                    code.replace(tpl, rep)
                except ValueError:
                    pass
            else:
                try:
                    code.remove(tpl)
                except ValueError:
                    pass
        s = code.strip_code(normalize=True, collapse=False)
        s = HTML_RE.sub(" ", s)
        return _strip_mediawiki_plaintext_chrome(s)
    except Exception as exc:
        SKIPS.add("clean_wikitext_fallback", example=str(exc))
        return _clean_wikitext_regex_fallback(raw)


def expand_piotrkow_contractions(text: str) -> str:
    """Expand Piotrkow printed geresh contractions (e.g. `הי'`, `שיהי'`, `אפי'`) safely."""
    return hn.expand_piotrkow_contractions(text)


def strip_hebrew_proclitic_stem(word: str) -> str:
    """Lightweight consonant stemmer stripping proclitics (`ושבהלכמ`) and Aramaic/Hebrew suffixes."""
    return hn.stem_hebrew_word(word, skeleton=False)


def _core_hebrew_stem(word: str) -> str:
    """Return >=3-char consonantal root/stem stripping proclitics, verbal prefixes, and suffixes."""
    return hn.core_hebrew_stem(word)


def expand_quote_for_matching(exact_text: str) -> str:
    """Strip common citation introducers/trailers and expand classical Rabbinic acronyms."""
    return cm.expand_quote_for_matching(exact_text)


def extract_content_words(text: str, *, strip_author_cues: bool = False) -> list[str]:
    return cm.extract_content_words(text, strip_author_cues=strip_author_cues)


def extract_query_terms_for_fts(text: str) -> list[str]:
    """Extract clean non-author content words (preserving proclitics stripped in fallback) for FTS queries."""
    return cm.extract_query_terms_for_fts(text)


def extract_directional_claim_window(
    exact_text: str,
    surrounding_context_he: str,
    step_summary_he: str = "",
) -> list[str]:
    return cm.extract_directional_claim_window(exact_text, surrounding_context_he, step_summary_he)


def compute_strict_overlap(quote_text: str, candidate_he: str) -> tuple[float, int, int]:
    return cm.compute_strict_overlap(quote_text, candidate_he)


def ensure_external_tables(conn: sqlite3.Connection) -> None:
    from smlib.io import ensure_external_content_fts_schema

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
        """
    )
    ensure_external_content_fts_schema(conn, rebuild_if_migrated=True)


def _norm_for_work_check(s: str) -> str:
    return (s or "").replace("״", '"').replace("׳", "'").strip().lower()


def _strip_quotes(s: str) -> str:
    return re.sub(r"[\"'״׳()\[\]]+", "", (s or "")).strip().lower()


def parse_hebrew_gematria(tok: str) -> int | None:
    """Parse a Hebrew numeral string (`כ\"א`, `ל״ד`, `רס״ה`) to an integer in `1..1000`."""
    return hn.parse_hebrew_gematria(tok, max_val=1000)


def repair_malformed_sefaria_refs(display_ref_he: str, requested_refs: list[str] | None = None) -> list[str]:
    return wm.repair_malformed_sefaria_refs(display_ref_he, requested_refs)


def hebrew_display_to_sefaria_refs(display_ref_he: str, requested_refs: list[str] | None = None) -> list[str]:
    """Translate Hebrew citation display labels or Hebrew `requested_refs` into Sefaria English candidates."""
    return wm.hebrew_display_to_sefaria_refs(display_ref_he, requested_refs)


def is_work_consistent(
    display_ref_he: str,
    requested_refs: list[str],
    cand_ref: str,
    cand_work_he: str,
    cand_cat: str,
    cand_provider: str,
) -> tuple[bool, bool]:
    """Validate that candidate source genuinely belongs to the cited work/tradition."""
    return wm.is_work_consistent(display_ref_he, requested_refs, cand_ref, cand_work_he, cand_cat, cand_provider)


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


def recover_legacy_citation_context(
    run_dir: Path | None = None,
) -> tuple[dict[tuple[str, int, int, int], list[str]], dict[str, str]]:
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
                        if sr and not _REG_ESR.is_external_ref(sr):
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
    return req_by_anchor, vag_notes


def collect_target_items_from_corpus(
    run_dir: Path | None = None,
) -> tuple[dict[str, JsonObject], list[JsonObject]]:
    """Scan shards (optionally scoped to `run_dir`) for all unavailable/placeholder citations."""
    scoped_mids: set[str] | None = None
    if run_dir:
        det_p = run_dir / "deterministic_packets.json"
        if det_p.exists():
            scoped_mids = {p["maamar_id"] for p in json.loads(det_p.read_text(encoding="utf-8")) if p.get("maamar_id")}

    req_by_anchor, _ = recover_legacy_citation_context(run_dir)
    shard_docs: dict[str, JsonObject] = {}
    items: list[JsonObject] = []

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


def _mw_page_exists(pid: Any, pinfo: JsonObject) -> bool:
    """True for a real page in a MediaWiki `query.pages` map (missing/invalid pages carry negative
    ids -1, -2, ... in formatversion=1 and a `missing` / `invalid` key)."""
    if not isinstance(pinfo, dict) or "missing" in pinfo or "invalid" in pinfo:
        return False
    try:
        return int(pid) > 0
    except (TypeError, ValueError):
        return True


def _mw_page_missing(pid: Any, pinfo: JsonObject) -> bool:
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


def _mw_title_resolver(query: JsonObject):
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


def _is_stale_wikisource_cache(cached: JsonObject) -> bool:
    """True when a Wikisource page cache entry is legacy pre-v2 short text or an unresolved redirect stub."""
    txt = str(cached.get("text") or "")
    stripped = txt.lstrip()
    if stripped.startswith(("#REDIRECT", "#redirect", "#הפניה", "הפניה [[")):
        return True
    return int(cached.get("clean_v") or 0) < 2 and len(txt) < 250


def _fetch_wikisource_page(title: str) -> JsonObject | None:
    WIKI_DIR.mkdir(parents=True, exist_ok=True)
    cpath = WIKI_DIR / f"page_{safe_slug(title)}.json"
    cached = _read_json_cache(cpath, "wikisource_cache_unreadable")
    if isinstance(cached, dict):
        # Refresh legacy pre-v2 short caches and stale redirect stubs.
        if not _is_stale_wikisource_cache(cached):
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
            canon_url = (
                pinfo.get("fullurl")
                or f"https://he.wikisource.org/wiki/{urllib.parse.quote(canon_title.replace(' ', '_'))}"
            )
            page_text = _strip_mediawiki_plaintext_chrome(pinfo.get("extract") or "")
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
                else:
                    # Page exists but content was omitted or revisions empty: not definitive.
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
    if isinstance(cached, list):
        return [str(x) for x in cached if str(x).strip()]
    if cached is not _CACHE_MISS:
        SKIPS.add("wikisource_search_cache_bad_shape", example=str(cpath))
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
        all_rows = data["query"].get("allpages") or []
        truncated_by_max = False
        for row in all_rows:
            if len(titles) >= max_pages:
                truncated_by_max = True
                break
            t = (row.get("title") or "").strip()
            if t:
                titles.append(t)
        if truncated_by_max:
            break
        cont = (data.get("continue") or {}).get("apcontinue")
        if not cont:
            exhausted = True
            break
        apcontinue = str(cont)
    if not failed and (exhausted or len(titles) >= max_pages):
        atomic_write_json(cpath, {"titles": titles, "exhausted": exhausted}, indent=None)
    return titles


def _fetch_wikisource_pages_batch(titles: list[str]) -> list[JsonObject]:
    """Batch-fetch Wikisource subpages via MediaWiki revisions (`clean_wikitext`)."""
    WIKI_DIR.mkdir(parents=True, exist_ok=True)
    results: list[JsonObject] = []
    to_fetch: list[str] = []
    for t in titles:
        t_c = (t or "").strip()
        if not t_c:
            continue
        cpath = WIKI_DIR / f"page_{safe_slug(t_c)}.json"
        cached = _read_json_cache(cpath, "wikisource_page_cache_unreadable")
        if isinstance(cached, dict) and not _is_stale_wikisource_cache(cached):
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
        by_canon: dict[str, JsonObject] = {}
        missing_titles: set[str] = set()
        for pid, pinfo in (query.get("pages") or {}).items():
            if not isinstance(pinfo, dict):
                continue
            ct = (pinfo.get("title") or "").strip()
            if not _mw_page_exists(pid, pinfo):
                if ct and _mw_page_missing(pid, pinfo):
                    missing_titles.add(ct)
                continue
            revs = pinfo.get("revisions") or []
            if "revisions" not in pinfo or not revs:
                SKIPS.add("wikisource_empty_revisions", example=ct or str(pid))
                continue
            wt = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or ""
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
    legacy plain-list caches are still honored when they satisfy `max_pages`.
    """
    JEWISHBOOKS_DIR.mkdir(parents=True, exist_ok=True)
    cpath = JEWISHBOOKS_DIR / f"subpages_{safe_slug(root_title)}.json"
    cached = _read_json_cache(cpath, "jewishbooks_subpages_cache_unreadable")
    if isinstance(cached, list) and len(cached) >= max_pages:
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
        all_rows = data["query"].get("allpages") or []
        truncated_by_max = False
        for row in all_rows:
            if len(titles) >= max_pages:
                truncated_by_max = True
                break
            t = (row.get("title") or "").strip()
            if t:
                titles.append(t)
        if truncated_by_max:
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


def _fetch_jewishbooks_pages_batch(titles: list[str]) -> list[JsonObject]:
    """Fetch and cache a list of wiki.jewishbooks.org.il pages in batches of 25 via MediaWiki revisions.

    Requested titles are mapped to canonical titles via `query.normalized` + `query.redirects`.
    An empty negative marker is written only for titles MediaWiki lists as missing in a
    successful response; failed chunks and pages whose content/revisions were omitted write nothing.
    """
    JEWISHBOOKS_DIR.mkdir(parents=True, exist_ok=True)
    results: list[JsonObject] = []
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
        by_canon: dict[str, JsonObject] = {}
        missing_titles: set[str] = set()
        for pid, pinfo in pages.items():
            if not isinstance(pinfo, dict):
                continue
            canon_title = (pinfo.get("title") or "").strip()
            if not _mw_page_exists(pid, pinfo):
                if canon_title and _mw_page_missing(pid, pinfo):
                    missing_titles.add(canon_title)
                continue
            revs = pinfo.get("revisions") or []
            if "revisions" not in pinfo or not revs:
                # Content omitted or empty revisions: not definitive, don't cache.
                SKIPS.add("jewishbooks_content_omitted", example=canon_title or str(pid))
                continue
            canon_url = (
                pinfo.get("fullurl")
                or f"https://wiki.jewishbooks.org.il/mediawiki/wiki/{urllib.parse.quote(canon_title.replace(' ', '_'))}"
            )
            wt = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or ""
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
    if isinstance(cached, list):
        return [str(x) for x in cached if str(x).strip()]
    if cached is not _CACHE_MISS:
        SKIPS.add("jewishbooks_search_cache_bad_shape", example=str(cpath))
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


def _fetch_dicta_catalog() -> list[JsonObject]:
    CATALOGS_DIR.mkdir(parents=True, exist_ok=True)
    cpath = CATALOGS_DIR / "dicta_books.json"
    if cpath.exists():
        try:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
            if isinstance(data, dict) and data.get("books"):
                return list(data["books"])
        except (OSError, ValueError) as e:
            SKIPS.add("dicta_catalog_cache_unreadable", example=f"{cpath}: {e}")
    for branch in ("main", "master"):
        st, data = http_get_json_or_text(
            f"https://raw.githubusercontent.com/Dicta-Israel-Center-for-Text-Analysis/Dicta-Library-Download/{branch}/books.json"
        )
        if st == 200 and data and not (isinstance(data, dict) and "error" in data):
            if isinstance(data, list):
                atomic_write_json(cpath, data, indent=None)
                return data
            if isinstance(data, dict) and isinstance(data.get("books"), list):
                atomic_write_json(cpath, data, indent=None)
                return data["books"]
    return []


def _fetch_otzaria_catalog() -> list[JsonObject]:
    CATALOGS_DIR.mkdir(parents=True, exist_ok=True)
    cpath = CATALOGS_DIR / "otzaria_catalog.json"
    if cpath.exists():
        try:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except (OSError, ValueError) as e:
            SKIPS.add("otzaria_catalog_cache_unreadable", example=f"{cpath}: {e}")

    entries: list[JsonObject] = []
    for owner in ("Otzaria", "Sivan22"):
        for branch in ("main", "master"):
            st, tree = http_get_json_or_text(
                f"https://api.github.com/repos/{owner}/otzaria-library/git/trees/{branch}?recursive=1"
            )
            if st == 200 and isinstance(tree, dict) and isinstance(tree.get("tree"), list):
                is_truncated = bool(tree.get("truncated"))
                if is_truncated:
                    log.warning(
                        "GitHub Otzaria tree for %s/%s was truncated; skipping complete-catalog cache.", owner, branch
                    )
                    SKIPS.add("github_tree_truncated", example=f"{owner}/otzaria-library:{branch}")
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
                    if not is_truncated:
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
    s = re.sub(
        r"<(?:script|style|nav|header|footer)[^>]*>.*?</(?:script|style|nav|header|footer)>",
        " ",
        raw_html or "",
        flags=re.IGNORECASE | re.DOTALL,
    )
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
    tree_items: list[JsonObject] = []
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
                    is_truncated = bool(data.get("truncated"))
                    if is_truncated:
                        log.warning(
                            "GitHub OpenSiddur tree for %s/%s was truncated; skipping complete-tree cache.", repo, br
                        )
                        SKIPS.add("github_tree_truncated", example=f"{repo}:{br}")
                    for it in data["tree"]:
                        p = it.get("path") or ""
                        if it.get("type") == "blob" and p.endswith((".xml", ".txt", ".html")):
                            tree_items.append({"repo": repo, "branch": br, "path": p, "title": Path(p).stem})
                    if tree_items:
                        if not is_truncated:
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
        res = net.http_get_bytes(
            cu, headers={**HEADERS, "Accept": "text/html, */*"}, timeout=25, max_retries=2, rate_limiter=RATE_LIMITER
        )
        if not res.ok or not isinstance(res.data, (bytes, bytearray)):
            continue
        raw_b = bytes(res.data)
        dec = "windows-1255" if b"1255" in raw_b[:1500].lower() else "utf-8"
        try:
            html_txt = raw_b.decode(dec, errors="replace")
        except (LookupError, UnicodeDecodeError) as e:
            SKIPS.add("daat_decode_fallback", example=f"{cu}: {e}")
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
                atomic_write_json(
                    dest, {"title": "אור תורה למגיד ממעזריטש", "url": link, "text": cleaned[:500_000]}, indent=None
                )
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
    if 'רמב"ן' in disp or "ramban" in req_all:
        return ["Tanakh/Rishonim on Tanakh/Ramban"]
    if 'מהר"ל' in disp or "נר מצוה" in disp or "נצח ישראל" in disp or "גבורות" in disp:
        return ["Jewish Thought/Maharal"]
    if "תחנון" in disp or "מוסף" in disp or "סידור" in disp or "siddur" in req_all:
        return ["Liturgy/Siddur"]
    return []


def run_fetch_only(items: list[JsonObject]) -> int:
    """Fetch uncached texts from Sefaria Enhanced, Hebrew Wikisource, Dicta Library, and Otzaria."""
    EXT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    SEF_SEARCH_DIR.mkdir(parents=True, exist_ok=True)

    checked_log: dict[str, list[dict[str, str]]] = {}

    # 1. Collect unique ASCII Sefaria refs (including reverse-mapped Hebrew refs) and run fetch_tanach_and_refs rescue
    req_srefs: list[str] = []
    for it in items:
        cand_list = list(it["requested_refs"]) + hebrew_display_to_sefaria_refs(
            it["display_ref_he"], it["requested_refs"]
        )
        req_srefs.extend(
            rr
            for rr in cand_list
            if rr
            and hrr.strip_external_ref_prefix(rr)[0] is None
            and not hrr.is_non_classical_ref(rr)
            and re.search(r"[A-Za-z]", rr)
        )
    req_srefs = sorted(set(req_srefs))

    tmp_refs_path = EXT_CACHE_DIR / "unresolved_srefs_to_fetch.json"
    atomic_write_json(tmp_refs_path, req_srefs)
    if req_srefs:
        print(f"[Sefaria Direct/Rescue] Fetching {len(req_srefs)} requested Sefaria ref(s)...")
        ftr.fetch_refs_list(tmp_refs_path)

    # 2. Sefaria search-wrapper for unique quote anchors where direct ref wasn't in SQLite (threaded + HostRateLimiter)
    unique_items_by_cid: dict[str, JsonObject] = {it["citation_id"]: it for it in items}
    oral_norms = {_norm_for_work_check(ow) for ow in ORAL_FAMILY_WORKS}

    def _run_one_sefaria_sw(pair: tuple[str, JsonObject]) -> tuple[str, dict[str, str] | None, int]:
        cid_i, it_i = pair
        disp = it_i["display_ref_he"]
        work_he, _, _, _ = uss.parse_work_and_locus(disp, it_i["requested_refs"])
        if any(_norm_for_work_check(disp).startswith(ow_n) for ow_n in oral_norms):
            return cid_i, None, 0
        q_words = extract_query_terms_for_fts(it_i["exact_text"])[:6]
        if len(q_words) < 3:
            return cid_i, None, 0
        q_str = " ".join(q_words)
        s_filters = _sefaria_search_filters_for(disp, it_i["requested_refs"])
        work_scope = f"{_norm_for_work_check(work_he or disp)}|{'|'.join(sorted(set(it_i['requested_refs'])))}"
        cache_key = f"{q_str}|{'|'.join(s_filters)}|{work_scope}"
        scache = SEF_SEARCH_DIR / f"sw_{safe_slug(cache_key)}.json"
        hits_refs: list[str] = []
        cached_sw = _read_json_cache(scache, "sefaria_search_cache_unreadable")
        fetched_inc = 0
        if isinstance(cached_sw, list):
            hits_refs = [str(x) for x in cached_sw if str(x).strip()]
        else:
            payload: JsonObject = {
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
            ok_sw = st == 200 and isinstance(sdata, dict) and "error" not in sdata
            raw_hits = ((sdata or {}).get("hits") or {}).get("hits") or [] if ok_sw else []
            if s_filters and (ok_sw and not raw_hits):
                # Fallback without path filter if Sefaria category string didn't match
                payload.pop("filters", None)
                payload.pop("filter_fields", None)
                st, sdata = http_post_json("https://www.sefaria.org/api/search-wrapper", payload)
                ok_sw = st == 200 and isinstance(sdata, dict) and "error" not in sdata
                raw_hits = ((sdata or {}).get("hits") or {}).get("hits") or [] if ok_sw else []
            if ok_sw and isinstance(sdata, dict):
                for h in raw_hits[:12]:
                    src = h.get("_source") or {}
                    ref = (src.get("ref") or h.get("_id") or "").split(" (")[0].strip()
                    if not ref or ref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(ref):
                        continue
                    ok_w, _ = is_work_consistent(disp, it_i["requested_refs"], ref, "", "", "sefaria")
                    if ok_w:
                        hits_refs.append(ref)
                atomic_write_json(scache, hits_refs, indent=None)
            fetched_inc = 1
        for hr in hits_refs[:3]:
            cfile = ftr.CITED_REFS_DIR / f"{ftr.safe_slug(hr)}.json"
            if not cfile.exists():
                ftr.CITED_REFS_DIR.mkdir(parents=True, exist_ok=True)
                try:
                    _, h_st, h_data, _ = ftr.resolve_sefaria_ref_with_rescue(hr)
                except (RuntimeError, OSError, ValueError) as exc:
                    log.warning("Sefaria rescue fetch failed for %s: %s", hr, exc)
                    continue
                is_valid_200 = (
                    h_st == 200
                    and isinstance(h_data, dict)
                    and "error" not in h_data
                    and ftr.verify_fetched_ref_matches_requested(hr, h_data)
                )
                if is_valid_200 or h_st in (400, 404):
                    atomic_write_json(
                        cfile,
                        {"requested_ref": hr, "http_status": h_st, "data": h_data},
                        indent=None,
                    )
        return (
            cid_i,
            {
                "provider": "sefaria",
                "query": q_str,
                "status": "not_found" if not hits_refs else "no_confident_match",
                "detail": f"Checked Sefaria direct aliases & search-wrapper ({len(hits_refs)} search hits).",
            },
            fetched_inc,
        )

    sw_results = run_thread_map(_run_one_sefaria_sw, sorted(unique_items_by_cid.items()), cap=6, min_items=2)
    sef_search_fetched = 0
    for cid_sw, checked_ent, fetched_inc in sw_results:
        sef_search_fetched += fetched_inc
        if checked_ent is not None:
            checked_log.setdefault(cid_sw, []).append(checked_ent)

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
                        "detail": f"Wikisource pages checked: {', '.join(found_titles[:3])}"
                        if found_titles
                        else "No matching page on Hebrew Wikisource.",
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
            jb_pages_ok += len(fetch_jewishbooks_work(seed_w, max_pages=1500))

    for label in sorted(unique_works):
        l_norm = _norm_for_work_check(label)
        if (
            any(
                l_norm == _norm_for_work_check(w) or l_norm.startswith(_norm_for_work_check(w) + " ")
                for w in ORAL_FAMILY_WORKS
            )
            and "אבני נזר" not in l_norm
        ):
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
            res_jb = fetch_jewishbooks_work(t_cand, max_pages=1000)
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
                        "detail": f"JewishBooks pages checked: {', '.join(found_jb[:3])}"
                        if found_jb
                        else "No matching page on wiki.jewishbooks.org.il.",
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
            if len(tok) >= 4 and tok not in ("זוהר הקדוש", 'דברי חז"ל', "ספרי קבלה", "ספרי קבלה וחסידות", "סידורים"):
                work_search_terms.add(tok)
    # Add specific helpful book tokens
    work_search_terms.update(OTZARIA_EXPLICIT_TARGETS)
    work_search_terms.update(
        {
            "יוסיפון",
            "פני יהושע",
            "שאגת אריה",
            "העיטור",
            "ספר מצוות גדול",
            "אבני נזר",
            "אגלי טל",
            "עשרה מאמרות",
            "חקור דין",
            "מגלה עמוקות",
            "תעלומות חכמה",
            "קול שמחה",
        }
    )

    dicta_books = _fetch_dicta_catalog()
    DICTA_DIR.mkdir(parents=True, exist_ok=True)
    dicta_queue: list[tuple[JsonObject, str, str, Path]] = []
    for bk in dicta_books:
        if not isinstance(bk, dict):
            continue
        title = (
            bk.get("displayName") or bk.get("title") or bk.get("bookName") or bk.get("heTitle") or bk.get("name") or ""
        ).strip()
        txt_url = (bk.get("textFileURL") or bk.get("url") or "").strip()
        if not title or not txt_url or not _title_matches_work(title, work_search_terms):
            continue
        dest = DICTA_DIR / f"{safe_slug(title)}.json"
        if not dest.exists():
            dicta_queue.append((bk, title, txt_url, dest))
            if len(dicta_queue) >= 40:
                break

    def _download_one_dicta(item: tuple[JsonObject, str, str, Path]) -> int:
        bk_i, title_i, txt_url_i, dest_i = item
        st_d, raw_txt = _download_dicta_zip_text(txt_url_i, timeout=35)
        if st_d == 200 and isinstance(raw_txt, str) and len(raw_txt) >= 100 and not raw_txt.startswith("PK\x03\x04"):
            atomic_write_json(
                dest_i,
                {
                    "title": title_i,
                    "author": (bk_i.get("author") or "").strip(),
                    "printLocation": (bk_i.get("printLocation") or "").strip(),
                    "printYear": bk_i.get("printYear"),
                    "license": "CC BY-SA 4.0",
                    "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                    "url": "https://library.dicta.org.il/",
                    "download_url": txt_url_i,
                    "text": raw_txt[:4_000_000],
                },
                indent=None,
            )
            return 1
        return 0

    dicta_dl = sum(run_thread_map(_download_one_dicta, dicta_queue, cap=6, min_items=2))
    print(f"[Dicta Library] Catalog size={len(dicta_books)}, downloaded {dicta_dl} matched text(s).")

    otz_books = _fetch_otzaria_catalog()
    OTZARIA_DIR.mkdir(parents=True, exist_ok=True)
    otz_queue: list[tuple[JsonObject, str, str, Path]] = []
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
        if not dest.exists():
            otz_queue.append((bk, title, path_rel, dest))
            if len(otz_queue) >= 120:
                break

    def _download_one_otz(item: tuple[JsonObject, str, str, Path]) -> int:
        bk_i, title_i, path_rel_i, dest_i = item
        owner = bk_i.get("owner", "Otzaria")
        branch = bk_i.get("branch", "main")
        raw_url = f"https://raw.githubusercontent.com/{owner}/otzaria-library/{branch}/{urllib.parse.quote(path_rel_i)}"
        st_o, raw_txt = http_get_json_or_text(raw_url, accept="text/plain, */*", timeout=25)
        if st_o == 200 and isinstance(raw_txt, str) and len(raw_txt) >= 100:
            blob_url = f"https://github.com/{owner}/otzaria-library/blob/{branch}/{urllib.parse.quote(path_rel_i)}"
            atomic_write_json(
                dest_i,
                {"title": title_i, "path": path_rel_i, "url": blob_url, "text": raw_txt[:4_000_000]},
                indent=None,
            )
            return 1
        return 0

    otz_dl = sum(run_thread_map(_download_one_otz, otz_queue, cap=6, min_items=2))
    print(f"[Otzaria Library] Catalog size={len(otz_books)}, downloaded {otz_dl} matched text(s).")

    # 5. Additional Open Corpora (4 distinct hosts fetched concurrently via ThreadPoolExecutor)
    open_corpus_counts = run_named_tasks(
        {
            "benyehuda": _fetch_benyehuda_targets,
            "opensiddur": _fetch_opensiddur_targets,
            "daat": _fetch_daat_targets,
            "chabadlibrary": _fetch_chabadlibrary_targets,
        },
        cap=4,
    )
    by_dl = open_corpus_counts["benyehuda"]
    os_dl = open_corpus_counts["opensiddur"]
    daat_dl = open_corpus_counts["daat"]
    cl_dl = open_corpus_counts["chabadlibrary"]
    print(f"[Additional Open Corpora] benyehuda={by_dl}, opensiddur={os_dl}, daat={daat_dl}, chabadlibrary={cl_dl}.")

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
    SKIPS.log_summary()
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


def _compute_external_cache_fingerprint() -> dict[str, list[int]]:
    """Return a lightweight `{dir_name: [json_count, max_mtime_ns, total_bytes]}` fingerprint."""
    dirs = (
        ("cited_refs", ftr.CITED_REFS_DIR),
        ("wikisource_he", WIKI_DIR),
        ("jewishbooks", JEWISHBOOKS_DIR),
        ("dicta_texts", DICTA_DIR),
        ("otzaria_texts", OTZARIA_DIR),
        ("benyehuda", BENYEHUDA_DIR),
        ("opensiddur", OPENSIDDUR_DIR),
        ("chabadlibrary", CHABADLIB_DIR),
        ("daat", DAAT_DIR),
        ("tashma", TASHMA_DIR),
    )
    fp: dict[str, list[int]] = {}
    for name, d_path in dirs:
        cnt = 0
        max_mt = 0
        tot_sz = 0
        if d_path.exists():
            try:
                with os.scandir(d_path) as it:
                    for entry in it:
                        if entry.is_file() and entry.name.endswith(".json"):
                            st = entry.stat()
                            cnt += 1
                            if st.st_mtime_ns > max_mt:
                                max_mt = st.st_mtime_ns
                            tot_sz += st.st_size
            except OSError:
                pass
        fp[name] = [cnt, max_mt, tot_sz]
    return fp


def index_external_caches_into_sqlite(*, force: bool = False) -> int:
    """Offline: index cached Sefaria cited_refs + all open-corpus caches into `local_db/sefaria.sqlite`."""
    fp_path = EXT_CACHE_DIR / ".sqlite_index_fingerprint.json"
    cur_fp = _compute_external_cache_fingerprint()
    if not force and DB_PATH.exists() and fp_path.exists():
        try:
            saved_fp = json.loads(fp_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            SKIPS.add("sqlite_fingerprint_unreadable", example=str(exc))
            saved_fp = None
        if saved_fp == cur_fp:
            has_ext = False
            try:
                with open_sqlite(DB_PATH, readonly=True) as conn_chk:
                    has_ext = (
                        conn_chk.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'"
                        ).fetchone()
                        is not None
                        and conn_chk.execute("SELECT COUNT(*) FROM external_segments").fetchone()[0] >= 1
                    )
            except sqlite3.Error as exc:
                SKIPS.add("sqlite_fingerprint_check_failed", example=str(exc))
                has_ext = False
            if has_ext:
                log.info("External & cited_refs SQLite caches unchanged (fingerprint match); skipping re-index.")
                return 0

    # 1. Index newly fetched Sefaria cited_refs
    if ftr.CITED_REFS_DIR.exists():
        ftr.index_cached_cited_refs()

    with open_sqlite(DB_PATH) as conn:
        ensure_external_tables(conn)
        existing_work_chunks: dict[tuple[str, str], tuple[list[str], int, dict[int, int]]] = {}
        existing_refs: set[str] = set()
        for er, prov, _whe, htxt in conn.execute(
            "SELECT ext_ref, provider, work_he, he_text FROM external_segments"
        ).fetchall():
            existing_refs.add(er)
            body = er.split(":", 1)[1] if ":" in er else er
            if "#" in body:
                ref_stem, idx_s = body.rsplit("#", 1)
                try:
                    c_idx = int(idx_s)
                except ValueError:
                    c_idx = 0
            else:
                ref_stem, c_idx = body, 0
            prev_refs, prev_len, prev_crcs = existing_work_chunks.get((prov, ref_stem), ([], 0, {}))
            prev_refs.append(er)
            prev_crcs[c_idx] = zlib.crc32((htxt or "").encode("utf-8"))
            existing_work_chunks[(prov, ref_stem)] = (prev_refs, prev_len + len(htxt or ""), prev_crcs)
        ext_fts_managed = is_external_content_fts(conn, "external_segments_fts")
        existing_fts_rowids: dict[str, list[int]] = {}
        if not ext_fts_managed:
            for fts_rid, fts_ref in conn.execute("SELECT rowid, ext_ref FROM external_segments_fts"):
                existing_fts_rowids.setdefault(fts_ref, []).append(int(fts_rid))
        existing_fts = set(existing_refs) if ext_fts_managed else set(existing_fts_rowids)

        rows_seg: list[tuple[Any, ...]] = []
        rows_fts: list[tuple[str, str, str, str]] = []
        stale_refs_to_delete: list[str] = []
        assigned_ref_titles: dict[tuple[str, str], str] = {}

        def _add_doc(
            provider: str,
            ref_prefix: str,
            title: str,
            url: str,
            text: str,
            cat: str = "rishonim",
            *,
            doc_uid: str = "",
            refresh_existing: bool = False,
        ) -> None:
            clean_title = re.sub(r"[A-Za-z_\-]+", " ", title)
            clean_title = re.sub(r"\(\s*\)", "", clean_title)
            clean_title = re.sub(r"\s+", " ", clean_title).strip() or title
            chunks = _chunk_external_text(text)
            uid_key = doc_uid or url or title
            reg_key = (ref_prefix, clean_title)
            prev_uid = assigned_ref_titles.get(reg_key)
            if prev_uid is None:
                assigned_ref_titles[reg_key] = uid_key
                ref_title = clean_title
            elif prev_uid == uid_key:
                ref_title = clean_title
            else:
                disambig = hashlib.sha1(uid_key.encode("utf-8")).hexdigest()[:6]
                ref_title = f"{clean_title} [{disambig}]"

            total_new_len = sum(len(c) for c in chunks)
            prev_info = existing_work_chunks.get((provider, ref_title))
            if prev_info and refresh_existing:
                prev_refs, prev_len, prev_crcs = prev_info
                changed = len(prev_refs) != len(chunks)
                if not changed:
                    if force:
                        new_crcs = {i: zlib.crc32(c.encode("utf-8")) for i, c in enumerate(chunks, 1)}
                        changed = prev_crcs != new_crcs
                    else:
                        changed = abs(prev_len - total_new_len) > 20
                if changed:
                    stale_refs_to_delete.extend(prev_refs)
                    for pr_ref in prev_refs:
                        existing_refs.discard(pr_ref)
                        existing_fts.discard(pr_ref)
                    existing_work_chunks.pop((provider, ref_title), None)
            if not chunks:
                return
            for idx, chunk_txt in enumerate(chunks, 1):
                ext_ref = f"{ref_prefix}:{ref_title}#{idx}"
                if ext_ref in existing_refs:
                    continue
                cons = ftr.norm_consonants(chunk_txt)
                if not cons or len(cons.split()) < 3:
                    continue
                existing_refs.add(ext_ref)
                he_ref = clean_title
                rows_seg.append(
                    (ext_ref, provider, url, clean_title, clean_title, cat, chunk_txt, cons, len(cons.split()), he_ref)
                )
                if not ext_fts_managed and ext_ref not in existing_fts:
                    existing_fts.add(ext_ref)
                    rows_fts.append((ext_ref, clean_title, cons, ftr.make_4grams(cons)))

        if WIKI_DIR.exists():
            for pf in sorted(WIKI_DIR.glob("page_*.json")):
                try:
                    doc = json.loads(pf.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    SKIPS.add("external_cache_json_unreadable", example=f"{pf.name}: {exc}")
                    continue
                if doc.get("text") and doc.get("title"):
                    _add_doc(
                        "wikisource_he",
                        "Wikisource",
                        doc["title"],
                        doc.get("url", "https://he.wikisource.org"),
                        doc["text"],
                        doc_uid=pf.name,
                        refresh_existing=True if force else (int(doc.get("clean_v") or 0) >= 2),
                    )

        if JEWISHBOOKS_DIR.exists():
            for pf in sorted(JEWISHBOOKS_DIR.glob("page_*.json")):
                try:
                    doc = json.loads(pf.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    SKIPS.add("external_cache_json_unreadable", example=f"{pf.name}: {exc}")
                    continue
                if doc.get("text") and doc.get("title"):
                    w_jb = _REG_ESR.lookup_external("jewishbooks", doc["title"], work_he=doc["title"])
                    jb_cat = _REG_ESR.normalize_citation_category(w_jb.category) if w_jb is not None else "rishonim"
                    _add_doc(
                        "jewishbooks",
                        "JewishBooks",
                        doc["title"],
                        doc.get("url", "https://wiki.jewishbooks.org.il/"),
                        doc["text"],
                        cat=jb_cat,
                        doc_uid=pf.name,
                        refresh_existing=force,
                    )

        if DICTA_DIR.exists():
            for df in sorted(DICTA_DIR.glob("*.json")):
                try:
                    doc = json.loads(df.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    SKIPS.add("external_cache_json_unreadable", example=f"{df.name}: {exc}")
                    continue
                if doc.get("text") and doc.get("title"):
                    _add_doc(
                        "dicta_library",
                        "Dicta",
                        doc["title"],
                        doc.get("url", "https://library.dicta.org.il/"),
                        doc["text"],
                        doc_uid=df.name,
                    )

        if OTZARIA_DIR.exists():
            for of in sorted(OTZARIA_DIR.glob("*.json")):
                try:
                    doc = json.loads(of.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    SKIPS.add("external_cache_json_unreadable", example=f"{of.name}: {exc}")
                    continue
                if doc.get("text") and doc.get("title"):
                    _add_doc(
                        "otzaria",
                        "Otzaria",
                        doc["title"],
                        doc.get("url", "https://github.com/Otzaria/otzaria-library"),
                        doc["text"],
                        doc_uid=str(doc.get("path") or of.name),
                    )

        liturgy_cat = _REG_ESR.normalize_citation_category("liturgy")
        for d_path, prov, pref, def_url, def_cat, use_os_title in (
            (BENYEHUDA_DIR, "benyehuda", "BenYehuda", "https://benyehuda.org/", "rishonim", False),
            (OPENSIDDUR_DIR, "opensiddur", "OpenSiddur", "https://opensiddur.org/", liturgy_cat, True),
            (
                CHABADLIB_DIR,
                "chabadlibrary",
                "ChabadLibrary",
                "https://chabadlibrary.org.il/",
                "acharonim_chassidus",
                False,
            ),
            (DAAT_DIR, "daat", "Daat", "https://www.daat.ac.il/", "rishonim", False),
            (TASHMA_DIR, "tashma", "Tashma", "https://tashma.co.il/", "rishonim", False),
        ):
            if d_path.exists():
                for cf in sorted(d_path.glob("*.json")):
                    try:
                        doc = json.loads(cf.read_text(encoding="utf-8"))
                    except (OSError, ValueError) as exc:
                        SKIPS.add("external_cache_json_unreadable", example=f"{cf.name}: {exc}")
                        continue
                    if doc.get("text") and doc.get("title"):
                        t_use = (
                            _opensiddur_he_title(doc["title"], doc.get("path", "")) if use_os_title else doc["title"]
                        )
                        _add_doc(
                            prov,
                            pref,
                            t_use,
                            doc.get("url", def_url),
                            doc["text"],
                            cat=def_cat,
                            doc_uid=str(doc.get("path") or doc.get("url") or cf.name),
                        )

        if stale_refs_to_delete:
            unique_stale = list(dict.fromkeys(stale_refs_to_delete))
            stale_params = [(sr_del,) for sr_del in unique_stale]
            stale_fts_rids = (
                []
                if ext_fts_managed
                else [(rid,) for sr_del in unique_stale for rid in existing_fts_rowids.get(sr_del, ())]
            )
            has_meta = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'"
                ).fetchone()
                is not None
            )
            has_ecoc = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_cocitations'"
                ).fetchone()
                is not None
            )
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS _stale_ext_refs (ext_ref TEXT PRIMARY KEY)")
            conn.execute("DELETE FROM _stale_ext_refs")
            conn.executemany("INSERT OR IGNORE INTO _stale_ext_refs (ext_ref) VALUES (?)", stale_params)
            conn.execute("DELETE FROM external_segments WHERE ext_ref IN (SELECT ext_ref FROM _stale_ext_refs)")
            if stale_fts_rids:
                conn.executemany("DELETE FROM external_segments_fts WHERE rowid = ?", stale_fts_rids)
            if has_meta:
                conn.execute(
                    "DELETE FROM external_segments_meta WHERE ext_ref IN (SELECT ext_ref FROM _stale_ext_refs)"
                )
            if has_ecoc:
                conn.execute("DELETE FROM external_cocitations WHERE ext_ref IN (SELECT ext_ref FROM _stale_ext_refs)")
            conn.execute("DROP TABLE IF EXISTS _stale_ext_refs")

        if rows_seg:
            conn.executemany(
                "INSERT OR IGNORE INTO external_segments (ext_ref, provider, source_url, work_he, author_he, category, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?)",
                rows_seg,
            )
        if rows_fts and not ext_fts_managed:
            conn.executemany(
                "INSERT INTO external_segments_fts (ext_ref, work_he, he_consonants, shingles_4gram) VALUES (?,?,?,?)",
                rows_fts,
            )
        if rows_seg or rows_fts or stale_refs_to_delete:
            bump_sqlite_corpus_epoch(conn)
        conn.commit()
        ensure_sefaria_indexes(conn)
        total_ext = conn.execute("SELECT COUNT(*) FROM external_segments").fetchone()[0]
    fp_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(fp_path, cur_fp, indent=None)
    SKIPS.log_summary()
    print(f"Indexed external segments: +{len(rows_seg)} new (total external_segments={total_ext:,}).", flush=True)
    return 0


def load_overrides() -> tuple[dict[str, JsonObject], dict[str, JsonObject]]:
    if not OVERRIDES_PATH.exists():
        return {}, {}
    try:
        doc = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        gate(
            False,
            "external_source_resolver",
            "corrupt_external_overrides",
            f"Unreadable or malformed external_source_overrides.json at {OVERRIDES_PATH}: {exc}",
        )
    gate(
        isinstance(doc, dict),
        "external_source_resolver",
        "corrupt_external_overrides",
        f"external_source_overrides.json must be a JSON object at {OVERRIDES_PATH}",
    )
    return doc.get("by_unresolved_id") or {}, doc.get("by_source_key") or {}


def build_corpus_stem_idf(conn: sqlite3.Connection, sample_step: int = 50) -> dict[str, float]:
    """Build lightweight corpus stem IDF weights by striding `segments` and `external_segments`."""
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
    scored = [(stem_idf.get(strip_hebrew_proclitic_stem(t), default_idf), -idx, t) for idx, t in enumerate(terms)]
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
    has_ecoc = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_cocitations'").fetchone()
    )
    if not has_coc and not has_ecoc:
        return []

    support: dict[tuple[str, str], int] = {}
    anchor_list = list(anchors)
    chunk_sz = 400

    if has_coc:
        rows: list[tuple[str, str, str]] = []
        for off in range(0, len(anchor_list), chunk_sz):
            batch = tuple(anchor_list[off : off + chunk_sz])
            placeholders = ",".join("?" for _ in batch)
            rows.extend(
                conn.execute(
                    f"SELECT anchor_ref, target_ref, category FROM cocitations WHERE anchor_ref IN ({placeholders})",
                    batch,
                ).fetchall()
            )
        # Also match Talmud daf prefix (`Megillah 7a` -> `Megillah 7a:%`) via B-tree range seek (`:` to `;`)
        for a in anchor_list[:6]:
            if re.search(r"\s\d+[ab]$", a):
                lo, hi = sql_prefix_range(f"{a}:")
                rows.extend(
                    conn.execute(
                        "SELECT anchor_ref, target_ref, category FROM cocitations "
                        "WHERE anchor_ref >= ? AND anchor_ref < ? LIMIT 200",
                        (lo, hi),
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
        erows: list[tuple[str, str, str, str, str]] = []
        for off in range(0, len(anchor_list), chunk_sz):
            batch = tuple(anchor_list[off : off + chunk_sz])
            placeholders = ",".join("?" for _ in batch)
            erows.extend(
                conn.execute(
                    f"""
                    SELECT ec.anchor_ref, ec.ext_ref, es.work_he, es.provider, es.category
                    FROM external_cocitations ec
                    JOIN external_segments es ON es.ext_ref = ec.ext_ref
                    WHERE ec.anchor_ref IN ({placeholders})
                    """,
                    batch,
                ).fetchall()
            )
        for _anc, er, whe, prov, ecat in erows:
            if not er:
                continue
            ok_w, _ = is_work_consistent(
                display_ref_he, eff_req_refs, er, whe or "", ecat or category, prov or "otzaria"
            )
            if ok_w:
                key = ("external_segments", er)
                support[key] = support.get(key, 0) + 1

    ranked = sorted(((stbl, rk, cnt) for (stbl, rk), cnt in support.items()), key=lambda x: (-x[2], x[0], x[1]))
    return ranked[:limit]


def find_intra_sm_citation_memory(
    shard_docs: dict[str, JsonObject],
    claim_text: str,
    display_ref_he: str,
    eff_req_refs: list[str],
    *,
    exclude_citation_id: str = "",
    min_overlap: float = 0.45,
    limit: int = 12,
    ext_by_url: dict[str, str] | None = None,
    ext_by_work_name: dict[str, list[str]] | None = None,
) -> list[tuple[str, str, float]]:
    """
    Search already-resolved citations across all shards in the same work family whose
    anchor or canonical excerpt overlaps `claim_text`.
    """
    if len(extract_content_words(claim_text)) < 2:
        return []
    best_by_ref: dict[tuple[str, str], float] = {}
    for doc in shard_docs.values():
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
                ref_key = sref
                if stbl == "external_segments" and "#" not in sref:
                    surl = (cit.get("source_url") or "").strip()
                    if ext_by_url and surl in ext_by_url:
                        ref_key = ext_by_url[surl]
                    elif ext_by_work_name and disp in ext_by_work_name and ext_by_work_name[disp]:
                        ref_key = ext_by_work_name[disp][0]
                k = (stbl, ref_key)
                if k not in best_by_ref or ov > best_by_ref[k]:
                    best_by_ref[k] = ov
    ranked = sorted(((stbl, rk, ov) for (stbl, rk), ov in best_by_ref.items()), key=lambda x: -x[2])
    return ranked[:limit]


class LocalMultiProviderMatcher:
    """Zero-network matcher across overrides, Sefaria SQLite `segments`, and `external_segments`."""

    def __init__(self, db_path: Path | None = None, *, readonly: bool = False) -> None:
        self._exit_stack = ExitStack()
        self._readonly = bool(readonly)
        self.conn = self._exit_stack.enter_context(
            open_sqlite(db_path if db_path is not None else DB_PATH, readonly=self._readonly)
        )
        try:
            self._init_indexes()
        except BaseException:
            self._exit_stack.close()
            raise

    def _init_indexes(self) -> None:
        if not self._readonly:
            ensure_external_tables(self.conn)
        self.by_uid, self.by_skey = load_overrides()
        self._work_bucket_cache: dict[tuple[str, tuple[str, ...], str], tuple[list[str], list[str], bool]] = {}

        # Index Sefaria segment lookup maps + hierarchical prefix buckets for Step 2/4 rescue
        self.sef_by_ref: dict[str, tuple[str, str, str, str, str]] = {}
        self.sef_cons_by_ref: dict[str, str] = {}
        self.sef_by_book_name: dict[str, list[str]] = {}
        self.sef_prefix_index: dict[str, list[str]] = {}
        self.sef_sub_prefix = self.sef_prefix_index  # backward-compatible alias
        sef_book_buckets: dict[str, tuple[str, str, list[str]]] = {}
        for sref, url, cat, he_txt, he_cons, he_ref, bk_he in self.conn.execute(
            "SELECT sefaria_ref, sefaria_url, category, he_text, he_consonants, he_ref, book_he "
            "FROM segments WHERE category != 'shem_mishmuel' AND sefaria_ref NOT LIKE 'Shem MiShmuel%'"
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
        if self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'"
        ).fetchone():
            self.dup_ext_refs = {
                r[0] for r in self.conn.execute("SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1")
            }

        self.ext_by_ref: dict[str, tuple[str, str, str, str, str]] = {}
        self.ext_cat_by_ref: dict[str, str] = {}
        self.ext_cons_by_ref: dict[str, str] = {}
        self.ext_by_work_name: dict[str, list[str]] = {}
        ext_work_buckets: dict[tuple[int, str, str], list[str]] = {}
        from smlib.hebrew_norm import is_external_header_or_blurb as _is_ext_stub

        for er, prov, url, work_he, cat_ext, he_txt, he_cons, he_ref in self.conn.execute(
            "SELECT ext_ref, provider, source_url, work_he, category, he_text, he_consonants, he_ref FROM external_segments"
        ):
            if _is_ext_stub(he_txt, str(er or "")):
                continue
            self.ext_by_ref[er] = (prov, url, work_he, he_txt, he_ref)
            self.ext_cat_by_ref[er] = cat_ext or "rishonim"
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
        self._exit_stack.close()

    def matching_work_buckets(
        self,
        display_ref_he: str,
        eff_req_refs: list[str],
        category: str = "",
    ) -> tuple[list[str], list[str], bool]:
        """Return `(matching_sef_book_he, matching_ext_work_he, is_specific)` for work-scoped SQLite FTS."""
        ck = (display_ref_he, tuple(eff_req_refs), category)
        cached = self._work_bucket_cache.get(ck)
        if cached is not None:
            return list(cached[0]), list(cached[1]), cached[2]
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
        force_specific = any(disp_norm == t or disp_norm.startswith((t + ",", t + " ")) for t in keep_specific)
        is_generic = (not force_specific) and (
            disp_norm in generic_labels or (len(sef_unique) > 45 and len(ext_unique) > 100)
        )
        res = (sef_unique, ext_unique, not is_generic)
        self._work_bucket_cache[ck] = res
        return list(sef_unique), list(ext_unique), not is_generic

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
            if (
                rr
                and hrr.strip_external_ref_prefix(rr)[0] is None
                and not hrr.is_non_classical_ref(rr)
                and re.search(r"[A-Za-z]", rr)
            ):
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
            if (
                rr
                and hrr.strip_external_ref_prefix(rr)[0] is None
                and not hrr.is_non_classical_ref(rr)
                and re.search(r"[A-Za-z]", rr)
            ):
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
        hits_seg_seen: set[str] = set()
        hits_ext_seen: set[str] = set()

        if is_specific:
            # 1. Fast high-IDF 2-term AND queries on FTS5 (no broad OR SQLite join across 715K rows!)
            and_queries = [
                f'"{q_terms[i]}" AND "{q_terms[j]}"'
                for i in range(min(3, len(q_terms)))
                for j in range(i + 1, min(4, len(q_terms)))
            ]
            sef_book_set = set(sef_books)
            ext_work_set = set(ext_works)
            for aq in and_queries[:4]:
                if sef_book_set:
                    try:
                        for (fsr,) in self.conn.execute(
                            "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH ? LIMIT 60", (aq,)
                        ):
                            row = self.sef_by_ref.get(fsr)
                            if row and row[4] in sef_book_set and fsr not in hits_seg_seen:
                                hits_seg_seen.add(fsr)
                                hits_refs_seg.append(fsr)
                    except sqlite3.Error as exc:
                        SKIPS.add("scoped_fts_query_skipped", example=str(exc))
                if ext_work_set:
                    try:
                        for (er,) in self.conn.execute(
                            "SELECT ext_ref FROM external_segments_fts WHERE he_consonants MATCH ? LIMIT 60", (aq,)
                        ):
                            row_e = self.ext_by_ref.get(er)
                            if (
                                row_e
                                and row_e[2] in ext_work_set
                                and er not in self.dup_ext_refs
                                and er not in hits_ext_seen
                            ):
                                hits_ext_seen.add(er)
                                hits_refs_ext.append(er)
                    except sqlite3.Error as exc:
                        SKIPS.add("scoped_fts_query_skipped", example=str(exc))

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
                    if fsr not in hits_seg_seen:
                        hits_seg_seen.add(fsr)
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
                    if er not in hits_ext_seen:
                        hits_ext_seen.add(er)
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
                        if fsr not in hits_seg_seen:
                            hits_seg_seen.add(fsr)
                            hits_refs_seg.append(fsr)
                except sqlite3.Error as exc:
                    SKIPS.add("scoped_fts_query_skipped", example=str(exc))
                try:
                    for (er,) in self.conn.execute(
                        "SELECT ext_ref FROM external_segments_fts WHERE he_consonants MATCH ? LIMIT ?", (fq, limit)
                    ):
                        if er not in self.dup_ext_refs and er not in hits_ext_seen:
                            hits_ext_seen.add(er)
                            hits_refs_ext.append(er)
                except sqlite3.Error as exc:
                    SKIPS.add("scoped_fts_query_skipped", example=str(exc))
            if include_4gram:
                gram_words = [w for w in q_terms[:6] if len(w) >= 2]
                q_grams = [
                    "NEAR(" + " ".join(f'"{w}"' for w in gram_words[i : i + 4]) + ", 8)"
                    for i in range(max(0, len(gram_words) - 3))
                ]
                for gram_q in q_grams[:4]:
                    try:
                        for (fsr,) in self.conn.execute(
                            "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH ? LIMIT ?", (gram_q, limit)
                        ):
                            if fsr not in hits_seg_seen:
                                hits_seg_seen.add(fsr)
                                hits_refs_seg.append(fsr)
                    except sqlite3.Error as exc:
                        SKIPS.add("scoped_fts_query_skipped", example=str(exc))
                    try:
                        for (er,) in self.conn.execute(
                            "SELECT ext_ref FROM external_segments_fts WHERE he_consonants MATCH ? LIMIT ?",
                            (gram_q, limit),
                        ):
                            if er not in self.dup_ext_refs and er not in hits_ext_seen:
                                hits_ext_seen.add(er)
                                hits_refs_ext.append(er)
                    except sqlite3.Error as exc:
                        SKIPS.add("scoped_fts_query_skipped", example=str(exc))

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

    def _center_excerpt(
        self, raw_he: str, quote_text: str, max_len: int = 560, anchor_char_pos: int | None = None
    ) -> str:
        return hn.center_excerpt(raw_he, quote_text, max_len=max_len, anchor_char_pos=anchor_char_pos)

    def resolve(
        self,
        citation_id: str,
        display_ref_he: str,
        exact_text: str,
        requested_refs: list[str],
        category: str,
        surrounding_context_he: str = "",
        *,
        max_resolve_seconds: float | None = 15.0,
        collect_leads: bool = True,
    ) -> JsonObject:
        uid = f"unres-{citation_id}"
        skey = uss.normalize_source_key(display_ref_he)
        eff_req_refs = list(requested_refs) + [
            m for m in hebrew_display_to_sefaria_refs(display_ref_he, requested_refs) if m not in requested_refs
        ]

        # 1. Check manual curated overrides
        ovr = self.by_uid.get(uid) or self.by_skey.get(skey)
        if (
            isinstance(ovr, dict)
            and (ovr.get("canonical_excerpt_he") or "").strip()
            and not uss.is_placeholder_excerpt(ovr.get("canonical_excerpt_he"))
        ):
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
            for k in (
                "הגדה",
                "haggadah",
                "סידור",
                "siddur",
                "תפילה",
                "על הנסים",
                "הנרות הללו",
                "מעוז צור",
                "מגיד",
                "הלל",
                "מוסף",
                "תחנון",
                "ברכת המזון",
            )
        )
        q_words = extract_content_words(exact_text)
        can_auto_verify = len(q_words) >= (2 if is_short_liturgical else 3)
        req_min_hits = 2 if (is_short_liturgical and len(q_words) == 2) else 3
        has_explicit_locus = bool(
            re.search(r"[:\d]|דף|פרק|סימן|ע[\"״'][אב]|שער\s+[א-ת]", display_ref_he or "")
            and any(re.search(r"\d", r) for r in eff_req_refs)
        )
        best_match: tuple[float, int, str, str, str, str, str, str] | None = None
        leads: list[JsonObject] = []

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
            leads_only: bool = False,
        ) -> None:
            nonlocal best_match
            if cat_raw == "shem_mishmuel" or ref.startswith("Shem MiShmuel"):
                return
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
            exc = self._center_excerpt(
                cleaned_txt,
                exact_text if not used_ctx else f"{exact_text} {surrounding_context_he}",
                560,
                anchor_char_pos=anc_pos,
            )
            if ov >= 0.32 and len(leads) < 6:
                leads.append(
                    {
                        "provider": prov,
                        "ref": ref,
                        "url": url,
                        "overlap": round(ov, 3),
                        "excerpt_preview_he": trim_word_boundary(exc, 200),
                    }
                )
            if leads_only:
                return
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
            if (
                rr
                and hrr.strip_external_ref_prefix(rr)[0] is None
                and not hrr.is_non_classical_ref(rr)
                and re.search(r"[A-Za-z]", rr)
            ):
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
                sub_parent = [
                    sr for sr in self.sef_sub_prefix.get(cr.rsplit(":", 1)[0], []) if sr not in self.container_sef_refs
                ]
                if len(sub_parent) <= 250:
                    for sr in sub_parent:
                        u, c, ht, hr, bk = self.sef_by_ref[sr]
                        _consider("sefaria", sr, u, bk, ht, hr, c, allow_context_assist=True)

        # 3 & 4(a). Work-scoped IDF-ordered FTS5 + 4-gram shingle search (`segments_fts` FIRST, then `external_segments_fts`)
        q_terms_fts = extract_query_terms_for_fts(exact_text)
        raw_q_words = [
            w
            for w in czm.norm_cons(expand_quote_for_matching(exact_text)).split()
            if len(w) >= 2 and w not in czm.STOPWORDS_HE
        ]
        if len(q_terms_fts) >= (2 if is_short_liturgical else 3) or len(raw_q_words) >= (
            2 if is_short_liturgical else 3
        ):
            for f_prov, f_ref, f_u, f_whe, f_ht, f_hr, f_cat, _ov, _hc in self.scoped_fts_search(
                exact_text,
                display_ref_he,
                eff_req_refs,
                category,
                limit=80,
                include_4gram=can_auto_verify,
            ):
                _consider(f_prov, f_ref, f_u, f_whe, f_ht, f_hr, f_cat)

        # 4(b). Work-scoped Aramaic/liturgical inverted scan (skip oral/family traditions & broad non-specific buckets)
        unavail_cat_probe, _, _ = uss.classify_unavailability(display_ref_he, exact_text, eff_req_refs, [], [])
        if best_match is None and can_auto_verify and unavail_cat_probe != "oral_or_family_tradition":
            wd_res = ProgressWatchdog(
                "ext_step4b", total=1, heartbeat_s=30.0, warn_item_s=10.0, max_item_s=max_resolve_seconds, logger=log
            )
            wd_res.start_item(citation_id)
            _sef_bks_m, _ext_wks_m, is_specific_work = self.matching_work_buckets(
                display_ref_he, eff_req_refs, category
            )
            vy_strip = str.maketrans("", "", "וי")
            q_prefilter_stems = [
                st
                for st in dict.fromkeys(
                    hn.strip_proclitics(w, max_strip=1, min_stem_len=3).translate(vy_strip)
                    for w in q_words
                    if len(w) >= 3
                )
                if len(st) >= 2
            ]
            use_stem_prefilter = len(q_prefilter_stems) >= 2
            scan_cap = 40_000 if is_specific_work else 1_600
            max_raw_checks = 200_000 if is_specific_work else 12_000
            sef_novy_cache: dict[str, str] = getattr(self, "_sef_novy_by_ref", None) or {}
            if not hasattr(self, "_sef_novy_by_ref"):
                self._sef_novy_by_ref = sef_novy_cache
            ext_novy_cache: dict[str, str] = getattr(self, "_ext_novy_by_ref", None) or {}
            if not hasattr(self, "_ext_novy_by_ref"):
                self._ext_novy_by_ref = ext_novy_cache
            raw_checked = 0
            rescue_scanned = 0
            for bk_prefix, bk_cat, bk_he, srefs in self.sef_by_book:
                if (
                    rescue_scanned >= scan_cap
                    or raw_checked >= max_raw_checks
                    or wd_res.check_item_deadline(citation_id)
                ):
                    break
                if not is_specific_work and len(srefs) > 5_000:
                    continue
                if hrr.is_non_classical_ref(bk_prefix):
                    continue
                ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, bk_prefix, bk_he, bk_cat, "sefaria")
                if not ok_w:
                    continue
                for fsr in srefs:
                    if (
                        rescue_scanned >= scan_cap
                        or raw_checked >= max_raw_checks
                        or (raw_checked % 1024 == 0 and wd_res.check_item_deadline(citation_id))
                    ):
                        break
                    if fsr in self.container_sef_refs:
                        continue
                    raw_checked += 1
                    if use_stem_prefilter:
                        cons_novy = sef_novy_cache.get(fsr)
                        if cons_novy is None:
                            cons_novy = self.sef_cons_by_ref.get(fsr, "").translate(vy_strip)
                            sef_novy_cache[fsr] = cons_novy
                        if sum(1 for st in q_prefilter_stems if st in cons_novy) < 2:
                            continue
                    u, c, ht, hr, bk = self.sef_by_ref[fsr]
                    rescue_scanned += 1
                    _consider("sefaria", fsr, u, bk, ht, hr, c)
            if best_match is None or best_match[2] != "sefaria":
                ext_scanned = 0
                raw_ext_checked = 0
                for _prank, prov, work_he, er_list in self.ext_by_work:
                    if (
                        ext_scanned >= scan_cap
                        or raw_ext_checked >= max_raw_checks
                        or wd_res.check_item_deadline(citation_id)
                    ):
                        break
                    sample_er = er_list[0]
                    ok_w, _ = is_work_consistent(display_ref_he, eff_req_refs, sample_er, work_he, category, prov)
                    if not ok_w:
                        continue
                    for er in er_list:
                        if (
                            ext_scanned >= scan_cap
                            or raw_ext_checked >= max_raw_checks
                            or (raw_ext_checked % 1024 == 0 and wd_res.check_item_deadline(citation_id))
                        ):
                            break
                        if er in self.dup_ext_refs:
                            continue
                        raw_ext_checked += 1
                        if use_stem_prefilter:
                            cons_novy = ext_novy_cache.get(er)
                            if cons_novy is None:
                                cons_novy = self.ext_cons_by_ref.get(er, "").translate(vy_strip)
                                ext_novy_cache[er] = cons_novy
                            if sum(1 for st in q_prefilter_stems if st in cons_novy) < 2:
                                continue
                        _p, u, _w, ht, hr = self.ext_by_ref[er]
                        ext_scanned += 1
                        ext_cat = (getattr(self, "ext_cat_by_ref", None) or {}).get(er, "rishonim")
                        _consider(prov, er, u, work_he, ht, hr, ext_cat)

        # 4(c). Optional local dense rescue passes (leads-only for review; never auto-promoted unverified).
        # Skipped when caller does not consume `candidate_leads` or on `cue-probe` (where authority_cue_scanner
        # already executed book-scoped dense retrieval immediately prior).
        if (
            collect_leads
            and citation_id != "cue-probe"
            and best_match is None
            and can_auto_verify
            and len(exact_text.strip()) >= 12
        ):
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
                        _consider("sefaria", rk, u, bk, ht, hr, c, leads_only=True)
                    elif src_tbl == "external_segments" and rk in self.ext_by_ref:
                        prov, u, work_he, ht, hr = self.ext_by_ref[rk]
                        ext_cat = (getattr(self, "ext_cat_by_ref", None) or {}).get(rk, "rishonim")
                        _consider(prov, rk, u, work_he, ht, hr, ext_cat, leads_only=True)
            except Exception as exc:
                SKIPS.add("dense_rescue_skipped", example=str(exc))

        # Deduplicate leads cleanly
        dedup_leads: list[JsonObject] = []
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
                except Exception as exc_hrr:
                    SKIPS.add("sefaria_resolve_he_failed", example=f"{ref}: {exc_hrr}")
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
    matcher: LocalMultiProviderMatcher,
) -> JsonObject:
    """Convenience wrapper for pipeline scripts to resolve against local overrides + SQLite caches."""
    return matcher.resolve(citation_id, display_ref_he, exact_text, requested_refs, category)


def _rebuild_sources_and_manifest(
    shard_docs: dict[str, JsonObject],
    audits_doc: JsonObject,
    unresolved_doc: JsonObject,
    *,
    changed_shard_writes: list[tuple[Path, JsonObject]] | None = None,
    extra_meta_by_cid: dict[str, JsonObject] | None = None,
) -> JsonObject:
    local_db_cnt: int | None = None
    try:
        with open_sqlite(DB_PATH, readonly=True) as conn_cnt:
            local_db_cnt = int(conn_cnt.execute("SELECT COUNT(*) FROM segments").fetchone()[0])
    except Exception as exc:
        log.warning("Could not query local_db segment count from %s: %s", DB_PATH, exc)
        SKIPS.add("sqlite_count_failed", example=str(exc))

    return rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=shard_docs,
        changed_shard_writes=changed_shard_writes or (),
        audits_doc=audits_doc,
        sqlite_path=DB_PATH,
        extra_meta_by_cid=extra_meta_by_cid,
        local_db_indexed_segments=local_db_cnt,
        stage="external_source_resolver",
    )


_EXT_WORKER_MATCHER: LocalMultiProviderMatcher | None = None


def _close_ext_worker_matcher() -> None:
    global _EXT_WORKER_MATCHER
    if _EXT_WORKER_MATCHER is not None:
        try:
            _EXT_WORKER_MATCHER.close()
        except Exception as exc:
            log.debug("Failed closing worker matcher: %s", exc)
        _EXT_WORKER_MATCHER = None


def _init_ext_apply_worker(db_path_str: str) -> None:
    global _EXT_WORKER_MATCHER
    _close_ext_worker_matcher()
    _EXT_WORKER_MATCHER = LocalMultiProviderMatcher(db_path=Path(db_path_str), readonly=True)
    atexit.register(_close_ext_worker_matcher)


def _resolve_ext_apply_worker(
    task: tuple[str, str, str, list[str], str, str],
) -> tuple[JsonObject, dict[str, int], dict[str, list[str]]]:
    cid, display_ref_he, exact_text, req_refs, category, ctx_slice = task
    if _EXT_WORKER_MATCHER is None:
        raise RuntimeError("External apply worker matcher was not initialized")
    before_counts = dict(SKIPS.counts)
    res = _EXT_WORKER_MATCHER.resolve(
        cid,
        display_ref_he,
        exact_text,
        req_refs,
        category,
        surrounding_context_he=ctx_slice,
    )
    skip_deltas = {k: v - before_counts.get(k, 0) for k, v in SKIPS.counts.items() if v > before_counts.get(k, 0)}
    skip_examples = {k: list(SKIPS.examples.get(k, ())) for k in skip_deltas}
    return res, skip_deltas, skip_examples


def run_apply(
    shard_docs: dict[str, JsonObject],
    items: list[JsonObject],
    run_dir: Path | None = None,
    *,
    max_workers: int | None = None,
) -> int:
    index_external_caches_into_sqlite()

    scoped_mids: set[str] | None = None
    if run_dir:
        rdir = Path(run_dir)
        if (rdir / "range_plan.json").is_file():
            scope = resolve_run_scope(rdir, SHARDS_DIR)
            if scope.maamar_ids:
                scoped_mids = set(scope.maamar_ids)
        if scoped_mids is None:
            pkt_mids = extract_run_maamar_ids(rdir)
            if pkt_mids:
                scoped_mids = pkt_mids
            elif items:
                scoped_mids = {str(it["maamar_id"]) for it in items if it.get("maamar_id")}

    fetch_state = {}
    if FETCH_STATE_PATH.exists():
        try:
            fetch_state = json.loads(FETCH_STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            SKIPS.add("fetch_state_unreadable", example=f"{FETCH_STATE_PATH}: {exc}")
            fetch_state = {}
    checked_by_cid: dict[str, list[dict[str, str]]] = fetch_state.get("checked_by_cid") or {}

    req_by_anchor, _ = recover_legacy_citation_context(run_dir)
    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    audits_by_id = {a["audit_id"]: a for a in audits_doc.get("audits", [])}

    promoted: list[JsonObject] = []
    extra_meta_by_cid: dict[str, JsonObject] = {}
    changed_mids: set[str] = set()

    # Pass 1: gather all unresolved citations in deterministic order so dense queries can be
    # batch-encoded once and large workloads can fan out across memory-bounded worker processes.
    eff_lp_read = (
        resolve_learning_path(Path(run_dir), repo_root=ROOT)
        if run_dir
        else (DEFAULT_LEARNING_PATH if SHARDS_DIR.resolve().is_relative_to(ROOT.resolve()) else None)
    )
    lrn_store_read = get_cached_learning_store(eff_lp_read) if eff_lp_read is not None else None
    pending_records: list[tuple[str, JsonObject, dict[int, JsonObject], JsonObject, list[str], str]] = []
    for mid, doc in sorted(shard_docs.items()):
        if scoped_mids is not None and mid not in scoped_mids:
            continue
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
            if lrn_store_read is not None:
                learned_ext = lrn_store_read.lookup_learned_external_resolution(cit["display_ref_he"])
                if learned_ext is not None and learned_ext.sefaria_ref:
                    l_sref = learned_ext.sefaria_ref
                    if l_sref not in req_refs:
                        req_refs.insert(0, l_sref)
            seg_raw = segs_by_idx.get(cit["seg_index"], {}).get("source_raw") or ""
            ctx_slice = seg_raw[anc["char_start"] : min(len(seg_raw), anc["char_end"] + 140)] if seg_raw else ""
            pending_records.append((mid, doc, segs_by_idx, cit, req_refs, ctx_slice))

    wd_apply = ProgressWatchdog(
        "ext_apply",
        total=len(pending_records) if pending_records else (len(items) if items else None),
        heartbeat_s=15.0,
        warn_item_s=10.0,
        logger=log,
    )

    # Batch pre-warm `query_embedding_cache.sqlite` once for Step 4c dense rescue queries
    dense_texts = list(
        dict.fromkeys(
            str(cit["source_anchor"].get("exact_text") or "").strip()
            for _m, _d, _s, cit, _r, _c in pending_records
            if len(str(cit["source_anchor"].get("exact_text") or "").strip()) >= 12
        )
    )
    if (
        dense_texts
        and SHARDS_DIR.resolve().is_relative_to(ROOT.resolve())
        and (run_dir is None or Path(run_dir).resolve().is_relative_to(ROOT.resolve()))
        and DB_PATH.is_file()
        and DB_PATH.resolve() == (ROOT / "local_db" / "sefaria.sqlite").resolve()
    ):
        try:
            import semantic_embeddings as sem_emb

            with open_sqlite(DB_PATH, readonly=True) as pre_con:
                if sem_emb.has_embeddings(pre_con):
                    sem_emb.encode_queries(
                        dense_texts, config=sem_emb.get_db_embedding_config(pre_con), prompt_kind="sources"
                    )
                if sem_emb.has_citation_fast_embeddings(pre_con):
                    sem_emb.encode_queries(dense_texts, config=sem_emb.config_for_profile("e5-small"))
        except Exception as exc:
            SKIPS.add("dense_rescue_prewarm_skipped", example=str(exc))

    # Pass 2: resolve via memory-bounded ProcessPoolExecutor for large workloads, or single in-process matcher
    workers = (
        resolve_worker_count(len(pending_records), cap=3, min_items=16, max_workers=max_workers)
        if DB_PATH.is_file()
        else 1
    )
    if workers > 1:
        worker_tasks = [
            (
                str(cit["citation_id"]),
                str(cit["display_ref_he"]),
                str(cit["source_anchor"]["exact_text"]),
                req_refs,
                str(cit["category"]),
                ctx_slice,
            )
            for _mid, _doc, _segs, cit, req_refs, ctx_slice in pending_records
        ]
        raw_worker_results = run_process_map(
            _resolve_ext_apply_worker,
            worker_tasks,
            cap=3,
            min_items=16,
            max_workers=workers,
            initializer=_init_ext_apply_worker,
            initargs=(str(DB_PATH),),
        )
        resolved_results = []
        for res_w, skip_deltas, skip_examples in raw_worker_results:
            resolved_results.append(res_w)
            for reason_k, delta_n in skip_deltas.items():
                ex_list = skip_examples.get(reason_k) or []
                for i_s in range(delta_n):
                    SKIPS.add(reason_k, example=(ex_list[i_s] if i_s < len(ex_list) else ""))
    else:
        resolved_results = []
        matcher = LocalMultiProviderMatcher()
        try:
            for _mid, _doc, _segs, cit, req_refs, ctx_slice in pending_records:
                cid = str(cit["citation_id"])
                wd_apply.start_item(cid)
                res = matcher.resolve(
                    cid,
                    cit["display_ref_he"],
                    cit["source_anchor"]["exact_text"],
                    req_refs,
                    cit["category"],
                    surrounding_context_he=ctx_slice,
                )
                wd_apply.end_item(cid, extra=f"resolved={bool(res.get('resolved'))}")
                resolved_results.append(res)
        finally:
            matcher.close()

    # Pass 3: apply resolved results deterministically to shards & audits in parent process
    for (mid, _doc, segs_by_idx, cit, req_refs, _ctx_slice), res in zip(pending_records, resolved_results, strict=True):
        cid = cit["citation_id"]
        anc = cit["source_anchor"]
        sref = (cit.get("sefaria_ref") or "").strip()
        if workers > 1:
            wd_apply.start_item(cid)
            wd_apply.end_item(cid, extra=f"resolved={bool(res.get('resolved'))}")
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
                    "anchor": trim_word_boundary(anc["exact_text"], 75),
                    "excerpt_prefix": trim_word_boundary(cit["canonical_excerpt_he"], 95),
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
            eff_checked = list(checked_by_cid.get(cid) or [])
            if not any(cp.get("status") == "no_confident_match" for cp in eff_checked):
                eff_checked.append(
                    {
                        "provider": "sefaria",
                        "query": str(cit.get("display_ref_he") or sref or "").strip(),
                        "status": "no_confident_match",
                        "detail": "Checked local sefaria.sqlite, external_segments, and dense matcher (Step 6C --apply).",
                    }
                )
            extra_meta_by_cid[cid] = {
                "requested_refs": req_refs or ([sref] if sref else []),
                "checked_providers": eff_checked,
                "candidate_leads": res.get("candidate_leads") or [],
            }

    # Ensure scoped shards carry authoritative source_license / source_version_* metadata
    # on every available citation & parallel (and clean unavailable ones).
    lic_resolver = slr.SourceLicenseResolver()
    for mid, doc in sorted(shard_docs.items()):
        if scoped_mids is not None and mid not in scoped_mids:
            continue
        if slr.enrich_shard_licenses(doc, lic_resolver):
            changed_mids.add(mid)

    # Score newly promoted citations and enforce status-lattice invariants before commit
    if promoted and DB_PATH.exists():
        from smlib.citation_scorer import CitationCorpusContext
        import shard_finalizer as sf

        promoted_mids = sorted({str(p["maamar_id"]) for p in promoted if p.get("maamar_id")})
        needed_refs = {
            str(c.get("sefaria_ref") or "").strip()
            for m_id in promoted_mids
            for c in (shard_docs[m_id].get("citations") or [])
            if str(c.get("sefaria_ref") or "").strip() and not _REG_ESR.is_external_ref(str(c.get("sefaria_ref") or ""))
        }
        score_ctx = CitationCorpusContext.from_sqlite(DB_PATH, needed_refs=needed_refs)
        with open_sqlite(DB_PATH, readonly=True) as sc_con:
            for m_id in promoted_mids:
                sf.score_and_enforce_status_lattice(
                    shard_docs[m_id], score_ctx, sqlite_conn=sc_con, audits_by_id=audits_by_id
                )
                changed_mids.add(m_id)

    changed_shard_writes = [
        (SHARDS_DIR / shard_docs[mid]["section_id"] / f"{mid}.json", shard_docs[mid]) for mid in sorted(changed_mids)
    ]
    commit_res = _rebuild_sources_and_manifest(
        shard_docs,
        audits_doc,
        {},
        changed_shard_writes=changed_shard_writes,
        extra_meta_by_cid=extra_meta_by_cid,
    )
    unresolved_doc = commit_res["unresolved_doc"]

    eff_lp = (
        resolve_learning_path(Path(run_dir), repo_root=ROOT)
        if run_dir
        else (DEFAULT_LEARNING_PATH if SHARDS_DIR.resolve().is_relative_to(ROOT.resolve()) else None)
    )
    if promoted and eff_lp is not None:
        ext_outcomes = [
            ExternalResolutionFeedback(
                maamar_id=str(p["maamar_id"]),
                display_ref_he=str(p["display_ref_he"]),
                sefaria_ref=str(p["sefaria_ref"]),
                source_provider=str(p["provider"]),
                anchor_text=str(p["anchor"]),
                accepted=True,
            )
            for p in promoted
        ]
        _prom_sig = hashlib.sha1(
            "\n".join(sorted(f"{p['maamar_id']}|{p['display_ref_he']}|{p['sefaria_ref']}" for p in promoted)).encode(
                "utf-8"
            )
        ).hexdigest()[:10]
        run_tag = f"ext_apply:{Path(run_dir).name}" if run_dir else f"ext_apply:{_prom_sig}"
        AdaptiveLearningStore.locked_update(
            eff_lp,
            lambda lstore: lstore.record_external_resolution_feedback(run_tag, ext_outcomes),
        )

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
    SKIPS.log_summary()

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


def _book_present_in_segments(cur: sqlite3.Cursor, book_title: str) -> bool:
    """Return True if any segment for English Sefaria `book_title` exists in `segments` (no homonym prefix collisions)."""
    bt = (book_title or "").strip()
    if not bt:
        return False
    for cand in (bt, bt.replace("_", " ")):
        lo, hi = sql_prefix_range(cand)
        row = cur.execute(
            "SELECT 1 FROM segments WHERE sefaria_ref >= ? AND sefaria_ref < ? "
            "AND (sefaria_ref = ? OR sefaria_ref GLOB ? OR sefaria_ref LIKE ?) "
            "AND category != 'shem_mishmuel' LIMIT 1",
            (lo, hi, cand, f"{cand} [0-9]*", f"{cand},%"),
        ).fetchone()
        if row is not None:
            return True
    return False


def audit_importable_unresolved_works(
    shard_docs: dict[str, JsonObject],
    *,
    sqlite_conn: sqlite3.Connection,
    run_dir: Path | None = None,
    gcs_catalog_path: Path | None = None,
    otzaria_catalog_path: Path | None = None,
    unresolved_path: Path | None = None,
    out_path: Path | None = None,
) -> JsonObject:
    """
    Audit unresolved citations in `shard_docs`, grouped by canonical Hebrew work title,
    against local `sqlite_conn` (`segments` + `external_segments`), `gcs_catalog.json`,
    and `otzaria_catalog.json`.
    """
    eff_gcs = (
        gcs_catalog_path if gcs_catalog_path is not None else (LOCAL_DB / "sefaria_raw" / "export" / "gcs_catalog.json")
    )
    eff_otz = otzaria_catalog_path if otzaria_catalog_path is not None else (CATALOGS_DIR / "otzaria_catalog.json")
    eff_unres = unresolved_path if unresolved_path is not None else UNRESOLVED_PATH
    eff_out = (
        out_path
        if out_path is not None
        else (
            (run_dir / "unresolved_work_audit.json")
            if run_dir is not None
            else (LOCAL_DB / "logs" / "unresolved_work_audit.json")
        )
    )

    checked_by_uid: dict[str, list[JsonObject]] = {}
    if eff_unres.exists():
        try:
            udoc = fast_loads(eff_unres.read_bytes())
            for ent in udoc.get("entries") or []:
                if isinstance(ent, dict) and ent.get("unresolved_id"):
                    checked_by_uid[str(ent["unresolved_id"])] = list(ent.get("checked_providers") or [])
        except (OSError, ValueError) as exc:
            log.warning("Could not parse unresolved catalog %s: %s", eff_unres, exc)

    reg = get_works_registry()
    reg_by_he_norm: dict[str, list[Any]] = {}
    for ent in reg.by_id.values():
        if ent.is_umbrella:
            continue
        for nm in (ent.sefer_he, *ent.aliases_he, *ent.external_work_he_aliases):
            k = hn.norm_quotes(str(nm or "")).strip()
            if k:
                reg_by_he_norm.setdefault(k, []).append(ent)

    gcs_by_title: dict[str, list[JsonObject]] = {}
    if eff_gcs.exists():
        try:
            gdoc = fast_loads(eff_gcs.read_bytes())
            for w in gdoc.get("works") or []:
                title = str(w.get("title") or "").strip()
                if title:
                    gcs_by_title.setdefault(title.lower(), []).append(
                        {"title": title, "gcs_name": str(w.get("gcs_name") or ""), "prefix": str(w.get("prefix") or "")}
                    )
        except (OSError, ValueError) as exc:
            log.warning("Could not parse GCS catalog %s: %s", eff_gcs, exc)

    otz_by_title: dict[str, list[JsonObject]] = {}
    if eff_otz.exists():
        try:
            odoc = fast_loads(eff_otz.read_bytes())
            if isinstance(odoc, list):
                for item in odoc:
                    if not isinstance(item, dict):
                        continue
                    t = hn.norm_quotes(str(item.get("title") or "")).strip()
                    if not t:
                        continue
                    entry = {
                        "title": str(item.get("title") or ""),
                        "path": str(item.get("path") or ""),
                        "owner": str(item.get("owner") or ""),
                    }
                    otz_by_title.setdefault(t, []).append(entry)
                    canon_t = uss.canonicalize_work_title_he(t)
                    if canon_t and canon_t != t:
                        otz_by_title.setdefault(canon_t, []).append(entry)
        except (OSError, ValueError) as exc:
            log.warning("Could not parse Otzaria catalog %s: %s", eff_otz, exc)

    cur = sqlite_conn.cursor()
    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    has_segments = "segments" in tables
    has_ext = "external_segments" in tables
    ext_works_norm: set[str] = set()
    if has_ext:
        for (wh,) in cur.execute("SELECT DISTINCT work_he FROM external_segments WHERE work_he != ''"):
            nw = uss.canonicalize_work_title_he(str(wh or ""))
            if nw:
                ext_works_norm.add(nw)
            raw_nw = hn.norm_quotes(str(wh or "")).strip()
            if raw_nw:
                ext_works_norm.add(raw_nw)

    groups: dict[str, JsonObject] = {}
    total_unresolved = 0
    for mid in sorted(shard_docs):
        doc = shard_docs[mid]
        for cit in doc.get("citations") or []:
            ver = cit.get("verification") or {}
            is_unavail = (
                not cit.get("source_text_available", True)
                or cit.get("source_provider") == "unavailable"
                or ver.get("status") == "unconfirmed_marked_circle"
                or bool((cit.get("unresolved_source_id") or "").strip())
            )
            if not is_unavail:
                continue
            total_unresolved += 1
            cid = str(cit.get("citation_id") or "")
            disp = str(cit.get("display_ref_he") or "").strip()
            sref = str(cit.get("sefaria_ref") or "").strip()
            req_refs = [r for r in (cit.get("requested_refs") or []) if isinstance(r, str) and r.strip()]
            exact_text = str((cit.get("source_anchor") or {}).get("exact_text") or "")

            work_he, _locator_he, _author_he, _disp_en = uss.parse_work_and_locus(disp, req_refs)
            canon_work = uss.canonicalize_work_title_he(work_he or disp) or "מקור-לא-מזוהה"

            unavail_cat, _, _ = uss.classify_unavailability(disp, exact_text, req_refs, [], [])
            is_oral = (
                unavail_cat == "oral_or_family_tradition"
                or cit.get("unavailability_category") == "oral_or_family_tradition"
            )

            cand_srefs: list[str] = []
            if sref and not sref.startswith(hrd.EXTERNAL_REF_PREFIXES) and not re.search(r"[\u0590-\u05ff]", sref):
                cand_srefs.append(sref)
            cand_srefs.extend(
                rr
                for rr in req_refs
                if not rr.startswith(hrd.EXTERNAL_REF_PREFIXES) and not re.search(r"[\u0590-\u05ff]", rr)
            )
            cand_srefs.extend(
                mr
                for mr in hebrew_display_to_sefaria_refs(disp, req_refs)
                if mr and not mr.startswith(hrd.EXTERNAL_REF_PREFIXES) and not re.search(r"[\u0590-\u05ff]", mr)
            )

            grp = groups.setdefault(
                canon_work,
                {
                    "work_title_he": canon_work,
                    "citation_count": 0,
                    "oral_count": 0,
                    "non_oral_count": 0,
                    "already_searched_count": 0,
                    "citation_ids": [],
                    "maamar_ids": set(),
                    "sample_displays": [],
                    "candidate_sefaria_refs": [],
                },
            )
            uid = str(cit.get("unresolved_source_id") or (f"unres-{cid}" if cid else ""))
            cps = checked_by_uid.get(uid, [])
            is_already_searched = cit.get("unavailability_category") == "locus_not_matched_in_available_text" or any(
                cp.get("status") == "no_confident_match" for cp in cps
            )
            grp["citation_count"] += 1
            if is_oral:
                grp["oral_count"] += 1
            else:
                grp["non_oral_count"] += 1
                if is_already_searched:
                    grp["already_searched_count"] += 1
            if cid and cid not in grp["citation_ids"]:
                grp["citation_ids"].append(cid)
            grp["maamar_ids"].add(mid)
            if disp and disp not in grp["sample_displays"] and len(grp["sample_displays"]) < 5:
                grp["sample_displays"].append(disp)
            for cr in cand_srefs:
                if cr not in grp["candidate_sefaria_refs"]:
                    grp["candidate_sefaria_refs"].append(cr)

    buckets: dict[str, list[JsonObject]] = {
        "already_in_sqlite_needs_recheck": [],
        "available_in_open_catalog_not_indexed": [],
        "partial_work_missing_loci": [],
        "checked_no_exact_match": [],
        "oral_or_family_tradition": [],
        "print_only_gap": [],
    }
    works_list: list[JsonObject] = []

    for canon_work in sorted(groups):
        grp = groups[canon_work]
        cand_srefs: list[str] = grp["candidate_sefaria_refs"]
        book_titles_en: list[str] = []
        he_aliases: set[str] = {canon_work, hn.norm_quotes(canon_work).strip()}
        for ent in reg_by_he_norm.get(canon_work, []):
            sefer_candidates = [
                ent.sefer_en,
                *ent.aliases_en,
                *[pfx.rstrip(" ,:") for pfx in ent.sefaria_prefixes],
                *[pb[1] for pb in ent.provider_bindings if pb[0] == "sefaria" and pb[1]],
            ]
            for st in sefer_candidates:
                if st and st not in book_titles_en:
                    book_titles_en.append(st)
            for nm in (ent.sefer_he, *ent.aliases_he, *ent.external_work_he_aliases):
                k = hn.norm_quotes(str(nm or "")).strip()
                if k:
                    he_aliases.add(k)
        for cr in cand_srefs:
            base = re.sub(r"\s+\d+[ab]?(?::\d+)*$", "", cr.split(",", 1)[0]).strip()
            if base and base not in book_titles_en:
                book_titles_en.append(base)

        exact_locus_in_sqlite = False
        book_in_sqlite_segments = False
        if has_segments:
            for cr in cand_srefs:
                if ref_or_descendant_in_segments(cur, ftr.ref_aliases(cr)):
                    exact_locus_in_sqlite = True
                    book_in_sqlite_segments = True
                    break
            if not book_in_sqlite_segments:
                for bt in book_titles_en:
                    if _book_present_in_segments(cur, bt):
                        book_in_sqlite_segments = True
                        break

        book_in_ext_segments = bool(has_ext and (he_aliases & ext_works_norm))

        gcs_matches: list[JsonObject] = []
        seen_gcs: set[str] = set()
        for bt in book_titles_en:
            for m in gcs_by_title.get(bt.lower(), []):
                if m["title"] not in seen_gcs:
                    seen_gcs.add(m["title"])
                    gcs_matches.append(m)

        otz_matches: list[JsonObject] = []
        seen_otz: set[str] = set()
        for ha in sorted(he_aliases):
            for m in otz_by_title.get(ha, []):
                if m["path"] not in seen_otz:
                    seen_otz.add(m["path"])
                    otz_matches.append(m)

        all_non_oral_checked = grp["non_oral_count"] > 0 and grp["already_searched_count"] >= grp["non_oral_count"]
        if grp["oral_count"] == grp["citation_count"]:
            bucket = "oral_or_family_tradition"
        elif exact_locus_in_sqlite or (book_in_sqlite_segments and not cand_srefs) or book_in_ext_segments:
            bucket = "checked_no_exact_match" if all_non_oral_checked else "already_in_sqlite_needs_recheck"
        elif book_in_sqlite_segments and cand_srefs and not exact_locus_in_sqlite:
            bucket = "partial_work_missing_loci"
        elif gcs_matches or otz_matches:
            bucket = "checked_no_exact_match" if all_non_oral_checked else "available_in_open_catalog_not_indexed"
        else:
            bucket = "print_only_gap"

        rec = {
            "work_title_he": canon_work,
            "bucket": bucket,
            "citation_count": grp["citation_count"],
            "oral_count": grp["oral_count"],
            "non_oral_count": grp["non_oral_count"],
            "maamar_ids": sorted(grp["maamar_ids"]),
            "citation_ids": sorted(grp["citation_ids"]),
            "sample_displays": grp["sample_displays"],
            "candidate_sefaria_refs": cand_srefs[:10],
            "book_titles_en": book_titles_en[:6],
            "in_sqlite_segments": book_in_sqlite_segments,
            "exact_locus_in_sqlite": exact_locus_in_sqlite,
            "in_external_segments": book_in_ext_segments,
            "gcs_matches": gcs_matches[:5],
            "otzaria_matches": otz_matches[:5],
        }
        buckets[bucket].append(rec)
        works_list.append(rec)

    bucket_counts = {k: len(v) for k, v in buckets.items()}
    actionable = (
        bucket_counts["already_in_sqlite_needs_recheck"]
        + bucket_counts["available_in_open_catalog_not_indexed"]
        + bucket_counts["partial_work_missing_loci"]
    )
    report = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_dir": str(run_dir) if run_dir is not None else None,
        "summary": {
            "total_unresolved_citations": total_unresolved,
            "unique_works": len(works_list),
            "buckets": bucket_counts,
            "actionable_work_count": actionable,
        },
        "buckets": buckets,
        "works": works_list,
    }
    atomic_write_json(eff_out, report)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-provider external source resolution for Shem MiShmuel")
    ap.add_argument("--scan-corpus", action="store_true", help="Scan all data/maamarim shards")
    ap.add_argument("--run-dir", default=None, help="Optional run directory scope")
    ap.add_argument(
        "--fetch-only", action="store_true", help="Fetch missing texts into local_db/external_sources and cited_refs"
    )
    ap.add_argument(
        "--apply",
        action="store_true",
        help="Index offline caches, promote deterministic matches, strip placeholders, and rebuild unresolved_sources.json",
    )
    ap.add_argument(
        "--audit-importable-works",
        action="store_true",
        help="Audit unresolved works against SQLite, GCS catalog, and Otzaria catalog",
    )
    ap.add_argument(
        "--fetch-jewishbooks",
        action="store_true",
        help="Fetch Avnei Nezer and seed works from wiki.jewishbooks.org.il without rescanning citations",
    )
    ap.add_argument(
        "--jewishbooks-work",
        action="append",
        default=[],
        help="Additional work title(s) to fetch from wiki.jewishbooks.org.il",
    )
    ap.add_argument(
        "--index-only",
        action="store_true",
        help="Index cached external sources into local_db/sefaria.sqlite without modifying data/ shards",
    )
    args = ap.parse_args()

    if args.fetch_jewishbooks or args.jewishbooks_work:
        targets = list(
            dict.fromkeys(list(JEWISHBOOKS_SEED_WORKS) + [w.strip() for w in args.jewishbooks_work if w.strip()])
        )
        total_pages = 0
        for work in targets:
            pages = fetch_jewishbooks_work(work, max_pages=1500)
            total_pages += len(pages)
            print(f"[JewishBooks Wiki] '{work}': cached/fetched {len(pages)} page(s).")
        print(f"[JewishBooks Wiki] Total pages ready: {total_pages}.")
        if args.index_only:
            return index_external_caches_into_sqlite(force=True)
        return 0

    if args.index_only:
        return index_external_caches_into_sqlite(force=True)

    if not args.scan_corpus and not args.run_dir:
        ap.error("Specify --scan-corpus or --run-dir <path> (or --fetch-jewishbooks / --index-only)")
    if not args.fetch_only and not args.apply and not args.audit_importable_works:
        ap.error("Specify --fetch-only, --apply, or --audit-importable-works")

    run_dir = Path(args.run_dir) if args.run_dir else None
    shard_docs, items = collect_target_items_from_corpus(run_dir=run_dir)
    print(f"Found {len(items)} external/unavailable citation(s) across corpus.")

    if args.fetch_only:
        return run_fetch_only(items)
    rc = 0
    if args.apply:
        rc = run_apply(shard_docs, items, run_dir=run_dir)
    if args.audit_importable_works:
        scoped_docs = shard_docs
        if run_dir is not None:
            run_mids_set: set[str] = set()
            run_secs_set: set[str] = set()
            det_p = run_dir / "deterministic_packets.json"
            if det_p.exists():
                for dp in fast_loads(det_p.read_bytes()):
                    if isinstance(dp, dict) and dp.get("maamar_id"):
                        run_mids_set.add(str(dp["maamar_id"]))
            plan_path = run_dir / "range_plan.json"
            if plan_path.exists():
                from smlib.schemas import load_range_plan

                plan_obj = load_range_plan(run_dir)
                run_secs_set.update(s.lower() for s in plan_obj.section_ids)
            if run_mids_set or run_secs_set:
                scoped_docs = {
                    m: d
                    for m, d in shard_docs.items()
                    if (m in run_mids_set) or (str(d.get("section_id") or "").lower() in run_secs_set)
                }
        with open_sqlite(DB_PATH, readonly=True) as audit_conn:
            rep = audit_importable_unresolved_works(scoped_docs, sqlite_conn=audit_conn, run_dir=run_dir)
        s = rep["summary"]
        print(
            f"UNRESOLVED WORK AUDIT COMPLETE: total_unresolved={s['total_unresolved_citations']}, "
            f"unique_works={s['unique_works']}, buckets={s['buckets']}"
        )
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
