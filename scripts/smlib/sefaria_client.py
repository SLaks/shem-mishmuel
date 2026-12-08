"""Sefaria v1 `/api/texts/` client with cache envelopes and a built-in wrong-work guard.

Why v1: downstream code (`source_license_resolver`, `hebrew_ref_resolver`, offline
`local_db/sefaria_raw` scanners) consumes the v1 JSON shape (`he`, `heRef`, `license`,
`heVersionTitle`, `indexTitle`). Callers should consume `TextPayload` instead of raw JSON so a
future v3 migration is a one-file adapter change.

Cache envelope written by this client (JSON, one file per ref):

    {"schema_version": 1, "status": 200, "fetched_at": "...Z", "complete": true,
     "requested_ref": "...", "reason": "", "data": {<raw v1 dict>}}

Rules:
* Positive entries: `status == 200 and complete is True and data` -> served from cache.
* Negative entries (definitive only): HTTP 4xx, Sefaria `{"error": ...}` replies, empty Hebrew,
  or a title mismatch -> `get_text` returns None without network (optional TTL).
* Never cached: transient failures (network, timeout, 408/429/5xx, invalid JSON).
* Legacy files are read transparently: raw v1 dicts, and `{"requested_ref", "http_status",
  "data"}` wrappers. Legacy `{"error": ...}` markers are treated as a cache MISS (they may
  have been written after transient failures) and get refetched when online.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from smlib.hebrew_text import clean_html
from smlib.io import atomic_write_json
from smlib.net import HostRateLimiter, HttpResult, http_get_json

__all__ = [
    "SEFARIA_API",
    "CACHE_SCHEMA_VERSION",
    "TextPayload",
    "TextResult",
    "encode_sefaria_ref",
    "sefaria_web_url",
    "norm_book_family",
    "verify_title_match",
    "join_jagged_text",
    "default_cache_name",
    "SefariaClient",
]

SEFARIA_API = "https://www.sefaria.org/api"
CACHE_SCHEMA_VERSION = 1
_REF_SAFE_CHARS = "_.,:-()"


@dataclass
class TextPayload:
    he: Any
    he_ref: str
    license: str
    version_title: str
    requested_ref: str
    raw: dict[str, Any] = field(repr=False, default_factory=dict)
    ref: str = ""
    index_title: str = ""

    @property
    def he_text(self) -> str:
        """Flattened Hebrew text (jagged arrays joined with spaces)."""
        return join_jagged_text(self.he)

    @classmethod
    def from_v1(cls, requested_ref: str, data: dict[str, Any]) -> TextPayload:
        return cls(
            he=data.get("he"),
            he_ref=clean_html(data.get("heRef") or ""),
            license=str(data.get("license") or data.get("heLicense") or ""),
            version_title=str(data.get("heVersionTitle") or data.get("versionTitle") or ""),
            requested_ref=requested_ref,
            raw=data,
            ref=str(data.get("ref") or ""),
            index_title=str(data.get("indexTitle") or data.get("book") or ""),
        )


@dataclass
class TextResult:
    payload: TextPayload | None
    status: int
    from_cache: bool
    reason: str = ""
    transient: bool = False


def encode_sefaria_ref(ref: str) -> str:
    """Canonical URL path encoding of a Sefaria ref: spaces -> `_`, everything else percent-
    encoded except `_ . , : - ( )`. E.g. "Sha'ar HaPesukim, Vayeshev 1" -> "Sha%27ar_HaPesukim,_Vayeshev_1"."""
    return urllib.parse.quote((ref or "").strip().replace(" ", "_"), safe=_REF_SAFE_CHARS)


def sefaria_web_url(ref: str) -> str:
    """Human-facing sefaria.org URL (matches the corpus `sefaria_url` convention: `:` -> `.`)."""
    r = (ref or "").strip().replace(" ", "_").replace(":", ".")
    return f"https://www.sefaria.org/{r}"


_FAMILY_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("'", ""),
    ("\u2019", ""),
    ("bereishit", "bereshit"),
    ("chayyim", "chaim"),
    ("chayim", "chaim"),
    ("derekh", "derech"),
    ("eikhah", "eichah"),
    ("passover", "pesach"),
    ("derishah", "drisha"),
    ("derisha", "drisha"),
    ("milchamot", "milchemet"),
    ("penei", "pnei"),
    ("chokhmah", "chochmah"),
    ("chanukah", "chanuka"),
    ("lecha", "lekha"),
    ("arukh", "aruch"),
    ("derabbi", "drabbi"),
    ("derav", "drav"),
    ("halakhot", "halachot"),
    ("aggadot", "agadot"),
    ("chiddushei", "chidushei"),
    ("tehillim", "psalms"),
    ("kohelet", "ecclesiastes"),
    ("mishlei", "proverbs"),
    ("shir hashirim", "song of songs"),
    ("berachot", "berakhot"),
    ("maggid", "magid"),
    ("nasso", "naso"),
    ("shlach", "shelach"),
    ("teitzei", "tetzei"),
)
_FAMILY_PREFIXES = ("the ", "tractate ", "masekhet ", "sefer ")

_TANACH_FAMILY_ALIASES: dict[str, str] = {
    "bereshit": "genesis",
    "shemot": "exodus",
    "vayikra": "leviticus",
    "bamidbar": "numbers",
    "devarim": "deuteronomy",
    "yehoshua": "joshua",
    "shoftim": "judges",
    "shmuel": "samuel",
    "melachim": "kings",
    "yeshayahu": "isaiah",
    "yirmiyahu": "jeremiah",
    "yechezkel": "ezekiel",
    "iyov": "job",
    "rut": "ruth",
    "ester": "esther",
}
_SA_SECTIONS = frozenset({"orach chaim", "yoreh deah", "even haezer", "choshen mishpat"})
_LITURGY_SUBPIECES = (
    "maoz tzur",
    "al hanissim",
    "lekha dodi",
    "tachanun",
    "vehu rachum",
    "mah yedidut",
    "al hamichyah",
    "zemirot",
    "modim",
    "thanksgiving",
    "piyyut",
)


def _canon_tanach_family(fam: str) -> str:
    if not fam or "rabbah" in fam or "tanchuma" in fam:
        return fam
    return _TANACH_FAMILY_ALIASES.get(fam, fam)


def norm_book_family(text: str) -> str:
    """Normalize an English Sefaria title/ref to a comparable "book family" key (no locator)."""
    t = (text or "").strip().lower()
    t = t.split(",", 1)[0]
    t = re.sub(r"[\s.]+\d+[ab]?(?:[:.]\d+[ab]?)*(?:\s*[-\u2013]\s*\S+)?$", "", t).strip()
    for a, b in _FAMILY_REPLACEMENTS:
        t = t.replace(a, b)
    for pref in _FAMILY_PREFIXES:
        if t.startswith(pref):
            t = t[len(pref) :].strip()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", "", t)).strip()


def _light_norm(text: str) -> str:
    """Spelling-normalized, punctuation-free lowercase text (no comma split, no locator strip)."""
    t = (text or "").lower()
    for a, b in _FAMILY_REPLACEMENTS:
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", t)).strip()


def _family_compatible(a: str, b: str) -> bool:
    if not a or not b:
        return True
    if a == b or a in b or b in a:
        return True
    aw = {w for w in a.split() if len(w) >= 3}
    bw = {w for w in b.split() if len(w) >= 3}
    return bool(aw and bw and len(aw & bw) >= min(len(aw), len(bw)))


def verify_title_match(requested_ref: str, returned_ref: str, returned_title: str = "") -> bool:
    """Return False when Sefaria silently resolved `requested_ref` to a different work.

    Known fallbacks this guards against:
    * "Zohar 2:85a" -> Tikkunei Zohar / Zohar Chadash.
    * "Chiddushei Agadot on Shabbat 23b" -> base tractate / Mishnah "Shabbat" (commentator lost).
    * "Rashi on X" -> "Ramban on X" (commentator swapped) or same commentator on another base.
    Unknown/blank returned titles are accepted (cannot prove a mismatch).
    """
    req = (requested_ref or "").strip()
    got_candidates = [s.strip() for s in (returned_title, returned_ref) if s and s.strip()]
    if not req or not got_candidates:
        return True
    req_l = req.lower()
    got_l = " | ".join(got_candidates).lower()
    primary = got_candidates[0].lower()

    is_zohar_req = req_l.startswith(("zohar ", "zohar.", "zohar,")) and not req_l.startswith("zohar chadash")
    req_has_intro = ("intro" in req_l) or ("hakdam" in req_l)
    if is_zohar_req:
        if any(g.lower().startswith(("tikkunei zohar", "zohar chadash")) for g in got_candidates):
            return False
        if not req_has_intro:
            if any("intro" in g.lower() or "hakdam" in g.lower() for g in got_candidates):
                return False
            ret_ref_l = (returned_ref or "").strip().lower()
            if ret_ref_l == "zohar" and re.match(r"^zohar[\s.,]+[123][:\.]\d+[ab]?", req_l):
                return False
    if req_l.startswith("tikkunei zohar") and "tikkunei zohar" not in got_l:
        return False

    if " on " in req_l:
        req_comm, req_base = req_l.split(" on ", 1)
        comm_key = _light_norm(req_comm)
        got_norm = _light_norm(got_l)
        if comm_key and comm_key not in got_norm:
            # Commentary requested but the commentator is absent from the response.
            return False
        ret_with_on = next((g.lower() for g in got_candidates if " on " in g.lower()), "")
        if ret_with_on:
            ret_comm, ret_base = ret_with_on.split(" on ", 1)
            if not _family_compatible(norm_book_family(req_comm), norm_book_family(ret_comm)):
                return False
            if not _family_compatible(
                _canon_tanach_family(norm_book_family(req_base)),
                _canon_tanach_family(norm_book_family(ret_base)),
            ):
                return False
        return True

    req_norm = _light_norm(req_l)
    got_norm = _light_norm(got_l)
    req_fam = norm_book_family(req)
    prim_fam = norm_book_family(primary)

    # Liturgy containment: allow subpieces inside Siddur/Machzor/Kabbalat Shabbat,
    # never allow Siddur/liturgy requests to silently resolve to Talmud/Mishnah tractates.
    is_liturgy_req = any(
        k in req_norm for k in ("siddur", "machzor", "kabbalat shabbat", "haggadah", *_LITURGY_SUBPIECES)
    )
    if is_liturgy_req:
        if prim_fam in {"shabbat", "berakhot", "pesachim", "taanit", "rosh hashana"} and not any(
            k in got_norm for k in ("siddur", "machzor", "kabbalat shabbat", "haggadah")
        ):
            return False
        req_pieces = [p for p in _LITURGY_SUBPIECES if p in req_norm]
        if req_pieces and any(k in got_norm for k in ("siddur", "machzor", "kabbalat shabbat")):
            for p in req_pieces:
                if p == "modim" and ("modim" in got_norm or "thanksgiving" in got_norm):
                    return True
                if p == "thanksgiving" and ("thanksgiving" in got_norm or "modim" in got_norm):
                    return True
                if p in got_norm:
                    return True
            return False
        if "siddur" in req_norm and "kabbalat shabbat" in req_norm and "kabbalat shabbat" in got_norm:
            return True
        if "siddur" in req_norm and "siddur" in got_norm:
            return True

    # Shulchan Arukh bare section ref (e.g. "Yoreh De'ah 265" -> "Shulchan Arukh, Yoreh De'ah 265")
    if req_fam in _SA_SECTIONS and ("shulchan aruch" in got_norm or req_fam in got_norm):
        return req_fam in got_norm

    if not _family_compatible(_canon_tanach_family(req_fam), _canon_tanach_family(prim_fam)):
        return False

    # Guard against distinct named section fallback after first comma (e.g., Chanukah -> Tzitzit,
    # Shemot -> Bereshit) while permitting Siddur/Mishneh Torah/Duties/Sefer Mitzvot aliases.
    exempt_comma = any(
        k in req_fam for k in ("siddur", "machzor", "haggadah", "mishneh torah", "duties of the heart", "sefer mitzvot")
    )
    if "," in req and returned_ref and "," in returned_ref and not exempt_comma:
        req_sub = _light_norm(req.split(",", 1)[1])
        ret_sub = _light_norm(returned_ref.split(",", 1)[1])
        req_toks = [w for w in req_sub.split() if len(w) >= 4 and not w.isdigit()]
        ret_toks = [w for w in ret_sub.split() if len(w) >= 4 and not w.isdigit()]
        if req_toks and ret_toks:
            shared = any(rt.startswith(wt[:4]) or wt.startswith(rt[:4]) for wt in req_toks for rt in ret_toks)
            if not shared:
                return False

    return True


def join_jagged_text(value: Any) -> str:
    """Flatten a Sefaria `he` value (str or arbitrarily nested lists) into one string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        parts = [join_jagged_text(v) for v in value]
        return " ".join(p for p in parts if p)
    return str(value).strip()


