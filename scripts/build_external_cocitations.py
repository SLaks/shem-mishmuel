#!/usr/bin/env python3
"""
Build Structural Headers, Multi-Provider Deduplication Metadata (`external_segments_meta`),
and External Co-Citation Edges (`external_cocitations`) in `local_db/sefaria.sqlite`.

Provider precedence (strictly enforced):
  sefaria > otzaria > wikisource_he > jewishbooks > alhatorah > opensiddur > benyehuda > chabadlibrary > daat > tashma > hebrewbooks > curated_print > dicta_library

100% Python stdlib so offline SQLite enrichment runs anywhere cleanly.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr  # noqa: E402
from smlib.hebrew_text import DIACRITICS_RE  # noqa: E402

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

PROVIDER_RANK: dict[str, int] = {
    "sefaria": 0,
    "otzaria": 1,
    "wikisource_he": 2,
    "jewishbooks": 3,
    "alhatorah": 4,
    "opensiddur": 5,
    "benyehuda": 6,
    "chabadlibrary": 7,
    "daat": 8,
    "tashma": 9,
    "hebrewbooks": 10,
    "curated_print": 11,
    "dicta_library": 12,
}

_NIKUD_RE = DIACRITICS_RE
_WORK_CLEAN_RE = re.compile(r"[\"'״׳()\[\],.:;\-]+")

# Header prefix patterns in Otzaria / Dicta / Wikisource Sefarim chunks
_SIMAN_HEADER_RE = re.compile(
    r"^(?:<b>)?((?:סימן|סי['׳]|פרשת|דרוש|שער(?:\s+ה)?|חלק|מאמר|הלכות|סעיף|פרק|מזמור|אות|במאמר|ענין)\s+"
    r"[\u05D0-\u05EA\"״'׳\s\-]{1,32})(?:</b>)?(?:\s*[:.\-\n]|$)"
)

_GEM_ONES = {"א": 1, "ב": 2, "ג": 3, "ד": 4, "ה": 5, "ו": 6, "ז": 7, "ח": 8, "ט": 9}
_GEM_TENS = {"י": 10, "כ": 20, "ך": 20, "ל": 30, "מ": 40, "ם": 40, "נ": 50, "ן": 50, "ס": 60, "ע": 70, "פ": 80, "ף": 80, "צ": 90, "ץ": 90}
_GEM_HUNDREDS = {"ק": 100, "ר": 200, "ש": 300, "ת": 400}


def hebrew_gematria_to_int(tok: str) -> int | None:
    s = re.sub(r"[^א-ת]", "", tok or "")
    if not s:
        return None
    total = 0
    for ch in s:
        if ch in _GEM_ONES:
            total += _GEM_ONES[ch]
        elif ch in _GEM_TENS:
            total += _GEM_TENS[ch]
        elif ch in _GEM_HUNDREDS:
            total += _GEM_HUNDREDS[ch]
        else:
            return None
    return total if 1 <= total <= 400 else None


def canonical_work_key(work_he: str) -> str:
    s = _NIKUD_RE.sub("", work_he or "")
    s = _WORK_CLEAN_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for pref in ("ספר ", "פירוש ", "שו\"ת ", "חבור ", "חיבור ", "חידושי "):
        if s.startswith(pref) and len(s) > len(pref) + 3:
            s = s[len(pref) :].strip()
            break
    # Normalize well-known multi-provider aliases
    aliases: list[tuple[tuple[str, ...], str]] = [
        (("חידושי הרים", "חדושי הרים"), "chidushei_harim"),
        (("אבני נזר",), "avnei_nezer"),
        (("אגלי טל",), "eglei_tal"),
        (("שפת אמת",), "sefat_emet"),
        (("פרי צדיק",), "peri_tzadik"),
        (("בני יששכר",), "bnei_yissaschar"),
        (("מאור ושמש",), "maor_vashemesh"),
        (("נועם אלימלך",), "noam_elimelech"),
        (("קדושת לוי",), "kedushat_levi"),
        (("מי השילוח",), "mei_hashiloach"),
        (("צדקת הצדיק",), "tzidkat_hatzadik"),
        (("קול שמחה",), "kol_simchah"),
        (("עבודת ישראל",), "avodat_yisrael"),
        (("דגל מחנה אפרים",), "degel_machaneh_ephraim"),
        (("תפארת שלמה",), "tiferet_shlomo"),
        (("שאגת אריה",), "shaagat_aryeh"),
        (("העיטור", "ספר העיטור"), "sefer_haittur"),
        (("פרי עץ חיים",), "pri_etz_chaim"),
        (("שער הכוונות",), "shaar_hakavanot"),
        (("שער הפסוקים",), "shaar_hapesukim"),
        (("מהרש\"א", "מהרשא", "חדושי אגדות", "חדושי הלכות"), "maharsha"),
        (("עין יעקב",), "ein_yaakov"),
        (("עיון יעקב",), "iyun_yaakov"),
        (("פני יהושע",), "pnei_yehoshua"),
    ]
    for pats, key in aliases:
        if any(p in s for p in pats):
            return key
    return s.replace(" ", "_")[:48] or "unknown"


def _extract_siman_header(chunk_he: str, he_ref: str = "") -> str:
    txt = _NIKUD_RE.sub("", re.sub(r"<[^>]+>", " ", chunk_he or "")).strip()
    m = _SIMAN_HEADER_RE.match(txt)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip(" :-.")
    if he_ref and "(קטע " in he_ref:
        return ""
    return (he_ref or "").strip()


def _parse_ext_chunk_id(ext_ref: str) -> tuple[str, int]:
    if "#" in (ext_ref or ""):
        base, _, tail = ext_ref.rpartition("#")
        if tail.isdigit():
            return base, int(tail)
    return ext_ref, 0


def ensure_external_cocitation_tables(con: sqlite3.Connection) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS external_segments_meta (
            ext_ref TEXT PRIMARY KEY,
            canonical_work_key TEXT NOT NULL,
            siman_header_he TEXT NOT NULL DEFAULT '',
            provider_rank INTEGER NOT NULL DEFAULT 99,
            is_duplicate INTEGER NOT NULL DEFAULT 0,
            preferred_ext_ref TEXT NOT NULL DEFAULT ''
        )"""
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_ext_meta_dup ON external_segments_meta(is_duplicate, canonical_work_key)"
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS external_cocitations (
            anchor_ref TEXT NOT NULL,
            ext_ref TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (anchor_ref, ext_ref)
        )"""
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_ext_cocite_anchor ON external_cocitations(anchor_ref)"
    )


def _build_anchor_patterns(con: sqlite3.Connection) -> tuple[
    dict[str, str],
    dict[str, str],
    set[str],
    dict[str, str],
    re.Pattern[str] | None,
    re.Pattern[str] | None,
]:
    tanach_he_to_en: dict[str, str] = {}
    for en, (he_t, _ord) in hrr.TANACH_BOOKS_HE.items():
        if re.match(r"^[12]\s", en):
            continue
        tanach_he_to_en.setdefault(he_t, en)
    # Common spelling variants inside classical texts
    tanach_he_to_en.setdefault("תהילים", "Psalms")
    tanach_he_to_en.setdefault("ישעיה", "Isaiah")
    tanach_he_to_en.setdefault("ירמיה", "Jeremiah")
    tanach_he_to_en.setdefault("שמו\"א", "I Samuel")
    tanach_he_to_en.setdefault("שמו\"ב", "II Samuel")
    tanach_he_to_en.setdefault("מל\"א", "I Kings")
    tanach_he_to_en.setdefault("מל\"ב", "II Kings")

    bavli_he_to_en = {he_t: en for en, he_t in hrr.BAVLI_TRACTATES_HE.items()}
    bavli_he_to_en.setdefault("שבת", "Shabbat")
    bavli_he_to_en.setdefault("ר\"ה", "Rosh Hashanah")
    bavli_he_to_en.setdefault("מו\"ק", "Moed Katan")
    bavli_he_to_en.setdefault("ב\"ק", "Bava Kamma")
    bavli_he_to_en.setdefault("ב\"מ", "Bava Metzia")
    bavli_he_to_en.setdefault("ב\"ב", "Bava Batra")
    bavli_he_to_en.setdefault("ע\"ז", "Avodah Zarah")

    existing_seg_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments").fetchall()}
    existing_anchors: dict[str, str] = {}
    for r in existing_seg_refs:
        if ":" in r:
            existing_anchors.setdefault(r.rsplit(":", 1)[0], r)
        existing_anchors.setdefault(r, r)

    tanach_names = sorted(tanach_he_to_en.keys(), key=len, reverse=True)
    bavli_names = sorted(bavli_he_to_en.keys(), key=len, reverse=True)

    tanach_re = re.compile(
        r"(?:^|[\s(\[בכמשו])("
        + "|".join(re.escape(k) for k in tanach_names)
        + r")\s+(?:פרק\s+|פ['׳]\s*)?([\u05D0-\u05EA]{1,3})[\s,.:'\"]+([\u05D0-\u05EA]{1,3})?"
    )
    bavli_re = re.compile(
        r"(?:^|[\s(\[בכמשו])("
        + "|".join(re.escape(k) for k in bavli_names)
        + r")\s+(?:דף\s+)?([\u05D0-\u05EA]{1,3}[\"״'׳]?)\s*(?:ע[\"״]?([אב])|([.:]))"
    )
    return tanach_he_to_en, bavli_he_to_en, existing_seg_refs, existing_anchors, tanach_re, bavli_re


def build_all(con: sqlite3.Connection) -> dict[str, int]:
    """
    Populate `external_segments_meta` (headers + Sefaria > Otzaria > Wikisource > Dicta dedup)
    and extract deterministic `external_cocitations` anchor edges across external texts.
    """
    ensure_external_cocitation_tables(con)

    # 1. Determine canonical Sefaria works word counts to deduplicate overlapping Dicta works
    sef_work_words: dict[str, int] = {}
    sef_work_rep: dict[str, str] = {}
    for bk_he, sref, wc in con.execute(
        "SELECT book_he, sefaria_ref, COALESCE(word_count, 0) FROM segments WHERE book_he != ''"
    ):
        cwk = canonical_work_key(bk_he)
        sef_work_words[cwk] = sef_work_words.get(cwk, 0) + int(wc or 0)
        sef_work_rep.setdefault(cwk, sref)

    ext_rows = con.execute(
        "SELECT ext_ref, provider, work_he, category, he_text, he_consonants, COALESCE(word_count, 0), COALESCE(he_ref, '') "
        "FROM external_segments ORDER BY ext_ref"
    ).fetchall()

    # Compute provider word counts per canonical_work_key to decide dedup preference safely
    ext_work_words: dict[tuple[str, str], int] = {}
    ext_work_best_prov: dict[str, str] = {}
    ext_work_rep_ref: dict[tuple[str, str], str] = {}
    for ext_ref, prov, work_he, _cat, _ht, _hc, wc, _hr in ext_rows:
        cwk = canonical_work_key(work_he)
        ext_work_words[(cwk, prov)] = ext_work_words.get((cwk, prov), 0) + int(wc or 0)
        ext_work_rep_ref.setdefault((cwk, prov), ext_ref)

    for (cwk, prov), w_cnt in ext_work_words.items():
        if w_cnt < 100:
            continue
        cur_best = ext_work_best_prov.get(cwk)
        if cur_best is None or PROVIDER_RANK.get(prov, 99) < PROVIDER_RANK.get(cur_best, 99):
            ext_work_best_prov[cwk] = prov

    # Carry forward active siman headers within each base doc
    grouped_docs: dict[str, list[tuple[int, str, str, str, str, str]]] = {}
    for ext_ref, prov, work_he, cat, he_txt, he_cons, _wc, he_ref in ext_rows:
        base_doc, chunk_no = _parse_ext_chunk_id(ext_ref)
        grouped_docs.setdefault(base_doc, []).append((chunk_no, ext_ref, prov, work_he, he_txt, he_ref))

    meta_rows: list[tuple[str, str, str, int, int, str]] = []
    preferred_ext_set: set[str] = set()

    for base_doc, items in grouped_docs.items():
        items.sort(key=lambda t: t[0])
        active_hdr = ""
        for _cno, ext_ref, prov, work_he, he_txt, he_ref in items:
            det_hdr = _extract_siman_header(he_txt, he_ref=he_ref)
            if det_hdr:
                active_hdr = det_hdr
            cwk = canonical_work_key(work_he)
            prank = PROVIDER_RANK.get(prov, 99)
            is_dup = 0
            pref_ref = ""
            # Strict Sefaria > Dicta preference when Sefaria holds substantial coverage of the same work
            if prov == "dicta_library" and sef_work_words.get(cwk, 0) >= max(500, 0.35 * ext_work_words.get((cwk, prov), 0)):
                is_dup = 1
                pref_ref = sef_work_rep.get(cwk, "")
            elif cwk in ext_work_best_prov:
                best_p = ext_work_best_prov[cwk]
                if PROVIDER_RANK.get(best_p, 99) < prank and ext_work_words.get((cwk, best_p), 0) >= max(
                    400, 0.35 * ext_work_words.get((cwk, prov), 0)
                ):
                    is_dup = 1
                    pref_ref = ext_work_rep_ref.get((cwk, best_p), "")
            if not is_dup:
                preferred_ext_set.add(ext_ref)
            meta_rows.append((ext_ref, cwk, active_hdr, prank, is_dup, pref_ref))

    con.execute("DELETE FROM external_segments_meta")
    con.executemany(
        "INSERT INTO external_segments_meta(ext_ref, canonical_work_key, siman_header_he, provider_rank, is_duplicate, preferred_ext_ref) "
        "VALUES (?,?,?,?,?,?)",
        meta_rows,
    )

    # 2. Extract deterministic external_cocitations edges for non-duplicate rows
    tanach_he_to_en, bavli_he_to_en, existing_seg_refs, _existing_anc, tanach_re, bavli_re = _build_anchor_patterns(con)
    cocite_rows: list[tuple[str, str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for ext_ref, prov, work_he, cat, he_txt, _he_cons, _wc, _hr in ext_rows:
        if ext_ref not in preferred_ext_set:
            continue
        plain = _NIKUD_RE.sub("", re.sub(r"<[^>]+>", " ", he_txt or ""))
        if not plain:
            continue

        if tanach_re is not None:
            for m in tanach_re.finditer(plain):
                bk_he, ch_he, vs_he = m.group(1), m.group(2), m.group(3)
                bk_en = tanach_he_to_en.get(bk_he)
                ch_n = hebrew_gematria_to_int(ch_he)
                if not bk_en or not ch_n:
                    continue
                vs_n = hebrew_gematria_to_int(vs_he) if vs_he else None
                cand = f"{bk_en} {ch_n}:{vs_n}" if vs_n else f"{bk_en} {ch_n}:1"
                if cand in existing_seg_refs:
                    anchor = cand
                else:
                    cand_ch = f"{bk_en} {ch_n}"
                    anchor = cand if (ch_n <= 150 and vs_n) else cand_ch
                k = (anchor, ext_ref)
                if k not in seen_pairs:
                    seen_pairs.add(k)
                    cocite_rows.append((anchor, ext_ref, "tanach"))

        if bavli_re is not None:
            for m in bavli_re.finditer(plain):
                tr_he, daf_he, amud_he, punct = m.group(1), m.group(2), m.group(3), m.group(4)
                tr_en = bavli_he_to_en.get(tr_he)
                daf_n = hebrew_gematria_to_int(daf_he)
                if not tr_en or not daf_n or daf_n < 2 or daf_n > 180:
                    continue
                if amud_he == "ב" or punct == ":":
                    amud = "b"
                else:
                    amud = "a"
                anchor = f"{tr_en} {daf_n}{amud}"
                k = (anchor, ext_ref)
                if k not in seen_pairs:
                    seen_pairs.add(k)
                    cocite_rows.append((anchor, ext_ref, "bavli"))

    con.execute("DELETE FROM external_cocitations")
    con.executemany(
        "INSERT OR IGNORE INTO external_cocitations(anchor_ref, ext_ref, category) VALUES (?,?,?)",
        cocite_rows,
    )
    con.commit()
    return {
        "meta_rows": len(meta_rows),
        "deduped_duplicates": sum(1 for r in meta_rows if r[4] == 1),
        "cocitation_edges": len(cocite_rows),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Build external_segments_meta headers/dedup and external_cocitations")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--build", action="store_true", help="Rebuild external_segments_meta & external_cocitations")
    grp.add_argument("--stats", action="store_true", help="Print counts for external_segments_meta & external_cocitations")
    args = ap.parse_args()

    if not DB_PATH.exists():
        print(f"Missing SQLite database: {DB_PATH}")
        return 1
    con = sqlite3.connect(str(DB_PATH))
    if args.build:
        res = build_all(con)
        print(json.dumps(res, indent=2))
        con.close()
        return 0
    ensure_external_cocitation_tables(con)
    tot_meta = con.execute("SELECT COUNT(*), COALESCE(SUM(is_duplicate), 0), COALESCE(SUM(CASE WHEN siman_header_he != '' THEN 1 ELSE 0 END), 0) FROM external_segments_meta").fetchone()
    tot_co = con.execute("SELECT COUNT(*) FROM external_cocitations").fetchone()[0]
    print(f"external_segments_meta={tot_meta[0]} | duplicates={tot_meta[1]} | with_header={tot_meta[2]} | external_cocitations={tot_co}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
