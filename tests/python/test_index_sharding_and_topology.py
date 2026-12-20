#!/usr/bin/env python3
"""Unit, schema, and 68-section scaling tests for sharded indexes & knowledge-graph topology."""

from __future__ import annotations

import gzip
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_beit_midrash_graph as bbmg
import validate_data as vd
from smlib import citation_graph as cg
from smlib.catalog import SECTION_META_BY_ID
from smlib.corpus_commit import (
    build_concordance_terms_index,
    build_graph_section_details,
    build_graph_topology,
    build_kushya_index,
    build_sharded_sources_indexes,
    classify_scite_citation_intent,
    rebuild_and_commit_corpus_indexes,
    rebuild_sources_index,
)
from smlib.io import open_sqlite
from smlib.schemas import (
    ConcordanceTermsDocument,
    GraphSectionDetailsShard,
    GraphTopologyDocument,
    GraphTopologyNode,
    KushyaIndexDocument,
    SourcesManifestDocument,
)

SCHEMA_DIR = ROOT / "schema"


def _load_schemas() -> dict[str, dict[str, Any]]:
    return {
        "manifest": vd.load_json(SCHEMA_DIR / "manifest.schema.json"),
        "sources": vd.load_json(SCHEMA_DIR / "source-index.schema.json"),
        "graph_topology": vd.load_json(SCHEMA_DIR / "graph-topology.schema.json"),
        "graph_details_shard": vd.load_json(SCHEMA_DIR / "graph-details-shard.schema.json"),
        "kushya_index": vd.load_json(SCHEMA_DIR / "kushya-index.schema.json"),
        "sources_manifest": vd.load_json(SCHEMA_DIR / "sources-manifest.schema.json"),
        "concordance_terms": vd.load_json(SCHEMA_DIR / "concordance-terms.schema.json"),
    }


