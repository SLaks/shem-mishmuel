"""Offline regression tests for Agentic Review Loop Wave 2 (Note 97) Sanity & Sample 2 generalizations."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import hebrew_ref_resolver as hrr
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import source_license_resolver as slr
import temporal_selfref_resolver as tsr
from smlib import citation_graph as cg
from smlib import hebrew_norm as hn
from smlib.io import open_sqlite


class TestAgenticLoopIter2Fixes(unittest.TestCase):
    def test_sanity_c1_no_destructive_external_demotion_and_chumash_rashi_rescue(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "mini.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, category TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
                rashi_gen = "כתנתו - זה חלוק וכן פירשו רבותינו"
                rashi_shab = "כתנתו זה חלוק"
                for ref_s, bk, txt in (
                    ("Rashi on Genesis 37:23:1", 'רש"י', rashi_gen),
                    ("Rashi on Shabbat 140a:20:2", 'רש"י', rashi_shab),
                ):
                    cons = hn.norm_cons(txt)
                    con.execute("INSERT INTO segments VALUES (?, ?, ?, 'rishonim', ?, ?)", (ref_s, bk, txt, cons, bk))
                    con.execute("INSERT INTO segments_fts (sefaria_ref, he_consonants) VALUES (?, ?)", (ref_s, cons))
                con.commit()

            raw = 'וברש"י כתנתו זה חלוק וכן כתוב מעט אור ידחה הרבה מן החושך בזוהר'
            s1 = raw.index("כתנתו")
            s2 = raw.index("מעט אור")
            doc: dict[str, Any] = {
                "maamar_id": "vayeshev-5677-02",
                "section_id": "vayeshev",
                "segments": [{"seg_index": 1, "source_raw": raw, "source_nikud": raw}],
                "citations": [
                    {
                        "citation_id": "cit-rashi-talmud",
                        "seg_index": 1,
                        "category": "rishonim",
                        "citation_mode": "direct_quote",
                        "sefaria_ref": "Rashi on Shabbat 140a:20:2",
                        "display_ref_he": 'רש"י על שבת ק״מ ע״א',
                        "canonical_excerpt_he": rashi_shab,
                        "source_text_available": True,
                        "source_anchor": {
                            "char_start": s1,
                            "char_end": s1 + len("כתנתו זה חלוק"),
                            "exact_text": "כתנתו זה חלוק",
                        },
                    },
                    {
                        "citation_id": "cit-chovot-valid",
                        "seg_index": 1,
                        "category": "rishonim",
                        "citation_mode": "paraphrase",
                        "sefaria_ref": "Duties of the Heart, Fifth Treatise on Devotion 5:13",
                        "display_ref_he": "חובות הלבבות, שער יחוד המעשה ה׳:י״ג",
                        "canonical_excerpt_he": "מעט מן האור דוחה הרבה מן החשך",
                        "source_text_available": True,
                        "source_anchor": {
                            "char_start": s2,
                            "char_end": s2 + len("מעט אור ידחה הרבה מן החושך"),
                            "exact_text": "מעט אור ידחה הרבה מן החושך",
                        },
                    },
                ],
            }
            with open_sqlite(db_p, readonly=True) as con:
                ccb.enforce_primary_source_honesty(doc, con.cursor(), {}, slr.SourceLicenseResolver.empty())
            # 1. Chumash Rashi preferred over Talmud Rashi in Parshat Vayeshev
            self.assertEqual(doc["citations"][0]["sefaria_ref"], "Rashi on Genesis 37:23:1")
            # 2. Valid Duties of the Heart citation NEVER demoted to External:זוהר הקדוש on FTS miss!
            self.assertEqual(
                doc["citations"][1]["sefaria_ref"],
                "Duties of the Heart, Fifth Treatise on Devotion 5:13",
            )

    def test_sanity_c2_group_angle_preserved_while_cross_maamar_entity_leak_blocked(self) -> None:
        maamar_txt = "והנה בחנוכה עיקר העבודה הוא בירור הניצוצות הקדושים מתוך גלות יון"
        group_ctx = maamar_txt + " חושך זה יון"
        self.assertTrue(
            cg.is_angle_label_grounded_in_maamar(
                "בירור הניצוצות מיון",
                maamar_txt,
                citation_context_he=group_ctx,
            )
        )
        # Cross-maamar leak mentioning 'יעקב' when maamar never mentions Yaakov must be rejected
        self.assertFalse(
            cg.is_angle_label_grounded_in_maamar(
                "שלוות יעקב כעולם הבא ותפיסת חז״ל",
                maamar_txt,
                citation_context_he=group_ctx,
            )
        )

    def test_wave2_phonological_laws_ut_ot_agreement_and_segment_witness_nikud(self) -> None:
        # 1. def_article_patach_missing_dagesh (`הַקֵץ -> הַקֵּץ`)
        self.assertEqual(hn.is_phonologically_impossible_nikud("ה\u05b7ק\u05b5ץ"), "def_article_patach_missing_dagesh")
        self.assertEqual(hn.repair_impossible_phonological_nikud("ה\u05b7ק\u05b5ץ"), "ה\u05b7ק\u05bc\u05b5ץ")

        # 2. garbled_chataf_vav_shuruk (`צַעֲורֻן -> צַעֲרוּן`)
        bad_tza = "צ\u05b7ע\u05b2ור\u05bbן"
        self.assertEqual(hn.is_phonologically_impossible_nikud(bad_tza), "garbled_chataf_vav_shuruk")
        self.assertEqual(hn.repair_impossible_phonological_nikud(bad_tza), "צ\u05b7עו\u05b9ר\u05bbן")

        # 3. reduplicated_root_dagesh_after_shva (`מְמַשְׁמֵּשׁ -> מְמַשְׁמֵשׁ`)
        bad_mem = "מ\u05b0מ\u05b7ש\u05c1\u05b0מ\u05bc\u05b5ש\u05c1"
        self.assertEqual(hn.is_phonologically_impossible_nikud(bad_mem), "reduplicated_root_dagesh_after_shva")
        self.assertEqual(hn.repair_impossible_phonological_nikud(bad_mem), "מ\u05b0מ\u05b7ש\u05c1\u05b0מ\u05b5ש\u05c1")

        # 4. Contextual `-יוּת` vs `-יּוֹת` agreement + same-segment cited Aramaic projection (`רֵחַיִם -> רָחִים`)
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "mini.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, category TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                con.commit()
            doc: dict[str, Any] = {
                "maamar_id": "vayeshev-5678-01",
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "לכחות החיצוניות והחיצוניות הרי מתקרב שיצחק רחים לעשו",
                        "source_nikud": (
                            "ל\u05b7כ\u05bc\u05b9חו\u05b9ת ה\u05b7ח\u05b4יצו\u05b9נ\u05b4י\u05bcו\u05bcת "
                            "ו\u05b0ה\u05b7ח\u05b4יצו\u05b9נ\u05b4י\u05bcו\u05b9ת ה\u05b2ר\u05b5י מ\u05b4ת\u05b0ק\u05b8ר\u05b5ב "
                            "ש\u05c1\u05b6י\u05bc\u05b4צ\u05b0ח\u05b8ק ר\u05b5ח\u05b7י\u05b4ם ל\u05b0ע\u05b5ש\u05c2\u05b8ו"
                        ),
                    }
                ],
                "citations": [
                    {
                        "citation_id": "cit-z-1",
                        "seg_index": 1,
                        "category": "zohar_kabbalah",
                        "sefaria_ref": "Zohar 1:180a:1",
                        "canonical_excerpt_he": "ד\u05bc\u05b0י\u05b4צ\u05b0ח\u05b8ק ר\u05b8ח\u05b4ים ל\u05b5יה\u05bc ל\u05b0ע\u05b5ש\u05c2\u05b8ו",
                        "source_anchor": {"char_start": 0, "char_end": 6, "exact_text": "לכחות"},
                    }
                ],
            }
            with open_sqlite(db_p, readonly=True) as con:
                rnh.apply_post_merge_overlay_to_doc(doc, con.cursor(), {}, shingle_index={})
            nk = doc["segments"][0]["source_nikud"]
            self.assertIn("ל\u05b7כ\u05bc\u05b9חו\u05b9ת ה\u05b7ח\u05b4יצו\u05b9נ\u05b4י\u05bcו\u05b9ת", nk)
            self.assertIn("ו\u05b0ה\u05b7ח\u05b4יצו\u05b9נ\u05b4י\u05bcו\u05bcת ה\u05b2ר\u05b5י", nk)
            self.assertIn("ר\u05b8ח\u05b4ים", nk)

    def test_rt_lehabi_yid_years_selfref_guards_and_opening_anchor_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "lrn.json"
            rts = rtr.extract_rashei_tevos(
                'בספר המגיד להב"י ולב"י ולהרח"ו וכן הלימוד שבי"ד שנים בישיבה',
                maamar_id="m1",
                seg_index=1,
                contextual_overrides={},
                learning_path=lp,
            )
            by_a = {r["abbr"]: r["expanded_he"] for r in rts}
            self.assertEqual(by_a.get('להב"י'), "להבית יוסף")
            self.assertEqual(by_a.get('ולב"י'), "ולבית יוסף")
            self.assertEqual(by_a.get('ולהרח"ו'), 'ולהרח"ו (רבי חיים ויטאל)')
            self.assertEqual(by_a.get('שבי"ד'), "שבארבעה עשר")

        # Arba Parshiyos liturgical ref
        self.assertIn("פרשת זכור", hrr.resolve_hebrew_ref("Siddur Ashkenaz, Shabbat, Parashat Zachor"))

        # Self-refs: drop 'ביום הראשון' and bare 'כמ"ש ויגש' + sync mavo.opening_anchor & occasion
        raw_s = 'ביום הראשון של חנוכה וכמ"ש ויגש אותם אליו במגילה יא ע"א'
        doc2: dict[str, Any] = {
            "maamar_id": "vaeschanan-5676-05",
            "section_id": "vaeschanan",
            "year": 5676,
            "occasion": 'שבת נחמו שנת תשרע"ו',
            "mavo": {
                "opening_anchor": {
                    "display_ref_he": "תענית ז׳ ע״ב",
                    "sefaria_ref": "Taanit 7b 10",
                    "sefaria_url": "https://www.sefaria.org/Taanit.7b.10",
                    "focus_quote_he": "כל העוסק בתורה לשמה",
                }
            },
            "segments": [{"seg_index": 1, "source_raw": raw_s, "source_nikud": raw_s}],
            "self_refs": [
                {
                    "self_ref_id": "sr-1",
                    "seg_index": 1,
                    "target_maamar_id": "chanukah-5672-01",
                    "source_anchor": {"char_start": 0, "char_end": len("ביום הראשון"), "exact_text": "ביום הראשון"},
                },
                {
                    "self_ref_id": "sr-2",
                    "seg_index": 1,
                    "target_maamar_id": "vayigash-5674-01",
                    "source_anchor": {
                        "char_start": raw_s.index('כמ"ש ויגש'),
                        "char_end": raw_s.index('כמ"ש ויגש') + len('כמ"ש ויגש'),
                        "exact_text": 'כמ"ש ויגש',
                    },
                },
            ],
            "citations": [
                {
                    "citation_id": "cit-ext-dup",
                    "seg_index": 1,
                    "category": "bavli",
                    "sefaria_ref": "External:מגילה יא ע״א",
                    "display_ref_he": "מגילה י״א ע״א",
                    "source_text_available": False,
                    "source_anchor": {"char_start": 0, "char_end": 11, "exact_text": "ביום הראשון"},
                    "diyuk_check": {"diyuk_phrase_he": "ק אבי אדמו", "in_source": False},
                },
                {
                    "citation_id": "cit-meg",
                    "seg_index": 1,
                    "category": "bavli",
                    "cited_via": [
                        {
                            "citation_id": "cit-ext-dup",
                            "sefaria_ref": "External:מגילה יא ע״א",
                            "display_ref_he": "מגילה י״א ע״א",
                        }
                    ],
                    "sefaria_ref": "Megillah 11a:6",
                    "sefaria_url": "https://www.sefaria.org/Megillah.11a.6",
                    "display_ref_he": "מגילה י״א ע״א (קטע פ״ח)",
                    "canonical_excerpt_he": "לא מאסתים ולא געלתים לכלותם",
                    "source_text_available": True,
                    "verification": {"status": "verified_exact"},
                    "source_anchor": {"char_start": 0, "char_end": 11, "exact_text": "ביום הראשון"},
                },
            ],
        }
        tsr.sanitize_shard_self_refs(doc2)
        self.assertEqual(doc2["self_refs"], [])

        doc2["citations"].append(
            {
                "citation_id": "cit-arizal-keep",
                "seg_index": 1,
                "category": "zohar_kabbalah",
                "sefaria_ref": "External:ליקוטי תורה להאריז״ל",
                "display_ref_he": "ליקוטי תורה להאריז״ל",
                "source_text_available": False,
                "source_anchor": {"char_start": 0, "char_end": 11, "exact_text": "ביום הראשון"},
            }
        )
        ccb.sync_shard_citation_invariants(doc2, {})
        self.assertEqual([c["citation_id"] for c in doc2["citations"]], ["cit-meg", "cit-arizal-keep"])
        self.assertNotIn("cited_via", doc2["citations"][0])
        self.assertEqual(doc2["citations"][0]["display_ref_he"], "מגילה י״א ע״א")

        ccb.resync_opening_catalyst(doc2)
        self.assertEqual(doc2["occasion"], 'שבת נחמו שנת תרע"ו')
        self.assertEqual(doc2["mavo"]["opening_anchor"]["sefaria_ref"], "Megillah 11a:6")


if __name__ == "__main__":
    unittest.main()
