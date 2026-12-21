#!/usr/bin/env python3
"""Unit, schema, Canary-gate, and 68-section scaling tests for Phase 2 pipeline & apparatus."""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest
from unittest import mock

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import cross_year_evolution as cye
import enrich_phase2_apparatus as ep2
import hebrew_ref_resolver as hrr
import validate_data as vd
from smlib.blind import GateError
from smlib.catalog import SECTION_META_BY_ID, classify_stream
from smlib.corpus_commit import (
    build_cross_year_matrix,
    build_graph_topology,
    build_sharded_sources_indexes,
    rebuild_sources_index,
)
from smlib.io import open_sqlite
from smlib.schemas import (
    CITATION_CATEGORIES,
    CorrespondenceCard,
    CorrespondencePair,
    CrossYearMatrixDocument,
    DiyukCheckModel,
    ExpoundingSourceEntry,
)
from smlib.works_registry import get_works_registry

SCHEMA_DIR = ROOT / "schema"


def _make_phase2_shards() -> dict[str, dict[str, Any]]:
    raw_v = (
        "וישב יעקב בארץ מגורי אביו, והנה משל למלך שבנה ארמון מלכותי ונעלם אורו בגלות. "
        "והנמשל כי אור החנוכה מאיר בתוך החושך, ונר מצוה ותורה אור מכלל דברי קדושת הלב."
    )
    raw_c1 = (
        "מאי חנוכה, ויש להבין ענין פך השמן ותפילת על הנסים, שגברו החשמונאים על מלכות יוון. "
        "ובמדרש בראשית רבה ביאר שהאור הגנוז נמשך בימי החנוכה."
    )
    raw_c2 = (
        "במה שביארנו לעיל בענין אור החנוכה ונר מצוה ותורה אור, והנה בשנות המלחמה יש לחזק הדביקות. "
        "וכמבואר ברש״י על בראשית וישב בארץ מגורי אביו."
    )
    raw_m = (
        "ויהי מקץ שנתים ימים, ויוסף הצדיק במצרים מאיר מתוך החושך כענין נס פך השמן בחנוכה. "
        "והנה תורת ה' תמימה משיבת נפש מאירה לעם ישראל בגלות."
    )
    return {
        "vayeshev-5671-01": {
            "schema_version": "1.0.0",
            "maamar_id": "vayeshev-5671-01",
            "volume_id": "bereishis",
            "section_id": "vayeshev",
            "sequence_in_year": 1,
            "year": {
                "hebrew": 'תרע"א',
                "numeric": 5671,
                "historical_era": "pre_wwi_sochatchov",
                "era_label_he": 'לפני מלה"ע א׳ – סוכטשוב (תר"ע–תרע"ד)',
            },
            "occasion": {"tags": ["shabbat"], "label_he": "פרשת וישב"},
            "title": {"header_he": "וישב יעקב ושלוות הצדיקים", "dibur_hamatchil_he": "וישב יעקב"},
            "provenance": {
                "sefaria_ref": "Shem MiShmuel, Vayeshev 1",
                "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Vayeshev.1",
                "source_version_title": "Piotrkow",
            },
            "mavo": {
                "summary_he": "ביאור ענין ישיבת יעקב בשלווה ומשל המלך.",
                "opening_anchor": {
                    "display_ref_he": "בראשית ל״ז:א׳",
                    "sefaria_ref": "Genesis 37:1",
                    "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                    "focus_quote_he": "וישב יעקב בארץ מגורי אביו",
                },
                "kushyos": [
                    {
                        "kushya_id": "k1",
                        "label_he": "שלוות יעקב",
                        "question_he": "מדוע קפץ עליו רוגזו של יוסף כשביקש לישב בשלווה?",
                        "raised_in_seg": 1,
                        "resolved_in_segs": [1],
                    }
                ],
                "core_yesod": {
                    "statement_he": "עבודת הצדיק בעולם הזה היא בירור מתוך יגיעה.",
                    "intellectual_roots": ["בראשית רבה"],
                    "halacha_to_chassidus_bridge": {
                        "halachic_topic_he": "הדלקת נר חנוכה משקיעת החמה",
                        "source_ref_he": "שבת כ״א ע״ב",
                        "sefaria_ref": "Shabbat 21b:6",
                        "conceptual_translation_he": "הארת הקדושה דווקא בזמן החושך והגלות.",
                    },
                },
                "avodah_takeaway_he": "להתמיד בעבודה וביגיעה ולא לבקש מנוחה מוקדמת.",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "sefaria_segment_ref": "Shem MiShmuel, Vayeshev 1:1",
                    "discourse_role": "mashal",
                    "source_raw": raw_v,
                    "source_nikud": raw_v,
                    "rashei_tevos": [],
                    "step_he": "משל למלך שבנה ארמון והנמשל באור החנוכה",
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-v-1",
                    "seg_index": 1,
                    "source_anchor": {
                        "char_start": 0,
                        "char_end": len("וישב יעקב בארץ מגורי אביו"),
                        "exact_text": "וישב יעקב בארץ מגורי אביו",
                    },
                    "category": "tanach",
                    "citation_mode": "direct_quote",
                    "usage_role": "opening_catalyst",
                    "display_ref_he": "בראשית ל״ז:א׳",
                    "sefaria_ref": "Genesis 37:1",
                    "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                    "canonical_excerpt_he": "וישב יעקב בארץ מגורי אביו בארץ כנען",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": 0.99,
                        "audit_id": "aud-cit-v-1",
                    },
                },
                {
                    "citation_id": "cit-v-rashi",
                    "seg_index": 1,
                    "source_anchor": {
                        "char_start": 0,
                        "char_end": 10,
                        "exact_text": "וישב יעקב ",
                    },
                    "category": "rishonim",
                    "citation_mode": "paraphrase",
                    "usage_role": "kushya_target",
                    "display_ref_he": 'רש"י בראשית ל״ז:ב׳',
                    "sefaria_ref": "Rashi on Genesis 37:2:1",
                    "sefaria_url": "https://www.sefaria.org/Rashi_on_Genesis.37.2.1",
                    "canonical_excerpt_he": "ביקש יעקב לישב בשלוה קפץ עליו רוגזו של יוסף",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "verification": {
                        "status": "verified_paraphrase",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.92,
                        "audit_id": "aud-cit-v-rashi",
                    },
                },
            ],
            "parallels": [],
            "theme_memberships": [],
        },
        "chanukah-5672-01": {
            "schema_version": "1.0.0",
            "maamar_id": "chanukah-5672-01",
            "volume_id": "moadim",
            "section_id": "chanukah",
            "sequence_in_year": 1,
            "year": {
                "hebrew": 'תרע"ב',
                "numeric": 5672,
                "historical_era": "pre_wwi_sochatchov",
                "era_label_he": 'לפני מלה"ע א׳ – סוכטשוב (תר"ע–תרע"ד)',
            },
            "occasion": {"tags": ["chanukah"], "label_he": "חנוכה"},
            "title": {"header_he": "נס פך השמן ועל הנסים", "dibur_hamatchil_he": "מאי חנוכה"},
            "provenance": {
                "sefaria_ref": "Shem MiShmuel, Chanukah 1",
                "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Chanukah.1",
                "source_version_title": "Piotrkow",
            },
            "mavo": {
                "summary_he": "ביאור ענין פך השמן ותפילת על הנסים בחנוכה.",
                "opening_anchor": {
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "focus_quote_he": "מאי חנוכה",
                },
                "kushyos": [
                    {
                        "kushya_id": "k1",
                        "label_he": "נס פך השמן",
                        "question_he": "מדוע הוצרכו לנס פך השמן?",
                        "raised_in_seg": 1,
                        "resolved_in_segs": [1],
                    }
                ],
                "core_yesod": {
                    "statement_he": "אור החנוכה מתגלה מתוך מסירות נפש של החשמונאים.",
                    "intellectual_roots": ["שבת כ״א ע״ב"],
                },
                "avodah_takeaway_he": "להדליק אור פנימי גם בשעת חושך.",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:1",
                    "discourse_role": "kushya",
                    "source_raw": raw_c1,
                    "source_nikud": raw_c1,
                    "rashei_tevos": [],
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-c1-lit",
                    "seg_index": 1,
                    "source_anchor": {
                        "char_start": raw_c1.index("תפילת על הנסים"),
                        "char_end": raw_c1.index("תפילת על הנסים") + len("תפילת על הנסים"),
                        "exact_text": "תפילת על הנסים",
                    },
                    "category": "liturgy",
                    "citation_mode": "explicit_locus",
                    "usage_role": "proof_text",
                    "display_ref_he": "תפילת על הנסים לחנוכה",
                    "sefaria_ref": "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving",
                    "sefaria_url": "https://www.sefaria.org/Siddur_Ashkenaz,_Weekday,_Shacharit,_Amidah,_Thanksgiving",
                    "canonical_excerpt_he": "על הנסים ועל הפורקן ועל הגבורות",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": 0.98,
                        "audit_id": "aud-cit-c1-lit",
                    },
                },
                {
                    "citation_id": "cit-c1-mid",
                    "seg_index": 1,
                    "source_anchor": {
                        "char_start": raw_c1.index("האור הגנוז נמשך בימי החנוכה"),
                        "char_end": raw_c1.index("האור הגנוז נמשך בימי החנוכה") + len("האור הגנוז נמשך בימי החנוכה"),
                        "exact_text": "האור הגנוז נמשך בימי החנוכה",
                    },
                    "category": "midrash_aggadah",
                    "citation_mode": "paraphrase",
                    "usage_role": "kushya_target",
                    "display_ref_he": "בראשית רבה ג׳:ו׳",
                    "sefaria_ref": "Bereshit Rabbah 3:6",
                    "sefaria_url": "https://www.sefaria.org/Bereshit_Rabbah.3.6",
                    "canonical_excerpt_he": "אור שברא הקדוש ברוך הוא ביום ראשון גנזו לצדיקים לעתיד לבוא",
                    "diyuk_check": {
                        "has_verbal_diyuk": True,
                        "diyuk_phrase_he": "האור הגנוז",
                        "diyuk_phrase_in_sefaria": False,
                    },
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "verification": {
                        "status": "verified_paraphrase",
                        "method": "context_free_verifier_agent",
                        "confidence": 0.9,
                        "audit_id": "aud-cit-c1-mid",
                    },
                },
            ],
            "parallels": [],
            "theme_memberships": [],
        },
        "chanukah-5676-01": {
            "schema_version": "1.0.0",
            "maamar_id": "chanukah-5676-01",
            "volume_id": "moadim",
            "section_id": "chanukah",
            "sequence_in_year": 1,
            "year": {
                "hebrew": 'תרע"ו',
                "numeric": 5676,
                "historical_era": "wwi_refugee_lodz",
                "era_label_he": 'שנות המלחמה והגלות ללודז׳ (תרע"ה–תרע"ח)',
            },
            "occasion": {"tags": ["chanukah"], "label_he": "חנוכה"},
            "title": {"header_he": "חיזוק הדביקות בשנות המלחמה", "dibur_hamatchil_he": "מאי חנוכה"},
            "provenance": {
                "sefaria_ref": "Shem MiShmuel, Chanukah 5",
                "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Chanukah.5",
                "source_version_title": "Piotrkow",
            },
            "mavo": {
                "summary_he": "דגש מחודש בשנות המלחמה על התגברות אור החנוכה.",
                "opening_anchor": {
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "focus_quote_he": "מאי חנוכה",
                },
                "kushyos": [],
                "core_yesod": {
                    "statement_he": "בשעת צרה ומלחמה מתגלה נקודה פנימית שאינה נטמאת.",
                    "intellectual_roots": ["שבת כ״א ע״ב"],
                },
                "avodah_takeaway_he": "לחזק את האמונה והבטחון בתקופת גלות.",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "sefaria_segment_ref": "Shem MiShmuel, Chanukah 5:1",
                    "discourse_role": "yesod",
                    "source_raw": raw_c2,
                    "source_nikud": raw_c2,
                    "rashei_tevos": [],
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-c2-shab",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 12, "exact_text": raw_c2[:12]},
                    "category": "bavli",
                    "citation_mode": "explicit_locus",
                    "usage_role": "opening_catalyst",
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "canonical_excerpt_he": "מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": 0.99,
                        "audit_id": "aud-cit-c2-shab",
                    },
                },
            ],
            "self_refs": [
                {
                    "self_ref_id": "sref-c2-c1",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 12, "exact_text": raw_c2[:12]},
                    "cue_kind": "prev_year",
                    "target_unit_ref": "Shem MiShmuel, Chanukah 1",
                    "target_maamar_id": "chanukah-5672-01",
                    "display_ref_he": 'שם משמואל, חנוכה תרע"ב',
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Chanukah.1",
                    "target_excerpt_he": "מאי חנוכה, ויש להבין ענין פך השמן",
                    "resolution_method": "blind_verified",
                    "confidence": 0.95,
                }
            ],
            "parallels": [],
            "theme_memberships": [],
        },
        "miketz-5680-01": {
            "schema_version": "1.0.0",
            "maamar_id": "miketz-5680-01",
            "volume_id": "bereishis",
            "section_id": "miketz",
            "sequence_in_year": 1,
            "year": {
                "hebrew": 'תר"פ',
                "numeric": 5680,
                "historical_era": "post_wwi_poland_otwock",
                "era_label_he": 'לאחר המלחמה – פולין ואוטבוצק (תרע"ט–תרפ"ו)',
            },
            "occasion": {"tags": ["shabbat", "chanukah"], "label_he": "פרשת מקץ"},
            "title": {"header_he": "אור יוסף הצדיק בחנוכה", "dibur_hamatchil_he": "ויהי מקץ"},
            "provenance": {
                "sefaria_ref": "Shem MiShmuel, Miketz 1",
                "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Miketz.1",
                "source_version_title": "Piotrkow",
            },
            "mavo": {
                "summary_he": "קשר פרשת מקץ ויוסף הצדיק לאור החנוכה.",
                "opening_anchor": {
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "focus_quote_he": "מאי חנוכה",
                },
                "kushyos": [],
                "core_yesod": {
                    "statement_he": "יוסף הצדיק מאיר מתוך החושך כמו נר חנוכה.",
                    "intellectual_roots": ["שבת כ״א ע״ב"],
                },
                "avodah_takeaway_he": "לשמור על אור התורה בכל מצב.",
            },
            "segments": [
                {
                    "seg_index": 1,
                    "sefaria_segment_ref": "Shem MiShmuel, Miketz 1:1",
                    "discourse_role": "yesod",
                    "source_raw": raw_m,
                    "source_nikud": raw_m,
                    "rashei_tevos": [],
                }
            ],
            "citations": [
                {
                    "citation_id": "cit-m-shab",
                    "seg_index": 1,
                    "source_anchor": {"char_start": 0, "char_end": 16, "exact_text": raw_m[:16]},
                    "category": "bavli",
                    "citation_mode": "explicit_locus",
                    "usage_role": "opening_catalyst",
                    "display_ref_he": "שבת כ״א ע״ב:ו׳",
                    "sefaria_ref": "Shabbat 21b:6",
                    "sefaria_url": "https://www.sefaria.org/Shabbat.21b.6",
                    "canonical_excerpt_he": "מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_ngram",
                        "confidence": 0.99,
                        "audit_id": "aud-cit-m-shab",
                    },
                }
            ],
            "parallels": [],
            "theme_memberships": [],
        },
    }


