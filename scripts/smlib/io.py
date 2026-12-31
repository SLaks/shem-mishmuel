"""Atomic file writes (temp file + `os.replace`) with Windows lock retry.

On Windows, antivirus scanners, the Search Indexer, or dev-server file watchers can briefly
hold a handle on the destination file, making `os.replace` fail with `PermissionError`
(WinError 5 / 32). These helpers retry a few times with a short delay before giving up.
A reader never observes a half-written file: either the old or the new content is visible.
"""

from __future__ import annotations

from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import logging
import math
import os
import sqlite3
import sys
import tempfile
import threading
import weakref
import time
import re
from pathlib import Path
from typing import Any, Literal, Callable, Generic, TypeVar
import uuid

from .hebrew_text import norm_search_consonants

_PROCESS_START_NS: int = time.time_ns()
_T = TypeVar("_T")
_MISSING: Any = object()

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - stdlib fallback
    _orjson = None  # type: ignore[assignment]

__all__ = [
    "ensure_utf8_stdio",
    "atomic_replace_file",
    "atomic_write_bytes",
    "atomic_write_text",
    "atomic_write_json",
    "serialize_json_bytes",
    "fast_loads",
    "read_json",
    "FileBackedCache",
    "file_lock",
    "safe_slug",
    "hashed_slug",
    "open_sqlite",
    "open_readonly_or_empty_sqlite",
    "sqlite_corpus_write_tx",
    "fetch_existing_refs",
    "fetch_segments_map_by_refs",
    "get_segments_schema_meta",
    "search_segments_by_prefix",
    "sql_prefix_range",
    "ref_or_descendant_in_segments",
    "ensure_sefaria_indexes",
    "drop_redundant_sefaria_indexes",
    "is_external_content_fts",
    "ensure_external_content_fts_schema",
    "optimize_sqlite",
    "sqlite_health_report",
    "get_sqlite_corpus_epoch",
    "get_process_corpus_epoch_seq",
    "bump_sqlite_corpus_epoch",
    "utc_now_dt",
    "utc_now_iso",
]


def utc_now_dt() -> datetime:
    """Return the current timezone-aware UTC `datetime`."""
    return datetime.now(timezone.utc)


