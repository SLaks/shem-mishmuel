"""Offline unit tests for generalized proclitic matching, chronology, corpus quote memory, and adaptive nikud."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_corpus_health as ach
import citation_chain_builder as ccb
import citation_highlighter as ch
import merge_extracted_citations as mec
import nikud_aligner as na
import repair_nikud_and_homographs as rnh
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    sync_contextual_overrides_to_learning,
)
from smlib.chronology import (
    TIER_CHAZAL,
    TIER_LATE_ACHARONIM,
    TIER_RISHONIM,
    classify_witness_chronology,
    is_chronologically_eligible_upgrade,
    is_primary_classical_witness,
    migrate_sqlite_chronology,
)
from smlib.corpus_quote_memory import (
    build_corpus_quote_memory,
    find_memory_quote_matches,
)
from smlib.hebrew_norm import (
    canonical_prefix_free_stem,
    deduplicate_proclitic_aliases,
    is_valid_proclitic_prefix,
    matches_with_proclitics,
    point_proclitic_prefix,
    strip_proclitic_prefix,
)


def _create_minimal_sqlite(db_path: Path) -> None:
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT,
                book_he TEXT,
                author_he TEXT,
                category TEXT,
                intellectual_stream TEXT,
                stream_label_he TEXT,
                he_text TEXT,
                he_consonants TEXT,
                word_count INTEGER,
                he_ref TEXT
            )
            """
        )
        con.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
        con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
        rows = [
            (
                "Rashi on Shabbat 23a:2:1",
                "https://www.sefaria.org/Rashi_on_Shabbat.23a.2.1",
                "rishonim",
                "שגזרו יוונים להיבעל לטפסר תחלה",
                'רש"י על שבת כ״ג ע״א',
            ),
            (
                "Arukh HaShulchan, Orach Chaim 670:8",
                "https://www.sefaria.org/Arukh_HaShulchan",
                "mishnah_tosefta",
                "שתבעל לטפסר תחילה ועל ידי אשה",
                "ערוך השולחן",
            ),
            (
                "Zohar, Yitro 22:2",
                "https://www.sefaria.org/Zohar_Yitro_22.2",
                "zohar_kabbalah",
                "דמחכמה עלאה נפקת נהורא דחיי",
                "זוהר הקדוש, יתרו כ״ב:ב׳",
            ),
            (
                "Zohar 2:85a",
                "https://www.sefaria.org/Zohar.2.85a",
                "zohar_kabbalah",
                "דמחכמה עלאה נפקת נהורא",
                "זוהר ח״ב פ״ה ע״א",
            ),
            (
                "Bereshit Rabbah 84:5",
                "https://www.sefaria.org/Bereshit_Rabbah.84.5",
                "midrash_aggadah",
                ("דבר אחר " * 120) + "משל לנפח שהיה עומד ודן עם הזהבי על כלי ברזל וכלי זהב",
                "בראשית רבה פ״ד:ה׳",
            ),
        ]
        for sref, url, cat, he_t, he_r in rows:
            cons = na.strip_nikud(he_t)
            con.execute(
                "INSERT INTO segments VALUES (?, ?, '', '', ?, '', '', ?, ?, ?, ?)",
                (sref, url, cat, he_t, cons, len(cons.split()), he_r),
            )
            con.execute("INSERT INTO segments_fts VALUES (?, ?)", (sref, cons))
        con.commit()
    finally:
        con.close()


