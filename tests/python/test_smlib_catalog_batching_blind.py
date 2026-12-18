#!/usr/bin/env python3
"""Unit tests for `smlib.catalog`, `smlib.batching`, `smlib.blind`, and `smlib.corpus_commit`."""

from __future__ import annotations

import json
import os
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

from smlib import batching, blind, catalog, corpus_commit


class TestSmlibCatalog(unittest.TestCase):
    def test_node_catalog_and_virtual_slices_integrity(self) -> None:
        self.assertEqual(len(catalog.NODE_CATALOG), 68)
        self.assertEqual(len(catalog.SECTION_META_BY_ID), 68)

        for sef_key, (sec_id, vol_id, stype, order, title_he, aliases) in catalog.NODE_CATALOG.items():
            self.assertIn(vol_id, catalog.VOLUME_META, f"Unknown volume_id {vol_id} on {sef_key}")
            self.assertIn(stype, {"parsha", "chag", "shabbos_meyuchad"})
            self.assertGreaterEqual(order, 0)
            self.assertTrue(title_he.strip())
            self.assertIsInstance(aliases, list)
            self.assertEqual(catalog.section_title_he(sec_id), title_he)

        # Verify canonical slugs that previously drifted in maamar_splitter.py
        self.assertEqual(catalog.NODE_CATALOG["Vaetchanan"][0], "vaeschanan")
        self.assertEqual(catalog.NODE_CATALOG["Hoshana Rabba"][0], "hoshana-rabbah")
        self.assertEqual(catalog.NODE_CATALOG["Passover"][0], "pesach")

        for v_slug, v_cfg in catalog.VIRTUAL_SLICES.items():
            self.assertTrue(v_cfg["host_nodes"], f"Empty host_nodes on {v_slug}")
            for host in v_cfg["host_nodes"]:
                self.assertIn(host, catalog.NODE_CATALOG, f"Unknown host node {host} in {v_slug}")

    def test_canonical_books_streams_years_and_enums(self) -> None:
        # Previously diverging books across assemble_corpus / enrich_and_repack / assemble_and_merge
        for required_book in (
            "Moed Katan",
            "Ruth Rabbah",
            "Midrash Mishlei",
            "Avnei Nezer",
            "Eglei Tal",
            "Chiddushei Aggadot",
            "Chidushei Agadot",
        ):
            self.assertIn(required_book, catalog.CANONICAL_BOOK_ORDER)

        for prefix, (corp_id, title_he, order) in catalog.CANONICAL_BOOK_ORDER.items():
            self.assertIn(corp_id, catalog.CORPUS_META, f"Unknown corpus_id {corp_id} for {prefix}")
            self.assertGreaterEqual(order, 1)
            self.assertTrue(title_he.strip())

        # Prefix ordering disambiguates Maharsha / Be'er HaGolah on Shulchan Arukh / Zohar Chadash
        self.assertEqual(catalog.classify_stream("Chidushei Aggadot on Shabbat 21b")[0], "parshanut_aggadah")
        self.assertEqual(catalog.classify_stream("Chidushei Agadot, Shabbat 21b")[0], "maharal")
        self.assertEqual(catalog.classify_stream("Be'er HaGolah on Shulchan Arukh 1")[0], "lomdus_halacha")
        self.assertEqual(catalog.classify_stream("Be'er HaGolah 1:1")[0], "maharal")
        self.assertEqual(catalog.classify_stream("Zohar Chadash 12a")[2], "זוהר חדש")
        self.assertEqual(catalog.classify_stream("Zohar 2:85a")[2], "זוהר הקדוש")

        # Chronograms & canonical years
        self.assertEqual(catalog.YEAR_MAP['עת"ר'], 5670)
        self.assertEqual(catalog.YEAR_MAP['תשרע"ו'], 5676)
        self.assertEqual(catalog.YEAR_MAP['עטר"ת'], 5679)
        self.assertEqual(catalog.YEAR_MAP['תר"ף'], 5680)
        for yr_num in range(5670, 5687):
            self.assertIn(yr_num, catalog.CANONICAL_YEAR_HE)
            self.assertIn(yr_num, catalog.HISTORICAL_NOTES_HE)

        # Full 7-value relation enum & 10-value role enum
        self.assertEqual(len(catalog.VALID_ROLES), 10)
        self.assertEqual(len(catalog.VALID_RELS), 7)
        self.assertIn("halachic_bridge", catalog.VALID_RELS)
        self.assertIn("self_cross_reference", catalog.VALID_RELS)
        for rel in catalog.VALID_RELS:
            self.assertIn(rel, catalog.ROLE_HE_MAP)

        # Sort keys & era helper
        self.assertLess(catalog.compute_sort_key("Shabbat 21a:5"), catalog.compute_sort_key("Shabbat 21b:1"))
        self.assertLess(catalog.compute_sort_key("Moed Katan 3a:1"), catalog.compute_sort_key("Moed Katan 12b:2"))
        self.assertEqual(catalog.era_for_year(5672)[0], "pre_wwi_sochatchov")
        self.assertEqual(catalog.era_for_year(5676)[0], "wwi_refugee_lodz")
        self.assertEqual(catalog.era_for_year(5683)[0], "post_wwi_poland_otwock")


