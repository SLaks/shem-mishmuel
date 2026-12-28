"""Chronological Witness Tiering & SQLite Metadata Backfill (`scripts/smlib/chronology.py`).

Pure Python stdlib (beyond sibling `scripts/` reference modules). Derives historical
era tiers and approximate composition/death years from `smlib.works_registry`,
`hebrew_ref_resolver`, `hebrew_ref_data.BOOK_ORDER_META`, and Sefaria taxonomy paths.

Canonical `chronology_tier` scale:
  1 = Tanakh
  2 = Chazal (Mishnah, Tosefta, Bavli, Yerushalmi, Classical Midrash, Targum)
  3 = Geonim & Classical Zohar
  4 = Rishonim (<= 1500) & Liturgy
  5 = Early Acharonim (1501..1750; Maharal, Shulchan Arukh, Ari, Alshich, Maharsha, Or HaChaim)
  6 = Late Acharonim & Chassidus (1751..1926; Vilna Gaon, Chassidic masters, Meshekh Chokhmah)
  7 = Shem MiShmuel / Modern / Unclassified
"""

from __future__ import annotations

import argparse
from functools import lru_cache
from pathlib import Path
import sqlite3
import sys
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr
from smlib.io import bump_sqlite_corpus_epoch, open_sqlite
from smlib.logging_utils import get_logger
from smlib.works_registry import get_works_registry, is_boundary_prefix_match

__all__ = [
    "TIER_TANAKH",
    "TIER_CHAZAL",
    "TIER_GEONIM_ZOHAR",
    "TIER_RISHONIM",
    "TIER_EARLY_ACHARONIM",
    "TIER_LATE_ACHARONIM",
    "TIER_MODERN_OR_SELF",
    "PRIMARY_CLASSICAL_MAX_TIER",
    "clear_chronology_cache",
    "classify_witness_chronology",
    "is_primary_classical_witness",
    "is_chronologically_eligible_upgrade",
    "migrate_sqlite_chronology",
]

log = get_logger("smlib.chronology")

TIER_TANAKH = 1
TIER_CHAZAL = 2
TIER_GEONIM_ZOHAR = 3
TIER_RISHONIM = 4
TIER_EARLY_ACHARONIM = 5
TIER_LATE_ACHARONIM = 6
TIER_MODERN_OR_SELF = 7
PRIMARY_CLASSICAL_MAX_TIER = TIER_RISHONIM

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"

# Umbrella multi-era group entries in works_registry.json whose `author_death_year`
# reflects the latest work in the group rather than individual classical Rishonim.
_UMBRELLA_WORK_IDS = frozenset({"parshanut_aggadah_works", "lomdus_halacha_works", "mussar_machshavah"})

# Medieval midrashic anthologies (11th-13th century) that compile earlier Chazal sources:
# classified as TIER_RISHONIM (4) so primary Chazal witnesses (Midrash Rabbah, Talmud) supersede unattributed anthology hits.
_MEDIEVAL_MIDRASH_ANTHOLOGY_PREFIXES: tuple[str, ...] = ("Yalkut Shimoni",)

# Primary Chazal Midrash collections whose Sefaria titles legitimately contain `" on "`.
_CLASSICAL_MIDRASH_ON_PREFIXES: tuple[str, ...] = ("Midrash Tannaim on ", "Sifrei Aggadah on ")
# Modern academic footnote streams mis-bucketed under classical Sefaria categories.
_ACADEMIC_FOOTNOTE_PREFIXES: tuple[str, ...] = ("Notes and Corrections on ", "Buber footnotes on ", "Footnotes on ")
# Classical Rishonim commentaries on Midrash/Tanakh whose SQLite bucket may be `midrash_*`.
_RISHON_ON_PREFIXES: tuple[str, ...] = ("Rabbeinu Chananel on ", "Ra'avad on ")
# Late Acharonim commentaries on Midrash/Seder Olam whose SQLite bucket is `midrash_aggadah`.
_LATE_ACHARON_ON_PREFIXES: tuple[str, ...] = (
    "Perush Maharzu on ",
    "Chiddushei HaRadal on ",
    "Chidushei HaRadal on ",
    "Beur HaRadal on ",
    "Harchev Davar on ",
    "Vilna Gaon on ",
    "Yaakov Emden on ",
    "Par Echad on ",
    "Meir Ayin on ",
)

# Exact ref prefixes whose Sefaria SQLite `category` mislabels post-1500 works under
# `rishonim`, `mishnah_tosefta`, or `midrash_aggadah`, plus major Rishonim on Mishnah/Talmud
# when SQLite groups them under `mishnah_tosefta`.
_PREFIX_TIER_OVERRIDES: tuple[tuple[str, int, int | None], ...] = tuple(
    get_works_registry().get_chronology_prefix_overrides()
)


