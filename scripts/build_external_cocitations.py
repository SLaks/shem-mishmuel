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

NER_MODEL_ID = "Sefaria/berel-linker-ner"

_MIDRASH_RABBAH_BOOKS_HE: dict[str, str] = {
    "בראשית": "Bereshit Rabbah",
    "שמות": "Shemot Rabbah",
    "ויקרא": "Vayikra Rabbah",
    "במדבר": "Bamidbar Rabbah",
    "דברים": "Devarim Rabbah",
    "שיר השירים": "Shir HaShirim Rabbah",
    "רות": "Ruth Rabbah",
    "איכה": "Eichah Rabbah",
    "קהלת": "Kohelet Rabbah",
    "אסתר": "Esther Rabbah",
}
_MIDRASH_RABBAH_ALT = "|".join(sorted((re.escape(k) for k in _MIDRASH_RABBAH_BOOKS_HE), key=len, reverse=True))
_MIDRASH_RABBAH_RE = re.compile(
    rf"(?:^|[\s(\[בכמשו])({_MIDRASH_RABBAH_ALT})\s+רבה\s*(?:\(?\s*(?:פרשה|פ['׳])?\s*([\u05D0-\u05EA]{{1,3}})"
    rf"(?:[\s,.:]+(?:אות\s+|סי['׳]\s*)?([\u05D0-\u05EA]{{1,3}}))?)?"
)
_ZOHAR_DAF_RE = re.compile(
    r'(?:ב?זוהר(?:\s+ה?קדוש)?|זוה["״]ק|זה["״]ק)\s*'
    r'(?:(?:חלק|ח["״])\s*([אבג])[\'׳]?\s*,?\s*)?'
    r'(?:דף\s+)?([\u05D0-\u05EA]{1,3}["״\'׳]?)\s*(?:ע["״]?([אב])|([.:]))'
)
_RAMBAM_CITE_RE = re.compile(
    r'(?:רמב["״]ם|משנה\s+תורה)\s*(?:הלכות|הל["׳\'])\s+'
    r'([\u05D0-\u05EA\"״\'׳\s]{2,26}?)\s+'
    r'(?:פרק\s+|פ["׳\']\s*)?([\u05D0-\u05EA]{1,2})(?:[\s,.:]+(?:הלכה\s+|ה["׳\']\s*)?([\u05D0-\u05EA]{1,2}))?'
)
_MISHNAH_CITE_RE = re.compile(
    r'(?:משנה\s+|תנן\s+(?:ב|פ["׳\'])?)'
    r'([\u05D0-\u05EA\"״\'׳]{2,14})\s+'
    r'(?:פרק\s+|פ["׳\']\s*)?([\u05D0-\u05EA]{1,2})[\s,.:]+(?:משנה\s+|מ["׳\']\s*)?([\u05D0-\u05EA]{1,2})'
)
_RASHI_CITE_RE = re.compile(
    r'(?:ברש["״]י|ורש["״]י|רש["״]י)\s+(?:על\s+|ד["״]ה\s+)?([^\.,;:\n()\[\]]{4,32})'
)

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

        # Expanded Midrash Rabbah, Zohar daf, Mishneh Torah, Mishnah & Rashi patterns
        for m in _MIDRASH_RABBAH_RE.finditer(plain):
            mbk_en = _MIDRASH_RABBAH_BOOKS_HE.get(m.group(1))
            p_n = hebrew_gematria_to_int(m.group(2)) if m.group(2) else None
            s_n = hebrew_gematria_to_int(m.group(3)) if m.group(3) else None
            if not mbk_en or not p_n:
                continue
            cand = f"{mbk_en} {p_n}:{s_n or 1}"
            anchor = cand if cand in existing_seg_refs else f"{mbk_en} {p_n}:1"
            if anchor in existing_seg_refs:
                k = (anchor, ext_ref)
                if k not in seen_pairs:
                    seen_pairs.add(k)
                    cocite_rows.append((anchor, ext_ref, "midrash_aggadah"))

        for m in _ZOHAR_DAF_RE.finditer(plain):
            vol_map = {"א": 1, "ב": 2, "ג": 3}
            vol = vol_map.get(m.group(1) or "א", 1)
            daf_n = hebrew_gematria_to_int(m.group(2))
            if not daf_n or daf_n < 2 or daf_n > 270:
                continue
            amud = "b" if (m.group(3) == "ב" or m.group(4) == ":") else "a"
            cand = f"Zohar {vol}:{daf_n}{amud}"
            anchor = _existing_anc.get(cand, cand)
            if anchor in existing_seg_refs:
                k = (anchor, ext_ref)
                if k not in seen_pairs:
                    seen_pairs.add(k)
                    cocite_rows.append((anchor, ext_ref, "zohar_kabbalah"))

        import external_source_resolver as esr  # noqa: E402

        for pat, cat_lbl in (
            (_RAMBAM_CITE_RE, "halacha"),
            (_MISHNAH_CITE_RE, "mishnah"),
            (_RASHI_CITE_RE, "rashi"),
        ):
            for m in pat.finditer(plain):
                disp_span = re.sub(r"\s+", " ", m.group(0)).strip()
                if len(disp_span) < 5:
                    continue
                for cand_ref in esr.hebrew_display_to_sefaria_refs(disp_span)[:3]:
                    anchor = _existing_anc.get(cand_ref, cand_ref)
                    if anchor in existing_seg_refs:
                        k = (anchor, ext_ref)
                        if k not in seen_pairs:
                            seen_pairs.add(k)
                            cocite_rows.append((anchor, ext_ref, cat_lbl))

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


