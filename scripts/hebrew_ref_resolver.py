#!/usr/bin/env python3
"""
Zero-Token Hebrew Reference Resolver & Non-Classical Work Filter for Shem MiShmuel.

Deterministically resolves any Sefaria English reference into complete, idiomatic
Rabbinic Hebrew hierarchy (`display_ref_he`) using:
  1. Cached local Sefaria payloads (`local_db/sefaria.sqlite` `seg_he_refs`,
     `local_db/sefaria_raw/*_links.json` `sourceHeRef`, `corpus/*.json` `heRef` /
     `heSectionRef`, `cocitations/*.json`, and `index_*.json` recursive `schema.nodes`).
  2. Complete canonical Hebrew tables for Tanakh, Bavli, Yerushalmi, Mishnah/Tosefta,
     Midrashim, Zohar, all 83 sections of Rambam's Mishneh Torah, Tur, Shulchan Arukh,
     Rishonim/Commentators, Maharal, Kabbalah, and Chassidus (+ 54 Torah Parshiyot
     and Moadim sub-nodes).

Never silently deletes `[A-Za-z]+`; raises `ValueError` (or returns explicit error in
validation mode) if any reference cannot be resolved completely into Hebrew.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "local_db" / "sefaria_raw"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

ASCII_ALPHA_RE = re.compile(r"[A-Za-z]")
DOUBLE_SPACE_RE = re.compile(r"\s{2,}")
HEB_CHAR_RE = re.compile(r"[\u05D0-\u05EA]")
HTML_RE = re.compile(r"<[^>]+>")

EXTERNAL_REF_PREFIXES: tuple[str, ...] = (
    "External:",
    "Wikisource:",
    "JewishBooks:",
    "Dicta:",
    "Otzaria:",
    "HebrewBooks:",
    "Curated:",
)


def strip_external_ref_prefix(sefaria_ref: str) -> tuple[str | None, str]:
    """Return `(provider_prefix, inner_hebrew_ref)` if `sefaria_ref` uses an external provider tag."""
    s = (sefaria_ref or "").strip()
    for pref in EXTERNAL_REF_PREFIXES:
        if s.startswith(pref):
            return pref[:-1], s[len(pref):].strip()
    return None, s

# Modern / academic / duplicate English editions excluded from classical citation grounding
NON_CLASSICAL_BLACKLIST: tuple[str, ...] = (
    "sermons unto my people",
    "moreh nevukhei hazeman",
    "ein yaakov (glick edition)",
    "glick edition",
    "ceremony and celebration",
    "the great partnership",
    "not in god's name",
    "lessons in leadership",
    "to heal a fractured world",
    "radical then, radical now",
    "what is the talmud",
    "introductions to amoraic literature",
    "introductions to tanaitic literature",
    "learning to read midrash",
    "pur hu hagoral",
    "dirshuni",
    "justice in the jewish state",
    "ruth rabbah (lerner)",
    "sources and references on ",
    "notes by rabbi yehoshua hartman",
    "talks of yeshayahu leibowitz",
    "peninei halakhah",
    "reggio on torah",
)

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
    "shem_mishmuel": ("שם משמואל (מקבילות פנימיות)", 11),
}

EXACT_REF_OVERRIDES: dict[str, str] = {
    "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving": "תפילת על הנסים לחנוכה",
    "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving, Al HaNissim": "תפילת על הנסים לחנוכה (נוסח אשכנז)",
    "Siddur Ashkenaz, Festivals, Chanukah, Candle Lighting, Ma'oz Tzur": "סידור אשכנז, חנוכה, פיוט מעוז צור",
    "Siddur Ashkenaz, Festivals, Chanukah, Candle Lighting, Hanerot Halalu": "סידור אשכנז, חנוכה, הנרות הללו",
    "Siddur Ashkenaz, Festivals, Hallel": "סידור אשכנז, הלל",
    "Siddur Sefard, Chanukah, Ma'oz Tzur": "סידור ספרד, חנוכה, מעוז צור",
    "Siddur Sefard, Chanukah, Hanerot Halalu": "סידור ספרד, חנוכה, הנרות הללו",
    "Maoz Tzur": "פיוט מעוז צור",
    "Avodat Yisrael, Sefer Bereshit, Teachings on Chanukah 1": "עבודת ישראל, ספר בראשית, דרושים לחנוכה א׳",
    "Beit Yaakov on Torah, Vayeshev 10:1-10": "בית יעקב על התורה, פרשת וישב י׳:א׳–י׳",
    "Bnei Yissaschar, Kislev and Tevet 3:14:1": "בני יששכר, מאמרי חדשי כסלו וטבת ג׳:י״ד:א׳",
    "Bnei Yissaschar, Kislev and Tevet 4:88:8": "בני יששכר, מאמרי חדשי כסלו וטבת ד׳:פ״ח:ח׳",
    "Bnei Yissaschar, Kislev and Tevet 4:94:1": "בני יששכר, מאמרי חדשי כסלו וטבת ד׳:צ״ד:א׳",
    "Maor VaShemesh, Miketz 11": "מאור ושמש, פרשת מקץ י״א",
    "Ner Mitzvah, Volume I 17": "נר מצוה, חלק א׳ י״ז",
    "Parashat Derakhim 1:48": "פרשת דרכים, דרוש א׳:מ״ח",
    "Peri Tzadik, Chanukah 16:1": "פרי צדיק, חנוכה ט״ז:א׳",
    "Sefat Emet, Genesis, For Chanuka 6:6": "שפת אמת, בראשית, לחנוכה ו׳:ו׳",
    "Sefat Emet, Genesis, For Chanuka 28:9": "שפת אמת, בראשית, לחנוכה כ״ח:ט׳",
    "Sefer HaIkkarim, Maamar 4:26:10": "ספר העקרים, מאמר ד׳:כ״ו:י׳",
    "Yismach Moshe, Vayeshev 9:5": "ישמח משה, פרשת וישב ט׳:ה׳",
}

BAVLI_TRACTATES_HE: dict[str, str] = {
    "Berakhot": "ברכות",
    "Shabbat": "שבת",
    "Eruvin": "עירובין",
    "Pesachim": "פסחים",
    "Shekalim": "שקלים",
    "Yoma": "יומא",
    "Sukkah": "סוכה",
    "Beitzah": "ביצה",
    "Rosh Hashanah": "ראש השנה",
    "Taanit": "תענית",
    "Megillah": "מגילה",
    "Moed Katan": "מועד קטן",
    "Chagigah": "חגיגה",
    "Yevamot": "יבמות",
    "Ketubot": "כתובות",
    "Nedarim": "נדרים",
    "Nazir": "נזיר",
    "Sotah": "סוטה",
    "Gittin": "גיטין",
    "Kiddushin": "קידושין",
    "Bava Kamma": "בבא קמא",
    "Bava Metzia": "בבא מציעא",
    "Bava Batra": "בבא בתרא",
    "Sanhedrin": "סנהדרין",
    "Makkot": "מכות",
    "Shevuot": "שבועות",
    "Avodah Zarah": "עבודה זרה",
    "Horayot": "הוריות",
    "Zevachim": "זבחים",
    "Menachot": "מנחות",
    "Chullin": "חולין",
    "Bekhorot": "בכורות",
    "Arakhin": "ערכין",
    "Temurah": "תמורה",
    "Keritot": "כריתות",
    "Meilah": "מעילה",
    "Tamid": "תמיד",
    "Niddah": "נדה",
}

TANACH_BOOKS_HE: dict[str, tuple[str, int]] = {
    "Genesis": ("בראשית", 1),
    "Exodus": ("שמות", 2),
    "Leviticus": ("ויקרא", 3),
    "Numbers": ("במדבר", 4),
    "Deuteronomy": ("דברים", 5),
    "Joshua": ("יהושע", 6),
    "Judges": ("שופטים", 7),
    "I Samuel": ("שמואל א", 8),
    "1 Samuel": ("שמואל א", 8),
    "II Samuel": ("שמואל ב", 9),
    "2 Samuel": ("שמואל ב", 9),
    "I Kings": ("מלכים א", 10),
    "1 Kings": ("מלכים א", 10),
    "II Kings": ("מלכים ב", 11),
    "2 Kings": ("מלכים ב", 11),
    "Isaiah": ("ישעיהו", 12),
    "Jeremiah": ("ירמיהו", 13),
    "Ezekiel": ("יחזקאל", 14),
    "Hosea": ("הושע", 15),
    "Joel": ("יואל", 16),
    "Amos": ("עמוס", 17),
    "Obadiah": ("עובדיה", 18),
    "Jonah": ("יונה", 19),
    "Micah": ("מיכה", 20),
    "Nahum": ("נחום", 21),
    "Habakkuk": ("חבקוק", 22),
    "Zephaniah": ("צפניה", 23),
    "Haggai": ("חגי", 24),
    "Zechariah": ("זכריה", 25),
    "Malachi": ("מלאכי", 26),
    "Psalms": ("תהלים", 27),
    "Proverbs": ("משלי", 28),
    "Job": ("איוב", 29),
    "Song of Songs": ("שיר השירים", 30),
    "Ruth": ("רות", 31),
    "Lamentations": ("איכה", 32),
    "Ecclesiastes": ("קהלת", 33),
    "Esther": ("אסתר", 34),
    "Daniel": ("דניאל", 35),
    "Ezra": ("עזרא", 36),
    "Nehemiah": ("נחמיה", 37),
    "I Chronicles": ("דברי הימים א", 38),
    "1 Chronicles": ("דברי הימים א", 38),
    "II Chronicles": ("דברי הימים ב", 39),
    "2 Chronicles": ("דברי הימים ב", 39),
}

# Shared Sefaria node titles (54 Torah Parshiyot, Chumashim, Moadim, and common subdivisions)
SHARED_TITLES_HE: dict[str, str] = {
    "Genesis": "בראשית",
    "Bereshit": "בראשית",
    "Bereishit": "בראשית",
    "Exodus": "שמות",
    "Leviticus": "ויקרא",
    "Numbers": "במדבר",
    "Deuteronomy": "דברים",
    "Noach": "נח",
    "Lech Lecha": "לך לך",
    "Lekh Lekha": "לך לך",
    "Vayera": "וירא",
    "Chayei Sara": "חיי שרה",
    "Chayei Sarah": "חיי שרה",
    "Toldot": "תולדות",
    "Vayetzei": "ויצא",
    "Vayishlach": "וישלח",
    "Vayeshev": "וישב",
    "Miketz": "מקץ",
    "Vayigash": "ויגש",
    "Vayechi": "ויחי",
    "Shemot": "שמות",
    "Vaera": "וארא",
    "Va'era": "וארא",
    "Bo": "בא",
    "Beshalach": "בשלח",
    "Yitro": "יתרו",
    "Mishpatim": "משפטים",
    "Terumah": "תרומה",
    "Tetzaveh": "תצוה",
    "Ki Tisa": "כי תשא",
    "Ki Tissa": "כי תשא",
    "Vayakhel": "ויקהל",
    "Pekudei": "פקודי",
    "Vayikra": "ויקרא",
    "Tzav": "צו",
    "Shemini": "שמיני",
    "Shmini": "שמיני",
    "Tazria": "תזריע",
    "Metzora": "מצורע",
    "Acharei Mot": "אחרי מות",
    "Achrei Mot": "אחרי מות",
    "Eiruvin": "עירובין",
    "Kedoshim": "קדושים",
    "Emor": "אמור",
    "Behar": "בהר",
    "Bechukotai": "בחוקותי",
    "Bamidbar": "במדבר",
    "Nasso": "נשא",
    "Beha'alotcha": "בהעלותך",
    "Behaalotecha": "בהעלותך",
    "Sh'lach": "שלח לך",
    "Shelach": "שלח לך",
    "Korach": "קרח",
    "Chukat": "חוקת",
    "Balak": "בלק",
    "Pinchas": "פינחס",
    "Matot": "מטות",
    "Masei": "מסעי",
    "Devarim": "דברים",
    "Vaetchanan": "ואתחנן",
    "Eikev": "עקב",
    "Re'eh": "ראה",
    "Shoftim": "שופטים",
    "Ki Teitzei": "כי תצא",
    "Ki Tavo": "כי תבוא",
    "Nitzavim": "נצבים",
    "Vayeilech": "וילך",
    "Ha'azinu": "האזינו",
    "Haazinu": "האזינו",
    "V'Zot HaBerachah": "וזאת הברכה",
    "Zot HaBerachah": "וזאת הברכה",
    "Torah": "תורה",
    "Parashat Bereshit": "פרשת בראשית",
    "Parashat Noach": "פרשת נח",
    "Parashat Lech Lecha": "פרשת לך לך",
    "Parashat Vayera": "פרשת וירא",
    "Parashat Chayei Sarah": "פרשת חיי שרה",
    "Parashat Toldot": "פרשת תולדות",
    "Parashat Vayetzei": "פרשת ויצא",
    "Parashat Vayishlach": "פרשת וישלח",
    "Parashat Vayeshev": "פרשת וישב",
    "Parashat Miketz": "פרשת מקץ",
    "Parashat Vayigash": "פרשת ויגש",
    "Parashat Vayechi": "פרשת ויחי",
    "Parashat Shemot": "פרשת שמות",
    "Parashat Vaera": "פרשת וארא",
    "Parashat Bo": "פרשת בא",
    "Parashat Beshalach": "פרשת בשלח",
    "Parashat Yitro": "פרשת יתרו",
    "Parashat Mishpatim": "פרשת משפטים",
    "Parashat Terumah": "פרשת תרומה",
    "Parashat Tetzaveh": "פרשת תצוה",
    "Parashat Ki Tisa": "פרשת כי תשא",
    "Parashat Vayakhel": "פרשת ויקהל",
    "Parashat Pekudei": "פרשת פקודי",
    "For Chanuka": "לחנוכה",
    "Chanuka": "חנוכה",
    "Chanukah": "חנוכה",
    "Hanukkah": "חנוכה",
    "Purim": "פורים",
    "For Purim": "לפורים",
    "Pesach": "פסח",
    "Passover": "פסח",
    "For Pesach": "לפסח",
    "Shavuot": "שבועות",
    "Rosh Hashanah": "ראש השנה",
    "Yom Kippur": "יום כיפור",
    "Sukkot": "סוכות",
    "Shemini Atzeret": "שמיני עצרת",
    "Shabbat": "שבת",
    "Shabbat HaGadol": "שבת הגדול",
    "Shabbat Hagadol": "שבת הגדול",
    "Shabbat Shuvah": "שבת שובה",
    "Erev Yom Kippur": "ערב יום כיפור",
    "Simchat Torah": "שמחת תורה",
    "Hoshana Rabba": "הושענא רבה",
    "Hoshana Rabbah": "הושענא רבה",
    "Supplements": "הוספות",
    "Kuntres Acharon": "קונטרס אחרון",
    "Prayer": "תפלה",
    "Rosh Chodesh": "ראש חודש",
    "Elul": "אלול",
    "Kislev and Tevet": "מאמרי חדשי כסלו וטבת",
    "Homilies for Chanukah": "דרושים לחנוכה",
    "Teachings on Chanukah": "דרושים לחנוכה",
    "on Festivals": "למועדים",
    "On Festivals": "למועדים",
    "Kedushot for Chanukah": "חנוכה",
    "Kedusha Rishona": "קדושה ראשונה",
    "Kedusha Shniya": "קדושה שניה",
    "Kedusha Shlishit": "קדושה שלישית",
    "Kedusha Revi'it": "קדושה רביעית",
    "Kedusha Chamishit": "קדושה חמישית",
    "Sefer Bereshit": "ספר בראשית",
    "Sefer Shemot": "ספר שמות",
    "Sefer Vayikra": "ספר ויקרא",
    "Sefer Bamidbar": "ספר במדבר",
    "Sefer Devarim": "ספר דברים",
    "Introduction": "הקדמה",
    "Volume I": "חלק א׳",
    "Volume II": "חלק ב׳",
    "Volume III": "חלק ג׳",
    "Part I": "חלק א׳",
    "Part II": "חלק ב׳",
    "Part III": "חלק ג׳",
    "Part One": "חלק א׳",
    "Part Two": "חלק ב׳",
    "Part Three": "חלק ג׳",
    "Appendix": "נספח",
    "Orach Chaim": "אורח חיים",
    "Orach Chayim": "אורח חיים",
    "Yoreh Deah": "יורה דעה",
    "Yoreh De'ah": "יורה דעה",
    "Even HaEzer": "אבן העזר",
    "Choshen Mishpat": "חושן משפט",
    "Book of Ecclesiastes": "ספר קהלת",
    "Book of Judges": "ספר שופטים",
    "Book of Kings I": "ספר מלכים א",
    "Book of Psalms": "ספר תהלים",
    "First Introduction to Gevurot Hashem": "הקדמה ראשונה",
    "Second Introduction to Gevurot Hashem": "הקדמה שניה",
    "Third Introduction to Gevurot Hashem": "הקדמה שלישית",
    "Gate of The New Month, Chanukah, and Purim": "שער ר\"ח חנוכה ופורים",
    "Gate of the Sabbath": "שער השבת",
    "Gate of Prayer": "שער התפלה",
    "Gate of Reading the Shema": "שער קריאת שמע",
    "Gate of Tephilin": "שער התפילין",
    "Gate of Grace": "שער המצוה",
    "Sermons on Sabbath Night Kiddush": "דרושי קידוש ליל שבת",
    "Sermons on the Festival of Hanukkah": "דרושי חנוכה",
    "Sermons on the Order of the Sabbath": "דרושי סדר השבת",
    "Sermons on Receiving the Sabbath": "דרושי קבלת שבת",
    "Torah Shebikhtav": "תורה שבכתב",
    "Torah Ohr": "תורה אור",
    "Petichta": "פתיחתא",
    "Proem": "פתיחתא",
    "Principle": "שורש",
    "Tractate BaChodesh": "מסכתא דבחדש",
    "Tractate Pisha": "מסכתא דפסחא",
    "Baraita DeRabbi Yishmael": "ברייתא דרבי ישמעאל",
    "Baraita d'Rabbi Yishmael": "ברייתא דרבי ישמעאל",
    "Inyan Rosh Chodesh": "דרושי ראש חודש",
    "Sermons on Chanukah": "דרושי חנוכה",
    "Netiv Haanava": "נתיב הענוה",
    "Gate of Rosh Chodesh": "שער ראש חודש",
    "Parashat Shemini": "פרשת שמיני",
    "Gate": "שער",
    **BAVLI_TRACTATES_HE,
}

# Complete mapping of all 83 Hilchot of Rambam's Mishneh Torah + Introduction
MISHNEH_TORAH_HILCHOT_HE: dict[str, str] = {
    "Transmission of the Oral Law": "רמב\"ם, הקדמה למשנה תורה",
    "Introduction": "רמב\"ם, הקדמה למשנה תורה",
    "Foundations of the Torah": "רמב\"ם, הלכות יסודי התורה",
    "Human Dispositions": "רמב\"ם, הלכות דעות",
    "Torah Study": "רמב\"ם, הלכות תלמוד תורה",
    "Foreign Worship and Customs of the Nations": "רמב\"ם, הלכות עבודה זרה וחוקות הגויים",
    "Repentance": "רמב\"ם, הלכות תשובה",
    "Reading the Shema": "רמב\"ם, הלכות קריאת שמע",
    "Prayer and the Priestly Blessing": "רמב\"ם, הלכות תפילה וברכת כהנים",
    "Tefillin, Mezuzah and the Torah Scroll": "רמב\"ם, הלכות תפילין ומזוזה וספר תורה",
    "Fringes": "רמב\"ם, הלכות ציצית",
    "Blessings": "רמב\"ם, הלכות ברכות",
    "Circumcision": "רמב\"ם, הלכות מילה",
    "The Order of Prayer": "רמב\"ם, סדר התפילות",
    "Sabbath": "רמב\"ם, הלכות שבת",
    "Eruvin": "רמב\"ם, הלכות עירובין",
    "Rest on the Tenth of Tishrei": "רמב\"ם, הלכות שביתת עשור",
    "Rest on a Festival": "רמב\"ם, הלכות שביתת יום טוב",
    "Leavened and Unleavened Bread": "רמב\"ם, הלכות חמץ ומצה",
    "Shofar, Sukkah and Lulav": "רמב\"ם, הלכות שופר וסוכה ולולב",
    "Sheqel Dues": "רמב\"ם, הלכות שקלים",
    "Sanctification of the New Month": "רמב\"ם, הלכות קידוש החודש",
    "Fasts": "רמב\"ם, הלכות תעניות",
    "Scroll of Esther and Hanukkah": "רמב\"ם, הלכות מגילה וחנוכה",
    "Marriage": "רמב\"ם, הלכות אישות",
    "Divorce": "רמב\"ם, הלכות גירושין",
    "Levirate Marriage and Release": "רמב\"ם, הלכות יבום וחליצה",
    "Virgin Maiden": "רמב\"ם, הלכות נערה בתולה",
    "Woman Suspected of Infidelity": "רמב\"ם, הלכות סוטה",
    "Forbidden Intercourse": "רמב\"ם, הלכות איסורי ביאה",
    "Substitution": "רמב\"ם, הלכות תמורה",
    "Substituted Offerings": "רמב\"ם, הלכות תמורה",
    "One Who Injures a Person or Property": "רמב\"ם, הלכות חובל ומזיק",
    "Wounding and Damaging": "רמב\"ם, הלכות חובל ומזיק",
    "Vessels of the Sanctuary and Those Who Serve Therein": "רמב\"ם, הלכות כלי המקדש והעובדין בו",
    "Vessels of the Sanctuary": "רמב\"ם, הלכות כלי המקדש והעובדין בו",
    "Forbidden Foods": "רמב\"ם, הלכות מאכלות אסורות",
    "Ritual Slaughter": "רמב\"ם, הלכות שחיטה",
    "Oaths": "רמב\"ם, הלכות שבועות",
    "Vows": "רמב\"ם, הלכות נדרים",
    "Nazariteship": "רמב\"ם, הלכות נזירות",
    "Appraisals and Devoted Property": "רמב\"ם, הלכות ערכים וחרמין",
    "Diverse Species": "רמב\"ם, הלכות כלאים",
    "Gifts to the Poor": "רמב\"ם, הלכות מתנות עניים",
    "Heave Offerings": "רמב\"ם, הלכות תרומות",
    "Tithes": "רמב\"ם, הלכות מעשרות",
    "Second Tithes and Fourth Year's Fruit": "רמב\"ם, הלכות מעשר שני ונטע רבעי",
    "First Fruits and other Gifts to Priests Outside the Sanctuary": "רמב\"ם, הלכות ביכורים ושאר מתנות כהונה שבגבולין",
    "Sabbatical Year and the Jubilee": "רמב\"ם, הלכות שמיטה ויובל",
    "The Chosen Temple": "רמב\"ם, הלכות בית הבחירה",
    "Vessels of the Sanctuary and Those Who Serve Therein": "רמב\"ם, הלכות כלי המקדש והעובדין בו",
    "Admission into the Sanctuary": "רמב\"ם, הלכות ביאת מקדש",
    "Things Forbidden on the Altar": "רמב\"ם, הלכות איסורי מזבח",
    "Sacrificial Procedure": "רמב\"ם, הלכות מעשה הקרבנות",
    "Daily Offerings and Additional Offerings": "רמב\"ם, הלכות תמידין ומוספין",
    "Sacrifices Rendered Unfit": "רמב\"ם, הלכות פסולי המוקדשין",
    "Service on the Day of Atonement": "רמב\"ם, הלכות עבודת יום הכפורים",
    "Trespass in Regard to Sacred Objects": "רמב\"ם, הלכות מעילה",
    "Paschal Offering": "רמב\"ם, הלכות קרבן פסח",
    "Festival Offering": "רמב\"ם, הלכות חגיגה",
    "Firstlings": "רמב\"ם, הלכות בכורות",
    "Offerings for Unintentional Transgressions": "רמב\"ם, הלכות שגגות",
    "Offerings for Those with Incomplete Atonement": "רמב\"ם, הלכות מחוסרי כפרה",
    "Substitution": "רמב\"ם, הלכות תמורה",
    "Defilement by a Corpse": "רמב\"ם, הלכות טומאת מת",
    "Red Heifer": "רמב\"ם, הלכות פרה אדומה",
    "Defilement by Leprosy": "רמב\"ם, הלכות טומאת צרעת",
    "Those Who Defile Bed or Seat": "רמב\"ם, הלכות מטמאי משכב ומושב",
    "Other Sources of Defilement": "רמב\"ם, הלכות שאר אבות הטומאות",
    "Defilement of Foods": "רמב\"ם, הלכות טומאת אוכלין",
    "Vessels": "רמב\"ם, הלכות כלים",
    "Immersion Pools": "רמב\"ם, הלכות מקואות",
    "Damages to Property": "רמב\"ם, הלכות נזקי ממון",
    "Theft": "רמב\"ם, הלכות גניבה",
    "Robbery and Lost Property": "רמב\"ם, הלכות גזילה ואבידה",
    "One Who Injures a Person or Property": "רמב\"ם, הלכות חובל ומזיק",
    "Murderer and the Preservation of Life": "רמב\"ם, הלכות רוצח ושמירת נפש",
    "Sales": "רמב\"ם, הלכות מכירה",
    "Ownerless Property and Gifts": "רמב\"ם, הלכות זכייה ומתנה",
    "Neighbors": "רמב\"ם, הלכות שכנים",
    "Agents and Partners": "רמב\"ם, הלכות שלוחין ושותפין",
    "Slaves": "רמב\"ם, הלכות עבדים",
    "Hiring": "רמב\"ם, הלכות שכירות",
    "Borrowing and Deposit": "רמב\"ם, הלכות שאלה ופקדון",
    "Creditor and Debtor": "רמב\"ם, הלכות מלווה ולווה",
    "Plaintiff and Defendant": "רמב\"ם, הלכות טוען ונטען",
    "Inheritances": "רמב\"ם, הלכות נחלות",
    "The Sanhedrin and the Penalties within Their Jurisdiction": "רמב\"ם, הלכות סנהדרין והעונשין המסורין להם",
    "Testimony": "רמב\"ם, הלכות עדות",
    "Rebels": "רמב\"ם, הלכות ממרים",
    "Mourning": "רמב\"ם, הלכות אבל",
    "Kings and Wars": "רמב\"ם, הלכות מלכים ומלחמות",
}

COMMENTATOR_PREFIXES_HE: dict[str, str] = {
    "Rashi": "רש\"י",
    "Ramban": "רמב\"ן",
    "Ibn Ezra": "אבן עזרא",
    "Rashbam": "רשב\"ם",
    "Sforno": "ספורנו",
    "Or HaChaim": "אור החיים",
    "Kli Yakar": "כלי יקר",
    "Haamek Davar": "העמק דבר",
    "Ha'amek Davar": "העמק דבר",
    "Ba'al HaTurim": "בעל הטורים",
    "Baal HaTurim": "בעל הטורים",
    "Daat Zekenim": "דעת זקנים",
    "Chizkuni": "חזקוני",
    "Mizrachi": "מזרחי",
    "Radak": "רד\"ק",
    "Metzudat David": "מצודת דוד",
    "Metzudat Tzion": "מצודת ציון",
    "Malbim": "מלבי\"ם",
    "Ralbag": "רלב\"ג",
    "Tosafot": "תוספות",
    "Maharsha": "מהרש\"א",
    "Ran": "ר\"ן",
    "Chiddushei HaRan": "חידושי הר\"ן",
    "Chiddushei HaRashba": "חידושי הרשב\"א",
    "Ritva": "ריטב\"א",
    "Meiri": "מאירי",
    "Pnei Yehoshua": "פני יהושע",
    "Rambam": "רמב\"ם",
    "Matnot Kehunah": "מתנות כהונה",
    "Milchemet Hashem": "מלחמת השם",
    "Milchamot Hashem": "מלחמת השם",
    "Chiddushei Agadot": "חידושי אגדות",
    "Chidushei Agadot": "חידושי אגדות",
    "Chiddushei Aggadot": "חידושי אגדות",
    "Gur Aryeh": "גור אריה",
    "Rabbeinu Bahya": "רבנו בחיי",
    "Hasagot HaRa'avad": "השגות הראב\"ד",
    "Alshich": "אלשיך",
    "Torat Moshe": "תורת משה (אלשיך)",
    "Abarbanel": "אברבנאל",
    "Chatam Sofer": "חתם סופר",
    "Ketav Sofer": "כתב סופר",
    "Meshech Chokhmah": "משך חכמה",
    "Iyun Yaakov": "עיון יעקב",
    "Etz Yosef": "עץ יוסף",
    "Anaf Yosef": "ענף יוסף",
    "Be'er HaGolah": "באר הגולה",
    "Beit HaLevi": "בית הלוי",
    "Turei Zahav": "ט\"ז",
    "Targum Jonathan": "תרגום יונתן",
    "Taalumot Chokhmah": "תעלומות חכמה",
    "Chidushei Aggadot": "חדושי אגדות מהרש\"א",
    "Chiddushei Halachot": "חדושי הלכות מהרש\"א",
    "Chiddushei Halakhot": "חדושי הלכות מהרש\"א",
    "Chidushei Halachot": "חדושי הלכות מהרש\"א",
    "Chiddushei Halachot": "חדושי הלכות מהרש\"א",
    "Torah Temimah": "תורה תמימה",
    "Sulam": "פירוש הסולם",
    "Siftei Chakhamim": "שפתי חכמים",
    "Tzror HaMor": "צרור המור",
    "HaKtav VeHaKabalah": "הכתב והקבלה",
    "Siftei Kohen": "שפתי כהן",
    "Bekhor Shor": "בכור שור",
    "Maskil LeDavid": "משכיל לדוד",
    "Ohr HaChammah": "אור החמה",
    "Alshekh": "אלשיך",
    "Ohel Ya'akov": "אהל יעקב",
    "Birkat Asher": "ברכת אשר",
    "Ralbag Beur HaMilot": "רלב\"ג ביאור המלות",
}

SHEM_MISHMUEL_NODES_HE: dict[str, str] = {
    "Introduction": "הקדמה",
    "Bereshit": "בראשית",
    "Noach": "נח",
    "Lech Lecha": "לך לך",
    "Vayera": "וירא",
    "Chayei Sara": "חיי שרה",
    "Toldot": "תולדות",
    "Vayetzei": "ויצא",
    "Vayishlach": "וישלח",
    "Vayeshev": "וישב",
    "Miketz": "מקץ",
    "Vayigash": "ויגש",
    "Vayechi": "ויחי",
    "Shemot": "שמות",
    "Vaera": "וארא",
    "Bo": "בא",
    "Beshalach": "בשלח",
    "Yitro": "יתרו",
    "Mishpatim": "משפטים",
    "Terumah": "תרומה",
    "Tetzaveh": "תצוה",
    "Ki Tisa": "כי תשא",
    "Vayakhel": "ויקהל",
    "Pekudei": "פקודי",
    "Vayikra": "ויקרא",
    "Tzav": "צו",
    "Shmini": "שמיני",
    "Tazria": "תזריע",
    "Metzora": "מצורע",
    "Achrei Mot": "אחרי מות",
    "Kedoshim": "קדושים",
    "Emor": "אמור",
    "Behar": "בהר",
    "Bechukotai": "בחוקותי",
    "Bamidbar": "במדבר",
    "Nasso": "נשא",
    "Beha'alotcha": "בהעלותך",
    "Sh'lach": "שלח לך",
    "Korach": "קרח",
    "Chukat": "חקת",
    "Balak": "בלק",
    "Pinchas": "פינחס",
    "Matot": "מטות",
    "Masei": "מסעי",
    "Devarim": "דברים",
    "Vaetchanan": "ואתחנן",
    "Eikev": "עקב",
    "Re'eh": "ראה",
    "Shoftim": "שופטים",
    "Ki Teitzei": "כי תצא",
    "Ki Tavo": "כי תבוא",
    "Nitzavim": "נצבים",
    "Vayeilech": "וילך",
    "Ha'Azinu": "האזינו",
    "V'Zot HaBerachah": "וזאת הברכה",
    "Addenda": "ליקוטים",
    "Erev Rosh Hashanah": "ערב ראש השנה (זכור ברית)",
    "Rosh Hashanah": "ראש השנה",
    "Shabbat Shuva": "שבת שובה",
    "Yom Kippur": "יום הכיפורים",
    "Sukkot": "סוכות",
    "Shabbat Chol HaMoed Sukkot": "שבת חול המועד סוכות",
    "Hoshana Rabba": "הושענא רבה",
    "Shemini Atzeret and Simchat Torah": "שמיני עצרת ושמחת תורה",
    "Chanukah": "חנוכה",
    "Purim": "פורים",
    "Passover": "פסח והגדה",
    "Shavuot": "שבועות",
}

# Canonical prefix table: Sefaria English work/node prefix -> Hebrew prefix
CANONICAL_PREFIX_HE: dict[str, str] = {
    **{k: v[0] for k, v in TANACH_BOOKS_HE.items()},
    **BAVLI_TRACTATES_HE,
    **{f"Mishnah {k}": f"משנה {v}" for k, v in BAVLI_TRACTATES_HE.items()},
    "Mishnah Oholot": "משנה אהלות",
    "Mishnah Peah": "משנה פאה",
    "Mishnah Kelim": "משנה כלים",
    "Mishnah Eduyot": "משנה עדויות",
    "Mishnah Avot": "משנה אבות",
    **{f"Tosefta {k}": f"תוספתא {v}" for k, v in BAVLI_TRACTATES_HE.items()},
    **{f"Jerusalem Talmud {k}": f"ירושלמי {v}" for k, v in BAVLI_TRACTATES_HE.items()},
    "Jerusalem Talmud Peah": "ירושלמי פאה",
    "Jerusalem Talmud Demai": "ירושלמי דמאי",
    "Jerusalem Talmud Kilayim": "ירושלמי כלאים",
    "Jerusalem Talmud Sheviit": "ירושלמי שביעית",
    "Jerusalem Talmud Terumot": "ירושלמי תרומות",
    "Jerusalem Talmud Maasrot": "ירושלמי מעשרות",
    "Jerusalem Talmud Maaser Sheni": "ירושלמי מעשר שני",
    "Jerusalem Talmud Challah": "ירושלמי חלה",
    "Jerusalem Talmud Orlah": "ירושלמי ערלה",
    "Jerusalem Talmud Bikkurim": "ירושלמי בכורים",
    "Mishnah Middot": "משנה מדות",
    "Mishnah Terumot": "משנה תרומות",
    "Mishnah Kilayim": "משנה כלאים",
    "Mishnah Sheviit": "משנה שביעית",
    "Mishnah Maasrot": "משנה מעשרות",
    "Mishnah Challah": "משנה חלה",
    "Mishnah Orlah": "משנה ערלה",
    "Mishnah Bikkurim": "משנה בכורים",
    "Mishnah Zevachim": "משנה זבחים",
    "Pirkei Avot": "פרקי אבות",
    "Avot": "פרקי אבות",
    "Berachot": "ברכות",
    "Ta'anit": "תענית",
    "Avot DeRabbi Natan": "אבות דרבי נתן",
    "Avot D'Rabbi Natan": "אבות דרבי נתן",
    "Avot d'Rabbi Natan": "אבות דרבי נתן",
    "Tractate Derekh Eretz Zuta": "מסכת דרך ארץ זוטא",
    "Tractate Derekh Eretz Rabbah": "מסכת דרך ארץ רבה",
    "Tractate Kallah": "מסכת כלה",
    "Tractate Kallah Rabbati": "מסכת כלה רבתי",
    "Tractate Soferim": "מסכת סופרים",
    "Masekhet Soferim": "מסכת סופרים",
    "Megillat Antiochus": "מגילת אנטיוכוס",
    # Midrash
    "Bereishit Rabbah": "בראשית רבה",
    "Bereshit Rabbah": "בראשית רבה",
    "Shemot Rabbah": "שמות רבה",
    "Vayikra Rabbah": "ויקרא רבה",
    "Bamidbar Rabbah": "במדבר רבה",
    "Devarim Rabbah": "דברים רבה",
    "Shir HaShirim Rabbah": "שיר השירים רבה",
    "Ruth Rabbah": "רות רבה",
    "Eikhah Rabbah": "איכה רבה",
    "Eichah Rabbah": "איכה רבה",
    "Kohelet Rabbah": "קהלת רבה",
    "Esther Rabbah": "אסתר רבה",
    "Midrash Tanchuma": "מדרש תנחומא",
    "Midrash Tanchuma Buber": "מדרש תנחומא (בובר)",
    "Pesikta Rabbati": "פסיקתא רבתי",
    "Pesikta DeRav Kahana": "פסיקתא דרב כהנא",
    "Pesikta d'Rav Kahana": "פסיקתא דרב כהנא",
    "Pirkei DeRabbi Eliezer": "פרקי דרבי אליעזר",
    "Midrash Tehillim": "מדרש תהלים",
    "Midrash Mishlei": "מדרש משלי",
    "Midrash Shmuel": "מדרש שמואל",
    "Midrash Aggadah": "מדרש אגדה",
    "Midrash Yelamdenu": "מדרש ילמדנו",
    "Midrash Tannaim on Deuteronomy": "מדרש תנאים על דברים",
    "Midrash Lekach Tov": "מדרש לקח טוב",
    "Midrash Sekhel Tov": "מדרש שכל טוב",
    "Aggadat Bereshit": "אגדת בראשית",
    "Bereshit Rabbati": "בראשית רבתי",
    "Seder Olam Rabbah": "סדר עולם רבה",
    "Tanna Devei Eliyahu Rabbah": "תנא דבי אליהו רבה",
    "Tanna DeBei Eliyahu Rabbah": "תנא דבי אליהו רבה",
    "Tanna Devei Eliyahu Zuta": "תנא דבי אליהו זוטא",
    "Tanna DeBei Eliyahu Zuta": "תנא דבי אליהו זוטא",
    "Otzar Midrashim": "אוצר מדרשים",
    "Batei Midrashot": "בתי מדרשות",
    "Sefer HaYashar (midrash)": "ספר הישר",
    "Sefer HaYashar": "ספר הישר",
    **{f"Onkelos {k}": f"תרגום אונקלוס על {v[0]}" for k, v in TANACH_BOOKS_HE.items()},
    "Mekhilta d'Rabbi Yishmael": "מכילתא דרבי ישמעאל",
    "Mekhilta DeRabbi Yishmael": "מכילתא דרבי ישמעאל",
    "Mekhilta DeRabbi Shimon Ben Yochai": "מכילתא דרבי שמעון בר יוחאי",
    "Sifra": "ספרא",
    "Sifrei Bamidbar": "ספרי במדבר",
    "Sifrei Devarim": "ספרי דברים",
    "Yalkut Shimoni on Torah": "ילקוט שמעוני על התורה",
    "Yalkut Shimoni on Nach": "ילקוט שמעוני על נ\"ך",
    "Peri Tzadik, Chanukah": "פרי צדיק, חנוכה",
    "Pri Tzadik, Chanukah": "פרי צדיק, חנוכה",
    # Rambam Mishneh Torah
    "Mishneh Torah": "רמב\"ם, משנה תורה",
    **{f"Mishneh Torah, {k}": v for k, v in MISHNEH_TORAH_HILCHOT_HE.items()},
    **{f"Hasagot HaRa'avad on Mishneh Torah, {k}": f"השגות הראב\"ד על {v}" for k, v in MISHNEH_TORAH_HILCHOT_HE.items()},
    "Eight Chapters": "שמונה פרקים לרמב\"ם",
    "Guide for the Perplexed": "מורה נבוכים",
    # Zohar & Kabbalah
    "Zohar": "זוהר הקדוש",
    "Zohar Chadash": "זוהר חדש",
    "Tikkunei Zohar": "תיקוני זוהר",
    "Sefer Yetzirah": "ספר יצירה",
    "Pri Etz Chaim": "פרי עץ חיים",
    "Sha'ar HaKavanot": "שער הכוונות",
    "Sha'ar HaPesukim": "שער הפסוקים",
    "Sha'ar HaGilgulim": "שער הגלגולים",
    "Sha'ar HaMitzvot": "שער המצוות",
    "Megalleh Amukkot": "מגלה עמוקות",
    "Megalleh Amukkot on Torah": "מגלה עמוקות על התורה",
    "Etz Chaim": "עץ חיים",
    "Sefer Etz Chaim": "ספר עץ חיים",
    "Sefer HaLikkutim": "ספר הליקוטים",
    "Pardes Rimmonim": "פרדס רמונים",
    "Tomer Devorah": "תומר דבורה",
    "Reshit Chokhmah": "ראשית חכמה",
    "Chesed LeAvraham": "חסד לאברהם",
    "Sha'arei Kedusha": "שערי קדושה",
    "Sha'arei Orah": "שערי אורה",
    "Ohr Ne'erav": "אור נערב",
    "Sefer HaCheshek": "ספר החשק",
    "Maaseh Rokeach on Mishnah": "מעשה רוקח על המשנה",
    "Mevo HaShearim": "מבוא השערים",
    "Nefesh HaChayim": "נפש החיים",
    # Tur, Shulchan Arukh, Poskim & Rishonim
    "Tur": "טור",
    "Tur, Orach Chaim": "טור, אורח חיים",
    "Tur, Orach Chayim": "טור, אורח חיים",
    "Tur, Yoreh Deah": "טור, יורה דעה",
    "Tur, Even HaEzer": "טור, אבן העזר",
    "Tur, Choshen Mishpat": "טור, חושן משפט",
    "Shulchan Arukh": "שולחן ערוך",
    "Shulchan Arukh, Orach Chayim": "שולחן ערוך, אורח חיים",
    "Shulchan Arukh, Yoreh De'ah": "שולחן ערוך, יורה דעה",
    "Shulchan Arukh, Even HaEzer": "שולחן ערוך, אבן העזר",
    "Shulchan Arukh, Choshen Mishpat": "שולחן ערוך, חושן משפט",
    "Beit Yosef": "בית יוסף",
    "Beit Yosef, Orach Chaim": "בית יוסף, אורח חיים",
    "Beit Yosef, Orach Chayim": "בית יוסף, אורח חיים",
    "Magen Avraham": "מגן אברהם",
    "Turei Zahav on Shulchan Arukh, Orach Chayim": "ט\"ז על שולחן ערוך, אורח חיים",
    "Turei Zahav on Shulchan Arukh": "ט\"ז על שולחן ערוך",
    "Mishnah Berurah": "משנה ברורה",
    "Rabbeinu Bahya": "רבנו בחיי",
    "Rabbeinu Bahya, Bereshit": "רבנו בחיי, בראשית",
    "Rabbeinu Bahya, Shemot": "רבנו בחיי, שמות",
    "Akeidat Yitzchak": "עקידת יצחק",
    "Sefer HaIkkarim": "ספר העקרים",
    "Sefer HaIkkarim, Maamar": "ספר העקרים, מאמר",
    "Parashat Derakhim": "פרשת דרכים, דרוש",
    "Kuzari": "ספר הכוזרי",
    "Duties of the Heart": "חובות הלבבות",
    "Chovot HaLevavot": "חובות הלבבות",
    "HaEmunot veHaDeot": "האמונות והדעות",
    "Sefer HaChinukh": "ספר החינוך",
    "Derashot HaRan": "דרשות הר\"ן",
    "Derashat Shabbat HaGadol": "דרשת שבת הגדול",
    "Torat HaAdam": "תורת האדם",
    "Torat HaOlah": "תורת העולה",
    "Ein Yaakov": "עין יעקב",
    "Kli Yakar": "כלי יקר",
    "Or HaChaim": "אור החיים",
    "Sforno": "ספורנו",
    "Meshech Chokhmah": "משך חכמה",
    "Haamek Davar": "העמק דבר",
    "Panim Yafot": "פנים יפות",
    "Mesillat Yesharim": "מסילת ישרים",
    "Derekh Hashem": "דרך ה'",
    "Da'at Tevunot": "דעת תבונות",
    "Daat Tevunot": "דעת תבונות",
    "Yesod Mora VeSod HaTorah": "יסוד מורא וסוד התורה",
    "Derush al HaTorah": "דרוש על התורה",
    "Derush Chiddushei HaLevanah": "דרוש חידושי הלבנה",
    "Matteh Dan": "מטה דן",
    "Midrash HaIttamari": "מדרש האיתמרי",
    "Nishmat Chayyim": "נשמת חיים",
    "Beit Elohim": "בית אלהים",
    "Kol HaTor": "קול התור",
    "Gan Naul": "גן נעול",
    "Minchat Kenaot": "מנחת קנאות",
    "Midbar Shur": "מדבר שור",
    "Panekha Avakesh": "פניך אבקש",
    "Mivchar HaPeninim": "מבחר הפנינים",
    "Mizrachi": "מזרחי",
    "Bach": "ב\"ח",
    "Bach, Orach Chaim": "ב\"ח, אורח חיים",
    "Bach, Orach Chayim": "ב\"ח, אורח חיים",
    "Bayit Chadash": "ב\"ח",
    "Bayit Chadash, Orach Chaim": "ב\"ח, אורח חיים",
    "Derishah": "דרישה",
    "Derishah, Yoreh Deah": "דרישה, יורה דעה",
    "Mahari Weil": "מהר\"י וייל",
    "Teshuvot HaRashba": "שו\"ת הרשב\"א",
    "Teshuvot HaRashba Part IV": "שו\"ת הרשב\"א ח\"ד",
    "Chiddushei Aggadot": "חידושי אגדות",
    "Sha'agat Aryeh": "שאגת אריה",
    "Hasagot HaRamban on Sefer HaMitzvot": "השגות הרמב\"ן על ספר המצוות",
    "Torah Temimah on Torah": "תורה תמימה על התורה",
    "Sulam on Zohar": "פירוש הסולם על הזוהר",
    "Siftei Chakhamim": "שפתי חכמים",
    "Tzror HaMor on Torah": "צרור המור על התורה",
    "HaKtav VeHaKabalah": "הכתב והקבלה",
    "Siftei Kohen on Torah": "שפתי כהן על התורה",
    "Bekhor Shor": "בכור שור",
    "Menorat HaMaor": "מנורת המאור",
    "Kad HaKemach": "כד הקמח",
    "Maskil LeDavid": "משכיל לדוד",
    "Ohr HaChammah on Zohar": "אור החמה על הזוהר",
    "Aderet Eliyahu": "אדרת אליהו",
    "Alshekh on Torah": "אלשיך על התורה",
    "Pardes Yosef": "פרדס יוסף",
    "Ohel Ya'akov on Torah": "אהל יעקב",
    "Birkat Asher on Torah": "ברכת אשר על התורה",
    "Ralbag Beur HaMilot on Torah": "רלב\"ג ביאור המלות על התורה",
    "Mechokekei Yehudah; Yahel Ohr": "מחוקקי יהודה, יהל אור",
    "Mechokekei Yehudah; Karnei Ohr": "מחוקקי יהודה, קרני אור",
    # Maharal
    "Netzach Yisrael": "נצח ישראל",
    "Gevurot Hashem": "גבורות ה'",
    "Gevurot Hashem, First Introduction to Gevurot Hashem": "גבורות ה', הקדמה ראשונה",
    "Gevurot Hashem, Second Introduction to Gevurot Hashem": "גבורות ה', הקדמה שניה",
    "Gevurot Hashem, Third Introduction to Gevurot Hashem": "גבורות ה', הקדמה שלישית",
    "Gevurot Hashem, Introduction": "גבורות ה', הקדמה",
    "Ner Mitzvah": "נר מצוה",
    "Ner Mitzvah, Volume I": "נר מצוה, חלק א׳",
    "Ner Mitzvah, Volume II": "נר מצוה, חלק ב׳",
    "Tiferet Yisrael": "תפארת ישראל",
    "Be'er HaGolah": "באר הגולה",
    "Derech Chaim": "דרך חיים",
    "Derekh Chaim": "דרך חיים",
    "Derekh Chayyim": "דרך חיים",
    "Derekh Chayim": "דרך חיים",
    "Netivot Olam": "נתיבות עולם",
    "Or Chadash": "אור חדש",
    "Ohr Chadash": "אור חדש",
    # Chassidus & Shelah
    "Shenei Luchot HaBerit": "שני לוחות הברית",
    "Shenei Luchot HaBrit": "שני לוחות הברית",
    "Sefat Emet": "שפת אמת",
    "Chiddushei HaRim on Torah": "חידושי הרי\"ם על התורה",
    "Chiddushei HaRim": "חידושי הרי\"ם",
    "Kedushat Levi": "קדושת לוי",
    "Noam Elimelech": "נועם אלימלך",
    "Noam Elimelekh": "נועם אלימלך",
    "Me'or Einayim": "מאור עינים",
    "Meor Einayim": "מאור עינים",
    "Degel Machaneh Ephraim": "דגל מחנה אפרים",
    "Ohev Yisrael": "אוהב ישראל",
    "Avodat Yisrael": "עבודת ישראל",
    "Bnei Yissaschar": "בני יששכר",
    "Agra DeKala": "אגרא דכלה",
    "Maor VaShemesh": "מאור ושמש",
    "Yismach Moshe": "ישמח משה",
    "Tiferet Shlomo": "תפארת שלמה",
    "Beit Yaakov on Torah": "בית יעקב על התורה",
    "Peri Tzadik": "פרי צדיק",
    "Pri Tzadik": "פרי צדיק",
    "Pri Tzaddik": "פרי צדיק",
    "Tzidkat HaTzadik": "צדקת הצדיק",
    "Dover Tzedek": "דובר צדק",
    "Resisei Layla": "רסיסי לילה",
    "Machshavot Charutz": "מחשבות חרוץ",
    "Divrei Soferim": "דברי סופרים",
    "Takanat HaShavin": "תקנת השבים",
    "Yisrael Kedoshim": "ישראל קדושים",
    "Kometz HaMinchah": "קומץ המנחה",
    "Ohr Zarua LaTzadik": "אור זרוע לצדיק",
    "Mei HaShiloach": "מי השילוח",
    "Tanya": "תניא",
    "Torah Or": "תורה אור",
    "Torah Ohr": "תורה אור",
    "Likkutei Torah": "ליקוטי תורה",
    "Likkutei Moharan": "ליקוטי מוהר\"ן",
    "Likutei Moharan": "ליקוטי מוהר\"ן",
    "Likkutei Etzot": "ליקוטי עצות",
    "Likkutei Maamarim": "ליקוטי מאמרים",
    "Likutei Halakhot": "ליקוטי הלכות",
    "Sichot HaRan": "שיחות הר\"ן",
    "Chayei Moharan": "חיי מוהר\"ן",
    "Derekh Mitzvotekha": "דרך מצותיך",
    "Derekh HaMelekh": "דרך המלך",
    "Beit HaLevi on the Torah": "בית הלוי על התורה",
    "Alshich": "אלשיך",
    "Alshich on Torah": "אלשיך על התורה",
    "Torat Moshe": "תורת משה (אלשיך)",
    "Abarbanel": "אברבנאל",
    "Abarbanel on Torah": "אברבנאל על התורה",
    "Chatam Sofer": "חתם סופר",
    "Chatam Sofer on Torah": "חתם סופר על התורה",
    "Ketav Sofer": "כתב סופר",
    "Ketav Sofer on Torah": "כתב סופר על התורה",
    "Malbim": "מלבי\"ם",
    "Malbim on Torah": "מלבי\"ם על התורה",
    "Iyun Yaakov": "עיון יעקב",
    "Etz Yosef": "עץ יוסף",
    "Minchat Chinukh": "מנחת חינוך",
    "Kol Simchah": "קול שמחה",
    "Amud HaEmet": "עמוד האמת",
    "Agra DeKallah": "אגרא דכלה",
    "Agra DeKala": "אגרא דכלה",
    "Avnei Nezer": "אבני נזר",
    "Eglei Tal": "אגלי טל",
    "Shem MiShmuel": "שם משמואל",
    **{f"Shem MiShmuel, {k}": f"שם משמואל, {v}" for k, v in SHEM_MISHMUEL_NODES_HE.items()},
    "Ba'al Shem Tov": "בעל שם טוב",
    "Keter Shem Tov": "כתר שם טוב",
    "Ben Porat Yosef": "בן פורת יוסף",
    "Toldot Yaakov Yosef": "תולדות יעקב יוסף",
    "Ketonet Pasim": "כתונת פסים",
    "Tzava'at HaRivash": "צוואת הריב\"ש",
    "Maggid Devarav leYaakov": "מגיד דבריו ליעקב",
    "Tzofnat Paneach": "צפנת פענח",
    "Bat Ayin": "בת עין",
    "Be'er Mayim Chaim": "באר מים חיים",
    "Sidduro Shel Shabbat": "סידורו של שבת",
    "Ohr HaMeir": "אור המאיר",
    "Ohr LaShamayim": "אור לשמים",
    "Peri HaAretz": "פרי הארץ",
    "Beit Aharon": "בית אהרן",
    "Chanah Ariel": "חנה אריאל",
    "Chayyim VaChesed": "חיים וחסד",
    "Divrei Emet": "דברי אמת",
    "Mareh Yechezkel on Torah": "מראה יחזקאל על התורה",
    "Tiferet Yosef": "תפארת יוסף",
    "Sod Yesharim": "סוד ישרים",
    "Zera Kodesh": "זרע קודש",
    "Esh Kodesh": "אש קודש",
    "Hakhsharat HaAvrekhim": "הכשרת האברכים",
    "Bnei Machshava Tova": "בני מחשבה טובה",
    "Sha'ar HaEmunah VeYesod HaChasidut": "שער האמונה ויסוד החסידות",
    "Sha'arei HaYichud VeEmunah": "שערי היחוד והאמונה",
    "The Gate of Unity": "שער היחוד והאמונה",
    "Sichat Malakhei HaSharet": "שיחת מלאכי השרת",
    "Siddur Sefard": "סידור ספרד",
    "Siddur Ashkenaz": "סידור אשכנז",
    "Hallel": "סדר הלל",
    "Maoz Tzur": "פיוט מעוז צור",
    "Ma'oz Tzur": "פיוט מעוז צור",
    "Taalumot Chokhmah on Ecclesiastes": "תעלומות חכמה על קהלת",
    "Taalumot Chokhmah": "תעלומות חכמה",
    "Pesach Haggadah": "הגדה של פסח",
    "Pesach Haggadah, Maggid": "הגדה של פסח, מגיד",
    "Machzor Rosh Hashanah Ashkenaz": "מחזור ראש השנה (אשכנז)",
    "Machzor Rosh Hashanah": "מחזור ראש השנה",
    "Sefer Mitzvot Gadol": 'ספר מצוות גדול (סמ"ג)',
    "Sefer Mitzvot Gadol, Positive Commandments": 'ספר מצוות גדול (סמ"ג), מצוות עשה',
    "Sefer Mitzvot Gadol, Negative Commandments": 'ספר מצוות גדול (סמ"ג), מצוות לא תעשה',
    "Sefer Mitzvot Gadol, Rabbinic Commandments": 'ספר מצוות גדול (סמ"ג), מצוות דרבנן',
    "Duties of the Heart, Fifth Treatise on Devotion of All Deeds": "חובות הלבבות, שער יחוד המעשה",
    "Duties of the Heart, Fifth Treatise on Devotion": "חובות הלבבות, שער יחוד המעשה",
    "Pnei Yehoshua": "פני יהושע",
    "Chiddushei HaRan": 'חידושי הר"ן',
    "Ritva": 'ריטב"א',
    "Zakhor VeShamor": "זכור ושמור",
    "Yosippon": "ספר יוסיפון",
    "Sefer Yosippon": "ספר יוסיפון",
    "Seder Olam Rabbah": "סדר עולם רבה",
    "Mekhilta DeRabbi Shimon bar Yochai": "מכילתא דרבי שמעון בר יוחאי",
    "Mekhilta d'Rabbi Shimon bar Yochai": "מכילתא דרבי שמעון בר יוחאי",
    "Chiddushei Halachot": "חדושי הלכות מהרש\"א",
    "Chiddushei Halakhot": "חדושי הלכות מהרש\"א",
}

# Explicit book metadata for reverse source index & SQLite categorization:
# prefix -> (corpus_id, slug_override_or_None, title_he_for_sources_index, canonical_order)
BOOK_ORDER_META: dict[str, tuple[str, str | None, str, int]] = {
    **{k: ("tanach", None, v[0], v[1]) for k, v in TANACH_BOOKS_HE.items()},
    "Berakhot": ("bavli", "berakhot", "ברכות", 1),
    "Shabbat": ("bavli", "shabbat", "שבת", 2),
    "Eruvin": ("bavli", "eruvin", "עירובין", 3),
    "Pesachim": ("bavli", "pesachim", "פסחים", 4),
    "Rosh Hashanah": ("bavli", "rosh-hashanah", "ראש השנה", 5),
    "Yoma": ("bavli", "yoma", "יומא", 6),
    "Sukkah": ("bavli", "sukkah", "סוכה", 7),
    "Beitzah": ("bavli", "beitzah", "ביצה", 8),
    "Taanit": ("bavli", "taanit", "תענית", 9),
    "Megillah": ("bavli", "megillah", "מגילה", 10),
    "Moed Katan": ("bavli", "moed-katan", "מועד קטן", 11),
    "Chagigah": ("bavli", "chagigah", "חגיגה", 12),
    "Yevamot": ("bavli", "yevamot", "יבמות", 13),
    "Ketubot": ("bavli", "ketubot", "כתובות", 14),
    "Nedarim": ("bavli", "nedarim", "נדרים", 15),
    "Nazir": ("bavli", "nazir", "נזיר", 16),
    "Sotah": ("bavli", "sotah", "סוטה", 17),
    "Gittin": ("bavli", "gittin", "גיטין", 18),
    "Kiddushin": ("bavli", "kiddushin", "קידושין", 19),
    "Bava Kamma": ("bavli", "bava-kamma", "בבא קמא", 20),
    "Bava Metzia": ("bavli", "bava-metzia", "בבא מציעא", 21),
    "Bava Batra": ("bavli", "bava-batra", "בבא בתרא", 22),
    "Sanhedrin": ("bavli", "sanhedrin", "סנהדרין", 23),
    "Makkot": ("bavli", "makkot", "מכות", 24),
    "Shevuot": ("bavli", "shevuot", "שבועות", 25),
    "Avodah Zarah": ("bavli", "avodah-zarah", "עבודה זרה", 26),
    "Zevachim": ("bavli", "zevachim", "זבחים", 27),
    "Menachot": ("bavli", "menachot", "מנחות", 28),
    "Chullin": ("bavli", "chullin", "חולין", 29),
    "Bekhorot": ("bavli", "bekhorot", "בכורות", 30),
    "Arakhin": ("bavli", "arakhin", "ערכין", 31),
    "Temurah": ("bavli", "temurah", "תמורה", 32),
    "Keritot": ("bavli", "keritot", "כריתות", 33),
    "Tamid": ("bavli", "tamid", "תמיד", 34),
    "Niddah": ("bavli", "niddah", "נדה", 35),
    "Tractate Derekh Eretz Zuta": ("bavli", "derekh-eretz-zuta", "מסכת דרך ארץ זוטא", 36),
    "Tractate Kallah": ("bavli", "tractate-kallah", "מסכת כלה", 37),
    "Tractate Kallah Rabbati": ("bavli", "tractate-kallah-rabbati", "מסכת כלה רבתי", 38),
    "Tractate Soferim": ("bavli", "tractate-soferim", "מסכת סופרים", 39),
    "Avot DeRabbi Natan": ("bavli", "avot-derabbi-natan", "אבות דרבי נתן", 40),
    "Pirkei Avot": ("mishnah_tosefta", "pirkei-avot", "פרקי אבות", 1),
    "Mishnah ": ("mishnah_tosefta", None, "משנה", 2),
    "Jerusalem Talmud ": ("yerushalmi", None, "תלמוד ירושלמי", 1),
    # Midrashim (always matched before Tanach thanks to longest-prefix ordering!)
    "Bereishit Rabbah": ("midrash_aggadah", "bereshit-rabbah", "בראשית רבה", 1),
    "Bereshit Rabbah": ("midrash_aggadah", "bereshit-rabbah", "בראשית רבה", 1),
    "Shemot Rabbah": ("midrash_aggadah", "shemot-rabbah", "שמות רבה", 2),
    "Vayikra Rabbah": ("midrash_aggadah", "vayikra-rabbah", "ויקרא רבה", 3),
    "Bamidbar Rabbah": ("midrash_aggadah", "bamidbar-rabbah", "במדבר רבה", 4),
    "Devarim Rabbah": ("midrash_aggadah", "devarim-rabbah", "דברים רבה", 5),
    "Shir HaShirim Rabbah": ("midrash_aggadah", "shir-hashirim-rabbah", "שיר השירים רבה", 6),
    "Ruth Rabbah": ("midrash_aggadah", "ruth-rabbah", "רות רבה", 7),
    "Eikhah Rabbah": ("midrash_aggadah", "eichah-rabbah", "איכה רבה", 8),
    "Eichah Rabbah": ("midrash_aggadah", "eichah-rabbah", "איכה רבה", 8),
    "Kohelet Rabbah": ("midrash_aggadah", "kohelet-rabbah", "קהלת רבה", 9),
    "Esther Rabbah": ("midrash_aggadah", "esther-rabbah", "אסתר רבה", 10),
    "Midrash Tanchuma Buber": ("midrash_aggadah", "midrash-tanchuma-buber", "מדרש תנחומא (בובר)", 12),
    "Midrash Tanchuma": ("midrash_aggadah", "midrash-tanchuma", "מדרש תנחומא", 11),
    "Pesikta Rabbati": ("midrash_aggadah", "pesikta-rabbati", "פסיקתא רבתי", 13),
    "Pesikta DeRav Kahana": ("midrash_aggadah", "pesikta-derav-kahana", "פסיקתא דרב כהנא", 14),
    "Pirkei DeRabbi Eliezer": ("midrash_aggadah", "pirkei-derabbi-eliezer", "פרקי דרבי אליעזר", 15),
    "Midrash Tehillim": ("midrash_aggadah", "midrash-tehillim", "מדרש תהלים", 16),
    "Midrash Mishlei": ("midrash_aggadah", "midrash-mishlei", "מדרש משלי", 17),
    "Midrash Shmuel": ("midrash_aggadah", "midrash-shmuel", "מדרש שמואל", 18),
    "Aggadat Bereshit": ("midrash_aggadah", "aggadat-bereshit", "אגדת בראשית", 19),
    "Bereshit Rabbati": ("midrash_aggadah", "bereshit-rabbati", "בראשית רבתי", 20),
    "Seder Olam Rabbah": ("midrash_aggadah", "seder-olam-rabbah", "סדר עולם רבה", 21),
    "Midrash Aggadah": ("midrash_aggadah", "midrash-aggadah", "מדרש אגדה", 22),
    "Yalkut Shimoni on Torah": ("midrash_aggadah", "yalkut-shimoni-on-torah", "ילקוט שמעוני על התורה", 23),
    "Yalkut Shimoni on Nach": ("midrash_aggadah", "yalkut-shimoni-on-nach", "ילקוט שמעוני על נ\"ך", 24),
    "Mekhilta DeRabbi Yishmael": ("midrash_halacha", "mekhilta-derabbi-yishmael", "מכילתא דרבי ישמעאל", 1),
    "Mekhilta d'Rabbi Yishmael": ("midrash_halacha", "mekhilta-derabbi-yishmael", "מכילתא דרבי ישמעאל", 1),
    "Mekhilta DeRabbi Shimon Ben Yochai": ("midrash_halacha", "mekhilta-drashbi", "מכילתא דרבי שמעון בר יוחאי", 2),
    "Sifra": ("midrash_halacha", "sifra", "ספרא", 3),
    "Sifrei Bamidbar": ("midrash_halacha", "sifrei-bamidbar", "ספרי במדבר", 4),
    "Sifrei Devarim": ("midrash_halacha", "sifrei-devarim", "ספרי דברים", 5),
    # Zohar & Kabbalah
    "Zohar Chadash": ("zohar_kabbalah", "zohar-chadash", "זוהר חדש", 2),
    "Zohar": ("zohar_kabbalah", "zohar", "זוהר הקדוש", 1),
    "Tikkunei Zohar": ("zohar_kabbalah", "tikkunei-zohar", "תיקוני זוהר", 3),
    "Pri Etz Chaim": ("zohar_kabbalah", "pri-etz-chaim", "פרי עץ חיים", 4),
    "Sha'ar HaKavanot": ("zohar_kabbalah", "sha-ar-hakavanot", "שער הכוונות", 5),
    "Sha'ar HaPesukim": ("zohar_kabbalah", "sha-ar-hapesukim", "שער הפסוקים", 6),
    "Sha'ar HaGilgulim": ("zohar_kabbalah", "sha-ar-hagilgulim", "שער הגלגולים", 7),
    "Sha'ar HaMitzvot": ("zohar_kabbalah", "sha-ar-hamitzvot", "שער המצוות", 8),
    "Megalleh Amukkot": ("zohar_kabbalah", "megalleh-amukkot", "מגלה עמוקות", 9),
    "Etz Chaim": ("zohar_kabbalah", "etz-chaim", "עץ חיים", 10),
    "Sefer Etz Chaim": ("zohar_kabbalah", "etz-chaim", "ספר עץ חיים", 10),
    "Pardes Rimmonim": ("zohar_kabbalah", "pardes-rimmonim", "פרדס רימונים", 11),
    "Tomer Devorah": ("zohar_kabbalah", "tomer-devorah", "תומר דבורה", 12),
    "Da'at Tevunot": ("zohar_kabbalah", "daat-tevunot", "דעת תבונות", 13),
    "Reshit Chokhmah": ("zohar_kabbalah", "reshit-chokhmah", "ראשית חכמה", 14),
    # Rishonim & Poskim
    **{f"Onkelos {k}": ("rishonim", f"onkelos-{k.lower()}", f"תרגום אונקלוס על {v[0]}", 1) for k, v in TANACH_BOOKS_HE.items() if v[1] <= 5},
    "Targum Jonathan": ("rishonim", "targum-jonathan", "תרגום יונתן", 1),
    "Rashi on Genesis": ("rishonim", "rashi-on-genesis", "רש\"י על בראשית", 1),
    "Rashi on Shabbat": ("rishonim", "rashi-on-shabbat", "רש\"י על שבת", 2),
    "Tosafot on Shabbat": ("rishonim", "tosafot-on-shabbat", "תוספות על שבת", 3),
    "Ramban on Genesis": ("rishonim", "ramban-on-genesis", "רמב\"ן על בראשית", 4),
    "Ramban on Exodus": ("rishonim", "ramban-on-exodus", "רמב\"ן על שמות", 4),
    "Ramban on Leviticus": ("rishonim", "ramban-on-leviticus", "רמב\"ן על ויקרא", 4),
    "Ramban on Numbers": ("rishonim", "ramban-on-numbers", "רמב\"ן על במדבר", 4),
    "Ramban on Deuteronomy": ("rishonim", "ramban-on-deuteronomy", "רמב\"ן על דברים", 4),
    "Radak": ("rishonim", "radak", "רד\"ק", 5),
    "Sforno": ("rishonim", "sforno", "ספורנו", 6),
    "Rabbeinu Bahya": ("rishonim", "rabbeinu-bahya", "רבנו בחיי", 6),
    "Ba'al HaTurim": ("rishonim", "baal-haturim", "בעל הטורים", 6),
    "Baal HaTurim": ("rishonim", "baal-haturim", "בעל הטורים", 6),
    "Mizrachi": ("rishonim", "mizrachi", "מזרחי", 6),
    "Meiri": ("rishonim", "meiri", "מאירי", 6),
    "Ritva": ("rishonim", "ritva", "ריטב\"א", 6),
    "Ran": ("rishonim", "ran", "ר\"ן", 6),
    "Derashot HaRan": ("rishonim", "derashot-haran", "דרשות הר\"ן", 7),
    "Chiddushei HaRan": ("rishonim", "chiddushei-haran", "חידושי הר\"ן", 6),
    "Chiddushei HaRashba": ("rishonim", "chiddushei-harashba", "חידושי הרשב\"א", 6),
    "Milchemet Hashem": ("rishonim", "milchemet-hashem", "מלחמת השם", 6),
    "Milchamot Hashem": ("rishonim", "milchemet-hashem", "מלחמת השם", 6),
    "Rambam on Mishnah": ("rishonim", "rambam-on-mishnah", "רמב\"ם על המשנה", 7),
    "Matnot Kehunah": ("rishonim", "matnot-kehunah", "מתנות כהונה", 8),
    "Mivchar HaPeninim": ("rishonim", "mivchar-hapeninim", "מבחר הפנינים", 9),
    "Bach": ("rishonim", "bach", "ב\"ח", 12),
    "Bayit Chadash": ("rishonim", "bach", "ב\"ח", 12),
    "Derishah": ("rishonim", "derishah", "דרישה", 13),
    "Mahari Weil": ("rishonim", "mahari-weil", "מהר\"י וייל", 14),
    "Teshuvot HaRashba": ("rishonim", "teshuvot-harashba", "שו\"ת הרשב\"א", 14),
    "Hasagot HaRamban on Sefer HaMitzvot": ("rishonim", "hasagot-haramban-sefer-hamitzvot", "השגות הרמב\"ן על ספר המצוות", 8),
    "Mishneh Torah": ("rishonim", "mishneh-torah", "רמב\"ם משנה תורה", 7),
    "Hasagot HaRa'avad on Mishneh Torah": ("rishonim", "hasagot-haraavad", "השגות הראב\"ד על משנה תורה", 8),
    "Kuzari": ("rishonim", "kuzari", "ספר הכוזרי", 9),
    "Duties of the Heart": ("rishonim", "chovot-halevavot", "חובות הלבבות", 9),
    "Chovot HaLevavot": ("rishonim", "chovot-halevavot", "חובות הלבבות", 9),
    "Sefer HaIkkarim": ("rishonim", "sefer-haikkarim", "ספר העקרים", 9),
    "Akeidat Yitzchak": ("rishonim", "akeidat-yitzchak", "עקידת יצחק", 10),
    "Sefer HaChinukh": ("rishonim", "sefer-hachinukh", "ספר החינוך", 10),
    "Tur, Orach Chaim": ("rishonim", "tur-orach-chaim", "טור, אורח חיים", 11),
    "Tur": ("rishonim", "tur", "טור", 11),
    "Beit Yosef": ("rishonim", "beit-yosef", "בית יוסף", 12),
    "Shulchan Arukh, Orach Chayim": ("rishonim", "shulchan-arukh-orach-chayim", "שולחן ערוך, אורח חיים", 13),
    "Shulchan Arukh": ("rishonim", "shulchan-arukh", "שולחן ערוך", 13),
    "Magen Avraham": ("rishonim", "magen-avraham", "מגן אברהם", 14),
    "Kli Yakar": ("rishonim", "kli-yakar", "כלי יקר", 15),
    "Or HaChaim": ("rishonim", "or-hachaim", "אור החיים הקדוש", 16),
    "Haamek Davar": ("rishonim", "haamek-davar", "העמק דבר", 17),
    "Meshech Chokhmah": ("rishonim", "meshech-chokhmah", "משך חכמה", 18),
    "Mesillat Yesharim": ("rishonim", "mesillat-yesharim", "מסילת ישרים", 19),
    "Derekh Hashem": ("rishonim", "derekh-hashem", "דרך ה'", 19),
    "Nefesh HaChayim": ("rishonim", "nefesh-hachayim", "נפש החיים", 20),
    "Parashat Derakhim": ("rishonim", "parashat-derakhim", "פרשת דרכים", 17),
    "Ein Yaakov": ("rishonim", "ein-yaakov", "עין יעקב", 18),
    # Maharal
    "Netzach Yisrael": ("maharal", "netzach-yisrael", "נצח ישראל", 1),
    "Gevurot Hashem": ("maharal", "gevurot-hashem", "גבורות ה'", 2),
    "Ner Mitzvah": ("maharal", "ner-mitzvah", "נר מצוה", 3),
    "Gur Aryeh": ("maharal", "gur-aryeh", "גור אריה", 4),
    "Tiferet Yisrael": ("maharal", "tiferet-yisrael", "תפארת ישראל", 5),
    "Derech Chaim": ("maharal", "derech-chaim", "דרך חיים", 6),
    "Derekh Chaim": ("maharal", "derech-chaim", "דרך חיים", 6),
    "Derekh Chayyim": ("maharal", "derech-chaim", "דרך חיים", 6),
    "Derekh Chayim": ("maharal", "derech-chaim", "דרך חיים", 6),
    "Netivot Olam": ("maharal", "netivot-olam", "נתיבות עולם", 7),
    "Chidushei Agadot": ("maharal", "chidushei-agadot", "חידושי אגדות מהר\"ל", 8),
    "Chiddushei Agadot": ("maharal", "chidushei-agadot", "חידושי אגדות מהר\"ל", 8),
    "Chiddushei Aggadot": ("maharal", "chidushei-agadot", "חידושי אגדות מהר\"ל", 8),
    "Or Chadash": ("maharal", "or-chadash", "אור חדש", 9),
    "Ohr Chadash": ("maharal", "or-chadash", "אור חדש", 9),
    "Be'er HaGolah": ("maharal", "beer-hagolah", "באר הגולה", 10),
    "Alshich": ("rishonim", "alshich", "אלשיך (תורת משה)", 16),
    "Torat Moshe": ("rishonim", "alshich", "אלשיך (תורת משה)", 16),
    "Abarbanel": ("rishonim", "abarbanel", "אברבנאל", 16),
    "Chatam Sofer": ("chassidus_acharonim", "chatam-sofer", "חתם סופר", 20),
    "Ketav Sofer": ("chassidus_acharonim", "ketav-sofer", "כתב סופר", 20),
    "Malbim": ("rishonim", "malbim", "מלבי\"ם", 19),
    "Iyun Yaakov": ("rishonim", "iyun-yaakov", "עיון יעקב", 18),
    "Etz Yosef": ("rishonim", "etz-yosef", "עץ יוסף", 18),
    "Minchat Chinukh": ("rishonim", "minchat-chinukh", "מנחת חינוך", 10),
    "Kol Simchah": ("chassidus_acharonim", "kol-simchah", "קול שמחה", 6),
    "Amud HaEmet": ("chassidus_acharonim", "amud-haemet", "עמוד האמת", 7),
    "Agra DeKallah": ("chassidus_acharonim", "agra-dekallah", "אגרא דכלה", 4),
    "Agra DeKala": ("chassidus_acharonim", "agra-dekallah", "אגרא דכלה", 4),
    "Avnei Nezer": ("chassidus_acharonim", "avnei-nezer", "אבני נזר", 1),
    "Eglei Tal": ("chassidus_acharonim", "eglei-tal", "אגלי טל", 1),
    "Shem MiShmuel": ("shem_mishmuel", "shem-mishmuel", "שם משמואל", 1),
    "Pnei Yehoshua": ("chassidus_acharonim", "pnei-yehoshua", "פני יהושע", 21),
    "Sha'agat Aryeh": ("chassidus_acharonim", "shaagat-aryeh", "שאגת אריה", 22),
    "Panim Yafot": ("chassidus_acharonim", "panim-yafot", "פנים יפות", 23),
    "Megillat Antiochus": ("midrash_aggadah", "megillat-antiochus", "מגילת אנטיוכוס", 25),
    "Otzar Midrashim": ("midrash_aggadah", "otzar-midrashim", "אוצר מדרשים", 26),
    "Sefer HaYashar": ("rishonim", "sefer-hayashar", "ספר הישר", 19),
    "Yosippon": ("acharonim_chassidus", "sefer-yosippon", "ספר יוסיפון", 30),
    "Sefer Yosippon": ("acharonim_chassidus", "sefer-yosippon", "ספר יוסיפון", 30),
    "Seder Olam Rabbah": ("midrash_aggadah", "seder-olam-rabbah", "סדר עולם רבה", 27),
    "Mekhilta DeRabbi Shimon bar Yochai": ("midrash_halacha", "mekhilta-derabbi-shimon", "מכילתא דרבי שמעון בר יוחאי", 3),
    "Chiddushei Halachot": ("bavli", "chiddushei-halachot-maharsha", "חדושי הלכות מהרש\"א", 42),
    "Sefer Mitzvot Gadol": ("rishonim", "sefer-mitzvot-gadol", 'ספר מצוות גדול (סמ"ג)', 8),
    "Sefer HaIttur": ("rishonim", "sefer-haittur", "ספר העיטור", 10),
    "Siddur Ashkenaz": ("rishonim", "siddur-ashkenaz", "סידור ותפילה", 21),
    "Siddur Sefard": ("rishonim", "siddur-sefard", "סידור ותפילה", 21),
    "Hallel": ("rishonim", "hallel", "סדר הלל", 21),
    "Maoz Tzur": ("rishonim", "piyut-maoz-tzur", "פיוט מעוז צור", 21),
    "Ma'oz Tzur": ("rishonim", "piyut-maoz-tzur", "פיוט מעוז צור", 21),
    "Taalumot Chokhmah": ("chassidus_acharonim", "taalumot-chokhmah", "תעלומות חכמה", 24),
    "Pesach Haggadah": ("rishonim", "pesach-haggadah", "הגדה של פסח", 22),
    "Machzor Rosh Hashanah": ("rishonim", "machzor-rosh-hashanah", "מחזור ראש השנה", 23),
    "Sha'arei Orah": ("zohar_kabbalah", "shaarei-orah", "שערי אורה", 15),
    "Shaarei Orah": ("zohar_kabbalah", "shaarei-orah", "שערי אורה", 15),
    # Chassidus & Acharonim
    "Shenei Luchot HaBerit": ("chassidus_acharonim", "shenei-luchot-haberit", "שני לוחות הברית (של\"ה)", 1),
    "Shenei Luchot HaBrit": ("chassidus_acharonim", "shenei-luchot-haberit", "שני לוחות הברית (של\"ה)", 1),
    "Avodat Yisrael": ("chassidus_acharonim", "avodat-yisrael", "עבודת ישראל", 2),
    "Maor VaShemesh": ("chassidus_acharonim", "maor-vashemesh", "מאור ושמש", 3),
    "Bnei Yissaschar": ("chassidus_acharonim", "bnei-yissaschar", "בני יששכר", 4),
    "Yismach Moshe": ("chassidus_acharonim", "yismach-moshe", "ישמח משה", 5),
    "Derekh Mitzvotekha": ("chassidus_acharonim", "derekh-mitzvotekha", "דרך מצותיך", 6),
    "Chiddushei HaRim on Torah": ("chassidus_acharonim", "chiddushei-harim-on-torah", "חידושי הרי\"ם על התורה", 7),
    "Chiddushei HaRim": ("chassidus_acharonim", "chiddushei-harim", "חידושי הרי\"ם", 7),
    "Tiferet Shlomo": ("chassidus_acharonim", "tiferet-shlomo", "תפארת שלמה", 8),
    "Beit Yaakov on Torah": ("chassidus_acharonim", "beit-yaakov-on-torah", "בית יעקב על התורה", 9),
    "Sefat Emet": ("chassidus_acharonim", "sefat-emet", "שפת אמת", 10),
    "Peri Tzadik": ("chassidus_acharonim", "peri-tzadik", "פרי צדיק", 11),
    "Pri Tzadik": ("chassidus_acharonim", "peri-tzadik", "פרי צדיק", 11),
    "Pri Tzaddik": ("chassidus_acharonim", "peri-tzadik", "פרי צדיק", 11),
    "Kedushat Levi": ("chassidus_acharonim", "kedushat-levi", "קדושת לוי", 12),
    "Noam Elimelech": ("chassidus_acharonim", "noam-elimelech", "נועם אלימלך", 13),
    "Noam Elimelekh": ("chassidus_acharonim", "noam-elimelech", "נועם אלימלך", 13),
    "Mei HaShiloach": ("chassidus_acharonim", "mei-hashiloach", "מי השילוח", 14),
    "Me'or Einayim": ("chassidus_acharonim", "meor-einayim", "מאור עינים", 15),
    "Degel Machaneh Ephraim": ("chassidus_acharonim", "degel-machaneh-ephraim", "דגל מחנה אפרים", 16),
    "Ohev Yisrael": ("chassidus_acharonim", "ohev-yisrael", "אוהב ישראל", 17),
    "Torah Or": ("chassidus_acharonim", "torah-or", "תורה אור", 18),
    "Torah Ohr": ("chassidus_acharonim", "torah-or", "תורה אור", 18),
    "Likkutei Torah": ("chassidus_acharonim", "likkutei-torah", "ליקוטי תורה", 19),
    "Tanya": ("chassidus_acharonim", "tanya", "תניא", 20),
}

SORTED_CANONICAL_PREFIXES = sorted(CANONICAL_PREFIX_HE.items(), key=lambda kv: len(kv[0]), reverse=True)
SORTED_BOOK_META_PREFIXES = sorted(BOOK_ORDER_META.items(), key=lambda kv: len(kv[0]), reverse=True)
SORTED_BAVLI_PREFIXES = sorted(BAVLI_TRACTATES_HE.items(), key=lambda kv: len(kv[0]), reverse=True)

_CACHE_LOADED = False
_EXACT_HE_REFS: dict[str, str] = {}
_PREFIX_HE_MAP: dict[str, str] = {}


def is_non_classical_ref(sefaria_ref: str) -> bool:
    """Return True if a Sefaria ref belongs to a blacklisted modern/duplicate work."""
    ext_prov, _ = strip_external_ref_prefix(sefaria_ref)
    if ext_prov is not None:
        return False
    low = (sefaria_ref or "").strip().lower()
    if not low:
        return False
    return any(tok in low for tok in NON_CLASSICAL_BLACKLIST)


def int_to_hebrew_gematria(n: int) -> str:
    """Format positive integer n into standard Hebrew gematria with geresh/gershayim."""
    if n <= 0:
        return str(n)
    vals = [
        (400, "ת"), (300, "ש"), (200, "ר"), (100, "ק"),
        (90, "צ"), (80, "פ"), (70, "ע"), (60, "ס"), (50, "נ"),
        (40, "מ"), (30, "ל"), (20, "כ"), (10, "י"),
        (9, "ט"), (8, "ח"), (7, "ז"), (6, "ו"), (5, "ה"),
        (4, "ד"), (3, "ג"), (2, "ב"), (1, "א"),
    ]
    out: list[str] = []
    rem = n
    while rem > 0:
        if rem == 15:
            out.append("טו")
            break
        if rem == 16:
            out.append("טז")
            break
        for v, ch in vals:
            if rem >= v:
                out.append(ch)
                rem -= v
                break
    s = "".join(out)
    if len(s) == 1:
        return s + "׳"
    return s[:-1] + "״" + s[-1]


def format_sec_nums_he(sec_str: str) -> str:
    """Convert Sefaria numeric/range locators (e.g. '9:2', '1:20-2:28') into gematria."""
    if not sec_str:
        return ""
    s = sec_str.strip()
    if "-" in s or "–" in s:
        parts = re.split(r"[-–]", s, maxsplit=1)
        if len(parts) == 2:
            left = format_sec_nums_he(parts[0])
            right = format_sec_nums_he(parts[1])
            return f"{left}–{right}" if right else left
    segs = [p.strip() for p in s.split(":") if p.strip()]
    out_segs: list[str] = []
    for p in segs:
        if p.isdigit():
            out_segs.append(int_to_hebrew_gematria(int(p)))
        else:
            m = re.match(r"^(\d+)([ab])$", p)
            if m:
                daf = int_to_hebrew_gematria(int(m.group(1)))
                am = "ע״א" if m.group(2) == "a" else "ע״ב"
                out_segs.append(f"{daf} {am}")
            else:
                out_segs.append(p)
    return ":".join(out_segs)


def _extract_index_title_pair(node: dict[str, Any]) -> tuple[str, str]:
    """Extract primary (en, he) titles from a Sefaria index schema node."""
    titles = node.get("titles") or []
    shared = (node.get("sharedTitle") or "").strip()
    en = (
        (node.get("title") or "").strip()
        or shared
        or next((t.get("text", "") for t in titles if t.get("lang") == "en" and t.get("primary")), "")
        or next((t.get("text", "") for t in titles if t.get("lang") == "en"), "")
        or (node.get("key") or "").strip()
    )
    he = (
        (node.get("heTitle") or "").strip()
        or next((t.get("text", "") for t in titles if t.get("lang") == "he" and t.get("primary")), "")
        or next((t.get("text", "") for t in titles if t.get("lang") == "he"), "")
        or SHARED_TITLES_HE.get(shared, "")
        or SHARED_TITLES_HE.get(en, "")
    )
    return en.strip(), he.strip()


def _walk_schema_node(node: dict[str, Any], en_prefix: str = "", he_prefix: str = "") -> None:
    en_t, he_t = _extract_index_title_pair(node)
    if node.get("isDefault") or (en_t == "default" and not he_t):
        full_en, full_he = en_prefix, he_prefix
    else:
        full_en = f"{en_prefix}, {en_t}" if en_prefix and en_t else (en_t or en_prefix)
        full_he = f"{he_prefix}, {he_t}" if he_prefix and he_t else (he_t or he_prefix)
    if full_en and full_he and not ASCII_ALPHA_RE.search(full_he):
        _PREFIX_HE_MAP.setdefault(full_en, full_he)
    for child in node.get("nodes", []) or []:
        _walk_schema_node(child, full_en, full_he)


def _strip_html(s: str) -> str:
    return DOUBLE_SPACE_RE.sub(" ", HTML_RE.sub("", s)).strip()


def _load_local_cache(force: bool = False) -> None:
    """Lazy-load exact Sefaria Hebrew refs and index schema hierarchies from local cache."""
    global _CACHE_LOADED
    if _CACHE_LOADED and not force:
        return
    _CACHE_LOADED = True

    if DB_PATH.exists():
        try:
            conn = sqlite3.connect(str(DB_PATH))
            has_shr = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='seg_he_refs'"
            ).fetchone()
            if has_shr:
                for sref, href in conn.execute("SELECT sefaria_ref, he_ref FROM seg_he_refs"):
                    if sref and href and not ASCII_ALPHA_RE.search(href):
                        _EXACT_HE_REFS[sref] = href
            cols = {r[1] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
            if "he_ref" in cols:
                for sref, href in conn.execute("SELECT sefaria_ref, he_ref FROM segments WHERE he_ref != ''"):
                    if sref and href and not ASCII_ALPHA_RE.search(href):
                        _EXACT_HE_REFS[sref] = href
            conn.close()
        except Exception:
            pass

    if not RAW_DIR.exists():
        return

    # Index JSON trees (both root index_*.json and vague_sources/indexes/*.json)
    idx_files = list(RAW_DIR.glob("index_*.json")) + list((RAW_DIR / "vague_sources" / "indexes").glob("*.json"))
    for jf in idx_files:
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and "schema" in data:
            _walk_schema_node(data["schema"])

    # Text JSON payloads (corpus/*.json + vague_sources/texts/*.json)
    txt_files = list((RAW_DIR / "corpus").glob("*.json")) + list((RAW_DIR / "vague_sources" / "texts").glob("*.json"))
    for tf in txt_files:
        try:
            data = json.loads(tf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for ek, hk in (("ref", "heRef"), ("sectionRef", "heSectionRef"), ("indexTitle", "heTitle")):
            ev = (data.get(ek) or "").strip()
            hv = _strip_html(data.get(hk) or "")
            if ev and hv and not ASCII_ALPHA_RE.search(hv):
                if ek == "indexTitle":
                    _PREFIX_HE_MAP.setdefault(ev, hv)
                else:
                    _EXACT_HE_REFS.setdefault(ev, hv)

    # Link & cocitation JSON payloads (`sourceHeRef` / `heRef` / `collectiveTitle.he`)
    link_files = list(RAW_DIR.glob("shem_mishmuel_*_links.json")) + list((RAW_DIR / "cocitations").glob("*.json"))
    for lf in link_files:
        try:
            raw = json.loads(lf.read_text(encoding="utf-8"))
        except Exception:
            continue
        items = raw if isinstance(raw, list) else (raw.get("links", []) if isinstance(raw, dict) else [])
        for lk in items:
            if not isinstance(lk, dict):
                continue
            ev = (lk.get("sourceRef") or lk.get("ref") or "").strip()
            hv = _strip_html(lk.get("sourceHeRef") or lk.get("heRef") or "")
            if ev and hv and not ASCII_ALPHA_RE.search(hv):
                _EXACT_HE_REFS.setdefault(ev, hv)
            ct = lk.get("collectiveTitle")
            if isinstance(ct, dict) and ct.get("en") and ct.get("he") and not ASCII_ALPHA_RE.search(ct["he"]):
                _PREFIX_HE_MAP.setdefault(ct["en"].strip(), _strip_html(ct["he"]))


def _normalize_hebrew_ref(raw_he: str, sefaria_ref: str = "") -> str:
    """Apply canonical Hebrew ref punctuation and prefix rules."""
    s = HTML_RE.sub("", raw_he).strip()
    # Mishneh Torah -> רמב"ם
    s = re.sub(r"^משנה תורה,\s*הלכות\b", 'רמב"ם, הלכות', s)
    s = re.sub(r"^משנה תורה,\s*", 'רמב"ם, ', s)
    # Zohar normalization
    s = re.sub(r"^ספר הזהר,\s*", "זוהר הקדוש, ", s)
    s = re.sub(r"^(?:ספר ה?זוהר|הזהר|זוהר),\s*", "זוהר הקדוש, ", s)
    if sefaria_ref.startswith("Zohar, ") and s.startswith("זוהר הקדוש ") and not s.startswith("זוהר הקדוש, "):
        s = "זוהר הקדוש, " + s[len("זוהר הקדוש "):]
    if sefaria_ref.startswith("Midrash Tanchuma, ") and s.startswith("מדרש תנחומא ") and not s.startswith("מדרש תנחומא, "):
        s = "מדרש תנחומא, " + s[len("מדרש תנחומא "):]
    if sefaria_ref.startswith("Midrash Tanchuma Buber, ") and s.startswith("מדרש תנחומא (בובר) ") and not s.startswith("מדרש תנחומא (בובר), "):
        s = "מדרש תנחומא (בובר), " + s[len("מדרש תנחומא (בובר) "):]
    # Replace Sefaria colon between a non-numeral word and a Hebrew numeral while keeping פרק:פסוק colons
    s = re.sub(r"(^|[\s,])([^\s,:׳״]+):(?=[\u05D0-\u05EA])", r"\1\2 ", s)
    # Use consistent typographic en-dash in Hebrew numeral ranges (e.g. א׳:כ׳–ב׳:כ״ח, נ״א:תשל״ד–תשמ״ג)
    s = re.sub(
        r"([\u05D0-\u05EA׳״]+)-([\u05D0-\u05EA׳״]+)",
        lambda m: f"{m.group(1)}–{m.group(2)}"
        if ("׳" in m.group(1) or "״" in m.group(1) or "׳" in m.group(2) or "״" in m.group(2))
        else m.group(0),
        s,
    )
    # Clean trailing commas/double spaces
    s = DOUBLE_SPACE_RE.sub(" ", s).strip().rstrip(",")
    return s


def _split_prefix_and_locator(sefaria_ref: str) -> tuple[str, str]:
    """Split a Sefaria ref into (text_prefix, trailing_numeric_or_range_locator)."""
    s = sefaria_ref.strip()
    # Special case: Gevurot Hashem intro or numbered section at tail, e.g. '... 9:2' or '... 1:20-2:28' or 'Zohar 1:122a'
    m = re.match(r"^(.*?)[\s,]+(\d+(?:[ab])?(?::\d+[ab]?)*(?:\s*[-–]\s*\d+(?:[ab])?(?::\d+[ab]?)*)?)$", s)
    if m and m.group(1).strip():
        return m.group(1).strip().rstrip(","), m.group(2).strip()
    return s, ""


def _resolve_prefix_he(en_prefix: str) -> str | None:
    """Resolve an English Sefaria node path to Hebrew via tables, commentarial rule, and local cache."""
    clean_p = en_prefix.strip().rstrip(",")
    if clean_p in CANONICAL_PREFIX_HE:
        return CANONICAL_PREFIX_HE[clean_p]
    if clean_p in _PREFIX_HE_MAP and not ASCII_ALPHA_RE.search(_PREFIX_HE_MAP[clean_p]):
        return _PREFIX_HE_MAP[clean_p]

    # "<Commentator> on <BaseWork>" rule (e.g. Rashi on Genesis, Kli Yakar on Exodus)
    m_on = re.match(r"^([^,]+?)\s+on\s+(.+)$", clean_p)
    if m_on:
        comm_en, base_en = m_on.group(1).strip(), m_on.group(2).strip()
        comm_he = COMMENTATOR_PREFIXES_HE.get(comm_en)
        base_he = _resolve_prefix_he(base_en)
        if comm_he and base_he:
            return f"{comm_he} על {base_he}"

    # Compositional comma resolution (e.g. 'Zohar, Beshalach', 'Sefat Emet, Genesis, For Chanuka')
    if "," in clean_p:
        parts = [p.strip() for p in clean_p.split(",") if p.strip()]
        # Try longest known prefix among leading comma slices
        for split_i in range(len(parts) - 1, 0, -1):
            head_en = ", ".join(parts[:split_i])
            head_he = _resolve_prefix_he(head_en)
            if not head_he:
                continue
            rem_parts = parts[split_i:]
            rem_he: list[str] = []
            all_ok = True
            for rp in rem_parts:
                if rp in SHARED_TITLES_HE:
                    rem_he.append(SHARED_TITLES_HE[rp])
                elif rp in _PREFIX_HE_MAP and not ASCII_ALPHA_RE.search(_PREFIX_HE_MAP[rp]):
                    rem_he.append(_PREFIX_HE_MAP[rp])
                elif rp.isdigit():
                    rem_he.append(int_to_hebrew_gematria(int(rp)))
                elif re.match(r"^Introduction\b", rp):
                    rem_he.append("הקדמה")
                elif re.match(r"^Part\s+(\d+)$", rp):
                    rem_he.append(f"חלק {int_to_hebrew_gematria(int(rp.split()[-1]))}")
                elif re.match(r"^Gate\s+(I+|IV|V|VI*|IX|X|\d+)$", rp):
                    roman_map = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
                    g_tok = rp.split()[-1]
                    g_num = int(g_tok) if g_tok.isdigit() else roman_map.get(g_tok, 1)
                    rem_he.append(f"שער {int_to_hebrew_gematria(g_num)}")
                elif re.match(r"^Volume\s+(I+|II+|III+)$", rp):
                    vol_map = {"I": "א׳", "II": "ב׳", "III": "ג׳"}
                    rem_he.append(f"חלק {vol_map.get(rp.split()[-1], rp)}")
                elif re.match(r"^(?:Petichta|Proem)\s+(\d+)$", rp):
                    rem_he.append(f"פתיחתא {int_to_hebrew_gematria(int(rp.split()[-1]))}")
                elif re.match(r"^Principle\s+(\d+)$", rp):
                    rem_he.append(f"שורש {int_to_hebrew_gematria(int(rp.split()[-1]))}")
                elif re.match(r"^Fifth Treatise\b", rp):
                    m_n = re.search(r"(\d+)$", rp)
                    suf = f" {int_to_hebrew_gematria(int(m_n.group(1)))}" if m_n else ""
                    rem_he.append(f"שער יחוד המעשה{suf}")
                elif re.match(r"^(?:Part\s+IV|Volume\s+Two)\b", rp):
                    rem_he.append("חלק ד׳" if "IV" in rp else "חלק ב׳")
                else:
                    all_ok = False
                    break
            if all_ok and rem_he:
                return f"{head_he}, {', '.join(rem_he)}"

    # Longest exact boundary match in cached _PREFIX_HE_MAP
    for k in sorted(_PREFIX_HE_MAP.keys(), key=len, reverse=True):
        if clean_p == k:
            v = _PREFIX_HE_MAP[k]
            if not ASCII_ALPHA_RE.search(v):
                return v
    return None


def _try_resolve_bavli(sefaria_ref: str) -> str | None:
    """Format any Bavli daf ref (or <Commentator> on <BavliTractate>) cleanly."""
    for tr_en, tr_he in SORTED_BAVLI_PREFIXES:
        if not sefaria_ref.startswith(tr_en):
            continue
        rest = sefaria_ref[len(tr_en):].strip()
        m_single = re.match(r"^(\d+)([ab])(?:[:\s]+\d+(?:\s*[-–]\s*\d+)?)?$", rest)
        if m_single:
            daf = int_to_hebrew_gematria(int(m_single.group(1)))
            amud = "ע״א" if m_single.group(2) == "a" else "ע״ב"
            return f"{tr_he} {daf} {amud}"
        m_range = re.match(r"^(\d+)([ab])(?::\d+)?\s*[-–]\s*(\d+)([ab])(?::\d+)?$", rest)
        if m_range:
            d1 = int_to_hebrew_gematria(int(m_range.group(1)))
            a1 = "ע״א" if m_range.group(2) == "a" else "ע״ב"
            d2 = int_to_hebrew_gematria(int(m_range.group(3)))
            a2 = "ע״א" if m_range.group(4) == "a" else "ע״ב"
            if d1 == d2:
                return f"{tr_he} {d1} {a1}–{a2}"
            return f"{tr_he} {d1} {a1}–{d2} {a2}"

    # Match "<Commentator> on <BavliTractate> <daf><a/b>(:<seg>)*"
    m_comm = re.match(r"^([^,]+?)\s+on\s+(.+?)\s+(\d+)([ab])(?:[:\s]+(\d+(?::\d+)*))?$", sefaria_ref)
    if m_comm:
        comm_he = COMMENTATOR_PREFIXES_HE.get(m_comm.group(1).strip())
        tr_he = BAVLI_TRACTATES_HE.get(m_comm.group(2).strip())
        if comm_he and tr_he:
            daf = int_to_hebrew_gematria(int(m_comm.group(3)))
            amud = "ע״א" if m_comm.group(4) == "a" else "ע״ב"
            tail = f":{format_sec_nums_he(m_comm.group(5))}" if m_comm.group(5) else ""
            return f"{comm_he} על {tr_he} {daf} {amud}{tail}"
    return None


def _try_resolve_zohar_daf(sefaria_ref: str) -> str | None:
    """Format Zohar volume:daf refs (e.g. 'Zohar 2:85a' or 'Zohar.2.85a:4') cleanly."""
    m = re.match(r"^Zohar(?:\s+|\.)([123])[:\.](\d+)([ab])(?:[:\.](\d+(?::\d+)*))?$", sefaria_ref.strip())
    if not m:
        return None
    vol_map = {"1": "א", "2": "ב", "3": "ג"}
    vol_he = vol_map.get(m.group(1), int_to_hebrew_gematria(int(m.group(1))))
    daf_he = int_to_hebrew_gematria(int(m.group(2)))
    amud = "ע״א" if m.group(3) == "a" else "ע״ב"
    tail = f":{format_sec_nums_he(m.group(4))}" if m.group(4) else ""
    return f"זוהר הקדוש ח״{vol_he}, דף {daf_he} {amud}{tail}"


def _try_resolve_tanach_or_avot(sefaria_ref: str) -> str | None:
    """Format direct Tanakh books and Pirkei Avot with canonical titles."""
    for bk_en, (bk_he, _) in sorted(TANACH_BOOKS_HE.items(), key=lambda kv: len(kv[0]), reverse=True):
        if sefaria_ref.startswith(bk_en + " "):
            rest = sefaria_ref[len(bk_en):].strip()
            if re.match(r"^\d+(?::\d+)*(?:\s*[-–]\s*\d+(?::\d+)*)?$", rest):
                return f"{bk_he} {format_sec_nums_he(rest)}"
    if sefaria_ref.startswith("Pirkei Avot "):
        rest = sefaria_ref[len("Pirkei Avot "):].strip()
        if re.match(r"^\d+(?::\d+)*$", rest):
            return f"פרקי אבות {format_sec_nums_he(rest)}"
    return None


def is_curated_composite_ref_he(sefaria_ref: str, display_ref_he: str) -> bool:
    """
    Return True when an existing display_ref_he is an intentionally authored composite
    scholarly reference (dual sources joined with '/', ';', parentheses, or ד\"ה) that
    already passes all Hebrew & hierarchy completeness checks.
    """
    if validate_display_ref_completeness(sefaria_ref, display_ref_he) is not None:
        return False
    return any(tok in display_ref_he for tok in (" / ", "; ", "(", 'ד"ה', "ד״ה", " ויומא ", ' ורש"י '))


def validate_display_ref_completeness(sefaria_ref: str, display_ref_he: str) -> str | None:
    """
    Validate that `display_ref_he` has 0 ASCII letters, 0 double spaces, and preserves
    required multi-level Hebrew hierarchy for structured works.
    Returns None if valid, or a human-readable error message string.
    """
    sref = (sefaria_ref or "").strip()
    disp = (display_ref_he or "").strip()
    if not disp:
        return "Blank display_ref_he"
    if ASCII_ALPHA_RE.search(disp):
        return f"English ASCII letters remain in display_ref_he '{disp}' for '{sref}'"
    if DOUBLE_SPACE_RE.search(disp):
        return f"Double spaces in display_ref_he '{disp}' for '{sref}'"
    if strip_external_ref_prefix(sref)[0] is not None or sref.startswith(("Siddur Ashkenaz,", "Siddur Sefard,", "Machzor ", "Pesach Haggadah")):
        return None
    if is_non_classical_ref(sref):
        return f"Blacklisted non-classical work in sefaria_ref '{sref}'"
    if "Rabbah" in sref and "רבה" not in disp:
        return f"Midrash Rabbah missing 'רבה' in display_ref_he '{disp}' for '{sref}'"
    if sref.startswith("Mishneh Torah, "):
        if "," not in disp or ("הלכות" not in disp and "הקדמה" not in disp and "סדר התפילות" not in disp):
            return f"Mishneh Torah ref '{sref}' missing hilchot/chelek in '{disp}'"
    if sref.startswith((
        "Zohar, ",
        "Midrash Tanchuma, ",
        "Midrash Tanchuma Buber, ",
        "Shulchan Arukh, ",
        "Tur, ",
        "Chiddushei HaRim on Torah, ",
        "Gevurot Hashem, ",
        "Sha'ar HaPesukim, ",
        "Sha'ar HaKavanot, ",
        "Pri Etz Chaim, ",
    )):
        if "," not in disp:
            return f"Multi-part ref '{sref}' missing hierarchy comma in '{disp}'"
    if sref.startswith("Sefat Emet, ") and sref.count(",") >= 2:
        if disp.count(",") < 2:
            return f"Sefat Emet 3-part ref '{sref}' missing volume/parsha comma hierarchy in '{disp}'"
    return None


def resolve_hebrew_ref(sefaria_ref: str, fallback_he: str = "", allow_book_fallback: bool = False) -> str:
    """
    Resolve a Sefaria reference into complete, clean Hebrew `display_ref_he`.
    Uses zero LLM tokens and never silently strips `[A-Za-z]+`.
    When `allow_book_fallback=True` (for unreferenced secondary rows in SQLite bulk indexing),
    falls back to `<book_he> <gematria_locator>` while ensuring zero ASCII letters remain.
    """
    _load_local_cache()
    sref = (sefaria_ref or "").strip()
    if not sref:
        raise ValueError("Empty sefaria_ref")

    ext_prov, ext_body = strip_external_ref_prefix(sref)
    if ext_prov is not None:
        if not ext_body or ASCII_ALPHA_RE.search(ext_body):
            raise ValueError(f"Invalid {ext_prov} ref '{sref}'")
        return DOUBLE_SPACE_RE.sub(" ", ext_body)

    if sref in EXACT_REF_OVERRIDES:
        return EXACT_REF_OVERRIDES[sref]

    # Normalize Bavli refs cleanly first (canonical Talmud convention: שבת כ״א ע״ב)
    bavli_he = _try_resolve_bavli(sref)
    if bavli_he:
        return _normalize_hebrew_ref(bavli_he, sref)

    # Canonical Tanakh & Pirkei Avot refs
    tanach_he = _try_resolve_tanach_or_avot(sref)
    if tanach_he:
        return _normalize_hebrew_ref(tanach_he, sref)

    # Canonical Zohar volume:daf refs (e.g. Zohar 2:85a / Zohar.2.85a)
    zohar_daf_he = _try_resolve_zohar_daf(sref)
    if zohar_daf_he:
        return _normalize_hebrew_ref(zohar_daf_he, sref)

    # Split prefix and check canonical table first for uniform naming
    en_prefix, sec_tail = _split_prefix_and_locator(sref)
    if en_prefix in CANONICAL_PREFIX_HE:
        tail_he = format_sec_nums_he(sec_tail)
        cand = _normalize_hebrew_ref(f"{CANONICAL_PREFIX_HE[en_prefix]} {tail_he}".strip(), sref)
        if validate_display_ref_completeness(sref, cand) is None:
            return cand

    # Check exact local Sefaria cache match next (unless cache stripped numeric sec_tail!)
    if sref in _EXACT_HE_REFS:
        cand = _normalize_hebrew_ref(_EXACT_HE_REFS[sref], sref)
        cache_tail_has_locus = bool(re.search(r"[׳״]", cand.split(",")[-1]))
        if (not sec_tail or cache_tail_has_locus) and validate_display_ref_completeness(sref, cand) is None:
            return cand

    # Resolve hierarchically via tables, commentator rule, comma-composition & cached index schemas
    he_prefix = _resolve_prefix_he(en_prefix)
    if he_prefix:
        m_sub_daf = re.match(r"^(\d+)([ab])(?::(\d+(?::\d+)*))?$", sec_tail)
        if m_sub_daf:
            daf_s = f"{int_to_hebrew_gematria(int(m_sub_daf.group(1)))} {'ע״א' if m_sub_daf.group(2) == 'a' else 'ע״ב'}"
            tail_he = f"{daf_s}:{format_sec_nums_he(m_sub_daf.group(3))}" if m_sub_daf.group(3) else daf_s
        else:
            tail_he = format_sec_nums_he(sec_tail)
        cand = f"{he_prefix} {tail_he}".strip() if tail_he else he_prefix
        cand = _normalize_hebrew_ref(cand, sref)
        if validate_display_ref_completeness(sref, cand) is None:
            return cand

    # Fall back to cached exact ref even if unusual layout, provided it passes validation
    if fallback_he:
        fb_norm = _normalize_hebrew_ref(fallback_he, sref)
        if validate_display_ref_completeness(sref, fb_norm) is None:
            return fb_norm

    if allow_book_fallback:
        top_book = en_prefix.split(",")[0].strip()
        bk_he = _resolve_prefix_he(top_book)
        if not bk_he:
            for pref in sorted(CANONICAL_PREFIX_HE.keys(), key=len, reverse=True):
                if sref == pref or (sref.startswith(pref) and sref[len(pref)] in (" ", ",", ":")):
                    bk_he = CANONICAL_PREFIX_HE[pref]
                    break
        if bk_he and not ASCII_ALPHA_RE.search(bk_he):
            tail_he = format_sec_nums_he(sec_tail)
            if tail_he and not ASCII_ALPHA_RE.search(tail_he):
                return DOUBLE_SPACE_RE.sub(" ", f"{bk_he} {tail_he}").strip()
            return DOUBLE_SPACE_RE.sub(" ", bk_he).strip()

    raise ValueError(f"Unable to resolve complete Hebrew reference for {sref!r}")


def slugify_book(prefix: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", prefix.lower()).strip("-") or "source"


EXTERNAL_HE_BOOK_META: list[tuple[str, tuple[str, str, str, int]]] = [
    ("פיוט מעוז צור", ("rishonim", "piyut-maoz-tzur", "פיוט מעוז צור", 24)),
    ("מעוז צור", ("rishonim", "piyut-maoz-tzur", "פיוט מעוז צור", 24)),
    ("פיוט לכה דודי", ("rishonim", "piyut-lekha-dodi", "פיוט לכה דודי", 25)),
    ("פיוט יום ליבשה", ("rishonim", "piyut-yom-leyabasha", "פיוט יום ליבשה", 26)),
    ("נוסח הנרות הללו", ("rishonim", "hanerot-halalu", "נוסח הנרות הללו", 27)),
    ("הגדה של פסח", ("rishonim", "pesach-haggadah", "הגדה של פסח", 22)),
    ("זמירות שבת", ("rishonim", "zemirot-shabbat", "זמירות שבת", 28)),
    ("תפילת", ("rishonim", "tefillah-siddur", "סידור ותפילה", 21)),
    ("ברכת", ("rishonim", "tefillah-siddur", "סידור ותפילה", 21)),
    ("מחזור", ("rishonim", "machzor-rosh-hashanah", "מחזור ראש השנה", 23)),
    ("סידור", ("rishonim", "tefillah-siddur", "סידור ותפילה", 21)),
    ("פני יהושע", ("chassidus_acharonim", "pnei-yehoshua", "פני יהושע", 21)),
    ('חידושי הר"ן', ("rishonim", "chiddushei-haran", 'חידושי הר"ן', 6)),
    ('ריטב"א', ("rishonim", "ritva", 'ריטב"א', 6)),
    ("מלחמת השם", ("rishonim", "milchemet-hashem", "מלחמת השם", 6)),
    ('ספר מצוות גדול', ("rishonim", "sefer-mitzvot-gadol", 'ספר מצוות גדול (סמ"ג)', 8)),
    ("ספר העיטור", ("rishonim", "sefer-haittur", "ספר העיטור", 10)),
    ('ב"ח', ("rishonim", "bach", 'ב"ח', 12)),
    ("דרישה", ("rishonim", "derishah", "דרישה", 13)),
    ("שאגת אריה", ("chassidus_acharonim", "shaagat-aryeh", "שאגת אריה", 22)),
    ("ספר יוסיפון", ("acharonim_chassidus", "sefer-yosippon", "ספר יוסיפון", 30)),
    ("פירוש הרמ\"ז", ("zohar_kabbalah", "perush-haramaz", 'פירוש הרמ"ז', 16)),
    ("עשרה מאמרות", ("zohar_kabbalah", "asarah-maamarot", "עשרה מאמרות", 17)),
    ("מאמר חקור דין", ("zohar_kabbalah", "chikur-din", "ספר חקור דין", 18)),
    ("ספר חקור דין", ("zohar_kabbalah", "chikur-din", "ספר חקור דין", 18)),
    ("זוהר הקדוש", ("zohar_kabbalah", "zohar", "זוהר הקדוש", 1)),
    ("פרי עץ חיים", ("zohar_kabbalah", "pri-etz-chaim", "פרי עץ חיים", 4)),
    ("שער הכוונות", ("zohar_kabbalah", "sha-ar-hakavanot", "שער הכוונות", 5)),
    ("שער הפסוקים", ("zohar_kabbalah", "sha-ar-hapesukim", "שער הפסוקים", 6)),
    ("ליקוטי תורה להאריז\"ל", ("zohar_kabbalah", "likkutei-torah-arizal", 'ליקוטי תורה להאריז"ל', 19)),
    ("תעלומות חכמה", ("rishonim", "taalumot-chokhmah", "תעלומות חכמה", 29)),
    ("אוצר מדרשים", ("midrash_aggadah", "otzar-midrashim", "אוצר מדרשים", 26)),
    ("מדרש תנחומא", ("midrash_aggadah", "midrash-tanchuma", "מדרש תנחומא", 11)),
    ("פסיקתא רבתי", ("midrash_aggadah", "pesikta-rabbati", "פסיקתא רבתי", 13)),
    ("מכילתא דרבי ישמעאל", ("midrash_halacha", "mekhilta-derabbi-yishmael", "מכילתא דרבי ישמעאל", 1)),
    ("ספרא", ("midrash_halacha", "sifra", "ספרא", 3)),
    ("רמב\"ם", ("rishonim", "mishneh-torah", 'רמב"ם משנה תורה', 7)),
    ("רמב\"ן", ("rishonim", "ramban-on-torah", 'רמב"ן על התורה', 4)),
    ("תוספות", ("rishonim", "tosafot-on-shabbat", "תוספות", 3)),
    ("אבני נזר", ("chassidus_acharonim", "avnei-nezer", "אבני נזר", 1)),
    ("אגלי טל", ("chassidus_acharonim", "eglei-tal", "אגלי טל", 1)),
    ("עמוד האמת", ("chassidus_acharonim", "amud-haemet", "עמוד האמת", 7)),
    ("נאות הדשא", ("chassidus_acharonim", "neot-hadeshe", "נאות הדשא", 1)),
    ("חידושי הרי\"ם", ("chassidus_acharonim", "chiddushei-harim", 'חידושי הרי"ם', 7)),
    ("עבודת ישראל", ("chassidus_acharonim", "avodat-yisrael", "עבודת ישראל", 2)),
    ("קול שמחה", ("chassidus_acharonim", "kol-simchah", "קול שמחה", 6)),
    ("שם משמואל", ("shem_mishmuel", "shem-mishmuel", "שם משמואל", 1)),
]


def resolve_book_meta(sefaria_ref: str, fallback_category: str = "") -> tuple[str, str, str, int]:
    """
    Map a Sefaria ref onto canonical `(corpus_id, book_slug, book_title_he, canonical_order)`
    with strict longest-prefix word/delimiter boundary matching (so 'Ruth Rabbah' NEVER
    matches 'Ruth' as Tanach!).
    """
    _load_local_cache()
    sref = (sefaria_ref or "").strip()
    ext_prov, ext_body = strip_external_ref_prefix(sref)
    if ext_prov is not None:
        for pref_he, meta_t in sorted(EXTERNAL_HE_BOOK_META, key=lambda kv: len(kv[0]), reverse=True):
            if ext_body == pref_he or ext_body.startswith(pref_he + " ") or ext_body.startswith(pref_he + ","):
                corp_m, slug_m, bk_m, ord_m = meta_t
                if corp_m == "acharonim_chassidus":
                    corp_m = "chassidus_acharonim"
                return corp_m, slug_m, bk_m, ord_m
        bk_clean = re.split(r",|\s+[א-ת]+(?:׳|״)|\s+\d", ext_body)[0].strip() or ext_body
        if ASCII_ALPHA_RE.search(bk_clean):
            bk_clean = "מקור תורני"
        fb = (fallback_category or "").strip()
        corp_fb = "chassidus_acharonim" if fb in ("acharonim_chassidus", "chassidus_acharonim", "") else fb
        if corp_fb not in CORPUS_META:
            corp_fb = "chassidus_acharonim"
        h_slug = "ext-" + hashlib.sha1(bk_clean.encode("utf-8")).hexdigest()[:8]
        return corp_fb, h_slug, bk_clean, 550
    for pref, (corp_id, slug_ovr, bk_he, bk_ord) in SORTED_BOOK_META_PREFIXES:
        if sref == pref or (
            sref.startswith(pref) and (pref.endswith(" ") or (len(sref) > len(pref) and sref[len(pref)] in (" ", ",", ":")))
        ):
            if pref in ("Mishneh Torah",):
                return corp_id, slug_ovr or "mishneh-torah", bk_he, bk_ord
            if pref in ("Jerusalem Talmud ", "Mishnah "):
                tract_en = sref[len(pref):].split(",")[0].strip()
                tract_en = re.split(r"\s+\d", tract_en)[0].strip()
                tract_he = BAVLI_TRACTATES_HE.get(tract_en) or _resolve_prefix_he(f"{pref}{tract_en}") or bk_he
                full_he = tract_he if tract_he.startswith(bk_he) else f"{bk_he} {tract_he}"
                return corp_id, slugify_book(f"{pref}{tract_en}"), full_he, bk_ord
            return corp_id, slug_ovr or slugify_book(pref), bk_he, bk_ord

    # Dynamic commentary or fallback book lookup (always 100% Hebrew book_title_he!)
    en_prefix, _ = _split_prefix_and_locator(sref)
    top_book_en = en_prefix.split(",")[0].strip()
    he_title = _resolve_prefix_he(top_book_en) or _resolve_prefix_he(en_prefix) or ""
    if not he_title:
        try:
            full_he = resolve_hebrew_ref(sref)
            he_title = re.split(r",|\s+[א-ת]+(?:׳|״)", full_he)[0].strip() or full_he
        except Exception:
            he_title = "מקור תורני"

    cat_map = {
        "tanakh": "tanach",
        "tanach": "tanach",
        "talmud": "bavli",
        "bavli": "bavli",
        "yerushalmi": "yerushalmi",
        "mishnah": "mishnah_tosefta",
        "mishnah_tosefta": "mishnah_tosefta",
        "midrash": "midrash_aggadah",
        "midrash_aggadah": "midrash_aggadah",
        "midrash_halacha": "midrash_halacha",
        "kabbalah": "zohar_kabbalah",
        "zohar_kabbalah": "zohar_kabbalah",
        "maharal": "maharal",
        "chasidut": "chassidus_acharonim",
        "chassidus": "chassidus_acharonim",
        "chassidus_acharonim": "chassidus_acharonim",
        "acharonim_chassidus": "chassidus_acharonim",
        "parshanut_aggadah": "rishonim",
        "lomdus_halacha": "rishonim",
        "shem_mishmuel": "shem_mishmuel",
        "intra_shem_mishmuel": "shem_mishmuel",
    }
    corp = cat_map.get((fallback_category or "").lower(), "rishonim")
    if sref.startswith("Shem MiShmuel"):
        corp = "shem_mishmuel"
    elif "Rabbah" in sref or "Midrash" in sref or "Tanchuma" in sref or "Pesikta" in sref:
        corp = "midrash_aggadah"
    elif "Mekhilta" in sref or "Sifra" in sref or "Sifrei" in sref:
        corp = "midrash_halacha"
    elif "Zohar" in sref or "Etz Chaim" in sref or "Sha'ar Ha" in sref:
        corp = "zohar_kabbalah"
    return corp, slugify_book(top_book_en), he_title, 500


def citation_category_for_ref(sefaria_ref: str, fallback_cat: str = "") -> str:
    """Map a Sefaria ref into the CitationEntry.category schema enum."""
    sref = (sefaria_ref or "").strip()
    ext_prov, _ = strip_external_ref_prefix(sref)
    if ext_prov is not None:
        fb = (fallback_cat or "").strip()
        return "acharonim_chassidus" if fb == "chassidus_acharonim" else (fb or "acharonim_chassidus")
    corp_id, _, _, _ = resolve_book_meta(sref, fallback_cat)
    if corp_id == "chassidus_acharonim":
        return "acharonim_chassidus"
    return corp_id


def _run_self_test() -> int:
    tests: list[tuple[str, str]] = [
        ("Mishneh Torah, Repentance 9:2", 'רמב"ם, הלכות תשובה ט׳:ב׳'),
        ("Mishneh Torah, Repentance 9:1", 'רמב"ם, הלכות תשובה ט׳:א׳'),
        ("Mishneh Torah, Repentance 3:7", 'רמב"ם, הלכות תשובה ג׳:ז׳'),
        ("Mishneh Torah, Foundations of the Torah 2:2", 'רמב"ם, הלכות יסודי התורה ב׳:ב׳'),
        ("Mishneh Torah, Scroll of Esther and Hanukkah 3:1", 'רמב"ם, הלכות מגילה וחנוכה ג׳:א׳'),
        ("Mishneh Torah, Scroll of Esther and Hanukkah 4:12", 'רמב"ם, הלכות מגילה וחנוכה ד׳:י״ב'),
        ("Zohar, Beshalach 1:20-2:28", "זוהר הקדוש, בשלח א׳:כ׳–ב׳:כ״ח"),
        ("Zohar, Pekudei 51:734-743", "זוהר הקדוש, פקודי נ״א:תשל״ד–תשמ״ג"),
        ("Zohar, Emor 1:2", "זוהר הקדוש, אמור א׳:ב׳"),
        ("Zohar, Miketz 1:1", "זוהר הקדוש, מקץ א׳:א׳"),
        ("Sefat Emet, Genesis, For Chanuka 12:11", "שפת אמת, בראשית, לחנוכה י״ב:י״א"),
        ("Sefat Emet, Genesis, Noach 22:3", "שפת אמת, בראשית, נח כ״ב:ג׳"),
        ("Chiddushei HaRim on Torah, Chanuka 2", 'חידושי הרי"ם על התורה, חנוכה ב׳'),
        ("Gevurot Hashem, Third Introduction to Gevurot Hashem 7", "גבורות ה', הקדמה שלישית ז׳"),
        ("Midrash Tanchuma, Vayeshev 4:4", "מדרש תנחומא, וישב ד׳:ד׳"),
        ("Midrash Tanchuma, Miketz 6:5", "מדרש תנחומא, מקץ ו׳:ה׳"),
        ("Ruth Rabbah 5:6", "רות רבה ה׳:ו׳"),
        ("Esther Rabbah 1:10", "אסתר רבה א׳:י׳"),
        ("Shemot Rabbah 15:6", "שמות רבה ט״ו:ו׳"),
        ("Vayikra Rabbah 28:1", "ויקרא רבה כ״ח:א׳"),
        ("Bereshit Rabbah 89:6", "בראשית רבה פ״ט:ו׳"),
        ("Bamidbar Rabbah 14:10", "במדבר רבה י״ד:י׳"),
        ("Akeidat Yitzchak 59:1:7", "עקידת יצחק נ״ט:א׳:ז׳"),
        ("Deuteronomy 33", "דברים ל״ג"),
        ("Shabbat 21b:10", "שבת כ״א ע״ב"),
        ("Bava Metzia 77b", "בבא מציעא ע״ז ע״ב"),
        ("Zechariah 9:13", "זכריה ט׳:י״ג"),
        ("Proverbs 10:25", "משלי י׳:כ״ה"),
        ("I Samuel 2:9", "שמואל א ב׳:ט׳"),
        ("Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving", "תפילת על הנסים לחנוכה"),
        ("Siddur Sefard, Chanukah, Ma'oz Tzur", "סידור ספרד, חנוכה, מעוז צור"),
        ("Maoz Tzur", "פיוט מעוז צור"),
        ("Ma'oz Tzur 4", "פיוט מעוז צור ד׳"),
        ("Taalumot Chokhmah on Ecclesiastes 9:1", "תעלומות חכמה על קהלת ט׳:א׳"),
        ("Zohar, Vayera 12:1", "זוהר הקדוש, וירא י״ב:א׳"),
        ("External:ספר מצוות גדול (סמ\"ג)", "ספר מצוות גדול (סמ\"ג)"),
        ("Wikisource:פיוט מעוז צור", "פיוט מעוז צור"),
        ("Dicta:פני יהושע על שבת כ״א ע״ב", "פני יהושע על שבת כ״א ע״ב"),
        ("Duties of the Heart, Fifth Treatise on Devotion of All Deeds 5", "חובות הלבבות, שער יחוד המעשה ה׳"),
        ("Shem MiShmuel, Vayeshev 1:6-7", "שם משמואל, וישב א׳:ו׳–ז׳"),
        ("Shem MiShmuel, Passover 12:3", "שם משמואל, פסח והגדה י״ב:ג׳"),
        ("Shem MiShmuel, Shemini Atzeret and Simchat Torah 4:2", "שם משמואל, שמיני עצרת ושמחת תורה ד׳:ב׳"),
        ("Otzaria:אבני נזר אורח חיים סימן ת״נ", "אבני נזר אורח חיים סימן ת״נ"),
        ("JewishBooks:אבני נזר/אורח חיים/א", "אבני נזר/אורח חיים/א"),
    ]
    failures: list[str] = []
    for sref, expected in tests:
        got = resolve_hebrew_ref(sref)
        err = validate_display_ref_completeness(sref, got)
        if got != expected or err:
            failures.append(f"  FAIL {sref}: got={got!r}, expected={expected!r}, err={err}")
    assert citation_category_for_ref("Ruth Rabbah 5:6", "tanach") == "midrash_aggadah"
    assert citation_category_for_ref("Esther Rabbah 1:10", "tanach") == "midrash_aggadah"
    assert resolve_book_meta("Bereishit Rabbah 84:3")[1] == "bereshit-rabbah"
    assert resolve_book_meta("Bereshit Rabbah 89:6")[1] == "bereshit-rabbah"
    assert resolve_book_meta("Shem MiShmuel, Passover 12:3")[0] == "shem_mishmuel"
    assert resolve_book_meta("Wikisource:פיוט מעוז צור", "rishonim")[1] == "piyut-maoz-tzur"
    assert resolve_book_meta("Dicta:ספר אלמוני פלמוני", "rishonim")[1].startswith("ext-")
    assert is_non_classical_ref("Sermons Unto My People, Chanuka, Purim, and Special Shabbatot 2:1")
    assert is_non_classical_ref("Moreh Nevukhei HaZeman, Gate 11; Inquiry of the Ancestors 7:25")
    assert is_non_classical_ref("Ein Yaakov (Glick Edition), Yoma 3:20")
    assert not is_non_classical_ref("Ein Yaakov, Bava Metzia 10:1")
    if failures:
        print("SELF-TEST FAILED:\n" + "\n".join(failures))
        return 1
    print(f"hebrew_ref_resolver self-test PASSED ({len(tests)} ref cases + category/blacklist checks)!")
    return 0


if __name__ == "__main__":
    sys.exit(_run_self_test())
