#!/usr/bin/env python3
"""Tests for Laminar spans, Tier-stratified FTS, inverse genealogy, anaphora stack, primary honesty, and backfill."""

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

import backfill_discovered_citations as bdc
import citation_chain_builder as ccb
import citation_zone_matcher as czm
import source_license_resolver as slr
from smlib import citation_graph as cg
from smlib.citation_scorer import CitationCorpusContext, score_citation
from smlib.editorial_sync import sync_segment_editorial
from smlib.io import bump_sqlite_corpus_epoch, open_sqlite


def _build_mock_sefaria_db(db_path: Path) -> None:
    with open_sqlite(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT NOT NULL DEFAULT '',
                he_ref TEXT NOT NULL DEFAULT '',
                book_he TEXT NOT NULL DEFAULT '',
                author_he TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'tanach',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                word_count INTEGER NOT NULL DEFAULT 10,
                chronology_tier INTEGER NOT NULL DEFAULT 1,
                era_year INTEGER
            )
            """
        )
        conn.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT NOT NULL)")
        conn.execute(
            "CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants, shingles_4gram)"
        )
        conn.execute("CREATE TABLE cocitations (anchor_ref TEXT, target_ref TEXT, category TEXT)")
        conn.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")

        rows = [
            (
                "Genesis 49:10",
                "https://www.sefaria.org/Genesis.49.10",
                "בראשית מ״ט:י׳",
                "בראשית",
                "",
                "tanach",
                "לא יסור שבט מיהודה ומחקק מבין רגליו עד כי יבא שילה ולו יקהת עמים",
                "לא יסור שבט מיהודה ומחקק מבין רגליו עד כי יבא שילה ולו יקהת עמים",
                1,
            ),
            (
                "Pele Yoetz 225:1",
                "https://www.sefaria.org/Pele_Yoetz.225.1",
                "פלא יועץ רכ״ה:א׳",
                "פלא יועץ",
                "אליעזר פאפו",
                "acharonim_chassidus",
                "כאשר הבטיחנו על ידי יעקב אבינו (בראשית מח י) לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי יבא שילה",
                "כאשר הבטיחנו על ידי יעקב אבינו בראשית מח י לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי יבא שילה",
                6,
            ),
            (
                "Rashi on Genesis 49:28:3",
                "https://www.sefaria.org/Rashi_on_Genesis.49.28.3",
                'רש"י על בראשית מ״ט:כ״ח:ג׳',
                'רש"י על בראשית',
                'רש"י',
                "rishonim",
                "לפי שנתן ליהודה גבורת ארי ולבנימין חטיפתו של זאב ולנפתלי קלותו של אילה",
                "לפי שנתן ליהודה גבורת ארי ולבנימין חטיפתו של זאב ולנפתלי קלותו של אילה",
                4,
            ),
            (
                "Teshuvot haRashba part IV 187:1",
                "https://www.sefaria.org/Teshuvot_haRashba_part_IV.187.1",
                'שו"ת הרשב"א חלק ד קפ״ז:א׳',
                'שו"ת הרשב"א חלק ד',
                'רשב"א',
                "rishonim",
                "עד כי יבא שילה פירוש שהוא כמו לעד שלא תסור המלוכה לעד",
                "עד כי יבא שילה פירוש שהוא כמו לעד שלא תסור המלוכה לעד",
                4,
            ),
            (
                "Likkutei Torah, Korach 1:37",
                "https://www.sefaria.org/Likkutei_Torah,_Korach.1.37",
                "לקוטי תורה, קרח א׳:ל״ז",
                "לקוטי תורה",
                "שניאור זלמן מליאדי",
                "acharonim_chassidus",
                "כי אז יתעלה בחינת הגבורות יותר במעלה מהחסדים",
                "כי אז יתעלה בחינת הגבורות יותר במעלה מהחסדים",
                6,
            ),
            (
                "Yoma 72b:5",
                "https://www.sefaria.org/Yoma.72b.5",
                "יומא ע״ב ע״ב:ה׳",
                "יומא",
                'חז"ל',
                "bavli",
                "אלא שזכה דוד ונטלו לעתיד",
                "אלא שזכה דוד ונטלו לעתיד",
                2,
            ),
        ]
        for sref, url, href, bhe, ahe, cat, he, cons, tier in rows:
            conn.execute(
                """
                INSERT INTO segments
                (sefaria_ref, sefaria_url, he_ref, book_he, author_he, category, he_text, he_consonants, word_count, chronology_tier)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sref, url, href, bhe, ahe, cat, he, cons, len(cons.split()), tier),
            )
            conn.execute("INSERT INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?, ?)", (sref, href))
            conn.execute(
                "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES (?, ?, '')",
                (sref, cons),
            )
        conn.commit()


