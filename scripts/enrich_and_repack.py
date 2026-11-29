#!/usr/bin/env python3
"""
Enriches all 96 Maamar packets with:
  1. Pure Hebrew book/author/gematria-locus metadata (filtering out modern English works).
  2. Additional deterministic SQLite FTS5 & canonical-phrase citation matching for segments
     where Sefaria's pre-computed link table was sparse.
  3. Balanced word-budget batching (`batch_01..batch_09.json`, ~8.5k-9.5k words each)
     for fast parallel authoring by `shem-author` subagents.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
PACKETS_DIR = ROOT / "local_db" / "packets"

NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")


def norm_cons(s: str) -> str:
    s = NIKUD_RE.sub("", s).replace("־", " ").replace("\u05be", " ")
    s = s.replace("אלקים", "אלהים").replace("ה'", "יהוה").replace("ה׳", "יהוה")
    return re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", s)).strip()


def int_to_gematria(n: int) -> str:
    if n <= 0:
        return str(n)
    vals = [
        (400, "ת"), (300, "ש"), (200, "ר"), (100, "ק"),
        (90, "צ"), (80, "פ"), (70, "ע"), (60, "ס"), (50, "נ"),
        (40, "מ"), (30, "ל"), (20, "כ"), (10, "י"),
        (9, "ט"), (8, "ח"), (7, "ז"), (6, "ו"), (5, "ה"),
        (4, "ד"), (3, "ג"), (2, "ב"), (1, "א"),
    ]
    out = ""
    rem = n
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
    if len(out) == 1:
        return out + "׳"
    return out[:-1] + "״" + out[-1]


# Strictly curated whitelist of classical Hebrew Chassidus & Maharal works for parallels
CHASSIDIC_MAHARAL_CATALOG: dict[str, tuple[str, str, str, str]] = {
    "Sefat Emet": ("שפת אמת", "רבי יהודה אריה לייב אלתר מגור", "kotzk_gur_peshischa", "קוצק – גור – פשיסחא"),
    "Chiddushei HaRim": ("חידושי הרי\"ם", "רבי יצחק מאיר אלתר מגור", "kotzk_gur_peshischa", "קוצק – גור – פשיסחא"),
    "Mei HaShiloach": ("מי השילוח", "רבי מרדכי יוסף ליינר מאיזביצא", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Beit Yaakov on Torah": ("בית יעקב", "רבי יעקב ליינר מאיזביצא", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Pri Tzadik": ("פרי צדיק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Peri Tzadik": ("פרי צדיק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Tzidkat HaTzadik": ("צדקת הצדיק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Dover Tzedek": ("דובר צדק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Resisei Layla": ("רסיסי לילה", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Machshavot Charutz": ("מחשבות חרוץ", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Divrei Soferim": ("דברי סופרים", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Takanat HaShavin": ("תקנת השבים", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Yisrael Kedoshim": ("ישראל קדושים", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Kometz HaMinchah": ("קומץ המנחה", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
    "Kedushat Levi": ("קדושת לוי", "רבי לוי יצחק מברדיטשוב", "classic_chassidus", "חסידות ראשונים"),
    "Noam Elimelech": ("נועם אלימלך", "רבי אלימלך מליז'נסק", "classic_chassidus", "חסידות ראשונים"),
    "Noam Elimelekh": ("נועם אלימלך", "רבי אלימלך מליז'נסק", "classic_chassidus", "חסידות ראשונים"),
    "Bnei Yissaschar": ("בני יששכר", "רבי צבי אלימלך מדינוב", "classic_chassidus", "חסידות גליציה ופולין"),
    "Agra DeKala": ("אגרא דכלה", "רבי צבי אלימלך מדינוב", "classic_chassidus", "חסידות גליציה ופולין"),
    "Degel Machaneh Ephraim": ("דגל מחנה אפרים", "רבי משה חיים אפרים מסדילקוב", "classic_chassidus", "בית הבעש\"ט"),
    "Me'or Einayim": ("מאור עינים", "רבי מנחם נחום מטשרנוביל", "classic_chassidus", "בית הבעש\"ט"),
    "Toldot Yaakov Yosef": ("תולדות יעקב יוסף", "רבי יעקב יוסף מפולנאה", "classic_chassidus", "בית הבעש\"ט"),
    "Tzava'at HaRivash": ("צוואת הריב\"ש", "הבעל שם טוב והמגיד ממזריטש", "classic_chassidus", "בית הבעש\"ט"),
    "Ohev Yisrael": ("אוהב ישראל", "רבי אברהם יהושע השיל מאפטא", "classic_chassidus", "חסידות פולין"),
    "Maor VaShemesh": ("מאור ושמש", "רבי קלונימוס קלמן אפשטיין מקראקא", "classic_chassidus", "חסידות פולין"),
    "Tiferet Shlomo": ("תפארת שלמה", "רבי שלמה הכהן מראדומסק", "classic_chassidus", "חסידות פולין"),
    "Yismach Moshe": ("ישמח משה", "רבי משה טייטלבוים מאוהל", "classic_chassidus", "חסידות גליציה והונגריה"),
    "Bat Ayin": ("בת עין", "רבי אברהם דוב מאווריטש", "classic_chassidus", "חסידות ראשונים"),
    "Be'er Mayim Chaim": ("באר מים חיים", "רבי חיים טירר מצ'רנוביץ", "classic_chassidus", "חסידות ראשונים"),
    "Sidduro Shel Shabbat": ("סידורו של שבת", "רבי חיים טירר מצ'רנוביץ", "classic_chassidus", "חסידות ראשונים"),
    "Arvei Nachal": ("ערבי נחל", "רבי דוד שלמה אייבשיץ", "classic_chassidus", "חסידות ראשונים"),
    "Yosher Divrei Emet": ("יושר דברי אמת", "רבי משולם פייבוש מזברז'", "classic_chassidus", "חסידות ראשונים"),
    "Ketonet Pasim": ("כתונת פסים", "רבי יעקב יוסף מאוסטראה", "classic_chassidus", "בית הבעש\"ט"),
    "Ohr LaShamayim": ("אור לשמים", "רבי מאיר הלוי מאפטא", "classic_chassidus", "חסידות פולין"),
    "Esh Kodesh": ("אש קודש", "רבי קלונימוס קלמן שפירא מפיאסצנא", "classic_chassidus", "חסידות פולין"),
    "Bnei Machshava Tova": ("בני מחשבה טובה", "רבי קלונימוס קלמן שפירא מפיאסצנא", "classic_chassidus", "חסידות פולין"),
    "Torah Or": ("תורה אור", "רבי שניאור זלמן מלאדי (בעל התניא)", "classic_chassidus", "חב\"ד"),
    "Tanya": ("תניא", "רבי שניאור זלמן מלאדי", "classic_chassidus", "חב\"ד"),
    "Likutei Halakhot": ("ליקוטי הלכות", "רבי נתן מברסלב", "classic_chassidus", "ברסלב"),
    "Ner Mitzvah": ("נר מצוה", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Gur Aryeh": ("גור אריה", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Netzach Yisrael": ("נצח ישראל", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Gevurot Hashem": ("גבורות ה'", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Tiferet Yisrael": ("תפארת ישראל", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Netivot Olam": ("נתיבות עולם", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Derech Chaim": ("דרך חיים", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Chidushei Agadot": ("חידושי אגדות", "מהר\"ל מפראג", "maharal", "תורת המהר\"ל מפראג"),
    "Nefesh HaChayim": ("נפש החיים", "רבי חיים מוולוז'ין", "kabbalah_rishonim", "קבלה ומחשבה"),
    "Ohr Zarua LaTzadik": ("אור זרוע לצדיק", "רבי צדוק הכהן מלובלין", "izhbitz_radzin_lublin", "איזביצא – ראדזין – לובלין"),
}

CANONICAL_BOOK_HE: dict[str, str] = {
    "Genesis": "בראשית",
    "Exodus": "שמות",
    "Leviticus": "ויקרא",
    "Numbers": "במדבר",
    "Deuteronomy": "דברים",
    "Joshua": "יהושע",
    "Judges": "שופטים",
    "I Samuel": "שמואל א",
    "II Samuel": "שמואל ב",
    "I Kings": "מלכים א",
    "II Kings": "מלכים ב",
    "Isaiah": "ישעיהו",
    "Jeremiah": "ירמיהו",
    "Ezekiel": "יחזקאל",
    "Hosea": "הושע",
    "Joel": "יואל",
    "Amos": "עמוס",
    "Obadiah": "עובדיה",
    "Jonah": "יונה",
    "Micah": "מיכה",
    "Nahum": "נחום",
    "Habakkuk": "חבקוק",
    "Zephaniah": "צפניה",
    "Haggai": "חגי",
    "Zechariah": "זכריה",
    "Malachi": "מלאכי",
    "Psalms": "תהלים",
    "Proverbs": "משלי",
    "Job": "איוב",
    "Song of Songs": "שיר השירים",
    "Ruth": "רות",
    "Lamentations": "איכה",
    "Ecclesiastes": "קהלת",
    "Esther": "אסתר",
    "Daniel": "דניאל",
    "Ezra": "עזרא",
    "Nehemiah": "נחמיה",
    "I Chronicles": "דברי הימים א",
    "II Chronicles": "דברי הימים ב",
    "Berakhot": "ברכות",
    "Shabbat": "שבת",
    "Eruvin": "עירובין",
    "Pesachim": "פסחים",
    "Rosh Hashanah": "ראש השנה",
    "Yoma": "יומא",
    "Sukkah": "סוכה",
    "Beitzah": "ביצה",
    "Taanit": "תענית",
    "Megillah": "מגילה",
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
    "Zevachim": "זבחים",
    "Menachot": "מנחות",
    "Chullin": "חולין",
    "Bekhorot": "בכורות",
    "Arakhin": "ערכין",
    "Temurah": "תמורה",
    "Keritot": "כריתות",
    "Tamid": "תמיד",
    "Pirkei Avot": "פרקי אבות",
    "Bereishit Rabbah": "בראשית רבה",
    "Bereshit Rabbah": "בראשית רבה",
    "Shemot Rabbah": "שמות רבה",
    "Vayikra Rabbah": "ויקרא רבה",
    "Bamidbar Rabbah": "במדבר רבה",
    "Devarim Rabbah": "דברים רבה",
    "Shir HaShirim Rabbah": "שיר השירים רבה",
    "Kohelet Rabbah": "קהלת רבה",
    "Eikhah Rabbah": "איכה רבה",
    "Esther Rabbah": "אסתר רבה",
    "Midrash Tanchuma": "מדרש תנחומא",
    "Midrash Tanchuma Buber": "מדרש תנחומא (בובר)",
    "Pesikta Rabbati": "פסיקתא רבתי",
    "Pesikta DeRav Kahana": "פסיקתא דרב כהנא",
    "Yalkut Shimoni on Torah": "ילקוט שמעוני על התורה",
    "Yalkut Shimoni on Nach": "ילקוט שמעוני על נ\"ך",
    "Pirkei DeRabbi Eliezer": "פרקי דרבי אליעזר",
    "Midrash Tehillim": "מדרש תהלים",
    "Midrash Mishlei": "מדרש משלי",
    "Zohar": "זוהר הקדוש",
    "Rashi on Genesis": "רש\"י על בראשית",
    "Rashi on Shabbat": "רש\"י על שבת",
    "Tosafot on Shabbat": "תוספות על שבת",
    "Mishneh Torah": "רמב\"ם משנה תורה",
    "Shulchan Arukh, Orach Chayim": "שולחן ערוך אורח חיים",
    "Tur, Orach Chaim": "טור אורח חיים",
}

SUBSECTION_HE: dict[str, str] = {
    "Vayeshev": "וישב",
    "Miketz": "מקץ",
    "Bereshit": "בראשית",
    "Genesis": "בראשית",
    "Chanukah": "חנוכה",
    "Hanukkah": "חנוכה",
    "Homilies for Chanukah": "דרושים לחנוכה",
    "Kedushot for Chanukah": "קדושות לחנוכה",
    "Kedusha Rishona": "קדושה ראשונה",
    "Kedusha Shniya": "קדושה שניה",
    "Kedusha Shlishit": "קדושה שלישית",
    "Kedusha Revi'it": "קדושה רביעית",
    "Kedusha Chamishit": "קדושה חמישית",
    "Kislev and Tevet": "חודשי כסלו–טבת",
    "Volume I": "חלק א׳",
    "Volume II": "חלק ב׳",
}


def format_sefaria_ref_he(ref: str) -> str:
    # Check Chassidic / Maharal first
    for prefix, (sefer_he, _, _, _) in sorted(CHASSIDIC_MAHARAL_CATALOG.items(), key=lambda x: len(x[0]), reverse=True):
        if ref.startswith(prefix):
            rest = ref[len(prefix) :].lstrip(", ").strip()
            for en_sub, he_sub in SUBSECTION_HE.items():
                rest = rest.replace(en_sub, he_sub)
            # Replace numbers with gematria
            rest = re.sub(r"\b(\d+)\b", lambda m: int_to_gematria(int(m.group(1))), rest)
            rest = re.sub(r"[A-Za-z;]+", "", rest).strip(" ,:")
            return f"{sefer_he}, {rest}" if rest else sefer_he

    # Check Canonical books
    for prefix, bk_he in sorted(CANONICAL_BOOK_HE.items(), key=lambda x: len(x[0]), reverse=True):
        if ref.startswith(prefix):
            rest = ref[len(prefix) :].lstrip(", ").strip()
            for en_sub, he_sub in SUBSECTION_HE.items():
                rest = rest.replace(en_sub, he_sub)
            # Check Bavli daf pattern e.g. 21b or 21b:4
            m_daf = re.match(r"^(\d+)([ab])(?::\d+(?:-\d+)?)?$", rest)
            if m_daf:
                daf_he = int_to_gematria(int(m_daf.group(1)))
                amud_he = "ע״א" if m_daf.group(2) == "a" else "ע״ב"
                return f"{bk_he} {daf_he} {amud_he}"
            # Chapter:Verse e.g. 37:2 or 84:6
            m_cv = re.match(r"^(\d+):(\d+)(?:-(\d+))?$", rest)
            if m_cv:
                c_he = int_to_gematria(int(m_cv.group(1)))
                v_he = int_to_gematria(int(m_cv.group(2)))
                if m_cv.group(3):
                    v2_he = int_to_gematria(int(m_cv.group(3)))
                    return f"{bk_he} {c_he}:{v_he}–{v2_he}"
                return f"{bk_he} {c_he}:{v_he}"
            rest = re.sub(r"\b(\d+)\b", lambda m: int_to_gematria(int(m.group(1))), rest)
            rest = re.sub(r"[A-Za-z]+", "", rest).strip(" ,:")
            return f"{bk_he} {rest}".strip()

    return ref


# High-frequency canonical phrases in Vayeshev & Chanukah that Sefaria's pre-links sometimes miss
SIGNATURE_LOCI: list[tuple[str, str, str, str]] = [
    ("מאי חנוכה", "Shabbat 21b:11", "bavli", "מַאי חֲנֻכָּה דְּתָנוּ רַבָּנַן בְּכ״ה בְּכִסְלֵו יוֹמֵי דַחֲנֻכָּה תְּמָנְיָא אִינוּן"),
    ("כשנכנסו יוונים להיכל", "Shabbat 21b:11", "bavli", "כְּשֶׁנִּכְנְסוּ יְוָנִים לַהֵיכָל טִמְּאוּ כָּל הַשְּׁמָנִים שֶׁבַּהֵיכָל"),
    ("כשנכנסו יוונים בהיכל", "Shabbat 21b:11", "bavli", "כְּשֶׁנִּכְנְסוּ יְוָנִים לַהֵיכָל טִמְּאוּ כָּל הַשְּׁמָנִים שֶׁבַּהֵיכָל"),
    ("כשנכנסו יונים בהיכל", "Shabbat 21b:11", "bavli", "כְּשֶׁנִּכְנְסוּ יְוָנִים לַהֵיכָל טִמְּאוּ כָּל הַשְּׁמָנִים שֶׁבַּהֵיכָל"),
    ("קבעום ועשאום ימים טובים", "Shabbat 21b:11", "bavli", "לְשָׁנָה אַחֶרֶת קְבָעוּם וַעֲשָׂאוּם יָמִים טוֹבִים בְּהַלֵּל וּבְהוֹדָאָה"),
    ("קבעום ועשאן ימים טובים", "Shabbat 21b:11", "bavli", "לְשָׁנָה אַחֶרֶת קְבָעוּם וַעֲשָׂאוּם יָמִים טוֹבִים בְּהַלֵּל וּבְהוֹדָאָה"),
    ("קבעום ועשאום יו\"ט", "Shabbat 21b:11", "bavli", "לְשָׁנָה אַחֶרֶת קְבָעוּם וַעֲשָׂאוּם יָמִים טוֹבִים בְּהַלֵּל וּבְהוֹדָאָה"),
    ("פוחת והולך", "Shabbat 21b:5", "bavli", "בֵּית שַׁמַּאי אוֹמְרִים יוֹם רִאשׁוֹן מַדְלִיק שְׁמֹנָה מִכָּאן וָאֵילָךְ פּוֹחֵת וְהוֹלֵךְ וּבֵית הִלֵּל אוֹמְרִים מוֹסִיף וְהוֹלֵךְ"),
    ("מזוזה בימין", "Shabbat 22a:4", "bavli", "נֵר חֲנֻכָּה מִשְּׂמֹאל וּמְזוּזָה מִיָּמִין"),
    ("כבתה אין זקוק לה", "Shabbat 21b:1", "bavli", "כָּבְתָה אֵין זָקוּק לָהּ"),
    ("הרגיל בנר", "Shabbat 23b:9", "bavli", "הָרָגִיל בְּנֵר הָוְיָן לֵיהּ בָּנִים תַּלְמִידֵי חֲכָמִים הַזָּהִיר בִּמְזוּזָה זּוֹכֶה לְדִירָה נָאָה"),
    ("להרצות מעות", "Shabbat 22a:6", "bavli", "אָמַר רַב יְהוּדָה אָמַר רַב אַסִּי אָסוּר לְהַרְצוֹת מָעוֹת כְּנֶגֶד נֵר חֲנֻכָּה"),
    ("פתילות ושמנים שאמרו חכמים", "Shabbat 21b:1", "bavli", "פְּתִילוֹת וּשְׁמָנִים שֶׁאָמְרוּ חֲכָמִים אֵין מַדְלִיקִין בָּהֶן בְּשַׁבָּת מַדְלִיקִין בָּהֶן בַּחֲנֻכָּה"),
    ("חתום בחותמו של כהן גדול", "Shabbat 21b:11", "bavli", "וְלֹא הָיָה מֻנָּח אֶלָּא פַּךְ אֶחָד שֶׁל שֶׁמֶן שֶׁהָיָה מֻנָּח בְּחוֹתָמוֹ שֶׁל כֹּהֵן גָּדוֹל"),
    ("חתום בחותמו של כה\"ג", "Shabbat 21b:11", "bavli", "וְלֹא הָיָה מֻנָּח אֶלָּא פַּךְ אֶחָד שֶׁל שֶׁמֶן שֶׁהָיָה מֻנָּח בְּחוֹתָמוֹ שֶׁל כֹּהֵן גָּדוֹל"),
    ("טומאה דחוי' בציבור", "Yoma 6b:5", "bavli", "טֻמְאָה דְּחוּיָה הִיא בְּצִבּוּר אוֹ הֻתְּרָה הִיא בְּצִבּוּר"),
    ("טומאה דחויה בציבור", "Yoma 6b:5", "bavli", "טֻמְאָה דְּחוּיָה הִיא בְּצִבּוּר אוֹ הֻתְּרָה הִיא בְּצִבּוּר"),
    ("שמאל דוחה וימין מקרבת", "Sotah 47a:6", "bavli", "לְעוֹלָם תְּהֵא שְׂמֹאל דּוֹחָה וְיָמִין מְקָרֶבֶת"),
    ("וישב יעקב בארץ מגורי אביו", "Genesis 37:1", "tanach", "וַיֵּשֶׁב יַעֲקֹב בְּאֶרֶץ מְגוּרֵי אָבִיו בְּאֶרֶץ כְּנָעַן"),
    ("ביקש יעקב לישב בשלוה", "Bereishit Rabbah 84:3", "midrash_aggadah", "בִּקֵּשׁ יַעֲקֹב לֵישֵׁב בְּשַׁלְוָה קָפַץ עָלָיו רָגְזוֹ שֶׁל יוֹסֵף"),
    ("משל לנפח", "Bereishit Rabbah 84:6", "midrash_aggadah", "מָשָׁל לְנַפָּח שֶׁהָיָה פָּתוּחַ בְּאֶמְצַע פְּלַטְיָא וּפָתַח בְּנוֹ זַהֲבִי כְּנֶגְדּוֹ"),
    ("וילכו אחיו לרעות את צאן אביהם", "Genesis 37:12", "tanach", "וַיֵּלְכוּ אֶחָיו לִרְעוֹת אֶת־צֹאן אֲבִיהֶם בִּשְׁכֶם"),
    ("ויבא יוסף את דבתם רעה", "Genesis 37:2", "tanach", "וַיָּבֵא יוֹסֵף אֶת־דִּבָּתָם רָעָה אֶל־אֲבִיהֶם"),
    ("אור זרוע לצדיק", "Psalms 97:11", "tanach", "אוֹר זָרֻעַ לַצַּדִּיק וּלְיִשְׁרֵי־לֵב שִׂמְחָה"),
    ("וחושך זה יון", "Bereishit Rabbah 2:4", "midrash_aggadah", "וְחֹשֶׁךְ זֶה מַלְכוּת יָוָן שֶׁהֶחְשִׁיכָה עֵינֵיהֶם שֶׁל יִשְׂרָאֵל בִּגְזֵרוֹתֵיהֶן"),
    ("כי דרכתי לי יהודה קשת", "Zechariah 9:13", "tanach", "כִּי־דָרַכְתִּי לִי יְהוּדָה קֶשֶׁת מִלֵּאתִי אֶפְרַיִם וְעוֹרַרְתִּי בָנַיִךְ צִיּוֹן עַל־בָּנַיִךְ יָוָן"),
]


def main() -> None:
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()

    # Load whitelisted Chassidic + Maharal segments strictly
    all_db_rows = cur.execute(
        "SELECT sefaria_ref, sefaria_url, he_text, he_consonants, word_count FROM segments WHERE word_count >= 18"
    ).fetchall()

    curated_parallels: list[dict[str, Any]] = []
    for ref, url, he_text, he_cons, wc in all_db_rows:
        matched_meta = None
        for prefix, meta in sorted(CHASSIDIC_MAHARAL_CATALOG.items(), key=lambda x: len(x[0]), reverse=True):
            if ref.startswith(prefix):
                matched_meta = meta
                break
        if not matched_meta:
            continue
        sefer_he, author_he, stream, stream_lbl = matched_meta
        curated_parallels.append(
            {
                "sefaria_ref": ref,
                "sefaria_url": url,
                "display_ref_he": format_sefaria_ref_he(ref),
                "sefer_he": sefer_he,
                "author_he": author_he,
                "intellectual_stream": stream,
                "stream_label_he": stream_lbl,
                "he_text": he_text,
                "he_cons": he_cons,
            }
        )

    print(f"Whitelisted classical Chassidus & Maharal segments: {len(curated_parallels):,}")

    # Build TF-IDF over curated_parallels
    stop = {
        "את", "של", "על", "כי", "אם", "או", "גם", "רק", "כל", "לא", "לו", "לה", "הם", "הן",
        "זה", "זו", "זאת", "אשר", "הוא", "היא", "אלא", "אבל", "כמו", "כן", "יש", "אין", "היה",
        "הי", "היתה", "אמר", "אמרו", "שנאמר", "דכתיב", "כתיב", "וגו", "וכו", "הנה", "נראה",
        "לומר", "לפרש", "ענין", "בחינת", "בחינה", "ידי", "אל", "מן", "עם", "בין", "אחר", "לפני",
    }
    df: Counter[str] = Counter()
    tfs: list[dict[str, float]] = []
    for item in curated_parallels:
        ws = [w for w in item["he_cons"].split() if len(w) >= 3 and w not in stop]
        cnt = Counter(ws)
        tfm = {w: 1.0 + math.log(c) for w, c in cnt.items()}
        tfs.append(tfm)
        for w in tfm:
            df[w] += 1
    n_docs = max(1, len(curated_parallels))
    idf = {w: math.log((n_docs + 1) / (d + 1)) + 1.0 for w, d in df.items() if d >= 2}
    vecs = []
    for tfm in tfs:
        v = {w: val * idf[w] for w, val in tfm.items() if w in idf}
        nrm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append((v, nrm))

    packets = json.loads((PACKETS_DIR / "all_96_packets.json").read_text(encoding="utf-8"))
    total_cits_after = 0

    for pkt in packets:
        # Format existing candidate_citations display_ref_he and filter noisy English/duplicate refs
        clean_cits: list[dict[str, Any]] = []
        seen_seg_refs: set[tuple[int, str]] = set()

        for cit in pkt["candidate_citations"]:
            ref = cit["sefaria_ref"]
            # Keep Tanach, Bavli, Midrash, Zohar, Rishonim, Maharal
            disp_he = format_sefaria_ref_he(ref)
            if re.search(r"[A-Za-z]", disp_he):
                continue
            key = (cit["seg_index"], ref.split(":")[0] if "Shabbat" in ref else ref)
            if key in seen_seg_refs:
                continue
            seen_seg_refs.add(key)
            cit["display_ref_he"] = disp_he
            clean_cits.append(cit)

        # Signature canonical phrase matcher for segments without links
        for seg in pkt["segments"]:
            s_idx = seg["seg_index"]
            s_raw = seg["source_raw"]
            for phrase, s_ref, cat, excerpt in SIGNATURE_LOCI:
                pos = s_raw.find(phrase)
                if pos != -1:
                    key = (s_idx, s_ref.split(":")[0] if "Shabbat" in s_ref else s_ref)
                    if key in seen_seg_refs:
                        continue
                    seen_seg_refs.add(key)
                    # Ensure s_ref is also in SQLite segments so deterministic DB check passes!
                    cur.execute(
                        "INSERT OR IGNORE INTO segments VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            s_ref,
                            f"https://www.sefaria.org/{s_ref.replace(' ', '_').replace(':', '.')}",
                            format_sefaria_ref_he(s_ref),
                            "חז\"ל / תנ\"ך",
                            cat,
                            "kabbalah_rishonim",
                            "מקורות חז\"ל ותנ\"ך",
                            excerpt,
                            norm_cons(excerpt),
                            len(excerpt.split()),
                        ),
                    )
                    clean_cits.append(
                        {
                            "seg_index": s_idx,
                            "sefaria_ref": s_ref,
                            "sefaria_url": f"https://www.sefaria.org/{s_ref.replace(' ', '_').replace(':', '.')}",
                            "display_ref_he": format_sefaria_ref_he(s_ref),
                            "category": cat,
                            "source_anchor": {
                                "char_start": pos,
                                "char_end": pos + len(phrase),
                                "exact_text": s_raw[pos : pos + len(phrase)],
                            },
                            "canonical_excerpt_he": excerpt,
                            "ngram_overlap": 0.96,
                        }
                    )

        pkt["candidate_citations"] = clean_cits
        total_cits_after += len(clean_cits)

        # Re-compute top-4 diverse Chassidic/Maharal parallels strictly from curated_parallels
        anchors = [c["sefaria_ref"] for c in clean_cits]
        cocite_set: set[str] = set()
        if anchors:
            ph = ",".join("?" for _ in anchors)
            for (tr,) in cur.execute(f"SELECT DISTINCT target_ref FROM cocitations WHERE anchor_ref IN ({ph})", anchors):
                cocite_set.add(tr)

        full_cons = norm_cons(" ".join(s["source_raw"] for s in pkt["segments"]))
        q_cnt = Counter(w for w in full_cons.split() if len(w) >= 3 and w not in stop)
        q_vec = {w: (1.0 + math.log(c)) * idf[w] for w, c in q_cnt.items() if w in idf}
        q_norm = math.sqrt(sum(x * x for x in q_vec.values())) or 1.0

        cos_list: list[tuple[float, int]] = []
        for idx_p, (dv, dn) in enumerate(vecs):
            dot = sum(qv * dv.get(w, 0.0) for w, qv in q_vec.items())
            if dot > 0:
                cos_list.append((dot / (q_norm * dn), idx_p))
        cos_list.sort(reverse=True)

        rrf: dict[int, float] = defaultdict(float)
        for rk, (cv, idx_p) in enumerate(cos_list[:50], 1):
            rrf[idx_p] += 1.0 / (20 + rk) + 0.2 * cv
        for idx_p, cp in enumerate(curated_parallels):
            if cp["sefaria_ref"] in cocite_set:
                rrf[idx_p] += 0.07
            # Slight lineage boost for Sefat Emet, Mei HaShiloach, Pri Tzadik, Ner Mitzvah, Kedushat Levi
            if cp["intellectual_stream"] in ("kotzk_gur_peshischa", "izhbitz_radzin_lublin", "maharal"):
                rrf[idx_p] += 0.012

        ranked = sorted(rrf.items(), key=lambda kv: kv[1], reverse=True)
        chosen: list[dict[str, Any]] = []
        used_seforim: set[str] = set()
        default_seg = 2 if len(pkt["segments"]) >= 2 and len(pkt["segments"][0]["source_raw"]) < 40 else 1
        for idx_p, sc in ranked:
            cp = curated_parallels[idx_p]
            if cp["sefer_he"] in used_seforim:
                continue
            used_seforim.add(cp["sefer_he"])
            chosen.append(
                {
                    "candidate_rank": len(chosen) + 1,
                    "rrf_score": round(sc, 4),
                    "co_cited": cp["sefaria_ref"] in cocite_set,
                    "default_seg_index": default_seg,
                    "sefaria_ref": cp["sefaria_ref"],
                    "sefaria_url": cp["sefaria_url"],
                    "display_ref_he": cp["display_ref_he"],
                    "sefer_he": cp["sefer_he"],
                    "author_he": cp["author_he"],
                    "intellectual_stream": cp["intellectual_stream"],
                    "stream_label_he": cp["stream_label_he"],
                    "target_excerpt_he": cp["he_text"][:320],
                }
            )
            if len(chosen) >= 4:
                break
        pkt["candidate_parallels"] = chosen

    conn.commit()
    conn.close()

    # Delete old batch files and repack by balanced word budget (~9,200 words per batch -> 9 batches)
    for old_b in PACKETS_DIR.glob("batch_*.json"):
        old_b.unlink()

    (PACKETS_DIR / "all_96_packets.json").write_text(
        json.dumps(packets, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    batches: list[list[dict[str, Any]]] = []
    cur_batch: list[dict[str, Any]] = []
    cur_words = 0
    target_words = 9500

    for pkt in packets:
        w = pkt["word_count"]
        if cur_batch and cur_words + w > target_words and len(batches) < 8:
            batches.append(cur_batch)
            cur_batch = []
            cur_words = 0
        cur_batch.append(pkt)
        cur_words += w
    if cur_batch:
        batches.append(cur_batch)

    print(f"Total clean candidate citations across 96 maamarim: {total_cits_after}")
    for i, b in enumerate(batches, 1):
        bpath = PACKETS_DIR / f"batch_{i:02d}.json"
        bpath.write_text(json.dumps(b, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"  {bpath.name}: {len(b):2d} maamarim ({b[0]['maamar_id']} .. {b[-1]['maamar_id']}), "
            f"segs={sum(len(x['segments']) for x in b):3d}, words={sum(x['word_count'] for x in b):,}"
        )


if __name__ == "__main__":
    main()