class TestProcliticPrefixEngine(unittest.TestCase):
    def test_valid_prefixes_and_dedup_preserve_roots(self) -> None:
        self.assertTrue(is_valid_proclitic_prefix(""))
        self.assertTrue(is_valid_proclitic_prefix("ב"))
        self.assertTrue(is_valid_proclitic_prefix("כב"))
        self.assertTrue(is_valid_proclitic_prefix("ומה"))
        self.assertFalse(is_valid_proclitic_prefix("בב"))
        self.assertFalse(is_valid_proclitic_prefix("ובכמה"))

        aliases = ['מהר"ל', 'המהר"ל', 'במהר"ל', 'ובמהר"ל', "גור אריה", "בגור אריה"]
        self.assertEqual(deduplicate_proclitic_aliases(aliases), ['מהר"ל', "גור אריה"])
        self.assertEqual(strip_proclitic_prefix("בגור אריה", ["גור אריה"]), ("ב", "גור אריה"))
        self.assertTrue(matches_with_proclitics('כבזוה"ק', ['זוה"ק']))
        self.assertTrue(matches_with_proclitics("במדרש", ["מדרש"]))
        self.assertEqual(canonical_prefix_free_stem("בכלי יקר", min_core_len=3), "כלי יקר")

    def test_point_proclitic_prefix_is_consonant_locked(self) -> None:
        cases = [
            ("ו", "חִיּוּת", "וְחִיּוּת"),
            ("וב", "חִיּוּת", "וּבְחִיּוּת"),
            ("ומה", "חִיּוּת", "וּמֵהַחִיּוּת"),
            ("ה", "שַׁלְוָה", "הַשַּׁלְוָה"),
            ("שה", "שַׁלְוָה", "שֶׁהַשַּׁלְוָה"),
            ("ש", "קְדוֹשֵׁי", "שֶׁקְּדוֹשֵׁי"),
            ("ו", "קְדוֹשֵׁי", "וּקְדוֹשֵׁי"),
            ("ש", "כְּפָאָן", "שֶׁכְּפָאָן"),
            ("ה", "עוֹל", "הָעוֹל"),
        ]
        for pref, base, expected in cases:
            out = point_proclitic_prefix(pref, base)
            self.assertEqual(out, expected)
            self.assertEqual(na.strip_nikud(out), pref + na.strip_nikud(base))

    def test_authority_registry_is_prefix_free(self) -> None:
        reg_path = ROOT / "local_db" / "authority_cues_registry.json"
        if not reg_path.exists():
            self.skipTest("authority_cues_registry.json not present")
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
        self.assertEqual(reg.get("schema_version"), "2.0.0")
        zohar = next(a for a in reg["authorities"] if a["authority_id"] == "zohar")
        self.assertIn('זוה"ק', zohar["aliases_he"])
        self.assertIn("זוהר", zohar["aliases_he"])
        self.assertNotIn('קב"ה', zohar["aliases_he"])
        for auth in reg["authorities"]:
            aliases = auth.get("aliases_he", [])
            alias_set = set(aliases)
            dups = [
                a for a in aliases if strip_proclitic_prefix(a, alias_set - {a}, allow_leading_he_drop=True) is not None
            ]
            self.assertEqual(dups, [], msg=f"Proclitic duplicate aliases in {auth.get('authority_id')}: {dups}")


class TestChronologyAndQuoteMemory(unittest.TestCase):
    def test_chronology_blocks_mislabeled_acharonim_and_migrates_sqlite(self) -> None:
        rashi_t, _ = classify_witness_chronology("Rashi on Shabbat 23a:2:1", "rishonim")
        shulchan_t, _ = classify_witness_chronology("Shulchan Arukh, Orach Chayim 670:1", "rishonim")
        arukh_t, _ = classify_witness_chronology("Arukh HaShulchan, Orach Chaim 670:8", "mishnah_tosefta")
        ohr_t, _ = classify_witness_chronology("Ohr Sameach on Mishneh Torah, Divorce 11:26:1", "mishnah_tosefta")
        ket_t, _ = classify_witness_chronology("Ketubot 3b:4", "bavli")

        self.assertEqual(ket_t, TIER_CHAZAL)
        self.assertEqual(rashi_t, TIER_RISHONIM)
        self.assertGreater(shulchan_t, TIER_RISHONIM)
        self.assertEqual(arukh_t, TIER_LATE_ACHARONIM)
        self.assertTrue(is_primary_classical_witness("Rashi on Shabbat 23a:2:1", "rishonim"))
        self.assertFalse(
            is_primary_classical_witness("Ohr Sameach on Mishneh Torah, Divorce 11:26:1", "mishnah_tosefta")
        )
        self.assertFalse(
            is_chronologically_eligible_upgrade("Ketubot 3b:4", "bavli", "Ohr Sameach, Divorce 1:1", "mishnah_tosefta")
        )
        self.assertTrue(
            is_chronologically_eligible_upgrade("Ketubot 3b:4", "bavli", "Rashi on Shabbat 23a:2:1", "rishonim")
        )

        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "test.sqlite"
            _create_minimal_sqlite(db_p)
            mig = migrate_sqlite_chronology(db_p)
            self.assertEqual(mig["updated_rows"], 5)
            con = sqlite3.connect(str(db_p))
            try:
                tier_val = con.execute(
                    "SELECT chronology_tier FROM segments WHERE sefaria_ref='Arukh HaShulchan, Orach Chaim 670:8'"
                ).fetchone()[0]
                self.assertEqual(tier_val, ohr_t)
            finally:
                con.close()

    def test_corpus_quote_memory_mining_and_matching(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db_p = tmp_p / "test.sqlite"
            _create_minimal_sqlite(db_p)
            shards = {
                "chanukah-5671-01": {
                    "maamar_id": "chanukah-5671-01",
                    "provenance": {"sefaria_ref": "Shem MiShmuel, Chanukah 1"},
                    "segments": [{"seg_index": 1, "source_raw": "וגזרו תבעל לטפסר תחילה באונס"}],
                    "citations": [
                        {
                            "citation_id": "cit-1",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 6, "char_end": 23, "exact_text": "תבעל לטפסר תחילה"},
                            "sefaria_ref": "Rashi on Shabbat 23a:2:1",
                            "citation_mode": "direct_quote",
                            "usage_role": "proof_text",
                            "source_provider": "sefaria",
                            "source_text_available": True,
                            "verification": {"status": "verified_exact"},
                        }
                    ],
                },
                "chanukah-5672-01": {
                    "maamar_id": "chanukah-5672-01",
                    "provenance": {"sefaria_ref": "Shem MiShmuel, Chanukah 10"},
                    "segments": [{"seg_index": 2, "source_raw": "בתחילה להיבעל לטפסר תחלה ואחכ"}],
                    "citations": [],
                },
            }
            from smlib.io import open_sqlite

            with open_sqlite(db_p, readonly=True) as _qm_con:
                mem = build_corpus_quote_memory(
                    shard_docs=shards,
                    sqlite_cur=_qm_con.cursor(),
                    learning_path=None,
                    out_path=tmp_p / "mem.json",
                    write=True,
                )
            self.assertGreaterEqual(mem["entry_count"], 1)
            hits = find_memory_quote_matches(shards["chanukah-5672-01"]["segments"][0]["source_raw"], mem)
            self.assertTrue(any(h[2] == "Rashi on Shabbat 23a:2:1" for h in hits))


