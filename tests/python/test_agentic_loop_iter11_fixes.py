#!/usr/bin/env python3
"""Regression tests for Note 108: Wave 11 Convergence & Code Review Round 4 Generalized Fixes."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_highlighter as ch
import prepare_citation_review_packets as pcrp
from smlib.adaptive_learning import entry_effective_rate
from smlib.corpus_quote_memory import count_predicative_quote_memory_stems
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


class TestWave11AndRound4Fixes(unittest.TestCase):
    def test_polarity_retry_finds_positive_occurrence_and_still_blocks_only_negated(self) -> None:
        sifra_ex = (
            "[ג] ומנין שיום הכפורים אסור באכילה ובשתיה וברחיצה ובסיכה ובנעילת הסנדל ובתשמיש המטה? "
            'ת"ל "שבתון" שבות. יכול תהיה שבת בראשית אסורה בכולם? ת"ל "הוא" – הוא אסור בכולם ואין שבת בראשית אסור בכולם.'
        )
        spans = ch.find_quoted_spans(
            excerpt=sifra_ex,
            anchor_text="שבת אסור בכולם",
            citation_mode="direct_quote",
            seg_raw='עפ"י מה דאיתא בת"כ יכול שיהי\' שבת אסור בכולם ת"ל',
            anchor_start=29,
            anchor_end=43,
        )
        self.assertTrue(spans, "Expected positive 'שבת בראשית אסורה בכולם' occurrence to be highlighted")
        hl_sub = sifra_ex[spans[0][0] : spans[0][1]]
        self.assertIn("אסור בכולם", hl_sub)
        self.assertNotIn("ואין", sifra_ex[max(0, spans[0][0] - 6) : spans[0][0]])

        # Only-negated excerpt must STILL return [] (never drop leading negation)
        neg_only_ex = (
            "אמר רבי לוי אמר הקדוש ברוך הוא אם היעדת לחבירך עדות שקר מעלה אני עליך "
            "כאילו היעדת עלי שלא בראתי שמים וארץ. לא תחמוד בית רעך. וכתבתם על מזוזות ביתך."
        )
        spans_neg = ch.find_quoted_spans(
            excerpt=neg_only_ex,
            anchor_text="בראתי שמים וארץ",
            citation_mode="direct_quote",
            seg_raw="שאלמלי הי' כתיב אשר בראתי שמים וארץ",
            anchor_start=20,
            anchor_end=35,
        )
        self.assertEqual(spans_neg, [])

    def test_secondary_anthology_same_tier_chazal_rescue(self) -> None:
        conn = _make_memory_db()
        conn.execute(
            "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, he_ref, sefaria_url, chronology_tier) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "Bamidbar Rabbah 14:10",
                "midrash_aggadah",
                "שלשה כתרים הם של תורה ושל כהנה ושל מלכות כתר כהנה זכה בו אהרן ונטלו כתר מלכות זכה בו דוד ונטלו",
                "שלשה כתרים הם של תורה ושל כהנה ושל מלכות כתר כהנה זכה בו אהרן ונטלו כתר מלכות זכה בו דוד ונטלו",
                "במדבר רבה י״ד:י׳",
                "https://www.sefaria.org/Bamidbar_Rabbah.14.10",
                2,
            ),
        )
        conn.execute(
            "INSERT INTO segments_fts (rowid, sefaria_ref, he_consonants) SELECT rowid, sefaria_ref, he_consonants FROM segments"
        )
        doc: dict[str, Any] = {
            "maamar_id": "vayigash-5675-01",
            "section_id": "vayigash",
            "segments": [{"seg_index": 8, "source_raw": "יהודה אלא שכתר מלכות זכה דוד ונטלו כבמדרש"}],
            "citations": [
                {
                    "citation_id": "cit-sec-1",
                    "seg_index": 8,
                    "category": "midrash_aggadah",
                    "citation_mode": "paraphrase",
                    "display_ref_he": "מדרש אגדה, שמות ל׳:ג׳",
                    "sefaria_ref": "Midrash Aggadah, Exodus 30:3:1",
                    "canonical_excerpt_he": "כתר מלכות זכה בו דוד ונטלו",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_anchor": {
                        "char_start": 0,
                        "char_end": 34,
                        "exact_text": "יהודה אלא שכתר מלכות זכה דוד ונטלו",
                    },
                    "verification": {"status": "verified_paraphrase", "audit_id": "aud-sec-1"},
                }
            ],
        }
        self.assertTrue(ccb.enforce_primary_source_honesty(doc, conn.cursor(), {}, slr.SourceLicenseResolver()))
        self.assertEqual(doc["citations"][0]["sefaria_ref"], "Bamidbar Rabbah 14:10")
        conn.close()

    def test_same_work_digitized_qiw_promotion_preserves_year_ref(self) -> None:
        conn = _make_memory_db()
        conn.execute(
            "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, he_ref, sefaria_url, chronology_tier) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "Sefat Emet, Deuteronomy, Vaetchanan 1:3",
                "acharonim_chassidus",
                "ואתחנן אל ה׳ בעת ההיא מתנת חנם כדאיתא ברש״י",
                "ואתחנן אל ה בעת ההיא מתנת חנם כדאיתא ברשי",
                "שפת אמת, דברים, ואתחנן א׳:ג׳",
                "https://www.sefaria.org/Sefat_Emet,_Deuteronomy,_Vaetchanan.1.3",
                6,
            ),
        )
        doc: dict[str, Any] = {
            "maamar_id": "vaeschanan-5673-01",
            "section_id": "vaeschanan",
            "segments": [{"seg_index": 2, "source_raw": 'כמו שכתב בשפת אמת ואתחנן תרל"א במתנת חנם'}],
            "citations": [
                {
                    "citation_id": "cit-dw-1",
                    "seg_index": 2,
                    "category": "acharonim_chassidus",
                    "citation_mode": "paraphrase",
                    "display_ref_he": 'שפת אמת, דברים, ואתחנן תרל"א',
                    "sefaria_ref": 'External:שפת אמת, דברים, ואתחנן תרל"א',
                    "canonical_excerpt_he": "",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                    "unresolved_source_id": "unres-12345",
                    "quoted_in_witnesses": [
                        {
                            "sefaria_ref": "Sefat Emet, Deuteronomy, Vaetchanan 1:3",
                            "display_he": 'שפת אמת, דברים, ואתחנן תרל"א',
                            "relationship_note_he": "עדות",
                            "source_text_available": True,
                        }
                    ],
                    "source_anchor": {"char_start": 9, "char_end": 30, "exact_text": 'בשפת אמת ואתחנן תרל"א'},
                    "verification": {"status": "unconfirmed_marked_circle", "audit_id": "aud-dw-1"},
                }
            ],
        }
        self.assertTrue(ccb.enforce_primary_source_honesty(doc, conn.cursor(), {}, slr.SourceLicenseResolver()))
        cit0: dict[str, Any] = doc["citations"][0]
        self.assertEqual(cit0["sefaria_ref"], "Sefat Emet, Deuteronomy, Vaetchanan 1:3")
        self.assertTrue(cit0["source_text_available"])
        self.assertIn('תרל"א', str(cit0["display_ref_he"]))
        self.assertNotIn("quoted_in_witnesses", cit0)
        conn.close()

    def test_non_citational_calendar_stems_and_de_etmol_selfref_hygiene(self) -> None:
        self.assertEqual(count_predicative_quote_memory_stems("בששת ימי המעשה"), 0)
        self.assertEqual(count_predicative_quote_memory_stems("על דברי המדרש בפסוק"), 0)
        self.assertEqual(count_predicative_quote_memory_stems("כאחד ולא הי' אפשר בהם"), 0)

        doc_sr: dict[str, Any] = {
            "maamar_id": "vaeschanan-5673-01",
            "segments": [{"seg_index": 2, "source_raw": "לתקן קוצר עבודה דאתמול וכמו שאמרנו אתמול בזה"}],
            "self_refs": [
                {
                    "self_ref_id": "sr-bad",
                    "seg_index": 2,
                    "target_maamar_id": "vayeshev-5672-04",
                    "target_seg_index": 1,
                    "source_anchor": {"char_start": 16, "char_end": 22, "exact_text": "דאתמול"},
                },
                {
                    "self_ref_id": "sr-good",
                    "seg_index": 2,
                    "target_maamar_id": "vaeschanan-5672-01",
                    "target_seg_index": 1,
                    "source_anchor": {"char_start": 35, "char_end": 40, "exact_text": "אתמול"},
                },
            ],
        }
        self.assertTrue(tsr.sanitize_shard_self_refs(doc_sr))
        kept_ids = [s["self_ref_id"] for s in doc_sr["self_refs"]]
        self.assertEqual(kept_ids, ["sr-good"])

    def test_entry_effective_rate_and_wave11_nikud_laws(self) -> None:
        self.assertEqual(entry_effective_rate("typo", "known_good_words", {"accepts": 0, "rejects": 5}), 1.0)
        self.assertEqual(
            entry_effective_rate("core_citation", "learned_witness_upgrades", {"accepts": 4, "rejects": 1}), 0.8
        )

        fix_oz = repair_contextual_morph_nikud_token("בְּעוֹזְרִי", "בעוזרי", "לִהְיוֹת", "נַפְשׁוֹ")
        self.assertIsNotNone(fix_oz)
        assert fix_oz is not None
        self.assertEqual(fix_oz[0], "בְּעוֹזְרֵי")

        fix_chf = repair_contextual_morph_nikud_token("חֶפְצֵי", "חפצי", "שֶׁכׇּל", "אֵינֶנּוּ")
        self.assertIsNotNone(fix_chf)
        assert fix_chf is not None
        self.assertEqual(fix_chf[0], "חֶפְצִי")

        fix_mtz = repair_contextual_morph_nikud_token("מִצְוַת", "מצות", "לְקַיֵּים", "הַתְּלוּיוֹת")
        self.assertIsNotNone(fix_mtz)
        assert fix_mtz is not None
        self.assertEqual(fix_mtz[0], "מִצְוֹת")
        # Singular construct before plural genitive noun ('מצות הנרות') must remain singular construct מִצְוַת
        self.assertIsNone(repair_contextual_morph_nikud_token("מִצְוַת", "מצות", "קִיּוּם", "הַנֵּרוֹת"))

        # Acronym-aware full-quote exemption in prepare_citation_review_packets
        doc_z: dict[str, Any] = {
            "maamar_id": "vayeshev-5677-01",
            "section_id": "vayeshev",
            "mavo": {"kushyos": []},
            "segments": [{"seg_index": 6, "source_raw": "בזוהר", "source_nikud": "בַּזֹּהַר"}],
            "citations": [
                {
                    "citation_id": "cit-z-full",
                    "seg_index": 6,
                    "category": "zohar_kabbalah",
                    "citation_mode": "direct_quote",
                    "display_ref_he": "זוהר תזריע",
                    "sefaria_ref": "Zohar, Tazria 18:78",
                    "source_provider": "sefaria",
                    "source_text_available": True,
                    "canonical_excerpt_he": (
                        "כְּמָה דְּעוֹנְשָׁא דְּהַאי בַּר נָשׁ בְּגִין מִלָּה בִּישָׁא כַּךְ עוֹנְשָׁא בְּגִין מִלָּה טָבָא "
                        "דְּיָכִיל לְמֵימַר וְלָא אָמַר דְּקָא חָרִיב עָלְמָא דּוּמִיָּה דְּהַאי בַּר נָשׁ"
                    ),
                    "source_anchor": {
                        "char_start": 0,
                        "char_end": 5,
                        "exact_text": (
                            'כמה דעונשא דהאי ב"נ בגין מלה בישא כך עונשא בגין מלה טבא '
                            "דיכיל למימר ולא אמר דקא חריב עלמא דומי' דהאי ב\"נ"
                        ),
                    },
                    "verification": {"status": "verified_quote", "audit_id": "aud-z-1"},
                }
            ],
            "parallels": [],
            "self_refs": [],
        }
        z_issues = [i.defect_class for i in pcrp.audit_shard_deterministic(doc_z)]
        self.assertNotIn("missing_long_quote_spans", z_issues)


if __name__ == "__main__":
    unittest.main()
