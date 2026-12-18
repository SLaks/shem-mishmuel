"""Canonical Sefaria-chapter -> Hebrew-year mapping for Sefat Emet and Shem MiShmuel.

In printed editions and Torah scholarship, pieces of *Sefat Emet* (on Torah/Moadim)
and *Shem MiShmuel* are always cited by their Hebrew year (recorded at the beginning
of each Sefaria section), never by Sefaria's arbitrary sequential chapter/segment index.

This module loads the precomputed static table `scripts/smlib/year_ref_map.json`
(1,785 dated Sefat Emet chapters + 838 dated Shem MiShmuel chapters across all 67
dated sections) so `resolve_hebrew_ref` and `validate_display_ref_completeness` work
deterministically offline (including in CI where `local_db/sefaria.sqlite` is absent).
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from smlib.hebrew_text import clean_html
from smlib.io import atomic_write_json, fast_loads, open_sqlite

__all__ = [
    "YEAR_REF_MAP_PATH",
    "build_year_ref_map",
    "has_hebrew_year",
    "is_year_indexed_ref",
    "load_year_ref_map",
    "lookup_year_he",
    "normalize_sefat_emet_year_header",
]

YEAR_REF_MAP_PATH = Path(__file__).resolve().parent / "year_ref_map.json"
DEFAULT_SEFAT_EMET_EXPORT = (
    Path(__file__).resolve().parent.parent.parent
    / "local_db"
    / "sefaria_raw"
    / "export"
    / "works"
    / "Sefat_Emet_6b3abb635f.json"
)
DEFAULT_SQLITE_PATH = Path(__file__).resolve().parent.parent.parent / "local_db" / "sefaria.sqlite"

# Matches Sefat Emet (5631-5665: תרל"א..תרס"ה) and Shem MiShmuel (5670-5686: תר"ע..תרפ"ו) Hebrew years.
_HEBREW_YEAR_TOKEN_RE = re.compile(r'תר(?:["״\'][למםנסןעפף]|[למנסעפ]["״\'][א-ט])')

# Matches Sefaria refs of the form "<prefix> <chapter>(:<seg>...)?", e.g.:
#   "Sefat Emet, Genesis, For Chanuka 25:6"
#   "Shem MiShmuel, Chanukah 15"
#   "Shem MiShmuel, Vayeshev 1:6-7"
_YEAR_WORK_REF_RE = re.compile(
    r"^((?:Sefat Emet|Shem MiShmuel),\s+.+?)\s+(\d+)(?::\d+(?:\s*[-–]\s*\d+(?::\d+)?)?)?(?:\s*[-–]\s*\d+(?::\d+)?)?$"
)


def has_hebrew_year(text: str) -> bool:
    """Return True if `text` contains a Hebrew year token (תרל"א..תרפ"ו)."""
    return bool(_HEBREW_YEAR_TOKEN_RE.search(text or ""))


def _canon_year_token(tok: str) -> str:
    """Normalize a single Hebrew year token to ASCII gershayim and medial forms (`תר"מ`, `תר"נ`, `תר"פ`)."""
    t = tok.replace("״", '"').replace("'", '"')
    return {'תר"ם': 'תר"מ', 'תר"ן': 'תר"נ', 'תר"ף': 'תר"פ'}.get(t, t)


def normalize_sefat_emet_year_header(raw_seg1: str) -> str:
    """Extract and normalize the Hebrew year (or multi-year range) from a Sefat Emet `:1` header."""
    cleaned = clean_html(raw_seg1 or "").strip()
    if not cleaned:
        return ""
    tokens = [_canon_year_token(m.group(0)) for m in _HEBREW_YEAR_TOKEN_RE.finditer(cleaned)]
    if not tokens:
        return ""
    if len(tokens) == 1:
        return tokens[0]
    # Preserve explicit "ו" conjunction (e.g. 'תרנ"ד ותרנ"ו')
    if len(tokens) == 2 and f"ו{tokens[1]}" in cleaned.replace("״", '"'):
        return f"{tokens[0]} ו{tokens[1]}"
    # Contiguous or listed ranges joined with typographic en-dash (e.g. 'תרמ"ב–תרמ"ג')
    return "–".join(tokens)


@lru_cache(maxsize=4)
def load_year_ref_map(map_path: Path | None = None) -> dict[str, dict[str, str]]:
    """Load the static `{sefaria_prefix: {chapter_str: year_he}}` map."""
    path = YEAR_REF_MAP_PATH if map_path is None else map_path
    if not path.is_file():
        return {}
    data = fast_loads(path.read_bytes())
    if not isinstance(data, dict):
        return {}
    return {
        str(prefix): {str(ch): str(yr) for ch, yr in chapters.items()}
        for prefix, chapters in data.items()
        if isinstance(chapters, dict)
    }


def lookup_year_he(sefaria_ref: str, *, map_path: Path | None = None) -> str | None:
    """Return the Hebrew year string for a Sefat Emet or Shem MiShmuel Sefaria ref, or None."""
    sref = (sefaria_ref or "").strip()
    if not sref.startswith(("Sefat Emet, ", "Shem MiShmuel, ")):
        return None
    m = _YEAR_WORK_REF_RE.match(sref)
    if not m:
        return None
    prefix, chapter_str = m.group(1).strip(), m.group(2)
    year_map = load_year_ref_map(map_path) if map_path is not None else load_year_ref_map()
    chapters = year_map.get(prefix)
    if not chapters:
        return None
    return chapters.get(chapter_str)


def is_year_indexed_ref(sefaria_ref: str, *, map_path: Path | None = None) -> bool:
    """Return True if `sefaria_ref` maps to a dated Sefat Emet or Shem MiShmuel section."""
    return lookup_year_he(sefaria_ref, map_path=map_path) is not None


def build_year_ref_map(
    *,
    sefat_emet_export_path: Path | None = None,
    sqlite_path: Path | None = None,
    out_path: Path | None = None,
) -> dict[str, dict[str, str]]:
    """Build and optionally persist `{sefaria_prefix: {chapter_str: year_he}}` from local sources."""
    se_path = DEFAULT_SEFAT_EMET_EXPORT if sefat_emet_export_path is None else sefat_emet_export_path
    db_path = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    result: dict[str, dict[str, str]] = {}

    if se_path.is_file():
        se_data = fast_loads(se_path.read_bytes())
        text_tree = se_data.get("merged", {}).get("text", {})
        if isinstance(text_tree, dict):
            for book, parshiyos in text_tree.items():
                if not isinstance(parshiyos, dict):
                    continue
                for parsha, chapters in parshiyos.items():
                    if not isinstance(chapters, list):
                        continue
                    prefix = f"Sefat Emet, {book}, {parsha}"
                    ch_map: dict[str, str] = {}
                    for idx, ch in enumerate(chapters, 1):
                        seg1 = str(ch[0] or "") if isinstance(ch, list) and ch else (ch if isinstance(ch, str) else "")
                        yr = normalize_sefat_emet_year_header(seg1)
                        if yr:
                            ch_map[str(idx)] = yr
                    if ch_map:
                        result[prefix] = ch_map

    if db_path.is_file():
        with open_sqlite(db_path, readonly=True) as conn:
            rows = conn.execute(
                "SELECT unit_ref, section_id, chapter, year_he FROM shem_mishmuel_corpus ORDER BY unit_ref"
            ).fetchall()
        for unit_ref, section_id, chapter, year_he in rows:
            if section_id == "introduction" or not year_he:
                continue
            prefix = str(unit_ref).rsplit(" ", 1)[0].strip()
            yr_clean = _canon_year_token(str(year_he).strip())
            if prefix.startswith("Shem MiShmuel, ") and yr_clean:
                result.setdefault(prefix, {})[str(int(chapter))] = yr_clean

    sorted_result = {k: dict(sorted(v.items(), key=lambda kv: int(kv[0]))) for k, v in sorted(result.items())}
    if out_path is not None:
        atomic_write_json(out_path, sorted_result)
        load_year_ref_map.cache_clear()
    return sorted_result


if __name__ == "__main__":
    built = build_year_ref_map(out_path=YEAR_REF_MAP_PATH)
    total_chapters = sum(len(v) for v in built.values())
    print(f"Wrote {YEAR_REF_MAP_PATH} ({len(built)} prefixes, {total_chapters} chapters)")
