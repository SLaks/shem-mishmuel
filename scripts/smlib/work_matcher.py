"""Unified Sefer (Work), Reference & Author Identity Matching Engine.

Pure Python stdlib. Consolidates Sefer/work normalization, canonical work keys,
external-to-canonical book metadata resolution, all-83 Rambam Hilchot & 54-Parsha
reverse Hebrew->Sefaria translation, Sefaria ref aliasing/parent expansion, and
work-consistency guards across the pipeline, retriever, and graph builders.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Iterable, Sequence

from .catalog import CANONICAL_BOOK_ORDER, NODE_CATALOG
from .hebrew_norm import (
    load_matching_lexicon,
    norm_quotes,
    norm_search_text,
    parse_hebrew_gematria,
    skeleton_vav_yod,
)
from .hebrew_text import strip_diacritics
from .works_registry import get_works_registry

__all__ = [
    "ZOHAR_DAF_RANGES",
    "norm_work_title",
    "canonical_work_key",
    "resolve_external_book_meta",
    "zohar_daf_to_parsha_refs",
    "ref_aliases",
    "expand_anchor_refs",
    "hebrew_display_to_sefaria_refs",
    "repair_malformed_sefaria_refs",
    "is_work_consistent",
    "ref_matches_display_he",
    "derive_hilchot_keyword_map",
    "GENERIC_AUTHOR_PLACEHOLDERS",
    "prefer_author_he",
]

_EXT_PREFIX_RE = re.compile(
    r"^(?:"
    + "|".join(re.escape(p.rstrip(":")) for p in get_works_registry().get_external_ref_prefixes(include_all=True))
    + r"):",
    re.IGNORECASE,
)

ZOHAR_DAF_RANGES: dict[int, list[tuple[float, float, str]]] = {
    1: [
        (1.0, 14.5, "Zohar, Introduction"),
        (15.0, 59.0, "Zohar, Bereshit"),
        (59.5, 76.5, "Zohar, Noach"),
        (76.5, 96.5, "Zohar, Lech Lecha"),
        (97.0, 120.5, "Zohar, Vayera"),
        (121.0, 134.0, "Zohar, Chayei Sara"),
        (134.0, 146.5, "Zohar, Toldot"),
        (146.5, 165.5, "Zohar, Vayetzei"),
        (165.5, 179.0, "Zohar, Vayishlach"),
        (179.0, 193.0, "Zohar, Vayeshev"),
        (193.0, 205.0, "Zohar, Miketz"),
        (205.0, 211.5, "Zohar, Vayigash"),
        (211.5, 251.5, "Zohar, Vayechi"),
    ],
    2: [
        (2.0, 22.0, "Zohar, Shemot"),
        (22.0, 32.0, "Zohar, Vaera"),
        (32.0, 44.0, "Zohar, Bo"),
        (44.5, 67.0, "Zohar, Beshalach"),
        (67.0, 94.0, "Zohar, Yitro"),
        (94.0, 126.0, "Zohar, Mishpatim"),
        (126.0, 179.0, "Zohar, Terumah"),
        (179.0, 187.5, "Zohar, Tetzaveh"),
        (187.5, 194.5, "Zohar, Ki Tisa"),
        (194.5, 220.0, "Zohar, Vayakhel"),
        (220.0, 269.0, "Zohar, Pekudei"),
    ],
    3: [
        (2.0, 26.0, "Zohar, Vayikra"),
        (26.0, 36.0, "Zohar, Tzav"),
        (36.0, 42.0, "Zohar, Shmini"),
        (42.0, 52.0, "Zohar, Tazria"),
        (52.0, 56.0, "Zohar, Metzora"),
        (56.0, 80.0, "Zohar, Achrei Mot"),
        (80.0, 88.0, "Zohar, Kedoshim"),
        (88.0, 107.5, "Zohar, Emor"),
        (107.5, 112.5, "Zohar, Behar"),
        (112.5, 115.5, "Zohar, Bechukotai"),
        (117.0, 121.5, "Zohar, Bamidbar"),
        (121.5, 148.0, "Zohar, Nasso"),
        (127.5, 145.0, "Zohar, Idra Rabba"),
        (148.0, 156.5, "Zohar, Beha'alotcha"),
        (156.5, 175.5, "Zohar, Sh'lach"),
        (175.5, 179.0, "Zohar, Korach"),
        (179.0, 184.5, "Zohar, Chukat"),
        (184.5, 212.5, "Zohar, Balak"),
        (213.0, 259.0, "Zohar, Pinchas"),
        (259.0, 260.5, "Zohar, Vaetchanan"),
        (260.5, 270.0, "Zohar, Eikev"),
        (274.5, 276.5, "Zohar, Shoftim"),
        (276.5, 283.5, "Zohar, Ki Teitzei"),
        (283.5, 287.5, "Zohar, Vayeilech"),
        (287.5, 296.5, "Zohar, Idra Zuta"),
        (287.5, 299.5, "Zohar, Ha'Azinu"),
    ],
}

_VOL_CHUMASH_TO_RABBAH: dict[str, tuple[str, str, str, int]] = {
    "bereishis": ("midrash_aggadah", "bereshit-rabbah", "בראשית רבה", 1),
    "shemos": ("midrash_aggadah", "shemot-rabbah", "שמות רבה", 2),
    "vayikra": ("midrash_aggadah", "vayikra-rabbah", "ויקרא רבה", 3),
    "bamidbar": ("midrash_aggadah", "bamidbar-rabbah", "במדבר רבה", 4),
    "devarim": ("midrash_aggadah", "devarim-rabbah", "דברים רבה", 5),
}


def _hrd() -> Any:
    from . import hebrew_ref_data as hrd

    return hrd


def norm_work_title(text: str | None, *, skeleton: bool = False) -> str:
    """Clean and normalize a Sefer/work title or ref for consistent matching across sources."""
    s = norm_quotes(strip_diacritics(text or "")).strip()
    if not s:
        return ""
    s = _EXT_PREFIX_RE.sub("", s).strip()
    # Strip trailing chunk/fragment annotations (`#123`, `(קטע ...`, unbalanced `(קטע...`)
    s = re.sub(r"#\d+$", "", s).strip()
    s = re.sub(r"\s*\(קטע[^)]*\)?$", "", s).strip()
    s = re.sub(r"[\[\]]+", " ", s)
    s = s.replace("/", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if not skeleton:
        return s.lower()
    no_q = re.sub(r"[\"'״׳()\[\],.:;\-–—]+", " ", s.lower())
    no_q = re.sub(r"\s+", " ", no_q).strip()
    for pref in ("ספר ", "פירוש ", 'שו"ת ', "שוט ", "חיבור ", "חבור "):
        if no_q.startswith(pref) and len(no_q) > len(pref) + 3:
            no_q = no_q[len(pref) :].strip()
    return skeleton_vav_yod(no_q) if any("\u05d0" <= c <= "\u05ea" for c in no_q) else no_q


def _norm_check_str(s: str | None) -> str:
    return norm_quotes(strip_diacritics(s or "")).strip().lower()


def _strip_quotes_lower(s: str | None) -> str:
    return re.sub(r"[\"'״׳()\[\]]+", "", strip_diacritics(s or "")).strip().lower()


def _work_marker_hit(needle: str, haystack: str) -> bool:
    if not needle or not haystack:
        return False
    if " " not in needle and not needle.endswith((",", ":")):
        if len(needle) <= 6:
            return bool(
                re.search(
                    rf"(?<![\u05d0-\u05eaa-z0-9])(?:[ובכלהמש]|ha)?{re.escape(needle)}(?![\u05d0-\u05eaa-z0-9])",
                    haystack,
                )
            )
    return needle in haystack


def _clean_punct_keep_words(text: str, *, strip_quotes: bool) -> str:
    s = _norm_check_str(text)
    if strip_quotes:
        # Remove Hebrew gershayim/geresh INSIDE acronyms (`רמב"ם`->`רמבם`, `הרי"ם`->`הרים`)
        # before splitting spaces on punctuation so acronyms stay whole tokens.
        s = re.sub(r"[\"'״׳]+", "", s)
        s = re.sub(r"[()\[\],.:;\-/\\#]+", " ", s)
    else:
        s = re.sub(r"[()\[\],.:;\-/\\#]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=1)
def _compiled_sefer_aliases() -> tuple[
    list[dict[str, Any]],
    list[tuple[str, dict[str, Any]]],
    list[tuple[str, dict[str, Any]]],
    list[tuple[str, dict[str, Any]]],
]:
    lex = load_matching_lexicon()
    items = list(lex.get("sefer_aliases") or [])
    short_quoted_rows: list[tuple[str, dict[str, Any]]] = []
    exact_rows: list[tuple[str, dict[str, Any]]] = []
    skel_rows: list[tuple[str, dict[str, Any]]] = []
    for item in items:
        for al in item.get("aliases") or ():
            al_with_q = _clean_punct_keep_words(al, strip_quotes=False)
            al_q = _clean_punct_keep_words(al, strip_quotes=True)
            if not al_q:
                continue
            # Short <=2-char acronyms (`ב"ח`, `ב"י`, `ת"ז`, `ז"ח`, `ש"ע`) must retain quotes
            # to avoid colliding with Hebrew chapter numerals (`ט"ז`, `י"ז`, `ב׳`).
            if len(al_q) <= 2 or ('"' in al_with_q and len(al_q) <= 3):
                if al_with_q:
                    short_quoted_rows.append((al_with_q, item))
                continue
            exact_rows.append((al_q, item))
            if any("\u05d0" <= c <= "\u05ea" for c in al_q):
                sk = skeleton_vav_yod(al_q)
                if sk and len(sk) >= 3:
                    skel_rows.append((sk, item))
    short_quoted_rows.sort(key=lambda kv: len(kv[0]), reverse=True)
    exact_rows.sort(key=lambda kv: len(kv[0]), reverse=True)
    skel_rows.sort(key=lambda kv: len(kv[0]), reverse=True)
    return items, short_quoted_rows, exact_rows, skel_rows


def _token_boundary_hit(needle: str, haystack: str) -> bool:
    if not needle or not haystack:
        return False
    if needle == haystack:
        return True
    return f" {needle} " in f" {haystack} "


@lru_cache(maxsize=1)
def _he_maps() -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str], dict[str, str], dict[str, str]]:
    hrd = _hrd()
    he_bavli = {v: k for k, v in hrd.BAVLI_TRACTATES_HE.items()}
    he_bavli.update({"נדה": "Niddah", "נידה": "Niddah", "חגיגה": "Chagigah"})

    he_tanach: dict[str, str] = {}
    for en_t, (he_t, _ord) in hrd.TANACH_BOOKS_HE.items():
        if not en_t[0].isdigit():
            he_tanach.setdefault(he_t, en_t)

    he_parsha: dict[str, str] = {}
    parsha_to_vol: dict[str, str] = {}
    for en_p, he_p in hrd.SHARED_TITLES_HE.items():
        if he_p.startswith("פרשת "):
            bare_he = he_p.removeprefix("פרשת ").strip()
            clean_en = en_p.removeprefix("Parashat ").strip()
            he_parsha.setdefault(he_p, clean_en)
            he_parsha.setdefault(bare_he, clean_en)
        elif en_p not in (
            "Bereshit",
            "Bereishit",
            "Genesis",
            "Exodus",
            "Leviticus",
            "Numbers",
            "Deuteronomy",
            "Shemini",
        ):
            he_parsha.setdefault(he_p, en_p)
    he_parsha.update(
        {
            "בראשית": "Bereshit",
            "שמות": "Shemot",
            "ויקרא": "Vayikra",
            "במדבר": "Bamidbar",
            "דברים": "Devarim",
            "כי תצא": "Ki Teitzei",
            "שלח לך": "Sh'lach",
            "שלח": "Sh'lach",
            "שמיני": "Shmini",
            "נשא": "Nasso",
            "האזינו": "Ha'azinu",
        }
    )
    for en_node, (_sec_id, vol_id, stype, _ov, title_he, aliases) in NODE_CATALOG.items():
        if stype == "parsha":
            en_clean = en_node
            parsha_to_vol[en_clean] = vol_id
            bare_t = title_he.replace("פרשת ", "").strip()
            parsha_to_vol[bare_t] = vol_id
            for al in aliases:
                parsha_to_vol[str(al)] = vol_id
    parsha_to_vol["Shmini"] = "vayikra"
    parsha_to_vol["Shemini"] = "vayikra"

    # Derive ALL 83 Rambam Hilchot mappings dynamically from `MISHNEH_TORAH_HILCHOT_HE`
    rambam_hilchot: dict[str, str] = {}
    for en_h, he_h in hrd.MISHNEH_TORAH_HILCHOT_HE.items():
        short_he = re.sub(r'^רמב"ם,\s*', "", he_h).strip()
        full_en = f"Mishneh Torah, {en_h}"
        if short_he:
            rambam_hilchot.setdefault(short_he, full_en)
            # First two words of long Hilchot names (`הלכות עבודה זרה`, `הלכות מגילה וחנוכה`)
            words = short_he.split()
            if len(words) >= 3 and words[0] == "הלכות":
                rambam_hilchot.setdefault(" ".join(words[:2]), full_en)
    rambam_hilchot.update(
        {
            "הלכות חנוכה": "Mishneh Torah, Scroll of Esther and Hanukkah",
            "הלכות מגילה": "Mishneh Torah, Scroll of Esther and Hanukkah",
            "הלכות מלאכים": "Mishneh Torah, Kings and Wars",
            "הלכות מלכים": "Mishneh Torah, Kings and Wars",
            "הלכות מלוה ולוה": "Mishneh Torah, Creditor and Debtor",
            "הלכות תפלה": "Mishneh Torah, Prayer and the Priestly Blessing",
            'הלכות עכו"ם': "Mishneh Torah, Foreign Worship and Customs of the Nations",
            'הלכות ע"ז': "Mishneh Torah, Foreign Worship and Customs of the Nations",
            'הלכות יסוה"ת': "Mishneh Torah, Foundations of the Torah",
            "הלכות סנהדרין": "Mishneh Torah, The Sanhedrin and the Penalties within Their Jurisdiction",
            "הלכות רוצח": "Mishneh Torah, Murderer and the Preservation of Life",
            "הלכות ביכורים": "Mishneh Torah, First Fruits and other Gifts to Priests Outside the Sanctuary",
        }
    )

    midrash_rabbah: dict[str, str] = {
        "בראשית רבה": "Bereshit Rabbah",
        "מדרש בראשית רבה": "Bereshit Rabbah",
        "שמות רבה": "Shemot Rabbah",
        "מדרש שמות רבה": "Shemot Rabbah",
        "ויקרא רבה": "Vayikra Rabbah",
        "מדרש ויקרא רבה": "Vayikra Rabbah",
        "במדבר רבה": "Bamidbar Rabbah",
        "מדרש במדבר רבה": "Bamidbar Rabbah",
        "דברים רבה": "Devarim Rabbah",
        "מדרש דברים רבה": "Devarim Rabbah",
        "אסתר רבה": "Esther Rabbah",
        "מדרש אסתר רבה": "Esther Rabbah",
        "איכה רבה": "Eikhah Rabbah",
        "מדרש איכה רבה": "Eikhah Rabbah",
        "רות רבה": "Ruth Rabbah",
        "קהלת רבה": "Kohelet Rabbah",
        "שיר השירים רבה": "Shir HaShirim Rabbah",
    }
    return he_bavli, he_tanach, he_parsha, parsha_to_vol, rambam_hilchot, midrash_rabbah


def derive_hilchot_keyword_map() -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Derive Hebrew keyword -> English Rambam Hilchot pairs across all 83 treatises."""
    _b, _t, _p, _pv, rambam_hilchot, _mr = _he_maps()
    by_en: dict[str, set[str]] = {}
    for he_h, en_full in rambam_hilchot.items():
        en_short = en_full.removeprefix("Mishneh Torah, ").strip()
        kws = [w for w in norm_search_text(he_h.removeprefix("הלכות ")).split() if len(w) >= 3]
        if kws:
            by_en.setdefault(en_short, set()).add(kws[0])
            if len(kws) >= 2:
                by_en[en_short].add(" ".join(kws[:2]))
    by_en.setdefault("Kings and Wars", set()).update({"מלאכים", "מלכים"})
    by_en.setdefault("Scroll of Esther and Hanukkah", set()).update({"חנוכה", "מגילה"})
    by_en.setdefault("Foundations of the Torah", set()).update({"יסודי", 'יסוה"ת'})
    by_en.setdefault("Foreign Worship and Customs of the Nations", set()).update({'עכו"ם', "עכום", "עבודה זרה"})
    out: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    # Sort more specific multi-word keywords first
    for en_short, kw_set in sorted(by_en.items(), key=lambda kv: -max(len(x) for x in kv[1])):
        out.append((tuple(sorted(kw_set, key=len, reverse=True)), (en_short,)))
    return out


