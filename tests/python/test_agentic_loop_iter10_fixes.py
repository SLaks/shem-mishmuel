#!/usr/bin/env python3
"""Regression tests for Note 107: Wave 10 Convergence & Sanity Review #4 Generalized Fixes."""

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
import prepare_citation_review_packets as pcrp
import shard_finalizer as sf
import source_license_resolver as slr
from smlib.adaptive_learning import AdaptiveLearningStore, make_parallel_pair_key
from smlib.corpus_quote_memory import count_predicative_quote_memory_stems
from smlib.nikud_audit import repair_contextual_morph_nikud_token


def _make_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO corpus_meta VALUES ('corpus_epoch', '1');
        CREATE TABLE segments (
            sefaria_ref TEXT PRIMARY KEY,
            book_he TEXT NOT NULL DEFAULT '',
            author_he TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            intellectual_stream TEXT NOT NULL DEFAULT '',
            stream_label_he TEXT NOT NULL DEFAULT '',
            he_text TEXT NOT NULL DEFAULT '',
            he_consonants TEXT NOT NULL DEFAULT '',
            he_ref TEXT NOT NULL DEFAULT '',
            sefaria_url TEXT NOT NULL DEFAULT '',
            word_count INTEGER NOT NULL DEFAULT 0,
            chronology_tier INTEGER NOT NULL DEFAULT 1,
            era_year INTEGER
        );
        CREATE TABLE seg_he_refs (
            sefaria_ref TEXT PRIMARY KEY,
            he_ref TEXT NOT NULL DEFAULT ''
        );
        CREATE VIRTUAL TABLE segments_fts USING fts5(
            sefaria_ref UNINDEXED,
            he_consonants
        );
        """
    )
    return conn


class TestWave10AndSanity4Fixes(unittest.TestCase):
    def test_parallel_pair_key_and_compact_store_normalize_double_pipe(self) -> None:
        self.assertEqual(
            make_parallel_pair_key("shemos-5671-01", "2||Torah Or, Terumah 80a"),
            "shemos-5671-01|Torah Or, Terumah 80a",
        )
        self.assertEqual(
            make_parallel_pair_key("shemos-5671-01", "Torah Or, Terumah 80a"),
            "shemos-5671-01|Torah Or, Terumah 80a",
        )
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore(
                lp,
                {
                    "schema_version": "1.0.0",
                    "pipelines": {
                        "parallel": {
                            "rejected_pairs": {
                                "shemos-5671-01|2||Torah Or, Terumah 80a": {
                                    "status": "promoted",
                                    "accepts": 0,
                                    "rejects": 3,
                                    "sources": ["shemos-5671-01"],
                                    "examples": [],
                                }
                            }
                        }
                    },
                },
            )
            store.compact_store(prune_singleton_observing=False)
            rej = store.doc["pipelines"]["parallel"]["rejected_pairs"]
            self.assertIn("shemos-5671-01|Torah Or, Terumah 80a", rej)
            self.assertNotIn("shemos-5671-01|2||Torah Or, Terumah 80a", rej)

    def test_persist_shard_feedback_events_covers_all_four_channels(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore(lp, {"schema_version": "1.0.0", "pipelines": {}})
            events = [
                ("witness_upgrade", "miketz-5673-01", "Otzar Midrashim 42=>Pirkei Avot 1:12", "אוהב שלום ורודף שלום"),
                (
                    "external_resolution",
                    "vayechi-5678-02",
                    'רש"י שמואל א כח:טו=>Rashi on I Samuel 28:15:1||rishonim',
                    "למה הרגזתני",
                ),
                (
                    "non_citational_prune",
                    "vayechi-5672-02",
                    "Devarim Rabbah 2:26||entity_or_quantifier_only_allusion",
                    'לי, ונראה דהנה אמרו ז"ל שהקב"ה',
                ),
                ("parallel_reject", "vayechi-5672-02", "1||Maor VaShemesh, Beshalach 3", "עיגולים ויושר"),
            ]
            cnt = sf.persist_shard_feedback_events(store, events, run_id_prefix="assemble_and_merge")
            self.assertEqual(cnt, 4)
            rej = store.doc["pipelines"]["parallel"]["rejected_pairs"]
            self.assertIn("vayechi-5672-02|Maor VaShemesh, Beshalach 3", rej)

    def test_lomdic_introducer_stripped_in_predicative_quote_memory_stems(self) -> None:
        self.assertEqual(count_predicative_quote_memory_stems('לי, ונראה דהנה אמרו ז"ל שהקב"ה'), 0)
        self.assertGreaterEqual(count_predicative_quote_memory_stems('אמרו ז"ל אוהב שלום ורודף שלום'), 3)

    def test_maharsha_parallel_prose_drift_detected_and_repaired(self) -> None:
        conn = _make_memory_db()
        doc: dict[str, Any] = {
            "maamar_id": "vayechi-5678-02",
            "section_id": "vayechi",
            "mavo": {"kushyos": []},
            "segments": [{"seg_index": 2, "source_raw": "בגמרא סנהדרין", "source_nikud": "בַּגְּמָרָא סַנְהֶדְרִין"}],
            "citations": [],
            "self_refs": [],
            "parallels": [
                {
                    "parallel_id": "par-vayechi-5678-02-02",
                    "seg_index": 2,
                    "tier": "iyun",
                    "display_ref_he": 'חידושי אגדות מהרש"א על סנהדרין צ״ז ע״ב',
                    "sefaria_ref": "Chidushei Agadot on Sanhedrin 97b:11",
                    "source_provider": "sefaria",
                    "sefaria_url": "https://www.sefaria.org/Chidushei_Agadot_on_Sanhedrin.97b.11",
                    "target_work": {"sefer_he": 'חידושי אגדות מהרש"א', "author_he": 'רבי שמואל אליעזר איידלס (מהרש"א)'},
                    "target_excerpt_he": "מלך קשה כהמן",
                    "footnote_he": 'המהר"ל מבאר את סוגיית מלך קשה כהמן.',
                    "guiding_question_he": 'כיצד מבאר המהר"ל את התעוררות התשובה?',
                }
            ],
        }
        pre_issues = pcrp.audit_shard_deterministic(doc)
        self.assertIn("parallel_author_prose_mismatch", {i.defect_class for i in pre_issues})
        sf.refresh_shard_parallels_hygiene(doc, conn.cursor(), audits_by_id={})
        self.assertIn('המהרש"א', doc["parallels"][0]["footnote_he"])
        self.assertNotIn('מהר"ל', doc["parallels"][0]["footnote_he"])
        self.assertIn('המהרש"א', doc["parallels"][0]["guiding_question_he"])
        conn.close()

    def test_yom_tov_chumash_rashi_rescue_and_construct_plural_nikud_law_n3c(self) -> None:
        # Law N3c repairs `בְּנִי אָדָם -> בְּנֵי אָדָם` and `הַיְּחִידִי סְגוּלָּה -> הַיְּחִידֵי סְגוּלָּה`
        fix_ba = repair_contextual_morph_nikud_token("בְּנִי", "בני", "חָשְׁבוּ", "אָדָם")
        self.assertIsNotNone(fix_ba)
        assert fix_ba is not None
        self.assertEqual(fix_ba[0], "בְּנֵי")

        fix_ys = repair_contextual_morph_nikud_token("הַיְּחִידִי", "היחידי", "זוּלַת", "סְגוּלָּה")
        self.assertIsNotNone(fix_ys)
        assert fix_ys is not None
        self.assertEqual(fix_ys[0], "הַיְּחִידֵי")
        self.assertIsNone(repair_contextual_morph_nikud_token("הַיְּחִידֵי", "היחידי", "זוּלַת", "סְגוּלָּה"))

        # Yom Tov (`chanukah`) Chumash-Rashi rescue upgrades Talmud Rashi to `Rashi on Genesis 12:1:1`
        conn = _make_memory_db()
        conn.execute(
            "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, he_ref, sefaria_url) VALUES (?, ?, ?, ?, ?, ?)",
            (
                "Rashi on Genesis 12:1:1",
                "rishonim",
                "לך לך – להנאתך ולטובתך ושם אעשך לגוי גדול",
                "לך לך להנאתך ולטובתך ושם אעשך לגוי גדול",
                "רש״י על בראשית י״ב:א׳:א׳",
                "https://www.sefaria.org/Rashi_on_Genesis.12.1.1",
            ),
        )
        conn.execute(
            "INSERT INTO segments_fts (rowid, sefaria_ref, he_consonants) SELECT rowid, sefaria_ref, he_consonants FROM segments"
        )
        doc_yt: dict[str, Any] = {
            "maamar_id": "chanukah-5681-08",
            "section_id": "chanukah",
            "segments": [{"seg_index": 2, "source_raw": 'כמו שאמר לך לך דמשמע להנאתך ולטובתך כברש"י'}],
            "citations": [
                {
                    "citation_id": "cit-yt-1",
                    "seg_index": 2,
                    "category": "rishonim",
                    "citation_mode": "paraphrase",
                    "display_ref_he": "רש״י על הוריות י׳ ע״ב",
                    "sefaria_ref": "Rashi on Horayot 10b:5:3",
                    "canonical_excerpt_he": "טוב לצדיקים ורע לרשעים",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_anchor": {"char_start": 9, "char_end": 35, "exact_text": "לך לך דמשמע להנאתך ולטובתך"},
                    "verification": {"status": "verified_paraphrase", "audit_id": "aud-yt-1"},
                }
            ],
        }
        self.assertTrue(ccb.enforce_primary_source_honesty(doc_yt, conn.cursor(), {}, slr.SourceLicenseResolver()))
        self.assertEqual(doc_yt["citations"][0]["sefaria_ref"], "Rashi on Genesis 12:1:1")
        conn.close()


if __name__ == "__main__":
    unittest.main()
