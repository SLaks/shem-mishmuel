#!/usr/bin/env python3
"""Regression tests for all systemic fixes motivated by the 31-item Vayigash user report."""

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

import citation_chain_builder as ccb
import extract_vague_refs as evr
import ingest_user_report as iur
import repair_nikud_and_homographs as rnh
import temporal_selfref_resolver as tsr
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.citation_graph import (
    cluster_angles_for_base_ref,
    ensure_citation_graph_schema,
    is_clean_angle_label_he,
    upsert_graph_edge,
    upsert_graph_node,
)
from smlib.citation_matcher import close_citation_spans, find_anchor_span_in_segment
from smlib.editorial_sync import sync_segment_editorial
from smlib.hebrew_text import strip_diacritics
from smlib.io import bump_sqlite_corpus_epoch, open_sqlite
from smlib.quote_worthiness import evaluate_citation_worthiness
from smlib.works_registry import get_works_registry


def _make_min_sqlite(db_path: Path) -> None:
    with open_sqlite(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT DEFAULT '',
                category TEXT NOT NULL DEFAULT 'midrash',
                he_text TEXT NOT NULL DEFAULT '',
                he_ref TEXT DEFAULT '',
                word_count INTEGER NOT NULL DEFAULT 10
            )
            """
        )
        conn.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
        conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
        conn.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")
        rows = [
            (
                "Genesis 45:3",
                "tanach",
                "וַיֹּאמֶר יוֹסֵף אֶל־אֶחָיו אֲנִי יוֹסֵף הַעוֹד אָבִי חָי וְלֹא־יָכְלוּ אֶחָיו לַעֲנוֹת אֹתוֹ כִּי נִבְהֲלוּ מִפָּנָיו",
                "בראשית מ״ה:ג׳",
            ),
            (
                "Isaiah 61:9",
                "tanach",
                "וְנוֹדַע בַּגּוֹיִם זַרְעָם וְצֶאֱצָאֵיהֶם בְּתוֹךְ הָעַמִּים כׇּל־רֹאֵיהֶם יַכִּירוּם כִּי הֵם זֶרַע בֵּרַךְ יְהֹוָה",
                "ישעיהו ס״א:ט׳",
            ),
            (
                "Niddah 20b",
                "bavli",
                "אלא אין לו לדיין אלא מה שעיניו רואות",
                "נדה כ׳ ע״ב",
            ),
            (
                "Sukkah 52b",
                "bavli",
                "ארבעה חרשים משיח בן דוד ומשיח בן יוסף ואליהו וכהן צדק",
                "סוכה נ״ב ע״ב",
            ),
            (
                "Bereshit Rabbah 93:10",
                "midrash",
                "אוי לנו מיום הדין אוי לנו מיום התוכחה ומוכיח כל אחד ואחד כמו שהוא",
                "בראשית רבה צ״ג:י׳",
            ),
            (
                "Midrash Tanchuma (Buber), Shoftim 7:2",
                "midrash",
                "וקרבתי אליכם למשפט אוי לנו מיום הדין",
                "מדרש תנחומא (בובר), שופטים ז׳:ב׳",
            ),
            (
                "Rashi on Genesis 1:1:3",
                "commentary",
                "שיתף מדת רחמים ובראו",
                "רש״י על בראשית א׳:א׳:ג׳",
            ),
            (
                "Zohar, Tetzaveh 15:1",
                "zohar_kabbalah",
                "הַאי הוּא הָדָר. וּמַאן אִיהוּ הָדָר. אֶלָּא דָּא צַדִּיק.",
                "זוהר הקדוש, תצוה ט״ו:א׳",
            ),
            (
                "Zohar, Tetzaveh 15:2",
                "zohar_kabbalah",
                "אֲמַאי אִקְרֵי הָדָר. דְּכָל הִדּוּרָא דְּגוּפָא בֵּיהּ תַּלְיָא וְלָא אִשְׁתְּכַח הִדּוּרָא לְגוּפָא אֶלָּא בֵּיהּ",
                "זוהר הקדוש, תצוה ט״ו:ב׳",
            ),
            (
                "Rashi on Ketubot 111a",
                "commentary",
                "שלא ירבו בתחנונים יותר מדי",
                "רש״י על כתובות קי״א א׳",
            ),
            (
                "Bereshit Rabbah 98:2",
                "midrash",
                "נעשיתם אגודה אחת התקינו עצמכם לגאולה",
                "בראשית רבה צ״ח:ב׳",
            ),
        ]
        for sref, cat, htxt, href in rows:
            wc = len(htxt.split())
            conn.execute(
                "INSERT INTO segments (sefaria_ref, category, he_text, he_ref, word_count) VALUES (?, ?, ?, ?, ?)",
                (sref, cat, htxt, href, wc),
            )
            conn.execute("INSERT INTO seg_he_refs VALUES (?, ?)", (sref, href))
            conn.execute(
                "INSERT INTO segments_fts VALUES (?, ?)",
                (sref, strip_diacritics(htxt).replace("\u05be", " ")),
            )
        bump_sqlite_corpus_epoch(conn)
        conn.commit()


class TestVayigash31SystemicFixes(unittest.TestCase):
    def test_angle_label_uses_clean_surface_words_never_folded_stems(self) -> None:
        self.assertFalse(is_clean_angle_label_he("כיוון: סרת · תירוצימ · ראיית"))
        self.assertTrue(is_clean_angle_label_he("תשובה מתוך מאור הפנים"))
        self.assertTrue(is_clean_angle_label_he("כיוון 1"))
        self.assertTrue(is_clean_angle_label_he("כיוון: ע\"כ · ה'"))

        with tempfile.TemporaryDirectory() as td:
            g_db = Path(td) / "graph.sqlite"
            with open_sqlite(g_db) as gconn:
                ensure_citation_graph_schema(gconn)
                bref = "Bereshit Rabbah 93:10"
                upsert_graph_node(
                    gconn,
                    ref_key=bref,
                    node_kind="canonical_source",
                    source_table="segments",
                    display_ref_he="בראשית רבה צ״ג:י׳",
                )
                upsert_graph_node(
                    gconn,
                    ref_key="sm:vayigash-5675-02:s1",
                    node_kind="shem_mishmuel",
                    source_table="shem_mishmuel",
                    display_ref_he="ויגש תרע״ה ב׳ א׳",
                )
                upsert_graph_edge(
                    gconn,
                    base_ref=bref,
                    related_ref="sm:vayigash-5675-02:s1",
                    edge_kind="sm_expounds_primary",
                    angle_stems=["תשוב", "פנימ", "תירוצימ"],
                    source_origin="stage0",
                )
                groups = cluster_angles_for_base_ref(
                    gconn,
                    bref,
                    surface_phrases_by_rel={"sm:vayigash-5675-02:s1": "הבדל תואר הפנים והתשובה מתוך הכרת המהות"},
                )
                self.assertEqual(len(groups), 1)
                lbl = groups[0]["label_he"]
                self.assertTrue(is_clean_angle_label_he(lbl), msg=f"Garbled label emitted: {lbl!r}")
                self.assertNotIn("תירוצימ", lbl)

    def test_span_boundary_trimmers_and_win2_tanach_cue(self) -> None:
        raw_1 = "ולא יכלו אחיו לענות אותו כי נבהלו מפניו, ולא נאמר"
        c1 = [
            {
                "citation_id": "c1",
                "seg_index": 1,
                "sefaria_ref": "Genesis 45:3",
                "canonical_excerpt_he": "וְלֹא־יָכְלוּ אֶחָיו לַעֲנוֹת אֹתוֹ כִּי נִבְהֲלוּ מִפָּנָיו",
                "source_anchor": {"char_start": 0, "char_end": len(raw_1), "exact_text": raw_1},
            }
        ]
        self.assertTrue(close_citation_spans(raw_1, c1, seg_index=1))
        self.assertEqual(c1[0]["source_anchor"]["exact_text"], "ולא יכלו אחיו לענות אותו כי נבהלו מפניו")

        raw_17 = 'כי, אין לדיין אלא מה שעיניו רואות, אך כ"ז בדין'
        c17 = [
            {
                "citation_id": "c17",
                "seg_index": 1,
                "sefaria_ref": "Niddah 20b",
                "canonical_excerpt_he": "אלא אין לו לדיין אלא מה שעיניו רואות",
                "source_anchor": {"char_start": 0, "char_end": len(raw_17), "exact_text": raw_17},
            }
        ]
        self.assertTrue(close_citation_spans(raw_17, c17, seg_index=1))
        self.assertEqual(c17[0]["source_anchor"]["exact_text"], "אין לדיין אלא מה שעיניו רואות")

        raw_25 = 'שלא נדחק את הקץ שפירש"י שלא ירבו בתחנונים יותר מדי.'
        c25 = [
            {
                "citation_id": "c25",
                "seg_index": 10,
                "sefaria_ref": "Rashi on Ketubot 111a",
                "canonical_excerpt_he": "שלא ירבו בתחנונים יותר מדי",
                "source_anchor": {
                    "char_start": raw_25.index("הקץ"),
                    "char_end": raw_25.index("."),
                    "exact_text": 'הקץ שפירש"י שלא ירבו בתחנונים יותר מדי',
                },
            }
        ]
        self.assertTrue(close_citation_spans(raw_25, c25, seg_index=10))
        self.assertEqual(c25[0]["source_anchor"]["exact_text"], "שלא ירבו בתחנונים יותר מדי")

        raw_26 = "ובמדרש פ' ויחי נעשיתם אגודה אחת התקינו עצמיכם לגאולה"
        c26 = [
            {
                "citation_id": "c26",
                "seg_index": 10,
                "sefaria_ref": "Bereshit Rabbah 98:2",
                "canonical_excerpt_he": "נעשיתם אגודה אחת התקינו עצמכם לגאולה",
                "source_anchor": {
                    "char_start": raw_26.index("ויחי"),
                    "char_end": len(raw_26),
                    "exact_text": "ויחי נעשיתם אגודה אחת התקינו עצמיכם לגאולה",
                },
            }
        ]
        self.assertTrue(close_citation_spans(raw_26, c26, seg_index=10))
        self.assertEqual(c26[0]["source_anchor"]["exact_text"], "נעשיתם אגודה אחת התקינו עצמיכם לגאולה")

        raw_10 = "לעתיד כתיב ונקוטותם בפניכם"
        res10 = find_anchor_span_in_segment(raw_10, "וְנָקֹֽטּוּ בִּפְנֵיכֶם")
        if res10 is None:
            self.fail("Expected win==2 cue match on ונקוטותם בפניכם")
        cs10, ce10, _mtype10, _cov10 = res10
        self.assertEqual(raw_10[cs10:ce10], "ונקוטותם בפניכם")

    def test_quote_worthiness_pruning_and_curly_quote_gating(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            _make_min_sqlite(db_p)
            store = AdaptiveLearningStore.load(Path(td) / "missing_learn.json")
            reg = get_works_registry()
            with open_sqlite(db_p, readonly=True) as conn:
                cur = conn.cursor()

                # #23 Bare introducer glue
                c23 = {
                    "citation_id": "c23",
                    "citation_mode": "paraphrase",
                    "sefaria_ref": "Midrash Tanchuma 1:1",
                    "canonical_excerpt_he": "ואתה שלום וביתך שלום",
                    "source_anchor": {"char_start": 0, "char_end": 23, "exact_text": 'והנה ידוע מה שאמרו ז"ל'},
                }
                dec23 = evaluate_citation_worthiness(
                    c23, 'והנה ידוע מה שאמרו ז"ל בפסוק', seg_citations=[c23], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertFalse(dec23.keep)

                # #13 Explicit work mismatch (`ובזוה"ק` attributed to Tzror HaMor)
                c13 = {
                    "citation_id": "c13",
                    "citation_mode": "implicit_allusion",
                    "sefaria_ref": "Tzror HaMor on Torah, Genesis 5:1:1",
                    "canonical_excerpt_he": "מתושלח הצדיק",
                    "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": 'שהי\' ציס"ע ובזוה"ק'},
                }
                dec13 = evaluate_citation_worthiness(
                    c13, 'שהי\' ציס"ע ובזוה"ק', seg_citations=[c13], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertFalse(dec13.keep)

                # Compatible trailing authority (`במדרש` in Midrash citation) must NOT be falsely rejected
                c_mid = {
                    "citation_id": "c_mid",
                    "citation_mode": "paraphrase",
                    "category": "midrash_aggadah",
                    "sefaria_ref": "Bereshit Rabbah 93:10",
                    "canonical_excerpt_he": "אוי לנו מיום הדין במדרש",
                    "source_anchor": {"char_start": 0, "char_end": 23, "exact_text": "אוי לנו מיום הדין במדרש"},
                }
                dec_mid = evaluate_citation_worthiness(
                    c_mid, "אוי לנו מיום הדין במדרש", seg_citations=[c_mid], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertTrue(dec_mid.keep)

                # Explicit cue with שֶׁבְּ prefix (`שבמדרש`) must be recognized so direct_quote stays allowed
                seg_sh = "וזהו שבמדרש אוי לנו מיום הדין ויערוך לפני כל אחד ואחד"
                c_sh = {
                    "citation_id": "c_sh",
                    "citation_mode": "direct_quote",
                    "category": "midrash_aggadah",
                    "sefaria_ref": "Bereshit Rabbah 93:10",
                    "canonical_excerpt_he": "אוי לנו מיום הדין אוי לנו מיום התוכחה",
                    "source_anchor": {"char_start": 12, "char_end": 29, "exact_text": "אוי לנו מיום הדין"},
                }
                dec_sh = evaluate_citation_worthiness(
                    c_sh, seg_sh, seg_citations=[c_sh], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertTrue(dec_sh.keep)
                self.assertEqual(dec_sh.recommended_mode, "direct_quote")

                # #30 Unattributed prose echo near Sukkah 52b
                seg30 = "ארבעה חרשים משיח בן דוד ומשיח בן יוסף יהי' משיח בן יוסף שעל ידו יהי' כל"
                c30a = {
                    "citation_id": "c30a",
                    "citation_mode": "paraphrase",
                    "sefaria_ref": "Sukkah 52b",
                    "canonical_excerpt_he": "משיח בן דוד ומשיח בן יוסף",
                    "source_anchor": {
                        "char_start": 0,
                        "char_end": 39,
                        "exact_text": "ארבעה חרשים משיח בן דוד ומשיח בן יוסף",
                    },
                }
                c30b = {
                    "citation_id": "c30b",
                    "citation_mode": "implicit_allusion",
                    "sefaria_ref": "Zohar, Pinchas 84:53",
                    "canonical_excerpt_he": "דאיהו תחות דרועוי דמלכא",
                    "source_anchor": {
                        "char_start": 40,
                        "char_end": len(seg30),
                        "exact_text": "יהי' משיח בן יוסף שעל ידו יהי' כל",
                    },
                }
                dec30 = evaluate_citation_worthiness(
                    c30b, seg30, seg_citations=[c30a, c30b], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertFalse(dec30.keep)
                dec30a = evaluate_citation_worthiness(
                    c30a, seg30, seg_citations=[c30a, c30b], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertTrue(dec30a.keep)

                # #31 Unattributed >= 6 word paraphrase < 0.85 alignment -> no curly quotes
                seg31 = "משיחים משיח בן יוסף ומשיח בן דוד, ומשיח בן יוסף"
                c31 = {
                    "citation_id": "c31",
                    "citation_mode": "paraphrase",
                    "sefaria_ref": "Sukkah 52b",
                    "canonical_excerpt_he": "ארבעה חרשים משיח בן דוד ומשיח בן יוסף ואליהו וכהן צדק",
                    "source_anchor": {"char_start": 0, "char_end": len(seg31), "exact_text": seg31},
                }
                dec31 = evaluate_citation_worthiness(
                    c31, seg31, seg_citations=[c31], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertTrue(dec31.keep)
                self.assertFalse(dec31.allow_quotes)
                seg_obj = {"seg_index": 9, "source_raw": seg31, "source_nikud": seg31, "editorial": {"punct_edits": []}}
                sync_segment_editorial(seg_obj, [c31], [])
                quote_chars = [
                    e.get("insert") for e in seg_obj["editorial"]["punct_edits"] if e.get("insert") in ("”", "“")
                ]
                self.assertEqual(quote_chars, [])

                # Chronology guard: a later Tier 6 Acharon quoting Chazal must never echo-prune Tier 2 Bavli
                c_late = {
                    "citation_id": "c_late",
                    "citation_mode": "implicit_allusion",
                    "category": "acharonim_chassidus",
                    "sefaria_ref": "Machshavot Charutz 9:7",
                    "source_text_available": True,
                    "canonical_excerpt_he": 'ומשיח בן יוסף יהרג (סוכה נ"ב ע"ב) אבל משיח בן דוד ינצחנו',
                    "source_anchor": {"char_start": 0, "char_end": 1, "exact_text": "מ"},
                }
                dec31_late = evaluate_citation_worthiness(
                    c31, seg31, seg_citations=[c31, c_late], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertTrue(dec31_late.keep)
                self.assertFalse(dec31_late.allow_quotes)
                self.assertEqual(dec31_late.reason, "unattributed_paraphrase_no_quotes")

                # Proclitic / registry explicit cues must be recognized without truncating or bleeding across clauses
                from smlib.quote_worthiness import has_local_explicit_cue

                for seg_txt, anchor_txt, sref in (
                    ('ובהרמ"ז דלשון חשך', 'ובהרמ"ז דלשון חשך', "Mikdash Melekh, RaMaZ Commentary on Zohar 2:192b:18"),
                    ("כמפורש ביוסיפון שהיו מכריחים", "כמפורש ביוסיפון שהיו מכריחים", "External:ספר יוסיפון"),
                    ('שמעתי מכ"ק אבי אדומו"ר זצ"ל', 'שמעתי מכ"ק אבי אדומו"ר זצ"ל', "External:אבני נזר"),
                    ('והמהר"ל דפירוד הלבבות', 'והמהר"ל דפירוד הלבבות', 'External:מהר"ל מפראג'),
                    ('עפ"י דברי האריז"ל שהטעם', 'עפ"י דברי האריז"ל שהטעם', "Pri Etz Chaim, Gate of The New Month 4:5"),
                ):
                    self.assertTrue(
                        has_local_explicit_cue(
                            {
                                "citation_id": "cit-cue-test",
                                "sefaria_ref": sref,
                                "source_anchor": {
                                    "char_start": 0,
                                    "char_end": len(anchor_txt),
                                    "exact_text": anchor_txt,
                                },
                            },
                            seg_txt,
                        ),
                        f"Expected explicit cue recognition for {anchor_txt}",
                    )

                # Named-work & sham short locus citations must NOT be dropped as bare_introducer_glue
                for loc_txt, loc_ref in (
                    ("כמבואר ביוסיפון", "Wikisource:יוסיפון/קינת יוסף/טעמים#15"),
                    ('בתקה"ז שם', "Tikkunei Zohar 57:2"),
                ):
                    c_loc = {
                        "citation_id": "cit-loc",
                        "citation_mode": "paraphrase",
                        "category": "acharonim_chassidus" if "יוסיפון" in loc_txt else "zohar_kabbalah",
                        "sefaria_ref": loc_ref,
                        "source_anchor": {"char_start": 0, "char_end": len(loc_txt), "exact_text": loc_txt},
                    }
                    dec_loc = evaluate_citation_worthiness(
                        c_loc, loc_txt, seg_citations=[c_loc], sqlite_cur=cur, store=store, reg=reg
                    )
                    self.assertTrue(dec_loc.keep, f"Expected named-work locus {loc_txt} to be kept: {dec_loc}")

                # Clause-clipped disambiguation: preceding clause naming Rashi must not trigger era_mismatch on Tosafot
                seg_tos = 'פירש"י שנטל, ולתוס\' על פתח חצירו ברה"ר'
                cs_tos = seg_tos.index("ולתוס'")
                c_tos = {
                    "citation_id": "cit-tos",
                    "citation_mode": "paraphrase",
                    "category": "rishonim",
                    "sefaria_ref": "Tosafot on Shabbat 21b:8:1",
                    "canonical_excerpt_he": "על פתח חצירו ברשות הרבים",
                    "source_anchor": {
                        "char_start": cs_tos,
                        "char_end": len(seg_tos),
                        "exact_text": seg_tos[cs_tos:],
                    },
                }
                dec_tos = evaluate_citation_worthiness(
                    c_tos, seg_tos, seg_citations=[c_tos], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertTrue(dec_tos.keep, f"Expected Tosafot after Rashi clause to be kept: {dec_tos}")

                # _registry_cue_index acronyms not in static list (`ושל"ה`) must still match cleanly
                self.assertTrue(
                    has_local_explicit_cue(
                        {
                            "citation_id": "cit-reg-acro",
                            "sefaria_ref": "Shnei Luchot HaBrit 1:1",
                            "source_anchor": {
                                "char_start": 0,
                                "char_end": 18,
                                "exact_text": 'ושל"ה הקדוש כתב כן',
                            },
                        },
                        'ושל"ה הקדוש כתב כן',
                    )
                )

                # WorksRegistry work_abbreviations self-match + narrative "על <author>" on Tier <= 2 Bavli
                res_abbr = reg.disambiguate_ambiguous_work(
                    "Or HaChaim on Genesis 1:1:1",
                    'באור החיים הקדוש ורש"י',
                    store=store,
                    sqlite_cur=cur,
                )
                self.assertTrue(res_abbr["compatible"])
                res_narr = reg.disambiguate_ambiguous_work(
                    "Sukkah 28a:7",
                    "אמר על יהודה בן תימא דבר זה",
                    store=store,
                    sqlite_cur=cur,
                )
                self.assertTrue(
                    res_narr["compatible"],
                    f"Narrative 'על <author>' leaked into Tier<=2 Bavli: {res_narr}",
                )

                # Trailing parenthetical author mismatch right after exact (`מדבר בזה (רש"י)`) must reject late work
                seg_par = 'מדבר בזה (רש"י)'
                c_par = {
                    "citation_id": "cit-par-mismatch",
                    "citation_mode": "paraphrase",
                    "category": "acharonim_chassidus",
                    "sefaria_ref": "Or HaChaim on Genesis 1:1:1",
                    "source_anchor": {"char_start": 0, "char_end": len("מדבר בזה"), "exact_text": "מדבר בזה"},
                }
                dec_par = evaluate_citation_worthiness(
                    c_par, seg_par, seg_citations=[c_par], sqlite_cur=cur, store=store, reg=reg
                )
                self.assertFalse(dec_par.keep)
                self.assertTrue(dec_par.reason.startswith("era_mismatch:"), dec_par.reason)

                # Multi-word quoted registry cues and parenthetical Gra/HaGaon cues must match
                for cue_seg, cue_anc, cue_ref in (
                    ('ובכתבי האר"י מבואר עניין זה', 'ובכתבי האר"י מבואר עניין זה', "Pri Etz Chaim 1:1"),
                    ('ובהגר"א מווילנא פירש כן', 'ובהגר"א מווילנא פירש כן', "Shenot Eliyahu 1:1"),
                ):
                    self.assertTrue(
                        has_local_explicit_cue(
                            {
                                "citation_id": "cit-multi-reg",
                                "sefaria_ref": cue_ref,
                                "source_anchor": {"char_start": 0, "char_end": len(cue_anc), "exact_text": cue_anc},
                            },
                            cue_seg,
                        ),
                        f"Expected registry cue recognition for {cue_seg}",
                    )

    def test_corpus_quote_memory_eligibility_boundaries(self) -> None:
        from smlib.corpus_quote_memory import build_corpus_quote_memory

        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            _make_min_sqlite(db_p)
            with open_sqlite(db_p) as wconn:
                wconn.execute(
                    "INSERT INTO segments (sefaria_ref, category, he_text) VALUES (?, 'rishonim', ?)",
                    ("Rashi on Shabbat 23a:2:1", "שגזרו שבתולת ישראל תבעל לטפסר תחילה"),
                )
                wconn.commit()
            exact_acc = {"triage_tier": "review", "composite_score": 0.71, "action_flags": []}
            shard_docs = {
                "m1": {
                    "maamar_id": "m1",
                    "citations": [
                        {
                            "citation_id": "c-exact-allusion-1",
                            "sefaria_ref": "Rashi on Shabbat 23a:2:1",
                            "category": "rishonim",
                            "citation_mode": "implicit_allusion",
                            "source_anchor": {"exact_text": "שתבעל לטפסר תחילה"},
                            "verification": {"status": "verified_exact", "accuracy_scores": exact_acc},
                        },
                        {
                            "citation_id": "c-paraphrase-allusion",
                            "sefaria_ref": "Bereshit Rabbah 11:2",
                            "category": "midrash_aggadah",
                            "citation_mode": "implicit_allusion",
                            "source_anchor": {"exact_text": "האדם מוסיף הבל פיו"},
                            "verification": {
                                "status": "verified_paraphrase",
                                "accuracy_scores": {"triage_tier": "high", "composite_score": 0.90, "action_flags": []},
                            },
                        },
                    ],
                },
                "m2": {
                    "maamar_id": "m2",
                    "citations": [
                        {
                            "citation_id": "c-exact-allusion-2",
                            "sefaria_ref": "Rashi on Shabbat 23a:2:1",
                            "category": "rishonim",
                            "citation_mode": "implicit_allusion",
                            "source_anchor": {"exact_text": "שתבעל לטפסר תחילה"},
                            "verification": {"status": "verified_exact", "accuracy_scores": exact_acc},
                        },
                        {
                            "citation_id": "c-unscored-allusion",
                            "sefaria_ref": "Bereshit Rabbah 11:2",
                            "category": "midrash_aggadah",
                            "citation_mode": "implicit_allusion",
                            "source_anchor": {"exact_text": "מאור פנים בשבת קודש"},
                            "verification": {"status": "verified_exact"},
                        },
                    ],
                },
            }
            with open_sqlite(db_p, readonly=True) as sconn:
                mem = build_corpus_quote_memory(
                    sqlite_cur=sconn.cursor(),
                    shard_docs=shard_docs,
                    learning_path=Path(td) / "missing_learn.json",
                    write=False,
                )
            refs = {e["sefaria_ref"] for e in mem["entries"]}
            self.assertIn("Rashi on Shabbat 23a:2:1", refs)
            self.assertNotIn("Bereshit Rabbah 11:2", refs)

    def test_chain_builder_left_extension_unification_and_zohar_stitching(self) -> None:
        # #6: extend across maqaf `כׇּל־רֹאֵיהֶם` to include leading `כל`, never include `כי`
        seg6 = "שנאמר כל רואיהם יכירום כי הם זרע ברך ה'"
        cit6 = {
            "citation_id": "c6",
            "citation_mode": "direct_quote",
            "sefaria_ref": "Isaiah 61:9",
            "source_anchor": {
                "char_start": seg6.index("רואיהם"),
                "char_end": len(seg6),
                "exact_text": "רואיהם יכירום כי הם זרע ברך ה'",
            },
        }
        full_isaiah = "בְּתוֹךְ הָעַמִּים כׇּל־רֹאֵיהֶם יַכִּירוּם כִּי הֵם זֶרַע בֵּרַךְ יְהֹוָה"
        self.assertTrue(ccb._extend_leading_matched_words(cit6, seg6, full_isaiah))
        self.assertEqual(cit6["source_anchor"]["exact_text"], "כל רואיהם יכירום כי הם זרע ברך ה'")

        # #2/#14: no dangling single-char stub before `...`
        long_txt = ("א " * 300) + "תוכחה ומוכיח כל אחד כמו שהוא, כ"
        ex = ccb._center_excerpt_for_anchor(long_txt, "כמו שהוא", max_len=120)
        self.assertFalse(re.search(r",\s*[א-ת]\.\.\.$", ex), msg=f"Dangling stub remained: {ex!r}")

        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            _make_min_sqlite(db_p)
            doc = {
                "maamar_id": "vayigash-test",
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "בְּרֵאשִׁית הִקְדִּים מִדַּת הָרַחֲמִים וּמַאן אִיהוּ צַדִּיק בְּיוֹסֵף דְּכָל הִדּוּרָא דְּגוּפָא בֵּיהּ אוֹי לָנוּ מִיּוֹם הַדִּין כָּל אֶחָד כְּמוֹ שֶׁהוּא",
                    },
                    {
                        "seg_index": 2,
                        "source_raw": 'שֶׁהִקְדִּים מִדַּת הָרַחֲמִים כנ"ל.',
                    },
                ],
                "citations": [
                    {
                        "citation_id": "c_rashi_s1",
                        "seg_index": 1,
                        "category": "commentary",
                        "sefaria_ref": "Rashi on Genesis 1:1:3",
                        "canonical_excerpt_he": "שיתף מדת רחמים ובראו",
                        "source_anchor": {"char_start": 10, "char_end": 35, "exact_text": "הקדים מדת הרחמים"},
                        "verification": {"status": "verified_paraphrase"},
                    },
                    {
                        "citation_id": "c_zohar",
                        "seg_index": 1,
                        "category": "zohar_kabbalah",
                        "sefaria_ref": "Zohar, Tetzaveh 15:2",
                        "canonical_excerpt_he": "...דְּכָל הִדּוּרָא דְּגוּפָא בֵּיהּ תַּלְיָא",
                        "source_anchor": {"char_start": 50, "char_end": 75, "exact_text": "דכל הדורא דגופא ביה"},
                        "verification": {"status": "verified_paraphrase"},
                    },
                    {
                        "citation_id": "c_tanchuma",
                        "seg_index": 1,
                        "category": "midrash",
                        "sefaria_ref": "Midrash Tanchuma (Buber), Shoftim 7:2",
                        "canonical_excerpt_he": "אוי לנו מיום הדין",
                        "source_anchor": {"char_start": 80, "char_end": 97, "exact_text": "אוי לנו מיום הדין"},
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "c_rabbah_neighbor",
                        "seg_index": 1,
                        "category": "midrash",
                        "sefaria_ref": "Bereshit Rabbah 93:10",
                        "canonical_excerpt_he": "ומוכיח כל אחד ואחד כמו שהוא",
                        "source_anchor": {"char_start": 98, "char_end": 120, "exact_text": "כל אחד ואחד כמו שהוא"},
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "c_rashi_s2",
                        "seg_index": 2,
                        "category": "midrash",
                        "sefaria_ref": "Midrash Tanchuma (Buber), Tazria 11:1",
                        "canonical_excerpt_he": "הקדים לו מדת רחמים",
                        "source_anchor": {"char_start": 0, "char_end": 22, "exact_text": "שהקדים מדת הרחמים"},
                        "verification": {"status": "verified_paraphrase"},
                    },
                ],
            }
            with open_sqlite(db_p, readonly=True) as conn:
                cur = conn.cursor()
                self.assertTrue(ccb._unify_witnesses_within_maamar(doc, cur, {}, None))
                self.assertEqual(doc["citations"][2]["sefaria_ref"], "Bereshit Rabbah 93:10")
                self.assertEqual(doc["citations"][4]["sefaria_ref"], "Rashi on Genesis 1:1:3")

                self.assertTrue(ccb._stitch_anaphoric_zohar_verse(doc, cur))
                self.assertIn("צַדִּיק", doc["citations"][1]["canonical_excerpt_he"])

    def test_nikud_rules_and_syntactic_guardrails(self) -> None:
        cases = [
            (["וכו'", "ויערוך", "לפני"], ["וְכוּ'", "וַיַּעֲרוֹךְ", "לִפְנֵי"], 1, "וְיַעֲרוֹךְ"),
            (["בעוד", "האדם", "יש"], ["בְּעוֹד", "הָאֱדֹם", "יֵשׁ"], 1, "הָאָדָם"),
            (["ראו", "תואר", "פניו"], ["רָאוּ", "תּוֹאִר", "פָּנָיו"], 1, "תּוֹאַר"),
            (["מידן", "דיינוהו"], ["מִיָּדָן", "דִּיְּינוּהוּ"], 0, "מֵידָן"),
            (["בשבת", "ברכו", "במאור"], ["בְּשַׁבָּת", "בָּרְכוּ", "בִּמְאוֹר"], 1, "בֵּרְכוֹ"),
            (["כולו", "אש", "עליו"], ["כּוּלּוֹ", "אִשׁ", "עָלָיו"], 1, "אֵשׁ"),
            (["האש", "מכלה", "את"], ["הָאֵשׁ", "מִכִּלָּה", "אֶת"], 1, "מְכַלָּה"),
            (["ואינו", "מניח", "להתאחד"], ["וְאֵינוֹ", "מַנִּיחַ", "לְהִתְאַחֵד"], 1, "מֵנִיחַ"),
            (["מניח", "תפילין", "בבקר"], ["מַנִּיחַ", "תְּפִילִּין", "בַּבֹּקֶר"], 0, "מַנִּיחַ"),
            (["ואחר", "התודעו", "היה"], ["וְאַחַר", "הִתְוַדְּעוּ", "הָיָה"], 1, "הִתְוַדְּעוֹ"),
            (["בשעת", "התודעו", "היה"], ["בִּשְׁעַת", "הִתְוַדְּעוּ", "הָיָה"], 1, "הִתְוַדְּעוֹ"),
        ]
        for raw_w, choices, idx, expected in cases:
            tags = ["dicta_ktm"] * len(choices)
            rnh.apply_collocation_guardrails(raw_w, [[c] for c in choices], choices, tags)
            self.assertEqual(
                unicodedata.normalize("NFC", choices[idx]),
                unicodedata.normalize("NFC", expected),
                msg=f"Failed guardrail for {raw_w}",
            )
            self.assertEqual(strip_diacritics(choices[idx]), strip_diacritics(raw_w[idx]))

    def test_selfref_vague_trailing_comma_and_ingest_detectors(self) -> None:
        self.assertIsNotNone(tsr._AUTHOR_ACTION_RE.search("כמו שכבר אמרנו בזה"))
        self.assertIsNotNone(tsr.BEIT_ABBA_CUE_RE.search('כ"ק אבי אדומו"ר זנללה"ה'))

        # #29: comma right before trailing cue must not truncate the thesis clause
        raw_29 = "באם הי' עוד צורך בו לא יתכן שיהרג בשביל חטא הקדום, כדאיתא בספה\"ק,"
        cue_m = evr.VAGUE_CUE_RE.search(raw_29)
        if cue_m is None:
            self.fail('Expected VAGUE_CUE_RE match on כדאיתא בספה"ק')
        _cs29, _ce29, ex = evr.compute_clause_anchor(raw_29, cue_m.start(), cue_m.end())
        self.assertIn("יתכן שיהרג", ex, msg=f"Lost preceding thesis around comma: {ex!r}")

        # #27: compound כמבואר במדרש ובזוה"ק trailing cue
        raw_27 = "והנה כל ענין יהודה ויוסף הי' דוגמא על לעתיד כמבואר במדרש ובזוה\"ק,"
        cue_27 = evr.VAGUE_CUE_RE.search(raw_27)
        if cue_27 is None:
            self.fail('Expected VAGUE_CUE_RE match on כמבואר במדרש ובזוה"ק')
        _cs27, _ce27, ex27 = evr.compute_clause_anchor(raw_27, cue_27.start(), cue_27.end())
        self.assertIn("יהודה ויוסף", ex27)

        # Ingest user report parsing + detector classification using a self-contained temp fixture
        with tempfile.TemporaryDirectory() as td_rep:
            rep_md = Path(td_rep) / "report.md"
            rep_md.write_text(
                "\n".join(
                    [
                        "1. **[citation]** `vayigash-5675-02` · Segment 1.2 (כותרת)",
                        "   - Target: `citation` · id=`cit-mem-vayigash-5675-02-s01-03` · ref=`בראשית רבה צ״ג:י׳`",
                        "   - Selected text: `אחד ואחד כמו שהוא`",
                        "   - Context: Why are the related pieces labeled כיוון: סרת · תירוצימ · ראיית",
                        "2. **[citation]** `vayigash-5675-02` · Segment 1.2 (כותרת)",
                        "   - Target: `citation` · id=`cit-cue-vayigash-5675-02-s01-443` · ref=`זוהר הקדוש, תצוה ט״ו:ב׳`",
                        "   - Selected text: `דכל הדורא דגופא בי'`",
                        "   - Context: Doesn't seem to be relevant",
                    ]
                ),
                encoding="utf-8",
            )
            items = iur.parse_user_report(rep_md)
            self.assertEqual(len(items), 2)
            self.assertEqual(iur.classify_item_signature(items[0]), "garbled_angle_label")
            self.assertEqual(iur.classify_item_signature(items[1]), "anaphoric_excerpt_missing_referent")


if __name__ == "__main__":
    unittest.main()
