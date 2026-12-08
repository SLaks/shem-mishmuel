"""Atomic file writes (temp file + `os.replace`) with Windows lock retry.

On Windows, antivirus scanners, the Search Indexer, or dev-server file watchers can briefly
hold a handle on the destination file, making `os.replace` fail with `PermissionError`
(WinError 5 / 32). These helpers retry a few times with a short delay before giving up.
A reader never observes a half-written file: either the old or the new content is visible.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
import json
import os
import sqlite3
import tempfile
import time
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
    "open_sqlite",
]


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
        yield con
    finally:
        con.close()