class TestLaminarAnaphoraAndBackfill(unittest.TestCase):
    def test_wrong_witness_upgrade_and_laminar_nesting_and_concept_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            gp = tdir / "citation_graph.sqlite"
            _build_mock_sefaria_db(db_p)

            seg_raw = (
                "ולפי שנתן ליהודה גבורת ארי ולבנימין חטיפתו של זאב ולנפתלי קלותו של אילה "
                "וכתיב מיהודה ומחוקק מבין רגליו עד כי יבא שילה, "
                "כי אלא שזכה דוד ונטלו ואחר כך זכה דוד ונטלו שוב."
            )
            idx_rashi = seg_raw.index("לפי שנתן")
            end_kalo = seg_raw.index("אילה") - 1  # Stops 1 word short ("קלותו של")
            idx_gen = seg_raw.index("מיהודה")
            end_gen = seg_raw.index("עד כי") + len("עד כי")
            idx_c1 = seg_raw.index("זכה דוד ונטלו")
            idx_c2 = seg_raw.index("זכה דוד ונטלו שוב")
            # Partial crossing overlap: cit-ov-a [idx_rashi+3 : idx_rashi+25], cit-ov-b [idx_rashi+15 : idx_rashi+42]
            doc: dict[str, Any] = {
                "maamar_id": "test-vayigash-01",
                "section": "vayigash",
                "segments": [{"seg_index": 1, "source_raw": seg_raw, "rashei_tevos": []}],
                "citations": [
                    {
                        "citation_id": "cit-rashi",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": idx_rashi,
                            "char_end": end_kalo,
                            "exact_text": seg_raw[idx_rashi:end_kalo],
                        },
                        "category": "rishonim",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "display_ref_he": 'רש"י על בראשית מ״ט:כ״ח (קטע א׳)',
                        "sefaria_ref": "Rashi on Genesis 49:28:3",
                        "sefaria_url": "https://www.sefaria.org/Rashi_on_Genesis.49.28.3",
                        "canonical_excerpt_he": "לפי שנתן ליהודה גבורת ארי ולבנימין חטיפתו של זאב ולנפתלי קלותו של אילה",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-pele",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": idx_gen,
                            "char_end": end_gen,
                            "exact_text": seg_raw[idx_gen:end_gen],
                        },
                        "category": "acharonim_chassidus",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "display_ref_he": "פלא יועץ רכ״ה:א׳",
                        "sefaria_ref": "Pele Yoetz 225:1",
                        "sefaria_url": "https://www.sefaria.org/Pele_Yoetz.225.1",
                        "canonical_excerpt_he": "לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-conc-1",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": idx_c1,
                            "char_end": idx_c1 + len("זכה דוד ונטלו"),
                            "exact_text": "זכה דוד ונטלו",
                        },
                        "category": "bavli",
                        "citation_mode": "implicit_allusion",
                        "usage_role": "supporting_illustration",
                        "display_ref_he": "יומא ע״ב ע״ב:ה׳",
                        "sefaria_ref": "Yoma 72b:5",
                        "sefaria_url": "https://www.sefaria.org/Yoma.72b.5",
                        "canonical_excerpt_he": "אלא שזכה דוד ונטלו",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-conc-2",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": idx_c2,
                            "char_end": idx_c2 + len("זכה דוד ונטלו"),
                            "exact_text": "זכה דוד ונטלו",
                        },
                        "category": "bavli",
                        "citation_mode": "implicit_allusion",
                        "usage_role": "supporting_illustration",
                        "display_ref_he": "יומא ע״ב ע״ב:ה׳",
                        "sefaria_ref": "Yoma 72b:5",
                        "sefaria_url": "https://www.sefaria.org/Yoma.72b.5",
                        "canonical_excerpt_he": "אלא שזכה דוד ונטלו",
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_exact"},
                    },
                ],
            }

            lic = slr.SourceLicenseResolver()
            ctx = CitationCorpusContext.from_sqlite(db_p)
            with open_sqlite(db_p, readonly=True) as sconn, cg.open_citation_graph(gp) as gconn:
                anc = czm.trace_primary_ancestor_from_late_hits(
                    sconn.cursor(),
                    "פירוש שהוא כמו לעד שלא תסור המלוכה לעד",
                    "",
                )
                if anc is None:
                    self.fail("Expected Rashba Tier-4 ancestor")
                self.assertEqual(anc[0], "Teshuvot haRashba part IV 187:1")

                res = bdc.backfill_shard_citations(
                    doc,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    graph_conn=gconn,
                    audits_by_id={},
                    lic_resolver=lic,
                    ctx=ctx,
                )
                self.assertTrue(res["changed"])
                self.assertGreaterEqual(res["upgraded"], 1)
                self.assertGreaterEqual(res["archived_expounders"], 1)

                cits: dict[str, dict[str, Any]] = {str(c["citation_id"]): c for c in doc["citations"]}
                # 1. Pele Yoetz upgraded to primary Genesis 49:10
                self.assertEqual(cits["cit-pele"]["sefaria_ref"], "Genesis 49:10")
                # 2. Archived Pele Yoetz as expounds_primary in citation_graph.sqlite
                edge = gconn.execute(
                    "SELECT edge_kind FROM citation_graph_edges WHERE base_ref='Genesis 49:10' AND related_ref='Pele Yoetz 225:1'"
                ).fetchone()
                self.assertIsNotNone(edge)
                self.assertEqual(edge[0], "expounds_primary")
                # 3. Trailing matched word extended ("...קלותו של אילה") & Otzaria chunk stripped
                self.assertTrue(cits["cit-rashi"]["source_anchor"]["exact_text"].endswith("אילה"))
                self.assertNotIn("קטע", cits["cit-rashi"]["display_ref_he"])
                # 4. Second duplicate concept occurrence in same paragraph dropped
                self.assertIn("cit-conc-1", cits)
                self.assertNotIn("cit-conc-2", cits)

    def test_anaphora_stack_intra_maamar_primary_honesty_editorial_and_scorer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            _build_mock_sefaria_db(db_p)

            seg1_raw = 'נאמר לא יסור שבט מיהודה והרשב"א בתשובה ח"ד פירש שהוא כמו לעד שלא תסור המלוכה לעד.'
            seg2_raw = (
                'וברש"י שם לפי שנתן ליהודה גבורת ארי ולבנימין חטיפתו של זאב '
                'וכמש"כ האר"י ז"ל שלעתיד יהי\' הגבורות יותר במעלה מהחסדים.'
            )
            idx_ari = seg2_raw.index("שלעתיד")
            doc: dict[str, Any] = {
                "maamar_id": "test-sham",
                "mavo": {"opening_anchor": {"sefaria_ref": "Genesis 49:10"}},
                "segments": [
                    {"seg_index": 1, "source_raw": seg1_raw, "rashei_tevos": []},
                    {"seg_index": 2, "source_raw": seg2_raw, "rashei_tevos": []},
                ],
                "citations": [
                    {
                        "citation_id": "cit-ari-wrong",
                        "seg_index": 2,
                        "source_anchor": {
                            "char_start": idx_ari,
                            "char_end": len(seg2_raw) - 1,
                            "exact_text": seg2_raw[idx_ari:-1],
                        },
                        "category": "acharonim_chassidus",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "display_ref_he": "לקוטי תורה, קרח א׳:ל״ז",
                        "sefaria_ref": "Likkutei Torah, Korach 1:37",
                        "sefaria_url": "https://www.sefaria.org/Likkutei_Torah,_Korach.1.37",
                        "canonical_excerpt_he": "יתעלה בחינת הגבורות יותר במעלה מהחסדים",
                        "quote_spans": [{"char_start": 0, "char_end": 10, "quote_text": "שלעתיד"}],
                        "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False, "diyuk_span": "x"},
                        "source_text_available": True,
                        "source_provider": "sefaria",
                        "verification": {"status": "verified_paraphrase", "audit_id": "aud-cit-ari"},
                    }
                ],
            }
            lic = slr.SourceLicenseResolver()
            audits_map: dict[str, dict[str, Any]] = {
                "aud-cit-ari": {
                    "audit_id": "aud-cit-ari",
                    "verdict": "accepted",
                    "blind_inputs": {"candidate_sefaria_ref": "Likkutei Torah, Korach 1:37"},
                }
            }
            with open_sqlite(db_p, readonly=False) as sconn:
                cur = sconn.cursor()
                # Primary honesty catches Arizal vs Chabad Likkutei Torah, adds quoted_in_witnesses[], and syncs audit verdict
                ch_h = ccb.enforce_primary_source_honesty(doc, cur, audits_map, slr.SourceLicenseResolver.empty())
                self.assertTrue(ch_h)
                self.assertEqual(audits_map["aud-cit-ari"]["verdict"], "marked_unconfirmed")
                c_ari: dict[str, Any] = doc["citations"][0]
                self.assertFalse(c_ari["source_text_available"])
                self.assertEqual(c_ari["source_provider"], "unavailable")
                self.assertTrue(str(c_ari.get("unresolved_source_id") or "").startswith("unres-"))
                self.assertNotIn("quote_spans", c_ari)
                self.assertNotIn("diyuk_span", c_ari["diyuk_check"])
                self.assertEqual(c_ari["quoted_in_witnesses"][0]["sefaria_ref"], "Likkutei Torah, Korach 1:37")

                # Anaphora stack resolves both `ברש"י שם` (Seg 2 -> Rashi Genesis 49) & `הרשב"א בתשובה ח"ד` (Seg 1)
                ch_s = ccb.resolve_anaphoric_sham_citations(doc, cur, audits_map, lic)
                self.assertTrue(ch_s)
                refs = {c["sefaria_ref"] for c in doc["citations"]}
                self.assertIn("Rashi on Genesis 49:28:3", refs)
                self.assertIn("Teshuvot haRashba part IV 187:1", refs)
                sham_cits: list[dict[str, Any]] = list(doc["citations"])
                for c_sh in sham_cits:
                    if str(c_sh.get("citation_id") or "").startswith("cit-sham-"):
                        v_sh = c_sh["verification"]
                        self.assertEqual(v_sh["method"], "deterministic_ngram")
                        self.assertIsInstance(v_sh["confidence"], float)
                        self.assertIn("diyuk_check", c_sh)
                        aid_sh = str(v_sh["audit_id"])
                        self.assertIn(aid_sh, audits_map)
                        self.assertEqual(audits_map[aid_sh]["verdict"], "accepted")

                # Editorial sync never emits curly quotes on unavailable or implicit_allusion citations
                seg2: dict[str, Any] = doc["segments"][1]
                sync_segment_editorial(seg2, [c for c in doc["citations"] if c["seg_index"] == 2])
                pe_texts = [pe["text"] for pe in (seg2.get("editorial") or {}).get("punct_edits", [])]
                # Count quote pairs — Rashi gets quotes, unavailable Arizal does NOT
                self.assertEqual(pe_texts.count("”"), 1)

                # Scorer detects PARTIAL_OVERLAP_SPAN on crossing intervals
                ctx = CitationCorpusContext.from_sqlite(db_p)
                sc = score_citation(
                    {
                        "citation_id": "cit-x1",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 0, "char_end": 20, "exact_text": seg1_raw[:20]},
                        "sefaria_ref": "Genesis 49:10",
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "canonical_excerpt_he": "לא יסור שבט מיהודה",
                    },
                    seg1_raw,
                    doc,
                    ctx,
                    sqlite_conn=sconn,
                    seg_cits=[
                        {"citation_id": "cit-x1", "source_anchor": {"char_start": 0, "char_end": 20}},
                        {"citation_id": "cit-x2", "source_anchor": {"char_start": 10, "char_end": 35}},
                    ],
                )
                self.assertIn("PARTIAL_OVERLAP_SPAN", sc["action_flags"])

    def test_laminar_tier_nesting_tier4_glue_prune_and_morph_extend(self) -> None:
        from smlib.adaptive_learning import AdaptiveLearningStore
        from smlib.quote_worthiness import has_local_explicit_cue

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sefaria.sqlite"
            gp = tdir / "citation_graph.sqlite"
            _build_mock_sefaria_db(db_p)
            with open_sqlite(db_p) as conn:
                for sref, url, href, bk, au, cat, htxt, hcons, tier in [
                    (
                        "Ezekiel 1:10",
                        "https://www.sefaria.org/Ezekiel.1.10",
                        "יחזקאל א׳:י׳",
                        "יחזקאל",
                        "",
                        "tanach",
                        "וּפְנֵי אַרְיֵה אֶל הַיָּמִין לְאַרְבַּעְתָּם וּפְנֵי שׁוֹר מֵהַשְּׂמֹאול לְאַרְבַּעְתָּן",
                        "ופני אריה אל הימין לארבעתם ופני שור מהשמאול לארבעתן",
                        1,
                    ),
                    (
                        "Tur, Orach Chayim 292:1",
                        "https://www.sefaria.org/Tur,_Orach_Chayim.292.1",
                        "טור אורח חיים רצ״ב:א׳",
                        "טור",
                        'רא"ש',
                        "rishonim",
                        "אתה אחד וכו תקנום כנגד ג שבתות בשבת שלש תפילות ערבית שחרית ומנחה כנגד שבת בראשית מתן תורה לעתיד",
                        "אתה אחד וכו תקנום כנגד ג שבתות בשבת שלש תפילות ערבית שחרית ומנחה כנגד שבת בראשית מתן תורה לעתיד",
                        4,
                    ),
                    (
                        "Midrash Tanchuma, Bamidbar 12:1",
                        "https://www.sefaria.org/Midrash_Tanchuma,_Bamidbar.12.1",
                        "מדרש תנחומא, במדבר י״ב:א׳",
                        "מדרש תנחומא",
                        'חז"ל',
                        "midrash_aggadah",
                        "לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי יבוא שילה",
                        "לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי יבוא שילה",
                        2,
                    ),
                ]:
                    conn.execute(
                        """
                        INSERT INTO segments (sefaria_ref, sefaria_url, he_ref, book_he, author_he, category, he_text, he_consonants, word_count, chronology_tier)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 15, ?)
                        """,
                        (sref, url, href, bk, au, cat, htxt, hcons, tier),
                    )
                    conn.execute(
                        "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES (?, ?, '')",
                        (sref, hcons),
                    )
                bump_sqlite_corpus_epoch(conn)
                conn.commit()

            seg1 = "פני ארי' אל הימין ופני השור אל השמאל, דוחה את מה שאינו ראוי, אמרו ז\"ל לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי יבוא שילה, ובטור ששלש תפילות של שבת ערבית שחרית ומנחה."
            doc: dict[str, Any] = {
                "maamar_id": "test-lam2",
                "segments": [{"seg_index": 1, "source_raw": seg1, "rashei_tevos": []}],
                "citations": [
                    {
                        "citation_id": "cit-ari-frag",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": 0,
                            "char_end": len("פני ארי'"),
                            "exact_text": "פני ארי'",
                        },
                        "category": "midrash_aggadah",
                        "citation_mode": "implicit_allusion",
                        "usage_role": "proof_text",
                        "sefaria_ref": "Midrash Tanchuma, Bamidbar 12:1",
                        "sefaria_url": "https://www.sefaria.org/Midrash_Tanchuma,_Bamidbar.12.1",
                        "display_ref_he": "מדרש תנחומא",
                        "canonical_excerpt_he": "פני אריה",
                        "source_text_available": True,
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-ezek",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": seg1.index("אל הימין"),
                            "char_end": seg1.index("אל הימין") + len("אל הימין ופני השור"),
                            "exact_text": "אל הימין ופני השור",
                        },
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "sefaria_ref": "Ezekiel 1:10",
                        "sefaria_url": "https://www.sefaria.org/Ezekiel.1.10",
                        "display_ref_he": "יחזקאל א׳:י׳",
                        "canonical_excerpt_he": "ופני אריה אל הימין",
                        "source_text_available": True,
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-kad-glue",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": seg1.index("את מה שאינו ראוי"),
                            "char_end": seg1.index("את מה שאינו ראוי") + len("את מה שאינו ראוי"),
                            "exact_text": "את מה שאינו ראוי",
                        },
                        "category": "rishonim",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "sefaria_ref": "Kad HaKemach, Desire 1:1",
                        "sefaria_url": "https://www.sefaria.org/Kad_HaKemach,_Desire.1.1",
                        "display_ref_he": "כד הקמח",
                        "canonical_excerpt_he": "מה שאינו ראוי",
                        "source_text_available": True,
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-gen-outer",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": seg1.index("לא יסור"),
                            "char_end": seg1.index("לא יסור")
                            + len("לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי יבוא שילה"),
                            "exact_text": "לא יסור שבט מיהודה ומחוקק מבין רגליו עד כי יבוא שילה",
                        },
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "sefaria_ref": "Genesis 49:10",
                        "sefaria_url": "https://www.sefaria.org/Genesis.49.10",
                        "display_ref_he": "בראשית מ״ט:י׳",
                        "canonical_excerpt_he": "לא יסור שבט מיהודה ומחקק מבין רגליו עד כי יבא שילה",
                        "source_text_available": True,
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cit-tanch-inner",
                        "seg_index": 1,
                        "source_anchor": {
                            "char_start": seg1.index("מיהודה ומחוקק"),
                            "char_end": seg1.index("מיהודה ומחוקק") + len("מיהודה ומחוקק מבין רגליו עד כי יבוא שילה"),
                            "exact_text": "מיהודה ומחוקק מבין רגליו עד כי יבוא שילה",
                        },
                        "category": "midrash_aggadah",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "sefaria_ref": "Midrash Tanchuma, Bamidbar 12:1",
                        "sefaria_url": "https://www.sefaria.org/Midrash_Tanchuma,_Bamidbar.12.1",
                        "display_ref_he": "מדרש תנחומא",
                        "canonical_excerpt_he": "מיהודה ומחוקק מבין רגליו",
                        "source_text_available": True,
                        "verification": {"status": "verified_exact"},
                    },
                ],
            }
            self.assertFalse(has_local_explicit_cue(doc["citations"][2], seg1))
            lic = slr.SourceLicenseResolver()
            ctx = CitationCorpusContext.from_sqlite(db_p)
            with open_sqlite(db_p, readonly=True) as sconn, cg.open_citation_graph(gp) as gconn:
                bdc.backfill_shard_citations(
                    doc,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    graph_conn=gconn,
                    audits_by_id={},
                    lic_resolver=lic,
                    ctx=ctx,
                )
            by_ref: dict[str, dict[str, Any]] = {str(c["sefaria_ref"]): c for c in doc["citations"]}
            # Tier-1 Ezekiel absorbs adjacent 'פני ארי' and extends through 'אל השמאל'
            self.assertIn("Ezekiel 1:10", by_ref)
            self.assertEqual(
                by_ref["Ezekiel 1:10"]["source_anchor"]["exact_text"], "פני ארי' אל הימין ופני השור אל השמאל"
            )
            self.assertNotIn("cit-ari-frag", {c["citation_id"] for c in doc["citations"]})
            # Tier-4 unattributed generic prose pruned despite following comma + 'אמרו ז"ל'
            self.assertNotIn("Kad HaKemach, Desire 1:1", by_ref)
            # Outer Genesis 49:10 drops strictly-nested secondary Midrash Tanchuma
            self.assertIn("Genesis 49:10", by_ref)
            self.assertNotIn("Midrash Tanchuma, Bamidbar 12:1", by_ref)
            # Explicit 'ובטור ...' resolves to Tur, Orach Chayim 292:1
            self.assertIn("Tur, Orach Chayim 292:1", by_ref)
            # Proclitic explicit cue 'וברש"י' must be recognized
            rashi_seg = 'וברש"י פ ויחי לפי שנתן ליהודה גבורת ארי'
            self.assertTrue(
                has_local_explicit_cue(
                    {
                        "citation_id": "cit-r",
                        "source_anchor": {
                            "char_start": rashi_seg.index("לפי"),
                            "char_end": len(rashi_seg),
                            "exact_text": "לפי שנתן ליהודה גבורת ארי",
                        },
                    },
                    rashi_seg,
                )
            )
            with open_sqlite(db_p) as wconn:
                wconn.execute(
                    "INSERT INTO segments (sefaria_ref, sefaria_url, he_ref, book_he, author_he, category, he_text, he_consonants, word_count, chronology_tier, era_year) VALUES (?, '', '', '', '', 'rishonim', ?, ?, 20, 4, 1105)",
                    (
                        "Rashi on Genesis 1:1:3",
                        'שֶׁבַּתְּחִלָּה עָלָה בְמַחֲשָׁבָה לִבְרֹאתוֹ בְּמִדַּת הַדִּין הִקְדִּים מִדַּת רַחֲמִים וְשִׁתְּפָהּ לְמִהַ"דִּ',
                        "שבתחלה עלה במחשבה לבראתו במדת הדין הקדים מדת רחמים ושתפה למהד",
                    ),
                )
                wconn.execute(
                    "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES ('Rashi on Genesis 1:1:3', 'שבתחלה עלה במחשבה לבראתו במדת הדין הקדים מדת רחמים ושתפה למהד', '')"
                )
                wconn.execute(
                    "INSERT INTO segments (sefaria_ref, sefaria_url, he_ref, book_he, author_he, category, he_text, he_consonants, word_count, chronology_tier, era_year) VALUES (?, '', '', '', '', 'rishonim', ?, ?, 2000, 4, 1494)",
                    (
                        "Akeidat Yitzchak 63:1:14",
                        "הקדים מדת רחמים בתחילה עלה במחשבה לבראתו במדת הדין " + ("דבר " * 1500),
                        "הקדים מדת רחמים בתחילה עלה במחשבה לבראתו במדת הדין " + ("דבר " * 1500),
                    ),
                )
                wconn.execute(
                    "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES ('Akeidat Yitzchak 63:1:14', 'הקדים מדת רחמים בתחילה עלה במחשבה לבראתו במדת הדין', '')"
                )
                wconn.execute(
                    "INSERT INTO segments (sefaria_ref, sefaria_url, he_ref, book_he, author_he, category, he_text, he_consonants, word_count, chronology_tier, era_year) VALUES ('Teshuvot haRashba part IV', '', '', 'שו\"ת הרשב\"א חלק ד', 'רשב\"א', 'rishonim', 'עד כי יבא שילה פירוש שהוא כמו לעד שלא תסור המלוכה לעד', 'עד כי יבא שילה פירוש שהוא כמו לעד שלא תסור המלוכה לעד', 115791, 4, 1310)"
                )
                wconn.execute(
                    "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES ('Teshuvot haRashba part IV', 'עד כי יבא שילה פירוש שהוא כמו לעד שלא תסור המלוכה לעד', '')"
                )
                bump_sqlite_corpus_epoch(wconn)
                wconn.commit()
            with open_sqlite(db_p, readonly=True) as rconn:
                anc_rashi = czm.trace_primary_ancestor_from_late_hits(rconn.cursor(), "הקדים מדת הרחמים", "")
                if anc_rashi is None:
                    self.fail("Expected Rashi on Genesis 1:1:3 from proclitic-stripped 'הקדים מדת הרחמים'")
                self.assertEqual(anc_rashi[0], "Rashi on Genesis 1:1:3")
                sham_doc: dict[str, Any] = {
                    "maamar_id": "test-blob-skip",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": 'והרשב"א בתשובה ח"ד פירש שהוא כמו לעד שלא תסור המלוכה לעד, אבל נוסחת התרגום אינו כן.',
                        }
                    ],
                    "citations": [],
                }
                ccb.resolve_anaphoric_sham_citations(sham_doc, rconn.cursor(), {}, lic)
                self.assertEqual(sham_doc["citations"][0]["sefaria_ref"], "Teshuvot haRashba part IV 187:1")

                # 1. Sliding-window _proclitic_stem_overlap rejects scattered tokens in 2,000-word Midrash
                # while matching dense Rashi on Genesis 1:1:3
                scattered_midrash = (
                    "העולם "
                    + ("מילה " * 400)
                    + "במדת "
                    + ("אחר " * 400)
                    + "הדין "
                    + ("שורה " * 400)
                    + "וראה "
                    + ("טעם " * 400)
                    + "שאין "
                    + ("סיום " * 200)
                )
                self.assertLess(
                    czm._proclitic_stem_overlap("העולם במדת הדין וראה שאין העולם", scattered_midrash),
                    0.50,
                )
                rashi_gen1 = 'שֶׁבַּתְּחִלָּה עָלָה בְמַחֲשָׁבָה לִבְרֹאתוֹ בְּמִדַּת הַדִּין הִקְדִּים מִדַּת רַחֲמִים וְשִׁתְּפָהּ לְמִהַ"דִּ'
                self.assertGreaterEqual(
                    czm._proclitic_stem_overlap(
                        "בתחילה עלה במחשבה לברוא את העולם במדת הדין",
                        rashi_gen1,
                    ),
                    0.70,
                )

                # 2. _extend_leading_matched_words must not slice into acronyms like ח"ד
                # yet must extend Rashi on Genesis 1:1:3 leftward over בתחילה
                rashba_seg = 'יותר, והרשב"א בתשובה ח"ד פירש שהוא כמו לעד'
                cit_rashba = {
                    "citation_id": "cit-rashba-acro",
                    "citation_mode": "paraphrase",
                    "source_anchor": {
                        "char_start": rashba_seg.index("פירש"),
                        "char_end": len(rashba_seg),
                        "exact_text": "פירש שהוא כמו לעד",
                    },
                }
                self.assertFalse(
                    ccb._extend_leading_matched_words(
                        cit_rashba,
                        rashba_seg,
                        "פירוש שהוא כמו לעד עד דלא תסור המלוכה",
                    )
                )
                self.assertTrue(cit_rashba["source_anchor"]["exact_text"].startswith("פירש"))

                rashi_raw = 'והנה אמרו ז"ל בתחילה עלה במחשבה לברוא את העולם במדת הדין'
                cit_rashi_gen1 = {
                    "citation_id": "cit-rashi-gen1",
                    "citation_mode": "direct_quote",
                    "source_anchor": {
                        "char_start": rashi_raw.index("עלה"),
                        "char_end": len(rashi_raw),
                        "exact_text": "עלה במחשבה לברוא את העולם במדת הדין",
                    },
                }
                self.assertTrue(ccb._extend_leading_matched_words(cit_rashi_gen1, rashi_raw, rashi_gen1))
                self.assertTrue(cit_rashi_gen1["source_anchor"]["exact_text"].startswith("בתחילה"))

                # 3. Mid-acronym leading-tail cleanup + single-word unattributed fragment pruning
                acro_src = 'והנה אמרו ז"ל בתחילה עלה במחשבה לברוא את העולם במדת הדין וראה שאין העולם מתקיים.'
                idx_acro_l = acro_src.index("ל בתחילה")
                idx_acro_ala = acro_src.index("עלה")
                acro_doc: dict[str, Any] = {
                    "maamar_id": "test-acro-prune",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": acro_src,
                        }
                    ],
                    "citations": [
                        {
                            "citation_id": "cit-frag",
                            "seg_index": 1,
                            "sefaria_ref": "Rabbeinu Bahya, Bereshit 2:18:5",
                            "category": "rishonim",
                            "citation_mode": "direct_quote",
                            "source_anchor": {
                                "char_start": idx_acro_l,
                                "char_end": idx_acro_l + len("ל בתחילה"),
                                "exact_text": "ל בתחילה",
                            },
                        },
                        {
                            "citation_id": "cit-main",
                            "seg_index": 1,
                            "sefaria_ref": "Rashi on Genesis 1:1:3",
                            "category": "rishonim",
                            "citation_mode": "direct_quote",
                            "source_anchor": {
                                "char_start": idx_acro_ala,
                                "char_end": len(acro_src) - 1,
                                "exact_text": acro_src[idx_acro_ala:-1],
                            },
                        },
                    ],
                }
                ccb.enforce_laminar_citation_spans(acro_doc, rconn.cursor())
                surv_ids = [c["citation_id"] for c in acro_doc["citations"]]
                self.assertEqual(surv_ids, ["cit-main"])
                self.assertTrue(acro_doc["citations"][0]["source_anchor"]["exact_text"].startswith("בתחילה"))

                # 4. Explicit named work cue (`ובטור`) overrides Tier-3 Tikkunei Zohar in trace_primary_ancestor_from_late_hits
                # and Crossing overlap (`Rabbeinu Bahya [157..183]` + `Rashi [164..255]`) merges into Rashi [157..255].
                with open_sqlite(db_p) as wconn2:
                    wconn2.execute(
                        "INSERT INTO segments (sefaria_ref, sefaria_url, he_ref, book_he, author_he, category, he_text, he_consonants, word_count, chronology_tier, era_year) VALUES (?, '', '', '', '', 'zohar_kabbalah', ?, ?, 30, 3, 1290)",
                        (
                            "Tikkunei Zohar 154:4",
                            "בראשית דאיהו שבת בראשית דהא שבע שבתות אינון נגד שלשה שבתות ושבת של מתן תורה",
                            "בראשית דאיהו שבת בראשית דהא שבע שבתות אינון נגד שלשה שבתות ושבת של מתן תורה",
                        ),
                    )
                    wconn2.execute(
                        "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES ('Tikkunei Zohar 154:4', 'בראשית דאיהו שבת בראשית דהא שבע שבתות אינון נגד שלשה שבתות ושבת של מתן תורה', '')"
                    )
                    wconn2.execute(
                        "INSERT INTO segments (sefaria_ref, sefaria_url, he_ref, book_he, author_he, category, he_text, he_consonants, word_count, chronology_tier, era_year) VALUES (?, '', '', '', '', 'rishonim', ?, ?, 20, 4, 1340)",
                        (
                            "Rabbeinu Bahya, Bereshit 2:18:3",
                            "בתחילה עלה במחשבה לברוא את העולם",
                            "בתחילה עלה במחשבה לברוא את העולם",
                        ),
                    )
                    bump_sqlite_corpus_epoch(wconn2)
                    wconn2.commit()
                with open_sqlite(db_p, readonly=True) as rconn2:
                    anc_tur = czm.trace_primary_ancestor_from_late_hits(
                        rconn2.cursor(),
                        "נגד שלשה שבתות, שבת בראשית, וש",
                        "",
                        local_context_he="ובטור ששלש תפילות של שבת ערבית שחרית ומנחה נגד שלשה שבתות, שבת בראשית",
                    )
                    self.assertIsNotNone(anc_tur)
                    if anc_tur is not None:
                        self.assertEqual(anc_tur[0], "Tur, Orach Chayim 292:1")

                    cross_src = 'והנה אמרו ז"ל בתחילה עלה במחשבה לברוא את העולם במדת הדין וראה שאין העולם מתקיים הקדים למדת רחמים ושתפה למדת הדין.'
                    c_bahya_s = cross_src.index("בתחילה")
                    c_bahya_e = cross_src.index(" את") + len(" את")
                    c_rashi_s = cross_src.index("עלה")
                    c_rashi_e = len(cross_src) - 1
                    cross_doc: dict[str, Any] = {
                        "maamar_id": "test-cross-rashi",
                        "segments": [{"seg_index": 1, "source_raw": cross_src}],
                        "citations": [
                            {
                                "citation_id": "cit-bahya",
                                "seg_index": 1,
                                "sefaria_ref": "Rabbeinu Bahya, Bereshit 2:18:3",
                                "category": "rishonim",
                                "citation_mode": "direct_quote",
                                "source_anchor": {
                                    "char_start": c_bahya_s,
                                    "char_end": c_bahya_e,
                                    "exact_text": cross_src[c_bahya_s:c_bahya_e],
                                },
                            },
                            {
                                "citation_id": "cit-rashi",
                                "seg_index": 1,
                                "sefaria_ref": "Rashi on Genesis 1:1:3",
                                "category": "rishonim",
                                "citation_mode": "direct_quote",
                                "source_anchor": {
                                    "char_start": c_rashi_s,
                                    "char_end": c_rashi_e,
                                    "exact_text": cross_src[c_rashi_s:c_rashi_e],
                                },
                            },
                        ],
                    }
                    ccb.enforce_laminar_citation_spans(cross_doc, rconn2.cursor())
                    self.assertEqual([c["sefaria_ref"] for c in cross_doc["citations"]], ["Rashi on Genesis 1:1:3"])
                    self.assertTrue(cross_doc["citations"][0]["source_anchor"]["exact_text"].startswith("בתחילה"))

                    # 5. Identical-ref crossing spans union completely, and nested Tier-2 `פני ארי' אל` drops inside Tier-1 Ezekiel 1:10
                    tur_txt = "נגד שלשה שבתות, שבת בראשית, ושבת של מתן תורה, ושבת של לעתיד"
                    merged_ancs = ccb._merge_non_overlapping_anchors(
                        [
                            {"char_start": 0, "char_end": 35, "exact_text": tur_txt[:35]},
                            {"char_start": 9, "char_end": len(tur_txt), "exact_text": tur_txt[9:]},
                        ]
                    )
                    self.assertEqual(len(merged_ancs), 1)
                    self.assertEqual(merged_ancs[0]["exact_text"], tur_txt)

                    ez_raw = "פני ארי' אל הימין ופני השור אל השמאל"
                    ez_nested_doc: dict[str, Any] = {
                        "maamar_id": "test-ez-nested",
                        "segments": [{"seg_index": 1, "source_raw": ez_raw}],
                        "citations": [
                            {
                                "citation_id": "cit-ez",
                                "seg_index": 1,
                                "sefaria_ref": "Ezekiel 1:10",
                                "category": "tanach",
                                "citation_mode": "paraphrase",
                                "source_anchor": {"char_start": 0, "char_end": len(ez_raw), "exact_text": ez_raw},
                            },
                            {
                                "citation_id": "cit-ari-sub",
                                "seg_index": 1,
                                "sefaria_ref": "Midrash Tanchuma Buber, Emor 23:1",
                                "category": "midrash_aggadah",
                                "citation_mode": "implicit_allusion",
                                "source_anchor": {
                                    "char_start": 0,
                                    "char_end": len("פני ארי' אל"),
                                    "exact_text": "פני ארי' אל",
                                },
                            },
                        ],
                    }
                    ccb.enforce_laminar_citation_spans(ez_nested_doc, rconn2.cursor())
                    self.assertEqual([c["sefaria_ref"] for c in ez_nested_doc["citations"]], ["Ezekiel 1:10"])

                    # 6. sync_shard_citation_invariants cleans overlapping extra_anchors, dangling cited_via,
                    # upgrades marked_unconfirmed audits when resolved, and creates distinct unresolved_source_ids.
                    inv_audits: dict[str, dict[str, Any]] = {
                        "aud-cit-upgraded": {
                            "audit_id": "aud-cit-upgraded",
                            "verdict": "marked_unconfirmed",
                            "context_isolation_guarantee": {"target_text_fetched_from_local_db": False},
                            "blind_inputs": {"candidate_sefaria_ref": "External:מדרש תנחומא"},
                            "deterministic_checks": {"ref_exists_in_local_sefaria_db": False},
                        }
                    }
                    inv_doc: dict[str, Any] = {
                        "maamar_id": "test-inv",
                        "segments": [
                            {"seg_index": 1, "source_raw": "ויחי שאמר יוסף לשבטים אתם הגוף ואני הראש ובאר" * 2}
                        ],
                        "citations": [
                            {
                                "citation_id": "cit-upgraded",
                                "seg_index": 1,
                                "sefaria_ref": "Midrash Tanchuma, Vayigash 4:2",
                                "source_text_available": True,
                                "source_anchor": {
                                    "char_start": 0,
                                    "char_end": 40,
                                    "exact_text": "ויחי שאמר יוסף לשבטים אתם הגוף ואני הראש",
                                },
                                "extra_anchors": [
                                    {
                                        "char_start": 22,
                                        "char_end": 40,
                                        "exact_text": "אתם הגוף ואני הראש",
                                    }
                                ],
                                "cited_via": [{"citation_id": "cit-deleted-parent", "sefaria_ref": "Old"}],
                                "verification": {"status": "verified_paraphrase", "audit_id": "aud-cit-upgraded"},
                            }
                        ],
                    }
                    self.assertTrue(ccb.sync_shard_citation_invariants(inv_doc, inv_audits))
                    c_up = inv_doc["citations"][0]
                    self.assertNotIn("extra_anchors", c_up)
                    self.assertNotIn("cited_via", c_up)
                    self.assertEqual(inv_audits["aud-cit-upgraded"]["verdict"], "accepted")
                    self.assertTrue(
                        inv_audits["aud-cit-upgraded"]["context_isolation_guarantee"][
                            "target_text_fetched_from_local_db"
                        ]
                    )
                    hon_pair: dict[str, Any] = {
                        "maamar_id": "test-hon-pair",
                        "segments": [{"seg_index": 1, "source_raw": 'וכתב האר"י ז"ל בלק"ת ... וגם האר"י ז"ל כתב'}],
                        "citations": [
                            {
                                "citation_id": "cit-a1",
                                "seg_index": 1,
                                "sefaria_ref": "Likkutei Torah, Korach 1:37",
                                "display_ref_he": "לקוטי תורה",
                                "source_anchor": {"char_start": 5, "char_end": 18, "exact_text": 'האר"י ז"ל בלק'},
                                "verification": {"status": "verified_paraphrase"},
                            },
                            {
                                "citation_id": "cit-a2",
                                "seg_index": 1,
                                "sefaria_ref": "Likkutei Torah, Korach 1:37",
                                "display_ref_he": "לקוטי תורה",
                                "source_anchor": {"char_start": 25, "char_end": 39, "exact_text": 'האר"י ז"ל כתב'},
                                "verification": {"status": "verified_paraphrase"},
                            },
                        ],
                    }
                    ccb.enforce_primary_source_honesty(
                        hon_pair, rconn2.cursor(), inv_audits, slr.SourceLicenseResolver.empty()
                    )
                    self.assertNotEqual(
                        hon_pair["citations"][0]["unresolved_source_id"],
                        hon_pair["citations"][1]["unresolved_source_id"],
                    )
            _ = AdaptiveLearningStore


if __name__ == "__main__":
    unittest.main()
