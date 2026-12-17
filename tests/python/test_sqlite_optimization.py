#!/usr/bin/env python3
"""Unit and query-plan regression tests for SQLite PRAGMAs, indexes, optimization, and query rewrites."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr
import optimize_sqlite as opt_cli
from smlib import io as smio


def _create_full_schema_db(db_path: Path, *, with_redundant: bool = True) -> None:
    with smio.open_sqlite(db_path) as con:
        con.executescript(
            """
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT NOT NULL DEFAULT '',
                book_he TEXT NOT NULL DEFAULT '',
                author_he TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                intellectual_stream TEXT NOT NULL DEFAULT '',
                stream_label_he TEXT NOT NULL DEFAULT '',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                word_count INTEGER NOT NULL DEFAULT 0,
                he_ref TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE seg_he_refs (
                sefaria_ref TEXT PRIMARY KEY,
                he_ref TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE segments_fts USING fts5(
                sefaria_ref UNINDEXED,
                he_consonants,
                shingles_4gram
            );
            CREATE TABLE cocitations (
                anchor_ref TEXT NOT NULL,
                target_ref TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (anchor_ref, target_ref)
            );
            CREATE TABLE external_segments (
                ext_ref TEXT PRIMARY KEY,
                provider TEXT NOT NULL DEFAULT '',
                source_url TEXT NOT NULL DEFAULT '',
                work_he TEXT NOT NULL DEFAULT '',
                author_he TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                word_count INTEGER NOT NULL DEFAULT 0,
                he_ref TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE external_segments_meta (
                ext_ref TEXT PRIMARY KEY,
                canonical_work_key TEXT NOT NULL,
                siman_header_he TEXT NOT NULL DEFAULT '',
                provider_rank INTEGER NOT NULL DEFAULT 99,
                is_duplicate INTEGER NOT NULL DEFAULT 0,
                preferred_ext_ref TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE external_cocitations (
                anchor_ref TEXT NOT NULL,
                ext_ref TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (anchor_ref, ext_ref)
            );
            CREATE VIRTUAL TABLE external_segments_fts USING fts5(
                ext_ref UNINDEXED,
                work_he,
                he_consonants,
                shingles_4gram
            );
            CREATE TABLE shem_mishmuel_corpus (
                unit_ref TEXT PRIMARY KEY,
                section_id TEXT NOT NULL,
                section_title_he TEXT NOT NULL DEFAULT '',
                volume_id TEXT NOT NULL DEFAULT '',
                chapter INTEGER NOT NULL DEFAULT 1,
                start_seg INTEGER NOT NULL DEFAULT 1,
                end_seg INTEGER NOT NULL DEFAULT 1,
                year_he TEXT NOT NULL DEFAULT '',
                year_num INTEGER NOT NULL DEFAULT 5671,
                occasion_he TEXT NOT NULL DEFAULT '',
                sefaria_url TEXT NOT NULL DEFAULT '',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                word_count INTEGER NOT NULL DEFAULT 0,
                he_ref TEXT NOT NULL DEFAULT ''
            );
            CREATE VIRTUAL TABLE shem_mishmuel_corpus_fts USING fts5(
                unit_ref UNINDEXED,
                he_consonants,
                shingles_4gram
            );
            CREATE TABLE passage_embeddings (
                source_table TEXT NOT NULL,
                ref_key TEXT NOT NULL,
                stream TEXT NOT NULL,
                work_key TEXT NOT NULL,
                vec BLOB NOT NULL,
                PRIMARY KEY (source_table, ref_key)
            );
            CREATE TABLE passage_embeddings_chunks (
                source_table TEXT NOT NULL,
                ref_key TEXT NOT NULL,
                chunk_idx INTEGER NOT NULL,
                stream TEXT NOT NULL,
                work_key TEXT NOT NULL,
                vec BLOB NOT NULL,
                PRIMARY KEY (source_table, ref_key, chunk_idx)
            );
            CREATE TABLE citation_embeddings_fast (
                source_table TEXT NOT NULL,
                ref_key TEXT NOT NULL,
                chunk_idx INTEGER NOT NULL,
                work_key TEXT NOT NULL,
                vec BLOB NOT NULL,
                PRIMARY KEY (source_table, ref_key, chunk_idx)
            );
            CREATE TABLE citation_rerank_cache (
                model_name TEXT NOT NULL,
                source_table TEXT NOT NULL,
                ref_key TEXT NOT NULL,
                chunk_idx INTEGER NOT NULL,
                text_sha256 TEXT NOT NULL DEFAULT '',
                vec BLOB NOT NULL,
                PRIMARY KEY (model_name, source_table, ref_key, chunk_idx, text_sha256)
            );
            CREATE TABLE topic_refs (
                topic_slug TEXT NOT NULL,
                ref TEXT NOT NULL,
                PRIMARY KEY (topic_slug, ref)
            );
            """
        )
        if with_redundant:
            con.executescript(
                """
                CREATE INDEX idx_cocite_anchor ON cocitations(anchor_ref);
                CREATE INDEX idx_ext_cocite_anchor ON external_cocitations(anchor_ref);
                CREATE INDEX idx_ext_meta_dup ON external_segments_meta(is_duplicate, canonical_work_key);
                CREATE INDEX idx_cite_fast_ref ON citation_embeddings_fast(source_table, ref_key);
                CREATE INDEX idx_emb_chunks_tbl_ref ON passage_embeddings_chunks(source_table, ref_key);
                CREATE INDEX idx_topic_refs_slug ON topic_refs(topic_slug);
                """
            )
        seg_rows = (
            [
                (
                    f"Rashi on Genesis 37:{i}:1",
                    'רש"י',
                    "rishonim",
                    "parshanut_aggadah",
                    f"דברי רש״י {i}",
                    30 + i,
                    f"בראשית ל״ז:{i}",
                )
                for i in range(1, 25)
            ]
            + [
                (
                    f"Shabbat {i}a:1",
                    "שבת",
                    "bavli",
                    "lomdus_halacha",
                    f"גמרא {i}",
                    40 + i,
                    f"שבת דף {i}",
                )
                for i in range(2, 6)
            ]
            + [
                (
                    f"Netzach Yisrael {i}:1",
                    "נצח ישראל",
                    "maharal",
                    "maharal",
                    f"מהר״ל {i}",
                    50 + i,
                    f"נצח ישראל {i}",
                )
                for i in range(1, 5)
            ]
        )
        con.executemany(
            "INSERT INTO segments(sefaria_ref, book_he, category, intellectual_stream, he_text, word_count, he_ref) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            seg_rows,
        )
        con.executemany(
            "INSERT INTO seg_he_refs(sefaria_ref, he_ref) VALUES (?, ?)",
            [(r[0], r[6]) for r in seg_rows],
        )
        con.executemany(
            "INSERT INTO segments_fts(sefaria_ref, he_consonants, shingles_4gram) VALUES (?, ?, ?)",
            [(r[0], r[4], r[4]) for r in seg_rows],
        )
        ext_seg_rows = [
            (
                f"Otzaria:AN#{i}",
                "otzaria",
                "אבני נזר",
                "halacha",
                f"טקסט אבני נזר {i}",
                f"טקסט אבני נזר {i}",
                40 + (i % 10),
                "ויגש" if i == 3 else (f"סימן {i}" if i % 4 == 0 else ""),
            )
            for i in range(1, 35)
        ]
        con.executemany(
            "INSERT INTO external_segments(ext_ref, provider, work_he, category, he_text, he_consonants, word_count, he_ref) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ext_seg_rows,
        )
        con.executemany(
            "INSERT INTO external_segments_meta(ext_ref, canonical_work_key, siman_header_he, is_duplicate) VALUES (?, ?, ?, ?)",
            [
                (
                    f"Otzaria:AN#{i}",
                    "avnei_nezer",
                    "ויגש" if i == 3 else (f"סימן {i}" if i % 4 == 0 else ""),
                    1 if i % 3 == 0 else 0,
                )
                for i in range(1, 35)
            ],
        )
        con.execute("INSERT INTO external_segments_fts VALUES ('Otzaria:AN#1', 'אבני נזר', 'טקסט', 'טקסט')")
        con.executemany(
            "INSERT INTO cocitations VALUES (?, ?, 'commentary')",
            [(f"Genesis 37:{i}", f"Rashi on Genesis 37:{i}:1") for i in range(1, 25)],
        )
        con.executemany(
            "INSERT INTO external_cocitations VALUES (?, ?, 'halacha')",
            [(f"Genesis 37:{i}", f"Otzaria:AN#{i}") for i in range(1, 25)],
        )
        con.execute(
            "INSERT INTO shem_mishmuel_corpus(unit_ref, section_id, word_count, he_text, he_consonants) "
            "VALUES ('Shem MiShmuel, Vayeshev, 1', 'vayeshev', 60, 'טקסט', 'טקסט')"
        )
        con.execute("INSERT INTO shem_mishmuel_corpus_fts VALUES ('Shem MiShmuel, Vayeshev, 1', 'טקסט', 'טקסט')")
        con.commit()


class TestOpenSqliteAndPrefixRange(unittest.TestCase):
    def test_open_sqlite_pragmas_and_error_handling(self) -> None:
        with self.assertRaises(ValueError):
            with smio.open_sqlite(":memory:", synchronous="INVALID"):
                pass

        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "pragmas.sqlite"
            with smio.open_sqlite(
                dbp, cache_kb=8192, mmap_mb=16, wal=True, synchronous="NORMAL", optimize_on_close=True
            ) as con:
                self.assertEqual(con.execute("PRAGMA cache_size").fetchone(), (-8192,))
                self.assertEqual(con.execute("PRAGMA temp_store").fetchone(), (2,))
                self.assertEqual(con.execute("PRAGMA journal_mode").fetchone(), ("wal",))
                self.assertEqual(con.execute("PRAGMA synchronous").fetchone(), (1,))
                mmap_row = con.execute("PRAGMA mmap_size").fetchone()
                self.assertIsNotNone(mmap_row)
                assert mmap_row is not None
                self.assertGreaterEqual(int(mmap_row[0]), 0)
                con.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
                con.commit()

            with self.assertRaises(RuntimeError):
                with smio.open_sqlite(dbp, readonly=True, cache_kb=4096) as ro:
                    self.assertEqual(ro.execute("PRAGMA cache_size").fetchone(), (-4096,))
                    with self.assertRaises(sqlite3.OperationalError):
                        ro.execute("INSERT INTO t VALUES ('x')")
                    raise RuntimeError("cleanup_check")

    def test_sql_prefix_range_bounds_and_sqlite_matching(self) -> None:
        with self.assertRaises(ValueError):
            smio.sql_prefix_range("")
        with self.assertRaises(ValueError):
            smio.sql_prefix_range("\U0010ffff")

        for prefix in ("Genesis 37:1", "Rashi on Genesis", "בראשית", "a\U0010ffff"):
            lo, hi = smio.sql_prefix_range(prefix)
            self.assertEqual(lo, prefix)
            self.assertGreater(hi, lo)
            self.assertTrue(f"{prefix}:5" >= lo and f"{prefix}:5" < hi)

        with smio.open_sqlite(":memory:") as con:
            con.execute("CREATE TABLE refs (r TEXT PRIMARY KEY)")
            sample = ["Genesis 37:1", "Genesis 37:1:2", "Genesis 37:10", "Genesis 37:2", "Genesis 38:1"]
            con.executemany("INSERT INTO refs VALUES (?)", [(s,) for s in sample])
            lo, hi = smio.sql_prefix_range("Genesis 37:1")
            got = [r[0] for r in con.execute("SELECT r FROM refs WHERE r >= ? AND r < ? ORDER BY r", (lo, hi))]
            self.assertEqual(got, ["Genesis 37:1", "Genesis 37:10", "Genesis 37:1:2"])


class TestIndexesOptimizeAndHealthReport(unittest.TestCase):
    def test_indexes_redundant_drops_optimize_and_query_plans(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "full.sqlite"
            _create_full_schema_db(dbp, with_redundant=True)

            with smio.open_sqlite(dbp) as con:
                smio.bump_sqlite_corpus_epoch(con)
                con.commit()
                epoch_before = smio.get_sqlite_corpus_epoch(con)
            self.assertEqual(epoch_before, 1)

            pre = smio.sqlite_health_report(dbp)
            self.assertFalse(pre["has_stat1"])
            self.assertEqual(len(pre["indexes_redundant"]), 6)
            self.assertGreaterEqual(len(pre["indexes_missing"]), 11)
            self.assertTrue(pre["recommendations"])

            res = smio.optimize_sqlite(dbp, fts_merge_pages=500)
            self.assertTrue(res["analyzed"])
            self.assertEqual(len(res["indexes_dropped"]), 6)
            self.assertGreaterEqual(len(res["indexes_created"]), 11)
            self.assertIn("segments_fts:merge(500)", res["fts_optimized"])

            # Optimization must never invalidate corpus_epoch-keyed IDF caches
            self.assertEqual(smio.get_sqlite_corpus_epoch(dbp), epoch_before)

            post = smio.sqlite_health_report(dbp)
            self.assertTrue(post["has_stat1"])
            self.assertGreater(post["stat1_entries"], 0)
            self.assertEqual(post["indexes_missing"], [])
            self.assertEqual(post["indexes_redundant"], [])

            with smio.open_sqlite(dbp, readonly=True) as ro:
                plan_res = opt_cli.check_query_plans(ro)
                self.assertEqual(plan_res["failures"], [], msg=f"Plan failures: {plan_res}")
                self.assertEqual(plan_res["checked"], len(opt_cli.CANONICAL_PLAN_SPECS))
                self.assertEqual(plan_res["passed"], plan_res["checked"])

                # Verify remaining explicit indexes exclude dropped redundant ones while keeping PKs
                idx_names = {r[0] for r in ro.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
                for dropped in (
                    "idx_cocite_anchor",
                    "idx_ext_cocite_anchor",
                    "idx_ext_meta_dup",
                    "idx_cite_fast_ref",
                    "idx_emb_chunks_tbl_ref",
                    "idx_topic_refs_slug",
                ):
                    self.assertNotIn(dropped, idx_names)

            # Full FTS optimize + explicit VACUUM path
            res2 = smio.optimize_sqlite(dbp, optimize_fts=True, vacuum=True)
            self.assertTrue(res2["vacuumed"])
            self.assertIn("segments_fts:optimize", res2["fts_optimized"])
            self.assertEqual(smio.get_sqlite_corpus_epoch(dbp), epoch_before)

    def test_hebrew_ref_resolver_avoids_full_segments_scan_and_catches_missing_rows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "hrr.sqlite"
            with smio.open_sqlite(dbp) as con:
                con.executescript(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        he_ref TEXT NOT NULL DEFAULT ''
                    );
                    CREATE TABLE seg_he_refs (
                        sefaria_ref TEXT PRIMARY KEY,
                        he_ref TEXT NOT NULL
                    );
                    """
                )
                con.execute("INSERT INTO seg_he_refs VALUES ('Genesis 1:1', 'בראשית א׳:א׳')")
                con.execute("INSERT INTO segments VALUES ('Genesis 1:1', 'בראשית א׳:א׳')")
                con.execute("INSERT INTO segments VALUES ('Genesis 1:2', 'בראשית א׳:ב׳')")
                con.commit()

            orig_cache = dict(hrr._EXACT_HE_REFS)
            try:
                hrr._EXACT_HE_REFS.clear()
                with mock.patch.object(hrr, "DB_PATH", dbp):
                    loaded = hrr._load_sqlite_he_refs()
                self.assertEqual(loaded, 2)
                self.assertEqual(hrr._EXACT_HE_REFS.get("Genesis 1:1"), "בראשית א׳:א׳")
                self.assertEqual(hrr._EXACT_HE_REFS.get("Genesis 1:2"), "בראשית א׳:ב׳")

                # Fallback when seg_he_refs is absent
                with smio.open_sqlite(dbp) as con:
                    con.execute("DROP TABLE seg_he_refs")
                    con.commit()
                hrr._EXACT_HE_REFS.clear()
                with mock.patch.object(hrr, "DB_PATH", dbp):
                    loaded_fb = hrr._load_sqlite_he_refs()
                self.assertEqual(loaded_fb, 2)
            finally:
                hrr._EXACT_HE_REFS.clear()
                hrr._EXACT_HE_REFS.update(orig_cache)

    def test_optimize_sqlite_cli_flags(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "cli.sqlite"
            _create_full_schema_db(dbp, with_redundant=True)

            rep = subprocess.run(
                [sys.executable, "scripts/optimize_sqlite.py", "--db", str(dbp), "--report", "--json"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(rep.returncode, 0, msg=rep.stderr)
            rep_data = json.loads(rep.stdout)
            self.assertIn("report", rep_data)
            self.assertTrue(rep_data["report"]["indexes_redundant"])

            ap = subprocess.run(
                [
                    sys.executable,
                    "scripts/optimize_sqlite.py",
                    "--db",
                    str(dbp),
                    "--apply",
                    "--report",
                    "--check-plans",
                    "--json",
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(ap.returncode, 0, msg=ap.stdout + ap.stderr)
            ap_data = json.loads(ap.stdout)
            self.assertEqual(ap_data["report"]["indexes_missing"], [])
            self.assertEqual(ap_data["report"]["indexes_redundant"], [])
            self.assertEqual(ap_data["query_plans"]["failures"], [])

            # Run --compact-fts --vacuum and confirm *_fts_content tables are eliminated and triggers work
            cp = subprocess.run(
                [
                    sys.executable,
                    "scripts/optimize_sqlite.py",
                    "--db",
                    str(dbp),
                    "--compact-fts",
                    "--vacuum",
                    "--report",
                    "--json",
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(cp.returncode, 0, msg=cp.stdout + cp.stderr)
            cp_data = json.loads(cp.stdout)
            self.assertEqual(
                sorted(cp_data["apply"]["fts_compacted"]["migrated"]),
                ["external_segments_fts", "segments_fts", "shem_mishmuel_corpus_fts"],
            )
            self.assertTrue(
                all(cp_data["report"]["fts_external_content"].values()),
                msg=f"Expected all FTS5 tables external-content: {cp_data['report']}",
            )


if __name__ == "__main__":
    unittest.main()