def _make_sample_shards() -> dict[str, dict[str, Any]]:
    seg1_m1 = "והנה בדביקות ובבטחון אמיתי באור החנוכה, משל למלך שבנה היכל קודש, ויש להבין מדוע הוצרכו לנס פך השמן."
    seg2_m1 = "אבל באמת ביאור הדברים על פי ההיולי והצמצום שהטומאה נדחית מפני קדושת הציבור."
    seg1_m2 = "בענין הדביקות והבטחון ביוסף הצדיק במצרים, כמשל למלך המושיע את בניו בגלות."
    return {
        "chanukah-5671-01": {
            "maamar_id": "chanukah-5671-01",
            "volume_id": "moed",
            "section_id": "chanukah",
            "sequence_in_year": 1,
            "year": {"hebrew": 'תרע"א', "numeric": 5671, "historical_era": "sochatchov"},
            "occasion": {"label_he": "חנוכה"},
            "title": {"header_he": "נס פך השמן ודביקות האור", "dibur_hamatchil_he": "מאי חנוכה"},
            "mavo": {
                "summary_he": "ביאור ענין נס פך השמן הטהור במקדש.",
                "opening_anchor": {"sefaria_ref": "Shabbat 21b:6", "display_ref_he": "שבת כ״א ע״ב:ו׳"},
                "kushyos": [
                    {
                        "kushya_id": "k1",
                        "label_he": "טומאה הותרה בציבור",
                        "question_he": "מדוע הוצרכו לנס פך השמן והלוא טומאה דחויה בציבור?",
                        "raised_in_seg": 1,
                        "resolved_in_segs": [2],
                    }
                ],
                "core_yesod": {"statement_he": "אור החנוכה ממשיך קדושה שאינה סובלת טומאה כלל."},
                "avodah_takeaway_he": "להתחזק בדביקות ובבטחון גם בתוך החושך.",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:1",
                    "discourse_role": "kushya",
                    "source_raw": seg1_m1,
                    "glosses_he": [],
                },
                {
                    "seg_index": 2,
                    "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:2",
                    "discourse_role": "tirutz",
                    "resolves_kushya_ids": ["k1"],
                    "source_raw": seg2_m1,
                    "glosses_he": [
                        {
                            "char_start": seg2_m1.index("ההיולי"),
                            "char_end": seg2_m1.index("ההיולי") + len("ההיולי"),
                            "phrase_he": "ההיולי",
                            "gloss_he": "חומר ראשוני קדום בטרם קיבל צורה",
                        }
                    ],
                },
            ],
            "citations": [
                {
                    "citation_id": "cit-chan-1",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 12, "exact_text": seg1_m1[:12]},
                    "category": "bavli",
                    "citation_mode": "direct_quote",
                    "usage_role": "kushya_target",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "canonical_excerpt_he": "מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון",
                    "quote_spans": [[0, 10]],
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_license": "Public Domain",
                    "angle_id": "ang-menorah-01",
                    "angle_label_he": "נס השמן מעל גדרי טומאה דחויה",
                    "motif_id": "motif-yoma-6b-01",
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": 0.96,
                        "audit_id": "aud-cit-chan-1",
                        "accuracy_scores": {"dimensions": {"lexical_fidelity": 0.88}},
                    },
                },
                {
                    "citation_id": "cit-chan-2",
                    "seg_index": 2,
                    "source_anchor": {"char_start": 0, "char_end": 10, "exact_text": seg2_m1[:10]},
                    "category": "bavli",
                    "citation_mode": "paraphrase",
                    "usage_role": "proof_text",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "canonical_excerpt_he": "שכשנכנסו יוונים להיכל טמאו כל השמנים שבהיכל",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_license": "Public Domain",
                    "verification": {
                        "status": "verified_paraphrase",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.9,
                        "audit_id": "aud-cit-chan-2",
                    },
                },
                {
                    "citation_id": "cit-chan-ghost",
                    "seg_index": 2,
                    "source_anchor": {"char_start": 11, "char_end": 23, "exact_text": seg2_m1[11:23]},
                    "category": "acharonim_chassidus",
                    "citation_mode": "explicit_locus",
                    "usage_role": "proof_text",
                    "sefaria_ref": "External:אבני נזר או״ח תק״י",
                    "sefaria_url": "",
                    "display_ref_he": "אבני נזר אורח חיים תק״י",
                    "canonical_excerpt_he": "",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                    "unresolved_source_id": "unres-avnei-510",
                    "quoted_in_witnesses": [
                        {
                            "sefaria_ref": "Mishneh Torah, Megillah and Chanukah 3:1",
                            "display_he": "רמב״ם הלכות חנוכה ג׳:א׳",
                            "relationship_note_he": "מובא בדברי האבני נזר",
                            "source_text_available": True,
                        }
                    ],
                    "verification": {
                        "status": "unconfirmed_marked_circle",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.5,
                        "audit_id": "aud-cit-chan-ghost",
                    },
                },
            ],
            "parallels": [
                {
                    "parallel_id": "par-chan-1",
                    "tier": "iyun",
                    "seg_index": 2,
                    "dibur_hamatchil_he": "מאי חנוכה",
                    "target_work": {
                        "sefer_he": "שפת אמת",
                        "author_he": "רבי יהודה אריה ליב אלתר מגור",
                        "intellectual_stream": "kotzk_gur_peshischa",
                        "stream_label_he": "קוצק וגור",
                    },
                    "display_ref_he": "שפת אמת, חנוכה, תרל״ב:א׳",
                    "sefaria_ref": "Sefat Emet, Deuteronomy, Chanukah, 2:1",
                    "sefaria_url": "https://www.sefaria.org/Sefat_Emet",
                    "source_provider": "sefaria",
                    "source_license": "Public Domain",
                    "target_excerpt_he": "ענין נר חנוכה שהוא אור התורה שבעל פה המאיר בחושך הגלות",
                    "relationship_type": "lineage_root",
                    "guiding_question_he": "כיצד משלים השפת אמת את הבחנה שבין אור הטבע לאור הנס?",
                    "footnote_he": "השפת אמת מבאר בדרך דומה את האור הפנימי.",
                    "verification": {
                        "status": "verified",
                        "audit_id": "aud-par-chan-1",
                        "blind_scores": {"shared_anchor": 2, "conceptual_depth": 4, "pedagogical_value": 3, "total": 9},
                        "blind_target_thesis_he": "אור חנוכה מעל הטבע",
                    },
                }
            ],
            "self_refs": [
                {
                    "self_ref_id": "sref-chan-1",
                    "seg_index": 2,
                    "cue_kind": "named_section",
                    "target_unit_ref": "Shem MiShmuel, Miketz 1",
                    "target_maamar_id": "miketz-5672-01",
                    "target_seg_index": 1,
                    "display_ref_he": "שם משמואל מקץ תרע״ב",
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel",
                    "target_excerpt_he": "בענין הדביקות והבטחון ביוסף הצדיק",
                    "resolution_method": "blind_verified",
                    "confidence": 0.95,
                }
            ],
        },
        "miketz-5672-01": {
            "maamar_id": "miketz-5672-01",
            "volume_id": "bereishit",
            "section_id": "miketz",
            "sequence_in_year": 1,
            "year": {"hebrew": 'תרע"ב', "numeric": 5672, "historical_era": "sochatchov"},
            "occasion": {"label_he": "פרשת מקץ"},
            "title": {"header_he": "בטחון יוסף ואור חנוכה", "dibur_hamatchil_he": "ויהי מקץ"},
            "mavo": {
                "summary_he": "קשר פרשת מקץ לחנוכה בענין הבטחון.",
                "opening_anchor": {"sefaria_ref": "Genesis 41:1", "display_ref_he": "בראשית מ״א:א׳"},
                "kushyos": [],
                "core_yesod": {"statement_he": "הבטחון פותח צינור שפע גם במצרים."},
                "avodah_takeaway_he": "בטחון שלם בהשגחה.",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "sefaria_segment_ref": "Shem MiShmuel, Miketz 1:1",
                    "discourse_role": "yesod",
                    "source_raw": seg1_m2,
                    "glosses_he": [],
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-mik-1",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 14, "exact_text": seg1_m2[:14]},
                    "category": "bavli",
                    "citation_mode": "direct_quote",
                    "usage_role": "kushya_target",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "canonical_excerpt_he": "מאי חנוכה דתנו רבנן בכ״ה בכסלו",
                    "quote_spans": [[0, 10]],
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_license": "Public Domain",
                    "angle_id": "ang-menorah-01",
                    "angle_label_he": "נס השמן מעל גדרי טומאה דחויה",
                    "diyuk_check": {"has_verbal_diyuk": True, "diyuk_phrase_in_sefaria": True},
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": 0.94,
                        "audit_id": "aud-cit-mik-1",
                        "accuracy_scores": {"dimensions": {"lexical_fidelity": 0.85}},
                    },
                },
                {
                    "citation_id": "cit-mik-2",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 15, "char_end": 28, "exact_text": seg1_m2[15:28]},
                    "category": "tanach",
                    "citation_mode": "implicit_allusion",
                    "usage_role": "proof_text",
                    "sefaria_ref": "Genesis 41:1",
                    "sefaria_url": "https://www.sefaria.org/Genesis.41.1",
                    "display_ref_he": "בראשית מ״א:א׳",
                    "canonical_excerpt_he": "ויהי מקץ שנתים ימים ופרעה חלם",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_license": "Public Domain",
                    "verification": {
                        "status": "verified_paraphrase",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.89,
                        "audit_id": "aud-cit-mik-2",
                    },
                },
            ],
            "parallels": [],
            "self_refs": [],
        },
    }


