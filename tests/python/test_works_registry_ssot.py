#!/usr/bin/env python3
"""
Regression tests for the Canonical Works Registry Single Source of Truth (SSOT)
and historical bug-class resolutions across Python, JSON registries, and Web UI.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import authority_cue_scanner as acs
import hebrew_ref_data as hrd
import hebrew_ref_resolver as hrr
from smlib import catalog as smcat
from smlib import chronology as smchron
from smlib.works_registry import get_works_registry


def _find_duplicate_json_keys(path: Path) -> list[str]:
    dups: list[str] = []

    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                dups.append(k)
            out[k] = v
        return out

    json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_hook)
    return dups


class WorksRegistrySSOTTests(unittest.TestCase):
    def test_no_duplicate_json_keys_in_registries(self) -> None:
        for rel in (
            Path("local_db/works_registry.json"),
            Path("local_db/authority_cues_registry.json"),
            Path("web/matching-lexicon.json"),
        ):
            dups = _find_duplicate_json_keys(ROOT / rel)
            self.assertEqual(dups, [], msg=f"Duplicate keys in {rel}: {dups}")

    def test_schema_enum_parity(self) -> None:
        reg = get_works_registry()
        src_schema = json.loads((ROOT / "schema" / "source-index.schema.json").read_text(encoding="utf-8"))
        maamar_schema = json.loads((ROOT / "schema" / "maamar.schema.json").read_text(encoding="utf-8"))

        corpus_enum = src_schema["properties"]["corpora"]["items"]["properties"]["corpus_id"]["enum"]
        self.assertEqual(set(reg.corpora.keys()), set(corpus_enum))

        src_prov_enum = src_schema["properties"]["corpora"]["items"]["properties"]["books"]["items"]["properties"][
            "loci"
        ]["items"]["properties"]["source_provider"]["enum"]
        self.assertEqual(set(reg.get_valid_providers("source_index")), set(src_prov_enum))

        cit_props = maamar_schema["$defs"]["CitationEntry"]["properties"]
        self.assertEqual(
            {c.citation_category for c in reg.corpora.values() if c.corpus_id != "shem_mishmuel"},
            set(cit_props["category"]["enum"]),
        )
        self.assertEqual(set(reg.get_valid_providers("maamar_citation")), set(cit_props["source_provider"]["enum"]))

        par_props = maamar_schema["$defs"]["ParallelFootnote"]["properties"]
        self.assertEqual(set(reg.get_valid_providers("maamar_parallel")), set(par_props["source_provider"]["enum"]))
        self.assertEqual(
            set(reg.streams.keys()),
            set(par_props["target_work"]["properties"]["intellectual_stream"]["enum"]),
        )
        self.assertEqual(
            set(reg.courts.keys()),
            set(par_props["target_work"]["properties"]["court_id"]["enum"]),
        )
        self.assertEqual(reg.get_provider_prefix_map().get("wikisource_he"), "Wikisource:")

    def test_web_lexicon_sync_parity(self) -> None:
        reg = get_works_registry()
        self.assertTrue(
            reg.sync_web_lexicon(check_only=True),
            msg="web/matching-lexicon.json is out of sync with local_db/works_registry.json",
        )
        lex = json.loads((ROOT / "web" / "matching-lexicon.json").read_text(encoding="utf-8"))
        self.assertEqual(lex["search_abbreviations"].get('מהר"י'), "מורנו הרב יצחק")
        self.assertEqual(set(lex["taxonomy"]["external_ref_prefixes"]), set(reg.get_external_ref_prefixes()))

    def test_zero_blacklisted_or_modern_works_in_active_catalogs(self) -> None:
        reg = get_works_registry()
        for key in smcat.BOOK_META:
            self.assertFalse(reg.is_non_classical_text(key), msg=f"Blacklisted BOOK_META key: {key}")
            w = reg.lookup_sefaria(key)
            if w is not None:
                self.assertFalse(w.is_post_1926_or_copyrighted(), msg=f"Modern BOOK_META work: {key}")
        for pref in smcat.CHASSIDIC_MAHARAL_CATALOG:
            self.assertFalse(reg.is_non_classical_text(pref), msg=f"Blacklisted CHASSIDIC_MAHARAL_CATALOG: {pref}")
        ac_doc = json.loads((ROOT / "local_db" / "authority_cues_registry.json").read_text(encoding="utf-8"))
        for ent in ac_doc.get("authorities", []):
            aid = ent["authority_id"]
            for s in [aid] + list(ent.get("aliases_he", [])) + list(ent.get("sefaria_book_prefixes", [])):
                self.assertFalse(reg.is_non_classical_text(s), msg=f"Blacklisted authority cue {aid}: {s}")

    def test_orot_word_boundary_blacklist_guard(self) -> None:
        reg = get_works_registry()
        self.assertFalse(reg.is_non_classical_text("Bekhorot 5a"))
        self.assertFalse(reg.is_non_classical_text("Meorot HaGedolim"))
        self.assertTrue(reg.is_non_classical_text("Orot HaTeshuvah 1"))
        self.assertTrue(reg.is_non_classical_text("Orot 1"))
        self.assertFalse(hrr.is_non_classical_ref("Bekhorot 5a"))
        self.assertFalse(hrr.is_non_classical_ref("Meorot HaGedolim"))
        self.assertTrue(hrr.is_non_classical_ref("Orot 1"))
        w_jb = reg.lookup_external("jewishbooks", "אבני נזר", work_he="אבני נזר")
        self.assertIsNotNone(w_jb)
        if w_jb is not None:
            self.assertEqual(reg.normalize_citation_category(w_jb.category), "acharonim_chassidus")

    def test_historical_resolution_and_homonym_fixes(self) -> None:
        reg = get_works_registry()
        rashi = reg.lookup_sefaria("Rashi on ")
        self.assertIsNotNone(rashi)
        if rashi is not None:
            self.assertEqual(rashi.author_id, "rashi")
        tur = reg.lookup_sefaria("Tur, Orach Chaim 1")
        self.assertIsNotNone(tur)
        if tur is not None:
            self.assertEqual(tur.work_id, "tur")
        taz = reg.lookup_sefaria("Turei Zahav on Shulchan Arukh, Orach Chayim 1")
        self.assertIsNotNone(taz)
        if taz is not None:
            self.assertEqual(taz.work_id, "turei_zahav")
        self.assertIsNone(reg.lookup_sefaria("Turei Even on Rosh Hashanah 1"))

        self.assertIn("Horayot", hrd.BOOK_ORDER_META)
        self.assertIn("Meilah", hrd.BOOK_ORDER_META)
        self.assertIn("Horayot", hrd.BAVLI_TRACTATES_HE)
        self.assertIn("Meilah", hrd.BAVLI_TRACTATES_HE)
        self.assertEqual(hrd.CORPUS_META, smcat.CORPUS_META)

        action, target = reg.check_external_homonym_guard("תולדות אהרן", "יהודה הלוי")
        self.assertEqual(action, "reject")
        self.assertIsNone(target)

        tier_tk, death_tk = smchron.classify_witness_chronology("Tosefta Kifshutah on Shabbat 1:1")
        self.assertEqual(tier_tk, 7)
        self.assertEqual(death_tk, 1983)
        tier_mv, death_mv = smchron.classify_witness_chronology("Machzor Vitry 1")
        self.assertEqual(tier_mv, 4)
        self.assertEqual(death_mv, 1105)

    def test_authority_cues_registry_hygiene(self) -> None:
        ac_doc = json.loads((ROOT / "local_db" / "authority_cues_registry.json").read_text(encoding="utf-8"))
        by_id = {a["authority_id"]: a for a in ac_doc.get("authorities", [])}
        self.assertNotIn("auto_hegyonot_el_ami", by_id)
        for aid, ent in by_id.items():
            for pref in ent.get("sefaria_book_prefixes", []):
                self.assertIsNone(
                    re.search(r"\d", pref),
                    msg=f"Digit-locked prefix remains in {aid}: {pref}",
                )
        self.assertIn("maharal", by_id)
        self.assertTrue(any("Agadot" in p for p in by_id["maharal"]["sefaria_book_prefixes"]))
        self.assertFalse(any("Aggadot" in p for p in by_id["maharal"]["sefaria_book_prefixes"]))
        self.assertIn("maharsha", by_id)
        self.assertTrue(any("Aggadot" in p for p in by_id["maharsha"]["sefaria_book_prefixes"]))
        self.assertFalse(any("Agadot" in p for p in by_id["maharsha"]["sefaria_book_prefixes"]))
        self.assertEqual(by_id["auto_siftei_kohen_on_torah"]["sefaria_book_prefixes"], ["Siftei Kohen on Torah%"])
        reg = get_works_registry()
        eliyah = reg.lookup_sefaria("Eliyah Rabbah")
        self.assertIsNotNone(eliyah)
        if eliyah is not None:
            self.assertEqual(reg.normalize_citation_category(eliyah.corpus_id), "acharonim_chassidus")
        if "auto_eliyah_rabbah_on_shulchan_arukh" in by_id:
            self.assertEqual(by_id["auto_eliyah_rabbah_on_shulchan_arukh"]["category"], "acharonim_chassidus")

    def test_book_prefix_from_ref_preserves_distinct_homonymous_works(self) -> None:
        self.assertEqual(
            acs._book_prefix_from_ref("Siftei Kohen on Torah, Deuteronomy 3:23:5"),
            "Siftei Kohen on Torah%",
        )
        self.assertEqual(
            acs._book_prefix_from_ref("Siftei Kohen on Shulchan Arukh, Yoreh De'ah 189:13:1"),
            "Siftei Kohen on Shulchan Arukh%",
        )
        self.assertEqual(
            acs._book_prefix_from_ref("Rashi on Genesis 37:14:1"),
            "Rashi on %",
        )
        self.assertEqual(
            acs._book_prefix_from_ref("Bereshit Rabbah 44:21"),
            "Bereshit Rabbah%",
        )
        self.assertEqual(
            acs._book_prefix_from_ref("Sha'ar HaHakdamot, Zeir Anpin 12:2"),
            "Sha'ar HaHakdamot%",
        )
        self.assertEqual(
            acs._book_prefix_from_ref("Sha'ar HaKavanot, Inyan Tefillah 1"),
            "Sha'ar HaKavanot%",
        )


if __name__ == "__main__":
    unittest.main()
