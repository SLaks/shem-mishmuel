#!/usr/bin/env python3
"""Tests for `smlib.io`, `smlib.logging_utils`, `smlib.net`, and `smlib.sefaria_client`.

No real network access: HTTP is simulated with an injected `opener` / `http_get`.
"""

from __future__ import annotations

import io as std_io
import json
import random
import sys
import tempfile
import threading
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib import io as smio  # noqa: E402
from smlib import logging_utils as lu  # noqa: E402
from smlib import net  # noqa: E402
from smlib import sefaria_client as sc  # noqa: E402


# --------------------------------------------------------------------------- helpers
class FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: Any) -> None:
        return None


def http_error(url: str, code: int, body: bytes = b"", headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    msg = Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError(url, code, f"HTTP {code}", msg, std_io.BytesIO(body))


class ScriptedOpener:
    """Returns/raises the scripted outcomes in order; records requests."""

    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[Any] = []

    def __call__(self, req: Any, timeout: float = 0) -> Any:
        self.requests.append(req)
        out = self.outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


def ok_json(obj: Any, status: int = 200) -> FakeResponse:
    return FakeResponse(status, json.dumps(obj).encode("utf-8"))


# --------------------------------------------------------------------------- smlib.io
class TestAtomicIO(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_atomic_write_json_roundtrip_unicode_and_no_temp_left(self) -> None:
        p = self.tmp / "sub" / "out.json"
        smio.atomic_write_json(p, {"he": "\u05d1\u05e0\u05d9\u05be\u05d9\u05e9\u05e8\u05d0\u05dc", "n": 1})
        self.assertEqual(
            json.loads(p.read_text(encoding="utf-8")),
            {"he": "\u05d1\u05e0\u05d9\u05be\u05d9\u05e9\u05e8\u05d0\u05dc", "n": 1},
        )
        self.assertIn("\u05d1", p.read_text(encoding="utf-8"))  # ensure_ascii=False
        self.assertEqual([x.name for x in p.parent.iterdir()], ["out.json"])

    def test_unserializable_object_leaves_existing_file_intact(self) -> None:
        p = self.tmp / "keep.json"
        p.write_text('{"old": true}', encoding="utf-8")
        with self.assertRaises(TypeError):
            smio.atomic_write_json(p, {"bad": object()})
        self.assertEqual(p.read_text(encoding="utf-8"), '{"old": true}')
        self.assertEqual(len(list(self.tmp.iterdir())), 1)

    def test_newline_default_matches_path_write_text(self) -> None:
        a, b = self.tmp / "a.txt", self.tmp / "b.txt"
        a.write_text("x\ny\n", encoding="utf-8")
        smio.atomic_write_text(b, "x\ny\n")
        self.assertEqual(a.read_bytes(), b.read_bytes())
        smio.atomic_write_text(b, "x\ny\n", newline="")
        self.assertEqual(b.read_bytes(), b"x\ny\n")

    def test_replace_retries_on_winerror5_then_succeeds(self) -> None:
        p = self.tmp / "locked.json"
        real_replace = smio.os.replace
        calls = {"n": 0}

        def flaky(src: Any, dst: Any) -> None:
            calls["n"] += 1
            if calls["n"] <= 2:
                err = PermissionError(13, "Access is denied")
                err.winerror = 5  # type: ignore[attr-defined]
                raise err
            real_replace(src, dst)

        with mock.patch.object(smio.os, "replace", side_effect=flaky), mock.patch.object(smio.time, "sleep") as slp:
            smio.atomic_write_json(p, {"ok": 1})
        self.assertEqual(calls["n"], 3)
        self.assertEqual(slp.call_count, 2)
        self.assertEqual(json.loads(p.read_text(encoding="utf-8")), {"ok": 1})

    def test_replace_gives_up_and_cleans_temp(self) -> None:
        p = self.tmp / "never.json"
        with (
            mock.patch.object(smio.os, "replace", side_effect=PermissionError("locked")),
            mock.patch.object(smio.time, "sleep"),
        ):
            with self.assertRaises(PermissionError):
                smio.atomic_write_json(p, {"x": 1}, indent=None)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_non_permission_errors_are_not_retried(self) -> None:
        with mock.patch.object(smio.os, "replace", side_effect=FileNotFoundError("gone")) as rep:
            with self.assertRaises(FileNotFoundError):
                smio.atomic_replace_file(self.tmp / "a", self.tmp / "b")
        self.assertEqual(rep.call_count, 1)


# --------------------------------------------------------------------------- smlib.logging_utils
class TestLoggingUtils(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.log_path = Path(self._td.name) / "issues.jsonl"

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_record_pipeline_issue_appends_jsonl(self) -> None:
        r1 = lu.record_pipeline_issue("blind", "canary_fail", "too many", log_path=self.log_path, rate=0.05)
        lu.record_pipeline_issue("author", "missing", "\u05d1\u05e0\u05d9", log_path=self.log_path, path=Path("x"))
        lines = self.log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual((first["stage"], first["code"], first["rate"]), ("blind", "canary_fail", 0.05))
        self.assertEqual(r1["message"], "too many")
        self.assertIn("ts", first)
        self.assertEqual(json.loads(lines[1])["message"], "\u05d1\u05e0\u05d9")

    def test_skip_counter_summary_and_flush(self) -> None:
        sk = lu.SkipCounter("idx", max_examples=2)
        self.assertIsNone(sk.flush(log_path=self.log_path))
        self.assertFalse(self.log_path.exists())
        for i in range(3):
            sk.add("bad_json", example=f"f{i}")
        sk.add("missing_he")
        s = sk.summary()
        self.assertEqual(s["total"], 4)
        self.assertEqual(s["by_reason"], {"bad_json": 3, "missing_he": 1})
        self.assertEqual(s["examples"]["bad_json"], ["f0", "f1"])
        with self.assertLogs(sk.logger, level="WARNING"):
            sk.log_summary()
        rec = sk.flush(stage="index", log_path=self.log_path)
        assert rec is not None
        self.assertEqual(rec["by_reason"], {"bad_json": 3, "missing_he": 1})
        self.assertEqual(sk.total, 0)

    def test_get_logger_idempotent(self) -> None:
        a = lu.get_logger("smlib.test.once")
        b = lu.get_logger("smlib.test.once")
        self.assertIs(a, b)
        self.assertEqual(len(a.handlers), 1)


# --------------------------------------------------------------------------- smlib.net
class TestRetryAfterAndLimiter(unittest.TestCase):
    def test_parse_retry_after_seconds_and_date(self) -> None:
        self.assertEqual(net.parse_retry_after("7"), 7.0)
        self.assertIsNone(net.parse_retry_after(None))
        self.assertIsNone(net.parse_retry_after("soon"))
        now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        ra = net.parse_retry_after("Thu, 01 Jan 2026 12:00:30 GMT", now=now)
        assert ra is not None
        self.assertAlmostEqual(ra, 30.0)
        self.assertEqual(net.parse_retry_after("Thu, 01 Jan 2026 11:00:00 GMT", now=now), 0.0)

    def test_token_bucket_burst_then_spacing_per_host(self) -> None:
        t = {"now": 0.0}
        lim = net.HostRateLimiter(rate_per_sec=2.0, burst=2, clock=lambda: t["now"], sleep=lambda s: None)
        self.assertEqual(lim.reserve("https://www.sefaria.org/api/x"), 0.0)
        self.assertEqual(lim.reserve("https://www.sefaria.org/api/y"), 0.0)
        self.assertAlmostEqual(lim.reserve("https://www.sefaria.org/api/z"), 0.5)
        self.assertAlmostEqual(lim.reserve("www.sefaria.org"), 1.0)
        # Other host has its own bucket.
        self.assertEqual(lim.reserve("https://he.wikisource.org/w/api.php"), 0.0)
        t["now"] = 10.0
        self.assertEqual(lim.reserve("https://www.sefaria.org/api/z"), 0.0)

    def test_limiter_thread_safe_reservations(self) -> None:
        lim = net.HostRateLimiter(rate_per_sec=1.0, burst=1, clock=lambda: 0.0, sleep=lambda s: None)
        waits: list[float] = []
        lock = threading.Lock()

        def worker() -> None:
            w = lim.reserve("h")
            with lock:
                waits.append(w)

        ths = [threading.Thread(target=worker) for _ in range(8)]
        for th in ths:
            th.start()
        for th in ths:
            th.join()
        self.assertEqual(sorted(waits), [float(i) for i in range(8)])


class TestHttpGetJson(unittest.TestCase):
    URL = "https://www.sefaria.org/api/texts/Genesis_1:1"

    def call(self, opener: ScriptedOpener, **kw: Any) -> tuple[net.HttpResult, list[float]]:
        sleeps: list[float] = []
        res = net.http_get_json(self.URL, opener=opener, sleep=sleeps.append, rng=random.Random(0), **kw)
        return res, sleeps

    def test_success(self) -> None:
        op = ScriptedOpener([ok_json({"he": ["x"]})])
        res, sleeps = self.call(op)
        self.assertTrue(res.ok)
        self.assertFalse(res.transient)
        self.assertEqual(res.data, {"he": ["x"]})
        self.assertEqual(sleeps, [])
        self.assertTrue(op.requests[0].has_header("User-agent"))

    def test_429_honors_retry_after_then_succeeds(self) -> None:
        op = ScriptedOpener([http_error(self.URL, 429, headers={"Retry-After": "3"}), ok_json({"ok": 1})])
        res, sleeps = self.call(op)
        self.assertTrue(res.ok)
        self.assertEqual(sleeps, [3.0])

    def test_retry_after_is_capped(self) -> None:
        op = ScriptedOpener([http_error(self.URL, 503, headers={"Retry-After": "9999"}), ok_json({"ok": 1})])
        res, sleeps = self.call(op, max_retry_after=60.0)
        self.assertTrue(res.ok)
        self.assertEqual(sleeps, [60.0])

    def test_5xx_exhausts_retries_transient(self) -> None:
        op = ScriptedOpener([http_error(self.URL, 502)] * 3)
        res, sleeps = self.call(op, max_retries=2, backoff_base=0.5)
        self.assertEqual(res.status, 502)
        self.assertTrue(res.transient)
        self.assertFalse(res.definitive_failure)
        self.assertEqual(len(sleeps), 2)
        self.assertGreaterEqual(sleeps[1], 1.0)  # exponential: 0.5*2 + jitter
        self.assertEqual(len(op.requests), 3)

    def test_404_is_definitive_and_not_retried(self) -> None:
        op = ScriptedOpener([http_error(self.URL, 404, body=b'{"error": "no such ref"}')])
        res, sleeps = self.call(op)
        self.assertEqual(res.status, 404)
        self.assertFalse(res.transient)
        self.assertTrue(res.definitive_failure)
        self.assertEqual(res.data, {"error": "no such ref"})
        self.assertEqual(sleeps, [])
        self.assertEqual(len(op.requests), 1)

    def test_network_error_and_timeout_are_transient(self) -> None:
        op = ScriptedOpener([urllib.error.URLError("dns"), TimeoutError("slow")])
        res, sleeps = self.call(op, max_retries=1)
        self.assertEqual(res.status, 0)
        self.assertTrue(res.transient)
        self.assertIn("TimeoutError", res.error)
        self.assertEqual(len(sleeps), 1)

    def test_invalid_json_is_transient(self) -> None:
        op = ScriptedOpener([FakeResponse(200, b"<html>busy</html>"), ok_json([1])])
        res, _ = self.call(op)
        self.assertTrue(res.ok)
        self.assertEqual(res.data, [1])

    def test_post_json_sends_utf8_body(self) -> None:
        op = ScriptedOpener([ok_json([{"word": "x"}])])
        res = net.http_post_json("https://nakdan.dicta.org.il/api", {"data": "\u05d0"}, opener=op, sleep=lambda s: None)
        self.assertTrue(res.ok)
        req = op.requests[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(json.loads(req.data.decode("utf-8")), {"data": "\u05d0"})

    def test_rate_limiter_is_consulted_per_attempt(self) -> None:
        lim = mock.Mock()
        op = ScriptedOpener([http_error(self.URL, 500), ok_json({})])
        self.call(op, rate_limiter=lim)
        self.assertEqual(lim.acquire.call_count, 2)


# --------------------------------------------------------------------------- smlib.sefaria_client
class TestRefHelpersAndTitleGuard(unittest.TestCase):
    def test_encode_ref(self) -> None:
        self.assertEqual(sc.encode_sefaria_ref(" Genesis 1:1 "), "Genesis_1:1")
        self.assertEqual(sc.encode_sefaria_ref("Sha'ar HaPesukim, Vayeshev 1"), "Sha%27ar_HaPesukim,_Vayeshev_1")
        self.assertEqual(sc.encode_sefaria_ref("Zohar 2:85a-86b"), "Zohar_2:85a-86b")
        self.assertTrue(sc.encode_sefaria_ref("\u05d1\u05e8\u05d0\u05e9\u05d9\u05ea 1").startswith("%D7%91"))

    def test_web_url(self) -> None:
        self.assertEqual(sc.sefaria_web_url("Genesis 1:1"), "https://www.sefaria.org/Genesis_1.1")

    def test_guard_accepts_matching(self) -> None:
        self.assertTrue(sc.verify_title_match("Genesis 1:1", "Genesis 1:1", "Genesis"))
        self.assertTrue(sc.verify_title_match("Rashi on Genesis 1:1:1", "Rashi on Genesis 1:1:1", "Rashi on Genesis"))
        self.assertTrue(sc.verify_title_match("Zohar 2:85a", "Zohar 2:85a", "Zohar"))
        self.assertTrue(
            sc.verify_title_match("Chiddushei Agadot on Shabbat 23b", "Chidushei Agadot on Shabbat 23b", "")
        )
        self.assertTrue(sc.verify_title_match("Bereishit Rabbah 1:1", "Bereshit Rabbah 1:1", "Bereshit Rabbah"))
        self.assertTrue(sc.verify_title_match("Genesis 1:1", "", ""))  # nothing to compare

    def test_guard_rejects_known_fallbacks(self) -> None:
        self.assertFalse(sc.verify_title_match("Zohar 2:85a", "Tikkunei Zohar 70", "Tikkunei Zohar"))
        self.assertFalse(sc.verify_title_match("Chiddushei Agadot on Shabbat 23b", "Shabbat 2:3", "Mishnah Shabbat"))
        self.assertFalse(sc.verify_title_match("Rashi on Genesis 1:1", "Ramban on Genesis 1:1", "Ramban on Genesis"))
        self.assertFalse(sc.verify_title_match("Rashi on Genesis 1:1", "Rashi on Exodus 1:1", "Rashi on Exodus"))
        self.assertFalse(sc.verify_title_match("Kli Yakar on Exodus 3:2", "Exodus 3:2", "Exodus"))
        self.assertFalse(sc.verify_title_match("Midrash Tanchuma, Vayeshev 1", "Genesis 37:1", "Genesis"))

    def test_join_jagged(self) -> None:
        self.assertEqual(sc.join_jagged_text([["a", ""], "b", [["c"]]]), "a b c")
        self.assertEqual(sc.join_jagged_text(None), "")


class FakeHttp:
    def __init__(self, results: list[net.HttpResult]) -> None:
        self.results = list(results)
        self.urls: list[str] = []

    def __call__(self, url: str) -> net.HttpResult:
        self.urls.append(url)
        return self.results.pop(0)


GEN_OK = {
    "ref": "Genesis 1:1",
    "heRef": "<b>\u05d1\u05e8\u05d0\u05e9\u05d9\u05ea</b> \u05d0\u05f3:\u05d0\u05f3",
    "indexTitle": "Genesis",
    "he": ["\u05d1\u05bc\u05b0\u05e8\u05b5\u05d0\u05e9\u05c1\u05b4\u05d9\u05ea"],
    "license": "Public Domain",
    "heVersionTitle": "Miqra according to the Masorah",
}


class TestSefariaClient(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.cache = Path(self._td.name)

    def tearDown(self) -> None:
        self._td.cleanup()

    def client(self, http: FakeHttp, **kw: Any) -> sc.SefariaClient:
        return sc.SefariaClient(self.cache, http_get=http, **kw)

    def cache_file(self, cl: sc.SefariaClient, ref: str) -> Path:
        p = cl.cache_path(ref)
        assert p is not None
        return p

    def read_env(self, cl: sc.SefariaClient, ref: str) -> dict[str, Any]:
        return json.loads(self.cache_file(cl, ref).read_text(encoding="utf-8"))

    def test_positive_fetch_writes_envelope_and_serves_from_cache(self) -> None:
        http = FakeHttp([net.HttpResult(200, GEN_OK, False, "", "u")])
        cl = self.client(http)
        p = cl.get_text("Genesis 1:1")
        self.assertIsNotNone(p)
        assert p is not None
        self.assertEqual(p.he_ref, "\u05d1\u05e8\u05d0\u05e9\u05d9\u05ea \u05d0\u05f3:\u05d0\u05f3")
        self.assertEqual(
            (p.license, p.version_title, p.requested_ref, p.index_title),
            ("Public Domain", "Miqra according to the Masorah", "Genesis 1:1", "Genesis"),
        )
        self.assertTrue(http.urls[0].endswith("/texts/Genesis_1:1?commentary=0&context=0&pad=0"))
        env = self.read_env(cl, "Genesis 1:1")
        self.assertEqual((env["schema_version"], env["status"], env["complete"]), (1, 200, True))
        self.assertTrue(env["fetched_at"].endswith("Z"))
        self.assertEqual(env["data"], GEN_OK)
        # Second call: no network.
        r2 = cl.get_text_result("Genesis 1:1")
        self.assertTrue(r2.from_cache)
        self.assertIsNotNone(r2.payload)
        self.assertEqual(len(http.urls), 1)

    def test_transient_failure_is_never_cached(self) -> None:
        http = FakeHttp([net.HttpResult(503, None, True, "HTTP 503", "u"), net.HttpResult(200, GEN_OK, False, "", "u")])
        cl = self.client(http)
        r = cl.get_text_result("Genesis 1:1")
        self.assertIsNone(r.payload)
        self.assertTrue(r.transient)
        self.assertFalse(self.cache_file(cl, "Genesis 1:1").exists())
        self.assertIsNotNone(cl.get_text("Genesis 1:1"))

    def test_definitive_404_is_negative_cached(self) -> None:
        http = FakeHttp([net.HttpResult(404, {"error": "bad"}, False, "HTTP 404", "u")])
        cl = self.client(http)
        self.assertIsNone(cl.get_text("Nonexistent 1:1"))
        env = self.read_env(cl, "Nonexistent 1:1")
        self.assertEqual((env["status"], env["complete"], env["reason"]), (404, False, "http_404"))
        r = cl.get_text_result("Nonexistent 1:1")
        self.assertTrue(r.from_cache)
        self.assertEqual(len(http.urls), 1)

    def test_negative_ttl_expiry_refetches(self) -> None:
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock = {"now": t0}
        http = FakeHttp(
            [net.HttpResult(404, None, False, "HTTP 404", "u"), net.HttpResult(200, GEN_OK, False, "", "u")]
        )
        cl = self.client(http, negative_ttl_days=7, now=lambda: clock["now"])
        self.assertIsNone(cl.get_text("Genesis 1:1"))
        clock["now"] = t0 + timedelta(days=3)
        self.assertIsNone(cl.get_text("Genesis 1:1"))
        self.assertEqual(len(http.urls), 1)
        clock["now"] = t0 + timedelta(days=8)
        self.assertIsNotNone(cl.get_text("Genesis 1:1"))
        self.assertEqual(len(http.urls), 2)

    def test_sefaria_error_body_and_empty_he_are_negative(self) -> None:
        http = FakeHttp(
            [
                net.HttpResult(200, {"error": "Could not find title"}, False, "", "u"),
                net.HttpResult(200, {"ref": "Genesis 1:1", "indexTitle": "Genesis", "he": [[], ""]}, False, "", "u"),
            ]
        )
        cl = self.client(http)
        r1 = cl.get_text_result("Foo 1:1")
        self.assertTrue(r1.reason.startswith("sefaria_error"))
        r2 = cl.get_text_result("Genesis 1:1")
        self.assertEqual(r2.reason, "empty_he")
        self.assertEqual(self.read_env(cl, "Genesis 1:1")["complete"], False)

    def test_title_mismatch_guard_inside_get_text(self) -> None:
        tz = {"ref": "Tikkunei Zohar 70", "indexTitle": "Tikkunei Zohar", "he": ["\u05d0"]}
        http = FakeHttp([net.HttpResult(200, tz, False, "", "u")])
        cl = self.client(http)
        r = cl.get_text_result("Zohar 2:85a")
        self.assertIsNone(r.payload)
        self.assertTrue(r.reason.startswith("title_mismatch"))
        env = self.read_env(cl, "Zohar 2:85a")
        self.assertIsNone(env["data"])
        self.assertIsNone(cl.get_text("Zohar 2:85a"))
        self.assertEqual(len(http.urls), 1)

    def test_legacy_raw_v1_cache_is_read_without_network(self) -> None:
        cl = self.client(FakeHttp([]))
        self.cache_file(cl, "Genesis 1:1").write_text(json.dumps(GEN_OK), encoding="utf-8")
        p = cl.get_text("Genesis 1:1")
        self.assertIsNotNone(p)

    def test_legacy_http_status_wrapper_is_read(self) -> None:
        cl = self.client(FakeHttp([]))
        wrapped = {"requested_ref": "Genesis 1:1", "http_status": 200, "data": GEN_OK}
        self.cache_file(cl, "Genesis 1:1").write_text(json.dumps(wrapped), encoding="utf-8")
        self.assertIsNotNone(cl.get_text("Genesis 1:1"))

    def test_legacy_error_marker_is_a_miss_and_refetched(self) -> None:
        http = FakeHttp([net.HttpResult(200, GEN_OK, False, "", "u")])
        cl = self.client(http)
        self.cache_file(cl, "Genesis 1:1").write_text(
            json.dumps({"error": "empty_or_error", "ref": "Genesis 1:1"}), encoding="utf-8"
        )
        self.assertIsNotNone(cl.get_text("Genesis 1:1"))
        self.assertEqual(len(http.urls), 1)
        self.assertEqual(self.read_env(cl, "Genesis 1:1")["complete"], True)

    def test_offline_miss_does_not_fetch(self) -> None:
        http = FakeHttp([])
        cl = self.client(http, offline=True)
        r = cl.get_text_result("Genesis 1:1")
        self.assertIsNone(r.payload)
        self.assertEqual(r.reason, "offline_cache_miss")
        self.assertEqual(http.urls, [])

    def test_partial_envelope_is_a_miss(self) -> None:
        cl = self.client(FakeHttp([net.HttpResult(200, GEN_OK, False, "", "u")]))
        env = cl.make_envelope("Genesis 1:1", 200, GEN_OK, complete=False)
        self.assertEqual(sc.SefariaClient.unwrap_cached(env)[0], "miss")

    def test_corrupt_cache_file_is_a_miss(self) -> None:
        http = FakeHttp([net.HttpResult(200, GEN_OK, False, "", "u")])
        cl = self.client(http)
        self.cache_file(cl, "Genesis 1:1").write_text("{not json", encoding="utf-8")
        self.assertIsNotNone(cl.get_text("Genesis 1:1"))

    def test_empty_ref_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.client(FakeHttp([])).get_text("  ")


if __name__ == "__main__":
    unittest.main()
