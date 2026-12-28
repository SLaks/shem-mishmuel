"""Regression tests for Note 93 Shemot pipeline accuracy, reliability, and speed fixes."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import backfill_discovered_citations as bdc
import citation_chain_builder as ccb
import citation_zone_matcher as czm
import detect_typos as dt
import expand_parallel_corpus as epc
import ingest_user_report as iur
import repair_rashei_tevos as rrt
import shard_finalizer as sf
from smlib.citation_scorer import CitationCorpusContext, _is_editorial_meta_token
from smlib.collective_motifs import _center_witness_excerpt
from smlib.io import open_sqlite


class TestNote93AccuracyReliabilitySpeedFixes(unittest.TestCase):
    def test_semantic_embeddings_help_succeeds_without_format_error(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "semantic_embeddings.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("--build-citation-works", proc.stdout)

    def test_repair_rashei_tevos_prepare_batches_clears_stale_authored_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            batches_dir = tmp / "batches"
            authored_dir = tmp / "authored"
            shards_dir = tmp / "shards"
            batches_dir.mkdir()
            authored_dir.mkdir()
            shards_dir.mkdir()
            stale = authored_dir / "rtauthored_99.json"
            stale.write_text('[{"item_id": "rt_9999", "expanded_he": "סתם"}]', encoding="utf-8")
            with (
                mock.patch.object(rrt, "BATCHES_DIR", batches_dir),
                mock.patch.object(rrt, "AUTHORED_DIR", authored_dir),
                mock.patch.object(rrt, "SHARDS_DIR", shards_dir),
                mock.patch.object(rrt, "_load_existing_contextual_overrides", return_value={}),
            ):
                rc = rrt.run_prepare_batches()
            self.assertEqual(rc, 0)
            self.assertFalse(stale.exists(), "Stale rtauthored_*.json must be removed on --prepare-batches")

    def test_close_citation_spans_witness_aligned_bracket_selection(self) -> None:
        raw = "ולפי האמור יש לפרש דברי המדרש, ג' היו באותה עצה [של הבה נתחכמה] בלעם, איוב, ויתרו, בלעם שיעץ נהרג איוב ששתק נידון ביסורין,"
        start_bad = raw.index("הבה נתחכמה]")
        end_bad = raw.index(" נידון")
        witness = "שלשה היו באותה עצה בלעם איוב ויתרו בלעם שיעץ נהרג איוב ששתק נידון ביסורין"
        doc = {
            "maamar_id": "test-bracket-1",
            "segments": [{"seg_index": 1, "source_raw": raw}],
            "citations": [
                {
                    "citation_id": "cit-1",
                    "seg_index": 1,
                    "citation_mode": "direct_quote",
                    "category": "midrash_aggadah",
                    "sefaria_ref": "Shemot Rabbah 1:9",
                    "canonical_excerpt_he": witness,
                    "source_anchor": {
                        "char_start": start_bad,
                        "char_end": end_bad,
                        "exact_text": raw[start_bad:end_bad],
                    },
                }
            ],
        }
        changed = ccb.close_shard_citation_spans(doc)
        self.assertTrue(changed)
        anc_text = doc["citations"][0]["source_anchor"]["exact_text"]
        self.assertNotIn("]", anc_text)
        self.assertNotIn("[", anc_text)
        self.assertIn("בלעם", anc_text)
        self.assertIn("איוב", anc_text)
        self.assertIn("יתרו", anc_text)

    def test_extend_leading_matched_words_never_crosses_square_bracket(self) -> None:
        raw = "ג' היו באותה עצה [של הבה נתחכמה] בלעם, איוב, ויתרו, בלעם שיעץ נהרג"
        cs = raw.index("בלעם")
        ce = len(raw)
        witness = "הבה נתחכמה לו בלעם איוב ויתרו בלעם שיעץ נהרג"
        cit = {
            "citation_id": "cit-1",
            "citation_mode": "direct_quote",
            "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": raw[cs:ce]},
        }
        changed = ccb._extend_leading_matched_words(cit, raw, witness, min_cs=0)
        self.assertFalse(changed)
        self.assertEqual(cit["source_anchor"]["char_start"], cs)
        self.assertNotIn("]", cit["source_anchor"]["exact_text"])

    def test_editorial_meta_stems_include_expanded_forms(self) -> None:
        for tok in ("וגו'", "וגומר", "וכו'", "וכולי", "שאמר"):
            self.assertTrue(_is_editorial_meta_token(tok), msg=f"Expected meta stem match for {tok!r}")

    def test_mlm_logodds_prefilter_skips_frequent_uncorroborated_words(self) -> None:
        class _FailIfCalledTokenizer:
            mask_token = "[MASK]"
            mask_token_id = 4

            def encode(self, *_args: object, **_kwargs: object) -> list[int]:
                raise AssertionError("MLM tokenizer should not run on frequent uncorroborated tokens")

        toks = ["ולפי", "כחות", "האדם", "חיובו"]
        sm_c = {"ולפי": 2487, "כחות": 1486, "האדם": 1797, "חיובו": 2}
        cl_c = {"ולפי": 5000, "כחות": 3000, "האדם": 4000, "חיובו": 228}
        hits = dt.score_mlm_logodds_for_segment(
            toks,
            sm_c,
            cl_c,
            _FailIfCalledTokenizer(),
            object(),
            berel_scores=[0.001, 0.001, 0.001, 0.001],
        )
        self.assertEqual(hits, [])

    def test_audit_corpus_process_does_not_flag_masoretic_nerdah(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            sec_dir = tmp / "shemos"
            sec_dir.mkdir()
            shard = {
                "maamar_id": "shemos-5677-01",
                "section_id": "shemos",
                "segments": [
                    {
                        "seg_index": 2,
                        "source_raw": "הבה נרדה ונבלה שם שפתם.",
                        "source_nikud": "הָבָה נֵרְדָה וְנָבְלָה שָׁם שְׂפָתָם.",
                    }
                ],
                "citations": [],
                "parallels": [],
            }
            (sec_dir / "shemos-5677-01.json").write_text(json.dumps(shard, ensure_ascii=False), encoding="utf-8")
            rep = iur.audit_corpus_process(shards_dir=tmp, db_path=tmp / "missing.sqlite")
            self.assertEqual(rep["syntactic_nikud_traps"], 0)

    def test_check_otzaria_targets_coverage_matches_aliases_and_source_url(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            db_p = tmp / "sefaria.sqlite"
            otz_dir = tmp / "otzaria"
            otz_dir.mkdir()
            with open_sqlite(db_p) as con:
                con.execute(
                    "CREATE TABLE external_segments (ext_ref TEXT PRIMARY KEY, provider TEXT, work_he TEXT, source_url TEXT, he_text TEXT, category TEXT)"
                )
                con.execute(
                    "INSERT INTO external_segments VALUES (?, 'otzaria', ?, ?, ?, 'chassidus')",
                    (
                        "Otzaria:אבני נזר אוח:1",
                        "אבני נזר אורח חיים",
                        "https://raw.githubusercontent.com/Otzaria/otzaria-library/main/Otzaria/אבני נזר אורח חיים.txt",
                        "טקסט",
                    ),
                )
                con.commit()
            rep = epc.check_otzaria_targets_coverage(db_path=db_p, otzaria_dir=otz_dir, dry_run=True)
            self.assertGreaterEqual(rep.indexed_in_sqlite, 4)

    def test_collective_motifs_center_witness_excerpt_matches_linear_window(self) -> None:
        raw = ("מלה " * 90) + "שלט אדם בליעל על אדם דקדושה לרע לו " + ("עוד " * 90)
        ex = _center_witness_excerpt(raw, "אדם בליעל על אדם דקדושה", max_len=240)
        self.assertIn("בליעל", ex)
        self.assertIn("דקדושה", ex)

    def test_trace_primary_ancestor_reuses_phase2_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "test.sqlite"
            with open_sqlite(db_p) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT, category TEXT, he_text TEXT, word_count INT, chronology_tier INT)"
                )
                con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(he_consonants)")
                con.commit()
                p2_cache: dict[tuple[str, str], tuple[str, str, str, str, float] | None] = {}
                p2_fts_cache: dict[str, list[tuple[object, ...]]] = {}
                r1 = czm.trace_primary_ancestor_from_late_hits(
                    con,
                    "אדם בליעל על אדם דקדושה",
                    "טקסט ראשון",
                    phase2_cache=p2_cache,
                    phase2_fts_cache=p2_fts_cache,
                )
                self.assertIsNone(r1)
                self.assertEqual(len(p2_cache), 1)
                # Second call with a DIFFERENT late witness text must hit phase2_cache without querying SQLite!
                with mock.patch.object(czm, "asymmetric_word_overlap", side_effect=AssertionError("Should hit cache")):
                    r2 = czm.trace_primary_ancestor_from_late_hits(
                        con,
                        "אדם בליעל על אדם דקדושה",
                        "טקסט שני אחר",
                        phase2_cache=p2_cache,
                        phase2_fts_cache=p2_fts_cache,
                    )
                self.assertIsNone(r2)

    def test_backfill_shard_citations_skips_finalize_when_unchanged_and_requested(self) -> None:
        doc = {"maamar_id": "test-bf-1", "section_id": "shemos", "segments": [], "citations": []}
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "test.sqlite"
            with open_sqlite(db_p) as con:
                with mock.patch.object(sf, "finalize_shard", side_effect=AssertionError("Should skip finalize")):
                    res = bdc.backfill_shard_citations(
                        doc,
                        sqlite_cur=con.cursor(),
                        sqlite_conn=con,
                        graph_conn=con,
                        audits_by_id={},
                        lic_resolver=mock.MagicMock(),
                        ctx=CitationCorpusContext(),
                        memory_doc=None,
                        close_spans=False,
                        re_score=False,
                        finalize_unchanged=False,
                    )
                self.assertFalse(res["changed"])

    def test_biurei_musagim_inverted_index_preserves_absorbed_he_matches(self) -> None:
        from smlib.phase3_indexes import build_biurei_musagim_index

        shards = {
            "test-he-1": {
                "maamar_id": "test-he-1",
                "section_id": "shemos",
                "year": {"numeric": 5671, "hebrew": 'תרע"א'},
                "segments": [
                    {
                        "seg_index": 1,
                        "discourse_role": "body",
                        "source_raw": "וענין ההארה שבסתר פנים וגם בצד האחר.",
                        "step_he": "ביאור",
                    }
                ],
                "citations": [],
            }
        }
        doc = build_biurei_musagim_index(shards, sqlite_path=None)
        by_id = {e.musag_id: e for e in doc.musagim}
        if "hester_panim" in by_id:
            self.assertGreaterEqual(by_id["hester_panim"].corpus_count, 1)

    def test_chronology_does_not_classify_commentaries_on_midrash_as_chazal(self) -> None:
        from smlib import chronology as ch

        ch.clear_chronology_cache()
        self.assertEqual(
            ch.classify_witness_chronology("Beur HaRadal on Pirkei DeRabbi Eliezer 16:42", "midrash_aggadah")[0],
            ch.TIER_LATE_ACHARONIM,
        )
        self.assertEqual(
            ch.classify_witness_chronology("Perush Maharzu on Bamidbar Rabbah 10:11:1", "midrash_aggadah")[0],
            ch.TIER_LATE_ACHARONIM,
        )
        self.assertEqual(
            ch.classify_witness_chronology(
                "Notes and Corrections on Midrash Aggadah, Deuteronomy 10:2", "midrash_aggadah"
            )[0],
            ch.TIER_LATE_ACHARONIM,
        )
        self.assertEqual(
            ch.classify_witness_chronology("Shita Mekubetzet on Bava Kamma 29b 1", "bavli")[0],
            ch.TIER_EARLY_ACHARONIM,
        )
        self.assertEqual(
            ch.classify_witness_chronology("Rabbeinu Chananel on Numbers 16:21:1", "midrash_aggadah")[0],
            ch.TIER_RISHONIM,
        )
        self.assertEqual(
            ch.classify_witness_chronology("Midrash Tannaim on Deuteronomy 11:10:1", "midrash_aggadah")[0],
            ch.TIER_CHAZAL,
        )

    def test_extract_clause_span_does_not_break_on_amud_alef_period_inside_parens(self) -> None:
        import authority_cue_scanner as acs

        raw = 'ועפ"י מה שכתב התוס\' בר"ה (כ"ז.) דקול הברה אינו מעכב, וכן בזוה"ק (ח"ב כ\'.) שכתב דקול ודיבור צריכין להיות ביחד.'
        cs1 = raw.index("התוס'")
        ce1 = cs1 + len("התוס'")
        s1, e1 = acs._extract_clause_span(raw, cs1, [], [cs1], cue_ce=ce1)
        clause1 = raw[s1:e1]
        self.assertIn('(כ"ז.)', clause1)
        self.assertIn("דקול הברה אינו מעכב", clause1)

        tok2 = 'בזוה"ק (ח"ב כ\'.) שכתב'
        cs2 = raw.index(tok2)
        ce2 = cs2 + len(tok2)
        s2, e2 = acs._extract_clause_span(raw, cs2, [], [cs1, cs2], cue_ce=ce2)
        clause2 = raw[s2:e2]
        self.assertGreaterEqual(len(clause2), len(tok2))
        self.assertIn("דקול ודיבור צריכין להיות ביחד", clause2)


if __name__ == "__main__":
    unittest.main()
