"""Canonical domain catalogs and metadata registries for Shem MiShmuel.

Consolidates the 68-node Sefaria Shem MiShmuel schema (`NODE_CATALOG`), virtual liturgical
slices (`VIRTUAL_SLICES`), Chumash/Moadim volume metadata (`VOLUME_META`), canonical source
ordering (`CANONICAL_BOOK_ORDER`, `CORPUS_META`), intellectual stream classifications
(`STREAM_LABELS_HE`, `STREAM_PREFIX_RULES`, `BOOK_META`, `CHASSIDIC_MAHARAL_CATALOG`),
Hebrew year/chronogram mappings (`CANONICAL_YEAR_HE`, `YEAR_MAP`, `HISTORICAL_NOTES_HE`),
and discourse/parallel enums (`ROLE_HE_MAP`, `VALID_ROLES`, `VALID_RELS`) into a single
zero-dependency module.
"""

from __future__ import annotations

import re
from typing import Any

from .hebrew_text import trim_word_boundary
from .works_registry import get_works_registry, is_boundary_prefix_match

_REG = get_works_registry()

__all__ = [
    "NODE_CATALOG",
    "LITURGICAL_CALENDAR_ORDER",
    "MOVABLE_SAME_YEAR_NEIGHBORS",
    "VIRTUAL_SLICES",
    "VOLUME_META",
    "MOED_SECTION_IDS",
    "SECTION_META_BY_ID",
    "SECTION_HOME_ENTITIES",
    "SECTION_BOUND_TOKENS",
    "SECTION_OPENING_ANCHOR_DEFAULTS",
    "CANONICAL_BOOK_ORDER",
    "SORTED_BOOK_PREFIXES",
    "BAVLI_BOOK_PREFIXES",
    "CORPUS_META",
    "HISTORICAL_NOTES_HE",
    "CANONICAL_YEAR_HE",
    "YEAR_MAP",
    "ROLE_HE_MAP",
    "VALID_ROLES",
    "VALID_RELS",
    "STREAM_LABELS_HE",
    "STREAM_PREFIX_RULES",
    "BOOK_META",
    "CHASSIDIC_MAHARAL_CATALOG",
    "TOPIC_STOP_PREFIXES",
    "CANONICAL_CONCEPT_ROOTS",
    "is_moed_section",
    "section_title_he",
    "default_opening_anchor_for_section",
    "build_special_occasions_index",
    "is_chronologically_prior_sm",
    "era_for_year",
    "compute_sort_key",
    "classify_stream",
    "classify_citation_usage",
]

# Complete 68-node catalog of Sefaria's `Shem MiShmuel` schema:
# Sefaria key -> (section_id, volume_id, section_type, order_in_vol, title_he, aliases)
NODE_CATALOG: dict[str, tuple[str, str, str, int, str, list[str]]] = {
    "Introduction": ("introduction", "bereishis", "parsha", 0, "הקדמה", ["הקדמה", "intro"]),
    # Bereishis
    "Bereshit": ("bereishis", "bereishis", "parsha", 1, "פרשת בראשית", ["בראשית", "bereishis", "bereishit"]),
    "Noach": ("noach", "bereishis", "parsha", 2, "פרשת נח", ["נח"]),
    "Lech Lecha": ("lech-lecha", "bereishis", "parsha", 3, "פרשת לך לך", ["לך לך", "lech lecha"]),
    "Vayera": ("vayera", "bereishis", "parsha", 4, "פרשת וירא", ["וירא"]),
    "Chayei Sara": ("chayei-sara", "bereishis", "parsha", 5, "פרשת חיי שרה", ["חיי שרה", "chayei sarah"]),
    "Toldot": ("toldos", "bereishis", "parsha", 6, "פרשת תולדות", ["תולדות", "toldos"]),
    "Vayetzei": ("vayetzei", "bereishis", "parsha", 7, "פרשת ויצא", ["ויצא"]),
    "Vayishlach": ("vayishlach", "bereishis", "parsha", 8, "פרשת וישלח", ["וישלח"]),
    "Vayeshev": ("vayeshev", "bereishis", "parsha", 9, "פרשת וישב", ["וישב"]),
    "Miketz": ("miketz", "bereishis", "parsha", 10, "פרשת מקץ", ["מקץ"]),
    "Vayigash": ("vayigash", "bereishis", "parsha", 11, "פרשת ויגש", ["ויגש"]),
    "Vayechi": ("vayechi", "bereishis", "parsha", 12, "פרשת ויחי", ["ויחי"]),
    # Shemos
    "Shemot": ("shemos", "shemos", "parsha", 1, "פרשת שמות", ["שמות", "shemos"]),
    "Vaera": ("vaera", "shemos", "parsha", 2, "פרשת וארא", ["וארא"]),
    "Bo": ("bo", "shemos", "parsha", 3, "פרשת בא", ["בא"]),
    "Beshalach": ("beshalach", "shemos", "parsha", 4, "פרשת בשלח", ["בשלח"]),
    "Yitro": ("yisro", "shemos", "parsha", 5, "פרשת יתרו", ["יתרו", "yisro"]),
    "Mishpatim": ("mishpatim", "shemos", "parsha", 6, "פרשת משפטים", ["משפטים"]),
    "Terumah": ("terumah", "shemos", "parsha", 7, "פרשת תרומה", ["תרומה"]),
    "Tetzaveh": ("tetzaveh", "shemos", "parsha", 8, "פרשת תצוה", ["תצוה", "תצווה"]),
    "Ki Tisa": ("ki-sisa", "shemos", "parsha", 9, "פרשת כי תשא", ["כי תשא", "ki sisa"]),
    "Vayakhel": ("vayakhel", "shemos", "parsha", 10, "פרשת ויקהל", ["ויקהל"]),
    "Pekudei": ("pekudei", "shemos", "parsha", 11, "פרשת פקודי", ["פקודי"]),
    # Vayikra
    "Vayikra": ("vayikra", "vayikra", "parsha", 1, "פרשת ויקרא", ["ויקרא"]),
    "Tzav": ("tzav", "vayikra", "parsha", 2, "פרשת צו", ["צו"]),
    "Shmini": ("shemini", "vayikra", "parsha", 3, "פרשת שמיני", ["שמיני", "shemini"]),
    "Tazria": ("tazria", "vayikra", "parsha", 4, "פרשת תזריע", ["תזריע"]),
    "Metzora": ("metzora", "vayikra", "parsha", 5, "פרשת מצורע", ["מצורע"]),
    "Achrei Mot": ("acharei-mos", "vayikra", "parsha", 6, "פרשת אחרי מות", ["אחרי מות", "acharei mos", "acharei"]),
    "Kedoshim": ("kedoshim", "vayikra", "parsha", 7, "פרשת קדושים", ["קדושים"]),
    "Emor": ("emor", "vayikra", "parsha", 8, "פרשת אמור", ["אמור"]),
    "Behar": ("behar", "vayikra", "parsha", 9, "פרשת בהר", ["בהר"]),
    "Bechukotai": ("bechukosai", "vayikra", "parsha", 10, "פרשת בחוקותי", ["בחוקותי", "בחקתי", "bechukosai"]),
    # Bamidbar
    "Bamidbar": ("bamidbar", "bamidbar", "parsha", 1, "פרשת במדבר", ["במדבר"]),
    "Nasso": ("nasso", "bamidbar", "parsha", 2, "פרשת נשא", ["נשא", "naso"]),
    "Beha'alotcha": (
        "behaalotecha",
        "bamidbar",
        "parsha",
        3,
        "פרשת בהעלותך",
        ["בהעלותך", "behaalotecha", "behaalotcha"],
    ),
    "Sh'lach": ("shelach", "bamidbar", "parsha", 4, "פרשת שלח", ["שלח", "shelach", "shlach"]),
    "Korach": ("korach", "bamidbar", "parsha", 5, "פרשת קרח", ["קרח"]),
    "Chukat": ("chukas", "bamidbar", "parsha", 6, "פרשת חקת", ["חקת", "חוקת", "chukas"]),
    "Balak": ("balak", "bamidbar", "parsha", 7, "פרשת בלק", ["בלק"]),
    "Pinchas": ("pinchas", "bamidbar", "parsha", 8, "פרשת פינחס", ["פינחס", "פנחס"]),
    "Matot": ("matos", "bamidbar", "parsha", 9, "פרשת מטות", ["מטות", "matos"]),
    "Masei": ("masei", "bamidbar", "parsha", 10, "פרשת מסעי", ["מסעי"]),
    # Devarim
    "Devarim": ("devarim", "devarim", "parsha", 1, "פרשת דברים", ["דברים"]),
    "Vaetchanan": ("vaeschanan", "devarim", "parsha", 2, "פרשת ואתחנן", ["ואתחנן", "vaeschanan", "vaetchanan"]),
    "Eikev": ("eikev", "devarim", "parsha", 3, "פרשת עקב", ["עקב"]),
    "Re'eh": ("reeh", "devarim", "parsha", 4, "פרשת ראה", ["ראה", "reeh"]),
    "Shoftim": ("shoftim", "devarim", "parsha", 5, "פרשת שופטים", ["שופטים"]),
    "Ki Teitzei": ("ki-seitzei", "devarim", "parsha", 6, "פרשת כי תצא", ["כי תצא", "ki seitzei", "ki-teitzei"]),
    "Ki Tavo": ("ki-savo", "devarim", "parsha", 7, "פרשת כי תבוא", ["כי תבוא", "כי תבא", "ki savo"]),
    "Nitzavim": ("nitzavim", "devarim", "parsha", 8, "פרשת נצבים", ["נצבים"]),
    "Vayeilech": ("vayeilech", "devarim", "parsha", 9, "פרשת וילך", ["וילך"]),
    "Ha'Azinu": ("haazinu", "devarim", "parsha", 10, "פרשת האזינו", ["האזינו", "haazinu"]),
    "V'Zot HaBerachah": (
        "vezos-haberachah",
        "devarim",
        "parsha",
        11,
        "פרשת וזאת הברכה",
        ["וזאת הברכה", "vzot haberachah"],
    ),
    "Addenda": ("likutim", "devarim", "parsha", 12, "ליקוטים", ["ליקוטים", "likutim"]),
    # Moadim
    "Erev Rosh Hashanah": (
        "erev-rosh-hashanah",
        "moadim",
        "chag",
        1,
        "ערב ראש השנה (זכור ברית)",
        ["זכור ברית", "ערב ראש השנה"],
    ),
    "Rosh Hashanah": ("rosh-hashanah", "moadim", "chag", 2, "ראש השנה", ["ראש השנה", 'ר"ה']),
    "Shabbat Shuva": (
        "shabbat-shuvah",
        "moadim",
        "shabbos_meyuchad",
        3,
        "שבת שובה",
        ["שבת תשובה", "שבת שובה", "shabbos shuvah"],
    ),
    "Yom Kippur": ("yom-kippur", "moadim", "chag", 4, "יום הכיפורים", ["יום כיפורים", "יום הכיפורים", 'יוה"כ']),
    "Sukkot": ("sukkot", "moadim", "chag", 5, "חג הסוכות", ["סוכות", "succos", "sukkos"]),
    "Shabbat Chol HaMoed Sukkot": (
        "shabbat-chol-hamoed-sukkot",
        "moadim",
        "chag",
        6,
        "שבת חול המועד סוכות",
        ["שבת חול המועד סוכות"],
    ),
    "Hoshana Rabba": (
        "hoshana-rabbah",
        "moadim",
        "chag",
        7,
        "הושענא רבה",
        ["הושענא רבה", "hoshana rabbah", "hoshana-rabba"],
    ),
    "Shemini Atzeret and Simchat Torah": (
        "shemini-atzeret",
        "moadim",
        "chag",
        8,
        "שמיני עצרת ושמחת תורה",
        ["שמיני עצרת", "שמחת תורה", "shemini atzeret"],
    ),
    "Chanukah": ("chanukah", "moadim", "chag", 9, "חנוכה", ["חנוכה", "hanukkah"]),
    "Purim": ("purim", "moadim", "chag", 10, "פורים", ["פורים"]),
    "Passover": ("pesach", "moadim", "chag", 11, "פסח והגדה", ["פסח", "pesach", "passover", "haggadah"]),
    "Shavuot": ("shavuot", "moadim", "chag", 12, "חג השבועות", ["שבועות", "shavuos"]),
}

