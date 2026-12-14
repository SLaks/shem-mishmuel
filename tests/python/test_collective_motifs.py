#!/usr/bin/env python3
"""Unit and integration tests for Collective Motif Clustering, Multi-Witness Grounding,
Adaptive Cue Compilation, Motif-Scoped Distractor Learning, and Option C Dual-Layer Validation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import extract_vague_refs as evr  # noqa: E402
import merge_vague_citations as mvc  # noqa: E402
import select_and_prepare_vague_blind as spvb  # noqa: E402
import validate_batch as vb  # noqa: E402
import validate_data as vd  # noqa: E402
from smlib.adaptive_learning import AdaptiveLearningStore  # noqa: E402
from smlib.collective_motifs import (  # noqa: E402
    build_collective_motif_registry,
    build_collective_motifs_index,
    classify_cue_multiplicity,
    cluster_vague_items_into_motifs,
    compile_vague_cue_pattern,
    deduplicate_and_fold_candidates,
    detect_lineage_hints,
    is_interrogative_cue,
    question_window_boost,
)


class TestCollectiveMotifsAndAdaptiveCues(unittest.TestCase):
    def test_adaptive_cue_compilation_proclitics_and_learning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            store.pin("vague", "learned_collective_cues", "חכמי הדור")
            store.pin("vague", "suppressed_collective_cues", "מקובלים")

            rx = compile_vague_cue_pattern(store=store)
            # Dynamic proclitic + verb+noun expansions (never hardcoded surface strings)
            for phrase in (
                "והקשו בספרים",
                "והקשו האחרונים",
                "וכל המפרשים נתקשו",
                "מבואר בפוסקים",
                "קושית כל המפרשים",
                "וחכמי הדור",
            ):
                self.assertIsNotNone(rx.search(phrase), f"Expected regex to match {phrase!r}")

            self.assertEqual(classify_cue_multiplicity("והקשו בספרים"), "collective_plural")
            self.assertEqual(classify_cue_multiplicity('בכתבי האריז"ל'), "singular")

    def test_cross_year_motif_clustering_and_registry_hit(self) -> None:
        items = [
            {
                "vague_id": "vag-chanukah-5672-04-02-001",
                "cue": "והקשו בספרים",
                "cue_family": "seforim_general",
                "base_locus_ref": "Shabbat 21b",
                "source_anchor": {"exact_text": "והקשו בספרים למה המתינו עד שנה אחרת ולא קבעו תיכף כשראו הנס"},
            },
            {
                "vague_id": "vag-chanukah-5673-04-04-002",
                "cue": "ותמהו המפרשים",
                "cue_family": "mefarshim",
                "base_locus_ref": "Shabbat 21b",
                "source_anchor": {"exact_text": "ותמהו המפרשים למה המתינו עד שנה האחרת ולא קבעו תיכף"},
            },
            {
                "vague_id": "vag-vayeshev-5675-08-06-003",
                "cue": "קושית הראשונים",
                "cue_family": "rishonim_acharonim",
                "base_locus_ref": "Yoma 28b",
                "source_anchor": {
                    "exact_text": "קושית הראשונים הלוא אברהם קיים כל התורה עד שלא נתנה ולמה לא קיים מצות מילה"
                },
            },
        ]
        groups = cluster_vague_items_into_motifs(items, registry_doc={})
        self.assertEqual(len(groups), 2)
        self.assertEqual(items[0]["motif_id"], items[1]["motif_id"])
        self.assertNotEqual(items[0]["motif_id"], items[2]["motif_id"])
        self.assertFalse(items[0]["registry_hit"])

        # Registry hit reuses existing motif_id on future volume
        reg_doc = {
            "motifs": {
                items[0]["motif_id"]: {
                    "motif_signature": items[0]["motif_signature"],
                    "base_locus_ref": "Shabbat 21b",
                    "motif_stems": items[0]["motif_stems"],
                    "primary_sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1",
                    "attribution_note_he": "קושיה זו מובאת בעבודת ישראל ובספרים רבים.",
                    "witnesses": [],
                }
            }
        }
        new_items = [
            {
                "vague_id": "vag-chanukah-5682-01-01-009",
                "cue": "מקשים המפרשים",
                "cue_family": "mefarshim",
                "base_locus_ref": "Shabbat 21b",
                "source_anchor": {"exact_text": "מקשים המפרשים מדוע המתינו לשנה אחרת ולא קבעו תיכף"},
            }
        ]
        cluster_vague_items_into_motifs(new_items, registry_doc=reg_doc)
        self.assertTrue(new_items[0]["registry_hit"])
        self.assertEqual(new_items[0]["motif_id"], items[0]["motif_id"])

    def test_cross_locus_motif_clustering(self) -> None:
        items = [
            {
                "vague_id": "vag-chanukah-5674-02-02-001",
                "cue": "נתקשו המפרשים",
                "cue_family": "mefarshim",
                "base_locus_ref": "Shabbat 21b",
                "source_anchor": {"exact_text": "וכבר נתקשו המפרשים הלא טומאה דחויה בציבור ואמאי איצטריך נס בפך השמן"},
            },
            {
                "vague_id": "vag-chanukah-5677-01-02-002",
                "cue": "קושית המפרשים",
                "cue_family": "mefarshim",
                "base_locus_ref": "Yoma 6b",
                "source_anchor": {"exact_text": "כקושית המפרשים הא טומאה דחויה היא בציבור ומדוע הוצרכו לפך השמן הטהור"},
            },
            {
                "vague_id": "vag-miketz-5680-01-09-003",
                "cue": "תמהו הספרים",
                "cue_family": "seforim_general",
                "base_locus_ref": "Micah 7:20",
                "source_anchor": {"exact_text": "ותמהו הספרים הא טומאה דחויה בציבור היא ולמה לא הדליקו בטומאה"},
            },
        ]
        groups = cluster_vague_items_into_motifs(items, registry_doc={})
        self.assertEqual(len(groups), 1)
        self.assertEqual(items[0]["motif_id"], items[1]["motif_id"])
        self.assertEqual(items[1]["motif_id"], items[2]["motif_id"])

    def test_cross_provider_dedup_intra_work_folding_and_lineage_hints(self) -> None:
        shared_txt = "לשנה אחרת קבעום בהלל והודאה ולכאורה תמוה הלא זריזים מקדימין למצוה ומדוע המתינו לשנה האחרת"
        cands = [
            {
                "sefaria_ref": "Otzaria:ספר עבודת ישראל מהמגיד מקאזניץ#181",
                "he_ref": "עבודת ישראל, חנוכה",
                "work_he": "עבודת ישראל",
                "source_provider": "otzaria",
                "score": 190.0,
                "era_year": 1814,
                "full_he": shared_txt,
                "centered_excerpt_he": shared_txt,
            },
            {
                "sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1",
                "he_ref": "עבודת ישראל, ספר בראשית, דרושים לחנוכה א׳",
                "work_he": "עבודת ישראל",
                "source_provider": "sefaria",
                "score": 188.0,
                "era_year": 1814,
                "full_he": shared_txt,
                "centered_excerpt_he": shared_txt,
            },
            {
                "sefaria_ref": "Bnei Yissaschar, Kislev and Tevet 4:88:8",
                "he_ref": "בני יששכר, מאמרי כסלו וטבת ד׳:פ״ח:ח׳",
                "work_he": "בני יששכר",
                "source_provider": "sefaria",
                "score": 210.0,
                "era_year": 1841,
                "full_he": "לשנה אחרת קבעום למה המתינו עד שנה האחרת עמששל ולא קבעו בשנה הראשונה",
                "centered_excerpt_he": "לשנה אחרת קבעום למה המתינו עד שנה האחרת",
            },
            {
                "sefaria_ref": "Bnei Yissaschar, Kislev and Tevet 4:96:1",
                "he_ref": "בני יששכר, מאמרי כסלו וטבת ד׳:צ״ו:א׳",
                "work_he": "בני יששכר",
                "source_provider": "sefaria",
                "score": 150.0,
                "era_year": 1841,
                "full_he": "לשנה האחרת קבעום וכו כיון שראו ברוח הקודש לשנה האחרת",
                "centered_excerpt_he": "לשנה האחרת קבעום",
            },
            {
                "sefaria_ref": "Peri Tzadik, Chanukah 8:1",
                "he_ref": "פרי צדיק, חנוכה ח׳:א׳",
                "work_he": "פרי צדיק",
                "source_provider": "sefaria",
                "score": 175.0,
                "era_year": 1900,
                "full_he": "לשנה אחרת קבעום והקשה בס עבודת ישראל הלא זריזים מקדימין למצות ומדוע המתינו לשנה אחרת",
                "centered_excerpt_he": "והקשה בס עבודת ישראל הלא זריזים מקדימין למצות",
            },
        ]
        folded = deduplicate_and_fold_candidates(cands, max_candidates=10)
        folded = detect_lineage_hints(folded)
        refs = [c["sefaria_ref"] for c in folded]
        # Canonical Sefaria replaces duplicate Otzaria entry
        self.assertIn("Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1", refs)
        self.assertNotIn("Otzaria:ספר עבודת ישראל מהמגיד מקאזניץ#181", refs)
        # Bnei Yissaschar folded to 1 primary slot with sibling in also_in_refs
        bnei = next(c for c in folded if c["sefaria_ref"].startswith("Bnei Yissaschar"))
        self.assertIn("Bnei Yissaschar, Kislev and Tevet 4:96:1", bnei.get("also_in_refs", []))
        # Peri Tzadik detects explicit citation of earlier Avodat Yisrael
        peri = next(c for c in folded if c["sefaria_ref"].startswith("Peri Tzadik"))
        self.assertIn(
            "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1",
            peri.get("cites_earlier_refs", []),
        )

    def test_soft_question_window_boost_never_drops_dual_question_passage(self) -> None:
        from smlib.collective_motifs import motif_content_stems

        anchor = "והקשו בספרים למה המתינו עד שנה אחרת ולא קבעו תיכף"
        stems = set(motif_content_stems(anchor, "והקשו בספרים"))
        self.assertTrue(is_interrogative_cue("והקשו בספרים", anchor))
        # Dual-question passage (e.g. Yismach Moshe raising both 7-vs-8 AND why-wait)
        dual_q = (
            "הקשה הבית יוסף למה תקנו ח ימים הלא הנס רק ז ימים וגם לשנה אחרת קבעום "
            "דלמה המתינו על שנה אחרת הוה להו לתקן תיכף אחר הנס"
        )
        wrong_q = (
            "בטור הביא לשנה אחרת קבעום ח ימים טובים הקשה הבית יוסף למה קבעו ח ימים הלא בשמן שבפך היה בו להדליק ליל אחד"
        )
        b_dual = question_window_boost(dual_q, stems, is_kushya=True)
        b_wrong = question_window_boost(wrong_q, stems, is_kushya=True)
        self.assertGreater(b_dual, b_wrong)
        self.assertGreaterEqual(b_wrong, 0.0)

    def test_motif_scoped_distractor_learning_does_not_ban_other_motifs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)

            inv_by_id = {
                "v1": {
                    "vague_id": "v1",
                    "maamar_id": "chanukah-5672-04",
                    "cue": "והקשו בספרים",
                    "motif_signature": "shabbat 21b|אחרת_המתנ_שנ",
                }
            }
            authored = {"v1": {"vague_id": "v1", "resolution": "sefaria_match"}}
            bmeta = {
                "b-can": {"vague_id": "canary-1", "is_canary": True, "candidate_sefaria_ref": "Turei Zahav OC 670:1"},
                "b-taz": {
                    "vague_id": "v1",
                    "is_canary": False,
                    "motif_signature": "shabbat 21b|אחרת_המתנ_שנ",
                    "candidate_sefaria_ref": "Turei Zahav on Shulchan Arukh, Orach Chayim 670:1",
                },
            }
            verdicts = {
                "b-can": {"verdict": "rejected"},
                "b-taz": {"verdict": "rejected"},
            }
            mvc.record_vague_run_feedback(store, "run_motif_1", inv_by_id, authored, bmeta, {"v1": "b-taz"}, verdicts)
            rej_motifs = store.get_active_set("vague", "rejected_motif_targets")
            self.assertIn(
                "shabbat 21b|אחרת_המתנ_שנ|Turei Zahav on Shulchan Arukh, Orach Chayim 670:1",
                rej_motifs,
            )

            # Filtered ONLY on the matching motif_signature, still eligible on 7-vs-8-days motif!
            cands = [{"sefaria_ref": "Turei Zahav on Shulchan Arukh, Orach Chayim 670:1", "score": 100.0}]
            f_same = spvb.filter_vague_candidates_with_learning(
                cands,
                "והקשו בספרים",
                motif_signature="shabbat 21b|אחרת_המתנ_שנ",
                rejected_motif_targets=rej_motifs,
            )
            f_other = spvb.filter_vague_candidates_with_learning(
                cands,
                "והקשו בספרים",
                motif_signature="shabbat 21b|שבעה_שמונה_ימים",
                rejected_motif_targets=rej_motifs,
            )
            self.assertEqual(f_same, [])
            self.assertEqual(len(f_other), 1)

    def test_validate_batch_vague_author_multi_witness_and_option_c_builders(self) -> None:
        in_items = [
            {
                "vague_id": "vag-1",
                "member_vague_ids": ["vag-1", "vag-2"],
                "candidates": [
                    {"sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1"},
                    {"sefaria_ref": "Yismach Moshe, Vayeshev 9:5"},
                ],
            },
            {
                "vague_id": "vag-2",
                "candidates": [
                    {"sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1"},
                    {"sefaria_ref": "Yismach Moshe, Vayeshev 9:5"},
                ],
            },
        ]
        good_out = [
            {
                "vague_id": "vag-1",
                "member_vague_ids": ["vag-1", "vag-2"],
                "resolution": "sefaria_match",
                "selected_sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1",
                "attribution_note_he": "קושיה זו מובאת בעבודת ישראל ובישמח משה.",
                "additional_witnesses": [
                    {
                        "sefaria_ref": "Yismach Moshe, Vayeshev 9:5",
                        "relation_to_primary": "independent",
                        "note_he": "מקשה מדוע המתינו עד שנה אחרת.",
                    }
                ],
            }
        ]
        cnt, errs, _ = vb.validate_vague_author(in_items, good_out)
        self.assertEqual(cnt, 2)
        self.assertEqual(errs, [])

        # Duplicate ref in additional_witnesses fails validation
        bad_out = [
            {
                **good_out[0],
                "additional_witnesses": [
                    {
                        "sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1",
                        "relation_to_primary": "independent",
                        "note_he": "כפילות אסורה.",
                    }
                ],
            }
        ]
        _, bad_errs, _ = vb.validate_vague_author(in_items, bad_out)
        self.assertTrue(any("duplicate" in e for e in bad_errs))

        # Option C schema & index builder check
        sample_shards = {
            "chanukah-5672-04": {
                "maamar_id": "chanukah-5672-04",
                "section_id": "chanukah",
                "year": {"hebrew": 'תרע"ב', "numeric": 5672},
                "title": {"header_he": 'חנוכה תרע"ב'},
                "segments": [
                    {"seg_index": 2, "source_raw": "והקשו בספרים למה המתינו עד שנה אחרת", "step_he": "קושית הספרים"}
                ],
                "citations": [
                    {
                        "citation_id": "cit-vag-1",
                        "seg_index": 2,
                        "source_anchor": {
                            "char_start": 0,
                            "char_end": 35,
                            "exact_text": "והקשו בספרים למה המתינו עד שנה אחרת",
                        },
                        "display_ref_he": "עבודת ישראל, חנוכה א׳",
                        "sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1",
                        "sefaria_url": "https://www.sefaria.org/Avodat_Yisrael",
                        "canonical_excerpt_he": "לשנה אחרת קבעום בהלל והודאה ולכאורה תמוה מדוע המתינו",
                        "attribution_note_he": "קושיה זו מובאת בעבודת ישראל.",
                        "motif_id": "motif-shabbat-21b-test",
                        "collective_witnesses": [
                            {
                                "sefaria_ref": "Yismach Moshe, Vayeshev 9:5",
                                "display_ref_he": "ישמח משה, וישב ט׳:ה׳",
                                "era_year": 1866,
                                "relation_to_primary": "independent",
                                "note_he": "מקשה מדוע המתינו.",
                            }
                        ],
                        "verification": {
                            "status": "verified_paraphrase",
                            "method": "context_free_verifier_agent",
                            "confidence": 0.92,
                            "audit_id": "aud-1",
                        },
                    }
                ],
            }
        }
        schema_doc = json.loads((ROOT / "schema" / "collective-motifs.schema.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            reg_p = Path(td) / "reg.json"
            idx_p = Path(td) / "collective_motifs.json"
            lrn_store = AdaptiveLearningStore.load(Path(td) / "lrn.json")
            build_collective_motif_registry(sample_shards, existing_registry_path=reg_p, out_path=reg_p, write=True)
            cm_doc = build_collective_motifs_index(
                sample_shards, store=lrn_store, sqlite_path=None, registry_path=reg_p, out_path=idx_p, write=True
            )
            verr = vd.ValidationErrorList()
            vd.validate_against_schema(cm_doc, schema_doc, schema_doc, "collective_motifs", verr)
            self.assertEqual(verr.errors, [])
            self.assertEqual(cm_doc["summary"]["total_motifs"], 1)
            self.assertEqual(cm_doc["summary"]["total_witnesses"], 2)

    def test_validate_vague_author_multi_occurrence_member_vague_ids_and_unique_allocation(self) -> None:
        in_items = [
            {
                "vague_id": "vag-chanukah-5672-04-02-006",
                "motif_id": "motif-shabbat-21b-mtnv-ad-2ae599",
                "member_vague_ids": ["vag-chanukah-5672-04-02-006", "vag-chanukah-5673-04-04-014"],
                "candidates": [
                    {"sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1"},
                    {"sefaria_ref": "Bnei Yissaschar, Kislev and Tevet 2:1"},
                ],
            }
        ]
        good_out = [
            {
                "vague_id": "vag-chanukah-5672-04-02-006",
                "motif_id": "motif-shabbat-21b-mtnv-ad-2ae599",
                "member_vague_ids": ["vag-chanukah-5672-04-02-006", "vag-chanukah-5673-04-04-014"],
                "resolution": "sefaria_match",
                "selected_sefaria_ref": "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1",
                "attribution_note_he": "קושיה זו מובאת בעבודת ישראל ובספרים רבים",
                "additional_witnesses": [
                    {
                        "sefaria_ref": "Bnei Yissaschar, Kislev and Tevet 2:1",
                        "relation_to_primary": "same_lineage",
                        "note_he": "מביא אותה קושיה בסגנון דומה",
                    }
                ],
            }
        ]
        _, errs_ok, _ = vb.validate_vague_author(in_items, good_out)
        self.assertEqual(errs_ok, [])

        dropped_out = [{k: v for k, v in good_out[0].items() if k != "member_vague_ids"}]
        _, errs_drop, _ = vb.validate_vague_author(in_items, dropped_out)
        self.assertTrue(any("Dropped member_vague_ids" in e for e in errs_drop))

        seen_vids: set[str] = set()
        existing_shard_vids = {"vag-chanukah-5672-04-02-006"}
        emitted_cids: set[str] = set()
        existing_cit = {"citation_id": "cit-vag-chanukah-5672-04-02-006"}
        vid_new_first = evr.allocate_unique_vague_id(
            "chanukah-5672-04",
            2,
            None,
            base_seq=6,
            seen_vague_ids=seen_vids,
            existing_shard_vids=existing_shard_vids,
            emitted_existing_cids=emitted_cids,
        )
        self.assertEqual(vid_new_first, "vag-chanukah-5672-04-02-007")
        vid_existing = evr.allocate_unique_vague_id(
            "chanukah-5672-04",
            2,
            existing_cit,
            base_seq=7,
            seen_vague_ids=seen_vids,
            existing_shard_vids=existing_shard_vids,
            emitted_existing_cids=emitted_cids,
        )
        self.assertEqual(vid_existing, "vag-chanukah-5672-04-02-006")
        vid_dup_cit = evr.allocate_unique_vague_id(
            "chanukah-5672-04",
            2,
            existing_cit,
            base_seq=8,
            seen_vague_ids=seen_vids,
            existing_shard_vids=existing_shard_vids,
            emitted_existing_cids=emitted_cids,
        )
        self.assertIsNone(vid_dup_cit)

    def test_merge_marked_unconfirmed_gating_and_backfill_preservation(self) -> None:
        self.assertTrue(mvc.is_blind_verdict_accepted("accepted"))
        self.assertTrue(mvc.is_blind_verdict_accepted("accepted_with_girsa_note"))
        self.assertFalse(mvc.is_blind_verdict_accepted("marked_unconfirmed"))
        self.assertFalse(mvc.is_blind_verdict_accepted("rejected"))

        orig_cit = {
            "citation_id": "cit-vag-vayeshev-5677-01-08-072",
            "seg_index": 8,
            "sefaria_ref": "Sefer HaIkkarim, Maamar 4:26:10",
            "verification": {"status": "verified_paraphrase", "audit_id": "aud-cit-vag-vayeshev-5677-01-08-072"},
        }
        orig_audit = {"audit_id": "aud-cit-vag-vayeshev-5677-01-08-072", "verdict": "accepted"}
        shard_docs = {"vayeshev-5677-01": {"citations": []}}
        new_audits: list[dict[str, object]] = []
        restored_cids: set[tuple[str, str]] = set()
        restored_aids: set[str] = set()

        did_restore = mvc.restore_existing_vague_citation(
            "vayeshev-5677-01",
            "cit-vag-vayeshev-5677-01-08-072",
            shard_docs=shard_docs,
            existing_cits_by_mid_cid={("vayeshev-5677-01", "cit-vag-vayeshev-5677-01-08-072"): orig_cit},
            existing_audits_by_id={"aud-cit-vag-vayeshev-5677-01-08-072": orig_audit},
            new_audits=new_audits,
            restored_cids=restored_cids,
            restored_aids=restored_aids,
        )
        self.assertTrue(did_restore)
        self.assertEqual(shard_docs["vayeshev-5677-01"]["citations"], [orig_cit])
        self.assertEqual(new_audits, [orig_audit])
        # Second restore attempt is idempotent
        self.assertFalse(
            mvc.restore_existing_vague_citation(
                "vayeshev-5677-01",
                "cit-vag-vayeshev-5677-01-08-072",
                shard_docs=shard_docs,
                existing_cits_by_mid_cid={("vayeshev-5677-01", "cit-vag-vayeshev-5677-01-08-072"): orig_cit},
                existing_audits_by_id={"aud-cit-vag-vayeshev-5677-01-08-072": orig_audit},
                new_audits=new_audits,
                restored_cids=restored_cids,
                restored_aids=restored_aids,
            )
        )

    def test_score_scoped_vague_shards_attaches_accuracy_scores(self) -> None:
        doc: dict[str, object] = {
            "maamar_id": "chanukah-5672-04",
            "section_id": "chanukah",
            "year": {"hebrew": 'תרע"ב', "numeric": 5672},
            "segments": [
                {
                    "seg_index": 2,
                    "source_raw": "והקשו בספרים למה המתינו עד שנה אחרת ולא קבעו תיכף",
                    "step_he": "קושית הספרים",
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-vag-chanukah-5672-04-02-006",
                    "seg_index": 2,
                    "source_anchor": {
                        "char_start": 0,
                        "char_end": 50,
                        "exact_text": "והקשו בספרים למה המתינו עד שנה אחרת ולא קבעו תיכף",
                    },
                    "category": "chassidus_acharonim",
                    "citation_mode": "paraphrase",
                    "usage_role": "primary_source",
                    "display_ref_he": "ישמח משה, פרשת וישב ט׳:ה׳",
                    "sefaria_ref": "Yismach Moshe, Vayeshev 9:5",
                    "canonical_excerpt_he": "לשנה אחרת קבעום דלמה המתינו על שנה אחרת הוה להו לתקן תיכף אחר הנס",
                    "source_text_available": True,
                    "verification": {
                        "status": "verified_paraphrase",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.92,
                        "audit_id": "aud-cit-vag-chanukah-5672-04-02-006",
                    },
                }
            ],
        }
        shard_docs = {"chanukah-5672-04": doc}
        scored = mvc.score_scoped_vague_shards(
            shard_docs, {"chanukah-5672-04"}, sqlite_path=Path("nonexistent_db.sqlite")
        )
        self.assertEqual(scored, 1)
        cits = doc["citations"]
        if not isinstance(cits, list) or not isinstance(cits[0], dict):
            self.fail("Expected citations list")
        ver = cits[0].get("verification")
        if not isinstance(ver, dict):
            self.fail("Expected verification dict")
        scores = ver.get("accuracy_scores")
        if not isinstance(scores, dict):
            self.fail("Expected accuracy_scores dict")
        self.assertIn("composite_score", scores)
        dims = scores.get("dimensions")
        if not isinstance(dims, dict):
            self.fail("Expected dimensions dict")
        self.assertIn("topic_alignment", dims)


if __name__ == "__main__":
    unittest.main()
