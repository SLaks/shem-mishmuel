"""Unit tests for Wave 4 (Note 100) pipeline generalizations:
- Non-Sefaria (`Otzaria:`/`Dicta:`/`Wikisource:`) & `External:` primary-source rescues in `enforce_primary_source_honesty`
- Acronym/title homonym disambiguation (`רשבר"נ אר"י` vs Arizal, `בספרו אגלי טל` vs Job 38:28)
- Bidirectional liturgy `cited_via` guard (`Siddur` inner quote cannot chain `cited_via` Tier >= 5 Acharonim)
- `CuratedParallelSeed` section/trigger gating & `oral_ur_source` rhetorical-stance guard
- Intra-maamar `sref-knal-*` headword matching & re-verification
- Long-excerpt `quote_spans` relaxed coverage ceiling (`>= 28` words with `>= 2` framing words)
- Phonological & homograph nikud laws (`הַשְׁפָּלָה`/`הַשְׁגָּחָה` Hiphil action nouns, `רְאוּיָן -> רְאוּיִן`, `הֲשִׁינּוּיָם -> הַשִּׁינּוּיִם`, `שְׁלֵימוֹת -> שְׁלֵימוּת`, `לֹא הֱיֵ' -> לֹא הָיָ'`, `בֵּנִי -> בָּנַי/בְּנֵי`)
- Rashei Tevos & diplomatic `typos[]` SSOT bridge (`וא"ו`, `ה"ג`, `כפי'` elision, `רשב"א` / `(דפוס: ...)` -> `typos[]`)
"""

from __future__ import annotations

import sqlite3
from typing import Any

import citation_chain_builder as ccb
import citation_highlighter as ch
import detect_typos as dt
import prepare_citation_review_packets as pcrp
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
from smlib.hebrew_norm import (
    is_phonologically_impossible_nikud,
    repair_impossible_phonological_nikud,
)
from smlib.print_parity_apparatus import (
    classify_parallel_three_axes,
    discover_curated_multigranularity_parallels,
    resolve_intra_maamar_knal_selfrefs,
)
from smlib.works_registry import get_works_registry


def test_hiphil_action_noun_sibilant_and_passive_participle_uyan_nikud() -> None:
    # Hiphil action nouns drop spurious dagesh on שׁ while retaining bgdkft dagesh kal after closed shva nach
    assert is_phonologically_impossible_nikud("הַשְּׁפָּלָה") == "hiphil_action_noun_sibilant_dagesh"
    assert repair_impossible_phonological_nikud("הַשְּׁפָּלָה") == "הַשְׁפָּלָה"
    assert repair_impossible_phonological_nikud("שֶׁהַשְּׁפָּעָתוֹ") == "שֶׁהַשְׁפָּעָתוֹ"
    assert repair_impossible_phonological_nikud("הַשְּׁגָּחָה") == "הַשְׁגָּחָה"
    # Definite ordinals/nouns with existing dagesh + shva (`הַשְּׁלִישִׁי`) must never gain a second dagesh via mid-cluster backtracking
    assert repair_impossible_phonological_nikud("הַשְּׁלִישִׁי") == "הַשְּׁלִישִׁי"
    assert is_phonologically_impossible_nikud("הַשְּׁלִישִׁי") is None

    # Passive participle -וּיָן -> -וּיִן & definite plural verbal noun הֲשִׁינּוּיָם -> הַשִּׁינּוּיִם
    assert is_phonologically_impossible_nikud("רְאוּיָן") == "passive_participle_uyim_uyan_kamatz"
    assert repair_impossible_phonological_nikud("רְאוּיָן") == "רְאוּיִן"
    assert is_phonologically_impossible_nikud("הֲשִׁינּוּיָם") == "def_article_plural_uyam_possessive"
    assert repair_impossible_phonological_nikud("הֲשִׁינּוּיָם") == "הַשִּׁינּוּיִם"


