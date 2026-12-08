#!/usr/bin/env python3
"""
Shared Unresolved Sources Catalog Store & Placeholder Guard for Shem MiShmuel.

Provides:
  1. `FORBIDDEN_PLACEHOLDER_SUBSTRINGS` and `is_placeholder_excerpt()` so no script or
     validation pass ever permits synthetic placeholder source excerpts.
  2. Rich metadata enrichment (`KNOWN_WORK_METADATA`, `parse_work_and_locus`,
     `extract_surrounding_context`, `extract_step_summary`, `classify_unavailability`,
     `build_search_links`) for sources not yet resolved in Sefaria or open corpora.
  3. Idempotent `rebuild_unresolved_sources_from_shards()` producing `data/unresolved_sources.json`.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_data as hrd  # noqa: E402
from smlib.hebrew_norm import STOPWORDS_HE  # noqa: E402

DATA_DIR = ROOT / "data"
DEFAULT_UNRESOLVED_PATH = DATA_DIR / "unresolved_sources.json"
DEFAULT_OVERRIDES_PATH = ROOT / "local_db" / "external_source_overrides.json"

FORBIDDEN_PLACEHOLDER_SUBSTRINGS: tuple[str, ...] = (
    "מקור חיצוני המובא בגוף המאמר (טרם אומת מתוך טקסט מלא במאגר ספריא המקומי).",
    "מקור חיצוני המובא בגוף המאמר",
    "טרם אומת מתוך טקסט מלא במאגר ספריא המקומי",
    "טרם אומת מתוך טקסט מלא",
)

FORBIDDEN_BOGUS_URLS: tuple[str, ...] = (
    "https://www.sefaria.org/texts",
    "https://www.sefaria.org/texts/",
)

STOPWORDS_SEARCH = set(STOPWORDS_HE) | {
    "בו",
    "בה",
    "לו",
    "לה",
    "לפי",
    "ענין",
    "דבר",
    "אמר",
    "כתוב",
    "כתיב",
    "שנאמר",
    'כמ"ש',
    'וכמ"ש',
    "איתא",
    "דאיתא",
    "מבואר",
    "ידוע",
    "הנה",
    "נראה",
    "וכו",
    "וגו",
    'עכ"ד',
    'עכ"ל',
    'ע"כ',
}

# Normalized Hebrew work title -> (author_or_tradition_he, display_ref_en_base)
KNOWN_WORK_METADATA: dict[str, tuple[str, str]] = {
    "אבני נזר": ('רבי אברהם בורנשטיין מסוכטשוב (בעל ה"אבני נזר", אביו של המחבר)', "Avnei Nezer"),
    "אבני נזר (מסורת בית אבא)": (
        'רבי אברהם בורנשטיין מסוכטשוב (בעל ה"אבני נזר", אביו של המחבר)',
        "Avnei Nezer (Sochatchov Oral Tradition)",
    ),
    "אבני נזר על התורה": ('רבי אברהם בורנשטיין מסוכטשוב (בעל ה"אבני נזר")', "Avnei Nezer on the Torah"),
    "אבני נזר (הגדה של פסח)": ('רבי אברהם בורנשטיין מסוכטשוב (בעל ה"אבני נזר")', "Avnei Nezer on Passover Haggadah"),
    "אגלי טל": ('רבי אברהם בורנשטיין מסוכטשוב (בעל ה"אבני נזר")', "Eglei Tal"),
    'אדמו"ר מקוצק': ("רבי מנחם מנדל מורגנשטרן מקוצק (הרבי מקוצק)", "Kotzker Rebbe"),
    "החוזה מלובלין": ("רבי יעקב יצחק הורוויץ (החוזה מלובלין)", "The Seer of Lublin"),
    "המגיד ממעזריטש": ("רבי דב בער המגיד ממעזריטש", "Maggid of Mezeritch"),
    "אור תורה למגיד ממעזריטש": ("רבי דב בער המגיד ממעזריטש", "Ohr Torah (Maggid of Mezeritch)"),
    "בעל שם טוב": ('רבי ישראל בעל שם טוב (הבעש"ט)', "Baal Shem Tov"),
    "בוצינא דנהורא": ("רבי ברוך ממעזיבוז", "Butzina DiNehora"),
    "ספר יוסיפון": ("יוסיפון (דברי הימים לימי בית שני)", "Sefer Yosippon"),
    "פני יהושע": ("רבי יעקב יהושע פלק (בעל הפני יהושע)", "Pnei Yehoshua"),
    'חידושי הר"ן': ('רבנו נסים בן ראובן מגירונדי (הר"ן)', "Chiddushei HaRan"),
    'ריטב"א': ('רבנו יום טוב בן אברהם אלאשבילי (הריטב"א)', "Ritva"),
    "מלחמת השם": ('רבנו משה בן נחמן (הרמב"ן) בהגנה על הרי"ף', "Milchemet Hashem (Ramban on Rif)"),
    "תוספות": ("בעלי התוספות", "Tosafot"),
    'ב"ח': ('רבי יואל סירקיש (בעל ה"בית חדש")', "Bach (Bayit Chadash)"),
    "דרישה": ('רבי יהושע פלק כץ (בעל ה"סמ"ע")', "Derishah"),
    'ספר מצוות גדול (סמ"ג)': ('רבי משה מקוצי (בעל הסמ"ג)', "Sefer Mitzvot Gadol (Semag)"),
    "ספר מצוות גדול": ('רבי משה מקוצי (בעל הסמ"ג)', "Sefer Mitzvot Gadol (Semag)"),
    "ספר העיטור": ("רבי יצחק בן אבא מרי ממארסיי (בעל העיטור)", "Sefer HaIttur"),
    'מהר"י וייל': ('רבי יעקב וייל (מהר"י וייל)', "Responsa Mahari Weil"),
    'שו"ת הרשב"א': ('רבי שלמה בן אדרת (הרשב"א)', "Responsa HaRashba"),
    'חידושי הרשב"א': ('רבי שלמה בן אדרת (הרשב"א)', "Chiddushei HaRashba"),
    "שאגת אריה": ("רבי אריה לייב גינצבורג (בעל השאגת אריה)", "Responsa Sha'agat Aryeh"),
    'ליקוטי תורה להאריז"ל': ('רבי חיים ויטאל משם האריז"ל', "Likkutei Torah (Arizal)"),
    "שער הכוונות": ('רבי חיים ויטאל משם האריז"ל', "Sha'ar HaKavanot"),
    "שער הפסוקים": ('רבי חיים ויטאל משם האריז"ל', "Sha'ar HaPesukim"),
    "פרי עץ חיים": ('רבי חיים ויטאל משם האריז"ל', "Pri Etz Chaim"),
    'כוונת המקוה להאר"י': ('קבלת האריז"ל (כוונות הטבילה)', "Kavanat HaMikveh (Arizal)"),
    'שלחן ערוך האר"י': ('ליקוט מהלכות והנהגות האריז"ל', "Shulchan Arukh HaAri"),
    'סידור האר"י': ('סידור נוסח האריז"ל עם כוונות', "Siddur HaAri"),
    'כתבי האריז"ל': ('רבי חיים ויטאל ותלמידי האריז"ל', "Writings of the Arizal (Kitvei HaAri)"),
    'פירוש הרמ"ז': ('רבי משה זכות (הרמ"ז)', "Ramaz Commentary"),
    'פירוש הרמ"ז על הזוהר': ('רבי משה זכות (הרמ"ז)', "Ramaz Commentary on the Zohar"),
    "עשרה מאמרות": ('רבי מנחם עזריה מפאנו (הרמ"ע מפאנו)', "Asarah Maamarot (Rama MiPano)"),
    "מאמר חקור דין": ('רבי מנחם עזריה מפאנו (הרמ"ע מפאנו)', "Maamar Chikur Din (Rama MiPano)"),
    "ספר חקור דין": ('רבי מנחם עזריה מפאנו (הרמ"ע מפאנו)', "Sefer Chikur Din (Rama MiPano)"),
    "מגלה עמוקות": ("רבי נתן נטע שפירא מקראקא", "Megalleh Amukkot"),
    "שערי אורה": ("רבי יוסף גיקטיליה", "Sha'arei Orah"),
    'טעמי המצות להרדב"ז': ('רבי דוד בן זמרא (הרדב"ז)', "Ta'amei HaMitzvot (Radbaz)"),
    'מצודת דוד להרדב"ז': ('רבי דוד בן זמרא (הרדב"ז)', "Metzudat David (Radbaz)"),
    "תעלומות חכמה": ("תלעומות חכמה (פירוש על קהלת)", "Taalumot Chokhmah"),
    "זוהר הקדוש": ("תנא רבי שמעון בר יוחאי — ספר הזוהר", "Zohar HaKadosh"),
    "זוהר חדש": ("תנא רבי שמעון בר יוחאי — זוהר חדש", "Zohar Chadash"),
    "הגדה של פסח": ("נוסח הגדה של פסח", "Passover Haggadah"),
    "פיוט מעוז צור": ("פיוט קדמון לחנוכה (מיוחס למרדכי)", "Ma'oz Tzur Piyyut"),
    "פיוט לכה דודי": ("רבי שלמה הלוי אלקבץ", "Lekha Dodi"),
    "פיוט יום ליבשה": ("רבי יהודה הלוי", "Piyyut Yom LeYabasha"),
    "פיוט מוסף לשבת שקלים": ("פיוט למוסף שבת שקלים", "Piyyut for Musaf, Shabbat Shekalim"),
    "נוסח הנרות הללו": ("נוסח הדלקת נר חנוכה", "HaNerot Halalu"),
    "תפילת על הנסים": ("סדר התפילה (מודים / ברכת המזון לחנוכה)", "Al HaNissim Prayer"),
    "תפילת הלל": ("סדר ההלל", "Hallel Liturgy"),
    "תפילת מוסף לשבת": ("סדר תפילת מוסף לשבת", "Shabbos Musaf Liturgy"),
    "תפילת מוסף למועדים": ("סדר תפילת מוסף למועדים", "Festival Musaf Liturgy"),
    "תפילת תחנון": ("סדר התחנון", "Tachanun Liturgy"),
    "ברכת מודים (תפילת שמונה עשרה)": ("תפילת שמונה עשרה — ברכת מודים", "Amidah — Modim"),
    "ברכת את צמח דוד (תפילת שמונה עשרה)": ("תפילת שמונה עשרה — ברכת את צמח דוד", "Amidah — Et Tzemach David"),
    "ברכת המזון (נוסח אשכנז)": ("נוסח ברכת המזון", "Grace After Meals (Birkat HaMazon)"),
    "זמירות שבת": ("זמירות לשבת קודש", "Shabbos Zemirot"),
    "מחזור ראש השנה": ("סדר תפילות ראש השנה", "Rosh Hashanah Machzor"),
    "סידורים": ("סידורי התפילה המסורתיים", "Traditional Prayerbooks (Siddurim)"),
    "ספר המדות לאריסטו": ("אריסטו (ספר המדות / אתיקה לניקומאכוס)", "Nicomachean Ethics (Aristotle)"),
    'פירוש רש"י על בראשית רבה': (
        'הפירוש המיוחס לרש"י על בראשית רבה',
        "Commentary Attributed to Rashi on Bereishit Rabbah",
    ),
    'פירוש הרמב"ן על שיר השירים': (
        'המיוחס לרמב"ן על שיר השירים (רבי עזרא מגירונה)',
        "Commentary Attributed to Ramban on Song of Songs",
    ),
    "פנים יפות": ("רבי פנחס הלוי הורוויץ (בעל ההפלאה)", "Panim Yafot"),
    "תפארת שלמה": ("רבי שלמה הכהן מראדומסק (תפארת שלמה)", "Tiferet Shlomo"),
    "קול שמחה": ("רבי שמחה בונים מפשיסחא", "Kol Simchah"),
    'חידושי הרי"ם': ('רבי יצחק מאיר אלטר מגור (חידושי הרי"ם)', "Chiddushei HaRim"),
    "עבודת ישראל": ("המגיד מקוזניץ (עבודת ישראל)", "Avodat Yisrael"),
    "חידושי אגדות": ('רבי יהודה ליווא מפראג (מהר"ל) / מהרש"א', "Chiddushei Aggadot"),
    'מהר"ל מפראג': ('רבי יהודה ליווא מפראג (מהר"ל)', "Maharal of Prague"),
    'מהר"ל': ('רבי יהודה ליווא מפראג (מהר"ל)', "Maharal of Prague"),
    'ספרי מהר"ל': ('רבי יהודה ליווא מפראג (מהר"ל)', "Works of Maharal of Prague"),
    "נר מצוה": ('רבי יהודה ליווא מפראג (מהר"ל)', "Ner Mitzvah (Maharal)"),
    "נצח ישראל": ('רבי יהודה ליווא מפראג (מהר"ל)', "Netzach Yisrael (Maharal)"),
    "תפארת ישראל": ('רבי יהודה ליווא מפראג (מהר"ל)', "Tiferet Yisrael (Maharal)"),
    "גבורות ה'": ('רבי יהודה ליווא מפראג (מהר"ל)', "Gevurot Hashem (Maharal)"),
    "נתיבות עולם": ('רבי יהודה ליווא מפראג (מהר"ל)', "Netivot Olam (Maharal)"),
    "בעל הטורים": ("רבי יעקב בן אשר (בעל הטורים)", "Ba'al HaTurim"),
    'השגות הרמב"ן על ספר המצוות': ('רבנו משה בן נחמן (הרמב"ן)', "Ramban's Hasagot on Sefer HaMitzvot"),
    'אגרות הרמב"ם': ('רבנו משה בן מימון (הרמב"ם)', "Iggerot HaRambam"),
    'רמב"ם': ('רבנו משה בן מימון (הרמב"ם)', "Rambam, Mishneh Torah"),
    'רמב"ן': ('רבנו משה בן נחמן (הרמב"ן)', "Ramban"),
    'רש"י': ('רבי שלמה יצחקי (רש"י)', "Rashi"),
    'פירוש רש"י': ('רבי שלמה יצחקי (רש"י)', "Rashi Commentary"),
    "חובות הלבבות": ("רבנו בחיי אבן פקודה", "Chovot HaLevavot"),
    "תלמוד בבלי": ("חכמי התלמוד הבבלי", "Babylonian Talmud"),
    "תלמוד ירושלמי": ("חכמי ארץ ישראל — תלמוד ירושלמי", "Jerusalem Talmud"),
    "בראשית רבה": ("מדרש אגדה — בראשית רבה", "Bereshit Rabbah"),
    "מדרש בראשית רבה": ("מדרש אגדה — בראשית רבה", "Bereshit Rabbah"),
    "שמות רבה": ("מדרש אגדה — שמות רבה", "Shemot Rabbah"),
    "ויקרא רבה": ("מדרש אגדה — ויקרא רבה", "Vayikra Rabbah"),
    "במדבר רבה": ("מדרש אגדה — במדבר רבה", "Bamidbar Rabbah"),
    "דברים רבה": ("מדרש אגדה — דברים רבה", "Devarim Rabbah"),
    "מדרש דברים רבה": ("מדרש אגדה — דברים רבה", "Devarim Rabbah"),
    "אסתר רבה": ("מדרש אגדה — אסתר רבה", "Esther Rabbah"),
    "מדרש אסתר רבה": ("מדרש אגדה — אסתר רבה", "Esther Rabbah"),
    "מדרש רבה": ("מדרש רבה על התורה והמגילות", "Midrash Rabbah"),
    'מדרש חז"ל': ('מדרשי חז"ל', "Midrash Chazal"),
    "מדרש אגדה": ("מדרש אגדה", "Midrash Aggadah"),
    "מאמר קדמונים": ("מאמר חכמים קדמונים (מבחר הפנינים)", "Sayings of the Ancients (Mivchar HaPeninim)"),
    "מבחר הפנינים": ("רבי שלמה אבן גבירול (מבחר הפנינים)", "Mivchar HaPeninim"),
    "מכילתא דרבי ישמעאל": ("מדרש הלכה — מכילתא דרבי ישמעאל", "Mekhilta DeRabbi Yishmael"),
    "ספרא": ("מדרש הלכה — ספרא (תורת כהנים)", "Sifra"),
    "ספרי": ("מדרש הלכה — ספרי", "Sifrei"),
    "מדרש תנחומא": ("מדרש תנחומא", "Midrash Tanchuma"),
    "פסיקתא רבתי": ("פסיקתא רבתי", "Pesikta Rabbati"),
    "פסיקתא": ("פסיקתא דרב כהנא / רבתי", "Pesikta"),
    "אוצר מדרשים": ("אוצר מדרשים (אייזנשטיין)", "Otzar Midrashim"),
    "ספר חסידים": ("רבי יהודה החסיד", "Sefer Chasidim"),
    "ילקוט שמעוני": ("ילקוט שמעוני", "Yalkut Shimoni"),
    "פרקי דרבי אליעזר": ("פרקי דרבי אליעזר", "Pirkei DeRabbi Eliezer"),
    "תנא דבי אליהו": ("תנא דבי אליהו", "Tanna DeBei Eliyahu"),
    "ספרי קבלה": ("ספרות הקבלה הכללית", "Kabbalistic Works"),
    "ספרי קבלה וחסידות": ("ספרות הקבלה והחסידות הכללית", "Kabbalistic & Chassidic Works"),
    "ספרי חסידות (דורשי רשומות)": ("דורשי רשומות בספרי החסידות", "Chassidic Works (Dorshei Reshumot)"),
    'דברי חז"ל': ("דברי חכמינו זכרונם לברכה", "Words of the Sages (Chazal)"),
}


def is_placeholder_excerpt(text: str | None) -> bool:
    """Return True if `text` contains any prohibited synthetic external-source placeholder."""
    t = (text or "").strip()
    if not t:
        return False
    return any(sub in t for sub in FORBIDDEN_PLACEHOLDER_SUBSTRINGS)


def is_forbidden_url(url: str | None) -> bool:
    u = (url or "").strip()
    return u in FORBIDDEN_BOGUS_URLS


def normalize_source_key(display_ref_he: str) -> str:
    """Canonical grouping key for an external/unresolved reference across discourses."""
    s = (display_ref_he or "").strip()
    s = s.replace("״", '"').replace("׳", "'")
    s = re.sub(r"\s+", " ", s).strip(" .,:;")
    return s or "מקור-לא-מזוהה"


def _clean_match_prefix(s: str) -> str:
    return s.replace("״", '"').replace("׳", "'").strip()


def parse_work_and_locus(
    display_ref_he: str,
    requested_refs: list[str] | None = None,
) -> tuple[str, str, str, str]:
    """
    Extract `(work_title_he, locator_he, author_or_tradition_he, display_ref_en)` from
    Hebrew reference metadata and optional original Sefaria/author ref strings.
    """
    disp = (display_ref_he or "").strip()
    work = disp
    locator = ""

    # 1. Split on depth-0 comma if first part looks like a work title
    def _find_depth0(text: str, needle: str) -> int:
        depth = 0
        for idx in range(len(text) - len(needle) + 1):
            ch = text[idx]
            if ch == "(":
                depth += 1
            elif ch == ")" and depth > 0:
                depth -= 1
            elif depth == 0 and text.startswith(needle, idx):
                return idx
        return -1

    comma_pos = _find_depth0(disp, ", ")
    if comma_pos > 0:
        work, locator = disp[:comma_pos].strip(), disp[comma_pos + 2 :].strip()
    else:
        # 2. Split on depth-0 ` על <target>` (commentaries like פני יהושע על שבת כ"א ע"ב)
        al_pos = _find_depth0(disp, " על ")
        if al_pos > 0 and not disp.startswith(("פירוש ", "השגות ")):
            work = disp[:al_pos].strip()
            locator = f"על {disp[al_pos + 4 :].strip()}"
        else:
            # 3. Balanced trailing parenthetical annotation (e.g. "הגדה של פסח (אנוס על פי הדיבור)")
            m_par = re.match(r"^(.+?)\s*\(([^()]+)\)$", disp)
            if m_par and len(m_par.group(1).strip()) >= 3:
                head = m_par.group(1).strip()
                inner = m_par.group(2).strip()
                sub_work, sub_loc, _sub_auth, _sub_en = parse_work_and_locus(head)
                if sub_loc:
                    work = sub_work
                    locator = f"{sub_loc} ({inner})"
                else:
                    work = head
                    locator = inner
            else:
                # 4. Zohar / folio pattern (`זוהר הקדוש ח"א דף ב' ע"ב`)
                m_zh = re.match(r"^(זוהר\s+(?:הקדוש|חדש))\s+(ח[\"״]?.+)$", disp)
                if m_zh:
                    work, locator = m_zh.group(1).strip(), m_zh.group(2).strip()
                else:
                    # 5. Trailing Hebrew numeral/gematria locator (`שאגת אריה נ"ג`, `יומא כ"ח ע"ב`)
                    m_loc = re.match(
                        r"^(.+?)\s+([\u05D0-\u05EA\"״'׳]+(?::[\u05D0-\u05EA\"״'׳]+)+|[\u05D0-\u05EA]{1,4}[\"״'׳](?:\s+ע[\"״][אב])?)$",
                        disp,
                    )
                    if m_loc and len(m_loc.group(1).strip()) >= 3:
                        work, locator = m_loc.group(1).strip(), m_loc.group(2).strip()

    # Look up metadata by longest matching normalized prefix
    disp_clean = _clean_match_prefix(disp)
    work_clean = _clean_match_prefix(work)
    author_he = ""
    en_base = ""
    for cand in (disp_clean, work_clean):
        for k, (auth, en_lbl) in sorted(
            KNOWN_WORK_METADATA.items(), key=lambda kv: len(_clean_match_prefix(kv[0])), reverse=True
        ):
            kc = _clean_match_prefix(k)
            if cand == kc or cand.startswith((kc + " ", kc + ",")):
                author_he = auth
                en_base = en_lbl
                if len(work) > len(k) and work_clean.startswith(kc) and not locator:
                    rem = disp[len(k) :].strip(" ,")
                    if rem:
                        work = disp[: len(k)].strip()
                        locator = rem
                break
        if author_he:
            break

    # Derive English display hint from requested_refs if ASCII English ref exists, else en_base
    display_ref_en = ""
    req_en = [
        r
        for r in (requested_refs or [])
        if r and not r.startswith(hrd.EXTERNAL_REF_PREFIXES) and re.search(r"[A-Za-z]", r)
    ]
    if req_en:
        display_ref_en = req_en[0]
    elif en_base:
        display_ref_en = en_base

    return work or disp, locator, author_he, display_ref_en


def extract_surrounding_context(source_raw: str, char_start: int, char_end: int, max_len: int = 360) -> str:
    """Return a clean word-boundary-snapped window of `source_raw` surrounding `[char_start:char_end]`."""
    raw = source_raw or ""
    if not raw or len(raw) <= max_len:
        return raw.strip()
    cs = max(0, min(len(raw), char_start))
    ce = max(cs, min(len(raw), char_end))
    if (ce - cs) >= max_len:
        return raw[cs:ce].strip()
    pad = (max_len - (ce - cs)) // 2
    start = max(0, cs - pad)
    end = min(len(raw), start + max_len)
    if end - start < max_len:
        start = max(0, end - max_len)
    if start > 0:
        sp = raw.rfind(" ", 0, start)
        if sp != -1 and (start - sp) < 28:
            start = sp + 1
        elif start <= cs:
            sp2 = raw.find(" ", start, cs + 1)
            if sp2 != -1:
                start = sp2 + 1
    if end < len(raw):
        sp = raw.find(" ", end)
        if sp != -1 and (sp - end) < 28:
            end = sp
        else:
            sp2 = raw.rfind(" ", ce, end + 1)
            if sp2 != -1:
                end = sp2
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(raw) else ""
    return f"{prefix}{raw[start:end].strip()}{suffix}".strip()


def extract_step_summary(seg_obj: dict[str, Any], char_start: int, char_end: int, max_len: int = 220) -> str:
    """Return the relevant sub-segment or segment marginal `step_he` summary explaining this citation's context."""
    subs = (seg_obj.get("editorial") or {}).get("sub_segments") or []
    txt = ""
    for sub in subs:
        if sub.get("raw_start", 0) <= char_start and char_end <= sub.get("raw_end", 0):
            txt = (sub.get("step_he") or "").strip()
            break
    if not txt:
        txt = (seg_obj.get("step_he") or "").strip()
    if len(txt) <= max_len:
        return txt
    cut = txt[:max_len]
    sp = cut.rfind(" ")
    if sp > max_len // 2:
        cut = cut[:sp]
    return cut.strip() + "..."