_GENERIC_COMMENTARY_LHS = frozenset(
    {
        "פירוש",
        "פי",
        "באור",
        "ביאור",
        "חדושי",
        "חידושי",
        "חדוש",
        "חידוש",
        "לקוטי",
        "ליקוטי",
        "הערות",
        "הגהות",
        "מדרש",
        "מאמר",
        "ספר",
        "קונטרס",
    }
)


def _strip_leading_generic_he_title(text: str, *, with_quotes: bool) -> str:
    s = text.strip()
    prefixes = ("ספר ", "פירוש ", "חיבור ", "חבור ")
    for pref in prefixes:
        if s.startswith(pref) and len(s) > len(pref) + 3:
            s = s[len(pref) :].strip()
    return s


def _match_lexicon_sefer_item(cleaned_with_q: str, cleaned_no_punct: str) -> dict[str, Any] | None:
    """Match lexicon `sefer_aliases` respecting token boundaries and Hebrew `X על Y` scoping."""
    _, short_q_rows, exact_rows, skel_rows = _compiled_sefer_aliases()

    def _scan_pair(cand_wq: str, cand_nq: str) -> dict[str, Any] | None:
        if not cand_nq and not cand_wq:
            return None
        for al_q, item in short_q_rows:
            if _token_boundary_hit(al_q, cand_wq):
                wk = str(item["work_key"])
                if wk == "zohar" and "חדש" in cand_nq:
                    continue
                return item
        for al_q, item in exact_rows:
            if _token_boundary_hit(al_q, cand_nq):
                wk = str(item["work_key"])
                if wk == "zohar" and ("חדש" in cand_nq or "zohar chadash" in cand_nq):
                    continue
                return item
        if any("\u05d0" <= c <= "\u05ea" for c in cand_nq):
            cand_sk = skeleton_vav_yod(cand_nq)
            if cand_sk:
                for al_sk, item in skel_rows:
                    if _token_boundary_hit(al_sk, cand_sk):
                        wk = str(item["work_key"])
                        if wk == "zohar" and "חדש" in cand_nq:
                            continue
                        return item
        return None

    # Guard Hebrew `X על Y` commentary titles (`אברהם יגל על הרמב"ם`):
    # match the commentator LHS (`X`) first, and avoid collapsing an unknown commentator into RHS (`הרמב"ם`).
    if " על " in cleaned_no_punct:
        lhs_nq, _rhs_nq = cleaned_no_punct.split(" על ", 1)
        lhs_wq = cleaned_with_q.split(" על ", 1)[0] if " על " in cleaned_with_q else lhs_nq
        lhs_hit = _scan_pair(lhs_wq.strip(), lhs_nq.strip())
        if lhs_hit is not None:
            return lhs_hit
        lhs_words = [w for w in lhs_nq.strip().split() if w]
        if lhs_words and not all(w in _GENERIC_COMMENTARY_LHS for w in lhs_words):
            # Also match explicit multi-word aliases that themselves contain ` על ` on the full title.
            for al_q, item in exact_rows:
                if " על " in al_q and _token_boundary_hit(al_q, cleaned_no_punct):
                    return item
            return None

    return _scan_pair(cleaned_with_q, cleaned_no_punct)


def canonical_work_key(
    work_or_ref: str,
    *,
    provider: str = "",
    repo_path: str = "",
    stream: str = "",
) -> str:
    """Resolve any Hebrew or English sefer title / Sefaria ref / external ref into one canonical work key."""
    raw = (work_or_ref or "").strip()
    if not raw:
        return "unknown"

    if stream == "intra_shem_mishmuel" or raw.startswith("Shem MiShmuel"):
        m_sm = re.match(r"^Shem MiShmuel,\s*([^0-9:]+?)(?:\s+\d|$)", raw)
        if m_sm:
            node = m_sm.group(1).strip().lower()
            return f"sm_{re.sub(r'[^a-z0-9]+', '_', node).strip('_')}"
        return "shem_mishmuel"

    cleaned = norm_work_title(raw, skeleton=False)
    cleaned_with_q = _strip_leading_generic_he_title(
        _clean_punct_keep_words(cleaned, strip_quotes=False), with_quotes=True
    )
    cleaned_no_punct = _strip_leading_generic_he_title(
        _clean_punct_keep_words(cleaned, strip_quotes=True), with_quotes=False
    )

    reg = get_works_registry()
    guard_status, guard_ent = reg.check_external_homonym_guard(cleaned)
    if guard_status == "reject":
        return cleaned_no_punct.replace(" ", "_")[:48] or "unknown"
    if guard_status == "redirect" and guard_ent is not None:
        return guard_ent.work_id

    # 1. Lexicon sefer_aliases (with `X על Y` commentator scoping)
    lex_hit = _match_lexicon_sefer_item(cleaned_with_q, cleaned_no_punct)
    if lex_hit is not None:
        wk = str(lex_hit["work_key"])
        if wk == "maharsha_aggadot" and ("הלכות" in cleaned_no_punct or "halach" in cleaned_no_punct):
            return "maharsha_halachot"
        return wk

    # 2. WorksRegistry lookup (for unknown `X על Y` titles, avoid matching RHS against base work)
    reg_query = raw.split(" על ", 1)[0].strip() if " על " in cleaned_no_punct else raw
    if provider:
        ent = reg.lookup_external(provider, reg_query, work_he=reg_query, repo_path=repo_path)
    elif raw.startswith(tuple(k for k in CANONICAL_BOOK_ORDER)) or re.search(r"[A-Za-z]", raw):
        ent = reg.lookup_sefaria(raw) or reg.lookup_external(
            "otzaria", reg_query, work_he=reg_query, repo_path=repo_path
        )
    else:
        ent = reg.lookup_sefaria("", book_he=reg_query) or reg.lookup_external(
            "otzaria", reg_query, work_he=reg_query, repo_path=repo_path
        )
    if ent is not None:
        return ent.work_id

    # 3. Normalized Commentary / Bavli / Tanach fallback
    if " on " in cleaned_no_punct and re.search(r"[a-z]", cleaned_no_punct):
        return cleaned_no_punct.split(" on ", 1)[0].strip().replace(" ", "_")
    base_he = re.sub(
        r"\s+(?:חלק\s+[א-ת]|אורח\s+חיים|יורה\s+דעה|אבן\s+העזר|חושן\s+משפט|בראשית|שמות|ויקרא|במדבר|דברים|על\s+התורה|על\s+הש[\"״]ס).*$",
        "",
        cleaned_no_punct,
    ).strip()
    return (base_he or cleaned_no_punct).replace(" ", "_")[:48] or "unknown"