def test_valency_shleimut_lo_haya_bnei_and_kafeha() -> None:
    # 1. שלימות defaults to singular -וּת except after feminine plural nouns
    raw_sg = "להגיע אל שלימות אמיתי, ולא אבנים שלימות."
    toks_sg: list[str] = list(raw_sg.split())
    choices_sg = ["לְהַגִּיעַ", "אֶל", "שְׁלֵימוֹת", "אֲמִתִּי,", "וְלֹא", "אֲבָנִים", "שְׁלֵימוֹת."]
    tags_sg = ["dicta"] * len(toks_sg)
    opts_sg: list[list[str]] = [[] for _ in toks_sg]
    rnh.apply_collocation_guardrails(toks_sg, opts_sg, choices_sg, tags_sg)
    assert choices_sg[2] == "שְׁלֵימוּת"
    assert choices_sg[6] == "שְׁלֵימוֹת."

    # 2. לֹא הֱיֵ' -> לֹא הָיָ', בחפץ כפי' -> כַּפֶּי', בֵּנִי הם -> בָּנַי, בֵּנִי יעקב -> בְּנֵי
    raw_v = "ולא הי' יכול לעשות בחפץ כפי', כי בני הם ובני יעקב."
    toks_v: list[str] = list(raw_v.split())
    choices_v = [
        "וְלֹא",
        "הֱיֵ'",
        "יָכוֹל",
        "לַעֲשׂוֹת",
        "בְּחֵפֶץ",
        "כְּפִי',",
        "כִּי",
        "בֵּנִי",
        "הֵם",
        "וּבֵנִי",
        "יַעֲקֹב.",
    ]
    tags_v = ["dicta"] * len(toks_v)
    opts_v: list[list[str]] = [[] for _ in toks_v]
    rnh.apply_collocation_guardrails(toks_v, opts_v, choices_v, tags_v)
    assert choices_v[1] == "הָיָ'"
    assert choices_v[5] == "כַּפֶּי',"
    assert choices_v[7] == "בָּנַי"
    assert choices_v[9] == "וּבְנֵי"

    # 3. Shadowed stem fallback: וברית המעור -> הַמָּעוֹר even when stem 'המעור' also exists in rules
    toks_hm: list[str] = ["וברית", "המעור"]
    choices_hm = ["וּבְרִית", "הַמְעֻוָּר"]
    tags_hm = ["dicta", "dicta"]
    rnh.apply_collocation_guardrails(toks_hm, [[], []], choices_hm, tags_hm)
    assert choices_hm[1] == "הַמָּעוֹר"


def test_rashei_tevos_vav_letter_folio_elision_and_dfus_typo_bridge() -> None:
    # Letter וא"ו vs folio (דף וא"ו.)
    raw_folio = (
        '(דף וא"ו.) מבואר כי האות וא"ו מורה על חיבור, ובגמטריא ה"ג, וכמו שהי\' אז כ"כ הי\' עתה, ותעש בחפץ כפי\'.'
    )
    f_idx = raw_folio.index('וא"ו.)')
    exempt, kind = rtr.is_exempt_gershayim_token(raw_folio, f_idx, f_idx + 4, 'וא"ו')
    assert exempt is True and kind == "folio"

    rts = rtr.extract_rashei_tevos(raw_folio, contextual_overrides={})
    by_abbr = {row["abbr"]: row["expanded_he"] for row in rts}
    assert by_abbr.get('וא"ו') == "וי״ו (אות ו׳)"
    assert by_abbr.get('ה"ג') == "ה״ג (גימטריא שמונה)"
    assert by_abbr.get('כ"כ') == "כמו כן"
    assert "כפי'" not in by_abbr

    # בספרי רשב"א -> רבי שמעון בר יוחאי (דפוס: רשב"א) AND bridged into diplomatic typos[]
    raw_df = 'ואיתא בספרי רשב"א אומר ולו נאה ולא יאה.'
    rts_df = rtr.extract_rashei_tevos(raw_df, contextual_overrides={})
    by_abbr_df = {row["abbr"]: row["expanded_he"] for row in rts_df}
    exp_rs = by_abbr_df['רשב"א']
    assert exp_rs == 'רבי שמעון בר יוחאי (דפוס: רשב"א)'

    rs_idx = raw_df.index('רשב"א')
    doc_typo: dict[str, Any] = {
        "segments": [
            {
                "seg_index": 1,
                "source_raw": raw_df,
                "rashei_tevos": [
                    {
                        "abbreviated_he": 'רשב"א',
                        "expanded_he": exp_rs,
                        "char_start": rs_idx,
                        "char_end": rs_idx + 5,
                    }
                ],
                "typos": [],
            }
        ]
    }
    added = dt.apply_known_geresh_ocr_typos_to_shard(doc_typo)
    assert added == 2
    typos = doc_typo["segments"][0]["typos"]
    assert {(t["original_he"], t["suggested_he"]) for t in typos} == {('רשב"א', 'רשב"י'), ("ולא", "ולו")}