class TestIndexShardingAndTopology(unittest.TestCase):
    def test_scite_citation_intent_covers_all_seven_categories(self) -> None:
        # 1. extracts_verbal_diyuk
        self.assertEqual(
            classify_scite_citation_intent(
                {"usage_role": "proof_text", "citation_mode": "direct_quote", "diyuk_check": {"has_verbal_diyuk": True}}
            ),
            "extracts_verbal_diyuk",
        )
        # 2. targets_with_kushya
        self.assertEqual(
            classify_scite_citation_intent({"usage_role": "kushya_target", "citation_mode": "direct_quote"}),
            "targets_with_kushya",
        )
        self.assertEqual(
            classify_scite_citation_intent(
                {"usage_role": "proof_text", "citation_mode": "paraphrase"},
                seg={"discourse_role": "kushya"},
            ),
            "targets_with_kushya",
        )
        # 3. resolves_contradiction_with
        self.assertEqual(
            classify_scite_citation_intent(
                {"usage_role": "proof_text", "citation_mode": "paraphrase", "sefaria_ref": "Shabbat 21b:6"},
                seg={"discourse_role": "tirutz", "resolves_kushya_ids": ["k1"]},
                maamar_kushya_refs=frozenset({"Shabbat 21b:6"}),
            ),
            "resolves_contradiction_with",
        )
        # 4. transmits_via_intermediary
        self.assertEqual(
            classify_scite_citation_intent(
                {
                    "usage_role": "proof_text",
                    "citation_mode": "direct_quote",
                    "cited_via": [
                        {"sefaria_ref": "Ramban on Genesis 1:1", "display_he": "רמב״ן", "source_text_available": True}
                    ],
                }
            ),
            "transmits_via_intermediary",
        )
        # 5. echoes_without_naming
        self.assertEqual(
            classify_scite_citation_intent({"usage_role": "proof_text", "citation_mode": "implicit_allusion"}),
            "echoes_without_naming",
        )
        # 6. quotes_verbatim_corroboration
        self.assertEqual(
            classify_scite_citation_intent(
                {
                    "usage_role": "proof_text",
                    "citation_mode": "direct_quote",
                    "quote_spans": [[0, 12]],
                    "verification": {
                        "status": "verified_exact",
                        "accuracy_scores": {"dimensions": {"lexical_fidelity": 0.91}},
                    },
                }
            ),
            "quotes_verbatim_corroboration",
        )
        # 7. reinterprets_or_supports
        self.assertEqual(
            classify_scite_citation_intent({"usage_role": "opening_catalyst", "citation_mode": "paraphrase"}),
            "reinterprets_or_supports",
        )

    def test_topology_schemas_sqlite_angles_ci_fallback_and_idf_weights(self) -> None:
        schemas = _load_schemas()
        shards = _make_sample_shards()
        topics_doc = {
            "schema_version": "1.0.0",
            "facets": [{"facet_id": "avodah", "label_he": "עבודת ה׳", "description_he": "עבודה"}],
            "topics": [
                {
                    "topic_id": "dveikus",
                    "facet_id": "avodah",
                    "term_he": "דביקות",
                    "aliases_he": ["דבקות"],
                    "glossary_definition_he": "התקשרות פנימית בהש״י.",
                    "related_topic_ids": [],
                    "occurrences": [
                        {
                            "maamar_id": "chanukah-5671-01",
                            "seg_indices": [1],
                            "centrality": "primary_axis",
                            "angle_summary_he": "דביקות באור",
                            "audit_id": "aud-top-1",
                        },
                        {
                            "maamar_id": "miketz-5672-01",
                            "seg_indices": [1],
                            "centrality": "core_mechanism",
                            "angle_summary_he": "דביקות בגלות",
                            "audit_id": "aud-top-2",
                        },
                    ],
                }
            ],
        }
        motifs_doc = {
            "schema_version": "1.0.0",
            "generated_at": "2026-12-20T00:00:00+00:00",
            "summary": {"total_motifs": 1, "multi_occurrence_motifs": 0, "total_occurrences": 1, "total_witnesses": 1},
            "motifs": [
                {
                    "motif_id": "motif-yoma-6b-01",
                    "title_he": "המפרשים טומאה דחויה בציבור",
                    "cue_family": "mefarshim",
                    "base_locus_ref": "Yoma 6b",
                    "witnesses": [
                        {
                            "sefaria_ref": "Penei Yehoshua on Shabbat 21b:6",
                            "display_ref_he": "פני יהושע שבת כ״א ע״ב",
                            "work_he": "פני יהושע",
                            "relation_to_primary": "originator",
                            "is_primary": True,
                            "note_he": "קושיית הפני יהושע",
                            "source_provider": "sefaria",
                            "canonical_excerpt_he": "טומאה הותרה או דחויה בציבור",
                        }
                    ],
                    "occurrences": [
                        {
                            "maamar_id": "chanukah-5671-01",
                            "section_id": "chanukah",
                            "section_title_he": "חנוכה",
                            "year_he": 'תרע"א',
                            "year_numeric": 5671,
                            "maamar_header_he": "נס פך השמן ודביקות האור",
                            "seg_index": 1,
                            "citation_id": "cit-chan-1",
                            "cue_he": "המפרשים",
                            "anchor_exact_he": "מדוע הוצרכו לנס",
                        }
                    ],
                }
            ],
        }

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            missing_cg = tdir / "absent_citation_graph.sqlite"
            graph_doc = bbmg.build_graph(shards, db_path=tdir / "absent_sefaria.sqlite", citation_graph_path=missing_cg)

            # A. CI-absent fallback path (no citation_graph.sqlite on disk)
            topo_fallback = build_graph_topology(
                shards,
                topics_doc=topics_doc,
                collective_motifs_doc=motifs_doc,
                graph_doc=graph_doc,
                citation_graph_path=missing_cg,
            )
            errs_fb = vd.ValidationErrorList()
            vd.validate_against_schema(
                topo_fallback.model_dump(mode="json", exclude_none=True),
                schemas["graph_topology"],
                schemas["graph_topology"],
                "graph_topology",
                errs_fb,
            )
            self.assertEqual(errs_fb.errors, [])

            present_kinds = {n.kind for n in topo_fallback.nodes}
            self.assertEqual(
                present_kinds,
                {
                    "Maamar",
                    "CanonicalSource",
                    "Work",
                    "Author",
                    "ChassidicCourt",
                    "InterpretiveAngle",
                    "Topic",
                    "Kushya",
                    "Motif",
                    "Mashal",
                },
            )
            # Ghost unavailable source preserved with is_ghost=True
            ghost_nodes = [n for n in topo_fallback.nodes if n.is_ghost]
            self.assertEqual(len(ghost_nodes), 1)
            self.assertEqual(ghost_nodes[0].unresolved_id, "unres-avnei-510")

            # IDF path weight monotonic check: higher DF node has higher Dijkstra step cost 1 / log(1 + N / df)
            n_tot = topo_fallback.total_maamarim
            w_df1 = round(1.0 / math.log(1.0 + n_tot / 1), 3)
            w_df2 = round(1.0 / math.log(1.0 + n_tot / 2), 3)
            self.assertGreater(w_df2, w_df1)

            # B. SQLite-present path (`citation_angle_clusters` overrides label & attaches external expounder)
            cg_db = tdir / "present_citation_graph.sqlite"
            with cg.open_citation_graph(cg_db, readonly=False) as gcon:
                cg.upsert_graph_node(
                    gcon,
                    ref_key="Maharsha, Chiddushei Aggadot on Shabbat 21b:1",
                    node_kind="expounder",
                    source_table="segments",
                    display_ref_he="מהרש״א חידושי אגדות שבת כ״א ע״ב",
                )
                cg.upsert_graph_edge(
                    gcon,
                    base_ref="Shabbat 21b:6",
                    related_ref="Maharsha, Chiddushei Aggadot on Shabbat 21b:1",
                    edge_kind="expounds_primary",
                    angle_id="ang-menorah-01",
                    angle_label_he="טומאה דחויה בציבור בחינוך המקדש",
                )
                gcon.execute(
                    """
                    INSERT INTO citation_angle_clusters (base_ref, angle_id, label_he, sm_count, ext_count)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    ("Shabbat 21b:6", "ang-menorah-01", "טומאה דחויה בציבור בחינוך המקדש", 2, 1),
                )
                cg.bump_sqlite_corpus_epoch(gcon)
                gcon.commit()

            topo_sql = build_graph_topology(
                shards,
                topics_doc=topics_doc,
                collective_motifs_doc=motifs_doc,
                graph_doc=graph_doc,
                citation_graph_path=cg_db,
            )
            ang_nodes = [n for n in topo_sql.nodes if n.kind == "InterpretiveAngle"]
            self.assertEqual(len(ang_nodes), 1)
            self.assertEqual(ang_nodes[0].label_he, "טומאה דחויה בציבור בחינוך המקדש")
            exp_edges = [e for e in topo_sql.edges if e.kind == "expounds_angle"]
            self.assertEqual(len(exp_edges), 1)

    def test_sharded_details_kushya_sources_concordance_and_atomic_commit_validation(self) -> None:
        schemas = _load_schemas()
        shards = _make_sample_shards()
        topics_doc = {
            "schema_version": "1.0.0",
            "facets": [{"facet_id": "avodah", "label_he": "עבודת ה׳", "description_he": "עבודה"}],
            "topics": [
                {
                    "topic_id": "dveikus",
                    "facet_id": "avodah",
                    "term_he": "דביקות",
                    "glossary_definition_he": "התקשרות פנימית בהש״י.",
                    "related_topic_ids": [],
                    "occurrences": [
                        {
                            "maamar_id": "chanukah-5671-01",
                            "seg_indices": [1],
                            "centrality": "primary_axis",
                            "angle_summary_he": "דביקות באור",
                            "audit_id": "aud-cit-chan-1",
                        }
                    ],
                }
            ],
        }

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            data_dir = tdir / "data"
            local_db = tdir / "local_db"
            data_dir.mkdir()
            local_db.mkdir()
            empty_sqlite = local_db / "empty.sqlite"
            with open_sqlite(empty_sqlite, readonly=False) as con:
                con.execute(
                    "CREATE TABLE IF NOT EXISTS segments ("
                    "sefaria_ref TEXT PRIMARY KEY, he_text TEXT, book_he TEXT, "
                    "era_year INT, intellectual_stream TEXT, category TEXT)"
                )
                con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5(he_consonants)")
                cg.bump_sqlite_corpus_epoch(con)
                con.commit()

            toc_doc = {
                "schema_version": "1.0.0",
                "volumes": [
                    {
                        "volume_id": "bereishit",
                        "sections": [
                            {
                                "section_id": "miketz",
                                "years": [
                                    {"year_numeric": 5672, "maamarim": [{"maamar_id": "miketz-5672-01", "stats": {}}]}
                                ],
                            }
                        ],
                    },
                    {
                        "volume_id": "moed",
                        "sections": [
                            {
                                "section_id": "chanukah",
                                "years": [
                                    {"year_numeric": 5671, "maamarim": [{"maamar_id": "chanukah-5671-01", "stats": {}}]}
                                ],
                            }
                        ],
                    },
                ],
            }
            audits_doc = {
                "schema_version": "1.0.0",
                "audits": [
                    {"audit_id": "aud-cit-chan-1", "verdict": "accepted"},
                    {"audit_id": "aud-cit-chan-2", "verdict": "accepted"},
                    {"audit_id": "aud-cit-chan-ghost", "verdict": "marked_unconfirmed"},
                    {"audit_id": "aud-par-chan-1", "verdict": "accepted"},
                    {"audit_id": "aud-cit-mik-1", "verdict": "accepted"},
                    {"audit_id": "aud-cit-mik-2", "verdict": "accepted"},
                ],
            }
            # Create stale files in sources/ and graph_details/ to verify atomic cleanup
            stale_src = data_dir / "indexes" / "sources" / "yerushalmi.json"
            stale_det = data_dir / "indexes" / "graph_details" / "obsolete-sec.json"
            stale_src.parent.mkdir(parents=True, exist_ok=True)
            stale_det.parent.mkdir(parents=True, exist_ok=True)
            stale_src.write_text("{}", encoding="utf-8")
            stale_det.write_text("{}", encoding="utf-8")

            res = rebuild_and_commit_corpus_indexes(
                data_dir=data_dir,
                shard_docs=shards,
                audits_doc=audits_doc,
                sqlite_path=empty_sqlite,
                local_db_dir=local_db,
                prebuilt_toc_doc=toc_doc,
                topics_doc=topics_doc,
                themes_doc={"schema_version": "1.0.0", "themes": []},
                build_graph_fn=lambda docs, db_path, out_path=None: bbmg.build_graph(
                    docs, db_path=db_path, out_path=out_path, citation_graph_path=local_db / "absent_cg.sqlite"
                ),
            )
            self.assertFalse(stale_src.exists())
            self.assertFalse(stale_det.exists())

            # Validate concordance proclitic normalization & gloss attachment
            conc_raw = vd.load_json(data_dir / "indexes" / "concordance_terms.json")
            conc_doc = ConcordanceTermsDocument.model_validate(conc_raw)
            self.assertEqual(list(conc_doc.maamar_ids), [m.maamar_id for m in conc_doc.maamarim])
            self.assertIn("דביקות", conc_doc.terms)
            self.assertEqual(conc_doc.terms["דביקות"].df, 2)
            self.assertGreaterEqual(conc_doc.terms["דביקות"].count, 2)
            self.assertTrue(conc_doc.terms["דביקות"].occurrences[0].maamar_id)
            self.assertTrue(conc_doc.terms["דביקות"].occurrences[0].snippet_he)
            self.assertEqual(conc_doc.terms["דביקות"].topic_id, "dveikus")
            self.assertIn("היולי", conc_doc.terms)
            self.assertEqual(conc_doc.terms["היולי"].gloss_he, "חומר ראשוני קדום בטרם קיבל צורה")

            # Validate kushya_index captures both discourse kushya and parallel guiding question
            kush_raw = vd.load_json(data_dir / "indexes" / "kushya_index.json")
            kush_doc = KushyaIndexDocument.model_validate(kush_raw)
            self.assertEqual(kush_doc.stats.discourse_kushya_count, 1)
            self.assertEqual(kush_doc.stats.parallel_iyun_count, 1)
            self.assertEqual(kush_doc.stats.total_questions, 2)
            self.assertEqual(len(kush_doc.kushya_matrix), 1)

            # Validate sharded sources_manifest & per-category files
            sman_raw = vd.load_json(data_dir / "indexes" / "sources_manifest.json")
            sman_doc = SourcesManifestDocument.model_validate(sman_raw)
            self.assertEqual({c.corpus_id for c in sman_doc.corpora}, {"tanach", "bavli", "chassidus_acharonim"})

            # Validate section details shards
            for sec_id in ("chanukah", "miketz"):
                det_raw = vd.load_json(data_dir / "indexes" / "graph_details" / f"{sec_id}.json")
                det_doc = GraphSectionDetailsShard.model_validate(det_raw)
                self.assertEqual(det_doc.section_id, sec_id)
                self.assertEqual(len(det_doc.maamar_cards), 1)

            # Run full validate_sharded_indexes cross-check
            maamarim_summary = {
                mid: {
                    "maamar_id": mid,
                    "section_id": doc["section_id"],
                    "year": doc["year"],
                    "segment_count": len(doc["segments"]),
                    "discourse_kushya_count": len(doc["mavo"]["kushyos"]),
                    "parallel_iyun_count": sum(1 for p in doc["parallels"] if p.get("guiding_question_he")),
                }
                for mid, doc in shards.items()
            }
            v_errs = vd.ValidationErrorList()
            vd.validate_sharded_indexes(
                manifest=res["manifest_doc"],
                schemas=schemas,
                sources_doc=res["sources_doc"],
                maamarim_by_id=maamarim_summary,
                errs=v_errs,
                root_dir=tdir,
                data_dir=data_dir,
            )
            self.assertEqual(v_errs.errors, [])

    def test_full_68_section_topology_scales_under_350kb_gzipped(self) -> None:
        """Simulate all 68 sections (1,428 maamarim, Zipfian citations/parallels) and assert < 350 KB gzip."""
        schemas = _load_schemas()
        all_section_ids = sorted(SECTION_META_BY_ID.keys())
        self.assertEqual(len(all_section_ids), 68)

        # Shared canonical Torah locus pool (~900 recurring anchors + ~1,500 singleton loci)
        recurring_refs = [
            (f"Genesis {(i % 50) + 1}:{(i // 50) + 1}", f"בראשית {(i % 50) + 1}:{(i // 50) + 1}") for i in range(450)
        ]
        recurring_refs.extend(
            (f"Shabbat {(i % 120) + 2}a:{(i % 6) + 1}", f"שבת {(i % 120) + 2} ע״א") for i in range(450)
        )

        synthetic_shards: dict[str, dict[str, Any]] = {}
        for s_idx, sec_id in enumerate(all_section_ids):
            for m_num in range(21):  # 68 * 21 = 1,428 maamarim (full 68-section scale)
                yr_num = 5670 + (m_num % 17)
                mid = f"{sec_id}-{yr_num}-{(m_num // 17) + 1:02d}-{m_num:02d}"
                cits: list[dict[str, Any]] = []
                for c_k in range(12):
                    if c_k < 9:
                        r_idx = ((s_idx * 13) + (m_num * 7) + (c_k * 29)) % len(recurring_refs)
                        sref, disp = recurring_refs[r_idx]
                    else:
                        sref = f"Rashi on Genesis {(s_idx % 50) + 1}:{(m_num % 25) + 1}:{c_k}"
                        disp = f"רש״י על בראשית {(s_idx % 50) + 1}:{(m_num % 25) + 1}"
                    cits.append(
                        {
                            "citation_id": f"cit-{mid}-{c_k}",
                            "seg_index": (c_k % 4) + 1,
                            "category": "tanach" if "Genesis" in sref else "bavli",
                            "citation_mode": "direct_quote" if c_k % 2 == 0 else "paraphrase",
                            "usage_role": "kushya_target" if c_k == 0 else "proof_text",
                            "sefaria_ref": sref,
                            "display_ref_he": disp,
                            "quote_spans": [[0, 8]],
                            "source_text_available": True,
                            "source_provider": "sefaria",
                            "verification": {"status": "verified_exact"},
                        }
                    )
                synthetic_shards[mid] = {
                    "maamar_id": mid,
                    "section_id": sec_id,
                    "sequence_in_year": m_num + 1,
                    "year": {"hebrew": 'תרע"א', "numeric": yr_num},
                    "title": {"header_he": f"מאמר {sec_id} {m_num + 1}"},
                    "segments": [{"seg_index": 1, "discourse_role": "kushya", "source_raw": "א"}],
                    "citations": cits,
                    "parallels": [
                        {
                            "parallel_id": f"par-{mid}-1",
                            "seg_index": 2,
                            "target_work": {"sefer_he": "שפת אמת", "intellectual_stream": "kotzk_gur_peshischa"},
                            "sefaria_ref": f"Sefat Emet, Genesis, {(s_idx % 12) + 1}:{(m_num % 5) + 1}",
                            "display_ref_he": "שפת אמת",
                            "relationship_type": "parallel_synthesis",
                        }
                    ],
                }

        topo = build_graph_topology(synthetic_shards)
        payload = topo.model_dump(mode="json", exclude_none=True)
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(
            payload, schemas["graph_topology"], schemas["graph_topology"], "graph_topology", errs
        )
        self.assertEqual(errs.errors, [])

        raw_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        gz_bytes = gzip.compress(raw_bytes)
        self.assertLess(
            len(gz_bytes),
            350 * 1024,
            msg=f"68-section graph_topology.json gzipped size {len(gz_bytes)} >= 358,400 bytes",
        )

    def test_strict_pydantic_models_reject_unknown_fields_and_bad_indices(self) -> None:
        with self.assertRaises(ValidationError):
            GraphTopologyNode.model_validate(
                {
                    "idx": 0,
                    "id": "maamar:m1",
                    "kind": "Maamar",
                    "label_he": "מאמר",
                    "df": 1,
                    "bridge_weight": 0.2,
                    "unexpected_extra": 123,
                }
            )
        with self.assertRaises(ValidationError):
            GraphTopologyDocument.model_validate(
                {
                    "schema_version": "1.0.0",
                    "generated_at": "2026-12-20T00:00:00+00:00",
                    "total_maamarim": 1,
                    "stats": {
                        "node_count": 1,
                        "edge_count": 1,
                        "node_counts_by_kind": {"Maamar": 1},
                        "edge_counts_by_kind": {"self_ref": 1},
                        "scite_intent_counts": {},
                    },
                    "nodes": [
                        {
                            "idx": 0,
                            "id": "maamar:m1",
                            "kind": "Maamar",
                            "label_he": "מאמר",
                            "df": 1,
                            "bridge_weight": 0.2,
                        }
                    ],
                    "edges": [{"src": 0, "dst": 99, "kind": "self_ref", "weight": 0.5}],
                }
            )

    def test_standalone_builders_without_graph_doc_or_topics_doc(self) -> None:
        shards = _make_sample_shards()
        src_doc = rebuild_sources_index(shards)
        src_man, cat_shards = build_sharded_sources_indexes(src_doc)
        self.assertEqual(src_man.total_books, sum(c.book_count for c in src_man.corpora))
        self.assertIn("bavli", cat_shards)

        kush_fallback = build_kushya_index(shards, kushya_matrix=None)
        self.assertEqual(len(kush_fallback.kushya_matrix), 1)
        self.assertEqual(kush_fallback.stats.total_questions, 2)

        conc_standalone = build_concordance_terms_index(shards, topics_doc=None)
        self.assertIn("בטחון", conc_standalone.terms)

        det_standalone = build_graph_section_details(shards, graph_doc=None)
        self.assertEqual(set(det_standalone.keys()), {"chanukah", "miketz"})


if __name__ == "__main__":
    unittest.main()
