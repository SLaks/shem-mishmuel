#!/usr/bin/env python3
"""Repair SQLite Segment Categories, Chronology Tiers, and Mega-Blobs.

Fixes historical `mishnah_tosefta` default-bucket pollution across `local_db/sefaria.sqlite`,
re-derives `category`, `chronology_tier`, and `era_year` from `WorksRegistry` +
`hebrew_ref_resolver` + `smlib.chronology`, flags post-1926/non-classical rows at tier 7,
and segments unsplit mega-blobs like `Teshuvot haRashba` into indexed chunks.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr
from smlib import chronology as chron
from smlib.hebrew_text import norm_search_consonants
from smlib.io import bump_sqlite_corpus_epoch, ensure_sefaria_indexes, is_external_content_fts, open_sqlite
from smlib.logging_utils import get_logger
from smlib.watchdog import ProgressWatchdog
from smlib.works_registry import get_works_registry

log = get_logger("repair_sqlite_taxonomy")

DEFAULT_DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

_RASHBA_SPLIT_RE = re.compile(r"(?=(?:סימן|שאלה)\s+[א-ת\"׳']{1,6}\b)")
_BOOK_SPLIT_RE = re.compile(r",|\s+\d")


def _map_raw_sql_category(sref: str, raw_cat: str) -> str:
    """Translate raw Sefaria slash taxonomy paths and drop stale `mishnah_tosefta` fallbacks."""
    if sref.startswith(("Siddur Ashkenaz", "Siddur Sefard")):
        return "siddur"
    cat = (raw_cat or "").strip()
    low = cat.lower()
    if low == "mishnah_tosefta" and not hrr.is_canonical_mishnah_tosefta_ref(sref):
        cat = ""
        low = ""
    if "/" in cat:
        if "zohar" in low or "kabbalah" in low:
            cat = "zohar_kabbalah"
        elif "maharal" in low:
            cat = "maharal"
        elif "acharonim" in low or "chasid" in low or "chassid" in low:
            cat = "acharonim_chassidus"
        elif "rishonim" in low:
            cat = "rishonim"
        elif "midrash" in low:
            cat = "midrash_aggadah"
    return hrr.citation_category_for_ref(sref, cat)


def _shingles_4gram(cons: str) -> str:
    toks = [t for t in (cons or "").split() if t]
    if len(toks) < 4:
        return ""
    return " ".join("_".join(toks[i : i + 4]) for i in range(len(toks) - 3))


def _book_cache_key(sref: str, old_cat: str) -> tuple[str, str]:
    """Group refs by canonical book/work prefix (preserving `Tamid <ch>`) for fast taxonomy caching."""
    if sref.startswith("Tamid "):
        return sref.split(":", 1)[0], old_cat
    if "Sifra DeTzniuta" in sref or "Sifra DiTzniuta" in sref:
        return "Sifra DeTzniuta", old_cat
    base = _BOOK_SPLIT_RE.split(sref, maxsplit=1)[0].strip()
    return base or sref, old_cat


def repair_sqlite_taxonomy(
    db_path: Path | None = None,
    *,
    batch_size: int = 10_000,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Re-derive `category`, `chronology_tier`, and `era_year` across all rows in `sefaria.sqlite`."""
    eff_db = DEFAULT_DB_PATH if db_path is None else Path(db_path)
    reg = get_works_registry()
    hrr._load_local_cache()
    with open_sqlite(eff_db) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(segments)").fetchall()}
        if "chronology_tier" not in cols:
            conn.execute("ALTER TABLE segments ADD COLUMN chronology_tier INTEGER")
        if "era_year" not in cols:
            conn.execute("ALTER TABLE segments ADD COLUMN era_year INTEGER")
        conn.commit()

        rows = conn.execute(
            "SELECT rowid, sefaria_ref, category, chronology_tier, era_year, book_he, author_he, intellectual_stream, stream_label_he FROM segments"
        ).fetchall()
        wd = ProgressWatchdog("repair_sqlite_taxonomy", total=len(rows), heartbeat_s=15.0, logger=log)
        updates: list[tuple[str, int, int | None, str, str, str, str, int]] = []
        cat_counts: Counter[str] = Counter()
        tier_counts: Counter[int] = Counter()
        mishnah_fixed = 0
        non_classical_demoted = 0
        tax_cache: dict[tuple[str, str], tuple[str, int, int | None, bool, str, str, str, str]] = {}

        for idx, (rowid, sref, old_cat, old_tier, old_yr, old_bhe, old_ahe, old_strm, old_slbl) in enumerate(rows, 1):
            if idx % 50_000 == 1:
                wd.start_item(f"row_{idx}")
            sref_s = str(sref or "")
            old_cat_s = str(old_cat or "")
            old_bhe_s = str(old_bhe or "")
            old_ahe_s = str(old_ahe or "")
            old_strm_s = str(old_strm or "")
            old_slbl_s = str(old_slbl or "")
            ck = _book_cache_key(sref_s, old_cat_s)
            cached = tax_cache.get(ck)
            if cached is None:
                new_cat = _map_raw_sql_category(sref_s, old_cat_s)
                new_tier, new_yr = chron.classify_witness_chronology(sref_s, new_cat)
                is_nc = bool(hrr.is_non_classical_ref(sref_s) or reg.is_non_classical_text(sref_s))
                if is_nc:
                    new_tier = chron.TIER_MODERN_OR_SELF
                    if new_yr is None or new_yr <= 1926:
                        new_yr = 1980
                w_ent = (
                    reg.lookup_sefaria(sref_s)
                    if sref_s.startswith(("Chidushei Agadot on ", "Chiddushei Agadot on "))
                    else None
                )
                reg_bhe = w_ent.sefer_he if w_ent is not None else ""
                reg_ahe = w_ent.author_he if w_ent is not None else ""
                reg_strm = w_ent.intellectual_stream if w_ent is not None else ""
                reg_slbl = reg.stream_labels_he.get(reg_strm, reg_strm) if reg_strm else ""
                cached = (new_cat, new_tier, new_yr, is_nc, reg_bhe, reg_ahe, reg_strm, reg_slbl)
                tax_cache[ck] = cached
            else:
                new_cat, new_tier, new_yr, is_nc, reg_bhe, reg_ahe, reg_strm, reg_slbl = cached
            new_bhe = reg_bhe or old_bhe_s
            new_ahe = reg_ahe or old_ahe_s
            new_strm = reg_strm or old_strm_s
            new_slbl = reg_slbl or old_slbl_s
            if is_nc:
                non_classical_demoted += 1
            if old_cat_s == "mishnah_tosefta" and new_cat != "mishnah_tosefta":
                mishnah_fixed += 1
            cat_counts[new_cat] += 1
            tier_counts[new_tier] += 1
            if (
                new_cat != old_cat_s
                or new_tier != old_tier
                or new_yr != old_yr
                or new_bhe != old_bhe_s
                or new_ahe != old_ahe_s
                or new_strm != old_strm_s
                or new_slbl != old_slbl_s
            ):
                updates.append((new_cat, new_tier, new_yr, new_bhe, new_ahe, new_strm, new_slbl, int(rowid)))
            if idx % 50_000 == 0 or idx == len(rows):
                wd.end_item(f"row_{idx}")

        blob_splits = 0
        if not dry_run:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for start in range(0, len(updates), batch_size):
                    conn.executemany(
                        "UPDATE segments SET category=?, chronology_tier=?, era_year=?, book_he=?, author_he=?, intellectual_stream=?, stream_label_he=? WHERE rowid=?",
                        updates[start : start + batch_size],
                    )
                blob_splits = _split_known_mega_blobs(conn)
                if updates or blob_splits:
                    bump_sqlite_corpus_epoch(conn)
                conn.commit()
            except sqlite3.Error:
                conn.rollback()
                raise

            ensure_sefaria_indexes(conn)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_segments_cat_tier ON segments(category, chronology_tier)")
            conn.commit()

        bad_mishnah = int(
            conn.execute(
                """
                SELECT COUNT(*) FROM segments
                WHERE category = 'mishnah_tosefta'
                  AND sefaria_ref NOT LIKE 'Mishnah %'
                  AND sefaria_ref NOT LIKE 'Tosefta %'
                  AND sefaria_ref NOT LIKE 'Pirkei Avot%'
                  AND sefaria_ref NOT LIKE 'Avot D''Rabbi Natan%'
                  AND sefaria_ref NOT LIKE 'Avot DeRabbi Natan%'
                  AND sefaria_ref NOT LIKE 'Tractate %'
                  AND sefaria_ref NOT LIKE 'Tamid %'
                """
            ).fetchone()[0]
        )

    return {
        "total_rows": len(rows),
        "updated_rows": len(updates),
        "mishnah_tosefta_fixed": mishnah_fixed,
        "remaining_non_tannaitic_mishnah": bad_mishnah,
        "non_classical_demoted": non_classical_demoted,
        "blob_segments_added": blob_splits,
        "tier_counts": dict(sorted(tier_counts.items())),
        "top_categories": cat_counts.most_common(12),
    }