# True Jewish liturgical calendar order (Tishrei -> Elul) across all 68 sections.
# Unlike `order_in_vol` (which resets 1..12 per Chumash/Moadim volume), this preserves
# same-year chronology (e.g., Tishrei Moadim -> Bereishis -> Chanukah -> Miketz -> Elul).
LITURGICAL_CALENDAR_ORDER: dict[str, int] = {
    "introduction": 0,
    # Tishrei Moadim (start of Jewish year 567X)
    "erev-rosh-hashanah": 1,
    "rosh-hashanah": 2,
    "shabbat-shuvah": 3,
    "yom-kippur": 4,
    "sukkot": 5,
    "shabbat-chol-hamoed-sukkot": 6,
    "hoshana-rabbah": 7,
    "shemini-atzeret": 8,
    # Bereishis
    "bereishis": 10,
    "noach": 11,
    "lech-lecha": 12,
    "vayera": 13,
    "chayei-sara": 14,
    "toldos": 15,
    "vayetzei": 16,
    "vayishlach": 17,
    "vayeshev": 18,
    "chanukah": 19,
    "miketz": 20,
    "vayigash": 21,
    "vayechi": 22,
    # Shemos
    "shemos": 23,
    "vaera": 24,
    "bo": 25,
    "beshalach": 26,
    "yisro": 27,
    "mishpatim": 28,
    "terumah": 29,
    "tetzaveh": 30,
    "purim": 31,
    "ki-sisa": 32,
    "vayakhel": 33,
    "pekudei": 34,
    # Vayikra
    "vayikra": 35,
    "tzav": 36,
    "pesach": 37,
    "shemini": 38,
    "tazria": 39,
    "metzora": 40,
    "acharei-mos": 41,
    "kedoshim": 42,
    "emor": 43,
    "behar": 44,
    "bechukosai": 45,
    # Bamidbar
    "bamidbar": 46,
    "shavuot": 47,
    "nasso": 48,
    "behaalotecha": 49,
    "shelach": 50,
    "korach": 51,
    "chukas": 52,
    "balak": 53,
    "pinchas": 54,
    "matos": 55,
    "masei": 56,
    # Devarim
    "devarim": 57,
    "vaeschanan": 58,
    "eikev": 59,
    "reeh": 60,
    "shoftim": 61,
    "ki-seitzei": 62,
    "ki-savo": 63,
    "nitzavim": 64,
    "vayeilech": 65,
    "haazinu": 66,
    "vezos-haberachah": 67,
    "likutim": 99,
}

MOVABLE_SAME_YEAR_NEIGHBORS: dict[str, tuple[str, ...]] = {
    "chanukah": ("vayeshev", "miketz"),
    "miketz": ("vayeshev", "chanukah"),
    "purim": ("tetzaveh", "ki-sisa", "vayakhel", "pekudei", "vayikra"),
    "ki-sisa": ("purim", "tetzaveh"),
    "vayakhel": ("purim", "ki-sisa"),
    "pekudei": ("purim", "vayakhel"),
    "pesach": ("tzav", "shemini", "tazria", "metzora"),
    "shemini": ("pesach", "tzav"),
    "shavuot": ("bechukosai", "bamidbar", "nasso"),
    "nasso": ("shavuot", "bamidbar"),
    "shabbat-shuvah": ("rosh-hashanah", "erev-rosh-hashanah", "vayeilech", "haazinu"),
}


def is_chronologically_prior_sm(
    src_year: int,
    src_sec: str,
    src_ch: int,
    src_seg: int,
    tgt_year: int,
    tgt_sec: str,
    tgt_ch: int,
    tgt_seg: int,
) -> bool:
    """Return True iff target `(year, section, ch, seg)` precedes source chronologically."""
    if src_year <= 0 or tgt_year <= 0:
        return False
    if tgt_year < src_year:
        return True
    if tgt_year > src_year:
        return False
    if tgt_sec == src_sec:
        if tgt_ch != src_ch:
            return tgt_ch < src_ch
        return tgt_seg < src_seg
    src_ord = LITURGICAL_CALENDAR_ORDER.get(src_sec, 50)
    tgt_ord = LITURGICAL_CALENDAR_ORDER.get(tgt_sec, 50)
    if tgt_ord < src_ord:
        return True
    return tgt_sec in MOVABLE_SAME_YEAR_NEIGHBORS.get(src_sec, ())


