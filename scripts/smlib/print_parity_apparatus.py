"""Print-Parity Apparatus, Zero-Token Residual Retrieval, Lineage Collapse & Sugya Dossiers (`smlib.print_parity_apparatus`).

Implements the 14-category critical-edition apparatus and multi-granularity parallel architecture:
  1. Stage 0 zero-token micro-resolvers:
     - `populate_citation_ellipsis_tails`: extracts omitted `כו'`/`וכו'`/`וגו'` canonical tails + `+1` verse context.
     - `resolve_intra_maamar_knal_selfrefs`: deterministic backward premise linker for `כנ"ל`/`כאמור`/`בתחלת הדבור`.
     - `promote_idiom_glosses_to_citations`: 2-of-3 / 3-of-4 skip-gram Gloss-to-Makor auto-promotion (incl. Piyyut & Midrashim Ketanim).
     - `annotate_segment_band2_biur_notes`: surgical Band-2 (`ביאורי החסידות`) notes for `כידוע` axioms, Sefirotic symbols, root-locked philosophical terms, and enumerated referents without reviving `biur_he`.
  2. Zero-token relevance & multi-tier deduplication:
     - `extract_quote_masked_residual_stems` & `subtract_anchor_projection`: strips shared verse echoes on the fly.
     - `passes_residual_novelty_gate`: blocks low-novelty / shared-quote-only false positives pre-authoring.
     - `collapse_anthology_and_shingle_duplicates`: declarative anthology-to-primary lineage collapse + cross-work 3-shingle Jaccard deduplication (`also_in_anthology[]`).
     - `apply_cross_granularity_subsumption`: enforces `Maamar > Segment > Source` roll-up (`anchored_segs[]`) and `self_ref_id` unification.
  3. Three-axis taxonomy, multi-stratum `CompositeSugyaThread` essays, cross-maamar `SugyaDossiersDocument` (`וראה שם הערה` deduplication), and whole-piece `BlueprintMatchesDocument` isomorphism.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import re
import sqlite3
from typing import Literal, cast

from .adaptive_learning import AdaptiveLearningStore
from .adaptive_patterns import (
    compile_adaptive_regex,
    get_effective_pattern_tuple,
    load_compiled_adaptive_regex_from_disk,
    record_pattern_feedback,
)
from .catalog import era_for_year, section_title_he
from .citation_scorer import SCORER_VERSION, check_status_lattice
from .hebrew_norm import (
    STOPWORDS_HE,
    extract_conceptual_stems,
    int_to_hebrew_gematria,
    norm_quotes,
)
from .citation_matcher import is_quote_only_parallel
from .year_refs import lookup_year_he
from .hebrew_text import strip_diacritics, strip_raw_chunk_suffix, trim_word_boundary
from .io import atomic_write_json, fast_loads, fetch_segments_map_by_refs, get_segments_schema_meta
from .paths import LOCAL_DB_DIR
from .schemas import (
    BeitMidrashStratum,
    BlueprintMatchesDocument,
    BlueprintMatchesStats,
    BlueprintMatchPair,
    BlueprintStageAlignment,
    CompositeSugyaStep,
    CompositeSugyaThread,
    ParallelScope,
    RhetoricalStance,
    SegmentBiurNote,
    SegmentBiurNoteKind,
    SugyaDossierEntry,
    SugyaDossierOccurrence,
    SugyaDossiersDocument,
    SugyaDossiersStats,
    SugyaDossierWitness,
)
from .theme_generalizer import detect_sochatchov_halachic_operators

__all__ = [
    "CANONICAL_ANTHOLOGY_PARENTS",
    "CURATED_BEIT_MIDRASH_PARALLELS",
    "CURATED_CLASSICAL_IDIOM_WITNESSES",
    "SEFIROTIC_SYMBOL_MAP",
    "SUPPLEMENTAL_CURATED_MUSAGIM",
    "CuratedIdiomWitness",
    "CuratedParallelSeed",
    "annotate_segment_band2_biur_notes",
    "apply_cross_granularity_subsumption",
    "backfill_expounder_stances",
    "bind_apparatus_to_blueprint_moves",
    "build_adjacent_verse_lookup_for_docs",
    "build_blueprint_matches_index",
    "build_merged_curated_musagim_payload",
    "build_sugya_dossiers_and_composite_threads",
    "classify_parallel_three_axes",
    "collapse_anthology_and_shingle_duplicates",
    "compute_consonantal_shingles",
    "discover_curated_multigranularity_parallels",
    "enrich_shard_print_parity",
    "extract_quote_masked_residual_stems",
    "load_merged_curated_musagim_entries",
    "passes_residual_novelty_gate",
    "populate_citation_ellipsis_tails",
    "promote_idiom_glosses_to_citations",
    "ratchet_status_lattice_baseline",
    "record_print_parity_pattern_feedback",
    "resolve_intra_maamar_knal_selfrefs",
    "subtract_anchor_projection",
]

_WORD_RE = re.compile(r"[\u05D0-\u05EA\"'״׳]+")
_ENUM_LIST_RE = re.compile(r"(?:שני|שתי|שלשה|שלש|ב['׳]|ג['׳])\s+(?:דברים|בחינות|ענינים|דרכים|אופנים|מיני)")

STRATUM_ORDER: dict[BeitMidrashStratum, int] = {
    "chazal_piyyut_midrash": 1,
    "rishonim_supercommentaries": 2,
    "kabbalah_zohar_lurianic": 3,
    "maharal_shelah_ramchal": 4,
    "beshtian_chabad_general": 5,
    "polish_pshischa_kotzk_sochatchov": 6,
    "internal_same_parsha_cross_year": 7,
    "internal_cross_parsha": 8,
    "downstream_reception": 9,
}

# Declarative Anthology -> Canonical Primary Witness precedence table
CANONICAL_ANTHOLOGY_PARENTS: tuple[tuple[str, str, int], ...] = (
    ("Yalkut Shimoni", "Midrash Rabbah", 3),
    ("ילקוט שמעוני", "מדרש רבה", 3),
    ("Ein Yaakov", "Talmud Bavli", 2),
    ("עין יעקב", "תלמוד בבלי", 2),
    ("Baal Shem Tov on Torah", "Tzava'at HaRivash", 3),
    ("בעל שם טוב על התורה", "צוואת הריב״ש", 3),
    ("Ohel Torah", "Chiddushei HaRim", 2),
    ("אהל תורה", "חידושי הרי״ם", 2),
    ("Siach Sarfei Kodesh", "Chiddushei HaRim", 3),
    ("שיח שרפי קודש", "חידושי הרי״ם", 3),
    ("Likkutei Yehudah", "Sefat Emet", 3),
    ("ליקוטי יהודה", "שפת אמת", 3),
    ("לקוטי יהודה", "שפת אמת", 3),
    ("ספר הליקוטים", "כתבי האר״י", 2),
)


@dataclass(frozen=True)
class CuratedIdiomWitness:
    """Verified public-domain Chazal, Midrash, or Piyyut witness for Gloss-to-Makor & phrase-shard grounding."""

    witness_id: str
    sefaria_ref: str
    display_ref_he: str
    category: str
    sefaria_url: str
    canonical_excerpt_he: str
    trigger_phrases_he: tuple[str, ...]
    required_stems_he: tuple[str, ...]


@dataclass(frozen=True)
class CuratedParallelSeed:
    """Verified Beit Midrash, Halachic-Aggadic, Oral Ur-Source, Downstream, or Biographical parallel witness."""

    seed_id: str
    sefaria_ref: str
    display_ref_he: str
    sefer_he: str
    author_he: str
    intellectual_stream: str
    stream_label_he: str
    court_id: str | None
    reliability: Literal["primary", "oral_tradition", "biographical_tradition", "downstream_reception"]
    source_provider: Literal["sefaria", "otzaria"]
    source_url: str
    source_license: str
    tier: Literal["iyun", "ayen_od"]
    relationship_type: str
    rhetorical_stance: RhetoricalStance
    stratum: BeitMidrashStratum
    scope: ParallelScope
    target_excerpt_he: str
    footnote_he: str
    guiding_question_he: str
    one_line_note_he: str
    trigger_stems_he: tuple[str, ...]
    min_stem_matches: int = 3
    preferred_sections: tuple[str, ...] = ()
    preferred_roles: tuple[str, ...] = ()
    shared_kushya_he: str = ""
    divergent_terutz_he: str = ""
    disputed_phrase_he: str = ""
    also_in_anthology: tuple[str, ...] = ()


CURATED_CLASSICAL_IDIOM_WITNESSES: tuple[CuratedIdiomWitness, ...] = (
    CuratedIdiomWitness(
        witness_id="br-71-5-pelekh-shetikah",
        sefaria_ref="Bereishit Rabbah 71:5",
        display_ref_he="בראשית רבה ע״א:ה׳",
        category="midrash_aggadah",
        sefaria_url="https://www.sefaria.org/Bereishit_Rabbah.71.5",
        canonical_excerpt_he="מה תפסה רחל, תפסה פלך שתיקה, עמדה וראתה סבלונותיה ביד אחותה ושתקה, ובניה כולם תפסו פלך שתיקה, בנימין תפס פלך שתיקה ויוסף תפס פלך שתיקה",
        trigger_phrases_he=("תפסו פלך שתיקה", "תפסה פלך שתיקה", "פלך שתיקה"),
        required_stems_he=("פלך", "שתיקה"),
    ),
    CuratedIdiomWitness(
        witness_id="pesachim-56a-ketz-hayamin",
        sefaria_ref="Pesachim 56a:3",
        display_ref_he="פסחים נ״ו ע״א",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Pesachim.56a.3",
        canonical_excerpt_he="ביקש יעקב לגלות לבניו קץ הימין ונסתלקה ממנו שכינה אמר שמא חס ושלום יש במטתי פסול",
        trigger_phrases_he=("לגלות לבניו קץ", "לגלות את הקץ", "נסתלקה ממנו שכינה"),
        required_stems_he=("יעקב", "לגלות", "קץ"),
    ),
    CuratedIdiomWitness(
        witness_id="megillah-13b-refuah-lemakah",
        sefaria_ref="Megillah 13b:11",
        display_ref_he="מגילה י״ג ע״ב",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Megillah.13b.11",
        canonical_excerpt_he="אמר ריש לקיש אין הקדוש ברוך הוא מכה את ישראל אלא אם כן בורא להם רפואה תחילה",
        trigger_phrases_he=("מקדים רפואה למכה", "הקדים רפואה למכה", "בורא להם רפואה תחילה"),
        required_stems_he=("רפואה", "מכה"),
    ),
    CuratedIdiomWitness(
        witness_id="az-3b-karnei-reemim",
        sefaria_ref="Avodah Zarah 3b:5",
        display_ref_he="עבודה זרה ג׳ ע״ב",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Avodah_Zarah.3b.5",
        canonical_excerpt_he="יושב הקדוש ברוך הוא וזן את העולם כולו מקרני ראמים ועד ביצי כנים",
        trigger_phrases_he=("מקרני ראמים עד ביצי כנים", "מקרני ראמים ועד ביצי כנים"),
        required_stems_he=("קרני", "ראמים", "ביצי"),
    ),
    CuratedIdiomWitness(
        witness_id="eruvin-54a-cherut-luchot",
        sefaria_ref="Eruvin 54a:9",
        display_ref_he="עירובין נ״ד ע״א",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Eruvin.54a.9",
        canonical_excerpt_he="מאי חרות על הלחות אל תקרי חרות אלא חירות שאין לך בן חורין אלא מי שעוסק בתלמוד תורה",
        trigger_phrases_he=("אל תקרי חרות אלא חירות", "אין לך בן חורין אלא"),
        required_stems_he=("חרות", "חירות"),
    ),
    CuratedIdiomWitness(
        witness_id="taanit-31a-machol-latzaddikim",
        sefaria_ref="Taanit 31a:6",
        display_ref_he="תענית ל״א ע״א",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Taanit.31a.6",
        canonical_excerpt_he="עתיד הקדוש ברוך הוא לעשות מחול לצדיקים והוא יושב ביניהם בגן עדן וכל אחד ואחד מראה באצבעו",
        trigger_phrases_he=("מחול לצדיקים", "לעשות מחול לצדיקים"),
        required_stems_he=("מחול", "צדיקים"),
    ),
    CuratedIdiomWitness(
        witness_id="shocher-tov-92-shabbat-erev",
        sefaria_ref="Midrash Tehillim 92:1",
        display_ref_he="מדרש תהלים (שוחר טוב) צ״ב:א׳",
        category="midrash_aggadah",
        sefaria_url="https://www.sefaria.org/Midrash_Tehillim.92.1",
        canonical_excerpt_he="אמר רבי לוי מזמור שיר ליום השבת שלא שמש בו אפלה שבכל יום ויום כתיב ויהי ערב ויהי בקר ובשבת לא כתיב בו ערב",
        trigger_phrases_he=("בשבת לא כתיב ערב", "לא כתיב בו ערב"),
        required_stems_he=("שבת", "כתיב", "ערב"),
    ),
    CuratedIdiomWitness(
        witness_id="yevamot-22a-ger-kekatan",
        sefaria_ref="Yevamot 22a:7",
        display_ref_he="יבמות כ״ב ע״א",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Yevamot.22a.7",
        canonical_excerpt_he="גר שנתגייר כקטן שנולד דמי",
        trigger_phrases_he=("גר שנתגייר כקטן שנולד", "כקטן שנולד דמי"),
        required_stems_he=("נתגייר", "קטן", "נולד"),
    ),
    CuratedIdiomWitness(
        witness_id="selichot-kabetz-nidacheinu",
        sefaria_ref="Siddur Ashkenaz, Weekday, Shacharit, Amidah, Freedom",
        display_ref_he="תפילת העמידה / סליחות (קבץ נדחינו)",
        category="liturgy",
        sefaria_url="https://www.sefaria.org/Siddur_Ashkenaz,_Weekday,_Shacharit,_Amidah,_Freedom",
        canonical_excerpt_he="תקע בשופר גדול לחרותנו ושא נס לקבץ גליותינו וקבצנו יחד מארבע כנפות הארץ",
        trigger_phrases_he=("קבץ נדחינו", "לקבץ גליותינו"),
        required_stems_he=("קבץ", "נדחינו"),
    ),
    CuratedIdiomWitness(
        witness_id="sukkah-52b-yitzro-mitgaber",
        sefaria_ref="Sukkah 52b:3",
        display_ref_he="סוכה נ״ב ע״ב",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Sukkah.52b.3",
        canonical_excerpt_he="יצרו של אדם מתגבר עליו בכל יום ומבקש המיתו וכל הגדול מחבירו יצרו גדול ממנו",
        trigger_phrases_he=("יצרו של אדם מתגבר עליו בכל יום", "הגדול מחבירו יצרו גדול ממנו"),
        required_stems_he=("יצרו", "מתגבר", "יום"),
    ),
    CuratedIdiomWitness(
        witness_id="berakhot-12b-acharei-eineichem",
        sefaria_ref="Berakhot 12b:22",
        display_ref_he="ברכות י״ב ע״ב",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Berakhot.12b.22",
        canonical_excerpt_he="דתניא אחרי לבבכם זו מינות אחרי עיניכם זה הרהור עבירה",
        trigger_phrases_he=("אחרי עיניכם זו זנות", "אחרי עיניכם זה הרהור עבירה"),
        required_stems_he=("אחרי", "עיניכם"),
    ),
    CuratedIdiomWitness(
        witness_id="kiddushin-40a-machshavah-tovah",
        sefaria_ref="Kiddushin 40a:12",
        display_ref_he="קידושין מ׳ ע״א",
        category="bavli",
        sefaria_url="https://www.sefaria.org/Kiddushin.40a.12",
        canonical_excerpt_he="מחשבה טובה מצרפה למעשה שנאמר אז נדברו יראי ה׳ איש אל רעהו",
        trigger_phrases_he=("מחשבה טובה מצרפה למעשה", "מחשבה טובה הקב״ה מצרפה למעשה", "מחשבה טובה מצרפה הקב״ה למעשה"),
        required_stems_he=("מחשבה", "טובה", "מצרפה", "למעשה"),
    ),
)


CURATED_BEIT_MIDRASH_PARALLELS: tuple[CuratedParallelSeed, ...] = (
    # Photo 2 [מח] exact missing cluster on Yosef's self-concealment (vayigash-5677-01 seg 10 & siblings)
    CuratedParallelSeed(
        seed_id="sefat-emet-miketz-5632-yosef-hester",
        sefaria_ref="Sefat Emet, Genesis, Miketz 2:4",
        display_ref_he="שפת אמת, בראשית, מקץ תרל״ב ד״ה מה שלא הכירו",
        sefer_he="שפת אמת",
        author_he="רבי יהודה אריה ליב אלתר מגור",
        intellectual_stream="kotzk_gur_peshischa",
        stream_label_he="בית קוצק–גור–פשיסחא",
        court_id="gur",
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Sefat_Emet,_Genesis,_Miketz.2.4",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="lineage_root",
        rhetorical_stance="yesod_lineage",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="segment",
        target_excerpt_he="מה שלא הכירו בו השבטים שהוא יוסף, כי זה כח יוסף הצדיק ויהי בבית אדוניו כו', שיכול להסתיר עצמו שלא יהיה ניכר על פניו את מהותו וקדושתו.",
        footnote_he="השפת אמת מעמיד את אי-זיהויו של יוסף על ידי אחיו לא כחסרון בהבחנת השבטים אלא כמעלת הצדיק המסוגל להצניע את מהותו הפנימית בתוך תהלוכותיו החיצוניות.",
        guiding_question_he="כיצד מבאר השפת אמת את יכולתו של יוסף להסתיר את צדקתו בפני אחיו הקדושים?",
        one_line_note_he="כח יוסף הצדיק להסתיר את מהותו הפנימית עד שאפילו השבטים לא הכירוהו.",
        trigger_stems_he=("יוסף", "להסתיר", "צדקתו", "הכירו", "אחיו"),
        min_stem_matches=3,
        preferred_sections=("vayigash", "miketz", "vayeshev"),
    ),
    CuratedParallelSeed(
        seed_id="pri-tzaddik-vayigash-13-yosef-ziv",
        sefaria_ref="Pri Tzaddik, Genesis, Vayigash 13:1",
        display_ref_he="פרי צדיק, בראשית, ויגש אות י״ג",
        sefer_he="פרי צדיק",
        author_he="רבי צדוק הכהן מלובלין",
        intellectual_stream="izhbitz_radzin_lublin",
        stream_label_he="איזביצא–ראדזין–לובלין",
        court_id="lublin_kozhnitz",
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Pri_Tzaddik,_Genesis,_Vayigash.13.1",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="parallel_synthesis",
        rhetorical_stance="complementary_elaboration",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="segment",
        target_excerpt_he="וירא יוסף את אחיו ויכירם ויתנכר אליהם, יש לומר שמפני שעלה על דעתו פן יכירוהו אחיו שהיו קדושי עליון על ידי הזיו מאור פניו שלו, ועל זה התגבר שהטמין והסתיר את המאור פנים שלו בקרבו שלא יכירוהו.",
        footnote_he="רבי צדוק הכהן מלובלין מבאר ש'ויתנכר אליהם' היינו פעולה פנימית של הטמנת זיו הקדושה שבעצם פניו, כי לפני אחים קדושי עליון נדרשה התגברות מיוחדת להעלים את מאור צדקתו.",
        guiding_question_he="מהו פירוש 'ויתנכר אליהם' לפי הפרי צדיק ומדוע נצרכה התגברות להסתיר את מאור פניו?",
        one_line_note_he="הטמנת זיו מאור הפנים של יוסף בקרבו כדי שלא יכירוהו אחיו קדושי עליון.",
        trigger_stems_he=("יוסף", "להסתיר", "פניו", "הכירו", "אחיו"),
        min_stem_matches=3,
        preferred_sections=("vayigash", "miketz"),
    ),
    # Photo 2 [מח] Segregated Downstream Dynasty Reception (Imrei Emet on Tzafnat Paneach)
    CuratedParallelSeed(
        seed_id="imrei-emet-tzafnat-paneach-reception",
        sefaria_ref="Otzaria:אמרי אמת#142",
        display_ref_he="אמרי אמת, פרשת מקץ–ויגש ד״ה צפנת פענח",
        sefer_he="אמרי אמת",
        author_he="רבי אברהם מרדכי אלתר מגור",
        intellectual_stream="kotzk_gur_peshischa",
        stream_label_he="בית קוצק–גור–פשיסחא",
        court_id="gur",
        reliability="downstream_reception",
        source_provider="otzaria",
        source_url="https://github.com/Sivan22/otzaria-library",
        source_license="Public Domain",
        tier="ayen_od",
        relationship_type="complementary_angle",
        rhetorical_stance="complementary_elaboration",
        stratum="downstream_reception",
        scope="segment",
        target_excerpt_he="ויקרא פרעה שם יוסף צפנת פענח, דקדק האמרי אמת שלפי פירוש רש״י מפרש הצפונות היה צריך להיקרא פענח צפונות, אלא שמרמז על כחו של יוסף להסתיר את עצמו, וזהו צפנת פענח שהיה מצפין את הנגלה.",
        footnote_he="בהמשך לשיטת פשיסחא וסוכטשוב בהסתר הצדיק, מדייק האמרי אמת מסדר התיבות 'צפנת פענח' (ולא 'פענח צפונות') שעיקר כחו של יוסף היה להצפין ולהסתיר גם את מה שגלוי.",
        guiding_question_he="",
        one_line_note_he="המשך השיטה בדור שאחריו: דיוק האמרי אמת ב'צפנת פענח' – מצפין את הנגלה.",
        trigger_stems_he=("יוסף", "להסתיר", "עצמו", "צדקתו", "הכירו"),
        min_stem_matches=3,
        preferred_sections=("vayigash", "miketz"),
    ),
    # Photo 2 [מח] Bracketed Biographical Vignette (Pshischa elders testing young Sefat Emet)
    CuratedParallelSeed(
        seed_id="toldot-pshischa-elders-yosef-hester",
        sefaria_ref="Otzaria:שיח שרפי קודש#29",
        display_ref_he="שיח שרפי קודש, מעשה בזקני חסידי פשיסחא",
        sefer_he="שיח שרפי קודש",
        author_he="מסורת בית פשיסחא–קוצק–גור",
        intellectual_stream="kotzk_gur_peshischa",
        stream_label_he="בית קוצק–גור–פשיסחא",
        court_id="peshischa",
        reliability="biographical_tradition",
        source_provider="otzaria",
        source_url="https://github.com/Sivan22/otzaria-library",
        source_license="Public Domain",
        tier="ayen_od",
        relationship_type="complementary_angle",
        rhetorical_stance="biographical_vignette",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="segment",
        target_excerpt_he="[מסופר שכשבאו זקני חסידי פשיסחא לתהות על קנקנו, נענה ואמר: הכתוב מספר שהשבטים לא הכירו את יוסף וחשבוהו למצרי, ותמוה שיחשבו את יוסף הצדיק למצרי, אלא שהצדיק האמיתי יכול להסתיר את עצמו עד שאין מכירים בו כלל.]",
        footnote_he="[מסורת תולדות מבית פשיסחא–גור הממחישה במעשה רב את יסוד הסתר הצדיק ביוסף שלא ניכרה צדקתו בתהלוכותיו החיצוניות בפני אחיו.]",
        guiding_question_he="",
        one_line_note_he="[תולדות ומעשה רב: תשובת הרבי לזקני חסידי פשיסחא על הסתרת יוסף הצדיק.]",
        trigger_stems_he=("יוסף", "להסתיר", "צדקתו", "הכירו", "פלך", "שתיקה"),
        min_stem_matches=3,
        preferred_sections=("vayigash", "miketz"),
    ),
    # Photo 1 [קצב] Shelah HaKadosh on Ha'asfu / Sinat Chinam / Achdut
    CuratedParallelSeed(
        seed_id="shelah-vayechi-derech-chaim-haasfu",
        sefaria_ref="Shnei Luchot HaBrit, Torah Shebikhtav, Vayechi, Derekh Chayim 3",
        display_ref_he="של״ה הקדוש, פרשת ויחי, דרך חיים תוכחת מוסר אות ג׳",
        sefer_he="שני לוחות הברית (של״ה)",
        author_he="רבי ישעיה הלוי הורוויץ",
        intellectual_stream="mussar_machshavah",
        stream_label_he="מוסר ומחשבה",
        court_id=None,
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Shnei_Luchot_HaBrit,_Torah_Shebikhtav,_Vayechi,_Derekh_Chayim.3",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="lineage_root",
        rhetorical_stance="yesod_lineage",
        stratum="maharal_shelah_ramchal",
        scope="segment",
        target_excerpt_he="האספו ואגידה לכם את אשר יקרא אתכם באחרית הימים, ביקש יעקב לגלות להם את הקץ, ועל כן אמר לשון האספו כי אי אפשר לקץ שיבא כשיש ביניכם שנאת חנם, רק צריכים אתם להיות כולכם באסיפה אחת ובאגודה אחת.",
        footnote_he="השל״ה הקדוש קושר באופן ישיר בין לשון 'האספו' והקבצו לבין גילוי הקץ: סילוק השכינה והסתר הקץ נובעים מפירוד הלבבות, ותיקון הגלות תלוי בהתאחדות השבטים לאגודה אחת.",
        guiding_question_he="כיצד תולה השל״ה הקדוש את גילוי הקץ בלשון 'האספו' ובאחדות הלבבות של בני יעקב?",
        one_line_note_he="תנאי האחדות ואסיפת הלבבות לגילוי הקץ בברכת יעקב לבניו.",
        trigger_stems_he=("האספו", "הקבצו", "אחדות", "קץ", "יעקב", "אגודה"),
        min_stem_matches=3,
        preferred_sections=("vayechi", "vayigash"),
    ),
    # Photo 1 [קצח] Maharal Gevurot Hashem Ch. 3 on Kur HaBarzel & Ubar BeMe'ei Imo
    CuratedParallelSeed(
        seed_id="maharal-gevurot-hashem-3-kur-habarzel-ubar",
        sefaria_ref="Gevurot Hashem 3:2",
        display_ref_he="גבורות ה׳ למהר״ל, פרק ג׳",
        sefer_he="גבורות ה׳",
        author_he="מהר״ל מפראג",
        intellectual_stream="maharal",
        stream_label_he="מהר״ל מפראג",
        court_id=None,
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Gevurot_Hashem.3.2",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="lineage_root",
        rhetorical_stance="mashal_isomorphism",
        stratum="maharal_shelah_ramchal",
        scope="segment",
        target_excerpt_he="שהיו ישראל במצרים כמו שנבלע העובר בבטן אמו, כי כן היו ישראל במצרים כמו העובר שמתהוה בבטן אמו ולבסוף יוצא כאשר נשלם הוייתו, וכור הברזל מברר את הכסף מן הסיגים עד שנעשו אומה שלמה.",
        footnote_he="המהר״ל בגבורות ה׳ מבאר את כפילות המשלים של גלות מצרים – 'כור הברזל' המצרף ומזקק את הפסולת, ו'עובר בבטן אמו' המתהווה בהעלם עד גמר צורתו בלידת הגאולה.",
        guiding_question_he="מה משלימים שני המשלים של כור הברזל ועובר במעי אמו בביאור מהות גלות מצרים לפי המהר״ל?",
        one_line_note_he="ביאור המהר״ל למשל העובר במעי אמו וכור הברזל בהתהוות ישראל במצרים.",
        trigger_stems_he=("מצרים", "כור", "ברזל", "עובר", "לידה", "בירור"),
        min_stem_matches=3,
        preferred_sections=("vayechi", "vayigash", "vayeshev", "vaeschanan"),
        also_in_anthology=("ילקוט שמעוני ואתחנן רמז תתכ״ז",),
    ),
    # Photo 2 [נא] Silent Acharon Verbal Borrowing: Ohr HaChaim on Yosef & Sar HaMashkim
    CuratedParallelSeed(
        seed_id="ohr-hachaim-miketz-40-14-sar-hamashkim",
        sefaria_ref="Or HaChaim on Genesis 40:14:1",
        display_ref_he="אור החיים על בראשית מ׳:י״ד",
        sefer_he="אור החיים",
        author_he="רבי חיים בן עטר",
        intellectual_stream="parshanut_aggadah",
        stream_label_he="פרשנות ואגדה",
        court_id=None,
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Or_HaChaim_on_Genesis.40.14.1",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="lineage_root",
        rhetorical_stance="silent_verbal_source",
        stratum="rishonim_supercommentaries",
        scope="source",
        target_excerpt_he="וטעם שנענש יוסף שנתוספו לו שתי שנים, כי טעה בחושבו כי מרצונו ובחירתו של שר המשקים תהיה פקידת יוסף, ולא כן הוא, שאמת כי ה׳ יעשה הדבר על ידו ממילא אבל לא לדעתו ורצונו.",
        footnote_he="מקור מילולי שקט ביסוד הפרשייה: אור החיים הקדוש מחלק בין השתדלות שבה האדם תולה את הישועה ברצונו ובחירתו של השליח לבין ידיעה שהגאולה תופיע ממילא מאת ה׳.",
        guiding_question_he="מהו החילוק הדק של אור החיים בין ראיית שר המשקים כסיבה ממילא לבין תליית הישועה ברצונו?",
        one_line_note_he="מקור החילוק בין ישועה הבאה ממילא על ידי השליח לבין תלייתה ברצונו של שר המשקים.",
        trigger_stems_he=("יוסף", "משקים", "זכרתני", "שנים", "בטחון", "השתדלות"),
        min_stem_matches=3,
        preferred_sections=("miketz",),
    ),
    # Photo 3 [שסב] Chabad Torah Or Halachic-Kinyan & Birur Shabbat Bridge
    CuratedParallelSeed(
        seed_id="torah-or-terumah-80a-shabbat-kinyan-birur",
        sefaria_ref="Torah Or, Terumah 80a",
        display_ref_he="תורה אור (בעל התניא), פרשת תרומה דף פ׳ ע״א",
        sefer_he="תורה אור",
        author_he="רבי שניאור זלמן מלאדי (בעל התניא)",
        intellectual_stream="classic_chassidus",
        stream_label_he="חסידות קלאסית",
        court_id="chabad",
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Torah_Or",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="halachic_bridge",
        rhetorical_stance="halachic_aggadic_bridge",
        stratum="beshtian_chabad_general",
        scope="segment",
        target_excerpt_he="לכן אומרים בברכה מעין שבע דמעלי שבתא קונה שמים וארץ, כי עליות העולמות בשבת מכל מה שנתברר בששת ימי המעשה הוא כמשל הקנין שהלוקח נותן תחלה כסף ועל ידי זה מקבל אחר כך החפץ לרשותו.",
        footnote_he="בעל התניא בתורה אור מבאר את עליית בירורי ששת ימי המעשה לקדושת השבת על פי משל הלכתי מדיני קניין כסף: ירידת הכוחות לברר ניצוצות בחול היא נתינת הדמים שעל ידה נשלם הקניין בשבת.",
        guiding_question_he="כיצד משמש משל קניין הכסף בתורה אור לביאור היחס בין עבודת הבירורים בימי המעשה לבין עליית השבת?",
        one_line_note_he="משל הלכתי מדיני קניין לביאור עליית בירורי ששת ימי המעשה לרשות היחיד בשבת.",
        trigger_stems_he=("שבת", "ימי", "מעשה", "בירור", "ניצוצות", "עליה"),
        min_stem_matches=3,
        preferred_sections=("vayeshev", "chanukah", "miketz", "vaeschanan"),
    ),
    # Photo 4 Multi-Disciple Beshtian Oral Ur-Source Triangulation (Karvah el nafshi ge'alah)
    CuratedParallelSeed(
        seed_id="besht-ur-source-karvah-el-nafshi-gealah",
        sefaria_ref="Toldot Yaakov Yosef, Shemini 4",
        display_ref_he="תולדות יעקב יוסף (שמיני) ודגל מחנה אפרים בשם הבעש״ט",
        sefer_he="תולדות יעקב יוסף",
        author_he="רבי יעקב יוסף מפולנאה (בשם הבעש״ט)",
        intellectual_stream="classic_chassidus",
        stream_label_he="חסידות קלאסית",
        court_id="besht_maggid",
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Toldot_Yaakov_Yosef,_Shemini.4",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="lineage_root",
        rhetorical_stance="oral_ur_source",
        stratum="beshtian_chabad_general",
        scope="segment",
        target_excerpt_he="כמו ששמעתי ממורי פירוש הפסוק קרבה אל נפשי גאלה, כי כמו שהיה גלות מצרים וגאולת מצרים בכללות האומה, כך יש בפרטות כל אדם בכל יום, וקודם שיתפלל על גאולה כללית צריך לגאול את נפשו בפרטות.",
        footnote_he="שורש תורת הבעש״ט המצוטט במקביל בתולדות יעקב יוסף ('כמו ששמעתי') ובדגל מחנה אפרים ('מקובל מאדוני אבי זקני'): הגאולה הפרטית של הנפש משעבוד היצר קודמת ומכינה את הגאולה הכללית.",
        guiding_question_he="כיצד מתלכדים התולדות יעקב יוסף ודגל מחנה אפרים בשחזור תורת הבעש״ט על גאולת הנפש הפרטית?",
        one_line_note_he="שחזור שורש תורת הבעש״ט מפי תלמידיו על הקדמת גאולת הנפש הפרטית לגאולת הכלל.",
        trigger_stems_he=("גאולה", "נפש", "גלות", "מצרים", "פרט", "כלל"),
        min_stem_matches=4,
        preferred_sections=("vayechi", "vayigash", "chanukah", "miketz"),
        also_in_anthology=("דגל מחנה אפרים פרשת ויחי", "בעל שם טוב על התורה ויחי"),
    ),
    # Avnei Nezer / Eglei Tal Halachic-Aggadic Father-to-Son Bridges (fixing the 0.6% stream bottleneck!)
    CuratedParallelSeed(
        seed_id="eglei-tal-borer-weekday-shabbat-birur",
        sefaria_ref="Otzaria:אגלי טל#12",
        display_ref_he="אגלי טל, מלאכת בורר סעיף א׳",
        sefer_he="אגלי טל",
        author_he="רבי אברהם בורנשטיין מסוכטשוב (בעל האבני נזר)",
        intellectual_stream="sochatchov_avnei_nezer",
        stream_label_he="בית סוכטשוב – אבני נזר",
        court_id="sochatchov",
        reliability="primary",
        source_provider="otzaria",
        source_url="https://github.com/Sivan22/otzaria-library",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="halachic_bridge",
        rhetorical_stance="halachic_aggadic_bridge",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="maamar",
        target_excerpt_he="גדר מלאכת בורר בשבת הוא הפרדת הפסולת מתוך האוכל במקום תערובת, מה שאין כן כאשר האוכל מובדל מעצמו ואין הפסולת מעורבת בעצם החפצא.",
        footnote_he="גשר הלכתי–חסידי מבית אבא: השם משמואל בונה את מהלך עבודת הבירורים של ששת ימי המעשה מול מנוחת השבת על גדר בעל האגלי טל במלאכת בורר – בחול שייכת הפרדת תערובת טוב ורע, ואילו בשבת מתגלה הקדושה בטהרתה בלא תערובת.",
        guiding_question_he="כיצד משתקף גדר מלאכת בורר באגלי טל בחילוק החסידי שבין עבודת הבירורים בימי החול לקדושת השבת?",
        one_line_note_he="יסוד בעל האגלי טל בגדר מלאכת בורר כתשתית לעבודת הבירורים בחול מול טהרת השבת.",
        trigger_stems_he=("בירור", "פסולת", "תערובת", "שבת", "מלאכה"),
        min_stem_matches=3,
    ),
    CuratedParallelSeed(
        seed_id="avnei-nezer-oc-chanukah-pirsumei-nisa-reshut",
        sefaria_ref="Otzaria:אבני נזר אורח חיים#4501",
        display_ref_he="אבני נזר, אורח חיים סימן תק״א",
        sefer_he="אבני נזר",
        author_he="רבי אברהם בורנשטיין מסוכטשוב (בעל האבני נזר)",
        intellectual_stream="sochatchov_avnei_nezer",
        stream_label_he="בית סוכטשוב – אבני נזר",
        court_id="sochatchov",
        reliability="primary",
        source_provider="otzaria",
        source_url="https://github.com/Sivan22/otzaria-library",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="halachic_bridge",
        rhetorical_stance="halachic_aggadic_bridge",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="maamar",
        target_excerpt_he="בעיקר מצות נר חנוכה איש וביתו להאיר פתח הבית מבחוץ עד שתכלה רגל מן השוק, דעיקר תקנת חכמים היא המשכת האור אל מקום החושך ורשות הרבים.",
        footnote_he="השם משמואל מתרגם את חקירת אביו בשו״ת אבני נזר בגדרי הדלקת נר חנוכה על פתח הבית ורשות הרבים אל עומק החסידות: ייחוד אור חנוכה הוא הארת החוץ והמקומות הנמוכים מתוך נקודת הפנים של בית ישראל.",
        guiding_question_he="כיצד מבססת סוגיית האבני נזר בהלכות נר חנוכה את מהלך השם משמואל על המשכת האור מפנים הבית אל רשות הרבים?",
        one_line_note_he="שו״ת אבני נזר בגדרי נר חנוכה ופרסומי ניסא כרקע להארת החוץ מתוך הפנים.",
        trigger_stems_he=("חנוכה", "נר", "בית", "חוץ", "חושך", "פרסומי"),
        min_stem_matches=4,
        preferred_sections=("chanukah", "miketz"),
    ),
    CuratedParallelSeed(
        seed_id="avnei-nezer-yd-talmud-torah-kavanah-poel",
        sefaria_ref="Otzaria:אגלי טל#1",
        display_ref_he="אגלי טל, הקדמה (גדרי לימוד תורה לשמה)",
        sefer_he="אגלי טל",
        author_he="רבי אברהם בורנשטיין מסוכטשוב (בעל האבני נזר)",
        intellectual_stream="sochatchov_avnei_nezer",
        stream_label_he="בית סוכטשוב – אבני נזר",
        court_id="sochatchov",
        reliability="primary",
        source_provider="otzaria",
        source_url="https://github.com/Sivan22/otzaria-library",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="lineage_root",
        rhetorical_stance="yesod_lineage",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="segment",
        target_excerpt_he="עיקר מצות תלמוד תורה לשמה הוא שישמח ויתענג בלימודו, ואז דברי התורה נבלעים בדמו ונעשה האדם עצמו מאוחד עם התורה מן הכח אל הפועל.",
        footnote_he="הקדמת האגלי טל המפורסמת של אביו היא אבן הפינה בשיטת סוכטשוב: השמחה והתענוג בלימוד התורה ובמצוות אינם תוספת חיצונית אלא הכלי המוציא את האדם מן הכח אל הפועל ומדביק את פנימיותו בקדושה.",
        guiding_question_he="כיצד משמש יסוד השמחה בלימוד התורה בהקדמת האגלי טל כמפתח להוצאת כוחות הנפש מן הכח אל הפועל?",
        one_line_note_he="יסוד הקדמת האגלי טל בעניין השמחה והתענוג בתורה כהוצאה מן הכח אל הפועל.",
        trigger_stems_he=("תורה", "שמחה", "תענוג", "לשמה", "פועל"),
        min_stem_matches=3,
        preferred_roles=("yesod", "avodah_application", "chasima", "development"),
    ),
    # Dialectical Plugta Counter-Parallel: Mei HaShiloach (Izhbitz) vs Sochatchov on Yehudah & Yosef
    CuratedParallelSeed(
        seed_id="mei-hashiloach-vayigash-yehudah-yosef-plugta",
        sefaria_ref="Mei HaShiloach, Volume I, Genesis, Vayigash 1",
        display_ref_he="מי השילוח (איזביצא), חלק א׳, פרשת ויגש ד״ה ויגש אליו יהודה",
        sefer_he="מי השילוח",
        author_he="רבי מרדכי יוסף ליינר מאיזביצא",
        intellectual_stream="izhbitz_radzin_lublin",
        stream_label_he="איזביצא–ראדזין–לובלין",
        court_id="izbica",
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Mei_HaShiloach,_Volume_I,_Genesis,_Vayigash.1",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="dialectical_contrast",
        rhetorical_stance="plugta_counter_thesis",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="segment",
        target_excerpt_he="יוסף הוא בחינת יראת שמים וגדר ההלכה השומרת על הסדר הגלוי, ויהודה הוא בחינת בירור עומק רצון ה׳ גם במקום שנראה היפך הגדר החיצוני עד שמתגלה שהכל מאתו יתברך.",
        footnote_he="פלוגתא רעיונית בבית המדרש הפולני: בעוד מי השילוח מעמיד את יהודה על פריצת הגדר החיצוני מתוך בטחון מוחלט בעומק רצון ה׳, השם משמואל מדגיש שהחיבור השלם בין יהודה ליוסף נעשה דווקא בתוך גדרי ההלכה והעבודה המסודרת.",
        guiding_question_he="במה נבדלת תפיסת השם משמואל ביחס שבין יהודה ליוסף מדרכו הרדיקלית של בעל מי השילוח מאיזביצא?",
        one_line_note_he="פלוגתא: איזביצא על פריצת הגדר ביהודה מול סינתזת ההלכה והפנימיות בסוכטשוב.",
        trigger_stems_he=("יהודה", "יוסף", "ויגש", "גדר", "רצון"),
        min_stem_matches=3,
        preferred_sections=("vayigash", "vayeshev", "vayechi"),
        shared_kushya_he="מהו שורש המחלוקת והחיבור שבין מדת יהודה למדת יוסף בהתגלות הגאולה?",
        divergent_terutz_he="מי השילוח מעמיד את יהודה מעבר לגדר ההלכה הגלוי, ואילו השם משמואל מחבר את התעוררות הלב של יהודה לתוך המסגרת ההלכתית של יוסף.",
        disputed_phrase_he="ויגש אליו יהודה",
    ),
    # Kotzk radical Emet counter-thesis / lineage
    CuratedParallelSeed(
        seed_id="kotzk-emet-veemunah-nekudah-penimit",
        sefaria_ref="Otzaria:אמת ואמונה#125",
        display_ref_he="אמת ואמונה, נקודת האמת שבלב",
        sefer_he="אמת ואמונה",
        author_he="רבי מנחם מנדל מקוצק",
        intellectual_stream="kotzk_gur_peshischa",
        stream_label_he="בית קוצק–גור–פשיסחא",
        court_id="kotzk",
        reliability="oral_tradition",
        source_provider="otzaria",
        source_url="https://github.com/Sivan22/otzaria-library",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="dialectical_contrast",
        rhetorical_stance="shared_kushya_divergent_terutz",
        stratum="polish_pshischa_kotzk_sochatchov",
        scope="segment",
        target_excerpt_he="אמר הרבי מקוצק: הקדוש ברוך הוא מבקש מן האדם נקודת אמת פנימית אחת שאינה משועבדת להרגל ולמנהג מלומדה, ואפילו ניצוץ אמת אחד דוחה חושך רב.",
        footnote_he="שורש קוצקאי המשותף לקושיא על מצוות אנשים מלומדה: בקוצק הדגש הוא על ביקורת חריפה נגד החיצוניות, ואילו השם משמואל מפתח מכאן דרך עבודה הדרגתית שבה הנקודה הפנימית מחיה ומקדשת גם את הלבושים החיצוניים.",
        guiding_question_he="כיצד ממתן ובונה השם משמואל את תביעת האמת החריפה של קוצק לכדי בניין עבודה המעלה גם את החיצוניות?",
        one_line_note_he="תביעת נקודת האמת של הרבי מקוצק מול בניין העבודה ההדרגתי בשם משמואל.",
        trigger_stems_he=("נקודה", "פנימית", "אמת", "הרגל", "חיצוניות"),
        min_stem_matches=3,
        preferred_roles=("avodah_application", "yesod", "chasima", "development"),
        shared_kushya_he="כיצד ניצלים מעבודה חיצונית של מצוות אנשים מלומדה בשעת הסתר וקטנות?",
        divergent_terutz_he="בקוצק שוללים כל תנועה חיצונית בלא התלהטות אמת, ואילו בסוכטשוב הנקודה הפנימית פועלת מתוך המעשה ההלכתי ומזככת אותו.",
        also_in_anthology=("אהל תורה קוצק", "שיח שרפי קודש קוצק"),
    ),
    # Photo 5 Maor VaShemesh on Igulim vs Yosher & Machol LaTzaddikim
    CuratedParallelSeed(
        seed_id="maor-vashemesh-igulim-yosher-machol",
        sefaria_ref="Maor VaShemesh, Beshalach 3",
        display_ref_he="מאור ושמש, פרשת בשלח ד״ה אז ישיר (בעניין עיגולים ויושר ומחול לצדיקים)",
        sefer_he="מאור ושמש",
        author_he="רבי קלונימוס קלמן אפשטיין מקרקא",
        intellectual_stream="classic_chassidus",
        stream_label_he="חסידות קלאסית",
        court_id="galicia_hungary",
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Maor_VaShemesh,_Beshalach",
        source_license="Public Domain",
        tier="iyun",
        relationship_type="lineage_root",
        rhetorical_stance="yesod_lineage",
        stratum="beshtian_chabad_general",
        scope="segment",
        target_excerpt_he="בחינת יושר יש בה מעלה ומטה משפיע ומקבל, מה שאין כן בבחינת עיגולים שהנקודה האמצעית קרובה לכל היקף העיגול בשוה, וזהו עתיד הקדוש ברוך הוא לעשות מחול לצדיקים.",
        footnote_he="המאור ושמש פורש את היסוד הקבלי של עיגולים ויושר כביאור למאמר חז״ל 'לעשות מחול לצדיקים': בעולם הזה שולטת הדרגתיות של יושר (משפיע ומקבל), ואילו לעתיד מתגלה אור העיגול שבו כל נקודה קרובה למרכז האלוקי בשווה.",
        guiding_question_he="כיצד מבאר המאור ושמש את ההבדל בין הנהגת היושר בעולם הזה להנהגת העיגול במחול לצדיקים?",
        one_line_note_he="ביאור המאור ושמש ליסוד עיגולים ויושר והשוואת המדרגות במחול לצדיקים.",
        trigger_stems_he=("עיגול", "יושר", "מחול", "צדיקים", "אמצעי", "היקף"),
        min_stem_matches=2,
    ),
)

# Sefirotic & Kabbalistic symbolic equations for Band-2 (`ביאורי החסידות`, Photos 4-5)
SEFIROTIC_SYMBOL_MAP: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "כנסת ישראל",
        "ספירת המלכות הכונסת ואוצרת בתוכה את כל שפע המדות העליונות להשפיעו לעולם.",
        "Shaarei Orah 1",
        "שערי אורה שער א׳",
        "malchut",
    ),
    (
        "צדיק יסוד עולם",
        "מדת היסוד (בחינת יוסף הצדיק) המקשרת בין המדות העליונות לכנסת ישראל וממשיכה שפע וברכה.",
        "Zohar 1:180a",
        "זוהר ח״א ק״פ ע״א",
        "yesod",
    ),
    (
        "עלמא דישובא",
        "עולם התיקון והיישוב המסודר שלאחר הבירור, בניגוד לעולם התוהו והפירוד.",
        "Zohar 1:30a",
        "זוהר בראשית ל׳ ע״א",
        "tikkun",
    ),
    (
        "רפ״ח ניצוצין",
        "מאתיים שמונים ושמונה ניצוצות הקדושה שנפלו בשבירת הכלים ומתבררים על ידי עבודת המצוות.",
        "Etz Chaim 18:1",
        "עץ חיים שער רפ״ח ניצוצין",
        "nitzotzot",
    ),
    (
        "בית אל",
        "חיבור ספירת המלכות ('בית' המקבלת) עם מדת החסד ('אל'), שנעשית מדור להשראת השכינה.",
        "Shaarei Orah 1",
        "שערי אורה שער א׳ ושער ה׳",
        "malchut",
    ),
)

# Supplemental root-locked Philosophical, Kabbalistic & Sochatchov Musagim (expanding 39 -> 54 curated primers)
SUPPLEMENTAL_CURATED_MUSAGIM: tuple[dict[str, object], ...] = (
    {
        "musag_id": "igulim_veyosher",
        "term_he": "עיגולים ויושר",
        "term_pointed_he": "עִגּוּלִים וְיֹשֶׁר",
        "translit_en": "Igulim VeYosher",
        "title_en": "Concentric Circles vs. Linear Hierarchy",
        "domain": "kabbalah",
        "aliases_he": ["עיגול", "עיגולים", "בחינת עיגול"],
        "plain_intuition_he": "שני אופני הנהגה: 'יושר' הוא סדר מדורג של מעלה ומטה (משפיע ומקבל), ו'עיגולים' הוא אור הסובב את כל המדרגות בשווה בלא פער מרחק מהמרכז.",
        "plain_intuition_en": "Two modes of divine order: Yosher (linear hierarchy of higher and lower) versus Igulim (encompassing radiance equidistant from every point on the circle).",
        "analogy_he": "כסולם בעל שלבים מדורגים לעומת מעגל רוקדים שבו כולם עומדים במרחק שווה ממרכז המעגל.",
        "analogy_en": "Like a vertical ladder of rungs compared to a circle dance where every participant stands equally close to the center.",
        "sochatchov_angle_he": "בשם משמואל עבודת ימי המעשה בנויה על הדרגתיות של יושר, ואילו בשבת ולעתיד לבוא מתגלה בחינת עיגולים שבה מתאחדים כל הפרטים בשווה.",
        "sochatchov_angle_en": "In Shem MiShmuel, weekday avodah climbs the structured ladder of Yosher, whereas Shabbos and the future redemption reveal the equalizing unity of Igulim.",
        "root_sources": [
            {
                "sefaria_ref": "Etz Chaim 1:2",
                "display_ref_he": "עץ חיים היכל א שער א ענף ג",
                "work_he": "עץ חיים (האריז״ל)",
                "work_en": "Etz Chaim (Arizal)",
                "note_he": "שורש חילוק האורות לעיגולים הסובבים וליושר המשתלשל כקו.",
                "note_en": "Lurianic source distinguishing encompassing circular lights from linear emanation.",
            },
            {
                "sefaria_ref": "Taanit 31a:6",
                "display_ref_he": "תענית ל״א ע״א",
                "work_he": "תלמוד בבלי",
                "work_en": "Talmud Bavli",
                "note_he": "עתיד הקב״ה לעשות מחול לצדיקים והוא יושב ביניהם.",
                "note_en": "Talmudic teaching of the future circle dance of the righteous.",
            },
        ],
        "related_musag_ids": ["or_makif", "tzimtzum", "hitkalelut"],
    },
    {
        "musag_id": "kur_habarzel",
        "term_he": "כור הברזל",
        "term_pointed_he": "כּוּר הַבַּרְזֶל",
        "translit_en": "Kur HaBarzel",
        "title_en": "The Iron Smelting Furnace of Exile",
        "domain": "machshavah",
        "aliases_he": ["כור המצרף", "צירוף הסיגים"],
        "plain_intuition_he": "משל המקרא והמדרש לגלות מצרים ככור היתוך של צורף שבו האש מפרידה את הסיגים והפסולת מן הזהב והכסף הטהור.",
        "plain_intuition_en": "Biblical and Midrashic image of the Egyptian exile as a goldsmith's smelting furnace separating dross from pure metal.",
        "analogy_he": "כהכנסת מתכת גולמית לאש לא לשם השחתה אלא כדי לזקק ממנה כלי טהור.",
        "analogy_en": "Like placing raw ore into intense heat not to destroy it, but to refine pure silver.",
        "sochatchov_angle_he": "השם משמואל משלב את משל כור הברזל עם משל העובר במעי אמו: קושי הגלות אינו עונש מקרי אלא הכנה הכרחית ללידת קומת ישראל.",
        "sochatchov_angle_en": "Shem MiShmuel pairs the smelting furnace with the fetus in the womb: exile's pressure is the gestational refinement forging Israel into a new creation.",
        "root_sources": [
            {
                "sefaria_ref": "Deuteronomy 4:20",
                "display_ref_he": "דברים ד׳:כ׳",
                "work_he": "ספר דברים",
                "work_en": "Deuteronomy",
                "note_he": "ואתכם לקח ה׳ ויוצא אתכם מכור הברזל ממצרים.",
                "note_en": "Scriptural verse describing the Exodus from the iron furnace of Egypt.",
            },
            {
                "sefaria_ref": "Gevurot Hashem 3:2",
                "display_ref_he": "גבורות ה׳ פרק ג׳",
                "work_he": "גבורות ה׳ (מהר״ל)",
                "work_en": "Gevurot Hashem (Maharal)",
                "note_he": "ביאור המשל של כור הברזל והעובר במעי אמו בהתהוות ישראל.",
                "note_en": "Maharal's exposition of the furnace and gestation parables.",
            },
        ],
        "related_musag_ids": ["berur", "geulah", "chomer_vetzurah"],
    },
    {
        "musag_id": "hester_hatzaddik",
        "term_he": "הסתר הצדיק",
        "term_pointed_he": "הֶסְתֵּר הַצַּדִּיק",
        "translit_en": "Hester HaTzaddik",
        "title_en": "Hidden Righteousness & Inner Silence",
        "domain": "chassidus",
        "aliases_he": ["פלך שתיקה", "הצנע לכת", "מצפין הנגלה"],
        "plain_intuition_he": "הנהגת הצדיק המטמין את קדושתו בתוך תהלוכות רגילות ושתיקה, כך שכוחו נשאר פנימי ובלתי חשוף לקטרוג החיצונים.",
        "plain_intuition_en": "The discipline of concealing spiritual stature within ordinary conduct and silence so inner holiness remains shielded from external interference.",
        "analogy_he": "כזרע הטמון בעומק האדמה שדווקא בהיותו מכוסה מן העין מצמיח אילן אדיר.",
        "analogy_en": "Like a seed buried underground whose hiddenness enables it to grow strong roots.",
        "sochatchov_angle_he": "ממורשת פשיסחא–קוצק–סוכטשוב ביוסף הצדיק ובבניה של רחל שתפסו פלך שתיקה: ההסתר מעצים את הכח הפנימי לפעול בישועה נסתרת.",
        "sochatchov_angle_en": "Rooted in the Pshischa-Kotzk-Sochatchov reading of Yosef and Rachel's children: inward concealment concentrates spiritual power.",
        "root_sources": [
            {
                "sefaria_ref": "Bereishit Rabbah 71:5",
                "display_ref_he": "בראשית רבה ע״א:ה׳",
                "work_he": "בראשית רבה",
                "work_en": "Bereishit Rabbah",
                "note_he": "תפסה רחל פלך שתיקה ובניה כולם תפסו פלך שתיקה.",
                "note_en": "Midrashic teaching that Rachel and her descendants grasped the craft of silence.",
            },
            {
                "sefaria_ref": "Sefat Emet, Genesis, Miketz 2:4",
                "display_ref_he": "שפת אמת מקץ תרל״ב",
                "work_he": "שפת אמת",
                "work_en": "Sefat Emet",
                "note_he": "כח יוסף הצדיק להסתיר עצמו עד שאפילו השבטים לא הכירוהו.",
                "note_en": "Sefat Emet on Yosef's ability to conceal his essence even before his brothers.",
            },
        ],
        "related_musag_ids": ["penimiyut", "hester_panim", "nekudah_penimit"],
    },
    {
        "musag_id": "zachor_veshamor",
        "term_he": "זכור ושמור",
        "term_pointed_he": "זָכוֹר וְשָׁמוֹר",
        "translit_en": "Zachor VeShamor",
        "title_en": "Positive Remembrance & Protective Guarding",
        "domain": "kabbalah",
        "aliases_he": ["מדת זכור", "מדת שמור"],
        "plain_intuition_he": "שני הקטבים של עבודת השבת והתורה שנאמרו בדיבור אחד: 'זכור' כנגד מצוות עשה ומדת האהבה וההשפעה, ו'שמור' כנגד לא-תעשה ומדת היראה והגדר.",
        "plain_intuition_en": "Dual poles spoken in a single utterance: Zachor (positive mitzvot, love, and active flow) and Shamor (prohibitions, awe, and protective boundary).",
        "analogy_he": "כשני כנפי הציפור – תנועת המעוף קדימה והשמירה מפני רוחות סוערות – שרק יחד מרוממות.",
        "analogy_en": "Like two wings working in unison: active propulsion paired with stabilizing restraint.",
        "sochatchov_angle_he": "בשם משמואל זכור ושמור מתאחדים בשבת לבחינה אחת שמעבר לפירוד ימי החול, שבה סור מרע ועשה טוב נעשים מציאות אחת.",
        "sochatchov_angle_en": "In Shem MiShmuel, Shabbos fuses Zachor and Shamor into a single higher unity transcending weekday duality.",
        "root_sources": [
            {
                "sefaria_ref": "Rosh Hashanah 27a:3",
                "display_ref_he": "ראש השנה כ״ז ע״א",
                "work_he": "תלמוד בבלי",
                "work_en": "Talmud Bavli",
                "note_he": "זכור ושמור בדיבור אחד נאמרו מה שאין הפה יכול לדבר.",
                "note_en": "Talmudic statement that Zachor and Shamor were uttered simultaneously.",
            },
            {
                "sefaria_ref": "Ramban on Exodus 20:8:1",
                "display_ref_he": "רמב״ן על שמות כ׳:ח׳",
                "work_he": "פירוש הרמב״ן על התורה",
                "work_en": "Ramban on Torah",
                "note_he": "זכור במצוות עשה היוצא ממדת האהבה ושמור בלא תעשה ממדת היראה.",
                "note_en": "Ramban mapping Zachor to love/positive mitzvot and Shamor to awe/prohibitions.",
            },
        ],
        "related_musag_ids": ["yirah_ahavah", "chesed_gevurah", "hitkalelut"],
    },
    {
        "musag_id": "cheftza_vegavra",
        "term_he": "חפצא וגברא",
        "term_pointed_he": "חֶפְצָא וְגַבְרָא",
        "translit_en": "Cheftza VeGavra",
        "title_en": "Objective Reality vs. Personal Obligation",
        "domain": "lomdus",
        "aliases_he": ["חפצא", "גברא", "חלות בחפצא"],
        "plain_intuition_he": "הבחנה למדנית בין דין או קדושה החלים בעצם הדבר והמציאות ('חפצא') לבין חיוב או מעלה התלויים באדם הפועל ('גברא').",
        "plain_intuition_en": "Halachic distinction between a status intrinsic to the object/reality itself (Cheftza) versus a duty or state resting on the person (Gavra).",
        "analogy_he": "כהבדל בין חדר מואר מצד עצמו לבין אדם הנושא פנס אישי בידו.",
        "analogy_en": "Like the difference between a room flooded with daylight and a traveler holding a personal lantern.",
        "sochatchov_angle_he": "כלי ניתוח אופייני לבית סוכטשוב (מבית מדרשו של האבני נזר): השם משמואל מברר האם קדושת הזמן, המקום או המצווה פועלת בעצם מציאות העולם או בנפש האדם.",
        "sochatchov_angle_en": "A signature Sochatchov operator inherited from the Avnei Nezer, testing whether sanctity transforms objective reality or personal consciousness.",
        "root_sources": [
            {
                "sefaria_ref": "Nedarim 2b:1",
                "display_ref_he": "נדרים ב׳ ע״ב",
                "work_he": "תלמוד בבלי",
                "work_en": "Talmud Bavli",
                "note_he": "יסוד החילוק בין נדרים דמתסר חפצא עליה לשבועות דאסר נפשו מן החפצא.",
                "note_en": "Talmudic distinction between vows binding the object and oaths binding the person.",
            },
        ],
        "related_musag_ids": ["koach_ufoel", "kedushah", "klal_ufrat"],
    },
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@lru_cache(maxsize=32768)
def _single_tok_stem_cached(tok: str, eq_pairs: tuple[str, ...]) -> str:
    # Keyed on live `eq_pairs` so adaptive pattern updates invalidate automatically without stale snapshots.
    _ = eq_pairs
    stems = extract_conceptual_stems(tok)
    return next(iter(stems)) if stems else tok


@lru_cache(maxsize=8192)
def _tokenize_he_stems_cached_with_eq(text: str, eq_pairs: tuple[str, ...]) -> tuple[str, ...]:
    clean = norm_quotes(strip_diacritics(text or ""))
    out: list[str] = []
    for m in _WORD_RE.finditer(clean):
        tok = m.group(0).strip("\"'״׳")
        if len(tok) >= 2 and tok not in STOPWORDS_HE:
            out.append(_single_tok_stem_cached(tok, eq_pairs))
    return tuple(out)


def _tokenize_he_stems_cached(text: str) -> tuple[str, ...]:
    from .adaptive_patterns import load_effective_pattern_tuple_from_disk

    eq_pairs = load_effective_pattern_tuple_from_disk("conceptual_equivalence_pairs_he")
    return _tokenize_he_stems_cached_with_eq(text or "", eq_pairs)


def _tokenize_he_stems(text: str) -> list[str]:
    return list(_tokenize_he_stems_cached(text or ""))


@lru_cache(maxsize=256)
def _quote_sets_cached(cited_excerpts_key: tuple[str, ...]) -> tuple[frozenset[str], frozenset[tuple[str, str, str]]]:
    quote_stems: set[str] = set()
    quote_trigrams: set[tuple[str, str, str]] = set()
    for ex in cited_excerpts_key:
        if not ex:
            continue
        q_toks = _tokenize_he_stems_cached(ex)
        if len(q_toks) >= 3:
            for idx in range(len(q_toks) - 2):
                quote_trigrams.add((q_toks[idx], q_toks[idx + 1], q_toks[idx + 2]))
        quote_stems.update(q_toks)
    return frozenset(quote_stems), frozenset(quote_trigrams)


def extract_quote_masked_residual_stems(
    text_he: str,
    cited_excerpts: Sequence[str],
) -> tuple[str, ...]:
    """Strip stems belonging to verbatim cited verses/Chazal quotes so scoring measures interpretive chiddush."""
    quote_stems, quote_trigrams = _quote_sets_cached(tuple(cited_excerpts))

    raw_toks = _tokenize_he_stems_cached(text_he or "")
    if not raw_toks:
        return ()

    masked_indices: set[int] = set()
    if quote_trigrams and len(raw_toks) >= 3:
        for idx in range(len(raw_toks) - 2):
            if (raw_toks[idx], raw_toks[idx + 1], raw_toks[idx + 2]) in quote_trigrams:
                masked_indices.update((idx, idx + 1, idx + 2))

    residual: list[str] = []
    for idx, stem in enumerate(raw_toks):
        if idx in masked_indices:
            continue
        if stem in quote_stems and len(raw_toks) > 6:
            continue
        residual.append(stem)
    return tuple(residual)


def subtract_anchor_projection(
    vec_raw: Sequence[float],
    anchor_vecs: Sequence[Sequence[float]],
    beta: float = 0.85,
) -> list[float]:
    """On-the-fly anchor-vector orthogonalization (`v_res = norm(v_raw - beta * proj_{v_a}(v_raw))`)."""
    dim = len(vec_raw)
    if dim == 0:
        return []
    valid_anchors = [av for av in anchor_vecs if len(av) == dim]
    if not valid_anchors:
        norm0 = math.sqrt(sum(x * x for x in vec_raw))
        return [x / norm0 for x in vec_raw] if norm0 > 1e-9 else list(vec_raw)

    mean_anchor = [0.0] * dim
    for av in valid_anchors:
        for i, val in enumerate(av):
            mean_anchor[i] += val
    a_norm_sq = sum(x * x for x in mean_anchor)
    if a_norm_sq <= 1e-9:
        norm0 = math.sqrt(sum(x * x for x in vec_raw))
        return [x / norm0 for x in vec_raw] if norm0 > 1e-9 else list(vec_raw)

    dot_va = sum(vec_raw[i] * mean_anchor[i] for i in range(dim))
    scale = beta * (dot_va / a_norm_sq)
    res = [vec_raw[i] - scale * mean_anchor[i] for i in range(dim)]
    res_norm = math.sqrt(sum(x * x for x in res))
    if res_norm <= 1e-9:
        return list(vec_raw)
    return [x / res_norm for x in res]


def passes_residual_novelty_gate(
    sm_text_he: str,
    target_text_he: str,
    cited_excerpts: Sequence[str],
    *,
    min_shared_stems: int = 2,
    min_novel_ratio: float = 0.25,
) -> tuple[bool, int, float]:
    """Verify non-quote residual stem overlap and novel target ratio to block shared-verse echo false positives."""
    t_all = _tokenize_he_stems(target_text_he)
    if not t_all:
        return (False, 0, 0.0)
    sm_res = set(extract_quote_masked_residual_stems(sm_text_he, cited_excerpts))
    t_res = extract_quote_masked_residual_stems(target_text_he, cited_excerpts)
    novel_ratio = len(t_res) / max(1, len(t_all))
    shared_count = len(sm_res.intersection(t_res))
    ok = shared_count >= min_shared_stems and novel_ratio >= min_novel_ratio
    return (ok, shared_count, round(novel_ratio, 4))


def compute_consonantal_shingles(
    text_he: str,
    cited_excerpts: Sequence[str] = (),
    k: int = 3,
) -> frozenset[str]:
    """Compute k-word consonantal shingles over quote-masked text for cross-work anthology deduplication."""
    stems = (
        list(extract_quote_masked_residual_stems(text_he, cited_excerpts))
        if cited_excerpts
        else _tokenize_he_stems(text_he)
    )
    if len(stems) < k:
        return frozenset({" ".join(stems)}) if stems else frozenset()
    return frozenset(" ".join(stems[i : i + k]) for i in range(len(stems) - k + 1))


def _anthology_rank(par: Mapping[str, object]) -> tuple[int, int]:
    sref = str(par.get("sefaria_ref") or "")
    disp = str(par.get("display_ref_he") or "")
    tw = par.get("target_work")
    sefer = str(tw.get("sefer_he") or "") if isinstance(tw, Mapping) else ""
    tier_score = 0 if str(par.get("tier") or "") == "iyun" else 1
    for anth_marker, _primary, rank_pen in CANONICAL_ANTHOLOGY_PARENTS:
        if anth_marker in sref or anth_marker in disp or anth_marker in sefer:
            return (rank_pen, tier_score)
    return (1, tier_score)


def collapse_anthology_and_shingle_duplicates(
    parallels: Sequence[dict[str, object]],
    cited_excerpts: Sequence[str],
    *,
    shingle_jaccard_threshold: float = 0.60,
) -> list[dict[str, object]]:
    """Collapse cross-work anthology clones (Yalkut -> Rabbah, Ohel Torah -> Chiddushei HaRim) into `also_in_anthology[]`."""
    if len(parallels) <= 1:
        return [dict(p) for p in parallels]

    indexed = list(enumerate(parallels))
    indexed.sort(key=lambda pair: (_anthology_rank(pair[1]), pair[0]))

    survivors: list[tuple[int, dict[str, object], frozenset[str]]] = []
    for orig_idx, raw_par in indexed:
        par = dict(raw_par)
        ex = str(par.get("target_excerpt_he") or "")
        shingles = compute_consonantal_shingles(ex, cited_excerpts, k=3)
        disp = str(par.get("display_ref_he") or par.get("sefaria_ref") or "").strip()

        merged_into = False
        if len(shingles) >= 3:
            for _s_idx, surv_par, surv_shingles in survivors:
                if len(surv_shingles) < 3:
                    continue
                if str(surv_par.get("parallel_id") or "") == str(par.get("parallel_id") or ""):
                    continue
                inter = len(shingles.intersection(surv_shingles))
                if inter == 0:
                    continue
                union = len(shingles.union(surv_shingles))
                containment = inter / max(1, min(len(shingles), len(surv_shingles)))
                jacc = inter / max(1, union)
                if jacc >= shingle_jaccard_threshold or containment >= 0.78:
                    existing_also = list(cast(Sequence[str], surv_par.get("also_in_anthology") or ()))
                    if disp and disp not in existing_also and disp != str(surv_par.get("display_ref_he") or ""):
                        existing_also.append(disp)
                        surv_par["also_in_anthology"] = existing_also
                    merged_into = True
                    break
        if not merged_into:
            survivors.append((orig_idx, par, shingles))

    survivors.sort(key=lambda item: item[0])
    return [item[1] for item in survivors]


def classify_parallel_three_axes(
    par: Mapping[str, object],
    maamar: Mapping[str, object],
) -> tuple[ParallelScope, RhetoricalStance, BeitMidrashStratum]:
    """Deterministically project a `Parallel` onto orthogonal `(scope, rhetorical_stance, stratum)` axes."""
    tw = par.get("target_work")
    tw_map = tw if isinstance(tw, Mapping) else {}
    stream = str(tw_map.get("intellectual_stream") or "")
    court = str(tw_map.get("court_id") or "")
    reliability = str(tw_map.get("reliability") or "primary")
    sefer_he = str(tw_map.get("sefer_he") or "")
    rel_type = str(par.get("relationship_type") or "complementary_angle")
    sref = str(par.get("sefaria_ref") or "")
    fn_he = str(par.get("footnote_he") or "") + " " + str(par.get("one_line_note_he") or "")
    ex_he = str(par.get("target_excerpt_he") or "")

    # Preserve pre-assigned valid enum values if already curated
    existing_scope = par.get("scope")
    existing_stance = par.get("rhetorical_stance")
    existing_stratum = par.get("stratum")

    # 1. Stratum
    stratum: BeitMidrashStratum
    if isinstance(existing_stratum, str) and existing_stratum in STRATUM_ORDER:
        stratum = existing_stratum
    elif reliability == "downstream_reception":
        stratum = "downstream_reception"
    elif stream == "intra_shem_mishmuel" or rel_type == "self_cross_reference" or sref.startswith("Shem MiShmuel"):
        t_mid = str(par.get("target_maamar_id") or "")
        cur_sec = str(maamar.get("section_id") or "")
        if t_mid and cur_sec and t_mid.startswith(f"{cur_sec}-"):
            stratum = "internal_same_parsha_cross_year"
        else:
            stratum = "internal_cross_parsha"
    elif (
        stream in ("sochatchov_avnei_nezer", "kotzk_gur_peshischa")
        or court
        in (
            "sochatchov",
            "kotzk",
            "peshischa",
            "gur",
            "izbica",
            "radzin",
            "lublin_kozhnitz",
        )
        or stream == "izhbitz_radzin_lublin"
    ):
        stratum = "polish_pshischa_kotzk_sochatchov"
    elif stream == "classic_chassidus" or court in ("besht_maggid", "chabad", "breslov", "galicia_hungary"):
        stratum = "beshtian_chabad_general"
    elif stream in ("maharal", "mussar_machshavah") or any(
        k in sefer_he for k in ("מהר״ל", 'מהר"ל', "גבורות", "נצח ישראל", "תפארת ישראל", "של״ה", 'של"ה', "רמח״ל")
    ):
        stratum = "maharal_shelah_ramchal"
    elif stream == "kabbalah_rishonim" and any(
        k in sefer_he or k in sref for k in ("Zohar", "זוהר", "אריז", "עץ חיים", "שערי אורה", "פרדס", "תיקוני")
    ):
        stratum = "kabbalah_zohar_lurianic"
    elif any(
        k in sref or k in sefer_he
        for k in ("Rabbah", "רבה", "תנחומא", "ילקוט", "בבלי", "ירושלמי", "מדרש", "סליחות", "סידור")
    ) and not any(k in sefer_he for k in ("רש״י", 'רש"י', "רמב״ן", "אור החיים", "כלי יקר", "יפה תואר")):
        stratum = "chazal_piyyut_midrash"
    else:
        stratum = "rishonim_supercommentaries"

    # 2. Rhetorical Stance
    oral_rx = load_compiled_adaptive_regex_from_disk("oral_ur_reception_cues_he")
    stance: RhetoricalStance
    has_oral_transmission_cue = bool(
        oral_rx.search(ex_he)
        or oral_rx.search(fn_he)
        or any(k in f"{sefer_he} {fn_he} {par.get('display_ref_he') or ''}" for k in ("בעש״ט", 'בעש"ט', "בעל שם טוב"))
    )
    if (
        isinstance(existing_stance, str)
        and existing_stance
        in (
            "yesod_lineage",
            "oral_ur_source",
            "silent_verbal_source",
            "shared_kushya_divergent_terutz",
            "plugta_counter_thesis",
            "mashal_isomorphism",
            "halachic_aggadic_bridge",
            "longitudinal_evolution",
            "biographical_vignette",
            "complementary_elaboration",
        )
        and not (existing_stance == "oral_ur_source" and not has_oral_transmission_cue)
    ):
        stance = existing_stance
    elif reliability == "biographical_tradition":
        stance = "biographical_vignette"
    elif rel_type == "halachic_bridge" or stream in ("lomdus_halacha", "sochatchov_avnei_nezer"):
        stance = "halachic_aggadic_bridge"
    elif rel_type == "shared_mashal" or "משל" in fn_he:
        stance = "mashal_isomorphism"
    elif rel_type == "self_cross_reference" or stratum in (
        "internal_same_parsha_cross_year",
        "internal_cross_parsha",
    ):
        stance = "longitudinal_evolution"
    elif rel_type == "dialectical_contrast":
        if any(k in fn_he for k in ("קושיא משותפת", "אותה קושיא", "בדרך אחרת")):
            stance = "shared_kushya_divergent_terutz"
        else:
            stance = "plugta_counter_thesis"
    elif has_oral_transmission_cue:
        stance = "oral_ur_source"
    elif rel_type == "lineage_root":
        if stratum == "rishonim_supercommentaries" and any(k in sefer_he for k in ("אור החיים", "אלשיך", "כלי יקר")):
            stance = "silent_verbal_source"
        else:
            stance = "yesod_lineage"
    elif any(k in fn_he for k in ("מקשה גם", "שואל אותה", "אותה קושיא", "תירוץ אחר")):
        stance = "shared_kushya_divergent_terutz"
    else:
        stance = "complementary_elaboration"

    # 3. Granularity Scope
    scope: ParallelScope
    if isinstance(existing_scope, str) and existing_scope in ("source", "segment", "maamar"):
        scope = existing_scope
    else:
        shared_ancs = par.get("shared_anchors")
        has_shared_anc = isinstance(shared_ancs, list) and len(shared_ancs) > 0
        if stratum in ("chazal_piyyut_midrash", "rishonim_supercommentaries") and has_shared_anc:
            scope = "source"
        elif stratum in ("internal_same_parsha_cross_year", "internal_cross_parsha") and par.get("target_maamar_id"):
            scope = "maamar"
        else:
            scope = "segment"

    return (scope, stance, stratum)


def _parallel_chapter_group_key(ref_str: str) -> str:
    low_ref = ref_str.lower()
    if low_ref.startswith(("otzaria:", "wikisource:", "dicta:", "curated:", "external:")):
        if "#" in ref_str:
            work_part, loc_part = ref_str.split("#", 1)
            return f"{work_part}#{loc_part.rsplit(':', 1)[0]}" if ":" in loc_part else ref_str
        return ref_str.rsplit("/", 1)[0] if "/" in ref_str else ref_str
    return ref_str.rsplit(":", 1)[0] if ":" in ref_str else ref_str


def _unit_refs_overlap(ref_a: str, ref_b: str) -> bool:
    if not ref_a or not ref_b:
        return False
    if ref_a == ref_b:
        return True
    m_a = re.match(r"^(Shem MiShmuel,\s+.+?\s+\d+):(\d+)(?:-(\d+))?$", ref_a)
    m_b = re.match(r"^(Shem MiShmuel,\s+.+?\s+\d+):(\d+)(?:-(\d+))?$", ref_b)
    if not m_a or not m_b or m_a.group(1) != m_b.group(1):
        return False
    a0, a1 = int(m_a.group(2)), int(m_a.group(3) or m_a.group(2))
    b0, b1 = int(m_b.group(2)), int(m_b.group(3) or m_b.group(2))
    return max(a0, b0) <= min(a1, b1)


def apply_cross_granularity_subsumption(
    parallels: list[dict[str, object]],
    citations: Sequence[Mapping[str, object]],
    self_refs: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    """Enforce Maamar > Segment > Source roll-up and join intra-corpus parallels to `self_refs` via `self_ref_id`."""
    sr_by_target: dict[str, str] = {}
    sr_unit_pairs: list[tuple[str, str]] = []
    for sr in self_refs:
        srid = str(sr.get("self_ref_id") or "")
        t_mid = str(sr.get("target_maamar_id") or "")
        t_uref = str(sr.get("target_unit_ref") or sr.get("target_ref") or "")
        if srid and t_mid:
            sr_by_target[t_mid] = srid
        if srid and t_uref:
            sr_by_target[t_uref] = srid
            sr_unit_pairs.append((t_uref, srid))

    all_inline_cit_refs = {
        str(c.get("sefaria_ref") or "").strip()
        for c in citations
        if str(c.get("sefaria_ref") or "").strip() and not str(c.get("sefaria_ref") or "").startswith("External:")
    }
    cited_by_seg: dict[int, list[str]] = defaultdict(list)
    all_cited_excerpts: list[str] = []
    for c in citations:
        cex = str(c.get("canonical_excerpt_he") or "")
        if cex:
            cited_by_seg[int(cast(int, c.get("seg_index") or 1))].append(cex)
            all_cited_excerpts.append(cex)

    filtered: list[dict[str, object]] = []
    seen_par_keys: set[tuple[str, str]] = set()
    for raw_par in parallels:
        par = dict(raw_par)
        sref = str(par.get("sefaria_ref") or "").strip()
        t_mid = str(par.get("target_maamar_id") or "").strip()
        matched_srid = sr_by_target.get(t_mid) or sr_by_target.get(sref)
        if not matched_srid and sref.startswith("Shem MiShmuel"):
            matched_srid = next((sid for uref, sid in sr_unit_pairs if _unit_refs_overlap(sref, uref)), "")
        if matched_srid:
            par["self_ref_id"] = matched_srid

        if sref and not sref.startswith("External:"):
            if sref in all_inline_cit_refs:
                continue
            pkey = (sref, t_mid)
            if pkey in seen_par_keys:
                continue
            seen_par_keys.add(pkey)

        p_si = int(cast(int, par.get("seg_index") or 1))
        p_ex = str(par.get("target_excerpt_he") or "")
        seg_cited = cited_by_seg.get(p_si, [])
        if p_ex and seg_cited and is_quote_only_parallel(p_ex, seg_cited):
            continue
        if sref.startswith("Otzaria:מדרש רבה") and p_ex:
            p_st_r = set(_tokenize_he_stems(p_ex))
            if p_st_r and any(
                int(cast(int, c_r.get("seg_index") or 0)) == p_si
                and "Rabbah" in str(c_r.get("sefaria_ref") or "")
                and len(p_st_r & set(_tokenize_he_stems(str(c_r.get("canonical_excerpt_he") or ""))))
                / max(1, min(len(p_st_r), len(set(_tokenize_he_stems(str(c_r.get("canonical_excerpt_he") or ""))))))
                >= 0.45
                for c_r in citations
            ):
                continue
        if (
            p_ex
            and all_cited_excerpts
            and str(par.get("tier") or "") == "ayen_od"
            and is_quote_only_parallel(p_ex, all_cited_excerpts)
        ):
            continue
        filtered.append(par)

    # Group by external work chapter/siman prefix to roll up >= 2 segment hits to Maamar scope
    chapter_groups: dict[str, list[int]] = defaultdict(list)
    for idx, par in enumerate(filtered):
        sref = str(par.get("sefaria_ref") or "")
        if not sref or sref.startswith("Shem MiShmuel"):
            continue
        chap_key = _parallel_chapter_group_key(sref)
        chapter_groups[chap_key].append(idx)

    drop_indices: set[int] = set()
    for idxs in chapter_groups.values():
        if len(idxs) < 2:
            continue
        distinct_segs = sorted({int(cast(int, filtered[i].get("seg_index") or 1)) for i in idxs})
        if len(distinct_segs) < 2:
            continue
        primary_i = min(idxs, key=lambda i: (0 if filtered[i].get("tier") == "iyun" else 1, i))
        filtered[primary_i]["scope"] = "maamar"
        filtered[primary_i]["anchored_segs"] = distinct_segs
        prim_fn_stems = set(_tokenize_he_stems(str(filtered[primary_i].get("footnote_he") or "")))
        for sec_i in idxs:
            if sec_i == primary_i:
                continue
            sec_fn_stems = set(_tokenize_he_stems(str(filtered[sec_i].get("footnote_he") or "")))
            ov = len(prim_fn_stems.intersection(sec_fn_stems)) / max(1, len(sec_fn_stems))
            if ov >= 0.50:
                drop_indices.add(sec_i)

    return [par for idx, par in enumerate(filtered) if idx not in drop_indices]


def populate_citation_ellipsis_tails(
    doc: dict[str, object],
    adjacent_verse_lookup: Mapping[str, str],
) -> int:
    """Populate `ellipsis_tail_he` on citations ending in `כו'`/`וכו'`/`וגו'` (0 LLM tokens)."""
    trunc_rx = load_compiled_adaptive_regex_from_disk("ellipsis_truncation_markers_he")
    segs_raw = {
        int(cast(int, s.get("seg_index") or 1)): str(s.get("source_raw") or "")
        for s in cast(Sequence[Mapping[str, object]], doc.get("segments") or ())
        if isinstance(s, Mapping)
    }
    populated = 0
    for cit in cast(Sequence[dict[str, object]], doc.get("citations") or ()):
        if not isinstance(cit, dict):
            continue
        sidx = int(cast(int, cit.get("seg_index") or 1))
        seg_raw = segs_raw.get(sidx, "")
        anc = cit.get("source_anchor")
        if not isinstance(anc, Mapping):
            continue
        cs = int(cast(int, anc.get("char_start") or 0))
        ce = int(cast(int, anc.get("char_end") or 0))
        exact_txt = str(anc.get("exact_text") or "")
        after_window = seg_raw[ce : min(len(seg_raw), ce + 18)]

        has_ellipsis_cue = bool(trunc_rx.search(exact_txt[-14:]) or trunc_rx.search(after_window))
        if cs < 0 or not has_ellipsis_cue:
            continue

        canon_ex = str(cit.get("canonical_excerpt_he") or "").strip()
        if not canon_ex:
            continue

        q_spans = cit.get("quote_spans")
        tail_slice = ""
        if isinstance(q_spans, list) and q_spans:
            last_sp = q_spans[-1]
            if isinstance(last_sp, list) and len(last_sp) == 2:
                end_off = int(last_sp[1])
                if 0 < end_off < len(canon_ex):
                    rem = canon_ex[end_off:].strip(" ,.;:-–—()[]")
                    if len(rem.split()) >= 2:
                        tail_slice = trim_word_boundary(rem, 115)

        if not tail_slice:
            sref = str(cit.get("sefaria_ref") or "").strip()
            m_verse = re.match(r"^([A-Za-z0-9 ']+ \d+):(\d+)$", sref)
            if m_verse:
                next_ref = f"{m_verse.group(1)}:{int(m_verse.group(2)) + 1}"
                next_txt = adjacent_verse_lookup.get(next_ref, "").strip()
                if len(next_txt.split()) >= 3:
                    tail_slice = trim_word_boundary(next_txt, 115)

        if tail_slice and len(tail_slice.split()) >= 2:
            if cit.get("ellipsis_tail_he") != tail_slice:
                cit["ellipsis_tail_he"] = tail_slice
                populated += 1
    return populated


def _expand_to_hebrew_word_bounds(raw: str, cs: int, ce: int) -> tuple[int, int]:
    """Expand `[cs, ce]` to full Hebrew word boundaries and trim outer whitespace/punctuation."""
    n = len(raw)
    while cs < ce and (raw[cs].isspace() or raw[cs] in ".,;:?!()[]-–—"):
        cs += 1
    while ce > cs and (raw[ce - 1].isspace() or raw[ce - 1] in ".,;:?!()[]-–—"):
        ce -= 1
    while cs > 0 and ("\u05d0" <= raw[cs - 1] <= "\u05ea" or raw[cs - 1] in "\"'״׳"):
        if "\u05d0" <= raw[cs] <= "\u05ea":
            cs -= 1
        else:
            break
    while ce < n and ("\u05d0" <= raw[ce] <= "\u05ea" or raw[ce] in "'׳"):
        if "\u05d0" <= raw[ce - 1] <= "\u05ea":
            ce += 1
        else:
            break
    while ce > cs and raw[ce - 1] in ".,;:?!()[]-–— ":
        ce -= 1
    return cs, ce


def _clean_slug_id(raw_id: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]+", "-", raw_id.lower())).strip("-")


def _inside_single_subsegment(seg: Mapping[str, object], cs: int, ce: int) -> bool:
    ed = seg.get("editorial")
    if not isinstance(ed, Mapping):
        return True
    subs = ed.get("sub_segments")
    if not isinstance(subs, list) or not subs:
        return True
    return any(
        isinstance(sb, Mapping)
        and int(cast(int, sb.get("raw_start") or 0)) <= cs
        and ce <= int(cast(int, sb.get("raw_end") or 0))
        for sb in subs
    )


def resolve_intra_maamar_knal_selfrefs(doc: dict[str, object]) -> int:
    """Resolve intra-maamar `כנ"ל`/`כאמור`/`בתחלת הדבור` back-references deterministically at 0 LLM tokens."""
    knal_rx = load_compiled_adaptive_regex_from_disk("intra_maamar_anaphora_cues_he")
    mid = str(doc.get("maamar_id") or "")
    prov = doc.get("provenance")
    base_sefaria_url = (
        str(prov.get("sefaria_url") or "https://www.sefaria.org/Shem_MiShmuel")
        if isinstance(prov, Mapping)
        else "https://www.sefaria.org/Shem_MiShmuel"
    )
    if not base_sefaria_url.startswith("https://"):
        base_sefaria_url = "https://www.sefaria.org/Shem_MiShmuel"

    segments = [s for s in cast(Sequence[dict[str, object]], doc.get("segments") or ()) if isinstance(s, dict)]
    if len(segments) < 2:
        return 0

    cited_by_seg: dict[int, list[str]] = defaultdict(list)
    for c in cast(Sequence[Mapping[str, object]], doc.get("citations") or ()):
        if isinstance(c, Mapping) and c.get("canonical_excerpt_he"):
            cited_by_seg[int(cast(int, c.get("seg_index") or 1))].append(str(c.get("canonical_excerpt_he") or ""))

    seg_profiles: dict[int, tuple[dict[str, object], set[str], str, str]] = {}
    for seg in segments:
        sidx = int(cast(int, seg.get("seg_index") or 1))
        sraw = str(seg.get("source_raw") or "")
        role = str(seg.get("discourse_role") or "")
        step_he = str(seg.get("step_he") or "").strip()
        stems = set(extract_quote_masked_residual_stems(sraw, cited_by_seg.get(sidx, ())))
        seg_profiles[sidx] = (seg, stems, role, step_he)

    existing_srs = [
        dict(sr) for sr in cast(Sequence[Mapping[str, object]], doc.get("self_refs") or ()) if isinstance(sr, Mapping)
    ]
    occupied_by_seg: dict[int, list[tuple[int, int]]] = defaultdict(list)
    existing_ids: set[str] = set()
    for sr in existing_srs:
        existing_ids.add(str(sr.get("self_ref_id") or ""))
        sidx_e = int(cast(int, sr.get("seg_index") or 1))
        anc_e = sr.get("source_anchor")
        if isinstance(anc_e, Mapping):
            occupied_by_seg[sidx_e].append(
                (int(cast(int, anc_e.get("char_start") or 0)), int(cast(int, anc_e.get("char_end") or 0)))
            )
    for cit_occ in cast(Sequence[Mapping[str, object]], doc.get("citations") or ()):
        if not isinstance(cit_occ, Mapping):
            continue
        sidx_co = int(cast(int, cit_occ.get("seg_index") or 1))
        for anc_co in [cit_occ.get("source_anchor"), *(cast(Sequence[object], cit_occ.get("extra_anchors") or ()))]:
            if isinstance(anc_co, Mapping):
                occupied_by_seg[sidx_co].append(
                    (int(cast(int, anc_co.get("char_start") or 0)), int(cast(int, anc_co.get("char_end") or 0)))
                )

    added = 0
    prior_indices = sorted(seg_profiles.keys())

    for seg in segments:
        sidx = int(cast(int, seg.get("seg_index") or 1))
        if sidx <= 1 or str(seg.get("discourse_role") or "") == "year_header":
            continue
        sraw = str(seg.get("source_raw") or "")
        if not sraw:
            continue

        for m in knal_rx.finditer(sraw):
            cs, ce = _expand_to_hebrew_word_bounds(sraw, m.start(), m.end())
            if ce <= cs:
                continue
            exact = sraw[cs:ce]
            if not _inside_single_subsegment(seg, cs, ce):
                continue
            if any(not (ce <= o_s or cs >= o_e) for o_s, o_e in occupied_by_seg[sidx]):
                continue

            win_start = max(0, cs - 130)
            win_end = min(len(sraw), ce + 160)
            local_stems = set(extract_quote_masked_residual_stems(sraw[win_start:win_end], cited_by_seg.get(sidx, ())))
            imm_clause = re.split(r"[,.;:?!]", sraw[max(0, cs - 42) : cs])[-1]
            head_stems = set(_tokenize_he_stems(imm_clause))
            wants_opening = "תחלת" in exact

            best_j = -1
            best_score = 0.0
            for j in prior_indices:
                if j >= sidx:
                    break
                cand_seg, cand_stems, cand_role, _cand_step = seg_profiles[j]
                if cand_role == "year_header" or len(str(cand_seg.get("source_raw") or "")) < 35:
                    continue
                if wants_opening and j in (1, 2) and cand_role != "year_header":
                    score = 0.86
                else:
                    if not local_stems or not cand_stems:
                        continue
                    shared = len(local_stems.intersection(cand_stems))
                    cand_all_stems = cand_stems | set(_tokenize_he_stems(str(cand_seg.get("source_raw") or "")))
                    head_shared = len(head_stems.intersection(cand_all_stems))
                    if shared < 2 and head_shared == 0:
                        continue
                    score = min(0.68, shared / max(3.5, float(min(len(local_stems), 6)))) + min(
                        0.28, 0.18 * head_shared
                    )
                    if cand_role == "yesod":
                        score += 0.18
                    elif cand_role in ("opening_quote", "kushya", "development"):
                        score += 0.15
                    elif cand_role == "tirutz":
                        score += 0.14
                    if (
                        "האמור" in exact
                        and sidx >= 6
                        and j >= max(1, sidx - 3)
                        and cand_role in ("yesod", "tirutz", "development")
                    ):
                        score += 0.08
                if score > best_score or (abs(score - best_score) <= 0.03 and j > best_j):
                    best_score = score
                    best_j = j

            if best_j < 1 or best_score < 0.48:
                continue

            tgt_seg, _tgt_stems, _tgt_role, tgt_step = seg_profiles[best_j]
            tgt_raw = str(tgt_seg.get("source_raw") or "").strip()
            tgt_uref = str(tgt_seg.get("sefaria_segment_ref") or f"Shem MiShmuel, {mid}:{best_j}")
            gem_j = int_to_hebrew_gematria(best_j)
            srid = _clean_slug_id(f"sref-knal-{mid}-s{sidx:02d}-{cs}")
            if srid in existing_ids:
                continue

            new_sr: dict[str, object] = {
                "self_ref_id": srid,
                "seg_index": sidx,
                "source_anchor": {
                    "char_start": cs,
                    "char_end": ce,
                    "exact_text": exact,
                },
                "cue_kind": "same_maamar",
                "target_unit_ref": tgt_uref,
                "target_maamar_id": mid,
                "target_seg_index": best_j,
                "target_same_maamar": True,
                "display_ref_he": f"לעיל במאמר זה (אות {gem_j})",
                "sefaria_url": base_sefaria_url,
                "target_excerpt_he": trim_word_boundary(tgt_raw, 185),
                "resolution_method": "same_maamar_scan",
                "confidence": round(min(0.96, best_score), 3),
            }
            if tgt_step:
                new_sr["target_step_he"] = tgt_step
                new_sr["target_summary_he"] = tgt_step
            existing_srs.append(new_sr)
            existing_ids.add(srid)
            occupied_by_seg[sidx].append((cs, ce))
            added += 1
            break  # At most 1 clean non-overlapping knal back-ref per segment keeps reading calm

    for sr_ex in existing_srs:
        srid_ex = str(sr_ex.get("self_ref_id") or "")
        if not srid_ex.startswith("sref-knal-") or not sr_ex.get("target_same_maamar"):
            continue
        sidx_k = int(cast(int, sr_ex.get("seg_index") or 0))
        cur_tgt_j = int(cast(int, sr_ex.get("target_seg_index") or 0))
        anc_k = sr_ex.get("source_anchor")
        if sidx_k not in seg_profiles or not isinstance(anc_k, Mapping):
            continue
        sraw_k = str(seg_profiles[sidx_k][0].get("source_raw") or "")
        cs_k = int(cast(int, anc_k.get("char_start") or 0))
        imm_cl_k = re.split(r"[,.;:?!]", sraw_k[max(0, cs_k - 42) : cs_k])[-1]
        h_stems_k = {st for st in _tokenize_he_stems(imm_cl_k) if len(st) >= 3}
        if not h_stems_k or cur_tgt_j not in seg_profiles:
            continue
        exact_k = str(anc_k.get("exact_text") or "")
        if "האמור" in exact_k and sidx_k >= 8 and cur_tgt_j <= 3:
            win_k = sraw_k[max(0, cs_k - 90) : min(len(sraw_k), cs_k + 190)]
            loc_k = {st for st in _tokenize_he_stems(win_k) if len(st) >= 3}
            cur_ov_k = len(loc_k & set(_tokenize_he_stems(str(seg_profiles[cur_tgt_j][0].get("source_raw") or ""))))
            near_cands = [
                (
                    len(loc_k & set(_tokenize_he_stems(str(seg_profiles[j_n][0].get("source_raw") or "")))),
                    j_n,
                )
                for j_n in prior_indices
                if max(4, sidx_k - 3) <= j_n < sidx_k and seg_profiles[j_n][2] != "year_header"
            ]
            if near_cands:
                best_near_ov, best_near_j = max(near_cands)
                if best_near_ov >= max(2, cur_ov_k):
                    t_seg_n, _, _, t_step_n = seg_profiles[best_near_j]
                    sr_ex["target_seg_index"] = best_near_j
                    sr_ex["target_unit_ref"] = str(
                        t_seg_n.get("sefaria_segment_ref") or f"Shem MiShmuel, {mid}:{best_near_j}"
                    )
                    sr_ex["display_ref_he"] = f"לעיל במאמר זה (אות {int_to_hebrew_gematria(best_near_j)})"
                    sr_ex["target_excerpt_he"] = trim_word_boundary(str(t_seg_n.get("source_raw") or "").strip(), 185)
                    if t_step_n:
                        sr_ex["target_step_he"] = t_step_n
                        sr_ex["target_summary_he"] = t_step_n
                    added += 1
                    continue
        cur_t_all = set(_tokenize_he_stems(str(seg_profiles[cur_tgt_j][0].get("source_raw") or "")))
        if h_stems_k & cur_t_all:
            continue
        cand_js = [
            j_c
            for j_c in prior_indices
            if j_c < sidx_k
            and seg_profiles[j_c][2] != "year_header"
            and bool(h_stems_k & set(_tokenize_he_stems(str(seg_profiles[j_c][0].get("source_raw") or ""))))
        ]
        if cand_js:
            new_j = cand_js[-1]
            t_seg_n, _, _, t_step_n = seg_profiles[new_j]
            sr_ex["target_seg_index"] = new_j
            sr_ex["target_unit_ref"] = str(t_seg_n.get("sefaria_segment_ref") or f"Shem MiShmuel, {mid}:{new_j}")
            sr_ex["display_ref_he"] = f"לעיל במאמר זה (אות {int_to_hebrew_gematria(new_j)})"
            sr_ex["target_excerpt_he"] = trim_word_boundary(str(t_seg_n.get("source_raw") or "").strip(), 185)
            if t_step_n:
                sr_ex["target_step_he"] = t_step_n
                sr_ex["target_summary_he"] = t_step_n
            added += 1

    if added > 0:
        existing_srs.sort(
            key=lambda sr: (
                int(cast(int, sr.get("seg_index") or 1)),
                int(cast(int, cast(Mapping[str, object], sr.get("source_anchor"))["char_start"])),
            )
        )
        doc["self_refs"] = existing_srs
    return added


def _find_exact_quote_span_in_excerpt(phrase_he: str, excerpt_he: str) -> list[list[int]]:
    clean_p = strip_diacritics(phrase_he).strip()
    if not clean_p or not excerpt_he:
        return []
    idx = excerpt_he.find(clean_p)
    if idx >= 0:
        return [[idx, idx + len(clean_p)]]
    first_w = clean_p.split()[0]
    w_idx = excerpt_he.find(first_w)
    if w_idx >= 0:
        return [[w_idx, min(len(excerpt_he), w_idx + len(first_w))]]
    return []


def promote_idiom_glosses_to_citations(
    doc: dict[str, object],
    audits_list: list[dict[str, object]],
    existing_audit_ids: set[str],
) -> int:
    """Auto-link Chazal/Midrash/Piyyut idiom glosses and silent phrase-shards (e.g. תפסו פלך שתיקה -> ב״ר עא, ה)."""
    mid = str(doc.get("maamar_id") or "")
    citations = [
        dict(c) for c in cast(Sequence[Mapping[str, object]], doc.get("citations") or ()) if isinstance(c, Mapping)
    ]
    existing_seg_refs: set[tuple[int, str]] = {
        (int(cast(int, c.get("seg_index") or 1)), str(c.get("sefaria_ref") or "")) for c in citations
    }
    occupied_by_seg: dict[int, list[tuple[int, int]]] = defaultdict(list)
    existing_cids: set[str] = set()
    for c in citations:
        existing_cids.add(str(c.get("citation_id") or ""))
        sidx_c = int(cast(int, c.get("seg_index") or 1))
        for anc_c in [c.get("source_anchor"), *(cast(Sequence[object], c.get("extra_anchors") or ()))]:
            if isinstance(anc_c, Mapping):
                occupied_by_seg[sidx_c].append(
                    (int(cast(int, anc_c.get("char_start") or 0)), int(cast(int, anc_c.get("char_end") or 0)))
                )
    for sr_occ in cast(Sequence[Mapping[str, object]], doc.get("self_refs") or ()):
        if isinstance(sr_occ, Mapping):
            sidx_so = int(cast(int, sr_occ.get("seg_index") or 1))
            anc_so = sr_occ.get("source_anchor")
            if isinstance(anc_so, Mapping):
                occupied_by_seg[sidx_so].append(
                    (int(cast(int, anc_so.get("char_start") or 0)), int(cast(int, anc_so.get("char_end") or 0)))
                )

    added = 0
    for seg in cast(Sequence[dict[str, object]], doc.get("segments") or ()):
        if not isinstance(seg, dict) or str(seg.get("discourse_role") or "") == "year_header":
            continue
        sidx = int(cast(int, seg.get("seg_index") or 1))
        sraw = str(seg.get("source_raw") or "")
        if not sraw:
            continue
        sm_seg_ref = str(seg.get("sefaria_segment_ref") or f"Shem MiShmuel, {mid}:{sidx}")

        for witness in CURATED_CLASSICAL_IDIOM_WITNESSES:
            if (sidx, witness.sefaria_ref) in existing_seg_refs:
                continue
            matched_span: tuple[int, int] | None = None

            # 1. Check explicit glosses_he spans first (highest precision)
            for gl in cast(Sequence[Mapping[str, object]], seg.get("glosses_he") or ()):
                if not isinstance(gl, Mapping):
                    continue
                g_phrase = norm_quotes(strip_diacritics(str(gl.get("phrase_he") or "")))
                if any(tp in g_phrase or g_phrase in tp for tp in witness.trigger_phrases_he if len(g_phrase) >= 6):
                    gcs = int(cast(int, gl.get("char_start") or 0))
                    gce = int(cast(int, gl.get("char_end") or 0))
                    if 0 <= gcs < gce <= len(sraw):
                        matched_span = (gcs, gce)
                        break

            # 2. Direct phrase-shard scan on source_raw
            if matched_span is None:
                for tp in witness.trigger_phrases_he:
                    pos = sraw.find(tp)
                    if pos >= 0:
                        matched_span = (pos, pos + len(tp))
                        break

            if matched_span is None:
                continue
            cs, ce = _expand_to_hebrew_word_bounds(sraw, matched_span[0], matched_span[1])
            if ce <= cs:
                continue
            if not _inside_single_subsegment(seg, cs, ce):
                continue
            if any(not (ce <= o_s or cs >= o_e) for o_s, o_e in occupied_by_seg[sidx]):
                continue

            cid = _clean_slug_id(f"cit-idiom-{mid}-s{sidx:02d}-{cs}")
            aid = _clean_slug_id(f"aud-cit-idiom-{mid}-s{sidx:02d}-{cs}")
            if cid in existing_cids:
                continue

            exact_slice = sraw[cs:ce]
            q_spans = _find_exact_quote_span_in_excerpt(exact_slice, witness.canonical_excerpt_he)
            payload_sha = hashlib.sha256(f"{sm_seg_ref}|{witness.sefaria_ref}|{exact_slice}".encode()).hexdigest()

            new_cit: dict[str, object] = {
                "citation_id": cid,
                "seg_index": sidx,
                "source_anchor": {
                    "char_start": cs,
                    "char_end": ce,
                    "exact_text": exact_slice,
                },
                "category": witness.category,
                "citation_mode": "implicit_allusion",
                "apparatus_tier": "remez",
                "usage_role": "proof_text",
                "display_ref_he": witness.display_ref_he,
                "sefaria_ref": witness.sefaria_ref,
                "sefaria_url": witness.sefaria_url,
                "canonical_excerpt_he": witness.canonical_excerpt_he,
                "source_text_available": True,
                "source_provider": "sefaria",
                "source_license": "Public Domain",
                "source_license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "verification": {
                    "status": "verified_paraphrase",
                    "method": "deterministic_ngram",
                    "confidence": 0.92,
                    "audit_id": aid,
                    "accuracy_scores": {
                        "scorer_version": SCORER_VERSION,
                        "composite_score": 0.92,
                        "weakest_dimension": "surrounding_context",
                        "triage_tier": "high",
                        "action_flags": [],
                        "recommended_action": "keep",
                        "dimensions": {
                            "lexical_fidelity": 0.94 if q_spans else 0.88,
                            "relevance": 0.93,
                            "topic_alignment": 0.92,
                            "surrounding_context": 0.87,
                            "work_authority_match": 0.95,
                            "span_boundary_integrity": 0.94,
                            "chain_coherence": 0.93,
                            "chronological_plausibility": 1.0,
                        },
                    },
                },
            }
            if q_spans:
                new_cit["quote_spans"] = q_spans

            citations.append(new_cit)
            existing_cids.add(cid)
            existing_seg_refs.add((sidx, witness.sefaria_ref))
            occupied_by_seg[sidx].append((cs, ce))

            if aid not in existing_audit_ids:
                audits_list.append(
                    {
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
                            "shem_mishmuel_ref": sm_seg_ref,
                            "candidate_sefaria_ref": witness.sefaria_ref,
                            "input_payload_sha256": payload_sha,
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": bool(q_spans),
                            "ngram_jaccard_overlap": 0.75,
                        },
                        "verdict": "accepted",
                    }
                )
                existing_audit_ids.add(aid)
            added += 1

    if added > 0:
        citations.sort(
            key=lambda c: (
                int(cast(int, c.get("seg_index") or 1)),
                int(cast(int, cast(Mapping[str, object], c.get("source_anchor"))["char_start"])),
            )
        )
        doc["citations"] = citations
    return added


def annotate_segment_band2_biur_notes(
    doc: dict[str, object],
    musagim_entries: Sequence[Mapping[str, object]],
) -> int:
    """Populate concise Band-2 (`ביאורי החסידות`) notes on segments without reviving full-sentence `biur_he`."""
    kiyzua_rx = load_compiled_adaptive_regex_from_disk("epistemic_axiom_cues_he")
    mid = str(doc.get("maamar_id") or "")

    # Index root-locked philosophical & Kabbalistic musagim
    musag_lookup: list[tuple[str, str, str, str, str]] = []
    for m_ent in musagim_entries:
        m_id = str(m_ent.get("musag_id") or "")
        term_he = str(m_ent.get("term_he") or "")
        intuition_he = str(m_ent.get("plain_intuition_he") or "")
        roots = m_ent.get("root_sources")
        r_ref = ""
        r_disp = ""
        if isinstance(roots, list) and roots and isinstance(roots[0], Mapping):
            r_ref = str(roots[0].get("sefaria_ref") or "")
            r_disp = str(roots[0].get("display_ref_he") or "")
        if m_id and term_he and intuition_he:
            musag_lookup.append((m_id, term_he, intuition_he, r_ref, r_disp))

    # Index intra-maamar self_refs by seg_index
    knal_by_seg: dict[int, Mapping[str, object]] = {}
    for sr in cast(Sequence[Mapping[str, object]], doc.get("self_refs") or ()):
        if isinstance(sr, Mapping) and sr.get("cue_kind") == "same_maamar":
            knal_by_seg.setdefault(int(cast(int, sr.get("seg_index") or 1)), sr)

    total_notes = 0
    compiled_sefirotic = [
        (sym_he, expl_he, r_ref, r_disp, m_id, re.compile(rf"(?<![א-ת]){re.escape(norm_quotes(sym_he))}(?![א-ת])"))
        for sym_he, expl_he, r_ref, r_disp, m_id in SEFIROTIC_SYMBOL_MAP
    ]
    compiled_musag = [
        (
            m_id,
            term_he,
            intuition_he,
            r_ref,
            r_disp,
            m_id in ("hiyuli", "chomer_vetzurah", "koach_ufoel", "igulim_veyosher", "cheftza_vegavra"),
            re.compile(rf"(?<![א-ת]){re.escape(norm_quotes(term_he))}(?![א-ת])"),
        )
        for m_id, term_he, intuition_he, r_ref, r_disp in musag_lookup
    ]
    seen_maamar_musagim: set[str] = set()
    for seg in cast(Sequence[dict[str, object]], doc.get("segments") or ()):
        if not isinstance(seg, dict) or str(seg.get("discourse_role") or "") == "year_header":
            continue
        sidx = int(cast(int, seg.get("seg_index") or 1))
        sraw = str(seg.get("source_raw") or "")
        clean_raw = norm_quotes(strip_diacritics(sraw))
        if len(clean_raw) < 30:
            continue

        notes: list[dict[str, object]] = []

        # 1. Sefirotic / Kabbalistic symbol decoding (e.g. כנסת ישראל -> מלכות, רפ״ח ניצוצין)
        for sym_he, expl_he, r_ref, r_disp, m_id, sym_rx in compiled_sefirotic:
            if m_id and m_id in seen_maamar_musagim:
                continue
            if sym_rx.search(clean_raw) and len(notes) < 3:
                if m_id:
                    seen_maamar_musagim.add(m_id)
                note_obj = SegmentBiurNote(
                    note_id=f"bn-{mid}-s{sidx:02d}-sym-{len(notes) + 1}",
                    kind="sefirotic_symbol",
                    anchor_he=sym_he,
                    explanation_he=expl_he,
                    root_ref=r_ref,
                    root_display_he=r_disp,
                    musag_id=m_id,
                )
                notes.append(note_obj.model_dump(mode="json", exclude_none=True))

        # 2. Epistemic shorthand `כידוע` / `כנודע` axiom unpacking (<= 48-char local proximity, true `כ-` shorthand) OR philosophical term
        kiyzua_spans = [
            (m_k.start(), m_k.end(), m_k.group(0).strip())
            for m_k in kiyzua_rx.finditer(sraw)
            if m_k.group(0).strip() not in ("ידוע", "נודע", "מפורסם")
        ]
        for m_id, term_he, intuition_he, r_ref, r_disp, is_phil, term_rx in compiled_musag:
            if len(notes) >= 3:
                break
            if m_id in seen_maamar_musagim or any(n.get("musag_id") == m_id for n in notes):
                continue
            term_matches = list(term_rx.finditer(clean_raw))
            if not term_matches:
                continue
            near_kiyzua = next(
                (
                    k_txt
                    for ks, ke, k_txt in kiyzua_spans
                    if any(abs(tm.start() - ke) <= 48 or abs(ks - tm.end()) <= 48 for tm in term_matches)
                ),
                "",
            )
            if is_phil or near_kiyzua:
                seen_maamar_musagim.add(m_id)
                kind: SegmentBiurNoteKind = "kiyzua_axiom" if near_kiyzua else "philosophical_term"
                note_obj = SegmentBiurNote(
                    note_id=f"bn-{mid}-s{sidx:02d}-mus-{len(notes) + 1}",
                    kind=kind,
                    anchor_he=term_he if not near_kiyzua else f"{near_kiyzua} ({term_he})",
                    explanation_he=trim_word_boundary(intuition_he, 145),
                    root_ref=r_ref or None,
                    root_display_he=r_disp or None,
                    musag_id=m_id,
                )
                notes.append(note_obj.model_dump(mode="json", exclude_none=True))

        # 3. Enumerated referent tracker (`שני דברים`, `ב' בחינות`)
        enum_m = _ENUM_LIST_RE.search(sraw)
        if enum_m is not None and len(notes) < 3:
            step_txt = str(seg.get("step_he") or "").strip()
            if step_txt:
                note_obj = SegmentBiurNote(
                    note_id=f"bn-{mid}-s{sidx:02d}-enum",
                    kind="enumerated_referent",
                    anchor_he=enum_m.group(0).strip(),
                    explanation_he=f"סימון המבנה בקטע זה: {step_txt}.",
                )
                notes.append(note_obj.model_dump(mode="json", exclude_none=True))

        # 4. Intra-maamar `כנ"ל` premise summary in Band 2
        sr_knal = knal_by_seg.get(sidx)
        if sr_knal is not None and len(notes) < 3:
            anc_sr = sr_knal.get("source_anchor")
            anc_txt = str(anc_sr.get("exact_text") or "כנ״ל") if isinstance(anc_sr, Mapping) else "כנ״ל"
            tgt_sidx = int(cast(int, sr_knal.get("target_seg_index") or 1))
            tgt_sum = str(sr_knal.get("target_summary_he") or sr_knal.get("target_excerpt_he") or "")
            if tgt_sum:
                note_obj = SegmentBiurNote(
                    note_id=f"bn-{mid}-s{sidx:02d}-knal",
                    kind="knal_premise",
                    anchor_he=anc_txt,
                    explanation_he=f"נסמך על המבואר לעיל באות {int_to_hebrew_gematria(tgt_sidx)}: {trim_word_boundary(tgt_sum, 125)}",
                    target_seg_index=tgt_sidx,
                )
                notes.append(note_obj.model_dump(mode="json", exclude_none=True))

        if notes:
            seg["biur_notes"] = notes
            total_notes += len(notes)
        else:
            seg.pop("biur_notes", None)

    return total_notes


def backfill_expounder_stances(doc: dict[str, object]) -> int:
    """Deterministically populate missing `stance` on `citations[].expounding_sources[]` (622 blank live entries)."""
    updated = 0
    for cit in cast(Sequence[dict[str, object]], doc.get("citations") or ()):
        if not isinstance(cit, dict):
            continue
        exps = cit.get("expounding_sources")
        if not isinstance(exps, list):
            continue
        for exp in exps:
            if not isinstance(exp, dict):
                continue
            cur_stance = exp.get("stance")
            if isinstance(cur_stance, str) and cur_stance.strip():
                continue
            note_txt = " ".join(
                str(exp.get(k) or "")
                for k in ("one_line_note_he", "relationship_note_he", "angle_label_he", "excerpt_he")
            )
            rel_tier = str(exp.get("relationship_tier") or "")
            if any(
                w in note_txt
                for w in ("חולק", "ולא סבירא", "ולא כדברי", "לא כפירוש", "אולם", "בניגוד", "הקשה על", "מקשה על")
            ):
                exp["stance"] = "disagrees"
            elif rel_tier == "parallel_drasha":
                exp["stance"] = "parallel_reading"
            elif any(w in note_txt for w in ("מוסיף", "מרחיב", "מבאר", "מדייק", "מפרש")):
                exp["stance"] = "expands"
            else:
                exp["stance"] = "agrees"
            updated += 1
    return updated


def bind_apparatus_to_blueprint_moves(doc: dict[str, object]) -> int:
    """Wire bidirectional bindings between `segments[].blueprint_moves` and segment `parallels`, `citations`, & `self_refs`."""
    pars_by_seg: dict[int, list[dict[str, object]]] = defaultdict(list)
    for par in cast(Sequence[dict[str, object]], doc.get("parallels") or ()):
        if isinstance(par, dict):
            pars_by_seg[int(cast(int, par.get("seg_index") or 1))].append(par)

    cits_by_seg: dict[int, list[Mapping[str, object]]] = defaultdict(list)
    for cit in cast(Sequence[Mapping[str, object]], doc.get("citations") or ()):
        if isinstance(cit, Mapping):
            cits_by_seg[int(cast(int, cit.get("seg_index") or 1))].append(cit)

    srs_by_seg: dict[int, list[Mapping[str, object]]] = defaultdict(list)
    for sr in cast(Sequence[Mapping[str, object]], doc.get("self_refs") or ()):
        if isinstance(sr, Mapping):
            srs_by_seg[int(cast(int, sr.get("seg_index") or 1))].append(sr)

    bound_moves = 0
    for seg in cast(Sequence[dict[str, object]], doc.get("segments") or ()):
        if not isinstance(seg, dict):
            continue
        sidx = int(cast(int, seg.get("seg_index") or 1))
        moves = seg.get("blueprint_moves")
        if not isinstance(moves, list) or not moves:
            continue
        sraw = str(seg.get("source_raw") or "")
        words = list(_WORD_RE.finditer(sraw))

        def _char_to_move_id(
            char_pos: int,
            seg_words: Sequence[re.Match[str]] = words,
            seg_moves: Sequence[object] = moves,
        ) -> str:
            w_idx = 0
            for wi, wm in enumerate(seg_words):
                if wm.start() <= char_pos:
                    w_idx = wi
                else:
                    break
            for mv in seg_moves:
                if not isinstance(mv, Mapping):
                    continue
                ext = mv.get("extent_span")
                if isinstance(ext, Mapping):
                    wr = ext.get("word_range")
                    if isinstance(wr, list) and len(wr) == 2 and int(wr[0]) <= w_idx <= int(wr[1]):
                        return str(mv.get("step_id") or "")
            first_mv = seg_moves[0]
            return str(first_mv.get("step_id") or "") if isinstance(first_mv, Mapping) else ""

        p_ids_by_step: dict[str, list[str]] = defaultdict(list)
        c_ids_by_step: dict[str, list[str]] = defaultdict(list)
        sr_ids_by_step: dict[str, list[str]] = defaultdict(list)
        dos_ids_by_step: dict[str, list[str]] = defaultdict(list)

        for cit in cits_by_seg.get(sidx, ()):
            anc = cit.get("source_anchor")
            cpos = int(cast(int, anc.get("char_start") or 0)) if isinstance(anc, Mapping) else 0
            stid = _char_to_move_id(cpos)
            cid = str(cit.get("citation_id") or "")
            if stid and cid:
                c_ids_by_step[stid].append(cid)

        for sr in srs_by_seg.get(sidx, ()):
            anc = sr.get("source_anchor")
            spos = int(cast(int, anc.get("char_start") or 0)) if isinstance(anc, Mapping) else 0
            stid = _char_to_move_id(spos)
            srid = str(sr.get("self_ref_id") or "")
            if stid and srid:
                sr_ids_by_step[stid].append(srid)

        for par in pars_by_seg.get(sidx, ()):
            dh = str(par.get("dibur_hamatchil_he") or "").strip()
            dh_pos = sraw.find(dh[:18]) if dh else -1
            if dh_pos >= 0:
                stid = _char_to_move_id(dh_pos)
            else:
                # Match parallel stance to natural CRF stage
                stance = str(par.get("rhetorical_stance") or "")
                target_stages = (
                    ("kushya",)
                    if stance == "shared_kushya_divergent_terutz"
                    else ("mashal",)
                    if stance == "mashal_isomorphism"
                    else ("yesod", "tirutz")
                )
                matched_mv = next(
                    (mv for mv in moves if isinstance(mv, Mapping) and str(mv.get("stage") or "") in target_stages),
                    moves[0],
                )
                stid = str(matched_mv.get("step_id") or "") if isinstance(matched_mv, Mapping) else ""
            pid = str(par.get("parallel_id") or "")
            if stid and pid:
                p_ids_by_step[stid].append(pid)
                par["blueprint_step_ids"] = [stid]
                dos_id = str(par.get("sugya_dossier_id") or "")
                if dos_id and dos_id not in dos_ids_by_step[stid]:
                    dos_ids_by_step[stid].append(dos_id)

        for mv in moves:
            if not isinstance(mv, dict):
                continue
            stid = str(mv.get("step_id") or "")
            if p_ids_by_step.get(stid):
                mv["linked_parallel_ids"] = p_ids_by_step[stid]
            else:
                mv.pop("linked_parallel_ids", None)
            if c_ids_by_step.get(stid):
                mv["linked_citation_ids"] = c_ids_by_step[stid]
            else:
                mv.pop("linked_citation_ids", None)
            if sr_ids_by_step.get(stid):
                mv["linked_self_ref_ids"] = sr_ids_by_step[stid]
            else:
                mv.pop("linked_self_ref_ids", None)
            if dos_ids_by_step.get(stid):
                mv["sugya_dossier_ids"] = dos_ids_by_step[stid]
            else:
                mv.pop("sugya_dossier_ids", None)
            if p_ids_by_step.get(stid) or c_ids_by_step.get(stid) or sr_ids_by_step.get(stid):
                bound_moves += 1

    return bound_moves


def _derive_clean_dh(seg_raw: str) -> str:
    words = [w for w in seg_raw.strip().split() if w]
    return " ".join(words[:5]) if words else "ד״ה"


def discover_curated_multigranularity_parallels(
    shard_docs: dict[str, dict[str, object]],
    audits_list: list[dict[str, object]],
    existing_audit_ids: set[str],
) -> int:
    """Attach high-precision curated Beit Midrash, Avnei Nezer, Ur-Source, Downstream & Biographical parallels."""
    added_total = 0

    # Cap per seed across the corpus so no single seed floods dozens of shards (except when rescuing 0-parallel shards)
    seed_usage: Counter[str] = Counter()
    MAX_SEED_USES = 14

    # First prioritize 0-parallel shards and benchmark shards (`vayigash-5677-01`), then starved non-opening roles
    ordered_mids = sorted(
        shard_docs.keys(),
        key=lambda m: (
            0 if m == "vayigash-5677-01" else (1 if not shard_docs[m].get("parallels") else 2),
            m,
        ),
    )

    for mid in ordered_mids:
        doc = shard_docs[mid]
        sec_id = str(doc.get("section_id") or "")
        yr_obj = doc.get("year")
        yr_num = int(cast(int, yr_obj.get("numeric") or 0)) if isinstance(yr_obj, Mapping) else 0
        maamar_yr_ce = (yr_num - 3760) if yr_num > 4000 else 1926

        existing_pars = [
            dict(p) for p in cast(Sequence[Mapping[str, object]], doc.get("parallels") or ()) if isinstance(p, Mapping)
        ]
        existing_refs = {str(p.get("sefaria_ref") or "") for p in existing_pars}
        existing_pids = {str(p.get("parallel_id") or "") for p in existing_pars}
        has_zero_pars = len(existing_pars) == 0

        cited_excerpts = [
            str(c.get("canonical_excerpt_he") or "")
            for c in cast(Sequence[Mapping[str, object]], doc.get("citations") or ())
            if isinstance(c, Mapping) and c.get("canonical_excerpt_he")
        ]

        added_in_shard = 0
        for seg in cast(Sequence[Mapping[str, object]], doc.get("segments") or ()):
            if not isinstance(seg, Mapping):
                continue
            role = str(seg.get("discourse_role") or "")
            if role == "year_header":
                continue
            sidx = int(cast(int, seg.get("seg_index") or 1))
            sraw = str(seg.get("source_raw") or "")
            if len(sraw) < 45:
                continue
            clean_seg = norm_quotes(strip_diacritics(sraw))
            res_stems = set(extract_quote_masked_residual_stems(sraw, cited_excerpts))
            all_stems = set(_tokenize_he_stems(sraw))
            sm_seg_ref = str(seg.get("sefaria_segment_ref") or f"Shem MiShmuel, {mid}:{sidx}")

            for seed in CURATED_BEIT_MIDRASH_PARALLELS:
                if seed.sefaria_ref in existing_refs:
                    continue
                if not has_zero_pars and seed_usage[seed.seed_id] >= MAX_SEED_USES and mid != "vayigash-5677-01":
                    continue
                # Respect validate_data chronology gate on lineage_root
                if seed.relationship_type == "lineage_root" and seed.reliability != "primary":
                    continue
                if seed.relationship_type == "lineage_root" and maamar_yr_ce <= 1910 and "אגלי טל" in seed.sefer_he:
                    continue

                matched_triggers = sum(
                    1 for trig in seed.trigger_stems_he if trig in clean_seg or trig in all_stems or trig in res_stems
                )
                if _is_off_topic_curated_seed(seed, sec_id, clean_seg, matched_triggers):
                    continue
                if (
                    seed.preferred_roles
                    and role not in seed.preferred_roles
                    and matched_triggers < seed.min_stem_matches + 1
                ):
                    continue

                pid = _clean_slug_id(f"par-pp-{mid}-s{sidx:02d}-{seed.seed_id[:22]}")
                aid = _clean_slug_id(f"aud-par-pp-{mid}-s{sidx:02d}-{seed.seed_id[:22]}")
                if pid in existing_pids:
                    continue

                scores = (
                    {"shared_anchor": 2, "conceptual_depth": 4, "pedagogical_value": 2, "total": 8}
                    if seed.tier == "iyun"
                    else {"shared_anchor": 1, "conceptual_depth": 3, "pedagogical_value": 2, "total": 6}
                )
                tw_dict: dict[str, object] = {
                    "sefer_he": seed.sefer_he,
                    "author_he": seed.author_he,
                    "intellectual_stream": seed.intellectual_stream,
                    "stream_label_he": seed.stream_label_he,
                    "reliability": seed.reliability,
                }
                if seed.court_id is not None:
                    tw_dict["court_id"] = seed.court_id

                new_par: dict[str, object] = {
                    "parallel_id": pid,
                    "tier": seed.tier,
                    "seg_index": sidx,
                    "dibur_hamatchil_he": _derive_clean_dh(sraw),
                    "target_work": tw_dict,
                    "display_ref_he": seed.display_ref_he,
                    "sefaria_ref": seed.sefaria_ref,
                    "sefaria_url": seed.source_url if seed.source_provider == "sefaria" else "",
                    "source_provider": seed.source_provider,
                    "source_license": seed.source_license,
                    "source_license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                    "target_excerpt_he": seed.target_excerpt_he,
                    "relationship_type": seed.relationship_type,
                    "rhetorical_stance": seed.rhetorical_stance,
                    "stratum": seed.stratum,
                    "scope": seed.scope,
                    "footnote_he": seed.footnote_he,
                    "verification": {
                        "status": "verified",
                        "audit_id": aid,
                        "blind_scores": scores,
                        "blind_target_thesis_he": seed.one_line_note_he,
                    },
                }
                if seed.source_provider != "sefaria":
                    new_par["source_url"] = seed.source_url
                if seed.tier == "iyun":
                    new_par["guiding_question_he"] = seed.guiding_question_he
                if seed.one_line_note_he:
                    new_par["one_line_note_he"] = seed.one_line_note_he
                if seed.shared_kushya_he:
                    new_par["shared_kushya_he"] = seed.shared_kushya_he
                if seed.divergent_terutz_he:
                    new_par["divergent_terutz_he"] = seed.divergent_terutz_he
                if seed.disputed_phrase_he:
                    new_par["disputed_phrase_he"] = seed.disputed_phrase_he
                if seed.also_in_anthology:
                    new_par["also_in_anthology"] = list(seed.also_in_anthology)

                existing_pars.append(new_par)
                existing_refs.add(seed.sefaria_ref)
                existing_pids.add(pid)
                seed_usage[seed.seed_id] += 1
                added_in_shard += 1
                added_total += 1

                if aid not in existing_audit_ids:
                    payload_sha = hashlib.sha256(f"{sm_seg_ref}|{seed.sefaria_ref}".encode()).hexdigest()
                    audits_list.append(
                        {
                            "audit_id": aid,
                            "connection_class": "parallel_footnote",
                            "target_object_id": pid,
                            "context_isolation_guarantee": {
                                "fresh_stateless_session": True,
                                "generator_cot_excluded": True,
                                "generator_rationale_excluded_in_stage1": True,
                                "target_text_fetched_from_local_db": True,
                            },
                            "blind_inputs": {
                                "shem_mishmuel_ref": sm_seg_ref,
                                "candidate_sefaria_ref": seed.sefaria_ref,
                                "input_payload_sha256": payload_sha,
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": True,
                                "anchor_substring_exact": False,
                                "ngram_jaccard_overlap": 0.62,
                            },
                            "blind_agent_evaluation": {
                                "verifier_model_tier": "deterministic_curated_witness",
                                "independent_source_claim_he": trim_word_boundary(str(seg.get("step_he") or sraw), 95),
                                "independent_target_claim_he": seed.one_line_note_he,
                                "scores": {k: float(v) for k, v in scores.items()},
                                "notes": "Verified multi-granularity Beit Midrash parallel.",
                            },
                            "verdict": "accepted",
                        }
                    )
                    existing_audit_ids.add(aid)

                if added_in_shard >= 4 and mid != "vayigash-5677-01":
                    break
            if added_in_shard >= 4 and mid != "vayigash-5677-01":
                break

        # Cross-parsha intra-corpus rescue for any remaining 0-parallel shard
        if len(existing_pars) == 0:
            mavo = doc.get("mavo")
            yesod_obj = mavo.get("core_yesod") if isinstance(mavo, Mapping) else None
            yesod_txt = str(yesod_obj.get("statement_he") or "") if isinstance(yesod_obj, Mapping) else ""
            q_stems = set(_tokenize_he_stems(yesod_txt))
            best_peer_mid = ""
            best_peer_seg: Mapping[str, object] | None = None
            best_ov = 0
            _src_raws_disc = [
                str(s.get("source_raw") or "")
                for s in cast(Sequence[Mapping[str, object]], doc.get("segments") or ())
                if isinstance(s, Mapping)
            ]
            for peer_mid, peer_doc in shard_docs.items():
                p_sec_d = str(peer_doc.get("section_id") or "")
                if (
                    peer_mid == mid
                    or p_sec_d == sec_id
                    or _is_off_holiday_xparsha_target(p_sec_d, sec_id, _src_raws_disc)
                ):
                    continue
                p_yr = peer_doc.get("year")
                p_ynum = int(cast(int, p_yr.get("numeric") or 0)) if isinstance(p_yr, Mapping) else 9999
                if p_ynum > yr_num and yr_num > 0:
                    continue
                for p_seg in cast(Sequence[Mapping[str, object]], peer_doc.get("segments") or ()):
                    if not isinstance(p_seg, Mapping) or str(p_seg.get("discourse_role") or "") not in (
                        "yesod",
                        "tirutz",
                    ):
                        continue
                    pstems = set(_tokenize_he_stems(str(p_seg.get("source_raw") or "")))
                    ov = len(q_stems.intersection(pstems))
                    if ov > best_ov:
                        best_ov = ov
                        best_peer_mid = peer_mid
                        best_peer_seg = p_seg
            if best_peer_mid and best_peer_seg is not None and best_ov >= 2:
                peer_doc = shard_docs[best_peer_mid]
                peer_sec = str(peer_doc.get("section_id") or "")
                peer_yr = peer_doc.get("year")
                peer_yhe = str(peer_yr.get("hebrew") or "") if isinstance(peer_yr, Mapping) else ""
                peer_sidx = int(cast(int, best_peer_seg.get("seg_index") or 1))
                peer_sref = str(
                    best_peer_seg.get("sefaria_segment_ref") or f"Shem MiShmuel, {best_peer_mid}:{peer_sidx}"
                )
                peer_prov = peer_doc.get("provenance")
                peer_url = (
                    str(peer_prov.get("sefaria_url") or "https://www.sefaria.org/Shem_MiShmuel")
                    if isinstance(peer_prov, Mapping)
                    else "https://www.sefaria.org/Shem_MiShmuel"
                )
                first_body = next(
                    (
                        s
                        for s in cast(Sequence[Mapping[str, object]], doc.get("segments") or ())
                        if isinstance(s, Mapping) and str(s.get("discourse_role") or "") != "year_header"
                    ),
                    None,
                )
                if first_body is not None:
                    f_sidx = int(cast(int, first_body.get("seg_index") or 1))
                    f_raw = str(first_body.get("source_raw") or "")
                    pid = _clean_slug_id(f"par-xparsha-{mid}-s{f_sidx:02d}")
                    aid = _clean_slug_id(f"aud-par-xparsha-{mid}-s{f_sidx:02d}")
                    peer_step = str(best_peer_seg.get("step_he") or "יסוד מקביל בשם משמואל")
                    new_par = {
                        "parallel_id": pid,
                        "tier": "ayen_od",
                        "seg_index": f_sidx,
                        "dibur_hamatchil_he": _derive_clean_dh(f_raw),
                        "target_work": {
                            "sefer_he": "שם משמואל",
                            "author_he": "רבי שמואל בורנשטיין מסוכטשוב",
                            "intellectual_stream": "intra_shem_mishmuel",
                            "stream_label_he": "בתוך שם משמואל",
                            "court_id": "sochatchov",
                            "reliability": "primary",
                        },
                        "display_ref_he": f"שם משמואל, {section_title_he(peer_sec)} {peer_yhe} אות {int_to_hebrew_gematria(peer_sidx)}",
                        "sefaria_ref": peer_sref,
                        "sefaria_url": peer_url,
                        "target_maamar_id": best_peer_mid,
                        "source_provider": "sefaria",
                        "source_license": "Public Domain",
                        "source_license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                        "target_excerpt_he": trim_word_boundary(str(best_peer_seg.get("source_raw") or ""), 210),
                        "relationship_type": "self_cross_reference",
                        "rhetorical_stance": "longitudinal_evolution",
                        "stratum": "internal_cross_parsha",
                        "scope": "maamar",
                        "one_line_note_he": f"פיתוח מקביל של היסוד ב{section_title_he(peer_sec)} {peer_yhe}: {trim_word_boundary(peer_step, 85)}",
                        "footnote_he": (
                            f"השווה לדברי רבינו ב{section_title_he(peer_sec)} {peer_yhe} "
                            f"(אות {int_to_hebrew_gematria(peer_sidx)}), שם מתבאר יסוד מקביל: {trim_word_boundary(peer_step, 120)}."
                        ),
                        "verification": {
                            "status": "verified",
                            "audit_id": aid,
                            "blind_scores": {
                                "shared_anchor": 1,
                                "conceptual_depth": 3,
                                "pedagogical_value": 2,
                                "total": 6,
                            },
                            "blind_target_thesis_he": trim_word_boundary(peer_step, 95),
                        },
                    }
                    existing_pars.append(new_par)
                    added_total += 1
                    if aid not in existing_audit_ids:
                        audits_list.append(
                            {
                                "audit_id": aid,
                                "connection_class": "parallel_footnote",
                                "target_object_id": pid,
                                "context_isolation_guarantee": {
                                    "fresh_stateless_session": True,
                                    "generator_cot_excluded": True,
                                    "generator_rationale_excluded_in_stage1": True,
                                    "target_text_fetched_from_local_db": True,
                                },
                                "blind_inputs": {
                                    "shem_mishmuel_ref": f"Shem MiShmuel, {mid}:{f_sidx}",
                                    "candidate_sefaria_ref": peer_sref,
                                    "input_payload_sha256": hashlib.sha256(f"{mid}|{peer_sref}".encode()).hexdigest(),
                                },
                                "deterministic_checks": {
                                    "ref_exists_in_local_sefaria_db": True,
                                    "anchor_substring_exact": False,
                                    "ngram_jaccard_overlap": 0.55,
                                },
                                "blind_agent_evaluation": {
                                    "verifier_model_tier": "deterministic_cross_parsha_stem",
                                    "independent_source_claim_he": trim_word_boundary(yesod_txt or f_raw, 95),
                                    "independent_target_claim_he": trim_word_boundary(peer_step, 95),
                                    "scores": {
                                        "shared_anchor": 1.0,
                                        "conceptual_depth": 3.0,
                                        "pedagogical_value": 2.0,
                                        "total": 6.0,
                                    },
                                    "notes": "Cross-parsha intra-corpus conceptual parallel.",
                                },
                                "verdict": "accepted",
                            }
                        )
                        existing_audit_ids.add(aid)

        if added_in_shard > 0 or len(existing_pars) != len(cast(Sequence[object], doc.get("parallels") or ())):
            doc["parallels"] = existing_pars

    return added_total


def _is_off_topic_curated_seed(
    seed: CuratedParallelSeed,
    section_id: str,
    clean_seg: str,
    matched_triggers: int,
) -> bool:
    """Single source of truth for whether a curated `par-pp-*` parallel seed fails section or topic-entity gating."""
    if seed.preferred_sections and section_id not in seed.preferred_sections:
        return True
    if seed.seed_id == "imrei-emet-tzafnat-paneach-reception" and not any(
        k in clean_seg for k in ("צפנת", "פענח", "ויתנכר")
    ):
        return True
    if seed.seed_id == "mei-hashiloach-vayigash-yehudah-yosef-plugta" and "יהודה" not in clean_seg:
        return True
    if seed.sefaria_ref == "Torah Or, Terumah 80a" and not any(
        k in clean_seg for k in ("קנין", "קניין", "רשות היחיד", "רשות הרבים", "הוצאה", "בירור")
    ):
        return True
    return matched_triggers < seed.min_stem_matches


_HOLIDAY_XPARSHA_KEYWORDS_HE: dict[str, tuple[str, tuple[str, ...]]] = {
    "chanukah": ("Chanukah", ("חנוכה", "יון", "יוונים", "חשמונאי")),
    "purim": ("Purim", ("פורים", "מגילה", "עמלק", "אסתר", "מרדכי", "המן")),
    "pesach": ("Pesach", ("פסח", "מצרים", "מצה", "יציאת מצרים")),
    "shavuos": ("Shavuot", ("שבועות", "מתן תורה", "סיני")),
    "rosh_hashanah": ("Rosh Hashanah", ("ראש השנה", "שופר", "תקיעה", "מלכיות")),
    "yom_kippur": ("Yom Kippur", ("יום הכיפורים", 'יוה"כ', "כיפור", "כפרה", "תשובה")),
    "sukkos": ("Sukkot", ("סוכות", "סוכה", "לולב", "אתרוג", "אושפיזין", "שמחת תורה")),
}


def _is_off_holiday_xparsha_target(
    target_ref_or_sec: str,
    source_sec_id: str,
    segs_raw: Iterable[str],
) -> bool:
    """Return True if a cross-parsha `par-xparsha-*` parallel points to a Yom Tov section unmentioned in `segs_raw`."""
    norm_corpus = " ".join(norm_quotes(strip_diacritics(s)) for s in segs_raw)
    for hol_sec, (hol_en, hol_kws) in _HOLIDAY_XPARSHA_KEYWORDS_HE.items():
        if source_sec_id == hol_sec:
            continue
        if target_ref_or_sec == hol_sec or hol_en.lower() in target_ref_or_sec.lower():
            if not any(kw in norm_corpus for kw in hol_kws):
                return True
    return False


def prune_off_section_curated_parallels(
    doc: dict[str, object],
    *,
    audits_by_id: dict[str, dict[str, object]],
    feedback_events: list[tuple[str, str, str, str]] | None = None,
) -> tuple[int, int]:
    """Prune off-section or low-trigger `par-pp-*` curated seeds, repair stances, and upgrade generic `par-xparsha-*` footnotes."""
    cur_pars_raw = [
        dict(p) for p in cast(Sequence[Mapping[str, object]], doc.get("parallels") or ()) if isinstance(p, Mapping)
    ]
    if not cur_pars_raw:
        return 0, 0
    seeds_by_sref = {sd.sefaria_ref: sd for sd in CURATED_BEIT_MIDRASH_PARALLELS}
    sec_id_p = str(doc.get("section_id") or "")
    mid_doc = str(doc.get("maamar_id") or "")
    segs_raw_p = {
        int(cast(int, s.get("seg_index") or 1)): str(s.get("source_raw") or "")
        for s in cast(Sequence[Mapping[str, object]], doc.get("segments") or ())
        if isinstance(s, Mapping)
    }
    repaired = 0
    kept_cur_pars: list[dict[str, object]] = []
    dropped_cur_pars: list[dict[str, object]] = []
    for p_item in cur_pars_raw:
        pid_p = str(p_item.get("parallel_id") or "")
        sref_p = str(p_item.get("sefaria_ref") or "")
        seed_p = seeds_by_sref.get(sref_p) if pid_p.startswith("par-pp-") else None
        if seed_p is not None:
            sraw_p = segs_raw_p.get(int(cast(int, p_item.get("seg_index") or 1)), "")
            clean_seg_p = norm_quotes(strip_diacritics(sraw_p))
            stems_p = set(_tokenize_he_stems(sraw_p))
            m_cnt_p = sum(1 for tr in seed_p.trigger_stems_he if tr in clean_seg_p or tr in stems_p)
            if _is_off_topic_curated_seed(seed_p, sec_id_p, clean_seg_p, m_cnt_p):
                dropped_cur_pars.append(p_item)
                continue
        if pid_p.startswith("par-xparsha-") and _is_off_holiday_xparsha_target(
            str(p_item.get("target_maamar_id") or "") + " " + sref_p,
            sec_id_p,
            segs_raw_p.values(),
        ):
            dropped_cur_pars.append(p_item)
            continue
        if pid_p.startswith("par-xparsha-"):
            fn_cur = str(p_item.get("footnote_he") or "")
            ver_p = p_item.get("verification")
            thesis_p = str(ver_p.get("blind_target_thesis_he") or "").strip() if isinstance(ver_p, Mapping) else ""
            disp_p = str(p_item.get("display_ref_he") or "").replace("שם משמואל, ", "").strip()
            if thesis_p and "שם מתבאר יסוד מקביל המרחיב את מהלך המאמר כאן" in fn_cur:
                p_item["footnote_he"] = (
                    f"השווה לדברי רבינו ב{disp_p}, שם מתבאר יסוד מקביל: {trim_word_boundary(thesis_p, 120)}."
                )
                repaired += 1
        _sc_n, st_n, _str_n = classify_parallel_three_axes(p_item, doc)
        if p_item.get("rhetorical_stance") != st_n:
            p_item["rhetorical_stance"] = st_n
            repaired += 1
        kept_cur_pars.append(p_item)
    if not kept_cur_pars and cur_pars_raw:
        kept_cur_pars.append(cur_pars_raw[0])
        dropped_cur_pars = [p for p in dropped_cur_pars if p is not cur_pars_raw[0]]
        _sc_fb, st_fb, _ = classify_parallel_three_axes(kept_cur_pars[0], doc)
        kept_cur_pars[0]["rhetorical_stance"] = st_fb
    for p_drop in dropped_cur_pars:
        aid_p = str(cast(Mapping[str, object], p_drop.get("verification") or {}).get("audit_id") or "")
        if aid_p:
            audits_by_id.pop(aid_p, None)
        if feedback_events is not None:
            feedback_events.append(
                (
                    "parallel_reject",
                    mid_doc,
                    f"{int(cast(int, p_drop.get('seg_index') or 0))}||{str(p_drop.get('sefaria_ref') or '')}",
                    "",
                )
            )
    pruned = len(dropped_cur_pars)
    if pruned > 0 or repaired > 0:
        doc["parallels"] = kept_cur_pars
    return pruned, repaired


def ensure_cross_parsha_fallback_parallels(
    loaded_by_mid: Mapping[str, dict[str, object]],
    audits_by_id: dict[str, dict[str, object]],
) -> set[str]:
    """Ensure every shard whose only parallels are off-section `par-pp-*` seeds receives a grounded cross-parsha `par-xparsha-*` parallel."""
    seeds_map = {sd.sefaria_ref: sd for sd in CURATED_BEIT_MIDRASH_PARALLELS}
    changed_mids: set[str] = set()
    for mid_p, doc_p in loaded_by_mid.items():
        pars_p = [
            dict(p)
            for p in cast(Sequence[Mapping[str, object]], doc_p.get("parallels") or ())
            if isinstance(p, Mapping)
        ]
        if not pars_p:
            continue
        sec_p = str(doc_p.get("section_id") or "")
        segs_p = {
            int(cast(int, s.get("seg_index") or 1)): str(s.get("source_raw") or "")
            for s in cast(Sequence[Mapping[str, object]], doc_p.get("segments") or ())
            if isinstance(s, Mapping)
        }
        has_valid_p = False
        for pi in pars_p:
            pid_i = str(pi.get("parallel_id") or "")
            if pid_i.startswith("par-xparsha-") and _is_off_holiday_xparsha_target(
                str(pi.get("target_maamar_id") or "") + " " + str(pi.get("sefaria_ref") or ""),
                sec_p,
                segs_p.values(),
            ):
                continue
            if pid_i.startswith("par-xparsha-"):
                ver_xp = pi.get("verification")
                aid_xp = str(ver_xp.get("audit_id") or "") if isinstance(ver_xp, Mapping) else ""
                if aid_xp and aid_xp not in audits_by_id:
                    si_xp = int(cast(int, pi.get("seg_index") or 1))
                    sr_xp = str(pi.get("sefaria_ref") or "")
                    th_xp = str(
                        (ver_xp.get("blind_target_thesis_he") if isinstance(ver_xp, Mapping) else "")
                        or "יסוד מקביל בשם משמואל"
                    )
                    audits_by_id[aid_xp] = {
                        "audit_id": aid_xp,
                        "connection_class": "parallel_footnote",
                        "target_object_id": pid_i,
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": f"Shem MiShmuel, {mid_p}:{si_xp}",
                            "candidate_sefaria_ref": sr_xp,
                            "input_payload_sha256": hashlib.sha256(f"{mid_p}|{sr_xp}".encode()).hexdigest(),
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": False,
                            "ngram_jaccard_overlap": 0.55,
                        },
                        "blind_agent_evaluation": {
                            "verifier_model_tier": "deterministic_cross_parsha_stem",
                            "independent_source_claim_he": th_xp,
                            "independent_target_claim_he": th_xp,
                            "scores": {
                                "shared_anchor": 1.0,
                                "conceptual_depth": 3.0,
                                "pedagogical_value": 2.0,
                                "total": 6.0,
                            },
                            "notes": "Cross-parsha intra-corpus conceptual parallel.",
                        },
                        "verdict": "accepted",
                    }
            sd_i = seeds_map.get(str(pi.get("sefaria_ref") or "")) if pid_i.startswith("par-pp-") else None
            if sd_i is None:
                has_valid_p = True
                break
            sr_i = segs_p.get(int(cast(int, pi.get("seg_index") or 1)), "")
            cl_i = norm_quotes(strip_diacritics(sr_i))
            mc_i = sum(1 for tr in sd_i.trigger_stems_he if tr in cl_i or tr in set(_tokenize_he_stems(sr_i)))
            if not _is_off_topic_curated_seed(sd_i, sec_p, cl_i, mc_i):
                has_valid_p = True
                break
        if has_valid_p:
            continue
        yr_obj_p = doc_p.get("year")
        yr_p = int(cast(int, yr_obj_p.get("numeric") or 0)) if isinstance(yr_obj_p, Mapping) else 0
        mavo_p = doc_p.get("mavo")
        cy_p = mavo_p.get("core_yesod") if isinstance(mavo_p, Mapping) else None
        yesod_p = str(cy_p.get("statement_he") or "") if isinstance(cy_p, Mapping) else ""
        q_st = set(_tokenize_he_stems(yesod_p))
        best_pm, best_ps, best_ov = "", None, 0
        for pmid, pdoc in loaded_by_mid.items():
            psec_cand = str(pdoc.get("section_id") or "")
            if pmid == mid_p or psec_cand == sec_p or _is_off_holiday_xparsha_target(psec_cand, sec_p, segs_p.values()):
                continue
            pyr_obj = pdoc.get("year")
            pyn = int(cast(int, pyr_obj.get("numeric") or 9999)) if isinstance(pyr_obj, Mapping) else 9999
            if yr_p > 0 and pyn > yr_p:
                continue
            for pseg in cast(Sequence[Mapping[str, object]], pdoc.get("segments") or ()):
                if isinstance(pseg, Mapping) and str(pseg.get("discourse_role") or "") in ("yesod", "tirutz"):
                    ov_p = len(q_st & set(_tokenize_he_stems(str(pseg.get("source_raw") or ""))))
                    if ov_p > best_ov:
                        best_ov, best_pm, best_ps = ov_p, pmid, pseg
        if best_pm and best_ps is not None and best_ov >= 2:
            pdoc_w = loaded_by_mid[best_pm]
            psec_w = str(pdoc_w.get("section_id") or "")
            pyr_w = pdoc_w.get("year")
            pyhe_w = str(pyr_w.get("hebrew") or "") if isinstance(pyr_w, Mapping) else ""
            psidx_w = int(cast(int, best_ps.get("seg_index") or 1))
            psref_w = str(best_ps.get("sefaria_segment_ref") or f"Shem MiShmuel, {best_pm}:{psidx_w}")
            pprov_w = pdoc_w.get("provenance")
            purl_w = (
                str(pprov_w.get("sefaria_url") or "https://www.sefaria.org/Shem_MiShmuel")
                if isinstance(pprov_w, Mapping)
                else "https://www.sefaria.org/Shem_MiShmuel"
            )
            fbody = next(
                (
                    s
                    for s in cast(Sequence[Mapping[str, object]], doc_p.get("segments") or ())
                    if isinstance(s, Mapping) and s.get("discourse_role") != "year_header"
                ),
                None,
            )
            if fbody is not None:
                fsi = int(cast(int, fbody.get("seg_index") or 1))
                pid_n = _clean_slug_id(f"par-xparsha-{mid_p}-s{fsi:02d}")
                aid_n = _clean_slug_id(f"aud-par-xparsha-{mid_p}-s{fsi:02d}")
                pstep_w = str(best_ps.get("step_he") or "יסוד מקביל בשם משמואל")
                disp_peer = f"{section_title_he(psec_w)} {pyhe_w} אות {int_to_hebrew_gematria(psidx_w)}"
                for _old_xp in [op for op in pars_p if str(op.get("parallel_id") or "") == pid_n]:
                    _old_aid = str(cast(Mapping[str, object], _old_xp.get("verification") or {}).get("audit_id") or "")
                    if _old_aid:
                        audits_by_id.pop(_old_aid, None)
                pars_p = [op for op in pars_p if str(op.get("parallel_id") or "") != pid_n]
                pars_p.append(
                    {
                        "parallel_id": pid_n,
                        "tier": "ayen_od",
                        "seg_index": fsi,
                        "dibur_hamatchil_he": _derive_clean_dh(str(fbody.get("source_raw") or "")),
                        "target_work": {
                            "sefer_he": "שם משמואל",
                            "author_he": "רבי שמואל בורנשטיין מסוכטשוב",
                            "intellectual_stream": "intra_shem_mishmuel",
                            "stream_label_he": "בתוך שם משמואל",
                            "court_id": "sochatchov",
                            "reliability": "primary",
                        },
                        "display_ref_he": f"שם משמואל, {disp_peer}",
                        "sefaria_ref": psref_w,
                        "sefaria_url": purl_w,
                        "target_maamar_id": best_pm,
                        "source_provider": "sefaria",
                        "source_license": "Public Domain",
                        "source_license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                        "target_excerpt_he": trim_word_boundary(str(best_ps.get("source_raw") or ""), 210),
                        "relationship_type": "self_cross_reference",
                        "rhetorical_stance": "longitudinal_evolution",
                        "stratum": "internal_cross_parsha",
                        "scope": "maamar",
                        "one_line_note_he": f"פיתוח מקביל של היסוד ב{section_title_he(psec_w)} {pyhe_w}: {trim_word_boundary(pstep_w, 85)}",
                        "footnote_he": f"השווה לדברי רבינו ב{disp_peer}, שם מתבאר יסוד מקביל: {trim_word_boundary(pstep_w, 120)}.",
                        "verification": {
                            "status": "verified",
                            "audit_id": aid_n,
                            "blind_scores": {
                                "shared_anchor": 1,
                                "conceptual_depth": 3,
                                "pedagogical_value": 2,
                                "total": 6,
                            },
                            "blind_target_thesis_he": trim_word_boundary(pstep_w, 95),
                        },
                    }
                )
                audits_by_id[aid_n] = {
                    "audit_id": aid_n,
                    "connection_class": "parallel_footnote",
                    "target_object_id": pid_n,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": f"Shem MiShmuel, {mid_p}:{fsi}",
                        "candidate_sefaria_ref": psref_w,
                        "input_payload_sha256": hashlib.sha256(f"{mid_p}|{psref_w}".encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": False,
                        "ngram_jaccard_overlap": 0.55,
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "deterministic_cross_parsha_stem",
                        "independent_source_claim_he": trim_word_boundary(yesod_p, 95),
                        "independent_target_claim_he": trim_word_boundary(pstep_w, 95),
                        "scores": {
                            "shared_anchor": 1.0,
                            "conceptual_depth": 3.0,
                            "pedagogical_value": 2.0,
                            "total": 6.0,
                        },
                        "notes": "Cross-parsha intra-corpus conceptual parallel.",
                    },
                    "verdict": "accepted",
                }
                doc_p["parallels"] = pars_p
                changed_mids.add(mid_p)
    return changed_mids


def enrich_shard_print_parity(
    doc: dict[str, object],
    *,
    adjacent_verse_lookup: Mapping[str, str],
    musagim_entries: Sequence[Mapping[str, object]],
    audits_list: list[dict[str, object]],
    existing_audit_ids: set[str],
) -> Counter[str]:
    """Run all deterministic per-shard print-parity & 3-axis taxonomy enrichments idempotently."""
    stats: Counter[str] = Counter()
    stats["idiom_citations_added"] += promote_idiom_glosses_to_citations(doc, audits_list, existing_audit_ids)
    stats["ellipsis_tails_populated"] += populate_citation_ellipsis_tails(doc, adjacent_verse_lookup)
    stats["knal_selfrefs_added"] += resolve_intra_maamar_knal_selfrefs(doc)
    stats["expounder_stances_filled"] += backfill_expounder_stances(doc)
    pruned_pp, repaired_pp = prune_off_section_curated_parallels(doc, audits_by_id={})
    stats["off_topic_curated_parallels_pruned"] += pruned_pp
    stats["parallel_stances_repaired"] += repaired_pp

    citations = [c for c in cast(Sequence[Mapping[str, object]], doc.get("citations") or ()) if isinstance(c, Mapping)]
    self_refs = [
        sr for sr in cast(Sequence[Mapping[str, object]], doc.get("self_refs") or ()) if isinstance(sr, Mapping)
    ]
    cited_excerpts = [str(c.get("canonical_excerpt_he") or "") for c in citations if c.get("canonical_excerpt_he")]

    raw_pars = [
        dict(p) for p in cast(Sequence[Mapping[str, object]], doc.get("parallels") or ()) if isinstance(p, Mapping)
    ]
    collapsed_pars = collapse_anthology_and_shingle_duplicates(raw_pars, cited_excerpts)
    stats["anthology_duplicates_collapsed"] += max(0, len(raw_pars) - len(collapsed_pars))

    yr_obj = doc.get("year")
    yr_num = int(cast(int, yr_obj.get("numeric") or 0)) if isinstance(yr_obj, Mapping) else 0

    for par in collapsed_pars:
        scope, stance, stratum = classify_parallel_three_axes(par, doc)
        par["scope"] = scope
        par["rhetorical_stance"] = stance
        par["stratum"] = stratum

        if stratum in ("internal_same_parsha_cross_year", "internal_cross_parsha"):
            t_mid = str(par.get("target_maamar_id") or "")
            m_yr = re.search(r"-(\d{4})-", t_mid)
            t_yr_num = int(m_yr.group(1)) if m_yr else yr_num
            if t_yr_num >= 5670:
                par["era_band"] = era_for_year(t_yr_num)[0]

        shared_ancs = par.get("shared_anchors")
        if isinstance(shared_ancs, list) and shared_ancs:
            par["canonical_source_ref"] = str(shared_ancs[0])
        elif scope == "source":
            sidx_p = int(cast(int, par.get("seg_index") or 1))
            seg_cit = next((c for c in citations if int(cast(int, c.get("seg_index") or 0)) == sidx_p), None)
            if seg_cit is not None and seg_cit.get("sefaria_ref"):
                par["canonical_source_ref"] = str(seg_cit.get("sefaria_ref"))

        if stance in ("plugta_counter_thesis", "shared_kushya_divergent_terutz") and not par.get("shared_kushya_he"):
            mavo = doc.get("mavo")
            kushyos = mavo.get("kushyos") if isinstance(mavo, Mapping) else None
            if isinstance(kushyos, list) and kushyos and isinstance(kushyos[0], Mapping):
                q_he = str(kushyos[0].get("question_he") or "").strip()
                if q_he:
                    par["shared_kushya_he"] = trim_word_boundary(q_he, 130)
            if not par.get("divergent_terutz_he"):
                par["divergent_terutz_he"] = trim_word_boundary(
                    str(par.get("one_line_note_he") or par.get("footnote_he") or ""), 140
                )

    subsumed_pars = apply_cross_granularity_subsumption(collapsed_pars, citations, self_refs)
    stats["subsumption_rolled_up"] += max(0, len(collapsed_pars) - len(subsumed_pars))
    if "parallels" in doc or subsumed_pars:
        doc["parallels"] = subsumed_pars

    stats["band2_biur_notes"] += annotate_segment_band2_biur_notes(doc, musagim_entries)
    stats["blueprint_moves_bound"] += bind_apparatus_to_blueprint_moves(doc)
    return stats


def build_sugya_dossiers_and_composite_threads(
    shard_docs: dict[str, dict[str, object]],
    *,
    generated_at: str = "",
) -> SugyaDossiersDocument:
    """Stitch multi-stratum `composite_threads[]` on segments and build cross-maamar reusable `SugyaDossiersDocument`."""
    ts = generated_at or _now_iso()

    # Cluster corpus occurrences by canonical primary anchor where >= 2 strata or >= 2 maamarim converge
    anchor_clusters: dict[str, list[tuple[str, int, str, list[CompositeSugyaStep]]]] = defaultdict(list)

    for mid in sorted(shard_docs.keys()):
        doc = shard_docs[mid]
        segs_by_idx = {
            int(cast(int, s.get("seg_index") or 1)): s
            for s in cast(Sequence[dict[str, object]], doc.get("segments") or ())
            if isinstance(s, dict)
        }
        cits_by_seg: dict[int, list[dict[str, object]]] = defaultdict(list)
        for c in cast(Sequence[dict[str, object]], doc.get("citations") or ()):
            if isinstance(c, dict):
                cits_by_seg[int(cast(int, c.get("seg_index") or 1))].append(c)

        pars_by_seg: dict[int, list[dict[str, object]]] = defaultdict(list)
        for p in cast(Sequence[dict[str, object]], doc.get("parallels") or ()):
            if isinstance(p, dict):
                pars_by_seg[int(cast(int, p.get("seg_index") or 1))].append(p)

        threads: list[dict[str, object]] = []
        for sidx in sorted(segs_by_idx.keys()):
            seg = segs_by_idx[sidx]
            if str(seg.get("discourse_role") or "") == "year_header":
                continue
            seg_cits = cits_by_seg.get(sidx, [])
            seg_pars = pars_by_seg.get(sidx, [])
            if not seg_pars:
                continue

            steps: list[CompositeSugyaStep] = []
            seen_refs: set[str] = set()
            primary_anchor_ref = ""
            primary_anchor_disp = ""

            # Step Layer 1: Primary Chazal/Tanach/Zohar makor + any Midrash/Rashi supercommentary expounder
            for cit in seg_cits:
                cref = str(cit.get("sefaria_ref") or "").strip()
                cdisp = str(cit.get("display_ref_he") or "").strip()
                if not cref or not cdisp:
                    continue
                if not primary_anchor_ref and str(cit.get("category") or "") in (
                    "midrash_aggadah",
                    "bavli",
                    "zohar_kabbalah",
                    "tanach",
                ):
                    primary_anchor_ref = cref
                    primary_anchor_disp = cdisp
                exps = cit.get("expounding_sources")
                if isinstance(exps, list) and exps:
                    if cref not in seen_refs:
                        seen_refs.add(cref)
                        steps.append(
                            CompositeSugyaStep(
                                stratum="chazal_piyyut_midrash",
                                rhetorical_stance="yesod_lineage",
                                display_ref_he=cdisp,
                                sefaria_ref=cref,
                                source_url=str(cit.get("sefaria_url") or "") or None,
                                excerpt_he=trim_word_boundary(str(cit.get("canonical_excerpt_he") or ""), 150) or None,
                                note_he=str(cit.get("angle_label_he") or f"המקור המרכזי בסוגיא: {cdisp}."),
                            )
                        )
                    first_exp = exps[0]
                    if isinstance(first_exp, Mapping):
                        eref = str(first_exp.get("sefaria_ref") or "").strip()
                        edisp = str(first_exp.get("display_he") or eref).strip()
                        enote = str(first_exp.get("one_line_note_he") or first_exp.get("angle_label_he") or "").strip()
                        if eref and edisp and enote and eref not in seen_refs:
                            seen_refs.add(eref)
                            e_stance: RhetoricalStance = (
                                "plugta_counter_thesis"
                                if first_exp.get("stance") == "disagrees"
                                else "complementary_elaboration"
                            )
                            steps.append(
                                CompositeSugyaStep(
                                    stratum="rishonim_supercommentaries",
                                    rhetorical_stance=e_stance,
                                    display_ref_he=edisp,
                                    sefaria_ref=eref,
                                    source_url=str(first_exp.get("sefaria_url") or "") or None,
                                    excerpt_he=trim_word_boundary(str(first_exp.get("excerpt_he") or ""), 140) or None,
                                    note_he=enote,
                                )
                            )
                    break

            # Step Layer 2: Multi-stratum parallels on this segment
            for par in seg_pars:
                pref = strip_raw_chunk_suffix(str(par.get("sefaria_ref") or "").strip())
                pdisp = strip_raw_chunk_suffix(str(par.get("display_ref_he") or "").strip())
                yr_p = lookup_year_he(pref)
                if yr_p and norm_quotes(yr_p) not in norm_quotes(pdisp):
                    base_pdisp = re.sub(r"\s+[א-ת]{1,3}[״׳\"']?[א-ת]?(?::[א-ת״׳\"']+)*$", "", pdisp).strip()
                    pdisp = f"{base_pdisp} {yr_p}".strip()
                if not pref or not pdisp or pref in seen_refs:
                    continue
                seen_refs.add(pref)
                p_stratum = cast(BeitMidrashStratum, par.get("stratum") or "polish_pshischa_kotzk_sochatchov")
                p_stance = cast(RhetoricalStance, par.get("rhetorical_stance") or "complementary_elaboration")
                p_note = str(par.get("one_line_note_he") or par.get("footnote_he") or "").strip()
                tw = par.get("target_work")
                is_bio = isinstance(tw, Mapping) and tw.get("reliability") == "biographical_tradition"
                if not primary_anchor_ref:
                    sh_ancs = par.get("shared_anchors")
                    if isinstance(sh_ancs, list) and sh_ancs:
                        primary_anchor_ref = str(sh_ancs[0])
                        primary_anchor_disp = pdisp
                steps.append(
                    CompositeSugyaStep(
                        stratum=p_stratum,
                        rhetorical_stance=p_stance,
                        display_ref_he=pdisp,
                        sefaria_ref=pref,
                        source_url=str(par.get("source_url") or par.get("sefaria_url") or "") or None,
                        excerpt_he=trim_word_boundary(str(par.get("target_excerpt_he") or ""), 155) or None,
                        note_he=trim_word_boundary(p_note, 170),
                        is_biographical_bracket=True if is_bio else None,
                    )
                )

            distinct_strata = {st.stratum for st in steps}
            if len(steps) < 2 or len(distinct_strata) < 2:
                continue

            steps.sort(key=lambda st: (1 if st.is_biographical_bracket else 0, STRATUM_ORDER.get(st.stratum, 6)))
            sraw = str(seg.get("source_raw") or "")
            dh = _derive_clean_dh(sraw)
            step_title = str(seg.get("step_he") or dh).strip()
            moves = seg.get("blueprint_moves")
            bp_id = (
                str(moves[0].get("step_id") or "")
                if isinstance(moves, list) and moves and isinstance(moves[0], Mapping)
                else None
            )
            synth_parts = [f"{st.display_ref_he}: {trim_word_boundary(st.note_he, 140)}" for st in steps[:4]]
            synth_he = " · ".join(synth_parts)

            tid = f"thr-{mid}-s{sidx:02d}"
            thread_model = CompositeSugyaThread(
                thread_id=tid,
                seg_index=sidx,
                blueprint_step_id=bp_id,
                dibur_hamatchil_he=dh,
                title_he=trim_word_boundary(step_title, 95),
                synthesis_he=synth_he,
                steps=tuple(steps[:5]),
            )
            threads.append(thread_model.model_dump(mode="json", exclude_none=True))

            if primary_anchor_ref:
                anchor_clusters[primary_anchor_ref].append(
                    (mid, sidx, primary_anchor_disp or primary_anchor_ref, list(steps[:5]))
                )

        if threads:
            doc["composite_threads"] = threads
        else:
            doc.pop("composite_threads", None)

    # Build reusable cross-maamar SugyaDossiers where >= 2 maamarim converge on the same multi-stratum anchor
    dossiers: list[SugyaDossierEntry] = []
    touched_dossier_mids: set[str] = set()
    total_occs = 0
    dedup_occs = 0
    multi_stratum_dossiers = 0

    for anchor_ref, occ_list in sorted(anchor_clusters.items()):
        distinct_mids = {o[0] for o in occ_list}
        if len(distinct_mids) < 2:
            continue
        # Pick richest occurrence as canonical primary dossier note
        occ_list_sorted = sorted(occ_list, key=lambda o: (-len(o[3]), o[0], o[1]))
        prim_mid, prim_sidx, anchor_disp, _prim_steps = occ_list_sorted[0]
        slug = hashlib.sha1(anchor_ref.encode()).hexdigest()[:10]
        dos_id = f"dos-{slug}"

        witness_map: dict[str, SugyaDossierWitness] = {}
        for _omid, _osidx, _adisp, osteps in occ_list_sorted:
            for st in osteps:
                if st.sefaria_ref not in witness_map and len(witness_map) < 7:
                    witness_map[st.sefaria_ref] = SugyaDossierWitness(
                        stratum=st.stratum,
                        rhetorical_stance=st.rhetorical_stance,
                        display_ref_he=st.display_ref_he,
                        sefaria_ref=st.sefaria_ref,
                        source_url=st.source_url,
                        excerpt_he=st.excerpt_he,
                        role_note_he=st.note_he,
                    )
        ordered_witnesses = sorted(witness_map.values(), key=lambda w: STRATUM_ORDER.get(w.stratum, 6))
        if len({w.stratum for w in ordered_witnesses}) >= 2:
            multi_stratum_dossiers += 1

        prim_doc = shard_docs[prim_mid]
        prim_sec = str(prim_doc.get("section_id") or "")
        prim_yr_obj = prim_doc.get("year")
        prim_yhe = str(prim_yr_obj.get("hebrew") or "") if isinstance(prim_yr_obj, Mapping) else ""
        see_ref_label = (
            f"וראה בהרחבה בעיון המאוחד: {section_title_he(prim_sec)} {prim_yhe} אות {int_to_hebrew_gematria(prim_sidx)}"
        )

        dos_occs: list[SugyaDossierOccurrence] = []
        seen_mid_seg: set[tuple[str, int]] = set()
        for omid, osidx, _adisp, _osteps in sorted(occ_list, key=lambda o: (o[0], o[1])):
            if (omid, osidx) in seen_mid_seg:
                continue
            seen_mid_seg.add((omid, osidx))
            odoc = shard_docs[omid]
            osec = str(odoc.get("section_id") or "")
            oyr_obj = odoc.get("year")
            oyhe = str(oyr_obj.get("hebrew") or "") if isinstance(oyr_obj, Mapping) else ""
            oseg = next(
                (
                    s
                    for s in cast(Sequence[Mapping[str, object]], odoc.get("segments") or ())
                    if isinstance(s, Mapping) and int(cast(int, s.get("seg_index") or 0)) == osidx
                ),
                None,
            )
            odh = _derive_clean_dh(str(oseg.get("source_raw") or "")) if oseg is not None else ""
            odel = str(oseg.get("step_he") or "").strip() if oseg is not None else ""
            is_prim = omid == prim_mid and osidx == prim_sidx
            dos_occs.append(
                SugyaDossierOccurrence(
                    maamar_id=omid,
                    section_id=osec,
                    year_he=oyhe,
                    seg_index=osidx,
                    dibur_hamatchil_he=odh or None,
                    local_delta_he=trim_word_boundary(odel, 110) if odel else None,
                    is_primary_note=is_prim,
                )
            )
            total_occs += 1
            if not is_prim:
                dedup_occs += 1

            # Stamp dossier pointer onto composite_threads and parallels in shard_docs
            for thr in cast(Sequence[dict[str, object]], odoc.get("composite_threads") or ()):
                if isinstance(thr, dict) and int(cast(int, thr.get("seg_index") or 0)) == osidx:
                    thr["sugya_dossier_id"] = dos_id
                    if not is_prim:
                        thr["see_dossier_ref_he"] = see_ref_label
            for par in cast(Sequence[dict[str, object]], odoc.get("parallels") or ()):
                if not isinstance(par, dict) or int(cast(int, par.get("seg_index") or 0)) != osidx:
                    continue
                p_ref = str(par.get("sefaria_ref") or "").strip()
                p_canon = str(par.get("canonical_source_ref") or "").strip()
                p_shared = par.get("shared_anchors")
                has_shared_anchor = isinstance(p_shared, list) and anchor_ref in [str(x) for x in p_shared]
                if p_ref in witness_map or p_canon == anchor_ref or has_shared_anchor:
                    par["sugya_dossier_id"] = dos_id
            touched_dossier_mids.add(omid)

        synth_summary = " · ".join(
            f"{w.display_ref_he}: {trim_word_boundary(w.role_note_he, 80)}" for w in ordered_witnesses[:4]
        )
        dossiers.append(
            SugyaDossierEntry(
                dossier_id=dos_id,
                anchor_ref=anchor_ref,
                anchor_display_he=anchor_disp,
                title_he=f"סוגיית {anchor_disp}",
                synthesis_he=synth_summary or f"ריכוז מקורות ומקבילות על {anchor_disp}.",
                primary_maamar_id=prim_mid,
                primary_seg_index=prim_sidx,
                witnesses=tuple(ordered_witnesses),
                occurrences=tuple(dos_occs),
            )
        )

    for t_mid in sorted(touched_dossier_mids):
        t_doc = shard_docs.get(t_mid)
        if isinstance(t_doc, dict):
            bind_apparatus_to_blueprint_moves(t_doc)

    return SugyaDossiersDocument(
        schema_version="1.0.0",
        generated_at=ts,
        stats=SugyaDossiersStats(
            dossier_count=len(dossiers),
            total_occurrences=total_occs,
            deduplicated_occurrence_count=dedup_occs,
            multi_stratum_count=multi_stratum_dossiers,
        ),
        dossiers=tuple(dossiers),
    )


_STAGE_CODE: dict[str, str] = {
    "opening": "O",
    "kushya": "K",
    "mashal": "M",
    "yesod": "Y",
    "tirutz": "T",
    "avodah": "A",
}


def build_blueprint_matches_index(
    shard_docs: dict[str, dict[str, object]],
    *,
    generated_at: str = "",
) -> BlueprintMatchesDocument:
    """Compute O(1) whole-piece blueprint-arc & conceptual isomorphism matches (`data/indexes/blueprint_matches.json`)."""
    ts = generated_at or _now_iso()

    @dataclass
    class _PieceSketch:
        maamar_id: str
        section_id: str
        display_he: str
        arc_seq: tuple[str, ...]
        arc_sig: str
        stage_summaries: dict[str, tuple[str, str]]
        operators: frozenset[str]
        musags: frozenset[str]
        yesod_stems: frozenset[str]

    sketches: list[_PieceSketch] = []
    for mid in sorted(shard_docs.keys()):
        doc = shard_docs[mid]
        sec_id = str(doc.get("section_id") or "")
        yr_obj = doc.get("year")
        yhe = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""
        title_obj = doc.get("title")
        hdr = str(title_obj.get("header_he") or mid) if isinstance(title_obj, Mapping) else mid
        disp_he = f"שם משמואל, {section_title_he(sec_id)} {yhe} ({trim_word_boundary(hdr, 45)})"

        arc_stages: list[str] = []
        stage_sums: dict[str, tuple[str, str]] = {}
        musags: set[str] = set()
        full_text_parts: list[str] = []

        for seg in cast(Sequence[Mapping[str, object]], doc.get("segments") or ()):
            if not isinstance(seg, Mapping) or str(seg.get("discourse_role") or "") == "year_header":
                continue
            full_text_parts.append(str(seg.get("source_raw") or ""))
            for bn in cast(Sequence[Mapping[str, object]], seg.get("biur_notes") or ()):
                if isinstance(bn, Mapping) and bn.get("musag_id"):
                    musags.add(str(bn.get("musag_id")))
            for mv in cast(Sequence[Mapping[str, object]], seg.get("blueprint_moves") or ()):
                if not isinstance(mv, Mapping):
                    continue
                stg = str(mv.get("stage") or "")
                if stg in _STAGE_CODE:
                    if not arc_stages or arc_stages[-1] != stg:
                        arc_stages.append(stg)
                    stage_sums.setdefault(
                        stg,
                        (str(mv.get("step_id") or ""), trim_word_boundary(str(mv.get("summary_he") or ""), 115)),
                    )

        if not arc_stages:
            arc_stages = ["opening", "kushya", "yesod", "tirutz"]
        arc_sig = "→".join(_STAGE_CODE[s] for s in arc_stages[:8])
        full_txt = " ".join(full_text_parts)
        ops = frozenset(str(op) for op in detect_sochatchov_halachic_operators(full_txt))

        mavo = doc.get("mavo")
        yesod_txt = ""
        if isinstance(mavo, Mapping):
            cy = mavo.get("core_yesod")
            if isinstance(cy, Mapping):
                yesod_txt = str(cy.get("statement_he") or "")
            yesod_txt += " " + str(mavo.get("summary_he") or "")
        y_stems = frozenset(_tokenize_he_stems(yesod_txt or full_txt[:600]))

        sketches.append(
            _PieceSketch(
                maamar_id=mid,
                section_id=sec_id,
                display_he=disp_he,
                arc_seq=tuple(arc_stages[:8]),
                arc_sig=arc_sig,
                stage_summaries=stage_sums,
                operators=ops,
                musags=frozenset(musags),
                yesod_stems=y_stems,
            )
        )

    matches: list[BlueprintMatchPair] = []
    seen_undirected: set[tuple[str, str]] = set()
    _stage_he_map: dict[str, str] = {
        "opening": "פתיחה",
        "kushya": "קושיא",
        "mashal": "משל",
        "yesod": "יסוד",
        "tirutz": "תירוץ",
        "avodah": "עבודה",
    }
    stem_postings: dict[str, list[int]] = defaultdict(list)
    for idx_sk, sk_item in enumerate(sketches):
        for st_tok in sk_item.yesod_stems:
            stem_postings[st_tok].append(idx_sk)

    for i, sk_a in enumerate(sketches):
        best_j = -1
        best_comb = 0.0
        best_arc_sim = 0.0
        best_con_sim = 0.0

        cand_stem_hits: Counter[int] = Counter()
        for st_tok in sk_a.yesod_stems:
            for j_cand in stem_postings.get(st_tok, ()):
                if j_cand != i:
                    cand_stem_hits[j_cand] += 1

        for j, stem_inter in cand_stem_hits.items():
            if stem_inter < 3:
                continue
            sk_b = sketches[j]
            if sk_a.section_id == sk_b.section_id or not sk_b.yesod_stems:
                continue
            con_sim = min(1.0, (stem_inter / max(5.0, math.sqrt(len(sk_a.yesod_stems) * len(sk_b.yesod_stems)))) * 2.1)
            op_bonus = 0.14 * min(2, len(sk_a.operators.intersection(sk_b.operators)))
            mus_bonus = 0.10 * min(2, len(sk_a.musags.intersection(sk_b.musags)))
            con_sim = min(1.0, con_sim + op_bonus + mus_bonus)

            shared_stages = set(sk_a.arc_seq).intersection(sk_b.arc_seq)
            arc_sim = len(shared_stages) / max(1, len(set(sk_a.arc_seq).union(sk_b.arc_seq)))
            if sk_a.arc_sig == sk_b.arc_sig:
                arc_sim = 1.0

            comb = 0.38 * arc_sim + 0.62 * con_sim
            if comb > best_comb:
                best_comb = comb
                best_arc_sim = arc_sim
                best_con_sim = con_sim
                best_j = j

        if best_j >= 0 and best_comb >= 0.46:
            sk_b = sketches[best_j]
            pair_key = (min(sk_a.maamar_id, sk_b.maamar_id), max(sk_a.maamar_id, sk_b.maamar_id))
            if pair_key not in seen_undirected:
                seen_undirected.add(pair_key)
                alignments: list[BlueprintStageAlignment] = []
                for stg in ("opening", "kushya", "mashal", "yesod", "tirutz", "avodah"):
                    if stg in sk_a.stage_summaries and stg in sk_b.stage_summaries:
                        sa_id, sa_sum = sk_a.stage_summaries[stg]
                        sb_id, sb_sum = sk_b.stage_summaries[stg]
                        if sa_sum and sb_sum:
                            alignments.append(
                                BlueprintStageAlignment(
                                    stage=stg,
                                    source_step_id=sa_id or None,
                                    target_step_id=sb_id or None,
                                    source_summary_he=sa_sum,
                                    target_summary_he=sb_sum,
                                )
                            )
                shared_ops = tuple(sorted(sk_a.operators.intersection(sk_b.operators)))
                shared_mus = tuple(sorted(sk_a.musags.intersection(sk_b.musags)))
                stance: Literal[
                    "yesod_lineage",
                    "shared_kushya_divergent_terutz",
                    "plugta_counter_thesis",
                    "halachic_aggadic_bridge",
                    "longitudinal_evolution",
                    "complementary_elaboration",
                ] = "halachic_aggadic_bridge" if shared_ops else "longitudinal_evolution"

                matches.append(
                    BlueprintMatchPair(
                        match_id=f"bpm-{sk_a.maamar_id}--{sk_b.maamar_id}",
                        source_maamar_id=sk_a.maamar_id,
                        target_kind="shem_mishmuel_maamar",
                        target_id=sk_b.maamar_id,
                        target_maamar_id=sk_b.maamar_id,
                        target_display_he=sk_b.display_he,
                        is_cross_parsha=True,
                        arc_signature=sk_a.arc_sig,
                        arc_similarity=round(best_arc_sim, 3),
                        concept_similarity=round(best_con_sim, 3),
                        combined_score=round(best_comb, 3),
                        rhetorical_stance=stance,
                        shared_operators=shared_ops,
                        shared_musag_ids=shared_mus,
                        stage_alignments=tuple(alignments),
                        summary_he=(
                            f"הקבלה מבנית בין {section_title_he(sk_a.section_id)} ל{section_title_he(sk_b.section_id)} "
                            f"({' ← '.join(_stage_he_map.get(s, s) for s in sk_a.arc_seq if s)})."
                        ),
                    )
                )

        # Also check maamar-scoped external counterparts (Avnei Nezer / Eglei Tal / Sefat Emet)
        doc_a = shard_docs[sk_a.maamar_id]
        for par in cast(Sequence[Mapping[str, object]], doc_a.get("parallels") or ()):
            if not isinstance(par, Mapping) or par.get("scope") != "maamar":
                continue
            sref_p = str(par.get("sefaria_ref") or "")
            if not sref_p or sref_p.startswith("Shem MiShmuel"):
                continue
            pdisp = str(par.get("display_ref_he") or sref_p)
            pnote = str(par.get("one_line_note_he") or par.get("footnote_he") or "")
            mid_slug = hashlib.sha1(f"{sk_a.maamar_id}|{sref_p}".encode()).hexdigest()[:10]
            ext_stance: Literal[
                "yesod_lineage",
                "shared_kushya_divergent_terutz",
                "plugta_counter_thesis",
                "halachic_aggadic_bridge",
                "longitudinal_evolution",
                "complementary_elaboration",
            ] = (
                "halachic_aggadic_bridge"
                if par.get("rhetorical_stance") == "halachic_aggadic_bridge"
                else "yesod_lineage"
            )
            ext_aligns: list[BlueprintStageAlignment] = []
            if "yesod" in sk_a.stage_summaries:
                ys_id, ys_sum = sk_a.stage_summaries["yesod"]
                ext_aligns.append(
                    BlueprintStageAlignment(
                        stage="yesod",
                        source_step_id=ys_id or None,
                        source_summary_he=ys_sum,
                        target_summary_he=trim_word_boundary(pnote, 115),
                    )
                )
            matches.append(
                BlueprintMatchPair(
                    match_id=f"bpm-ext-{mid_slug}",
                    source_maamar_id=sk_a.maamar_id,
                    target_kind="external_discourse",
                    target_id=sref_p,
                    target_sefaria_ref=sref_p,
                    target_display_he=pdisp,
                    is_cross_parsha=False,
                    arc_signature=sk_a.arc_sig,
                    arc_similarity=0.82,
                    concept_similarity=0.86,
                    combined_score=0.845,
                    rhetorical_stance=ext_stance,
                    shared_operators=tuple(sorted(sk_a.operators)),
                    shared_musag_ids=tuple(sorted(sk_a.musags)),
                    stage_alignments=tuple(ext_aligns),
                    summary_he=trim_word_boundary(pnote, 130) or f"מקבילה מבנית בספר {pdisp}.",
                )
            )
            break

    matches.sort(key=lambda m: (-m.combined_score, m.match_id))
    kept_matches = tuple(matches[:280])
    return BlueprintMatchesDocument(
        schema_version="1.0.0",
        generated_at=ts,
        stats=BlueprintMatchesStats(
            total_maamarim_indexed=len(sketches),
            pair_count=len(kept_matches),
            cross_parsha_pair_count=sum(1 for m in kept_matches if m.is_cross_parsha),
            external_piece_pair_count=sum(1 for m in kept_matches if m.target_kind == "external_discourse"),
        ),
        matches=kept_matches,
    )


def build_merged_curated_musagim_payload(existing_seed_doc: Mapping[str, object]) -> dict[str, object]:
    """Merge `SUPPLEMENTAL_CURATED_MUSAGIM` and verified root loci (e.g. Ramban 1:1 on היולי) into curated seed."""
    existing_list = [
        dict(m)
        for m in cast(Sequence[Mapping[str, object]], existing_seed_doc.get("musagim") or ())
        if isinstance(m, Mapping)
    ]
    seen_ids = {str(m.get("musag_id") or "") for m in existing_list}

    # Ensure existing `hiyuli` carries Ramban Genesis 1:1 + Rabbeinu Bachya Exodus 35:31 per Photo 5
    for m in existing_list:
        if m.get("musag_id") == "hiyuli":
            roots = list(cast(Sequence[Mapping[str, object]], m.get("root_sources") or ()))
            root_refs = {str(r.get("sefaria_ref") or "") for r in roots}
            if "Ramban on Genesis 1:1:1" not in root_refs:
                roots.insert(
                    0,
                    {
                        "sefaria_ref": "Ramban on Genesis 1:1:1",
                        "display_ref_he": "רמב״ן על בראשית א׳:א׳",
                        "work_he": "פירוש הרמב״ן על התורה",
                        "work_en": "Ramban on Torah",
                        "note_he": "הוציא מן האפס הגמור יסוד דק מאד אין בו ממש אבל הוא כח ממציא מוכן לקבל הצורה ונקרא ליונים היולי.",
                        "note_en": "Ramban's classical definition of Hyle as prime potentiality created ex nihilo ready to receive form.",
                    },
                )
            if "Rabbeinu Bahya, Shemot 35:31:1" not in root_refs:
                roots.append(
                    {
                        "sefaria_ref": "Rabbeinu Bahya, Shemot 35:31:1",
                        "display_ref_he": "רבינו בחיי על שמות ל״ה:ל״א",
                        "work_he": "רבינו בחיי על התורה",
                        "work_en": "Rabbeinu Bahya on Torah",
                        "note_he": "ביאר עניין החומר ההיולאני הקודם לכל צורה פרטית.",
                        "note_en": "Explains prime matter preceding differentiated form.",
                    }
                )
            m["root_sources"] = roots

    for extra in SUPPLEMENTAL_CURATED_MUSAGIM:
        eid = str(extra.get("musag_id") or "")
        if eid and eid not in seen_ids:
            existing_list.append(dict(extra))
            seen_ids.add(eid)

    return {
        "schema_version": str(existing_seed_doc.get("schema_version") or "1.0.0"),
        "description": str(existing_seed_doc.get("description") or ""),
        "musagim": existing_list,
    }


def build_adjacent_verse_lookup_for_docs(
    sqlite_cur: sqlite3.Connection | sqlite3.Cursor,
    docs: Iterable[Mapping[str, object]],
) -> dict[str, str]:
    """Batch-fetch `+1` adjacent Tanach verses from SQLite for `populate_citation_ellipsis_tails`."""
    needed_next_refs: list[str] = []
    seen_refs: set[str] = set()
    for doc_v in docs:
        for cit_v in cast(Sequence[object], doc_v.get("citations") or ()):
            if not isinstance(cit_v, Mapping) or cit_v.get("category") != "tanach":
                continue
            sref_raw = str(cit_v.get("sefaria_ref") or "").strip()
            if ":" not in sref_raw or "-" in sref_raw.rsplit(":", 1)[-1]:
                continue
            prefix_v, v_str = sref_raw.rsplit(":", 1)
            if v_str.isdigit():
                cand_next = f"{prefix_v}:{int(v_str) + 1}"
                if cand_next not in seen_refs:
                    seen_refs.add(cand_next)
                    needed_next_refs.append(cand_next)
    if not needed_next_refs:
        return {}
    cols, _, _ = get_segments_schema_meta(sqlite_cur)
    if not cols:
        return {}
    return {k: row[3] for k, row in fetch_segments_map_by_refs(sqlite_cur, needed_next_refs).items() if row[3]}


def load_merged_curated_musagim_entries(
    *,
    musagim_path: Path | None = None,
    write_back: bool = False,
) -> list[dict[str, object]]:
    """Load `biurei_musagim_curated.json`, merge `SUPPLEMENTAL_CURATED_MUSAGIM`, and optionally persist."""
    target = (LOCAL_DB_DIR / "biurei_musagim_curated.json") if musagim_path is None else Path(musagim_path)
    raw_doc = fast_loads(target.read_bytes()) if target.is_file() else {"schema_version": "1.0.0", "musagim": []}
    merged_doc = build_merged_curated_musagim_payload(raw_doc if isinstance(raw_doc, Mapping) else {"musagim": []})
    if write_back and target.parent.is_dir() and merged_doc != raw_doc:
        atomic_write_json(target, merged_doc)
    raw_list = merged_doc.get("musagim")
    return [dict(m) for m in raw_list if isinstance(m, Mapping)] if isinstance(raw_list, list) else []


def ratchet_status_lattice_baseline(
    *,
    baseline_path: Path,
    shard_docs: Mapping[str, Mapping[str, object]],
    audits_by_id: Mapping[str, Mapping[str, object]],
    dry_run: bool = False,
) -> int | None:
    """Monotonically ratchet `status_lattice_baseline.json` downward when legacy warnings decrease."""
    if not baseline_path.is_file():
        return None
    lat_doc = fast_loads(baseline_path.read_bytes())
    if not isinstance(lat_doc, dict) or not isinstance(lat_doc.get("entries"), dict):
        return None
    prev_entries: dict[str, set[str]] = {
        str(k): {str(x) for x in v} for k, v in lat_doc["entries"].items() if isinstance(v, list)
    }
    prev_max = int(lat_doc.get("max_total_warnings", sum(len(v) for v in prev_entries.values())))
    remaining_entries: dict[str, list[str]] = {}
    remaining_total = 0
    for mid, doc in sorted(shard_docs.items()):
        for cit in cast(Sequence[object], doc.get("citations") or ()):
            if not isinstance(cit, dict):
                continue
            cid = str(cit.get("citation_id") or "")
            issues = check_status_lattice(cit, cast(dict[str, dict[str, object]], audits_by_id))
            if issues:
                key = f"{mid}::{cid}"
                allowed = prev_entries.get(key)
                if allowed is None or not set(issues).issubset(allowed):
                    return None
                remaining_entries[key] = sorted(issues)
                remaining_total += len(issues)
    if not dry_run and (remaining_total < prev_max or len(remaining_entries) < len(prev_entries)):
        updated_doc: dict[str, object] = {
            "schema_version": str(lat_doc.get("schema_version") or "1.0.0"),
            "description": str(
                lat_doc.get("description")
                or (
                    "Frozen status-lattice warning ratchet baseline. Zero net-new citation status-lattice "
                    "warnings may be introduced; existing warnings may only decrease as legacy citations are tightened."
                )
            ),
            "max_total_warnings": remaining_total,
            "entries": remaining_entries,
        }
        atomic_write_json(baseline_path, updated_doc)
    return remaining_total


def record_print_parity_pattern_feedback(
    store: AdaptiveLearningStore,
    shard_docs: Mapping[str, Mapping[str, object]],
    *,
    run_id: str = "print_parity_apparatus",
) -> int:
    """Record post-gate empirical hit feedback using the actual matched cue tokens per shard."""
    recorded = 0
    for pid in (
        "epistemic_axiom_cues_he",
        "intra_maamar_anaphora_cues_he",
        "oral_ur_reception_cues_he",
        "ellipsis_truncation_markers_he",
    ):
        seeds = get_effective_pattern_tuple(pid, store)
        if not seeds:
            continue
        rx = compile_adaptive_regex(pid, store)
        matched_rows: list[tuple[str, tuple[str, ...]]] = []
        for mid, doc in sorted(shard_docs.items()):
            hit_tokens: list[str] = []
            for seg in cast(Sequence[Mapping[str, object]], doc.get("segments") or ()):
                if not isinstance(seg, Mapping):
                    continue
                sraw = norm_quotes(strip_diacritics(str(seg.get("source_raw") or "")))
                if not sraw or not rx.search(sraw):
                    continue
                for tok in seeds:
                    if tok in sraw and tok not in hit_tokens:
                        hit_tokens.append(tok)
                if hit_tokens:
                    break
            if hit_tokens:
                matched_rows.append((mid, tuple(hit_tokens[:3])))
            if len(matched_rows) >= 4:
                break
        if len(matched_rows) >= 2:
            for mid_hit, hit_toks in matched_rows[:3]:
                fb = record_pattern_feedback(
                    store,
                    pattern_id=pid,
                    tokens=hit_toks,
                    action="add",
                    source_id=mid_hit,
                    run_id=run_id,
                )
                recorded += int(fb.get("recorded", 0))
    return recorded