class TestSmlibBatching(unittest.TestCase):
    def test_pack_batches_byte_caps_and_tail_merge(self) -> None:
        self.assertEqual(batching.pack_batches([]), [])

        # Construct Hebrew items of ~4.55 KB UTF-8 each:
        # 10 items: greedy target_bytes=40_000 puts 8 items (~36.4 KB) in batch 1 and 2 items (~9.1 KB) in batch 2.
        # Combined 10 items is ~45.5 KB > max_bytes=44_800, so tail-rebalance splits 5 + 5 (~22.8 KB each),
        # avoiding a tiny tail batch while staying strictly < 46,080 bytes!
        heb_blob = "וישב יעקב בארץ מגורי אביו בארץ כנען " * 72  # ~4,536 UTF-8 bytes
        items = [{"id": f"m-{i:02d}", "txt": heb_blob} for i in range(10)]
        batches = batching.pack_batches(items, target_bytes=40_000, max_bytes=44_800, hard_cap_bytes=46_080)

        self.assertEqual([it["id"] for b in batches for it in b], [it["id"] for it in items])
        self.assertEqual(len(batches), 2)
        self.assertEqual([len(b) for b in batches], [5, 5])
        for b in batches:
            raw_bytes = len(batching.DEFAULT_SERIALIZER(b).encode("utf-8"))
            self.assertLessEqual(raw_bytes, 44_800)
            self.assertLess(raw_bytes, 46_080)

        # Direct tail-merge into preceding batch when combined size <= max_bytes:
        # 9 items (~41.0 KB total > target_bytes=38_000, <= max_bytes=44_800):
        # greedy produces [8 items, 1 item] -> tail-merged into a single 9-item batch!
        nine_items = items[:9]
        merged_batches = batching.pack_batches(nine_items, target_bytes=38_000, max_bytes=44_800, hard_cap_bytes=46_080)
        self.assertEqual(len(merged_batches), 1)
        self.assertEqual(len(merged_batches[0]), 9)
        self.assertLess(len(batching.DEFAULT_SERIALIZER(merged_batches[0]).encode("utf-8")), 46_080)

    def test_pack_batches_rejects_oversized_single_item_and_bad_bounds(self) -> None:
        huge_item = {"id": "huge", "txt": "א" * 24_000}  # > 48,000 UTF-8 bytes
        with self.assertRaisesRegex(ValueError, "hard_cap_bytes"):
            batching.pack_batches([huge_item], target_bytes=40_000, max_bytes=44_800, hard_cap_bytes=46_080)

        with self.assertRaises(ValueError):
            batching.pack_batches([{"id": "1"}], target_bytes=40_000, max_bytes=46_080, hard_cap_bytes=46_080)

    def test_derive_run_seed_determinism_across_processes(self) -> None:
        s1 = batching.derive_run_seed("miketz-5671", "parallel_blind")
        s2 = batching.derive_run_seed("miketz-5671", "parallel_blind")
        s3 = batching.derive_run_seed("miketz-5671", "vague_blind")
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)

        env = dict(os.environ, PYTHONHASHSEED="987654321")
        out = subprocess.check_output(
            [
                sys.executable,
                "-c",
                f"import sys; sys.path.insert(0, {str(SCRIPTS_DIR)!r}); "
                "from smlib.batching import derive_run_seed; "
                "print(derive_run_seed('miketz-5671', 'parallel_blind'))",
            ],
            env=env,
            text=True,
        ).strip()
        self.assertEqual(int(out), s1)


