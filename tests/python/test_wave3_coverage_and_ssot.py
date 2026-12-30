"""Wave 3 coverage & SSOT regression tests (`refresh_corpus_audit_fixes`, `hebrew_text`, `expand_parallel_corpus`)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

import expand_parallel_corpus as epc
import refresh_corpus_audit_fixes as rcaf
from smlib.hebrew_text import has_raw_chunk_marker, strip_raw_chunk_suffix
from smlib.io import open_sqlite


class TestWave3CoverageAndSSOT(unittest.TestCase):
    def test_raw_chunk_marker_ssot_helpers(self) -> None:
        self.assertTrue(has_raw_chunk_marker("מגן אבות #2363"))
        self.assertTrue(has_raw_chunk_marker("ספר לקוטי מוהרן (קטע 14)"))
        self.assertFalse(has_raw_chunk_marker("בראשית רבה ג:ו"))
        self.assertEqual(strip_raw_chunk_suffix("מגן אבות #2363"), "מגן אבות")

    def test_refresh_corpus_audit_fixes_in_place_and_dry_run(self) -> None:
        doc: dict[str, Any] = {
            "schema_version": "2.0.0",
            "maamar_id": "chanukah-5671-01",
            "section_id": "chanukah",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": "איתא במדרש בראשית רבה אור שברא הקדוש ברוך הוא ביום הראשון.",
                    "source_nikud": "איתא במדרש בראשית רבה אור שברא הקדוש ברוך הוא ביום הראשון.",
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-chanukah-5671-01-01",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 10, "exact_text": "איתא במדרש"},
                    "display_ref_he": "מגן אבות #2363",
                    "sefaria_ref": "Genesis 1:1",
                    "canonical_excerpt_he": "בראשית ברא אלהים",
                    "source_text_available": True,
                }
            ],
            "parallels": [
                {
                    "parallel_id": "par-chanukah-5671-01-01",
                    "seg_index": 1,
                    "dibur_hamatchil_he": "אור שברא",
                    "display_ref_he": "מגן אבות (קטע 12)",
                    "sefaria_ref": "Otzaria:מגן אבות:12",
                    "target_excerpt_he": "האור הגנוז שנברא ביום הראשון לאדם ונגנז לצדיקים לעתיד לבוא",
                    "footnote_he": "ביאור קצר על אור הגנוז.",
                    "target_work": {"sefer_he": "מגן אבות"},
                }
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "mini.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, category TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                con.execute(
                    "INSERT INTO segments VALUES ('Genesis 1:1', 'בראשית', 'בראשית ברא אלהים את השמים ואת הארץ', 'tanach', 'בראשית ברא אלהים את השמים ואת הארץ', 'בראשית א:א')"
                )
                con.commit()
            from collections import Counter
            from smlib.citation_scorer import CitationCorpusContext

            ctx = CitationCorpusContext.from_sqlite(db_p, dry_run=True)
            stats: Counter[str] = Counter()
            with open_sqlite(db_p, readonly=True) as con:
                import source_license_resolver as slr

                rcaf.refresh_shard_in_place(
                    doc,
                    sqlite_cur=con.cursor(),
                    sqlite_conn=con,
                    overrides={},
                    ctx=ctx,
                    learning_path=Path(td) / "lrn.json",
                    stats=stats,
                    audits_by_id={},
                    lic_resolver=slr.SourceLicenseResolver.empty(),
                    musagim_entries=[],
                    feedback_events=[],
                )
            self.assertFalse(has_raw_chunk_marker(doc["parallels"][0]["display_ref_he"]))

    def test_expand_parallel_corpus_auth_and_cocite_filters(self) -> None:
        self.assertEqual(epc.auth_he_for_cat("liturgy"), "נוסח התפילה והפיוטים")
        self.assertEqual(epc.auth_he_for_cat("midrash_aggadah"), 'חז"ל')
        self.assertEqual(epc.auth_he_for_cat("bavli"), "תלמוד בבלי")
        self.assertTrue(epc.is_curated_cocite_target("Rashi on Genesis 1:1:1", "Commentary"))
        self.assertFalse(epc.is_curated_cocite_target("", "Commentary"))


if __name__ == "__main__":
    unittest.main()
