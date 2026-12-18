#!/usr/bin/env python3
"""Regression and contract tests for the Carbon vs. Opus Python hardening roadmap."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, cast
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import backfill_discovered_citations as bdc
import citation_expounder_pipeline as cep
import hebrew_ref_resolver as hrr
import ingest_user_report as iur
from smlib import adaptive_learning as al
from smlib import blind, citation_graph as cg, corpus_quote_memory as cqm, hebrew_text as ht, io as sm_io, schemas


class TestCarbonOpusHardening(unittest.TestCase):
    def test_adaptive_learning_load_oserror_raises_and_degraded_refuses_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "pipeline_learning.json"
            s = al.AdaptiveLearningStore.load(lp)
            s.mark_run_applied("typo", "run-1")
            s.save()
            orig_bytes = lp.read_bytes()

            # Transient PermissionError must NOT wipe the file; it retries and raises OSError
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    al.AdaptiveLearningStore.load(lp, _retries=1, _retry_delay=0.001)
            self.assertEqual(lp.read_bytes(), orig_bytes)

            # Corrupt JSON loads in degraded read-only mode and refuses save() / locked_update()
            lp.write_text("{corrupt json", encoding="utf-8")
            degraded = al.AdaptiveLearningStore.load(lp)
            self.assertTrue(degraded.degraded)
            with self.assertRaises(RuntimeError):
                degraded.save()
            with self.assertRaises(RuntimeError):
                al.AdaptiveLearningStore.locked_update(lp, lambda st: st.mark_run_applied("typo", "run-2"))

    def test_corpus_quote_memory_refuses_overwrite_on_unreadable_shard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            shards_dir = tmp_p / "maamarim" / "bereishit"
            shards_dir.mkdir(parents=True)
            (shards_dir / "bad.json").write_text("{not valid json", encoding="utf-8")
            out_p = tmp_p / "corpus_quote_memory.json"
            out_p.write_text('{"entries": [{"keep": true}]}', encoding="utf-8")

            with sm_io.open_readonly_or_empty_sqlite(tmp_p / "missing.sqlite") as con:
                with self.assertRaises(RuntimeError):
                    cqm.build_corpus_quote_memory(
                        sqlite_cur=con.cursor(),
                        shards_dir=tmp_p / "maamarim",
                        learning_path=tmp_p / "no_learning.json",
                        out_path=out_p,
                        write=True,
                    )
            self.assertIn('"keep": true', out_p.read_text(encoding="utf-8"))

    def test_enforce_canary_gate_requires_min_decoys(self) -> None:
        fn = cast(Any, blind.enforce_canary_gate)
        with self.assertRaises(TypeError):
            fn(0, 0)

    def test_sqlite_corpus_write_tx_atomic_epoch_and_rollback_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "test.sqlite"
            with sm_io.open_sqlite(db_p, wal=False) as con:
                before_seq = sm_io.get_process_corpus_epoch_seq()
                with sm_io.sqlite_corpus_write_tx(con):
                    con.execute("CREATE TABLE t (x INT)")
                    con.execute("INSERT INTO t VALUES (1)")
                self.assertEqual(sm_io.get_sqlite_corpus_epoch(con), 1)
                self.assertEqual(sm_io.get_process_corpus_epoch_seq(), before_seq + 1)

                # Rollback must leave both SQLite epoch and in-process counter unchanged
                with self.assertRaises(ValueError):
                    with sm_io.sqlite_corpus_write_tx(con):
                        con.execute("INSERT INTO t VALUES (2)")
                        raise ValueError("abort")
                self.assertEqual(sm_io.get_sqlite_corpus_epoch(con), 1)
                self.assertEqual(sm_io.get_process_corpus_epoch_seq(), before_seq + 1)

    def test_atomic_write_json_rejects_nan_and_int_keys_consistently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "out.json"
            for indent in (2, None):
                with self.assertRaises(ValueError):
                    sm_io.atomic_write_json(p, {"x": math.nan}, indent=indent)
                with self.assertRaises(ValueError):
                    sm_io.atomic_write_json(p, {"x": math.inf}, indent=indent)
                with self.assertRaises(TypeError):
                    sm_io.atomic_write_json(p, {1: "a"}, indent=indent)  # type: ignore[dict-item]

    def test_sql_prefix_range_skips_surrogate_block(self) -> None:
        lo, hi = sm_io.sql_prefix_range("a\ud7ff")
        self.assertEqual(lo, "a\ud7ff")
        self.assertEqual(hi, "a\ue000")
        hi.encode("utf-8")

    def test_search_segments_by_prefix_boundaries_and_explain_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "sef.sqlite"
            with sm_io.open_sqlite(db_p, wal=False) as con:
                con.executescript(sm_io._EMPTY_SQLITE_DDL)
                rows = [
                    (
                        "Genesis 1:1",
                        "",
                        "בראשית",
                        "",
                        "tanach",
                        "",
                        "",
                        "בראשית ברא",
                        "בראשית ברא",
                        2,
                        "בראשית א׳:א׳",
                        1,
                        -1300,
                    ),
                    (
                        "Genesis 10:1",
                        "",
                        "בראשית",
                        "",
                        "tanach",
                        "",
                        "",
                        "ואלה תולדת",
                        "ואלה תולדת",
                        2,
                        "בראשית י׳:א׳",
                        1,
                        -1300,
                    ),
                    (
                        "Shabbat 22a:1",
                        "",
                        "שבת",
                        "",
                        "talmud",
                        "",
                        "",
                        "נר חנוכה",
                        "נר חנוכה",
                        2,
                        "שבת כ״ב ע״א",
                        2,
                        500,
                    ),
                    (
                        "Shabbat 220a:1",
                        "",
                        "שבת",
                        "",
                        "talmud",
                        "",
                        "",
                        "טקסט אחר",
                        "טקסט אחר",
                        2,
                        "שבת ר״ך ע״א",
                        2,
                        500,
                    ),
                ]
                con.executemany("INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
                con.execute("INSERT INTO segments_fts(segments_fts) VALUES('rebuild')")
                sm_io.ensure_sefaria_indexes(con)
                con.commit()

                # Work-level prefix matches both Genesis chapters
                work_refs = [r[0] for r in sm_io.search_segments_by_prefix(con.cursor(), "Genesis")]
                self.assertEqual(work_refs, ["Genesis 10:1", "Genesis 1:1"])

                # Chapter prefix 'Genesis 1' must NOT match 'Genesis 10:1'
                ch_refs = [r[0] for r in sm_io.search_segments_by_prefix(con.cursor(), "Genesis 1")]
                self.assertEqual(ch_refs, ["Genesis 1:1"])

                # Bavli daf prefix 'Shabbat 22' matches '22a:1' and excludes '220a:1'
                daf_refs = [r[0] for r in sm_io.search_segments_by_prefix(con.cursor(), "Shabbat 22")]
                self.assertEqual(daf_refs, ["Shabbat 22a:1"])

                # Verify FTS5 rowid join uses INTEGER PRIMARY KEY lookup
                plan = con.execute(
                    "EXPLAIN QUERY PLAN SELECT s.sefaria_ref FROM segments_fts f "
                    "JOIN segments s ON s.rowid = f.rowid WHERE f.he_consonants MATCH '\"בראשית\"'"
                ).fetchall()
                plan_txt = " ".join(str(r[-1]) for r in plan)
                self.assertIn("INTEGER PRIMARY KEY", plan_txt)

    def test_range_plan_ssot_resolves_shards_across_all_three_run_dir_consumers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            run_dir = tmp_p / "run"
            run_dir.mkdir()
            plan_payload = {
                "run_id": "bereishit-run",
                "created_at": "2026-12-17T00:00:00Z",
                "requested_range": "Bereishit",
                "targets": [
                    {
                        "sefaria_node": "Bereishit",
                        "sefaria_book_ref": "Shem MiShmuel, Bereishit",
                        "section_id": "bereishit",
                        "volume_id": "bereishit",
                        "section_type": "parsha",
                        "order": 1,
                        "title_he": "בראשית",
                    }
                ],
            }
            (run_dir / "range_plan.json").write_text(json.dumps(plan_payload), encoding="utf-8")
            maamarim_dir = tmp_p / "data" / "maamarim"
            sec_dir = maamarim_dir / "bereishit"
            sec_dir.mkdir(parents=True)
            shard_p = sec_dir / "bereishit-5671-01.json"
            shard_p.write_text(
                json.dumps({"maamar_id": "bereishit-5671-01", "segments": [], "citations": []}),
                encoding="utf-8",
            )

            scope = schemas.resolve_run_scope(run_dir, maamarim_dir)
            self.assertEqual(scope.shard_paths, (shard_p,))
            self.assertEqual(
                bdc._resolve_target_shards(run_dir=run_dir, all_shards=False, maamarim_dir=maamarim_dir), [shard_p]
            )
            self.assertEqual(
                cep._resolve_shard_paths(run_dir=run_dir, all_shards=False, maamarim_dir=maamarim_dir), [shard_p]
            )
            audit_res = iur.audit_corpus_process(
                shards_dir=maamarim_dir, db_path=tmp_p / "empty.sqlite", run_dir=run_dir
            )
            self.assertEqual(audit_res["shards_scanned"], 1)

    def test_hebrew_ref_resolver_deterministic_fast_path_avoids_cache_load(self) -> None:
        with mock.patch.object(hrr, "_load_local_cache", side_effect=AssertionError("should not load cache")):
            self.assertEqual(hrr.resolve_hebrew_ref("Genesis 41:1"), "בראשית מ״א:א׳")
            self.assertEqual(hrr.resolve_hebrew_ref("Shabbat 21b"), "שבת כ״א ע״ב")

    def test_enforce_exact_consonants_ssot(self) -> None:
        raw = "בראשית ברא אלהים"
        pointed = "בְּרֵאשִׁית בָּרָא אֱלֹהִים"
        self.assertEqual(ht.enforce_exact_consonants(raw, pointed), pointed)
        mutated = "בְּרֵאשִׁית בראו אֱלֹהִים"
        fixed = ht.enforce_exact_consonants(raw, mutated)
        self.assertEqual(ht.strip_diacritics(fixed), ht.strip_diacritics(raw))

    def test_backfill_dry_run_does_not_mutate_citation_graph(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            g_path = tmp_p / "cg.sqlite"
            with cg.open_citation_graph(g_path) as gconn:
                before_epoch = sm_io.get_sqlite_corpus_epoch(gconn)
                doc = {"maamar_id": "test-01", "segments": [], "citations": []}
                with sm_io.open_readonly_or_empty_sqlite(tmp_p / "empty.sqlite") as sconn:
                    from smlib.citation_scorer import CitationCorpusContext
                    import source_license_resolver as slr

                    ctx = CitationCorpusContext.from_sqlite(tmp_p / "empty.sqlite")
                    bdc.backfill_shard_citations(
                        doc,
                        sqlite_cur=sconn.cursor(),
                        sqlite_conn=sconn,
                        graph_conn=gconn,
                        audits_by_id={},
                        lic_resolver=slr.SourceLicenseResolver(),
                        ctx=ctx,
                        memory_doc={"entries": [], "witness_canonical_map": {}},
                        dry_run=True,
                    )
                self.assertEqual(sm_io.get_sqlite_corpus_epoch(gconn), before_epoch)


if __name__ == "__main__":
    unittest.main()
