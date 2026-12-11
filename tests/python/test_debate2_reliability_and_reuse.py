"""Offline regression tests for Debate #2 Wave 1 & Wave 2 fixes (zero production writes)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import detect_typos as dt  # noqa: E402
import parallel_retriever as pr  # noqa: E402
import repair_nikud_and_homographs as rnh  # noqa: E402
from smlib.adaptive_learning import (  # noqa: E402
    DEFAULT_LEARNING_PATH,
    AdaptiveLearningStore,
    make_core_pair_key,
    make_witness_upgrade_key,
    resolve_learning_path,
)
from smlib.blind import GateError  # noqa: E402
from smlib.citation_scorer import CitationCorpusContext  # noqa: E402
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes  # noqa: E402
from smlib.hebrew_norm import expand_divine_name  # noqa: E402
from smlib.hebrew_text import strip_diacritics  # noqa: E402
from smlib.io import (  # noqa: E402
    bump_sqlite_corpus_epoch,
    file_lock,
    get_sqlite_corpus_epoch,
    hashed_slug,
    open_sqlite,
    safe_slug,
)
from smlib.topic_matcher import cluster_topics  # noqa: E402


def _init_minimal_sqlite(db_path: Path, *, rows: list[tuple[str, str, str]] | None = None) -> None:
    with open_sqlite(db_path) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT NOT NULL DEFAULT '',
                book_he TEXT NOT NULL DEFAULT '',
                author_he TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                intellectual_stream TEXT NOT NULL DEFAULT '',
                stream_label_he TEXT NOT NULL DEFAULT '',
                he_text TEXT NOT NULL DEFAULT '',
                he_consonants TEXT NOT NULL DEFAULT '',
                word_count INTEGER NOT NULL DEFAULT 0,
                he_ref TEXT NOT NULL DEFAULT ''
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS shem_mishmuel_corpus (
                unit_ref TEXT PRIMARY KEY,
                he_consonants TEXT NOT NULL DEFAULT ''
            )"""
        )
        for sref, cat, cons in rows or [
            ("Genesis 1:1", "tanach", "בראשית ברא אלהים את השמים ואת הארץ"),
            ("Zohar, Bereshit 1:1", "zohar_kabbalah", "בראשית הורמנותא דמלכא"),
        ]:
            con.execute(
                "INSERT INTO segments (sefaria_ref, category, he_text, he_consonants, word_count, he_ref) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (sref, cat, cons, cons, len(cons.split()), sref),
            )
        con.commit()


