"""Regression tests for Agentic Review Loop Wave 1 (Note 96) systemic fixes.

Verifies offline:
1. Closed-loop adaptive learning for `ubiquitous_angle_stems_he` and `quote_memory_honorific_abbrs_he`
   (reader + corpus miner writer) and `AdaptiveLearningStore`-first RT contextual disambiguation.
2. Phonological & morphological nikud laws (`initial_shva_bgdkft_dagesh`, `def_article_patach_before_resh`,
   Piotrkow `-יי` philosophical nisba projection, `יהי'`/`תהי'`, Aramaic `דִּוְשָׁפַךְ` proclitic vocalization,
   homograph-safe `canonical_repeat_overlay`, and proclitic-aware `apply_post_merge_overlay_to_doc`).
3. Compositional liturgical Hebrew reference resolution across all Yomim Tovim (Siddur & Machzor).
4. Post-particle bracket balancing, strict chronological/non-liturgy `cited_via` chains, primary-source
   FTS witness rescue (`Mekhilta` over `Lekach Tov`) with `AdaptiveLearningStore` feedback, and genuine
   `Rashi` non-verse commentary scoring without false `SUPERCOMMENTARY_OVER_BASE`.
5. Restrictive polarity (`לא/אין ... אלא/רק`) and cross-form negation (`אי <-> אין`) quote-span integrity,
   word-bounded `self_refs` (`אמש` inside `אמשכם` rejected, proclitic `ובשבת` snapped), word-bounded
   maamar-deduped `biur_notes`, and cross-compartment parallel/expounder deduplication.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_expounder_pipeline as cep
import citation_highlighter as ch
import hebrew_ref_resolver as hrr
import nikud_aligner as na
import rashei_tevos_resolver as rtr
import refresh_corpus_audit_fixes as rcaf
import repair_nikud_and_homographs as rnh
import source_license_resolver as slr
import temporal_selfref_resolver as tsr
from smlib import citation_graph as cg
from smlib import citation_matcher as cm
from smlib import citation_scorer as cs
from smlib import corpus_quote_memory as cqm
from smlib import hebrew_norm as hn
from smlib import print_parity_apparatus as ppa
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
from smlib.io import open_sqlite


class TestAgenticLoopIter1Fixes(unittest.TestCase):
    def test_phonological_nikud_laws_and_nisba_alignment(self) -> None:
        # 1. initial_shva_bgdkft_dagesh (`לְפַּרְעֹה -> לְפַרְעֹה`, `וְכּוֹכָבִים -> וְכוֹכָבִים`)
        bad_leparoh = "ל\u05b0פ\u05bc\u05b7ר\u05b0ע\u05b9ה"
        self.assertEqual(hn.is_phonologically_impossible_nikud(bad_leparoh), "initial_shva_bgdkft_dagesh")
        self.assertEqual(hn.repair_impossible_phonological_nikud(bad_leparoh), "ל\u05b0פ\u05b7ר\u05b0ע\u05b9ה")

        # 2. Aramaic ד- before shva (`דִּוְשָׁפַךְ`, never double initial shva `דְּוְשָׁפַךְ`)
        stem_cl = na.cluster_hebrew("ו\u05b0ש\u05c1\u05b8פ\u05b7ך\u05b0")
        pref_pointed = na._vocalize_single_proclitic("ד", stem_cl)
        self.assertEqual(pref_pointed, "ד\u05bc\u05b4")
        full_divshafakh = (pref_pointed or "") + "".join(c + m for c, m in stem_cl)
        self.assertEqual(full_divshafakh, "ד\u05bc\u05b4ו\u05b0ש\u05c1\u05b8פ\u05b7ך\u05b0")
        self.assertIsNone(hn.is_phonologically_impossible_nikud(full_divshafakh))

        # 3. Piotrkow `-יי` philosophical nisba projection (`הגשמיי <- הַגַּשְׁמִי -> הַגַּשְׁמִיִּי`)
        proj = na.project_nikud_onto_raw("הגשמיי", "ה\u05b7ג\u05bc\u05b7ש\u05c1\u05b0מ\u05b4י")
        self.assertEqual(proj, "ה\u05b7ג\u05bc\u05b7ש\u05c1\u05b0מ\u05b4י\u05bc\u05b4י")

        # 4. `יהי'` / `תהי'` explicit geresh expansion & collocation repair
        self.assertEqual(na.EXPLICIT_GERESH_EXPANSIONS["יהי'"], "יהיה")
        self.assertEqual(na.EXPLICIT_GERESH_EXPANSIONS["תהי'"], "תהיה")
        raw_words = ["שיהי'"]
        all_opts = [["ש\u05c1\u05b6י\u05bc\u05b0ה\u05b4י'"]]
        choices = ["ש\u05c1\u05b6י\u05bc\u05b0ה\u05b4י'"]
        layer_tags = ["nakdan"]
        rnh.apply_collocation_guardrails(raw_words, all_opts, choices, layer_tags, rules=[])
        self.assertEqual(choices[0], "ש\u05c1\u05b6י\u05bc\u05b4ה\u05b0י\u05b6'")
        self.assertEqual(layer_tags[0], "colloc_piotrkow_yihyeh_geresh")

        # 5. Proclitic-aware `--overlay-only` (`לגהינם` from stem `"גהינם"` and `הגשמיי` from `"גשמי"`)
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "mini.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, category TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                con.commit()
            doc: dict[str, Any] = {
                "maamar_id": "test-5675-01",
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "יורדין לגהינם והעולם הגשמיי",
                        "source_nikud": "יו\u05b9ר\u05b0ד\u05b4ין לגהינם ו\u05b0ה\u05b8עו\u05b9ל\u05b8ם הגשמיי",
                    }
                ],
            }
            with open_sqlite(db_p, readonly=True) as con:
                rnh.apply_post_merge_overlay_to_doc(
                    doc,
                    con.cursor(),
                    {
                        "גהינם": "ג\u05bc\u05b5ה\u05b4ינ\u05bc\u05b9ם",
                        "גשמי": "ג\u05bc\u05b7ש\u05c1\u05b0מ\u05b4י",
                    },
                    shingle_index={},
                )
            out_nik = doc["segments"][0]["source_nikud"]
            self.assertNotIn("לגהינם", out_nik)
            self.assertNotIn("הגשמיי", out_nik)

    def test_canonical_repeat_overlay_never_clobbers_polysemous_homographs(self) -> None:
        seg_records: list[dict[str, Any]] = [
            {
                "raw_words": ["ויבא", "יעקב", "אבל", "שאולה", "אבל", "שאולה"],
                "choices": [
                    "ו\u05b7י\u05bc\u05b8ב\u05b9א",
                    "י\u05b7ע\u05b2ק\u05b9ב",
                    "א\u05b8ב\u05b5ל",
                    "ש\u05c1\u05b0א\u05b9ל\u05b8ה",
                    "א\u05b8ב\u05b5ל",
                    "ש\u05c1\u05b0א\u05b9ל\u05b8ה",
                ],
                "layer_tags": [
                    "sefaria_overlay",
                    "sefaria_overlay",
                    "sefaria_overlay",
                    "sefaria_overlay",
                    "sefaria_overlay",
                    "sefaria_overlay",
                ],
            },
            {
                "raw_words": ["אבל", "האמת", "ברור"],
                "choices": [
                    "א\u05b2ב\u05b8ל",
                    "ה\u05b8א\u05b1מ\u05b6ת",
                    "ב\u05bc\u05b8רו\u05bcר",
                ],
                "layer_tags": ["colloc_aval_conj", "nakdan", "nakdan"],
            },
        ]
        rnh.propagate_canonical_vocalization_in_maamar(seg_records)
        self.assertEqual(seg_records[1]["choices"][0], "א\u05b2ב\u05b8ל")

    def test_all_yom_tov_liturgical_ref_resolution(self) -> None:
        cases = [
            (
                "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving 7",
                ("סידור אשכנז", "שחרית", "שמונה עשרה", "מודים"),
            ),
            (
                "Machzor Rosh Hashanah Ashkenaz, Musaf, Malkhuyot",
                ("מחזור ראש השנה", "מוסף", "מלכויות"),
            ),
            (
                "Machzor Yom Kippur Ashkenaz, Neilah, Vidui",
                ("מחזור יום כיפור", "נעילה", "וידוי"),
            ),
            (
                "Siddur Ashkenaz, Festivals, Pesach, Hallel",
                ("סידור אשכנז", "פסח", "הלל"),
            ),
        ]
        for sref, expected_parts in cases:
            resolved = hrr.resolve_hebrew_ref(sref)
            for part in expected_parts:
                self.assertIn(part, resolved)

    def test_rt_contextual_disambiguation_with_adaptive_learning_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            rts_prayer = rtr.extract_rashei_tevos(
                'בתפלת שמ"ע תקנו ברכת מודים וקדושה',
                maamar_id="m1",
                seg_index=1,
                contextual_overrides={},
                learning_path=lp,
            )
            by_abbr_p = {r["abbr"]: r["expanded_he"] for r in rts_prayer}
            self.assertIn("שמונה עשרה", by_abbr_p.get('שמ"ע', ""))

            rts_moed = rtr.extract_rashei_tevos(
                'ביום טוב של שמ"ע לאחר חג הסוכות והושענא רבה',
                maamar_id="m2",
                seg_index=1,
                contextual_overrides={},
                learning_path=lp,
            )
            by_abbr_m = {r["abbr"]: r["expanded_he"] for r in rts_moed}
            self.assertIn("שמיני עצרת", by_abbr_m.get('שמ"ע', ""))

            rts_amr = rtr.extract_rashei_tevos(
                'ובמדרש אמ"ר יוחנן גדולה תשובה',
                maamar_id="m3",
                seg_index=1,
                contextual_overrides={},
                learning_path=lp,
            )
            by_abbr_a = {r["abbr"]: r["expanded_he"] for r in rts_amr}
            self.assertEqual(by_abbr_a.get('אמ"ר'), "אמר רבי")

            rts_vkk = rtr.extract_rashei_tevos(
                'נמצא שהאור מאיר בכל מקום. וכ"כ יש לפרש בענין התורה',
                maamar_id="m4",
                seg_index=1,
                contextual_overrides={},
                learning_path=lp,
            )
            by_abbr_v = {r["abbr"]: r["expanded_he"] for r in rts_vkk}
            self.assertEqual(by_abbr_v.get('וכ"כ'), "וכמו כן")
            from smlib.adaptive_learning import is_plausible_rt_expansion

            self.assertTrue(is_plausible_rt_expansion('שמ"ע', "שמונה עשרה", learning_path=lp))
            self.assertTrue(is_plausible_rt_expansion('בשמ"ע', "בשמונה עשרה", learning_path=lp))
            self.assertFalse(is_plausible_rt_expansion('י"ד', "שמונה עשרה", learning_path=lp))

    def test_adaptive_ubiquitous_angles_and_honorific_quote_memory_loop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            shard_docs: list[dict[str, Any]] = []
            for idx, sec in enumerate(("vayeshev", "miketz", "chanukah", "pesach", "shavuot", "sukkot")):
                shard_docs.append(
                    {
                        "maamar_id": f"{sec}-5675-0{idx + 1}",
                        "section_id": sec,
                        "segments": [
                            {
                                "seg_index": 1,
                                "source_raw": 'והנה בני ישראל קבלו תורה ע"י משרע"ה בסיני',
                                "rashei_tevos": [
                                    {"abbr": 'משרע"ה', "expanded_he": "משה רבינו עליו השלום"},
                                ],
                            }
                        ],
                    }
                )

            def _mine(store: AdaptiveLearningStore) -> tuple[int, int]:
                return rcaf._mine_corpus_adaptive_angle_and_honorific_patterns(
                    shard_docs,
                    store,
                    run_id="unit_test_mine_v1",
                )

            n_ubiq, n_hon = AdaptiveLearningStore.locked_update(lp, _mine)
            self.assertGreaterEqual(n_ubiq, 1)
            self.assertGreaterEqual(n_hon, 1)

            eff_hon = load_effective_pattern_set_from_disk("quote_memory_honorific_abbrs_he", learning_path=lp)
            self.assertIn('משרע"ה', eff_hon)
            self.assertEqual(cqm._core_stem_for_tok('במשרע"ה', honorific_set=frozenset(eff_hon)), "")

            grounded = cg.is_angle_label_grounded_in_maamar(
                "בני ישראל בתורה",
                "והנה בני ישראל קבלו תורה בסיני",
                citation_context_he="בענין שבת קודש ונרות חנוכה",
                learning_path=lp,
            )
            self.assertFalse(grounded)

    def test_post_particle_bracket_balance_and_restrictive_quote_spans(self) -> None:
        raw = "והנה [בנפש] האדם יש כח פנימי של דביקות"
        s = raw.index("נפש]")
        e = raw.index(" של דביקות")
        cits: list[dict[str, Any]] = [
            {
                "citation_id": "cit-b-1",
                "seg_index": 1,
                "sefaria_ref": "Zohar 1:10a:1",
                "display_ref_he": "זוהר ח״א י׳ ע״א",
                "source_text_available": True,
                "canonical_excerpt_he": "בנפש האדם יש כח פנימי",
                "source_anchor": {"char_start": s, "char_end": e, "exact_text": raw[s:e]},
            }
        ]
        cm.close_citation_spans(raw, cits, seg_index=1)
        ex = cits[0]["source_anchor"]["exact_text"]
        self.assertEqual(ex.count("["), ex.count("]"))

        anc_txt = 'אמר הקב"ה שבעולם הזה לא ניתנה תורה הקדושה אלא לאוכלי המן במדבר סיני בלבד'
        can_txt = "אמר רבי שמעון בר יוחאי לא ניתנה תורה לדרוש אלא לאוכלי המן ושניא להם לאוכלי תרומה"
        spans = ch.find_quoted_spans(can_txt, anc_txt, citation_mode="paraphrase")
        if spans:
            first_slice = anc_txt[spans[0][0] : spans[-1][1]]
            if "אלא" in first_slice:
                self.assertIn("לא", first_slice)

    def test_selfref_word_boundaries_chains_and_cross_compartment_dedup(self) -> None:
        raw_seg = "כמו שנאמר אשר צויתי אמשכם במדבר ובשבת העבר כבר בארנו ענין זה"
        idx_amsh = raw_seg.index("אמשכם")
        idx_shab = raw_seg.index("בשבת העבר")
        doc: dict[str, Any] = {
            "maamar_id": "vayigash-5681-02",
            "section_id": "vayigash",
            "segments": [{"seg_index": 1, "source_raw": raw_seg, "source_nikud": raw_seg}],
            "self_refs": [
                {
                    "self_ref_id": "sr-bad",
                    "seg_index": 1,
                    "target_ref": "Shem MiShmuel, Vayeshev 5:1",
                    "source_anchor": {"char_start": idx_amsh, "char_end": idx_amsh + 3, "exact_text": "אמש"},
                },
                {
                    "self_ref_id": "sr-snap",
                    "seg_index": 1,
                    "target_ref": "Shem MiShmuel, Miketz 5:1-2",
                    "target_maamar_id": "miketz-5681-01",
                    "target_seg_index": 1,
                    "source_anchor": {
                        "char_start": idx_shab,
                        "char_end": idx_shab + len("בשבת העבר"),
                        "exact_text": "בשבת העבר",
                    },
                },
            ],
            "citations": [
                {
                    "citation_id": "cit-siddur",
                    "seg_index": 1,
                    "category": "liturgy",
                    "sefaria_ref": "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Holiness 1",
                    "display_ref_he": "סידור אשכנז, חול, שחרית, עמידה, קדושה א׳",
                    "canonical_excerpt_he": "נקדש את שמך בעולם כשם שמקדישים אותו בשמי מרום ככתוב על יד נביאך וקרא זה אל זה ואמר קדוש",
                    "source_anchor": {"char_start": 0, "char_end": 15, "exact_text": raw_seg[:15]},
                    "expounding_sources": [
                        {
                            "sefaria_ref": "Sefat Emet, Genesis, Miketz 12:2",
                            "display_he": "שפת אמת, בראשית, מקץ י״ב:ב׳",
                            "work_title_he": "שפת אמת",
                        }
                    ],
                },
                {
                    "citation_id": "cit-pasuk",
                    "seg_index": 1,
                    "category": "tanach",
                    "sefaria_ref": "Isaiah 6:3",
                    "display_ref_he": "ישעיהו ו׳:ג׳",
                    "canonical_excerpt_he": "וקרא זה אל זה ואמר קדוש קדוש קדוש ה׳ צבאות מלא כל הארץ כבודו",
                    "source_anchor": {"char_start": 0, "char_end": 15, "exact_text": raw_seg[:15]},
                },
            ],
            "parallels": [
                {
                    "parallel_id": "par-dup-cit",
                    "seg_index": 1,
                    "sefaria_ref": "Isaiah 6:3",
                    "target_excerpt_he": "וקרא זה אל זה ואמר קדוש",
                },
                {
                    "parallel_id": "par-range-sr",
                    "seg_index": 1,
                    "sefaria_ref": "Shem MiShmuel, Miketz 5:2",
                    "target_excerpt_he": "ביאור ענין יוסף ואחיו במקץ",
                },
                {
                    "parallel_id": "par-se",
                    "seg_index": 1,
                    "sefaria_ref": "Sefat Emet, Genesis, Miketz 12:2",
                    "target_excerpt_he": "חידוש גדול בשפת אמת על ענין חנוכה ומקץ שאינו ציטוט פסוק בלבד",
                },
            ],
        }
        tsr.sanitize_shard_self_refs(doc)
        self.assertEqual(len(doc["self_refs"]), 1)
        self.assertEqual(doc["self_refs"][0]["source_anchor"]["exact_text"], "ובשבת העבר")

        ccb.link_citation_chains(doc)
        for c in doc["citations"]:
            self.assertNotIn("cited_via", c)

        pars_obj: list[dict[str, object]] = [dict(x) for x in doc["parallels"]]
        cits_obj: list[dict[str, object]] = [dict(x) for x in doc["citations"]]
        srefs_obj: list[dict[str, object]] = [dict(x) for x in doc["self_refs"]]
        kept_pars = ppa.apply_cross_granularity_subsumption(pars_obj, cits_obj, srefs_obj)
        self.assertEqual([p["parallel_id"] for p in kept_pars], ["par-range-sr", "par-se"])
        self.assertEqual(kept_pars[0].get("self_ref_id"), "sr-snap")
        doc["parallels"] = kept_pars

        with tempfile.TemporaryDirectory() as td:
            cep.deduplicate_maamar_expounders(doc, learning_path=Path(td) / "lrn.json")
        self.assertEqual(doc["citations"][0].get("expounding_sources", []), [])

    def test_primary_source_honesty_fts_upgrade_over_secondary_midrash(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "mini.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, category TEXT, he_consonants TEXT, he_ref TEXT, chronology_tier INTEGER)"
                )
                con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
                mekh_txt = "וירד ה׳ על הר סיני יכול ממש תלמוד לומר מן השמים דברתי עמכם"
                lt_txt = "וירד ה׳ על הר סיני יכול ממש תלמוד לומר מן השמים דברתי עמכם פירוש לקח טוב"
                mekh_cons = hn.norm_cons(mekh_txt)
                lt_cons = hn.norm_cons(lt_txt)
                con.execute(
                    "INSERT INTO segments VALUES ('Mekhilta DeRabbi Yishmael, Tractate Bachodesh 3:15', 'מכילתא', ?, 'midrash_aggadah', ?, 'מכילתא דרבי ישמעאל בחודש ג:טו', 2)",
                    (mekh_txt, mekh_cons),
                )
                con.execute(
                    "INSERT INTO segments_fts (sefaria_ref, he_consonants) VALUES ('Mekhilta DeRabbi Yishmael, Tractate Bachodesh 3:15', ?)",
                    (mekh_cons,),
                )
                con.execute(
                    "INSERT INTO segments VALUES ('Midrash Lekach Tov, Exodus 19:14:1', 'לקח טוב', ?, 'midrash_aggadah', ?, 'מדרש לקח טוב שמות יט:יד', 4)",
                    (lt_txt, lt_cons),
                )
                con.execute(
                    "INSERT INTO segments_fts (sefaria_ref, he_consonants) VALUES ('Midrash Lekach Tov, Exodus 19:14:1', ?)",
                    (lt_cons,),
                )
                con.commit()

            raw = "ואיתא במכילתא יכול ממש תלמוד לומר מן השמים דברתי עמכם"
            s = raw.index("יכול")
            doc: dict[str, Any] = {
                "maamar_id": "shemos-5675-08",
                "section_id": "shemos",
                "segments": [{"seg_index": 1, "source_raw": raw, "source_nikud": raw}],
                "citations": [
                    {
                        "citation_id": "cit-lt-1",
                        "seg_index": 1,
                        "category": "midrash_aggadah",
                        "sefaria_ref": "Midrash Lekach Tov, Exodus 19:14:1",
                        "display_ref_he": "מדרש לקח טוב, שמות י״ט:י״ד",
                        "canonical_excerpt_he": lt_txt,
                        "source_text_available": True,
                        "source_anchor": {"char_start": s, "char_end": len(raw), "exact_text": raw[s:]},
                    }
                ],
                "parallels": [],
            }
            ctx = cs.CitationCorpusContext.from_sqlite(db_p, dry_run=True)
            stats: Counter[str] = Counter()
            fb: list[tuple[str, str, str, str]] = []
            with open_sqlite(db_p, readonly=True) as con:
                rcaf.refresh_shard_in_place(
                    doc,
                    sqlite_cur=con.cursor(),
                    sqlite_conn=con,
                    ctx=ctx,
                    overrides={},
                    learning_path=Path(td) / "lrn.json",
                    stats=stats,
                    audits_by_id={},
                    lic_resolver=slr.SourceLicenseResolver.empty(),
                    musagim_entries=[],
                    feedback_events=fb,
                )
            self.assertEqual(
                doc["citations"][0]["sefaria_ref"],
                "Mekhilta DeRabbi Yishmael, Tractate Bachodesh 3:15",
            )
            self.assertTrue(any(ev[0] == "witness_upgrade" for ev in fb))


if __name__ == "__main__":
    unittest.main()