def classify_unavailability(
    display_ref_he: str,
    exact_text: str,
    requested_refs: list[str],
    checked_providers: list[dict[str, Any]],
    candidate_leads: list[dict[str, Any]],
) -> tuple[str, str, str]:
    """Classify why primary text is unavailable and generate crisp Hebrew & English explanations."""
    disp = (display_ref_he or "").strip()
    disp_norm = _clean_match_prefix(disp)
    exact = (exact_text or "").strip()

    oral_works = ("אבני נזר", 'אדמו"ר מקוצק', "החוזה מלובלין", "המגיד ממעזריטש", "בעל שם טוב")
    is_halachic_avnei = "אבני נזר" in disp_norm and any(
        k in disp_norm for k in ("יורה דעה", "אורח חיים", "אבן העזר", "חושן משפט", "אגלי טל")
    )
    if not is_halachic_avnei and any(disp_norm == w or disp_norm.startswith((w + " ", w + " (")) for w in oral_works):
        if any(cue in exact for cue in ("שמעתי", "אמר", "הגיד", 'כ"ק', "אבי", "זקיני", "פירש")) or disp_norm in (
            "אבני נזר",
            "אבני נזר על התורה",
            "אבני נזר (מסורת בית אבא)",
            'אדמו"ר מקוצק',
            "החוזה מלובלין",
            "המגיד ממעזריטש",
            "בעל שם טוב",
        ):
            return (
                "oral_or_family_tradition",
                "מסורת תורה שבעל-פה ושמועות מבית אבא או רבותינו הקדושים שטרם אותרו בנוסח כתוב מלא במאגרים המקוונים.",
                "Oral or family tradition transmitted from the author's father (Avnei Nezer) or earlier Chassidic masters without a verbatim text match in connected online corpora.",
            )

    general_refs = (
        "ספרי קבלה",
        "ספרי קבלה וחסידות",
        "ספרי חסידות (דורשי רשומות)",
        'דברי חז"ל',
        "סידורים",
        'כתבי האריז"ל',
        'כתבי האר"י',
        'האר"י',
        "זוהר הקדוש",
        "זוהר",
        'מהר"ל מפראג',
        'מהר"ל',
        'ספרי מהר"ל',
        "מדרש",
        'מדרש חז"ל',
        "מדרש רבה",
        "תלמוד בבלי",
        'פירוש רש"י',
        "פרי עץ חיים",
        'חידושי הרי"ם',
        "עבודת ישראל",
        "פנים יפות",
        "תפארת שלמה",
    )
    if disp_norm in general_refs:
        return (
            "general_unspecified_reference",
            "הפניה כללית לספר או לקבוצת ספרים ללא ציון פרק או דף מדויק, ולכן טרם אומתה מול מראה מקום ספציפי.",
            "General or collective reference without a specific chapter/page locator; exact verbatim source locus has not yet been pinpointed.",
        )

    known_corpus_works = (
        "תלמוד בבלי",
        "תלמוד ירושלמי",
        'רש"י',
        'רמב"ם',
        'רמב"ן',
        "תוספות",
        'מהרש"א',
        "חידושי אגדות",
        "חדושי אגדות",
        "פני יהושע",
        'חידושי הר"ן',
        'ריטב"א',
        "מלחמת השם",
        "בעל הטורים",
        'ב"ח',
        "דרישה",
        "שאגת אריה",
        "ספר העיטור",
        "ספר מצוות גדול",
        'סמ"ג',
        'מהר"י וייל',
        'שו"ת הרשב"א',
        "חובות הלבבות",
        'השגות הרמב"ן',
        'אגרות הרמב"ם',
        "יומא",
        "בראשית רבה",
        "ויקרא רבה",
        "שמות רבה",
        "דברים רבה",
        "אסתר רבה",
        "מכילתא",
        "ספרא",
        "תנחומא",
        "פסיקתא",
        "אוצר מדרשים",
        "מדרש אגדה",
        "זוהר",
        "שער הכוונות",
        "שער הפסוקים",
        "פרי עץ חיים",
        "ליקוטי תורה להאריז",
        "שערי אורה",
        "עשרה מאמרות",
        "חקור דין",
        "מגלה עמוקות",
        "תעלומות חכמה",
        "תפארת שלמה",
        'חידושי הרי"ם',
        "פנים יפות",
        "עבודת ישראל",
        "אור תורה",
        "מאמר קדמונים",
        "יוסיפון",
        'מהר"ל',
        "נר מצוה",
        "נצח ישראל",
        "תפארת ישראל",
        "גבורות ה'",
        "הגדה של פסח",
        "מעוז צור",
        "לכה דודי",
        "יום ליבשה",
        "על הנסים",
        "הנרות הללו",
        "הלל",
        "תחנון",
        "מוסף",
        "זמירות שבת",
        "ברכת המזון",
        "את צמח דוד",
        "אגלי טל",
        "אבני נזר",
        'רמ"ז',
    )
    if (
        is_halachic_avnei
        or candidate_leads
        or any(cp.get("status") == "no_confident_match" for cp in checked_providers)
        or any(w in disp_norm for w in known_corpus_works)
    ):
        return (
            "locus_not_matched_in_available_text",
            "החיבור או חלקו נמצאו במאגרים שנבדקו, אך הלשון המצוטטת במאמר טרם הותאמה בוודאות מספקת לפסקה ספציפית.",
            "The work (or related passages) exists in checked repositories, but the exact phrasing quoted in this discourse could not yet be deterministically aligned to a single paragraph.",
        )

    return (
        "not_in_sefaria_or_open_corpora",
        "טקסט המקור המלא אינו מצוי כעת בספריא או במאגרים העבריים הפתוחים שנבדקו (אוצריא, ויקיטקסט, דיקטה, אוצר הספרים היהודי, פרויקט בן-יהודה, סידור פתוח ודעת).",
        "The full primary source text is not currently available in Sefaria or the connected open Hebrew text libraries (Otzaria, Hebrew Wikisource, Dicta Library, JewishBooks, Project Ben-Yehuda, Open Siddur, Daat).",
    )


