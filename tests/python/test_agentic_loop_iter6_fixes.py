"""Regression tests for Wave 6 (Note 102) Sample 6A & 6B generalized pipeline laws."""

from __future__ import annotations

import sqlite3
from typing import Any, cast

import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import detect_typos as dt
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
from smlib.hebrew_norm import is_phonologically_impossible_nikud, repair_impossible_phonological_nikud
from smlib.obligation_ledger import extract_segment_obligations
from smlib.print_parity_apparatus import apply_cross_granularity_subsumption, prune_off_section_curated_parallels


def test_phonological_attenuated_proclitic_and_aramaic_diphthong_repairs() -> None:
    # Proclitic ב/כ/ל + chirik before BGDKFT shva+dagesh strips spurious dagesh
    assert repair_impossible_phonological_nikud("לִדְּבָרִים") == "לִדְבָרִים"
    assert repair_impossible_phonological_nikud("בִּדְּבָרִים") == "בִּדְבָרִים"
    assert repair_impossible_phonological_nikud("בִּתְּחִילָּה") == "בִּתְחִילָּה"
    # Preserves genuine לבב (`לִבְּךָ`) and 4-consonant Piel 3pl (`כִּבְּדוּ`)
    assert repair_impossible_phonological_nikud("לִבְּךָ") == "לִבְּךָ"
    assert repair_impossible_phonological_nikud("כִּבְּדוּ") == "כִּבְּדוּ"
    # Aramaic emphatic diphthong -ייתָּא -> -ייתָא
    assert is_phonologically_impossible_nikud("מִדְּאוֹרַיְיתָּא") == "aramaic_diphthong_tav_dagesh"
    assert repair_impossible_phonological_nikud("מִדְּאוֹרַיְיתָּא") == "מִדְּאוֹרַיְיתָא"
    assert repair_impossible_phonological_nikud("דְּאוֹרַיְיתָּא") == "דְּאוֹרַיְיתָא"
    # Hiphil הרהיבת preserved with patach (`הרהיב` in hiphil_har_prefixes_he)
    assert repair_impossible_phonological_nikud("וְהַרְהִיבַת") == "וְהַרְהִיבַת"


def test_wave6_declarative_nikud_collocations() -> None:
    cases = [
        (["למעלה", "מטבע", "הבריאה"], 1, "מִטֶּבַע"),
        (["בהבל", "דהציץ", "ונפגע"], 1, "דְּהֵצִיץ"),
        (["בחסדו", "פסח", "על", "פתיחה"], 1, "פָּסַח"),
        (["מבטלים", "שכלם", "ודעתם"], 1, "שִׂכְלָם"),
        (["מרגיז", "ממלכות"], 1, "מַמְלָכוֹת"),
        (["היתה", "מיראת", "אותו"], 1, "מְיָרְאַת"),
        (["והרשעה", "מיראתו", "ומפחידתו"], 1, "מְיָרְאַתּוֹ"),
        (["שרוחצתו", "וסכתו", "ומלבישו"], 1, "וְסָכָתוֹ"),
        (["שלח", "יוסף", "כתב", "לאביו"], 2, "כְּתָב"),
        (["שר", "שמצוין", "שם"], 1, "שֶׁמְּצוּיִן"),
        (["של", "עשרה", "שנים"], 1, "עֲשָׂרָה"),
        (["צריכין", "ללבוש"], 1, "לִלְבוּשׁ"),
        (["זכה", "ונחמו", "בנרות"], 1, "וְנִחֲמוֹ"),
        (["דהא", "דפרו", "ורבו"], 1, "דְּפָרוּ"),
        (["דהא", "שפרו", "ורבו"], 1, "שֶׁפָּרוּ"),
        (["דהא", "דפרו", "ורבו"], 2, "וְרָבוּ"),
        (["כבר", "עינו", "אותם"], 1, "עִינּוּ"),
        (["שהמרדות", "שבלבו"], 0, "שֶׁהַמַּרְדּוּת"),
        (["ואינו", "דומה", "לידיעה"], 1, "דּוֹמֶה"),
        (["שהוא", "עם", "יראת"], 1, "עִם"),
        (["שהוא", "אבל", "על", "תורתו"], 1, "אָבֵל"),
        (["וישקיף", "ויראה", "בכל"], 1, "וְיִרְאֶה"),
        (["שהירידה", "הוא", "עלי'"], 2, "עֲלִיָּ'"),
        (["שהירידה", "הוא", "עלי׳"], 2, "עֲלִיָּ׳"),
        (["שהוא", "הי'", "אבל", "על"], 2, "אָבֵל"),
        (["אכילה", "ושתי'", "במשתה", "המלך"], 1, "ושתי'"),
        (["כי", "האופני", "העגלה"], 1, "הָאוֹפַנֵּי"),
        (["שפוטיפר", "לקחו", "לקלון"], 1, "לְקָחוֹ"),
        (["שינוי", "ואם", "הי'"], 1, "וְאִם"),
        (["בבני", "עלי", "שאינו"], 1, "עֵלִי"),
        (["להבין", "בשכלו", "הטיב"], 2, "הֵטֵיב"),
    ]
    for raw_words, target_idx, expected in cases:
        choices = list(raw_words)
        tags = ["dicta"] * len(raw_words)
        opts: list[list[str]] = [[] for _ in raw_words]
        rnh.apply_collocation_guardrails(raw_words, opts, choices, tags)
        assert choices[target_idx] == expected, (
            f"Expected {expected!r} on {raw_words}@{target_idx}, got {choices[target_idx]!r}"
        )


