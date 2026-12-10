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

__all__ = [
    "NODE_CATALOG",
    "LITURGICAL_CALENDAR_ORDER",
    "MOVABLE_SAME_YEAR_NEIGHBORS",
    "VIRTUAL_SLICES",
    "VOLUME_META",
    "SECTION_META_BY_ID",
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
    "section_title_he",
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

# English prefix -> (corpus_id, book_title_he, canonical_order)
CANONICAL_BOOK_ORDER: dict[str, tuple[str, str, int]] = {
    # Tanach (1..39)
    "Genesis": ("tanach", "בראשית", 1),
    "Exodus": ("tanach", "שמות", 2),
    "Leviticus": ("tanach", "ויקרא", 3),
    "Numbers": ("tanach", "במדבר", 4),
    "Deuteronomy": ("tanach", "דברים", 5),
    "Joshua": ("tanach", "יהושע", 6),
    "Judges": ("tanach", "שופטים", 7),
    "I Samuel": ("tanach", "שמואל א", 8),
    "II Samuel": ("tanach", "שמואל ב", 9),
    "I Kings": ("tanach", "מלכים א", 10),
    "II Kings": ("tanach", "מלכים ב", 11),
    "Isaiah": ("tanach", "ישעיהו", 12),
    "Jeremiah": ("tanach", "ירמיהו", 13),
    "Ezekiel": ("tanach", "יחזקאל", 14),
    "Hosea": ("tanach", "הושע", 15),
    "Joel": ("tanach", "יואל", 16),
    "Amos": ("tanach", "עמוס", 17),
    "Obadiah": ("tanach", "עובדיה", 18),
    "Jonah": ("tanach", "יונה", 19),
    "Micah": ("tanach", "מיכה", 20),
    "Nahum": ("tanach", "נחום", 21),
    "Habakkuk": ("tanach", "חבקוק", 22),
    "Zephaniah": ("tanach", "צפניה", 23),
    "Haggai": ("tanach", "חגי", 24),
    "Zechariah": ("tanach", "זכריה", 25),
    "Malachi": ("tanach", "מלאכי", 26),
    "Psalms": ("tanach", "תהלים", 27),
    "Proverbs": ("tanach", "משלי", 28),
    "Job": ("tanach", "איוב", 29),
    "Song of Songs": ("tanach", "שיר השירים", 30),
    "Ruth": ("tanach", "רות", 31),
    "Lamentations": ("tanach", "איכה", 32),
    "Ecclesiastes": ("tanach", "קהלת", 33),
    "Esther": ("tanach", "אסתר", 34),
    "Daniel": ("tanach", "דניאל", 35),
    "Ezra": ("tanach", "עזרא", 36),
    "Nehemiah": ("tanach", "נחמיה", 37),
    "I Chronicles": ("tanach", "דברי הימים א", 38),
    "II Chronicles": ("tanach", "דברי הימים ב", 39),
    # Bavli (1..37)
    "Berakhot": ("bavli", "ברכות", 1),
    "Shabbat": ("bavli", "שבת", 2),
    "Eruvin": ("bavli", "עירובין", 3),
    "Pesachim": ("bavli", "פסחים", 4),
    "Rosh Hashanah": ("bavli", "ראש השנה", 5),
    "Yoma": ("bavli", "יומא", 6),
    "Sukkah": ("bavli", "סוכה", 7),
    "Beitzah": ("bavli", "ביצה", 8),
    "Taanit": ("bavli", "תענית", 9),
    "Megillah": ("bavli", "מגילה", 10),
    "Moed Katan": ("bavli", "מועד קטן", 11),
    "Chagigah": ("bavli", "חגיגה", 12),
    "Yevamot": ("bavli", "יבמות", 13),
    "Ketubot": ("bavli", "כתובות", 14),
    "Nedarim": ("bavli", "נדרים", 15),
    "Nazir": ("bavli", "נזיר", 16),
    "Sotah": ("bavli", "סוטה", 17),
    "Gittin": ("bavli", "גיטין", 18),
    "Kiddushin": ("bavli", "קידושין", 19),
    "Bava Kamma": ("bavli", "בבא קמא", 20),
    "Bava Metzia": ("bavli", "בבא מציעא", 21),
    "Bava Batra": ("bavli", "בבא בתרא", 22),
    "Sanhedrin": ("bavli", "סנהדרין", 23),
    "Makkot": ("bavli", "מכות", 24),
    "Shevuot": ("bavli", "שבועות", 25),
    "Avodah Zarah": ("bavli", "עבודה זרה", 26),
    "Horayot": ("bavli", "הוריות", 27),
    "Zevachim": ("bavli", "זבחים", 28),
    "Menachot": ("bavli", "מנחות", 29),
    "Chullin": ("bavli", "חולין", 30),
    "Bekhorot": ("bavli", "בכורות", 31),
    "Arakhin": ("bavli", "ערכין", 32),
    "Temurah": ("bavli", "תמורה", 33),
    "Keritot": ("bavli", "כריתות", 34),
    "Meilah": ("bavli", "מעילה", 35),
    "Tamid": ("bavli", "תמיד", 36),
    "Niddah": ("bavli", "נדה", 37),
    # Mishnah & Tosefta
    "Pirkei Avot": ("mishnah_tosefta", "פרקי אבות", 1),
    # Midrash Aggadah & Halacha
    "Bereishit Rabbah": ("midrash_aggadah", "בראשית רבה", 1),
    "Bereshit Rabbah": ("midrash_aggadah", "בראשית רבה", 1),
    "Shemot Rabbah": ("midrash_aggadah", "שמות רבה", 2),
    "Vayikra Rabbah": ("midrash_aggadah", "ויקרא רבה", 3),
    "Bamidbar Rabbah": ("midrash_aggadah", "במדבר רבה", 4),
    "Devarim Rabbah": ("midrash_aggadah", "דברים רבה", 5),
    "Shir HaShirim Rabbah": ("midrash_aggadah", "שיר השירים רבה", 6),
    "Ruth Rabbah": ("midrash_aggadah", "רות רבה", 7),
    "Eikhah Rabbah": ("midrash_aggadah", "איכה רבה", 8),
    "Eichah Rabbah": ("midrash_aggadah", "איכה רבה", 8),
    "Kohelet Rabbah": ("midrash_aggadah", "קהלת רבה", 9),
    "Esther Rabbah": ("midrash_aggadah", "אסתר רבה", 10),
    "Midrash Tanchuma": ("midrash_aggadah", "מדרש תנחומא", 11),
    "Midrash Tanchuma Buber": ("midrash_aggadah", "מדרש תנחומא (בובר)", 12),
    "Pesikta Rabbati": ("midrash_aggadah", "פסיקתא רבתי", 13),
    "Pesikta DeRav Kahana": ("midrash_aggadah", "פסיקתא דרב כהנא", 14),
    "Pesikta D'Rav Kahana": ("midrash_aggadah", "פסיקתא דרב כהנא", 14),
    "Pirkei DeRabbi Eliezer": ("midrash_aggadah", "פרקי דרבי אליעזר", 15),
    "Midrash Tehillim": ("midrash_aggadah", "מדרש תהלים", 16),
    "Midrash Mishlei": ("midrash_aggadah", "מדרש משלי", 17),
    "Yalkut Shimoni on Torah": ("midrash_aggadah", "ילקוט שמעוני על התורה", 18),
    "Yalkut Shimoni on Nach": ("midrash_aggadah", 'ילקוט שמעוני על נ"ך', 19),
    "Mekhilta": ("midrash_halacha", "מכילתא דרבי ישמעאל", 1),
    "Sifra": ("midrash_halacha", "ספרא", 2),
    "Sifrei": ("midrash_halacha", "ספרי", 3),
    # Zohar & Kabbalah
    "Zohar": ("zohar_kabbalah", "זוהר הקדוש", 1),
    "Zohar Chadash": ("zohar_kabbalah", "זוהר חדש", 2),
    "Tikkunei Zohar": ("zohar_kabbalah", "תיקוני זוהר", 3),
    "Pri Etz Chaim": ("zohar_kabbalah", "פרי עץ חיים", 4),
    "Sha'ar HaKavanot": ("zohar_kabbalah", "שער הכוונות", 5),
    "Shaar HaKavanot": ("zohar_kabbalah", "שער הכוונות", 5),
    "Sha'ar HaPesukim": ("zohar_kabbalah", "שער הפסוקים", 6),
    "Shaar HaPesukim": ("zohar_kabbalah", "שער הפסוקים", 6),
    "Sha'ar HaGilgulim": ("zohar_kabbalah", "שער הגלגולים", 7),
    "Shaar HaGilgulim": ("zohar_kabbalah", "שער הגלגולים", 7),
    "Sefer HaLikkutim": ("zohar_kabbalah", "ספר הליקוטים", 8),
    "Etz Chaim": ("zohar_kabbalah", "עץ חיים", 9),
    "Pardes Rimmonim": ("zohar_kabbalah", "פרדס רמונים", 10),
    "Pardes Rimonim": ("zohar_kabbalah", "פרדס רמונים", 10),
    "Tomer Devorah": ("zohar_kabbalah", "תומר דבורה", 11),
    "Da'at Tevunot": ("zohar_kabbalah", "דעת תבונות", 12),
    "Reshit Chokhmah": ("zohar_kabbalah", "ראשית חכמה", 13),
    "Reishit Chokhmah": ("zohar_kabbalah", "ראשית חכמה", 13),
    "Megaleh Amukot": ("zohar_kabbalah", "מגלה עמוקות", 14),
    # Rishonim, Poskim & Parshanut
    "Rashi on Genesis": ("rishonim", 'רש"י על בראשית', 1),
    "Rashi on Shabbat": ("rishonim", 'רש"י על שבת', 2),
    "Tosafot on Shabbat": ("rishonim", "תוספות על שבת", 3),
    "Ramban on Genesis": ("rishonim", 'רמב"ן על בראשית', 4),
    "Ramban on Exodus": ("rishonim", 'רמב"ן על שמות', 4),
    "Ramban on Leviticus": ("rishonim", 'רמב"ן על ויקרא', 4),
    "Ramban on Numbers": ("rishonim", 'רמב"ן על במדבר', 4),
    "Ramban on Deuteronomy": ("rishonim", 'רמב"ן על דברים', 4),
    "Radak": ("rishonim", 'רד"ק', 5),
    "Sforno": ("rishonim", "ספורנו", 6),
    "Rabbeinu Bahya": ("rishonim", "רבנו בחיי", 6),
    "Rabeinu Bahya": ("rishonim", "רבנו בחיי", 6),
    "Derashot HaRan": ("rishonim", 'דרשות הר"ן', 7),
    "Mishneh Torah": ("rishonim", 'רמב"ם משנה תורה', 7),
    "Hasagot HaRa'avad on Mishneh Torah": ("rishonim", 'השגות הראב"ד על משנה תורה', 8),
    "Kuzari": ("rishonim", "ספר הכוזרי", 9),
    "Chovot HaLevavot": ("rishonim", "חובות הלבבות", 9),
    "Duties of the Heart": ("rishonim", "חובות הלבבות", 9),
    "Sefer HaIkkarim": ("rishonim", "ספר העקרים", 9),
    "Akeidat Yitzchak": ("rishonim", "עקידת יצחק", 10),
    "Sefer HaChinukh": ("rishonim", "ספר החינוך", 10),
    "Tur, Orach Chaim": ("rishonim", "טור אורח חיים", 11),
    "Beit Yosef": ("rishonim", "בית יוסף", 12),
    "Shulchan Arukh, Orach Chayim": ("rishonim", "שולחן ערוך אורח חיים", 13),
    "Magen Avraham": ("rishonim", "מגן אברהם", 14),
    "Kli Yakar": ("rishonim", "כלי יקר", 15),
    "Or HaChaim": ("rishonim", "אור החיים הקדוש", 16),
    "Haamek Davar": ("rishonim", "העמק דבר", 17),
    "Parashat Derakhim": ("rishonim", "פרשת דרכים", 17),
    "Meshech Chokhmah": ("rishonim", "משך חכמה", 18),
    "Ein Yaakov (Glick Edition)": ("rishonim", "עין יעקב", 18),
    "Mesillat Yesharim": ("rishonim", "מסילת ישרים", 19),
    "Derekh Hashem": ("rishonim", "דרך ה'", 19),
    "Nefesh HaChayim": ("rishonim", "נפש החיים", 20),
    # Maharal
    "Netzach Yisrael": ("maharal", "נצח ישראל", 1),
    "Gevurot Hashem": ("maharal", "גבורות ה'", 2),
    "Ner Mitzvah": ("maharal", "נר מצוה", 3),
    "Gur Aryeh": ("maharal", "גור אריה", 4),
    "Tiferet Yisrael": ("maharal", "תפארת ישראל", 5),
    "Derekh Chayim": ("maharal", "דרך חיים", 6),
    "Derech Chaim": ("maharal", "דרך חיים", 6),
    "Netivot Olam": ("maharal", "נתיבות עולם", 7),
    "Chiddushei Aggadot": ("maharal", 'חידושי אגדות מהר"ל', 8),
    "Chidushei Agadot": ("maharal", 'חידושי אגדות מהר"ל', 8),
    "Or Chadash": ("maharal", "אור חדש", 9),
    "Be'er HaGolah": ("maharal", "באר הגולה", 10),
    # Chassidus & Acharonim
    "Moreh Nevukhei HaZeman": ("chassidus_acharonim", "מורה נבוכי הזמן", 1),
    "Shenei Luchot HaBerit": ("chassidus_acharonim", 'שני לוחות הברית (של"ה)', 2),
    "Shenei Luchot HaBrit": ("chassidus_acharonim", 'שני לוחות הברית (של"ה)', 2),
    "Shnei Luchot HaBrit": ("chassidus_acharonim", 'שני לוחות הברית (של"ה)', 2),
    "Avodat Yisrael": ("chassidus_acharonim", "עבודת ישראל", 3),
    "Maor VaShemesh": ("chassidus_acharonim", "מאור ושמש", 4),
    "Bnei Yissaschar": ("chassidus_acharonim", "בני יששכר", 5),
    "Yismach Moshe": ("chassidus_acharonim", "ישמח משה", 6),
    "Derekh Mitzvotekha": ("chassidus_acharonim", "דרך מצותיך", 7),
    "Chiddushei HaRim": ("chassidus_acharonim", 'חידושי הרי"ם', 8),
    "Chiddushei HaRim on Torah": ("chassidus_acharonim", 'חידושי הרי"ם', 8),
    "Tiferet Shlomo": ("chassidus_acharonim", "תפארת שלמה", 9),
    "Beit Yaakov on Torah": ("chassidus_acharonim", "בית יעקב", 10),
    "Sod Yesharim": ("chassidus_acharonim", "סוד ישרים", 10),
    "Sefat Emet": ("chassidus_acharonim", "שפת אמת", 11),
    "Peri Tzadik": ("chassidus_acharonim", "פרי צדיק", 12),
    "Pri Tzadik": ("chassidus_acharonim", "פרי צדיק", 12),
    "Tzidkat HaTzadik": ("chassidus_acharonim", "צדקת הצדיק", 12),
    "Resisei Layla": ("chassidus_acharonim", "רסיסי לילה", 12),
    "Kedushat Levi": ("chassidus_acharonim", "קדושת לוי", 13),
    "Noam Elimelech": ("chassidus_acharonim", "נועם אלימלך", 14),
    "Noam Elimelekh": ("chassidus_acharonim", "נועם אלימלך", 14),
    "Sermons Unto My People": ("chassidus_acharonim", "דרשות לעמי", 14),
    "Mei HaShiloach": ("chassidus_acharonim", "מי השילוח", 15),
    "Me'or Einayim": ("chassidus_acharonim", "מאור עינים", 16),
    "Degel Machaneh Ephraim": ("chassidus_acharonim", "דגל מחנה אפרים", 17),
    "Ohev Yisrael": ("chassidus_acharonim", "אוהב ישראל", 18),
    "Be'er Mayim Chaim": ("chassidus_acharonim", "באר מים חיים", 19),
    "Toldot Yaakov Yosef": ("chassidus_acharonim", "תולדות יעקב יוסף", 20),
    "Torah Or": ("chassidus_acharonim", "תורה אור", 21),
    "Likkutei Torah": ("chassidus_acharonim", "ליקוטי תורה", 22),
    "Tanya": ("chassidus_acharonim", "תניא", 23),
    "Likutei Moharan": ("chassidus_acharonim", 'ליקוטי מוהר"ן', 24),
    "Likkutei Moharan": ("chassidus_acharonim", 'ליקוטי מוהר"ן', 24),
    "Panim Yafot": ("chassidus_acharonim", "פנים יפות", 25),
    "Avnei Nezer": ("chassidus_acharonim", "אבני נזר", 26),
    "Eglei Tal": ("chassidus_acharonim", "אגלי טל", 27),
}

SORTED_BOOK_PREFIXES: list[tuple[str, tuple[str, str, int]]] = sorted(
    CANONICAL_BOOK_ORDER.items(), key=lambda kv: len(kv[0]), reverse=True
)
BAVLI_BOOK_PREFIXES: tuple[str, ...] = tuple(bk for bk, meta in CANONICAL_BOOK_ORDER.items() if meta[0] == "bavli")

CORPUS_META: dict[str, tuple[str, int]] = {
    "tanach": ('תנ"ך', 1),
    "bavli": ("תלמוד בבלי", 2),
    "yerushalmi": ("תלמוד ירושלמי", 3),
    "mishnah_tosefta": ("משנה ותוספתא", 4),
    "midrash_aggadah": ('מדרשי חז"ל', 5),
    "midrash_halacha": ("מדרשי הלכה", 6),
    "zohar_kabbalah": ("זוהר וקבלה", 7),
    "rishonim": ("ראשונים ופוסקים", 8),
    "maharal": ('ספרי המהר"ל מפראג', 9),
    "chassidus_acharonim": ("ספרי החסידות והאחרונים", 10),
    "shem_mishmuel": ("ספר שם משמואל (השוואות פנימיות)", 11),
}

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

STREAM_LABELS_HE: dict[str, str] = {
    "sochatchov_avnei_nezer": "בית אבא – אבני נזר / סוכטשוב",
    "kotzk_gur_peshischa": "בית קוצק, פשיסחא וגור",
    "izhbitz_radzin_lublin": "איזביצה, ראדזין ולובלין",
    "classic_chassidus": 'חסידות קלאסית וחב"ד',
    "maharal": 'תורת המהר"ל מפראג',
    "kabbalah_rishonim": "קבלה, ראשונים ומחשבה",
    "mussar_machshavah": "מוסר ומחשבה",
    "parshanut_aggadah": "פרשנות המקרא ואגדתא",
    "lomdus_halacha": "למדנות והלכה",
    "intra_shem_mishmuel": "שם משמואל במקומות אחרים",
}

# Prefix-ordered rules mapping Sefaria reference prefixes -> (stream_id, book_he, author_he, category)
STREAM_PREFIX_RULES: list[tuple[str, str, str, str, str]] = [
    # Intra Shem MiShmuel
    ("Shem MiShmuel", "intra_shem_mishmuel", "שם משמואל", "רבי שמואל בורנשטיין מסוכטשוב", "acharonim_chassidus"),
    # Sochatchov / Avnei Nezer
    ("Avnei Nezer", "sochatchov_avnei_nezer", "אבני נזר", "רבי אברהם בורנשטיין מסוכטשוב", "acharonim_chassidus"),
    ("Eglei Tal", "sochatchov_avnei_nezer", "אגלי טל", "רבי אברהם בורנשטיין מסוכטשוב", "acharonim_chassidus"),
    # Kotzk / Gur / Peshischa
    ("Sefat Emet on ", "kotzk_gur_peshischa", 'שפת אמת על הש"ס', "רבי יהודה אריה ליב אלתר מגור", "acharonim_chassidus"),
    ("Sefat Emet", "kotzk_gur_peshischa", "שפת אמת", "רבי יהודה אריה ליב אלתר מגור", "acharonim_chassidus"),
    ("Chiddushei HaRim", "kotzk_gur_peshischa", 'חידושי הרי"ם', "רבי יצחק מאיר אלתר מגור", "acharonim_chassidus"),
    ("Chidushei HaRim", "kotzk_gur_peshischa", 'חידושי הרי"ם', "רבי יצחק מאיר אלתר מגור", "acharonim_chassidus"),
    ("Kol Simchah", "kotzk_gur_peshischa", "קול שמחה", "רבי שמחה בונם מפשיסחא", "acharonim_chassidus"),
    ("Emet VeEmunah", "kotzk_gur_peshischa", "אמת ואמונה", "רבי מנחם מנדל מקוצק", "acharonim_chassidus"),
    ("Amud HaEmet", "kotzk_gur_peshischa", "עמוד האמת", "רבי מנחם מנדל מקוצק", "acharonim_chassidus"),
    ("Siach Sarfei Kodesh", "kotzk_gur_peshischa", "שיח שרפי קודש", "בית קוצק ופשיסחא", "acharonim_chassidus"),
    ("Ramatayim Tzofim", "kotzk_gur_peshischa", "רמתיים צופים", "בית פשיסחא", "acharonim_chassidus"),
    # Izbica / Radzin / Lublin & Kozhnitz
    ("Mei HaShiloach", "izhbitz_radzin_lublin", "מי השילוח", "רבי מרדכי יוסף ליינר מאיזביצה", "acharonim_chassidus"),
    ("Beit Yaakov on Torah", "izhbitz_radzin_lublin", "בית יעקב", "רבי יעקב ליינר מאיזביצא", "acharonim_chassidus"),
    ("Peri Tzadik", "izhbitz_radzin_lublin", "פרי צדיק", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Pri Tzadik", "izhbitz_radzin_lublin", "פרי צדיק", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Tzidkat HaTzadik", "izhbitz_radzin_lublin", "צדקת הצדיק", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Sod Yesharim", "izhbitz_radzin_lublin", "סוד ישרים", "רבי גרשון העניך מראדזין", "acharonim_chassidus"),
    ("Divrei Soferim", "izhbitz_radzin_lublin", "דברי סופרים", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Machshavot Charutz", "izhbitz_radzin_lublin", "מחשבות חרוץ", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Resisei Layla", "izhbitz_radzin_lublin", "רסיסי לילה", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Dover Tzedek", "izhbitz_radzin_lublin", "דובר צדק", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Takanat HaShavin", "izhbitz_radzin_lublin", "תקנת השבים", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Yisrael Kedoshim", "izhbitz_radzin_lublin", "ישראל קדושים", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Kometz HaMinchah", "izhbitz_radzin_lublin", "קומץ המנחה", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Ohr Zarua LaTzadik", "izhbitz_radzin_lublin", "אור זרוע לצדיק", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Divrei Chalomot", "izhbitz_radzin_lublin", "דברי חלומות", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Poked Akarim", "izhbitz_radzin_lublin", "פוקד עקרים", "רבי צדוק הכהן מלובלין", "acharonim_chassidus"),
    ("Avodat Yisrael", "izhbitz_radzin_lublin", "עבודת ישראל", "המגיד מקוזניץ", "acharonim_chassidus"),
    ("Divrei Emet", "izhbitz_radzin_lublin", "דברי אמת", "החוזה מלובלין", "acharonim_chassidus"),
    # Classic Chassidus & Chabad
    ("Tanya", "classic_chassidus", "תניא", "רבי שניאור זלמן מלאדי (בעל התניא)", "acharonim_chassidus"),
    ("Torah Or", "classic_chassidus", "תורה אור", "רבי שניאור זלמן מלאדי (בעל התניא)", "acharonim_chassidus"),
    ("Likkutei Torah", "classic_chassidus", "לקוטי תורה", "רבי שניאור זלמן מלאדי (בעל התניא)", "acharonim_chassidus"),
    ("Likutei Torah", "classic_chassidus", "לקוטי תורה", "רבי שניאור זלמן מלאדי (בעל התניא)", "acharonim_chassidus"),
    ("Kedushat Levi", "classic_chassidus", "קדושת לוי", "רבי לוי יצחק מברדיטשוב", "acharonim_chassidus"),
    ("Noam Elimelech", "classic_chassidus", "נועם אלימלך", "רבי אלימלך מליז'ענסק", "acharonim_chassidus"),
    ("Noam Elimelekh", "classic_chassidus", "נועם אלימלך", "רבי אלימלך מליז'ענסק", "acharonim_chassidus"),
    ("Bnei Yissaschar", "classic_chassidus", "בני יששכר", "רבי צבי אלימלך שפירא מדינוב", "acharonim_chassidus"),
    ("Agra DeKallah", "classic_chassidus", "אגרא דכלה", "רבי צבי אלימלך שפירא מדינוב", "acharonim_chassidus"),
    ("Agra DeKala", "classic_chassidus", "אגרא דכלה", "רבי צבי אלימלך שפירא מדינוב", "acharonim_chassidus"),
    ("Me'or Einayim", "classic_chassidus", "מאור עינים", "רבי מנחם נחום מטשרנוביל", "acharonim_chassidus"),
    ("Ohev Yisrael", "classic_chassidus", "אוהב ישראל", "רבי אברהם יהושע השיל מאפטא", "acharonim_chassidus"),
    ("Maor VaShemesh", "classic_chassidus", "מאור ושמש", "רבי קלונימוס קלמן אפשטיין מקראקא", "acharonim_chassidus"),
    (
        "Degel Machaneh Ephraim",
        "classic_chassidus",
        "דגל מחנה אפרים",
        "רבי משה חיים אפרים מסדילקוב",
        "acharonim_chassidus",
    ),
    ("Tiferet Shlomo", "classic_chassidus", "תפארת שלמה", "רבי שלמה הכהן מראדומסק", "acharonim_chassidus"),
    ("Likutei Moharan", "classic_chassidus", 'ליקוטי מוהר"ן', "רבי נחמן מברסלב", "acharonim_chassidus"),
    ("Likkutei Moharan", "classic_chassidus", 'ליקוטי מוהר"ן', "רבי נחמן מברסלב", "acharonim_chassidus"),
    ("Likutei Halakhot", "classic_chassidus", "ליקוטי הלכות", "רבי נתן מברסלב", "acharonim_chassidus"),
    ("Likkutei Halakhot", "classic_chassidus", "ליקוטי הלכות", "רבי נתן מברסלב", "acharonim_chassidus"),
    ("Arvei Nachal", "classic_chassidus", "ערבי נחל", "רבי דוד שלמה אייבשיץ", "acharonim_chassidus"),
    ("Be'er Mayim Chaim", "classic_chassidus", "באר מים חיים", "רבי חיים מצ'רנוביץ", "acharonim_chassidus"),
    ("Sidduro Shel Shabbat", "classic_chassidus", "סידורו של שבת", "רבי חיים טירר מצ'רנוביץ", "acharonim_chassidus"),
    ("Bat Ayin", "classic_chassidus", "בת עין", "רבי אברהם דב מאבריטש", "acharonim_chassidus"),
    ("Toldot Yaakov Yosef", "classic_chassidus", "תולדות יעקב יוסף", "רבי יעקב יוסף מפולנאה", "acharonim_chassidus"),
    ("Ben Porat Yosef", "classic_chassidus", "בן פורת יוסף", "רבי יעקב יוסף מפולנאה", "acharonim_chassidus"),
    ("Tzofnat Paneach", "classic_chassidus", "צפנת פענח", "רבי יעקב יוסף מפולנאה", "acharonim_chassidus"),
    ("Tzava'at HaRivash", "classic_chassidus", 'צוואת הריב"ש', "הבעל שם טוב והמגיד ממזריטש", "acharonim_chassidus"),
    ("Maggid Devarav leYaakov", "classic_chassidus", "מגיד דבריו ליעקב", "המגיד ממזריטש", "acharonim_chassidus"),
    ("Keter Shem Tov", "classic_chassidus", "כתר שם טוב", "הבעל שם טוב", "acharonim_chassidus"),
    ("Yismach Moshe", "classic_chassidus", "ישמח משה", "רבי משה טייטלבוים מאוהל", "acharonim_chassidus"),
    ("Yosher Divrei Emet", "classic_chassidus", "יושר דברי אמת", "רבי משולם פייבוש מזברז'", "acharonim_chassidus"),
    ("Ketonet Pasim", "classic_chassidus", "כתונת פסים", "רבי יעקב יוסף מאוסטראה", "acharonim_chassidus"),
    ("Ohr LaShamayim", "classic_chassidus", "אור לשמים", "רבי מאיר הלוי מאפטא", "acharonim_chassidus"),
    ("Ohr HaMeir", "classic_chassidus", "אור המאיר", "רבי זאב וולף מז'יטומיר", "acharonim_chassidus"),
    ("Beit Aharon", "classic_chassidus", "בית אהרן", "רבי אהרן מקרלין", "acharonim_chassidus"),
    ("Zera Kodesh", "classic_chassidus", "זרע קודש", "רבי נפתלי צבי מרופשיץ", "acharonim_chassidus"),
    ("Chayyim VaChesed", "classic_chassidus", "חיים וחסד", "רבי חיים חייקל מאמדור", "acharonim_chassidus"),
    # Shela (Kabbalah & Rishonim / pre-Chassidic)
    (
        "Shenei Luchot HaBerit",
        "kabbalah_rishonim",
        'שני לוחות הברית (של"ה)',
        'רבי ישעיה הורוביץ (השל"ה)',
        "zohar_kabbalah",
    ),
    (
        "Shenei Luchot HaBrit",
        "kabbalah_rishonim",
        'שני לוחות הברית (של"ה)',
        'רבי ישעיה הורוביץ (השל"ה)',
        "zohar_kabbalah",
    ),
    (
        "Shnei Luchot HaBrit",
        "kabbalah_rishonim",
        'שני לוחות הברית (של"ה)',
        'רבי ישעיה הורוביץ (השל"ה)',
        "zohar_kabbalah",
    ),
    # Maharsha & Talmudic Aggadot / Halachot (must precede generic Maharal Chidushei Agadot / Be'er HaGolah)
    (
        "Chidushei Aggadot on ",
        "parshanut_aggadah",
        'חידושי אגדות מהרש"א',
        'רבי שמואל אליעזר איידלס (מהרש"א)',
        "acharonim_chassidus",
    ),
    (
        "Chiddushei Aggadot",
        "parshanut_aggadah",
        'חידושי אגדות מהרש"א',
        'רבי שמואל אליעזר איידלס (מהרש"א)',
        "acharonim_chassidus",
    ),
    (
        "Chidushei Aggadot",
        "parshanut_aggadah",
        'חידושי אגדות מהרש"א',
        'רבי שמואל אליעזר איידלס (מהרש"א)',
        "acharonim_chassidus",
    ),
    (
        "Chiddushei Agadot on ",
        "parshanut_aggadah",
        'חידושי אגדות מהרש"א',
        'רבי שמואל אליעזר איידלס (מהרש"א)',
        "acharonim_chassidus",
    ),
    (
        "Chidushei Halachot",
        "lomdus_halacha",
        'חידושי הלכות מהרש"א',
        'רבי שמואל אליעזר איידלס (מהרש"א)',
        "acharonim_chassidus",
    ),
    (
        "Chiddushei Halachot",
        "lomdus_halacha",
        'חידושי הלכות מהרש"א',
        'רבי שמואל אליעזר איידלס (מהרש"א)',
        "acharonim_chassidus",
    ),
    ("Be'er HaGolah on Shulchan", "lomdus_halacha", 'באר הגולה על שו"ע', "רבי משה רבקש", "acharonim_chassidus"),
    # Maharal (includes Derekh Chayyim double-y Sefaria spelling!)
    ("Ner Mitzvah", "maharal", "נר מצוה", 'מהר"ל מפראג', "maharal"),
    ("Gevurot Hashem", "maharal", "גבורות ה'", 'מהר"ל מפראג', "maharal"),
    ("Netzach Yisrael", "maharal", "נצח ישראל", 'מהר"ל מפראג', "maharal"),
    ("Tiferet Yisrael", "maharal", "תפארת ישראל", 'מהר"ל מפראג', "maharal"),
    ("Netivot Olam", "maharal", "נתיבות עולם", 'מהר"ל מפראג', "maharal"),
    ("Be'er HaGolah", "maharal", "באר הגולה", 'מהר"ל מפראג', "maharal"),
    ("Derekh Chayyim", "maharal", "דרך חיים", 'מהר"ל מפראג', "maharal"),
    ("Derekh Chayim", "maharal", "דרך חיים", 'מהר"ל מפראג', "maharal"),
    ("Derech Chaim", "maharal", "דרך חיים", 'מהר"ל מפראג', "maharal"),
    ("Or Chadash", "maharal", "אור חדש", 'מהר"ל מפראג', "maharal"),
    ("Chidushei Agadot", "maharal", 'חידושי אגדות מהר"ל', 'מהר"ל מפראג', "maharal"),
    ("Chiddushei Aggadot", "maharal", 'חידושי אגדות מהר"ל', 'מהר"ל מפראג', "maharal"),
    ("Gur Aryeh", "maharal", "גור אריה", 'מהר"ל מפראג', "maharal"),
    # Parshanut & Midrash & Aggadah
    ("Iyun Yaakov", "parshanut_aggadah", "עיון יעקב", "רבי יעקב ריישר", "acharonim_chassidus"),
    ("Etz Yosef", "parshanut_aggadah", "עץ יוסף", "רבי חנוך זונדל ביאליסטוק", "acharonim_chassidus"),
    ("Matnot Kehunah", "parshanut_aggadah", "מתנות כהונה", 'רבי יששכר בער כ"ץ', "acharonim_chassidus"),
    ("Haamek Davar", "parshanut_aggadah", "העמק דבר", "הנצי\"ב מוואלוז'ין", "acharonim_chassidus"),
    ("Meshech Chokhmah", "parshanut_aggadah", "משך חכמה", "רבי מאיר שמחה מדווינסק", "acharonim_chassidus"),
    ("Or HaChaim", "parshanut_aggadah", "אור החיים", "רבי חיים בן עטר", "acharonim_chassidus"),
    ("Kli Yakar", "parshanut_aggadah", "כלי יקר", "רבי שלמה אפרים מלונטשיץ", "acharonim_chassidus"),
    ("Ramban on ", "parshanut_aggadah", 'רמב"ן על התורה', 'רבי משה בן נחמן (רמב"ן)', "rishonim"),
    ("Sforno on ", "parshanut_aggadah", "ספורנו", "רבי עובדיה ספורנו", "rishonim"),
    ("Rabbeinu Bahya", "parshanut_aggadah", "רבנו בחיי", "רבנו בחיי בן אשר", "rishonim"),
    ("Rabeinu Bahya", "parshanut_aggadah", "רבנו בחיי", "רבנו בחיי בן אשר", "rishonim"),
    ("Akeidat Yitzchak", "parshanut_aggadah", "עקידת יצחק", "רבי יצחק עראמה", "rishonim"),
    ("Panim Yafot", "parshanut_aggadah", "פנים יפות", "רבי פנחס הלוי הורוביץ (בעל ההפלאה)", "acharonim_chassidus"),
    (
        "Torat Moshe (Chatam Sofer)",
        "parshanut_aggadah",
        "חתם סופר על התורה",
        "רבי משה סופר (חתם סופר)",
        "acharonim_chassidus",
    ),
    ("Alshich", "parshanut_aggadah", "אלשיך הקדוש", "רבי משה אלשיך", "acharonim_chassidus"),
    ("Torat Moshe", "parshanut_aggadah", "אלשיך הקדוש (תורת משה)", "רבי משה אלשיך", "acharonim_chassidus"),
    ("Abarbanel", "parshanut_aggadah", "אברבנאל", "דון יצחק אברבנאל", "rishonim"),
    ("Malbim", "parshanut_aggadah", 'מלבי"ם', 'רבי מאיר ליבוש (המלבי"ם)', "acharonim_chassidus"),
    ("Chatam Sofer", "parshanut_aggadah", "חתם סופר", "רבי משה סופר (חתם סופר)", "acharonim_chassidus"),
    ("Ba'al HaTurim", "parshanut_aggadah", "בעל הטורים", "רבי יעקב בן אשר", "rishonim"),
    ("Daat Zekenim", "parshanut_aggadah", "דעת זקנים", "בעלי התוספות", "rishonim"),
    ("Rashi on ", "parshanut_aggadah", 'רש"י', 'רבי שלמה יצחקי (רש"י)', "rishonim"),
    ("Tosafot on ", "lomdus_halacha", "תוספות", "בעלי התוספות", "rishonim"),
    ("Rashbam on ", "parshanut_aggadah", 'רשב"ם', 'רבי שמואל בן מאיר (רשב"ם)', "rishonim"),
    ("Ibn Ezra on ", "parshanut_aggadah", "אבן עזרא", "רבי אברהם אבן עזרא", "rishonim"),
    ("Radak on ", "parshanut_aggadah", 'רד"ק', 'רבי דוד קמחי (רד"ק)', "rishonim"),
    ("Bartenura", "parshanut_aggadah", 'רע"ב (ברטנורא)', "רבי עובדיה מברטנורא", "rishonim"),
    ("Bereishit Rabbah", "parshanut_aggadah", "בראשית רבה", 'חז"ל', "midrash_aggadah"),
    ("Bereshit Rabbah", "parshanut_aggadah", "בראשית רבה", 'חז"ל', "midrash_aggadah"),
    ("Shemot Rabbah", "parshanut_aggadah", "שמות רבה", 'חז"ל', "midrash_aggadah"),
    ("Vayikra Rabbah", "parshanut_aggadah", "ויקרא רבה", 'חז"ל', "midrash_aggadah"),
    ("Bamidbar Rabbah", "parshanut_aggadah", "במדבר רבה", 'חז"ל', "midrash_aggadah"),
    ("Devarim Rabbah", "parshanut_aggadah", "דברים רבה", 'חז"ל', "midrash_aggadah"),
    ("Shir HaShirim Rabbah", "parshanut_aggadah", "שיר השירים רבה", 'חז"ל', "midrash_aggadah"),
    ("Ruth Rabbah", "parshanut_aggadah", "רות רבה", 'חז"ל', "midrash_aggadah"),
    ("Kohelet Rabbah", "parshanut_aggadah", "קהלת רבה", 'חז"ל', "midrash_aggadah"),
    ("Esther Rabbah", "parshanut_aggadah", "אסתר רבה", 'חז"ל', "midrash_aggadah"),
    ("Eichah Rabbah", "parshanut_aggadah", "איכה רבה", 'חז"ל', "midrash_aggadah"),
    ("Eikhah Rabbah", "parshanut_aggadah", "איכה רבה", 'חז"ל', "midrash_aggadah"),
    ("Midrash Tanchuma", "parshanut_aggadah", "מדרש תנחומא", 'חז"ל', "midrash_aggadah"),
    ("Yalkut Shimoni", "parshanut_aggadah", "ילקוט שמעוני", 'חז"ל', "midrash_aggadah"),
    ("Pirkei DeRabbi Eliezer", "parshanut_aggadah", "פרקי דרבי אליעזר", "תנא רבי אליעזר", "midrash_aggadah"),
    ("Pesikta Rabbati", "parshanut_aggadah", "פסיקתא רבתי", 'חז"ל', "midrash_aggadah"),
    ("Pesikta D'Rav Kahana", "parshanut_aggadah", "פסיקתא דרב כהנא", 'חז"ל', "midrash_aggadah"),
    ("Pesikta DeRav Kahana", "parshanut_aggadah", "פסיקתא דרב כהנא", 'חז"ל', "midrash_aggadah"),
    ("Midrash Tehillim", "parshanut_aggadah", "מדרש תהלים", 'חז"ל', "midrash_aggadah"),
    ("Midrash Mishlei", "parshanut_aggadah", "מדרש משלי", 'חז"ל', "midrash_aggadah"),
    ("Midrash Lekach Tov", "parshanut_aggadah", "מדרש לקח טוב", 'חז"ל', "midrash_aggadah"),
    ("Midrash Sekhel Tov", "parshanut_aggadah", "מדרש שכל טוב", 'חז"ל', "midrash_aggadah"),
    ("Midrash Aggadah", "parshanut_aggadah", "מדרש אגדה", 'חז"ל', "midrash_aggadah"),
    ("Mekhilta", "parshanut_aggadah", "מכילתא דרבי ישמעאל", 'חז"ל', "midrash_halacha"),
    ("Sifra", "parshanut_aggadah", "ספרא", 'חז"ל', "midrash_halacha"),
    ("Sifrei", "parshanut_aggadah", "ספרי", 'חז"ל', "midrash_halacha"),
    ("Avot D'Rabbi Natan", "parshanut_aggadah", "אבות דרבי נתן", 'חז"ל', "midrash_aggadah"),
    ("Ein Yaakov", "parshanut_aggadah", "עין יעקב", "רבי יעקב בן חביב", "bavli"),
    ("Torah Temimah", "parshanut_aggadah", "תורה תמימה", "רבי ברוך הלוי אפשטיין", "acharonim_chassidus"),
    # Lomdus & Halacha
    ("Sefer HaChinukh", "lomdus_halacha", "ספר החינוך", "מחבר ספר החינוך", "rishonim"),
    ("Minchat Chinukh", "lomdus_halacha", "מנחת חינוך", 'רבי יוסף באב"ד', "acharonim_chassidus"),
    ("Mishneh Torah", "lomdus_halacha", 'משנה תורה לרמב"ם', 'הרמב"ם', "rishonim"),
    ("Hasagot HaRa'avad", "lomdus_halacha", 'השגות הראב"ד', 'הראב"ד', "rishonim"),
    ("Kesef Mishneh", "lomdus_halacha", "כסף משנה", "רבי יוסף קארו", "acharonim_chassidus"),
    ("Maggid Mishneh", "lomdus_halacha", "מגיד משנה", "רבי וידאל די טולושא", "rishonim"),
    ("Lechem Mishneh", "lomdus_halacha", "לחם משנה", "רבי אברהם די בוטון", "acharonim_chassidus"),
    ("Shulchan Arukh", "lomdus_halacha", "שולחן ערוך", "רבי יוסף קארו", "acharonim_chassidus"),
    ("Shulchan Aruch", "lomdus_halacha", "שולחן ערוך", "רבי יוסף קארו", "acharonim_chassidus"),
    ("Tur,", "lomdus_halacha", "ארבעה טורים", "רבי יעקב בעל הטורים", "rishonim"),
    ("Arba'ah Turim", "lomdus_halacha", "ארבעה טורים", "רבי יעקב בעל הטורים", "rishonim"),
    ("Beit Yosef", "lomdus_halacha", "בית יוסף", "רבי יוסף קארו", "rishonim"),
    ("Magen Avraham", "lomdus_halacha", "מגן אברהם", "רבי אברהם אבלי גומבינר", "acharonim_chassidus"),
    ("Turei Zahav", "lomdus_halacha", 'ט"ז על שולחן ערוך', 'רבי דוד הלוי סגל (הט"ז)', "acharonim_chassidus"),
    ("Siftei Kohen", "lomdus_halacha", 'ש"ך על שולחן ערוך', 'רבי שבתי כהן (הש"ך)', "acharonim_chassidus"),
    ("Ran on ", "lomdus_halacha", 'ר"ן על הש"ס', 'רבינו ניסים (הר"ן)', "rishonim"),
    ("Chiddushei HaRan", "lomdus_halacha", 'חידושי הר"ן', 'רבינו ניסים (הר"ן)', "rishonim"),
    ("Chidushei HaRan", "lomdus_halacha", 'חידושי הר"ן', 'רבינו ניסים (הר"ן)', "rishonim"),
    ("Chiddushei HaRashba", "lomdus_halacha", 'חידושי הרשב"א', 'הרשב"א', "rishonim"),
    ("Chidushei HaRashba", "lomdus_halacha", 'חידושי הרשב"א', 'הרשב"א', "rishonim"),
    ("Chiddushei HaRitva", "lomdus_halacha", 'חידושי הריטב"א', 'הריטב"א', "rishonim"),
    ("Chiddushei HaRamban", "lomdus_halacha", 'חידושי הרמב"ן', 'הרמב"ן', "rishonim"),
    ("Sha'agat Aryeh", "lomdus_halacha", "שאגת אריה", "רבי אריה ליב גינצבורג", "acharonim_chassidus"),
    ("Sefer Mitzvot Gadol", "lomdus_halacha", 'סמ"ג', "רבי משה מקוצי", "rishonim"),
    ("Mishnah Berurah", "lomdus_halacha", "משנה ברורה", "החפץ חיים", "acharonim_chassidus"),
    # Mussar & Machshavah
    ("Derashot HaRan", "mussar_machshavah", 'דרשות הר"ן', 'רבינו ניסים גירונדי (הר"ן)', "rishonim"),
    ("Kuzari", "mussar_machshavah", "ספר הכוזרי", 'רבי יהודה הלוי (ריה"ל)', "rishonim"),
    ("Chovot HaLevavot", "mussar_machshavah", "חובות הלבבות", "רבינו בחיי אבן פקודה", "rishonim"),
    ("Duties of the Heart", "mussar_machshavah", "חובות הלבבות", "רבינו בחיי אבן פקודה", "rishonim"),
    ("Guide for the Perplexed", "mussar_machshavah", "מורה נבוכים", 'הרמב"ם', "rishonim"),
    ("Moreh Nevukhim", "mussar_machshavah", "מורה נבוכים", 'הרמב"ם', "rishonim"),
    ("Sefer HaIkkarim", "mussar_machshavah", "ספר העיקרים", "רבי יוסף אלבו", "rishonim"),
    ("Emunot VeDeot", "mussar_machshavah", "אמונות ודעות", "רבי סעדיה גאון", "rishonim"),
    ("Nefesh HaChayim", "mussar_machshavah", "נפש החיים", "רבי חיים מוואלוז'ין", "acharonim_chassidus"),
    ("Mesillat Yesharim", "mussar_machshavah", "מסילת ישרים", 'רבי משה חיים לוצאטו (הרמח"ל)', "acharonim_chassidus"),
    ("Derekh Hashem", "mussar_machshavah", "דרך ה'", 'רבי משה חיים לוצאטו (הרמח"ל)', "acharonim_chassidus"),
    ("Da'at Tevunot", "mussar_machshavah", "דעת תבונות", 'רבי משה חיים לוצאטו (הרמח"ל)', "acharonim_chassidus"),
    ("Orchot Tzaddikim", "mussar_machshavah", "אורחות צדיקים", "ראשונים / מוסר", "rishonim"),
    ("Sha'arei Teshuvah", "mussar_machshavah", "שערי תשובה", "רבינו יונה מגירונדי", "rishonim"),
    ("Kad HaKemach", "mussar_machshavah", "כד הקמח", "רבינו בחיי בן אשר", "rishonim"),
    ("Menorat HaMaor", "mussar_machshavah", "מנורת המאור", "רבי יצחק אבוהב", "rishonim"),
    ("Reishit Chokhmah", "mussar_machshavah", "ראשית חכמה", "רבי אליהו די וידאש", "zohar_kabbalah"),
    ("Reshit Chokhmah", "mussar_machshavah", "ראשית חכמה", "רבי אליהו די וידאש", "zohar_kabbalah"),
    ("Tomer Devorah", "mussar_machshavah", "תומר דבורה", 'רבי משה קורדובירו (הרמ"ק)', "zohar_kabbalah"),
    ("Pirkei Avot", "mussar_machshavah", "פרקי אבות", "משנה", "mishnah_tosefta"),
    # Kabbalah & Zohar (Zohar Chadash & Tikkunei Zohar must precede Zohar)
    ("Zohar Chadash", "kabbalah_rishonim", "זוהר חדש", 'מדרש רשב"י', "zohar_kabbalah"),
    ("Tikkunei Zohar", "kabbalah_rishonim", "תיקוני זוהר", 'מדרש רשב"י', "zohar_kabbalah"),
    ("Zohar", "kabbalah_rishonim", "זוהר הקדוש", "תנא רבי שמעון בר יוחאי", "zohar_kabbalah"),
    ("Sefer Yetzirah", "kabbalah_rishonim", "ספר יצירה", "תנא אברהם אבינו / קבלה", "zohar_kabbalah"),
    ("Etz Chaim", "kabbalah_rishonim", "ספר עץ חיים", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Sefer Etz Chaim", "kabbalah_rishonim", "ספר עץ חיים", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Pri Etz Chaim", "kabbalah_rishonim", "פרי עץ חיים", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Shaar HaKavanot", "kabbalah_rishonim", "שער הכוונות", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Sha'ar HaKavanot", "kabbalah_rishonim", "שער הכוונות", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Shaar HaPesukim", "kabbalah_rishonim", "שער הפסוקים", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Sha'ar HaPesukim", "kabbalah_rishonim", "שער הפסוקים", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Shaar HaGilgulim", "kabbalah_rishonim", "שער הגלגולים", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Sha'ar HaGilgulim", "kabbalah_rishonim", "שער הגלגולים", 'רבי חיים ויטאל (כתבי האר"י)', "zohar_kabbalah"),
    ("Pardes Rimmonim", "kabbalah_rishonim", "פרדס רמונים", 'רבי משה קורדובירו (הרמ"ק)', "zohar_kabbalah"),
    ("Pardes Rimonim", "kabbalah_rishonim", "פרדס רמונים", 'רבי משה קורדובירו (הרמ"ק)', "zohar_kabbalah"),
    ("Megaleh Amukot", "kabbalah_rishonim", "מגלה עמוקות", "רבי נתן נטע שפירא", "zohar_kabbalah"),
    ("Megalleh Amukkot", "kabbalah_rishonim", "מגלה עמוקות", "רבי נתן נטע שפירא", "zohar_kabbalah"),
]

# Curated whitelist of classical Hebrew Chassidus, Maharal & Machshavah works for parallel footnotes:
# prefix -> (sefer_he, author_he, intellectual_stream, stream_label_he)
CHASSIDIC_MAHARAL_CATALOG: dict[str, tuple[str, str, str, str]] = {
    "Avnei Nezer": (
        "אבני נזר",
        "רבי אברהם בורנשטיין מסוכטשוב",
        "sochatchov_avnei_nezer",
        STREAM_LABELS_HE["sochatchov_avnei_nezer"],
    ),
    "Eglei Tal": (
        "אגלי טל",
        "רבי אברהם בורנשטיין מסוכטשוב",
        "sochatchov_avnei_nezer",
        STREAM_LABELS_HE["sochatchov_avnei_nezer"],
    ),
    "Sefat Emet": (
        "שפת אמת",
        "רבי יהודה אריה לייב אלתר מגור",
        "kotzk_gur_peshischa",
        STREAM_LABELS_HE["kotzk_gur_peshischa"],
    ),
    "Chiddushei HaRim": (
        'חידושי הרי"ם',
        "רבי יצחק מאיר אלתר מגור",
        "kotzk_gur_peshischa",
        STREAM_LABELS_HE["kotzk_gur_peshischa"],
    ),
    "Chidushei HaRim": (
        'חידושי הרי"ם',
        "רבי יצחק מאיר אלתר מגור",
        "kotzk_gur_peshischa",
        STREAM_LABELS_HE["kotzk_gur_peshischa"],
    ),
    "Kol Simchah": (
        "קול שמחה",
        "רבי שמחה בונם מפשיסחא",
        "kotzk_gur_peshischa",
        STREAM_LABELS_HE["kotzk_gur_peshischa"],
    ),
    "Amud HaEmet": ("עמוד האמת", "רבי מנחם מנדל מקוצק", "kotzk_gur_peshischa", STREAM_LABELS_HE["kotzk_gur_peshischa"]),
    "Mei HaShiloach": (
        "מי השילוח",
        "רבי מרדכי יוסף ליינר מאיזביצא",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Beit Yaakov on Torah": (
        "בית יעקב",
        "רבי יעקב ליינר מאיזביצא",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Sod Yesharim": (
        "סוד ישרים",
        "רבי גרשון העניך מראדזין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Pri Tzadik": (
        "פרי צדיק",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Peri Tzadik": (
        "פרי צדיק",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Tzidkat HaTzadik": (
        "צדקת הצדיק",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Dover Tzedek": (
        "דובר צדק",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Resisei Layla": (
        "רסיסי לילה",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Machshavot Charutz": (
        "מחשבות חרוץ",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Divrei Soferim": (
        "דברי סופרים",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Takanat HaShavin": (
        "תקנת השבים",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Yisrael Kedoshim": (
        "ישראל קדושים",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Kometz HaMinchah": (
        "קומץ המנחה",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Ohr Zarua LaTzadik": (
        "אור זרוע לצדיק",
        "רבי צדוק הכהן מלובלין",
        "izhbitz_radzin_lublin",
        STREAM_LABELS_HE["izhbitz_radzin_lublin"],
    ),
    "Kedushat Levi": (
        "קדושת לוי",
        "רבי לוי יצחק מברדיטשוב",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Noam Elimelech": (
        "נועם אלימלך",
        "רבי אלימלך מליז'נסק",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Noam Elimelekh": (
        "נועם אלימלך",
        "רבי אלימלך מליז'נסק",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Bnei Yissaschar": (
        "בני יששכר",
        "רבי צבי אלימלך מדינוב",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Agra DeKala": ("אגרא דכלה", "רבי צבי אלימלך מדינוב", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Agra DeKallah": ("אגרא דכלה", "רבי צבי אלימלך מדינוב", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Degel Machaneh Ephraim": (
        "דגל מחנה אפרים",
        "רבי משה חיים אפרים מסדילקוב",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Me'or Einayim": (
        "מאור עינים",
        "רבי מנחם נחום מטשרנוביל",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Toldot Yaakov Yosef": (
        "תולדות יעקב יוסף",
        "רבי יעקב יוסף מפולנאה",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Tzava'at HaRivash": (
        'צוואת הריב"ש',
        "הבעל שם טוב והמגיד ממזריטש",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Ohev Yisrael": (
        "אוהב ישראל",
        "רבי אברהם יהושע השיל מאפטא",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Maor VaShemesh": (
        "מאור ושמש",
        "רבי קלונימוס קלמן אפשטיין מקראקא",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Tiferet Shlomo": (
        "תפארת שלמה",
        "רבי שלמה הכהן מראדומסק",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Yismach Moshe": (
        "ישמח משה",
        "רבי משה טייטלבוים מאוהל",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Bat Ayin": ("בת עין", "רבי אברהם דוב מאווריטש", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Be'er Mayim Chaim": (
        "באר מים חיים",
        "רבי חיים טירר מצ'רנוביץ",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Sidduro Shel Shabbat": (
        "סידורו של שבת",
        "רבי חיים טירר מצ'רנוביץ",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Arvei Nachal": ("ערבי נחל", "רבי דוד שלמה אייבשיץ", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Yosher Divrei Emet": (
        "יושר דברי אמת",
        "רבי משולם פייבוש מזברז'",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Ketonet Pasim": (
        "כתונת פסים",
        "רבי יעקב יוסף מאוסטראה",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Ohr LaShamayim": ("אור לשמים", "רבי מאיר הלוי מאפטא", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Esh Kodesh": (
        "אש קודש",
        "רבי קלונימוס קלמן שפירא מפיאסצנא",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Bnei Machshava Tova": (
        "בני מחשבה טובה",
        "רבי קלונימוס קלמן שפירא מפיאסצנא",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Torah Or": (
        "תורה אור",
        "רבי שניאור זלמן מלאדי (בעל התניא)",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Likkutei Torah": (
        "לקוטי תורה",
        "רבי שניאור זלמן מלאדי (בעל התניא)",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Tanya": ("תניא", "רבי שניאור זלמן מלאדי", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Likutei Moharan": ('ליקוטי מוהר"ן', "רבי נחמן מברסלב", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Likkutei Moharan": (
        'ליקוטי מוהר"ן',
        "רבי נחמן מברסלב",
        "classic_chassidus",
        STREAM_LABELS_HE["classic_chassidus"],
    ),
    "Likutei Halakhot": ("ליקוטי הלכות", "רבי נתן מברסלב", "classic_chassidus", STREAM_LABELS_HE["classic_chassidus"]),
    "Ner Mitzvah": ("נר מצוה", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Gur Aryeh": ("גור אריה", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Netzach Yisrael": ("נצח ישראל", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Gevurot Hashem": ("גבורות ה'", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Tiferet Yisrael": ("תפארת ישראל", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Netivot Olam": ("נתיבות עולם", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Derech Chaim": ("דרך חיים", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Derekh Chayim": ("דרך חיים", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Derekh Chayyim": ("דרך חיים", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Chidushei Agadot": ('חידושי אגדות מהר"ל', 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Chiddushei Aggadot": ('חידושי אגדות מהר"ל', 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Be'er HaGolah": ("באר הגולה", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Or Chadash": ("אור חדש", 'מהר"ל מפראג', "maharal", STREAM_LABELS_HE["maharal"]),
    "Nefesh HaChayim": ("נפש החיים", "רבי חיים מוולוז'ין", "mussar_machshavah", STREAM_LABELS_HE["mussar_machshavah"]),
}

# 5-tuple book metadata compatible with `build_local_db.BOOK_META`:
# prefix -> (sefer_he, author_he, category, stream, stream_label_he)
BOOK_META: dict[str, tuple[str, str, str, str, str]] = {
    prefix: (
        sefer_he,
        author_he,
        "maharal" if stream == "maharal" else ("rishonim" if prefix == "Nefesh HaChayim" else "chassidus_acharonim"),
        stream,
        stream_lbl,
    )
    for prefix, (sefer_he, author_he, stream, stream_lbl) in CHASSIDIC_MAHARAL_CATALOG.items()
}
BOOK_META.update(
    {
        "Or HaChaim": (
            "אור החיים",
            "רבי חיים בן עטר",
            "rishonim",
            "parshanut_aggadah",
            STREAM_LABELS_HE["parshanut_aggadah"],
        ),
        "Ramban": ('רמב"ן', "רבי משה בן נחמן", "rishonim", "parshanut_aggadah", STREAM_LABELS_HE["parshanut_aggadah"]),
        "Zohar": (
            "זוהר הקדוש",
            "רבי שמעון בר יוחאי",
            "zohar_kabbalah",
            "kabbalah_rishonim",
            STREAM_LABELS_HE["kabbalah_rishonim"],
        ),
    }
)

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


def compute_sort_key(ref: str) -> str:
    """Compute zero-padded canonical sort key for Bavli daf/amud or chapter/verse references."""
    m_daf = _DAF_RE.search(ref)
    if m_daf and ref.startswith(BAVLI_BOOK_PREFIXES):
        daf = int(m_daf.group(1))
        amud = 1 if m_daf.group(2) == "a" else 2
        seg = int(m_daf.group(3) or 1)
        return f"{daf:03d}.{amud}.{seg:03d}"
    nums = [int(x) for x in _NUM_RE.findall(ref)]
    if nums:
        return ".".join(f"{n:04d}" for n in nums[:3])
    return ref


def _author_for_category(cat_l: str) -> str:
    if "midrash" in cat_l:
        return 'חז"ל'
    if "talmud" in cat_l or "bavli" in cat_l:
        return "תלמוד בבלי"
    return "ראשונים / קבלה"


def classify_stream(sefaria_ref: str, book_he: str = "", category: str = "") -> tuple[str, str, str, str, str]:
    """Classify a Sefaria reference into `(stream_id, stream_label_he, book_he, author_he, category)`."""
    from .works_registry import get_works_registry

    reg = get_works_registry()
    reg_ent = reg.lookup_sefaria(sefaria_ref)

    for prefix, stream_id, bk_he, auth_he, cat in STREAM_PREFIX_RULES:
        if sefaria_ref.startswith(prefix):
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
        return ("diyuk_wording", anc_text[:45].strip())
    if any(k in ctx for k in ("ליישב", "סתירת", "ורמינהו", "והא כתיב")):
        return ("resolved_contradiction", None)
    if seg_obj.get("discourse_role") == "kushya" or any(k in ctx for k in ("יפלא", "להבין", "הקשה", "קשה")):
        return ("kushya_target", None)
    if c_idx == 1 and seg_obj["seg_index"] <= 2:
        return ("opening_catalyst", None)
    return ("proof_text", None)
