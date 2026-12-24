"""WP4 Unit Tests: Parashah-Conditioned PMI, Halachic Operators, Typological Entity Masking, Dialectical Dyads, Holiday Generalization & 3-Tier Semantic Slugger."""

from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Any
import unittest

from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.theme_generalizer import (
    AUTO_THEME_SLUG_RE,
    are_contrastive_twin_themes,
    compute_parashah_conditioned_witness_pmi,
    compute_soft_marginal_topic_weight,
    detect_dialectical_dyads,
    detect_sochatchov_halachic_operators,
    generalize_and_reslug_themes_corpus,
    generate_semantic_theme_slug,
    mask_typological_entities_and_blend,
)


class TestWP4ThemesAndParallels(unittest.TestCase):
    def test_parashah_conditioned_witness_pmi_penalizes_home_sugya_and_rewards_cross_section_bridge(self) -> None:
        shards: dict[str, dict[str, object]] = {
            f"chanukah-567{i}-01": {
                "section_id": "chanukah",
                "citations": [{"sefaria_ref": "Shabbat 21b:3"}],
            }
            for i in range(1, 7)
        }
        shards["vaeschanan-5675-01"] = {
            "section_id": "vaeschanan",
            "citations": [{"sefaria_ref": "Shabbat 21b:3"}, {"sefaria_ref": "Deuteronomy 6:4"}],
        }
        shards["vaeschanan-5676-01"] = {
            "section_id": "vaeschanan",
            "citations": [{"sefaria_ref": "Deuteronomy 6:4"}],
        }
        shards["vaeschanan-5677-01"] = {
            "section_id": "vaeschanan",
            "citations": [{"sefaria_ref": "Deuteronomy 6:4"}],
        }

        pmi = compute_parashah_conditioned_witness_pmi(shards)
        # Shabbat 21b:3 in vaeschanan (1 of 3) is far more surprising than Shabbat 21b:3 in chanukah (6 of 6)
        self.assertGreater(pmi[("vaeschanan", "Shabbat 21b:3")], pmi[("chanukah", "Shabbat 21b:3")])

    def test_halachic_operators_dialectical_dyads_typological_masking_and_soft_marginal_gating(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AdaptiveLearningStore.load(Path(tmp) / "learning.json")
            prose = (
                "והנה יש לחלק בין חפצא לגברא וכן בענין הכנה דרבה דחול מכין לשבת, "
                "וכן בעבודת ה' יש בחינת יראה ובחינת אהבה וחיבור מוחין ומידות, "
                "ויוסף הצדיק הוא בחינת יסוד המקשר את ישראל בגלות מצרים שהוא מיצרים."
            )
            ops = detect_sochatchov_halachic_operators(prose, maamar_id="m1", learning_store=store)
            self.assertIn("cheftza_gavra", ops)
            self.assertIn("hachanah_drabbah", ops)

            dyads = detect_dialectical_dyads(prose, maamar_id="m1", learning_store=store)
            self.assertIn("yirah_ahavah", dyads)
            self.assertIn("mochin_midot", dyads)

            masked = mask_typological_entities_and_blend(
                prose,
                section_id="chanukah",
                base_pasuk_phrases=["ויוסף הצדיק הוא"],
            )
            self.assertIn("[PLACE]", masked.masked_text_he)
            self.assertTrue(any("מצרים->" in c for c in masked.active_correlates))
            self.assertGreater(masked.entity_posteriors["מצרים"], 0.70)

            w_yesod = compute_soft_marginal_topic_weight({"yesod": 0.85, "tirutz": 0.15})
            w_mashal = compute_soft_marginal_topic_weight({"mashal": 0.90, "opening": 0.10})
            self.assertGreater(w_yesod, w_mashal)

    def test_contrastive_twin_veto_holiday_generalization_and_3tier_semantic_slugger(self) -> None:
        self.assertTrue(
            are_contrastive_twin_themes(
                "נר חנוכה: כבתה אין זקוק לה",
                "שיטת כבתה זקוק לה בנר המערבי",
            )
        )
        self.assertFalse(
            are_contrastive_twin_themes(
                "אור הגנוז בתורה שבעל פה",
                "הארת התורה שבעל פה בחשכת הגלות",
            )
        )

        themes_doc: dict[str, object] = {
            "schema_version": "1.0.0",
            "themes": [
                {
                    "theme_id": "auto-theme-top-0002",
                    "title_he": "בנר חנוכה: כבתה אין זקוק לה והארת הפנימיות",
                    "core_question_he": "מדוע כבתה אין זקוק לה?",
                    "executive_synthesis_he": "שורש ההארה הפנימית שאינה מתבטלת לעולם.",
                    "related_topic_ids": ["kedushah"],
                    "shared_canonical_anchors": [{"sefaria_ref": "Shabbat 21b:3", "display_ref_he": "שבת כ״א ע״ב"}],
                    "study_pathway": [
                        {
                            "step": 1,
                            "maamar_id": "chanukah-5671-01",
                            "section_title_he": "חנוכה",
                            "year_he": 'תרע"א',
                            "pathway_role": "foundational_yesod",
                            "pathway_role_label_he": "יסוד",
                            "distinctive_angle_he": "יסוד",
                        },
                        {
                            "step": 2,
                            "maamar_id": "miketz-5672-01",
                            "section_title_he": "פרשת מקץ",
                            "year_he": 'תרע"ב',
                            "pathway_role": "deepening_mechanism",
                            "pathway_role_label_he": "העמקה",
                            "distinctive_angle_he": "העמקה",
                        },
                        {
                            "step": 3,
                            "maamar_id": "vayigash-5673-01",
                            "section_title_he": "פרשת ויגש",
                            "year_he": 'תרע"ג',
                            "pathway_role": "avodah_culmination",
                            "pathway_role_label_he": "עבודה",
                            "distinctive_angle_he": "עבודה",
                        },
                    ],
                    "verification": {"status": "verified", "coherence_score": 0.92, "audit_id": "aud-th-1"},
                },
                {
                    "theme_id": "auto-theme-top-0178",
                    "title_he": "כבתה זקוק לה — תמידות העבודה",
                    "core_question_he": "מתי כבתה זקוק לה?",
                    "executive_synthesis_he": "חיוב התמדת ההתעוררות מצד המקבל.",
                    "related_topic_ids": ["kedushah"],
                    "shared_canonical_anchors": [{"sefaria_ref": "Shabbat 21b:3", "display_ref_he": "שבת כ״א ע״ב"}],
                    "study_pathway": [
                        {
                            "step": 1,
                            "maamar_id": "chanukah-5671-01",
                            "section_title_he": "חנוכה",
                            "year_he": 'תרע"א',
                            "pathway_role": "foundational_yesod",
                            "pathway_role_label_he": "יסוד",
                            "distinctive_angle_he": "יסוד",
                        },
                        {
                            "step": 2,
                            "maamar_id": "chanukah-5674-01",
                            "section_title_he": "חנוכה",
                            "year_he": 'תרע"ד',
                            "pathway_role": "avodah_culmination",
                            "pathway_role_label_he": "עבודה",
                            "distinctive_angle_he": "עבודה",
                        },
                    ],
                    "verification": {"status": "verified", "coherence_score": 0.90, "audit_id": "aud-th-2"},
                },
            ],
        }
        shards: dict[str, dict[str, object]] = {
            "chanukah-5671-01": {
                "section_id": "chanukah",
                "mavo": {"summary_he": "כבתה אין זקוק לה"},
                "theme_memberships": [
                    {"theme_id": "auto-theme-top-0002", "centrality": "flagship", "distinctive_contribution_he": "א"}
                ],
            },
            "miketz-5672-01": {
                "section_id": "miketz",
                "mavo": {"summary_he": "הארת הפנימיות במקץ"},
                "theme_memberships": [
                    {"theme_id": "auto-theme-top-0002", "centrality": "core", "distinctive_contribution_he": "ב"}
                ],
            },
            "vayigash-5673-01": {
                "section_id": "vayigash",
                "mavo": {"summary_he": "עבודת הקודש בויגש"},
                "theme_memberships": [],
            },
            "chanukah-5674-01": {
                "section_id": "chanukah",
                "mavo": {"summary_he": "כבתה זקוק לה"},
                "theme_memberships": [
                    {"theme_id": "auto-theme-top-0178", "centrality": "core", "distinctive_contribution_he": "ג"}
                ],
            },
        }
        toc_doc: dict[str, object] = {
            "volumes": [
                {
                    "sections": [
                        {
                            "years": [
                                {
                                    "maamarim": [
                                        {"maamar_id": "chanukah-5671-01", "theme_ids": ["auto-theme-top-0002"]},
                                        {"maamar_id": "chanukah-5674-01", "theme_ids": ["auto-theme-top-0178"]},
                                    ]
                                }
                            ]
                        }
                    ]
                }
            ]
        }
        audits_doc: dict[str, object] = {
            "audits": [
                {
                    "audit_id": "aud-th-1",
                    "target_object_id": "auto-theme-top-0002",
                    "blind_inputs": {"shem_mishmuel_ref": "Theme:auto-theme-top-0002"},
                },
                {
                    "audit_id": "aud-th-2",
                    "target_object_id": "auto-theme-top-0178",
                    "blind_inputs": {"shem_mishmuel_ref": "Theme:auto-theme-top-0178"},
                },
            ]
        }

        slug_map = generalize_and_reslug_themes_corpus(
            themes_doc,
            shards,
            toc_doc=toc_doc,
            global_audits_doc=audits_doc,
        )
        self.assertEqual(len(slug_map), 2)
        for new_slug in slug_map.values():
            self.assertIsNone(AUTO_THEME_SLUG_RE.match(new_slug))
            self.assertRegex(new_slug, r"^[a-z0-9-]+$")

        t_list = themes_doc["themes"]
        self.assertIsInstance(t_list, list)
        th0, th1 = t_list[0], t_list[1]
        # Theme 0 spans chanukah + miketz + vayigash (ExScopeShare = 2/3 >= 0.25 across 2 non-home sections) -> generalized!
        self.assertTrue(th0.get("scope_generalized"))
        self.assertNotIn("בנר חנוכה", th0["title_he"])
        self.assertTrue(bool(th0.get("search_aliases_he")))
        self.assertEqual(len(th0.get("exemplars", [])), 3)
        self.assertIn("auto-theme-top-0002", th0["legacy_theme_ids"])
        # Contrastive twin veto linked them symmetrically via contrasts_with instead of merging!
        self.assertIn(th1["theme_id"], th0["contrasts_with"])
        self.assertIn(th0["theme_id"], th1["contrasts_with"])
        # Shards, ToC, and global audits updated atomically
        self.assertEqual(shards["chanukah-5671-01"]["theme_memberships"][0]["theme_id"], th0["theme_id"])  # type: ignore[index]
        self.assertEqual(audits_doc["audits"][0]["target_object_id"], th0["theme_id"])  # type: ignore[index]
        self.assertEqual(audits_doc["audits"][0]["blind_inputs"]["shem_mishmuel_ref"], f"Theme:{th0['theme_id']}")  # type: ignore[index]

        # Collision test: Tier-3 appends highest-IDF Yesod concept modifier, never numeric -2
        used = {"ohr-haganuz"}
        collided = generate_semantic_theme_slug(
            "אור הגנוז",
            "התגלות החכמה והבינה במסירות נפש",
            used_slugs=used,
            corpus_stem_idf={"חכמה": 3.8, "בינה": 2.1},
        )
        self.assertNotRegex(collided, r"-\d+$")
        self.assertTrue(collided.startswith("ohr-haganuz-"))

    def test_coupled_duplicate_theme_deduplication_and_root_preserving_multiword_slugs(self) -> None:
        used: set[str] = set()
        self.assertEqual(
            generate_semantic_theme_slug("ברית הלשון וברית המעור", "", used_slugs=used),
            "brit-halashon-ubrit-hamaor",
        )
        self.assertEqual(
            generate_semantic_theme_slug("משיח בן יוסף ובן דוד", "", used_slugs=used),
            "mashiach-ben-yosef-uben-david",
        )
        self.assertEqual(
            generate_semantic_theme_slug("אפרים ומנשה", "", used_slugs=used),
            "efrayim-umenasheh",
        )
        self.assertEqual(
            generate_semantic_theme_slug("שמירת הברית", "", used_slugs=used),
            "shmirat-habrit",
        )
        self.assertEqual(
            generate_semantic_theme_slug("שבת זכור ושמור", "", used_slugs=used),
            "shabbat-zachor-veshamor",
        )

        # Coupled deduplication absorbs redundant `auto-theme-top-0099` ("הלל והודאה בחנוכה") into `kevaum-hallel-hodaah`
        themes_doc: dict[str, object] = {
            "schema_version": "1.0.0",
            "themes": [
                {
                    "theme_id": "kevaum-hallel-hodaah",
                    "title_he": "קבעום ועשאום ימים טובים בהלל ובהודאה: מהות קביעת חנוכה לדורות",
                    "core_question_he": "מדוע נקבע חנוכה להלל ולהודאה?",
                    "executive_synthesis_he": "הלל והודאה.",
                    "related_topic_ids": ["top-0010"],
                    "shared_canonical_anchors": [{"sefaria_ref": "Shabbat 21b:11", "display_ref_he": "שבת כ״א ע״ב"}],
                    "study_pathway": [
                        {
                            "step": 1,
                            "maamar_id": "chanukah-5677-02",
                            "section_title_he": "חנוכה",
                            "year_he": 'תרע"ז',
                            "pathway_role": "foundational_yesod",
                            "pathway_role_label_he": "יסוד",
                            "distinctive_angle_he": "יסוד",
                        }
                    ],
                    "verification": {"status": "verified", "coherence_score": 0.94, "audit_id": "aud-thm-004"},
                },
                {
                    "theme_id": "auto-theme-top-0099",
                    "title_he": "הלל והודאה בחנוכה",
                    "core_question_he": "מה ענין הלל והודאה בחנוכה?",
                    "executive_synthesis_he": "הלל והודאה.",
                    "related_topic_ids": ["top-0099"],
                    "shared_canonical_anchors": [{"sefaria_ref": "Shabbat 21b:11", "display_ref_he": "שבת כ״א ע״ב"}],
                    "study_pathway": [
                        {
                            "step": 1,
                            "maamar_id": "chanukah-5672-04",
                            "section_title_he": "חנוכה",
                            "year_he": 'תרע"ב',
                            "pathway_role": "deepening_mechanism",
                            "pathway_role_label_he": "העמקה",
                            "distinctive_angle_he": "העמקה",
                        }
                    ],
                    "verification": {"status": "verified", "coherence_score": 0.91, "audit_id": "aud-thm-012"},
                },
            ],
        }
        shards: dict[str, dict[str, object]] = {
            "chanukah-5672-04": {
                "section_id": "chanukah",
                "mavo": {"summary_he": "הלל והודאה"},
                "theme_memberships": [
                    {"theme_id": "kevaum-hallel-hodaah", "centrality": "flagship", "distinctive_contribution_he": "א"},
                    {"theme_id": "auto-theme-top-0099", "centrality": "core", "distinctive_contribution_he": "ב"},
                ],
            },
            "chanukah-5677-02": {
                "section_id": "chanukah",
                "mavo": {"summary_he": "קבעום בהלל"},
                "theme_memberships": [
                    {"theme_id": "kevaum-hallel-hodaah", "centrality": "core", "distinctive_contribution_he": "ג"}
                ],
            },
        }
        toc_doc: dict[str, object] = {
            "volumes": [
                {
                    "sections": [
                        {
                            "years": [
                                {
                                    "maamarim": [
                                        {
                                            "maamar_id": "chanukah-5672-04",
                                            "theme_ids": ["kevaum-hallel-hodaah", "auto-theme-top-0099"],
                                        }
                                    ]
                                }
                            ]
                        }
                    ]
                }
            ]
        }
        audits_doc: dict[str, object] = {
            "audits": [
                {"audit_id": "aud-thm-004", "target_object_id": "kevaum-hallel-hodaah"},
                {"audit_id": "aud-thm-012", "target_object_id": "auto-theme-top-0099"},
            ]
        }
        smap = generalize_and_reslug_themes_corpus(
            themes_doc,
            shards,
            toc_doc=toc_doc,
            global_audits_doc=audits_doc,
        )
        self.assertEqual(smap["auto-theme-top-0099"], "kevaum-hallel-hodaah")
        merged_list: list[dict[str, Any]] = themes_doc["themes"]  # type: ignore[assignment]
        self.assertEqual(len(merged_list), 1)
        merged_th = merged_list[0]
        self.assertIn("auto-theme-top-0099", merged_th["legacy_theme_ids"])
        self.assertEqual([s["maamar_id"] for s in merged_th["study_pathway"]], ["chanukah-5672-04", "chanukah-5677-02"])
        self.assertEqual([s["step"] for s in merged_th["study_pathway"]], [1, 2])
        self.assertEqual(len(shards["chanukah-5672-04"]["theme_memberships"]), 1)  # type: ignore[arg-type]
        self.assertEqual(
            toc_doc["volumes"][0]["sections"][0]["years"][0]["maamarim"][0]["theme_ids"],  # type: ignore[index]
            ["kevaum-hallel-hodaah"],
        )
        self.assertEqual([a["audit_id"] for a in audits_doc["audits"]], ["aud-thm-004"])  # type: ignore[union-attr]

    def test_generalized_themes_validate_against_schema_and_parallel_retriever_wires_operators(self) -> None:
        import parallel_retriever as pr
        import validate_data as vd

        themes_schema = vd.load_json(vd.SCHEMA_DIR / "themes.schema.json")
        sample_themes_doc: dict[str, object] = {
            "schema_version": "1.1.0",
            "themes": [
                {
                    "theme_id": "kavah-ein-zakuk-lah-pnimiyut",
                    "legacy_theme_ids": ["auto-theme-top-0002"],
                    "contrasts_with": ["kavah-zakuk-lah"],
                    "search_aliases_he": ["בנר חנוכה: כבתה אין זקוק לה"],
                    "scope_generalized": True,
                    "exemplars": [
                        {
                            "section_id": "chanukah",
                            "section_title_he": "חנוכה",
                            "maamar_ids": ["chanukah-5671-01"],
                        },
                        {
                            "section_id": "miketz",
                            "section_title_he": "פרשת מקץ",
                            "maamar_ids": ["miketz-5672-01"],
                        },
                    ],
                    "title_he": "כבתה אין זקוק לה והארת הפנימיות",
                    "core_question_he": "מדוע כבתה אין זקוק לה?",
                    "executive_synthesis_he": "שורש ההארה הפנימית שאינה מתבטלת לעולם.",
                    "related_topic_ids": ["kedushah"],
                    "shared_canonical_anchors": [{"sefaria_ref": "Shabbat 21b:3", "display_ref_he": "שבת כ״א ע״ב"}],
                    "study_pathway": [
                        {
                            "step": 1,
                            "maamar_id": "chanukah-5671-01",
                            "section_title_he": "חנוכה",
                            "year_he": 'תרע"א',
                            "pathway_role": "foundational_yesod",
                            "pathway_role_label_he": "יסוד",
                            "distinctive_angle_he": "יסוד",
                        },
                        {
                            "step": 2,
                            "maamar_id": "miketz-5672-01",
                            "section_title_he": "פרשת מקץ",
                            "year_he": 'תרע"ב',
                            "pathway_role": "avodah_culmination",
                            "pathway_role_label_he": "עבודה",
                            "distinctive_angle_he": "עבודה",
                        },
                    ],
                    "verification": {"status": "verified", "coherence_score": 0.92, "audit_id": "aud-th-1"},
                }
            ],
        }
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(sample_themes_doc, themes_schema, themes_schema, "themes.json", errs)
        self.assertEqual(errs.errors, [])

        prof = pr.build_unit_profile(
            {
                "maamar_id": "miketz-5672-01",
                "section_id": "miketz",
                "title": {"header_he": "פרשת מקץ"},
                "mavo": {"summary_he": "חפצא וגברא והכנה דרבה וחיבור יראה ואהבה אצל יוסף במצרים"},
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "ויש לחלק בין חפצא לגברא והכנה דרבה ביראה ואהבה אצל יוסף במצרים.",
                    }
                ],
                "citations": [],
                "parallels": [],
            }
        )
        self.assertIn("cheftza_gavra", prof["halachic_operators"])
        self.assertIn("hachanah_drabbah", prof["halachic_operators"])
        self.assertIn("yirah_ahavah", prof["dialectical_dyads"])
        self.assertIn("[PERSON]", prof["masked_concept_text_he"])


if __name__ == "__main__":
    unittest.main()