def resolve_external_book_meta(raw_ref: str, fallback_category: str = "") -> tuple[str, str, str, int] | None:
    """Resolve an external (`Otzaria:`, `JewishBooks:`, `Wikisource:`, `Dicta:`, ...) ref
    into canonical `(corpus_id, book_slug, book_title_he, canonical_order)` when known,
    or None if genuinely unrecognized (preserving clean `ext-<hash>` fallback).
    """
    hrd = _hrd()
    body = _EXT_PREFIX_RE.sub("", (raw_ref or "").strip()).strip()
    if not body:
        return None

    norm_body = norm_quotes(strip_diacritics(body))
    body_no_chunk = re.sub(r"\s*(?:\(קטע[^)]*\))?(?:#\d+)?\s*$", "", norm_body).strip()

    # Special rule 1: Otzaria Bavli Rashi / Tosafot (`תלמוד בבלי ברכות רשי`, `תלמוד בבלי - קידושין - תוספות`)
    m_tb_comm = re.match(
        r'^תלמוד\s+בבלי\s*(?:-\s*)?[א-ת]+(?:\s+[א-ת]+)?\s*(?:-\s*)?(רש"י|רשי|תוספות)$',
        body_no_chunk,
    )
    if m_tb_comm:
        comm_tok = m_tb_comm.group(1)
        if comm_tok == "תוספות":
            return ("rishonim", "tosafot", "תוספות", 8)
        return ("rishonim", "rashi", 'רש"י', 2)

    # Special rule 2: Parenthetical Chassidic/Acharonim Haggadah commentaries (`הגדה של פסח (אבני נזר)/...`)
    if "אבני נזר" in norm_body:
        return ("chassidus_acharonim", "avnei-nezer", "אבני נזר", 1)

    # Special rule 3: `מדרש רבה חומש <חומש>` or `מדרש רבה על <פרשה>` -> specific Midrash Rabbah volume!
    _chumash_he_to_vol = {
        "בראשית": "bereishis",
        "שמות": "shemos",
        "ויקרא": "vayikra",
        "במדבר": "bamidbar",
        "דברים": "devarim",
    }
    m_mrp = re.match(
        r"^(?:ספר\s+)?מדרש\s+רבה\s+(?:על\s+|פרשת\s+|חומש\s+)?([\u05D0-\u05EA\s\"׳״]+?)$",
        body_no_chunk,
    )
    if m_mrp:
        par_he = m_mrp.group(1).strip()
        vol_id = _chumash_he_to_vol.get(par_he)
        if not vol_id:
            _, _, _, parsha_to_vol, _, _ = _he_maps()
            vol_id = parsha_to_vol.get(par_he)
        if vol_id and vol_id in _VOL_CHUMASH_TO_RABBAH:
            return _VOL_CHUMASH_TO_RABBAH[vol_id]

    # Check static `EXTERNAL_HE_BOOK_META` prefixes after stripping leading `ספר ` / `[` / `#...`
    body_clean = norm_work_title(body, skeleton=False)
    body_nosp = re.sub(r"^(?:ספר\s+)", "", body_clean).strip()
    for pref_he, meta_t in hrd.SORTED_EXTERNAL_HE_BOOK_META:
        pn = _norm_check_str(pref_he)
        for cand in (body_clean, body_nosp):
            if cand == pn or cand.startswith((pn + " ", pn + ",")):
                corp_m, slug_m, bk_m, ord_m = meta_t
                if corp_m == "acharonim_chassidus":
                    corp_m = "chassidus_acharonim"
                return corp_m, slug_m, bk_m, ord_m

    # Check matching-lexicon `sefer_aliases` with quote/plene normalization, token boundary & `X על Y` guard
    body_with_q = _strip_leading_generic_he_title(
        _clean_punct_keep_words(body_clean, strip_quotes=False), with_quotes=True
    )
    body_q = _strip_leading_generic_he_title(_clean_punct_keep_words(body_clean, strip_quotes=True), with_quotes=False)
    lex_hit = _match_lexicon_sefer_item(body_with_q, body_q)
    if lex_hit is not None:
        return (
            str(lex_hit["corpus_id"]),
            str(lex_hit["book_slug"]),
            str(lex_hit["canonical_he"]),
            int(lex_hit["order"]),
        )
    return None


def zohar_daf_to_parsha_refs(vol: int, daf_str: str) -> list[str]:
    """Map Zohar volume + Vilna/Mantua daf (`85a`) to candidate Sefaria Parsha titles."""
    m = re.match(r"^(\d+)([ab])$", (daf_str or "").strip().lower())
    if not m:
        return []
    val = int(m.group(1)) + (0.5 if m.group(2) == "b" else 0.0)
    return list(dict.fromkeys(sec for lo, hi, sec in ZOHAR_DAF_RANGES.get(vol, []) if lo <= val <= hi))


_PREFIX_REPLS: tuple[tuple[str, str], ...] = (
    ("Bereshit Rabbah ", "Bereishit Rabbah "),
    ("Bereishit Rabbah ", "Bereshit Rabbah "),
    ("Pri Tzadik", "Peri Tzadik"),
    ("Peri Tzadik", "Pri Tzadik"),
    ("Berakhot ", "Berachot "),
    ("Berachot ", "Berakhot "),
    ("Ta'anit ", "Taanit "),
    ("Taanit ", "Ta'anit "),
    ("Avot ", "Pirkei Avot "),
    ("Avot ", "Mishnah Avot "),
    ("Tamid ", "Mishnah Tamid "),
    ("Chagigah", "Chagiga"),
    ("1 Samuel", "I Samuel"),
    ("2 Samuel", "II Samuel"),
    ("1 Kings", "I Kings"),
    ("2 Kings", "II Kings"),
    ("1 Chronicles", "I Chronicles"),
    ("2 Chronicles", "II Chronicles"),
    ("Kohelet", "Ecclesiastes"),
    ("Tehillim", "Psalms"),
    ("Mishlei", "Proverbs"),
    ("Shir HaShirim", "Song of Songs"),
    ("Eichah", "Eikhah"),
    ("Eikhah", "Eichah"),
    ("Shulchan Aruch, ", "Shulchan Arukh, "),
    ("Shulchan Arukh, ", "Shulchan Aruch, "),
    ("Pesikta d'Rav Kahana", "Pesikta DeRav Kahana"),
    ("Mekhilta d'Rabbi Yishmael", "Mekhilta DeRabbi Yishmael"),
    ("Avot d'Rabbi Natan", "Avot DeRabbi Natan"),
    ("Avot D'Rabbi Natan", "Avot DeRabbi Natan"),
    ("Masekhet Soferim", "Tractate Soferim"),
    ("Baal HaTurim", "Ba'al HaTurim"),
    ("Zohar, Naso", "Zohar, Nasso"),
    ("Zohar, Shelach", "Zohar, Sh'lach"),
    ("Zohar, Ki Tetzei", "Zohar, Ki Teitzei"),
    ("Midrash Tanchuma, Ha'azinu", "Midrash Tanchuma, Haazinu"),
    ("Sha'arei Orah", "Shaarei Orah"),
    ("Sifra, Baraita d'Rabbi Yishmael", "Sifra, Baraita DeRabbi Yishmael"),
    ("Gur Aryeh on Numbers", "Gur Aryeh on Bamidbar"),
    ("Milchamot Hashem on ", "Milchemet Hashem on "),
    ("Milchemet Hashem on ", "Milchamot Hashem on "),
    ("Bayit Chadash, ", "Bach, "),
    ("Pesach Haggadah, Magid,", "Pesach Haggadah, Maggid,"),
    ("Pesach Haggadah, Maggid, ", "Pesach Haggadah, Magid, "),
    ("Machzor Rosh Hashanah, ", "Machzor Rosh Hashanah Ashkenaz, "),
    ("Machzor Rosh Hashanah Ashkenaz, ", "Machzor Rosh Hashanah, "),
    ("Mekhilta DeRabbi Yishmael", "Mekhilta d'Rabbi Yishmael"),
    ("Mekhilta DeRabbi Shimon bar Yochai", "Mekhilta d'Rabbi Shimon bar Yochai"),
    ("Sefer Mitzvot Gadol, Positive", "Sefer Mitzvot Gadol, Positive Commandments"),
    ("Sefer Mitzvot Gadol, Negative", "Sefer Mitzvot Gadol, Negative Commandments"),
    ("Duties of the Heart, Fifth Treatise", "Duties of the Heart, Fifth Treatise on Devotion of All Deeds"),
    ("Duties of the Heart, Second Treatise", "Duties of the Heart, Second Treatise on Examination"),
    ("Hasagot HaRamban on Sefer HaMitzvot, Principle ", "Hasagot HaRamban on Sefer HaMitzvot, Shorashim "),
    ("Hasagot HaRamban on Sefer HaMitzvot, Shoresh ", "Hasagot HaRamban on Sefer HaMitzvot, Shorashim "),
    ("Derishah, Yoreh Deah ", "Drisha on Tur, Yoreh Deah "),
    ("Derishah, Yoreh Deah ", "Derishah on Tur, Yoreh Deah "),
    ("Derishah, Yoreh Deah ", "Drisha, Yoreh Deah "),
    ("Penei Yehoshua on ", "Pnei Yehoshua on "),
    ("Pnei Yehoshua on ", "Penei Yehoshua on "),
    ("Penei Yehoshua ", "Pnei Yehoshua "),
    ("Chiddushei Aggadot, ", "Chiddushei Agadot on "),
    ("Chiddushei Aggadot on ", "Chiddushei Agadot on "),
    ("Chiddushei Agadot on ", "Chidushei Agadot on "),
    ("Chidushei Agadot on ", "Chiddushei Agadot on "),
    ("Chiddushei Halakhot on ", "Chiddushei Halachot on "),
    ("Chiddushei Halachot on ", "Chiddushei Halakhot on "),
    ("Teshuvot HaRashba Part IV ", "Teshuvot haRashba part IV "),
    ("Teshuvot HaRashba, Part IV ", "Teshuvot haRashba part IV "),
    ("Teshuvot HaRashba part IV ", "Teshuvot haRashba part IV "),
    ("Taalumot Chokhmah", "Ta'alumot Chokhmah"),
    ("Ta'alumot Chokhmah", "Taalumot Chochmah"),
    ("Siddur Ashkenaz, Weekday, Shacharit, Amidah, Modim", "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving"),
    (
        "Siddur Ashkenaz, Berachot, Birkat HaMazon",
        "Siddur Ashkenaz, Berachot, Birkat Hanehenin, Eating, Brachot Achronot",
    ),
    ("Siddur Ashkenaz, Shabbat, Zemirot, Mah Yedidut", "Siddur Sefard, Shabbat, Zemirot"),
    (
        "Siddur Ashkenaz, Weekday, Shacharit, Vehu Rachum",
        "Siddur Ashkenaz, Weekday, Shacharit, Preparatory Prayers, Vehu Rachum",
    ),
    ("Mishneh Torah, Substituted Offerings ", "Mishneh Torah, Substitution "),
    ("Mishneh Torah, Wounding and Damaging ", "Mishneh Torah, One Who Injures a Person or Property "),
    (
        "Mishneh Torah, Vessels of the Sanctuary ",
        "Mishneh Torah, Vessels of the Sanctuary and Those Who Serve Therein ",
    ),
    ("Derech Chaim", "Derekh Chayyim"),
    ("Derekh Chayyim", "Derech Chaim"),
    ("Shenei Luchot HaBerit", "Shenei Luchot HaBrit"),
    ("Shenei Luchot HaBrit", "Shenei Luchot HaBerit"),
)


