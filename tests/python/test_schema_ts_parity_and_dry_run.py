"""Cross-language JSON Schema <-> TypeScript parity, zero-side-effect `--dry-run`, and learning KeyCodec tests."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

import cross_year_evolution as cye
import enrich_corpus_post_import as ecpi
import enrich_phase2_apparatus as ep2
import expand_parallel_corpus as epc
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    backfill_hard_negative_canaries,
    check_channel_precision_red_flags,
    make_parallel_pair_key,
    make_quote_witness_key,
    make_selfref_pair_key,
    make_vague_cue_target_key,
)
from smlib.citation_scorer import CitationCorpusContext
from smlib.io import open_sqlite

REPO_ROOT = Path(__file__).resolve().parents[2]
MAAMAR_SCHEMA_PATH = REPO_ROOT / "schema" / "maamar.schema.json"
CORPUS_TS_PATH = REPO_ROOT / "web" / "src" / "types" / "corpus.ts"


def _extract_ts_interface_fields(ts_text: str, interface_name: str) -> set[str]:
    m = re.search(rf"export\s+interface\s+{re.escape(interface_name)}\s*\{{", ts_text, re.MULTILINE)
    if not m:
        raise AssertionError(f"Interface {interface_name!r} not found in {CORPUS_TS_PATH}")
    start = m.end()
    depth = 1
    pos = start
    while pos < len(ts_text) and depth > 0:
        ch = ts_text[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        pos += 1
    body = ts_text[start : pos - 1]
    return set(re.findall(r"^\s*(?:readonly\s+)?([A-Za-z_][A-Za-z0-9_]*)\??:", body, re.MULTILINE))


class TestSchemaTypeScriptParity(unittest.TestCase):
    def test_maamar_schema_defs_present_in_corpus_ts(self) -> None:
        schema = json.loads(MAAMAR_SCHEMA_PATH.read_text(encoding="utf-8"))
        defs = schema.get("$defs") or {}
        ts_text = CORPUS_TS_PATH.read_text(encoding="utf-8")

        mapping: tuple[tuple[str, str], ...] = (
            ("CitationChainNode", "CitationChainNode"),
            ("CollectiveWitnessSummary", "CollectiveMotifWitness"),
            ("CorrespondenceCard", "CorrespondenceItem"),
            ("ExpoundingSource", "ExpoundingSource"),
            ("QuotedInWitness", "QuotedInWitness"),
            ("TypoNote", "TypoCorrectionSpan"),
        )
        for schema_def, ts_iface in mapping:
            if schema_def not in defs:
                continue
            schema_props = set((defs[schema_def].get("properties") or {}).keys())
            ts_fields = _extract_ts_interface_fields(ts_text, ts_iface)
            missing_in_ts = sorted(schema_props - ts_fields)
            self.assertEqual(
                missing_in_ts,
                [],
                f"schema/maamar.schema.json $defs.{schema_def} fields missing from TS {ts_iface}: {missing_in_ts}",
            )


class TestZeroSideEffectDryRun(unittest.TestCase):
    def test_citation_scorer_dry_run_never_writes_idf_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "mini.sqlite"
            idf_p = tdir / "idf_cache.json"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT, he_consonants TEXT, category TEXT)"
                )
                con.execute("INSERT INTO segments VALUES ('Genesis 1:1', 'בראשית ברא', 'בראשית ברא', 'tanach')")
                con.commit()
            CitationCorpusContext.from_sqlite(db_p, idf_cache_path=idf_p, dry_run=True)
            self.assertFalse(idf_p.exists(), "CitationCorpusContext.from_sqlite(dry_run=True) leaked IDF cache write!")

    def test_expand_parallel_corpus_dry_run_creates_no_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            old_pw = epc.PW_DIR
            old_idx = epc.PW_IDX_DIR
            try:
                epc.PW_DIR = tdir / "pw"
                epc.PW_IDX_DIR = tdir / "pw_idx"
                epc._fetch_work_spec_list([("test_slug", ["Test Work"], None, 2)], dry_run=True)
                self.assertFalse(epc.PW_DIR.exists())
                self.assertFalse(epc.PW_IDX_DIR.exists())
            finally:
                epc.PW_DIR = old_pw
                epc.PW_IDX_DIR = old_idx

    def test_phase2_and_cross_year_dry_run_write_zero_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            run_dir = tdir / "run_dry"
            db_p = tdir / "mini.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, category TEXT)"
                )
                con.commit()
            with open_sqlite(db_p, readonly=True) as con:
                ep2.prepare_phase2_blind_batches(
                    {}, run_dir=run_dir, sqlite_cur=con.cursor(), idf_weights={}, dry_run=True
                )
            cye.prepare_cross_year_blind_batches({}, run_dir=run_dir, dry_run=True)
            ecpi.enrich_all_existing_works(dry_run=True, shards_dir=tdir / "empty_shards", data_dir=tdir / "data")
            self.assertFalse(run_dir.exists(), "dry_run=True created run_dir files!")


class TestAdaptiveLearningCodecsAndAlerts(unittest.TestCase):
    def test_key_codecs_backfill_and_precision_red_flags(self) -> None:
        self.assertEqual(make_parallel_pair_key("vayigash-5671-01", "Sefat Emet 1"), "vayigash-5671-01|Sefat Emet 1")
        self.assertEqual(make_vague_cue_target_key("בִּסְפָרִים", "Zohar 1:1a"), "בספרים|Zohar 1:1a")
        self.assertEqual(
            make_selfref_pair_key("miketz-5672-01", 3, "Shem MiShmuel 1"), "miketz-5672-01:3|Shem MiShmuel 1"
        )
        qkey, qstems = make_quote_witness_key("בְּרֵאשִׁית בָּרָא אֱלֹהִים", "Genesis 1:1")
        self.assertTrue(qkey.endswith("=>Genesis 1:1"))
        self.assertGreaterEqual(len(qstems), 2)

        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "learning.json")
            store.record_observation(
                "core_citation",
                "rejected_citation_pairs",
                "בראשית ברא=>WrongRef 1:1",
                outcome="reject",
                source_id="chanukah-5671-01",
                run_id="r1",
            )
            added = backfill_hard_negative_canaries(store)
            self.assertEqual(added, 1)
            self.assertEqual(len(store.get_hard_negative_canaries()), 1)

            for _ in range(55):
                store.record_channel_metric("typo", "mlm_logodds", outcome="rejected")
            for _ in range(3):
                store.record_channel_metric("typo", "mlm_logodds", outcome="accepted")
            alerts = check_channel_precision_red_flags(store)
            self.assertTrue(any("typo/mlm_logodds" in a for a in alerts))


if __name__ == "__main__":
    unittest.main()
