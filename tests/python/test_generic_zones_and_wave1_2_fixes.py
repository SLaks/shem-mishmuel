#!/usr/bin/env python3
"""Offline unit tests for generic ZoneRegistry + citation_zone learning and Wave 1/2 hardening fixes."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import citation_zone_matcher as czm  # noqa: E402
import detect_typos as dt  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import nikud_aligner as na  # noqa: E402
import semantic_embeddings as se  # noqa: E402
import wave_runner_core as wrc  # noqa: E402
from smlib import citation_scorer as cs  # noqa: E402
from smlib import collective_motifs as cmotifs  # noqa: E402
from smlib import hebrew_norm as hn  # noqa: E402
from smlib import net as smnet  # noqa: E402
from smlib import work_matcher as wm  # noqa: E402
from smlib.adaptive_learning import AdaptiveLearningStore  # noqa: E402
from smlib.io import (  # noqa: E402
    fetch_existing_refs,
    fetch_segments_map_by_refs,
    file_lock,
    open_sqlite,
    search_segments_by_prefix,
)
from smlib.schemas import CitationZone  # noqa: E402
from smlib.sefaria_client import verify_title_match  # noqa: E402


class TestGenericZonesAndLearning(unittest.TestCase):
    def tearDown(self) -> None:
        czm.clear_zone_registry_cache()

    def test_zone_registry_loads_and_adapts_via_citation_zone_pipeline(self) -> None:
        reg = czm.get_zone_registry()
        self.assertIn("rashi", reg.rules)
        self.assertIn("bavli", reg.rules)
        self.assertIn("zohar", reg.rules)
        self.assertIn("ritva", reg.rules)
        self.assertTrue(reg.rules["rashi"].is_explicit)
        self.assertFalse(reg.rules["bavli"].is_explicit)
        self.assertIn("bavli", reg.rules["bavli"].allowed_categories)

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            reg_path = tdir / "authority_cues_registry.json"
            learn_path = tdir / "pipeline_learning.json"
            reg_doc = {
                "schema_version": "2.0.0",
                "authorities": [
                    {
                        "authority_id": "rashi",
                        "aliases_he": ['רש"י'],
                        "kind": "authority",
                        "zone_rule": {
                            "zone_id": "rashi",
                            "allowed_sefaria_prefixes": ["Rashi on "],
                            "allowed_categories": ["commentary"],
                            "is_explicit": True,
                        },
                    }
                ],
            }
            reg_path.write_text(json.dumps(reg_doc, ensure_ascii=False), encoding="utf-8")
            store = AdaptiveLearningStore.load(learn_path)
            bavli_cat = hrr.citation_category_for_ref("Shabbat 21a:1")
            midrash_cat = hrr.citation_category_for_ref("Midrash Tanchuma, Vayeshev 1")
            self.assertEqual(bavli_cat, "bavli")
            self.assertEqual(midrash_cat, "midrash_aggadah")

            outcomes = [
                item
                for item in (
                    [
                        czm.make_zone_outcome(
                            cue_or_text='ברש"י',
                            sefaria_ref="Shabbat 21a:1",
                            accepted=True,
                            maamar_id=f"m-{i}",
                            zone_id_hint="rashi",
                        )
                        for i in range(4)
                    ]
                    + [
                        czm.make_zone_outcome(
                            cue_or_text='ברש"י',
                            sefaria_ref="Midrash Tanchuma, Vayeshev 1",
                            accepted=False,
                            maamar_id=f"r-{i}",
                            zone_id_hint="rashi",
                        )
                        for i in range(5)
                    ]
                )
                if item is not None
            ]
            summary = store.record_zone_feedback("run-zone-test", outcomes)
            store.save()
            self.assertGreaterEqual(summary["recorded"], 9)

            czm.clear_zone_registry_cache()
            custom_reg = czm.ZoneRegistry.load(registry_path=reg_path, learning_path=learn_path)
            self.assertIn("rashi", custom_reg.rules)
            self.assertIn(bavli_cat, custom_reg.learned_compat.get("rashi", frozenset()))
            self.assertIn(("rashi", midrash_cat), custom_reg.rejected_pairs)

            rashi_zone = CitationZone(
                z_idx=0, start_w=0, end_w=5, cs=0, ce=20, cue_kind="rashi", cue_tok='ברש"י', locus_text="..."
            )
            self.assertTrue(custom_reg.is_compatible(rashi_zone, "Shabbat 21a:1", overlap=0.5))
            self.assertFalse(custom_reg.is_compatible(rashi_zone, "Midrash Tanchuma, Vayeshev 1", overlap=0.5))

        classified = czm.classify_text_zone('כמבואר בדברי רש"י כאן')
        self.assertIsNotNone(classified)
        if classified is not None:
            self.assertEqual(classified[0], "rashi")


class TestWave1And2HardeningFixes(unittest.TestCase):
    def test_search_segments_by_prefix_full_and_minimal_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "mini.sqlite"
            with open_sqlite(db) as con:
                con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT, he_consonants TEXT)")
                con.execute("INSERT INTO segments VALUES ('Rashi on Genesis 37:2:1', 'טקסט רשי', 'טקסט רשי')")
                con.execute("INSERT INTO segments VALUES ('Other Book 1:1', 'אחר', 'אחר')")
                con.commit()
                rows = search_segments_by_prefix(con.cursor(), "Rashi on Genesis")
                self.assertEqual([r[0] for r in rows], ["Rashi on Genesis 37:2:1"])

            full_db = Path(td) / "full.sqlite"
            with open_sqlite(full_db) as con2:
                con2.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, category TEXT, he_text TEXT, he_ref TEXT)"
                )
                con2.execute(
                    "INSERT INTO segments VALUES ('Rashi on Genesis 37:2:1', 'https://sefaria.org/x', 'commentary', 'טקסט רשי', 'רשי')"
                )
                con2.commit()
                existing = fetch_existing_refs(
                    con2.cursor(), "segments", "sefaria_ref", ["Rashi on Genesis 37:2:1", "Missing"]
                )
                self.assertEqual(existing, {"Rashi on Genesis 37:2:1"})
                seg_map = fetch_segments_map_by_refs(con2.cursor(), ["Rashi on Genesis 37:2:1"])
                self.assertEqual(seg_map["Rashi on Genesis 37:2:1"][0], "Rashi on Genesis 37:2:1")
                self.assertEqual(seg_map["Rashi on Genesis 37:2:1"][3], "טקסט רשי")

    def test_file_lock_owner_verified_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "shared.json"
            lock_path = Path(td) / ".shared.json.lock"
            with file_lock(target, timeout_s=2.0):
                self.assertTrue(lock_path.exists())
                meta = lock_path.read_text(encoding="utf-8")
                self.assertIn(":", meta)
            self.assertFalse(lock_path.exists())

    def test_zohar_parsha_and_chapter_and_title_guard(self) -> None:
        self.assertEqual(cs._zohar_parsha_and_chapter("Zohar, Bereishit 18b"), ("Bereishit", 18, 18))
        self.assertEqual(cs._zohar_parsha_and_chapter("Zohar, Vayeshev 180b:3-5"), ("Vayeshev", 180, 180))
        self.assertEqual(cs._zohar_parsha_and_chapter("Zohar, Vayeshev 180b-181a"), ("Vayeshev", 180, 181))
        self.assertEqual(cs._zohar_parsha_and_chapter("Zohar 2:85a"), ("", None, None))
        self.assertTrue(verify_title_match("Genesis 37:1", "Genesis 37:1"))
        self.assertFalse(verify_title_match("Zohar 1:180a", "Tikkunei Zohar 18a"))

    def test_plene_vav_nikud_projection_and_split_word_dedup(self) -> None:
        projected = na.project_nikud_onto_raw("קדוש", "קָדֹשׁ")
        self.assertEqual(projected, "קָדוֹשׁ")
        # Kamatz + plene vav -> cholam malei (\u05b9)
        projected_holam = na.project_nikud_onto_raw("גמור", "גָּמָר")
        self.assertIsNotNone(projected_holam)
        if projected_holam is not None:
            self.assertIn("\u05b9", projected_holam)

        split_fn = getattr(dt, "find_split_word_candidates", None)
        if callable(split_fn):
            self.assertIsInstance(split_fn("בראשית ברא אלקים", set()), list)

    def test_rerank_slice_key_text_hash_and_net_204(self) -> None:
        k1 = se.RerankSliceKey(
            model_name="m", source_table="segments", ref_key="Genesis 37:1", chunk_idx=0, text_sha256="aaa11111"
        )
        k2 = se.RerankSliceKey(
            model_name="m", source_table="segments", ref_key="Genesis 37:1", chunk_idx=0, text_sha256="bbb22222"
        )
        self.assertNotEqual(k1.text_sha256, k2.text_sha256)

        class _Resp204:
            status = 204
            headers: dict[str, str] = {}

            def __enter__(self) -> _Resp204:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def read(self) -> bytes:
                return b""

        class _FakeOpener:
            def __call__(self, *_args: object, **_kwargs: object) -> _Resp204:
                return _Resp204()

        with mock.patch("urllib.request.urlopen", _FakeOpener()):
            res = smnet.http_request("https://example.invalid/empty", max_retries=1)
        self.assertTrue(res.ok)
        self.assertEqual(res.status, 204)
        self.assertIsNone(res.data)

    def test_work_marker_boundary_stem_known_roots_and_provider_ssot(self) -> None:
        self.assertTrue(wm._work_marker_hit("תניא", "מדבר בעניין הזה בתניא"))
        self.assertFalse(wm._work_marker_hit("תניא", "והתניאנו מעניינים אחרים"))
        self.assertEqual(hn.canonical_prefix_free_stem("במכילתא", known_roots={"מכילתא"}), "מכילתא")
        self.assertEqual(cmotifs.extract_provider_from_ref("Otzaria:foo"), "otzaria")
        self.assertEqual(cmotifs.extract_provider_from_ref("Genesis 37:1"), "sefaria")

    def test_wave_runner_core_planning_and_red_flag_pause(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            bdir = tdir / "batches"
            odir = tdir / "out"
            rdir = tdir / "run"
            bdir.mkdir()
            odir.mkdir()
            (bdir / "pbbatch_s2_01.json").write_text("[]", encoding="utf-8")
            (bdir / "pbbatch_s2_02.json").write_text("[]", encoding="utf-8")
            (odir / "pbverdict_s2_01.json").write_text('[{"blind_id": "1"}]', encoding="utf-8")
            cfg = wrc.parse_wave_config(
                {
                    "stage": "parallel_blind_s2",
                    "batches_dir": str(bdir),
                    "out_dir": str(odir),
                    "batch_glob": "pbbatch_s2_*.json",
                    "out_prefix": "pbverdict_s2",
                    "validate_kind": "parallel_blind_s2",
                    "prompt_template": "Read {IN_FILE} -> {OUT_FILE}",
                    "run_dir": str(rdir),
                }
            )
            all_files, pending, skipped = wrc.plan_pending_batches(cfg)
            self.assertEqual(len(all_files), 2)
            self.assertEqual(skipped, 1)
            self.assertEqual(len(pending), 1)
            prompt = wrc.render_worker_prompt(cfg.prompt_template, pending[0][1], pending[0][2], cfg.validate_kind)
            self.assertIn("ANTI-HANG RULE", prompt)

            flags = wrc.detect_wave_red_flags(
                [
                    {"out_file": "a", "status": "timeout", "error": "t1"},
                    {"out_file": "b", "status": "error", "error": "e2"},
                ],
                [
                    {"out_file": "a", "status": "timeout", "error": "t1"},
                    {"out_file": "b", "status": "error", "error": "e2"},
                ],
                fail_pause_threshold=2,
            )
            self.assertTrue(any(f["kind"] == "chunk_failure_cluster" for f in flags))
            rp = wrc.write_wave_pause_report(rdir, "parallel_blind_s2", flags, ["pbbatch_s2_02.json"], 1, 2)
            self.assertTrue(rp.exists())


if __name__ == "__main__":
    unittest.main()
