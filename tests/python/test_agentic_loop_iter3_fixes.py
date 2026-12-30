"""Unit and regression tests for Wave 3 / Note 99 sanity fixes and Sample 3 generalizations."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import detect_typos as dt
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
from smlib.adaptive_learning import AdaptiveLearningStore, _empty_doc
from smlib.adaptive_patterns import (
    ADDITIONS_LIST_NAME,
    get_effective_pattern_tokens,
    load_effective_pattern_set_from_disk,
    record_pattern_feedback,
)
from smlib.hebrew_norm import is_phonologically_impossible_nikud, repair_impossible_phonological_nikud
from smlib.print_parity_apparatus import apply_cross_granularity_subsumption
from smlib.works_registry import get_works_registry


class TestWave3SanityAndGeneralizations(unittest.TestCase):
    def test_otzaria_library_github_url_provider_inference(self) -> None:
        reg = get_works_registry()
        self.assertEqual(
            reg.infer_source_provider_from_url(
                None,
                "https://github.com/Otzaria/otzaria-library/blob/main/Otzaria/%D7%97%D7%A1%D7%99%D7%93%D7%95%D7%AA/a.txt",
            ),
            "otzaria",
        )
        self.assertEqual(
            reg.infer_source_provider_from_url(
                None,
                "https://raw.githubusercontent.com/sivan22/otzaria-library/main/foo.txt",
            ),
            "otzaria",
        )
        self.assertEqual(
            reg.infer_source_provider_from_url(None, "https://github.com/other-org/other-repo"),
            "sefaria",
        )

    def test_possessive_avi_geresh_not_flagged_or_kept_as_ocr_typo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "learning.json"
            store = AdaptiveLearningStore(lp, _empty_doc())
            for idx in range(4):
                store.record_observation(
                    "typo",
                    "learned_ocr_pairs",
                    "אבי'",
                    outcome="accept",
                    source_id=f"m-{idx}",
                    run_id="r1",
                    payload={"suggested_he": "אפי'"},
                )
            store.save()
            self.assertEqual(
                dt.find_geresh_ocr_swap_typos_in_text("שכל נשמה חוזרת לבית אבי' ואפו' בחו'", learning_path=lp)[0][
                    "original_he"
                ],
                "ואפו'",
            )
            found_origs = [
                t["original_he"]
                for t in dt.find_geresh_ocr_swap_typos_in_text("חיק אבי' וחילול אבי'", learning_path=lp)
            ]
            self.assertEqual(found_origs, [])

            shard_doc: dict[str, object] = {
                "maamar_id": "chanukah-5678-04",
                "segments": [
                    {
                        "seg_index": 4,
                        "source_raw": "חילול אבי'",
                        "typos": [
                            {
                                "char_start": 6,
                                "char_end": 10,
                                "original_he": "אבי׳",
                                "suggested_he": "אפי׳",
                                "kind": "ocr_letter_swap",
                            }
                        ],
                    }
                ],
            }
            removed = dt.prune_false_positive_typos_in_shard(shard_doc, learning_path=lp)
            self.assertEqual(removed, 1)
            self.assertNotIn("typos", shard_doc["segments"][0])  # type: ignore[index]

    def test_adaptive_mutation_seq_invalidates_snapshot_cache_in_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "learning.json"
            store = AdaptiveLearningStore(lp, _empty_doc())
            store.save()
            from smlib import adaptive_learning as al_mod

            # Prime snapshot cache via cached store
            s_cached = al_mod.get_cached_learning_store(lp)
            base_set = load_effective_pattern_set_from_disk("valid_hebrew_non_typo_words_he", learning_path=lp)
            self.assertNotIn("בדיקהחדשה", base_set)
            s_cached.pin("pattern_registry", ADDITIONS_LIST_NAME, "valid_hebrew_non_typo_words_he::בדיקהחדשה")
            updated_set = load_effective_pattern_set_from_disk("valid_hebrew_non_typo_words_he", learning_path=lp)
            self.assertIn("בדיקהחדשה", updated_set)
            self.assertIn("בדיקהחדשה", get_effective_pattern_tokens("valid_hebrew_non_typo_words_he", s_cached))
            _ = record_pattern_feedback

    def test_duplicate_cluster_combining_marks_and_hiphil_sibilant_dagesh(self) -> None:
        # CCC order (`נ` + `\u05b6` + `\u05bc`) must not gain a second dagesh, and existing doubled dagesh must collapse
        ccc_nefesh = "ה\u05b7נ\u05b6\u05bcפ\u05b6ש\u05c1"
        self.assertIsNone(is_phonologically_impossible_nikud(ccc_nefesh))
        self.assertEqual(repair_impossible_phonological_nikud(ccc_nefesh).count("\u05bc"), 1)

        doubled_dibur = "ה\u05b7ד\u05bc\u05b4\u05bcיב\u05bcו\u05bcר"
        self.assertEqual(is_phonologically_impossible_nikud(doubled_dibur), "duplicate_combining_mark")
        repaired_dibur = repair_impossible_phonological_nikud(doubled_dibur)
        self.assertIsNone(is_phonologically_impossible_nikud(repaired_dibur))
        self.assertEqual(repaired_dibur, "ה\u05b7ד\u05bc\u05b4יב\u05bcו\u05bcר")

        # Hiphil sibilant infinitive loses spurious dagesh, whereas definite nouns retain mandatory dagesh forte
        self.assertEqual(is_phonologically_impossible_nikud("לְהַשְּׁמִיד"), "hiphil_infinitive_sibilant_dagesh")
        self.assertEqual(repair_impossible_phonological_nikud("לְהַשְּׁמִיד"), "לְהַשְׁמִיד")
        self.assertEqual(repair_impossible_phonological_nikud("לְהַשְּׁגִּיחַ"), "לְהַשְׁגִּיחַ")
        self.assertIsNone(is_phonologically_impossible_nikud("הַזְּמַן"))
        self.assertEqual(repair_impossible_phonological_nikud("לְהַסְּעוּדָה"), "לְהַסְּעוּדָה")

    def test_construct_before_divine_name_and_two_token_plural_ut_window(self) -> None:
        raw_words = ["מוּשְׁלָךְ", "מֵאֵת", "פָּנַי", "ה'", "וּבְחִינוֹת", "רַבּוֹת", "וְחִיצוֹנִיּוּת"]
        choices = list(raw_words)
        tags = ["dicta"] * len(raw_words)
        opts = [[] for _ in raw_words]
        rnh.apply_collocation_guardrails(
            ["מושלך", "מאת", "פני", "ה'", "ובחינות", "רבות", "וחיצוניות"],
            opts,
            choices,
            tags,
        )
        self.assertEqual(choices[2], "פְּנֵי")
        self.assertEqual(choices[6], "וְחִיצוֹנִיּוֹת")

    def test_rashei_tevos_david_hamelech_zatzal_and_parsha_chapter_verse(self) -> None:
        rts = rtr.extract_rashei_tevos('הוא דהמע"ה ואבי אדמו"ר זצללה"ה שפירש"י יתרו י"ח יוד', contextual_overrides={})
        by_abbr = {row["abbr"]: row["expanded_he"] for row in rts}
        self.assertEqual(by_abbr.get('דהמע"ה'), "דוד המלך עליו השלום")
        self.assertEqual(by_abbr.get('זצללה"ה'), "זכר צדיק לברכה לחיי העולם הבא")
        self.assertNotIn('י"ח', by_abbr)

    def test_citation_chain_chronology_honorific_pruning_and_intersection_rescue(self) -> None:
        # 1. Vague collective Acharon (`Be'er Mayim Chaim`, 1815) must never wrap earlier `Shelah` (1620) as `cited_via`
        seg_raw = "וידוע במקובלים שיוסף נקרא ואו זעירא"
        outer_bmc: dict[str, object] = {
            "citation_id": "cit-vag-1",
            "sefaria_ref": "Be'er Mayim Chaim, Genesis 45:3:1",
            "category": "acharonim_chassidus",
            "source_text_available": True,
            "source_anchor": {"char_start": 0, "char_end": len(seg_raw), "exact_text": seg_raw},
        }
        inner_shelah: dict[str, object] = {
            "citation_id": "cit-vag-2",
            "sefaria_ref": "Shenei Luchot HaBerit, Torah Shebikhtav, Vayeshev, Torah Ohr 7",
            "category": "acharonim_chassidus",
            "source_text_available": True,
            "source_anchor": {"char_start": 6, "char_end": len(seg_raw), "exact_text": seg_raw[6:]},
        }
        self.assertFalse(ccb._are_chained_outer_inner(outer_bmc, inner_shelah, seg_raw, [outer_bmc, inner_shelah]))

        # 2. Honorific-only `cit-mem-*` (`מרע"ה -> Shemot Rabbah 2:2`) and 2-word stock idioms (`מה עשה`) are pruned
        doc_inv: dict[str, object] = {
            "maamar_id": "test-5680-01",
            "mavo": {
                "opening_anchor": {
                    "sefaria_ref": "Shabbat 21b:11",
                    "display_ref_he": "שבת כ״א ע״ב",
                    "anchor_text_he": "מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון",
                }
            },
            "segments": [{"seg_index": 1, "source_raw": 'שהתפלל מרע"ה מה עשה'}],
            "citations": [
                {
                    "citation_id": "cit-open",
                    "seg_index": 1,
                    "sefaria_ref": "Shabbat 21b:10",
                    "display_ref_he": "שבת כ״א ע״ב:י׳",
                    "category": "bavli",
                    "source_text_available": True,
                    "canonical_excerpt_he": "מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון דלא למספד בהון",
                    "source_anchor": {"char_start": 0, "char_end": 6, "exact_text": "שהתפלל"},
                },
                {
                    "citation_id": "cit-mem-hon",
                    "seg_index": 1,
                    "sefaria_ref": "Shemot Rabbah 2:2",
                    "category": "midrash_aggadah",
                    "source_text_available": True,
                    "source_anchor": {"char_start": 7, "char_end": 12, "exact_text": 'מרע"ה'},
                },
                {
                    "citation_id": "cit-iv-stock",
                    "seg_index": 1,
                    "sefaria_ref": "Deuteronomy 29:23",
                    "category": "tanach",
                    "source_text_available": True,
                    "source_anchor": {"char_start": 13, "char_end": 19, "exact_text": "מה עשה"},
                    "verification": {"accuracy_scores": {"action_flags": ["HIGH_DISPERSION_STOCK_IDIOM"]}},
                },
            ],
        }
        audits: dict[str, dict[str, object]] = {}
        self.assertTrue(ccb.sync_shard_citation_invariants(doc_inv, audits))
        kept_ids = [c["citation_id"] for c in doc_inv["citations"]]  # type: ignore[index]
        self.assertEqual(kept_ids, ["cit-open"])
        self.assertEqual(doc_inv["mavo"]["opening_anchor"]["sefaria_ref"], "Shabbat 21b:10")  # type: ignore[index]

        # 3. Cross-segment `ayen_od` quote-only parallel subsumption
        cits_q: list[dict[str, object]] = [
            {
                "seg_index": 2,
                "sefaria_ref": "Bereshit Rabbah 89:6",
                "canonical_excerpt_he": "שבע פרות הטובות שבע בנות אתה מוליד שבע פרות הרעות שבע בנות אתה קובר",
            }
        ]
        pars_q: list[dict[str, object]] = [
            {
                "parallel_id": "par-echo",
                "seg_index": 8,
                "tier": "ayen_od",
                "sefaria_ref": "Rashi on Genesis 41:8:3",
                "target_excerpt_he": "שבע פרות הטובות שבע בנות אתה מוליד שבע פרות הרעות שבע בנות אתה קובר",
                "footnote_he": "רש״י מביא את המדרש.",
            }
        ]
        self.assertEqual(apply_cross_granularity_subsumption(pars_q, cits_q, []), [])

        # 4. Intersection-guided primary rescue upgrades Abarbanel -> Ezekiel 23:20 despite swallowed author framing words
        con = sqlite3.connect(":memory:")
        cur = con.cursor()
        cur.execute(
            "CREATE TABLE segments (sefaria_ref TEXT, sefaria_url TEXT, category TEXT, he_text TEXT, he_consonants TEXT, he_ref TEXT)"
        )
        cur.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT, he_ref TEXT)")
        cur.execute(
            "CREATE VIRTUAL TABLE segments_fts USING fts5(he_consonants, content='segments', content_rowid='rowid')"
        )
        cur.execute(
            "INSERT INTO segments VALUES ('Ezekiel 23:20', 'https://www.sefaria.org/Ezekiel.23.20', 'tanach', "
            "'אֲשֶׁר בְּשַׂר חֲמוֹרִים בְּשָׂרָם וְזִרְמַת סוּסִים זִרְמָתָם', 'אשר בשר חמורים בשרם וזרמת סוסים זרמתם', 'יחזקאל כ״ג:כ׳')"
        )
        cur.execute("INSERT INTO segments_fts(segments_fts) VALUES('rebuild')")
        doc_res: dict[str, object] = {
            "maamar_id": "shemos-5674-02",
            "section_id": "shemos",
            "segments": [{"seg_index": 1, "source_raw": "להם נגד כח מצרים אשר בשר חמורים בשרם וזה נשאר גם"}],
            "citations": [
                {
                    "citation_id": "cit-1",
                    "seg_index": 1,
                    "sefaria_ref": "Abarbanel on Ezekiel 16:23:1",
                    "display_ref_he": "אברבנאל על יחזקאל ט״ז:כ״ג",
                    "category": "rishonim",
                    "citation_mode": "direct_quote",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "canonical_excerpt_he": "כמו שנאמר אשר בשר חמורים בשרם וזרמת סוסים זרמתם",
                    "source_anchor": {
                        "char_start": 0,
                        "char_end": 48,
                        "exact_text": "להם נגד כח מצרים אשר בשר חמורים בשרם וזה נשאר גם",
                    },
                    "verification": {"status": "verified_exact"},
                }
            ],
        }
        self.assertTrue(ccb.enforce_primary_source_honesty(doc_res, cur, {}, None))
        self.assertEqual(doc_res["citations"][0]["sefaria_ref"], "Ezekiel 23:20")  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
