"""Regression tests for Note 89: Symmetric Right-Edge Alignment, Closed-Loop Adaptive Learning & 47 Vayechi Systemic Fixes."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import detect_typos as dt
import enrich_phase2_apparatus as epa
import nikud_aligner as na
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
from smlib.adaptive_learning import AdaptiveLearningStore, mine_corpus_nikud_and_rt_consensus
from smlib.citation_matcher import (
    close_citation_spans,
    compute_localized_ngram_jaccard,
    recover_trailing_witness_tokens,
    refine_matched_span_edges,
    trim_trailing_dangling_anchor_tail,
)
from smlib.hebrew_norm import extract_conceptual_stems, repair_impossible_phonological_nikud
from smlib.obligation_ledger import is_postpositive_authority_span
from smlib.quote_worthiness import is_generic_cue_or_stock_formula
from smlib.sefaria_client import sefaria_web_url
from source_license_resolver import SourceLicenseResolver


class TestVayechi47SystemicFixes(unittest.TestCase):
    def test_sefaria_commentator_on_bavli_web_url_format(self) -> None:
        self.assertEqual(
            sefaria_web_url("Rashi on Yoma 59a:16:3"),
            "https://www.sefaria.org/Rashi_on_Yoma_59a.16.3",
        )
        self.assertEqual(
            sefaria_web_url("Rashi on Zevachim 62a:8:2"),
            "https://www.sefaria.org/Rashi_on_Zevachim_62a.8.2",
        )
        resolver = SourceLicenseResolver()
        meta = resolver.resolve("sefaria", sefaria_ref="Rashi on Yoma 59a:16:3")
        self.assertEqual(meta.get("source_version_url"), "https://www.sefaria.org/Rashi_on_Yoma_59a.16.3")

    def test_symmetric_right_edge_recovery_and_gloss_clipping(self) -> None:
        raw_eccl = 'וכמ"ש כל אשר תמצא ידך לעשות בכחך עשה מאי בכוחך בעוד שהכח בידך'
        witness_eccl = "כֹּל אֲשֶׁר תִּמְצָא יָדְךָ לַעֲשׂוֹת בְּכֹחֲךָ עֲשֵׂה כִּי אֵין מַעֲשֶׂה"
        cs = raw_eccl.index("כל אשר")
        ce = len(raw_eccl)
        cit_eccl = {
            "citation_id": "cit-eccl",
            "seg_index": 2,
            "category": "tanach",
            "citation_mode": "direct_quote",
            "sefaria_ref": "Ecclesiastes 9:10",
            "canonical_excerpt_he": witness_eccl,
            "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": raw_eccl[cs:ce]},
            "verification": {"status": "verified_exact"},
        }
        close_citation_spans(raw_eccl, [cit_eccl])
        self.assertEqual(cit_eccl["source_anchor"]["exact_text"], "כל אשר תמצא ידך לעשות בכחך עשה")
        raw_hos = "כתיב נדמו עמי מבלי הדעת, כי הדעת הוא החיבור"
        trimmed_hos = trim_trailing_dangling_anchor_tail(
            raw_hos, raw_hos.index("נדמו"), raw_hos.index(" הדעת הוא"), "נדמו עמי מבלי הדעת"
        )
        self.assertEqual(raw_hos[raw_hos.index("נדמו") : trimmed_hos], "נדמו עמי מבלי הדעת")

        raw_br = "דברי המדרש הקיש פרנסה לגאולה מה גאולה בכפלים אף פרנסה בכפלים, ואינו מובן"
        witness_br = "הִקִּישׁ גְּאֻלָּה לְפַרְנָסָה וּפַרְנָסָה לִגְאֻלָּה מַה גְּאֻלָּה כִּפְלַיִם אַף פַּרְנָסָה כִּפְלַיִם"
        cs_br = raw_br.index("הקיש")
        ce_br = raw_br.index("בכפלים,")
        ext_ce = recover_trailing_witness_tokens(raw_br, cs_br, ce_br, witness_br, max_ce=len(raw_br))
        self.assertEqual(raw_br[cs_br:ext_ce], "הקיש פרנסה לגאולה מה גאולה בכפלים אף פרנסה בכפלים")

    def test_contrapositive_negation_left_extension_and_localized_jaccard(self) -> None:
        raw = "דהיינו כל זמן שהי' יעקב אבינו קיים לא נסתם עיניהם ולבם של ישראל, ומשנפטר"
        cit = {
            "citation_id": "cit-test-14",
            "seg_index": 4,
            "category": "parshanut",
            "citation_mode": "direct_quote",
            "sefaria_ref": "Rashi on Genesis 47:28:1",
            "canonical_excerpt_he": "לפי שכיון שנפטר יעקב אבינו נסתמו עיניהם ולבם של ישראל מצרת השעבוד",
            "source_anchor": {
                "char_start": raw.index("נסתם"),
                "char_end": raw.index(", ומשנפטר"),
                "exact_text": "נסתם עיניהם ולבם של ישראל",
            },
            "verification": {"status": "verified_exact"},
        }
        close_citation_spans(raw, [cit])
        self.assertEqual(
            cit["source_anchor"]["exact_text"],
            "כל זמן שהי' יעקב אבינו קיים לא נסתם עיניהם ולבם של ישראל",
        )

        j_loose = compute_localized_ngram_jaccard(
            "שהוא כמו פתח המזבח",
            "מן המפורש - מן הפנימיות שכתוב בהן אל יסוד המזבח אשר פתח אהל מועד והוא יסוד מערבי",
        )
        self.assertLess(j_loose, 0.5)

    def test_conceptual_stems_and_phonological_harauyim(self) -> None:
        stems_248 = extract_conceptual_stems('כל שאין רמ"ח איבריו מרגישין')
        stems_niddah = extract_conceptual_stems("כל שכבת זרע שאין כל גופו מרגיש בה")
        self.assertIn("גפ", stems_248 & stems_niddah)

        stems_yulad = extract_conceptual_stems("בני אתה אני היום ילדתיך")
        stems_holid = extract_conceptual_stems("היינו שהולידו בכח הנשמה")
        self.assertTrue({"ילד", "ולד"} & stems_yulad & stems_holid)

        self.assertEqual(repair_impossible_phonological_nikud("הַרְאוּיָם"), "הָרְאוּיִם")

    def test_fused_postpositive_cues_and_metalanguage_filter(self) -> None:
        raw = 'שעיר של ר"ח [ובזה"ז ע"י הזכרת הקרבן] נסתלק הסט"א כבזוה"ק, וע"כ'
        cs = raw.index('כבזוה"ק')
        ce = cs + len('כבזוה"ק')
        is_post, cue_cs = is_postpositive_authority_span(raw, cs, ce)
        self.assertTrue(is_post)
        self.assertEqual(cue_cs, cs)
        self.assertTrue(is_generic_cue_or_stock_formula("דחדא מילתא הוא"))

    def test_proclitic_swap_girsa_and_rashei_tevos_and_geresh_typos(self) -> None:
        diff = epa.compute_girsa_word_diff(
            "כמים הללו הפוחזים במרוצתם",
            "כמים הללו הפוחזים למרוצתם",
        )
        self.assertEqual(diff.heuristic_kind, "alternative_girsa")

        sample_gc = (
            'כי הלב הוא הג"ע שבאדם והעינים הם שערי ג"ע, וכמו שיש חומות ושערים לג"ע, '
            'וזמנים מקודשים דהיינו שבתות ויו"ט, ויש לומר דה"ט דהמנהג, וכל מעשיו אפו\' הגשמיים, '
            'והמושכים לע"ז ג"ע ושפ"ד.'
        )
        rts = rtr.extract_rashei_tevos(sample_gc, maamar_id="t", seg_index=1, contextual_overrides={})
        exp_list = [(it["abbr"], it["expanded_he"]) for it in rts]
        self.assertIn(('הג"ע', "הגן עדן"), exp_list)
        self.assertIn(('ג"ע', "גן עדן"), exp_list)
        self.assertIn(('לג"ע', "לגן עדן"), exp_list)
        self.assertIn(('ויו"ט', "וימים טובים"), exp_list)
        self.assertIn(('דה"ט', "דהיינו טעמא"), exp_list)
        self.assertIn(("אפו'", "אפילו (דפוס: אפו')"), exp_list)
        self.assertIn(('ג"ע', "גילוי עריות"), exp_list)

        self.assertTrue(na.should_skip_token_nikud("אפו'"))
        self.assertTrue(na.should_skip_token_nikud("שאפו'"))
        typos = dt.find_geresh_ocr_swap_typos_in_text("וכל מעשיו אפו' הגשמיים עד שאפו' עון זוטא")
        self.assertEqual(len(typos), 2)
        self.assertEqual(typos[0]["suggested_he"], "אפי'")
        self.assertEqual(typos[0]["suggested_nikud"], "אֲפִי'")
        self.assertEqual(typos[1]["suggested_he"], "שאפי'")
        self.assertEqual(typos[1]["suggested_nikud"], "שֶׁאֲפִי'")

    def test_proclitic_nikud_propagation_valency_and_adaptive_consensus(self) -> None:
        seg_recs = [
            {
                "seg_index": 5,
                "raw_words": ["דהיינו", "זכור", "ושמור", "שבשבת", "דשמור", "גורם", "וזכור", "הוא"],
                "choices": ["דְּהַיְינוּ", "זָכוֹר", "וְשָׁמוֹר", "שֶׁבְּשַׁבָּת", "דְּשִׁמּוּר", "גּוֹרֵם", "וְזָכוּר", "הוּא"],
                "layer_tags": ["existing"] * 8,
            },
            {
                "seg_index": 6,
                "raw_words": ["מה", "גאולה", "בכפלים", "מהו", "הכפלים,"],
                "choices": ["מָה", "גְּאוּלָּה", "בְּכִפְלַיִם", "מַהוּ", "הַכְּפָלִים,"],
                "layer_tags": ["sefaria_overlay", "sefaria_overlay", "sefaria_overlay", "existing", "existing"],
            },
        ]
        n_prop = rnh.propagate_canonical_vocalization_in_maamar(seg_recs, mid="vayechi-5674-01")
        self.assertGreaterEqual(n_prop, 3)
        self.assertEqual(seg_recs[0]["choices"][4], "דְּשָׁמוֹר")
        self.assertEqual(seg_recs[0]["choices"][6], "וְזָכוֹר")
        self.assertEqual(seg_recs[1]["choices"][4], "הַכִּפְלַיִם,")

        raw_val = ["ולפי", "דברנו", "שנכנס", "ללב", "ישראל", "הזיין", "לפני'", "ולאחרי'"]
        choices_val = ["וּלְפִי", "דִּבַּרְנוּ", "שֶׁנִּכְנַס", "לַלֵּב", "יִשְׂרָאֵל", "הַזַּיִין", "לִפְנֵי'", "וּלְאַחֲרֶי'"]
        tags_val = ["existing"] * len(raw_val)
        rnh.apply_collocation_guardrails(raw_val, [[] for _ in raw_val], choices_val, tags_val, rules=[])
        self.assertEqual(choices_val[1], "דְּבָרֵנוּ")
        self.assertEqual(choices_val[3], "לְלֵב")
        self.assertEqual(choices_val[6], "לְפָנֶי'")

        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            docs = [
                {
                    "maamar_id": f"m-{idx}",
                    "segments": [
                        {
                            "source_raw": 'והעינים הם שערי ג"ע שבאדם',
                            "source_nikud": "וְהָעֵינַיִם הֵם שַׁעֲרֵי הַכִּפְלַיִם",
                            "rashei_tevos": [
                                {"char_start": 16, "char_end": 19, "abbr": 'ג"ע', "expanded_he": "גן עדן"}
                            ],
                        }
                    ],
                }
                for idx in (1, 2, 3)
            ]
            n_nk, n_rt = mine_corpus_nikud_and_rt_consensus(docs, store, run_id="unit_test_consensus")
            self.assertGreaterEqual(n_nk, 2)
            self.assertGreaterEqual(n_rt, 2)
            self.assertEqual(store.lookup_rt_context_prior('לג"ע', prev_tok="שערי"), "לגן עדן")

    def test_four_new_adaptive_frontiers(self) -> None:
        from smlib.adaptive_patterns import get_effective_pattern_tokens
        from smlib.obligation_ledger import mine_and_record_note88_pattern_feedback
        import temporal_selfref_resolver as tsr

        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "frontiers_learning.json"
            store = AdaptiveLearningStore.load(lp)

            # Frontier 1 (post-verse diyuk cue mining) + Frontier 2 (coordinated authority pairs) + Frontier 4 (anaphoric selfref cues)
            docs = []
            for idx in (1, 2, 3):
                raw_seg = (
                    "במדרש תולדות ויצא הראשון אדמוני כלו כאדרת שער לשון אדרת מפוזר, "
                    "וכבר פרשנו בפרשתו את הענין, "
                    'ובזוה"ק ובאר"י ז"ל שהוא התגלות אורות גדולות מאד'
                )
                docs.append(
                    {
                        "maamar_id": f"vayechi-567{idx}-01",
                        "section_id": "vayechi",
                        "segments": [{"seg_index": 1, "source_raw": raw_seg, "source_nikud": "", "rashei_tevos": []}],
                        "citations": [
                            {
                                "citation_id": f"c-v-{idx}",
                                "seg_index": 1,
                                "category": "tanach",
                                "sefaria_ref": "Genesis 25:25",
                                "canonical_excerpt_he": "ויצא הראשון אדמוני כלו כאדרת שער",
                                "source_text_available": True,
                                "source_anchor": {
                                    "char_start": raw_seg.index("ויצא"),
                                    "char_end": raw_seg.index(" לשון אדרת"),
                                    "exact_text": "ויצא הראשון אדמוני כלו כאדרת שער",
                                },
                            },
                            {
                                "citation_id": f"c-z-{idx}",
                                "seg_index": 1,
                                "category": "zohar_kabbalah",
                                "sefaria_ref": "Zohar, Beshalach 13:160",
                                "source_text_available": True,
                                "source_anchor": {
                                    "char_start": raw_seg.index('ובזוה"ק'),
                                    "char_end": raw_seg.index('ובזוה"ק') + len('ובזוה"ק'),
                                    "exact_text": 'ובזוה"ק',
                                },
                            },
                            {
                                "citation_id": f"c-a-{idx}",
                                "seg_index": 1,
                                "category": "zohar_kabbalah",
                                "sefaria_ref": "Sha'ar HaKavanot, Sermons on Passover 12:4",
                                "source_text_available": True,
                                "source_anchor": {
                                    "char_start": raw_seg.index("שהוא התגלות"),
                                    "char_end": len(raw_seg),
                                    "exact_text": "שהוא התגלות אורות גדולות מאד",
                                },
                            },
                        ],
                        "self_refs": [
                            {
                                "self_ref_id": f"sr-{idx}",
                                "seg_index": 1,
                                "target_maamar_id": "toldos-5671-01",
                                "source_anchor": {
                                    "char_start": raw_seg.index("וכבר פרשנו"),
                                    "char_end": raw_seg.index(" את הענין"),
                                    "exact_text": "וכבר פרשנו בפרשתו",
                                },
                            }
                        ],
                    }
                )
            mine_and_record_note88_pattern_feedback(docs, store, run_id="f1_run")
            mine_corpus_nikud_and_rt_consensus(docs, store, run_id="f24_run")
            store.save()

            self.assertIn("לשון", get_effective_pattern_tokens("verse_quote_gloss_stop_cues_he", store))
            self.assertIn(
                "Zohar, Beshalach 13:160",
                store.get_coordinated_pair_partners(["Sha'ar HaKavanot, Sermons on Passover 12:4"]),
            )
            self.assertIn("בפרשתו", store.get_learned_anaphoric_section_cues())
            cues = tsr.extract_self_ref_cues(
                "במדרש תולדות ויצא הראשון אדמוני וכבר פרשנו בפרשתו בענין זה",
                "vayechi",
                learning_path=lp,
            )
            self.assertTrue(any(c.target_sections == ["toldos"] for c in cues))

            # Frontier 3 (rare Piotrkow geresh print-swap mining)
            geresh_docs = [
                {
                    "maamar_id": f"g-{k}",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": ("אפי' " * 12) + ("תוס' " * 20) + ("חוס'" if k <= 3 else ""),
                        }
                    ],
                }
                for k in range(1, 5)
            ]
            n_g = dt.mine_rare_geresh_ocr_swaps_to_learning(geresh_docs, store, run_id="f3_run")
            self.assertGreaterEqual(n_g, 3)
            self.assertIn("חוס'", get_effective_pattern_tokens("geresh_typo_watchlist", store))

    def test_refine_matched_span_edges_persisted_witness_upgrade_and_selfref_isolation(self) -> None:
        import sqlite3
        import citation_chain_builder as ccb
        import temporal_selfref_resolver as tsr

        # 1. Symmetric refine_matched_span_edges (left particle + right witness tokens + post-comma trim)
        raw_sym = "כמו שכתוב לא יסור שבט מיהודה ומחקק מבין רגליו, כי זהו מלכות"
        wit_sym = "לֹא־יָסוּר שֵׁבֶט מִיהוּדָה וּמְחֹקֵק מִבֵּין רַגְלָיו עַד כִּי־יָבֹא שִׁילֹה"
        r_cs, r_ce = refine_matched_span_edges(
            raw_sym,
            raw_sym.index("יסור"),
            raw_sym.index("מיהודה") + len("מיהודה"),
            wit_sym,
        )
        self.assertEqual(raw_sym[r_cs:r_ce], "לא יסור שבט מיהודה ומחקק מבין רגליו")

        # 2. Persisted record_witness_upgrade on explicit temp learning_path + isolated harvest_high_confidence_selfrefs
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "learning.json"
            con = sqlite3.connect(":memory:")
            con.execute(
                "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, category TEXT, he_text TEXT, he_consonants TEXT, he_ref TEXT, word_count INTEGER)"
            )
            con.execute(
                "CREATE VIRTUAL TABLE segments_fts USING fts5(he_consonants, content='segments', content_rowid='rowid')"
            )
            con.execute(
                "CREATE TABLE shem_mishmuel_corpus (unit_ref TEXT PRIMARY KEY, maamar_id TEXT, section_id TEXT, section_title_he TEXT, year_he TEXT, year_num INTEGER, seg_index INTEGER, sefaria_url TEXT, he_text TEXT, he_consonants TEXT, he_ref TEXT, word_count INTEGER)"
            )
            rows_seg = [
                (
                    "Rashi on Yoma 59a:16:3",
                    "https://www.sefaria.org/Rashi_on_Yoma_59a.16.3",
                    "parshanut",
                    "מן המפורש אל יסוד המזבח אשר פתח אהל מועד",
                    "מנ המפורש אל יסוד המזבח אשר פתח אהל מועד",
                    'רש"י על יומא נ״ט ע״א',
                    10,
                ),
                (
                    "Rashi on Zevachim 62a:8:2",
                    "https://www.sefaria.org/Rashi_on_Zevachim_62a.8.2",
                    "parshanut",
                    "ובכבש כתיב אל פני המזבח והוא הכבש שהוא פניו של מזבח מחמת שהפתח שם",
                    "ובכבש כתיב אל פני המזבח והוא הכבש שהוא פניו של מזבח מחמת שהפתח שמ",
                    'רש"י על זבחים ס״ב ע״א',
                    14,
                ),
            ]
            for r in rows_seg:
                cur_ins = con.execute("INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?, ?)", r)
                con.execute("INSERT INTO segments_fts(rowid, he_consonants) VALUES (?, ?)", (cur_ins.lastrowid, r[4]))
            con.execute(
                "INSERT INTO shem_mishmuel_corpus VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "Shem MiShmuel, Toldot 6:5",
                    "toldos-5675-01",
                    "toldos",
                    "תולדות",
                    'תרע"ה',
                    5675,
                    5,
                    "https://www.sefaria.org/Shem_MiShmuel,_Toldot.6.5",
                    "בענין עשו ויצא הראשון אדמוני כלו כאדרת שער במדרש מפוזר ומפורד כאדרת פירוש שכוחותיו של עשו היו מפוזרין ומפורדין בלא אחדות פנימית לעומת יעקב שהיה מרכבה שלימה",
                    "בענינ עשו ויצא הראשונ אדמוני כלו כאדרת שער במדרש מפוזר ומפורד כאדרת פירוש שכוחותיו של עשו היו מפוזרינ ומפורדינ בלא אחדות פנימית לעומת יעקב שהיה מרכבה שלימה",
                    "שם משמואל, תולדות ו׳:ה׳",
                    27,
                ),
            )
            con.commit()

            for i_mid in range(1, 3):
                raw_s5 = 'גבי פני המזבח משום שהכבש בדרומית שהוא הכבש ופירש"י שהוא כמו פתח המזבח'
                doc_s5 = {
                    "maamar_id": f"test-vayechi-5674-0{i_mid}",
                    "segments": [{"seg_index": 5, "source_raw": raw_s5}],
                    "citations": [
                        {
                            "citation_id": f"cit-s5-{i_mid}",
                            "seg_index": 5,
                            "category": "parshanut",
                            "citation_mode": "paraphrase",
                            "source_provider": "sefaria",
                            "sefaria_ref": "Rashi on Yoma 59a:16:3",
                            "display_ref_he": 'רש"י על יומא נ״ט ע״א',
                            "canonical_excerpt_he": "מן המפורש אל יסוד המזבח אשר פתח אהל מועד",
                            "source_anchor": {
                                "char_start": raw_s5.index("שהוא כמו"),
                                "char_end": len(raw_s5),
                                "exact_text": "שהוא כמו פתח המזבח",
                            },
                            "verification": {"status": "verified_paraphrase"},
                        }
                    ],
                }
                ch_u = ccb.repair_wrong_witness_citations(
                    doc_s5, con.cursor(), audits_by_id={}, lic_resolver=None, learning_path=lp
                )
                self.assertTrue(ch_u)
                self.assertEqual(doc_s5["citations"][0]["sefaria_ref"], "Rashi on Zevachim 62a:8:2")

            reloaded = AdaptiveLearningStore.load(lp)
            self.assertEqual(
                reloaded.get_learned_witness_upgrades().get("Rashi on Yoma 59a:16:3"),
                "Rashi on Zevachim 62a:8:2",
            )

            # Isolated custom anaphoric cue in temp `store` used by harvest_high_confidence_selfrefs
            for m_k in ("m-a", "m-b"):
                reloaded.record_anaphoric_section_cue(
                    "בסדרתו", source_id=m_k, run_id="iso_sr", example="וכבר פרשנו בסדרתו"
                )
            reloaded.save()
            sr_shards = {
                "vayechi-5677-02": {
                    "maamar_id": "vayechi-5677-02",
                    "section_id": "vayechi",
                    "year_num": 5677,
                    "provenance": {"sefaria_ref": "Shem MiShmuel, Vayechi 8:2"},
                    "segments": [
                        {
                            "seg_index": 2,
                            "source_raw": "במדרש תולדות ויצא הראשון אדמוני כלו כאדרת שער מפוזר ומפורד כאדרת וכבר פרשנו בסדרתו שכוחותיו של עשו היו מפוזרין ומפורדין בלא אחדות פנימית.",
                        }
                    ],
                    "self_refs": [],
                }
            }
            n_sr, sr_mids = tsr.harvest_high_confidence_selfrefs(sr_shards, con, store=reloaded)
            self.assertEqual(n_sr, 1)
            self.assertEqual(sr_mids, {"vayechi-5677-02"})
            self.assertEqual(
                sr_shards["vayechi-5677-02"]["self_refs"][0]["target_unit_ref"], "Shem MiShmuel, Toldot 6:5"
            )
            con.close()

    def test_dialogue_speaker_continuation_laminar_clamping_and_bracket_split(self) -> None:
        from smlib.chronology import TIER_RISHONIM, classify_witness_chronology
        from smlib.editorial_sync import sync_shard_editorial

        # Item 32: Zohar dialogue continuation across embedded speaker bridge (`ר' יהודה אמר דכדין נחתא...`)
        raw_z = (
            'ובזוה"ק (רט"ז:) רבי יעקב אמר בשעתא דמית יעקב אסתימו עיניהם דישראל '
            "ר' יהודה אמר דכדין נחתא לגלותא ואשתעבידו בהון, ויש לדקדק"
        )
        wit_z = "רִבִּי יַעֲקֹב אָמַר בְּשַׁעְתָּא דְּמִית יַעֲקֹב אִסְתִּימוּ עֵינֵיהוֹן דְּיִשְׂרָאֵל. רִבִּי יְהוּדָה אָמַר דִּכְדֵין נָחֲתוּ לְגָלוּתָא וְאִשְׁתַּעְבִּידוּ בְּהוֹן."
        cs_z = raw_z.index("רבי יעקב")
        ce_z = raw_z.index(" ר' יהודה")
        ext_z = recover_trailing_witness_tokens(raw_z, cs_z, ce_z, wit_z, max_ce=len(raw_z))
        self.assertEqual(
            raw_z[cs_z:ext_z],
            "רבי יעקב אמר בשעתא דמית יעקב אסתימו עיניהם דישראל ר' יהודה אמר דכדין נחתא לגלותא ואשתעבידו בהון",
        )

        # Whole-word contrapositive guard (`שכל זמן` must never slice mid-word at `כל זמן`) + laminar parent/child clamp
        raw_c = "אמרו שכל זמן שהי' יעקב אבינו קיים לא נסתם עיניהם ולבם של ישראל, ומשנפטר"
        cits_c = [
            {
                "citation_id": "cit-contra",
                "seg_index": 4,
                "category": "parshanut",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Rashi on Genesis 47:28:1",
                "canonical_excerpt_he": "לפי שכיון שנפטר יעקב אבינו נסתמו עיניהם ולבם של ישראל מצרת השעבוד",
                "source_anchor": {
                    "char_start": raw_c.index("נסתם"),
                    "char_end": raw_c.index(", ומשנפטר"),
                    "exact_text": "נסתם עיניהם ולבם של ישראל",
                },
                "verification": {"status": "verified_exact"},
            }
        ]
        close_citation_spans(raw_c, cits_c)
        self.assertEqual(
            cits_c[0]["source_anchor"]["exact_text"],
            "שכל זמן שהי' יעקב אבינו קיים לא נסתם עיניהם ולבם של ישראל",
        )

        # Item 5: Yalkut Shimoni classified as TIER_RISHONIM anthology so primary Midrash Rabbah supersedes it
        self.assertEqual(
            classify_witness_chronology("Yalkut Shimoni on Torah 157:1", "midrash_aggadah")[0],
            TIER_RISHONIM,
        )

        # Item 18: space before depth-0 `[ולפי האמור ...]` splits 2,600-char segment into 3 balanced sub-segments
        s1 = "א " * 640 + "סיום א, ולפי דרכנו יובן "
        s2 = "ב " * 310 + "ואינו נאבד מאומה "
        s3 = "[ולפי האמור יש לומר " + "ג " * 340 + "] ומעתה יובן סיום."
        doc_sp = {
            "maamar_id": "t-sp",
            "segments": [{"seg_index": 3, "source_raw": s1 + s2 + s3, "editorial": {}}],
            "citations": [],
        }
        sync_shard_editorial(doc_sp, create_if_missing=True)
        self.assertEqual(len(doc_sp["segments"][0]["editorial"].get("sub_segments") or []), 3)

    def test_cross_year_matrix_stratified_truncation_preserves_calendar_bridges_and_maamar_coverage(self) -> None:
        from smlib.cross_year import build_cross_year_matrix
        from typing import Any

        shards: dict[str, Any] = {}
        # 6 opening_anchor groups across miketz-5671 / miketz-5672
        for idx in range(1, 7):
            for yr_i, yr_he in ((5671, 'תרע"א'), (5672, 'תרע"ב')):
                mid = f"miketz-{yr_i}-0{idx}"
                cits = [
                    {
                        "citation_id": f"c-{mid}",
                        "seg_index": 1,
                        "usage_role": "opening_catalyst",
                        "sefaria_ref": f"Genesis 41:{idx}",
                        "display_ref_he": f"בראשית מ״א:{idx}",
                        "source_anchor": {"char_start": 0, "char_end": 8, "exact_text": "ויהי מקץ"},
                    }
                ]
                if idx == 1 and yr_i == 5672:
                    cits.append(
                        {
                            "citation_id": "c-mk-br",
                            "seg_index": 1,
                            "usage_role": "supporting_proof",
                            "sefaria_ref": "Genesis 2:1",
                            "display_ref_he": "בראשית ב׳:א׳",
                            "source_anchor": {"char_start": 0, "char_end": 8, "exact_text": "ויהי מקץ"},
                        }
                    )
                shards[mid] = {
                    "maamar_id": mid,
                    "section_id": "miketz",
                    "title": {"header_he": f"דרוש מקץ {idx}"},
                    "year": {"numeric": yr_i, "hebrew": yr_he},
                    "segments": [{"seg_index": 1, "source_raw": "ויהי מקץ שנתיים ימים"}],
                    "citations": cits,
                }
        # Plus 1 calendar_bridge high_idf_anchor group connecting vayeshev-5671-01 <-> miketz-5672-01
        shards["vayeshev-5671-01"] = {
            "maamar_id": "vayeshev-5671-01",
            "section_id": "vayeshev",
            "title": {"header_he": "יוסף כבחינת שבת"},
            "year": {"numeric": 5671, "hebrew": 'תרע"א'},
            "segments": [{"seg_index": 1, "source_raw": "ויכלו השמים והארץ"}],
            "citations": [
                {
                    "citation_id": "c-vs-br",
                    "seg_index": 1,
                    "usage_role": "supporting_proof",
                    "sefaria_ref": "Genesis 2:1",
                    "display_ref_he": "בראשית ב׳:א׳",
                    "source_anchor": {"char_start": 0, "char_end": 11, "exact_text": "ויכלו השמים"},
                }
            ],
        }
        mat = build_cross_year_matrix(shards, max_groups=4)
        self.assertEqual(len(mat.groups), 4)
        self.assertIn("vayeshev-5671-01", mat.maamar_to_groups)
        self.assertGreaterEqual(len(mat.calendar_bridges), 1)


if __name__ == "__main__":
    unittest.main()
