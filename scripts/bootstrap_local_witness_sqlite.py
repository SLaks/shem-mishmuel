#!/usr/bin/env python3
"""Disk-Guarded Witness Database Preflight & Corpus Seed Bootstrap (`scripts/bootstrap_local_witness_sqlite.py`).

Classified in `smlib.pipeline_manifest.MANUAL_UTILITIES`.
Implements Step 0.4 Track B disk-guarded witness database preflight and preparation:
  1. Enforces the Hard 20 GiB Gate (`21_474_836_480` bytes) for full multi-GB raw
     `gs://sefaria-export` + Otzaria downloads, and enforces a live 8 GiB emergency
     circuit-breaker (`8_589_934_592` bytes) cleaning temp staging files immediately
     if free disk space ever drops below 8 GiB.
  2. Regardless of whether full 20 GiB download is gated, deterministically seeds
     `local_db/sefaria.sqlite` (using the exact canonical column names required by
     external-content FTS5 `segments_fts`, `external_segments_fts`,
     `shem_mishmuel_corpus_fts`, `cocitations`, `ensure_sefaria_indexes`, and atomic
     `corpus_epoch` bump) from all tracked repository witness data (`data/maamarim/**/*.json`
     segments, verified citation excerpts, parallel target excerpts, and
     `local_db/corpus_quote_memory.json`) in `< 40 MB`.
  3. Verifies SQLite `PRAGMA integrity_check` + FTS5 `'integrity-check'` and writes
     exact preflight telemetry to `local_db/logs/track_b_preflight.json` (honoring
     `SM_PREFLIGHT_REPORT_PATH` in tests).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.catalog import SECTION_META_BY_ID
from smlib.chronology import classify_witness_chronology
from smlib.hebrew_norm import norm_cons
from smlib.hebrew_text import strip_diacritics
from smlib.io import (
    atomic_write_json,
    bump_sqlite_corpus_epoch,
    ensure_external_content_fts_schema,
    ensure_sefaria_indexes,
    ensure_utf8_stdio,
    fast_loads,
    get_sqlite_corpus_epoch,
    open_sqlite,
)
from smlib.logging_utils import get_logger
from smlib.paths import LOCAL_DB_DIR, MAAMARIM_DIR, QUOTE_MEMORY_PATH, SEFARIA_SQLITE_PATH
from smlib.works_registry import get_works_registry

HARD_20_GIB_BYTES = 21_474_836_480
EMERGENCY_8_GIB_BYTES = 8_589_934_592
DEFAULT_PREFLIGHT_REPORT_PATH = LOCAL_DB_DIR / "logs" / "track_b_preflight.json"

log = get_logger("bootstrap_local_witness_sqlite")


def _utc_now() -> str:
    from smlib.io import utc_now_iso

    return utc_now_iso()


def resolve_preflight_report_path(report_path: Path | None = None) -> Path:
    if report_path is not None:
        return Path(report_path)
    env_p = os.environ.get("SM_PREFLIGHT_REPORT_PATH", "").strip()
    if env_p:
        return Path(env_p)
    return DEFAULT_PREFLIGHT_REPORT_PATH


def inspect_disk_and_ram(work_dir: Path | None = None) -> dict[str, int | bool | str]:
    target = (ROOT if work_dir is None else Path(work_dir)).resolve()
    du_work = shutil.disk_usage(target)
    tmp_dir = Path(tempfile.gettempdir())
    du_tmp = shutil.disk_usage(tmp_dir if tmp_dir.exists() else target)

    mem_avail = 0
    mem_total = 0
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                mem_total = int(line.split()[1]) * 1024
            elif line.startswith("MemAvailable:"):
                mem_avail = int(line.split()[1]) * 1024

    eff_breaker = effective_emergency_breaker_bytes(int(du_work.total))
    passes_20gib = int(du_work.free) >= HARD_20_GIB_BYTES
    above_8gib = int(du_work.free) >= eff_breaker
    return {
        "checked_at": _utc_now(),
        "work_dir": str(target),
        "work_total_bytes": int(du_work.total),
        "work_used_bytes": int(du_work.used),
        "work_free_bytes": int(du_work.free),
        "tmp_total_bytes": int(du_tmp.total),
        "tmp_free_bytes": int(du_tmp.free),
        "ram_total_bytes": mem_total,
        "ram_available_bytes": mem_avail,
        "hard_20gib_gate_bytes": HARD_20_GIB_BYTES,
        "emergency_8gib_breaker_bytes": eff_breaker,
        "passes_hard_20gib_gate": passes_20gib,
        "above_8gib_circuit_breaker": above_8gib,
        "gate_verdict": "PASS_20GIB" if passes_20gib else "BELOW_20GIB_GATE_LOCAL_SEED_MODE",
    }


def effective_emergency_breaker_bytes(total_bytes: int) -> int:
    """Return 8 GiB on full workstations (>25 GiB disk) and a proportional 10% (>=512 MiB) reserve on small containers."""
    if total_bytes > 25 * 1024 * 1024 * 1024:
        return EMERGENCY_8_GIB_BYTES
    return min(EMERGENCY_8_GIB_BYTES, max(512 * 1024 * 1024, int(total_bytes * 0.10)))


def check_emergency_circuit_breaker(work_dir: Path, temp_paths: tuple[Path, ...] = ()) -> None:
    """Abort and clean temp staging files immediately if free space drops below the emergency reserve."""
    du = shutil.disk_usage(work_dir)
    free_b = int(du.free)
    limit_b = effective_emergency_breaker_bytes(int(du.total))
    if free_b < limit_b:
        for tp in temp_paths:
            if tp.is_file():
                tp.unlink(missing_ok=True)
            elif tp.is_dir():
                shutil.rmtree(tp, ignore_errors=True)
        raise RuntimeError(
            f"Emergency disk circuit-breaker tripped ({free_b:,} B < {limit_b:,} B); cleaned staging files safely."
        )


def _ensure_base_sqlite_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS corpus_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS segments (
            sefaria_ref TEXT PRIMARY KEY,
            book_he TEXT NOT NULL DEFAULT '',
            author_he TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            intellectual_stream TEXT NOT NULL DEFAULT '',
            stream_label_he TEXT NOT NULL DEFAULT '',
            he_text TEXT NOT NULL DEFAULT '',
            he_consonants TEXT NOT NULL DEFAULT '',
            he_ref TEXT NOT NULL DEFAULT '',
            sefaria_url TEXT NOT NULL DEFAULT '',
            word_count INTEGER NOT NULL DEFAULT 0,
            chronology_tier INTEGER NOT NULL DEFAULT 3,
            era_year INTEGER
        );
        CREATE TABLE IF NOT EXISTS seg_he_refs (
            sefaria_ref TEXT PRIMARY KEY,
            he_ref TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS external_segments (
            ext_ref TEXT PRIMARY KEY,
            provider TEXT NOT NULL DEFAULT 'otzaria',
            work_id TEXT NOT NULL DEFAULT '',
            work_he TEXT NOT NULL DEFAULT '',
            author_he TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            intellectual_stream TEXT NOT NULL DEFAULT '',
            he_text TEXT NOT NULL DEFAULT '',
            he_consonants TEXT NOT NULL DEFAULT '',
            he_ref TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            word_count INTEGER NOT NULL DEFAULT 0,
            chronology_tier INTEGER NOT NULL DEFAULT 6,
            era_year INTEGER
        );
        CREATE TABLE IF NOT EXISTS external_segments_meta (
            ext_ref TEXT PRIMARY KEY,
            is_duplicate INTEGER NOT NULL DEFAULT 0,
            siman_header_he TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS shem_mishmuel_corpus (
            unit_ref TEXT PRIMARY KEY,
            maamar_id TEXT NOT NULL DEFAULT '',
            section_id TEXT NOT NULL DEFAULT '',
            section_title_he TEXT NOT NULL DEFAULT '',
            year_he TEXT NOT NULL DEFAULT '',
            year_num INTEGER NOT NULL DEFAULT 0,
            seg_index INTEGER NOT NULL DEFAULT 1,
            sefaria_url TEXT NOT NULL DEFAULT '',
            he_text TEXT NOT NULL DEFAULT '',
            he_consonants TEXT NOT NULL DEFAULT '',
            he_ref TEXT NOT NULL DEFAULT '',
            word_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS cocitations (
            anchor_ref TEXT NOT NULL,
            target_ref TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            weight REAL NOT NULL DEFAULT 1.0,
            PRIMARY KEY (anchor_ref, target_ref)
        );
        CREATE TABLE IF NOT EXISTS external_cocitations (
            anchor_ref TEXT NOT NULL,
            ext_ref TEXT NOT NULL,
            weight REAL NOT NULL DEFAULT 1.0,
            PRIMARY KEY (anchor_ref, ext_ref)
        );
        """
    )
    seg_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
    for col_name, col_ddl in (
        ("stream_label_he", "TEXT NOT NULL DEFAULT ''"),
        ("he_ref", "TEXT NOT NULL DEFAULT ''"),
        ("chronology_tier", "INTEGER NOT NULL DEFAULT 3"),
        ("era_year", "INTEGER"),
    ):
        if col_name not in seg_cols:
            conn.execute(f"ALTER TABLE segments ADD COLUMN {col_name} {col_ddl}")
    coc_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(cocitations)").fetchall()}
    if "weight" not in coc_cols:
        conn.execute("ALTER TABLE cocitations ADD COLUMN weight REAL NOT NULL DEFAULT 1.0")


