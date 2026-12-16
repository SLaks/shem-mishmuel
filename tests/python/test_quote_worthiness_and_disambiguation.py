#!/usr/bin/env python3
"""Tests for adaptive quote-worthiness, ambiguous-work disambiguation, and quarantined quote memory."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib import citation_graph as cg
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.corpus_quote_memory import build_corpus_quote_memory
from smlib.io import open_sqlite
from smlib.quote_worthiness import compute_prose_log_odds, evaluate_citation_worthiness
from smlib.works_registry import get_works_registry


def _make_mock_corpus_db(db_p: Path) -> None:
    with open_sqlite(db_p) as conn:
        conn.execute(
            """
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT NOT NULL DEFAULT '',
                book_he TEXT NOT NULL DEFAULT '',
                author_he TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'tanach',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                chronology_tier INTEGER NOT NULL DEFAULT 1,
                era_year INTEGER
            )
            """
        )
        conn.execute(
            "CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants, shingles_4gram)"
        )
        conn.execute(
            "CREATE VIRTUAL TABLE shem_mishmuel_corpus_fts USING fts5(unit_ref UNINDEXED, he_consonants, shingles_4gram)"
        )
        conn.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")
        # Add 20 Shem MiShmuel hits for prose glue 'ולפי האמור יובן' with 0 canonical hits
        for i in range(20):
            conn.execute(
                "INSERT INTO shem_mishmuel_corpus_fts (unit_ref, he_consonants, shingles_4gram) VALUES (?, ?, '')",
                (f"sm:{i}", "ולפי האמור יובן הענין"),
            )
        # Add canonical Tier 2 Bavli hit for concept 'זכה דוד ונטלו'
        conn.execute(
            "INSERT INTO segments (sefaria_ref, book_he, author_he, category, he_text, he_consonants, chronology_tier) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("Yoma 72b:5", "יומא", 'חז"ל', "bavli", "זכה דוד ונטלו", "זכה דוד ונטלו", 2),
        )
        conn.execute(
            "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES (?, ?, '')",
            ("Yoma 72b:5", "זכה דוד ונטלו"),
        )
        conn.commit()


class TestQuoteWorthinessAndDisambiguation(unittest.TestCase):
    def test_prose_log_odds_and_concept_vs_glue(self) -> None:
        reg = get_works_registry()
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            _make_mock_corpus_db(db_p)
            store = AdaptiveLearningStore.load(tdir / "learning.json")

            with open_sqlite(db_p, readonly=True) as conn:
                cur = conn.cursor()
                lo_glue, sm_df, can_df = compute_prose_log_odds("ולפי האמור יובן", sqlite_cur=cur)
                self.assertGreater(lo_glue, 1.5)
                self.assertGreaterEqual(sm_df, 15)
                self.assertEqual(can_df, 0)

                # Glue should be rejected
                dec_glue = evaluate_citation_worthiness(
                    {
                        "citation_id": "cit-1",
                        "source_anchor": {"char_start": 0, "char_end": 16, "exact_text": "ולפי האמור יובן"},
                        "sefaria_ref": "Rosh David, Tetzaveh 31",
                        "category": "acharonim_chassidus",
                        "citation_mode": "direct_quote",
                    },
                    "ולפי האמור יובן הענין היטב",
                    seg_citations=[],
                    sqlite_cur=cur,
                    store=store,
                    reg=reg,
                )
                self.assertFalse(dec_glue.keep)

                # Substantive classical concept (Yoma 72b) should be retained as implicit_allusion without curly quotes!
                dec_concept = evaluate_citation_worthiness(
                    {
                        "citation_id": "cit-concept",
                        "source_anchor": {"char_start": 5, "char_end": 19, "exact_text": "זכה דוד ונטלו"},
                        "sefaria_ref": "Yoma 72b:5",
                        "category": "bavli",
                        "citation_mode": "implicit_allusion",
                    },
                    "אלא שזכה דוד ונטלו:",
                    seg_citations=[],
                    sqlite_cur=cur,
                    store=store,
                    reg=reg,
                )
                self.assertTrue(dec_concept.keep)
                self.assertEqual(dec_concept.recommended_mode, "implicit_allusion")
                self.assertFalse(dec_concept.allow_quotes)
                self.assertTrue(dec_concept.concept_dedup)

                # Unattributed Tier 6 work is archived to graph instead of cited inline
                dec_late = evaluate_citation_worthiness(
                    {
                        "citation_id": "cit-late",
                        "source_anchor": {"char_start": 0, "char_end": 26, "exact_text": "וזה הי' מדתו של יוסף הצדיק"},
                        "sefaria_ref": "Tiferet Shlomo, on Festivals, Zot Chanukah 25",
                        "category": "acharonim_chassidus",
                        "citation_mode": "direct_quote",
                    },
                    "וזה הי' מדתו של יוסף הצדיק במה שהי' סור מרע",
                    seg_citations=[],
                    sqlite_cur=cur,
                    store=store,
                    reg=reg,
                )
                self.assertFalse(dec_late.keep)
                self.assertTrue(dec_late.archive_to_graph)

                # Echoing paraphrase of a nearby already-cited Tanach verse is rejected
                tanach_cit = {
                    "citation_id": "cit-gen41",
                    "category": "tanach",
                    "source_anchor": {"char_start": 0, "char_end": 28, "exact_text": "ויפתח יוסף את כל אשר בהם"},
                    "canonical_excerpt_he": "ויפתח יוסף את כל אשר בהם וישבר למצרים",
                }
                dec_echo = evaluate_citation_worthiness(
                    {
                        "citation_id": "cit-ralbag",
                        "source_anchor": {"char_start": 44, "char_end": 70, "exact_text": "פתח את כל האוצרות שהי' בהם"},
                        "sefaria_ref": "Ralbag Beur HaMilot on Torah, Genesis 41:56:1",
                        "category": "rishonim",
                        "citation_mode": "direct_quote",
                    },
                    "ויפתח יוסף את כל אשר בהם וגו', יש להבין למה פתח את כל האוצרות שהי' בהם",
                    seg_citations=[tanach_cit],
                    sqlite_cur=cur,
                    store=store,
                    reg=reg,
                )
                self.assertFalse(dec_echo.keep)
                self.assertEqual(dec_echo.reason, "echoes_nearby_cited_verse")

    def test_ambiguous_work_detection_and_arizal_disambiguation(self) -> None:
        reg = get_works_registry()
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            store = AdaptiveLearningStore.load(tdir / "learning.json")
            amb = reg.detect_ambiguous_work_names(sqlite_cur=None)
            self.assertIn("ליקוטי תורה", amb)
            # Arizal cue must reject Chabad's 1812 Likkutei Torah!
            res = reg.disambiguate_ambiguous_work(
                "Likkutei Torah, Korach 1:37",
                'אך הנה ידוע מ"ש האר"י ז"ל שלעתיד יהי\' הגבורות יותר במעלה',
                store=store,
                sqlite_cur=None,
            )
            self.assertTrue(res["is_ambiguous"])
            self.assertFalse(res["compatible"])
            self.assertIn("era_mismatch", res["reason"])

    def test_dual_track_revocation_and_quarantined_quote_memory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            gp = tdir / "citation_graph.sqlite"
            lp = tdir / "learning.json"
            _make_mock_corpus_db(db_p)

            store = AdaptiveLearningStore.load(lp)
            # Track 1: revoke non-citational phrase across 2 runs/sources -> active suppression
            store.revoke_non_citational_phrase("את מה שאינו ראוי", source_id="m1", run_id="r1")
            store.revoke_non_citational_phrase("את מה שאינו ראוי", source_id="m2", run_id="r2")
            store.save()
            self.assertTrue(store.is_non_citational_phrase("את מה שאינו ראוי"))

            # Track 2: archive off-topic expounder updates neg_proto_vec without deleting edge
            with cg.open_citation_graph(gp) as gcon:
                v = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
                cg.upsert_graph_edge(
                    gcon,
                    base_ref="I Chronicles 17:21",
                    related_ref="Tiferet Shlomo, Zot Chanukah 2",
                    edge_kind="expounds_primary",
                    delta_vec=v,
                )
                ok = store.archive_off_topic_expounder(
                    "I Chronicles 17:21",
                    "Tiferet Shlomo, Zot Chanukah 2",
                    graph_conn=gcon,
                    q_delta=v,
                )
                self.assertTrue(ok)
                neg_cnt = gcon.execute(
                    "SELECT neg_count FROM citation_graph_edges WHERE base_ref='I Chronicles 17:21' AND related_ref='Tiferet Shlomo, Zot Chanukah 2'"
                ).fetchone()[0]
                self.assertEqual(neg_cnt, 1)

            # Quarantined quote memory skips Tier>=5, flagged entries, and non-citational phrases
            shards = {
                "m1": {
                    "maamar_id": "m1",
                    "citations": [
                        {
                            "citation_id": "c-bad",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": "את מה שאינו ראוי"},
                            "sefaria_ref": "Kad HaKemach, Desire 1:1",
                            "category": "rishonim",
                            "citation_mode": "direct_quote",
                            "verification": {
                                "status": "verified_exact",
                                "accuracy_scores": {"triage_tier": "high", "action_flags": []},
                            },
                        },
                        {
                            "citation_id": "c-glue",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 20, "char_end": 35, "exact_text": "ולפי האמור יובן"},
                            "sefaria_ref": "Rosh David, Tetzaveh 31",
                            "category": "acharonim_chassidus",
                            "citation_mode": "direct_quote",
                            "verification": {
                                "status": "verified_exact",
                                "accuracy_scores": {"triage_tier": "high", "action_flags": []},
                            },
                        },
                    ],
                },
                "m2": {
                    "maamar_id": "m2",
                    "citations": [
                        {
                            "citation_id": "c-bad2",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": "את מה שאינו ראוי"},
                            "sefaria_ref": "Kad HaKemach, Desire 1:1",
                            "category": "rishonim",
                            "citation_mode": "direct_quote",
                            "verification": {
                                "status": "verified_exact",
                                "accuracy_scores": {"triage_tier": "high", "action_flags": []},
                            },
                        },
                    ],
                },
            }
            with open_sqlite(db_p, readonly=True) as conn:
                mem = build_corpus_quote_memory(
                    sqlite_cur=conn.cursor(),
                    shard_docs=shards,
                    learning_path=lp,
                    out_path=tdir / "mem.json",
                    write=False,
                )
            self.assertEqual(mem["entry_count"], 0)

    def test_log_odds_cache_isolated_across_distinct_db_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db1 = Path(td) / "db1.sqlite"
            db2 = Path(td) / "db2.sqlite"
            _make_mock_corpus_db(db1)
            with open_sqlite(db2) as conn2:
                conn2.execute(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        sefaria_url TEXT NOT NULL DEFAULT '',
                        book_he TEXT NOT NULL DEFAULT '',
                        author_he TEXT NOT NULL DEFAULT '',
                        category TEXT NOT NULL DEFAULT 'tanach',
                        he_text TEXT NOT NULL DEFAULT '',
                        chronology_tier INTEGER NOT NULL DEFAULT 1,
                        era_year INTEGER
                    )
                    """
                )
                conn2.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
                conn2.execute(
                    "CREATE VIRTUAL TABLE shem_mishmuel_corpus_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)"
                )
                conn2.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
                conn2.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")
                conn2.execute("INSERT INTO shem_mishmuel_corpus_fts VALUES ('Shem MiShmuel 1:1', 'מדבר על ענין זה')")
            with open_sqlite(db1, readonly=True) as c1, open_sqlite(db2, readonly=True) as c2:
                lo1, sm1, ca1 = compute_prose_log_odds("ולפי האמור יובן", sqlite_cur=c1.cursor())
                lo2, sm2, ca2 = compute_prose_log_odds("ולפי האמור יובן", sqlite_cur=c2.cursor())
            self.assertGreater(sm1, sm2)
            self.assertGreater(lo1, lo2)
            self.assertEqual(ca1, ca2)


if __name__ == "__main__":
    unittest.main()
