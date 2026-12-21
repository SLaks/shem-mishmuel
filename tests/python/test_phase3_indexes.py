"""Unit & schema tests for Phase 3 deterministic indexes (`biurei_musagim.json` and `era_and_lineage.json`)."""

from __future__ import annotations

import json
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

import validate_data as vd
from smlib.io import open_sqlite
from smlib.phase3_indexes import (
    build_biurei_musagim_index,
    build_era_and_lineage_index,
)
from smlib.schemas import (
    BiureiMusagimDocument,
    EraAndLineageDocument,
    OralTraditionNote,
)


def _sample_shards() -> dict[str, dict[str, Any]]:
    return {
        "vayeshev-5671-01": {
            "maamar_id": "vayeshev-5671-01",
            "section_id": "vayeshev",
            "year": {
                "hebrew": "תרע״א",
                "numeric": 5671,
                "historical_era": "pre_wwi_sochatchov",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "discourse_role": "opening",
                    "source_raw": "וענין הצמצום וההתכללות שכתב האריז״ל להוציא מהכח אל הפועל בפנימיות הלב.",
                    "step_he": "יסוד הצמצום וההתכללות",
                }
            ],
            "citations": [
                {
                    "citation_id": "c1",
                    "sefaria_ref": "Etz Chaim 1:1",
                    "display_ref_he": "עץ חיים א, א",
                    "attribution_note_he": "כתבי האריז״ל",
                },
                {
                    "citation_id": "c2",
                    "sefaria_ref": "Gevurot Hashem 1",
                    "display_ref_he": "גבורות ה׳ פ״א",
                    "attribution_note_he": "מהר״ל מפראג",
                },
            ],
            "parallels": [
                {
                    "parallel_id": "p1",
                    "sefaria_ref": "Sefat Emet, Genesis, Vayeshev",
                    "display_ref_he": "שפת אמת וישב",
                    "target_work": {
                        "sefer_he": "שפת אמת",
                        "author_he": "רבי יהודה אריה לייב מגור",
                        "court_id": "gur",
                    },
                }
            ],
        },
        "chanukah-5676-01": {
            "maamar_id": "chanukah-5676-01",
            "section_id": "chanukah",
            "year": {
                "hebrew": "תרע״ו",
                "numeric": 5676,
                "historical_era": "wwi_refugee_lodz",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "discourse_role": "yesod",
                    "source_raw": "בימי הסתר פנים וקטנות יש להתחזק באור מקיף ובטומאה דחויה בציבור.",
                    "step_he": "הסתר פנים בחנוכה",
                }
            ],
            "citations": [
                {
                    "citation_id": "c3",
                    "sefaria_ref": "Avnei Nezer, Orach Chaim 1",
                    "display_ref_he": "אבני נזר או״ח א",
                    "work_he": "אבני נזר",
                }
            ],
            "parallels": [],
        },
    }


class TestPhase3Indexes(unittest.TestCase):
    def test_biurei_musagim_proclitic_matching_and_sqlite_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db_p = tmp_p / "mini.sqlite"
            with open_sqlite(db_p) as conn:
                conn.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
                conn.execute("INSERT INTO segments VALUES ('Etz Chaim 1:1', 'צמצום')")
                conn.execute("INSERT INTO segments VALUES ('Yoma 6b', 'טומאה דחויה')")
                conn.commit()

            doc = build_biurei_musagim_index(
                _sample_shards(),
                sqlite_path=db_p,
                generated_at="2026-01-01T00:00:00Z",
            )
            self.assertGreaterEqual(doc.stats.total_musagim, 20)
            self.assertGreaterEqual(doc.stats.verified_root_sources, 2)

            by_id = {m.musag_id: m for m in doc.musagim}
            self.assertIn("tzimtzum", by_id)
            self.assertGreaterEqual(by_id["tzimtzum"].corpus_count, 1)
            self.assertTrue(any(rs.verified_in_sqlite for rs in by_id["tzimtzum"].root_sources))
            self.assertIn("hitkalelut", by_id)
            self.assertGreaterEqual(by_id["hitkalelut"].corpus_count, 1)
            self.assertIn("tumah_dechuyah", by_id)
            self.assertGreaterEqual(by_id["tumah_dechuyah"].corpus_count, 1)

            # Validate against real JSON Schema
            schema = json.loads((ROOT / "schema" / "biurei-musagim.schema.json").read_text(encoding="utf-8"))
            payload = doc.model_dump(mode="json", exclude_none=True)
            errs = vd.ValidationErrorList()
            vd.validate_against_schema(payload, schema, schema, "biurei_musagim", errs)
            self.assertEqual(errs.errors, [])
            # Round-trip Pydantic validation
            BiureiMusagimDocument.model_validate(payload)

    def test_era_and_lineage_counts_and_schema(self) -> None:
        doc = build_era_and_lineage_index(
            _sample_shards(),
            generated_at="2026-01-01T00:00:00Z",
        )
        self.assertEqual(doc.copyright_cutoff_year, 1932)
        self.assertEqual(doc.stats.total_maamarim, 2)
        era_map = {e.era_id: e for e in doc.eras}
        self.assertEqual(era_map["pre_wwi_sochatchov"].maamar_count, 1)
        self.assertEqual(era_map["wwi_refugee_lodz"].maamar_count, 1)
        self.assertEqual(era_map["post_wwi_poland_otwock"].maamar_count, 0)

        master_map = {m.master_id: m for m in doc.masters}
        self.assertGreaterEqual(master_map["arizal"].corpus_citation_count, 1)
        self.assertGreaterEqual(master_map["maharal"].corpus_citation_count, 1)
        self.assertGreaterEqual(master_map["avnei_nezer"].corpus_citation_count, 1)
        self.assertGreaterEqual(master_map["sfas_emes"].corpus_parallel_count, 1)

        schema = json.loads((ROOT / "schema" / "era-and-lineage.schema.json").read_text(encoding="utf-8"))
        payload = doc.model_dump(mode="json", exclude_none=True)
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(payload, schema, schema, "era_and_lineage", errs)
        self.assertEqual(errs.errors, [])
        EraAndLineageDocument.model_validate(payload)

    def test_oral_tradition_enforces_1932_cutoff_and_reliability(self) -> None:
        with self.assertRaises(ValidationError):
            OralTraditionNote(
                note_id="bad_post_1932",
                reliability="oral_tradition",
                master_id="kotzker_rebbe",
                master_he="הרבי מקוצק",
                master_en="Kotzker Rebbe",
                title_he="בדיקה",
                title_en="Test",
                summary_he="סיכום",
                summary_en="Summary",
                printed_source_he="ספר מאוחר",
                printed_source_en="Late Book",
                printed_year_ce=1933,
            )


if __name__ == "__main__":
    unittest.main()