def test_amora_ari_and_book_title_agli_tal_homonym_guards() -> None:
    reg = get_works_registry()
    # רשבר"נ אר"י must NOT disambiguate to Arizal (vital_ari)
    win_amora = 'רשבר"נ אר"י מלמד שהיו ישראל מצויינים שם'
    res = reg.disambiguate_ambiguous_work("Likkutei Torah, Devarim 1a", win_amora, store=None, sqlite_cur=None)
    assert res["compatible"] is True

    # Explicit האר"י still flags era mismatch on Chabad Likkutei Torah
    win_arizal = 'וכמו שכתב האר"י ז"ל בענין שבירת הכלים'
    res_ari = reg.disambiguate_ambiguous_work("Likkutei Torah, Devarim 1a", win_arizal, store=None, sqlite_cur=None)
    assert res_ari["compatible"] is False

    # בספרו אגלי טל must NOT remain Tanach Job 38:28, and רשבר"נ אר"י false Arizal stub is pruned/merged
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE segments (sefaria_ref TEXT, sefaria_url TEXT, category TEXT, he_text TEXT, he_ref TEXT, work_title TEXT)"
    )
    seg_raw = 'כמו שכתב כ"ק אאמו"ר זצלה"ה בספרו אגלי טל במלאכת טוחן, ובמדרש רשבר"נ אר"י מלמד שהיו מצויינים.'
    at_cs = seg_raw.index("אגלי טל")
    at_ce = at_cs + len("אגלי טל")
    mid_cs = seg_raw.index('רשבר"נ')
    ari_cs = seg_raw.index('אר"י')
    doc: dict[str, Any] = {
        "maamar_id": "vayigash-5673-01",
        "segments": [{"seg_index": 1, "source_raw": seg_raw}],
        "citations": [
            {
                "citation_id": "cit-at",
                "seg_index": 1,
                "category": "tanach",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Job 38:28",
                "sefaria_url": "https://www.sefaria.org/Job.38.28",
                "display_ref_he": "איוב ל״ח:כ״ח",
                "source_text_available": True,
                "source_provider": "sefaria",
                "canonical_excerpt_he": "היש למטר אב או מי הוליד אגלי טל",
                "source_anchor": {"char_start": at_cs, "char_end": at_ce, "exact_text": "אגלי טל"},
                "verification": {"status": "verified_exact"},
            },
            {
                "citation_id": "cit-mid",
                "seg_index": 1,
                "category": "midrash_aggadah",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Vayikra Rabbah 32:5",
                "sefaria_url": "https://www.sefaria.org/Vayikra_Rabbah.32.5",
                "display_ref_he": "ויקרא רבה ל״ב:ה׳",
                "source_text_available": True,
                "source_provider": "sefaria",
                "canonical_excerpt_he": "רבי שמואל בר נחמן אמר רבי יונתן מלמד שהיו מצויינים",
                "source_anchor": {"char_start": mid_cs, "char_end": mid_cs + 6, "exact_text": 'רשבר"נ'},
                "verification": {"status": "verified_paraphrase"},
            },
            {
                "citation_id": "cit-ari-bad",
                "seg_index": 1,
                "category": "zohar_kabbalah",
                "citation_mode": "implicit_allusion",
                "sefaria_ref": 'External:כתבי האר"י',
                "sefaria_url": "",
                "display_ref_he": 'כתבי האר"י',
                "source_text_available": False,
                "source_provider": "unavailable",
                "canonical_excerpt_he": "",
                "source_anchor": {
                    "char_start": ari_cs,
                    "char_end": len(seg_raw) - 1,
                    "exact_text": 'אר"י מלמד שהיו מצויינים',
                },
                "verification": {"status": "unconfirmed_marked_circle"},
            },
        ],
    }
    ccb.enforce_primary_source_honesty(doc, cur, {}, None)
    ccb.sync_shard_citation_invariants(doc, {})
    cits_after: list[dict[str, Any]] = doc["citations"]
    assert len(cits_after) == 2
    cit_at = next(c for c in cits_after if c["citation_id"] == "cit-at")
    assert cit_at["sefaria_ref"] == "External:ספר אגלי טל"
    assert cit_at["category"] == "acharonim_chassidus"
    assert cit_at["source_text_available"] is False
    cit_mid = next(c for c in cits_after if c["citation_id"] == "cit-mid")
    assert 'אר"י מלמד' in str(cit_mid["source_anchor"]["exact_text"])


