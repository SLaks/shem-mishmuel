#!/usr/bin/env python3
"""Offline regression tests for the 11 Vayechi systemic citation, nikud, and adaptive-pattern fixes."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import ingest_user_report as iur
import repair_nikud_and_homographs as rnh
from smlib.citation_matcher import close_citation_spans
from smlib.hebrew_norm import is_phonologically_impossible_nikud, repair_impossible_phonological_nikud
from smlib.io import open_readonly_or_empty_sqlite
from smlib.obligation_ledger import fold_title_plene, is_postpositive_authority_span


class TestVayechi11SystemicFixes(unittest.TestCase):
    def test_ellipsis_bridging_topic_np_trim_and_left_edge_particle_recovery(self) -> None:
        # Items 1, 3, 7, 11: topic-NP `בענין גלות [מצרים] שישראל...`, inline `וכו'`, and left-edge `ולא`/`דכל`/`דהא כל`
        raw_s3 = "כמ\"ש המהר\"ל בגבורות ה' פרק ד' בענין גלות מצרים שישראל בעבור שעצם שלהם במדריגת צורה נבדלת שלימה לכך אם אין לישראל ענין הראוי"
        c_maharal = [
            {
                "citation_id": "cit-maharal",
                "seg_index": 3,
                "citation_mode": "direct_quote",
                "sefaria_ref": "Gevurot Hashem 4:6",
                "canonical_excerpt_he": "...הוא חסר. והצורה היא הפך זה, שהיא שלימה*, ואין חסרון בה כלל. וישראל בעבור שעצם שלהם במדריגת צורה נבדלת שלימה, לכך אם אין לישראל ענין הראוי",
                "source_anchor": {
                    "char_start": raw_s3.index("מצרים"),
                    "char_end": len(raw_s3),
                    "exact_text": raw_s3[raw_s3.index("מצרים") :],
                },
            }
        ]
        self.assertTrue(close_citation_spans(raw_s3, c_maharal, seg_index=3))
        self.assertTrue(c_maharal[0]["source_anchor"]["exact_text"].startswith("שישראל בעבור"))

        raw_s2 = (
            'כדאיתא בזוה"ק דהא כל יומוי לא אקרי ויחי, ועוד שם דכל יומוי לא אקרי ויחי, '
            "דהיינו דהא כל יומי לא אקרי ויחי וכו' בתר דנחת למצרים אקרי ויחי, "
            "ואבינו יעקב הי' ולא ראה טפת קרי מימיו."
        )
        c_zohar_and_br = [
            {
                "citation_id": "cit-zohar",
                "seg_index": 2,
                "citation_mode": "direct_quote",
                "sefaria_ref": "Zohar, Vayechi 16:112",
                "canonical_excerpt_he": "דְּהָא כָּל יוֹמוֹי לָא אִקְרֵי וַיְחִי בְּגִין דְּכָל יוֹמוֹי בְּצַעֲרָא הֲווּ בָּתַר דְּנָחַת לְמִצְרַיִם אִקְרֵי וַיְחִי",
                "source_anchor": {
                    "char_start": raw_s2.index("דהא כל יומוי"),
                    "char_end": raw_s2.index(", ועוד"),
                    "exact_text": "דהא כל יומוי לא אקרי ויחי",
                },
                "extra_anchors": [
                    {
                        "char_start": raw_s2.index("יומוי לא אקרי ויחי, דהיינו"),
                        "char_end": raw_s2.index(", דהיינו"),
                        "exact_text": "יומוי לא אקרי ויחי",
                    },
                    {
                        "char_start": raw_s2.index("יומי לא אקרי"),
                        "char_end": raw_s2.index(" וכו' בתר"),
                        "exact_text": "יומי לא אקרי ויחי",
                    },
                    {
                        "char_start": raw_s2.index("דנחת למצרים"),
                        "char_end": raw_s2.index(", ואבינו"),
                        "exact_text": "דנחת למצרים אקרי ויחי",
                    },
                ],
            },
            {
                "citation_id": "cit-br",
                "seg_index": 2,
                "citation_mode": "implicit_allusion",
                "sefaria_ref": "Bereshit Rabbah 79:1",
                "verification": {"status": "verified_exact"},
                "canonical_excerpt_he": 'אָבִינוּ יַעֲקֹב בֶּן פ"ד שָׁנָה הָיָה וְלֹא רָאָה טִפַּת קֶרִי מִיָּמָיו',
                "source_anchor": {
                    "char_start": raw_s2.index("ראה טפת"),
                    "char_end": len(raw_s2) - 1,
                    "exact_text": "ראה טפת קרי מימיו",
                },
            },
        ]
        self.assertTrue(close_citation_spans(raw_s2, c_zohar_and_br, seg_index=2))
        z_extras = c_zohar_and_br[0]["extra_anchors"]
        self.assertEqual(len(z_extras), 2)
        self.assertEqual({e["exact_text"] for e in z_extras}, {"דהא כל יומוי לא אקרי ויחי", "דכל יומוי לא אקרי ויחי"})
        self.assertEqual(
            c_zohar_and_br[0]["source_anchor"]["exact_text"],
            "דהא כל יומי לא אקרי ויחי וכו' בתר דנחת למצרים אקרי ויחי",
        )
        self.assertEqual(c_zohar_and_br[1]["source_anchor"]["exact_text"], "ולא ראה טפת קרי מימיו")

    def test_postpositive_rescue_and_explicit_verse_cue_grounding(self) -> None:
        # Items 2, 9, 10: postpositive `כמ"ש הרמב"ן,`, `פירוש הכתוב תגלנה עצמות דכית`, and plene folding
        self.assertEqual(fold_title_plene("בליקוטי התורה"), "בלקוטי התורה")
        raw3 = "ואברהם ויצחק הי' כמלכים כמ\"ש הרמב\"ן, ויעקב המובחר שבהן הי' כל ימיו בצער."
        is_pp, cue_cs = is_postpositive_authority_span(raw3, raw3.index('הרמב"ן'), raw3.index(", ויעקב"))
        self.assertTrue(is_pp)
        self.assertEqual(raw3[cue_cs : raw3.index(' הרמב"ן')], 'כמ"ש')

        with open_readonly_or_empty_sqlite(":memory:") as con:
            con.execute("INSERT OR REPLACE INTO corpus_meta VALUES ('corpus_epoch', '1')")
            con.execute(
                "INSERT INTO segments (sefaria_ref, sefaria_url, category, he_text, he_consonants, he_ref, word_count) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "Psalms 51:10",
                    "https://www.sefaria.org/Psalms.51.10",
                    "tanach",
                    "תַּשְׁמִיעֵנִי שָׂשׂוֹן וְשִׂמְחָה תָּגֵלְנָה עֲצָמוֹת דִּכִּיתָ׃",
                    "תשמיעני ששון ושמחה תגלנה עצמות דכית",
                    "תהלים נ״א:י׳",
                    6,
                ),
            )
            con.execute(
                "INSERT INTO segments (sefaria_ref, sefaria_url, category, he_text, he_consonants, he_ref, word_count) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "Ramban on Genesis 31:42:1",
                    "https://www.sefaria.org/Ramban_on_Genesis.31.42.1",
                    "rishonim",
                    "אני ה' אלהי אברהם אביך ואלהי יצחק ואת דוד מלכם",
                    "אני ה' אלהי אברהם אביך ואלהי יצחק ואת דוד מלכם",
                    'רמב"ן על בראשית ל״א:מ״ב:א׳',
                    10,
                ),
            )
            con.execute(
                "INSERT INTO segments (sefaria_ref, sefaria_url, category, he_text, he_consonants, he_ref, word_count) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "Ramban on Genesis 25:34:1",
                    "https://www.sefaria.org/Ramban_on_Genesis.25.34.1",
                    "rishonim",
                    "אבל היו האבות כלם כמלכים ומלכי גוים באים לפניהם וכורתים עמהם ברית",
                    "אבל היו האבות כלם כמלכים ומלכי גוים באים לפניהם וכורתים עמהם ברית",
                    'רמב"ן על בראשית כ״ה:ל״ד:א׳',
                    12,
                ),
            )
            con.execute("INSERT INTO segments_fts(segments_fts) VALUES('rebuild')")
            doc: dict[str, Any] = {
                "maamar_id": "test-5676-01",
                "provenance": {"sefaria_ref": "Shem MiShmuel, Vayechi 1"},
                "segments": [
                    {
                        "seg_index": 2,
                        "source_raw": "פירוש הכתוב תגלנה עצמות דכית, היינו עצמות אשר טהרת.",
                    },
                    {
                        "seg_index": 3,
                        "source_raw": raw3,
                    },
                ],
                "citations": [
                    {
                        "citation_id": "cit-cue-test-s03-1",
                        "seg_index": 3,
                        "category": "rishonim",
                        "citation_mode": "paraphrase",
                        "sefaria_ref": 'External:רמב"ן על התורה',
                        "display_ref_he": 'רמב"ן על התורה',
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "source_anchor": {
                            "char_start": raw3.index("ויעקב"),
                            "char_end": len(raw3) - 1,
                            "exact_text": "ויעקב המובחר שבהן הי' כל ימיו בצער",
                        },
                        "verification": {"status": "unconfirmed_marked_circle", "audit_id": "aud-1"},
                    }
                ],
            }
            audits: dict[str, dict[str, Any]] = {}
            cur: sqlite3.Cursor = con.cursor()
            self.assertTrue(ccb.repair_postpositive_misattached_citations(doc, cur, audits, None))
            self.assertTrue(ccb.harvest_explicit_verse_cue_citations(doc, cur, audits, None))
            cits: list[dict[str, Any]] = list(doc["citations"])
            ramban_c = next(c for c in cits if c["citation_id"] == "cit-cue-test-s03-1")
            self.assertEqual(ramban_c["sefaria_ref"], "Ramban on Genesis 25:34:1")
            self.assertEqual(ramban_c["source_anchor"]["exact_text"], "ואברהם ויצחק הי' כמלכים")
            ps_c = next(c for c in cits if c["sefaria_ref"] == "Psalms 51:10")
            self.assertEqual(ps_c["source_anchor"]["exact_text"], "תגלנה עצמות דכית")

    def test_nikud_valency_and_phonological_laws(self) -> None:
        # Items 4, 5, 6, 8 + phonological defects & comma guard
        self.assertEqual(is_phonologically_impossible_nikud("שֶׁלֵּימוּתוּ"), "abstract_ut_3pl_hallucination")
        self.assertIsNone(is_phonologically_impossible_nikud("יָמוּתוּ"))
        self.assertIsNone(is_phonologically_impossible_nikud("הַוִּוידּוּי"))
        self.assertEqual(repair_impossible_phonological_nikud("שֶׁלֵּימוּתוּ"), "שְׁלֵימוּתוֹ")
        self.assertEqual(repair_impossible_phonological_nikud("תְּפִלַּות"), "תְּפִלּוֹת")
        self.assertEqual(repair_impossible_phonological_nikud("מֶה", "לעשות"), "מַה")
        self.assertEqual(repair_impossible_phonological_nikud('"זֹּאת"'), '"זֹאת"')
        from smlib.audits_store import audit_section_for_record

        self.assertEqual(audit_section_for_record({"audit_id": "aud-cit-vc-vayechi-5676-01-s02-01"}), "vayechi")
        self.assertEqual(audit_section_for_record({"audit_id": "aud-cit-ari-vayechi-5676-01-s02-01"}), "vayechi")

        doc = {
            "maamar_id": "test-nikud-01",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": "היינו עצמות אשר טהרת דטהור מתרגם דכי, ניתן על שכמו לתקן, הי' אותו חטא מטרדו ומסלק ממנו, שלרגלי שלימותו, על רישין, שכמו כן",
                    "source_nikud": "הַיְינוּ עֲצָמוֹת אֲשֶׁר טָהֳרַת דְּטָהוֹר מְתַרְגֵּם דְּכִי, נִיתָּן עַל שֶׁכְּמוֹ לְתַקֵּן, הָיָ' אוֹתוֹ חֵטְא מִטְרָדוֹ וּמְסַלֵּק מִמֶּנּוּ, שֶׁלְּרַגְלֵי שֶׁלֵּימוּתוּ, עַל רֵישִׁין, שֶׁכְּמוֹ כֵן",
                }
            ],
            "citations": [],
        }
        with open_readonly_or_empty_sqlite(":memory:") as con:
            self.assertTrue(rnh.apply_post_merge_overlay_to_doc(doc, con.cursor(), {}, shingle_index={}))
        nk = doc["segments"][0]["source_nikud"]
        self.assertIn("אֲשֶׁר טִהַרְתָּ דְּטָהוֹר", nk)
        self.assertIn("עַל שִׁכְמוֹ לְתַקֵּן", nk)
        self.assertIn("מְטָרְדוֹ וּמְסַלֵּק", nk)
        self.assertIn("שְׁלֵימוּתוֹ", nk)
        self.assertIn("עַל רֵישִׁין, שֶׁכְּמוֹ כֵן", nk)

        # Signature classifier covers all new user-report formulations
        self.assertEqual(
            iur.classify_item_signature({"category": "citation", "context": "The actual quote is before this phrase"}),
            "postpositive_misattached_anchor",
        )
        self.assertEqual(
            iur.classify_item_signature({"category": "citation", "context": "The two spans should be merged"}),
            "span_hole",
        )
        self.assertEqual(
            iur.classify_item_signature({"category": "citation", "context": "Shouldn't include first word"}),
            "span_boundary_error",
        )

    def test_align_and_snap_respects_caller_temp_learning_store_and_feedback_miner(self) -> None:
        import tempfile
        from smlib.adaptive_learning import AdaptiveLearningStore
        from smlib.adaptive_patterns import record_pattern_feedback
        from smlib.obligation_ledger import mine_and_record_note88_pattern_feedback

        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "temp_learning.json"
            store = AdaptiveLearningStore.load(lp)
            for idx_src in (1, 2):
                record_pattern_feedback(
                    store,
                    pattern_id="quote_left_edge_particle_stems_he",
                    tokens=["ממש"],
                    action="add",
                    source_id=f"src-{idx_src}",
                    run_id=f"run-{idx_src}",
                )
            store.save()

            seg_raw = "נאמר ממש לא אקרי ויחי בכל ימיו"
            witness_he = "דהא ממש לא אקרי ויחי בגין צערא"
            cit: dict[str, Any] = {
                "citation_id": "cit-temp-store",
                "seg_index": 1,
                "citation_mode": "direct_quote",
                "verification": {"status": "verified_exact"},
                "source_anchor": {
                    "char_start": seg_raw.index("לא אקרי"),
                    "char_end": seg_raw.index(" בכל"),
                    "exact_text": "לא אקרי ויחי",
                },
            }
            changed = ccb.align_and_snap_citation_anchor(cit, seg_raw, witness_he, store=store)
            self.assertTrue(changed)
            self.assertEqual(cit["source_anchor"]["exact_text"], "ממש לא אקרי ויחי")

            sample_raw = (
                "סמך הכתוב לומר פירוש הכתוב תגלנה עצמות דכית, היינו עצמות, "
                'בענין גלות מצרים שישראל שלימים כמ"ש הרמב"ן, ולא ראה קרי, '
                'ובלקוטי התורה מהאר"י ז"ל שבק"ל שנה תיקן.'
            )
            sample_doc = {
                "maamar_id": "vayechi-test-88",
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": sample_raw,
                    }
                ],
                "citations": [
                    {
                        "citation_id": "c1",
                        "seg_index": 1,
                        "category": "tanach",
                        "source_text_available": True,
                        "source_anchor": {
                            "char_start": sample_raw.index("תגלנה עצמות דכית"),
                            "char_end": sample_raw.index("תגלנה עצמות דכית") + len("תגלנה עצמות דכית"),
                            "exact_text": "תגלנה עצמות דכית",
                        },
                    },
                    {
                        "citation_id": "c2",
                        "seg_index": 1,
                        "category": "rishonim",
                        "source_text_available": True,
                        "source_anchor": {
                            "char_start": sample_raw.index("שישראל שלימים"),
                            "char_end": sample_raw.index("שישראל שלימים") + len("שישראל שלימים"),
                            "exact_text": "שישראל שלימים",
                        },
                    },
                    {
                        "citation_id": "c3",
                        "seg_index": 1,
                        "category": "midrash_aggadah",
                        "source_text_available": True,
                        "source_anchor": {
                            "char_start": sample_raw.index("ולא ראה קרי"),
                            "char_end": sample_raw.index("ולא ראה קרי") + len("ולא ראה קרי"),
                            "exact_text": "ולא ראה קרי",
                        },
                    },
                    {
                        "citation_id": "c4",
                        "seg_index": 1,
                        "category": "zohar_kabbalah",
                        "source_text_available": True,
                        "source_anchor": {
                            "char_start": sample_raw.index('שבק"ל שנה תיקן'),
                            "char_end": sample_raw.index('שבק"ל שנה תיקן') + len('שבק"ל שנה תיקן'),
                            "exact_text": 'שבק"ל שנה תיקן',
                        },
                    },
                ],
            }
            rec_n = mine_and_record_note88_pattern_feedback([sample_doc], store, run_id="unit_note88")
            self.assertEqual(rec_n, 7)
            self.assertEqual(mine_and_record_note88_pattern_feedback([sample_doc], store, run_id="unit_note88"), 0)

    def test_seed_sqlite_merges_distinct_witness_windows_for_same_ref(self) -> None:
        import json
        import tempfile
        import bootstrap_local_witness_sqlite as blws

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            sdir = base / "maamarim" / "vayeshev"
            sdir.mkdir(parents=True)
            db_p = base / "sefaria.sqlite"
            for idx, ex in enumerate(
                [
                    "למלכות בלשצר המלך רב הונא אמר שלא יאמרו דברי פיוטין הם",
                    "נמי מתבעי מימר ויוסף הורד מצרימה וכתיב וירד יהודה מאת אחיו אמר בואו ונפזר עצמנו",
                ],
                1,
            ):
                (sdir / f"vayeshev-567{idx}-01.json").write_text(
                    json.dumps(
                        {
                            "maamar_id": f"vayeshev-567{idx}-01",
                            "section_id": "vayeshev",
                            "segments": [{"seg_index": 1, "source_raw": ex}],
                            "citations": [
                                {
                                    "citation_id": f"c{idx}",
                                    "seg_index": 1,
                                    "category": "midrash_aggadah",
                                    "sefaria_ref": "Bereshit Rabbah 85:2",
                                    "display_ref_he": "בראשית רבה פ״ה:ב׳",
                                    "canonical_excerpt_he": ex,
                                    "source_provider": "sefaria",
                                    "source_text_available": True,
                                    "source_anchor": {"char_start": 0, "char_end": 10, "exact_text": ex[:10]},
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            blws.seed_sqlite_from_tracked_witnesses(
                sqlite_path=db_p,
                shards_dir=base / "maamarim",
                quote_memory_path=base / "none.json",
                report_path=base / "rep.json",
                dry_run=False,
            )
            with open_readonly_or_empty_sqlite(db_p) as con:
                row = con.execute("SELECT he_text FROM segments WHERE sefaria_ref='Bereshit Rabbah 85:2'").fetchone()
                self.assertIsNotNone(row)
                self.assertIn("בלשצר המלך", row[0])
                self.assertIn("בואו ונפזר עצמנו", row[0])


if __name__ == "__main__":
    unittest.main()