class TestAlignmentZoharAndAdaptiveNikud(unittest.TestCase):
    def test_singleton_zohar_canonicalization_and_aligned_bounds(self) -> None:
        raw_q = "הוא כענין שכתוב בראשית ברא אלקים את השמים"
        src_q = "בְּרֵאשִׁית בָּרָא אֱלֹהִים אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ"
        bounds = ch.aligned_anchor_bounds(raw_q, src_q)
        self.assertIsNotNone(bounds)
        b_cs, b_ce = bounds or (0, 0)
        self.assertTrue(raw_q[b_cs:b_ce].startswith("בראשית"))
        self.assertTrue(mec.is_leading_intro_token("שכתוב"))
        self.assertTrue(mec.is_leading_intro_token("כבמדרש"))
        self.assertTrue(mec.is_leading_intro_token("הכתוב"))
        self.assertTrue(mec.is_leading_intro_token("הירושלמי"))
        self.assertFalse(mec.is_leading_intro_token("כשם"))
        self.assertFalse(mec.is_leading_intro_token("בראשית"))

        import re as _re

        sample_raw = 'וכעין שאמרו ז"ל אין דברי תורה מקבלין טומאה'
        sample_toks = [
            {"w": i, "cs": m.start(), "ce": m.end(), "raw": m.group(0)}
            for i, m in enumerate(_re.finditer(r"\S+", sample_raw))
        ]
        stripped_q = mec._strip_intro_for_quote(
            sample_toks,
            0,
            len('וכעין שאמרו ז"ל אין דברי תורה'),
            source_text_he="אין דברי תורה מקבלין טומאה ודבר ידוע שאמרו חכמים",
            raw_full=sample_raw,
        )
        self.assertIsNotNone(stripped_q)
        q_cs, q_ce = stripped_q or (0, 0)
        self.assertEqual(sample_raw[q_cs:q_ce], "אין דברי תורה")

        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "test.sqlite"
            _create_minimal_sqlite(db_p)
            con = sqlite3.connect(str(db_p))
            try:
                doc: dict[str, Any] = {
                    "maamar_id": "chanukah-5671-02",
                    "provenance": {"sefaria_ref": "Shem MiShmuel, Chanukah 2"},
                    "segments": [{"seg_index": 1, "source_raw": "דמחכמה עלאה נפקת"}],
                    "citations": [
                        {
                            "citation_id": "cit-z1",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 0, "char_end": 17, "exact_text": "דמחכמה עלאה נפקת"},
                            "category": "zohar_kabbalah",
                            "sefaria_ref": "Zohar 2:85a",
                            "display_ref_he": "זוהר ח״ב פ״ה ע״א",
                            "canonical_excerpt_he": "",
                            "source_provider": "sefaria",
                            "source_text_available": True,
                        }
                    ],
                }
                changed = ccb.canonicalize_zohar_and_repeated_quotes(
                    doc, sqlite_cur=con.cursor(), audits_by_id={}, lic_resolver=None
                )
                self.assertTrue(changed)
                self.assertEqual(doc["citations"][0]["sefaria_ref"], "Zohar, Yitro 22:2")
            finally:
                con.close()

    def test_declarative_nikud_rule_consonant_lock_and_adaptive_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            bad_rules = tmp_p / "bad_rules.json"
            bad_rules.write_text(
                json.dumps({"rules": [{"rule_id": "bad", "stem": "המפורשים", "target_pointed": "הַמְפָרְשִׁים"}]}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                rnh.load_rabbinic_nikud_rules(bad_rules)

            # Adaptive override sync promotes recurring consonant-locked bigrams with corpus verification
            shards_dir = tmp_p / "maamarim" / "vayeshev"
            shards_dir.mkdir(parents=True)
            for idx in (1, 2):
                mid = f"vayeshev-5671-0{idx}"
                (shards_dir / f"{mid}.json").write_text(
                    json.dumps(
                        {
                            "maamar_id": mid,
                            "segments": [
                                {
                                    "seg_index": 1,
                                    "source_raw": "בחינת חיות פנימי ממש",
                                    "source_nikud": "בְּחִינַת חִיּוּת פְּנִימִי מַמָּשׁ",
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            ctx_p = tmp_p / "ctx.json"
            ctx_p.write_text(
                json.dumps(
                    {
                        "overrides": {
                            "vayeshev-5671-01:1:1:חיות": "חִיּוּת",
                            "vayeshev-5671-02:1:1:חיות": "חִיּוּת",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            store = AdaptiveLearningStore.load(tmp_p / "learning.json")
            res = sync_contextual_overrides_to_learning(ctx_p, shards_dir.parent, store)
            self.assertGreaterEqual(res["promoted"], 1)
            self.assertIn("next:חיות:פנימי->חִיּוּת", store.get_active_set("nikud", "learned_bigram_overrides"))

            # Suppressed morph rule should disable matching Rule tag
            tag, _ = rnh.classify_morph_clash(
                "להדחות",
                "לְהִדָּחוֹת",
                ["לְהִדָּחוֹת", "לְהַדְחוֹת"],
                [{"pos": "VERB", "morph": "VERB"}, {"pos": "VERB", "morph": "VERB"}],
                ["להדחות", "את", "החושך"],
                0,
                ["dicta_ktm"],
                suppressed_rules={"r1b_nifal_vs_hifil_obj"},
            )
            self.assertIsNone(tag)

    def test_health_sieves_and_typo_routing(self) -> None:
        shards: dict[str, dict[str, Any]] = {}
        for i in range(1, 11):
            mid = f"chanukah-567{i}-01"
            nk = "עוֹל גָּלוּת" if i < 10 else "עָוֶל גָּלוּת"
            shards[mid] = {
                "maamar_id": mid,
                "segments": [{"seg_index": 1, "source_raw": "עול גלות", "source_nikud": nk}],
                "citations": [],
            }
        outliers = ach.audit_global_nikud_consistency(shards)
        self.assertEqual(len(outliers), 1)
        self.assertEqual(outliers[0]["minority_pointed"], "עָוֶל")
        self.assertEqual(outliers[0]["dominant_pointed"], "עוֹל")

        with tempfile.TemporaryDirectory() as tmp:
            q_path = Path(tmp) / "routed.json"
            items = ach.route_nikud_consonant_mismatches_to_typo_queue(
                [
                    {
                        "maamar_id": "chanukah-5671-01",
                        "seg_index": 2,
                        "tok_idx": 5,
                        "raw_tok": "המפורשים",
                        "proposed_pointed": "הַמְפָרְשִׁים",
                        "reason": "vav insertion",
                    }
                ],
                out_path=q_path,
                write=True,
            )
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["original_he"], "המפורשים")
            self.assertEqual(items[0]["suggested_he"], "המפרשים")


if __name__ == "__main__":
    unittest.main()
