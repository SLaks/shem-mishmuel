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

from collections.abc import Collection
import atexit
import email.utils
import json
import os
import random
import threading
import time
import urllib.error
import urllib.parse
import logging
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

_httpx: Any = None
_HTTPX_IMPORT_ATTEMPTED: bool = False

from .io import fast_loads

_log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_HEADERS",
    "TRANSIENT_STATUSES",
    "HttpResult",
    "HostRateLimiter",
    "parse_retry_after",
    "http_request",
    "http_get_json",
    "http_post_json",
    "http_get_json_data",
    "http_post_json_data",
    "http_get_status_json",
    "http_post_status_json",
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
        validated_per_host: dict[str, tuple[float, int]] = {}
        for k, (r, b) in (per_host or {}).items():
            if float(r) <= 0:
                raise ValueError(f"per_host rate for {k!r} must be > 0, got {r}")
            validated_per_host[k.lower()] = (float(r), max(1, int(b)))
        self.per_host = validated_per_host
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
    return min(cap, base * (2**attempt)) + rng.uniform(0.0, base)


_HTTPX_CLIENT_LOCK = threading.Lock()
_HTTPX_CLIENT: Any = None


def _close_httpx_client() -> None:
    global _HTTPX_CLIENT
    with _HTTPX_CLIENT_LOCK:
        if _HTTPX_CLIENT is not None:
            try:
                _HTTPX_CLIENT.close()
            except (OSError, RuntimeError):
                pass
            _HTTPX_CLIENT = None


atexit.register(_close_httpx_client)


def _load_httpx() -> Any:
    global _httpx, _HTTPX_IMPORT_ATTEMPTED
    if not _HTTPX_IMPORT_ATTEMPTED:
        with _HTTPX_CLIENT_LOCK:
            if not _HTTPX_IMPORT_ATTEMPTED:
                try:
                    import httpx

                    _httpx = httpx
                except ImportError:  # pragma: no cover - stdlib fallback
                    _httpx = None
                _HTTPX_IMPORT_ATTEMPTED = True
    return _httpx


def _get_httpx_client() -> Any:
    global _HTTPX_CLIENT
    hx = _load_httpx()
    if hx is None:
        return None
    if _HTTPX_CLIENT is None:
        with _HTTPX_CLIENT_LOCK:
            if _HTTPX_CLIENT is None:
                _HTTPX_CLIENT = hx.Client(follow_redirects=True)
    return _HTTPX_CLIENT


_ORIG_URLOPEN = urllib.request.urlopen


def _decode_body(raw: bytes, parse: str) -> Any:
    if parse == "bytes":
        return raw
    if parse == "json" and not raw.startswith(b"\xef\xbb\xbf"):
        try:
            return fast_loads(raw)
        except UnicodeDecodeError:
            pass
    text = raw.decode("utf-8-sig", errors="replace")
    if parse == "text":
        return text
    return fast_loads(text)


_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})


def _classify_http_response(
    status: int,
    raw: bytes,
    retry_after_hdr: str | None,
    *,
    parse: str,
    allowed_set: frozenset[int],
    url: str,
) -> tuple[HttpResult | None, HttpResult | None, float | None]:
    """Return `(final_result, retryable_last, retry_after_s)` from an HTTP response."""
    if status == 204:
        return HttpResult(status, None if parse != "bytes" else b"", False, "", url), None, None
    if 200 <= status < 300 or status in allowed_set:
        try:
            return HttpResult(status, _decode_body(raw, parse), False, "", url), None, None
        except (ValueError, UnicodeDecodeError) as e:
            return None, HttpResult(status, None, True, f"invalid_json: {e}", url), None
    body: Any = None
    try:
        body = _decode_body(raw, parse) if raw else None
    except (ValueError, UnicodeDecodeError):
        body = None
    if status in TRANSIENT_STATUSES or 500 <= status < 600:
        return None, HttpResult(status, body, True, f"HTTP {status}", url), parse_retry_after(retry_after_hdr)
    return HttpResult(status, body, False, f"HTTP {status}", url), None, None