def test_wave6_contextual_rt_and_diplomatic_typos() -> None:
    # 1. ה"א after המטיר -> ה׳ אלקים; ה"א אחרונה -> האות ה׳
    raw_verse = 'כי לא המטיר ה"א על הארץ'
    rts_v = rtr.extract_rashei_tevos(raw_verse, contextual_overrides={})
    assert any(rt["abbr"] == 'ה"א' and rt["expanded_he"] == "ה׳ אלקים" for rt in rts_v)

    raw_letter = "בשם הוי' בלי ה\"א אחרונה"
    rts_l = rtr.extract_rashei_tevos(raw_letter, contextual_overrides={})
    assert any(rt["abbr"] == 'ה"א' and "האות" in rt["expanded_he"] for rt in rts_l)

    # 2. כ"כ in correlative כמו ש... וגו' כ"כ יאמרו -> כמו כן
    raw_kk = "כי כמו שאמר יהודה ישב נא עבדך וגו' כ\"כ יאמרו כל השבטים"
    rts_kk = rtr.extract_rashei_tevos(raw_kk, contextual_overrides={})
    assert any(rt["abbr"] == 'כ"כ' and rt["expanded_he"] == "כמו כן" for rt in rts_kk)

    # 3. ז"ל after וברב -> זכרונו לברכה
    raw_zl = 'וברב ז"ל בסידור בתיקון חצות'
    rts_zl = rtr.extract_rashei_tevos(raw_zl, contextual_overrides={})
    assert any(rt["abbr"] == 'ז"ל' and rt["expanded_he"] == "זכרונו לברכה" for rt in rts_zl)

    # 4. Diplomatic print typos: נר בגמטריא רמ"ח -> ר"ן/ר״ן (guarded by שני עינים), הי' להם נמי אחוזה -> אחיזה
    doc_tp: dict[str, Any] = {
        "maamar_id": "test-5681-10",
        "segments": [
            {
                "seg_index": 1,
                "source_raw": "כי נר בגמטריא רמ\"ח מקביל לאיברי האדם ועוד שנים לעומת שני עינים, ושבבחי' השכל הי' להם נמי אחוזה",
            }
        ],
    }
    n_added = dt.apply_known_geresh_ocr_typos_to_shard(doc_tp)
    assert n_added >= 2
    segs_tp = cast(list[dict[str, Any]], doc_tp["segments"])
    typos_list = cast(list[dict[str, Any]], segs_tp[0]["typos"])
    sugg = {str(tp["original_he"]): str(tp["suggested_he"]) for tp in typos_list}
    assert sugg['רמ"ח'] in ('ר"ן', "ר״ן")
    assert sugg["אחוזה"] == "אחיזה"