def _extract_search_keywords(work_title_he: str, exact_text: str) -> str:
    raw_words = re.findall(r"[\u05D0-\u05EA\"״'׳]{2,}", exact_text or "")
    kept: list[str] = []
    for w in raw_words:
        w_clean = w.replace('"', "").replace("״", "").replace("'", "").replace("׳", "")
        if len(w_clean) >= 2 and w not in STOPWORDS_SEARCH and w_clean not in STOPWORDS_SEARCH:
            kept.append(w_clean)
        if len(kept) >= 5:
            break
    if work_title_he and work_title_he not in ('דברי חז"ל', "ספרי קבלה", "ספרי קבלה וחסידות", "סידורים"):
        q = f"{work_title_he} {' '.join(kept[:3])}".strip()
    else:
        q = " ".join(kept[:5]).strip() or work_title_he
    return q


def build_search_links(
    work_title_he: str,
    display_ref_he: str,
    exact_text: str,
    requested_refs: list[str] | None = None,
) -> list[dict[str, str]]:
    """Build targeted external search URLs (Sefaria, Wikisource, HebrewBooks) — never broken `/texts` links."""
    q_he = _extract_search_keywords(work_title_he or display_ref_he, exact_text)
    q_work = (work_title_he or display_ref_he).strip()
    links: list[dict[str, str]] = [
        {
            "provider": "sefaria_search",
            "label_he": "חפש בספריא ↗",
            "label_en": "Search on Sefaria ↗",
            "url": f"https://www.sefaria.org/search?q={urllib.parse.quote_plus(q_he)}&tab=text&tvar=1&tsort=relevance&svar=1&ssort=relevance",
        },
        {
            "provider": "wikisource_he_search",
            "label_he": "חפש בוויקיטקסט ↗",
            "label_en": "Search Hebrew Wikisource ↗",
            "url": f"https://he.wikisource.org/w/index.php?search={urllib.parse.quote_plus(q_work)}&ns0=1",
        },
        {
            "provider": "jewishbooks_search",
            "label_he": "חפש באוצר הספרים היהודי ↗",
            "label_en": "Search JewishBooks Wiki ↗",
            "url": f"https://wiki.jewishbooks.org.il/mediawiki/index.php?search={urllib.parse.quote_plus(q_work)}",
        },
        {
            "provider": "hebrewbooks_search",
            "label_he": "חפש בהיברובוקס (גוגל) ↗",
            "label_en": "Search HebrewBooks ↗",
            "url": f"https://www.google.com/search?q={urllib.parse.quote_plus(f'site:hebrewbooks.org {q_he}')}",
        },
    ]
    return links


