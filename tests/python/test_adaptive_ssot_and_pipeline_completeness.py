#!/usr/bin/env python3
"""Offline unit and regression tests for adaptive pattern unification, pipeline completeness, and cache/IO hardening."""

from __future__ import annotations

import inspect
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import assemble_and_merge as aam
import audit_corpus_health as ach
import citation_highlighter as ch
import pipeline_learning_cli as plc
from smlib import adaptive_learning as al
from smlib import adaptive_patterns as ap
from smlib import collective_motifs as cm
from smlib import corpus_quote_memory as cqm
from smlib import io as sm_io
from smlib import pipeline_manifest as pm


class TestAdaptivePatternsAndHysteresis(unittest.TestCase):
    def test_all_26_seed_groups_and_live_regex_overlay_invalidation(self) -> None:
        reg = ap.load_pattern_seed_registry().patterns
        self.assertGreaterEqual(len(reg), 26)
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "pipeline_learning.json"
            rx_before = ap.load_compiled_adaptive_regex_from_disk("oral_tradition_cues", learning_path=lp)
            self.assertIsNotNone(rx_before.search("שמעתי מפי אאמו״ר זצ״ל"))
            self.assertIsNone(rx_before.search("בשם זקני החסיד"))

            for src_id in ("src_a", "src_b"):
                self.assertEqual(
                    plc.main(
                        [
                            "--learning-path",
                            str(lp),
                            "--record-pattern",
                            "oral_tradition_cues",
                            "add",
                            "בשם זקני החסיד",
                            "--source-id",
                            src_id,
                            "--json",
                        ]
                    ),
                    0,
                )
            al.clear_learning_store_cache()
            rx_after = ap.load_compiled_adaptive_regex_from_disk("oral_tradition_cues", learning_path=lp)
            self.assertIsNotNone(rx_after.search("בשם   זקני החסיד"))

    def test_quote_flexible_regex_matches_ascii_and_hebrew_gershayim(self) -> None:
        rx = ap.load_compiled_adaptive_regex_from_disk("oral_tradition_cues")
        self.assertIsNotNone(rx.search('שמעתי מפי אאמו"ר'))
        self.assertIsNotNone(rx.search("שמעתי מפי אאמו״ר"))

    def test_dynamic_proclitic_tiers_exclude_two_letter_content_collisions(self) -> None:
        safe_full, _vav_shin, vav_only = ch._derive_proclitic_tiers(ch._get_stop_words(), True)
        for two_letter in ("מן", "על", "אל", "של"):
            self.assertNotIn(two_letter, safe_full)
        self.assertIn("מן", vav_only)
        self.assertTrue(ch._is_stop_word("ומן"))
        self.assertFalse(ch._is_stop_word("שמן"))  # oil
        self.assertFalse(ch._is_stop_word("בעל"))  # master
        self.assertFalse(ch._is_stop_word("מלא"))  # full

    def test_plausible_rt_expansion_overlays_runtime_classical_idioms(self) -> None:
        self.assertTrue(al.is_plausible_rt_expansion('ה"ג', "חמשה גבורות (גימטריא שמונה)"))
        self.assertTrue(al.is_plausible_rt_expansion('מנצפ"ך', 'אותיות סופיות כפולות (מנצפ"ך)'))
        self.assertTrue(al.is_plausible_rt_expansion('שבי"ז', "שבשבע עשרה"))
        self.assertFalse(al.is_plausible_rt_expansion('כמ"ש', "אמר רבי יוחנן"))
        self.assertFalse(al.is_plausible_rt_expansion('מ"ד', "מה שכתוב"))

        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "pipeline_learning.json"
            self.assertFalse(al.is_plausible_rt_expansion('ת"ק', "חמשה דברים", learning_path=lp))
            al.AdaptiveLearningStore.locked_update(
                lp,
                lambda s: s.pin(
                    ap.PATTERN_PIPELINE_NAME,
                    ap.ADDITIONS_LIST_NAME,
                    'classical_rt_idioms::ת"ק=>חמשה דברים',
                ),
            )
            al.clear_learning_store_cache()
            self.assertTrue(al.is_plausible_rt_expansion('ת"ק', "חמשה דברים", learning_path=lp))

    def test_demotion_hysteresis_band_stops_boundary_flapping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "pipeline_learning.json"
            store = al.AdaptiveLearningStore.load(lp)
            key2 = "gloss_stop_words::הארה"
            for i in range(26):
                store.record_observation(
                    ap.PATTERN_PIPELINE_NAME,
                    ap.ADDITIONS_LIST_NAME,
                    key2,
                    outcome="accept",
                    source_id=f"p{i}",
                )
            for i in range(2):
                store.record_observation(
                    ap.PATTERN_PIPELINE_NAME,
                    ap.ADDITIONS_LIST_NAME,
                    key2,
                    outcome="reject",
                    source_id=f"n{i}",
                )
            self.assertIn(key2, store.get_active_set(ap.PATTERN_PIPELINE_NAME, ap.ADDITIONS_LIST_NAME))
            # 26 / 29 = 0.8965: slightly below 0.90, inside 0.04 hysteresis band -> remains promoted
            store.record_observation(
                ap.PATTERN_PIPELINE_NAME,
                ap.ADDITIONS_LIST_NAME,
                key2,
                outcome="reject",
                source_id="n3",
            )
            self.assertIn(key2, store.get_active_set(ap.PATTERN_PIPELINE_NAME, ap.ADDITIONS_LIST_NAME))
            # Two more negatives -> 26 / 31 = 0.8387 (< 0.86) -> genuinely demotes
            store.record_observation(
                ap.PATTERN_PIPELINE_NAME,
                ap.ADDITIONS_LIST_NAME,
                key2,
                outcome="reject",
                source_id="n4",
            )
            store.record_observation(
                ap.PATTERN_PIPELINE_NAME,
                ap.ADDITIONS_LIST_NAME,
                key2,
                outcome="reject",
                source_id="n5",
            )
            self.assertNotIn(key2, store.get_active_set(ap.PATTERN_PIPELINE_NAME, ap.ADDITIONS_LIST_NAME))


