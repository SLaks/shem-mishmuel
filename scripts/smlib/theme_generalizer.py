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
     Holiday Generalization (`ExScopeShare` `0.25` promotion across `>= 2` non-home sections,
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
from .catalog import NODE_CATALOG
from .hebrew_norm import STOPWORDS_HE, fold_final_letters, norm_quotes, strip_proclitics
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
    ("בנר חנוכה", "בעבודת הקודש"),
    ("נר חנוכה:", ""),
    ("בחנוכה:", ""),
    ("לימי החנוכה", ""),
    ("של חנוכה", "של הארה פנימית"),
    ("בחנוכה", ""),
)

_SECTION_BOUND_TOKENS: dict[str, tuple[str, ...]] = {
    "chanukah": ("חנוכה", "נר חנוכה", "יוונים", "חשמונאים", "מתתיהו"),
    "vayeshev": ("מכירת יוסף", "ראובן", "תמר"),
    "miketz": ("חלומות פרעה", "שנות הרעב"),
    "vayigash": ("ויגש אליו יהודה",),
    "vayechi": ("ברכת יעקב",),
    "vaeschanan": ("ואתחנן אל ה'",),
}

# Tier-1 Semantic Concept Lexicon for 3-Tier Deterministic Slugger
_CONCEPT_SLUG_LEXICON: tuple[tuple[str, str], ...] = (
    ("כבתה אין זקוק לה", "kavah-ein-zakuk-lah"),
    ("כבתה זקוק לה", "kavah-zakuk-lah"),
    ("הדלקה עושה מצוה", "hadlakah-osah-mitzvah"),
    ("הנחה עושה מצוה", "hanachah-osah-mitzvah"),
    ("טומאה דחויה בציבור", "tumah-dechuyah-betzibur"),
    ("טומאה הותרה בציבור", "tumah-hutarah-betzibur"),
    ("טומאה הותרה או דחויה", "tumah-hutarah-o-dechuyah"),
    ("מוסיף והולך", "mosif-veholech"),
    ("פוחת והולך", "pochet-veholech"),
    ("פתח ביתו מבחוץ", "petach-beito-mibachutz"),
    ("עד שתכלה רגל מן השוק", "ad-shetechaleh-regel"),
    ("לפרסומי ניסא", "pirsumei-nisa"),
    ("פרסומי ניסא", "pirsumei-nisa"),
    ("הלל והודאה", "hallel-vehodaah"),
    ("אור הגנוז", "ohr-haganuz"),
    ("תורה שבעל פה", "torah-shebaal-peh"),
    ("תורה שבכתב", "torah-shebichtav"),
    ("פך השמן", "pach-hashemen"),
    ("כהן גדול", "kohen-gadol"),
    ("שמן זית", "shemen-zayit"),
    ("מנורת הזהב", "menorat-hazahav"),
    ("התכללות", "hitkalelut"),
    ("אחדות ישראל", "achdut-yisrael"),
    ("אחדות השבטים", "achdut-hashvatim"),
    ("שבת קודש", "shabbat-kodesh"),
    ("הכנה לקדושה", "hachanah-lekedushah"),
    ("יראה ואהבה", "yirah-veahavah"),
    ("מוחין ומידות", "mochin-umidot"),
    ("פנימיות וחיצוניות", "pnimiyut-vechitzoniyut"),
    ("למעלה מן הטבע", "lemalah-min-hateva"),
    ("טבע ונס", "teva-venes"),
    ("מסירות נפש", "mesirut-nefesh"),
    ("תשובה מאהבה", "teshuvah-meahavah"),
    ("מלכות בית דוד", "malchut-beit-david"),
    ("יוסף הצדיק", "yosef-hatzadik"),
    ("שמע ישראל", "shema-yisrael"),
    ("עבודת הלב", "avodat-halev"),
    ("ביטול היש", "bitul-hayesh"),
    ("כח ופועל", "koach-vepoel"),
    ("חפצא וגברא", "cheftza-vegavra"),
    ("כלל ופרט", "klal-uprat"),
    ("אתערותא דלתתא", "itaruta-dletata"),
    ("אתערותא דלעילא", "itaruta-dleila"),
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

    home_map = home_entities_by_section or {
        "vayeshev": frozenset({"יוסף", "יהודה", "יעקב", "שכם"}),
        "miketz": frozenset({"יוסף", "פרעה", "מצרים"}),
        "vayigash": frozenset({"יוסף", "יהודה", "מצרים"}),
        "vayechi": frozenset({"יעקב", "יוסף", "מצרים"}),
    }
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


def _transliterate_hebrew_word(word_he: str) -> str:
    cons = re.sub(r"[^א-ת]", "", strip_diacritics(word_he or ""))
    out = "".join(_HEB_CHAR_TRANSLIT.get(ch, "") for ch in cons)
    out = re.sub(r"(.)\1+", r"\1", out)
    return out.strip("-")


def _extract_concept_stems_ordered(text_he: str) -> list[str]:
    plain = norm_quotes(strip_diacritics(text_he or ""))
    stems: list[str] = []
    seen: set[str] = set()
    for raw_w in plain.split():
        w = strip_edge_punct(raw_w)
        if len(w) < 3 or w in STOPWORDS_HE:
            continue
        st = fold_final_letters(strip_proclitics(w, max_strip=2, min_stem_len=3))
        if len(st) >= 3 and st not in STOPWORDS_HE and st not in seen:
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
    Tier 2: Academic Hebrew consonantal transliteration of top-IDF concept stems.
    Tier 3: On collision, appends the highest-IDF distinguishing `Yesod` concept modifier slug.
    """
    plain_title = norm_quotes(strip_diacritics(title_he or ""))
    plain_syn = norm_quotes(strip_diacritics(synthesis_he or ""))
    idf_map = corpus_stem_idf or {}

    matched_parts: list[str] = []
    consumed_spans: list[tuple[int, int]] = []
    for phrase_he, slug_part in sorted(_CONCEPT_SLUG_LEXICON, key=lambda kv: -len(kv[0])):
        pos = plain_title.find(phrase_he)
        if pos >= 0:
            end_p = pos + len(phrase_he)
            if not any(max(pos, cs) < min(end_p, ce) for cs, ce in consumed_spans):
                consumed_spans.append((pos, end_p))
                if slug_part not in matched_parts:
                    matched_parts.append(slug_part)
        if len(matched_parts) >= 3:
            break

    # Tier 2 fallback: transliterate top-IDF Hebrew concept stems from title_he + synthesis_he
    title_stems = _extract_concept_stems_ordered(plain_title)
    syn_stems = _extract_concept_stems_ordered(plain_syn)
    ranked_modifiers = sorted(
        title_stems + [s for s in syn_stems if s not in title_stems],
        key=lambda s: (-float(idf_map.get(s, len(s) * 0.5)), s),
    )

    if not matched_parts:
        for st in title_stems[:3]:
            tr = _transliterate_hebrew_word(st)
            if len(tr) >= 3 and tr not in matched_parts:
                matched_parts.append(tr)
    if not matched_parts:
        for st in ranked_modifiers[:3]:
            tr = _transliterate_hebrew_word(st)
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


def generalize_and_reslug_themes_corpus(
    themes_doc: dict[str, object],
    shard_docs: dict[str, dict[str, object]],
    toc_doc: dict[str, object] | None = None,
    global_audits_doc: dict[str, object] | None = None,
    *,
    promote_ex_scope_min: float = 0.25,
    demote_ex_scope_floor: float = 0.15,
) -> dict[str, str]:
    """Generalize cross-section holiday themes, link contrastive twins, and replace all `auto-theme-*` slugs atomically.

    Returns `{old_theme_id: new_semantic_theme_id}` mapping for all renamed slugs.
    """
    raw_themes = themes_doc.get("themes")
    if not isinstance(raw_themes, list):
        return {}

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
        if isinstance(th, dict):
            tid = str(th.get("theme_id") or "")
            if tid and not AUTO_THEME_SLUG_RE.match(tid):
                used_slugs.add(tid)

    slug_map: dict[str, str] = {}
    for th in raw_themes:
        if not isinstance(th, dict):
            continue
        old_tid = str(th.get("theme_id") or "")
        title_he = str(th.get("title_he") or "").strip()
        syn_he = str(th.get("executive_synthesis_he") or "").strip()
        raw_pw = th.get("study_pathway")
        pathway = [p for p in raw_pw if isinstance(p, Mapping)] if isinstance(raw_pw, list) else []

        dom_sec, ex_share, non_home_secs, mids_by_sec = compute_theme_ex_scope_share(pathway, maamar_sec_by_id)
        was_generalized = bool(th.get("scope_generalized"))
        should_generalize = (ex_share >= promote_ex_scope_min and non_home_secs >= 2) or (
            was_generalized and ex_share >= demote_ex_scope_floor
        )

        # Build exemplars[] and universalize holiday-specific framing when multi-scope threshold is met
        if should_generalize:
            aliases: list[str] = [
                str(a) for a in (th.get("search_aliases_he") or []) if isinstance(a, str) and a.strip()
            ]
            new_title = title_he
            for old_phr, rep_phr in _HOLIDAY_FRAMING_REPLACEMENTS:
                if old_phr in new_title:
                    if title_he not in aliases:
                        aliases.append(title_he)
                    new_title = re.sub(r"\s+", " ", new_title.replace(old_phr, rep_phr)).strip(" :—–-")
            for b_tok in _SECTION_BOUND_TOKENS.get("chanukah", ()):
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
            legacy_list = [str(x) for x in (th.get("legacy_theme_ids") or []) if isinstance(x, str) and x.strip()]
            if old_tid not in legacy_list:
                legacy_list.append(old_tid)
            th["theme_id"] = new_tid
            th["legacy_theme_ids"] = legacy_list

    # Populate symmetric `contrasts_with` links across contrastive halachic/conceptual twin themes
    theme_dicts = [t for t in raw_themes if isinstance(t, dict)]
    for i, th_a in enumerate(theme_dicts):
        contrasts: list[str] = [
            slug_map.get(str(x), str(x)) for x in (th_a.get("contrasts_with") or []) if isinstance(x, str) and x.strip()
        ]
        ta_orig = " ".join(
            [str(th_a.get("title_he") or "")]
            + [str(x) for x in (th_a.get("search_aliases_he") or []) if isinstance(x, str)]
        )
        for j, th_b in enumerate(theme_dicts):
            if i == j:
                continue
            tb_orig = " ".join(
                [str(th_b.get("title_he") or "")]
                + [str(x) for x in (th_b.get("search_aliases_he") or []) if isinstance(x, str)]
            )
            if are_contrastive_twin_themes(ta_orig, tb_orig):
                bid = str(th_b.get("theme_id") or "")
                if bid and bid not in contrasts:
                    contrasts.append(bid)
        if contrasts:
            th_a["contrasts_with"] = sorted(dict.fromkeys(contrasts))

    if not slug_map:
        return {}

    # Atomically rewrite references across all maamar shards (`theme_memberships`), `toc.json` (`theme_ids`), and `audits/global.json`
    for sdoc in shard_docs.values():
        raw_tm = sdoc.get("theme_memberships")
        if isinstance(raw_tm, list):
            for tm in raw_tm:
                if isinstance(tm, dict):
                    tid_cur = str(tm.get("theme_id") or "")
                    if tid_cur in slug_map:
                        tm["theme_id"] = slug_map[tid_cur]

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
                                entry["theme_ids"] = [slug_map.get(str(tid), str(tid)) for tid in entry["theme_ids"]]

    if isinstance(global_audits_doc, dict):
        audits_list = global_audits_doc.get("audits")
        if isinstance(audits_list, list):
            for aud in audits_list:
                if isinstance(aud, dict):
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
