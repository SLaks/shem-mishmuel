#!/usr/bin/env python3
"""Regression tests for Note 105: 24-item user report systemic root-cause fixes & closed-loop adaptive learning."""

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
import citation_highlighter as ch
import ingest_user_report as iur
import maamar_splitter as ms
import repair_nikud_and_homographs as rnh
import shard_finalizer as sf
import source_license_resolver as slr
from smlib.adaptive_learning import AdaptiveLearningStore, clear_learning_store_cache
from smlib.adaptive_patterns import record_pattern_feedback
from smlib.citation_matcher import close_citation_spans
from smlib.corpus_quote_memory import build_corpus_quote_memory, count_predicative_quote_memory_stems
from smlib.hebrew_text import canonicalize_pointed_hebrew_key
from smlib.io import ensure_external_content_fts_schema
from smlib.nikud_audit import detect_contextual_morph_nikud_trap, repair_contextual_morph_nikud_token
from smlib.obligation_ledger import audit_maamar_obligations
from smlib.quote_worthiness import evaluate_citation_worthiness
from smlib.schemas import HardNegativeCanaryRecord
from smlib.theme_generalizer import generalize_and_reslug_themes_corpus
from smlib.works_registry import get_works_registry


def _make_memory_witness_db() -> sqlite3.Connection:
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
        CREATE TABLE external_segments (
            ext_ref TEXT PRIMARY KEY,
            provider TEXT NOT NULL DEFAULT 'otzaria',
            work_id TEXT NOT NULL DEFAULT '',
            work_he TEXT NOT NULL DEFAULT '',
            author_he TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            intellectual_stream TEXT NOT NULL DEFAULT '',
            he_text TEXT NOT NULL DEFAULT '',
            he_consonants TEXT NOT NULL DEFAULT '',
            he_ref TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            word_count INTEGER NOT NULL DEFAULT 0,
            chronology_tier INTEGER NOT NULL DEFAULT 6,
            era_year INTEGER
        );
        CREATE TABLE shem_mishmuel_corpus (
            unit_ref TEXT PRIMARY KEY,
            maamar_id TEXT NOT NULL DEFAULT '',
            section_id TEXT NOT NULL DEFAULT '',
            section_title_he TEXT NOT NULL DEFAULT '',
            year_he TEXT NOT NULL DEFAULT '',
            year_num INTEGER NOT NULL DEFAULT 0,
            seg_index INTEGER NOT NULL DEFAULT 1,
            sefaria_url TEXT NOT NULL DEFAULT '',
            he_text TEXT NOT NULL DEFAULT '',
            he_consonants TEXT NOT NULL DEFAULT '',
            he_ref TEXT NOT NULL DEFAULT '',
            word_count INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    ensure_external_content_fts_schema(conn, rebuild_if_migrated=False)
    rows = [
        (
            "Exodus 5:2",
            "שמות",
            "tanach",
            "וַיֹּאמֶר פַּרְעֹה מִי ה' אֲשֶׁר אֶשְׁמַע בְּקֹלוֹ לְשַׁלֵּחַ אֶת יִשְׂרָאֵל לֹא יָדַעְתִּי אֶת ה' וְגַם אֶת יִשְׂרָאֵל לֹא אֲשַׁלֵּחַ",
            "וימר פרעה מי ה אשר אשמע בקלו לשלח את ישראל לא ידעתי את ה וגם את ישראל לא אשלח",
            "שמות ה׳:ב׳",
            "https://www.sefaria.org/Exodus.5.2",
            1,
        ),
        (
            "Sforno on Exodus 5:2:2",
            "ספורנו על שמות",
            "rishonim",
            "וְגַם אֶת יִשְׂרָאֵל לֹא אֲשַׁלֵּחַ. וְגַם שֶׁיִּתְאַמֵּת מְצִיאוּת זֶה הַנִּמְצָא, לֹא בִּשְׁבִיל זֶה אֲשַׁלַּח אֶת יִשְׂרָאֵל.",
            "וגם את ישראל לא אשלח וגם שיתאמת מציאות זה הנמצא לא בשביל זה אשלח את ישראל",
            "ספורנו על שמות ה׳:ב׳:ב׳",
            "https://www.sefaria.org/Sforno_on_Exodus.5.2.2",
            3,
        ),
        (
            "Alshich on Exodus 5:2:1",
            "אלשיך על שמות",
            "acharonim",
            "מִי ה' אֲשֶׁר אֶשְׁמַע בְּקוֹלוֹ הִנֵּה פַּרְעֹה כָּפַר בְּהַשְׁגָּחָה פְּרָטִית.",
            "מי ה אשר אשמע בקולו הנה פרעה כפר בהשגחה פרטית",
            "אלשיך על שמות ה׳:ב׳:א׳",
            "https://www.sefaria.org/Alshich_on_Exodus.5.2.1",
            4,
        ),
        (
            "Exodus 14:19",
            "שמות",
            "tanach",
            "וַיִּסַּע מַלְאַךְ הָאֱלֹהִים הַהֹלֵךְ לִפְנֵי מַחֲנֵה יִשְׂרָאֵל וַיֵּלֶךְ מֵאַחֲרֵיהֶם",
            "ויסע מלאך האלהים ההלך לפני מחנה ישראל וילך מאחריהם",
            "שמות י״ד:י״ט",
            "https://www.sefaria.org/Exodus.14.19",
            1,
        ),
        (
            "Rashi on Exodus 14:19:1",
            "רש״י על שמות",
            "rishonim",
            "וילך מאחריהם – בכל מקום הוא אומר מלאך ה' וכאן הוא אומר מלאך האלהים אין אלהים בכל מקום אלא דיין מלמד שהיו ישראל נתונים בדין באותה שעה אם להנצל אם להאבד עם מצרים.",
            "וילך מאחריהם בכל מקום הוא אומר מלאך ה וכאן הוא אומר מלאך האלהים אין אלהים בכל מקום אלא דיין מלמד שהיו ישראל נתונים בדין באותה שעה אם להנצל אם להאבד עם מצרים",
            "רש״י על שמות י״ד:י״ט:א׳",
            "https://www.sefaria.org/Rashi_on_Exodus.14.19.1",
            3,
        ),
        (
            "Genesis 48:20",
            "בראשית",
            "tanach",
            "וַיְבָרֲכֵם בַּיּוֹם הַהוּא לֵאמוֹר בְּךָ יְבָרֵךְ יִשְׂרָאֵל לֵאמֹר יְשִׂמְךָ אֱלֹהִים כְּאֶפְרַיִם וְכִמְנַשֶּׁה וַיָּשֶׂם אֶת אֶפְרַיִם לִפְנֵי מְנַשֶּׁה",
            "ויברכם ביום ההוא לאמור בך יברך ישראל לאמר ישמך אלהים כאפרים וכמנשה וישם את אפרים לפני מנשה",
            "בראשית מ״ח:כ׳",
            "https://www.sefaria.org/Genesis.48.20",
            1,
        ),
        (
            "Ezekiel 38:16",
            "יחזקאל",
            "tanach",
            "וְעָלִיתָ עַל עַמִּי יִשְׂרָאֵל כֶּעָנָן לְכַסּוֹת הָאָרֶץ בְּאַחֲרִית הַיָּמִים תִּהְיֶה וַהֲבִאוֹתִיךָ עַל אַרְצִי",
            "ועלית על עמי ישראל כענן לכסות הארץ באחרית הימים תהיה והבאותיך על ארצי",
            "יחזקאל ל״ח:ט״ז",
            "https://www.sefaria.org/Ezekiel.38.16",
            1,
        ),
        (
            "Proverbs 27:7",
            "משלי",
            "tanach",
            "נֶפֶשׁ שְׂבֵעָה תָּבוּס נֹפֶת וְנֶפֶשׁ רְעֵבָה כׇּל מַר מָתוֹק",
            "נפש שבעה תבוס נפת ונפש רעבה כל מר מתוק",
            "משלי כ״ז:ז׳",
            "https://www.sefaria.org/Proverbs.27.7",
            1,
        ),
    ]
    for sref, bhe, cat, htxt, hcons, href, surl, tier in rows:
        conn.execute(
            """
            INSERT INTO segments
            (sefaria_ref, book_he, category, he_text, he_consonants, he_ref, sefaria_url, word_count, chronology_tier)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (sref, bhe, cat, htxt, hcons, href, surl, len(hcons.split()), tier),
        )
        conn.execute("INSERT INTO seg_he_refs VALUES (?, ?)", (sref, href))
    conn.execute("INSERT INTO segments_fts(segments_fts) VALUES('rebuild')")
    conn.commit()
    return conn


class TestUserReport24SystemicFixes(unittest.TestCase):
    def test_contextual_morph_nikud_ssot_adaptive_patterns_and_suppression(self) -> None:
        # Law N1: Hitpael infinitive construct + 3ms -וּ -> -וֹ
        hit_key = canonicalize_pointed_hebrew_key("הִתְרַחֲקוּ")
        self.assertIsNotNone(detect_contextual_morph_nikud_trap(hit_key, "הִתְרַחֲקוּ", "עַל", "מֵאֵת"))
        # 1pl -נוּ excluded
        self.assertIsNone(
            detect_contextual_morph_nikud_trap(
                canonicalize_pointed_hebrew_key("בְּהִתְעוֹרְרָנוּ"), "בְּהִתְעוֹרְרָנוּ", "", ""
            )
        )
        # Law N2: Passive Niphal 3mp & 2mp before transitive את -> Qal active
        nip_key = canonicalize_pointed_hebrew_key("יִסָּתְמוּ")
        self.assertIsNotNone(detect_contextual_morph_nikud_trap(nip_key, "יִסָּתְמוּ", 'בע"כ', "אֶת"))
        rep_2mp = repair_contextual_morph_nikud_token("תִּסָּתְמוּ", "תסתמו", "לֹא", "אֶת")
        if rep_2mp is None:
            self.fail("Expected 2mp Niphal -> Qal repair")
        self.assertEqual(
            canonicalize_pointed_hebrew_key(rep_2mp[0]),
            canonicalize_pointed_hebrew_key("תִּסְתְּמוּ"),
        )
        # Deponent Niphal excluded
        self.assertIsNone(
            detect_contextual_morph_nikud_trap(canonicalize_pointed_hebrew_key("יִשָּׁמְרוּ"), "יִשָּׁמְרוּ", "לֹא", "אֶת")
        )
        # Law N3: Broadened singular nisba stems (`חוּמְרֵי`, `אֱלֹקֵי`, `תַּכְלִיתֵי`) -> `-ִי`
        nis_key = canonicalize_pointed_hebrew_key("חוּמְרֵי")
        self.assertIsNotNone(detect_contextual_morph_nikud_trap(nis_key, "חוּמְרֵי", "בִּלְבוּשׁ", "מְאֹד"))
        eloki_fix = repair_contextual_morph_nikud_token("אֱלֹקֵי", "אלקי", "אוֹר", "מַמָּשׁ")
        if eloki_fix is None:
            self.fail("Expected singular nisba repair on אֱלֹקֵי")
        self.assertEqual(
            canonicalize_pointed_hebrew_key(eloki_fix[0]),
            canonicalize_pointed_hebrew_key("אֱלֹקִי"),
        )
        # Construct plural preserved
        self.assertIsNone(detect_contextual_morph_nikud_trap(nis_key, "חוּמְרֵי", "כָּל", "הַתּוֹרָה"))

        # AdaptiveLearningStore dynamic pattern promotion & `nikud.suppressed_morph_rules` override
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            record_pattern_feedback(
                store,
                pattern_id="nisba_singular_adjective_stems_he",
                tokens=("מלאכותי",),
                action="add",
                source_id="m1",
                run_id="r1",
            )
            record_pattern_feedback(
                store,
                pattern_id="nisba_singular_adjective_stems_he",
                tokens=("מלאכותי",),
                action="add",
                source_id="m2",
                run_id="r2",
            )
            store.save()
            clear_learning_store_cache()
            learned_ns = repair_contextual_morph_nikud_token(
                "מְלָאכוּתֵי", "מלאכותי", "דָּבָר", "מְאֹד", learning_path=lp
            )
            if learned_ns is None:
                self.fail("Expected adaptive nisba repair on מלאכותי")
            self.assertTrue(learned_ns[0].endswith("ִי"))

            # Pinning a `suppressed_morph_rules` entry suppresses both repair and audit trap
            store.pin("nikud", "suppressed_morph_rules", "colloc_singular_nisba_chirik:מלאכותי")
            store.save()
            clear_learning_store_cache()
            self.assertIsNone(
                repair_contextual_morph_nikud_token("מְלָאכוּתֵי", "מלאכותי", "דָּבָר", "מְאֹד", learning_path=lp)
            )

        # Verify repair_nikud_and_homographs delegates cleanly to SSOT
        doc = {
            "maamar_id": "vayechi-5674-01",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": 'על התרחקו מאת ה\' בע"כ יסתמו את פיהם בלבוש חומרי מאד',
                    "source_nikud": 'עַל הִתְרַחֲקוּ מֵאֵת ה\' בע"כ יִסָּתְמוּ אֶת פִּיהֶם בִּלְבוּשׁ חוּמְרֵי מְאֹד',
                }
            ],
            "citations": [],
        }
        with _make_memory_witness_db() as conn:
            changed = rnh.apply_post_merge_overlay_to_doc(doc, conn.cursor(), {}, shingle_index={})
        self.assertTrue(changed)
        nk = doc["segments"][0]["source_nikud"]
        self.assertIn("הִתְרַחֲקוֹ", nk)
        self.assertIn("יִסְתְּמוּ", nk)
        self.assertIn("חוּמְרִי", nk)

    def test_unconsumed_anchor_tail_prevents_duplicate_word_overshoot(self) -> None:
        # Item #17: Ezekiel 46:1 repeats `וּבְיוֹם` immediately after `וּבְיוֹם הַשַּׁבָּת יִפָּתֵחַ`
        ezek46 = "כֹּה אָמַר אֲדֹנָי ה' שַׁעַר הֶחָצֵר הַפְּנִימִית הַפֹּנֶה קָדִים יִהְיֶה סָגוּר שֵׁשֶׁת יְמֵי הַמַּעֲשֶׂה וּבְיוֹם הַשַּׁבָּת יִפָּתֵחַ וּבְיוֹם הַחֹדֶשׁ יִפָּתֵחַ"
        spans = ch.find_quoted_spans(ezek46, "וביום השבת יפתח")
        self.assertEqual(len(spans), 1)
        highlighted = ezek46[spans[0][0] : spans[0][1]]
        self.assertTrue(highlighted.endswith("יִפָּתֵחַ"), msg=f"Overshot highlight: {highlighted!r}")
        self.assertEqual(highlighted.count("וּבְיוֹם"), 1)

    def test_verbatim_primary_span_boundary_laws_5_10_13_and_mishnah_generalization(self) -> None:
        # Item #5 (`הגוים עם ה' אלה ומארצו יצאו`), Item #10 (`ואלה שמות. שקולים הן ישראל`), Item #13 (`העולם עולם חסד יבנה`)
        raw5 = "כמו בגליות שאמרו הגוים עם ה' אלה ומארצו יצאו ושכביכול אין בו כח"
        anc5 = "הגוים עם ה' אלה ומארצו יצאו"
        cs5 = raw5.index(anc5)
        cits5 = [
            {
                "citation_id": "cit-5",
                "seg_index": 1,
                "category": "tanach",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Ezekiel 36:20",
                "source_text_available": True,
                "canonical_excerpt_he": "וַיָּבוֹא אֶל־הַגּוֹיִם אֲשֶׁר־בָּאוּ שָׁם וַיְחַלְּלוּ אֶת־שֵׁם קׇדְשִׁי בֶּאֱמֹר לָהֶם עַם־יְהֹוָה אֵלֶּה וּמֵאַרְצוֹ יָצָאוּ",
                "source_anchor": {"char_start": cs5, "char_end": cs5 + len(anc5), "exact_text": anc5},
            }
        ]
        self.assertTrue(close_citation_spans(raw5, cits5, seg_index=1))
        self.assertEqual(cits5[0]["source_anchor"]["exact_text"], "עם ה' אלה ומארצו יצאו")

        raw10 = "במדרש ואלה שמות. שקולים הן ישראל כצבא השמים"
        anc10 = "ואלה שמות. שקולים הן ישראל"
        cs10 = raw10.index(anc10)
        cits10 = [
            {
                "citation_id": "cit-10",
                "seg_index": 1,
                "category": "tanach",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Exodus 1:1",
                "source_text_available": True,
                "canonical_excerpt_he": "וְאֵלֶּה שְׁמוֹת בְּנֵי יִשְׂרָאֵל הַבָּאִים מִצְרָיְמָה",
                "source_anchor": {"char_start": cs10, "char_end": cs10 + len(anc10), "exact_text": anc10},
            }
        ]
        self.assertTrue(close_citation_spans(raw10, cits10, seg_index=1))
        self.assertEqual(cits10[0]["source_anchor"]["exact_text"], "ואלה שמות")

        # Generalized sentence-period guard on Mishnah direct_quote (without truncating on abbreviation periods)
        raw_mish = "דתנן כל ישראל יש להם חלק. והיינו מצד נקודת הפנימיות"
        anc_mish = "כל ישראל יש להם חלק. והיינו מצד"
        cs_mish = raw_mish.index(anc_mish)
        cits_mish = [
            {
                "citation_id": "cit-mish",
                "seg_index": 1,
                "category": "mishnah_tosefta",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Mishnah Sanhedrin 10:1",
                "source_text_available": True,
                "canonical_excerpt_he": "כָּל יִשְׂרָאֵל יֵשׁ לָהֶם חֵלֶק לָעוֹלָם הַבָּא",
                "source_anchor": {"char_start": cs_mish, "char_end": cs_mish + len(anc_mish), "exact_text": anc_mish},
            }
        ]
        self.assertTrue(close_citation_spans(raw_mish, cits_mish, seg_index=1))
        self.assertEqual(cits_mish[0]["source_anchor"]["exact_text"], "כל ישראל יש להם חלק")

        raw13 = "וכענין שכתוב בבריאת העולם עולם חסד יבנה, וכמשל מלך"
        anc13 = "העולם עולם חסד יבנה"
        cs13 = raw13.index(anc13)
        cits13 = [
            {
                "citation_id": "cit-13",
                "seg_index": 1,
                "category": "tanach",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Psalms 89:3",
                "source_text_available": True,
                "canonical_excerpt_he": "כִּי־אָמַרְתִּי עוֹלָם חֶסֶד יִבָּנֶה שָׁמַיִם תָּכִן אֱמוּנָתְךָ בָהֶם",
                "source_anchor": {"char_start": cs13, "char_end": cs13 + len(anc13), "exact_text": anc13},
            }
        ]
        self.assertTrue(close_citation_spans(raw13, cits13, seg_index=1))
        self.assertEqual(cits13[0]["source_anchor"]["exact_text"], "עולם חסד יבנה")

    def test_quote_memory_predicative_gate_worthiness_and_closed_loop_mining(self) -> None:
        self.assertEqual(count_predicative_quote_memory_stems("והאבות ומשה רבינו"), 0)
        self.assertEqual(count_predicative_quote_memory_stems("כל אחד ואחד, והיא"), 0)
        self.assertLessEqual(count_predicative_quote_memory_stems("חילול שם שמים בדבר"), 1)
        self.assertGreaterEqual(count_predicative_quote_memory_stems("עולם חסד יבנה"), 2)

        with tempfile.TemporaryDirectory() as td, _make_memory_witness_db() as conn:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            reg = get_works_registry()
            raw = 'מגדפין את תורת ישראל והאבות ומשה רבינו ע"ה שיהי\' חילול שם שמים בדבר'
            c_ent = {
                "citation_id": "cit-mem-s05-03",
                "seg_index": 5,
                "category": "rishonim",
                "citation_mode": "implicit_allusion",
                "sefaria_ref": "Hasagot HaRamban on Sefer HaMitzvot, Shorashim 3:3",
                "source_text_available": True,
                "source_anchor": {
                    "char_start": raw.index("והאבות"),
                    "char_end": raw.index("והאבות") + len("והאבות ומשה רבינו"),
                    "exact_text": "והאבות ומשה רבינו",
                },
                "verification": {
                    "status": "verified_exact",
                    "accuracy_scores": {"triage_tier": "escalate", "composite_score": 0.62},
                },
            }
            c_lek = {
                "citation_id": "cit-mem-s05-02",
                "seg_index": 5,
                "category": "rishonim",
                "citation_mode": "implicit_allusion",
                "sefaria_ref": "Midrash Lekach Tov, Genesis 18:25:1",
                "source_text_available": True,
                "source_anchor": {
                    "char_start": raw.index("חילול"),
                    "char_end": raw.index("חילול") + len("חילול שם שמים בדבר"),
                    "exact_text": "חילול שם שמים בדבר",
                },
                "verification": {
                    "status": "verified_exact",
                    "accuracy_scores": {"action_flags": ["VERSE_ONLY_CONTEXT_MISMATCH"]},
                },
            }
            dec2 = evaluate_citation_worthiness(
                c_ent, raw, seg_citations=[c_ent, c_lek], sqlite_cur=conn.cursor(), store=store, reg=reg
            )
            dec4 = evaluate_citation_worthiness(
                c_lek, raw, seg_citations=[c_ent, c_lek], sqlite_cur=conn.cursor(), store=store, reg=reg
            )
            self.assertFalse(dec2.keep)
            self.assertFalse(dec4.keep)

            # Verify sync_shard_citation_invariants emits closed-loop `non_citational_prune` feedback
            fb_events: list[tuple[str, str, str, str]] = []
            doc_prune = {
                "maamar_id": "shemos-5680-01",
                "segments": [{"seg_index": 5, "source_raw": raw}],
                "citations": [dict(c_ent), dict(c_lek)],
            }
            self.assertTrue(ccb.sync_shard_citation_invariants(doc_prune, {}, feedback_events=fb_events))
            self.assertEqual(doc_prune["citations"], [])
            self.assertEqual(len(fb_events), 2)
            self.assertTrue(all(ev[0] == "non_citational_prune" for ev in fb_events))

            # Verify closed-loop stem mining from recurring hard-negative canaries
            store.record_hard_negative_canary(
                HardNegativeCanaryRecord(
                    anchor_text="שבטי יהרון",
                    bad_sefaria_ref="Hasagot HaRamban on Sefer HaMitzvot, Shorashim 3:3",
                    maamar_id="m1",
                    defect_class="entity_or_quantifier_only_allusion",
                ),
                run_id="c1",
            )
            store.record_hard_negative_canary(
                HardNegativeCanaryRecord(
                    anchor_text="משה ויהרון",
                    bad_sefaria_ref="Hasagot HaRamban on Sefer HaMitzvot, Shorashim 3:3",
                    maamar_id="m2",
                    defect_class="entity_or_quantifier_only_allusion",
                ),
                run_id="c2",
            )
            unattr_n, stems_n = sf.mine_corpus_quote_worthiness_and_morph_feedback(
                [
                    {
                        "maamar_id": "m1",
                        "segments": [{"seg_index": 5, "source_raw": raw}],
                        "citations": [c_lek],
                    }
                ],
                store,
                run_id="mine_qw_test",
                learning_path=lp,
            )
            self.assertGreaterEqual(unattr_n, 1)
            self.assertGreaterEqual(stems_n, 1)

            qmem = build_corpus_quote_memory(
                sqlite_cur=conn.cursor(),
                shard_docs={
                    "m1": {"maamar_id": "m1", "citations": [c_ent, c_lek]},
                    "m2": {"maamar_id": "m2", "citations": [c_ent, c_lek]},
                },
                learning_path=lp,
                write=False,
            )
            self.assertEqual(qmem["entries"], [])

    def test_registry_commentators_verse_promotion_and_cue_harvester(self) -> None:
        # WorksRegistry dynamic commentator map covers Alshich, Haamek Davar, Or HaChaim, Sforno, Rashi, etc.
        self.assertIn("Alshich on ", ccb._match_commentator_en_prefixes("אלשיך על שמות"))
        self.assertIn("Sforno on ", ccb._match_commentator_en_prefixes("ספורנו על שמות"))
        self.assertIn("Rashi on ", ccb._match_commentator_en_prefixes("רש״י על שמות"))

        with tempfile.TemporaryDirectory() as td, _make_memory_witness_db() as conn:
            cur = conn.cursor()
            store_v = AdaptiveLearningStore.load(Path(td) / "learning.json")
            lic = slr.SourceLicenseResolver()
            # Items #8 + #9 + #11 + generalized Alshich commentator in one multi-segment doc
            s3_raw = 'וע"כ כתיב ויסע מלאך אלקים שפירש"י שהי\' ישראל נתונים בדין באותה שעה'
            s4_raw = (
                "אחרי שהעיז פרעה לומר מי ה' אשר אשמע בקולו וגם את ישראל לא אשלח, "
                "ופי' הספורנו מלת וגם, היינו אף אם ידעתי את ה' ג\"כ לא אשלח, ובאלשיך שכפר בהשגחה פרטית"
            )
            doc_shemos = {
                "maamar_id": "shemos-5680-01",
                "section_id": "shemos",
                "segments": [
                    {"seg_index": 3, "source_raw": s3_raw},
                    {"seg_index": 4, "source_raw": s4_raw},
                ],
                "citations": [
                    {
                        "citation_id": "cit-s3-v",
                        "seg_index": 3,
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "sefaria_ref": "Exodus 14:19",
                        "source_text_available": True,
                        "canonical_excerpt_he": "וַיִּסַּע מַלְאַךְ הָאֱלֹהִים",
                        "source_anchor": {
                            "char_start": s3_raw.index("ויסע"),
                            "char_end": s3_raw.index("ויסע") + len("ויסע מלאך אלקים"),
                            "exact_text": "ויסע מלאך אלקים",
                        },
                    },
                    {
                        "citation_id": "cit-s3-rashi",
                        "seg_index": 3,
                        "category": "rishonim",
                        "citation_mode": "paraphrase",
                        "sefaria_ref": "External:רש״י על שמות",
                        "display_ref_he": "רש״י על שמות",
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "source_anchor": {
                            "char_start": s3_raw.index("שהי'"),
                            "char_end": s3_raw.index("שהי'") + len("שהי' ישראל נתונים בדין"),
                            "exact_text": "שהי' ישראל נתונים בדין",
                        },
                    },
                    {
                        "citation_id": "cit-s4-pesikta",
                        "seg_index": 4,
                        "category": "midrash_aggadah",
                        "citation_mode": "direct_quote",
                        "sefaria_ref": "Pesikta DeRav Kahana 11:1",
                        "display_ref_he": "פסיקתא דרב כהנא י״א:א׳",
                        "source_text_available": True,
                        "canonical_excerpt_he": "מי ה' אשר אשמע בקולו וגם את ישראל לא אשלח",
                        "source_anchor": {
                            "char_start": s4_raw.index("מי ה'"),
                            "char_end": s4_raw.index("מי ה'") + len("מי ה' אשר אשמע בקולו וגם את ישראל לא אשלח"),
                            "exact_text": "מי ה' אשר אשמע בקולו וגם את ישראל לא אשלח",
                        },
                    },
                    {
                        "citation_id": "cit-s4-sforno",
                        "seg_index": 4,
                        "category": "rishonim",
                        "citation_mode": "paraphrase",
                        "sefaria_ref": "External:ספורנו על שמות",
                        "display_ref_he": "ספורנו על שמות",
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "source_anchor": {
                            "char_start": s4_raw.index("מלת וגם"),
                            "char_end": s4_raw.index(", ובאלשיך"),
                            "exact_text": s4_raw[s4_raw.index("מלת וגם") : s4_raw.index(", ובאלשיך")],
                        },
                    },
                    {
                        "citation_id": "cit-s4-alshich",
                        "seg_index": 4,
                        "category": "acharonim",
                        "citation_mode": "paraphrase",
                        "sefaria_ref": "External:אלשיך על שמות",
                        "display_ref_he": "אלשיך על שמות",
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "source_anchor": {
                            "char_start": s4_raw.index("שכפר בהשגחה פרטית"),
                            "char_end": len(s4_raw),
                            "exact_text": "שכפר בהשגחה פרטית",
                        },
                    },
                ],
            }
            ccb._TANACH_BIGRAM_CACHE.clear()
            self.assertTrue(ccb.enforce_primary_source_honesty(doc_shemos, cur, {}, lic))
            refs_by_id = {c["citation_id"]: c["sefaria_ref"] for c in doc_shemos["citations"]}
            self.assertEqual(refs_by_id["cit-s3-rashi"], "Rashi on Exodus 14:19:1")
            self.assertEqual(refs_by_id["cit-s4-pesikta"], "Exodus 5:2")
            self.assertEqual(refs_by_id["cit-s4-sforno"], "Sforno on Exodus 5:2:2")
            self.assertEqual(refs_by_id["cit-s4-alshich"], "Alshich on Exodus 5:2:1")

            # Items #16 (`המד"א באחרית הימים תהי'`), #18 (`וכמ"ש נפש שבעה תבוז נפת`), #23 (`Midrash Aggadah -> Genesis 48:20`, even cross-book from `shemos`!)
            v_raw = 'מפלת גוג הראה להם, המד"א באחרית הימים תהי\', וכמ"ש נפש שבעה תבוז נפת, ויעקב הקדים אפרים למנשה:'
            doc_cross = {
                "maamar_id": "shemos-5674-01",
                "section_id": "shemos",
                "segments": [{"seg_index": 1, "source_raw": v_raw}],
                "citations": [
                    {
                        "citation_id": "cit-agg",
                        "seg_index": 1,
                        "category": "midrash_aggadah",
                        "citation_mode": "implicit_allusion",
                        "sefaria_ref": "Midrash Aggadah, Numbers 1:10:1",
                        "display_ref_he": "מדרש אגדה, במדבר א׳:י׳:א׳",
                        "source_text_available": True,
                        "canonical_excerpt_he": "לבני יוסף לאפרים. הקדים אפרים למנשה",
                        "source_anchor": {
                            "char_start": v_raw.index("הקדים"),
                            "char_end": v_raw.index("הקדים") + len("הקדים אפרים למנשה"),
                            "exact_text": "הקדים אפרים למנשה",
                        },
                    }
                ],
            }
            ob_pre = audit_maamar_obligations(doc_cross, store=store_v, sqlite_cur=cur)
            self.assertGreaterEqual(ob_pre["tier1_undischarged_count"], 2)
            self.assertTrue(
                ccb.harvest_uncovered_cue_obligations(doc_cross, cur, {}, lic, scopes=("tanach_quote_cue",))
            )
            self.assertTrue(ccb.enforce_primary_source_honesty(doc_cross, cur, {}, lic))
            harvested_refs = {c["sefaria_ref"] for c in doc_cross["citations"]}
            self.assertIn("Ezekiel 38:16", harvested_refs)
            self.assertIn("Proverbs 27:7", harvested_refs)
            self.assertIn("Genesis 48:20", harvested_refs)

    def test_splitter_and_generalized_constellation_theme_discovery_with_hysteresis(self) -> None:
        bundled_doc = {
            "maamar_id": "vayechi-5674-01",
            "segments": [
                {"seg_index": 1, "discourse_role": "year_header", "source_raw": 'שנת תרע"ד'},
                {"seg_index": 2, "discourse_role": "kushya", "source_raw": "ויחי יעקב בארץ מצרים:"},
                {"seg_index": 3, "discourse_role": "tirutz", "source_raw": "והקדים אפרים למנשה:"},
                {"seg_index": 4, "discourse_role": "tirutz", "source_raw": "עוד יש לומר דהנה בזוהר:"},
                {"seg_index": 5, "discourse_role": "tirutz", "source_raw": "עוד יש לומר בענין אפרים ומנשה וסברת יעקב:"},
            ],
        }
        self.assertEqual(ms.detect_bundled_shard_splits(bundled_doc), [5])
        _, groups = ms.propose_chapter_splits(
            [str(s["source_raw"]) for s in bundled_doc["segments"]],
            [str(s["source_raw"]) for s in bundled_doc["segments"]],
        )
        self.assertEqual(groups, [[2, 4], [5, 5]])

        # Concluding chasima paragraph starting with `הנה בפרשה זאת` must NOT split
        chasima_doc = {
            "maamar_id": "vayigash-5677-01",
            "segments": [
                {"seg_index": 1, "discourse_role": "kushya", "source_raw": "ויגש אליו יהודה:"},
                {"seg_index": 2, "discourse_role": "tirutz", "source_raw": "נעשה התכללות כל השבטים:"},
                {"seg_index": 3, "discourse_role": "chasima", "source_raw": "הנה בפרשה זאת התאחדות כל השבטים:"},
            ],
        }
        self.assertEqual(ms.detect_bundled_shard_splits(chasima_doc), [])

        # Verify BOTH Channel 1 (`chillul-hashem-vetzaar-hashechinah`) AND Channel 2 (unsupervised High-PMI Co-Citation + Shared-Yesod Constellation Miner) + AdaptiveLearningStore hysteresis
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            themes_doc: dict[str, object] = {"schema_version": "1.1.0", "themes": []}
            audits_doc: dict[str, object] = {"audits": []}
            shards: dict[str, dict[str, object]] = {
                "shemos-5673-03": {
                    "maamar_id": "shemos-5673-03",
                    "section_id": "shemos",
                    "year": {"hebrew": 'תרע"ג', "numeric": 5673},
                    "title": {"header_he": "שיתוף השכינה בצרת ישראל"},
                    "mavo": {
                        "summary_he": "צער השכינה משתיק את המקטרגים",
                        "core_yesod": {"statement_he": "התפילה על צער השכינה משתיקה מקטרגים"},
                    },
                    "segments": [{"seg_index": 1, "source_raw": "על צער השכינה אין מקטרגים"}],
                    "citations": [{"sefaria_ref": "Sanhedrin 46a:15", "display_ref_he": "סנהדרין מ״ו ע״א"}],
                    "theme_memberships": [],
                },
                "vayechi-5675-03": {
                    "maamar_id": "vayechi-5675-03",
                    "section_id": "vayechi",
                    "year": {"hebrew": 'תרע"ה', "numeric": 5675},
                    "title": {"header_he": "קידוש השם"},
                    "mavo": {
                        "summary_he": "מניעת חילול שם שמים",
                        "core_yesod": {"statement_he": "קידוש שם שמים בגלות ובמדין"},
                    },
                    "segments": [{"seg_index": 1, "source_raw": "בגלות ישראל חילול שם שמים וקידוש שם שמים"}],
                    "citations": [],
                    "theme_memberships": [],
                },
                "shemos-5680-01": {
                    "maamar_id": "shemos-5680-01",
                    "section_id": "shemos",
                    "year": {"hebrew": 'תר"פ', "numeric": 5680},
                    "title": {"header_he": "שיתוף כבוד שמים בצערן של ישראל"},
                    "mavo": {
                        "summary_he": "צער השכינה וחילול השם",
                        "core_yesod": {"statement_he": "אין קטרוג על צער השכינה וחילול השם"},
                    },
                    "segments": [{"seg_index": 1, "source_raw": "חילול שם שמים בגלות עם ה' אלה ומארצו יצאו"}],
                    "citations": [
                        {"sefaria_ref": "Sanhedrin 46a:15", "display_ref_he": "סנהדרין מ״ו ע״א"},
                        {"sefaria_ref": "Ezekiel 36:20", "display_ref_he": "יחזקאל ל״ו:כ׳"},
                    ],
                    "theme_memberships": [],
                },
            }
            # Add filler shards across sections so high-PMI calculation on an uncovered novel pair (`Berakhot 32b:5` + `Isaiah 49:14`) exceeds `min_pair_pmi >= 2.05`
            for idx_f in range(1, 10):
                shards[f"bo-567{idx_f}-01"] = {
                    "maamar_id": f"bo-567{idx_f}-01",
                    "section_id": "bo",
                    "year": {"hebrew": 'תרע"א', "numeric": 5670 + idx_f},
                    "title": {"header_he": "יציאת מצרים"},
                    "mavo": {"summary_he": "אמונה בחושך", "core_yesod": {"statement_he": "אור האמונה"}},
                    "segments": [{"seg_index": 1, "source_raw": "בא אל פרעה"}],
                    "citations": [],
                    "theme_memberships": [],
                }
                shards[f"beshalach-567{idx_f}-01"] = {
                    "maamar_id": f"beshalach-567{idx_f}-01",
                    "section_id": "beshalach",
                    "year": {"hebrew": 'תרע"ב', "numeric": 5670 + idx_f},
                    "title": {"header_he": "קריעת ים סוף"},
                    "mavo": {"summary_he": "שירת הים", "core_yesod": {"statement_he": "הכנעת קליפת מצרים"}},
                    "segments": [{"seg_index": 1, "source_raw": "אז ישיר משה"}],
                    "citations": [],
                    "theme_memberships": [],
                }
            # 3 cross-section shards sharing a completely novel pair (`Berakhot 32b:5` + `Isaiah 49:14`) + shared Yesod stems (`תשובה מאהבה`, `זדונות כזכויות`)
            for m_nov, sec_nov, yr_nov in (
                ("bo-5672-02", "bo", 5672),
                ("beshalach-5676-02", "beshalach", 5676),
                ("bo-5680-02", "bo", 5680),
            ):
                shards[m_nov] = {
                    "maamar_id": m_nov,
                    "section_id": sec_nov,
                    "year": {"hebrew": 'תר"פ', "numeric": yr_nov},
                    "title": {"header_he": "תשובה מאהבה והפיכת זדונות לזכויות"},
                    "mavo": {
                        "summary_he": "כח תשובה מאהבה המהפכת זדונות לזכויות",
                        "core_yesod": {"statement_he": "תשובה מאהבה מהפכת זדונות לזכויות מכח ציון"},
                    },
                    "segments": [{"seg_index": 1, "source_raw": "ותאמר ציון עזבני ה'"}],
                    "citations": [
                        {"sefaria_ref": "Berakhot 32b:5", "display_ref_he": "ברכות ל״ב ע״ב"},
                        {"sefaria_ref": "Isaiah 49:14", "display_ref_he": "ישעיהו מ״ט:י״ד"},
                    ],
                    "theme_memberships": [],
                }

            generalize_and_reslug_themes_corpus(
                themes_doc,
                shards,
                None,
                audits_doc,
                learning_store=store,
                run_id="test_constellation_v1",
            )
            tids = [t["theme_id"] for t in themes_doc["themes"]]  # type: ignore[index]
            self.assertIn("chillul-hashem-vetzaar-hashechinah", tids)
            self.assertGreaterEqual(len(tids), 2, msg=f"Expected novel constellation discovery too, got {tids}")

            tm_hits = [
                tm
                for tm in shards["shemos-5680-01"]["theme_memberships"]  # type: ignore[union-attr]
                if tm["theme_id"] == "chillul-hashem-vetzaar-hashechinah"
            ]
            self.assertEqual(len(tm_hits), 1)
            self.assertEqual(
                set(tm_hits[0].keys()),
                {"theme_id", "centrality", "distinctive_contribution_he"},
            )
            # Verify AdaptiveLearningStore recorded `theme_generalization_hysteresis` observations and promoted them
            hyst_active = store.get_active_set("empirical_learners", "theme_generalization_hysteresis")
            self.assertIn("constellation::chillul-hashem-vetzaar-hashechinah", hyst_active)

    def test_ingest_user_report_signature_classification(self) -> None:
        self.assertEqual(
            iur.classify_item_signature({"category": "punctuation", "context": "This is a separate מאמר"}),
            "unsplit_separate_maamar",
        )
        self.assertEqual(
            iur.classify_item_signature({"category": "citation", "context": "Source says one extra word"}),
            "quote_span_highlight_overshoot",
        )
        self.assertEqual(
            iur.classify_item_signature(
                {
                    "category": "citation",
                    "target_type": "citation",
                    "ref_he": "ספורנו על שמות",
                    "selected_text": "מלת וגם",
                }
            ),
            "unresolved_digitized_commentator",
        )


if __name__ == "__main__":
    unittest.main()
