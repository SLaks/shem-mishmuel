#!/usr/bin/env python3
"""
Builds the Local Hybrid Sefaria Database (`local_db/sefaria.sqlite`: FTS5 BM25 +
Co-Citation Graph + Sublinear TF-IDF Concept Vectors) and generates deterministic
pre-grounded packets for all 96 Maamarim of Vayeshev (15) & Chanukah (81).

Zero network calls, zero paid APIs, 100% deterministic local execution.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import rashei_tevos_resolver as rtr  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
CORPUS_DIR = RAW_DIR / "corpus"
COCITE_DIR = RAW_DIR / "cocitations"
NAKDAN_DIR = RAW_DIR / "nakdan"
PACKETS_DIR = ROOT / "local_db" / "packets"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

NIKUD_CANT_RE = re.compile(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]")
NON_HEB_WORDS_RE = re.compile(r"[^\u05D0-\u05EA\s]")


def strip_nikud(text: str) -> str:
    return NIKUD_CANT_RE.sub("", text)


def clean_html(text: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", text)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("\u05be", " ")  # maqaf -> space for clean matching, Wait: keep in raw? Let's keep raw clean of HTML only!
    return re.sub(r"\s+", " ", s).strip()


def clean_raw_keep_punct(text: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", text)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_consonants(text: str) -> str:
    s = (text or "").replace("\u05be", " ").replace("־", " ").replace("\u05c0", " ").replace("\u05c3", " ").replace("\u05c6", " ")
    s = strip_nikud(s)
    s = s.replace("אלקים", "אלהים").replace("ה'", "יהוה").replace("ה׳", "יהוה")
    s = NON_HEB_WORDS_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def make_4grams(cons_text: str) -> str:
    words = [w for w in cons_text.split() if len(w) >= 2]
    if len(words) < 4:
        return " ".join("_".join(words) for _ in [1] if words)
    return " ".join("_".join(words[i : i + 4]) for i in range(len(words) - 3))


def ref_to_sefaria_url(ref: str) -> str:
    # Convert "Genesis 37:2" -> "https://www.sefaria.org/Genesis.37.2"
    # Keep commas, replace spaces with '_', colons with '.'
    r = ref.strip().replace(" ", "_").replace(":", ".")
    return f"https://www.sefaria.org/{r}"


# Metadata mapping for Chassidic, Maharal, and Canonical books
BOOK_META: dict[str, tuple[str, str, str, str, str]] = {
    # prefix -> (sefer_he, author_he, category, stream, stream_label_he)
    "Sefat Emet": ("שפת אמת", "רבי יהודה אריה לייב אלתר מגור", "chassidus_acharonim", "kotzk_gur_peshischa", "קוצק – גור – פשיסחא"),
    "Kedushat Levi": ("קדושת לוי", "רבי לוי יצחק מברדיטשוב", "chassidus_acharonim", "classic_chassidus", "חסידות ראשונים"),
    "Noam Elimelech": ("נועם אלימלך", "רבי אלימלך מליז'נסק", "chassidus_acharonim", "classic_chassidus", "חסידות ראשונים"),
    "Mei HaShiloach": ("מי השילוח", "רבי מרדכי יוסף ליינר מאיזביצא", "chassidus_acharonim", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Pri Tzadik": ("פרי צדיק", "רבי צדוק הכהן מלובלין", "chassidus_acharonim", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Peri Tzadik": ("פרי צדיק", "רבי צדוק הכהן מלובלין", "chassidus_acharonim", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Tzidkat HaTzadik": ("צדקת הצדיק", "רבי צדוק הכהן מלובלין", "chassidus_acharonim", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Bnei Yissaschar": ("בני יששכר", "רבי צבי אלימלך מדינוב", "chassidus_acharonim", "classic_chassidus", "חסידות גליציה ופולין"),
    "Degel Machaneh Ephraim": ("דגל מחנה אפרים", "רבי משה חיים אפרים מסדילקוב", "chassidus_acharonim", "classic_chassidus", "בית הבעש\"ט"),
    "Me'or Einayim": ("מאור עינים", "רבי מנחם נחום מטשרנוביל", "chassidus_acharonim", "classic_chassidus", "בית הבעש\"ט"),
    "Ohev Yisrael": ("אוהב ישראל", "רבי אברהם יהושע השיל מאפטא", "chassidus_acharonim", "classic_chassidus", "חסידות פולין"),
    "Maor VaShemesh": ("מאור ושמש", "רבי קלונימוס קלמן אפשטיין מקראקא", "chassidus_acharonim", "classic_chassidus", "חסידות פולין"),
    "Tiferet Shlomo": ("תפארת שלמה", "רבי שלמה הכהן מראדומסק", "chassidus_acharonim", "classic_chassidus", "חסידות פולין"),
    "Torah Or": ("תורה אור", "רבי שניאור זלמן מלאדי (בעל התניא)", "chassidus_acharonim", "classic_chassidus", "חב\"ד"),
    "Likkutei Torah": ("לקוטי תורה", "רבי שניאור זלמן מלאדי (בעל התניא)", "chassidus_acharonim", "classic_chassidus", "חב\"ד"),
    "Likutei Moharan": ("לקוטי מוהר\"ן", "רבי נחמן מברסלב", "chassidus_acharonim", "classic_chassidus", "ברסלב"),
    "Chiddushei HaRim": ("חידושי הרי\"ם", "רבי יצחק מאיר אלתר מגור", "chassidus_acharonim", "kotzk_gur_peshischa", "קוצק – גור – פשיסחא"),
    "Avnei Nezer": ("אבני נזר", "רבי אברהם בורנשטיין מסוכטשוב", "chassidus_acharonim", "sochatchov_avnei_nezer", "בית אבא – סוכטשוב"),
    "Eglei Tal": ("אגלי טל", "רבי אברהם בורנשטיין מסוכטשוב", "chassidus_acharonim", "sochatchov_avnei_nezer", "בית אבא – סוכטשוב"),
    "Ner Mitzvah": ("נר מצוה", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Gur Aryeh": ("גור אריה", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Netzach Yisrael": ("נצח ישראל", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Gevurot Hashem": ("גבורות ה'", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Tiferet Yisrael": ("תפארת ישראל", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Netivot Olam": ("נתיבות עולם", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Derech Chaim": ("דרך חיים", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Chidushei Agadot": ("חידושי אגדות מהר\"ל", "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג"),
    "Or HaChaim": ("אור החיים", "רבי חיים בן עטר", "rishonim", "kabbalah_rishonim", "ראשונים ומפרשי התורה"),
    "Ramban": ("רמב\"ן", "רבי משה בן נחמן", "rishonim", "kabbalah_rishonim", "ראשונים ומפרשי התורה"),
    "Zohar": ("זוהר הקדוש", "רבי שמעון בר יוחאי", "zohar_kabbalah", "kabbalah_rishonim", "זוהר וקבלה"),
}

HEBREW_STOPWORDS = {
    "את", "של", "על", "כי", "אם", "או", "גם", "רק", "כל", "לא", "לו", "לה", "הם", "הן",
    "זה", "זו", "זאת", "אשר", "הוא", "היא", "אلا", "אלא", "אבל", "כמו", "כן", "יש", "אין",
    "היה", "הי", "היתה", "יהיה", "להיות", "אמר", "אמרו", "שנאמר", "דכתיב", "כתיב", "וגו",
    "וכו", "הנה", "נראה", "יש", "לומר", "לפרש", "ענין", "בחינת", "בחינה", "ידי", "על", "פי",
    "אל", "מן", "עם", "בין", "אחר", "לפני", "תחת", "אצל", "כדי", "לפי", "משום", "מפני",
}

RASHEI_TEVOS_DICT: dict[str, str] = {
    "אאמו\"ר": "אדוני אבי מורי ורבי",
    "אדומו\"ר": "אדוני מורי ורבי",
    "אדמו\"ר": "אדוני מורי ורבי",
    "כ\"ק": "כבוד קדושת",
    "זצללה\"ה": "זכר צדיק וקדוש לברכה לחיי העולם הבא",
    "זצלה\"ה": "זכר צדיק לברכה לחיי העולם הבא",
    "זצ\"ל": "זכר צדיק לברכה",
    "ז\"ל": "זכרונם לברכה",
    "חז\"ל": "חכמינו זכרונם לברכה",
    "הקב\"ה": "הקדוש ברוך הוא",
    "השי\"ת": "השם יתברך",
    "שי\"ת": "שם יתברך",
    "ית\"ש": "יתברך שמו",
    "ב\"ש": "בית שמאי",
    "ב\"ה": "בית הלל",
    "בש\"א": "בית שמאי אומרים",
    "בה\"א": "בית הלל אומרים",
    "חכ\"א": "חכמים אומרים",
    "וחכ\"א": "וחכמים אומרים",
    "א\"ר": "אמר רבי",
    "אר\"י": "אמר רבי יוחנן",
    "ר\"א": "רבי אליעזר",
    "ר\"י": "רבי יהושע / רבי יוחנן",
    "ר\"ע": "רבי עקיבא",
    "רשב\"י": "רבי שמעון בר יוחאי",
    "רש\"י": "רבי שלמה יצחקי",
    "תוס'": "תוספות",
    "בתוס'": "בתוספות",
    "מהרש\"א": "מורנו הרב שמואל אליעזר איידלס",
    "הב\"י": "הבית יוסף",
    "סמ\"ג": "ספר מצות גדול",
    "בסמ\"ג": "בספר מצות גדול",
    "ט\"ז": "טורי זהב",
    "בט\"ז": "בטורי זהב",
    "שו\"ע": "שולחן ערוך",
    "רמב\"ם": "רבי משה בן מימון",
    "רמב\"ן": "רבי משה בן נחמן",
    "מהר\"ל": "מורנו הרב ליווא מפראג",
    "בזוה\"ק": "בזוהר הקדוש",
    "זוה\"ק": "זוהר הקדוש",
    "ש\"ס": "ששה סדרים (תלמוד)",
    "בש\"ס": "בששה סדרים (בתלמוד)",
    "מ\"ד": "מאן דאמר",
    "מנ\"ל": "מנא לן",
    "קמ\"ל": "קא משמע לן",
    "ס\"ד": "סלקא דעתך",
    "אע\"ג": "אף על גב",
    "אע\"פ": "אף על פי",
    "אפ\"ה": "אפילו הכי",
    "משא\"כ": "מה שאין כן",
    "ע\"כ": "על כן / עד כאן",
    "וע\"כ": "ועל כן",
    "ע\"י": "על ידי",
    "וע\"י": "ועל ידי",
    "עפ\"י": "על פי",
    "עפ\"מ": "על פי מה",
    "כמ\"ש": "כמו שכתוב / כמו שאמרו",
    "כמו\"ש": "כמו שכתוב",
    "י\"ל": "יש לומר",
    "וי\"ל": "ויש לומר",
    "ד\"א": "דבר אחר",
    "ב\"מ": "ברית מילה / בבא מציעא",
    "לב\"מ": "לברית מילה",
    "נ\"י": "נרו יאיר",
    "ע\"ה": "עליו השלום",
    "יעק\"א": "יעקב אבינו",
    "אאע\"ה": "אברהם אבינו עליו השלום",
    "אדה\"ר": "אדם הראשון",
    "משרע\"ה": "משה רבינו עליו השלום",
    "דעה\"מ": "דוד המלך עליו השלום",
    "כה\"ג": "כהן גדול",
    "כ\"ג": "כהן גדול",
    "ביהמ\"ק": "בית המקדש",
    "בהמ\"ק": "בית המקדש",
    "ק\"ק": "קודש קדשים",
    "עוה\"ז": "בעולם הזה",
    "בעוה\"ז": "בעולם הזה",
    "לעוה\"ב": "לעולם הבא",
    "עוה\"ב": "עולם הבא",
    "נ\"ח": "נר חנוכה",
    "דנ\"ח": "דנר חנוכה",
    "לנ\"ח": "לנר חנוכה",
    "יו\"ט": "יום טוב",
    "ר\"ח": "ראש חודש",
    "דר\"ח": "דראש חודש",
    "לר\"ח": "לראש חודש",
    "ור\"ח": "וראש חודש",
    "ר\"ה": "ראש השנה / רב הונא",
    "יוה\"כ": "יום הכיפורים",
    "עש\"ק": "ערב שבת קודש",
    "ש\"ק": "שבת קודש",
    "מוצש\"ק": "מוצאי שבת קודש",
    "מוצשב\"ק": "מוצאי שבת קודש",
    "מוש\"ק": "מוצאי שבת קודש",
    "אח\"כ": "אחר כך",
    "ואח\"כ": "ואחר כך",
    "מ\"מ": "מכל מקום",
    "ומ\"מ": "ומכל מקום",
    "בכ\"מ": "בכל מקום",
    "ע\"ש": "על שם / עיין שם",
    "ע\"ד": "על דרך",
    "ז\"א": "זאת אומרת / זעיר אנפין",
    "ת\"ח": "תלמידי חכמים",
    "עכו\"ם": "עובדי כוכבים ומזלות",
    "פו\"מ": "פרס ומדי",
    "י\"ב": "שנים עשר",
    "כ\"ה": "עשרים וחמשה",
}

YEAR_MAP: dict[str, int] = {
    "תר\"ע": 5670,
    "תרע\"א": 5671,
    "תרע\"ב": 5672,
    "תרע\"ג": 5673,
    "תרע\"ד": 5674,
    "תרע\"ה": 5675,
    "תרע\"ו": 5676,
    "תרע\"ז": 5677,
    "תרע\"ח": 5678,
    "תרע\"ט": 5679,
    "תר\"פ": 5680,
    "תרפ\"א": 5681,
    "תרפ\"ב": 5682,
    "תרפ\"ג": 5683,
    "תרפ\"ד": 5684,
    "תרפ\"ה": 5685,
    "תרפ\"ו": 5686,
}


def classify_book(ref: str, s_cat: str = "", coll_title: str = "") -> tuple[str, str, str, str, str]:
    for prefix, meta in BOOK_META.items():
        if ref.startswith(prefix) or coll_title == prefix:
            return meta
    corp_id, _slug, bk_he, _ord = hrr.resolve_book_meta(ref, s_cat or coll_title)
    if corp_id == "tanach":
        return (bk_he, "תנ\"ך", "tanach", "kabbalah_rishonim", "תנ\"ך")
    if corp_id in ("midrash_aggadah", "midrash_halacha"):
        return (bk_he, "חז\"ל", corp_id, "kabbalah_rishonim", "מדרשי חז\"ל")
    if corp_id == "zohar_kabbalah":
        return (bk_he or "זוהר וקבלה", "חז\"ל / מקובלים", "zohar_kabbalah", "kabbalah_rishonim", "זוהר וקבלה")
    if corp_id == "bavli":
        return (bk_he, "תלמוד בבלי", "bavli", "kabbalah_rishonim", "תלמוד בבלי")
    if corp_id in ("yerushalmi", "mishnah_tosefta"):
        return (bk_he, "חז\"ל", corp_id, "kabbalah_rishonim", "משנה ותלמוד ירושלמי")
    if corp_id == "maharal":
        return (bk_he, "מהר\"ל מפראג", "maharal", "maharal", "תורת המהר\"ל מפראג")
    if corp_id == "chassidus_acharonim" or (s_cat or "").lower() == "chasidut":
        return (bk_he, "אדמו\"רי החסידות", "chassidus_acharonim", "classic_chassidus", "ספרי חסידות")
    return (bk_he, "ראשונים ופוסקים", "rishonim", "kabbalah_rishonim", "ראשונים ופוסקים")


def flatten_jagged(he_data: Any, base_ref: str) -> list[tuple[str, str]]:
    """Recursively flatten Sefaria jagged arrays into (segment_ref, he_text)."""
    results: list[tuple[str, str]] = []
    if isinstance(he_data, str):
        cleaned = clean_raw_keep_punct(he_data)
        if cleaned:
            results.append((base_ref, cleaned))
    elif isinstance(he_data, list):
        for idx, item in enumerate(he_data, 1):
            sep = ":" if re.search(r"\d+$", base_ref) else " "
            child_ref = f"{base_ref}{sep}{idx}"
            results.extend(flatten_jagged(item, child_ref))
    return results


def extract_rashei_tevos(raw: str) -> list[dict[str, Any]]:
    return rtr.extract_rashei_tevos(raw)


def era_for_year(num_year: int) -> tuple[str, str]:
    if num_year <= 5674:
        return ("pre_wwi_sochatchov", "לפני מלה\"ע א׳ – סוכטשוב (תר\"ע–תרע\"ד)")
    if num_year <= 5678:
        return ("wwi_refugee_lodz", "שנות המלחמה והגלות ללודז׳ (תרע\"ה–תרע\"ח)")
    return ("post_wwi_poland_otwock", "לאחר המלחמה – פולין ואוטבוצק (תרע\"ט–תרפ\"ו)")


def parse_occasion_and_year(header_seg: str, current_year_he: str, section_id: str) -> tuple[str, list[str], str]:
    yr_he = current_year_he
    for y_str in sorted(YEAR_MAP.keys(), key=len, reverse=True):
        if y_str in header_seg:
            yr_he = y_str
            break

    tags: list[str] = []
    h = header_seg
    if section_id == "vayeshev":
        tags.append("parshas_vayeshev")
    if section_id == "chanukah":
        tags.append("yemei_chanukah")

    if "שבת חנוכה" in h:
        tags.append("shabbos_chanukah")
    if "ר\"ח טבת" in h or "ראש חודש טבת" in h:
        tags.append("rosh_chodesh_tevet")
    if "זאת חנוכה" in h:
        tags.append("zot_chanukah")
    for n_i, heb_let in enumerate(["א'", "ב'", "ג'", "ד'", "ה'", "ו'", "ז'", "ח'"], 1):
        if f"ליל {heb_let}" in h or f"נר {heb_let}" in h:
            tags.append(f"ner_{n_i}_chanukah")
    if any(x in h for x in ["מוצש\"ק", "מוצשב\"ק", "מוש\"ק"]):
        tags.append("motzaei_shabbos")
    if "עש\"ק" in h or "ערב שבת" in h:
        tags.append("erev_shabbos")
    if "לב\"מ" in h or "מילה" in h:
        tags.append("brit_milah")
    if not any(t.startswith("ner_") or t in ("zot_chanukah", "rosh_chodesh_tevet", "motzaei_shabbos", "brit_milah") for t in tags):
        if section_id == "vayeshev" and "shabbos_chanukah" not in tags:
            tags.append("shabbos_kodesh")

    label = h.rstrip(".")
    return yr_he, list(dict.fromkeys(tags)), label


def find_best_anchor_in_segment(seg_raw: str, target_he: str, sref: str = "") -> tuple[int, int, str, float]:
    """
    Find the best matching span in `seg_raw` for `target_he` inside cue-compatible zones,
    expanding across the full matching clause instead of stopping at short windows.
    Returns (char_start, char_end, exact_text, jaccard_score).
    """
    tokens = czm.tokenize_raw(seg_raw)
    if not tokens:
        return (0, len(seg_raw), seg_raw, 0.0)
    if sref:
        zones = czm.partition_citation_zones(seg_raw, tokens)
        res = czm.find_zone_constrained_anchor(seg_raw, target_he, sref, zones, tokens)
        if res:
            return res

    target_words = set(w for w in norm_consonants(target_he).split() if len(w) >= 2)
    best_score = 0.0
    best_span = (tokens[0]["cs"], min(len(seg_raw), tokens[min(len(tokens) - 1, 7)]["ce"]))

    if target_words:
        for win in range(3, min(28, len(tokens) + 1)):
            for i in range(len(tokens) - win + 1):
                w_set = set(w for t in tokens[i : i + win] if len(t["cons"]) >= 2 for w in t["cons"].split())
                if not w_set:
                    continue
                inter = len(w_set & target_words)
                if inter < 2:
                    continue
                score = inter / len(w_set)
                if score > best_score:
                    best_score = score
                    best_span = (tokens[i]["cs"], tokens[i + win - 1]["ce"])

    cs, ce = best_span
    while ce > cs and seg_raw[ce - 1] in ",.;:":
        ce -= 1
    return (cs, ce, seg_raw[cs:ce], round(min(1.0, best_score), 3))


def main() -> int:
    PACKETS_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;

        CREATE TABLE segments (
            sefaria_ref TEXT PRIMARY KEY,
            sefaria_url TEXT NOT NULL,
            book_he TEXT NOT NULL,
            author_he TEXT NOT NULL,
            category TEXT NOT NULL,
            intellectual_stream TEXT NOT NULL,
            stream_label_he TEXT NOT NULL,
            he_text TEXT NOT NULL,
            he_consonants TEXT NOT NULL,
            word_count INTEGER NOT NULL,
            he_ref TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE seg_he_refs (
            sefaria_ref TEXT PRIMARY KEY,
            he_ref TEXT NOT NULL
        );

        CREATE VIRTUAL TABLE segments_fts USING fts5(
            sefaria_ref UNINDEXED,
            he_consonants,
            shingles_4gram
        );

        CREATE TABLE cocitations (
            anchor_ref TEXT NOT NULL,
            target_ref TEXT NOT NULL,
            category TEXT NOT NULL,
            PRIMARY KEY (anchor_ref, target_ref)
        );
        CREATE INDEX idx_cocite_anchor ON cocitations(anchor_ref);
        """
    )

    seen_refs: set[str] = set()

    def insert_segment(ref: str, he_str: str, s_cat: str = "", coll_title: str = "", he_ref_hint: str = "") -> None:
        if not ref or ref in seen_refs or ref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(ref):
            return
        cleaned = clean_raw_keep_punct(he_str)
        if len(cleaned) < 8:
            return
        cons = norm_consonants(cleaned)
        if not cons:
            return
        seen_refs.add(ref)
        book_he, author_he, cat, stream, stream_lbl = classify_book(ref, s_cat, coll_title)
        url = ref_to_sefaria_url(ref)
        shingles = make_4grams(cons)
        wc = len(cons.split())
        he_ref = hrr.resolve_hebrew_ref(ref, he_ref_hint, allow_book_fallback=True)
        cur.execute(
            "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ref, url, book_he, author_he, cat, stream, stream_lbl, cleaned, cons, wc, he_ref),
        )
        cur.execute("INSERT OR IGNORE INTO seg_he_refs VALUES (?,?)", (ref, he_ref))
        cur.execute(
            "INSERT INTO segments_fts VALUES (?,?,?)",
            (ref, cons, shingles),
        )

    print("1. Ingesting cached Sefaria corpus files into SQLite + FTS5...")
    for cfile in sorted(CORPUS_DIR.glob("*.json")):
        data = json.loads(cfile.read_text(encoding="utf-8"))
        base_ref = data.get("ref") or data.get("sectionRef") or ""
        s_cat = data.get("type") or (data.get("categories") or [""])[0]
        he_arr = data.get("he", [])
        for seg_ref, seg_he in flatten_jagged(he_arr, base_ref):
            insert_segment(seg_ref, seg_he, s_cat, data.get("indexTitle", ""), data.get("heRef") or "")

    print("2. Ingesting co-citation graph and linked passages...")
    for cofile in sorted(COCITE_DIR.glob("*.json")):
        items = json.loads(cofile.read_text(encoding="utf-8"))
        for it in items:
            t_ref = it.get("sourceRef") or it.get("ref") or ""
            he_val = it.get("he")
            if isinstance(he_val, list):
                he_val = " ".join(str(x) for x in he_val if x)
            if not isinstance(he_val, str) or not t_ref or t_ref.startswith("Shem MiShmuel"):
                continue
            coll = ""
            ct = it.get("collectiveTitle")
            if isinstance(ct, dict):
                coll = ct.get("en") or ""
            elif isinstance(ct, str):
                coll = ct
            insert_segment(t_ref, he_val, it.get("category") or "", coll, it.get("sourceHeRef") or it.get("heRef") or "")

    # Also ingest all pre-linked sources from Vayeshev & Chanukah links files
    section_links_by_seg: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for slug in ("vayeshev", "chanukah"):
        lpath = RAW_DIR / f"shem_mishmuel_{slug}_links.json"
        lks = json.loads(lpath.read_text(encoding="utf-8"))
        for lk in lks:
            anchor_seg = lk.get("anchorRef") or ""
            ext_ref = lk.get("sourceRef") or lk.get("ref") or ""
            he_val = lk.get("he")
            if isinstance(he_val, list):
                he_val = " ".join(str(x) for x in he_val if x)
            if not ext_ref or ext_ref.startswith("Shem MiShmuel") or not isinstance(he_val, str) or hrr.is_non_classical_ref(ext_ref):
                continue
            he_hint = lk.get("sourceHeRef") or lk.get("heRef") or ""
            insert_segment(ext_ref, he_val, lk.get("category") or "", "", he_hint)
            section_links_by_seg[anchor_seg].append(
                {
                    "sefaria_ref": ext_ref,
                    "category_raw": lk.get("category") or "",
                    "he_ref_hint": he_hint,
                    "he": clean_raw_keep_punct(he_val),
                }
            )
            # Link co-citations found for this ext_ref
            co_fname = COCITE_DIR / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', ext_ref).strip('_')[:120]}.json"
            if co_fname.exists():
                for co_it in json.loads(co_fname.read_text(encoding="utf-8")):
                    c_target = co_it.get("sourceRef") or co_it.get("ref") or ""
                    if c_target and c_target in seen_refs:
                        cur.execute(
                            "INSERT OR IGNORE INTO cocitations VALUES (?,?,?)",
                            (ext_ref, c_target, co_it.get("category") or ""),
                        )

    conn.commit()
    conn.close()
    # Also ingest full 39-book Tanach & on-demand cited_refs caches into SQLite
    ftr.index_cached_tanach()
    ftr.index_cached_cited_refs()
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    total_db_segs = cur.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
    total_cocites = cur.execute("SELECT COUNT(*) FROM cocitations").fetchone()[0]
    print(f"   Indexed {total_db_segs:,} Sefaria segments and {total_cocites:,} co-citation edges in local SQLite!")

    print("3. Building in-memory Sublinear TF-IDF Concept Vector Index over Chassidus & Maharal...")
    parallel_rows = cur.execute(
        """
        SELECT sefaria_ref, sefaria_url, book_he, author_he, category,
               intellectual_stream, stream_label_he, he_text, he_consonants
        FROM segments
        WHERE category IN ('chassidus_acharonim', 'maharal')
          AND word_count >= 18
        """
    ).fetchall()

    df_counts: Counter[str] = Counter()
    doc_tf: list[dict[str, float]] = []
    for row in parallel_rows:
        words = [w for w in row[8].split() if len(w) >= 3 and w not in HEBREW_STOPWORDS]
        cnt = Counter(words)
        tf_map = {w: 1.0 + math.log(c) for w, c in cnt.items()}
        doc_tf.append(tf_map)
        for w in tf_map:
            df_counts[w] += 1

    n_docs = max(1, len(parallel_rows))
    idf_map = {w: math.log((n_docs + 1) / (df + 1)) + 1.0 for w, df in df_counts.items() if df >= 2}

    doc_vecs: list[tuple[dict[str, float], float]] = []
    for tf_map in doc_tf:
        vec = {w: tf * idf_map[w] for w, tf in tf_map.items() if w in idf_map}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        doc_vecs.append((vec, norm))
    print(f"   Built TF-IDF concept vectors for {len(parallel_rows):,} Chassidus & Maharal passages.")

    print("4. Parsing all 96 Maamarim (Vayeshev + Chanukah) & assembling pre-grounded packets...")
    all_packets: list[dict[str, Any]] = []

    for section_id, sefaria_prefix, volume_id in [
        ("vayeshev", "Shem MiShmuel, Vayeshev", "bereishis"),
        ("chanukah", "Shem MiShmuel, Chanukah", "moadim"),
    ]:
        txt_doc = json.loads((RAW_DIR / f"shem_mishmuel_{section_id}_text.json").read_text(encoding="utf-8"))
        nik_doc = json.loads((NAKDAN_DIR / f"shem_mishmuel_{section_id}_nikud.json").read_text(encoding="utf-8"))
        he_chapters = txt_doc["he"]

        current_year_he = "תרע\"א"
        seq_counter_by_year: Counter[str] = Counter()

        for ch_idx, raw_segs in enumerate(he_chapters, 1):
            nik_segs = nik_doc[ch_idx - 1] if ch_idx - 1 < len(nik_doc) else raw_segs
            clean_segs_raw = [clean_raw_keep_punct(s) for s in raw_segs]
            header_line = clean_segs_raw[0] if clean_segs_raw else ""

            current_year_he, occ_tags, occ_label_he = parse_occasion_and_year(
                header_line, current_year_he, section_id
            )
            num_year = YEAR_MAP.get(current_year_he, 5671)
            seq_counter_by_year[current_year_he] += 1
            seq_in_year = seq_counter_by_year[current_year_he]
            era_code, era_label_he = era_for_year(num_year)

            maamar_id = f"{section_id}-{num_year}-{seq_in_year:02d}"

            segments_payload: list[dict[str, Any]] = []
            maamar_cited_anchors: list[str] = []
            candidate_citations: list[dict[str, Any]] = []
            seen_cit_pairs: set[tuple[int, str]] = set()

            for s_idx, s_raw in enumerate(clean_segs_raw, 1):
                s_nik_candidate = nik_segs[s_idx - 1] if s_idx - 1 < len(nik_segs) else s_raw
                # Strict consonant invariance enforcement
                if strip_nikud(s_nik_candidate) != strip_nikud(s_raw):
                    s_nik = s_raw
                else:
                    s_nik = s_nik_candidate

                seg_ref = f"{sefaria_prefix} {ch_idx}:{s_idx}"
                rts = extract_rashei_tevos(s_raw)
                segments_payload.append(
                    {
                        "seg_index": s_idx,
                        "sefaria_segment_ref": seg_ref,
                        "source_raw": s_raw,
                        "source_nikud": s_nik,
                        "rashei_tevos": rts,
                    }
                )

                # Gather Sefaria pre-linked citations on this exact segment
                for lk in section_links_by_seg.get(seg_ref, []):
                    ext_ref = lk["sefaria_ref"]
                    if (s_idx, ext_ref) in seen_cit_pairs:
                        continue
                    seen_cit_pairs.add((s_idx, ext_ref))
                    maamar_cited_anchors.append(ext_ref)
                    cs, ce, exact_slice, overlap = find_best_anchor_in_segment(s_raw, lk["he"], ext_ref)
                    _, _, cat, _, _ = classify_book(ext_ref, lk["category_raw"])
                    candidate_citations.append(
                        {
                            "seg_index": s_idx,
                            "sefaria_ref": ext_ref,
                            "sefaria_url": ref_to_sefaria_url(ext_ref),
                            "display_ref_he": hrr.resolve_hebrew_ref(ext_ref, lk.get("he_ref_hint") or ""),
                            "category": hrr.citation_category_for_ref(ext_ref, lk["category_raw"]),
                            "source_anchor": {
                                "char_start": cs,
                                "char_end": ce,
                                "exact_text": exact_slice,
                            },
                            "canonical_excerpt_he": lk["he"][:260],
                            "ngram_overlap": overlap,
                        }
                    )

            # Hybrid RRF Retrieval for Chassidic & Maharal Parallels
            full_cons = norm_consonants(" ".join(clean_segs_raw))
            q_words = [w for w in full_cons.split() if len(w) >= 3 and w not in HEBREW_STOPWORDS]
            q_cnt = Counter(q_words)
            q_vec = {w: (1.0 + math.log(c)) * idf_map[w] for w, c in q_cnt.items() if w in idf_map}
            q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

            # 1) Cosine vector ranking
            cos_scores: list[tuple[float, int]] = []
            for idx_p, (d_vec, d_norm) in enumerate(doc_vecs):
                dot = sum(qv * d_vec.get(w, 0.0) for w, qv in q_vec.items())
                if dot > 0:
                    cos_scores.append((dot / (q_norm * d_norm), idx_p))
            cos_scores.sort(reverse=True)

            # 2) Co-citation SQL graph boost
            cocite_boost_refs: set[str] = set()
            if maamar_cited_anchors:
                placeholders = ",".join("?" for _ in maamar_cited_anchors)
                for (t_ref,) in cur.execute(
                    f"SELECT DISTINCT target_ref FROM cocitations WHERE anchor_ref IN ({placeholders})",
                    maamar_cited_anchors,
                ).fetchall():
                    cocite_boost_refs.add(t_ref)

            rrf_scores: dict[int, float] = defaultdict(float)
            for rank, (c_val, idx_p) in enumerate(cos_scores[:60], 1):
                rrf_scores[idx_p] += 1.0 / (25 + rank) + 0.15 * c_val
            for idx_p, row in enumerate(parallel_rows):
                if row[0] in cocite_boost_refs:
                    rrf_scores[idx_p] += 0.06  # Strong co-citation boost!

            ranked_p = sorted(rrf_scores.items(), key=lambda kv: kv[1], reverse=True)
            # Diversify across seforim (at most 1 per sefer in top-5 candidates)
            top_parallels: list[dict[str, Any]] = []
            used_books: set[str] = set()
            for idx_p, sc in ranked_p:
                row = parallel_rows[idx_p]
                book_he = row[2]
                if book_he in used_books:
                    continue
                used_books.add(book_he)
                # Find best segment in maamar (skip seg 1 if short year header)
                best_seg_idx = 2 if len(segments_payload) >= 2 and len(segments_payload[0]["source_raw"]) < 35 else 1
                top_parallels.append(
                    {
                        "candidate_rank": len(top_parallels) + 1,
                        "rrf_score": round(sc, 4),
                        "co_cited": row[0] in cocite_boost_refs,
                        "default_seg_index": best_seg_idx,
                        "sefaria_ref": row[0],
                        "sefaria_url": row[1],
                        "sefer_he": row[2],
                        "author_he": row[3],
                        "intellectual_stream": row[5],
                        "stream_label_he": row[6],
                        "target_excerpt_he": row[7][:300],
                    }
                )
                if len(top_parallels) >= 4:
                    break

            dibur = clean_segs_raw[1][:65] if len(clean_segs_raw) > 1 else clean_segs_raw[0][:65]
            packet = {
                "maamar_id": maamar_id,
                "chapter_num": ch_idx,
                "volume_id": volume_id,
                "section_id": section_id,
                "sefaria_ref": f"{sefaria_prefix} {ch_idx}",
                "sefaria_url": ref_to_sefaria_url(f"{sefaria_prefix} {ch_idx}"),
                "source_version_title": txt_doc.get("heVersionTitle") or "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
                "sequence_in_year": seq_in_year,
                "year": {
                    "hebrew": current_year_he,
                    "numeric": num_year,
                    "historical_era": era_code,
                    "era_label_he": era_label_he,
                },
                "occasion": {
                    "tags": occ_tags,
                    "label_he": occ_label_he,
                },
                "dibur_hamatchil_he": dibur,
                "word_count": sum(len(s.split()) for s in clean_segs_raw),
                "segments": segments_payload,
                "candidate_citations": candidate_citations,
                "candidate_parallels": top_parallels,
            }
            all_packets.append(packet)

    # Save master packets file + 8 balanced batch slices for parallel subagents
    (PACKETS_DIR / "all_96_packets.json").write_text(
        json.dumps(all_packets, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    num_batches = 8
    # Sort or group sequentially in slices of 12 maamarim each
    batch_size = (len(all_packets) + num_batches - 1) // num_batches
    for b_idx in range(num_batches):
        chunk = all_packets[b_idx * batch_size : (b_idx + 1) * batch_size]
        b_path = PACKETS_DIR / f"batch_{b_idx + 1:02d}.json"
        b_path.write_text(json.dumps(chunk, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"   Wrote {b_path.name}: {len(chunk)} maamarim "
            f"({chunk[0]['maamar_id']} .. {chunk[-1]['maamar_id']}), "
            f"words={sum(p['word_count'] for p in chunk):,}"
        )

    conn.close()
    print(f"\nSUCCESS! Built local_db/sefaria.sqlite and {len(all_packets)} pre-grounded maamar packets.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