class TestSmlibBlindAndCommit(unittest.TestCase):
    def test_gate_and_enforce_canary_gate_with_python_optimize_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "issues.jsonl"

            # Passing gates do not write issues
            blind.gate(True, "test_stage", "ok_check", "Should pass", log_path=log_file)
            rate = blind.enforce_canary_gate(50, 1, min_decoys=1, max_rate=0.03, stage="test_blind", log_path=log_file)
            self.assertAlmostEqual(rate, 0.02)
            self.assertEqual(
                blind.enforce_canary_gate(10, 0, min_decoys=1, max_rate=0.0, stage="vague_blind", log_path=log_file),
                0.0,
            )
            self.assertEqual(
                blind.enforce_canary_gate(0, 0, min_decoys=0, max_rate=0.03, stage="empty_blind", log_path=log_file),
                0.0,
            )
            self.assertFalse(log_file.exists())

            # Failing canary gate (>= 3%) raises GateError and appends JSONL record
            with self.assertRaises(blind.GateError) as ctx:
                blind.enforce_canary_gate(100, 3, min_decoys=1, max_rate=0.03, stage="cit_blind", log_path=log_file)
            self.assertEqual(ctx.exception.stage, "cit_blind")
            self.assertEqual(ctx.exception.code, "canary_false_accept_rate_exceeded")

            lines = [json.loads(ln) for ln in log_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["stage"], "cit_blind")
            self.assertEqual(lines[0]["false_accepts"], 3)

            # Verify `python -O` does NOT strip `gate()` or `enforce_canary_gate()`
            opt_log = Path(tmp) / "opt_issues.jsonl"
            code = (
                f"import sys; sys.path.insert(0, {str(SCRIPTS_DIR)!r}); "
                "from smlib.blind import GateError, enforce_canary_gate, gate; "
                f"log_p = {str(opt_log)!r}; "
                "caught = 0\n"
                "try:\n"
                "    gate(False, 'opt_stage', 'opt_fail', 'must fail under -O', log_path=log_p)\n"
                "except GateError:\n"
                "    caught += 1\n"
                "try:\n"
                "    enforce_canary_gate(20, 2, min_decoys=1, max_rate=0.03, stage='opt_canary', log_path=log_p)\n"
                "except GateError:\n"
                "    caught += 1\n"
                "assert False, 'confirm -O is active'\n"
                "print(caught)"
            )
            res = subprocess.check_output([sys.executable, "-O", "-c", code], text=True).strip()
            self.assertEqual(res, "2")
            opt_lines = [json.loads(ln) for ln in opt_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(opt_lines), 2)

    def test_load_verdicts_deterministic_non_retry_before_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vdir = Path(tmp)
            # Note: alphabetically "retry_01.json" < "verdicts_01.json" < "verdicts_02.json",
            # so naive sorted(glob) would load retry_01 FIRST and let verdicts_01 clobber it!
            (vdir / "verdicts_02.json").write_text(
                json.dumps({"verdicts": [{"blind_id": "b-03", "verdict": "accepted"}]}),
                encoding="utf-8",
            )
            (vdir / "verdicts_01.json").write_text(
                json.dumps(
                    [
                        {"blind_id": "b-01", "verdict": "rejected", "notes": "stale"},
                        {"blind_id": "b-02", "verdict": "accepted"},
                    ]
                ),
                encoding="utf-8",
            )
            (vdir / "retry_01.json").write_text(
                json.dumps([{"blind_id": "b-01", "verdict": "accepted", "notes": "retried"}]),
                encoding="utf-8",
            )

            rows = blind.load_verdicts_deterministic(vdir)
            self.assertEqual([r["blind_id"] for r in rows], ["b-02", "b-03", "b-01"])
            vmap = blind.load_verdicts_map(vdir)
            self.assertEqual(vmap["b-01"]["verdict"], "accepted")
            self.assertEqual(vmap["b-01"]["notes"], "retried")

    def test_inject_canary_decoys_pluggable_sampler(self) -> None:
        empty_res, empty_seed = blind.inject_canary_decoys(
            [], lambda rng, n: [{"id": f"dec-{i}"} for i in range(n)], run_id="r1", stage="s1"
        )
        self.assertEqual(empty_res, [])
        self.assertEqual(empty_seed, batching.derive_run_seed("r1", "s1"))

        real = [{"id": f"real-{i}", "is_canary": False} for i in range(20)]

        def _sampler(rng: object, count: int) -> list[dict[str, object]]:
            return [{"id": f"canary-{i}", "is_canary": True} for i in range(count)]

        mixed_a, seed_a = blind.inject_canary_decoys(
            real, _sampler, run_id="vayigash-1", stage="cit_blind", ratio=0.10, min_decoys=4
        )
        mixed_b, seed_b = blind.inject_canary_decoys(
            real, _sampler, run_id="vayigash-1", stage="cit_blind", ratio=0.10, min_decoys=4
        )
        self.assertEqual(seed_a, seed_b)
        self.assertEqual(mixed_a, mixed_b)
        self.assertEqual(len(mixed_a), 24)
        self.assertEqual(sum(1 for x in mixed_a if x["is_canary"]), 4)

    def test_commit_corpus_files_aborts_with_zero_writes_on_failed_pre_check_and_orders_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            log_file = tdir / "issues.jsonl"
            shard_p = tdir / "data" / "maamarim" / "vayeshev" / "vayeshev-5671-01.json"
            toc_p = tdir / "data" / "toc.json"
            manifest_p = tdir / "data" / "manifest.json"

            # Seed an existing file to verify failed pre-check leaves it untouched
            toc_p.parent.mkdir(parents=True, exist_ok=True)
            toc_p.write_text('{"old": true}', encoding="utf-8")

            # 1. Pre-check returning error list -> zero writes, existing file untouched
            with self.assertRaises(blind.GateError):
                corpus_commit.commit_corpus_files(
                    shard_writes={shard_p: {"maamar_id": "vayeshev-5671-01"}},
                    index_writes={toc_p: {"old": False}},
                    manifest_write=(manifest_p, {"schema_version": "1.0.0"}),
                    pre_checks=[lambda: ["missing audit id aud-01"]],
                    log_path=log_file,
                )
            self.assertFalse(shard_p.exists())
            self.assertFalse(manifest_p.exists())
            self.assertEqual(json.loads(toc_p.read_text(encoding="utf-8")), {"old": True})

            # 2. Pre-check raising GateError -> zero writes
            def _raise_gate() -> None:
                blind.gate(False, "merge", "canary_fail", "Canary failed", log_path=log_file)

            with self.assertRaises(blind.GateError):
                corpus_commit.commit_corpus_files(
                    shard_writes={shard_p: {"maamar_id": "vayeshev-5671-01"}},
                    index_writes={toc_p: {"old": False}},
                    manifest_write=(manifest_p, {"schema_version": "1.0.0"}),
                    pre_checks=[_raise_gate],
                    log_path=log_file,
                )
            self.assertFalse(shard_p.exists())
            self.assertFalse(manifest_p.exists())

            # 3. Non-serializable payload in manifest -> caught BEFORE shard_p or toc_p is written!
            with self.assertRaises(blind.GateError):
                corpus_commit.commit_corpus_files(
                    shard_writes={shard_p: {"maamar_id": "vayeshev-5671-01"}},
                    index_writes={toc_p: {"old": False}},
                    manifest_write=(manifest_p, {"bad_set": {1, 2, 3}}),
                    log_path=log_file,
                )
            self.assertFalse(shard_p.exists())
            self.assertEqual(json.loads(toc_p.read_text(encoding="utf-8")), {"old": True})

            # 4. Successful commit writes strictly in order: shards -> indexes -> manifest last
            write_order: list[Path] = []
            real_atomic = corpus_commit.atomic_write_json

            def _spy_atomic(path: Path, obj: object, **kwargs: Any) -> Path:
                write_order.append(Path(path))
                return real_atomic(path, obj, **kwargs)

            with mock.patch.object(corpus_commit, "atomic_write_json", side_effect=_spy_atomic):
                summary = corpus_commit.commit_corpus_files(
                    shard_writes=[(shard_p, {"maamar_id": "vayeshev-5671-01"})],
                    index_writes=[(toc_p, {"old": False, "volumes": []})],
                    manifest_write=(manifest_p, {"schema_version": "1.0.0"}),
                    pre_checks=[list],
                    log_path=log_file,
                )

            self.assertEqual(write_order, [shard_p, toc_p, manifest_p])
            self.assertEqual(summary["manifest_written"], manifest_p)
            self.assertTrue(shard_p.exists() and toc_p.exists() and manifest_p.exists())
            self.assertEqual(json.loads(toc_p.read_text(encoding="utf-8"))["old"], False)

    def test_rebuild_and_commit_corpus_indexes_validates_audits_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            data_dir = tdir / "data"
            log_file = tdir / "issues.jsonl"
            shard_p = data_dir / "maamarim" / "vayeshev" / "vayeshev-5671-01.json"
            toc_p = data_dir / "toc.json"
            manifest_p = data_dir / "manifest.json"
            (data_dir / "indexes").mkdir(parents=True, exist_ok=True)
            (data_dir / "audits").mkdir(parents=True, exist_ok=True)
            shard_p.parent.mkdir(parents=True, exist_ok=True)

            toc_p.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0.0",
                        "volumes": [
                            {
                                "volume_id": "bereishis",
                                "sections": [
                                    {
                                        "section_id": "vayeshev",
                                        "years": [
                                            {
                                                "year_num": 5671,
                                                "maamarim": [
                                                    {"maamar_id": "vayeshev-5671-01", "stats": {"citation_count": 0}}
                                                ],
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            manifest_p.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0.0",
                        "entrypoints": {},
                        "provenance": {},
                        "verification_summary": {"total_citations": 99},
                    }
                ),
                encoding="utf-8",
            )
            shard_doc = {
                "maamar_id": "vayeshev-5671-01",
                "section_id": "vayeshev",
                "year": {"hebrew": 'תרע"א', "numeric": 5671},
                "title": {"header_he": "כותרת"},
                "citations": [
                    {
                        "citation_id": "cit-1",
                        "seg_index": 1,
                        "sefaria_ref": "Berakhot 2a:1",
                        "sefaria_url": "https://www.sefaria.org/Berakhot.2a.1",
                        "display_ref_he": "ברכות ב׳ א׳",
                        "canonical_excerpt_he": "מאימתי",
                        "usage_role": "proof",
                        "category": "bavli",
                        "source_text_available": True,
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "audit_id": "aud-missing",
                        },
                    }
                ],
                "parallels": [],
            }
            shard_docs = {"vayeshev-5671-01": shard_doc}

            # Missing audit_id must abort BEFORE writing shard_p or toc_p
            with self.assertRaises(blind.GateError):
                corpus_commit.rebuild_and_commit_corpus_indexes(
                    data_dir=data_dir,
                    shard_docs=shard_docs,
                    changed_shard_writes=[(shard_p, shard_doc)],
                    audits_doc={"schema_version": "1.0.0", "audits": []},
                    sqlite_path=data_dir.parent / "missing.sqlite",
                    log_path=log_file,
                    sources_builder=lambda docs: {"schema_version": "1.0.0", "corpora": []},
                    unresolved_builder=lambda docs, **kw: {"schema_version": "1.0.0", "entries": []},
                    manifest_licenses_builder=lambda docs: {},
                )
            self.assertFalse(shard_p.exists())
            self.assertEqual(
                json.loads(toc_p.read_text(encoding="utf-8"))["volumes"][0]["sections"][0]["years"][0]["maamarim"][0][
                    "stats"
                ]["citation_count"],
                0,
            )

            # With matching audit present, all files commit in order and counts sync
            summary = corpus_commit.rebuild_and_commit_corpus_indexes(
                data_dir=data_dir,
                shard_docs=shard_docs,
                changed_shard_writes=[(shard_p, shard_doc)],
                audits_doc={"schema_version": "1.0.0", "audits": [{"audit_id": "aud-missing"}]},
                sqlite_path=data_dir.parent / "missing.sqlite",
                local_db_indexed_segments=1234,
                log_path=log_file,
                sources_builder=lambda docs: {"schema_version": "1.0.0", "corpora": []},
                unresolved_builder=lambda docs, **kw: {"schema_version": "1.0.0", "entries": []},
                manifest_licenses_builder=lambda docs: {"sefaria": 1},
            )
            self.assertEqual(summary["counts"], {"deterministic": 1, "blind_agent": 0, "unconfirmed_marked": 0})
            self.assertTrue(shard_p.exists())
            toc_after = json.loads(toc_p.read_text(encoding="utf-8"))
            self.assertEqual(
                toc_after["volumes"][0]["sections"][0]["years"][0]["maamarim"][0]["stats"]["citation_count"], 1
            )
            man_after = json.loads(manifest_p.read_text(encoding="utf-8"))
            self.assertEqual(man_after["verification_summary"]["local_db_indexed_segments"], 1234)
            self.assertNotIn("total_citations", man_after["verification_summary"])

    def test_build_compact_packets_match_catalog(self) -> None:
        pipeline_scripts = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
        if str(pipeline_scripts) not in sys.path:
            sys.path.insert(0, str(pipeline_scripts))
        import build_compact_packets as bcp

        matched = bcp.match_catalog("Sefat Emet, Genesis, Miketz 1")
        assert matched is not None
        sefer_he, author_he, stream, stream_he = matched
        self.assertEqual(sefer_he, "שפת אמת")
        self.assertEqual(stream, "kotzk_gur_peshischa")
        self.assertTrue(author_he and stream_he)
        self.assertIsNone(bcp.match_catalog("Unknown Book 1"))

    def test_build_lean_author_item_stays_under_hard_cap_for_long_discourse(self) -> None:
        pipeline_scripts = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
        if str(pipeline_scripts) not in sys.path:
            sys.path.insert(0, str(pipeline_scripts))
        import build_compact_packets as bcp

        long_seg_raw = " ".join(["ויהי מקץ שנתים ימים ופרעה חולם והנה עומד על היאור"] * 35)
        segs = [{"seg_index": 1, "is_year_header": True, "source_raw": 'שנת תרע"ח.'}]
        for idx in range(2, 20):
            txt = long_seg_raw if idx in (5, 8, 12, 16) else " ".join(["בענין יוסף הצדיק במצרים"] * 12)
            segs.append(
                {
                    "seg_index": idx,
                    "is_year_header": False,
                    "source_raw": txt,
                    "_split_hints": [100, 200] if idx in (5, 8, 12, 16) else [],
                    "_toks_compact": " ".join(f"{w_i}:{w}" for w_i, w in enumerate(txt.split()))
                    if idx in (5, 8, 12, 16)
                    else "",
                }
            )
        pkt = {
            "maamar_id": "miketz-5678-01",
            "section_title_he": "פרשת מקץ",
            "year": {"hebrew": 'תרע"ח'},
            "occasion": {"label_he": "שבת מקץ"},
            "segments": segs,
            "candidate_citations": [
                {
                    "seg_index": (i % 18) + 2,
                    "display_ref_he": f"בראשית מ״א:{i + 1}",
                    "sefaria_ref": f"Genesis 41:{i + 1}",
                    "source_anchor": {"exact_text": "ויהי מקץ שנתים ימים ופרעה חולם והנה עומד על היאור " * 3},
                    "unconfirmed_external": False,
                }
                for i in range(69)
            ],
            "candidate_parallels": [
                {
                    "cand_id": f"cand-{i:02d}",
                    "sefaria_ref": f"Sefat Emet, Genesis, Miketz {i + 1}",
                    "seg_index": 2,
                    "sefer_he": "שפת אמת",
                    "intellectual_stream": "kotzk_gur_peshischa",
                    "display_ref_he": f"שפת אמת מקץ {i + 1}",
                    "target_excerpt_he": "ענין מקץ שנתים ימים שיש קץ לחושך ומתגלה אור חדש " * 10,
                }
                for i in range(6)
            ],
        }
        lean = bcp._build_lean_author_item(pkt)
        self.assertLessEqual(bcp._compact_json_bytes(lean), 44_000)
        packed = batching.pack_batches(
            [lean],
            target_bytes=38_000,
            max_bytes=44_000,
            hard_cap_bytes=46_080,
            min_tail_items=2,
        )
        self.assertEqual(len(packed), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