def http_request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    parse: str = "json",
    timeout: float = 20.0,
    max_retries: int = 3,
    allow_statuses: Collection[int] = (),
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    backoff_base: float = 0.5,
    max_backoff: float = 30.0,
    max_retry_after: float = 120.0,
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
    retry_non_idempotent: bool = False,
) -> HttpResult:
    """Perform an HTTP request with retry/backoff and classify the outcome. Never raises for
    HTTP/network failures; inspect `HttpResult.ok` / `.transient` / `.definitive_failure`.

    `parse`: "json" (default), "text", or "bytes".
    `opener(request, timeout=...)` overrides transport (defaults to pooled `httpx.Client`,
    falling back to `urllib.request.urlopen`).
    """
    if parse not in ("json", "text", "bytes"):
        raise ValueError(f"Unsupported parse mode: {parse!r}")
    allowed_set = frozenset(int(s) for s in allow_statuses)
    hdrs = {**DEFAULT_HEADERS, **(headers or {})}
    env_ua = os.environ.get("SM_HTTP_USER_AGENT", "").strip()
    if env_ua:
        hdrs["User-Agent"] = env_ua
    if parse != "json" and "Accept" not in (headers or {}):
        hdrs["Accept"] = "*/*"
    jitter_rng = rng or random.Random()
    can_retry = retry_non_idempotent or method.upper() in _IDEMPOTENT_METHODS
    if not can_retry and int(max_retries) > 0:
        _log.debug(
            "HTTP %s %s: max_retries=%d ignored (pass retry_non_idempotent=True for safe read-only POSTs)",
            method.upper(),
            url,
            int(max_retries),
        )
    attempts = (max(0, int(max_retries)) + 1) if can_retry else 1
    last = HttpResult(0, None, True, "no attempt made", url)
    client = _get_httpx_client() if (opener is None and urllib.request.urlopen is _ORIG_URLOPEN) else None
    do_open = opener or urllib.request.urlopen

    for attempt in range(attempts):
        if rate_limiter is not None:
            rate_limiter.acquire(url)
        retry_after: float | None = None
        try:
            if client is not None and _httpx is not None:
                resp_hx = client.request(method, url, content=data, headers=hdrs, timeout=timeout)
                status = int(resp_hx.status_code)
                raw = resp_hx.content
                retry_hdr = resp_hx.headers.get("Retry-After")
            else:
                req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
                with do_open(req, timeout=timeout) as resp:
                    status = int(getattr(resp, "status", None) or resp.getcode() or 200)
                    raw = resp.read()
                    resp_headers = getattr(resp, "headers", None)
                    retry_hdr = resp_headers.get("Retry-After") if resp_headers else None
            final_res, retry_res, retry_after = _classify_http_response(
                status, raw, retry_hdr, parse=parse, allowed_set=allowed_set, url=url
            )
            if final_res is not None:
                return final_res
            if retry_res is not None:
                last = retry_res
        except urllib.error.HTTPError as he:
            try:
                code = int(he.code)
                body: Any = None
                try:
                    raw_err = he.read()
                    body = _decode_body(raw_err, parse) if raw_err else None
                except (ValueError, UnicodeDecodeError, OSError):
                    body = None
                if code in allowed_set:
                    return HttpResult(code, body, False, "", url)
                if code in TRANSIENT_STATUSES or 500 <= code < 600:
                    retry_after = parse_retry_after(he.headers.get("Retry-After") if he.headers else None)
                    last = HttpResult(code, body, True, f"HTTP {code}", url)
                else:
                    return HttpResult(code, body, False, f"HTTP {code}", url)
            finally:
                try:
                    he.close()
                except OSError:
                    pass
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", e)
            last = HttpResult(0, None, True, f"{type(e).__name__}: {reason}", url)
        except Exception as e:
            if _httpx is not None and isinstance(e, _httpx.HTTPError):
                last = HttpResult(0, None, True, f"{type(e).__name__}: {e}", url)
            else:
                raise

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


def http_get_json_data(
    url: str,
    retries: int = 3,
    timeout: float = 25.0,
    *,
    headers: dict[str, str] | None = None,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
) -> Any:
    """GET `url`, raising `RuntimeError` on failure and returning parsed JSON directly."""
    res = http_get_json(
        url,
        headers=headers,
        max_retries=retries,
        timeout=float(timeout),
        rate_limiter=rate_limiter,
        opener=opener,
    )
    if not res.ok:
        raise RuntimeError(f"Failed GET {url}: status={res.status} err={res.error}")
    return res.data


def http_post_json_data(
    url: str,
    payload: Any,
    timeout: float = 25.0,
    *,
    retries: int = 2,
    headers: dict[str, str] | None = None,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    retry_non_idempotent: bool = False,
) -> Any:
    """POST `payload` as JSON to a read-only/idempotent RPC endpoint, raising `RuntimeError` on failure."""
    res = http_post_json(
        url,
        payload,
        headers=headers,
        max_retries=retries,
        timeout=float(timeout),
        rate_limiter=rate_limiter,
        opener=opener,
        retry_non_idempotent=retry_non_idempotent,
    )
    if not res.ok:
        raise RuntimeError(f"Failed POST {url}: status={res.status} err={res.error}")
    return res.data


def http_get_status_json(
    url: str,
    retries: int = 3,
    timeout: float = 30.0,
    *,
    headers: dict[str, str] | None = None,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    not_found_statuses: Collection[int] = (400, 404, 410),
    sefaria_error_as_404: bool = True,
) -> tuple[int, Any]:
    """GET `url` and return `(status, data)`, returning `(status, {'error': ...})` for 4xx/handled statuses."""
    res = http_get_json(
        url,
        headers=headers,
        timeout=float(timeout),
        max_retries=max(0, retries),
        rate_limiter=rate_limiter,
        opener=opener,
    )
    if not res.ok:
        if not not_found_statuses or res.status in not_found_statuses:
            err_body = res.data if isinstance(res.data, dict) else {"error": res.error or f"HTTP {res.status}"}
            return res.status, err_body
        raise RuntimeError(f"HTTP GET failed after {max(0, retries) + 1} attempt(s) for {url}: {res.error}")
    data = res.data
    if sefaria_error_as_404 and isinstance(data, dict) and data.get("error"):
        return 404, data
    return (res.status or 200), data


def http_post_status_json(
    url: str,
    payload: Any,
    timeout: float = 22.0,
    *,
    headers: dict[str, str] | None = None,
    rate_limiter: HostRateLimiter | None = None,
    opener: Callable[..., Any] | None = None,
    max_retries: int = 3,
    retry_non_idempotent: bool = False,
) -> tuple[int, Any]:
    """POST `payload` as JSON to an idempotent RPC endpoint and return `(status, data)`."""
    res = http_post_json(
        url,
        payload,
        headers=headers,
        timeout=float(timeout),
        max_retries=max_retries,
        rate_limiter=rate_limiter,
        opener=opener,
        retry_non_idempotent=retry_non_idempotent,
    )
    if res.ok:
        return int(res.status), res.data
    return (0 if res.transient else (int(res.status) or 0)), None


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