def test_otzaria_dicta_rescue_in_enforce_primary_source_honesty() -> None:
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE segments (sefaria_ref TEXT, sefaria_url TEXT, category TEXT, he_text TEXT, he_ref TEXT, work_title TEXT)"
    )
    cur.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(he_text, content='segments', content_rowid='rowid')")
    cur.execute(
        "INSERT INTO segments (rowid, sefaria_ref, sefaria_url, category, he_text, he_ref, work_title) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            1,
            "Mishneh Torah, Vessels of the Sanctuary and Those Who Serve Therein 9:7",
            "https://www.sefaria.org/Mishneh_Torah,_Vessels_of_the_Sanctuary_and_Those_Who_Serve_Therein.9.7",
            "rishonim",
            "ציץ של זהב טהור רחבו שתי אצבעות ומקיף מאזן לאזן וכתוב עליו קדש לה'",
            "משנה תורה, הלכות כלי המקדש ט׳:ז׳",
            "Mishneh Torah",
        ),
    )
    cur.execute(
        "INSERT INTO segments_fts(rowid, he_text) VALUES (1, 'ציץ זהב טהור רחבו שתי אצבעות ומקיף מאזן לאזן וכתוב עליו קדש')"
    )
    seg_raw = 'וכמו שכתב הרמב"ם בהלכות כלי המקדש שהציץ רחבו שתי אצבעות ומקיף מאזן לאזן.'
    anc = "רחבו שתי אצבעות ומקיף מאזן לאזן"
    cs = seg_raw.index(anc)
    doc: dict[str, Any] = {
        "maamar_id": "chanukah-5672-06",
        "segments": [{"seg_index": 1, "source_raw": seg_raw}],
        "citations": [
            {
                "citation_id": "cit-dicta-yagel",
                "seg_index": 1,
                "category": "rishonim",
                "citation_mode": "direct_quote",
                "sefaria_ref": 'Dicta:אברהם יגל על הרמב"ם#1',
                "sefaria_url": "",
                "source_url": "https://library.dicta.org.il/books/1",
                "display_ref_he": 'אברהם יגל על הרמב"ם',
                "source_text_available": True,
                "source_provider": "dicta",
                "canonical_excerpt_he": "בפירוש דברי הרמבם רחבו שתי אצבעות",
                "source_anchor": {"char_start": cs, "char_end": cs + len(anc), "exact_text": anc},
                "verification": {"status": "verified_paraphrase"},
            }
        ],
    }
    changed = ccb.enforce_primary_source_honesty(doc, cur, {}, None)
    assert changed is True
    c0: dict[str, Any] = doc["citations"][0]
    assert str(c0["sefaria_ref"]).startswith("Mishneh Torah")
    assert c0["source_provider"] == "sefaria"
    assert "source_url" not in c0


