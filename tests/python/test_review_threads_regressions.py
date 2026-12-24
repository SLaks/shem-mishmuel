"""Regression tests for Text Review (Thread 1) and Codebase Quality Review (Thread 2) fixes."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_beit_midrash_graph as bmg
import enrich_phase2_apparatus as ep2
import hebrew_ref_resolver as hrr
import shard_finalizer as sf
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    mine_corpus_nikud_consensus,
    record_typo_run_feedback,
)
from smlib.catalog import canonicalize_locus_ref, compute_sort_key
from smlib.cross_year import build_cross_year_matrix
from smlib.editorial_sync import _is_intro_or_wrapper, is_leading_intro_token
from smlib.hebrew_norm import (
    is_phonologically_impossible_nikud,
    norm_client_query,
    norm_search_text,
    parse_spelled_hebrew_letter_numeral,
    repair_impossible_phonological_nikud,
)
from smlib.hebrew_text import strip_diacritics
from smlib.net import http_post_json_data, http_post_status_json
from smlib.topic_matcher import match_mashal_motifs
from smlib.works_registry import clear_works_registry_cache, get_works_registry


class TestReviewThreadsRegressions(unittest.TestCase):
    def test_works_registry_tanach_books_have_distinct_non_none_slugs(self) -> None:
        clear_works_registry_cache()
        reg = get_works_registry()
        meta = reg.get_book_order_meta()
        tanach_entries = {k: v for k, v in meta.items() if v[0] == "tanach"}
        self.assertGreaterEqual(len(tanach_entries), 39)
        for key, (_corp, slug, he_title, order) in tanach_entries.items():
            self.assertNotIn(slug, ("", "None", "none"), msg=f"Bad slug for {key}")
            self.assertNotIn("[", he_title, msg=f"Unwrapped list stringified in {key}: {he_title}")
            self.assertGreaterEqual(order, 1)
        ohel = reg.by_id.get("ohel_yaakov")
        self.assertIsNotNone(ohel)
        if ohel is not None:
            self.assertEqual(ohel.author_id, "dubno_maggid")
            self.assertEqual(ohel.intellectual_stream, "mussar_machshavah")
        chafetz = reg.by_id.get("chafetz_chaim")
        self.assertIsNotNone(chafetz)
        if chafetz is not None:
            self.assertEqual(chafetz.effective_era_year(), 1873)
            self.assertFalse(chafetz.is_post_1926_or_copyrighted())

    def test_phonological_nikud_detection_and_repair(self) -> None:
        self.assertEqual(is_phonologically_impossible_nikud("בְּמְקוֹם"), "double_initial_shva")
        self.assertEqual(repair_impossible_phonological_nikud("בְּמְקוֹם"), "בִּמְקוֹם")
        self.assertEqual(repair_impossible_phonological_nikud("לְבְחִינַת"), "לִבְחִינַת")
        self.assertIsNone(is_phonologically_impossible_nikud("בִּשְׁתֵּי"))
        self.assertEqual(is_phonologically_impossible_nikud("הֶיקֵּשׁ"), "dagesh_after_quiescent_yod")
        self.assertEqual(repair_impossible_phonological_nikud("הֶיקֵּשׁ"), "הֶיקֵשׁ")
        self.assertEqual(strip_diacritics(repair_impossible_phonological_nikud("בְּמְקוֹם")), "במקום")

    def test_spelled_numerals_and_norm_client_query_preserve_norm_search_text(self) -> None:
        self.assertEqual(parse_spelled_hebrew_letter_numeral("אלף"), 1)
        self.assertEqual(parse_spelled_hebrew_letter_numeral("גימל"), 3)
        self.assertEqual(parse_spelled_hebrew_letter_numeral("יוד"), 10)
        self.assertEqual(parse_spelled_hebrew_letter_numeral("תו"), 400)
        # norm_search_text default signature & behavior must remain untouched
        self.assertEqual(norm_search_text('רש"י על בראשית'), "רש י על בראשית")
        # norm_client_query preserves acronym flag & raw form for client ranking
        q_toks = norm_client_query("רש״י על בראשית")
        self.assertEqual(q_toks[0]["raw"], 'רש"י')
        self.assertTrue(q_toks[0]["is_acronym"])
        self.assertEqual(q_toks[0]["cons"], "רשי")

    def test_hebrew_ref_resolver_commentators_and_display_completeness(self) -> None:
        self.assertEqual(hrr.resolve_hebrew_ref("Recanati on the Torah, Bereshit 1"), "רקנאטי על התורה, בראשית א׳")
        self.assertEqual(
            hrr.resolve_hebrew_ref("Mikdash Melekh on Zohar 1:15a"),
            "מקדש מלך על הזוהר ח״א, דף ט״ו ע״א",
        )
        self.assertEqual(
            hrr.resolve_hebrew_ref("Avnei Nezer, Orach Chaim 500"),
            'שו"ת אבני נזר, אורח חיים ת״ק',
        )
        self.assertEqual(
            hrr.parse_hebrew_classical_ref('תהלים ל"ו יוד'),
            "Psalms 36:10",
        )
        self.assertIsNotNone(hrr.validate_display_ref_completeness("Rashi on Genesis 1:1:1", 'רש"י א׳:א׳:א׳'))
        self.assertIsNone(hrr.validate_display_ref_completeness("Rashi on Genesis 1:1:1", 'רש"י על בראשית א׳:א׳:א׳'))
        self.assertEqual(
            hrr.resolve_hebrew_ref("Otzaria:אבני נזר אורח חיים#4469", "אבני נזר אורח חיים (קטע 4469)"),
            "אבני נזר אורח חיים",
        )

    def test_catalog_sort_key_and_canonicalize_locus_ref(self) -> None:
        self.assertEqual(canonicalize_locus_ref("1 Samuel 2:9"), "I Samuel 2:9")
        self.assertLess(
            compute_sort_key("Shulchan Arukh, Orach Chayim 670:1"),
            compute_sort_key("Shulchan Arukh, Yoreh De'ah 1:1"),
        )
        self.assertLess(
            compute_sort_key("Zohar, Bereshit 15:1"),
            compute_sort_key("Zohar, Shemot 1:1"),
        )

    def test_adaptive_learning_anti_poisoning_and_compaction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            # Short <3-stem paraphrase redirect rejected
            self.assertEqual(store.record_paraphrase_redirect("אור הגנוז", "Genesis 1:4", source_id="m1"), "")
            self.assertIsNone(store.lookup_paraphrase_redirect("אור הגנוז"))
            # Detector recall idempotency per (run_id, defect_class, source_id)
            store.record_detector_recall("missed_quote", detected=True, source_id="m1", run_id="r1")
            store.record_detector_recall("missed_quote", detected=True, source_id="m1", run_id="r1")
            ent = store.doc["pipelines"]["detector_recall"]["class_recall"]["missed_quote"]
            self.assertEqual(ent["accepts"], 1)
            # Typo feedback guards against acronyms and <3-char tokens
            record_typo_run_feedback(
                store,
                "typo_r1",
                candidates=[
                    {"tid": "t1", "original_he": 'רש"י', "maamar_id": "m1", "channels": ["sefaria_berel"]},
                    {"tid": "t2", "original_he": "כי", "maamar_id": "m1", "channels": ["corpus_hapax"]},
                ],
                triage_verdicts={
                    "t1": {"tid": "t1", "decision": "false_positive"},
                    "t2": {"tid": "t2", "decision": "false_positive"},
                },
            )
            self.assertEqual(store.doc["pipelines"]["typo"]["known_good_words"], {})
            # Consensus mining must not promote context-dependent מֶה=>מַה or rare valid vocalizations
            shards_dir = Path(td) / "shards"
            shards_dir.mkdir()
            for idx in range(5):
                (shards_dir / f"m{idx}.json").write_text(
                    json.dumps(
                        {
                            "maamar_id": f"m{idx}",
                            "segments": [
                                {
                                    "seg_index": 1,
                                    "source_nikud": "מֶה טוֹב מַה טוֹב דָּבָר דָּבָר דָּבָר דָּבָר דָּבָר" + (" דְּבַר" if idx < 2 else ""),
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            mine_corpus_nikud_consensus(shards_dir, store, excluded_stems=set(), run_id="nk_test")
            self.assertEqual(store.get_active_payloads("nikud", "learned_malformed_repairs"), {})
            stats = store.compact_store()
            self.assertIn("pruned_entries", stats)

    def test_editorial_sync_acronyms_and_shard_finalizer_downgrades(self) -> None:
        self.assertTrue(is_leading_intro_token("ואומר"))
        self.assertTrue(is_leading_intro_token("שאומרת"))
        for acr in ('א"ע', 'הקב"ה', 'ע"ז', 'יו"ט', 'ב"נ'):
            self.assertFalse(_is_intro_or_wrapper(acr), msg=f"{acr} must stay inside quotes")
        doc = {
            "maamar_id": "test-5671-01",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": "כתוב בתורה בראשית ברא",
                    "typos": [{"char_start": 11, "char_end": 17, "original_he": "בראשת", "suggested_he": "בראשית"}],
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-1",
                    "seg_index": 1,
                    "citation_mode": "direct_quote",
                    "source_anchor": {"char_start": 11, "char_end": 21, "exact_text": "בראשת ברא"},
                    "diyuk_check": {
                        "has_verbal_diyuk": False,
                        "diyuk_phrase_in_sefaria": True,
                        "girsa_variant_note_he": "שינוי גרסה מהזיכרון בתיבת בראשת",
                        "girsa_variant_kind": "alternative_girsa",
                    },
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_fts",
                        "accuracy_scores": {
                            "triage_tier": "escalate",
                            "action_flags": ["EXPLICIT_WORK_MISMATCH"],
                        },
                    },
                }
            ],
        }
        self.assertTrue(sf.reconcile_girsa_notes_with_typos(doc))
        self.assertIn("טעות דפוס", doc["citations"][0]["diyuk_check"]["girsa_variant_note_he"])
        self.assertTrue(sf.enforce_severe_escalate_downgrades(doc, audits_by_id={}))
        self.assertEqual(doc["citations"][0]["verification"]["status"], "verified_paraphrase")
        self.assertNotIn("girsa_variant_note_he", doc["citations"][0]["diyuk_check"])

    def test_status_lattice_downgrade_respects_reverified_audits_and_lexical_collapse_tier(self) -> None:
        doc: dict[str, Any] = {
            "maamar_id": "test-5672-01",
            "segments": [{"seg_index": 1, "source_raw": "אור הגנוז לצדיקים לעתיד לבוא"}],
            "citations": [
                {
                    "citation_id": "cit-stock",
                    "seg_index": 1,
                    "citation_mode": "implicit_allusion",
                    "source_anchor": {"char_start": 0, "char_end": 9, "exact_text": "אור הגנוז"},
                    "verification": {
                        "status": "verified_exact",
                        "audit_id": "aud-stock",
                        "method": "deterministic_ngram",
                        "accuracy_scores": {
                            "triage_tier": "review",
                            "action_flags": ["HIGH_DISPERSION_STOCK_IDIOM"],
                        },
                    },
                },
                {
                    "citation_id": "cit-collapse",
                    "seg_index": 1,
                    "citation_mode": "direct_quote",
                    "source_anchor": {"char_start": 10, "char_end": 28, "exact_text": "לצדיקים לעתיד לבוא"},
                    "quote_spans": [[0, 7]],
                    "verification": {
                        "status": "verified_exact",
                        "audit_id": "aud-collapse",
                        "method": "deterministic_fts",
                        "accuracy_scores": {
                            "triage_tier": "review",
                            "action_flags": ["LEXICAL_COLLAPSE"],
                        },
                    },
                },
                {
                    "citation_id": "cit-reverified",
                    "seg_index": 1,
                    "citation_mode": "direct_quote",
                    "source_anchor": {"char_start": 0, "char_end": 9, "exact_text": "אור הגנוז"},
                    "verification": {
                        "status": "verified_exact",
                        "audit_id": "aud-reverified",
                        "method": "deterministic_fts",
                        "accuracy_scores": {
                            "triage_tier": "review",
                            "action_flags": ["HIGH_DISPERSION_STOCK_IDIOM"],
                        },
                    },
                },
            ],
        }
        audits = {
            "aud-reverified": {
                "audit_id": "aud-reverified",
                "verdict": "accepted_exact",
                "blind_reverified_after_flags": True,
            }
        }
        self.assertTrue(sf.enforce_severe_escalate_downgrades(doc, audits_by_id=audits))
        cits_list: list[dict[str, Any]] = list(doc["citations"])
        c_stock, c_collapse, c_rev = cits_list[0], cits_list[1], cits_list[2]
        self.assertEqual(c_stock["verification"]["status"], "verified_paraphrase")
        self.assertEqual(c_stock["citation_mode"], "implicit_allusion")
        self.assertEqual(c_collapse["verification"]["status"], "verified_paraphrase")
        self.assertEqual(c_collapse["citation_mode"], "paraphrase")
        self.assertEqual(c_rev["verification"]["status"], "verified_exact")
        sf.assign_two_tier_makor_remez(doc)
        self.assertEqual(c_stock["apparatus_tier"], "remez")
        self.assertEqual(c_collapse["apparatus_tier"], "remez")

    def test_phase2_canary_blind_ids_are_opaque(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "run_p2"
            shards = {
                "chanukah-5671-01": {
                    "maamar_id": "chanukah-5671-01",
                    "section_id": "chanukah",
                    "segments": [{"seg_index": 1, "source_raw": "משל למלך שבנה היכל גדול והנמשל הוא בית המקדש."}],
                    "citations": [
                        {
                            "citation_id": "cit-1",
                            "seg_index": 1,
                            "sefaria_ref": "Genesis 1:1",
                            "citation_mode": "direct_quote",
                            "source_anchor": {"char_start": 0, "char_end": 8, "exact_text": "משל למלך"},
                            "canonical_excerpt_he": "משל למלך בשר ודם שבנה פלטרין",
                            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
                            "verification": {"status": "verified_paraphrase"},
                        }
                    ],
                }
            }
            con = sqlite3.connect(":memory:")
            ep2.prepare_phase2_blind_batches(
                shards,
                run_dir=rdir,
                sqlite_cur=con.cursor(),
                idf_weights={},
                tasks=("girsa_diff",),
                dry_run=False,
            )
            con.close()
            key_file = rdir / "phase2_apparatus" / "girsa_diff" / "blind_key.json"
            if key_file.is_file():
                kdoc = json.loads(key_file.read_text(encoding="utf-8"))
                for ent in kdoc.get("entries", []):
                    self.assertNotIn("canary", ent["blind_id"].lower())

    def test_mashal_matching_and_lineage_chronology_and_cross_year_count(self) -> None:
        hits_false = match_mashal_motifs("כי בתחבולות תעשה לך מלחמה")
        self.assertNotIn("rope_connection", {h["motif_id"] for h in hits_false})
        hits_ships = match_mashal_motifs("משל לשתי ספינות הקשורות ופלטורין בנוי על גביהן")
        self.assertIn("ships_palace", {h["motif_id"] for h in hits_ships})

        triads = bmg._build_lineage_triads(
            {
                "m1": {
                    "maamar_id": "m1",
                    "section_id": "chanukah",
                    "title": {"header_he": "חנוכה תרע״א"},
                    "year": {"hebrew": "תרע״א", "numeric": 5671},
                    "parallels": [
                        {
                            "parallel_id": "p1",
                            "sefaria_ref": "Sefat Emet, Genesis, For Chanuka 1:1",
                            "display_ref_he": "שפת אמת, בראשית, לחנוכה תרל״א",
                            "target_work": {"sefer_he": "שפת אמת", "intellectual_stream": "kotzk_gur_peshischa"},
                        },
                        {
                            "parallel_id": "p2",
                            "sefaria_ref": "Chiddushei HaRim on Torah, Chanuka 1",
                            "display_ref_he": 'חידושי הרי"ם על התורה, חנוכה א׳',
                            "target_work": {"sefer_he": 'חידושי הרי"ם', "intellectual_stream": "kotzk_gur_peshischa"},
                        },
                    ],
                    "citations": [
                        {
                            "citation_id": "c1",
                            "seg_index": 1,
                            "sefaria_ref": "Avnei Nezer, Orach Chaim 500",
                            "display_ref_he": 'שו"ת אבני נזר, אורח חיים ת״ק',
                            "source_text_available": True,
                        }
                    ],
                }
            }
        )
        self.assertEqual(len(triads), 1)
        root_refs = [r["sefaria_ref"] for r in triads[0]["root_nodes"]]
        self.assertIn("Chiddushei HaRim on Torah, Chanuka 1", root_refs)
        self.assertNotIn("Sefat Emet, Genesis, For Chanuka 1:1", root_refs)

        mat = build_cross_year_matrix(
            {
                "chanukah-5671-01": {
                    "maamar_id": "chanukah-5671-01",
                    "section_id": "chanukah",
                    "year": {"numeric": 5671, "hebrew": "תרע״א", "historical_era": "pre_wwi_sochatchov"},
                    "title": {"header_he": "חנוכה תרע״א א"},
                    "mavo": {"opening_anchor": {"sefaria_ref": "Shabbat 21b", "display_ref_he": "שבת כ״א ע״ב"}},
                },
                "chanukah-5678-01": {
                    "maamar_id": "chanukah-5678-01",
                    "section_id": "chanukah",
                    "year": {"numeric": 5678, "hebrew": "תרע״ח", "historical_era": "wwi_refugee_lodz"},
                    "title": {"header_he": "חנוכה תרע״ח"},
                    "mavo": {"opening_anchor": {"sefaria_ref": "Shabbat 21b", "display_ref_he": "שבת כ״א ע״ב"}},
                },
            }
        )
        self.assertEqual(len(mat.groups), 1)
        self.assertEqual(mat.groups[0].distinct_year_count, 2)

    def test_net_post_helpers_default_retry_non_idempotent_false(self) -> None:
        sig1 = inspect.signature(http_post_json_data)
        sig2 = inspect.signature(http_post_status_json)
        self.assertIs(sig1.parameters["retry_non_idempotent"].default, False)
        self.assertIs(sig2.parameters["retry_non_idempotent"].default, False)


if __name__ == "__main__":
    unittest.main()