def test_obligation_ledger_blocks_amora_ari_rt_from_arizal(tmp_path: Any) -> None:
    con = sqlite3.connect(":memory:")
    store = AdaptiveLearningStore.load(tmp_path / "learn.json")
    seg: dict[str, Any] = {
        "seg_index": 1,
        "source_raw": 'אר"י ומשם עתידין ליגאל',
        "rashei_tevos": [{"abbr": 'אר"י', "expanded_he": "אמר רבי יוחנן", "char_start": 0, "char_end": 4}],
    }
    alias_lookup: dict[str, dict[str, Any]] = {
        'אר"י': {
            "authority_id": "arizal",
            "canonical_he": 'כתבי האר"י',
            "aliases_he": ['אר"י', 'האר"י'],
            "category": "zohar_kabbalah",
            "sefaria_book_prefixes": ["Sha'ar HaKavanot%"],
        }
    }
    obs = extract_segment_obligations(seg, alias_lookup=alias_lookup, store=store, sqlite_cur=con.cursor())
    assert not any(ob.get("authority_id") == "arizal" for ob in obs)
    con.close()


def test_wave6_citation_honesty_bibliographic_and_invariants() -> None:
    assert "בהקדמת" in load_effective_pattern_set_from_disk("bibliographic_book_title_cues_he")
    con = sqlite3.connect(":memory:")
    cur = con.cursor()
    cur.execute(
        "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, category TEXT, he_text TEXT, he_ref TEXT, word_count INT)"
    )
    cur.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
    cur.execute(
        "CREATE TABLE external_segments (ext_ref TEXT PRIMARY KEY, provider TEXT, work_id TEXT, work_he TEXT, author_he TEXT, category TEXT, intellectual_stream TEXT, he_text TEXT, he_consonants TEXT, he_ref TEXT, source_url TEXT, word_count INT, chronology_tier INT, era_year INT)"
    )
    cur.executemany(
        "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                "Nedarim 9b:5-6",
                "https://www.sefaria.org/Nedarim.9b.5-6",
                "bavli",
                "אדם אחד נזיר מן הדרום וראיתיו",
                "נדרים ט״ב",
                6,
            ),
            (
                "Bamidbar Rabbah 15:6",
                "https://www.sefaria.org/Bamidbar_Rabbah.15.6",
                "midrash_aggadah",
                "הקרבנות כל זמן שבית המקדש קיים אבל הנרות שלך לעולם קיימת",
                "במדבר רבה ט״ו:ו׳",
                11,
            ),
            (
                "Aggadat Bereshit 56:1",
                "https://www.sefaria.org/Aggadat_Bereshit.56.1",
                "midrash_aggadah",
                "המקדש שנקרא אריה שנאמר הוי אריאל אריאל",
                "אגדת בראשית נ״ו:א׳",
                7,
            ),
            (
                "Deuteronomy 4:39",
                "https://www.sefaria.org/Deuteronomy.4.39",
                "tanach",
                "וידעת היום והשבת אל לבבך כי יהוה הוא האלהים בשמים ממעל ועל הארץ מתחת אין עוד",
                "דברים ד׳:ל״ט",
                16,
            ),
            (
                "Job 38:28",
                "https://www.sefaria.org/Job.38.28",
                "tanach",
                "היש למטר אב או מי הוליד אגלי טל",
                "איוב ל״ח:כ״ח",
                8,
            ),
        ],
    )
    cur.execute(
        "INSERT INTO external_segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "Otzaria:אגלי טל#11",
            "otzaria",
            "eglei_tal",
            "אגלי טל",
            "בעל האבני נזר",
            "acharonim_chassidus",
            "sochatchov",
            "וביותר בלימוד התורה בעיון משום דתשובה הוא מלב כדכתיב ולבבו יבין ושב",
            "וביותר בלימוד התורה בעיון משום דתשובה הוא מלב כדכתיב ולבבו יבין ושב",
            "אגלי טל, הקדמה",
            "https://github.com/Otzaria/otzaria-library/blob/main/eglei_tal.txt",
            12,
            6,
            1905,
        ),
    )

    raw_s1 = (
        "אבל שלך לעולם קיימת, וכתיב כי ה' הוא האלקים וגו' אין עוד, ובהקדמת אגלי טל משום דתשובה הוא מלב כמ\"ש ולבבו יבין"
    )
    c1_ex = "שלך לעולם קיימת"
    c2_ex = "כי ה' הוא האלקים וגו' אין עוד"
    c3_ex = "אגלי טל"
    doc: dict[str, Any] = {
        "maamar_id": "test-5684-02",
        "segments": [{"seg_index": 1, "source_raw": raw_s1, "rashei_tevos": []}],
        "citations": [
            {
                "citation_id": "cit-1",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": raw_s1.index(c1_ex),
                    "char_end": raw_s1.index(c1_ex) + len(c1_ex),
                    "exact_text": c1_ex,
                },
                "category": "bavli",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Nedarim 9b:5-6",
                "display_ref_he": "נדרים ט״ב",
                "canonical_excerpt_he": "אדם אחד נזיר מן הדרום וראיתיו",
                "source_text_available": True,
                "source_provider": "sefaria",
                "expounding_sources": [
                    {"sefaria_ref": "Matnot Kehunah on Bamidbar Rabbah 15:6:3", "display_he": "מתנות כהונה"}
                ],
                "verification": {
                    "status": "verified_girsa_variant",
                    "audit_id": "aud-1",
                    "accuracy_scores": {"action_flags": ["LEXICAL_COLLAPSE"]},
                },
            },
            {
                "citation_id": "cit-2",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": raw_s1.index(c2_ex),
                    "char_end": raw_s1.index(c2_ex) + len(c2_ex),
                    "exact_text": c2_ex,
                },
                "category": "midrash_aggadah",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Aggadat Bereshit 56:1",
                "display_ref_he": "אגדת בראשית נ״ו:א׳",
                "canonical_excerpt_he": "המקדש שנקרא אריה שנאמר הוי אריאל אריאל",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {
                    "status": "verified_paraphrase",
                    "audit_id": "aud-2",
                    "accuracy_scores": {"action_flags": ["DANGLING_PREFIX_TAIL"]},
                },
            },
            {
                "citation_id": "cit-3",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": raw_s1.index(c3_ex),
                    "char_end": raw_s1.index(c3_ex) + len(c3_ex),
                    "exact_text": c3_ex,
                },
                "category": "tanach",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Job 38:28",
                "display_ref_he": "איוב ל״ח:כ״ח",
                "canonical_excerpt_he": "היש למטר אב או מי הוליד אגלי טל",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {"status": "verified_exact", "audit_id": "aud-3"},
            },
        ],
    }
    audits: dict[str, Any] = {}
    assert ccb.enforce_primary_source_honesty(doc, cur, audits, None) is True
    refs_after = {c["citation_id"]: c["sefaria_ref"] for c in doc["citations"]}
    assert refs_after["cit-1"] == "Bamidbar Rabbah 15:6"
    assert refs_after["cit-2"] == "Deuteronomy 4:39"
    assert refs_after["cit-3"] == "Otzaria:אגלי טל#11"
    con.close()


