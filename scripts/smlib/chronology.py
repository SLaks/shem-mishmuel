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

import hebrew_ref_resolver as hrr  # noqa: E402
from smlib.io import bump_sqlite_corpus_epoch, open_sqlite  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402
from smlib.works_registry import get_works_registry  # noqa: E402

__all__ = [
    "TIER_TANAKH",
    "TIER_CHAZAL",
    "TIER_GEONIM_ZOHAR",
    "TIER_RISHONIM",
    "TIER_EARLY_ACHARONIM",
    "TIER_LATE_ACHARONIM",
    "TIER_MODERN_OR_SELF",
    "PRIMARY_CLASSICAL_MAX_TIER",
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

# Exact ref prefixes whose Sefaria SQLite `category` mislabels post-1500 works under
# `rishonim`, `mishnah_tosefta`, or `midrash_aggadah`, plus major Rishonim on Mishnah/Talmud
# when SQLite groups them under `mishnah_tosefta`.
_PREFIX_TIER_OVERRIDES: tuple[tuple[str, int, int], ...] = (
    # Late Acharonim / Chassidus (Tier 6)
    ("Arukh HaShulchan", TIER_LATE_ACHARONIM, 1908),
    ("Ohr Sameach", TIER_LATE_ACHARONIM, 1926),
    ("Meshech Chokhmah", TIER_LATE_ACHARONIM, 1926),
    ("Meshekh Chokhma", TIER_LATE_ACHARONIM, 1926),
    ("Keli Chemdah", TIER_LATE_ACHARONIM, 1926),
    ("Midrash Pinchas", TIER_LATE_ACHARONIM, 1796),
    ("Ben Yehoyada", TIER_LATE_ACHARONIM, 1909),
    ("Ben Ish Hai", TIER_LATE_ACHARONIM, 1909),
    ("Rashash", TIER_LATE_ACHARONIM, 1872),
    ("Haggahot Ya'avetz", TIER_LATE_ACHARONIM, 1776),
    ("Haamek Davar", TIER_LATE_ACHARONIM, 1893),
    ("Ha'amek Davar", TIER_LATE_ACHARONIM, 1893),
    ("Malbim", TIER_LATE_ACHARONIM, 1879),
    ("Nefesh HaChayim", TIER_LATE_ACHARONIM, 1821),
    ("Torah Temimah", TIER_LATE_ACHARONIM, 1941),
    ("Aderet Eliyahu", TIER_LATE_ACHARONIM, 1797),
    ("Beit HaLevi", TIER_LATE_ACHARONIM, 1892),
    ("Sha'agat Aryeh", TIER_LATE_ACHARONIM, 1785),
    ("Chatam Sofer", TIER_LATE_ACHARONIM, 1839),
    ("Ketav Sofer", TIER_LATE_ACHARONIM, 1871),
    ("Peri Megadim", TIER_LATE_ACHARONIM, 1792),
    ("HaKtav VeHaKabalah", TIER_LATE_ACHARONIM, 1865),
    ("Reshimot Shiurim", TIER_MODERN_OR_SELF, 1993),
    ("Mishnat Eretz Yisrael", TIER_MODERN_OR_SELF, 2005),
    ("Tosefta Kifshutah", TIER_MODERN_OR_SELF, 1983),
    # Early Acharonim (Tier 5)
    ("Shulchan Arukh", TIER_EARLY_ACHARONIM, 1575),
    ("Shulchan Aruch", TIER_EARLY_ACHARONIM, 1575),
    ("Beit Yosef", TIER_EARLY_ACHARONIM, 1575),
    ("Turei Zahav", TIER_EARLY_ACHARONIM, 1667),
    ("Siftei Kohen", TIER_EARLY_ACHARONIM, 1662),
    ("Magen Avraham", TIER_EARLY_ACHARONIM, 1682),
    ("Bach", TIER_EARLY_ACHARONIM, 1640),
    ("Bayit Chadash", TIER_EARLY_ACHARONIM, 1640),
    ("Derishah", TIER_EARLY_ACHARONIM, 1614),
    ("Alshich", TIER_EARLY_ACHARONIM, 1593),
    ("Alshekh", TIER_EARLY_ACHARONIM, 1593),
    ("Torat Moshe", TIER_EARLY_ACHARONIM, 1593),
    ("Kli Yakar", TIER_EARLY_ACHARONIM, 1619),
    ("Or HaChaim", TIER_EARLY_ACHARONIM, 1743),
    ("Ohr HaChaim", TIER_EARLY_ACHARONIM, 1743),
    ("Siftei Chakhamim", TIER_EARLY_ACHARONIM, 1718),
    ("Metzudat David", TIER_EARLY_ACHARONIM, 1769),
    ("Metzudat Zion", TIER_EARLY_ACHARONIM, 1769),
    ("Metzudat Tzion", TIER_EARLY_ACHARONIM, 1769),
    ("Maharsha", TIER_EARLY_ACHARONIM, 1631),
    ("Chiddushei Halachot", TIER_EARLY_ACHARONIM, 1631),
    ("Chiddushei Halakhot", TIER_EARLY_ACHARONIM, 1631),
    ("Chidushei Halachot", TIER_EARLY_ACHARONIM, 1631),
    ("Chiddushei Aggadot", TIER_EARLY_ACHARONIM, 1631),
    ("Chidushei Aggadot", TIER_EARLY_ACHARONIM, 1631),
    ("Mizrachi", TIER_EARLY_ACHARONIM, 1526),
    ("Ein Yaakov", TIER_EARLY_ACHARONIM, 1516),
    ("Iyun Yaakov", TIER_EARLY_ACHARONIM, 1733),
    ("Etz Yosef", TIER_LATE_ACHARONIM, 1867),
    ("Anaf Yosef", TIER_LATE_ACHARONIM, 1867),
    ("Matnot Kehunah", TIER_EARLY_ACHARONIM, 1600),
    ("Mesillat Yesharim", TIER_EARLY_ACHARONIM, 1746),
    ("Derekh Hashem", TIER_EARLY_ACHARONIM, 1746),
    ("Da'at Tevunot", TIER_EARLY_ACHARONIM, 1746),
    ("Pnei Yehoshua", TIER_EARLY_ACHARONIM, 1756),
    ("Pri Etz Chaim", TIER_EARLY_ACHARONIM, 1620),
    ("Etz Chaim", TIER_EARLY_ACHARONIM, 1620),
    ("Sha'ar ", TIER_EARLY_ACHARONIM, 1620),
    ("Shaar ", TIER_EARLY_ACHARONIM, 1620),
    ("Sefer HaLikkutim", TIER_EARLY_ACHARONIM, 1620),
    ("Pardes Rimmonim", TIER_EARLY_ACHARONIM, 1570),
    ("Pardes Rimonim", TIER_EARLY_ACHARONIM, 1570),
    ("Tomer Devorah", TIER_EARLY_ACHARONIM, 1570),
    ("Reshit Chokhmah", TIER_EARLY_ACHARONIM, 1587),
    ("Reishit Chokhmah", TIER_EARLY_ACHARONIM, 1587),
    ("Megalleh Amukkot", TIER_EARLY_ACHARONIM, 1633),
    ("Megaleh Amukot", TIER_EARLY_ACHARONIM, 1633),
    ("Taalumot Chokhmah", TIER_EARLY_ACHARONIM, 1630),
    ("Ta'alumot Chokhmah", TIER_EARLY_ACHARONIM, 1630),
    ("Chomat Anakh", TIER_LATE_ACHARONIM, 1806),
    ("Har HaMoriyah", TIER_LATE_ACHARONIM, 1850),
    ("Yekhahen Pe'er", TIER_LATE_ACHARONIM, 1850),
    ("Ohr HaChammah", TIER_EARLY_ACHARONIM, 1643),
    ("Or HaChamah", TIER_EARLY_ACHARONIM, 1643),
    ("Mikdash Melech", TIER_LATE_ACHARONIM, 1755),
    ("Matok MiDvash", TIER_MODERN_OR_SELF, 1995),
    ("Nitzotzei Zohar", TIER_LATE_ACHARONIM, 1806),
    ("Yefe Toar", TIER_EARLY_ACHARONIM, 1597),
    ("Maharzu", TIER_LATE_ACHARONIM, 1850),
    ("Avraham Yagel", TIER_EARLY_ACHARONIM, 1623),
    ("Peri Tzadik", TIER_LATE_ACHARONIM, 1900),
    ("Sefat Emet", TIER_LATE_ACHARONIM, 1905),
    ("Tzidkath HaTzadik", TIER_LATE_ACHARONIM, 1900),
    ("Tzidkat HaTzadik", TIER_LATE_ACHARONIM, 1900),
    ("Hegyonot El Ami", TIER_MODERN_OR_SELF, 1980),
    ("Hegyonot El Ammi", TIER_MODERN_OR_SELF, 1980),
    # Classical Rishonim (Tier 4)
    ("Rashi on ", TIER_RISHONIM, 1105),
    ("Tosafot on ", TIER_RISHONIM, 1300),
    ("Piskei Tosafot", TIER_RISHONIM, 1320),
    ("Ramban on ", TIER_RISHONIM, 1270),
    ("Chiddushei HaRamban", TIER_RISHONIM, 1270),
    ("Hasagot HaRamban", TIER_RISHONIM, 1270),
    ("Rashbam on ", TIER_RISHONIM, 1158),
    ("Ibn Ezra on ", TIER_RISHONIM, 1167),
    ("Radak on ", TIER_RISHONIM, 1235),
    ("Sforno on ", TIER_RISHONIM, 1550),
    ("Rabbeinu Bahya", TIER_RISHONIM, 1340),
    ("Ba'al HaTurim", TIER_RISHONIM, 1343),
    ("Baal HaTurim", TIER_RISHONIM, 1343),
    ("Daat Zekenim", TIER_RISHONIM, 1300),
    ("Chizkuni", TIER_RISHONIM, 1290),
    ("Bekhor Shor", TIER_RISHONIM, 1190),
    ("Mishneh Torah", TIER_RISHONIM, 1204),
    ("Guide for the Perplexed", TIER_RISHONIM, 1204),
    ("Rambam on Mishnah", TIER_RISHONIM, 1204),
    ("Hasagot HaRa'avad", TIER_RISHONIM, 1198),
    ("Tur,", TIER_RISHONIM, 1343),
    ("Sefer HaChinukh", TIER_RISHONIM, 1300),
    ("Sefer Mitzvot Gadol", TIER_RISHONIM, 1260),
    ("Sefer HaIttur", TIER_RISHONIM, 1190),
    ("Kuzari", TIER_RISHONIM, 1141),
    ("Duties of the Heart", TIER_RISHONIM, 1080),
    ("Chovot HaLevavot", TIER_RISHONIM, 1080),
    ("Sefer HaIkkarim", TIER_RISHONIM, 1444),
    ("Akeidat Yitzchak", TIER_RISHONIM, 1494),
    ("Ran on ", TIER_RISHONIM, 1376),
    ("Derashot HaRan", TIER_RISHONIM, 1376),
    ("Chiddushei HaRan", TIER_RISHONIM, 1376),
    ("Chiddushei HaRashba", TIER_RISHONIM, 1310),
    ("Rashba on ", TIER_RISHONIM, 1310),
    ("Teshuvot HaRashba", TIER_RISHONIM, 1310),
    ("Ritva on ", TIER_RISHONIM, 1320),
    ("Chiddushei HaRitva", TIER_RISHONIM, 1320),
    ("Meiri on ", TIER_RISHONIM, 1315),
    ("Rabbeinu Gershom", TIER_RISHONIM, 1028),
    ("Yad Ramah", TIER_RISHONIM, 1244),
    ("Menorat HaMaor", TIER_RISHONIM, 1380),
    ("Abudarham", TIER_RISHONIM, 1340),
    ("Milchemet Hashem", TIER_RISHONIM, 1344),
    ("Milchamot Hashem", TIER_RISHONIM, 1344),
    ("Ralbag", TIER_RISHONIM, 1344),
    ("Recanati on ", TIER_RISHONIM, 1310),
    ("Tzror HaMor", TIER_RISHONIM, 1508),
    ("Abarbanel", TIER_RISHONIM, 1508),
    ("Sha'arei Orah", TIER_RISHONIM, 1305),
    ("Shaarei Orah", TIER_RISHONIM, 1305),
    ("Siddur ", TIER_RISHONIM, 1200),
    ("Machzor Vitry", TIER_RISHONIM, 1105),
    ("Pesach Haggadah", TIER_RISHONIM, 1000),
    ("Machzor ", TIER_RISHONIM, 1200),
    ("Ma'oz Tzur", TIER_RISHONIM, 1250),
    ("Maoz Tzur", TIER_RISHONIM, 1250),
    # Geonim / Early Midrashic Compilations (Tier 3)
    ("Halakhot Gedolot", TIER_GEONIM_ZOHAR, 825),
    ("Pirkei DeRabbi Eliezer", TIER_GEONIM_ZOHAR, 800),
    ("Zohar Chadash", TIER_GEONIM_ZOHAR, 1290),
    ("Tikkunei Zohar", TIER_GEONIM_ZOHAR, 1300),
    ("Zohar", TIER_GEONIM_ZOHAR, 1290),
    ("Sefer Yetzirah", TIER_GEONIM_ZOHAR, 600),
    # Targum / Chazal (Tier 2)
    ("Onkelos ", TIER_CHAZAL, 300),
    ("Targum ", TIER_CHAZAL, 450),
    ("Mishnah ", TIER_CHAZAL, 220),
    ("Tosefta ", TIER_CHAZAL, 250),
    ("Pirkei Avot", TIER_CHAZAL, 220),
    ("Avot DeRabbi Natan", TIER_CHAZAL, 300),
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
    if sref and hrr.is_non_classical_ref(sref):
        return TIER_MODERN_OR_SELF, 1980

    # 1. Exact ref-prefix table (overrides mislabeled SQLite buckets such as `mishnah_tosefta` or `rishonim`)
    for pref, tier, yr in _PREFIX_TIER_OVERRIDES:
        if sref.startswith(pref):
            return tier, yr

    # 2. WorksRegistry exact single-work chronology
    reg = get_works_registry()
    w_ent = reg.lookup_sefaria(sref)
    if w_ent is not None and w_ent.work_id not in _UMBRELLA_WORK_IDS:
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
        if cand_cat == "mishnah_tosefta" and not sref.startswith(("Mishnah ", "Tosefta ", "Pirkei Avot", "Avot")):
            # Non-Mishnah/Tosefta row stored inside SQLite's `mishnah_tosefta` bucket: treat conservatively as Tier 5.
            return TIER_EARLY_ACHARONIM, 1700
        return TIER_CHAZAL, 400
    if cand_cat == "midrash_aggadah":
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


def migrate_sqlite_chronology(db_path: Path = DEFAULT_SQLITE_PATH, *, batch_size: int = 10000) -> dict[str, Any]:
    """Idempotently add and backfill `chronology_tier` and `era_year` columns on `segments`."""
    with open_sqlite(db_path) as conn:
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
