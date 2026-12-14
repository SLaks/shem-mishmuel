#!/usr/bin/env python3
"""
Unit tests for cue-partitioned citation zone matching (`citation_zone_matcher.py`)
and citation chain linking / deduplication (`citation_chain_builder.py`).
"""

from __future__ import annotations

import copy
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
from smlib import io as smio  # noqa: E402


class TestCitationZoneMatcher(unittest.TestCase):
    def test_norm_cons_maqaf_and_divine_names(self) -> None:
        self.assertEqual(czm.norm_cons("יָשֶׁת־חֹשֶׁךְ\u05c0סִתְרוֹ\u05c3"), "ישת חשך סתרו")
        self.assertEqual(czm.norm_cons("אלקים ודבר ה'"), "אלהים ודבר יהוה")
        self.assertEqual(czm.norm_cons(""), "")

    def test_skeleton_vav_yod_and_aramaic_stem_norm(self) -> None:
        # Internal vav/yod removed on words >= 3 chars, preserved on 2-char words
        self.assertEqual(czm.skeleton_vav_yod("שלום בוא בי"), "שלם בא בי")

        # Aramaic stem equivalence & proclitic/suffix normalization
        self.assertEqual(czm.aramaic_stem_norm("קודשא"), "קדש")
        self.assertEqual(czm.aramaic_stem_norm("הקדוש"), "קדש")
        self.assertEqual(czm.aramaic_stem_norm("אורייתא"), "תור")
        self.assertEqual(czm.aramaic_stem_norm("תורה"), "תור")

        skel = czm.aramaic_skeleton('קוב"ה אסתכל אורייתא וברא עלמא')
        self.assertIn("קדש", skel)
        self.assertIn("תור", skel)
        self.assertIn("עלם", skel)

    def test_asymmetric_word_overlap_edge_cases(self) -> None:
        self.assertEqual(czm.asymmetric_word_overlap("", "שלום על ישראל"), 0.0)
        self.assertEqual(czm.asymmetric_word_overlap("שלום", ""), 0.0)
        # Exact + plene/defective vav/yod match
        sc = czm.asymmetric_word_overlap("ישת חשך סתרו", "יָשֶׁת־חֹשֶׁךְ סִתְרוֹ סְבִיבוֹתָיו סֻכָּתוֹ")
        self.assertGreaterEqual(sc, 0.9)

    def test_partition_citation_zones_and_compatibility(self) -> None:
        raw = (
            'בראשית ברא אלקים. וברש"י שם פירש בשביל ישראל. '
            'ובמדרש רבה איתא עץ הדעת. וברמב"ם ה\' מלאכים פ"א כתב כן. '
            "ונראה לומר בזה הטעם."
        )
        zones = czm.partition_citation_zones(raw)
        kinds = [z["cue_kind"] for z in zones]
        self.assertEqual(kinds, ["opening", "rashi", "midrash", "rambam", "discourse"])

        # Rashi zone blocks Midrash Rabbah, allows Rashi on Genesis, allows high-overlap Tanach
        z_rashi = zones[1]
        self.assertTrue(czm.compatible_zone_for_ref(z_rashi, "Rashi on Genesis 1:1", overlap=0.5))
        self.assertFalse(czm.compatible_zone_for_ref(z_rashi, "Bereshit Rabbah 1:1", overlap=0.95))
        self.assertFalse(czm.compatible_zone_for_ref(z_rashi, "Genesis 1:1", overlap=0.6))
        self.assertTrue(czm.compatible_zone_for_ref(z_rashi, "Genesis 1:1", overlap=0.9))

        # Rambam zone with "ה' מלאכים" (Piotrkow typo for Kings and Wars) enforces treatise specificity
        z_rambam = zones[3]
        self.assertTrue(czm.compatible_zone_for_ref(z_rambam, "Mishneh Torah, Kings and Wars 1:1", overlap=0.5))
        self.assertFalse(czm.compatible_zone_for_ref(z_rambam, "Mishneh Torah, Repentance 1:1", overlap=0.9))

    def test_trim_char_span(self) -> None:
        raw = 'אמר "בראשית ברא". וגו\''
        s = raw.index("בראשית")
        e = raw.index('".') + 2
        ts, te, text = czm.trim_char_span(raw, s, e)
        self.assertEqual(raw[ts:te], text)
        self.assertEqual(text, 'בראשית ברא"')

    def test_scan_fts_candidates_in_segment_with_acronym(self) -> None:
        raw = 'במדרש כי הקב"ה מתאוה לתפלתן של צדיקים וממתין להם.'
        toks = czm.tokenize_raw(raw)
        zones = czm.partition_citation_zones(raw, toks)

        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE segments (sefaria_ref TEXT, he_ref TEXT, category TEXT, he_text TEXT)")
        conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
        he_txt = "הקדוש ברוך הוא מתאוה לתפלתן של צדיקים"
        conn.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?)",
            ("Bereshit Rabbah 45:4", "בראשית רבה מ״ה:ד׳", "midrash_aggadah", he_txt),
        )
        conn.execute(
            "INSERT INTO segments_fts VALUES (?, ?)",
            ("Bereshit Rabbah 45:4", czm.norm_cons(he_txt)),
        )
        hits = czm.scan_fts_candidates_in_segment(conn, raw, zones, toks)
        conn.close()
        self.assertTrue(
            any(h["sefaria_ref"] == "Bereshit Rabbah 45:4" for h in hits), f"Expected Midrash FTS hit, got {hits}"
        )

    def test_scan_fts_candidates_skips_container_megablobs(self) -> None:
        raw = 'במדרש כי הקב"ה מתאוה לתפלתן של צדיקים וממתין להם.'
        toks = czm.tokenize_raw(raw)
        zones = czm.partition_citation_zones(raw, toks)

        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE segments (sefaria_ref TEXT, he_ref TEXT, category TEXT, he_text TEXT, word_count INTEGER)"
        )
        conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
        he_txt = "הקדוש ברוך הוא מתאוה לתפלתן של צדיקים"
        mega_txt = (he_txt + " ") * 800  # > 20,000 chars and word_count > 2,500
        conn.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            ("Bereshit Rabbah", "בראשית רבה", "midrash_aggadah", mega_txt, 50000),
        )
        conn.execute("INSERT INTO segments_fts VALUES (?, ?)", ("Bereshit Rabbah", czm.norm_cons(he_txt)))
        conn.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            ("Bereshit Rabbah 45:4", "בראשית רבה מ״ה:ד׳", "midrash_aggadah", he_txt, 7),
        )
        conn.execute("INSERT INTO segments_fts VALUES (?, ?)", ("Bereshit Rabbah 45:4", czm.norm_cons(he_txt)))

        hits = czm.scan_fts_candidates_in_segment(conn, raw, zones, toks)
        conn.close()
        refs = {h["sefaria_ref"] for h in hits}
        self.assertIn("Bereshit Rabbah 45:4", refs)
        self.assertNotIn("Bereshit Rabbah", refs)

    def test_scan_fts_candidates_excludes_shem_mishmuel_self_rows(self) -> None:
        raw = 'במדרש כי הקב"ה מתאוה לתפלתן של צדיקים וממתין להם.'
        toks = czm.tokenize_raw(raw)
        zones = czm.partition_citation_zones(raw, toks)

        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE segments (sefaria_ref TEXT, he_ref TEXT, category TEXT, he_text TEXT, word_count INTEGER)"
        )
        conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
        he_txt = "הקדוש ברוך הוא מתאוה לתפלתן של צדיקים"
        conn.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            ("Shem MiShmuel, Miketz 1:2", "שם משמואל, מקץ א׳:ב׳", "shem_mishmuel", he_txt, 8),
        )
        conn.execute("INSERT INTO segments_fts VALUES (?, ?)", ("Shem MiShmuel, Miketz 1:2", czm.norm_cons(he_txt)))
        conn.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            ("Bereshit Rabbah 45:4", "בראשית רבה מ״ה:ד׳", "midrash_aggadah", he_txt, 8),
        )
        conn.execute("INSERT INTO segments_fts VALUES (?, ?)", ("Bereshit Rabbah 45:4", czm.norm_cons(he_txt)))

        hits = czm.scan_fts_candidates_in_segment(conn, raw, zones, toks)
        conn.close()
        refs = {h["sefaria_ref"] for h in hits}
        self.assertIn("Bereshit Rabbah 45:4", refs)
        self.assertNotIn("Shem MiShmuel, Miketz 1:2", refs)

    def test_scan_fts_candidates_near_rejects_distant_noise_and_reuses_cache(self) -> None:
        raw = 'במדרש כי הקב"ה מתאוה לתפלתן של צדיקים וממתין להם.'
        toks = czm.tokenize_raw(raw)
        zones = czm.partition_citation_zones(raw, toks)

        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE segments (sefaria_ref TEXT, he_ref TEXT, category TEXT, he_text TEXT, word_count INTEGER)"
        )
        conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
        filler = " ".join(["דבר"] * 40)
        distant_txt = f"הקדוש ברוך הוא {filler} מתאוה {filler} לתפלתן של צדיקים"
        prox_txt = "הקדוש ברוך הוא מתאוה לתפלתן של צדיקים"
        conn.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            ("Bereshit Rabbah 99:1", "בראשית רבה צ״ט:א׳", "midrash_aggadah", distant_txt, 90),
        )
        conn.execute("INSERT INTO segments_fts VALUES (?, ?)", ("Bereshit Rabbah 99:1", czm.norm_cons(distant_txt)))
        conn.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            ("Bereshit Rabbah 45:4", "בראשית רבה מ״ה:ד׳", "midrash_aggadah", prox_txt, 8),
        )
        conn.execute("INSERT INTO segments_fts VALUES (?, ?)", ("Bereshit Rabbah 45:4", czm.norm_cons(prox_txt)))

        shared_cache: dict[str, list[tuple[str, str, str, str]]] = {}
        hits = czm.scan_fts_candidates_in_segment(conn, raw, zones, toks, fts_cache=shared_cache)
        conn.close()
        refs = {h["sefaria_ref"] for h in hits}
        self.assertIn("Bereshit Rabbah 45:4", refs)
        self.assertNotIn("Bereshit Rabbah 99:1", refs)
        self.assertTrue(any(k.startswith("NEAR(") for k in shared_cache), f"Expected NEAR queries in {shared_cache}")

    def test_asymmetric_word_overlap_cached_views_consistency(self) -> None:
        target = "קודשא בריך הוא אסתכל באורייתא וברא עלמא"
        target_he = "הקדוש ברוך הוא הסתכל בתורה וברא עולם"
        s1_vals = [czm.asymmetric_word_overlap('קוב"ה אסתכל באורייתא', target) for _ in range(3)]
        s2_vals = [czm.asymmetric_word_overlap("הקדוש ברוך הוא הסתכל בתורה", target_he) for _ in range(3)]
        s3_vals = [czm.asymmetric_word_overlap("הקדוש ברוך הוא הסתכל בתורה", target) for _ in range(3)]
        s4_vals = [czm.asymmetric_word_overlap("מילה זרה לחלוטין שאין לה שייכות", target) for _ in range(3)]
        self.assertEqual(len(set(s1_vals)), 1)
        self.assertEqual(len(set(s2_vals)), 1)
        self.assertEqual(len(set(s3_vals)), 1)
        self.assertGreaterEqual(s1_vals[0], 0.85)
        self.assertGreaterEqual(s2_vals[0], 0.85)
        self.assertGreater(s3_vals[0], 0.50)
        self.assertEqual(s4_vals, [0.0, 0.0, 0.0])

    def test_ensure_sefaria_indexes_and_open_sqlite_pragmas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dbp = Path(tmp) / "idx_test.sqlite"
            with smio.open_sqlite(dbp, cache_kb=8192) as con:
                self.assertEqual(con.execute("PRAGMA cache_size").fetchone(), (-8192,))
                con.executescript(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        category TEXT,
                        intellectual_stream TEXT,
                        word_count INTEGER
                    );
                    CREATE TABLE cocitations (
                        anchor_ref TEXT NOT NULL,
                        target_ref TEXT NOT NULL,
                        category TEXT NOT NULL,
                        PRIMARY KEY (anchor_ref, target_ref)
                    );
                    """
                )
                created = smio.ensure_sefaria_indexes(con)
                self.assertIn("idx_segments_category_wc", created)
                self.assertIn("idx_segments_stream_wc", created)
                self.assertIn("idx_segments_ref_nocase", created)
                self.assertIn("idx_cocite_target", created)
                self.assertIn("idx_cocite_anchor_cat", created)
                # Absent optional tables (external_segments, passage_embeddings) are safely skipped
                self.assertNotIn("idx_ext_segments_wc", created)
                self.assertNotIn("idx_emb_ref_key", created)
                # Idempotent second call creates nothing
                self.assertEqual(smio.ensure_sefaria_indexes(con), [])
                plan = con.execute(
                    "EXPLAIN QUERY PLAN SELECT * FROM segments WHERE sefaria_ref LIKE 'Rashi on Genesis%'"
                ).fetchall()
                self.assertTrue(any("idx_segments_ref_nocase" in str(row) for row in plan), f"Plan: {plan}")

            with smio.open_sqlite(dbp, readonly=True, cache_kb=4096) as ro:
                self.assertEqual(ro.execute("PRAGMA cache_size").fetchone(), (-4096,))


class TestCitationChainBuilder(unittest.TestCase):
    def test_normalize_spaced_sefaria_refs(self) -> None:
        doc = {
            "maamar_id": "test-norm-01",
            "segments": [],
            "citations": [
                {
                    "citation_id": "c1",
                    "seg_index": 1,
                    "sefaria_ref": "Shabbat 22a 4",
                    "display_ref_he": "שבת כ״ב ע״א",
                },
                {
                    "citation_id": "c2",
                    "seg_index": 1,
                    "sefaria_ref": "Genesis 1 3",
                    "display_ref_he": "בראשית א׳:ג׳",
                },
            ],
        }
        # With empty in-memory SQLite, returns False
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as empty_con:
            self.assertFalse(ccb.normalize_spaced_sefaria_refs(doc, sqlite_cur=empty_con.cursor(), audits_by_id={}))

        # With in-memory SQLite segments + seg_he_refs, repairs both refs
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE segments (sefaria_ref TEXT, sefaria_url TEXT, he_ref TEXT)")
        conn.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT, he_ref TEXT)")
        conn.execute("INSERT INTO segments VALUES ('Shabbat 22a:4', 'https://www.sefaria.org/Shabbat.22a.4', '')")
        conn.execute(
            "INSERT INTO segments VALUES ('Genesis 1:3', 'https://www.sefaria.org/Genesis.1.3', 'בראשית א׳:ג׳')"
        )
        changed = ccb.normalize_spaced_sefaria_refs(doc, sqlite_cur=conn.cursor(), audits_by_id={})
        conn.close()
        self.assertTrue(changed)
        self.assertEqual(doc["citations"][0]["sefaria_ref"], "Shabbat 22a:4")
        self.assertEqual(doc["citations"][1]["sefaria_ref"], "Genesis 1:3")

    def test_deduplicate_same_segment_citations_merges_non_overlapping_anchors(self) -> None:
        raw = "ויאמר ה' אל אברם לך לך. ועוד כתיב לך לך מארצך."
        i1 = raw.index("ויאמר ה' אל אברם לך לך")
        i2 = raw.index("לך לך מארצך")
        doc: dict[str, Any] = {
            "maamar_id": "test-dedup-01",
            "segments": [{"seg_index": 1, "source_raw": raw}],
            "citations": [
                {
                    "citation_id": "c1",
                    "seg_index": 1,
                    "sefaria_ref": "Genesis 12:1",
                    "display_ref_he": "בראשית י״ב:א׳",
                    "source_anchor": {"char_start": i1, "char_end": i1 + 22, "exact_text": raw[i1 : i1 + 22]},
                    "verification": {"status": "verified", "method": "deterministic_ngram", "audit_id": "a1"},
                },
                {
                    "citation_id": "c2",
                    "seg_index": 1,
                    "sefaria_ref": "Genesis 12:1",
                    "display_ref_he": "בראשית י״ב:א׳",
                    "source_anchor": {"char_start": i2, "char_end": i2 + 12, "exact_text": raw[i2 : i2 + 12]},
                    "verification": {"status": "verified", "method": "blind_agent", "audit_id": "a2"},
                },
            ],
        }
        changed = ccb.deduplicate_same_segment_citations(doc)
        self.assertTrue(changed)
        self.assertEqual(len(doc["citations"]), 1)
        kept: dict[str, Any] = doc["citations"][0]
        self.assertEqual(kept["citation_id"], "c1")
        extra_anchors: list[dict[str, Any]] = kept.get("extra_anchors") or []
        self.assertEqual(len(extra_anchors), 1)
        self.assertEqual(extra_anchors[0]["char_start"], i2)

    def test_link_citation_chains_outer_inner_and_idempotency(self) -> None:
        raw = 'כמו שפירש רש"י עה"פ בראשית ברא אלקים בשביל ישראל.'
        i_rashi = raw.index('רש"י')
        i_verse = raw.index("בראשית ברא אלקים")
        cits: list[dict[str, Any]] = [
            {
                "citation_id": "cit-outer",
                "seg_index": 1,
                "sefaria_ref": "Rashi on Genesis 1:1",
                "display_ref_he": "רש״י על בראשית א׳:א׳",
                "category": "rishonim",
                "usage_role": "commentary",
                "source_anchor": {
                    "char_start": i_rashi,
                    "char_end": len(raw) - 1,
                    "exact_text": raw[i_rashi:-1],
                },
                "verification": {"status": "verified", "method": "deterministic_ngram", "audit_id": "a1"},
            },
            {
                "citation_id": "cit-inner",
                "seg_index": 1,
                "sefaria_ref": "Genesis 1:1",
                "display_ref_he": "בראשית א׳:א׳",
                "category": "tanach",
                "usage_role": "opening_catalyst",
                "source_anchor": {
                    "char_start": i_verse,
                    "char_end": i_verse + len("בראשית ברא אלקים"),
                    "exact_text": "בראשית ברא אלקים",
                },
                "verification": {"status": "verified", "method": "deterministic_ngram", "audit_id": "a2"},
            },
        ]
        doc: dict[str, Any] = {
            "maamar_id": "test-chain-01",
            "segments": [{"seg_index": 1, "discourse_role": "body", "source_raw": raw}],
            "citations": cits,
        }
        changed = ccb.link_citation_chains(doc)
        self.assertTrue(changed)
        by_id: dict[str, dict[str, Any]] = {c["citation_id"]: c for c in cits}
        child_ids = [ch["citation_id"] for ch in (by_id["cit-outer"].get("chain_children") or [])]
        self.assertIn("cit-inner", child_ids)
        cited_via_ids = [cv["citation_id"] for cv in (by_id["cit-inner"].get("cited_via") or [])]
        self.assertIn("cit-outer", cited_via_ids)

        # Full pipeline pass must be idempotent on a second run
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as chain_con:
            chain_cur = chain_con.cursor()
            ccb.process_shard_chains_and_diyuk(doc, sqlite_cur=chain_cur, audits_by_id={}, lic_resolver=None)
            snap = copy.deepcopy(doc)
            changed_again = ccb.process_shard_chains_and_diyuk(
                doc, sqlite_cur=chain_cur, audits_by_id={}, lic_resolver=None
            )
            self.assertFalse(changed_again)
            self.assertEqual(doc, snap)


if __name__ == "__main__":
    unittest.main()