class TestPhase2SchemasAndLiturgy(unittest.TestCase):
    def test_liturgy_taxonomy_works_registry_and_sharded_sources(self) -> None:
        self.assertIn("liturgy", CITATION_CATEGORIES)
        reg = get_works_registry()
        self.assertIn("liturgy", reg.corpora)
        self.assertEqual(reg.corpora["liturgy"].title_he, "סידור ופיוט")
        self.assertEqual(reg.normalize_citation_category("piyyut"), "liturgy")
        self.assertEqual(reg.normalize_corpus_id("selichos"), "liturgy")

        for ref_s in (
            "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving",
            "Machzor Rosh Hashanah 1:1",
            "Pesach Haggadah, Maggid 1",
            "Selichot 1",
            "Kinot 1",
            "Zemirot 1",
            "Maoz Tzur",
            "Yotzrot 1",
        ):
            self.assertEqual(hrr.citation_category_for_ref(ref_s), "liturgy", msg=f"Ref failed liturgy check: {ref_s}")
            w_ent = reg.lookup_sefaria(ref_s)
            self.assertIsNotNone(w_ent, msg=f"Missing works_registry match for {ref_s}")
            if w_ent is not None:
                self.assertFalse(w_ent.is_post_1926_or_copyrighted(cutoff_year=1932))

        self.assertEqual(classify_stream("Selichot 1", category="liturgy")[4], "liturgy")

        shards = _make_phase2_shards()
        sources_doc = rebuild_sources_index(shards)
        s_manifest, cat_shards = build_sharded_sources_indexes(sources_doc)
        self.assertIn("liturgy", cat_shards)
        self.assertIn("liturgy", {c.corpus_id for c in s_manifest.corpora})

        src_schema = vd.load_json(SCHEMA_DIR / "source-index.schema.json")
        sman_schema = vd.load_json(SCHEMA_DIR / "sources-manifest.schema.json")
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(cat_shards["liturgy"], src_schema, src_schema, "sources(liturgy)", errs)
        vd.validate_against_schema(
            s_manifest.model_dump(mode="json", exclude_none=True), sman_schema, sman_schema, "sources_manifest", errs
        )
        self.assertEqual(errs.errors, [])

    def test_maamar_schema_extensions_and_strict_pydantic_models(self) -> None:
        exp = ExpoundingSourceEntry(
            sefaria_ref="Yefeh Toar on Bereshit Rabbah 3:6",
            display_he="יפה תואר על בראשית רבה ג׳:ו׳",
            relationship_tier="primary_expounder",
            angle_label_he="האור הגנוז בחנוכה",
            one_line_note_he="מרחיב בביאור האור הגנוז.",
            excerpt_he="אור שברא הקב״ה ביום ראשון",
            stance="expands",
            supercommentary_of="Midrash Rabbah",
            stance_note_he="מרחיב את שיטת המדרש",
            disputed_phrase_he="גנזו לצדיקים",
        )
        diyuk = DiyukCheckModel(
            has_verbal_diyuk=True,
            diyuk_phrase_he="האור הגנוז",
            diyuk_phrase_in_sefaria=False,
            girsa_variant_kind="intentional_reframe",
            girsa_variant_note_he="הרב משלב לשון המדרש בכוונה לדרוש.",
        )
        card = CorrespondenceCard(
            kind="halacha_chassidus",
            title_he="מהלכה לחסידות: נר חנוכה",
            verified_by="blind_mashgiach",
            pairs=(
                CorrespondencePair(
                    source_he="הדלקה משקיעת החמה",
                    target_he="הארה בתוך החושך",
                    seg_index=1,
                    anchor_text_he="שבת כ״א ע״ב",
                ),
            ),
        )
        with self.assertRaises(ValidationError):
            CorrespondencePair.model_validate({"source_he": "א", "target_he": "ב", "seg_index": 1, "extra_bad": True})

        shard = _make_phase2_shards()["chanukah-5672-01"]
        shard["citations"][1]["expounding_sources"] = [exp.model_dump(mode="json", exclude_none=True)]
        shard["citations"][1]["diyuk_check"] = diyuk.model_dump(mode="json", exclude_none=True)
        shard["correspondences"] = [card.model_dump(mode="json", exclude_none=True)]
        shard["segments"][0]["correspondences"] = [card.model_dump(mode="json", exclude_none=True)]

        m_schema = vd.load_json(SCHEMA_DIR / "maamar.schema.json")
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(shard, m_schema, m_schema, "maamar", errs)
        self.assertEqual(errs.errors, [])


