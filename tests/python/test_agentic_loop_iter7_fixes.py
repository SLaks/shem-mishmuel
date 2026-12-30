"""Regression tests for Wave 7 (Note 103): Sanity #4 remediation, Sample 7 laws & future-import parity."""

from __future__ import annotations

import sqlite3
from typing import Any, cast

import citation_chain_builder as ccb
import detect_typos as dt
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import shard_finalizer as sf
from smlib.hebrew_norm import repair_impossible_phonological_nikud
from smlib.print_parity_apparatus import prune_off_section_curated_parallels


def test_wave7_phonological_and_collocation_laws() -> None:
    assert repair_impossible_phonological_nikud("אַלְּקוּתוֹ") == "אֱלֹקוּתוֹ"
    assert repair_impossible_phonological_nikud("כְּאִיְּנוּ") == "כְּאֵינוֹ"
    assert repair_impossible_phonological_nikud("נִתַּגְּרָה") == "נִתְגָּרָה"
    assert repair_impossible_phonological_nikud("הַעֲבִרִ") == "הַעֲבֵר"

    cases = [
        (["המפורש", "בתורה", "להיתר"], 2, "לְהֵיתֵּר"),
        (['ע"כ', "הראם", 'השי"ת', "נסים"], 1, "הֶרְאָם"),
        (["מה", "כתיב", "ויריצוהו"], 2, "וַיְרִיצוּהוּ"),
        (["כי", "שורה", "בו", "ברכה"], 1, "שׁוֹרָה"),
        (["נעשים", "נגדן", "כחיות"], 2, "כְּחַיּוֹת"),
        (["גוי", "ששבת", "חייב"], 1, "שֶׁשָּׁבַת"),
        (["משום", "ששבת", 'השי"ת'], 1, "שֶׁשָּׁבַת"),
        (["מלכות", "כי", "העול", "אצלם"], 2, "הָעוֹל"),
        (["ולא", "טעם", "מתיקות"], 1, "טָעַם"),
        (["שהרע", "הוא", "חיצוני"], 0, "שֶׁהָרַע"),
        (["אם", "רבו", "רע"], 1, "רֻבּוֹ"),
        (["ונתקיים", "בשר", "של", "עשו"], 1, "בַּשַּׂר"),
        (["נחשבין", "ליש", 'בפ"ע'], 1, "לְיֵשׁ"),
        (["בעונש", "המר"], 1, "הַמָּר"),
        (["שאנה", "ה'", "לידם"], 0, "שֶׁאִנָּה"),
        (["בשעה", "שנצחו", "בניו"], 1, "שֶׁנִּצְּחוּ"),
    ]
    for raw_words, target_idx, expected in cases:
        choices = list(raw_words)
        tags = ["dicta"] * len(raw_words)
        opts: list[list[str]] = [[] for _ in raw_words]
        rnh.apply_collocation_guardrails(raw_words, opts, choices, tags)
        assert choices[target_idx] == expected, (
            f"Expected {expected!r} on {raw_words}@{target_idx}, got {choices[target_idx]!r}"
        )


def test_wave7_contextual_rt_diplomatic_typos_and_occasion_healer() -> None:
    # 1. רמ"א in Midrash -> רבי מאיר אומר; רמ"א in Shulchan Arukh -> הרמ"א
    rts_mid = rtr.extract_rashei_tevos("במדרש ותרא אותו כי טוב הוא רמ\"א טוב שמו ר' יאשי' אמר", contextual_overrides={})
    assert any(rt["abbr"] == 'רמ"א' and rt["expanded_he"] == "רבי מאיר אומר" for rt in rts_mid)

    rts_hal = rtr.extract_rashei_tevos('וכמו שפסק הרב רמ"א באו"ח סימן תרע"א', contextual_overrides={})
    assert any(rt["abbr"] == 'רמ"א' and "איסרליש" in rt["expanded_he"] for rt in rts_hal)

    # 2. ע"ז after מעידין -> על זה
    rts_az = rtr.extract_rashei_tevos('ומעידין ע"ז כאמרם ז"ל', contextual_overrides={})
    assert any(rt["abbr"] == 'ע"ז' and rt["expanded_he"] == "על זה" for rt in rts_az)

    # 3. Diplomatic print typos & occasion year healer
    doc_tp: dict[str, Any] = {
        "maamar_id": "vaeschanan-5676-03",
        "year_he": 'תרע"ו',
        "occasion": {"tags": ["parshas_vaeschanan"], "label_he": 'שנת תשרע"ו'},
        "segments": [
            {
                "seg_index": 1,
                "source_raw": "כתבו המפורשים בפסוק לרמוז על מהונו ולהכנים בלבם השתוקקת עצומה ורצון הי' שיהי' כן",
            }
        ],
    }
    assert sf.heal_occasion_year_label(doc_tp) is True
    assert doc_tp["occasion"]["label_he"] == 'שנת תרע"ו'
    n_tp = dt.apply_known_geresh_ocr_typos_to_shard(doc_tp)
    assert n_tp >= 5
    segs_tp = cast(list[dict[str, Any]], doc_tp["segments"])
    typos = {str(t["original_he"]): str(t["suggested_he"]) for t in cast(list[dict[str, Any]], segs_tp[0]["typos"])}
    assert typos["המפורשים"] == "המפרשים"
    assert typos["מהונו"] == "מהותו"
    assert typos["להכנים"] == "להכניס"
    assert typos["השתוקקת"] == "השתוקקות"