def _tier_for_year(year: int) -> int:
    if year <= 0:
        return TIER_TANAKH
    if year <= 550:
        return TIER_CHAZAL
    if year <= 1000:
        return TIER_GEONIM_ZOHAR
    if year <= 1510:
        return TIER_RISHONIM
    if year <= 1750:
        return TIER_EARLY_ACHARONIM
    if year <= 1926:
        return TIER_LATE_ACHARONIM
    return TIER_MODERN_OR_SELF


def clear_chronology_cache() -> None:
    """Clear LRU cache and refresh derived prefix overrides from `WorksRegistry`."""
    global _PREFIX_TIER_OVERRIDES
    classify_witness_chronology.cache_clear()
    _PREFIX_TIER_OVERRIDES = tuple(get_works_registry().get_chronology_prefix_overrides())


@lru_cache(maxsize=8192)
def classify_witness_chronology(sefaria_ref: str, sql_category: str = "") -> tuple[int, int | None]:
    """Return `(chronology_tier, approx_era_year)` for a Sefaria ref and optional SQL category.

    Combines:
      1. Explicit Sefaria taxonomy paths (`Tanakh/Acharonim`, `Musar/Acharonim`, `acharonim_chassidus`),
      2. Individual work metadata from `smlib.works_registry` (`author_death_year` / `published_year`),
      3. Longest-prefix chronological overrides resolving mislabeled SQLite rows,
      4. Canonical corpus bucket from `hebrew_ref_resolver.citation_category_for_ref()`.
    """
    sref = (sefaria_ref or "").strip()
    low_sql = (sql_category or "").strip().lower()

    if sref.startswith("Shem MiShmuel") or low_sql == "shem_mishmuel":
        return TIER_MODERN_OR_SELF, 1926

    if any(is_boundary_prefix_match(sref, pref) for pref in _MEDIEVAL_MIDRASH_ANTHOLOGY_PREFIXES):
        return TIER_RISHONIM, 1260

    # 1. Exact boundary-checked ref-prefix table (overrides mislabeled SQLite buckets and preserves exact death years)
    for pref, tier, yr in _PREFIX_TIER_OVERRIDES:
        if is_boundary_prefix_match(sref, pref):
            return tier, yr

    if sref.startswith(_ACADEMIC_FOOTNOTE_PREFIXES):
        return TIER_LATE_ACHARONIM, 1906
    if sref.startswith(_RISHON_ON_PREFIXES):
        return TIER_RISHONIM, 1150
    if sref.startswith(_LATE_ACHARON_ON_PREFIXES):
        return TIER_LATE_ACHARONIM, 1850
    if sref.startswith("Midrash Shmuel on "):
        return TIER_EARLY_ACHARONIM, 1602

    reg = get_works_registry()
    if sref and (hrr.is_non_classical_ref(sref) or reg.is_non_classical_text(sref)):
        return TIER_MODERN_OR_SELF, 1980

    # 2. WorksRegistry exact single-work chronology
    w_ent = reg.lookup_sefaria(sref)
    if w_ent is not None and not w_ent.is_umbrella and w_ent.work_id not in _UMBRELLA_WORK_IDS:
        if w_ent.chronology_tier is not None:
            yr_opt = w_ent.effective_era_year()
            return int(w_ent.chronology_tier), yr_opt
        years = [y for y in (w_ent.author_death_year, w_ent.published_year) if y is not None]
        if years:
            yr = min(years)
            return _tier_for_year(yr), yr

    # 3. Explicit Sefaria taxonomy path signals from SQLite
    if "acharonim" in low_sql or "chassidus" in low_sql or low_sql == "maharal":
        if "maharal" in low_sql:
            return TIER_EARLY_ACHARONIM, 1609
        if "chassid" in low_sql:
            return TIER_LATE_ACHARONIM, 1850
        return TIER_LATE_ACHARONIM, 1800
    if "other kabbalah" in low_sql:
        return TIER_EARLY_ACHARONIM, 1600
    if "musar/rishonim" in low_sql or "tanakh/rishonim" in low_sql:
        return TIER_RISHONIM, 1300
    if "kabbalah/zohar" in low_sql:
        return TIER_GEONIM_ZOHAR, 1290

    # 4. Fallback to canonical corpus category via hebrew_ref_resolver
    cand_cat = hrr.citation_category_for_ref(sref, sql_category)
    if cand_cat == "tanach":
        return TIER_TANAKH, -400
    if cand_cat in ("bavli", "yerushalmi", "mishnah_tosefta", "midrash_halacha"):
        if " on " in sref and not sref.startswith(_CLASSICAL_MIDRASH_ON_PREFIXES):
            _, _, _, ord_n = hrr.resolve_book_meta(sref, "")
            if 0 < ord_n < 12:
                return TIER_RISHONIM, 1300
            return TIER_EARLY_ACHARONIM, 1700
        if cand_cat == "mishnah_tosefta" and not hrr.is_canonical_mishnah_tosefta_ref(sref):
            # Non-Mishnah/Tosefta row stored inside SQLite's `mishnah_tosefta` bucket: treat conservatively as Tier 5.
            return TIER_EARLY_ACHARONIM, 1700
        return TIER_CHAZAL, 400
    if " on pesach haggadah" in sref.lower() or sref.startswith("Midrash BeChiddush"):
        return TIER_EARLY_ACHARONIM, 1740
    if cand_cat == "midrash_aggadah":
        if " on " in sref and not sref.startswith(_CLASSICAL_MIDRASH_ON_PREFIXES):
            _, _, _, ord_n = hrr.resolve_book_meta(sref, "")
            if 0 < ord_n < 12:
                return TIER_RISHONIM, 1300
            return TIER_EARLY_ACHARONIM, 1700
        return TIER_CHAZAL, 500
    if cand_cat == "zohar_kabbalah":
        if sref.startswith(("Zohar", "Tikkunei Zohar", "Sefer Yetzirah")):
            return TIER_GEONIM_ZOHAR, 1290
        return TIER_EARLY_ACHARONIM, 1600
    if cand_cat == "maharal":
        return TIER_EARLY_ACHARONIM, 1609
    if cand_cat == "rishonim":
        # Check if BOOK_ORDER_META assigns an Acharon order >= 12
        _, _, _, ord_n = hrr.resolve_book_meta(sref, sql_category)
        if ord_n >= 12 and ord_n < 999:
            return TIER_EARLY_ACHARONIM, 1650
        return TIER_RISHONIM, 1300
    if cand_cat in ("acharonim_chassidus", "chassidus_acharonim"):
        return TIER_LATE_ACHARONIM, 1850
    return TIER_MODERN_OR_SELF, None


