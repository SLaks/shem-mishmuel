"""Unit tests for Wave A anti-poisoning DP, Wave B 4-tier pipeline unification, WP6 helpers, and verify_docs."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from typing import cast
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
if str(PIPELINE_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_SCRIPTS_DIR))

import assemble_and_merge as aam
import run_wp6_corpus_backfill as wp6
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    is_plausible_rt_expansion,
)
from smlib.adaptive_patterns import (
    get_effective_pattern_tokens,
    record_pattern_feedback,
)
from smlib.catalog import (
    MOED_SECTION_IDS,
    NODE_CATALOG,
    SECTION_BOUND_TOKENS,
    SECTION_HOME_ENTITIES,
    is_moed_section,
)
from smlib.corpus_quote_memory import _get_compiled_quote_memory_index, is_degraded_quote_memory
from smlib.hybrid_witness import learn_witness_aligned_rt_expansions
from smlib.print_parity_apparatus import _parallel_chapter_group_key
from smlib.sefaria_client import NON_SEFARIA_URL_PREFIXES
from smlib.structural_crf import annotate_shard_blueprint_moves
from smlib.theme_generalizer import mask_typological_entities_and_blend
import verify_docs as vdocs


class TestAntiPoisoningAndAdaptiveLearning(unittest.TestCase):
    def test_word_prefix_dp_accepts_valid_acronyms_and_rejects_all_nine_corrupted_spans(self) -> None:
        valid_pairs = [
            ('ע"ז', "על זה"),
            ('ע"ז', "עבודה זרה"),
            ('ע"ז', "שבעים ושבעה"),
            ('בא"י', "בארץ ישראל"),
            ('כמ"ש', "כמו שכתוב"),
            ('שע"ז', "שעבודה זרה"),
            ("שפי'", "שפירש"),
            ("ופי'", "ופירש"),
            ("תוס'", "תוספות מיוחד"),
            ('ע"ה', "עם הארץ"),
            ('מרש"י', "מרבי שלמה יצחקי"),
            ('מרע"ה', "משה רבינו עליו השלום"),
            ('בלוק"ד', "בלשון קדשו"),
            ('אדה"ר', "אדם הראשון"),
            ('ובאדה"ר', "ובאדם הראשון"),
            ('נ"נ', "נבוכדנצר"),
            ('כ"ך', 'כף וכף סופית (מנצפ"ך)'),
            ('צ"ץ', 'צדי וצדי סופית (מנצפ"ך)'),
            ('בהאר"י', 'בכתבי האר"י הקדוש (רבי יצחק לוריא)'),
            ('ובעש"ט', "ובעל שם טוב (רבי ישראל בעל שם טוב)"),
            ('מרש"י', 'מדברי רש"י (רבי שלמה יצחקי)'),
        ]
        for token, expansion in valid_pairs:
            self.assertTrue(
                is_plausible_rt_expansion(token, expansion),
                msg=f"Valid RT pair falsely rejected: {token!r} -> {expansion!r}",
            )

        poison_pairs = [
            ('ע"ז', "לעבודה זרה"),
            ('בא"י', "אמר ליה"),
            ('כמ"ש', "מה שכתוב"),
            ('שע"ז', "מעבודה זרה"),
            ("שפי'", "פירוש"),
            ("ופי'", "שפירש"),
            ('ע"ה', "ועבודה זרה"),
            ('ע"ז', "דעבודה זרה"),
            ('מרש"י', 'מרש"י'),
            ('רש"י', "אמר הקדוש ברוך הוא"),
        ]
        for token, expansion in poison_pairs:
            self.assertFalse(
                is_plausible_rt_expansion(token, expansion),
                msg=f"Poisoned RT pair leaked through DP gate: {token!r} -> {expansion!r}",
            )

    def test_two_sided_context_prior_and_composite_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(p)
            for idx_s in range(1, 5):
                store.record_empirical_learner_observation(
                    "contextual_rt_expansions",
                    'דבר|ע"ז|בפרק=>עבודה זרה',
                    outcome="accept",
                    source_id=f"s{idx_s}",
                    run_id=f"r{idx_s}",
                    payload={"abbr": 'ע"ז', "expanded_he": "עבודה זרה", "prev": "דבר", "next": "בפרק"},
                )
            store.save()

            # Exact two-sided match hits
            self.assertEqual(
                store.lookup_rt_context_prior('ע"ז', prev_tok="דבר", next_tok="בפרק"),
                "עבודה זרה",
            )
            # Single-sided mismatch must NOT trigger false transfer
            self.assertIsNone(store.lookup_rt_context_prior('ע"ז', prev_tok="דבר", next_tok="אחר"))
            self.assertIsNone(store.lookup_rt_context_prior('ע"ז', prev_tok="אחר", next_tok="בפרק"))

            # Poisoned RT observation rejected at empirical learner boundary
            store.record_empirical_learner_observation(
                "contextual_rt_expansions",
                'איתא|בא"י|אמרי=>אמר ליה',
                outcome="accept",
                source_id="vayechi-5672-01",
                run_id="run-1",
                payload={"abbr": 'בא"י', "expanded_he": "אמר ליה"},
            )
            self.assertNotIn(
                'איתא|בא"י|אמרי=>אמר ליה',
                store.doc["pipelines"]["empirical_learners"]["contextual_rt_expansions"],
            )

            # Composite (list_name, key, source_id, run_id) idempotency allows distinct lists in same run
            store.record_empirical_learner_observation(
                "contextual_rt_expansions",
                'איתא|בא"י|אמרי=>בארץ ישראל',
                outcome="accept",
                source_id="vayechi-5672-01",
                run_id="run-shared",
                payload={"abbr": 'בא"י', "expanded_he": "בארץ ישראל"},
            )
            store.record_empirical_learner_observation(
                "ocr_confusion_loglikelihoods",
                "אור=>אויר",
                outcome="accept",
                source_id="vayechi-5672-01",
                run_id="run-shared",
            )
            # Duplicate call on same (list_name, key, source_id, run_id) must not double-increment
            store.record_empirical_learner_observation(
                "contextual_rt_expansions",
                'איתא|בא"י|אמרי=>בארץ ישראל',
                outcome="accept",
                source_id="vayechi-5672-01",
                run_id="run-shared",
                payload={"abbr": 'בא"י', "expanded_he": "בארץ ישראל"},
            )
            store.save()
            reloaded = AdaptiveLearningStore.load(p)
            emp_bucket = reloaded.doc["pipelines"]["empirical_learners"]
            self.assertEqual(
                emp_bucket["contextual_rt_expansions"]['איתא|בא"י|אמרי=>בארץ ישראל']["accepts"],
                1,
            )
            self.assertEqual(
                emp_bucket["ocr_confusion_loglikelihoods"]["אור=>אויר"]["accepts"],
                1,
            )

    def test_witness_rt_alignment_requires_both_neighbors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "learning.json")
            seg_text = 'איתא בגמרא א"י אמרי במערבא'
            bad_witness = "איתא בגמרא אמר ליה רבא הלכתא"
            learned = learn_witness_aligned_rt_expansions(
                [("vayechi-5672-01", seg_text, bad_witness)],
                store,
                run_id="r-bad",
            )
            self.assertEqual(learned, {})

            good_witness = "איתא בגמרא ארץ ישראל אמרי במערבא"
            good_learned = learn_witness_aligned_rt_expansions(
                [("vayechi-5672-01", seg_text, good_witness)],
                store,
                run_id="r-good",
            )
            self.assertEqual(good_learned, {'בגמרא|א"י|אמרי': "ארץ ישראל"})

    def test_pattern_demotion_hysteresis_and_degraded_quote_memory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(p)
            # Record feedback for two distinct pattern groups under the same (source_id, run_id)
            fb1 = record_pattern_feedback(
                store,
                pattern_id="oral_ur_reception_cues_he",
                tokens=("שמעתי",),
                action="add",
                source_id="vayeshev-5671-01",
                run_id="r1",
            )
            fb2 = record_pattern_feedback(
                store,
                pattern_id="ellipsis_truncation_markers_he",
                tokens=("וגו'",),
                action="add",
                source_id="vayeshev-5671-01",
                run_id="r1",
            )
            self.assertGreaterEqual(fb1["recorded"], 1)
            self.assertGreaterEqual(fb2["recorded"], 1)
            self.assertIn("שמעתי", get_effective_pattern_tokens("oral_ur_reception_cues_he", store))
            self.assertIn("וגו'", get_effective_pattern_tokens("ellipsis_truncation_markers_he", store))

        self.assertTrue(is_degraded_quote_memory({"_degraded": True, "entries": {}}))
        self.assertFalse(is_degraded_quote_memory({"entries": {}}))
        self.assertFalse(
            is_degraded_quote_memory(
                {"entries": {f"k{i}": {"sefaria_ref": f"Genesis 1:{i}", "confirm_count": 2} for i in range(1, 30)}}
            )
        )
        # Verify GC-safe cache distinguishes distinct dict instances cleanly
        d1 = {
            "entries": [
                {
                    "sefaria_ref": "Genesis 1:4",
                    "stems": ["אלהים", "אור", "טוב"],
                }
            ]
        }
        d2 = {
            "entries": [
                {
                    "sefaria_ref": "Genesis 1:3",
                    "stems": ["ויאמר", "יהי", "אור"],
                }
            ]
        }
        idx1 = _get_compiled_quote_memory_index(d1)
        idx2 = _get_compiled_quote_memory_index(d2)
        self.assertNotEqual(idx1[0].keys(), idx2[0].keys())


class TestCatalog68AndPipelinePreservation(unittest.TestCase):
    def test_68_section_catalog_moed_and_theme_generalization(self) -> None:
        self.assertEqual(len(NODE_CATALOG), 68)
        self.assertGreaterEqual(len(SECTION_HOME_ENTITIES), 36)
        for k in ("pesach", "yom-kippur", "chanukah", "vayeshev", "vaeschanan"):
            self.assertIn(k, SECTION_HOME_ENTITIES)
        self.assertEqual(len(SECTION_BOUND_TOKENS), 68)
        self.assertEqual(len(MOED_SECTION_IDS), 12)
        for mid in ("pesach", "shavuot", "rosh-hashanah", "yom-kippur", "sukkot", "chanukah", "purim"):
            self.assertTrue(is_moed_section(mid))
        self.assertFalse(is_moed_section("vayeshev"))
        self.assertIn("curated:", NON_SEFARIA_URL_PREFIXES)
        self.assertNotEqual(
            _parallel_chapter_group_key("Otzaria:אבני נזר או״ח#34"),
            _parallel_chapter_group_key("Otzaria:אבני נזר או״ח#99"),
        )
        self.assertEqual(
            _parallel_chapter_group_key("Otzaria:אבני נזר או״ח#34:1"),
            _parallel_chapter_group_key("Otzaria:אבני נזר או״ח#34:2"),
        )
        masked = mask_typological_entities_and_blend(
            "הארת מרדכי ואסתר בנס פורים מתוך הסתר",
            section_id="purim",
        )
        self.assertTrue(len(masked.masked_text_he) > 0)

    def test_crf_idempotency_and_assemble_merge_apparatus_preservation(self) -> None:
        shard: dict[str, object] = {
            "maamar_id": "vayeshev-5671-01",
            "section_id": "vayeshev",
            "segments": [
                {
                    "seg_index": 1,
                    "discourse_role": "kushya",
                    "source_raw": "וישב יעקב בארץ מגורי אביו ויש להבין מדוע כתיב מגורי אביו.",
                    "step_he": "קושיא בפתיחת הפרשה",
                    "biur_notes": [
                        {
                            "note_id": "bn-1",
                            "kind": "kiyzua_axiom",
                            "anchor_he": "כידוע",
                            "explanation_he": "יסוד חסידי",
                        }
                    ],
                }
            ],
        }
        annotate_shard_blueprint_moves(shard)
        first_segs = cast(list[dict[str, object]], shard["segments"])
        first_moves = cast(list[dict[str, object]], first_segs[0]["blueprint_moves"])
        first_moves[0]["linked_citation_ids"] = ["cit-iv-1"]
        first_moves[0]["sugya_dossier_ids"] = ["sd-1"]
        # Re-running CRF annotation idempotently must preserve bound apparatus IDs
        annotate_shard_blueprint_moves(shard)
        segs = shard["segments"]
        self.assertIsInstance(segs, list)
        if isinstance(segs, list):
            seg0 = segs[0]
            if isinstance(seg0, dict):
                moves = seg0.get("blueprint_moves")
                self.assertIsInstance(moves, list)
                if isinstance(moves, list) and moves and isinstance(moves[0], dict):
                    self.assertEqual(moves[0].get("linked_citation_ids"), ["cit-iv-1"])
                    self.assertEqual(moves[0].get("sugya_dossier_ids"), ["sd-1"])

        for pref in ("cit-iv-", "cit-idiom-", "cit-sham-", "cit-vc-", "cit-ob-", "cit-qc-", "cit-ari-"):
            self.assertIn(pref, aam._POST_MERGE_CITATION_PREFIXES)

    def test_wp6_delegates_to_smlib_ssot_and_verify_docs_passes(self) -> None:
        self.assertTrue(callable(wp6.build_adjacent_verse_lookup_for_docs))
        self.assertTrue(callable(wp6.load_merged_curated_musagim_entries))
        stripped = vdocs.strip_code_blocks_and_spans("plain `inline $x$` text\n```\n$y$\n```\n")
        self.assertNotIn("$x$", stripped)
        self.assertNotIn("$y$", stripped)
        self.assertEqual(vdocs.main(), 0)

    def test_run_apply_rejects_preexisting_implausible_override(self) -> None:
        import rashei_tevos_resolver as rtr
        import repair_rashei_tevos as rrt

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ov_path = tmp / "rashei_tevos_contextual_overrides.json"
            batches_dir = tmp / "rt_disambig_batches"
            authored_dir = tmp / "rt_disambig_authored"
            shards_dir = tmp / "shards"
            batches_dir.mkdir()
            authored_dir.mkdir()
            shards_dir.mkdir()
            (batches_dir / "rtbatch_meta.json").write_text(json.dumps({"count": 0, "items": {}}), encoding="utf-8")
            ov_payload = {
                "schema_version": "1.0.0",
                "count": 1,
                "overrides": {'vayechi-5672-01:11:1359:בא"י': "אמר ליה"},
            }
            ov_path.write_text(json.dumps(ov_payload, ensure_ascii=False), encoding="utf-8")
            import io
            from contextlib import redirect_stdout

            buf = io.StringIO()
            with (
                mock.patch.object(rrt, "BATCHES_DIR", batches_dir),
                mock.patch.object(rrt, "AUTHORED_DIR", authored_dir),
                mock.patch.object(rrt, "SHARDS_DIR", shards_dir),
                mock.patch.object(rrt, "DATA_DIR", tmp / "data"),
                mock.patch.object(rtr, "CONTEXTUAL_OVERRIDES_PATH", ov_path),
                redirect_stdout(buf),
            ):
                rc = rrt.run_apply()
            self.assertEqual(rc, 1)
            self.assertIn("existing(", buf.getvalue())
            self.assertIn("implausible", buf.getvalue())
            self.assertEqual(json.loads(ov_path.read_text(encoding="utf-8")), ov_payload)


if __name__ == "__main__":
    unittest.main()