def test_wave6_chain_chronology_intra_unify_parallels_and_expounders() -> None:
    parallels_in: list[dict[str, object]] = [
        {
            "parallel_id": "par-pp-vayechi-5671-01-s02-mei-hashiloach",
            "seg_index": 2,
            "tier": "iyun",
            "sefaria_ref": "Mei HaShiloach, Volume I, Genesis, Vayigash 1",
            "display_ref_he": "מי השילוח",
            "target_excerpt_he": "יוסף הוא בחינת יראת שמים ויהודה הוא בירור עומק רצון ה׳",
            "verification": {"audit_id": "aud-mei"},
        },
        {
            "parallel_id": "par-rabbah-dup",
            "seg_index": 2,
            "tier": "ayen_od",
            "sefaria_ref": "Otzaria:מדרש רבה חומש ויקרא#135",
            "display_ref_he": "ויקרא רבה",
            "target_excerpt_he": "אברהם ראה המלכויות והנה אימה זו בבל",
        },
    ]
    doc_chain: dict[str, Any] = {
        "maamar_id": "miketz-5672-01",
        "section_id": "vayechi",
        "segments": [
            {
                "seg_index": 2,
                "source_raw": 'ובמהר"ל בנר מצוה דשלש מלכיות הראשונות בבל, ובמד"ר לך והנה אימה זו בבל בש"ס חגיגה יצא זה',
            },
            {
                "seg_index": 5,
                "source_raw": 'והנה להנ"ל בדברי המהר"ל הנ"ל שעשו הוא לעומת כח הדיבור שהוא כולל כל חלקי האדם',
            },
        ],
        "citations": [
            {
                "citation_id": "cit-ner",
                "seg_index": 2,
                "source_anchor": {"char_start": 8, "char_end": 35, "exact_text": "בנר מצוה דשלש מלכיות הראשונ"},
                "category": "maharal",
                "sefaria_ref": "Ner Mitzvah, Volume I 27",
                "sefaria_url": "https://www.sefaria.org/Ner_Mitzvah,_Volume_I.27",
                "display_ref_he": "נר מצוה א׳:כ״ז",
                "canonical_excerpt_he": "האדם חי מדבר הוא הכח הרביעי",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {"status": "verified_paraphrase"},
            },
            {
                "citation_id": "cit-vr",
                "seg_index": 2,
                "source_anchor": {"char_start": 50, "char_end": 69, "exact_text": "לך והנה אימה זו בבל"},
                "category": "midrash_aggadah",
                "sefaria_ref": "Vayikra Rabbah 13:5",
                "display_ref_he": "ויקרא רבה י״ג:ה׳",
                "canonical_excerpt_he": "אברהם ראה המלכויות והנה אימה זו בבל",
                "source_text_available": True,
                "source_provider": "sefaria",
            },
            {
                "citation_id": "cit-chag",
                "seg_index": 2,
                "source_anchor": {"char_start": 81, "char_end": 87, "exact_text": "יצא זה"},
                "category": "bavli",
                "sefaria_ref": "Chagigah 4a:10",
                "display_ref_he": "חגיגה ד׳ ע״א",
                "canonical_excerpt_he": "יצא זה שיש לו אדון אחר",
                "source_text_available": True,
                "source_provider": "sefaria",
            },
            {
                "citation_id": "cit-mah-knal",
                "seg_index": 5,
                "source_anchor": {
                    "char_start": 17,
                    "char_end": 65,
                    "exact_text": 'המהר"ל הנ"ל שעשו הוא לעומת כח הדיבור שהוא כולל כ',
                },
                "category": "maharal",
                "sefaria_ref": 'External:מהר"ל',
                "display_ref_he": 'מהר"ל',
                "canonical_excerpt_he": "",
                "source_text_available": False,
                "source_provider": "unavailable",
                "verification": {"status": "unconfirmed_marked_circle"},
            },
            {
                "citation_id": "cit-mem-noise",
                "seg_index": 5,
                "source_anchor": {"char_start": 67, "char_end": 76, "exact_text": "חלקי האדם"},
                "category": "rishonim",
                "sefaria_ref": "Rabbeinu Bahya, Vayikra 16:4:4",
                "display_ref_he": "רבינו בחיי",
                "canonical_excerpt_he": "שידוע כי חלקי גוף האדם הם ארבעה",
                "source_text_available": True,
                "source_provider": "sefaria",
                "expounding_sources": [
                    {
                        "sefaria_ref": "Malbim on Psalms 104:22:1",
                        "display_he": "מלבי״ם",
                        "stance": "disagrees",
                        "one_line_note_he": "מבאר כדברי המאמר",
                    }
                ],
                "verification": {"status": "verified_paraphrase"},
            },
        ],
        "parallels": parallels_in,
    }
    ccb.link_citation_chains(doc_chain)
    chag_cit = next(c for c in doc_chain["citations"] if c["citation_id"] == "cit-chag")
    assert "cited_via" not in chag_cit

    assert ccb.unify_intra_maamar_unresolved(doc_chain, None) is True
    mah_cit = next(c for c in doc_chain["citations"] if c["citation_id"] == "cit-mah-knal")
    assert mah_cit["sefaria_ref"] == "Ner Mitzvah, Volume I 27"

    # Expounder false disagrees repair before cit-mem-noise is pruned
    cep.deduplicate_maamar_expounders(doc_chain)
    noise_cit: dict[str, Any] = next(c for c in doc_chain["citations"] if c["citation_id"] == "cit-mem-noise")
    exps_after: list[dict[str, Any]] = noise_cit["expounding_sources"]
    assert exps_after[0]["stance"] == "expands"

    # 2-word formulaic cit-mem-* pruned cleanly
    ccb.sync_shard_citation_invariants(doc_chain, {})
    assert not any(c["citation_id"] == "cit-mem-noise" for c in doc_chain["citations"])

    # Mei HaShiloach without Yehudah pruned; Otzaria Midrash Rabbah duplicate subsumed
    pruned_n, _ = prune_off_section_curated_parallels(doc_chain, audits_by_id={})
    assert pruned_n == 1
    pars_after = doc_chain["parallels"]
    cits_after = cast(list[dict[str, object]], doc_chain["citations"])
    sub_pars = apply_cross_granularity_subsumption(pars_after, cits_after, [])
    assert not any(p["parallel_id"] == "par-rabbah-dup" for p in sub_pars)
