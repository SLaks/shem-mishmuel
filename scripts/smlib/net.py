"""Resilient, stdlib-only HTTP client for the pipeline's network fetchers.

* One result type, `HttpResult(status, data, transient, error, url)`, for every call: callers
  can tell "definitively not found" (4xx, `transient=False`) from "try again later"
  (network error, timeout, 408/425/429/5xx, truncated JSON: `transient=True`). Only definitive
  results may ever be negative-cached.
* Exponential backoff with jitter, honoring `Retry-After` (seconds or HTTP-date, capped).
* `HostRateLimiter`: thread-safe per-host token bucket shared across worker threads.
* `opener` / `sleep` injection for deterministic unit tests (no real network needed).

`max_retries` is the number of retries AFTER the first attempt (total attempts = 1 + max_retries).
"""

from __future__ import annotations

import email.utils
import json
import random
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

__all__ = [
    "DEFAULT_HEADERS",
    "TRANSIENT_STATUSES",
    "HttpResult",
    "HostRateLimiter",
    "parse_retry_after",
    "http_request",
    "http_get_json",
    "http_post_json",
    "http_get_bytes",
]

DEFAULT_HEADERS = {
    "User-Agent": "ShemMiShmuel-Pipeline/1.0 (research; stdlib urllib)",
    "Accept": "application/json",
}
TRANSIENT_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})


@dataclass
class HttpResult:
    status: int
    data: Any
    transient: bool
    error: str = ""
    url: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300 and not self.error

    @property
    def definitive_failure(self) -> bool:
        """True for a non-retryable client error (e.g. 400/404/410) that may be negative-cached."""
        return (not self.transient) and 400 <= self.status < 500


