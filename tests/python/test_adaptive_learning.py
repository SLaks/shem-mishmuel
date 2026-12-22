"""Offline regression tests for self-healing adaptive pipeline learning (`smlib.adaptive_learning` & all 7 pipelines)."""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import assemble_and_merge as aam
import authority_cue_scanner as acs
import citation_zone_matcher as czm
import detect_typos as dt
import merge_vague_citations as mvc
import parallel_retriever as pr
import pipeline_learning_cli as plc
import resolve_unresolved_citations as ruc
import select_and_prepare_vague_blind as spvb
import source_license_resolver as slr
import temporal_selfref_resolver as tsr
from smlib.adaptive_learning import (
    PIPELINE_POLICIES,
    AdaptiveLearningStore,
    make_core_pair_key,
    record_typo_run_feedback,
)
from smlib.blind import GateError


class TestAdaptiveLearningStoreCore(unittest.TestCase):
    def test_promotion_hysteresis_pin_revoke_idempotency_and_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "pipeline_learning.json"
            store = AdaptiveLearningStore.load(lp)

            # Policy for typo.known_good_words: reject, min_count=2, min_distinct_sources=2, min_rate=0.90
            prev, new = store.record_observation(
                "typo", "known_good_words", "קושטא", outcome="reject", source_id="m1", run_id="r1"
            )
            self.assertEqual((prev, new), ("observing", "observing"))
            self.assertNotIn("קושטא", store.get_active_set("typo", "known_good_words"))

            # Same source again -> still only 1 distinct source -> not promoted yet
            prev, new = store.record_observation(
                "typo", "known_good_words", "קושטא", outcome="reject", source_id="m1", run_id="r1"
            )
            self.assertEqual(new, "observing")

            # Second distinct source -> promoted!
            prev, new = store.record_observation(
                "typo", "known_good_words", "קושטא", outcome="reject", source_id="m2", run_id="r2"
            )
            self.assertEqual((prev, new), ("observing", "promoted"))
            self.assertIn("קושטא", store.get_active_set("typo", "known_good_words"))

            # Hysteresis / auto-demotion when later run accepts it as a real typo (drops rate to 2/3 = 0.67 < 0.90)
            prev, new = store.record_observation(
                "typo", "known_good_words", "קושטא", outcome="accept", source_id="m3", run_id="r3"
            )
            self.assertEqual((prev, new), ("promoted", "observing"))
            self.assertNotIn("קושטא", store.get_active_set("typo", "known_good_words"))

            # Protected keys stay observing despite repeated rejections
            for i in range(4):
                _, st = store.record_observation(
                    "typo",
                    "known_good_geresh",
                    "כמ'",
                    outcome="reject",
                    source_id=f"m{i}",
                    protected_keys={"כמ'"},
                )
                self.assertEqual(st, "observing")

            # Human pin & revoke are immutable under subsequent automatic observations
            store.pin("typo", "known_good_words", "דאיתא", note="manual test pin")
            store.record_observation("typo", "known_good_words", "דאיתא", outcome="accept", source_id="m9")
            self.assertIn("דאיתא", store.get_active_set("typo", "known_good_words"))

            store.revoke("typo", "known_good_words", "שבוש", note="manual test revoke")
            for i in range(4):
                store.record_observation("typo", "known_good_words", "שבוש", outcome="reject", source_id=f"mx{i}")
            self.assertNotIn("שבוש", store.get_active_set("typo", "known_good_words"))

            # Run idempotency
            self.assertFalse(store.has_applied_run("typo", "run-a"))
            store.mark_run_applied("typo", "run-a")
            self.assertTrue(store.has_applied_run("typo", "run-a"))

            # Drift alert when >= 20 samples and < 15% precision
            for _ in range(19):
                store.record_channel_metric("typo", "noisy_chan", outcome="rejected")
            store.record_channel_metric("typo", "noisy_chan", outcome="accepted")
            alerts = store.detect_channel_drift()
            self.assertEqual(len(alerts), 1)
            self.assertEqual(alerts[0]["channel"], "noisy_chan")

            # Save + reload roundtrip & corrupt file resilience
            store.save()
            reloaded = AdaptiveLearningStore.load(lp)
            self.assertIn("דאיתא", reloaded.get_active_set("typo", "known_good_words"))
            self.assertTrue(reloaded.has_applied_run("typo", "run-a"))
            self.assertEqual(set(reloaded.summary_report()["pipelines"].keys()), set(PIPELINE_POLICIES.keys()))

            bad_lp = Path(td) / "corrupt.json"
            bad_lp.write_text("{not valid json", encoding="utf-8")
            recovered = AdaptiveLearningStore.load(bad_lp)
            self.assertEqual(recovered.get_active_set("typo", "known_good_words"), set())