def test_bidirectional_liturgy_cited_via_guard() -> None:
    seg_raw = "וכמו שכתב בשם קדושת לוי במה שאנו אומרים בתפלה מלך עוזר ומושיע ומגן."
    siddur_inner: dict[str, Any] = {
        "citation_id": "cit-siddur",
        "seg_index": 1,
        "category": "liturgy",
        "sefaria_ref": "Siddur Ashkenaz, Weekday, Shacharit, Amidah 1",
        "source_anchor": {"char_start": 46, "char_end": 66, "exact_text": "מלך עוזר ומושיע ומגן"},
    }
    acharon_outer: dict[str, Any] = {
        "citation_id": "cit-ach",
        "seg_index": 1,
        "category": "acharonim_chassidus",
        "sefaria_ref": "Kedushat Levi, Genesis, Vayigash 1",
        "canonical_excerpt_he": "במה שאנו אומרים בתפלה מלך עוזר ומושיע ומגן יש לבאר",
        "source_anchor": {
            "char_start": 10,
            "char_end": 66,
            "exact_text": "בשם קדושת לוי במה שאנו אומרים בתפלה מלך עוזר ומושיע ומגן",
        },
    }
    assert ccb._are_chained_outer_inner(acharon_outer, siddur_inner, seg_raw, [acharon_outer, siddur_inner]) is False

    # And packet auditor catches reverse liturgy <- Acharon cited_via if present on legacy data
    doc_bad: dict[str, Any] = {
        "maamar_id": "test-lit-1",
        "segments": [{"seg_index": 1, "source_raw": seg_raw}],
        "citations": [
            {
                **siddur_inner,
                "source_text_available": True,
                "source_provider": "sefaria",
                "sefaria_url": "https://www.sefaria.org/Siddur_Ashkenaz",
                "display_ref_he": "סידור אשכנז",
                "canonical_excerpt_he": "מלך עוזר ומושיע ומגן",
                "cited_via": [{"citation_id": "cit-ach", "sefaria_ref": "Kedushat Levi, Genesis, Vayigash 1"}],
            },
            {
                **acharon_outer,
                "source_text_available": True,
                "source_provider": "sefaria",
                "sefaria_url": "https://www.sefaria.org/Kedushat_Levi",
                "display_ref_he": "קדושת לוי",
            },
        ],
    }
    issues = pcrp.audit_shard_deterministic(doc_bad)
    assert any(it.defect_class == "liturgy_cited_via" for it in issues)


