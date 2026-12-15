#!/usr/bin/env python3
"""Regression tests for resolvers, cache integrity, embeddings metadata/UNION ALL retrieval,
parallel retriever channels/config, Hebrew clustering, batching, and required `--run-dir` CLIs."""

from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import authority_cue_scanner as acs
import external_source_resolver as esr
import fetch_tanach_and_refs as ftr
import fetch_vague_sefaria_candidates as fvsc
import hebrew_ref_data as hrd
import hebrew_ref_resolver as hrr
import nikud_aligner as na
import parallel_retriever as pr
import semantic_embeddings as se
from smlib import batching as smbatch
from smlib import net as smnet


class TestExternalAndSefariaCacheIntegrity(unittest.TestCase):
    def test_external_http_status_contracts_and_wikisource_negative_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wiki_dir = Path(tmp) / "wikisource"
            with mock.patch.object(esr, "WIKI_DIR", wiki_dir):
                # 1. Transient failure (status=0) -> never negative-cached
                with mock.patch.object(esr, "http_get_json_or_text", return_value=(0, None)):
                    self.assertIsNone(esr._fetch_wikisource_page("אבני נזר בראשית"))
                self.assertEqual(list(wiki_dir.glob("*.json")), [])

                # 2. HTTP 200 with MediaWiki error -> not cached
                with mock.patch.object(esr, "http_get_json_or_text", return_value=(200, {"error": {"code": "bad"}})):
                    self.assertIsNone(esr._fetch_wikisource_page("אבני נזר שמות"))
                self.assertEqual(list(wiki_dir.glob("*.json")), [])

                # 3. HTTP 200 where extract is empty and fallback revisions omitted -> not cached
                r_no_ext = {"query": {"pages": {"42": {"pageid": 42, "title": "מאמר", "extract": ""}}}}
                r_omitted = {"query": {"pages": {"42": {"pageid": 42, "title": "מאמר"}}}}
                with mock.patch.object(
                    esr,
                    "http_get_json_or_text",
                    side_effect=[(200, r_no_ext), (200, r_omitted)],
                ):
                    self.assertIsNone(esr._fetch_wikisource_page("מאמר"))
                self.assertEqual(list(wiki_dir.glob("*.json")), [])

                # 4. Definitive missing page -> cached empty marker
                r_missing = {"query": {"pages": {"-1": {"title": "דף חסר", "missing": ""}}}}
                with mock.patch.object(esr, "http_get_json_or_text", return_value=(200, r_missing)):
                    self.assertIsNone(esr._fetch_wikisource_page("דף חסר"))
                cached_files = list(wiki_dir.glob("*.json"))
                self.assertEqual(len(cached_files), 1)
                self.assertEqual(json.loads(cached_files[0].read_text(encoding="utf-8")).get("text"), "")

    def test_jewishbooks_batch_and_no_synthetic_audit_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jb_dir = Path(tmp) / "jewishbooks"
            with mock.patch.object(esr, "JEWISHBOOKS_DIR", jb_dir):
                # Omitted revisions on existing page -> nothing cached
                omitted = {"query": {"pages": {"7": {"pageid": 7, "title": "אבני נזר/א"}}}}
                with mock.patch.object(esr, "http_get_json_or_text", return_value=(200, omitted)):
                    self.assertEqual(esr._fetch_jewishbooks_pages_batch(["אבני נזר/א"]), [])
                self.assertEqual(list(jb_dir.glob("*.json")), [])

                # Subpages continuation failure -> partial listing never cached
                p1 = {"query": {"allpages": [{"title": "אבני נזר/א"}]}, "continue": {"apcontinue": "tok"}}
                with mock.patch.object(esr, "http_get_json_or_text", side_effect=[(200, p1), (0, None)]):
                    res = esr._fetch_jewishbooks_subpages("אבני נזר")
                    self.assertEqual(res, ["אבני נזר/א"])
                self.assertEqual(list(jb_dir.glob("subpages_*.json")), [])

        self.assertNotIn(
            "citation_completeness_96", (SCRIPTS_DIR / "external_source_resolver.py").read_text(encoding="utf-8")
        )

    def test_fetch_single_tanach_book_rejects_partial_and_logs_issue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tan_dir = Path(tmp) / "tanach"
            tan_dir.mkdir(parents=True)
            issues_log = Path(tmp) / "pipeline_issues.jsonl"

            def fake_get(url: str, retries: int = 3, timeout: int = 30):
                if "Ruth.1?" in url:
                    return 200, {"lengths": [4], "heIndexTitle": "רות", "he": ["פסוק א"]}
                if "Ruth.1-4?" in url or "Ruth.3?" in url:
                    return 500, None
                return 200, {"he": ["פסוק א", "פסוק ב"]}

            with (
                mock.patch.object(ftr, "TANACH_DIR", tan_dir),
                mock.patch("smlib.logging_utils.DEFAULT_ISSUES_PATH", issues_log),
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(issues_log)}),
                mock.patch.object(ftr, "http_get_json", side_effect=fake_get),
            ):
                with self.assertRaises(RuntimeError):
                    ftr.fetch_single_tanach_book("Ruth")
                self.assertFalse(ftr.tanach_cache_path("Ruth").exists())
                self.assertTrue(issues_log.exists())
                self.assertIn("incomplete_tanach_book", issues_log.read_text(encoding="utf-8"))

                # Pre-populate incomplete cache on disk -> forces full re-fetch
                ftr.tanach_cache_path("Ruth").write_text(
                    json.dumps({"book": "Ruth", "n_chapters": 4, "chapters": {"1": ["א"], "2": ["ב"]}}),
                    encoding="utf-8",
                )

                def ok_get(url: str, retries: int = 3, timeout: int = 30):
                    if "Ruth.1?" in url:
                        return 200, {"lengths": [4], "heIndexTitle": "רות", "he": ["פסוק א"]}
                    if "Ruth.1-4?" in url:
                        return 200, {"he": [["א"], ["ב"], ["ג"], ["ד"]]}
                    return 200, {"he": ["פסוק"]}

                with mock.patch.object(ftr, "http_get_json", side_effect=ok_get):
                    book, v_cnt, status = ftr.fetch_single_tanach_book("Ruth")
                    self.assertEqual((book, v_cnt, status), ("Ruth", 4, "fetched"))
                    saved = json.loads(ftr.tanach_cache_path("Ruth").read_text(encoding="utf-8"))
                    self.assertEqual(sorted(saved["chapters"].keys()), ["1", "2", "3", "4"])

    def test_vague_fetch_text_cached_status_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            txt_dir = Path(tmp) / "texts"
            with mock.patch.object(fvsc, "TXT_DIR", txt_dir):
                # 1. Transient 503 -> None and no cache file written
                res_503 = smnet.HttpResult(status=503, data=None, transient=True, error="503", url="u")
                with mock.patch.object(fvsc.smnet, "http_get_json", return_value=res_503):
                    self.assertIsNone(fvsc.fetch_text_cached("Zohar 999:99"))
                self.assertEqual(list(txt_dir.glob("*.json")), [])

                # 2. HTTP 404 -> negative cached marker and skipped on subsequent call
                res_404 = smnet.HttpResult(status=404, data=None, transient=False, error="404", url="u")
                with mock.patch.object(fvsc.smnet, "http_get_json", return_value=res_404) as m_get:
                    self.assertIsNone(fvsc.fetch_text_cached("Nonexistent Book 1:1"))
                    self.assertIsNone(fvsc.fetch_text_cached("Nonexistent Book 1:1"))
                    self.assertEqual(m_get.call_count, 1)
                c404 = json.loads(
                    (txt_dir / f"{fvsc.safe_name('Nonexistent Book 1:1')}.json").read_text(encoding="utf-8")
                )
                self.assertEqual((c404["ok"], c404["status"], c404["error"]), (False, 404, "not_found"))

                # 3. HTTP 200 + {"error": ...} -> negative cached marker
                res_200_err = smnet.HttpResult(
                    status=200,
                    data={"error": "Could not find"},
                    transient=False,
                    error="",
                    url="u",
                )
                with mock.patch.object(fvsc.smnet, "http_get_json", return_value=res_200_err):
                    self.assertIsNone(fvsc.fetch_text_cached("Broken Ref 2:2"))
                c200 = json.loads((txt_dir / f"{fvsc.safe_name('Broken Ref 2:2')}.json").read_text(encoding="utf-8"))
                self.assertEqual((c200["ok"], c200["status"]), (False, 200))


