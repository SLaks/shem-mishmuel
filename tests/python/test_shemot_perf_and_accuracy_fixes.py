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

    def test_close_citation_spans_trims_trailing_unmatched_open_paren_after_balanced_pair(self) -> None:
        from smlib import citation_matcher as cm

        raw = "(ישעיהו מ׳:כ״ו) המוציא במספר צבאם לכולם בשם יקראו וכתוב אחד אומר (תהילים קמז) מונה מספר לכוכבים"
        cs = 0
        ce = raw.index(" קמז")
        cits = [
            {
                "citation_id": "cit-trailing-paren",
                "seg_index": 4,
                "sefaria_ref": "Shemot Rabbah 1:3",
                "canonical_excerpt_he": "המוציא במספר צבאם לכולם בשם יקראו וכתוב אחד אומר",
                "source_text_available": True,
                "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": raw[cs:ce]},
            }
        ]
        cm.close_citation_spans(raw, cits, seg_index=4)
        exact = cits[0]["source_anchor"]["exact_text"]
        self.assertEqual(exact.count("("), exact.count(")"))
        self.assertIn("המוציא במספר צבאם", exact)

        # Also verify trimming when the unmatched `(` has no close within 24 chars
        raw_far = (
            "(ישעיהו מ׳:כ״ו) המוציא במספר צבאם לכולם בשם יקראו וכתוב אחד אומר (תהילים פרק קמז פסוק ד ועוד הרבה מילים)"
        )
        ce_far = raw_far.index(" פרק")
        cits_far = [
            {
                "citation_id": "cit-trailing-paren-far",
                "seg_index": 4,
                "sefaria_ref": "Shemot Rabbah 1:3",
                "canonical_excerpt_he": "המוציא במספר צבאם לכולם בשם יקראו וכתוב אחד אומר",
                "source_text_available": True,
                "source_anchor": {"char_start": 0, "char_end": ce_far, "exact_text": raw_far[:ce_far]},
            }
        ]
        cm.close_citation_spans(raw_far, cits_far, seg_index=4)
        exact_far = cits_far[0]["source_anchor"]["exact_text"]
        self.assertEqual(exact_far.count("("), exact_far.count(")"))
        self.assertNotIn("(תהילים", exact_far)

    def test_obligation_ledger_rt_disambiguation_and_external_provider_discharge(self) -> None:
        import sqlite3
        from smlib import obligation_ledger as ol
        from smlib.adaptive_learning import AdaptiveLearningStore

        alias_lookup = {
            'ר"י': {
                "authority_id": "rabbeinu_yonah",
                "canonical_he": "רבינו יונה",
                "aliases_he": ["רבינו יונה", 'ר"י'],
                "category": "rishonim",
                "sefaria_book_prefixes": ["Sha'arei Teshuvah%"],
            },
            'הזוה"ק': {
                "authority_id": "zohar",
                "canonical_he": "זוהר הקדוש",
                "aliases_he": ["זוהר", 'הזוה"ק'],
                "category": "zohar_kabbalah",
                "sefaria_book_prefixes": ["Zohar%"],
            },
        }
        store = AdaptiveLearningStore(Path("_unused_learning.json"), {"schema_version": "1.0.0", "pipelines": {}})
        con = sqlite3.connect(":memory:")
        try:
            seg = {
                "seg_index": 1,
                "source_raw": 'ור"י אמר דאין זה כן',
                "rashei_tevos": [{"abbr": 'ור"י', "expanded_he": "ורבי יהושע", "char_start": 0, "char_end": 4}],
                "glosses_he": [
                    {
                        "phrase_he": "רעוא דרעוין",
                        "gloss_he": "כינוי בזוהר לעת רצון בסעודה שלישית בשבת",
                        "char_start": 0,
                        "char_end": 5,
                    }
                ],
            }
            obs = ol.extract_segment_obligations(seg, alias_lookup=alias_lookup, store=store, sqlite_cur=con.cursor())
            self.assertFalse(any(o["authority_id"] == "rabbeinu_yonah" for o in obs))
            self.assertFalse(any(o["channel"] == "gloss_source_ref" and o["tier"] == "tier1" for o in obs))

            ob_zohar = {
                "char_start": 10,
                "char_end": 16,
                "surface_he": 'הזוה"ק',
                "expanded_he": "הזוהר הקדוש",
                "channel": "rt_authority",
                "authority_id": "zohar",
                "category": "zohar_kabbalah",
                "sefaria_book_prefixes": ["Zohar%"],
            }
            ext_cit = {
                "citation_id": "cit-cue-1",
                "category": "zohar_kabbalah",
                "sefaria_ref": "Otzaria:פירוש מאמר הזוהר",
                "source_provider": "otzaria",
                "source_text_available": True,
                "source_anchor": {"char_start": 10, "char_end": 28, "exact_text": 'הזוה"ק ריש פרשה'},
            }
            cov = ol._is_obligation_covered(ob_zohar, [ext_cit], [], set(), seg_raw='0123456789הזוה"ק ריש פרשה זו')
            self.assertEqual(cov, "discharged_by_citation")
        finally:
            con.close()

    def test_build_graph_pillars_shards_emits_all_five_pillars_and_manifest(self) -> None:
        import build_beit_midrash_graph as bbmg

        gdoc = {
            "schema_version": "1.0.0",
            "generated_at": "2026-12-28T00:00:00Z",
            "stats": {"maamarim_indexed": 2},
            "kushya_matrix": [{"k": 1}],
            "halacha_bridge_graph": [{"h": 1}],
            "rare_pair_bridges": [{"r": 1}],
            "longitudinal_chains": [{"l": 1}],
            "mashal_index": [{"m": 1}],
            "lineage_triads": [{"t": 1}],
            "citation_expounder_graph": [{"e": 1}],
            "beit_abba_echoes": [{"b": 1}],
        }
        shards = bbmg.build_graph_pillars_shards(gdoc)
        self.assertEqual(
            set(shards.keys()),
            {"manifest.json", "bridges.json", "meshalim.json", "lineage.json", "expounders.json", "echoes.json"},
        )
        self.assertEqual(shards["expounders.json"]["pillar"], "expounders")
        self.assertEqual(shards["expounders.json"]["citation_expounder_graph"], [{"e": 1}])
        self.assertEqual(
            shards["manifest.json"]["pillars"]["expounders"]["path"],
            "data/indexes/graph_pillars/expounders.json",
        )

    def test_work_matcher_rejects_unrequested_supercommentaries_and_tanach_for_midrash(self) -> None:
        from smlib import work_matcher as wm

        # Base work requested -> supercommentary must be rejected
        self.assertFalse(
            wm.is_work_consistent(
                "רמב״ם", ["רמב״ם"], "Migdal Oz on Mishneh Torah, Repentance 8:2:1", "מגדל עוז", "rishonim", "sefaria"
            )[0]
        )
        self.assertFalse(
            wm.is_work_consistent(
                "זוהר הקדוש",
                ["זוהר הקדוש"],
                "Ohr HaChammah on Zohar 3:290:2",
                "אור החמה על הזוהר",
                "zohar_kabbalah",
                "sefaria",
            )[0]
        )
        self.assertFalse(
            wm.is_work_consistent(
                "שמות רבה",
                ["שמות רבה"],
                "Etz Yosef on Shemot Rabbah 5:18:9",
                "עץ יוסף על שמות רבה",
                "acharonim_chassidus",
                "sefaria",
            )[0]
        )
        self.assertFalse(
            wm.is_work_consistent(
                "שמות רבה",
                ["שמות רבה"],
                "Otzaria:עץ יוסף על שמות רבה#12",
                "עץ יוסף על שמות רבה",
                "acharonim_chassidus",
                "otzaria",
            )[0]
        )
        self.assertFalse(wm.is_work_consistent("שמות רבה", ["שמות רבה"], "Exodus 4:30", "שמות", "tanach", "sefaria")[0])
        # Base work itself, standalone Hebrew commentary queries, & explicitly named commentary remain accepted
        self.assertTrue(
            wm.is_work_consistent(
                "שמות רבה", ["שמות רבה"], "Shemot Rabbah 5:18", "שמות רבה", "midrash_aggadah", "sefaria"
            )[0]
        )
        self.assertTrue(
            wm.is_work_consistent(
                "כסף משנה",
                ["כסף משנה"],
                "Kessef Mishneh on Mishneh Torah, Repentance 8:2",
                "כסף משנה",
                "acharonim_chassidus",
                "sefaria",
            )[0]
        )
        self.assertTrue(
            wm.is_work_consistent(
                "עץ יוסף על שמות רבה",
                ["עץ יוסף על שמות רבה"],
                "Etz Yosef on Shemot Rabbah 5:18:9",
                "עץ יוסף על שמות רבה",
                "acharonim_chassidus",
                "sefaria",
            )[0]
        )
        self.assertFalse(
            wm.is_work_consistent(
                "עץ יוסף על שמות רבה",
                ["עץ יוסף על שמות רבה"],
                "Shemot Rabbah 5:18",
                "שמות רבה",
                "midrash_aggadah",
                "sefaria",
            )[0]
        )

    def test_cue_rescan_seeds_all_midrash_prefixes_and_pins_waivers_idempotently(self) -> None:
        import tempfile

        import authority_cue_scanner as acs
        from smlib.adaptive_learning import AdaptiveLearningStore

        seeds = {a["authority_id"]: a for a in acs._build_seed_authorities()}
        midrash_prefs = set(seeds["midrash"]["sefaria_book_prefixes"])
        self.assertIn("Shemot Rabbah%", midrash_prefs)
        self.assertIn("Vayikra Rabbah%", midrash_prefs)
        self.assertIn("Midrash Tanchuma%", midrash_prefs)

        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore(Path(td) / "learning.json", {"schema_version": "1.0.0", "pipelines": {}})
            store.mark_run_applied("authority_cue", "demo_run")
            acs.record_cue_rescan_feedback(
                store,
                "demo_run",
                inv_by_id={
                    "cue-1": {
                        "cue_id": "cue-1",
                        "maamar_id": "shemos-5673-01",
                        "seg_index": 12,
                        "cue_token": "בזוה\"ק פ' אמור:",
                        "category": "zohar_kabbalah",
                    }
                },
                authored={"cue-1": {"cue_id": "cue-1", "resolution": "non_citational"}},
                blind_meta={},
                verdicts={},
            )
            waived = store.get_active_set("obligation_ledger", "waived_obligations")
            self.assertIn("shemos-5673-01:12:בזוה ק", waived)

    def test_quote_worthiness_preserves_explicit_cue_topical_two_word_anchor(self) -> None:
        import sqlite3
        import tempfile

        from smlib.adaptive_learning import AdaptiveLearningStore
        from smlib.quote_worthiness import evaluate_citation_worthiness
        from smlib.works_registry import get_works_registry

        reg = get_works_registry()
        con = sqlite3.connect(":memory:")
        try:
            with tempfile.TemporaryDirectory() as td:
                store = AdaptiveLearningStore(Path(td) / "learning.json", {"schema_version": "1.0.0", "pipelines": {}})
                raw = 'דסעודת הלילה איתא בכתבי האריז"ל שהיא יצחק, ובמהר"ל שיצחק תיקן'
                cs = raw.index("שהיא יצחק")
                ce = cs + len("שהיא יצחק")
                cit = {
                    "citation_id": "cit-cue-shemos-5671-02-s01-011",
                    "seg_index": 1,
                    "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": "שהיא יצחק"},
                    "category": "zohar_kabbalah",
                    "citation_mode": "paraphrase",
                    "sefaria_ref": "External:כתבי האר״י",
                    "display_ref_he": "כתבי האר״י",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                }
                dec = evaluate_citation_worthiness(
                    cit, raw, seg_citations=[cit], sqlite_cur=con.cursor(), store=store, reg=reg
                )
                self.assertTrue(dec.keep, f"Expected explicit cit-cue topical anchor to be kept, got {dec}")
        finally:
            con.close()

    def test_unify_intra_maamar_unresolved_never_overwrites_otzaria_or_cross_category_commentary(self) -> None:
        import citation_chain_builder as ccb

        doc = {
            "maamar_id": "shemos-test",
            "segments": [{"seg_index": 1, "source_raw": 'בבעה"ט בני ישראל הבאים מצרימה ס"ת מילה'}],
            "citations": [
                {
                    "citation_id": "cit-verse",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 7, "char_end": 29, "exact_text": "בני ישראל הבאים מצרימה"},
                    "category": "tanach",
                    "display_ref_he": "שמות א׳:א׳",
                    "sefaria_ref": "Exodus 1:1",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                },
                {
                    "citation_id": "cit-otz",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 7, "char_end": 38, "exact_text": 'בני ישראל הבאים מצרימה ס"ת מילה'},
                    "category": "rishonim",
                    "display_ref_he": "בעל הטורים על שמות",
                    "sefaria_ref": "Otzaria:שמות - בעל הטורים (קטע א׳)",
                    "source_text_available": True,
                    "source_provider": "otzaria",
                },
                {
                    "citation_id": "cit-ext-rashi",
                    "seg_index": 2,
                    "source_anchor": {"char_start": 7, "char_end": 29, "exact_text": "בני ישראל הבאים מצרימה"},
                    "category": "rishonim",
                    "display_ref_he": "רש״י על שמות",
                    "sefaria_ref": "External:רש״י על שמות",
                    "source_text_available": False,
                    "source_provider": "unavailable",
                },
            ],
        }
        changed = ccb.unify_intra_maamar_unresolved(doc, lic_resolver=None)
        self.assertFalse(changed)
        self.assertEqual(doc["citations"][1]["sefaria_ref"], "Otzaria:שמות - בעל הטורים (קטע א׳)")
        self.assertEqual(doc["citations"][2]["sefaria_ref"], "External:רש״י על שמות")

    def test_extract_clause_span_never_slices_mid_word_and_cue_is_covered_checks_authority(self) -> None:
        import authority_cue_scanner as acs

        # 1. _extract_clause_span must snap the 260-char cap to a whole-word boundary
        raw = "במדרש " + ("שומר ונשמר " * 25) + "המשלח גדול מן הנשלח."
        _s_i, e_i = acs._extract_clause_span(raw, 0, [], [0], cue_ce=5)
        if e_i < len(raw):
            self.assertTrue(
                raw[e_i].isspace() or raw[e_i] in ",.;:?!" or raw[e_i - 1].isspace(),
                f"Expected whole-word boundary at {e_i}, got ...{raw[e_i - 6 : e_i + 6]!r}",
            )

        # 2. _cue_is_covered must not treat an unrelated work as covering a named authority cue
        seg_raw = 'ניטלה בכורה מראובן וניתנה ליוסף דהוא משום שהמהר"ל כתב שמעלת הבכורה'
        cue_cs = seg_raw.index('שהמהר"ל')
        cue_ce = cue_cs + len('שהמהר"ל')
        unrelated_cit = {
            "citation_id": "cit-mem-1",
            "category": "midrash_aggadah",
            "sefaria_ref": "Bereshit Rabbati, Parashat Vayechi 9",
            "source_anchor": {"char_start": 0, "char_end": cue_ce + 10, "exact_text": seg_raw[: cue_ce + 10]},
        }
        self.assertFalse(
            acs._cue_is_covered(
                cue_cs,
                cue_ce,
                "maharal",
                [unrelated_cit],
                seg_raw,
                auth_id="maharal",
                auth_prefixes=["Gevurot Hashem%", "Gur Aryeh%"],
            )
        )
        matching_cit = {
            "citation_id": "cit-maharal-1",
            "category": "maharal",
            "sefaria_ref": "Gevurot Hashem 12:1",
            "source_anchor": {"char_start": cue_ce + 1, "char_end": len(seg_raw), "exact_text": seg_raw[cue_ce + 1 :]},
        }
        self.assertTrue(
            acs._cue_is_covered(
                cue_cs,
                cue_ce,
                "maharal",
                [unrelated_cit, matching_cit],
                seg_raw,
                auth_id="maharal",
                auth_prefixes=["Gevurot Hashem%", "Gur Aryeh%"],
            )
        )

    def test_close_citation_spans_trims_orphan_brackets_on_unavailable_external_anchors(self) -> None:
        from smlib import citation_matcher as cm

        raw = 'נטבע [ועיין במד"ר פ"ט סי\' י\' וביפ"ת שם] ונלקה במים'
        cs = raw.index('וביפ"ת')
        ce = raw.index("]") + 1
        cits = [
            {
                "citation_id": "cit-cue-ext-1",
                "seg_index": 2,
                "sefaria_ref": 'External:וביפ"ת',
                "canonical_excerpt_he": "",
                "source_text_available": False,
                "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": raw[cs:ce]},
            }
        ]
        changed = cm.close_citation_spans(raw, cits, seg_index=2)
        self.assertTrue(changed)
        self.assertEqual(cits[0]["source_anchor"]["exact_text"], 'וביפ"ת שם')

    def test_audit_importable_unresolved_respects_all_non_oral_checked_on_exact_locus(self) -> None:
        import sqlite3
        import tempfile

        import external_source_resolver as esr

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            unres_p = td_p / "unresolved_sources.json"
            unres_p.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0.0",
                        "entries": [
                            {
                                "unresolved_id": "unres-cit-1",
                                "citation_id": "cit-1",
                                "checked_providers": [{"provider": "sefaria", "status": "no_confident_match"}],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            con = sqlite3.connect(":memory:")
            try:
                con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT, category TEXT)")
                con.execute("INSERT INTO segments VALUES ('Shemot Rabbah 1:1', 'טקסט', 'midrash_aggadah')")
                docs = {
                    "shemos-test": {
                        "maamar_id": "shemos-test",
                        "segments": [{"seg_index": 1, "source_raw": "שמות רבה א׳:א׳"}],
                        "citations": [
                            {
                                "citation_id": "cit-1",
                                "seg_index": 1,
                                "display_ref_he": "שמות רבה",
                                "sefaria_ref": "External:שמות רבה",
                                "requested_refs": ["Shemot Rabbah 1:1"],
                                "source_text_available": False,
                                "source_provider": "unavailable",
                                "unresolved_source_id": "unres-cit-1",
                                "source_anchor": {"char_start": 0, "char_end": 8, "exact_text": "שמות רבה"},
                                "verification": {"status": "unconfirmed_marked_circle"},
                            }
                        ],
                    }
                }
                rep = esr.audit_importable_unresolved_works(
                    docs,
                    sqlite_conn=con,
                    run_dir=td_p,
                    unresolved_path=unres_p,
                    out_path=td_p / "audit.json",
                )
                self.assertEqual(rep["buckets"]["already_in_sqlite_needs_recheck"], [])
                self.assertEqual([w["work_title_he"] for w in rep["buckets"]["checked_no_exact_match"]], ["שמות רבה"])
            finally:
                con.close()


if __name__ == "__main__":
    unittest.main()
