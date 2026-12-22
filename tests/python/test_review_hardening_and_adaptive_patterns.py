"""Regression tests for Phase 4 SSOT, adaptive patterns, canary gates, and poisoning defenses."""

from __future__ import annotations

import contextlib
import io
import json
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (str(SCRIPTS_DIR), str(PIPELINE_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_external_cocitations as bec
import citation_expounder_pipeline as cep
import enrich_phase2_apparatus as ep2
import ocr_scan_witness as osw
import verify_stage_outputs as vso
from smlib import adaptive_patterns as ap
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    is_plausible_rt_expansion,
    sync_rt_overrides_to_learning,
)
from smlib.blind import GateError
from smlib.collective_motifs import (
    _ATTRIBUTION_VERBS_PREFIX_FREE,
    compile_vague_cue_pattern,
)
from smlib.schemas import (
    ExpounderV2BlindVerdict,
    ExternalResolutionFeedback,
    SpanEdgeFeedback,
    ZoneCompatibilityOutcome,
)


class TestAdaptivePatternsRegistry(unittest.TestCase):
    def test_seed_registry_contains_all_ten_groups(self) -> None:
        reg = ap.load_pattern_seed_registry()
        expected = {
            "corrupt_rt_prefixes",
            "citation_highlight_stop_words",
            "citation_highlight_drop_abbr",
            "citation_highlight_trailing_dangling",
            "citation_highlight_leading_meta",
            "diyuk_single_skip",
            "diyuk_trailing_meta",
            "authority_framing_cues_he",
            "typo_citation_cue_stopwords",
            "beit_abba_stop_stems",
        }
        self.assertTrue(expected.issubset(set(reg.patterns.keys())))
        for pid in expected:
            self.assertGreater(len(reg.patterns[pid].seeds), 0, pid)

    def test_overlay_add_suppress_regex_and_audit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lrn = Path(td) / "pipeline_learning.json"
            store = AdaptiveLearningStore.load(lrn)
            pid = "diyuk_single_skip"
            seed = ap.get_seed_pattern_set(pid)
            sample_seed = next(iter(sorted(seed)))
            novel_tok = "בדיקה"

            # Singleton observation should NOT promote yet
            ap.record_pattern_feedback(
                store,
                pattern_id=pid,
                tokens=[novel_tok],
                action="add",
                source_id="m-01",
                run_id="r1",
            )
            self.assertNotIn(novel_tok, ap.get_effective_pattern_tokens(pid, store))

            # Repeat across distinct sources + runs until promoted
            for idx in range(2, 6):
                ap.record_pattern_feedback(
                    store,
                    pattern_id=pid,
                    tokens=[novel_tok],
                    action="add",
                    source_id=f"m-{idx:02d}",
                    run_id=f"r{idx}",
                )
                ap.record_pattern_feedback(
                    store,
                    pattern_id=pid,
                    tokens=[sample_seed],
                    action="suppress",
                    source_id=f"m-{idx:02d}",
                    run_id=f"rs{idx}",
                )
            eff = ap.get_effective_pattern_tokens(pid, store)
            self.assertIn(novel_tok, eff)
            self.assertNotIn(sample_seed, eff)

            rx = ap.compile_adaptive_regex(pid, store)
            self.assertIsNotNone(rx.search(novel_tok))
            self.assertIsNone(rx.search(sample_seed))

            stats = ap.audit_pattern_registry_stats(store)
            self.assertIn(pid, stats)
            self.assertGreaterEqual(stats[pid]["learned_additions"], 1)
            self.assertGreaterEqual(stats[pid]["learned_suppressions"], 1)

    def test_empty_compiled_regex_never_matches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            pid = "diyuk_trailing_meta"
            for tok in ap.get_seed_pattern_set(pid):
                key = ap.make_pattern_overlay_key(pid, tok)
                store.pin("pattern_registry", "suppressed_pattern_tokens", key, note="test suppress all")
            rx = ap.compile_adaptive_regex(pid, store)
            self.assertIsNone(rx.search("א"))
            self.assertIsNone(rx.search("שלום"))


class TestAdaptiveLearningHardening(unittest.TestCase):
    def test_rt_plausibility_accepts_valid_and_rejects_poisoned(self) -> None:
        valid_pairs = [
            ('כ"ה', "עשרים וחמשה"),
            ('נ"ב', "חמשים ושנים"),
            ('ופ"ו', "ושמונים ושישה"),
            ('שמ"ב', "שארבעים ושנים"),
            ('ט"ו', "חמש עשרה"),
            ('וכמ"ש', "כמו שכתוב"),
            ('כמ"ש', "וכמו שכתוב"),
            ("אד'", "שם אדני"),
            ('טו"ת', 'תביעות וטענות (טו"ת)'),
            ('זלללה"ה', "זכרונו לברכה לחיי העולם הבא"),
            ('יצה"ט', "יצר טוב"),
            ('דא"א', "דאי אפשר"),
            ('בר"ה', "בראש השנה"),
            ('שע"ש', "שעל שם"),
        ]
        for abbr, exp in valid_pairs:
            with self.subTest(abbr=abbr, exp=exp):
                self.assertTrue(is_plausible_rt_expansion(abbr, exp))

        poisoned_pairs = [
            ('וכמ"ש', "עבודה זרה"),
            ('או"ח', "וכמו שכתוב"),
            ('ט"ו', "על זה"),
            ('י"ט', "רבי יוחנן"),
            ('ע"מ', "דאי אפשר"),
            ('א"ע', "כמו שכתוב"),
            ('כמ"ש', "על שם"),
            ('כמ"ש', "אחת עשרה"),
            ('א"א', "את עצמו"),
            ("בר'", "רבי יוסי"),
            ('ב"ב', "דבר אחר"),
            ('בכ"ג', "בן חלפתא"),
        ]
        for abbr, exp in poisoned_pairs:
            with self.subTest(abbr=abbr, exp=exp):
                self.assertFalse(is_plausible_rt_expansion(abbr, exp))

    def test_zone_and_span_feedback_avoid_dual_mirror_writes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            store.record_zone_feedback(
                "rz1",
                [
                    ZoneCompatibilityOutcome(
                        zone_id="bavli",
                        cue_tok='בש"ס',
                        sefaria_ref="Shabbat 21b:1",
                        category="bavli",
                        accepted=True,
                        maamar_id="chanukah-5671-01",
                    )
                ],
            )
            cz = store.doc["pipelines"]["citation_zone"]
            self.assertIn("bavli=>bavli", cz["learned_zone_ref_compat"])
            self.assertNotIn("bavli=>bavli", cz["rejected_zone_ref_pairs"])

            # Now record counter-evidence -> should update existing opposite bucket
            store.record_zone_feedback(
                "rz2",
                [
                    ZoneCompatibilityOutcome(
                        zone_id="bavli",
                        cue_tok='בש"ס',
                        sefaria_ref="Shabbat 21b:1",
                        category="bavli",
                        accepted=False,
                        maamar_id="chanukah-5672-01",
                    )
                ],
            )
            self.assertEqual(cz["learned_zone_ref_compat"]["bavli=>bavli"]["rejects"], 1)
            self.assertIn("bavli=>bavli", cz["rejected_zone_ref_pairs"])

            store.record_span_alignment_feedback(
                "rs1",
                [
                    SpanEdgeFeedback(
                        maamar_id="chanukah-5671-01",
                        particle_stem="אלא",
                        accepted=True,
                        kind="left_edge_particle",
                        example_context_he="אלא כך",
                    )
                ],
            )
            sa = store.doc["pipelines"]["span_alignment"]
            self.assertIn("אלא", sa["learned_left_edge_particles"])
            self.assertNotIn("אלא", sa["suppressed_left_edge_particles"])

    def test_compact_store_protected_keys_and_zero_signal_prune(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            # Zero-signal observing entry on accept-mode bucket (accepts=0, rejects=2)
            for idx in (1, 2):
                store.record_observation(
                    "vague",
                    "learned_collective_cues",
                    "רמז_שגוי",
                    outcome="reject",
                    source_id=f"m-{idx}",
                    run_id=f"r-{idx}",
                )
            store.record_observation(
                "vague",
                "learned_collective_cues",
                "שמור_יחיד",
                outcome="accept",
                source_id="m-3",
                run_id="r-3",
            )
            stats = store.compact_store(protected_keys_by_bucket={("vague", "learned_collective_cues"): {"שמור_יחיד"}})
            v_b = store.doc["pipelines"]["vague"]["learned_collective_cues"]
            self.assertNotIn("רמז_שגוי", v_b)
            self.assertIn("שמור_יחיד", v_b)
            self.assertGreaterEqual(stats["pruned_entries"], 1)

    def test_external_resolution_rejects_malformed_and_requires_two_sources(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            store.record_external_resolution_feedback(
                "re1",
                [
                    ExternalResolutionFeedback(
                        maamar_id="m-1",
                        display_ref_he='ליקוטי הלכות (קטע תתתתתתתרל"ד',
                        sefaria_ref="Otzaria:LikuteyHalachot",
                        source_provider="otzaria",
                        category="acharonim_chassidus",
                        anchor_text="א",
                        accepted=True,
                    ),
                    ExternalResolutionFeedback(
                        maamar_id="m-1",
                        display_ref_he="ספר לדוגמה א",
                        sefaria_ref="Otzaria:SeferExample1",
                        source_provider="otzaria",
                        category="acharonim_chassidus",
                        anchor_text="ב",
                        accepted=True,
                    ),
                ],
            )
            ext_b = store.doc["pipelines"]["external_sources"]["learned_external_resolutions"]
            self.assertEqual(len(ext_b), 1)
            key = next(iter(ext_b.keys()))
            self.assertEqual(ext_b[key]["status"], "observing")

            store.record_external_resolution_feedback(
                "re2",
                [
                    ExternalResolutionFeedback(
                        maamar_id="m-2",
                        display_ref_he="ספר לדוגמה א",
                        sefaria_ref="Otzaria:SeferExample1",
                        source_provider="otzaria",
                        category="acharonim_chassidus",
                        anchor_text="ב",
                        accepted=True,
                    )
                ],
            )
            self.assertEqual(ext_b[key]["status"], "promoted")

    def test_sync_rt_overrides_rejects_implausible_and_offset_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards_dir = tdir / "maamarim" / "chanukah"
            shards_dir.mkdir(parents=True)
            seg_text = 'הקדמה כמ"ש בפרשה וכמ"ש להלן'
            (shards_dir / "chanukah-5671-01.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "chanukah-5671-01",
                        "segments": [{"seg_index": 1, "source_raw": seg_text}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            good_pos = seg_text.index('כמ"ש')
            ov_path = tdir / "rt_overrides.json"
            ov_path.write_text(
                json.dumps(
                    {
                        "overrides": {
                            f'chanukah-5671-01:1:{good_pos}:כמ"ש': "כמו שכתוב",
                            'chanukah-5671-01:1:0:כמ"ש': "כמו שכתוב",
                            f'chanukah-5671-01:1:{good_pos}:כמ"ש_bad': "עבודה זרה",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            store = AdaptiveLearningStore.load(tdir / "pipeline_learning.json")
            res = sync_rt_overrides_to_learning(ov_path, tdir / "maamarim", store, run_id="rt_sync_test")
            self.assertGreaterEqual(res["recorded"], 1)
            priors = store.doc["pipelines"]["rashei_tevos"]["learned_rt_context_priors"]
            self.assertFalse(any("עבודה זרה" in k for k in priors))


class TestCanaryGatesAndPipelineHelpers(unittest.TestCase):
    def test_phase2_canary_id_is_opaque(self) -> None:
        shard_docs = {
            "chanukah-5671-01": {
                "segments": [{"seg_index": 1, "source_raw": "איתא במדרש ענין אור החנוכה"}],
                "citations": [{"seg_index": 1, "sefaria_ref": "Shabbat 21b:1"}],
            }
        }
        kent, pkt = ep2._build_canary_entry("expounders2", 0, shard_docs, random.Random(42))
        self.assertTrue(kent.is_canary)
        self.assertNotIn("canary", kent.blind_id.lower())
        self.assertNotIn("decoy", kent.blind_id.lower())
        self.assertEqual(kent.blind_id, pkt["blind_id"])

    def test_generic_blind_stage_rejects_giveaway_id_and_zero_decoys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            vdir = rdir / "verdicts"
            vdir.mkdir()
            (rdir / "key.json").write_text(
                json.dumps(
                    {
                        "entries": {
                            "p2_canary_001": {"is_canary": True},
                        }
                    }
                ),
                encoding="utf-8",
            )
            (vdir / "v_01.json").write_text(
                json.dumps([{"blind_id": "p2_canary_001", "accepted": False}]),
                encoding="utf-8",
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                rc_giveaway = vso._check_generic_blind_stage(
                    rdir,
                    stage_name="test-giveaway",
                    key_rel="key.json",
                    verdicts_rel="verdicts",
                    verdict_pattern="v_*.json",
                    model_cls=ExpounderV2BlindVerdict,
                )
            self.assertEqual(rc_giveaway, 3)
            self.assertIn("giveaway", buf.getvalue().lower())

            # Opaque ID with zero decoys must also fail
            (rdir / "key.json").write_text(
                json.dumps({"entries": {"p2_item_abc123def456": {"is_canary": False}}}),
                encoding="utf-8",
            )
            (vdir / "v_01.json").write_text(
                json.dumps([{"blind_id": "p2_item_abc123def456", "accepted": True}]),
                encoding="utf-8",
            )
            rc_zero = vso._check_generic_blind_stage(
                rdir,
                stage_name="test-zero-decoy",
                key_rel="key.json",
                verdicts_rel="verdicts",
                verdict_pattern="v_*.json",
                model_cls=ExpounderV2BlindVerdict,
            )
            self.assertIn(rc_zero, (3, 4))

    def test_expounder_merge_s1_fails_on_missing_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            (rdir / "expounder_s1_manifest.json").write_text(
                json.dumps({"items": [{"bid": "es1_001"}]}),
                encoding="utf-8",
            )
            (rdir / "exp_s1_verdicts").mkdir()
            with self.assertRaises(GateError):
                cep.merge_s1(run_dir=rdir)

    def test_compile_vague_cue_pattern_respects_suppressed_seeds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            target_verb = _ATTRIBUTION_VERBS_PREFIX_FREE[0]
            store.pin("vague", "suppressed_collective_cues", target_verb, note="test suppress seed")
            rx = compile_vague_cue_pattern(store)
            self.assertNotEqual(rx.pattern, "()")
            self.assertNotIn(re.escape(target_verb), rx.pattern)

    def test_build_external_cocitations_gematria_above_400(self) -> None:
        self.assertEqual(bec.hebrew_gematria_to_int("תק"), 500)
        self.assertEqual(bec.hebrew_gematria_to_int('תר"פ'), 680)
        self.assertEqual(bec.hebrew_gematria_to_int("תתתר"), 1400)
        self.assertIsNone(bec.hebrew_gematria_to_int("תתתתר"))

    def test_ocr_scan_witness_html_parser_fallback_present(self) -> None:
        # Ensure module loads cleanly and parses simple hOCR even if html.parser is selected
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "page1.hocr"
            p.write_text(
                '<html><body><span class="ocrx_word" title="bbox 0 0 10 10; x_wconf 95">שלום</span></body></html>',
                encoding="utf-8",
            )
            words = osw.parse_hocr_or_tesseract_choices(p.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(words), 1)


class TestReviewerRegressionGuards(unittest.TestCase):
    def test_record_pattern_feedback_idempotency_and_norm_quotes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            pid = "authority_framing_cues_he"
            # Gershayim input must normalize to ASCII-quoted seed token (`כמ"ש`)
            r1 = ap.record_pattern_feedback(
                store,
                pattern_id=pid,
                tokens=["כמ״ש"],
                action="suppress",
                source_id="m-01",
                run_id="pat_idem_1",
            )
            r2 = ap.record_pattern_feedback(
                store,
                pattern_id=pid,
                tokens=["כמ״ש"],
                action="suppress",
                source_id="m-01",
                run_id="pat_idem_1",
            )
            self.assertEqual(r1["recorded"], 1)
            self.assertEqual(r2["recorded"], 0)
            self.assertEqual(r2["skipped_already_applied"], 1)
            key = ap.make_pattern_overlay_key(pid, 'כמ"ש')
            self.assertEqual(key, 'authority_framing_cues_he::כמ"ש')
            ent = store.doc["pipelines"]["pattern_registry"]["suppressed_pattern_tokens"][key]
            self.assertEqual(ent["rejects"], 1)

            # Distinct runs/sources suppress the gershayim-matched seed token
            for idx in (2, 3):
                ap.record_pattern_feedback(
                    store,
                    pattern_id=pid,
                    tokens=["כמ״ש"],
                    action="suppress",
                    source_id=f"m-{idx:02d}",
                    run_id=f"pat_idem_{idx}",
                )
            self.assertNotIn('כמ"ש', ap.get_effective_pattern_tokens(pid, store))

    def test_per_spec_min_rate_threshold_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            # `corrupt_rt_prefixes` requires min_rate=0.95 (stricter than pipeline policy 0.90)
            pid = "corrupt_rt_prefixes"
            tok = "פגוםחדש"
            for idx in range(1, 10):
                ap.record_pattern_feedback(
                    store,
                    pattern_id=pid,
                    tokens=[tok],
                    action="add",
                    source_id=f"m-{idx:02d}",
                    run_id=f"rate_add_{idx}",
                )
            ap.record_pattern_feedback(
                store,
                pattern_id=pid,
                tokens=[tok],
                action="suppress",
                source_id="m-10",
                run_id="rate_rej_1",
            )
            # 9/10 = 0.90 < 0.95 -> must NOT be active in effective pattern set
            self.assertNotIn(tok, ap.get_effective_pattern_tokens(pid, store))
            stats = ap.audit_pattern_registry_stats(store)
            self.assertEqual(stats[pid].learned_additions, 0)
            self.assertEqual(stats[pid]["learned_additions"], 0)

    def test_compact_store_preserves_two_sided_counter_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "pipeline_learning.json")
            # Two-sided work_unattributed_precision: accepts=0, rejects=3 must be preserved
            for idx in (1, 2, 3):
                store.record_observation(
                    "core_citation",
                    "work_unattributed_precision",
                    "noisy_work",
                    outcome="reject",
                    source_id=f"m-{idx}",
                    run_id=f"wu-{idx}",
                )
            # rejected_citation_refs: accepts=2, rejects=0 protects canonical valid refs
            for idx in (1, 2):
                store.record_observation(
                    "core_citation",
                    "rejected_citation_refs",
                    "Genesis 1:1",
                    outcome="accept",
                    source_id=f"m-{idx}",
                    run_id=f"rc-{idx}",
                )
            # True zero-signal entry (0, 0) must still be pruned
            store.doc["pipelines"]["core_citation"]["rejected_citation_refs"]["empty_ref"] = {
                "status": "observing",
                "accepts": 0,
                "rejects": 0,
                "distinct_sources": [],
            }
            store.compact_store()
            self.assertIn("noisy_work", store.doc["pipelines"]["core_citation"]["work_unattributed_precision"])
            self.assertIn("Genesis 1:1", store.doc["pipelines"]["core_citation"]["rejected_citation_refs"])
            self.assertNotIn("empty_ref", store.doc["pipelines"]["core_citation"]["rejected_citation_refs"])

    def test_rt_plausibility_blocks_digit_substring_and_paren_echo(self) -> None:
        for abbr, exp in [
            ('כ"ה', "דף 15"),
            ('כ"ה', "עמוד 5"),
            ('וכמ"ש', "שקר 360"),
            ('כמ"ש', 'עבודה זרה (כמ"ש)'),
        ]:
            with self.subTest(abbr=abbr, exp=exp):
                self.assertFalse(is_plausible_rt_expansion(abbr, exp))
        for abbr, exp in [
            ('יע"ש', "עיין שם"),
            ('י"ק', 'שם י"ה'),
            ('כ"ה', "עמוד 25"),
            ('שס"ה', "365"),
            ('טו"ת', 'תביעות וטענות (טו"ת)'),
        ]:
            with self.subTest(abbr=abbr, exp=exp):
                self.assertTrue(is_plausible_rt_expansion(abbr, exp))

    def test_sync_rt_overrides_handles_mismatched_shard_stem(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards_dir = tdir / "maamarim" / "chanukah"
            shards_dir.mkdir(parents=True)
            seg_text = 'הקדמה כמ"ש בפרשה'
            (shards_dir / "renamed_shard_file.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "chanukah-5671-99",
                        "segments": [{"seg_index": 1, "source_raw": seg_text}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            pos = seg_text.index('כמ"ש')
            ov_path = tdir / "rt_overrides.json"
            ov_path.write_text(
                json.dumps({"overrides": {f'chanukah-5671-99:1:{pos}:כמ"ש': "כמו שכתוב"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            store = AdaptiveLearningStore.load(tdir / "pipeline_learning.json")
            res = sync_rt_overrides_to_learning(ov_path, tdir / "maamarim", store, run_id="rt_mismatch_stem")
            self.assertEqual(res["recorded"], 2)


if __name__ == "__main__":
    unittest.main()
