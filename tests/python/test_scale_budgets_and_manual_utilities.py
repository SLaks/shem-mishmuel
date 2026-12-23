#!/usr/bin/env python3
"""Offline unit and regression tests for self-triggering scale budgets, manual utilities, Otzaria preflight, and pure --dry-run hygiene."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import audit_corpus_health as ach
import clean_corpus_glosses as ccg
import expand_parallel_corpus as epc
import ingest_otzaria_parallels as iop
import rashei_tevos_resolver as rtr
import sefaria_export_ingester as sei
from smlib import pipeline_manifest as pm
from smlib import scale_budgets as sb
from smlib.schemas import ScaleBudgetRule


def _minimal_shard_doc(mid: str, seg_raw: str, glosses: list[dict[str, object]]) -> dict[str, object]:
    return {
        "schema_version": "2.0.0",
        "maamar_id": mid,
        "section": "vayeshev",
        "year": {"hebrew": 'תרע"ה', "numeric": 5675},
        "title": {"header_he": 'לשנת תרע"ה', "occasion_he": "פרשת וישב"},
        "provenance": {"sefaria_ref": "Shem MiShmuel, Vayeshev 1"},
        "mavo": {
            "core_yesod_he": "יסוד",
            "kushyos": [],
            "halacha_bridge_he": "גשר",
            "avodah_takeaway_he": "עבודה",
        },
        "segments": [
            {
                "seg_index": 1,
                "sefaria_segment_ref": "Shem MiShmuel, Vayeshev 1:1",
                "discourse_role": "guf",
                "source_raw": seg_raw,
                "source_nikud": seg_raw,
                "step_he": "סיכום",
                "rashei_tevos": [],
                **({"glosses_he": glosses} if glosses else {}),
            }
        ],
        "citations": [],
        "parallels": [],
        "topics": [],
    }


class TestScaleBudgetsAndGraduation(unittest.TestCase):
    def test_live_repo_scale_budgets_pass_with_zero_exceeded(self) -> None:
        report = sb.evaluate_scale_budgets(repo_root=ROOT, include_build_outputs=False)
        self.assertEqual(report.exceeded, ())
        self.assertGreaterEqual(len(report.results), 8)

    def test_warn_exceeded_and_superseded_transitions_across_all_metrics(self) -> None:
        custom_rules = (
            ScaleBudgetRule(
                budget_id="raw_rule",
                target_glob="data/indexes/test_raw.json",
                metric="raw_bytes",
                warn_threshold=100,
                hard_limit=200,
                superseded_when_path_exists="data/indexes/test_raw/manifest.json",
                remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
                remediation_action="Shard test_raw.json by section.",
            ),
            ScaleBudgetRule(
                budget_id="gz_rule",
                target_glob="data/indexes/test_gz.json",
                metric="gzip_bytes",
                warn_threshold=80,
                hard_limit=150,
                remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
                remediation_action="Compact test_gz.json edge tables.",
            ),
            ScaleBudgetRule(
                budget_id="count_rule",
                target_glob="data/maamarim/**/*.json",
                metric="file_count",
                warn_threshold=2,
                hard_limit=4,
                superseded_when_path_exists="data/indexes/search/manifest.json",
                remediation_skill=".agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets",
                remediation_action="Emit search posting shards.",
            ),
            ScaleBudgetRule(
                budget_id="dir_rule",
                target_glob="dist/assets",
                metric="dir_total_bytes",
                warn_threshold=100,
                hard_limit=200,
                optional_target=True,
                remediation_skill=".agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets",
                remediation_action="Split routes with React.lazy().",
            ),
        )

        with tempfile.TemporaryDirectory() as td:
            troot = Path(td)
            idx_dir = troot / "data" / "indexes"
            maam_dir = troot / "data" / "maamarim" / "vayeshev"
            idx_dir.mkdir(parents=True)
            maam_dir.mkdir(parents=True)

            # 1. Warn state on raw_rule (120 B), ok on gz_rule, warn on count_rule (2 files), missing_optional on dir_rule
            (idx_dir / "test_raw.json").write_bytes(b"x" * 120)
            (idx_dir / "test_gz.json").write_bytes(b"abc")
            (maam_dir / "a.json").write_text("{}", encoding="utf-8")
            (maam_dir / "b.json").write_text("{}", encoding="utf-8")

            rep1 = sb.evaluate_scale_budgets(repo_root=troot, rules=custom_rules)
            by_id1 = {r.budget_id: r for r in rep1.results}
            self.assertEqual(by_id1["raw_rule"].status, "warn")
            self.assertEqual(by_id1["gz_rule"].status, "ok")
            self.assertEqual(by_id1["count_rule"].status, "warn")
            self.assertEqual(by_id1["dir_rule"].status, "missing_optional")
            warn_txt = sb.format_warn_budget_notice(by_id1["raw_rule"])
            self.assertIn("Shard test_raw.json by section.", warn_txt)

            # 2. Exceeded state when raw_rule >= 200 and dist/assets >= 200 + leaked corpus chunk
            (idx_dir / "test_raw.json").write_bytes(b"x" * 250)
            # Random incompressible payload for gzip > 150
            incompressible = bytes((i * 73 + 19) % 251 for i in range(400))
            self.assertGreaterEqual(len(gzip.compress(incompressible, compresslevel=6)), 150)
            (idx_dir / "test_gz.json").write_bytes(incompressible)
            dist_assets = troot / "dist" / "assets"
            dist_assets.mkdir(parents=True)
            (dist_assets / "main-AbCd1234.js").write_bytes(b"console.log('app');" + b"a" * 210)
            (dist_assets / "vayeshev-5671-01-Zz99.js").write_bytes(b'export default {"sefaria_segment_ref":"X"};')

            rep2 = sb.evaluate_scale_budgets(repo_root=troot, rules=custom_rules)
            by_id2 = {r.budget_id: r for r in rep2.results}
            self.assertEqual(by_id2["raw_rule"].status, "exceeded")
            self.assertEqual(by_id2["gz_rule"].status, "exceeded")
            self.assertEqual(by_id2["dir_rule"].status, "exceeded")
            self.assertEqual(rep2.bundled_corpus_chunks_in_dist_assets, ("vayeshev-5671-01-Zz99.js",))
            err_txt = sb.format_exceeded_budget_error(by_id2["raw_rule"])
            self.assertIn("Required sharding refactor", err_txt)
            self.assertIn("shem-mishmuel-python-dev", err_txt)

            # 3. Graduation to `superseded` once sharded manifest path exists!
            (idx_dir / "test_raw").mkdir()
            (idx_dir / "test_raw" / "manifest.json").write_text("{}", encoding="utf-8")
            (idx_dir / "search").mkdir()
            (idx_dir / "search" / "manifest.json").write_text("{}", encoding="utf-8")

            rep3 = sb.evaluate_scale_budgets(repo_root=troot, rules=custom_rules)
            by_id3 = {r.budget_id: r for r in rep3.results}
            self.assertEqual(by_id3["raw_rule"].status, "superseded")
            self.assertEqual(by_id3["count_rule"].status, "superseded")

    def test_health_telemetry_surfaces_scale_budget_alerts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            troot = Path(td)
            shards_dir = troot / "data" / "maamarim"
            shards_dir.mkdir(parents=True)
            # Missing non-optional index files under synthetic root report exceeded
            telemetry = ach._build_scale_budgets_telemetry(shards_dir)
            self.assertIn("warning_count", telemetry)
            self.assertIn("exceeded_count", telemetry)
            exceeded_cnt = telemetry["exceeded_count"]
            if not isinstance(exceeded_cnt, int):
                self.fail(f"Expected int exceeded_count, got {type(exceeded_cnt)!r}")
            self.assertGreaterEqual(exceeded_cnt, 1)


class TestManualUtilitiesDryRunAndPreflight(unittest.TestCase):
    def test_all_manual_utilities_have_valid_contracts(self) -> None:
        self.assertEqual(pm.validate_manifest_dag(repo_root=ROOT), [])
        self.assertEqual(pm.validate_script_classification(repo_root=ROOT), [])
        self.assertGreaterEqual(len(pm.MANUAL_UTILITIES), 15)
        for mu in pm.MANUAL_UTILITIES:
            self.assertTrue((ROOT / mu.entrypoint).is_file(), mu.entrypoint)
            self.assertEqual(pm.get_manual_utility(mu.utility_id), mu)

    def test_dry_run_creates_zero_directories_or_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            otz_dir = base / "otzaria"
            cocite_dir = base / "cocite"
            pw_dir = base / "pw"
            pw_idx_dir = base / "pw_idx"
            sm_full_dir = base / "sm_full"
            raw_export_dir = base / "export_raw"
            works_dir = raw_export_dir / "works"
            links_dir = raw_export_dir / "links"
            misc_dir = raw_export_dir / "misc"
            cat_cache = raw_export_dir / "catalog.json"
            empty_maam = base / "empty_maamarim"
            empty_maam.mkdir()

            with (
                mock.patch.object(iop.esr, "OTZARIA_DIR", otz_dir),
                mock.patch.object(iop, "_load_otzaria_catalog_map", return_value={}),
            ):
                res_otz = iop.fetch_gap_works(dry_run=True)
                self.assertGreaterEqual(res_otz["total_otzaria"], 1)
                self.assertFalse(otz_dir.exists())

            with (
                mock.patch.object(epc, "COCITE_DIR", cocite_dir),
                mock.patch.object(epc, "PW_DIR", pw_dir),
                mock.patch.object(epc, "PW_IDX_DIR", pw_idx_dir),
                mock.patch.object(epc, "SM_FULL_DIR", sm_full_dir),
                mock.patch.object(epc, "DATA_MAAMARIM", empty_maam),
                mock.patch.object(epc, "DB_PATH", base / "nonexistent.sqlite"),
                mock.patch.object(epc, "RAW_DIR", base / "nonexistent_raw"),
            ):
                epc.fetch_cocitations_phase(dry_run=True)
                epc.fetch_parallel_works_phase(dry_run=True)
                epc.fetch_shem_mishmuel_phase(dry_run=True)
                self.assertFalse(cocite_dir.exists())
                self.assertFalse(pw_dir.exists())
                self.assertFalse(pw_idx_dir.exists())
                self.assertFalse(sm_full_dir.exists())

            with (
                mock.patch.object(sei, "RAW_EXPORT_DIR", raw_export_dir),
                mock.patch.object(sei, "WORKS_DIR", works_dir),
                mock.patch.object(sei, "LINKS_DIR", links_dir),
                mock.patch.object(sei, "MISC_DIR", misc_dir),
                mock.patch.object(sei, "CATALOG_CACHE", cat_cache),
                mock.patch.object(sei, "list_gcs_objects", return_value=[]),
            ):
                res_exp = sei.fetch_export_phase(dry_run=True)
                self.assertEqual(res_exp["works_planned"], 0)
                self.assertFalse(raw_export_dir.exists())
                self.assertFalse(works_dir.exists())
                self.assertFalse(links_dir.exists())
                self.assertFalse(misc_dir.exists())
                self.assertFalse(cat_cache.exists())

    def test_otzaria_preflight_detects_indexed_and_missing_targets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_p = base / "test_sefaria.sqlite"
            otz_dir = base / "otzaria_cache"
            otz_dir.mkdir()

            targets = epc.get_works_registry().iter_otzaria_targets()
            self.assertGreaterEqual(len(targets), 2)
            first_work, _first_rp = targets[0]
            _second_work, second_rp = targets[1]

            # Populate first_work in SQLite external_segments, and second_rp in disk cache
            con = sqlite3.connect(db_p)
            try:
                con.execute("CREATE TABLE external_segments (ext_ref TEXT PRIMARY KEY, provider TEXT, work_he TEXT)")
                con.execute(
                    "INSERT INTO external_segments (ext_ref, provider, work_he) VALUES (?, 'otzaria', ?)",
                    ("Otzaria:Test#1", first_work.sefer_he),
                )
                con.commit()
            finally:
                con.close()

            (otz_dir / f"{iop.esr.safe_slug(second_rp)}.json").write_text("{}", encoding="utf-8")

            report = epc.check_otzaria_targets_coverage(
                db_path=db_p,
                otzaria_dir=otz_dir,
                dry_run=True,
            )
            self.assertEqual(report.total_targets, len(targets))
            self.assertEqual(report.cached_on_disk, 1)
            self.assertGreaterEqual(report.indexed_in_sqlite, 1)
            self.assertNotIn(second_rp, report.missing_uncached_repo_paths)

    def test_clean_corpus_glosses_is_idempotent_across_repeat_runs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data_dir = base / "data"
            shards_dir = data_dir / "maamarim" / "vayeshev"
            shards_dir.mkdir(parents=True)
            ov_path = base / "curated_gloss_overrides.json"
            ov_path.write_text(
                json.dumps(
                    {
                        "trims": [
                            {
                                "maamar_id": "vayeshev-5675-01",
                                "seg_index": 1,
                                "old_phrase_he": "מילתא דבדיחותא גדולה",
                                "new_phrase_he": "מילתא דבדיחותא",
                                "new_gloss_he": "דבר צחות ופתיחה",
                            }
                        ],
                        "obvious_drops": [
                            {
                                "maamar_id": "vayeshev-5675-01",
                                "seg_index": 1,
                                "phrase_he": "ענין גדול",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            raw_seg = "וישב יעקב מילתא דבדיחותא גדולה ועוד ענין גדול מאוד."
            pos_trim = raw_seg.index("מילתא דבדיחותא גדולה")
            pos_drop = raw_seg.index("ענין גדול")
            shard_doc = _minimal_shard_doc(
                "vayeshev-5675-01",
                raw_seg,
                [
                    {
                        "char_start": pos_trim,
                        "char_end": pos_trim + len("מילתא דבדיחותא גדולה"),
                        "phrase_he": "מילתא דבדיחותא גדולה",
                        "gloss_he": "ישן",
                    },
                    {
                        "char_start": pos_drop,
                        "char_end": pos_drop + len("ענין גדול"),
                        "phrase_he": "ענין גדול",
                        "gloss_he": "ברור מאליו",
                    },
                ],
            )
            sp = shards_dir / "vayeshev-5675-01.json"
            sp.write_text(json.dumps(shard_doc, ensure_ascii=False), encoding="utf-8")

            with (
                mock.patch.object(ccg, "DATA_DIR", data_dir),
                mock.patch.object(ccg, "SHARDS_DIR", data_dir / "maamarim"),
                mock.patch.object(ccg, "MANIFEST_PATH", data_dir / "manifest.json"),
                mock.patch.object(rtr, "load_contextual_overrides", return_value={}),
            ):
                # First --apply trims phrase 1 and drops obvious phrase 2
                rc1 = ccg.run_cleanup(
                    apply=True,
                    overrides_path=ov_path,
                    sqlite_path=base / "empty.sqlite",
                )
                self.assertEqual(rc1, 0)
                after1 = json.loads(sp.read_text(encoding="utf-8"))
                gl1 = after1["segments"][0]["glosses_he"]
                self.assertEqual(len(gl1), 1)
                self.assertEqual(gl1[0]["phrase_he"], "מילתא דבדיחותא")

                # Second --apply and --dry-run succeed idempotently with 0 modifications!
                rc2 = ccg.run_cleanup(
                    apply=False,
                    overrides_path=ov_path,
                    sqlite_path=base / "empty.sqlite",
                )
                self.assertEqual(rc2, 0)
                rc3 = ccg.run_cleanup(
                    apply=True,
                    overrides_path=ov_path,
                    sqlite_path=base / "empty.sqlite",
                )
                self.assertEqual(rc3, 0)
                self.assertEqual(json.loads(sp.read_text(encoding="utf-8"))["segments"][0]["glosses_he"], gl1)


if __name__ == "__main__":
    unittest.main()