class TestTypoSelfHealingIntegration(unittest.TestCase):
    def test_typo_feedback_and_scan_suppression_plus_ocr_pair_boost(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            lp = tdir / "pipeline_learning.json"
            store = AdaptiveLearningStore.load(lp)

            # Synthetic canary-verified feedback:
            # 1) Canary decoy must NEVER be learned
            # 2) Repeated false_positive known word across 2 maamarim -> promoted to known_good_words
            # 3) Repeated false_positive reduplication -> promoted to known_good_reduplications
            # 4) Repeated false_positive nikud homograph rule -> promoted to suppressed_homograph_rules
            # 5) Repeated accepted OCR pair -> promoted to learned_ocr_pairs
            candidates = [
                {
                    "tid": "canary-decoy-1",
                    "maamar_id": "m1",
                    "original_he": "קנרי",
                    "channels": ["corpus_hapax"],
                    "context_raw": "canary",
                },
                {
                    "tid": "t-kw-1",
                    "maamar_id": "bereshis-5671-01",
                    "original_he": "איצטריך",
                    "channels": ["corpus_hapax"],
                    "context_raw": "דאי איצטריך למימר",
                },
                {
                    "tid": "t-kw-2",
                    "maamar_id": "bereshis-5671-02",
                    "original_he": "איצטריך",
                    "channels": ["sefaria_berel"],
                    "context_raw": "וגם איצטריך לפרש",
                },
                {
                    "tid": "t-dup-1",
                    "maamar_id": "bereshis-5671-01",
                    "original_he": "והנה והנה",
                    "channels": ["dittography"],
                    "context_raw": "והנה והנה בא",
                },
                {
                    "tid": "t-dup-2",
                    "maamar_id": "bereshis-5671-02",
                    "original_he": "והנה והנה",
                    "channels": ["dittography"],
                    "context_raw": "והנה והנה שם",
                },
                {
                    "tid": "t-nh-1",
                    "maamar_id": "bereshis-5671-01",
                    "original_he": "מראה",
                    "channels": ["nikud_homograph"],
                    "signals": {"nikud_homograph_hint": {"rule": "mar_eh_vision_vs_mirror"}},
                },
                {
                    "tid": "t-nh-2",
                    "maamar_id": "bereshis-5671-01",
                    "original_he": "מראה",
                    "channels": ["nikud_homograph"],
                    "signals": {"nikud_homograph_hint": {"rule": "mar_eh_vision_vs_mirror"}},
                },
                {
                    "tid": "t-nh-3",
                    "maamar_id": "bereshis-5671-02",
                    "original_he": "מראה",
                    "channels": ["nikud_homograph"],
                    "signals": {"nikud_homograph_hint": {"rule": "mar_eh_vision_vs_mirror"}},
                },
                {
                    "tid": "t-ocr-1",
                    "maamar_id": "bereshis-5671-01",
                    "original_he": "בםנה",
                    "channels": ["ocr_confusion", "corpus_hapax"],
                },
                {
                    "tid": "t-ocr-2",
                    "maamar_id": "bereshis-5671-02",
                    "original_he": "בםנה",
                    "channels": ["ocr_confusion"],
                },
                {
                    "tid": "t-ocr-3",
                    "maamar_id": "bereshis-5671-03",
                    "original_he": "בםנה",
                    "channels": ["ocr_confusion"],
                },
            ]
            triage_verdicts = {
                "canary-decoy-1": {"tid": "canary-decoy-1", "decision": "false_positive"},
                "t-kw-1": {"tid": "t-kw-1", "decision": "false_positive"},
                "t-kw-2": {"tid": "t-kw-2", "decision": "false_positive"},
                "t-dup-1": {"tid": "t-dup-1", "decision": "false_positive"},
                "t-dup-2": {"tid": "t-dup-2", "decision": "false_positive"},
                "t-nh-1": {"tid": "t-nh-1", "decision": "false_positive"},
                "t-nh-2": {"tid": "t-nh-2", "decision": "false_positive"},
                "t-nh-3": {"tid": "t-nh-3", "decision": "false_positive"},
                "t-ocr-1": {"tid": "t-ocr-1", "decision": "confirmed_typo", "suggested_he": "בסנה"},
                "t-ocr-2": {"tid": "t-ocr-2", "decision": "confirmed_typo", "suggested_he": "בסנה"},
                "t-ocr-3": {"tid": "t-ocr-3", "decision": "confirmed_typo", "suggested_he": "בסנה"},
            }
            blind_key_items = [
                {"bid": "b-can", "tid": "canary-decoy-1", "is_canary": True},
                {
                    "bid": "b-1",
                    "tid": "t-ocr-1",
                    "maamar_id": "bereshis-5671-01",
                    "proposed_he": "בסנה",
                    "is_canary": False,
                },
                {
                    "bid": "b-2",
                    "tid": "t-ocr-2",
                    "maamar_id": "bereshis-5671-02",
                    "proposed_he": "בסנה",
                    "is_canary": False,
                },
                {
                    "bid": "b-3",
                    "tid": "t-ocr-3",
                    "maamar_id": "bereshis-5671-03",
                    "proposed_he": "בסנה",
                    "is_canary": False,
                },
            ]
            blind_verdicts = {
                "b-can": {"bid": "b-can", "v": "rejected"},
                "b-1": {"bid": "b-1", "v": "accepted", "suggested_he": "בסנה"},
                "b-2": {"bid": "b-2", "v": "accepted", "suggested_he": "בסנה"},
                "b-3": {"bid": "b-3", "v": "accepted", "suggested_he": "בסנה"},
            }

            stats = record_typo_run_feedback(
                store,
                "typo_test_r1",
                candidates=candidates,
                triage_verdicts=triage_verdicts,
                blind_key_items=blind_key_items,
                blind_verdicts=blind_verdicts,
                protected_geresh=dt._GERESH_TYPO_WATCHLIST,
            )
            self.assertFalse(stats["skipped_already_applied"])
            store.save()

            self.assertNotIn("קנרי", store.doc["pipelines"]["typo"]["known_good_words"])
            self.assertIn("איצטריך", store.get_active_set("typo", "known_good_words"))
            self.assertIn("והנה", store.get_active_set("typo", "known_good_reduplications"))
            self.assertIn("mar_eh_vision_vs_mirror:מראה", store.get_active_set("typo", "suppressed_homograph_rules"))
            self.assertEqual(store.get_active_payloads("typo", "learned_ocr_pairs")["בםנה"]["suggested_he"], "בסנה")

            # Verify scan_corpus_candidates honors learning_path and isolates outside-repo temp dirs when None
            shard_p = tdir / "bereshis-5671-03.json"
            shard_doc = {
                "maamar_id": "bereshis-5671-03",
                "section_id": "bereshis",
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "והנה והנה איצטריך למימר בענין בםנה הקדוש",
                        "source_nikud": "וְהִנֵּה וְהִנֵּה אִיצְטְרִיךְ לְמֵימַר בְּעִנְיַן בָּםְנֶה הַקָּדוֹשׁ",
                        "typos": [],
                    }
                ],
                "citations": [],
            }
            empty_curated = tdir / "typo_overrides.json"
            empty_curated.write_text(json.dumps({"overrides": {}}), encoding="utf-8")
            empty_sqlite = tdir / "empty.sqlite"
            con = sqlite3.connect(str(empty_sqlite))
            con.execute("CREATE TABLE segments (sefaria_ref TEXT, category TEXT, he_text TEXT, he_consonants TEXT)")
            con.execute(
                "CREATE TABLE cited_refs (sefaria_ref TEXT, sefaria_url TEXT, work_he TEXT, category TEXT, he_text TEXT)"
            )
            con.commit()
            con.close()

            sm_counts_ov = Counter({"בסנה": 25, "אצטריך": 30, "למימר": 40, "בענין": 40, "הקדוש": 40, "והנה": 30})
            cls_counts_ov = Counter({"בסנה": 20, "אצטריך": 25, "הקדוש": 20})
            berel_ov = {("bereshis-5671-03", 1): [0.05] * 7}

            run_with_lrn = tdir / "run_with_lrn"
            res_lrn = dt.scan_corpus_candidates(
                run_with_lrn,
                shards_override=[(shard_p, shard_doc)],
                sm_counts_override=sm_counts_ov,
                classical_counts_override=cls_counts_ov,
                berel_scores_override=berel_ov,
                mlm_hits_override={},
                sqlite_path=empty_sqlite,
                typo_overrides_path=empty_curated,
                learning_path=lp,
            )
            cands_lrn = json.loads((run_with_lrn / "typo_candidates.json").read_text(encoding="utf-8"))["candidates"]
            origs_lrn = {c["original_he"]: c for c in cands_lrn}
            self.assertGreaterEqual(res_lrn["total_candidates"], 1)
            self.assertNotIn("והנה והנה", origs_lrn)
            self.assertNotIn("איצטריך", origs_lrn)
            self.assertIn("בםנה", origs_lrn)
            self.assertIn("learned_ocr_pair", origs_lrn["בםנה"]["channels"])
            self.assertEqual(origs_lrn["בםנה"]["signals"].get("learned_ocr_suggested_he"), "בסנה")

            run_no_lrn = tdir / "run_no_lrn"
            dt.scan_corpus_candidates(
                run_no_lrn,
                shards_override=[(shard_p, shard_doc)],
                sm_counts_override=sm_counts_ov,
                classical_counts_override=cls_counts_ov,
                berel_scores_override=berel_ov,
                mlm_hits_override={},
                sqlite_path=empty_sqlite,
                typo_overrides_path=empty_curated,
                learning_path=None,
            )
            cands_raw = json.loads((run_no_lrn / "typo_candidates.json").read_text(encoding="utf-8"))["candidates"]
            origs_raw = {c["original_he"] for c in cands_raw}
            self.assertIn("והנה והנה", origs_raw)
            self.assertIn("איצטריך", origs_raw)

    def test_cli_ingest_and_canary_gate_abort_leaves_store_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            lp = tdir / "pipeline_learning.json"
            run_dir = tdir / "typo_run_test"
            (run_dir / "typo_triage_authored").mkdir(parents=True)
            (run_dir / "typo_blind_verdicts").mkdir(parents=True)

            cands = [{"tid": "t1", "maamar_id": "m1", "original_he": "קושטא", "channels": ["corpus_hapax"]}]
            (run_dir / "typo_candidates.json").write_text(json.dumps({"candidates": cands}), encoding="utf-8")
            (run_dir / "typo_triage_authored" / "tverdict_01.json").write_text(
                json.dumps([{"tid": "t1", "decision": "false_positive"}]), encoding="utf-8"
            )
            (run_dir / "typo_blind_key.json").write_text(
                json.dumps({"items": [{"bid": "b-can", "tid": "canary-1", "is_canary": True}]}), encoding="utf-8"
            )
            # Corrupt canary verdict -> accepted decoy -> exceeds 3% -> MUST abort BEFORE writing lp
            (run_dir / "typo_blind_verdicts" / "tbverdict_01.json").write_text(
                json.dumps([{"bid": "b-can", "v": "accepted"}]), encoding="utf-8"
            )
            with mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(tdir / "issues.jsonl")}):
                with self.assertRaises(GateError):
                    plc.ingest_typo_run(run_dir, learning_path=lp)
            self.assertFalse(lp.exists())

            # Fix canary verdict -> passes gate -> writes lp cleanly
            (run_dir / "typo_blind_verdicts" / "tbverdict_01.json").write_text(
                json.dumps([{"bid": "b-can", "v": "rejected"}]), encoding="utf-8"
            )
            stats = plc.ingest_typo_run(run_dir, learning_path=lp)
            self.assertFalse(stats["skipped_already_applied"])
            self.assertTrue(lp.exists())

            # Re-run via CLI --pin / --revoke / --report
            rc = plc.main(["--learning-path", str(lp), "--pin", "typo", "known_good_words", "קושטא", "--report"])
            self.assertEqual(rc, 0)
            self.assertIn("קושטא", AdaptiveLearningStore.load(lp).get_active_set("typo", "known_good_words"))
            rc2 = plc.main(["--learning-path", str(lp), "--revoke", "typo", "known_good_words", "קושטא"])
            self.assertEqual(rc2, 0)
            self.assertNotIn("קושטא", AdaptiveLearningStore.load(lp).get_active_set("typo", "known_good_words"))


