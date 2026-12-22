#!/usr/bin/env python3
"""Offline regression tests for Tanach registry extraction, canonical `/sources` sorting,
Otzaria/commentary attribution, posthumous chronology, root-preserving mashal matching,
and `authority_cue_scanner.bootstrap_registry` preservation of `disciple_witness_rules`.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import authority_cue_scanner as acs
import hebrew_ref_resolver as hrr
from smlib import catalog, corpus_commit, topic_matcher, work_matcher, works_registry


class TestSourcesCanonicalSortingAndMashalGuards(unittest.TestCase):
    def test_works_registry_unwraps_list_he_and_none_slug(self) -> None:
        raw_doc = {
            "schema_version": "1.0.0",
            "courts": {},
            "authors": {},
            "stream_labels_he": {},
            "corpus_meta": {"tanach": {"title_he": 'תנ"ך', "order": 1}},
            "structural_books": {
                "tanach_books": [
                    {"key": "Genesis", "he": ["בראשית", 1], "slug": "None", "order": 1},
                    {"key": "Psalms", "he": ["תהלים", 27], "slug": None, "order": 27},
                ],
                "bavli_tractates": [
                    {"key": "Berakhot", "he": "ברכות", "slug": "berakhot", "order": 1},
                ],
                "compound_commentators": [],
            },
            "works": [],
        }
        reg = works_registry.WorksRegistry(raw_doc)
        meta = reg.get_book_order_meta()
        self.assertEqual(meta["Genesis"], ("tanach", "genesis", "בראשית", 1))
        self.assertEqual(meta["Psalms"], ("tanach", "psalms", "תהלים", 27))
        self.assertNotIn("[", meta["Psalms"][2])
        cleaned_bool = works_registry.WorksRegistry._clean_structural_book_fields(
            {"key": "1 Samuel", "he": ["שמואל א", True], "slug": "   ", "order": False}
        )
        self.assertEqual(cleaned_bool, ("1 Samuel", "1-samuel", "שמואל א", 0))

    def test_compute_sort_key_orders_multi_section_works_canonically(self) -> None:
        z_refs = ["Zohar, Vayikra 1:1", "Zohar, Miketz 1:1", "Zohar, Emor 1:2"]
        self.assertEqual(
            sorted(z_refs, key=catalog.compute_sort_key),
            ["Zohar, Miketz 1:1", "Zohar, Vayikra 1:1", "Zohar, Emor 1:2"],
        )

        sm_refs = [
            "Shem MiShmuel, Chanukah 2",
            "Shem MiShmuel, Vayechi 1:1-3",
            "Shem MiShmuel, Shmini 1:1-5",
            "Shem MiShmuel, Miketz 1:2",
            "Shem MiShmuel, Vayigash 1:1-3",
            "Shem MiShmuel, Vayeshev 1:6",
        ]
        self.assertEqual(
            sorted(sm_refs, key=catalog.compute_sort_key),
            [
                "Shem MiShmuel, Vayeshev 1:6",
                "Shem MiShmuel, Miketz 1:2",
                "Shem MiShmuel, Vayigash 1:1-3",
                "Shem MiShmuel, Vayechi 1:1-3",
                "Shem MiShmuel, Shmini 1:1-5",
                "Shem MiShmuel, Chanukah 2",
            ],
        )

        self.assertLess(
            catalog.compute_sort_key("Esther Rabbah, Petichta 5"),
            catalog.compute_sort_key("Esther Rabbah 1:10"),
        )
        self.assertLess(
            catalog.compute_sort_key("Gevurot Hashem, Introduction to Gevurot Hashem 5"),
            catalog.compute_sort_key("Gevurot Hashem, Second Introduction to Gevurot Hashem 9"),
        )
        self.assertLess(
            catalog.compute_sort_key("Gevurot Hashem, Third Introduction to Gevurot Hashem 7"),
            catalog.compute_sort_key("Gevurot Hashem 4:3"),
        )
        self.assertLess(
            catalog.compute_sort_key("Tur, Orach Chayim 670:1"),
            catalog.compute_sort_key("Tur, Choshen Mishpat 1:1"),
        )
        self.assertLess(
            catalog.compute_sort_key("Ner Mitzvah, Volume I 8"),
            catalog.compute_sort_key("Ner Mitzvah, Volume II 2"),
        )
        self.assertLess(
            catalog.compute_sort_key("Sulam on Zohar 1:85a"),
            catalog.compute_sort_key("Sulam on Zohar 2:85a"),
        )
        self.assertLess(
            catalog.compute_sort_key("Sefat Emet, Bereshit 2"),
            catalog.compute_sort_key("Sefat Emet, Exodus 1"),
        )
        self.assertEqual(
            catalog.canonicalize_locus_ref("Shulchan Aruch, Orach Chaim 670:1"),
            "Shulchan Arukh, Orach Chayim 670:1",
        )

    def test_external_and_commentary_attribution_and_display_cleanup(self) -> None:
        self.assertEqual(
            work_matcher.resolve_external_book_meta("Otzaria:תלמוד בבלי ברכות רשי (קטע כ״א)"),
            ("rishonim", "rashi", 'רש"י', 2),
        )
        self.assertEqual(
            work_matcher.resolve_external_book_meta("Otzaria:תלמוד בבלי - קידושין - תוספות (קטע א׳)"),
            ("rishonim", "tosafot", "תוספות", 8),
        )
        self.assertEqual(
            hrr.resolve_hebrew_ref("Otzaria:תלמוד בבלי ברכות רשי (קטע כ״א)", "תלמוד בבלי ברכות רשי"),
            'רש"י על ברכות (קטע כ״א)',
        )
        self.assertEqual(
            hrr.resolve_hebrew_ref("Otzaria:תלמוד בבלי - קידושין - תוספות (קטע א׳)"),
            "תוספות על קידושין (קטע א׳)",
        )
        self.assertEqual(
            work_matcher.resolve_external_book_meta("JewishBooks:הגדה של פסח (אבני נזר)/נרצה/חד גדיא#2"),
            ("chassidus_acharonim", "avnei-nezer", "אבני נזר", 1),
        )
        mr_meta = work_matcher.resolve_external_book_meta("Otzaria:מדרש רבה חומש בראשית#2106")
        self.assertIsNotNone(mr_meta)
        if mr_meta is not None:
            self.assertEqual(mr_meta[0:2], ("midrash_aggadah", "bereshit-rabbah"))

        corp_id, _bk_slug, bk_he, _ = hrr.resolve_book_meta("Chiddushei HaRa'ah on Berakhot 30b:7", "liturgy")
        self.assertEqual(corp_id, "rishonim")
        self.assertNotEqual(bk_he, "מקור תורני")
        self.assertIn('רא"ה', bk_he)

        self.assertEqual(
            hrr.resolve_book_meta("Shemirat HaLashon, Book I, The Gate of Torah 4:2", "rishonim")[0],
            "chassidus_acharonim",
        )
        self.assertEqual(
            hrr.resolve_hebrew_ref(
                "Otzaria:אבני נזר אורח חיים#4469",
                "אבני נזר אורח חיים, פרק ח' מהלכות ביאת המקדש הלכה ז' דאם הטיב",
            ),
            "אבני נזר אורח חיים",
        )
        self.assertEqual(
            hrr.resolve_hebrew_ref("Otzaria:[יום ליבשה נהפכו מצולים] (קטע א׳)", "[יום ליבשה נהפכו מצולים]"),
            "יום ליבשה נהפכו מצולים (קטע א׳)",
        )

    def test_rebuild_sources_index_merges_spelling_variants_and_disambiguates_otzaria_chunks(self) -> None:
        shards = {
            "vayeshev-5671-01": {
                "maamar_id": "vayeshev-5671-01",
                "section_id": "vayeshev",
                "year": {"hebrew": 'תרע"א', "numeric": 5671},
                "title": {"header_he": "פרשת וישב"},
                "segments": [{"seg_index": 1, "discourse_role": "yesod"}],
                "citations": [
                    {
                        "citation_id": "cit-1",
                        "seg_index": 1,
                        "category": "midrash_aggadah",
                        "usage_role": "proof_text",
                        "sefaria_ref": "Bereishit Rabbah 1:4",
                        "sefaria_url": "https://www.sefaria.org/Bereshit_Rabbah.1.4",
                        "display_ref_he": "בראשית רבה א׳:ד׳",
                        "canonical_excerpt_he": "ששה דברים קדמו",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-2",
                        "seg_index": 1,
                        "category": "midrash_aggadah",
                        "usage_role": "proof_text",
                        "sefaria_ref": "Bereshit Rabbah 1:4",
                        "sefaria_url": "https://www.sefaria.org/Bereshit_Rabbah.1.4",
                        "display_ref_he": "בראשית רבה א׳:ד׳",
                        "canonical_excerpt_he": "ששה דברים קדמו",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_exact"},
                    },
                ],
                "parallels": [
                    {
                        "parallel_id": "par-1",
                        "seg_index": 1,
                        "sefaria_ref": "Otzaria:אבני נזר אורח חיים#4506",
                        "display_ref_he": "אבני נזר אורח חיים",
                        "target_excerpt_he": "פתילות ושמנים",
                        "relationship_type": "shared_yesod",
                        "source_provider": "otzaria",
                        "target_work": {"intellectual_stream": "sochatchov_avnei_nezer"},
                    },
                    {
                        "parallel_id": "par-2",
                        "seg_index": 1,
                        "sefaria_ref": "Otzaria:אבני נזר אורח חיים#4520",
                        "display_ref_he": "אבני נזר אורח חיים",
                        "target_excerpt_he": "מיושב קושיית התוספות",
                        "relationship_type": "shared_yesod",
                        "source_provider": "otzaria",
                        "target_work": {"intellectual_stream": "sochatchov_avnei_nezer"},
                    },
                ],
            }
        }
        src_doc = corpus_commit.rebuild_sources_index(shards)
        by_corp = {c["corpus_id"]: c for c in src_doc["corpora"]}
        br_loci = by_corp["midrash_aggadah"]["books"][0]["loci"]
        self.assertEqual(len(br_loci), 1)
        self.assertEqual(br_loci[0]["sefaria_ref"], "Bereshit Rabbah 1:4")
        self.assertEqual(len(br_loci[0]["appearances"]), 2)

        an_loci = by_corp["chassidus_acharonim"]["books"][0]["loci"]
        self.assertEqual(
            [loc["display_ref_he"] for loc in an_loci],
            ["אבני נזר אורח חיים (קטע #4506)", "אבני נזר אורח חיים (קטע #4520)"],
        )

    def test_mashal_matcher_preserves_leading_root_letters(self) -> None:
        sfinot_text = (
            "מה שהי' בימי בית שני, ובספרי רשב\"א משל לאדם שהביא שתי ספינות "
            "וקשרם בהוגנים ובעשתות ובנה עליהם פלטורין כל זמן שהספינות קשורות פלטורין קיימים"
        )
        hits_sfinot = [m["motif_id"] for m in topic_matcher.match_mashal_motifs(sfinot_text)]
        self.assertNotIn("heavenly_luminaries", hits_sfinot)

        short_noise = "משל לאדם שאמר בל תירא כי בי הדבר תלוי"
        hits_noise = [m["motif_id"] for m in topic_matcher.match_mashal_motifs(short_noise)]
        self.assertNotIn("water_fountain", hits_noise)
        self.assertNotIn("battle_guard", hits_noise)

        genuine_lum = "משל לאור השמש והלבנה המאירים ככוכבים ברקיע"
        hits_lum = [m["motif_id"] for m in topic_matcher.match_mashal_motifs(genuine_lum)]
        self.assertIn("heavenly_luminaries", hits_lum)

        compiled_king = dict(
            (mid, stem_kws) for mid, _t, _rk, _nk, stem_kws in topic_matcher._compiled_mashal_motifs()
        )["king_son"]
        self.assertIn("היכל המלך", compiled_king)
        self.assertNotIn("יכל", compiled_king["היכל המלך"])
        self.assertIn("הכל", compiled_king["היכל המלך"])

    def test_bootstrap_registry_preserves_disciple_witness_rules_and_seed_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_reg = Path(td) / "authority_cues_registry.json"
            seed_doc = {
                "schema_version": "2.0.0",
                "updated_at": "2026-12-22T00:00:00+00:00",
                "authorities": [
                    {
                        "authority_id": "rashi",
                        "category": "rishonim",
                        "aliases_he": ['רש"י', 'פרש"י'],
                        "sefaria_book_prefixes": ["Rashi on %"],
                        "status": "active",
                    }
                ],
                "candidate_cues": [],
                "disciple_witness_rules": [
                    {
                        "master_id": "harim_gur",
                        "master_he": 'חידושי הרי"ם מגור',
                        "aliases_he": ['הרי"ם'],
                        "disciple_sefaria_prefixes": ["Sefat Emet%"],
                        "attribution_markers_he": ['אא"ז'],
                    }
                ],
            }
            tmp_reg.write_text(json.dumps(seed_doc, ensure_ascii=False), encoding="utf-8")
            with (
                mock.patch.object(acs, "REGISTRY_PATH", tmp_reg),
                mock.patch.object(acs, "SOURCES_PATH", Path(td) / "nonexistent_sources.json"),
                mock.patch.object(acs, "_load_shard_docs", return_value={}),
            ):
                out = acs.bootstrap_registry()
            self.assertEqual(len(out.get("disciple_witness_rules") or []), 1)
            self.assertEqual(out["disciple_witness_rules"][0]["master_id"], "harim_gur")
            rashi_ent = next(a for a in out["authorities"] if a["authority_id"] == "rashi")
            self.assertIn('פרש"י', rashi_ent["aliases_he"])


if __name__ == "__main__":
    unittest.main()