def download_ner_model(model_id: str = NER_MODEL_ID) -> int:
    """Download `Sefaria/berel-linker-ner` into the local HuggingFace cache (requires network)."""
    from transformers import AutoModelForTokenClassification, AutoTokenizer  # type: ignore

    print(f"Downloading {model_id} into local HuggingFace cache...", flush=True)
    AutoTokenizer.from_pretrained(model_id)
    AutoModelForTokenClassification.from_pretrained(model_id)
    print(f"Cached {model_id} cleanly.", flush=True)
    return 0


def ensure_ner_checkpoint_table(con: sqlite3.Connection) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS ner_cocite_processed (
            source_table TEXT NOT NULL,
            ref_key TEXT NOT NULL,
            spans_found INTEGER NOT NULL DEFAULT 0,
            spans_resolved INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (source_table, ref_key)
        )"""
    )


def _split_ner_windows(text: str, max_chars: int = 440, overlap: int = 40) -> list[str]:
    clean = re.sub(r"\s+", " ", _NIKUD_RE.sub("", re.sub(r"<[^>]+>", " ", text or ""))).strip()
    if len(clean) <= max_chars:
        return [clean] if clean else []
    wins: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        if end < len(clean):
            sp = clean.rfind(" ", start + max_chars // 2, end)
            if sp != -1:
                end = sp
        wins.append(clean[start:end].strip())
        if end >= len(clean):
            break
        start = max(end - overlap, start + max_chars // 2)
    return wins


def run_ner_cocitation_mining(
    con: sqlite3.Connection,
    *,
    limit_passages: int = 3500,
    batch_size: int = 32,
    model_id: str = NER_MODEL_ID,
) -> dict[str, Any]:
    """
    Zero-LLM citation extraction using local CPU `Sefaria/berel-linker-ner`.
    Prioritizes Chasidus, Maharal, Mussar, and newly ingested `external_segments`.
    Resolves `מקור` spans via `external_source_resolver.hebrew_display_to_sefaria_refs()`
    against existing classical DB anchors and inserts verified `cocitations`/`external_cocitations`.
    """
    import torch  # type: ignore
    from transformers import AutoModelForTokenClassification, AutoTokenizer  # type: ignore
    import external_source_resolver as esr  # noqa: E402

    ensure_external_cocitation_tables(con)
    ensure_ner_checkpoint_table(con)

    existing_seg_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments").fetchall()}
    existing_anc: dict[str, str] = {}
    for r in existing_seg_refs:
        if ":" in r:
            existing_anc.setdefault(r.rsplit(":", 1)[0], r)
        existing_anc.setdefault(r, r)

    done_keys = {
        (r[0], r[1])
        for r in con.execute("SELECT source_table, ref_key FROM ner_cocite_processed").fetchall()
    }

    priority_streams = (
        "sochatchov_avnei_nezer",
        "kotzk_gur_peshischa",
        "izhbitz_radzin_lublin",
        "classic_chassidus",
        "maharal",
        "mussar_machshavah",
    )
    st_ph = ",".join("?" for _ in priority_streams)
    targets: list[tuple[str, str, str]] = []

    has_meta = bool(
        con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone()
    )
    ext_q = (
        """SELECT e.ext_ref, e.he_text FROM external_segments e
           JOIN external_segments_meta m ON m.ext_ref = e.ext_ref
           WHERE COALESCE(m.is_duplicate, 0) = 0 AND e.word_count >= 25
           ORDER BY CASE WHEN e.category = 'acharonim_chassidus' THEN 0 ELSE 1 END,
                    CASE WHEN e.provider = 'otzaria' THEN 0 WHEN e.provider = 'wikisource_he' THEN 1 ELSE 2 END,
                    e.word_count DESC"""
        if has_meta
        else """SELECT ext_ref, he_text FROM external_segments
                WHERE word_count >= 25
                ORDER BY CASE WHEN category = 'acharonim_chassidus' THEN 0 ELSE 1 END, word_count DESC"""
    )
    for eref, htxt in con.execute(ext_q).fetchall():
        if ("external_segments", eref) in done_keys:
            continue
        targets.append(("external_segments", eref, htxt))
        if len(targets) >= limit_passages:
            break

    if len(targets) < limit_passages:
        for sref, htxt in con.execute(
            f"""SELECT sefaria_ref, he_text FROM segments
                WHERE intellectual_stream IN ({st_ph}) AND word_count >= 25
                ORDER BY CASE WHEN intellectual_stream IN ('kotzk_gur_peshischa','izhbitz_radzin_lublin','classic_chassidus') THEN 0 ELSE 1 END, word_count DESC""",
            priority_streams,
        ).fetchall():
            if ("segments", sref) in done_keys:
                continue
            targets.append(("segments", sref, htxt))
            if len(targets) >= limit_passages:
                break

    if not targets:
        print("[NER cocitations] All priority passages already processed.", flush=True)
        return {"passages": 0, "spans_extracted": 0, "spans_resolved": 0, "edges_added": 0}

    torch.set_num_threads(max(1, min(12, torch.get_num_threads())))
    tok = AutoTokenizer.from_pretrained(model_id, local_files_only=True)
    mdl = AutoModelForTokenClassification.from_pretrained(model_id, local_files_only=True)
    mdl.eval()
    id2label = getattr(mdl.config, "id2label", None) or {}
    b_ids: set[int] = set()
    i_ids: set[int] = set()
    for lid, lname in id2label.items():
        lu = str(lname or "").upper()
        if lu.startswith("B-") or "B_CIT" in lu:
            b_ids.add(int(lid))
        elif lu.startswith("I-") or "I_CIT" in lu:
            i_ids.add(int(lid))
    # Fallback for Sefaria/berel-linker-ner numeric id2label: LABEL_3=B-Citation, LABEL_1=I-Citation
    if not b_ids and not i_ids:
        b_ids = {3}
        i_ids = {1}

    win_inputs: list[str] = []
    win_owners: list[int] = []
    for t_idx, (_stbl, _rk, htxt) in enumerate(targets):
        for w in _split_ner_windows(htxt):
            win_inputs.append(w)
            win_owners.append(t_idx)

    spans_by_owner: list[list[str]] = [[] for _ in targets]
    print(f"[NER cocitations] Running {model_id} on {len(targets)} passages ({len(win_inputs)} windows)...", flush=True)
    for start in range(0, len(win_inputs), batch_size):
        batch_w = win_inputs[start : start + batch_size]
        enc = tok(
            batch_w,
            padding=True,
            truncation=True,
            max_length=512,
            return_tensors="pt",
            return_offsets_mapping=True,
        )
        offsets_batch = enc.pop("offset_mapping").tolist()
        with torch.inference_mode():
            logits = mdl(**enc).logits
            probs = torch.softmax(logits, dim=-1)
            pred_ids = logits.argmax(dim=-1).tolist()
            top_probs = probs.max(dim=-1).values.tolist()

        for b_i, w_txt in enumerate(batch_w):
            owner_i = win_owners[start + b_i]
            span_s: int | None = None
            span_e: int = 0
            span_scores: list[float] = []

            def _flush() -> None:
                nonlocal span_s, span_e, span_scores
                if span_s is not None and span_e > span_s and span_scores:
                    mean_sc = sum(span_scores) / len(span_scores)
                    raw_sp = w_txt[span_s:span_e].strip(" .,;:()[]{}\"'")
                    if mean_sc >= 0.55 and len(raw_sp) >= 4:
                        spans_by_owner[owner_i].append(raw_sp)
                span_s = None
                span_e = 0
                span_scores = []

            for pid, psc, (cs, ce) in zip(pred_ids[b_i], top_probs[b_i], offsets_batch[b_i]):
                if cs == 0 and ce == 0:
                    _flush()
                    continue
                if pid in b_ids:
                    _flush()
                    span_s = cs
                    span_e = ce
                    span_scores = [float(psc)]
                elif pid in i_ids:
                    if span_s is None:
                        span_s = cs
                    span_e = ce
                    span_scores.append(float(psc))
                else:
                    _flush()
            _flush()
        if (start + batch_size) % 640 < batch_size or (start + len(batch_w)) >= len(win_inputs):
            done_w = min(start + len(batch_w), len(win_inputs))
            print(f"  [NER] {done_w}/{len(win_inputs)} windows ({done_w / max(1, len(win_inputs)):.1%})", flush=True)

    spans_extracted = 0
    spans_resolved = 0
    seg_edges: list[tuple[str, str, str]] = []
    ext_edges: list[tuple[str, str, str]] = []
    ckpt_rows: list[tuple[str, str, int, int]] = []

    for idx, (stbl, rkey, _htxt) in enumerate(targets):
        uniq_spans = list(dict.fromkeys(spans_by_owner[idx]))
        spans_extracted += len(uniq_spans)
        res_here = 0
        for sp in uniq_spans:
            cands = esr.hebrew_display_to_sefaria_refs(sp)
            if not cands:
                sp_stripped = re.sub(r"^(?:וב|וכ|ול|ומ|וש|וד|ב|כ|ל|מ|ו|ש|ד)(?=[\u05D0-\u05EA])", "", sp, count=1).strip()
                if sp_stripped and len(sp_stripped) >= 4:
                    cands = esr.hebrew_display_to_sefaria_refs(sp_stripped)
            matched_ref = ""
            for cr in cands:
                anc = existing_anc.get(cr, cr)
                if anc in existing_seg_refs:
                    matched_ref = anc
                    break
            if matched_ref and matched_ref != rkey:
                res_here += 1
                if stbl == "external_segments":
                    ext_edges.append((matched_ref, rkey, "ner_linker"))
                else:
                    seg_edges.append((matched_ref, rkey, "ner_linker"))
        spans_resolved += res_here
        ckpt_rows.append((stbl, rkey, len(uniq_spans), res_here))

    if seg_edges:
        con.executemany(
            "INSERT OR IGNORE INTO cocitations(anchor_ref, target_ref, category) VALUES (?, ?, ?)",
            seg_edges,
        )
    if ext_edges:
        con.executemany(
            "INSERT OR IGNORE INTO external_cocitations(anchor_ref, ext_ref, category) VALUES (?, ?, ?)",
            ext_edges,
        )
    if ckpt_rows:
        con.executemany(
            "INSERT OR REPLACE INTO ner_cocite_processed(source_table, ref_key, spans_found, spans_resolved) VALUES (?, ?, ?, ?)",
            ckpt_rows,
        )
    con.commit()
    res_rate = (spans_resolved / spans_extracted) if spans_extracted else 0.0
    print(
        f"[NER cocitations] passages={len(targets)}, spans_extracted={spans_extracted}, "
        f"spans_resolved={spans_resolved} ({res_rate:.1%}), seg_edges={len(seg_edges)}, ext_edges={len(ext_edges)}",
        flush=True,
    )
    return {
        "passages": len(targets),
        "spans_extracted": spans_extracted,
        "spans_resolved": spans_resolved,
        "resolution_rate": round(res_rate, 4),
        "seg_edges_added": len(seg_edges),
        "ext_edges_added": len(ext_edges),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Build external_segments_meta headers/dedup and external_cocitations")
    ap.add_argument("--build", action="store_true", help="Rebuild external_segments_meta & external_cocitations")
    ap.add_argument("--with-ner", action="store_true", help="Mine citation spans with local Sefaria/berel-linker-ner")
    ap.add_argument("--download-ner-model", action="store_true", help="Download Sefaria/berel-linker-ner into local HF cache")
    ap.add_argument("--limit-ner", type=int, default=3500, help="Max uncheckpointed priority passages for NER pass")
    ap.add_argument("--stats", action="store_true", help="Print counts for external_segments_meta & external_cocitations")
    args = ap.parse_args()

    if not any([args.build, args.with_ner, args.download_ner_model, args.stats]):
        ap.error("Specify --build, --with-ner, --download-ner-model, and/or --stats")

    if args.download_ner_model:
        rc = download_ner_model()
        if not any([args.build, args.with_ner, args.stats]):
            return rc

    if not DB_PATH.exists():
        print(f"Missing SQLite database: {DB_PATH}")
        return 1
    con = sqlite3.connect(str(DB_PATH))
    if args.build:
        res = build_all(con)
        print(json.dumps(res, indent=2))
    if args.with_ner:
        ner_res = run_ner_cocitation_mining(con, limit_passages=args.limit_ner)
        print(json.dumps(ner_res, indent=2))
    if args.stats and not args.build and not args.with_ner:
        ensure_external_cocitation_tables(con)
        tot_meta = con.execute("SELECT COUNT(*), COALESCE(SUM(is_duplicate), 0), COALESCE(SUM(CASE WHEN siman_header_he != '' THEN 1 ELSE 0 END), 0) FROM external_segments_meta").fetchone()
        tot_co = con.execute("SELECT COUNT(*) FROM external_cocitations").fetchone()[0]
        print(f"external_segments_meta={tot_meta[0]} | duplicates={tot_meta[1]} | with_header={tot_meta[2]} | external_cocitations={tot_co}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
