"""Shared, stdlib-only primitives for the Shem MiShmuel pipeline scripts.

Modules:
- `smlib.hebrew_text`   Hebrew diacritic / punctuation normalization (single source of truth).
- `smlib.io`            Atomic text/JSON writes with Windows `PermissionError` retry.
- `smlib.logging_utils` Module loggers, `pipeline_issues.jsonl` recording, skip counters.
- `smlib.net`           Resilient HTTP JSON client (backoff, jitter, Retry-After, per-host limiter).
- `smlib.sefaria_client` Sefaria v1 texts client with cache envelopes and title-mismatch guard.

Import as `from smlib import hebrew_text` after putting `scripts/` on `sys.path`.
"""

from __future__ import annotations

__all__ = ["hebrew_text", "io", "logging_utils", "net", "sefaria_client"]