class TestRemainingSixPipelinesSelfHealing(unittest.TestCase):
    def test_parallel_feedback_and_prefilter_suppression(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            proposed = {
                "b-can": {
                    "maamar_id": "m1",
                    "cand": {
                        "kind": "canary_decoy",
                        "sefaria_ref": "Genesis 99:1",
                        "channels": ["cocitation"],
                        "shared_anchors": ["Rashi 1"],
                    },
                },
                "b-rej": {
                    "maamar_id": "m1",
                    "cand": {"sefaria_ref": "Genesis 1:1", "channels": ["dense_e5"], "shared_anchors": ["BadAnchor"]},
                },
                "b-acc": {
                    "maamar_id": "m2",
                    "cand": {
                        "sefaria_ref": "Genesis 2:1",
                        "channels": ["cocitation"],
                        "shared_anchors": ["GoodAnchor"],
                    },
                },
            }
            verdicts = {
                "b-can": {"scores": {"shared_anchor": 0, "conceptual_depth": 0, "pedagogical_value": 0, "total": 0}},
                "b-rej": {"scores": {"shared_anchor": 1, "conceptual_depth": 1, "pedagogical_value": 1, "total": 3}},
                "b-acc": {"scores": {"shared_anchor": 2, "conceptual_depth": 4, "pedagogical_value": 3, "total": 9}},
            }
            ikey = {"b-can": {"kind": "canary_decoy"}}
            res = pr.record_parallel_run_feedback(store, "par_r1", proposed, verdicts, internal_key=ikey)
            self.assertEqual(res["processed"], 2)
            # rejected_pairs has min_count=1 -> immediately promoted; canary never recorded
            self.assertIn("m1|Genesis 1:1", store.get_active_set("parallel", "rejected_pairs"))
            self.assertNotIn("m1|Genesis 99:1", store.doc["pipelines"]["parallel"]["rejected_pairs"])

            # Pin noisy_shared_anchors & test _apply_prefilter_and_enrich drops rejected pair and down-weights noisy anchor
            store.pin("parallel", "noisy_shared_anchors", "BadAnchor")
            good_txt = (
                "ביאור עמוק בענין יוסף הצדיק במצרים אשר עמד בניסיון גדול וזכה למלכות וקדושה רבה "
                "בדרך האמת והתורה והעבודה בבית יעקב"
            )
            con = sqlite3.connect(":memory:")
            con.execute(
                "CREATE TABLE segments (sefaria_ref TEXT, sefaria_url TEXT, book_he TEXT, author_he TEXT, category TEXT, intellectual_stream TEXT, he_text TEXT, he_consonants TEXT, he_ref TEXT, version_title TEXT)"
            )
            con.execute(
                "INSERT INTO segments VALUES ('Genesis 1:1', 'http://ex/1', 'בראשית', 'תורה', 'tanach', 'tanach', 'בראשית ברא אלהים את השמים ואת הארץ', 'בראשית ברא אלהים את השמים ואת הארץ', 'בראשית א׳:א׳', '')"
            )
            con.execute(
                "INSERT INTO segments VALUES ('Genesis 2:1', 'http://ex/2', 'בראשית', 'תורה', 'tanach', 'tanach', ?, ?, 'בראשית ב׳:א׳', '')",
                (good_txt, good_txt),
            )
            pool = {
                ("segments", "Genesis 1:1"): {
                    "score": 5.0,
                    "dense_cos": 0.0,
                    "channels": {"dense_e5"},
                    "cocite_anchors": [],
                    "cocite_anchor_labels": [],
                },
                ("segments", "Genesis 2:1"): {
                    "score": 4.0,
                    "dense_cos": 0.0,
                    "channels": {"cocitation"},
                    "shared_anchors": ["BadAnchor"],
                    "cocite_anchors": ["BadAnchor"],
                    "cocite_anchor_labels": ["עוגן"],
                },
            }
            unit = {
                "maamar_id": "m1",
                "section_id": "miketz",
                "segments": [{"seg_index": 1, "source_raw": "יוסף הצדיק במצרים והעבודה"}],
            }
            prof = pr.build_unit_profile(unit)
            enriched, _kept, dropped = pr._apply_prefilter_and_enrich(
                con,
                unit,
                prof,
                pool,
                {"יוסף": 2.0, "צדיק": 2.0, "מצרים": 2.0, "עבודה": 2.0},
                {},
                slr.SourceLicenseResolver(),
                False,
                False,
                False,
                set(),
                pr.RetrievalConfig(),
                rejected_pairs=store.get_active_set("parallel", "rejected_pairs"),
                noisy_refs=store.get_active_set("parallel", "noisy_target_refs"),
                noisy_anchors=store.get_active_set("parallel", "noisy_shared_anchors"),
            )
            con.close()
            self.assertGreaterEqual(dropped, 1)
            self.assertEqual([e["sefaria_ref"] for e in enriched], ["Genesis 2:1"])
            # BadAnchor caused 0.25x down-weight (4.0 * 0.25 = 1.0)
            self.assertEqual(enriched[0]["base_score"], 1.0)

    def test_vague_feedback_and_candidate_filtering_preserves_pinned_and_boosts_prior(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            store.pin("vague", "rejected_vague_refs", "Noisy Vague 1")
            store.pin("vague", "learned_cue_work_priors", "במדרש", payload={"work_prefix": "Bereishit Rabbah"})

            filtered = spvb.filter_vague_candidates_with_learning(
                [
                    {"sefaria_ref": "Noisy Vague 1", "score": 0.9},
                    {"sefaria_ref": "Other Safe 2", "score": 0.6},
                    {"sefaria_ref": "Sefat Emet, Vayetzei", "score": 0.55},
                    {"sefaria_ref": "Bereishit Rabbah 10:1", "score": 0.5},
                ],
                "במדרש",
                rejected_refs=store.get_active_set("vague", "rejected_vague_refs"),
                rejected_cue_targets=store.get_active_set("vague", "rejected_cue_targets"),
                cue_priors=store.get_active_payloads("vague", "learned_cue_work_priors"),
                pinned_ref="Sefat Emet, Vayetzei",
            )
            refs = [c["sefaria_ref"] for c in filtered]
            self.assertNotIn("Noisy Vague 1", refs)
            # pinned_ref is handled by cmd_prepare_author_batches up front and deduplicated here
            self.assertNotIn("Sefat Emet, Vayetzei", refs)
            self.assertEqual(refs, ["Bereishit Rabbah 10:1", "Other Safe 2"])

            inv_by_id = {"v1": {"vague_id": "v1", "maamar_id": "m1", "cue": "במדרש"}}
            authored = {"v1": {"vague_id": "v1", "resolution": "sefaria_match"}}
            bmeta = {
                "bid-can": {"vague_id": "v-can", "is_canary": True, "candidate_sefaria_ref": "BadCanary 1"},
                "bid-1": {"vague_id": "v1", "is_canary": False, "candidate_sefaria_ref": "Bereishit Rabbah 10:1"},
            }
            verdicts = {
                "bid-can": {"verdict": "rejected"},
                "bid-1": {"verdict": "accepted"},
            }
            res = mvc.record_vague_run_feedback(
                store, "vague_r1", inv_by_id, authored, bmeta, {"v1": "bid-1"}, verdicts
            )
            self.assertEqual(res["processed"], 1)
            self.assertNotIn("BadCanary 1", store.doc["pipelines"]["vague"]["rejected_vague_refs"])

    def test_authority_cue_selfref_hunter_and_core_citation_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)

            # Pipeline 4: authority_cue
            cue_res = acs.record_cue_rescan_feedback(
                store,
                "cue_r1",
                inv_by_id={
                    "c1": {
                        "cue_id": "c1",
                        "maamar_id": "m1",
                        "cue_token": 'רש"י',
                        "category": "commentary",
                        "clause_he": 'פרש"י',
                    },
                    "c2": {
                        "cue_id": "c2",
                        "maamar_id": "m2",
                        "cue_token": "הרב",
                        "category": "halacha",
                        "clause_he": "הרב חוזר",
                    },
                },
                authored={
                    "c1": {"cue_id": "c1", "resolution": "sefaria_match"},
                    "c2": {"cue_id": "c2", "resolution": "non_citational"},
                },
                blind_meta={
                    "bc": {"is_canary": True, "cue_id": "cc", "candidate_sefaria_ref": "Canary 1"},
                    "b1": {
                        "is_canary": False,
                        "cue_id": "c1",
                        "maamar_id": "m1",
                        "candidate_sefaria_ref": "Rashi on Genesis 1:1:1",
                    },
                },
                verdicts={
                    "bc": {"verdict": "rejected"},
                    "b1": {"verdict": "accepted"},
                },
            )
            self.assertEqual(cue_res["recorded"], 3)
            self.assertNotIn("Canary 1", store.doc["pipelines"]["authority_cue"]["rejected_cue_refs"])

            # Pipeline 5: temporal_selfref
            sref_res = tsr.record_selfref_feedback(
                store,
                "sref_r1",
                by_sid={
                    "s1": {
                        "sref_id": "s1",
                        "maamar_id": "m1",
                        "seg_index": 2,
                        "cue_kind": "prev_parsha",
                        "target_unit_ref": "Shem MiShmuel, Bereshit 1",
                        "source_anchor": {"exact_text": "כדאיתא לעיל"},
                    }
                },
                blind_meta={
                    "bc": {"is_canary": True, "sref_id": "sc"},
                    "b1": {"is_canary": False, "sref_id": "s1"},
                },
                verdicts={
                    "bc": {"verdict": "rejected"},
                    "b1": {"verdict": "rejected"},
                },
            )
            self.assertEqual(sref_res["recorded"], 2)
            self.assertIn("m1:2|Shem MiShmuel, Bereshit 1", store.get_active_set("selfref", "rejected_selfref_pairs"))

            # Pipeline 6: unresolved_hunter
            hun_res = ruc.record_unresolved_hunter_feedback(
                store,
                "hun_r1",
                s2_records=[
                    (
                        {"uid": "u-can", "ref_key": "CanaryWork 1", "provider": "ozar", "is_canary": True},
                        {"v": "rejected"},
                    ),
                    (
                        {"uid": "u1", "ref_key": "Avnei Nezer 99:1", "provider": "otzaria", "is_canary": False},
                        {"v": "rejected"},
                    ),
                ],
            )
            self.assertEqual(hun_res["recorded"], 2)
            self.assertIn("u1|Avnei Nezer 99:1", store.get_active_set("unresolved_hunter", "rejected_unresolved_pairs"))
            self.assertNotIn(
                "u-can|CanaryWork 1", store.doc["pipelines"]["unresolved_hunter"]["rejected_unresolved_pairs"]
            )

            # Pipeline 7: core_citation + Option-C parallel in assemble_and_merge
            norm_ex = czm.norm_cons("בְּרֵאשִׁית בָּרָא")
            core_res = aam.record_core_citation_feedback(
                store,
                "core_r1",
                internal_mapping={
                    "bc": {
                        "is_canary": True,
                        "connection_class": "citation",
                        "object_id": "c0",
                        "candidate_sefaria_ref": "Canary 2:2",
                        "shem_mishmuel_ref": "m1:1",
                    },
                    "b1": {
                        "is_canary": False,
                        "connection_class": "citation",
                        "object_id": "cit-m1-01",
                        "candidate_sefaria_ref": "Genesis 99:9",
                        "shem_mishmuel_ref": "m1:1",
                    },
                    "p1": {
                        "is_canary": False,
                        "connection_class": "parallel",
                        "object_id": "par-m1-01",
                        "candidate_sefaria_ref": "BadPar 3:3",
                        "shem_mishmuel_ref": "m1:1",
                    },
                },
                verdicts_by_bid={
                    "bc": {"v": "rejected"},
                    "b1": {"v": "rejected"},
                    "p1": {"v": "rejected", "sc": [1, 1, 1]},
                },
                anchor_by_obj_id={"cit-m1-01": norm_ex},
            )
            self.assertEqual(core_res["recorded"], 3)
            self.assertIn(
                make_core_pair_key(norm_ex, "Genesis 99:9"),
                store.get_active_set("core_citation", "rejected_citation_pairs"),
            )
            self.assertIn("m1|BadPar 3:3", store.get_active_set("parallel", "rejected_pairs"))
            self.assertNotIn("Canary 2:2", store.doc["pipelines"]["core_citation"]["rejected_citation_refs"])


if __name__ == "__main__":
    unittest.main()
