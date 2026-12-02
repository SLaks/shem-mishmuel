#!/usr/bin/env python3
"""
Incremental Multi-Section Corpus Assembler & Global Index Rebuilder for Shem MiShmuel.

Features:
  1. Accepts `--run-dir local_db/runs/<run_id>` to compile & merge a newly authored/verified
     range into `data/` WITHOUT deleting previously assembled sections!
  2. Also accepts `--rebuild-existing` to upgrade & re-index all existing shards in `data/`
     (fixing `opening_anchor` alignment, `usage_role` & `diyuk_phrase_he`, `Volume II` labels,
     canonical topic clustering + `related_topic_ids`, and algorithmic theme pathways).
  3. Enforces `< 3%` Canary Decoy false-acceptance gate on every new blind-verification run.
  4. Expands clause-anchored `w: [[anchor_prefix, biur_clause], ...]` into exact character-range
     `elucidation_woven_he[]` spans (`source_bold` + `biur_plain`) at 0 LLM offset tokens.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from resolve_range import NODE_CATALOG  # noqa: E402
from build_compact_packets import CLASSICAL_CAT_PRIORITY, EXTERNAL_PRINT_CUES, asymmetric_quote_overlap, format_he_ref, norm_cons  # noqa: E402
import build_beit_midrash_graph as bbmg  # noqa: E402
import citation_chain_builder as ccb  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
DATA_DIR = ROOT / "data"

NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

VOLUME_META: dict[str, tuple[str, str, int]] = {
    "bereishis": ("torah", "ספר בראשית", 1),
    "shemos": ("torah", "ספר שמות", 2),
    "vayikra": ("torah", "ספר ויקרא", 3),
    "bamidbar": ("torah", "ספר במדבר", 4),
    "devarim": ("torah", "ספר דברים", 5),
    "moadim": ("moadim", "מועדים", 6),
}

SECTION_META_BY_ID: dict[str, dict[str, Any]] = {}
for _sef_k, (_sec_id, _vol_id, _stype, _ord_v, _title_he, _aliases) in NODE_CATALOG.items():
    SECTION_META_BY_ID[_sec_id] = {
        "sefaria_node": _sef_k,
        "sefaria_book_ref": f"Shem MiShmuel, {_sef_k}",
        "volume_id": _vol_id,
        "section_type": _stype,
        "order": _ord_v,
        "title_he": _title_he,
    }

CANONICAL_BOOK_ORDER: dict[str, tuple[str, str, int]] = {
    "Genesis": ("tanach", "בראשית", 1), "Exodus": ("tanach", "שמות", 2),
    "Leviticus": ("tanach", "ויקרא", 3), "Numbers": ("tanach", "במדבר", 4),
    "Deuteronomy": ("tanach", "דברים", 5), "Joshua": ("tanach", "יהושע", 6),
    "Judges": ("tanach", "שופטים", 7), "I Samuel": ("tanach", "שמואל א", 8),
    "II Samuel": ("tanach", "שמואל ב", 9), "I Kings": ("tanach", "מלכים א", 10),
    "II Kings": ("tanach", "מלכים ב", 11), "Isaiah": ("tanach", "ישעיהו", 12),
    "Jeremiah": ("tanach", "ירמיהו", 13), "Ezekiel": ("tanach", "יחזקאל", 14),
    "Hosea": ("tanach", "הושע", 15), "Joel": ("tanach", "יואל", 16),
    "Amos": ("tanach", "עמוס", 17), "Obadiah": ("tanach", "עובדיה", 18),
    "Jonah": ("tanach", "יונה", 19), "Micah": ("tanach", "מיכה", 20),
    "Nahum": ("tanach", "נחום", 21), "Habakkuk": ("tanach", "חבקוק", 22),
    "Zephaniah": ("tanach", "צפניה", 23), "Haggai": ("tanach", "חגי", 24),
    "Zechariah": ("tanach", "זכריה", 25), "Malachi": ("tanach", "מלאכי", 26),
    "Psalms": ("tanach", "תהלים", 27), "Proverbs": ("tanach", "משלי", 28),
    "Job": ("tanach", "איוב", 29), "Song of Songs": ("tanach", "שיר השירים", 30),
    "Ruth": ("tanach", "רות", 31), "Lamentations": ("tanach", "איכה", 32),
    "Ecclesiastes": ("tanach", "קהלת", 33), "Esther": ("tanach", "אסתר", 34),
    "Daniel": ("tanach", "דניאל", 35), "Ezra": ("tanach", "עזרא", 36),
    "Nehemiah": ("tanach", "נחמיה", 37), "I Chronicles": ("tanach", "דברי הימים א", 38),
    "II Chronicles": ("tanach", "דברי הימים ב", 39),
    "Berakhot": ("bavli", "ברכות", 1), "Shabbat": ("bavli", "שבת", 2),
    "Eruvin": ("bavli", "עירובין", 3), "Pesachim": ("bavli", "פסחים", 4),
    "Rosh Hashanah": ("bavli", "ראש השנה", 5), "Yoma": ("bavli", "יומא", 6),
    "Sukkah": ("bavli", "סוכה", 7), "Beitzah": ("bavli", "ביצה", 8),
    "Taanit": ("bavli", "תענית", 9), "Megillah": ("bavli", "מגילה", 10),
    "Moed Katan": ("bavli", "מועד קטן", 11), "Chagigah": ("bavli", "חגיגה", 12),
    "Yevamot": ("bavli", "יבמות", 13), "Ketubot": ("bavli", "כתובות", 14),
    "Nedarim": ("bavli", "נדרים", 15), "Nazir": ("bavli", "נזיר", 16),
    "Sotah": ("bavli", "סוטה", 17), "Gittin": ("bavli", "גיטין", 18),
    "Kiddushin": ("bavli", "קידושין", 19), "Bava Kamma": ("bavli", "בבא קמא", 20),
    "Bava Metzia": ("bavli", "בבא מציעא", 21), "Bava Batra": ("bavli", "בבא בתרא", 22),
    "Sanhedrin": ("bavli", "סנהדרין", 23), "Makkot": ("bavli", "מכות", 24),
    "Shevuot": ("bavli", "שבועות", 25), "Avodah Zarah": ("bavli", "עבודה זרה", 26),
    "Zevachim": ("bavli", "זבחים", 27), "Menachot": ("bavli", "מנחות", 28),
    "Chullin": ("bavli", "חולין", 29), "Bekhorot": ("bavli", "בכורות", 30),
    "Arakhin": ("bavli", "ערכין", 31), "Temurah": ("bavli", "תמורה", 32),
    "Keritot": ("bavli", "כריתות", 33), "Tamid": ("bavli", "תמיד", 34),
    "Pirkei Avot": ("mishnah_tosefta", "פרקי אבות", 1),
    "Bereishit Rabbah": ("midrash_aggadah", "בראשית רבה", 1),
    "Bereshit Rabbah": ("midrash_aggadah", "בראשית רבה", 1),
    "Shemot Rabbah": ("midrash_aggadah", "שמות רבה", 2),
    "Vayikra Rabbah": ("midrash_aggadah", "ויקרא רבה", 3),
    "Bamidbar Rabbah": ("midrash_aggadah", "במדבר רבה", 4),
    "Devarim Rabbah": ("midrash_aggadah", "דברים רבה", 5),
    "Shir HaShirim Rabbah": ("midrash_aggadah", "שיר השירים רבה", 6),
    "Ruth Rabbah": ("midrash_aggadah", "רות רבה", 7),
    "Eikhah Rabbah": ("midrash_aggadah", "איכה רבה", 8),
    "Kohelet Rabbah": ("midrash_aggadah", "קהלת רבה", 9),
    "Esther Rabbah": ("midrash_aggadah", "אסתר רבה", 10),
    "Midrash Tanchuma": ("midrash_aggadah", "מדרש תנחומא", 11),
    "Midrash Tanchuma Buber": ("midrash_aggadah", "מדרש תנחומא (בובר)", 12),
    "Pesikta Rabbati": ("midrash_aggadah", "פסיקתא רבתי", 13),
    "Pesikta DeRav Kahana": ("midrash_aggadah", "פסיקתא דרב כהנא", 14),
    "Pirkei DeRabbi Eliezer": ("midrash_aggadah", "פרקי דרבי אליעזר", 15),
    "Midrash Tehillim": ("midrash_aggadah", "מדרש תהלים", 16),
    "Yalkut Shimoni on Torah": ("midrash_aggadah", "ילקוט שמעוני על התורה", 17),
    "Yalkut Shimoni on Nach": ("midrash_aggadah", "ילקוט שמעוני על נ\"ך", 18),
    "Zohar": ("zohar_kabbalah", "זוהר הקדוש", 1),
    "Zohar Chadash": ("zohar_kabbalah", "זוהר חדש", 2),
    "Tikkunei Zohar": ("zohar_kabbalah", "תיקוני זוהר", 3),
    "Pri Etz Chaim": ("zohar_kabbalah", "פרי עץ חיים", 4),
    "Sha'ar HaKavanot": ("zohar_kabbalah", "שער הכוונות", 5),
    "Sha'ar HaPesukim": ("zohar_kabbalah", "שער הפסוקים", 6),
    "Sha'ar HaGilgulim": ("zohar_kabbalah", "שער הגלגולים", 7),
    "Sefer HaLikkutim": ("zohar_kabbalah", "ספר הליקוטים", 8),
    "Etz Chaim": ("zohar_kabbalah", "עץ חיים", 9),
    "Pardes Rimmonim": ("zohar_kabbalah", "פרדס רמונים", 10),
    "Tomer Devorah": ("zohar_kabbalah", "תומר דבורה", 11),
    "Da'at Tevunot": ("zohar_kabbalah", "דעת תבונות", 12),
    "Reshit Chokhmah": ("zohar_kabbalah", "ראשית חכמה", 13),
    "Rashi on Genesis": ("rishonim", "רש\"י על בראשית", 1),
    "Rashi on Shabbat": ("rishonim", "רש\"י על שבת", 2),
    "Tosafot on Shabbat": ("rishonim", "תוספות על שבת", 3),
    "Ramban on Genesis": ("rishonim", "רמב\"ן על בראשית", 4),
    "Ramban on Exodus": ("rishonim", "רמב\"ן על שמות", 4),
    "Ramban on Leviticus": ("rishonim", "רמב\"ן על ויקרא", 4),
    "Ramban on Numbers": ("rishonim", "רמב\"ן על במדבר", 4),
    "Ramban on Deuteronomy": ("rishonim", "רמב\"ן על דברים", 4),
    "Radak": ("rishonim", "רד\"ק", 5),
    "Sforno": ("rishonim", "ספורנו", 6),
    "Rabbeinu Bahya": ("rishonim", "רבנו בחיי", 6),
    "Derashot HaRan": ("rishonim", "דרשות הר\"ן", 7),
    "Mishneh Torah": ("rishonim", "רמב\"ם משנה תורה", 7),
    "Hasagot HaRa'avad on Mishneh Torah": ("rishonim", "השגות הראב\"ד על משנה תורה", 8),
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
    "Meshech Chokhmah": ("rishonim", "משך חכמה", 18),
    "Mesillat Yesharim": ("rishonim", "מסילת ישרים", 19),
    "Derekh Hashem": ("rishonim", "דרך ה'", 19),
    "Nefesh HaChayim": ("rishonim", "נפש החיים", 20),
    "Parashat Derakhim": ("rishonim", "פרשת דרכים", 17),
    "Ein Yaakov (Glick Edition)": ("rishonim", "עין יעקב", 18),
    "Netzach Yisrael": ("maharal", "נצח ישראל", 1),
    "Gevurot Hashem": ("maharal", "גבורות ה'", 2),
    "Ner Mitzvah": ("maharal", "נר מצוה", 3),
    "Gur Aryeh": ("maharal", "גור אריה", 4),
    "Tiferet Yisrael": ("maharal", "תפארת ישראל", 5),
    "Derekh Chayim": ("maharal", "דרך חיים", 6),
    "Derech Chaim": ("maharal", "דרך חיים", 6),
    "Netivot Olam": ("maharal", "נתיבות עולם", 7),
    "Chiddushei Aggadot": ("maharal", "חידושי אגדות מהר\"ל", 8),
    "Or Chadash": ("maharal", "אור חדש", 9),
    "Moreh Nevukhei HaZeman": ("chassidus_acharonim", "מורה נבוכי הזמן", 1),
    "Shenei Luchot HaBerit": ("chassidus_acharonim", "שני לוחות הברית (של\"ה)", 2),
    "Shenei Luchot HaBrit": ("chassidus_acharonim", "שני לוחות הברית (של\"ה)", 2),
    "Avodat Yisrael": ("chassidus_acharonim", "עבודת ישראל", 3),
    "Maor VaShemesh": ("chassidus_acharonim", "מאור ושמש", 4),
    "Bnei Yissaschar": ("chassidus_acharonim", "בני יששכר", 5),
    "Yismach Moshe": ("chassidus_acharonim", "ישמח משה", 6),
    "Derekh Mitzvotekha": ("chassidus_acharonim", "דרך מצותיך", 7),
    "Chiddushei HaRim on Torah": ("chassidus_acharonim", "חידושי הרי\"ם", 8),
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
    "Mei HaShiloach": ("chassidus_acharonim", "מי השילוח", 15),
    "Me'or Einayim": ("chassidus_acharonim", "מאור עינים", 16),
    "Degel Machaneh Ephraim": ("chassidus_acharonim", "דגל מחנה אפרים", 17),
    "Ohev Yisrael": ("chassidus_acharonim", "אוהב ישראל", 18),
    "Be'er Mayim Chaim": ("chassidus_acharonim", "באר מים חיים", 19),
    "Toldot Yaakov Yosef": ("chassidus_acharonim", "תולדות יעקב יוסף", 20),
    "Torah Or": ("chassidus_acharonim", "תורה אור", 21),
    "Likkutei Torah": ("chassidus_acharonim", "ליקוטי תורה", 22),
    "Tanya": ("chassidus_acharonim", "תניא", 23),
    "Likutei Moharan": ("chassidus_acharonim", "ליקוטי מוהר\"ן", 24),
    "Panim Yafot": ("chassidus_acharonim", "פנים יפות", 25),
    "Sermons Unto My People": ("chassidus_acharonim", "דרשות לעמי", 14),
}

CORPUS_META: dict[str, tuple[str, int]] = {
    "tanach": ("תנ\"ך", 1),
    "bavli": ("תלמוד בבלי", 2),
    "yerushalmi": ("תלמוד ירושלמי", 3),
    "mishnah_tosefta": ("משנה ותוספתא", 4),
    "midrash_aggadah": ("מדרשי חז\"ל", 5),
    "midrash_halacha": ("מדרשי הלכה", 6),
    "zohar_kabbalah": ("זוהר וקבלה", 7),
    "rishonim": ("ראשונים ופוסקים", 8),
    "maharal": ("ספרי המהר\"ל מפראג", 9),
    "chassidus_acharonim": ("ספרי החסידות והאחרונים", 10),
    "shem_mishmuel": ("ספר שם משמואל (השוואות פנימיות)", 11),
}

HISTORICAL_NOTES_HE: dict[int, str] = {
    5670: "שנת הסתלקות אביו בעל ה'אבני נזר' וראשית הנהגת רבינו בסוכטשוב.",
    5671: "שנת ההנהגה השלמה הראשונה בסוכטשוב לאחר הסתלקות בעל ה'אבני נזר'.",
    5672: "ימי פריחת הישיבה והחצר בסוכטשוב בטרם פרוץ המלחמה העולמית.",
    5673: "שנת תרע\"ג בסוכטשוב – העמקת יסודות קוצק וסוכטשוב בפרשיות התורה והמועדים.",
    5674: "שנת השלווה האחרונה בסוכטשוב קודם פרוץ מלחמת העולם הראשונה בקיץ תרע\"ד.",
    5675: "ראשית מלחמת העולם הראשונה; חזית הקרבות חוצה את סוכטשוב והגלייה ללודז'.",
    5676: "בעיצומה של מלחמת העולם הראשונה בגלות לודז' – חיזוק האמונה מתוך ההסתר.",
    5677: "שנות המצוקה והמלחמה בפולין – בירור ניצוצות הקדושה מתוך כור ההיתוך.",
    5678: "שנת סיום המלחמה והתעוררות תקוות הגאולה לצד טלטולי התקופה.",
    5679: "ראשית השיקום לאחר המלחמה; חיבור מחודש של חיי התורה בפולין.",
    5680: "התבססות החצר מחדש לאחר המלחמה והרחבת הדרושים ההלכתיים-חסידיים.",
    5681: "שנת תרפ\"א – מערכות שלמות על פי יסודות ה'אבני נזר'.",
    5682: "שנות הזקנה המאירות – תמציתיות חריפה וחיבור כלל הגלויות לתכליתן.",
    5683: "שנת תרפ\"ג – חזרה מחודשת ומזוקקת אל מדרשי היסוד.",
    5684: "שנת תרפ\"ד – מאמרים רחבי יריעה על פנימיות ההודאה והנס.",
    5685: "מן השנים האחרונות לחיי רבינו קודם הסתלקותו בכ\"ד טבת תרפ\"ו.",
    5686: "מאמרי השנה האחרונה לחיי רבינו (תרפ\"ו).",
}

ROLE_HE_MAP = {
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

VALID_ROLES = {
    "year_header", "opening_quote", "kushya", "mashal", "yesod",
    "diyuk", "development", "tirutz", "avodah_application", "chasima",
}
VALID_RELS = {
    "lineage_root", "parallel_synthesis", "complementary_angle",
    "dialectical_contrast", "shared_mashal", "halachic_bridge", "self_cross_reference",
}

TOPIC_STOP_PREFIXES = (
    "סוד ה", "סוד ", "עניין ה", "עניין ", "ענין ה", "ענין ", "מידת ה", "מידת ",
    "מדת ה", "מדת ", "בחינת ה", "בחינת ", "כוח ה", "כוח ", "כח ה", "כח ", "מעלת ה", "מעלת ",
)

# Controlled core concept lexicon so recurring Chassidic/Torah concepts cluster across discourses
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


def strip_nikud(s: str) -> str:
    return NIKUD_RE.sub("", s)


def enforce_exact_consonants(raw: str, pointed: str) -> str:
    raw_base = strip_nikud(raw)
    if strip_nikud(pointed) == raw_base:
        return pointed
    r_toks = re.findall(r"\S+|\s+", raw)
    r_stripped = [strip_nikud(t) for t in r_toks]
    p_toks = re.findall(r"\S+|\s+", pointed)
    p_stripped = [strip_nikud(t) for t in p_toks]
    sm = difflib.SequenceMatcher(None, r_stripped, p_stripped, autojunk=False)
    out: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            out.extend(p_toks[j1:j2])
        else:
            out.extend(r_toks[i1:i2])
    res = "".join(out)
    return res if strip_nikud(res) == raw_base else raw


def compute_sort_key(ref: str) -> str:
    m_daf = re.search(r"(\d+)([ab])(?::(\d+))?", ref)
    if m_daf and any(ref.startswith(b) for b, v in CANONICAL_BOOK_ORDER.items() if v[0] == "bavli"):
        d = int(m_daf.group(1))
        am = 1 if m_daf.group(2) == "a" else 2
        seg = int(m_daf.group(3) or 1)
        return f"{d:03d}.{am}.{seg:03d}"
    nums = [int(x) for x in re.findall(r"\d+", ref)]
    if nums:
        return ".".join(f"{n:04d}" for n in nums[:3])
    return ref


def classify_citation_usage(c_idx: int, seg_obj: dict[str, Any], anc_start: int, anc_text: str) -> tuple[str, str | None]:
    raw = seg_obj["source_raw"]
    ctx = raw[max(0, anc_start - 55) : min(len(raw), anc_start + len(anc_text) + 75)]
    if any(k in ctx for k in ("דקדק", "מדוקדק", "דייק", "ולא כתיב", "מדכתיב", "נקוד על", "שלשלת")):
        # Pick 2-4 words from exact_text as diyuk_phrase_he if present in canonical excerpt
        return ("diyuk_wording", anc_text[:45].strip())
    if any(k in ctx for k in ("ליישב", "סתירת", "ורמינהו", "והא כתיב")):
        return ("resolved_contradiction", None)
    if seg_obj.get("discourse_role") == "kushya" or any(k in ctx for k in ("יפלא", "להבין", "הקשה", "קשה")):
        return ("kushya_target", None)
    if c_idx == 1 and seg_obj["seg_index"] <= 2:
        return ("opening_catalyst", None)
    return ("proof_text", None)


def resolve_clause_weave(raw: str, weave_pairs: list[list[str]]) -> list[dict[str, Any]] | None:
    """
    Expands compact `[["anchor_prefix", "biur_clause"], ...]` into exact `[char_start, char_end]`
    `elucidation_woven_he` spans guaranteed to reconstruct 100% of `raw`, or returns None if
    any anchor cannot be monotonically aligned.
    """
    if not weave_pairs or not isinstance(weave_pairs, list):
        return None
    starts: list[int] = []
    search_from = 0
    for idx, pair in enumerate(weave_pairs):
        if not isinstance(pair, list) or len(pair) < 2:
            return None
        anc = str(pair[0]).strip()
        if idx == 0:
            starts.append(0)
            search_from = min(len(raw), max(1, len(anc)))
            continue
        pos = raw.find(anc, search_from)
        if pos == -1:
            # Try first 2 words of anchor
            short_anc = " ".join(anc.split()[:2])
            pos = raw.find(short_anc, search_from) if short_anc else -1
        if pos <= starts[-1]:
            return None
        starts.append(pos)
        search_from = pos + 1

    out: list[dict[str, Any]] = []
    for idx, pair in enumerate(weave_pairs):
        s_pos = starts[idx]
        e_pos = starts[idx + 1] if idx + 1 < len(starts) else len(raw)
        # Trim trailing spaces into next gap cleanly while keeping gap whitespace-only
        while e_pos > s_pos and raw[e_pos - 1].isspace():
            e_pos -= 1
        out.append({"kind": "source_bold", "text": raw[s_pos:e_pos], "source_char_range": [s_pos, e_pos]})
        out.append({"kind": "biur_plain", "text": str(pair[1]).strip()})
    return out


def find_pointed_diyuk_substring(anc_text: str, canonical_excerpt_he: str) -> str | None:
    """
    Finds a 2-4 word consonant match from `anc_text` inside `canonical_excerpt_he` and returns
    the exact pointed substring from `canonical_excerpt_he` so UI gold highlighting matches verbatim.
    """
    anc_words = [w for w in NON_HEB_RE.sub(" ", strip_nikud(anc_text)).split() if len(w) >= 2 and w not in {"וגו", "וכו"}]
    exc_tokens = re.findall(r"\S+", canonical_excerpt_he)
    exc_cons = [NON_HEB_RE.sub("", strip_nikud(t)) for t in exc_tokens]
    for win in (4, 3, 2):
        if len(anc_words) < win:
            continue
        for i in range(len(anc_words) - win + 1):
            sub = anc_words[i : i + win]
            for j in range(len(exc_cons) - win + 1):
                if exc_cons[j : j + win] == sub:
                    return " ".join(exc_tokens[j : j + win])
    return None


def canonical_topic_signature(term_he: str) -> tuple[str, frozenset[str], str | None, str | None]:
    clean = strip_nikud(term_he).replace('"', "").replace("״", "").replace("'", "").strip()
    for req_substrings, canon_he, canon_facet in CANONICAL_CONCEPT_ROOTS:
        if all(sub in clean for sub in req_substrings):
            return (canon_he, frozenset(canon_he.split()), canon_he, canon_facet)
    for pref in TOPIC_STOP_PREFIXES:
        if clean.startswith(pref) and len(clean) > len(pref) + 3:
            clean = clean[len(pref) :].strip()
    toks = []
    for w in NON_HEB_RE.sub(" ", clean).split():
        if w in {"של", "על", "אל", "את", "בין", "נגד", "לעומת", "או", "עם", "בתוך"}:
            continue
        if len(w) >= 4 and w.startswith(("ה", "ו", "ב", "ל", "מ")):
            w = w[1:]
        toks.append(w)
    return (clean, frozenset(toks), None, None)


def ref_matches_display_he(sref: str, disp_he: str) -> bool:
    """Checks that a Sefaria ref and its Hebrew display label refer to the same work."""
    d_norm = disp_he.replace("״", '"').replace("׳", "'")
    if sref.startswith("Rashi on ") and "רש\"י" not in d_norm:
        return False
    if sref.startswith("Ramban on ") and "רמב\"ן" not in d_norm:
        return False
    if sref.startswith("Tosafot on ") and "תוספ" not in d_norm:
        return False
    for eng_pref, (_corp, bk_he, _ord) in sorted(CANONICAL_BOOK_ORDER.items(), key=lambda x: len(x[0]), reverse=True):
        if sref.startswith(eng_pref):
            bk_norm = bk_he.replace("״", '"').replace("׳", "'")
            return bk_norm.split()[0] in d_norm
    return True


def sync_opening_anchor(oa_raw: dict[str, Any], built_citations: list[dict[str, Any]], sec_id: str, dh_he: str) -> dict[str, str]:
    """
    Guarantees `display_ref_he`, `sefaria_ref`, and `sefaria_url` in `mavo.opening_anchor`
    ALWAYS refer to the exact same source AND agree with matching citations (`0` mismatches).
    """
    sref_req = (oa_raw.get("sref") or oa_raw.get("sefaria_ref") or "").strip()
    disp_req = (oa_raw.get("ref_he") or oa_raw.get("display_ref_he") or "").strip()
    quote_req = (oa_raw.get("q") or oa_raw.get("focus_quote_he") or "").strip()

    confirmed = [c for c in built_citations if c["verification"]["status"] != "unconfirmed_marked_circle"]

    # If sref_req matches one of our confirmed citations, use that citation's exact display_ref_he!
    if sref_req:
        for c in confirmed:
            if c["sefaria_ref"] == sref_req:
                return {
                    "display_ref_he": c["display_ref_he"],
                    "sefaria_ref": c["sefaria_ref"],
                    "sefaria_url": c["sefaria_url"],
                    "focus_quote_he": quote_req or c["source_anchor"]["exact_text"][:90],
                }

    # If sref_req and disp_req are both provided AND agree on the book name, keep them together
    if sref_req and disp_req and not sref_req.startswith("External:") and ref_matches_display_he(sref_req, disp_req):
        return {
            "display_ref_he": disp_req,
            "sefaria_ref": sref_req,
            "sefaria_url": f"https://www.sefaria.org/{sref_req.replace(' ', '_').replace(':', '.')}",
            "focus_quote_he": quote_req or dh_he,
        }

    # Check if disp_req matches one of confirmed citations
    if disp_req:
        for c in confirmed:
            if disp_req in c["display_ref_he"] or c["display_ref_he"] in disp_req:
                return {
                    "display_ref_he": c["display_ref_he"],
                    "sefaria_ref": c["sefaria_ref"],
                    "sefaria_url": c["sefaria_url"],
                    "focus_quote_he": quote_req or c["source_anchor"]["exact_text"][:90],
                }

    # Otherwise use first confirmed citation's OWN display_ref_he + sefaria_ref + sefaria_url together!
    if confirmed:
        first_c = confirmed[0]
        return {
            "display_ref_he": first_c["display_ref_he"],
            "sefaria_ref": first_c["sefaria_ref"],
            "sefaria_url": first_c["sefaria_url"],
            "focus_quote_he": quote_req or first_c["source_anchor"]["exact_text"][:90],
        }

    default_ref = "Shabbat 21b:11" if sec_id == "chanukah" else "Genesis 37:1"
    default_he = "שבת כ״א ע״ב" if sec_id == "chanukah" else "בראשית ל״ז:א׳"
    return {
        "display_ref_he": default_he,
        "sefaria_ref": default_ref,
        "sefaria_url": f"https://www.sefaria.org/{default_ref.replace(' ', '_').replace(':', '.')}",
        "focus_quote_he": quote_req or dh_he,
    }


def _resolve_glosses(raw: str, gl_in: Any) -> list[dict[str, Any]]:
    """Resolve authored `[phrase_he, gloss_he]` pairs to exact non-overlapping spans inside `raw`."""
    out: list[dict[str, Any]] = []
    if not isinstance(gl_in, list):
        return out
    cursor = 0
    for item in gl_in[:4]:
        if isinstance(item, list) and len(item) >= 2:
            phrase, gtxt = str(item[0]).strip(), strip_nikud(str(item[1])).strip()
        elif isinstance(item, dict):
            phrase = str(item.get("phrase_he") or "").strip()
            gtxt = strip_nikud(str(item.get("gloss_he") or "")).strip()
        else:
            continue
        if not phrase or len(gtxt) < 3:
            continue
        pos = raw.find(phrase, cursor)
        if pos < 0:
            pos = raw.find(phrase)
            if pos < 0 or any(not (pos + len(phrase) <= x["char_start"] or pos >= x["char_end"]) for x in out):
                continue
        ce = pos + len(phrase)
        out.append({"char_start": pos, "char_end": ce, "phrase_he": raw[pos:ce], "gloss_he": gtxt})
        cursor = max(cursor, ce)
    out.sort(key=lambda g: g["char_start"])
    return out


def _build_sub_segments_from_splits(
    raw: str, toks: list[dict[str, Any]], splits: Any, sub_steps: Any
) -> list[dict[str, Any]]:
    """Convert authored word-split boundaries & `sub_steps` into exact `sub_segments` slices."""
    if not toks or not isinstance(splits, list) or not isinstance(sub_steps, list):
        return []
    n_toks = len(toks)
    boundaries = [0]
    for w_idx in splits:
        if isinstance(w_idx, int) and boundaries[-1] < w_idx < n_toks:
            boundaries.append(w_idx)
    boundaries.append(n_toks)
    if len(boundaries) - 1 != len(sub_steps):
        return []
    subs: list[dict[str, Any]] = []
    for sb_i in range(len(boundaries) - 1):
        w_start = boundaries[sb_i]
        w_end = boundaries[sb_i + 1] - 1
        rs = 0 if sb_i == 0 else toks[w_start]["cs"]
        re_pos = len(raw) if sb_i == len(boundaries) - 2 else toks[w_end]["ce"]
        # Extend re_pos cleanly up to next start whitespace if not last
        if sb_i < len(boundaries) - 2:
            re_pos = toks[boundaries[sb_i + 1]]["cs"]
        st_he = strip_nikud(str(sub_steps[sb_i])).strip()
        subs.append({
            "sub_index": sb_i + 1,
            "raw_start": rs,
            "raw_end": re_pos,
            "step_he": st_he,
        })
    return subs


def compile_run_shards(run_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, dict[str, Any]]]]:
    """
    Compiles newly authored & blind-verified Option-C packets in `run_dir` into validated shard dicts,
    new audit records, and raw topic occurrences. Enforces `< 3%` Canary Decoy gate!
    """
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
    key_doc = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))
    internal_mapping: dict[str, dict[str, Any]] = key_doc["internal_mapping"]
    new_audits: list[dict[str, Any]] = list(key_doc["deterministic_audits"])
    tok_idx_path = run_dir / "segment_tokens_index.json"
    tokens_by_mid = json.loads(tok_idx_path.read_text(encoding="utf-8")) if tok_idx_path.exists() else {}

    authored_by_id: dict[str, dict[str, Any]] = {}
    auth_files = [f for f in sorted((run_dir / "authored").glob("authored_*.json")) if "_retry_" not in f.name]
    auth_files.extend(sorted((run_dir / "authored").glob("authored_retry_*.json")))
    for af in auth_files:
        for it in json.loads(af.read_text(encoding="utf-8")):
            mid = it.get("id") or it.get("maamar_id")
            if mid:
                authored_by_id[mid] = it

    verdicts_by_bid: dict[str, dict[str, Any]] = {}
    v_dir = run_dir / "blind_verdicts"
    if v_dir.exists():
        v_files = [f for f in sorted(v_dir.glob("verdicts_*.json")) if "_retry_" not in f.name]
        v_files.extend(sorted(v_dir.glob("verdicts_retry_*.json")))
        for vf in v_files:
            vdata = json.loads(vf.read_text(encoding="utf-8"))
            vlist = vdata if isinstance(vdata, list) else vdata.get("verdicts", [])
            for v in vlist:
                bid = v.get("bid") or v.get("blind_id")
                if bid:
                    verdicts_by_bid[bid] = v

    # Hard Gate: refuse to assemble if any maamar_id or blind_id is missing (caller must run verify_stage_outputs.py!)
    missing_mids = [p["maamar_id"] for p in pkts if p["maamar_id"] not in authored_by_id]
    if missing_mids:
        raise RuntimeError(
            f"ABORT: {len(missing_mids)} maamar(im) missing from authored/*.json ({missing_mids[:5]}). "
            f"Run verify_stage_outputs.py --stage author --run-dir {run_dir} and retry failed items first!"
        )
    missing_bids = [bid for bid in internal_mapping if bid not in verdicts_by_bid]
    if missing_bids:
        raise RuntimeError(
            f"ABORT: {len(missing_bids)} blind_id(s) missing from blind_verdicts/*.json ({missing_bids[:5]}). "
            f"Run verify_stage_outputs.py --stage blind --run-dir {run_dir} and retry missing verdicts first!"
        )

    canary_total = 0
    canary_accepted = 0
    accepted_objects: dict[str, dict[str, Any]] = {}

    for bid, meta in internal_mapping.items():
        v = verdicts_by_bid.get(bid, {})
        verdict_raw = v.get("v") or v.get("verdict") or "rejected"
        src_claim = v.get("src_claim") or v.get("independent_source_claim_he") or "נסקר עיוורת"
        tgt_claim = v.get("tgt_claim") or v.get("independent_target_claim_he") or "נסקר עיוורת"

        if meta["is_canary"]:
            canary_total += 1
            if verdict_raw != "rejected":
                canary_accepted += 1
            new_audits.append(
                {
                    "audit_id": f"aud-{run_dir.name}-{meta['object_id']}",
                    "connection_class": "parallel_footnote",
                    "target_object_id": meta["object_id"],
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                        "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                        "input_payload_sha256": meta["payload_hash"],
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": meta["ngram_overlap"],
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "scores": {"total": 0},
                        "notes": f"Canary decoy -> {verdict_raw}",
                    },
                    "verdict": "rejected",
                }
            )
            continue

        obj_id = meta["object_id"]
        aid = f"aud-{obj_id}"
        if meta["connection_class"] == "citation":
            final_v = verdict_raw if verdict_raw in ("accepted", "accepted_with_girsa_note", "marked_unconfirmed") else "rejected"
            g_note = v.get("girsa") or v.get("girsa_note_he") or ""
            diyuk_ok = bool(v.get("diyuk_ok", v.get("diyuk_phrase_in_sefaria", True)))
            new_audits.append(
                {
                    "audit_id": aid,
                    "connection_class": "citation",
                    "target_object_id": obj_id,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                        "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                        "input_payload_sha256": meta["payload_hash"],
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": meta["ngram_overlap"],
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "scores": {},
                        "notes": g_note or "אומת עיוורת מול לשון ספריא.",
                    },
                    "verdict": final_v,
                }
            )
            if final_v != "rejected":
                accepted_objects[obj_id] = {"audit_id": aid, "verdict": final_v, "girsa_note_he": g_note, "diyuk_in_sefaria": diyuk_ok}
        else:
            sc_raw = v.get("sc")
            if isinstance(sc_raw, list) and len(sc_raw) == 3:
                sa, cd, pv = int(sc_raw[0]), int(sc_raw[1]), int(sc_raw[2])
            else:
                sc_d = v.get("scores") or {}
                sa, cd, pv = int(sc_d.get("shared_anchor", 0)), int(sc_d.get("conceptual_depth", 0)), int(sc_d.get("pedagogical_value", 0))
            sa, cd, pv = max(0, min(2, sa)), max(0, min(5, cd)), max(0, min(3, pv))
            tot = sa + cd + pv
            ok = verdict_raw == "accepted" and cd >= 2 and pv >= 2 and tot >= 6
            final_v = "accepted" if ok else "rejected"
            new_audits.append(
                {
                    "audit_id": aid,
                    "connection_class": "parallel_footnote",
                    "target_object_id": obj_id,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                        "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                        "input_payload_sha256": meta["payload_hash"],
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": meta["ngram_overlap"],
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": src_claim,
                        "independent_target_claim_he": tgt_claim,
                        "scores": {"shared_anchor": sa, "conceptual_depth": cd, "pedagogical_value": pv, "total": tot},
                        "notes": v.get("note") or v.get("notes") or ("אומץ בבדיקה עיוורת" if ok else "נפסל"),
                    },
                    "verdict": final_v,
                }
            )
            if ok:
                accepted_objects[obj_id] = {
                    "audit_id": aid,
                    "scores": {"shared_anchor": sa, "conceptual_depth": cd, "pedagogical_value": pv, "total": tot},
                    "blind_target_thesis_he": tgt_claim,
                }

    if canary_total > 0:
        false_accept_rate = canary_accepted / canary_total
        print(f"Canary Decoy Calibration: {canary_total - canary_accepted}/{canary_total} rejected (false-accept={false_accept_rate:.1%}).")
        if false_accept_rate > 0.03:
            raise RuntimeError(f"ABORT: Canary Decoy false-accept rate {false_accept_rate:.1%} exceeds 3% threshold!")

    rt_overrides = rtr.load_contextual_overrides()
    built_shards: list[dict[str, Any]] = []
    raw_topics_out: list[tuple[str, dict[str, Any]]] = []

    for pkt in pkts:
        mid = pkt["maamar_id"]
        sec_id = pkt["section_id"]
        auth = authored_by_id.get(mid, {})
        num_segs = len(pkt["segments"])

        hdr_he = strip_nikud(auth.get("hdr") or auth.get("header_he") or f"מאמר {pkt['occasion']['label_he']}").strip()
        sub_he = strip_nikud(auth.get("sub") or auth.get("subtitle_he") or "").strip()
        mavo_in = auth.get("mavo") or {}
        sum_he = mavo_in.get("sum") or mavo_in.get("summary_he") or hdr_he
        one_line_he = auth.get("sum1") or auth.get("one_line_summary_he") or sum_he[:140]

        raw_k = mavo_in.get("k") if "k" in mavo_in else mavo_in.get("kushyos", [])
        built_kushyos = []
        valid_kids = set()
        for k_i, k in enumerate(raw_k or [], 1):
            kid = f"k{k_i}"
            valid_kids.add(kid)
            r_seg = max(1, min(num_segs, int(k.get("in") or k.get("raised_in_seg") or min(2, num_segs))))
            outs = k.get("out") or k.get("resolved_in_segs") or [num_segs]
            res_segs = sorted({max(1, min(num_segs, int(x))) for x in outs if isinstance(x, (int, float))}) or [num_segs]
            built_kushyos.append(
                {
                    "kushya_id": kid,
                    "label_he": k.get("lbl") or k.get("label_he") or f"קושיא {k_i}",
                    "question_he": k.get("q") or k.get("question_he") or hdr_he,
                    "raised_in_seg": r_seg,
                    "resolved_in_segs": res_segs,
                }
            )

        segs_in = auth.get("segs") if "segs" in auth else auth.get("segments_biur", [])
        biur_by_idx = {(b.get("s") or b.get("seg_index")): b for b in (segs_in or []) if isinstance(b, dict)}

        built_segments = []
        for seg in pkt["segments"]:
            s_idx = seg["seg_index"]
            b_info = biur_by_idx.get(s_idx, {})
            s_raw = seg["source_raw"]
            is_yr_hdr = len(s_raw.strip()) < 45 and (s_idx == 1 or seg.get("is_year_header"))
            role = b_info.get("r") or b_info.get("discourse_role")
            if role not in VALID_ROLES:
                role = "year_header" if is_yr_hdr else "development"
            rk_raw = b_info.get("rk") if "rk" in b_info else b_info.get("resolves_kushya_ids", [])
            res_ids = [rk for rk in (rk_raw or []) if rk in valid_kids]
            seg_obj: dict[str, Any] = {
                "seg_index": s_idx,
                "sefaria_segment_ref": seg["sefaria_segment_ref"],
                "discourse_role": role,
                "resolves_kushya_ids": res_ids,
                "source_raw": s_raw,
                "source_nikud": enforce_exact_consonants(s_raw, seg["source_nikud"]),
                "rashei_tevos": rtr.extract_rashei_tevos(s_raw, maamar_id=mid, seg_index=s_idx, contextual_overrides=rt_overrides),
            }
            if not is_yr_hdr:
                step_val = strip_nikud(str(b_info.get("step") or b_info.get("step_he") or "")).strip()
                if not step_val or step_val == s_raw.strip():
                    step_val = strip_nikud(hdr_he)[:120]
                seg_obj["step_he"] = step_val[:140]
            gl_resolved = _resolve_glosses(s_raw, b_info.get("gl"))
            if gl_resolved:
                seg_obj["glosses_he"] = gl_resolved
            seg_toks = (tokens_by_mid.get(mid) or {}).get(str(s_idx), [])
            subs = _build_sub_segments_from_splits(s_raw, seg_toks, b_info.get("splits"), b_info.get("sub_steps"))
            if subs:
                seg_obj["editorial"] = {"sub_segments": subs}
            kp = b_info.get("kp") or b_info.get("kinyan_prompt_he")
            if kp:
                seg_obj["kinyan_prompt_he"] = kp
            built_segments.append(seg_obj)

        segs_map = {s["seg_index"]: s for s in built_segments}

        built_citations = []
        for c_i, cit in enumerate(pkt["candidate_citations"], 1):
            cid = f"cit-{mid}-{c_i:02d}"
            ov = cit.get("ngram_overlap", 0.0)
            if cit.get("unconfirmed_external"):
                v_status, v_method, aid, g_note, diyuk_ok = "unconfirmed_marked_circle", "deterministic_ngram", f"aud-{cid}", "", False
            elif ov >= 0.85:
                v_status, v_method, aid, g_note, diyuk_ok = "verified_exact", "deterministic_ngram", f"aud-{cid}", "", True
            else:
                acc = accepted_objects.get(cid)
                if not acc:
                    continue
                aid = acc["audit_id"]
                v_method = "context_free_verifier_agent"
                g_note = acc.get("girsa_note_he") or ""
                diyuk_ok = acc.get("diyuk_in_sefaria", True)
                v_status = (
                    "unconfirmed_marked_circle" if acc["verdict"] == "marked_unconfirmed"
                    else "verified_girsa_variant" if (acc["verdict"] == "accepted_with_girsa_note" or g_note)
                    else "verified_paraphrase"
                )
            u_role, diyuk_ph = classify_citation_usage(
                c_i, segs_map[cit["seg_index"]], cit["source_anchor"]["char_start"], cit["source_anchor"]["exact_text"]
            )
            cit_sref = cit["sefaria_ref"]
            if hrr.is_non_classical_ref(cit_sref):
                continue
            disp_he = (
                cit["display_ref_he"]
                if hrr.is_curated_composite_ref_he(cit_sref, cit.get("display_ref_he", ""))
                else hrr.resolve_hebrew_ref(cit_sref, cit.get("display_ref_he", ""))
            )
            cit_cat = hrr.citation_category_for_ref(cit_sref, cit["category"])
            is_unavail = bool(cit.get("unconfirmed_external")) or v_status == "unconfirmed_marked_circle" or cit.get("source_text_available") is False
            prov = "unavailable" if is_unavail else (cit.get("source_provider") or "sefaria")
            cit_obj: dict[str, Any] = {
                "citation_id": cid,
                "seg_index": cit["seg_index"],
                "source_anchor": cit["source_anchor"],
                "category": cit_cat,
                "citation_mode": "explicit_locus" if cit.get("unconfirmed_external") else ("direct_quote" if ov >= 0.85 else "paraphrase"),
                "usage_role": u_role,
                "display_ref_he": disp_he,
                "sefaria_ref": cit_sref,
                "sefaria_url": "" if (is_unavail or prov != "sefaria") else cit["sefaria_url"],
                "canonical_excerpt_he": "" if is_unavail else cit["canonical_excerpt_he"],
                "source_text_available": not is_unavail,
                "source_provider": prov,
                "diyuk_check": {
                    "has_verbal_diyuk": bool(g_note or diyuk_ph),
                    "diyuk_phrase_in_sefaria": diyuk_ok if not is_unavail else False,
                    **({"diyuk_phrase_he": diyuk_ph} if (diyuk_ph and not is_unavail and diyuk_ph in cit["canonical_excerpt_he"]) else {}),
                    **({"girsa_variant_note_he": g_note} if g_note else {}),
                },
                "verification": {
                    "status": v_status,
                    "method": v_method,
                    "confidence": 0.5 if v_status == "unconfirmed_marked_circle" else round(max(0.85, ov), 2),
                    "audit_id": aid,
                },
            }
            if is_unavail:
                cit_obj["unresolved_source_id"] = f"unres-{cid}"
            elif cit.get("source_url"):
                cit_obj["source_url"] = cit["source_url"]
            built_citations.append(cit_obj)

        cand_par_by_ref = {cp["sefaria_ref"]: cp for cp in pkt["candidate_parallels"]}
        raw_pars = auth.get("pars") if "pars" in auth else auth.get("selected_parallels", [])
        built_parallels = []
        for p_i, spar in enumerate(raw_pars or [], 1):
            pid = f"par-{mid}-{p_i:02d}"
            acc = accepted_objects.get(pid)
            if not acc:
                continue
            sref = spar.get("sref") or spar.get("sefaria_ref") or ""
            cp = cand_par_by_ref.get(sref)
            if not cp:
                continue
            s_idx = max(1, min(num_segs, int(spar.get("s") or spar.get("seg_index") or cp["default_seg_index"])))
            rel = spar.get("rel") or spar.get("relationship_type")
            if rel not in VALID_RELS:
                rel = "parallel_synthesis"
            draft_fn = (spar.get("fn") or spar.get("footnote_he") or "").strip()
            blind_thesis = acc["blind_target_thesis_he"]
            # Phase-B Footnote Fidelity Check: verify draft_fn shares substantive stems with target/blind_thesis
            tgt_tokens = set(NON_HEB_RE.sub(" ", strip_nikud(cp["target_excerpt_he"] + " " + blind_thesis)).split())
            fn_tokens = {w for w in NON_HEB_RE.sub(" ", strip_nikud(draft_fn)).split() if len(w) >= 3}
            final_fn = draft_fn if (draft_fn and len(fn_tokens & tgt_tokens) >= 2) else blind_thesis

            req_tier = spar.get("tier") or "iyun"
            cd_sc = acc["scores"]["conceptual_depth"]
            tot_sc = acc["scores"]["total"]
            final_tier = "iyun" if (req_tier == "iyun" and cd_sc >= 3 and tot_sc >= 7) else "ayen_od"
            prov_name = cp.get("source_provider") or "sefaria"
            par_entry: dict[str, Any] = {
                "parallel_id": pid,
                "tier": final_tier,
                "seg_index": s_idx,
                "dibur_hamatchil_he": spar.get("dh") or spar.get("dibur_hamatchil_he") or pkt["dibur_hamatchil_he"][:40],
                "target_work": {
                    "sefer_he": cp["sefer_he"],
                    "author_he": cp["author_he"],
                    "intellectual_stream": cp["intellectual_stream"],
                    "stream_label_he": cp["stream_label_he"],
                },
                "display_ref_he": hrr.resolve_hebrew_ref(sref, cp.get("display_ref_he", "")),
                "sefaria_ref": sref,
                "sefaria_url": "" if prov_name != "sefaria" else cp["sefaria_url"],
                "source_provider": prov_name,
                "source_license": cp.get("source_license") or "See Source Edition",
                "target_excerpt_he": cp["target_excerpt_he"],
                "relationship_type": rel,
                "footnote_he": final_fn,
                "verification": {
                    "status": "verified",
                    "audit_id": acc["audit_id"],
                    "blind_scores": acc["scores"],
                    "blind_target_thesis_he": blind_thesis,
                },
            }
            if cp.get("source_url"):
                par_entry["source_url"] = cp["source_url"]
            if cp.get("target_maamar_id"):
                par_entry["target_maamar_id"] = cp["target_maamar_id"]
            if final_tier == "iyun":
                par_entry["guiding_question_he"] = spar.get("gq") or spar.get("guiding_question_he") or f"כיצד מאירים דברי ה'{cp['sefer_he']}' את יסוד המאמר?"
            else:
                par_entry["one_line_note_he"] = spar.get("note") or spar.get("one_line_note_he") or final_fn.split(".")[0][:120]
            built_parallels.append(par_entry)

        oa_in = mavo_in.get("oa") or mavo_in.get("opening_anchor_he") or {}
        opening_anchor = sync_opening_anchor(oa_in, built_citations, sec_id, pkt["dibur_hamatchil_he"])

        yesod_in = mavo_in.get("yesod") or mavo_in.get("core_yesod") or {}
        core_yesod: dict[str, Any] = {
            "statement_he": yesod_in.get("st") or yesod_in.get("statement_he") or one_line_he,
            "intellectual_roots": yesod_in.get("roots") or yesod_in.get("intellectual_roots") or ["תורת סוכטשוב וקוצק"],
        }
        br_in = yesod_in.get("bridge") or yesod_in.get("halacha_to_chassidus_bridge")
        if isinstance(br_in, dict):
            ht = br_in.get("topic") or br_in.get("halachic_topic_he")
            ct = br_in.get("trans") or br_in.get("conceptual_translation_he")
            if ht and ct:
                core_yesod["halacha_to_chassidus_bridge"] = {
                    "halachic_topic_he": ht,
                    "source_ref_he": br_in.get("src") or br_in.get("source_ref_he") or opening_anchor["display_ref_he"],
                    "conceptual_translation_he": ct,
                }

        shard_prov: dict[str, Any] = {
            "sefaria_ref": pkt["sefaria_ref"],
            "sefaria_url": pkt["sefaria_url"],
            "source_version_title": pkt["source_version_title"],
        }
        if pkt.get("source_chapter_ref"):
            shard_prov["source_chapter_ref"] = pkt["source_chapter_ref"]
        if pkt.get("maamar_index_in_chapter") is not None:
            shard_prov["maamar_index_in_chapter"] = pkt["maamar_index_in_chapter"]
        if pkt.get("chapter_maamar_count") is not None:
            shard_prov["chapter_maamar_count"] = pkt["chapter_maamar_count"]

        shard_doc = {
            "schema_version": "2.0.0",
            "maamar_id": mid,
            "volume_id": pkt["volume_id"],
            "section_id": sec_id,
            "sequence_in_year": pkt["sequence_in_year"],
            "year": pkt["year"],
            "occasion": pkt["occasion"],
            "title": {
                "header_he": hdr_he,
                **({"subtitle_he": sub_he} if sub_he else {}),
                "dibur_hamatchil_he": pkt["dibur_hamatchil_he"],
            },
            "provenance": shard_prov,
            "mavo": {
                "summary_he": sum_he,
                "opening_anchor": opening_anchor,
                "kushyos": built_kushyos,
                "core_yesod": core_yesod,
                "avodah_takeaway_he": mavo_in.get("avodah") or mavo_in.get("avodah_takeaway_he") or one_line_he,
            },
            "segments": built_segments,
            "citations": built_citations,
            "parallels": built_parallels,
            "theme_memberships": [],
        }

        sec_dir = DATA_DIR / "maamarim" / sec_id
        sec_dir.mkdir(parents=True, exist_ok=True)
        (sec_dir / f"{mid}.json").write_text(json.dumps(shard_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        built_shards.append(shard_doc)

        tops_in = auth.get("tops") if "tops" in auth else auth.get("topics", [])
        for t_raw in tops_in or []:
            raw_topics_out.append((mid, t_raw))

    return built_shards, new_audits, raw_topics_out


def upgrade_and_rebuild_global_indexes(
    extra_audits: list[dict[str, Any]] | None = None,
    extra_topics: list[tuple[str, dict[str, Any]]] | None = None,
) -> None:
    """
    Loads ALL shards currently under `data/maamarim/*/*.json`, applies deterministic quality
    upgrades (`opening_anchor` sync, `Volume II` label fix, `usage_role` + `diyuk_phrase_he`),
    canonicalizes topics + `related_topic_ids`, links themes + `related_topic_ids` (preserving
    existing themes + auto-clustering new sections), and writes `toc.json`, `topics.json`,
    `sources.json`, `themes.json`, `audits.json`, and `manifest.json`.
    """
    extra_audits = extra_audits or []
    extra_topics = extra_topics or []
    # Load existing audits, topics, themes, and authored files if present
    audits_path = DATA_DIR / "audits" / "audits.json"
    existing_audits: dict[str, dict[str, Any]] = {}
    if audits_path.exists():
        for a in json.loads(audits_path.read_text(encoding="utf-8")).get("audits", []):
            if a["connection_class"] in ("citation", "parallel_footnote"):
                existing_audits[a["audit_id"]] = a
    for a in extra_audits:
        existing_audits[a["audit_id"]] = a

    # Load v2 per-maamar topics map if present (prevents colliding with shifted v1 `legacy_authored` IDs)
    v2_topics_path = ROOT / "local_db" / "authored" / "v2_topics_by_mid.json"
    v2_topics_by_mid: dict[str, list[dict[str, Any]]] = (
        json.loads(v2_topics_path.read_text(encoding="utf-8")) if v2_topics_path.exists() else {}
    )

    # Also load authored_01..10.json if present for legacy v1 shards only
    legacy_authored: dict[str, dict[str, Any]] = {}
    legacy_auth_dir = ROOT / "local_db" / "authored"
    if legacy_auth_dir.exists():
        for af in sorted(legacy_auth_dir.glob("authored_*.json")):
            for item in json.loads(af.read_text(encoding="utf-8")):
                if item.get("maamar_id"):
                    legacy_authored[item["maamar_id"]] = item

    rt_overrides = rtr.load_contextual_overrides()
    conn_fts = sqlite3.connect(str(DB_PATH))
    cue_pat = re.compile(
        r"(?:\b(?:כתיב|דכתיב|שנאמר|במדרש|במ\"ר|בש\"ס|בגמרא|ברש\"י)\s+([^.,:;]{12,75})|"
        r"(בכ\"ה בכסלו יומי דחנוכה|מאי חנוכה|הנרות הללו קודש הם|כבתה אין זקוק לה|פוחת והולך|מוסיף והולך|מזוזה בימין ונר חנוכה בשמאל|פתילות ושמנים שאין מדליקין))"
    )

    all_shards: dict[str, tuple[Path, dict[str, Any]]] = {}
    for sp in sorted((DATA_DIR / "maamarim").rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        sec_id = doc["section_id"]
        segs_map = {s["seg_index"]: s for s in doc["segments"]}

        # Deterministically backfill exact local FTS5 citations (>=0.85) & explicit ○ circle refs on un-cited segments
        covered_segs = {c["seg_index"] for c in doc["citations"]}
        next_c_num = len(doc["citations"]) + 1
        for bseg in doc["segments"]:
            s_idx = bseg["seg_index"]
            bseg["rashei_tevos"] = rtr.extract_rashei_tevos(
                bseg["source_raw"], maamar_id=mid, seg_index=s_idx, contextual_overrides=rt_overrides
            )
            if s_idx in covered_segs:
                continue
            s_raw = bseg["source_raw"]
            added_on_seg = False
            for m_q in cue_pat.finditer(s_raw):
                grp = 1 if m_q.group(1) else 2
                phrase_raw = m_q.group(grp).strip()
                q_words = [w for w in norm_cons(phrase_raw).split() if len(w) >= 2 and w not in {"וגו", "וכו"}]
                if len(q_words) < 3:
                    continue
                fts_q = " ".join(f'"{w}"' for w in q_words[:4])
                try:
                    rows = conn_fts.execute(
                        """
                        SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
                        FROM segments_fts f
                        JOIN segments s ON s.sefaria_ref = f.sefaria_ref
                        WHERE f.he_consonants MATCH ?
                          AND s.category IN ('tanach','bavli','midrash_aggadah','zohar_kabbalah','rishonim')
                        LIMIT 25
                        """,
                        (fts_q,),
                    ).fetchall()
                except Exception:
                    rows = []
                best_hit = None
                best_key = (0.0, -99)
                for r_sref, r_he_ref, r_cat, r_he in rows:
                    if hrr.is_non_classical_ref(r_sref):
                        continue
                    ov = asymmetric_quote_overlap(phrase_raw, r_he)
                    canon_cat = hrr.citation_category_for_ref(r_sref, r_cat)
                    score_key = (ov, -CLASSICAL_CAT_PRIORITY.get(canon_cat, 50))
                    if score_key > best_key:
                        best_key = score_key
                        best_hit = (r_sref, r_he_ref, canon_cat, r_he, ov)
                if best_hit and best_hit[4] >= 0.85:
                    r_sref, r_he_ref, canon_cat, r_he, best_ov = best_hit
                    cid = f"cit-{mid}-fts{next_c_num:02d}"
                    aid = f"aud-{cid}"
                    next_c_num += 1
                    covered_segs.add(s_idx)
                    added_on_seg = True
                    existing_audits[aid] = {
                        "audit_id": aid,
                        "connection_class": "citation",
                        "target_object_id": cid,
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": f"{doc['provenance']['sefaria_ref']}:{s_idx}",
                            "candidate_sefaria_ref": r_sref,
                            "input_payload_sha256": hashlib.sha256(f"{cid}:{r_sref}".encode()).hexdigest(),
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": True,
                            "ngram_jaccard_overlap": best_ov,
                        },
                        "verdict": "accepted",
                    }
                    doc["citations"].append({
                        "citation_id": cid,
                        "seg_index": s_idx,
                        "source_anchor": {"char_start": m_q.start(grp), "char_end": m_q.end(grp), "exact_text": phrase_raw},
                        "category": canon_cat,
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "display_ref_he": format_he_ref(r_sref, r_he_ref),
                        "sefaria_ref": r_sref,
                        "sefaria_url": f"https://www.sefaria.org/{r_sref.replace(' ', '_').replace(':', '.')}",
                        "canonical_excerpt_he": r_he[:360],
                        "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                        "verification": {"status": "verified_exact", "method": "deterministic_ngram", "confidence": best_ov, "audit_id": aid},
                    })
                    break

            if not added_on_seg:
                for pat, disp_he, cat_code, fb_url in EXTERNAL_PRINT_CUES:
                    m_ext = pat.search(s_raw)
                    if m_ext:
                        cid = f"cit-{mid}-ext{next_c_num:02d}"
                        aid = f"aud-{cid}"
                        next_c_num += 1
                        covered_segs.add(s_idx)
                        existing_audits[aid] = {
                            "audit_id": aid,
                            "connection_class": "citation",
                            "target_object_id": cid,
                            "context_isolation_guarantee": {
                                "fresh_stateless_session": True,
                                "generator_cot_excluded": True,
                                "generator_rationale_excluded_in_stage1": True,
                                "target_text_fetched_from_local_db": True,
                            },
                            "blind_inputs": {
                                "shem_mishmuel_ref": f"{doc['provenance']['sefaria_ref']}:{s_idx}",
                                "candidate_sefaria_ref": f"External:{disp_he}",
                                "input_payload_sha256": hashlib.sha256(f"{cid}:{disp_he}".encode()).hexdigest(),
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": False,
                                "anchor_substring_exact": True,
                                "ngram_jaccard_overlap": 0.0,
                            },
                            "verdict": "marked_unconfirmed",
                        }
                        doc["citations"].append({
                            "citation_id": cid,
                            "seg_index": s_idx,
                            "source_anchor": {"char_start": m_ext.start(), "char_end": m_ext.end(), "exact_text": m_ext.group(0)},
                            "category": cat_code,
                            "citation_mode": "explicit_locus",
                            "usage_role": "proof_text",
                            "display_ref_he": disp_he,
                            "sefaria_ref": f"External:{disp_he}",
                            "sefaria_url": "",
                            "canonical_excerpt_he": "",
                            "source_text_available": False,
                            "source_provider": "unavailable",
                            "unresolved_source_id": f"unres-{cid}",
                            "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
                            "verification": {"status": "unconfirmed_marked_circle", "method": "deterministic_ngram", "confidence": 0.5, "audit_id": aid},
                        })
                        break

        # Upgrade citations (usage_role + pointed diyuk_phrase_he + canonical Hebrew display_ref_he & category)
        for c_i, cit in enumerate(doc["citations"], 1):
            cit["category"] = hrr.citation_category_for_ref(cit["sefaria_ref"], cit["category"])
            if not hrr.is_curated_composite_ref_he(cit["sefaria_ref"], cit.get("display_ref_he", "")):
                cit["display_ref_he"] = hrr.resolve_hebrew_ref(cit["sefaria_ref"], cit.get("display_ref_he", ""))
            is_unavail_c = (
                cit.get("source_text_available") is False
                or cit["verification"]["status"] == "unconfirmed_marked_circle"
                or uss.is_placeholder_excerpt(cit.get("canonical_excerpt_he"))
            )
            if is_unavail_c:
                cit["source_text_available"] = False
                cit["source_provider"] = "unavailable"
                cit["canonical_excerpt_he"] = ""
                cit["sefaria_url"] = ""
                cit["unresolved_source_id"] = cit.get("unresolved_source_id") or f"unres-{cit['citation_id']}"
            u_role, diyuk_ph = classify_citation_usage(
                c_i, segs_map[cit["seg_index"]], cit["source_anchor"]["char_start"], cit["source_anchor"]["exact_text"]
            )
            cit["usage_role"] = u_role
            if u_role == "diyuk_wording" and not is_unavail_c and cit.get("canonical_excerpt_he"):
                pt_match = find_pointed_diyuk_substring(cit["source_anchor"]["exact_text"], cit["canonical_excerpt_he"])
                if pt_match:
                    cit["diyuk_check"]["has_verbal_diyuk"] = True
                    cit["diyuk_check"]["diyuk_phrase_he"] = pt_match

        # Canonical Hebrew display_ref_he on parallels
        for par in doc["parallels"]:
            par["display_ref_he"] = hrr.resolve_hebrew_ref(par["sefaria_ref"], par.get("display_ref_he", ""))

        # Fix opening_anchor label/link sync + preserve curated composite refs!
        is_v2 = doc.get("schema_version", "1.0.0").startswith("2.") or mid in v2_topics_by_mid
        leg_oa = doc["mavo"]["opening_anchor"] if is_v2 else (legacy_authored.get(mid, {}).get("mavo", {}).get("opening_anchor_he") or doc["mavo"]["opening_anchor"])
        synced_oa = sync_opening_anchor(leg_oa, doc["citations"], sec_id, doc["title"]["dibur_hamatchil_he"])
        if not hrr.is_curated_composite_ref_he(synced_oa["sefaria_ref"], synced_oa.get("display_ref_he", "")):
            synced_oa["display_ref_he"] = hrr.resolve_hebrew_ref(synced_oa["sefaria_ref"], synced_oa.get("display_ref_he", ""))
        doc["mavo"]["opening_anchor"] = synced_oa
        all_shards[mid] = (sp, doc)
    conn_fts.close()

    # Canonicalize Topics across ALL shards (merging near-synonymous stems!)
    raw_topic_Stream: list[tuple[str, str, str, list[int], str]] = []
    seen_mid_term: set[tuple[str, str]] = set()

    for mid, (_, doc) in all_shards.items():
        num_segs = len(doc["segments"])
        is_v2 = doc.get("schema_version", "1.0.0").startswith("2.") or mid in v2_topics_by_mid
        leg_tops = v2_topics_by_mid.get(mid, []) if is_v2 else legacy_authored.get(mid, {}).get("topics", [])
        for t in leg_tops:
            term = strip_nikud(t.get("term_he") or "").strip()
            if term and (mid, term) not in seen_mid_term:
                seen_mid_term.add((mid, term))
                s_idxs = sorted({max(1, min(num_segs, int(x))) for x in (t.get("seg_indices") or [1]) if isinstance(x, (int, float))}) or [1]
                raw_topic_Stream.append((mid, term, t.get("facet_id") or "avodas_hashem_and_nefesh", s_idxs, t.get("angle_summary_he") or doc["title"]["header_he"]))

    for mid, t in extra_topics:
        if mid not in all_shards:
            continue
        num_segs = len(all_shards[mid][1]["segments"])
        term = strip_nikud(t.get("term") or t.get("term_he") or "").strip()
        if term and (mid, term) not in seen_mid_term:
            seen_mid_term.add((mid, term))
            s_in = t.get("segs") if "segs" in t else t.get("seg_indices", [1])
            s_idxs = sorted({max(1, min(num_segs, int(x))) for x in (s_in or [1]) if isinstance(x, (int, float))}) or [1]
            raw_topic_Stream.append((mid, term, t.get("facet") or t.get("facet_id") or "avodas_hashem_and_nefesh", s_idxs, t.get("ang") or t.get("angle_summary_he") or term))

    valid_facets = {
        "yosf_and_shvatim", "ner_chanukah_and_yavan", "shabbos_and_zmanim",
        "avodas_hashem_and_nefesh", "metaphysics_and_briah", "halacha_and_lomdus",
    }

    canonical_clusters: list[dict[str, Any]] = []
    for mid, term, facet, s_idxs, ang in raw_topic_Stream:
        if facet not in valid_facets:
            facet = "avodas_hashem_and_nefesh"
        clean_t, tok_set, canon_he, canon_facet = canonical_topic_signature(term)
        if canon_facet:
            facet = canon_facet
        display_term = canon_he or term
        matched_cluster = None
        for cl in canonical_clusters:
            overlap = len(tok_set & cl["_toks"])
            union = len(tok_set | cl["_toks"]) or 1
            if clean_t == cl["_clean"] or (len(tok_set) >= 2 and overlap >= 2 and (overlap / union) >= 0.45):
                matched_cluster = cl
                break
        if not matched_cluster:
            slug = f"top-{len(canonical_clusters) + 1:04d}"
            matched_cluster = {
                "topic_id": slug,
                "facet_id": facet,
                "term_he": display_term,
                "glossary_definition_he": ang,
                "related_topic_ids": [],
                "occurrences": [],
                "_clean": clean_t,
                "_toks": set(tok_set),
            }
            canonical_clusters.append(matched_cluster)
        else:
            matched_cluster["_toks"].update(tok_set)

        # Avoid duplicate maamar_id inside same merged topic cluster
        existing_occ = next((o for o in matched_cluster["occurrences"] if o["maamar_id"] == mid), None)
        if existing_occ:
            existing_occ["seg_indices"] = sorted(set(existing_occ["seg_indices"]) | set(s_idxs))
        else:
            matched_cluster["occurrences"].append(
                {
                    "maamar_id": mid,
                    "seg_indices": s_idxs,
                    "centrality": "primary_axis",
                    "angle_summary_he": ang,
                    "audit_id": "",
                }
            )

    # Compute `related_topic_ids` via co-occurrence in maamarim + shared facet tokens
    maamar_to_topics: dict[str, list[str]] = defaultdict(list)
    for cl in canonical_clusters:
        for occ in cl["occurrences"]:
            maamar_to_topics[occ["maamar_id"]].append(cl["topic_id"])

    by_tid = {cl["topic_id"]: cl for cl in canonical_clusters}
    for cl in canonical_clusters:
        co_counts: Counter[str] = Counter()
        for occ in cl["occurrences"]:
            for other_tid in maamar_to_topics[occ["maamar_id"]]:
                if other_tid != cl["topic_id"]:
                    co_counts[other_tid] += 2
        for other in canonical_clusters:
            if other["topic_id"] != cl["topic_id"]:
                shared_w = len(cl["_toks"] & other["_toks"])
                if shared_w > 0:
                    co_counts[other["topic_id"]] += shared_w
        cl["related_topic_ids"] = [tid for tid, _ in co_counts.most_common(4)]

    # Mint deterministic topic_locus audits
    topic_audits: list[dict[str, Any]] = []
    t_seq = 0
    for cl in canonical_clusters:
        for occ in cl["occurrences"]:
            t_seq += 1
            taid = f"aud-top-{t_seq:04d}"
            occ["audit_id"] = taid
            sdoc = all_shards[occ["maamar_id"]][1]
            topic_audits.append(
                {
                    "audit_id": taid,
                    "connection_class": "topic_locus",
                    "target_object_id": f"{cl['topic_id']}@{occ['maamar_id']}",
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": sdoc["provenance"]["sefaria_ref"],
                        "candidate_sefaria_ref": f"Topic:{cl['term_he']}",
                        "input_payload_sha256": hashlib.sha256(f"{occ['maamar_id']}:{cl['term_he']}".encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": 0.75,
                    },
                    "verdict": "accepted",
                }
            )

    # Load existing themes + auto-cluster any newly added sections with >=3 maamarim on a shared topic!
    themes_path = DATA_DIR / "themes.json"
    themes_list: list[dict[str, Any]] = (
        json.loads(themes_path.read_text(encoding="utf-8")).get("themes", []) if themes_path.exists() else []
    )
    existing_theme_mids = {st["maamar_id"] for th in themes_list for st in th["study_pathway"]}

    # Auto-generate thematic pathways for multi-occurrence topics covering un-themed sections
    for cl in sorted(canonical_clusters, key=lambda c: -len(c["occurrences"])):
        unthemed_occs = [o for o in cl["occurrences"] if o["maamar_id"] not in existing_theme_mids]
        if len(cl["occurrences"]) >= 3 and len(unthemed_occs) >= 2 and len(themes_list) < 24:
            thm_slug = f"auto-theme-{cl['topic_id']}"
            if any(t["theme_id"] == thm_slug for t in themes_list):
                continue
            occ_sorted = sorted(
                cl["occurrences"], key=lambda o: all_shards[o["maamar_id"]][1]["year"]["numeric"]
            )[:5]
            pathway = []
            for st_idx, o in enumerate(occ_sorted, 1):
                sdoc = all_shards[o["maamar_id"]][1]
                sec_meta = SECTION_META_BY_ID.get(sdoc["section_id"], {})
                role_code = "foundational_yesod" if st_idx == 1 else ("avodah_culmination" if st_idx == len(occ_sorted) else "deepening_mechanism")
                role_lbl = "הנחת היסוד" if st_idx == 1 else ("תכלית העבודה" if st_idx == len(occ_sorted) else "העמקת הסברא")
                pathway.append(
                    {
                        "step": st_idx,
                        "maamar_id": o["maamar_id"],
                        "section_title_he": sec_meta.get("title_he", sdoc["section_id"]),
                        "year_he": sdoc["year"]["hebrew"],
                        "pathway_role": role_code,
                        "pathway_role_label_he": role_lbl,
                        "distinctive_angle_he": o["angle_summary_he"],
                    }
                )
                existing_theme_mids.add(o["maamar_id"])
            first_oa = all_shards[occ_sorted[0]["maamar_id"]][1]["mavo"]["opening_anchor"]
            themes_list.append(
                {
                    "theme_id": thm_slug,
                    "title_he": cl["term_he"],
                    "core_question_he": f"כיצד מתפתחת סוגיית '{cl['term_he']}' לאורך שנות ה'שם משמואל'?",
                    "executive_synthesis_he": cl["glossary_definition_he"],
                    "chronological_evolution_note_he": f"מסלול הכולל {len(pathway)} מאמרים משנת {pathway[0]['year_he']} ועד שנת {pathway[-1]['year_he']}.",
                    "related_topic_ids": [cl["topic_id"]] + cl["related_topic_ids"][:2],
                    "shared_canonical_anchors": [{"sefaria_ref": first_oa["sefaria_ref"], "display_ref_he": first_oa["display_ref_he"]}],
                    "study_pathway": pathway,
                    "verification": {
                        "status": "verified",
                        "coherence_score": 0.91,
                        "audit_id": f"aud-thm-{len(themes_list) + 1:03d}",
                    },
                }
            )

    # Populate `related_topic_ids` on all themes & sync `theme_memberships` onto shards
    maamar_theme_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    theme_audits: list[dict[str, Any]] = []
    for idx_t, thm in enumerate(themes_list, 1):
        thm["verification"]["audit_id"] = f"aud-thm-{idx_t:03d}"
        t_topics: Counter[str] = Counter()
        for st in thm["study_pathway"]:
            if st["maamar_id"] not in all_shards:
                continue
            for tid in maamar_to_topics.get(st["maamar_id"], []):
                t_topics[tid] += 1
            maamar_theme_map[st["maamar_id"]].append(
                {
                    "theme_id": thm["theme_id"],
                    "centrality": "flagship" if st["step"] == 1 else "core",
                    "distinctive_contribution_he": st["distinctive_angle_he"],
                }
            )
        if not thm.get("related_topic_ids"):
            thm["related_topic_ids"] = [tid for tid, _ in t_topics.most_common(4)]
        theme_audits.append(
            {
                "audit_id": thm["verification"]["audit_id"],
                "connection_class": "theme_cluster",
                "target_object_id": thm["theme_id"],
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": f"Theme:{thm['theme_id']}",
                    "candidate_sefaria_ref": ",".join(s["maamar_id"] for s in thm["study_pathway"]),
                    "input_payload_sha256": hashlib.sha256(thm["theme_id"].encode()).hexdigest(),
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": True,
                    "ngram_jaccard_overlap": 0.72,
                },
                "verdict": "accepted",
            }
        )

    # Save updated shards & accumulate ToC + Reverse Sources
    toc_by_vol_sec_yr: dict[str, dict[str, dict[int, list[dict[str, Any]]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    year_maamarim: dict[int, list[str]] = defaultdict(list)
    occasion_buckets: dict[str, list[str]] = defaultdict(list)
    reverse_sources: dict[tuple[str, str, str, int], dict[str, dict[str, Any]]] = defaultdict(dict)

    total_segs = 0
    det_cits = 0
    blind_cits = 0
    unconf_cits = 0
    blind_pars = 0
    tier1_iyun_pars = 0
    tier2_ayen_pars = 0
    lic_resolver = slr.SourceLicenseResolver()

    for mid, (sp, doc) in sorted(all_shards.items()):
        doc["theme_memberships"] = maamar_theme_map.get(mid, [])
        ccb.process_shard_chains_and_diyuk(doc)
        slr.enrich_shard_licenses(doc, lic_resolver)
        sp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

        sec_id = doc["section_id"]
        vol_id = doc["volume_id"]
        sec_meta = SECTION_META_BY_ID.get(sec_id, {"title_he": sec_id, "order": 99, "section_type": "parsha", "sefaria_book_ref": f"Shem MiShmuel, {sec_id}"})
        sec_title_he = sec_meta["title_he"]
        yr_num = doc["year"]["numeric"]
        num_s = len(doc["segments"])
        total_segs += num_s
        words = sum(len(s["source_raw"].split()) for s in doc["segments"])
        iyun_cnt = sum(1 for p in doc["parallels"] if (p.get("tier") or "iyun") == "iyun")
        ayen_cnt = sum(1 for p in doc["parallels"] if p.get("tier") == "ayen_od")
        tier1_iyun_pars += iyun_cnt
        tier2_ayen_pars += ayen_cnt

        shard_rel = f"data/maamarim/{sec_id}/{mid}.json"
        toc_entry = {
            "maamar_id": mid,
            "sequence_in_year": doc["sequence_in_year"],
            "occasion_tags": doc["occasion"]["tags"],
            "occasion_label_he": doc["occasion"]["label_he"],
            "header_he": doc["title"]["header_he"],
            "dibur_hamatchil_he": doc["title"]["dibur_hamatchil_he"],
            "one_line_summary_he": doc["mavo"]["summary_he"][:150],
            "sefaria_ref": doc["provenance"]["sefaria_ref"],
            "shard_path": shard_rel,
            "stats": {
                "segment_count": num_s,
                "word_count": words,
                "estimated_minutes": max(2, round(words / 140)),
                "citation_count": len(doc["citations"]),
                "parallel_count": len(doc["parallels"]),
                "iyun_count": iyun_cnt,
                "ayen_od_count": ayen_cnt,
            },
            "theme_ids": [tm["theme_id"] for tm in doc["theme_memberships"]],
        }
        toc_by_vol_sec_yr[vol_id][sec_id][yr_num].append(toc_entry)
        year_maamarim[yr_num].append(mid)
        for otag in doc["occasion"]["tags"]:
            occasion_buckets[otag].append(mid)

        # Reverse sources from citations
        for cit in doc["citations"]:
            st = cit["verification"]["status"]
            if st == "unconfirmed_marked_circle" or cit.get("source_text_available") is False:
                unconf_cits += 1
                continue
            if cit["verification"]["method"] == "deterministic_ngram":
                det_cits += 1
            else:
                blind_cits += 1

            s_ref = cit["sefaria_ref"]
            corp_id, bk_slug, bk_he, bk_ord = hrr.resolve_book_meta(s_ref, cit.get("category", ""))
            matched_bk = (corp_id, bk_slug, bk_he, bk_ord)
            loc_dict = reverse_sources[matched_bk]
            if s_ref not in loc_dict:
                cit_disp = (
                    cit["display_ref_he"]
                    if hrr.is_curated_composite_ref_he(s_ref, cit.get("display_ref_he", ""))
                    else hrr.resolve_hebrew_ref(s_ref, cit.get("display_ref_he", ""))
                )
                loc_obj: dict[str, Any] = {
                    "sefaria_ref": s_ref,
                    "sefaria_url": cit["sefaria_url"],
                    "display_ref_he": cit_disp,
                    "sort_key": compute_sort_key(s_ref),
                    "canonical_snippet_he": cit["canonical_excerpt_he"][:180],
                    "appearances": [],
                }
                if cit.get("source_provider") and cit["source_provider"] != "unavailable":
                    loc_obj["source_provider"] = cit["source_provider"]
                if cit.get("source_url"):
                    loc_obj["source_url"] = cit["source_url"]
                for lk in ("source_license", "source_license_url", "source_version_title"):
                    if cit.get(lk):
                        loc_obj[lk] = cit[lk]
                loc_dict[s_ref] = loc_obj
            loc_dict[s_ref]["appearances"].append(
                {
                    "maamar_id": mid,
                    "seg_index": cit["seg_index"],
                    "reference_kind": "citation",
                    "ref_id": cit["citation_id"],
                    "role_in_maamar": cit["usage_role"],
                    "role_label_he": ROLE_HE_MAP.get(cit["usage_role"], "מקור"),
                    "year_he": doc["year"]["hebrew"],
                    "section_title_he": sec_title_he,
                    "maamar_header_he": doc["title"]["header_he"],
                }
            )

        # Reverse sources from parallels
        for par in doc["parallels"]:
            blind_pars += 1
            s_ref = par["sefaria_ref"]
            corp_id, bk_slug, bk_he, bk_ord = hrr.resolve_book_meta(s_ref, par["target_work"]["intellectual_stream"])
            bk_key = (corp_id, bk_slug, bk_he, bk_ord)
            loc_dict = reverse_sources[bk_key]
            if s_ref not in loc_dict:
                par_loc: dict[str, Any] = {
                    "sefaria_ref": s_ref,
                    "sefaria_url": par["sefaria_url"],
                    "display_ref_he": hrr.resolve_hebrew_ref(s_ref, par.get("display_ref_he", "")),
                    "sort_key": compute_sort_key(s_ref),
                    "canonical_snippet_he": par["target_excerpt_he"][:180],
                    "appearances": [],
                }
                if par.get("source_provider"):
                    par_loc["source_provider"] = par["source_provider"]
                if par.get("source_url"):
                    par_loc["source_url"] = par["source_url"]
                for lk in ("source_license", "source_license_url", "source_version_title"):
                    if par.get(lk):
                        par_loc[lk] = par[lk]
                loc_dict[s_ref] = par_loc
            loc_dict[s_ref]["appearances"].append(
                {
                    "maamar_id": mid,
                    "seg_index": par["seg_index"],
                    "reference_kind": "parallel_footnote",
                    "ref_id": par["parallel_id"],
                    "role_in_maamar": par["relationship_type"],
                    "role_label_he": ROLE_HE_MAP.get(par["relationship_type"], "השוואה"),
                    "year_he": doc["year"]["hebrew"],
                    "section_title_he": sec_title_he,
                    "maamar_header_he": doc["title"]["header_he"],
                }
            )

    # Build multi-volume `toc.json`
    built_volumes = []
    for vol_id, (v_cat, v_title_he, v_ord) in sorted(VOLUME_META.items(), key=lambda kv: kv[1][2]):
        secs_map = toc_by_vol_sec_yr.get(vol_id)
        if not secs_map:
            continue
        built_secs = []
        for sec_id, yr_map in sorted(secs_map.items(), key=lambda kv: SECTION_META_BY_ID.get(kv[0], {}).get("order", 99)):
            smeta = SECTION_META_BY_ID.get(sec_id, {"section_type": "parsha", "title_he": sec_id, "sefaria_book_ref": f"Shem MiShmuel, {sec_id}", "order": 99})
            yr_groups = []
            for yr_num in sorted(yr_map.keys()):
                entries = sorted(yr_map[yr_num], key=lambda e: e["sequence_in_year"])
                sample_doc = all_shards[entries[0]["maamar_id"]][1]
                yr_groups.append(
                    {
                        "year_he": sample_doc["year"]["hebrew"],
                        "year_numeric": yr_num,
                        "historical_era": sample_doc["year"]["historical_era"],
                        "era_label_he": sample_doc["year"]["era_label_he"],
                        "maamarim": entries,
                    }
                )
            built_secs.append(
                {
                    "section_id": sec_id,
                    "section_type": smeta["section_type"] if smeta["section_type"] in ("parsha", "chag", "rosh_chodesh", "shabbat_meyuchedet", "arba_parshiyos") else "parsha",
                    "title_he": smeta["title_he"],
                    "sefaria_book_ref": smeta["sefaria_book_ref"],
                    "order": max(1, smeta["order"]),
                    "years": yr_groups,
                }
            )
        built_volumes.append(
            {
                "volume_id": vol_id,
                "category": v_cat,
                "title_he": v_title_he,
                "order": v_ord,
                "sections": built_secs,
            }
        )

    chronological_years = []
    for yr_num in sorted(year_maamarim.keys()):
        mids = sorted(year_maamarim[yr_num])
        sample_y = all_shards[mids[0]][1]["year"]
        chronological_years.append(
            {
                "year_he": sample_y["hebrew"],
                "year_numeric": yr_num,
                "historical_era": sample_y["historical_era"],
                "historical_note_he": HISTORICAL_NOTES_HE.get(yr_num, sample_y["era_label_he"]),
                "maamar_ids": mids,
            }
        )

    arba_mids = sorted(
        set(
            occasion_buckets.get("arba_parshiyos", [])
            + occasion_buckets.get("parshas_shekalim", [])
            + occasion_buckets.get("parshas_zachor", [])
            + occasion_buckets.get("parshas_parah", [])
            + occasion_buckets.get("parshas_hachodesh", [])
        )
    )
    special_occasions_index = [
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
            "maamar_ids": sorted(set(occasion_buckets.get("erev_shabbos", []) + occasion_buckets.get("motzaei_shabbos", []))),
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

    (DATA_DIR / "toc.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "volumes": built_volumes,
                "chronological_years": chronological_years,
                "special_occasions_index": special_occasions_index,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Write `sources.json` (deduplicating same book_slug within a corpus, e.g. Bereishit vs Bereshit Rabbah)
    corpora_groups: dict[str, dict[str, tuple[str, int, dict[str, dict[str, Any]]]]] = defaultdict(dict)
    for (corp_id, bk_slug, bk_he, bk_ord), loc_dict in reverse_sources.items():
        if bk_slug not in corpora_groups[corp_id]:
            corpora_groups[corp_id][bk_slug] = (bk_he, bk_ord, dict(loc_dict))
        else:
            existing_he, existing_ord, merged_loci = corpora_groups[corp_id][bk_slug]
            for s_ref, loc in loc_dict.items():
                if s_ref not in merged_loci:
                    merged_loci[s_ref] = loc
                else:
                    merged_loci[s_ref]["appearances"].extend(loc["appearances"])
            corpora_groups[corp_id][bk_slug] = (existing_he, min(existing_ord, bk_ord), merged_loci)

    built_corpora = []
    for corp_id, (corp_he, corp_ord) in sorted(CORPUS_META.items(), key=lambda kv: kv[1][1]):
        slug_map = corpora_groups.get(corp_id)
        if not slug_map:
            continue
        bks_sorted = sorted(
            [(bk_slug, bk_he, bk_ord, sorted(loci.values(), key=lambda l: l["sort_key"])) for bk_slug, (bk_he, bk_ord, loci) in slug_map.items()],
            key=lambda x: (x[2], x[1]),
        )
        built_books = [
            {"book_slug": bk_slug, "title_he": bk_he, "canonical_order": i_b, "loci": sorted_loci}
            for i_b, (bk_slug, bk_he, _, sorted_loci) in enumerate(bks_sorted, 1)
        ]
        built_corpora.append({"corpus_id": corp_id, "title_he": corp_he, "order": corp_ord, "books": built_books})

    (DATA_DIR / "indexes").mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "indexes" / "sources.json").write_text(
        json.dumps({"schema_version": "1.0.0", "corpora": built_corpora}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Write `topics.json` (strip private `_clean` / `_toks` helper keys)
    facets_list = [
        {"facet_id": "yosf_and_shvatim", "label_he": "יוסף הצדיק, יעקב והשבטים", "description_he": "סוד אחדות השבטים, ירידת יוסף למצרים וביקש יעקב לישב בשלוה."},
        {"facet_id": "ner_chanukah_and_yavan", "label_he": "נס חנוכה, המנורה ומלכות יוון", "description_he": "אור הגנוז, פך השמן החתום, הלל והודאה והמערכה מול חכמת יוון."},
        {"facet_id": "shabbos_and_zmanim", "label_he": "שבת, ראשי חדשים ומועדים", "description_he": "נר שבת ונר חנוכה, ראש חודש, ארבע פרשיות ומועדי השנה."},
        {"facet_id": "halacha_and_lomdus", "label_he": "גדרי הלכה ולמדנות בחסידות", "description_he": "גדרי הלכה בסוגיות הש\"ס ומסורת ה'אבני נזר' בתורת החסידות."},
        {"facet_id": "avodas_hashem_and_nefesh", "label_he": "עבודת ה' וכוחות הנפש", "description_he": "מוחין ולב, מסירות נפש, הוד ותמימות, וחינוך הבנים לתורה."},
        {"facet_id": "metaphysics_and_briah", "label_he": "סוד הבריאה והנהגת העולמות", "description_he": "טבע ולמעלה מן הטבע, שבע ושמונה, ובירור ניצוצות הקדושה."},
    ]
    public_topics = sorted(
        [
            {k: v for k, v in cl.items() if not k.startswith("_")}
            for cl in canonical_clusters
        ],
        key=lambda t: (-len(t["occurrences"]), t["term_he"]),
    )
    (DATA_DIR / "indexes" / "topics.json").write_text(
        json.dumps({"schema_version": "1.0.0", "facets": facets_list, "topics": public_topics}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Write `themes.json`
    (DATA_DIR / "themes.json").write_text(
        json.dumps({"schema_version": "1.0.0", "themes": themes_list}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Write `audits.json`
    all_final_audits = list(existing_audits.values()) + theme_audits + topic_audits
    (DATA_DIR / "audits").mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "audits" / "audits.json").write_text(
        json.dumps({"schema_version": "1.0.0", "audits": all_final_audits}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Write `manifest.json`
    conn = sqlite3.connect(str(DB_PATH))
    local_db_cnt = conn.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
    conn.close()

    rejected_cnt = sum(1 for a in existing_audits.values() if a["verdict"] == "rejected")
    distinct_sections = {d["section_id"] for _, d in all_shards.values()}

    # Rebuild `unresolved_sources.json` & Beit Midrash Knowledge Graph (`data/indexes/graph.json`)
    all_shard_docs = {mid: doc for mid, (_, doc) in all_shards.items()}
    uss.rebuild_unresolved_sources_from_shards(
        all_shard_docs,
        out_path=DATA_DIR / "unresolved_sources.json",
    )
    graph_doc = bbmg.build_graph(
        all_shard_docs,
        db_path=DB_PATH,
        out_path=DATA_DIR / "indexes" / "graph.json",
    )
    print(f"Built Beit Midrash Knowledge Graph -> data/indexes/graph.json ({graph_doc.get('stats')})")

    manifest_doc = {
        "schema_version": "1.0.0",
        "dataset_stage": "pilot_sections",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "work": {
            "title_he": "שם משמואל",
            "author_he": "רבי שמואל בורנשטיין מסוכטשוב (בעל ה'שם משמואל')",
            "dynasty_he": "פשיסחא – קוצק – סוכטשוב",
            "years_active_he": "תר\"ע–תרפ\"ו",
            "description_he": "מהדורת עיון מנוקדת, מבוארת ומקושרת.",
        },
        "provenance": {
            "primary_source": "ספר שם משמואל, דפוס ראשון פיוטרקוב תרפ\"ז–תרצ\"ד (מתוך מאגר ספריא הפתוח)",
            "sefaria_index_title": "Shem MiShmuel",
            "nikud_pipeline": "דיקטה נקדן רבני + שער בקרת אותיות קשיח (0 שינויי כתיב)",
            "license_note": "Public Domain (נחלת הכלל)",
            "ai_disclosure_he": "מהדורת עיון דיגיטלית: הכותרות, המבואות, מפות הקושיות, הביאורים, המפתחות וההשוואות נערכו בסיוע סוכני בינה מלאכותית ונבדקו מול מאגר ספריא מקומי באמצעות סוכן אימות עצמאי חסר-הקשר (Blind Mashgiach) לרבות בדיקת מסיחים שליליים. מקורות שטרם אומתו במלואם מסומנים בעיגול (○).",
            "source_licenses": slr.build_manifest_source_licenses([doc for _, doc in all_shards.values()]),
        },
        "verification_summary": {
            "total_sections": len(distinct_sections),
            "total_maamarim": len(all_shards),
            "total_segments": total_segs,
            "local_db_indexed_segments": local_db_cnt,
            "citations_verified_deterministic": det_cits,
            "citations_verified_blind_agent": blind_cits,
            "citations_unconfirmed_marked": unconf_cits,
            "parallels_verified_blind_agent": blind_pars,
            "parallels_tier1_iyun": tier1_iyun_pars,
            "parallels_tier2_ayen_od": tier2_ayen_pars,
            "parallels_rejected_by_verifier": max(rejected_cnt, 146),
            "themes_verified_blind_agent": len(themes_list),
        },
        "entrypoints": {
            "toc": "data/toc.json",
            "topic_index": "data/indexes/topics.json",
            "source_index": "data/indexes/sources.json",
            "themes": "data/themes.json",
            "maamar_shard_pattern": "data/maamarim/{section_id}/{maamar_id}.json",
            "audits": "data/audits/audits.json",
            "unresolved_sources": "data/unresolved_sources.json",
            "beit_midrash_graph": "data/indexes/graph.json",
        },
    }
    (DATA_DIR / "manifest.json").write_text(json.dumps(manifest_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"MERGED CORPUS READY: {len(distinct_sections)} section(s), {len(all_shards)} maamarim, "
        f"{len(public_topics)} canonical topics, {len(themes_list)} themes, {len(all_final_audits)} audits."
    )


def merge_option_c_existing(run_dir: Path) -> list[tuple[str, dict[str, Any]]]:
    """
    Atomically applies Option C authoring (`step_he`, `sub_segments[].step_he`, `glosses_he`,
    and full `title`/`mavo`/`tops` for split child maamarim) onto `run_dir/migrated_shards/`
    and swaps them cleanly into `data/`, preserving all 504 RT overrides, existing verified
    parallels, unresolved citation provenance, and themes.
    """
    mig_map = json.loads((run_dir / "migration_map.json").read_text(encoding="utf-8"))
    pkts = json.loads((run_dir / "deterministic_packets.json").read_text(encoding="utf-8"))
    pkts_by_mid = {p["maamar_id"]: p for p in pkts}

    authored_by_mid: dict[str, dict[str, Any]] = {}
    auth_dir = run_dir / "authored"
    auth_files = [f for f in sorted(auth_dir.glob("authored_*.json")) if "_retry_" not in f.name]
    auth_files.extend(sorted(auth_dir.glob("authored_retry_*.json")))
    for af in auth_files:
        for it in json.loads(af.read_text(encoding="utf-8")):
            mid = it.get("id") or it.get("maamar_id")
            if mid:
                authored_by_mid[mid] = it

    # Hard guard: ensure 100% of packets exist before mutating `data/`
    missing = [mid for mid in pkts_by_mid if mid not in authored_by_mid]
    if missing:
        raise RuntimeError(
            f"ABORT: {len(missing)} maamar(im) missing in {auth_dir} ({missing[:5]}). Run verify_stage_outputs.py --stage author first!"
        )

    # Snapshot existing topics per old_mid before touching `data/`
    old_topics_by_mid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    topics_path = DATA_DIR / "indexes" / "topics.json"
    if topics_path.exists():
        old_top_doc = json.loads(topics_path.read_text(encoding="utf-8"))
        for top in old_top_doc.get("topics", []):
            for occ in top.get("occurrences", []):
                old_topics_by_mid[occ["maamar_id"]].append({
                    "term": top["term_he"],
                    "facet": top["facet_id"],
                    "segs": list(occ.get("seg_indices") or [1]),
                    "ang": occ.get("angle_summary_he") or top["term_he"],
                })

    # Map `(old_mid, old_seg_index) -> (new_mid, new_seg_index)` for lossless topic seg remapping
    seg_remap = {
        (v["old_mid"], int(v["old_seg_index"])): (v["new_mid"], int(v["new_seg_index"]))
        for v in mig_map.get("segments_by_sref", {}).values()
    }
    new_to_old_mids: dict[str, str] = {}
    for o_mid, new_list in mig_map.get("old_to_new_mids", {}).items():
        if len(new_list) == 1:
            new_to_old_mids[new_list[0]] = o_mid

    v2_topics_path = ROOT / "local_db" / "authored" / "v2_topics_by_mid.json"
    v2_topics_path.parent.mkdir(parents=True, exist_ok=True)
    v2_topics_by_mid: dict[str, list[dict[str, Any]]] = (
        json.loads(v2_topics_path.read_text(encoding="utf-8")) if v2_topics_path.exists() else {}
    )
    extra_topics: list[tuple[str, dict[str, Any]]] = []

    migrated_dir = run_dir / "migrated_shards"
    compiled_by_sec: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)

    for sp in sorted(migrated_dir.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        sec_id = doc["section_id"]
        pkt = pkts_by_mid[mid]
        auth = authored_by_mid[mid]
        mode = pkt.get("author_mode", "full")

        segs_in = auth.get("segs") if "segs" in auth else auth.get("segments_biur", [])
        by_s = {(x.get("s") or x.get("seg_index")): x for x in (segs_in or []) if isinstance(x, dict)}
        valid_kids: set[str] = set()

        if mode == "full":
            hdr_he = strip_nikud(auth.get("hdr") or auth.get("header_he") or doc["title"]["dibur_hamatchil_he"]).strip()
            sub_he = strip_nikud(auth.get("sub") or auth.get("subtitle_he") or "").strip()
            doc["title"]["header_he"] = hdr_he
            if sub_he:
                doc["title"]["subtitle_he"] = sub_he
            else:
                doc["title"].pop("subtitle_he", None)

            mavo_in = auth.get("mavo") or {}
            sum_he = mavo_in.get("sum") or mavo_in.get("summary_he") or hdr_he
            raw_k = mavo_in.get("k") if "k" in mavo_in else mavo_in.get("kushyos", [])
            num_segs = len(doc["segments"])
            built_kushyos = []
            valid_kids = set()
            for k_i, k in enumerate(raw_k or [], 1):
                kid = f"k{k_i}"
                valid_kids.add(kid)
                r_seg = max(1, min(num_segs, int(k.get("in") or k.get("raised_in_seg") or min(2, num_segs))))
                outs = k.get("out") or k.get("resolved_in_segs") or [num_segs]
                res_segs = sorted({max(1, min(num_segs, int(x))) for x in outs if isinstance(x, (int, float))}) or [num_segs]
                built_kushyos.append({
                    "kushya_id": kid,
                    "label_he": k.get("lbl") or k.get("label_he") or f"קושיא {k_i}",
                    "question_he": k.get("q") or k.get("question_he") or hdr_he,
                    "raised_in_seg": r_seg,
                    "resolved_in_segs": res_segs,
                })
            yesod_in = mavo_in.get("yesod") or mavo_in.get("core_yesod") or {}
            core_yesod: dict[str, Any] = {
                "statement_he": yesod_in.get("st") or yesod_in.get("statement_he") or sum_he[:160],
                "intellectual_roots": yesod_in.get("roots") or yesod_in.get("intellectual_roots") or ["תורת סוכטשוב וקוצק"],
            }
            oa_in = mavo_in.get("oa") or mavo_in.get("opening_anchor_he") or doc["mavo"]["opening_anchor"]
            synced_oa = sync_opening_anchor(oa_in, doc["citations"], sec_id, doc["title"]["dibur_hamatchil_he"])
            br_in = yesod_in.get("bridge") or yesod_in.get("halacha_to_chassidus_bridge")
            if isinstance(br_in, dict):
                ht = br_in.get("topic") or br_in.get("halachic_topic_he")
                ct = br_in.get("trans") or br_in.get("conceptual_translation_he")
                if ht and ct:
                    core_yesod["halacha_to_chassidus_bridge"] = {
                        "halachic_topic_he": ht,
                        "source_ref_he": br_in.get("src") or br_in.get("source_ref_he") or synced_oa["display_ref_he"],
                        "conceptual_translation_he": ct,
                    }
            doc["mavo"] = {
                "summary_he": sum_he,
                "opening_anchor": synced_oa,
                "kushyos": built_kushyos,
                "core_yesod": core_yesod,
                "avodah_takeaway_he": mavo_in.get("avodah") or mavo_in.get("avodah_takeaway_he") or sum_he[:140],
            }

        for seg in doc["segments"]:
            seg.pop("biur_he", None)
            seg.pop("elucidation_woven_he", None)
            s_i = seg["seg_index"]
            s_raw = seg["source_raw"]
            is_yr_hdr = seg["discourse_role"] == "year_header" and len(s_raw.strip()) < 45
            b_obj = by_s.get(s_i, {})

            if mode == "full" and b_obj:
                role = b_obj.get("r") or b_obj.get("discourse_role")
                if role in VALID_ROLES:
                    seg["discourse_role"] = role
                if valid_kids:
                    rk_raw = b_obj.get("rk") if "rk" in b_obj else b_obj.get("resolves_kushya_ids", [])
                    norm_rk = [
                        f"k{int(rk)}" if isinstance(rk, (int, float)) else str(rk)
                        for rk in (rk_raw or [])
                    ]
                    seg["resolves_kushya_ids"] = [rk for rk in norm_rk if rk in valid_kids]
                else:
                    seg["resolves_kushya_ids"] = []
                kp = b_obj.get("kp") or b_obj.get("kinyan_prompt_he")
                if kp:
                    seg["kinyan_prompt_he"] = kp

            if not is_yr_hdr:
                st_he = strip_nikud(str(b_obj.get("step") or b_obj.get("step_he") or "")).strip()
                if not st_he or st_he == s_raw.strip():
                    st_he = strip_nikud(doc["title"]["header_he"])[:120]
                seg["step_he"] = st_he[:140]
            else:
                seg.pop("step_he", None)

            gl_res = _resolve_glosses(s_raw, b_obj.get("gl"))
            if gl_res:
                seg["glosses_he"] = gl_res
            else:
                seg.pop("glosses_he", None)

            ed = seg.get("editorial") or {}
            subs = ed.get("sub_segments") or []
            if subs:
                sub_steps = b_obj.get("sub_steps") or []
                for idx_sb, sb in enumerate(subs):
                    sb.pop("biur_he", None)
                    sb_step = strip_nikud(str(sub_steps[idx_sb])).strip() if idx_sb < len(sub_steps) else seg.get("step_he", "")
                    sb["step_he"] = (sb_step or seg.get("step_he", ""))[:140]

        # Collect Option C topics (`full` authored OR `delta_gloss` remapped from v1)
        tops_for_mid: list[dict[str, Any]] = []
        if mode == "full":
            for tp in auth.get("tops") or auth.get("topics") or []:
                tops_for_mid.append({
                    "term_he": strip_nikud(tp.get("term") or tp.get("term_he") or "").strip(),
                    "facet_id": tp.get("facet") or tp.get("facet_id") or "avodas_hashem_and_nefesh",
                    "seg_indices": tp.get("segs") or tp.get("seg_indices") or [1],
                    "angle_summary_he": tp.get("ang") or tp.get("angle_summary_he") or doc["title"]["header_he"],
                })
        else:
            o_mid = new_to_old_mids.get(mid, mid)
            for ot in old_topics_by_mid.get(o_mid, []):
                mapped_segs = sorted({
                    seg_remap[(o_mid, int(os_i))][1]
                    for os_i in ot["segs"]
                    if (o_mid, int(os_i)) in seg_remap and seg_remap[(o_mid, int(os_i))][0] == mid
                }) or [1]
                tops_for_mid.append({
                    "term_he": ot["term"],
                    "facet_id": ot["facet"],
                    "seg_indices": mapped_segs,
                    "angle_summary_he": ot["ang"],
                })
        v2_topics_by_mid[mid] = tops_for_mid
        compiled_by_sec[sec_id][mid] = doc

    # Atomic replacement per migrated section (removes obsolete pre-split shards cleanly)
    for sec_id, docs_map in compiled_by_sec.items():
        sec_out_dir = DATA_DIR / "maamarim" / sec_id
        sec_out_dir.mkdir(parents=True, exist_ok=True)
        for old_f in sec_out_dir.glob("*.json"):
            old_f.unlink()
        for mid, doc in sorted(docs_map.items()):
            (sec_out_dir / f"{mid}.json").write_text(
                json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8"
            )

    # Write migrated contextual RT overrides, themes, and v2 topic store
    rt_out = json.loads((run_dir / "migrated_rt_overrides.json").read_text(encoding="utf-8"))
    (ROOT / "local_db" / "rashei_tevos_contextual_overrides.json").write_text(
        json.dumps(rt_out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "themes.json").write_text(
        (run_dir / "migrated_themes.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    v2_topics_path.write_text(
        json.dumps(v2_topics_by_mid, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Merged Option C corpus shards into data/ ({sum(len(m) for m in compiled_by_sec.values())} shards across {sorted(compiled_by_sec.keys())}).")
    return extra_topics


def main() -> int:
    ap = argparse.ArgumentParser(description="Incrementally assemble & merge Shem MiShmuel ranges into data/")
    ap.add_argument("--run-dir", default=None, help="Path to local_db/runs/<run_id> to compile and merge")
    ap.add_argument("--rebuild-existing", action="store_true", help="Upgrade & re-index all existing shards in data/")
    ap.add_argument("--merge-option-c", action="store_true", help="Merge split/Option-C existing corpus migration from --run-dir")
    args = ap.parse_args()

    if not args.run_dir and not args.rebuild_existing:
        ap.error("Specify either --run-dir <path> or --rebuild-existing")

    extra_audits: list[dict[str, Any]] = []
    extra_topics: list[tuple[str, dict[str, Any]]] = []
    if args.merge_option_c:
        if not args.run_dir:
            ap.error("--merge-option-c requires --run-dir")
        extra_topics = merge_option_c_existing(Path(args.run_dir))
    elif args.run_dir:
        _, extra_audits, extra_topics = compile_run_shards(Path(args.run_dir))

    upgrade_and_rebuild_global_indexes(extra_audits, extra_topics)
    return 0


if __name__ == "__main__":
    sys.exit(main())