class HostRateLimiter:
    """Per-host token bucket. `acquire(url_or_host)` blocks until a request slot is available.

    Thread-safe: a token is reserved under the lock (the bucket may go negative), and the
    caller sleeps outside the lock, so concurrent threads are spaced out fairly.
    """

    def __init__(
        self,
        rate_per_sec: float = 2.0,
        burst: int = 4,
        *,
        per_host: dict[str, tuple[float, int]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_sec <= 0:
            raise ValueError("rate_per_sec must be > 0")
        self.rate = float(rate_per_sec)
        self.burst = max(1, int(burst))
        self.per_host = {k.lower(): (float(r), max(1, int(b))) for k, (r, b) in (per_host or {}).items()}
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._buckets: dict[str, list[float]] = {}  # host -> [tokens, last_ts]

    @staticmethod
    def host_of(url_or_host: str) -> str:
        s = (url_or_host or "").strip()
        if "://" in s:
            s = urllib.parse.urlsplit(s).netloc
        return s.split("@")[-1].split(":")[0].lower()

    def _params(self, host: str) -> tuple[float, int]:
        return self.per_host.get(host, (self.rate, self.burst))

    def reserve(self, url_or_host: str) -> float:
        """Reserve one token and return how long the caller must wait (seconds) before sending."""
        host = self.host_of(url_or_host)
        rate, burst = self._params(host)
        with self._lock:
            now = self._clock()
            bucket = self._buckets.get(host)
            if bucket is None:
                bucket = [float(burst), now]
                self._buckets[host] = bucket
            tokens, last = bucket
            tokens = min(float(burst), tokens + (now - last) * rate)
            wait = 0.0 if tokens >= 1.0 else (1.0 - tokens) / rate
            bucket[0] = tokens - 1.0
            bucket[1] = now
        return wait

    def acquire(self, url_or_host: str) -> float:
        wait = self.reserve(url_or_host)
        if wait > 0:
            self._sleep(wait)
        return wait


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Parse a `Retry-After` header (delta-seconds or HTTP-date) into seconds (>= 0), else None."""
    if value is None:
        return None
    v = str(value).strip()
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(v)
    except (TypeError, ValueError, IndexError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    ref = now or datetime.now(timezone.utc)
    return max(0.0, (dt - ref).total_seconds())


def _backoff_delay(attempt: int, base: float, cap: float, rng: random.Random) -> float:
    return min(cap, base * (2 ** attempt)) + rng.uniform(0.0, base)


def _decode_body(raw: bytes, parse: str) -> Any:
    if parse == "bytes":
        return raw
    text = raw.decode("utf-8-sig", errors="replace")
    if parse == "text":
        return text
    return json.loads(text)


def http_request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    parse: str = "json",
    timeout: float = 20.0,
    max_retries: int = 3,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    backoff_base: float = 0.5,
    max_backoff: float = 30.0,
    max_retry_after: float = 120.0,
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
) -> HttpResult:
    """Perform an HTTP request with retry/backoff and classify the outcome. Never raises for
    HTTP/network failures; inspect `HttpResult.ok` / `.transient` / `.definitive_failure`.

    `parse`: "json" (default), "text", or "bytes".
    `opener(request, timeout=...)` defaults to `urllib.request.urlopen`.
    """
    if parse not in ("json", "text", "bytes"):
        raise ValueError(f"Unsupported parse mode: {parse!r}")
    do_open = opener or urllib.request.urlopen
    hdrs = {**DEFAULT_HEADERS, **(headers or {})}
    if parse != "json" and "Accept" not in (headers or {}):
        hdrs["Accept"] = "*/*"
    jitter_rng = rng or random.Random()
    attempts = max(0, int(max_retries)) + 1
    last = HttpResult(0, None, True, "no attempt made", url)

    for attempt in range(attempts):
        if rate_limiter is not None:
            rate_limiter.acquire(url)
        retry_after: float | None = None
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            with do_open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", None) or resp.getcode() or 200)
                raw = resp.read()
            try:
                return HttpResult(status, _decode_body(raw, parse), False, "", url)
            except (ValueError, UnicodeDecodeError) as e:
                # Truncated / HTML error page instead of JSON: retry, never cache.
                last = HttpResult(status, None, True, f"invalid_json: {e}", url)
        except urllib.error.HTTPError as he:
            code = int(he.code)
            body: Any = None
            try:
                raw_err = he.read()
                body = _decode_body(raw_err, parse) if raw_err else None
            except Exception:  # noqa: BLE001 - error bodies are best-effort
                body = None
            if code in TRANSIENT_STATUSES:
                retry_after = parse_retry_after(he.headers.get("Retry-After") if he.headers else None)
                last = HttpResult(code, body, True, f"HTTP {code}", url)
            else:
                return HttpResult(code, body, False, f"HTTP {code}", url)
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", e)
            last = HttpResult(0, None, True, f"{type(e).__name__}: {reason}", url)

        if attempt + 1 < attempts:
            if retry_after is not None:
                delay = min(max_retry_after, retry_after)
            else:
                delay = _backoff_delay(attempt, backoff_base, max_backoff, jitter_rng)
            sleep(delay)
    return last


def http_get_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    max_retries: int = 3,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    **kwargs: Any,
) -> HttpResult:
    """GET `url` and parse JSON. See `http_request` for retry/classification semantics."""
    return http_request(
        url,
        headers=headers,
        timeout=timeout,
        max_retries=max_retries,
        rate_limiter=rate_limiter,
        opener=opener,
        **kwargs,
    )


def http_post_json(
    url: str,
    payload: Any,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 25.0,
    max_retries: int = 3,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    **kwargs: Any,
) -> HttpResult:
    """POST `payload` as UTF-8 JSON and parse a JSON response."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    return http_request(
        url,
        method="POST",
        data=body,
        headers=hdrs,
        timeout=timeout,
        max_retries=max_retries,
        rate_limiter=rate_limiter,
        opener=opener,
        **kwargs,
    )


def http_get_bytes(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 35.0,
    max_retries: int = 3,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    **kwargs: Any,
) -> HttpResult:
    """GET raw bytes (e.g. ZIP archives); `data` is `bytes` on success."""
    return http_request(
        url,
        headers=headers,
        parse="bytes",
        timeout=timeout,
        max_retries=max_retries,
        rate_limiter=rate_limiter,
        opener=opener,
        **kwargs,
    )
