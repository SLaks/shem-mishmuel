"""Offline unit tests for scripts/prepare_citation_review_packets.py."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import prepare_citation_review_packets as pcrp
from smlib.schemas import ReviewPacketManifest


def _make_sample_doc(
    mid: str = "vayeshev-5672-01",
    sec: str = "vayeshev",
    *,
    cits: list[dict] | None = None,
    pars: list[dict] | None = None,
    segs: list[dict] | None = None,
    self_refs: list[dict] | None = None,
) -> dict:
    raw_seg = "כתיב וישב יעקב בארץ מגורי אביו ובמדרש ביקש יעקב לישב בשלוה."
    default_segs = [
        {
            "seg_index": 1,
            "discourse_role": "year_header",
            "source_raw": 'תרע"ב',
            "source_nikud": 'תרע"ב',
            "rashei_tevos": [],
        },
        {
            "seg_index": 2,
            "discourse_role": "opening_quote",
            "source_raw": raw_seg,
            "source_nikud": raw_seg,
            "rashei_tevos": [],
            "glosses_he": [],
            "editorial": {"punct_edits": [], "sub_segments": []},
        },
    ]
    return {
        "maamar_id": mid,
        "section_id": sec,
        "year": {"hebrew": 'תרע"ב', "numeric": 5672},
        "title": {"header_he": "ביקש יעקב לישב בשלווה"},
        "mavo": {
            "summary_he": "סיכום קצר למאמר לדוגמה.",
            "opening_anchor": {
                "display_ref_he": "בראשית ל״ז:א׳",
                "sefaria_ref": "Genesis 37:1",
                "focus_quote_he": "וישב יעקב",
            },
            "core_yesod": {"statement_he": "השלווה האמיתית היא מתוך עבודה."},
        },
        "segments": default_segs if segs is None else segs,
        "citations": [] if cits is None else cits,
        "parallels": [] if pars is None else pars,
        "self_refs": [] if self_refs is None else self_refs,
    }


class TestCitationReviewPackets(unittest.TestCase):
    def test_render_excerpt_with_spans_and_diyuk(self) -> None:
        ex = "וְלֹא יָכְלוּ אֶחָיו לַעֲנוֹת אֹתוֹ כִּי נִבְהֲלוּ מִפָּנָיו"
        s0 = ex.index("לַעֲנוֹת")
        e0 = s0 + len("לַעֲנוֹת אֹתוֹ")
        ds = ex.index("נִבְהֲלוּ")
        de = ds + len("נִבְהֲלוּ")
        out = pcrp.render_excerpt_with_spans(ex, [[s0, e0]], [ds, de])
        self.assertIn("«לַעֲנוֹת אֹתוֹ»", out)
        self.assertIn("⟪נִבְהֲלוּ⟫", out)
        # Stripping markers must restore exact original nikud string with zero drift.
        self.assertEqual(out.replace("«", "").replace("»", "").replace("⟪", "").replace("⟫", ""), ex)

    def test_render_source_with_markers_handles_nested_and_punct_edits(self) -> None:
        raw = "אמר רשי וישב יעקב בארץ מגורי אביו ועוד"
        c1_s = raw.index("וישב")
        c1_e = raw.index(" ועוד")
        c2_s = raw.index("בארץ")
        c2_e = raw.index(" אביו")
        out = pcrp.render_source_with_markers(
            raw,
            [{"raw_pos": c1_s, "replace_len": 0, "text": "”"}, {"raw_pos": c1_e, "replace_len": 0, "text": "“"}],
            [{"sub_index": 2, "raw_start": raw.index("ועוד"), "raw_end": len(raw), "step_he": "המשך"}],
            [
                ("C1", {"source_anchor": {"char_start": c1_s, "char_end": c1_e}}),
                ("C2", {"source_anchor": {"char_start": c2_s, "char_end": c2_e}}),
            ],
            [],
        )
        self.assertIn("⟦C1:", out)
        self.assertIn(":C1⟧", out)
        self.assertIn("⟦C2:", out)
        self.assertIn(":C2⟧", out)
        self.assertIn("”", out)
        self.assertIn("“", out)
        self.assertIn("¶[2]", out)
        self.assertLess(out.index("⟦C1:"), out.index("⟦C2:"))
        self.assertLess(out.index(":C2⟧"), out.index(":C1⟧"))

    def test_deterministic_prechecks_catch_all_major_classes(self) -> None:
        raw = "כאן [טקסט ראשון] ושני ועוד מילה שבתוכה חיתוך וכן מדרש על בראשית ועוד ענין"
        cits = [
            # Mid-word slice + unbalanced bracket + Otzaria chunk + verified_girsa on paraphrase + garbled angle + missing quote_spans + tier5+ cited_via
            {
                "citation_id": "cit-1",
                "seg_index": 2,
                "source_anchor": {
                    "char_start": raw.index("טקסט") + 1,
                    "char_end": raw.index("]"),
                    "exact_text": "קסט ראשון",
                },
                "sefaria_ref": "Zohar, Tetzaveh 15:2",
                "display_ref_he": "מדרש רבה (קטע תתתתקט״ו)",
                "category": "zohar_kabbalah",
                "citation_mode": "paraphrase",
                "source_text_available": True,
                "canonical_excerpt_he": "ביה תליא וכל הידורא דגופא ואי אפשר לומר דבר זה בלא הקדמה מפורשת כאן עוד מילים רבות להרחבה",
                "angle_label_he": "כיוון: סרת · תירוצימ · ראיית",
                "cited_via": [{"sefaria_ref": "Sefat Emet, Genesis, Vayeshev 2:1", "display_ref_he": "שפת אמת"}],
                "verification": {
                    "status": "verified_girsa_variant",
                    "accuracy_scores": {"triage_tier": "escalate", "action_flags": ["SOME_FLAG"]},
                },
            },
            # Crossing span with cit-1 + unbalanced paren
            {
                "citation_id": "cit-2",
                "seg_index": 2,
                "source_anchor": {
                    "char_start": raw.index("טקסט") + 3,
                    "char_end": raw.index("]") + 5,
                    "exact_text": "סט ראשון] ושני",
                },
                "sefaria_ref": "Zohar, Tetzaveh 15:2",
                "display_ref_he": "זוהר תצוה ט״ו:ב׳",
                "category": "zohar_kabbalah",
                "citation_mode": "implicit_allusion",
                "source_text_available": True,
                "canonical_excerpt_he": "זוהר",
                "extra_anchors": [{"char_start": 0, "char_end": 3, "exact_text": "כאן"}],
                "verification": {"status": "verified_exact"},
            },
            # Chapter-index Sefat Emet ref
            {
                "citation_id": "cit-3",
                "seg_index": 2,
                "source_anchor": {"char_start": raw.index("מדרש"), "char_end": raw.index(" על"), "exact_text": "מדרש"},
                "sefaria_ref": "Sefat Emet, Genesis, For Chanuka 25:6",
                "display_ref_he": "שפת אמת, בראשית, לחנוכה כ״ה:ו׳",
                "category": "acharonim_chassidus",
                "citation_mode": "explicit_locus",
                "source_text_available": False,
                "canonical_excerpt_he": "",
                "verification": {"status": "unconfirmed_marked_circle"},
            },
        ]
        # Duplicate work prefix: "מדרש" resolved? Make cit-4 share "מדרש רבה" unavailable? Add another cit for intra-maamar split
        cits.append(
            {
                "citation_id": "cit-4",
                "seg_index": 2,
                "source_anchor": {
                    "char_start": raw.index("בראשית"),
                    "char_end": raw.index(" ועוד ענין"),
                    "exact_text": "בראשית",
                },
                "sefaria_ref": "External:Midrash_Rabbah",
                "display_ref_he": "מדרש רבה, בראשית",
                "category": "midrash_aggadah",
                "citation_mode": "paraphrase",
                "source_text_available": False,
                "canonical_excerpt_he": "",
                "verification": {"status": "unconfirmed_marked_circle"},
            }
        )
        cited_midrash = (
            "אוי לנו מיום הדין אוי לנו מיום התוכחה בלעם חכם של עובדי כוכבים לא יכול לעמוד בתוכחת אתונו "
            "יוסף קטנן של שבטים היה ולא היו יכולים לעמוד בתוכחתו לכשיבא הקב״ה ויוכיח כל אחד ואחד"
        )
        cits.append(
            {
                "citation_id": "cit-5",
                "seg_index": 2,
                "source_anchor": {"char_start": raw.index("ענין"), "char_end": len(raw), "exact_text": "ענין"},
                "sefaria_ref": "Bereshit Rabbah 93:10",
                "display_ref_he": "בראשית רבה, צ״ג:י׳",
                "category": "midrash_aggadah",
                "citation_mode": "direct_quote",
                "source_text_available": True,
                "canonical_excerpt_he": cited_midrash,
                "verification": {"status": "verified_exact"},
            }
        )
        pars = [
            {
                "parallel_id": "par-1",
                "seg_index": 2,
                "tier": "iyun",
                "relationship": "parallel_synthesis",
                "stream": "classic_chassidus",
                "display_ref_he": "ראשית חכמה #42",
                "sefaria_ref": "Reshit Chokhmah 1",
                "footnote_he": "מביא דברי המדרש.",
                "target_excerpt_he": (
                    "אמרו במדרש בראשית רבה אוי לנו מיום הדין אוי לנו מיום התוכחה בלעם חכם של גוים לא היה יכול "
                    "לעמוד בתוכחת אתונו יוסף קטנן של שבטים היה לכשיבא הקב״ה ויוכיח כל אחד ואחד לפי מעשיו"
                ),
            }
        ]
        segs = [
            {
                "seg_index": 2,
                "discourse_role": "development",
                "source_raw": raw,
                "source_nikud": raw,
                "rashei_tevos": [{"char_start": 0, "char_end": 3, "abbr": "כאן", "expanded_he": "כאן"}],
                "glosses_he": [{"char_start": 0, "char_end": 3, "phrase_he": "כאן", "gloss_he": "הסבר"}],
                "editorial": {"punct_edits": [], "sub_segments": []},
            }
        ]
        doc = _make_sample_doc(cits=cits, pars=pars, segs=segs)
        classes = {iss.defect_class for iss in pcrp.audit_shard_deterministic(doc)}
        expected = {
            "mid_word_anchor_slice",
            "unbalanced_bracket_span",
            "raw_otzaria_chunk_ref",
            "chapter_index_year_work_ref",
            "paraphrase_verified_girsa",
            "garbled_angle_label",
            "tier5plus_cited_via",
            "missing_long_quote_spans",
            "anaphoric_zohar_no_referent",
            "duplicate_same_seg_ref",
            "duplicate_paragraph_concept",
            "non_laminar_crossing",
            "gloss_rt_overlap",
            "quote_only_parallel",
            "scorer_escalate_or_flags",
        }
        missing = expected - classes
        self.assertFalse(missing, f"Missing expected pre-check classes: {sorted(missing)} (got {sorted(classes)})")

    def test_stratified_sampling_and_byte_cap_splitting(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards_dir = tdir / "maamarim"
            out_dir = tdir / "packets"
            for sec in ("chanukah", "vayeshev"):
                sdir = shards_dir / sec
                sdir.mkdir(parents=True)
                for i in range(1, 5):
                    mid = f"{sec}-567{i}-01"
                    long_txt = ("דברי תורה ארוכים מאוד לבדיקת חלוקת חבילות " * 45).strip()
                    segs = [
                        {
                            "seg_index": 2,
                            "discourse_role": "development",
                            "source_raw": long_txt,
                            "source_nikud": long_txt,
                            "rashei_tevos": [],
                            "editorial": {"punct_edits": [], "sub_segments": []},
                        },
                        {
                            "seg_index": 3,
                            "discourse_role": "tirutz",
                            "source_raw": long_txt,
                            "source_nikud": long_txt,
                            "rashei_tevos": [],
                            "editorial": {"punct_edits": [], "sub_segments": []},
                        },
                    ]
                    cits = [
                        {
                            "citation_id": f"cit-{mid}-{j}",
                            "seg_index": 2,
                            "source_anchor": {"char_start": 0, "char_end": 9, "exact_text": long_txt[:9]},
                            "sefaria_ref": f"Genesis 1:{j}",
                            "display_ref_he": f"בראשית א׳:{j}",
                            "category": "tanach",
                            "citation_mode": "direct_quote",
                            "source_text_available": True,
                            "canonical_excerpt_he": "בְּרֵאשִׁית בָּרָא אֱלֹהִים",
                            "verification": {"status": "verified_exact"},
                        }
                        for j in range(1, 4)
                    ]
                    (sdir / f"{mid}.json").write_text(
                        json.dumps(_make_sample_doc(mid, sec, cits=cits, segs=segs), ensure_ascii=False),
                        encoding="utf-8",
                    )

            m1 = pcrp.build_review_packets(
                shards_dir=shards_dir,
                out_dir=out_dir,
                seed=42,
                per_section=2,
                exclude_ids={"chanukah-5671-01"},
                explicit_ids=set(),
                max_packet_bytes=6000,
            )
            self.assertEqual(len(m1.sampled_maamar_ids), 4)
            self.assertNotIn("chanukah-5671-01", m1.sampled_maamar_ids)
            self.assertGreater(len(m1.packets), 4)
            for pkt in m1.packets:
                p = Path(pkt.file_path)
                self.assertTrue(p.is_file())
                self.assertLessEqual(p.stat().st_size, 6000)

            # Reproducibility with same seed
            m2 = pcrp.build_review_packets(
                shards_dir=shards_dir,
                out_dir=out_dir / "run2",
                seed=42,
                per_section=2,
                exclude_ids={"chanukah-5671-01"},
                explicit_ids=set(),
                max_packet_bytes=6000,
            )
            self.assertEqual(m1.sampled_maamar_ids, m2.sampled_maamar_ids)
            # Manifest round-trips through strict Pydantic schema
            loaded = ReviewPacketManifest.model_validate(
                json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            )
            self.assertEqual(loaded.sampled_maamar_ids, m1.sampled_maamar_ids)

    def test_cli_self_test_passes_under_optimized_python(self) -> None:
        res = subprocess.run(
            [sys.executable, "-O", str(SCRIPTS_DIR / "prepare_citation_review_packets.py"), "--self-test"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
        self.assertIn("self-test OK", res.stdout)

    def test_schema_field_rendering_and_new_prechecks(self) -> None:
        raw = 'ועוד אמרו כנ"ל והנה לא מדליקין'
        ex = "אמרו חכמים אין מדליקין בהן מפני שאין אורן בהן כלל"
        doc = _make_sample_doc(
            segs=[
                {
                    "seg_index": 2,
                    "discourse_role": "development",
                    "source_raw": raw,
                    "source_nikud": raw,
                    "rashei_tevos": [],
                    "editorial": {"punct_edits": [], "sub_segments": []},
                }
            ],
            cits=[
                {
                    "citation_id": "cit-new-1",
                    "seg_index": 2,
                    "source_anchor": {"char_start": raw.index("לא"), "char_end": len(raw), "exact_text": "לא מדליקין"},
                    "sefaria_ref": "Shabbat 21a:1",
                    "display_ref_he": "שבת כ״א ע״א",
                    "category": "bavli",
                    "citation_mode": "direct_quote",
                    "source_text_available": True,
                    "canonical_excerpt_he": ex,
                    "quote_spans": [[ex.index("מדליקין"), ex.index("מפני")]],
                    "diyuk_check": {
                        "has_verbal_diyuk": True,
                        "diyuk_span": [ex.index("אין"), ex.index("בהן")],
                    },
                    "cited_via": [
                        {"sefaria_ref": "External:אבני נזר", "display_he": "אבני נזר", "source_text_available": False}
                    ],
                    "collective_witnesses": [
                        {"sefaria_ref": "Otzaria:foo#1", "display_ref_he": "מגלה עמוקות (קטע תקמ״ד)"}
                    ],
                    "verification": {"status": "verified_exact"},
                }
            ],
            pars=[
                {
                    "parallel_id": "par-new-1",
                    "seg_index": 2,
                    "tier": "iyun",
                    "relationship_type": "complementary_angle",
                    "target_work": {"author_he": "בעל שפת אמת", "intellectual_stream": "kotzk_gur_peshischa"},
                    "display_ref_he": 'שפת אמת, חנוכה תרל"ה',
                    "sefaria_ref": "Sefat Emet, Genesis, For Chanuka 5:1",
                    "guiding_question_he": "מה התוספת של שפת אמת?",
                    "footnote_he": "מוסיף הבחנה עמוקה.",
                    "target_excerpt_he": "דברי שפת אמת מלאים.",
                }
            ],
            self_refs=[
                {
                    "self_ref_id": "sref-new-1",
                    "seg_index": 2,
                    "source_anchor": {
                        "char_start": raw.index('כנ"ל'),
                        "char_end": raw.index('כנ"ל') + 4,
                        "exact_text": 'כנ"ל',
                    },
                    "display_ref_he": "לעיל במאמר זה (אות א׳)",
                    "target_maamar_id": "vayeshev-5672-01",
                    "target_seg_index": 1,
                    "target_excerpt_he": "קטע קודם.",
                }
            ],
        )
        issues = pcrp.audit_shard_deterministic(doc)
        classes = {iss.defect_class for iss in issues}
        self.assertIn("raw_otzaria_chunk_ref", classes)
        self.assertIn("quote_span_drops_leading_negation", classes)
        self.assertIn("crossing_quote_diyuk_spans", classes)
        md = pcrp.render_maamar_review_markdown(doc, issues)
        self.assertIn("אבני נזר (External:אבני נזר)", md)
        self.assertIn("complementary_angle", md)
        self.assertIn("kotzk_gur_peshischa", md)
        self.assertIn("בעל שפת אמת", md)
        self.assertIn("מה התוספת של שפת אמת?", md)
        self.assertIn('⟦S1:כנ"ל:S1⟧', md)
        self.assertIn("לעיל במאמר זה (אות א׳)", md)

    def test_reviewer_edge_cases(self) -> None:
        # Undated Sefat Emet/Shem MiShmuel title must NOT false-positive as chapter index
        self.assertFalse(pcrp._is_bad_year_work_display("", "שפת אמת, וישב"))
        self.assertFalse(pcrp._is_bad_year_work_display("", "שם משמואל, ליקוטים"))
        self.assertTrue(pcrp._is_bad_year_work_display("", "שפת אמת, חנוכה כ״ה:ו׳"))
        # Identical quote_spans and diyuk_span must nest cleanly («⟪...⟫»), never cross
        nested = pcrp.render_excerpt_with_spans("אבג דהו", [[0, 3]], [0, 3])
        self.assertEqual(nested, "«⟪אבג⟫» דהו")
        # Malformed non-pair quote_spans must not crash rendering
        doc = _make_sample_doc(
            cits=[
                {
                    "citation_id": "cit-mal",
                    "seg_index": 2,
                    "source_anchor": {"char_start": 0, "char_end": 4, "exact_text": "כתיב"},
                    "sefaria_ref": "Genesis 37:1",
                    "display_ref_he": "בראשית ל״ז:א׳",
                    "category": "tanach",
                    "citation_mode": "direct_quote",
                    "source_text_available": True,
                    "canonical_excerpt_he": "וישב יעקב בארץ מגורי אביו",
                    "quote_spans": [[0, 4], [999]],
                    "extra_anchors": [{"char_start": 5, "char_end": 9, "exact_text": "וישב", "quote_spans": [[0, 4]]}],
                    "verification": {"status": "verified_exact"},
                }
            ],
            self_refs=[
                {
                    "self_ref_id": "sref-yr",
                    "seg_index": 2,
                    "source_anchor": {"char_start": 0, "char_end": 4, "exact_text": "כתיב"},
                    "target_unit_ref": "Shem MiShmuel, Chanukah 15",
                    "display_ref_he": "שם משמואל, חנוכה ט״ו",
                }
            ],
        )
        issues = pcrp.audit_shard_deterministic(doc)
        self.assertIn("chapter_index_year_work_ref", {i.defect_class for i in issues})
        md = pcrp.render_maamar_review_markdown(doc, issues)
        self.assertIn("«וישב» יעקב בארץ מגורי אביו", md)
        # --run-dir without range_plan.json must fail fast instead of scanning full corpus
        with tempfile.TemporaryDirectory() as td:
            res = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "prepare_citation_review_packets.py"),
                    "--audit-all",
                    "--run-dir",
                    td,
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertNotEqual(res.returncode, 0)

    def test_pointed_source_nikud_projection_and_cross_compartment_audits(self) -> None:
        from smlib.hebrew_text import is_hebrew_combining_mark, strip_diacritics
        from smlib.nikud_audit import is_talmudic_folio_locator

        self.assertTrue(is_talmudic_folio_locator("(יח:)"))
        self.assertTrue(is_talmudic_folio_locator("(יוד.)"))
        self.assertFalse(is_talmudic_folio_locator("הגשמיי"))
        from smlib.hebrew_norm import is_phonologically_impossible_nikud

        self.assertIsNone(is_phonologically_impossible_nikud("הַרְגָּשׁוֹת"))
        self.assertIsNone(is_phonologically_impossible_nikud("הַרְכָּבָה"))
        self.assertIsNone(is_phonologically_impossible_nikud("הַרְאֵינִי"))
        self.assertIsNone(is_phonologically_impossible_nikud("מִהַרְתָּ"))
        self.assertEqual(is_phonologically_impossible_nikud("הַרְצוֹנוֹת"), "def_article_patach_before_resh")
        self.assertEqual(is_phonologically_impossible_nikud("הַרְשָׁעִים"), "def_article_patach_before_resh")

        raw = 'כתיב וישב יעקב (יח:) הגשמיי והמפורשים בר"ש.'
        pointed = 'כְּתִיב וַיֵּשֶׁב יַעֲקֹב (יח:) הגשמיי וְהַמְפוֹרָשִׁים בְּרַ"שׁ.'
        self.assertEqual(strip_diacritics(pointed), raw)

        c_start = raw.index("וישב")
        c_end = c_start + len("וישב יעקב")
        t_start = raw.index("והמפורשים")
        t_end = t_start + len("והמפורשים")
        rt_start = raw.index('בר"ש')
        rt_end = rt_start + len('בר"ש')

        rendered = pcrp.render_source_with_markers(
            raw,
            [{"raw_pos": c_start, "replace_len": 0, "text": "”"}, {"raw_pos": c_end, "replace_len": 0, "text": "“"}],
            [],
            [("C1", {"source_anchor": {"char_start": c_start, "char_end": c_end}})],
            [],
            pointed=pointed,
            seg_typos=[("T1", {"char_start": t_start, "char_end": t_end})],
        )
        self.assertIn("⟦C1:וַיֵּשֶׁב יַעֲקֹב:C1⟧", rendered)
        self.assertIn("⟦T1:וְהַמְפוֹרָשִׁים:T1⟧", rendered)
        # Ensure no closing marker starts right before a combining mark (never splits base consonant from its nikud)
        for marker in (":C1⟧", ":T1⟧", "⟦C1:", "⟦T1:"):
            idx = rendered.index(marker) + len(marker)
            if idx < len(rendered):
                self.assertFalse(is_hebrew_combining_mark(rendered[idx]))

        doc = _make_sample_doc(
            segs=[
                {
                    "seg_index": 2,
                    "discourse_role": "development",
                    "source_raw": raw,
                    "source_nikud": pointed,
                    "resolves_kushya_ids": ["k-missing"],
                    "rashei_tevos": [
                        {"char_start": rt_start, "char_end": rt_end, "abbr": 'בר"ש', "expanded_he": "דבר אחר"},
                    ],
                    "typos": [
                        {
                            "char_start": t_start,
                            "char_end": t_end,
                            "printed_he": "טעות אחרת",
                            "corrected_he": "והמפרשים",
                            "note_he": 'צ"ל והמפרשים',
                        }
                    ],
                    "editorial": {"punct_edits": [], "sub_segments": []},
                }
            ],
            cits=[
                {
                    "citation_id": "cit-inv",
                    "seg_index": 2,
                    "source_anchor": {"char_start": c_start, "char_end": c_end, "exact_text": "וישב יעקב"},
                    "sefaria_ref": "Bereishit Rabbah 84:1",
                    "display_ref_he": "בראשית רבה פ״ד:א׳",
                    "category": "midrash_aggadah",
                    "citation_mode": "direct_quote",
                    "source_provider": "sefaria",
                    "source_url": "https://he.wikisource.org/wiki/%D7%91%D7%A8%D7%90%D7%A9%D7%99%D7%AA",
                    "source_text_available": True,
                    "canonical_excerpt_he": "וישב יעקב בארץ מגורי אביו",
                    "cited_via": [{"sefaria_ref": "Genesis 37:1", "display_ref_he": "בראשית ל״ז:א׳"}],
                    "expounding_sources": [
                        {
                            "sefaria_ref": "Gur Aryeh on Bereishit 37:1:1",
                            "work_he": "גור אריה",
                            "explanation_he": "ביאור",
                        }
                    ],
                    "verification": {"status": "verified_exact"},
                }
            ],
            pars=[
                {
                    "parallel_id": "par-dup-cit",
                    "seg_index": 2,
                    "tier": "ayen_od",
                    "display_ref_he": "בראשית רבה פ״ד:א׳",
                    "sefaria_ref": "Bereishit Rabbah 84:1",
                    "footnote_he": "מקבילה.",
                    "target_excerpt_he": "טקסט שונה לגמרי לצורך בדיקת כפילות מקור.",
                },
                {
                    "parallel_id": "par-dup-exp",
                    "seg_index": 2,
                    "tier": "iyun",
                    "display_ref_he": "גור אריה בראשית ל״ז:א׳",
                    "sefaria_ref": "Gur Aryeh on Bereishit 37:1:1",
                    "footnote_he": "מקבילה בגור אריה.",
                    "target_excerpt_he": "ביאור מהר״ל בגור אריה על הפסוק.",
                },
            ],
            self_refs=[
                {
                    "self_ref_id": "sref-loop",
                    "seg_index": 2,
                    "source_anchor": {"char_start": 0, "char_end": 4, "exact_text": "כתיב"},
                    "display_ref_he": "לעיל במאמר זה (אות ב׳)",
                    "target_maamar_id": "vayeshev-5672-01",
                    "target_seg_index": 2,
                    "target_same_maamar": True,
                }
            ],
        )
        doc["mavo"]["kushyos"] = [
            {
                "kushya_id": "k1",
                "label_he": "קושיא א",
                "question_he": "מדוע?",
                "raised_in_seg": 2,
                "resolved_in_segs": [2],
            }
        ]
        issues = pcrp.audit_shard_deterministic(doc)
        classes = {iss.defect_class for iss in issues}
        for expected_cls in (
            "unvocalized_hebrew_token",
            "rashei_tevos_implausible_expansion",
            "typo_offset_mismatch",
            "inverted_citation_chain",
            "stale_or_mismatched_source_url",
            "parallel_duplicates_citation",
            "expounder_duplicates_link",
            "self_ref_integrity_issue",
            "kushya_resolution_mismatch",
        ):
            self.assertIn(expected_cls, classes, f"Expected {expected_cls} in {sorted(classes)}")
        md = pcrp.render_maamar_review_markdown(doc, issues)
        self.assertIn("⟦C1:וַיֵּשֶׁב יַעֲקֹב:C1⟧", md)
        self.assertIn("⟦T1:וְהַמְפוֹרָשִׁים:T1⟧", md)
        self.assertIn("Kushyos (1)", md)


if __name__ == "__main__":
    unittest.main()
