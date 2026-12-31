#!/usr/bin/env python3
"""
Zero-Token Hebrew Reference Resolver & Non-Classical Work Filter for Shem MiShmuel.

Deterministically resolves any Sefaria English reference into complete, idiomatic
Rabbinic Hebrew hierarchy (`display_ref_he`) using:
  1. Cached local Sefaria payloads (`local_db/sefaria.sqlite` `seg_he_refs`,
     `local_db/sefaria_raw/*_links.json` `sourceHeRef`, `corpus/*.json` `heRef` /
     `heSectionRef`, `cocitations/*.json`, and `index_*.json` recursive `schema.nodes`).
  2. Complete canonical Hebrew tables for Tanakh, Bavli, Yerushalmi, Mishnah/Tosefta,
     Midrashim, Zohar, all 83 sections of Rambam's Mishneh Torah, Tur, Shulchan Arukh,
     Rishonim/Commentators, Maharal, Kabbalah, and Chassidus (+ 54 Torah Parshiyot
     and Moadim sub-nodes).

Never silently deletes `[A-Za-z]+`; raises `ValueError` (or returns explicit error in
validation mode) if any reference cannot be resolved completely into Hebrew.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "local_db" / "sefaria_raw"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

ASCII_ALPHA_RE = re.compile(r"[A-Za-z]")
DOUBLE_SPACE_RE = re.compile(r"\s{2,}")
HEB_CHAR_RE = re.compile(r"[\u05D0-\u05EA]")

# Make sibling modules (`hebrew_ref_data`, `smlib`) importable even when this file is loaded by path.
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.append(str(_SCRIPTS_DIR))

from smlib.hebrew_ref_data import (
    BAVLI_TRACTATES_HE,
    BOOK_ORDER_META as BOOK_ORDER_META,
    CANONICAL_PREFIX_HE,
    COMMENTATOR_PREFIXES_HE,
    CORPUS_META,
    EXACT_REF_OVERRIDES,
    EXTERNAL_HE_BOOK_META as EXTERNAL_HE_BOOK_META,
    EXTERNAL_REF_PREFIXES as EXTERNAL_REF_PREFIXES,
    MISHNEH_TORAH_HILCHOT_HE as MISHNEH_TORAH_HILCHOT_HE,
    NON_CLASSICAL_BLACKLIST as NON_CLASSICAL_BLACKLIST,
    SHARED_TITLES_HE,
    SHEM_MISHMUEL_NODES_HE as SHEM_MISHMUEL_NODES_HE,
    SORTED_BAVLI_PREFIXES,
    SORTED_BOOK_META_PREFIXES,
    SORTED_CANONICAL_PREFIX_KEYS,
    SORTED_CANONICAL_PREFIXES as SORTED_CANONICAL_PREFIXES,
    SORTED_EXTERNAL_HE_BOOK_META as SORTED_EXTERNAL_HE_BOOK_META,
    SORTED_TANACH_BOOKS,
    TANACH_BOOKS_HE as TANACH_BOOKS_HE,
)
from smlib.hebrew_norm import (
    parse_hebrew_gematria,
    int_to_hebrew_gematria as _smlib_int_to_hebrew_gematria,
    norm_quotes,
    parse_canonical_hebrew_gematria as _smlib_parse_canonical_hebrew_gematria,
    parse_spelled_hebrew_letter_numeral as _smlib_parse_spelled_letter_numeral,
)
from smlib.hebrew_text import clean_html
from smlib.io import fast_loads, get_process_corpus_epoch_seq, get_sqlite_corpus_epoch, open_sqlite
from smlib.logging_utils import SkipCounter, get_logger, record_pipeline_issue
from smlib.work_matcher import norm_work_title, resolve_external_book_meta
from smlib.works_registry import get_works_registry
from smlib.year_refs import has_hebrew_year, is_year_indexed_ref, lookup_year_he

LOG = get_logger("hebrew_ref_resolver")
ISSUE_STAGE = "hebrew_ref_resolver"
# Override (e.g. in tests / dry runs) to redirect pipeline-issue records; None -> smlib default
# (`local_db/logs/pipeline_issues.jsonl`).
ISSUES_LOG_PATH: Path | None = None


_HE_CLASSICAL_TANACH_REV: dict[str, str] = {
    **{he_b: en_b for en_b, (he_b, _ord_b) in TANACH_BOOKS_HE.items() if not en_b.startswith(("1 ", "2 "))},
    "ישעיה": "Isaiah",
    "ירמיה": "Jeremiah",
    "תהילים": "Psalms",
    "תהלים": "Psalms",
    'דה"א': "I Chronicles",
    'דה"ב': "II Chronicles",
    'שה"ש': "Song of Songs",
}
_HE_CLASSICAL_BAVLI_REV: dict[str, str] = {he_t: en_t for en_t, he_t in BAVLI_TRACTATES_HE.items()}
_HE_CLASSICAL_MIDRASH_REV: dict[str, str] = {
    "בראשית רבה": "Bereishit Rabbah",
    'ב"ר': "Bereishit Rabbah",
    'מד"ר בראשית': "Bereishit Rabbah",
    "שמות רבה": "Shemot Rabbah",
    'שמו"ר': "Shemot Rabbah",
    "ויקרא רבה": "Vayikra Rabbah",
    "במדבר רבה": "Bamidbar Rabbah",
    "דברים רבה": "Devarim Rabbah",
    "מדרש תנחומא": "Midrash Tanchuma",
    "תנחומא": "Midrash Tanchuma",
    "מכילתא": "Mekhilta d'Rabbi Yishmael",
    "זוהר חדש": "Zohar Chadash",
    "תיקוני זוהר": "Tikkunei Zohar",
    "תיקוני הזוהר": "Tikkunei Zohar",
}
_HE_CLASSICAL_BOOKS_SORTED: tuple[tuple[str, str, str], ...] = tuple(
    sorted(
        (
            *((k, v, "tanach") for k, v in _HE_CLASSICAL_TANACH_REV.items()),
            *((k, v, "bavli") for k, v in _HE_CLASSICAL_BAVLI_REV.items()),
            *((k, v, "midrash") for k, v in _HE_CLASSICAL_MIDRASH_REV.items()),
        ),
        key=lambda row: -len(row[0]),
    )
)


def parse_hebrew_classical_ref(raw_he: str) -> str:
    """Parse a Hebrew Tanach/Bavli/Midrash locus like `בראשית מח י` or `יומא עב:` into canonical Sefaria ref."""
    cleaned = re.sub(r"[(),]", " ", norm_quotes((raw_he or "").strip()))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return ""
    for he_b, en_b, kind in _HE_CLASSICAL_BOOKS_SORTED:
        if not (cleaned == he_b or cleaned.startswith(he_b + " ")):
            continue
        rest = cleaned[len(he_b) :].strip()
        if not rest:
            return ""
        rest_clean = re.sub(r"[\"'״׳]", "", rest)
        rest_clean = re.sub(r"^דף\s+", "", rest_clean).strip()
        if not rest_clean:
            return ""
        if kind == "bavli":
            m_daf = re.match(r"^([א-ת]+|\d+)(?:([:.])|\s+ע([אב]))?$", rest_clean)
            if m_daf:
                daf_tok = m_daf.group(1)
                amud = "b" if (m_daf.group(2) == ":" or m_daf.group(3) == "ב") else "a"
                daf_n = (
                    int(daf_tok) if daf_tok.isdigit() else _smlib_parse_canonical_hebrew_gematria(daf_tok, max_val=176)
                )
                if daf_n and 2 <= daf_n <= 176:
                    return f"{en_b} {daf_n}{amud}"
            continue
        parts = [p for p in re.split(r"[:.\s]+", rest_clean) if p]
        if len(parts) == 2:
            c1 = (
                int(parts[0])
                if parts[0].isdigit()
                else (
                    _smlib_parse_canonical_hebrew_gematria(parts[0], max_val=150)
                    or _smlib_parse_spelled_letter_numeral(parts[0])
                )
            )
            c2 = (
                int(parts[1])
                if parts[1].isdigit()
                else (
                    _smlib_parse_canonical_hebrew_gematria(parts[1], max_val=176)
                    or _smlib_parse_spelled_letter_numeral(parts[1])
                )
            )
            if c1 and c2 and 1 <= c1 <= 150 and 1 <= c2 <= 176:
                return f"{en_b} {c1}:{c2}"
    return ""


def strip_external_ref_prefix(sefaria_ref: str) -> tuple[str | None, str]:
    """Return `(provider_prefix, inner_hebrew_ref)` if `sefaria_ref` uses an external provider tag."""
    reg = get_works_registry()
    prov = reg.extract_provider_from_ref(sefaria_ref)
    if prov is None:
        return None, (sefaria_ref or "").strip()
    return prov, reg.strip_external_ref_prefix(sefaria_ref)


_CACHE_LOADED = False
_CACHE_KEY: tuple[Path, Path, int] | None = None
_CACHE_STAT_SIG: tuple[Any, ...] | None = None
_EXACT_HE_REFS: dict[str, str] = {}
_PREFIX_HE_MAP: dict[str, str] = {}
_SORTED_PREFIX_HE_KEYS: tuple[str, ...] = ()
# Diagnostics from the most recent `_load_local_cache` run (counts only; safe to inspect in tests).
CACHE_LOAD_STATS: dict[str, Any] = {}

# ---- `_normalize_hebrew_ref` rules (evaluated in order) ----
# (compiled regex, replacement) prefix rewrites applied to every raw Hebrew ref.
_HE_PREFIX_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    # Mishneh Torah -> רמב"ם
    (re.compile(r"^משנה תורה,\s*הלכות\b"), 'רמב"ם, הלכות'),
    (re.compile(r"^משנה תורה,\s*"), 'רמב"ם, '),
    # Zohar normalization
    (re.compile(r"^ספר הזהר,\s*"), "זוהר הקדוש, "),
    (re.compile(r"^(?:ספר ה?זוהר|הזהר|זוהר),\s*"), "זוהר הקדוש, "),
)
# (sefaria_ref prefix, Hebrew work title): when the Sefaria ref is a comma-hierarchy work but the
# Hebrew string reads "<title> <node>", insert the hierarchy comma -> "<title>, <node>".
_HE_TITLE_COMMA_RULES: tuple[tuple[str, str], ...] = (
    ("Zohar, ", "זוהר הקדוש"),
    ("Midrash Tanchuma, ", "מדרש תנחומא"),
    ("Midrash Tanchuma Buber, ", "מדרש תנחומא (בובר)"),
)


# ---- `validate_display_ref_completeness` hierarchy rules (first failing rule wins) ----
class DisplayRefRule(NamedTuple):
    """A rule applies when `sref` starts with one of `sref_prefixes` (any sref if empty), contains
    `sref_contains` (if set) and has >= `min_sref_commas` commas. It FAILS when the display string
    has fewer than `min_disp_commas` commas or contains none of `required_any_tokens` (if set)."""

    sref_prefixes: tuple[str, ...]
    sref_contains: str | None
    min_sref_commas: int
    min_disp_commas: int
    required_any_tokens: tuple[str, ...]
    message: str  # str.format template with {sref} and {disp}


# Refs exempt from hierarchy rules (liturgy / external providers are free-form Hebrew).
_DISPLAY_EXEMPT_PREFIXES: tuple[str, ...] = (
    "Siddur Ashkenaz,",
    "Siddur Sefard,",
    "Siddur Edot HaMizrach,",
    "Machzor ",
    "Pesach Haggadah",
    "Selichot",
    "Selichos",
    "Kinot",
    "Zemirot",
    "Zemiros",
    "Yotzrot",
    "Ma'oz Tzur",
    "Maoz Tzur",
    "Al HaNissim",
)

DISPLAY_REF_RULES: tuple[DisplayRefRule, ...] = (
    DisplayRefRule(
        (), "Rabbah", 0, 0, ("רבה",), "Midrash Rabbah missing 'רבה' in display_ref_he '{disp}' for '{sref}'"
    ),
    DisplayRefRule(
        ("Mishneh Torah, ",),
        None,
        0,
        1,
        ("הלכות", "הקדמה", "סדר התפילות"),
        "Mishneh Torah ref '{sref}' missing hilchot/chelek in '{disp}'",
    ),
    DisplayRefRule(
        (
            "Zohar, ",
            "Midrash Tanchuma, ",
            "Midrash Tanchuma Buber, ",
            "Shulchan Arukh, ",
            "Tur, ",
            "Chiddushei HaRim on Torah, ",
            "Gevurot Hashem, ",
            "Sha'ar HaPesukim, ",
            "Sha'ar HaKavanot, ",
            "Pri Etz Chaim, ",
        ),
        None,
        0,
        1,
        (),
        "Multi-part ref '{sref}' missing hierarchy comma in '{disp}'",
    ),
    DisplayRefRule(
        ("Sefat Emet, ",),
        None,
        2,
        2,
        (),
        "Sefat Emet 3-part ref '{sref}' missing volume/parsha comma hierarchy in '{disp}'",
    ),
)


def _first_failing_display_rule(sref: str, disp: str) -> DisplayRefRule | None:
    n_sref_commas = sref.count(",")
    n_disp_commas = disp.count(",")
    for rule in DISPLAY_REF_RULES:
        if rule.sref_prefixes and not sref.startswith(rule.sref_prefixes):
            continue
        if rule.sref_contains is not None and rule.sref_contains not in sref:
            continue
        if n_sref_commas < rule.min_sref_commas:
            continue
        if n_disp_commas < rule.min_disp_commas or (
            rule.required_any_tokens and not any(tok in disp for tok in rule.required_any_tokens)
        ):
            return rule
    return None


def is_non_classical_ref(sefaria_ref: str) -> bool:
    """Return True if a Sefaria ref belongs to a blacklisted modern/duplicate work."""
    ext_prov, _ = strip_external_ref_prefix(sefaria_ref)
    if ext_prov is not None:
        return False
    return get_works_registry().is_non_classical_text(sefaria_ref)


def int_to_hebrew_gematria(n: int) -> str:
    """Format positive integer n into standard Hebrew gematria with geresh/gershayim."""
    return _smlib_int_to_hebrew_gematria(n)


def format_sec_nums_he(sec_str: str) -> str:
    """Convert Sefaria numeric/range locators (e.g. '9:2', '1:20-2:28') into gematria."""
    if not sec_str:
        return ""
    s = sec_str.strip()
    if "-" in s or "–" in s:
        parts = re.split(r"[-–]", s, maxsplit=1)
        if len(parts) == 2:
            left = format_sec_nums_he(parts[0])
            right = format_sec_nums_he(parts[1])
            return f"{left}–{right}" if right else left
    segs = [p.strip() for p in s.split(":") if p.strip()]
    out_segs: list[str] = []
    for p in segs:
        if p.isdigit():
            out_segs.append(int_to_hebrew_gematria(int(p)))
        else:
            m = re.match(r"^(\d+)([ab])$", p)
            if m:
                daf = int_to_hebrew_gematria(int(m.group(1)))
                am = "ע״א" if m.group(2) == "a" else "ע״ב"
                out_segs.append(f"{daf} {am}")
            else:
                out_segs.append(p)
    return ":".join(out_segs)


def _extract_index_title_pair(node: dict[str, Any]) -> tuple[str, str]:
    """Extract primary (en, he) titles from a Sefaria index schema node."""
    titles = node.get("titles") or []
    shared = (node.get("sharedTitle") or "").strip()
    en = (
        (node.get("title") or "").strip()
        or shared
        or next((t.get("text", "") for t in titles if t.get("lang") == "en" and t.get("primary")), "")
        or next((t.get("text", "") for t in titles if t.get("lang") == "en"), "")
        or (node.get("key") or "").strip()
    )
    he = (
        (node.get("heTitle") or "").strip()
        or next((t.get("text", "") for t in titles if t.get("lang") == "he" and t.get("primary")), "")
        or next((t.get("text", "") for t in titles if t.get("lang") == "he"), "")
        or SHARED_TITLES_HE.get(shared, "")
        or SHARED_TITLES_HE.get(en, "")
    )
    return en.strip(), he.strip()


def _walk_schema_node(node: dict[str, Any], en_prefix: str = "", he_prefix: str = "") -> None:
    en_t, he_t = _extract_index_title_pair(node)
    if node.get("isDefault") or (en_t == "default" and not he_t):
        full_en, full_he = en_prefix, he_prefix
    else:
        full_en = f"{en_prefix}, {en_t}" if en_prefix and en_t else (en_t or en_prefix)
        full_he = f"{he_prefix}, {he_t}" if he_prefix and he_t else (he_t or he_prefix)
    if full_en and full_he and not ASCII_ALPHA_RE.search(full_he):
        _PREFIX_HE_MAP.setdefault(full_en, full_he)
    for child in node.get("nodes", []) or []:
        _walk_schema_node(child, full_en, full_he)


def _unwrap_cache_envelope(obj: Any) -> Any:
    """Return the payload of a `smlib.sefaria_client` cache envelope, or `obj` unchanged."""
    if isinstance(obj, dict) and "schema_version" in obj and "data" in obj:
        return obj.get("data")
    return obj


def _read_cache_json(path: Path, skips: SkipCounter) -> tuple[bool, Any]:
    """Parse one cached JSON file (envelope-unwrapped). Returns `(ok, payload)`; failures are counted."""
    try:
        obj = fast_loads(path.read_bytes())
    except (OSError, ValueError) as exc:  # JSONDecodeError / UnicodeDecodeError are ValueErrors
        skips.add(f"unreadable_json:{type(exc).__name__}", example=str(path))
        return False, None
    return True, _unwrap_cache_envelope(obj)


def _load_sqlite_he_refs() -> int:
    """Load exact `sefaria_ref -> he_ref` pairs from the local SQLite cache (read-only). Returns count."""
    n = 0
    try:
        with open_sqlite(DB_PATH, readonly=True) as conn:
            try:
                has_shr = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='seg_he_refs'"
                ).fetchone()
                if has_shr:
                    for sref, href in conn.execute("SELECT sefaria_ref, he_ref FROM seg_he_refs"):
                        if sref and href and not ASCII_ALPHA_RE.search(href):
                            _EXACT_HE_REFS[sref] = href
                            n += 1
                cols = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
                if "he_ref" in cols:
                    if has_shr and n > 0:
                        for sref, href in conn.execute(
                            "SELECT s.sefaria_ref, s.he_ref FROM segments s "
                            "WHERE s.he_ref != '' "
                            "AND NOT EXISTS (SELECT 1 FROM seg_he_refs r WHERE r.sefaria_ref = s.sefaria_ref)"
                        ):
                            if sref and href and not ASCII_ALPHA_RE.search(href):
                                _EXACT_HE_REFS[sref] = href
                                n += 1
                    else:
                        for sref, href in conn.execute("SELECT sefaria_ref, he_ref FROM segments WHERE he_ref != ''"):
                            if sref and href and not ASCII_ALPHA_RE.search(href):
                                _EXACT_HE_REFS[sref] = href
                                n += 1
            except sqlite3.Error as exc:
                LOG.warning("SQLite he_ref query failed on %s (loaded %d rows before error): %s", DB_PATH, n, exc)
                record_pipeline_issue(
                    ISSUE_STAGE,
                    "sqlite_query_failed",
                    f"he_ref query failed on {DB_PATH}: {exc}",
                    log_path=ISSUES_LOG_PATH,
                    db_path=str(DB_PATH),
                    rows_loaded=n,
                )
    except sqlite3.Error as exc:
        LOG.warning("Cannot open %s read-only: %s", DB_PATH, exc)
        record_pipeline_issue(
            ISSUE_STAGE,
            "sqlite_open_failed",
            f"Cannot open {DB_PATH}: {exc}",
            log_path=ISSUES_LOG_PATH,
            db_path=str(DB_PATH),
        )
        return 0
    return n


_CACHE_LOCK = threading.RLock()
_RESOLVED_PATH_CACHE: dict[tuple[Path, Path], tuple[Path, Path]] = {}


def _db_stat_sig(db_path: Path, raw_dir: Path) -> tuple[Any, ...]:
    """Fast thread-safe `os.stat` + in-process epoch sequence signature so `_load_local_cache` avoids reopening SQLite."""
    epoch_seq = get_process_corpus_epoch_seq()
    pair_key = (db_path, raw_dir)
    with _CACHE_LOCK:
        resolved_pair = _RESOLVED_PATH_CACHE.get(pair_key)
        if resolved_pair is None:
            resolved_pair = (
                db_path if db_path.is_absolute() else db_path.resolve(),
                raw_dir if raw_dir.is_absolute() else raw_dir.resolve(),
            )
            if len(_RESOLVED_PATH_CACHE) > 32:
                _RESOLVED_PATH_CACHE.clear()
            _RESOLVED_PATH_CACHE[pair_key] = resolved_pair
    db_res, raw_res = resolved_pair
    db_sig: tuple[int, int] | None = None
    wal_sig: tuple[int, int] | None = None
    try:
        st = db_res.stat()
        db_sig = (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        db_sig = None
    if db_sig is not None:
        try:
            wst = Path(f"{db_res}-wal").stat()
            wal_sig = (int(wst.st_mtime_ns), int(wst.st_size))
        except OSError:
            wal_sig = None
    return (db_res, raw_res, db_sig, wal_sig, epoch_seq)


def _load_local_cache(force: bool = False) -> None:
    """Lazy-load exact Sefaria Hebrew refs and index schema hierarchies from local cache.

    `_CACHE_LOADED` is set only after the load completes (recoverable per-source errors are logged
    and recorded in `pipeline_issues.jsonl`; an unexpected exception leaves it False so the next
    call retries instead of serving a half-built cache). Globs are sorted so `setdefault` winners
    are deterministic across filesystems. Reloads automatically when `DB_PATH`, `RAW_DIR`, or the
    SQLite `corpus_epoch` changes, or when `force=True`.
    """
    global _CACHE_LOADED, _CACHE_KEY, _CACHE_STAT_SIG, _SORTED_PREFIX_HE_KEYS
    with _CACHE_LOCK:
        cur_stat_sig = _db_stat_sig(DB_PATH, RAW_DIR)
        if _CACHE_LOADED and not force and _CACHE_STAT_SIG == cur_stat_sig:
            return
        cur_key = (
            DB_PATH.resolve(),
            RAW_DIR.resolve(),
            get_sqlite_corpus_epoch(DB_PATH) if DB_PATH.exists() else -1,
        )
        if _CACHE_LOADED and not force and _CACHE_KEY == cur_key:
            _CACHE_STAT_SIG = cur_stat_sig
            return
        _EXACT_HE_REFS.clear()
        _PREFIX_HE_MAP.clear()
        _SORTED_PREFIX_HE_KEYS = ()
        _CACHE_LOADED = False
        _CACHE_KEY = None
        _CACHE_STAT_SIG = None

        skips = SkipCounter("hebrew_ref_resolver_cache", logger=LOG)
        stats: dict[str, Any] = {"sqlite_rows": 0, "index_files": 0, "text_files": 0, "link_files": 0}

        if DB_PATH.exists():
            stats["sqlite_rows"] = _load_sqlite_he_refs()

        if RAW_DIR.exists():
            # Index JSON trees (both root index_*.json and vague_sources/indexes/*.json)
            idx_files = sorted(RAW_DIR.glob("index_*.json")) + sorted(
                (RAW_DIR / "vague_sources" / "indexes").glob("*.json")
            )
            stats["index_files"] = len(idx_files)
            for jf in idx_files:
                ok, data = _read_cache_json(jf, skips)
                if not ok:
                    continue
                if isinstance(data, dict) and "schema" in data:
                    _walk_schema_node(data["schema"])

            # Text JSON payloads (corpus/*.json + vague_sources/texts/*.json)
            txt_files = sorted((RAW_DIR / "corpus").glob("*.json")) + sorted(
                (RAW_DIR / "vague_sources" / "texts").glob("*.json")
            )
            stats["text_files"] = len(txt_files)
            for tf in txt_files:
                ok, data = _read_cache_json(tf, skips)
                if not ok:
                    continue
                if not isinstance(data, dict):
                    skips.add("text_payload_not_object", example=str(tf))
                    continue
                for ek, hk in (("ref", "heRef"), ("sectionRef", "heSectionRef"), ("indexTitle", "heTitle")):
                    ev = (data.get(ek) or "").strip()
                    hv = clean_html(data.get(hk) or "")
                    if ev and hv and not ASCII_ALPHA_RE.search(hv):
                        if ek == "indexTitle":
                            _PREFIX_HE_MAP.setdefault(ev, hv)
                        else:
                            _EXACT_HE_REFS.setdefault(ev, hv)

            # Link & cocitation JSON payloads (`sourceHeRef` / `heRef` / `collectiveTitle.he`)
            link_files = sorted(RAW_DIR.glob("shem_mishmuel_*_links.json")) + sorted(
                (RAW_DIR / "cocitations").glob("*.json")
            )
            stats["link_files"] = len(link_files)
            for lf in link_files:
                ok, raw = _read_cache_json(lf, skips)
                if not ok:
                    continue
                if isinstance(raw, list):
                    items = raw
                elif isinstance(raw, dict):
                    items = raw.get("links", [])
                else:
                    skips.add("link_payload_unexpected_shape", example=str(lf))
                    items = []
                for lk in items:
                    if not isinstance(lk, dict):
                        continue
                    ev = (lk.get("sourceRef") or lk.get("ref") or "").strip()
                    hv = clean_html(lk.get("sourceHeRef") or lk.get("heRef") or "")
                    if ev and hv and not ASCII_ALPHA_RE.search(hv):
                        _EXACT_HE_REFS.setdefault(ev, hv)
                    ct = lk.get("collectiveTitle")
                    if isinstance(ct, dict) and ct.get("en") and ct.get("he") and not ASCII_ALPHA_RE.search(ct["he"]):
                        _PREFIX_HE_MAP.setdefault(ct["en"].strip(), clean_html(ct["he"]))

        stats["skipped"] = skips.total
        stats["skipped_by_reason"] = dict(skips.counts)
        CACHE_LOAD_STATS.clear()
        CACHE_LOAD_STATS.update(stats)
        if skips:
            skips.log_summary()
            skips.flush(stage=ISSUE_STAGE, code="cache_files_skipped", log_path=ISSUES_LOG_PATH)
        _SORTED_PREFIX_HE_KEYS = tuple(sorted(_PREFIX_HE_MAP.keys(), key=len, reverse=True))
        _CACHE_KEY = cur_key
        _CACHE_STAT_SIG = _db_stat_sig(DB_PATH, RAW_DIR)
        _CACHE_LOADED = True


def _normalize_hebrew_ref(raw_he: str, sefaria_ref: str = "") -> str:
    """Apply canonical Hebrew ref punctuation and prefix rules."""
    s = clean_html(raw_he)
    for pat, repl in _HE_PREFIX_REWRITES:
        s = pat.sub(repl, s)
    for en_pref, he_title in _HE_TITLE_COMMA_RULES:
        if sefaria_ref.startswith(en_pref) and s.startswith(he_title + " ") and not s.startswith(he_title + ", "):
            s = f"{he_title}, " + s[len(he_title) + 1 :]
    # Replace Sefaria colon between a non-numeral word and a Hebrew numeral while keeping פרק:פסוק colons
    s = re.sub(r"(^|[\s,])([^\s,:׳״]+):(?=[\u05D0-\u05EA])", r"\1\2 ", s)
    # Use consistent typographic en-dash in Hebrew numeral ranges (e.g. א׳:כ׳–ב׳:כ״ח, נ״א:תשל״ד–תשמ״ג)
    s = re.sub(
        r"([\u05D0-\u05EA׳״]+)-([\u05D0-\u05EA׳״]+)",
        lambda m: (
            f"{m.group(1)}–{m.group(2)}"
            if ("׳" in m.group(1) or "״" in m.group(1) or "׳" in m.group(2) or "״" in m.group(2))
            else m.group(0)
        ),
        s,
    )
    # Clean trailing commas/double spaces
    s = DOUBLE_SPACE_RE.sub(" ", s).strip().rstrip(",")
    return s


def _split_prefix_and_locator(sefaria_ref: str) -> tuple[str, str]:
    """Split a Sefaria ref into (text_prefix, trailing_numeric_or_range_locator)."""
    s = sefaria_ref.strip()
    # Special case: Gevurot Hashem intro or numbered section at tail, e.g. '... 9:2' or '... 1:20-2:28' or 'Zohar 1:122a'
    m = re.match(r"^(.*?)[\s,]+(\d+(?:[ab])?(?::\d+[ab]?)*(?:\s*[-–]\s*\d+(?:[ab])?(?::\d+[ab]?)*)?)$", s)
    if m and m.group(1).strip():
        return m.group(1).strip().rstrip(","), m.group(2).strip()
    return s, ""


_LITURGICAL_SECTION_HE: dict[str, str] = {
    "Weekday": "ימי חול",
    "Shacharit": "שחרית",
    "Mincha": "מנחה",
    "Maariv": "מעריב",
    "Musaf": "מוסף",
    "Neilah": "נעילה",
    "Amidah": "שמונה עשרה",
    "Thanksgiving": "מודים (על הנסים)",
    "Al HaNissim": "על הנסים",
    "Al HaNisim": "על הנסים",
    "Kingdom of David": "ברכת צמח דוד",
    "Sanctity of the Day": "קדושת היום",
    "Sanctity of God's Name": "קדושת השם",
    "Patriarchs": "אבות",
    "Divine Might": "גבורות",
    "Preparatory Prayers": "ברכות השחר",
    "Morning Blessings": "ברכות השחר",
    "Tallit": "ברכת ציצית",
    "Tefillin": "תפילין",
    "Pesukei Dezimra": "פסוקי דזמרה",
    "Kriat Shema": "קריאת שמע",
    "Shema": "קריאת שמע",
    "Tachanun": "תחנון",
    "Concluding Prayers": "סיום התפילה",
    "Aleinu": "עלינו לשבח",
    "Shabbat": "שבת",
    "Kabbalat Shabbat": "קבלת שבת",
    "Lekha Dodi": "לכה דודי",
    "Shabbat Evening": "ליל שבת",
    "Shabbat Eve Mincha": "מנחה לערב שבת",
    "Shabbat Eve Maariv": "מעריב ליל שבת",
    "Vayechulu": "ויכולו",
    "Shabbat Evening Meal": "סעודת ליל שבת",
    "Shabbat Day Meal": "סעודת יום שבת",
    "Seudah Shlishit": "סעודה שלישית",
    "Kiddush": "קידוש",
    "Zemirot": "זמירות",
    "Zemirot for Shabbat Evening": "זמירות לליל שבת",
    "Kol Mekadesh": "כל מקדש שביעי",
    "Atkinu Seudata": "אתקינו סעודתא",
    "Bnei Heichala": "בני היכלא",
    "Azamer Bishvachin": "אזמר בשבחין",
    "Asader LiSeudata": "אסדר לסעודתא",
    "Motzaei Shabbat": "מוצאי שבת",
    "Havdalah": "הבדלה",
    "Melava Malka Zemirot": "זמירות מלווה מלכה",
    "Torah Readings": "קריאת התורה",
    "Torah Reading for Shabbat Mincha & Monday, Thursday": "קריאת התורה למנחת שבת ושני וחמישי",
    "Monday, Thursday": "שני וחמישי",
    "Torah Reading for Shabbat Mincha &": "קריאת התורה למנחת שבת",
    "Berachot": "ברכות",
    "Birkat Hanehenin": "ברכות הנהנין",
    "Birkat HaMazon": "ברכת המזון",
    "Eating": "",
    "Brachot Achronot": "ברכה אחרונה",
    "Al Hamichyah": "על המחיה",
    "Festivals": "מועדים",
    "Three Festivals": "שלוש רגלים",
    "Hallel": "הלל",
    "Rosh Chodesh": "ראש חודש",
    "Musaf for Rosh Chodesh": "מוסף לראש חודש",
    "Musaf Amidah for Rosh Chodesh": "עמידת מוסף לראש חודש",
    "Chanukah": "חנוכה",
    "Candle Lighting": "הדלקת נרות",
    "Menorah Lighting": "הדלקת נרות חנוכה",
    "Service for Lighting Chanukah Candles": "סדר הדלקת נרות חנוכה",
    "Hanerot Halalu": "הנרות הללו",
    "Ma'oz Tzur": "מעוז צור",
    "Maoz Tzur": "מעוז צור",
    "Purim": "פורים",
    "Pesach": "פסח",
    "Passover": "פסח",
    "Seder": "ליל הסדר",
    "Maggid": "מגיד",
    "Haggadah": "הגדה של פסח",
    "Counting of the Omer": "ספירת העומר",
    "Shavuot": "שבועות",
    "Akdamut": "אקדמות",
    "Rosh Hashanah": "ראש השנה",
    "Malchuyot": "מלכויות",
    "Malkhuyot": "מלכויות",
    "Zichronot": "זכרונות",
    "Zikhronot": "זכרונות",
    "Shofarot": "שופרות",
    "Selichot": "סליחות",
    "Yom Kippur": "יום כיפור",
    "Kol Nidrei": "כל נדרי",
    "Vidui": "וידוי",
    "Avodah": "סדר העבודה",
    "Sukkot": "סוכות",
    "Hoshanot": "הושענות",
    "Hoshana Rabbah": "הושענא רבה",
    "Shemini Atzeret": "שמיני עצרת",
    "Simchat Torah": "שמחת תורה",
    "Hakafot": "הקפות",
    "Tisha B'Av": "תשעה באב",
    "Shmini Atzeret": "שמיני עצרת",
    "Yom Tov": "יום טוב",
    "Chol HaMoed": "חול המועד",
    "Shabbat Chol HaMoed": "שבת חול המועד",
    "Shabbat Chol HaMoed Pesach": "שבת חול המועד פסח",
    "Shabbat Chol HaMoed Sukkot": "שבת חול המועד סוכות",
    "Parashat Shekalim": "פרשת שקלים",
    "Parshat Shekalim": "פרשת שקלים",
    "Parashat Zachor": "פרשת זכור",
    "Parshat Zachor": "פרשת זכור",
    "Parashat Parah": "פרשת פרה",
    "Parshat Parah": "פרשת פרה",
    "Parashat HaChodesh": "פרשת החודש",
    "Parshat HaChodesh": "פרשת החודש",
    "Four Parshiyot": "ארבע פרשיות",
}


def _resolve_prefix_he(en_prefix: str) -> str | None:
    """Resolve an English Sefaria node path to Hebrew via tables, commentarial rule, and local cache."""
    clean_p = en_prefix.strip().rstrip(",")
    if clean_p in CANONICAL_PREFIX_HE:
        return CANONICAL_PREFIX_HE[clean_p]
    if clean_p in _PREFIX_HE_MAP and not ASCII_ALPHA_RE.search(_PREFIX_HE_MAP[clean_p]):
        return _PREFIX_HE_MAP[clean_p]

    m_machzor = re.match(
        r"^Machzor\s+(.+?)(?:\s+(Ashkenaz|Sefard|Sephard|Edot HaMizrach|Italian))?$",
        clean_p,
    )
    if m_machzor and "," not in clean_p:
        fest_en = m_machzor.group(1).strip()
        nus_en = (m_machzor.group(2) or "").strip()
        fest_he = _LITURGICAL_SECTION_HE.get(fest_en)
        nus_map = {
            "Ashkenaz": "אשכנז",
            "Sefard": "ספרד",
            "Sephard": "ספרד",
            "Edot HaMizrach": "עדות המזרח",
            "Italian": "איטליה",
            "": "",
        }
        if fest_he and nus_en in nus_map:
            nus_he = nus_map[nus_en]
            return f"מחזור {fest_he} {nus_he}".strip()

    # "<Commentator> on (the )?Torah" (with or without trailing ", <Book/Parsha>")
    m_on_torah = re.match(r"^([^,]+?)\s+on\s+(?:the\s+)?Torah(?:,\s*(.+))?$", clean_p)
    if m_on_torah:
        comm_en = m_on_torah.group(1).strip()
        sub_en = (m_on_torah.group(2) or "").strip()
        comm_he = COMMENTATOR_PREFIXES_HE.get(comm_en) or CANONICAL_PREFIX_HE.get(comm_en)
        if comm_he:
            if not sub_en:
                return f"{comm_he} על התורה"
            sub_he = SHARED_TITLES_HE.get(sub_en) or _resolve_prefix_he(sub_en)
            if sub_he:
                return f"{comm_he} על התורה, {sub_he}"

    # "<Commentator> on <BaseWork>" rule (e.g. Rashi on Genesis, Gur Aryeh on Devarim, Mikdash Melekh on Zohar)
    m_on = re.match(r"^([^,]+?)\s+on\s+([^,]+)$", clean_p)
    if m_on:
        comm_en, base_en = m_on.group(1).strip(), m_on.group(2).strip()
        comm_he = COMMENTATOR_PREFIXES_HE.get(comm_en) or CANONICAL_PREFIX_HE.get(comm_en)
        base_he = (
            "הזוהר"
            if base_en == "Zohar"
            else (
                "התורה"
                if base_en in ("Torah", "the Torah")
                else (_resolve_prefix_he(base_en) or SHARED_TITLES_HE.get(base_en))
            )
        )
        if comm_he and base_he:
            return f"{comm_he} על {base_he}"

    # Compositional comma resolution (e.g. 'Zohar, Beshalach', 'Sefat Emet, Genesis, For Chanuka')
    if "," in clean_p:
        parts = [p.strip() for p in clean_p.split(",") if p.strip()]
        # Try longest known prefix among leading comma slices
        for split_i in range(len(parts) - 1, 0, -1):
            head_en = ", ".join(parts[:split_i])
            head_he = _resolve_prefix_he(head_en)
            if not head_he:
                continue
            rem_parts = parts[split_i:]
            rem_he: list[str] = []
            all_ok = True
            for rp in rem_parts:
                if rp in SHARED_TITLES_HE:
                    rem_he.append(SHARED_TITLES_HE[rp])
                elif rp in _PREFIX_HE_MAP and not ASCII_ALPHA_RE.search(_PREFIX_HE_MAP[rp]):
                    rem_he.append(_PREFIX_HE_MAP[rp])
                elif rp.isdigit():
                    rem_he.append(int_to_hebrew_gematria(int(rp)))
                elif re.match(r"^Introduction\b", rp):
                    rem_he.append("הקדמה")
                elif re.match(r"^Part\s+(\d+)$", rp):
                    rem_he.append(f"חלק {int_to_hebrew_gematria(int(rp.split()[-1]))}")
                elif re.match(r"^Gate\s+(I+|IV|V|VI*|IX|X|\d+)$", rp):
                    roman_map = {
                        "I": 1,
                        "II": 2,
                        "III": 3,
                        "IV": 4,
                        "V": 5,
                        "VI": 6,
                        "VII": 7,
                        "VIII": 8,
                        "IX": 9,
                        "X": 10,
                    }
                    g_tok = rp.split()[-1]
                    g_num = int(g_tok) if g_tok.isdigit() else roman_map.get(g_tok, 1)
                    rem_he.append(f"שער {int_to_hebrew_gematria(g_num)}")
                elif re.match(r"^Volume\s+(I+|II+|III+)$", rp):
                    vol_map = {"I": "א׳", "II": "ב׳", "III": "ג׳"}
                    rem_he.append(f"חלק {vol_map.get(rp.split()[-1], rp)}")
                elif re.match(r"^(?:Petichta|Proem)\s+(\d+)$", rp):
                    rem_he.append(f"פתיחתא {int_to_hebrew_gematria(int(rp.split()[-1]))}")
                elif re.match(r"^Principle\s+(\d+)$", rp):
                    rem_he.append(f"שורש {int_to_hebrew_gematria(int(rp.split()[-1]))}")
                elif re.match(r"^Fifth Treatise\b", rp):
                    m_n = re.search(r"(\d+)$", rp)
                    suf = f" {int_to_hebrew_gematria(int(m_n.group(1)))}" if m_n else ""
                    rem_he.append(f"שער יחוד המעשה{suf}")
                elif re.match(r"^(?:Part\s+IV|Volume\s+Two)\b", rp):
                    rem_he.append("חלק ד׳" if "IV" in rp else "חלק ב׳")
                elif (lit_he := _LITURGICAL_SECTION_HE.get(rp)) is not None:
                    if lit_he:
                        rem_he.append(lit_he)
                else:
                    all_ok = False
                    break
            if all_ok and rem_he:
                return f"{head_he}, {', '.join(rem_he)}"

    # Longest exact boundary match in cached _PREFIX_HE_MAP
    prefix_keys = (
        _SORTED_PREFIX_HE_KEYS
        if len(_SORTED_PREFIX_HE_KEYS) == len(_PREFIX_HE_MAP)
        else sorted(_PREFIX_HE_MAP.keys(), key=len, reverse=True)
    )
    for k in prefix_keys:
        if clean_p == k:
            v = _PREFIX_HE_MAP[k]
            if not ASCII_ALPHA_RE.search(v):
                return v
    return None


_MINOR_TRACTATE_PREFIXES = frozenset(
    {
        "Avot DeRabbi Natan",
        "Tractate Soferim",
        "Tractate Derekh Eretz Zuta",
        "Tractate Kallah",
        "Tractate Kallah Rabbati",
    }
)


def normalize_bavli_amud_ref(sefaria_ref: str) -> str:
    """Convert 1-indexed Sefaria Bavli amud refs (`Pesachim 111:7`) to canonical `<daf>[ab]` (`Pesachim 56a:7`)."""
    sref = (sefaria_ref or "").strip()
    if not sref:
        return sref
    for tr_en, _tr_he in SORTED_BAVLI_PREFIXES:
        if tr_en in _MINOR_TRACTATE_PREFIXES:
            continue
        if not sref.startswith(tr_en + " "):
            continue
        rest = sref[len(tr_en) :].strip()
        m_amud = re.match(r"^(\d+)((?::\d+(?:\s*[-–]\s*\d+)?)?)$", rest)
        if not m_amud:
            return sref
        amud = int(m_amud.group(1))
        # Bavli Tamid begins at 25b (amud 50); Tamid 1..7 without a/b is Mishnah Tamid.
        if tr_en == "Tamid" and amud < 50:
            return sref
        if amud < 3:
            return sref
        daf = (amud + 1) // 2
        side = "a" if amud % 2 == 1 else "b"
        return f"{tr_en} {daf}{side}{m_amud.group(2)}"
    return sref


def daf_to_1indexed_amud_ref(sefaria_ref: str) -> str | None:
    """Inverse of `normalize_bavli_amud_ref`: `Shabbat 101b:3` -> `Shabbat 202:3` for SQLite fallback."""
    sref = (sefaria_ref or "").strip()
    for tr_en, _tr_he in SORTED_BAVLI_PREFIXES:
        if tr_en in _MINOR_TRACTATE_PREFIXES or not sref.startswith(tr_en + " "):
            continue
        rest = sref[len(tr_en) :].strip()
        m_daf = re.match(r"^(\d+)([ab])((?::\d+(?:\s*[-–]\s*\d+)?)?)$", rest)
        if m_daf:
            daf = int(m_daf.group(1))
            amud = daf * 2 - (1 if m_daf.group(2) == "a" else 0)
            return f"{tr_en} {amud}{m_daf.group(3)}"
    return None


def _try_resolve_bavli(sefaria_ref: str) -> str | None:
    """Format any Bavli daf ref (or <Commentator> on <BavliTractate>) cleanly."""
    norm_ref = normalize_bavli_amud_ref(sefaria_ref)
    for tr_en, tr_he in SORTED_BAVLI_PREFIXES:
        if not norm_ref.startswith(tr_en):
            continue
        rest = norm_ref[len(tr_en) :].strip()
        m_single = re.match(r"^(\d+)([ab])(?:[:\s]+\d+(?:\s*[-–]\s*\d+)?)?$", rest)
        if m_single:
            daf = int_to_hebrew_gematria(int(m_single.group(1)))
            amud = "ע״א" if m_single.group(2) == "a" else "ע״ב"
            return f"{tr_he} {daf} {amud}"
        m_range = re.match(r"^(\d+)([ab])(?::\d+)?\s*[-–]\s*(\d+)([ab])(?::\d+)?$", rest)
        if m_range:
            d1 = int_to_hebrew_gematria(int(m_range.group(1)))
            a1 = "ע״א" if m_range.group(2) == "a" else "ע״ב"
            d2 = int_to_hebrew_gematria(int(m_range.group(3)))
            a2 = "ע״א" if m_range.group(4) == "a" else "ע״ב"
            if d1 == d2:
                return f"{tr_he} {d1} {a1}–{a2}"
            return f"{tr_he} {d1} {a1}–{d2} {a2}"

    # Match "<Commentator> on <BavliTractate> <daf><a/b>(:<seg>)*"
    m_comm = re.match(r"^([^,]+?)\s+on\s+(.+?)\s+(\d+)([ab])(?:[:\s]+(\d+(?::\d+)*))?$", sefaria_ref)
    if m_comm:
        comm_he = COMMENTATOR_PREFIXES_HE.get(m_comm.group(1).strip())
        tr_he = BAVLI_TRACTATES_HE.get(m_comm.group(2).strip())
        if comm_he and tr_he:
            daf = int_to_hebrew_gematria(int(m_comm.group(3)))
            amud = "ע״א" if m_comm.group(4) == "a" else "ע״ב"
            tail = f":{format_sec_nums_he(m_comm.group(5))}" if m_comm.group(5) else ""
            return f"{comm_he} על {tr_he} {daf} {amud}{tail}"
    return None


def _try_resolve_zohar_daf(sefaria_ref: str) -> str | None:
    """Format Zohar (or <Commentator> on Zohar) volume:daf refs cleanly."""
    m_comm_z = re.match(
        r"^([^,]+?)\s+on\s+Zohar(?:\s+|\.)([123])[:\.](\d+)([ab])(?:[:\.](\d+(?::\d+)*))?$",
        sefaria_ref.strip(),
    )
    if m_comm_z:
        comm_he = COMMENTATOR_PREFIXES_HE.get(m_comm_z.group(1).strip())
        if comm_he:
            vol_he = {"1": "א", "2": "ב", "3": "ג"}.get(m_comm_z.group(2), m_comm_z.group(2))
            daf_he = int_to_hebrew_gematria(int(m_comm_z.group(3)))
            amud = "ע״א" if m_comm_z.group(4) == "a" else "ע״ב"
            tail = f":{format_sec_nums_he(m_comm_z.group(5))}" if m_comm_z.group(5) else ""
            return f"{comm_he} על הזוהר ח״{vol_he}, דף {daf_he} {amud}{tail}"
    m = re.match(r"^Zohar(?:\s+|\.)([123])[:\.](\d+)([ab])(?:[:\.](\d+(?::\d+)*))?$", sefaria_ref.strip())
    if not m:
        return None
    vol_map = {"1": "א", "2": "ב", "3": "ג"}
    vol_he = vol_map.get(m.group(1), int_to_hebrew_gematria(int(m.group(1))))
    daf_he = int_to_hebrew_gematria(int(m.group(2)))
    amud = "ע״א" if m.group(3) == "a" else "ע״ב"
    tail = f":{format_sec_nums_he(m.group(4))}" if m.group(4) else ""
    return f"זוהר הקדוש ח״{vol_he}, דף {daf_he} {amud}{tail}"


_SIFRA_DIBBURA_HE: dict[str, str] = {
    "Vayikra Dibbura DeNedavah": "ויקרא דבורא דנדבה",
    "Vayikra Dibbura d'Nedavah": "ויקרא דבורא דנדבה",
    "Vayikra Dibbura DeChovah": "ויקרא דבורא דחובה",
    "Vayikra Dibbura d'Chovah": "ויקרא דבורא דחובה",
    "Tazria Parashat Yoledet": "תזריע פרשת יולדת",
    "Tazria Parashat Nega'im": "תזריע פרשת נגעים",
    "Metzora Parashat Zavim": "מצורע פרשת זבים",
}


def _try_resolve_sifra(sefaria_ref: str) -> str | None:
    """Format hierarchical Sifra refs (`Sifra, Bechukotai, Chapter 8:10` -> `ספרא, בחוקותי, פרק ח׳:י׳`) preserving parsha + chapter/parasha."""
    s = (sefaria_ref or "").strip()
    if not s.startswith("Sifra, "):
        return None
    m_s = re.match(
        r"^Sifra,\s+([^,]+?),\s+(Chapter|Section|Parasha)\s+(\d+)(?:[:\s]+(\d+(?::\d+)*))?$",
        s,
    )
    if not m_s:
        return None
    sub_en = m_s.group(1).strip()
    kind_en = m_s.group(2)
    ch_num = int(m_s.group(3))
    tail_nums = m_s.group(4) or ""
    from smlib.catalog import resolve_section_id, SECTION_META_BY_ID

    sec_id = resolve_section_id(sub_en)
    sub_he = (
        _SIFRA_DIBBURA_HE.get(sub_en)
        or (SECTION_META_BY_ID[sec_id]["title_he"] if sec_id and sec_id in SECTION_META_BY_ID else "")
        or SHARED_TITLES_HE.get(sub_en, "")
    )
    if not sub_he or ASCII_ALPHA_RE.search(sub_he):
        return None
    unit_he = "פרק" if kind_en == "Chapter" else "פרשה"
    ch_he = int_to_hebrew_gematria(ch_num)
    locus_he = f"{ch_he}:{format_sec_nums_he(tail_nums)}" if tail_nums else ch_he
    return f"ספרא, {sub_he}, {unit_he} {locus_he}"


def _try_resolve_tanach_or_avot(sefaria_ref: str) -> str | None:
    """Format direct Tanakh books and Pirkei Avot with canonical titles."""
    for bk_en, (bk_he, _) in SORTED_TANACH_BOOKS:
        if sefaria_ref.startswith(bk_en + " "):
            rest = sefaria_ref[len(bk_en) :].strip()
            if re.match(r"^\d+(?::\d+)*(?:\s*[-–]\s*\d+(?::\d+)*)?$", rest):
                return f"{bk_he} {format_sec_nums_he(rest)}"
    if sefaria_ref.startswith("Pirkei Avot "):
        rest = sefaria_ref[len("Pirkei Avot ") :].strip()
        if re.match(r"^\d+(?::\d+)*$", rest):
            return f"פרקי אבות {format_sec_nums_he(rest)}"
    return None


def _try_resolve_year_based_ref(sefaria_ref: str) -> str | None:
    """Format dated Sefat Emet and Shem MiShmuel refs using the Hebrew year, never the Sefaria index."""
    year_he = lookup_year_he(sefaria_ref)
    if not year_he:
        return None
    en_prefix, _ = _split_prefix_and_locator(sefaria_ref)
    he_prefix = CANONICAL_PREFIX_HE.get(en_prefix) or _resolve_prefix_he(en_prefix)
    if not he_prefix:
        _load_local_cache()
        he_prefix = _resolve_prefix_he(en_prefix)
    if not he_prefix or ASCII_ALPHA_RE.search(he_prefix):
        return None
    return _normalize_hebrew_ref(f"{he_prefix} {year_he}", sefaria_ref)


def is_curated_composite_ref_he(sefaria_ref: str, display_ref_he: str) -> bool:
    """
    Return True when an existing display_ref_he is an intentionally authored composite
    scholarly reference (dual sources joined with '/', ';', parentheses, or ד\"ה) that
    already passes all Hebrew & hierarchy completeness checks.
    """
    if validate_display_ref_completeness(sefaria_ref, display_ref_he) is not None:
        return False
    return any(tok in display_ref_he for tok in (" / ", "; ", "(", 'ד"ה', "ד״ה", " ויומא ", ' ורש"י '))


def validate_display_ref_completeness(sefaria_ref: str, display_ref_he: str) -> str | None:
    """
    Validate that `display_ref_he` has 0 ASCII letters, 0 double spaces, and preserves
    required multi-level Hebrew hierarchy for structured works.
    Returns None if valid, or a human-readable error message string.
    """
    sref = (sefaria_ref or "").strip()
    disp = (display_ref_he or "").strip()
    if not disp:
        return "Blank display_ref_he"
    if ASCII_ALPHA_RE.search(disp):
        return f"English ASCII letters remain in display_ref_he '{disp}' for '{sref}'"
    if DOUBLE_SPACE_RE.search(disp):
        return f"Double spaces in display_ref_he '{disp}' for '{sref}'"
    if strip_external_ref_prefix(sref)[0] is not None or sref.startswith(_DISPLAY_EXEMPT_PREFIXES):
        return None
    if is_non_classical_ref(sref):
        return f"Blacklisted non-classical work in sefaria_ref '{sref}'"
    failing = _first_failing_display_rule(sref, disp)
    if failing is not None:
        return failing.message.format(sref=sref, disp=disp)
    # Require explicit base-work hierarchy when `<Commentator> on <BaseWork>` appears before the first comma
    head_before_comma = sref.split(",", 1)[0]
    if " on " in head_before_comma and " על " not in disp and ", " not in disp:
        return f"Commentary ref '{sref}' missing base-work 'על' or comma hierarchy in display_ref_he '{disp}'"
    if re.match(r"^[^,]+?\s+on\s+(?:the\s+)?Torah,\s+", sref) and ", " not in disp:
        return f"Torah commentary ref '{sref}' missing book/parsha after comma in display_ref_he '{disp}'"
    if sref.startswith("Sifra, ") and "," in sref[len("Sifra, ") :] and "," not in disp:
        return f"Hierarchical Sifra ref '{sref}' missing parsha/chapter in display_ref_he '{disp}'"
    if is_year_indexed_ref(sref) and not has_hebrew_year(disp):
        return f"Year-indexed ref '{sref}' must use Hebrew year (not Sefaria index) in display_ref_he '{disp}'"
    return None


@lru_cache(maxsize=4096)
def _lookup_sqlite_he_ref_cached(sref: str, db_sig: tuple[Any, ...]) -> str | None:
    """Indexed PK point lookup for a single `sefaria_ref` in SQLite (avoids loading 1.16M rows)."""
    _ = db_sig
    if not DB_PATH.is_file():
        return None
    try:
        with open_sqlite(DB_PATH, readonly=True) as conn:
            has_shr = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seg_he_refs'").fetchone()
            if has_shr:
                row = conn.execute("SELECT he_ref FROM seg_he_refs WHERE sefaria_ref = ?", (sref,)).fetchone()
                if row and row[0] and not ASCII_ALPHA_RE.search(str(row[0])):
                    return str(row[0])
            cols = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
            if "he_ref" in cols:
                row = conn.execute(
                    "SELECT he_ref FROM segments WHERE sefaria_ref = ? AND he_ref != ''", (sref,)
                ).fetchone()
                if row and row[0] and not ASCII_ALPHA_RE.search(str(row[0])):
                    return str(row[0])
    except sqlite3.Error:
        return None
    return None


from smlib.catalog import canonicalize_locus_ref as canonicalize_locus_ref

_EXCESS_TAV_GEMATRIA_RE = re.compile(r'\(קטע\s+(ת{3,}[א-ת״׳"]+)\)')


def _parse_simple_gematria(gem: str) -> int:
    return parse_hebrew_gematria(gem, max_val=9999) or 0


def _clean_external_display_he(ext_body: str, fallback_he: str) -> str:
    """Format clean Hebrew titles for Otzaria/Wikisource/Dicta/JewishBooks citations without body leaks."""
    body_clean = re.sub(r"#\d+\s*$", "", DOUBLE_SPACE_RE.sub(" ", (ext_body or "").strip())).strip()
    body_clean = body_clean.strip("[]").strip()

    def _rewrite_common(s: str) -> str:
        s = DOUBLE_SPACE_RE.sub(" ", s.strip()).strip("[]").strip()
        s = _EXCESS_TAV_GEMATRIA_RE.sub("", s).strip()
        s = re.sub(r"\s*\(קטע\s+#?\d+\)\s*$", "", s).strip()
        m_tb = re.match(
            r'^תלמוד\s+בבלי\s*(?:-\s*)?([א-ת]+(?:\s+[א-ת]+)?)\s*(?:-\s*)?(רש"י|רשי|תוספות)(\s*\(קטע[^)]*\))?$',
            s,
        )
        if m_tb:
            tr_he = m_tb.group(1).strip()
            comm_raw = m_tb.group(2).strip()
            comm_he = 'רש"י' if comm_raw in ("רשי", 'רש"י') else comm_raw
            tail_k = (m_tb.group(3) or "").strip()
            return f"{comm_he} על {tr_he} {tail_k}".strip()
        return s

    body_fmt = _rewrite_common(body_clean)
    fb_raw = re.sub(r"\s*#\d+$", "", DOUBLE_SPACE_RE.sub(" ", (fallback_he or "").strip())).strip()
    if fb_raw and not ASCII_ALPHA_RE.search(fb_raw):
        fb_fmt = _rewrite_common(fb_raw)
        if "," in fb_fmt:
            head_c, tail_c = fb_fmt.split(",", 1)
            if len(tail_c.split()) >= 6:
                fb_fmt = head_c.strip()
        m_keta = re.search(r"(\(קטע\s+[א-ת״׳\"]{1,6}\))$", body_fmt)
        if m_keta and "(קטע" not in fb_fmt and "#" not in fb_fmt and "," not in fb_fmt:
            fb_fmt = f"{fb_fmt} {m_keta.group(1)}".strip()
        if fb_fmt:
            return fb_fmt

    if not body_fmt or ASCII_ALPHA_RE.search(body_fmt):
        return ""
    return body_fmt


def resolve_hebrew_ref(sefaria_ref: str, fallback_he: str = "", allow_book_fallback: bool = False) -> str:
    """
    Resolve a Sefaria reference into complete, clean Hebrew `display_ref_he`.
    Uses zero LLM tokens and never silently strips `[A-Za-z]+`.
    When `allow_book_fallback=True` (for unreferenced secondary rows in SQLite bulk indexing),
    falls back to `<book_he> <gematria_locator>` while ensuring zero ASCII letters remain.
    """
    sref = (sefaria_ref or "").strip()
    if not sref:
        raise ValueError("Empty sefaria_ref")

    ext_prov, ext_body = strip_external_ref_prefix(sref)
    if ext_prov is not None:
        cleaned_ext_disp = _clean_external_display_he(ext_body, fallback_he)
        if not cleaned_ext_disp:
            raise ValueError(f"Invalid {ext_prov} ref '{sref}'")
        return cleaned_ext_disp

    if sref in EXACT_REF_OVERRIDES:
        return EXACT_REF_OVERRIDES[sref]

    # Normalize Bavli refs cleanly first (canonical Talmud convention: שבת כ״א ע״ב)
    bavli_he = _try_resolve_bavli(sref)
    if bavli_he:
        return _normalize_hebrew_ref(bavli_he, sref)

    # Canonical Sifra parsha + chapter/parasha refs (before SQLite cache so truncated `ספרא י׳` never wins)
    sifra_he = _try_resolve_sifra(sref)
    if sifra_he:
        return _normalize_hebrew_ref(sifra_he, sref)

    # Canonical Tanakh & Pirkei Avot refs
    tanach_he = _try_resolve_tanach_or_avot(sref)
    if tanach_he:
        return _normalize_hebrew_ref(tanach_he, sref)

    # Canonical Zohar volume:daf refs (e.g. Zohar 2:85a / Zohar.2.85a)
    zohar_daf_he = _try_resolve_zohar_daf(sref)
    if zohar_daf_he:
        return _normalize_hebrew_ref(zohar_daf_he, sref)

    # Dated Sefat Emet and Shem MiShmuel pieces: always cite by Hebrew year, never Sefaria index
    year_based_he = _try_resolve_year_based_ref(sref)
    if year_based_he:
        return year_based_he

    # Split prefix and check canonical table first for uniform naming
    en_prefix, sec_tail = _split_prefix_and_locator(sref)
    if en_prefix in CANONICAL_PREFIX_HE:
        tail_he = format_sec_nums_he(sec_tail)
        cand = _normalize_hebrew_ref(f"{CANONICAL_PREFIX_HE[en_prefix]} {tail_he}".strip(), sref)
        if validate_display_ref_completeness(sref, cand) is None:
            return cand

    is_hierarchical_liturgy = "," in en_prefix and sref.startswith(("Siddur ", "Machzor "))

    # Fast indexed SQLite PK point lookup before triggering a full cache load
    exact_hit = _EXACT_HE_REFS.get(sref)
    if exact_hit is None:
        exact_hit = _lookup_sqlite_he_ref_cached(sref, _db_stat_sig(DB_PATH, RAW_DIR))
    if exact_hit is not None:
        cand = _normalize_hebrew_ref(exact_hit, sref)
        cache_tail_has_locus = bool(re.search(r"[׳״]", cand.split(",")[-1]))
        liturgy_truncated = is_hierarchical_liturgy and cand.count(",") < en_prefix.count(",")
        if (
            not liturgy_truncated
            and (not sec_tail or cache_tail_has_locus)
            and validate_display_ref_completeness(sref, cand) is None
        ):
            return cand

    # Only fall back to loading raw index/text/link JSON caches if deterministic + PK lookup missed
    _load_local_cache()
    if sref in _EXACT_HE_REFS:
        cand = _normalize_hebrew_ref(_EXACT_HE_REFS[sref], sref)
        cache_tail_has_locus = bool(re.search(r"[׳״]", cand.split(",")[-1]))
        liturgy_truncated = is_hierarchical_liturgy and cand.count(",") < en_prefix.count(",")
        if (
            not liturgy_truncated
            and (not sec_tail or cache_tail_has_locus)
            and validate_display_ref_completeness(sref, cand) is None
        ):
            return cand

    # Resolve hierarchically via tables, commentator rule, comma-composition & cached index schemas
    he_prefix = _resolve_prefix_he(en_prefix)
    if he_prefix:
        m_sub_daf = re.match(r"^(\d+)([ab])(?::(\d+(?::\d+)*))?$", sec_tail)
        if m_sub_daf:
            daf_s = f"{int_to_hebrew_gematria(int(m_sub_daf.group(1)))} {'ע״א' if m_sub_daf.group(2) == 'a' else 'ע״ב'}"
            tail_he = f"{daf_s}:{format_sec_nums_he(m_sub_daf.group(3))}" if m_sub_daf.group(3) else daf_s
        else:
            tail_he = format_sec_nums_he(sec_tail)
        cand = f"{he_prefix} {tail_he}".strip() if tail_he else he_prefix
        cand = _normalize_hebrew_ref(cand, sref)
        if validate_display_ref_completeness(sref, cand) is None:
            return cand

    # Fall back to cached exact ref even if unusual layout, provided it passes validation
    if fallback_he:
        fb_norm = _normalize_hebrew_ref(fallback_he, sref)
        if validate_display_ref_completeness(sref, fb_norm) is None:
            return fb_norm

    if allow_book_fallback:
        top_book = en_prefix.split(",")[0].strip()
        bk_he = _resolve_prefix_he(top_book)
        if not bk_he:
            for pref in SORTED_CANONICAL_PREFIX_KEYS:
                if sref == pref or (sref.startswith(pref) and sref[len(pref)] in (" ", ",", ":")):
                    bk_he = CANONICAL_PREFIX_HE[pref]
                    break
        if bk_he and not ASCII_ALPHA_RE.search(bk_he):
            tail_he = format_sec_nums_he(sec_tail)
            if tail_he and not ASCII_ALPHA_RE.search(tail_he):
                return DOUBLE_SPACE_RE.sub(" ", f"{bk_he} {tail_he}").strip()
            return DOUBLE_SPACE_RE.sub(" ", bk_he).strip()

    raise ValueError(f"Unable to resolve complete Hebrew reference for {sref!r}")


_TANNAITIC_MISHNAH_PREFIXES: tuple[str, ...] = (
    "Mishnah ",
    "Tosefta ",
    "Pirkei Avot",
    "Avot D'Rabbi Natan",
    "Avot d'Rabbi Natan",
    "Avot DeRabbi Natan",
    "Tractate ",
    "Masekhet Soferim",
    "Derekh Eretz ",
    "Kallah ",
    "Semachot ",
    "Gerim ",
    "Kuttim ",
    "Avadim ",
    "Sefer Torah ",
    "Tefillin ",
    "Tzitzit ",
    "Mezuzah ",
    "Soferim ",
)
_MISHNAH_TAMID_RE = re.compile(r"^Tamid\s+(\d+):\d+")
_MISHNAH_AVOT_RE = re.compile(r"^Avot\s+\d+:\d+")


def is_canonical_mishnah_tosefta_ref(sefaria_ref: str) -> bool:
    """Return True only for authentic Tannaitic Mishnah, Tosefta, Avot, or Minor Tractates."""
    sref = (sefaria_ref or "").strip()
    if not sref or sref.startswith("Mishnah Berurah"):
        return False
    if sref.startswith(_TANNAITIC_MISHNAH_PREFIXES):
        return True
    if _MISHNAH_AVOT_RE.match(sref):
        return True
    m_tamid = _MISHNAH_TAMID_RE.match(sref)
    return bool(m_tamid and int(m_tamid.group(1)) < 25)


def slugify_book(prefix: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", prefix.lower()).strip("-") or "source"


def resolve_book_meta(sefaria_ref: str, fallback_category: str = "") -> tuple[str, str, str, int]:
    """
    Map a Sefaria ref onto canonical `(corpus_id, book_slug, book_title_he, canonical_order)`
    with strict longest-prefix word/delimiter boundary matching (so 'Ruth Rabbah' NEVER
    matches 'Ruth' as Tanach!).
    """
    sref = (sefaria_ref or "").strip()
    ext_prov, ext_body = strip_external_ref_prefix(sref)
    if ext_prov is not None:
        ext_meta = resolve_external_book_meta(sref, fallback_category=fallback_category)
        if ext_meta is not None:
            return ext_meta
        clean_ext = (norm_work_title(ext_body, skeleton=False) or ext_body).strip("[]").strip()
        bk_clean = re.split(r",|\s+[א-ת]+(?:׳|״)|\s+\d", clean_ext)[0].strip() or clean_ext
        bk_clean = re.sub(r"\s*\(קטע.*$", "", bk_clean).strip("[]").strip() or bk_clean
        if ASCII_ALPHA_RE.search(bk_clean):
            bk_clean = "מקור תורני"
        fb = (fallback_category or "").strip()
        corp_fb = "chassidus_acharonim" if fb in ("acharonim_chassidus", "chassidus_acharonim", "") else fb
        if corp_fb not in CORPUS_META:
            corp_fb = "chassidus_acharonim"
        h_slug = "ext-" + hashlib.sha1(bk_clean.encode("utf-8")).hexdigest()[:8]
        return corp_fb, h_slug, bk_clean, 550
    for pref, (corp_id, slug_ovr, bk_he, bk_ord) in SORTED_BOOK_META_PREFIXES:
        if sref == pref or (
            sref.startswith(pref)
            and (pref.endswith(" ") or (len(sref) > len(pref) and sref[len(pref)] in (" ", ",", ":")))
        ):
            if pref in ("Mishneh Torah",):
                return corp_id, slug_ovr or "mishneh-torah", bk_he, bk_ord
            if pref in ("Jerusalem Talmud ", "Mishnah "):
                tract_en = sref[len(pref) :].split(",")[0].strip()
                tract_en = re.split(r"\s+\d", tract_en)[0].strip()
                tract_he = BAVLI_TRACTATES_HE.get(tract_en)
                if not tract_he:
                    _load_local_cache()
                    tract_he = _resolve_prefix_he(f"{pref}{tract_en}") or bk_he
                if pref == "Jerusalem Talmud " and tract_he.startswith("ירושלמי "):
                    tract_he = tract_he.removeprefix("ירושלמי ").strip()
                full_he = tract_he if tract_he.startswith(bk_he) else f"{bk_he} {tract_he}"
                return corp_id, slugify_book(f"{pref}{tract_en}"), full_he, bk_ord
            return corp_id, slug_ovr or slugify_book(pref), bk_he, bk_ord

    # Dynamic commentary or fallback book lookup (always 100% Hebrew book_title_he!)
    _load_local_cache()
    en_prefix, _ = _split_prefix_and_locator(sref)
    top_book_en = en_prefix.split(",")[0].strip()
    he_title = _resolve_prefix_he(top_book_en) or _resolve_prefix_he(en_prefix) or ""
    if not he_title:
        try:
            full_he = resolve_hebrew_ref(sref)
            he_title = re.split(r",|\s+[א-ת]+(?:׳|״)", full_he)[0].strip() or full_he
        except Exception:
            he_title = "מקור תורני"

    _sefaria_cat_aliases = {
        "tanakh": "tanach",
        "talmud": "bavli",
        "mishnah": "mishnah_tosefta",
        "midrash": "midrash_aggadah",
        "kabbalah": "zohar_kabbalah",
        "chasidut": "chassidus_acharonim",
        "chassidus": "chassidus_acharonim",
        "parshanut_aggadah": "rishonim",
        "lomdus_halacha": "rishonim",
        "liturgy": "liturgy",
        "siddur": "liturgy",
        "piyyut": "liturgy",
        "piyut": "liturgy",
        "machzor": "liturgy",
        "haggadah": "liturgy",
        "selichot": "liturgy",
        "kinot": "liturgy",
        "zemirot": "liturgy",
        "yotzrot": "liturgy",
        "intra_shem_mishmuel": "shem_mishmuel",
    }
    fb_low = (fallback_category or "").lower()
    if fb_low in ("mishnah", "mishnah_tosefta") and not is_canonical_mishnah_tosefta_ref(sref):
        fb_low = ""
    if fb_low in ("liturgy", "siddur", "piyyut", "piyut", "machzor", "haggadah"):
        reg_pre = get_works_registry().lookup_sefaria(sref)
        if " on " in sref or (reg_pre is not None and reg_pre.corpus_id != "liturgy"):
            fb_low = ""
    corp_alias = _sefaria_cat_aliases.get(fb_low, fb_low)
    norm_corp = get_works_registry().normalize_corpus_id(corp_alias)
    corp = norm_corp if norm_corp in CORPUS_META else "rishonim"
    if corp == "mishnah_tosefta" and not is_canonical_mishnah_tosefta_ref(sref):
        corp = "rishonim"
    if sref.startswith("Shem MiShmuel"):
        corp = "shem_mishmuel"
    elif "Sifra DeTzniuta" in sref or "Sifra DiTzniuta" in sref:
        corp = "zohar_kabbalah"
    elif "Rabbah" in sref or "Midrash" in sref or "Tanchuma" in sref or "Pesikta" in sref:
        corp = "midrash_aggadah"
    elif "Mekhilta" in sref or "Sifra" in sref or "Sifrei" in sref:
        corp = "midrash_halacha"
    elif "Zohar" in sref or "Etz Chaim" in sref or "Sha'ar Ha" in sref:
        corp = "zohar_kabbalah"
    else:
        try:
            from smlib.chronology import _UMBRELLA_WORK_IDS

            lookup_he = he_title.split(" על ", 1)[0].strip() if (" on " in sref and " על " in he_title) else he_title
            reg_ent = get_works_registry().lookup_sefaria(sref, book_he=lookup_he)
            if reg_ent is not None and reg_ent.work_id not in _UMBRELLA_WORK_IDS:
                if reg_ent.corpus_id in (
                    "zohar_kabbalah",
                    "midrash_aggadah",
                    "midrash_halacha",
                    "maharal",
                    "chassidus_acharonim",
                    "liturgy",
                ):
                    corp = reg_ent.corpus_id
                elif reg_ent.intellectual_stream in (
                    "classic_chassidus",
                    "kotzk_gur_peshischa",
                    "izhbitz_radzin_lublin",
                    "sochatchov_avnei_nezer",
                ):
                    corp = "chassidus_acharonim"
                elif reg_ent.intellectual_stream == "maharal":
                    corp = "maharal"
                elif reg_ent.author_death_year is not None and reg_ent.author_death_year > 1520:
                    corp = "chassidus_acharonim"
                elif reg_ent.intellectual_stream in ("parshanut_aggadah", "lomdus_halacha", "mussar_machshavah"):
                    corp = "rishonim"
        except Exception as exc:
            LOG.debug("works_registry lookup skipped in resolve_book_meta for %s: %s", sref, exc)
        # Never allow a non-Tannaitic work to inherit `mishnah_tosefta` from stale fallback
        if corp == "mishnah_tosefta" and not is_canonical_mishnah_tosefta_ref(sref):
            corp = "chassidus_acharonim" if " on " in sref else "rishonim"
    if he_title == "מקור תורני" and " on " in top_book_en:
        comm_only = top_book_en.split(" on ", 1)[0].strip()
        he_title = COMMENTATOR_PREFIXES_HE.get(comm_only) or CANONICAL_PREFIX_HE.get(comm_only) or he_title
    return corp, slugify_book(top_book_en), he_title, 500


def citation_category_for_ref(sefaria_ref: str, fallback_cat: str = "") -> str:
    """Map a Sefaria ref into the CitationEntry.category schema enum."""
    sref = (sefaria_ref or "").strip()
    ext_prov, _ = strip_external_ref_prefix(sref)
    if ext_prov is not None:
        ext_meta = resolve_external_book_meta(sref, fallback_category=fallback_cat)
        if ext_meta is not None:
            corp = ext_meta[0]
            return "acharonim_chassidus" if corp == "chassidus_acharonim" else corp
        fb = (fallback_cat or "").strip()
        return "acharonim_chassidus" if fb == "chassidus_acharonim" else (fb or "acharonim_chassidus")
    # Mishnah Tamid (chapters 1..7) has no [ab] and chapter < 25 (Bavli Tamid begins at 25b).
    m_tamid = re.match(r"^Tamid\s+(\d+):\d+", sref)
    if m_tamid and int(m_tamid.group(1)) < 25:
        return "mishnah_tosefta"
    corp_id, _, _, _ = resolve_book_meta(sref, fallback_cat)
    if corp_id == "chassidus_acharonim":
        return "acharonim_chassidus"
    return corp_id


def _run_self_test() -> int:
    tests: list[tuple[str, str]] = [
        ("Mishneh Torah, Repentance 9:2", 'רמב"ם, הלכות תשובה ט׳:ב׳'),
        ("Mishneh Torah, Repentance 9:1", 'רמב"ם, הלכות תשובה ט׳:א׳'),
        ("Mishneh Torah, Repentance 3:7", 'רמב"ם, הלכות תשובה ג׳:ז׳'),
        ("Mishneh Torah, Foundations of the Torah 2:2", 'רמב"ם, הלכות יסודי התורה ב׳:ב׳'),
        ("Mishneh Torah, Scroll of Esther and Hanukkah 3:1", 'רמב"ם, הלכות מגילה וחנוכה ג׳:א׳'),
        ("Mishneh Torah, Scroll of Esther and Hanukkah 4:12", 'רמב"ם, הלכות מגילה וחנוכה ד׳:י״ב'),
        ("Zohar, Beshalach 1:20-2:28", "זוהר הקדוש, בשלח א׳:כ׳–ב׳:כ״ח"),
        ("Zohar, Pekudei 51:734-743", "זוהר הקדוש, פקודי נ״א:תשל״ד–תשמ״ג"),
        ("Zohar, Emor 1:2", "זוהר הקדוש, אמור א׳:ב׳"),
        ("Zohar, Miketz 1:1", "זוהר הקדוש, מקץ א׳:א׳"),
        ("Sefat Emet, Genesis, For Chanuka 12:11", 'שפת אמת, בראשית, לחנוכה תרמ"ב–תרמ"ג'),
        ("Sefat Emet, Genesis, Noach 22:3", 'שפת אמת, בראשית, נח תרנ"ב'),
        ("Chiddushei HaRim on Torah, Chanuka 2", 'חידושי הרי"ם על התורה, חנוכה ב׳'),
        ("Gevurot Hashem, Third Introduction to Gevurot Hashem 7", "גבורות ה', הקדמה שלישית ז׳"),
        ("Midrash Tanchuma, Vayeshev 4:4", "מדרש תנחומא, וישב ד׳:ד׳"),
        ("Midrash Tanchuma, Miketz 6:5", "מדרש תנחומא, מקץ ו׳:ה׳"),
        ("Ruth Rabbah 5:6", "רות רבה ה׳:ו׳"),
        ("Esther Rabbah 1:10", "אסתר רבה א׳:י׳"),
        ("Shemot Rabbah 15:6", "שמות רבה ט״ו:ו׳"),
        ("Vayikra Rabbah 28:1", "ויקרא רבה כ״ח:א׳"),
        ("Bereshit Rabbah 89:6", "בראשית רבה פ״ט:ו׳"),
        ("Bamidbar Rabbah 14:10", "במדבר רבה י״ד:י׳"),
        ("Akeidat Yitzchak 59:1:7", "עקידת יצחק נ״ט:א׳:ז׳"),
        ("Deuteronomy 33", "דברים ל״ג"),
        ("Shabbat 21b:10", "שבת כ״א ע״ב"),
        ("Bava Metzia 77b", "בבא מציעא ע״ז ע״ב"),
        ("Zechariah 9:13", "זכריה ט׳:י״ג"),
        ("Proverbs 10:25", "משלי י׳:כ״ה"),
        ("I Samuel 2:9", "שמואל א ב׳:ט׳"),
        ("Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving", "תפילת על הנסים לחנוכה"),
        ("Siddur Sefard, Chanukah, Ma'oz Tzur", "סידור ספרד, חנוכה, מעוז צור"),
        ("Maoz Tzur", "פיוט מעוז צור"),
        ("Ma'oz Tzur 4", "פיוט מעוז צור ד׳"),
        ("Taalumot Chokhmah on Ecclesiastes 9:1", "תעלומות חכמה על קהלת ט׳:א׳"),
        ("Zohar, Vayera 12:1", "זוהר הקדוש, וירא י״ב:א׳"),
        ('External:ספר מצוות גדול (סמ"ג)', 'ספר מצוות גדול (סמ"ג)'),
        ("Wikisource:פיוט מעוז צור", "פיוט מעוז צור"),
        ("Dicta:פני יהושע על שבת כ״א ע״ב", "פני יהושע על שבת כ״א ע״ב"),
        ("Duties of the Heart, Fifth Treatise on Devotion of All Deeds 5", "חובות הלבבות, שער יחוד המעשה ה׳"),
        ("Shem MiShmuel, Vayeshev 1:6-7", 'שם משמואל, וישב תרע"א'),
        ("Shem MiShmuel, Passover 12:3", 'שם משמואל, פסח והגדה תרע"ג'),
        ("Shem MiShmuel, Shemini Atzeret and Simchat Torah 4:2", 'שם משמואל, שמיני עצרת ושמחת תורה תרע"ב'),
        ("Otzaria:אבני נזר אורח חיים סימן ת״נ", "אבני נזר אורח חיים סימן ת״נ"),
        ("JewishBooks:אבני נזר/אורח חיים/א", "אבני נזר/אורח חיים/א"),
    ]
    failures: list[str] = []
    for sref, expected in tests:
        got = resolve_hebrew_ref(sref)
        err = validate_display_ref_completeness(sref, got)
        if got != expected or err:
            failures.append(f"  FAIL {sref}: got={got!r}, expected={expected!r}, err={err}")
    _checks = [
        ("Ruth Rabbah 5:6 category", citation_category_for_ref("Ruth Rabbah 5:6", "tanach") == "midrash_aggadah"),
        ("Esther Rabbah 1:10 category", citation_category_for_ref("Esther Rabbah 1:10", "tanach") == "midrash_aggadah"),
        ("Bereishit Rabbah slug", resolve_book_meta("Bereishit Rabbah 84:3")[1] == "bereshit-rabbah"),
        ("Bereshit Rabbah slug", resolve_book_meta("Bereshit Rabbah 89:6")[1] == "bereshit-rabbah"),
        ("Shem MiShmuel corpus", resolve_book_meta("Shem MiShmuel, Passover 12:3")[0] == "shem_mishmuel"),
        (
            "Wikisource Maoz Tzur slug",
            resolve_book_meta("Wikisource:פיוט מעוז צור", "rishonim")[1] == "piyut-maoz-tzur",
        ),
        ("Dicta ext slug", resolve_book_meta("Dicta:ספר אלמוני פלמוני", "rishonim")[1].startswith("ext-")),
        (
            "Non-classical Sermons",
            is_non_classical_ref("Sermons Unto My People, Chanuka, Purim, and Special Shabbatot 2:1"),
        ),
        ("Non-classical Moreh", is_non_classical_ref("Moreh Nevukhei HaZeman, Gate 11; Inquiry of the Ancestors 7:25")),
        ("Non-classical Ein Yaakov Glick", is_non_classical_ref("Ein Yaakov (Glick Edition), Yoma 3:20")),
        ("Classical Ein Yaakov", not is_non_classical_ref("Ein Yaakov, Bava Metzia 10:1")),
    ]
    for _label, _ok in _checks:
        if not _ok:
            failures.append(f"  FAIL {_label}")
    if failures:
        print("SELF-TEST FAILED:\n" + "\n".join(failures))
        return 1
    print(f"hebrew_ref_resolver self-test PASSED ({len(tests)} ref cases + category/blacklist checks)!")
    return 0


if __name__ == "__main__":
    sys.exit(_run_self_test())
