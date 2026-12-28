"""WP4 Parallels PMI/Operators, Adaptive Typological Entity Masking, Dialectical Dyads, Holiday Generalization & Deterministic 3-Tier Semantic Slugger (`smlib.theme_generalizer`).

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
  4. Coupled De-Anchored Theme Merging, Contrastive-Twin Veto (`contrasts_with` on
     `כבתה אין זקוק לה` vs. `כבתה זקוק לה`), High-Entropy Umbrella Diagnostics,
     Holiday Generalization (`ExScopeShare` `0.25` promotion across cross-section pathways,
     `0.15` hysteresis demotion floor, `exemplars[]` + `search_aliases_he[]`), and
     Deterministic 3-Tier Semantic Slugger replacing all `auto-theme-*` IDs atomically.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import re

from .adaptive_learning import AdaptiveLearningStore
from .catalog import NODE_CATALOG, SECTION_BOUND_TOKENS, SECTION_HOME_ENTITIES, is_moed_section
from .hebrew_norm import STOPWORDS_HE, canonical_prefix_free_stem, fold_final_letters, norm_quotes
from .hebrew_text import strip_diacritics, strip_edge_punct

AUTO_THEME_SLUG_RE = re.compile(r"^(?:auto-)?theme-(?:top-)?\d+$")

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
    ("קבלת עול מלכות שמים", "kabalat-ol-malchut-shamayim"),
    ("עול מלכות שמים", "ol-malchut-shamayim"),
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

    matched_Hits: list[tuple[int, int, str]] = []
    for phrase_he, slug_part in sorted(_CONCEPT_SLUG_LEXICON, key=lambda kv: -len(kv[0])):
        pos = plain_title.find(phrase_he)
        if pos >= 0:
            end_p = pos + len(phrase_he)
            # Enforce word-boundary alignment so short lexicon entries do not match mid-word
            before_ok = pos == 0 or not ("א" <= plain_title[pos - 1] <= "ת")
            after_ok = end_p == len(plain_title) or not ("א" <= plain_title[end_p] <= "ת")
            if before_ok and after_ok and not any(max(pos, cs) < min(end_p, ce) for cs, ce, _ in matched_Hits):
                matched_Hits.append((pos, end_p, slug_part))
        if len(matched_Hits) >= 3:
            break

    # Preserve Hebrew reading order across matched concepts in the title
    matched_Hits.sort(key=lambda item: item[0])
    matched_parts: list[str] = []
    for _, _, sp in matched_Hits:
        if sp not in matched_parts:
            matched_parts.append(sp)

    title_words = _extract_slug_words_ordered(plain_title)
    syn_words = _extract_slug_words_ordered(plain_syn)
    ranked_modifiers = sorted(
        title_words + [w for w in syn_words if w not in title_words],
        key=lambda w: (-float(idf_map.get(fold_final_letters(w), len(w) * 0.5)), w),
    )

    # Supplement single generic 1-word matches (e.g. `torah`, `shabbat`) with distinguishing title words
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

    # Tier 3: Disambiguate collisions via highest-IDF distinguishing Yesod modifier word (no numeric -2 suffixes!)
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

    # Final deterministic alphabetic Concept-Modifier fallback if every stem overlapped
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

    # Pass 1: Seed with human-curated themes first, then process `auto-theme-*` entries in deterministic order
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

        # Record legacy IDs and search aliases on canonical target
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

        # Union related_topic_ids & shared_canonical_anchors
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

        # Merge study_pathway chronologically without duplicate maamar_ids, renumbering step=1..N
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
) -> dict[str, str]:
    """Deduplicate redundant auto-themes, generalize cross-section holiday themes, link contrastive twins, and replace all `auto-theme-*` slugs atomically.

    Returns `{old_theme_id: new_semantic_theme_id}` mapping for all renamed/merged slugs.
    """
    raw_themes_obj = themes_doc.get("themes")
    if not isinstance(raw_themes_obj, list):
        return {}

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

    # Preserve existing human-authored semantic slugs first
    used_slugs: set[str] = set()
    for th in raw_themes:
        tid = str(th.get("theme_id") or "")
        if tid and not AUTO_THEME_SLUG_RE.match(tid):
            used_slugs.add(tid)

    slug_map: dict[str, str] = dict(merged_pre_map)
    for th in raw_themes:
        old_tid = str(th.get("theme_id") or "")
        title_he = str(th.get("title_he") or "").strip()
        syn_he = str(th.get("executive_synthesis_he") or "").strip()
        raw_pw = th.get("study_pathway")
        pathway = [p for p in raw_pw if isinstance(p, Mapping)] if isinstance(raw_pw, list) else []

        dom_sec, ex_share, non_home_secs, mids_by_sec = compute_theme_ex_scope_share(pathway, maamar_sec_by_id)
        was_generalized = bool(th.get("scope_generalized"))
        moed_secs_in_theme = [sec_k for sec_k in mids_by_sec if is_moed_section(sec_k)]
        has_holiday_cross_scope = bool(moed_secs_in_theme) and non_home_secs >= 1
        should_generalize = (ex_share >= promote_ex_scope_min and (non_home_secs >= 2 or has_holiday_cross_scope)) or (
            was_generalized and ex_share >= demote_ex_scope_floor
        )

        # Build exemplars[] and universalize holiday-specific framing when multi-scope threshold is met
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
        elif dom_sec:
            th["home_section_id"] = dom_sec

        # Replace every `auto-theme-*` slug with a deterministic 3-tier semantic slug
        if AUTO_THEME_SLUG_RE.match(old_tid):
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

    # Populate symmetric `contrasts_with` links across contrastive halachic/conceptual twin themes
    for i, th_a in enumerate(raw_themes):
        contrasts: list[str] = [
            slug_map.get(str(x), str(x))
            for x in _as_list(th_a.get("contrasts_with"))
            if isinstance(x, str) and x.strip()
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
    if not slug_map and not dropped_audit_ids:
        return {}

    # Atomically rewrite & deduplicate references across all maamar shards (`theme_memberships`), `toc.json` (`theme_ids`), and `audits/global.json`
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
    "generalize_and_reslug_themes_corpus",
    "generate_semantic_theme_slug",
    "mask_typological_entities_and_blend",
]
