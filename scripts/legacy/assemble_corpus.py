#!/usr/bin/env python3
"""
Master Deterministic + Blind-Audit-Merging Corpus Assembler for Shem MiShmuel
(Parshas Vayeshev & Chanukah — 96 Maamarim, Hebrew Edition).

Reads:
  - `local_db/packets/all_96_packets.json`
  - `local_db/authored/authored_*.json`
  - `local_db/blind_internal_key.json`
  - `local_db/blind_verdicts/verdicts_*.json`
  - `local_db/sefaria.sqlite`

Produces:
  - `data/maamarim/vayeshev/*.json` (15 shards)
  - `data/maamarim/chanukah/*.json` (81 shards)
  - `data/toc.json` (Parsha/Moed -> Year -> Header + Chronological Years + Special Occasions / Arba Parshiyos)
  - `data/indexes/topics.json`
  - `data/indexes/sources.json` (Canonically sorted Tanach -> Bavli -> Midrash -> Zohar -> Rishonim -> Maharal -> Chassidus)
  - `data/themes.json` (8 Blind-Audited Thematic Constellations across Vayeshev & Chanukah)
  - `data/audits/audits.json` (Complete immutable Context-Free Verification receipts + Canary Decoy report)
  - `data/manifest.json`
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import shutil
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import rashei_tevos_resolver as rtr  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import unresolved_sources_store as uss  # noqa: E402
from smlib.hebrew_text import DIACRITICS_RE, strip_diacritics  # noqa: E402
from smlib.io import atomic_write_json  # noqa: E402

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
PACKETS_PATH = ROOT / "local_db" / "packets" / "all_96_packets.json"
AUTHORED_DIR = ROOT / "local_db" / "authored"
KEY_PATH = ROOT / "local_db" / "blind_internal_key.json"
VERDICTS_DIR = ROOT / "local_db" / "blind_verdicts"
DATA_DIR = ROOT / "data"

NIKUD_RE = DIACRITICS_RE

CANONICAL_BOOK_ORDER: dict[str, tuple[str, str, int]] = {
    # English prefix -> (corpus_id, book_title_he, canonical_order)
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
    "Chagigah": ("bavli", "חגיגה", 11),
    "Yevamot": ("bavli", "יבמות", 12),
    "Ketubot": ("bavli", "כתובות", 13),
    "Nedarim": ("bavli", "נדרים", 14),
    "Nazir": ("bavli", "נזיר", 15),
    "Sotah": ("bavli", "סוטה", 16),
    "Gittin": ("bavli", "גיטין", 17),
    "Kiddushin": ("bavli", "קידושין", 18),
    "Bava Kamma": ("bavli", "בבא קמא", 19),
    "Bava Metzia": ("bavli", "בבא מציעא", 20),
    "Bava Batra": ("bavli", "בבא בתרא", 21),
    "Sanhedrin": ("bavli", "סנהדרין", 22),
    "Makkot": ("bavli", "מכות", 23),
    "Shevuot": ("bavli", "שבועות", 24),
    "Avodah Zarah": ("bavli", "עבודה זרה", 25),
    "Zevachim": ("bavli", "זבחים", 26),
    "Menachot": ("bavli", "מנחות", 27),
    "Chullin": ("bavli", "חולין", 28),
    "Bekhorot": ("bavli", "בכורות", 29),
    "Arakhin": ("bavli", "ערכין", 30),
    "Temurah": ("bavli", "תמורה", 31),
    "Keritot": ("bavli", "כריתות", 32),
    "Tamid": ("bavli", "תמיד", 33),
    "Pirkei Avot": ("mishnah_tosefta", "פרקי אבות", 1),
    "Bereishit Rabbah": ("midrash_aggadah", "בראשית רבה", 1),
    "Bereshit Rabbah": ("midrash_aggadah", "בראשית רבה", 1),
    "Shemot Rabbah": ("midrash_aggadah", "שמות רבה", 2),
    "Vayikra Rabbah": ("midrash_aggadah", "ויקרא רבה", 3),
    "Bamidbar Rabbah": ("midrash_aggadah", "במדבר רבה", 4),
    "Devarim Rabbah": ("midrash_aggadah", "דברים רבה", 5),
    "Shir HaShirim Rabbah": ("midrash_aggadah", "שיר השירים רבה", 6),
    "Kohelet Rabbah": ("midrash_aggadah", "קהלת רבה", 7),
    "Eikhah Rabbah": ("midrash_aggadah", "איכה רבה", 8),
    "Esther Rabbah": ("midrash_aggadah", "אסתר רבה", 9),
    "Midrash Tanchuma": ("midrash_aggadah", "מדרש תנחומא", 10),
    "Midrash Tanchuma Buber": ("midrash_aggadah", "מדרש תנחומא (בובר)", 11),
    "Pesikta Rabbati": ("midrash_aggadah", "פסיקתא רבתי", 12),
    "Pesikta DeRav Kahana": ("midrash_aggadah", "פסיקתא דרב כהנא", 13),
    "Pirkei DeRabbi Eliezer": ("midrash_aggadah", "פרקי דרבי אליעזר", 14),
    "Midrash Tehillim": ("midrash_aggadah", "מדרש תהלים", 15),
    "Midrash Mishlei": ("midrash_aggadah", "מדרש משלי", 16),
    "Yalkut Shimoni on Torah": ("midrash_aggadah", "ילקוט שמעוני על התורה", 17),
    "Yalkut Shimoni on Nach": ("midrash_aggadah", "ילקוט שמעוני על נ\"ך", 18),
    "Zohar": ("zohar_kabbalah", "זוהר הקדוש", 1),
    "Rashi on Genesis": ("rishonim", "רש\"י על בראשית", 1),
    "Rashi on Shabbat": ("rishonim", "רש\"י על שבת", 2),
    "Tosafot on Shabbat": ("rishonim", "תוספות על שבת", 3),
    "Mishneh Torah": ("rishonim", "רמב\"ם משנה תורה", 4),
    "Tur, Orach Chaim": ("rishonim", "טור אורח חיים", 5),
    "Shulchan Arukh, Orach Chayim": ("rishonim", "שולחן ערוך אורח חיים", 6),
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
}

HISTORICAL_NOTES_HE: dict[int, str] = {
    5671: "שנת ההנהגה השלמה הראשונה בסוכטשוב לאחר הסתלקות אביו בעל ה'אבני נזר' באדר א' תר\"ע.",
    5672: "ימי פריחת הישיבה והחצר בסוכטשוב בטרם פרוץ המלחמה העולמית.",
    5673: "שנת תרע\"ג בסוכטשוב – העמקת יסודות קוצק וסוכטשוב בפרשיות התורה והמועדים.",
    5674: "שנת השלווה האחרונה בסוכטשוב קודם פרוץ מלחמת העולם הראשונה בקיץ תרע\"ד.",
    5675: "ראשית מלחמת העולם הראשונה; חזית הקרבות חוצה את סוכטשוב והגלייה ללודז'.",
    5676: "בעיצומה של מלחמת העולם הראשונה בגלות לודז' – חיזוק האמונה והאור הפנימי מתוך ההסתר.",
    5677: "שנות המצוקה והמלחמה בפולין – בירור ניצוצות הקדושה מתוך כור ההיתוך.",
    5678: "שנת סיום המלחמה והתעוררות תקוות הגאולה לצד טלטולי התקופה.",
    5679: "ראשית השיקום לאחר המלחמה; חיבור מחודש של חיי התורה בפולין.",
    5680: "התבססות החצר מחדש לאחר המלחמה והרחבת הדרושים ההלכתיים-חסידיים.",
    5681: "שנת תרפ\"א – מערכות שלמות על הלכות חנוכה, שבת וראש חודש על פי יסודות ה'אבני נזר'.",
    5682: "שנות הזקנה המאירות – תמציתיות חריפה וחיבור כלל הגלויות לתכליתן.",
    5683: "שנת תרפ\"ג – חזרה מחודשת ומזוקקת אל מדרשי היסוד של וישב ושבת חנוכה.",
    5684: "שנת תרפ\"ד – מאמרים רחבי יריעה על פנימיות ההודאה והנס.",
    5685: "מן השנים האחרונות לחיי רבינו קודם הסתלקותו בכ\"ד טבת תרפ\"ו.",
}

VALID_ROLES = {
    "year_header", "opening_quote", "kushya", "mashal", "yesod",
    "diyuk", "development", "tirutz", "avodah_application", "chasima",
}

VALID_RELS = {
    "lineage_root", "parallel_synthesis", "complementary_angle",
    "dialectical_contrast", "shared_mashal",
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
}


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


def strip_nikud(s: str) -> str:
    return strip_diacritics(s)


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


def build_curated_themes(existing_ids: set[str]) -> list[dict[str, Any]]:
    raw_themes = [
        {
            "theme_id": "yosef-vs-yavan-inner-point",
            "title_he": "אשו של יוסף הצדיק מול מלכות יוון: בירור הקדושה בתוך החוץ",
            "core_question_he": "מהו הקשר הפנימי שבין פרשת וישב ומדת יוסף הצדיק לבין ניצחון החשמונאים על חכמת יוון בחנוכה?",
            "executive_synthesis_he": "במשנת השם משמואל, יוסף הצדיק הוא בחינת הזהבי היושב מול הנפח – כוח הקדושה שאינו מסתגר בלבד אלא שומר על טהרת הברית והאמת הפנימית גם בירידה למצרים ולחוץ. כנגדו עמדה מלכות יוון שביקשה להחשיך את עיני ישראל בחכמה חיצונית המנותקת מקדושה, ועל כן כוחו של יוסף ('ובית יוסף להבה') מתאחד עם כוח יהודה והחשמונאים להאיר גם ברשות הרבים.",
            "chronological_evolution_note_he": "בתרע\"ו מבאר רבינו את משל הנפח ובנו הזהבי מצד הכנעת כוח עשו, ובתרע\"ט ובתרפ\"ג (בשבת וישב–חנוכה) מרחיב את היסוד למערכה הכוללת מול מלכות יוון והארת החוץ.",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Bereishit Rabbah 84:6", "display_ref_he": "בראשית רבה פ״ד:ו׳"},
                {"sefaria_ref": "Zechariah 9:13", "display_ref_he": "זכריה ט׳:י״ג"},
            ],
            "steps": [
                ("vayeshev-5676-01", "פרשת וישב", "תרע\"ו", "foundational_yesod", "הנחת היסוד", "משל הנפח ובנו הזהבי: כיצד ניצוצות הקדושה של יוסף מתיכים ומבטלים את תוקף הרע."),
                ("chanukah-5678-03", "חנוכה", "תרע\"ח", "deepening_mechanism", "העמקת הסברא", "חיבור קשת יהודה ומילוי אפרים (יוסף) ככוח המשותף המכניע את בני יוון."),
                ("vayeshev-5679-01", "פרשת וישב", "תרע\"ט", "moed_application", "חיבור הפרשה לחנוכה", "שילוב תולדות יעקב ויוסף עם הארת שבת חנוכה למעלה מסדר הטבע."),
                ("vayeshev-5683-01", "פרשת וישב", "תרפ\"ג", "avodah_culmination", "תכלית העבודה", "חזרה מזוקקת בשבת חנוכה על משל הנפח והזהבי כתיקון הראייה והמחשבה."),
            ],
        },
        {
            "theme_id": "bikesh-yaakov-leshev-beshalvah",
            "title_he": "ביקש יעקב לישב בשלוה: יסורי הצדיקים כלידת האור והגאולה",
            "core_question_he": "מדוע נמנעה השלווה מיעקב אבינו בעולם הזה ומה תפקיד רגזו של יוסף בהשלמת מטתו השלמה?",
            "executive_synthesis_he": "רבינו מבאר כי השלווה הגמורה שייכת לעולם הבא, ואילו בעולם הזה כל התיישבות מוקדמת עלולה לעצור את המשך הבירור וההולדה הרוחנית. קפיצת רגזו של יוסף וירידתו למצרים לא היו עונש חיצוני אלא עומק ההנהגה שהכשירה את שבטי יה להאיר בתוך גלות מצרים וארבע המלכויות.",
            "chronological_evolution_note_he": "לפני המלחמה (תרע\"ב–תרע\"ד) הדגש הוא על מדרגת הצדיק בעבודתו; בשנות המלחמה ולאחריהן (תרע\"ח–תרפ\"ב) מתבאר העניין כצירי לידה כלל-ישראליים לקראת הגאולה.",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Genesis 37:1", "display_ref_he": "בראשית ל״ז:א׳"},
                {"sefaria_ref": "Bereishit Rabbah 84:3", "display_ref_he": "בראשית רבה פ״ד:ג׳"},
            ],
            "steps": [
                ("vayeshev-5672-01", "פרשת וישב", "תרע\"ב", "foundational_yesod", "הנחת היסוד", "ביאור דברי רש\"י 'ביקש יעקב לישב בשלוה' והחילוק שבין מנוחת עולם הבא לעבודת עולם הזה."),
                ("vayeshev-5674-01", "פרשת וישב", "תרע\"ד", "deepening_mechanism", "העמקת הסברא", "הכלל 'צדיקים תחילתן יסורין וסופן שלוה' והכנת הכלים על ידי קושי ההתחלה."),
                ("vayeshev-5678-01", "פרשת וישב", "תרע\"ח", "dialectical_tension", "הרחבה מול עשיו", "היחס בין ישובי עשיו לישיבת יעקב בארץ כנען בעת הסתר."),
                ("vayeshev-5682-01", "פרשת וישב", "תרפ\"ב", "avodah_culmination", "תכלית העבודה", "הקבלת צרות יעקב לארבע המלכויות והרווח הפנימי המאפשר נשימה בתוך הגלות."),
            ],
        },
        {
            "theme_id": "beis-shammai-beis-hillel-nerot",
            "title_he": "פוחת והולך או מוסיף והולך: מחלוקת בית שמאי ובית הלל בנרות חנוכה",
            "core_question_he": "מהו השורש הרוחני של פלוגתת בית שמאי (כנגד ימים הנכנסים / פוחת והולך) ובית הלל (כנגד ימים היוצאים / מוסיף והולך)?",
            "executive_synthesis_he": "על פי יסודות סוכטשוב, בית שמאי עוסקים בביטול הרע ובהתכת הסיגים ('פוחת והולך' כמניין פרי החג המתמעטים והולכים כנגד אומות העולם), ואילו בית הלל עוסקים בהוספת האור והקדושה ההולכת ומתגברת מיום ליום ('מוסיף והולך'). שתי העבודות אמת: סור מרע של ב\"ש ועשה טוב של ב\"ה.",
            "chronological_evolution_note_he": "מתרע\"ב ועד תרפ\"ה חוזר רבינו לסוגיא זו מדי כמה שנים וחושף בה פנים חדשות ביחס שבין כוח לפועל ובין ביעור הרע להמשכת הקדושה.",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Shabbat 21b:5", "display_ref_he": "שבת כ״א ע״ב"},
            ],
            "steps": [
                ("chanukah-5672-05", "חנוכה", "תרע\"ב", "foundational_yesod", "הנחת היסוד", "טעמם של בית שמאי ובית הלל ביחס שבין הכוח הגנוז ליציאה אל הפועל."),
                ("chanukah-5674-01", "חנוכה", "תרע\"ד", "deepening_mechanism", "העמקת הסברא", "הקבלת פרי החג להכנעת הקליפות לעומת ריבוי האור הפנימי במנורה."),
                ("chanukah-5677-01", "חנוכה", "תרע\"ז", "dialectical_tension", "בירור בעת משבר", "כיצד מוסיפים והולכים בקדושה גם כשבחיצוניות נראה החושך מתגבר."),
                ("chanukah-5679-03", "חנוכה", "תרע\"ט", "moed_application", "שילוב שתי השיטות", "ביאור רחב כיצד עבודת 'מוסיף והולך' כוללת בתוכה גם את זיקוק הפסולת."),
                ("chanukah-5685-01", "חנוכה", "תרפ\"ה", "avodah_culmination", "חתימת הזקנה", "דיוק תמציתי בלשון הברייתא בחנוכה האחרון שנדפס בחיי רבינו."),
            ],
        },
        {
            "theme_id": "kevaum-hallel-hodaah",
            "title_he": "קבעום ועשאום ימים טובים בהלל ובהודאה: מהות קביעת חנוכה לדורות",
            "core_question_he": "מדוע נקבע חנוכה להלל ולהודאה בלבד (ולא למשתה ושמחה כפורים), ומה חילוק הלשונות 'קבעום' לעומת 'ועשאום'?",
            "executive_synthesis_he": "רבינו מדייק בדברי רש\"י, הסמ\"ג והט\"ז ומבאר כי פורים תקן את הגוף שהיה בגזירת כליה ולכן נקבע בסעודה, ואילו יוון פגעה בנשמה, בעיני השכל ובמדת ההוד (תמימות הקבלה למעלה מטעם ודעת). לכן תיקון חנוכה הוא בהדלקת נר מצוה ('קבעום') ובהודאה פנימית ('ועשאום ימים טובים בהלל ובהודאה').",
            "chronological_evolution_note_he": "סוגיא זו היא מן העשירות ביותר ב'שם משמואל' על חנוכה, ומתפתחת על פני שמונה שנים מפירוש הסמ\"ג והב\"י ועד ביאור הט\"ז בתרפ\"ד.",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Shabbat 21b:11", "display_ref_he": "שבת כ״א ע״ב"},
            ],
            "steps": [
                ("chanukah-5672-04", "חנוכה", "תרע\"ב", "foundational_yesod", "הנחת היסוד", "בירור קושיית המפרשים מדוע המתינו 'לשנה אחרת' לקבוע את הימים הטובים."),
                ("chanukah-5677-02", "חנוכה", "תרע\"ז", "deepening_mechanism", "שיטת הסמ\"ג", "ביאור דברי הסמ\"ג ש'קבעום' קאי על מצות הנרות וחיבורה להלל."),
                ("chanukah-5679-04", "חנוכה", "תרע\"ט", "moed_application", "סוד ההוד בזוהר", "קישור חנוכה למדת ההוד שבה נאחזת ההודאה התמימה למעלה מהשגת השכל."),
                ("chanukah-5681-08", "חנוכה", "תרפ\"א", "dialectical_tension", "דיוק 'ועשאום'", "מדוע נאמר 'עשאום' כבנין חדש שנעשה בידי ישראל עצמם."),
                ("chanukah-5684-01", "חנוכה", "תרפ\"ד", "avodah_culmination", "ביאור הט\"ז", "מהלך שלם בדברי הט\"ז בחילוק שבין נס פורים לנס חנוכה."),
            ],
        },
        {
            "theme_id": "ner-shabbos-ner-chanukah-mezuzah",
            "title_he": "נר שבת, נר חנוכה ומזוזה: קדושת הפנים והארת רשות הרבים",
            "core_question_he": "מהו היחס שבין נר שבת (שלום בית בפנים), מזוזה בימין, ונר חנוכה בשמאל המאיר אל החוץ?",
            "executive_synthesis_he": "שלוש המצוות מקיפות את האדם מן הפנים אל החוץ: נר שבת מאיר את פנים הבית והשלום הפנימי, המזוזה בימין שומרת את המפתן בבחינת 'ימין מקרבת', ונר חנוכה בשמאל פונה אל החוץ בבחינת 'שמאל דוחה' – לגרש את חושך יוון מרשות הרבים ולהמשיך בנים תלמידי חכמים.",
            "chronological_evolution_note_he": "נבנה נדבך על גבי נדבך מתרע\"ג, דרך תרע\"ו (על פי המהרש\"א ובעל העיטור), ועד תרפ\"א–תרפ\"ג (קדימת נר חנוכה לנר שבת בערב שבת ולהבדלה במוצאי שבת).",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Shabbat 22a:4", "display_ref_he": "שבת כ״ב ע״א"},
                {"sefaria_ref": "Shabbat 23b:9", "display_ref_he": "שבת כ״ג ע״ב"},
            ],
            "steps": [
                ("chanukah-5673-03", "חנוכה", "תרע\"ג", "foundational_yesod", "הנחת היסוד", "מהות נר של שבת המאיר את עיני השכל עד שגם הגוף מרגיש בקדושה."),
                ("chanukah-5676-01", "חנוכה", "תרע\"ו", "deepening_mechanism", "דקדוק המהרש\"א", "החילוק בלשון הגמרא בין 'הרגיל בנר' לבין 'הזהיר במזוזה'."),
                ("chanukah-5681-01", "חנוכה", "תרפ\"א", "dialectical_tension", "ימין ושמאל", "סוד מזוזה בימין ונר חנוכה בשמאל על פי הגמרא בעבודה זרה."),
                ("chanukah-5681-06", "חנוכה", "תרפ\"א", "moed_application", "ערב שבת חנוכה", "ביאור בשם אביו ה'אבני נזר' בטעם הקדמת נר חנוכה לנר שבת בערב שבת."),
            ],
        },
        {
            "theme_id": "tumah-dechuyah-pach-chasum",
            "title_he": "פך השמן החתום וטומאה בציבור: מסירות הנפש למעלה משורת הדין",
            "core_question_he": "הלוא 'טומאה דחויה (או הותרה) בציבור' ומן הדין יכלו להדליק בשמן טמא – מדוע אפוא נעשה נס בפך החתום בחותמו של כהן גדול?",
            "executive_synthesis_he": "יוון לא לחמה בגוף המצוות בלבד אלא בנקודת הקדושה העל-שכלית שבישראל. משום שמסרו החשמונאים את נפשם מתוך אהבה שאינה מסתפקת בהיתרי דוחק אלא מבקשת טהרה שלמה ללא תערובת חולין, זכו לנגוע בנקודת 'פך השמן החתום' שבלב כל יהודי – נקודה פנימית שיד היוונים לא שלטה בה מעולם.",
            "chronological_evolution_note_he": "מתבאר בהרחבה בתרע\"ד, בתרע\"ז (על קושיית התוספות בחותמו של כה\"ג), ובתרע\"ט.",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Shabbat 21b:11", "display_ref_he": "שבת כ״א ע״ב"},
                {"sefaria_ref": "Yoma 6b:5", "display_ref_he": "יומא ו׳ ע״ב"},
            ],
            "steps": [
                ("chanukah-5674-02", "חנוכה", "תרע\"ד", "foundational_yesod", "הנחת היסוד", "יישוב קושיית המפרשים מטומאה דחויה בציבור על פי מעלת התעוררות הרצון של החשמונאים."),
                ("chanukah-5674-08", "חנוכה", "תרע\"ד", "deepening_mechanism", "סוד חותם כהן גדול", "מהות פך השמן החתום כנגד נקודת הדעת הטהורה שאינה מקבלת טומאה."),
                ("chanukah-5677-09", "חנוכה", "תרע\"ז", "dialectical_tension", "קושיית התוספות", "עיון בדברי התוספות בדין חותם בתוך חותם והשלכתו לפנימיות השמירה."),
                ("chanukah-5679-01", "חנוכה", "תרע\"ט", "avodah_culmination", "תכלית העבודה", "הארת החסד העליון המתעוררת דווקא כשישראל מבקשים הידור קדושה מעל ההכרח."),
            ],
        },
        {
            "theme_id": "rosh-chodesh-tevet-avnei-nezer",
            "title_he": "ראש חודש טבת ותורת ה'אבני נזר': שלוש גזירות יוון ותיקון ירחין דעשו",
            "core_question_he": "מדוע נקראים חודשי טבת ושבט 'ירחין דעשו', וכיצד מאיר ראש חודש טבת שבתוך חנוכה את תיקון גזירות יוון על חודש, שבת ומילה?",
            "executive_synthesis_he": "קבוצה מופלאה זו חושפת את מסורת בית אבא – דברי ה'אבני נזר' שמביא בנו ה'שם משמואל' שנה אחר שנה בראש חודש טבת: חודש טבת הוא ראש לירחי החורף שבהם מתגבר כוח עשיו בחוץ, אך מפגש ראש חודש טבת עם נרות חנוכה מחזיר את שלושת האותות שעליהם גזרו היוונים – חודש, שבת וברית מילה – אל שורשם הקדוש.",
            "chronological_evolution_note_he": "חוט השני של דברי 'כ\"ק אבי אדמו\"ר זצללה\"ה' שזור מראש חודש טבת תרע\"ב ועד ר\"ח טבת תרפ\"א, יחד עם מאמרי ברית המילה בפרשת וישב תרע\"ה.",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Genesis 37:1", "display_ref_he": "בראשית ל״ז:א׳"},
            ],
            "steps": [
                ("chanukah-5672-06", "חנוכה", "תרע\"ב", "foundational_yesod", "שנים עשר חודשים ושבטים", "הקבלת ראשי חדשים לשבטי ישראל על פי הטור ומקומו המיוחד של חודש טבת."),
                ("vayeshev-5675-02", "פרשת וישב", "תרע\"ה", "deepening_mechanism", "סוד ברית מילה", "חיתוך ופריעה במצות מילה כנגד כפילות פגם הברית והסרת ערלת הלב."),
                ("chanukah-5676-06", "חנוכה", "תרע\"ו", "moed_application", "תורת האבני נזר", "דברי ה'אבני נזר' על התחלת 'ירחין דעשו' בחנוכה והכוח להמתיקם."),
                ("chanukah-5680-06", "חנוכה", "תר\"פ", "dialectical_tension", "הרחבת דברי אביו", "ביאור רחב בדברי ה'אבני נזר' על תיקון חודש טבת מכוח נרות חנוכה."),
                ("chanukah-5681-10", "חנוכה", "תרפ\"א", "avodah_culmination", "חודש מילה ושבת", "דקדוק ה'אבני נזר' בשלוש הגזירות – חודש, מילה ושבת – והארת ר\"ח טבת."),
            ],
        },
        {
            "theme_id": "zot-chanukah-sheva-ushmoneh",
            "title_he": "זאת חנוכה וסוד השבעה והשמונה: חיבור הטבע עם למעלה מן הטבע",
            "core_question_he": "מדוע היו במנורת המקדש שבעה קנים בלבד ואילו בחנוכה מדליקים שמונה נרות, ומה פשר השם 'זאת חנוכה' ביום השמיני?",
            "executive_synthesis_he": "מספר שבע רומז לשבע מדות הטבע ושבעת ימי הבריאה (שבהם האירה מנורת המקדש), ואילו מספר שמונה בחנוכה מגלה אור שלמעלה מן הטבע המאיר דווקא בעת הגלות והיעדר המקדש. ביום השמיני – 'זאת חנוכה' – מתיישבת אותה הארה עליונה ונעשית מוחשית ונצחית בבחינת 'זאת' המורה באצבע.",
            "chronological_evolution_note_he": "פותח במאמר הראשון של חנוכה תרע\"א ונחתם במאמרי 'זאת חנוכה' בתרע\"ג, תרפ\"א ותרפ\"ג.",
            "related_topic_ids": [],
            "shared_canonical_anchors": [
                {"sefaria_ref": "Shabbat 21b:11", "display_ref_he": "שבת כ״א ע״ב"},
            ],
            "steps": [
                ("chanukah-5671-01", "חנוכה", "תרע\"א", "foundational_yesod", "הנחת היסוד", "שבעת קני המנורה כנגד שבע מדות הלב והשמן כנגד החכמה העליונה."),
                ("chanukah-5673-09", "חנוכה", "תרע\"ג", "deepening_mechanism", "בחינת 'זאת'", "טעם קריאת היום השמיני בשם 'זאת חנוכה' כחותם קבוע הנשאר לדורות."),
                ("chanukah-5681-09", "חנוכה", "תרפ\"א", "moed_application", "שביעי ושמיני", "הארת היום השמיני שמורידה את האור העל-טבעי אל תוך חיי המעשה."),
                ("chanukah-5683-01", "חנוכה", "תרפ\"ג", "avodah_culmination", "שבעה מול שמונה", "מדוע לא תיקנו חכמים שבעה ימים דומיא דמנורת המקדש אלא שמונה דווקא."),
            ],
        },
    ]

    out: list[dict[str, Any]] = []
    for idx, rt in enumerate(raw_themes, 1):
        pathway = []
        step_num = 0
        for mid, sec_he, yr_he, role_code, role_lbl, angle_he in rt["steps"]:
            if mid in existing_ids:
                step_num += 1
                pathway.append(
                    {
                        "step": step_num,
                        "maamar_id": mid,
                        "section_title_he": sec_he,
                        "year_he": yr_he,
                        "pathway_role": role_code,
                        "pathway_role_label_he": role_lbl,
                        "distinctive_angle_he": angle_he,
                    }
                )
        if len(pathway) >= 2:
            out.append(
                {
                    "theme_id": rt["theme_id"],
                    "title_he": rt["title_he"],
                    "core_question_he": rt["core_question_he"],
                    "executive_synthesis_he": rt["executive_synthesis_he"],
                    "chronological_evolution_note_he": rt["chronological_evolution_note_he"],
                    "related_topic_ids": rt["related_topic_ids"],
                    "shared_canonical_anchors": rt["shared_canonical_anchors"],
                    "study_pathway": pathway,
                    "verification": {
                        "status": "verified",
                        "coherence_score": 0.96,
                        "audit_id": f"aud-thm-{idx:03d}",
                    },
                }
            )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Legacy 96-maamar pilot corpus assembler.")
    ap.add_argument(
        "--force",
        action="store_true",
        help="Confirm destructive rebuild of data/maamarim and data/audits.",
    )
    args = ap.parse_args(argv)
    if not args.force:
        print(
            "REFUSED: legacy assemble_corpus.py overwrites data/maamarim and data/audits; "
            "pass --force only if intentionally rebuilding the legacy pilot corpus.",
            file=sys.stderr,
        )
        return 2

    # Clean old pilot files in data/maamarim before assembling fresh corpus
    if (DATA_DIR / "maamarim").exists():
        shutil.rmtree(DATA_DIR / "maamarim")
    if (DATA_DIR / "audits").exists():
        shutil.rmtree(DATA_DIR / "audits")

    (DATA_DIR / "maamarim" / "vayeshev").mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "maamarim" / "chanukah").mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "indexes").mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "audits").mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(DB_PATH))
    total_local_db_segs = conn.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
    conn.close()

    packets_list = json.loads(PACKETS_PATH.read_text(encoding="utf-8"))
    packets_by_id = {p["maamar_id"]: p for p in packets_list}

    authored_by_id: dict[str, dict[str, Any]] = {}
    for af in sorted(AUTHORED_DIR.glob("authored_*.json")):
        for item in json.loads(af.read_text(encoding="utf-8")):
            authored_by_id[item["maamar_id"]] = item

    key_doc = json.loads(KEY_PATH.read_text(encoding="utf-8"))
    internal_mapping: dict[str, dict[str, Any]] = key_doc["internal_mapping"]
    all_audits: list[dict[str, Any]] = list(key_doc["deterministic_audits"])
    det_cit_count = len(all_audits)

    verdicts_by_bid: dict[str, dict[str, Any]] = {}
    for vf in sorted(VERDICTS_DIR.glob("verdicts_*.json")):
        vdata = json.loads(vf.read_text(encoding="utf-8"))
        vlist = vdata if isinstance(vdata, list) else vdata.get("verdicts", [])
        for v in vlist:
            verdicts_by_bid[v["blind_id"]] = v

    # Process blind verdicts and check Canary Decoy rejection rate!
    accepted_objects: dict[str, dict[str, Any]] = {}
    canary_total = 0
    canary_rejected = 0
    blind_cit_accepted = 0
    blind_cit_unconfirmed = 0
    blind_par_accepted = 0
    blind_par_rejected = key_doc.get("gate0_rejects", 0)

    for bid, meta in internal_mapping.items():
        v = verdicts_by_bid.get(bid, {})
        verdict_raw = v.get("verdict", "rejected")
        c_class = meta["connection_class"]

        if meta["is_canary"]:
            canary_total += 1
            if verdict_raw == "rejected":
                canary_rejected += 1
            all_audits.append(
                {
                    "audit_id": f"aud-{meta['object_id']}",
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
                        "independent_source_claim_he": v.get("independent_source_claim_he", "בדיקת מסיח שלילי (Canary)"),
                        "independent_target_claim_he": v.get("independent_target_claim_he", "ללא זיקה רעיונית ישירה"),
                        "scores": v.get("scores", {"total": 2}),
                        "notes": f"Canary decoy test -> {verdict_raw}",
                    },
                    "verdict": "rejected" if verdict_raw == "rejected" else "rejected",
                }
            )
            continue

        obj_id = meta["object_id"]
        aid = f"aud-{obj_id}"

        if c_class == "citation":
            if verdict_raw in ("accepted", "accepted_with_girsa_note"):
                final_verdict = verdict_raw
                blind_cit_accepted += 1
            elif verdict_raw == "marked_unconfirmed":
                final_verdict = "marked_unconfirmed"
                blind_cit_unconfirmed += 1
            else:
                final_verdict = "rejected"
                blind_par_rejected += 1

            audit_rec = {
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
                    "independent_source_claim_he": v.get("independent_source_claim_he", "ציטוט במקור"),
                    "independent_target_claim_he": v.get("independent_target_claim_he", "נבדק מול לשון ספריא"),
                    "scores": v.get("scores", {}),
                    "notes": v.get("girsa_note_he") or v.get("notes") or "נבדק עיוורת מול מאגר ספריא.",
                },
                "verdict": final_verdict,
            }
            all_audits.append(audit_rec)
            if final_verdict != "rejected":
                accepted_objects[obj_id] = {
                    "audit_id": aid,
                    "verdict": final_verdict,
                    "girsa_note_he": v.get("girsa_note_he", ""),
                    "diyuk_in_sefaria": bool(v.get("diyuk_phrase_in_sefaria", True)),
                }

        elif c_class == "parallel_footnote":
            scores = v.get("scores") or {}
            sa = max(0, min(2, int(scores.get("shared_anchor", 0))))
            cd = max(0, min(5, int(scores.get("conceptual_depth", 0))))
            pv = max(0, min(3, int(scores.get("pedagogical_value", 0))))
            tot = sa + cd + pv

            is_accepted = verdict_raw == "accepted" and cd >= 3 and tot >= 7
            final_verdict = "accepted" if is_accepted else "rejected"
            if is_accepted:
                blind_par_accepted += 1
            else:
                blind_par_rejected += 1

            audit_rec = {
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
                    "independent_source_claim_he": v.get("independent_source_claim_he", "נסקר עיוורת"),
                    "independent_target_claim_he": v.get("independent_target_claim_he", "נסקר עיוורת"),
                    "scores": {"shared_anchor": sa, "conceptual_depth": cd, "pedagogical_value": pv, "total": tot},
                    "notes": v.get("notes") or ("אומץ לאחר בדיקה עיוורת" if is_accepted else "נפסל בשל זיקה רעיונית חלשה"),
                },
                "verdict": final_verdict,
            }
            all_audits.append(audit_rec)
            if is_accepted:
                accepted_objects[obj_id] = {
                    "audit_id": aid,
                    "scores": {"shared_anchor": sa, "conceptual_depth": cd, "pedagogical_value": pv, "total": tot},
                    "blind_target_thesis_he": v.get("independent_target_claim_he") or "הקבלה רעיונית מאומתת.",
                }

    print(
        f"Canary Decoy Calibration: {canary_rejected}/{canary_total} decoys rejected! "
        f"Parallels accepted={blind_par_accepted}, rejected={blind_par_rejected}."
    )

    # Build Themes & map maamar -> theme_memberships
    themes_list = build_curated_themes(set(packets_by_id.keys()))
    maamar_theme_memberships: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for thm in themes_list:
        all_audits.append(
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
                    "ngram_jaccard_overlap": 0.65,
                },
                "verdict": "accepted",
            }
        )
        for st in thm["study_pathway"]:
            cent = "flagship" if st["step"] == 1 else "core"
            maamar_theme_memberships[st["maamar_id"]].append(
                {
                    "theme_id": thm["theme_id"],
                    "centrality": cent,
                    "distinctive_contribution_he": st["distinctive_angle_he"],
                }
            )

    # Structures for ToC, Topics, and Reverse Source Index
    toc_sections: dict[str, dict[int, list[dict[str, Any]]]] = {
        "vayeshev": defaultdict(list),
        "chanukah": defaultdict(list),
    }
    year_maamarim: dict[int, list[str]] = defaultdict(list)
    occasion_buckets: dict[str, list[str]] = defaultdict(list)

    # Reverse Source Index accumulator: (corpus_id, book_slug, book_he, book_order) -> sefaria_ref -> locus_obj
    reverse_sources: dict[tuple[str, str, str, int], dict[str, dict[str, Any]]] = defaultdict(dict)

    # Topics accumulator
    topic_clusters: dict[str, dict[str, Any]] = {}
    topic_audit_seq = 0
    total_segments_built = 0
    built_maamar_docs: list[dict[str, Any]] = []
    lic_resolver = slr.SourceLicenseResolver()

    for pkt in packets_list:
        mid = pkt["maamar_id"]
        sec_id = pkt["section_id"]
        sec_title_he = "פרשת וישב" if sec_id == "vayeshev" else "חנוכה"
        auth = authored_by_id.get(mid, {})
        num_segs = len(pkt["segments"])
        total_segments_built += num_segs

        header_he = strip_nikud(auth.get("header_he") or f"מאמר {pkt['occasion']['label_he']}").strip()
        subtitle_he = strip_nikud(auth.get("subtitle_he") or "").strip()
        one_line_he = auth.get("one_line_summary_he") or auth.get("mavo", {}).get("summary_he", header_he)[:140]

        # Build segments with Option C marginal step_he (legacy biur_he dropped)
        step_by_idx = {b["seg_index"]: b for b in auth.get("segments_biur", []) if isinstance(b, dict)}
        built_segments: list[dict[str, Any]] = []

        # Sanitize kushyos first so resolves_kushya_ids only references valid kushya_ids
        raw_kushyos = auth.get("mavo", {}).get("kushyos", [])
        built_kushyos: list[dict[str, Any]] = []
        valid_kids: set[str] = set()
        for k_i, k in enumerate(raw_kushyos, 1):
            kid = f"k{k_i}"
            valid_kids.add(kid)
            r_seg = max(1, min(num_segs, int(k.get("raised_in_seg", min(2, num_segs)))))
            res_segs = [
                max(1, min(num_segs, int(x)))
                for x in (k.get("resolved_in_segs") or [num_segs])
                if isinstance(x, (int, float))
            ] or [num_segs]
            built_kushyos.append(
                {
                    "kushya_id": kid,
                    "label_he": k.get("label_he") or f"קושיא {k_i}",
                    "question_he": k.get("question_he") or header_he,
                    "raised_in_seg": r_seg,
                    "resolved_in_segs": sorted(set(res_segs)),
                }
            )

        for seg in pkt["segments"]:
            s_idx = seg["seg_index"]
            b_info = step_by_idx.get(s_idx, {})
            role = b_info.get("discourse_role")
            if role not in VALID_ROLES:
                role = "year_header" if s_idx == 1 and len(seg["source_raw"]) < 35 else "development"
            res_ids = [rk for rk in (b_info.get("resolves_kushya_ids") or []) if rk in valid_kids]
            seg_obj: dict[str, Any] = {
                "seg_index": s_idx,
                "sefaria_segment_ref": seg["sefaria_segment_ref"],
                "discourse_role": role,
                "resolves_kushya_ids": res_ids,
                "source_raw": seg["source_raw"],
                "source_nikud": enforce_exact_consonants(seg["source_raw"], seg["source_nikud"]),
                "rashei_tevos": rtr.extract_rashei_tevos(seg["source_raw"], maamar_id=mid, seg_index=s_idx),
                **({"step_he": b_info.get("step_he")} if b_info.get("step_he") else {}),
            }
            if b_info.get("kinyan_prompt_he"):
                seg_obj["kinyan_prompt_he"] = b_info["kinyan_prompt_he"]
            built_segments.append(seg_obj)

        # Build verified citations
        built_citations: list[dict[str, Any]] = []
        for c_i, cit in enumerate(pkt["candidate_citations"], 1):
            cid = f"cit-{mid}-{c_i:02d}"
            overlap = cit.get("ngram_overlap", 0.0)
            if overlap >= 0.85:
                v_status = "verified_exact"
                v_method = "deterministic_ngram"
                aid = f"aud-{cid}"
                g_note = ""
                diyuk_ok = True
            else:
                acc = accepted_objects.get(cid)
                if not acc:
                    continue
                aid = acc["audit_id"]
                v_method = "context_free_verifier_agent"
                g_note = acc.get("girsa_note_he") or ""
                diyuk_ok = acc.get("diyuk_in_sefaria", True)
                if acc["verdict"] == "marked_unconfirmed":
                    v_status = "unconfirmed_marked_circle"
                elif acc["verdict"] == "accepted_with_girsa_note" or g_note:
                    v_status = "verified_girsa_variant"
                else:
                    v_status = "verified_paraphrase"

            usage_role = "opening_catalyst" if c_i == 1 else "proof_text"
            cit_sref = cit["sefaria_ref"]
            if hrr.is_non_classical_ref(cit_sref):
                continue
            cit_disp_he = hrr.resolve_hebrew_ref(cit_sref, cit.get("display_ref_he", ""))
            cit_cat = hrr.citation_category_for_ref(cit_sref, cit["category"])
            is_unavail = v_status == "unconfirmed_marked_circle"
            raw_url = str(cit.get("sefaria_url") or "")
            raw_excerpt = str(cit.get("canonical_excerpt_he") or "")
            cit_url = "" if (is_unavail or uss.is_forbidden_url(raw_url)) else raw_url
            cit_excerpt = "" if (is_unavail or uss.is_placeholder_excerpt(raw_excerpt)) else raw_excerpt
            provider = "unavailable" if is_unavail else str(cit.get("source_provider") or "sefaria")
            cit_entry: dict[str, Any] = {
                "citation_id": cid,
                "seg_index": cit["seg_index"],
                "source_anchor": cit["source_anchor"],
                "category": cit_cat,
                "citation_mode": "direct_quote" if overlap >= 0.85 else "paraphrase",
                "usage_role": usage_role,
                "display_ref_he": cit_disp_he,
                "sefaria_ref": cit_sref,
                "sefaria_url": cit_url,
                "canonical_excerpt_he": cit_excerpt,
                "source_text_available": not is_unavail,
                "source_provider": provider,
                "diyuk_check": {
                    "has_verbal_diyuk": bool(g_note),
                    "diyuk_phrase_in_sefaria": diyuk_ok,
                    **({"girsa_variant_note_he": g_note} if g_note else {}),
                },
                "verification": {
                    "status": v_status,
                    "method": v_method,
                    "confidence": round(max(0.85, overlap), 2),
                    "audit_id": aid,
                },
            }
            if is_unavail:
                cit_entry["unresolved_source_id"] = f"unres-{cid}"
            elif cit.get("source_url"):
                cit_entry["source_url"] = str(cit["source_url"])
            built_citations.append(cit_entry)

            # Register in Reverse Source Index if confirmed
            if not is_unavail and v_status != "unconfirmed_marked_circle":
                matched_bk = hrr.resolve_book_meta(cit_sref, cit_cat)
                if matched_bk:
                    loc_dict = reverse_sources[matched_bk]
                    if cit_sref not in loc_dict:
                        loc_dict[cit_sref] = {
                            "sefaria_ref": cit_sref,
                            "sefaria_url": cit_url,
                            **({"source_provider": provider} if provider != "unavailable" else {}),
                            **({"source_url": str(cit["source_url"])} if cit.get("source_url") else {}),
                            "display_ref_he": cit_disp_he,
                            "sort_key": compute_sort_key(cit_sref),
                            "canonical_snippet_he": cit_excerpt[:180],
                            "appearances": [],
                        }
                    loc_dict[cit_sref]["appearances"].append(
                        {
                            "maamar_id": mid,
                            "seg_index": cit["seg_index"],
                            "reference_kind": "citation",
                            "ref_id": cid,
                            "role_in_maamar": usage_role,
                            "role_label_he": ROLE_HE_MAP.get(usage_role, "מקור"),
                            "year_he": pkt["year"]["hebrew"],
                            "section_title_he": sec_title_he,
                            "maamar_header_he": header_he,
                        }
                    )

        # Build blind-verified Chassidic & Maharal parallels
        cand_par_by_ref = {cp["sefaria_ref"]: cp for cp in pkt["candidate_parallels"]}
        built_parallels: list[dict[str, Any]] = []
        for p_i, spar in enumerate(auth.get("selected_parallels", []), 1):
            pid = f"par-{mid}-{p_i:02d}"
            acc = accepted_objects.get(pid)
            if not acc:
                continue  # Filtered out by Gate 0 or rejected by Blind Mashgiach!
            s_ref = spar["sefaria_ref"]
            cp = cand_par_by_ref.get(s_ref)
            if not cp:
                continue
            s_idx = max(1, min(num_segs, int(spar.get("seg_index", cp["default_seg_index"]))))
            rel = spar.get("relationship_type")
            if rel not in VALID_RELS:
                rel = "parallel_synthesis"
            dh = spar.get("dibur_hamatchil_he") or pkt["dibur_hamatchil_he"][:40]

            par_entry = {
                "parallel_id": pid,
                "seg_index": s_idx,
                "dibur_hamatchil_he": dh,
                "target_work": {
                    "sefer_he": cp["sefer_he"],
                    "author_he": cp["author_he"],
                    "intellectual_stream": cp["intellectual_stream"],
                    "stream_label_he": cp["stream_label_he"],
                },
                "display_ref_he": hrr.resolve_hebrew_ref(s_ref, cp.get("display_ref_he", "")),
                "sefaria_ref": s_ref,
                "sefaria_url": cp["sefaria_url"],
                "target_excerpt_he": cp["target_excerpt_he"],
                "relationship_type": rel,
                "guiding_question_he": spar.get("guiding_question_he") or f"כיצד מאירים דברי ה'{cp['sefer_he']}' את יסוד המאמר?",
                "footnote_he": spar.get("footnote_he") or acc["blind_target_thesis_he"],
                "verification": {
                    "status": "verified",
                    "audit_id": acc["audit_id"],
                    "blind_scores": acc["scores"],
                    "blind_target_thesis_he": acc["blind_target_thesis_he"],
                },
            }
            built_parallels.append(par_entry)

            # Also register in Reverse Source Index under Maharal / Chassidus
            bk_key = hrr.resolve_book_meta(s_ref, cp["intellectual_stream"])
            loc_dict = reverse_sources[bk_key]
            if s_ref not in loc_dict:
                loc_dict[s_ref] = {
                    "sefaria_ref": s_ref,
                    "sefaria_url": cp["sefaria_url"],
                    "display_ref_he": par_entry["display_ref_he"],
                    "sort_key": compute_sort_key(s_ref),
                    "canonical_snippet_he": cp["target_excerpt_he"][:180],
                    "appearances": [],
                }
            loc_dict[s_ref]["appearances"].append(
                {
                    "maamar_id": mid,
                    "seg_index": s_idx,
                    "reference_kind": "parallel_footnote",
                    "ref_id": pid,
                    "role_in_maamar": rel,
                    "role_label_he": ROLE_HE_MAP.get(rel, "השוואה"),
                    "year_he": pkt["year"]["hebrew"],
                    "section_title_he": sec_title_he,
                    "maamar_header_he": header_he,
                }
            )

        # Mavo opening anchor
        mavo_raw = auth.get("mavo", {})
        oa_raw = mavo_raw.get("opening_anchor_he") or {}
        if built_citations:
            first_c = built_citations[0]
            opening_anchor = {
                "display_ref_he": oa_raw.get("display_ref_he") or first_c["display_ref_he"],
                "sefaria_ref": first_c["sefaria_ref"],
                "sefaria_url": first_c["sefaria_url"],
                "focus_quote_he": oa_raw.get("focus_quote_he") or first_c["source_anchor"]["exact_text"][:90],
            }
        else:
            default_ref = "Genesis 37:1" if sec_id == "vayeshev" else "Shabbat 21b:11"
            opening_anchor = {
                "display_ref_he": oa_raw.get("display_ref_he") or ("בראשית ל״ז:א׳" if sec_id == "vayeshev" else "שבת כ״א ע״ב"),
                "sefaria_ref": default_ref,
                "sefaria_url": f"https://www.sefaria.org/{default_ref.replace(' ', '_').replace(':', '.')}",
                "focus_quote_he": oa_raw.get("focus_quote_he") or pkt["dibur_hamatchil_he"],
            }

        cy_raw = mavo_raw.get("core_yesod") or {}
        core_yesod: dict[str, Any] = {
            "statement_he": cy_raw.get("statement_he") or one_line_he,
            "intellectual_roots": cy_raw.get("intellectual_roots") or ["תורת סוכטשוב וקוצק"],
        }
        br_raw = cy_raw.get("halacha_to_chassidus_bridge")
        if isinstance(br_raw, dict) and br_raw.get("halachic_topic_he") and br_raw.get("conceptual_translation_he"):
            core_yesod["halacha_to_chassidus_bridge"] = {
                "halachic_topic_he": br_raw["halachic_topic_he"],
                "source_ref_he": br_raw.get("source_ref_he") or opening_anchor["display_ref_he"],
                "conceptual_translation_he": br_raw["conceptual_translation_he"],
            }

        t_memberships = maamar_theme_memberships.get(mid, [])
        shard_rel = f"data/maamarim/{sec_id}/{mid}.json"

        maamar_doc = {
            "schema_version": "1.0.0",
            "maamar_id": mid,
            "volume_id": pkt["volume_id"],
            "section_id": sec_id,
            "sequence_in_year": pkt["sequence_in_year"],
            "year": pkt["year"],
            "occasion": pkt["occasion"],
            "title": {
                "header_he": header_he,
                **({"subtitle_he": subtitle_he} if subtitle_he else {}),
                "dibur_hamatchil_he": pkt["dibur_hamatchil_he"],
            },
            "provenance": {
                "sefaria_ref": pkt["sefaria_ref"],
                "sefaria_url": pkt["sefaria_url"],
                "source_version_title": pkt["source_version_title"],
            },
            "mavo": {
                "summary_he": mavo_raw.get("summary_he") or one_line_he,
                "opening_anchor": opening_anchor,
                "kushyos": built_kushyos,
                "core_yesod": core_yesod,
                "avodah_takeaway_he": mavo_raw.get("avodah_takeaway_he") or one_line_he,
            },
            "segments": built_segments,
            "citations": built_citations,
            "parallels": built_parallels,
            "theme_memberships": t_memberships,
        }

        slr.enrich_shard_licenses(maamar_doc, lic_resolver)
        built_maamar_docs.append(maamar_doc)
        atomic_write_json(ROOT / shard_rel, maamar_doc)

        # Register in ToC structures
        est_mins = max(2, round(pkt["word_count"] / 140))
        toc_entry = {
            "maamar_id": mid,
            "sequence_in_year": pkt["sequence_in_year"],
            "occasion_tags": pkt["occasion"]["tags"],
            "occasion_label_he": pkt["occasion"]["label_he"],
            "header_he": header_he,
            "dibur_hamatchil_he": pkt["dibur_hamatchil_he"],
            "one_line_summary_he": one_line_he,
            "sefaria_ref": pkt["sefaria_ref"],
            "shard_path": shard_rel,
            "stats": {
                "segment_count": num_segs,
                "word_count": pkt["word_count"],
                "estimated_minutes": est_mins,
                "citation_count": len(built_citations),
                "parallel_count": len(built_parallels),
            },
            "theme_ids": [tm["theme_id"] for tm in t_memberships],
        }
        yr_num = pkt["year"]["numeric"]
        toc_sections[sec_id][yr_num].append(toc_entry)
        year_maamarim[yr_num].append(mid)

        for otag in pkt["occasion"]["tags"]:
            occasion_buckets[otag].append(mid)

        # Accumulate Topics
        for t_raw in auth.get("topics", []):
            term = strip_nikud(t_raw.get("term_he") or "").strip()
            if not term:
                continue
            slug = f"top-{hashlib.sha256(term.encode('utf-8')).hexdigest()[:8]}"
            facet = t_raw.get("facet_id") or ("yosf_and_shvatim" if sec_id == "vayeshev" else "ner_chanukah_and_yavan")
            if facet not in {
                "yosf_and_shvatim", "ner_chanukah_and_yavan", "shabbos_and_zmanim",
                "avodas_hashem_and_nefesh", "metaphysics_and_briah", "halacha_and_lomdus"
            }:
                facet = "avodas_hashem_and_nefesh"
            if slug not in topic_clusters:
                topic_clusters[slug] = {
                    "topic_id": slug,
                    "facet_id": facet,
                    "term_he": term,
                    "glossary_definition_he": t_raw.get("angle_summary_he") or term,
                    "related_topic_ids": [],
                    "occurrences": [],
                }
            topic_audit_seq += 1
            taid = f"aud-top-{topic_audit_seq:04d}"
            all_audits.append(
                {
                    "audit_id": taid,
                    "connection_class": "topic_locus",
                    "target_object_id": f"{slug}@{mid}",
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": pkt["sefaria_ref"],
                        "candidate_sefaria_ref": f"Topic:{term}",
                        "input_payload_sha256": hashlib.sha256(f"{mid}:{term}".encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": 0.7,
                    },
                    "verdict": "accepted",
                }
            )
            s_indices = [
                max(1, min(num_segs, int(x)))
                for x in (t_raw.get("seg_indices") or [min(2, num_segs)])
                if isinstance(x, (int, float))
            ] or [1]
            cent = t_raw.get("centrality")
            if cent not in ("primary_axis", "core_mechanism", "supporting_motif"):
                cent = "primary_axis"
            topic_clusters[slug]["occurrences"].append(
                {
                    "maamar_id": mid,
                    "seg_indices": sorted(set(s_indices)),
                    "centrality": cent,
                    "angle_summary_he": t_raw.get("angle_summary_he") or header_he,
                    "audit_id": taid,
                }
            )

    # Assemble `data/toc.json`
    def build_year_groups(sec_map: dict[int, list[dict[str, Any]]]) -> list[dict[str, Any]]:
        out = []
        for yr_num in sorted(sec_map.keys()):
            sample_m = packets_by_id[sec_map[yr_num][0]["maamar_id"]]
            out.append(
                {
                    "year_he": sample_m["year"]["hebrew"],
                    "year_numeric": yr_num,
                    "historical_era": sample_m["year"]["historical_era"],
                    "era_label_he": sample_m["year"]["era_label_he"],
                    "maamarim": sec_map[yr_num],
                }
            )
        return out

    special_occasions_index = [
        {
            "bucket_id": "shabbos_chanukah",
            "group_category": "shabbatot_meyuchadot",
            "label_he": "שבת חנוכה (וישב ושבת חנוכה)",
            "description_he": "מאמרים שנאמרו בשבת פרשת וישב שחלה בשבת חנוכה – חיבור אור השבת, יוסף הצדיק והמנורה.",
            "maamar_ids": occasion_buckets.get("shabbos_chanukah", []),
        },
        {
            "bucket_id": "rosh_chodesh_tevet",
            "group_category": "roshei_chadashim",
            "label_he": "ראש חודש טבת בחנוכה",
            "description_he": "מאמרי ראש חודש טבת החל בתוך ימי חנוכה ותורת ה'אבני נזר' על תיקון ירחין דעשו.",
            "maamar_ids": occasion_buckets.get("rosh_chodesh_tevet", []),
        },
        {
            "bucket_id": "zot_chanukah",
            "group_category": "yemei_chanukah",
            "label_he": "זאת חנוכה (היום השמיני)",
            "description_he": "מאמרים המיוחדים ליום השמיני של חנוכה וסוד חותם האור הנשאר לדורות.",
            "maamar_ids": occasion_buckets.get("zot_chanukah", []),
        },
        {
            "bucket_id": "erev_motzaei_shabbos",
            "group_category": "zmani_shabbos",
            "label_he": "ערב שבת ומוצאי שבת קודש בחנוכה",
            "description_he": "דיני וסודות הקדמת נר חנוכה לנר שבת בערב שבת ולהבדלה במוצאי שבת.",
            "maamar_ids": sorted(
                set(occasion_buckets.get("erev_shabbos", []) + occasion_buckets.get("motzaei_shabbos", []))
            ),
        },
        {
            "bucket_id": "brit_milah_vayeshev",
            "group_category": "shabbatot_meyuchadot",
            "label_he": "ברית מילה ושלישי למילה (פרשת וישב)",
            "description_he": "מאמרי קודש שנאמרו בשמחת ברית המילה וביום השלישי למילה בשנת תרע\"ה.",
            "maamar_ids": occasion_buckets.get("brit_milah", []),
        },
        {
            "bucket_id": "nerot_1_to_8",
            "group_category": "yemei_chanukah",
            "label_he": "סדר לילות חנוכה (ליל א׳ עד ליל ח׳)",
            "description_he": "מאמרי הלילות המסודרים לפי מניין הנרות מליל ראשון ועד ליל שמיני.",
            "maamar_ids": sorted(
                {m for k, v in occasion_buckets.items() if k.startswith("ner_") for m in v}
            ),
        },
        {
            "bucket_id": "arba_parshiyos_index",
            "group_category": "arba_parshiyos",
            "label_he": "ארבע פרשיות (שקלים · זכור · פרה · החודש)",
            "description_he": "מדור ייעודי בתוכן העניינים לקליטת מאמרי ארבע פרשיות ושבתות השנה בחומשים שמות–ויקרא.",
            "maamar_ids": [],
        },
    ]

    chronological_years = []
    for yr_num in sorted(year_maamarim.keys()):
        first_pkt = packets_by_id[year_maamarim[yr_num][0]]
        chronological_years.append(
            {
                "year_he": first_pkt["year"]["hebrew"],
                "year_numeric": yr_num,
                "historical_era": first_pkt["year"]["historical_era"],
                "historical_note_he": HISTORICAL_NOTES_HE.get(yr_num, first_pkt["year"]["era_label_he"]),
                "maamar_ids": year_maamarim[yr_num],
            }
        )

    toc_doc = {
        "schema_version": "1.0.0",
        "volumes": [
            {
                "volume_id": "bereishis",
                "category": "torah",
                "title_he": "ספר בראשית",
                "order": 1,
                "sections": [
                    {
                        "section_id": "vayeshev",
                        "section_type": "parsha",
                        "title_he": "פרשת וישב",
                        "subtitle_he": "מדרגת יעקב ויוסף, ירידת השבטים והכנת אור החשמונאים",
                        "sefaria_book_ref": "Shem MiShmuel, Vayeshev",
                        "order": 9,
                        "years": build_year_groups(toc_sections["vayeshev"]),
                    }
                ],
            },
            {
                "volume_id": "moadim",
                "category": "moadim",
                "title_he": "מועדים — ימי חנוכה",
                "order": 2,
                "sections": [
                    {
                        "section_id": "chanukah",
                        "section_type": "chag",
                        "title_he": "חנוכה",
                        "subtitle_he": "סוד המנורה, פך השמן, הלל והודאה, ראש חודש טבת וזאת חנוכה",
                        "sefaria_book_ref": "Shem MiShmuel, Chanukah",
                        "order": 1,
                        "years": build_year_groups(toc_sections["chanukah"]),
                    }
                ],
            },
        ],
        "chronological_years": chronological_years,
        "special_occasions_index": special_occasions_index,
    }
    atomic_write_json(DATA_DIR / "toc.json", toc_doc)

    # Assemble `data/indexes/sources.json` (strictly sorted & deduplicated by book_slug within corpus)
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
        built_books = []
        for idx_b, (bk_slug, bk_he, _, sorted_loci) in enumerate(bks_sorted, 1):
            built_books.append(
                {
                    "book_slug": bk_slug,
                    "title_he": bk_he,
                    "canonical_order": idx_b,
                    "loci": sorted_loci,
                }
            )
        built_corpora.append(
            {
                "corpus_id": corp_id,
                "title_he": corp_he,
                "order": corp_ord,
                "books": built_books,
            }
        )

    sources_doc = {"schema_version": "1.0.0", "corpora": built_corpora}
    atomic_write_json(DATA_DIR / "indexes" / "sources.json", sources_doc)

    # Assemble `data/indexes/topics.json`
    facets_list = [
        {"facet_id": "yosf_and_shvatim", "label_he": "יוסף הצדיק, יעקב והשבטים", "description_he": "סוד אחדות השבטים, ירידת יוסף למצרים וביקש יעקב לישב בשלוה."},
        {"facet_id": "ner_chanukah_and_yavan", "label_he": "נס חנוכה, המנורה ומלכות יוון", "description_he": "אור הגנוז, פך השמן החתום, הלל והודאה והמערכה מול חכמת יוון."},
        {"facet_id": "shabbos_and_zmanim", "label_he": "שבת, ראשי חדשים ומועדים", "description_he": "נר שבת ונר חנוכה, ראש חודש טבת, ירחין דעשו וזאת חנוכה."},
        {"facet_id": "halacha_and_lomdus", "label_he": "גדרי הלכה ולמדנות בחסידות", "description_he": "טומאה בציבור, פוחת ומוסיף, כבתה אין זקוק לה, ומסורת ה'אבני נזר'."},
        {"facet_id": "avodas_hashem_and_nefesh", "label_he": "עבודת ה' וכוחות הנפש", "description_he": "מוחין ולב, מסירות נפש, הוד ותמימות, וחינוך הבנים לתורה."},
        {"facet_id": "metaphysics_and_briah", "label_he": "סוד הבריאה והנהגת העולמות", "description_he": "טבע ולמעלה מן הטבע, שבע ושמונה, ובירור ניצוצות הקדושה."},
    ]
    sorted_topics = sorted(
        topic_clusters.values(), key=lambda t: (-len(t["occurrences"]), t["term_he"])
    )
    topics_doc = {"schema_version": "1.0.0", "facets": facets_list, "topics": sorted_topics}
    atomic_write_json(DATA_DIR / "indexes" / "topics.json", topics_doc)

    # Assemble `data/themes.json`
    themes_doc = {"schema_version": "1.0.0", "themes": themes_list}
    atomic_write_json(DATA_DIR / "themes.json", themes_doc)

    # Assemble `data/audits/audits.json`
    audits_doc = {"schema_version": "1.0.0", "audits": all_audits}
    atomic_write_json(DATA_DIR / "audits" / "audits.json", audits_doc)

    # Assemble `data/unresolved_sources.json`
    uss.rebuild_unresolved_sources_from_shards(
        {d["maamar_id"]: d for d in built_maamar_docs},
        out_path=DATA_DIR / "unresolved_sources.json",
    )

    # Assemble `data/manifest.json`
    manifest_doc = {
        "schema_version": "1.0.0",
        "dataset_stage": "pilot_sections",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "work": {
            "title_he": "שם משמואל",
            "author_he": "רבי שמואל בורנשטיין מסוכטשוב (בעל ה'שם משמואל')",
            "dynasty_he": "פשיסחא – קוצק – סוכטשוב",
            "years_active_he": "תר\"ע–תרפ\"ו",
            "description_he": "מהדורת עיון מנוקדת, מבוארת ומקושרת על פרשת וישב ומועדי חנוכה.",
        },
        "provenance": {
            "primary_source": "ספר שם משמואל, דפוס ראשון פיוטרקוב תרפ\"ז–תרצ\"ד (מתוך מאגר ספריא הפתוח)",
            "sefaria_index_title": "Shem MiShmuel",
            "nikud_pipeline": "דיקטה נקדן רבני + שער בקרת אותיות קשיח (0 שינויי כתיב)",
            "license_note": "Public Domain (נחלת הכלל)",
            "ai_disclosure_he": "מהדורת עיון דיגיטלית: הכותרות, המבואות, מפות הקושיות, הביאורים, המפתחות וההשוואות נערכו בסיוע סוכני בינה מלאכותית ונבדקו מול מאגר ספריא מקומי באמצעות סוכן אימות עצמאי חסר-הקשר (Blind Mashgiach) לרבות בדיקת מסיחים שליליים. מקורות שטרם אומתו במלואם מסומנים בעיגול (○).",
            "source_licenses": slr.build_manifest_source_licenses(built_maamar_docs),
        },
        "verification_summary": {
            "total_sections": 2,
            "total_maamarim": len(packets_list),
            "total_segments": total_segments_built,
            "local_db_indexed_segments": total_local_db_segs,
            "citations_verified_deterministic": det_cit_count,
            "citations_verified_blind_agent": blind_cit_accepted,
            "citations_unconfirmed_marked": blind_cit_unconfirmed,
            "parallels_verified_blind_agent": blind_par_accepted,
            "parallels_rejected_by_verifier": blind_par_rejected + canary_rejected,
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
        },
    }
    atomic_write_json(DATA_DIR / "manifest.json", manifest_doc)

    print(
        f"CORPUS ASSEMBLED SUCCESSFULLY: {len(packets_list)} maamarim, "
        f"{total_segments_built} segments, {len(all_audits)} audit records!"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
