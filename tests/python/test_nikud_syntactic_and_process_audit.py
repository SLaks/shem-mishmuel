#!/usr/bin/env python3
"""Tests for syntactic direct-object/cohortative nikud, shadow 2-word idiom vocalization, and 10-point process audit."""

from __future__ import annotations

from pathlib import Path
import re
import sys
import tempfile
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ingest_user_report as iur
import repair_nikud_and_homographs as rnh
from smlib.hebrew_text import strip_diacritics
from smlib.io import atomic_write_json, bump_sqlite_corpus_epoch, open_sqlite


class TestNikudSyntacticAndProcessAudit(unittest.TestCase):
    def test_syntactic_transitivity_and_cohortative_rules(self) -> None:
        raw_words = ["ומשיח", 'ב"ד', "יחי'", "אותו", "שהדחה", "את", "הרע", "ובואו", "נרד", "למטה"]
        choices = [
            "וּמָשִׁיחַ",
            'ב"ד',
            "יִחְיֶ'",
            "אוֹתוֹ",
            "שֶׁהֲדָחָה",
            "אֶת",
            "הָרָע",
            "וּבוֹאוּ",
            "נֵרְדְּ",
            "לְמַטָּה",
        ]
        tags = [
            "dicta_ktm",
            "skip",
            "dicta_ktm",
            "dicta_ktm",
            "dicta_ktm",
            "dicta_ktm",
            "dicta_ktm",
            "dicta_ktm",
            "dicta_ktm",
            "dicta_ktm",
        ]
        all_opts: list[list[str]] = [[c] for c in choices]

        rnh.apply_collocation_guardrails(raw_words, all_opts, choices, tags)

        self.assertEqual(strip_diacritics(choices[2]), "יחי'")
        self.assertIn("יְחַיֶּ'", choices[2])
        self.assertEqual(strip_diacritics(choices[4]), "שהדחה")
        self.assertEqual(choices[4], "שֶׁהִדְחָה")
        self.assertEqual(strip_diacritics(choices[8]), "נרד")
        self.assertEqual(choices[8], "נֵרֵד")

        raw_w2 = ["מדתו", "הי'", "עשה", "טוב"]
        ch_w2 = ["מִדָּתוֹ", "הָיָ'", "עָשָׂה", "טוֹב"]
        tg_w2 = ["dicta_ktm"] * 4
        rnh.apply_collocation_guardrails(raw_w2, [[c] for c in ch_w2], ch_w2, tg_w2)
        self.assertEqual(unicodedata.normalize("NFC", ch_w2[2]), unicodedata.normalize("NFC", "עֲשֵׂה"))

    def test_shadow_idiom_vocalizer_on_psalm_34_bigrams(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            with open_sqlite(db_p) as conn:
                conn.execute(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        category TEXT NOT NULL,
                        he_text TEXT NOT NULL,
                        word_count INTEGER NOT NULL DEFAULT 10
                    )
                    """
                )
                conn.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
                conn.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")
                conn.execute(
                    "INSERT INTO segments (sefaria_ref, category, he_text, word_count) VALUES (?, 'tanach', ?, 6)",
                    ("Psalms 34:15", "סוּר מֵרָע וַעֲשֵׂה־טוֹב בַּקֵּשׁ שָׁלוֹם"),
                )
                conn.execute(
                    "INSERT INTO segments (sefaria_ref, category, he_text, word_count) VALUES (?, 'tanach', ?, 6)",
                    ("Psalms 37:27", "סוּר מֵרָע וַעֲשֵׂה־טוֹב וּשְׁכֹן לְעוֹלָם"),
                )
                conn.execute(
                    "INSERT INTO segments (sefaria_ref, category, he_text, word_count) VALUES (?, 'tanach', ?, 5)",
                    ("Psalms 14:1b", "וְסוּר מֵרָע וּמְבַקֵּשׁ שָׁלוֹם"),
                )
                bump_sqlite_corpus_epoch(conn)
                conn.commit()

            with open_sqlite(db_p, readonly=True) as conn:
                idioms = rnh.build_shadow_idiom_index(conn.cursor())
                raw = "סור מרע ומה שהיה עשה טוב"
                tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
                choices = ["סוּר", "מְרַע", "וּמַה", "שֶׁהָיָה", "עָשָׂה", "טוֹב"]
                tags = ["dicta_ktm"] * len(choices)
                applied = rnh.overlay_shadow_idioms(tok_spans, idioms, choices, tags)
                self.assertGreaterEqual(applied, 2)
                self.assertEqual(choices[1], "מֵרָע")
                self.assertEqual(unicodedata.normalize("NFC", choices[4]), unicodedata.normalize("NFC", "עֲשֵׂה"))
                self.assertEqual(choices[5], "טוֹב")
                for rt, ch in zip(raw.split(), choices, strict=True):
                    self.assertEqual(strip_diacritics(ch), strip_diacritics(rt))

    def test_report_classification_and_10_point_process_audit(self) -> None:
        self.assertEqual(
            iur.classify_item_signature({"category": "nikud", "selected_text": "יִחְיֶ' אוֹתוֹ", "context": ""}),
            "nikud_transitivity_object",
        )
        self.assertEqual(
            iur.classify_item_signature({"category": "nikud", "selected_text": "נֵרְדְּ", "context": ""}),
            "nikud_cohortative_verb",
        )
        self.assertEqual(
            iur.classify_item_signature(
                {"category": "punctuation", "selected_text": "א", "context": "This should not be in quotes"}
            ),
            "unworthy_or_unattributed_quote_marks",
        )
        self.assertEqual(
            iur.classify_item_signature(
                {"category": "citation", "selected_text": "א", "context": "Find a more-primary source"}
            ),
            "secondary_work_hijack",
        )

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards_dir = tdir / "maamarim"
            sec_dir = shards_dir / "vayigash"
            sec_dir.mkdir(parents=True)
            db_p = tdir / "sefaria.sqlite"
            with open_sqlite(db_p) as conn:
                conn.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, category TEXT NOT NULL)")
                conn.execute("INSERT INTO segments VALUES ('Pele Yoetz 1:1', 'mishnah_tosefta')")
                conn.commit()

            atomic_write_json(
                sec_dir / "vayigash-test-01.json",
                {
                    "maamar_id": "vayigash-test-01",
                    "segments": [
                        {"seg_index": 1, "source_raw": "א ב ג", "source_nikud": "בּוֹאוּ נֵרְדְּ א", "rashei_tevos": []}
                    ],
                    "citations": [
                        {
                            "citation_id": "cit-1",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 0, "char_end": 20, "exact_text": "א ב"},
                            "sefaria_ref": "Pele Yoetz 1:1",
                            "display_ref_he": "פלא יועץ (קטע א׳)",
                            "category": "acharonim_chassidus",
                            "citation_mode": "implicit_allusion",
                        },
                        {
                            "citation_id": "cit-2",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 10, "char_end": 30, "exact_text": "ב ג"},
                            "sefaria_ref": "Pele Yoetz 1:1",
                            "display_ref_he": "פלא יועץ",
                            "category": "acharonim_chassidus",
                            "citation_mode": "implicit_allusion",
                        },
                    ],
                },
            )
            audit = iur.audit_corpus_process(shards_dir=shards_dir, db_path=db_p)
            self.assertEqual(audit["shards_scanned"], 1)
            self.assertEqual(audit["sqlite_non_tannaitic_mishnah"], 1)
            self.assertEqual(audit["crossing_overlaps"], 1)
            self.assertEqual(audit["raw_otzaria_chunk_refs"], 1)
            self.assertEqual(audit["syntactic_nikud_traps"], 1)


if __name__ == "__main__":
    unittest.main()
