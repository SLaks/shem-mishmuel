#!/usr/bin/env python3
"""Offline unit and regression tests for the Hybrid Missing-Citation Hunter & two-tier local embeddings."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import external_source_resolver as esr  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402
import resolve_unresolved_citations as ruc  # noqa: E402
import semantic_embeddings as se  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
import validate_batch as vb  # noqa: E402
import validate_data as vd  # noqa: E402
from smlib.blind import GateError  # noqa: E402


class TestDirectionalWindowAndContractions(unittest.TestCase):
    def test_piotrkow_contraction_and_author_noise_stripping(self) -> None:
        exp = esr.expand_piotrkow_contractions("אפשר שיהי' עבודה הי' אפי' בחי' גדולה")
        self.assertIn("שיהיה", exp)
        self.assertIn("היה", exp)
        self.assertIn("אפילו", exp)
        self.assertIn("בחינת", exp)

        terms = esr.extract_query_terms_for_fts('כמ"ש מהר"ל, גלות שהוא לשון התגלות שיהי\' אור')
        self.assertNotIn("מהר", terms)
        self.assertIn("גלות", terms)
        self.assertIn("התגלות", terms)
        self.assertIn("שיהיה", terms)

    def test_directional_claim_window_post_and_pre_cues(self) -> None:
        # Post-positioned cue (`כמ"ש מהר"ל`) should recover the preceding clause
        ctx_post = (
            "התורה ניתנה בפומבי וכל האומות היו שומעים את הקול, ועל כן בגלות שהוא לשון התגלות "
            'כמ"ש מהר"ל, אי אפשר שיהי\' עבודה דומיא דעבודת המקדש אלא נרות'
        )
        views_post = esr.extract_directional_claim_window(
            'כמ"ש מהר"ל, אי אפשר שיהי\' עבודה',
            ctx_post,
            step_summary_he="טעם הישארות מצוות הנרות בגבולין",
        )
        self.assertTrue(any("התגלות" in v for v in views_post), f"Expected preceding clause in {views_post}")
        self.assertTrue(any("מצוות הנרות" in v for v in views_post))

        # Pre-positioned cue (`במדרש פ' ויחי`) should capture the following clause
        ctx_pre = (
            "ולפי האמור יש לומר טעם למה נזדמן לזה פגם ברית הלשון, "
            "דהנה במדרש פ' ויחי שיוסף בערך השבטים הוא כערך הראש להגוף, ועל כן נתקן הכל"
        )
        views_pre = esr.extract_directional_claim_window("במדרש פ' ויחי", ctx_pre, step_summary_he="")
        self.assertTrue(any("כערך הראש להגוף" in v for v in views_pre), f"Expected following clause in {views_pre}")


class TestScopedFtsLocusAndCocitation(unittest.TestCase):
    def test_work_scoped_fts_avoids_limit_starvation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "test.sqlite"
            con = sqlite3.connect(str(db_p))
            ftr.ensure_db_schema(con)
            rows = []
            # 100 unrelated passages sharing query words ("מלכות", "רשעה", "התורה")
            for idx in range(1, 101):
                rows.append(
                    (
                        f"OtherBook {idx}:1",
                        f"מלכות רשעה ותפילה והתורה הזאת בדברי אחרים פרק {idx}",
                        "chassidus",
                        "ספר אחר",
                        "אחר",
                        f"ספר אחר {idx}",
                    )
                )
            rows.append(
                (
                    "Siddur Ashkenaz, Weekday, Shacharit, Tachanun 42",
                    "והנה אין לנו שיור רק התורה הזאת בלבד",
                    "liturgy",
                    "סידור אשכנז",
                    "תפילה",
                    "תפילת תחנון",
                )
            )
            ftr.upsert_sqlite_segments(con, rows)
            con.close()

            with mock.patch.object(esr, "DB_PATH", db_p), mock.patch.object(esr, "OVERRIDES_PATH", Path(tmp) / "none.json"):
                matcher = esr.LocalMultiProviderMatcher()
                try:
                    hits = matcher.scoped_fts_search(
                        "שאין לנו שיור רק התורה הזאת",
                        "תפילת תחנון",
                        ["Siddur Ashkenaz, Weekday, Shacharit, Tachanun"],
                        "rishonim",
                        limit=20,
                    )
                    refs = [h[1] for h in hits]
                    self.assertIn("Siddur Ashkenaz, Weekday, Shacharit, Tachanun 42", refs)
                finally:
                    matcher.close()

    def test_hierarchical_ref_repair_and_cocitation_triangulation(self) -> None:
        repaired = esr.repair_malformed_sefaria_refs(
            "ספר מצוות גדול (סמ\"ג), הלכות חנוכה",
            [
                "Sefer Mitzvot Gadol, Positive Commandments Commandments",
                "Sha'ar HaKavanot Inyan Rosh Chodesh",
                "Bereshit Rabbah, Vayechi",
            ],
        )
        self.assertIn("Sefer Mitzvot Gadol, Positive Commandments", repaired)
        self.assertIn("Sha'ar HaKavanot, Inyan Rosh Chodesh", repaired)
        self.assertIn("Bereshit Rabbah 96", repaired)

        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "cocite.sqlite"
            con = sqlite3.connect(str(db_p))
            ftr.ensure_db_schema(con)
            esr.ensure_external_tables(con)
            ftr.upsert_sqlite_segments(
                con,
                [
                    ("Daniel 2:21", "יָהֵב חָכְמְתָא לְחַכִּימִין", "tanach", "דניאל", "תנ\"ך", "דניאל ב׳:כ״א"),
                    ("Rashi on Daniel 2:21:1", "למבקשי בינה ודעת מוסיף חכמה", "tanach", "רש\"י על דניאל", "רש\"י", "רש\"י על דניאל ב׳:כ״א"),
                ],
            )
            con.execute("INSERT INTO cocitations (anchor_ref, target_ref, category) VALUES ('Daniel 2:21', 'Rashi on Daniel 2:21:1', 'tanach')")
            con.execute(
                "CREATE TABLE external_cocitations (anchor_ref TEXT NOT NULL, ext_ref TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', PRIMARY KEY (anchor_ref, ext_ref))"
            )
            con.execute(
                "INSERT INTO external_segments VALUES ('Otzaria:רשב\"א תענית#1', 'otzaria', 'https://example.org/r', 'חידושי הרשב\"א על תענית', 'רשב\"א', 'rishonim', 'צדיקים עדיפי מישרים', 'צדיקים עדיפי מישרים', 3, 'תענית טו')"
            )
            con.execute("INSERT INTO external_cocitations VALUES ('Taanit 15a:1', 'Otzaria:רשב\"א תענית#1', 'rishonim')")
            con.commit()

            coc_rashi = esr.find_cocitation_candidates(con, ["Daniel 2:21"], "פירוש רש\"י", [], "rishonim")
            self.assertEqual(coc_rashi[0][:2], ("segments", "Rashi on Daniel 2:21:1"))

            coc_rashba = esr.find_cocitation_candidates(con, ["Taanit 15a:1"], "חידושי הרשב\"א", [], "rishonim")
            self.assertEqual(coc_rashba[0][:2], ("external_segments", "Otzaria:רשב\"א תענית#1"))
            con.close()


class TestTwoTierEmbeddingsIsolationAndRerankCache(unittest.TestCase):
    def test_fast_index_and_rerank_cache_preserve_passage_embeddings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "emb.sqlite"
            con = sqlite3.connect(str(db_p))
            se.ensure_embeddings_table(con)
            se.ensure_citation_fast_tables(con)
            se.ensure_citation_rerank_cache(con)

            # Seed an existing 2048d parallel passage_embeddings row; ensure B1/B2 never mutate it
            dummy_17b = np.zeros(2048, dtype=np.float16).tobytes()
            con.execute(
                "INSERT INTO passage_embeddings VALUES ('segments', 'Existing 1:1', 'maharal', 'maharal', ?)",
                (dummy_17b,),
            )

            # Seed tiny 384d fast vectors
            v_match = np.zeros(384, dtype=np.float32)
            v_match[0] = 1.0
            v_other = np.zeros(384, dtype=np.float32)
            v_other[1] = 1.0
            con.execute(
                "INSERT INTO citation_embeddings_fast VALUES ('segments', 'Ner Mitzvah 1:5', 0, 'נר_מצוה', ?)",
                (v_match.astype(np.float16).tobytes(),),
            )
            con.execute(
                "INSERT INTO citation_embeddings_fast VALUES ('segments', 'Other 1:1', 0, 'אחר', ?)",
                (v_other.astype(np.float16).tobytes(),),
            )
            con.commit()

            q_vec = np.array([v_match], dtype=np.float32)
            with mock.patch.object(se, "encode_queries", return_value=q_vec):
                hits = se.search_citation_fast_dense(
                    con,
                    ["גלות לשון התגלות"],
                    book_names_he=["נר מצוה"],
                    top_k=5,
                )
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0][1:4], ("segments", "Ner Mitzvah 1:5", 0))

            # Calibrated ein-mishpat threshold check
            self.assertAlmostEqual(se.config_for_profile("ein-mishpat-ai-1.7b").citation_min_score, 0.28)
            self.assertAlmostEqual(se.config_for_profile("e5-small").citation_min_score, 0.72)

            # Test lazy rerank cache hit + write-through (mock model encoding once)
            fake_doc_vecs = np.zeros((1, 2048), dtype=np.float32)
            fake_doc_vecs[0, 3] = 1.0
            fake_q_vecs = np.zeros((1, 2048), dtype=np.float32)
            fake_q_vecs[0, 3] = 0.8
            fake_q_vecs[0, 4] = 0.6

            class _FakeModel:
                prompts = {"document": "", "sources_of_ruling": ""}

            with (
                mock.patch.object(se, "_load_model", return_value=_FakeModel()),
                mock.patch.object(se, "_encode_text_batch", return_value=fake_doc_vecs) as enc_mock,
                mock.patch.object(se, "encode_queries", return_value=fake_q_vecs),
            ):
                r1 = se.rerank_citation_candidates_ein_mishpat(
                    con,
                    ["לשון התגלות"],
                    [("segments", "Ner Mitzvah 1:5", 0, "טקסט מנר מצוה")],
                    profile_name="ein-mishpat-ai-1.7b",
                )
                self.assertEqual(enc_mock.call_count, 1)
                self.assertAlmostEqual(r1[0][0], 0.8, places=3)

                # Second call MUST hit SQLite cache with zero re-encoding!
                r2 = se.rerank_citation_candidates_ein_mishpat(
                    con,
                    ["לשון התגלות"],
                    [("segments", "Ner Mitzvah 1:5", 0, "טקסט מנר מצוה")],
                    profile_name="ein-mishpat-ai-1.7b",
                )
                self.assertEqual(enc_mock.call_count, 1)
                self.assertAlmostEqual(r2[0][0], 0.8, places=3)

            # Confirm passage_embeddings remained strictly untouched
            self.assertEqual(con.execute("SELECT COUNT(*) FROM passage_embeddings").fetchone()[0], 1)
            con.close()


class TestValidatorsCanaryAndOralSchema(unittest.TestCase):
    def test_validate_batch_hyde_and_unresolved_blind(self) -> None:
        in_h = [{"uid": "unres-cit-1", "work_he": "זוהר הקדוש"}]
        good_h = [
            {
                "uid": "unres-cit-1",
                "claim_he": "תרין רעין דלא מתפרשין הן מחשבה והרהור",
                "hypotheses_he": ["תרין רעין דלא מתפרשין לעלמין"],
                "oral_vs_written_hint": "likely_printed_work",
            }
        ]
        cnt, errs, _w = vb.validate_hyde_expand(in_h, good_h)
        self.assertEqual(cnt, 1)
        self.assertEqual(errs, [])

        in_b = [{"uid": "u1", "items": [{"bid": "ub1-0001", "tgt_ref_opaque": "מועמד #1", "tgt_he": "טקסט"}]}]
        good_b = [
            {
                "bid": "ub1-0001",
                "src_claim": "המאמר מביא בשם המקובלים כי החכמה והבינה אינן נפרדות לעולם זו מזו",
                "tgt_claim": "המקור בזוהר מבאר כי חכמה ובינה הם שני רעים שאין מתפרדים לעולם",
                "v": "accepted",
            }
        ]
        cnt_b, errs_b, _wb = vb.validate_unresolved_blind(in_b, good_b)
        self.assertEqual(cnt_b, 1)
        self.assertEqual(errs_b, [])

        bad_b = [{**good_b[0], "v": "maybe"}]
        _, errs_bad, _ = vb.validate_unresolved_blind(in_b, bad_b)
        self.assertTrue(errs_bad)

    def test_canary_gate_and_confirmed_oral_schema_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            vdir = run_dir / "blind_s2_verdicts"
            vdir.mkdir(parents=True)
            (run_dir / "reranked_candidates.json").write_text(
                json.dumps({"entries": []}, ensure_ascii=False), encoding="utf-8"
            )
            # 2 decoys, 1 false accept = 50% >= 3% -> MUST raise GateError even under python -O
            (run_dir / "blind_key_s2.json").write_text(
                json.dumps(
                    {
                        "by_bid": {
                            "ub2-0001": {"uid": "unres-x", "is_canary": True, "source_table": "segments", "ref_key": "A 1"},
                            "ub2-0002": {"uid": "unres-y", "is_canary": True, "source_table": "segments", "ref_key": "A 2"},
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (vdir / "v_01.json").write_text(
                json.dumps(
                    {
                        "verdicts": [
                            {"bid": "ub2-0001", "src_claim": "טענה א " * 4, "tgt_claim": "טענה ב " * 4, "v": "accepted"},
                            {"bid": "ub2-0002", "src_claim": "טענה ג " * 4, "tgt_claim": "טענה ד " * 4, "v": "rejected"},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with self.assertRaises(GateError):
                ruc.mode_commit_overrides(run_dir, ruc.DEFAULT_HUNTER_CONFIG)

            # Now test confirmed_oral_tradition round-trip & schema validation
            ovr_p = Path(tmp) / "overrides.json"
            ovr_p.write_text(
                json.dumps(
                    {
                        "by_unresolved_id": {},
                        "by_source_key": {},
                        "confirmed_oral_by_unresolved_id": {
                            "unres-cit-test-01": {
                                "reason_he": "שמועה בעל פה",
                                "checked_corpora": ["אבני נזר"],
                                "verified_at": "2026-12-06T00:00:00Z",
                            }
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            shards = {
                "chanukah-5671-01": {
                    "maamar_id": "chanukah-5671-01",
                    "section_id": "chanukah",
                    "year": {"hebrew": "תרע״א"},
                    "title": {"header_he": "מאמר א"},
                    "segments": [
                        {
                            "seg_index": 1,
                            "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:1",
                            "source_raw": "שמעתי מכ\"ק אאמו\"ר זצללה\"ה בענין נר חנוכה",
                        }
                    ],
                    "citations": [
                        {
                            "citation_id": "cit-test-01",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 0, "char_end": 20, "exact_text": "שמעתי מכ\"ק אאמו\"ר"},
                            "display_ref_he": "אבני נזר",
                            "category": "acharonim_chassidus",
                            "citation_mode": "paraphrase",
                            "usage_role": "proof_text",
                            "source_text_available": False,
                            "source_provider": "unavailable",
                            "verification": {"status": "unconfirmed_marked_circle", "audit_id": "aud-cit-test-01"},
                        }
                    ],
                }
            }
            unres_out = Path(tmp) / "unresolved.json"
            doc = uss.rebuild_unresolved_sources_from_shards(
                shards,
                toc_meta_by_mid={"chanukah-5671-01": {"section_title_he": "חנוכה", "shard_path": "data/maamarim/chanukah/chanukah-5671-01.json"}},
                out_path=unres_out,
                overrides_path=ovr_p,
                write=True,
            )
            self.assertEqual(doc["entries"][0]["resolution_status"], "confirmed_oral_tradition")
            schema = json.loads((ROOT / "schema" / "unresolved-sources.schema.json").read_text(encoding="utf-8"))
            errs = vd.ValidationErrorList()
            vd.validate_against_schema(doc, schema, schema, "unresolved_sources", errs)
            self.assertEqual(errs.errors, [])


if __name__ == "__main__":
    unittest.main()