def ref_aliases(sref: str) -> list[str]:
    """Expand a Sefaria English ref into all spelling/edition/Zohar-parsha aliases."""
    s = (sref or "").strip().rstrip(".,;: ")
    if not s:
        return []
    cands = [s]
    for a, b in _PREFIX_REPLS:
        if s.startswith(a):
            cands.append(b + s[len(a) :])
    m_z = re.match(r"^Zohar\s+([123])[:\.](\d+[ab])(?::(\d+))?$", s)
    if m_z:
        vol, daf, seg = m_z.group(1), m_z.group(2), m_z.group(3)
        cands.append(f"Zohar.{vol}.{daf}" + (f".{seg}" if seg else ""))
        cands.append(f"Zohar.{vol}.{daf}")
        cands.extend(zohar_daf_to_parsha_refs(int(vol), daf))
    elif s == "Sefer Mitzvot Gadol":
        cands.append("Sefer Mitzvot Gadol, Positive Commandments")
    extra: list[str] = []
    for cand in cands:
        if "Orach Chaim" in cand:
            extra.append(cand.replace("Orach Chaim", "Orach Chayim"))
        if "Orach Chayim" in cand:
            extra.append(cand.replace("Orach Chayim", "Orach Chaim"))
        if "Yoreh Deah" in cand:
            extra.append(cand.replace("Yoreh Deah", "Yoreh De'ah"))
        if "d'Rabbi" in cand:
            extra.append(cand.replace("d'Rabbi", "DeRabbi"))
        if "d'Rav" in cand:
            extra.append(cand.replace("d'Rav", "DeRav"))
        if "Ha'" in cand:
            extra.append(cand.replace("Ha'", "Ha"))
    cands.extend(extra)
    return list(dict.fromkeys(x for x in cands if x))


def expand_anchor_refs(refs: Iterable[str]) -> set[str]:
    """Expand cited Sefaria refs into aliases + parent chapter/daf/range keys for graph/cocitation lookup."""
    out: set[str] = set()
    for raw in refs:
        s = (raw or "").strip()
        if not s:
            continue
        for r in ref_aliases(s):
            out.add(r)
            if "-" in r or "–" in r:
                m_rng = re.match(r"^(.+?\s+\d+(?:[ab])?(?::\d+)?)\s*[-–]\s*\d+(?:[ab])?(?::\d+)?$", r)
                if m_rng:
                    out.add(m_rng.group(1).strip())
            if ":" in r:
                out.add(r.rsplit(":", 1)[0].strip())
                parts = r.split(":")
                if len(parts) >= 3:
                    out.add(":".join(parts[:2]).strip())
    return {x for x in out if x}


_MIDRASH_PARSHA_CHAPTERS: dict[tuple[str, str], list[str]] = {
    ("Bereshit Rabbah", "Bereshit"): [str(i) for i in range(1, 30)],
    ("Bereshit Rabbah", "Noach"): [str(i) for i in range(30, 39)],
    ("Bereshit Rabbah", "Lech Lecha"): [str(i) for i in range(39, 48)],
    ("Bereshit Rabbah", "Vayera"): [str(i) for i in range(48, 58)],
    ("Bereshit Rabbah", "Chayei Sara"): [str(i) for i in range(58, 63)],
    ("Bereshit Rabbah", "Toldot"): [str(i) for i in range(63, 68)],
    ("Bereshit Rabbah", "Vayetzei"): [str(i) for i in range(68, 75)],
    ("Bereshit Rabbah", "Vayishlach"): [str(i) for i in range(75, 84)],
    ("Bereshit Rabbah", "Vayeshev"): [str(i) for i in range(84, 88)],
    ("Bereshit Rabbah", "Miketz"): [str(i) for i in range(88, 92)],
    ("Bereshit Rabbah", "Vayigash"): [str(i) for i in range(92, 96)],
    ("Bereshit Rabbah", "Vayechi"): [str(i) for i in range(96, 101)],
}

_CROSS_WORK_HE_TO_SEFARIA: list[tuple[str, list[str]]] = [
    ('פירוש הרמ"ז על הזוהר', ["Mikdash Melekh, RaMaZ Commentary on Zohar"]),
    ('פירוש הרמ"ז', ["Mikdash Melekh, RaMaZ Commentary on Zohar"]),
    ('פירוש הרמב"ן על שיר השירים', ["Ezra ben Solomon on Song of Songs"]),
    ("מאמר קדמונים", ["Mivchar HaPeninim", "Mivchar HaPeninim 1:3"]),
    ("תפארת שלמה", ["Tiferet Shlomo"]),
    ('חידושי הרי"ם על התורה', ["Chiddushei HaRim on Torah"]),
    ('חידושי הרי"ם', ["Chiddushei HaRim on Torah"]),
    ('אגרות הרמב"ם', ["Iggerot HaRambam", "Teshuvot HaRambam"]),
    ('השגות הרמב"ן על ספר המצוות', ["Hasagot HaRamban on Sefer HaMitzvot, Shorashim"]),
    (
        "חובות הלבבות",
        [
            "Duties of the Heart, Fifth Treatise on Devotion of All Deeds",
            "Duties of the Heart, Second Treatise on Examination 5",
        ],
    ),
    ("עשרה מאמרות", ["Asarah Maamarot", "Asarah Maamarot, Ma'amar Chikur Din"]),
    ("מאמר חקור דין", ["Asarah Maamarot, Ma'amar Chikur Din"]),
    ("ספר חקור דין", ["Asarah Maamarot, Ma'amar Chikur Din"]),
    ("שערי אורה", ["Sha'arei Orah", "Sha'arei Orah, Gate 1"]),
    ("מגלה עמוקות", ["Megalleh Amukkot"]),
    ("פנים יפות", ["Panim Yafot"]),
    ("עבודת ישראל", ["Avodat Yisrael"]),
    ("תעלומות חכמה", ["Taalumot Chokhmah", "Taalumot Chochmah"]),
    (
        'ספר מצוות גדול (סמ"ג)',
        ["Sefer Mitzvot Gadol, Positive Commandments", "Sefer Mitzvot Gadol, Rabbinic Commandments, Chanukah"],
    ),
    (
        "ספר מצוות גדול",
        ["Sefer Mitzvot Gadol, Positive Commandments", "Sefer Mitzvot Gadol, Rabbinic Commandments, Chanukah"],
    ),
    ('סמ"ג', ["Sefer Mitzvot Gadol, Positive Commandments", "Sefer Mitzvot Gadol, Rabbinic Commandments, Chanukah"]),
    ("ספר העיטור", ["Sefer HaIttur"]),
    ('ב"ח', ["Bach, Orach Chayim", "Bach, Orach Chaim", "Bach, Yoreh De'ah"]),
    ("בית חדש", ["Bach, Orach Chayim", "Bach, Orach Chaim", "Bach, Yoreh De'ah"]),
    ("שער הכוונות", ["Sha'ar HaKavanot"]),
    ("שער הפסוקים", ["Sha'ar HaPesukim"]),
    ("פרי עץ חיים", ["Pri Etz Chaim"]),
    ("זוהר חדש", ["Zohar Chadash"]),
    ("תיקוני זוהר", ["Tikkunei Zohar"]),
    ("אוצר מדרשים", ["Otzar Midrashim"]),
    ("מדרש אגדה", ["Midrash Aggadah"]),
    ("פסיקתא רבתי", ["Pesikta Rabbati"]),
    (
        "פיוט מעוז צור",
        ["Siddur Ashkenaz, Festivals, Chanukah, Candle Lighting, Ma'oz Tzur", "Siddur Sefard, Chanukah, Ma'oz Tzur"],
    ),
    (
        "ברכת המזון (נוסח אשכנז)",
        [
            "Siddur Ashkenaz, Berachot, Birkat Hanehenin, Eating, Brachot Achronot",
            "Siddur Ashkenaz, Berachot, Birkat HaMazon",
        ],
    ),
    ("זמירות שבת", ["Siddur Sefard, Shabbat, Zemirot", "Zemirot Shabbat"]),
    ("תפילת מוסף למועדים", ["Siddur Ashkenaz, Festivals, Musaf for Festivals, Amidah, Kedushat HaYom"]),
    ("תפילת תחנון", ["Siddur Ashkenaz, Weekday, Shacharit, Tachanun", "Siddur Sefard, Weekday Shacharit, Tachanun"]),
    ("תפילת על הנסים", ["Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving, Al HaNissim"]),
    ("סידור, על הנסים", ["Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving, Al HaNissim"]),
    ('מהר"ל, נר מצוה', ["Ner Mitzvah"]),
    ("מהר\"ל, גבורות ה'", ["Gevurot Hashem"]),
    ('מהר"ל, נצח ישראל', ["Netzach Yisrael"]),
    ('מהר"ל, תפארת ישראל', ["Tiferet Yisrael"]),
    ('מהר"ל, נתיבות עולם', ["Netivot Olam"]),
    ('מהר"ל, דרך חיים', ["Derech Chaim", "Derekh Chayyim"]),
    ('מהר"ל, באר הגולה', ["Be'er HaGolah"]),
    ('מהר"ל, אור חדש', ["Ohr Chadash", "Or Chadash"]),
    ('מהר"ל, גור אריה', ["Gur Aryeh"]),
    ('מהר"ל, חידושי אגדות', ["Chidushei Agadot"]),
    ("נר מצוה", ["Ner Mitzvah"]),
    ("נצח ישראל", ["Netzach Yisrael"]),
    ("תפארת ישראל", ["Tiferet Yisrael"]),
    ("נתיבות עולם", ["Netivot Olam"]),
    ("גבורות ה'", ["Gevurot Hashem"]),
    ("גור אריה", ["Gur Aryeh"]),
    ("שפת אמת", ["Sefat Emet"]),
    ("פרי צדיק", ["Peri Tzadik", "Pri Tzadik"]),
    ("קדושת לוי", ["Kedushat Levi"]),
    ("נועם אלימלך", ["Noam Elimelech"]),
    ("מאור ושמש", ["Maor VaShemesh"]),
    ("בני יששכר", ["Bnei Yissaschar"]),
    ("שני לוחות הברית", ["Shenei Luchot HaBerit", "Shenei Luchot HaBrit"]),
    ('של"ה', ["Shenei Luchot HaBerit", "Shenei Luchot HaBrit"]),
    ("אור החיים", ["Or HaChaim"]),
    ("כלי יקר", ["Kli Yakar"]),
    ("ספורנו", ["Sforno"]),
    ("נפש החיים", ["Nefesh HaChayim"]),
    ("כוזרי", ["Kuzari"]),
    ("מורה נבוכים", ["Moreh Nevukhim"]),
    ("מסילת ישרים", ["Mesillat Yesharim"]),
]