def default_cache_name(ref: str) -> str:
    """Filesystem-safe, collision-resistant cache filename stem for a ref."""
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", (ref or "").strip()).strip("_")[:90] or "ref"
    digest = hashlib.sha1((ref or "").encode("utf-8")).hexdigest()[:10]
    return f"{slug}_{digest}"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(s: Any) -> datetime | None:
    if not isinstance(s, str) or not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class SefariaClient:
    """Cached Sefaria v1 texts client. Thread-safe as long as the injected rate limiter is."""

    def __init__(
        self,
        cache_dir: str | Path | None,
        *,
        base_url: str = SEFARIA_API,
        rate_limiter: HostRateLimiter | None = None,
        http_get: Callable[[str], HttpResult] | None = None,
        offline: bool = False,
        timeout: float = 25.0,
        max_retries: int = 3,
        negative_ttl_days: float | None = None,
        cache_name: Callable[[str], str] = default_cache_name,
        verify_titles: bool = True,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.base_url = base_url.rstrip("/")
        self.rate_limiter = rate_limiter if rate_limiter is not None else HostRateLimiter(rate_per_sec=3.0, burst=6)
        self._http_get = http_get
        self.offline = offline
        self.timeout = timeout
        self.max_retries = max_retries
        self.negative_ttl_days = negative_ttl_days
        self.cache_name = cache_name
        self.verify_titles = verify_titles
        self._now = now

    # ---------------- URLs & cache paths ----------------
    def text_url(self, ref: str) -> str:
        return f"{self.base_url}/texts/{encode_sefaria_ref(ref)}?commentary=0&context=0&pad=0"

    def cache_path(self, ref: str) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / f"{self.cache_name(ref)}.json"

    # ---------------- envelope helpers ----------------
    def make_envelope(self, ref: str, status: int, data: Any, *, complete: bool, reason: str = "") -> dict[str, Any]:
        return {
            "schema_version": CACHE_SCHEMA_VERSION,
            "status": int(status),
            "fetched_at": self._now().isoformat(timespec="seconds").replace("+00:00", "Z"),
            "complete": bool(complete),
            "requested_ref": ref,
            "reason": reason,
            "data": data,
        }

    @staticmethod
    def unwrap_cached(obj: Any) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
        """Classify a cached JSON object.

        Returns `(kind, data, envelope)` where kind is one of:
        "positive", "negative", "miss" (unusable / legacy error marker / partial).
        """
        if not isinstance(obj, dict):
            return "miss", None, None
        if "schema_version" in obj and "data" in obj and "status" in obj:
            data = obj.get("data")
            status = int(obj.get("status") or 0)
            if status == 200 and obj.get("complete") is True and isinstance(data, dict) and data:
                return "positive", data, obj
            if obj.get("complete") is False and (400 <= status < 500 or obj.get("reason")):
                return "negative", None, obj
            return "miss", None, obj
        # Legacy `{"requested_ref", "http_status", "data"}` wrapper (expand_parallel_corpus).
        if "data" in obj and isinstance(obj.get("data"), dict) and "he" not in obj:
            inner = obj["data"]
            if int(obj.get("http_status") or 200) == 200 and inner and not inner.get("error"):
                return "positive", inner, None
            return "miss", None, None
        # Legacy raw v1 dict.
        if obj.get("error") or not obj:
            return "miss", None, None
        return "positive", obj, None

    def _negative_expired(self, env: dict[str, Any]) -> bool:
        if self.negative_ttl_days is None:
            return False
        ts = _parse_ts(env.get("fetched_at"))
        if ts is None:
            return True
        return self._now() - ts > timedelta(days=self.negative_ttl_days)

    def _read_cache(self, ref: str) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
        path = self.cache_path(ref)
        if path is None or not path.exists():
            return "miss", None, None
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "miss", None, None
        return self.unwrap_cached(obj)

    def _write_cache(self, ref: str, envelope: dict[str, Any]) -> None:
        path = self.cache_path(ref)
        if path is not None:
            atomic_write_json(path, envelope, indent=None)

    # ---------------- fetch ----------------
    def _fetch(self, url: str) -> HttpResult:
        if self._http_get is not None:
            return self._http_get(url)
        return http_get_json(url, timeout=self.timeout, max_retries=self.max_retries, rate_limiter=self.rate_limiter)

    def _validate_payload(self, ref: str, data: dict[str, Any]) -> str:
        """Return "" if `data` is a usable, complete, matching payload; else a negative reason."""
        if data.get("error"):
            return f"sefaria_error: {str(data.get('error'))[:160]}"
        if not join_jagged_text(data.get("he")):
            return "empty_he"
        if self.verify_titles:
            returned_title = str(data.get("indexTitle") or data.get("book") or "")
            returned_ref = str(data.get("ref") or "")
            if not verify_title_match(ref, returned_ref, returned_title):
                return f"title_mismatch: got {returned_title or returned_ref!r}"
        return ""

    def get_text_result(self, ref: str, *, use_cache: bool = True) -> TextResult:
        ref = (ref or "").strip()
        if not ref:
            raise ValueError("Empty Sefaria ref")

        if use_cache:
            kind, data, env = self._read_cache(ref)
            if kind == "positive" and data is not None:
                reason = self._validate_payload(ref, data)
                if not reason:
                    return TextResult(TextPayload.from_v1(ref, data), 200, True)
                # Legacy positive cache that fails today's guard: treat as negative, do not refetch.
                return TextResult(None, 200, True, reason)
            if kind == "negative" and env is not None and not self._negative_expired(env):
                return TextResult(None, int(env.get("status") or 0), True, str(env.get("reason") or "negative_cache"))

        if self.offline:
            return TextResult(None, 0, False, "offline_cache_miss")

        res = self._fetch(self.text_url(ref))
        if res.transient:
            return TextResult(None, res.status, False, f"transient: {res.error}", transient=True)
        if res.definitive_failure:
            reason = f"http_{res.status}"
            body = res.data if isinstance(res.data, dict) else None
            self._write_cache(ref, self.make_envelope(ref, res.status, body, complete=False, reason=reason))
            return TextResult(None, res.status, False, reason)
        if not res.ok or not isinstance(res.data, dict):
            # Unexpected (e.g. 3xx without redirect, non-dict JSON): do not cache.
            return TextResult(
                None, res.status, False, f"unexpected_response: {res.error or type(res.data).__name__}", transient=True
            )

        reason = self._validate_payload(ref, res.data)
        if reason:
            self._write_cache(ref, self.make_envelope(ref, res.status, None, complete=False, reason=reason))
            return TextResult(None, res.status, False, reason)
        self._write_cache(ref, self.make_envelope(ref, res.status, res.data, complete=True))
        return TextResult(TextPayload.from_v1(ref, res.data), res.status, False)

    def get_text(self, ref: str, *, use_cache: bool = True) -> TextPayload | None:
        """Return a verified `TextPayload`, or None (not found / mismatch / transient / offline miss)."""
        return self.get_text_result(ref, use_cache=use_cache).payload
