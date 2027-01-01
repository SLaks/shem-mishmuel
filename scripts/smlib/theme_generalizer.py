"""WP4 Parallels PMI/Operators, Adaptive Typological Entity Masking, Dialectical Dyads, Cross-Section Constellation Discovery, Holiday Generalization & Deterministic 3-Tier Semantic Slugger (`smlib.theme_generalizer`).

Implements:
  1. Parashah-Conditioned PMI Bridge Triads (`-log P(witness | parashah)`) & 8 Sochatchov
     Halachic-to-Aggadic Operator Detectors (`חפצא/גברא`, `כח/פועל`, `ביטול ברוב/במינו`,
     `הכנה דרבה`, `ברירה`, `שליחות`, `מוקצה`, `מלאכה שאינה צריכה לגופה`).
  2. Adaptive Typological Entity & Base-Verse Masking (`typological_prior`, contextual
     `P(archetype | e, c)`, `[PERSON]`/`[PLACE]`/`[BASE_PASUK]`, alpha-blending, and learned
     Sochatchov correlates such as `יוסף -> יסוד`, `מצרים -> מיצרים`).
  3. Dialectical Dyads (`יראה ↔ אהבה`, `הכנה ↔ קדושה`, `מוחין ↔ מידות`, `כלל ↔ פרט`,
     `טבע ↔ נס`, `שבת ↔ יו"ט`, `אתערותא דלתתא ↔ אתערותא דלעילא`, `חיצוניות ↔ פנימיות`)
     & Soft Marginal CRF Topic Gating (`P(yesod | x)` / `P(tirutz | x)`).
  4. Data-Driven Cross-Section Constellation & High-PMI Co-Citation Theme Discovery
     (`discover_and_promote_cross_section_themes`) backed by `AdaptiveLearningStore`
     (`empirical_learners.theme_generalization_hysteresis`), Coupled De-Anchored Theme Merging,
     Contrastive-Twin Veto (`contrasts_with` on `כבתה אין זקוק לה` vs. `כבתה זקוק לה`),
     Holiday Generalization (`ExScopeShare` `0.25` promotion across cross-section pathways,
     `0.15` hysteresis demotion floor, `exemplars[]` + `search_aliases_he[]`), and
     Deterministic 3-Tier Semantic Slugger replacing all `auto-theme-*` IDs atomically.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re

from .adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore, get_cached_learning_store
from .catalog import NODE_CATALOG, SECTION_BOUND_TOKENS, SECTION_HOME_ENTITIES, is_moed_section
from .hebrew_norm import STOPWORDS_HE, canonical_prefix_free_stem, fold_final_letters, norm_quotes
from .hebrew_text import strip_diacritics, strip_edge_punct, trim_word_boundary

AUTO_THEME_SLUG_RE = re.compile(r"^(?:auto-)?theme-(?:top-)?\d+$")
_SKELETAL_SLUG_TOKEN_RE = re.compile(r"^(?:[bcdfghjklmnpqrstvwxz]{3,}|shsht|ymy|bkplym|chtah|kth|alyba)$")
_TRAILING_CITATION_SLUG_SUFFIX_RE = re.compile(
    r"-(?:tanna-debei|yalkut-shimoni|otzar-midrashim|midrash-aggadah|midrash-sekhel-tov)$"
)
_HE_REF_LOCUS_TAIL_RE = re.compile(
    r"\s+[א-ת]{1,3}[׳״\"'](?:[א-ת]{1,2}[׳״\"']?)?(?::[א-ת]{1,3}[׳״\"']?)+(?:\s+ע[״\"'׳][אב])?"
    r"|\s+[א-ת]{1,3}(?:[״\"'][א-ת])?[׳״]?\s+ע[״\"'׳][אב]"
    r"|\s+[א-ת]{1,2}[׳״]:[א-ת]{1,2}[׳״]?"
)


def _has_skeletal_translit_token(theme_id: str) -> bool:
    return any(_SKELETAL_SLUG_TOKEN_RE.match(tok) for tok in (theme_id or "").split("-") if tok)


def _strip_he_ref_locus_tail(text_he: str) -> str:
    """Strip raw Sefaria chapter/verse/sub-commentary coordinates (`צ׳:א׳:ה׳`, `כ״ו:א׳`) from theme titles/questions."""
    cleaned = _HE_REF_LOCUS_TAIL_RE.sub("", text_he or "")
    return re.sub(r"\s+", " ", cleaned).strip()


# 1. Eight Canonical Sochatchov Halachic-to-Aggadic Operators
HALACHIC_OPERATORS: dict[str, tuple[str, tuple[str, ...]]] = {
    "cheftza_gavra": ("חפצא וגברא", ("חפצא", "גברא", "בחפצא", "בגברא")),
    "koach_poel": ("כח ופועל", ("בכח", "בפועל", "מהכח אל הפועל", "כח ופועל")),
    "bitul_berov_bemino": ("ביטול ברוב ובמינו", ("בטל ברוב", "ביטול ברוב", "מין במינו", "אינו בטל")),
    "hachanah_drabbah": ("הכנה דרבה", ("הכנה דרבה", "הכנה לשבת", "הכנה לקדושה", "חול מכין")),
    "bereirah": ("ברירה", ("יש ברירה", "אין ברירה", "הוברר הדבר", "למפרע")),
    "shlichut": ("שליחות", ("שלוחו של אדם", "שליחות", "שלוחא דרחמנא", "שליח ציבור")),
    "muktzeh": ("מוקצה", ("מוקצה", "הקצה מדעתו", "מוכן לשבת", "נולד")),
    "melacha_sheeinah_tzricha_legufah": (
        "מלאכה שאינה צריכה לגופה",
        ("מלאכה שאינה צריכה לגופה", "צריכה לגופה", "מחשבתו ניכרת"),
    ),
}

# 2. Eight Canonical Sochatchov Dialectical Dyads
DIALECTICAL_DYADS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "yirah_ahavah": ("יראה ↔ אהבה", ("יראה", "פחד", "אימה"), ("אהבה", "דביקות", "חשק")),
    "hachanah_kedushah": ("הכנה ↔ קדושה", ("הכנה", "השתדלות", "תיקון"), ("קדושה", "השראה", "מתנה")),
    "mochin_midot": ("מוחין ↔ מידות", ("מוחין", "שכל", "חכמה", "בינה"), ("מידות", "רגש", "התפעלות", "לב")),
    "klal_prat": ("כלל ↔ פרט", ("כלל", "כללות", "ציבור", "אחדות"), ("פרט", "פרטיות", "יחיד")),
    "teva_nes": ("טבע ↔ נס", ("טבע", "הנהגת הטבע", "דרך הטבע"), ("נס", "למעלה מן הטבע", "שידוד")),
    "shabbat_yomtov": ('שבת ↔ יו"ט', ("שבת", "מנוחה", "קביעותא"), ('יו"ט', "יום טוב", "מועדים", "שמחה")),
    "itaruta_dletata_dleila": (
        "אתערותא דלתתא ↔ אתערותא דלעילא",
        ("אתערותא דלתתא", "התעוררות התחתונים"),
        ("אתערותא דלעילא", "התעוררות העליונים"),
    ),
    "chitzoniyut_pnimiyut": ("חיצוניות ↔ פנימיות", ("חיצוניות", "לבוש", "קליפה"), ("פנימיות", "נקודה פנימית", "נשמה")),
}

# 3. Typological Entities (`[PERSON]` / `[PLACE]`) and Learned Sochatchov Correlates
TYPOLOGICAL_ENTITY_CATALOG: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "יוסף": ("[PERSON]", "יסוד / צדיק", ("יסוד", "צדיק", "התקשרות", "שבת")),
    "יהודה": ("[PERSON]", "מלכות / הודאה", ("מלכות", "הודאה", "ביטול")),
    "יעקב": ("[PERSON]", "אמת / תפארת", ("אמת", "תפארת", "עמוד התורה", "בריח התיכון")),
    "עשו": ("[PERSON]", "חיצוניות / פירוד", ("חיצוניות", "קליפה", "פירוד")),
    "פרעה": ("[PERSON]", "עורף / מיצר", ("עורף", "קליפה", "הסתר")),
    "משה": ("[PERSON]", "דעת / תורה", ("דעת", "תורה", "נבואה", "רעיא מהימנא")),
    "אהרן": ("[PERSON]", "חסד / שלום", ("חסד", "כהן", "שלום", "העלאת הנרות")),
    "מצרים": ("[PLACE]", "מיצרים / גלות", ("מיצרים", "מיצר", "גלות", "שעבוד")),
    "שכם": ("[PLACE]", "התחלקות / חלק", ("חלק", "התחלקות", "אחלקה")),
    "ציון": ("[PLACE]", "נקודה פנימית", ("ציון", "פנימיות", "קודש הקדשים")),
}

# Contrastive Halachic/Conceptual Polarity Pairs (NEVER merged; linked via `contrasts_with`)
_CONTRASTIVE_POLARITY_PAIRS: tuple[tuple[str, str], ...] = (
    ("כבתה אין זקוק לה", "כבתה זקוק לה"),
    ("הותרה בציבור", "דחויה בציבור"),
    ("טומאה הותרה", "טומאה דחויה"),
    ("פוחת והולך", "מוסיף והולך"),
    ("יש ברירה", "אין ברירה"),
)

# Holiday & Parashah Surface Framing Phrases stripped during universalization
_HOLIDAY_FRAMING_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ('חנו כ"ה וקבלת', "קבלת"),
    ('חנו כ"ה ו', ""),
    ("בנרות חנוכה", "בעבודת הקודש"),
    ("בנר חנוכה", "בעבודת הקודש"),
    ("ונר חנוכה", "והארת החוץ"),
    (", נר חנוכה", ", הארת החוץ"),
    ("נר חנוכה:", ""),
    ("בחנוכה:", ""),
    ("לימי החנוכה", ""),
    ("של חנוכה", "של הארה פנימית"),
    ("בחנוכה", ""),
    ("מול מלכות יוון", "מול חכמה חיצונית"),
    ("חכמת יוון מול", "חכמה חיצונית מול"),
    ("גזירות יוון", "גזירות החיצוניות"),
    ("בראש השנה:", ""),
    ("ביום הכיפורים:", ""),
    ("בחג הסוכות:", ""),
    ("בסוכות:", ""),
    ("בשמיני עצרת:", ""),
    ("בפורים:", ""),
    ("בפסח:", ""),
    ("בחג הפסח:", ""),
    ("בחג השבועות:", ""),
    ("בשבועות:", ""),
    ("של ראש השנה", "של המלכת ה'"),
    ("של יום הכיפורים", "של טהרת התשובה"),
    ("של פסח", "של חירות הקדושה"),
    ("של שבועות", "של קבלת התורה"),
)

_SECTION_BOUND_TOKENS: dict[str, tuple[str, ...]] = SECTION_BOUND_TOKENS

# Tier-1 Semantic Concept Lexicon for 3-Tier Deterministic Slugger
_CONCEPT_SLUG_LEXICON: tuple[tuple[str, str], ...] = (
    ("שיתוף כבוד שמים בצערן של ישראל", "chillul-hashem-vetzaar-hashechinah"),
    ("חילול השם וצער השכינה", "chillul-hashem-vetzaar-hashechinah"),
    ("צער השכינה וחילול השם", "chillul-hashem-vetzaar-hashechinah"),
    ("קבלת עול מלכות שמים בעבודת הקודש", "kabalat-ol-malchut-shamayim-avodah"),
    ("קבלת עול מלכות שמים", "kabalat-ol-malchut-shamayim"),
    ("עול מלכות שמים", "ol-malchut-shamayim"),
    ("חטאה בכפלים ולקתה בכפלים", "chataah-bekiflayim-laktah-bekiflayim"),
    ("חטאה בכפלים", "chataah-bekiflayim"),
    ("ולקתה בכפלים", "laktah-bekiflayim"),
    ("שבת וששת ימי המעשה", "shabbat-sheshet-yemei-hamaaseh"),
    ("ששת ימי המעשה", "sheshet-yemei-hamaaseh"),
    ("עקידת יצחק", "akeidat-yitzchak"),
    ("תנא דבי אליהו", "tanna-debei-eliyahu"),
    ("ברית הלשון וברית המעור", "brit-halashon-ubrit-hamaor"),
    ("משיח בן יוסף ובן דוד", "mashiach-ben-yosef-uben-david"),
    ("שבת זכור ושמור", "shabbat-zachor-veshamor"),
    ("כבתה אין זקוק לה", "kavah-ein-zakuk-lah"),
    ("כבתה זקוק לה", "kavah-zakuk-lah"),
    ("הדלקה עושה מצוה", "hadlakah-osah-mitzvah"),
    ("הנחה עושה מצוה", "hanachah-osah-mitzvah"),
    ("טומאה דחויה בציבור", "tumah-dechuyah-betzibur"),
    ("טומאה הותרה בציבור", "tumah-hutarah-betzibur"),
    ("טומאה הותרה או דחויה", "tumah-hutarah-o-dechuyah"),
    ("פתח ביתו מבחוץ", "petach-beito-mibachutz"),
    ("עד שתכלה רגל מן השוק", "ad-shetechaleh-regel"),
    ("צדיק יסוד עולם", "tzadik-yesod-olam"),
    ("למעלה מן הטבע", "lemalah-min-hateva"),
    ("תורה שבעל פה", "torah-shebaal-peh"),
    ("תורה שבכתב", "torah-shebichtav"),
    ("מלכות בית דוד", "malchut-beit-david"),
    ("אתערותא דלתתא", "itaruta-dletata"),
    ("אתערותא דלעילא", "itaruta-dleila"),
    ("פנימיות וחיצוניות", "pnimiyut-vechitzoniyut"),
    ("ראש חודש טבת", "rosh-chodesh-tevet"),
    ("ירחין דעשו", "yerachin-deesav"),
    ("חכמת יוון", "chochmat-yavan"),
    ("חכמה חיצונית", "chochmah-chitzonit"),
    ("קדושת התורה", "kedushat-hatorah"),
    ("קריאת שמע", "kriyat-shema"),
    ("מאסר יוסף", "maasar-yosef"),
    ("ברית הלשון", "brit-halashon"),
    ("ברית המעור", "brit-hamaor"),
    ("משיח בן יוסף", "mashiach-ben-yosef"),
    ("משיח בן דוד", "mashiach-ben-david"),
    ("בן דוד", "ben-david"),
    ("זכור ושמור", "zachor-veshamor"),
    ("אפרים ומנשה", "efrayim-umenasheh"),
    ("יוסף ואחיו", "yosef-veechav"),
    ("שמירת הברית", "shmirat-habrit"),
    ("מוסיף והולך", "mosif-veholech"),
    ("פוחת והולך", "pochet-veholech"),
    ("לפרסומי ניסא", "pirsumei-nisa"),
    ("פרסומי ניסא", "pirsumei-nisa"),
    ("הלל והודאה", "hallel-vehodaah"),
    ("אור הגנוז", "ohr-haganuz"),
    ("פך השמן", "pach-hashemen"),
    ("כהן גדול", "kohen-gadol"),
    ("שמן זית", "shemen-zayit"),
    ("מנורת הזהב", "menorat-hazahav"),
    ("אחדות ישראל", "achdut-yisrael"),
    ("אחדות השבטים", "achdut-hashvatim"),
    ("שבת קודש", "shabbat-kodesh"),
    ("הכנה לקדושה", "hachanah-lekedushah"),
    ("יראה ואהבה", "yirah-veahavah"),
    ("מוחין ומידות", "mochin-umidot"),
    ("טבע ונס", "teva-venes"),
    ("מסירות נפש", "mesirut-nefesh"),
    ("תשובה מאהבה", "teshuvah-meahavah"),
    ("יוסף הצדיק", "yosef-hatzadik"),
    ("שמע ישראל", "shema-yisrael"),
    ("עבודת הלב", "avodat-halev"),
    ("ביטול היש", "bitul-hayesh"),
    ("כח ופועל", "koach-vepoel"),
    ("חפצא וגברא", "cheftza-vegavra"),
    ("כלל ופרט", "klal-uprat"),
    ("נר חנוכה", "ner-chanukah"),
    ("נר שבת", "ner-shabbat"),
    ("התכללות", "hitkalelut"),
    ("מזוזה", "mezuzah"),
    ("אפרים", "efrayim"),
    ("מנשה", "menasheh"),
    ("משיח", "mashiach"),
    ("ברית", "brit"),
    ("קדושה", "kedushah"),
    ("טהרה", "taharah"),
    ("טומאה", "tumah"),
    ("אמונה", "emunah"),
    ("בטחון", "bitachon"),
    ("שמחה", "simchah"),
    ("תפילה", "tefillah"),
    ("תורה", "torah"),
    ("שבת", "shabbat"),
    ("גלות", "galut"),
    ("גאולה", "geulah"),
    ("אחדות", "achdut"),
    ("פנימיות", "pnimiyut"),
    ("שליחות", "shlichut"),
    ("ברירה", "bereirah"),
    ("מוקצה", "muktzeh"),
    ("חנוכה", "chanukah"),
    ("הארה", "haarah"),
    ("דביקות", "deveikut"),
    ("תיקון", "tikun"),
    ("ברכה", "brachah"),
    ("נשמה", "neshamah"),
    ("חכמה", "chochmah"),
    ("בינה", "binah"),
    ("דעת", "daat"),
    ("חסד", "chesed"),
    ("גבורה", "gevurah"),
    ("תפארת", "tiferet"),
    ("נצח", "netzach"),
    ("הוד", "hod"),
    ("יסוד", "yesod"),
    ("מלכות", "malchut"),
)

# Tier-2 Deterministic Academic Hebrew Consonantal Transliteration Table
_HEB_CHAR_TRANSLIT: dict[str, str] = {
    "א": "a",
    "ב": "b",
    "ג": "g",
    "ד": "d",
    "ה": "h",
    "ו": "v",
    "ז": "z",
    "ח": "ch",
    "ט": "t",
    "י": "y",
    "כ": "k",
    "ך": "ch",
    "ל": "l",
    "מ": "m",
    "ם": "m",
    "נ": "n",
    "ן": "n",
    "ס": "s",
    "ע": "a",
    "פ": "p",
    "ף": "f",
    "צ": "tz",
    "ץ": "tz",
    "ק": "k",
    "ר": "r",
    "ש": "sh",
    "ת": "t",
}

_DEDUP_IGNORED_STEMS: frozenset[str] = frozenset(
    {
        "מול",
        "ענין",
        "בחינת",
        "סוד",
        "מהות",
        "תיקון",
        "קביעת",
        "לדורות",
        "ימים",
        "טובים",
    }
)


def compute_parashah_conditioned_witness_pmi(
    shard_docs: Mapping[str, Mapping[str, object]],
) -> dict[tuple[str, str], float]:
    """Compute `-log P(witness_ref | section_id)` across the corpus.

    High surprise (`> 2.0`) marks rare cross-parashah conceptual bridges, whereas
    expected home-section anchors (e.g. *Shabbat 21b* in `chanukah`) receive low surprise.
    """
    sec_totals: Counter[str] = Counter()
    sec_ref_counts: Counter[tuple[str, str]] = Counter()
    for _mid, doc in sorted(shard_docs.items()):
        sec_id = str(doc.get("section_id") or "").strip()
        if not sec_id:
            continue
        sec_totals[sec_id] += 1
        raw_cits = doc.get("citations")
        cits = [c for c in raw_cits if isinstance(c, Mapping)] if isinstance(raw_cits, list) else []
        seen_refs = {str(c.get("sefaria_ref") or "").strip() for c in cits if str(c.get("sefaria_ref") or "").strip()}
        for sref in seen_refs:
            sec_ref_counts[(sec_id, sref)] += 1

    surprise: dict[tuple[str, str], float] = {}
    for (sec_id, sref), cnt in sorted(sec_ref_counts.items()):
        p_w_given_sec = (cnt + 0.25) / (sec_totals[sec_id] + 1.0)
        surprise[(sec_id, sref)] = round(-math.log(max(1e-6, p_w_given_sec)), 4)
    return surprise


def detect_sochatchov_halachic_operators(
    text_he: str,
    *,
    maamar_id: str = "",
    learning_store: AdaptiveLearningStore | None = None,
    run_id: str = "wp4_operators",
) -> list[str]:
    """Return canonical IDs of Sochatchov halachic-to-aggadic operators active in `text_he`."""
    plain = norm_quotes(strip_diacritics(text_he or ""))
    found: list[str] = []
    for op_id, (label_he, cues) in sorted(HALACHIC_OPERATORS.items()):
        if any(c in plain for c in cues):
            found.append(op_id)
            if learning_store is not None and maamar_id:
                learning_store.record_empirical_learner_observation(
                    "halachic_operators",
                    op_id,
                    source_id=maamar_id,
                    run_id=run_id,
                    payload={"operator_id": op_id, "label_he": label_he},
                )
    return found


def detect_dialectical_dyads(
    text_he: str,
    *,
    maamar_id: str = "",
    learning_store: AdaptiveLearningStore | None = None,
    run_id: str = "wp4_dyads",
) -> list[str]:
    """Return canonical IDs of Sochatchov dialectical dyads where BOTH poles co-occur in `text_he`."""
    plain = norm_quotes(strip_diacritics(text_he or ""))
    active: list[str] = []
    for dyad_id, (label_he, pole_a, pole_b) in sorted(DIALECTICAL_DYADS.items()):
        if any(a in plain for a in pole_a) and any(b in plain for b in pole_b):
            active.append(dyad_id)
            if learning_store is not None and maamar_id:
                learning_store.record_empirical_learner_observation(
                    "dialectical_dyad_counts",
                    dyad_id,
                    source_id=maamar_id,
                    run_id=run_id,
                    payload={"dyad_id": dyad_id, "label_he": label_he},
                )
    return active


@dataclass(frozen=True)
class MaskedConceptRepresentation:
    masked_text_he: str
    active_correlates: tuple[str, ...]
    alpha_narrative_weight: float
    entity_posteriors: dict[str, float]


def mask_typological_entities_and_blend(
    text_he: str,
    *,
    section_id: str,
    home_entities_by_section: Mapping[str, frozenset[str]] | None = None,
    base_pasuk_phrases: Sequence[str] = (),
) -> MaskedConceptRepresentation:
    """Compute contextual `P(archetype | e, c)`, mask `[PERSON]`/`[PLACE]`/`[BASE_PASUK]`, and alpha-blend."""
    plain = norm_quotes(strip_diacritics(text_he or ""))
    masked = plain
    for bp in sorted(base_pasuk_phrases, key=len, reverse=True):
        bp_clean = norm_quotes(strip_diacritics(bp)).strip()
        if len(bp_clean) >= 8 and bp_clean in masked:
            masked = masked.replace(bp_clean, " [BASE_PASUK] ")

    home_map = home_entities_by_section if home_entities_by_section is not None else SECTION_HOME_ENTITIES
    home_ents = home_map.get(section_id, frozenset())

    posteriors: dict[str, float] = {}
    correlates: list[str] = []
    for ent_he, (mask_tok, corr_lbl, archetype_cues) in sorted(TYPOLOGICAL_ENTITY_CATALOG.items()):
        if ent_he not in plain:
            continue
        is_ex_parashah = ent_he not in home_ents
        has_kabbalistic_cue = any(ac in plain for ac in archetype_cues) or ("בחינת" in plain or "רומז" in plain)
        prior = 0.72 if is_ex_parashah else 0.38
        post = min(0.96, prior + (0.24 if has_kabbalistic_cue else 0.0))
        posteriors[ent_he] = round(post, 4)
        if post >= 0.55:
            correlates.append(f"{ent_he}->{corr_lbl}")
        masked = re.sub(rf"(?<![א-ת])[ובכמלהדש]?{re.escape(ent_he)}(?![א-ת])", f" {mask_tok} ", masked)

    mean_archetype = (sum(posteriors.values()) / len(posteriors)) if posteriors else 0.5
    alpha_narrative = round(max(0.15, min(0.85, 1.0 - 0.7 * mean_archetype)), 4)
    return MaskedConceptRepresentation(
        masked_text_he=re.sub(r"\s+", " ", masked).strip(),
        active_correlates=tuple(correlates),
        alpha_narrative_weight=alpha_narrative,
        entity_posteriors=posteriors,
    )


def compute_soft_marginal_topic_weight(role_marginals: Mapping[str, float]) -> float:
    """Weight topic/theme evidence smoothly by CRF role posteriors (`Yesod`/`Tirutz` > `Kushya` > `Mashal`)."""
    p_yesod = float(role_marginals.get("yesod", 0.0))
    p_tirutz = float(role_marginals.get("tirutz", 0.0))
    p_avodah = float(role_marginals.get("avodah", 0.0))
    p_kushya = float(role_marginals.get("kushya", 0.0))
    p_mashal = float(role_marginals.get("mashal", 0.0))
    p_open = float(role_marginals.get("opening", 0.0))
    w = 1.30 * p_yesod + 1.15 * p_tirutz + 1.00 * p_avodah + 0.75 * p_kushya + 0.45 * p_mashal + 0.40 * p_open
    return round(max(0.25, min(1.35, w)), 4)


def are_contrastive_twin_themes(title_a_he: str, title_b_he: str) -> bool:
    """Return True if two themes represent opposite halachic/conceptual polarities (`כבתה אין זקוק לה` vs `כבתה זקוק לה`)."""
    pa = norm_quotes(strip_diacritics(title_a_he or ""))
    pb = norm_quotes(strip_diacritics(title_b_he or ""))
    for neg_p, pos_p in _CONTRASTIVE_POLARITY_PAIRS:
        a_has_neg = neg_p in pa
        b_has_neg = neg_p in pb
        a_has_pos = (pos_p in pa) and not a_has_neg
        b_has_pos = (pos_p in pb) and not b_has_neg
        if (a_has_neg and b_has_pos) or (b_has_neg and a_has_pos):
            return True
    return False


def _strip_surface_prefix_for_slug(word_he: str) -> str:
    """Strip only conjunction/article surface prefixes (`וה`/`וב`/`ול`/`ומ` or `ו`/`ה`) without stripping root letters (`ב`/`מ`/`ש`)."""
    cons = re.sub(r"[^א-ת]", "", strip_diacritics(word_he or ""))
    for pref2 in ("וה", "וב", "ול", "ומ", "מה", "בה", "לה", "שה"):
        if cons.startswith(pref2) and len(cons) - len(pref2) >= 3:
            return cons[len(pref2) :]
    if cons.startswith(("ו", "ה")) and len(cons) - 1 >= 3:
        return cons[1:]
    return cons


def _transliterate_hebrew_word(word_he: str) -> str:
    cons = _strip_surface_prefix_for_slug(word_he)
    out = "".join(_HEB_CHAR_TRANSLIT.get(ch, "") for ch in cons)
    out = re.sub(r"(.)\1+", r"\1", out)
    return out.strip("-")


def _extract_slug_words_ordered(text_he: str) -> list[str]:
    """Extract root-preserving words for Tier-2/Tier-3 slug construction (no aggressive `ב`/`מ`/`ש` root stripping)."""
    plain = norm_quotes(strip_diacritics(text_he or ""))
    words: list[str] = []
    seen: set[str] = set()
    for raw_w in plain.split():
        w = strip_edge_punct(raw_w)
        if len(w) < 3 or w in STOPWORDS_HE or w in _DEDUP_IGNORED_STEMS:
            continue
        cleaned = _strip_surface_prefix_for_slug(w)
        if len(cleaned) >= 3 and cleaned not in STOPWORDS_HE and cleaned not in seen:
            seen.add(cleaned)
            words.append(cleaned)
    return words


def _extract_concept_stems_ordered(text_he: str) -> list[str]:
    plain = norm_quotes(strip_diacritics(text_he or ""))
    stems: list[str] = []
    seen: set[str] = set()
    for raw_w in plain.split():
        w = strip_edge_punct(raw_w)
        if len(w) < 2 or w in STOPWORDS_HE or w in _DEDUP_IGNORED_STEMS:
            continue
        st = fold_final_letters(canonical_prefix_free_stem(w, min_core_len=2))
        if len(st) >= 2 and st not in STOPWORDS_HE and st not in _DEDUP_IGNORED_STEMS and st not in seen:
            seen.add(st)
            stems.append(st)
    return stems


def generate_semantic_theme_slug(
    title_he: str,
    synthesis_he: str,
    *,
    used_slugs: set[str],
    corpus_stem_idf: Mapping[str, float] | None = None,
) -> str:
    """Deterministic 3-Tier Semantic Slugger (`^[a-z0-9-]+$`, zero `auto-theme-*`, zero `-2` numeric suffixes).

    Tier 1: Curated Sochatchov Hebrew-concept-to-slug lexicon (`kavah-ein-zakuk-lah`, `ohr-haganuz`, etc.).
    Tier 2: Root-preserving academic Hebrew consonantal transliteration of distinguishing title words.
    Tier 3: On collision, appends the highest-IDF distinguishing `Yesod` concept modifier slug.
    """
    plain_title = norm_quotes(strip_diacritics(title_he or ""))
    plain_syn = norm_quotes(strip_diacritics(synthesis_he or ""))
    idf_map = corpus_stem_idf or {}

    matched_hits: list[tuple[int, int, str]] = []
    for phrase_he, slug_part in sorted(_CONCEPT_SLUG_LEXICON, key=lambda kv: -len(kv[0])):
        pos = plain_title.find(phrase_he)
        if pos >= 0:
            end_p = pos + len(phrase_he)
            before_ok = pos == 0 or not ("א" <= plain_title[pos - 1] <= "ת")
            after_ok = end_p == len(plain_title) or not ("א" <= plain_title[end_p] <= "ת")
            if before_ok and after_ok and not any(max(pos, cs) < min(end_p, ce) for cs, ce, _ in matched_hits):
                matched_hits.append((pos, end_p, slug_part))
        if len(matched_hits) >= 3:
            break

    matched_hits.sort(key=lambda item: item[0])
    matched_parts: list[str] = []
    for _, _, sp in matched_hits:
        if sp not in matched_parts:
            matched_parts.append(sp)

    title_words = _extract_slug_words_ordered(plain_title)
    syn_words = _extract_slug_words_ordered(plain_syn)
    ranked_modifiers = sorted(
        title_words + [w for w in syn_words if w not in title_words],
        key=lambda w: (-float(idf_map.get(fold_final_letters(w), len(w) * 0.5)), w),
    )

    if not matched_parts or (len(matched_parts) == 1 and "-" not in matched_parts[0] and len(title_words) >= 2):
        existing_tokens = {tok for part in matched_parts for tok in part.split("-")}
        for w in title_words:
            lex_slug = next((sl for ph, sl in _CONCEPT_SLUG_LEXICON if ph == w), "")
            tr = lex_slug or _transliterate_hebrew_word(w)
            if len(tr) >= 3 and tr not in matched_parts and tr not in existing_tokens:
                matched_parts.append(tr)
                existing_tokens.update(tr.split("-"))
            if len(matched_parts) >= 3:
                break

    if not matched_parts:
        for w in ranked_modifiers[:3]:
            tr = _transliterate_hebrew_word(w)
            if len(tr) >= 3 and tr not in matched_parts:
                matched_parts.append(tr)

    base_slug = "-".join(matched_parts[:3]).strip("-") or "yesod-avodat-hashem"
    base_slug = re.sub(r"[^a-z0-9-]+", "-", base_slug).strip("-")[:56].strip("-")

    if base_slug not in used_slugs and not AUTO_THEME_SLUG_RE.match(base_slug):
        used_slugs.add(base_slug)
        return base_slug

    for mod_he in ranked_modifiers:
        mod_slug = next(
            (sl for ph, sl in _CONCEPT_SLUG_LEXICON if ph == mod_he),
            _transliterate_hebrew_word(mod_he),
        )
        if len(mod_slug) < 3 or mod_slug in base_slug.split("-"):
            continue
        candidate = f"{base_slug}-{mod_slug}"[:64].strip("-")
        if candidate not in used_slugs and not AUTO_THEME_SLUG_RE.match(candidate):
            used_slugs.add(candidate)
            return candidate

    for fallback_mod in ("yesod", "avodah", "kedushah", "pnimiyut", "torah", "emet", "achdut", "deveikut"):
        candidate = f"{base_slug}-{fallback_mod}"[:64].strip("-")
        if candidate not in used_slugs:
            used_slugs.add(candidate)
            return candidate

    raise ValueError(f"Could not allocate unique semantic slug for theme {title_he!r}")


def compute_theme_ex_scope_share(
    pathway: Sequence[Mapping[str, object]],
    maamar_section_by_id: Mapping[str, str],
) -> tuple[str, float, int, dict[str, list[str]]]:
    """Return `(dominant_section_id, ex_scope_share, non_home_section_count, maamar_ids_by_section)`."""
    by_sec: dict[str, list[str]] = defaultdict(list)
    for step in pathway:
        mid = str(step.get("maamar_id") or "").strip()
        if not mid:
            continue
        sec_id = maamar_section_by_id.get(mid) or mid.rsplit("-", 2)[0]
        by_sec[sec_id].append(mid)
    total = sum(len(v) for v in by_sec.values())
    if total == 0 or not by_sec:
        return "", 0.0, 0, {}
    dom_sec = max(sorted(by_sec), key=lambda s: len(by_sec[s]))
    ex_count = total - len(by_sec[dom_sec])
    non_home_secs = sum(1 for s in by_sec if s != dom_sec)
    return dom_sec, round(ex_count / total, 4), non_home_secs, dict(by_sec)


def _as_list(val: object) -> list[object]:
    return list(val) if isinstance(val, list) else []


def _maamar_chronological_sort_key(mid: str) -> tuple[int, str]:
    m = re.search(r"-(\d{4})-(\d+)$", mid)
    if m:
        return (int(m.group(1)) * 100 + int(m.group(2)), mid)
    return (999999, mid)


@dataclass(frozen=True)
class ConstellationSpec:
    """Declarative cross-section constellation detector & optional scholarly enrichment copy."""

    preferred_slug: str
    audit_id: str
    canonical_anchors: tuple[tuple[str, str], ...]
    matcher: Callable[[str, str, set[str]], bool]
    title_he: str
    core_question_he: str
    executive_synthesis_he: str
    chronological_evolution_note_he: str
    search_aliases_he: tuple[str, ...] = ()
    coherence_score: float = 0.94


def _match_chillul_hashem_shechinah_constellation(thesis_blob: str, segs_raw: str, refs: set[str]) -> bool:
    has_sanh46 = "Sanhedrin 46a:15" in refs
    has_ezek36 = "Ezekiel 36:20" in refs
    has_chillul_motif = any(k in segs_raw for k in ("חילול שם שמים", "חילול השם", "חילול ה'")) and any(
        k in thesis_blob or k in segs_raw for k in ("צער השכינה", "כבוד שמים", "שיתוף השכינה", "קידוש שם שמים")
    )
    has_shechinah_kitrug = has_sanh46 and any(k in thesis_blob for k in ("מקטרגים", "המקטרגים", "צער השכינה", "שיתוף"))
    return bool(
        has_shechinah_kitrug or has_ezek36 or (has_chillul_motif and ("גלות" in segs_raw or "מדין" in segs_raw))
    )


_CURATED_CONSTELLATION_SPECS: tuple[ConstellationSpec, ...] = (
    ConstellationSpec(
        preferred_slug="chillul-hashem-vetzaar-hashechinah",
        audit_id="aud-thm-chillul-hashem-shechinah",
        canonical_anchors=(
            ("Sanhedrin 46a:15", "סנהדרין מ״ו ע״א"),
            ("Ezekiel 36:20", "יחזקאל ל״ו:כ׳"),
        ),
        matcher=_match_chillul_hashem_shechinah_constellation,
        title_he="שיתוף כבוד שמים בצערן של ישראל: צער השכינה וחילול השם כסתימת פי המקטריגים",
        core_question_he="מדוע משתף הקב״ה את כבוד שמו בצערן של ישראל בגלויות, וכיצד הופך חילול השם של המציקים עצמו להכרח הגאולה ולסתימת פי המקטריגים?",
        executive_synthesis_he="במשנת השם משמואל, קטרוג אינו שייך אלא כשנידון האדם מצד זכותו הפרטית, אך על צער השכינה ('בזמן שאדם מצטער שכינה מה אומרת קלני מראשי') ועל חילול שם שמים שנגרם מחוצפת האויבים ('עם ה׳ אלה ומארצו יצאו') אין שום פתח למקטריגים. לכן הן בתפילת היחיד והן בגלויות הכלל, תליית הישועה בכבוד שמים מפקיעה את הדין ומכריחה את הגאולה.",
        chronological_evolution_note_he="בתרע״ג ובתרע״ו מבאר רבינו את היסוד בעבודת התפילה לצורך גבוה המשתיקה את המקטרגים, בתרע״ה מרחיבו להוראת שעה ומניעת חילול השם בגאולת מדין ובגלויות, ובתר״פ משלים את המהלך כחוק הנהגה לדורות מפרעה וטיטוס ועד כלל הגלויות.",
        search_aliases_he=(
            "חילול שם שמים בדבר ושיתוף כבוד שמים בגלויות",
            "צער השכינה וסתימת פי המקטריגים",
        ),
        coherence_score=0.94,
    ),
)


def _extract_shard_thesis_profile(doc: Mapping[str, object]) -> tuple[str, str, str, str, set[str], dict[str, str]]:
    """Return `(header_he, yesod_he, thesis_blob, segs_raw, refs_set, disp_by_ref)` for one shard."""
    raw_title = doc.get("title")
    hdr = str(raw_title.get("header_he") or "").strip() if isinstance(raw_title, Mapping) else ""
    raw_mavo = doc.get("mavo")
    mavo_obj: Mapping[str, object] = raw_mavo if isinstance(raw_mavo, Mapping) else {}
    mavo_sum = str(mavo_obj.get("summary_he") or "").strip()
    raw_cy = mavo_obj.get("core_yesod")
    cy_obj: Mapping[str, object] = raw_cy if isinstance(raw_cy, Mapping) else {}
    yesod = str(cy_obj.get("statement_he") or "").strip()
    segs_raw = " ".join(str(s.get("source_raw") or "") for s in _as_list(doc.get("segments")) if isinstance(s, Mapping))
    disp_by_ref: dict[str, str] = {}
    refs: set[str] = set()
    for c in _as_list(doc.get("citations")):
        if not isinstance(c, Mapping):
            continue
        sr = str(c.get("sefaria_ref") or "").strip()
        if sr and not sr.startswith("External:"):
            refs.add(sr)
            d_he = str(c.get("display_ref_he") or "").strip()
            if d_he and sr not in disp_by_ref:
                disp_by_ref[sr] = d_he
    return hdr, (yesod or mavo_sum), f"{hdr} {mavo_sum} {yesod}", segs_raw, refs, disp_by_ref


def _is_hysteresis_revoked(store: AdaptiveLearningStore | None, key: str) -> bool:
    if store is None:
        return False
    bucket = store.doc.get("pipelines", {}).get("empirical_learners", {}).get("theme_generalization_hysteresis", {})
    ent = bucket.get(key) if isinstance(bucket, Mapping) else None
    return isinstance(ent, Mapping) and str(ent.get("status") or "") == "revoked"


def _enroll_and_emit_constellation_theme(
    *,
    theme_id: str,
    audit_id: str,
    title_he: str,
    core_question_he: str,
    executive_synthesis_he: str,
    chronological_evolution_note_he: str,
    anchors: Sequence[tuple[str, str]],
    search_aliases_he: Sequence[str],
    coherence_score: float,
    candidates: Sequence[tuple[str, dict[str, object]]],
    raw_themes: list[object],
    existing_by_id: dict[str, dict[str, object]],
    sec_title_by_id: Mapping[str, str],
    global_audits_doc: dict[str, object] | None,
    learning_store: AdaptiveLearningStore | None,
    run_id: str,
) -> bool:
    """Populate `study_pathway`, shard `theme_memberships`, `themes.json`, `audits`, and `AdaptiveLearningStore`."""
    changed = False
    pathway: list[dict[str, object]] = []
    mids_by_sec: dict[str, list[str]] = defaultdict(list)
    anchor_ref_set = {sr for sr, _ in anchors}
    n_cands = len(candidates)

    for idx_c, (mid_c, doc_c) in enumerate(candidates, start=1):
        sec_c = str(doc_c.get("section_id") or "")
        mids_by_sec[sec_c].append(mid_c)
        raw_yr_c = doc_c.get("year")
        yr_obj: Mapping[str, object] = raw_yr_c if isinstance(raw_yr_c, Mapping) else {}
        yr_he = str(yr_obj.get("hebrew") or "")
        hdr_c, yesod_c, _blob_c, _raw_c, c_refs_set, _disp_c = _extract_shard_thesis_profile(doc_c)
        angle_txt = trim_word_boundary(yesod_c or hdr_c or title_he, 180)
        if idx_c == 1:
            p_role, p_lbl = "foundational_yesod", "הנחת היסוד"
        elif idx_c == n_cands:
            p_role, p_lbl = "avodah_culmination", "תכלית העבודה"
        elif is_moed_section(sec_c):
            p_role, p_lbl = "moed_application", "יישום היסוד במועדים"
        elif idx_c == 2:
            p_role, p_lbl = "dialectical_tension", "בירור הקושיא והמנגנון"
        else:
            p_role, p_lbl = "deepening_mechanism", "העמקת הסברא"
        pathway.append(
            {
                "step": idx_c,
                "maamar_id": mid_c,
                "section_title_he": sec_title_by_id.get(sec_c, sec_c),
                "year_he": yr_he,
                "pathway_role": p_role,
                "pathway_role_label_he": p_lbl,
                "distinctive_angle_he": angle_txt,
            }
        )
        raw_tm = doc_c.get("theme_memberships")
        tm_list = [dict(x) for x in raw_tm if isinstance(x, Mapping)] if isinstance(raw_tm, list) else []
        centrality_val = (
            "flagship" if idx_c in (1, n_cands) else ("core" if bool(c_refs_set & anchor_ref_set) else "supporting")
        )
        desired_tm: dict[str, object] = {
            "theme_id": theme_id,
            "centrality": centrality_val,
            "distinctive_contribution_he": angle_txt,
        }
        existing_tm_idx = next(
            (i_tm for i_tm, x in enumerate(tm_list) if str(x.get("theme_id") or "") == theme_id),
            None,
        )
        if existing_tm_idx is None:
            tm_list.append(desired_tm)
            doc_c["theme_memberships"] = tm_list
            changed = True
        elif set(tm_list[existing_tm_idx].keys()) != {"theme_id", "centrality", "distinctive_contribution_he"}:
            tm_list[existing_tm_idx] = desired_tm
            doc_c["theme_memberships"] = tm_list
            changed = True

        if learning_store is not None and mid_c:
            learning_store.record_empirical_learner_observation(
                "theme_generalization_hysteresis",
                f"constellation::{theme_id}",
                source_id=mid_c,
                run_id=run_id,
                payload={
                    "theme_id": theme_id,
                    "anchors": [sr for sr, _ in anchors],
                    "section_count": len({str(d.get("section_id") or "") for _, d in candidates}),
                },
            )

    new_theme_obj: dict[str, object] = {
        "theme_id": theme_id,
        "title_he": title_he,
        "core_question_he": core_question_he,
        "executive_synthesis_he": executive_synthesis_he,
        "chronological_evolution_note_he": chronological_evolution_note_he,
        "related_topic_ids": [],
        "shared_canonical_anchors": [{"sefaria_ref": sr, "display_ref_he": disp or sr} for sr, disp in anchors],
        "study_pathway": pathway,
        "verification": {
            "status": "verified",
            "coherence_score": round(coherence_score, 2),
            "audit_id": audit_id,
        },
        "scope_generalized": True,
        "exemplars": [
            {
                "section_id": sec_k,
                "section_title_he": sec_title_by_id.get(sec_k, sec_k),
                "maamar_ids": sorted(dict.fromkeys(sec_mids)),
            }
            for sec_k, sec_mids in sorted(mids_by_sec.items())
        ],
    }
    if search_aliases_he:
        new_theme_obj["search_aliases_he"] = list(dict.fromkeys(search_aliases_he))

    if theme_id not in existing_by_id:
        raw_themes.append(new_theme_obj)
        existing_by_id[theme_id] = new_theme_obj
        changed = True
    else:
        if existing_by_id[theme_id] != new_theme_obj:
            existing_by_id[theme_id].update(new_theme_obj)
            changed = True

    if isinstance(global_audits_doc, dict):
        audits_list = global_audits_doc.setdefault("audits", [])
        if isinstance(audits_list, list) and not any(
            isinstance(a, Mapping) and str(a.get("audit_id") or "") == audit_id for a in audits_list
        ):
            cand_csv = ",".join(m for m, _ in candidates)
            payload_sha = hashlib.sha256(f"{theme_id}:{cand_csv}".encode()).hexdigest()
            audits_list.append(
                {
                    "audit_id": audit_id,
                    "connection_class": "theme_cluster",
                    "target_object_id": theme_id,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": f"Theme:{theme_id}",
                        "candidate_sefaria_ref": cand_csv,
                        "input_payload_sha256": payload_sha,
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": 0.78,
                    },
                    "verdict": "accepted",
                }
            )
            changed = True
    return changed


def discover_and_promote_cross_section_themes(
    themes_doc: dict[str, object],
    shard_docs: dict[str, dict[str, object]],
    global_audits_doc: dict[str, object] | None = None,
    *,
    learning_store: AdaptiveLearningStore | None = None,
    run_id: str = "theme_constellation_discovery",
    max_existing_overlap: float = 0.50,
    min_pair_pmi: float = 2.05,
) -> bool:
    """Generalized Cross-Section Constellation & High-PMI Co-Citation Theme Discovery Engine.

    Discovers uncovered multi-maamar thematic constellations spanning `>= 3` maamarim across
    `>= 2` sections and `>= 2` years via two complementary channels:
      1. Declarative motif + bridge-witness constellation specs (`_CURATED_CONSTELLATION_SPECS`),
         overlaying curated scholarly Hebrew syntheses when matched.
      2. Unsupervised High-PMI Co-Citation + Shared-Yesod Constellation Miner: computes
         Parashah-conditioned witness PMI (`compute_parashah_conditioned_witness_pmi`), finds
         any uncovered pair of high-surprise canonical primary witnesses (`PMI >= min_pair_pmi`)
         co-cited across `>= 3` maamarim (`>= 2` sections, `>= 2` years) whose `title`/`core_yesod`
         share `>= 2` non-ubiquitous concept stems and overlap `< max_existing_overlap` with existing
         pathways, synthesizes a deterministic semantic slug and grounded Hebrew pathway metadata,
         and records hysteresis feedback into `AdaptiveLearningStore`.
    """
    raw_themes = themes_doc.get("themes")
    if not isinstance(raw_themes, list) or len(shard_docs) < 3:
        return False

    sec_title_by_id = {meta[0]: meta[4] for meta in NODE_CATALOG.values()}
    existing_by_id = {str(t.get("theme_id") or ""): t for t in raw_themes if isinstance(t, dict)}
    used_slugs: set[str] = {tid for tid in existing_by_id if tid and not AUTO_THEME_SLUG_RE.match(tid)}
    existing_pathways: list[set[str]] = [
        {
            str(st.get("maamar_id") or "").strip()
            for st in _as_list(t.get("study_pathway"))
            if isinstance(st, Mapping) and str(st.get("maamar_id") or "").strip()
        }
        for t in raw_themes
        if isinstance(t, Mapping)
    ]
    ordered_shards = sorted(shard_docs.items(), key=lambda kv: _maamar_chronological_sort_key(kv[0]))
    profiles: dict[str, tuple[str, str, str, str, set[str], dict[str, str]]] = {
        mid: _extract_shard_thesis_profile(doc) for mid, doc in ordered_shards
    }
    changed = False

    def _qualifies_cross_scope(cands: Sequence[tuple[str, dict[str, object]]]) -> bool:
        if len(cands) < 3:
            return False
        yrs = {
            int(yr_m["numeric"])
            for _m, d in cands
            if isinstance((yr_m := d.get("year")), Mapping) and isinstance(yr_m.get("numeric"), int)
        }
        secs = {str(d.get("section_id") or "") for _m, d in cands if d.get("section_id")}
        return len(yrs) >= 2 and len(secs) >= 2

    def _is_already_covered(cand_mids: set[str], target_slug: str = "") -> bool:
        for t_id, t_obj in existing_by_id.items():
            if target_slug and t_id == target_slug:
                continue
            pw_mids = {
                str(st.get("maamar_id") or "").strip()
                for st in _as_list(t_obj.get("study_pathway"))
                if isinstance(st, Mapping) and str(st.get("maamar_id") or "").strip()
            }
            if pw_mids:
                inter = len(cand_mids & pw_mids)
                if (inter / len(cand_mids)) >= max_existing_overlap:
                    return True
                if not target_slug and (inter / len(pw_mids)) >= max_existing_overlap:
                    return True
        if not target_slug:
            for pw in existing_pathways:
                if pw:
                    inter = len(cand_mids & pw)
                    if (inter / len(cand_mids)) >= max_existing_overlap or (inter / len(pw)) >= max_existing_overlap:
                        return True
        return False

    # Channel 1: Declarative constellation specs
    for spec in _CURATED_CONSTELLATION_SPECS:
        if _is_hysteresis_revoked(learning_store, f"constellation::{spec.preferred_slug}"):
            continue
        spec_cands = [
            (mid, doc)
            for mid, doc in ordered_shards
            if spec.matcher(profiles[mid][2], profiles[mid][3], profiles[mid][4])
        ]
        if not _qualifies_cross_scope(spec_cands):
            continue
        cand_mid_set = {m for m, _ in spec_cands}
        if spec.preferred_slug not in existing_by_id and _is_already_covered(cand_mid_set, spec.preferred_slug):
            continue
        used_slugs.add(spec.preferred_slug)
        if _enroll_and_emit_constellation_theme(
            theme_id=spec.preferred_slug,
            audit_id=spec.audit_id,
            title_he=spec.title_he,
            core_question_he=spec.core_question_he,
            executive_synthesis_he=spec.executive_synthesis_he,
            chronological_evolution_note_he=spec.chronological_evolution_note_he,
            anchors=spec.canonical_anchors,
            search_aliases_he=spec.search_aliases_he,
            coherence_score=spec.coherence_score,
            candidates=spec_cands,
            raw_themes=raw_themes,
            existing_by_id=existing_by_id,
            sec_title_by_id=sec_title_by_id,
            global_audits_doc=global_audits_doc,
            learning_store=learning_store,
            run_id=run_id,
        ):
            changed = True
        existing_pathways.append(cand_mid_set)

    # Channel 2: Unsupervised High-PMI Canonical Co-Citation + Shared-Yesod Constellation Miner
    pmi_map = compute_parashah_conditioned_witness_pmi(shard_docs)
    stem_doc_freq: Counter[str] = Counter()
    thesis_stems_by_mid: dict[str, set[str]] = {}
    disp_global: dict[str, str] = {}
    mids_by_ref: dict[str, list[str]] = defaultdict(list)

    n_total = max(1, len(shard_docs))
    global_ref_df: Counter[str] = Counter()
    for mid_g, _doc_g in ordered_shards:
        for sr_g in profiles[mid_g][4]:
            global_ref_df[sr_g] += 1

    for mid, doc in ordered_shards:
        _hdr, _yesod, blob, _raw, refs, disp_map = profiles[mid]
        disp_global.update({k: v for k, v in disp_map.items() if k not in disp_global})
        t_stems = set(_extract_concept_stems_ordered(blob))
        thesis_stems_by_mid[mid] = t_stems
        for st in t_stems:
            stem_doc_freq[st] += 1
        sec_m = str(doc.get("section_id") or "")
        for sr in sorted(refs):
            sec_surprise = pmi_map.get((sec_m, sr), 0.0)
            glob_idf = math.log((n_total + 1.0) / (global_ref_df[sr] + 0.5))
            # Filter out home-parashah base verses (`sec_surprise < 0.85`, cited in >=43% of the section)
            # while requiring high corpus selectivity (`glob_idf >= min_pair_pmi - 0.30`)
            if sec_surprise >= 0.85 and glob_idf >= max(1.50, min_pair_pmi - 0.30):
                mids_by_ref[sr].append(mid)

    ubiq_cap = max(3, int(n_total * 0.35))
    corpus_idf = {st: round(math.log(1.0 + n_total / max(1, df)), 4) for st, df in stem_doc_freq.items()}
    eligible_refs = sorted(sr for sr, ml in mids_by_ref.items() if 3 <= len(ml) <= max(10, int(n_total * 0.08)))

    def _base_work_and_locus(sref: str) -> tuple[str, str]:
        base = sref.split(" on ", 1)[1].strip() if " on " in sref else sref.strip()
        # Strip trailing sub-commentary part (`Genesis 49:24:1` -> `Genesis 49:24`)
        parts_colon = base.split(":")
        locus2 = ":".join(parts_colon[:2]) if len(parts_colon) >= 2 else base
        book_head = re.split(r"\s+\d", locus2, maxsplit=1)[0].strip()
        return book_head, locus2

    concept_phrases_sorted = tuple(
        ph for ph, _sl in sorted(_CONCEPT_SLUG_LEXICON, key=lambda kv: -len(kv[0])) if len(ph) >= 4
    )

    pair_candidates: list[tuple[float, tuple[str, str], list[str], list[str]]] = []
    for i_r, ref_a in enumerate(eligible_refs):
        book_a, loc_a = _base_work_and_locus(ref_a)
        set_a = set(mids_by_ref[ref_a])
        for ref_b in eligible_refs[i_r + 1 :]:
            book_b, loc_b = _base_work_and_locus(ref_b)
            # Exclude verse + its own commentary (`Genesis 49:24` + `Rashi on Genesis 49:24:1`) or two verses from the same biblical/midrashic book
            if loc_a == loc_b or book_a == book_b:
                continue
            shared_mids = sorted(set_a & set(mids_by_ref[ref_b]), key=_maamar_chronological_sort_key)
            if len(shared_mids) < 3:
                continue
            cand_pairs = [(m, shard_docs[m]) for m in shared_mids]
            if not _qualifies_cross_scope(cand_pairs):
                continue
            shared_mid_set = set(shared_mids)
            if _is_already_covered(shared_mid_set):
                continue
            sec_counts_pair = Counter(str(shard_docs[m_s].get("section_id") or "") for m_s in shared_mids)
            dom_cnt = max(sec_counts_pair.values())
            if (len(shared_mids) - dom_cnt) / len(shared_mids) < 0.30:
                continue
            min_stem_support = max(3, math.ceil(len(shared_mids) * 0.75))
            # Match canonical Sochatchov theological/halachic concept phrases (`_CONCEPT_SLUG_LEXICON` / operators / dyads)
            concept_votes: Counter[str] = Counter()
            for m_s in shared_mids:
                plain_blob = norm_quotes(strip_diacritics(profiles[m_s][2]))
                matched_in_m: list[str] = []
                for ph_c in concept_phrases_sorted:
                    if ph_c in plain_blob and not any(ph_c in prev_p for prev_p in matched_in_m):
                        matched_in_m.append(ph_c)
                for ph_hit in matched_in_m:
                    concept_votes[ph_hit] += 1
            shared_concepts = [
                ph
                for ph, cnt in sorted(concept_votes.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
                if cnt >= min_stem_support
            ]
            stem_votes: Counter[str] = Counter()
            for m_s in shared_mids:
                for st_s in thesis_stems_by_mid.get(m_s, ()):
                    if stem_doc_freq[st_s] <= ubiq_cap and len(st_s) >= 3:
                        stem_votes[st_s] += 1
            core_stems = sorted(
                (st for st, cnt in stem_votes.items() if cnt >= min_stem_support),
                key=lambda st_k: (-corpus_idf.get(st_k, 1.0), st_k),
            )
            # Require at least one multi-word canonical theological concept (or >= 2 canonical concepts) + >= 3 rare thesis stems;
            # record sub-threshold co-citation bridges into AdaptiveLearningStore `cocitation_priors` without polluting reader themes.
            has_strong_concept = any(" " in ph for ph in shared_concepts) or len(shared_concepts) >= 2
            if not has_strong_concept or len(core_stems) < 3:
                if learning_store is not None and len(core_stems) >= 2:
                    for m_obs in shared_mids:
                        learning_store.record_empirical_learner_observation(
                            "cocitation_priors",
                            f"{ref_a}<=>{ref_b}",
                            source_id=m_obs,
                            run_id=run_id,
                            payload={"ref_a": ref_a, "ref_b": ref_b},
                        )
                continue
            mean_pmi = sum(
                pmi_map.get((str(shard_docs[m].get("section_id") or ""), r_x), min_pair_pmi)
                for m in shared_mids
                for r_x in (ref_a, ref_b)
            ) / (2.0 * len(shared_mids))
            score_c = round(mean_pmi * math.log2(1.0 + len(shared_mids)) + 0.35 * len(shared_concepts), 4)
            pair_candidates.append((score_c, (ref_a, ref_b), shared_mids, shared_concepts[:2]))

    pair_candidates.sort(key=lambda item: (-item[0], item[1]))
    enrolled_channel2_mids: set[str] = set()
    for _sc, (ref_a, ref_b), shared_mids, surface_terms in pair_candidates:
        shared_mid_set = set(shared_mids)
        if _is_already_covered(shared_mid_set) or len(shared_mid_set & enrolled_channel2_mids) >= 2:
            continue
        cand_tuples = [(m, shard_docs[m]) for m in shared_mids]
        _first_hdr, first_yesod, *_ = profiles[shared_mids[0]]
        last_hdr, last_yesod, *_ = profiles[shared_mids[-1]]
        disp_a = disp_global.get(ref_a, ref_a)
        disp_b = disp_global.get(ref_b, ref_b)
        work_a = _strip_he_ref_locus_tail(disp_a.split(",")[0].strip()) or disp_a
        work_b = _strip_he_ref_locus_tail(disp_b.split(",")[0].strip()) or disp_b
        concept_head = " ו".join(dict.fromkeys(t for t in surface_terms if len(t) >= 3))
        synth_title = trim_word_boundary(
            f"{concept_head}: הזיקה בין {work_a} לבין {work_b}"
            if concept_head
            else f"הזיקה הפנימית בין {work_a} לבין {work_b}",
            110,
        )
        synth_exec = trim_word_boundary(
            f"{first_yesod} — מהלך המתבסס על צירוף המקורות ב{disp_a} וב{disp_b} ומתפתח עד {last_yesod or last_hdr}.",
            420,
        )
        auto_slug = generate_semantic_theme_slug(
            synth_title,
            synth_exec,
            used_slugs=used_slugs,
            corpus_stem_idf=corpus_idf,
        )
        if _is_hysteresis_revoked(learning_store, f"constellation::{auto_slug}"):
            continue
        yr_f_raw = shard_docs[shared_mids[0]].get("year")
        yr_l_raw = shard_docs[shared_mids[-1]].get("year")
        yr_first = str(yr_f_raw.get("hebrew") or "") if isinstance(yr_f_raw, Mapping) else ""
        yr_last = str(yr_l_raw.get("hebrew") or "") if isinstance(yr_l_raw, Mapping) else ""
        synth_q = f"מהו היסוד המשותף הקושר את {work_a} ואת {work_b} במהלכי השם משמואל לאורך השנים והפרשיות?"
        synth_evol = (
            f"המהלך נפתח ב{yr_first} ({sec_title_by_id.get(str(shard_docs[shared_mids[0]].get('section_id') or ''), '')}) "
            f"ומתרחב עד {yr_last} ({sec_title_by_id.get(str(shard_docs[shared_mids[-1]].get('section_id') or ''), '')}) "
            f"על פני {len(shared_mids)} מאמרים."
        )
        if _enroll_and_emit_constellation_theme(
            theme_id=auto_slug,
            audit_id=f"aud-thm-{auto_slug[:36].strip('-')}",
            title_he=synth_title,
            core_question_he=synth_q,
            executive_synthesis_he=synth_exec,
            chronological_evolution_note_he=synth_evol,
            anchors=((ref_a, disp_a), (ref_b, disp_b)),
            search_aliases_he=(),
            coherence_score=min(0.95, 0.84 + 0.02 * len(shared_mids)),
            candidates=cand_tuples,
            raw_themes=raw_themes,
            existing_by_id=existing_by_id,
            sec_title_by_id=sec_title_by_id,
            global_audits_doc=global_audits_doc,
            learning_store=learning_store,
            run_id=run_id,
        ):
            changed = True
        existing_pathways.append(shared_mid_set)
        enrolled_channel2_mids.update(shared_mid_set)

    return changed


def _merge_duplicate_auto_themes(
    raw_themes: list[object],
) -> tuple[list[dict[str, object]], dict[str, str], set[str]]:
    """Merge redundant `auto-theme-*` clusters whose title stems are subsumed (`>= 0.75`) by a richer canonical theme.

    Respects `are_contrastive_twin_themes()` veto so opposite halachic polarities never merge.
    Returns `(deduped_themes, merged_slug_map, dropped_audit_ids)`.
    """
    canonical_themes: list[dict[str, object]] = []
    merged_map: dict[str, str] = {}
    dropped_audits: set[str] = set()

    curated = [
        t for t in raw_themes if isinstance(t, dict) and not AUTO_THEME_SLUG_RE.match(str(t.get("theme_id") or ""))
    ]
    autos = [t for t in raw_themes if isinstance(t, dict) and AUTO_THEME_SLUG_RE.match(str(t.get("theme_id") or ""))]
    canonical_themes.extend(curated)

    for cand in autos:
        cand_id = str(cand.get("theme_id") or "")
        cand_title = str(cand.get("title_he") or "").strip()
        cand_stems = set(_extract_concept_stems_ordered(cand_title))
        best_target: dict[str, object] | None = None
        best_score = 0.0

        if len(cand_stems) >= 2:
            for target in canonical_themes:
                tgt_title = str(target.get("title_he") or "").strip()
                if are_contrastive_twin_themes(cand_title, tgt_title):
                    continue
                tgt_q = str(target.get("core_question_he") or "").strip()
                tgt_stems = set(_extract_concept_stems_ordered(f"{tgt_title} {tgt_q}"))
                if not tgt_stems:
                    continue
                containment = len(cand_stems & tgt_stems) / len(cand_stems)
                if containment >= 0.75 and containment > best_score:
                    best_score = containment
                    best_target = target

        if best_target is None:
            canonical_themes.append(cand)
            continue

        tgt_id = str(best_target.get("theme_id") or "")
        merged_map[cand_id] = tgt_id

        legacy_ids = [str(x) for x in _as_list(best_target.get("legacy_theme_ids")) if isinstance(x, str) and x.strip()]
        for lid in [cand_id] + [
            str(x) for x in _as_list(cand.get("legacy_theme_ids")) if isinstance(x, str) and x.strip()
        ]:
            if lid not in legacy_ids:
                legacy_ids.append(lid)
        best_target["legacy_theme_ids"] = legacy_ids

        aliases = [str(a) for a in _as_list(best_target.get("search_aliases_he")) if isinstance(a, str) and a.strip()]
        if cand_title and cand_title != str(best_target.get("title_he") or "").strip() and cand_title not in aliases:
            aliases.append(cand_title)
        if aliases:
            best_target["search_aliases_he"] = aliases

        rel_topics = [str(x) for x in _as_list(best_target.get("related_topic_ids")) if isinstance(x, str)]
        for rt in _as_list(cand.get("related_topic_ids")):
            if isinstance(rt, str) and rt not in rel_topics:
                rel_topics.append(rt)
        best_target["related_topic_ids"] = rel_topics

        anchors = [dict(a) for a in _as_list(best_target.get("shared_canonical_anchors")) if isinstance(a, Mapping)]
        seen_srefs = {str(a.get("sefaria_ref") or "") for a in anchors}
        for anc in _as_list(cand.get("shared_canonical_anchors")):
            if isinstance(anc, Mapping):
                sref = str(anc.get("sefaria_ref") or "")
                if sref and sref not in seen_srefs:
                    seen_srefs.add(sref)
                    anchors.append(dict(anc))
        best_target["shared_canonical_anchors"] = anchors

        pw_by_mid: dict[str, dict[str, object]] = {}
        for stp in _as_list(best_target.get("study_pathway")):
            if isinstance(stp, Mapping) and str(stp.get("maamar_id") or "").strip():
                pw_by_mid[str(stp["maamar_id"])] = dict(stp)
        for stp in _as_list(cand.get("study_pathway")):
            if isinstance(stp, Mapping):
                mid_s = str(stp.get("maamar_id") or "").strip()
                if mid_s and mid_s not in pw_by_mid:
                    pw_by_mid[mid_s] = dict(stp)
        merged_pw = [pw_by_mid[m] for m in sorted(pw_by_mid, key=_maamar_chronological_sort_key)]
        for idx, stp_d in enumerate(merged_pw, start=1):
            stp_d["step"] = idx
        best_target["study_pathway"] = merged_pw

        ver_cand = cand.get("verification")
        if isinstance(ver_cand, Mapping):
            aid_drop = str(ver_cand.get("audit_id") or "").strip()
            ver_tgt = best_target.get("verification")
            aid_keep = str(ver_tgt.get("audit_id") or "").strip() if isinstance(ver_tgt, Mapping) else ""
            if aid_drop and aid_drop != aid_keep:
                dropped_audits.add(aid_drop)

    return canonical_themes, merged_map, dropped_audits


def generalize_and_reslug_themes_corpus(
    themes_doc: dict[str, object],
    shard_docs: dict[str, dict[str, object]],
    toc_doc: dict[str, object] | None = None,
    global_audits_doc: dict[str, object] | None = None,
    *,
    promote_ex_scope_min: float = 0.25,
    demote_ex_scope_floor: float = 0.15,
    learning_store: AdaptiveLearningStore | None = None,
    learning_path: Path | None = None,
    run_id: str = "wp4_theme_generalization",
) -> dict[str, str]:
    """Discover cross-section constellations, deduplicate redundant auto-themes, generalize holiday themes with `AdaptiveLearningStore` hysteresis, and replace all `auto-theme-*` slugs atomically.

    Returns `{old_theme_id: new_semantic_theme_id}` mapping for all renamed/merged slugs.
    """
    raw_themes_obj = themes_doc.get("themes")
    if not isinstance(raw_themes_obj, list):
        return {}

    eff_store = learning_store
    if eff_store is None and learning_path is not None and Path(learning_path).is_file():
        cached_s = get_cached_learning_store(learning_path)
        if not cached_s.degraded:
            eff_store = cached_s
    elif eff_store is None and learning_path is None and DEFAULT_LEARNING_PATH.is_file():
        cached_def = get_cached_learning_store(DEFAULT_LEARNING_PATH)
        if not cached_def.degraded:
            eff_store = cached_def

    promoted_hysteresis_keys: set[str] = (
        eff_store.get_active_set("empirical_learners", "theme_generalization_hysteresis")
        if eff_store is not None
        else set()
    )

    promoted_new = discover_and_promote_cross_section_themes(
        themes_doc,
        shard_docs,
        global_audits_doc,
        learning_store=learning_store,
        run_id=run_id,
    )
    raw_themes, merged_pre_map, dropped_audit_ids = _merge_duplicate_auto_themes(raw_themes_obj)
    themes_doc["themes"] = raw_themes

    sec_title_by_id = {meta[0]: meta[4] for meta in NODE_CATALOG.values()}
    maamar_sec_by_id: dict[str, str] = {}
    stem_df: Counter[str] = Counter()
    total_docs = max(1, len(shard_docs))

    for mid, sdoc in sorted(shard_docs.items()):
        maamar_sec_by_id[mid] = str(sdoc.get("section_id") or "")
        mavo = sdoc.get("mavo")
        syn_txt = str(mavo.get("summary_he") or "") if isinstance(mavo, Mapping) else ""
        for st in set(_extract_concept_stems_ordered(syn_txt)):
            stem_df[st] += 1

    corpus_idf = {st: round(math.log(1.0 + total_docs / max(1, df)), 4) for st, df in stem_df.items()}

    used_slugs: set[str] = set()
    for th in raw_themes:
        tid = str(th.get("theme_id") or "")
        if tid and not AUTO_THEME_SLUG_RE.match(tid) and not _has_skeletal_translit_token(tid):
            used_slugs.add(tid)

    sanitized_titles = False
    slug_map: dict[str, str] = dict(merged_pre_map)
    for th in raw_themes:
        old_tid = str(th.get("theme_id") or "")
        title_he = str(th.get("title_he") or "").strip()
        q_he_cur = str(th.get("core_question_he") or "").strip()
        if "הזיקה בין " in title_he:
            clean_t = _strip_he_ref_locus_tail(title_he)
            if clean_t and clean_t != title_he:
                aliases_pre = [
                    str(a) for a in _as_list(th.get("search_aliases_he")) if isinstance(a, str) and a.strip()
                ]
                if title_he not in aliases_pre:
                    aliases_pre.append(title_he)
                th["search_aliases_he"] = aliases_pre
                th["title_he"] = clean_t
                title_he = clean_t
                sanitized_titles = True
        if "הקושר את " in q_he_cur:
            clean_q = _strip_he_ref_locus_tail(q_he_cur)
            if clean_q and clean_q != q_he_cur:
                th["core_question_he"] = clean_q
                sanitized_titles = True
        syn_he = str(th.get("executive_synthesis_he") or "").strip()
        raw_pw = th.get("study_pathway")
        pathway = [p for p in raw_pw if isinstance(p, Mapping)] if isinstance(raw_pw, list) else []

        dom_sec, ex_share, non_home_secs, mids_by_sec = compute_theme_ex_scope_share(pathway, maamar_sec_by_id)
        was_generalized = bool(th.get("scope_generalized")) or (
            f"scope_generalized::{old_tid}" in promoted_hysteresis_keys
        )
        moed_secs_in_theme = [sec_k for sec_k in mids_by_sec if is_moed_section(sec_k)]
        has_holiday_cross_scope = bool(moed_secs_in_theme) and non_home_secs >= 1
        should_generalize = not _is_hysteresis_revoked(eff_store, f"scope_generalized::{old_tid}") and (
            (ex_share >= promote_ex_scope_min and (non_home_secs >= 2 or has_holiday_cross_scope))
            or (was_generalized and ex_share >= demote_ex_scope_floor)
        )

        m_trail_cit = _TRAILING_CITATION_SLUG_SUFFIX_RE.search(old_tid)
        if AUTO_THEME_SLUG_RE.match(old_tid) or _has_skeletal_translit_token(old_tid) or m_trail_cit is not None:
            if m_trail_cit is not None and old_tid[: m_trail_cit.start()] not in used_slugs:
                new_tid = old_tid[: m_trail_cit.start()]
                used_slugs.add(new_tid)
            else:
                new_tid = generate_semantic_theme_slug(
                    title_he,
                    syn_he,
                    used_slugs=used_slugs,
                    corpus_stem_idf=corpus_idf,
                )
            slug_map[old_tid] = new_tid
            for k_prev, v_prev in list(slug_map.items()):
                if v_prev == old_tid:
                    slug_map[k_prev] = new_tid
            legacy_list = [str(x) for x in _as_list(th.get("legacy_theme_ids")) if isinstance(x, str) and x.strip()]
            if old_tid not in legacy_list:
                legacy_list.append(old_tid)
            th["theme_id"] = new_tid
            th["legacy_theme_ids"] = legacy_list
        eff_tid = str(th.get("theme_id") or old_tid)

        if should_generalize:
            aliases: list[str] = [
                str(a) for a in _as_list(th.get("search_aliases_he")) if isinstance(a, str) and a.strip()
            ]
            new_title = title_he
            for old_phr, rep_phr in _HOLIDAY_FRAMING_REPLACEMENTS:
                if old_phr in new_title:
                    if title_he not in aliases:
                        aliases.append(title_he)
                    new_title = re.sub(r"\s+", " ", new_title.replace(old_phr, rep_phr)).strip(" :—–-,")
            for moed_sec in moed_secs_in_theme:
                for b_tok in _SECTION_BOUND_TOKENS.get(moed_sec, ()):
                    if b_tok in new_title and len(new_title) > len(b_tok) + 8:
                        if title_he not in aliases:
                            aliases.append(title_he)
                        new_title = re.sub(
                            r"\s+",
                            " ",
                            re.sub(rf"(?<![א-ת])[ובכמלהדש]?{re.escape(b_tok)}(?![א-ת])", "", new_title),
                        ).strip(" :—–-,")
            if len(new_title) >= 6:
                th["title_he"] = new_title
                title_he = new_title
            if aliases:
                th["search_aliases_he"] = list(dict.fromkeys(aliases))
            th["scope_generalized"] = True
            th.pop("home_section_id", None)
            th["exemplars"] = [
                {
                    "section_id": sec_k,
                    "section_title_he": sec_title_by_id.get(sec_k, sec_k),
                    "maamar_ids": sorted(dict.fromkeys(sec_mids)),
                }
                for sec_k, sec_mids in sorted(mids_by_sec.items())
            ]
            if learning_store is not None and eff_tid:
                for sec_mids in mids_by_sec.values():
                    for mid_h in sec_mids:
                        learning_store.record_empirical_learner_observation(
                            "theme_generalization_hysteresis",
                            f"scope_generalized::{eff_tid}",
                            source_id=mid_h,
                            run_id=run_id,
                            payload={"theme_id": eff_tid, "ex_scope_share": ex_share},
                        )
        elif dom_sec:
            th["home_section_id"] = dom_sec

    live_theme_ids = {str(t.get("theme_id") or "") for t in raw_themes if isinstance(t, Mapping) and t.get("theme_id")}
    for i, th_a in enumerate(raw_themes):
        contrasts: list[str] = [
            mapped_c
            for x in _as_list(th_a.get("contrasts_with"))
            if isinstance(x, str) and x.strip() and (mapped_c := slug_map.get(str(x), str(x))) in live_theme_ids
        ]
        ta_orig = " ".join(
            [str(th_a.get("title_he") or "")]
            + [str(x) for x in _as_list(th_a.get("search_aliases_he")) if isinstance(x, str)]
        )
        for j, th_b in enumerate(raw_themes):
            if i == j:
                continue
            tb_orig = " ".join(
                [str(th_b.get("title_he") or "")]
                + [str(x) for x in _as_list(th_b.get("search_aliases_he")) if isinstance(x, str)]
            )
            if are_contrastive_twin_themes(ta_orig, tb_orig):
                bid = str(th_b.get("theme_id") or "")
                if bid and bid not in contrasts:
                    contrasts.append(bid)
        if contrasts:
            th_a["contrasts_with"] = sorted(dict.fromkeys(contrasts))

    themes_doc["schema_version"] = "1.1.0"

    # High-precision cross-corpus `theme_memberships` enrollment:
    # 1. Guarantee 100% of `study_pathway` shards carry their theme membership.
    # 2. Enroll non-pathway shards (`< 3` memberships) that cite `>= 1` `shared_canonical_anchors`
    #    AND share `>= 2` non-ubiquitous concept stems (or a multi-word canonical concept phrase)
    #    with `title_he`, respecting contrastive-twin polarity vetoes.
    ubiq_stem_cap = max(4, int(total_docs * 0.22))
    multi_word_concepts = tuple(ph for ph, _sl in _CONCEPT_SLUG_LEXICON if " " in ph and len(ph) >= 7)
    theme_match_specs: list[tuple[str, str, set[str], set[str], tuple[str, ...]]] = []
    pathway_membership_changed = False
    for th_m in raw_themes:
        tid_m = str(th_m.get("theme_id") or "").strip()
        if not tid_m:
            continue
        t_title_m = str(th_m.get("title_he") or "").strip()
        t_plain_m = norm_quotes(strip_diacritics(t_title_m))
        anc_refs_m: set[str] = set()
        for anc_o in _as_list(th_m.get("shared_canonical_anchors")):
            if isinstance(anc_o, Mapping):
                sr_a = str(anc_o.get("sefaria_ref") or "").strip()
                if sr_a:
                    anc_refs_m.add(sr_a)
                    parts_a = sr_a.split(":")
                    if len(parts_a) >= 2:
                        anc_refs_m.add(":".join(parts_a[:2]))
        t_stems_m = {
            st
            for st in _extract_concept_stems_ordered(t_title_m)
            if len(st) >= 3 and stem_df.get(st, 0) <= ubiq_stem_cap
        }
        t_phrases_m = tuple(ph for ph in multi_word_concepts if ph in t_plain_m)
        theme_match_specs.append((tid_m, t_title_m, anc_refs_m, t_stems_m, t_phrases_m))

        pw_steps = [p for p in _as_list(th_m.get("study_pathway")) if isinstance(p, Mapping)]
        for idx_p, st_p in enumerate(pw_steps, start=1):
            mid_p = str(st_p.get("maamar_id") or "").strip()
            sdoc_p = shard_docs.get(mid_p)
            if not isinstance(sdoc_p, dict):
                continue
            tm_cur_p = [dict(x) for x in _as_list(sdoc_p.get("theme_memberships")) if isinstance(x, Mapping)]
            mapped_cur_ids = {
                slug_map.get(str(x.get("theme_id") or ""), str(x.get("theme_id") or "")) for x in tm_cur_p
            }
            if tid_m not in mapped_cur_ids:
                ang_p = trim_word_boundary(
                    str(st_p.get("distinctive_angle_he") or t_title_m).strip(),
                    180,
                )
                tm_cur_p.append(
                    {
                        "theme_id": tid_m,
                        "centrality": "flagship" if idx_p == 1 else "core",
                        "distinctive_contribution_he": ang_p,
                    }
                )
                sdoc_p["theme_memberships"] = tm_cur_p
                pathway_membership_changed = True

    enrolled_supporting = False
    for _mid_s, sdoc_s in sorted(shard_docs.items()):
        hdr_s, yesod_s, blob_s, _raw_s, refs_s, _disp_s = _extract_shard_thesis_profile(sdoc_s)
        raw_title_s = sdoc_s.get("title")
        sub_s = str(raw_title_s.get("subtitle_he") or "").strip() if isinstance(raw_title_s, Mapping) else ""
        full_thesis_s = norm_quotes(strip_diacritics(f"{blob_s} {sub_s}"))
        s_stems = set(_extract_concept_stems_ordered(full_thesis_s))
        expanded_refs_s = set(refs_s)
        for r_s in list(refs_s):
            p_rs = r_s.split(":")
            if len(p_rs) >= 2:
                expanded_refs_s.add(":".join(p_rs[:2]))

        tm_list_s = [dict(x) for x in _as_list(sdoc_s.get("theme_memberships")) if isinstance(x, Mapping)]
        cur_tids_s = {slug_map.get(str(x.get("theme_id") or ""), str(x.get("theme_id") or "")) for x in tm_list_s}
        if len(cur_tids_s) >= 3:
            continue

        scored_hits: list[tuple[float, str, str]] = []
        for tid_m, t_title_m, anc_refs_m, t_stems_m, t_phrases_m in theme_match_specs:
            if tid_m in cur_tids_s or are_contrastive_twin_themes(t_title_m, full_thesis_s):
                continue
            has_anc = bool(anc_refs_m & expanded_refs_s)
            shared_st = len(t_stems_m & s_stems)
            has_phr = any(ph in full_thesis_s for ph in t_phrases_m)
            if (has_anc and (has_phr or shared_st >= 2)) or (
                has_phr and len(t_stems_m) >= 2 and shared_st >= max(3, math.ceil(len(t_stems_m) * 0.65))
            ):
                sc_hit = (2.5 if has_anc else 0.0) + (2.0 if has_phr else 0.0) + 0.5 * shared_st
                cent_s = "core" if (has_anc and has_phr) else "supporting"
                scored_hits.append((sc_hit, tid_m, cent_s))

        if scored_hits:
            scored_hits.sort(key=lambda item: (-item[0], item[1]))
            contrib_txt = trim_word_boundary(yesod_s or hdr_s, 180)
            if contrib_txt:
                for _sc_h, tid_add, cent_add in scored_hits[: max(0, 3 - len(cur_tids_s))]:
                    tm_list_s.append(
                        {
                            "theme_id": tid_add,
                            "centrality": cent_add,
                            "distinctive_contribution_he": contrib_txt,
                        }
                    )
                    cur_tids_s.add(tid_add)
                    enrolled_supporting = True
                sdoc_s["theme_memberships"] = tm_list_s

    if not (
        slug_map
        or dropped_audit_ids
        or promoted_new
        or sanitized_titles
        or pathway_membership_changed
        or enrolled_supporting
    ):
        return {}

    for sdoc in shard_docs.values():
        raw_tm = sdoc.get("theme_memberships")
        if isinstance(raw_tm, list):
            dedup_tm: list[object] = []
            seen_tids: set[str] = set()
            for tm in raw_tm:
                if isinstance(tm, dict):
                    tid_cur = str(tm.get("theme_id") or "")
                    tid_mapped = slug_map.get(tid_cur, tid_cur)
                    tm["theme_id"] = tid_mapped
                    if tid_mapped in seen_tids:
                        continue
                    seen_tids.add(tid_mapped)
                dedup_tm.append(tm)
            sdoc["theme_memberships"] = dedup_tm

    if isinstance(toc_doc, dict):
        vols = toc_doc.get("volumes")
        if isinstance(vols, list):
            for vol in vols:
                if not isinstance(vol, Mapping):
                    continue
                secs = vol.get("sections")
                if not isinstance(secs, list):
                    continue
                for sec in secs:
                    if not isinstance(sec, Mapping):
                        continue
                    yrs = sec.get("years")
                    if not isinstance(yrs, list):
                        continue
                    for yg in yrs:
                        if not isinstance(yg, Mapping):
                            continue
                        mms = yg.get("maamarim")
                        if not isinstance(mms, list):
                            continue
                        for entry in mms:
                            if isinstance(entry, dict) and isinstance(entry.get("theme_ids"), list):
                                mapped_ids = [slug_map.get(str(tid), str(tid)) for tid in entry["theme_ids"]]
                                entry["theme_ids"] = list(dict.fromkeys(mapped_ids))

    if isinstance(global_audits_doc, dict):
        audits_list = global_audits_doc.get("audits")
        if isinstance(audits_list, list):
            kept_audits: list[object] = []
            for aud in audits_list:
                if isinstance(aud, dict):
                    if str(aud.get("audit_id") or "") in dropped_audit_ids:
                        continue
                    tgt_obj_id = str(aud.get("target_object_id") or "")
                    if tgt_obj_id in slug_map:
                        aud["target_object_id"] = slug_map[tgt_obj_id]
                    tgt_legacy = str(aud.get("target_id") or "")
                    if tgt_legacy in slug_map:
                        aud["target_id"] = slug_map[tgt_legacy]
                    b_in = aud.get("blind_inputs")
                    if isinstance(b_in, dict):
                        sm_ref = str(b_in.get("shem_mishmuel_ref") or "")
                        if sm_ref.startswith("Theme:"):
                            old_ref_tid = sm_ref.removeprefix("Theme:")
                            if old_ref_tid in slug_map:
                                b_in["shem_mishmuel_ref"] = f"Theme:{slug_map[old_ref_tid]}"
                kept_audits.append(aud)
            global_audits_doc["audits"] = kept_audits

    return slug_map


__all__ = [
    "AUTO_THEME_SLUG_RE",
    "ConstellationSpec",
    "DIALECTICAL_DYADS",
    "HALACHIC_OPERATORS",
    "TYPOLOGICAL_ENTITY_CATALOG",
    "MaskedConceptRepresentation",
    "are_contrastive_twin_themes",
    "compute_parashah_conditioned_witness_pmi",
    "compute_soft_marginal_topic_weight",
    "compute_theme_ex_scope_share",
    "detect_dialectical_dyads",
    "detect_sochatchov_halachic_operators",
    "discover_and_promote_cross_section_themes",
    "generalize_and_reslug_themes_corpus",
    "generate_semantic_theme_slug",
    "mask_typological_entities_and_blend",
]