class TestHebrewRefResolverRegressions(unittest.TestCase):
    def test_reexports_and_cache_error_and_sorted_globs_and_envelope(self) -> None:
        self.assertIs(hrr.CANONICAL_PREFIX_HE, hrd.CANONICAL_PREFIX_HE)
        self.assertIs(hrr.TANACH_BOOKS_HE, hrd.TANACH_BOOKS_HE)
        self.assertIs(hrr.EXTERNAL_HE_BOOK_META, hrd.EXTERNAL_HE_BOOK_META)

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            raw_dir = troot / "sefaria_raw"
            (raw_dir / "corpus").mkdir(parents=True)
            (raw_dir / "vague_sources" / "indexes").mkdir(parents=True)
            (raw_dir / "vague_sources" / "texts").mkdir(parents=True)
            (raw_dir / "cocitations").mkdir(parents=True)
            bad_db = troot / "broken.sqlite"
            bad_db.write_text("NOT A SQLITE DATABASE", encoding="utf-8")
            issues_log = troot / "issues.jsonl"

            # Envelope unwrap + sorted deterministic glob precedence (`a_first.json` beats `z_second.json`)
            (raw_dir / "corpus" / "a_first.json").write_text(
                json.dumps(
                    {
                        "schema_version": "2.0.0",
                        "data": {
                            "ref": "Test Ref 1:1",
                            "heRef": "ראשון א:א",
                            "indexTitle": "UniquePrefixTest",
                            "heTitle": "ספר מבחן",
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (raw_dir / "corpus" / "z_second.json").write_text(
                json.dumps({"ref": "Test Ref 1:1", "heRef": "שני א:א"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (raw_dir / "corpus" / "bad_utf8.json").write_bytes(b"\xff\xfe{not json")

            exact_copy: dict[str, str] = {}
            pref_copy: dict[str, str] = {}
            stats_copy: dict = {}
            with (
                mock.patch.object(hrr, "_CACHE_LOADED", False),
                mock.patch.object(hrr, "_EXACT_HE_REFS", exact_copy),
                mock.patch.object(hrr, "_PREFIX_HE_MAP", pref_copy),
                mock.patch.object(hrr, "_SORTED_PREFIX_HE_KEYS", ()),
                mock.patch.object(hrr, "CACHE_LOAD_STATS", stats_copy),
                mock.patch.object(hrr, "RAW_DIR", raw_dir),
                mock.patch.object(hrr, "DB_PATH", bad_db),
                mock.patch.object(hrr, "ISSUES_LOG_PATH", issues_log),
            ):
                # 1. If unexpected error happens mid-load, `_CACHE_LOADED` stays False so retry runs cleanly
                with mock.patch.object(hrr, "_load_sqlite_he_refs", side_effect=RuntimeError("boom")):
                    with self.assertRaises(RuntimeError):
                        hrr._load_local_cache(force=True)
                    self.assertFalse(hrr._CACHE_LOADED)

                # 2. Clean load succeeds, logs sqlite query error + skipped json, respects deterministic glob order
                hrr._load_local_cache(force=True)
                self.assertTrue(hrr._CACHE_LOADED)
                self.assertEqual(exact_copy["Test Ref 1:1"], "ראשון א:א")
                self.assertIn("UniquePrefixTest", hrr._SORTED_PREFIX_HE_KEYS)
                self.assertEqual(stats_copy["skipped"], 1)
                self.assertTrue(issues_log.exists())
                log_txt = issues_log.read_text(encoding="utf-8")
                self.assertIn("sqlite_", log_txt)
                self.assertIn("cache_files_skipped", log_txt)


class TestSemanticEmbeddingsRegressions(unittest.TestCase):
    def test_meta_validation_sync_and_union_all_fallback_with_warning(self) -> None:
        import numpy as np

        dim = 4
        cfg = se.EmbeddingSearchConfig(
            embed_dim=dim, block_size=16, min_keep_raw=0.0, min_keep_debiased=0.0, debias_alpha=0.0
        )
        q_vec = np.asarray([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32)
        v_chunk = np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float16).tobytes()
        v_base = np.asarray([0.8, 0.2, 0.0, 0.0], dtype=np.float16).tobytes()

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "emb.sqlite"
            con = sqlite3.connect(str(db_path))
            try:
                se.ensure_embeddings_table(con)

                # Insert chunked row into passage_embeddings_chunks + base table, AND unchunked row into base table only
                con.execute(
                    "INSERT INTO passage_embeddings VALUES (?, ?, ?, ?, ?)",
                    ("segments", "Rashi 1:1", "parshanut_aggadah", "rashi", v_chunk),
                )
                con.execute(
                    "INSERT INTO passage_embeddings_chunks VALUES (?, ?, ?, ?, ?, ?)",
                    ("segments", "Rashi 1:1", 0, "parshanut_aggadah", "rashi", v_chunk),
                )
                con.execute(
                    "INSERT INTO passage_embeddings VALUES (?, ?, ?, ?, ?)",
                    ("external_segments", "Otzaria:Unchunked 1", "classic_chassidus", "ext", v_base),
                )
                con.commit()

                # 1. Legacy DB missing `embedding_meta` can be synced deterministically via cmd_sync_meta
                con.execute("DROP TABLE embedding_meta")
                con.commit()
            finally:
                con.close()

            with mock.patch.object(se, "DB_PATH", db_path):
                self.assertEqual(se.cmd_sync_meta(config=cfg), 0)

            con = sqlite3.connect(str(db_path))
            try:
                meta_rows = dict(con.execute("SELECT key, value FROM embedding_meta").fetchall())
                self.assertEqual(meta_rows["embed_dim"], str(dim))

                # 2. Dimension/model mismatch raises RuntimeError
                bad_cfg = se.EmbeddingSearchConfig(embed_dim=8)
                with self.assertRaises(RuntimeError):
                    se._validate_embedding_meta(con, config=bad_cfg)

                # 3. search_dense_batch returns BOTH chunked segment and unchunked external fallback + logs warning
                with (
                    mock.patch.object(se, "_import_ml", return_value=(np, None, None)),
                    self.assertLogs(se.log.name, level="WARNING") as cm,
                ):
                    hits = se.search_dense_batch(con, q_vec, top_k=10, debias_alpha=0.0, config=cfg)
                self.assertEqual(len(hits), 1)
                hit_keys = {(stbl, rkey) for _, stbl, rkey, _, _ in hits[0]}
                self.assertEqual(hit_keys, {("segments", "Rashi 1:1"), ("external_segments", "Otzaria:Unchunked 1")})
                self.assertTrue(any("unchunked fallback" in msg for msg in cm.output))
            finally:
                con.close()


class TestParallelRetrieverRegressions(unittest.TestCase):
    def test_retrieval_config_frozen_and_channel_helpers(self) -> None:
        self.assertIsInstance(pr.DEFAULT_RETRIEVAL_CONFIG, pr.RetrievalConfig)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            pr.DEFAULT_RETRIEVAL_CONFIG.target_k = 99  # ty: ignore[invalid-assignment]

        con = sqlite3.connect(":memory:")
        try:
            con.executescript(
                """
                CREATE TABLE cocitations (anchor_ref TEXT, target_ref TEXT);
                CREATE TABLE segments (
                    sefaria_ref TEXT, sefaria_url TEXT, book_he TEXT, author_he TEXT,
                    category TEXT, intellectual_stream TEXT, he_text TEXT, he_ref TEXT, word_count INTEGER
                );
                CREATE TABLE external_segments (
                    ext_ref TEXT, provider TEXT, source_url TEXT, work_he TEXT, author_he TEXT,
                    category TEXT, intellectual_stream TEXT, he_text TEXT, he_ref TEXT, word_count INTEGER
                );
                CREATE TABLE shem_mishmuel_corpus (
                    unit_ref TEXT, section_id TEXT, section_title_he TEXT, sefaria_url TEXT,
                    year_num INTEGER, chapter INTEGER, he_text TEXT, he_ref TEXT
                );
                """
            )
            con.executemany(
                "INSERT INTO cocitations VALUES (?, ?)",
                [("Genesis 1:1", "Ramban on Genesis 1:1"), ("Genesis 1:2", "Ramban on Genesis 1:1")],
            )
            con.execute(
                "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "Ramban on Genesis 1:1",
                    "https://www.sefaria.org/Ramban_on_Genesis.1.1",
                    'רמב"ן',
                    'רמב"ן',
                    "tanach",
                    "parshanut_aggadah",
                    "בראשית ברא אלהים את השמים וגו והנה ענין הבריאה והגאולה ואחדות הנשמה בעולם הזה",
                    'רמב"ן בראשית א׳:א׳',
                    16,
                ),
            )
            con.execute(
                "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "Or HaChaim on Genesis 1:1",
                    "https://www.sefaria.org/Or_HaChaim_on_Genesis.1.1",
                    "אור החיים",
                    "רבי חיים בן עטר",
                    "tanach",
                    "parshanut_aggadah",
                    "אור החיים בראשית ברא אלהים שלווה שליחות גאולה נשמה מנוחה קדושה הכלל וישראל בפרט ועוד",
                    "אור החיים בראשית א׳:א׳",
                    16,
                ),
            )

            recorded: dict[tuple[str, str], dict] = {}

            def add_score(tbl: str, ref: str, chan: str, pts: float, **kw):
                rec = recorded.setdefault((tbl, ref), {"score": 0.0, "channels": set(), "dense_cos": 0.0})
                rec["score"] += pts
                rec["channels"].add(chan)
                rec.update(kw)

            pr._score_cocitation_channel(
                con,
                add_score,
                {"Genesis 1:1", "Genesis 1:2"},
                set(),
                {"Genesis 1:1": 3, "Genesis 1:2": 4},
                50,
                has_ext_cocite=False,
                has_ext_meta=False,
                cfg=pr.DEFAULT_RETRIEVAL_CONFIG,
            )
            self.assertIn(("segments", "Ramban on Genesis 1:1"), recorded)
            self.assertIn("cocite_iaf", recorded[("segments", "Ramban on Genesis 1:1")]["channels"])

            unit = {
                "maamar_id": "vayeshev-5675-01",
                "section_id": "vayeshev",
                "year": {"hebrew": 'תרע"ה', "numeric": 5675},
                "title": {"header_he": 'לשנת תרע"ה'},
                "provenance": {"source_chapter_ref": "Shem MiShmuel, Vayeshev 2"},
                "mavo": {
                    "core_yesod": {"statement_he": "שלווה שליחות גאולה"},
                    "kushyos": [{"question_he": "מדוע ברא?"}],
                },
                "segments": [
                    {
                        "seg_index": 1,
                        "discourse_role": "kushya",
                        "source_raw": "בראשית שלווה שליחות גאולה נשמה מנוחה קדושה",
                    }
                ],
                "citations": [{"sefaria_ref": "Genesis 1:1", "category": "tanach", "citation_category": "tanach"}],
            }
            prof = {
                "maamar_id": "vayeshev-5675-01",
                "section_id": "vayeshev",
                "own_ch_ref": "Shem MiShmuel, Vayeshev 2",
                "cited_tanach": {"Genesis 1"},
                "cited_dapim": set(),
                "kushya_tokens": pr.he_stem_tokens("אור החיים שלווה שליחות גאולה נשמה מנוחה קדושה הכלל וישראל"),
                "full_tokens": pr.he_stem_tokens("בראשית שלווה שליחות גאולה נשמה מנוחה קדושה הכלל וישראל"),
                "seg_tokens": {1: pr.he_stem_tokens("בראשית שלווה שליחות גאולה נשמה מנוחה קדושה")},
                "seg_queries": {1: "שלווה שליחות גאולה"},
                "q_global": "שלווה שליחות גאולה",
                "top_terms": ["שלווה", "שליחות"],
            }
            pr._score_kushya_parshanut_channel(con, add_score, prof, unit, set(), pr.DEFAULT_RETRIEVAL_CONFIG)
            self.assertIn(("segments", "Or HaChaim on Genesis 1:1"), recorded)

            # Verify canonical `year.numeric` (NOT `hebrew_year_num`) is forwarded to `tsr.resolve_self_refs_for_unit`
            with mock.patch.object(pr.tsr, "resolve_self_refs_for_unit", return_value=[]) as m_selfref:
                pr._score_intra_sm_channel(
                    con,
                    add_score,
                    prof,
                    unit,
                    'כמ"ש בפרשת תולדות',
                    "",
                    [],
                    has_sm_table=True,
                    centroids_active=False,
                    cfg=pr.DEFAULT_RETRIEVAL_CONFIG,
                )
                self.assertEqual(m_selfref.call_args.kwargs["year_num"], 5675)

            lic_resolver = pr.slr.SourceLicenseResolver()
            stem_idf = {"שלוו": 2.0, "שליח": 2.0, "גאול": 2.0, "נשמ": 2.0, "מנוח": 2.0, "קדוש": 2.0}
            enriched, kept, _ = pr._apply_prefilter_and_enrich(
                con,
                unit,
                prof,
                recorded,
                stem_idf,
                {},
                lic_resolver,
                strict_prefilter=False,
                emb_ready=False,
                centroids_active=False,
                embedded_keys=set(),
                cfg=pr.DEFAULT_RETRIEVAL_CONFIG,
            )
            self.assertGreaterEqual(kept, 1)
            selected, _sparse = pr._select_mmr_slate(
                1, "vayeshev-5675-01", unit, prof, enriched, target_k=4, cfg=pr.DEFAULT_RETRIEVAL_CONFIG
            )
            self.assertGreaterEqual(len(selected), 1)
            self.assertNotIn("_tokens", selected[0])
        finally:
            con.close()


class TestClusteringBatchingAndRequiredRunDir(unittest.TestCase):
    def test_cluster_hebrew_maqaf_paseq_sof_pasuq_nun_hafukha_and_leading_orphan(self) -> None:
        # Leading combining mark `\u05b8` dropped; `\u05be`, `\u05c0`, `\u05c3`, `\u05c6` stay standalone bases
        text = "\u05b8א\u05b8\u05beב\u05c0ג\u05c3\u05c6"
        clusters = na.cluster_hebrew(text)
        self.assertEqual(
            clusters,
            [("א", "\u05b8"), ("\u05be", ""), ("ב", ""), ("\u05c0", ""), ("ג", ""), ("\u05c3", ""), ("\u05c6", "")],
        )

    def test_pack_batches_with_item_counter_envelopes(self) -> None:
        envelopes = [
            {"group": f"g{i}", "items": [{"id": f"{i}-a"}, {"id": f"{i}-b"}, {"id": f"{i}-c"}]} for i in range(4)
        ]
        # Each envelope has 1 wrapper dict, 3 logical items -> tail merge counts logical items via item_counter
        batches = smbatch.pack_batches(
            envelopes,
            target_bytes=220,
            max_bytes=260,
            hard_cap_bytes=500,
            min_tail_items=4,
            item_counter=lambda e: len(e["items"]),
        )
        self.assertTrue(all(len(b) >= 1 for b in batches))
        self.assertEqual(sum(len(e["items"]) for b in batches for e in b), 12)
        if len(batches) >= 2:
            self.assertGreaterEqual(sum(len(e["items"]) for e in batches[-1]), 4)

    def test_all_8_run_dir_clis_fail_without_run_dir(self) -> None:
        cmds = [
            ["scripts/merge_extracted_citations.py"],
            ["scripts/merge_vague_citations.py"],
            ["scripts/prepare_citation_batches.py"],
            ["scripts/prepare_citation_blind_batches.py"],
            ["scripts/select_and_prepare_vague_blind.py"],
            ["scripts/verify_and_resolve_extractions.py"],
            ["scripts/authority_cue_scanner.py", "--scan-uncovered"],
            ["scripts/temporal_selfref_resolver.py", "--prepare-candidates"],
        ]
        for args in cmds:
            with self.subTest(cmd=args):
                res = subprocess.run([sys.executable, *args], cwd=str(ROOT), capture_output=True, text=True)
                self.assertNotEqual(res.returncode, 0, msg=f"Expected failure without --run-dir for {args}")

    def test_merge_vague_citations_allows_colocated_distinct_refs_and_rejects_exact_duplicates(self) -> None:
        import merge_vague_citations as mvc
        from smlib.blind import GateError

        colocated = [
            {
                "seg_index": 2,
                "sefaria_ref": "Genesis 41:1",
                "display_ref_he": "בראשית מ״א:א׳",
                "source_anchor": {"char_start": 0, "char_end": 19},
            },
            {
                "seg_index": 2,
                "sefaria_ref": "Bereshit Rabbah 89:1",
                "display_ref_he": "בראשית רבה פ״ט:א׳",
                "source_anchor": {"char_start": 0, "char_end": 19},
            },
        ]
        mvc._validate_no_duplicate_citations("miketz-5676-01", colocated)

        exact_dup = [
            {
                "seg_index": 2,
                "sefaria_ref": "Genesis 41:1",
                "display_ref_he": "בראשית מ״א:א׳",
                "source_anchor": {"char_start": 0, "char_end": 19},
            },
            {
                "seg_index": 2,
                "sefaria_ref": "Genesis 41:1",
                "display_ref_he": "בראשית מ״א:א׳",
                "source_anchor": {"char_start": 0, "char_end": 19},
            },
        ]
        with (
            tempfile.TemporaryDirectory() as td_log,
            mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(Path(td_log) / "issues.jsonl")}),
        ):
            with self.assertRaises(GateError):
                mvc._validate_no_duplicate_citations("miketz-5676-01", exact_dup)

            external_dup = [
                {
                    "seg_index": 3,
                    "sefaria_ref": "",
                    "display_ref_he": "מדרש פליאה",
                    "source_anchor": {"char_start": 5, "char_end": 20},
                },
                {
                    "seg_index": 3,
                    "sefaria_ref": "",
                    "display_ref_he": "מדרש פליאה",
                    "source_anchor": {"char_start": 5, "char_end": 20},
                },
            ]
            with self.assertRaises(GateError):
                mvc._validate_no_duplicate_citations("miketz-5676-01", external_dup)

    def test_external_source_cache_fingerprint_skips_unchanged_reindex(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            troot = Path(td)
            ext_dir = troot / "external_sources"
            wiki_dir = ext_dir / "wikisource_he"
            wiki_dir.mkdir(parents=True, exist_ok=True)
            empty_dir = ext_dir / "empty"
            empty_dir.mkdir(parents=True, exist_ok=True)
            db_path = troot / "sefaria.sqlite"
            con = sqlite3.connect(str(db_path))
            esr.ensure_external_tables(con)
            con.close()

            (wiki_dir / "page_001.json").write_text(
                json.dumps(
                    {
                        "title": "חיבור לדוגמא",
                        "url": "https://he.wikisource.org/1",
                        "text": "אלה הדברים אשר דבר משה אל כל ישראל בעבר הירדן במדבר בערבה",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            unresolved_path = troot / "unresolved_sources.json"
            with (
                mock.patch.object(esr, "DB_PATH", db_path),
                mock.patch.object(esr.ftr, "DB_PATH", db_path),
                mock.patch.object(esr, "UNRESOLVED_PATH", unresolved_path),
                mock.patch.object(esr, "EXT_CACHE_DIR", ext_dir),
                mock.patch.object(esr, "WIKI_DIR", wiki_dir),
                mock.patch.object(esr, "JEWISHBOOKS_DIR", empty_dir),
                mock.patch.object(esr, "DICTA_DIR", empty_dir),
                mock.patch.object(esr, "OTZARIA_DIR", empty_dir),
                mock.patch.object(esr, "BENYEHUDA_DIR", empty_dir),
                mock.patch.object(esr, "OPENSIDDUR_DIR", empty_dir),
                mock.patch.object(esr, "CHABADLIB_DIR", empty_dir),
                mock.patch.object(esr, "DAAT_DIR", empty_dir),
                mock.patch.object(esr, "TASHMA_DIR", empty_dir),
                mock.patch.object(esr.ftr, "CITED_REFS_DIR", empty_dir),
            ):
                esr.index_external_caches_into_sqlite()
                self.assertTrue((ext_dir / ".sqlite_index_fingerprint.json").exists())
                # Second call with mocked _chunk_external_text ensures it never re-chunks on match
                with mock.patch.object(esr, "_chunk_external_text", side_effect=AssertionError("should skip re-index")):
                    self.assertEqual(esr.index_external_caches_into_sqlite(), 0)

    def test_external_source_run_apply_respects_run_dir_scope(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            troot = Path(td)
            run_dir = troot / "run_miketz"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "deterministic_packets.json").write_text(
                json.dumps([{"maamar_id": "miketz-5671-01"}], ensure_ascii=False),
                encoding="utf-8",
            )
            data_dir = troot / "data"
            audits_dir = data_dir / "audits"
            shards_dir = data_dir / "maamarim"
            (shards_dir / "miketz").mkdir(parents=True, exist_ok=True)
            (shards_dir / "vayeshev").mkdir(parents=True, exist_ok=True)
            audits_dir.mkdir(parents=True, exist_ok=True)
            ext_dir = troot / "external_sources"
            ext_dir.mkdir(parents=True, exist_ok=True)

            def _make_shard(mid: str, sec: str) -> dict:
                return {
                    "maamar_id": mid,
                    "section_id": sec,
                    "segments": [{"seg_index": 1, "source_raw": "ציטוט מספר חיצוני לדוגמא"}],
                    "citations": [
                        {
                            "citation_id": f"cit-{mid}-01",
                            "seg_index": 1,
                            "source_anchor": {"char_start": 0, "char_end": 15, "exact_text": "ציטוט מספר חיצו"},
                            "display_ref_he": "ספר חיצוני",
                            "sefaria_ref": "",
                            "category": "chassidus",
                            "source_text_available": False,
                            "source_provider": "unavailable",
                            "canonical_excerpt_he": "",
                            "verification": {"status": "unconfirmed_marked_circle", "audit_id": f"aud-{mid}-01"},
                        }
                    ],
                    "parallels": [],
                }

            shard_docs = {
                "miketz-5671-01": _make_shard("miketz-5671-01", "miketz"),
                "vayeshev-5671-01": _make_shard("vayeshev-5671-01", "vayeshev"),
            }
            resolved_cids: list[str] = []

            class _FakeMatcher:
                def resolve(self, cid, *_args, **_kwargs):
                    resolved_cids.append(cid)
                    return {"resolved": False, "candidate_leads": []}

                def close(self) -> None:
                    pass

            with (
                mock.patch.object(esr, "ROOT", troot),
                mock.patch.object(esr, "DATA_DIR", data_dir),
                mock.patch.object(esr, "SHARDS_DIR", shards_dir),
                mock.patch.object(esr, "AUDITS_DIR", audits_dir),
                mock.patch.object(esr, "EXT_CACHE_DIR", ext_dir),
                mock.patch.object(esr, "FETCH_STATE_PATH", ext_dir / "fetch_state.json"),
                mock.patch.object(esr, "LocalMultiProviderMatcher", return_value=_FakeMatcher()),
                mock.patch.object(esr, "load_audits_doc", return_value={"audits": []}),
                mock.patch.object(
                    esr,
                    "_rebuild_sources_and_manifest",
                    return_value={
                        "unresolved_doc": {"summary": {"total_unresolved_citations": 2, "unique_sources": 1}}
                    },
                ),
                mock.patch.object(esr, "index_external_caches_into_sqlite", return_value=0),
            ):
                esr.run_apply(shard_docs, [], run_dir=run_dir)

            self.assertEqual(resolved_cids, ["cit-miketz-5671-01-01"])

    def test_step4b_prefilter_keeps_matching_segment_and_skips_unrelated(self) -> None:
        m = esr.LocalMultiProviderMatcher.__new__(esr.LocalMultiProviderMatcher)
        m.conn = sqlite3.connect(":memory:")
        m.by_uid = {}
        m.by_skey = {}
        m._work_bucket_cache = {}
        m.dup_ext_refs = set()
        m.container_sef_refs = set()
        m.sef_sub_prefix = {}
        m.sef_prefix_index = {}
        good_txt = "ואמרו חכמים על פתילות ושמנים שאין מדליקין בהם בשבת מדליקין בהם בחנוכה מפני קדושת הנס"
        bad_txt = "דיני שבת ואבלות בעיר אחרת שאין בה מניין"
        m.sef_by_ref = {
            "Sefat Emet, Genesis, For Chanuka 1:1": (
                "https://www.sefaria.org/Sefat_Emet",
                "chassidus_acharonim",
                good_txt,
                "שפת אמת",
                "שפת אמת",
            ),
            "Sefat Emet, Genesis, For Chanuka 1:2": (
                "https://www.sefaria.org/Sefat_Emet2",
                "chassidus_acharonim",
                bad_txt,
                "שפת אמת",
                "שפת אמת",
            ),
        }
        m.sef_cons_by_ref = {
            "Sefat Emet, Genesis, For Chanuka 1:1": good_txt,
            "Sefat Emet, Genesis, For Chanuka 1:2": bad_txt,
        }
        m.sef_by_book = [
            (
                "Sefat Emet",
                "chassidus_acharonim",
                "שפת אמת",
                ["Sefat Emet, Genesis, For Chanuka 1:2", "Sefat Emet, Genesis, For Chanuka 1:1"],
            )
        ]
        m.sef_by_book_name = {
            "שפת אמת": ["Sefat Emet, Genesis, For Chanuka 1:2", "Sefat Emet, Genesis, For Chanuka 1:1"]
        }
        m.ext_by_ref = {}
        m.ext_cons_by_ref = {}
        m.ext_by_work = []
        m.ext_by_work_name = {}
        m.stem_idf = {}

        with (
            mock.patch.object(m, "scoped_fts_search", return_value=[]),
            mock.patch.object(m, "matching_work_buckets", return_value=(["שפת אמת"], [], True)),
            mock.patch.object(esr, "is_work_consistent", return_value=(True, False)),
            mock.patch.object(esr.hrr, "resolve_hebrew_ref", return_value="שפת אמת, חנוכה א׳:א׳"),
            mock.patch.object(esr.hrr, "validate_display_ref_completeness", return_value=None),
        ):
            res = m.resolve(
                "cit-test-01",
                "שפת אמת",
                "פתילות ושמנים מדליקין בהם בחנוכה",
                ["Sefat Emet, Genesis, For Chanuka"],
                "chassidus_acharonim",
            )
        m.conn.close()
        self.assertTrue(res["resolved"])
        self.assertEqual(res["sefaria_ref"], "Sefat Emet, Genesis, For Chanuka 1:1")

    def test_clean_wikitext_strips_headings_edit_footer_and_jb_templates(self) -> None:
        raw = (
            'זהב זה אברהם. {{הג"ה| {{קטן| דברי הרב }} }}\n'
            '{{יישור לשמאל|הד"ו}}\n'
            'מפרשים: יפה תואר | מהרז"ו | מתנות כהונה\n'
            "== פרשה נ ==\n"
            "א. [ עריכה ] שמות רבה"
        )
        cleaned = esr.clean_wikitext(raw)
        self.assertIn("דברי הרב", cleaned)
        self.assertIn('הד"ו', cleaned)
        self.assertIn("פרשה נ", cleaned)
        self.assertNotIn("==", cleaned)
        self.assertNotIn("{{", cleaned)
        self.assertNotIn("[ עריכה ]", cleaned)
        self.assertNotIn('מהרז"ו', cleaned)

        # Also verifies MediaWiki explaintext=1 extracts get chrome-stripped in _fetch_wikisource_page
        with tempfile.TemporaryDirectory() as tmp:
            wiki_dir = Path(tmp) / "wikisource"
            extract_body = (
                "זהב זה אברהם " * 25 + '\nמפרשים: יפה תואר | מהרז"ו | רש"י\n\n== פרשה נ ==\nא. [ עריכה ] שמות רבה'
            )
            api_resp = (
                200,
                {
                    "query": {
                        "pages": {
                            "123": {
                                "pageid": 123,
                                "title": "מדרש לדוגמא",
                                "fullurl": "https://he.wikisource.org/wiki/test",
                                "extract": extract_body,
                            }
                        }
                    }
                },
            )
            with (
                mock.patch.object(esr, "WIKI_DIR", wiki_dir),
                mock.patch.object(esr, "http_get_json_or_text", return_value=api_resp),
            ):
                fetched = esr._fetch_wikisource_page("מדרש לדוגמא")
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertNotIn("==", fetched["text"])
            self.assertNotIn("[ עריכה ]", fetched["text"])
            self.assertNotIn('מהרז"ו', fetched["text"])

    def test_index_external_caches_force_refreshes_small_markup_edits(self) -> None:
        from smlib.io import open_sqlite

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            db_p = troot / "sefaria.sqlite"
            ext_dir = troot / "external_sources"
            wiki_dir = ext_dir / "wikisource_he"
            jb_dir = ext_dir / "jewishbooks"
            wiki_dir.mkdir(parents=True, exist_ok=True)
            jb_dir.mkdir(parents=True, exist_ok=True)

            dirty_txt = "== פרק == זהב זה אברהם ונס חנוכה מאיר לעולם כולו בימים ההם בזמן הזה"
            clean_txt = "פרק זהב זה אברהם ונס חנוכה מאיר לעולם כולו בימים ההם בזמן הזה"
            self.assertLessEqual(abs(len(dirty_txt) - len(clean_txt)), 20)

            wiki_file = wiki_dir / "page_sample.json"
            wiki_file.write_text(
                json.dumps(
                    {
                        "title": "מדרש לדוגמא",
                        "url": "https://he.wikisource.org/wiki/x",
                        "text": dirty_txt,
                        "clean_v": 2,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            empty_dir = troot / "none"
            patches = [
                mock.patch.object(esr, "DB_PATH", db_p),
                mock.patch.object(esr, "EXT_CACHE_DIR", ext_dir),
                mock.patch.object(esr, "WIKI_DIR", wiki_dir),
                mock.patch.object(esr, "JEWISHBOOKS_DIR", jb_dir),
                mock.patch.object(esr, "DICTA_DIR", empty_dir),
                mock.patch.object(esr, "OTZARIA_DIR", empty_dir),
                mock.patch.object(esr, "BENYEHUDA_DIR", empty_dir),
                mock.patch.object(esr, "OPENSIDDUR_DIR", empty_dir),
                mock.patch.object(esr, "CHABADLIB_DIR", empty_dir),
                mock.patch.object(esr, "DAAT_DIR", empty_dir),
                mock.patch.object(esr, "TASHMA_DIR", empty_dir),
                mock.patch.object(esr, "CATALOGS_DIR", empty_dir),
                mock.patch.object(esr.ftr, "CITED_REFS_DIR", empty_dir),
            ]
            with open_sqlite(db_p) as con:
                ftr.ensure_db_schema(con)
            with (
                patches[0],
                patches[1],
                patches[2],
                patches[3],
                patches[4],
                patches[5],
                patches[6],
                patches[7],
                patches[8],
                patches[9],
                patches[10],
                patches[11],
                patches[12],
            ):
                esr.index_external_caches_into_sqlite(force=True)
                wiki_file.write_text(
                    json.dumps(
                        {
                            "title": "מדרש לדוגמא",
                            "url": "https://he.wikisource.org/wiki/x",
                            "text": clean_txt,
                            "clean_v": 2,
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                esr.index_external_caches_into_sqlite(force=True)

            with open_sqlite(db_p, readonly=True) as con:
                row = con.execute(
                    "SELECT he_text FROM external_segments WHERE ext_ref='Wikisource:מדרש לדוגמא#1'"
                ).fetchone()
                fts_row = con.execute(
                    "SELECT he_consonants FROM external_segments_fts WHERE ext_ref='Wikisource:מדרש לדוגמא#1'"
                ).fetchone()
            self.assertIsNotNone(row)
            if row is None or fts_row is None:
                self.fail("Expected external_segments and external_segments_fts rows")
            self.assertEqual(row[0], clean_txt)
            self.assertNotIn("==", row[0])
            self.assertIn("פרק זהב", fts_row[0])

    def test_matcher_blocks_shem_mishmuel_self_match_and_keeps_dense_leads_only(self) -> None:
        m = esr.LocalMultiProviderMatcher.__new__(esr.LocalMultiProviderMatcher)
        m.conn = sqlite3.connect(":memory:")
        m.by_uid = {}
        m.by_skey = {}
        m._work_bucket_cache = {}
        m.dup_ext_refs = set()
        m.container_sef_refs = set()
        m.sef_sub_prefix = {}
        m.sef_prefix_index = {}
        sm_txt = "וידוע מדת זאת כי הוא כנישו דכל נהורין והיינו ענין חנוכה והאורה העליונה"
        m.sef_by_ref = {
            "Shem MiShmuel, Chanukah 17:2": (
                "https://www.sefaria.org/Shem_MiShmuel",
                "shem_mishmuel",
                sm_txt,
                "שם משמואל",
                "שם משמואל",
            ),
            "Gevurot Hashem 19:1": (
                "https://www.sefaria.org/Gevurot_Hashem.19.1",
                "maharal",
                "בענינים העקרים אין לומר שהיה שום דבר מקרה כלל בעולם",
                "גבורות ה'",
                "גבורות ה'",
            ),
        }
        m.sef_cons_by_ref = {k: v[2] for k, v in m.sef_by_ref.items()}
        m.sef_by_book = []
        m.sef_by_book_name = {}
        m.ext_by_ref = {}
        m.ext_cat_by_ref = {}
        m.ext_cons_by_ref = {}
        m.ext_by_work = []
        m.ext_by_work_name = {}
        m.stem_idf = {}

        # 1. Self-match against Shem MiShmuel via FTS must never resolve
        with (
            mock.patch.object(
                m,
                "scoped_fts_search",
                return_value=[
                    (
                        "sefaria",
                        "Shem MiShmuel, Chanukah 17:2",
                        "https://x",
                        "שם משמואל",
                        sm_txt,
                        "שם משמואל",
                        "shem_mishmuel",
                        0.99,
                        6,
                    )
                ],
            ),
            mock.patch.dict("sys.modules", {"semantic_embeddings": None}),
        ):
            res_self = m.resolve(
                "cit-self-01",
                "ספרי קבלה",
                "וידוע מדת זאת כי הוא כנישו דכל נהורין",
                ["External:ספרי קבלה"],
                "acharonim_chassidus",
            )
        self.assertFalse(res_self["resolved"])
        self.assertEqual(res_self["candidate_leads"], [])

        # 2. Step 4(c) dense-only hit populates candidate_leads without auto-promoting resolved=True
        fake_sem = mock.MagicMock()
        fake_sem.search_citation_rescue_dense.return_value = [("segments", "Gevurot Hashem 19:1")]
        fake_sem.has_citation_fast_embeddings.return_value = False
        with (
            mock.patch.object(m, "scoped_fts_search", return_value=[]),
            mock.patch.dict("sys.modules", {"semantic_embeddings": fake_sem}),
        ):
            res_dense = m.resolve(
                "cit-dense-01",
                'מהר"ל',
                "בענינים העקרים אין לומר שהיה שום דבר מקרה",
                ['External:מהר"ל'],
                "maharal",
            )
        m.conn.close()
        self.assertFalse(res_dense["resolved"])
        self.assertEqual(len(res_dense["candidate_leads"]), 1)
        self.assertEqual(res_dense["candidate_leads"][0]["ref"], "Gevurot Hashem 19:1")

    def test_semantic_embeddings_get_cached_model_retains_multiple_models(self) -> None:
        cfg_a = se.config_for_profile("ein-mishpat-ai-1.7b")
        cfg_b = se.config_for_profile("e5-small")
        loaded_names: list[str] = []

        def _fake_load(*, config, local_files_only=True):
            loaded_names.append(config.model_name)
            return f"model::{config.model_name}"

        with (
            mock.patch.dict(se._CACHED_MODELS, {}, clear=True),
            mock.patch.object(se, "_load_model", side_effect=_fake_load),
        ):
            m1 = se._get_cached_model(cfg_a)
            m2 = se._get_cached_model(cfg_b)
            m1_again = se._get_cached_model(cfg_a)
            m2_again = se._get_cached_model(cfg_b)
        self.assertEqual(m1, m1_again)
        self.assertEqual(m2, m2_again)
        self.assertEqual(loaded_names, [cfg_a.model_name, cfg_b.model_name])

    def test_merge_vague_citations_preserves_prior_vague_citations_and_handles_empty_blind(self) -> None:
        import merge_vague_citations as mvc
        from smlib.io import atomic_write_json, open_sqlite

        def _make_vague_shard(mid: str, sec_id: str, segs: list[tuple[int, str]], cits: list[dict[str, Any]]) -> dict:
            return {
                "schema_version": "2.0.0",
                "maamar_id": mid,
                "volume_id": "moadim" if sec_id == "chanukah" else "bereishis",
                "section_id": sec_id,
                "sequence_in_year": 1,
                "year": {
                    "hebrew": 'תרע"ט',
                    "numeric": 5679,
                    "historical_era": "pre_wwi_sochatchov",
                    "era_label_he": "ס",
                },
                "occasion": {"tags": ["chanukah"], "label_he": "חנוכה"},
                "title": {"header_he": f"כותרת {mid}", "dibur_hamatchil_he": "ד״ה"},
                "provenance": {"sefaria_ref": f"Shem MiShmuel, {sec_id} 1", "sefaria_url": "https://www.sefaria.org/x"},
                "mavo": {
                    "summary_he": "סיכום לדוגמה",
                    "opening_anchor": {
                        "sefaria_ref": "Genesis 1:1",
                        "display_ref_he": "בראשית א׳:א׳",
                        "sefaria_url": "https://www.sefaria.org/Genesis.1.1",
                    },
                    "kushyos": [],
                    "core_yesod": {"statement_he": "יסוד", "intellectual_roots": []},
                    "avodah_takeaway_he": "עבודה",
                },
                "segments": [
                    {
                        "seg_index": si,
                        "discourse_role": "yesod",
                        "sefaria_segment_ref": f"Shem MiShmuel, {sec_id} 1:{si}",
                        "source_raw": raw,
                        "source_nikud": raw,
                        "step_he": f"שלב {si}",
                    }
                    for si, raw in segs
                ],
                "citations": cits,
                "parallels": [],
                "theme_memberships": [],
            }

        with tempfile.TemporaryDirectory() as td:
            troot = Path(td)
            data_dir = troot / "data"
            shards_dir = data_dir / "maamarim"
            audits_dir = data_dir / "audits"
            audits_dir.mkdir(parents=True, exist_ok=True)
            db_path = troot / "sefaria.sqlite"
            learning_path = troot / "pipeline_learning.json"

            with open_sqlite(db_path) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, book_he TEXT, author_he TEXT, category TEXT, intellectual_stream TEXT, stream_label_he TEXT, he_text TEXT, he_consonants TEXT, word_count INTEGER, he_ref TEXT DEFAULT '')"
                )
                con.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT NOT NULL)")
                con.execute(
                    "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        "Zohar 1:16a:1",
                        "https://www.sefaria.org/Zohar.1.16a.1",
                        "זוהר",
                        "זוהר",
                        "zohar_kabbalah",
                        "kabbalah_rishonim",
                        "זוהר וקבלה",
                        "דהאי מאן דנפיק מחשוכא לנהורא לא מצי למיחזי נהורא סגיאה בבת אחת",
                        "דהאי מאן דנפיק מחשוכא לנהורא לא מצי למיחזי נהורא סגיאה בבת אחת",
                        13,
                        "זוהר א׳:ט״ז א׳",
                    ),
                )
                con.commit()

            old_cit_a = {
                "citation_id": "cit-vag-chanukah-5679-03-01-001",
                "seg_index": 1,
                "source_anchor": {"char_start": 0, "char_end": 12, "exact_text": "כידוע בספרים"},
                "category": "zohar_kabbalah",
                "citation_mode": "paraphrase",
                "usage_role": "supporting_proof",
                "display_ref_he": "זוהר א׳",
                "sefaria_ref": "Zohar 1:16a:1",
                "sefaria_url": "https://www.sefaria.org/Zohar.1.16a.1",
                "canonical_excerpt_he": "דהאי מאן",
                "attribution_note_he": "מקור קודם",
                "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                "verification": {
                    "status": "verified_paraphrase",
                    "method": "context_free_verifier_agent",
                    "confidence": 0.92,
                    "audit_id": "aud-cit-vag-chanukah-5679-03-01-001",
                },
            }
            old_cit_b = {
                **old_cit_a,
                "citation_id": "cit-vag-miketz-5673-01-01-002",
                "verification": {
                    **old_cit_a["verification"],
                    "audit_id": "aud-cit-vag-miketz-5673-01-01-002",
                },
            }

            raw_seg2 = 'כמשל הזוה"ק במק"א שהיוצא ממקום חושך אי אפשר להאיר עליו אור גדול בפעם אחת'
            shard_a_path = shards_dir / "chanukah" / "chanukah-5679-03.json"
            shard_b_path = shards_dir / "miketz" / "miketz-5673-01.json"
            atomic_write_json(
                shard_a_path,
                _make_vague_shard(
                    "chanukah-5679-03",
                    "chanukah",
                    [(1, "כידוע בספרים ענין האור"), (2, raw_seg2)],
                    [old_cit_a],
                ),
            )
            atomic_write_json(
                shard_b_path,
                _make_vague_shard(
                    "miketz-5673-01",
                    "miketz",
                    [(1, "כידוע בספרים ענין הנס")],
                    [old_cit_b],
                ),
            )

            # Case 1: Filtered run with 1 sefaria_match + 1 canary decoy; target_maamar_ids lists BOTH shards!
            run1 = troot / "run_match"
            (run1 / "vague_authored").mkdir(parents=True)
            (run1 / "vague_blind_verdicts").mkdir(parents=True)
            vid_new = "vag-chanukah-5679-03-02-017"
            atomic_write_json(
                run1 / "vague_refs_inventory.json",
                {
                    "target_maamar_ids": ["chanukah-5679-03", "miketz-5673-01"],
                    "items": [
                        {
                            "vague_id": vid_new,
                            "maamar_id": "chanukah-5679-03",
                            "seg_index": 2,
                            "source_anchor": {"char_start": 0, "char_end": len(raw_seg2), "exact_text": raw_seg2},
                        }
                    ],
                },
            )
            atomic_write_json(
                run1 / "vague_authored" / "vauthored_01.json",
                [
                    {
                        "vague_id": vid_new,
                        "resolution": "sefaria_match",
                        "selected_sefaria_ref": "Zohar 1:16a:1",
                        "attribution_note_he": "משל היוצא ממקום חושך מובא בזוהר הקדוש",
                    }
                ],
            )
            atomic_write_json(
                run1 / "vague_blind_key.json",
                {
                    "blind_items_meta": {
                        "vb-001": {
                            "vague_id": vid_new,
                            "is_canary": False,
                            "maamar_id": "chanukah-5679-03",
                            "seg_index": 2,
                            "shem_mishmuel_ref": "Shem MiShmuel, chanukah 1:2",
                            "candidate_sefaria_ref": "Zohar 1:16a:1",
                            "ngram_overlap": 0.5,
                            "payload_hash": "h1",
                        },
                        "vb-002": {
                            "vague_id": "canary-vag-01",
                            "is_canary": True,
                            "maamar_id": "chanukah-5679-03",
                            "seg_index": 2,
                            "shem_mishmuel_ref": "Shem MiShmuel, chanukah 1:2",
                            "candidate_sefaria_ref": "Genesis 1:1",
                            "ngram_overlap": 0.0,
                            "payload_hash": "h2",
                        },
                    }
                },
            )
            atomic_write_json(
                run1 / "vague_blind_verdicts" / "verdicts_01.json",
                {
                    "verdicts": [
                        {
                            "blind_id": "vb-001",
                            "independent_source_claim_he": "היוצא מחושך אינו יכול לקבל אור גדול בבת אחת",
                            "independent_target_claim_he": "היוצא מחושך לאור אינו יכול לראות אור גדול בבת אחת",
                            "verdict": "accepted",
                        },
                        {
                            "blind_id": "vb-002",
                            "independent_source_claim_he": "היוצא מחושך אינו יכול לקבל אור גדול בבת אחת",
                            "independent_target_claim_he": "הכתוב מספר על בריאת השמים והארץ בראשית",
                            "verdict": "rejected",
                        },
                    ]
                },
            )

            def _fake_commit(**kwargs: Any) -> dict[str, Any]:
                for sp, doc in kwargs["changed_shard_writes"]:
                    atomic_write_json(sp, doc)
                return {"counts": {"deterministic": 0, "blind_agent": 1, "unconfirmed_marked": 0}}

            with (
                mock.patch.object(mvc, "DATA_DIR", data_dir),
                mock.patch.object(mvc, "SHARDS_DIR", shards_dir),
                mock.patch.object(mvc, "AUDITS_DIR", audits_dir),
                mock.patch.object(mvc, "SQLITE_PATH", db_path),
                mock.patch.object(mvc, "DEFAULT_LEARNING_PATH", learning_path),
                mock.patch.object(mvc, "load_audits_doc", return_value={"audits": []}),
                mock.patch.object(mvc, "rebuild_and_commit_corpus_indexes", side_effect=_fake_commit),
                mock.patch.object(mvc.ch, "annotate_shard_citations", return_value=0),
                mock.patch.object(mvc.slr, "SourceLicenseResolver", return_value=mock.MagicMock()),
                mock.patch.object(mvc.slr, "enrich_shard_licenses", return_value=False),
                mock.patch.object(sys, "argv", ["merge_vague_citations.py", "--run-dir", str(run1)]),
            ):
                rc1 = mvc.main()
            self.assertEqual(rc1, 0)

            a_cits = {c["citation_id"] for c in json.loads(shard_a_path.read_text(encoding="utf-8"))["citations"]}
            b_cits = {c["citation_id"] for c in json.loads(shard_b_path.read_text(encoding="utf-8"))["citations"]}
            self.assertEqual(a_cits, {"cit-vag-chanukah-5679-03-01-001", f"cit-{vid_new}"})
            self.assertEqual(b_cits, {"cit-vag-miketz-5673-01-01-002"})

            # Case 2: All authored items unresolved -> 0 blind batches / 0 canaries still succeeds cleanly
            run2 = troot / "run_empty_blind"
            (run2 / "vague_authored").mkdir(parents=True)
            (run2 / "vague_blind_verdicts").mkdir(parents=True)
            atomic_write_json(
                run2 / "vague_refs_inventory.json",
                {
                    "target_maamar_ids": ["chanukah-5679-03", "miketz-5673-01"],
                    "items": [
                        {
                            "vague_id": vid_new,
                            "maamar_id": "chanukah-5679-03",
                            "seg_index": 2,
                            "source_anchor": {"char_start": 0, "char_end": len(raw_seg2), "exact_text": raw_seg2},
                        }
                    ],
                },
            )
            atomic_write_json(
                run2 / "vague_authored" / "vauthored_01.json",
                [{"vague_id": vid_new, "resolution": "unresolved", "attribution_note_he": "לא נמצא מקור"}],
            )
            atomic_write_json(run2 / "vague_blind_key.json", {"blind_items_meta": {}})
            with (
                mock.patch.object(mvc, "DATA_DIR", data_dir),
                mock.patch.object(mvc, "SHARDS_DIR", shards_dir),
                mock.patch.object(mvc, "AUDITS_DIR", audits_dir),
                mock.patch.object(mvc, "SQLITE_PATH", db_path),
                mock.patch.object(mvc, "DEFAULT_LEARNING_PATH", learning_path),
                mock.patch.object(mvc, "load_audits_doc", return_value={"audits": []}),
                mock.patch.object(mvc, "rebuild_and_commit_corpus_indexes", side_effect=_fake_commit),
                mock.patch.object(mvc.ch, "annotate_shard_citations", return_value=0),
                mock.patch.object(mvc.slr, "SourceLicenseResolver", return_value=mock.MagicMock()),
                mock.patch.object(mvc.slr, "enrich_shard_licenses", return_value=False),
                mock.patch.object(sys, "argv", ["merge_vague_citations.py", "--run-dir", str(run2)]),
            ):
                rc2 = mvc.main()
            self.assertEqual(rc2, 0)
            b_cits_after = {c["citation_id"] for c in json.loads(shard_b_path.read_text(encoding="utf-8"))["citations"]}
            self.assertEqual(b_cits_after, {"cit-vag-miketz-5673-01-01-002"})


class TestAuthorityCueScannerCandidateRefs(unittest.TestCase):
    def test_search_candidates_uses_he_ref_hint_and_skips_unresolvable(self) -> None:
        con = sqlite3.connect(":memory:")
        try:
            con.executescript(
                """
                CREATE TABLE segments (
                    sefaria_ref TEXT, category TEXT, he_text TEXT, he_ref TEXT, word_count INTEGER
                );
                CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants);
                """
            )
            rows = [
                (
                    "Unknown Unmapped Book 99:1",
                    "zohar_kabbalah",
                    "האור הגדול הנעלם בחכמה עליונה ובסוד",
                    "",
                    7,
                ),
                (
                    "Sha'ar HaPesukim, Parashat 318:86",
                    "zohar_kabbalah",
                    "האור הגדול הנעלם בחכמה עליונה ובסוד הפסוק",
                    "",
                    8,
                ),
                (
                    "Sha'ar HaPesukim, Parashat Vayetze 64",
                    "zohar_kabbalah",
                    "האור הגדול הנעלם בחכמה עליונה וסוד הפרשה",
                    "שער הפסוקים, פרשת ויצא ס״ד",
                    8,
                ),
                (
                    "Genesis 1:3",
                    "tanach",
                    "ויאמר אלהים יהי אור גדול הנעלם ויהי אור",
                    "בראשית א׳:ג׳",
                    8,
                ),
            ]
            for sref, cat, htxt, href, wc in rows:
                con.execute("INSERT INTO segments VALUES (?, ?, ?, ?, ?)", (sref, cat, htxt, href, wc))
                con.execute("INSERT INTO segments_fts VALUES (?, ?)", (sref, htxt))

            ext_matcher = mock.MagicMock()
            ext_matcher.resolve.return_value = {"resolved": False, "candidate_leads": []}
            with mock.patch("semantic_embeddings.has_embeddings", return_value=False):
                cands = acs._search_candidates_for_clause(
                    con,
                    "האור הגדול הנעלם בחכמה עליונה",
                    prefixes=[],
                    ext_matcher=ext_matcher,
                    memory_shingles={},
                )
            refs = {c["sefaria_ref"]: c["display_ref_he"] for c in cands}
            self.assertNotIn("Unknown Unmapped Book 99:1", refs)
            self.assertIn("Sha'ar HaPesukim, Parashat 318:86", refs)
            self.assertIn("Sha'ar HaPesukim, Parashat Vayetze 64", refs)
            self.assertIn("Genesis 1:3", refs)
            self.assertEqual(refs["Sha'ar HaPesukim, Parashat Vayetze 64"], "שער הפסוקים, פרשת ויצא ס״ד")
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