def test_wave7_54_parsha_rabbah_honesty_and_intra_maamar_unify() -> None:
    assert ccb._rabbah_ref_matches_parsha("Bereshit Rabbah 100:9", "vayechi") is True
    assert ccb._rabbah_ref_matches_parsha("Bereshit Rabbah 75:4", "vayechi") is False

    con = sqlite3.connect(":memory:")
    cur = con.cursor()
    cur.execute(
        "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, category TEXT, he_text TEXT, he_ref TEXT, word_count INT)"
    )
    cur.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
    cur.executemany(
        "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                "Bereshit Rabbah 75:4",
                "https://www.sefaria.org/Bereshit_Rabbah.75.4",
                "midrash_aggadah",
                "וישלח יעקב מלאכים לפניו אל עשו אחיו",
                "בראשית רבה ע״ה:ד׳",
                6,
            ),
            (
                "Bereshit Rabbah 100:9",
                "https://www.sefaria.org/Bereshit_Rabbah.100.9",
                "midrash_aggadah",
                "נמשלתם כראש בערך הגוף כן יוסף בערך השבטים",
                "בראשית רבה ק׳:ט׳",
                8,
            ),
            (
                "Pesach Haggadah, Magid, First Fruits Declaration 3",
                "https://www.sefaria.org/Pesach_Haggadah,_Magid,_First_Fruits_Declaration.3",
                "liturgy",
                "וירד מצרימה אנוס על פי הדבור",
                "הגדה של פסח, מגיד ג׳",
                6,
            ),
            (
                "Commentary of Ritva on Pesach Haggadah, Magid, First Fruits Declaration 3:2",
                "https://www.sefaria.org/Commentary_of_Ritva",
                "rishonim",
                "ואמרו אנוס על פי הדיבור כי היה יודע",
                "ריטב״א על הגדה",
                7,
            ),
            (
                "Ramban on Genesis 11:28:1",
                "https://www.sefaria.org/Ramban_on_Genesis.11.28.1",
                "rishonim",
                "אור כשדים ארץ בבל",
                "רמב״ן על בראשית י״א:כ״ח:א׳",
                4,
            ),
            (
                "Rashi on Genesis 37:3:2",
                "https://www.sefaria.org/Rashi_on_Genesis.37.3.2",
                "rishonim",
                "כתונת פסים על שם צרותיו שמכרוהו למדינים",
                'רש"י על בראשית ל״ז:ג׳:ב׳',
                6,
            ),
        ],
    )
    raw = 'במדרש פ\' ויחי שיוסף בערך השבטים הוא כערך הראש להגוף, ופירוש ההגדה אנוס עפ"י הדיבור, ובכוזרי הקשה למה אמר אנכי, וברש"י שמכרוהו למדינים'
    c1_ex = "שיוסף בערך השבטים הוא כערך הראש להגוף"
    c2_ex = 'אנוס עפ"י הדיבור'
    c3_ex = "ובכוזרי הקשה למה אמר אנכי"
    doc: dict[str, Any] = {
        "maamar_id": "test-wave7",
        "section_id": "vayeshev",
        "segments": [
            {"seg_index": 1, "source_raw": raw},
            {"seg_index": 2, "source_raw": 'ורומז למדינים כברש"י'},
        ],
        "citations": [
            {
                "citation_id": "cit-br",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": raw.index(c1_ex),
                    "char_end": raw.index(c1_ex) + len(c1_ex),
                    "exact_text": c1_ex,
                },
                "category": "midrash_aggadah",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Bereshit Rabbah 75:4",
                "display_ref_he": "בראשית רבה ע״ה:ד׳",
                "canonical_excerpt_he": "וישלח יעקב מלאכים לפניו אל עשו אחיו",
                "source_text_available": True,
                "source_provider": "sefaria",
                "quoted_in_witnesses": [{"sefaria_ref": "Bereshit Rabbah 100:9", "display_he": "בראשית רבה ק׳:ט׳"}],
                "verification": {"status": "verified_paraphrase"},
            },
            {
                "citation_id": "cit-hag",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": raw.index(c2_ex),
                    "char_end": raw.index(c2_ex) + len(c2_ex),
                    "exact_text": c2_ex,
                },
                "category": "rishonim",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Commentary of Ritva on Pesach Haggadah, Magid, First Fruits Declaration 3:2",
                "display_ref_he": "ריטב״א על הגדה",
                "canonical_excerpt_he": "ואמרו אנוס על פי הדיבור כי היה יודע",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {"status": "verified_exact"},
            },
            {
                "citation_id": "cit-kuz",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": raw.index(c3_ex),
                    "char_end": raw.index(c3_ex) + len(c3_ex),
                    "exact_text": c3_ex,
                },
                "category": "rishonim",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Ramban on Genesis 11:28:1",
                "display_ref_he": "רמב״ן על בראשית י״א:כ״ח:א׳",
                "canonical_excerpt_he": "אור כשדים ארץ בבל",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {"status": "verified_paraphrase"},
            },
            {
                "citation_id": "cit-rashi-s1",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": raw.index("שמכרוהו"),
                    "char_end": raw.index("שמכרוהו") + len("שמכרוהו למדינים"),
                    "exact_text": "שמכרוהו למדינים",
                },
                "category": "rishonim",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Rashi on Genesis 37:3:2",
                "sefaria_url": "https://www.sefaria.org/Rashi_on_Genesis.37.3.2",
                "display_ref_he": 'רש"י על בראשית ל״ז:ג׳:ב׳',
                "canonical_excerpt_he": "כתונת פסים על שם צרותיו",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {"status": "verified_paraphrase"},
            },
            {
                "citation_id": "cit-rashi-s2-ext",
                "seg_index": 2,
                "source_anchor": {"char_start": 1, "char_end": 13, "exact_text": "רומז למדינים"},
                "category": "rishonim",
                "citation_mode": "paraphrase",
                "sefaria_ref": 'External:רש"י על בראשית ל״ז:ג׳:ב׳',
                "display_ref_he": 'רש"י על בראשית ל״ז:ג׳:ב׳',
                "canonical_excerpt_he": "",
                "source_text_available": False,
                "source_provider": "unavailable",
                "verification": {"status": "unconfirmed_marked_circle"},
            },
        ],
        "parallels": [
            {
                "parallel_id": "par-xparsha-vayechi-5681-01-s01",
                "seg_index": 1,
                "tier": "ayen_od",
                "sefaria_ref": "Shem MiShmuel, Chanukah 57:2",
                "display_ref_he": "שם משמואל, חנוכה נ״ז:ב׳",
                "target_excerpt_he": "אחיזת יון בפנימיות",
            },
            {
                "parallel_id": "par-keep",
                "seg_index": 1,
                "tier": "ayen_od",
                "sefaria_ref": "Shem MiShmuel, Vayigash 1:2",
                "display_ref_he": "שם משמואל, ויגש א׳:ב׳",
                "target_excerpt_he": "יוסף בערך השבטים",
            },
        ],
    }
    ccb.enforce_primary_source_honesty(doc, cur, {}, None)
    ccb.unify_intra_maamar_unresolved(doc, None)
    ccb.sync_shard_citation_invariants(doc, {})
    refs = {c["citation_id"]: c["sefaria_ref"] for c in doc["citations"]}
    assert refs["cit-br"] == "Bereshit Rabbah 100:9"
    assert refs["cit-hag"] == "Pesach Haggadah, Magid, First Fruits Declaration 3"
    assert refs["cit-kuz"] == "External:ספר הכוזרי"
    assert refs["cit-rashi-s2-ext"] == "Rashi on Genesis 37:3:2"

    pruned, _ = prune_off_section_curated_parallels(doc, audits_by_id={})
    assert pruned == 1
    assert [p["parallel_id"] for p in doc["parallels"]] == ["par-keep"]
    con.close()


