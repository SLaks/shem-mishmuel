"""Regression tests for Wave 8 (Note 104): Round 2 Multi-Subagent Debate consensus & Disjoint Sample 8 laws."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import tempfile
from typing import Any

import citation_chain_builder as ccb
import hebrew_ref_resolver as hrr
import nikud_aligner as na
import repair_nikud_and_homographs as rnh
import shard_finalizer as sf
import validate_data as vd
from smlib.catalog import (
    HOLIDAY_XPARSHA_KEYWORDS_HE,
    SECTION_BOUND_TOKENS,
    SECTION_HOME_ENTITIES,
    SECTION_META_BY_ID,
    resolve_section_id,
)
from smlib.citation_graph import clean_complete_angle_phrase, is_clean_angle_label_he
from smlib.citation_matcher import trim_trailing_dangling_anchor_tail
from smlib.citation_scorer import CitationCorpusContext, score_citation
from smlib.hebrew_norm import is_external_header_or_blurb, norm_quotes
from smlib.hebrew_text import strip_diacritics
from smlib.io import utc_now_dt, utc_now_iso
from smlib.nikud_audit import load_declarative_homograph_traps
from smlib.print_parity_apparatus import (
    CuratedParallelSeed,
    _is_off_holiday_xparsha_target,
    _is_off_topic_curated_seed,
)
from smlib.works_registry import get_works_registry


def test_wave8_catalog_68_section_parity_and_holiday_slugs() -> None:
    all_68 = set(SECTION_META_BY_ID.keys())
    assert len(all_68) == 68
    assert set(SECTION_HOME_ENTITIES.keys()) == all_68
    assert set(SECTION_BOUND_TOKENS.keys()) == all_68
    for hol_slug in HOLIDAY_XPARSHA_KEYWORDS_HE:
        assert hol_slug in all_68, f"Holiday keyword key {hol_slug!r} must be a canonical SECTION_META_BY_ID slug"
    assert resolve_section_id("Shavuot") == "shavuot"
    assert resolve_section_id("Rosh Hashanah") == "rosh-hashanah"
    assert resolve_section_id("Shem MiShmuel, Yom Kippur 3:1") == "yom-kippur"
    assert (
        _is_off_holiday_xparsha_target("Shem MiShmuel, Shavuot 2:1", "vayeshev", ["וישב יעקב בארץ מגורי אביו"]) is True
    )
    assert (
        _is_off_holiday_xparsha_target(
            "Shem MiShmuel, Shavuot 2:1",
            "vayeshev",
            ["וכמו שהיה במתן תורה בחג השבועות"],
        )
        is False
    )


def test_wave8_curated_parallel_seed_declarative_required_tokens() -> None:
    seed = CuratedParallelSeed(
        seed_id="test_korach_guard",
        sefaria_ref="Kedushat Levi, Numbers, Korach 1",
        display_ref_he="קדושת לוי, קורח",
        sefer_he="קדושת לוי",
        author_he="רבי לוי יצחק מברדיטשוב",
        intellectual_stream="classic_chassidus",
        stream_label_he="חסידות קלאסית",
        court_id=None,
        reliability="primary",
        source_provider="sefaria",
        source_url="https://www.sefaria.org/Kedushat_Levi,_Numbers,_Korach.1",
        source_license="CC-BY",
        tier="ayen_od",
        relationship_type="complementary_angle",
        rhetorical_stance="yesod_lineage",
        stratum="beshtian_chabad_general",
        scope="segment",
        target_excerpt_he="בעניין מחלוקת קורח ועדתו",
        footnote_he="ביאור עניין מחלוקת קורח.",
        guiding_question_he="",
        one_line_note_he="מחלוקת קורח.",
        trigger_stems_he=("מחלוקת", "קדושה"),
        min_stem_matches=2,
        preferred_sections=("korach", "vayeshev"),
        required_any_tokens=("קורח", "קרח"),
    )
    assert _is_off_topic_curated_seed(seed, "vayeshev", "מחלוקת האחים בקדושה", 2) is True
    assert _is_off_topic_curated_seed(seed, "vayeshev", "כעין מחלוקת קרח בקדושה", 2) is False


def test_wave8_external_header_or_blurb_detector_and_scorer_gate() -> None:
    otz_toc = "תלמוד בבלי - קידושין - תוספות פרק ראשון - האשה נקנית דף ב - א"
    wiki_blurb = "גבורות ה' הוא ספר שכתב המהר\"ל מפראג על יציאת מצרים וחג הפסח. הספר נדפס בקרקוב בשנת ה'שמ\"ב"
    real_quote = "אמר רבי יוחנן משום רבי שמעון בן יוחאי גדול שימושה של תורה יותר מלימודה"

    assert is_external_header_or_blurb(otz_toc, "Otzaria:תוספות על קידושין") is True
    assert is_external_header_or_blurb(wiki_blurb, "Wikisource:גבורות ה' (קטע א׳)") is True
    assert is_external_header_or_blurb(real_quote, "Berakhot 7b:10") is False

    ctx = CitationCorpusContext()
    cit = {
        "citation_id": "cit-stub-1",
        "seg_index": 1,
        "category": "maharal",
        "citation_mode": "paraphrase",
        "sefaria_ref": "Wikisource:גבורות ה'",
        "display_ref_he": "גבורות ה׳",
        "source_provider": "wikisource",
        "source_text_available": True,
        "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": "כמבואר בגבורות ה'"},
        "canonical_excerpt_he": wiki_blurb,
        "verification": {"status": "verified_paraphrase", "method": "deterministic_ngram"},
    }
    con = sqlite3.connect(":memory:")
    scored = score_citation(
        cit,
        "כמבואר בגבורות ה' עניין יציאת מצרים בחיפזון",
        {"maamar_id": "vayeshev-5672-05", "section_id": "vayeshev"},
        ctx,
        sqlite_conn=con,
    )
    assert "NON_QUOTE_EXTERNAL_STUB" in scored["action_flags"]
    assert float(scored["composite_score"]) <= 0.25


def test_wave8_nikud_overrides_consonant_lock_and_sample8_collocations() -> None:
    assert vd.check_nikud_overrides_consonant_lock() == []
    with tempfile.TemporaryDirectory() as td:
        bad_ov = Path(td) / "bad_overrides.json"
        bad_ov.write_text('{"word_overrides": {"הזדווגת": "הִזְדַּוְּגוּת"}}', encoding="utf-8")
        errs = vd.check_nikud_overrides_consonant_lock(bad_ov)
        assert len(errs) == 1 and "consonant drift" in errs[0]
        try:
            na.load_overrides(bad_ov)
            raise AssertionError("Expected ValueError on consonant-drifting override")
        except ValueError as exc:
            assert "Consonant-lock violation" in str(exc)

    traps = dict(load_declarative_homograph_traps())
    assert len(traps) > 0
    import json as _json

    rules_doc = _json.loads((Path(vd.ROOT) / "local_db" / "rabbinic_nikud_rules.json").read_text(encoding="utf-8"))
    rule_ids = {r["rule_id"] for r in rules_doc["rules"]}
    assert {
        "colloc_shemeet_from_the_time_of",
        "colloc_bakashat_rachamim_construct",
        "colloc_higbiham_hiphil",
        "colloc_bekirbah_within_her",
    } <= rule_ids

    cases = [
        (["כיון", "שמעת", "החטא", "נפגם"], 1, "שֶׁמֵּעֵת"),
        (["על", "ידי", "בקשת", "רחמים"], 2, "בַּקָּשַׁת"),
        (["אשר", "הגביהם", "למעלה"], 1, "הִגְבִּיהָם"),
        (["הנמצא", "בקרבה", "תמיד"], 1, "בְּקִרְבָּהּ"),
        (["שאור", "ההוא", "נגנז"], 0, "שֶׁאוֹר"),
    ]
    for raw_words, target_idx, expected in cases:
        choices = list(raw_words)
        tags = ["dicta"] * len(raw_words)
        opts: list[list[str]] = [[] for _ in raw_words]
        rnh.apply_collocation_guardrails(raw_words, opts, choices, tags)
        assert choices[target_idx] == expected, (
            f"Expected {expected!r} on {raw_words}@{target_idx}, got {choices[target_idx]!r}"
        )


def test_wave8_works_registry_supercommentary_anthology_and_sifra_display() -> None:
    reg = get_works_registry()
    assert reg.is_secondary_anthology_ref("Midrash Lekach Tov on Genesis 37:1") is True
    assert reg.is_secondary_anthology_ref("Yalkut Shimoni on Torah 141") is True
    assert reg.is_secondary_anthology_ref("Otzar Midrashim, Chanukah 1") is True
    assert reg.is_secondary_anthology_ref("Bereshit Rabbah 84:1") is False

    assert bool(reg.is_supercommentary_ref("Chidushei HaRadal on Bereshit Rabbah 90:2")) is True
    assert bool(reg.is_supercommentary_ref("Chiddushei HaRadal on Shemot Rabbah 1:1")) is True
    assert bool(reg.is_supercommentary_ref("Perush Maharzu on Bereshit Rabbah 84:1")) is True
    assert reg.lookup_sefaria("Chidushei HaRadal on Bereshit Rabbah 90:2") is not None

    disp = hrr.resolve_hebrew_ref("Sifra, Bechukotai, Chapter 8:10")
    assert disp == "ספרא, פרשת בחוקותי, פרק ח׳:י׳"
    assert hrr.validate_display_ref_completeness("Sifra, Bechukotai, Chapter 8:10", disp) is None
    assert hrr.validate_display_ref_completeness("Sifra, Bechukotai, Chapter 8:10", "ספרא י׳") is not None


def test_wave8_angle_length_right_edge_trim_and_explicit_tanach_locus_rescue() -> None:
    long_grounded = "תפילת משה רבנו בביטול הגזירה על ידי מסירות נפש למען כלל ישראל בדור המדבר"
    cleaned = clean_complete_angle_phrase(long_grounded)
    assert len(cleaned) > 58
    assert is_clean_angle_label_he(cleaned) is True
    assert clean_complete_angle_phrase("בעניין מעלת הצדיקים מצד").endswith("מצד") is False

    raw_seg = "כתוב ויגש אליו יהודה, כך פירשו המפרשים"
    s0 = raw_seg.index("ויגש")
    e0 = raw_seg.index(" פירשו")
    ne = trim_trailing_dangling_anchor_tail(raw_seg, s0, e0, "ויגש אליו יהודה בי אדני")
    assert raw_seg[s0:ne] == "ויגש אליו יהודה"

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
                "Psalms 36:10",
                "https://www.sefaria.org/Psalms.36.10",
                "tanach",
                "כִּי עִמְּךָ מְקוֹר חַיִּים בְּאוֹרְךָ נִרְאֶה אוֹר",
                "תהלים ל״ו:י׳",
                7,
            ),
            (
                "Bereshit Rabbah 90:2",
                "https://www.sefaria.org/Bereshit_Rabbah.90.2",
                "midrash_aggadah",
                "ויקץ פרעה והנה חלום מלמד שראה פתרונו עמו",
                "בראשית רבה צ׳:ב׳",
                8,
            ),
            (
                "Chidushei HaRadal on Bereshit Rabbah 90:2:1",
                "https://www.sefaria.org/Chidushei_HaRadal_on_Bereshit_Rabbah.90.2.1",
                "acharonim_chassidus",
                "והנה חלום מלמד שראה פתרונו עמו עיין שם",
                "חידושי הרד״ל על בראשית רבה צ׳:ב׳:א׳",
                8,
            ),
        ],
    )
    seg_text = 'כמ"ש תהלים ל"ו יוד כי עמך מקור חיים באורך נראה אור, ובמדרש מלמד שראה פתרונו עמו'
    c_sup_txt = "מלמד שראה פתרונו עמו"
    doc: dict[str, Any] = {
        "maamar_id": "miketz-5672-09",
        "section_id": "miketz",
        "segments": [{"seg_index": 1, "source_raw": seg_text}],
        "citations": [
            {
                "citation_id": "cit-radal",
                "seg_index": 1,
                "source_anchor": {
                    "char_start": seg_text.index(c_sup_txt),
                    "char_end": seg_text.index(c_sup_txt) + len(c_sup_txt),
                    "exact_text": c_sup_txt,
                },
                "category": "acharonim_chassidus",
                "citation_mode": "paraphrase",
                "sefaria_ref": "Chidushei HaRadal on Bereshit Rabbah 90:2:1",
                "display_ref_he": "חידושי הרד״ל על בראשית רבה צ׳:ב׳:א׳",
                "canonical_excerpt_he": "והנה חלום מלמד שראה פתרונו עמו עיין שם",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {"status": "verified_paraphrase", "audit_id": "aud-1"},
            }
        ],
    }
    audits: dict[str, dict[str, Any]] = {"aud-1": {"audit_id": "aud-1", "verdict": "accepted_paraphrase"}}
    import source_license_resolver as slr

    lic = slr.SourceLicenseResolver()
    ccb.harvest_uncovered_cue_obligations(doc, cur, audits, lic, scopes=("tanach_quote_cue",))
    refs = {c["sefaria_ref"] for c in doc["citations"]}
    assert "Psalms 36:10" in refs

    ccb.enforce_primary_source_honesty(doc, cur, audits, lic)
    radal_cit = next(c for c in doc["citations"] if c["citation_id"] == "cit-radal")
    assert radal_cit["sefaria_ref"] == "Bereshit Rabbah 90:2"
    qw_list = radal_cit.get("quoted_in_witnesses")
    assert isinstance(qw_list, list) and any(
        isinstance(w, dict) and "Radal" in str(w.get("sefaria_ref") or "") for w in qw_list
    )


def test_wave8_io_utc_helpers_and_shard_finalizer_exports() -> None:
    iso = utc_now_iso()
    dt_obj = utc_now_dt()
    assert iso.endswith(("Z", "+00:00"))
    assert dt_obj.tzinfo is not None
    assert norm_quotes("רש״י ורמב”ן `אמת`") == "רש\"י ורמב\"ן 'אמת'"
    assert strip_diacritics("\u202bוַיֹּאמֶר\u202c") == "ויאמר"
    assert callable(sf.refresh_shard_parallels_hygiene)
    assert callable(sf.sanitize_shard_angle_labels)
    assert callable(sf.complete_short_canonical_excerpts)
    assert callable(sf.heal_parallel_one_line_notes)