def _split_known_mega_blobs(conn: sqlite3.Connection) -> int:
    """Split known whole-book container blobs (e.g., `Teshuvot haRashba`) into indexed chunks."""
    added = 0
    blob_rows = conn.execute(
        """
        SELECT sefaria_ref, sefaria_url, book_he, author_he, category,
               intellectual_stream, stream_label_he, he_text, he_ref, chronology_tier, era_year
        FROM segments
        WHERE sefaria_ref LIKE 'Teshuvot haRashba%' AND word_count > 5000
        """
    ).fetchall()
    for base_ref, url, book_he, author_he, cat, stream, stream_lbl, he_text, he_ref, tier, yr in blob_rows:
        txt = str(he_text or "").strip()
        if not txt:
            continue
        parts = [p.strip() for p in _RASHBA_SPLIT_RE.split(txt) if p and p.strip()]
        chunks: list[str] = []
        buf: list[str] = []
        buf_words = 0
        for part in parts:
            pw = len(part.split())
            if pw > 1400:
                words = part.split()
                for i in range(0, len(words), 900):
                    sub = " ".join(words[i : i + 900]).strip()
                    if sub:
                        chunks.append(sub)
                continue
            if buf and buf_words + pw > 1100:
                chunks.append(" ".join(buf))
                buf = [part]
                buf_words = pw
            else:
                buf.append(part)
                buf_words += pw
        if buf:
            chunks.append(" ".join(buf))
        if len(chunks) <= 1:
            continue

        for idx, ch_text in enumerate(chunks, 1):
            sub_ref = f"{base_ref}, Chunk {idx}"
            exists = conn.execute("SELECT 1 FROM segments WHERE sefaria_ref=?", (sub_ref,)).fetchone()
            if exists:
                continue
            cons = norm_search_consonants(ch_text)
            sh = _shingles_4gram(cons)
            wc = len(ch_text.split())
            sub_he_ref = str(he_ref or book_he)
            conn.execute(
                """
                INSERT OR REPLACE INTO segments
                (sefaria_ref, sefaria_url, book_he, author_he, category,
                 intellectual_stream, stream_label_he, he_text, he_consonants,
                 word_count, he_ref, chronology_tier, era_year)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_ref,
                    url,
                    book_he,
                    author_he,
                    cat,
                    stream,
                    stream_lbl,
                    ch_text,
                    cons,
                    wc,
                    sub_he_ref,
                    tier,
                    yr,
                ),
            )
            if not is_external_content_fts(conn, "segments_fts"):
                conn.execute("DELETE FROM segments_fts WHERE sefaria_ref=?", (sub_ref,))
                conn.execute(
                    "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES (?, ?, ?)",
                    (sub_ref, cons, sh),
                )
            conn.execute(
                "INSERT OR REPLACE INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?, ?)",
                (sub_ref, sub_he_ref),
            )
            added += 1
    return added


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Repair SQLite segment taxonomy and split container mega-blobs")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to sefaria.sqlite")
    ap.add_argument("--repair", action="store_true", help="Re-derive category/chronology_tier/era_year offline")
    ap.add_argument("--dry-run", action="store_true", help="Report taxonomy updates without mutating SQLite")
    args = ap.parse_args(argv)
    r_res = repair_sqlite_taxonomy(args.db, dry_run=bool(args.dry_run))
    log.info("SQLite taxonomy repair: %s", r_res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