class TestSmlibPrimitivesAndEpoch(unittest.TestCase):
    def test_slugs_file_lock_and_sqlite_epoch_roundtrip(self) -> None:
        self.assertEqual(safe_slug("Shem MiShmuel, Vayeshev!"), "shem_mishmuel_vayeshev")
        self.assertEqual(hashed_slug("Genesis 37:1", max_len=20), hashed_slug("Genesis 37:1", max_len=20))
        self.assertTrue(hashed_slug("///", max_len=20, empty_prefix="item").startswith("item_"))

        self.assertEqual(expand_divine_name("אמר ה' למשה"), "אמר יהוה למשה")
        self.assertEqual(expand_divine_name("אמר ה׳ למשה"), "אמר יהוה למשה")
        self.assertEqual(strip_diacritics("בְּנֵי\u05beיִשְׂרָאֵל\u05c6"), "בני\u05beישראל\u05c6")
        self.assertEqual(strip_diacritics("בְּנֵי\u05beיִשְׂרָאֵל\u05c6", strip_nun_hafukha=True), "בני\u05beישראל")

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            lock_target = td_p / "shared.json"
            with file_lock(lock_target, timeout_s=2.0):
                self.assertTrue((td_p / ".shared.json.lock").exists())
            self.assertFalse((td_p / ".shared.json.lock").exists())

            db_p = td_p / "test.sqlite"
            _init_minimal_sqlite(db_p)
            self.assertEqual(get_sqlite_corpus_epoch(db_p), 0)
            with open_sqlite(db_p) as con:
                ep1 = bump_sqlite_corpus_epoch(con)
                con.commit()
            self.assertEqual(ep1, 1)
            self.assertEqual(get_sqlite_corpus_epoch(db_p), 1)
            with open_sqlite(db_p) as con:
                ep2 = bump_sqlite_corpus_epoch(con)
                con.commit()
            self.assertEqual(ep2, 2)
            self.assertEqual(get_sqlite_corpus_epoch(db_p), 2)

    def test_idf_and_vocab_caches_invalidate_on_corpus_epoch_bump(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            db_p = td_p / "corpus.sqlite"
            idf_p = td_p / "sefaria_idf_stats.json"
            _init_minimal_sqlite(db_p)

            ctx1 = CitationCorpusContext.from_sqlite(db_p, idf_cache_path=idf_p)
            self.assertEqual(ctx1.token_df.get("בראשת", 0), 2)
            raw_idf_1 = json.loads(idf_p.read_text(encoding="utf-8"))
            self.assertEqual(raw_idf_1["corpus_epoch"], 0)
            self.assertEqual(raw_idf_1["zohar_max_chapters"].get("Bereshit"), 1)

            # Corrupt IDF entry artificially, then bump epoch without changing row count: cache MUST rebuild
            raw_idf_1["token_df"]["בראשת"] = 9999
            idf_p.write_text(json.dumps(raw_idf_1, ensure_ascii=False), encoding="utf-8")
            ctx_cached = CitationCorpusContext.from_sqlite(db_p, idf_cache_path=idf_p)
            self.assertEqual(ctx_cached.token_df.get("בראשת"), 9999)

            with open_sqlite(db_p) as con:
                bump_sqlite_corpus_epoch(con)
                con.commit()
            ctx2 = CitationCorpusContext.from_sqlite(db_p, idf_cache_path=idf_p)
            self.assertEqual(ctx2.token_df.get("בראשת"), 2)
            raw_idf_2 = json.loads(idf_p.read_text(encoding="utf-8"))
            self.assertEqual(raw_idf_2["corpus_epoch"], 1)

            run_dir = td_p / "run"
            run_dir.mkdir()
            _sm1, cl1, _bg1 = dt._build_or_load_vocab_stats(run_dir, [], sqlite_path=db_p)
            self.assertEqual(cl1.get("בראשית"), 2)
            vocab_p = run_dir / "typo_vocab_stats.json"
            vdoc = json.loads(vocab_p.read_text(encoding="utf-8"))
            vdoc["classical_counts"]["בראשית"] = 777
            vocab_p.write_text(json.dumps(vdoc, ensure_ascii=False), encoding="utf-8")
            _sm_hit, cl_hit, _ = dt._build_or_load_vocab_stats(run_dir, [], sqlite_path=db_p)
            self.assertEqual(cl_hit.get("בראשית"), 777)

            with open_sqlite(db_p) as con:
                bump_sqlite_corpus_epoch(con)
                con.commit()
            _sm2, cl2, _ = dt._build_or_load_vocab_stats(run_dir, [], sqlite_path=db_p)
            self.assertEqual(cl2.get("בראשית"), 2)


class TestAdaptiveLearningAndTopicReuse(unittest.TestCase):
    def test_learning_key_harmonization_path_isolation_and_replay_guard(self) -> None:
        self.assertEqual(make_core_pair_key("בראשית ברא", "  Genesis 1:1 "), "בראשית ברא=>Genesis 1:1")
        self.assertEqual(make_witness_upgrade_key("  נר חנוכה ", "Shabbat 21b"), "נר חנוכה=>Shabbat 21b")

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            self.assertIsNone(resolve_learning_path(td_p / "run", use_learning=False))
            self.assertIsNone(resolve_learning_path(td_p / "outside_run", repo_root=ROOT))
            self.assertEqual(
                resolve_learning_path(ROOT / "local_db" / "runs" / "demo", repo_root=ROOT), DEFAULT_LEARNING_PATH
            )
            custom_lp = td_p / "learn.json"
            self.assertEqual(resolve_learning_path(td_p / "run", learning_path=custom_lp), custom_lp)

            store = AdaptiveLearningStore.load(custom_lp)
            outcomes = [
                {
                    "maamar_id": "m1",
                    "sefaria_ref": "Genesis 99:1",
                    "anchor_text": "בראשית ברא",
                    "verdict": "rejected",
                }
            ]
            res1 = store.record_core_citation_feedback("run_x", outcomes)
            self.assertEqual(res1["rejects"], 1)
            res2 = store.record_core_citation_feedback("run_x", outcomes)
            self.assertEqual(res2, {"skipped_already_applied": 1})
            res3 = store.record_core_citation_feedback("run_x", outcomes, force_replay=True)
            self.assertEqual(res3["rejects"], 1)

    def test_cluster_topics_preserves_existing_ids_alongside_new_and_prebuckets_relations(self) -> None:
        topics_in = [
            {
                "topic_id": "top-0001",
                "facet_id": "avodas_hashem_and_nefesh",
                "term_he": "אחדות השבטים ואהבת ישראל",
                "glossary_definition_he": "אחדות ישראל והתקשרות השבטים יחד",
                "related_topic_ids": [],
                "occurrences": [
                    {
                        "maamar_id": "m1",
                        "seg_indices": [1],
                        "centrality": "primary_axis",
                        "angle_summary_he": "a",
                        "audit_id": "",
                    }
                ],
            },
            {
                "topic_id": "top-0005",
                "facet_id": "shabbos_and_zmanim",
                "term_he": "אור שבת וחנוכה במנורה",
                "glossary_definition_he": "קשר נר שבת לנר חנוכה בבית המקדש",
                "related_topic_ids": [],
                "occurrences": [
                    {
                        "maamar_id": "m1",
                        "seg_indices": [2],
                        "centrality": "primary_axis",
                        "angle_summary_he": "b",
                        "audit_id": "",
                    },
                    {
                        "maamar_id": "m2",
                        "seg_indices": [1],
                        "centrality": "primary_axis",
                        "angle_summary_he": "c",
                        "audit_id": "",
                    },
                ],
            },
            {
                "topic_id": "",
                "facet_id": "shabbos_and_zmanim",
                "term_he": "קדושת נר חנוכה ושבת קודש",
                "glossary_definition_he": "הארת נר חנוכה עם קדושת שבת",
                "related_topic_ids": [],
                "occurrences": [
                    {
                        "maamar_id": "m2",
                        "seg_indices": [3],
                        "centrality": "primary_axis",
                        "angle_summary_he": "d",
                        "audit_id": "",
                    }
                ],
            },
        ]
        clustered = cluster_topics(topics_in, preserve_ids=True)
        by_term = {c["term_he"]: c for c in clustered}
        self.assertEqual(by_term["אחדות השבטים ואהבת ישראל"]["topic_id"], "top-0001")
        self.assertEqual(by_term["אור שבת וחנוכה במנורה"]["topic_id"], "top-0005")
        new_cl = by_term["קדושת נר חנוכה ושבת קודש"]
        self.assertTrue(new_cl["topic_id"].startswith("top-"))
        self.assertNotIn(new_cl["topic_id"], {"top-0001", "top-0005"})
        self.assertIn("top-0005", new_cl["related_topic_ids"])


class TestAtomicCommitNikudAndParallelIsolation(unittest.TestCase):
    def test_rebuild_and_commit_corpus_indexes_full_range_and_rollback_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root_p = Path(td)
            data_dir = root_p / "data"
            local_db = root_p / "local_db"
            data_dir.mkdir()
            local_db.mkdir()
            db_p = local_db / "sefaria.sqlite"
            _init_minimal_sqlite(db_p)

            shard_path = data_dir / "maamarim" / "bereishis" / "m1.json"
            shard_doc: dict[str, Any] = {
                "maamar_id": "m1",
                "section_id": "bereishis",
                "volume_id": "bereishis",
                "sequence_in_year": 1,
                "year": {"hebrew": 'תרע"א', "numeric": 5671},
                "title": {"header_he": "מאמר ראשון"},
                "segments": [{"seg_index": 1, "source_raw": "בראשית ברא אלהים"}],
                "citations": [
                    {
                        "citation_id": "cit-1",
                        "seg_index": 1,
                        "sefaria_ref": "Genesis 1:1",
                        "sefaria_url": "https://www.sefaria.org/Genesis.1.1",
                        "display_ref_he": "בראשית א׳:א׳",
                        "category": "tanach",
                        "usage_role": "opening_source",
                        "canonical_excerpt_he": "בראשית ברא אלהים את השמים ואת הארץ",
                        "source_text_available": True,
                        "verification": {"status": "verified", "method": "blind_agent", "audit_id": "aud-1"},
                    }
                ],
                "parallels": [],
            }
            audits_doc = {"schema_version": "1.0.0", "audits": [{"audit_id": "aud-1", "section_id": "bereishis"}]}
            toc_doc = {
                "schema_version": "1.0.0",
                "volumes": [
                    {
                        "volume_id": "bereishis",
                        "sections": [
                            {
                                "section_id": "bereishis",
                                "years": [{"year_numeric": 5671, "maamarim": [{"maamar_id": "m1", "stats": {}}]}],
                            }
                        ],
                    }
                ],
            }

            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(root_p / "pipeline_issues.jsonl")}),
                self.assertRaises(GateError),
            ):
                rebuild_and_commit_corpus_indexes(
                    data_dir=data_dir,
                    shard_docs={"m1": shard_doc},
                    changed_shard_writes=[(shard_path, shard_doc)],
                    audits_doc=audits_doc,
                    pre_checks=[lambda: ["synthetic precheck error"]],
                    prebuilt_toc_doc=toc_doc,
                    sqlite_path=db_p,
                    log_path=root_p / "pipeline_issues.jsonl",
                )
            self.assertFalse(shard_path.exists())
            self.assertFalse((data_dir / "manifest.json").exists())
            self.assertTrue((root_p / "pipeline_issues.jsonl").exists())

            def _fake_graph(
                sdocs: dict[str, dict[str, Any]], db_path: Path, out_path: Path | None = None
            ) -> dict[str, Any]:
                return {"schema_version": "1.0.0", "stats": {"maamarim_indexed": len(sdocs), "db": db_path.name}}

            res = rebuild_and_commit_corpus_indexes(
                data_dir=data_dir,
                shard_docs={"m1": shard_doc},
                changed_shard_writes=[(shard_path, shard_doc)],
                audits_doc=audits_doc,
                prebuilt_toc_doc=toc_doc,
                topics_doc={"schema_version": "1.0.0", "facets": [], "topics": []},
                themes_doc={"schema_version": "1.0.0", "themes": []},
                build_graph_fn=_fake_graph,
                manifest_overrides={"dataset_stage": "pilot_sections"},
                sqlite_path=db_p,
                local_db_indexed_segments=2,
                log_path=root_p / "pipeline_issues.jsonl",
            )
            self.assertTrue(shard_path.exists())
            self.assertTrue((data_dir / "toc.json").exists())
            self.assertTrue((data_dir / "indexes" / "sources.json").exists())
            self.assertTrue((data_dir / "indexes" / "topics.json").exists())
            self.assertTrue((data_dir / "indexes" / "graph.json").exists())
            self.assertTrue((data_dir / "manifest.json").exists())
            self.assertTrue((local_db / "corpus_quote_memory.json").exists())
            self.assertEqual(res["graph_doc"]["stats"]["maamarim_indexed"], 1)

    def test_nikud_forbid_window_and_cache_sha_invalidation(self) -> None:
        raw_words = ["חיות", "השדה", "והאריה"]
        all_opts = [["חַיּוֹת", "חִיּוּת"], ["הַשָּׂדֶה"], ["וְהָאַרְיֵה"]]
        choices = ["חַיּוֹת", "הַשָּׂדֶה", "וְהָאַרְיֵה"]
        tags = ["dicta", "dicta", "dicta"]
        rules = [
            {
                "rule_id": "test_chiyus",
                "stem": "חיות",
                "target_pointed": "חִיּוּת",
                "forbid_window": {
                    "radius": 2,
                    "tokens": ["השדה", "ורמש", "ואריה"],
                    "animal_tokens": ["השדה"],
                    "if_animal_chosen_contains": "\u05b7",
                    "animal_tag": "colloc_chayos_animal",
                },
            }
        ]
        rnh.apply_collocation_guardrails(raw_words, all_opts, choices, tags, rules=rules, learned_bigrams=[])
        self.assertEqual(choices[0], "חַיּוֹת")
        self.assertEqual(tags[0], "colloc_chayos_animal")

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            shards_dir = td_p / "shards"
            cache_dir = td_p / "nakdan"
            shards_dir.mkdir()
            cache_dir.mkdir()
            shard_p = shards_dir / "m1.json"
            shard_p.write_text(
                json.dumps(
                    {"maamar_id": "m1", "segments": [{"seg_index": 1, "source_raw": "טקסט חדש"}]}, ensure_ascii=False
                ),
                encoding="utf-8",
            )
            (cache_dir / "m1.json").write_text(
                json.dumps(
                    {"schema_version": 3, "segments": {"1": {"seg_raw_sha256": "stale_hash", "raw_words": ["ישן"]}}},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.object(rnh, "SHARDS_DIR", shards_dir),
                mock.patch.object(rnh, "CACHE_DIR", cache_dir),
                mock.patch.object(rnh, "pick_working_endpoint", return_value="https://nakdan.invalid/api"),
                mock.patch.object(rnh, "build_segment_hint") as m_hint,
            ):
                m_hint.side_effect = RuntimeError("triggered_fetch_for_stale_sha")
                with self.assertRaisesRegex(RuntimeError, "triggered_fetch_for_stale_sha"):
                    rnh.cmd_fetch_dicta(refresh_morph=False)

    def test_parallel_retriever_stage_isolation_and_intra_sm_self_loop_guard(self) -> None:
        recorded: list[tuple[str, str, str]] = []

        def _add(stbl: str, ref: str, chan: str, _sc: float, **_kw: Any) -> None:
            recorded.append((stbl, ref, chan))

        prof = {
            "maamar_id": "bereishis-5671-01",
            "own_ch_ref": "Shem MiShmuel, Bereshit 1:1",
            "section_id": "bereishis",
        }
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sm.sqlite"
            _init_minimal_sqlite(db_p)
            with open_sqlite(db_p, readonly=True) as con:
                with mock.patch.object(pr.tsr, "resolve_self_refs_for_unit", return_value=[]):
                    pr._score_intra_sm_channel(
                        con,
                        _add,
                        prof,
                        {"year": {"numeric": 5671}},
                        "בראשית",
                        "",
                        [
                            (0.95, "shem_mishmuel_corpus", "Shem MiShmuel, Bereshit 1:1", "self", "שם משמואל"),
                            (0.88, "shem_mishmuel_corpus", "Shem MiShmuel, Noach 1:1", "self", "שם משמואל"),
                        ],
                        has_sm_table=True,
                        centroids_active=False,
                        cfg=pr.DEFAULT_RETRIEVAL_CONFIG,
                    )
        refs = [r[1] for r in recorded]
        self.assertNotIn("Shem MiShmuel, Bereshit 1:1", refs)
        self.assertIn("Shem MiShmuel, Noach 1:1", refs)


if __name__ == "__main__":
    unittest.main()
