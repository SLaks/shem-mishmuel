"""Offline regression tests for Note 111 (Wave 13 audit, Code Review Round 5 & commentator closure)."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import citation_chain_builder as ccb
import prepare_citation_review_packets as pcrp
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import shard_finalizer as sf
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    is_plausible_rt_expansion,
    mine_authority_grounded_nikud_collocations,
)
from smlib.corpus_quote_memory import count_predicative_quote_memory_stems, find_memory_quote_matches
from smlib.hebrew_norm import TRIPLE_PROCLITICS, point_proclitic_prefix
from smlib.hebrew_text import canonicalize_pointed_hebrew_key, normalize_pointed_hebrew_surface, strip_diacritics
from smlib.io import open_sqlite
from smlib.nikud_audit import repair_contextual_morph_nikud_token, scan_segment_nikud_defects

ROOT = Path(__file__).resolve().parents[2]


def _build_mini_sqlite(db_path: Path) -> None:
    with open_sqlite(db_path) as con:
        con.executescript(
            """
            CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                sefaria_url TEXT,
                category TEXT,
                he_text TEXT,
                he_consonants TEXT,
                he_ref TEXT
            );
            CREATE TABLE seg_he_refs (
                sefaria_ref TEXT PRIMARY KEY,
                he_ref TEXT
            );
            CREATE VIRTUAL TABLE segments_fts USING fts5(
                he_consonants,
                content='segments',
                content_rowid='rowid'
            );
            """
        )
        rows = [
            (
                "Chidushei HaRashba on Taanit 15a:1",
                "https://www.sefaria.org/Chidushei_HaRashba_on_Taanit.15a.1",
                "rishonim",
                "אור זרוע לצדיק – פירש רש״י דישרים עדיפי מצדיקים ואינו מחוור אלא צדיקים עדיפי מישרים",
                "אור זרוע לצדיק פירש רשי דישרים עדיפי מצדיקים ואינו מחוור אלא צדיקים עדיפי מישרים",
                "חידושי הרשב״א על תענית ט״ו ע״א",
            ),
            (
                "Kiddushin 62b",
                "https://www.sefaria.org/Kiddushin.62b",
                "bavli",
                "אמר אביי רבי אליעזר בן יעקב ורבי ורבי מאיר כולהו סבירא להו אדם מקנה דבר שלא בא לעולם",
                "אמר אביי רבי אליעזר בן יעקב ורבי ורבי מאיר כולהו סבירא להו אדם מקנה דבר שלא בא לעולם",
                "קידושין ס״ב ע״ב",
            ),
            (
                "Rashi on Exodus 15:1:1",
                "https://www.sefaria.org/Rashi_on_Exodus.15.1.1",
                "rishonim",
                "אָז יָשִׁיר מֹשֶׁה – הַיּוּ״ד עַל שֵׁם הַמַּחֲשָׁבָה נֶאֶמְרָה",
                "אז ישיר משה היוד על שם המחשבה נאמרה",
                "רש״י על שמות ט״ו:א׳:א׳",
            ),
            (
                "Zephaniah 1:12",
                "https://www.sefaria.org/Zephaniah.1.12",
                "tanach",
                "אֲחַפֵּשׂ אֶת יְרוּשָׁלִַם בַּנֵּרוֹת",
                "אחפש את ירושלים בנרות",
                "צפניה א׳:י״ב",
            ),
            (
                "Pesikta Rabbati 8:4",
                "https://www.sefaria.org/Pesikta_Rabbati.8.4",
                "midrash_aggadah",
                "אחפש את ירושלים בנרות משל למה הדבר דומה לבדיקת חמץ לאור הנר וכן בנרות חנוכה",
                "אחפש את ירושלים בנרות משל למה הדבר דומה לבדיקת חמץ לאור הנר וכן בנרות חנוכה",
                "פסיקתא רבתי ח׳:ד׳",
            ),
            (
                "Zohar, Tzav 8:1",
                "https://www.sefaria.org/Zohar,_Tzav.8.1",
                "zohar_kabbalah",
                "בין עול מלכות שמים דתפילין שבת פטורה מעול מלכות שמים",
                "בין עול מלכות שמים דתפילין שבת פטורה מעול מלכות שמים",
                "זוהר, צו ח׳:א׳",
            ),
            (
                "Genesis 1:28",
                "https://www.sefaria.org/Genesis.1.28",
                "tanach",
                "פְּרוּ וּרְבוּ וּמִלְאוּ אֶת הָאָרֶץ",
                "פרו ורבו ומלאו את הארץ",
                "בראשית א׳:כ״ח",
            ),
            (
                "Shabbat 21b:8",
                "https://www.sefaria.org/Shabbat.21b.8",
                "bavli",
                "תנו רבנן נר חנוכה מצוה להניחה על פתח ביתו מבחוץ",
                "תנו רבנן נר חנוכה מצוה להניחה על פתח ביתו מבחוץ",
                "שבת כ״א ע״ב",
            ),
        ]
        con.executemany(
            "INSERT INTO segments (sefaria_ref, sefaria_url, category, he_text, he_consonants, he_ref) VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        con.execute("INSERT INTO segments_fts(segments_fts) VALUES ('rebuild')")
        con.commit()


class TestWave13AndCodeReview5Fixes(unittest.TestCase):
    def test_triple_proclitic_parity_and_bgdkft_lenition(self) -> None:
        lex_doc = json.loads((ROOT / "web" / "matching-lexicon.json").read_text(encoding="utf-8"))
        web_triples = set(lex_doc["proclitics"]["triple"])
        self.assertIn("דכש", TRIPLE_PROCLITICS)
        self.assertIn("שכש", TRIPLE_PROCLITICS)
        self.assertEqual(web_triples, set(TRIPLE_PROCLITICS))

        self.assertEqual(point_proclitic_prefix("דכש", "הָאָדָם"), "דִּכְשֶׁהָאָדָם")
        self.assertEqual(point_proclitic_prefix("ל", "דַּעַת"), "לְדַעַת")
        self.assertEqual(point_proclitic_prefix("ב", "דַּעַת"), "בְּדַעַת")
        self.assertEqual(point_proclitic_prefix("ו", "גַּדֵּל"), "וְגַדֵּל")

    def test_nikud_collocation_miner_skips_geresh_truncations_and_sets_allow_proclitics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            shards = [
                {
                    "maamar_id": f"test-567{k}-01",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_nikud": ("יִחְיֶ' אוֹתוֹ וְיִחְיֶ' אוֹתוֹ בָּאָרֶץ הַקְּדוֹשָׁה בְּאָרֶץ אַחֶרֶת בְּאָרֶץ רְחוֹקָה"),
                        }
                    ],
                }
                for k in (1, 2, 3)
            ]
            mine_authority_grounded_nikud_collocations(
                shards,
                store,
                sqlite_path=Path(tmp) / "nonexistent.sqlite",
                rules_path=Path(tmp) / "nonexistent_rules.json",
                run_id="test_cr5_miner",
            )
            active = store.get_active_payloads("nikud", "learned_collocation_rules")
            stems = {str(p.get("stem")) for p in active.values()}
            self.assertNotIn("יחי", stems)
            self.assertNotIn("ויחי", stems)
            for pay in active.values():
                if pay.get("stem") == "בארץ":
                    self.assertFalse(pay.get("allow_proclitics", True))

    def test_hitpael_infinitive_law_n1_and_coordinated_fs_law_n10_and_geresh_nikud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "learning.json"
            res_hit = repair_contextual_morph_nikud_token(
                "בְּהִתְחַזְּקוּ",
                "בהתחזקו",
                "להיות",
                "בקדושה",
                learning_path=lp,
            )
            self.assertIsNotNone(res_hit)
            assert res_hit is not None
            self.assertEqual(res_hit[0], normalize_pointed_hebrew_surface("בְּהִתְחַזְּקוֹ"))
            self.assertEqual(strip_diacritics(res_hit[0]), "בהתחזקו")

            res_fs = repair_contextual_morph_nikud_token(
                "נִתְפַּעַלְתְּ",
                "נתפעלת",
                "שהנפש",
                "ומהללת",
                learning_path=lp,
            )
            self.assertIsNotNone(res_fs)
            assert res_fs is not None
            self.assertEqual(res_fs[0], normalize_pointed_hebrew_surface("נִתְפַּעֶלֶת"))

            raw_words = ["דִּכְשֶׁהֻאֲדַם", "חָשְׁבוּ", "שְׁמָהּ'", "יָבוֹא", "אֵלֶי'", "הַנָּבִיא", "וְקִרְאוּ", "אֵלֶי'"]
            choices = list(raw_words)
            tags = ["dicta"] * len(raw_words)
            rnh.apply_collocation_guardrails(
                [strip_diacritics(w) for w in raw_words],
                [[] for _ in raw_words],
                choices,
                tags,
                rules=[],
                learned_bigrams=[],
                learned_malformed={},
                learned_canonicals={},
                learning_path=lp,
            )
            self.assertEqual(choices[0], "דִּכְשֶׁהָאָדָם")
            self.assertEqual(choices[2], "שֶׁמֵּה'")
            self.assertEqual(choices[4], "אֵלִיָּ'")
            self.assertEqual(choices[7], "אֵלֶי'")

            defects = scan_segment_nikud_defects(
                {
                    "seg_index": 1,
                    "source_raw": "חשבו שמה' היתה זאת ואחכ יבוא אלי' הנביא",
                    "source_nikud": "חָשְׁבוּ שְׁמָהּ' הָיְתָה זֹאת ואחכ יָבוֹא אֵלֶי' הַנָּבִיא",
                },
                learning_path=lp,
                rules_path=Path(tmp) / "empty_rules.json",
            )
            trap_details_key = canonicalize_pointed_hebrew_key(" | ".join(d.detail for d in defects))
            self.assertIn(canonicalize_pointed_hebrew_key("שְׁמָהּ'"), trap_details_key)
            self.assertIn(canonicalize_pointed_hebrew_key("אֵלֶי' הַנָּבִיא"), trap_details_key)

    def test_contextual_rashei_tevos_shovavim_tat_and_sixty_ribbo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "learning.json"
            rts_tat = rtr.extract_rashei_tevos(
                'בימי השובבים ת"ת עוסקין בתיקון לעומת עסק הת"ת כל השנה',
                maamar_id="vayechi-5681-03",
                seg_index=3,
                contextual_overrides={},
                learning_path=lp,
            )
            by_pos = {rt["char_start"]: rt["expanded_he"] for rt in rts_tat}
            vals = list(by_pos.values())
            self.assertIn("תרומה תצוה", vals)
            self.assertIn("התלמוד תורה", vals)

            rts_sixty = rtr.extract_rashei_tevos(
                "בנשמות הס' רבוא ישראל ובס' אלף",
                maamar_id="vayechi-5673-01",
                seg_index=6,
                contextual_overrides={},
                learning_path=lp,
            )
            exps = [rt["expanded_he"] for rt in rts_sixty]
            self.assertEqual(exps, ["הששים", "ובששים"])
            self.assertTrue(is_plausible_rt_expansion("הס'", "הששים", learning_path=lp))
            self.assertTrue(is_plausible_rt_expansion("בס'", "בששים", learning_path=lp))

    def test_quote_memory_kriat_yam_suf_and_shalach_yad_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "learning.json"
            self.assertLess(count_predicative_quote_memory_stems("בקריעת ים סוף", learning_path=lp), 2)

        mem_doc = {
            "entries": [
                {
                    "stems": ["יהד", "שלח", "יספ"],
                    "sefaria_ref": "Genesis 46:28",
                    "default_role": "proof_text",
                    "sample_he": "ואת יהודה שלח לפניו אל יוסף להורות לפניו גשנה",
                }
            ],
            "core_stem_entries": [],
            "skipgram_postings": {},
        }
        hits = find_memory_quote_matches("ויבוא לחשוד את יהודה ששלח יד ביוסף", mem_doc)
        self.assertEqual([h[2] for h in hits], [])

    def test_commentator_rescues_authority_overrides_and_stale_cid_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "mini.sqlite"
            _build_mini_sqlite(db_p)
            self.assertIn("Chidushei HaRashba on ", ccb.match_commentator_en_prefixes('חידושי הרשב"א על תענית'))
            self.assertIn("Mizrachi, ", ccb.match_commentator_en_prefixes("מזרחי על התורה"))

            with open_sqlite(db_p, readonly=True) as con:
                cur = con.cursor()
                # 1) Rashba single-d Bavli commentator rescue
                r1 = ccb._resolve_structured_external_locus_from_sqlite(
                    'חידושי הרשב"א על תענית ט״ו ע״א',
                    'וברשב"א כתב דצדיקים עדיפי מישרים',
                    0,
                    24,
                    'וברשב"א כתב דצדיקים עדיפי',
                    ccb.match_commentator_en_prefixes('חידושי הרשב"א על תענית'),
                    cur,
                )
                self.assertIsNotNone(r1)
                assert r1 is not None
                self.assertEqual(r1[0], "Chidushei HaRashba on Taanit 15a:1")

                # 2) Explicit בש"ס קידושין (ס"ב:) overriding mislabeled External:תוספות על קידושין
                r2 = ccb._resolve_structured_external_locus_from_sqlite(
                    "תוספות על קידושין",
                    'כידוע בדין אין אדם מקנה דבר שלא בא לעולם בש"ס קידושין (ס"ב:)',
                    41,
                    60,
                    'בש"ס קידושין (ס"ב:)',
                    ccb.match_commentator_en_prefixes("תוספות על קידושין"),
                    cur,
                )
                self.assertIsNotNone(r2)
                assert r2 is not None
                self.assertEqual(r2[0], "Kiddushin 62b")

                # 3) Parsha בשלח + plene היוד matching Rashi on Exodus 15:1:1
                r3 = ccb._resolve_structured_external_locus_from_sqlite(
                    'רש"י על שמות',
                    'כי ברש"י בשלח דיוד ע"ש המחשבה נאמרה',
                    3,
                    35,
                    'ברש"י בשלח דיוד ע"ש המחשבה נאמרה',
                    ccb.match_commentator_en_prefixes('רש"י על שמות'),
                    cur,
                    section_id="miketz",
                )
                self.assertIsNotNone(r3)
                assert r3 is not None
                self.assertEqual(r3[0], "Rashi on Exodus 15:1:1")

                # 4) Stale cross-maamar citation_id normalization + orphaned locator/commentator edge trim
                seg1_raw = "דכתיב אחפש את ירושלים בנרות וזה שבפסיקתא מביא מקרא זה על נרות חנוכה, וכ\"ק אבי אדמו\"ר הגיד וכו' סי' ד' ומה בין יציאת מצרים שפרש\"י"
                doc: dict[str, object] = {
                    "maamar_id": "chanukah-5680-06",
                    "section_id": "chanukah",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": seg1_raw,
                            "blueprint_moves": [{"linked_citation_ids": ["cit-chanukah-5680-04-s01-02"]}],
                        }
                    ],
                    "citations": [
                        {
                            "citation_id": "cit-chanukah-5680-04-s01-01",
                            "seg_index": 1,
                            "sefaria_ref": "Zephaniah 1:12",
                            "display_ref_he": "צפניה א׳:י״ב",
                            "category": "tanach",
                            "source_provider": "sefaria",
                            "source_text_available": True,
                            "canonical_excerpt_he": "אֲחַפֵּשׂ אֶת יְרוּשָׁלִַם בַּנֵּרוֹת",
                            "source_anchor": {"char_start": 6, "char_end": 27, "exact_text": seg1_raw[6:27]},
                            "verification": {"status": "verified_exact", "audit_id": "aud-cit-chanukah-5680-04-s01-01"},
                        },
                        {
                            "citation_id": "cit-chanukah-5680-04-s01-02",
                            "seg_index": 1,
                            "sefaria_ref": "External:תלמוד בבלי, פסחים",
                            "display_ref_he": "תלמוד בבלי, פסחים",
                            "category": "bavli",
                            "source_provider": "unavailable",
                            "source_text_available": False,
                            "canonical_excerpt_he": "",
                            "source_anchor": {"char_start": 28, "char_end": 67, "exact_text": seg1_raw[28:67]},
                            "verification": {
                                "status": "unconfirmed_marked_circle",
                                "audit_id": "aud-cit-chanukah-5680-04-s01-02",
                            },
                        },
                        {
                            "citation_id": "cit-chanukah-5680-04-s01-03",
                            "seg_index": 1,
                            "sefaria_ref": "External:אבני נזר",
                            "display_ref_he": "אבני נזר",
                            "category": "acharonim_chassidus",
                            "source_provider": "unavailable",
                            "source_text_available": False,
                            "canonical_excerpt_he": "",
                            "source_anchor": {"char_start": 74, "char_end": 89, "exact_text": seg1_raw[74:89]},
                            "verification": {
                                "status": "unconfirmed_marked_circle",
                                "audit_id": "aud-cit-chanukah-5680-04-s01-03",
                            },
                        },
                        {
                            "citation_id": "cit-chanukah-5680-06-s01-04",
                            "seg_index": 1,
                            "sefaria_ref": "Zephaniah 1:12",
                            "display_ref_he": "צפניה א׳:י״ב",
                            "category": "tanach",
                            "source_provider": "sefaria",
                            "source_text_available": True,
                            "canonical_excerpt_he": "ומה בין יציאת מצרים",
                            "source_anchor": {
                                "char_start": 99,
                                "char_end": len(seg1_raw),
                                "exact_text": seg1_raw[99:],
                            },
                            "verification": {"status": "verified_exact", "audit_id": "aud-cit-chanukah-5680-06-s01-04"},
                        },
                    ],
                }
                pre_issues = pcrp.audit_shard_deterministic(doc)
                self.assertTrue(any(i.defect_class == "stale_cross_maamar_citation_id" for i in pre_issues))

                audits: dict[str, dict[str, object]] = {
                    "aud-cit-chanukah-5680-04-s01-02": {
                        "audit_id": "aud-cit-chanukah-5680-04-s01-02",
                        "maamar_id": "chanukah-5680-06",
                        "citation_id": "cit-chanukah-5680-04-s01-02",
                    }
                }
                self.assertTrue(sf.normalize_shard_citation_ids_and_anchor_edges(doc, audits))
                ccb.enforce_primary_source_honesty(doc, cur, audits, None)  # type: ignore[arg-type]

                cits_after = doc["citations"]
                assert isinstance(cits_after, list)
                self.assertEqual(cits_after[1]["citation_id"], "cit-chanukah-5680-06-s01-02")
                self.assertEqual(cits_after[1]["sefaria_ref"], "Pesikta Rabbati 8:4")
                self.assertEqual(cits_after[2]["sefaria_ref"], "External:אבני נזר (מסורת בית אבא)")
                sa3 = cits_after[3]["source_anchor"]
                assert isinstance(sa3, dict)
                self.assertEqual(sa3["exact_text"], "ומה בין יציאת מצרים")
                self.assertIn("aud-cit-chanukah-5680-06-s01-02", audits)


if __name__ == "__main__":
    unittest.main()
