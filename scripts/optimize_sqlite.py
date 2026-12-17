#!/usr/bin/env python3
"""Inspect, optimize, compact, and verify query plans for `local_db/sefaria.sqlite`.

Maintains query indexes, drops redundant duplicate indexes, runs bounded `ANALYZE`,
optionally compacts fragmented FTS5 segments, checkpoints WAL, and audits
`EXPLAIN QUERY PLAN` output on canonical hot queries without bumping `corpus_epoch`.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.blind import gate
from smlib.io import (
    bump_sqlite_corpus_epoch,
    drop_redundant_sefaria_indexes,
    ensure_sefaria_indexes,
    open_sqlite,
    optimize_sqlite,
    sql_prefix_range,
    sqlite_health_report,
)

DEFAULT_DB_PATH = ROOT / "local_db" / "sefaria.sqlite"


@dataclass(frozen=True)
class QueryPlanSpec:
    """Specification for an `EXPLAIN QUERY PLAN` regression check."""

    name: str
    required_tables: dict[str, tuple[str, ...]]
    sql: str
    expected_tokens: tuple[str, ...]
    forbidden_tokens: tuple[str, ...] = ()


CANONICAL_PLAN_SPECS: tuple[QueryPlanSpec, ...] = (
    QueryPlanSpec(
        name="segments_ref_nocase",
        required_tables={"segments": ("sefaria_ref",)},
        sql="SELECT sefaria_ref FROM segments WHERE sefaria_ref LIKE 'Rashi on Genesis%'",
        expected_tokens=("idx_segments_ref_nocase",),
    ),
    QueryPlanSpec(
        name="segments_book_wc_covering",
        required_tables={"segments": ("book_he", "sefaria_ref", "word_count")},
        sql="SELECT book_he, sefaria_ref, word_count FROM segments WHERE book_he != ''",
        expected_tokens=("idx_segments_book_wc",),
    ),
    QueryPlanSpec(
        name="segments_category_wc",
        required_tables={"segments": ("category", "word_count")},
        sql="SELECT sefaria_ref FROM segments WHERE category = 'bavli' AND word_count >= 25",
        expected_tokens=("idx_segments_category_wc",),
    ),
    QueryPlanSpec(
        name="segments_stream_wc",
        required_tables={"segments": ("intellectual_stream", "word_count")},
        sql="SELECT sefaria_ref FROM segments WHERE intellectual_stream = 'maharal' AND word_count >= 25",
        expected_tokens=("idx_segments_stream_wc",),
    ),
    QueryPlanSpec(
        name="cocit_range_anchor",
        required_tables={"cocitations": ("anchor_ref", "target_ref")},
        sql="SELECT target_ref FROM cocitations WHERE anchor_ref >= 'Genesis 37:1' AND anchor_ref < 'Genesis 37:2'",
        expected_tokens=("SEARCH",),
    ),
    QueryPlanSpec(
        name="cocit_target_lookup",
        required_tables={"cocitations": ("target_ref",)},
        sql="SELECT anchor_ref FROM cocitations WHERE target_ref = 'Genesis 1:1'",
        expected_tokens=("idx_cocite_target",),
    ),
    QueryPlanSpec(
        name="ext_cocit_range_anchor",
        required_tables={"external_cocitations": ("anchor_ref", "ext_ref")},
        sql="SELECT ext_ref FROM external_cocitations WHERE anchor_ref >= 'Genesis 37:1' AND anchor_ref < 'Genesis 37:2'",
        expected_tokens=("SEARCH",),
    ),
    QueryPlanSpec(
        name="ext_cocit_ext_ref_lookup",
        required_tables={"external_cocitations": ("ext_ref",)},
        sql="SELECT anchor_ref FROM external_cocitations WHERE ext_ref = 'Otzaria:Foo#1'",
        expected_tokens=("idx_ext_cocite_ext_ref",),
    ),
    QueryPlanSpec(
        name="ext_meta_is_dup",
        required_tables={"external_segments_meta": ("is_duplicate", "ext_ref")},
        sql="SELECT ext_ref FROM external_segments_meta WHERE is_duplicate = 1",
        expected_tokens=("idx_ext_meta_is_dup_ref",),
    ),
    QueryPlanSpec(
        name="ext_meta_siman_active",
        required_tables={
            "external_segments_meta": ("is_duplicate", "siman_header_he", "ext_ref"),
            "external_segments": ("ext_ref", "word_count", "he_text"),
        },
        sql=(
            "SELECT e.ext_ref, e.he_text "
            "FROM external_segments_meta m "
            "CROSS JOIN external_segments e ON e.ext_ref = m.ext_ref "
            "WHERE m.is_duplicate = 0 "
            "  AND m.siman_header_he != '' "
            "  AND (m.siman_header_he = 'ויגש' OR m.siman_header_he LIKE '% ויגש %' OR m.siman_header_he LIKE 'ויגש %') "
            "  AND e.word_count >= 20 "
            "LIMIT 70"
        ),
        expected_tokens=("idx_ext_meta_siman_active",),
    ),
    QueryPlanSpec(
        name="cite_rerank_model_ref",
        required_tables={"citation_rerank_cache": ("model_name", "ref_key")},
        sql=(
            "SELECT source_table, ref_key, chunk_idx, vec FROM citation_rerank_cache "
            "WHERE model_name = 'm' AND ref_key IN ('a', 'b')"
        ),
        expected_tokens=("idx_cite_rerank_model_ref",),
    ),
    QueryPlanSpec(
        name="emb_ref_key_nocase",
        required_tables={"passage_embeddings": ("source_table", "ref_key")},
        sql=(
            "SELECT source_table, ref_key, vec FROM passage_embeddings "
            "WHERE source_table IN ('segments', 'external_segments') AND ref_key LIKE 'Rashi%'"
        ),
        expected_tokens=("idx_emb_ref_key_nocase",),
    ),
    QueryPlanSpec(
        name="emb_chunks_ref_key_nocase",
        required_tables={"passage_embeddings_chunks": ("source_table", "ref_key")},
        sql=(
            "SELECT source_table, ref_key, vec FROM passage_embeddings_chunks "
            "WHERE source_table IN ('segments', 'external_segments') AND ref_key LIKE 'Rashi%'"
        ),
        expected_tokens=("idx_emb_chunks_tbl_ref_nocase",),
    ),
    QueryPlanSpec(
        name="cite_fast_distinct_covering",
        required_tables={"citation_embeddings_fast": ("source_table", "ref_key")},
        sql="SELECT DISTINCT source_table, ref_key FROM citation_embeddings_fast",
        expected_tokens=("COVERING INDEX",),
    ),
)


def check_query_plans(conn: sqlite3.Connection) -> dict[str, Any]:
    """Run `EXPLAIN QUERY PLAN` across canonical hot queries for existing tables."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    cols_cache: dict[str, set[str]] = {}
    checks: list[dict[str, Any]] = []
    failures: list[str] = []

    for spec in CANONICAL_PLAN_SPECS:
        eligible = True
        for tbl, req_cols in spec.required_tables.items():
            if tbl not in tables:
                eligible = False
                break
            cols = cols_cache.get(tbl)
            if cols is None:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                cols_cache[tbl] = cols
            if not set(req_cols).issubset(cols):
                eligible = False
                break
        if not eligible:
            continue

        rows = conn.execute(f"EXPLAIN QUERY PLAN {spec.sql}").fetchall()
        details = [str(r[3]) for r in rows]
        joined = " | ".join(details)
        ok = all(tok in joined for tok in spec.expected_tokens) and not any(
            bad in joined for bad in spec.forbidden_tokens
        )
        checks.append({"name": spec.name, "ok": ok, "plan": details})
        if not ok:
            failures.append(f"{spec.name}: expected {spec.expected_tokens}, got {details}")

    return {"checked": len(checks), "passed": len(checks) - len(failures), "failures": failures, "checks": checks}