def test_curated_parallel_section_gate_oral_stance_and_knal_headword() -> None:
    # 1. Off-section shard with 0 parallels must NOT receive Vayigash/Miketz-only curated seeds; falls back to cross-parsha SM
    shemos_doc: dict[str, Any] = {
        "maamar_id": "shemos-5673-01",
        "section_id": "shemos",
        "year": {"hebrew": 'תרע"ג', "numeric": 5673},
        "mavo": {"core_yesod": {"statement_he": "גלות מצרים ושעבוד ישראל"}},
        "provenance": {"sefaria_url": "https://www.sefaria.org/Shem_MiShmuel"},
        "segments": [
            {
                "seg_index": 1,
                "discourse_role": "yesod",
                "source_raw": "והנה יוסף הצדיק במצרים השפיע לאחיו בהסתר מדותיו בשבת קודש.",
                "step_he": "גלות מצרים ושעבוד ישראל",
            }
        ],
        "citations": [],
        "parallels": [],
    }
    peer_doc: dict[str, Any] = {
        "maamar_id": "vaera-5672-01",
        "section_id": "vaera",
        "year": {"hebrew": 'תרע"ב', "numeric": 5672},
        "provenance": {"sefaria_url": "https://www.sefaria.org/Shem_MiShmuel"},
        "segments": [
            {
                "seg_index": 1,
                "discourse_role": "yesod",
                "source_raw": "ענין גלות מצרים ושעבוד ישראל בכור הברזל.",
                "step_he": "ביאור גלות מצרים ושעבוד ישראל",
            }
        ],
        "citations": [],
        "parallels": [],
    }
    audits: list[dict[str, object]] = []
    discover_curated_multigranularity_parallels(
        {"shemos-5673-01": shemos_doc, "vaera-5672-01": peer_doc},
        audits,
        set(),
    )
    for p in shemos_doc["parallels"]:
        assert not str(p["parallel_id"]).startswith("par-pp-")

    # 2. Written Toldot Yaakov Yosef passage without Besht / oral cue gets yesod_lineage, NOT oral_ur_source
    par_tyy = {
        "parallel_id": "par-tyy-1",
        "target_work": {
            "sefer_he": "תולדות יעקב יוסף",
            "intellectual_stream": "besht_early_chassidus",
            "reliability": "primary",
        },
        "relationship_type": "lineage_root",
        "rhetorical_stance": "oral_ur_source",
        "target_excerpt_he": "כתב בספר תולדות יעקב יוסף בענין צמצום האור בכלים.",
        "footnote_he": "יסוד מוקדם בתולדות יעקב יוסף.",
    }
    _, stance, _ = classify_parallel_three_axes(par_tyy, shemos_doc)
    assert stance != "oral_ur_source"

    # 3. sref-knal-* headword retargeting (`כמו בעשיו כנ"ל` retargets from seg 2 to seg 3 mentioning עשיו)
    knal_doc: dict[str, Any] = {
        "maamar_id": "vayigash-5673-05",
        "provenance": {"sefaria_url": "https://www.sefaria.org/Shem_MiShmuel"},
        "segments": [
            {
                "seg_index": 2,
                "discourse_role": "yesod",
                "source_raw": "והנה מדת השלום והאחדות בישראל היא יסוד הברכה והקדושה.",
                "step_he": "מדת השלום",
            },
            {
                "seg_index": 3,
                "discourse_role": "development",
                "source_raw": "ובזה מבואר ענין עשיו שהיה איש שדה וציד בפיו.",
                "step_he": "ענין עשיו",
            },
            {
                "seg_index": 5,
                "discourse_role": "tirutz",
                "source_raw": 'ולכן מצינו כאן ממש כמו בעשיו כנ"ל בענין השלום והברכה.',
                "step_he": "יישוב",
            },
        ],
        "citations": [],
        "self_refs": [
            {
                "self_ref_id": "sref-knal-vayigash-5673-05-s05-10",
                "seg_index": 5,
                "source_anchor": {"char_start": 29, "char_end": 33, "exact_text": 'כנ"ל'},
                "cue_kind": "same_maamar",
                "target_unit_ref": "Shem MiShmuel, vayigash-5673-05:2",
                "target_maamar_id": "vayigash-5673-05",
                "target_seg_index": 2,
                "target_same_maamar": True,
                "display_ref_he": "לעיל במאמר זה (אות ב)",
                "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel",
                "target_excerpt_he": "והנה מדת השלום",
                "resolution_method": "same_maamar_scan",
                "confidence": 0.75,
            }
        ],
    }
    retargeted = resolve_intra_maamar_knal_selfrefs(knal_doc)
    assert retargeted >= 1
    assert knal_doc["self_refs"][0]["target_seg_index"] == 3


def test_long_framed_excerpt_quote_spans_allowed() -> None:
    quoted_body = " ".join(
        [
            "הניחו",
            "להם",
            "לישראל",
            "אם",
            "אין",
            "נביאים",
            "הם",
            "בני",
            "נביאים",
            "הם",
            "ומנהג",
            "אבותיהם",
            "בידיהם",
            "שכל",
            "העושה",
            "דבר",
            "מצוה",
            "לשמה",
            "זוכה",
            "לרוח",
            "הקודש",
            "ולאור",
            "עליון",
            "בקדושה",
            "ובטהרה",
            "תמיד",
            "כל",
            "הימים",
        ]
    )
    excerpt = f"תנו רבנן {quoted_body} דברי רבי יוחנן"
    spans = ch.find_quoted_spans(
        excerpt,
        quoted_body,
        citation_mode="direct_quote",
    )
    assert len(spans) >= 1
