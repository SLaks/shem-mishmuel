#!/usr/bin/env python3
"""Regression tests for Note 109: Wave 12 Convergence, Sanity Review #5 & Zero-P1 Generalized Fixes."""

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
import citation_highlighter as ch
import prepare_citation_review_packets as pcrp
import rashei_tevos_resolver as rtr
from shard_finalizer import strip_printer_colophon_segments
from smlib.adaptive_learning import AdaptiveLearningStore, check_channel_precision_red_flags
from smlib.corpus_quote_memory import count_predicative_quote_memory_stems
from smlib.hebrew_norm import is_phonologically_impossible_nikud, repair_impossible_phonological_nikud
from smlib.nikud_audit import repair_contextual_morph_nikud_token
import source_license_resolver as slr
import temporal_selfref_resolver as tsr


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
            chronology_tier INTEGER NOT NULL DEFAULT 2,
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


class TestWave12AndSanity5Fixes(unittest.TestCase):
    def test_honorific_only_span_veto_and_two_lemma_compressed_quote(self) -> None:
        # Honorific-only «הקדוש ברוך הוא» span must be vetoed so real proof clause or [] is returned
        ex_hon = (
            "בשעה שברא הקדוש ברוך הוא את העולם היה מרחיב והולך כשתי פקעיות של שתי "
            "עד שגער בו הקדוש ברוך הוא והעמידו שנאמר עמודי שמים ירופפו"
        )
        spans_hon_only = ch.find_quoted_spans(
            excerpt="אמר רבי יוחנן אין הקדוש ברוך הוא מקפח שכר כל בריה בעולם הזה ובעולם הבא לעולם ועד",
            anchor_text="נגד הקדוש ברוך הוא",
            citation_mode="direct_quote",
        )
        self.assertEqual(spans_hon_only, [])

        spans_real = ch.find_quoted_spans(
            excerpt=ex_hon,
            anchor_text="עד שגער בו הקדוש ברוך הוא והעמידו",
            citation_mode="direct_quote",
        )
        self.assertTrue(spans_real)
        self.assertIn("גער", ex_hon[spans_real[0][0] : spans_real[0][1]])

        # 2-lemma compressed direct quote ('האספו הטהרו' in Bereshit Rabbah 98:2)
        ex_br98 = (
            "ויאמר האספו מארץ מצרים והקבצו לרעמסס ואמר רבי אחא הטהרו כמה דאת אמר ויאספו את כל העם "
            "ויתקדשו ויתטהרו לפני מתן תורה במדבר סיני"
        )
        spans_2lem = ch.find_quoted_spans(
            excerpt=ex_br98,
            anchor_text="האספו הטהרו",
            citation_mode="direct_quote",
        )
        self.assertEqual(len(spans_2lem), 2)
        self.assertEqual(ex_br98[spans_2lem[0][0] : spans_2lem[0][1]], "האספו")
        self.assertEqual(ex_br98[spans_2lem[1][0] : spans_2lem[1][1]], "הטהרו")

    def test_psalms_136_refrain_rescue_and_meta_free_commentator_lookup(self) -> None:
        conn = _make_memory_db()
        rows = [
            (
                "Psalms 136:24",
                "tanach",
                "וַיִּפְרְקֵנוּ מִצָּרֵינוּ כִּי לְעוֹלָם חַסְדּוֹ",
                "ויפרקנו מצרינו כי לעולם חסדו",
                "תהלים קל״ו:כ״ד",
                "https://www.sefaria.org/Psalms.136.24",
                1,
            ),
            (
                "Psalms 136:25",
                "tanach",
                "נֹתֵן לֶחֶם לְכׇל בָּשָׂר כִּי לְעוֹלָם חַסְדּוֹ",
                "נתן לחם לכל בשר כי לעולם חסדו",
                "תהלים קל״ו:כ״ה",
                "https://www.sefaria.org/Psalms.136.25",
                1,
            ),
            (
                "Rashi on Song of Songs 1:2:1",
                "rishonim",
                "ישקני מנשיקות פיהו – שישראל מצפין שלעתיד יתגלה להם טעמי ורזי תורה",
                "ישקני מנשיקות פיהו שישראל מצפין שלעתיד יתגלה להם טעמי ורזי תורה",
                "רש״י על שיר השירים א׳:ב׳:א׳",
                "https://www.sefaria.org/Rashi_on_Song_of_Songs.1.2.1",
                3,
            ),
        ]
        conn.executemany(
            "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, he_ref, sefaria_url, chronology_tier) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.execute(
            "INSERT INTO segments_fts (rowid, sefaria_ref, he_consonants) SELECT rowid, sefaria_ref, he_consonants FROM segments"
        )
        doc: dict[str, Any] = {
            "maamar_id": "vayechi-5675-04",
            "section_id": "vayechi",
            "segments": [
                {
                    "seg_index": 6,
                    "source_raw": 'כתיב נותן לחם לכל בשר כי לעולם חסדו וכן ברש"י שיר השירים שישראל מצפין שלעתיד יתגלה להם טעמי ורזי תורה',
                }
            ],
            "citations": [
                {
                    "citation_id": "c-p136",
                    "seg_index": 6,
                    "category": "tanach",
                    "citation_mode": "direct_quote",
                    "display_ref_he": "תהלים קל״ו:כ״ד",
                    "sefaria_ref": "Psalms 136:24",
                    "canonical_excerpt_he": "וַיִּפְרְקֵנוּ מִצָּרֵינוּ כִּי לְעוֹלָם חַסְדּוֹ",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_anchor": {"char_start": 5, "char_end": 35, "exact_text": "נותן לחם לכל בשר כי לעולם חסדו"},
                    "verification": {"status": "verified_exact", "audit_id": "a-1"},
                },
                {
                    "citation_id": "c-rashi",
                    "seg_index": 6,
                    "category": "rishonim",
                    "citation_mode": "paraphrase",
                    "display_ref_he": "רש״י על שיר השירים",
                    "sefaria_ref": "External:רש״י על שיר השירים",
                    "canonical_excerpt_he": "",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                    "unresolved_source_id": "unres-r1",
                    "source_anchor": {
                        "char_start": 57,
                        "char_end": 101,
                        "exact_text": "שישראל מצפין שלעתיד יתגלה להם טעמי ורזי תורה",
                    },
                    "verification": {"status": "unconfirmed_marked_circle", "audit_id": "a-2"},
                },
            ],
        }
        self.assertTrue(ccb.enforce_primary_source_honesty(doc, conn.cursor(), {}, slr.SourceLicenseResolver()))
        self.assertEqual(doc["citations"][0]["sefaria_ref"], "Psalms 136:25")
        self.assertEqual(doc["citations"][1]["sefaria_ref"], "Rashi on Song of Songs 1:2:1")
        self.assertTrue(doc["citations"][1]["source_text_available"])
        conn.close()

    def test_selfref_parsha_and_future_year_guards_and_rt_sach_hakol(self) -> None:
        doc_sr: dict[str, Any] = {
            "maamar_id": "shemos-5675-02",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": "אחר שכבר הזכירן בפ' ויגש וכמו שהגדנו בפ' וישב בזה",
                }
            ],
            "self_refs": [
                {
                    "self_ref_id": "sr-torah-parsha",
                    "seg_index": 1,
                    "target_maamar_id": "vayigash-5675-01",
                    "target_seg_index": 1,
                    "source_anchor": {"char_start": 16, "char_end": 24, "exact_text": "בפ' ויגש"},
                },
                {
                    "self_ref_id": "sr-future-year",
                    "seg_index": 1,
                    "target_maamar_id": "vayeshev-5678-01",
                    "target_seg_index": 1,
                    "source_anchor": {"char_start": 37, "char_end": 45, "exact_text": "בפ' וישב"},
                },
                {
                    "self_ref_id": "sr-valid-authorial",
                    "seg_index": 1,
                    "target_maamar_id": "vayeshev-5675-01",
                    "target_seg_index": 1,
                    "source_anchor": {"char_start": 37, "char_end": 45, "exact_text": "בפ' וישב"},
                },
            ],
        }
        self.assertTrue(tsr.sanitize_shard_self_refs(doc_sr))
        self.assertEqual([s["self_ref_id"] for s in doc_sr["self_refs"]], ["sr-valid-authorial"])

        # Contextual ס"ה: 'דס"ה יש רפ"ח' -> 'דסך הכל', 'היכל במספר ס"ה' -> 'ששים וחמשה (ס"ה)', 'ושס"ה מצות' -> 365
        rts_total = rtr.extract_rashei_tevos(
            'כנודע דס"ה יש רפ"ח נצוצין', maamar_id="t", seg_index=1, contextual_overrides={}
        )
        sh_map = {r["abbr"]: r["expanded_he"] for r in rts_total}
        self.assertEqual(sh_map.get('דס"ה'), "דסך הכל")

        rts_gem = rtr.extract_rashei_tevos(
            'והיכל במספר ס"ה כמספר אדנות ושס"ה מצות', maamar_id="t", seg_index=1, contextual_overrides={}
        )
        gem_map = {r["abbr"]: r["expanded_he"] for r in rts_gem}
        self.assertIn("ששים וחמשה", str(gem_map.get('ס"ה')))
        self.assertEqual(gem_map.get('ושס"ה'), "ושלוש מאות וששים וחמשה")

    def test_colophon_strip_nikud_guards_and_adaptive_bucket_precision(self) -> None:
        doc_col: dict[str, Any] = {
            "maamar_id": "vayechi-5684-02",
            "mavo": {"kushyos": [{"kushya_id": "k1", "resolved_in_segs": [3, 4]}]},
            "segments": [
                {"seg_index": 3, "source_raw": "אמן כן יהי רצון"},
                {"seg_index": 4, "source_raw": "מסודר בדפוסו של ר׳ חנוך העניך פאלמאן, בפיעטרקוב."},
            ],
            "citations": [],
            "parallels": [],
            "self_refs": [],
        }
        self.assertTrue(strip_printer_colophon_segments(doc_col))
        self.assertEqual(len(doc_col["segments"]), 1)
        self.assertEqual(doc_col["mavo"]["kushyos"][0]["resolved_in_segs"], [3])

        # Word-final shin dagesh detection + repair
        self.assertEqual(is_phonologically_impossible_nikud("שֶׁיֵּשּׁ"), "word_final_shin_dagesh")
        self.assertEqual(repair_impossible_phonological_nikud("שֶׁיֵּשּׁ"), "שֶׁיֵּשׁ")

        # Law N8c genitive-noun guard ('מצות עריות' / 'מצות הבריות' stays singular construct מִצְוַת)
        self.assertIsNone(repair_contextual_morph_nikud_token("מִצְוַת", "מצות", "גֶּדֶר", "עֲרָיוֹת"))
        self.assertIsNone(repair_contextual_morph_nikud_token("מִצְוַת", "מצות", "כְּבוֹד", "הַבְּרִיּוֹת"))

        # Non-citational entity/quantifier stems
        self.assertEqual(count_predicative_quote_memory_stems("וזה הי' כל עבודת האבות עד מרע\"ה"), 0)
        self.assertEqual(count_predicative_quote_memory_stems("הארבע מאות שנה"), 0)

        # Conceptual paraphrase vs missing_long_quote_spans check
        doc_pcrp: dict[str, Any] = {
            "maamar_id": "miketz-5672-03",
            "section_id": "miketz",
            "mavo": {"kushyos": []},
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": "ובזה הוא זז מות כל ענין מיתה",
                    "source_nikud": "וּבָזֶה הוּא זָז מָוֶת כׇּל עִנְיַן מִיתָה",
                }
            ],
            "citations": [
                {
                    "citation_id": "c-par",
                    "seg_index": 1,
                    "category": "zohar_kabbalah",
                    "citation_mode": "paraphrase",
                    "display_ref_he": "שער הגלגולים ל״א:י״ז",
                    "sefaria_ref": "Sha'ar HaGilgulim 31:17",
                    "canonical_excerpt_he": " ".join(
                        ["אדם הראשון נסתלקה ממנו זיהרא עילאה ובזה נתקיים כי ביום אכלך ממנו מות תמות"] * 2
                    ),
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "quote_spans": [],
                    "source_anchor": {"char_start": 0, "char_end": 28, "exact_text": "ובזה הוא זז מות כל ענין מיתה"},
                    "verification": {"status": "verified_paraphrase", "audit_id": "a-p"},
                }
            ],
            "parallels": [],
            "self_refs": [],
        }
        issues = pcrp.audit_shard_deterministic(doc_pcrp)
        self.assertFalse(any(i.defect_class == "missing_long_quote_spans" for i in issues))

        # Direction-aware bucket red-flag check using entry_effective_rate
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            store.doc["pipelines"]["typo"]["known_good_words"]["שלום"] = {
                "status": "promoted",
                "accepts": 2,
                "rejects": 60,
            }
            alerts_ok = check_channel_precision_red_flags(store)
            self.assertFalse(any("typo/known_good_words" in a for a in alerts_ok))


if __name__ == "__main__":
    unittest.main()