def load_confirmed_oral_uids(overrides_path: Path = DEFAULT_OVERRIDES_PATH) -> set[str]:
    """Load confirmed oral-tradition unresolved IDs from curated overrides when present."""
    if not overrides_path.exists():
        return set()
    try:
        doc = json.loads(overrides_path.read_text(encoding="utf-8"))
        confirmed = doc.get("confirmed_oral_by_unresolved_id") or {}
        if isinstance(confirmed, dict):
            return {str(k).strip() for k in confirmed.keys() if str(k).strip()}
    except Exception:
        return set()
    return set()


def load_existing_unresolved_meta(path: Path = DEFAULT_UNRESOLVED_PATH) -> dict[str, dict[str, Any]]:
    """Load prior per-citation unresolved metadata so repeated rebuilds preserve provider/lead history."""
    if not path.exists():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return {e["citation_id"]: e for e in doc.get("entries", []) if isinstance(e, dict) and e.get("citation_id")}
    except Exception:
        return {}


def infer_pipeline_origin(citation_id: str, existing_origin: str | None = None) -> str:
    if existing_origin in ("extraction_pipeline", "vague_pipeline", "compact_packet_cue", "legacy_migration"):
        return existing_origin
    if citation_id.startswith("cit-vag-"):
        return "vague_pipeline"
    if "-ext" in citation_id:
        return "compact_packet_cue"
    if re.search(r"-s\d{2}-\d{2}$", citation_id):
        return "extraction_pipeline"
    return "legacy_migration"