def run_self_test() -> int:
    """Offline `-O`-safe self-test exercising indexing, redundant index drops, ANALYZE, and plans."""
    lo, hi = sql_prefix_range("Genesis 37:1")
    gate(
        lo == "Genesis 37:1" and hi == "Genesis 37:2",
        "optimize_sqlite_selftest",
        "bad_prefix_range",
        f"Unexpected sql_prefix_range result: {(lo, hi)!r}",
    )
    h_lo, h_hi = sql_prefix_range("בראשית")
    gate(h_lo == "בראשית" and h_hi > h_lo, "optimize_sqlite_selftest", "bad_hebrew_range", f"Got {(h_lo, h_hi)!r}")

    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "selftest.sqlite"
        with open_sqlite(db_path) as con:
            con.executescript(
                """
                CREATE TABLE segments (
                    sefaria_ref TEXT PRIMARY KEY,
                    book_he TEXT NOT NULL,
                    category TEXT NOT NULL,
                    intellectual_stream TEXT NOT NULL,
                    he_text TEXT NOT NULL,
                    he_consonants TEXT NOT NULL DEFAULT '',
                    word_count INTEGER NOT NULL
                );
                CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants, shingles_4gram);
                CREATE TABLE cocitations (
                    anchor_ref TEXT NOT NULL,
                    target_ref TEXT NOT NULL,
                    category TEXT NOT NULL,
                    PRIMARY KEY (anchor_ref, target_ref)
                );
                CREATE INDEX idx_cocite_anchor ON cocitations(anchor_ref);
                CREATE TABLE external_cocitations (
                    anchor_ref TEXT NOT NULL,
                    ext_ref TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (anchor_ref, ext_ref)
                );
                CREATE INDEX idx_ext_cocite_anchor ON external_cocitations(anchor_ref);
                CREATE TABLE external_segments (
                    ext_ref TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    work_he TEXT NOT NULL,
                    category TEXT NOT NULL,
                    he_text TEXT NOT NULL,
                    word_count INTEGER NOT NULL
                );
                CREATE TABLE external_segments_meta (
                    ext_ref TEXT PRIMARY KEY,
                    canonical_work_key TEXT NOT NULL,
                    siman_header_he TEXT NOT NULL DEFAULT '',
                    is_duplicate INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX idx_ext_meta_dup ON external_segments_meta(is_duplicate, canonical_work_key);
                CREATE TABLE citation_rerank_cache (
                    model_name TEXT NOT NULL,
                    source_table TEXT NOT NULL,
                    ref_key TEXT NOT NULL,
                    chunk_idx INTEGER NOT NULL,
                    text_sha256 TEXT NOT NULL DEFAULT '',
                    vec BLOB NOT NULL,
                    PRIMARY KEY (model_name, source_table, ref_key, chunk_idx, text_sha256)
                );
                CREATE TABLE passage_embeddings (
                    source_table TEXT NOT NULL,
                    ref_key TEXT NOT NULL,
                    stream TEXT NOT NULL,
                    work_key TEXT NOT NULL,
                    vec BLOB NOT NULL,
                    PRIMARY KEY (source_table, ref_key)
                );
                CREATE TABLE passage_embeddings_chunks (
                    source_table TEXT NOT NULL,
                    ref_key TEXT NOT NULL,
                    chunk_idx INTEGER NOT NULL,
                    stream TEXT NOT NULL,
                    work_key TEXT NOT NULL,
                    vec BLOB NOT NULL,
                    PRIMARY KEY (source_table, ref_key, chunk_idx)
                );
                CREATE INDEX idx_emb_chunks_tbl_ref ON passage_embeddings_chunks(source_table, ref_key);
                CREATE TABLE citation_embeddings_fast (
                    source_table TEXT NOT NULL,
                    ref_key TEXT NOT NULL,
                    chunk_idx INTEGER NOT NULL,
                    work_key TEXT NOT NULL,
                    vec BLOB NOT NULL,
                    PRIMARY KEY (source_table, ref_key, chunk_idx)
                );
                CREATE INDEX idx_cite_fast_ref ON citation_embeddings_fast(source_table, ref_key);
                """
            )
            con.executemany(
                "INSERT INTO segments VALUES (?, ?, ?, ?, 'טקסט', 'טקסט', 30)",
                [
                    (f"Ref {i}", f"ספר {i % 5}", cat, strm)
                    for i, (cat, strm) in enumerate(
                        [("rishonim", "parshanut_aggadah")] * 20
                        + [("tanach", "parshanut_aggadah")] * 20
                        + [("bavli", "lomdus_halacha")] * 3
                        + [("maharal", "maharal")] * 3
                    )
                ],
            )
            con.execute(
                "INSERT INTO segments VALUES ('Rashi on Genesis 37:1:1', 'רש\"י', 'rishonim', 'parshanut_aggadah', 'טקסט', 'טקסט', 30)"
            )
            con.execute("INSERT INTO segments_fts VALUES ('Rashi on Genesis 37:1:1', 'טקסט', 'טקסט')")
            con.execute(
                "INSERT INTO external_segments VALUES ('Otzaria:AN#1', 'otzaria', 'אבני נזר', 'halacha', 'טקסט', 30)"
            )
            con.execute("INSERT INTO external_segments_meta VALUES ('Otzaria:AN#1', 'avnei_nezer', 'ויגש', 0)")
            con.execute("INSERT INTO external_segments_meta VALUES ('Otzaria:AN#2', 'avnei_nezer', '', 1)")
            bump_sqlite_corpus_epoch(con)
            con.commit()

        pre = sqlite_health_report(db_path)
        gate(
            len(pre["indexes_missing"]) > 0 and len(pre["indexes_redundant"]) == 5,
            "optimize_sqlite_selftest",
            "unexpected_pre_report",
            f"Unexpected pre-optimization report: {pre}",
        )

        res = optimize_sqlite(db_path, fts_merge_pages=500)
        gate(
            res["analyzed"] and len(res["indexes_dropped"]) == 5 and len(res["indexes_created"]) >= 10,
            "optimize_sqlite_selftest",
            "unexpected_optimize_result",
            f"Unexpected optimize_sqlite result: {res}",
        )

        post = sqlite_health_report(db_path)
        gate(
            post["has_stat1"]
            and post["stat1_entries"] > 0
            and post["indexes_missing"] == []
            and post["indexes_redundant"] == [],
            "optimize_sqlite_selftest",
            "unexpected_post_report",
            f"Unexpected post-optimization report: {post}",
        )

        with open_sqlite(db_path, readonly=True) as ro:
            plan_res = check_query_plans(ro)
            gate(
                not plan_res["failures"] and plan_res["checked"] >= 12,
                "optimize_sqlite_selftest",
                "query_plan_regression",
                f"Query plan failures: {plan_res['failures']}",
            )
            # Verify FTS5 external-content migration + trigger synchronization
            comp_res = optimize_sqlite(db_path, compact_fts=True, vacuum=True)
            gate(
                comp_res["vacuumed"] and "segments_fts" in comp_res["fts_compacted"]["migrated"],
                "optimize_sqlite_selftest",
                "fts_compact_failed",
                f"Expected external-content FTS5 migration, got {comp_res}",
            )
            with open_sqlite(db_path) as chk:
                has_content_tbl = chk.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='segments_fts_content'"
                ).fetchone()
                gate(
                    has_content_tbl is None,
                    "optimize_sqlite_selftest",
                    "fts_content_still_present",
                    "segments_fts_content should be absent after --compact-fts",
                )
                chk.execute(
                    "INSERT OR REPLACE INTO segments VALUES "
                    "('Test Trigger 1:1', 'בדיקה', 'tanach', 'chazal', 'מילהחדשה', 'מילהחדשה', 1)"
                )
                bump_sqlite_corpus_epoch(chk)
                chk.commit()
                hits = chk.execute(
                    "SELECT sefaria_ref FROM segments_fts WHERE he_consonants MATCH '\"מילהחדשה\"'"
                ).fetchall()
                gate(
                    hits == [("Test Trigger 1:1",)],
                    "optimize_sqlite_selftest",
                    "fts_trigger_desync",
                    f"Expected trigger sync hit, got {hits}",
                )
        with open_sqlite(db_path) as rw:
            gate(
                ensure_sefaria_indexes(rw) == [],
                "optimize_sqlite_selftest",
                "non_idempotent_create",
                "Created indexes twice",
            )
            gate(
                drop_redundant_sefaria_indexes(rw) == [],
                "optimize_sqlite_selftest",
                "non_idempotent_drop",
                "Dropped indexes twice",
            )

    print("optimize_sqlite.py --self-test PASSED!")
    return 0