def _parse_he_locators(rest: str, *, is_talmud: bool = False) -> list[str]:
    _, _, he_parsha, _, _, _ = _he_maps()
    r = norm_quotes(rest).strip(" .,:;-")
    if not r:
        return []
    if is_talmud and re.match(r"^פ[\"׳]?[\u05D0-\u05EA]{1,2}$", r):
        return []
    m_daf = re.match(r"^([\u05D0-\u05EA\"\']+)\s+ע[\"\']?([אב])(?::(.+))?$", r)
    if m_daf:
        dn = parse_hebrew_gematria(m_daf.group(1))
        if dn:
            side = "a" if m_daf.group(2) == "א" else "b"
            tail_s = ""
            if m_daf.group(3):
                nums = [parse_hebrew_gematria(p) for p in m_daf.group(3).split(":")]
                if all(nums):
                    tail_s = ":" + ":".join(str(x) for x in nums if x)
            return [f"{dn}{side}{tail_s}"]
    m_ph = re.match(r"^(?:פרק\s+|פ[\"\']?)([\u05D0-\u05EA\"\']+)\s+(?:הלכה\s+|ה[\"\']?)([\u05D0-\u05EA\"\']+)$", r)
    if m_ph:
        p_n = parse_hebrew_gematria(m_ph.group(1))
        h_n = parse_hebrew_gematria(m_ph.group(2))
        if p_n and h_n:
            return [f"{p_n}:{h_n}"]
    m_pr = re.match(r"^פרק\s+([\u05D0-\u05EA\"\']+)$", r)
    if m_pr:
        pn = parse_hebrew_gematria(m_pr.group(1))
        if pn:
            return [str(pn)]
    if ":" in r:
        parts = [parse_hebrew_gematria(p) for p in r.split(":")]
        if all(parts) and parts:
            return [":".join(str(p) for p in parts if p)]
    sn = parse_hebrew_gematria(r)
    if sn:
        if is_talmud:
            return [f"{sn}a", f"{sn}b"]
        return [str(sn)]
    r_par = r.removeprefix("פרשת ").strip()
    if r_par in he_parsha:
        return [he_parsha[r_par]]
    return []


def repair_malformed_sefaria_refs(display_ref_he: str, requested_refs: Sequence[str] | None = None) -> list[str]:
    """Repair known malformed Sefaria refs (`Positive Commandments Commandments`, Kitvei HaAri commas, etc.)."""
    repaired: list[str] = []
    for raw in requested_refs or ():
        rr = (raw or "").strip()
        if not rr or _EXT_PREFIX_RE.match(rr):
            continue
        repaired.append(rr)
        dedup_tail = re.sub(r"\b([A-Za-z']+)\s+\1\b$", r"\1", rr)
        if dedup_tail != rr:
            repaired.append(dedup_tail)
        for base in ("Sha'ar HaKavanot", "Sha'ar HaPesukim", "Pri Etz Chaim", "Sefer Mitzvot Gadol"):
            if rr.startswith(base + " ") and not rr.startswith(base + ","):
                tail = rr[len(base) + 1 :].strip()
                if tail and not tail[0].isdigit():
                    repaired.append(f"{base}, {tail}")
                    if tail.startswith("Inyan "):
                        repaired.append(f"{base}, Sermons on {tail.removeprefix('Inyan ').strip()}")
                    if base == "Sha'ar HaPesukim" and tail in ("Shmini", "Shemini"):
                        repaired.append("Sha'ar HaPesukim, Leviticus, Shemini")
                    if base == "Sha'ar HaPesukim" and tail in ("Shemot", "Exodus"):
                        repaired.append("Sha'ar HaPesukim, Exodus")
        m_mr = re.match(r"^(Bereshit Rabbah),\s*(.+)$", rr)
        if m_mr:
            repaired.extend(
                f"{m_mr.group(1)} {ch_num}"
                for ch_num in _MIDRASH_PARSHA_CHAPTERS.get((m_mr.group(1), m_mr.group(2).strip()), [])
            )

    disp_sq = _strip_quotes_lower(display_ref_he)
    if ("ליקוטי תורה" in disp_sq or "לקוטי תורה" in disp_sq) and ("ארי" in disp_sq or "ויטאל" in disp_sq):
        repaired.extend(["Sefer HaLikutim", "Sha'ar HaPesukim", "Sha'ar HaKavanot"])
    if "תחנון" in disp_sq:
        repaired.extend(
            [
                "Siddur Ashkenaz, Weekday, Shacharit, Tachanun",
                "Siddur Sefard, Weekday Shacharit, Tachanun",
            ]
        )
    return list(dict.fromkeys(r for r in repaired if r))