# Virtual liturgical slices embedded inside Torah Parshiyos in Piotrkow / Sefaria
VIRTUAL_SLICES: dict[str, dict[str, Any]] = {
    "arba-parshiyos": {
        "aliases": ["arba parshiyos", "arba parshiot", "ארבע פרשיות", "ד' פרשיות", "ד פרשיות"],
        "host_nodes": ["Mishpatim", "Terumah", "Tetzaveh", "Ki Tisa", "Vayakhel", "Pekudei", "Vayikra", "Tzav"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*(?:שקלים|זכור|פרה|החודש)",
        "occasion_tag": "arba_parshiyos",
    },
    "shekalim": {
        "aliases": ["shekalim", "parshas shekalim", "שקלים", "פרשת שקלים"],
        "host_nodes": ["Mishpatim", "Terumah", "Vayakhel", "Pekudei"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*שקלים",
        "occasion_tag": "parshas_shekalim",
    },
    "zachor": {
        "aliases": ["zachor", "parshas zachor", "זכור", "פרשת זכור"],
        "host_nodes": ["Terumah", "Tetzaveh", "Vayikra", "Purim"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*זכור",
        "occasion_tag": "parshas_zachor",
    },
    "parah": {
        "aliases": ["parah", "parshas parah", "פרה", "פרשת פרה"],
        "host_nodes": ["Ki Tisa", "Vayakhel", "Pekudei", "Vayikra", "Tzav"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*פרה",
        "occasion_tag": "parshas_parah",
    },
    "hachodesh": {
        "aliases": ["hachodesh", "parshas hachodesh", "החודש", "פרשת החודש"],
        "host_nodes": ["Vayakhel", "Pekudei", "Vayikra", "Tzav"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*החודש",
        "occasion_tag": "parshas_hachodesh",
    },
    "shabbat-hagadol": {
        "aliases": ["shabbat hagadol", "shabbos hagadol", "שבת הגדול"],
        "host_nodes": ["Tzav", "Metzora", "Achrei Mot", "Passover"],
        "header_regex": r"שבת\s*הגדול",
        "occasion_tag": "shabbat_hagadol",
    },
    "shabbat-chazon": {
        "aliases": ["shabbat chazon", "shabbos chazon", "שבת חזון"],
        "host_nodes": ["Devarim"],
        "header_regex": r"שבת\s*חזון",
        "occasion_tag": "shabbat_chazon",
    },
    "shabbat-nachamu": {
        "aliases": ["shabbat nachamu", "shabbos nachamu", "שבת נחמו"],
        "host_nodes": ["Vaetchanan"],
        "header_regex": r"שבת\s*נחמו",
        "occasion_tag": "shabbat_nachamu",
    },
}

VOLUME_META: dict[str, tuple[str, str, int]] = {
    "bereishis": ("torah", "ספר בראשית", 1),
    "shemos": ("torah", "ספר שמות", 2),
    "vayikra": ("torah", "ספר ויקרא", 3),
    "bamidbar": ("torah", "ספר במדבר", 4),
    "devarim": ("torah", "ספר דברים", 5),
    "moadim": ("moadim", "מועדים", 6),
}

SECTION_META_BY_ID: dict[str, dict[str, Any]] = {
    sec_id: {
        "sefaria_node": sef_key,
        "sefaria_book_ref": f"Shem MiShmuel, {sef_key}",
        "volume_id": vol_id,
        "section_type": stype,
        "order": ord_v,
        "title_he": title_he,
        "aliases": list(aliases),
    }
    for sef_key, (sec_id, vol_id, stype, ord_v, title_he, aliases) in NODE_CATALOG.items()
}

MOED_SECTION_IDS: frozenset[str] = frozenset(
    sec_id
    for _sef_key, (sec_id, vol_id, stype, _ord_v, _title_he, _aliases) in NODE_CATALOG.items()
    if vol_id == "moadim" or stype in ("chag", "shabbos_meyuchad")
)


def is_moed_section(section_id: str) -> bool:
    """Return True iff `section_id` is one of the 12 canonical Moadim sections in `NODE_CATALOG`."""
    norm = (section_id or "").strip().lower().replace("_", "-")
    return norm in MOED_SECTION_IDS


_SECTION_ALIAS_TO_ID: dict[str, str] = {}
for _sef_k, (_sec_id, _vol_id, _stype, _ord_v, _title_he, _aliases) in NODE_CATALOG.items():
    _SECTION_ALIAS_TO_ID[_sec_id.lower()] = _sec_id
    _SECTION_ALIAS_TO_ID[_sec_id.lower().replace("-", "_")] = _sec_id
    _SECTION_ALIAS_TO_ID[_sef_k.lower()] = _sec_id
    _SECTION_ALIAS_TO_ID[f"shem mishmuel, {_sef_k.lower()}"] = _sec_id
    _SECTION_ALIAS_TO_ID[_title_he.strip()] = _sec_id
    for _al in _aliases:
        _al_norm = _al.strip().lower()
        if _al_norm:
            _SECTION_ALIAS_TO_ID[_al_norm] = _sec_id
            _SECTION_ALIAS_TO_ID[_al_norm.replace(" ", "-")] = _sec_id
            _SECTION_ALIAS_TO_ID[_al_norm.replace(" ", "_")] = _sec_id


def resolve_section_id(raw_value: str) -> str | None:
    """Resolve a section slug, Sefaria node name, Hebrew title, or alias to its canonical `SECTION_META_BY_ID` key."""
    s = (raw_value or "").strip()
    if not s:
        return None
    low = s.lower()
    direct = _SECTION_ALIAS_TO_ID.get(low) or _SECTION_ALIAS_TO_ID.get(low.replace("_", "-"))
    if direct is not None:
        return direct
    if low.startswith("shem mishmuel,"):
        rest = low.split(",", 1)[1].strip()
        for sep in (" ", ":", "."):
            head = rest.split(sep, 1)[0].strip()
            if head in _SECTION_ALIAS_TO_ID:
                return _SECTION_ALIAS_TO_ID[head]
        for sef_k, (sec_id, *_rest) in NODE_CATALOG.items():
            if rest.startswith(sef_k.lower()):
                return sec_id
    return None


# 68-section home typological entity priors so `mask_typological_entities_and_blend` treats in-parashah
# protagonists as narrative-anchored across all 6 volumes rather than only 4 Bereishis parshiyos.
SECTION_HOME_ENTITIES: dict[str, frozenset[str]] = {
    "introduction": frozenset(),
    "bereishis": frozenset({"אדם"}),
    "noach": frozenset({"נח"}),
    "lech-lecha": frozenset({"אברהם", "ציון"}),
    "vayera": frozenset({"אברהם", "יצחק", "ציון"}),
    "chayei-sara": frozenset({"אברהם", "יצחק"}),
    "toldos": frozenset({"יצחק", "יעקב", "עשו"}),
    "vayetzei": frozenset({"יעקב"}),
    "vayishlach": frozenset({"יעקב", "עשו", "שכם"}),
    "vayeshev": frozenset({"יוסף", "יהודה", "יעקב", "שכם"}),
    "miketz": frozenset({"יוסף", "פרעה", "מצרים"}),
    "vayigash": frozenset({"יוסף", "יהודה", "יעקב", "מצרים"}),
    "vayechi": frozenset({"יעקב", "יוסף", "יהודה", "מצרים"}),
    "shemos": frozenset({"משה", "אהרן", "פרעה", "מצרים"}),
    "vaera": frozenset({"משה", "אהרן", "פרעה", "מצרים"}),
    "bo": frozenset({"משה", "אהרן", "פרעה", "מצרים"}),
    "beshalach": frozenset({"משה", "פרעה", "מצרים"}),
    "yisro": frozenset({"משה", "אהרן", "מצרים"}),
    "mishpatim": frozenset({"משה", "אהרן"}),
    "terumah": frozenset({"משה", "אהרן"}),
    "tetzaveh": frozenset({"משה", "אהרן"}),
    "ki-sisa": frozenset({"משה", "אהרן"}),
    "vayakhel": frozenset({"משה", "אהרן"}),
    "pekudei": frozenset({"משה", "אהרן"}),
    "vayikra": frozenset({"משה", "אהרן"}),
    "tzav": frozenset({"משה", "אהרן"}),
    "shemini": frozenset({"משה", "אהרן"}),
    "tazria": frozenset({"משה", "אהרן"}),
    "metzora": frozenset({"משה", "אהרן"}),
    "acharei-mos": frozenset({"משה", "אהרן"}),
    "kedoshim": frozenset({"משה", "אהרן"}),
    "emor": frozenset({"משה", "אהרן"}),
    "behar": frozenset({"משה", "אהרן"}),
    "bechukosai": frozenset({"משה"}),
    "bamidbar": frozenset({"משה", "אהרן"}),
    "nasso": frozenset({"משה", "אהרן"}),
    "behaalotecha": frozenset({"משה", "אהרן"}),
    "shelach": frozenset({"משה", "אהרן", "יהושע"}),
    "korach": frozenset({"משה", "אהרן"}),
    "chukas": frozenset({"משה", "אהרן"}),
    "balak": frozenset({"משה"}),
    "pinchas": frozenset({"משה", "אהרן"}),
    "matos": frozenset({"משה"}),
    "masei": frozenset({"משה", "אהרן"}),
    "devarim": frozenset({"משה", "ציון"}),
    "vaeschanan": frozenset({"משה", "ציון"}),
    "eikev": frozenset({"משה"}),
    "reeh": frozenset({"משה"}),
    "shoftim": frozenset({"משה"}),
    "ki-seitzei": frozenset({"משה"}),
    "ki-savo": frozenset({"משה"}),
    "nitzavim": frozenset({"משה"}),
    "vayeilech": frozenset({"משה", "יהושע"}),
    "haazinu": frozenset({"משה"}),
    "vezos-haberachah": frozenset({"משה"}),
    "likutim": frozenset(),
    "erev-rosh-hashanah": frozenset(),
    "rosh-hashanah": frozenset({"יצחק"}),
    "shabbat-shuvah": frozenset(),
    "yom-kippur": frozenset({"אהרן"}),
    "sukkot": frozenset(),
    "shabbat-chol-hamoed-sukkot": frozenset(),
    "hoshana-rabbah": frozenset(),
    "shemini-atzeret": frozenset(),
    "chanukah": frozenset({"אהרן", "ציון"}),
    "purim": frozenset(),
    "pesach": frozenset({"משה", "אהרן", "פרעה", "מצרים"}),
    "shavuot": frozenset({"משה"}),
}

_EXTRA_SECTION_BOUND_TOKENS: dict[str, tuple[str, ...]] = {
    "introduction": ("הקדמה",),
    "bereishis": ("מעשה בראשית", "אדם הראשון"),
    "noach": ("דור המבול", "תיבת נח", "דור הפלגה"),
    "lech-lecha": ("לך לך", "ברית בין הבתרים"),
    "vayera": ("עקידת יצחק", "סדום"),
    "chayei-sara": ("מערת המכפלה", "חיי שרה"),
    "toldos": ("יעקב ועשו", "בכורה"),
    "vayetzei": ("סולם יעקב", "לבן הארמי"),
    "vayishlach": ("שרו של עשו", "מעבר יבוק"),
    "vayeshev": ("מכירת יוסף", "ראובן", "תמר"),
    "miketz": ("חלומות פרעה", "שנות הרעב"),
    "vayigash": ("ויגש אליו יהודה",),
    "vayechi": ("ברכת יעקב",),
    "shemos": ("שעבוד מצרים", "הסנה"),
    "vaera": ("עשר מכות", "ארבע לשונות של גאולה"),
    "bo": ("קידוש החודש", "קרבן פסח"),
    "beshalach": ("קריעת ים סוף", "שירת הים", "מן"),
    "yisro": ("מתן תורה", "עשרת הדברות"),
    "mishpatim": ("ואלה המשפטים", "נעשה ונשמע"),
    "terumah": ("משכן", "ארון הברית"),
    "tetzaveh": ("בגדי כהונה", "שמן זית זך"),
    "ki-sisa": ("חטא העגל", "י״ג מדות"),
    "vayakhel": ("הקהל", "מלאכת המשכן"),
    "pekudei": ("פקודי המשכן", "הקמת המשכן"),
    "vayikra": ("קרבנות", "ויקרא אל משה"),
    "tzav": ("אש תמיד", "קרבן תודה"),
    "shemini": ("יום השמיני", "נדב ואביהוא"),
    "tazria": ("תזריע", "נגע צרעת"),
    "metzora": ("מצורע", "טהרת מצורע"),
    "acharei-mos": ("אחרי מות", "שעיר המשתלח"),
    "kedoshim": ("קדושים תהיו", "ואהבת לרעך כמוך"),
    "emor": ("אמור אל הכהנים", "מועדי ה'"),
    "behar": ("שמיטה", "יובל", "הר סיני"),
    "bechukosai": ("אם בחוקותי", "תוכחה"),
    "bamidbar": ("מפקד בני ישראל", "דגלים"),
    "nasso": ("ברכת כהנים", "נזיר", "חנוכת המזבח"),
    "behaalotecha": ("בהעלותך את הנרות", "מנורה"),
    "shelach": ("מרגלים", "ציצית"),
    "korach": ("מחלוקת קרח", "מטה אהרן"),
    "chukas": ("פרה אדומה", "מי מריבה"),
    "balak": ("בלק ובלעם", "מה טובו"),
    "pinchas": ("פנחס בן אלעזר", "ברית שלום"),
    "matos": ("נדרים", "מלחמת מדין"),
    "masei": ("מסעי בני ישראל", "ערי מקלט"),
    "devarim": ("אלה הדברים", "איכה אשא"),
    "vaeschanan": ("ואתחנן אל ה'", "שמע ישראל"),
    "eikev": ("והיה עקב", "יראת ה'"),
    "reeh": ("ראה אנכי", "ברכה וקללה"),
    "shoftim": ("שופטים ושוטרים", "מלך"),
    "ki-seitzei": ("כי תצא למלחמה", "השבת אבידה"),
    "ki-savo": ("ביכורים", "כי תבוא"),
    "nitzavim": ("אתם נצבים", "תשובה"),
    "vayeilech": ("וילך משה", "הקהל"),
    "haazinu": ("שירת האזינו",),
    "vezos-haberachah": ("וזאת הברכה",),
    "likutim": ("ליקוטים",),
    "erev-rosh-hashanah": ("ערב ראש השנה", "זכור ברית"),
    "rosh-hashanah": ("ראש השנה", "תקיעת שופר", "מלכויות"),
    "shabbat-shuvah": ("שבת שובה", "שבת תשובה"),
    "yom-kippur": ("יום הכיפורים", "יום כיפורים", "סדר העבודה"),
    "sukkot": ("חג הסוכות", "סוכות", "ארבעת המינים"),
    "shabbat-chol-hamoed-sukkot": ("חול המועד סוכות",),
    "hoshana-rabbah": ("הושענא רבה",),
    "shemini-atzeret": ("שמיני עצרת", "שמחת תורה"),
    "chanukah": ("חנוכה", "נר חנוכה", "יוונים", "חשמונאים", "מתתיהו"),
    "purim": ("פורים", "מגילת אסתר", "המן", "מרדכי ואסתר"),
    "pesach": ("פסח", "ליל הסדר", "יציאת מצרים", "מצה ומרור"),
    "shavuot": ("חג השבועות", "שבועות", "מתן תורה"),
}

# Canonical Yom Tov cross-parsha keyword guards keyed strictly by `SECTION_META_BY_ID` canonical slugs (R2-02).
HOLIDAY_XPARSHA_KEYWORDS_HE: dict[str, tuple[str, tuple[str, ...]]] = {
    "chanukah": ("Chanukah", ("חנוכה", "יון", "יוונים", "חשמונאי")),
    "purim": ("Purim", ("פורים", "מגילה", "עמלק", "אסתר", "מרדכי", "המן")),
    "pesach": ("Pesach", ("פסח", "מצרים", "מצה", "יציאת מצרים")),
    "shavuot": ("Shavuot", ("שבועות", "מתן תורה", "סיני")),
    "rosh-hashanah": ("Rosh Hashanah", ("ראש השנה", "שופר", "תקיעה", "מלכיות", "מלכויות")),
    "yom-kippur": ("Yom Kippur", ("יום הכיפורים", 'יוה"כ', "כיפור", "כפרה", "תשובה")),
    "sukkot": ("Sukkot", ("סוכות", "סוכה", "לולב", "אתרוג", "אושפיזין", "שמחת תורה")),
}

# Canonical 54-Parsha Midrash Rabbah chapter bounds (`(rabbah_book_en, min_ch, max_ch)`) across all 5 Chumashim.
# Includes both canonical `SECTION_META_BY_ID` hyphenated slugs and underscore aliases for direct lookup.
MIDRASH_RABBAH_PARSHA_RANGES: dict[str, tuple[str, int, int]] = {
    "bereishis": ("Bereshit Rabbah", 1, 29),
    "noach": ("Bereshit Rabbah", 30, 38),
    "lech-lecha": ("Bereshit Rabbah", 39, 47),
    "lech_lecha": ("Bereshit Rabbah", 39, 47),
    "vayera": ("Bereshit Rabbah", 48, 57),
    "vayeira": ("Bereshit Rabbah", 48, 57),
    "chayei-sara": ("Bereshit Rabbah", 58, 62),
    "chayei_sarah": ("Bereshit Rabbah", 58, 62),
    "toldos": ("Bereshit Rabbah", 63, 67),
    "vayetzei": ("Bereshit Rabbah", 68, 74),
    "vayeitzei": ("Bereshit Rabbah", 68, 74),
    "vayishlach": ("Bereshit Rabbah", 75, 83),
    "vayeshev": ("Bereshit Rabbah", 84, 88),
    "miketz": ("Bereshit Rabbah", 89, 92),
    "vayigash": ("Bereshit Rabbah", 93, 95),
    "vayechi": ("Bereshit Rabbah", 96, 100),
    "shemos": ("Shemot Rabbah", 1, 5),
    "vaera": ("Shemot Rabbah", 6, 12),
    "vaeira": ("Shemot Rabbah", 6, 12),
    "bo": ("Shemot Rabbah", 13, 19),
    "beshalach": ("Shemot Rabbah", 20, 26),
    "yisro": ("Shemot Rabbah", 27, 29),
    "mishpatim": ("Shemot Rabbah", 30, 32),
    "terumah": ("Shemot Rabbah", 33, 35),
    "tetzaveh": ("Shemot Rabbah", 36, 37),
    "ki-sisa": ("Shemot Rabbah", 38, 47),
    "ki_sisa": ("Shemot Rabbah", 38, 47),
    "vayakhel": ("Shemot Rabbah", 48, 50),
    "pekudei": ("Shemot Rabbah", 51, 52),
    "vayikra": ("Vayikra Rabbah", 1, 6),
    "tzav": ("Vayikra Rabbah", 7, 10),
    "shemini": ("Vayikra Rabbah", 11, 13),
    "tazria": ("Vayikra Rabbah", 14, 15),
    "metzora": ("Vayikra Rabbah", 16, 19),
    "acharei-mos": ("Vayikra Rabbah", 20, 23),
    "acharei_mos": ("Vayikra Rabbah", 20, 23),
    "kedoshim": ("Vayikra Rabbah", 24, 25),
    "emor": ("Vayikra Rabbah", 26, 32),
    "behar": ("Vayikra Rabbah", 33, 34),
    "bechukosai": ("Vayikra Rabbah", 35, 37),
    "bamidbar": ("Bamidbar Rabbah", 1, 5),
    "nasso": ("Bamidbar Rabbah", 6, 14),
    "naso": ("Bamidbar Rabbah", 6, 14),
    "behaalotecha": ("Bamidbar Rabbah", 15, 15),
    "behaaloscha": ("Bamidbar Rabbah", 15, 15),
    "shelach": ("Bamidbar Rabbah", 16, 17),
    "korach": ("Bamidbar Rabbah", 18, 18),
    "chukas": ("Bamidbar Rabbah", 19, 19),
    "balak": ("Bamidbar Rabbah", 20, 20),
    "pinchas": ("Bamidbar Rabbah", 21, 21),
    "matos": ("Bamidbar Rabbah", 22, 22),
    "masei": ("Bamidbar Rabbah", 23, 23),
    "devarim": ("Devarim Rabbah", 1, 1),
    "vaeschanan": ("Devarim Rabbah", 2, 2),
    "eikev": ("Devarim Rabbah", 3, 3),
    "reeh": ("Devarim Rabbah", 4, 4),
    "shoftim": ("Devarim Rabbah", 5, 5),
    "ki-seitzei": ("Devarim Rabbah", 6, 6),
    "ki_seitzei": ("Devarim Rabbah", 6, 6),
    "ki-savo": ("Devarim Rabbah", 7, 7),
    "ki_savo": ("Devarim Rabbah", 7, 7),
    "nitzavim": ("Devarim Rabbah", 8, 8),
    "vayeilech": ("Devarim Rabbah", 9, 9),
    "haazinu": ("Devarim Rabbah", 10, 10),
    "vezos-haberachah": ("Devarim Rabbah", 11, 11),
    "vezos_haberachah": ("Devarim Rabbah", 11, 11),
}

SECTION_BOUND_TOKENS: dict[str, tuple[str, ...]] = {
    sec_id: tuple(
        dict.fromkeys(
            [
                *_EXTRA_SECTION_BOUND_TOKENS.get(sec_id, ()),
                *(al for al in meta["aliases"] if any("א" <= ch <= "ת" for ch in al) and len(al) >= 3),
            ]
        )
    )
    for sec_id, meta in SECTION_META_BY_ID.items()
}

# Canonical opening anchor fallback `(sefaria_ref, display_ref_he)` for EVERY section in `NODE_CATALOG`
# so no future Parsha or Moed ever silently defaults to `Genesis 1:1`.
SECTION_OPENING_ANCHOR_DEFAULTS: dict[str, tuple[str, str]] = {
    "introduction": ("Genesis 1:1", "בראשית א׳:א׳"),
    # Bereishis
    "bereishis": ("Genesis 1:1", "בראשית א׳:א׳"),
    "noach": ("Genesis 6:9", "בראשית ו׳:ט׳"),
    "lech-lecha": ("Genesis 12:1", "בראשית י״ב:א׳"),
    "vayera": ("Genesis 18:1", "בראשית י״ח:א׳"),
    "chayei-sara": ("Genesis 23:1", "בראשית כ״ג:א׳"),
    "toldos": ("Genesis 25:19", "בראשית כ״ה:י״ט"),
    "vayetzei": ("Genesis 28:10", "בראשית כ״ח:י׳"),
    "vayishlach": ("Genesis 32:4", "בראשית ל״ב:ד׳"),
    "vayeshev": ("Genesis 37:1", "בראשית ל״ז:א׳"),
    "miketz": ("Genesis 41:1", "בראשית מ״א:א׳"),
    "vayigash": ("Genesis 44:18", "בראשית מ״ד:י״ח"),
    "vayechi": ("Genesis 47:28", "בראשית מ״ז:כ״ח"),
    # Shemos
    "shemos": ("Exodus 1:1", "שמות א׳:א׳"),
    "vaera": ("Exodus 6:2", "שמות ו׳:ב׳"),
    "bo": ("Exodus 10:1", "שמות י׳:א׳"),
    "beshalach": ("Exodus 13:17", "שמות י״ג:י״ז"),
    "yisro": ("Exodus 18:1", "שמות י״ח:א׳"),
    "mishpatim": ("Exodus 21:1", "שמות כ״א:א׳"),
    "terumah": ("Exodus 25:1", "שמות כ״ה:א׳"),
    "tetzaveh": ("Exodus 27:20", "שמות כ״ז:כ׳"),
    "ki-sisa": ("Exodus 30:11", "שמות ל׳:י״א"),
    "vayakhel": ("Exodus 35:1", "שמות ל״ה:א׳"),
    "pekudei": ("Exodus 38:21", "שמות ל״ח:כ״א"),
    # Vayikra
    "vayikra": ("Leviticus 1:1", "ויקרא א׳:א׳"),
    "tzav": ("Leviticus 6:1", "ויקרא ו׳:א׳"),
    "shemini": ("Leviticus 9:1", "ויקרא ט׳:א׳"),
    "tazria": ("Leviticus 12:1", "ויקרא י״ב:א׳"),
    "metzora": ("Leviticus 14:1", "ויקרא י״ד:א׳"),
    "acharei-mos": ("Leviticus 16:1", "ויקרא ט״ז:א׳"),
    "kedoshim": ("Leviticus 19:1", "ויקרא י״ט:א׳"),
    "emor": ("Leviticus 21:1", "ויקרא כ״א:א׳"),
    "behar": ("Leviticus 25:1", "ויקרא כ״ה:א׳"),
    "bechukosai": ("Leviticus 26:3", "ויקרא כ״ו:ג׳"),
    # Bamidbar
    "bamidbar": ("Numbers 1:1", "במדבר א׳:א׳"),
    "nasso": ("Numbers 4:21", "במדבר ד׳:כ״א"),
    "behaalotecha": ("Numbers 8:1", "במדבר ח׳:א׳"),
    "shelach": ("Numbers 13:1", "במדבר י״ג:א׳"),
    "korach": ("Numbers 16:1", "במדבר ט״ז:א׳"),
    "chukas": ("Numbers 19:1", "במדבר י״ט:א׳"),
    "balak": ("Numbers 22:2", "במדבר כ״ב:ב׳"),
    "pinchas": ("Numbers 25:10", "במדבר כ״ה:י׳"),
    "matos": ("Numbers 30:2", "במדבר ל׳:ב׳"),
    "masei": ("Numbers 33:1", "במדבר ל״ג:א׳"),
    # Devarim
    "devarim": ("Deuteronomy 1:1", "דברים א׳:א׳"),
    "vaeschanan": ("Deuteronomy 3:23", "דברים ג׳:כ״ג"),
    "eikev": ("Deuteronomy 7:12", "דברים ז׳:י״ב"),
    "reeh": ("Deuteronomy 11:26", "דברים י״א:כ״ו"),
    "shoftim": ("Deuteronomy 16:18", "דברים ט״ז:י״ח"),
    "ki-seitzei": ("Deuteronomy 21:10", "דברים כ״א:י׳"),
    "ki-savo": ("Deuteronomy 26:1", "דברים כ״ו:א׳"),
    "nitzavim": ("Deuteronomy 29:9", "דברים כ״ט:ט׳"),
    "vayeilech": ("Deuteronomy 31:1", "דברים ל״א:א׳"),
    "haazinu": ("Deuteronomy 32:1", "דברים ל״ב:א׳"),
    "vezos-haberachah": ("Deuteronomy 33:1", "דברים ל״ג:א׳"),
    "likutim": ("Genesis 1:1", "בראשית א׳:א׳"),
    # Moadim
    "erev-rosh-hashanah": ("Leviticus 23:24", "ויקרא כ״ג:כ״ד"),
    "rosh-hashanah": ("Leviticus 23:24", "ויקרא כ״ג:כ״ד"),
    "shabbat-shuvah": ("Hosea 14:2", "הושע י״ד:ב׳"),
    "yom-kippur": ("Leviticus 16:30", "ויקרא ט״ז:ל׳"),
    "sukkot": ("Leviticus 23:42", "ויקרא כ״ג:מ״ב"),
    "shabbat-chol-hamoed-sukkot": ("Exodus 33:12", "שמות ל״ג:י״ב"),
    "hoshana-rabbah": ("Psalms 118:25", "תהלים קי״ח:כ״ה"),
    "shemini-atzeret": ("Numbers 29:35", "במדבר כ״ט:ל״ה"),
    "chanukah": ("Shabbat 21b:11", "שבת כ״א ע״ב"),
    "purim": ("Esther 9:27", "אסתר ט׳:כ״ז"),
    "pesach": ("Exodus 12:2", "שמות י״ב:ב׳"),
    "shavuot": ("Exodus 19:1", "שמות י״ט:א׳"),
}


def default_opening_anchor_for_section(section_id: str) -> tuple[str, str]:
    """Return canonical fallback `(sefaria_ref, display_ref_he)` for any section in `NODE_CATALOG`."""
    return SECTION_OPENING_ANCHOR_DEFAULTS.get(str(section_id or "").strip().lower(), ("Genesis 1:1", "בראשית א׳:א׳"))


def build_special_occasions_index(occasion_buckets: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Build schema-compliant `toc.json` `special_occasions_index` dynamically across all volumes."""
    arba_mids = sorted(
        set(
            occasion_buckets.get("arba_parshiyos", [])
            + occasion_buckets.get("parshas_shekalim", [])
            + occasion_buckets.get("parshas_zachor", [])
            + occasion_buckets.get("parshas_parah", [])
            + occasion_buckets.get("parshas_hachodesh", [])
        )
    )
    all_rc_mids = sorted(
        {
            m
            for k, v in occasion_buckets.items()
            if k.startswith("rosh_chodesh") and k != "rosh_chodesh_tevet"
            for m in v
        }
    )
    special_shabbatot_extra = sorted(
        {
            m
            for k in (
                "shabbat_shirah",
                "shabbat_hagadol",
                "shabbat_shuvah",
                "shabbat_chazon",
                "shabbat_nachamu",
                "shabbos_mevorchim",
            )
            for m in occasion_buckets.get(k, [])
        }
    )
    buckets: list[dict[str, Any]] = [
        {
            "bucket_id": "shabbos_chanukah",
            "group_category": "shabbatot_meyuchadot",
            "label_he": "שבת חנוכה (וישב ושבת חנוכה)",
            "description_he": "מאמרים שנאמרו בשבת פרשת וישב שחלה בשבת חנוכה – חיבור אור השבת, יוסף הצדיק והמנורה.",
            "maamar_ids": sorted(set(occasion_buckets.get("shabbos_chanukah", []))),
        },
        {
            "bucket_id": "rosh_chodesh_tevet",
            "group_category": "roshei_chadashim",
            "label_he": "ראש חודש טבת בחנוכה",
            "description_he": "מאמרי ראש חודש טבת החל בתוך ימי חנוכה ותורת ה'אבני נזר' על תיקון ירחין דעשו.",
            "maamar_ids": sorted(set(occasion_buckets.get("rosh_chodesh_tevet", []))),
        },
        {
            "bucket_id": "zot_chanukah",
            "group_category": "yemei_chanukah",
            "label_he": "זאת חנוכה (היום השמיני)",
            "description_he": "מאמרים המיוחדים ליום השמיני של חנוכה וסוד חותם האור הנשאר לדורות.",
            "maamar_ids": sorted(set(occasion_buckets.get("zot_chanukah", []))),
        },
        {
            "bucket_id": "erev_motzaei_shabbos",
            "group_category": "zmani_shabbos",
            "label_he": "ערב שבת ומוצאי שבת קודש",
            "description_he": "מאמרי ערב שבת ומוצאי שבת קודש.",
            "maamar_ids": sorted(
                set(occasion_buckets.get("erev_shabbos", []) + occasion_buckets.get("motzaei_shabbos", []))
            ),
        },
        {
            "bucket_id": "brit_milah_vayeshev",
            "group_category": "shabbatot_meyuchadot",
            "label_he": "ברית מילה ושלישי למילה",
            "description_he": "מאמרי קודש שנאמרו בשמחת ברית המילה וביום השלישי למילה.",
            "maamar_ids": sorted(set(occasion_buckets.get("brit_milah", []))),
        },
        {
            "bucket_id": "nerot_1_to_8",
            "group_category": "yemei_chanukah",
            "label_he": "סדר לילות חנוכה (ליל א׳ עד ליל ח׳)",
            "description_he": "מאמרי הלילות המסודרים לפי מניין הנרות מליל ראשון ועד ליל שמיני.",
            "maamar_ids": sorted({m for k, v in occasion_buckets.items() if k.startswith("ner_") for m in v}),
        },
        {
            "bucket_id": "arba_parshiyos_index",
            "group_category": "arba_parshiyos",
            "label_he": "ארבע פרשיות (שקלים · זכור · פרה · החודש)",
            "description_he": "מאמרי ארבע פרשיות הקודמות לחודש ניסן וחג הפסח.",
            "maamar_ids": arba_mids,
        },
    ]
    if all_rc_mids:
        buckets.append(
            {
                "bucket_id": "roshei_chadashim_all",
                "group_category": "roshei_chadashim",
                "label_he": "ראשי חדשים (שאר חדשי השנה)",
                "description_he": "מאמרי ראשי חדשים לאורך מעגל השנה.",
                "maamar_ids": all_rc_mids,
            }
        )
    if special_shabbatot_extra:
        buckets.append(
            {
                "bucket_id": "shabbatot_meyuchadot_all",
                "group_category": "shabbatot_meyuchadot",
                "label_he": "שבתות מיוחדות (שירה · הגדול · שובה · חזון · נחמו · מברכים)",
                "description_he": "מאמרים לשבתות המיוחדות שבמעגל השנה.",
                "maamar_ids": special_shabbatot_extra,
            }
        )
    return buckets


# English prefix -> (corpus_id, book_title_he, canonical_order)
CANONICAL_BOOK_ORDER: dict[str, tuple[str, str, int]] = _REG.get_canonical_book_order()

SORTED_BOOK_PREFIXES: list[tuple[str, tuple[str, str, int]]] = sorted(
    CANONICAL_BOOK_ORDER.items(), key=lambda kv: len(kv[0]), reverse=True
)
BAVLI_BOOK_PREFIXES: tuple[str, ...] = tuple(bk for bk, meta in CANONICAL_BOOK_ORDER.items() if meta[0] == "bavli")

CORPUS_META: dict[str, tuple[str, int]] = _REG.get_corpus_meta()

HISTORICAL_NOTES_HE: dict[int, str] = {
    5670: "שנת הסתלקות אביו בעל ה'אבני נזר' וראשית הנהגת רבינו בסוכטשוב.",
    5671: "שנת ההנהגה השלמה הראשונה בסוכטשוב לאחר הסתלקות בעל ה'אבני נזר'.",
    5672: "ימי פריחת הישיבה והחצר בסוכטשוב בטרם פרוץ המלחמה העולמית.",
    5673: 'שנת תרע"ג בסוכטשוב – העמקת יסודות קוצק וסוכטשוב בפרשיות התורה והמועדים.',
    5674: 'שנת השלווה האחרונה בסוכטשוב קודם פרוץ מלחמת העולם הראשונה בקיץ תרע"ד.',
    5675: "ראשית מלחמת העולם הראשונה; חזית הקרבות חוצה את סוכטשוב והגלייה ללודז'.",
    5676: "בעיצומה של מלחמת העולם הראשונה בגלות לודז' – חיזוק האמונה מתוך ההסתר.",
    5677: "שנות המצוקה והמלחמה בפולין – בירור ניצוצות הקדושה מתוך כור ההיתוך.",
    5678: "שנת סיום המלחמה והתעוררות תקוות הגאולה לצד טלטולי התקופה.",
    5679: "ראשית השיקום לאחר המלחמה; חיבור מחודש של חיי התורה בפולין.",
    5680: "התבססות החצר מחדש לאחר המלחמה והרחבת הדרושים ההלכתיים-חסידיים.",
    5681: "שנת תרפ\"א – מערכות שלמות על פי יסודות ה'אבני נזר'.",
    5682: "שנות הזקנה המאירות – תמציתיות חריפה וחיבור כלל הגלויות לתכליתן.",
    5683: 'שנת תרפ"ג – חזרה מחודשת ומזוקקת אל מדרשי היסוד.',
    5684: 'שנת תרפ"ד – מאמרים רחבי יריעה על פנימיות ההודאה והנס.',
    5685: 'מן השנים האחרונות לחיי רבינו קודם הסתלקותו בכ"ד טבת תרפ"ו.',
    5686: 'מאמרי השנה האחרונה לחיי רבינו (תרפ"ו).',
}

CANONICAL_YEAR_HE: dict[int, str] = {
    5670: 'תר"ע',
    5671: 'תרע"א',
    5672: 'תרע"ב',
    5673: 'תרע"ג',
    5674: 'תרע"ד',
    5675: 'תרע"ה',
    5676: 'תרע"ו',
    5677: 'תרע"ז',
    5678: 'תרע"ח',
    5679: 'תרע"ט',
    5680: 'תר"פ',
    5681: 'תרפ"א',
    5682: 'תרפ"ב',
    5683: 'תרפ"ג',
    5684: 'תרפ"ד',
    5685: 'תרפ"ה',
    5686: 'תרפ"ו',
}

# Includes canonical Hebrew years plus Piotrkow header chronograms (e.g. עת"ר, תשרע"ו, עטר"ת, תער"א..תער"ט)
YEAR_MAP: dict[str, int] = {
    'תר"ע': 5670,
    'עת"ר': 5670,
    'תרע"א': 5671,
    'תער"א': 5671,
    'תרע"ב': 5672,
    'תער"ב': 5672,
    'תרע"ג': 5673,
    'תער"ג': 5673,
    'תרע"ד': 5674,
    'תער"ד': 5674,
    'תרע"ה': 5675,
    'תער"ה': 5675,
    'תרע"ו': 5676,
    'תער"ו': 5676,
    'תשרע"ו': 5676,
    'תרע"ז': 5677,
    'תער"ז': 5677,
    'תרע"ח': 5678,
    'תער"ח': 5678,
    'תרע"ט': 5679,
    'תער"ט': 5679,
    'עטר"ת': 5679,
    'תר"פ': 5680,
    'תר"ף': 5680,
    'תרפ"א': 5681,
    'תרפ"ב': 5682,
    'תרפ"ג': 5683,
    'תרפ"ד': 5684,
    'תרפ"ה': 5685,
    'תרפ"ו': 5686,
}

ROLE_HE_MAP: dict[str, str] = {
    "opening_catalyst": "מקור הפתיחה",
    "kushya_target": "מוקד הקושיא",
    "diyuk_wording": "דיוק בלשון הכתוב",
    "proof_text": "ראיה וסיוע",
    "resolved_contradiction": "יישוב המקראות",
    "supporting_illustration": "המחשה והקבלה",
    "lineage_root": "שורש היסוד",
    "parallel_synthesis": "הקבלה רעיונית",
    "complementary_angle": "זווית משלימה",
    "dialectical_contrast": "שיטה חולקת",
    "shared_mashal": "משל משותף",
    "halachic_bridge": "גשר הלכתי-חסידי",
    "self_cross_reference": "הפניה פנימית בשם משמואל",
}

VALID_ROLES: frozenset[str] = frozenset(
    {
        "year_header",
        "opening_quote",
        "kushya",
        "mashal",
        "yesod",
        "diyuk",
        "development",
        "tirutz",
        "avodah_application",
        "chasima",
    }
)

VALID_RELS: frozenset[str] = frozenset(
    {
        "lineage_root",
        "parallel_synthesis",
        "complementary_angle",
        "dialectical_contrast",
        "shared_mashal",
        "halachic_bridge",
        "self_cross_reference",
    }
)

STREAM_LABELS_HE: dict[str, str] = _REG.get_stream_labels_he()

# Prefix-ordered rules mapping Sefaria reference prefixes -> (stream_id, book_he, author_he, category)
STREAM_PREFIX_RULES: list[tuple[str, str, str, str, str]] = _REG.get_stream_prefix_rules()

# Curated whitelist of classical Hebrew Chassidus, Maharal & Machshavah works for parallel footnotes:
# prefix -> (sefer_he, author_he, intellectual_stream, stream_label_he)
CHASSIDIC_MAHARAL_CATALOG: dict[str, tuple[str, str, str, str]] = _REG.get_chassidic_maharal_catalog()

# 5-tuple book metadata compatible with `build_local_db.BOOK_META`:
# prefix -> (sefer_he, author_he, category, stream, stream_label_he)
BOOK_META: dict[str, tuple[str, str, str, str, str]] = _REG.get_book_meta()

TOPIC_STOP_PREFIXES: tuple[str, ...] = (
    "סוד ה",
    "סוד ",
    "עניין ה",
    "עניין ",
    "ענין ה",
    "ענין ",
    "מידת ה",
    "מידת ",
    "מדת ה",
    "מדת ",
    "בחינת ה",
    "בחינת ",
    "כוח ה",
    "כוח ",
    "כח ה",
    "כח ",
    "מעלת ה",
    "מעלת ",
)

CANONICAL_CONCEPT_ROOTS: list[tuple[tuple[str, ...], str, str]] = [
    (("פך", "שמן"), "פך השמן החתום", "ner_chanukah_and_yavan"),
    (("הלל", "הודאה"), "הלל והודאה בחנוכה", "ner_chanukah_and_yavan"),
    (("קבעום",), "קביעת ימי חנוכה לדורות", "ner_chanukah_and_yavan"),
    (("מוסיף", "פוחת"), "מחלוקת בית שמאי ובית הלל בנרות", "halacha_and_lomdus"),
    (("בית שמאי", "בית הלל"), "מחלוקת בית שמאי ובית הלל בנרות", "halacha_and_lomdus"),
    (("נר שבת", "חנוכה"), "נר שבת ונר חנוכה", "shabbos_and_zmanim"),
    (("מזוזה", "שמאל"), "מזוזה בימין ונר חנוכה בשמאל", "halacha_and_lomdus"),
    (("כבתה", "זקוק"), "כבתה אין זקוק לה", "halacha_and_lomdus"),
    (("טומאה", "בציבור"), "טומאה דחויה והותרה בציבור", "halacha_and_lomdus"),
    (("פתילות", "ושמנים"), "פתילות ושמנים בחנוכה ובשבת", "halacha_and_lomdus"),
    (("תרמודאי",), "עד דכליא רגלי דתרמודאי", "ner_chanukah_and_yavan"),
    (("רשות הרבים", "חוץ"), "הארת החוץ ורשות הרבים", "ner_chanukah_and_yavan"),
    (("חכמת יוון",), "חכמת יוון מול קדושת התורה", "ner_chanukah_and_yavan"),
    (("מלכות יוון",), "חכמת יוון מול קדושת התורה", "ner_chanukah_and_yavan"),
    (("אור הגנוז",), "האור הגנוז בנרות חנוכה", "ner_chanukah_and_yavan"),
    (("זאת חנוכה",), "זאת חנוכה וסוד השמיני", "shabbos_and_zmanim"),
    (("שבעה", "שמונה"), "טבע (שבע) ולמעלה מן הטבע (שמונה)", "metaphysics_and_briah"),
    (("ראש חודש טבת",), "ראש חודש טבת וירחין דעשו", "shabbos_and_zmanim"),
    (("ירחין דעשו",), "ראש חודש טבת וירחין דעשו", "shabbos_and_zmanim"),
    (("אבני נזר",), "מסורת ה'אבני נזר' ובית אבא", "halacha_and_lomdus"),
    (("ישב", "בשלוה"), "ביקש יעקב לישב בשלוה", "yosf_and_shvatim"),
    (("מכירת יוסף",), "יוסף הצדיק ואחדות השבטים", "yosf_and_shvatim"),
    (("יוסף", "והשבטים"), "יוסף הצדיק ואחדות השבטים", "yosf_and_shvatim"),
    (("נפח", "זהבי"), "משל הנפח ובנו הזהבי", "yosf_and_shvatim"),
    (("ברית מילה",), "קדושת הברית ומצות מילה", "avodas_hashem_and_nefesh"),
    (("פריעה",), "קדושת הברית ומצות מילה", "avodas_hashem_and_nefesh"),
    (("מסירות נפש",), "מסירות נפש למעלה מן הטבע", "avodas_hashem_and_nefesh"),
    (("מוח", "ולב"), "מוחין, לב וכוחות הנפש", "avodas_hashem_and_nefesh"),
]

_DAF_RE = re.compile(r"(\d+)([ab])(?::(\d+))?")
_NUM_RE = re.compile(r"\d+")


def section_title_he(section_id: str) -> str:
    """Return canonical Hebrew section title for any of the 68 `section_id` slugs."""
    meta = SECTION_META_BY_ID.get(section_id)
    return str(meta["title_he"]) if meta else section_id


def era_for_year(yr_num: int) -> tuple[str, str]:
    """Map numeric Hebrew year (5670..5686) to `(historical_era_code, era_label_he)`."""
    if yr_num <= 5674:
        return ("pre_wwi_sochatchov", 'לפני מלה"ע א׳ – סוכטשוב (תר"ע–תרע"ד)')
    if yr_num <= 5678:
        return ("wwi_refugee_lodz", 'שנות המלחמה והגלות ללודז׳ (תרע"ה–תרע"ח)')
    return ("post_wwi_poland_otwock", 'לאחר המלחמה – פולין ואוטבוצק (תרע"ט–תרפ"ו)')


_VOL_BASE_ORD: dict[str, int] = {
    "bereishis": 10,
    "shemos": 30,
    "vayikra": 50,
    "bamidbar": 70,
    "devarim": 90,
    "moadim": 120,
}


def _build_section_sort_ordinals() -> dict[str, int]:
    table: dict[str, int] = {
        "introduction": 1,
        "first introduction": 1,
        "petichta": 1,
        "proem": 1,
        "baraita derabbi yishmael": 1,
        "second introduction": 2,
        "third introduction": 3,
        # Five Books of Torah (Chumashim) — English & Hebrew aligned
        "genesis": 11,
        "bereshit": 11,
        "bereishit": 11,
        "bereishis": 11,
        "exodus": 31,
        "shemot": 31,
        "shemos": 31,
        "leviticus": 51,
        "vayikra": 51,
        "numbers": 71,
        "bamidbar": 71,
        "deuteronomy": 91,
        "devarim": 91,
        # Arba'ah Turim / Shulchan Arukh
        "orach chayim": 201,
        "orach chaim": 201,
        "yoreh de'ah": 202,
        "yoreh deah": 202,
        "even haezer": 203,
        "even ha'ezer": 203,
        "choshen mishpat": 204,
        # Numbered Volumes, Treatises & Gates
        "volume i": 221,
        "volume ii": 222,
        "volume iii": 223,
        "anthology": 229,
        "mei hashiloach anthology": 229,
        "positive commandments": 241,
        "negative commandments": 242,
        "first gate": 251,
        "second gate": 252,
        "third gate": 253,
        "fourth gate": 254,
        "fifth gate": 255,
        "sixth gate": 256,
        "seventh gate": 257,
        "eighth gate": 258,
        "ninth gate": 259,
        "tenth gate": 260,
        "first treatise": 271,
        "second treatise": 272,
        "third treatise": 273,
        "fourth treatise": 274,
        "fifth treatise": 275,
        "sixth treatise": 276,
        "seventh treatise": 277,
        "eighth treatise": 278,
        "ninth treatise": 279,
        "tenth treatise": 280,
    }
    for sef_key, (sec_id, vol_id, _stype, ord_in_vol, _title_he, aliases) in NODE_CATALOG.items():
        if sec_id == "introduction":
            continue
        ord_val = _VOL_BASE_ORD.get(vol_id, 150) + ord_in_vol
        for raw_alias in (sef_key, sec_id, *aliases):
            norm_a = re.sub(r"\s+", " ", raw_alias.strip().lower().replace("’", "'").replace("-", " "))
            if norm_a and not any("א" <= ch <= "ת" for ch in norm_a):
                table.setdefault(norm_a, ord_val)
                table.setdefault(f"parashat {norm_a}", ord_val)
                table.setdefault(f"for {norm_a}", ord_val)
    variants = {
        "vayetze": table["vayetzei"],
        "shmini": table["shemini"],
        "acharei mot": table["achrei mot"],
        "behaalotcha": table["beha'alotcha"],
        "shlach": table["sh'lach"],
        "shelach": table["sh'lach"],
        "vaetchanan": table["vaetchanan"],
        "reeh": table["re'eh"],
        "ki tetzei": table["ki teitzei"],
        "vayelech": table["vayeilech"],
        "haazinu": table["ha'azinu"],
        "vezot haberakhah": table["v'zot haberachah"],
        "vayekhi": table["vayechi"],
        "chanuka": table["chanukah"],
        "for chanuka": table["chanukah"],
        "for chanukah": table["chanukah"],
        "hanukkah": table["chanukah"],
    }
    for vk, vv in variants.items():
        table[vk] = vv
        table[f"parashat {vk}"] = vv
    return table


_SECTION_SORT_ORDINALS: dict[str, int] = _build_section_sort_ordinals()
_SUBPART_STRIP_LOC_RE = re.compile(r"\s+\d+[ab]?(?:[:.\-–]\d+[ab]?)*$")

_CANONICAL_LOCUS_PREFIX_REPLS: tuple[tuple[str, str], ...] = (
    ("1 Samuel ", "I Samuel "),
    ("2 Samuel ", "II Samuel "),
    ("1 Kings ", "I Kings "),
    ("2 Kings ", "II Kings "),
    ("1 Chronicles ", "I Chronicles "),
    ("2 Chronicles ", "II Chronicles "),
    ("Bereishit Rabbah ", "Bereshit Rabbah "),
    ("Shulchan Aruch, ", "Shulchan Arukh, "),
    ("Bach, Orach Chaim ", "Bach, Orach Chayim "),
    ("Tur, Orach Chaim ", "Tur, Orach Chayim "),
    ("Shulchan Arukh, Orach Chaim ", "Shulchan Arukh, Orach Chayim "),
)
_CANONICAL_LOCUS_SUBSTR_REPLS: tuple[tuple[str, str], ...] = ((", Al HaNisim", ", Al HaNissim"),)
_MULTI_WS_RE = re.compile(r"\s+")


def canonicalize_locus_ref(sefaria_ref: str) -> str:
    """Canonicalize benign Sefaria spelling variants so `/sources` never emits duplicate locus cards."""
    s = _MULTI_WS_RE.sub(" ", (sefaria_ref or "").strip())
    if not s:
        return s
    for bad_p, good_p in _CANONICAL_LOCUS_PREFIX_REPLS:
        if s.startswith(bad_p):
            s = good_p + s[len(bad_p) :]
    for bad_sub, good_sub in _CANONICAL_LOCUS_SUBSTR_REPLS:
        if bad_sub in s:
            s = s.replace(bad_sub, good_sub)
    return s


def _subpart_sort_token(part: str) -> str | None:
    cleaned = _SUBPART_STRIP_LOC_RE.sub("", part.strip()).strip()
    if not cleaned:
        return None
    low = re.sub(r"\s+", " ", cleaned.lower().replace("’", "'").replace("-", " ")).strip()
    if low in _SECTION_SORT_ORDINALS:
        ord_v = _SECTION_SORT_ORDINALS[low]
        return f"0000.{ord_v:04d}" if ord_v <= 3 else f"s{ord_v:04d}"
    for intro_k, intro_v in (
        ("third introduction", 3),
        ("second introduction", 2),
        ("first introduction", 1),
        ("introduction", 1),
        ("petichta", 1),
        ("proem", 1),
    ):
        if low.startswith(intro_k):
            return f"0000.{intro_v:04d}"
    for tr_idx, tr_word in enumerate(
        ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"), 1
    ):
        if low.startswith(f"{tr_word} treatise"):
            return f"s{270 + tr_idx:04d}"
        if low.startswith(f"{tr_word} gate"):
            return f"s{250 + tr_idx:04d}"
    slug = re.sub(r"[^a-z0-9]+", "_", low).strip("_")
    return f"s0900_{slug[:28]}" if slug else None


def _is_bavli_daf_ref(sref: str) -> bool:
    if sref.startswith(BAVLI_BOOK_PREFIXES):
        return True
    if " on " in sref and "," not in sref:
        target_part = sref.split(" on ", 1)[1].lstrip()
        return target_part.startswith(BAVLI_BOOK_PREFIXES)
    return False


def compute_sort_key(ref: str) -> str:
    """Compute zero-padded canonical sort key for Bavli daf, multi-section works, or chapter/verse references."""
    sref = (ref or "").strip()
    m_daf = _DAF_RE.search(sref)
    if m_daf and _is_bavli_daf_ref(sref):
        daf = int(m_daf.group(1))
        amud = 1 if m_daf.group(2) == "a" else 2
        seg = int(m_daf.group(3) or 1)
        return f"{daf:03d}.{amud}.{seg:03d}"

    prefix_tokens: list[str] = []
    if "," in sref and not _REG.is_external_ref(sref):
        parts = [p.strip() for p in sref.split(",")[1:] if p.strip()]
        for p in parts:
            tok = _subpart_sort_token(p)
            if tok:
                prefix_tokens.append(tok)

    tail_key = ""
    if m_daf:
        nums_before = [int(x) for x in _NUM_RE.findall(sref[: m_daf.start()])]
        daf = int(m_daf.group(1))
        amud = 1 if m_daf.group(2) == "a" else 2
        seg = int(m_daf.group(3) or 1)
        vol_prefix = f"{nums_before[0]:04d}." if nums_before else ""
        tail_key = f"{vol_prefix}{daf:04d}.{amud}.{seg:04d}"
    else:
        nums = [int(x) for x in _NUM_RE.findall(sref)]
        if nums:
            tail_key = ".".join(f"{n:04d}" for n in nums[:3])

    if prefix_tokens and tail_key:
        return ".".join([*prefix_tokens, tail_key])
    if prefix_tokens:
        return ".".join(prefix_tokens)
    if tail_key:
        return tail_key
    return sref


def _author_for_category(cat_l: str) -> str:
    if "midrash" in cat_l:
        return 'חז"ל'
    if "talmud" in cat_l or "bavli" in cat_l:
        return "תלמוד בבלי"
    if any(
        k in cat_l for k in ("liturgy", "siddur", "piyut", "piyyut", "machzor", "selich", "kinot", "zemir", "yotzr")
    ):
        return "נוסח התפילה והפיוטים"
    return "ראשונים / קבלה"


def classify_stream(sefaria_ref: str, book_he: str = "", category: str = "") -> tuple[str, str, str, str, str]:
    """Classify a Sefaria reference into `(stream_id, stream_label_he, book_he, author_he, category)`."""
    reg = get_works_registry()
    reg_ent = reg.lookup_sefaria(sefaria_ref)

    for prefix, stream_id, bk_he, auth_he, cat in STREAM_PREFIX_RULES:
        if is_boundary_prefix_match(sefaria_ref, prefix):
            final_stream = (
                reg_ent.intellectual_stream
                if (reg_ent and reg_ent.intellectual_stream in STREAM_LABELS_HE)
                else stream_id
            )
            return final_stream, STREAM_LABELS_HE[final_stream], bk_he, auth_he, cat

    if reg_ent and reg_ent.intellectual_stream in STREAM_LABELS_HE:
        return (
            reg_ent.intellectual_stream,
            STREAM_LABELS_HE[reg_ent.intellectual_stream],
            book_he or reg_ent.sefer_he or sefaria_ref,
            reg_ent.author_he or _author_for_category((category or "").lower()),
            reg_ent.category or category or "rishonim",
        )

    cat_l = (category or "").lower()
    if any(k in cat_l for k in ("midrash", "tanach", "biblical", "aggadah", "parshan")):
        return (
            "parshanut_aggadah",
            STREAM_LABELS_HE["parshanut_aggadah"],
            book_he or sefaria_ref,
            _author_for_category(cat_l),
            category or "midrash_aggadah",
        )
    if any(
        k in cat_l
        for k in (
            "bavli",
            "yerushalmi",
            "mishnah",
            "tosefta",
            "talmud",
            "halakh",
            "halach",
            "mishneh",
            "shulchan",
            "tur",
            "responsa",
            "lomdus",
        )
    ):
        return (
            "lomdus_halacha",
            STREAM_LABELS_HE["lomdus_halacha"],
            book_he or sefaria_ref,
            _author_for_category(cat_l),
            category or "rishonim",
        )
    if any(k in cat_l for k in ("musar", "mussar", "philosophy", "machshav")):
        return (
            "mussar_machshavah",
            STREAM_LABELS_HE["mussar_machshavah"],
            book_he or sefaria_ref,
            _author_for_category(cat_l),
            category or "rishonim",
        )
    if any(k in cat_l for k in ("chasid", "chassid")):
        return (
            "classic_chassidus",
            STREAM_LABELS_HE["classic_chassidus"],
            book_he or sefaria_ref,
            _author_for_category(cat_l),
            "acharonim_chassidus",
        )
    if "maharal" in cat_l:
        return (
            "maharal",
            STREAM_LABELS_HE["maharal"],
            book_he or sefaria_ref,
            'מהר"ל מפראג',
            "maharal",
        )
    if any(
        k in cat_l
        for k in ("liturgy", "siddur", "piyut", "piyyut", "machzor", "haggadah", "selich", "kinot", "zemir", "yotzr")
    ):
        return (
            "kabbalah_rishonim",
            STREAM_LABELS_HE["kabbalah_rishonim"],
            book_he or sefaria_ref,
            "נוסח התפילה והפיוטים",
            "liturgy",
        )
    return (
        "kabbalah_rishonim",
        STREAM_LABELS_HE["kabbalah_rishonim"],
        book_he or sefaria_ref,
        _author_for_category(cat_l),
        category or "rishonim",
    )


def classify_citation_usage(
    c_idx: int, seg_obj: dict[str, Any], anc_start: int, anc_text: str
) -> tuple[str, str | None]:
    """Classify citation `usage_role` and optional `diyuk_phrase_he` from local segment context."""
    raw = seg_obj["source_raw"]
    ctx = raw[max(0, anc_start - 55) : min(len(raw), anc_start + len(anc_text) + 75)]
    if any(k in ctx for k in ("דקדק", "מדוקדק", "דייק", "ולא כתיב", "מדכתיב", "נקוד על", "שלשלת")):
        return ("diyuk_wording", trim_word_boundary(anc_text, 45))
    if any(k in ctx for k in ("ליישב", "סתירת", "ורמינהו", "והא כתיב")):
        return ("resolved_contradiction", None)
    if seg_obj.get("discourse_role") == "kushya" or any(k in ctx for k in ("יפלא", "להבין", "הקשה", "קשה")):
        return ("kushya_target", None)
    if c_idx == 1 and seg_obj["seg_index"] <= 2:
        return ("opening_catalyst", None)
    return ("proof_text", None)