def _print_report(rep: dict[str, Any]) -> None:
    mb = rep["file_size_bytes"] / (1024 * 1024)
    wal_mb = rep["wal_size_bytes"] / (1024 * 1024)
    print(
        f"SQLite {rep['sqlite_version']} | size={mb:,.1f} MB (wal={wal_mb:,.1f} MB) | "
        f"pages={rep['page_count']:,} freelist={rep['freelist_count']:,} ({rep['freelist_pct']}%) | "
        f"journal={rep['journal_mode']} sync={rep['synchronous']} mmap={rep['mmap_size'] // (1024 * 1024)} MB | "
        f"epoch={rep['corpus_epoch']}"
    )
    print(
        f"Indexes: present={rep['indexes_present_count']} missing={len(rep['indexes_missing'])} "
        f"redundant={len(rep['indexes_redundant'])} | sqlite_stat1={rep['has_stat1']} ({rep['stat1_entries']} rows)"
    )
    for tbl, info in sorted(rep["fts_fragmentation"].items()):
        print(f"  FTS5 {tbl}: segments={info['segments']} idx_rows={info['idx_rows']:,} docs={info['docs']:,}")
    if rep["recommendations"]:
        print("Recommendations:")
        for rec in rep["recommendations"]:
            print(f"  - {rec}")
    else:
        print("Recommendations: none (database is optimized).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect and optimize local_db/sefaria.sqlite.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite database.")
    parser.add_argument("--report", action="store_true", help="Print read-only SQLite health report.")
    parser.add_argument("--apply", action="store_true", help="Apply missing indexes, drop redundant ones, and ANALYZE.")
    parser.add_argument(
        "--analysis-limit",
        type=int,
        default=0,
        help="PRAGMA analysis_limit value (0 = exact full ANALYZE; default: 0).",
    )
    parser.add_argument(
        "--compact-fts",
        action="store_true",
        help="Convert FTS5 virtual tables to trigger-managed external-content storage (drops *_fts_content).",
    )
    parser.add_argument("--optimize-fts", action="store_true", help="Run full FTS5 'optimize' on FTS5 tables.")
    parser.add_argument("--fts-merge-pages", type=int, default=None, help="Bounded FTS5 incremental merge page budget.")
    parser.add_argument("--vacuum", action="store_true", help="Run VACUUM after maintenance (explicit opt-in).")
    parser.add_argument(
        "--check-plans", action="store_true", help="Verify EXPLAIN QUERY PLAN on canonical hot queries."
    )
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    parser.add_argument("--self-test", action="store_true", help="Run offline temp-DB self-test.")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return 1

    do_report = args.report or (
        not args.apply and not args.compact_fts and not args.optimize_fts and not args.vacuum and not args.check_plans
    )
    out: dict[str, Any] = {}

    if args.apply or args.compact_fts or args.optimize_fts or args.vacuum:
        out["apply"] = optimize_sqlite(
            db_path,
            analysis_limit=args.analysis_limit,
            compact_fts=args.compact_fts,
            optimize_fts=args.optimize_fts,
            fts_merge_pages=args.fts_merge_pages,
            vacuum=args.vacuum,
        )

    if do_report:
        out["report"] = sqlite_health_report(db_path)

    exit_code = 0
    if args.check_plans:
        with open_sqlite(db_path, readonly=True) as con:
            plan_res = check_query_plans(con)
        out["query_plans"] = plan_res
        if plan_res["failures"]:
            exit_code = 2

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if "apply" in out:
            ap = out["apply"]
            print(
                f"Optimized {db_path} in {ap['elapsed_s']}s | "
                f"created={len(ap['indexes_created'])} {ap['indexes_created']} | "
                f"dropped={len(ap['indexes_dropped'])} {ap['indexes_dropped']} | "
                f"analyzed={ap['analyzed']} fts={ap['fts_optimized']} "
                f"checkpoint={ap['wal_checkpoint']} vacuum={ap['vacuumed']}"
            )
        if "report" in out:
            _print_report(out["report"])
        if "query_plans" in out:
            qp = out["query_plans"]
            print(f"Query plan checks: {qp['passed']}/{qp['checked']} passed")
            for chk in qp["checks"]:
                status = "PASS" if chk["ok"] else "FAIL"
                print(f"  [{status}] {chk['name']}: {' | '.join(chk['plan'])}")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