def hebrew_display_to_sefaria_refs(display_ref_he: str, requested_refs: Sequence[str] | None = None) -> list[str]:
    """Translate any Hebrew citation display ref into candidate Sefaria English refs (all 83 Hilchot, all 54 Parshiyot, Bavli, Tanach, Zohar, Rishonim)."""
    he_bavli, he_tanach, he_parsha, parsha_to_vol, rambam_hilchot, midrash_rabbah = _he_maps()
    inputs = [display_ref_he] + [
        rr for rr in (requested_refs or ()) if rr and not _EXT_PREFIX_RE.match(rr) and not re.search(r"[A-Za-z]", rr)
    ]
    out: list[str] = []

    for raw in inputs:
        s = norm_quotes(strip_diacritics(raw)).strip()
        if not s:
            continue

        # 1. Zohar Vol+Daf (`זוהר הקדוש ח"ב דף פ"ה ע"א`)
        m_zd = re.match(r'^זוהר(?:\s+הקדוש)?\s+ח["\']?([אבג])\s+דף\s+([\u05D0-\u05EA\"\']+)\s*(?:ע["\']?([אב]))?$', s)
        if m_zd:
            vol = {"א": 1, "ב": 2, "ג": 3}[m_zd.group(1)]
            dn = parse_hebrew_gematria(m_zd.group(2))
            if dn:
                sides = ["a" if m_zd.group(3) == "א" else "b"] if m_zd.group(3) else ["a", "b"]
                for sd in sides:
                    out.append(f"Zohar {vol}:{dn}{sd}")
                    out.extend(zohar_daf_to_parsha_refs(vol, f"{dn}{sd}"))
            continue

        # 2. Zohar Parsha (`זוהר הקדוש, שלח לך`)
        m_zp = re.match(r"^זוהר\s+הקדוש,\s*(.+)$", s)
        if m_zp:
            tail = m_zp.group(1).strip()
            if "מדרש הנעלם" in tail:
                out.extend(["Zohar, Midrash HaNe'elam", "Zohar Chadash"])
            else:
                if tail in he_parsha:
                    out.append(f"Zohar, {he_parsha[tail]}")
                else:
                    matched_zp = False
                    for he_p in sorted(he_parsha.keys(), key=len, reverse=True):
                        if tail.startswith(he_p + " "):
                            num_part = tail[len(he_p) :].strip()
                            locs = _parse_he_locators(num_part)
                            en_p = he_parsha[he_p]
                            out.extend(f"Zohar, {en_p} {loc}" for loc in locs) if locs else out.append(f"Zohar, {en_p}")
                            matched_zp = True
                            break
                    if not matched_zp:
                        par_part, _, num_part = tail.partition(" ")
                        if par_part in he_parsha:
                            locs = _parse_he_locators(num_part)
                            en_p = he_parsha[par_part]
                            out.extend(f"Zohar, {en_p} {loc}" for loc in locs) if locs else out.append(f"Zohar, {en_p}")
            continue

        # 3. Cross-work titles
        for he_pref, srefs_c in _CROSS_WORK_HE_TO_SEFARIA:
            if s == he_pref or s.startswith((he_pref + " ", he_pref + ",")):
                rem = s[len(he_pref) :].strip(" ,")
                locs = _parse_he_locators(rem)
                for base_sr in srefs_c:
                    out.append(base_sr)
                    if locs and not re.search(r"\d$", base_sr):
                        out.extend(f"{base_sr} {lc}" for lc in locs)
                if "חובות הלבבות" in s and any(lc.startswith("5") for lc in locs):
                    out.append("Duties of the Heart, Second Treatise on Examination 5")
                if 'השגות הרמב"ן' in s:
                    m_sh = re.search(r"שורש\s+([\u05D0-\u05EA\"\']+)", rem)
                    if m_sh and parse_hebrew_gematria(m_sh.group(1)):
                        out.append(
                            f"Hasagot HaRamban on Sefer HaMitzvot, Shorashim {parse_hebrew_gematria(m_sh.group(1))}"
                        )
                break

        # 4. Bach / Shulchan Arukh section + siman (`ב"ח, אורח חיים תר"ע`, `שו"ע או"ח תרע"א`)
        m_code = re.match(
            r'^(ב["\']?ח|שולחן ערוך|שלחן ערוך|שו["\']?ע|טור|בית יוסף|ט["\']?ז|מג["\']?א)(?:,\s*|\s+)(.+)$', s
        )
        if m_code:
            wk_tok, code_tail = m_code.group(1), m_code.group(2).strip()
            wk_prefixes = {
                'ב"ח': ("Bach, ",),
                "בח": ("Bach, ",),
                "שולחן ערוך": ("Shulchan Arukh, ",),
                "שלחן ערוך": ("Shulchan Arukh, ",),
                'שו"ע': ("Shulchan Arukh, ",),
                "טור": ("Tur, ",),
                "בית יוסף": ("Beit Yosef, ",),
                'ט"ז': ("Turei Zahav on Shulchan Arukh, ",),
                'מג"א': ("Magen Avraham ",),
            }.get(wk_tok, ())
            for ch_he, ch_en_list in (
                ("אורח חיים", ("Orach Chayim", "Orach Chaim")),
                ('או"ח', ("Orach Chayim", "Orach Chaim")),
                ("יורה דעה", ("Yoreh De'ah", "Yoreh Deah")),
                ('יו"ד', ("Yoreh De'ah", "Yoreh Deah")),
                ("אבן העזר", ("Even HaEzer",)),
                ('אה"ע', ("Even HaEzer",)),
                ("חושן משפט", ("Choshen Mishpat",)),
                ('חו"מ', ("Choshen Mishpat",)),
            ):
                if code_tail == ch_he or code_tail.startswith((ch_he + " ", ch_he + ",")):
                    c_locs = _parse_he_locators(code_tail[len(ch_he) :].strip(" ,"))
                    for wp in wk_prefixes:
                        for ch_en in ch_en_list:
                            base = f"{wp}{ch_en}".strip(", ")
                            if c_locs:
                                out.extend(f"{base} {lc}" for lc in c_locs)
                            out.append(base)
                    break

        # 5. Kitvei HaAri specific parsha & derush sections
        if s.startswith("שער הפסוקים"):
            rem_sp = s[len("שער הפסוקים") :].strip(" ,")
            for lc in _parse_he_locators(rem_sp):
                out.append(f"Sha'ar HaPesukim, Parashat {lc}")
                if lc in ("Shmini", "Shemini"):
                    out.extend(["Sha'ar HaPesukim, Parashat Shmini", "Sha'ar HaPesukim, Parashat Shemini"])
                elif lc == "Ha'azinu":
                    out.append("Sha'ar HaPesukim, Parashat Haazinu")
        if s.startswith("שער הכוונות"):
            if "ראש חודש" in s or 'ר"ח' in s:
                out.extend(["Sha'ar HaKavanot, Sermons on Rosh Chodesh", "Sha'ar HaKavanot, Inyan Rosh Chodesh"])
            if "חנוכה" in s:
                out.append("Sha'ar HaKavanot, Sermons on Hanukkah")
            if "קריאת שמע" in s or 'ק"ש' in s:
                out.append("Sha'ar HaKavanot, Sermons on Intentions of the Shema Recitation")

        # 6. Midrash Rabbah (including Parsha-scoped `מדרש רבה, ויקהל`)
        for mr_he, mr_en in sorted(midrash_rabbah.items(), key=lambda kv: -len(kv[0])):
            if s == mr_he or s.startswith((mr_he + " ", mr_he + ",")):
                rem = s[len(mr_he) :].strip(" ,")
                locs = _parse_he_locators(rem)
                if locs:
                    for lc in locs:
                        out.append(f"{mr_en}, {lc}" if lc[0].isalpha() else f"{mr_en} {lc}")
                        out.extend(f"{mr_en} {ch_num}" for ch_num in _MIDRASH_PARSHA_CHAPTERS.get((mr_en, lc), []))
                out.append(mr_en)

        # 7. Rambam Mishneh Torah (ALL 83 Hilchot!)
        if s.startswith(('רמב"ם, ', 'רמב"ם ', "משנה תורה, ")):
            rem_r = re.sub(r'^(?:רמב"ם|משנה תורה)[,\s]+', "", s).strip()
            for hh_he, hh_en in sorted(rambam_hilchot.items(), key=lambda kv: -len(kv[0])):
                if rem_r == hh_he or rem_r.startswith(hh_he + " "):
                    loc_r = _parse_he_locators(rem_r[len(hh_he) :].strip())
                    if loc_r:
                        out.extend(f"{hh_en} {lc}" for lc in loc_r)
                    out.append(hh_en)
                    break

        # 8. Torah & Chumash commentators across ALL 5 Chumashim & 54 Parshiyot
        m_rn = re.match(
            r'^(?:פירוש\s+)?(רמב"ן|ספורנו|אור החיים|כלי יקר|רבנו בחיי|רבינו בחיי|בעל הטורים|אלשיך)(?:,\s*|\s+על\s+)(.+)$',
            s,
        )
        if m_rn:
            comm_en = {
                'רמב"ן': "Ramban on ",
                "ספורנו": "Sforno on ",
                "אור החיים": "Or HaChaim on ",
                "כלי יקר": "Kli Yakar on ",
                "רבנו בחיי": "Rabbeinu Bahya, ",
                "רבינו בחיי": "Rabbeinu Bahya, ",
                "בעל הטורים": "Ba'al HaTurim, ",
                "אלשיך": "Alshich on ",
            }[m_rn.group(1)]
            rem_rn = m_rn.group(2).strip()
            if rem_rn.startswith("התורה"):
                par_tok = rem_rn.split(",", 1)[1].strip() if "," in rem_rn else ""
                for lc in _parse_he_locators(par_tok):
                    vol_id = parsha_to_vol.get(lc)
                    chum_en = {
                        "bereishis": "Genesis",
                        "shemos": "Exodus",
                        "vayikra": "Leviticus",
                        "bamidbar": "Numbers",
                        "devarim": "Deuteronomy",
                    }.get(vol_id or "")
                    if chum_en:
                        out.append(
                            f"{comm_en.rstrip(', ')}{' on ' if not comm_en.endswith(('on ', ', ')) else ''}{chum_en}"
                        )
            else:
                for bk_he, bk_en in he_tanach.items():
                    if rem_rn == bk_he or rem_rn.startswith(bk_he + " "):
                        locs = _parse_he_locators(rem_rn[len(bk_he) :].strip())
                        out.extend(f"{comm_en}{bk_en} {lc}" for lc in locs) if locs else out.append(f"{comm_en}{bk_en}")

        # 9. Rashi on Tanach or Talmud
        m_rashi = re.match(r'^(?:פירוש\s+)?רש"י(?:,\s*(?:מסכת\s+)?|\s+על\s+)(.+)$', s)
        if m_rashi:
            target_r = m_rashi.group(1).strip()
            for tr_he, tr_en in he_bavli.items():
                if target_r == tr_he or target_r.startswith(tr_he + " "):
                    locs = _parse_he_locators(target_r[len(tr_he) :].strip(), is_talmud=True)
                    out.extend(f"Rashi on {tr_en} {lc}" for lc in locs) if locs else out.append(f"Rashi on {tr_en}")
            for bk_he, bk_en in he_tanach.items():
                if target_r == bk_he or target_r.startswith((bk_he + " ", bk_he + ",")):
                    rem_b = target_r[len(bk_he) :].strip(" ,")
                    locs = _parse_he_locators(rem_b)
                    out.extend(f"Rashi on {bk_en} {lc}" for lc in locs if lc and lc[0].isdigit())
                    out.append(f"Rashi on {bk_en}")

        # 10. Direct Tanach verses (`תהלים קי"ח:ה'`, `בראשית ל"ז:א'`)
        for bk_he, bk_en in sorted(he_tanach.items(), key=lambda kv: -len(kv[0])):
            if s.startswith(bk_he + " "):
                locs = _parse_he_locators(s[len(bk_he) :].strip())
                if locs and any(lc[0].isdigit() for lc in locs):
                    out.extend(f"{bk_en} {lc}" for lc in locs)
                break

        # 11. Midrash Tanchuma
        m_tan = re.match(r"^(?:מדרש\s+)?תנחומא,\s*(.+)$", s)
        if m_tan:
            t_tail = m_tan.group(1).strip()
            p_part, _, n_part = t_tail.partition(" ")
            en_p = he_parsha.get(t_tail) or he_parsha.get(p_part)
            if en_p:
                locs = _parse_he_locators(n_part)
                out.extend(f"Midrash Tanchuma, {en_p} {lc}" for lc in locs) if locs else out.append(
                    f"Midrash Tanchuma, {en_p}"
                )
                if en_p == "Ha'azinu":
                    out.extend(f"Midrash Tanchuma, Haazinu {lc}" for lc in locs) if locs else out.append(
                        "Midrash Tanchuma, Haazinu"
                    )

        # 12. Bavli & Yerushalmi tractates
        m_yr = re.match(r"^תלמוד ירושלמי,\s*(?:מסכת\s+)?(.+)$", s)
        if m_yr:
            rem_y = m_yr.group(1).strip()
            for tr_he, tr_en in he_bavli.items():
                if rem_y == tr_he or rem_y.startswith(tr_he + " "):
                    locs = _parse_he_locators(rem_y[len(tr_he) :].strip())
                    out.extend(f"Jerusalem Talmud {tr_en} {lc}" for lc in locs) if locs else out.append(
                        f"Jerusalem Talmud {tr_en}"
                    )
        else:
            bav_tail = re.sub(r"^תלמוד בבלי,\s*(?:מסכת\s+)?", "", s).strip()
            for tr_he, tr_en in he_bavli.items():
                if bav_tail == tr_he or bav_tail.startswith(tr_he + " "):
                    locs = _parse_he_locators(bav_tail[len(tr_he) :].strip(), is_talmud=True)
                    out.extend(f"{tr_en} {lc}" for lc in locs) if locs else out.append(tr_en)
                    break

        # 13. Bavli commentaries
        for c_pat, c_en_pref in (
            (r'^מהרש"א,\s*(?:חידושי|חדושי)\s+אגדות\s+(.+)$', "Chiddushei Agadot on "),
            (r"^(?:חידושי|חדושי)\s+אגדות\s+(?:על\s+)?(.+)$", "Chiddushei Agadot on "),
            (r"^תוספות\s+על\s+(.+)$", "Tosafot on "),
            (r"^פני יהושע\s+על\s+(.+)$", "Pnei Yehoshua on "),
            (r'^חידושי הר"ן\s+על\s+(.+)$', "Chiddushei HaRan on "),
            (r'^ריטב"א\s+על\s+(.+)$', "Ritva on "),
            (r"^מלחמת השם\s+על\s+(.+)$", "Milchemet Hashem on "),
        ):
            m_cm = re.match(c_pat, s)
            if m_cm:
                rem_c = m_cm.group(1).strip().removeprefix("מסכת ").strip()
                for tr_he, tr_en in he_bavli.items():
                    if rem_c == tr_he or rem_c.startswith(tr_he + " "):
                        locs = _parse_he_locators(rem_c[len(tr_he) :].strip(), is_talmud=True)
                        out.extend(f"{c_en_pref}{tr_en} {lc}" for lc in locs) if locs else out.append(
                            f"{c_en_pref}{tr_en}"
                        )
                        break

    for cand in repair_malformed_sefaria_refs(display_ref_he, requested_refs):
        if cand not in out:
            out.append(cand)

    expanded: list[str] = []
    for cand in out:
        expanded.extend(ref_aliases(cand))
    return list(dict.fromkeys(x for x in expanded if x))