def rebuild_unresolved_sources_from_shards(
    shard_docs: dict[str, dict[str, Any]],
    toc_meta_by_mid: dict[str, dict[str, Any]] | None = None,
    extra_meta_by_cid: dict[str, dict[str, Any]] | None = None,
    out_path: Path = DEFAULT_UNRESOLVED_PATH,
    *,
    confirmed_oral_uids: set[str] | None = None,
    overrides_path: Path = DEFAULT_OVERRIDES_PATH,
    write: bool = True,
) -> dict[str, Any]:
    """
    Scan all shard documents and emit `data/unresolved_sources.json` covering 100% of
    citations with unavailable source text (`source_text_available == False` or
    `verification.status == 'unconfirmed_marked_circle'`).
    """
    prior_by_cid = load_existing_unresolved_meta(out_path)
    extra_by_cid = extra_meta_by_cid or {}
    confirmed_oral_set = (
        set(confirmed_oral_uids) if confirmed_oral_uids is not None else load_confirmed_oral_uids(overrides_path)
    )
    toc_meta = toc_meta_by_mid or {}

    if not toc_meta and (DATA_DIR / "toc.json").exists():
        toc_doc = json.loads((DATA_DIR / "toc.json").read_text(encoding="utf-8"))
        for vol in toc_doc.get("volumes", []):
            for sec in vol.get("sections", []):
                for yr in sec.get("years", []):
                    for m_entry in yr.get("maamarim", []):
                        toc_meta[m_entry["maamar_id"]] = {
                            "section_title_he": sec.get("title_he", sec.get("section_id", "")),
                            "shard_path": m_entry.get("shard_path", ""),
                        }

    entries: list[dict[str, Any]] = []
    unique_keys: set[str] = set()
    by_category: Counter[str] = Counter()
    by_reason: Counter[str] = Counter()
    by_res_status: Counter[str] = Counter()

    for mid, doc in sorted(shard_docs.items()):
        segs_by_idx = {s["seg_index"]: s for s in doc.get("segments", [])}
        sec_id = doc["section_id"]
        sec_title_he = toc_meta.get(mid, {}).get("section_title_he") or sec_id
        shard_path = toc_meta.get(mid, {}).get("shard_path") or f"data/maamarim/{sec_id}/{mid}.json"
        yr_he = doc["year"]["hebrew"]
        hdr_he = doc["title"]["header_he"]

        for cit in doc.get("citations", []):
            is_unavail = (
                cit.get("source_text_available") is False
                or cit.get("source_provider") == "unavailable"
                or cit.get("verification", {}).get("status") == "unconfirmed_marked_circle"
            )
            if not is_unavail:
                continue

            cid = cit["citation_id"]
            uid = cit.get("unresolved_source_id") or f"unres-{cid}"
            cit["unresolved_source_id"] = uid
            cit["source_text_available"] = False
            cit["source_provider"] = "unavailable"
            cit["canonical_excerpt_he"] = ""
            cit["sefaria_url"] = ""

            prior = prior_by_cid.get(cid, {})
            extra = extra_by_cid.get(cid, {})

            seg_idx = cit["seg_index"]
            seg_obj = segs_by_idx[seg_idx]
            anc = cit["source_anchor"]
            disp_he = cit["display_ref_he"]
            s_key = extra.get("source_key") or prior.get("source_key") or normalize_source_key(disp_he)
            unique_keys.add(s_key)

            req_refs_raw = list(extra.get("requested_refs") or prior.get("requested_refs") or [])
            if cit.get("sefaria_ref") and cit["sefaria_ref"] not in req_refs_raw:
                req_refs_raw.append(cit["sefaria_ref"])
            req_refs = list(dict.fromkeys(r for r in req_refs_raw if r))

            work_he, loc_he, auth_he, disp_en = parse_work_and_locus(disp_he, req_refs)
            checked_providers = extra.get("checked_providers")
            if checked_providers is None:
                checked_providers = prior.get("checked_providers") or [
                    {
                        "provider": "sefaria",
                        "query": req_refs[0] if req_refs else disp_he,
                        "status": "not_found",
                        "detail": "Not present in local Sefaria SQLite database.",
                    }
                ]

            candidate_leads = extra.get("candidate_leads")
            if candidate_leads is None:
                candidate_leads = prior.get("candidate_leads") or []

            reason_code, detail_he, detail_en = classify_unavailability(
                disp_he,
                anc["exact_text"],
                req_refs,
                checked_providers,
                candidate_leads,
            )
            has_strong_lead = any(float(ld.get("overlap", 0.0)) >= 0.40 for ld in candidate_leads)
            if uid in confirmed_oral_set or (
                prior.get("resolution_status") == "confirmed_oral_tradition"
                and reason_code == "oral_or_family_tradition"
                and not (extra.get("candidate_leads") and has_strong_lead)
            ):
                res_status = "confirmed_oral_tradition"
            elif has_strong_lead:
                res_status = "needs_blind_verification"
            elif reason_code in (
                "oral_or_family_tradition",
                "not_in_sefaria_or_open_corpora",
                "general_unspecified_reference",
            ):
                res_status = "needs_manual_text"
            else:
                res_status = "open"

            step_sum = extract_step_summary(seg_obj, anc["char_start"], anc["char_end"])
            ctx_he = extract_surrounding_context(seg_obj["source_raw"], anc["char_start"], anc["char_end"])
            g_note = ((cit.get("diyuk_check") or {}).get("girsa_variant_note_he") or "").strip()
            d_phrase = ((cit.get("diyuk_check") or {}).get("diyuk_phrase_he") or "").strip()
            attr_note = (cit.get("attribution_note_he") or "").strip()

            entry: dict[str, Any] = {
                "unresolved_id": uid,
                "citation_id": cid,
                "maamar_id": mid,
                "section_id": sec_id,
                "section_title_he": sec_title_he,
                "year_he": yr_he,
                "maamar_header_he": hdr_he,
                "shard_path": shard_path,
                "seg_index": seg_idx,
                "sefaria_segment_ref": seg_obj["sefaria_segment_ref"],
                "source_anchor": anc,
                "surrounding_context_he": ctx_he,
                "display_ref_he": disp_he,
                **({"display_ref_en": disp_en} if disp_en else {}),
                "source_key": s_key,
                "requested_refs": req_refs,
                "work_title_he": work_he,
                **({"locator_he": loc_he} if loc_he else {}),
                **({"author_or_tradition_he": auth_he} if auth_he else {}),
                "category": cit["category"],
                "citation_mode": cit["citation_mode"],
                "usage_role": cit["usage_role"],
                **({"step_summary_he": step_sum} if step_sum else {}),
                **({"attribution_note_he": attr_note} if attr_note else {}),
                **({"girsa_variant_note_he": g_note} if g_note else {}),
                **({"diyuk_phrase_he": d_phrase} if d_phrase else {}),
                "unavailability_reason": reason_code,
                "unavailability_detail_he": detail_he,
                "unavailability_detail_en": detail_en,
                "checked_providers": checked_providers,
                "candidate_leads": candidate_leads,
                "search_links": build_search_links(work_he, disp_he, anc["exact_text"], req_refs),
                "pipeline_origin": infer_pipeline_origin(
                    cid, extra.get("pipeline_origin") or prior.get("pipeline_origin")
                ),
                "audit_id": cit["verification"]["audit_id"],
                "resolution_status": res_status,
            }
            entries.append(entry)
            by_category[cit["category"]] += 1
            by_reason[reason_code] += 1
            by_res_status[res_status] += 1

    entries.sort(key=lambda e: (e["maamar_id"], e["seg_index"], e["source_anchor"]["char_end"], e["citation_id"]))
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "description": "Catalog of citations whose primary source text is not currently available in Sefaria or connected open Hebrew corpora. Add verified source texts to local_db/external_source_overrides.json and run scripts/apply_external_source_fixes.py.",
        "summary": {
            "total_unresolved_citations": len(entries),
            "unique_sources": len(unique_keys),
            "by_category": dict(sorted(by_category.items())),
            "by_reason": dict(sorted(by_reason.items())),
            "by_resolution_status": dict(sorted(by_res_status.items())),
        },
        "entries": entries,
    }
    if write:
        from smlib.io import atomic_write_json

        atomic_write_json(out_path, payload)
    return payload