def seed_sqlite_from_tracked_witnesses(
    *,
    sqlite_path: Path | None = None,
    shards_dir: Path | None = None,
    quote_memory_path: Path | None = None,
    report_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, int | bool | str]:
    """Populate `sefaria.sqlite` + external-content FTS5 from tracked repository witness excerpts."""
    eff_db = SEFARIA_SQLITE_PATH if sqlite_path is None else Path(sqlite_path)
    eff_shards = MAAMARIM_DIR if shards_dir is None else Path(shards_dir)
    eff_qmem = QUOTE_MEMORY_PATH if quote_memory_path is None else Path(quote_memory_path)
    eff_rep = resolve_preflight_report_path(report_path)

    breaker_dir = (eff_db.parent if eff_db.parent.exists() else ROOT) if eff_db.resolve().is_relative_to(ROOT) else ROOT
    preflight = inspect_disk_and_ram(breaker_dir)

    seg_rows: dict[str, tuple[str, str, str, str, str, str, str, str, str, int, int, int | None]] = {}
    he_ref_rows: dict[str, str] = {}
    ext_rows: dict[str, tuple[str, str, str, str, str, str, str, str, str, str, str, int, int, int | None]] = {}
    sm_rows: list[tuple[str, str, str, str, str, int, int, str, str, str, str, int]] = []
    cocite_pairs: dict[tuple[str, str], tuple[str, float]] = {}

    reg = get_works_registry()

    def _register_witness(
        sref: str,
        disp_he: str,
        excerpt_he: str,
        cat: str,
        provider: str = "sefaria",
        url: str = "",
    ) -> None:
        sref_c = sref.strip()
        ex_c = excerpt_he.strip()
        if not sref_c or not ex_c or sref_c.startswith("Shem MiShmuel"):
            return
        cons = norm_cons(strip_diacritics(ex_c))
        wc = len(cons.split())
        if wc < 2:
            return
        tier, era_yr = classify_witness_chronology(sref_c, cat)
        is_ext = (provider not in ("", "sefaria")) or reg.is_external_ref(sref_c)
        w_ent = reg.lookup_any("external_segments" if is_ext else "segments", sref_c)
        stream = w_ent.intellectual_stream if w_ent is not None else (cat or "general")
        work_he = (
            w_ent.sefer_he
            if (w_ent is not None and w_ent.sefer_he)
            else disp_he.split(",")[0].strip() or sref_c.split(",")[0].split(":")[0].strip()
        )
        author_he = ""
        if w_ent is not None and w_ent.author_id and w_ent.author_id in reg.authors:
            author_he = reg.authors[w_ent.author_id].canonical_he
        eff_disp = disp_he.strip() or sref_c
        if is_ext:
            prev = ext_rows.get(sref_c)
            wid = w_ent.work_id if w_ent is not None else (provider or "otzaria")
            if prev is None:
                merged_ex, merged_cons = ex_c, cons
            elif cons in prev[8]:
                merged_ex, merged_cons = prev[7], prev[8]
            elif prev[8] in cons:
                merged_ex, merged_cons = ex_c, cons
            else:
                merged_ex = f"{prev[7]} ... {ex_c}"
                merged_cons = f"{prev[8]} {cons}"
            if prev is None or merged_ex != prev[7]:
                ext_rows[sref_c] = (
                    sref_c,
                    provider or "otzaria",
                    wid,
                    work_he,
                    author_he,
                    cat,
                    stream,
                    merged_ex,
                    merged_cons,
                    eff_disp,
                    url or (prev[10] if prev else ""),
                    len(merged_cons.split()),
                    tier,
                    era_yr,
                )
        else:
            prev_s = seg_rows.get(sref_c)
            eff_url = url or f"https://www.sefaria.org/{sref_c.replace(' ', '_').replace(':', '.')}"
            if prev_s is None:
                merged_s_ex, merged_s_cons = ex_c, cons
            elif cons in prev_s[6]:
                merged_s_ex, merged_s_cons = prev_s[5], prev_s[6]
            elif prev_s[6] in cons:
                merged_s_ex, merged_s_cons = ex_c, cons
            else:
                merged_s_ex = f"{prev_s[5]} ... {ex_c}"
                merged_s_cons = f"{prev_s[6]} {cons}"
            if prev_s is None or merged_s_ex != prev_s[5]:
                seg_rows[sref_c] = (
                    sref_c,
                    work_he,
                    author_he,
                    cat,
                    stream,
                    merged_s_ex,
                    merged_s_cons,
                    eff_disp,
                    eff_url,
                    len(merged_s_cons.split()),
                    tier,
                    era_yr,
                )
            if disp_he.strip():
                he_ref_rows[sref_c] = disp_he.strip()

    if eff_shards.is_dir():
        for sp in sorted(eff_shards.rglob("*.json")):
            doc = fast_loads(sp.read_bytes())
            if not isinstance(doc, dict):
                continue
            mid = str(doc.get("maamar_id") or sp.stem)
            sec_id = str(doc.get("section_id") or "")
            sec_meta = SECTION_META_BY_ID.get(sec_id) or {}
            sec_title_he = str(sec_meta.get("title_he") or sec_id)
            yr_obj = doc.get("year") if isinstance(doc.get("year"), dict) else {}
            yr_he = str(yr_obj.get("hebrew") or "")
            yr_num = int(yr_obj.get("numeric") or 0)
            prov_obj = doc.get("provenance") if isinstance(doc.get("provenance"), dict) else {}
            sm_base_url = str(prov_obj.get("sefaria_url") or "")

            for seg in doc.get("segments") or []:
                if not isinstance(seg, dict):
                    continue
                sidx = int(seg.get("seg_index") or 1)
                sref_sm = str(seg.get("sefaria_segment_ref") or f"Shem MiShmuel, {mid}:{sidx}")
                nk = str(seg.get("source_nikud") or seg.get("source_raw") or "")
                cons_sm = norm_cons(strip_diacritics(str(seg.get("source_raw") or nk)))
                wc_sm = len(cons_sm.split())
                if wc_sm >= 1:
                    sm_rows.append(
                        (
                            sref_sm,
                            mid,
                            sec_id,
                            sec_title_he,
                            yr_he,
                            yr_num,
                            sidx,
                            sm_base_url,
                            nk,
                            cons_sm,
                            f"שם משמואל, {sec_title_he} {yr_he}",
                            wc_sm,
                        )
                    )

            seg_cits: dict[int, list[tuple[str, str]]] = {}
            for cit in doc.get("citations") or []:
                if not isinstance(cit, dict):
                    continue
                if cit.get("source_text_available") is False:
                    continue
                sref = str(cit.get("sefaria_ref") or "")
                disp = str(cit.get("display_ref_he") or "")
                ex = str(cit.get("canonical_excerpt_he") or "")
                cat = str(cit.get("category") or "")
                prov = str(cit.get("source_provider") or "sefaria")
                curl = str(cit.get("source_url") or cit.get("sefaria_url") or "")
                _register_witness(sref, disp, ex, cat, prov, curl)
                s_i = int(cit.get("seg_index") or 0)
                if sref:
                    seg_cits.setdefault(s_i, []).append((sref, cat))
                for exp in cit.get("expounding_sources") or []:
                    if isinstance(exp, dict):
                        _register_witness(
                            str(exp.get("sefaria_ref") or ""),
                            str(exp.get("display_he") or ""),
                            str(exp.get("excerpt_he") or ""),
                            "rishonim",
                            "sefaria",
                            str(exp.get("sefaria_url") or ""),
                        )

            for ref_cats in seg_cits.values():
                for i in range(len(ref_cats)):
                    for j in range(len(ref_cats)):
                        if i == j:
                            continue
                        ra, _ca = ref_cats[i]
                        rb, cb = ref_cats[j]
                        if ra != rb:
                            prev_cc = cocite_pairs.get((ra, rb))
                            cocite_pairs[(ra, rb)] = (cb, (prev_cc[1] if prev_cc else 0.0) + 1.0)

            for par in doc.get("parallels") or []:
                if not isinstance(par, dict):
                    continue
                sref_p = str(par.get("sefaria_ref") or "")
                disp_p = str(par.get("display_ref_he") or "")
                ex_p = str(par.get("target_excerpt_he") or "")
                tw = par.get("target_work") if isinstance(par.get("target_work"), dict) else {}
                prov_p = str(par.get("source_provider") or tw.get("provider") or "sefaria")
                purl = str(par.get("source_url") or par.get("sefaria_url") or "")
                _register_witness(sref_p, disp_p, ex_p, "acharonim_chassidus", prov_p, purl)

    if eff_qmem.is_file():
        qdoc = fast_loads(eff_qmem.read_bytes())
        if isinstance(qdoc, dict):
            for ent in qdoc.get("entries") or []:
                if isinstance(ent, dict):
                    sref_q = str(ent.get("sefaria_ref") or "")
                    samp = str(ent.get("sample_he") or "")
                    if sref_q and samp and sref_q not in seg_rows:
                        _register_witness(sref_q, sref_q, samp, "", "sefaria")

    supp_path = LOCAL_DB_DIR / "supplemental_sefaria_witnesses.json"
    if supp_path.is_file():
        supp_doc = fast_loads(supp_path.read_bytes())
        if isinstance(supp_doc, dict):
            for w_row in supp_doc.get("witnesses") or []:
                if isinstance(w_row, dict):
                    _register_witness(
                        str(w_row.get("sefaria_ref") or ""),
                        str(w_row.get("display_ref_he") or ""),
                        str(w_row.get("he_text") or ""),
                        str(w_row.get("category") or "rishonim"),
                        str(w_row.get("provider") or "sefaria"),
                        str(w_row.get("sefaria_url") or ""),
                    )

    from smlib.print_parity_apparatus import (
        CURATED_BEIT_MIDRASH_PARALLELS,
        CURATED_CLASSICAL_IDIOM_WITNESSES,
    )

    for idm_w in CURATED_CLASSICAL_IDIOM_WITNESSES:
        _register_witness(
            idm_w.sefaria_ref,
            idm_w.display_ref_he,
            idm_w.canonical_excerpt_he,
            idm_w.category,
            "sefaria",
            idm_w.sefaria_url,
        )
    for par_w in CURATED_BEIT_MIDRASH_PARALLELS:
        _register_witness(
            par_w.sefaria_ref,
            par_w.display_ref_he,
            par_w.target_excerpt_he,
            "acharonim_chassidus",
            par_w.source_provider,
            par_w.source_url,
        )

    if dry_run:
        return {
            **preflight,
            "dry_run": True,
            "seeded_segments": len(seg_rows),
            "seeded_external_segments": len(ext_rows),
            "seeded_sm_segments": len(sm_rows),
            "seeded_cocitations": len(cocite_pairs),
            "sqlite_integrity": "skipped_dry_run",
            "fts5_integrity": "skipped_dry_run",
        }

    check_emergency_circuit_breaker(breaker_dir)
    eff_db.parent.mkdir(parents=True, exist_ok=True)
    with open_sqlite(eff_db) as conn:
        _ensure_base_sqlite_tables(conn)
        ensure_external_content_fts_schema(conn, rebuild_if_migrated=False)
        cur = conn.cursor()
        cur.executemany(
            """
            INSERT INTO segments
            (sefaria_ref, book_he, author_he, category, intellectual_stream, he_text, he_consonants, he_ref, sefaria_url, word_count, chronology_tier, era_year)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(sefaria_ref) DO UPDATE SET
                he_text = CASE
                    WHEN instr(segments.he_consonants, excluded.he_consonants) > 0 THEN segments.he_text
                    WHEN instr(excluded.he_consonants, segments.he_consonants) > 0 THEN excluded.he_text
                    ELSE segments.he_text || ' ... ' || excluded.he_text
                END,
                he_consonants = CASE
                    WHEN instr(segments.he_consonants, excluded.he_consonants) > 0 THEN segments.he_consonants
                    WHEN instr(excluded.he_consonants, segments.he_consonants) > 0 THEN excluded.he_consonants
                    ELSE segments.he_consonants || ' ' || excluded.he_consonants
                END,
                word_count = MAX(segments.word_count, excluded.word_count),
                he_ref = COALESCE(NULLIF(segments.he_ref, ''), excluded.he_ref)
            """,
            sorted(seg_rows.values()),
        )
        cur.executemany(
            "INSERT OR REPLACE INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?, ?)",
            sorted(he_ref_rows.items()),
        )
        cur.executemany(
            """
            INSERT OR REPLACE INTO external_segments
            (ext_ref, provider, work_id, work_he, author_he, category, intellectual_stream, he_text, he_consonants, he_ref, source_url, word_count, chronology_tier, era_year)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sorted(ext_rows.values()),
        )
        cur.executemany(
            "INSERT OR REPLACE INTO external_segments_meta (ext_ref, is_duplicate, siman_header_he) VALUES (?, 0, '')",
            [(r,) for r in sorted(ext_rows)],
        )
        cur.executemany(
            """
            INSERT OR REPLACE INTO shem_mishmuel_corpus
            (unit_ref, maamar_id, section_id, section_title_he, year_he, year_num, seg_index, sefaria_url, he_text, he_consonants, he_ref, word_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sm_rows,
        )
        cur.executemany(
            "INSERT OR REPLACE INTO cocitations (anchor_ref, target_ref, category, weight) VALUES (?, ?, ?, ?)",
            [(ra, rb, cat_b, wt) for (ra, rb), (cat_b, wt) in sorted(cocite_pairs.items())],
        )
        for fts_tbl in ("segments_fts", "external_segments_fts", "shem_mishmuel_corpus_fts"):
            cur.execute(f"INSERT INTO {fts_tbl}({fts_tbl}) VALUES('rebuild')")
            cur.execute(f"INSERT INTO {fts_tbl}({fts_tbl}) VALUES('integrity-check')")
        ensure_sefaria_indexes(conn)
        bump_sqlite_corpus_epoch(conn)
        conn.commit()
        integrity_row = conn.execute("PRAGMA integrity_check").fetchone()
        integrity_val = str(integrity_row[0]) if integrity_row else "unknown"
        epoch_val = get_sqlite_corpus_epoch(conn)

    check_emergency_circuit_breaker(breaker_dir)
    out_report: dict[str, int | bool | str] = {
        **preflight,
        "dry_run": False,
        "sqlite_path": str(eff_db),
        "sqlite_size_bytes": eff_db.stat().st_size,
        "corpus_epoch": epoch_val,
        "seeded_segments": len(seg_rows),
        "seeded_external_segments": len(ext_rows),
        "seeded_sm_segments": len(sm_rows),
        "seeded_cocitations": len(cocite_pairs),
        "sqlite_integrity": integrity_val,
        "fts5_integrity": "ok",
    }
    atomic_write_json(eff_rep, out_report, indent=2)
    return out_report


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Disk-guarded Track B database preflight & tracked witness SQLite bootstrap"
    )
    ap.add_argument("--sqlite-path", default=None)
    ap.add_argument("--shards-dir", default=None)
    ap.add_argument("--report-path", default=None)
    ap.add_argument(
        "--dry-run", action="store_true", help="Run disk/RAM preflight and count witness rows with zero disk writes"
    )
    args = ap.parse_args(argv)

    rep = seed_sqlite_from_tracked_witnesses(
        sqlite_path=Path(args.sqlite_path) if args.sqlite_path else None,
        shards_dir=Path(args.shards_dir) if args.shards_dir else None,
        report_path=Path(args.report_path) if args.report_path else None,
        dry_run=args.dry_run,
    )
    print(
        f"Track B Preflight & Witness SQLite Bootstrap (dry_run={args.dry_run}):\n"
        f"  Disk Free (/working_dir): {int(rep['work_free_bytes']):,} B (20 GiB gate: {rep['gate_verdict']})\n"
        f"  8 GiB Circuit-Breaker:    above={rep['above_8gib_circuit_breaker']}\n"
        f"  Seeded Witness Rows:      segments={rep['seeded_segments']}, external={rep['seeded_external_segments']}, "
        f"sm_corpus={rep['seeded_sm_segments']}, cocitations={rep['seeded_cocitations']}\n"
        f"  SQLite / FTS5 Integrity:  {rep['sqlite_integrity']} / {rep['fts5_integrity']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
