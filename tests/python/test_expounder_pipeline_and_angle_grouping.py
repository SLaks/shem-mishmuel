#!/usr/bin/env python3
"""Tests for 3-stage Expounders Pipeline, Canary gating, online feedback vectors, angle-grouped sources, and Layer 7 graph."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

import jsonschema
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
SCHEMA_DIR = ROOT / "schema"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_beit_midrash_graph as bg
import citation_expounder_pipeline as cep
from smlib import citation_graph as cg
from smlib.blind import GateError
from smlib.corpus_commit import rebuild_sources_index
from smlib.io import atomic_write_json, bump_sqlite_corpus_epoch, open_sqlite


def _make_expounder_mock_db(db_p: Path) -> None:
    with open_sqlite(db_p) as conn:
        conn.execute(
            """
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT NOT NULL DEFAULT '',
                he_ref TEXT NOT NULL DEFAULT '',
                book_he TEXT NOT NULL DEFAULT '',
                author_he TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'tanach',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                word_count INTEGER NOT NULL DEFAULT 10,
                chronology_tier INTEGER NOT NULL DEFAULT 1,
                era_year INTEGER
            )
            """
        )
        conn.execute(
            "CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants, shingles_4gram)"
        )
        conn.execute("CREATE TABLE links (source_ref TEXT, target_ref TEXT)")
        conn.execute(
            "CREATE TABLE citation_embeddings_fast (source_table TEXT, ref_key TEXT, chunk_idx INTEGER, work_key TEXT, vec BLOB)"
        )
        conn.execute(
            "CREATE TABLE passage_embeddings (source_table TEXT, ref_key TEXT, stream TEXT, work_key TEXT, vec BLOB)"
        )
        sample_vec = np.ones(384, dtype=np.float16).tobytes()
        conn.execute(
            "INSERT INTO citation_embeddings_fast VALUES ('segments', 'Genesis 49:10', 0, 'Genesis', ?)",
            (sample_vec,),
        )
        conn.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")

        rows = [
            (
                "Genesis 49:10",
                "https://www.sefaria.org/Genesis.49.10",
                "בראשית מ״ט:י׳",
                "tanach",
                "לא יסור שבט מיהודה ומחקק מבין רגליו עד כי יבא שילה",
                1,
            ),
            (
                "Ramban on Genesis 49:10:1",
                "https://www.sefaria.org/Ramban_on_Genesis.49.10.1",
                "רמב״ן על בראשית מ״ט:י׳:א׳",
                "rishonim",
                "מלוכה היא של יהודה שלא תסור המלוכה מזרעו לעולם אלא תהי' קיימת בכל ישראל",
                3,
            ),
            (
                "Berakhot 2a:1",
                "https://www.sefaria.org/Berakhot.2a.1",
                "ברכות ב׳ ע״א",
                "bavli",
                "מאימתי קורין את שמע בערבין משעה שהכהנים נכנסים לאכול בתרומתן",
                2,
            ),
        ]
        for sref, url, href, cat, he, tier in rows:
            conn.execute(
                """
                INSERT INTO segments
                (sefaria_ref, sefaria_url, he_ref, category, he_text, he_consonants, word_count, chronology_tier)
                VALUES (?, ?, ?, ?, ?, ?, 12, ?)
                """,
                (sref, url, href, cat, he, he, tier),
            )
            conn.execute(
                "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES (?, ?, '')",
                (sref, he),
            )
        conn.execute("INSERT INTO links VALUES ('Genesis 49:10', 'Ramban on Genesis 49:10:1')")
        conn.commit()


class TestExpounderPipelineAndAngleGrouping(unittest.TestCase):
    def test_stage0_s1_s2_canary_feedback_and_angle_exports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            gp = tdir / "citation_graph.sqlite"
            run_dir = tdir / "run"
            run_dir.mkdir(parents=True)
            _make_expounder_mock_db(db_p)

            maamarim_dir = tdir / "maamarim" / "vayigash"
            maamarim_dir.mkdir(parents=True)
            sp = maamarim_dir / "vayigash-5675-01.json"
            doc = {
                "maamar_id": "vayigash-5675-01",
                "section_id": "vayigash",
                "title": {"header_he": "פרשת ויגש תרע״ה"},
                "year": {"hebrew": "תרע״ה", "numeric": 5675},
                "segments": [
                    {
                        "seg_index": 1,
                        "step_he": "ביאור עתיד המלוכה ביהודה",
                        "source_raw": "נאמר לא יסור שבט מיהודה והיינו שלא תסור המלוכה מישראל לעולם.",
                    }
                ],
                "citations": [
                    {
                        "citation_id": "cit-vayigash-5675-01-01",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": 5,
                            "char_end": 23,
                            "exact_text": "לא יסור שבט מיהודה",
                        },
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "usage_role": "opening_catalyst",
                        "display_ref_he": "בראשית מ״ט:י׳",
                        "sefaria_ref": "Genesis 49:10",
                        "sefaria_url": "https://www.sefaria.org/Genesis.49.10",
                        "canonical_excerpt_he": "לא יסור שבט מיהודה ומחקק מבין רגליו עד כי יבא שילה",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_exact"},
                    }
                ],
                "mavo": {"summary_he": "מאמר", "kushyos": []},
                "parallels": [],
            }
            atomic_write_json(sp, doc)

            with open_sqlite(db_p, readonly=True) as sconn, cg.open_citation_graph(gp) as gconn:
                scur = sconn.cursor()
                s0 = cep.run_stage0([sp], sqlite_cur=scur, graph_conn=gconn)
                self.assertGreaterEqual(s0["nodes_upserted"], 1)
                self.assertGreaterEqual(s0["edges_upserted"], 2)
                self.assertGreaterEqual(s0["base_refs_clustered"], 1)

                p1 = cep.prepare_s1([sp], run_dir=run_dir, sqlite_cur=scur, graph_conn=gconn)
                self.assertGreaterEqual(p1["items"], 1)
                self.assertEqual(p1["batches"], 1)

                s1_batch = json.loads((run_dir / "exp_s1_batches" / "es1batch_001.json").read_text(encoding="utf-8"))
                s1_vdir = run_dir / "exp_s1_verdicts"
                s1_vdir.mkdir(parents=True)
                atomic_write_json(
                    s1_vdir / "es1verdict_001.json",
                    [
                        {"bid": it["bid"], "pass_to_s2": True, "reason_short": "עוסק במלכות יהודה"}
                        for it in s1_batch["items"]
                    ],
                )
                m1 = cep.merge_s1(run_dir=run_dir)
                self.assertGreaterEqual(m1["passed"], 1)

                p2 = cep.prepare_s2(run_dir=run_dir, sqlite_cur=scur)
                self.assertGreaterEqual(p2["decoys"], 1)
                s2_batch = json.loads((run_dir / "exp_s2_batches" / "es2batch_001.json").read_text(encoding="utf-8"))
                s2_vdir = run_dir / "exp_s2_verdicts"
                s2_vdir.mkdir(parents=True)

                # Bad canary decoy false-accept must trip Canary Gate
                atomic_write_json(
                    s2_vdir / "es2verdict_001.json",
                    [
                        {
                            "bid": it["bid"],
                            "verdict": "accepted",
                            "relationship_tier": "primary_expounder",
                            "angle_label_he": "קיום המלוכה בישראל",
                            "one_line_note_he": "מפרש שהמלוכה קיימת לעד",
                        }
                        for it in s2_batch["items"]
                    ],
                )
                with self.assertRaises(GateError):
                    cep.merge_s2([sp], run_dir=run_dir, sqlite_cur=scur, graph_conn=gconn)

                # Clean verdicts reject decoy (looked up via internal key; opaque es2-NNNN ID)
                key_doc = json.loads((run_dir / "expounder_internal_key.json").read_text(encoding="utf-8"))["items"]
                clean_verdicts = []
                for it in s2_batch["items"]:
                    bid_s = str(it["bid"])
                    self.assertFalse(bid_s.startswith("es2-decoy-"))
                    is_decoy = bool(key_doc[bid_s]["is_canary"])
                    clean_verdicts.append(
                        {
                            "bid": bid_s,
                            "verdict": "rejected" if is_decoy else "accepted",
                            "relationship_tier": "primary_expounder",
                            "angle_label_he": "" if is_decoy else "קיום המלוכה בישראל",
                            "one_line_note_he": "" if is_decoy else 'הרמב"ן מפרש שהמלוכה קיימת בישראל לעד',
                        }
                    )
                atomic_write_json(s2_vdir / "es2verdict_001.json", clean_verdicts)
                m2 = cep.merge_s2([sp], run_dir=run_dir, sqlite_cur=scur, graph_conn=gconn)
                self.assertEqual(m2["false_accepts"], 0)
                self.assertEqual(m2["shards_updated"], 1)
                self.assertGreaterEqual(m2["expounders_attached"], 1)

                # Positive online prototype feedback recorded on graph edge
                pos_cnt = gconn.execute(
                    "SELECT pos_count FROM citation_graph_edges WHERE base_ref='Genesis 49:10' AND related_ref='Ramban on Genesis 49:10:1'"
                ).fetchone()[0]
                self.assertGreaterEqual(pos_cnt, 1)

                # Register a DB-only extra expounder under the same angle cluster to test Layer 7 DB enrichment
                updated_pre = json.loads(sp.read_text(encoding="utf-8"))
                cur_aid = str(updated_pre["citations"][0]["angle_id"])
                gconn.execute(
                    """
                    INSERT OR IGNORE INTO citation_angle_clusters (base_ref, angle_id, label_he, top_stems_json, sm_count, ext_count)
                    VALUES ('Genesis 49:10', ?, 'קיום המלוכה בישראל', '[]', 1, 1)
                    """,
                    (cur_aid,),
                )
                cg.upsert_graph_node(
                    gconn,
                    ref_key="Sforno on Genesis 49:10:1",
                    node_kind="expounder",
                    source_table="segments",
                    display_ref_he="ספורנו על בראשית מ״ט:י׳",
                    chronology_tier=4,
                )
                cg.upsert_graph_edge(
                    gconn,
                    base_ref="Genesis 49:10",
                    related_ref="Sforno on Genesis 49:10:1",
                    edge_kind="expounds_primary",
                    angle_id=cur_aid,
                    angle_label_he="קיום המלוכה בישראל",
                )
                bump_sqlite_corpus_epoch(gconn)
                gconn.commit()

            updated_doc = json.loads(sp.read_text(encoding="utf-8"))
            cit0 = updated_doc["citations"][0]
            self.assertTrue(cit0.get("angle_id"))
            self.assertEqual(cit0.get("angle_label_he"), "קיום המלוכה בישראל")
            self.assertEqual(cit0["expounding_sources"][0]["sefaria_ref"], "Ramban on Genesis 49:10:1")

            # Verify angle-grouped sources.json validates strictly against schema
            sources_doc = rebuild_sources_index({"vayigash-5675-01": updated_doc})
            src_schema = json.loads((SCHEMA_DIR / "source-index.schema.json").read_text(encoding="utf-8"))
            jsonschema.validate(sources_doc, src_schema)
            app = sources_doc["corpora"][0]["books"][0]["loci"][0]["appearances"][0]
            self.assertEqual(app["angle_label_he"], "קיום המלוכה בישראל")

            # Verify Layer 7 graph validates strictly against graph.schema.json
            graph_doc = bg.build_graph(
                {"vayigash-5675-01": updated_doc},
                db_path=db_p,
                citation_graph_path=gp,
            )
            graph_schema = json.loads((SCHEMA_DIR / "graph.schema.json").read_text(encoding="utf-8"))
            jsonschema.validate(graph_doc, graph_schema)
            self.assertGreaterEqual(graph_doc["stats"]["citation_expounder_graph_count"], 1)
            l7 = graph_doc["citation_expounder_graph"][0]
            self.assertEqual(l7["base_ref"], "Genesis 49:10")
            # Also verify DB-only Sforno angle enrichment merged into Layer 7
            cur_aid = str(cit0["angle_id"])
            matching_angle = next((a for a in l7["angles"] if a["angle_id"] == cur_aid), l7["angles"][0])
            ext_refs_l7 = {e["sefaria_ref"] for e in matching_angle["external_expounders"]}
            self.assertIn("Sforno on Genesis 49:10:1", ext_refs_l7)


if __name__ == "__main__":
    unittest.main()