class TestCacheReliabilityAndDegradedGuards(unittest.TestCase):
    def test_file_backed_cache_single_flight_and_read_json_validation(self) -> None:
        with self.assertRaises(ValueError):
            sm_io.read_json(ROOT / "package.json", on_corrupt="silent_ignore")  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "data.json"
            fp.write_text('{"v": 1}', encoding="utf-8")
            calls = 0
            barrier = threading.Barrier(4)

            def _loader(p: Path) -> dict[str, int]:
                nonlocal calls
                calls += 1
                time.sleep(0.02)
                return json.loads(p.read_text(encoding="utf-8"))

            cache: sm_io.FileBackedCache[dict[str, int]] = sm_io.FileBackedCache(_loader)
            results: list[dict[str, int]] = []

            def _worker() -> None:
                barrier.wait()
                results.append(cache.get(fp))

            threads = [threading.Thread(target=_worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(calls, 1)
            self.assertEqual(results, [{"v": 1}] * 4)

    def test_quote_memory_cached_index_and_degraded_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            corrupt_p = Path(td) / "corrupt_mem.json"
            corrupt_p.write_text("{not valid json", encoding="utf-8")
            loaded = cqm.load_corpus_quote_memory(corrupt_p)
            self.assertTrue(loaded.get("_degraded"))

        phrase = "גדול השלום שניתן לישראל"
        stems = [st for _cs, _ce, _raw, st in cqm._tokenize_with_spans(phrase) if st]
        mem_doc = {
            "entries": [
                {
                    "stems": stems,
                    "sefaria_ref": "Vayikra Rabbah 9:9",
                    "default_role": "corroboration",
                    "count": 3,
                }
            ],
            "core_stem_entries": [],
        }
        raw = "איתא במדרש גדול השלום שניתן לישראל בעולם"
        m1 = cqm.find_memory_quote_matches(raw, mem_doc)
        m2 = cqm.find_memory_quote_matches(raw, mem_doc)
        self.assertEqual(m1, m2)
        self.assertEqual(len(m1), 1)
        self.assertEqual(m1[0][2], "Vayikra Rabbah 9:9")

    def test_collective_motifs_refuses_to_overwrite_on_degraded_registry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            reg_p = Path(td) / "motif_reg.json"
            raw_corrupt = "{corrupt json keep_me"
            reg_p.write_text(raw_corrupt, encoding="utf-8")
            with self.assertRaises(RuntimeError):
                cm.build_collective_motif_registry(
                    {},
                    existing_registry_path=reg_p,
                    out_path=reg_p,
                    write=True,
                )
            self.assertEqual(reg_p.read_text(encoding="utf-8"), raw_corrupt)

    def test_health_report_env_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            custom_p = tdir / "isolated_health.json"
            with mock.patch.dict(os.environ, {"SM_HEALTH_REPORT_PATH": str(custom_p)}):
                ach.run_corpus_health_audit(
                    shards_dir=tdir / "empty_shards",
                    sqlite_path=tdir / "empty.sqlite",
                    cache_dir=tdir / "empty_cache",
                    nakdan_dir=tdir / "empty_nakdan",
                    learning_path=tdir / "empty_lp.json",
                    write=True,
                )
            self.assertTrue(custom_p.is_file())


class TestPipelineManifestAndAssembleStaging(unittest.TestCase):
    def test_40_stage_pipeline_manifest_dag_and_ordering(self) -> None:
        self.assertEqual(pm.validate_manifest_dag(), [])
        self.assertGreaterEqual(len(pm.PIPELINE_STAGES), 40)
        stage_ids = [s.stage_id for s in pm.PIPELINE_STAGES]
        for required in ("ingest_otzaria_parallels", "repair_sqlite_taxonomy", "apply_external_source_fixes"):
            self.assertIn(required, stage_ids)
        self.assertLess(stage_ids.index("enrich_post_import"), stage_ids.index("refresh_audit_fixes"))
        pmv = pm.get_stage("post_merge_verify")
        self.assertIn("refresh_audit_fixes", pmv.depends_on)
        self.assertIn("optimize_sqlite", pmv.depends_on)

    def test_assemble_and_merge_defer_disk_write_parameter(self) -> None:
        self.assertIn("defer_disk_write", inspect.signature(aam.compile_run_shards).parameters)


if __name__ == "__main__":
    unittest.main()