def test_wave7_proclitic_stem_overlap_blocks_false_lexical_collapse() -> None:
    con = sqlite3.connect(":memory:")
    cur = con.cursor()
    cur.execute(
        "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, category TEXT, he_text TEXT, he_ref TEXT, word_count INT)"
    )
    cur.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
    cur.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
    cur.execute(
        "INSERT INTO segments VALUES ('Shemot Rabbah 1:20', 'https://www.sefaria.org/Shemot_Rabbah.1.20', 'midrash_aggadah', 'ותרא אתו כי טוב הוא שנולד מהול', 'שמות רבה א׳:כ׳', 7)"
    )
    cur.execute("INSERT INTO segments_fts VALUES ('Shemot Rabbah 1:20', 'ותרא אתו כי טוב הוא שנולד מהול')")
    raw = "אלא יעקב שהי' מטתו שלימה שלא יצא ממנו שום פסולת, ובמדרש שנולד מהול מורה שהי' בלי שום פסולת"
    anc = "שנולד מהול"
    doc: dict[str, Any] = {
        "maamar_id": "vayechi-5675-01",
        "section_id": "vayechi",
        "segments": [{"seg_index": 3, "source_raw": raw}],
        "citations": [
            {
                "citation_id": "cit-br84",
                "seg_index": 3,
                "source_anchor": {
                    "char_start": raw.index(anc),
                    "char_end": raw.index(anc) + len(anc),
                    "exact_text": anc,
                },
                "category": "midrash_aggadah",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Bereshit Rabbah 84:5-6",
                "display_ref_he": "בראשית רבה פ״ד:ה׳–ו׳",
                "canonical_excerpt_he": "מה זה נולד מהול אף זה נולד מהול",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {"status": "verified_paraphrase"},
            }
        ],
    }
    ccb.enforce_primary_source_honesty(doc, cur, {}, None)
    assert doc["citations"][0]["sefaria_ref"] == "Bereshit Rabbah 84:5-6"

    cur.execute(
        "INSERT INTO segments VALUES ('Midrash Tanchuma, Shemot 1:10', 'https://www.sefaria.org/Midrash_Tanchuma,_Shemot.1.10', 'midrash_aggadah', 'וישב יעקב בארץ מגורי אביו', 'מדרש תנחומא, שמות א׳:י׳', 5)"
    )
    cur.execute("INSERT INTO segments_fts VALUES ('Midrash Tanchuma, Shemot 1:10', 'וישב יעקב בארץ מגורי אביו')")
    raw_v = 'וזה וישב יעקב בארץ מגורי אביו ובזוה"ק מאי מגורי אביו'
    anc_v = "וישב יעקב בארץ מגורי אביו"
    doc_v: dict[str, Any] = {
        "maamar_id": "vayeshev-5672-01",
        "section_id": "vayeshev",
        "segments": [{"seg_index": 7, "source_raw": raw_v}],
        "citations": [
            {
                "citation_id": "cit-gen37",
                "seg_index": 7,
                "source_anchor": {
                    "char_start": raw_v.index(anc_v),
                    "char_end": raw_v.index(anc_v) + len(anc_v),
                    "exact_text": anc_v,
                },
                "category": "tanach",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Genesis 37:1",
                "display_ref_he": "בראשית ל״ז:א׳",
                "canonical_excerpt_he": "וישב יעקב בארץ מגורי אביו בארץ כנען",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {
                    "status": "verified_paraphrase",
                    "accuracy_scores": {
                        "action_flags": ["EXPLICIT_WORK_MISMATCH"],
                        "dimensions": {"work_authority_match": 0.25},
                    },
                },
            }
        ],
    }
    ccb.enforce_primary_source_honesty(doc_v, cur, {}, None)
    assert doc_v["citations"][0]["sefaria_ref"] == "Genesis 37:1"
    con.close()
