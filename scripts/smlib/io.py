"""Atomic file writes (temp file + `os.replace`) with Windows lock retry.

On Windows, antivirus scanners, the Search Indexer, or dev-server file watchers can briefly
hold a handle on the destination file, making `os.replace` fail with `PermissionError`
(WinError 5 / 32). These helpers retry a few times with a short delay before giving up.
A reader never observes a half-written file: either the old or the new content is visible.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
import hashlib
import json
import os
import sqlite3
import tempfile
import time
import re
from pathlib import Path
from typing import Any

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - stdlib fallback
    _orjson = None  # type: ignore[assignment]

__all__ = [
    "atomic_replace_file",
    "atomic_write_text",
    "atomic_write_json",
    "fast_loads",
    "file_lock",
    "safe_slug",
    "hashed_slug",
    "open_sqlite",
    "ensure_sefaria_indexes",
    "get_sqlite_corpus_epoch",
    "bump_sqlite_corpus_epoch",
]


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
    """Cross-platform advisory lockfile using exclusive `O_CREAT | O_EXCL` creation."""
    target = Path(path)
    lock_p = target.parent / f".{target.name}.lock"
    lock_p.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(0.5, float(timeout_s))
    acquired = False
    try:
        while True:
            try:
                fd = os.open(str(lock_p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, f"{os.getpid()}\n".encode("ascii"))
                finally:
                    os.close(fd)
                acquired = True
                break
            except FileExistsError:
                try:
                    age = time.time() - lock_p.stat().st_mtime
                    if age > stale_after_s:
                        lock_p.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for lock {lock_p}") from None
                time.sleep(0.05)
        yield
    finally:
        if acquired:
            try:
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
    pre_serialized: str | None = None,
) -> Path:
    """Serialize `obj` as JSON (UTF-8) and write it atomically. Serialization happens before
    any file is touched, so a non-serializable object never truncates the destination."""
    if pre_serialized is not None:
        text = pre_serialized
    else:
        if _orjson is not None and indent is None and not ensure_ascii:
            opt = _orjson.OPT_SORT_KEYS if sort_keys else 0
            text = _orjson.dumps(obj, option=opt).decode("utf-8")
        else:
            text = json.dumps(obj, ensure_ascii=ensure_ascii, indent=indent, sort_keys=sort_keys)
        if trailing_newline:
            text += "\n"
    return atomic_write_text(path, text, retries=retries, retry_delay=retry_delay)


def fast_loads(raw: str | bytes) -> Any:
    """Parse JSON via `orjson` when available, falling back cleanly to stdlib `json.loads`."""
    if _orjson is not None:
        return _orjson.loads(raw)
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    return json.loads(raw)


@contextmanager
def open_sqlite(
    path: str | os.PathLike[str],
    *,
    timeout: float = 30.0,
    busy_timeout_ms: int = 5000,
    readonly: bool = False,
    cache_kb: int = 65536,
) -> Generator[sqlite3.Connection, None, None]:
    """Open a SQLite connection and guarantee `.close()` on exit (unlike `with sqlite3.connect`)."""
    p = Path(path)
    if readonly and str(path) != ":memory:":
        uri = f"{p.resolve().as_uri()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=timeout)
    else:
        con = sqlite3.connect(str(path), timeout=timeout)
    try:
        if busy_timeout_ms > 0:
            con.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        if cache_kb > 0 and str(path) != ":memory:":
            con.execute(f"PRAGMA cache_size = -{int(cache_kb)}")
            con.execute("PRAGMA temp_store = MEMORY")
        yield con
    finally:
        con.close()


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
        "idx_ext_segments_wc",
        "external_segments",
        ("word_count",),
        "CREATE INDEX IF NOT EXISTS idx_ext_segments_wc ON external_segments(word_count)",
    ),
    (
        "idx_emb_ref_key",
        "passage_embeddings",
        ("ref_key",),
        "CREATE INDEX IF NOT EXISTS idx_emb_ref_key ON passage_embeddings(ref_key)",
    ),
)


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
    with open_sqlite(p, readonly=True) as con:
        return _read(con)


def bump_sqlite_corpus_epoch(conn: sqlite3.Connection) -> int:
    """Idempotently create `corpus_meta` and increment monotonic `corpus_epoch` in SQLite."""
    conn.execute("CREATE TABLE IF NOT EXISTS corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
    cur_epoch = get_sqlite_corpus_epoch(conn)
    new_epoch = cur_epoch + 1
    conn.execute(
        "INSERT OR REPLACE INTO corpus_meta (key, value) VALUES ('corpus_epoch', ?)",
        (str(new_epoch),),
    )
    return new_epoch
