#!/usr/bin/env python3
"""
Unit tests for unresolved sources catalog (`unresolved_sources_store.py`),
zero-network source license resolution (`source_license_resolver.py`),
and maamar chapter splitting / chronogram parsing (`maamar_splitter.py`).
"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import maamar_splitter as ms  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402


class TestUnresolvedSourcesStore(unittest.TestCase):
    def test_placeholder_and_forbidden_url_guards(self) -> None:
        self.assertFalse(uss.is_placeholder_excerpt(None))
        self.assertFalse(uss.is_placeholder_excerpt(""))
        self.assertFalse(uss.is_placeholder_excerpt("דברי אבני נזר על חנוכה"))
        self.assertTrue(
            uss.is_placeholder_excerpt("מקור חיצוני המובא בגוף המאמר (טרם אומת מתוך טקסט מלא במאגר ספריא המקומי).")
        )

        self.assertTrue(uss.is_forbidden_url("https://www.sefaria.org/texts"))
        self.assertTrue(uss.is_forbidden_url("https://www.sefaria.org/texts/"))
        self.assertFalse(uss.is_forbidden_url("https://www.sefaria.org/Genesis.1.1"))

    def test_normalize_source_key_and_parse_work_and_locus(self) -> None:
        self.assertEqual(uss.normalize_source_key("  אבני נזר , או״ח ; "), 'אבני נזר , או"ח')
        self.assertEqual(uss.normalize_source_key(""), "מקור-לא-מזוהה")

        w, locus, auth, en = uss.parse_work_and_locus("אבני נזר (אנוס על פי הדיבור)")
        self.assertEqual(w, "אבני נזר")
        self.assertEqual(locus, "אנוס על פי הדיבור")
        self.assertIn("סוכטשוב", auth)
        self.assertEqual(en, "Avnei Nezer")

    def test_classify_unavailability_and_build_search_links(self) -> None:
        reason_code, _he, _en = uss.classify_unavailability(
            display_ref_he="ספר יצירה (מסורת)",
            exact_text="כך כתב שם",
            requested_refs=[],
            checked_providers=[],
            candidate_leads=[{"provider": "otzaria", "url": "https://example.org"}],
        )
        self.assertTrue(bool(reason_code))

        links = uss.build_search_links("אבני נזר", "אבני נזר או״ח", "בענין נר חנוכה", [])
        self.assertGreaterEqual(len(links), 1)
        for lnk in links:
            self.assertFalse(uss.is_forbidden_url(lnk.get("url")))


class TestSourceLicenseResolver(unittest.TestCase):
    def test_license_url_for_and_normalize_name(self) -> None:
        self.assertEqual(slr._normalize_license_name("unknown"), "See Sefaria Source Edition")
        self.assertEqual(slr._normalize_license_name(""), "See Sefaria Source Edition")
        self.assertEqual(slr._normalize_license_name("CC-BY-SA"), "CC-BY-SA")

        self.assertIn("creativecommons.org/licenses/by-sa/4.0", slr.license_url_for("CC BY-SA 4.0"))
        self.assertIn("creativecommons.org/publicdomain/mark/1.0", slr.license_url_for("Public Domain"))
        self.assertEqual(slr.license_url_for("Custom Unknown"), "https://www.sefaria.org/terms")

    def test_enrich_shard_licenses_idempotent_and_manifest_aggregation(self) -> None:
        shard = {
            "maamar_id": "test-lic-01",
            "citations": [
                {
                    "citation_id": "c1",
                    "sefaria_ref": "Genesis 1:1",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_url": "https://www.sefaria.org/Genesis.1.1",
                },
                {
                    "citation_id": "c2",
                    "sefaria_ref": "external:אבני נזר",
                    "source_text_available": False,
                },
            ],
            "parallels": [
                {
                    "parallel_id": "p1",
                    "target_ref": "Shem MiShmuel, Bereshit 1",
                    "source_provider": "sefaria",
                }
            ],
        }
        resolver = slr.SourceLicenseResolver()
        changed = slr.enrich_shard_licenses(shard, resolver=resolver)
        self.assertTrue(changed)
        c1 = shard["citations"][0]
        self.assertTrue(bool(c1.get("source_license")))
        self.assertTrue(bool(c1.get("source_license_url")))

        # Second pass must be idempotent
        snap = copy.deepcopy(shard)
        self.assertFalse(slr.enrich_shard_licenses(shard, resolver=resolver))
        self.assertEqual(shard, snap)

        # Manifest aggregation
        summary = slr.build_manifest_source_licenses({"test-lic-01": shard})
        self.assertIsInstance(summary, list)
        self.assertGreaterEqual(len(summary), 1)
        providers = {entry["provider_id"] for entry in summary}
        self.assertIn("sefaria", providers)


class TestMaamarSplitter(unittest.TestCase):
    def test_parse_year_and_occasion_chronograms_and_moed_tags(self) -> None:
        yr1, occ1 = ms.parse_year_and_occasion('שנת עת"ר', ('תר"ע', 5670), "devarim", "parsha")
        self.assertEqual(yr1, ('תר"ע', 5670))
        self.assertIsInstance(occ1, dict)

        yr2, _ = ms.parse_year_and_occasion('שנת תשרע"ו', ('תרע"א', 5671), "vaetchanan", "parsha")
        self.assertEqual(yr2, ('תרע"ו', 5676))

        yr3, occ3 = ms.parse_year_and_occasion('שנת עטר"ת ר"ה יום א׳', ('תר"ע', 5670), "rosh-hashanah", "moed")
        self.assertEqual(yr3, ('תרע"ט', 5679))
        self.assertIn("rosh_hashanah_day1", occ3["tags"])

        # Fallback to active_year when no year appears in header
        yr_fb, _ = ms.parse_year_and_occasion("ד" + "ה בענין אור הגנוז", ('תרע"ג', 5673), "chanukah", "moed")
        self.assertEqual(yr_fb, ('תרע"ג', 5673))


if __name__ == "__main__":
    unittest.main()