_ORAL_FAMILY_WORKS: tuple[str, ...] = tuple(sorted(get_works_registry().homonym_guards.oral_family_works))


def is_work_consistent(
    display_ref_he: str,
    requested_refs: Sequence[str],
    cand_ref: str,
    cand_work_he: str,
    cand_cat: str,
    cand_provider: str,
) -> tuple[bool, bool]:
    """Unified validator ensuring candidate source genuinely matches the cited work/tradition.

    Returns `(is_consistent, requires_extra_strict_threshold)`.
    Combines homonym exclusions (Siddur Torat Emet, Chabad vs Arizal Likkutei Torah,
    Bayit Chadash vs Rabbeinu Bahya/Yishtabach, Maharal vs Maharsha), canonical
    Sefer alias families, and generic category scoping.
    """
    disp_norm = _norm_check_str(display_ref_he)
    cand_ref_l = _norm_check_str(cand_ref)
    cand_work_l = _norm_check_str(cand_work_he)
    cand_ref_sq = _strip_quotes_lower(cand_ref)
    cand_work_sq = _strip_quotes_lower(cand_work_he)
    disp_sq = _strip_quotes_lower(display_ref_he)
    req_all = " ".join(_norm_check_str(r) for r in requested_refs)

    # 1. Oral / family Chassidic traditions
    for ow in _ORAL_FAMILY_WORKS:
        ow_n = _norm_check_str(ow)
        if disp_norm == ow_n or disp_norm.startswith((ow_n + " ", ow_n + " (")):
            if ow_n in cand_work_l or ow_n in cand_ref_l:
                return True, True
            if "אבני נזר" in ow_n and ("avnei nezer" in cand_ref_l or "אגלי טל" in cand_work_l):
                return True, True
            return False, True

    # 1b. Supercommentary guard: ONLY when the query requests a base work itself (without `" על "`
    # or a named supercommentary), reject `"<Commentary> on <BaseWork>"` and Hebrew `"<Commentary> על <BaseWork>"`
    # candidates while leaving standalone commentary queries (`"כסף משנה"`, `"מגיד משנה"`, `'רש"י'`) untouched.
    _super_bases: tuple[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]], ...] = (
        (("זוהר", 'זוה"ק', "zohar"), ("zohar",), ("זוהר", "הזוהר")),
        (('רמב"ם', "רמבם", "משנה תורה", "mishneh torah"), ("mishneh torah",), ("משנה תורה", 'רמב"ם', "רמבם")),
        (
            (
                "מדרש רבה",
                "בראשית רבה",
                "שמות רבה",
                "ויקרא רבה",
                "במדבר רבה",
                "דברים רבה",
                "שיר השירים רבה",
                "רות רבה",
                "איכה רבה",
                "קהלת רבה",
                "אסתר רבה",
                "תנחומא",
                "פרקי דרבי אליעזר",
                'פדר"א',
            ),
            (
                "bereshit rabbah",
                "bereishit rabbah",
                "shemot rabbah",
                "vayikra rabbah",
                "bamidbar rabbah",
                "devarim rabbah",
                "shir hashirim rabbah",
                "ruth rabbah",
                "eichah rabbah",
                "eikhah rabbah",
                "kohelet rabbah",
                "esther rabbah",
                "midrash tanchuma",
                "pirkei derabbi eliezer",
            ),
            ("רבה", "תנחומא", "פרקי דרבי אליעזר"),
        ),
    )
    if " על " not in disp_norm:
        for _q_pats, _en_bases, _he_bases in _super_bases:
            if any(p in disp_norm or p in req_all or _strip_quotes_lower(p) in disp_sq for p in _q_pats):
                _en_alt = "|".join(re.escape(b) for b in _en_bases)
                _he_alt = "|".join(re.escape(b) for b in _he_bases)
                _m_en = re.match(rf"^([a-z0-9'\" .-]+?)\s+on\s+(?:{_en_alt})\b", cand_ref_l)
                if _m_en is not None:
                    _comm_toks = [
                        t
                        for t in re.findall(r"[a-z]{3,}", _m_en.group(1).strip())
                        if t not in ("perush", "commentary", "sefer", "the")
                    ]
                    if _comm_toks and not any(t in req_all or t in disp_norm for t in _comm_toks):
                        return False, False
                _m_he = re.search(rf"\S+\s+על\s+(?:ה)?(?:\S+\s+)?(?:{_he_alt})", f"{cand_ref_l} {cand_work_l}")
                if _m_he is not None:
                    return False, False

    # 2. Zohar vs Tikkunei Zohar separation
    if "תיקוני" in disp_norm or "tikkunei" in req_all:
        return ("tikkunei" in cand_ref_l or "תיקוני" in cand_work_l), False
    if "זוהר" in disp_norm or 'זוה"ק' in disp_norm or "zohar" in req_all:
        if "tikkunei" in cand_ref_l or "תיקוני" in cand_work_l:
            return False, False
        return ("zohar" in cand_ref_l or "זוהר" in cand_work_l), False

    # 2b. Arizal Likkutei Torah vs Alter Rebbe Likkutei Torah
    if ("ליקוטי תורה" in disp_sq or "לקוטי תורה" in disp_sq) and ("ארי" in disp_sq or "ויטאל" in disp_sq):
        if any(k in cand_work_sq or k in cand_ref_sq for k in ("שניאור", "אדמור הזקן", "alter rebbe", "בעל התניא")):
            return False, False
        if cand_ref_l.startswith("likkutei torah,") and not any(k in cand_work_sq for k in ("ארי", "ויטאל")):
            return False, False

    # 2c. Explicit ב"ח (Bayit Chadash) homonym guard
    is_bach_query = (
        'ב"ח' in disp_norm
        or "בית חדש" in disp_sq
        or "bayit chadash" in req_all
        or bool(re.search(r"(?:^|[^a-z])bach(?:[^a-z]|$)", req_all))
        or disp_sq == "בח"
        or disp_sq.startswith("בח ")
    )
    if is_bach_query:
        if any(
            neg in cand_ref_l or neg in cand_work_sq
            for neg in ("bahya", "rabbeinu bahya", "רבינו בחיי", "בחיי", "mivchar", "מבחר")
        ):
            return False, False
        is_bach_cand = (
            'ב"ח' in cand_work_l
            or 'ב"ח' in cand_ref_l
            or "בית חדש" in cand_work_sq
            or "bayit chadash" in cand_ref_l
            or "bayit chadash" in cand_work_l
            or bool(re.search(r"(?:^|[^a-z])bach(?:[^a-z]|$)", cand_ref_l))
            or bool(re.search(r"(?:^|[^a-z])bach(?:[^a-z]|$)", cand_work_l))
        )
        return is_bach_cand, False

    # 2d. Maharal explicit guard (exclude Maharsha Chiddushei Aggadot)
    is_maharal_query = "מהרל" in disp_sq or any(
        k in disp_norm or k in req_all
        for k in (
            'מהר"ל',
            "maharal",
            "נר מצוה",
            "ner mitzvah",
            "נצח ישראל",
            "netzach yisrael",
            "תפארת ישראל",
            "tiferet yisrael",
            "גבורות ה'",
            "gevurot hashem",
            "נתיבות עולם",
            "netivot olam",
            "גור אריה",
            "gur aryeh",
            "באר הגולה",
            "be'er hagolah",
            "אור חדש",
            "ohr chadash",
            "or chadash",
            "דרך חיים",
            "derech chaim",
            "derekh chayyim",
        )
    )
    if is_maharal_query:
        if cand_cat == "maharal":
            return True, False
        if ("אגדות" in cand_work_sq or "agadot" in cand_ref_l or "aggadot" in cand_ref_l) and not (
            "מהרל" in cand_work_sq or "מהרל" in cand_ref_sq or "maharal" in cand_ref_l
        ):
            return False, False
        is_maharal_cand = any(
            tp in cand_ref_l
            or tp in cand_work_l
            or _strip_quotes_lower(tp) in cand_ref_sq
            or _strip_quotes_lower(tp) in cand_work_sq
            for tp in (
                "maharal",
                'מהר"ל',
                "מהרל",
                "נר מצוה",
                "ner mitzvah",
                "נצח ישראל",
                "netzach yisrael",
                "תפארת ישראל",
                "tiferet yisrael",
                "גבורות",
                "gevurot",
                "נתיבות עולם",
                "netivot olam",
                "גור אריה",
                "gur aryeh",
                "דרך חיים",
                "derech chaim",
                "derekh chayyim",
                "באר הגולה",
                "be'er hagolah",
                "אור חדש",
                "ohr chadash",
                "or chadash",
                "דרשות מהר",
                "drashot maharal",
                "דרוש על התורה",
                "derush al hatorah",
                "דרשת שבת הגדול",
                "derashat shabbat hagadol",
                "חידושי אגדות למהר",
            )
        )
        return is_maharal_cand, False

    # 3. Compound / attributed specific work markers (must precede generic author stems)
    specific_markers: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
        (
            ('פירוש רש"י על בראשית רבה',),
            ("rashi on bereishit rabbah", "rashi on bereshit rabbah", 'רש"י על בראשית רבה', "רשי על בראשית רבה"),
        ),
        (
            ('פירוש הרמב"ן על שיר השירים',),
            ("ezra ben solomon on song of songs", "עזרא בן שלמה", "song of songs", "שיר השירים"),
        ),
        (('השגות הרמב"ן',), ("hasagot haramban", "השגות הרמבן", 'השגות הרמב"ן')),
        (
            ('אגרות הרמב"ם', "אגרות הרמבם"),
            ("iggerot harambam", "teshuvot harambam", "אגרות הרמבם", 'אגרות הרמב"ם', 'שו"ת הרמב"ם'),
        ),
        (('פירוש הרמ"ז', 'הרמ"ז על הזוהר', "פירוש הרמז"), ("mikdash melekh", "ramaz", "מקדש מלך", "רמז", 'רמ"ז')),
        (("מאמר קדמונים",), ("mivchar hapeninim", "מבחר הפנינים", "מאמר קדמונים")),
        (("תוספות", "tosafot"), ("tosafot", "תוספות")),
        (
            ('מהרש"א', "maharsha", "חדושי אגדות", "חידושי אגדות", "חדושי הלכות"),
            (
                "maharsha",
                "chidushei agadot",
                "chiddushei agadot",
                "chiddushei halachot",
                'מהרש"א',
                "חדושי אגדות",
                "חידושי אגדות",
                "חדושי הלכות",
            ),
        ),
        (("פני יהושע", "pnei yehoshua", "penei yehoshua"), ("pnei yehoshua", "penei yehoshua", "פני יהושע")),
        (
            ('הר"ן', "chiddushei haran", "haran"),
            ("chiddushei haran", "haran", "ran on ", "חידושי הרן", 'חידושי הר"ן', 'הר"ן', 'ר"ן', "דרשות הרן"),
        ),
        (('ריטב"א', "הריטבא", "ritva"), ("ritva", 'ריטב"א', "ריטבא", "הריטבא")),
        (("מלחמת השם", "milchamot", "milchemet"), ("milchemet", "milchamot", "מלחמת")),
        (('רש"י', "rashi"), ("rashi", "רשי", 'רש"י')),
        (('רמב"ם', "mishneh torah"), ("mishneh torah", "רמבם", 'רמב"ם')),
        (('רמב"ן', "ramban"), ("ramban", "רמבן", 'רמב"ן')),
        (("בעל הטורים", "ba'al haturim", "baal haturim"), ("ba'al haturim", "baal haturim", "בעל הטורים")),
        (("חובות הלבבות", "duties of the heart"), ("duties of the heart", "chovot halevavot", "חובות הלבבות")),
        (('סמ"ג', "ספר מצוות גדול", "sefer mitzvot gadol"), ("sefer mitzvot gadol", "סמג", 'סמ"ג', "ספר מצוות גדול")),
        (("ספר העיטור", "ittur"), ("ittur", "העיטור")),
        (("דרישה", "derishah", "drisha"), ("derishah", "drisha", "דרישה")),
        (("שאגת אריה", "sha'agat aryeh"), ("sha'agat aryeh", "שאגת אריה")),
        (('רשב"א', "rashba"), ("rashba", "רשבא", 'רשב"א')),
        (('מהר"י וייל', "mahari weil"), ("mahari weil", 'מהר"י וייל')),
        (("ספר יוסיפון", "יוסיפון", "yosippon"), ("yosippon", "יוסיפון")),
        (("תפארת שלמה", "tiferet shlomo"), ("tiferet shlomo", "תפארת שלמה")),
        (('חידושי הרי"ם', "chiddushei harim"), ("chiddushei harim", "חידושי הרים", 'חידושי הרי"ם')),
        (("פנים יפות", "panim yafot"), ("panim yafot", "פנים יפות")),
        (("עבודת ישראל", "avodat yisrael"), ("avodat yisrael", "עבודת ישראל")),
        (("אור תורה", "ohr torah"), ("ohr torah", "אור תורה")),
        (("מכילתא", "mekhilta"), ("mekhilta", "מכילתא")),
        (("ספרא", "sifra"), ("sifra", "ספרא")),
        (("פסיקתא", "pesikta"), ("pesikta", "פסיקתא")),
        (("תנחומא", "tanchuma"), ("tanchuma", "תנחומא")),
        (("אוצר מדרשים", "otzar midrashim"), ("otzar midrashim", "אוצר מדרשים")),
        (("שער הכוונות", "sha'ar hakavanot"), ("sha'ar hakavanot", "שער הכוונות")),
        (("שער הפסוקים", "sha'ar hapesukim"), ("sha'ar hapesukim", "שער הפסוקים")),
        (("פרי עץ חיים", "pri etz chaim"), ("pri etz chaim", "פרי עץ חיים")),
        (
            ("ליקוטי תורה להאריז", "לקוטי תורה להאריז"),
            ("likkutei torah", "ליקוטי תורה", "לקוטי תורה", "sefer halikutim", "ספר הליקוטים", "sha'ar", "שער"),
        ),
        (("שערי אורה", "sha'arei orah", "shaarei orah"), ("sha'arei orah", "shaarei orah", "שערי אורה")),
        (("עשרה מאמרות",), ("asarah maamarot", "עשרה מאמרות")),
        (("חקור דין",), ("chikur din", "חקור דין")),
        (("מגלה עמוקות", "megalleh amukkot"), ("megalleh amukkot", "מגלה עמוקות")),
        (("תעלומות חכמה", "taalumot chokhmah"), ("taalumot", "תעלומות")),
        (("הגדה של פסח", "pesach haggadah"), ("haggadah", "הגדה")),
        (("מחזור", "machzor"), ("machzor", "מחזור", "siddur", "סידור")),
        (("מעוז צור", "ma'oz tzur", "maoz tzur"), ("ma'oz tzur", "maoz tzur", "מעוז צור")),
        (("לכה דודי", "lekha dodi"), ("lekha dodi", "לכה דודי")),
        (("יום ליבשה",), ("יום ליבשה", "yabasha")),
        (("מוסף לשבת שקלים", "שבת שקלים"), ("שבת שקלים", "גדי קישור", "שקלים", "קליר", "shekalim", "kalir")),
        (("זמירות שבת", "מה ידידות"), ("zemirot", "זמירות", "מה ידידות", "yedidut", "siddur", "סידור")),
        (
            ("על הנסים", "al hanissim", "מודים"),
            ("thanksgiving", "al hanissim", "על הנסים", "על הניסים", "siddur", "סידור"),
        ),
        (("הלל", "hallel"), ("hallel", "הלל", "psalms", "תהלים", "siddur")),
        (("תחנון", "tachanun"), ("tachanun", "תחנון", "siddur", "סידור")),
        (("מוסף", "musaf"), ("musaf", "מוסף", "siddur", "סידור")),
        (
            ("ברכת המזון", "birkat hamazon", "brachot achronot", "על המחיה"),
            ("birkat hamazon", "brachot achronot", "ברכת המזון", "מעין שלוש", "על המחיה", "siddur"),
        ),
        (("הנרות הללו", "hanerot halalu"), ("hanerot", "הנרות הללו", "siddur")),
        (("ספר המדות לאריסטו", "אריסטו"), ("aristotle", "nicomachean", "המדות לאריסטו")),
        (('שולחן ערוך האר"י', 'שלחן ערוך האר"י'), ('שולחן ערוך האר"י', 'שלחן ערוך האר"י', "shulchan arukh haari")),
        (('סידור האר"י',), ('סידור האר"י', "siddur haari")),
        (('כוונת המקוה להאר"י',), ("כוונת המקוה", "sha'ar hakavanot", "פרי עץ חיים")),
        (('טעמי המצות להרדב"ז', 'מצודת דוד להרדב"ז'), ('רדב"ז', "radbaz", "metzudat david")),
    )
    for src_pats, tgt_pats in specific_markers:
        if any(p in disp_norm or p in req_all or _strip_quotes_lower(p) in disp_sq for p in src_pats):
            matched = any(
                _work_marker_hit(tp, cand_ref_l)
                or _work_marker_hit(tp, cand_work_l)
                or _work_marker_hit(_strip_quotes_lower(tp), cand_ref_sq)
                or _work_marker_hit(_strip_quotes_lower(tp), cand_work_sq)
                for tp in tgt_pats
            )
            return matched, False

    # 4. Generic category scoping
    if "תלמוד בבלי" in disp_norm:
        return cand_provider == "sefaria" and cand_cat in ("bavli", "talmud"), True
    if " על " not in disp_norm:
        _mr_map = _he_maps()[5]
        for _mr_he, _mr_en in _mr_map.items():
            if _mr_he in disp_norm:
                _mr_en_l = _mr_en.lower()
                if cand_cat == "tanach":
                    return False, False
                return (
                    _mr_en_l in cand_ref_l
                    or _mr_he in cand_work_l
                    or (_mr_en_l.replace("bereshit", "bereishit") in cand_ref_l)
                    or (_mr_en_l.replace("eikhah", "eichah") in cand_ref_l)
                ), False
    if any(g in disp_norm for g in ("מדרש רבה", 'מדרש חז"ל', "מדרש אגדה")) or disp_norm == "מדרש":
        is_midrash = (
            cand_provider == "sefaria" and cand_cat in ("midrash", "midrash_aggadah", "midrash_halacha")
        ) or any(
            k in cand_ref_l or k in cand_work_l
            for k in ("rabbah", "tanchuma", "pesikta", "yalkut", "רבה", "מדרש", "תנחומא")
        )
        return is_midrash, True
    if any(g in disp_sq for g in ("כתבי האריזל", "כתבי הארי")) or disp_sq == "הארי":
        is_ari = any(
            k in cand_ref_l or k in cand_work_sq
            for k in (
                "sha'ar",
                "etz chaim",
                "pri etz chaim",
                "likkutei torah",
                "שער ",
                "עץ חיים",
                "לקוטי תורה",
                "ליקוטי תורה",
                "ארי",
            )
        )
        return is_ari, True
    if any(g in disp_norm for g in ('דברי חז"ל', "ספרי קבלה", "ספרי חסידות", "סידורים")):
        return True, True

    # 5. Unified canonical work-key + content token equality
    wk_disp = canonical_work_key(display_ref_he)
    wk_cand = canonical_work_key(cand_ref or cand_work_he)
    if wk_disp not in ("unknown",) and wk_disp == wk_cand:
        return True, False

    token_src = disp_sq.split(" על ", 1)[0] if " על " in disp_sq else disp_sq
    w_tokens = [
        w
        for w in re.findall(r"[\u05D0-\u05EA]{3,}", token_src)
        if w not in ("על", "ספר", "פירוש", "הלכות", "פרשת", "מדרש")
    ]
    if w_tokens and any(wt in cand_work_sq or wt in cand_ref_sq for wt in w_tokens[:2]):
        return True, False
    return False, False


