"""Single Source of Truth (SSOT) for deterministic Nikud (`source_nikud`) defect detection & contextual morphology repair.

Consolidates consonant-lock drift checks, unvocalized Hebrew token detection (exempting
acronyms, contractions, and parenthetical Talmudic daf/amud locators like `(יח:)` / `(יוד.)`),
universal phonological nikud checks (`is_phonologically_impossible_nikud`), learned malformed
nikud forms (`nikud.learned_malformed_repairs`), adaptive contextual morphological valency/nisba
laws (`repair_contextual_morph_nikud_token` / `detect_contextual_morph_nikud_trap`), syntactic
nikud traps, and declarative homograph traps (`local_db/rabbinic_nikud_rules.json`) so
`repair_nikud_and_homographs.py`, `prepare_citation_review_packets.py`, `ingest_user_report.py`,
and `validate_data.py` share one implementation.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
from typing import Any, Literal

from .adaptive_learning import DEFAULT_LEARNING_PATH, get_cached_learning_store
from .adaptive_patterns import load_effective_pattern_set_from_disk
from .hebrew_norm import (
    is_phonologically_impossible_nikud,
    is_valid_proclitic_prefix,
    matches_with_proclitics,
    strip_proclitic_prefix,
)
from .hebrew_text import (
    HEBREW_LETTER_RE,
    canonicalize_pointed_hebrew_key,
    has_diacritics,
    normalize_pointed_hebrew_surface,
    strip_diacritics,
)
from .io import fast_loads

__all__ = [
    "HOMOGRAPH_TRAP_PATTERNS",
    "SYNTACTIC_NIKUD_TRAP_RE",
    "NikudAuditDefect",
    "detect_contextual_morph_nikud_trap",
    "is_talmudic_folio_locator",
    "load_declarative_homograph_traps",
    "load_learned_malformed_bad_keys",
    "repair_contextual_morph_nikud_token",
    "scan_segment_nikud_defects",
]

ROOT = Path(__file__).resolve().parents[2]

HOMOGRAPH_TRAP_PATTERNS: tuple[tuple[str, str], ...] = (
    ("שֶׁלָּוָה", "Wrong homograph שֶׁלָּוָה ('who borrowed') instead of שַׁלְוָה"),
    ("בְּשֶׁלָּוָה", "Wrong homograph בְּשֶׁלָּוָה instead of בְּשַׁלְוָה"),
    ("הַוֶּרֶד", "Wrong homograph הַוֶּרֶד ('the rose') instead of הוּרַד"),
    ("מָה עוֹל מָצְאוּ", "Wrong homograph מָה עוֹל מָצְאוּ instead of מֶה עָוֶל מָצְאוּ"),
)

_SYNTACTIC_NIKUD_TRAP_SRC = canonicalize_pointed_hebrew_key(
    r"(?:י\u05b4ח\u05b0?י\u05b6'\s+או\u05b9?תו\u05b9|ה\u05b2ד\u05b8ח\u05b8ה\s+א\u05b6ת|(?:^|\s)נ\u05b5ר\u05b0ד[\u05bc\u05b0]*(?=\s|[.,;:?!]|$)|"
    r"ל\u05b9א\s+נ\u05b9אמ\u05b7ר|ת\u05bcו\u05b9א\u05b4ר|ה\u05b8א\u05b1ד\u05b9ם|מ\u05b4י\u05bc\u05b8ד\u05b8ן|"
    r"וכו'\s+ו\u05b7י\u05bc|ב\u05bc\u05b0ש\u05c1\u05b7ב\u05bc\u05b8ת\s+ב\u05bc\u05b8ר\u05b0כו\u05bc|"
    r"מ\u05b4כ\u05bc\u05b4ל\u05bc\u05b8ה|א\u05b5ינו\u05b9\s+מ\u05b7נ\u05bc\u05b4יח\u05b7|א\u05b7ח\u05b7ר\s+ה\u05b4ת\u05b0ו\u05b7ד\u05bc\u05b0עו\u05bc|"
    r"פ[\u05bc\u05b0]+גָמוֹ\s+(?:ב[\u05bc\u05b0]?|א\u05b6ת|עוֹד)|(?:^|\s)אֵךְ(?:\s|[.,;:])|"
    r"ש[\u05c1\u05b6]+ל\s+ב[\u05bc\u05b0]+טָל[ֶָ]ה|מִש[\u05c1\u05bc]+ֵם\s+לְכָאן|הַב[\u05bc]?ֶין|"
    r"הִמ[\u05bc]?ָצְאוּ|ב[\u05bc\u05b0]+אֵד'|כ[\u05bc\u05b0]+אֵלָו|לְש[\u05c1]?וֹן\s+הָעַלְמָה|"
    r"הִתְעוֹרַרְתְּ|לְהִתְעוֹרְרַת|מִתַּרְדַּמְתּ|וּמָמָה|(?:^|\s)מָמָה(?:\s|$)|"
    r"וּדְחֵיק|וְהֻצְּרוּ\s+לָהֶם|מִיֹּצֵר|שְׁמָהּ['׳]|אֵלֶי['׳]\s+הַנָּבִיא)"
)
SYNTACTIC_NIKUD_TRAP_RE = re.compile(_SYNTACTIC_NIKUD_TRAP_SRC)

_FOLIO_LOCATOR_RE = re.compile(r"^[\(\[]?[א-ת]{1,4}[.:][\)\]]?$")
_SUBWORD_SPLIT_RE = re.compile(r"[\u05BE\-–—/]")
_QUOTE_CHARS = ('"', "״", "'", "׳", "”", "“", "’", "‘")
_OUTER_PUNCT_CHARS = ".,;:?!()[]{}«»\"'״׳”’“‘–—- "
_CLAUSE_BREAK_SUFFIXES = (",", ".", ";", ":", "?", "!", ")", "]")


@dataclass(frozen=True, slots=True)
class NikudAuditDefect:
    """Single deterministic nikud defect discovered inside a maamar segment."""

    defect_class: Literal[
        "nikud_consonant_drift",
        "unvocalized_hebrew_token",
        "phonologically_impossible_nikud",
        "nikud_homograph_or_syntactic_trap",
    ]
    severity: Literal["P0", "P1"]
    token_index: int
    token_pointed: str
    detail: str


_HITPAEL_INF_U_RE = re.compile(
    canonicalize_pointed_hebrew_key(
        r"^(?:וּ|וְ|שֶׁ|הַ)*(?:(?P<proc>בְּ|בְ|כְּ|כְ|מֵ|מִ)?(?:הִתְ|הִשְׁתַּ|הִסְתַּ|הִזְדַּ|הִצְטַ|הִטַּ|הִדַּ))"
        r"[\u05D0-\u05EA\u05B0-\u05C7]{2,}וּ$"
    )
)
_COORD_FS_2FS_PAST_RE = re.compile(
    canonicalize_pointed_hebrew_key(
        r"^(?P<pf>(?:וְ|וּ|הַ|שֶׁ)*)"
        r"(?P<stem>(?:(?:נִתְ|הִתְ|מִתְ)[א-ת][\u05B0-\u05C7]+|(?:נִשְׁתַּ|הִשְׁתַּ|מִשְׁתַּ|נִסְתַּ|הִסְתַּ|מִסְתַּ))[א-ת][\u05BC\u05C1\u05C2]?)"
        r"ַ(?P<c3>[לרנמכגדבפצקשזחטסע])ְתְּ$"
    )
)
_NIPHAL_PL_FUTURE_RE = re.compile(
    canonicalize_pointed_hebrew_key(r"^(?P<pf>(?:וְ|וּ|שֶׁ)*)?(?P<pers>יִ|יִּ|תִּ|תִ)(?P<c1>[א-ת])ָּ(?P<c2>[א-ת])ְ(?P<c3>[א-ת])וּ$")
)
_NIPHAL_SG_FUTURE_RE = re.compile(
    canonicalize_pointed_hebrew_key(r"^(?P<pf>(?:וְ|וּ|שֶׁ)*)?(?P<pers>יִ|יִּ|תִּ|תִ)(?P<c1>[א-ת])ָּ(?P<c2>[א-ת])ֵ(?P<c3>[א-ת])$")
)
_QUAD_PIEL_PARTICIPLE_PATACH_RE = re.compile(
    canonicalize_pointed_hebrew_key(
        r"^(?P<pf>(?:וְ|וּ|הַ|שֶׁ|בְּ|כְּ|לְ|מִ|מֵ)*)מַ(?P<c1>[א-ת][ּ]?)ְ(?P<rest>[א-ת][ּ]?ְ[א-ת][ּ]?[\u05B0-\u05C7]*[א-ת].*)$"
    )
)
_HUFAL_STRONG_CHOLEM_RE = re.compile(
    canonicalize_pointed_hebrew_key(
        r"^(?P<pf>(?:וְ|וּ|הַ|שֶׁ|בְּ|כְּ|לְ|מִ|מֵ)*)מוֹ(?P<c1>[א-ת][ׁׂ]?)ְ"
        r"(?P<rest>(?:(?:[בגדכפת]ֶּ|[אעחרהלמנסזצקש][ׁׂ]?ֶ)(?:ה|[א-ת][ׁׂ]?ֶת)"
        r"|(?:[בגדכפת]ָּ|[אעחרהלמנסזצקש][ׁׂ]?ָ)[א-ת][ׁׂ]?(?:ִים|וֹת|ָה)?))$"
    )
)
_TSERE_YOD_SUFFIX = canonicalize_pointed_hebrew_key("ֵי")
_CHIRIK_YOD_SUFFIX = canonicalize_pointed_hebrew_key("ִי")
_SHURUK_SUFFIX = canonicalize_pointed_hebrew_key("וּ")
_ELOKEI_GENITIVE_COMPLEMENTS_HE: frozenset[str] = frozenset(
    {
        "ישראל",
        "אברהם",
        "יצחק",
        "יעקב",
        "אבותינו",
        "אבותיכם",
        "אבותם",
        "אביו",
        "אביך",
        "אבי",
        "השמים",
        "הארץ",
        "עולם",
        "צבאות",
        "הרוחות",
        "קדם",
        "מרום",
        "נכר",
        "העבריים",
        "העברים",
    }
)
_ACHER_SINGULAR_NOUN_HEADS_HE: frozenset[str] = frozenset(
    {
        "אופן",
        "מקום",
        "איש",
        "בן",
        "אדם",
        "לשון",
        "דין",
        "חטא",
        "דבר",
        "ענין",
        "עניין",
        "צד",
        "מין",
        "טעם",
        "עולם",
        "בנין",
        "בניין",
        "סדר",
        "יום",
        "פעם",
        "כח",
        "אור",
        "כתוב",
        "פסוק",
        "שער",
        "אל",
        "אלוה",
        "אלקים",
        "אלהים",
    }
)
_NEGATIVE_JUSSIVE_FOLLOWERS_HE: frozenset[str] = frozenset(
    {
        "יאבד",
        "תקברנו",
        "תקברני",
        "תקרי",
        "תירא",
        "תיראו",
        "יאמר",
        "תאמר",
        "תפן",
        "ירך",
        "תתמה",
        "יתמה",
        "תשכח",
        "תסט",
    }
)
_HASHPAAT_2MS_KEY = canonicalize_pointed_hebrew_key("הִשְׁפַּעְתָּ")
_ACHER_TSERE_KEY = canonicalize_pointed_hebrew_key("אַחֵר")
_KEDOSHAH_ADJ_KEY = canonicalize_pointed_hebrew_key("קְדוֹשָׁה")
_EL_SEGOL_KEYS: dict[str, str] = {
    canonicalize_pointed_hebrew_key("אֶל"): "אַל",
    canonicalize_pointed_hebrew_key("וְאֶל"): "וְאַל",
}


def _split_outer_punct(tok: str) -> tuple[str, str, str]:
    start = 0
    end = len(tok)
    while start < end and tok[start] in _OUTER_PUNCT_CHARS:
        start += 1
    while end > start and tok[end - 1] in _OUTER_PUNCT_CHARS:
        end -= 1
    return tok[:start], tok[start:end], tok[end:]


def _load_suppressed_morph_rules(learning_path: Path | None = None) -> frozenset[str]:
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if not eff_lp.exists():
        return frozenset()
    store = get_cached_learning_store(eff_lp)
    if store.degraded:
        return frozenset()
    return frozenset(store.get_active_set("nikud", "suppressed_morph_rules"))


def repair_contextual_morph_nikud_token(
    pointed_tok: str,
    raw_tok: str,
    prev_raw_tok: str,
    next_raw_tok: str,
    *,
    learning_path: Path | None = None,
    preloaded_suppressed_morph: frozenset[str] | None = None,
) -> tuple[str, str, str] | None:
    """SSOT contextual morphological repair & audit detector shared by `nikud_audit` and `repair_nikud_and_homographs`.

    Reads adaptive pattern sets (`infinitive_governing_prepositions_he`, `deponent_niphal_roots_he`,
    `nisba_singular_adjective_stems_he`, `nisba_degree_or_break_followers_he`, `nisba_singular_noun_heads_he`)
    and honors `AdaptiveLearningStore` `nikud.suppressed_morph_rules` (`<layer_tag>:<cons>`).

    Returns `(repaired_pointed_tok, layer_tag, defect_detail)` when a consonant-locked repair fires,
    or `None` when the pointed token satisfies all contextual valency/infinitive/nisba laws.
    """
    lead, body, trail = _split_outer_punct(pointed_tok)
    if not body:
        return None
    cur_clean_key = canonicalize_pointed_hebrew_key(body)
    cur_cons = strip_diacritics(cur_clean_key)
    if not cur_cons:
        return None
    raw_cons_full = strip_diacritics(raw_tok)
    prev_cons = strip_diacritics(prev_raw_tok).strip(_OUTER_PUNCT_CHARS)
    next_cons = strip_diacritics(next_raw_tok).strip(_OUTER_PUNCT_CHARS)
    prev_ended_clause = prev_raw_tok.rstrip().endswith(_CLAUSE_BREAK_SUFFIXES)
    cur_ended_clause = raw_tok.rstrip().endswith(_CLAUSE_BREAK_SUFFIXES)
    suppressed = (
        _load_suppressed_morph_rules(learning_path)
        if preloaded_suppressed_morph is None
        else preloaded_suppressed_morph
    )

    # Law N1: Hitpael infinitive construct + 3ms suffix pointed `-וּ` instead of `-וֹ`
    if not cur_cons.endswith("נו") and cur_clean_key.endswith(_SHURUK_SUFFIX):
        tag_n1 = "colloc_hitpael_infinitive_3ms"
        if f"{tag_n1}:{cur_cons}" not in suppressed:
            m_hit = _HITPAEL_INF_U_RE.match(cur_clean_key)
            if m_hit is not None:
                gov_preps = load_effective_pattern_set_from_disk(
                    "infinitive_governing_prepositions_he",
                    learning_path=learning_path,
                )
                w_novav = cur_cons[1:] if cur_cons.startswith("ו") else cur_cons
                has_bkm_proc = bool(m_hit.group("proc")) or w_novav.startswith(
                    ("בהת", "כהת", "מהת", "בהשת", "בהסת", "בהזד", "בהצט")
                )
                after_prep = bool(
                    not prev_ended_clause and prev_cons in gov_preps and not w_novav.startswith(("ש", "ד"))
                )
                if has_bkm_proc or after_prep:
                    fixed_hit = f"{lead}{cur_clean_key[:-2]}וֹ{trail}"
                    if strip_diacritics(fixed_hit) == raw_cons_full:
                        return (
                            normalize_pointed_hebrew_surface(fixed_hit),
                            tag_n1,
                            f"Hitpael infinitive 3ms suffix pointed -וּ instead of -וֹ: {raw_tok}",
                        )

    # Law N2: Passive Niphal plural future (`יִCָּCְCוּ` / `תִּCָּCְCוּ`) directly governing transitive `אֶת`
    if not cur_ended_clause and next_cons == "את":
        tag_n2 = "colloc_qal_transitive_over_niphal"
        if f"{tag_n2}:{cur_cons}" not in suppressed:
            m_nip = _NIPHAL_PL_FUTURE_RE.match(cur_clean_key)
            if m_nip is not None:
                c1, c2, c3 = m_nip.group("c1"), m_nip.group("c2"), m_nip.group("c3")
                root3 = f"{c1}{c2}{c3}"
                deponent_roots = load_effective_pattern_set_from_disk(
                    "deponent_niphal_roots_he",
                    learning_path=learning_path,
                )
                if root3 not in deponent_roots and c1 not in "אהחע" and f"{tag_n2}:{root3}" not in suppressed:
                    pf_s = m_nip.group("pf") or ""
                    pers_raw = m_nip.group("pers")
                    pers_s = "תִּ" if (pers_raw.startswith("ת") and not pf_s) else pers_raw
                    c2_dag = "ּ" if c2 in "בגדכפת" else ""
                    c2_vow = "ֲ" if c2 in "אהחע" else "ְ"
                    fixed_qal = f"{lead}{pf_s}{pers_s}{c1}ְ{c2}{c2_dag}{c2_vow}{c3}וּ{trail}"
                    if strip_diacritics(fixed_qal) == raw_cons_full:
                        return (
                            normalize_pointed_hebrew_surface(fixed_qal),
                            tag_n2,
                            f"Passive Niphal plural verb governing transitive את (expected Qal active): {raw_tok}",
                        )
            m_nip_sg = _NIPHAL_SG_FUTURE_RE.match(cur_clean_key)
            if m_nip_sg is not None:
                c1, c2, c3 = m_nip_sg.group("c1"), m_nip_sg.group("c2"), m_nip_sg.group("c3")
                root3 = f"{c1}{c2}{c3}"
                deponent_roots = load_effective_pattern_set_from_disk(
                    "deponent_niphal_roots_he",
                    learning_path=learning_path,
                )
                if (
                    root3 not in deponent_roots
                    and c1 not in "אהחע"
                    and c3 not in "אהחעי"
                    and f"{tag_n2}:{root3}" not in suppressed
                ):
                    pf_s = m_nip_sg.group("pf") or ""
                    pers_raw = m_nip_sg.group("pers")
                    pers_s = "תִּ" if (pers_raw.startswith("ת") and not pf_s) else pers_raw
                    c2_dag = "ּ" if c2 in "בגדכפת" else ""
                    fixed_qal_sg = f"{lead}{pf_s}{pers_s}{c1}ְ{c2}{c2_dag}ֹ{c3}{trail}"
                    if strip_diacritics(fixed_qal_sg) == raw_cons_full:
                        return (
                            normalize_pointed_hebrew_surface(fixed_qal_sg),
                            tag_n2,
                            f"Passive Niphal singular verb governing transitive את (expected Qal active): {raw_tok}",
                        )

    # Law N3: Singular nisba `-ִי` adjective pointed as construct plural `-ֵי`
    if cur_clean_key.endswith(_TSERE_YOD_SUFFIX):
        tag_n3 = "colloc_singular_nisba_chirik"
        if f"{tag_n3}:{cur_cons}" not in suppressed:
            nisba_stems = load_effective_pattern_set_from_disk(
                "nisba_singular_adjective_stems_he",
                learning_path=learning_path,
            )
            hit_ns = strip_proclitic_prefix(cur_cons, nisba_stems, allow_leading_he_drop=False)
            is_elokei_construct = (
                hit_ns is not None
                and not cur_ended_clause
                and (
                    (
                        hit_ns[1] in ("אלקי", "אלהי")
                        and matches_with_proclitics(
                            next_cons,
                            load_effective_pattern_set_from_disk(
                                "nikud_elokei_genitive_complements_he", learning_path=learning_path
                            ),
                        )
                    )
                    or (hit_ns[1] == "יחידי" and next_cons in ("סגולה", "סגלה"))
                )
            )
            if (
                hit_ns is not None
                and not is_elokei_construct
                and is_valid_proclitic_prefix(hit_ns[0])
                and f"{tag_n3}:{hit_ns[1]}" not in suppressed
            ):
                adv_followers = load_effective_pattern_set_from_disk(
                    "nisba_degree_or_break_followers_he",
                    learning_path=learning_path,
                )
                sg_heads = load_effective_pattern_set_from_disk(
                    "nisba_singular_noun_heads_he",
                    learning_path=learning_path,
                )
                is_deg_next = next_cons in adv_followers or next_cons in ("וכו'", "וכו׳")
                is_sg_prev = bool(not prev_ended_clause and prev_cons and matches_with_proclitics(prev_cons, sg_heads))
                if cur_ended_clause or is_deg_next or is_sg_prev:
                    repaired_body = cur_clean_key[:-2] + "ִי"
                    if hit_ns[1] == "גשמי":
                        repaired_body = repaired_body.replace(
                            canonicalize_pointed_hebrew_key("גִּשְׁמִי"),
                            canonicalize_pointed_hebrew_key("גַּשְׁמִי"),
                        ).replace(
                            canonicalize_pointed_hebrew_key("גִשְׁמִי"),
                            canonicalize_pointed_hebrew_key("גַשְׁמִי"),
                        )
                    fixed_ns = f"{lead}{repaired_body}{trail}"
                    if strip_diacritics(fixed_ns) == raw_cons_full:
                        return (
                            normalize_pointed_hebrew_surface(fixed_ns),
                            tag_n3,
                            f"Singular nisba adjective pointed as construct plural -ֵי: {raw_tok}",
                        )

    # Law N4: 4-radical Pi'el participle mispointed with Hif'il patach `מַ-` instead of `מְ-` (`מַקְטְרִיגִים -> מְקַטְרִיגִים`)
    m_quad = _QUAD_PIEL_PARTICIPLE_PATACH_RE.match(cur_clean_key)
    if m_quad is not None:
        tag_n4 = "colloc_quadriliteral_piel_participle"
        if f"{tag_n4}:{cur_cons}" not in suppressed:
            stem_after_mem = strip_diacritics(m_quad.group("c1") + m_quad.group("rest"))
            for pl_suf in ("ים", "ות", "ין"):
                if len(stem_after_mem) > 4 and stem_after_mem.endswith(pl_suf):
                    stem_after_mem = stem_after_mem[: -len(pl_suf)]
                    break
            # Drop plene yod before last root consonant (`קטריג -> קטרג`)
            if len(stem_after_mem) == 5 and stem_after_mem[3] in ("י", "ו"):
                stem_after_mem = stem_after_mem[:3] + stem_after_mem[4:]
            if (
                len(stem_after_mem) >= 4
                and not stem_after_mem.endswith("א")
                and f"{tag_n4}:{stem_after_mem}" not in suppressed
            ):
                pf_q = m_quad.group("pf") or ""
                c1_q = m_quad.group("c1")
                rest_q = m_quad.group("rest")
                fixed_quad = f"{lead}{pf_q}מְ{c1_q}ַ{rest_q}{trail}"
                if strip_diacritics(fixed_quad) == raw_cons_full:
                    return (
                        normalize_pointed_hebrew_surface(fixed_quad),
                        tag_n4,
                        f"Quadriliteral Pi'el participle pointed with Hif'il patach מַ- instead of מְ-: {raw_tok}",
                    )

    # Law N3b: Construct divine title `אֱלֹקֵי`/`אֱלֹהֵי` mispointed as nisba `אֱלֹקִי` before genitive complement (`אֱלֹקִי יִשְׂרָאֵל -> אֱלֹקֵי יִשְׂרָאֵל`),
    # excluding definite-article nisba (`הָאֱלֹקִי`) and prepositional complements (`בָּעוֹלָם`).
    _el_gen_set = (
        load_effective_pattern_set_from_disk("nikud_elokei_genitive_complements_he", learning_path=learning_path)
        if not cur_ended_clause and cur_clean_key.endswith(_CHIRIK_YOD_SUFFIX)
        else frozenset()
    )
    if (
        not cur_ended_clause
        and cur_clean_key.endswith(_CHIRIK_YOD_SUFFIX)
        and (next_cons in _el_gen_set or (next_cons.startswith("ה") and next_cons[1:] in _el_gen_set))
    ):
        hit_el = strip_proclitic_prefix(cur_cons, ("אלקי", "אלהי"), allow_leading_he_drop=False)
        tag_n3b = "colloc_elokei_construct_tsere"
        if (
            hit_el is not None
            and is_valid_proclitic_prefix(hit_el[0])
            and not hit_el[0].endswith("ה")
            and f"{tag_n3b}:{cur_cons}" not in suppressed
        ):
            fixed_el = f"{lead}{cur_clean_key[:-2]}ֵי{trail}"
            if strip_diacritics(fixed_el) == raw_cons_full:
                return (
                    normalize_pointed_hebrew_surface(fixed_el),
                    tag_n3b,
                    f"Construct divine title pointed with chirik -ִי instead of tsere -ֵי before {next_cons}: {raw_tok}",
                )

    # Law N3c: Construct-plural `בְּנֵי אָדָם` / `יְחִידֵי סְגוּלָּה` / `בְּעוֹזְרֵי נַפְשׁוֹ` mispointed with singular chirik `-ִי`
    if not cur_ended_clause and cur_clean_key.endswith(_CHIRIK_YOD_SUFFIX):
        hit_cpl = strip_proclitic_prefix(cur_cons, ("בני", "יחידי", "עוזרי", "שומרי"), allow_leading_he_drop=False)
        tag_n3c = "colloc_construct_plural_tsere_over_chirik"
        if (
            hit_cpl is not None
            and is_valid_proclitic_prefix(hit_cpl[0])
            and f"{tag_n3c}:{cur_cons}" not in suppressed
            and (
                (
                    hit_cpl[1] == "בני"
                    and next_cons in ("אדם", "ישראל", "יעקב", "מעלה", "עליה", "עלייה", "מלכים", "נביאים", "תורה")
                )
                or (hit_cpl[1] == "יחידי" and next_cons in ("סגולה", "סגלה"))
                or (
                    hit_cpl[1] in ("עוזרי", "שומרי") and next_cons in ("נפשו", "נפשם", "תורה", "התורה", "מצוה", "המצוה")
                )
            )
        ):
            if hit_cpl[1] == "בני":
                m_bni = re.search(r"ב[֑-ׇ]*נ[֑-ׇ]*י$", body)
                if m_bni is not None:
                    pref_pt = body[: m_bni.start()]
                    has_bet_dagesh = "ּ" in body[m_bni.start() : m_bni.start() + 3] or not hit_cpl[0]
                    bet_pt = "בְּ" if has_bet_dagesh else "בְ"
                    body_cpl = f"{pref_pt}{bet_pt}נֵי"
                else:
                    body_cpl = f"{body[:-2]}ֵי"
            else:
                body_cpl = f"{body[:-2]}ֵי"
            fixed_cpl = f"{lead}{body_cpl}{trail}"
            if strip_diacritics(fixed_cpl) == raw_cons_full:
                return (
                    normalize_pointed_hebrew_surface(fixed_cpl),
                    tag_n3c,
                    f"Construct plural pointed with singular chirik -ִי instead of tsere -ֵי before {next_cons}: {raw_tok}",
                )

    # Law N5: Strong-root Huf'al participle mispointed with cholem `מוֹCְCֶה` instead of `מוּCְCֶה` (`וּמוֹבְנֶה -> וּמוּבְנֶה`)
    m_huf = _HUFAL_STRONG_CHOLEM_RE.match(cur_clean_key)
    if m_huf is not None and m_huf.group("c1")[0] not in "ויאהחע":
        tag_n5 = "colloc_hufal_shuruk_over_cholem"
        if f"{tag_n5}:{cur_cons}" not in suppressed:
            pf_h = m_huf.group("pf") or ""
            fixed_huf = f"{lead}{pf_h}מוּ{m_huf.group('c1')}ְ{m_huf.group('rest')}{trail}"
            if strip_diacritics(fixed_huf) == raw_cons_full:
                return (
                    normalize_pointed_hebrew_surface(fixed_huf),
                    tag_n5,
                    f"Strong-root Huf'al participle pointed with cholem מוֹ- instead of shuruk מוּ-: {raw_tok}",
                )

    # Law N6: Construct action noun `הַשְׁפָּעַת` mispointed as 2ms past verb `הִשְׁפַּעְתָּ` before a noun complement
    if not cur_ended_clause and next_cons and cur_clean_key.endswith(_HASHPAAT_2MS_KEY):
        hit_hp = strip_proclitic_prefix(cur_cons, ("השפעת",), allow_leading_he_drop=False)
        tag_n6 = "colloc_hashpaat_construct_over_2ms"
        if hit_hp is not None and is_valid_proclitic_prefix(hit_hp[0]) and f"{tag_n6}:{cur_cons}" not in suppressed:
            pref_part = cur_clean_key[: -len(_HASHPAAT_2MS_KEY)]
            fixed_hp = f"{lead}{pref_part}הַשְׁפָּעַת{trail}"
            if strip_diacritics(fixed_hp) == raw_cons_full:
                return (
                    normalize_pointed_hebrew_surface(fixed_hp),
                    tag_n6,
                    f"Construct action noun הַשְׁפָּעַת mispointed as 2ms verb הִשְׁפַּעְתָּ before {next_cons}: {raw_tok}",
                )

    # Law N7: Preposition `אַחַר` ("after") mispointed as adjective `אַחֵר` ("another") before `שֶׁ-`/`הַ-`/`זֶה`/`כֵּן`
    if not cur_ended_clause and next_cons and cur_clean_key.endswith(_ACHER_TSERE_KEY):
        hit_ach = strip_proclitic_prefix(cur_cons, ("אחר",), allow_leading_he_drop=False)
        tag_n7 = "colloc_achar_preposition_over_acher"
        if (
            hit_ach is not None
            and hit_ach[0] in ("", "ו", "ש", "ד", "מ", "כ", "ל")
            and f"{tag_n7}:{cur_cons}" not in suppressed
            and not next_cons.startswith(("הי'", "הי׳", "היה", "היתה", "הוה", "הויא", "הוי"))
            and (
                prev_ended_clause
                or not prev_cons
                or not matches_with_proclitics(
                    prev_cons,
                    load_effective_pattern_set_from_disk(
                        "nikud_acher_singular_noun_heads_he", learning_path=learning_path
                    ),
                )
            )
            and (
                next_cons.startswith(("ש", "ה"))
                or next_cons in ("זה", "זאת", "כן", "כך", "מותו", "מיתתו", "צאתו", "בואו", "חטא", "גמר", "חצות")
            )
        ):
            pref_ach = cur_clean_key[: -len(_ACHER_TSERE_KEY)]
            fixed_ach = f"{lead}{pref_ach}אַחַר{trail}"
            if strip_diacritics(fixed_ach) == raw_cons_full:
                return (
                    normalize_pointed_hebrew_surface(fixed_ach),
                    tag_n7,
                    f"Preposition אַחַר ('after') mispointed as adjective אַחֵר before {next_cons}: {raw_tok}",
                )

    # Law N8: Abstract noun `קְדוּשָּׁה` ("holiness") mispointed as fem. adj. `קְדוֹשָׁה` after `בּוֹ`/`בָּהּ`/`לוֹ`/`לָהּ`
    if (
        not prev_ended_clause
        and cur_clean_key == _KEDOSHAH_ADJ_KEY
        and prev_cons in ("בו", "בה", "בהם", "בהן", "לו", "לה")
        and f"colloc_kedushah_noun_after_prep:{cur_cons}" not in suppressed
    ):
        fixed_ked = f"{lead}קְדוּשָּׁה{trail}"
        if strip_diacritics(fixed_ked) == raw_cons_full:
            return (
                normalize_pointed_hebrew_surface(fixed_ked),
                "colloc_kedushah_noun_after_prep",
                f"Abstract noun קְדוּשָּׁה mispointed as adjective קְדוֹשָׁה after {prev_cons}: {raw_tok}",
            )

    # Law N8b: 1cs singular `חֶפְצִי` ("my desire") mispointed as construct plural `חֶפְצֵי` before 3ms singular predicate `אֵינֶנּוּ`/`אֵינוֹ`/`הוּא`
    if not cur_ended_clause and cur_clean_key.endswith(_TSERE_YOD_SUFFIX) and next_cons in ("איננו", "אינו", "הוא"):
        hit_chf = strip_proclitic_prefix(cur_cons, ("חפצי", "רצוני"), allow_leading_he_drop=False)
        tag_n8b = "colloc_1cs_singular_chirik_before_3ms_copula"
        if hit_chf is not None and is_valid_proclitic_prefix(hit_chf[0]) and f"{tag_n8b}:{cur_cons}" not in suppressed:
            fixed_chf = f"{lead}{body[:-2]}ִי{trail}"
            if strip_diacritics(fixed_chf) == raw_cons_full:
                return (
                    normalize_pointed_hebrew_surface(fixed_chf),
                    tag_n8b,
                    f"1cs possessive noun pointed with construct plural -ֵי instead of -ִי before singular {next_cons}: {raw_tok}",
                )

    # Law N8c: Singular construct `מִצְוַת` mispointed before fem. pl. participle/nisba/demonstrative (`מִצְוַת הַתְּלוּיוֹת -> מִצְוֹת הַתְּלוּיוֹת`),
    # while preserving singular construct + plural genitive noun (`מִצְוַת הַנֵּרוֹת`).
    if (
        not cur_ended_clause
        and matches_with_proclitics(cur_cons, ("מצות",))
        and canonicalize_pointed_hebrew_key("מִצְוַת") in cur_clean_key
        and (
            (
                next_cons.endswith("יות")
                and not matches_with_proclitics(
                    next_cons,
                    load_effective_pattern_set_from_disk(
                        "nikud_plural_ut_genitive_nouns_he", learning_path=learning_path
                    ),
                )
            )
            or matches_with_proclitics(
                next_cons,
                load_effective_pattern_set_from_disk("nikud_plural_ut_modifiers_he", learning_path=learning_path),
            )
        )
        and f"colloc_mitzvot_plural_before_plural_mod:{cur_cons}" not in suppressed
    ):
        fixed_mtz = f"{lead}{re.sub(r'מ[֑-ׇ]*צ[֑-ׇ]*ו[֑-ׇ]*ת$', 'מִצְוֹת', body)}{trail}"
        if strip_diacritics(fixed_mtz) == raw_cons_full and fixed_mtz != pointed_tok:
            return (
                normalize_pointed_hebrew_surface(fixed_mtz),
                "colloc_mitzvot_plural_before_plural_mod",
                f"Plural מִצְוֹת mispointed as singular construct מִצְוַת before plural modifier {next_cons}: {raw_tok}",
            )

    # Law N9: Negative jussive particle `(וְ)אַל` mispointed as directional preposition `(וְ)אֶל` before jussive verb
    if (
        not cur_ended_clause
        and cur_clean_key in _EL_SEGOL_KEYS
        and next_cons
        in load_effective_pattern_set_from_disk("nikud_negative_jussive_followers_he", learning_path=learning_path)
    ):
        tag_n9 = "colloc_al_negative_jussive_over_el"
        if f"{tag_n9}:{cur_cons}" not in suppressed:
            fixed_al = f"{lead}{_EL_SEGOL_KEYS[cur_clean_key]}{trail}"
            if strip_diacritics(fixed_al) == raw_cons_full:
                return (
                    normalize_pointed_hebrew_surface(fixed_al),
                    tag_n9,
                    f"Negative jussive particle {_EL_SEGOL_KEYS[cur_clean_key]} mispointed as preposition before {next_cons}: {raw_tok}",
                )

    # Law N10: 3fs participle mispointed as 2fs past `-ַCְתְּ` (`נִתְפַּעַלְתְּ וּמְהַלֶּלֶת -> נִתְפַּעֶלֶת וּמְהַלֶּלֶת`)
    m_fs_coord = _COORD_FS_2FS_PAST_RE.match(cur_clean_key)
    if m_fs_coord is not None:
        tag_n10 = "colloc_coordinated_fs_participle_over_2fs"
        if f"{tag_n10}:{cur_cons}" not in suppressed:
            has_3fs_subj = bool(
                not prev_ended_clause
                and prev_cons
                and matches_with_proclitics(
                    prev_cons,
                    ("נפש", "נפשו", "נפשם", "נשמה", "נשמתו", "מדה", "תורה", "שכינה", "היא"),
                )
            )
            has_coord_fs_next = bool(
                not cur_ended_clause and len(next_cons) >= 5 and next_cons.startswith("ו") and next_cons.endswith("ת")
            )
            if has_3fs_subj or has_coord_fs_next:
                pf_fs = m_fs_coord.group("pf") or ""
                st_fs = m_fs_coord.group("stem")
                c3_fs = m_fs_coord.group("c3")
                fixed_fs = normalize_pointed_hebrew_surface(f"{lead}{pf_fs}{st_fs}ֶ{c3_fs}ֶת{trail}")
                if strip_diacritics(fixed_fs) == raw_cons_full:
                    return (
                        fixed_fs,
                        tag_n10,
                        f"3fs participle mispointed as 2fs past -ְתְּ in feminine clause: {raw_tok}",
                    )

    return None


def detect_contextual_morph_nikud_trap(
    cur_clean_key: str,
    raw_tok: str,
    prev_raw_tok: str,
    next_raw_tok: str,
    *,
    learning_path: Path | None = None,
    preloaded_suppressed_morph: frozenset[str] | None = None,
) -> str | None:
    """Return a deterministic defect detail if `cur_clean_key`/`raw_tok` violates contextual transitivity/infinitive/nisba laws."""
    probe_pointed = raw_tok if has_diacritics(raw_tok) else cur_clean_key
    probe_raw = raw_tok if strip_diacritics(raw_tok) == strip_diacritics(probe_pointed) else cur_clean_key
    res = repair_contextual_morph_nikud_token(
        probe_pointed,
        probe_raw,
        prev_raw_tok,
        next_raw_tok,
        learning_path=learning_path,
        preloaded_suppressed_morph=preloaded_suppressed_morph,
    )
    return res[2] if res is not None else None


def is_talmudic_folio_locator(raw_tok: str) -> bool:
    """Return True for parenthetical Bavli/Zohar daf-amud locators such as `(יח:)`, `(יוד.)`, or `קיח.)`."""
    from .hebrew_norm import parse_canonical_hebrew_gematria

    trimmed = (raw_tok or "").strip(",;\"'״׳ ")
    if not any(br in trimmed for br in ("(", ")", "[", "]")):
        return False
    if not _FOLIO_LOCATOR_RE.match(trimmed):
        return False
    letters = "".join(HEBREW_LETTER_RE.findall(trimmed))
    if not letters:
        return False
    if letters == "יוד":
        return True
    if any(ch in letters for ch in "ךםןףץ") or letters in ("רמז", "פרק", "ריש", "סוף", "שמע"):
        return False
    gval = parse_canonical_hebrew_gematria(letters)
    return gval is not None and 2 <= gval <= 310


_HEB_OR_MARK_CLASS = r"\u05D0-\u05EA\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7"


@lru_cache(maxsize=8)
def _load_compiled_homograph_traps_cached(
    resolved_path: str,
    mtime_ns: int,
    size_bytes: int,
) -> tuple[tuple[str, str, re.Pattern[str]], ...]:
    del mtime_ns, size_bytes
    raw_traps: list[tuple[str, str]] = list(HOMOGRAPH_TRAP_PATTERNS)
    seen = {canonicalize_pointed_hebrew_key(pat) for pat, _ in raw_traps}
    p = Path(resolved_path)
    if p.exists():
        doc = fast_loads(p.read_bytes())
        if isinstance(doc, dict):
            for item in doc.get("homograph_traps") or []:
                if isinstance(item, dict):
                    pat = str(item.get("pattern") or item.get("pointed") or "").strip()
                    msg = str(item.get("message") or f"Wrong homograph {pat}").strip()
                    c_pat = canonicalize_pointed_hebrew_key(pat)
                    if pat and c_pat not in seen:
                        seen.add(c_pat)
                        raw_traps.append((pat, msg))
            for rule in doc.get("rules") or []:
                if not isinstance(rule, dict):
                    continue
                rid = str(rule.get("rule_id") or "nikud_rule")
                for fp in rule.get("forbidden_pointed") or []:
                    pat = str(fp).strip()
                    c_pat = canonicalize_pointed_hebrew_key(pat)
                    if pat and c_pat not in seen:
                        seen.add(c_pat)
                        raw_traps.append((pat, f"Forbidden pointed form ({rid}): {pat}"))
    compiled: list[tuple[str, str, re.Pattern[str]]] = []
    for pat, msg in raw_traps:
        c_pat = canonicalize_pointed_hebrew_key(pat)
        if c_pat:
            rx = re.compile(rf"(?<![{_HEB_OR_MARK_CLASS}]){re.escape(c_pat)}(?![{_HEB_OR_MARK_CLASS}])")
            compiled.append((pat, msg, rx))
    return tuple(compiled)


def load_declarative_homograph_traps(rules_path: Path | None = None) -> tuple[tuple[str, str], ...]:
    """Merge hardcoded baseline traps with declarative `homograph_traps` / `forbidden_pointed` entries (mtime-invalidated)."""
    eff_path = ROOT / "local_db" / "rabbinic_nikud_rules.json" if rules_path is None else Path(rules_path)
    st_sig = (int(eff_path.stat().st_mtime_ns), int(eff_path.stat().st_size)) if eff_path.exists() else (0, 0)
    return tuple(
        (pat, msg) for pat, msg, _rx in _load_compiled_homograph_traps_cached(str(eff_path.resolve()), *st_sig)
    )


def load_learned_malformed_bad_keys(learning_path: Path | None = None) -> frozenset[str]:
    """Load active canonicalized `bad_pointed` forms from `nikud.learned_malformed_repairs`."""
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    if not eff_lp.exists():
        return frozenset()
    l_store = get_cached_learning_store(eff_lp)
    if l_store.degraded:
        return frozenset()
    return frozenset(
        canonicalize_pointed_hebrew_key(str(p.get("bad_pointed") or "").strip())
        for p in l_store.get_active_payloads("nikud", "learned_malformed_repairs").values()
        if p.get("bad_pointed")
    )


def scan_segment_nikud_defects(
    seg: Mapping[str, Any],
    seg_citations: Sequence[Mapping[str, Any]] = (),
    *,
    learning_path: Path | None = None,
    rules_path: Path | None = None,
    preloaded_malformed_bad: frozenset[str] | set[str] | None = None,
) -> list[NikudAuditDefect]:
    """Scan one maamar segment for deterministic `source_nikud` defects."""
    if seg.get("discourse_role") == "year_header" or bool(seg.get("is_year_header")):
        return []
    raw = str(seg.get("source_raw") or "")
    nk = str(seg.get("source_nikud") or "")
    if not nk:
        return []

    defects: list[NikudAuditDefect] = []
    if raw and strip_diacritics(nk) != strip_diacritics(raw):
        defects.append(
            NikudAuditDefect(
                defect_class="nikud_consonant_drift",
                severity="P0",
                token_index=0,
                token_pointed="",
                detail="strip_diacritics(source_nikud) != strip_diacritics(source_raw)",
            )
        )

    # Synthetic unit-test fixtures often set `source_nikud = source_raw` (completely unvocalized);
    # only check token-level nikud defects when the segment actually carries vocalization marks.
    if not has_diacritics(nk):
        return defects

    malformed_bad = (
        frozenset(preloaded_malformed_bad)
        if preloaded_malformed_bad is not None
        else load_learned_malformed_bad_keys(learning_path)
    )
    suppressed_morph = _load_suppressed_morph_rules(learning_path)
    tanach_spans = [
        (int(a.get("char_start") or 0), int(a.get("char_end") or 0))
        for c_t in seg_citations
        if c_t.get("category") == "tanach"
        for a in [c_t.get("source_anchor") or {}, *(c_t.get("extra_anchors") or [])]
    ]
    raw_spans = [(m_w.start(), m_w.end()) for m_w in re.finditer(r"\S+", raw)]
    nk_raw_toks = nk.split()
    nk_clean_toks = [canonicalize_pointed_hebrew_key(t.strip(".,;:?!()[]\"'״׳–—- ")) for t in nk_raw_toks]

    for ti, raw_tok in enumerate(nk_raw_toks):
        if not is_talmudic_folio_locator(raw_tok):
            for sub in _SUBWORD_SPLIT_RE.split(raw_tok):
                if any(q in sub for q in _QUOTE_CHARS) or is_talmudic_folio_locator(sub):
                    continue
                if len(HEBREW_LETTER_RE.findall(sub)) >= 2 and not has_diacritics(sub):
                    defects.append(
                        NikudAuditDefect(
                            defect_class="unvocalized_hebrew_token",
                            severity="P1",
                            token_index=ti,
                            token_pointed=raw_tok,
                            detail=f"Unvocalized Hebrew word {sub!r} inside vocalized segment",
                        )
                    )
                    break

        t_key = nk_clean_toks[ti]
        if not t_key:
            continue
        if t_key in malformed_bad:
            defects.append(
                NikudAuditDefect(
                    defect_class="phonologically_impossible_nikud",
                    severity="P1",
                    token_index=ti,
                    token_pointed=raw_tok,
                    detail=f"Matches active learned_malformed_repairs bad form: {t_key!r}",
                )
            )
            continue
        morph_trap = detect_contextual_morph_nikud_trap(
            t_key,
            raw_tok,
            nk_raw_toks[ti - 1] if ti >= 1 else "",
            nk_raw_toks[ti + 1] if ti + 1 < len(nk_raw_toks) else "",
            learning_path=learning_path,
            preloaded_suppressed_morph=suppressed_morph,
        )
        if morph_trap:
            defects.append(
                NikudAuditDefect(
                    defect_class="nikud_homograph_or_syntactic_trap",
                    severity="P1",
                    token_index=ti,
                    token_pointed=raw_tok,
                    detail=morph_trap,
                )
            )
            continue
        nxt_key = nk_clean_toks[ti + 1] if ti + 1 < len(nk_clean_toks) else ""
        phon_code = is_phonologically_impossible_nikud(t_key, nxt_key)
        if phon_code:
            in_tanach = ti < len(raw_spans) and any(
                ts_s <= raw_spans[ti][0] and raw_spans[ti][1] <= ts_e for ts_s, ts_e in tanach_spans
            )
            if phon_code == "mah_segol_before_non_guttural" and in_tanach:
                continue
            defects.append(
                NikudAuditDefect(
                    defect_class="phonologically_impossible_nikud",
                    severity="P1",
                    token_index=ti,
                    token_pointed=raw_tok,
                    detail=f"Phonologically impossible nikud ({phon_code}) on {raw_tok!r}",
                )
            )

    nk_canon = canonicalize_pointed_hebrew_key(nk)
    for m_trap in SYNTACTIC_NIKUD_TRAP_RE.finditer(nk_canon):
        hit = m_trap.group(0).strip()
        defects.append(
            NikudAuditDefect(
                defect_class="nikud_homograph_or_syntactic_trap",
                severity="P1",
                token_index=0,
                token_pointed=hit,
                detail=f"Syntactic nikud trap matched: {hit!r}",
            )
        )

    eff_rp = ROOT / "local_db" / "rabbinic_nikud_rules.json" if rules_path is None else Path(rules_path)
    rp_sig = (int(eff_rp.stat().st_mtime_ns), int(eff_rp.stat().st_size)) if eff_rp.exists() else (0, 0)
    for pat, msg, trap_rx in _load_compiled_homograph_traps_cached(str(eff_rp.resolve()), *rp_sig):
        if trap_rx.search(nk_canon):
            defects.append(
                NikudAuditDefect(
                    defect_class="nikud_homograph_or_syntactic_trap",
                    severity="P1",
                    token_index=0,
                    token_pointed=pat,
                    detail=msg,
                )
            )

    return defects