class TestCrossYearEvolutionAndCanaryGate(unittest.TestCase):
    def test_deterministic_matrix_calendar_bridges_and_topology_edges(self) -> None:
        shards = _make_phase2_shards()
        matrix = build_cross_year_matrix(shards)
        payload = matrix.model_dump(mode="json", exclude_none=True)

        cy_schema = vd.load_json(SCHEMA_DIR / "cross-year-matrix.schema.json")
        errs = vd.ValidationErrorList()
        vd.validate_against_schema(payload, cy_schema, cy_schema, "cross_year_matrix", errs)
        self.assertEqual(errs.errors, [])
        CrossYearMatrixDocument.model_validate(payload)

        self.assertGreaterEqual(matrix.stats.group_count, 1)
        self.assertGreaterEqual(matrix.stats.calendar_bridge_count, 1)
        self.assertIn("chanukah-5672-01", matrix.maamar_to_groups)
        self.assertIn("miketz-5680-01", matrix.maamar_to_groups)

        # Verify explicit self_ref edge is preserved inside the Shabbat 21b:6 cross-year group
        all_edges = [e for g in matrix.groups for r in g.rows for e in r.evolution_edges]
        self.assertTrue(any(e.relation == "self_ref" and e.provenance == "explicit_self_ref" for e in all_edges))
        self.assertTrue(any(e.relation == "calendar_bridge" for e in all_edges))

        # Verify topology incorporates cross_year_evolution & calendar_bridge edges cleanly
        topo = build_graph_topology(shards, cross_year_matrix=matrix)
        edge_kinds = {e.kind for e in topo.edges}
        self.assertTrue(bool(edge_kinds & {"cross_year_evolution", "calendar_bridge"}))

    def test_cross_year_blind_prepare_apply_and_canary_rejection(self) -> None:
        shards = _make_phase2_shards()
        with (
            tempfile.TemporaryDirectory() as td,
            mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(Path(td) / "issues.jsonl")}),
        ):
            rdir = Path(td) / "run_cy"
            prep = cye.prepare_cross_year_blind_batches(shards, run_dir=rdir)
            self.assertGreaterEqual(prep["real_candidates"], 1)
            self.assertGreaterEqual(prep["decoys_injected"], 1)
            self.assertGreaterEqual(prep["batches_written"], 1)

            blind_dir = rdir / "cross_year_blind"
            for bp in sorted(blind_dir.glob("cybatch_*.json")):
                self.assertLess(bp.stat().st_size, 46_080)

            key_doc = json.loads((blind_dir / "cy_blind_key.json").read_text(encoding="utf-8"))
            entries = key_doc["entries"]
            self.assertEqual(prep["decoys_injected"], sum(1 for e in entries if e["is_canary"]))
            self.assertLess(prep["decoys_injected"], 100)
            verdicts_dir = blind_dir / "verdicts"
            verdicts_dir.mkdir(parents=True, exist_ok=True)

            # 1. Poison a Canary decoy -> enforce_canary_gate MUST reject with GateError!
            poisoned = [
                {
                    "blind_id": e["blind_id"],
                    "accepted": True,
                    "relation": "shifts_wartime_emphasis",
                    "confidence": 0.9,
                    "note_he": "דגש מלחמתי",
                }
                for e in entries
            ]
            (verdicts_dir / "cyverdict_01.json").write_text(json.dumps(poisoned, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(GateError):
                cye.apply_cross_year_blind_verdicts(shards, run_dir=rdir, matrix_out_path=Path(td) / "out.json")

            # 2. Clean verdicts (0% decoy false-accepts) -> passes & persists verified edges
            clean = [
                {
                    "blind_id": e["blind_id"],
                    "accepted": not e["is_canary"],
                    "relation": "unrelated" if e["is_canary"] else "shifts_wartime_emphasis",
                    "confidence": 0.1 if e["is_canary"] else 0.92,
                    "note_he": "" if e["is_canary"] else "מעבר לדגש מלחמתי",
                }
                for e in entries
            ]
            (verdicts_dir / "cyverdict_01.json").write_text(json.dumps(clean, ensure_ascii=False), encoding="utf-8")
            out_matrix_p = Path(td) / "cross_year_matrix.json"
            res = cye.apply_cross_year_blind_verdicts(shards, run_dir=rdir, matrix_out_path=out_matrix_p)
            self.assertEqual(res["canary_false_accepts"], 0)
            self.assertGreaterEqual(res["verified_edges_applied"], 1)
            self.assertTrue(out_matrix_p.is_file())

    def test_68_section_topology_with_cross_year_edges_under_350kb_gzipped(self) -> None:
        all_section_ids = sorted(SECTION_META_BY_ID.keys())
        self.assertEqual(len(all_section_ids), 68)
        recurring_refs = [
            (f"Genesis {(i % 50) + 1}:{(i // 50) + 1}", f"בראשית {(i % 50) + 1}:{(i // 50) + 1}") for i in range(450)
        ]
        synthetic_shards: dict[str, dict[str, Any]] = {}
        for s_idx, sec_id in enumerate(all_section_ids):
            for m_num in range(21):
                yr_num = 5670 + (m_num % 17)
                mid = f"{sec_id}-{yr_num}-{(m_num // 17) + 1:02d}-{m_num:02d}"
                oa_ref, oa_disp = recurring_refs[(s_idx * 5 + (m_num % 3)) % len(recurring_refs)]
                synthetic_shards[mid] = {
                    "maamar_id": mid,
                    "section_id": sec_id,
                    "sequence_in_year": m_num + 1,
                    "year": {"hebrew": 'תרע"א', "numeric": yr_num},
                    "title": {"header_he": f"מאמר {sec_id} {m_num + 1}"},
                    "mavo": {"opening_anchor": {"sefaria_ref": oa_ref, "display_ref_he": oa_disp}},
                    "segments": [{"seg_index": 1, "discourse_role": "kushya", "source_raw": "א"}],
                    "citations": [
                        {
                            "citation_id": f"cit-{mid}-0",
                            "seg_index": 1,
                            "category": "tanach",
                            "citation_mode": "direct_quote",
                            "usage_role": "opening_catalyst",
                            "sefaria_ref": oa_ref,
                            "display_ref_he": oa_disp,
                            "quote_spans": [[0, 6]],
                            "source_text_available": True,
                            "source_provider": "sefaria",
                            "verification": {"status": "verified_exact"},
                        }
                    ],
                    "parallels": [],
                }
        cy_mat = build_cross_year_matrix(synthetic_shards)
        topo = build_graph_topology(synthetic_shards, cross_year_matrix=cy_mat)
        self.assertGreater(topo.stats.edge_counts_by_kind.get("cross_year_evolution", 0), 0)
        payload = topo.model_dump(mode="json", exclude_none=True)
        gz = gzip.compress(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
        self.assertLess(len(gz), 350 * 1024, msg=f"68-section topology gz={len(gz)} >= 358,400")


class TestPhase2ApparatusEnrichment(unittest.TestCase):
    def test_girsa_word_diff_deterministic_classifier(self) -> None:
        exact = ep2.compute_girsa_word_diff(
            "וישב יעקב בארץ מגורי אביו",
            "וַיֵּשֶׁב יַעֲקֹב בְּאֶרֶץ מְגוּרֵי אָבִיו בְּאֶרֶץ כְּנָעַן",
        )
        self.assertEqual(exact.heuristic_kind, "exact_match")
        self.assertGreaterEqual(exact.token_similarity, 0.99)

        alt = ep2.compute_girsa_word_diff(
            "ביקש יעקב לישב בשלוה מיד קפץ עליו רוגז יוסף",
            "ביקש יעקב לישב בשלוה תכף קפץ עליו רוגז יוסף",
        )
        self.assertEqual(alt.heuristic_kind, "alternative_girsa")
        self.assertEqual(len(alt.substituted_pairs), 1)

        reframe = ep2.compute_girsa_word_diff(
            "האור הגנוז נמשך בימי החנוכה",
            "אור שברא הקדוש ברוך הוא גנזו לצדיקים",
            has_verbal_diyuk=True,
        )
        self.assertEqual(reframe.heuristic_kind, "intentional_reframe")

        para = ep2.compute_girsa_word_diff(
            "שני צדיקים הלכו בדרך ארוכה ומצאו שלום רב",
            "וילך יצחק אל אבימלך מלך פלשתים גררה",
        )
        self.assertEqual(para.heuristic_kind, "memory_paraphrase")

    def test_expounders2_allusions_correspondences_prepare_and_canary_apply(self) -> None:
        shards = _make_phase2_shards()
        with (
            tempfile.TemporaryDirectory() as td,
            mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(Path(td) / "issues.jsonl")}),
        ):
            tdir = Path(td)
            db_p = tdir / "mini_sefaria.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments ("
                    "sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, "
                    "category TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                con.executemany(
                    "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (
                            "Yefeh Toar on Bereshit Rabbah 3:6:1",
                            "יפה תואר על בראשית רבה",
                            "פירש יפה תואר כי האור הגנוז מתגלה לצדיקים בימי החנוכה ובשמחת התורה.",
                            "midrash_aggadah",
                            "פירש יפה תואר כי האור הגנוז מתגלה לצדיקים בימי החנוכה ובשמחת התורה",
                            "יפה תואר על בראשית רבה ג:ו",
                        ),
                        (
                            "Gur Aryeh on Genesis 37:2:1",
                            "גור אריה על רש״י",
                            "ביאור גור אריה על דברי רש״י ביקש יעקב לישב בשלווה.",
                            "maharal",
                            "ביאור גור אריה על דברי רשי ביקש יעקב לישב בשלווה",
                            "גור אריה בראשית לז:ב",
                        ),
                        (
                            "Psalms 19:8",
                            "תהלים",
                            "תורת יהוה תמימה משיבת נפש עדות יהוה נאמנה מחכימת פתי פקודי יהוה ישרים משמחי לב מצות יהוה ברה מאירת עינים",
                            "tanach",
                            "תורת יהוה תמימה משיבת נפש עדות יהוה נאמנה מחכימת פתי פקודי יהוה ישרים משמחי לב מצות יהוה ברה מאירת עינים",
                            "תהלים יט:ח",
                        ),
                        (
                            "Proverbs 6:23",
                            "משלי",
                            "כי נר מצוה ותורה אור ודרך חיים תוכחות מוסר לשמרך מאשת רע מחלקת לשון נכריה אל תחמד יפיה בלבבך",
                            "tanach",
                            "כי נר מצוה ותורה אור ודרך חיים תוכחות מוסר לשמרך מאשת רע מחלקת לשון נכריה אל תחמד יפיה בלבבך",
                            "משלי ו:כג",
                        ),
                    ],
                )
                con.commit()

            # Write shards to temp directory so apply mutates isolated copies only
            shard_map: dict[str, tuple[Path, dict[str, Any]]] = {}
            for mid, doc in shards.items():
                sp = tdir / "maamarim" / doc["section_id"] / f"{mid}.json"
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
                shard_map[mid] = (sp, doc)

            run_dir = tdir / "run_p2"
            idf_map = {
                "תורת": 4.2,
                "תמימה": 6.5,
                "משיבת": 6.8,
                "נפש": 3.5,
                "מצוה": 4.0,
                "ותורה": 4.5,
                "אור": 3.5,
            }
            with open_sqlite(db_p, readonly=True) as con:
                prep_rep = ep2.prepare_phase2_blind_batches(
                    {m: d for m, (_p, d) in shard_map.items()},
                    run_dir=run_dir,
                    sqlite_cur=con.cursor(),
                    idf_weights=idf_map,
                )
            by_task = {t.task: t for t in prep_rep.tasks}
            self.assertGreaterEqual(by_task["expounders2"].candidates_found, 2)
            self.assertLess(by_task["expounders2"].decoys_injected, 50)
            self.assertGreaterEqual(by_task["girsa_diff"].candidates_found, 1)
            self.assertGreaterEqual(by_task["scite_allusions"].candidates_found, 1)
            self.assertGreaterEqual(by_task["correspondences"].candidates_found, 2)

            # Verify Stage-1 & Stage-2 expounder batches emitted and strictly < 46,080 bytes
            exp_dir = run_dir / "phase2_apparatus" / "expounders2"
            self.assertTrue((exp_dir / "exp2_s1_batch_01.json").is_file())
            self.assertTrue((exp_dir / "exp2_s2_batch_01.json").is_file())
            self.assertLess((exp_dir / "exp2_s2_batch_01.json").stat().st_size, 46_080)

            # Test Canary gate failure on expounders2 when decoy is falsely accepted
            exp_key = json.loads((exp_dir / "blind_key.json").read_text(encoding="utf-8"))
            v_exp_dir = exp_dir / "verdicts"
            v_exp_dir.mkdir(parents=True, exist_ok=True)
            (v_exp_dir / "exp2_verdict_01.json").write_text(
                json.dumps(
                    [
                        {
                            "blind_id": e["blind_id"],
                            "accepted": True,
                            "stance": "disagrees",
                            "stance_note_he": "מחלוקת",
                            "confidence": 0.9,
                        }
                        for e in exp_key["entries"]
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with self.assertRaises(GateError):
                ep2.apply_phase2_blind_verdicts(shard_map, run_dir=run_dir, tasks=("expounders2",))
            (v_exp_dir / "exp2_verdict_01.json").unlink()

            # Now write clean verdicts across ALL 4 tasks (0% decoy false-accepts) and verify schema compliance
            for task in ep2.ALL_TASKS:
                t_dir = run_dir / "phase2_apparatus" / task
                k_doc = json.loads((t_dir / "blind_key.json").read_text(encoding="utf-8"))
                v_dir = t_dir / "verdicts"
                v_dir.mkdir(parents=True, exist_ok=True)
                v_rows: list[dict[str, Any]] = []
                for e in k_doc["entries"]:
                    acc = not e["is_canary"]
                    if task == "expounders2":
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "stance": "expands" if acc else "parallel_reading",
                                "supercommentary_of": e.get("supercommentary_of", ""),
                                "stance_note_he": "מרחיב בביאור המקור" if acc else "",
                                "angle_label_he": "ביאור האור" if acc else "",
                                "one_line_note_he": "מפרש על המקור" if acc else "",
                                "confidence": 0.91 if acc else 0.1,
                            }
                        )
                    elif task == "girsa_diff":
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "girsa_variant_kind": "intentional_reframe" if acc else "memory_paraphrase",
                                "girsa_variant_note_he": "שינוי לשון מכוון" if acc else "",
                                "confidence": 0.9 if acc else 0.1,
                            }
                        )
                    elif task == "scite_allusions":
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "sefaria_ref": e.get("candidate_ref", ""),
                                "matched_shingle_he": e.get("matched_shingle_he", ""),
                                "confidence": 0.88 if acc else 0.1,
                            }
                        )
                    elif task == "correspondences":
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "kind": e.get("correspondence_kind") or "halacha_chassidus",
                                "title_he": e.get("correspondence_title_he") or "הקבלה",
                                "confidence": 0.92 if acc else 0.1,
                            }
                        )
                (v_dir / f"{task}_verdict_01.json").write_text(json.dumps(v_rows, ensure_ascii=False), encoding="utf-8")

            # Verify dry_run=True leaves audits_tmp untouched
            audits_tmp = tdir / "audits"
            audits_tmp.mkdir(parents=True, exist_ok=True)
            (audits_tmp / "index.json").write_text(
                json.dumps({"schema_version": "1.0.0", "total_audits": 0, "shards": {}, "files": []}, indent=2),
                encoding="utf-8",
            )
            ep2.apply_phase2_blind_verdicts(
                shard_map,
                run_dir=run_dir,
                sqlite_path=db_p,
                audits_dir=audits_tmp,
                dry_run=True,
            )
            self.assertEqual(list(audits_tmp.glob("*.json")), [audits_tmp / "index.json"])

            apply_rep = ep2.apply_phase2_blind_verdicts(
                shard_map,
                run_dir=run_dir,
                sqlite_path=db_p,
                audits_dir=audits_tmp,
            )
            applied_by_task = {t.task: t for t in apply_rep.tasks}
            self.assertGreaterEqual(applied_by_task["expounders2"].accepted_applied, 2)
            self.assertGreaterEqual(applied_by_task["girsa_diff"].accepted_applied, 1)
            self.assertGreaterEqual(applied_by_task["scite_allusions"].accepted_applied, 1)
            self.assertGreaterEqual(applied_by_task["correspondences"].accepted_applied, 2)

            # Validate every mutated shard against strict maamar.schema.json and verify
            # newly applied scite_allusions citations received quote_spans, accuracy_scores,
            # non-empty source_license, and matching schema-valid aud-cit-allusion-* audit records!
            m_schema = vd.load_json(SCHEMA_DIR / "maamar.schema.json")
            a_schema = vd.load_json(SCHEMA_DIR / "verification-audit.schema.json")
            allusion_cits_checked = 0
            allusion_aud_ids: set[str] = set()
            for mid, (sp, _doc) in shard_map.items():
                disk_doc = json.loads(sp.read_text(encoding="utf-8"))
                errs = vd.ValidationErrorList()
                vd.validate_against_schema(disk_doc, m_schema, m_schema, f"shard({mid})", errs)
                self.assertEqual(errs.errors, [], msg=f"Schema errors on enriched {mid}: {errs.errors}")
                for cit in disk_doc.get("citations") or []:
                    if str(cit.get("citation_id", "")).startswith("cit-allusion-"):
                        allusion_cits_checked += 1
                        ver = cit.get("verification") or {}
                        self.assertIn("accuracy_scores", ver)
                        self.assertIsInstance(cit.get("quote_spans"), list)
                        self.assertTrue((cit.get("source_license") or "").strip())
                        allusion_aud_ids.add(str(ver.get("audit_id") or ""))
            self.assertGreaterEqual(allusion_cits_checked, 1)
            from smlib.audits_store import load_audits_doc

            idx_after = json.loads((audits_tmp / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(idx_after["total_audits"], len(allusion_aud_ids))
            self.assertGreaterEqual(len(idx_after["files"]), 1)
            loaded_auds = load_audits_doc(audits_tmp)
            emitted_aud_ids = {str(row.get("audit_id") or "") for row in loaded_auds["audits"]}
            self.assertTrue(allusion_aud_ids.issubset(emitted_aud_ids))
            for sec_f in audits_tmp.glob("*.json"):
                if sec_f.name == "index.json":
                    continue
                sec_doc = json.loads(sec_f.read_text(encoding="utf-8"))
                a_errs = vd.ValidationErrorList()
                vd.validate_against_schema(sec_doc, a_schema, a_schema, f"audit({sec_f.name})", a_errs)
                self.assertEqual(a_errs.errors, [], msg=f"Audit schema errors on {sec_f.name}: {a_errs.errors}")
            # Idempotent re-run must keep exact audit count and zero duplicates (even across section names)
            ep2._append_allusion_audits(
                audits_tmp,
                {
                    "chanukah": [
                        {
                            "audit_id": sorted(allusion_aud_ids)[0],
                            "connection_class": "citation",
                            "target_object_id": "dup",
                            "context_isolation_guarantee": {
                                "fresh_stateless_session": True,
                                "generator_cot_excluded": True,
                                "generator_rationale_excluded_in_stage1": True,
                                "target_text_fetched_from_local_db": True,
                            },
                            "blind_inputs": {
                                "shem_mishmuel_ref": "Shem MiShmuel, Chanukah 1:1",
                                "candidate_sefaria_ref": "Psalms 19:8",
                            },
                            "deterministic_checks": {
                                "ref_exists_in_local_sefaria_db": True,
                                "anchor_substring_exact": True,
                                "ngram_jaccard_overlap": 1.0,
                            },
                            "verdict": "accepted",
                        }
                    ]
                },
            )
            idx_after_dup = json.loads((audits_tmp / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(idx_after_dup["total_audits"], len(allusion_aud_ids))
            self.assertEqual(len(load_audits_doc(audits_tmp)["audits"]), len(allusion_aud_ids))
            corrupt_path = audits_tmp / "badsec.json"
            corrupt_path.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                ep2._append_allusion_audits(audits_tmp, {"badsec": []})
            corrupt_path.unlink()

    def test_girsa_batch_serialization_and_allusion_anchor_clamping(self) -> None:
        # Nested token arrays must serialize one-item-per-line and remain strictly < 46,080 bytes & < 800 lines
        heavy_items = [
            {
                "blind_id": f"girsa_{i:04d}",
                "task": "girsa_diff",
                "quote_he": "שתפסו הקבה בבגדו ואמר לו חזור בך אני ואתה ובן ישי נטייל בגן עדן",
                "canonical_excerpt_he": "אחר שתפשו הקדוש ברוך הוא לירבעם בבגדו ואמר לו חזור בך",
                "has_verbal_diyuk": False,
                "diff_summary": {
                    "quote_tokens": ["מילה"] * 40,
                    "source_tokens": ["תיבה"] * 40,
                    "added_tokens": [],
                    "omitted_tokens": ["חסר"] * 10,
                    "substituted_pairs": [["א", "ב"]] * 10,
                    "token_similarity": 0.65,
                    "heuristic_kind": "memory_paraphrase",
                },
            }
            for i in range(60)
        ]
        packed = ep2.pack_batches(
            heavy_items,
            target_bytes=39_500,
            max_bytes=44_200,
            hard_cap_bytes=45_500,
            serializer=lambda b: ep2._serialize_blind_batch("x" * 24, b),
            max_lines=780,
            min_tail_items=2,
        )
        self.assertGreaterEqual(len(packed), 2)
        for idx, b_items in enumerate(packed, 1):
            raw = ep2._serialize_blind_batch(f"girsa_batch_{idx:02d}", b_items)
            self.assertLess(len(raw.encode("utf-8")), 46_080)
            self.assertLess(len(raw.splitlines()), 800)
            parsed = json.loads(raw)
            self.assertEqual(parsed["count"], len(b_items))

        # Anchor crossing editorial.sub_segments boundary is clamped cleanly & strips trailing punctuation
        seg = {
            "source_raw": "אבגדהוז חטיכלמ— ומעתה נבאר",
            "editorial": {
                "sub_segments": [
                    {"sub_index": 1, "raw_start": 0, "raw_end": 16},
                    {"sub_index": 2, "raw_start": 16, "raw_end": 26},
                ]
            },
        }
        clamped_end = ep2._clamp_anchor_to_sub_segment(seg, 8, 22)
        self.assertEqual(seg["source_raw"][8:clamped_end], "חטיכלמ")
        # In-bounds anchor stays untouched, negative char_start does not slice from end
        self.assertEqual(ep2._clamp_anchor_to_sub_segment(seg, 8, 14), 14)
        self.assertEqual(ep2._clamp_anchor_to_sub_segment(seg, -2, 10), 10)


if __name__ == "__main__":
    unittest.main()