def utc_now_iso(
    *, timespec: Literal["auto", "hours", "minutes", "seconds", "milliseconds", "microseconds"] = "seconds"
) -> str:
    """Return the current UTC timestamp formatted as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec=timespec)


def safe_slug(text: str, max_len: int = 80) -> str:
    """Convert any ref or identifier into a portable ASCII/underscore slug cleanly."""
    slug = re.sub(r"[^a-zA-Z0-9_.-]+", "_", (text or "").strip()).strip("_.-").lower()
    if max_len > 0 and len(slug) > max_len:
        slug = slug[:max_len].rstrip("_.-")
    return slug or "item"


def hashed_slug(text: str, *, max_len: int = 80, empty_prefix: str = "") -> str:
    """Convert `text` into a case-preserving slug with a short SHA-1 suffix for cache stability."""
    h = hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:8]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", text or "").strip("_")
    if max_len > 0:
        stem = stem[:max_len]
    if not stem and empty_prefix:
        return f"{empty_prefix}_{h}"
    return f"{stem}_{h}"


@contextmanager
def file_lock(
    path: str | os.PathLike[str], *, timeout_s: float = 30.0, stale_after_s: float = 120.0
) -> Generator[None, None, None]:
    """Cross-platform advisory lockfile using exclusive `O_CREAT | O_EXCL` with unique owner token and mtime heartbeat."""
    target = Path(path)
    lock_p = target.parent / f".{target.name}.lock"
    reap_p = target.parent / f".{target.name}.lock.reap"
    lock_p.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(0.5, float(timeout_s))
    owner_token = f"{os.getpid()}:{_PROCESS_START_NS}:{uuid.uuid4().hex}\n"
    acquired = False
    stop_heartbeat = threading.Event()
    heartbeat_thread: threading.Thread | None = None

    def _heartbeat() -> None:
        interval = max(0.5, min(30.0, float(stale_after_s) / 3.0))
        while not stop_heartbeat.wait(interval):
            try:
                if lock_p.read_text(encoding="ascii") != owner_token:
                    break
                os.utime(lock_p, None)
            except OSError:
                break

    try:
        while True:
            try:
                fd = os.open(str(lock_p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, owner_token.encode("ascii"))
                finally:
                    os.close(fd)
                acquired = True
                break
            except FileExistsError:
                try:
                    age = time.time() - lock_p.stat().st_mtime
                    if age > stale_after_s:
                        # Serialize stale lock reaping so two waiters never unlink a freshly acquired lock
                        reap_fd = -1
                        reap_acquired = False
                        try:
                            reap_fd = os.open(str(reap_p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                            os.close(reap_fd)
                            reap_fd = -1
                            reap_acquired = True
                            if lock_p.exists() and (time.time() - lock_p.stat().st_mtime) > stale_after_s:
                                lock_p.unlink(missing_ok=True)
                            continue
                        except FileExistsError:
                            try:
                                if (time.time() - reap_p.stat().st_mtime) > stale_after_s:
                                    reap_p.unlink(missing_ok=True)
                            except OSError:
                                pass
                        finally:
                            if reap_fd >= 0:
                                os.close(reap_fd)
                            if reap_acquired:
                                reap_p.unlink(missing_ok=True)
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for lock {lock_p}") from None
                time.sleep(0.05)
        heartbeat_thread = threading.Thread(target=_heartbeat, name=f"file-lock-hb-{target.name}", daemon=True)
        heartbeat_thread.start()
        yield
    finally:
        stop_heartbeat.set()
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=1.0)
        if acquired:
            try:
                if lock_p.is_file() and lock_p.read_text(encoding="ascii", errors="ignore") == owner_token:
                    lock_p.unlink(missing_ok=True)
            except OSError:
                pass


def atomic_replace_file(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    *,
    retries: int = 8,
    retry_delay: float = 0.04,
) -> None:
    """Atomically move `src` over `dst`, retrying on transient `PermissionError`.

    `retries` is the number of additional attempts after the first failure.
    The last `PermissionError` is re-raised if every attempt fails.
    """
    attempts = max(0, int(retries)) + 1
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            time.sleep(retry_delay * (attempt + 1))


def atomic_write_text(
    path: str | os.PathLike[str],
    text: str,
    *,
    encoding: str = "utf-8",
    retries: int = 8,
    retry_delay: float = 0.04,
    newline: str | None = None,
) -> Path:
    """Write `text` to `path` atomically (same-directory temp file + replace). Returns the path.

    `newline=None` (default) matches `Path.write_text` (platform line endings), so switching a
    caller from `write_text` to this helper produces byte-identical files. Pass `newline=""`
    to write `\\n` verbatim.
    """
    dst = Path(path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    fd_owned = True
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as fh:
            fd_owned = False
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        atomic_replace_file(tmp_name, dst, retries=retries, retry_delay=retry_delay)
    except BaseException:
        if fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return dst


def atomic_write_bytes(
    path: str | os.PathLike[str],
    data: bytes,
    *,
    retries: int = 8,
    retry_delay: float = 0.04,
) -> Path:
    """Write raw `bytes` to `path` atomically (same-directory temp file + fsync + replace)."""
    dst = Path(path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    fd_owned = True
    try:
        with os.fdopen(fd, "wb") as fh:
            fd_owned = False
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        atomic_replace_file(tmp_name, dst, retries=retries, retry_delay=retry_delay)
    except BaseException:
        if fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return dst


def _validate_json_values(obj: Any) -> None:
    """Reject non-finite floats (`NaN`/`Inf`) and non-string dict keys consistently across JSON backends."""
    stack: list[Any] = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, float):
            if not math.isfinite(cur):
                raise ValueError(f"Out of range float values are not JSON compliant: {cur!r}")
        elif isinstance(cur, dict):
            for k, v in cur.items():
                if not isinstance(k, str):
                    raise TypeError(f"JSON object keys must be str, got {type(k).__name__}")
                if isinstance(v, (float, dict, list, tuple)):
                    stack.append(v)
        elif isinstance(cur, (list, tuple)):
            stack.extend(item for item in cur if isinstance(item, (float, dict, list, tuple)))


def serialize_json_bytes(
    obj: Any,
    *,
    ensure_ascii: bool = False,
    indent: int | None = 2,
    sort_keys: bool = False,
    trailing_newline: bool = False,
) -> bytes:
    """Serialize `obj` to UTF-8 JSON bytes using `orjson` (`OPT_INDENT_2`) with strict NaN/key validation."""
    _validate_json_values(obj)
    if _orjson is not None and not ensure_ascii and indent in (None, 2):
        opt = 0
        if indent == 2:
            opt |= _orjson.OPT_INDENT_2
        if sort_keys:
            opt |= _orjson.OPT_SORT_KEYS
        raw = _orjson.dumps(obj, option=opt)
        if trailing_newline:
            raw += b"\n"
        return raw
    text = json.dumps(obj, ensure_ascii=ensure_ascii, indent=indent, sort_keys=sort_keys, allow_nan=False)
    if trailing_newline:
        text += "\n"
    return text.encode("utf-8")


def atomic_write_json(
    path: str | os.PathLike[str],
    obj: Any,
    *,
    ensure_ascii: bool = False,
    indent: int | None = 2,
    sort_keys: bool = False,
    trailing_newline: bool = False,
    retries: int = 8,
    retry_delay: float = 0.04,
    pre_serialized: str | bytes | None = None,
) -> Path:
    """Serialize `obj` as JSON (UTF-8) and write it atomically. Serialization happens before
    any file is touched, so a non-serializable object never truncates the destination."""
    if pre_serialized is not None:
        raw = pre_serialized.encode("utf-8") if isinstance(pre_serialized, str) else bytes(pre_serialized)
    else:
        raw = serialize_json_bytes(
            obj,
            ensure_ascii=ensure_ascii,
            indent=indent,
            sort_keys=sort_keys,
            trailing_newline=trailing_newline,
        )
    return atomic_write_bytes(path, raw, retries=retries, retry_delay=retry_delay)


def fast_loads(raw: str | bytes) -> Any:
    """Parse JSON via `orjson` when available, falling back cleanly to stdlib `json.loads`."""
    if _orjson is not None:
        return _orjson.loads(raw)
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    return json.loads(raw)


_VALID_ON_CORRUPT_MODES = frozenset({"raise", "none"})


def read_json(
    path: str | os.PathLike[str],
    *,
    missing: Any = _MISSING,
    on_corrupt: str = "raise",
) -> Any:
    """Read and parse a UTF-8 JSON file using `fast_loads` with explicit missing/corrupt semantics."""
    if on_corrupt not in _VALID_ON_CORRUPT_MODES:
        raise ValueError(f"Invalid on_corrupt mode {on_corrupt!r}; expected 'raise' or 'none'")
    p = Path(path)
    if not p.exists():
        if missing is not _MISSING:
            return missing
        raise FileNotFoundError(str(p))
    raw = p.read_bytes()
    try:
        return fast_loads(raw)
    except (ValueError, UnicodeDecodeError):
        if on_corrupt == "none":
            return None
        raise


_LIVE_FILE_CACHES: weakref.WeakSet[FileBackedCache[Any]] = weakref.WeakSet()


def _reset_file_caches_after_fork() -> None:
    for cache_inst in list(_LIVE_FILE_CACHES):
        cache_inst._reset_locks_after_fork()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_file_caches_after_fork)


class FileBackedCache(Generic[_T]):
    """Thread-safe, fork-safe single-flight cache keyed on `(norm_path, st_ino, st_mtime_ns, st_size)`."""

    def __init__(self, loader: Callable[[Path], _T]) -> None:
        self._loader = loader
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[tuple[int, int, int], _T]] = {}
        self._key_locks: dict[str, threading.RLock] = {}
        _LIVE_FILE_CACHES.add(self)

    def _reset_locks_after_fork(self) -> None:
        self._lock = threading.Lock()
        self._key_locks = {}

    @staticmethod
    def _stat_sig(p: Path) -> tuple[int, int, int]:
        st = p.stat()
        return (int(st.st_ino), int(st.st_mtime_ns), int(st.st_size))

    def get(self, path: str | os.PathLike[str]) -> _T:
        p = Path(path)
        norm = os.path.normcase(os.path.abspath(str(p)))
        sig = self._stat_sig(p)
        with self._lock:
            hit = self._entries.get(norm)
            if hit is not None and hit[0] == sig:
                return hit[1]
            klock = self._key_locks.get(norm)
            if klock is None:
                klock = threading.RLock()
                self._key_locks[norm] = klock

        with klock:
            sig_before = self._stat_sig(p)
            with self._lock:
                hit2 = self._entries.get(norm)
                if hit2 is not None and hit2[0] == sig_before:
                    return hit2[1]
            val = self._loader(p)
            try:
                sig_after = self._stat_sig(p)
            except OSError:
                sig_after = None
            if sig_after is not None and sig_after == sig_before:
                with self._lock:
                    cur = self._entries.get(norm)
                    if cur is None or cur[0][1] <= sig_after[1]:
                        self._entries[norm] = (sig_after, val)
            return val

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_VALID_SQLITE_SYNC_MODES = frozenset({"OFF", "NORMAL", "FULL", "EXTRA"})


@contextmanager
def open_sqlite(
    path: str | os.PathLike[str],
    *,
    timeout: float = 30.0,
    busy_timeout_ms: int = 5000,
    readonly: bool = False,
    cache_kb: int = 65536,
    mmap_mb: int = 256,
    wal: bool = True,
    synchronous: str | None = "NORMAL",
    optimize_on_close: bool = False,
) -> Generator[sqlite3.Connection, None, None]:
    """Open a SQLite connection and guarantee `.close()` on exit (unlike `with sqlite3.connect`)."""
    sync_mode: str | None = None
    if synchronous is not None:
        sync_mode = str(synchronous).strip().upper()
        if sync_mode not in _VALID_SQLITE_SYNC_MODES:
            raise ValueError(
                f"Invalid SQLite synchronous mode {synchronous!r}; expected one of {sorted(_VALID_SQLITE_SYNC_MODES)}"
            )

    p = Path(path)
    is_memory = str(path) == ":memory:"
    if readonly and not is_memory:
        uri = f"{p.resolve().as_uri()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=timeout)
    else:
        con = sqlite3.connect(str(path), timeout=timeout)
    try:
        if not readonly:
            try:
                con.execute("PRAGMA recursive_triggers = ON")
            except sqlite3.OperationalError as exc:
                logging.getLogger("smlib.io").warning(
                    "Failed enabling PRAGMA recursive_triggers=ON on %s: %s", path, exc
                )
        if busy_timeout_ms > 0:
            con.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        if not is_memory:
            if cache_kb > 0:
                con.execute(f"PRAGMA cache_size = -{int(cache_kb)}")
            con.execute("PRAGMA temp_store = MEMORY")
            if mmap_mb > 0:
                try:
                    con.execute(f"PRAGMA mmap_size = {int(mmap_mb) * 1024 * 1024}")
                except sqlite3.OperationalError:
                    pass
            if not readonly:
                if wal:
                    try:
                        con.execute("PRAGMA journal_mode = WAL")
                    except sqlite3.OperationalError:
                        pass
                if sync_mode is not None:
                    try:
                        con.execute(f"PRAGMA synchronous = {sync_mode}")
                    except sqlite3.OperationalError:
                        pass
        yield con
    finally:
        try:
            if optimize_on_close and not readonly and not is_memory:
                try:
                    con.execute("PRAGMA optimize")
                except sqlite3.Error:
                    pass
        finally:
            _evict_schema_meta_cache(con)
            con.close()


_EMPTY_SQLITE_DDL = """
CREATE TABLE IF NOT EXISTS corpus_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS segments (
    sefaria_ref TEXT PRIMARY KEY,
    sefaria_url TEXT NOT NULL DEFAULT '',
    book_he TEXT NOT NULL DEFAULT '',
    author_he TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    intellectual_stream TEXT NOT NULL DEFAULT '',
    stream_label_he TEXT NOT NULL DEFAULT '',
    he_text TEXT NOT NULL DEFAULT '',
    he_consonants TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    he_ref TEXT NOT NULL DEFAULT '',
    chronology_tier INTEGER,
    era_year INTEGER
);
CREATE TABLE IF NOT EXISTS seg_he_refs (
    sefaria_ref TEXT PRIMARY KEY,
    he_ref TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5(
    sefaria_ref UNINDEXED,
    he_consonants,
    content='segments',
    content_rowid='rowid'
);
CREATE TABLE IF NOT EXISTS cocitations (
    anchor_ref TEXT NOT NULL,
    target_ref TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (anchor_ref, target_ref)
);
CREATE TABLE IF NOT EXISTS external_cocitations (
    anchor_ref TEXT NOT NULL,
    ext_ref TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (anchor_ref, ext_ref)
);
CREATE TABLE IF NOT EXISTS external_segments (
    ext_ref TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    work_he TEXT NOT NULL DEFAULT '',
    author_he TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    he_text TEXT NOT NULL DEFAULT '',
    he_consonants TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    he_ref TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS external_segments_fts USING fts5(
    ext_ref UNINDEXED,
    work_he,
    he_consonants,
    content='external_segments',
    content_rowid='rowid'
);
CREATE TABLE IF NOT EXISTS external_segments_meta (
    ext_ref TEXT PRIMARY KEY,
    canonical_work_key TEXT NOT NULL DEFAULT '',
    siman_header_he TEXT NOT NULL DEFAULT '',
    provider_rank INTEGER NOT NULL DEFAULT 99,
    is_duplicate INTEGER NOT NULL DEFAULT 0,
    preferred_ext_ref TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS shem_mishmuel_corpus (
    unit_ref TEXT PRIMARY KEY,
    section_id TEXT NOT NULL DEFAULT '',
    section_title_he TEXT NOT NULL DEFAULT '',
    volume_id TEXT NOT NULL DEFAULT '',
    chapter INTEGER NOT NULL DEFAULT 0,
    start_seg INTEGER NOT NULL DEFAULT 0,
    end_seg INTEGER NOT NULL DEFAULT 0,
    year_he TEXT NOT NULL DEFAULT '',
    year_num INTEGER NOT NULL DEFAULT 0,
    occasion_he TEXT NOT NULL DEFAULT '',
    sefaria_url TEXT NOT NULL DEFAULT '',
    he_text TEXT NOT NULL DEFAULT '',
    he_consonants TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    he_ref TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS shem_mishmuel_corpus_fts USING fts5(
    unit_ref UNINDEXED,
    he_consonants,
    content='shem_mishmuel_corpus',
    content_rowid='rowid'
);
CREATE TABLE IF NOT EXISTS topic_refs (
    topic_slug TEXT NOT NULL,
    ref TEXT NOT NULL,
    PRIMARY KEY (topic_slug, ref)
);
CREATE TABLE IF NOT EXISTS topic_graph (
    from_topic TEXT NOT NULL,
    to_topic TEXT NOT NULL,
    link_type TEXT NOT NULL DEFAULT 'related-to',
    PRIMARY KEY (from_topic, to_topic, link_type)
);
"""


@contextmanager
def open_readonly_or_empty_sqlite(path: str | os.PathLike[str]) -> Generator[sqlite3.Connection, None, None]:
    """Open an existing SQLite DB read-only, or an in-memory empty-schema DB when `path` is absent."""
    p = Path(path)
    if p.is_file():
        with open_sqlite(p, readonly=True) as con:
            yield con
        return
    with open_sqlite(":memory:", readonly=False, wal=False, synchronous=None) as con:
        con.executescript(_EMPTY_SQLITE_DDL)
        yield con


def sql_prefix_range(prefix: str) -> tuple[str, str]:
    """Return `(lo, hi)` bounds for binary-collation B-tree prefix range seeks (`col >= ? AND col < ?`).

    Skips the UTF-16 surrogate block `0xD800..0xDFFF` so SQLite UTF-8 encoding never raises `UnicodeEncodeError`.
    """
    if not prefix:
        raise ValueError("sql_prefix_range requires a non-empty prefix")
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in prefix):
        raise ValueError(f"Prefix contains UTF-16 surrogate code point: {prefix!r}")
    chars = list(prefix)
    for i in range(len(chars) - 1, -1, -1):
        code = ord(chars[i])
        if code < 0x10FFFF:
            next_code = 0xE000 if code == 0xD7FF else code + 1
            return prefix, "".join(chars[:i]) + chr(next_code)
    raise ValueError(f"Cannot compute exclusive upper bound for prefix {prefix!r}")


def ref_or_descendant_in_segments(cur: sqlite3.Cursor, ref_candidates: Sequence[str]) -> bool:
    """Return True if any Sefaria ref candidate (or its `:descendant`) exists in `segments`."""
    for cand in ref_candidates:
        c = str(cand or "").strip()
        if not c:
            continue
        lo, hi = sql_prefix_range(c)
        row = cur.execute(
            "SELECT 1 FROM segments WHERE sefaria_ref >= ? AND sefaria_ref < ? "
            "AND (sefaria_ref = ? OR sefaria_ref LIKE ?) LIMIT 1",
            (lo, hi, c, f"{c}:%"),
        ).fetchone()
        if row is not None:
            return True
    return False


_SCHEMA_META_LOCK = threading.Lock()
_SCHEMA_META_CACHE: dict[tuple[int, str, int, int, int, int], tuple[set[str], bool, bool]] = {}


def _evict_schema_meta_cache(conn: sqlite3.Connection) -> None:
    conn_id = id(conn)
    with _SCHEMA_META_LOCK:
        stale_keys = [k for k in _SCHEMA_META_CACHE if k[0] == conn_id]
        for k in stale_keys:
            _SCHEMA_META_CACHE.pop(k, None)


def get_segments_schema_meta(sqlite_cur: sqlite3.Cursor | sqlite3.Connection) -> tuple[set[str], bool, bool]:
    """Return `(segments_cols, has_seg_he_refs, has_segments_fts)`.

    Caches file-backed connections by `(id(conn), norm_path, st_ino, st_mtime_ns, st_size, schema_version)`
    and skips caching for `:memory:` databases so raw `sqlite3.connect(':memory:')` reuse never collides.
    """
    conn = sqlite_cur if isinstance(sqlite_cur, sqlite3.Connection) else sqlite_cur.connection
    db_row = conn.execute("PRAGMA database_list").fetchone()
    db_file = str(db_row[2] or "") if db_row and len(db_row) >= 3 else ""
    conn_id = id(conn)
    cache_key: tuple[int, str, int, int, int, int] | None = None
    if db_file:
        sv_row = conn.execute("PRAGMA schema_version").fetchone()
        schema_ver = int(sv_row[0]) if sv_row and sv_row[0] is not None else 0
        try:
            st = os.stat(db_file)
            stat_sig = (int(st.st_ino), int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            stat_sig = (0, 0, 0)
        norm_path = os.path.normcase(os.path.abspath(db_file))
        cache_key = (conn_id, norm_path, stat_sig[0], stat_sig[1], stat_sig[2], schema_ver)
        with _SCHEMA_META_LOCK:
            cached = _SCHEMA_META_CACHE.get(cache_key)
        if cached is not None:
            return cached
    cols = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
    has_seg_he_refs = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seg_he_refs'").fetchone()
    )
    has_fts = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='segments_fts'").fetchone())
    meta = (cols, has_seg_he_refs, has_fts)
    if cache_key is not None:
        with _SCHEMA_META_LOCK:
            if len(_SCHEMA_META_CACHE) > 256:
                _SCHEMA_META_CACHE.clear()
            for k in [k for k in _SCHEMA_META_CACHE if k[0] == conn_id]:
                _SCHEMA_META_CACHE.pop(k, None)
            _SCHEMA_META_CACHE[cache_key] = meta
    return meta


def search_segments_by_prefix(
    sqlite_cur: sqlite3.Cursor,
    prefix: str,
    query_terms: Sequence[str] = (),
    *,
    limit: int = 2000,
) -> list[tuple[str, str, str, str, str]]:
    """Query `segments` under `prefix` preferring FTS5 keyword recall + B-tree range scan, falling back to full range."""
    pref_clean = str(prefix or "").rstrip("%")
    if not pref_clean:
        return []
    lo, hi = sql_prefix_range(pref_clean)
    cols, has_seg_he_refs, has_fts = get_segments_schema_meta(sqlite_cur)
    cat_expr = "s.category" if "category" in cols else "''"
    url_expr = "s.sefaria_url" if "sefaria_url" in cols else "''"
    wc_filter = "AND s.word_count <= 2500" if "word_count" in cols else ""
    if has_seg_he_refs and "he_ref" in cols:
        href_expr = (
            "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref = s.sefaria_ref), '')"
        )
    elif "he_ref" in cols:
        href_expr = "COALESCE(s.he_ref, '')"
    elif has_seg_he_refs:
        href_expr = "COALESCE((SELECT he_ref FROM seg_he_refs WHERE sefaria_ref = s.sefaria_ref), '')"
    else:
        href_expr = "''"

    if pref_clean[-1] in (" ", ",", ":", "."):
        boundary_sql = ""
        boundary_params: tuple[Any, ...] = ()
    elif pref_clean[-1].isdigit():
        boundary_sql = "AND s.sefaria_ref NOT GLOB ?"
        boundary_params = (f"{pref_clean}[0-9]*",)
    else:
        boundary_sql = "AND (s.sefaria_ref = ? OR SUBSTR(s.sefaria_ref, ?, 1) IN (' ', ',', ':', '.'))"
        boundary_params = (pref_clean, len(pref_clean) + 1)

    # Fast path: when the prefix range itself fits within `limit`, a direct PK B-tree range scan
    # (~1 ms) beats a corpus-wide FTS5 OR scan (~2s) with 100% recall.
    range_rows = sqlite_cur.execute(
        f"""
        SELECT s.sefaria_ref, {url_expr}, {cat_expr}, s.he_text, {href_expr}
        FROM segments s
        WHERE s.sefaria_ref >= ? AND s.sefaria_ref < ?
          {boundary_sql}
          {wc_filter}
        LIMIT ?
        """,
        (lo, hi, *boundary_params, limit + 1),
    ).fetchall()
    if len(range_rows) <= limit:
        return range_rows

    clean_tokens: list[str] = []
    for t in query_terms:
        cleaned = norm_search_consonants(str(t or ""))
        cleaned = re.sub(r'["*()\']', " ", cleaned)
        clean_tokens.extend(tok for tok in cleaned.split() if len(tok) >= 2)
    fts_tokens = list(dict.fromkeys(clean_tokens))[:6]

    rows: list[tuple[str, str, str, str, str]] = []
    if has_fts and fts_tokens:
        fts_query = " OR ".join(f'"{t}"' for t in fts_tokens)
        try:
            rows = sqlite_cur.execute(
                f"""
                SELECT s.sefaria_ref, {url_expr}, {cat_expr}, s.he_text, {href_expr}
                FROM segments_fts f
                JOIN segments s ON s.rowid = f.rowid
                WHERE f.he_consonants MATCH ?
                  AND s.sefaria_ref >= ? AND s.sefaria_ref < ?
                  {boundary_sql}
                  {wc_filter}
                LIMIT ?
                """,
                (fts_query, lo, hi, *boundary_params, min(500, limit)),
            ).fetchall()
        except sqlite3.Error:
            rows = []

    if rows:
        return rows

    return range_rows[:limit]


def fetch_existing_refs(
    sqlite_cur: sqlite3.Connection | sqlite3.Cursor,
    table: str,
    key_col: str,
    refs: Sequence[str] | set[str],
    *,
    chunk_size: int = 400,
) -> set[str]:
    """Return subset of `refs` that exist in `table(key_col)` using chunked `IN (...)` queries."""
    uniq = sorted({str(r) for r in refs if r})
    if not uniq:
        return set()
    found: set[str] = set()
    for off in range(0, len(uniq), chunk_size):
        batch = uniq[off : off + chunk_size]
        ph = ",".join("?" for _ in batch)
        for row in sqlite_cur.execute(f"SELECT {key_col} FROM {table} WHERE {key_col} IN ({ph})", tuple(batch)):
            if row and row[0]:
                found.add(str(row[0]))
    return found


def fetch_segments_map_by_refs(
    sqlite_cur: sqlite3.Connection | sqlite3.Cursor,
    refs: Sequence[str] | set[str],
    *,
    chunk_size: int = 400,
) -> dict[str, tuple[str, str, str, str, str]]:
    """Fetch `{sefaria_ref: (sefaria_ref, sefaria_url, category, he_text, he_ref)}` only for `refs`."""
    uniq = sorted({str(r) for r in refs if r})
    if not uniq:
        return {}
    out: dict[str, tuple[str, str, str, str, str]] = {}
    for off in range(0, len(uniq), chunk_size):
        batch = uniq[off : off + chunk_size]
        ph = ",".join("?" for _ in batch)
        for row in sqlite_cur.execute(
            f"SELECT sefaria_ref, sefaria_url, category, he_text, he_ref FROM segments WHERE sefaria_ref IN ({ph})",
            tuple(batch),
        ):
            out[str(row[0])] = (
                str(row[0]),
                str(row[1] or ""),
                str(row[2] or ""),
                str(row[3] or ""),
                str(row[4] or ""),
            )
    return out


_SEFARIA_INDEX_SPECS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    (
        "idx_segments_category_wc",
        "segments",
        ("category", "word_count"),
        "CREATE INDEX IF NOT EXISTS idx_segments_category_wc ON segments(category, word_count)",
    ),
    (
        "idx_segments_stream_wc",
        "segments",
        ("intellectual_stream", "word_count"),
        "CREATE INDEX IF NOT EXISTS idx_segments_stream_wc ON segments(intellectual_stream, word_count)",
    ),
    (
        "idx_segments_ref_nocase",
        "segments",
        ("sefaria_ref",),
        "CREATE INDEX IF NOT EXISTS idx_segments_ref_nocase ON segments(sefaria_ref COLLATE NOCASE)",
    ),
    (
        "idx_segments_book_wc",
        "segments",
        ("book_he", "sefaria_ref", "word_count"),
        "CREATE INDEX IF NOT EXISTS idx_segments_book_wc ON segments(book_he, sefaria_ref, word_count) WHERE book_he != ''",
    ),
    (
        "idx_cocite_target",
        "cocitations",
        ("target_ref",),
        "CREATE INDEX IF NOT EXISTS idx_cocite_target ON cocitations(target_ref)",
    ),
    (
        "idx_cocite_anchor_cat",
        "cocitations",
        ("anchor_ref", "category"),
        "CREATE INDEX IF NOT EXISTS idx_cocite_anchor_cat ON cocitations(anchor_ref, category)",
    ),
    (
        "idx_ext_cocite_ext_ref",
        "external_cocitations",
        ("ext_ref",),
        "CREATE INDEX IF NOT EXISTS idx_ext_cocite_ext_ref ON external_cocitations(ext_ref)",
    ),
    (
        "idx_ext_meta_is_dup_ref",
        "external_segments_meta",
        ("is_duplicate", "ext_ref"),
        "CREATE INDEX IF NOT EXISTS idx_ext_meta_is_dup_ref ON external_segments_meta(ext_ref) WHERE is_duplicate = 1",
    ),
    (
        "idx_ext_meta_siman_active",
        "external_segments_meta",
        ("is_duplicate", "siman_header_he", "ext_ref"),
        "CREATE INDEX IF NOT EXISTS idx_ext_meta_siman_active ON external_segments_meta(siman_header_he, ext_ref) WHERE is_duplicate = 0 AND siman_header_he != ''",
    ),
    (
        "idx_ext_segments_wc",
        "external_segments",
        ("word_count",),
        "CREATE INDEX IF NOT EXISTS idx_ext_segments_wc ON external_segments(word_count)",
    ),
    (
        "idx_ext_segments_cat_wc",
        "external_segments",
        ("category", "word_count"),
        "CREATE INDEX IF NOT EXISTS idx_ext_segments_cat_wc ON external_segments(category, word_count)",
    ),
    (
        "idx_ext_segments_provider_work",
        "external_segments",
        ("provider", "work_he"),
        "CREATE INDEX IF NOT EXISTS idx_ext_segments_provider_work ON external_segments(provider, work_he)",
    ),
    (
        "idx_cite_rerank_model_ref",
        "citation_rerank_cache",
        ("model_name", "ref_key"),
        "CREATE INDEX IF NOT EXISTS idx_cite_rerank_model_ref ON citation_rerank_cache(model_name, ref_key)",
    ),
    (
        "idx_emb_ref_key",
        "passage_embeddings",
        ("ref_key",),
        "CREATE INDEX IF NOT EXISTS idx_emb_ref_key ON passage_embeddings(ref_key)",
    ),
    (
        "idx_emb_ref_key_nocase",
        "passage_embeddings",
        ("source_table", "ref_key"),
        "CREATE INDEX IF NOT EXISTS idx_emb_ref_key_nocase ON passage_embeddings(source_table, ref_key COLLATE NOCASE)",
    ),
    (
        "idx_emb_chunks_tbl_ref_nocase",
        "passage_embeddings_chunks",
        ("source_table", "ref_key"),
        "CREATE INDEX IF NOT EXISTS idx_emb_chunks_tbl_ref_nocase ON passage_embeddings_chunks(source_table, ref_key COLLATE NOCASE)",
    ),
    (
        "idx_cite_fast_tbl_ref_nocase",
        "citation_embeddings_fast",
        ("source_table", "ref_key"),
        "CREATE INDEX IF NOT EXISTS idx_cite_fast_tbl_ref_nocase ON citation_embeddings_fast(source_table, ref_key COLLATE NOCASE)",
    ),
    (
        "idx_sm_corpus_section_year",
        "shem_mishmuel_corpus",
        ("section_id", "year_num"),
        "CREATE INDEX IF NOT EXISTS idx_sm_corpus_section_year ON shem_mishmuel_corpus(section_id, year_num)",
    ),
    (
        "idx_sm_corpus_wc",
        "shem_mishmuel_corpus",
        ("word_count",),
        "CREATE INDEX IF NOT EXISTS idx_sm_corpus_wc ON shem_mishmuel_corpus(word_count)",
    ),
)

_REDUNDANT_SEFARIA_INDEXES: tuple[str, ...] = (
    "idx_cocite_anchor",
    "idx_ext_cocite_anchor",
    "idx_ext_meta_dup",
    "idx_cite_fast_ref",
    "idx_emb_chunks_tbl_ref",
    "idx_topic_refs_slug",
)

_FTS5_TABLES: tuple[str, ...] = (
    "segments_fts",
    "external_segments_fts",
    "shem_mishmuel_corpus_fts",
)

_EXTERNAL_FTS5_SPECS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    (
        "segments_fts",
        "segments",
        ("sefaria_ref", "he_consonants"),
        "sefaria_ref UNINDEXED, he_consonants",
    ),
    (
        "external_segments_fts",
        "external_segments",
        ("ext_ref", "work_he", "he_consonants"),
        "ext_ref UNINDEXED, work_he, he_consonants",
    ),
    (
        "shem_mishmuel_corpus_fts",
        "shem_mishmuel_corpus",
        ("unit_ref", "he_consonants"),
        "unit_ref UNINDEXED, he_consonants",
    ),
)


def is_external_content_fts(conn: sqlite3.Connection, fts_table: str) -> bool:
    """Return True when `fts_table` is an FTS5 virtual table backed by external `content=` storage."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (fts_table,),
    ).fetchone()
    if not row or not row[0]:
        return False
    sql_low = re.sub(r"\s+", "", str(row[0]).lower())
    return "usingfts5(" in sql_low and "content='" in sql_low and "content=''" not in sql_low


def _fts_trigger_ddl(fts_tbl: str, base_tbl: str, cols: tuple[str, ...]) -> list[str]:
    cols_csv = ", ".join(cols)
    new_vals = ", ".join(f"COALESCE(new.{c}, '')" for c in cols)
    old_vals = ", ".join(f"COALESCE(old.{c}, '')" for c in cols)
    return [
        (
            f'CREATE TRIGGER IF NOT EXISTS "trg_{fts_tbl}_ai" AFTER INSERT ON "{base_tbl}" BEGIN '
            f'INSERT INTO "{fts_tbl}"(rowid, {cols_csv}) VALUES (new.rowid, {new_vals}); '
            f"END"
        ),
        (
            f'CREATE TRIGGER IF NOT EXISTS "trg_{fts_tbl}_ad" AFTER DELETE ON "{base_tbl}" BEGIN '
            f'INSERT INTO "{fts_tbl}"("{fts_tbl}", rowid, {cols_csv}) VALUES (\'delete\', old.rowid, {old_vals}); '
            f"END"
        ),
        (
            f'CREATE TRIGGER IF NOT EXISTS "trg_{fts_tbl}_au" AFTER UPDATE OF {cols_csv} ON "{base_tbl}" BEGIN '
            f'INSERT INTO "{fts_tbl}"("{fts_tbl}", rowid, {cols_csv}) VALUES (\'delete\', old.rowid, {old_vals}); '
            f'INSERT INTO "{fts_tbl}"(rowid, {cols_csv}) VALUES (new.rowid, {new_vals}); '
            f"END"
        ),
    ]


def ensure_external_content_fts_schema(
    conn: sqlite3.Connection,
    *,
    rebuild_if_migrated: bool = True,
) -> dict[str, list[str]]:
    """Create or migrate FTS5 tables to external-content storage + triggers (zero `*_fts_content` bloat)."""
    try:
        conn.execute("PRAGMA recursive_triggers = ON")
    except sqlite3.OperationalError:
        pass
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    existing_trigs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()}
    migrated: list[str] = []
    triggers_created: list[str] = []
    rebuilt: list[str] = []

    for fts_tbl, base_tbl, cols, col_ddl in _EXTERNAL_FTS5_SPECS:
        if base_tbl not in tables:
            continue
        base_cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{base_tbl}")').fetchall()}
        if not set(cols).issubset(base_cols):
            continue

        needs_recreate = False
        if fts_tbl not in tables:
            needs_recreate = True
        else:
            fts_cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{fts_tbl}")').fetchall()}
            if not is_external_content_fts(conn, fts_tbl) or "shingles_4gram" in fts_cols:
                needs_recreate = True

        if needs_recreate:
            conn.execute(f'DROP TABLE IF EXISTS "{fts_tbl}"')
            conn.execute(
                f"CREATE VIRTUAL TABLE \"{fts_tbl}\" USING fts5({col_ddl}, content='{base_tbl}', content_rowid='rowid')"
            )
            migrated.append(fts_tbl)
            tables.add(fts_tbl)

        for trig_suffix in ("ai", "ad", "au"):
            tname = f"trg_{fts_tbl}_{trig_suffix}"
            if needs_recreate and tname in existing_trigs:
                conn.execute(f'DROP TRIGGER IF EXISTS "{tname}"')
                existing_trigs.discard(tname)
        for ddl in _fts_trigger_ddl(fts_tbl, base_tbl, cols):
            m_t = re.search(r'"(trg_[^"]+)"', ddl)
            tname = m_t.group(1) if m_t else ""
            if tname and tname not in existing_trigs:
                conn.execute(ddl)
                existing_trigs.add(tname)
                triggers_created.append(tname)

        if needs_recreate and rebuild_if_migrated:
            has_rows = conn.execute(f'SELECT 1 FROM "{base_tbl}" LIMIT 1').fetchone() is not None
            if has_rows:
                conn.execute(f'INSERT INTO "{fts_tbl}"("{fts_tbl}") VALUES(\'rebuild\')')
                rebuilt.append(fts_tbl)

    if migrated or triggers_created or rebuilt:
        conn.commit()
    return {"migrated": migrated, "triggers_created": triggers_created, "rebuilt": rebuilt}


def ensure_sefaria_indexes(conn: sqlite3.Connection) -> list[str]:
    """Idempotently create missing query indexes on `sefaria.sqlite`, skipping absent tables/columns.

    Commits `conn` if one or more new indexes are created, so callers should commit or
    avoid holding uncommitted write transactions when invoking this helper.
    """
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    existing_idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
    table_cols: dict[str, set[str]] = {}
    created: list[str] = []
    for idx_name, tbl_name, req_cols, ddl in _SEFARIA_INDEX_SPECS:
        if idx_name in existing_idx or tbl_name not in tables:
            continue
        cols = table_cols.get(tbl_name)
        if cols is None:
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl_name})").fetchall()}
            table_cols[tbl_name] = cols
        if not set(req_cols).issubset(cols):
            continue
        conn.execute(ddl)
        created.append(idx_name)
    if created:
        conn.commit()
    return created


