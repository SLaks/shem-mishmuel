#!/usr/bin/env python3
"""Offline tests for external-content FTS5 trigger/VACUUM integrity and Tier A export flattening."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import external_source_resolver as esr
import fetch_tanach_and_refs as ftr
import hebrew_ref_resolver as hrr
import sefaria_export_ingester as sei
from smlib import io as smio


class TestExternalContentFtsTriggersAndVacuum(unittest.TestCase):
    def test_triggers_sync_insert_replace_update_delete_and_vacuum_gaps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "fts_ext.sqlite"
            with smio.open_sqlite(dbp) as con:
                ftr.ensure_db_schema(con)
                esr.ensure_external_tables(con)
                self.assertTrue(smio.is_external_content_fts(con, "segments_fts"))
                self.assertTrue(smio.is_external_content_fts(con, "external_segments_fts"))
                self.assertIsNone(
                    con.execute("SELECT 1 FROM sqlite_master WHERE name='segments_fts_content'").fetchone()
                )
                self.assertIsNone(
                    con.execute("SELECT 1 FROM sqlite_master WHERE name='external_segments_fts_content'").fetchone()
                )

                # Insert 4 rows via upsert_sqlite_segments (external-content FTS relies on triggers)
                tags = ("א", "ב", "ג", "ד")
                rows = [
                    (f"Genesis 1:{i}", f"בראשית פסוק מיוחד{tags[i - 1]} תורה חכמה", "tanach", "בראשית", "", "")
                    for i in range(1, 5)
                ]
                ftr.upsert_sqlite_segments(con, rows)

                hits_old = con.execute(
                    "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"מיוחדב\"'"
                ).fetchall()
                self.assertEqual(hits_old, [("Genesis 1:2",)])

                # Replace existing primary key -> PRAGMA recursive_triggers=ON must purge old token and index new
                ftr.upsert_sqlite_segments(
                    con,
                    [("Genesis 1:2", "בראשית פסוק חלופיב בינה דעת", "tanach", "בראשית", "", "")],
                )
                self.assertEqual(
                    con.execute(
                        "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"מיוחדב\"'"
                    ).fetchall(),
                    [],
                )
                self.assertEqual(
                    con.execute(
                        "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"חלופיב\"'"
                    ).fetchall(),
                    [("Genesis 1:2",)],
                )

                # Direct UPDATE trigger (`trg_segments_fts_au`) sync check
                con.execute(
                    "UPDATE segments SET he_consonants = 'בראשית פסוק עדכוןג בינה דעת' WHERE sefaria_ref = 'Genesis 1:3'"
                )
                smio.bump_sqlite_corpus_epoch(con)
                con.commit()
                self.assertEqual(
                    con.execute(
                        "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"מיוחדג\"'"
                    ).fetchall(),
                    [],
                )
                self.assertEqual(
                    con.execute(
                        "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"עדכוןג\"'"
                    ).fetchall(),
                    [("Genesis 1:3",)],
                )

                # Delete earlier rows to create rowid gaps before VACUUM
                con.execute("DELETE FROM segments WHERE sefaria_ref IN ('Genesis 1:1', 'Genesis 1:2')")
                smio.bump_sqlite_corpus_epoch(con)
                con.commit()
                self.assertEqual(
                    con.execute(
                        "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"חלופיב\"'"
                    ).fetchall(),
                    [],
                )

            # VACUUM on TEXT PRIMARY KEY table must rebuild external-content FTS5 cleanly
            res = smio.optimize_sqlite(dbp, vacuum=True)
            self.assertTrue(res["vacuumed"])
            self.assertIn("segments_fts:rebuild", res["fts_optimized"])

            with smio.open_sqlite(dbp, readonly=True) as ro:
                hits_after_vac = ro.execute(
                    "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"מיוחדד\"'"
                ).fetchall()
                self.assertEqual(hits_after_vac, [("Genesis 1:4",)])

    def test_near_phrase_query_replaces_shingles_4gram(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "near_q.sqlite"
            with smio.open_sqlite(dbp) as con:
                ftr.ensure_db_schema(con)
                esr.ensure_external_tables(con)
                ftr.upsert_sqlite_segments(
                    con,
                    [
                        (
                            "Ketubot 111a:3",
                            "כל הדר בארץ ישראל דומה כמי שיש לו אלוה והדר בחוצה לארץ",
                            "bavli",
                            "כתובות",
                            "",
                            "",
                        )
                    ],
                )
                hits = con.execute(
                    'SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH \'NEAR("בארץ" "ישראל" "דומה" "אלוה", 8)\' LIMIT 5'
                ).fetchall()
                self.assertEqual(hits, [("Ketubot 111a:3",)])

            matcher = esr.LocalMultiProviderMatcher(db_path=dbp)
            try:
                res = matcher.scoped_fts_search(
                    "הדר בארץ ישראל דומה כמי שיש לו אלוה",
                    'דברי חז"ל',
                    [],
                    "bavli",
                    include_4gram=True,
                )
                self.assertTrue(
                    any(row[1] == "Ketubot 111a:3" for row in res),
                    msg=f"Expected Ketubot 111a:3 via LocalMultiProviderMatcher.scoped_fts_search, got {res}",
                )
            finally:
                matcher.close()


class TestTierABavliFlatteningAndPrefixes(unittest.TestCase):
    def test_flatten_merged_text_handles_bavli_daf_2d_and_3d(self) -> None:
        # Index 0,1 empty; index 2 -> 2a; index 3 -> 2b
        filler = "זה טקסט ארוך דיו לבדיקת שמונה מילים בדיוק במסכת כתובות"
        gemara_text = [
            [],
            [],
            [f"{filler} א", "קצר"],
            [f"{filler} ב"],
        ]
        flat_gem = sei.flatten_merged_text(gemara_text, "Ketubot", "כתובות", section_names=["Daf", "Line"])
        self.assertEqual([r for r, _h, _t in flat_gem], ["Ketubot 2a:1", "Ketubot 2b:1"])

        rashi_text = [
            ["כותרת"],
            [],
            [[f"{filler} ג"], [f"{filler} ד"]],
        ]
        flat_rashi = sei.flatten_merged_text(
            rashi_text,
            "Rashi on Ketubot",
            'רש"י על כתובות',
            section_names=["Daf", "Line", "Comment"],
        )
        self.assertEqual([r for r, _h, _t in flat_rashi], ["Rashi on Ketubot 2a:1:1", "Rashi on Ketubot 2a:2:1"])

    def test_core_pillars_prefixes_deduped_and_include_tier_a(self) -> None:
        pfx = sei.CORE_PILLAR_GCS_PREFIXES
        self.assertNotIn("json/Midrash/Aggadah/Midrash Tanchuma/", pfx)
        self.assertIn("json/Midrash/Aggadah/", pfx)
        self.assertIn("json/Talmud/Bavli/Seder Nashim/", pfx)
        self.assertIn("json/Talmud/Bavli/Rishonim on Talmud/Rashi/", pfx)
        self.assertIn("json/Talmud/Bavli/Acharonim on Talmud/Chidushei Agadot/", pfx)

        with tempfile.TemporaryDirectory() as td:
            works_dir = Path(td) / "works"
            works_dir.mkdir(parents=True, exist_ok=True)
            dup_obj = {"name": "json/Midrash/Aggadah/Seder Olam Rabbah/Hebrew/merged.json"}
            sample_payload = {"title": "Seder Olam Rabbah", "heTitle": "סדר עולם רבה", "text": [["טקסט " * 10]]}
            with (
                mock.patch.object(sei, "WORKS_DIR", works_dir),
                mock.patch.object(sei, "list_gcs_objects", return_value=[dup_obj, dup_obj]),
                mock.patch.object(
                    sei.smnet,
                    "http_get_json",
                    return_value=SimpleNamespace(ok=True, data=sample_payload, status=200, error=""),
                ),
            ):
                out = sei.fetch_core_pillars(prefixes=("json/Midrash/Aggadah/", "json/Midrash/Aggadah/"))
            self.assertEqual(out["planned"], 1)
            self.assertEqual(out["downloaded"], ["Seder Olam Rabbah"])

    def test_hrr_cache_skips_reopening_sqlite_until_epoch_bump(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dbp = Path(td) / "cache_sig.sqlite"
            rawp = Path(td) / "raw"
            rawp.mkdir()
            with smio.open_sqlite(dbp) as con:
                ftr.ensure_db_schema(con)
                con.execute(
                    "INSERT INTO segments(sefaria_ref, sefaria_url, book_he, author_he, category, "
                    "intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) "
                    "VALUES ('Fake Book 1:1', '', 'ספר א', '', 'rishonim', 'chazal', 'חז\"ל', "
                    "'טקסט א', 'טקסט א', 2, 'ספר דמה א׳:א׳')"
                )
                con.execute("INSERT INTO seg_he_refs VALUES ('Fake Book 1:1', 'ספר דמה א׳:א׳')")
                smio.bump_sqlite_corpus_epoch(con)
                con.commit()

            orig_loaded = hrr._CACHE_LOADED
            orig_key = hrr._CACHE_KEY
            orig_stat = hrr._CACHE_STAT_SIG
            orig_exact = dict(hrr._EXACT_HE_REFS)
            orig_pref = dict(hrr._PREFIX_HE_MAP)
            orig_sorted = hrr._SORTED_PREFIX_HE_KEYS
            try:
                hrr._CACHE_LOADED = False
                hrr._CACHE_KEY = None
                hrr._CACHE_STAT_SIG = None
                with (
                    mock.patch.object(hrr, "DB_PATH", dbp),
                    mock.patch.object(hrr, "RAW_DIR", rawp),
                    mock.patch.object(
                        hrr,
                        "get_sqlite_corpus_epoch",
                        wraps=hrr.get_sqlite_corpus_epoch,
                    ) as mock_epoch,
                ):
                    hrr._load_local_cache()
                    self.assertEqual(hrr.resolve_hebrew_ref("Fake Book 1:1"), "ספר דמה א׳:א׳")
                    self.assertEqual(mock_epoch.call_count, 1)
                    # Repeated lookups must NOT reopen SQLite via get_sqlite_corpus_epoch
                    hrr._load_local_cache()
                    self.assertEqual(hrr.resolve_hebrew_ref("Fake Book 1:1"), "ספר דמה א׳:א׳")
                    self.assertEqual(hrr.resolve_hebrew_ref("Genesis 1:1"), "בראשית א׳:א׳")
                    self.assertEqual(mock_epoch.call_count, 1)

                    # Mutate DB in-process via bump_sqlite_corpus_epoch -> must invalidate immediately
                    with smio.open_sqlite(dbp) as con2:
                        con2.execute(
                            "INSERT INTO segments(sefaria_ref, sefaria_url, book_he, author_he, category, "
                            "intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) "
                            "VALUES ('Fake Book 2:1', '', 'ספר א', '', 'rishonim', 'chazal', 'חז\"ל', "
                            "'טקסט ב', 'טקסט ב', 2, 'ספר דמה ב׳:א׳')"
                        )
                        con2.execute("INSERT INTO seg_he_refs VALUES ('Fake Book 2:1', 'ספר דמה ב׳:א׳')")
                        smio.bump_sqlite_corpus_epoch(con2)
                        con2.commit()

                    hrr._load_local_cache()
                    self.assertEqual(hrr.resolve_hebrew_ref("Fake Book 2:1"), "ספר דמה ב׳:א׳")
                    self.assertEqual(mock_epoch.call_count, 2)
            finally:
                hrr._CACHE_LOADED = orig_loaded
                hrr._CACHE_KEY = orig_key
                hrr._CACHE_STAT_SIG = orig_stat
                hrr._EXACT_HE_REFS.clear()
                hrr._EXACT_HE_REFS.update(orig_exact)
                hrr._PREFIX_HE_MAP.clear()
                hrr._PREFIX_HE_MAP.update(orig_pref)
                hrr._SORTED_PREFIX_HE_KEYS = orig_sorted


if __name__ == "__main__":
    unittest.main()
