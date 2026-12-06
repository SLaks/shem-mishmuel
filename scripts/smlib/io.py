"""Atomic file writes (temp file + `os.replace`) with Windows lock retry.

On Windows, antivirus scanners, the Search Indexer, or dev-server file watchers can briefly
hold a handle on the destination file, making `os.replace` fail with `PermissionError`
(WinError 5 / 32). These helpers retry a few times with a short delay before giving up.
A reader never observes a half-written file: either the old or the new content is visible.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

__all__ = ["atomic_replace_file", "atomic_write_text", "atomic_write_json"]


def atomic_replace_file(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    *,
    retries: int = 3,
    retry_delay: float = 0.05,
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
    retries: int = 3,
    retry_delay: float = 0.05,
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
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        atomic_replace_file(tmp_name, dst, retries=retries, retry_delay=retry_delay)
    except BaseException:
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
) -> Path:
    """Serialize `obj` as JSON (UTF-8) and write it atomically. Serialization happens before
    any file is touched, so a non-serializable object never truncates the destination."""
    text = json.dumps(obj, ensure_ascii=ensure_ascii, indent=indent, sort_keys=sort_keys)
    if trailing_newline:
        text += "\n"
    return atomic_write_text(path, text)