def drop_redundant_sefaria_indexes(conn: sqlite3.Connection) -> list[str]:
    """Drop known 100%-redundant indexes (strict leading prefixes of existing composite PKs)."""
    existing_explicit = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall()
    }
    dropped: list[str] = []
    for idx_name in _REDUNDANT_SEFARIA_INDEXES:
        if idx_name not in existing_explicit:
            continue
        conn.execute(f'DROP INDEX IF EXISTS "{idx_name}"')
        dropped.append(idx_name)
    if dropped:
        conn.commit()
    return dropped


def optimize_sqlite(
    conn_or_path: sqlite3.Connection | str | os.PathLike[str],
    *,
    analysis_limit: int = 0,
    compact_fts: bool = False,
    optimize_fts: bool = False,
    fts_merge_pages: int | None = None,
    vacuum: bool = False,
) -> dict[str, Any]:
    """Run non-destructive SQLite index, ANALYZE, FTS5 compaction, and WAL maintenance.

    Does NOT bump `corpus_epoch` because corpus content and IDF statistics are unchanged.
    """
    t0 = time.perf_counter()

    def _run(conn: sqlite3.Connection) -> dict[str, Any]:
        indexes_created = ensure_sefaria_indexes(conn)
        indexes_dropped = drop_redundant_sefaria_indexes(conn)
        fts_compacted: dict[str, list[str]] = {"migrated": [], "triggers_created": [], "rebuilt": []}
        if compact_fts:
            fts_compacted = ensure_external_content_fts_schema(conn, rebuild_if_migrated=not vacuum)

        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        vacuumed = False
        fts_optimized: list[str] = []
        if vacuum:
            conn.commit()
            conn.execute("VACUUM")
            vacuumed = True
            # VACUUM can renumber implicit rowids on TEXT PRIMARY KEY tables, so rebuild any external-content FTS5.
            for tbl, base_tbl, _cols, _ddl in _EXTERNAL_FTS5_SPECS:
                if tbl in tables and base_tbl in tables and is_external_content_fts(conn, tbl):
                    if conn.execute(f'SELECT 1 FROM "{base_tbl}" LIMIT 1').fetchone() is not None:
                        conn.execute(f'INSERT INTO "{tbl}"("{tbl}") VALUES(\'rebuild\')')
                        conn.commit()
                        fts_compacted["rebuilt"].append(tbl)
                        fts_optimized.append(f"{tbl}:rebuild")

        for tbl in _FTS5_TABLES:
            if tbl not in tables:
                continue
            if optimize_fts:
                conn.execute(f"INSERT INTO {tbl}({tbl}) VALUES('optimize')")
                conn.commit()
                fts_optimized.append(f"{tbl}:optimize")
            elif fts_merge_pages is not None and int(fts_merge_pages) > 0:
                conn.execute(f"INSERT INTO {tbl}({tbl}, rank) VALUES('merge', ?)", (int(fts_merge_pages),))
                conn.commit()
                fts_optimized.append(f"{tbl}:merge({int(fts_merge_pages)})")

        lim = max(0, int(analysis_limit))
        try:
            conn.execute(f"PRAGMA analysis_limit = {lim}")
        except sqlite3.OperationalError:
            pass
        conn.execute("ANALYZE")
        conn.execute("PRAGMA optimize")
        conn.commit()
        analyzed = True

        wal_checkpoint: list[int] | None = None
        try:
            row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if row is not None:
                wal_checkpoint = [int(row[0]), int(row[1]), int(row[2])]
        except sqlite3.Error:
            wal_checkpoint = None

        return {
            "indexes_created": indexes_created,
            "indexes_dropped": indexes_dropped,
            "analyzed": analyzed,
            "fts_compacted": fts_compacted,
            "fts_optimized": fts_optimized,
            "wal_checkpoint": wal_checkpoint,
            "vacuumed": vacuumed,
            "elapsed_s": round(time.perf_counter() - t0, 3),
        }

    if isinstance(conn_or_path, sqlite3.Connection):
        return _run(conn_or_path)
    with open_sqlite(conn_or_path) as con:
        return _run(con)


