"""WP5 Unit Tests: Typed Scholarly Predicates, Longitudinal Idea-Lineage Chains (`evolves_into`), Serrano Disparity Backbone & MMR Neighborhood Budgeting."""

from __future__ import annotations

from pathlib import Path

import unittest

from smlib.graph_predicates import (
    TYPED_SCHOLARLY_PREDICATES,
    derive_maamar_typed_predicate_edges,
    select_mmr_diverse_neighbors,
    serrano_disparity_backbone_filter,
)


class TestWP5TypedGraphAndDisparity(unittest.TestCase):
    def test_derives_typed_scholarly_predicates_and_longitudinal_evolves_into_chains(self) -> None:
        shards: dict[str, dict[str, object]] = {
            "chanukah-5671-01": {
                "section_id": "chanukah",
                "sequence_in_year": 1,
                "year": {"hebrew": 'תרע"א', "numeric": 5671},
                "segments": [
                    {
                        "seg_index": 2,
                        "source_raw": "ויש לחלק בין חפצא לגברא בענין נר חנוכה והכנה דרבה וחיבור יראה ואהבה.",
                    }
                ],
                "citations": [
                    {
                        "citation_id": "c1",
                        "seg_index": 2,
                        "sefaria_ref": "Shabbat 21b:3",
                        "display_ref_he": "שבת כ״א ע״ב",
                        "category": "bavli",
                        "usage_role": "resolved_contradiction",
                    },
                    {
                        "citation_id": "c2",
                        "seg_index": 2,
                        "sefaria_ref": "Genesis 1:3",
                        "display_ref_he": "בראשית א׳:ג׳",
                        "category": "tanach",
                        "usage_role": "proof_text",
                    },
                    {
                        "citation_id": "c3",
                        "seg_index": 2,
                        "sefaria_ref": "Zohar, Miketz 198a:2",
                        "display_ref_he": 'זוה"ק מקץ',
                        "category": "zohar_kabbalah",
                        "usage_role": "proof_text",
                    },
                ],
                "parallels": [
                    {
                        "parallel_id": "p1",
                        "seg_index": 2,
                        "sefaria_ref": "External:Avnei_Nezer_OC_52",
                        "target_work": {"sefer_he": "אבני נזר", "intellectual_stream": "sochatchov_avnei_nezer"},
                    },
                    {
                        "parallel_id": "p2",
                        "seg_index": 2,
                        "sefaria_ref": "Ner Mitzvah 1:2",
                        "target_work": {"sefer_he": 'נר מצוה למהר"ל', "intellectual_stream": "maharal"},
                    },
                ],
            },
            "chanukah-5674-01": {
                "section_id": "chanukah",
                "sequence_in_year": 1,
                "year": {"hebrew": 'תרע"ד', "numeric": 5674},
                "segments": [
                    {
                        "seg_index": 2,
                        "source_raw": "בענין חפצא וגברא וברירה דהוברר הדבר למפרע בנר חנוכה.",
                    }
                ],
                "citations": [
                    {
                        "citation_id": "c4",
                        "seg_index": 2,
                        "sefaria_ref": "Shabbat 21b:3",
                        "display_ref_he": "שבת כ״א ע״ב",
                        "category": "bavli",
                        "usage_role": "proof_text",
                    },
                    {
                        "citation_id": "c5",
                        "seg_index": 2,
                        "sefaria_ref": "Zohar, Miketz 198a:2",
                        "display_ref_he": 'זוה"ק מקץ',
                        "category": "zohar_kabbalah",
                        "usage_role": "proof_text",
                    },
                    {
                        "citation_id": "c6",
                        "seg_index": 2,
                        "sefaria_ref": "Beitzah 38a:1",
                        "display_ref_he": "ביצה ל״ח ע״א",
                        "category": "bavli",
                        "usage_role": "proof_text",
                    },
                ],
                "parallels": [],
            },
            "miketz-5671-01": {
                "section_id": "miketz",
                "sequence_in_year": 1,
                "year": {"hebrew": 'תרע"א', "numeric": 5671},
                "segments": [{"seg_index": 2, "source_raw": "גם במקץ יש חפצא וגברא באור החנוכה."}],
                "citations": [
                    {
                        "citation_id": "c7",
                        "seg_index": 2,
                        "sefaria_ref": "Shabbat 21b:3",
                        "display_ref_he": "שבת כ״א ע״ב",
                        "category": "bavli",
                        "usage_role": "proof_text",
                    },
                    {
                        "citation_id": "c8",
                        "seg_index": 2,
                        "sefaria_ref": "Zohar, Miketz 198a:2",
                        "display_ref_he": 'זוה"ק מקץ',
                        "category": "zohar_kabbalah",
                        "usage_role": "proof_text",
                    },
                ],
                "parallels": [],
            },
            "chanukah-5672-02": {
                "section_id": "chanukah",
                "sequence_in_year": 2,
                "year": {"hebrew": 'תרע"ב', "numeric": 5672},
                "segments": [{"seg_index": 2, "source_raw": "כבתה זקוק לה בתמידות."}],
                "citations": [],
                "parallels": [],
            },
        }
        themes_doc = {
            "themes": [
                {
                    "theme_id": "kavah-ein-zakuk-lah",
                    "study_pathway": [{"maamar_id": "chanukah-5671-01"}],
                    "contrasts_with": ["kavah-zakuk-lah"],
                },
                {
                    "theme_id": "kavah-zakuk-lah",
                    "study_pathway": [{"maamar_id": "chanukah-5672-02"}],
                    "contrasts_with": ["kavah-ein-zakuk-lah"],
                },
            ]
        }

        edges, evo_links = derive_maamar_typed_predicate_edges(shards, themes_doc=themes_doc)
        emitted_kinds = {ek for _s, _d, ek, _si in edges}
        for expected in TYPED_SCHOLARLY_PREDICATES:
            self.assertIn(expected, emitted_kinds)

        self.assertEqual(len(evo_links), 1)
        evo = evo_links[0]
        self.assertEqual(evo.from_maamar_id, "chanukah-5671-01")
        self.assertEqual(evo.to_maamar_id, "chanukah-5674-01")
        self.assertIn("Beitzah 38a:1", evo.added_witnesses)
        self.assertIn("bereirah", evo.added_operators)

    def test_serrano_disparity_backbone_and_mmr_neighborhood_budgeting(self) -> None:
        # Hub 0 has 15 weak noise edges (weight 0.05) + 1 strong multi-scale bridge (weight 2.5)
        raw_edges: list[tuple[int, int, str, float]] = [(0, idx, "shares_topic", 0.05) for idx in range(1, 16)]
        raw_edges.append((0, 99, "shares_topic", 2.5))
        raw_edges.append((0, 100, "builds_on_avnei_nezer", 0.2))

        filtered = serrano_disparity_backbone_filter(raw_edges, alpha=0.25, min_edges_per_node=1)
        # Note: degree-1 leaf nodes (1..15) preserve their single best incident edge when min_edges_per_node=1,
        # while between two multi-edge hubs weak edges drop cleanly:
        hub_edges: list[tuple[int, int, str, float]] = []
        for h_a in range(1, 10):
            for h_b in range(10, 19):
                hub_edges.append((h_a, h_b, "shares_topic", 0.1))
        hub_edges.append((1, 10, "shares_topic", 4.5))
        pruned_hubs = serrano_disparity_backbone_filter(hub_edges, alpha=0.20, min_edges_per_node=1)
        self.assertLess(len(pruned_hubs), len(hub_edges))
        self.assertTrue(any(s == 1 and d == 10 for s, d, _k, _w in pruned_hubs))
        self.assertTrue(any(k == "builds_on_avnei_nezer" for _s, _d, k, _w in filtered))

        # MMR selects <= 10 diverse neighbors instead of 10 redundant clones from the same tag cluster
        cands = [
            (f"clone-{i}", "shares_topic", 0.90 - i * 0.001, frozenset({"chanukah", "shabbat_21b"})) for i in range(15)
        ]
        cands.append(("avnei-nezer-bridge", "builds_on_avnei_nezer", 0.84, frozenset({"avnei_nezer", "lomdus"})))
        cands.append(("maharal-bridge", "extends_maharal", 0.82, frozenset({"maharal", "ner_mitzvah"})))

        selected = select_mmr_diverse_neighbors(cands, max_neighbors=6, lambda_rel=0.68)
        self.assertEqual(len(selected), 6)
        sel_ids = {nid for nid, _k, _r in selected}
        self.assertIn("avnei-nezer-bridge", sel_ids)
        self.assertIn("maharal-bridge", sel_ids)

    def test_topology_and_beit_midrash_graph_emit_typed_predicates_and_pass_schemas(self) -> None:
        import build_beit_midrash_graph as bbmg
        from smlib.corpus_commit import build_graph_topology
        import validate_data as vd

        shards = {
            "chanukah-5671-01": {
                "maamar_id": "chanukah-5671-01",
                "section_id": "chanukah",
                "sequence_in_year": 1,
                "year": {"hebrew": 'תרע"א', "numeric": 5671},
                "title": {"header_he": "חנוכה תרע״א", "dibur_hamatchil_he": "מאי חנוכה"},
                "mavo": {"summary_he": "יסוד", "core_yesod": {"statement_he": "חפצא וגברא"}},
                "segments": [
                    {"seg_index": 1, "source_raw": "חפצא וגברא בנר חנוכה."},
                ],
                "citations": [
                    {
                        "citation_id": "cit-1",
                        "seg_index": 1,
                        "sefaria_ref": "Shabbat 21b:3",
                        "display_ref_he": "שבת כ״א ע״ב",
                        "category": "bavli",
                        "usage_role": "resolved_contradiction",
                        "verification": {"status": "verified_exact"},
                    }
                ],
                "parallels": [
                    {
                        "parallel_id": "par-1",
                        "seg_index": 1,
                        "sefaria_ref": "Ner Mitzvah 1:2",
                        "display_ref_he": "נר מצוה",
                        "relationship_type": "parallel_synthesis",
                        "target_work": {"sefer_he": 'נר מצוה למהר"ל', "intellectual_stream": "maharal"},
                    }
                ],
            },
            "chanukah-5674-01": {
                "maamar_id": "chanukah-5674-01",
                "section_id": "chanukah",
                "sequence_in_year": 1,
                "year": {"hebrew": 'תרע"ד', "numeric": 5674},
                "title": {"header_he": "חנוכה תרע״ד", "dibur_hamatchil_he": "כבתה"},
                "mavo": {"summary_he": "המשך", "core_yesod": {"statement_he": "חפצא וגברא וברירה"}},
                "segments": [
                    {"seg_index": 1, "source_raw": "חפצא וגברא ויש ברירה בנר חנוכה."},
                ],
                "citations": [
                    {
                        "citation_id": "cit-2",
                        "seg_index": 1,
                        "sefaria_ref": "Shabbat 21b:3",
                        "display_ref_he": "שבת כ״א ע״ב",
                        "category": "bavli",
                        "usage_role": "proof_text",
                        "verification": {"status": "verified_exact"},
                    }
                ],
                "parallels": [],
            },
        }

        graph_doc = bbmg.build_graph(shards, db_path=Path("/nonexistent/sefaria.sqlite"), out_path=None)
        self.assertEqual(graph_doc["stats"]["longitudinal_chains_count"], 1)
        self.assertEqual(len(graph_doc["longitudinal_chains"]), 1)

        g_schema = vd.load_json(vd.SCHEMA_DIR / "graph.schema.json")
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(graph_doc, g_schema, g_schema, "graph.json", errs)
        self.assertEqual(errs.errors, [])

        topo = build_graph_topology(shards, graph_doc=graph_doc, generated_at="2026-12-23T00:00:00+00:00")
        topo_json = topo.model_dump(mode="json", exclude_none=True)
        t_schema = vd.load_json(vd.SCHEMA_DIR / "graph-topology.schema.json")
        vd.validate_against_schema(topo_json, t_schema, t_schema, "graph_topology.json", errs)
        self.assertEqual(errs.errors, [])
        edge_kinds_present = {e["kind"] for e in topo_json["edges"]}
        self.assertIn("resolves_tension", edge_kinds_present)
        self.assertIn("extends_maharal", edge_kinds_present)
        self.assertIn("transfers_halachic_operator", edge_kinds_present)
        self.assertIn("evolves_into", edge_kinds_present)


if __name__ == "__main__":
    unittest.main()
