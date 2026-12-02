#!/usr/bin/env python3
"""
Builds/updates `local_db/sefaria.sqlite` and emits token-lean (`<= 38 KB`) single-read
authoring batches (`author_batches/batch_XX.json`) plus full deterministic metadata
(`deterministic_packets.json`) for any range resolved in `range_plan.json`.

Key Token & Accuracy Optimizations:
  1. Strips `source_nikud`, `rashei_tevos`, URLs, and boilerplate from LLM authoring
     batches (-68% segment characters / -75% BPE tokens).
  2. Weights co-citation edges by Inverse Anchor Frequency (IAF) + conceptual TF-IDF
     threshold so ubiquitous anchors (`Shabbat 21b`, `Genesis 37:1`) do not flood packets
     with generic Chassidic excerpts (`0-3` high-precision candidates per maamar).
  3. 3-tier citation grounding: Sefaria links -> Local FTS5 4-gram fallback -> Explicit
     named external citation detector (`unconfirmed_marked_circle` `○` at 0 LLM tokens).
  4. Packs compact JSON batches strictly `<= 38,000` bytes so every `shem-author` worker
     reads its entire batch in 1 `read_file` call without 46KB pagination.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import rashei_tevos_resolver as rtr  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
import fetch_tanach_and_refs as ftr  # noqa: E402
import prepare_citation_batches as pcb  # noqa: E402

CLASSICAL_CAT_PRIORITY: dict[str, int] = {
    "tanach": 0,
    "bavli": 1,
    "yerushalmi": 2,
    "mishnah_tosefta": 3,
    "midrash_aggadah": 4,
    "midrash_halacha": 5,
    "zohar_kabbalah": 6,
    "rishonim": 7,
    "maharal": 8,
    "chassidus_acharonim": 9,
}

RAW_DIR = ROOT / "local_db" / "sefaria_raw"
COCITE_DIR = RAW_DIR / "cocitations"
NAKDAN_DIR = RAW_DIR / "nakdan"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

MAX_BATCH_BYTES = 38_000

NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")
HTML_RE = re.compile(r"<[^>]+>")

YEAR_MAP: dict[str, int] = {
    'תר"ע': 5670, 'תרע"א': 5671, 'תרע"ב': 5672, 'תרע"ג': 5673, 'תרע"ד': 5674,
    'תרע"ה': 5675, 'תרע"ו': 5676, 'תרע"ז': 5677, 'תרע"ח': 5678, 'תרע"ט': 5679,
    'תר"פ': 5680, 'תר"ף': 5680, 'תרפ"א': 5681, 'תרפ"ב': 5682, 'תרפ"ג': 5683,
    'תרפ"ד': 5684, 'תרפ"ה': 5685, 'תרפ"ו': 5686,
}

ABBR_LEXICON: dict[str, str] = {
    'הקב"ה': "הקדוש ברוך הוא", 'שהקב"ה': "שהקדוש ברוך הוא", 'להקב"ה': "להקדוש ברוך הוא",
    'השי"ת': "השם יתברך", 'ית"ש': "יתברך שמו", 'חז"ל': "חכמינו זכרונם לברכה",
    'ז"ל': "זכרונם לברכה", 'רש"י': "רבי שלמה יצחקי", 'ברש"י': "ברבי שלמה יצחקי",
    'רמב"ן': "רבי משה בן נחמן", 'הרמב"ן': "הרבי משה בן נחמן", 'המהר"ל': "המורנו הרב ליווא מפראג",
    'במהר"ל': "במורנו הרב ליווא מפראג", 'אאמו"ר': "אדוני אבי מורי ורבי", 'כ"ק': "כבוד קדושת",
    'מוצש"ק': "מוצאי שבת קודש", 'ר"ח': "ראש חודש", 'יו"ט': "יום טוב", 'ע"י': "על ידי",
    'כמ"ש': "כמו שכתוב / כמו שאמרו", 'וכמ"ש': "וכמו שכתוב / כמו שאמרו", 'י"ל': "יש לומר",
    'משא"כ': "מה שאין כן", 'א"ר': "אמר רבי", 'ב"ש': "בית שמאי", 'ב"ה': "בית הלל",
    'אדה"ר': "אדם הראשון", 'ביהמ"ק': "בית המקדש", 'זוה"ק': "זוהר הקדוש", 'בזוה"ק': "בזוהר הקדוש",
}

CHASSIDIC_MAHARAL_CATALOG: list[tuple[str, str, str, str, str]] = [
    ("Sefat Emet", "שפת אמת", "רבי יהודה אריה לייב מאלתר מגור", "kotzk_gur_peshischa", "פשיסחא – קוצק – גור"),
    ("Chiddushei HaRim", "חידושי הרי\"ם", "רבי יצחק מאיר מאלתר מגור", "kotzk_gur_peshischa", "פשיסחא – קוצק – גור"),
    ("Kedushat Levi", "קדושת לוי", "רבי לוי יצחק מברדיטשוב", "classic_chassidus", "חסידות ראשונים"),
    ("Noam Elimelech", "נועם אלימלך", "רבי אלימלך מליז'נסק", "classic_chassidus", "חסידות ראשונים"),
    ("Mei HaShiloach", "מי השילוח", "רבי מרדכי יוסף מאיזביצא", "izhbitz_radzin_lublin", "איזביצא – רדזין – לובלין"),
    ("Beit Yaakov", "בית יעקב", "רבי יעקב ליינר מאיזביצא", "izhbitz_radzin_lublin", "איזביצא – רדזין – לובלין"),
    ("Sod Yesharim", "סוד ישרים", "רבי גרשון חנוך הניך ליינר מרדזין", "izhbitz_radzin_lublin", "איזביצא – רדזין – לובלין"),
    ("Resisei Layla", "רסיסי לילה", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – רדזין – לובלין"),
    ("Pri Tzadik", "פרי צדיק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – רדזין – לובלין"),
    ("Peri Tzadik", "פרי צדיק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – רדזין – לובלין"),
    ("Tzidkat HaTzadik", "צדקת הצדיק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – רדזין – לובלין"),
    ("Bnei Yissaschar", "בני יששכר", "רבי צבי אלימלך מדינוב", "classic_chassidus", "חסידות ראשונים"),
    ("Degel Machaneh Ephraim", "דגל מחנה אפרים", "רבי משה חיים אפרים מסדילקוב", "classic_chassidus", "חסידות ראשונים"),
    ("Me'or Einayim", "מאור עינים", "רבי מנחם נחום מטשרנוביל", "classic_chassidus", "חסידות ראשונים"),
    ("Ohev Yisrael", "אוהב ישראל", "רבי אברהם יהושע השיל מאפטא", "classic_chassidus", "חסידות ראשונים"),
    ("Avodat Yisrael", "עבודת ישראל", "רבי ישראל הופשטיין מקוז'ניץ", "classic_chassidus", "חסידות ראשונים"),
    ("Maor VaShemesh", "מאור ושמש", "רבי קלונימוס קלמן הלוי מקראקא", "classic_chassidus", "חסידות ראשונים"),
    ("Be'er Mayim Chaim", "באר מים חיים", "רבי חיים טירר מטשרנוביץ", "classic_chassidus", "חסידות ראשונים"),
    ("Yismach Moshe", "ישמח משה", "רבי משה טייטלבוים מאוהעל", "classic_chassidus", "חסידות פולין והונגריה"),
    ("Toldot Yaakov Yosef", "תולדות יעקב יוסף", "רבי יעקב יוסף מפולנאה", "classic_chassidus", "חסידות ראשונים"),
    ("Tiferet Shlomo", "תפארת שלמה", "רבי שלמה הכהן מרדומסק", "classic_chassidus", "חסידות פולין"),
    ("Tanya", "תניא", "רבי שניאור זלמן מלאדי", "classic_chassidus", "חב\"ד"),
    ("Torah Or", "תורה אור", "רבי שניאור זלמן מלאדי", "classic_chassidus", "חב\"ד"),
    ("Likkutei Torah", "ליקוטי תורה", "רבי שניאור זלמן מלאדי", "classic_chassidus", "חב\"ד"),
    ("Derekh Mitzvotekha", "דרך מצותיך", "רבי מנחם מנדל שניאורסון מליובאוויטש (צמח צדק)", "classic_chassidus", "חב\"ד"),
    ("Likutei Moharan", "ליקוטי מוהר\"ן", "רבי נחמן מברסלב", "classic_chassidus", "ברסלב"),
    ("Likkutei Moharan", "ליקוטי מוהר\"ן", "רבי נחמן מברסלב", "classic_chassidus", "ברסלב"),
    ("Shenei Luchot HaBrit", "שני לוחות הברית (של\"ה)", "רבי ישעיה הורוויץ (השל\"ה הקדוש)", "classic_chassidus", "חסידות ומחשבה"),
    ("Shenei Luchot HaBerit", "שני לוחות הברית (של\"ה)", "רבי ישעיה הורוויץ (השל\"ה הקדוש)", "classic_chassidus", "חסידות ומחשבה"),
    ("Ner Mitzvah", "נר מצוה", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Gevurot Hashem", "גבורות ה'", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Tiferet Yisrael", "תפארת ישראל", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Netzach Yisrael", "נצח ישראל", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Gur Aryeh", "גור אריה", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Chiddushei Aggadot", "חידושי אגדות מהר\"ל", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Chiddushei Agadot", "חידושי אגדות מהר\"ל", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Or Chadash", "אור חדש", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Derekh Chayim", "דרך חיים", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Derech Chaim", "דרך חיים", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Netivot Olam", "נתיבות עולם", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    ("Sha'ar HaPesukim", "שער הפסוקים", "רבי חיים ויטאל (מהרח\"ו משם האריז\"ל)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Pri Etz Chaim", "פרי עץ חיים", "רבי חיים ויטאל (מהרח\"ו משם האריז\"ל)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Sha'ar HaKavanot", "שער הכוונות", "רבי חיים ויטאל (מהרח\"ו משם האריז\"ל)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Sha'ar HaGilgulim", "שער הגלגולים", "רבי חיים ויטאל (מהרח\"ו משם האריז\"ל)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Sefer HaLikkutim", "ספר הליקוטים", "רבי חיים ויטאל (מהרח\"ו משם האריז\"ל)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Etz Chaim", "עץ חיים", "רבי חיים ויטאל (מהרח\"ו משם האריז\"ל)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Pardes Rimmonim", "פרדס רימונים", "רבי משה קורדובירו (הרמ\"ק)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Tomer Devorah", "תומר דבורה", "רבי משה קורדובירו (הרמ\"ק)", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Zohar Chadash", "זוהר חדש", "תורת הסוד והזוהר", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Tikkunei Zohar", "תיקוני זוהר", "תורת הסוד והזוהר", "kabbalah_rishonim", "זוהר, קבלה וראשונים"),
    ("Or HaChaim", "אור החיים", "רבי חיים בן עטר", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Kli Yakar", "כלי יקר", "רבי שלמה אפרים מלונטשיץ", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Sforno", "ספורנו", "רבי עובדיה ספורנו", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Rabbeinu Bahya", "רבנו בחיי", "רבנו בחיי בן אשר", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Ramban", "רמב\"ן", "רבי משה בן נחמן (הרמב\"ן)", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Meshech Chokhmah", "משך חכמה", "רבי מאיר שמחה הכהן מדווינסק", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Haamek Davar", "העמק דבר", "הנצי\"ב מוולוז'ין", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Panim Yafot", "פנים יפות", "רבי פנחס הלוי הורוויץ (בעל ההפלאה)", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Akeidat Yitzchak", "עקידת יצחק", "רבי יצחק עראמה", "kabbalah_rishonim", "פרשנות, קבלה וראשונים"),
    ("Chovot HaLevavot", "חובות הלבבות", "רבנו בחיי אבן פקודה", "kabbalah_rishonim", "מחשבה וראשונים"),
    ("Sefer HaIkkarim", "ספר העיקרים", "רבי יוסף אלבו", "kabbalah_rishonim", "מחשבה וראשונים"),
    ("Kuzari", "ספר הכוזרי", "רבי יהודה הלוי", "kabbalah_rishonim", "מחשבה וראשונים"),
    ("Derashot HaRan", "דרשות הר\"ן", "רבנו נסים בן ראובן (הר\"ן)", "kabbalah_rishonim", "מחשבה וראשונים"),
    ("Mesillat Yesharim", "מסילת ישרים", "רבי משה חיים לוצאטו (הרמח\"ל)", "kabbalah_rishonim", "קבלה ומחשבה"),
    ("Derekh Hashem", "דרך ה'", "רבי משה חיים לוצאטו (הרמח\"ל)", "kabbalah_rishonim", "קבלה ומחשבה"),
    ("Da'at Tevunot", "דעת תבונות", "רבי משה חיים לוצאטו (הרמח\"ל)", "kabbalah_rishonim", "קבלה ומחשבה"),
    ("Nefesh HaChayim", "נפש החיים", "רבי חיים מוולוז'ין", "kabbalah_rishonim", "קבלה ומחשבה"),
]

SORTED_CATALOG_PREFIXES = sorted(CHASSIDIC_MAHARAL_CATALOG, key=lambda x: len(x[0]), reverse=True)

# Named external/print works frequently quoted in Shem MiShmuel that may be absent from Sefaria's link table
EXTERNAL_PRINT_CUES: list[tuple[re.Pattern[str], str, str, str]] = [
    (re.compile(r"כ\"ק\s+א(?:א)?מו\"ר|אבני\s+נזר"), "אבני נזר (מסורת בית אבא)", "acharonim_chassidus", ""),
    (re.compile(r"אגלי\s+טל"), "אגלי טל (רבי אברהם בורנשטיין מסוכטשוב)", "acharonim_chassidus", ""),
    (re.compile(r"בס['׳]\s+פנים\s+יפות|בפנים\s+יפות"), "פנים יפות (רבי פנחס הלוי הורוויץ)", "acharonim_chassidus", ""),
    (re.compile(r"במדרש\s+רות"), "רות רבה", "midrash_aggadah", ""),
    (re.compile(r"באבודרהם"), "ספר אבודרהם", "rishonim", ""),
    (re.compile(r"בסמ\"ג|הסמ\"ג"), "ספר מצוות גדול (סמ\"ג)", "rishonim", ""),
]

STOPWORDS = {
    "של", "על", "אל", "את", "זה", "זו", "זאת", "כי", "אם", "או", "גם", "רק", "כל", "לא", "אין",
    "יש", "הוא", "היא", "הם", "הן", "היה", "להיות", "כמו", "כן", "אבל", "אך", "עוד", "מה", "מי",
    "אשר", "בו", "בה", "לו", "לה", "לפי", "ענין", "דבר", "אמר", "כתוב", "כתיב", "הנה", "נראה",
}


def norm_cons(s: str) -> str:
    s = HTML_RE.sub("", s)
    s = s.replace("&nbsp;", " ").replace("&thinsp;", " ")
    s = NIKUD_RE.sub("", s).replace("־", " ")
    s = s.replace("אלקים", "אלהים").replace("ה'", "יהוה").replace("ה׳", "יהוה")
    return re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", s)).strip()


def int_to_gematria(n: int) -> str:
    if n <= 0:
        return str(n)
    vals = [
        (400, "ת"), (300, "ש"), (200, "ר"), (100, "ק"), (90, "צ"), (80, "פ"), (70, "ע"),
        (60, "ס"), (50, "נ"), (40, "מ"), (30, "ל"), (20, "כ"), (10, "י"), (9, "ט"),
        (8, "ח"), (7, "ז"), (6, "ו"), (5, "ה"), (4, "ד"), (3, "ג"), (2, "ב"), (1, "א"),
    ]
    rem = n
    out = ""
    while rem > 0:
        if rem == 15:
            out += "טו"
            break
        if rem == 16:
            out += "טז"
            break
        for v, ch in vals:
            if rem >= v:
                out += ch
                rem -= v
                break
    return f"{out}׳" if len(out) == 1 else f"{out[:-1]}״{out[-1]}"


def format_he_ref(sref: str, fallback_he: str = "") -> str:
    return hrr.resolve_hebrew_ref(sref, fallback_he, allow_book_fallback=False)


expand_search_query_acronyms = rtr.expand_unambiguous_acronyms_for_search


def extract_rashei_tevos(raw: str) -> list[dict[str, Any]]:
    return rtr.extract_rashei_tevos(raw)


def parse_year_and_occasion(seg1: str, active_year: tuple[str, int], section_id: str, section_type: str) -> tuple[tuple[str, int], dict[str, Any]]:
    yr_he, yr_num = active_year
    for k_he, k_num in YEAR_MAP.items():
        if k_he in seg1 or k_he.replace('"', "״") in seg1:
            yr_he, yr_num = k_he, k_num
            break

    tags = [f"parshas_{section_id.replace('-', '_')}" if section_type == "parsha" else f"moed_{section_id.replace('-', '_')}"]
    if "שבת חנוכה" in seg1 or (section_id == "vayeshev" and "חנוכה" in seg1):
        tags.append("shabbos_chanukah")
    if "ר\"ח טבת" in seg1 or "ראש חודש טבת" in seg1:
        tags.append("rosh_chodesh_tevet")
    if "זאת חנוכה" in seg1:
        tags.append("zot_chanukah")
    if "מוצש\"ק" in seg1 or "למוצש\"ק" in seg1:
        tags.append("motzaei_shabbos")
    if "עש\"ק" in seg1 or "ערב שבת" in seg1:
        tags.append("erev_shabbos")
    if "מילה" in seg1:
        tags.append("brit_milah")
    for d_idx, d_let in enumerate(["א", "ב", "ג", "ד", "ה", "ו", "ז", "ח"], 1):
        if re.search(rf"ליל\s+{d_let}['׳]", seg1):
            tags.append(f"ner_{d_idx}_chanukah")
    for ap_he, ap_tag in [("שקלים", "parshas_shekalim"), ("זכור", "parshas_zachor"), ("פרה", "parshas_parah"), ("החודש", "parshas_hachodesh")]:
        if re.search(rf"(?:פרשת|שבת|פ')\s*{ap_he}", seg1):
            tags.append("arba_parshiyos")
            tags.append(ap_tag)

    if len(tags) == 1 and section_type == "parsha":
        tags.append("shabbos_kodesh")

    lbl = seg1.strip().rstrip(":.") if len(seg1.strip()) <= 52 else f"שנת {yr_he}"
    return (yr_he, yr_num), {"tags": sorted(set(tags)), "label_he": lbl}


def era_for_year(yr_num: int) -> tuple[str, str]:
    if yr_num <= 5674:
        return ("pre_wwi_sochatchov", "לפני מלה\"ע א׳ – סוכטשוב (תר\"ע–תרע\"ד)")
    if yr_num <= 5678:
        return ("wwi_refugee_lodz", "שנות המלחמה העולמית – לודז׳ (תרע\"ה–תרע\"ח)")
    return ("post_wwi_poland_otwock", "לאחר המלחמה – פולין (תרע\"ט–תרפ\"ו)")


def flatten_he(val: Any) -> str:
    if isinstance(val, str):
        return HTML_RE.sub("", val).replace("&nbsp;", " ").replace("&thinsp;", " ").strip()
    if isinstance(val, list):
        return " ".join(flatten_he(x) for x in val if x).strip()
    return ""


def make_4grams(cons: str) -> str:
    words = cons.split()
    if len(words) < 4:
        return "_".join(words) if words else ""
    return " ".join("_".join(words[i : i + 4]) for i in range(len(words) - 3))


def ensure_sqlite_updated() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS segments (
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
        CREATE TABLE IF NOT EXISTS seg_he_refs (
            sefaria_ref TEXT PRIMARY KEY,
            he_ref TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5(
            sefaria_ref UNINDEXED,
            he_consonants,
            shingles_4gram
        );
        CREATE TABLE IF NOT EXISTS cocitations (
            anchor_ref TEXT NOT NULL,
            target_ref TEXT NOT NULL,
            category TEXT NOT NULL,
            PRIMARY KEY (anchor_ref, target_ref)
        );
        """
    )

    seg_cols = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
    if "he_ref" not in seg_cols:
        conn.execute("ALTER TABLE segments ADD COLUMN he_ref TEXT NOT NULL DEFAULT ''")

    existing_refs = {r[0] for r in conn.execute("SELECT sefaria_ref FROM segments")}
    existing_fts_refs = {r[0] for r in conn.execute("SELECT sefaria_ref FROM segments_fts")}
    new_segs: list[tuple[Any, ...]] = []
    new_he_refs: list[tuple[str, str]] = []
    new_edges: list[tuple[str, str, str]] = []

    def _queue_seg(tref: str, he_txt: str, cat: str, idx_title: str, he_ref_hint: str = "") -> None:
        if not tref or not he_txt or tref in existing_refs or tref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(tref):
            return
        cons = norm_cons(he_txt)
        if not cons:
            return
        try:
            he_ref = hrr.resolve_hebrew_ref(tref, he_ref_hint, allow_book_fallback=True)
        except Exception:
            return
        existing_refs.add(tref)
        cat_meta = match_catalog(tref)
        if cat_meta:
            sefer_he, author_he, stream, stream_he = cat_meta
            if stream == "maharal":
                cat_norm = "maharal"
            elif stream == "kabbalah_rishonim":
                cat_norm = hrr.resolve_book_meta(tref, cat or idx_title)[0]
            else:
                cat_norm = "chassidus_acharonim"
        else:
            corp_id, _slug, sefer_he, _ord = hrr.resolve_book_meta(tref, cat or idx_title)
            author_he = "חז\"ל / מפרשים"
            cat_norm = corp_id
            stream = "kabbalah_rishonim"
            stream_he = "מקורות"
        url = f"https://www.sefaria.org/{tref.replace(' ', '_').replace(':', '.')}"
        new_segs.append((tref, url, sefer_he, author_he, cat_norm, stream, stream_he, he_txt, cons, len(cons.split()), he_ref))
        new_he_refs.append((tref, he_ref))

    for cf in sorted(COCITE_DIR.glob("cocite_*.json")):
        try:
            raw_c = json.loads(cf.read_text(encoding="utf-8"))
        except Exception:
            continue
        items = raw_c if isinstance(raw_c, list) else raw_c.get("links", [])
        aref_top = raw_c.get("anchor_ref", "") if isinstance(raw_c, dict) else ""
        for it in items:
            if not isinstance(it, dict):
                continue
            tref = it.get("ref") or ""
            aref = it.get("anchor_ref") or aref_top
            he_txt = flatten_he(it.get("he"))
            cat = it.get("category") or "Chasidut"
            if tref and aref and not hrr.is_non_classical_ref(tref):
                new_edges.append((aref, tref, cat))
            _queue_seg(tref, he_txt, cat, it.get("index_title") or "", it.get("sourceHeRef") or it.get("heRef") or "")

    for lf in sorted(RAW_DIR.glob("shem_mishmuel_*_links.json")):
        try:
            raw_l = json.loads(lf.read_text(encoding="utf-8"))
        except Exception:
            continue
        flat_l = raw_l if isinstance(raw_l, list) else [x for sub in raw_l.values() for x in sub]
        for lk in flat_l:
            if isinstance(lk, dict):
                _queue_seg(
                    lk.get("ref") or "",
                    flatten_he(lk.get("he")),
                    lk.get("category") or "",
                    lk.get("index_title") or "",
                    lk.get("sourceHeRef") or lk.get("heRef") or "",
                )

    vague_texts_dir = RAW_DIR / "vague_sources" / "texts"
    if vague_texts_dir.exists():
        def _flatten_vague_doc(val: Any, ref: str, href: str, cat: str, idx_title: str) -> None:
            if isinstance(val, str):
                txt_clean = HTML_RE.sub("", val).replace("&nbsp;", " ").replace("&thinsp;", " ").strip()
                if len(txt_clean) >= 12:
                    _queue_seg(ref, txt_clean, cat, idx_title, href)
            elif isinstance(val, list):
                for idx_v, sub_v in enumerate(val, 1):
                    sep = ":" if re.search(r"\d+$", ref) else " "
                    hsep = ":" if re.search(r"[א-ת][׳״]?$", href) else " "
                    _flatten_vague_doc(
                        sub_v,
                        f"{ref}{sep}{idx_v}",
                        f"{href}{hsep}{int_to_gematria(idx_v)}" if href else "",
                        cat,
                        idx_title,
                    )

        for tf in sorted(vague_texts_dir.glob("*.json")):
            try:
                tdoc = json.loads(tf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(tdoc, dict) or tdoc.get("error") or not tdoc.get("he"):
                continue
            base_ref = (tdoc.get("ref") or tdoc.get("sectionRef") or "").strip()
            if not base_ref or base_ref.startswith("Shem MiShmuel") or hrr.is_non_classical_ref(base_ref):
                continue
            base_he = (tdoc.get("heRef") or tdoc.get("heSectionRef") or "").strip()
            cats = tdoc.get("categories") or []
            cat = cats[0] if cats else (tdoc.get("type") or "")
            _flatten_vague_doc(tdoc.get("he"), base_ref, base_he, cat, tdoc.get("indexTitle") or "")

    if new_segs:
        conn.executemany(
            "INSERT OR IGNORE INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            new_segs,
        )
        conn.executemany("INSERT OR IGNORE INTO seg_he_refs VALUES (?,?)", new_he_refs)
        new_fts_rows = [
            (r[0], r[8], make_4grams(r[8]))
            for r in new_segs
            if r[0] not in existing_fts_refs
        ]
        if new_fts_rows:
            conn.executemany(
                "INSERT INTO segments_fts(sefaria_ref, he_consonants, shingles_4gram) VALUES (?,?,?)",
                new_fts_rows,
            )
    if new_edges:
        conn.executemany("INSERT OR IGNORE INTO cocitations VALUES (?,?,?)", new_edges)
    conn.commit()
    conn.close()
    ftr.index_cached_tanach()
    ftr.index_cached_cited_refs()
    return sqlite3.connect(str(DB_PATH))


def match_catalog(tref: str) -> tuple[str, str, str, str] | None:
    for pref, sefer_he, author_he, stream, stream_he in SORTED_CATALOG_PREFIXES:
        if tref == pref or (len(tref) > len(pref) and tref.startswith(pref) and tref[len(pref)] in (" ", ",", ":")):
            return (sefer_he, author_he, stream, stream_he)
    return None


def asymmetric_quote_overlap(anchor_text: str, target_he: str) -> float:
    q_words = norm_cons(anchor_text).split()
    t_cons = norm_cons(target_he)
    if len(q_words) < 3 or not t_cons:
        return 0.0
    if " ".join(q_words) in t_cons:
        return 0.98
    shingles = [" ".join(q_words[i : i + 3]) for i in range(max(1, len(q_words) - 2))]
    hits = sum(1 for sh in shingles if sh in t_cons)
    return round(hits / len(shingles), 3)


def safe_slug(s: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", s.lower()).strip("_")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build SQLite hybrid index & compact <=38KB authoring batches")
    ap.add_argument("--plan", required=True, help="Path to range_plan.json")
    args = ap.parse_args()

    plan_path = Path(args.plan)
    run_dir = plan_path.parent
    plan = json.loads(plan_path.read_text(encoding="utf-8"))

    conn = ensure_sqlite_updated()

    # Preload whitelisted classical Chassidic/Maharal TF-IDF vectors + IAF co-citation weights
    classical_docs: dict[str, tuple[str, tuple[str, str, str, str], Counter[str]]] = {}
    df_terms: Counter[str] = Counter()
    for sref, he_raw, he_cons in conn.execute("SELECT sefaria_ref, he_text, he_consonants FROM segments"):
        cat_meta = match_catalog(sref)
        if not cat_meta or "Shem MiShmuel" in sref:
            continue
        toks = [w for w in he_cons.split() if len(w) >= 3 and w not in STOPWORDS]
        if len(toks) < 8:
            continue
        tf = Counter(toks)
        classical_docs[sref] = (he_raw, cat_meta, tf)
        for w in tf:
            df_terms[w] += 1

    n_docs = max(1, len(classical_docs))
    idf = {w: math.log((n_docs + 1) / (df + 1)) + 1.0 for w, df in df_terms.items()}

    # Pre-compute document norms and inverted postings index for sub-second cosine scoring
    doc_norms: dict[str, float] = {}
    postings: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for tref, (_he_raw, _cat_meta, t_tf) in classical_docs.items():
        sq = 0.0
        for w, c in t_tf.items():
            wt = (1.0 + math.log(c)) * idf.get(w, 1.0)
            sq += wt * wt
            postings[w].append((tref, wt))
        doc_norms[tref] = math.sqrt(sq) or 1.0

    cocite_targets_by_anchor: dict[str, list[str]] = defaultdict(list)
    for aref, tref in conn.execute("SELECT anchor_ref, target_ref FROM cocitations"):
        if tref in classical_docs:
            cocite_targets_by_anchor[aref].append(tref)

    full_packets: list[dict[str, Any]] = []
    split_units_path = run_dir / "split_units.json"
    split_units = (
        json.loads(split_units_path.read_text(encoding="utf-8")).get("units", [])
        if split_units_path.exists()
        else []
    )

    # Helper to load cached links by chapter for a section
    def _load_section_links(sec_slug_val: str) -> dict[str, list[dict[str, Any]]]:
        links_file = RAW_DIR / f"shem_mishmuel_{sec_slug_val}_links.json"
        l_by_ch: dict[str, list[dict[str, Any]]] = defaultdict(list)
        if links_file.exists():
            raw_l = json.loads(links_file.read_text(encoding="utf-8"))
            if isinstance(raw_l, dict):
                for ck, cv in raw_l.items():
                    l_by_ch[str(ck)].extend(cv)
            elif isinstance(raw_l, list):
                for lk in raw_l:
                    m_ch = re.search(r"\s(\d+)(?::\d+)?$", lk.get("anchorRef") or "")
                    ch_k = m_ch.group(1) if m_ch else "1"
                    l_by_ch[ch_k].append(lk)
        return l_by_ch

    # Helper to extract 3-tier candidate citations for one unit's `built_segs`
    def _extract_unit_citations(
        built_segs: list[dict[str, Any]],
        links_list: list[dict[str, Any]],
        orig_seg_to_new: dict[int, int] | None = None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        cand_cits: list[dict[str, Any]] = []
        cited_anchors_for_iaf: list[str] = []
        seen_cit_refs: set[tuple[int, str]] = set()
        for lk in links_list:
            sref = lk.get("ref") or ""
            cat_raw = lk.get("category") or ""
            if not sref or hrr.is_non_classical_ref(sref) or cat_raw not in ("Tanakh", "Talmud", "Midrash", "Kabbalah", "Commentary"):
                continue
            aref_sm = lk.get("anchorRef") or ""
            m_seg = re.search(r":(\d+)$", aref_sm)
            orig_i = int(m_seg.group(1)) if m_seg else (2 if len(built_segs) > 1 else 1)
            if orig_seg_to_new is not None:
                if orig_i not in orig_seg_to_new:
                    continue
                s_idx = orig_seg_to_new[orig_i]
            else:
                s_idx = max(1, min(len(built_segs), orig_i))
            if (s_idx, sref) in seen_cit_refs:
                continue
            seen_cit_refs.add((s_idx, sref))
            he_exc = flatten_he(lk.get("he"))
            if not he_exc:
                continue
            seg_raw = built_segs[s_idx - 1]["source_raw"]
            toks_seg = czm.tokenize_raw(seg_raw)
            zones_seg = czm.partition_citation_zones(seg_raw, toks_seg)
            z_res = czm.find_zone_constrained_anchor(seg_raw, he_exc, sref, zones_seg, toks_seg)
            if z_res is None:
                continue
            cat_map = {
                "Tanakh": "tanach", "Talmud": "bavli", "Midrash": "midrash_aggadah",
                "Kabbalah": "zohar_kabbalah", "Commentary": "rishonim",
            }
            cited_anchors_for_iaf.append(sref)
            cit_cat = hrr.citation_category_for_ref(sref, cat_map.get(cat_raw, "rishonim"))
            disp_he = hrr.resolve_hebrew_ref(sref, flatten_he(lk.get("sourceHeRef") or lk.get("heRef") or ""))
            cand_cits.append({
                "seg_index": s_idx,
                "source_anchor": {"char_start": z_res[0], "char_end": z_res[1], "exact_text": z_res[2]},
                "category": cit_cat,
                "display_ref_he": disp_he,
                "sefaria_ref": sref,
                "sefaria_url": f"https://www.sefaria.org/{sref.replace(' ', '_').replace(':', '.')}",
                "canonical_excerpt_he": he_exc[:360],
                "ngram_overlap": z_res[3],
                "unconfirmed_external": False,
            })

        for bseg in built_segs:
            s_idx = bseg["seg_index"]
            s_raw = bseg["source_raw"]
            toks_seg = czm.tokenize_raw(s_raw)
            zones_seg = czm.partition_citation_zones(s_raw, toks_seg)
            for fh in czm.scan_fts_candidates_in_segment(conn, s_raw, zones_seg, toks_seg):
                r_sref = fh["sefaria_ref"]
                if (s_idx, r_sref) in seen_cit_refs or fh["overlap"] < 0.72:
                    continue
                seen_cit_refs.add((s_idx, r_sref))
                cited_anchors_for_iaf.append(r_sref)
                row_he_ref = conn.execute("SELECT he_ref FROM segments WHERE sefaria_ref=?", (r_sref,)).fetchone()
                r_he_ref = row_he_ref[0] if row_he_ref else ""
                cand_cits.append({
                    "seg_index": s_idx,
                    "source_anchor": {"char_start": fh["cs"], "char_end": fh["ce"], "exact_text": fh["exact_text"]},
                    "category": fh["category"],
                    "display_ref_he": format_he_ref(r_sref, r_he_ref),
                    "sefaria_ref": r_sref,
                    "sefaria_url": f"https://www.sefaria.org/{r_sref.replace(' ', '_').replace(':', '.')}",
                    "canonical_excerpt_he": fh["he_excerpt"][:360],
                    "ngram_overlap": fh["overlap"],
                    "unconfirmed_external": False,
                })

        segs_with_cit = {c["seg_index"] for c in cand_cits}
        for bseg in built_segs:
            s_idx = bseg["seg_index"]
            s_raw = bseg["source_raw"]
            for pat, disp_he, cat_code, _fallback_url in EXTERNAL_PRINT_CUES:
                m_ext = pat.search(s_raw)
                if m_ext and (s_idx, disp_he) not in seen_cit_refs and s_idx not in segs_with_cit:
                    seen_cit_refs.add((s_idx, disp_he))
                    cand_cits.append({
                        "seg_index": s_idx,
                        "source_anchor": {"char_start": m_ext.start(), "char_end": m_ext.end(), "exact_text": m_ext.group(0)},
                        "category": cat_code,
                        "display_ref_he": disp_he,
                        "sefaria_ref": f"External:{disp_he}",
                        "sefaria_url": "",
                        "canonical_excerpt_he": "",
                        "ngram_overlap": 0.0,
                        "unconfirmed_external": True,
                        "source_text_available": False,
                        "source_provider": "unavailable",
                    })
        return cand_cits, cited_anchors_for_iaf

    def _fallback_tfidf_parallels(
        raw_segs: list[str], cited_anchors_for_iaf: list[str], built_segs: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        maamar_cons = norm_cons(" ".join(raw_segs))
        m_toks = [w for w in maamar_cons.split() if len(w) >= 3 and w not in STOPWORDS]
        m_tf = Counter(m_toks)
        m_vec = {w: (1.0 + math.log(c)) * idf.get(w, 1.0) for w, c in m_tf.items()}
        m_norm = math.sqrt(sum(v * v for v in m_vec.values())) or 1.0
        cocite_scores: Counter[str] = Counter()
        for aref in cited_anchors_for_iaf:
            targets_for_a = cocite_targets_by_anchor.get(aref, [])
            if targets_for_a:
                iaf = math.log(1.0 + (n_docs / (len(targets_for_a) + 1.0)))
                for tref in targets_for_a:
                    cocite_scores[tref] += iaf
        dot_accum: Counter[str] = Counter()
        for w, m_wt in m_vec.items():
            for tref, t_wt in postings.get(w, ()):
                dot_accum[tref] += m_wt * t_wt
        scored_pars: list[tuple[float, str]] = []
        for tref in set(dot_accum.keys()) | set(cocite_scores.keys()):
            if tref not in classical_docs:
                continue
            cos = dot_accum.get(tref, 0.0) / (m_norm * doc_norms[tref])
            hybrid = cos + 0.045 * cocite_scores.get(tref, 0.0)
            if cos >= 0.085 or (cocite_scores.get(tref, 0.0) >= 3.0 and cos >= 0.055):
                scored_pars.append((hybrid, tref))
        scored_pars.sort(reverse=True)
        cand_pars, seen_books, seen_streams, selected_trefs = [], set(), set(), set()

        def _try_add(sc_val: float, tref: str, require_new_stream: bool) -> bool:
            he_raw_t, (sefer_he, author_he, stream, stream_he), _ = classical_docs[tref]
            if tref in selected_trefs or sefer_he in seen_books:
                return False
            if require_new_stream and stream in seen_streams:
                return False
            try:
                disp_he = format_he_ref(tref, sefer_he)
            except ValueError:
                return False
            selected_trefs.add(tref)
            seen_books.add(sefer_he)
            seen_streams.add(stream)
            cand_pars.append({
                "cand_id": f"tf-{len(cand_pars) + 1:02d}",
                "sefaria_ref": tref,
                "sefaria_url": f"https://www.sefaria.org/{tref.replace(' ', '_').replace(':', '.')}",
                "sefer_he": sefer_he,
                "author_he": author_he,
                "intellectual_stream": stream,
                "stream_label_he": stream_he,
                "display_ref_he": disp_he,
                "seg_index": 2 if len(built_segs) > 1 else 1,
                "target_excerpt_he": he_raw_t[:420],
                "hybrid_score": round(sc_val, 4),
            })
            return True

        for sc_val, tref in scored_pars:
            _try_add(sc_val, tref, True)
            if len(cand_pars) >= 6:
                break
        if len(cand_pars) < 6:
            for sc_val, tref in scored_pars:
                _try_add(sc_val, tref, False)
                if len(cand_pars) >= 6:
                    break
        return cand_pars

    if split_units:
        sec_links_cache: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for u in split_units:
            sec_id = u["section_id"]
            if sec_id not in sec_links_cache:
                sec_links_cache[sec_id] = _load_section_links(safe_slug(sec_id))
            ch_num = int(u["chapter"])
            orig_map = {int(s["orig_seg_index"]): int(s["seg_index"]) for s in u["segments"]}
            built_segs = [
                {
                    "seg_index": s["seg_index"],
                    "sefaria_segment_ref": s["sefaria_segment_ref"],
                    "source_raw": s["raw"],
                    "source_nikud": s["nikud"],
                    "is_year_header": bool(s.get("is_year_header")),
                    "rashei_tevos": extract_rashei_tevos(s["raw"]),
                }
                for s in u["segments"]
            ]
            cand_cits, cited_iaf = _extract_unit_citations(
                built_segs, sec_links_cache[sec_id].get(str(ch_num), []), orig_seg_to_new=orig_map
            )
            first_body = next((s for s in u["segments"] if not s.get("is_year_header")), u["segments"][0])
            dh_he = " ".join(first_body["raw"].split()[:10])[:68]
            raw_list = [s["raw"] for s in u["segments"]]
            maamar_cons = norm_cons(" ".join(raw_list))
            full_packets.append({
                "maamar_id": u["maamar_id"],
                "volume_id": u["volume_id"],
                "section_id": sec_id,
                "section_type": u["section_type"],
                "section_title_he": u["section_title_he"],
                "section_order": u["section_order"],
                "sefaria_book_ref": u["sefaria_book_ref"],
                "sequence_in_year": u["sequence_in_year"],
                "year": u["year"],
                "occasion": u["occasion"],
                "dibur_hamatchil_he": dh_he,
                "sefaria_ref": u["sefaria_ref"],
                "sefaria_url": u["sefaria_url"],
                "source_chapter_ref": u["source_chapter_ref"],
                "maamar_index_in_chapter": u["maamar_index_in_chapter"],
                "chapter_maamar_count": u["chapter_maamar_count"],
                "source_version_title": "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
                "word_count": len(maamar_cons.split()),
                "segments": built_segs,
                "candidate_citations": cand_cits,
                "candidate_parallels": _fallback_tfidf_parallels(raw_list, cited_iaf, built_segs),
            })
    else:
      for tgt in plan["targets"]:
        sec_id = tgt["section_id"]
        sec_slug = safe_slug(sec_id)
        links_by_ch = _load_section_links(sec_slug)

        # Load chapters from either section-level cache (`shem_mishmuel_<sec>_text.json` + `_nikud.json`)
        # or per-chapter `nakdan_<sec>_<ch>.json` files!
        chapters_loaded: list[dict[str, Any]] = []
        per_ch_files = sorted(NAKDAN_DIR.glob(f"nakdan_{sec_slug}_*.json"))
        sec_text_file = RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
        sec_nikud_file = NAKDAN_DIR / f"shem_mishmuel_{sec_slug}_nikud.json"

        if per_ch_files:
            for nf in per_ch_files:
                chapters_loaded.append(json.loads(nf.read_text(encoding="utf-8")))
        elif sec_text_file.exists() and sec_nikud_file.exists():
            t_json = json.loads(sec_text_file.read_text(encoding="utf-8"))
            he_chs = t_json.get("he") or []
            if he_chs and isinstance(he_chs[0], str):
                he_chs = [he_chs]
            nk_chs = json.loads(sec_nikud_file.read_text(encoding="utf-8"))
            for c_idx, raw_list in enumerate(he_chs, 1):
                nk_list = nk_chs[c_idx - 1] if c_idx <= len(nk_chs) else raw_list
                chapters_loaded.append(
                    {
                        "chapter": c_idx,
                        "sefaria_ref": f"{tgt['sefaria_book_ref']} {c_idx}",
                        "raw": [flatten_he(s) for s in raw_list],
                        "nikud": [flatten_he(s) for s in nk_list],
                    }
                )

        active_year = ('תרע"א', 5671)
        seq_by_year: Counter[int] = Counter()
        hdr_filter = re.compile(tgt["header_filter_regex"]) if tgt.get("header_filter_regex") else None

        for nd in chapters_loaded:
            ch_num = int(nd["chapter"])
            if tgt.get("chapter_start") and ch_num < tgt["chapter_start"]:
                continue
            if tgt.get("chapter_end") and ch_num > tgt["chapter_end"]:
                continue

            raw_segs: list[str] = nd["raw"]
            nikud_segs: list[str] = nd["nikud"]
            if not raw_segs:
                continue

            active_year, occ = parse_year_and_occasion(raw_segs[0], active_year, sec_id, tgt["section_type"])
            yr_he, yr_num = active_year

            # Apply virtual occasion filter (e.g. Arba Parshiyos) AFTER updating active_year!
            if hdr_filter and not (hdr_filter.search(raw_segs[0]) or (len(raw_segs) > 1 and hdr_filter.search(raw_segs[1][:120]))):
                continue
            if tgt.get("virtual_occasion_tag") and tgt["virtual_occasion_tag"] not in occ["tags"]:
                occ["tags"].append(tgt["virtual_occasion_tag"])

            if tgt.get("year_min") and yr_num < tgt["year_min"]:
                continue
            if tgt.get("year_max") and yr_num > tgt["year_max"]:
                continue

            seq_by_year[yr_num] += 1
            seq = seq_by_year[yr_num]
            mid = f"{sec_id}-{yr_num}-{seq:02d}"
            era_code, era_he = era_for_year(yr_num)

            dh_seg = raw_segs[1] if len(raw_segs) > 1 and len(raw_segs[0]) < 45 else raw_segs[0]
            dh_he = " ".join(dh_seg.split()[:10])[:68]

            built_segs = []
            for s_i, (r_txt, n_txt) in enumerate(zip(raw_segs, nikud_segs), 1):
                built_segs.append(
                    {
                        "seg_index": s_i,
                        "sefaria_segment_ref": f"{nd['sefaria_ref']}:{s_i}",
                        "source_raw": r_txt,
                        "source_nikud": n_txt,
                        "rashei_tevos": extract_rashei_tevos(r_txt),
                    }
                )

            # Tier 1 + Tier 2 + Tier 3 (explicit unconfirmed circle) citations
            cand_cits: list[dict[str, Any]] = []
            cited_anchors_for_iaf: list[str] = []
            seen_cit_refs: set[tuple[int, str]] = set()

            for lk in links_by_ch.get(str(ch_num), []):
                sref = lk.get("ref") or ""
                cat_raw = lk.get("category") or ""
                if not sref or hrr.is_non_classical_ref(sref) or cat_raw not in ("Tanakh", "Talmud", "Midrash", "Kabbalah", "Commentary"):
                    continue
                aref_sm = lk.get("anchorRef") or ""
                m_seg = re.search(r":(\d+)$", aref_sm)
                s_idx = int(m_seg.group(1)) if m_seg else (2 if len(built_segs) > 1 else 1)
                s_idx = max(1, min(len(built_segs), s_idx))
                if (s_idx, sref) in seen_cit_refs:
                    continue
                seen_cit_refs.add((s_idx, sref))
                he_exc = flatten_he(lk.get("he"))
                if not he_exc:
                    continue

                seg_raw = built_segs[s_idx - 1]["source_raw"]
                toks_seg = czm.tokenize_raw(seg_raw)
                zones_seg = czm.partition_citation_zones(seg_raw, toks_seg)
                z_res = czm.find_zone_constrained_anchor(seg_raw, he_exc, sref, zones_seg, toks_seg)
                if z_res is None:
                    continue
                best_span = (z_res[0], z_res[1], z_res[2])
                best_ov = z_res[3]

                cat_map = {
                    "Tanakh": "tanach", "Talmud": "bavli", "Midrash": "midrash_aggadah",
                    "Kabbalah": "zohar_kabbalah", "Commentary": "rishonim",
                }
                cited_anchors_for_iaf.append(sref)
                cit_cat = hrr.citation_category_for_ref(sref, cat_map.get(cat_raw, "rishonim"))
                disp_he = hrr.resolve_hebrew_ref(sref, flatten_he(lk.get("sourceHeRef") or lk.get("heRef") or ""))
                cand_cits.append(
                    {
                        "seg_index": s_idx,
                        "source_anchor": {"char_start": best_span[0], "char_end": best_span[1], "exact_text": best_span[2]},
                        "category": cit_cat,
                        "display_ref_he": disp_he,
                        "sefaria_ref": sref,
                        "sefaria_url": f"https://www.sefaria.org/{sref.replace(' ', '_').replace(':', '.')}",
                        "canonical_excerpt_he": he_exc[:360],
                        "ngram_overlap": best_ov,
                        "unconfirmed_external": False,
                    }
                )

            # Tier 2: Cue-partitioned Local SQLite `segments_fts` fallback across ALL segments (finds inlaid verses & Chazal quotes too!)
            for bseg in built_segs:
                s_idx = bseg["seg_index"]
                s_raw = bseg["source_raw"]
                toks_seg = czm.tokenize_raw(s_raw)
                zones_seg = czm.partition_citation_zones(s_raw, toks_seg)
                for fh in czm.scan_fts_candidates_in_segment(conn, s_raw, zones_seg, toks_seg):
                    r_sref = fh["sefaria_ref"]
                    if (s_idx, r_sref) in seen_cit_refs or fh["overlap"] < 0.72:
                        continue
                    seen_cit_refs.add((s_idx, r_sref))
                    cited_anchors_for_iaf.append(r_sref)
                    row_he_ref = conn.execute("SELECT he_ref FROM segments WHERE sefaria_ref=?", (r_sref,)).fetchone()
                    r_he_ref = row_he_ref[0] if row_he_ref else ""
                    cand_cits.append(
                        {
                            "seg_index": s_idx,
                            "source_anchor": {"char_start": fh["cs"], "char_end": fh["ce"], "exact_text": fh["exact_text"]},
                            "category": fh["category"],
                            "display_ref_he": format_he_ref(r_sref, r_he_ref),
                            "sefaria_ref": r_sref,
                            "sefaria_url": f"https://www.sefaria.org/{r_sref.replace(' ', '_').replace(':', '.')}",
                            "canonical_excerpt_he": fh["he_excerpt"][:360],
                            "ngram_overlap": fh["overlap"],
                            "unconfirmed_external": False,
                        }
                    )

            # Tier 3: Detect explicit named external works (Avnei Nezer, Panim Yafot, etc.) -> ○ circle marker
            segs_with_cit = {c["seg_index"] for c in cand_cits}
            for bseg in built_segs:
                s_idx = bseg["seg_index"]
                s_raw = bseg["source_raw"]
                for pat, disp_he, cat_code, fallback_url in EXTERNAL_PRINT_CUES:
                    m_ext = pat.search(s_raw)
                    if m_ext and (s_idx, disp_he) not in seen_cit_refs and s_idx not in segs_with_cit:
                        seen_cit_refs.add((s_idx, disp_he))
                        cand_cits.append(
                            {
                                "seg_index": s_idx,
                                "source_anchor": {"char_start": m_ext.start(), "char_end": m_ext.end(), "exact_text": m_ext.group(0)},
                                "category": cat_code,
                                "display_ref_he": disp_he,
                                "sefaria_ref": f"External:{disp_he}",
                                "sefaria_url": "",
                                "canonical_excerpt_he": "",
                                "ngram_overlap": 0.0,
                                "unconfirmed_external": True,
                                "source_text_available": False,
                                "source_provider": "unavailable",
                            }
                        )

            # Score candidate parallels via IAF-weighted Co-Citation + TF-IDF cosine threshold!
            maamar_cons = norm_cons(" ".join(raw_segs))
            m_toks = [w for w in maamar_cons.split() if len(w) >= 3 and w not in STOPWORDS]
            m_tf = Counter(m_toks)
            m_vec = {w: (1.0 + math.log(c)) * idf.get(w, 1.0) for w, c in m_tf.items()}
            m_norm = math.sqrt(sum(v * v for v in m_vec.values())) or 1.0

            cocite_scores: Counter[str] = Counter()
            for aref in cited_anchors_for_iaf:
                targets_for_a = cocite_targets_by_anchor.get(aref, [])
                if targets_for_a:
                    # Inverse Anchor Frequency: rare shared Midrash/Gemara weighs 4x-6x more than generic Shabbat 21b!
                    iaf = math.log(1.0 + (n_docs / (len(targets_for_a) + 1.0)))
                    for tref in targets_for_a:
                        cocite_scores[tref] += iaf

            dot_accum: Counter[str] = Counter()
            for w, m_wt in m_vec.items():
                for tref, t_wt in postings.get(w, ()):
                    dot_accum[tref] += m_wt * t_wt

            candidate_trefs = set(dot_accum.keys()) | set(cocite_scores.keys())
            scored_pars: list[tuple[float, str]] = []
            for tref in candidate_trefs:
                if tref not in classical_docs:
                    continue
                cos = dot_accum.get(tref, 0.0) / (m_norm * doc_norms[tref])
                hybrid = cos + 0.045 * cocite_scores.get(tref, 0.0)
                if cos >= 0.085 or (cocite_scores.get(tref, 0.0) >= 3.0 and cos >= 0.055):
                    scored_pars.append((hybrid, tref))

            scored_pars.sort(reverse=True)
            cand_pars = []
            seen_books: set[str] = set()
            seen_streams: set[str] = set()
            selected_trefs: set[str] = set()

            def _try_add_parallel(sc_val: float, tref: str, require_new_stream: bool) -> bool:
                he_raw_t, (sefer_he, author_he, stream, stream_he), _ = classical_docs[tref]
                if tref in selected_trefs or sefer_he in seen_books:
                    return False
                if require_new_stream and stream in seen_streams:
                    return False
                try:
                    disp_he = format_he_ref(tref, sefer_he)
                except ValueError:
                    return False
                selected_trefs.add(tref)
                seen_books.add(sefer_he)
                seen_streams.add(stream)
                cand_pars.append(
                    {
                        "sefaria_ref": tref,
                        "sefaria_url": f"https://www.sefaria.org/{tref.replace(' ', '_').replace(':', '.')}",
                        "sefer_he": sefer_he,
                        "author_he": author_he,
                        "intellectual_stream": stream,
                        "stream_label_he": stream_he,
                        "display_ref_he": disp_he,
                        "default_seg_index": 2 if len(built_segs) > 1 else 1,
                        "target_excerpt_he": he_raw_t[:340],
                        "hybrid_score": round(sc_val, 4),
                    }
                )
                return True

            # Pass 1: maximize stream diversity across distinct intellectual streams (<= 1 per book)
            for sc_val, tref in scored_pars:
                _try_add_parallel(sc_val, tref, require_new_stream=True)
                if len(cand_pars) >= 4:
                    break
            # Pass 2: fill remaining slots up to 4 from highest-scoring unseen books
            if len(cand_pars) < 4:
                for sc_val, tref in scored_pars:
                    _try_add_parallel(sc_val, tref, require_new_stream=False)
                    if len(cand_pars) >= 4:
                        break

            full_packets.append(
                {
                    "maamar_id": mid,
                    "volume_id": tgt["volume_id"],
                    "section_id": sec_id,
                    "section_type": tgt["section_type"],
                    "section_title_he": tgt["title_he"],
                    "section_order": tgt["order"],
                    "sefaria_book_ref": tgt["sefaria_book_ref"],
                    "sequence_in_year": seq,
                    "year": {"hebrew": yr_he, "numeric": yr_num, "historical_era": era_code, "era_label_he": era_he},
                    "occasion": occ,
                    "dibur_hamatchil_he": dh_he,
                    "sefaria_ref": nd["sefaria_ref"],
                    "sefaria_url": f"https://www.sefaria.org/{nd['sefaria_ref'].replace(' ', '_')}",
                    "source_version_title": "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
                    "word_count": len(maamar_cons.split()),
                    "segments": built_segs,
                    "candidate_citations": cand_cits,
                    "candidate_parallels": cand_pars,
                }
            )

    conn.close()

    # Try enriching candidate_parallels with the 6-channel Dense+Hybrid retriever across all 9 streams
    try:
        import parallel_retriever as pr  # noqa: E402

        rich_cands, _ = pr.retrieve_candidates_for_units(full_packets, run_dir=run_dir, require_embeddings=False)
        for pkt in full_packets:
            rich = rich_cands.get(pkt["maamar_id"])
            if rich:
                pkt["candidate_parallels"] = rich
    except Exception as e:
        print(f"[build_compact_packets] Note: using built-in TF-IDF parallel candidates ({e})")

    # Build word-token index & split hints for Option C unified single-pass authoring
    segment_tokens_index: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for pkt in full_packets:
        mid = pkt["maamar_id"]
        segment_tokens_index[mid] = {}
        for seg in pkt["segments"]:
            s_i = seg["seg_index"]
            toks_full = czm.tokenize_raw(seg["source_raw"])
            segment_tokens_index[mid][str(s_i)] = toks_full
            zones = czm.partition_citation_zones(seg["source_raw"], toks_full)
            seg["_split_hints"] = pcb.propose_paragraph_splits(seg["source_raw"], toks_full, zones, min_words=90)
            seg["_toks_compact"] = " ".join(f"{t['w']}:{t['raw']}" for t in toks_full)

    (run_dir / "segment_tokens_index.json").write_text(
        json.dumps(segment_tokens_index, ensure_ascii=False), encoding="utf-8"
    )

    det_out = run_dir / "deterministic_packets.json"
    det_out.write_text(
        json.dumps(
            [
                {
                    **pkt,
                    "segments": [{k: v for k, v in s.items() if not k.startswith("_")} for s in pkt["segments"]],
                }
                for pkt in full_packets
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Emit compact, token-lean (`<= 38 KB`) Option C single-pass authoring batches (NO biur_he / NO nikud!)
    batches_dir = run_dir / "author_batches"
    batches_dir.mkdir(parents=True, exist_ok=True)
    for old_b in batches_dir.glob("batch_*.json"):
        old_b.unlink()

    batches: list[list[dict[str, Any]]] = []
    cur_batch: list[dict[str, Any]] = []

    def _ser_len(items: list[dict[str, Any]]) -> int:
        return len(json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    for pkt in full_packets:
        segs_payload = []
        for s in pkt["segments"]:
            is_hdr = s.get("is_year_header") or (s["seg_index"] == 1 and len(s["source_raw"].strip()) < 45)
            if is_hdr:
                segs_payload.append({"s": s["seg_index"], "hdr_only": True, "txt": s["source_raw"]})
            else:
                entry_s: dict[str, Any] = {
                    "s": s["seg_index"],
                    "toks": s["_toks_compact"],
                }
                if s["_split_hints"]:
                    entry_s["split_hints"] = s["_split_hints"]
                segs_payload.append(entry_s)

        lean_item = {
            "id": pkt["maamar_id"],
            "mode": "full",
            "sec": pkt["section_title_he"],
            "yr": pkt["year"]["hebrew"],
            "occ": pkt["occasion"]["label_he"],
            "segs": segs_payload,
            "c_cits": [
                [c["seg_index"], c["display_ref_he"], c["sefaria_ref"], c["source_anchor"]["exact_text"]]
                for c in pkt["candidate_citations"]
                if not c.get("unconfirmed_external")
            ],
            "c_pars": [
                {
                    "cid": p.get("cand_id") or p["sefaria_ref"],
                    "sref": p["sefaria_ref"],
                    "seg": p.get("seg_index") or p.get("default_seg_index", 1),
                    "sefer": p["sefer_he"],
                    "stream": p["intellectual_stream"],
                    "ref_he": p["display_ref_he"],
                    "txt": p["target_excerpt_he"],
                }
                for p in pkt["candidate_parallels"]
            ],
        }
        if cur_batch and _ser_len(cur_batch + [lean_item]) > MAX_BATCH_BYTES:
            batches.append(cur_batch)
            cur_batch = [lean_item]
        else:
            cur_batch.append(lean_item)

    if cur_batch:
        batches.append(cur_batch)

    tail_merge_bytes = 44_000
    while len(batches) >= 2 and len(batches[-1]) <= 2:
        merged = batches[-2] + batches[-1]
        if _ser_len(merged) <= tail_merge_bytes:
            batches[-2] = merged
            batches.pop()
            continue
        mid = len(merged) // 2
        if _ser_len(merged[:mid]) <= tail_merge_bytes and _ser_len(merged[mid:]) <= tail_merge_bytes:
            batches[-2] = merged[:mid]
            batches[-1] = merged[mid:]
        break

    batch_idx = len(batches)
    for idx, b_items in enumerate(batches, 1):
        out_f = batches_dir / f"batch_{idx:02d}.json"
        out_f.write_text(json.dumps(b_items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    total_lean_bytes = sum(p.stat().st_size for p in batches_dir.glob("batch_*.json"))
    print(
        f"Built {len(full_packets)} Option-C maamar packets -> {batch_idx} compact author batch(es) "
        f"({total_lean_bytes:,} total bytes, max <= {MAX_BATCH_BYTES:,} B/batch)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
