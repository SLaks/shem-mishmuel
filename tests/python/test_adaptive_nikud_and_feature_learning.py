#!/usr/bin/env python3
"""Regression tests for Note 110: Closed-Loop Adaptive Nikud Collocations & Adaptive Feature Generalization."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
from shard_finalizer import persist_shard_feedback_events
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    clear_learning_store_cache,
    load_nikud_rule_excluded_stems,
    mine_authority_grounded_nikud_collocations,
)
from smlib.adaptive_patterns import record_pattern_feedback
from smlib.hebrew_norm import point_proclitic_prefix
from smlib.hebrew_text import canonicalize_pointed_hebrew_key, normalize_pointed_hebrew_surface
from smlib.nikud_audit import repair_contextual_morph_nikud_token
import source_license_resolver as slr
import temporal_selfref_resolver as tsr


class TestAdaptiveNikudAndFeatureLearning(unittest.TestCase):
    def test_closed_loop_nikud_collocation_mining_proclitic_projection_and_unigram_canonical(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            shards = [
                {
                    "maamar_id": "chanukah-5674-01",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": "כדאיתא באבן עזרא וגם אבן יקרה ובהפטרה של שבת",
                            "source_nikud": "כִּדְאִיתָא בְּאִבְן עֶזְרָא וְגַם אֶבֶן יְקָרָה וּבַהַפְטָרָה שֶׁל שַׁבָּת",
                        }
                    ],
                },
                {
                    "maamar_id": "shemos-5675-01",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": "וכתב אבן עזרא על אבן הספיר",
                            "source_nikud": "וְכָתַב אִבְן עֶזְרָא עַל אֶבֶן הַסַּפִּיר",
                        }
                    ],
                },
            ]
            res = mine_authority_grounded_nikud_collocations(shards, store, sqlite_path=Path(td) / "none.sqlite")
            self.assertGreaterEqual(res["collocation_rules_promoted"], 1)

            # Seed a promoted >=5-letter non-homograph unigram canonical (`בהפטרה -> בַּהַפְטָרָה`)
            store.pin(
                "nikud",
                "learned_unigram_canonicals",
                "בהפטרה=>בַּהַפְטָרָה",
                payload={"core_cons": "בהפטרה", "target_pointed": "בַּהַפְטָרָה"},
            )
            store.save()

            empty_rules_p = Path(td) / "empty_rules.json"
            empty_rules_p.write_text('{"schema_version": "1.0.0", "rules": []}', encoding="utf-8")

            # Learned homograph stem `אבן` must automatically join excluded stems even with zero static seed rules
            excl = load_nikud_rule_excluded_stems(empty_rules_p, learning_path=lp)
            self.assertIn("אבן", excl)

            # Apply collocation guardrails using ONLY adaptively learned rules (zero static seed rules)
            raw_words = ["וכמו", "באבן", "עזרא", "בהפטרה"]
            choices = ["וּכְמוֹ", "בְּאֶבֶן", "עֶזְרָא", "בְּהַפְּטוּרָה"]
            tags = ["dicta", "dicta", "dicta", "dicta"]
            all_opts: list[list[str]] = [[], [], [], []]
            rnh._LEARNED_NIKUD_CACHE.clear()
            eff_rules = rnh.load_effective_rabbinic_nikud_rules(empty_rules_p, learning_path=lp)
            rnh.apply_collocation_guardrails(raw_words, all_opts, choices, tags, rules=eff_rules, learning_path=lp)
            self.assertEqual(canonicalize_pointed_hebrew_key(choices[1]), canonicalize_pointed_hebrew_key("בְּאִבְן"))
            self.assertEqual(canonicalize_pointed_hebrew_key(choices[3]), canonicalize_pointed_hebrew_key("בַּהַפְטָרָה"))
            self.assertEqual(tags[3], "colloc_learned_unigram_canonical")
            self.assertEqual(normalize_pointed_hebrew_surface("נִמְתָּחִין"), "נִמְתָּחִין")
            self.assertEqual(point_proclitic_prefix("ו", "הֲיִתָּכֵן"), "וַהֲיִתָּכֵן")
            self.assertEqual(point_proclitic_prefix("ו", "יְרוּשָׁלַיִם"), "וִירוּשָׁלַיִם")
            # Finite שֶׁ- complementizer after בשביל must preserve 3cp -וּ (`בשביל שהתגברו עליהם`), while bare `בשביל התגברו` repairs to -וֹ
            self.assertIsNone(
                repair_contextual_morph_nikud_token("שֶׁהִתְגַּבְּרוּ", "שהתגברו", "בשביל", "עליהם", learning_path=lp)
            )
            self.assertIsNotNone(
                repair_contextual_morph_nikud_token("הִתְגַּבְּרוּ", "התגברו", "בשביל", "עליהם", learning_path=lp)
            )

    def test_universal_chapter_refrain_homonymous_title_prior_and_phrase_scoped_external_learning(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.executescript(
            """
            CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO corpus_meta VALUES ('corpus_epoch', '1');
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                category TEXT NOT NULL DEFAULT '',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                he_ref TEXT NOT NULL DEFAULT '',
                sefaria_url TEXT NOT NULL DEFAULT '',
                chronology_tier INTEGER NOT NULL DEFAULT 2
            );
            CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT NOT NULL DEFAULT '');
            CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants);
            """
        )
        conn.executemany(
            "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, he_ref, sefaria_url, chronology_tier) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "Psalms 148:1",
                    "tanach",
                    "הַלְלוּיָהּ הַלְלוּ אֶת ה' מִן הַשָּׁמַיִם",
                    "הללויה הללו את ה מן השמים",
                    "תהלים קמ״ח:א׳",
                    "",
                    1,
                ),
                (
                    "Psalms 148:2",
                    "tanach",
                    "הַלְלוּהוּ כָל מַלְאָכָיו הַלְלוּהוּ כָּל צְבָאָיו",
                    "הללוהו כל מלאכיו הללוהו כל צבאיו",
                    "תהלים קמ״ח:ב׳",
                    "",
                    1,
                ),
                (
                    "Psalms 148:3",
                    "tanach",
                    "הַלְלוּהוּ שֶׁמֶשׁ וְיָרֵחַ הַלְלוּהוּ כָּל כּוֹכְבֵי אוֹר",
                    "הללוהו שמש וירח הללוהו כל כוכבי אור",
                    "תהלים קמ״ח:ג׳",
                    "",
                    1,
                ),
                (
                    "Psalms 148:4",
                    "tanach",
                    "הַלְלוּהוּ שְׁמֵי הַשָּׁמָיִם וְהַמַּיִם אֲשֶׁר מֵעַל הַשָּׁמָיִם",
                    "הללוהו שמי השמים והמים אשר מעל השמים",
                    "תהלים קמ״ח:ד׳",
                    "",
                    1,
                ),
                (
                    "Job 33:30",
                    "tanach",
                    "לְהָשִׁיב נַפְשׁוֹ מִנִּי שָׁחַת לֵאוֹר בְּאוֹר הַחַיִּים",
                    "להשיב נפשו מני שחת לאור באור החיים",
                    "איוב ל״ג:ל׳",
                    "",
                    1,
                ),
            ],
        )
        conn.execute(
            "INSERT INTO segments_fts (rowid, sefaria_ref, he_consonants) SELECT rowid, sefaria_ref, he_consonants FROM segments"
        )

        doc: dict[str, Any] = {
            "maamar_id": "chanukah-5674-05",
            "section_id": "chanukah",
            "segments": [
                {"seg_index": 1, "source_raw": "כתיב הללוהו שמש וירח הללוהו כל כוכבי אור וכתיב לאור באור החיים"}
            ],
            "citations": [
                {
                    "citation_id": "c-refrain",
                    "seg_index": 1,
                    "category": "tanach",
                    "citation_mode": "direct_quote",
                    "display_ref_he": "תהלים קמ״ח:א׳",
                    "sefaria_ref": "Psalms 148:1",
                    "canonical_excerpt_he": "הַלְלוּיָהּ הַלְלוּ אֶת ה' מִן הַשָּׁמַיִם",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_anchor": {
                        "char_start": 5,
                        "char_end": 40,
                        "exact_text": "הללוהו שמש וירח הללוהו כל כוכבי אור",
                    },
                    "verification": {"status": "verified_exact", "audit_id": "a1"},
                },
                {
                    "citation_id": "c-hom",
                    "seg_index": 1,
                    "category": "early_acharonim",
                    "citation_mode": "direct_quote",
                    "display_ref_he": "אור החיים על בראשית א׳:א׳",
                    "sefaria_ref": "Or HaChaim on Genesis 1:1:1",
                    "canonical_excerpt_he": "בראשית ברא אלהים את השמים ואת הארץ באור החיים",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_anchor": {"char_start": 47, "char_end": 62, "exact_text": "לאור באור החיים"},
                    "verification": {"status": "verified_exact", "audit_id": "a2"},
                },
            ],
        }
        self.assertTrue(ccb.enforce_primary_source_honesty(doc, conn.cursor(), {}, slr.SourceLicenseResolver()))
        self.assertEqual(doc["citations"][0]["sefaria_ref"], "Psalms 148:3")
        self.assertEqual(doc["citations"][1]["sefaria_ref"], "Job 33:30")
        conn.close()

    def test_closed_loop_feedback_persistence_for_work_level_external_selfref_and_rt_prior(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)

            # 1. Work-level External:<Commentator> + phrase_sig feedback persistence
            events = [
                (
                    "external_resolution",
                    "shemos-5677-01",
                    "רש״י על שמות=>Rashi on Exodus 1:1:1||rishonim",
                    "להודיע חיבתן של ישראל",
                ),
                (
                    "external_resolution",
                    "shemos-5679-02",
                    "רש״י על שמות=>Rashi on Exodus 1:1:1||rishonim",
                    "להודיע חיבתן של ישראל",
                ),
                ("selfref_reject", "shemos-5675-02", "1||vayigash-5675-01||torah_parsha_mention", "בפ' ויגש"),
                ("selfref_reject", "shemos-5683-02", "2||vayigash-5683-01||torah_parsha_mention", "בפ' ויגש"),
            ]
            rec_n = persist_shard_feedback_events(store, events, run_id_prefix="test_n110")
            self.assertEqual(rec_n, 4)
            sig = store._normalize_phrase_sig("להודיע חיבתן של ישראל")
            learned_ext = store.lookup_learned_external_resolution(f"רש״י על שמות || {sig}")
            self.assertIsNotNone(learned_ext)
            assert learned_ext is not None
            self.assertEqual(learned_ext.sefaria_ref, "Rashi on Exodus 1:1:1")

            # 2. Adaptive selfref discourse cue addition rescues a novel authorial verb
            record_pattern_feedback(
                store,
                pattern_id="selfref_authorial_discourse_cues_he",
                tokens=("רמזנו",),
                action="add",
                source_id="m1",
                run_id="r1",
            )
            record_pattern_feedback(
                store,
                pattern_id="selfref_authorial_discourse_cues_he",
                tokens=("רמזנו",),
                action="add",
                source_id="m2",
                run_id="r2",
            )
            store.save()

            doc_sr: dict[str, Any] = {
                "maamar_id": "shemos-5676-01",
                "segments": [{"seg_index": 1, "source_raw": "וכמו שרמזנו בפ' וישב בענין זה"}],
                "self_refs": [
                    {
                        "self_ref_id": "sr-1",
                        "seg_index": 1,
                        "target_maamar_id": "vayeshev-5676-01",
                        "target_seg_index": 1,
                        "source_anchor": {"char_start": 12, "char_end": 20, "exact_text": "בפ' וישב"},
                    }
                ],
            }
            self.assertFalse(tsr.sanitize_shard_self_refs(doc_sr, learning_path=lp))
            self.assertEqual(len(doc_sr["self_refs"]), 1)

            # 3. Adaptive RT contextual prior for ס"ה overrides default when promoted
            store.record_rt_context_feedback(
                "rt_sh_1",
                [
                    {
                        "abbr": 'ס"ה',
                        "expanded_he": 'ששים וחמשה (ס"ה)',
                        "prev_tok": "בצירוף",
                        "next_tok": "תיבות",
                        "accepted": True,
                        "maamar_id": "m1",
                    },
                    {
                        "abbr": 'ס"ה',
                        "expanded_he": 'ששים וחמשה (ס"ה)',
                        "prev_tok": "בצירוף",
                        "next_tok": "תיבות",
                        "accepted": True,
                        "maamar_id": "m2",
                    },
                ],
            )
            store.save()
            clear_learning_store_cache()
            raw_rt = 'בצירוף ס"ה תיבות'
            exp_sh, _, method_sh = rtr.resolve_gershayim_token(raw_rt, 7, 10, 'ס"ה', learning_path=lp)
            self.assertEqual(exp_sh, 'ששים וחמשה (ס"ה)')
            self.assertEqual(method_sh, "adaptive_rt_context_prior")


if __name__ == "__main__":
    unittest.main()