def is_primary_classical_witness(sefaria_ref: str, sql_category: str = "", cand_cat: str = "") -> bool:
    """True for primary Classical strata (Tanakh, Chazal, Zohar) and Classical Rishonim (`tier <= 4`)."""
    eff_cat = sql_category or cand_cat
    tier, _ = classify_witness_chronology(sefaria_ref, eff_cat)
    return tier <= PRIMARY_CLASSICAL_MAX_TIER


def is_chronologically_eligible_upgrade(
    cur_ref: str,
    cur_sql_category: str,
    cand_ref: str,
    cand_sql_category: str,
) -> bool:
    """Return True if `cand_ref` is an eligible (same-or-earlier stratum or primary Rishon) witness upgrade."""
    cand_tier, _ = classify_witness_chronology(cand_ref, cand_sql_category)
    if cand_tier > PRIMARY_CLASSICAL_MAX_TIER:
        return False
    cur_tier, _ = classify_witness_chronology(cur_ref, cur_sql_category)
    return cand_tier <= max(cur_tier, PRIMARY_CLASSICAL_MAX_TIER)


def migrate_sqlite_chronology(db_path: Path | None = None, *, batch_size: int = 10000) -> dict[str, Any]:
    """Idempotently add and backfill `chronology_tier` and `era_year` columns on `segments`."""
    eff_db = DEFAULT_SQLITE_PATH if db_path is None else db_path
    with open_sqlite(eff_db) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(segments)").fetchall()}
        if "chronology_tier" not in cols:
            conn.execute("ALTER TABLE segments ADD COLUMN chronology_tier INTEGER")
        if "era_year" not in cols:
            conn.execute("ALTER TABLE segments ADD COLUMN era_year INTEGER")
        conn.commit()

        rows = conn.execute("SELECT rowid, sefaria_ref, category FROM segments").fetchall()
        updates: list[tuple[int, int | None, int]] = []
        tier_counts: dict[int, int] = {}
        for rowid, sref, cat in rows:
            tier, yr = classify_witness_chronology(sref or "", cat or "")
            updates.append((tier, yr, int(rowid)))
            tier_counts[tier] = tier_counts.get(tier, 0) + 1

        conn.execute("BEGIN IMMEDIATE")
        try:
            for start in range(0, len(updates), batch_size):
                conn.executemany(
                    "UPDATE segments SET chronology_tier=?, era_year=? WHERE rowid=?",
                    updates[start : start + batch_size],
                )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_segments_chronology_tier ON segments(chronology_tier)")
            if updates:
                bump_sqlite_corpus_epoch(conn)
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            raise

    return {"updated_rows": len(updates), "tier_counts": dict(sorted(tier_counts.items()))}


def main() -> int:
    ap = argparse.ArgumentParser(description="Witness chronology tiering and Sefaria SQLite migration")
    ap.add_argument(
        "--migrate-sqlite", action="store_true", help="Populate chronology_tier and era_year in sefaria.sqlite"
    )
    ap.add_argument("--db", default=str(DEFAULT_SQLITE_PATH), help="Path to sefaria.sqlite")
    args = ap.parse_args()
    if args.migrate_sqlite:
        res = migrate_sqlite_chronology(Path(args.db))
        print(f"Migrated {res['updated_rows']:,} SQLite rows -> tier counts: {res['tier_counts']}")
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
