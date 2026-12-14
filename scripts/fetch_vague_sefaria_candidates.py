#!/usr/bin/env python3
"""
Harvest & rank candidate Sefaria primary sources for all 88 vague-reference items
in `local_db/vague_refs_inventory.json`.

Steps:
  1. Inspect Sefaria index schemas (/api/v2/raw/index/<book>) for Kabbalah, Kitvei HaArizal,
     Halacha/Poskim, Rishonim/Commentaries, and Chassidic works to get exact leaf refs.
  2. Query Sefaria /api/search-wrapper with targeted 3-6 word Hebrew motif queries.
  3. Fetch & cache /api/texts/<ref>?context=0&pad=0 (with full `heRef` / `heSectionRef`)
     into `local_db/sefaria_raw/vague_sources/` and ingest into `local_db/sefaria.sqlite`.
  4. Rank top 1-3 Sefaria candidates per vague-reference item using plene/acronym-normalized
     overlap + search boost, centering a 320-char excerpt around the matching clause,
     and write `local_db/vague_candidates_shortlist.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import urllib.parse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import functools
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
from smlib import net as smnet  # noqa: E402
from smlib.collective_motifs import (  # noqa: E402
    canonicalize_source_url,
    classify_cue_multiplicity,
    deduplicate_and_fold_candidates,
    detect_lineage_hints,
    extract_provider_from_ref,
    is_interrogative_cue,
    motif_content_stems,
    question_window_boost,
    target_candidate_count,
)
from smlib.hebrew_text import (  # noqa: E402
    DIACRITICS_RE,
    HTML_TAG_RE,
    clean_he as _sm_clean_he,
    norm_search_consonants,
    strip_diacritics,
)
from smlib.io import atomic_write_json, bump_sqlite_corpus_epoch, open_sqlite, sql_prefix_range  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402
from smlib.watchdog import ProgressWatchdog  # noqa: E402

log = get_logger("fetch_vague_sefaria_candidates")

INVENTORY_PATH = ROOT / "local_db" / "vague_refs_inventory.json"
VAGUE_RAW_DIR = ROOT / "local_db" / "sefaria_raw" / "vague_sources"
IDX_DIR = VAGUE_RAW_DIR / "indexes"
TXT_DIR = VAGUE_RAW_DIR / "texts"
SRCH_DIR = VAGUE_RAW_DIR / "searches"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
SHORTLIST_PATH = ROOT / "local_db" / "vague_candidates_shortlist.json"
DATA_DIR = ROOT / "data" / "maamarim"

HEADERS = {
    "User-Agent": "ShemMiShmuelStudyApp/1.0 (Local Torah Study; Zero-Commercial)",
    "Accept": "application/json",
}
RATE_LIMITER = smnet.HostRateLimiter(rate_per_sec=5.0, burst=10)

NIKUD_RE = DIACRITICS_RE
HTML_RE = HTML_TAG_RE
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

BOOKS_TO_INDEX: list[tuple[str, list[str]]] = [
    # (Sefaria index title, leaf ref keywords to auto-fetch)
    (
        "Sha'ar HaPesukim",
        [
            "ecclesiastes",
            "bereishit",
            "bereshit",
            "vayeshev",
            "miketz",
            "vayetzei",
            "toldot",
            "lech lecha",
            "chayei sarah",
            "vaera",
            "va'era",
            "shemot",
            "yitro",
            "kedoshim",
            "vayechi",
            "balak",
            "judges",
            "kings i",
            "psalms",
        ],
    ),
    (
        "Sefer HaLikkutim",
        [
            "bereishit",
            "bereshit",
            "vayeshev",
            "miketz",
            "shemot",
            "vaera",
            "vayikra",
            "chukat",
            "chukat",
            "kohelet",
            "ecclesiastes",
            "shoftim",
            "judges",
            "tehillim",
            "psalms",
        ],
    ),
    (
        "Pri Etz Chaim",
        [
            "chanukah",
            "hanukkah",
            "shabbat",
            "sabbath",
            "teffilin",
            "tefillin",
            "rosh chodesh",
            "new month",
            "shema",
            "kiddush",
            "moed",
            "moadim",
            "prayer",
            "afternoon",
        ],
    ),
    (
        "Sha'ar HaKavanot",
        [
            "chanukah",
            "hanukkah",
            "shabbat",
            "sabbath",
            "tefillin",
            "shema",
            "pesach",
            "passover",
            "evening prayers",
            "afternoon prayers",
        ],
    ),
    ("Sha'ar HaGilgulim", ["introduction", "1", "2", "11", "22", "29", "32", "36", "37", "38"]),
    ("Etz Chaim", ["gate 39", "gate 40", "gate 42", "gate 47", "gate 48", "gate 49", "gate 50", "שער"]),
    ("Sefer Yetzirah", ["5"]),
    ("Tikkunei Zohar", ["introduction", "tikkun", "13", "21"]),
    ("Zohar Chadash", ["midrash haneelam", "bereshit", "vayeshev"]),
    (
        "Zohar",
        [
            "bereshit",
            "lech lecha",
            "chayei sarah",
            "vayetzei",
            "vayeshev",
            "miketz",
            "vayechi",
            "beshalach",
            "terumah",
            "vayakhel",
            "pekudei",
            "kedoshim",
            "emor",
            "pinchas",
        ],
    ),
    ("Pardes Rimmonim", ["8", "23"]),
    ("Beit Yosef", ["orachchaim", "orach chaim", "670", "673", "695", "38", "262"]),
    ("Tur", ["orach chaim", "670", "695"]),
    ("Turei Zahav on Shulchan Arukh, Orach Chayim", ["670", "673", "695"]),
    ("Magen Avraham", ["38", "262", "555", "670", "672", "673", "695"]),
    ("Levush Malkhut", ["670", "695"]),
    ("Kli Yakar", ["exodus 3", "genesis 21", "genesis 37", "genesis 38"]),
    ("Or HaChaim", ["exodus 3", "genesis 21", "genesis 37", "genesis 38", "genesis 26"]),
    (
        "Rabbeinu Bahya",
        ["bereshit 2", "bereshit 21", "bereshit 37", "shemot 3", "genesis 2", "genesis 21", "genesis 37", "exodus 3"],
    ),
    ("Chizkuni", ["genesis 37", "exodus 3"]),
    ("Sforno", ["genesis 37", "exodus 3"]),
    ("Ba'al HaTurim", ["genesis 21", "genesis 37", "exodus 3"]),
    ("Daat Zekenim", ["genesis 21", "genesis 37"]),
    ("Tanya", ["iggeret hakodesh", "likkutei amarim"]),
    ("Torah Or", ["vayeshev", "miketz", "chanukah", "hanukkah"]),
    ("Likkutei Torah", ["bereshit", "vayikra", "bamidbar", "devarim"]),
    ("Shenei Luchot HaBrit", ["vayeshev", "chanukah", "torah shebikhtav", "masechet"]),
    ("Chovot HaLevavot", ["introduction", "gate", "treatise"]),
    ("Sefer HaIkkarim", ["maamar 4", "book 4"]),
    ("Chiddushei Agadot", ["shabbat", "yoma", "bava batra"]),
    ("Maharsha on Shabbat", ["21b"]),
    ("Maharsha on Yoma", ["22b"]),
    ("Maharsha on Bava Batra", ["12a"]),
    ("Ran on Shabbat", ["21b"]),
    ("Beit HaLevi on the Torah", ["vayeshev", "lech lecha", "miketz"]),
    ("Ramban on Genesis", ["genesis"]),
    ("Ramban on Exodus", ["exodus"]),
    ("Ramban on Leviticus", ["leviticus"]),
    ("Ramban on Numbers", ["numbers"]),
    ("Ramban on Deuteronomy", ["deuteronomy"]),
    ("Meshech Chokhmah", ["bereshit", "shemot", "vayikra", "bamidbar", "devarim"]),
    ("Haamek Davar on Genesis", ["genesis"]),
    ("Haamek Davar on Exodus", ["exodus"]),
    ("Haamek Davar on Leviticus", ["leviticus"]),
    ("Haamek Davar on Numbers", ["numbers"]),
    ("Haamek Davar on Deuteronomy", ["devarim", "deuteronomy"]),
    ("Panim Yafot", ["bereshit", "shemot", "vayikra", "bamidbar", "devarim"]),
    ("Kuzari", ["1", "2", "3", "4", "5"]),
    ("Derashot HaRan", ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"]),
    ("Mesillat Yesharim", ["1", "11", "13", "19", "26"]),
    ("Derekh Hashem", ["part", "1", "2", "3", "4"]),
    ("Da'at Tevunot", ["1", "18", "34", "126"]),
    ("Nefesh HaChayim", ["gate 1", "gate 2", "gate 3", "gate 4", "1", "2", "3", "4"]),
    ("Tomer Devorah", ["1", "2", "3"]),
    ("Derekh Chayim", ["1", "2", "3", "4", "5", "6"]),
    ("Tiferet Yisrael", ["1", "2", "15", "25", "40"]),
    ("Netivot Olam", ["torah", "avodah", "emuna", "ahavat", "anava"]),
    ("Sefer HaChinukh", ["1", "16", "21", "419"]),
    (
        "Sefat Emet",
        [
            "bereshit",
            "shemot",
            "vayikra",
            "bamidbar",
            "devarim",
            "chanuka",
            "purim",
            "pesach",
            "shavuot",
            "sukkot",
            "rosh hashanah",
        ],
    ),
    ("Mei HaShiloach", ["bereshit", "shemot", "vayikra", "bamidbar", "devarim", "chanukah", "purim", "pesach"]),
    (
        "Pri Tzadik",
        ["bereshit", "shemot", "vayikra", "bamidbar", "devarim", "chanukah", "purim", "pesach", "shavuot", "sukkot"],
    ),
    ("Kedushat Levi", ["bereshit", "shemot", "vayikra", "bamidbar", "devarim", "chanukah", "purim", "pesach"]),
    ("Bnei Yissaschar", ["shabbat", "rosh chodesh", "kislev", "adar", "nisan", "sivan", "tishrei"]),
    ("Tiferet Shlomo", ["bereshit", "shemot", "vayikra", "bamidbar", "devarim", "moadim"]),
]

EXPLICIT_TEXT_REFS: list[str] = [
    "Sha'ar HaPesukim, Book of Ecclesiastes 8",
    "Sha'ar HaPesukim, Book of Ecclesiastes 9",
    "Sha'ar HaPesukim, Parashat Lech Lecha",
    "Sha'ar HaPesukim, Parashat Chayei Sarah",
    "Sha'ar HaPesukim, Parashat Vayechi",
    "Sha'ar HaPesukim, Parashat Balak",
    "Sha'ar HaPesukim, Book of Judges",
    "Sha'ar HaPesukim, Book of Kings I",
    "Sha'ar HaPesukim, Book of Psalms",
    "Sha'ar HaKavanot, Sermons on the Festival of Hanukkah",
    "Sha'ar HaKavanot, Sermons on the Order of the Sabbath",
    "Sha'ar HaKavanot, Sermons on Receiving the Sabbath",
    "Hasagot HaRa'avad on Mishneh Torah, Repentance 3:7",
    "Mishneh Torah, Repentance 3:7",
    "Mishneh Torah, Kings and Wars 12:4",
    "Mishneh Torah, Scroll of Esther and Hanukkah 3",
    "Mishneh Torah, Scroll of Esther and Hanukkah 4",
    "Shulchan Arukh, Orach Chayim 670",
    "Shulchan Arukh, Orach Chayim 672",
    "Shulchan Arukh, Orach Chayim 673",
    "Shulchan Arukh, Orach Chayim 695",
    "Shulchan Arukh, Orach Chayim 38",
    "Shulchan Arukh, Orach Chayim 262",
    "Shulchan Arukh, Orach Chayim 263",
    "Beit Yosef, Orach Chaim 670",
    "Beit Yosef, Orach Chaim 671",
    "Beit Yosef, Orach Chaim 672",
    "Beit Yosef, Orach Chaim 673",
    "Beit Yosef, Orach Chaim 695",
    "Beit Yosef, Orach Chaim 38",
    "Tur, Orach Chaim 670",
    "Tur, Orach Chaim 673",
    "Tur, Orach Chaim 695",
    "Magen Avraham 670",
    "Magen Avraham 672",
    "Magen Avraham 673",
    "Magen Avraham 695",
    "Magen Avraham 38",
    "Magen Avraham 262",
    "Magen Avraham 555",
    "Tosafot on Shabbat 21b",
    "Tosafot on Yoma 22b",
    "Tosafot on Yoma 28b",
    "Tosafot on Bava Batra 12a",
    "Rashi on Genesis 18:2",
    "Rashi on Genesis 21:8",
    "Rashi on Genesis 37:2",
    "Rashi on Exodus 3:3",
    "Rashi on Shabbat 12b",
    "Rashi on Shabbat 130a",
    "Rashi on Yoma 28b",
    "Rashi on Zechariah 9:13",
    "Rashbam on Pesachim 116b",
    "Radak on Zechariah 9:13",
    "Metzudat David on Zechariah 9:13",
    "Ramban on Genesis 26:5",
    "Ramban on Genesis 37",
    "Ramban on Leviticus 18:25",
    "Ramban on Numbers 8:2",
    "Ramban on Deuteronomy 4:15",
    "Torat HaAdam, Sha'ar HaGemul",
    "Akeidat Yitzchak 30:1",
    "Or HaChaim on Genesis 21",
    "Or HaChaim on Genesis 37",
    "Or HaChaim on Exodus 3",
    "Kli Yakar on Genesis 21",
    "Kli Yakar on Genesis 37",
    "Kli Yakar on Exodus 3",
    "Sforno on Genesis 37",
    "Sforno on Exodus 3",
    "Rabbeinu Bahya, Bereshit 2",
    "Rabbeinu Bahya, Bereshit 21",
    "Rabbeinu Bahya, Bereshit 37",
    "Rabbeinu Bahya, Shemot 3",
    "Ba'al HaTurim on Genesis 21",
    "Ba'al HaTurim on Genesis 37",
    "Ba'al HaTurim on Exodus 3",
    "Daat Zekenim on Genesis 21",
    "Daat Zekenim on Genesis 37",
    "Yalkut Shimoni on Torah 95",
    "Zohar, Bereshit",
    "Zohar, Lech Lecha",
    "Zohar, Chayei Sarah",
    "Zohar, Vayetzei",
    "Zohar, Vayeshev",
    "Zohar, Miketz",
    "Zohar, Vayechi",
    "Zohar, Beshalach",
    "Zohar, Terumah",
    "Zohar, Vayakhel",
    "Zohar, Pekudei",
    "Zohar, Kedoshim",
    "Zohar, Emor",
    "Zohar, Pinchas",
    "Pardes Rimmonim 8",
    "Pardes Rimmonim 23",
    "Gevurot Hashem 51",
    "Gevurot Hashem 52",
    "Gevurot Hashem 61",
    "Gevurot Hashem 62",
    "Chiddushei Agadot on Shabbat 21b",
    "Chiddushei Agadot on Yoma 22b",
    "Chiddushei Agadot on Bava Batra 12a",
    "Tanya, Part I; Likkutei Amarim 2",
    "Tanya, Part I; Likkutei Amarim 18",
    "Tanya, Part I; Likkutei Amarim 19",
    "Tanya, Part IV; Iggeret HaKodesh 27",
    "Tanya, Part IV; Iggeret HaKodesh 28",
    "Torah Or, Vayeshev",
    "Torah Or, Miketz",
    "Sefer Yetzirah 5",
    "Sefer Yetzirah 5:2",
    "Bereishit Rabbah 48",
    "Bereishit Rabbah 48:9",
    "Bereshit Rabbah 48:9",
    "Matnot Kehunah on Bereishit Rabbah 48:9",
    "Yoma 22b",
    "Bava Batra 12a",
    "Bava Kamma 17b",
    "Eruvin 40b",
    "Avot 5:20",
    "Zechariah 9:13",
    "Exodus 3:3",
    "Psalms 34:20",
    "Psalms 18:12",
    "Isaiah 57:15",
    "Yerushalmi Yoma 1:5",
    "Siddur Sefard, Kabbalat Shabbat, Azamer BiShvachin",
    "Siddur Ashkenaz, Weekday, Shacharit, Pesukei Dezimra",
]

# Targeted search queries for distinct motifs across the 88 vague items
MOTIF_SEARCHES: list[tuple[str, str]] = [
    ("shalt_adam", "שלט האדם באדם לרע לו מוציא חלקי הטוב"),
    ("yavan_philosophers", "לא העמידו היוונים פילוסופים"),
    ("shmanim_neshamot_chanukah", "פתילות ושמנים שאין מדליקין בהן בשבת מדליקין בחנוכה נשמות"),
    ("ner_chanukah_achizat_chitzonim", "נר חנוכה אסור להשתמש לאורה אחיזה לחיצונים"),
    ("asurah_na_merachok", "אסורה נא ואראה מרחוק"),
    ("shana_acheret_kushya", "למה המתינו עד לשנה אחרת קבעום חנוכה"),
    ("mishloach_manot_beracha", "אין מברכין על משלוח מנות"),
    ("kaved_utechol_esav_yishmael", "כבד וטחול עשו וישמעאל"),
    ("veorarti_banayich_tzion", "ועוררתי בניך ציון על בניך יון"),
    ("teshuvah_erev_shabbat", "תענית בערב שבת תשובה"),
    ("shabbat_kavta_ein_zakuk", "נר שבת כבתה אין זקוק לה"),
    ("chanukah_behod", "חנוכה בהוד"),
    ("matzah_lamaror_cherut", "הקדים מצה למרור אחר החירות"),
    ("yavan_azut_kanamer", "יוונים מדת העזות כנמר"),
    ("sam_el_yosachat", "שתי אותיות ראשונות ושתי אותיות אחרונות קדושה עשו"),
    ("tevet_shevat_einayim", "טבת ושבט עינים עין ימין"),
    ("tumah_dechuyah_nes_shmanim", "טומאה דחויה בציבור למה הוצרך לנס"),
    ("yavan_shefichut_damim", "יון שפיכות דמים טומאה"),
    ("mitah_kochot_hatumah_mistaleket", "ענין מיתה כחות הטומאה והנשמה אינה יכולה לסבול ומסתלקת"),
    ("gilgul_esav", "גלגול עשו"),
    ("kelev_ugedi_kayin_hevel", "הכלב והגדי שקפצו מראש הגג קין והבל"),
    ("shloshah_yichudim_ner", "שלשה יחודים נר"),
    ("arba_devarim_machshava_dibur", "יש באדם ארבעה דברים מחשבה ומהרהר להוציא משפתים"),
    ("chanu_chaf_hei", "חנו בכף הא חנוכה"),
    ("shacharit_arvit_katnut_mochin", "שחרית מוחין גדלות ערבית קטנות המוחין"),
    ("rabot_raot_tzadik", "רבות רעות צדיק"),
    ("yud_gimel_middot_notzer_chesed_chanukah", "יג מדות נוצר חסד חנוכה שמיני"),
    ("olam_haba_guf_venefesh", "עולם הבא בגוף ונפש"),
    ("lulev_sukkah_par_echad", "לא סוכה ולא לולב אלא פר אחד איל אחד"),
    ("milah_yosef_yesod", "מילה יוסף צדיק יסוד עולם"),
    ("yochanan_kohen_gadol_tzedoki", "יוחנן כהן גדול שמונים שנה נעשה צדוקי אכילת קדשים בלי כוונה"),
    ("mitzrayim_klipat_shichechah", "מצרים קליפת שכחה"),
    ("beer_sheva_vaavraham", "ויקראו אותה שבעה באר שבע"),
    ("chochmah_koach_mah", "חכמה כח מה ביטול"),
    ("lehodot_lecha_esek_hatorah", "להודות לך עסק התורה ברכת קריאת שמע"),
    ("avraham_shleimut_atzmo", "צדיקים שקדמוהו הסתפקו בשלימות עצמם"),
    ("yahrzeit_olah_bemadregah", "עולה בכל שנה ממדרגה למדרגה היארצייט"),
    ("tzadikim_gerim_baolam_hazeh", "הצדיקים הם גרים בעולם הזה"),
    ("danuhu_mechuyav_misha_shvatim", "מכירת יוסף דנוהו שהוא מחויב"),
    ("ever_min_hachai_kodem_sheteitzei", "אבר מן החי קודם שתצא נפשה"),
    ("kuf_lamed_shana_dor_hamabul", 'דור המבול ק"ל שנה אדם הראשון מכירת יוסף'),
    ("shloshah_sarim_kaneh_veshet", "שר המשקים שר האופים שר הטבחים קנה ושט וורידין"),
    ("yosef_tzadik_lehashiram", "צדיק יסוד עולם להיישירם יוסף"),
    ("krias_yam_suf_mechirat_yosef", "קריעת ים סוף בזכות מכירת יוסף"),
    ("avraham_lo_mal_mitzvat_milah", "אברהם קיים כל התורה ולמה לא מל"),
    ("etimos_mukan", "נצב איטימום"),
    ("higgamel_gematria_8", "ביום הגמל ה ג שמונה"),
    ("shaul_beachat_david_beshtayim", "שאול באחת ועלתה לו דוד בשתים מלוכה"),
    ("chacham_roeh_et_hanolad", "חכם עדיף מנביא רואה את הנולד"),
    ("etz_hachaim_natuah_bemakom_chaim", "עץ החיים נטוע במקום חיים"),
    ("yitzchak_nismat_ketz_chai", "נשמת יצחק נתעבר ביוסף קץ חי"),
    ("arba_bigdei_lavan_shabbat", 'ארבעה בגדי לבן שבת האר"י'),
    ("yosef_pagam_bayesod_baal_asherah", "בעל ואשירה זכר ונקבה דקליפה"),
    ("tiferet_pnimiyut_haketer", "תפארת פנימיות הכתר"),
    ("yemina_usmala_uveinayhu_kalah", "ימינא ושמאלא ובינייהו כלה"),
    ("raavad_min_gan_eden", "ולמה קרא לזה מין גדולים וטובים ממנו"),
    ("avel_tefillin_drabeinu_tam", "אבל תפילין דרבינו תם מוחין דאבא"),
    ("yosef_vav_zeira", "יוסף ואו זעירא"),
    ("asarah_harugei_malchut_mechirat_yosef", "עשרה הרוגי מלכות מכירת יוסף לא חטאו"),
]


def safe_name(s: str) -> str:
    h = hashlib.md5(s.encode("utf-8")).hexdigest()[:8]
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("_")[:80]
    return f"{slug}_{h}"


http_get_json = functools.partial(
    smnet.http_get_json_data,
    headers=HEADERS,
    rate_limiter=RATE_LIMITER,
)
http_post_json = functools.partial(
    smnet.http_post_json_data,
    headers=HEADERS,
    retries=1,
    rate_limiter=RATE_LIMITER,
)


def clean_he(text: str) -> str:
    return _sm_clean_he(text)


strip_nikud = strip_diacritics


ABBR_NORM = {
    'הקב"ה': "הקדוש ברוך הוא",
    'שהקב"ה': "שהקדוש ברוך הוא",
    'עוה"ב': "עולם הבא",
    'לעוה"ב': "לעולם הבא",
    'עוה"ז': "עולם הזה",
    'בעוה"ז': "בעולם הזה",
    'נ"ח': "נר חנוכה",
    'מ"מ': "מכל מקום",
    'י"ל': "יש לומר",
    'ע"י': "על ידי",
    'וע"י': "ועל ידי",
    'ע"כ': "על כן",
    'וע"כ': "ועל כן",
    'ק"ש': "קריאת שמע",
    'ר"ת': "רבינו תם",
    'שפ"ד': "שפיכות דמים",
    'ע"ז': "עבודה זרה",
    'ג"ע': "גילוי עריות",
    'יו"ט': "יום טוב",
    'כמ"ש': "כמו שכתוב",
    'א"ר': "אמר רבי",
    'חז"ל': "חכמינו זכרונם לברכה",
    'ז"ל': "זכרונם לברכה",
    'ס"ם': "סמאל",
    'בהמ"ק': "בית המקדש",
    'ביהמ"ק': "בית המקדש",
    'כה"ג': "כהן גדול",
    'אדה"ר': "אדם הראשון",
    'ב"ש': "בית שמאי",
    'ב"ה': "בית הלל",
    'ר"ח': "ראש חודש",
    'ש"ק': "שבת קודש",
    'אמה"ח': "אבר מן החי",
}


def norm_search_tokens(text: str) -> list[str]:
    s = clean_he(text)
    s = s.replace("״", '"').replace("׳", "'").replace("־", " ")
    for k, v in ABBR_NORM.items():
        if k in s:
            s = s.replace(k, v)
    s = strip_nikud(s)
    s = NON_HEB_RE.sub(" ", s)
    out = []
    for w in s.split():
        if len(w) < 2:
            continue
        # Mild plene normalization for scoring overlap against defective classical print
        nw = re.sub(r"(?<=.)[וי](?=.)", "", w)
        out.append(nw if len(nw) >= 2 else w)
    return out


def summarize_schema_nodes(node: dict[str, Any], prefix: str = "") -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    titles = node.get("titles", [])
    en_title = (
        node.get("title")
        or node.get("sharedTitle")
        or next((t["text"] for t in titles if t.get("lang") == "en" and t.get("primary")), "")
        or node.get("key")
        or ""
    )
    he_title = node.get("heTitle") or next(
        (t["text"] for t in titles if t.get("lang") == "he" and t.get("primary")), ""
    )
    if prefix:
        full_en = f"{prefix}, {en_title}" if en_title else prefix
    else:
        full_en = en_title
    if "nodes" in node:
        for child in node["nodes"]:
            out.extend(summarize_schema_nodes(child, full_en))
    elif full_en:
        out.append(
            {
                "ref_prefix": full_en,
                "he": he_title,
                "depth": str(node.get("depth") or 2),
            }
        )
    return out


def fetch_index_cached(book: str, offline_only: bool = False) -> dict[str, Any] | None:
    IDX_DIR.mkdir(parents=True, exist_ok=True)
    fpath = IDX_DIR / f"{safe_name(book)}.json"
    if fpath.exists():
        try:
            return json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            pass
    if offline_only:
        return None
    try:
        enc = urllib.parse.quote(book.replace(" ", "_"))
        data = http_get_json(f"https://www.sefaria.org/api/v2/raw/index/{enc}", retries=2, timeout=20)
        if isinstance(data, dict) and not data.get("error"):
            atomic_write_json(fpath, data, indent=None)
            return data
    except Exception as e:
        print(f"  [idx skip] {book}: {e}")
    return None


def fetch_text_cached(ref: str, offline_only: bool = False) -> dict[str, Any] | None:
    TXT_DIR.mkdir(parents=True, exist_ok=True)
    fpath = TXT_DIR / f"{safe_name(ref)}.json"
    if fpath.exists():
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
            if data and data.get("ok") is not False and not data.get("error"):
                return data
            return None
        except Exception as e:
            log.debug("Unreadable cached text file %s: %s", fpath, e)
    if offline_only:
        return None
    enc = urllib.parse.quote(ref.replace(" ", "_"))
    url = f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0"
    res = smnet.http_get_json(
        url,
        headers=HEADERS,
        max_retries=2,
        timeout=25,
        rate_limiter=RATE_LIMITER,
    )
    if res.status in (400, 404):
        atomic_write_json(
            fpath,
            {"ok": False, "status": res.status, "error": "not_found", "ref": ref},
            indent=None,
        )
        return None
    if not res.ok:
        log.warning("Transient HTTP failure fetching %s: status=%s err=%s", ref, res.status, res.error)
        return None
    data = res.data
    if isinstance(data, dict):
        if data.get("error"):
            atomic_write_json(
                fpath,
                {
                    "ok": False,
                    "status": 200,
                    "error": str(data.get("error")),
                    "ref": ref,
                },
                indent=None,
            )
            return None
        if data.get("he") or data.get("text"):
            atomic_write_json(fpath, data, indent=None)
            return data
    log.warning("Empty/unexpected payload fetching %s (not caching)", ref)
    return None


def search_sefaria_cached(key: str, query: str, offline_only: bool = False) -> list[dict[str, Any]]:
    SRCH_DIR.mkdir(parents=True, exist_ok=True)
    fpath = SRCH_DIR / f"{safe_name(key)}.json"
    if fpath.exists():
        try:
            return json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            pass
    if offline_only or not query.strip():
        return []

    payloads = [
        {"query": query, "size": 10, "type": "text", "field": "naive_lemmatizer", "slop": 12},
        {"query": query, "size": 10, "type": "text", "field": "exact"},
    ]
    hits_out: list[dict[str, Any]] = []
    had_transient_error = False
    for pl in payloads:
        try:
            res = http_post_json("https://www.sefaria.org/api/search-wrapper", pl, timeout=25)
            raw_hits = (res.get("hits") or {}).get("hits") or []
            if raw_hits:
                for h in raw_hits:
                    src = h.get("_source") or {}
                    ref = src.get("ref") or h.get("_id") or ""
                    he_ref = src.get("heRef") or ""
                    cats = src.get("categories") or []
                    hl = (
                        (h.get("highlight") or {}).get("naive_lemmatizer")
                        or (h.get("highlight") or {}).get("exact")
                        or [""]
                    )[0]
                    # Strip Sefaria ID trailing version tag if present
                    ref_clean = ref.split(" (")[0].strip()
                    if ref_clean and "Shem MiShmuel" not in ref_clean and not hrr.is_non_classical_ref(ref_clean):
                        hits_out.append(
                            {
                                "ref": ref_clean,
                                "heRef": he_ref,
                                "categories": cats,
                                "score": h.get("_score") or 0.0,
                                "highlight": clean_he(hl),
                            }
                        )
                break
        except Exception as exc:
            had_transient_error = True
            log.debug("Sefaria search-wrapper failed for %r: %s", query[:40], exc)
            continue

    if hits_out or not had_transient_error:
        atomic_write_json(fpath, hits_out)
    return hits_out


def flatten_text_with_refs(data: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """Flatten Sefaria /api/texts response into [(seg_ref, he_ref, cat, he_text), ...]."""
    base_ref = data.get("ref") or data.get("sectionRef") or ""
    base_he = data.get("heRef") or data.get("heSectionRef") or ""
    cats = data.get("categories") or []
    cat = cats[0] if cats else (data.get("type") or "")
    he_data = data.get("he")
    results: list[tuple[str, str, str, str]] = []

    def int_to_gem(n: int) -> str:
        vals = [
            (400, "ת"),
            (300, "ש"),
            (200, "ר"),
            (100, "ק"),
            (90, "צ"),
            (80, "פ"),
            (70, "ע"),
            (60, "ס"),
            (50, "נ"),
            (40, "מ"),
            (30, "ל"),
            (20, "כ"),
            (10, "י"),
            (9, "ט"),
            (8, "ח"),
            (7, "ז"),
            (6, "ו"),
            (5, "ה"),
            (4, "ד"),
            (3, "ג"),
            (2, "ב"),
            (1, "א"),
        ]
        r = n
        o = ""
        while r > 0:
            if r == 15:
                o += "טו"
                break
            if r == 16:
                o += "טז"
                break
            for v, c in vals:
                if r >= v:
                    o += c
                    r -= v
                    break
        return f"{o}׳" if len(o) == 1 else f"{o[:-1]}״{o[-1]}"

    def rec(val: Any, ref: str, href: str) -> None:
        if isinstance(val, str):
            c = clean_he(val)
            if len(c) >= 12:
                results.append((ref, href, cat, c))
        elif isinstance(val, list):
            for idx, sub in enumerate(val, 1):
                sep = ":" if re.search(r"\d+$", ref) else " "
                hsep = ":" if re.search(r"[א-ת][׳״]?$", href) else " "
                rec(sub, f"{ref}{sep}{idx}", f"{href}{hsep}{int_to_gem(idx)}" if href else "")

    rec(he_data, base_ref, base_he)
    return results


def center_excerpt(he_text: str, query_tokens: set[str], max_len: int = 320) -> str:
    from smlib.hebrew_norm import center_excerpt as _smlib_center_excerpt  # local import keeps stdlib clean

    q_hint = " ".join(sorted(query_tokens))
    return _smlib_center_excerpt(he_text, q_hint, max_len=max_len)


GENERIC_CUE_WORDS = [
    "איתא",
    "ידוע",
    "מבואר",
    "והקשו",
    "הקשו",
    "קשה",
    "תמהו",
    "מקשו",
    "דחקו",
    "כתבו",
    "כתב",
    "פירשו",
    "אמרו",
    "הסכימו",
    "דברי",
    "בדברי",
    "עפי",
    "עפ",
    "בספרים",
    "בספה",
    "הק",
    "בספר",
    "חכמי",
    "האמת",
    "בעלי",
    "המקובלים",
    "במקובלים",
    "מקובלים",
    "בכתבי",
    "הארי",
    "והארי",
    "האריזל",
    "בלקוטי",
    "בליקוטי",
    "התורה",
    "מהאריזל",
    "מהארי",
    "המפרשים",
    "המפורשים",
    "במפרשים",
    "הראשונים",
    "האחרונים",
    "קושית",
    "בקושיית",
    "כידוע",
    "כמבואר",
    "כמש",
    "עכתד",
    "זל",
    "זצל",
    "זצללהה",
    "וע",
    "וצל",
    "היינו",
    "שנאמר",
    "כתיב",
]
GENERIC_CUE_TOKENS: set[str] = set()
for _gw in GENERIC_CUE_WORDS:
    GENERIC_CUE_TOKENS.update(norm_search_tokens(_gw))


def extract_anchor_content_tokens(anchor_text: str, cue: str) -> list[str]:
    stripped = anchor_text.replace(cue, " ")
    toks = [w for w in norm_search_tokens(stripped) if len(w) >= 2 and w not in GENERIC_CUE_TOKENS]
    if not toks:
        toks = [w for w in norm_search_tokens(anchor_text) if len(w) >= 2]
    return toks


def int_to_gem_simple(n: int) -> str:
    vals = [
        (400, "ת"),
        (300, "ש"),
        (200, "ר"),
        (100, "ק"),
        (90, "צ"),
        (80, "פ"),
        (70, "ע"),
        (60, "ס"),
        (50, "נ"),
        (40, "מ"),
        (30, "ל"),
        (20, "כ"),
        (10, "י"),
        (9, "ט"),
        (8, "ח"),
        (7, "ז"),
        (6, "ו"),
        (5, "ה"),
        (4, "ד"),
        (3, "ג"),
        (2, "ב"),
        (1, "א"),
    ]
    r = n
    o = ""
    while r > 0:
        if r == 15:
            o += "טו"
            break
        if r == 16:
            o += "טז"
            break
        for v, c in vals:
            if r >= v:
                o += c
                r -= v
                break
    return f"{o}׳" if len(o) == 1 else f"{o[:-1]}״{o[-1]}"


BOOK_HE_FALLBACKS: list[tuple[str, str]] = sorted(
    [
        ("Sha'ar HaPesukim", "שער הפסוקים"),
        ("Sha'ar HaKavanot", "שער הכוונות"),
        ("Sha'ar HaGilgulim", "שער הגלגולים"),
        ("Pri Etz Chaim", "פרי עץ חיים"),
        ("Sefer HaLikkutim", "ספר הליקוטים"),
        ("Etz Chaim", "עץ חיים"),
        ("Sefer Yetzirah", "ספר יצירה"),
        ("Tikkunei Zohar", "תיקוני זוהר"),
        ("Zohar Chadash", "זוהר חדש"),
        ("Zohar", "זוהר הקדוש"),
        ("Pardes Rimmonim", "פרדס רימונים"),
        ("Beit Yosef", "בית יוסף"),
        ("Tur", "טור"),
        ("Turei Zahav on Shulchan Arukh, Orach Chayim", "טורי זהב על שולחן ערוך אורח חיים"),
        ("Magen Avraham", "מגן אברהם"),
        ("Shulchan Arukh, Orach Chayim", "שולחן ערוך אורח חיים"),
        ("Hasagot HaRa'avad on Mishneh Torah", 'השגות הראב"ד על משנה תורה'),
        ("Mishneh Torah", 'רמב"ם משנה תורה'),
        ("Or HaChaim", "אור החיים"),
        ("Kli Yakar", "כלי יקר"),
        ("Sforno", "ספורנו"),
        ("Rabbeinu Bahya", "רבינו בחיי"),
        ("Ba'al HaTurim", "בעל הטורים"),
        ("Daat Zekenim", "דעת זקנים"),
        ("Chizkuni", "חזקוני"),
        ("Torat HaAdam", "תורת האדם"),
        ("Chovot HaLevavot", "חובות הלבבות"),
        ("Duties of the Heart", "חובות הלבבות"),
        ("Sefer HaIkkarim", "ספר העיקרים"),
        ("Akeidat Yitzchak", "עקידת יצחק"),
        ("Gevurot Hashem", "גבורות ה'"),
        ("Chiddushei Agadot", 'חידושי אגדות מהר"ל'),
        ("Ner Mitzvah", "נר מצוה"),
        ("Gur Aryeh", "גור אריה"),
        ("Tiferet Yisrael", "תפארת ישראל"),
        ("Netzach Yisrael", "נצח ישראל"),
        ("Avodat Yisrael", "עבודת ישראל"),
        ("Beit Yaakov", "בית יעקב"),
        ("Be'er Mayim Chaim", "באר מים חיים"),
        ("Peri Tzadik", "פרי צדיק"),
        ("Tiferet Shlomo", "תפארת שלמה"),
        ("Ohev Yisrael", "אוהב ישראל"),
        ("Bnei Yissaschar", "בני יששכר"),
        ("Shenei Luchot HaBerit", 'שני לוחות הברית (של"ה)'),
        ("Shenei Luchot HaBrit", 'שני לוחות הברית (של"ה)'),
        ("Resisei Layla", "רסיסי לילה"),
        ("Derekh Mitzvotekha", "דרך מצותיך"),
        ("Tanya", "תניא"),
        ("Torah Or", "תורה אור"),
        ("Likkutei Torah", "ליקוטי תורה"),
        ("Ramban", 'רמב"ן'),
        ("Meshech Chokhmah", "משך חכמה"),
        ("Haamek Davar", "העמק דבר"),
        ("Panim Yafot", "פנים יפות"),
        ("Kuzari", "ספר הכוזרי"),
        ("Derashot HaRan", 'דרשות הר"ן'),
        ("Mesillat Yesharim", "מסילת ישרים"),
        ("Derekh Hashem", "דרך ה'"),
        ("Da'at Tevunot", "דעת תבונות"),
        ("Nefesh HaChayim", "נפש החיים"),
        ("Tomer Devorah", "תומר דבורה"),
        ("Derekh Chayim", "דרך חיים"),
        ("Netivot Olam", "נתיבות עולם"),
        ("Sefer HaChinukh", "ספר החינוך"),
        ("Sefat Emet", "שפת אמת"),
        ("Mei HaShiloach", "מי השילוח"),
        ("Pri Tzadik", "פרי צדיק"),
        ("Kedushat Levi", "קדושת לוי"),
        ("Sod Yesharim", "סוד ישרים"),
    ],
    key=lambda x: -len(x[0]),
)


def fallback_he_ref(sref: str) -> str:
    if sref == "Sha'ar HaPesukim, Book of Ecclesiastes 8-9":
        return "שער הפסוקים, ספר קהלת ח׳–ט׳"
    for pref, he_name in BOOK_HE_FALLBACKS:
        if sref.startswith(pref):
            tail = sref[len(pref) :].strip(", ")
            nums = [int_to_gem_simple(int(n)) for n in re.findall(r"\d+", tail)]
            if nums:
                return f"{he_name} {':'.join(nums)}"
            return he_name
    return ""


SECTION_KEYWORD_ALIASES: dict[str, list[str]] = {
    "bereshit": ["bereshit", "bereishit", "genesis"],
    "noach": ["noach", "genesis"],
    "lech-lecha": ["lech lecha", "lekh lekha", "genesis"],
    "vayera": ["vayera", "vaera", "genesis"],
    "chayei-sarah": ["chayei sarah", "chayei sara", "genesis"],
    "toldot": ["toldot", "toledot", "genesis"],
    "vayetzei": ["vayetzei", "vayetze", "genesis"],
    "vayishlach": ["vayishlach", "genesis"],
    "vayeshev": ["vayeshev", "genesis 37", "genesis 38", "genesis 39", "genesis 40"],
    "miketz": ["miketz", "mikeitz", "genesis 41", "genesis 42", "genesis 43", "genesis 44"],
    "vayigash": ["vayigash", "genesis 44", "genesis 45", "genesis 46", "genesis 47"],
    "vayechi": ["vayechi", "genesis 47", "genesis 48", "genesis 49", "genesis 50"],
    "chanukah": ["chanukah", "hanukkah", "chanuka", "kislev", "shabbat 21"],
    "purim": ["purim", "megillah", "esther", "adar"],
    "pesach": ["pesach", "passover", "nisan", "haggadah", "bo", "exodus 12"],
    "passover": ["pesach", "passover", "nisan", "haggadah", "bo", "exodus 12"],
    "shavuot": ["shavuot", "yitro", "sivan"],
    "rosh-hashanah": ["rosh hashanah", "tishrei"],
    "yom-kippur": ["yom kippur", "kippur", "tishrei"],
    "sukkot": ["sukkot", "sukkah", "tishrei"],
    "shemini-atzeret": ["shemini atzeret", "simchat torah"],
}


def derive_dynamic_leaf_keywords(items: list[dict[str, Any]]) -> set[str]:
    """Derive section and cited-book/chapter leaf keywords from active vague items & shards."""
    kws: set[str] = set()
    shard_paths: set[Path] = set()
    for it in items:
        sec_id = (it.get("section_id") or "").lower().strip()
        if sec_id:
            kws.add(sec_id)
            kws.add(sec_id.replace("-", " "))
            for alias in SECTION_KEYWORD_ALIASES.get(sec_id, []):
                kws.add(alias)
        sp_rel = it.get("shard_path")
        if sp_rel:
            shard_paths.add(ROOT / sp_rel)
        elif sec_id and it.get("maamar_id"):
            shard_paths.add(DATA_DIR / sec_id / f"{it['maamar_id']}.json")

    for sp in shard_paths:
        if not sp.exists():
            continue
        try:
            doc = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            continue
        for c in doc.get("citations", []):
            sref = c.get("sefaria_ref") or ""
            if sref.startswith("External:") or ":" not in sref:
                continue
            m = re.match(r"^([A-Za-z' ]+\s+\d+[ab]?)", sref)
            if m:
                kws.add(m.group(1).lower().strip())
    return {k for k in kws if len(k) >= 2}


def build_dynamic_item_queries(it: dict[str, Any]) -> list[tuple[str, str]]:
    """Build 1-2 acronym-expanded, cue-stripped Hebrew search queries for an arbitrary vague item."""
    vid = it["vague_id"]
    cue = it.get("cue") or ""
    anc_raw = (it.get("source_anchor") or {}).get("exact_text") or ""
    ctx_raw = it.get("context_he") or ""

    def _clean_words(txt: str) -> list[str]:
        s = clean_he(txt.replace(cue, " "))
        s = rtr.expand_unambiguous_acronyms_for_search(s)
        s = strip_nikud(s).replace("־", " ")
        s = NON_HEB_RE.sub(" ", s)
        out: list[str] = []
        seen: set[str] = set()
        for w in s.split():
            if len(w) < 2 or w in GENERIC_CUE_TOKENS:
                continue
            # Also drop pure unexpanded cue skeletons
            sk = re.sub(r"(?<=.)[וי](?=.)", "", w)
            if sk in GENERIC_CUE_TOKENS:
                continue
            if w not in seen:
                seen.add(w)
                out.append(w)
        return out

    anc_words = _clean_words(anc_raw)
    ctx_words = _clean_words(ctx_raw)
    queries: list[tuple[str, str]] = []
    if len(anc_words) >= 2:
        q1 = " ".join(anc_words[:6])
        queries.append((f"dyn_{vid}_anc", q1))

    combined = anc_words + [w for w in ctx_words if w not in set(anc_words)]
    rarest = sorted(combined, key=lambda w: (-len(w), w))[:6]
    if len(rarest) >= 2:
        q2 = " ".join(rarest)
        if not queries or q2 != queries[0][1]:
            queries.append((f"dyn_{vid}_ctx", q2))
    return queries


def main() -> int:
    ap = argparse.ArgumentParser(description="Harvest & rank Sefaria candidates for vague-attribution items.")
    ap.add_argument("--run-dir", default=None, help="Run directory containing vague_refs_inventory.json")
    ap.add_argument("--inventory", default=None, help="Explicit inventory JSON path override")
    ap.add_argument("--shortlist", default=None, help="Explicit shortlist JSON path override")
    ap.add_argument(
        "--offline-only",
        action="store_true",
        help="Never perform network requests; rank from local cache & SQLite only",
    )
    args = ap.parse_args()

    run_dir = Path(args.run_dir) if args.run_dir else None
    inv_path = (
        Path(args.inventory)
        if args.inventory
        else (run_dir / "vague_refs_inventory.json" if run_dir else INVENTORY_PATH)
    )
    shortlist_path = (
        Path(args.shortlist)
        if args.shortlist
        else (run_dir / "vague_candidates_shortlist.json" if run_dir else SHORTLIST_PATH)
    )

    for d in (VAGUE_RAW_DIR, IDX_DIR, TXT_DIR, SRCH_DIR):
        d.mkdir(parents=True, exist_ok=True)
    shortlist_path.parent.mkdir(parents=True, exist_ok=True)

    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    items = inv.get("items", [])
    print(f"Loaded {len(items)} vague-reference items to ground from {inv_path}.", flush=True)
    if not items:
        atomic_write_json(shortlist_path, {"total_items": 0, "items": []})
        print(f"No unresolved vague items -> wrote empty shortlist {shortlist_path}.", flush=True)
        return 0

    dynamic_kws = derive_dynamic_leaf_keywords(items)
    dynamic_queries: list[tuple[str, str]] = []
    query_keys_by_vid: dict[str, list[str]] = defaultdict(list)
    for it in items:
        for qk, qtxt in build_dynamic_item_queries(it):
            dynamic_queries.append((qk, qtxt))
            query_keys_by_vid[it["vague_id"]].append(qk)

    all_motif_pairs: list[tuple[str, str]] = []
    seen_q_keys: set[str] = set()
    for qk, qtxt in MOTIF_SEARCHES + dynamic_queries:
        if qk not in seen_q_keys:
            seen_q_keys.add(qk)
            all_motif_pairs.append((qk, qtxt))

    if not args.offline_only:
        missing_idx = [b for b, _ in BOOKS_TO_INDEX if not (IDX_DIR / f"{safe_name(b)}.json").exists()]
        missing_explicit = [r for r in EXPLICIT_TEXT_REFS if not (TXT_DIR / f"{safe_name(r)}.json").exists()]
        missing_search = [qk for qk, _ in dynamic_queries if not (SRCH_DIR / f"{safe_name(qk)}.json").exists()]
        if missing_idx or missing_explicit or missing_search:
            try:
                http_get_json("https://www.sefaria.org/api/v2/raw/index/Sha%27ar_HaPesukim", retries=1, timeout=6)
                print(
                    f"Network check OK ({len(missing_idx)} new indexes, {len(missing_explicit)} explicit refs, "
                    f"{len(missing_search)} new motif searches).",
                    flush=True,
                )
            except Exception as e:
                print(f"NETWORK BLOCKED OR UNREACHABLE: {e}", flush=True)
                return 3
    else:
        print("Running in --offline-only mode (cached indexes/texts/searches + SQLite only).", flush=True)

    print("1. Fetching/loading Sefaria index schemas to resolve exact sub-node refs...", flush=True)
    discovered_refs: set[str] = set(EXPLICIT_TEXT_REFS)
    with ThreadPoolExecutor(max_workers=6) as pool:
        idx_futs = {pool.submit(fetch_index_cached, b, args.offline_only): (b, kws) for b, kws in BOOKS_TO_INDEX}
        for fut in as_completed(idx_futs):
            b, kws = idx_futs[fut]
            idx_doc = fut.result()
            if not idx_doc or "schema" not in idx_doc:
                continue
            leaves = summarize_schema_nodes(idx_doc["schema"])
            combined_kws = set(kws) | dynamic_kws
            matched_leaves = 0
            for lf in leaves:
                rp = lf["ref_prefix"]
                rp_low = rp.lower()
                if any(kw in rp_low for kw in combined_kws) or len(leaves) <= 3:
                    discovered_refs.add(rp)
                    matched_leaves += 1
            print(f"  {b}: {len(leaves)} leaf nodes ({matched_leaves} matched)", flush=True)

    print(
        f"2. Fetching/loading {len(all_motif_pairs)} motif search lists ({len(dynamic_queries)} dynamic item queries)...",
        flush=True,
    )
    search_hits_by_motif: dict[str, list[dict[str, Any]]] = {}
    section_refs_from_search: set[str] = set()
    with ThreadPoolExecutor(max_workers=6) as pool:
        sfuts = {pool.submit(search_sefaria_cached, qk, qtxt, args.offline_only): qk for qk, qtxt in all_motif_pairs}
        for fut in as_completed(sfuts):
            qk = sfuts[fut]
            hits = fut.result() or []
            search_hits_by_motif[qk] = hits
            for h in hits[:4]:
                ref = h["ref"]
                sec_ref = re.sub(r":\d+$", "", ref)
                section_refs_from_search.add(sec_ref)
                section_refs_from_search.add(ref)

    direct_hits_by_vid: dict[str, set[str]] = defaultdict(set)
    for vid, qks in query_keys_by_vid.items():
        for qk in qks:
            for h in search_hits_by_motif.get(qk, [])[:6]:
                r = h["ref"]
                direct_hits_by_vid[vid].add(r)
                direct_hits_by_vid[vid].add(re.sub(r":\d+$", "", r))

    all_text_refs = sorted(discovered_refs | section_refs_from_search)
    print(f"3. Fetching/loading {len(all_text_refs)} Sefaria text sections into local cache...", flush=True)
    wd_fetch = ProgressWatchdog("vague_fetch", total=len(all_text_refs), heartbeat_s=15.0, warn_item_s=20.0, logger=log)
    fetched_texts: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        tfuts = {pool.submit(fetch_text_cached, r, args.offline_only): r for r in all_text_refs}
        for fut in as_completed(tfuts):
            ref_k = tfuts[fut]
            wd_fetch.start_item(ref_k)
            res = fut.result()
            if res and res.get("he"):
                fetched_texts.append(res)
            wd_fetch.end_item(ref_k)
    print(f"   Loaded {len(fetched_texts)} non-empty Sefaria text sections.", flush=True)

    print("4. Indexing harvested segments into local_db/sefaria.sqlite + seg_he_refs...", flush=True)
    with open_sqlite(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS seg_he_refs (
                sefaria_ref TEXT PRIMARY KEY,
                he_ref TEXT NOT NULL
            )
            """
        )
        seg_cols = {r[1] for r in cur.execute("PRAGMA table_info(segments)").fetchall()}
        if "he_ref" not in seg_cols:
            cur.execute("ALTER TABLE segments ADD COLUMN he_ref TEXT NOT NULL DEFAULT ''")
        existing_refs = {r[0] for r in cur.execute("SELECT sefaria_ref FROM segments")}
        existing_fts_refs = {r[0] for r in cur.execute("SELECT sefaria_ref FROM segments_fts")}
        existing_he_refs = {r[0]: r[1] for r in cur.execute("SELECT sefaria_ref, he_ref FROM seg_he_refs")}

        new_segments: list[tuple[Any, ...]] = []
        new_fts: list[tuple[str, str, str]] = []
        new_he_refs: list[tuple[str, str]] = []

        def classify_simple(ref: str, cat_raw: str) -> tuple[str, str, str, str, str]:
            cl = cat_raw.lower()
            if (
                any(
                    x in ref
                    for x in (
                        "Sha'ar",
                        "Pri Etz Chaim",
                        "Etz Chaim",
                        "Sefer HaLikkutim",
                        "Sefer HaLikutim",
                        "Zohar",
                        "Tikkunei",
                        "Sefer Yetzirah",
                        "Pardes Rimmonim",
                        "Tomer Devorah",
                        "Seder Zemirot",
                        "Siddur",
                    )
                )
                or cl == "kabbalah"
            ):
                return (ref.split(",")[0], 'מקובלים / האריז"ל', "zohar_kabbalah", "kabbalah_rishonim", "זוהר וקבלה")
            if any(
                x in ref
                for x in (
                    "Beit Yosef",
                    "Tur",
                    "Turei Zahav",
                    "Magen Avraham",
                    "Shulchan Arukh",
                    "Mishneh Torah",
                    "Hasagot HaRa'avad",
                    "Rashi",
                    "Rashbam",
                    "Radak",
                    "Metzudat",
                    "Ramban",
                    "Torat HaAdam",
                    "Sforno",
                    "Or HaChaim",
                    "Kli Yakar",
                    "Meshech Chokhmah",
                    "Haamek Davar",
                    "Panim Yafot",
                    "Rabbeinu Bahya",
                    "Rabeinu Bahya",
                    "Ba'al HaTurim",
                    "Baal HaTurim",
                    "Daat Zekenim",
                    "Chizkuni",
                    "Maharsha",
                    "Ran",
                    "Ra'avad",
                    "Abudraham",
                    "Akeidat Yitzchak",
                    "Chovot HaLevavot",
                    "Duties of the Heart",
                    "Sefer HaIkkarim",
                    "Kuzari",
                    "Derashot HaRan",
                    "Sefer HaChinukh",
                    "Mesillat Yesharim",
                    "Derekh Hashem",
                    "Da'at Tevunot",
                    "Nefesh HaChayim",
                    "Levush",
                )
            ) or cl in ("halakhah", "commentary", "jewish thought", "musar"):
                return (
                    ref.split(",")[0].split(" on ")[0],
                    "ראשונים ופוסקים",
                    "rishonim",
                    "kabbalah_rishonim",
                    "ראשונים ופוסקים",
                )
            if "maharal" in cl or any(
                x in ref
                for x in (
                    "Ner Mitzvah",
                    "Gur Aryeh",
                    "Gevurot Hashem",
                    "Chiddushei Agadot",
                    "Netzach Yisrael",
                    "Tiferet Yisrael",
                    "Derekh Chayim",
                    "Netivot Olam",
                )
            ):
                return (ref.split(",")[0], 'מהר"ל מפראג', "maharal", "maharal", 'תורת המהר"ל מפראג')
            if cl == "tanakh":
                return (ref.split()[0], 'תנ"ך', "tanach", "kabbalah_rishonim", 'תנ"ך')
            if cl == "talmud":
                return (ref.split()[0], "תלמוד בבלי", "bavli", "kabbalah_rishonim", "תלמוד בבלי")
            if cl == "midrash":
                return (ref.split(",")[0], 'חז"ל', "midrash_aggadah", "kabbalah_rishonim", 'מדרשי חז"ל')
            return (
                ref.split(",")[0],
                "ספרי המחשבה והחסידות",
                "chassidus_acharonim",
                "classic_chassidus",
                "ספרי חסידות",
            )

        # Local in-memory store for ranking: ref -> (he_ref, cat, he_text, norm_tok_seq, norm_tok_counter)
        cand_pool: dict[str, tuple[str, str, str, list[str], Counter[str]]] = {}
        cand_meta: dict[str, dict[str, Any]] = {}
        locus_hits_by_vid: dict[str, set[str]] = defaultdict(set)

        def _add_cand_row(
            sref: str,
            cat: str,
            he_txt: str,
            href_raw: str = "",
            *,
            work_he: str = "",
            era_year: int | None = None,
            stream: str = "",
            source_provider: str = "",
            source_url: str = "",
        ) -> None:
            if not sref or "Shem MiShmuel" in sref or "שם משמואל" in (work_he or "") or len(he_txt or "") < 12:
                return
            if hrr.is_non_classical_ref(sref):
                return
            if sref in cand_pool:
                return
            href = href_raw or existing_he_refs.get(sref) or fallback_he_ref(sref)
            toks = norm_search_tokens(he_txt)
            if not toks:
                return
            cand_pool[sref] = (href, cat, he_txt, toks, Counter(toks))
            cand_meta[sref] = {
                "work_he": work_he or href.split(",")[0].strip() or sref,
                "era_year": era_year,
                "stream": stream,
                "source_provider": source_provider or extract_provider_from_ref(sref),
                "source_url": source_url,
            }

        def _fts_queries_for_item(it: dict[str, Any]) -> list[str]:
            anc_raw = (it.get("source_anchor") or {}).get("exact_text") or ""
            cue_raw = it.get("cue") or ""
            cleaned = clean_he(anc_raw.replace(cue_raw, " "))
            cleaned = rtr.expand_unambiguous_acronyms_for_search(cleaned)
            cleaned = strip_nikud(cleaned).replace("־", " ")
            cleaned = NON_HEB_RE.sub(" ", cleaned)
            words = [
                w
                for w in cleaned.split()
                if len(w) >= 2
                and w not in GENERIC_CUE_TOKENS
                and re.sub(r"(?<=.)[וי](?=.)", "", w) not in GENERIC_CUE_TOKENS
            ]
            # Deduplicate preserving order
            uniq: list[str] = []
            for w in words:
                if w not in uniq:
                    uniq.append(w)
            out_q: list[str] = []
            if len(uniq) >= 3:
                out_q.append(" ".join(uniq[:4]))
            if len(uniq) >= 2:
                by_len = sorted(uniq, key=lambda x: (-len(x), x))
                q_rare = " ".join(by_len[:4])
                if q_rare not in out_q:
                    out_q.append(q_rare)
                if len(by_len) >= 3:
                    q_pair = " ".join(by_len[:3])
                    if q_pair not in out_q:
                        out_q.append(q_pair)
            elif len(uniq) == 1:
                out_q.append(uniq[0])
            return out_q

        # Local-first harvest across segments_fts, external_segments_fts, base_locus commentaries, and cocitations
        # Deduplicate work per motif_id when clustered!
        tbl_names = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        era_sel = "s.era_year" if "era_year" in seg_cols else "NULL"
        stream_sel = "s.intellectual_stream" if "intellectual_stream" in seg_cols else "''"
        has_ext_fts = "external_segments_fts" in tbl_names and "external_segments" in tbl_names
        has_cocit = "cocitations" in tbl_names
        has_ext_cocit = "external_cocitations" in tbl_names and "external_segments" in tbl_names

        harvested_motifs: set[str] = set()
        unique_loci = sorted(
            {str(it.get("base_locus_ref") or "").strip() for it in items if str(it.get("base_locus_ref") or "").strip()}
        )
        refs_by_base_locus: dict[str, list[str]] = {bl: [] for bl in unique_loci}
        if unique_loci:
            loci_by_token: dict[str, list[tuple[str, str]]] = defaultdict(list)
            always_check_loci: list[tuple[str, str]] = []
            for bl in unique_loci:
                bl_low = bl.lower()
                toks = re.findall(r"[a-z\u05d0-\u05ea]{3,}", bl_low)
                if toks:
                    anchor = max(toks, key=len)
                    loci_by_token[anchor].append((bl, bl_low))
                else:
                    always_check_loci.append((bl, bl_low))
            tok_keys = set(loci_by_token.keys())
            non_sm_refs = sorted(
                (r for r in existing_refs if "Shem MiShmuel" not in r), key=lambda r: (0 if " on " in r else 1, r)
            )
            for r in non_sm_refs:
                rl = r.lower()
                matched_toks = tok_keys & set(re.findall(r"[a-z\u05d0-\u05ea]{3,}", rl))
                if matched_toks:
                    for tk in matched_toks:
                        for bl, bl_low in loci_by_token[tk]:
                            if len(refs_by_base_locus[bl]) < 250 and bl_low in rl:
                                refs_by_base_locus[bl].append(r)
                for bl, bl_low in always_check_loci:
                    if len(refs_by_base_locus[bl]) < 250 and bl_low in rl:
                        refs_by_base_locus[bl].append(r)

        for it in items:
            vid = it["vague_id"]
            motif_key = str(it.get("motif_id") or vid)
            base_locus = str(it.get("base_locus_ref") or "").strip()

            if motif_key not in harvested_motifs:
                harvested_motifs.add(motif_key)
                fts_qs = _fts_queries_for_item(it)
                for q_str in fts_qs:
                    try:
                        for row in cur.execute(
                            f"SELECT s.sefaria_ref, s.category, s.he_text, "
                            f"COALESCE(NULLIF(s.he_ref, ''), h.he_ref, ''), s.book_he, {era_sel}, {stream_sel}, s.sefaria_url "
                            "FROM segments_fts f JOIN segments s ON s.sefaria_ref = f.sefaria_ref "
                            "LEFT JOIN seg_he_refs h ON s.sefaria_ref = h.sefaria_ref "
                            "WHERE segments_fts MATCH ? AND s.word_count <= 2500 "
                            "AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%' LIMIT 160",
                            (q_str,),
                        ).fetchall():
                            _add_cand_row(
                                row[0],
                                row[1],
                                row[2],
                                row[3] or "",
                                work_he=row[4] or "",
                                era_year=row[5],
                                stream=row[6] or "",
                                source_provider="sefaria",
                                source_url=row[7] or "",
                            )
                    except Exception as exc:
                        log.debug("segments_fts query %r skipped: %s", q_str, exc)

                    if has_ext_fts:
                        try:
                            for erow in cur.execute(
                                "SELECT e.ext_ref, e.category, e.he_text, e.he_ref, e.work_he, e.provider, e.source_url "
                                "FROM external_segments_fts f JOIN external_segments e ON e.ext_ref = f.ext_ref "
                                "WHERE external_segments_fts MATCH ? AND e.word_count <= 2500 LIMIT 140",
                                (q_str,),
                            ).fetchall():
                                _add_cand_row(
                                    erow[0],
                                    erow[1] or "acharonim_chassidus",
                                    erow[2],
                                    erow[3] or erow[4] or "",
                                    work_he=erow[4] or "",
                                    source_provider=erow[5] or extract_provider_from_ref(erow[0]),
                                    source_url=erow[6] or "",
                                )
                        except Exception as exc:
                            log.debug("external_segments_fts query %r skipped: %s", q_str, exc)

                if base_locus:
                    matched_locus_refs = refs_by_base_locus.get(base_locus, [])
                    for off in range(0, len(matched_locus_refs), 200):
                        chunk = matched_locus_refs[off : off + 200]
                        placeholders = ",".join("?" for _ in chunk)
                        for row in cur.execute(
                            f"SELECT s.sefaria_ref, s.category, s.he_text, "
                            f"COALESCE(NULLIF(s.he_ref, ''), h.he_ref, ''), s.book_he, {era_sel}, {stream_sel}, s.sefaria_url "
                            "FROM segments s LEFT JOIN seg_he_refs h ON s.sefaria_ref = h.sefaria_ref "
                            f"WHERE s.sefaria_ref IN ({placeholders}) AND s.word_count <= 2500",
                            chunk,
                        ).fetchall():
                            locus_hits_by_vid[vid].add(row[0])
                            _add_cand_row(
                                row[0],
                                row[1],
                                row[2],
                                row[3] or "",
                                work_he=row[4] or "",
                                era_year=row[5],
                                stream=row[6] or "",
                                source_provider="sefaria",
                                source_url=row[7] or "",
                            )
                    if has_cocit:
                        c_lo, c_hi = sql_prefix_range(base_locus)
                        for c_row in cur.execute(
                            f"SELECT s.sefaria_ref, s.category, s.he_text, "
                            f"COALESCE(NULLIF(s.he_ref, ''), h.he_ref, ''), s.book_he, {era_sel}, {stream_sel}, s.sefaria_url "
                            "FROM cocitations c JOIN segments s ON s.sefaria_ref = c.target_ref "
                            "LEFT JOIN seg_he_refs h ON s.sefaria_ref = h.sefaria_ref "
                            "WHERE c.anchor_ref >= ? AND c.anchor_ref < ? AND s.word_count <= 2500 "
                            "AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%' LIMIT 150",
                            (c_lo, c_hi),
                        ).fetchall():
                            locus_hits_by_vid[vid].add(c_row[0])
                            _add_cand_row(
                                c_row[0],
                                c_row[1],
                                c_row[2],
                                c_row[3] or "",
                                work_he=c_row[4] or "",
                                era_year=c_row[5],
                                stream=c_row[6] or "",
                                source_provider="sefaria",
                                source_url=c_row[7] or "",
                            )
                    if has_ext_cocit:
                        ec_lo, ec_hi = sql_prefix_range(base_locus)
                        for ec_row in cur.execute(
                            "SELECT e.ext_ref, e.category, e.he_text, e.he_ref, e.work_he, e.provider, e.source_url "
                            "FROM external_cocitations c JOIN external_segments e ON e.ext_ref = c.ext_ref "
                            "WHERE c.anchor_ref >= ? AND c.anchor_ref < ? AND e.word_count <= 2500 LIMIT 120",
                            (ec_lo, ec_hi),
                        ).fetchall():
                            locus_hits_by_vid[vid].add(ec_row[0])
                            _add_cand_row(
                                ec_row[0],
                                ec_row[1] or "acharonim_chassidus",
                                ec_row[2],
                                ec_row[3] or ec_row[4] or "",
                                work_he=ec_row[4] or "",
                                source_provider=ec_row[5] or extract_provider_from_ref(ec_row[0]),
                                source_url=ec_row[6] or "",
                            )

            for dref in direct_hits_by_vid.get(vid, set()):
                if dref in cand_pool:
                    continue
                for row in cur.execute(
                    f"SELECT s.sefaria_ref, s.category, s.he_text, "
                    f"COALESCE(NULLIF(s.he_ref, ''), h.he_ref, ''), s.book_he, {era_sel}, {stream_sel}, s.sefaria_url "
                    "FROM segments s LEFT JOIN seg_he_refs h ON s.sefaria_ref = h.sefaria_ref "
                    "WHERE s.sefaria_ref = ? AND s.word_count <= 2500",
                    (dref,),
                ).fetchall():
                    _add_cand_row(
                        row[0],
                        row[1],
                        row[2],
                        row[3] or "",
                        work_he=row[4] or "",
                        era_year=row[5],
                        stream=row[6] or "",
                        source_provider="sefaria",
                        source_url=row[7] or "",
                    )

        if not args.offline_only:
            for tdoc in fetched_texts:
                for sref, href, cat_raw, he_txt in flatten_text_with_refs(tdoc):
                    if not sref or "Shem MiShmuel" in sref or hrr.is_non_classical_ref(sref):
                        continue
                    if sref in existing_refs and sref in existing_fts_refs:
                        continue
                    final_href = href or fallback_he_ref(sref)
                    resolved_href = hrr.resolve_hebrew_ref(sref, final_href, allow_book_fallback=True)
                    if resolved_href and sref not in existing_he_refs:
                        existing_he_refs[sref] = resolved_href
                        new_he_refs.append((sref, resolved_href))
                    cons = re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", norm_search_consonants(he_txt))).strip()
                    toks = norm_search_tokens(he_txt)
                    if not cons or not toks:
                        continue
                    book_he, author_he, cat, stream, stream_lbl = classify_simple(sref, cat_raw)
                    cand_pool[sref] = (resolved_href or final_href, cat, he_txt, toks, Counter(toks))
                    cand_meta[sref] = {
                        "work_he": book_he,
                        "era_year": None,
                        "stream": stream,
                        "source_provider": "sefaria",
                        "source_url": f"https://www.sefaria.org/{sref.strip().replace(' ', '_').replace(':', '.')}",
                    }
                    if sref not in existing_refs:
                        existing_refs.add(sref)
                        url = f"https://www.sefaria.org/{sref.strip().replace(' ', '_').replace(':', '.')}"
                        ws = cons.split()
                        new_segments.append(
                            (
                                sref,
                                url,
                                book_he,
                                author_he,
                                cat,
                                stream,
                                stream_lbl,
                                he_txt,
                                cons,
                                len(ws),
                                resolved_href,
                            )
                        )
                    if sref not in existing_fts_refs:
                        existing_fts_refs.add(sref)
                        ws = cons.split()
                        shingles = " ".join("_".join(ws[i : i + 4]) for i in range(max(0, len(ws) - 3)))
                        new_fts.append((sref, cons, shingles))

        # Synthesize combined span entry for Sha'ar HaPesukim, Book of Ecclesiastes 8-9
        k8 = "Sha'ar HaPesukim, Book of Ecclesiastes 8"
        k9 = "Sha'ar HaPesukim, Book of Ecclesiastes 9"
        k89 = "Sha'ar HaPesukim, Book of Ecclesiastes 8-9"
        if k8 in cand_pool and k9 in cand_pool:
            combined_he = f"{cand_pool[k8][2]} {cand_pool[k9][2]}".strip()
            combined_toks = norm_search_tokens(combined_he)
            combined_cons = re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", norm_search_consonants(combined_he))).strip()
            combined_href = "שער הפסוקים, ספר קהלת ח׳–ט׳"
            combined_url = "https://www.sefaria.org/Sha'ar_HaPesukim,_Book_of_Ecclesiastes.8"
            cand_pool[k89] = (combined_href, "zohar_kabbalah", combined_he, combined_toks, Counter(combined_toks))
            existing_he_refs[k89] = combined_href
            cur.execute("INSERT OR REPLACE INTO seg_he_refs VALUES (?, ?)", (k89, combined_href))
            ws89 = combined_cons.split()
            sh89 = " ".join("_".join(ws89[i : i + 4]) for i in range(max(0, len(ws89) - 3)))
        k89_inserted = False
        if k89 not in existing_refs:
            existing_refs.add(k89)
            k89_inserted = True
            cur.execute(
                "INSERT OR IGNORE INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    k89,
                    combined_url,
                    "שער הפסוקים",
                    'רבי חיים ויטאל (מהרח"ו משם האריז"ל)',
                    "zohar_kabbalah",
                    "kabbalah_rishonim",
                    "זוהר וקבלה",
                    combined_he,
                    combined_cons,
                    len(ws89),
                    combined_href,
                ),
            )
        if k89 not in existing_fts_refs:
            existing_fts_refs.add(k89)
            k89_inserted = True
            cur.execute("INSERT INTO segments_fts VALUES (?,?,?)", (k89, combined_cons, sh89))

        if new_segments:
            cur.executemany(
                "INSERT OR IGNORE INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                new_segments,
            )
        if new_fts:
            cur.executemany("INSERT INTO segments_fts VALUES (?,?,?)", new_fts)
        if new_he_refs:
            cur.executemany("INSERT OR IGNORE INTO seg_he_refs VALUES (?,?)", new_he_refs)
        if k89_inserted or new_segments or new_fts:
            bump_sqlite_corpus_epoch(conn)
        conn.commit()
    print(
        f"   Added {len(new_segments)} new segments, {len(new_fts)} FTS rows, and {len(new_he_refs)} he_refs to sefaria.sqlite (cand_pool={len(cand_pool):,})."
    )

    print("5. Building BM25 inverted index over cand_pool and ranking top 5 candidates per vague item...")
    postings: dict[str, list[str]] = defaultdict(list)
    stem_postings: dict[str, set[str]] = defaultdict(set)
    df: Counter[str] = Counter()
    stem_df: Counter[str] = Counter()
    doc_lens: dict[str, int] = {}
    doc_bigrams: dict[str, set[tuple[str, str]]] = {}
    doc_trigrams: dict[str, set[tuple[str, str, str]]] = {}

    def _proclitic_stem(w: str) -> str:
        return w[1:] if len(w) >= 4 and w[0] in "בהוכלמשד" else w

    for sref, (_href, _cat, _htxt, toks, cnt) in cand_pool.items():
        doc_lens[sref] = max(1, len(toks))
        seen_stems_doc: set[str] = set()
        for w in cnt:
            df[w] += 1
            postings[w].append(sref)
            st = _proclitic_stem(w)
            if st not in seen_stems_doc:
                seen_stems_doc.add(st)
                stem_df[st] += 1
                stem_postings[st].add(sref)
    n_docs = max(1, len(cand_pool))
    avgdl = sum(doc_lens.values()) / n_docs
    idf = {w: math.log((n_docs + 1) / (d + 1)) + 1.0 for w, d in df.items()}
    s_idf = {w: math.log((n_docs + 1) / (d + 1)) + 1.0 for w, d in stem_df.items()}

    K1 = 1.5
    B_NORM = 0.75

    def bm25_tf(tf: int, dl: int) -> float:
        return (tf * (K1 + 1.0)) / (tf + K1 * (1.0 - B_NORM + B_NORM * (dl / avgdl)))

    LURIANIC_BOOKS = (
        "Sha'ar HaPesukim",
        "Sefer HaLikkutim",
        "Sefer HaLikutim",
        "Pri Etz Chaim",
        "Sha'ar HaKavanot",
        "Sha'ar HaGilgulim",
        "Etz Chaim",
        "Siddur",
    )
    KABBALAH_BOOKS = LURIANIC_BOOKS + (
        "Zohar",
        "Sefer Yetzirah",
        "Tikkunei Zohar",
        "Pardes Rimmonim",
        "Tomer Devorah",
        "Shenei Luchot",
    )
    MEFARSHIM_BOOKS = (
        "Rashi",
        "Rashbam",
        "Ramban",
        "Tosafot",
        "Ran",
        "Radak",
        "Metzudat",
        "Beit Yosef",
        "Tur",
        "Turei Zahav",
        "Magen Avraham",
        "Shulchan Arukh",
        "Mishneh Torah",
        "Hasagot HaRa'avad",
        "Torat HaAdam",
        "Or HaChaim",
        "Kli Yakar",
        "Sforno",
        "Rabbeinu Bahya",
        "Rabeinu Bahya",
        "Ba'al HaTurim",
        "Baal HaTurim",
        "Daat Zekenim",
        "Chizkuni",
        "Akeidat Yitzchak",
        "Meshech Chokhmah",
        "Haamek Davar",
        "Panim Yafot",
        "Kuzari",
        "Derashot HaRan",
        "Sefer HaChinukh",
        "Mesillat Yesharim",
        "Derekh Hashem",
        "Da'at Tevunot",
        "Nefesh HaChayim",
        "Chovot HaLevavot",
        "Duties of the Heart",
        "Sefer HaIkkarim",
        "Maharsha",
        "Ner Mitzvah",
        "Gevurot Hashem",
        "Gur Aryeh",
        "Chiddushei Agadot",
        "Netzach Yisrael",
        "Tiferet Yisrael",
        "Derekh Chayim",
        "Netivot Olam",
    )
    CHASSIDIC_HOMILETIC = (
        "Beit Yaakov",
        "Be'er Mayim Chaim",
        "Peri Tzadik",
        "Pri Tzadik",
        "Tiferet Shlomo",
        "Avodat Yisrael",
        "Ohev Yisrael",
        "Resisei Layla",
        "Mei HaShiloach",
        "Sefat Emet",
        "Kedushat Levi",
        "Bnei Yissaschar",
        "Sod Yesharim",
    )

    def _external_bmak_match(cue_txt: str, sref_val: str, cat_val: str) -> bool:
        c_plain = strip_diacritics(cue_txt or "")
        if "זוה" in c_plain:
            return any(b in sref_val for b in ("Zohar", "Tikkunei Zohar")) or cat_val == "zohar_kabbalah"
        if "מדרש" in c_plain or 'מד"ר' in c_plain or "מד״ר" in c_plain:
            return any(b in sref_val for b in ("Rabbah", "Tanchuma", "Midrash")) or cat_val == "midrash_aggadah"
        if 'רש"י' in c_plain or "רש״י" in c_plain:
            return "Rashi" in sref_val
        if 'רמב"ן' in c_plain or "רמב״ן" in c_plain:
            return "Ramban" in sref_val
        if 'רמב"ם' in c_plain or "רמב״ם" in c_plain:
            return any(b in sref_val for b in ("Mishneh Torah", "Guide for the Perplexed", "Sefer HaMitzvot"))
        if "גמרא" in c_plain or 'ש"ס' in c_plain or "ש״ס" in c_plain:
            return cat_val == "bavli"
        if "ירושלמי" in c_plain:
            return "Jerusalem Talmud" in sref_val or cat_val == "yerushalmi"
        if 'מהר"ל' in c_plain or "מהר״ל" in c_plain:
            return cat_val == "maharal" or any(
                b in sref_val
                for b in (
                    "Netzach Yisrael",
                    "Tiferet Yisrael",
                    "Gevurot Hashem",
                    "Gur Aryeh",
                    "Chiddushei Agadot",
                    "Ner Mitzvah",
                )
            )
        if 'אר"י' in c_plain or "אר״י" in c_plain or "אריז" in c_plain:
            return any(b in sref_val for b in LURIANIC_BOOKS)
        if "תוס" in c_plain:
            return "Tosafot" in sref_val
        if "ספורנו" in c_plain:
            return "Sforno" in sref_val
        if "אור החיים" in c_plain:
            return "Or HaChaim" in sref_val
        if "אלשיך" in c_plain:
            return "Alshich" in sref_val
        if 'של"ה' in c_plain or "של״ה" in c_plain:
            return "Shenei Luchot" in sref_val
        return False

    shortlist_items: list[dict[str, Any]] = []
    motif_cached_cands: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        vid = it["vague_id"]
        anc_text = it["source_anchor"]["exact_text"]
        cue = it["cue"]
        fam = it["cue_family"]
        mult = str(it.get("cue_multiplicity") or classify_cue_multiplicity(cue, fam))
        motif_id = str(it.get("motif_id") or "")
        anc_toks = extract_anchor_content_tokens(anc_text, cue)
        ctx_toks = [w for w in norm_search_tokens(it["context_he"]) if len(w) >= 2 and w not in GENERIC_CUE_TOKENS]
        q_all_set = set(anc_toks) | set(ctx_toks)

        if motif_id and motif_id in motif_cached_cands:
            top_cands = [
                {
                    **c,
                    "centered_excerpt_he": center_excerpt(c.get("full_he") or c["centered_excerpt_he"], q_all_set, 360),
                }
                for c in motif_cached_cands[motif_id]
            ]
            item_out: dict[str, Any] = {
                "vague_id": vid,
                "maamar_id": it["maamar_id"],
                "seg_index": it["seg_index"],
                "cue": cue,
                "cue_family": fam,
                "cue_multiplicity": mult,
                "base_locus_ref": it.get("base_locus_ref", ""),
                "motif_id": motif_id,
                "motif_signature": it.get("motif_signature", ""),
                "registry_hit": bool(it.get("registry_hit", False)),
                "source_anchor": it["source_anchor"],
                "context_he": it["context_he"],
                "candidates": top_cands,
            }
            if it.get("existing_citation_id"):
                item_out["existing_citation_id"] = it["existing_citation_id"]
                item_out["existing_sefaria_ref"] = it.get("existing_sefaria_ref", "")
            shortlist_items.append(item_out)
            continue

        # Weight anchor content tokens 4.0 and surrounding context tokens 0.75
        q_weights: dict[str, float] = defaultdict(float)
        for w in anc_toks:
            q_weights[w] += 4.0
        for w in ctx_toks:
            if w not in anc_toks:
                q_weights[w] += 0.75

        anc_set = set(anc_toks)
        anc_stems = set(motif_content_stems(anc_text, cue))
        is_kushya = is_interrogative_cue(cue, anc_text)
        anc_idf_sum = max(1.0, sum(idf.get(w, 0.5) for w in anc_set))
        anc_bigrams = {(anc_toks[i], anc_toks[i + 1]) for i in range(len(anc_toks) - 1)}
        anc_trigrams = {(anc_toks[i], anc_toks[i + 1], anc_toks[i + 2]) for i in range(len(anc_toks) - 2)}

        bm25_scores: dict[str, float] = defaultdict(float)
        for w, qw in q_weights.items():
            if df.get(w, 0) > n_docs * 0.25:
                continue
            w_idf = idf.get(w, 0.5)
            exact_matched_refs: set[str] = set()
            for sref in postings.get(w, ()):
                exact_matched_refs.add(sref)
                dl = doc_lens[sref]
                tf = cand_pool[sref][4][w]
                bm25_scores[sref] += qw * w_idf * bm25_tf(tf, dl)
            # Match proclitic-stripped stems only for docs not already matched on exact word `w`
            cand_stem = _proclitic_stem(w)
            if len(cand_stem) >= 3 and cand_stem in stem_postings and stem_df.get(cand_stem, 0) <= n_docs * 0.15:
                st_idf = s_idf.get(cand_stem, 0.5) * 0.65
                for sref in stem_postings[cand_stem]:
                    if sref in exact_matched_refs:
                        continue
                    dl = doc_lens[sref]
                    bm25_scores[sref] += qw * st_idf * bm25_tf(1, dl)

        # Ensure high-prior family hits & direct search wrapper hits don't get crowded out
        bm25_top = sorted(bm25_scores.items(), key=lambda kv: -kv[1])
        pool_refs: list[str] = [sref for sref, _ in bm25_top[:180]]
        seen_pool = set(pool_refs)
        vid_direct_hits = direct_hits_by_vid.get(vid, set())
        vid_locus_hits = locus_hits_by_vid.get(vid, set())
        for dref in vid_direct_hits | vid_locus_hits:
            if dref in cand_pool and dref not in seen_pool:
                pool_refs.append(dref)
                seen_pool.add(dref)
        if fam == "arizal_lurianic":
            for sref, _ in bm25_top[:1500]:
                if sref not in seen_pool and any(b in sref for b in LURIANIC_BOOKS):
                    pool_refs.append(sref)
                    seen_pool.add(sref)
                    if len(pool_refs) >= 240:
                        break
        elif fam == "kabbalah_chachmei_haemet":
            for sref, _ in bm25_top[:1500]:
                if sref not in seen_pool and (
                    any(b in sref for b in KABBALAH_BOOKS) or cand_pool[sref][1] == "zohar_kabbalah"
                ):
                    pool_refs.append(sref)
                    seen_pool.add(sref)
                    if len(pool_refs) >= 240:
                        break
        elif fam in ("mefarshim", "rishonim_acharonim"):
            for sref, _ in bm25_top[:1500]:
                if sref not in seen_pool and any(b in sref for b in MEFARSHIM_BOOKS):
                    pool_refs.append(sref)
                    seen_pool.add(sref)
                    if len(pool_refs) >= 240:
                        break
        elif fam == "external_work_bmak":
            for sref, _ in bm25_top[:1500]:
                if sref not in seen_pool and _external_bmak_match(cue, sref, cand_pool[sref][1]):
                    pool_refs.append(sref)
                    seen_pool.add(sref)
                    if len(pool_refs) >= 240:
                        break

        anc_stem_bigrams = {
            (_proclitic_stem(anc_toks[i]), _proclitic_stem(anc_toks[i + 1])) for i in range(len(anc_toks) - 1)
        }

        ranked: list[tuple[float, str]] = []
        for sref in pool_refs:
            base_bm25 = bm25_scores[sref]
            href, cat, he_txt, d_toks, d_cnt = cand_pool[sref]

            # Anchor IDF coverage (with proclitic-stem credit) + exact/stem bigram & trigram matches
            d_stem_set = set(d_cnt.keys()) | {_proclitic_stem(x) for x in d_cnt}
            shared_anc_idf = sum(
                idf.get(w, 0.5)
                if w in d_cnt
                else (0.7 * idf.get(w, 0.5) if (w in d_stem_set or _proclitic_stem(w) in d_stem_set) else 0.0)
                for w in anc_set
            )
            cov_bonus = 25.0 * (shared_anc_idf / anc_idf_sum)

            if sref not in doc_bigrams:
                doc_bigrams[sref] = {(d_toks[i], d_toks[i + 1]) for i in range(len(d_toks) - 1)}
                doc_trigrams[sref] = {(d_toks[i], d_toks[i + 1], d_toks[i + 2]) for i in range(len(d_toks) - 2)}
            bi_hits = len(anc_bigrams & doc_bigrams[sref])
            tri_hits = len(anc_trigrams & doc_trigrams[sref])
            d_stem_bis = {(_proclitic_stem(d_toks[i]), _proclitic_stem(d_toks[i + 1])) for i in range(len(d_toks) - 1)}
            s_bi_hits = max(0, len(anc_stem_bigrams & d_stem_bis) - bi_hits)
            seq_bonus = min(40.0, 10.0 * bi_hits + 6.0 * s_bi_hits) + min(48.0, 16.0 * tri_hits)

            # Cue-family scholarly prior + direct Sefaria search-wrapper motif hit bonus
            prior = 0.0
            sref_sec = re.sub(r":\d+$", "", sref)
            if sref in vid_direct_hits or sref_sec in vid_direct_hits:
                prior += 14.0
            if fam == "arizal_lurianic":
                if any(b in sref for b in LURIANIC_BOOKS):
                    prior += 22.0
                elif any(m in he_txt for m in ('האר"י', 'האריז"ל', 'מרן זלה"ה', 'בפע"ח')):
                    prior += 6.0
                else:
                    prior -= 10.0
            elif fam == "kabbalah_chachmei_haemet":
                if any(b in sref for b in KABBALAH_BOOKS):
                    prior += 18.0
                elif cat == "zohar_kabbalah":
                    prior += 12.0
            elif fam in ("mefarshim", "rishonim_acharonim"):
                if any(b in sref for b in MEFARSHIM_BOOKS) or cat in (
                    "rishonim",
                    "maharal",
                    "bavli",
                    "midrash_aggadah",
                    "tanach",
                ):
                    prior += 18.0
                elif any(b in sref for b in CHASSIDIC_HOMILETIC):
                    prior -= 14.0
            elif fam == "seforim_general":
                if cat in ("chassidus_acharonim", "maharal", "zohar_kabbalah", "rishonim"):
                    prior += 4.0
            elif fam == "external_work_bmak":
                if _external_bmak_match(cue, sref, cat):
                    prior += 24.0
                else:
                    prior -= 12.0

            if sref in vid_locus_hits:
                prior += 12.0
            q_boost = question_window_boost(he_txt, anc_stems, is_kushya=is_kushya)

            if len(he_txt) < 28 or any(
                bad in sref for bad in ("Glick", "Sermons Unto", "Contemporary", "Learning to Read")
            ):
                prior -= 18.0

            # Avoid recommending standalone Ecclesiastes 8 heading when combined 8-9 is available
            if sref == "Sha'ar HaPesukim, Book of Ecclesiastes 8" and k89 in cand_pool:
                prior -= 30.0

            ranked.append((base_bm25 + cov_bonus + seq_bonus + prior + q_boost, sref))

        ranked.sort(reverse=True)
        raw_top_cands: list[dict[str, Any]] = []
        for sc, sref in ranked[:60]:
            href, cat, he_txt, _, _ = cand_pool[sref]
            meta = cand_meta.get(sref) or {}
            prov = str(meta.get("source_provider") or extract_provider_from_ref(sref))
            if sref == k89:
                surl = "https://www.sefaria.org/Sha'ar_HaPesukim,_Book_of_Ecclesiastes.8"
            else:
                surl = canonicalize_source_url(sref, prov, str(meta.get("source_url") or ""))
            ext_prov, _ = hrr.strip_external_ref_prefix(sref)
            href_clean = hrr.DOUBLE_SPACE_RE.sub(" ", (href or "").strip())
            if (
                ext_prov is not None
                and href_clean
                and not hrr.ASCII_ALPHA_RE.search(href_clean)
                and hrr.validate_display_ref_completeness(sref, href_clean) is None
            ):
                resolved_href = href_clean
            else:
                try:
                    resolved_href = (
                        hrr.resolve_hebrew_ref(sref, href or fallback_he_ref(sref), allow_book_fallback=True)
                        or href
                        or fallback_he_ref(sref)
                    )
                except ValueError:
                    continue
            c_obj: dict[str, Any] = {
                "sefaria_ref": sref,
                "he_ref": resolved_href,
                "work_he": str(meta.get("work_he") or resolved_href.split(",")[0].strip()),
                "category": cat,
                "source_provider": prov,
                "sefaria_url": surl if prov == "sefaria" else "",
                "source_url": surl,
                "score": round(sc, 2),
                "centered_excerpt_he": center_excerpt(he_txt, q_all_set, 360),
                "full_he": he_txt[:1200],
            }
            if meta.get("era_year") is not None:
                c_obj["era_year"] = int(meta["era_year"])
            if meta.get("stream"):
                c_obj["stream"] = str(meta["stream"])
            raw_top_cands.append(c_obj)

        max_cands = target_candidate_count(mult)
        top_cands = detect_lineage_hints(deduplicate_and_fold_candidates(raw_top_cands, max_candidates=max_cands))
        if motif_id:
            motif_cached_cands[motif_id] = top_cands

        item_out = {
            "vague_id": vid,
            "maamar_id": it["maamar_id"],
            "seg_index": it["seg_index"],
            "cue": cue,
            "cue_family": fam,
            "cue_multiplicity": mult,
            "base_locus_ref": it.get("base_locus_ref", ""),
            "motif_id": motif_id,
            "motif_signature": it.get("motif_signature", ""),
            "registry_hit": bool(it.get("registry_hit", False)),
            "source_anchor": it["source_anchor"],
            "context_he": it["context_he"],
            "candidates": top_cands,
        }
        if it.get("existing_citation_id"):
            item_out["existing_citation_id"] = it["existing_citation_id"]
            item_out["existing_sefaria_ref"] = it.get("existing_sefaria_ref", "")
        shortlist_items.append(item_out)

    atomic_write_json(shortlist_path, {"total_items": len(shortlist_items), "items": shortlist_items})
    print(f"SUCCESS! Wrote {shortlist_path} with BM25+n-gram ranked candidates for {len(shortlist_items)} items.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