def sqlite_health_report(conn_or_path: sqlite3.Connection | str | os.PathLike[str]) -> dict[str, Any]:
    """Inspect SQLite schema, index coverage, ANALYZE statistics, FTS5 segments, and PRAGMAs."""

    def _inspect(conn: sqlite3.Connection, db_file: Path | None) -> dict[str, Any]:
        if db_file is None:
            for _seq, name, fname in conn.execute("PRAGMA database_list").fetchall():
                if name == "main" and fname:
                    db_file = Path(fname)
                    break

        file_size_bytes = db_file.stat().st_size if db_file and db_file.exists() else 0
        wal_path = Path(f"{db_file}-wal") if db_file else None
        wal_size_bytes = wal_path.stat().st_size if wal_path and wal_path.exists() else 0

        def _pragma_scalar(name: str, default: Any = None) -> Any:
            row = conn.execute(f"PRAGMA {name}").fetchone()
            return row[0] if row else default

        page_size = int(_pragma_scalar("page_size", 0) or 0)
        page_count = int(_pragma_scalar("page_count", 0) or 0)
        freelist_count = int(_pragma_scalar("freelist_count", 0) or 0)
        freelist_pct = round((freelist_count * 100.0 / page_count), 3) if page_count > 0 else 0.0
        journal_mode = str(_pragma_scalar("journal_mode", "") or "")
        synchronous = int(_pragma_scalar("synchronous", -1))
        mmap_size = int(_pragma_scalar("mmap_size", 0) or 0)
        cache_size = int(_pragma_scalar("cache_size", 0) or 0)
        corpus_epoch = get_sqlite_corpus_epoch(conn)

        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        existing_idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        explicit_idx = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall()
        }

        has_stat1 = "sqlite_stat1" in tables
        stat1_entries = int(conn.execute("SELECT COUNT(*) FROM sqlite_stat1").fetchone()[0]) if has_stat1 else 0

        table_cols: dict[str, set[str]] = {}
        indexes_missing: list[str] = []
        for idx_name, tbl_name, req_cols, _ddl in _SEFARIA_INDEX_SPECS:
            if idx_name in existing_idx or tbl_name not in tables:
                continue
            cols = table_cols.get(tbl_name)
            if cols is None:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl_name})").fetchall()}
                table_cols[tbl_name] = cols
            if set(req_cols).issubset(cols):
                indexes_missing.append(idx_name)

        indexes_redundant = [idx_name for idx_name in _REDUNDANT_SEFARIA_INDEXES if idx_name in explicit_idx]

        fts_fragmentation: dict[str, dict[str, Any]] = {}
        legacy_content_fts: list[str] = []
        for tbl in _FTS5_TABLES:
            idx_tbl = f"{tbl}_idx"
            docsize_tbl = f"{tbl}_docsize"
            if tbl not in tables or idx_tbl not in tables:
                continue
            segs, idx_rows = conn.execute(f'SELECT COUNT(DISTINCT segid), COUNT(*) FROM "{idx_tbl}"').fetchone()
            docs = conn.execute(f'SELECT COUNT(*) FROM "{docsize_tbl}"').fetchone()[0] if docsize_tbl in tables else 0
            ext_content = is_external_content_fts(conn, tbl)
            if not ext_content or f"{tbl}_content" in tables:
                legacy_content_fts.append(tbl)
            fts_fragmentation[tbl] = {
                "segments": int(segs or 0),
                "idx_rows": int(idx_rows or 0),
                "docs": int(docs or 0),
                "external_content": ext_content,
            }

        recommendations: list[str] = []
        if indexes_missing:
            recommendations.append(f"Create {len(indexes_missing)} missing index(es): {', '.join(indexes_missing)}")
        if indexes_redundant:
            recommendations.append(f"Drop {len(indexes_redundant)} redundant index(es): {', '.join(indexes_redundant)}")
        if legacy_content_fts:
            recommendations.append(
                f"Convert FTS5 table(s) to external-content + VACUUM (--compact-fts --vacuum): {', '.join(legacy_content_fts)}"
            )
        if not has_stat1 or stat1_entries == 0:
            recommendations.append("Run bounded ANALYZE (sqlite_stat1 is missing or empty)")
        if freelist_pct >= 5.0:
            recommendations.append(f"Consider VACUUM (freelist is {freelist_pct:.1f}% of pages)")
        frag_fts = [f"{k} ({v['segments']} segments)" for k, v in fts_fragmentation.items() if v["segments"] > 2]
        if frag_fts:
            recommendations.append(f"Compact fragmented FTS5 index(es): {', '.join(frag_fts)}")

        return {
            "sqlite_version": sqlite3.sqlite_version,
            "file_size_bytes": file_size_bytes,
            "wal_size_bytes": wal_size_bytes,
            "page_size": page_size,
            "page_count": page_count,
            "freelist_count": freelist_count,
            "freelist_pct": freelist_pct,
            "journal_mode": journal_mode,
            "synchronous": synchronous,
            "mmap_size": mmap_size,
            "cache_size": cache_size,
            "corpus_epoch": corpus_epoch,
            "has_stat1": has_stat1,
            "stat1_entries": stat1_entries,
            "indexes_present_count": len(existing_idx),
            "indexes_missing": indexes_missing,
            "indexes_redundant": indexes_redundant,
            "fts_external_content": {k: v["external_content"] for k, v in fts_fragmentation.items()},
            "fts_fragmentation": fts_fragmentation,
            "recommendations": recommendations,
        }

    if isinstance(conn_or_path, sqlite3.Connection):
        return _inspect(conn_or_path, None)
    p = Path(conn_or_path)
    with open_sqlite(p, readonly=True) as con:
        return _inspect(con, p)