def ref_matches_display_he(sefaria_ref: str, display_ref_he: str) -> bool:
    """Verify whether a Sefaria ref and its Hebrew display label refer to the same classical work."""
    sref = (sefaria_ref or "").strip()
    disp = (display_ref_he or "").strip()
    if not sref or not disp:
        return False
    d_norm = norm_quotes(strip_diacritics(disp))
    if sref.startswith("Rashi on ") and 'רש"י' not in d_norm:
        return False
    if sref.startswith("Ramban on ") and 'רמב"ן' not in d_norm and "רמבן" not in d_norm:
        return False
    if sref.startswith("Tosafot on ") and "תוספ" not in d_norm and "תוס'" not in d_norm:
        return False

    wk_s = canonical_work_key(sref)
    wk_d = canonical_work_key(disp)
    if wk_s != "unknown" and wk_d != "unknown" and wk_s == wk_d:
        return True

    for eng_pref, (_corp, bk_he, _ord) in sorted(CANONICAL_BOOK_ORDER.items(), key=lambda x: len(x[0]), reverse=True):
        if sref.startswith(eng_pref):
            bk_norm = norm_quotes(bk_he)
            if bk_norm.split()[0] in d_norm:
                return True
            ok_w, _ = is_work_consistent(disp, [sref], sref, bk_he, "", "sefaria")
            return ok_w
    ok_w, _ = is_work_consistent(disp, [sref], sref, "", "", "sefaria")
    return ok_w


GENERIC_AUTHOR_PLACEHOLDERS: frozenset[str] = get_works_registry().get_generic_author_placeholders()


def prefer_author_he(cur_author: str, resolved_author: str, sefer_he: str = "") -> str:
    """Prefer curated `works_registry` author over generic SQLite or book-title placeholders."""
    cur = (cur_author or "").strip()
    res = (resolved_author or "").strip()
    if not res:
        return cur
    if not cur or cur in GENERIC_AUTHOR_PLACEHOLDERS or (sefer_he and cur == sefer_he.strip()):
        return res
    return cur
