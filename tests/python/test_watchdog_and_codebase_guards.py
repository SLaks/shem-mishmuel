#!/usr/bin/env python3
"""Tests for smlib.watchdog hang detection, sibling pipeline fixes, and static codebase guards."""

from __future__ import annotations

import ast
import io
import json
import logging
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import assemble_and_merge as aam
import detect_typos as dt
import parallel_retriever as pr
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import repair_rashei_tevos as rrt
from pydantic import BaseModel
from smlib import schemas as sm_schemas
from smlib.hebrew_norm import is_valid_proclitic_prefix
from smlib.watchdog import ProgressWatchdog, WatchdogTimeoutError

_TS_TOKEN_OR_COMMENT_RE = re.compile(
    r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(/\*[\s\S]*?\*/|//[^\n]*)"""
)


def _strip_ts_comments(source: str) -> str:
    """Strip // and /* */ comments while preserving string/template literals intact."""
    return _TS_TOKEN_OR_COMMENT_RE.sub(lambda m: m.group(1) if m.group(1) is not None else " ", source)


class TestWatchdog(unittest.TestCase):
    def test_heartbeat_slow_warning_and_self_healing_deadline(self) -> None:
        log = logging.getLogger("test.watchdog")
        wd = ProgressWatchdog("unit_stage", total=2, heartbeat_s=60.0, warn_item_s=0.0, max_item_s=0.01, logger=log)
        buf = io.StringIO()
        with self.assertLogs(log, level="WARNING") as cm, redirect_stdout(buf):
            wd.start_item("item-1")
            time.sleep(0.025)
            self.assertTrue(wd.check_item_deadline("item-1"))
            self.assertTrue(wd.check_item_deadline("item-1"))  # warning emitted once per item
            wd.end_item("item-1", extra="ok=1")
            wd.start_item("item-2")
            wd.end_item("item-2")

        out = buf.getvalue()
        self.assertIn("[unit_stage] 1/2", out)
        self.assertIn("[unit_stage] 2/2", out)
        self.assertTrue(any("Self-healing deadline hit on item-1" in m for m in cm.output))
        summary = wd.summary()
        self.assertEqual(summary["completed"], 2)
        self.assertEqual(len(summary["timed_out_items"]), 1)

        with self.assertRaises(WatchdogTimeoutError):
            wd.start_item("item-3")
            time.sleep(0.025)
            wd.check_item_deadline("item-3", raise_on_exceed=True)

    def test_stage_deadline_raises_timeout(self) -> None:
        wd = ProgressWatchdog("stage_cap", max_stage_s=0.01)
        time.sleep(0.025)
        with self.assertRaises(WatchdogTimeoutError):
            wd.check_stage_deadline()


class TestSiblingPipelineFixes(unittest.TestCase):
    def test_validate_batch_rtbatch_accepts_wrapped_dict_input(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            in_p = tdir / "rtbatch_01.json"
            out_p = tdir / "rtauthored_01.json"
            in_p.write_text(
                json.dumps(
                    {
                        "batch_id": "rtbatch_01",
                        "count": 1,
                        "items": [
                            {
                                "item_id": "rt_0001",
                                "abbr": 'דר"ה',
                                "allowed_options": ["דראש השנה", "דרשות הרבים", "דרב הונא"],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            out_p.write_text(
                json.dumps([{"item_id": "rt_0001", "expanded_he": "דרב הונא"}], ensure_ascii=False),
                encoding="utf-8",
            )
            res = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_batch.py",
                    "--kind",
                    "rtbatch",
                    "--in",
                    str(in_p),
                    "--out",
                    str(out_p),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("1/1 items valid", res.stdout)

    def test_align_sub_segments_to_citations_prevents_crossing(self) -> None:
        raw = "אמר רבי יוחנן משום רבי שמעון בר יוחאי גדול השלום שניתן לישראל"
        quote = "גדול השלום שניתן"
        q_start = raw.index(quote)
        q_end = q_start + len(quote)
        # Split strictly inside the citation anchor
        mid_split = q_start + 5
        subs = [
            {"sub_index": 1, "raw_start": 0, "raw_end": mid_split, "step_he": "חלק א"},
            {"sub_index": 2, "raw_start": mid_split, "raw_end": len(raw), "step_he": "חלק ב"},
        ]
        cits = [{"source_anchor": {"char_start": q_start, "char_end": q_end, "exact_text": quote}}]
        aligned = aam._align_sub_segments_to_citations(raw, subs, cits)
        self.assertTrue(
            any(sb["raw_start"] <= q_start and q_end <= sb["raw_end"] for sb in aligned),
            msg=f"Citation still crosses sub_segments: {aligned}",
        )
        self.assertEqual(raw[aligned[0]["raw_end"] : aligned[1]["raw_start"]].strip(), "")

    def test_rashei_tevos_dareh_includes_rav_huna_and_incremental_reuse(self) -> None:
        _, opts, status = rtr.resolve_gershayim_token('מ"ט דר"ה קסבר', 4, 8, 'דר"ה')
        self.assertEqual(status, "polysemous")
        self.assertIn("דרב הונא", opts or [])

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            ov_p = tdir / "rt_overrides.json"
            b_dir = tdir / "batches"
            a_dir = tdir / "authored"
            shards_dir = tdir / "maamarim" / "miketz"
            shards_dir.mkdir(parents=True, exist_ok=True)
            a_dir.mkdir(parents=True, exist_ok=True)

            raw = 'הנה כמ"ש בספרים'
            pos = raw.index('כמ"ש')
            ov_key = f'miketz-5671-01:1:{pos}:כמ"ש'
            ov_p.write_text(json.dumps({"overrides": {ov_key: "כמו שכתוב"}}, ensure_ascii=False), encoding="utf-8")
            (shards_dir / "miketz-5671-01.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "miketz-5671-01",
                        "segments": [{"seg_index": 1, "is_year_header": False, "source_raw": raw}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            fake_inv = {
                "shards": 1,
                "unknown_g2": [],
                "corrupt_hits": [],
                "poly_items": [
                    {
                        "item_id": "rt_0001",
                        "maamar_id": "miketz-5671-01",
                        "seg_index": 1,
                        "char_start": pos,
                        "char_end": pos + 4,
                        "abbr": 'כמ"ש',
                        "norm_abbr": 'כמ"ש',
                        "allowed_options": ["כמו שכתוב", "כמו שאמרו"],
                        "raw_context": raw,
                        "context_hint": "הקדמה",
                    }
                ],
            }
            with (
                mock.patch.object(rrt, "collect_corpus_inventory", return_value=fake_inv),
                mock.patch.object(rrt, "BATCHES_DIR", b_dir),
                mock.patch.object(rrt, "AUTHORED_DIR", a_dir),
                mock.patch.object(rrt, "SHARDS_DIR", shards_dir.parent),
                mock.patch.object(rrt, "DATA_DIR", tdir),
                mock.patch.object(rtr, "CONTEXTUAL_OVERRIDES_PATH", ov_p),
            ):
                self.assertEqual(rrt.run_prepare_batches(rebuild_all=False), 0)
                meta = json.loads((b_dir / "rtbatch_meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["count"], 0)
                self.assertEqual(rrt.run_apply(), 0)

    def test_post_merge_homograph_guardrail_offline_and_override_precedence(self) -> None:
        doc = {
            "maamar_id": "miketz-5671-01",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": "כי האור מאיר בתוך החושך בעולם",
                    "source_nikud": "כִּי הָאוֹר מֵאִיר בְּתוֹךְ הַחוֹשֵׂךְ בָּעוֹלָם",
                }
            ],
            "citations": [],
        }
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as _con:
            changed = rnh.apply_post_merge_overlay_to_doc(doc, _con.cursor(), {}, shingle_index={})
        self.assertTrue(changed)
        self.assertIn("הַחוֹשֶׁךְ", doc["segments"][0]["source_nikud"])
        self.assertNotIn("חוֹשֵׂךְ", doc["segments"][0]["source_nikud"])

        dt.apply_persisted_nikud_overrides_to_shard(
            doc,
            {"miketz-5671-01:1:4:החושך": "הַחוֹשֵׂךְ"},
        )
        self.assertIn("הַחוֹשֵׂךְ", doc["segments"][0]["source_nikud"])

    def test_repair_rashei_tevos_run_dir_audit_catches_unknown_pre_merge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            run_dir = tdir / "run_miketz"
            raw_dir = tdir / "sefaria_raw"
            run_dir.mkdir(parents=True)
            raw_dir.mkdir(parents=True)

            (run_dir / "range_plan.json").write_text(
                json.dumps({"targets": [{"section_id": "miketz", "chapter_start": 1, "chapter_end": 1}]}),
                encoding="utf-8",
            )
            (raw_dir / "shem_mishmuel_miketz_text.json").write_text(
                json.dumps({"he": [['בדבר שמוזכר בא"מ הנה כן']]}, ensure_ascii=False),
                encoding="utf-8",
            )
            buf_fail = io.StringIO()
            with mock.patch.object(rrt, "SEFARIA_RAW_DIR", raw_dir), redirect_stdout(buf_fail):
                rc_fail = rrt.run_audit(run_dir=run_dir)
            self.assertEqual(rc_fail, 1, msg=buf_fail.getvalue())
            self.assertIn('א"מ', buf_fail.getvalue())

            (run_dir / "split_units.json").write_text(
                json.dumps(
                    {
                        "units": [
                            {
                                "maamar_id": "miketz-5671-01",
                                "segments": [{"seg_index": 1, "raw": 'אמר רש"י ז"ל בספר בראשית'}],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                rc_ok = rrt.run_audit(run_dir=run_dir)
            self.assertEqual(rc_ok, 0, msg=buf_ok.getvalue())

    def test_parallel_retriever_widens_on_zero_strict_prefilter_and_loads_run_sections(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "test.sqlite"
            con = sqlite3.connect(str(db_p))
            con.execute(
                "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT, category TEXT, stream TEXT, work_he TEXT, author_he TEXT, source_url TEXT, he_text TEXT, word_count INTEGER)"
            )
            con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
            con.execute("CREATE TABLE citations (shem_mishmuel_ref TEXT, anchor_ref TEXT)")
            con.execute("CREATE TABLE cocitations (anchor_ref TEXT, other_ref TEXT, other_category TEXT)")
            he_src = " ".join(["יוסף הצדיק הנה חלום האורה במצרים ענין מיוחד מאוד בדורותינו הקדושים"] * 2)
            con.execute(
                "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "Genesis 41:1",
                    "בראשית מא:א",
                    "tanach",
                    "chumash",
                    "בראשית",
                    "",
                    "https://www.sefaria.org/Genesis.41.1",
                    he_src,
                    24,
                ),
            )
            con.commit()
            con.close()

            unit = {
                "maamar_id": "miketz-5671-01",
                "section_id": "miketz",
                "year": 5671,
                "occasion": {"label_he": "מקץ"},
                "title": {"dibur_hamatchil_he": "ויהי מקץ", "header_he": 'שנת תרע"א'},
                "mavo": {"summary_he": "ענין חלום יוסף", "core_yesod": {"statement_he": "הארה במצרים"}},
                "segments": [{"seg_index": 1, "source_raw": he_src}],
                "citations": [],
                "parallels": [],
            }
            fake_cand = {
                "source_table": "segments",
                "sefaria_ref": "Genesis 41:1",
                "sefaria_url": "https://www.sefaria.org/Genesis.41.1",
                "source_url": "",
                "target_maamar_id": "",
                "source_provider": "sefaria",
                "source_license": "Public Domain",
                "source_license_url": "",
                "source_version_title": "",
                "source_version_url": "",
                "sefer_he": "בראשית",
                "author_he": "",
                "display_ref_he": "בראשית מ״א:א׳",
                "intellectual_stream": "chumash",
                "stream_label_he": "חומש",
                "bucket": "A",
                "work_family_key": "genesis",
                "reliability": 1.0,
                "target_excerpt_he": he_src,
                "seg_index": 1,
                "base_score": 4.2,
                "dense_cos": 0.0,
                "idf_overlap": 2.0,
                "idf_overlap_ratio": 0.5,
                "channels": ["cocitation"],
                "_tokens": {"יוסף", "חלום", "מצרים"},
            }

            def _fake_enrich(_con, _unit, _prof, _pool, _idf, _asm, _lic, strict_flag, *_rest, **_kwargs):
                return ([], 0, 1) if strict_flag else ([dict(fake_cand)], 1, 0)

            def _score_hit(_con, add_score_fn, *_args, **_kwargs):
                add_score_fn("segments", "Genesis 41:1", "cocitation", 4.2)

            run_dir = tdir / "run_miketz"
            run_dir.mkdir(parents=True)
            (run_dir / "range_plan.json").write_text(
                json.dumps({"targets": [{"section_id": "miketz"}]}), encoding="utf-8"
            )
            self.assertEqual(pr._load_run_section_ids(run_dir), {"miketz"})

            buf = io.StringIO()
            with (
                mock.patch.object(pr, "DB_PATH", db_p),
                mock.patch.object(pr, "_score_cocitation_channel", side_effect=_score_hit),
                mock.patch.object(pr, "_score_kushya_parshanut_channel"),
                mock.patch.object(pr, "_score_opening_anchor_channel"),
                mock.patch.object(pr, "_score_calendar_anchored_channel"),
                mock.patch.object(pr, "_score_halacha_bridge_channel"),
                mock.patch.object(pr, "_score_topic_graph_channel"),
                mock.patch.object(pr, "_score_beit_abba_and_bm25_channel"),
                mock.patch.object(pr, "_score_intra_sm_channel"),
                mock.patch.object(pr, "_apply_prefilter_and_enrich", side_effect=_fake_enrich),
                redirect_stdout(buf),
            ):
                res_map, _ = pr.retrieve_candidates_for_units([unit], strict_prefilter=True)
            self.assertEqual(len(res_map["miketz-5671-01"]), 1)
            self.assertIn("[prefilter-fallback] miketz-5671-01", buf.getvalue())

    def test_run_batch_wave_compiles_with_top_level_await_and_maps_outputs(self) -> None:
        script_path = PIPELINE_SCRIPTS_DIR / "run_batch_wave.py"
        src = script_path.read_text(encoding="utf-8")
        compile(src, str(script_path), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        self.assertIn("asyncio.wait_for", src)
        self.assertIn("worker_timeout_s", src)

        ns: dict[str, Any] = {}
        body = src.rsplit("\nawait _execute_wave()", 1)[0]
        exec(compile(body, str(script_path), "exec"), ns)
        mapper = ns["map_batch_to_out_file"]
        out_dir = Path("/tmp/out")
        self.assertEqual(mapper(Path("/tmp/in/batch_01.json"), out_dir, "authored"), out_dir / "authored_01.json")
        self.assertEqual(
            mapper(Path("/tmp/in/pbbatch_s2_03.json"), out_dir, "pbverdict_s2"), out_dir / "pbverdict_s2_03.json"
        )
        self.assertEqual(mapper(Path("/tmp/in/tbatch_02.json"), out_dir, "tverdict"), out_dir / "tverdict_02.json")

        def _drive_coro(coro):
            try:
                while True:
                    coro.send(None)
            except StopIteration:
                return

        seen_prompts: list[str] = []
        write_out = True

        async def _fake_agent(prompt: str = "", **_kwargs):
            seen_prompts.append(prompt)
            out_path = odir / "authored_01.json"
            if write_out:
                odir.mkdir(parents=True, exist_ok=True)
                out_path.write_text('[{"ok": 1}]', encoding="utf-8")
            return {"out_file": str(out_path), "items": 1, "status": "ok"}

        async def _fake_parallel(items, fn):
            return [await fn(x) for x in items]

        async def _fake_pipeline(chunks, fn):
            return [await fn(c) for c in chunks]

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            bdir = tdir / "batches"
            odir = tdir / "out"
            bdir.mkdir()
            (bdir / "batch_01.json").write_text("[]", encoding="utf-8")

            ns["agent"] = _fake_agent
            ns["parallel"] = _fake_parallel
            ns["pipeline"] = _fake_pipeline
            ns["phase"] = lambda _name: None
            ns["log"] = lambda *_a: None

            # Timeout triggered when asyncio.wait_for raises TimeoutError
            seen_wait_for_timeouts: list[float] = []

            async def _fake_wait_for_timeout(awaitable, timeout: float | None = None):
                seen_wait_for_timeouts.append(-1.0 if timeout is None else float(timeout))
                awaitable.close()
                raise TimeoutError

            ns["args"] = {
                "stage": "test_timeout",
                "batches_dir": str(bdir),
                "out_dir": str(odir),
                "batch_glob": "batch_*.json",
                "out_prefix": "authored",
                "validate_kind": "option_c",
                "prompt_template": "Read {IN_FILE} -> {OUT_FILE}",
                "worker_timeout_s": 12.5,
            }
            buf_to = io.StringIO()
            with (
                mock.patch.object(ns["asyncio"], "wait_for", side_effect=_fake_wait_for_timeout),
                redirect_stdout(buf_to),
            ):
                _drive_coro(ns["_execute_wave"]())
            res_to = json.loads(buf_to.getvalue().strip())
            self.assertEqual(seen_wait_for_timeouts, [12.5])
            self.assertEqual(res_to["results"][0]["status"], "timeout")

            # worker_timeout_s=0 disables asyncio.wait_for bypass cleanly and injects ANTI-HANG RULE
            ns["args"] = {**ns["args"], "stage": "test_no_timeout", "worker_timeout_s": 0}
            buf_ok = io.StringIO()
            with (
                mock.patch.object(ns["asyncio"], "wait_for", side_effect=AssertionError("should bypass wait_for")),
                redirect_stdout(buf_ok),
            ):
                _drive_coro(ns["_execute_wave"]())
            res_ok = json.loads(buf_ok.getvalue().strip())
            self.assertEqual(res_ok["results"][0]["status"], "ok")
            self.assertTrue(any("ANTI-HANG RULE" in p and "git --no-pager" in p for p in seen_prompts))

            # Returning status="ok" without creating the target JSON triggers missing_output
            write_out = False
            (odir / "authored_01.json").unlink()
            buf_miss = io.StringIO()
            with (
                mock.patch.object(ns["asyncio"], "wait_for", side_effect=AssertionError("should bypass wait_for")),
                redirect_stdout(buf_miss),
            ):
                _drive_coro(ns["_execute_wave"]())
            res_miss = json.loads(buf_miss.getvalue().strip())
            self.assertEqual(res_miss["results"][0]["status"], "missing_output")


class TestStaticCodebaseGuards(unittest.TestCase):
    def _active_py_files(self) -> list[Path]:
        files = list((ROOT / "scripts").glob("*.py")) + list((ROOT / "scripts" / "smlib").glob("*.py"))
        files.extend((ROOT / ".agents" / "skills").glob("*/scripts/*.py"))
        return sorted(p for p in files if "legacy" not in p.parts)

    def test_no_unsanitized_canary_run_dir_audit_ids(self) -> None:
        bad: list[str] = []
        pat = re.compile(r"aud-[^\n]*run_dir\.name")
        for p in self._active_py_files():
            txt = p.read_text(encoding="utf-8", errors="replace")
            for idx, line in enumerate(txt.splitlines(), 1):
                if pat.search(line):
                    bad.append(f"{p.relative_to(ROOT)}:{idx}: {line.strip()}")
        self.assertEqual(bad, [], msg=f"Unsanitized run_dir.name in audit_id: {bad}")

    def test_citation_fts_queries_guard_megablobs_and_self_rows(self) -> None:
        targets = [
            ROOT / "scripts" / "citation_zone_matcher.py",
            ROOT / "scripts" / "authority_cue_scanner.py",
            ROOT / "scripts" / "verify_and_resolve_extractions.py",
            ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts" / "assemble_and_merge.py",
        ]
        for p in targets:
            txt = p.read_text(encoding="utf-8", errors="replace")
            with self.subTest(file=str(p.relative_to(ROOT))):
                self.assertIn("word_count <= 2500", txt)
                self.assertTrue(
                    "category != 'shem_mishmuel'" in txt
                    or "IN ('tanach','bavli','midrash_aggadah','zohar_kabbalah','rishonim')" in txt,
                    msg=f"{p.name} missing shem_mishmuel exclusion",
                )
                self.assertIn("Shem MiShmuel", txt)

    def test_no_raw_assert_in_production_python(self) -> None:
        bad: list[str] = []
        for p in self._active_py_files():
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, ast.Assert):
                    bad.append(f"{p.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(bad, [], msg=f"Forbidden raw assert in production scripts (must work under -O): {bad}")

    def test_no_raw_sqlite3_connect_outside_io(self) -> None:
        io_rel = Path("scripts") / "smlib" / "io.py"
        bad: list[str] = []
        for p in self._active_py_files():
            if p.relative_to(ROOT) == io_rel:
                continue
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    if (
                        isinstance(fn, ast.Attribute)
                        and fn.attr == "connect"
                        and isinstance(fn.value, ast.Name)
                        and fn.value.id == "sqlite3"
                    ):
                        bad.append(f"{p.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(bad, [], msg=f"Use smlib.io.open_sqlite instead of raw sqlite3.connect: {bad}")

    def test_node_catalog_and_temporal_selfrefs_match_toc_schema(self) -> None:
        import temporal_selfref_resolver as tsr
        from smlib.catalog import NODE_CATALOG

        toc_schema = json.loads((ROOT / "schema" / "toc.schema.json").read_text(encoding="utf-8"))
        allowed_types = set(toc_schema["$defs"]["SectionNode"]["properties"]["section_type"]["enum"])
        slug_re = re.compile(r"^[a-z0-9-]+$")
        known_sids: set[str] = set()
        for key, (sid, vid, sec_type, _ord, _title, _aliases) in NODE_CATALOG.items():
            self.assertRegex(sid, slug_re, msg=f"NODE_CATALOG[{key!r}] invalid section_id {sid!r}")
            self.assertRegex(vid, slug_re, msg=f"NODE_CATALOG[{key!r}] invalid volume_id {vid!r}")
            self.assertIn(sec_type, allowed_types, msg=f"NODE_CATALOG[{key!r}] unknown section_type {sec_type!r}")
            known_sids.add(sid)

        for src_sec, preds in tsr.MOED_PREDECESSORS.items():
            self.assertIn(src_sec, known_sids, msg=f"Unknown MOED_PREDECESSORS key {src_sec!r}")
            for p_sec in preds:
                self.assertIn(p_sec, known_sids, msg=f"Unknown predecessor {p_sec!r} for {src_sec!r}")

    def test_zohar_daf_ranges_monotonic_and_valid(self) -> None:
        from smlib.work_matcher import ZOHAR_DAF_RANGES

        nested_idrot = {"Zohar, Idra Rabba", "Zohar, Idra Zuta"}
        for vol, ranges in ZOHAR_DAF_RANGES.items():
            prev_hi = 0.0
            for lo, hi, name in ranges:
                self.assertLess(lo, hi, msg=f"Vol {vol} invalid range ({lo}, {hi}) for {name}")
                self.assertTrue(name.startswith("Zohar, "), msg=f"Vol {vol} unexpected name {name!r}")
                if name not in nested_idrot:
                    self.assertGreaterEqual(lo, prev_hi, msg=f"Vol {vol} overlap at {name}: {lo} < {prev_hi}")
                    prev_hi = hi

    def test_smlib_init_exports_match_api_reference(self) -> None:
        import importlib
        import smlib

        api_md = (ROOT / ".agents" / "skills" / "shem-mishmuel-python-dev" / "references" / "smlib-api.md").read_text(
            encoding="utf-8"
        )
        documented = set(re.findall(r"^##\s+`smlib[./](\w+)(?:\.py)?`", api_md, flags=re.MULTILINE))
        on_disk = {p.stem for p in (ROOT / "scripts" / "smlib").glob("*.py") if p.stem != "__init__"}
        exported = set(smlib.__all__)
        self.assertEqual(exported, on_disk)
        self.assertEqual(exported, documented)

        required_api_symbols = {
            "smlib.io": (
                "search_segments_by_prefix",
                "fetch_existing_refs",
                "fetch_segments_map_by_refs",
                "open_readonly_or_empty_sqlite",
            ),
            "smlib.blind": (
                "parse_verdict",
                "try_parse_verdict",
                "coerce_verdict",
                "load_typed_verdicts_map",
            ),
            "smlib.adaptive_learning": ("AdaptiveLearningStore",),
            "smlib.chronology": ("clear_chronology_cache",),
            "smlib.works_registry": ("is_boundary_prefix_match",),
            "smlib.collective_motifs": ("extract_provider_from_ref",),
            "smlib.schemas": (
                "BlindCitationVerdict",
                "ParallelBlindVerdict",
                "OptionCBlindVerdict",
                "SelfRefBlindVerdict",
                "TypoTriageVerdict",
                "TypoBlindVerdict",
                "ZoneToken",
                "ZoneRule",
                "CitationZone",
                "ZoneCompatibilityOutcome",
                "RerankSliceKey",
                "GirsaResolution",
            ),
        }
        for mod_name, symbols in required_api_symbols.items():
            mod = importlib.import_module(mod_name)
            for sym in symbols:
                with self.subTest(module=mod_name, symbol=sym):
                    self.assertTrue(hasattr(mod, sym), msg=f"{mod_name} missing {sym}")
                    self.assertIn(sym, api_md, msg=f"smlib-api.md missing {sym}")
        from smlib.adaptive_learning import AdaptiveLearningStore

        for meth in ("record_zone_feedback", "locked_update"):
            with self.subTest(cls="AdaptiveLearningStore", method=meth):
                self.assertTrue(hasattr(AdaptiveLearningStore, meth), msg=f"AdaptiveLearningStore missing {meth}")
                self.assertIn(meth, api_md, msg=f"smlib-api.md missing {meth}")

    def test_no_premature_exitstack_or_sqlite_close_before_use(self) -> None:
        watched_names = {"con", "conn", "cur", "stack", "stack2", "stack3", "ext_matcher", "fetch_seg"}
        bad: list[str] = []

        def _is_resource_with(node: ast.With) -> bool:
            w_txt = " ".join(ast.unparse(it.context_expr) for it in node.items)
            return any(
                tok in w_txt
                for tok in ("ExitStack", "open_sqlite", "open_readonly_or_empty_sqlite", "_connect_existing_db")
            )

        def _scan_stmt_list(rel_path: Path, stmts: list[ast.stmt]) -> None:
            for idx, st in enumerate(stmts):
                if isinstance(st, ast.With) and _is_resource_with(st):
                    bound: set[str] = set()
                    for n in ast.walk(st):
                        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in watched_names:
                            bound.add(n.id)
                        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in watched_names:
                            bound.add(n.name)
                    if bound:
                        rebound: set[str] = set()
                        for later in stmts[idx + 1 :]:
                            for n in ast.walk(later):
                                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                                    if n.id in bound and n.id not in rebound:
                                        bad.append(f"{rel_path}:{n.lineno} uses {n.id!r} closed at line {st.lineno}")
                            for n in ast.walk(later):
                                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in bound:
                                    rebound.add(n.id)
                for child in ast.iter_child_nodes(st):
                    body = getattr(child, "body", None)
                    if isinstance(body, list):
                        _scan_stmt_list(rel_path, body)
                    orelse = getattr(child, "orelse", None)
                    if isinstance(orelse, list):
                        _scan_stmt_list(rel_path, orelse)
                    finalbody = getattr(child, "finalbody", None)
                    if isinstance(finalbody, list):
                        _scan_stmt_list(rel_path, finalbody)

        for p in self._active_py_files():
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _scan_stmt_list(p.relative_to(ROOT), node.body)

        self.assertEqual(bad, [], msg=f"Premature ExitStack/SQLite close before use: {bad}")

    def test_no_duplicate_smlib_helper_defs_outside_smlib(self) -> None:
        forbidden = {"strip_nikud", "http_get_json", "http_post_json", "safe_slug", "_effective_learning_path"}
        smlib_dir = Path("scripts") / "smlib"
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT)
            if rel.parts[:2] == smlib_dir.parts:
                continue
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in forbidden:
                    bad.append(f"{rel}:{node.lineno} defines {node.name}() (use smlib instead)")
        self.assertEqual(bad, [], msg=f"Duplicate local helpers outside scripts/smlib/: {bad}")

    def test_no_raw_divine_name_replace_outside_smlib(self) -> None:
        smlib_norm = Path("scripts") / "smlib" / "hebrew_norm.py"
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT)
            if rel == smlib_norm or rel.parts[:2] == ("scripts", "smlib"):
                continue
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "replace"
                    and len(node.args) >= 2
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[1], ast.Constant)
                    and node.args[0].value in ("ה'", "ה׳")
                    and node.args[1].value == "יהוה"
                ):
                    bad.append(f"{rel}:{node.lineno}")
        self.assertEqual(bad, [], msg=f"Use smlib.hebrew_norm.expand_divine_name instead of raw .replace: {bad}")

    def test_option_c_blind_prep_calls_should_auto_accept_and_clis_support_all_shards(self) -> None:
        pbb_path = PIPELINE_SCRIPTS_DIR / "prepare_blind_batches.py"
        pbb_tree = ast.parse(pbb_path.read_text(encoding="utf-8"), filename=str(pbb_path))
        called_names = {
            node.func.id
            for node in ast.walk(pbb_tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        } | {
            node.func.attr
            for node in ast.walk(pbb_tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        self.assertIn("should_auto_accept", called_names)
        self.assertIn("score_citation", called_names)

        for cli_path in (SCRIPTS_DIR / "parallel_retriever.py", SCRIPTS_DIR / "temporal_selfref_resolver.py"):
            txt = cli_path.read_text(encoding="utf-8")
            self.assertIn("--all-shards", txt, msg=f"{cli_path.name} missing --all-shards opt-out flag")

    def test_no_partial_external_prefix_tuples_outside_works_registry(self) -> None:
        ext_prefixes = {
            "External:",
            "Wikisource:",
            "JewishBooks:",
            "Dicta:",
            "Otzaria:",
            "HebrewBooks:",
            "ChabadLibrary:",
            "Daat:",
            "BenYehuda:",
            "OpenSiddur:",
            "Tashma:",
            "Curated:",
        }
        reg_path = Path("scripts") / "smlib" / "works_registry.py"
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT)
            if rel == reg_path:
                continue
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
                    consts = {
                        elt.value for elt in node.elts if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                    }
                    hits = consts & ext_prefixes
                    if len(hits) >= 2:
                        bad.append(f"{rel}:{node.lineno} literal {sorted(hits)}")
        self.assertEqual(bad, [], msg=f"Use works_registry.is_external_ref/get_external_ref_prefixes: {bad}")

    def test_no_duplicate_taxonomy_dicts_outside_works_registry(self) -> None:
        court_keys = {"sochatchov", "kotzk", "peshischa", "gur", "izbica", "radzin"}
        stream_keys = {"sochatchov_avnei_nezer", "kotzk_gur_peshischa", "izhbitz_radzin_lublin", "classic_chassidus"}
        corpus_keys = {"tanach", "bavli", "yerushalmi", "mishnah_tosefta", "zohar_kabbalah", "chassidus_acharonim"}
        reg_path = Path("scripts") / "smlib" / "works_registry.py"
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT)
            if rel == reg_path:
                continue
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, ast.Dict):
                    str_keys = {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
                    has_str_label = any(
                        (isinstance(v, ast.Constant) and isinstance(v.value, str))
                        or (
                            isinstance(v, (ast.Tuple, ast.List))
                            and any(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in v.elts)
                        )
                        for v in node.values
                    )
                    if has_str_label and (
                        len(str_keys & court_keys) >= 3
                        or len(str_keys & stream_keys) >= 3
                        or len(str_keys & corpus_keys) >= 5
                    ):
                        bad.append(f"{rel}:{node.lineno} duplicates canonical taxonomy keys")
        self.assertEqual(bad, [], msg=f"Duplicate taxonomy dict literals outside works_registry.py: {bad}")

    def test_works_registry_no_upward_imports(self) -> None:
        reg_path = ROOT / "scripts" / "smlib" / "works_registry.py"
        tree = ast.parse(reg_path.read_text(encoding="utf-8"), filename=str(reg_path))
        forbidden_mods = {"hebrew_ref_data", "smlib.catalog", "catalog"}
        bad: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in forbidden_mods or alias.name.endswith(".catalog"):
                        bad.append(f"line {node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod in forbidden_mods or mod.endswith(".catalog"):
                    bad.append(f"line {node.lineno}: from {mod}")
                for alias in node.names:
                    if mod == "smlib" and alias.name == "catalog":
                        bad.append(f"line {node.lineno}: from smlib import catalog")
        self.assertEqual(bad, [], msg=f"Upward/circular imports in works_registry.py: {bad}")

    def test_no_forbidden_optional_strictness_or_bypass_cli_flags(self) -> None:
        forbidden_everywhere = {
            "--require-vague-pass",
            "--require-typo-pass",
            "--require-selfref-pass",
            "--require-obligations-discharged",
            "--no-log",
            "--ignore-learning",
            "--no-learning",
            "--no-strict-prefilter",
            "--skip-index",
            "--skip-links",
            "--skip-oral",
            "--skip-resolved-overrides",
            "--no-indexes",
            "--no-drop-redundant",
            "--no-analyze",
            "--no-checkpoint",
            "--include-c-pars",
            "--use-mlm",
            "--mlm-model",
            "--download-mlm",
            "--use-bertevot",
            "--use-linker-ner",
            "--crop-lines",
            "--vocalize-suggestions",
            "--use-embeddings",
            "--no-zohar",
            "--scope-to-run",
            "--force-replay",
            "--strict-targets",
            "--strict-maamar-ids",
            "--require-embeddings",
            "--recheck-curated",
            "--all-hyde",
            "--include-existing-collective",
            "--collective-only",
            "--sweep",
        }
        eval_rel = Path("scripts") / "eval_parallel_recall.py"
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT)
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "add_argument"
                ):
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            flag = arg.value.strip()
                            if flag in forbidden_everywhere or (flag == "--no-dense" and rel != eval_rel):
                                bad.append(f"{rel}:{node.lineno} defines forbidden optional CLI flag {flag!r}")
        self.assertEqual(bad, [], msg=f"Forbidden optional strictness/bypass CLI flags found: {bad}")

    def test_no_raw_verdict_dict_lookups_in_verdict_consumers(self) -> None:
        verdict_keys = {
            "verdict",
            "accepted",
            "is_match",
            "blind_id",
            "confidence",
            "notes",
            "src_claim_he",
            "tgt_claim_he",
            "mode",
            "status",
            "verified_girsa_variant",
            "girsa_variant_note_he",
            "corrected_he",
            "issue_type",
        }
        verdict_vars = {"v", "vrd", "verdict", "verdict_obj", "verdict_row", "v_obj", "vrow", "b_verdict"}
        targets = (
            SCRIPTS_DIR / "validate_batch.py",
            SCRIPTS_DIR / "merge_extracted_citations.py",
            SCRIPTS_DIR / "merge_vague_citations.py",
            SCRIPTS_DIR / "authority_cue_scanner.py",
            SCRIPTS_DIR / "parallel_retriever.py",
            SCRIPTS_DIR / "temporal_selfref_resolver.py",
            SCRIPTS_DIR / "detect_typos.py",
            SCRIPTS_DIR / "resolve_unresolved_citations.py",
            PIPELINE_SCRIPTS_DIR / "assemble_and_merge.py",
            PIPELINE_SCRIPTS_DIR / "verify_stage_outputs.py",
        )
        bad: list[str] = []
        for p in targets:
            rel = p.relative_to(ROOT)
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Subscript)
                    and isinstance(node.value, ast.Name)
                    and node.value.id in verdict_vars
                    and isinstance(node.slice, ast.Constant)
                    and node.slice.value in verdict_keys
                ):
                    bad.append(f"{rel}:{node.lineno} {node.value.id}[{node.slice.value!r}]")
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in verdict_vars
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value in verdict_keys
                ):
                    bad.append(f"{rel}:{node.lineno} {node.func.value.id}.get({node.args[0].value!r})")
        self.assertEqual(bad, [], msg=f"Use typed smlib.schemas models instead of raw verdict dicts: {bad}")

    def test_no_optional_none_dependency_params(self) -> None:
        required_dep_names = {
            "sqlite_cur",
            "sqlite_conn",
            "con",
            "audits_by_id",
            "audits_doc",
            "lic_resolver",
            "resolver",
            "confirmed_oral_uids",
            "ctx",
            "store",
            "ctx_overrides",
            "shingle_index",
            "contextual_overrides",
            "idf_cache",
            "registry_doc",
            "extra_audits",
            "matcher",
        }
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT)
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = node.args
                    pos = list(args.posonlyargs) + list(args.args)
                    defs = list(args.defaults)
                    offset = len(pos) - len(defs)
                    for i, default in enumerate(defs):
                        arg = pos[offset + i]
                        if (
                            arg.arg in required_dep_names
                            and isinstance(default, ast.Constant)
                            and default.value is None
                        ):
                            bad.append(f"{rel}:{node.lineno} {node.name}({arg.arg}=None)")
                    for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
                        if (
                            arg.arg in required_dep_names
                            and isinstance(default, ast.Constant)
                            and default.value is None
                        ):
                            bad.append(f"{rel}:{node.lineno} {node.name}(*, {arg.arg}=None)")
        self.assertEqual(bad, [], msg=f"Optional dependency=None defaults forbidden: {bad}")

    def test_no_hardcoded_zone_cues_or_branch_chains_in_citation_zone_matcher(self) -> None:
        czm_path = SCRIPTS_DIR / "citation_zone_matcher.py"
        tree = ast.parse(czm_path.read_text(encoding="utf-8"), filename=str(czm_path))
        bad_consts: list[str] = []
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name) and (tgt.id.endswith("_CUES") or tgt.id == "ALL_CUE_SETS"):
                        bad_consts.append(f"{tgt.id} (line {stmt.lineno})")
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                if stmt.target.id.endswith("_CUES") or stmt.target.id == "ALL_CUE_SETS":
                    bad_consts.append(f"{stmt.target.id} (line {stmt.lineno})")
        self.assertEqual(bad_consts, [], msg=f"Hardcoded zone cue constants remain: {bad_consts}")

        def _is_zone_kind_cmp(test_node: ast.expr) -> bool:
            for sub in ast.walk(test_node):
                if isinstance(sub, ast.Compare) and isinstance(sub.left, ast.Name):
                    if sub.left.id in {"z_kind", "zone_kind", "zone_id"}:
                        return True
            return False

        bad_chains: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.If):
                cur: ast.If | None = node
                branch_count = 0
                while cur is not None and _is_zone_kind_cmp(cur.test):
                    branch_count += 1
                    cur = cur.orelse[0] if len(cur.orelse) == 1 and isinstance(cur.orelse[0], ast.If) else None
                if branch_count >= 4:
                    bad_chains.append(f"line {node.lineno}: {branch_count}-branch z_kind dispatch")
        self.assertEqual(bad_chains, [], msg=f"Hardcoded zone dispatch chains found: {bad_chains}")

    def test_sqlite_corpus_commits_bump_corpus_epoch(self) -> None:
        # Allowed .commit() helpers that do not mutate corpus content rows:
        # - smlib/io.py: DDL index / ANALYZE / WAL optimization helpers
        # - semantic_embeddings.py: derived embedding & rerank cache writers
        allow_modules = {
            Path("scripts") / "smlib" / "io.py",
            Path("scripts") / "semantic_embeddings.py",
        }
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT)
            if rel in allow_modules:
                continue
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    has_commit = False
                    has_bump = False
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call):
                            if isinstance(sub.func, ast.Attribute) and sub.func.attr == "commit":
                                has_commit = True
                            if (isinstance(sub.func, ast.Name) and sub.func.id == "bump_sqlite_corpus_epoch") or (
                                isinstance(sub.func, ast.Attribute) and sub.func.attr == "bump_sqlite_corpus_epoch"
                            ):
                                has_bump = True
                    if has_commit and not has_bump:
                        bad.append(f"{rel}:{node.lineno} {node.name}")
        self.assertEqual(bad, [], msg=f"Corpus SQLite commit() without bump_sqlite_corpus_epoch(): {bad}")

    def test_no_proclitic_stem_enumerations_or_inline_char_sets(self) -> None:
        # Audited finite orthographic, RT, grammatical-stopword, and geresh tables; any NEW table must stay prefix-free.
        allowed_enumerated_symbols = {
            ("scripts/citation_chain_builder.py", "_TRIVIAL_DIYUK_WORDS"),
            ("scripts/detect_typos.py", "CITATION_CUE_STOPWORDS"),
            ("scripts/detect_typos.py", "LEGITIMATE_REDUPLICATIONS"),
            ("scripts/detect_typos.py", "_BIBLIO_CUE_PRECEDERS"),
            ("scripts/detect_typos.py", "find_nikud_homograph_anomalies()"),
            ("scripts/fetch_vague_sefaria_candidates.py", "GENERIC_CUE_WORDS"),
            ("scripts/rashei_tevos_resolver.py", "DEFINITE_ENTRIES"),
            ("scripts/rashei_tevos_resolver.py", "NOUN_ENTRIES"),
            ("scripts/rashei_tevos_resolver.py", "CLAUSE_BASE"),
            ("scripts/rashei_tevos_resolver.py", "POLYSEMOUS_OPTIONS"),
            ("scripts/rashei_tevos_resolver.py", "STRUCTURAL_CHAPTERS"),
            ("scripts/smlib/citation_matcher.py", "_PRE_CUE_MARKERS"),
            ("scripts/smlib/citation_matcher.py", "_INTRO_STRIP_WORDS"),
            ("scripts/smlib/collective_motifs.py", "_MOTIF_GENERIC_STEMS"),
            ("scripts/smlib/hebrew_norm.py", "aram_only"),
        }
        proclitic_chars = set("הובכלמשד")
        bad_inline: list[str] = []
        bad_enums: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            src = p.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(p))
            except SyntaxError:
                tree = compile(src, str(p), "exec", flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            parents = {id(ch): par for par in ast.walk(tree) for ch in ast.iter_child_nodes(par)}

            for node in ast.walk(tree):
                if rel != "scripts/smlib/hebrew_norm.py" and isinstance(node, ast.Compare):
                    if any(isinstance(op, ast.In) for op in node.ops):
                        for cmp in node.comparators:
                            if (
                                isinstance(cmp, ast.Constant)
                                and isinstance(cmp.value, str)
                                and len(cmp.value) >= 4
                                and set(cmp.value) <= proclitic_chars
                            ):
                                bad_inline.append(f"{rel}:{node.lineno} inline proclitic set {cmp.value!r}")

                strs: list[str] = []
                if isinstance(node, (ast.Set, ast.Tuple, ast.List)):
                    strs = [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                elif isinstance(node, ast.Dict):
                    strs = [k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                heb = [s for s in strs if len(s) >= 3 and re.search(r"[\u05D0-\u05EA]", s)]
                if len(heb) < 6:
                    continue
                hset = set(heb)
                pairs = [
                    (s, s[k:])
                    for s in hset
                    for k in (1, 2)
                    if len(s) - k >= 3 and is_valid_proclitic_prefix(s[:k]) and s[k:] in hset
                ]
                if len(pairs) >= 3:
                    cur: ast.AST | None = node
                    sym = "<expr>"
                    while cur is not None:
                        if isinstance(cur, ast.Assign) and cur.targets and isinstance(cur.targets[0], ast.Name):
                            sym = cur.targets[0].id
                            break
                        if isinstance(cur, ast.AnnAssign) and isinstance(cur.target, ast.Name):
                            sym = cur.target.id
                            break
                        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            sym = f"{cur.name}()"
                            break
                        cur = parents.get(id(cur))
                    if (rel, sym) not in allowed_enumerated_symbols:
                        bad_enums.append(f"{rel}:{getattr(node, 'lineno', 0)} {sym} ({len(pairs)} pairs: {pairs[:3]})")

        self.assertEqual(bad_inline, [], msg=f"Use smlib.hebrew_norm.strip_proclitics instead: {bad_inline}")
        self.assertEqual(
            bad_enums, [], msg=f"Store prefix-free stems + match via smlib.hebrew_norm instead: {bad_enums}"
        )

    def test_schemas_models_enforce_extra_forbid(self) -> None:
        extensible_allowed = {
            "_StrictSchemaModel",
            "_ExtensibleSchemaModel",
            "InternalBlindKeyEntry",
            "AuditRecordEvaluation",
            "AuditRecord",
        }
        bad: list[str] = []
        for name, obj in vars(sm_schemas).items():
            if isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel:
                if name in extensible_allowed:
                    continue
                if obj.model_config.get("extra") != "forbid":
                    bad.append(f"{name}: extra={obj.model_config.get('extra')!r}")
        self.assertEqual(bad, [], msg=f"All worker/domain schemas in smlib.schemas must forbid extra fields: {bad}")

    def test_smlib_no_unexpected_upward_script_imports(self) -> None:
        top_script_mods = {p.stem for p in SCRIPTS_DIR.glob("*.py")}
        # Recorded orchestration bridges only; smlib must never import top-level scripts like hebrew_ref_data.
        allowed_bridges = {
            "build_beit_midrash_graph",
            "citation_highlighter",
            "hebrew_ref_resolver",
            "source_license_resolver",
            "unresolved_sources_store",
        }
        bad: list[str] = []
        for p in sorted((SCRIPTS_DIR / "smlib").glob("*.py")):
            rel = p.relative_to(ROOT).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name in top_script_mods and alias.name not in allowed_bridges:
                            bad.append(f"{rel}:{node.lineno} import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    mod = node.module or ""
                    if mod in top_script_mods and mod not in allowed_bridges:
                        bad.append(f"{rel}:{node.lineno} from {mod}")
        self.assertEqual(bad, [], msg=f"Unexpected upward imports from scripts/ into scripts/smlib/: {bad}")

    def test_no_wildcard_imports(self) -> None:
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
                    bad.append(f"{rel}:{node.lineno} from {node.module} import *")
        self.assertEqual(bad, [], msg=f"Wildcard imports forbidden: {bad}")

    def test_no_legacy_diacritic_regex_outside_hebrew_text(self) -> None:
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            if rel == "scripts/smlib/hebrew_text.py":
                continue
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if r"\u0591-\u05c7" in node.value.lower():
                        bad.append(f"{rel}:{node.lineno}")
        self.assertEqual(bad, [], msg=f"Use smlib.hebrew_text.DIACRITICS_RE instead of \\u0591-\\u05C7: {bad}")

    def test_no_silent_broad_exception_swallow(self) -> None:
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_broad = node.type is None or (
                        isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
                    )
                    if is_broad and len(node.body) == 1 and isinstance(node.body[0], (ast.Pass, ast.Continue)):
                        bad.append(f"{rel}:{node.lineno}")
        self.assertEqual(bad, [], msg=f"Never silently pass/continue on Exception/BaseException: {bad}")

    def test_no_eager_module_path_defaults(self) -> None:
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    defs = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
                    for d in defs:
                        if (
                            isinstance(d, ast.Name)
                            and d.id.isupper()
                            and (d.id.endswith(("_PATH", "_DIR", "_FILE", "_ROOT")) or "DIR" in d.id or "PATH" in d.id)
                        ):
                            bad.append(f"{rel}:{node.lineno} {node.name} default={d.id}")
        self.assertEqual(bad, [], msg=f"Use Path | None = None instead of eager module path defaults: {bad}")

    def test_no_unchunked_dynamic_sql_in_queries(self) -> None:
        # Statically bounded small enums/slices allowed outside chunk loops.
        allowed_bounded_in_funcs = {
            ("scripts/build_external_cocitations.py", "run_ner_cocitation_mining"),  # 4 priority_streams
            ("scripts/parallel_retriever.py", "_score_calendar_anchored_channel"),  # 5 target_streams
            ("scripts/parallel_retriever.py", "_score_topic_graph_channel"),  # <=25 topics
            ("scripts/repair_nikud_and_homographs.py", "build_tanach_shingle_index"),  # fixed category tuple
            ("scripts/semantic_embeddings.py", "_group_section_bounded_passages"),  # 2 sibling refs
            ("scripts/semantic_embeddings.py", "_open_dense_cursor"),  # <=3 table names
            ("scripts/smlib/topic_matcher.py", "expand_sefaria_topics_for_refs"),  # <=12 seeds & chunked 60
        }
        dynamic_in_re = re.compile(r"\bIN\s*\(\s*\{\}\s*\)", re.IGNORECASE)
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            parents = {id(ch): par for par in ast.walk(tree) for ch in ast.iter_child_nodes(par)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute":
                    if not node.args or not isinstance(node.args[0], ast.JoinedStr):
                        continue
                    tmpl = "".join(
                        v.value
                        if (isinstance(v, ast.Constant) and isinstance(v.value, str))
                        else ("{}" if isinstance(v, ast.FormattedValue) else "")
                        for v in node.args[0].values
                    )
                    if not dynamic_in_re.search(tmpl):
                        continue
                    cur: ast.AST | None = node
                    enclosing_fn = "<module>"
                    in_range_loop = False
                    while cur is not None:
                        if isinstance(cur, ast.For) and isinstance(cur.iter, ast.Call):
                            if isinstance(cur.iter.func, ast.Name) and cur.iter.func.id == "range":
                                in_range_loop = True
                        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            enclosing_fn = cur.name
                            break
                        cur = parents.get(id(cur))
                    if not in_range_loop and (rel, enclosing_fn) not in allowed_bounded_in_funcs:
                        bad.append(f"{rel}:{node.lineno} {enclosing_fn}")
        self.assertEqual(bad, [], msg=f"Chunk SQL IN clauses in <=500-item batches: {bad}")

    def test_no_raw_range_plan_maamarim_dict_lookups(self) -> None:
        """Ban ad-hoc string-keyed `plan.get('maamarim')` / `plan['maamarim']` lookups on range_plan.json."""
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            src = p.read_text(encoding="utf-8")
            if "range_plan.json" not in src:
                continue
            tree = ast.parse(src, filename=str(p))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value in ("maamarim", "targets")
                    and isinstance(node.func.value, ast.Name)
                    and "plan" in node.func.value.id.lower()
                ):
                    bad.append(f"{rel}:{node.lineno} {node.func.value.id}.get({node.args[0].value!r})")
                elif (
                    isinstance(node, ast.Subscript)
                    and isinstance(node.slice, ast.Constant)
                    and node.slice.value in ("maamarim", "targets")
                    and isinstance(node.value, ast.Name)
                    and "plan" in node.value.id.lower()
                ):
                    bad.append(f"{rel}:{node.lineno} {node.value.id}[{node.slice.value!r}]")
        self.assertEqual(
            bad,
            [],
            msg=f"Use typed smlib.schemas.load_range_plan / resolve_run_scope instead of raw plan['maamarim']: {bad}",
        )

    def test_no_unlocked_adaptive_learning_save_in_production(self) -> None:
        """Every production writer to AdaptiveLearningStore must use locked_update() instead of load()+save()."""
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            if rel == "scripts/smlib/adaptive_learning.py":
                continue
            src = p.read_text(encoding="utf-8")
            if "AdaptiveLearningStore" not in src:
                continue
            tree = ast.parse(src, filename=str(p))
            store_vars: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    val = node.value
                    if isinstance(val, ast.Call):
                        fn_name = ""
                        if isinstance(val.func, ast.Name):
                            fn_name = val.func.id
                        elif isinstance(val.func, ast.Attribute):
                            fn_name = val.func.attr
                        if fn_name in (
                            "AdaptiveLearningStore",
                            "load",
                            "load_learning_store",
                            "get_cached_learning_store",
                        ):
                            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                            for t in targets:
                                if isinstance(t, ast.Name):
                                    store_vars.add(t.id)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "save"
                    and not node.args
                    and isinstance(node.func.value, ast.Name)
                    and ("store" in node.func.value.id.lower() or node.func.value.id in store_vars)
                ):
                    bad.append(f"{rel}:{node.lineno} {node.func.value.id}.save()")
        self.assertEqual(bad, [], msg=f"Use AdaptiveLearningStore.locked_update() instead of store.save(): {bad}")

    def test_no_non_rowid_fts5_joins(self) -> None:
        """External-content FTS5 joins must join on `rowid = f.rowid`, not text primary keys."""
        pat = re.compile(
            r"FROM\s+(?:segments_fts|external_segments_fts|shem_mishmuel_corpus_fts)\s+f\s+"
            r"JOIN\s+(?:segments|external_segments|shem_mishmuel_corpus)\s+\w+\s+"
            r"ON\s+\w+\.(?:sefaria_ref|ext_ref|unit_ref)\s*=\s*f\.",
            re.IGNORECASE | re.DOTALL,
        )
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            src = p.read_text(encoding="utf-8")
            for m in pat.finditer(src):
                lineno = src[: m.start()].count("\n") + 1
                bad.append(f"{rel}:{lineno}")
        self.assertEqual(bad, [], msg=f"Join external-content FTS5 tables via rowid = f.rowid: {bad}")

    def test_no_duplicate_enforce_exact_consonants_definition(self) -> None:
        """enforce_exact_consonants must be defined solely in scripts/smlib/hebrew_text.py."""
        defs: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name == "enforce_exact_consonants":
                    defs.append(rel)
        self.assertEqual(defs, ["scripts/smlib/hebrew_text.py"])

    def test_no_hardcoded_provider_sets_outside_works_registry(self) -> None:
        """Provider allowlists must be projected from smlib.works_registry instead of hardcoded sets."""
        provider_tokens = {
            "sefaria",
            "wikisource_he",
            "dicta_library",
            "otzaria",
            "hebrewbooks",
            "chabad_org",
            "jewishbooks",
            "daat",
            "benyehuda",
        }
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            if rel in ("scripts/smlib/works_registry.py", "scripts/source_license_resolver.py"):
                continue
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Set, ast.Tuple, ast.List)):
                    strs = {e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
                    if len(strs & provider_tokens) >= 4:
                        bad.append(f"{rel}:{node.lineno} ({sorted(strs & provider_tokens)[:5]})")
        self.assertEqual(
            bad,
            [],
            msg=f"Project provider enums from get_works_registry().get_valid_providers() instead: {bad}",
        )

    def test_no_duplicate_ssot_helpers_outside_smlib(self) -> None:
        """Canonical smlib helpers must not be re-implemented (>6 statements) outside their owning module."""
        owners = {
            "rebuild_sources_index": "scripts/smlib/corpus_commit.py",
            "is_valid_unpointed_he": "scripts/smlib/hebrew_text.py",
            "clean_for_blind_llm": "scripts/smlib/blind.py",
            "summarize_schema_nodes": "scripts/smlib/sefaria_client.py",
        }
        bad: list[str] = []
        for p in self._active_py_files():
            rel = p.relative_to(ROOT).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in owners:
                    if rel == owners[node.name]:
                        continue
                    # Allow thin backward-compatible delegating shims (<= 6 body statements), ban full clones.
                    if len(node.body) > 6:
                        bad.append(f"{rel}:{node.lineno} def {node.name}() ({len(node.body)} stmts)")
        self.assertEqual(
            bad,
            [],
            msg=f"Import SSOT helper from smlib instead of re-implementing it: {bad}",
        )

    def test_all_adaptive_learning_pipelines_have_active_callers(self) -> None:
        """Every pipeline declared in smlib.adaptive_learning.PIPELINE_POLICIES must have active callers."""
        from smlib.adaptive_learning import PIPELINE_POLICIES

        al_path = SCRIPTS_DIR / "smlib" / "adaptive_learning.py"
        al_tree = ast.parse(al_path.read_text(encoding="utf-8"), filename=str(al_path))
        pipeline_helper_methods: dict[str, set[str]] = {p: set() for p in PIPELINE_POLICIES}
        for node in ast.walk(al_tree):
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                lits = {
                    sub.value for sub in ast.walk(node) if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
                }
                for pname in PIPELINE_POLICIES:
                    if pname in lits:
                        pipeline_helper_methods[pname].add(node.name)

        non_al_sources = "\n".join(
            p.read_text(encoding="utf-8")
            for p in self._active_py_files()
            if p.relative_to(ROOT).as_posix() != "scripts/smlib/adaptive_learning.py"
        )
        dead: list[str] = []
        for pname in sorted(PIPELINE_POLICIES):
            quoted = f'"{pname}"' in non_al_sources or f"'{pname}'" in non_al_sources
            via_helper = any(f"{fn}(" in non_al_sources for fn in pipeline_helper_methods[pname])
            if not (quoted or via_helper):
                dead.append(pname)
        self.assertEqual(
            dead,
            [],
            msg=f"AdaptiveLearningStore pipelines with zero active callers: {dead}",
        )

    def test_zero_javascript_files_and_strict_tsconfig_no_emit(self) -> None:
        """Enforce the repository-wide Zero-JavaScript & strict 4-project TypeScript policy."""
        ignored_dirs = {
            ".git",
            ".githooks",
            "node_modules",
            "dist",
            "playwright-report",
            "test-results",
            ".venv",
            "data",
            "local_db",
            "__pycache__",
            ".pytest_cache",
            ".ruff_cache",
            ".mypy_cache",
            ".hypothesis",
        }
        forbidden_exts = (".js", ".mjs", ".cjs", ".jsx")

        def _walk(curr: Path, hits: list[str]) -> None:
            for entry in sorted(curr.iterdir(), key=lambda p: p.name):
                if entry.name in ignored_dirs:
                    continue
                if entry.is_dir():
                    _walk(entry, hits)
                elif entry.is_file() and entry.name.lower().endswith(forbidden_exts):
                    hits.append(entry.relative_to(ROOT).as_posix())

        js_files: list[str] = []
        _walk(ROOT, js_files)
        self.assertEqual(
            js_files,
            [],
            msg=f"JavaScript files (.js/.mjs/.cjs/.jsx) are banned; migrate to strict .ts/.tsx: {js_files}",
        )

        tsconfig_paths = sorted(ROOT.glob("tsconfig*.json"))
        self.assertGreaterEqual(len(tsconfig_paths), 4)
        for cfg_path in tsconfig_paths:
            raw_no_comments = re.sub(r"^\s*//.*$", "", cfg_path.read_text(encoding="utf-8"), flags=re.MULTILINE)
            parsed = json.loads(raw_no_comments)
            opts = parsed.get("compilerOptions", {})
            self.assertNotEqual(opts.get("allowJs"), True, msg=f"{cfg_path.name} must not enable allowJs")
            self.assertNotEqual(opts.get("checkJs"), True, msg=f"{cfg_path.name} must not enable checkJs")
            self.assertNotEqual(opts.get("noEmit"), False, msg=f"{cfg_path.name} must not disable noEmit")
            self.assertNotEqual(opts.get("strict"), False, msg=f"{cfg_path.name} must not disable strict")
            if "extends" not in parsed:
                self.assertIs(opts.get("noEmit"), True, msg=f"{cfg_path.name} must set noEmit: true")
                self.assertIs(opts.get("strict"), True, msg=f"{cfg_path.name} must set strict: true")

        check_script = ROOT / "scripts" / "check-no-js.ts"
        self.assertTrue(check_script.is_file(), msg="Missing scripts/check-no-js.ts")

        pkg_doc = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        pkg_scripts = pkg_doc.get("scripts", {})
        self.assertIn("check:no-js", pkg_scripts)
        self.assertIn("check:no-js", pkg_scripts.get("check", ""))

        ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("npm run check:no-js", ci_yml)

        eslint_cfg = (ROOT / "eslint.config.ts").read_text(encoding="utf-8")
        self.assertIn("shem-mishmuel/ban-javascript-files", eslint_cfg)

    def test_all_adaptive_pattern_seed_groups_compile_and_have_consumers(self) -> None:
        """Every declarative pattern group in adaptive_patterns_seed.json must compile and have active consumers."""
        from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk, load_pattern_seed_registry

        seed_reg = load_pattern_seed_registry().patterns
        self.assertGreaterEqual(len(seed_reg), 26)
        combined_src = "\n".join(p.read_text(encoding="utf-8") for p in self._active_py_files())
        unused: list[str] = []
        for pid in sorted(seed_reg):
            rx = load_compiled_adaptive_regex_from_disk(pid)
            self.assertIsNotNone(rx.pattern)
            if f'"{pid}"' not in combined_src and f"'{pid}'" not in combined_src:
                unused.append(pid)
        self.assertEqual(unused, [], msg=f"Unused adaptive_patterns_seed.json groups: {unused}")

    def test_untyped_dict_str_any_ratchet(self) -> None:
        """Ratchet untyped dict[str, Any] and list[Any] annotations across active Python modules downward."""
        active = self._active_py_files()
        total_dict = sum(p.read_text(encoding="utf-8").count("dict[str, Any]") for p in active)
        self.assertLessEqual(
            total_dict,
            1057,
            msg=f"dict[str, Any] count ({total_dict}) exceeded ratchet ceiling 1057; prefer Pydantic models or TypedDict/JsonObject in smlib.schemas",
        )
        total_list = sum(p.read_text(encoding="utf-8").count("list[Any]") for p in active)
        self.assertLessEqual(
            total_list,
            33,
            msg=f"list[Any] count ({total_list}) exceeded ratchet ceiling 33; prefer typed sequences or Pydantic models",
        )

    def test_exhaustive_python_script_classification(self) -> None:
        """100% of active Python files outside scripts/smlib/ and scripts/legacy/ must be classified."""
        from smlib.pipeline_manifest import (
            MANUAL_UTILITIES,
            SHARED_LIBRARY_MODULES,
            validate_script_classification,
        )

        self.assertEqual(validate_script_classification(repo_root=ROOT), [])
        self.assertGreaterEqual(len(MANUAL_UTILITIES), 17)
        self.assertGreaterEqual(len(SHARED_LIBRARY_MODULES), 15)
        for spec in MANUAL_UTILITIES:
            self.assertTrue(
                (ROOT / spec.entrypoint).is_file(),
                msg=f"Missing manual utility entrypoint on disk: {spec.entrypoint}",
            )

    def test_no_import_meta_glob_on_data_or_monolithic_sources_in_web(self) -> None:
        """Frontend code under web/ must never bundle /data/**/*.json via import.meta.glob or fetch monolithic sources.json."""
        web_dir = ROOT / "web"
        offenders: list[str] = []
        for ts_path in sorted(web_dir.rglob("*")):
            if not ts_path.is_file() or ts_path.suffix not in {".ts", ".tsx"}:
                continue
            rel = ts_path.relative_to(ROOT).as_posix()
            text = ts_path.read_text(encoding="utf-8")
            if "import.meta.glob" in text and "data" in text:
                offenders.append(f"{rel}: uses import.meta.glob on data/")
            if "indexes/sources.json" in text and rel != "web/hashed-url-registry.ts":
                offenders.append(f"{rel}: references monolithic indexes/sources.json")
        self.assertEqual(offenders, [], msg=f"Static corpus delivery guard violations: {offenders}")

    def test_all_web_fetches_and_index_html_assets_use_hashed_url_registry(self) -> None:
        """All browser fetch() calls must go through web/hashed-fetch.ts and all index.html/webmanifest static URLs must be registered."""
        web_dir = ROOT / "web"
        registry_text = (web_dir / "hashed-url-registry.ts").read_text(encoding="utf-8")
        allowed_raw_fetch_files = {
            "web/hashed-fetch.ts",
            "web/sw/sw.ts",
        }
        raw_fetch_call_re = re.compile(r"(?<![.\w$])fetch\s*\(|\b(?:window|globalThis|self)\s*\.\s*fetch\b")
        fetch_offenders: list[str] = []
        for ts_path in sorted(web_dir.rglob("*")):
            if not ts_path.is_file() or ts_path.suffix not in {".ts", ".tsx"}:
                continue
            rel = ts_path.relative_to(ROOT).as_posix()
            if rel in allowed_raw_fetch_files:
                continue
            # Strip comments before scanning so docstrings mentioning `fetch()` do not false-positive
            stripped = _strip_ts_comments(ts_path.read_text(encoding="utf-8"))
            if raw_fetch_call_re.search(stripped):
                fetch_offenders.append(rel)
        self.assertEqual(
            fetch_offenders,
            [],
            msg=f"Direct raw fetch() banned outside web/hashed-fetch.ts and web/sw/sw.ts: {fetch_offenders}",
        )

        index_html = (ROOT / "index.html").read_text(encoding="utf-8")
        vite_bundled_source_entries = {"/web/styles.css", "/web/src/main.tsx"}
        unregistered_html_assets: list[str] = []
        checked_html_assets: list[str] = []
        for m in re.finditer(
            r'(?:href|src|content)=["\'](?:https://shem-mishmuel\.slaks\.net)?(/[^"\']+)["\']',
            index_html,
        ):
            asset_path = m.group(1).split("?", 1)[0]
            if asset_path == "/" or asset_path in vite_bundled_source_entries:
                continue
            checked_html_assets.append(asset_path)
            if f'"{asset_path}"' not in registry_text:
                unregistered_html_assets.append(asset_path)
        self.assertGreaterEqual(
            len(checked_html_assets),
            6,
            msg=f"Expected >= 6 non-Vite-bundled static asset refs in index.html, got {checked_html_assets}",
        )
        webmanifest = json.loads((ROOT / "public" / "site.webmanifest").read_text(encoding="utf-8"))
        for icon in webmanifest.get("icons", []):
            icon_src = str(icon.get("src", "")).split("?", 1)[0]
            if icon_src and f'"{icon_src}"' not in registry_text:
                unregistered_html_assets.append(f"site.webmanifest:{icon_src}")
        self.assertEqual(
            unregistered_html_assets,
            [],
            msg=f"Static URLs in index.html / site.webmanifest missing from web/hashed-url-registry.ts: {unregistered_html_assets}",
        )

    def test_scale_budgets_rules_valid_and_documented_in_skills(self) -> None:
        """Every ScaleBudgetRule must pass against live repo data and be explicitly documented in .agents/skills/."""
        from smlib.scale_budgets import SCALE_BUDGET_RULES, evaluate_scale_budgets

        self.assertGreaterEqual(len(SCALE_BUDGET_RULES), 10)
        report = evaluate_scale_budgets(repo_root=ROOT, include_build_outputs=False)
        self.assertEqual(
            len(report.exceeded),
            0,
            msg=f"Live corpus violated hard scale budget: {[e.budget_id for e in report.exceeded]}",
        )

        skills_text = "\n".join(
            md.read_text(encoding="utf-8") for md in sorted((ROOT / ".agents" / "skills").rglob("SKILL.md"))
        )
        missing_in_skills: list[str] = []
        missing_skill_files: list[str] = []
        for rule in SCALE_BUDGET_RULES:
            skill_rel = rule.remediation_skill.split("#", 1)[0]
            if not (ROOT / skill_rel).is_file():
                missing_skill_files.append(f"{rule.budget_id} -> {rule.remediation_skill}")
            if rule.budget_id not in skills_text:
                missing_in_skills.append(rule.budget_id)

        self.assertEqual(missing_skill_files, [], msg=f"Missing remediation_skill files: {missing_skill_files}")
        self.assertEqual(
            missing_in_skills,
            [],
            msg=f"ScaleBudgetRule IDs missing from .agents/skills/**/SKILL.md: {missing_in_skills}",
        )

    def test_pipeline_stages_never_mutate_gold_overrides(self) -> None:
        """PIPELINE_STAGES entrypoints must treat data/gold_overrides.json as strictly read-only."""
        from smlib.pipeline_manifest import PIPELINE_STAGES

        offenders: list[str] = []
        seen_eps: set[str] = set()
        for st in PIPELINE_STAGES:
            if st.entrypoint in seen_eps:
                continue
            seen_eps.add(st.entrypoint)
            ep_path = ROOT / st.entrypoint
            if not ep_path.is_file():
                continue
            src = ep_path.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=st.entrypoint)
            aliased_writers: set[str] = {"write_gold_overrides_manual"}
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("gold_overrides"):
                    for alias in node.names:
                        if alias.name == "write_gold_overrides_manual":
                            aliased_writers.add(alias.asname or alias.name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn_txt = ast.unparse(node.func)
                    if any(aw in fn_txt for aw in aliased_writers):
                        offenders.append(f"{st.entrypoint}:{node.lineno} calls {fn_txt}")
                    elif any(
                        w in fn_txt
                        for w in ("atomic_write_json", "atomic_write_text", "write_text", "write_bytes", "open")
                    ):
                        call_args_txt = " ".join(
                            [*(ast.unparse(a) for a in node.args), *(ast.unparse(kw) for kw in node.keywords)]
                        )
                        if ("gold_overrides" in call_args_txt or "GOLD_OVERRIDES_PATH" in call_args_txt) and not (
                            fn_txt == "open" and "'w'" not in call_args_txt and '"w"' not in call_args_txt
                        ):
                            offenders.append(f"{st.entrypoint}:{node.lineno} writes gold_overrides via {fn_txt}")
        self.assertEqual(
            offenders,
            [],
            msg=f"PIPELINE_STAGES are forbidden from mutating data/gold_overrides.json: {offenders}",
        )

    def test_zero_raw_nul_bytes_in_source_and_docs(self) -> None:
        """Forbid literal NUL (0x00) bytes in source, stylesheet, config, and documentation files."""
        ignored_dirs = {
            ".git",
            "node_modules",
            "dist",
            "playwright-report",
            "test-results",
            ".venv",
            "data",
            "local_db",
            "__pycache__",
            ".pytest_cache",
            ".ruff_cache",
            ".mypy_cache",
            ".hypothesis",
        }
        checked_suffixes = {".ts", ".tsx", ".css", ".py", ".md", ".html", ".json"}
        offenders: list[str] = []

        def _walk(curr: Path) -> None:
            for entry in sorted(curr.iterdir(), key=lambda p: p.name):
                if entry.name in ignored_dirs:
                    continue
                if entry.is_dir():
                    _walk(entry)
                elif entry.is_file() and entry.suffix in checked_suffixes and b"\x00" in entry.read_bytes():
                    offenders.append(entry.relative_to(ROOT).as_posix())

        _walk(ROOT)
        self.assertEqual(offenders, [], msg=f"Raw NUL (0x00) bytes found (use \\u0000 escape instead): {offenders}")

    def test_typescript_ssot_no_duplicate_hebrew_or_ui_primitives(self) -> None:
        """Enforce single canonical TypeScript SSOT definitions across web/, scripts/*.ts, and tests/."""
        ts_files = sorted(
            [
                *(ROOT / "web").rglob("*.ts"),
                *(ROOT / "web").rglob("*.tsx"),
                *(ROOT / "scripts").glob("*.ts"),
                *(ROOT / "tests" / "js").rglob("*.ts"),
                *(ROOT / "tests" / "ui").rglob("*.ts"),
            ]
        )
        self.assertGreaterEqual(len(ts_files), 150)

        mark_range_re = re.compile(
            r"\\u0591-\\u05[0-9a-f]{2}|0x0591\b|[\u0591-\u05bd]-[\u0591-\u05c7]",
            re.IGNORECASE,
        )
        allowed_mark_range_files = {"web/hebrew-text.ts", "tests/js/hebrew-text-ssot.test.ts"}
        ssot_owners = {
            "stripNikud": "web/hebrew-text.ts",
            "stripHebrewDiacritics": "web/hebrew-text.ts",
            "isHebrewCombiningMarkCode": "web/hebrew-text.ts",
            "isHebrewCombiningMark": "web/hebrew-text.ts",
            "hasHebrewCombiningMarks": "web/hebrew-text.ts",
            "buildRawToPointedMap": "web/hebrew-text.ts",
            "isValidProcliticPrefix": "web/hebrew-text.ts",
            "normalizeHebrewQuotes": "web/hebrew-text.ts",
            "foldFinalHebrewLetters": "web/hebrew-text.ts",
            "hebrewConsonantSkeleton": "web/hebrew-text.ts",
            "isPlainRecord": "web/hebrew-text.ts",
            "escapeRegExp": "web/hebrew-text.ts",
            "intToGematria": "web/ui-helpers.ts",
            "intToGematriaLetters": "web/ui-helpers.ts",
            "getCitationSealStatus": "web/ui-helpers.ts",
            "createExternalStore": "web/src/state/createExternalStore.ts",
            "isPlainLeftClick": "web/src/components/common/chipPopupHandlers.ts",
            "fallbackSearchLinksForCit": "web/src/reader/slipHelpers.ts",
            "findSubSegForCitation": "web/src/reader/slipHelpers.ts",
            "mergeCitationCollectiveWitnesses": "web/src/reader/slipHelpers.ts",
            "useLazySourceLocus": "web/src/data/useLazySourceLocus.ts",
            "useTransientPopupLifecycle": "web/src/components/common/useTransientPopupLifecycle.ts",
            "joinExcerptHighlightRuns": "web/citation-highlight.ts",
        }
        banned_legacy_helpers = (
            "isPlainObj",
            "joinRuns",
            "isHebrewMarkCode",
            "isCombiningHebrewMark",
        )

        mark_offenders: list[str] = []
        owner_offenders: list[str] = []
        missing_owners = set(ssot_owners)

        for ts_path in ts_files:
            rel = ts_path.relative_to(ROOT).as_posix()
            stripped = _strip_ts_comments(ts_path.read_text(encoding="utf-8"))
            if rel not in allowed_mark_range_files and mark_range_re.search(stripped):
                mark_offenders.append(rel)
            for fn_name, expected_rel in ssot_owners.items():
                fn_pat = rf"\bfunction\s+{re.escape(fn_name)}\s*[<(]|\bconst\s+{re.escape(fn_name)}\s*=\s*(?:<[^>]+>\s*)?\([^)]*\)\s*(?::[^=]+)?=>"
                if re.search(fn_pat, stripped):
                    if rel == expected_rel:
                        missing_owners.discard(fn_name)
                    else:
                        owner_offenders.append(f"{rel} defines {fn_name} (SSOT is {expected_rel})")
            for banned_name in banned_legacy_helpers:
                banned_pat = rf"\bfunction\s+{re.escape(banned_name)}\s*[<(]|\bconst\s+{re.escape(banned_name)}\s*="
                if re.search(banned_pat, stripped):
                    owner_offenders.append(f"{rel} defines banned duplicate helper {banned_name}")

        self.assertEqual(
            mark_offenders,
            [],
            msg=f"Import Hebrew combining-mark helpers from web/hebrew-text.ts instead of duplicating U+0591..U+05C7 ranges: {mark_offenders}",
        )
        self.assertEqual(
            sorted(missing_owners),
            [],
            msg=f"Expected canonical SSOT definitions missing from owning modules: {sorted(missing_owners)}",
        )
        self.assertEqual(
            owner_offenders,
            [],
            msg=f"Duplicate TypeScript SSOT helper definitions detected: {owner_offenders}",
        )


if __name__ == "__main__":
    unittest.main()