def get_sqlite_corpus_epoch(conn_or_path: sqlite3.Connection | str | os.PathLike[str]) -> int:
    """Read monotonic `corpus_epoch` integer from SQLite `corpus_meta` (returns 0 if unset)."""

    def _read(c: sqlite3.Connection) -> int:
        try:
            tbl = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='corpus_meta'").fetchone()
            if not tbl:
                return 0
            row = c.execute("SELECT value FROM corpus_meta WHERE key='corpus_epoch'").fetchone()
            return int(row[0]) if row and str(row[0]).isdigit() else 0
        except sqlite3.Error:
            return 0

    if isinstance(conn_or_path, sqlite3.Connection):
        return _read(conn_or_path)
    p = Path(conn_or_path)
    if not p.exists():
        return 0
    try:
        with open_sqlite(p, readonly=True) as con:
            return _read(con)
    except sqlite3.Error:
        return 0


_PROCESS_EPOCH_LOCK = threading.Lock()
_PROCESS_EPOCH_SEQ: int = 0


def get_process_corpus_epoch_seq() -> int:
    """Return in-process monotonic counter incremented whenever `bump_sqlite_corpus_epoch()` runs."""
    with _PROCESS_EPOCH_LOCK:
        return _PROCESS_EPOCH_SEQ


