#!/usr/bin/env python3
"""Regression and serial-vs-parallel parity tests for Note 94 pipeline speedups."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import authority_cue_scanner as acs
import build_compact_packets as bcp
import citation_expounder_pipeline as cep
import detect_typos as dt
import parallel_retriever as pr
import repair_nikud_and_homographs as rnh
import repair_rashei_tevos as rrt
import select_and_prepare_vague_blind as spvb
import temporal_selfref_resolver as tsr
import validate_data as vd
from smlib import citation_graph as cg
from smlib import corpus_commit as cc
from smlib import parallel as sm_par
from smlib.io import open_sqlite


_TEST_WORKER_BIAS: int = 0


def _test_init_bias(bias: int) -> None:
    global _TEST_WORKER_BIAS
    _TEST_WORKER_BIAS = int(bias)


def _test_square_plus_bias(x: int) -> int:
    return x * x + _TEST_WORKER_BIAS


class TestSmlibParallelPrimitives(unittest.TestCase):
    def test_resolve_worker_count_bounds_and_env_override(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SM_MAX_WORKERS", None)
            self.assertEqual(sm_par.resolve_worker_count(3, cap=8, min_items=4), 1)
            self.assertEqual(sm_par.resolve_worker_count(1, cap=8, min_items=1), 1)
            self.assertGreaterEqual(sm_par.resolve_worker_count(8, cap=4, min_items=2), 1)
            self.assertLessEqual(sm_par.resolve_worker_count(8, cap=4, min_items=2), 4)
            self.assertEqual(sm_par.resolve_worker_count(10, cap=8, min_items=2, max_workers=1), 1)
        with mock.patch.dict(os.environ, {"SM_MAX_WORKERS": "1"}, clear=False):
            self.assertEqual(sm_par.resolve_worker_count(100, cap=8, min_items=2), 1)

    def test_run_process_map_windows_spawn_order_and_initializer(self) -> None:
        items = [5, 1, 4, 2, 3, 6]
        serial = sm_par.run_process_map(
            _test_square_plus_bias,
            items,
            max_workers=1,
            min_items=2,
            initializer=_test_init_bias,
            initargs=(7,),
        )
        parallel = sm_par.run_process_map(
            _test_square_plus_bias,
            items,
            max_workers=2,
            min_items=2,
            initializer=_test_init_bias,
            initargs=(7,),
        )
        expected = [x * x + 7 for x in items]
        self.assertEqual(serial, expected)
        self.assertEqual(parallel, expected)

    def test_run_thread_map_and_named_tasks_preserve_order_and_propagate_errors(self) -> None:
        res = sm_par.run_thread_map(lambda x: x * 3, [4, 1, 3, 2], cap=4, min_items=2)
        self.assertEqual(res, [12, 3, 9, 6])

        named = sm_par.run_named_tasks(
            {
                "zeta": lambda: "z",
                "alpha": lambda: "a",
                "mid": lambda: "m",
            },
            cap=3,
        )
        self.assertEqual(list(named.keys()), ["zeta", "alpha", "mid"])
        self.assertEqual(named, {"zeta": "z", "alpha": "a", "mid": "m"})

        def _boom() -> str:
            raise ValueError("synthetic failure")

        with self.assertRaisesRegex(ValueError, "synthetic failure"):
            sm_par.run_named_tasks({"ok": lambda: "ok", "bad": _boom}, cap=2)

    def test_resolve_sqlite_file_path_memory_vs_file(self) -> None:
        with open_sqlite(":memory:") as mem_con:
            self.assertIsNone(sm_par.resolve_sqlite_file_path(mem_con))
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sample.sqlite"
            with open_sqlite(db_p) as file_con:
                resolved = sm_par.resolve_sqlite_file_path(file_con)
                self.assertIsNotNone(resolved)
                if resolved is not None:
                    self.assertEqual(resolved.resolve(), db_p.resolve())


class TestBuildCompactPacketsParity(unittest.TestCase):
    def test_serial_vs_parallel_split_units_parity_and_single_pass_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            with open_sqlite(db_p) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT, category TEXT, "
                    "he_text TEXT, he_consonants TEXT, word_count INTEGER)"
                )
                con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
                con.execute(
                    "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        "Genesis 1:1",
                        "בראשית א:א",
                        "tanach",
                        "בְּרֵאשִׁית בָּרָא אֱלֹהִים אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ",
                        "בראשית ברא אלהים את השמים ואת הארץ",
                        7,
                    ),
                )
                con.execute(
                    "INSERT INTO segments_fts(rowid, sefaria_ref, he_consonants) "
                    "SELECT rowid, sefaria_ref, he_consonants FROM segments"
                )
                con.commit()

            units = []
            for idx in range(1, 5):
                units.append(
                    {
                        "maamar_id": f"shemot-5671-0{idx}",
                        "volume_id": "shemot",
                        "section_id": "shemot",
                        "section_type": "parsha",
                        "section_title_he": "שמות",
                        "section_order": 13,
                        "sefaria_book_ref": "Shem MiShmuel, Shemot",
                        "chapter": idx,
                        "sequence_in_year": idx,
                        "year": {
                            "hebrew": 'תרע"א',
                            "numeric": 5671,
                            "historical_era": "sochatchov",
                            "era_label_he": "סוכטשוב",
                        },
                        "occasion": {"primary_he": "שמות", "tags": ["שמות"]},
                        "sefaria_ref": f"Shem MiShmuel, Shemot {idx}",
                        "sefaria_url": f"https://www.sefaria.org/Shem_MiShmuel,_Shemot.{idx}",
                        "source_chapter_ref": f"Shem MiShmuel, Shemot {idx}",
                        "maamar_index_in_chapter": 1,
                        "chapter_maamar_count": 1,
                        "segments": [
                            {
                                "seg_index": 1,
                                "orig_seg_index": 1,
                                "sefaria_segment_ref": f"Shem MiShmuel, Shemot {idx}:1",
                                "raw": f"הנה כתיב בראשית ברא אלהים את השמים ואת הארץ ענין נפלא {idx}",
                                "nikud": f"הִנֵּה כְּתִיב בְּרֵאשִׁית בָּרָא אֱלֹהִים אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ עִנְיָן נִפְלָא {idx}",
                                "is_year_header": False,
                            }
                        ],
                    }
                )

            run_serial = tdir / "run_serial"
            run_parallel = tdir / "run_parallel"
            run_serial.mkdir()
            run_parallel.mkdir()
            for rdir in (run_serial, run_parallel):
                (rdir / "split_units.json").write_text(
                    json.dumps({"units": units}, ensure_ascii=False), encoding="utf-8"
                )

            raw_dir = tdir / "raw"
            raw_dir.mkdir()
            with (
                mock.patch.object(bcp, "RAW_DIR", raw_dir),
                open_sqlite(db_p, readonly=True) as con,
            ):
                pkts_s = bcp._build_packets_with_conn(con, {"targets": []}, run_serial, max_workers=1)
                pkts_p = bcp._build_packets_with_conn(con, {"targets": []}, run_parallel, max_workers=2)

            self.assertEqual(pkts_s, pkts_p)
            self.assertEqual(len(pkts_p), 4)
            # Verify precomputed single-pass analysis metadata is attached on every segment
            for pkt in pkts_p:
                for seg in pkt["segments"]:
                    self.assertIn("_seg_tokens_dump", seg)
                    self.assertIn("_split_hints", seg)
                    self.assertIn("_toks_compact", seg)


class TestNikudAndExpounderParallelParity(unittest.TestCase):
    def test_nikud_layers_1_to_3_serial_vs_parallel_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards_dir = tdir / "maamarim" / "shemot"
            cache_dir = tdir / "cache"
            shards_dir.mkdir(parents=True)
            cache_dir.mkdir(parents=True)
            db_p = tdir / "sefaria.sqlite"
            with open_sqlite(db_p) as con:
                con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, category TEXT, he_text TEXT)")
                con.execute(
                    "INSERT INTO segments VALUES (?, ?, ?)",
                    ("Genesis 1:1", "tanach", "בְּרֵאשִׁית בָּרָא אֱלֹהִים"),
                )
                con.commit()

            for i in range(1, 5):
                mid = f"shemot-5671-0{i}"
                raw = "כי האור מאיר בתוך החושך בעולם"
                raw_toks = raw.split()
                doc = {
                    "maamar_id": mid,
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": raw,
                            "source_nikud": "כִּי הָאוֹר מֵאִיר בְּתוֹךְ הַחוֹשֵׂךְ בָּעוֹלָם",
                            "step_he": "הקדמה",
                        }
                    ],
                    "citations": [],
                }
                (shards_dir / f"{mid}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                cache_doc = {
                    "segments": {
                        "1": {
                            "raw_toks": raw_toks,
                            "opts": [["כִּי"], ["הָאוֹר"], ["מֵאִיר"], ["בְּתוֹךְ"], ["הַחוֹשֵׂךְ", "הַחוֹשֶׁךְ"], ["בָּעוֹלָם"]],
                            "morph": [[] for _ in raw_toks],
                        }
                    }
                }
                (cache_dir / f"{mid}.json").write_text(json.dumps(cache_doc, ensure_ascii=False), encoding="utf-8")

            with (
                mock.patch.object(rnh, "SHARDS_DIR", shards_dir.parent),
                mock.patch.object(rnh, "CACHE_DIR", cache_dir),
                mock.patch.object(rnh, "OVERRIDES_PATH", tdir / "empty_ov.json"),
                mock.patch.object(rnh, "CONTEXTUAL_OVERRIDES_PATH", tdir / "empty_ctx.json"),
                open_sqlite(db_p, readonly=True) as con,
            ):
                prov_s: dict[str, Any] = {}
                prov_p: dict[str, Any] = {}
                st_s, stats_s = rnh.run_layers_1_to_3(con, provenance_out=prov_s, max_workers=1)
                st_p, stats_p = rnh.run_layers_1_to_3(con, provenance_out=prov_p, max_workers=2)

            self.assertEqual(st_s, st_p)
            self.assertEqual(stats_s, stats_p)
            self.assertEqual(prov_s, prov_p)
            self.assertEqual(len(st_p), 4)

    def test_citation_expounder_stage0_serial_vs_parallel_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            sef_db = tdir / "sefaria.sqlite"
            with open_sqlite(sef_db) as scon:
                scon.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, category TEXT, "
                    "he_text TEXT, word_count INTEGER)"
                )
                scon.execute(
                    "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
                    (
                        "Rashi on Genesis 1:1:1",
                        "https://www.sefaria.org/Rashi_on_Genesis.1.1.1",
                        "rishonim",
                        "אמר רבי יצחק לא היה צריך להתחיל את התורה אלא מהחודש הזה לכם",
                        12,
                    ),
                )
                scon.commit()

            shard_paths_s: list[Path] = []
            shard_paths_p: list[Path] = []
            for label, bucket in (("s", shard_paths_s), ("p", shard_paths_p)):
                sdir = tdir / f"shards_{label}"
                sdir.mkdir()
                for i in range(1, 5):
                    sp = sdir / f"shemot-5671-0{i}.json"
                    doc = {
                        "maamar_id": f"shemot-5671-0{i}",
                        "title": {"header_he": f"מאמר {i}"},
                        "mavo": {"summary_he": "יסוד הכלל"},
                        "segments": [
                            {
                                "seg_index": 1,
                                "source_raw": f"הנה כתיב בראשית ברא אלהים ויש לבאר ענין ראשית חכמה {i}",
                                "step_he": "ביאור בראשית",
                            }
                        ],
                        "citations": [
                            {
                                "citation_id": f"cit-{i}",
                                "seg_index": 1,
                                "sefaria_ref": "Genesis 1:1",
                                "display_ref_he": "בראשית א:א",
                                "category": "tanach",
                                "source_anchor": {"char_start": 10, "char_end": 28, "exact_text": "בראשית ברא אלהים"},
                                "canonical_excerpt_he": "בראשית ברא אלהים את השמים ואת הארץ",
                            }
                        ],
                    }
                    sp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                    bucket.append(sp)

            g_s_path = tdir / "graph_s.sqlite"
            g_p_path = tdir / "graph_p.sqlite"
            with (
                open_sqlite(sef_db, readonly=True) as scon,
                cg.open_citation_graph(g_s_path) as gcon_s,
                cg.open_citation_graph(g_p_path) as gcon_p,
            ):
                res_s = cep.run_stage0(
                    shard_paths_s, sqlite_cur=scon.cursor(), graph_conn=gcon_s, write_shards=False, max_workers=1
                )
                res_p = cep.run_stage0(
                    shard_paths_p, sqlite_cur=scon.cursor(), graph_conn=gcon_p, write_shards=False, max_workers=2
                )
                nodes_s = sorted(gcon_s.execute("SELECT ref_key, node_kind FROM citation_graph_nodes").fetchall())
                nodes_p = sorted(gcon_p.execute("SELECT ref_key, node_kind FROM citation_graph_nodes").fetchall())
                edges_s = sorted(
                    gcon_s.execute("SELECT base_ref, related_ref, edge_kind FROM citation_graph_edges").fetchall()
                )
                edges_p = sorted(
                    gcon_p.execute("SELECT base_ref, related_ref, edge_kind FROM citation_graph_edges").fetchall()
                )

            self.assertEqual(res_s["nodes_upserted"], res_p["nodes_upserted"])
            self.assertEqual(res_s["edges_upserted"], res_p["edges_upserted"])
            self.assertEqual(nodes_s, nodes_p)
            self.assertEqual(edges_s, edges_p)


class TestBatchedMLMAndCuePrewarm(unittest.TestCase):
    def test_cross_segment_mlm_batching_matches_single_segment_and_pools_batches(self) -> None:
        class _FakeTensor:
            def __init__(self, data: list[Any]) -> None:
                self._data = data

            def tolist(self) -> list[Any]:
                return self._data

            def __getitem__(self, idx: Any) -> Any:
                if isinstance(idx, tuple):
                    r, c = idx
                    return _FakeTensor(self._data[r][c])
                val = self._data[idx]
                return _FakeTensor(val) if isinstance(val, list) else val

        class _FakeTok:
            mask_token = "[MASK]"
            mask_token_id = 99

            def __init__(self) -> None:
                self._vocab = {"כסר": 1, "בסר": 2, "דבר": 3, "דכר": 4, "[MASK]": 99}
                self.batched_calls: list[int] = []

            def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
                return [self._vocab.get(text, 10)]

            def __call__(self, texts: Any, **_kwargs: Any) -> dict[str, Any]:
                if isinstance(texts, list):
                    self.batched_calls.append(len(texts))
                    return {"input_ids": [_FakeTensor([10, 99, 10]) for _ in texts]}
                return {"input_ids": [_FakeTensor([10, 99, 10])]}

        class _FakeOut:
            def __init__(self, logits: Any) -> None:
                self.logits = logits

        class _FakeModel:
            def __call__(self, input_ids: list[Any], **_kwargs: Any) -> _FakeOut:
                # Token 2 (`בסר`) and 3 (`דבר`) get much higher logits than 1 (`כסר`) and 4 (`דכר`)
                row = [0.0] * 100
                row[1] = -5.0
                row[2] = 5.0
                row[3] = 5.0
                row[4] = -5.0
                return _FakeOut([[row, row, row] for _ in input_ids])

        fake_torch = mock.MagicMock()
        fake_torch.inference_mode = mock.MagicMock(
            return_value=mock.MagicMock(__enter__=lambda s: None, __exit__=lambda s, *a: False)
        )
        fake_torch.log_softmax = lambda logits, dim=-1: logits

        sm_counts = Counter({"בסר": 80, "דבר": 90, "כסר": 1, "דכר": 1})
        cl_counts = Counter({"בסר": 500, "דבר": 600})
        cfg = dt.TypoDetectionConfig(mlm_logodds_threshold=2.0)

        tok_batched = _FakeTok()
        mdl = _FakeModel()
        seg1 = ["הנה", "כסר", "הגדול"]
        seg2 = ["ענין", "דכר", "קדוש"]

        with mock.patch.dict(sys.modules, {"torch": fake_torch}):
            single_1 = dt.score_mlm_logodds_for_segment(seg1, sm_counts, cl_counts, _FakeTok(), mdl, cfg=cfg)
            single_2 = dt.score_mlm_logodds_for_segment(seg2, sm_counts, cl_counts, _FakeTok(), mdl, cfg=cfg)

            pending_all = []
            for key, words in ((("m1", 1), seg1), (("m2", 1), seg2)):
                for tup in dt._collect_mlm_pending_for_segment(
                    words, sm_counts, cl_counts, tok_batched, cfg=cfg, berel_scores=None, mask_tok="[MASK]"
                ):
                    pending_all.append((key, *tup))
            batched = dt._score_mlm_pending_items(pending_all, tok_batched, mdl, cfg=cfg, mask_id=99, batch_size=32)

        # Both segments were pooled into a single batched forward call of size 2
        self.assertEqual(tok_batched.batched_calls, [2])
        self.assertEqual(batched[("m1", 1)], single_1)
        self.assertEqual(batched[("m2", 1)], single_2)


class TestCorpusCommitConcurrencyAndFingerprints(unittest.TestCase):
    def test_concurrent_wave_and_stage_invariant_fingerprint_skip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            data_dir = tdir / "data"
            local_db = tdir / "local_db"
            (data_dir / "maamarim" / "shemot").mkdir(parents=True)
            (data_dir / "indexes").mkdir(parents=True)
            local_db.mkdir(parents=True)
            db_p = local_db / "sefaria.sqlite"
            with open_sqlite(db_p) as con:
                con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
                con.commit()

            shard_doc: dict[str, Any] = {
                "maamar_id": "shemot-5671-01",
                "section_id": "shemot",
                "year": {"hebrew": 'תרע"א', "numeric": 5671, "historical_era": "sochatchov", "era_label_he": "סוכטשוב"},
                "title": {"header_he": 'שמות תרע"א'},
                "mavo": {"summary_he": "יסוד השמחה", "kushyos": [], "core_yesod": {"statement_he": "השמחה"}},
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "הנה ענין האור והשמחה בעולם הזה",
                        "source_nikud": "הִנֵּה עִנְיַן הָאוֹר וְהַשִּׂמְחָה בָּעוֹלָם הַזֶּה",
                        "step_he": "ענין השמחה",
                    }
                ],
                "citations": [],
                "parallels": [],
            }
            shard_path = data_dir / "maamarim" / "shemot" / "shemot-5671-01.json"
            shard_path.write_text(json.dumps(shard_doc, ensure_ascii=False), encoding="utf-8")

            audits_doc: dict[str, Any] = {"schema_version": "1.0.0", "audits": []}

            # First full commit populates all indexes and records fingerprints
            cc.rebuild_and_commit_corpus_indexes(
                data_dir=data_dir,
                shard_docs={"shemot-5671-01": shard_doc},
                audits_doc=audits_doc,
                sqlite_path=db_p,
                stage="assemble_and_merge",
                local_db_dir=local_db,
            )
            fp_file = local_db / "index_build_fingerprints.json"
            self.assertTrue(fp_file.is_file())

            # Second commit under `parallel_merge` skips rebuilding invariant indexes (`concordance_terms`, `biurei_musagim`, `era_and_lineage`)
            with (
                mock.patch.object(
                    cc, "build_concordance_terms_index", side_effect=AssertionError("should skip invariant concordance")
                ),
                mock.patch.object(
                    cc, "build_biurei_musagim_index", side_effect=AssertionError("should skip invariant biurei_musagim")
                ),
                mock.patch.object(
                    cc,
                    "build_era_and_lineage_index",
                    side_effect=AssertionError("should skip invariant era_and_lineage"),
                ),
            ):
                res_pm = cc.rebuild_and_commit_corpus_indexes(
                    data_dir=data_dir,
                    shard_docs={"shemot-5671-01": shard_doc},
                    audits_doc=audits_doc,
                    sqlite_path=db_p,
                    stage="parallel_merge",
                    local_db_dir=local_db,
                )
            self.assertIn("sources_doc", res_pm)
            self.assertIn("unresolved_doc", res_pm)


class TestParallelRetrieverAndValidateShardParity(unittest.TestCase):
    def test_parallel_retriever_serial_vs_parallel_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            with open_sqlite(db_p) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT, category TEXT, "
                    "intellectual_stream TEXT, book_he TEXT, author_he TEXT, sefaria_url TEXT, "
                    "he_text TEXT, he_consonants TEXT, word_count INTEGER)"
                )
                con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
                con.execute("CREATE TABLE citations (shem_mishmuel_ref TEXT, anchor_ref TEXT)")
                con.execute("CREATE TABLE cocitations (anchor_ref TEXT, target_ref TEXT, other_category TEXT)")
                he_src = " ".join(["שמות בני ישראל הנה ענין האורה והקדושה במצרים ביציאת מצרים"] * 2)
                con.execute(
                    "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "Sefat Emet, Exodus, Shemot 1:1",
                        "שפת אמת, שמות א:א",
                        "chassidus_acharonim",
                        "kotzk_gur_peshischa",
                        "שפת אמת",
                        'האדמו"ר מגור',
                        "https://www.sefaria.org/Sefat_Emet,_Exodus,_Shemot.1.1",
                        he_src,
                        he_src,
                        22,
                    ),
                )
                con.execute(
                    "INSERT INTO segments_fts(rowid, sefaria_ref, he_consonants) "
                    "SELECT rowid, sefaria_ref, he_text FROM segments"
                )
                con.execute(
                    "INSERT INTO cocitations VALUES (?, ?, ?)",
                    ("Exodus 1:1", "Sefat Emet, Exodus, Shemot 1:1", "chassidus_acharonim"),
                )
                con.commit()

            units = [
                {
                    "maamar_id": f"shemot-5671-0{i}",
                    "section_id": "shemot",
                    "section_title_he": "שמות",
                    "sefaria_ref": f"Shem MiShmuel, Shemot {i}",
                    "year": {"hebrew": 'תרע"א', "numeric": 5671},
                    "mavo": {"summary_he": "יסוד שמות בני ישראל במצרים"},
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": f"הנה שמות בני ישראל הבאים מצרימה ענין האורה והקדושה במצרים {i}",
                        }
                    ],
                    "citations": [
                        {
                            "citation_id": f"cit-{i}",
                            "seg_index": 1,
                            "sefaria_ref": "Exodus 1:1",
                            "canonical_excerpt_he": "ואלה שמות בני ישראל הבאים מצרימה",
                        }
                    ],
                    "parallels": [],
                }
                for i in range(1, 5)
            ]

            with (
                mock.patch.object(pr, "DB_PATH", db_p),
                open_sqlite(db_p, readonly=True) as con,
            ):
                cands_s, sparse_s = pr._retrieve_candidates_with_con(con, units, strict_prefilter=False, max_workers=1)
                cands_p, sparse_p = pr._retrieve_candidates_with_con(con, units, strict_prefilter=False, max_workers=2)

            self.assertEqual(cands_s, cands_p)
            self.assertEqual(sparse_s, sparse_p)
            self.assertEqual(sorted(cands_p.keys()), [f"shemot-5671-0{i}" for i in range(1, 5)])

    def test_validate_single_shard_worker_spawn_parity(self) -> None:
        maamar_schema = vd.load_json(vd.SCHEMA_DIR / "maamar.schema.json")
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            tasks: list[tuple[str, str, dict[str, Any]]] = []
            for i in range(1, 5):
                mid = f"shemot-5671-0{i}"
                sp = tdir / f"{mid}.json"
                doc = {
                    "maamar_id": mid,
                    "title": {"header_he": f"מאמר {i}"},
                    "mavo": {
                        "summary_he": "יסוד הכלל",
                        "opening_anchor": {"sefaria_ref": "Exodus 1:1", "display_ref_he": "שמות א:א"},
                        "core_yesod": {"statement_he": "ענין שמות"},
                        "avodah_takeaway_he": "עבודת האדם",
                        "kushyos": [],
                    },
                    "theme_memberships": [],
                    "segments": [
                        {
                            "seg_index": 1,
                            "discourse_role": "yesod",
                            "source_raw": "הנה ענין האור והקדושה",
                            "source_nikud": "הִנֵּה עִנְיַן הָאוֹר וְהַקְּדֻשָּׁה",
                            "step_he": "ענין האור והקדושה",
                            "glosses_he": [],
                            "rashei_tevos": [],
                        }
                    ],
                    "citations": [],
                    "parallels": [],
                }
                sp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                tasks.append((mid, str(sp), {"maamar_id": mid, "header_he": f"מאמר {i}", "theme_ids": []}))

            init_args = (maamar_schema, frozenset(), {}, {}, (), False, False, False, {})
            res_s = sm_par.run_process_map(
                vd._validate_single_shard_worker,
                tasks,
                max_workers=1,
                min_items=2,
                initializer=vd._init_validate_shard_worker,
                initargs=init_args,
            )
            res_p = sm_par.run_process_map(
                vd._validate_single_shard_worker,
                tasks,
                max_workers=2,
                min_items=2,
                initializer=vd._init_validate_shard_worker,
                initargs=init_args,
            )
            self.assertEqual(res_s, res_p)


class TestTightBatchPackingConstants(unittest.TestCase):
    def test_batch_limits_tight_and_strictly_below_read_file_ceiling(self) -> None:
        self.assertEqual(spvb.MAX_AUTHOR_BATCH_BYTES, 41_500)
        self.assertEqual(rrt.TARGET_BATCH_BYTES, 41_500)
        self.assertEqual(rrt.TAIL_MERGE_BATCH_BYTES, 44_800)
        self.assertEqual(rrt.MAX_BATCH_BYTES, 46_080)
        self.assertEqual(tsr.DEFAULT_SELFREF_CONFIG.max_author_batch_bytes, 41_500)
        self.assertEqual(acs.MAX_BATCH_BYTES, 41_500)
        self.assertLess(rrt.TAIL_MERGE_BATCH_BYTES, 46_080)
        self.assertIsNotNone(vd._validate_single_shard_worker)
        self.assertIsNotNone(pr._score_single_maamar_worker)


if __name__ == "__main__":
    unittest.main()