def _bump_sqlite_corpus_epoch_sql(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
    row = conn.execute(
        "INSERT INTO corpus_meta (key, value) VALUES ('corpus_epoch', '1') "
        "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT) "
        "RETURNING CAST(value AS INTEGER)"
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else 1


def bump_sqlite_corpus_epoch(conn: sqlite3.Connection) -> int:
    """Idempotently create `corpus_meta` and atomically increment monotonic `corpus_epoch` in SQLite."""
    global _PROCESS_EPOCH_SEQ
    new_epoch = _bump_sqlite_corpus_epoch_sql(conn)
    with _PROCESS_EPOCH_LOCK:
        _PROCESS_EPOCH_SEQ += 1
    return new_epoch


@contextmanager
def sqlite_corpus_write_tx(conn: sqlite3.Connection) -> Generator[sqlite3.Connection, None, None]:
    """Run SQLite corpus mutations in a transaction, bump `corpus_epoch` atomically, commit, and bump in-process epoch strictly post-commit."""
    global _PROCESS_EPOCH_SEQ
    try:
        yield conn
        _bump_sqlite_corpus_epoch_sql(conn)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    with _PROCESS_EPOCH_LOCK:
        _PROCESS_EPOCH_SEQ += 1


def ensure_utf8_stdio() -> None:
    """Reconfigure stdout/stderr TextIOWrapper streams to UTF-8 + line buffering (prevents silent piped stalls)."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.closed:
            enc = (stream.encoding or "").lower().replace("_", "-")
            if enc not in ("utf-8", "utf8"):
                stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
            elif not stream.line_buffering:
                stream.reconfigure(line_buffering=True)
